"""Mapa 3D por salas: andares, ocupação, impressoras e divergências da conferência."""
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


def _sala(resposta, sala_id):
    return next(s for s in resposta["salas"] if s["id"] == sala_id)


def test_salas_trazem_ocupacao_e_impressora_sem_resposta(client, auth_headers):
    comercial = _local(client, auth_headers, "Comercial")
    a = _ativo(client, auth_headers, "MS-01", localizacao_id=comercial)
    _ativo(client, auth_headers, "MS-02", localizacao_id=comercial)
    imp = _ativo(client, auth_headers, "MS-IMP", dominio="impressora", localizacao_id=comercial, modelo="M432")
    with TestingSession() as db:
        from app.models.core import Ativo
        from app.models.impressora import EstadoMonitorImpressora
        db.get(Ativo, a["id"]).ultimo_usuario = "Juliana Reis"
        db.add(EstadoMonitorImpressora(ativo_id=imp["id"], endereco=None, comunicacao="sem_resposta",
                                       suprimentos=[], alertas_abertos={}))
        db.commit()

    r = client.get("/api/v1/mapas/1/salas", headers=auth_headers)
    assert r.status_code == 200, r.text
    corpo = r.json()
    sala = _sala(corpo, comercial)
    assert sala["ativos"] == 3
    assert sala["impressoras"] == 1
    assert sala["pessoas"] == 1
    assert sala["grupos"][0]["quantidade"] == 2
    assert corpo["editar"] is True


def test_layout_grava_andar_e_posicao(client, auth_headers):
    sala = _local(client, auth_headers, "Diretoria")
    _ativo(client, auth_headers, "MS-05", localizacao_id=sala)
    r = client.put("/api/v1/mapas/1/salas", headers=auth_headers, json={"salas": [
        {"id": sala, "andar": "2º andar", "x": 4, "y": 6, "largura": 10, "altura": 8}]})
    assert r.status_code == 200, r.text
    corpo = client.get("/api/v1/mapas/1/salas", headers=auth_headers).json()
    assert corpo["andares"] == ["2º andar"]
    s = _sala(corpo, sala)
    assert (s["andar"], s["x"], s["y"], s["largura"], s["altura"]) == ("2º andar", 4, 6, 10, 8)

    # Retângulo incompleto volta ao encaixe automático.
    client.put("/api/v1/mapas/1/salas", headers=auth_headers, json={"salas": [{"id": sala, "andar": "2º andar", "x": 1}]})
    s = _sala(client.get("/api/v1/mapas/1/salas", headers=auth_headers).json(), sala)
    assert s["x"] is None and s["largura"] is None


def test_layout_recusa_sala_inexistente(client, auth_headers):
    r = client.put("/api/v1/mapas/1/salas", headers=auth_headers, json={"salas": [{"id": 99999, "andar": "1º"}]})
    assert r.status_code == 404


def test_corrigir_aplica_o_que_a_conferencia_achou_fora_do_lugar(client, auth_headers):
    comercial = _local(client, auth_headers, "Comercial")
    almox = _local(client, auth_headers, "Almoxarifado")
    _ativo(client, auth_headers, "MS-10", localizacao_id=comercial)
    fora = _ativo(client, auth_headers, "MS-20", localizacao_id=almox)

    assert client.post(f"/api/v1/mapas/1/salas/{comercial}/corrigir", headers=auth_headers).status_code == 400

    cid = client.post("/api/v1/contagens", json={"nome": "Comercial", "localizacao_id": comercial, "dominio": "ti"},
                      headers=auth_headers).json()["id"]
    for codigo in ("MS-10", "MS-20"):
        client.post(f"/api/v1/contagens/{cid}/ler", json={"codigo": codigo}, headers=auth_headers)
    client.post(f"/api/v1/contagens/{cid}/finalizar", headers=auth_headers)

    sala = _sala(client.get("/api/v1/mapas/1/salas", headers=auth_headers).json(), comercial)
    assert [f["patrimonio"] for f in sala["conferencia"]["fora_do_lugar"]] == ["MS-20"]

    r = client.post(f"/api/v1/mapas/1/salas/{comercial}/corrigir", headers=auth_headers)
    assert r.status_code == 200 and r.json()["corrigidos"] == 1
    assert client.get(f"/api/v1/ativos/{fora['id']}", headers=auth_headers).json()["localizacao_id"] == comercial
    sala = _sala(client.get("/api/v1/mapas/1/salas", headers=auth_headers).json(), comercial)
    assert sala["conferencia"]["fora_do_lugar"] == []
