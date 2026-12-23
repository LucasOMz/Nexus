"""Relatórios: catálogo, visualização, exportação e relatórios salvos e agendados.

As rotas antigas de ``relatorios.py`` (CSV/PDF diretos) continuam valendo;
estas servem a tela nova, que mostra cada relatório antes de exportar.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core.deps import require_module
from app.core.permissoes import acessa_todas_as_plantas, eh_admin
from app.core.planta import planta_ativa_obrigatoria
from app.database import get_db
from app.models.core import FiltroSalvo, Usuario
from app.routers.relatorios import nome_da_empresa
from app.services import pdf_relatorio, xlsx_simples
from app.services import relatorios_catalogo as catalogo
from app.services.audit_service import audit

router = APIRouter(prefix="/relatorios", tags=["relatorios"])
_usuario = require_module("relatorios")

TIPO = "relatorio"
PARAMS = ("dominio", "agrupar", "categorias", "departamentos", "inicio", "fim", "dias")
DIAS_SEMANA = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")


def _params(request: Request) -> dict:
    return {k: v for k, v in request.query_params.items() if k in PARAMS and v}


def _limpar(params: dict) -> dict:
    return {k: v for k, v in (params or {}).items() if k in PARAMS and v not in (None, "", [])}


def _salvo_out(f: FiltroSalvo, db: Session) -> dict:
    agenda = (f.filtros or {}).get("agenda")
    destinatarios = []
    if agenda:
        usuarios = db.query(Usuario).filter(Usuario.id.in_(agenda.get("destinatarios") or [0])).all()
        destinatarios = [{"id": u.id, "nome": u.nome, "email": u.email} for u in usuarios]
    return {"id": f.id, "nome": f.nome, "relatorio": f.filtros.get("relatorio"), "params": f.filtros.get("params") or {},
            "planta_id": f.filtros.get("planta_id"),
            "agenda": {**agenda, "destinatarios": destinatarios, "resumo": resumo_agenda(agenda)} if agenda else None}


def resumo_agenda(agenda: dict | None) -> str | None:
    if not agenda:
        return None
    dias = sorted(agenda.get("dias") or [])
    if dias == list(range(7)):
        quando = "todo dia"
    elif dias == list(range(5)):
        quando = "de segunda a sexta"
    elif len(dias) == 1:
        quando = {0: "toda segunda", 1: "toda terça", 2: "toda quarta", 3: "toda quinta", 4: "toda sexta",
                  5: "todo sábado", 6: "todo domingo"}[dias[0]]
    else:
        quando = ", ".join(DIAS_SEMANA[d] for d in dias)
    return f"{quando}, {agenda.get('hora', '08:00')}"


@router.get("/catalogo")
def listar_catalogo(
    db: Session = Depends(get_db),
    user: Usuario = Depends(_usuario),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    grupos: dict[str, list] = {}
    for rel in catalogo.CATALOGO.values():
        if catalogo.pode(user, rel):
            grupos.setdefault(rel.grupo, []).append({"chave": rel.chave, "titulo": rel.titulo, "icone": rel.icone})
    salvos = (db.query(FiltroSalvo)
              .filter(FiltroSalvo.usuario_id == user.id, FiltroSalvo.tipo == TIPO, FiltroSalvo.deleted_at.is_(None))
              .order_by(FiltroSalvo.created_at).all())
    return {"grupos": [{"nome": n, "relatorios": r} for n, r in grupos.items()],
            # Os montados pela pessoa vêm de /relatorios/montador/assuntos.
            "salvos": [_salvo_out(f, db) for f in salvos if f.filtros.get("relatorio") in catalogo.CATALOGO],
            "opcoes": catalogo.opcoes_de_filtro(db, planta_id),
            "pode_agendar_outros": eh_admin(user)}


@router.get("/ver/{chave}")
def ver(
    chave: str,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(_usuario),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    return catalogo.gerar(db, user, planta_id, chave, _params(request))


def tabela_texto(dados: dict) -> tuple[list[str], list[list[str]]]:
    colunas = dados["tabela"]["colunas"]
    return ([c["rotulo"] for c in colunas],
            [[catalogo.valor_texto(c, linha.get(c["chave"])) for c in colunas] for linha in dados["tabela"]["linhas"]])


def _nome_arquivo(titulo: str, ext: str) -> str:
    base = re.sub(r"[^\w-]+", "_", titulo.lower()).strip("_") or "relatorio"
    return f"{base}_{datetime.now().strftime('%Y%m%d')}.{ext}"


@router.get("/ver/{chave}/arquivo")
def exportar(
    chave: str,
    request: Request,
    formato: str = Query(default="xlsx", pattern="^(pdf|xlsx|csv)$"),
    db: Session = Depends(get_db),
    user: Usuario = Depends(_usuario),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> Response:
    dados = catalogo.gerar(db, user, planta_id, chave, _params(request))
    cabecalho, linhas = tabela_texto(dados)
    nome = _nome_arquivo(dados["titulo"], formato)
    if formato == "pdf":
        conteudo = pdf_relatorio.do_catalogo(dados, linhas, empresa=nome_da_empresa(db), autor=user.nome)
        tipo = "application/pdf"
    elif formato == "xlsx":
        # Na planilha, número é número: dá para somar e filtrar.
        colunas = dados["tabela"]["colunas"]
        brutas = [[linha.get(c["chave"]) if c["tipo"] in ("numero", "moeda") else catalogo.valor_texto(c, linha.get(c["chave"]))
                   for c in colunas] for linha in dados["tabela"]["linhas"]]
        conteudo = xlsx_simples.gerar(dados["titulo"], cabecalho, brutas)
        tipo = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(cabecalho)
        w.writerows(linhas)
        conteudo, tipo = ("﻿" + buf.getvalue()).encode("utf-8"), "text/csv; charset=utf-8"
    audit(db, user, "exportar_relatorio", "relatorio", None, ip=request.client.host if request.client else None,
          diff={"relatorio": chave, "formato": formato})
    db.commit()
    return Response(content=conteudo, media_type=tipo,
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(nome)}"})


class SalvoIn(BaseModel):
    nome: str = Field(min_length=1, max_length=120)
    relatorio: str = Field(max_length=40)
    params: dict = Field(default_factory=dict)


@router.post("/salvos", status_code=201)
def salvar(
    body: SalvoIn,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(_usuario),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    params = _limpar(body.params)
    # Valida gerando: filtro inválido ou relatório sem acesso nem chega a ser salvo.
    catalogo.gerar(db, user, planta_id, body.relatorio, params)
    f = FiltroSalvo(usuario_id=user.id, nome=body.nome.strip(), tipo=TIPO,
                    filtros={"relatorio": body.relatorio, "params": params, "planta_id": planta_id})
    db.add(f)
    db.flush()
    audit(db, user, "create", "filtro", f.id, ip=request.client.host if request.client else None, diff={"relatorio": body.relatorio})
    db.commit()
    return _salvo_out(f, db)


class AgendaIn(BaseModel):
    dias: list[int] = Field(min_length=1, max_length=7)
    hora: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    destinatarios: list[int] = Field(min_length=1, max_length=20)

    @field_validator("dias")
    @classmethod
    def _dias(cls, v: list[int]) -> list[int]:
        if any(d not in range(7) for d in v):
            raise ValueError("Dia da semana inválido.")
        return sorted(set(v))


def _meu_salvo(db: Session, user: Usuario, salvo_id: int) -> FiltroSalvo:
    f = db.get(FiltroSalvo, salvo_id)
    if f is None or f.deleted_at is not None or f.usuario_id != user.id or f.tipo != TIPO:
        raise HTTPException(404, "Relatório salvo não encontrado.")
    return f


@router.put("/salvos/{salvo_id}/agenda")
def agendar(
    salvo_id: int,
    request: Request,
    body: AgendaIn | None = None,
    db: Session = Depends(get_db),
    user: Usuario = Depends(_usuario),
) -> dict:
    """Agenda (ou, com corpo vazio, cancela) o envio por e-mail.

    Só vai para contas ativas do sistema, nunca para um endereço digitado: o
    relatório carrega dados do inventário. Quem não é administrador só agenda
    para si mesmo.
    """
    f = _meu_salvo(db, user, salvo_id)
    filtros = dict(f.filtros or {})
    if body is None:
        filtros.pop("agenda", None)
    else:
        ids = sorted(set(body.destinatarios))
        if not eh_admin(user) and ids != [user.id]:
            raise HTTPException(403, "Você só pode agendar o envio para o seu próprio e-mail.")
        validos = db.query(Usuario).filter(Usuario.id.in_(ids), Usuario.ativo.is_(True), Usuario.deleted_at.is_(None),
                                           Usuario.email.isnot(None)).count()
        if validos != len(ids):
            raise HTTPException(422, "Um dos destinatários não existe, está inativo ou não tem e-mail.")
        anterior = filtros.get("agenda") or {}
        filtros["agenda"] = {"dias": body.dias, "hora": body.hora, "destinatarios": ids,
                             "ultimo_envio": anterior.get("ultimo_envio"), "ultimo_erro": None}
    f.filtros = filtros
    audit(db, user, "agendar_relatorio", "filtro", f.id, ip=request.client.host if request.client else None,
          diff={"agenda": filtros.get("agenda")})
    db.commit()
    return _salvo_out(f, db)


def planta_do_agendamento(user: Usuario, f: FiltroSalvo) -> int | None:
    """A planta salva vale só para quem enxerga todas; os demais ficam na própria."""
    return f.filtros.get("planta_id") if acessa_todas_as_plantas(user) else user.planta_id
