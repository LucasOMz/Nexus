"""Intervalos de coleta do agente, definidos no Nexus.

O agente lê os dois números na resposta de cada inventário: é assim que uma
mudança feita na tela de administração alcança a frota sem reinstalar nada.
"""
import pytest

from app.models import Ativo
from app.models.agente import TokenAgente
from app.models.core import ConfiguracaoSistema
from app.services.agente_service import hash_segredo
from tests.conftest import TestingSession

TOKEN = "maquina-intervalo"


@pytest.fixture
def agente(client):
    with TestingSession() as db:
        db.add(Ativo(id=301, dominio="ti", planta_id=1, patrimonio="PC-301", numero_serie="SN-301"))
        db.flush()
        db.add(TokenAgente(id=31, ativo_id=301, prefixo="maq-31", token_hash=hash_segredo(TOKEN)))
        db.commit()
    return {"Authorization": f"Bearer {TOKEN}"}


def _inventario(client, headers):
    r = client.post("/api/v1/agente/inventario", json={"basico": {"hostname": "PC-301"}}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_padrao_e_uma_hora(client, agente):
    assert _inventario(client, agente)["intervalo_inventario_minutos"] == 60


def test_admin_altera_e_o_agente_recebe_no_proximo_envio(client, auth_headers, agente):
    r = client.put("/api/v1/admin/config", headers=auth_headers,
                   json={"intervalo_inventario_minutos": 240, "intervalo_software_horas": 6})
    assert r.status_code == 200, r.text
    assert r.json()["intervalo_inventario_minutos"] == 240

    corpo = _inventario(client, agente)
    assert corpo["intervalo_inventario_minutos"] == 240
    assert corpo["intervalo_software_horas"] == 6
    assert client.get("/api/v1/admin/config", headers=auth_headers).json()["intervalo_inventario_minutos"] == 240


@pytest.mark.parametrize("minutos", [0, 14, 1441])
def test_fora_da_faixa_e_recusado(client, auth_headers, minutos):
    r = client.put("/api/v1/admin/config", headers=auth_headers, json={"intervalo_inventario_minutos": minutos})
    assert r.status_code == 422


def test_valor_antigo_no_banco_e_limitado_na_resposta(client, agente):
    """Um número gravado fora da faixa (banco editado à mão) não paralisa nem inunda a frota."""
    with TestingSession() as db:
        cfg = db.get(ConfiguracaoSistema, 1) or ConfiguracaoSistema(id=1)
        cfg.intervalo_inventario_minutos = 1
        db.merge(cfg)
        db.commit()
    assert _inventario(client, agente)["intervalo_inventario_minutos"] == 15


def test_validar_senha_informa_se_ha_senha_definida(client, auth_headers, agente):
    """Sem senha, a validação passa mas avisa: a bandeja usa isso para não
    deixar ninguém trocar o vínculo da máquina sem senha definida."""
    r = client.post("/api/v1/agente/validar-senha", json={"senha": "qualquer"}, headers=agente)
    assert r.status_code == 200
    assert r.json() == {"ok": True, "senha_definida": False}

    assert client.post("/api/v1/admin/agentes/senha", headers=auth_headers,
                       json={"senha": "Trava-123"}).status_code == 200
    assert client.post("/api/v1/agente/validar-senha", json={"senha": "errada"},
                       headers=agente).status_code == 403
    r = client.post("/api/v1/agente/validar-senha", json={"senha": "Trava-123"}, headers=agente)
    assert r.json() == {"ok": True, "senha_definida": True}
