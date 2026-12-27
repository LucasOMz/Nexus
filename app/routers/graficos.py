"""Dados agregados para os gráficos dos relatórios (módulo `relatorios`).

Retorna séries prontas para o frontend desenhar em SVG, sem dependências
externas. Todos os agrupamentos respeitam o inventário selecionado **e os
filtros personalizados**.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_module
from app.core.inventarios import InventarioOuTodos, inventarios_pedidos
from app.core.planta import aplicar_filtro, planta_ativa_obrigatoria
from app.database import get_db
from app.models.contrato import Contrato
from app.models.core import (
    Ativo,
    Categoria,
    Departamento,
    Localizacao,
    Manutencao,
    Movimentacao,
    Produto,
    Usuario,
)
from app.models.enums import Dominio, FormaAquisicao, TipoMov
from app.models.impressora import AtivoImpressora, SuprimentoImpressora
from app.models.infraestrutura import AtivoInfra
from app.models.ti import AtivoTI
from app.services.infraestrutura import ROTULO_TIPO

router = APIRouter(
    prefix="/relatorios/graficos",
    tags=["relatorios"],
    dependencies=[Depends(require_module("relatorios"))],
)

ROTULO_STATUS = {
    "estoque": "Em estoque",
    "reservado": "Reservado",
    "em_uso": "Em uso",
    "manutencao": "Manutenção",
    "descartado": "Descartado",
    "emprestado": "Emprestado",
}
ROTULO_MANUT = {"aberta": "Aberta", "em_andamento": "Em andamento", "concluida": "Concluída", "cancelada": "Cancelada"}


def _serie(rows: list[tuple], rotulos: dict[str, str] | None = None) -> list[dict]:
    """Converte [(chave, valor)] em [{rotulo, valor}] ordenado desc, sem nulos."""
    saida = []
    for chave, valor in rows:
        if chave is None or valor in (None, 0):
            continue
        rotulo = rotulos.get(str(chave), str(chave)) if rotulos else str(chave)
        saida.append({"rotulo": rotulo, "valor": valor})
    return sorted(saida, key=lambda x: x["valor"], reverse=True)


def _condicoes(
    dominios: tuple[Dominio, ...],
    *,
    inicio: date | None = None,
    fim: date | None = None,
    planta_id: int | None = None,
    forma_aquisicao: FormaAquisicao | None = None,
    contrato_id: int | None = None,
) -> list:
    """Condições comuns a TODOS os blocos que consultam ativos.

    ## Por que existe

    Antes, cada bloco montava a sua própria consulta. Um filtro acrescentado a
    um bloco valia só ali — e um relatório com **alguns gráficos filtrados e
    outros não** é pior do que nenhum: os números parecem filtrados e não são.

    ## Como usar

    `query.filter(*cond)` quando não há outra condição, ou
    `and_(outra_condicao, *cond)` quando há — dentro de um `join`, por
    exemplo.

    ## A ordem dos dois primeiros itens é invertida de propósito

    Se fosse `deleted_at, dominio`, esta linha casaria com o texto do filtro
    antigo e uma substituição textual a transformaria numa lista que se
    espalha dentro de si mesma — estourando com `UnboundLocalError`.
    """
    cond = [Ativo.dominio.in_(dominios), Ativo.deleted_at.is_(None)]
    if inicio is not None:
        cond.append(Ativo.data_aquisicao >= inicio)
    if fim is not None:
        cond.append(Ativo.data_aquisicao <= fim)
    if planta_id is not None:
        cond.append(Ativo.planta_id == planta_id)
    if forma_aquisicao is not None:
        cond.append(Ativo.forma_aquisicao == forma_aquisicao)
    if contrato_id is not None:
        cond.append(Ativo.contrato_id == contrato_id)
    return cond


@router.get("")
def graficos(
    dominio: InventarioOuTodos = Query(default="ti"),
    meses: int = Query(default=6, ge=1, le=24),
    # --- Filtros personalizados -------------------------------------------
    # Valem para TODOS os blocos. `inicio`/`fim` são sobre a DATA DE
    # AQUISIÇÃO: é o que responde "quanto entrou neste ano".
    inicio: date | None = Query(default=None),
    fim: date | None = Query(default=None),
    planta_id: int | None = Query(default=None),
    forma_aquisicao: FormaAquisicao | None = Query(default=None),
    contrato_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_ativa: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    dominios = inventarios_pedidos(user, dominio)
    if planta_ativa is not None and planta_id not in (None, planta_ativa):
        raise HTTPException(403, "Selecione a planta no escopo atual do relatório")
    planta_id = planta_ativa if planta_ativa is not None else planta_id

    # As condições são calculadas UMA vez e espalhadas em todos os blocos.
    # É o que faz um filtro valer no relatório inteiro.
    cond = _condicoes(
        dominios, inicio=inicio, fim=fim, planta_id=planta_id,
        forma_aquisicao=forma_aquisicao, contrato_id=contrato_id,
    )
    base = db.query(Ativo).filter(*cond)

    # 1) Ativos por status.
    rows = (
        db.query(Ativo.status, func.count(Ativo.id))
        .filter(*cond)
        .group_by(Ativo.status)
        .all()
    )
    status = _serie([(getattr(s, "value", s), c) for s, c in rows], ROTULO_STATUS)

    # 2) Ativos por categoria.
    rows = (
        db.query(Categoria.nome, func.count(Ativo.id))
        .outerjoin(Ativo, and_(Ativo.categoria_id == Categoria.id, *cond))
        .group_by(Categoria.nome)
        .all()
    )
    categoria = _serie([(n, c) for n, c in rows if c])

    # 3) Ativos por localização.
    rows = (
        db.query(Localizacao.nome, func.count(Ativo.id))
        .outerjoin(Ativo, and_(Ativo.localizacao_id == Localizacao.id, *cond))
        .group_by(Localizacao.nome)
        .all()
    )
    localizacao = _serie([(n, c) for n, c in rows if c])

    # 4) Ativos por departamento.
    rows = (
        db.query(Departamento.nome, func.count(Ativo.id))
        .outerjoin(Ativo, and_(Ativo.departamento_id == Departamento.id, *cond))
        .group_by(Departamento.nome)
        .all()
    )
    departamento = _serie([(n, c) for n, c in rows if c])

    # 5) Valor patrimonial por categoria.
    rows = (
        db.query(Categoria.nome, func.coalesce(func.sum(Ativo.valor), 0))
        .outerjoin(Ativo, and_(Ativo.categoria_id == Categoria.id, *cond))
        .group_by(Categoria.nome)
        .all()
    )
    valor_categoria = _serie([(n, float(v or 0)) for n, v in rows if v])

    # 6) Garantias a vencer.
    # Parte de `base`, que já carrega as condições.
    hoje = date.today()
    garantias = [
        {
            "rotulo": f"{d} dias",
            "valor": base.filter(
                Ativo.data_garantia.isnot(None),
                Ativo.data_garantia >= hoje,
                Ativo.data_garantia <= hoje + timedelta(days=d),
            ).count(),
        }
        for d in (30, 60, 90)
    ]

    # 7) Movimentações por mês (entradas x saídas) — agrupado em Python (portável).
    limite = datetime.now(timezone.utc) - timedelta(days=31 * meses)
    escopo_mov = Movimentacao.ativo_id.in_(select(Ativo.id).where(*cond))
    if planta_id is None:
        escopo_mov = or_(
            escopo_mov,
            Movimentacao.produto_id.in_(select(Produto.id).where(Produto.dominio.in_(dominios))),
        )
    movs = db.query(Movimentacao.tipo, Movimentacao.data_mov).filter(
        escopo_mov, Movimentacao.deleted_at.is_(None), Movimentacao.data_mov >= limite,
    )
    buckets: dict[str, dict[str, int]] = {}
    for tipo, data_mov in movs:
        if data_mov is None:
            continue
        chave = data_mov.strftime("%Y-%m")
        b = buckets.setdefault(chave, {"entradas": 0, "saidas": 0})
        if getattr(tipo, "value", tipo) == TipoMov.ENTRADA.value:
            b["entradas"] += 1
        elif getattr(tipo, "value", tipo) == TipoMov.SAIDA.value:
            b["saidas"] += 1

    movimentacoes_mes = [
        {"rotulo": k, "entradas": v["entradas"], "saidas": v["saidas"]} for k, v in sorted(buckets.items())
    ]

    # 8) Manutenções por status (do inventário).
    rows = (
        db.query(Manutencao.status, func.count(Manutencao.id))
        .join(Ativo, Ativo.id == Manutencao.ativo_id)
        .filter(Manutencao.deleted_at.is_(None), *cond)
        .group_by(Manutencao.status)
        .all()
    )
    manutencoes_status = _serie([(getattr(s, "value", s), c) for s, c in rows], ROTULO_MANUT)

    # 9) Séries específicas de cada inventário.
    extra: dict = {}
    if dominio == Dominio.TI:
        rows = (
            db.query(AtivoTI.so, func.count(AtivoTI.ativo_id))
            .join(Ativo, Ativo.id == AtivoTI.ativo_id)
            .filter(*cond)
            .group_by(AtivoTI.so)
            .all()
        )
        extra["por_so"] = _serie([(n or "Desconhecido", c) for n, c in rows])
        rows = (
            db.query(AtivoTI.ram_gb, func.count(AtivoTI.ativo_id))
            .join(Ativo, Ativo.id == AtivoTI.ativo_id)
            .filter(*cond)
            .group_by(AtivoTI.ram_gb)
            .all()
        )
        extra["por_ram"] = _serie([(f"{int(r)} GB" if r else "Não informado", c) for r, c in rows])
    elif dominio == Dominio.INFRA:
        rows = (db.query(AtivoInfra.tipo, func.count(Ativo.id)).join(Ativo, Ativo.id == AtivoInfra.ativo_id)
                .filter(*cond).group_by(AtivoInfra.tipo).order_by(func.count(Ativo.id).desc()).all())
        extra["por_tipo"] = _serie([(ROTULO_TIPO.get(t, "Outro"), c) for t, c in rows])
    elif dominio == Dominio.SMARTPHONE:
        marca = func.coalesce(func.nullif(func.trim(Ativo.marca), ""), "Não informado")
        rows = db.query(marca, func.count(Ativo.id)).filter(*cond).group_by(marca).order_by(func.count(Ativo.id).desc()).all()
        extra["por_marca"] = _serie([(m, c) for m, c in rows])
    elif dominio == Dominio.IMPRESSORA:
        rows = (
            db.query(Ativo.patrimonio, AtivoImpressora.contador_paginas)
            .join(AtivoImpressora, AtivoImpressora.ativo_id == Ativo.id)
            .filter(*cond)
            .order_by(AtivoImpressora.contador_paginas.desc())
            .limit(12)
            .all()
        )
        extra["contador_por_impressora"] = _serie([(p, int(c or 0)) for p, c in rows])
        rows = (
            db.query(SuprimentoImpressora.modelo, SuprimentoImpressora.tipo, SuprimentoImpressora.estoque_atual)
            .join(Ativo, Ativo.id == SuprimentoImpressora.ativo_id)
            .filter(
                *cond,
                SuprimentoImpressora.deleted_at.is_(None),
                SuprimentoImpressora.estoque_atual <= SuprimentoImpressora.estoque_minimo,
            )
            .all()
        )
        extra["suprimentos_baixos"] = _serie(
            [(f"{m or getattr(t, 'value', t)}", 1) for m, t, _e in rows]
        )

    # 10) Parque: comprado x locado, e o custo mensal.
    #
    # Depois da locação, "valor do parque" deixou de ser um número só. Somar
    # patrimônio com mensalidade daria um valor sem significado — por isso o
    # relatório separa as duas naturezas, como o financeiro já faz.
    parque = _parque(db, cond, planta_id)

    return {
        "dominio": dominio,
        "status": status,
        "categoria": categoria,
        "localizacao": localizacao,
        "departamento": departamento,
        "valor_categoria": valor_categoria,
        "garantias": garantias,
        "movimentacoes_mes": movimentacoes_mes,
        "manutencoes_status": manutencoes_status,
        "parque": parque,
        "extra": extra,
        "atualizado_em": datetime.now(timezone.utc).isoformat(),
    }


def _parque(db: Session, cond: list, planta_id: int | None) -> dict:
    """Composição do parque por forma de aquisição, e o custo da locação.

    Comprado e locado têm naturezas diferentes: um é patrimônio que perde
    valor, o outro é serviço pago todo mês. O gráfico precisa dos dois
    separados — é o que o gestor usa para decidir renovação.
    """
    linhas = (
        db.query(Ativo.forma_aquisicao, func.count(Ativo.id))
        .filter(*cond)
        .group_by(Ativo.forma_aquisicao)
        .all()
    )
    contagem = {}
    for forma, quantos in linhas:
        chave = getattr(forma, "value", forma) or "comprado"
        contagem[chave] = quantos

    comprados = contagem.get("comprado", 0)
    locados = contagem.get("locado", 0)

    # Valor patrimonial: o que não é locado. Um locado não é bem da empresa.
    #
    # `!=` sozinho **exclui NULL**: em SQL, `NULL != 'locado'` é nulo, não
    # verdadeiro. Como "não informado" passou a ser um estado válido, sem o
    # `is_(None)` todo ativo sem aquisição preenchida sumiria do valor
    # patrimonial — e o parque apareceria valendo menos do que vale.
    valor_comprado = (
        db.query(func.coalesce(func.sum(Ativo.valor), 0))
        .filter(
            *cond,
            or_(
                Ativo.forma_aquisicao.is_(None),
                Ativo.forma_aquisicao != FormaAquisicao.LOCADO,
            ),
        )
        .scalar()
        or 0
    )

    # Custo mensal: a soma das mensalidades dos contratos que cobrem ativos
    # que passam pelo filtro. Contar o contrato inteiro inflaria um recorte
    # que talvez seja só parte dele.
    consulta_contratos = (
        db.query(
            Contrato.numero,
            Contrato.valor_mensal,
            func.count(Ativo.id).label("quantos"),
        )
        .join(Ativo, and_(Ativo.contrato_id == Contrato.id, *cond))
        .filter(
            Contrato.deleted_at.is_(None),
            Contrato.valor_mensal.isnot(None),
        )
    )
    contratos = aplicar_filtro(consulta_contratos, Contrato, planta_id).group_by(Contrato.id).all()

    custo_mensal = 0.0
    top = []
    for numero, mensal, quantos in contratos:
        valor = float(mensal or 0)
        custo_mensal += valor
        top.append({
            "contrato": numero,
            "mensal": round(valor, 2),
            "ativos": quantos,
            # Custo por equipamento DESTE recorte — é o número que a gestão
            # compara entre contratos.
            "por_ativo": round(valor / quantos, 2) if quantos else 0,
        })

    top.sort(key=lambda x: x["mensal"], reverse=True)

    return {
        "comprados": comprados,
        "locados": locados,
        # Composição para o gráfico de rosca.
        "composicao": _serie([
            ("comprado", comprados),
            ("locado", locados),
        ], {"comprado": "Comprado", "locado": "Locado"}),
        "valor_patrimonial": round(float(valor_comprado), 2),
        "custo_mensal": round(custo_mensal, 2),
        "custo_12_meses": round(custo_mensal * 12, 2),
        # Os maiores contratos: é onde a renovação vale negociação.
        "top_contratos": top[:8],
    }
