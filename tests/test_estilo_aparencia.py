"""Estilo da aparência (padrão ou vidro), salvo na conta de cada pessoa."""
from __future__ import annotations

URL = "/api/v1/auth/preferencias"


def test_estilo_fica_salvo_na_conta(client, auth_headers):
    salvo = client.put(URL, json={"estilo": "vidro"}, headers=auth_headers)
    assert salvo.status_code == 200, salvo.text
    assert salvo.json()["estilo"] == "vidro"

    novo_login = client.post("/api/v1/auth/login", data={"username": "admin@teste.com", "password": "admin123"})
    assert novo_login.json()["user"]["estilo"] == "vidro"


def test_salvar_outra_preferencia_nao_muda_o_estilo(client, auth_headers):
    client.put(URL, json={"estilo": "vidro"}, headers=auth_headers)
    assert client.put(URL, json={"tema": "dark"}, headers=auth_headers).json()["estilo"] == "vidro"


def test_estilo_desconhecido_e_recusado(client, auth_headers):
    assert client.put(URL, json={"estilo": "neon"}, headers=auth_headers).status_code == 400
