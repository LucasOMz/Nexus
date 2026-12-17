"""Aviso guardado por usuário: o que o Nexus contou, quando, e o que a pessoa fez.

Os avisos nascem do estado do sistema (empréstimo atrasado, impressora sem
resposta, transferência esperando). Guardar cada um por usuário dá à tela o
que o cálculo na hora não tem: **quando** apareceu, se já foi **lido**, se foi
**silenciado** e o **histórico** do que já se resolveu.

`chave` identifica o fato ("emprestimo_atrasado:42"). O mesmo fato não vira
dois avisos: enquanto continua verdadeiro, o registro só é atualizado.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def _agora() -> datetime:
    return datetime.now(timezone.utc)


class AvisoUsuario(Base):
    __tablename__ = "avisos_usuario"
    __table_args__ = (UniqueConstraint("usuario_id", "chave", name="uq_aviso_usuario_chave"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"), index=True, nullable=False)
    chave: Mapped[str] = mapped_column(String(120), nullable=False)
    # O tipo do catálogo de e-mail (emprestimo_atrasado, toner_baixo…) ou um
    # tipo só da tela (impressora_sem_resposta, contagem_aprovada).
    tipo: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    nivel: Mapped[str] = mapped_column(String(12), default="info", nullable=False)
    titulo: Mapped[str] = mapped_column(String(200), nullable=False)
    detalhe: Mapped[str | None] = mapped_column(Text)
    rota: Mapped[str | None] = mapped_column(String(200))
    acao: Mapped[str | None] = mapped_column(String(60))
    # Pede que a pessoa faça algo (aprovar, devolver, repor) — e não só saiba.
    pede_acao: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora, nullable=False, index=True)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora, nullable=False)
    # Quando o fato deixou de ser verdade (devolveram, aprovaram, voltou a responder).
    resolvido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    silenciado_ate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
