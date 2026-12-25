"""Funcionários da empresa, copiados do AD só para consulta.

Não são contas do Nexus: quem entra no sistema é `Usuario`. Aqui ficam as
pessoas que podem ter um equipamento no nome, para o RH e a TI procurarem.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.core import Planta


class OuFuncionarios(TimestampMixin, Base):
    """Uma pasta (OU) do AD e a planta que ela alimenta."""

    __tablename__ = "ous_funcionarios"

    id: Mapped[int] = mapped_column(primary_key=True)
    caminho: Mapped[str] = mapped_column(String(500), nullable=False)
    # "ativos" ou "desligados". Desligados não têm planta: vale a última da pessoa.
    tipo: Mapped[str] = mapped_column(String(12), nullable=False)
    planta_id: Mapped[int | None] = mapped_column(ForeignKey("plantas.id"), index=True)
    planta: Mapped[Planta | None] = relationship()
    # Quantas pessoas vieram na última leitura aplicada.
    pessoas: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # nova | ok | vazia | encolheu | erro
    situacao: Mapped[str] = mapped_column(String(12), default="nova", nullable=False)
    mensagem: Mapped[str | None] = mapped_column(Text)
    # Quantas vieram na leitura que a trava segurou.
    pessoas_lidas: Mapped[int | None] = mapped_column(Integer)


class Funcionario(TimestampMixin, Base):
    __tablename__ = "funcionarios"

    id: Mapped[int] = mapped_column(primary_key=True)
    # objectGUID: não muda quando a pessoa troca de nome, de login ou de OU.
    guid: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)
    nome: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    login: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    matricula: Mapped[str | None] = mapped_column(String(60), index=True)
    email: Mapped[str | None] = mapped_column(String(200))
    departamento: Mapped[str | None] = mapped_column(String(200))
    # Nome, login, matrícula e e-mail sem acento, para a busca.
    busca: Mapped[str] = mapped_column(Text, default="", nullable=False)
    planta_id: Mapped[int | None] = mapped_column(ForeignKey("plantas.id"), index=True)
    planta: Mapped[Planta | None] = relationship()
    ou_id: Mapped[int | None] = mapped_column(ForeignKey("ous_funcionarios.id", ondelete="SET NULL"), index=True)
    # ativo | desligado | nao_encontrado
    situacao: Mapped[str] = mapped_column(String(16), default="ativo", nullable=False, index=True)
    situacao_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Já estava desligada quando entrou na lista: a data real não é conhecida.
    ja_desligado: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class SincronizacaoFuncionarios(Base):
    """Horário e resultado da última sincronização (linha única, id=1)."""

    __tablename__ = "sincronizacao_funcionarios"

    id: Mapped[int] = mapped_column(primary_key=True)
    # diaria | uteis | manual
    frequencia: Mapped[str] = mapped_column(String(10), default="diaria", nullable=False)
    hora: Mapped[str] = mapped_column(String(5), default="03:00", nullable=False)
    # Só vale horário depois disto: salvar a tela à tarde não dispara o das 3h.
    agendada_desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Preenchido enquanto roda; é a trava entre processos.
    rodando_desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tentativa_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sucesso_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duracao_s: Mapped[float | None] = mapped_column(Float)
    novos: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    atualizados: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    desligados: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    nao_encontrados: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    erro: Mapped[str | None] = mapped_column(Text)
