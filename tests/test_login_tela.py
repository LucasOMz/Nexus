"""Tela de login: dados públicos, "manter conectado" e "Esqueci a senha"."""
from datetime import datetime, timedelta, timezone

from app.core.security import decode_token
from app.models.core import Usuario
from app.models.notificacao import ConfiguracaoSMTP
from app.models.senha import RedefinicaoSenha
from app.services import email_service
from tests.conftest import TestingSession

LOGIN = "/api/v1/auth/login"


def _ligar_smtp():
    with TestingSession.begin() as db:
        db.merge(ConfiguracaoSMTP(id=1, ativo=True, host="smtp.teste", remetente_email="nexus@teste.com"))


def _capturar(monkeypatch):
    enviados = []
    monkeypatch.setattr(email_service, "enviar", lambda db, para, assunto, corpo, html=None: enviados.append((para, corpo)))
    return enviados


def test_tela_login_publica_sem_dado_de_usuario(client):
    d = client.get("/api/v1/auth/tela-login").json()
    assert d["versao"] and d["ambiente"]
    assert d["recuperar_por_email"] is False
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


def test_esqueci_a_senha_sem_email_configurado(client):
    r = client.post("/api/v1/auth/esqueci-senha", json={"identificador": "admin@teste.com"})
    assert r.status_code == 409


def test_esqueci_e_redefini_a_senha(client, monkeypatch):
    _ligar_smtp()
    enviados = _capturar(monkeypatch)

    # Conta inexistente: mesma resposta, nenhum e-mail.
    r = client.post("/api/v1/auth/esqueci-senha", json={"identificador": "ninguem@teste.com"})
    assert r.status_code == 202 and not enviados
    mensagem = r.json()["mensagem"]

    r = client.post("/api/v1/auth/esqueci-senha", json={"identificador": "ADMIN@teste.com"})
    assert r.status_code == 202 and r.json()["mensagem"] == mensagem
    assert len(enviados) == 1 and enviados[0][0] == "admin@teste.com"
    token = enviados[0][1].split("token=")[1].split()[0]

    # O banco guarda só o hash.
    with TestingSession() as db:
        assert db.query(RedefinicaoSenha).filter_by(token_hash=token).first() is None

    # Um pedido novo invalida o anterior.
    client.post("/api/v1/auth/esqueci-senha", json={"identificador": "admin@teste.com"})
    antigo = token
    token = enviados[1][1].split("token=")[1].split()[0]
    assert client.post("/api/v1/auth/redefinir-senha",
                       json={"token": antigo, "senha_nova": "NovaSenha2026", "confirmacao": "NovaSenha2026"}).status_code == 400

    sessao = client.post(LOGIN, data={"username": "admin@teste.com", "password": "admin123"}).json()
    r = client.post("/api/v1/auth/redefinir-senha", json={"token": token, "senha_nova": "curta", "confirmacao": "curta"})
    assert r.status_code == 400
    r = client.post("/api/v1/auth/redefinir-senha",
                    json={"token": token, "senha_nova": "NovaSenha2026", "confirmacao": "NovaSenha2026"})
    assert r.status_code == 200, r.text

    # Sessões abertas com a senha antiga caem; o link não serve duas vezes.
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {sessao['access_token']}"}).status_code == 401
    assert client.post("/api/v1/auth/redefinir-senha",
                       json={"token": token, "senha_nova": "OutraSenha2026", "confirmacao": "OutraSenha2026"}).status_code == 400
    assert client.post(LOGIN, data={"username": "admin@teste.com", "password": "admin123"}).status_code == 401
    assert client.post(LOGIN, data={"username": "admin@teste.com", "password": "NovaSenha2026"}).status_code == 200


def test_link_vencido_e_conta_de_rede_nao_redefinem(client, monkeypatch):
    _ligar_smtp()
    enviados = _capturar(monkeypatch)
    client.post("/api/v1/auth/esqueci-senha", json={"identificador": "admin@teste.com"})
    token = enviados[0][1].split("token=")[1].split()[0]
    with TestingSession.begin() as db:
        for pedido in db.query(RedefinicaoSenha):
            pedido.expira_em = datetime.now(timezone.utc) - timedelta(minutes=1)
    r = client.post("/api/v1/auth/redefinir-senha",
                    json={"token": token, "senha_nova": "NovaSenha2026", "confirmacao": "NovaSenha2026"})
    assert r.status_code == 400

    with TestingSession.begin() as db:
        db.query(Usuario).filter_by(email="admin@teste.com").one().origem = "ad"
    assert client.post("/api/v1/auth/esqueci-senha", json={"identificador": "admin@teste.com"}).status_code == 202
    assert len(enviados) == 1
