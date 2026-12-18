"""Tela de login: dados públicos e "manter conectado"."""
from datetime import datetime, timedelta, timezone

from app.core.security import decode_token

LOGIN = "/api/v1/auth/login"


def test_tela_login_publica_sem_dado_de_usuario(client):
    d = client.get("/api/v1/auth/tela-login").json()
    assert d["versao"] and d["ambiente"]
    assert "recuperar_por_email" not in d
    assert {"ad_ativo", "mfa_administrador", "empresa", "frase"} <= d.keys()


def test_sem_manter_conectado_a_sessao_tem_prazo_de_12_horas(client):
    r = client.post(LOGIN, data={"username": "admin@teste.com", "password": "admin123", "manter_conectado": "false"})
    assert r.status_code == 200, r.text
    refresh = decode_token(r.json()["refresh_token"])
    fim = datetime.fromtimestamp(refresh["ate"], timezone.utc)
    assert timedelta(hours=11) < fim - datetime.now(timezone.utc) <= timedelta(hours=12)
    assert refresh["exp"] <= refresh["ate"] + 1

    # Renovar não estende o prazo.
    novo = client.post("/api/v1/auth/refresh", json={"refresh_token": r.json()["refresh_token"]}).json()
    assert decode_token(novo["refresh_token"])["ate"] == refresh["ate"]

    # Padrão (e clientes antigos): sessão normal, sem prazo extra.
    r = client.post(LOGIN, data={"username": "admin@teste.com", "password": "admin123"})
    assert "ate" not in decode_token(r.json()["refresh_token"])


def test_refresh_depois_do_prazo_e_recusado(client, monkeypatch):
    from app.routers import auth

    r = client.post(LOGIN, data={"username": "admin@teste.com", "password": "admin123", "manter_conectado": "false"})
    ate = decode_token(r.json()["refresh_token"])["ate"]

    class Depois(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromtimestamp(ate + 5, tz)

    monkeypatch.setattr(auth, "datetime", Depois)
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": r.json()["refresh_token"]}).status_code == 401


def test_nao_ha_esqueci_a_senha(client):
    """A senha é a da rede: troca-se no AD, não pelo Nexus."""
    assert client.post("/api/v1/auth/esqueci-senha", json={"identificador": "admin@teste.com"}).status_code in (404, 405)
    assert client.post("/api/v1/auth/redefinir-senha",
                       json={"token": "x" * 30, "senha_nova": "NovaSenha2026", "confirmacao": "NovaSenha2026"}).status_code in (404, 405)
