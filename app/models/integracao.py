"""Credenciais da API de integração e referências externas de chamados."""
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, TimestampMixin


class CredencialIntegracao(CreatedAtMixin, Base):
    __tablename__ = "credenciais_integracao"

    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(100))
    segredo_hash: Mapped[str] = mapped_column(String(64), unique=True)
    prefixo: Mapped[str] = mapped_column(String(16))
    permissoes: Mapped[list[str]] = mapped_column(JSON)
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revogado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChamadoIntegracao(TimestampMixin, Base):
    __tablename__ = "chamados_integracao"
    __table_args__ = (UniqueConstraint("ativo_id", "referencia", name="uq_chamado_integracao_ativo_ref"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    ativo_id: Mapped[int] = mapped_column(ForeignKey("ativos.id", ondelete="CASCADE"))
    referencia: Mapped[str] = mapped_column(String(100))
    titulo: Mapped[str | None] = mapped_column(String(200))
    situacao: Mapped[str | None] = mapped_column(String(60))
    url: Mapped[str | None] = mapped_column(String(2048))
