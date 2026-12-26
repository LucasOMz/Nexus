"""Devolução de quem está saindo: a tela do RH (`/rh`) e a fila da TI (`/desligamentos`)."""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.deps import require_escrita, require_module
from app.core.permissoes import acessa_todas_as_plantas, eh_admin
from app.core.planta import planta_ativa_obrigatoria
from app.database import get_db
from app.models.core import Ativo, Usuario
from app.models.desligamento import Desligamento, DesligamentoItem
from app.models.emprestimo import ChecklistItem
from app.models.funcionario import Funcionario
from app.routers.relatorios import nome_da_empresa
from app.services import comprovante_devolucao
from app.services import desligamentos as servico
from app.services.audit_service import audit
from app.services.funcionarios_ad import equipamentos_de, simplificar, utc

rh = APIRouter(prefix="/rh", tags=["rh"], dependencies=[Depends(require_module("rh"))])
ti = APIRouter(prefix="/desligamentos", tags=["desligamentos"], dependencies=[Depends(require_module("desligamentos"))])

Texto = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
Quem = Literal["pessoa", "gestor", "rh"]


class _Corpo(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PedidoIn(_Corpo):
    funcionario_id: int
    saida_em: AwareDatetime
    quem_entrega: Quem = "pessoa"
    recado: Texto = ""
    extras: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]] = Field(
        default_factory=list, max_length=20)


class PedidoUpdate(_Corpo):
    saida_em: AwareDatetime
    quem_entrega: Quem
    recado: Texto = ""


class Acessorio(_Corpo):
    rotulo: str = Field(min_length=1, max_length=160)
    ok: bool


class ItemConferido(_Corpo):
    id: int
    situacao: Literal["devolvido", "dano", "faltando"]
    observacao: Texto = ""
    acessorios: list[Acessorio] = Field(default_factory=list, max_length=40)
    lido: bool = False
    # Só no celular: o que já foi feito nele.
    aparelho: dict[Literal["conta", "apagado", "chip"], bool] = Field(default_factory=dict)


class ConferenciaIn(_Corpo):
    itens: list[ItemConferido] = Field(default_factory=list, max_length=500)


class EncerrarIn(_Corpo):
    justificativa: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]


class CodigoIn(_Corpo):
    codigo: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


def _iso(valor: datetime | None) -> str | None:
    return utc(valor).isoformat() if valor else None


def _nome(u: Usuario | None) -> str | None:
    return u.nome if u is not None else None


# ---------------------------------------------------------------------------
# Leitura comum
# ---------------------------------------------------------------------------
_COMPLETO = (selectinload(Desligamento.itens), selectinload(Desligamento.funcionario), selectinload(Desligamento.planta))


def _linha(p: Desligamento) -> dict:
    return {
        "id": p.id, "nome": p.nome, "login": p.login, "matricula": p.matricula, "departamento": p.departamento,
        "planta": p.planta.nome, "situacao": servico.situacao(p), "saida_em": _iso(p.saida_em),
        "pedido_do_rh": p.pedido_do_rh, "encerrado_em": _iso(p.encerrado_em),
        "desligado_em": _desligado_em(p.funcionario),
        "itens": sum(i.situacao != "fora" for i in p.itens),
        "recebidos": sum(i.situacao in servico.RECEBIDO for i in p.itens),
        "faltam": [{"nome": i.nome, "tipo": i.tipo, "patrimonio": i.patrimonio} for i in servico.a_recolher(p)],
        "incompletos": [{"codigo": i.patrimonio or i.nome, "falta": servico.verificacoes(i)}
                        for i in p.itens if servico.falta_no_aparelho(i)],
    }


def _desligado_em(f: Funcionario) -> str | None:
    return _iso(f.situacao_em) if f.situacao == "desligado" and not f.ja_desligado else None


