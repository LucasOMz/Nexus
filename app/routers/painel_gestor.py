"""Painel diário, detalhamento, exportação e visões salvas."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import require_module
from app.core.permissoes import eh_admin
from app.core.planta import planta_ativa_obrigatoria
from app.database import get_db
from app.models.core import FiltroSalvo, Planta, Usuario
from app.models.enums import Dominio
from app.services import email_service
from app.services.audit_service import audit
from app.services.painel_gestor import DIAS_COLETA, DIAS_VENCIMENTO, PainelGestor
from app.services.painel_gestor_visao import PERIODOS, VisaoGestor, texto_do_resumo

router = APIRouter(prefix="/painel-gestor", tags=["painel-gestor"])
USUARIO = require_module("painel_gestor")
TIPO_VISAO = "painel_gestor"
Secao = Literal["coleta", "responsavel", "termos", "alertas", "garantias", "contratos"]


class FiltrosPainel(BaseModel):
    departamento_id: int | None = Field(default=None, ge=1)
    categoria_id: int | None = Field(default=None, ge=1)
    dominio: Dominio | None = None


class SalvarVisao(BaseModel):
    nome: str = Field(min_length=1, max_length=120)
    filtros: FiltrosPainel


def _painel(
    filtros: FiltrosPainel = Depends(), db: Session = Depends(get_db),
    user: Usuario = Depends(USUARIO), planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    return PainelGestor(db, user, planta_id, filtros)


@router.get("/opcoes")
def opcoes(
    db: Session = Depends(get_db), user: Usuario = Depends(USUARIO),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    return PainelGestor(db, user, planta_id, FiltrosPainel()).opcoes()


class ResumoEmail(BaseModel):
    dias: Literal[7, 30, 90] = 30


@router.get("/visao")
def visao(dias: int = Query(default=30), painel: PainelGestor = Depends(_painel)):
    """Indicadores, decisões pendentes, riscos e cobertura da coleta."""
    if dias not in PERIODOS:
        raise HTTPException(422, "Período deve ser 7, 30 ou 90 dias.")
    return VisaoGestor(painel, dias).montar()


@router.post("/resumo-email")
def resumo_por_email(body: ResumoEmail, request: Request, painel: PainelGestor = Depends(_painel)):
    """Manda o resumo para o e-mail de quem pediu — e só para ele.

    O destinatário não vem do corpo: deixar escolher faria do painel um jeito
    de mandar números da empresa para qualquer endereço.
    """
    user = painel.usuario
    if not user.email:
        raise HTTPException(400, "Seu usuário não tem e-mail cadastrado.")
    planta = painel.db.get(Planta, painel.planta_id).nome if painel.planta_id else "Todas as plantas"
    assunto, corpo = texto_do_resumo(VisaoGestor(painel, body.dias).montar(), planta)
    try:
        email_service.enviar(painel.db, user.email, assunto, corpo)
    except email_service.SMTPNaoConfigurado as e:
        raise HTTPException(409, f"O envio de e-mail não está configurado: {e}") from e
    except email_service.FalhaEnvio as e:
        raise HTTPException(502, str(e)) from e
    audit(painel.db, user, "enviar_resumo", "painel_gestor", None,
          ip=request.client.host if request.client else None, diff={"dias": body.dias})
    painel.db.commit()
    return {"enviado_para": user.email}


@router.get("")
def resumo(painel: PainelGestor = Depends(_painel)):
    indicadores = {secao: painel.resumo(secao) for secao in painel.secoes()}
    return {"indicadores": indicadores, "dias_coleta": DIAS_COLETA,
            "dias_vencimento": DIAS_VENCIMENTO, "atualizado_em": painel.agora}


def _exigir_indicador(secao, painel):
    if secao not in painel.secoes():
        raise HTTPException(403, "Seu usuário não tem acesso a este indicador.")


@router.get("/itens/{secao}")
def itens(
    secao: Secao, estado: Literal["atrasada", "nunca", "sem_agente"] | None = None,
    pagina: int = Query(default=1, ge=1), por_pagina: int = Query(default=25, ge=1, le=100),
    painel: PainelGestor = Depends(_painel),
):
    _exigir_indicador(secao, painel)
    inicio = (pagina - 1) * por_pagina
    consulta = painel.consulta(secao, estado)
    if secao == "alertas":
        linhas = painel.linhas(secao, consulta)
        return {"total": len(linhas), "itens": linhas[inicio:inicio + por_pagina]}
    return {"total": painel.contar(consulta), "itens": painel.linhas(secao, consulta.offset(inicio).limit(por_pagina))}


def _celula(valor):
    if isinstance(valor, datetime):
        return valor.isoformat()
    if isinstance(valor, str) and valor.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + valor
    return valor


@router.get("/exportar/{secao}")
def exportar(
    secao: Secao, estado: Literal["atrasada", "nunca", "sem_agente"] | None = None,
    painel: PainelGestor = Depends(_painel),
):
    _exigir_indicador(secao, painel)
    linhas = painel.linhas(secao, painel.consulta(secao, estado))
    colunas = [("planta", "Planta"), ("departamento", "Departamento"), ("patrimonio", "Patrimônio"),
               ("numero_serie", "Nº de série"), ("modelo", "Modelo")]
    extras = {
        "coleta": [("hostname", "Hostname"), ("ultima_coleta", "Última coleta"), ("situacao", "Situação")],
        "responsavel": [("situacao", "Situação")],
        "termos": [("colaborador", "Colaborador"), ("enviado_em", "Enviado em"),
                   ("vencimento", "Validade"), ("situacao", "Situação")],
        "garantias": [("vencimento", "Vencimento")],
        "alertas": [("situacao", "Tipo de alerta"), ("motivo", "Itens"), ("ultima_coleta", "Última leitura")],
        "contratos": [],
    }
    if secao == "contratos":
        colunas = [("planta", "Planta"), ("numero", "Contrato"), ("vencimento", "Vencimento")]
        if painel.financeiro:
            colunas.extend((("valor_mensal", "Valor mensal"), ("valor_total", "Valor total")))
    elif secao == "garantias" and painel.financeiro:
        extras["garantias"].append(("valor_compra", "Valor de compra"))
    colunas.extend(extras[secao])
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow([rotulo for _, rotulo in colunas])
    writer.writerows([_celula(linha.get(campo)) for campo, _ in colunas] for linha in linhas)
    return Response("\ufeff" + buffer.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="nexus-{secao}.csv"'})


def _visoes(db, usuario_id):
    return select(FiltroSalvo).where(FiltroSalvo.usuario_id == usuario_id, FiltroSalvo.tipo == TIPO_VISAO,
                                    FiltroSalvo.deleted_at.is_(None))


def _serializar_visao(obj):
    return {"id": obj.id, "nome": obj.nome, "filtros": obj.filtros}


@router.get("/visoes")
def visoes(db: Session = Depends(get_db), user: Usuario = Depends(USUARIO),
           _: int | None = Depends(planta_ativa_obrigatoria)):
    return [_serializar_visao(obj) for obj in db.scalars(_visoes(db, user.id).order_by(FiltroSalvo.nome))]


@router.post("/visoes")
def salvar_visao(
    body: SalvarVisao, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(USUARIO),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    nome = body.nome.strip()
    if not nome:
        raise HTTPException(422, "Informe o nome da visão.")
    db.execute(select(Usuario.id).where(Usuario.id == user.id).with_for_update()).scalar_one()
    obj = db.scalars(_visoes(db, user.id).where(FiltroSalvo.nome == nome)).first()
    filtros = body.filtros.model_dump(mode="json")
    if eh_admin(user):
        filtros["planta_id"] = planta_id
    if obj is None:
        obj = FiltroSalvo(usuario_id=user.id, tipo=TIPO_VISAO, nome=nome, filtros=filtros)
        db.add(obj)
        db.flush()
    else:
        obj.filtros = filtros
    audit(db, user, "salvar_visao", "filtro", obj.id, ip=request.client.host if request.client else None,
          diff={"nome": nome, "filtros": filtros})
    db.commit()
    return _serializar_visao(obj)


@router.delete("/visoes/{visao_id}", status_code=204)
def apagar_visao(visao_id: int, request: Request, db: Session = Depends(get_db),
                 user: Usuario = Depends(USUARIO), _: int | None = Depends(planta_ativa_obrigatoria)):
    obj = db.scalars(_visoes(db, user.id).where(FiltroSalvo.id == visao_id).with_for_update()).first()
    if obj is None:
        raise HTTPException(404, "Visão não encontrada.")
    obj.deleted_at = datetime.now(timezone.utc)
    audit(db, user, "excluir_visao", "filtro", obj.id, ip=request.client.host if request.client else None)
    db.commit()
