"""Calendário de empréstimos: devoluções, reservas, atrasados e próximos 7 dias."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from app.models.core import Ativo
from app.models.emprestimo import ChecklistItem
from app.models.enums import StatusAtivo
from tests.conftest import TestingSession

API = "/api/v1/calendario/agenda"


@pytest.fixture
def checklist(client):
    with TestingSession() as db:
        db.query(ChecklistItem).delete()
        db.add(ChecklistItem(rotulo="Liga", ordem=0, na_entrega=True, na_devolucao=True))
        db.commit()


def _ativo(client, h, patrimonio, modelo="Latitude"):
    r = client.post("/api/v1/ativos", json={"dominio": "ti", "patrimonio": patrimonio, "numero_serie": f"NS-{patrimonio}",
                                             "tipo_item": "ativo", "marca": "Dell", "modelo": modelo}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def _dia(delta: int) -> str:
    return datetime.combine(date.today() + timedelta(days=delta), datetime.min.time(),
                            tzinfo=timezone.utc).replace(hour=12).isoformat()


def _iso(delta: int) -> str:
    return (date.today() + timedelta(days=delta)).isoformat()


def _emprestar(client, h, ativo_id, nome, retirar=True, **datas):
    r = client.post("/api/v1/emprestimos", json={"ativo_id": ativo_id, "retirado_por_nome": nome, **datas}, headers=h)
    assert r.status_code == 201, r.text
    emp = r.json()
    if retirar:
        r = client.post(f"/api/v1/emprestimos/{emp['id']}/retirar", json={
            "itens": [{"rotulo": "Liga", "ok": True}], "confirmar_termo": True}, headers=h)
        assert r.status_code == 200, r.text
    return emp


def _agenda(client, h, inicio=-10, fim=20):
    r = client.get(API, params={"inicio": _iso(inicio), "fim": _iso(fim), "dominio": "ti"}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_agenda_marca_devolucao_reserva_e_atraso(client, auth_headers, checklist):
    h = auth_headers
    atrasado = _emprestar(client, h, _ativo(client, h, "CA-1")["id"], "Júlia", devolucao_prevista=_dia(-6))
    hoje = _emprestar(client, h, _ativo(client, h, "CA-2")["id"], "Pedro", devolucao_prevista=_dia(0))
    projetor = _ativo(client, h, "CA-3", modelo="Projetor")
    reserva = _emprestar(client, h, projetor["id"], "Diretoria", retirar=False,
                         retirada_prevista=_dia(1), devolucao_prevista=_dia(2))

    d = _agenda(client, h)
    por_id = {ev["id"]: ev for ev in d["eventos"]}
    assert por_id[atrasado["id"]]["tipo"] == "devolucao" and por_id[atrasado["id"]]["atrasado"]
    assert por_id[atrasado["id"]]["data"] == _iso(-6) and por_id[atrasado["id"]]["dias_atraso"] == 6
    assert por_id[hoje["id"]]["data"] == _iso(0) and not por_id[hoje["id"]]["atrasado"]
    assert por_id[reserva["id"]]["tipo"] == "reserva" and por_id[reserva["id"]]["data"] == _iso(1), "reserva fica no dia da retirada"
    assert por_id[reserva["id"]]["nome"] == "Dell Projetor"

    assert [ev["id"] for ev in d["atrasados"]] == [atrasado["id"]]
    assert {ev["id"] for ev in d["hoje"]} == {hoje["id"], reserva["id"]}, "hoje: o que volta hoje e a reserva que sai amanhã"
    assert d["resumo"] == {"devolucoes": 2, "reservas": 1, "atrasados": 1}


def test_proximos_7_dias_agrupa_devolucoes_do_mesmo_dia(client, auth_headers, checklist):
    h = auth_headers
    for n in range(3):
        _emprestar(client, h, _ativo(client, h, f"PX-{n}")["id"], f"Pessoa {n}", devolucao_prevista=_dia(2))
    _emprestar(client, h, _ativo(client, h, "PX-9")["id"], "Bia", devolucao_prevista=_dia(4))

    proximos = _agenda(client, h)["proximos"]
    agrupado = next(p for p in proximos if p["data"] == _iso(2))
    assert agrupado["quantidade"] == 3 and agrupado["titulo"].startswith("3 devoluções")
    sozinho = next(p for p in proximos if p["data"] == _iso(4))
    assert sozinho["titulo"] == "PX-9 · Dell Latitude volta" and "Bia" in sozinho["detalhe"]


def test_periodo_filtra_mas_paineis_nao(client, auth_headers, checklist):
    h = auth_headers
    antigo = _emprestar(client, h, _ativo(client, h, "PE-1")["id"], "Leo", devolucao_prevista=_dia(-40))
    d = _agenda(client, h, inicio=-10, fim=10)
    assert all(ev["id"] != antigo["id"] for ev in d["eventos"]), "fora do mês aberto"
    assert [ev["id"] for ev in d["atrasados"]] == [antigo["id"]], "o atrasado continua no painel"


def test_ativo_emprestado_a_mao_tambem_aparece(client, auth_headers):
    h = auth_headers
    a = _ativo(client, h, "MAO-1")
    with TestingSession() as db:
        ativo = db.get(Ativo, a["id"])
        ativo.status = StatusAtivo.EMPRESTADO
        ativo.emprestado_em = date.today() - timedelta(days=2)
        ativo.devolucao_prevista = date.today() + timedelta(days=3)
        db.commit()
    ev = next(ev for ev in _agenda(client, h)["eventos"] if ev["ativo_id"] == a["id"])
    assert ev["origem"] == "ativo" and ev["id"] is None and ev["data"] == _iso(3)
