"""Agenda de empréstimos: painel da semana, reserva futura, prazo e cobrança."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from app.models.emprestimo import ChecklistItem, Emprestimo
from tests.conftest import TestingSession


@pytest.fixture
def checklist(client):
    db = TestingSession()
    db.query(ChecklistItem).delete()
    db.add(ChecklistItem(rotulo="Liga", ordem=0, na_entrega=True, na_devolucao=True))
    db.commit()
    db.close()


def _ativo(client, h, patrimonio):
    r = client.post("/api/v1/ativos", json={
        "dominio": "ti", "patrimonio": patrimonio, "numero_serie": f"NS-{patrimonio}",
        "tipo_item": "ativo", "modelo": "Latitude",
    }, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def _dia(delta: int) -> str:
    return datetime.combine(date.today() + timedelta(days=delta), datetime.min.time(),
                            tzinfo=timezone.utc).replace(hour=12).isoformat()


def _reservar(client, h, ativo_id, nome="Ana", **datas):
    return client.post("/api/v1/emprestimos", json={
        "ativo_id": ativo_id, "retirado_por_nome": nome, **datas,
    }, headers=h)


def _retirar(client, h, emp_id):
    r = client.post(f"/api/v1/emprestimos/{emp_id}/retirar", json={
        "itens": [{"rotulo": "Liga", "ok": True}], "confirmar_termo": True,
    }, headers=h)
    assert r.status_code == 200, r.text


def _status(client, h, ativo_id):
    return client.get(f"/api/v1/ativos/{ativo_id}", headers=h).json()["status"]


def test_painel_mostra_agenda_atraso_e_devolucao_de_hoje(client, auth_headers, checklist):
    a = _ativo(client, auth_headers, "RES-01")
    b = _ativo(client, auth_headers, "RES-02")
    c = _ativo(client, auth_headers, "RES-03")
    atrasado = _reservar(client, auth_headers, a["id"], "Mateus", devolucao_prevista=_dia(-3)).json()
    _retirar(client, auth_headers, atrasado["id"])
    hoje = _reservar(client, auth_headers, b["id"], "Rafael", devolucao_prevista=_dia(0)).json()
    _retirar(client, auth_headers, hoje["id"])
    # c passa a fazer parte das reservas e fica livre de novo.
    cancelado = _reservar(client, auth_headers, c["id"], "Carla").json()
    client.post(f"/api/v1/emprestimos/{cancelado['id']}/cancelar", headers=auth_headers)
    assert _status(client, auth_headers, c["id"]) == "estoque", "cancelar devolve o equipamento"

    r = client.get("/api/v1/emprestimos/painel", headers=auth_headers)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["resumo"]["com_alguem"] == 2
    assert p["resumo"]["atrasados"] == 1
    assert p["resumo"]["devolvem_hoje"] == 1
    assert p["resumo"]["total_reserva"] == 3
    assert p["resumo"]["disponiveis"] == 1
    assert p["atrasados"][0]["pessoa"] == "Mateus" and p["atrasados"][0]["dias_atraso"] == 3
    assert p["devolvem_hoje"][0]["patrimonio"] == "RES-02"

    linha = next(x for x in p["equipamentos"] if x["patrimonio"] == "RES-01")
    faixa = linha["faixas"][0]
    assert faixa["atrasado"] and faixa["fim"] == date.today().isoformat()
    segunda = date.fromisoformat(p["semana"]["inicio"])
    assert segunda.weekday() == 0

    # Semana que vem: o atrasado ainda não voltou, mas a faixa termina hoje.
    r = client.get("/api/v1/emprestimos/painel", params={"inicio": (segunda + timedelta(days=7)).isoformat()},
                   headers=auth_headers).json()
    assert all(not x["faixas"] for x in r["equipamentos"])


def test_reserva_futura_sem_cruzar_datas(client, auth_headers, checklist):
    a = _ativo(client, auth_headers, "RES-10")
    atual = _reservar(client, auth_headers, a["id"], "Rafael", devolucao_prevista=_dia(2)).json()
    _retirar(client, auth_headers, atual["id"])

    # Sem data de saída: continua recusada, como antes.
    assert _reservar(client, auth_headers, a["id"], "Juliana").status_code == 400
    # Cruzando com o prazo de quem está com ele: recusada.
    r = _reservar(client, auth_headers, a["id"], "Juliana",
                  retirada_prevista=_dia(1), devolucao_prevista=_dia(4))
    assert r.status_code == 400 and "cruzam" in r.json()["detail"]
    # Depois do prazo: aceita, e o ativo continua com quem está agora.
    r = _reservar(client, auth_headers, a["id"], "Juliana",
                  retirada_prevista=_dia(3), devolucao_prevista=_dia(5))
    assert r.status_code == 201, r.text
    proxima = r.json()
    assert _status(client, auth_headers, a["id"]) == "emprestado"

    # Não sai antes de o outro voltar.
    r = client.post(f"/api/v1/emprestimos/{proxima['id']}/retirar", json={
        "itens": [{"rotulo": "Liga", "ok": True}], "confirmar_termo": True}, headers=auth_headers)
    assert r.status_code == 400 and "Rafael" in r.json()["detail"]

    # Voltou: fica separado para a próxima reserva.
    client.post(f"/api/v1/emprestimos/{atual['id']}/devolver", json={
        "itens": [{"rotulo": "Liga", "ok": True}]}, headers=auth_headers)
    assert _status(client, auth_headers, a["id"]) == "reservado"


def test_estender_e_remarcar(client, auth_headers, checklist):
    a = _ativo(client, auth_headers, "RES-20")
    emp = _reservar(client, auth_headers, a["id"], "Mateus", devolucao_prevista=_dia(-1)).json()
    _retirar(client, auth_headers, emp["id"])

    url = f"/api/v1/emprestimos/{emp['id']}/datas"
    assert client.post(url, json={"retirada_prevista": _dia(1)}, headers=auth_headers).status_code == 400
    assert client.post(url, json={"devolucao_prevista": _dia(-2)}, headers=auth_headers).status_code == 400
    r = client.post(url, json={"devolucao_prevista": _dia(3)}, headers=auth_headers)
    assert r.status_code == 200, r.text
    ativo = client.get(f"/api/v1/ativos/{a['id']}", headers=auth_headers).json()
    assert ativo["devolucao_prevista"] == (date.today() + timedelta(days=3)).isoformat()

    # Reserva futura: arrastar na agenda muda as duas datas, sem cruzar.
    r = _reservar(client, auth_headers, a["id"], "Juliana",
                  retirada_prevista=_dia(5), devolucao_prevista=_dia(6))
    reserva = r.json()
    url = f"/api/v1/emprestimos/{reserva['id']}/datas"
    r = client.post(url, json={"retirada_prevista": _dia(2), "devolucao_prevista": _dia(3)}, headers=auth_headers)
    assert r.status_code == 400
    r = client.post(url, json={"retirada_prevista": _dia(7), "devolucao_prevista": _dia(8)}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["retirada_prevista"].startswith((date.today() + timedelta(days=7)).isoformat())


def test_cobrar_exige_email_e_smtp(client, auth_headers, checklist, monkeypatch):
    a = _ativo(client, auth_headers, "RES-30")
    sem_conta = _reservar(client, auth_headers, a["id"], "Visitante", devolucao_prevista=_dia(-2)).json()
    _retirar(client, auth_headers, sem_conta["id"])
    r = client.post(f"/api/v1/emprestimos/{sem_conta['id']}/cobrar", headers=auth_headers)
    assert r.status_code == 400 and "e-mail" in r.json()["detail"]

    # Com conta: o e-mail sai e a cobrança fica registrada.
    from app.routers import emprestimos as rota
    enviados = []
    monkeypatch.setattr(rota.email_service, "enviar",
                        lambda db, para, assunto, corpo, html=None: enviados.append((para, assunto, corpo)))
    with TestingSession() as db:
        e = db.get(Emprestimo, sem_conta["id"])
        from app.models.core import Usuario
        e.usuario_id = db.query(Usuario).first().id
        db.commit()
    r = client.post(f"/api/v1/emprestimos/{sem_conta['id']}/cobrar", headers=auth_headers)
    assert r.status_code == 200, r.text
    assert enviados and "RES-30" in enviados[0][1] and "2 dia(s) de atraso" in enviados[0][2]
    painel = client.get("/api/v1/emprestimos/painel", headers=auth_headers).json()
    assert painel["atrasados"][0]["ultima_cobranca_em"]


def test_historico_lista_so_encerrados(client, auth_headers, checklist):
    a = _ativo(client, auth_headers, "RES-40")
    b = _ativo(client, auth_headers, "RES-41")
    e1 = _reservar(client, auth_headers, a["id"]).json()
    client.post(f"/api/v1/emprestimos/{e1['id']}/cancelar", headers=auth_headers)
    _reservar(client, auth_headers, b["id"])
    r = client.get("/api/v1/emprestimos", params={"encerrados": "true"}, headers=auth_headers).json()
    assert [i["id"] for i in r["items"]] == [e1["id"]]
