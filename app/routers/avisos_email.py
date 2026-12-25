"""Avisos por e-mail de um empréstimo, transferência, contrato ou impressora.

Ver e mudar os avisos segue o acesso ao próprio objeto: quem não o enxerga
recebe 404, igual à tela dele.
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_write
from app.core.permissoes import acessa_todas_as_plantas, eh_admin, planta_em_uso, pode_modulo
from app.core.planta import planta_ativa_obrigatoria
from app.database import get_db
from app.models.core import Ativo, Usuario
from app.models.enums import Dominio
from app.routers import ativo_ficha, contratos, emprestimos, transferencias
from app.services import avisos_email as svc
from app.services import notificacoes_email
from app.services.audit_service import audit
from app.services.relatorios_agendados import MAX_EMAILS, Emails

router = APIRouter(prefix="/avisos-email", tags=["avisos-email"])
Tipo = Literal["emprestimo", "transferencia", "contrato", "impressora"]
_MODULO = {"emprestimo": "emprestimos", "transferencia": "movimentacoes", "contrato": "contratos", "impressora": "ativos"}
_ENTIDADE = {"impressora": "ativo"}


class EmailsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    emails: Emails = Field(max_length=MAX_EMAILS)


def _exigir_modulo(user: Usuario, tipo: str) -> None:
    if not eh_admin(user) and not pode_modulo(user, _MODULO[tipo]):
        raise HTTPException(403, "Seu usuário não tem acesso a este módulo")


def _objeto(db: Session, tipo: str, id_: int, user: Usuario, planta_id: int | None):
    _exigir_modulo(user, tipo)
    if tipo == "emprestimo":
        return emprestimos._buscar(db, id_, planta_id)
    if tipo == "contrato":
        return contratos._carregar(db, id_, planta_id)
    if tipo == "transferencia":
        t = transferencias._carregar(db, id_)
        if not acessa_todas_as_plantas(user) and planta_em_uso(user) not in (t.planta_origem_id, t.planta_destino_id):
            raise HTTPException(404, "Transferência não encontrada")
        return t
    ativo = ativo_ficha._ativo(db, id_, planta_id, user)
    if ativo.dominio != Dominio.IMPRESSORA:
        raise HTTPException(404, "Impressora não encontrada")
    return ativo


@router.put("/emails")
def guardar_emails(body: EmailsIn, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    """Troca a lista de endereços de quem pediu. Cada pessoa tem a sua."""
    svc.guardar_emails(db, user, body.emails)
    db.commit()
    return {"emails": body.emails}


@router.get("/{tipo}")
def iniciais(tipo: Tipo, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    """Com que valores a tela de cadastro abre."""
    _exigir_modulo(user, tipo)
    return svc.para_tela(db, user, tipo)


@router.get("/{tipo}/{id_}")
def obter(tipo: Tipo, id_: int, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
          planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict:
    objeto = _objeto(db, tipo, id_, user, planta_id)
    saida = svc.para_tela(db, user, tipo, id_)
    if tipo == "emprestimo":
        saida["pessoa"] = {"nome": objeto.retirado_por_nome_final, "email": objeto.usuario.email if objeto.usuario else None}
    return saida


@router.put("/{tipo}/{id_}")
def salvar(
    tipo: Tipo, id_: int, corpo: dict[str, Any], request: Request,
    planta_toda: bool = Query(default=False, description="Impressora: vale para todas da mesma planta"),
    db: Session = Depends(get_db), user: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    objeto = _objeto(db, tipo, id_, user, planta_id)
    try:
        avisos = svc.TIPOS[tipo].model_validate(corpo)
    except ValidationError as e:
        raise HTTPException(422, e.errors()[0]["msg"].removeprefix("Value error, ")) from e
    if tipo == "emprestimo" and avisos.ativo and not notificacoes_email.emails_do_emprestimo(objeto, avisos.model_dump()):
        raise HTTPException(422, emprestimos.SEM_EMAIL)
    ids = [id_]
    if tipo == "impressora" and planta_toda:
        ids = list(db.scalars(select(Ativo.id).where(Ativo.planta_id == objeto.planta_id, Ativo.deleted_at.is_(None),
                                                     Ativo.dominio == Dominio.IMPRESSORA)))
    for alvo in ids:
        svc.guardar(db, user, tipo, alvo, avisos)
    audit(db, user, "avisos_email", _ENTIDADE.get(tipo, tipo), id_, ip=request.client.host if request.client else None,
          diff={**avisos.model_dump(), **({"impressoras_da_planta": len(ids)} if planta_toda else {})})
    db.commit()
    return {"ok": True, "quantidade": len(ids)}
