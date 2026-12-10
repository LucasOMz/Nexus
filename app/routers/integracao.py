"""API para sistemas de chamados, com credenciais próprias do Nexus."""
from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.deps import require_admin, require_module
from app.core.permissoes import pode_inventario
from app.core.planta import planta_ativa_obrigatoria
from app.core.rate_limit import SlidingWindowLimiter, redis_contadores
from app.database import get_db
from app.models.core import Ativo, Departamento, Planta, Usuario
from app.models.enums import Dominio
from app.models.impressora import AtivoImpressora
from app.models.integracao import ChamadoIntegracao, CredencialIntegracao
from app.models.ti import AtivoTI
from app.services.agente_service import hash_segredo
from app.services.audit_service import audit

router = APIRouter(tags=["API de integração"])
_ADMIN = "/admin/integracao/credenciais"
_API = "/integracao"
_bearer = HTTPBearer(auto_error=False, scheme_name="TokenIntegracaoNexus")
_limite = SlidingWindowLimiter(120, 60, redis=redis_contadores, grupo="api_integracao")


class NovaCredencial(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    nome: str = Field(min_length=1, max_length=100)
    dias: int = Field(default=90, ge=1, le=365)
    permissoes: set[Literal["consultar_ativos", "vincular_chamados"]] = Field(min_length=1)


class ReferenciaChamado(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    referencia: str = Field(min_length=1, max_length=100)
    titulo: str | None = Field(default=None, max_length=200)
    situacao: str | None = Field(default=None, max_length=60)
    url: HttpUrl | None = None

    @field_validator("url")
    @classmethod
    def validar_url(cls, url):
        if url and (url.username is not None or url.password is not None):
            raise ValueError("Informe uma URL sem credenciais embutidas.")
        return url


def _utc(data):
    return data if data.tzinfo else data.replace(tzinfo=timezone.utc)


def _credencial_publica(item):
    return {"id": item.id, "nome": item.nome, "prefixo": item.prefixo, "permissoes": item.permissoes,
            "escopo": "todas", "criado_em": _utc(item.created_at), "expira_em": _utc(item.expira_em),
            "revogado_em": _utc(item.revogado_em) if item.revogado_em else None}


def _ip(request: Request):
    return request.client.host if request.client else None


@router.get(_ADMIN)
def listar_credenciais(db: Session = Depends(get_db), _=Depends(require_admin)):
    return [_credencial_publica(c) for c in db.scalars(select(CredencialIntegracao)
                                                      .order_by(CredencialIntegracao.id.desc()))]


@router.post(_ADMIN, status_code=201)
def gerar_credencial(body: NovaCredencial, request: Request, response: Response,
                     db: Session = Depends(get_db), admin: Usuario = Depends(require_admin)):
    token = "nxi_" + secrets.token_urlsafe(32)
    credencial = CredencialIntegracao(nome=body.nome, segredo_hash=hash_segredo(token), prefixo=token[:12],
                                     permissoes=sorted(body.permissoes),
                                     expira_em=datetime.now(timezone.utc) + timedelta(days=body.dias))
    db.add(credencial)
    db.flush()
    visivel = _credencial_publica(credencial)
    audit(db, admin, "gerar_credencial_integracao", "integracao", credencial.id, ip=_ip(request), diff=visivel)
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {**visivel, "token": token}


@router.delete(_ADMIN + "/{credencial_id}", status_code=204)
def revogar_credencial(credencial_id: int, request: Request, db: Session = Depends(get_db),
                       admin: Usuario = Depends(require_admin)):
    credencial = db.get(CredencialIntegracao, credencial_id, with_for_update=True)
    if credencial is None:
        raise HTTPException(404, "Credencial não encontrada.")
    if credencial.revogado_em is None:
        credencial.revogado_em = datetime.now(timezone.utc)
        audit(db, admin, "revogar_credencial_integracao", "integracao", credencial.id,
              ip=_ip(request), diff=_credencial_publica(credencial))
        db.commit()


def autenticar_integracao(response: Response, credencial: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
                          db: Session = Depends(get_db)) -> CredencialIntegracao:
    resposta_invalida = HTTPException(401, "Token de integração inválido ou expirado.",
                                      headers={"WWW-Authenticate": "Bearer"})
    if not credencial or not re.fullmatch(r"nxi_[A-Za-z0-9_-]{43}", credencial.credentials):
        raise resposta_invalida
    item = db.scalar(select(CredencialIntegracao).where(
        CredencialIntegracao.segredo_hash == hash_segredo(credencial.credentials),
        CredencialIntegracao.revogado_em.is_(None),
        CredencialIntegracao.expira_em > datetime.now(timezone.utc),
    ))
    if item is None:
        raise resposta_invalida
    if not _limite.is_allowed(str(item.id)):
        raise HTTPException(429, "Limite da integração atingido.", headers={"Retry-After": "60"})
    response.headers["Cache-Control"] = "no-store"
    return item


def _exigir(item, permissao):
    if permissao not in item.permissoes:
        raise HTTPException(403, "Esta credencial não possui a permissão necessária.")


Token = Annotated[CredencialIntegracao, Depends(autenticar_integracao)]


@router.get(_API + "/plantas")
def plantas_integracao(token: Token, db: Session = Depends(get_db)):
    _exigir(token, "consultar_ativos")
    linhas = db.execute(select(Planta.id, Planta.nome, Planta.sigla).where(Planta.deleted_at.is_(None))
                        .order_by(Planta.nome, Planta.id))
    return [{"id": id_, "nome": nome, "sigla": sigla} for id_, nome, sigla in linhas]


@router.get(_API + "/ativos")
def consultar_ativos(
    token: Token, db: Session = Depends(get_db),
    planta_id: int | None = Query(default=None, ge=1), dominio: Dominio | None = None,
    patrimonio: str | None = Query(default=None, min_length=1, max_length=160),
    hostname: str | None = Query(default=None, min_length=1, max_length=160),
    numero_serie: str | None = Query(default=None, min_length=1, max_length=160),
    pagina: int = Query(default=1, ge=1, le=10000), limite: int = Query(default=50, ge=1, le=100),
):
    _exigir(token, "consultar_ativos")
    consulta = (select(Ativo.id, Ativo.patrimonio, Ativo.numero_serie, Ativo.marca, Ativo.modelo,
                       Ativo.dominio, Ativo.status, Ativo.planta_id, Planta.nome.label("planta"),
                       Departamento.nome.label("departamento"),
                       func.coalesce(AtivoTI.hostname, AtivoImpressora.hostname).label("hostname"))
                .outerjoin(Planta, Planta.id == Ativo.planta_id)
                .outerjoin(Departamento, Departamento.id == Ativo.departamento_id)
                .outerjoin(AtivoTI, AtivoTI.ativo_id == Ativo.id)
                .outerjoin(AtivoImpressora, AtivoImpressora.ativo_id == Ativo.id)
                .where(Ativo.deleted_at.is_(None), Planta.deleted_at.is_(None)))
    if planta_id is not None:
        consulta = consulta.where(Ativo.planta_id == planta_id)
    if dominio is not None:
        consulta = consulta.where(Ativo.dominio == dominio)
    for atributo, valor in ((Ativo.patrimonio, patrimonio), (Ativo.numero_serie, numero_serie)):
        if valor is not None:
            consulta = consulta.where(func.lower(atributo) == valor.strip().lower())
    if hostname is not None:
        alvo = hostname.strip().lower()
        consulta = consulta.where(or_(func.lower(AtivoTI.hostname) == alvo,
                                      func.lower(AtivoImpressora.hostname) == alvo))
    linhas = db.execute(consulta.order_by(Ativo.id).offset((pagina - 1) * limite).limit(limite + 1)).mappings().all()
    return {"itens": [dict(linha) for linha in linhas[:limite]], "pagina": pagina,
            "proxima_pagina": pagina + 1 if len(linhas) > limite else None}


def _chamado(item):
    return {"id": item.id, "ativo_id": item.ativo_id, "referencia": item.referencia,
            "titulo": item.titulo, "situacao": item.situacao, "url": item.url,
            "atualizado_em": _utc(item.updated_at)}


@router.put(_API + "/ativos/{ativo_id}/chamados")
def vincular_chamado(ativo_id: int, body: ReferenciaChamado, token: Token, request: Request,
                    db: Session = Depends(get_db)):
    _exigir(token, "vincular_chamados")
    alvo = (select(Ativo.id).outerjoin(Planta, Planta.id == Ativo.planta_id)
            .where(Ativo.id == ativo_id, Ativo.deleted_at.is_(None), Planta.deleted_at.is_(None)))
    if db.scalar(alvo.with_for_update(of=Ativo)) is None:
        raise HTTPException(404, "Ativo não encontrado.")
    valores = body.model_dump(mode="json")
    item = db.scalar(select(ChamadoIntegracao).where(ChamadoIntegracao.ativo_id == ativo_id,
                                                   ChamadoIntegracao.referencia == body.referencia))
    if item is not None and all(getattr(item, k) == v for k, v in valores.items()):
        return _chamado(item)
    if item is None:
        item = ChamadoIntegracao(ativo_id=ativo_id, **valores)
        db.add(item)
    else:
        for chave, valor in valores.items():
            setattr(item, chave, valor)
    db.flush()
    audit(db, None, "vincular_chamado_integracao", "ativo", ativo_id, ip=_ip(request),
          diff={"credencial_id": token.id, "credencial": token.nome, "referencia": body.referencia, "situacao": body.situacao})
    db.commit()
    return _chamado(item)


@router.get("/ativos/{ativo_id}/chamados-integracao")
def chamados_da_ficha(ativo_id: int, db: Session = Depends(get_db),
                      user: Usuario = Depends(require_module("ativos")),
                      planta_id: int | None = Depends(planta_ativa_obrigatoria)):
    ativo = db.get(Ativo, ativo_id)
    if (ativo is None or ativo.deleted_at is not None or (planta_id is not None and ativo.planta_id != planta_id)
            or not pode_inventario(user, ativo.dominio.value)):
        raise HTTPException(404, "Ativo não encontrado.")
    consulta = (select(ChamadoIntegracao).where(ChamadoIntegracao.ativo_id == ativo_id)
                .order_by(ChamadoIntegracao.updated_at.desc(), ChamadoIntegracao.id.desc()).limit(50))
    return [_chamado(item) for item in db.scalars(consulta)]
