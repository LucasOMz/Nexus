"""Administração dos grupos e visualização do acesso efetivo."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_admin
from app.core.permissoes import permissoes_efetivas
from app.database import get_db
from app.models.acesso import AjusteAcessoUsuario, GrupoAcesso, UsuarioGrupoAcesso
from app.models.core import Planta, Usuario
from app.services import grupos_acesso as acesso
from app.services.audit_service import audit

router = APIRouter(prefix="/acessos", tags=["acessos"])


class Regra(BaseModel):
    model_config = ConfigDict(extra="forbid")
    planta_id: int | None = Field(gt=0)
    modulo: str = Field(max_length=40)
    acoes: list[str] = Field(min_length=1, max_length=4)
    efeito: Literal["permitir", "bloquear"] = "permitir"


class GrupoIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    nome: str = Field(min_length=1, max_length=120)
    descricao: str | None = Field(default=None, max_length=500)
    regras: list[Regra] = Field(default_factory=list, max_length=400)


class Ajuste(BaseModel):
    model_config = ConfigDict(extra="forbid")
    planta_id: int | None = Field(gt=0)
    modulo: str = Field(max_length=40)
    acao: str = Field(max_length=40)
    efeito: Literal["herdar", "permitir", "bloquear"]


class AcessoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grupos: list[int] = Field(default_factory=list, max_length=100)
    ajustes: list[Ajuste] = Field(default_factory=list, max_length=400)


def _grupo(grupo):
    return {"id": grupo.id, "nome": grupo.nome, "descricao": grupo.descricao, "regras": grupo.regras}


def _buscar_grupo(db, id_, *, travar=False):
    q = select(GrupoAcesso).where(GrupoAcesso.id == id_, GrupoAcesso.deleted_at.is_(None))
    grupo = db.scalar(q.with_for_update() if travar else q)
    if grupo is None:
        raise HTTPException(404, "Grupo não encontrado.")
    return grupo


def _usuario(db, id_, *, travar=False):
    user = db.get(Usuario, id_, with_for_update={"of": Usuario} if travar else None)
    if user is None or user.deleted_at is not None:
        raise HTTPException(404, "Usuário não encontrado.")
    if user.papel == "admin":
        raise HTTPException(400, "Administradores globais usam as permissões do próprio perfil.")
    return user


def _validar_regras(db, regras):
    if not regras:
        return
    ids = {r.planta_id for r in regras if r.planta_id is not None}
    plantas = {None, *db.scalars(select(Planta.id).where(
        Planta.ativa.is_(True), Planta.deleted_at.is_(None),
        Planta.id.in_(ids),
    ))}
    chaves = set()
    for r in regras:
        acoes = r.acoes if isinstance(r, Regra) else [r.acao]
        if r.planta_id not in plantas or not set(acoes) <= set(acesso.CAPACIDADES.get(r.modulo, ())):
            raise HTTPException(422, "Selecione uma planta ativa e ações disponíveis para o módulo.")
        for acao in acoes:
            chave = r.planta_id, r.modulo, acao
            if chave in chaves:
                raise HTTPException(422, "A mesma ação da planta aparece mais de uma vez.")
            chaves.add(chave)


def _efetivo(db, user, grupos, ajustes):
    return acesso.avaliar(user, grupos, ajustes, acesso.plantas_avaliadas(db, user, grupos, ajustes))


def _mudancas(antes, depois):
    def achatar(plantas):
        return {(p["planta_id"], a["modulo"], a["acao"]): (p["nome"], a["permitido"])
                for p in plantas for a in p["acoes"]}
    previo, futuro = achatar(antes), achatar(depois)
    return [{"planta": (futuro.get(k) or previo[k])[0], "modulo": k[1], "acao": k[2],
             "permitido": futuro.get(k, ("", False))[1]}
            for k in sorted(previo.keys() | futuro.keys())
            if previo.get(k, ("", False))[1] != futuro.get(k, ("", False))[1]]


@router.get("/me")
def meu_acesso(db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)):
    if user.papel == "admin":
        return {"configurado": False, "plantas": []}
    grupos, ajustes, _ = acesso.carregar(db, user.id)
    base = permissoes_efetivas(user)
    configurado = bool(grupos or ajustes)
    plantas = []
    if configurado:
        for p in _efetivo(db, user, grupos, ajustes):
            principal = p["planta_id"] == user.planta_id
            regras = acesso.permissoes_na_planta(base, p["acoes"], principal=principal)
            if regras["modulos"] or principal:
                plantas.append({"id": p["planta_id"], "nome": p["nome"], **regras,
                               "editar_ativos": any(a["modulo"] == "ativos" and a["acao"] == "editar" and a["permitido"]
                                                    for a in p["acoes"])})
    return {"configurado": configurado, "plantas": plantas}


@router.get("/catalogo")
def catalogo(_: Usuario = Depends(require_admin)):
    return {"regras": [{"chave": m, "rotulo": acesso.ROTULOS_REGRAS[m],
                        "acoes": [{"chave": a, "rotulo": "Editar dados básicos" if (m, a) == ("ativos", "editar")
                                   else acesso.ROTULOS_ACOES[a]} for a in acoes]}
                       for m, acoes in acesso.CAPACIDADES.items()],
            "delegaveis": ["ativos", "painel_gestor"]}


@router.get("/grupos")
def listar_grupos(db: Session = Depends(get_db), _: Usuario = Depends(require_admin)):
    return [_grupo(g) for g in db.scalars(select(GrupoAcesso).where(GrupoAcesso.deleted_at.is_(None))
                                         .order_by(GrupoAcesso.nome, GrupoAcesso.id))]


@router.post("/grupos", status_code=201)
def criar_grupo(body: GrupoIn, request: Request, db: Session = Depends(get_db), admin: Usuario = Depends(require_admin)):
    _validar_regras(db, body.regras)
    grupo = GrupoAcesso(**body.model_dump())
    db.add(grupo)
    db.flush()
    audit(db, admin, "criar_grupo_acesso", "grupo_acesso", grupo.id, ip=request.client.host if request.client else None,
          diff=_grupo(grupo))
    db.commit()
    return _grupo(grupo)


@router.post("/grupos/{grupo_id}/previa")
def previa_grupo(grupo_id: int, body: GrupoIn, db: Session = Depends(get_db), _: Usuario = Depends(require_admin)):
    antigo = _buscar_grupo(db, grupo_id)
    _validar_regras(db, body.regras)
    proposto = GrupoAcesso(id=grupo_id, **body.model_dump())
    usuarios = list(db.scalars(select(Usuario).join(UsuarioGrupoAcesso, UsuarioGrupoAcesso.usuario_id == Usuario.id)
                               .where(UsuarioGrupoAcesso.grupo_id == grupo_id, Usuario.deleted_at.is_(None),
                                      Usuario.papel != "admin").order_by(Usuario.nome, Usuario.id)))
    acessos = acesso.carregar_usuarios(db, [u.id for u in usuarios])
    plantas = list(db.scalars(select(Planta).where(Planta.ativa.is_(True), Planta.deleted_at.is_(None))))
    impactos = []
    for usuario in usuarios:
        grupos, ajustes, _ = acessos[usuario.id]
        depois = [proposto if g.id == antigo.id else g for g in grupos]
        alteracoes = _mudancas(acesso.avaliar(usuario, grupos, ajustes, plantas),
                              acesso.avaliar(usuario, depois, ajustes, plantas))
        impactos.append({"usuario_id": usuario.id, "nome": usuario.nome, "alteracoes": alteracoes})
    return {"usuarios": impactos}


@router.put("/grupos/{grupo_id}")
def salvar_grupo(grupo_id: int, body: GrupoIn, request: Request, db: Session = Depends(get_db),
                 admin: Usuario = Depends(require_admin)):
    grupo = _buscar_grupo(db, grupo_id, travar=True)
    _validar_regras(db, body.regras)
    antes = _grupo(grupo)
    for campo, valor in body.model_dump().items():
        setattr(grupo, campo, valor)
    audit(db, admin, "alterar_grupo_acesso", "grupo_acesso", grupo.id, ip=request.client.host if request.client else None,
          diff={"antes": antes, "depois": _grupo(grupo)})
    db.commit()
    return _grupo(grupo)


@router.delete("/grupos/{grupo_id}", status_code=204)
def arquivar_grupo(grupo_id: int, request: Request, db: Session = Depends(get_db), admin: Usuario = Depends(require_admin)):
    grupo = _buscar_grupo(db, grupo_id, travar=True)
    grupo.deleted_at = datetime.now(timezone.utc)
    audit(db, admin, "arquivar_grupo_acesso", "grupo_acesso", grupo.id, ip=request.client.host if request.client else None,
          diff=_grupo(grupo))
    db.commit()


def _proposta(db, body, *, travar=False):
    ids = set(body.grupos)
    q = select(GrupoAcesso).where(GrupoAcesso.id.in_(ids), GrupoAcesso.deleted_at.is_(None)).order_by(GrupoAcesso.id)
    grupos = list(db.scalars(q.with_for_update() if travar else q))
    if len(grupos) != len(ids):
        raise HTTPException(422, "Selecione grupos de acesso ativos.")
    _validar_regras(db, body.ajustes)
    return grupos, [r.model_dump() for r in body.ajustes if r.efeito != "herdar"]


def _resposta_usuario(db, user, grupos, ajustes):
    return {"grupos": [g.id for g in grupos], "ajustes": ajustes,
            "efetivo": _efetivo(db, user, grupos, ajustes)}


@router.get("/usuarios/{usuario_id}")
def acesso_usuario(usuario_id: int, db: Session = Depends(get_db), _: Usuario = Depends(require_admin)):
    user = _usuario(db, usuario_id)
    grupos, ajustes, _ = acesso.carregar(db, user.id)
    return _resposta_usuario(db, user, grupos, ajustes)


@router.post("/usuarios/{usuario_id}/previa")
def previa_usuario(usuario_id: int, body: AcessoIn, db: Session = Depends(get_db), _: Usuario = Depends(require_admin)):
    user = _usuario(db, usuario_id)
    grupos, ajustes, _ = acesso.carregar(db, user.id)
    depois = _proposta(db, body)
    resultado = _resposta_usuario(db, user, *depois)
    resultado["alteracoes"] = _mudancas(_efetivo(db, user, grupos, ajustes), resultado["efetivo"])
    return resultado


@router.put("/usuarios/{usuario_id}")
def salvar_usuario(usuario_id: int, body: AcessoIn, request: Request, db: Session = Depends(get_db),
                   admin: Usuario = Depends(require_admin)):
    user = _usuario(db, usuario_id, travar=True)
    atuais, ajustes_atuais, _ = acesso.carregar(db, user.id)
    antes = _resposta_usuario(db, user, atuais, ajustes_atuais)
    grupos, ajustes = _proposta(db, body, travar=True)
    db.execute(delete(UsuarioGrupoAcesso).where(UsuarioGrupoAcesso.usuario_id == user.id))
    db.add_all(UsuarioGrupoAcesso(usuario_id=user.id, grupo_id=g.id) for g in grupos)
    registro = db.get(AjusteAcessoUsuario, user.id)
    if registro is None:
        db.add(AjusteAcessoUsuario(usuario_id=user.id, ajustes=ajustes))
    else:
        registro.ajustes = ajustes
    depois = _resposta_usuario(db, user, grupos, ajustes)
    audit(db, admin, "ajustar_acesso_usuario", "usuario", user.id, ip=request.client.host if request.client else None,
          diff={"antes": antes, "depois": depois})
    db.commit()
    return depois
