"""Tela de Leitura: o resumo do equipamento lido e a conferência de sala."""
from __future__ import annotations

from tests.conftest import TestingSession


def _local(client, h, nome):
    r = client.post("/api/v1/localizacoes", json={"nome": nome}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _ativo(client, h, patrimonio, **extra):
    corpo = {"dominio": "ti", "patrimonio": patrimonio, "numero_serie": f"NS-{patrimonio}",
             "tipo_item": "ativo", "modelo": "ThinkPad", **extra}
    r = client.post("/api/v1/ativos", json=corpo, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def test_leitura_traz_local_garantia_e_leitura_anterior(client, auth_headers):
    sala = _local(client, auth_headers, "Comercial")
    a = _ativo(client, auth_headers, "LT-01", localizacao_id=sala, data_garantia="2027-09-03")
    with TestingSession() as db:
        from app.models.core import Ativo
        db.get(Ativo, a["id"]).ultimo_usuario = "Juliana Reis"
        db.commit()

    primeira = client.post("/api/v1/scanner/buscar", json={"codigo": "LT-01"}, headers=auth_headers).json()["ativo"]
    assert primeira["localizacao"] == "Comercial"
    assert primeira["com_quem"] == "Juliana Reis"
    assert primeira["data_garantia"] == "2027-09-03"
    assert primeira["ultima_leitura_em"] is None, "nunca tinha sido lido"

    segunda = client.post("/api/v1/scanner/buscar", json={"codigo": "LT-01"}, headers=auth_headers).json()["ativo"]
    assert segunda["ultima_leitura_em"] is not None


def test_conferencia_de_sala_classifica_e_corrige_local(client, auth_headers):
    comercial = _local(client, auth_headers, "Comercial")
    almox = _local(client, auth_headers, "Almoxarifado")
    _ativo(client, auth_headers, "LT-10", localizacao_id=comercial)
    _ativo(client, auth_headers, "LT-11", localizacao_id=comercial)
    _ativo(client, auth_headers, "LT-12", localizacao_id=comercial)
    fora = _ativo(client, auth_headers, "LT-20", localizacao_id=almox)

    r = client.post("/api/v1/contagens", json={"nome": "Sala Comercial", "localizacao_id": comercial, "dominio": "ti"},
                    headers=auth_headers)
    cid = r.json()["id"]
    for codigo in ("LT-10", "LT-11", "LT-10", "LT-20", "5CG2381KJQ"):
        assert client.post(f"/api/v1/contagens/{cid}/ler", json={"codigo": codigo}, headers=auth_headers).status_code == 201

    p = client.get(f"/api/v1/contagens/{cid}/painel", headers=auth_headers).json()
    assert p["esperados"] == 3
    assert p["encontrados"] == 2
    assert p["outro_local"] == 1
    assert p["nao_cadastrados"] == 1
    assert [f["patrimonio"] for f in p["faltam"]] == ["LT-12"]
    assert len(p["lidos"]) == 4, "a leitura repetida aparece uma vez só"
    outro = next(x for x in p["lidos"] if x["situacao"] == "outro_local")
    assert outro["patrimonio"] == "LT-20" and "Almoxarifado" in outro["cadastrado_em"]
    assert p["lidos"][0]["codigo_lido"] == "5CG2381KJQ", "o mais recente primeiro"

    r = client.post(f"/api/v1/contagens/{cid}/corrigir-local/{fora['id']}", headers=auth_headers)
    assert r.status_code == 200, r.text
    assert client.get(f"/api/v1/ativos/{fora['id']}", headers=auth_headers).json()["localizacao_id"] == comercial
    p = client.get(f"/api/v1/contagens/{cid}/painel", headers=auth_headers).json()
    assert p["encontrados"] == 3 and p["outro_local"] == 0 and p["esperados"] == 4


def test_corrigir_local_exige_que_tenha_sido_lido(client, auth_headers):
    sala = _local(client, auth_headers, "TI")
    a = _ativo(client, auth_headers, "LT-30")
    cid = client.post("/api/v1/contagens", json={"nome": "Sala TI", "localizacao_id": sala}, headers=auth_headers).json()["id"]
    r = client.post(f"/api/v1/contagens/{cid}/corrigir-local/{a['id']}", headers=auth_headers)
    assert r.status_code == 404


def test_conferencia_aceita_o_qr_da_etiqueta(client, auth_headers):
    sala = _local(client, auth_headers, "Diretoria")
    a = _ativo(client, auth_headers, "LT-40", localizacao_id=sala)
    qr = client.post(f"/api/v1/qrcode/generate/{a['id']}", headers=auth_headers).json()
    payload = qr.get("payload") or qr.get("qr_payload")
    assert payload, qr.keys()
    cid = client.post("/api/v1/contagens", json={"nome": "Diretoria", "localizacao_id": sala}, headers=auth_headers).json()["id"]
    client.post(f"/api/v1/contagens/{cid}/ler", json={"codigo": payload}, headers=auth_headers)
    p = client.get(f"/api/v1/contagens/{cid}/painel", headers=auth_headers).json()
    assert p["encontrados"] == 1
