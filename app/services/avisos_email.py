"""Avisos por e-mail de cada empréstimo, transferência, contrato e impressora.

A escolha de quem recebe e quando fica no próprio objeto, feita na tela dele.
O envio é de `notificacoes_email`.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.core import FiltroSalvo, Usuario
from app.models.notificacao import AvisoEmail
from app.services import email_service, relatorios_agendados
from app.services.relatorios_agendados import Email, Emails

MAX_DESTINATARIOS = 20
Dias = Annotated[int, Field(ge=1, le=365)]


class _Avisos(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ativo: bool = True
    emails: Emails = Field(default_factory=list, max_length=MAX_DESTINATARIOS)

    def _alguem_recebe(self) -> bool:
        return bool(self.emails)

    @model_validator(mode="after")
    def _precisa_de_email(self):
        if self.ativo and not self._alguem_recebe():
            raise ValueError("Informe ao menos um e-mail para os avisos, ou desligue os avisos.")
        return self


class AvisosEmprestimo(_Avisos):
    # `emails` são os da TI. A pessoa recebe no e-mail da conta dela, ou no
    # digitado, quando o empréstimo é para alguém sem conta.
    pessoa: bool = True
    pessoa_email: Email | None = None
    ti: bool = True
    antes: Dias | None = 3
    no_dia: bool = True
    atraso: Dias | None = 1

    def _alguem_recebe(self) -> bool:
        if self.ti and not self.emails:
            return False
        return self.ti or self.pessoa


class AvisosTransferencia(_Avisos):
    aprovacao: bool = True
    decisao: bool = True
    envio: bool = True
    recebimento: bool = True


class AvisosContrato(_Avisos):
    antes: Dias | None = 30
    lembrete: Dias | None = 7
    ultimo_dia: bool = True


class AvisosImpressora(_Avisos):
    toner: Annotated[int, Field(ge=1, le=99)] | None = 15
    estoque: bool = True
    pecas: bool = True


TIPOS: dict[str, type[_Avisos]] = {
    "emprestimo": AvisosEmprestimo,
    "transferencia": AvisosTransferencia,
    "contrato": AvisosContrato,
    "impressora": AvisosImpressora,
}


def linha(db: Session, tipo: str, referencia_id: int) -> AvisoEmail | None:
    return db.scalar(select(AvisoEmail).where(AvisoEmail.tipo == tipo, AvisoEmail.referencia_id == referencia_id))


def guardar(db: Session, user: Usuario, tipo: str, referencia_id: int, avisos: _Avisos) -> None:
    """Cria ou troca os avisos do objeto. Quem chama registra na auditoria e confirma."""
    a = linha(db, tipo, referencia_id)
    if a is None:
        a = AvisoEmail(tipo=tipo, referencia_id=referencia_id, estado={})
        db.add(a)
    a.config = avisos.model_dump()
    a.atualizado_em = datetime.now(timezone.utc)
    a.atualizado_por_id = user.id


def padrao(db: Session, user: Usuario, tipo: str) -> dict[str, Any]:
    """Com que valores a tela abre: o que a pessoa usou por último neste tipo, ou tudo ligado."""
    emails = relatorios_agendados.do_usuario(db, user)["emails"]
    ultimo = db.scalar(select(AvisoEmail).where(AvisoEmail.tipo == tipo, AvisoEmail.atualizado_por_id == user.id)
                       .order_by(AvisoEmail.atualizado_em.desc(), AvisoEmail.id.desc()).limit(1))
    if ultimo is not None:
        config = {**ultimo.config}
        # O e-mail da pessoa é daquele empréstimo, não do próximo.
        if "pessoa_email" in config:
            config["pessoa_email"] = None
        if config["emails"] or config["ativo"]:
            # Desligado uma vez não desliga os próximos.
            return {**config, "ativo": True}
    return TIPOS[tipo].model_construct(emails=emails[:1]).model_dump()


def para_tela(db: Session, user: Usuario, tipo: str, referencia_id: int | None = None) -> dict[str, Any]:
    """Os avisos do objeto (ou os iniciais), os e-mails guardados da pessoa e se o SMTP está pronto."""
    a = linha(db, tipo, referencia_id) if referencia_id else None
    return {
        "avisos": a.config if a else padrao(db, user, tipo),
        "configurado": a is not None,
        "emails": relatorios_agendados.do_usuario(db, user)["emails"],
        "email_pronto": email_service.pronto(db)[0],
    }


def guardar_emails(db: Session, user: Usuario, emails: list[str]) -> None:
    """Troca a lista de endereços da pessoa, a mesma em Relatórios e nos avisos."""
    f = relatorios_agendados.lista_de_emails(db, user)
    if f is None:
        f = FiltroSalvo(usuario_id=user.id, nome="E-mails", tipo=relatorios_agendados.TIPO_EMAILS)
        db.add(f)
    f.filtros = {"emails": emails}
