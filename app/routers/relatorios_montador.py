"""Montador de relatórios: consulta, exportação, relatórios e filtros salvos."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.permissoes import acessa_todas_as_plantas, eh_admin, planta_em_uso
from app.core.planta import planta_ativa_obrigatoria
from app.database import get_db
from app.models.core import FiltroSalvo, Usuario
from app.routers.relatorios_catalogo import TIPO, _nome_arquivo, _salvo_out, _usuario
from app.services import relatorios_arquivo as arquivo
from app.services import relatorios_filtros as rf
from app.services import relatorios_montador as montador
from app.services import relatorios_resumo as resumo
from app.services.audit_service import audit
from app.services.relatorios_calculados import MAX_CALCULADOS, Calculado

router = APIRouter(prefix="/relatorios/montador", tags=["relatorios"])
TIPO_FILTRO = "relatorio_filtro"
MAX_SALVOS = 200


def _acesso(
    db: Session = Depends(get_db),
    user: Usuario = Depends(_usuario),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> montador.Acesso:
    return montador.Acesso(db, user, planta_id)


class Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConsultaIn(Entrada):
    definicao: montador.Definicao
    inicio: int = Field(default=0, ge=0, le=5_000_000)
    limite: int = Field(default=montador.TAMANHO_PAGINA, ge=1, le=montador.MAX_PAGINA)


class ResumoIn(Entrada):
    definicao: montador.Definicao


class ContarIn(Entrada):
    assunto: str = Field(max_length=40)
    filtro: rf.Grupo = Field(default_factory=rf.Grupo)
    calculados: list[Calculado] = Field(default_factory=list, max_length=MAX_CALCULADOS)


class PreviaIn(arquivo.Opcoes):
    definicao: montador.Definicao
    titulo: str = Field(min_length=1, max_length=120)

    def opcoes(self) -> arquivo.Opcoes:
        return arquivo.Opcoes(**self.model_dump(include=set(arquivo.Opcoes.model_fields)))


class ArquivoIn(PreviaIn):
    formato: Literal["pdf", "xlsx", "csv"]


class RelatorioIn(Entrada):
    nome: str = Field(min_length=1, max_length=120)
    definicao: montador.Definicao
    compartilhado: bool = False


class FiltroIn(Entrada):
    nome: str = Field(min_length=1, max_length=120)
    assunto: str = Field(max_length=40)
    filtro: rf.Grupo
    padrao: bool = False
    compartilhado: bool = False


class FiltroPatch(Entrada):
    nome: str | None = Field(default=None, min_length=1, max_length=120)
    filtro: rf.Grupo | None = None
    padrao: bool | None = None
    compartilhado: bool | None = None


# --- Consulta -----------------------------------------------------------------

@router.get("/assuntos")
def listar_assuntos(acesso: montador.Acesso = Depends(_acesso)) -> dict:
    return {"assuntos": montador.catalogo(acesso), "relatorios": _relatorios(acesso), "filtros": _filtros(acesso),
            "operadores": {t: [{"valor": o, "rotulo": r} for o, r in ops] for t, ops in rf.OPERADORES.items()},
            "periodos": [{"valor": k, "rotulo": v} for k, v in rf.PERIODOS.items()]}


@router.post("/consultar")
def consultar(body: ConsultaIn, acesso: montador.Acesso = Depends(_acesso)) -> dict:
    return montador.executar_seguro(montador.para_tela, acesso, body.definicao, body.inicio, body.limite)


@router.post("/resumo")
def resumir(body: ResumoIn, acesso: montador.Acesso = Depends(_acesso)) -> dict:
    """O resumo cruzado e os pontos do gráfico."""
    return montador.executar_seguro(resumo.para_tela, acesso, body.definicao)


@router.post("/contar")
def contar(body: ContarIn, acesso: montador.Acesso = Depends(_acesso)) -> dict:
    return montador.executar_seguro(montador.contar, acesso, body.assunto, body.filtro, body.calculados)


@router.get("/valores")
def listar_valores(assunto: str = Query(max_length=40), campo: str = Query(max_length=60), busca: str = Query(default="", max_length=120),
                   acesso: montador.Acesso = Depends(_acesso)) -> list[str]:
    return montador.executar_seguro(montador.valores, acesso, assunto, campo, busca)


# --- Exportação ---------------------------------------------------------------

@router.post("/previa")
def ver_previa(body: PreviaIn, acesso: montador.Acesso = Depends(_acesso)) -> dict:
    """A primeira página do PDF, para conferir antes de baixar."""
    return arquivo.previa(acesso, body.definicao, body.titulo, body.opcoes())


@router.post("/arquivo")
def exportar(body: ArquivoIn, request: Request, acesso: montador.Acesso = Depends(_acesso)) -> Response:
    feito = arquivo.gerar(acesso, body.definicao, body.formato, body.titulo, body.opcoes())
    audit(acesso.db, acesso.user, "exportar_relatorio", "relatorio", None, ip=request.client.host if request.client else None,
          diff={"relatorio": body.titulo, "assunto": body.definicao.assunto, **feito.detalhes, "linhas": feito.linhas, "formato": body.formato})
    acesso.db.commit()
    return Response(feito.conteudo, media_type=arquivo.TIPOS[body.formato], headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(_nome_arquivo(body.titulo, body.formato))}"})


# --- Salvos -------------------------------------------------------------------

def _da_equipe(acesso: montador.Acesso, tipo: str) -> list[tuple[FiltroSalvo, Usuario]]:
    """Os meus e os que colegas da mesma planta compartilharam."""
    user = acesso.user
    consulta = acesso.db.query(FiltroSalvo, Usuario).join(Usuario, Usuario.id == FiltroSalvo.usuario_id).filter(
        FiltroSalvo.tipo == tipo, FiltroSalvo.deleted_at.is_(None))
    if not acessa_todas_as_plantas(user):
        consulta = consulta.filter(or_(Usuario.id == user.id, Usuario.planta_id == planta_em_uso(user), Usuario.planta_id.is_(None)))
    return [(f, dono) for f, dono in consulta.order_by(FiltroSalvo.nome, FiltroSalvo.id)
            if dono.id == user.id or (f.filtros or {}).get("compartilhado") is True]


def _definicao(f: FiltroSalvo) -> montador.Definicao | None:
    """A rota genérica de filtros aceita qualquer conteúdo; o que não for um relatório montado fica de fora."""
    if (f.filtros or {}).get("relatorio") != montador.CHAVE:
        return None
    try:
        return montador.Definicao.model_validate(f.filtros.get("definicao"))
    except ValidationError:
        return None


def _ve_assunto(acesso: montador.Acesso, chave: str | None) -> bool:
    assunto = montador.ASSUNTOS.get(chave or "")
    return assunto is not None and acesso.ve_assunto(assunto)


def _relatorio_out(acesso: montador.Acesso, f: FiltroSalvo, dono: Usuario) -> dict:
    meu = dono.id == acesso.user.id
    dados = _salvo_out(f, acesso.db)
    # A agenda de um colega traz os destinatários: só interessa a quem agendou.
    return {"id": f.id, "nome": f.nome, "definicao": f.filtros.get("definicao"), "compartilhado": bool(f.filtros.get("compartilhado")),
            "meu": meu, "dono": dono.nome, "agenda": dados["agenda"] if meu else None}


def _filtro_out(acesso: montador.Acesso, f: FiltroSalvo, dono: Usuario) -> dict:
    meu = dono.id == acesso.user.id
    return {"id": f.id, "nome": f.nome, "assunto": f.filtros.get("assunto"), "filtro": f.filtros.get("filtro"),
            "padrao": meu and bool(f.filtros.get("padrao")), "compartilhado": bool(f.filtros.get("compartilhado")),
            "meu": meu, "dono": dono.nome}


def _relatorios(acesso: montador.Acesso) -> list[dict]:
    return [_relatorio_out(acesso, f, dono) for f, dono in _da_equipe(acesso, TIPO)
            if (d := _definicao(f)) and _ve_assunto(acesso, d.assunto)]


def _filtros(acesso: montador.Acesso) -> list[dict]:
    return [_filtro_out(acesso, f, dono) for f, dono in _da_equipe(acesso, TIPO_FILTRO) if _ve_assunto(acesso, (f.filtros or {}).get("assunto"))]


def _meu(acesso: montador.Acesso, salvo_id: int, tipo: str, *, excluir: bool = False) -> FiltroSalvo:
    f = acesso.db.get(FiltroSalvo, salvo_id)
    valido = f is not None and f.deleted_at is None and f.tipo == tipo and (tipo != TIPO or f.filtros.get("relatorio") == montador.CHAVE)
    # O administrador pode tirar da lista o que alguém compartilhou com a equipe.
    pode = valido and (f.usuario_id == acesso.user.id or (excluir and eh_admin(acesso.user) and f.filtros.get("compartilhado") is True))
    if not pode:
        raise HTTPException(404, "Não encontrei esse item entre os que você salvou.")
    return f


def _registrar(acesso: montador.Acesso, request: Request, acao: str, f: FiltroSalvo, diff: dict | None = None) -> None:
    audit(acesso.db, acesso.user, acao, "filtro", f.id, ip=request.client.host if request.client else None, diff=diff)
    acesso.db.commit()


def _novo(acesso: montador.Acesso, tipo: str, nome: str, dados: dict) -> FiltroSalvo:
    quantos = acesso.db.query(FiltroSalvo.id).filter(
        FiltroSalvo.usuario_id == acesso.user.id, FiltroSalvo.tipo == tipo, FiltroSalvo.deleted_at.is_(None)).count()
    if quantos >= MAX_SALVOS:
        raise HTTPException(422, f"Você já tem {MAX_SALVOS} itens salvos. Exclua algum antes de salvar outro.")
    f = FiltroSalvo(usuario_id=acesso.user.id, nome=_nome(nome), tipo=tipo, filtros=dados)
    acesso.db.add(f)
    acesso.db.flush()
    return f


def _nome(nome: str) -> str:
    limpo = " ".join(nome.split())
    if not limpo:
        raise HTTPException(422, "Dê um nome.")
    return limpo


def _conferir(acesso: montador.Acesso, d: montador.Definicao) -> None:
    """Relatório com campo ou filtro inválido nem chega a ser salvo."""
    montador.executar_seguro(montador.montar, acesso, d, limite=1)
    if d.visao != "lista":
        montador.executar_seguro(resumo.cruzar, acesso, d)


@router.post("/relatorios", status_code=201)
def salvar_relatorio(body: RelatorioIn, request: Request, acesso: montador.Acesso = Depends(_acesso)) -> dict:
    _conferir(acesso, body.definicao)
    f = _novo(acesso, TIPO, body.nome, {
        "relatorio": montador.CHAVE, "definicao": body.definicao.model_dump(mode="json"), "compartilhado": body.compartilhado,
        "planta_id": acesso.planta_id})
    _registrar(acesso, request, "create", f, {"nome": f.nome, "compartilhado": body.compartilhado})
    return _relatorio_out(acesso, f, acesso.user)


@router.put("/relatorios/{salvo_id}")
def atualizar_relatorio(salvo_id: int, body: RelatorioIn, request: Request, acesso: montador.Acesso = Depends(_acesso)) -> dict:
    f = _meu(acesso, salvo_id, TIPO)
    _conferir(acesso, body.definicao)
    f.nome = _nome(body.nome)
    # Mantém a agenda de envio.
    f.filtros = {**f.filtros, "definicao": body.definicao.model_dump(mode="json"), "compartilhado": body.compartilhado,
                 "planta_id": acesso.planta_id}
    _registrar(acesso, request, "update", f, {"nome": f.nome, "compartilhado": body.compartilhado})
    return _relatorio_out(acesso, f, acesso.user)


@router.delete("/relatorios/{salvo_id}", status_code=204)
def excluir_relatorio(salvo_id: int, request: Request, acesso: montador.Acesso = Depends(_acesso)) -> None:
    f = _meu(acesso, salvo_id, TIPO, excluir=True)
    f.deleted_at = datetime.now(timezone.utc)
    _registrar(acesso, request, "delete", f)


def _um_padrao(acesso: montador.Acesso, escolhido: FiltroSalvo) -> None:
    """Cada assunto abre com um só filtro padrão por pessoa."""
    for f in acesso.db.query(FiltroSalvo).filter(FiltroSalvo.usuario_id == acesso.user.id, FiltroSalvo.tipo == TIPO_FILTRO,
                                                 FiltroSalvo.deleted_at.is_(None), FiltroSalvo.id != escolhido.id):
        if f.filtros.get("padrao") and f.filtros.get("assunto") == escolhido.filtros["assunto"]:
            f.filtros = {**f.filtros, "padrao": False}


def _conferir_filtro(acesso: montador.Acesso, assunto: str, filtro: rf.Grupo) -> dict:
    limpo = rf.limpar(filtro)
    if not limpo.itens:
        raise HTTPException(422, "Adicione ao menos uma condição antes de salvar.")
    montador.executar_seguro(montador.contar, acesso, assunto, limpo)
    return limpo.model_dump(mode="json")


@router.post("/filtros", status_code=201)
def salvar_filtro(body: FiltroIn, request: Request, acesso: montador.Acesso = Depends(_acesso)) -> dict:
    f = _novo(acesso, TIPO_FILTRO, body.nome, {
        "assunto": body.assunto, "filtro": _conferir_filtro(acesso, body.assunto, body.filtro), "padrao": body.padrao,
        "compartilhado": body.compartilhado})
    if body.padrao:
        _um_padrao(acesso, f)
    _registrar(acesso, request, "create", f, {"nome": f.nome, "assunto": body.assunto})
    return _filtro_out(acesso, f, acesso.user)


@router.patch("/filtros/{salvo_id}")
def atualizar_filtro(salvo_id: int, body: FiltroPatch, request: Request, acesso: montador.Acesso = Depends(_acesso)) -> dict:
    f = _meu(acesso, salvo_id, TIPO_FILTRO)
    novos = {k: v for k, v in (("padrao", body.padrao), ("compartilhado", body.compartilhado)) if v is not None}
    if body.filtro is not None:
        novos["filtro"] = _conferir_filtro(acesso, f.filtros["assunto"], body.filtro)
    if body.nome is not None:
        f.nome = _nome(body.nome)
    f.filtros = {**f.filtros, **novos}
    if body.padrao:
        _um_padrao(acesso, f)
    _registrar(acesso, request, "update", f, {"nome": f.nome})
    return _filtro_out(acesso, f, acesso.user)


@router.delete("/filtros/{salvo_id}", status_code=204)
def excluir_filtro(salvo_id: int, request: Request, acesso: montador.Acesso = Depends(_acesso)) -> None:
    f = _meu(acesso, salvo_id, TIPO_FILTRO, excluir=True)
    f.deleted_at = datetime.now(timezone.utc)
    _registrar(acesso, request, "delete", f)
