"""Perfis de acesso e o que cada pessoa pode fazer em cada planta."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.deps import get_current_user, require_admin
from app.core.permissoes import (
    AREAS,
    ESPECIAIS,
    INVENTARIOS,
    MODULOS,
    NIVEL_MAXIMO,
    acessa_todas_as_plantas,
    aplicar_mudancas,
    normalizar,
)
from app.database import get_db
from app.models.acesso import AcessoUsuario, PerfilAcesso
from app.models.core import Planta, Usuario
from app.schemas.common import MudancasAcesso
from app.services import acesso_usuario as acesso
from app.services.audit_service import audit

router = APIRouter(prefix="/acessos", tags=["acessos"])


class Permissoes(MudancasAcesso):
    """Num perfil, os inventários são sempre informados."""

    inventarios: list[Literal["ti", "impressora", "smartphone", "infra"]] = Field(min_length=1, max_length=4)


class PerfilIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    nome: str = Field(min_length=1, max_length=120)
    descricao: str | None = Field(default=None, max_length=300)
    permissoes: Permissoes


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _serializar(perfil: PerfilAcesso, pessoas: int = 0) -> dict[str, Any]:
    return {"id": perfil.id, "chave": perfil.chave, "nome": perfil.nome, "descricao": perfil.descricao,
            "permissoes": normalizar(perfil.permissoes), "pessoas": pessoas}


def _buscar(db: Session, id_: int, *, travar: bool = False) -> PerfilAcesso:
    q = select(PerfilAcesso).where(PerfilAcesso.id == id_, PerfilAcesso.deleted_at.is_(None))
    perfil = db.scalar(q.with_for_update() if travar else q)
    if perfil is None:
        raise HTTPException(404, "Perfil não encontrado.")
    return perfil


def _nome_livre(db: Session, nome: str, exceto: int | None = None) -> None:
    if nome.casefold() == "administrador" or db.scalar(select(PerfilAcesso.id).where(
            func.lower(PerfilAcesso.nome) == nome.lower(), PerfilAcesso.deleted_at.is_(None),
            PerfilAcesso.id != (exceto or 0))):
        raise HTTPException(409, "Já existe um perfil com esse nome.")


@router.get("/me")
def meu_acesso(db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    """As plantas em que a pessoa atua, com o que ela pode fazer em cada uma."""
    if acessa_todas_as_plantas(user):
        return {"plantas": []}
    linhas = acesso.carregar(db, user.id)
    plantas = {p.id: p for p in db.scalars(select(Planta).where(Planta.id.in_([x.planta_id for x in linhas])))}
    linhas.sort(key=lambda x: (x.planta_id != user.planta_id, plantas[x.planta_id].nome))
    return {"plantas": [{"id": x.planta_id, "nome": plantas[x.planta_id].nome, "sigla": plantas[x.planta_id].sigla,
                         "perfil": x.perfil.nome, **acesso.efetivas_da_linha(x)}
                        for x in linhas if plantas[x.planta_id].ativa or x.planta_id == user.planta_id]}


@router.get("/catalogo")
def catalogo(_: Usuario = Depends(require_admin)) -> dict:
    """O que a tela de permissões desenha, na ordem em que desenha."""
    return {
        "areas": [{"nome": nome, "modulos": [{"chave": m, "rotulo": MODULOS[m], "maximo": NIVEL_MAXIMO[m]}
                                             for m in modulos]} for nome, modulos in AREAS],
        "especiais": [{"chave": k, "rotulo": r} for k, r in ESPECIAIS.items()],
        "inventarios": [{"chave": k, "rotulo": r} for k, r in INVENTARIOS.items()],
    }


@router.get("/perfis")
def listar_perfis(db: Session = Depends(get_db), _: Usuario = Depends(require_admin)) -> dict:
    perfis = acesso.perfis_ativos(db)
    db.commit()
    pessoas = Counter(dict(db.execute(
        select(AcessoUsuario.perfil_id, func.count(func.distinct(AcessoUsuario.usuario_id)))
        .join(Usuario, Usuario.id == AcessoUsuario.usuario_id)
        .where(Usuario.deleted_at.is_(None), Usuario.ativo.is_(True)).group_by(AcessoUsuario.perfil_id)).all()))
    admins = db.scalar(select(func.count(Usuario.id)).where(
        Usuario.papel == "admin", Usuario.deleted_at.is_(None), Usuario.ativo.is_(True)))
    return {"perfis": [_serializar(p, pessoas[p.id]) for p in perfis], "administradores": admins}


@router.post("/perfis", status_code=201)
def criar_perfil(body: PerfilIn, request: Request, db: Session = Depends(get_db),
                 admin: Usuario = Depends(require_admin)) -> dict:
    _nome_livre(db, body.nome)
    perfil = PerfilAcesso(nome=body.nome, descricao=body.descricao, permissoes=normalizar(body.permissoes.model_dump()))
    db.add(perfil)
    db.flush()
    audit(db, admin, "criar_perfil_acesso", "perfil_acesso", perfil.id, ip=_ip(request), diff=_serializar(perfil))
    db.commit()
    return _serializar(perfil)


def _impacto(db: Session, perfil: PerfilAcesso, novas: dict[str, Any]) -> list[dict[str, Any]]:
    """Quem ganha e quem perde o quê. Personalização da pessoa continua valendo."""
    linhas = db.execute(
        select(AcessoUsuario, Usuario, Planta).join(Usuario, Usuario.id == AcessoUsuario.usuario_id)
        .outerjoin(Planta, Planta.id == AcessoUsuario.planta_id)
        .where(AcessoUsuario.perfil_id == perfil.id, Usuario.deleted_at.is_(None))
        .order_by(Usuario.nome, Usuario.id, AcessoUsuario.id)).all()
    saida = []
    for linha, user, planta in linhas:
        antes = aplicar_mudancas(perfil.permissoes, linha.mudancas)
        depois = aplicar_mudancas(novas, linha.mudancas)
        mudou = [{"tipo": "nivel", "chave": m, "rotulo": MODULOS[m], "antes": antes["niveis"][m], "depois": depois["niveis"][m]}
                 for m in MODULOS if antes["niveis"][m] != depois["niveis"][m]]
        mudou += [{"tipo": "especial", "chave": k, "rotulo": ESPECIAIS[k], "antes": antes["especiais"][k],
                   "depois": depois["especiais"][k]} for k in ESPECIAIS if antes["especiais"][k] != depois["especiais"][k]]
        mudou += [{"tipo": "inventario", "chave": i, "rotulo": r, "antes": i in antes["inventarios"],
                   "depois": i in depois["inventarios"]} for i, r in INVENTARIOS.items()
                  if (i in antes["inventarios"]) != (i in depois["inventarios"])]
        if mudou:
            saida.append({"usuario_id": user.id, "nome": user.nome, "ativo": user.ativo,
                          "planta": planta.nome if planta else None, "alteracoes": mudou})
    return saida


@router.post("/perfis/{perfil_id}/previa")
def previa_perfil(perfil_id: int, body: PerfilIn, db: Session = Depends(get_db),
                  _: Usuario = Depends(require_admin)) -> dict:
    perfil = _buscar(db, perfil_id)
    _nome_livre(db, body.nome, perfil.id)
    return {"pessoas": _impacto(db, perfil, normalizar(body.permissoes.model_dump()))}


@router.put("/perfis/{perfil_id}")
def salvar_perfil(perfil_id: int, body: PerfilIn, request: Request, db: Session = Depends(get_db),
                  admin: Usuario = Depends(require_admin)) -> dict:
    perfil = _buscar(db, perfil_id, travar=True)
    _nome_livre(db, body.nome, perfil.id)
    antes = _serializar(perfil)
    perfil.nome, perfil.descricao = body.nome, body.descricao
    perfil.permissoes = normalizar(body.permissoes.model_dump())
    audit(db, admin, "alterar_perfil_acesso", "perfil_acesso", perfil.id, ip=_ip(request),
          diff={"antes": antes, "depois": _serializar(perfil)})
    db.commit()
    return _serializar(perfil)


@router.delete("/perfis/{perfil_id}", status_code=204)
def excluir_perfil(perfil_id: int, request: Request, db: Session = Depends(get_db),
                   admin: Usuario = Depends(require_admin)) -> None:
    perfil = _buscar(db, perfil_id, travar=True)
    if perfil.chave:
        raise HTTPException(409, "Este perfil vem com o sistema e não pode ser excluído. Você pode editar.")
    em_uso = db.scalar(select(func.count(func.distinct(AcessoUsuario.usuario_id)))
                       .join(Usuario, Usuario.id == AcessoUsuario.usuario_id)
                       .where(AcessoUsuario.perfil_id == perfil.id, Usuario.deleted_at.is_(None)))
    if em_uso:
        raise HTTPException(409, "Há pessoas com este perfil. Troque o perfil delas antes de excluir.")
    perfil.deleted_at = datetime.now(timezone.utc)
    audit(db, admin, "excluir_perfil_acesso", "perfil_acesso", perfil.id, ip=_ip(request), diff=_serializar(perfil))
    db.commit()


@router.get("/usuarios")
def acessos_dos_usuarios(db: Session = Depends(get_db), _: Usuario = Depends(require_admin)) -> dict:
    """Planta e perfil de todas as contas, para a lista de usuários."""
    contas = db.scalars(select(Usuario).options(selectinload(Usuario.acessos)).where(Usuario.deleted_at.is_(None)))
    saida: dict[int, list] = defaultdict(list)
    for user in contas:
        saida[user.id] = acesso.resumo(user)
    return saida
