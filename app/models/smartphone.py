"""Extensão de domínio Smartphone — celulares e tablets da empresa."""
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import JSON, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.core import Ativo


class AtivoSmartphone(Base):
    """Relacionamento 1:1 com `Ativo` (ativo_id é PK e FK).

    Senha, PIN, mensagens e localização do aparelho não são guardados.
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

    ativo: Mapped["Ativo"] = relationship(back_populates="smartphone")
