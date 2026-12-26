"""Lotes de descarte: montar, tratar os dados de cada item, emitir e consultar.

O certificado avulso (`POST /descarte`) continua existindo. O lote é o
caminho da tela: vários equipamentos, um destino, e a baixa do patrimônio
feita no mesmo momento em que o certificado é emitido.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.deps import require_escrita, require_module
from app.core.permissoes import pode_acao, pode_modulo
from app.core.planta import aplicar_filtro, planta_ativa, planta_ativa_obrigatoria
from app.database import get_db
from app.models.core import Ativo, ConfiguracaoSistema, Planta, Usuario
from app.models.descarte import ItemDescarte, LoteDescarte
from app.models.enums import StatusAtivo
from app.services import descarte_lotes as svc
from app.services import descarte_service, donos
from app.services.audit_service import audit

router = APIRouter(prefix="/descarte", tags=["descarte"])
LER = require_module("descarte")
ESCREVER = require_escrita("descarte")


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _lote(db: Session, lote_id: int, planta_id: int | None, *, rascunho: bool = False) -> LoteDescarte:
    lote = db.scalar(select(LoteDescarte).options(selectinload(LoteDescarte.itens).selectinload(ItemDescarte.ativo))
                     .where(LoteDescarte.id == lote_id, LoteDescarte.deleted_at.is_(None)))
    if lote is None or (planta_id is not None and lote.planta_id not in (None, planta_id)):
        raise HTTPException(404, "Lote não encontrado.")
    if rascunho and lote.status != "rascunho":
        raise HTTPException(409, "Este lote já foi emitido: o certificado não muda mais.")
    return lote


class LoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    motivo: Literal["sucata", "doacao", "venda", "perda", "devolucao"] | None = None
    destinador_nome: str | None = Field(default=None, max_length=160)
    destinador_cnpj: str | None = Field(default=None, max_length=20)
    destinador_documento: str | None = Field(default=None, max_length=30)
    destinador_licenca: str | None = Field(default=None, max_length=80)
    documento_fiscal: str | None = Field(default=None, max_length=60)
    numero_ocorrencia: str | None = Field(default=None, max_length=60)
    observacoes: str | None = None


class ItensIn(BaseModel):
    ativo_ids: list[int] = Field(min_length=1, max_length=200)


class ItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tratamento: Literal["apagamento", "destruicao", "nao_aplica"] | None = None
    metodo: str | None = Field(default=None, max_length=80)
    tratado_em: date | None = None
    peso_kg: float | None = Field(default=None, ge=0, le=5000)


# ---------------------------------------------------------------------------
@router.get("/painel")
def painel(db: Session = Depends(get_db), user: Usuario = Depends(LER),
           planta_id: int | None = Depends(planta_ativa)) -> dict:
    """O lote em montagem, as sugestões e os números do ano."""
    q = (select(LoteDescarte).options(selectinload(LoteDescarte.itens).selectinload(ItemDescarte.ativo))
         .where(LoteDescarte.deleted_at.is_(None), LoteDescarte.status == "rascunho")
         .order_by(LoteDescarte.created_at.desc()))
    if planta_id is not None:
        q = q.where(LoteDescarte.planta_id == planta_id)
    rascunho = db.scalars(q).first()
    base = aplicar_filtro(db.query(Ativo.id).filter(Ativo.deleted_at.is_(None)), Ativo, planta_id)
    sugestoes = svc.candidatos(db, base)
    ja = svc.em_lote_aberto(db, [a.id for a in sugestoes])
    financeiro_ok = pode_modulo(user, "financeiro")
    return {
        "lote": svc.serializar(rascunho, financeiro_ok) if rascunho else None,
        "sugestoes": [{"id": a.id, "patrimonio": a.patrimonio, "equipamento": " ".join(x for x in (a.marca, a.modelo) if x),
                       "status": a.status.value} for a in sugestoes if a.id not in ja],
        "ano": svc.resumo_do_ano(db, planta_id),
        "metodos": list(svc.METODOS_APAGAMENTO),
        "motivos": [{"valor": k, **v} for k, v in descarte_service.MOTIVOS.items() if k != "transferencia"],
        "pode_escrever": pode_acao(user, "pode_escrever"),
        "empresa": getattr(db.query(ConfiguracaoSistema).first(), "empresa_nome", None),
        "responsavel": user.nome or user.email,
    }


@router.get("/lotes")
def listar(status: Literal["rascunho", "emitido"] | None = Query(default=None), db: Session = Depends(get_db),
           user: Usuario = Depends(LER), planta_id: int | None = Depends(planta_ativa)) -> list[dict]:
    q = (select(LoteDescarte).options(selectinload(LoteDescarte.itens).selectinload(ItemDescarte.ativo))
         .where(LoteDescarte.deleted_at.is_(None), LoteDescarte.status != "cancelado")
         .order_by(LoteDescarte.created_at.desc()))
    if status:
        q = q.where(LoteDescarte.status == status)
    if planta_id is not None:
        q = q.where(LoteDescarte.planta_id == planta_id)
    financeiro_ok = pode_modulo(user, "financeiro")
    return [svc.serializar(lote, financeiro_ok, detalhes=False) for lote in db.scalars(q).all()]


@router.post("/lotes", status_code=201)
def criar(request: Request, body: LoteIn | None = None, db: Session = Depends(get_db), user: Usuario = Depends(ESCREVER),
          planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict:
    dados = (body or LoteIn()).model_dump(exclude_none=True)
    lote = LoteDescarte(numero=svc.proximo_numero(db), planta_id=planta_id, criado_por_id=user.id, **dados)
    db.add(lote)
    db.flush()
    audit(db, user, "create", "lote_descarte", lote.id, ip=_ip(request), diff={"numero": lote.numero})
    db.commit()
    return svc.serializar(_lote(db, lote.id, planta_id), pode_modulo(user, "financeiro"))


@router.get("/lotes/{lote_id}")
def obter(lote_id: int, db: Session = Depends(get_db), user: Usuario = Depends(LER),
          planta_id: int | None = Depends(planta_ativa)) -> dict:
    lote = _lote(db, lote_id, planta_id)
    saida = svc.serializar(lote, pode_modulo(user, "financeiro"))
    if lote.certificado:
        saida["certificado"] = lote.certificado
        saida["conferido"] = descarte_service.conferir(lote.certificado)
        saida["texto"] = svc.texto_certificado(lote.certificado)
    return saida


@router.put("/lotes/{lote_id}")
def editar(lote_id: int, body: LoteIn, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(ESCREVER),
           planta_id: int | None = Depends(planta_ativa)) -> dict:
    lote = _lote(db, lote_id, planta_id, rascunho=True)
    dados = body.model_dump(exclude_unset=True)
    for k, v in dados.items():
        setattr(lote, k, (v.strip() or None) if isinstance(v, str) else v)
    audit(db, user, "update", "lote_descarte", lote.id, ip=_ip(request), diff=dados)
    db.commit()
    return svc.serializar(_lote(db, lote.id, planta_id), pode_modulo(user, "financeiro"))


@router.delete("/lotes/{lote_id}", status_code=204)
def cancelar(lote_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(ESCREVER),
             planta_id: int | None = Depends(planta_ativa)):
    lote = _lote(db, lote_id, planta_id, rascunho=True)
    lote.status = "cancelado"
    audit(db, user, "cancelar", "lote_descarte", lote.id, ip=_ip(request))
    db.commit()


@router.post("/lotes/{lote_id}/itens")
def incluir(lote_id: int, body: ItensIn, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(ESCREVER),
            planta_id: int | None = Depends(planta_ativa)) -> dict:
    lote = _lote(db, lote_id, planta_id, rascunho=True)
    escopo = lote.planta_id if lote.planta_id is not None else planta_id
    ativos = aplicar_filtro(db.query(Ativo).filter(Ativo.id.in_(body.ativo_ids), Ativo.deleted_at.is_(None)), Ativo, escopo).all()
    if len(ativos) != len(set(body.ativo_ids)):
        raise HTTPException(404, "Algum ativo não foi encontrado nesta planta.")
    descartados = [a.patrimonio for a in ativos if a.status == StatusAtivo.DESCARTADO]
    if descartados:
        raise HTTPException(409, f"Já descartado: {', '.join(descartados)}.")
    ocupados = {k: v for k, v in svc.em_lote_aberto(db, [a.id for a in ativos]).items() if v != lote.numero}
    if ocupados:
        nomes = ", ".join(f"{a.patrimonio} (lote {ocupados[a.id]})" for a in ativos if a.id in ocupados)
        raise HTTPException(409, f"Já está em outro lote: {nomes}.")
    presentes = {i.ativo_id for i in svc.itens_vivos(lote)}
    for a in ativos:
        if a.id in presentes:
            continue
        lote.itens.append(ItemDescarte(ativo_id=a.id, peso_kg=svc.decimal_ou_none(svc.peso_estimado(a)),
                                       tratamento=None if svc.guarda_dados(a) else "nao_aplica"))
    audit(db, user, "incluir_itens", "lote_descarte", lote.id, ip=_ip(request), diff={"ativos": body.ativo_ids})
    db.commit()
    return svc.serializar(_lote(db, lote.id, planta_id), pode_modulo(user, "financeiro"))


def _item(lote: LoteDescarte, item_id: int) -> ItemDescarte:
    item = next((i for i in svc.itens_vivos(lote) if i.id == item_id), None)
    if item is None:
        raise HTTPException(404, "Item não encontrado neste lote.")
    return item


@router.patch("/lotes/{lote_id}/itens/{item_id}")
def tratar(lote_id: int, item_id: int, body: ItemIn, request: Request, db: Session = Depends(get_db),
           user: Usuario = Depends(ESCREVER), planta_id: int | None = Depends(planta_ativa)) -> dict:
    lote = _lote(db, lote_id, planta_id, rascunho=True)
    item = _item(lote, item_id)
    dados = body.model_dump(exclude_unset=True)
    if dados.get("tratado_em") and dados["tratado_em"] > date.today():
        raise HTTPException(400, "A data do tratamento não pode ser no futuro.")
    for k, v in dados.items():
        setattr(item, k, svc.decimal_ou_none(v) if k == "peso_kg" else v)
    if item.tratamento == "nao_aplica":
        item.metodo = item.tratado_em = None
    elif item.tratamento == "destruicao":
        item.metodo = None
    audit(db, user, "tratar_item", "lote_descarte", lote.id, ip=_ip(request),
          diff={"ativo_id": item.ativo_id, **{k: str(v) if v is not None else None for k, v in dados.items()}})
    db.commit()
    return svc.serializar(_lote(db, lote.id, planta_id), pode_modulo(user, "financeiro"))


@router.delete("/lotes/{lote_id}/itens/{item_id}")
def retirar(lote_id: int, item_id: int, request: Request, db: Session = Depends(get_db),
            user: Usuario = Depends(ESCREVER), planta_id: int | None = Depends(planta_ativa)) -> dict:
    lote = _lote(db, lote_id, planta_id, rascunho=True)
    item = _item(lote, item_id)
    item.deleted_at = datetime.now(timezone.utc)
    audit(db, user, "retirar_item", "lote_descarte", lote.id, ip=_ip(request), diff={"ativo_id": item.ativo_id})
    db.commit()
    return svc.serializar(_lote(db, lote.id, planta_id), pode_modulo(user, "financeiro"))


@router.post("/lotes/{lote_id}/emitir")
def emitir(lote_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(ESCREVER),
           planta_id: int | None = Depends(planta_ativa)) -> dict:
    """Emite o certificado e dá baixa nos ativos, de uma vez.

    Recusa com a lista completa do que falta: um certificado com campo em
    branco não protege ninguém numa fiscalização.
    """
    lote = _lote(db, lote_id, planta_id, rascunho=True)
    faltas = svc.pendencias(lote)
    if any(faltas.values()):
        raise HTTPException(400, {"detail": "O lote ainda não pode ser emitido.", "pendencias": faltas})
    agora = datetime.now(timezone.utc)
    cfg = db.query(ConfiguracaoSistema).first()
    planta = db.get(Planta, lote.planta_id) if lote.planta_id else None
    for item in svc.itens_vivos(lote):
        vc = svc.valor_contabil(item.ativo)
        item.valor_contabil = svc.decimal_ou_none(round(vc, 2)) if vc is not None else None
    lote.certificado = svc.montar_certificado(
        lote, empresa=getattr(cfg, "empresa_nome", None), planta=planta.nome if planta else None,
        responsavel=user.nome or user.email, agora=agora)
    lote.status = "emitido"
    lote.emitido_em = agora
    lote.emitido_por_id = user.id
    for item in svc.itens_vivos(lote):
        anterior = item.ativo.status.value
        item.ativo.status = StatusAtivo.DESCARTADO
        donos.registrar_volta(db, item.ativo, user)
        audit(db, user, "status", "ativo", item.ativo_id, ip=_ip(request),
              diff={"status": {"de": anterior, "para": "descartado"}, "lote_descarte": lote.numero})
    audit(db, user, "emitir", "lote_descarte", lote.id, ip=_ip(request),
          diff={"numero": lote.numero, "itens": len(svc.itens_vivos(lote)), "hash": lote.certificado["hash"]})
    db.commit()
    return obter(lote.id, db=db, user=user, planta_id=planta_id)