def _item(i: DesligamentoItem) -> dict:
    return {"id": i.id, "nome": i.nome, "tipo": i.tipo, "patrimonio": i.patrimonio, "numero_serie": i.numero_serie,
            "origem": i.origem, "desde": _iso(i.desde), "situacao": i.situacao, "observacao": i.observacao,
            "acessorios": i.acessorios, "lido_em": _iso(i.lido_em), "conferido_em": _iso(i.conferido_em),
            "conferido_por": _nome(i.conferido_por)}


def _detalhe(p: Desligamento) -> dict:
    return {**_linha(p), "quem_entrega": p.quem_entrega, "recado": p.recado, "criado_em": _iso(p.created_at),
            "aberto_por": _nome(p.aberto_por), "encerrado_por": _nome(p.encerrado_por),
            "justificativa": p.justificativa, "lista": [_item(i) for i in p.itens]}


def _listar(db: Session, base, situacao: str, limite: int, inicio: int) -> dict:
    """Abertas inteiras, da saída mais antiga para a mais nova; concluídas em páginas."""
    contagem = dict(db.execute(base.with_only_columns(Desligamento.status, func.count(Desligamento.id))
                               .group_by(Desligamento.status)).all())
    q = base.options(*_COMPLETO)
    if situacao == "abertos":
        q = q.where(Desligamento.status == "aberto").order_by(Desligamento.saida_em.is_(None), Desligamento.saida_em, Desligamento.id)
    else:
        q = q.where(Desligamento.status == "concluido").order_by(
            Desligamento.encerrado_em.desc(), Desligamento.id.desc()).limit(limite).offset(inicio)
    pedidos = list(db.scalars(q))
    servico.acompanhar(db, pedidos)
    return {"itens": [_linha(p) for p in pedidos], "abertos": contagem.get("aberto", 0),
            "concluidos": contagem.get("concluido", 0)}


def _buscar(db: Session, base, pedido_id: int) -> Desligamento:
    p = db.scalar(base.options(*_COMPLETO).where(Desligamento.id == pedido_id))
    if p is None:
        raise HTTPException(404, "Solicitação não encontrada.")
    servico.acompanhar(db, [p])
    return p


def _comprovante(db: Session, p: Desligamento, user: Usuario) -> Response:
    if p.status != "concluido":
        raise HTTPException(409, "O comprovante fica pronto quando a TI concluir.")
    audit(db, user, "baixar_comprovante", "desligamento", p.id)
    pdf = comprovante_devolucao.gerar(p, nome_da_empresa(db))
    db.commit()
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="comprovante-devolucao-{p.id}.pdf"'})


