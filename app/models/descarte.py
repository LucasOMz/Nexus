"""Lote de descarte: vários equipamentos, um destino e um certificado.

O lote nasce em rascunho. Cada item registra o que foi feito com os dados
(apagamento com método e data, destruição física do disco, ou não se aplica
para quem não guarda dados). Quando todos os itens estão tratados e o destino
tem o que o motivo exige, o lote é emitido: os ativos saem do patrimônio
(status descartado) e o certificado fica guardado com o selo.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, BaseModel

TRATAMENTOS = ("apagamento", "destruicao", "nao_aplica")


class LoteDescarte(BaseModel, Base):
    __tablename__ = "lotes_descarte"

    id: Mapped[int] = mapped_column(primary_key=True)
    planta_id: Mapped[int | None] = mapped_column(ForeignKey("plantas.id"), index=True)
    # DSC-AAAA-NNN: sequencial por ano, legível ao telefone e no papel.
    numero: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    # rascunho | emitido | cancelado
    status: Mapped[str] = mapped_column(String(20), default="rascunho", nullable=False, index=True)
    motivo: Mapped[str] = mapped_column(String(20), default="sucata", nullable=False)

    destinador_nome: Mapped[str | None] = mapped_column(String(160))
    destinador_cnpj: Mapped[str | None] = mapped_column(String(20))
    destinador_documento: Mapped[str | None] = mapped_column(String(30))
    destinador_licenca: Mapped[str | None] = mapped_column(String(80))
    documento_fiscal: Mapped[str | None] = mapped_column(String(60))
    numero_ocorrencia: Mapped[str | None] = mapped_column(String(60))
    observacoes: Mapped[str | None] = mapped_column(Text)

    criado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    emitido_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    emitido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # O certificado como foi emitido, com o selo (hash) que denuncia alteração.
    certificado: Mapped[dict | None] = mapped_column(JSON)

    itens: Mapped[list[ItemDescarte]] = relationship(
        back_populates="lote", cascade="all, delete-orphan", order_by="ItemDescarte.id")


class ItemDescarte(BaseModel, Base):
    __tablename__ = "itens_descarte"

    id: Mapped[int] = mapped_column(primary_key=True)
    lote_id: Mapped[int] = mapped_column(ForeignKey("lotes_descarte.id", ondelete="CASCADE"), nullable=False, index=True)
    ativo_id: Mapped[int] = mapped_column(ForeignKey("ativos.id"), nullable=False, index=True)
    # apagamento | destruicao | nao_aplica
    tratamento: Mapped[str | None] = mapped_column(String(20))
    metodo: Mapped[str | None] = mapped_column(String(80))
    tratado_em: Mapped[date | None] = mapped_column(Date)
    peso_kg: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    # Fotografia na emissão: o valor contábil que saiu do patrimônio.
    valor_contabil: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))

    lote: Mapped[LoteDescarte] = relationship(back_populates="itens")
    ativo = relationship("Ativo")
