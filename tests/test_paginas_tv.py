"""Páginas de outros sistemas no modo TV: só abre o que um administrador liberou."""
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app.core.security import create_access_token
from app.models.core import LogAuditoria
from app.services import paginas_tv
from tests.conftest import TestingSession
from tests.test_painel_gestor import token_usuario

ROTA = "/api/v1/tv/paginas"
ZABBIX = "https://zabbix.exemplo.com"
PAINEL = f"{ZABBIX}/zabbix.php?action=dashboard.view&kiosk=1"
NEXUS = "https://nexus.exemplo.com"


@pytest.fixture
def comum(client):
    with TestingSession.begin() as db:
        return token_usuario(db, 1, "comum", ["ativos"])[0]


def liberar(client, headers, url=PAINEL):
    return client.post(f"{ROTA}/liberados", json={"url": url}, headers=headers)


@pytest.mark.parametrize(("url", "esperado"), [
    ("https://Zabbix.Exemplo.com:443/a?b=1", "https://zabbix.exemplo.com"), ("http://192.0.2.7:8080/x", "http://192.0.2.7:8080"),
    ("http://zabbix/", "http://zabbix"), ("http://[2001:db8::1]:80/", "http://[2001:db8::1]")])
def test_origem(url, esperado):
    assert paginas_tv.origem(url) == esperado


@pytest.mark.parametrize("url", ["javascript:alert(1)", "ftp://x.com", "https://ana:segredo@x.com/", "https://", "https://x.com;script-src *", "https://a b.com", "https://x.com:99999/"])
def test_origem_recusa(url):
    with pytest.raises(ValueError):
        paginas_tv.origem(url)


def test_so_administrador_libera(client, auth_headers, comum):
    assert liberar(client, comum).status_code == 403
    assert client.get(f"{ROTA}/liberados", headers=comum).status_code == 403
    assert client.post(f"{ROTA}/abrir", json={"url": PAINEL}, headers=comum).status_code == 403
    assert liberar(client, auth_headers).json() == [ZABBIX]
    assert liberar(client, auth_headers).json() == [ZABBIX]
    assert client.post(f"{ROTA}/abrir", json={"url": PAINEL}, headers=comum).status_code == 200
    with TestingSession() as db:
        assert db.query(LogAuditoria).filter(LogAuditoria.entidade == "configuracao").count() >= 1
    # Retirou: nem o quadro que já tinha passe abre mais.
    quadro = client.post(f"{ROTA}/abrir", json={"url": PAINEL}, headers=comum).json()["quadro"]
    assert client.delete(f"{ROTA}/liberados", params={"endereco": ZABBIX}, headers=auth_headers).json() == []
    assert client.get(quadro).status_code == 403


def test_quadro_so_mostra_o_endereco_liberado(client, auth_headers):
    liberar(client, auth_headers)
    quadro = client.post(f"{ROTA}/abrir", json={"url": PAINEL}, headers=auth_headers).json()["quadro"]
    r = client.get(quadro)
    assert r.status_code == 200 and "kiosk=1" in r.text and "allow-top-navigation" not in r.text
    assert f"frame-src {ZABBIX};" in r.headers["content-security-policy"] and "frame-ancestors 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "SAMEORIGIN"
    # O resto do sistema continua sem poder ser aberto em quadro.
    assert client.get("/health").headers["x-frame-options"] == "DENY"
    assert client.get(f"{ROTA}/quadro?passe=x").headers["x-frame-options"] == "DENY"


def test_passe_nao_serve_de_login_nem_o_contrario(client, auth_headers):
    liberar(client, auth_headers)
    passe = parse_qs(urlsplit(client.post(f"{ROTA}/abrir", json={"url": PAINEL}, headers=auth_headers).json()["quadro"]).query)["passe"][0]
    assert client.get("/api/v1/inicio/tela", headers={"Authorization": f"Bearer {passe}"}).status_code == 401
    assert client.get(f"{ROTA}/quadro", params={"passe": create_access_token(1, "admin")}).status_code == 403


