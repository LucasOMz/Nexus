"""Perfis de acesso e o acesso de cada pessoa por planta."""
from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, BaseModel


class PerfilAcesso(BaseModel, Base):
    """Modelo pronto de permissões. Mudou o perfil, muda para quem o usa."""

    __tablename__ = "perfis_acesso"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Só os perfis que nascem com o sistema têm chave; eles não são excluídos.
    chave: Mapped[str | None] = mapped_column(String(40), unique=True)
    nome: Mapped[str] = mapped_column(String(120))
    descricao: Mapped[str | None] = mapped_column(Text)
    permissoes: Mapped[dict] = mapped_column(JSON, default=dict)


class AcessoUsuario(Base):
    """O perfil da pessoa em uma planta. `planta_id` nulo = todas as plantas."""

    __tablename__ = "acessos_usuario"
    __table_args__ = (UniqueConstraint("usuario_id", "planta_id", name="uq_acessos_usuario_planta"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"), index=True)
    planta_id: Mapped[int | None] = mapped_column(ForeignKey("plantas.id", ondelete="CASCADE"), index=True)
    perfil_id: Mapped[int] = mapped_column(ForeignKey("perfis_acesso.id"), index=True)
    # Só o que é diferente do perfil: {"niveis": {...}, "especiais": {...}, "inventarios": [...]}
    mudancas: Mapped[dict] = mapped_column(JSON, default=dict)
    perfil: Mapped[PerfilAcesso] = relationship(lazy="joined", innerjoin=True)


# As três tabelas abaixo são da versão anterior. O sistema só as lê, uma vez,
# para converter cada conta (`app/services/conversao_acessos.py`).
class GrupoAcesso(BaseModel, Base):
    __tablename__ = "grupos_acesso"

    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(120))
    descricao: Mapped[str | None] = mapped_column(Text)
    regras: Mapped[list[dict]] = mapped_column(JSON, default=list)


class UsuarioGrupoAcesso(Base):
    __tablename__ = "usuarios_grupos_acesso"

    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"), primary_key=True)
    grupo_id: Mapped[int] = mapped_column(ForeignKey("grupos_acesso.id", ondelete="CASCADE"), primary_key=True, index=True)


class AjusteAcessoUsuario(Base):
    __tablename__ = "ajustes_acesso_usuario"

    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"), primary_key=True)
    ajustes: Mapped[list[dict]] = mapped_column(JSON, default=list)
