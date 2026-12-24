"""E-mail do sistema: a conta de envio, os avisos de cada objeto e o que já saiu.

`avisos_email` diz quem recebe e quando, por empréstimo, transferência,
contrato ou impressora. `emails_enviados` evita repetir o mesmo aviso.

`templates_notificacao` e `preferencias_notificacao` eram a configuração
antiga, por aviso e por técnico. Nada mais as lê; ficam para não apagar dado
de quem atualiza.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def _agora() -> datetime:
    return datetime.now(timezone.utc)


class ConfiguracaoSMTP(Base):
    """A conta de envio do sistema.

    Linha única (`id = 1`). Não é por planta de propósito: o servidor de
    e-mail é da empresa, e multiplicar a configuração por unidade só criaria
    divergência — um dia uma planta envia e outra não, e ninguém sabe por quê.
    """

    __tablename__ = "config_smtp"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    ativo: Mapped[bool] = mapped_column(Boolean, default=False)

    host: Mapped[str | None] = mapped_column(String(200))
    porta: Mapped[int] = mapped_column(Integer, default=587)
    # "tls" (STARTTLS, porta 587) · "ssl" (porta 465) · "nenhuma" (porta 25)
    seguranca: Mapped[str] = mapped_column(String(12), default="tls")

    usuario: Mapped[str | None] = mapped_column(String(200))

    # A senha é segredo: cifrada em repouso, com a mesma chave mestra das
    # licenças. Ficar em claro no banco faria o backup do banco ser também o
    # backup da credencial de e-mail da empresa.
    senha_cifrada: Mapped[bytes | None] = mapped_column(LargeBinary)
    senha_versao: Mapped[int | None] = mapped_column(Integer)

    remetente_email: Mapped[str | None] = mapped_column(String(200))
    remetente_nome: Mapped[str] = mapped_column(String(120), default="Nexus")
    responder_para: Mapped[str | None] = mapped_column(String(200))

    # Prefixo que entra em todo assunto — ajuda a criar regra na caixa de
    # entrada ("se começa com [Nexus], move para Notificações").
    assunto_prefixo: Mapped[str] = mapped_column(String(40), default="[Nexus]")

    # A mensagem padrão, que veste todo e-mail do sistema. Nulo = texto de fábrica.
    saudacao: Mapped[str | None] = mapped_column(String(200))
    assinatura: Mapped[str | None] = mapped_column(Text)

    # A assinatura com logo (`services/email_assinatura.py`). Nulo = desligada.
    assinatura_email: Mapped[dict | None] = mapped_column(JSON)
    # PNG já reduzido. Nulo = logo do Nexus.
    assinatura_logo: Mapped[bytes | None] = mapped_column(LargeBinary)

    # Horário em que os avisos podem sair.
    hora_inicio: Mapped[int] = mapped_column(Integer, default=7)
    hora_fim: Mapped[int] = mapped_column(Integer, default=19)

    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora)
    atualizado_por_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuarios.id", ondelete="SET NULL")
    )


class TemplateNotificacao(Base):
    """Sem uso: o texto por aviso da configuração antiga."""

    __tablename__ = "templates_notificacao"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chave: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    assunto: Mapped[str | None] = mapped_column(String(300))
    corpo: Mapped[str | None] = mapped_column(Text)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora)
    atualizado_por_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuarios.id", ondelete="SET NULL")
    )


class PreferenciaNotificacao(Base):
    """Sem uso: o que cada técnico recebia na configuração antiga."""

    __tablename__ = "preferencias_notificacao"
    __table_args__ = (
        UniqueConstraint("usuario_id", "chave", name="uq_preferencia_usuario_chave"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    usuario_id: Mapped[int] = mapped_column(
        ForeignKey("usuarios.id", ondelete="CASCADE"), index=True
    )
    chave: Mapped[str] = mapped_column(String(60), index=True)

    ativo: Mapped[bool] = mapped_column(Boolean, default=True)

    # imediata · diaria · semanal · desligada
    frequencia: Mapped[str] = mapped_column(String(12), default="diaria")

    # Hora local (0–23) em que o resumo sai, para as frequências agrupadas.
    # "Imediata" ignora este campo.
    hora: Mapped[int] = mapped_column(Integer, default=8)

    # Dias da semana para "semanal": "1,3,5" (ISO, segunda = 1).
    dias_semana: Mapped[str | None] = mapped_column(String(20))

    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora)


class EmailEnviado(Base):
    """O que já saiu, para não repetir.

    `(chave, referencia, destinatario)` identifica um aviso: a devolução do
    empréstimo 42, com aquele prazo, para aquele endereço.
    """

    __tablename__ = "emails_enviados"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    usuario_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuarios.id", ondelete="CASCADE"), index=True
    )
    chave: Mapped[str] = mapped_column(String(60), index=True)
    referencia: Mapped[str | None] = mapped_column(String(80), index=True)

    destinatario: Mapped[str] = mapped_column(String(200))
    assunto: Mapped[str] = mapped_column(String(300))
    resumo: Mapped[str | None] = mapped_column(Text)

    enviado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_agora, index=True
    )

    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    erro: Mapped[str | None] = mapped_column(Text)


class AvisoEmail(Base):
    """Quem recebe os e-mails de um empréstimo, transferência, contrato ou impressora, e quando.

    Uma linha por objeto. Sem linha, o objeto não manda e-mail: o aviso fica
    só no sino.
    """

    __tablename__ = "avisos_email"
    __table_args__ = (UniqueConstraint("tipo", "referencia_id", name="uq_aviso_email_objeto"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # emprestimo · transferencia · contrato · impressora
    tipo: Mapped[str] = mapped_column(String(20))
    referencia_id: Mapped[int] = mapped_column(Integer)
    # O formato de cada tipo está em `services/avisos_email.py`.
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    # Só impressora: o que está baixo agora e desde quando, para avisar uma vez por queda.
    estado: Mapped[dict] = mapped_column(JSON, default=dict)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora)
    atualizado_por_id: Mapped[int | None] = mapped_column(
        ForeignKey("usuarios.id", ondelete="SET NULL"), index=True
    )
