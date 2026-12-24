"""CRUD de produtos (consumíveis e itens de estoque)."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_delete, require_write
from app.core.pagination import paginate, parse_pagination
from app.core.permissoes import permissoes_efetivas, pode_inventario, pode_modulo
from app.database import get_db
from app.models.core import Ativo, Categoria, Movimentacao, Produto, Usuario
from app.models.enums import Dominio, TipoMov
from app.schemas.common import Page as PageModel
from app.schemas.produtos import ProdutoCreate, ProdutoOut, ProdutoUpdate
from app.services.audit_service import audit

router = APIRouter(prefix="/produtos", tags=["produtos"])


def _produtos_do_usuario(db: Session, user: Usuario):
    q = db.query(Produto).filter(Produto.deleted_at.is_(None))
    if not pode_modulo(user, "produtos"):
        raise HTTPException(403, "Seu usuário não tem acesso a este módulo")
    return q.filter(Produto.dominio.in_(permissoes_efetivas(user)["inventarios"]))


def _produto_do_usuario(db: Session, user: Usuario, produto_id: int) -> Produto:
    obj = _produtos_do_usuario(db, user).filter(Produto.id == produto_id).first()
    if obj is None:
        raise HTTPException(404, "Produto não encontrado")
    return obj


@router.get("", response_model=PageModel[ProdutoOut])
def list_produtos(
    dominio: Dominio | None = Query(default=None),
    search: str | None = Query(default=None),
    categoria_id: int | None = Query(default=None),
    abaixo_minimo: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
):
    q = _produtos_do_usuario(db, user)
    if dominio is not None:
        q = q.filter(Produto.dominio == dominio)
    if categoria_id is not None:
        q = q.filter(Produto.categoria_id == categoria_id)
    if search:
        like = f"%{search}%"
        q = q.filter(or_(Produto.nome.ilike(like), Produto.sku.ilike(like), Produto.descricao.ilike(like)))
    if abaixo_minimo:
        # Consumíveis cujo estoque efetivo (movimentações) está abaixo do mínimo.
        q = q.filter(Produto.estoque_minimo > 0)
    _, _, sort_field, sort_dir = parse_pagination(page, size, None)
    result = paginate(q.order_by(Produto.nome), page, size)
    return PageModel[ProdutoOut](**result)


# Quantos dias de consumo a compra sugerida deve cobrir, e a janela usada para
# medir o consumo. 90 dias suaviza um mês atípico sem esconder tendência.
DIAS_DE_COBERTURA = 45
JANELA_DE_CONSUMO = 90


def _situacao(saldo: int, minimo: int, dias: float | None) -> str:
    if saldo <= 0:
        return "zerado"
    if minimo and saldo < minimo:
        return "abaixo"
    if (minimo and saldo <= minimo * 1.2) or (dias is not None and dias <= 30):
        return "atencao"
    return "ok"


def _saldo():
    """Entradas menos saídas, para somar por produto."""
    return func.sum(case(
        (Movimentacao.tipo == TipoMov.ENTRADA, Movimentacao.quantidade),
        (Movimentacao.tipo == TipoMov.SAIDA, -Movimentacao.quantidade),
        else_=0))


def abaixo_do_minimo(db: Session, user: Usuario, dominio: Dominio | None = None) -> tuple[int, list[str]]:
    """Quantos consumíveis estão zerados ou abaixo do mínimo, e os dois primeiros nomes.

    A conta do painel (`_situacao`), feita no banco: o Início só precisa do
    número, não da lista inteira com consumo e compra sugerida.
    """
    saldos = (db.query(Movimentacao.produto_id, _saldo().label("saldo"))
              .filter(Movimentacao.deleted_at.is_(None), Movimentacao.produto_id.isnot(None))
              .group_by(Movimentacao.produto_id).subquery())
    saldo = func.coalesce(saldos.c.saldo, 0)
    q = (_produtos_do_usuario(db, user).outerjoin(saldos, saldos.c.produto_id == Produto.id)
         .filter(or_(saldo <= 0, saldo < func.coalesce(Produto.estoque_minimo, 0))))
    if dominio is not None:
        q = q.filter(Produto.dominio == dominio)
    total = q.with_entities(func.count(Produto.id)).scalar() or 0
    nomes = [n for (n,) in q.with_entities(Produto.nome).order_by(Produto.nome).limit(2)] if total else []
    return total, nomes


@router.get("/painel", response_model=dict)
def painel_da_tela(
    dominio: Dominio | None = Query(default=None),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
):
    # Resposta pronta: a lista já é só texto e número, e passar item por item
    # pela conversão do FastAPI custava quase o mesmo que montar o painel.
    return JSONResponse(painel_produtos(dominio, db, user))


def painel_produtos(dominio: Dominio | None, db: Session, user: Usuario) -> dict:
    """Estoque, consumo e reposição dos consumíveis, de uma vez.

    ## O saldo é derivado

    Entradas menos saídas: não existe um campo "quantidade em estoque" para
    ficar desatualizado. O consumo é a média de saídas dos últimos 90 dias, e
    é dele que saem o "dura até" e a quantidade sugerida para comprar —
    o bastante para chegar a 45 dias de consumo acima do mínimo.

    O estoque de consumíveis não é separado por planta (as movimentações de
    produto não têm planta), então o painel é sempre o consolidado.
    """
    produtos = _produtos_do_usuario(db, user)
    if dominio is not None:
        produtos = produtos.filter(Produto.dominio == dominio)
    # Só as colunas da tela: montar o objeto inteiro de cada item custava mais
    # que a própria consulta.
    ids = produtos.with_entities(Produto.id)
    produtos = produtos.with_entities(
        Produto.id, Produto.sku, Produto.nome, Produto.unidade, Produto.categoria_id, Produto.fornecedor_id,
        Produto.descricao, Produto.estoque_minimo, Produto.preco_unitario,
    ).order_by(Produto.nome).all()

    agora = datetime.now(timezone.utc)
    desde = agora - timedelta(days=JANELA_DE_CONSUMO)
    inicio_mes = agora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    saldos: dict[int, int] = {}
    consumo: dict[int, int] = {}
    if produtos:
        base = db.query(Movimentacao.produto_id).filter(
            Movimentacao.deleted_at.is_(None), Movimentacao.produto_id.in_(ids))
        saldos = dict(base.with_entities(Movimentacao.produto_id, _saldo())
                      .group_by(Movimentacao.produto_id).all())
        consumo = dict(base.with_entities(Movimentacao.produto_id, func.sum(Movimentacao.quantidade))
                       .filter(Movimentacao.tipo == TipoMov.SAIDA, Movimentacao.data_mov >= desde)
                       .group_by(Movimentacao.produto_id).all())
    categorias = {c.id: c.nome for c in db.query(Categoria).filter(
        Categoria.id.in_({p.categoria_id for p in produtos if p.categoria_id})).all()}

    itens = []
    for p in produtos:
        saldo = int(saldos.get(p.id) or 0)
        por_dia = (consumo.get(p.id) or 0) / JANELA_DE_CONSUMO
        dias = (max(saldo, 0) / por_dia) if por_dia else None
        minimo = p.estoque_minimo or 0
        alvo = minimo + math.ceil(por_dia * DIAS_DE_COBERTURA)
        situacao = _situacao(saldo, minimo, dias)
        comprar = max(alvo - saldo, 0) if situacao != "ok" else 0
        preco = float(p.preco_unitario) if p.preco_unitario is not None else None
        itens.append({
            "id": p.id, "sku": p.sku, "nome": p.nome, "unidade": p.unidade or "un",
            "categoria_id": p.categoria_id, "categoria": categorias.get(p.categoria_id),
            "fornecedor_id": p.fornecedor_id, "descricao": p.descricao,
            "estoque_minimo": minimo, "preco_unitario": preco, "saldo": saldo,
            "consumo_mensal": round(por_dia * 30, 1), "dias_restantes": round(dias) if dias is not None else None,
            "situacao": situacao, "comprar": comprar,
            "valor_compra": round(comprar * preco, 2) if preco is not None else None,
        })

    # Saídas do mês e o quanto delas foi instalado em equipamentos.
    saidas_mes = valor_mes = instaladas = 0
    if produtos:
        for qtd, preco, finalidade in (
            db.query(Movimentacao.quantidade, Produto.preco_unitario, Movimentacao.finalidade)
            .join(Produto, Produto.id == Movimentacao.produto_id)
            .filter(Movimentacao.deleted_at.is_(None), Movimentacao.produto_id.in_(ids),
                    Movimentacao.tipo == TipoMov.SAIDA, Movimentacao.data_mov >= inicio_mes).all()):
            saidas_mes += qtd
            valor_mes += qtd * float(preco or 0)
            if finalidade == "instalacao":
                instaladas += qtd

    ultimas = []
    if produtos:
        for m in (db.query(Movimentacao).filter(Movimentacao.deleted_at.is_(None), Movimentacao.produto_id.in_(ids))
                  .order_by(Movimentacao.data_mov.desc()).limit(5).all()):
            destino = db.get(Ativo, m.ativo_instalado_id) if m.ativo_instalado_id else None
            ultimas.append({
                "tipo": getattr(m.tipo, "value", m.tipo), "quantidade": m.quantidade,
                "produto_id": m.produto_id, "produto": m.produto.nome if m.produto else None,
                "finalidade": m.finalidade, "ativo_instalado": destino.patrimonio if destino else None,
                "observacoes": m.observacoes, "data": m.data_mov.isoformat() if m.data_mov else None,
                "usuario": m.usuario.nome if m.usuario else None,
            })

    compra = [i for i in itens if i["comprar"] > 0]
    ordem = {"zerado": 0, "abaixo": 1, "atencao": 2}
    compra.sort(key=lambda i: (ordem[i["situacao"]], i["dias_restantes"] if i["dias_restantes"] is not None else 9999))
    em_estoque = [i for i in itens if i["saldo"] > 0]
    return {
        "itens": itens,
        "resumo": {
            "produtos": len(itens),
            "categorias": len({i["categoria_id"] for i in itens if i["categoria_id"]}),
            "abaixo_minimo": sum(1 for i in itens if i["situacao"] in ("zerado", "abaixo")),
            "zerando_7_dias": sum(1 for i in itens if i["dias_restantes"] is not None and i["dias_restantes"] <= 7),
            "valor_estoque": round(sum(i["saldo"] * (i["preco_unitario"] or 0) for i in em_estoque), 2),
            "saidas_mes": saidas_mes, "saidas_mes_valor": round(valor_mes, 2),
            "percentual_instalado": round(instaladas / saidas_mes * 100) if saidas_mes else None,
            "compra_itens": len(compra),
            "compra_total": round(sum(i["valor_compra"] or 0 for i in compra), 2),
            "cobertura_dias": DIAS_DE_COBERTURA,
        },
        "compra": compra,
        "ultimas": ultimas,
    }


@router.get("/{produto_id}", response_model=ProdutoOut)
def get_produto(produto_id: int, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)):
    return _produto_do_usuario(db, user, produto_id)


@router.post("", response_model=ProdutoOut, status_code=201)
def create_produto(
    body: ProdutoCreate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_write)
):
    if not pode_modulo(user, "produtos"):
        raise HTTPException(403, "Seu usuário não tem acesso a este módulo")
    if not pode_inventario(user, body.dominio.value):
        raise HTTPException(403, "Sem acesso a este inventário")
    if db.query(Produto).filter(Produto.sku == body.sku, Produto.deleted_at.is_(None)).first():
        raise HTTPException(409, "SKU já cadastrado")
    obj = Produto(**body.model_dump())
    db.add(obj)
    db.flush()
    audit(db, user, "create", "produto", obj.id, ip=request.client.host if request.client else None, diff=body.model_dump())
    db.commit()
    db.refresh(obj)
    return obj


@router.put("/{produto_id}", response_model=ProdutoOut)
def update_produto(
    produto_id: int, body: ProdutoUpdate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_write)
):
    obj = _produto_do_usuario(db, user, produto_id)
    if body.dominio is not None and not pode_inventario(user, body.dominio.value):
        raise HTTPException(403, "Sem acesso a este inventário")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(obj, k, v)
    audit(db, user, "update", "produto", obj.id, ip=request.client.host if request.client else None, diff=body.model_dump(exclude_unset=True))
    db.commit()
    db.refresh(obj)
    return obj


@router.delete("/{produto_id}", status_code=204)
def delete_produto(
    produto_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_delete)
):
    obj = _produto_do_usuario(db, user, produto_id)
    obj.deleted_at = datetime.now(timezone.utc)
    audit(db, user, "delete", "produto", obj.id, ip=request.client.host if request.client else None)
    db.commit()
