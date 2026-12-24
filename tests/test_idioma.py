"""Idioma da interface, salvo na conta de cada pessoa."""
from __future__ import annotations

import pytest

from app.models.core import Usuario
from tests.conftest import TestingSession

URL = "/api/v1/auth/preferencias"
LOGIN = {"username": "admin@teste.com", "password": "admin123"}


def test_conta_nova_nao_tem_idioma_e_fica_em_portugues(client, auth_headers):
    assert client.get("/api/v1/auth/me", headers=auth_headers).json()["idioma"] is None


@pytest.mark.parametrize("idioma", ["en", "es", "pt"])
def test_idioma_fica_salvo_e_volta_no_login(client, auth_headers, idioma):
    salvo = client.put(URL, json={"idioma": idioma}, headers=auth_headers)
    assert salvo.status_code == 200, salvo.text
    assert salvo.json()["idioma"] == idioma
    assert client.post("/api/v1/auth/login", data=LOGIN).json()["user"]["idioma"] == idioma


def test_trocar_o_idioma_so_muda_a_propria_conta(client, auth_headers):
    client.put(URL, json={"idioma": "en"}, headers=auth_headers)
    client.put(URL, json={"tema": "dark"}, headers=auth_headers)
    with TestingSession() as db:
        idiomas = {u.email: u.idioma for u in db.query(Usuario)}
    assert idiomas.pop("admin@teste.com") == "en"
    assert set(idiomas.values()) <= {None}


def test_idioma_desconhecido_e_recusado(client, auth_headers):
    assert client.put(URL, json={"idioma": "../segredo"}, headers=auth_headers).status_code == 400
