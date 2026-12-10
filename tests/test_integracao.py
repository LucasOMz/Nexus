from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.security import create_access_token
from app.models.core import Ativo, LogAuditoria, Planta, Usuario
from app.models.integracao import ChamadoIntegracao, CredencialIntegracao
from app.models.ti import AtivoTI
from tests.conftest import TestingSession

API = "/api/v1/integracao"
ADMIN = "/api/v1/admin/integracao/credenciais"


def criar_token(client, admin, permissoes):
    resposta = client.post(ADMIN, headers=admin, json={"nome": "Chamados", "permissoes": permissoes})
    assert resposta.status_code == 201, resposta.text
    assert resposta.headers["Cache-Control"] == "no-store"
    dados = resposta.json()
    return dados, {"Authorization": "Bearer " + dados["token"]}


def test_credencial_de_integracao_consulta_todas_as_plantas_e_pode_ser_revogada(client, auth_headers):
    with TestingSession.begin() as db:
        outra = Planta(nome="Bonito", sigla="BON", ativa=True)
        db.add(outra)
        db.flush()
        outra_id = outra.id
        principal = Ativo(planta_id=1, dominio="ti", patrimonio="LOCAL-001", numero_serie="LOCAL-001")
        remoto = Ativo(planta_id=outra_id, dominio="ti", patrimonio="BON-001", numero_serie="BON-001", valor=999)
        removido = Ativo(planta_id=1, dominio="ti", patrimonio="REMOVIDO", numero_serie="REMOVIDO",
                        deleted_at=datetime.now(timezone.utc))
        db.add_all([principal, remoto, removido])
        db.flush()
        ativo_id = remoto.id
        db.add(AtivoTI(ativo_id=ativo_id, hostname="NBON0001"))

    meta, token = criar_token(client, auth_headers, ["consultar_ativos"])
    assert meta["escopo"] == "todas"
    assert client.get(API + "/ativos", headers=auth_headers).status_code == 401
    assert client.get(ADMIN, headers=token).status_code == 401
    assert {p["id"] for p in client.get(API + "/plantas", headers=token).json()} == {1, outra_id}
    pagina = client.get(API + "/ativos", headers=token, params={"limite": 1})
    assert pagina.headers["Cache-Control"] == "no-store"
    assert pagina.json()["proxima_pagina"] == 2
    assert pagina.json()["itens"][0]["planta_id"] == 1
    resposta = client.get(API + "/ativos", headers=token, params={"planta_id": outra_id, "hostname": "nbon0001"})
    encontrado, = resposta.json()["itens"]
    assert encontrado["id"] == ativo_id and encontrado["planta"] == "Bonito" and "valor" not in encontrado
    assert client.get(API + "/ativos", headers=token, params={"patrimonio": "REMOVIDO"}).json()["itens"] == []
    assert client.put(f"{API}/ativos/{ativo_id}/chamados", headers=token, json={"referencia": "CH-01"}).status_code == 403
    assert "token" not in client.get(ADMIN, headers=auth_headers).json()[0]
    with TestingSession() as db:
        assert db.get(CredencialIntegracao, meta["id"]).segredo_hash != meta["token"]
        assert meta["token"] not in str(db.scalar(select(LogAuditoria)).diff)
    assert client.delete(f"{ADMIN}/{meta['id']}", headers=auth_headers).status_code == 204
    assert client.get(API + "/ativos", headers=token).status_code == 401


def test_vinculo_idempotente_atualiza_chamado_e_respeita_escopo_da_ficha(client, auth_headers):
    with TestingSession.begin() as db:
        outra = Planta(nome="Bonito", sigla="BON", ativa=True)
        db.add(outra)
        db.flush()
        ativo = Ativo(planta_id=outra.id, dominio="impressora", patrimonio="IMP-BON", numero_serie="IMP-BON")
        usuario = Usuario(nome="Técnico local", email="tecnico@example.test", senha_hash="x", papel="ti", planta_id=1)
        db.add_all([ativo, usuario])
        db.flush()
        ativo_id = ativo.id
        local = {"Authorization": "Bearer " + create_access_token(usuario.id, "ti")}

    assert client.post(ADMIN, headers=local, json={"nome": "Negado", "permissoes": ["consultar_ativos"]}).status_code == 403
    meta, token = criar_token(client, auth_headers, ["vincular_chamados"])
    assert client.get(API + "/ativos", headers=token).status_code == 403
    rota = f"{API}/ativos/{ativo_id}/chamados"
    corpo = {"referencia": "CH-10", "titulo": "Impressora sem comunicação", "url": "https://chamados.example.test/CH-10"}
    assert client.put(rota, headers=token, json={**corpo, "url": "javascript:alert(1)"}).status_code == 422
    primeira = client.put(rota, headers=token, json=corpo)
    assert primeira.status_code == 200, primeira.text
    assert client.put(rota, headers=token, json=corpo).json()["id"] == primeira.json()["id"]
    assert client.put(rota, headers=token, json={**corpo, "situacao": "Fechado"}).json()["situacao"] == "Fechado"
    ficha = f"/api/v1/ativos/{ativo_id}/chamados-integracao"
    assert client.get(ficha, headers=local).status_code == 404
    assert client.get(ficha, headers=auth_headers).json()[0]["referencia"] == "CH-10"
    with TestingSession.begin() as db:
        assert db.query(ChamadoIntegracao).count() == 1
        log = db.scalars(select(LogAuditoria).where(LogAuditoria.acao == "vincular_chamado_integracao")).all()
        assert len(log) == 2 and all(evento.diff["credencial_id"] == meta["id"] for evento in log)
        db.get(CredencialIntegracao, meta["id"]).expira_em = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert client.put(rota, headers=token, json=corpo).status_code == 401
