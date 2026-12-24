"""Relatórios que leem só as colunas que usam.

Montar a ficha inteira de cada equipamento era quase todo o tempo deles. Aqui
ficam travadas as duas coisas que importam: os valores continuam certos (com
tudo preenchido e com tudo vazio) e a ficha inteira não volta a ser carregada.
"""
from __future__ import annotations

import csv
import io
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import event

from app.models.contagem import Contagem, ContagemItem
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
from tests.conftest import TestingSession

ONTEM = datetime.now(timezone.utc) - timedelta(days=1)


@pytest.fixture
def dados(client, auth_headers):
    with TestingSession.begin() as db:
        sala, outra = Localizacao(nome="Sala Azul", planta_id=1), Localizacao(nome="Sala Verde", planta_id=1)
        forn = Fornecedor(nome="Assistência Sul")
        contrato = Contrato(numero="CT-LEVE", tipo="locacao", inicio=date.today() - timedelta(days=90),
                            fim=date.today() + timedelta(days=30), fornecedor=forn, planta_id=1, valor_mensal=300)
        prod = Produto(sku="TN-1", nome="Toner preto", dominio="impressora", tipo_item="consumivel")
        completo = Ativo(patrimonio="LV-1", numero_serie="S1", dominio="ti", tipo_item="ativo", modelo="M1", marca="Dell",
                         planta_id=1, valor=1000, status="em_uso", data_garantia=date.today() - timedelta(days=5),
                         localizacao=sala, departamento=Departamento(nome="Fiscal", planta_id=1),
                         categoria=Categoria(nome="Notebook", planta_id=1), contrato=contrato)
        vazio = Ativo(patrimonio="LV-2", numero_serie="S2", dominio="ti", tipo_item="ativo", planta_id=1, status="em_uso", localizacao=outra)
        excluido = Ativo(patrimonio="LV-3", numero_serie="S3", dominio="ti", tipo_item="ativo", planta_id=1, status="em_uso",
                         contrato=contrato, deleted_at=ONTEM)
        db.add_all([completo, vazio, excluido, prod])
        db.flush()
        db.add_all([
            Manutencao(ativo_id=completo.id, data_abertura=date.today(), fornecedor=forn, custo=50, tecnico="Rui"),
            Manutencao(ativo_id=vazio.id, data_abertura=date.today() - timedelta(days=1)),
            Movimentacao(tipo="transferencia", ativo_id=completo.id, quantidade=1, data_mov=ONTEM, observacoes="mudou"),
            Movimentacao(tipo="entrada", produto_id=prod.id, quantidade=7, data_mov=ONTEM - timedelta(days=1)),
        ])
        contagem = Contagem(nome="C1", planta_id=1, localizacao_id=sala.id, status="aberta", aberta_em=ONTEM)
        db.add(contagem)
        db.flush()
        # O LV-2 está em outra sala e foi lido duas vezes: conta uma vez só.
        db.add_all([ContagemItem(contagem_id=contagem.id, ativo_id=a.id, codigo_lido=a.patrimonio, resultado="conforme")
                    for a in (completo, vazio, vazio)])


def _csv(client, h, nome):
    r = client.get(f"/api/v1/relatorios/{nome}?formato=csv", headers=h)
    assert r.status_code == 200, r.text
    texto = r.content.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(texto), delimiter=";" if ";" in texto.splitlines()[0] else ","))[1:]


def _ver(client, h, chave):
    r = client.get(f"/api/v1/relatorios/ver/{chave}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_arquivos_trazem_os_nomes_ligados_e_deixam_vazio_o_que_falta(client, auth_headers, dados):
    inventario = _csv(client, auth_headers, "inventario")
    assert [linha[0] for linha in inventario] == ["LV-1", "LV-2"]
    assert inventario[0][4:7] == ["em_uso", "Sala Azul", "Fiscal"]
    assert inventario[1][5:9] == ["Sala Verde", "", "", ""]

    movimentos = _csv(client, auth_headers, "movimentacoes")
    assert [linha[1:5] for linha in movimentos] == [["transferencia", "LV-1", "", "1"], ["entrada", "", "Toner preto", "7"]]

    consertos = _csv(client, auth_headers, "manutencoes")
    assert [(linha[0], linha[4], linha[6]) for linha in consertos] == [("LV-1", "Assistência Sul", "Rui"), ("LV-2", "", "")]


def test_relatorios_da_tela_continuam_com_os_mesmos_numeros(client, auth_headers, dados):
    assert _ver(client, auth_headers, "contratos")["tabela"]["linhas"][0]["ativos"] == 1  # o excluído não conta
    sala = _ver(client, auth_headers, "conferencias")["tabela"]["linhas"][0]
    assert (sala["lidos"], sala["fora"]) == (2, 1)
    garantia = _ver(client, auth_headers, "garantias")["tabela"]["linhas"][0]
    assert (garantia["patrimonio"], garantia["departamento"], garantia["dias"]) == ("LV-1", "Fiscal", -5)
    for agrupar, nomes in (("categoria", {"Notebook", "Sem categoria"}), ("departamento", {"Fiscal", "Sem departamento"}),
                           ("localizacao", {"Sala Azul", "Sala Verde"})):
        linhas = _ver(client, auth_headers, f"ativos_status?agrupar={agrupar}")["tabela"]["linhas"]
        assert {linha["grupo"] for linha in linhas} == nomes


@contextmanager
def _fichas_montadas():
    """Conta quantos equipamentos, consertos e movimentações foram carregados por inteiro."""
    contagem = {"n": 0}

    def _uma(*_args):
        contagem["n"] += 1

    classes = (Ativo, Manutencao, Movimentacao)
    for classe in classes:
        event.listen(classe, "load", _uma)
    try:
        yield contagem
    finally:
        for classe in classes:
            event.remove(classe, "load", _uma)


@pytest.mark.parametrize("rota", [
    *(f"/relatorios/{nome}?formato=csv" for nome in ("inventario", "movimentacoes", "manutencoes", "garantias")),
    *(f"/relatorios/ver/{chave}" for chave in ("ativos_status", "ativos_departamento", "garantias", "manutencoes", "paginas", "contratos", "conferencias")),
    *(f"/financeiro/{nome}" for nome in ("painel", "resumo", "depreciacao", "garantias", "tco", "rateio", "custo-por-pagina")),
    "/painel-gestor/visao",
])
def test_nao_monta_a_ficha_inteira_de_cada_registro(client, auth_headers, dados, rota):
    with _fichas_montadas() as fichas:
        assert client.get(f"/api/v1{rota}", headers=auth_headers).status_code == 200
    # O painel do gestor mostra as últimas movimentações do estoque: aqui, só a entrada do toner.
    assert fichas["n"] == (1 if "gestor" in rota else 0)
