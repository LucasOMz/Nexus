"""O link de convidado do modo TV: abre só as telas escolhidas, sem login."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class LinkTV(Base):
    __tablename__ = "links_tv"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"), index=True, nullable=False)
    nome: Mapped[str] = mapped_column(String(60), nullable=False)
    # O código é achado pelo resumo. A cópia cifrada só serve para o dono copiar o link de novo.
    codigo_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    codigo_cifrado: Mapped[str] = mapped_column(Text, nullable=False)
    # Quais telas da sequência aparecem. Vazio = todas, inclusive as que entrarem depois.
    telas: Mapped[list[str] | None] = mapped_column(JSON)
    # A planta em uso quando o link foi criado (vazio = todas as que o dono vê).
    planta_id: Mapped[int | None] = mapped_column(ForeignKey("plantas.id", ondelete="CASCADE"))
    pessoas: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    valores: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    expira_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    visto_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    visto_ip: Mapped[str | None] = mapped_column(String(64))
