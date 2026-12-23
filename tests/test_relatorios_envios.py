"""Relatórios por e-mail: endereços de cada pessoa, envio na hora, fila e agenda."""
from __future__ import annotations

from datetime import datetime

import pytest

from app.models.core import FiltroSalvo, Usuario
from app.services import email_service, relatorios_agendados
from tests.conftest import TestingSession
from tests.test_relatorios_montador import BASE, _conta, _def, parque  # noqa: F401 — o parque de exemplo é o mesmo

ENVIOS = "/api/v1/relatorios/envios"


@pytest.fixture()
def correio(monkeypatch):
    """SMTP de mentira: ``recusa`` guarda os endereços que falham."""
    class Correio:
        enviados: list = []
        recusa: set = set()
        pronto = True

    c = Correio()
    c.enviados, c.recusa = [], set()

    def enviar(db, para, assunto, texto, html=None, anexo=None):
        if para in c.recusa:
            raise email_service.FalhaEnvio("Endereço recusado.")
        c.enviados.append((para, assunto, anexo and anexo.nome.rsplit(".", 1)[1]))

    monkeypatch.setattr("app.services.email_service.pronto", lambda db: (c.pronto, "" if c.pronto else "SMTP ainda não configurado."))
    monkeypatch.setattr("app.services.email_service.enviar", enviar)
    return c


def _enviar(client, h, *emails, status=200, **k):
    corpo = {"nome": "Garantias", "definicao": _def(), "emails": list(emails), **k}
    r = client.post(ENVIOS, headers=h, json=corpo)
    assert r.status_code == status, r.text
    return r.json()


def test_cada_pessoa_guarda_os_proprios_emails(client, auth_headers, parque):  # noqa: F811
    meu = client.get("/api/v1/auth/me", headers=auth_headers).json()["email"]
    assert client.get(ENVIOS, headers=auth_headers).json()["emails"] == [meu]
    lista = ["ana@empresa.example", " chefe@interno.local ", "ANA@empresa.example"]
    r = client.put("/api/v1/avisos-email/emails", headers=auth_headers, json={"emails": lista})
    assert r.json()["emails"] == ["ana@empresa.example", "chefe@interno.local"]
    assert client.get("/api/v1/relatorios/catalogo", headers=auth_headers).json()["emails"] == r.json()["emails"]
    assert "ana@empresa.example" not in client.get(ENVIOS, headers=_conta(21)).json()["emails"]
    # Esvaziar a lista não traz o endereço da conta de volta.
    client.put("/api/v1/avisos-email/emails", headers=auth_headers, json={"emails": []})
    assert client.get(ENVIOS, headers=auth_headers).json()["emails"] == []
    # A lista não aparece nem se cria pela rota genérica de filtros.
    assert client.get("/api/v1/relatorios/filtros", headers=auth_headers).json() == []
    assert client.post("/api/v1/relatorios/filtros", headers=auth_headers, json={"nome": "x", "tipo": "relatorio_envio", "filtros": {}}).status_code == 422


@pytest.mark.parametrize("ruim", ["sem arroba", "a@b", "a@b.com, c@d.com", "a@b.com\nBcc: c@d.com", "Ana <a@b.com>", ""])
def test_email_invalido_e_recusado(client, auth_headers, correio, ruim):
    assert client.put("/api/v1/avisos-email/emails", headers=auth_headers, json={"emails": [ruim]}).status_code == 422
    _enviar(client, auth_headers, ruim, status=422)
    assert correio.enviados == []


def test_envia_na_hora_sem_salvar_nem_agendar(client, auth_headers, parque, correio):  # noqa: F811
    assert _enviar(client, auth_headers, "ana@empresa.example", anexo="xlsx") == {"na_fila": False, "falhas": {}}
    pronto = {"nome": "Ativos por status", "relatorio": "ativos_status", "params": {"agrupar": "categoria"}, "emails": ["ana@empresa.example"], "anexo": None}
    assert client.post(ENVIOS, headers=auth_headers, json=pronto).status_code == 200
    assert correio.enviados == [("ana@empresa.example", "Relatório: Garantias", "xlsx"), ("ana@empresa.example", "Relatório: Ativos por status", None)]
    with TestingSession() as db:
        assert not db.query(FiltroSalvo).count()
    # Um relatório, nem mais nem menos.
    assert client.post(ENVIOS, headers=auth_headers, json={**pronto, "definicao": _def()}).status_code == 422


