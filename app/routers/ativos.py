"""Ativos patrimoniais + extensões (TI / Impressora), dashboard e termos."""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased, selectinload

from app.config import settings
from app.core.deps import (
    get_current_user,
    require_admin,
    require_delete,
    require_module,
    require_write,
)
from app.core.pagination import paginate
from app.core.permissoes import (
    acessa_todas_as_plantas,
    permissoes_efetivas,
    pode_inventario,
    pode_ver_senha_email,
    so_dados_basicos,
)
from app.core.planta import aplicar_filtro, exigir_planta, planta_ativa_obrigatoria
from app.database import get_db
from app.models.core import (
    Ativo,
    ConfiguracaoSistema,
    Departamento,
    FiltroSalvo,
    Localizacao,
    LogAuditoria,
    Manutencao,
    Movimentacao,
    Termo,
    Usuario,
)
from app.models.enums import Dominio, FormaAquisicao, StatusAtivo, TipoMov
from app.models.funcionario import Funcionario
from app.models.impressora import AtivoImpressora, LeituraContador, SuprimentoImpressora
from app.models.infraestrutura import AtivoInfra
from app.models.smartphone import AtivoSmartphone, LinhaMovel
from app.models.termo_entrega import EntregaTermo
from app.models.ti import AtivoTI
from app.routers.dashboard import dashboard_stats
from app.schemas.ativos import (
    AtivoCreate,
    AtivoOut,
    AtivoInfraBase,
    AtivoSmartphoneIn,
    AtivoUpdate,
    AtribuirRequest,
    BuscarColaboradorAD,
    LeituraContadorCreate,
    LeituraContadorOut,
    SenhaEmailPedido,
    StatusChange,
    SuprimentoCreate,
    SuprimentoOut,
)
from app.schemas.common import Page
from app.services import (
    atribuicao_ad,
    campos_extras,
    donos,
    funcionarios_ad,
    linhas,
    infraestrutura,
    smartphones,
    unicidade,
    zerado_service,
)
from app.services.audit_service import audit
from app.services.counter_service import register_leitura
from app.services.pdf_service import build_termo_pdf
from app.services.qr_service import eh_payload_zerado

router = APIRouter(
    prefix="/ativos", tags=["ativos"], dependencies=[Depends(require_module("ativos"))]
)

_SORT_FIELDS = {"patrimonio", "modelo", "marca", "status", "created_at", "data_garantia"}
_CAMPOS_DELEGADOS = {"patrimonio", "modelo", "marca", "observacoes"}


def _ativo_visivel(ativo: Ativo, user: Usuario):
    if not so_dados_basicos(user):
        return ativo
    return AtivoOut.model_validate(ativo).model_copy(update=dict.fromkeys((
        "valor", "valor_residual", "nota_fiscal", "contrato_id", "contrato_numero", "ultimo_usuario", "ultimo_usuario_em", "com_quem",
        "emprestado_para_id", "emprestado_para_nome", "numero_chamado", "qr_payload", "ti", "impressora", "smartphone", "infra",
    )))


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _get_ativo(db: Session, ativo_id: int, planta_id: int | None, user: Usuario) -> Ativo:
    """Busca o ativo na planta ativa e nos inventários que a pessoa pode abrir.

    `planta_id=None` significa visão consolidada (administrador): encontra
    qualquer ativo.
    """
    q = db.query(Ativo).filter(
        Ativo.id == ativo_id, Ativo.deleted_at.is_(None),
        Ativo.dominio.in_(permissoes_efetivas(user)["inventarios"]),
    )
    obj = aplicar_filtro(q, Ativo, planta_id).first()
    if obj is None:
        raise HTTPException(404, "Ativo não encontrado")
    return obj


def _completar(db: Session, ativos: list[Ativo]) -> None:
    if not ativos:
        return
    ultimos = select(func.max(Termo.id)).where(
        Termo.ativo_id.in_([ativo.id for ativo in ativos]),
        Termo.entrega_elegivel.is_(True), Termo.deleted_at.is_(None),
    ).group_by(Termo.ativo_id)
    assinados = set(db.scalars(select(Termo.ativo_id).join(EntregaTermo, EntregaTermo.termo_id == Termo.id)
                               .where(Termo.id.in_(ultimos), EntregaTermo.estado == "assinado")).all())
    quem = donos.nomes(db, ativos)
    for ativo in ativos:
        ativo.termo_entrega_assinado = ativo.id in assinados
        ativo.com_quem = quem[ativo.id]


def _aplicar_smartphone(db: Session, ativo: Ativo, ficha: AtivoSmartphoneIn, novo: bool) -> None:
    try:
        ficha.imei1, ficha.imei2 = smartphones.limpar_imei(ficha.imei1), smartphones.limpar_imei(ficha.imei2)
    except ValueError as erro:
        raise HTTPException(400, str(erro)) from None
    if ficha.imei2 and ficha.imei2 == ficha.imei1:
        raise HTTPException(400, "O IMEI 2 é igual ao IMEI 1. Deixe vazio se o aparelho só tem um.")
    if novo and ficha.tipo == "smartphone" and not ficha.imei1:
        raise HTTPException(400, "Informe o IMEI 1. Para ver, digite *#06# no aparelho.")
    smartphones.conferir_imei(db, ficha, ativo.id)
    if ativo.smartphone is None:
        ativo.smartphone = AtivoSmartphone()
    # Quem não manda a conta (importação, tela antiga) não apaga a que existe.
    fora = {"senha_email"} | ({"email_dono"} - ficha.model_fields_set)
    for campo, valor in ficha.model_dump(exclude=fora).items():
        setattr(ativo.smartphone, campo, valor)
    if "senha_email" in ficha.model_fields_set:
        smartphones.guardar_senha_email(ativo.smartphone, ficha.senha_email.get_secret_value() if ficha.senha_email else None)


def _apply_extension(
    db: Session, ativo: Ativo, body: AtivoCreate | AtivoUpdate, *, novo: bool = False
) -> None:
    """Cria/atualiza a extensão 1:1 conforme o domínio."""
    dominio, ti, impressora = ativo.dominio, body.ti, body.impressora
    if dominio == Dominio.INFRA and (body.infra is not None or novo):
        infraestrutura.aplicar_ficha(db, ativo, body.infra or AtivoInfraBase())
    if dominio == Dominio.SMARTPHONE and (body.smartphone is not None or novo):
        _aplicar_smartphone(db, ativo, body.smartphone or AtivoSmartphoneIn(), novo)
    if dominio == Dominio.TI and ti is not None:
        data = ti.model_dump()
        if ativo.ti is None:
            ativo.ti = AtivoTI(**data)
        else:
            for k, v in data.items():
                setattr(ativo.ti, k, v)
    if dominio == Dominio.IMPRESSORA and impressora is not None:
        data = impressora.model_dump()
        if ativo.impressora is None:
            ativo.impressora = AtivoImpressora(**data)
        else:
            for k, v in data.items():
                setattr(ativo.impressora, k, v)


