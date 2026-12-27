"""Extensão de domínio Infraestrutura — switches, servidores, nobreaks, racks e afins."""
from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.core import Ativo


class AtivoInfra(Base):
    """Relacionamento 1:1 com `Ativo` (ativo_id é PK e FK)."""

    __tablename__ = "ativos_infra"

    ativo_id: Mapped[int] = mapped_column(ForeignKey("ativos.id", ondelete="CASCADE"), primary_key=True)
    # Uma das chaves de `services/infraestrutura.TIPOS`.
    tipo: Mapped[str] = mapped_column(String(20), default="outro", nullable=False, index=True)
    # Como a equipe chama: "Switch da expedição".
    nome: Mapped[str | None] = mapped_column(String(120))
    ip: Mapped[str | None] = mapped_column(String(45), index=True)
    mac: Mapped[str | None] = mapped_column(String(17), index=True)
    firmware: Mapped[str | None] = mapped_column(String(120))
    # Onde está no rack. `rack_u` é a posição mais baixa que o equipamento ocupa.
    rack_id: Mapped[int | None] = mapped_column(ForeignKey("ativos.id", ondelete="SET NULL"), index=True)
    rack_u: Mapped[int | None] = mapped_column(Integer)
    # No rack, quantas posições ele tem; nos demais, quantas ocupam.
    altura_u: Mapped[int | None] = mapped_column(Integer)
    # Nobreak ou régua em que está ligado.
    energia_id: Mapped[int | None] = mapped_column(ForeignKey("ativos.id", ondelete="SET NULL"), index=True)
    peso_kg: Mapped[float | None] = mapped_column(Float)
    consumo_w: Mapped[int | None] = mapped_column(Integer)
    suporte_empresa: Mapped[str | None] = mapped_column(String(120))
    suporte_telefone: Mapped[str | None] = mapped_column(String(40))
    suporte_contrato: Mapped[str | None] = mapped_column(String(60))
    suporte_ate: Mapped[date | None] = mapped_column(Date)
    # Os campos que só existem naquele tipo (portas, baterias, discos...).
    dados: Mapped[dict | None] = mapped_column(JSON)

    ativo: Mapped["Ativo"] = relationship(back_populates="infra", foreign_keys=[ativo_id])


class PortaInfra(TimestampMixin, Base):
    """Uma porta de switch, roteador, firewall ou patch panel.

    O que a pessoa preenche e o que a descoberta lê ficam em colunas
    separadas: a leitura nunca apaga o que foi digitado.
    """

    __tablename__ = "portas_infra"
    __table_args__ = (UniqueConstraint("ativo_id", "numero", name="uq_portas_infra_numero"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    ativo_id: Mapped[int] = mapped_column(ForeignKey("ativos.id", ondelete="CASCADE"), index=True)
    numero: Mapped[int] = mapped_column(Integer)
    # --- preenchido na mão
    ligado_em_id: Mapped[int | None] = mapped_column(ForeignKey("ativos.id", ondelete="SET NULL"), index=True)
    # Para o que não é cadastrado: "Telefone da recepção".
    ligado_em_texto: Mapped[str | None] = mapped_column(String(120))
    ponto: Mapped[str | None] = mapped_column(String(60))
    vlan: Mapped[int | None] = mapped_column(Integer)
    observacao: Mapped[str | None] = mapped_column(String(200))
    desativada: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # --- lido do equipamento
    lida_nome: Mapped[str | None] = mapped_column(String(80))
    lida_em_uso: Mapped[bool | None] = mapped_column(Boolean)
    lida_velocidade: Mapped[int | None] = mapped_column(Integer)
    lida_vlan: Mapped[int | None] = mapped_column(Integer)
    lida_ligado_em_id: Mapped[int | None] = mapped_column(ForeignKey("ativos.id", ondelete="SET NULL"), index=True)
    lida_vizinho: Mapped[str | None] = mapped_column(String(160))
    lida_macs: Mapped[list | None] = mapped_column(JSON)
    lida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DescobertaInfra(TimestampMixin, Base):
    """A descoberta automática de uma planta. Nasce desligada."""

    __tablename__ = "infra_descoberta"

    planta_id: Mapped[int] = mapped_column(ForeignKey("plantas.id", ondelete="CASCADE"), primary_key=True)
    ligada: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # O switch por onde começa.
    endereco: Mapped[str | None] = mapped_column(String(45))
    comunidade_cifrada: Mapped[bytes | None] = mapped_column(LargeBinary)
    comunidade_versao: Mapped[int | None] = mapped_column(Integer)
    # Nulo: só quando alguém pede.
    intervalo_horas: Mapped[int | None] = mapped_column(Integer)
    lendo_desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ultima_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ultimo_erro: Mapped[str | None] = mapped_column(Text)


class AchadoInfra(TimestampMixin, Base):
    """Um equipamento de rede visto pela descoberta. Só vira cadastro se alguém aprovar."""

    __tablename__ = "infra_achados"
    __table_args__ = (UniqueConstraint("planta_id", "ip", name="uq_infra_achados_ip"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    planta_id: Mapped[int] = mapped_column(ForeignKey("plantas.id", ondelete="CASCADE"), index=True)
    ip: Mapped[str] = mapped_column(String(45))
    tipo: Mapped[str] = mapped_column(String(20), default="switch", nullable=False)
    nome: Mapped[str | None] = mapped_column(String(160))
    descricao: Mapped[str | None] = mapped_column(String(300))
    numero_serie: Mapped[str | None] = mapped_column(String(120))
    mac: Mapped[str | None] = mapped_column(String(17))
    portas: Mapped[int | None] = mapped_column(Integer)
    respondeu: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ignorado: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ativo_id: Mapped[int | None] = mapped_column(ForeignKey("ativos.id", ondelete="SET NULL"), index=True)
    visto_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
