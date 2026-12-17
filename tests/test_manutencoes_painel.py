"""Painel de manutenções: prazo em dias úteis, orçamento, garantia e troca."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from app.models.core import Manutencao
from app.routers.manutencoes import _dias_uteis
from tests.conftest import TestingSession

API = "/api/v1/manutencoes"


def _ativo(client, h, serie, valor=None, garantia=None):
    corpo = {"dominio": "ti", "patrimonio": serie, "numero_serie": serie, "modelo": "EliteDesk", "tipo_item": "ativo"}
    if valor is not None:
        corpo["valor"] = valor
    if garantia is not None:
        corpo["data_garantia"] = garantia
    r = client.post("/api/v1/ativos", json=corpo, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _abrir(client, h, ativo_id, **extra):
    r = client.post(API, json={"ativo_id": ativo_id, "descricao": "Não liga", **extra}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _envelhecer(mid, dias):
    with TestingSession() as db:
        db.get(Manutencao, mid).data_abertura = datetime.now(timezone.utc) - timedelta(days=dias)
        db.commit()


def test_dias_uteis_pula_fim_de_semana():
    sexta = date(2026, 12, 11)
    assert _dias_uteis(sexta, sexta + timedelta(days=3)) == 1      # sábado, domingo, segunda
    assert _dias_uteis(sexta, sexta + timedelta(days=7)) == 5
    assert _dias_uteis(sexta, sexta) == 0


def test_fora_do_prazo_e_resumo(client, auth_headers):
    a = _ativo(client, auth_headers, "MT-1")
    atrasada = _abrir(client, auth_headers, a)
    _envelhecer(atrasada, 14)          # 14 corridos = 10 úteis > SLA de 5
    no_prazo = _abrir(client, auth_headers, _ativo(client, auth_headers, "MT-2"), prazo_dias=20)
    _envelhecer(no_prazo, 14)

    dados = client.get(f"{API}/painel", headers=auth_headers).json()
    por_id = {i["id"]: i for i in dados["itens"]}
    assert por_id[atrasada]["fora_prazo"] is True and por_id[atrasada]["dias_uteis"] == 10
    assert por_id[no_prazo]["fora_prazo"] is False
    assert por_id[atrasada]["os"] == f"OS-{atrasada:04d}"
    assert dados["resumo"]["abertas"] == 2 and dados["resumo"]["fora_prazo"] == 1
    assert dados["resumo"]["com_equipe"] == 2


def test_orcamento_aprovado_vira_custo_e_alerta_de_troca(client, auth_headers):
    a = _ativo(client, auth_headers, "MT-3", valor=1000)
    antiga = _abrir(client, auth_headers, a, custo=300)
    client.patch(f"{API}/{antiga}", json={"status": "concluida", "comentario_conclusao": "Fonte trocada"}, headers=auth_headers)
    nova = _abrir(client, auth_headers, a)
    r = client.patch(f"{API}/{nova}", json={"orcamento": 350}, headers=auth_headers)
    assert r.json()["orcamento_status"] == "pendente"

    item = next(i for i in client.get(f"{API}/painel", headers=auth_headers).json()["itens"] if i["id"] == nova)
    # 300 já gastos + 350 orçados = 65% do valor pago.
    assert item["reparos_12m"] == 2 and item["percentual_valor"] == 65 and item["avaliar_troca"] is True

    r = client.post(f"{API}/{nova}/orcamento", json={"aprovar": True}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["custo"] == 350 and r.json()["status"] == "em_andamento"
    assert client.post(f"{API}/{nova}/orcamento", json={"aprovar": False}, headers=auth_headers).status_code == 400


def test_garantia_evita_custo_e_aparece_para_acionar(client, auth_headers):
    vigente = (date.today() + timedelta(days=200)).isoformat()
    a = _ativo(client, auth_headers, "MT-4", garantia=vigente)
    paga = _abrir(client, auth_headers, a)          # aberta sem marcar a garantia
    dados = client.get(f"{API}/painel", headers=auth_headers).json()
    assert [i["id"] for i in dados["na_garantia"]] == [paga]

    coberta = _abrir(client, auth_headers, _ativo(client, auth_headers, "MT-5", garantia=vigente), em_garantia=True, orcamento=900)
    client.post(f"{API}/{coberta}/orcamento", json={"aprovar": True}, headers=auth_headers)
    client.patch(f"{API}/{coberta}", json={"status": "concluida", "comentario_conclusao": "Trocada pelo fabricante"}, headers=auth_headers)
    resumo = client.get(f"{API}/painel", headers=auth_headers).json()["resumo"]
    assert resumo["evitado_garantia_mes"] == 900 and resumo["custo_mes"] == 0