# ---------------------------------------------------------------------------
# Listagem + Dashboard
# ---------------------------------------------------------------------------
def _filtrar_busca_ativos(db: Session, consulta, busca: str, *, restrito: bool):
    termo = f"%{busca}%"
    # O IMEI costuma ser colado com espaços.
    sem_espaco = "".join(busca.split())
    imei = f"%{sem_espaco}%" if sem_espaco.isdigit() else termo
    numero = linhas.numero_da_busca(busca)
    # A busca também acha o equipamento pela PESSOA: o responsável, quem o
    # agente viu logado ou quem recebeu o empréstimo. "Onde está o notebook da Ana?" é a
    # pergunta mais comum na tela.
    emprestado_para = aliased(Usuario)
    return (
        consulta.outerjoin(AtivoTI, AtivoTI.ativo_id == Ativo.id)
        .outerjoin(AtivoImpressora, AtivoImpressora.ativo_id == Ativo.id)
        .outerjoin(AtivoSmartphone, AtivoSmartphone.ativo_id == Ativo.id)
        .outerjoin(AtivoInfra, AtivoInfra.ativo_id == Ativo.id)
        .outerjoin(LinhaMovel, (LinhaMovel.ativo_id == Ativo.id) & LinhaMovel.deleted_at.is_(None))
        .outerjoin(emprestado_para, emprestado_para.id == Ativo.emprestado_para_id)
        .filter(
            or_(
                Ativo.patrimonio.ilike(termo),
                Ativo.ultimo_usuario.ilike(termo),
                donos.RESPONSAVEL.ilike(termo),
                emprestado_para.nome.ilike(termo),
                Ativo.numero_serie.ilike(termo),
                Ativo.modelo.ilike(termo),
                Ativo.marca.ilike(termo),
                AtivoTI.hostname.ilike(termo),
                AtivoTI.ip.ilike(termo),
                AtivoTI.mac_address.ilike(termo),
                AtivoImpressora.hostname.ilike(termo),
                AtivoImpressora.ip.ilike(termo),
                AtivoInfra.nome.ilike(termo),
                AtivoInfra.ip.ilike(termo),
                AtivoInfra.mac.ilike(termo),
                AtivoSmartphone.imei1.ilike(imei),
                AtivoSmartphone.imei2.ilike(imei),
                *([LinhaMovel.numero.contains(numero)] if numero else []),
                *([] if restrito else [AtivoSmartphone.email_dono.ilike(termo), *(c.ilike(termo) for c in campos_extras.condicoes_de_busca(db))]),
            )
        )
    )


DIAS_GARANTIA_VENCENDO = 90


def _filtrar_garantia_vencendo(consulta, dias: int = DIAS_GARANTIA_VENCENDO):
    """Garantia que acaba nos próximos 90 dias — o prazo para renovar ou planejar a troca.

    Mesmo critério do relatório de garantias. A já vencida fica de fora: num
    parque antigo ela se acumula para sempre e afogaria a que ainda dá para
    renovar. Descartado também não entra: garantia dele não importa mais.
    """
    hoje = date.today()
    return consulta.filter(
        Ativo.data_garantia.isnot(None),
        Ativo.data_garantia >= hoje,
        Ativo.data_garantia <= hoje + timedelta(days=dias),
        Ativo.status != StatusAtivo.DESCARTADO,
    )


# "vencendo": a janela de planejamento (90 dias). "30_dias": o que vence no
# próximo mês, o número que o cartão do Início mostra.
FiltroGarantia = Literal["vencendo", "30_dias", "vencida_em_uso"]


def _aplicar_garantia(consulta, garantia: str | None):
    if garantia == "vencendo":
        return _filtrar_garantia_vencendo(consulta)
    if garantia == "30_dias":
        return _filtrar_garantia_vencendo(consulta, 30)
    if garantia == "vencida_em_uso":
        return _filtrar_garantia_vencida_em_uso(consulta)
    return consulta


def _filtrar_garantia_vencida_em_uso(consulta):
    """Em uso e já fora da garantia: um defeito vira custo de manutenção."""
    return consulta.filter(Ativo.status == StatusAtivo.EM_USO, Ativo.data_garantia.isnot(None),
                           Ativo.data_garantia < date.today())


SEM_LINHA = "-"


def _filtrar_operadora(consulta, operadora: str | None):
    if not operadora:
        return consulta
    com_linha = select(LinhaMovel.ativo_id).where(LinhaMovel.deleted_at.is_(None), LinhaMovel.ativo_id.is_not(None))
    if operadora == SEM_LINHA:
        return consulta.filter(Ativo.dominio == Dominio.SMARTPHONE, Ativo.id.not_in(com_linha))
    return consulta.filter(Ativo.id.in_(com_linha.where(LinhaMovel.operadora == operadora)))


def _consulta_filtrada(
    db: Session,
    user: Usuario,
    planta_id: int | None,
    *,
    dominio: Dominio | None,
    categoria_id: int | None,
    departamento_id: int | None,
    localizacao_id: int | None,
    forma_aquisicao: FormaAquisicao | None,
    contrato_id: int | None,
    search: str | None,
    operadora: str | None = None,
    grupo: str | None = None,
):
    """Ativos visíveis ao usuário com os filtros da lista, menos o de status.

    A lista e a contagem por status partem daqui: o número de cada aba precisa
    bater com o que a lista mostra ao clicar nela.
    """
    # Respeita os inventários que o usuário pode acessar.
    if dominio is not None and not pode_inventario(user, dominio.value):
        raise HTTPException(403, "Sem acesso a este inventário")
    if dominio is None:
        permitidos = permissoes_efetivas(user).get("inventarios") or []
        q = db.query(Ativo).filter(Ativo.deleted_at.is_(None), Ativo.dominio.in_(permitidos))
    else:
        q = db.query(Ativo).filter(Ativo.deleted_at.is_(None), Ativo.dominio == dominio)
    # Isolamento por planta: usuário comum só vê a planta dele.
    q = aplicar_filtro(q, Ativo, planta_id)
    if categoria_id is not None:
        q = q.filter(Ativo.categoria_id == categoria_id)
    if departamento_id == 0:
        # 0 = sem departamento: o que ainda falta distribuir.
        q = q.filter(Ativo.departamento_id.is_(None))
    elif departamento_id is not None:
        q = q.filter(Ativo.departamento_id == departamento_id)
    if localizacao_id is not None:
        q = q.filter(Ativo.localizacao_id == localizacao_id)
    if forma_aquisicao is not None:
        q = q.filter(Ativo.forma_aquisicao == forma_aquisicao)
    if contrato_id is not None:
        if so_dados_basicos(user):
            raise HTTPException(403, "O filtro de contrato não está disponível no acesso delegado.")
        q = q.filter(Ativo.contrato_id == contrato_id)
    if search:
        q = _filtrar_busca_ativos(db, q, search, restrito=so_dados_basicos(user))
    if grupo:
        q = q.filter(Ativo.id.in_(select(AtivoInfra.ativo_id).where(AtivoInfra.tipo.in_(infraestrutura.GRUPOS.get(grupo, (grupo,))))))
    return _filtrar_operadora(q, operadora)