def test_um_endereco_recusado_nao_impede_os_outros(client, auth_headers, parque, correio):  # noqa: F811
    correio.recusa = {"ruim@empresa.example"}
    r = _enviar(client, auth_headers, "ruim@empresa.example", "ana@empresa.example")
    assert r["falhas"] == {"ruim@empresa.example": "Endereço recusado."} and [e[0] for e in correio.enviados] == ["ana@empresa.example"]
    assert "Endereço recusado" in _enviar(client, auth_headers, "ruim@empresa.example", status=422)["detail"]


def test_sem_smtp_o_envio_unico_fica_na_fila(client, auth_headers, parque, correio):  # noqa: F811
    correio.pronto = False
    outro = _conta(21)
    assert _enviar(client, auth_headers, "ana@empresa.example", "ruim@empresa.example")["na_fila"] is True
    _enviar(client, auth_headers, "ana@empresa.example", definicao=_def(campos=["nao_existe"]), status=422)
    item, = client.get(ENVIOS, headers=auth_headers).json()["fila"]
    assert item["nome"] == "Garantias" and client.get(ENVIOS, headers=outro).json()["fila"] == []
    assert client.delete(f"{ENVIOS}/fila/{item['id']}", headers=outro).status_code == 404

    def despachar():
        with TestingSession() as db:
            return relatorios_agendados.despachar(db)

    assert despachar() == 0
    correio.pronto, correio.recusa = True, {"ruim@empresa.example"}
    assert despachar() == 1
    # Quem recebeu não recebe de novo; o recusado é tentado mais duas vezes e fica visível.
    assert [despachar() for _ in range(3)] == [0, 0, 0] and len(correio.enviados) == 1
    item, = client.get(ENVIOS, headers=auth_headers).json()["fila"]
    assert item["emails"] == ["ruim@empresa.example"] and "Endereço recusado" in item["erro"]
    assert client.delete(f"{ENVIOS}/fila/{item['id']}", headers=auth_headers).status_code == 204
    correio.recusa = set()
    correio.pronto = False
    _enviar(client, auth_headers, "ana@empresa.example")
    correio.pronto = True
    assert despachar() == 1 and client.get(ENVIOS, headers=auth_headers).json()["fila"] == []


def test_agenda_criada_antes_continua_saindo(client, auth_headers, parque, correio):  # noqa: F811
    """Antes, a agenda guardava as contas que recebiam, e não os endereços."""
    salvo = client.post(f"{BASE}/relatorios", json={"nome": "Garantias", "definicao": _def()}, headers=auth_headers).json()
    with TestingSession() as db:
        f = db.get(FiltroSalvo, salvo["id"])
        dono = db.get(Usuario, f.usuario_id)
        f.filtros = {**f.filtros, "agenda": {"dias": [0], "hora": "08:00", "destinatarios": [dono.id], "ultimo_envio": None, "ultimo_erro": None}}
        email = dono.email
        db.commit()
    lista = client.get(f"{BASE}/assuntos", headers=auth_headers).json()["relatorios"]
    assert lista[0]["agenda"]["emails"] == [email] and "destinatarios" not in lista[0]["agenda"]
    with TestingSession() as db:
        assert relatorios_agendados.despachar(db, datetime(2026, 12, 14, 9, 0).astimezone()) == 1
    assert correio.enviados[0][0] == email


def test_agenda_e_so_de_quem_criou(client, auth_headers, parque, correio):  # noqa: F811
    salvo = client.post(f"{BASE}/relatorios", json={"nome": "Garantias", "definicao": _def(), "compartilhado": True}, headers=auth_headers).json()
    url, agenda = f"/api/v1/relatorios/salvos/{salvo['id']}/agenda", {"dias": [0], "hora": "08:00", "emails": ["ana@empresa.example"]}
    assert client.put(url, headers=auth_headers, json=agenda).status_code == 200
    outro = _conta(21)
    visto = next((r for r in client.get(f"{BASE}/assuntos", headers=outro).json()["relatorios"] if r["id"] == salvo["id"]), None)
    assert visto is None or visto["agenda"] is None
    assert client.put(url, headers=outro, json=agenda).status_code == 404 and client.put(url, headers=outro).status_code == 404
    # Quem não é administrador agenda o próprio relatório para o endereço que quiser.
    proprio = client.post(f"{BASE}/relatorios", json={"nome": "Meu", "definicao": _def()}, headers=outro).json()
    assert client.put(f"/api/v1/relatorios/salvos/{proprio['id']}/agenda", headers=outro, json=agenda).json()["agenda"]["emails"] == ["ana@empresa.example"]
