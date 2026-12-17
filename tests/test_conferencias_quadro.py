"""Tela de Conferências: quadro, divergências para aprovar, extraviados e salas atrasadas."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from tests.conftest import TestingSession

API = "/api/v1/contagens"


def _h(auth_headers):
    return {**auth_headers, "X-Planta-Id": "1"}


def _sala(client, h, nome):
    r = client.post("/api/v1/localizacoes", json={"nome": nome}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _ativo(client, h, patrimonio, **extra):
    corpo = {"dominio": "ti", "patrimonio": patrimonio, "numero_serie": f"NS-{patrimonio}", "tipo_item": "ativo", **extra}
    r = client.post("/api/v1/ativos", json=corpo, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def _conferencia(client, h, **extra):
    r = client.post(API, json={"nome": "Conferência", **extra}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def _quadro(client, h, aba="abertas"):
    r = client.get(f"{API}/quadro", params={"aba": aba}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_quadro_mostra_progresso_e_divergencias_da_finalizada(client, auth_headers):
    h = _h(auth_headers)
    almox = _sala(client, h, "Almoxarifado")
    outra = _sala(client, h, "Sala 101")
    _ativo(client, h, "Q-1", localizacao_id=almox)
    falta = _ativo(client, h, "Q-2", localizacao_id=almox)
    fora = _ativo(client, h, "Q-3", localizacao_id=outra)
    c = _conferencia(client, h, localizacao_id=almox, dominio="ti")
    for codigo in ("Q-1", "Q-3", "ETIQUETA-SOLTA"):
        assert client.post(f"{API}/{c['id']}/ler", json={"codigo": codigo}, headers=h).status_code == 201

    linha = next(x for x in _quadro(client, h)["linhas"] if x["id"] == c["id"])
    assert (linha["esperados"], linha["conferidos"], linha["divergencias"]) == (2, 1, 2), "falta ainda não é divergência"
    assert linha["titulo"].startswith("Almoxarifado")

    assert client.post(f"{API}/{c['id']}/finalizar", headers=h).status_code == 200
    q = _quadro(client, h)
    linha = next(x for x in q["linhas"] if x["id"] == c["id"])
    assert linha["status"] == "finalizada" and linha["divergencias"] == 3
    assert q["kpis"]["aprovacao"]["total"] == 1
    tipos = {(d["tipo"], d.get("ativo_id")) for d in q["divergencias"]}
    assert ("fora", fora["id"]) in tipos and ("ausente", falta["id"]) in tipos and ("sem_cadastro", None) in tipos

    # Mover: o equipamento lido aqui passa a constar no Almoxarifado.
    r = client.post(f"{API}/{c['id']}/corrigir-local/{fora['id']}", headers=h)
    assert r.status_code == 200, r.text


def test_extraviado_so_baixa_na_aprovacao(client, auth_headers):
    h = _h(auth_headers)
    sala = _sala(client, h, "Diretoria")
    some = _ativo(client, h, "EX-1", localizacao_id=sala)
    fica = _ativo(client, h, "EX-2", localizacao_id=sala)
    c = _conferencia(client, h, localizacao_id=sala)
    assert client.post(f"{API}/{c['id']}/extraviado/{some['id']}", json={"extraviado": True}, headers=h).status_code == 400
    client.post(f"{API}/{c['id']}/finalizar", headers=h)
    r = client.post(f"{API}/{c['id']}/extraviado/{some['id']}", json={"extraviado": True}, headers=h)
    assert r.status_code == 200 and r.json()["extraviados"] == 1, r.text

    with TestingSession() as db:
        from app.models.core import Ativo
        assert db.get(Ativo, some["id"]).deleted_at is None, "marcar não baixa nada ainda"

    r = client.post(f"{API}/{c['id']}/aprovar", json={"baixar_nao_encontrados": False}, headers=h)
    assert r.status_code == 200 and r.json()["baixados"] == 1, r.text
    with TestingSession() as db:
        from app.models.core import Ativo
        assert db.get(Ativo, some["id"]).deleted_at is not None
        assert db.get(Ativo, fica["id"]).deleted_at is None

    q = _quadro(client, h, "aprovadas")
    linha = next(x for x in q["linhas"] if x["id"] == c["id"])
    assert (linha["esperados"], linha["conferidos"]) == (2, 0), "a aprovada mostra a fotografia do fim da leitura"
    assert q["kpis"]["acuracidade"]["pct"] is not None


def test_agendada_e_salas_atrasadas(client, auth_headers):
    h = _h(auth_headers)
    velha = _sala(client, h, "Sala de servidores")
    nunca = _sala(client, h, "Recepção")
    recente = _sala(client, h, "Sala 204")
    _sala(client, h, "Vazia")
    _ativo(client, h, "AT-1", localizacao_id=velha, valor=60000)
    _ativo(client, h, "AT-2", localizacao_id=nunca)
    _ativo(client, h, "AT-3", localizacao_id=recente)
    for sala, dias in ((velha, 120), (recente, 10)):
        c = _conferencia(client, h, localizacao_id=sala)
        client.post(f"{API}/{c['id']}/finalizar", headers=h)
        with TestingSession() as db:
            from app.models.contagem import Contagem
            db.get(Contagem, c["id"]).finalizada_em = datetime.now(timezone.utc) - timedelta(days=dias)
            db.commit()

    q = _quadro(client, h)
    nomes = [s["nome"] for s in q["salas_atrasadas"]]
    assert nomes[:2] == ["Recepção", "Sala de servidores"], "nunca conferida vem antes"
    assert "Sala 204" not in nomes and "Vazia" not in nomes
    assert q["kpis"]["atrasadas"]["alto_valor"] >= 1

    dia = (date.today() + timedelta(days=5)).isoformat()
    ag = _conferencia(client, h, localizacao_id=nunca, agendada_para=dia)
    assert ag["agendada_para"] == dia
    q = _quadro(client, h)
    assert "Recepção" not in [s["nome"] for s in q["salas_atrasadas"]], "agendada não está mais esquecida"
    assert next(x for x in q["linhas"] if x["id"] == ag["id"])["agendada_para"] == dia


def test_sala_de_departamento_espera_os_ativos_do_departamento(client, auth_headers):
    h = _h(auth_headers)
    dep = client.post("/api/v1/departamentos", json={"nome": "Jurídico"}, headers=h).json()["id"]
    a = _ativo(client, h, "DJ-1", departamento_id=dep)
    salas = client.get("/api/v1/mapas/1/salas", headers=h).json()["salas"]
    sala = next(s["id"] for s in salas if s["departamento_id"] == dep)
    c = _conferencia(client, h, localizacao_id=sala)
    assert c["esperados"] == 1
    r = client.post(f"{API}/{c['id']}/ler", json={"codigo": "DJ-1"}, headers=h)
    assert r.status_code == 201
    linha = next(x for x in _quadro(client, h)["linhas"] if x["id"] == c["id"])
    assert linha["conferidos"] == 1 and linha["divergencias"] == 0, a


def test_mover_para_sala_avulsa_resolve_a_divergencia(client, auth_headers):
    """O ativo do departamento guardado no Almoxarifado fica no Almoxarifado."""
    h = _h(auth_headers)
    dep = client.post("/api/v1/departamentos", json={"nome": "Engenharia"}, headers=h).json()["id"]
    client.get("/api/v1/mapas/1/salas", headers=h)  # cria a sala do departamento
    almox = _sala(client, h, "Almoxarifado")
    a = _ativo(client, h, "MV-1", departamento_id=dep)
    c = _conferencia(client, h, localizacao_id=almox)
    client.post(f"{API}/{c['id']}/ler", json={"codigo": "MV-1"}, headers=h)
    client.post(f"{API}/{c['id']}/finalizar", headers=h)
    assert any(d.get("ativo_id") == a["id"] for d in _quadro(client, h)["divergencias"])

    assert client.post(f"{API}/{c['id']}/corrigir-local/{a['id']}", headers=h).status_code == 200
    assert not any(d.get("ativo_id") == a["id"] for d in _quadro(client, h)["divergencias"])
    salas = {s["nome"]: s for s in client.get("/api/v1/mapas/1/salas", headers=h).json()["salas"]}
    assert salas["Almoxarifado"]["ativos"] == 1 and salas["Engenharia"]["ativos"] == 0
