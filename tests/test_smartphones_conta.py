"""E-mail do dono, senha cifrada e busca por e-mail, chip, operadora e campos da empresa."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from app.core import permissoes, segredos
from app.core.security import create_access_token, hash_password
from app.models.core import CampoExtra, LogAuditoria, Usuario
from app.models.smartphone import AtivoSmartphone
from tests.conftest import TestingSession

API = "/api/v1"
EMAIL, SENHA = "marina@empresa.com", "Seg redo-01"
VER = {"permissoes_extra": ["smartphones.ver_senha_email"]}


@pytest.fixture(autouse=True)
def _chave(monkeypatch):
    monkeypatch.setenv(segredos.VARIAVEL, segredos.gerar_chave())


@pytest.fixture
def h(auth_headers):
    return {**auth_headers, "X-Planta-Id": "1"}


def _criar(client, h, serie="S1", conta=None, **dados):
    ficha = {"tipo": "tablet", **({"email_dono": EMAIL, "senha_email": SENHA} if conta is None else conta)}
    r = client.post(f"{API}/ativos", headers=h, json={"dominio": "smartphone", "numero_serie": serie, "patrimonio": f"SM-{serie}",
                                                     "marca": "Samsung", "modelo": "Galaxy", "status": "em_uso", "smartphone": ficha, **dados})
    assert r.status_code == 201, r.text
    assert SENHA not in r.text
    return r.json()["id"]


def _conta(permissoes, uid=60):
    with TestingSession.begin() as db:
        db.add(Usuario(id=uid, nome=f"Pessoa {uid}", email=f"p{uid}@teste.com", senha_hash=hash_password("x" * 12), ativo=True, papel="ti",
                       planta_id=1, permissoes=permissoes))
    return {"Authorization": f"Bearer {create_access_token(uid, 'ti')}"}


def _ficha(client, h, ativo_id):
    return client.get(f"{API}/ativos/{ativo_id}", headers=h).json()["smartphone"]


def _ver(client, h, ativo_id, para="mostrar"):
    return client.post(f"{API}/ativos/{ativo_id}/senha-email", headers=h, json={"para": para})


def _editar(client, h, ativo_id, ficha, **dados):
    r = client.put(f"{API}/ativos/{ativo_id}", headers=h, json={"smartphone": {"tipo": "tablet", **ficha}, **dados})
    assert r.status_code == 200, r.text


def test_senha_fica_cifrada_e_so_sai_pela_consulta(client, h):
    ativo = _criar(client, h)
    ficha = _ficha(client, h, ativo)
    assert ficha["email_dono"] == EMAIL and ficha["tem_senha_email"] is True
    assert not any("senha" in k for k in ficha if k != "tem_senha_email")
    with TestingSession() as db:
        assert SENHA.encode() not in db.get(AtivoSmartphone, ativo).senha_email_cifrada
    r = _ver(client, h, ativo, "copiar")
    assert r.json() == {"senha": SENHA} and r.headers["cache-control"] == "no-store"
    with TestingSession() as db:
        logs = db.scalars(select(LogAuditoria).where(LogAuditoria.entidade == "ativo")).all()
        assert [x.diff for x in logs if x.acao == "ver_senha_email"] == [{"para": "copiar"}]
        assert SENHA not in json.dumps([x.diff for x in logs])
    for rota in ("ativos?dominio=smartphone", "ativos/exportar?dominio=smartphone", f"ativos/{ativo}/ficha", f"busca?q={SENHA[-7:]}"):
        assert SENHA not in client.get(f"{API}/{rota}", headers=h).text


def test_so_ve_quem_tem_permissao(client, h):
    ativo = _criar(client, h)
    assert _ver(client, _conta({}), ativo).status_code == 403
    assert _ver(client, _conta(VER, 61), ativo).json() == {"senha": SENHA}
    assert _ver(client, _conta({**VER, "inventarios": ["ti"]}, 62), ativo).status_code == 404
    # A permissão da licença não abre a senha do e-mail.
    assert _ver(client, _conta({"permissoes_extra": ["licencas.ver_chave"]}, 63), ativo).status_code == 403


def test_editar_mantem_troca_e_apaga(client, h):
    ativo = _criar(client, h)
    _editar(client, h, ativo, {"cor": "Azul"})
    assert _ver(client, h, ativo).json() == {"senha": SENHA} and _ficha(client, h, ativo)["email_dono"] == EMAIL
    _editar(client, h, ativo, {"email_dono": EMAIL, "senha_email": "outra"})
    assert _ver(client, h, ativo).json() == {"senha": "outra"}
    _editar(client, h, ativo, {"email_dono": "", "senha_email": ""})
    assert _ficha(client, h, ativo)["email_dono"] is None and _ver(client, h, ativo).status_code == 404
    r = client.put(f"{API}/ativos/{ativo}", headers=h, json={"smartphone": {"tipo": "tablet", "email_dono": "sem arroba"}})
    assert r.status_code == 422


@pytest.mark.parametrize("como", ["status", "formulario", "lote"])
def test_devolver_apaga_a_conta(client, h, como):
    ativo = _criar(client, h)
    if como == "status":
        assert client.patch(f"{API}/ativos/{ativo}/status", headers=h, json={"status": "estoque"}).status_code == 200
    elif como == "formulario":
        _editar(client, h, ativo, {"email_dono": EMAIL}, status="estoque")
    else:
        r = client.post(f"{API}/ativos/lote/status", headers=h, json={"ids": [ativo], "status": "estoque"})
        assert r.status_code == 200, r.text
    ficha = _ficha(client, h, ativo)
    assert ficha["email_dono"] is None and ficha["tem_senha_email"] is False


def test_manutencao_mantem_e_outra_pessoa_nao_recebe(client, h):
    _conta({}, 70), _conta({}, 71)
    ativo = _criar(client, h, status="estoque")

    def atribuir(uid):
        r = client.post(f"{API}/ativos/{ativo}/atribuir", headers=h, json={"usuario_id": uid})
        assert r.status_code in (200, 201), r.text

    atribuir(70)
    assert _ficha(client, h, ativo)["email_dono"] == EMAIL  # preenchido antes da entrega
    client.patch(f"{API}/ativos/{ativo}/status", headers=h, json={"status": "manutencao"})
    atribuir(70)
    assert _ficha(client, h, ativo)["tem_senha_email"] is True
    atribuir(71)
    assert _ficha(client, h, ativo)["email_dono"] is None and _ficha(client, h, ativo)["tem_senha_email"] is False


def test_busca_global(client, h):
    with TestingSession.begin() as db:
        db.add_all([CampoExtra(id=1, nome="Lacre", tipo="texto"), CampoExtra(id=2, nome="Ramal", tipo="numero")])
    ativo = _criar(client, h, campos_extras={"1": "LC-00417 São", "2": 7788})
    r = client.post(f"{API}/linhas", headers=h, json={"numero": "11900000012", "operadora": "Operadora B", "chip_final": "412799"})
    assert r.status_code == 201, r.text

    def achar(q, headers=h):
        return {g["nome"]: g for g in client.get(f"{API}/busca", headers=headers, params={"q": q}).json()["grupos"]}

    for termo in ("marina@", "00417", "São", "7788"):
        item = achar(termo)["Ativos"]["itens"][0]
        assert item["rota"].endswith(f"id={ativo}") and termo in item["detalhe"], termo
        lista = client.get(f"{API}/ativos", headers=h, params={"dominio": "smartphone", "search": termo}).json()
        assert lista["total"] == 1, termo
    for termo in ("412799", "operadora b", "90000-0012"):
        assert achar(termo)["Linhas"]["total"] == 1, termo
    assert "Linhas" not in achar("operadora b", _conta({"inventarios": ["ti"]}))
    assert "Ativos" not in achar(SENHA)


def test_etiqueta_sem_patrimonio(client, h):
    ativo = _criar(client, h, patrimonio=None)
    r = client.get(f"{API}/qrcode/{ativo}", headers=h)
    assert r.status_code == 200 and r.json()["patrimonio"] is None, r.text


def test_permissao_vem_do_perfil():
    efetivas = permissoes.como_efetivas(permissoes.normalizar({"especiais": {"ver_senha_email": True}}))
    assert efetivas["permissoes_extra"] == ["smartphones.ver_senha_email"]
    assert not any(p[3]["especiais"]["ver_senha_email"] for p in permissoes.PERFIS_PADRAO.values())
