"""Tela de Relatórios: catálogo, cada relatório, exportação e agendamento."""
from __future__ import annotations

import io
import zipfile
from datetime import datetime

import pytest

from app.services import relatorios_agendados
from app.services.relatorios_catalogo import CATALOGO
from tests.conftest import TestingSession


def _ativo(client, h, patrimonio, **extra):
    corpo = {"dominio": "ti", "patrimonio": patrimonio, "numero_serie": f"NS-{patrimonio}", "tipo_item": "ativo",
             "modelo": "ThinkPad", **extra}
    r = client.post("/api/v1/ativos", json=corpo, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def test_catalogo_lista_os_relatorios_por_grupo(client, auth_headers):
    r = client.get("/api/v1/relatorios/catalogo", headers=auth_headers)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert [g["nome"] for g in corpo["grupos"]] == ["Inventário", "Movimentação", "Gestão"]
    assert sum(len(g["relatorios"]) for g in corpo["grupos"]) == len(CATALOGO)


@pytest.mark.parametrize("chave", list(CATALOGO))
def test_todo_relatorio_abre_vazio_ou_com_dados(client, auth_headers, chave):
    _ativo(client, auth_headers, f"RC-{chave}", valor=1000, data_garantia="2020-01-01", status="em_uso")
    r = client.get(f"/api/v1/relatorios/ver/{chave}", headers=auth_headers)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["titulo"] and "tabela" in corpo and corpo["tabela"]["colunas"]


def test_ativos_por_status_agrupa_e_soma(client, auth_headers):
    _ativo(client, auth_headers, "RS-1", valor=1000, status="em_uso")
    _ativo(client, auth_headers, "RS-2", valor=500, status="estoque")
    corpo = client.get("/api/v1/relatorios/ver/ativos_status?agrupar=categoria", headers=auth_headers).json()
    assert corpo["total"] == 2
    linha = corpo["tabela"]["linhas"][0]
    assert (linha["em_uso"], linha["estoque"], linha["total"], linha["valor"]) == (1, 1, 2, 1500)
    assert {i["chave"] for i in corpo["composicao"]["itens"]} == {"em_uso", "estoque"}
    assert client.get("/api/v1/relatorios/ver/ativos_status?agrupar=xyz", headers=auth_headers).status_code == 422


def test_exporta_excel_de_verdade(client, auth_headers):
    _ativo(client, auth_headers, "RX-1", valor=10)
    r = client.get("/api/v1/relatorios/ver/ativos_status/arquivo?formato=xlsx", headers=auth_headers)
    assert r.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert "xl/worksheets/sheet1.xml" in z.namelist()
        assert "Em uso" in z.read("xl/worksheets/sheet1.xml").decode()
    assert client.get("/api/v1/relatorios/ver/ativos_status/arquivo?formato=pdf", headers=auth_headers).content[:4] == b"%PDF"


def test_salvar_e_agendar(client, auth_headers, monkeypatch):
    monkeypatch.setattr("app.services.email_service.pronto", lambda db: (True, ""))
    r = client.post("/api/v1/relatorios/salvos", headers=auth_headers,
                    json={"nome": "Fechamento mensal", "relatorio": "ativos_status", "params": {"agrupar": "categoria", "lixo": 1}})
    assert r.status_code == 201, r.text
    salvo = r.json()
    assert salvo["params"] == {"agrupar": "categoria"}

    me = client.get("/api/v1/auth/me", headers=auth_headers).json()
    r = client.put(f"/api/v1/relatorios/salvos/{salvo['id']}/agenda", headers=auth_headers,
                   json={"dias": [0], "hora": "08:00", "emails": [me["email"]]})
    assert r.status_code == 200, r.text
    assert r.json()["agenda"]["resumo"] == "toda segunda, 08:00"
    assert client.put(f"/api/v1/relatorios/salvos/{salvo['id']}/agenda", headers=auth_headers,
                      json={"dias": [0], "hora": "08:00", "emails": ["sem arroba"]}).status_code == 422

    enviados = []
    from app.services import email_service
    original = email_service.enviar
    email_service.enviar = lambda db, para, assunto, texto, html=None: enviados.append((para, assunto, html))
    try:
        segunda = datetime(2026, 12, 14, 9, 0).astimezone()
        with TestingSession() as db:
            assert relatorios_agendados.despachar(db, segunda) == 1
            assert relatorios_agendados.despachar(db, segunda) == 0, "uma vez por dia"
            terca = datetime(2026, 12, 15, 9, 0).astimezone()
            assert relatorios_agendados.despachar(db, terca) == 0
    finally:
        email_service.enviar = original
    assert enviados[0][1] == "Relatório: Fechamento mensal"
    assert "<table" in enviados[0][2]

    r = client.put(f"/api/v1/relatorios/salvos/{salvo['id']}/agenda", headers=auth_headers)
    assert r.status_code == 200 and r.json()["agenda"] is None
