"""Pedido de devolução de quem está saindo da empresa.

O RH abre o pedido e a TI confere cada equipamento. O nome e o equipamento
ficam copiados aqui para o comprovante continuar igual depois que o cadastro
mudar. O motivo da saída não é registrado.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.core import Ativo, Planta, Usuario
from app.models.funcionario import Funcionario


class Desligamento(TimestampMixin, Base):
    __tablename__ = "desligamentos"
    # Uma pessoa não tem dois pedidos abertos.
    __table_args__ = (Index("uq_desligamento_aberto", "funcionario_id", unique=True,
                            postgresql_where=text("status = 'aberto'"), sqlite_where=text("status = 'aberto'")),)

    id: Mapped[int] = mapped_column(primary_key=True)
    funcionario_id: Mapped[int] = mapped_column(ForeignKey("funcionarios.id"), index=True, nullable=False)
    planta_id: Mapped[int] = mapped_column(ForeignKey("plantas.id"), index=True, nullable=False)
    nome: Mapped[str] = mapped_column(String(200), nullable=False)
    login: Mapped[str | None] = mapped_column(String(120))
    matricula: Mapped[str | None] = mapped_column(String(60))
    departamento: Mapped[str | None] = mapped_column(String(200))

    # aberto | concluido | cancelado
    status: Mapped[str] = mapped_column(String(12), default="aberto", nullable=False, index=True)
    # Vazio quando foi a TI que começou, sem pedido do RH.
    saida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # pessoa | gestor | rh
    quem_entrega: Mapped[str] = mapped_column(String(10), default="pessoa", nullable=False)
    recado: Mapped[str | None] = mapped_column(Text)
    pedido_do_rh: Mapped[bool] = mapped_column(default=True, nullable=False)
    aberto_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id", ondelete="SET NULL"))
    # Última vez que o RH mudou a data ou o horário.
    remarcado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    encerrado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    encerrado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id", ondelete="SET NULL"))
    # Preenchida quando a TI encerra faltando equipamento.
    justificativa: Mapped[str | None] = mapped_column(Text)

    funcionario: Mapped[Funcionario] = relationship()
    planta: Mapped[Planta] = relationship()
    aberto_por: Mapped[Usuario | None] = relationship(foreign_keys=[aberto_por_id])
    encerrado_por: Mapped[Usuario | None] = relationship(foreign_keys=[encerrado_por_id])
    itens: Mapped[list[DesligamentoItem]] = relationship(
        back_populates="desligamento", cascade="all, delete-orphan", order_by="DesligamentoItem.id")


class DesligamentoItem(TimestampMixin, Base):
    __tablename__ = "desligamento_itens"

    id: Mapped[int] = mapped_column(primary_key=True)
    desligamento_id: Mapped[int] = mapped_column(ForeignKey("desligamentos.id", ondelete="CASCADE"), index=True, nullable=False)
    # Vazio no item que o RH escreveu à mão (um headset, um carregador).
    ativo_id: Mapped[int | None] = mapped_column(ForeignKey("ativos.id"), index=True)
    nome: Mapped[str] = mapped_column(String(200), nullable=False)
    tipo: Mapped[str | None] = mapped_column(String(160))
    patrimonio: Mapped[str | None] = mapped_column(String(120))
    numero_serie: Mapped[str | None] = mapped_column(String(160))
    # termo | sem_assinatura | emprestimo | rh
    origem: Mapped[str] = mapped_column(String(16), nullable=False)
    desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # pendente | devolvido | dano | faltando | fora (saiu do nome da pessoa por outro caminho)
    situacao: Mapped[str] = mapped_column(String(12), default="pendente", nullable=False)
    observacao: Mapped[str | None] = mapped_column(Text)
    # [{"rotulo": "Carregador", "ok": true}]
    acessorios: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    lido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    conferido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    conferido_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id", ondelete="SET NULL"))
    manutencao_id: Mapped[int | None] = mapped_column(ForeignKey("manutencoes.id"))

    desligamento: Mapped[Desligamento] = relationship(back_populates="itens")
    ativo: Mapped[Ativo | None] = relationship()
    conferido_por: Mapped[Usuario | None] = relationship()
