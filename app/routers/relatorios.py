"""Relatórios em CSV/PDF e filtros salvos por usuário."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session, aliased

from app.core.deps import get_current_user
from app.core.inventarios import InventarioOuTodos, inventarios_pedidos
from app.core.permissoes import INVENTARIOS, permissoes_efetivas, so_dados_basicos
from app.core.planta import aplicar_filtro, planta_ativa_obrigatoria
from app.database import get_db
from app.models.core import (
    Ativo,
    ConfiguracaoSistema,
    Departamento,
    FiltroSalvo,
    Fornecedor,
    Localizacao,
    Manutencao,
    Movimentacao,
    Produto,
    Usuario,
)
from app.models.enums import TipoMov
from app.schemas.relatorios import FiltroSalvoCreate, FiltroSalvoOut, FiltroSalvoUpdate
from app.services import pdf_relatorio
from app.services.audit_service import audit

router = APIRouter(prefix="/relatorios", tags=["relatorios"])


def _fmt(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, (date, datetime)):
        return v.strftime("%d/%m/%Y %H:%M" if isinstance(v, datetime) else "%d/%m/%Y")
    if hasattr(v, "value"):
        return str(v.value)
    return str(v)


def _respond_csv(headers: list[str], rows: list[list[Any]], filename: str) -> Response:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_fmt(c) for c in row])
    # utf-8-sig (BOM) para abrir corretamente no Excel.
    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def nome_da_empresa(db: Session) -> str | None:
    return db.query(ConfiguracaoSistema.empresa_nome).limit(1).scalar()


def _respond_pdf(
    titulo: str, headers: list[str], rows: list[list[Any]], filename: str, subtitulo: str, db: Session, user: Usuario | None,
) -> Response:
    total = f"{pdf_relatorio.numero(len(rows))} {'registro' if len(rows) == 1 else 'registros'}"
    pdf = pdf_relatorio.de_lista(titulo, headers, rows, "  ·  ".join(p for p in (subtitulo, total) if p),
                                 empresa=nome_da_empresa(db), autor=user.nome if user else None)
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _deliver(
    formato: str, filename: str, titulo: str, headers: list[str], rows: list[list[Any]], subtitulo: str = "",
    *, db: Session, user: Usuario | None = None,
) -> Response:
    if formato == "pdf":
        return _respond_pdf(titulo, headers, rows, filename, subtitulo, db, user)
    return _respond_csv(headers, rows, filename)


# ---------------------------------------------------------------------------
# Relatórios
# ---------------------------------------------------------------------------
@router.get("/inventario")
def relatorio_inventario(
    dominio: InventarioOuTodos = Query(default="ti"),
    status: str | None = Query(default=None),
    formato: str = Query(default="csv"),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    q = aplicar_filtro(
        db.query(Ativo).filter(Ativo.deleted_at.is_(None), Ativo.dominio.in_(inventarios_pedidos(user, dominio))),
        Ativo,
        planta_id,
    )
    if status:
        q = q.filter(Ativo.status == status)
    # Só as colunas do arquivo, aqui e nos demais: montar cada ficha inteira era a parte lenta.
    rows = (q.outerjoin(Ativo.localizacao).outerjoin(Ativo.departamento)
            .with_entities(Ativo.patrimonio, Ativo.modelo, Ativo.marca, Ativo.numero_serie, Ativo.status,
                           Localizacao.nome, Departamento.nome, Ativo.data_garantia, Ativo.valor)
            .order_by(Ativo.patrimonio, Ativo.id).all())

    headers = ["Patrimônio", "Modelo", "Marca", "S/N", "Status", "Localização", "Departamento", "Garantia", "Valor"]
    return _deliver(formato, f"inventario_{dominio}.{formato}", "Inventário de Ativos", headers, rows,
                    INVENTARIOS.get(dominio, "Todos os inventários"), db=db, user=user)


@router.get("/ativos-por-usuario")
def relatorio_ativos_por_usuario(
    formato: str = Query(default="csv"),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    q = (
        db.query(Usuario.nome, Ativo.patrimonio, Ativo.modelo, Movimentacao.data_mov)
        .join(Movimentacao, Movimentacao.destino_usuario_id == Usuario.id)
        .join(Ativo, Ativo.id == Movimentacao.ativo_id)
        .filter(
            Movimentacao.tipo == TipoMov.ATRIBUICAO,
            Movimentacao.deleted_at.is_(None),
            Ativo.dominio.in_(permissoes_efetivas(user)["inventarios"]),
        )
    )
    rows_q = aplicar_filtro(q, Ativo, planta_id).order_by(Usuario.nome, Ativo.patrimonio).all()
    headers = ["Colaborador", "Patrimônio", "Modelo", "Data Atribuição"]
    rows = [[r[0], r[1], r[2], r[3]] for r in rows_q]
    return _deliver(formato, f"ativos_por_usuario.{formato}", "Ativos por Usuário", headers, rows, db=db, user=user)


@router.get("/movimentacoes")
def relatorio_movimentacoes(
    data_inicio: datetime | None = Query(default=None),
    data_fim: datetime | None = Query(default=None),
    formato: str = Query(default="csv"),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    inventarios = permissoes_efetivas(user)["inventarios"]
    q = (
        db.query(Movimentacao)
        .outerjoin(Ativo, Ativo.id == Movimentacao.ativo_id)
        .outerjoin(Produto, Produto.id == Movimentacao.produto_id)
        .filter(Movimentacao.deleted_at.is_(None))
    )
    if planta_id is None:
        q = q.filter(
            or_(Ativo.dominio.in_(inventarios), Produto.dominio.in_(inventarios)),
        )
    else:
        q = aplicar_filtro(q, Ativo, planta_id).filter(Ativo.dominio.in_(inventarios))
    if data_inicio:
        q = q.filter(Movimentacao.data_mov >= data_inicio)
    if data_fim:
        q = q.filter(Movimentacao.data_mov <= data_fim)
    sala_de, sala_para, pessoa_de, pessoa_para = aliased(Localizacao), aliased(Localizacao), aliased(Usuario), aliased(Usuario)
    linhas = (q.outerjoin(sala_de, sala_de.id == Movimentacao.origem_localizacao_id)
              .outerjoin(sala_para, sala_para.id == Movimentacao.destino_localizacao_id)
              .outerjoin(pessoa_de, pessoa_de.id == Movimentacao.origem_usuario_id)
              .outerjoin(pessoa_para, pessoa_para.id == Movimentacao.destino_usuario_id)
              .with_entities(Movimentacao.data_mov, Movimentacao.tipo, Ativo.patrimonio, Produto.nome, Movimentacao.quantidade,
                             sala_de.nome, pessoa_de.nome, sala_para.nome, pessoa_para.nome, Movimentacao.observacoes)
              .order_by(Movimentacao.data_mov.desc(), Movimentacao.id.desc()).all())
    # Quem só vê dados básicos não vê com quem o equipamento está, como nas outras telas.
    ve_pessoas = not so_dados_basicos(user)

    def lugar(sala: str | None, pessoa: str | None) -> str:
        return " · ".join(nome for nome in (pessoa if ve_pessoas else None, sala) if nome)

    rows = [[data, tipo, patrimonio, produto, quantidade, lugar(de_sala, de_pessoa), lugar(para_sala, para_pessoa), obs]
            for data, tipo, patrimonio, produto, quantidade, de_sala, de_pessoa, para_sala, para_pessoa, obs in linhas]
    headers = ["Data", "Tipo", "Ativo", "Produto", "Qtd", "Origem", "Destino", "Observações"]
    return _deliver(formato, f"movimentacoes.{formato}", "Movimentações", headers, rows, db=db, user=user)


@router.get("/manutencoes")
def relatorio_manutencoes(
    formato: str = Query(default="csv"),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    q = (
        db.query(Manutencao)
        .join(Ativo, Ativo.id == Manutencao.ativo_id)
        .filter(
            Manutencao.deleted_at.is_(None),
            Ativo.dominio.in_(permissoes_efetivas(user)["inventarios"]),
        )
    )
    rows = (aplicar_filtro(q, Ativo, planta_id).outerjoin(Manutencao.fornecedor)
            .with_entities(Ativo.patrimonio, Manutencao.status, Manutencao.data_abertura, Manutencao.data_conclusao,
                           Fornecedor.nome, Manutencao.custo, Manutencao.tecnico)
            .order_by(Manutencao.data_abertura.desc(), Manutencao.id.desc()).all())
    headers = ["Ativo", "Status", "Abertura", "Conclusão", "Fornecedor", "Custo", "Técnico"]
    return _deliver(formato, f"manutencoes.{formato}", "Manutenções", headers, rows, db=db, user=user)


@router.get("/garantias")
def relatorio_garantias(
    dias: int = Query(default=90, ge=1, le=365),
    formato: str = Query(default="csv"),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    hoje = date.today()
    limite = hoje + timedelta(days=dias)
    q = (
        db.query(Ativo)
        .filter(
            Ativo.deleted_at.is_(None),
            Ativo.dominio.in_(permissoes_efetivas(user)["inventarios"]),
            Ativo.data_garantia.isnot(None),
            Ativo.data_garantia >= hoje,
            Ativo.data_garantia <= limite,
        )
    )
    ativos = (aplicar_filtro(q, Ativo, planta_id)
              .with_entities(Ativo.patrimonio, Ativo.modelo, Ativo.dominio, Ativo.data_garantia)
              .order_by(Ativo.data_garantia, Ativo.id).all())
    headers = ["Patrimônio", "Modelo", "Domínio", "Garantia", "Dias restantes"]
    rows = [
        [a.patrimonio, a.modelo, a.dominio.value, a.data_garantia, (a.data_garantia - hoje).days] for a in ativos
    ]
    return _deliver(formato, f"garantias.{formato}", f"Garantias ({dias} dias)", headers, rows, db=db, user=user)


@router.get("/consumiveis-minimo")
def relatorio_consumiveis_minimo(
    dominio: InventarioOuTodos = Query(default="ti"),
    formato: str = Query(default="csv"),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    # Estoque de produtos e movimentos de consumíveis não têm uma planta de origem.
    if planta_id is not None:
        raise HTTPException(403, "O estoque de consumíveis está disponível na visão consolidada.")
    # Saldo derivado: entradas - saídas, comparado ao estoque mínimo.
    saldo = func.coalesce(
        func.sum(
            case(
                (Movimentacao.tipo == TipoMov.ENTRADA, Movimentacao.quantidade),
                (Movimentacao.tipo == TipoMov.SAIDA, -Movimentacao.quantidade),
                else_=0,
            )
        ),
        0,
    )
    produtos = (
        db.query(Produto, saldo.label("saldo"))
        .outerjoin(Movimentacao, Movimentacao.produto_id == Produto.id)
        .filter(Produto.deleted_at.is_(None), Produto.dominio.in_(inventarios_pedidos(user, dominio)), Produto.estoque_minimo > 0)
        .group_by(Produto.id)
        .order_by(Produto.nome)
        .all()
    )
    headers = ["SKU", "Nome", "Saldo", "Mínimo", "Situação"]
    rows = [
        [p.sku, p.nome, saldo_v, p.estoque_minimo, "ABAIXO DO MÍNIMO" if saldo_v <= p.estoque_minimo else "ok"]
        for p, saldo_v in produtos
    ]
    return _deliver(formato, f"consumiveis_minimo.{formato}", "Consumíveis abaixo do mínimo", headers, rows, db=db, user=user)


# ---------------------------------------------------------------------------
# Filtros salvos
# ---------------------------------------------------------------------------
# Visões guardadas por outras telas, com rotas próprias: não aparecem nem se
# alteram por aqui.
_TIPOS_DE_OUTRAS_TELAS = ("painel_gestor", "ativos_visao", "relatorio_filtro", "relatorio_emails", "relatorio_envio")


@router.get("/filtros", response_model=list[FiltroSalvoOut])
def list_filtros(db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)):
    return (
        db.query(FiltroSalvo)
        .filter(FiltroSalvo.usuario_id == user.id, FiltroSalvo.deleted_at.is_(None), FiltroSalvo.tipo.notin_(_TIPOS_DE_OUTRAS_TELAS))
        .order_by(FiltroSalvo.created_at.desc())
        .all()
    )


@router.post("/filtros", response_model=FiltroSalvoOut, status_code=201)
def create_filtro(
    body: FiltroSalvoCreate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)
):
    if body.tipo == "painel_gestor":
        raise HTTPException(422, "Salve esta visão no Painel do gestor.")
    if body.tipo == "relatorio_filtro":
        raise HTTPException(422, "Salve este filtro no montador de relatórios.")
    if body.tipo in ("relatorio_emails", "relatorio_envio"):
        raise HTTPException(422, "Use o envio por e-mail da tela de Relatórios.")
    if body.tipo in _TIPOS_DE_OUTRAS_TELAS:
        raise HTTPException(422, "Salve esta visão na tela de Ativos.")
    obj = FiltroSalvo(usuario_id=user.id, **body.model_dump())
    db.add(obj)
    db.flush()
    audit(db, user, "create", "filtro", obj.id, ip=request.client.host if request.client else None, diff=body.model_dump())
    db.commit()
    db.refresh(obj)
    return obj


@router.put("/filtros/{filtro_id}", response_model=FiltroSalvoOut)
def update_filtro(
    filtro_id: int, body: FiltroSalvoUpdate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)
):
    obj = db.get(FiltroSalvo, filtro_id)
    if obj is None or obj.deleted_at is not None or obj.usuario_id != user.id or obj.tipo in _TIPOS_DE_OUTRAS_TELAS:
        raise HTTPException(404, "Filtro não encontrado")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(obj, k, v)
    audit(db, user, "update", "filtro", obj.id, ip=request.client.host if request.client else None, diff=body.model_dump(exclude_unset=True))
    db.commit()
    db.refresh(obj)
    return obj


@router.delete("/filtros/{filtro_id}", status_code=204)
def delete_filtro(
    filtro_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)
):
    obj = db.get(FiltroSalvo, filtro_id)
    if obj is None or obj.deleted_at is not None or obj.usuario_id != user.id or obj.tipo in _TIPOS_DE_OUTRAS_TELAS:
        raise HTTPException(404, "Filtro não encontrado")
    obj.deleted_at = datetime.now(timezone.utc)
    audit(db, user, "delete", "filtro", obj.id, ip=request.client.host if request.client else None)
    db.commit()
