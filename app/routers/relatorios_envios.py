"""Relatórios por e-mail: os endereços de cada pessoa, o envio na hora e a fila.

Tudo aqui é individual: cada usuário guarda, vê e apaga só o que é dele.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session

from app.core.deps import require_module
from app.core.planta import planta_ativa_obrigatoria
from app.database import get_db
from app.models.core import FiltroSalvo, Usuario
from app.routers.relatorios_catalogo import Emails, _limpar
from app.services import email_service, relatorios_agendados
from app.services import relatorios_arquivo as arquivo
from app.services import relatorios_montador as montador
from app.services.audit_service import audit

router = APIRouter(prefix="/relatorios/envios", tags=["relatorios"])
_usuario = require_module("relatorios")
MAX_NA_FILA = 50


class EmailsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    emails: Emails = Field(max_length=relatorios_agendados.MAX_EMAILS)


class EnvioIn(BaseModel):
    """Um relatório montado (``definicao``) ou um pronto (``relatorio`` e ``params``)."""

    model_config = ConfigDict(extra="forbid")
    nome: str = Field(min_length=1, max_length=120)
    emails: Emails = Field(min_length=1, max_length=20)
    anexo: Literal["pdf", "xlsx", "csv"] | None = "pdf"
    opcoes: arquivo.Opcoes | None = None
    definicao: montador.Definicao | None = None
    relatorio: str | None = Field(default=None, max_length=40)
    params: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def _um_relatorio(self) -> EnvioIn:
        if (self.definicao is None) == (self.relatorio is None):
            raise ValueError("Informe um relatório montado ou um pronto.")
        return self


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("")
def listar(db: Session = Depends(get_db), user: Usuario = Depends(_usuario)) -> dict:
    return relatorios_agendados.do_usuario(db, user)


@router.put("/emails")
def guardar_emails(body: EmailsIn, db: Session = Depends(get_db), user: Usuario = Depends(_usuario)) -> dict:
    """Troca a lista de endereços de quem pediu."""
    f = relatorios_agendados.lista_de_emails(db, user)
    if f is None:
        f = FiltroSalvo(usuario_id=user.id, nome="E-mails", tipo=relatorios_agendados.TIPO_EMAILS)
        db.add(f)
    f.filtros = {"emails": body.emails}
    db.commit()
    return {"emails": body.emails}


@router.post("")
def enviar(
    body: EnvioIn,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(_usuario),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Envia agora. Sem SMTP configurado, guarda na fila e o agendador envia depois."""
    conteudo = ({"relatorio": montador.CHAVE, "definicao": body.definicao.model_dump(mode="json")} if body.definicao
                else {"relatorio": body.relatorio, "params": _limpar(body.params)})
    envio = {"emails": body.emails, "anexo": body.anexo, "opcoes": body.opcoes.model_dump() if body.opcoes else None}
    f = FiltroSalvo(usuario_id=user.id, nome=body.nome.strip() or "Relatório", tipo=relatorios_agendados.TIPO_FILA,
                    filtros={**conteudo, "planta_id": planta_id, "envio": envio})
    diff = {"relatorio": f.nome, "emails": body.emails, "formato": body.anexo}
    if email_service.pronto(db)[0]:
        falhas = relatorios_agendados.mandar(db, user, planta_id, f, envio).falhas
        audit(db, user, "enviar_relatorio", "relatorio", None, ip=_ip(request), diff={**diff, "falhas": falhas})
        db.commit()
        if len(falhas) == len(body.emails):
            raise HTTPException(422, f"O e-mail não saiu. {next(iter(falhas.values()))}")
        return {"na_fila": False, "falhas": falhas}
    # Gera uma vez para recusar já o relatório que não dá para montar.
    relatorios_agendados.gerar(db, user, planta_id, f)
    if len(relatorios_agendados.fila(db, user)) >= MAX_NA_FILA:
        raise HTTPException(422, f"Você já tem {MAX_NA_FILA} envios na fila. Exclua algum em Agendamentos.")
    db.add(f)
    audit(db, user, "enviar_relatorio", "relatorio", None, ip=_ip(request), diff={**diff, "na_fila": True})
    db.commit()
    return {"na_fila": True, "falhas": {}}


@router.delete("/fila/{envio_id}", status_code=204)
def tirar_da_fila(envio_id: int, db: Session = Depends(get_db), user: Usuario = Depends(_usuario)) -> None:
    f = db.get(FiltroSalvo, envio_id)
    if f is None or f.usuario_id != user.id or f.tipo != relatorios_agendados.TIPO_FILA:
        raise HTTPException(404, "Esse envio não está mais na fila.")
    db.delete(f)
    db.commit()
