"""Grupos e exceções de acesso por planta."""
from sqlalchemy import JSON, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, BaseModel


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