@pytest.mark.parametrize(("cabecalhos", "aceita"), [
    ({}, True), ({"X-Frame-Options": "SAMEORIGIN"}, False), ({"X-Frame-Options": "DENY"}, False),
    ({"Content-Security-Policy": "default-src 'self'"}, True), ({"Content-Security-Policy": "frame-ancestors 'self'"}, False),
    ({"Content-Security-Policy": "frame-ancestors 'self' nexus.exemplo.com", "X-Frame-Options": "SAMEORIGIN"}, True),
    ({"Content-Security-Policy": "frame-ancestors https://*.exemplo.com"}, True), ({"Content-Security-Policy": "frame-ancestors outro.com"}, False),
    ({"Content-Security-Policy": "frame-ancestors https://nexus.exemplo.com:8443"}, False), ({"Content-Security-Policy": "frame-ancestors 'none'"}, False)])
def test_aceita_quadro(cabecalhos, aceita):
    assert paginas_tv.aceita_quadro(httpx.Headers(cabecalhos), NEXUS) is aceita


@pytest.mark.parametrize(("url", "guarda"), [
    ("https://zabbix.exemplo.com/", True), ("http://zabbix.exemplo.com/", False), ("https://192.0.2.7/", False), ("https://outro.com/", False)])
def test_guarda_login(url, guarda):
    assert paginas_tv.guarda_login(url, NEXUS) is guarda


def test_guarda_login_com_br():
    assert paginas_tv.guarda_login("https://zabbix.a.com.br", "https://nexus.a.com.br") is True
    assert paginas_tv.guarda_login("https://zabbix.a.com.br", "https://nexus.b.com.br") is False


@pytest.mark.parametrize(("resposta", "situacao"), [
    (lambda r: httpx.Response(200), "abre"), (lambda r: httpx.Response(200, headers={"X-Frame-Options": "SAMEORIGIN"}), "recusa"),
    (lambda r: httpx.Response(500), "erro"), (lambda r: httpx.Response(302, headers={"Location": "https://login.exemplo.com/"}), "outro_endereco"),
    (lambda r: httpx.Response(302, headers={"Location": "/index.php"}) if "zabbix.php" in str(r.url) else httpx.Response(200), "abre"),
    (lambda r: httpx.Response(302, headers={"Location": "/zabbix.php"}), "sem_resposta")])
def test_conferir(monkeypatch, resposta, situacao):
    original = httpx.Client
    monkeypatch.setattr(paginas_tv.httpx, "Client", lambda **k: original(transport=httpx.MockTransport(resposta), **k))
    assert paginas_tv.conferir(PAINEL, NEXUS, [ZABBIX])["situacao"] == situacao


def test_conferir_nao_consulta_o_que_nao_foi_liberado(monkeypatch, client, auth_headers):
    monkeypatch.setattr(paginas_tv.httpx, "Client", lambda **k: pytest.fail("não podia consultar"))
    assert paginas_tv.conferir(PAINEL, NEXUS, [])["situacao"] == "nao_liberado"
    assert paginas_tv.conferir("http://zabbix.exemplo.com/", NEXUS, ["http://zabbix.exemplo.com"])["situacao"] == "sem_https"
    assert client.post(f"{ROTA}/conferir", json={"url": PAINEL}, headers=auth_headers).json()["situacao"] == "nao_liberado"
    assert client.post(f"{ROTA}/conferir", json={"url": PAINEL}).status_code == 401


def test_tv_guarda_a_pagina(client, auth_headers):
    pagina = {"nome": "Zabbix", "url": PAINEL, "em_volta": "tudo", "zoom": 125}
    tv = client.put("/api/v1/inicio/tela/tv", json={"telas": [{"id": "inicio"}, {"id": "p1", "segundos": 60, "pagina": pagina}]}, headers=auth_headers).json()["tv"]
    assert tv["telas"][1]["pagina"] == {**pagina, "recarregar": 30} and "pagina" not in tv["telas"][0]
    for errado in ({"url": "javascript:x"}, {"url": 'https://x.com/"><script>'}, {"em_volta": "x"}, {"zoom": 10}):
        corpo = {"telas": [{"id": "p1", "pagina": {**pagina, **errado}}]}
        assert client.put("/api/v1/inicio/tela/tv", json=corpo, headers=auth_headers).status_code == 422