@router.get("/contagem")
def contar_ativos(
    dominio: Dominio | None = Query(default=None),
    categoria_id: int | None = Query(default=None),
    departamento_id: int | None = Query(default=None),
    localizacao_id: int | None = Query(default=None),
    forma_aquisicao: FormaAquisicao | None = Query(default=None),
    contrato_id: int | None = Query(default=None),
    search: str | None = Query(default=None),
    operadora: str | None = Query(default=None, max_length=80),
    # Infraestrutura: um tipo ou um grupo deles ("rede", "energia"...).
    grupo: str | None = Query(default=None, max_length=20),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Quantos ativos há em cada status, com os mesmos filtros da lista.

    Alimenta as abas da tela de Ativos ("Em uso 30", "Em estoque 14"...).
    O filtro de status fica de fora de propósito: é ele que as abas escolhem.
    """
    q = _consulta_filtrada(
        db, user, planta_id, dominio=dominio, categoria_id=categoria_id,
        departamento_id=departamento_id, localizacao_id=localizacao_id,
        forma_aquisicao=forma_aquisicao, contrato_id=contrato_id, search=search, operadora=operadora, grupo=grupo,
    )
    linhas = q.with_entities(Ativo.status, func.count(Ativo.id)).group_by(Ativo.status).all()
    por_status = {s.value: 0 for s in StatusAtivo}
    for status, quantidade in linhas:
        chave = status.value if isinstance(status, StatusAtivo) else str(status)
        por_status[chave] = quantidade
    garantia_vencendo = _filtrar_garantia_vencendo(q).with_entities(func.count(Ativo.id)).scalar() or 0
    return {
        "total": sum(por_status.values()),
        "por_status": por_status,
        "garantia_vencendo": garantia_vencendo,
        "garantia_30_dias": _filtrar_garantia_vencendo(q, 30).with_entities(func.count(Ativo.id)).scalar() or 0,
        "garantia_vencida_em_uso": _filtrar_garantia_vencida_em_uso(q).with_entities(func.count(Ativo.id)).scalar() or 0,
    }


@router.get("", response_model=Page[AtivoOut])
def list_ativos(
    dominio: Dominio | None = Query(default=None),
    status: StatusAtivo | None = Query(default=None),
    categoria_id: int | None = Query(default=None),
    departamento_id: int | None = Query(default=None),
    localizacao_id: int | None = Query(default=None),
    # Filtrar por comprado/locado. Com a maioria do parque em locação, "ver
    # só os locados" é a pergunta que a lista provoca — o chip mostra a
    # natureza, mas sem filtro não dá para isolar.
    forma_aquisicao: FormaAquisicao | None = Query(default=None),
    contrato_id: int | None = Query(default=None),
    search: str | None = Query(default=None),
    operadora: str | None = Query(default=None, max_length=80),
    # Infraestrutura: um tipo ou um grupo deles ("rede", "energia"...).
    grupo: str | None = Query(default=None, max_length=20),
    garantia: FiltroGarantia | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
    sort: str | None = Query(default=None),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    q = _consulta_filtrada(
        db, user, planta_id, dominio=dominio, categoria_id=categoria_id,
        departamento_id=departamento_id, localizacao_id=localizacao_id,
        forma_aquisicao=forma_aquisicao, contrato_id=contrato_id, search=search, operadora=operadora, grupo=grupo,
    )
    if status is not None:
        q = q.filter(Ativo.status == status)
    q = _aplicar_garantia(q, garantia)
    if sort and sort.lstrip("-") in _SORT_FIELDS:
        col = getattr(Ativo, sort.lstrip("-"))
        q = q.order_by(col.desc() if sort.startswith("-") else col.asc())
    else:
        q = q.order_by(Ativo.id.desc())

    # Eager load evita N+1 ao serializar extensões.
    q = q.options(selectinload(Ativo.ti), selectinload(Ativo.impressora), selectinload(Ativo.smartphone).selectinload(AtivoSmartphone.linha), selectinload(Ativo.infra), selectinload(Ativo.contrato))
    result = paginate(q, page, size)
    _completar(db, result["items"])
    result["items"] = [_ativo_visivel(ativo, user) for ativo in result["items"]]
    return Page[AtivoOut](**result)


# ---------------------------------------------------------------------------
# Exportação da lista
# ---------------------------------------------------------------------------
@router.get("/exportar")
def exportar_ativos(
    dominio: Dominio | None = Query(default=None),
    status: StatusAtivo | None = Query(default=None),
    categoria_id: int | None = Query(default=None),
    departamento_id: int | None = Query(default=None),
    localizacao_id: int | None = Query(default=None),
    forma_aquisicao: FormaAquisicao | None = Query(default=None),
    contrato_id: int | None = Query(default=None),
    search: str | None = Query(default=None),
    operadora: str | None = Query(default=None, max_length=80),
    # Infraestrutura: um tipo ou um grupo deles ("rede", "energia"...).
    grupo: str | None = Query(default=None, max_length=20),
    garantia: FiltroGarantia | None = Query(default=None),
    formato: Literal["csv", "pdf"] = Query(default="csv"),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    """Exporta exatamente o que a lista mostra, com os mesmos filtros.

    Quem filtrou "Em uso · Notebook" na tela recebe essa planilha, e não o
    inventário inteiro para filtrar de novo no Excel.
    """
    from app.routers.relatorios import _deliver

    q = _consulta_filtrada(
        db, user, planta_id, dominio=dominio, categoria_id=categoria_id,
        departamento_id=departamento_id, localizacao_id=localizacao_id,
        forma_aquisicao=forma_aquisicao, contrato_id=contrato_id, search=search, operadora=operadora, grupo=grupo,
    )
    if status is not None:
        q = q.filter(Ativo.status == status)
    q = _aplicar_garantia(q, garantia)
    ativos = q.options(selectinload(Ativo.ti), selectinload(Ativo.impressora), selectinload(Ativo.smartphone).selectinload(AtivoSmartphone.linha), selectinload(Ativo.infra)).order_by(Ativo.patrimonio).all()

    # No acesso delegado, valor e pessoa ficam de fora — como na própria lista.
    restrito = so_dados_basicos(user)
    moveis, de_infra = dominio == Dominio.SMARTPHONE, dominio == Dominio.INFRA
    headers = ["Patrimônio", *(["Linha"] if moveis else []), *(["Tipo", "Nome", "IP"] if de_infra else ["IMEI" if moveis else "Hostname"]), "Nº de série", "Modelo", "Marca", "Categoria", "Status",
               "Departamento", "Localização", "Planta", "Aquisição", "Garantia"]
    pos = headers.index("Departamento")
    if not restrito:
        headers.insert(pos, "Com quem está")
        headers.append("Valor")
    quem = {} if restrito else donos.nomes(db, ativos)
    rows = []
    for a in ativos:
        ficha = a.smartphone
        hostname = " / ".join(filter(None, [ficha.imei1, ficha.imei2])) if moveis and ficha else (a.ti.hostname if a.ti else None) or (a.impressora.hostname if a.impressora else None)
        linha = [
            a.patrimonio, *([linhas.fmt_numero(ficha.linha.numero) if ficha and ficha.linha else ""] if moveis else []),
            *([infraestrutura.ROTULO_TIPO.get(a.infra.tipo), a.infra.nome or "", a.infra.ip or ""] if a.infra else [""] * 3 if de_infra else [hostname]), a.numero_serie, a.modelo, a.marca,
            a.categoria.nome if a.categoria else "", a.status.value,
            a.departamento.nome if a.departamento else "",
            a.localizacao.nome if a.localizacao else "",
            a.planta_sigla, a.forma_aquisicao.value if a.forma_aquisicao else "", a.data_garantia,
        ]
        if not restrito:
            linha[pos:pos] = [quem[a.id] or ""]
            linha.append(a.valor)
        rows.append(linha)
    nome = f"ativos_{dominio.value if dominio else 'todos'}.{formato}"
    return _deliver(formato, nome, "Ativos", headers, rows, db=db, user=user)


# ---------------------------------------------------------------------------
# Visões salvas da lista
# ---------------------------------------------------------------------------
# Cada pessoa guarda as combinações de filtro que usa sempre ("Notebooks em
# estoque", "Locados da Produção") e elas viram abas. Ficam no banco para
# acompanhar a pessoa em qualquer computador.
TIPO_VISAO = "ativos_visao"
_CHAVES_VISAO = {"status", "garantia", "categoria_id", "departamento_id", "localizacao_id", "forma_aquisicao", "search", "operadora", "grupo"}


class VisaoIn(BaseModel):
    model_config = {"extra": "forbid"}

    nome: str = Field(min_length=1, max_length=60)
    dominio: Dominio | None = None
    filtros: dict[str, str | int | None]


def _visao_out(obj: FiltroSalvo) -> dict:
    return {"id": obj.id, "nome": obj.nome, "dominio": (obj.filtros or {}).get("dominio"),
            "filtros": {k: v for k, v in (obj.filtros or {}).items() if k in _CHAVES_VISAO}}


@router.get("/visoes")
def listar_visoes(
    dominio: Dominio | None = Query(default=None),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
) -> list[dict]:
    visoes = (
        db.query(FiltroSalvo)
        .filter(FiltroSalvo.usuario_id == user.id, FiltroSalvo.tipo == TIPO_VISAO, FiltroSalvo.deleted_at.is_(None))
        .order_by(FiltroSalvo.created_at)
        .all()
    )
    saida = [_visao_out(v) for v in visoes]
    if dominio is not None:
        saida = [v for v in saida if v["dominio"] in (None, dominio.value)]
    return saida


@router.post("/visoes", status_code=201)
def salvar_visao(
    body: VisaoIn, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
) -> dict:
    filtros = {k: v for k, v in body.filtros.items() if k in _CHAVES_VISAO and v not in (None, "")}
    if not filtros:
        raise HTTPException(400, "Aplique pelo menos um filtro antes de salvar a visão.")
    existentes = (
        db.query(func.count(FiltroSalvo.id))
        .filter(FiltroSalvo.usuario_id == user.id, FiltroSalvo.tipo == TIPO_VISAO, FiltroSalvo.deleted_at.is_(None))
        .scalar()
    )
    if existentes >= 12:
        raise HTTPException(400, "Limite de 12 visões salvas. Exclua uma para salvar outra.")
    filtros["dominio"] = body.dominio.value if body.dominio else None
    obj = FiltroSalvo(usuario_id=user.id, nome=body.nome.strip(), tipo=TIPO_VISAO, filtros=filtros)
    db.add(obj)
    db.flush()
    audit(db, user, "create", "filtro", obj.id, ip=_ip(request), diff={"nome": obj.nome, "filtros": filtros})
    db.commit()
    return _visao_out(obj)


@router.delete("/visoes/{visao_id}", status_code=204)
def excluir_visao(
    visao_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
):
    obj = db.get(FiltroSalvo, visao_id)
    if obj is None or obj.deleted_at is not None or obj.usuario_id != user.id or obj.tipo != TIPO_VISAO:
        raise HTTPException(404, "Visão não encontrada")
    obj.deleted_at = datetime.now(timezone.utc)
    audit(db, user, "delete", "filtro", obj.id, ip=_ip(request))
    db.commit()


@router.get("/stats", include_in_schema=False, deprecated=True)
def stats_compat(
    dominio: Dominio = Query(default=Dominio.TI),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Alias antigo de `/dashboard/stats`.

    Mantido apenas para navegadores que ainda tenham o frontend anterior no
    cache do service worker — assim o dashboard não quebra enquanto o cache
    é atualizado. Não usar em código novo.
    """
    return dashboard_stats(dominio=dominio, db=db, user=user, planta_id=planta_id)


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------
@router.get("/{ativo_id}", response_model=AtivoOut)
def get_ativo(
    ativo_id: int,
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    q = db.query(Ativo).filter(Ativo.id == ativo_id, Ativo.deleted_at.is_(None))
    q = aplicar_filtro(q, Ativo, planta_id)
    q = q.filter(Ativo.dominio.in_(permissoes_efetivas(user)["inventarios"]))
    q = q.options(selectinload(Ativo.ti), selectinload(Ativo.impressora), selectinload(Ativo.smartphone).selectinload(AtivoSmartphone.linha), selectinload(Ativo.infra))
    obj = q.first()
    if obj is None:
        raise HTTPException(404, "Ativo não encontrado")
    _completar(db, [obj])
    return _ativo_visivel(obj, user)


@router.post("", response_model=AtivoOut, status_code=201)
def create_ativo(
    body: AtivoCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    if not pode_inventario(user, body.dominio.value):
        raise HTTPException(403, "Sem acesso a este inventário")
    # O identificador é o NÚMERO DE SÉRIE. O patrimônio continua aceito, mas
    # deixou de ser obrigatório e de definir unicidade: dois ativos sem
    # patrimônio são válidos, e o que não pode repetir é o serial.
    if db.query(Ativo).filter(
        Ativo.numero_serie == body.numero_serie, Ativo.deleted_at.is_(None)
    ).first():
        raise HTTPException(409, f"Número de série {body.numero_serie} já cadastrado")

    # Patrimônio repetido só é erro quando os dois têm valor: vazio não conta.
    if body.patrimonio and db.query(Ativo).filter(
        Ativo.patrimonio == body.patrimonio, Ativo.deleted_at.is_(None)
    ).first():
        raise HTTPException(409, f"Patrimônio {body.patrimonio} já cadastrado")

    # A checagem acima só olha os VIVOS — e está certa. Mas a constraint
    # UNIQUE do banco vale para todas as linhas, inclusive as excluídas: o
    # soft delete não libera o valor.
    #
    # Sem isto, excluir um ativo e recadastrar o mesmo serial falha com 409
    # vindo do banco, **contradizendo a tela** — que não mostra nada ali.
    unicidade.liberar(db, Ativo, "numero_serie", body.numero_serie, limite=160)
    if body.patrimonio:
        unicidade.liberar(db, Ativo, "patrimonio", body.patrimonio, limite=80)

    data = body.model_dump(exclude={"ti", "impressora", "smartphone", "infra"})

    # Um ativo NÃO nasce emprestado — ver a explicação em `update_ativo`.
    # Criar já com este status daria o mesmo problema: emprestado para
    # ninguém, sem prazo, sem termo e fora da agenda.
    if data.get("status") == StatusAtivo.EMPRESTADO:
        raise HTTPException(
            400,
            "Use a tela de Empréstimos para registrar um empréstimo. "
            "Cadastrar o ativo como emprestado deixaria o equipamento sem "
            "responsável, sem prazo e fora da agenda.",
        )
    # Por segurança só aceitamos payload de ETIQUETA EM BRANCO vindo do cliente.
    # Um payload TIATIVO arbitrário não é gravado (a leitura resolve pelo ID de
    # dentro do QR, mas gravar lixo atrapalharia a reimpressão da etiqueta).
    etiqueta = None
    if body.qr_payload:
        if eh_payload_zerado(body.qr_payload):
            etiqueta = zerado_service.localizar(db, body.qr_payload, planta_id, bloquear=True)
            if etiqueta is None or etiqueta.payload != body.qr_payload:
                raise HTTPException(409, "Etiqueta em branco não encontrada neste escopo.")
            if etiqueta.ativo_id is not None or etiqueta.status != zerado_service.STATUS_LIVRE:
                raise HTTPException(409, "Esta etiqueta em branco já está vinculada a um ativo.")
            planta_id = etiqueta.planta_id or planta_id
        else:
            data.pop("qr_payload", None)

    ativo = Ativo(**data)
    # A planta vem de quem está criando: usuário comum grava na planta dele;
    # o administrador precisa ter escolhido uma (a visão "todas" não grava).
    ativo.planta_id = exigir_planta(db, planta_id, "cadastrar o ativo")
    # Campos extras: só quando o formulário os manda (importação e agente não
    # conhecem os campos da empresa e não podem ser barrados por eles).
    if body.campos_extras is not None:
        ativo.campos_extras = campos_extras.validar(db, body.campos_extras, dominio=body.dominio.value,
                                                    categoria_id=body.categoria_id, planta_id=ativo.planta_id)
        data["campos_extras"] = ativo.campos_extras
    db.add(ativo)
    db.flush()
    _apply_extension(db, ativo, body, novo=True)

    # Cadastro a partir de uma ETIQUETA EM BRANCO: o ativo nasce com o payload
    # lido e a etiqueta fica vinculada a ele (leitura futura acha o ativo).
    if etiqueta is not None:
        zerado_service.vincular(etiqueta, ativo)

    audit(db, user, "create", "ativo", ativo.id, ip=_ip(request), diff=data)
    db.commit()
    db.refresh(ativo)
    return ativo


@router.put("/{ativo_id}", response_model=AtivoOut)
def update_ativo(
    ativo_id: int, body: AtivoUpdate, request: Request, db: Session = Depends(get_db),
    user: Usuario = Depends(require_write), planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    ativo = _get_ativo(db, ativo_id, planta_id, user)

    # O inventário define qual extensão 1:1 existe (ativos_ti / ativos_impressora),
    # então não pode ser trocado depois de criado. O formulário reenvia esses
    # campos, portanto aceitamos — mas recusamos com mensagem clara se diferirem.
    if body.dominio is not None and body.dominio != ativo.dominio:
        raise HTTPException(
            400,
            f"O inventário de um ativo não pode ser alterado (atual: {ativo.dominio.value}). "
            "Cadastre um novo ativo no outro inventário, se for o caso.",
        )

    data = body.model_dump(exclude_unset=True, exclude={"ti", "impressora", "smartphone", "infra", "dominio", "tipo_item"})
    if so_dados_basicos(user) and (data.keys() - _CAMPOS_DELEGADOS or body.ti or body.impressora or body.smartphone or body.infra):
        raise HTTPException(403, "Seu acesso permite editar só patrimônio, modelo, marca e observações.")

    # --- "Emprestado" não se define aqui --------------------------------
    #
    # Empréstimo não é um status que se digita: é um registro com
    # responsável, prazo, checklist de retirada e termo. Quem escolhia
    # "emprestado" nesta tela mudava só o campo `status` — **sem criar
    # empréstimo nenhum**.
    #
    # O resultado era o ativo "emprestado" para ninguém: fora da agenda (que
    # lê `devolucao_prevista`), sem prazo, sem termo, e sem aparecer na tela
    # de Empréstimos. A devolução também não existia, porque não havia o que
    # devolver.
    #
    # A recusa é no servidor, e não só escondendo a opção na tela: esconder
    # não protege nada — quem chamar a API direto continuaria podendo.
    if data.get("status") == StatusAtivo.EMPRESTADO:
        raise HTTPException(
            400,
            "Use a tela de Empréstimos para registrar um empréstimo. "
            "Marcar o status aqui deixaria o ativo emprestado sem "
            "responsável, sem prazo e fora da agenda.",
        )

    if "campos_extras" in data:
        categoria = data["categoria_id"] if "categoria_id" in data else ativo.categoria_id
        data["campos_extras"] = campos_extras.validar(db, data["campos_extras"], dominio=ativo.dominio.value,
                                                      categoria_id=categoria, planta_id=ativo.planta_id)
    antes = ativo.status
    for k, v in data.items():
        setattr(ativo, k, v)
    _apply_extension(db, ativo, body)
    if ativo.status != antes and ativo.status.value in donos.DEVOLVIDO:
        donos.registrar_volta(db, ativo, user)
        # O formulário devolve a conta que estava na tela.
        smartphones.apagar_conta(ativo)
    elif body.smartphone is not None and "senha_email" in body.smartphone.model_fields_set:
        data["senha_do_email"] = "alterada" if body.smartphone.senha_email else "apagada"
    audit(db, user, "update", "ativo", ativo.id, ip=_ip(request), diff=data)
    db.commit()
    db.refresh(ativo)
    return _ativo_visivel(ativo, user)


@router.post("/{ativo_id}/senha-email")
def ver_senha_email(
    ativo_id: int, body: SenhaEmailPedido, request: Request, response: Response, db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user), planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """O único lugar por onde a senha do e-mail sai. Toda consulta fica na auditoria."""
    if not pode_ver_senha_email(user):
        raise HTTPException(403, "Você não tem permissão para ver senhas de e-mail. Peça ao administrador.")
    ativo = _get_ativo(db, ativo_id, planta_id, user)
    if ativo.smartphone is None or not ativo.smartphone.tem_senha_email:
        raise HTTPException(404, "Este aparelho não tem senha de e-mail guardada.")
    senha = smartphones.ler_senha_email(ativo.smartphone)
    audit(db, user, smartphones.ACAO_VER_SENHA, "ativo", ativo.id, ip=_ip(request), diff={"para": body.para})
    db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"senha": senha}


@router.delete("/{ativo_id}", status_code=204)
def delete_ativo(
    ativo_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_delete),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    ativo = _get_ativo(db, ativo_id, planta_id, user)
    ativo.deleted_at = datetime.now(timezone.utc)
    infraestrutura.soltar(db, ativo)
    audit(db, user, "delete", "ativo", ativo.id, ip=_ip(request))
    db.commit()


# ---------------------------------------------------------------------------
# Status + Atribuição + Termo de Responsabilidade
# ---------------------------------------------------------------------------
@router.patch("/{ativo_id}/status", response_model=AtivoOut)
def change_status(
    ativo_id: int, body: StatusChange, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    ativo = _get_ativo(db, ativo_id, planta_id, user)
    old = ativo.status.value
    ativo.status = body.status
    if body.status.value in donos.DEVOLVIDO and old != body.status.value:
        donos.registrar_volta(db, ativo, user)
    # Emprestar tem fluxo próprio (exige chamado e data de devolução), então
    # este atalho NÃO pode deixar o ativo "emprestado" sem esses dados.
    if body.status == StatusAtivo.EMPRESTADO:
        raise HTTPException(
            400,
            "Para emprestar, use a opção Emprestar — ela pede o número do chamado "
            "e a data de devolução prevista.",
        )
    if old == StatusAtivo.EMPRESTADO.value:
        # Voltando de empréstimo por aqui: encerra o registro do empréstimo.
        _limpar_emprestimo(ativo)
    audit(db, user, "status", "ativo", ativo.id, ip=_ip(request), diff={"de": old, "para": body.status.value})
    db.commit()
    db.refresh(ativo)
    return ativo


def _limpar_emprestimo(ativo: Ativo) -> None:
    """Encerra o empréstimo em aberto (devolução ou troca de status)."""
    ativo.numero_chamado = None
    ativo.emprestado_em = None
    ativo.devolucao_prevista = None
    ativo.emprestado_para_id = None


class EmprestimoRequest(BaseModel):
    """Dados do empréstimo: o chamado é obrigatório (é o registro da saída)."""

    model_config = {"extra": "forbid"}

    numero_chamado: str = Field(min_length=1, max_length=60)
    devolucao_prevista: date
    usuario_id: int | None = None
    localizacao_id: int | None = None
    observacoes: str | None = None


@router.post("/{ativo_id}/emprestimo", response_model=AtivoOut)
def registrar_emprestimo(
    ativo_id: int,
    body: EmprestimoRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    """Registra a saída do ativo por empréstimo, com chamado e devolução."""
    ativo = _get_ativo(db, ativo_id, planta_id, user)
    if ativo.status == StatusAtivo.DESCARTADO:
        raise HTTPException(400, "Ativo descartado não pode ser emprestado")
    if ativo.status == StatusAtivo.EMPRESTADO:
        raise HTTPException(
            400,
            f"Este ativo já está emprestado (chamado {ativo.numero_chamado or '—'}). "
            "Registre a devolução antes de emprestar de novo.",
        )

    hoje = date.today()
    if body.devolucao_prevista < hoje:
        raise HTTPException(400, "A devolução prevista não pode ser anterior a hoje.")

    chamado = body.numero_chamado.strip()
    if not chamado:
        raise HTTPException(400, "Informe o número do chamado.")

    ativo.status = StatusAtivo.EMPRESTADO
    ativo.numero_chamado = chamado
    ativo.emprestado_em = hoje
    ativo.devolucao_prevista = body.devolucao_prevista
    ativo.emprestado_para_id = body.usuario_id
    if body.localizacao_id:
        ativo.localizacao_id = body.localizacao_id

    db.add(
        Movimentacao(
            tipo=TipoMov.ATRIBUICAO,
            ativo_id=ativo.id,
            destino_usuario_id=body.usuario_id,
            usuario_id=user.id,
            observacoes=f"Empréstimo — chamado {chamado}" + (f"\n{body.observacoes}" if body.observacoes else ""),
        )
    )
    audit(
        db, user, "emprestimo", "ativo", ativo.id, ip=_ip(request),
        diff={
            "numero_chamado": chamado,
            "devolucao_prevista": body.devolucao_prevista.isoformat(),
            "usuario_id": body.usuario_id,
        },
    )
    db.commit()
    db.refresh(ativo)
    return ativo


@router.post("/{ativo_id}/devolucao", response_model=AtivoOut)
def registrar_devolucao(
    ativo_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    """Devolve o ativo: encerra o empréstimo e libera para uso."""
    ativo = _get_ativo(db, ativo_id, planta_id, user)
    if ativo.status != StatusAtivo.EMPRESTADO:
        raise HTTPException(400, "Este ativo não está emprestado.")

    chamado = ativo.numero_chamado
    atraso = (date.today() - ativo.devolucao_prevista).days if ativo.devolucao_prevista else 0

    _limpar_emprestimo(ativo)
    ativo.status = StatusAtivo.ESTOQUE

    db.add(
        Movimentacao(
            tipo=TipoMov.DEVOLUCAO,
            ativo_id=ativo.id,
            usuario_id=user.id,
            observacoes=f"Devolução — chamado {chamado}" + (f" ({atraso} dia(s) de atraso)" if atraso > 0 else ""),
        )
    )
    audit(
        db, user, "devolucao", "ativo", ativo.id, ip=_ip(request),
        diff={"numero_chamado": chamado, "dias_atraso": max(0, atraso)},
    )
    db.commit()
    db.refresh(ativo)
    return ativo


def _exigir_atribuicao_ad(ativo: Ativo, user: Usuario) -> None:
    if not pode_inventario(user, ativo.dominio.value):
        raise HTTPException(403, "Seu usuário não tem acesso a este inventário.")
    if ativo.status == StatusAtivo.DESCARTADO:
        raise HTTPException(400, "Ativo descartado não pode ser atribuído")


@router.get("/{ativo_id}/atribuicao-ad")
def disponibilidade_atribuicao_ad(
    ativo_id: int, db: Session = Depends(get_db), user: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    _exigir_atribuicao_ad(_get_ativo(db, ativo_id, planta_id, user), user)
    return {"disponivel": atribuicao_ad.ad_disponivel(db.get(ConfiguracaoSistema, 1))}


@router.post("/{ativo_id}/atribuicao-ad", response_model=atribuicao_ad.ColaboradorAD)
def buscar_colaborador_ad(
    ativo_id: int, body: BuscarColaboradorAD, db: Session = Depends(get_db), user: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> atribuicao_ad.ColaboradorAD:
    _exigir_atribuicao_ad(_get_ativo(db, ativo_id, planta_id, user), user)
    return atribuicao_ad.buscar_colaborador(db, body.login_ad)


@router.get("/{ativo_id}/pessoas")
def pessoas_para_atribuir(
    ativo_id: int, busca: str = Query("", max_length=120), todas: bool = False, db: Session = Depends(get_db),
    user: Usuario = Depends(require_write), planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Quem pode receber o equipamento, e com quem ele está hoje."""
    ativo = _get_ativo(db, ativo_id, planta_id, user)
    livre = acessa_todas_as_plantas(user)
    itens, mais = funcionarios_ad.pessoas_para_atribuir(db, busca, None if todas and livre else ativo.planta_id, 20)
    ids = [i["funcionario_id"] for i in itens if "funcionario_id" in i]
    com = funcionarios_ad.equipamentos_de(
        db, list(db.scalars(select(Funcionario).where(Funcionario.id.in_(ids)))),
        None if livre else ativo.planta_id, permissoes_efetivas(user)["inventarios"])
    dono = donos.atual(db, ativo.id)
    for i in itens:
        fid, uid = i.get("funcionario_id"), i.get("usuario_id")
        i["equipamentos"] = len(com.get(fid, [])) if fid else None
        i["atual"] = dono is not None and (dono.funcionario_id == fid if fid else dono.conta_id == uid)
    return {"itens": itens, "mais": mais, "planta": ativo.planta.nome if ativo.planta else None, "todas": livre,
            "lista": db.scalar(select(Funcionario.id).where(Funcionario.situacao == "ativo").limit(1)) is not None,
            "dono": {"nome": dono.nome, "desde": dono.de} if dono else None}


@router.post("/{ativo_id}/atribuir", response_model=AtivoOut)
def atribuir(
    ativo_id: int, body: AtribuirRequest, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    ativo = _get_ativo(db, ativo_id, planta_id, user)
    if ativo.status == StatusAtivo.DESCARTADO:
        raise HTTPException(400, "Ativo descartado não pode ser atribuído")
    dados_ad = funcionario = None
    if body.login_ad is not None:
        _exigir_atribuicao_ad(ativo, user)
        dados_ad = atribuicao_ad.buscar_colaborador(db, body.login_ad)
        funcionario = db.scalar(select(Funcionario).where(
            func.lower(Funcionario.login) == dados_ad.login.lower(), Funcionario.situacao == "ativo").limit(1))
        colaborador = (funcionarios_ad.vincular_funcionario(db, funcionario) if funcionario
                       else atribuicao_ad.vincular_colaborador(db, dados_ad, ativo.planta_id))
    elif body.funcionario_id is not None:
        funcionario = db.get(Funcionario, body.funcionario_id)
        if funcionario is None or (funcionario.planta_id != ativo.planta_id and not acessa_todas_as_plantas(user)):
            raise HTTPException(404, "Funcionário não encontrado.")
        if funcionario.situacao != "ativo":
            raise HTTPException(409, "Esta pessoa não está mais ativa no AD.")
        colaborador = funcionarios_ad.vincular_funcionario(db, funcionario)
    else:
        colaborador = db.get(Usuario, body.usuario_id)
    if colaborador is None or colaborador.deleted_at is not None:
        raise HTTPException(404, "Colaborador não encontrado")

    anterior = donos.atual(db, ativo.id)
    if ativo.status == StatusAtivo.EMPRESTADO:
        _limpar_emprestimo(ativo)
    ativo.status = StatusAtivo.EM_USO
    if anterior and anterior.conta_id != colaborador.id and (
            anterior.funcionario_id is None or anterior.funcionario_id != colaborador.funcionario_id):
        smartphones.apagar_conta(ativo)
    departamento = colaborador.departamento
    if departamento and (dados_ad is None and funcionario is None or departamento.planta_id in (None, ativo.planta_id)):
        ativo.departamento_id = colaborador.departamento_id
    if body.localizacao_id:
        ativo.localizacao_id = body.localizacao_id

    mov = Movimentacao(
        tipo=TipoMov.ATRIBUICAO,
        ativo_id=ativo.id,
        origem_usuario_id=anterior.conta_id if anterior else None,
        destino_usuario_id=colaborador.id,
        usuario_id=user.id,
        observacoes=body.observacoes,
    )
    db.add(mov)

    # Termo de Responsabilidade em PDF com hash de integridade.
    pessoa = funcionario or dados_ad or colaborador
    pdf_bytes, hash_sha = build_termo_pdf(
        patrimonio=ativo.patrimonio,
        modelo=ativo.modelo or "",
        dominio=ativo.dominio.value,
        colaborador_nome=pessoa.nome,
        colaborador_email=pessoa.email or "",
        departamento=colaborador.departamento.nome if colaborador.departamento else getattr(funcionario, "departamento", None) or "",
    )
    termo = Termo(ativo_id=ativo.id, usuario_id=colaborador.id, hash_sha256=hash_sha, entrega_elegivel=True)
    db.add(termo)
    db.flush()
    os.makedirs(os.path.join(settings.media_dir, "termos"), exist_ok=True)
    pdf_path = os.path.join(settings.media_dir, "termos", f"{termo.id}.pdf")
    with open(pdf_path, "wb") as fh:
        fh.write(pdf_bytes)
    termo.pdf_path = pdf_path

    audit(
        db, user, "atribuir", "ativo", ativo.id, ip=_ip(request),
        diff={"usuario_id": colaborador.id, "termo": termo.id, "hash": hash_sha},
    )
    db.commit()
    db.refresh(ativo)
    return ativo


@router.get("/{ativo_id}/termos")
def list_termos(
    ativo_id: int, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    _get_ativo(db, ativo_id, planta_id, user)
    return db.query(Termo).filter(Termo.ativo_id == ativo_id, Termo.deleted_at.is_(None)).order_by(Termo.data_assinatura.desc()).all()


@router.get("/{ativo_id}/termos/{termo_id}/pdf")
def download_termo(
    ativo_id: int, termo_id: int, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    _get_ativo(db, ativo_id, planta_id, user)
    termo = db.query(Termo).filter(Termo.id == termo_id, Termo.ativo_id == ativo_id, Termo.deleted_at.is_(None)).first()
    if termo is None or not termo.pdf_path or not os.path.exists(termo.pdf_path):
        raise HTTPException(404, "Termo não encontrado")
    return FileResponse(termo.pdf_path, media_type="application/pdf", filename=f"termo_{ativo_id}.pdf")


# ---------------------------------------------------------------------------
# Contador (Impressora) e Suprimentos
# ---------------------------------------------------------------------------
@router.post("/{ativo_id}/leituras", response_model=LeituraContadorOut, status_code=201)
def create_leitura(
    ativo_id: int, body: LeituraContadorCreate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    ativo = _get_ativo(db, ativo_id, planta_id, user)
    if ativo.dominio != Dominio.IMPRESSORA:
        raise HTTPException(400, "Leitura de contador disponível apenas para impressoras")
    leitura = register_leitura(db, ativo, body.contador, body.observacoes)
    audit(db, user, "leitura_contador", "ativo", ativo.id, ip=_ip(request), diff={"contador": body.contador})
    db.commit()
    db.refresh(leitura)
    return leitura


@router.get("/{ativo_id}/leituras", response_model=list[LeituraContadorOut])
def list_leituras(
    ativo_id: int, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    _get_ativo(db, ativo_id, planta_id, user)
    return (
        db.query(LeituraContador)
        .filter(LeituraContador.ativo_id == ativo_id, LeituraContador.deleted_at.is_(None))
        .order_by(LeituraContador.data_leitura.desc())
        .all()
    )


@router.get("/{ativo_id}/suprimentos", response_model=list[SuprimentoOut])
def list_suprimentos(
    ativo_id: int, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    _get_ativo(db, ativo_id, planta_id, user)
    return (
        db.query(SuprimentoImpressora)
        .filter(SuprimentoImpressora.ativo_id == ativo_id, SuprimentoImpressora.deleted_at.is_(None))
        .order_by(SuprimentoImpressora.id)
        .all()
    )


@router.post("/{ativo_id}/suprimentos", response_model=SuprimentoOut, status_code=201)
def create_suprimento(
    ativo_id: int, body: SuprimentoCreate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    ativo = _get_ativo(db, ativo_id, planta_id, user)
    if ativo.dominio != Dominio.IMPRESSORA:
        raise HTTPException(400, "Suprimentos disponíveis apenas para impressoras")
    obj = SuprimentoImpressora(ativo_id=ativo.id, **body.model_dump())
    db.add(obj)
    db.flush()
    audit(db, user, "create", "suprimento", obj.id, ip=_ip(request), diff=body.model_dump())
    db.commit()
    db.refresh(obj)
    return obj


@router.delete("/suprimentos/{suprimento_id}", status_code=204)
def delete_suprimento(
    suprimento_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_delete),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    obj = db.get(SuprimentoImpressora, suprimento_id)
    if obj is None or obj.deleted_at is not None:
        raise HTTPException(404, "Suprimento não encontrado")
    _get_ativo(db, obj.ativo_id, planta_id, user)
    obj.deleted_at = datetime.now(timezone.utc)
    audit(db, user, "delete", "suprimento", obj.id, ip=_ip(request))
    db.commit()


# ---------------------------------------------------------------------------
# Exclusão em lote (somente administrador)
# ---------------------------------------------------------------------------
# Acima desta quantidade, o sistema gera um BACKUP AUTOMÁTICO antes de apagar.
LIMITE_BACKUP_AUTOMATICO = 20


class ExclusaoLoteIn(BaseModel):
    """Seleção para exclusão.

    Ou uma lista explícita de `ids` (o que está marcado na tela), ou
    `todos_do_filtro=True` com os mesmos filtros da listagem — assim dá para
    apagar tudo que a busca retornou sem precisar marcar item por item.
    """

    model_config = {"extra": "forbid"}

    ids: list[int] = Field(default_factory=list)
    todos_do_filtro: bool = False
    dominio: Dominio | None = None
    status: StatusAtivo | None = None
    categoria_id: int | None = None
    departamento_id: int | None = None
    localizacao_id: int | None = None
    forma_aquisicao: FormaAquisicao | None = None
    search: str | None = None
    operadora: str | None = None
    garantia: FiltroGarantia | None = None


@router.post("/excluir-lote")
def excluir_lote(
    body: ExclusaoLoteIn,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(require_admin),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Exclui vários ativos de uma vez.

    **Somente administrador.** A exclusão é lógica (sai das listas e relatórios,
    mas o histórico permanece). Com mais de `LIMITE_BACKUP_AUTOMATICO` itens, um
    backup do banco é gerado ANTES de apagar — se algo der errado, dá para
    restaurar.
    """
    consulta = db.query(Ativo).filter(Ativo.deleted_at.is_(None))
    consulta = aplicar_filtro(consulta, Ativo, planta_id)

    if body.todos_do_filtro:
        # Mesmos filtros da tela de Ativos.
        if body.dominio is not None:
            if not pode_inventario(user, body.dominio.value):
                raise HTTPException(403, "Sem acesso a este inventário")
            consulta = consulta.filter(Ativo.dominio == body.dominio)
        if body.status is not None:
            consulta = consulta.filter(Ativo.status == body.status)
        if body.categoria_id is not None:
            consulta = consulta.filter(Ativo.categoria_id == body.categoria_id)
        if body.departamento_id is not None:
            consulta = consulta.filter(Ativo.departamento_id == body.departamento_id)
        if body.localizacao_id is not None:
            consulta = consulta.filter(Ativo.localizacao_id == body.localizacao_id)
        if body.forma_aquisicao is not None:
            consulta = consulta.filter(Ativo.forma_aquisicao == body.forma_aquisicao)
        if body.search:
            consulta = _filtrar_busca_ativos(db, consulta, body.search, restrito=so_dados_basicos(user))
        consulta = _filtrar_operadora(consulta, body.operadora)
        consulta = _aplicar_garantia(consulta, body.garantia)
    else:
        if not body.ids:
            raise HTTPException(400, "Nenhum ativo selecionado.")
        consulta = consulta.filter(Ativo.id.in_(body.ids))

    alvos = consulta.with_entities(Ativo.id, Ativo.patrimonio).all()
    if not alvos:
        raise HTTPException(404, "Nenhum ativo encontrado para excluir.")

    quantidade = len(alvos)
    ids = [a[0] for a in alvos]

    # --- Backup automático antes de uma exclusão grande -------------------
    backup = None
    if quantidade > LIMITE_BACKUP_AUTOMATICO:
        try:
            from app.services.backup_service import criar_backup

            backup = criar_backup(motivo="pre-exclusao-lote")
        except Exception as exc:  # noqa: BLE001
            # Sem backup, NÃO apagamos: a segurança vem antes da conveniência.
            raise HTTPException(
                500,
                f"Não foi possível gerar o backup de segurança antes da exclusão: {exc}. "
                "Nada foi apagado.",
            ) from exc

    agora = datetime.now(timezone.utc)
    db.query(Ativo).filter(Ativo.id.in_(ids)).update({"deleted_at": agora}, synchronize_session=False)

    # Um único registro de auditoria: 5.000 linhas de log seriam piores que
    # inúteis. Guarda o total, o critério e uma amostra do que saiu.
    audit(
        db,
        user,
        "delete_lote",
        "ativo",
        None,
        ip=_ip(request),
        diff={
            "quantidade": quantidade,
            "criterio": "filtro" if body.todos_do_filtro else "selecao_manual",
            "filtros": {
                k: (v.value if hasattr(v, "value") else v)
                for k, v in body.model_dump(exclude={"ids"}).items()
            },
            "amostra_patrimonios": [a[1] for a in alvos[:50]],
            "backup": backup.get("arquivo") if isinstance(backup, dict) else None,
        },
    )
    db.commit()

    return {
        "excluidos": quantidade,
        "backup": backup.get("arquivo") if isinstance(backup, dict) else None,
        "backup_gerado": backup is not None,
    }


# ---------------------------------------------------------------------------
# Histórico do ativo
# ---------------------------------------------------------------------------
_ROTULOS_HISTORICO = {
    "create": "Cadastrado no inventário",
    "update": "Dados atualizados",
    "emprestimo": "Emprestado",
    "devolucao": "Devolvido",
    "print": "Etiqueta impressa",
    "qrcode": "QR Code gerado",
    "scan": "Lido pelo QR Code",
    "ver_senha_email": "Senha do e-mail consultada",
    "mudar_inventario": "Veio do inventário de computadores",
    "enviar_termo_entrega": "Termo de entrega enviado",
    "assinar_termo_entrega": "Termo de entrega assinado",
    "certificado_descarte": "Certificado de descarte emitido",
    "exercer_compra": "Compra do equipamento locado",
    "solicitar_acao_agente": "Ação do agente solicitada",
    "coletar_snmp": "Coleta SNMP",
    "vincular_chamado_integracao": "Chamado vinculado",
    "transferir": "Transferido",
    "avisos_email": "Avisos por e-mail alterados",
    "aviso_email": "Aviso enviado por e-mail",
    "aviso_email_falhou": "Aviso por e-mail não enviado",
    "anexo": "Anexo enviado",
    "excluir_anexo": "Anexo excluído",
    "lembrete_garantia": "Lembrete de renovação da garantia",
}
_ROTULO_STATUS = {
    "estoque": "Em estoque", "reservado": "Reservado", "em_uso": "Em uso",
    "manutencao": "Em manutenção", "descartado": "Descartado", "emprestado": "Emprestado",
}


def _descrever_evento(log: LogAuditoria, nomes: dict[int, str]) -> str:
    diff = log.diff or {}
    if log.entidade == "manutencao":
        if log.acao == "create":
            return "Manutenção aberta"
        if log.acao == "update" and diff.get("status") == "concluida":
            return "Manutenção concluída"
        return "Manutenção atualizada"
    if log.acao == "status":
        return f"Status: {_ROTULO_STATUS.get(diff.get('de'), diff.get('de'))} → {_ROTULO_STATUS.get(diff.get('para'), diff.get('para'))}"
    if log.acao == "atribuir":
        nome = nomes.get(diff.get("usuario_id"))
        return f"Entregue para {nome}" if nome else "Entregue a um colaborador"
    if log.acao == "emprestimo" and diff.get("numero_chamado"):
        return f"Emprestado · chamado {diff['numero_chamado']}"
    if log.acao in ("colocar_linha", "tirar_linha"):
        return f"Linha {diff.get('linha')} {'colocada' if log.acao == 'colocar_linha' else 'retirada'}"
    if log.acao == "leitura_contador":
        return f"Leitura de contador: {diff.get('contador')}"
    if log.acao == "transferir":
        destino = [diff.get("departamento"), diff.get("localizacao")]
        return "Transferido para " + " · ".join(d for d in destino if d) if any(destino) else "Transferido"
    return _ROTULOS_HISTORICO.get(log.acao, log.acao.replace("_", " ").capitalize())


@router.get("/{ativo_id}/historico")
def historico_ativo(
    ativo_id: int,
    limite: int = Query(default=8, ge=1, le=50),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> list[dict]:
    """O que aconteceu com o equipamento, do mais recente ao mais antigo.

    Sai do log de auditoria, que já registra cada ação: cadastro, entrega,
    empréstimo, troca de status, etiqueta, manutenção.
    """
    ativo = _get_ativo(db, ativo_id, planta_id, user)
    if not pode_inventario(user, ativo.dominio.value):
        raise HTTPException(404, "Ativo não encontrado")
    manutencoes = select(Manutencao.id).where(Manutencao.ativo_id == ativo.id)
    logs = (
        db.query(LogAuditoria)
        .options(selectinload(LogAuditoria.usuario))
        .filter(or_(
            (LogAuditoria.entidade == "ativo") & (LogAuditoria.entidade_id == ativo.id),
            (LogAuditoria.entidade == "manutencao") & LogAuditoria.entidade_id.in_(manutencoes),
        ))
        .order_by(LogAuditoria.created_at.desc(), LogAuditoria.id.desc())
        .limit(limite)
        .all()
    )
    ids_atribuidos = {
        (log.diff or {}).get("usuario_id") for log in logs if log.acao == "atribuir"
    } - {None}
    nomes = dict(db.execute(select(Usuario.id, func.coalesce(Funcionario.nome, Usuario.nome))
                            .outerjoin(Funcionario, Funcionario.id == Usuario.funcionario_id)
                            .where(Usuario.id.in_(ids_atribuidos))).tuples().all()) if ids_atribuidos else {}
    # No acesso delegado, quem fez cada ação não é exposto.
    restrito = so_dados_basicos(user)
    return [
        {
            "acao": log.acao,
            "descricao": _descrever_evento(log, {} if restrito else nomes),
            "em": log.created_at,
            "por": None if restrito or log.usuario is None else log.usuario.nome,
        }
        for log in logs
    ]


# ---------------------------------------------------------------------------
# Ações em lote: status e transferência
# ---------------------------------------------------------------------------
LIMITE_LOTE = 500


def _ativos_do_lote(db: Session, user: Usuario, planta_id: int | None, ids: list[int]) -> list[Ativo]:
    """Os ativos marcados que o usuário pode alterar — todos, ou nenhum.

    Se algum id não estiver ao alcance (outra planta, outro inventário,
    excluído), a operação inteira é recusada: aplicar só parte do lote deixaria
    a pessoa sem saber o que mudou.
    """
    unicos = list(dict.fromkeys(ids))
    if not unicos:
        raise HTTPException(400, "Nenhum ativo selecionado.")
    if len(unicos) > LIMITE_LOTE:
        raise HTTPException(400, f"Selecione no máximo {LIMITE_LOTE} ativos por vez.")
    permitidos = permissoes_efetivas(user).get("inventarios") or []
    q = db.query(Ativo).filter(Ativo.id.in_(unicos), Ativo.deleted_at.is_(None), Ativo.dominio.in_(permitidos))
    ativos = aplicar_filtro(q, Ativo, planta_id).all()
    if len(ativos) != len(unicos):
        raise HTTPException(404, "Algum dos ativos selecionados não foi encontrado ou não está ao seu alcance. Nada foi alterado.")
    return ativos


class StatusLoteIn(BaseModel):
    model_config = {"extra": "forbid"}

    ids: list[int]
    status: StatusAtivo


@router.post("/lote/status")
def alterar_status_lote(
    body: StatusLoteIn, request: Request, db: Session = Depends(get_db),
    user: Usuario = Depends(require_write), planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Muda o status de vários ativos, com as mesmas regras do status de um só."""
    if body.status == StatusAtivo.EMPRESTADO:
        raise HTTPException(
            400, "Empréstimo não se faz em lote: cada um pede chamado, responsável e data de devolução.",
        )
    ativos = _ativos_do_lote(db, user, planta_id, body.ids)
    alterados = 0
    for ativo in ativos:
        antigo = ativo.status.value
        if antigo == body.status.value:
            continue
        ativo.status = body.status
        if antigo == StatusAtivo.EMPRESTADO.value:
            _limpar_emprestimo(ativo)
        if body.status.value in donos.DEVOLVIDO:
            donos.registrar_volta(db, ativo, user)
        # Um registro por ativo: é o que alimenta o histórico de cada um.
        audit(db, user, "status", "ativo", ativo.id, ip=_ip(request),
              diff={"de": antigo, "para": body.status.value, "lote": True})
        alterados += 1
    db.commit()
    return {"alterados": alterados, "sem_mudanca": len(ativos) - alterados}


class TransferenciaLoteIn(BaseModel):
    model_config = {"extra": "forbid"}

    ids: list[int]
    departamento_id: int | None = None
    localizacao_id: int | None = None


@router.post("/lote/transferir")
def transferir_lote(
    body: TransferenciaLoteIn, request: Request, db: Session = Depends(get_db),
    user: Usuario = Depends(require_write), planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Move vários ativos para outro departamento e/ou localização da mesma planta.

    Mudar de PLANTA segue o fluxo de transferência com aprovação
    (`/transferencias`), e não passa por aqui.
    """
    if so_dados_basicos(user):
        raise HTTPException(403, "Seu acesso não permite transferir equipamentos.")
    if body.departamento_id is None and body.localizacao_id is None:
        raise HTTPException(400, "Escolha o departamento ou a localização de destino.")
    departamento = localizacao = None
    if body.departamento_id is not None:
        departamento = db.get(Departamento, body.departamento_id)
        if departamento is None or departamento.deleted_at is not None:
            raise HTTPException(404, "Departamento não encontrado.")
    if body.localizacao_id is not None:
        localizacao = db.get(Localizacao, body.localizacao_id)
        if localizacao is None or localizacao.deleted_at is not None:
            raise HTTPException(404, "Localização não encontrada.")
    ativos = _ativos_do_lote(db, user, planta_id, body.ids)
    for destino in (departamento, localizacao):
        planta_destino = getattr(destino, "planta_id", None)
        if planta_destino is not None and any(a.planta_id != planta_destino for a in ativos):
            raise HTTPException(
                400,
                f"{destino.nome} pertence a outra planta. Para mudar de planta, use a transferência entre plantas.",
            )
    for ativo in ativos:
        diff: dict = {"lote": True}
        if departamento is not None:
            diff["departamento"] = departamento.nome
            diff["departamento_de"] = ativo.departamento_id
            ativo.departamento_id = departamento.id
        if localizacao is not None:
            diff["localizacao"] = localizacao.nome
            diff["localizacao_de"] = ativo.localizacao_id
            ativo.localizacao_id = localizacao.id
        audit(db, user, "transferir", "ativo", ativo.id, ip=_ip(request), diff=diff)
    db.commit()
    return {"transferidos": len(ativos)}
