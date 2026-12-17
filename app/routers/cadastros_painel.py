"""Tela de Cadastros: as listas com os números de uso, e o que falta arrumar.

As rotas de CRUD de cada lista continuam em `cadastros.py`. Aqui fica o que a
tela mostra a mais: quantos ativos, pessoas e quanto valor cada cadastro
carrega, as marcas e modelos (que vêm do próprio ativo), os centros de custo
(o código no departamento), os campos extras da ficha, o que precisa de
atenção e as últimas alterações.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_escrita, require_exclusao, require_module
from app.core.permissoes import eh_admin
from app.core.planta import aplicar_filtro, planta_ativa
from app.database import get_db
from app.models.contrato import Contrato
from app.models.core import (
    Ativo,
    CampoExtra,
    Categoria,
    ConfiguracaoSistema,
    Departamento,
    Fornecedor,
    Localizacao,
    LogAuditoria,
    Planta,
    Usuario,
)
from app.models.enums import StatusAtivo
from app.schemas.common import CampoExtraCreate, CampoExtraOut
from app.services.audit_service import audit

router = APIRouter(tags=["cadastros"])
cad_write = require_escrita("cadastros")
cad_delete = require_exclusao("cadastros")
cad_ler = require_module("cadastros")

SECOES = ("departamentos", "localizacoes", "plantas", "categorias", "marcas", "campos_extras", "fornecedores", "centros_custo")
_ENTIDADES = {"departamento": "Departamento", "localizacao": "Sala", "fornecedor": "Fornecedor",
              "categoria": "Categoria", "campo_extra": "Campo extra", "marca": "Modelo"}


def _iso(valor: datetime | None) -> str | None:
    if valor is None:
        return None
    if valor.tzinfo is None:
        valor = valor.replace(tzinfo=timezone.utc)
    return valor.isoformat()


def _do_escopo(q, modelo, planta_id: int | None):
    """Cadastro da planta ativa. Na visão "todas", todos (com os legados)."""
    q = q.filter(modelo.deleted_at.is_(None))
    return q.filter(modelo.planta_id == planta_id) if planta_id is not None else q


def _ativos(db: Session, planta_id: int | None):
    """Os ativos que contam: da planta ativa, não excluídos nem descartados."""
    q = db.query(Ativo).filter(Ativo.deleted_at.is_(None), Ativo.status != StatusAtivo.DESCARTADO)
    return aplicar_filtro(q, Ativo, planta_id)


def _por(db: Session, planta_id: int | None, coluna) -> dict:
    """{valor da coluna: (quantidade, soma do valor)} dos ativos do escopo."""
    linhas = (_ativos(db, planta_id).with_entities(coluna, func.count(Ativo.id), func.coalesce(func.sum(Ativo.valor), 0))
              .group_by(coluna).all())
    return {chave: (n, float(v or 0)) for chave, n, v in linhas}


def _siglas(db: Session) -> dict[int, str]:
    return {p.id: p.sigla for p in db.query(Planta).filter(Planta.deleted_at.is_(None))}


def _marcas(db: Session, planta_id: int | None) -> list[dict]:
    linhas = (_ativos(db, planta_id)
              .outerjoin(Categoria, Categoria.id == Ativo.categoria_id)
              .with_entities(Ativo.marca, Ativo.modelo, Categoria.nome, func.count(Ativo.id),
                             func.coalesce(func.sum(Ativo.valor), 0))
              .group_by(Ativo.marca, Ativo.modelo, Categoria.nome).all())
    grupos: dict[tuple, dict] = {}
    for marca, modelo, categoria, n, valor in linhas:
        if not marca and not modelo:
            continue
        chave = ((marca or "").strip(), (modelo or "").strip())
        g = grupos.setdefault(chave, {"marca": chave[0] or None, "modelo": chave[1] or None, "ativos": 0, "valor": 0.0,
                                      "categorias": defaultdict(int)})
        g["ativos"] += n
        g["valor"] += float(valor or 0)
        if categoria:
            g["categorias"][categoria] += n
    saida = []
    # Grafias diferentes do mesmo modelo ("Dell"/"DELL") são o que se quer padronizar.
    por_grafia = defaultdict(list)
    for (marca, modelo) in grupos:
        por_grafia[(marca.casefold(), modelo.casefold())].append((marca, modelo))
    for chave, g in grupos.items():
        categoria = max(g["categorias"].items(), key=lambda x: x[1])[0] if g["categorias"] else None
        parecidos = [f"{m} {mo}".strip() for (m, mo) in por_grafia[(chave[0].casefold(), chave[1].casefold())] if (m, mo) != chave]
        saida.append({"marca": g["marca"], "modelo": g["modelo"], "categoria": categoria, "ativos": g["ativos"],
                      "valor": round(g["valor"], 2), "parecidos": parecidos})
    saida.sort(key=lambda x: ((x["marca"] or "").casefold(), (x["modelo"] or "").casefold()))
    return saida


def _campos(db: Session, planta_id: int | None) -> list[CampoExtra]:
    q = db.query(CampoExtra).filter(CampoExtra.deleted_at.is_(None))
    if planta_id is not None:
        q = q.filter(or_(CampoExtra.planta_id.is_(None), CampoExtra.planta_id == planta_id))
    return q.order_by(CampoExtra.ordem, CampoExtra.nome).all()


def _contagens(db: Session, planta_id: int | None) -> dict:
    deps = _do_escopo(db.query(Departamento), Departamento, planta_id)
    centros = {c for (c,) in deps.filter(Departamento.arquivado_em.is_(None), Departamento.centro_custo.isnot(None))
               .with_entities(Departamento.centro_custo).distinct()}
    return {
        "departamentos": deps.filter(Departamento.arquivado_em.is_(None)).count(),
        "localizacoes": _do_escopo(db.query(Localizacao), Localizacao, planta_id).count(),
        "plantas": db.query(Planta).filter(Planta.deleted_at.is_(None)).count(),
        "categorias": _do_escopo(db.query(Categoria), Categoria, planta_id).count(),
        "marcas": len(_marcas(db, planta_id)),
        "campos_extras": len(_campos(db, planta_id)),
        "fornecedores": _do_escopo(db.query(Fornecedor), Fornecedor, planta_id).count(),
        "centros_custo": len(centros),
    }


def _atencao(db: Session, planta_id: int | None) -> list[dict]:
    itens = []
    sem_dep = _ativos(db, planta_id).filter(Ativo.departamento_id.is_(None))
    total = sem_dep.count()
    if total:
        from app.models.ti import AtivoTI

        do_agente = sem_dep.join(AtivoTI, AtivoTI.ativo_id == Ativo.id).filter(AtivoTI.inventario_em.isnot(None)).count()
        itens.append({"tipo": "sem_departamento", "titulo": f"{total} ativo{'s' if total > 1 else ''} sem departamento",
                      "detalhe": (f"{do_agente} entraram pela coleta do agente" if do_agente == total
                                  else f"{do_agente} vieram da coleta do agente" if do_agente
                                  else "não entram no custo por departamento"),
                      "acao": "Distribuir"})
    sem_andar = _do_escopo(db.query(Localizacao), Localizacao, planta_id).filter(Localizacao.andar.is_(None)).count()
    if sem_andar:
        itens.append({"tipo": "sem_andar", "titulo": f"{sem_andar} sala{'s' if sem_andar > 1 else ''} sem andar definido",
                      "detalhe": "não aparecem no Mapa 3D", "acao": "Ajustar"})
    sem_gestor = (_do_escopo(db.query(Departamento), Departamento, planta_id)
                  .filter(Departamento.arquivado_em.is_(None), Departamento.gestor_id.is_(None)).count())
    if sem_gestor:
        itens.append({"tipo": "sem_gestor", "titulo": f"{sem_gestor} departamento{'s' if sem_gestor > 1 else ''} sem gestor",
                      "detalhe": "ninguém recebe os avisos dos ativos dele", "acao": "Definir"})
    return itens


def _alteracoes(db: Session, planta_id: int | None, limite: int = 5) -> list[dict]:
    logs = (db.query(LogAuditoria).filter(LogAuditoria.entidade.in_(_ENTIDADES))
            .order_by(LogAuditoria.created_at.desc(), LogAuditoria.id.desc()).limit(limite * 4).all())
    modelos = {"departamento": Departamento, "localizacao": Localizacao, "fornecedor": Fornecedor,
               "categoria": Categoria, "campo_extra": CampoExtra}
    nomes_usuarios = {u.id: u.nome for u in db.query(Usuario).filter(Usuario.id.in_({lg.usuario_id for lg in logs if lg.usuario_id}))}
    saida = []
    for lg in logs:
        diff = lg.diff or {}
        if lg.entidade == "marca":
            titulo = f'Modelo "{diff.get("de")}" padronizado como "{diff.get("para")}"'
            detalhe = f"{diff.get('ativos', 0)} ativo(s)"
        else:
            obj = db.get(modelos[lg.entidade], lg.entidade_id) if lg.entidade_id else None
            if obj is None:
                continue
            # Na visão de uma planta, só o que é dela (ou legado).
            if planta_id is not None and getattr(obj, "planta_id", None) not in (None, planta_id):
                continue
            verbo = {"create": "criado", "update": "atualizado", "delete": "excluído", "arquivar": "arquivado",
                     "desarquivar": "reativado"}.get(lg.acao, lg.acao)
            genero = "a" if lg.entidade in ("localizacao", "categoria") else ""
            if verbo.endswith("o") and genero:
                verbo = verbo[:-1] + "a"
            titulo = f'{_ENTIDADES[lg.entidade]} "{obj.nome}" {verbo}'
            detalhe = None
            if lg.entidade == "localizacao" and lg.acao == "create" and getattr(obj, "andar", None):
                titulo = f'Sala "{obj.nome}" criada no {obj.andar}'
            elif lg.acao == "update":
                campos = [c for c in diff if c not in ("nome",)]
                rotulos = {"cnpj": "CNPJ", "sigla": "sigla", "gestor_id": "gestor", "centro_custo": "centro de custo",
                           "andar": "andar", "contato": "contato", "telefone": "telefone", "email": "e-mail",
                           "descricao": "descrição", "dominio": "inventário", "obrigatorio": "obrigatório", "opcoes": "opções"}
                mudou = [rotulos[c] for c in campos if c in rotulos and diff.get(c) not in (None, "")]
                detalhe = f"{', '.join(mudou)} preenchido" if len(mudou) == 1 else None
        saida.append({"titulo": titulo, "detalhe": detalhe, "quem": nomes_usuarios.get(lg.usuario_id),
                      "quando": _iso(lg.created_at), "entidade": lg.entidade})
        if len(saida) >= limite:
            break
    return saida


@router.get("/cadastros/painel")
def painel(
    db: Session = Depends(get_db),
    user: Usuario = Depends(cad_ler),
    planta_id: int | None = Depends(planta_ativa),
) -> dict:
    """As contagens do menu, o que precisa de atenção e as últimas alterações."""
    cfg = db.query(ConfiguracaoSistema).first()
    return {
        "contagens": _contagens(db, planta_id),
        "atencao": _atencao(db, planta_id),
        "alteracoes": _alteracoes(db, planta_id),
        "pode_auditoria": eh_admin(user) or getattr(user.papel, "value", user.papel) == "auditor",
        "ad": {"ativo": bool(cfg and cfg.ldap_ativo and cfg.ldap_servidor),
               "sincronizado_em": _iso(cfg.ldap_sincronizado_em) if cfg else None},
    }


@router.get("/cadastros/painel/{secao}")
def secao(
    secao: str,
    db: Session = Depends(get_db),
    _: Usuario = Depends(cad_ler),
    planta_id: int | None = Depends(planta_ativa),
) -> dict:
    """As linhas de uma lista, com o uso de cada cadastro."""
    if secao not in SECOES:
        raise HTTPException(404, "Lista desconhecida")
    siglas = _siglas(db)

    if secao == "departamentos":
        deps = _do_escopo(db.query(Departamento), Departamento, planta_id).order_by(Departamento.nome).all()
        uso = _por(db, planta_id, Ativo.departamento_id)
        pessoas = dict(db.query(Usuario.departamento_id, func.count(Usuario.id))
                       .filter(Usuario.deleted_at.is_(None), Usuario.ativo.is_(True)).group_by(Usuario.departamento_id).all())
        gestores = {u.id: u.nome for u in db.query(Usuario).filter(Usuario.id.in_({d.gestor_id for d in deps if d.gestor_id}))}
        linhas = [{"id": d.id, "nome": d.nome, "sigla": d.sigla, "gestor_id": d.gestor_id, "gestor": gestores.get(d.gestor_id),
                   "centro_custo": d.centro_custo, "pessoas": pessoas.get(d.id, 0), "ativos": uso.get(d.id, (0, 0))[0],
                   "valor": round(uso.get(d.id, (0, 0))[1], 2), "planta_id": d.planta_id, "planta": siglas.get(d.planta_id),
                   "arquivado": d.arquivado_em is not None} for d in deps]
        linhas.sort(key=lambda x: (x["arquivado"], x["nome"].casefold()))
        return {"linhas": linhas, "arquivados": sum(1 for x in linhas if x["arquivado"])}

    if secao == "localizacoes":
        locs = _do_escopo(db.query(Localizacao), Localizacao, planta_id).order_by(Localizacao.nome).all()
        uso = _por(db, planta_id, Ativo.localizacao_id)
        deps = {d.id: d.nome for d in db.query(Departamento).filter(Departamento.id.in_({x.departamento_id for x in locs if x.departamento_id}))}
        return {"linhas": [{"id": x.id, "nome": x.nome, "descricao": x.descricao, "andar": x.andar,
                            "departamento": deps.get(x.departamento_id), "ativos": uso.get(x.id, (0, 0))[0],
                            "planta_id": x.planta_id, "planta": siglas.get(x.planta_id)} for x in locs]}

    if secao == "plantas":
        plantas = db.query(Planta).filter(Planta.deleted_at.is_(None)).order_by(Planta.nome).all()
        uso = _por(db, None, Ativo.planta_id)
        return {"linhas": [{"id": p.id, "nome": p.nome, "sigla": p.sigla, "ativa": bool(getattr(p, "ativa", True)),
                            "ativos": uso.get(p.id, (0, 0))[0], "valor": round(uso.get(p.id, (0, 0))[1], 2)} for p in plantas]}

    if secao == "categorias":
        cats = _do_escopo(db.query(Categoria), Categoria, planta_id).order_by(Categoria.nome).all()
        uso = _por(db, planta_id, Ativo.categoria_id)
        return {"linhas": [{"id": c.id, "nome": c.nome, "dominio": getattr(c.dominio, "value", c.dominio), "descricao": c.descricao,
                            "ativos": uso.get(c.id, (0, 0))[0], "valor": round(uso.get(c.id, (0, 0))[1], 2),
                            "planta_id": c.planta_id, "planta": siglas.get(c.planta_id)} for c in cats]}

    if secao == "marcas":
        return {"linhas": _marcas(db, planta_id)}

    if secao == "campos_extras":
        cats = {c.id: c.nome for c in db.query(Categoria)}
        preenchidos: dict[str, int] = defaultdict(int)
        for (valores,) in _ativos(db, planta_id).filter(Ativo.campos_extras.isnot(None)).with_entities(Ativo.campos_extras):
            for chave in (valores or {}):
                preenchidos[chave] += 1
        return {"linhas": [{**CampoExtraOut.model_validate(c).model_dump(mode="json"), "categoria": cats.get(c.categoria_id),
                            "preenchidos": preenchidos.get(str(c.id), 0), "planta": siglas.get(c.planta_id)}
                           for c in _campos(db, planta_id)]}

    if secao == "fornecedores":
        forn = _do_escopo(db.query(Fornecedor), Fornecedor, planta_id).order_by(Fornecedor.nome).all()
        uso = _por(db, planta_id, Ativo.fornecedor_id)
        contratos = dict(aplicar_filtro(db.query(Contrato.fornecedor_id, func.count(Contrato.id))
                                        .filter(Contrato.deleted_at.is_(None)), Contrato, planta_id)
                         .group_by(Contrato.fornecedor_id).all())
        return {"linhas": [{"id": f.id, "nome": f.nome, "cnpj": f.cnpj, "contato": f.contato, "telefone": f.telefone,
                            "email": f.email, "ativos": uso.get(f.id, (0, 0))[0], "contratos": contratos.get(f.id, 0),
                            "planta_id": f.planta_id, "planta": siglas.get(f.planta_id)} for f in forn]}

    # centros_custo: o código que os departamentos carregam.
    deps = (_do_escopo(db.query(Departamento), Departamento, planta_id)
            .filter(Departamento.arquivado_em.is_(None), Departamento.centro_custo.isnot(None)).all())
    uso = _por(db, planta_id, Ativo.departamento_id)
    centros: dict[str, dict] = {}
    for d in deps:
        c = centros.setdefault(d.centro_custo, {"codigo": d.centro_custo, "departamentos": [], "ativos": 0, "valor": 0.0})
        c["departamentos"].append(d.nome)
        c["ativos"] += uso.get(d.id, (0, 0))[0]
        c["valor"] = round(c["valor"] + uso.get(d.id, (0, 0))[1], 2)
    sem_centro = (_do_escopo(db.query(Departamento), Departamento, planta_id)
                  .filter(Departamento.arquivado_em.is_(None), Departamento.centro_custo.is_(None)).count())
    return {"linhas": sorted(centros.values(), key=lambda c: c["codigo"]), "departamentos_sem_centro": sem_centro}


# ---------------------------------------------------------------------------
# Marcas e modelos: padronizar a grafia nos ativos
# ---------------------------------------------------------------------------
class Padronizacao(BaseModel):
    de_marca: str | None = None
    de_modelo: str | None = None
    para_marca: str | None = Field(default=None, max_length=120)
    para_modelo: str | None = Field(default=None, max_length=160)


@router.post("/cadastros/marcas/padronizar")
def padronizar(
    body: Padronizacao,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(cad_write),
    planta_id: int | None = Depends(planta_ativa),
) -> dict:
    """Troca a marca e o modelo de todos os ativos que têm a grafia de origem.

    É como se juntam "DELL latitude 5440" e "Dell Latitude 5440": o modelo
    não é um cadastro à parte, é o texto de cada ativo, e os relatórios
    agrupam por ele.
    """
    para_marca = (body.para_marca or "").strip() or None
    para_modelo = (body.para_modelo or "").strip() or None
    if not para_marca and not para_modelo:
        raise HTTPException(400, "Informe a marca ou o modelo novo.")
    q = _ativos(db, planta_id)
    for coluna, valor in ((Ativo.marca, body.de_marca), (Ativo.modelo, body.de_modelo)):
        valor = (valor or "").strip()
        q = q.filter(or_(coluna.is_(None), func.trim(coluna) == "")) if not valor else q.filter(func.trim(coluna) == valor)
    ativos = q.all()
    if not ativos:
        raise HTTPException(404, "Nenhum ativo com esta marca e modelo.")
    for a in ativos:
        a.marca, a.modelo = para_marca, para_modelo
    de = " ".join(x for x in (body.de_marca, body.de_modelo) if x)
    para = " ".join(x for x in (para_marca, para_modelo) if x)
    audit(db, user, "padronizar", "marca", None, ip=request.client.host if request.client else None,
          diff={"de": de, "para": para, "ativos": len(ativos)})
    db.commit()
    return {"ativos": len(ativos)}


# ---------------------------------------------------------------------------
# Campos extras
# ---------------------------------------------------------------------------
def _conferir_campo(db: Session, body: CampoExtraCreate) -> None:
    if body.tipo == "lista" and not [o for o in (body.opcoes or []) if o.strip()]:
        raise HTTPException(400, "Um campo de lista precisa de pelo menos uma opção.")
    if body.categoria_id is not None and db.get(Categoria, body.categoria_id) is None:
        raise HTTPException(400, "Categoria não encontrada.")


def _campo(db: Session, campo_id: int, planta_id: int | None) -> CampoExtra:
    c = db.get(CampoExtra, campo_id)
    if c is None or c.deleted_at is not None or (planta_id is not None and c.planta_id not in (None, planta_id)):
        raise HTTPException(404, "Campo não encontrado")
    return c


@router.get("/campos-extras", response_model=list[CampoExtraOut])
def listar_campos(
    dominio: str | None = Query(default=None),
    categoria_id: int | None = Query(default=None),
    todos: bool = Query(default=False, description="Todos os campos, sem filtrar pela categoria"),
    db: Session = Depends(get_db),
    _: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa),
):
    """Os campos da ficha. O formulário de ativo pede os do inventário."""
    campos = _campos(db, planta_id)
    if dominio:
        campos = [c for c in campos if c.dominio is None or getattr(c.dominio, "value", c.dominio) == dominio]
    if not todos:
        campos = [c for c in campos if c.categoria_id is None or c.categoria_id == categoria_id]
    return campos


@router.post("/campos-extras", response_model=CampoExtraOut, status_code=201)
def criar_campo(body: CampoExtraCreate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(cad_write),
                planta_id: int | None = Depends(planta_ativa)):
    _conferir_campo(db, body)
    dados = body.model_dump()
    dados["opcoes"] = [o.strip() for o in (body.opcoes or []) if o.strip()] or None
    campo = CampoExtra(**dados, planta_id=planta_id)
    db.add(campo)
    db.flush()
    audit(db, user, "create", "campo_extra", campo.id, ip=request.client.host if request.client else None, diff=body.model_dump(mode="json"))
    db.commit()
    db.refresh(campo)
    return campo


@router.put("/campos-extras/{campo_id}", response_model=CampoExtraOut)
def editar_campo(campo_id: int, body: CampoExtraCreate, request: Request, db: Session = Depends(get_db),
                 user: Usuario = Depends(cad_write), planta_id: int | None = Depends(planta_ativa)):
    campo = _campo(db, campo_id, planta_id)
    _conferir_campo(db, body)
    dados = body.model_dump()
    dados["opcoes"] = [o.strip() for o in (body.opcoes or []) if o.strip()] or None
    for k, v in dados.items():
        setattr(campo, k, v)
    audit(db, user, "update", "campo_extra", campo.id, ip=request.client.host if request.client else None, diff=body.model_dump(mode="json"))
    db.commit()
    db.refresh(campo)
    return campo


@router.delete("/campos-extras/{campo_id}", status_code=204)
def excluir_campo(campo_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(cad_delete),
                  planta_id: int | None = Depends(planta_ativa)):
    """Some da ficha. Os valores já preenchidos ficam no ativo, sem aparecer."""
    campo = _campo(db, campo_id, planta_id)
    campo.deleted_at = datetime.now(timezone.utc)
    audit(db, user, "delete", "campo_extra", campo.id, ip=request.client.host if request.client else None)
    db.commit()