# ---------------------------------------------------------------------------
# RH
# ---------------------------------------------------------------------------
def planta_do_rh(user: Usuario = Depends(require_module("rh")),
                 planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> int | None:
    """O RH só vê gente da própria planta; só o administrador pode ver todas."""
    if not eh_admin(user) and acessa_todas_as_plantas(user):
        raise HTTPException(403, "Peça ao administrador para escolher a planta do seu acesso de Recursos Humanos.")
    return planta_id


def _do_rh(planta_id: int | None):
    q = select(Desligamento)
    return q if planta_id is None else q.where(Desligamento.planta_id == planta_id)


def _pessoas(planta_id: int | None):
    q = select(Funcionario).options(selectinload(Funcionario.planta))
    return q if planta_id is None else q.where(Funcionario.planta_id == planta_id)


def _pessoa(f: Funcionario) -> dict:
    return {"id": f.id, "nome": f.nome, "login": f.login, "matricula": f.matricula, "departamento": f.departamento,
            "planta": f.planta.nome if f.planta else None, "desligado": f.situacao == "desligado"}


def _abertos_de(db: Session, ids: list[int]) -> dict[int, int]:
    return {f: d for f, d in db.execute(select(Desligamento.funcionario_id, Desligamento.id).where(
        Desligamento.funcionario_id.in_(ids), Desligamento.status == "aberto"))}


@rh.get("/pessoas")
def procurar(busca: str = Query("", max_length=120), db: Session = Depends(get_db),
             planta_id: int | None = Depends(planta_do_rh)) -> dict:
    palavras = simplificar(busca).split()
    if len("".join(palavras)) < 2:
        return {"itens": [], "mais": False}
    q = _pessoas(planta_id)
    for palavra in palavras:
        q = q.where(Funcionario.busca.contains(palavra, autoescape=True))
    achados = list(db.scalars(q.order_by(Funcionario.situacao != "ativo", Funcionario.nome, Funcionario.id).limit(21)))
    mais, achados = len(achados) > 20, achados[:20]
    com, abertos = equipamentos_de(db, achados), _abertos_de(db, [f.id for f in achados])
    return {"itens": [{**_pessoa(f), "equipamentos": len(com.get(f.id, [])), "pedido": abertos.get(f.id)} for f in achados],
            "mais": mais}


def _obter_pessoa(db: Session, funcionario_id: int, planta_id: int | None) -> Funcionario:
    f = db.scalar(_pessoas(planta_id).where(Funcionario.id == funcionario_id))
    if f is None:
        raise HTTPException(404, "Pessoa não encontrada.")
    return f


@rh.get("/pessoas/{funcionario_id}")
def ver_pessoa(funcionario_id: int, db: Session = Depends(get_db), planta_id: int | None = Depends(planta_do_rh)) -> dict:
    f = _obter_pessoa(db, funcionario_id, planta_id)
    return {**_pessoa(f), "pedido": _abertos_de(db, [f.id]).get(f.id), "lista": [
        {**{k: v for k, v in i.items() if k != "ativo_id"}, "desde": _iso(i["desde"])} for i in servico.itens_da_pessoa(db, f)]}


@rh.get("/pedidos")
def pedidos_do_rh(situacao: Literal["abertos", "concluidos"] = "abertos", limite: int = Query(50, ge=1, le=200),
                  inicio: int = Query(0, ge=0), db: Session = Depends(get_db),
                  planta_id: int | None = Depends(planta_do_rh)) -> dict:
    return _listar(db, _do_rh(planta_id), situacao, limite, inicio)


@rh.post("/pedidos", status_code=201)
def solicitar(body: PedidoIn, db: Session = Depends(get_db), user: Usuario = Depends(require_escrita("rh")),
              planta_id: int | None = Depends(planta_do_rh)) -> dict:
    f = _obter_pessoa(db, body.funcionario_id, planta_id)
    if f.planta_id is None:
        raise HTTPException(422, "Esta pessoa está sem planta na lista de funcionários. Fale com a TI.")
    return _abrir(db, user, f, planta_id=f.planta_id, saida_em=body.saida_em, quem_entrega=body.quem_entrega,
                  recado=body.recado, extras=body.extras)


def _abrir(db: Session, user: Usuario, f: Funcionario, **dados) -> dict:
    try:
        p = servico.abrir(db, user, f, **dados)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Já existe uma solicitação aberta para esta pessoa.") from None
    return _detalhe(p)


@rh.get("/pedidos/{pedido_id}")
def ver_pedido(pedido_id: int, db: Session = Depends(get_db), planta_id: int | None = Depends(planta_do_rh)) -> dict:
    return _detalhe(_buscar(db, _do_rh(planta_id), pedido_id))


@rh.put("/pedidos/{pedido_id}")
def alterar(pedido_id: int, body: PedidoUpdate, db: Session = Depends(get_db),
            user: Usuario = Depends(require_escrita("rh")), planta_id: int | None = Depends(planta_do_rh)) -> dict:
    p = _buscar(db, _do_rh(planta_id), pedido_id)
    servico.travar(db, p)
    if utc(p.saida_em) != utc(body.saida_em):
        antes, p.saida_em = p.saida_em, servico.conferir_saida(body.saida_em)
        p.remarcado_em = servico.agora()
        audit(db, user, "remarcar_devolucao", "desligamento", p.id, diff={"de": antes, "para": p.saida_em})
    p.quem_entrega, p.recado = body.quem_entrega, body.recado or None
    db.commit()
    return _detalhe(p)


@rh.post("/pedidos/{pedido_id}/cancelar")
def cancelar(pedido_id: int, db: Session = Depends(get_db), user: Usuario = Depends(require_escrita("rh")),
             planta_id: int | None = Depends(planta_do_rh)) -> dict:
    p = _buscar(db, _do_rh(planta_id), pedido_id)
    servico.cancelar(db, user, p)
    db.commit()
    return _detalhe(p)


@rh.get("/pedidos/{pedido_id}/comprovante")
def comprovante_do_rh(pedido_id: int, db: Session = Depends(get_db), user: Usuario = Depends(require_module("rh")),
                      planta_id: int | None = Depends(planta_do_rh)) -> Response:
    return _comprovante(db, _buscar(db, _do_rh(planta_id), pedido_id), user)


# ---------------------------------------------------------------------------
# TI
# ---------------------------------------------------------------------------
def _da_ti(planta_id: int | None):
    """Pedidos da planta, e os de fora que têm equipamento dela para recolher."""
    q = select(Desligamento)
    if planta_id is None:
        return q
    return q.where(or_(Desligamento.planta_id == planta_id, Desligamento.id.in_(
        select(DesligamentoItem.desligamento_id).join(Ativo, Ativo.id == DesligamentoItem.ativo_id)
        .where(Ativo.planta_id == planta_id))))


def _checklist(db: Session, p: Desligamento) -> dict[int, list[str]]:
    """O que conferir em cada item, do checklist de devolução da Administração."""
    modelo = list(db.scalars(select(ChecklistItem).where(
        ChecklistItem.deleted_at.is_(None), ChecklistItem.ativo.is_(True), ChecklistItem.na_devolucao.is_(True))
        .order_by(ChecklistItem.ordem, ChecklistItem.id)))
    saida = {}
    for i in p.itens:
        if i.ativo is None:
            continue
        rotulos = [c.rotulo for c in modelo if c.categoria_id in (None, i.ativo.categoria_id)
                   and c.dominio in (None, i.ativo.dominio.value)]
        # No celular entra também o que foi entregue junto com ele.
        rotulos += (i.ativo.smartphone.acessorios or []) if i.ativo.smartphone else []
        saida[i.id] = list({r.casefold(): r for r in reversed(rotulos)}.values())[::-1]
    return saida


@ti.get("")
def fila(situacao: Literal["abertos", "concluidos"] = "abertos", limite: int = Query(50, ge=1, le=200),
         inicio: int = Query(0, ge=0), db: Session = Depends(get_db), user: Usuario = Depends(require_module("desligamentos")),
         planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict:
    lista = _listar(db, _da_ti(planta_id), situacao, limite, inicio)
    fora = servico.sem_pedido(db, planta_id, servico.dominios_da_conta(user))
    aberta = situacao == "abertos"
    itens_de = servico.descrever(db, [i for _, itens in fora for i, _ in itens]) if aberta else {}
    lista["sem_pedido"] = [{
        "funcionario_id": f.id, "nome": f.nome, "login": f.login, "matricula": f.matricula, "departamento": f.departamento,
        "desligado_em": _desligado_em(f), "encontrado": f.situacao == "desligado",
        "faltam": [{c: itens_de[i][c] for c in ("nome", "tipo", "patrimonio")} for i, _ in itens],
    } for f, itens in fora] if aberta else []
    lista["abertos"] += len(fora)
    return lista


@ti.get("/quantos")
def quantos(db: Session = Depends(get_db), user: Usuario = Depends(require_module("desligamentos")),
            planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict:
    """O número ao lado do nome da tela, no menu."""
    abertos = db.scalar(_da_ti(planta_id).with_only_columns(func.count(Desligamento.id)).where(Desligamento.status == "aberto"))
    return {"abertos": (abertos or 0) + len(servico.sem_pedido(db, planta_id, servico.dominios_da_conta(user)))}


@ti.post("/sem-pedido/{funcionario_id}", status_code=201)
def comecar_sem_pedido(funcionario_id: int, db: Session = Depends(get_db),
                       user: Usuario = Depends(require_escrita("desligamentos")),
                       planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict:
    achado = next(((f, i) for f, i in servico.sem_pedido(db, planta_id, servico.dominios_da_conta(user))
                   if f.id == funcionario_id), None)
    if achado is None:
        raise HTTPException(404, "Esta pessoa já tem solicitação aberta ou não tem equipamento para recolher.")
    f, itens = achado
    da_pessoa = f.planta_id or planta_id or db.scalar(select(Ativo.planta_id).where(Ativo.id == itens[0][0]))
    return _para_conferir(db, user, _abrir(db, user, f, planta_id=da_pessoa, pedido_do_rh=False)["id"], planta_id)


def _para_conferir(db: Session, user: Usuario, pedido_id: int, planta_id: int | None) -> dict:
    p = _buscar(db, _da_ti(planta_id), pedido_id)
    conferir = _checklist(db, p) if p.status == "aberto" else {}
    saida = _detalhe(p)
    for linha, i in zip(saida["lista"], p.itens, strict=True):
        linha.update(conferir=conferir.get(i.id, []), aparelho=servico.verificacoes(i),
                     imei=i.ativo.smartphone.imei1 if i.ativo is not None and i.ativo.smartphone else None, liberado=servico.pode_conferir(user, i),
                     no_conserto=i.ativo is not None and i.ativo.status.value == "manutencao")
    return saida


@ti.get("/{pedido_id}")
def ver_para_conferir(pedido_id: int, db: Session = Depends(get_db),
                      user: Usuario = Depends(require_module("desligamentos")),
                      planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict:
    return _para_conferir(db, user, pedido_id, planta_id)


@ti.post("/{pedido_id}/codigo")
def ler_codigo(pedido_id: int, body: CodigoIn, db: Session = Depends(get_db),
               user: Usuario = Depends(require_module("desligamentos")),
               planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict:
    """Qual item da solicitação tem a etiqueta lida."""
    p = _buscar(db, _da_ti(planta_id), pedido_id)
    ativo_id = servico.ativo_da_etiqueta(db, body.codigo, [i.ativo_id for i in p.itens if i.ativo_id])
    item = next((i for i in reversed(p.itens) if i.ativo_id == ativo_id and ativo_id is not None), None)
    if item is None:
        raise HTTPException(404, "Esta etiqueta não é de um equipamento desta pessoa.")
    return {"item_id": item.id}


@ti.post("/{pedido_id}/conferir")
def conferir(pedido_id: int, body: ConferenciaIn, db: Session = Depends(get_db),
             user: Usuario = Depends(require_escrita("desligamentos")),
             planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict:
    p = _buscar(db, _da_ti(planta_id), pedido_id)
    servico.conferir(db, user, p, {i.id: i.model_dump() for i in body.itens})
    db.commit()
    return _para_conferir(db, user, p.id, planta_id)


@ti.post("/{pedido_id}/encerrar")
def encerrar(pedido_id: int, body: EncerrarIn, db: Session = Depends(get_db),
             user: Usuario = Depends(require_escrita("desligamentos")),
             planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict:
    p = _buscar(db, _da_ti(planta_id), pedido_id)
    servico.encerrar(db, user, p, body.justificativa)
    db.commit()
    return _para_conferir(db, user, p.id, planta_id)


@ti.get("/{pedido_id}/comprovante")
def comprovante_da_ti(pedido_id: int, db: Session = Depends(get_db),
                      user: Usuario = Depends(require_module("desligamentos")),
                      planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> Response:
    return _comprovante(db, _buscar(db, _da_ti(planta_id), pedido_id), user)
