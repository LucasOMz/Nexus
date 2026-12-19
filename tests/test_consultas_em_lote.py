"""Relatórios e exportações não fazem uma consulta por linha (N+1).

## O que estes testes travam

Com poucos registros, buscar o relacionamento de cada linha passa
despercebido. Com 20 mil ativos e 80 mil movimentações, a exportação completa
fazia 60 mil consultas (30 s, o navegador desistia) e o relatório de
movimentações, 20 mil (17 s).

A regra testada: **o número de consultas não cresce com o número de linhas**.
Cada rota roda com 3 e com 15 ativos, e as duas contagens têm de bater.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, timedelta

import pytest
from sqlalchemy import event

from app.models.contrato import Contrato
from app.models.core import (
    Ativo,
    Categoria,
    Departamento,
    Fornecedor,
    Localizacao,
    Manutencao,
    Movimentacao,
    Produto,
)
from tests.conftest import TestingSession, engine


@contextmanager
def _contar():
    contagem = {"n": 0}

    def _uma(*_args):
        contagem["n"] += 1

    event.listen(engine, "before_cursor_execute", _uma)
    try:
        yield contagem
    finally:
        event.remove(engine, "before_cursor_execute", _uma)


def _popular(inicio: int, quantos: int) -> None:
    """Cada ativo com relacionamentos PRÓPRIOS — o pior caso do N+1."""
    with TestingSession.begin() as db:
        for i in range(inicio, inicio + quantos):
            cat = Categoria(nome=f"Cat {i}", planta_id=1)
            forn = Fornecedor(nome=f"Fornecedor {i}")
            loc = Localizacao(nome=f"Sala {i}", planta_id=1)
            dep = Departamento(nome=f"Depto {i}", planta_id=1)
            prod = Produto(sku=f"SKU-{i}", nome=f"Toner {i}", categoria=cat, fornecedor=forn,
                           dominio="impressora", tipo_item="consumivel")
            contrato = Contrato(numero=f"CT-{i}", tipo="locacao", inicio=date.today() - timedelta(days=300),
                                fim=date.today() + timedelta(days=20), fornecedor=forn, planta_id=1)
            db.add_all([cat, forn, loc, dep, prod, contrato])
            db.flush()
            ativo = Ativo(planta_id=1, dominio="ti", status="em_uso", patrimonio=f"PAT-{i}",
                          numero_serie=f"SN-{i}", categoria_id=cat.id, fornecedor_id=forn.id,
                          localizacao_id=loc.id, departamento_id=dep.id, contrato_id=contrato.id)
            db.add(ativo)
            db.flush()
            db.add_all([
                Movimentacao(tipo="transferencia", ativo_id=ativo.id, quantidade=1),
                Movimentacao(tipo="entrada", produto_id=prod.id, quantidade=2),
                Manutencao(ativo_id=ativo.id, status="aberta", fornecedor_id=forn.id),
            ])


ROTAS = [
    "/api/v1/admin/exportar",
    "/api/v1/relatorios/movimentacoes",
    "/api/v1/relatorios/inventario",
    "/api/v1/relatorios/manutencoes",
    "/api/v1/notificacoes",
]


@pytest.mark.parametrize("rota", ROTAS)
def test_consultas_nao_crescem_com_as_linhas(client, auth_headers, rota):
    h = {**auth_headers, "X-Planta-Id": "1"}

    _popular(0, 3)
    client.get(rota, headers=h)  # aquece (cache de sessão, sincronização de avisos)
    with _contar() as poucos:
        r = client.get(rota, headers=h)
    assert r.status_code == 200, r.text

    _popular(3, 12)
    client.get(rota, headers=h)
    with _contar() as muitos:
        r = client.get(rota, headers=h)
    assert r.status_code == 200, r.text

    assert muitos["n"] == poucos["n"], (
        f"{rota}: {poucos['n']} consultas com 3 ativos, {muitos['n']} com 15 — "
        "algum relacionamento está sendo buscado linha a linha"
    )
