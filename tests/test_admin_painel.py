"""Administração: painel de saúde, dados de acesso por conta e sincronização com o AD."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.core.security import create_access_token, hash_password
from app.models.core import Usuario
from app.services import ldap_service
from app.services.config_service import obter_config
from tests.conftest import TestingSession


def _conta(nome, email, papel="ti", **extra):
    with TestingSession() as db:
        u = Usuario(nome=nome, email=email, senha_hash=hash_password("x12345"), papel=papel, ativo=True, **extra)
        db.add(u)
        db.commit()
        return u.id


def test_painel_mostra_mfa_e_contas_paradas(client, auth_headers):
    antigo = datetime.now(timezone.utc) - timedelta(days=45)
    parado = _conta("Parado", "parado@teste.com", ultimo_acesso_em=antigo)
    recente = _conta("Recente", "recente@teste.com", mfa_ativo=True, ultimo_acesso_em=datetime.now(timezone.utc))
    r = client.get("/api/v1/admin/painel", headers=auth_headers)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["contas"][str(recente)]["mfa_ativo"] is True
    assert corpo["contas"][str(parado)]["mfa_ativo"] is False
    assert parado in corpo["parados"] and recente not in corpo["parados"]
    assert 1 not in corpo["parados"], "quem está usando a tela não entra na lista"
    assert corpo["saude"]["mfa"]["sem_mfa"] >= 2
    assert {"backup", "ad", "agente"} <= set(corpo["saude"])


def test_painel_e_sincronizacao_so_para_admin(client):
    ti = _conta("Técnico", "tec@teste.com")
    h = {"Authorization": f"Bearer {create_access_token(ti, 'ti')}"}
    assert client.get("/api/v1/admin/painel", headers=h).status_code == 403
    assert client.post("/api/v1/admin/ad/sincronizar", headers=h).status_code == 403


def test_sincronizar_sem_ad_configurado(client, auth_headers):
    assert client.post("/api/v1/admin/ad/sincronizar", headers=auth_headers).status_code == 400


def test_sincronizar_atualiza_nome_e_lista_quem_saiu_sem_desativar(client, auth_headers, monkeypatch):
    with TestingSession() as db:
        cfg = obter_config(db)
        cfg.ldap_ativo, cfg.ldap_servidor, cfg.ldap_base_dn = True, "ldap.teste", "dc=teste"
        db.commit()
    renomear = _conta("João", "joao@teste.com", origem="ad", login_ad="joao")
    saiu = _conta("Maria", "maria@teste.com", origem="ad", login_ad="maria")
    bloqueada = _conta("Pedro", "pedro@teste.com", origem="ad", login_ad="pedro")
    monkeypatch.setattr(ldap_service, "buscar_varios", lambda cfg, logins: (True, "ok", {
        "joao": {"nome": "João da Silva", "email": None, "desativada": False},
        "maria": None,
        "pedro": {"nome": "Pedro", "email": None, "desativada": True},
    }))
    r = client.post("/api/v1/admin/ad/sincronizar", headers=auth_headers)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["conferidas"] == 3
    assert corpo["renomeados"] == [{"id": renomear, "de": "João", "para": "João da Silva"}]
    assert {f["id"] for f in corpo["fora_do_ad"]} == {saiu, bloqueada}
    with TestingSession() as db:
        assert db.get(Usuario, renomear).nome == "João da Silva"
        assert db.get(Usuario, saiu).ativo is True, "o Nexus não desativa sozinho"
    ad = client.get("/api/v1/admin/painel", headers=auth_headers).json()["saude"]["ad"]
    assert ad["ativo"] and ad["contas"] == 3 and ad["sincronizado_em"]


def test_falha_no_ad_nao_altera_nada(client, auth_headers, monkeypatch):
    with TestingSession() as db:
        cfg = obter_config(db)
        cfg.ldap_ativo, cfg.ldap_servidor, cfg.ldap_base_dn = True, "ldap.teste", "dc=teste"
        db.commit()
    _conta("Ana", "ana@teste.com", origem="ad", login_ad="ana")
    monkeypatch.setattr(ldap_service, "buscar_varios", lambda cfg, logins: (False, "Falha na conta de serviço", {}))
    r = client.post("/api/v1/admin/ad/sincronizar", headers=auth_headers)
    assert r.status_code == 502
    with TestingSession() as db:
        assert db.query(Usuario).filter_by(login_ad="ana").one().nome == "Ana"
