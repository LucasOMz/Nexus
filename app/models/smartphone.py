"""Extensão de domínio Smartphone — celulares e tablets da empresa."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    Date,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, BaseModel

if TYPE_CHECKING:
    from app.models.core import Ativo


class AtivoSmartphone(Base):
    """Relacionamento 1:1 com `Ativo` (ativo_id é PK e FK).

    PIN, mensagens e localização do aparelho não são guardados. A senha do e-mail
    da conta fica cifrada e só sai por `POST /ativos/{id}/senha-email`.
    """

    __tablename__ = "ativos_smartphone"

    ativo_id: Mapped[int] = mapped_column(ForeignKey("ativos.id", ondelete="CASCADE"), primary_key=True)
    # smartphone | tablet
    tipo: Mapped[str] = mapped_column(String(20), default="smartphone", nullable=False)
    # Só os 15 dígitos. Vazio no tablet sem chip e no aparelho trazido de Computadores.
    imei1: Mapped[str | None] = mapped_column(String(15), index=True)
    imei2: Mapped[str | None] = mapped_column(String(15), index=True)
    armazenamento_gb: Mapped[int | None] = mapped_column(Integer)
    cor: Mapped[str | None] = mapped_column(String(40))
    so: Mapped[str | None] = mapped_column(String(120))
    # O que foi entregue junto: ["Carregador", "Capa"]
    acessorios: Mapped[list | None] = mapped_column(JSON)
    # A conta do aparelho. É de quem está com ele: some quando ele é devolvido.
    email_dono: Mapped[str | None] = mapped_column(String(160))
    senha_email_cifrada: Mapped[bytes | None] = mapped_column(LargeBinary)
    senha_email_versao: Mapped[int | None] = mapped_column(Integer)

    @property
    def tem_senha_email(self) -> bool:
        return bool(self.senha_email_cifrada)

    ativo: Mapped["Ativo"] = relationship(back_populates="smartphone")
    # Só leitura: colocar e tirar a linha passa por `services/linhas.py`.
    linha: Mapped[LinhaMovel | None] = relationship(
        primaryjoin="and_(foreign(LinhaMovel.ativo_id) == AtivoSmartphone.ativo_id, LinhaMovel.deleted_at.is_(None))",
        viewonly=True, uselist=False,
    )


class LinhaMovel(BaseModel, Base):
    """Uma linha da empresa: o número, o chip e o plano. Sem aparelho, está guardada."""

    __tablename__ = "linhas_moveis"
    __table_args__ = (
        # O número pode voltar depois que a linha é excluída.
        Index("uq_linhas_moveis_numero", "numero", unique=True, postgresql_where=text("deleted_at IS NULL"),
              sqlite_where=text("deleted_at IS NULL")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    planta_id: Mapped[int] = mapped_column(ForeignKey("plantas.id"), index=True)
    # Só dígitos, com DDD.
    numero: Mapped[str] = mapped_column(String(15))
    operadora: Mapped[str] = mapped_column(String(80))
    plano: Mapped[str | None] = mapped_column(String(80))
    chip_final: Mapped[str | None] = mapped_column(String(6))
    valor_mensal: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    observacoes: Mapped[str | None] = mapped_column(Text)
    # Um aparelho tem no máximo uma linha.
    ativo_id: Mapped[int | None] = mapped_column(ForeignKey("ativos.id", ondelete="SET NULL"), unique=True)
    # No aparelho, ou guardada, desde quando.
    desde: Mapped[date | None] = mapped_column(Date)
