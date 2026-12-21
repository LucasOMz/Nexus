"""Comandos de emergência: destravar o único administrador pelo servidor."""
from __future__ import annotations

import pytest

from app import cli
from app.core.security import verify_password
from app.models.core import LogAuditoria, Usuario
from tests.conftest import TestingSession


@pytest.fixture()
def banco(client, monkeypatch):
    monkeypatch.setattr(cli, "SessionLocal", TestingSession)
    with TestingSession() as db:
        admin = db.query(Usuario).filter_by(email="admin@teste.com").one()
        admin.mfa_segredo, admin.mfa_ativo, admin.mfa_recuperacao = "enc:v1:x", True, ["h1", "h2"]
        db.add(Usuario(nome="Rede", email="rede@teste.com", senha_hash="x", papel="admin", ativo=True, origem="ad"))
        db.commit()
    return client


def _admin() -> Usuario:
    with TestingSession() as db:
        return db.query(Usuario).filter_by(email="admin@teste.com").one()


def test_redefinir_acesso_devolve_senha_que_entra_e_pede_troca_e_mfa(banco):
    nova = cli.redefinir("ADMIN@teste.com", mfa=True, senha=True, entrada=lambda _: "admin@teste.com")
    u = _admin()
    assert verify_password(nova, u.senha_hash) and u.senha_temporaria
    assert not u.mfa_ativo and u.mfa_segredo is None and u.mfa_recuperacao is None and u.mfa_recadastro_pendente
    assert u.forcar_logout_em is not None

    r = banco.post("/api/v1/auth/login", data={"username": "admin@teste.com", "password": nova})
    assert r.status_code == 200, r.text
    assert r.json()["acao_requerida"] == "trocar_senha"

    with TestingSession() as db:
        log = db.query(LogAuditoria).filter_by(acao="redefinir_acesso_servidor").one()
        assert log.usuario_id is None and nova not in str(log.diff)


def test_so_mfa_mantem_a_senha(banco):
    antes = _admin().senha_hash
    assert cli.redefinir("admin@teste.com", mfa=True, senha=False, sim=True) is None
    u = _admin()
    assert u.senha_hash == antes and not u.mfa_ativo and u.mfa_recadastro_pendente


def test_confirmacao_errada_nao_muda_nada(banco):
    with pytest.raises(cli.ErroComando, match="Nada foi alterado"):
        cli.redefinir("admin@teste.com", mfa=True, senha=True, entrada=lambda _: "outro@teste.com")
    assert _admin().mfa_ativo


def test_conta_do_ad_nao_ganha_senha_local(banco):
    with pytest.raises(cli.ErroComando, match="AD"):
        cli.redefinir("rede@teste.com", mfa=False, senha=True, sim=True)
    assert cli.redefinir("rede@teste.com", mfa=True, senha=False, sim=True) is None


def test_reativar_e_email_inexistente(banco):
    with TestingSession() as db:
        db.query(Usuario).filter_by(email="admin@teste.com").update({"ativo": False})
        db.commit()
    cli.redefinir("admin@teste.com", mfa=False, senha=True, reativar=True, sim=True)
    assert _admin().ativo
    with pytest.raises(cli.ErroComando, match="Nenhum usuário"):
        cli.redefinir("ninguem@teste.com", mfa=True, senha=False, sim=True)


def test_saida_do_comando_traz_a_senha(banco, capsys):
    assert cli.main(["redefinir-senha", "admin@teste.com", "--sim"]) == 0
    saida = capsys.readouterr().out
    senha = saida.split("Senha temporária:")[1].split()[0]
    assert verify_password(senha, _admin().senha_hash)
    assert cli.main(["redefinir-senha", "rede@teste.com", "--sim"]) == 1


def test_senha_temporaria_legivel():
    for _ in range(200):
        s = cli.gerar_senha_temporaria()
        assert len(s) == 14 and s.count("-") == 2
        assert not set(s) & set("0O1lI")
