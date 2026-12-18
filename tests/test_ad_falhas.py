"""Login pelo AD: falha de comunicação não é "senha inválida".

O sintoma relatado: senha correta recusada duas vezes como "inválida" e aceita
na terceira. A causa era tratar qualquer falha com o AD (servidor que não
responde, conta de serviço, busca recusada) como senha errada, sem tentar de
novo.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services import ldap_service
from app.services.ldap_service import ResultadoLDAP
from tests.test_ad_acesso import _criar_usuario, _liberar_rate_limit, ad_ligado  # noqa: F401


class _Entrada(dict):
    """Entrada do ldap3: `entrada["atributo"].value` e `entry_dn`."""

    entry_dn = "CN=Joao,DC=empresa,DC=local"

    def __init__(self):
        super().__init__(sAMAccountName=SimpleNamespace(value="joao.silva"), displayName=SimpleNamespace(value="João"))


class _Conexao:
    """Conexão LDAP falsa: cada instância segue um roteiro."""

    def __init__(self, roteiro):
        self.roteiro = roteiro
        self.result = {}
        self.entries = []

    def bind(self):
        if self.roteiro == "servico_falha":
            self.result = {"result": 52, "description": "unavailable"}
            return False
        return True

    def search(self, *a, **k):
        self.entries = [_Entrada()]
        return True

    def rebind(self, user, password, read_server_info=False):
        if self.roteiro == "ok":
            return True
        codigos = {"senha": (49, "80090308: LdapErr: DSID-0C09044E, data 52e, v4563"),
                   "bloqueada": (49, "80090308: LdapErr: DSID-0C09044E, data 775, v4563"),
                   "ocupado": (51, "busy")}
        resultado, mensagem = codigos[self.roteiro]
        self.result = {"result": resultado, "message": mensagem}
        return False

    def unbind(self):
        pass


def _cfg():
    return SimpleNamespace(ldap_ativo=True, ldap_servidor="dc.empresa.local", ldap_base_dn="DC=empresa,DC=local",
                           ldap_filtro_usuario="(sAMAccountName={usuario})")


def _roteiro(monkeypatch, *passos):
    fila = list(passos)
    usados = []

    def conectar(cfg):
        usados.append(fila[0])
        return _Conexao(fila.pop(0) if len(fila) > 1 else fila[0])

    monkeypatch.setattr(ldap_service, "_conectar", conectar)
    return usados


@pytest.mark.parametrize("primeira", ["servico_falha", "ocupado"])
def test_falha_de_comunicacao_tenta_de_novo(monkeypatch, primeira):
    usados = _roteiro(monkeypatch, primeira, "ok")
    r = ldap_service.autenticar(_cfg(), "joao.silva", "certa")
    assert r.ok and len(usados) == 2


def test_senha_errada_nao_repete_e_diz_o_motivo(monkeypatch):
    usados = _roteiro(monkeypatch, "senha", "ok")
    r = ldap_service.autenticar(_cfg(), "joao.silva", "errada")
    assert not r.ok and r.motivo == "senha" and len(usados) == 1


def test_conta_bloqueada_e_reconhecida(monkeypatch):
    _roteiro(monkeypatch, "bloqueada")
    assert ldap_service.autenticar(_cfg(), "joao.silva", "x").motivo == "bloqueada"


def test_servidor_fora_o_tempo_todo_e_indisponivel(monkeypatch):
    usados = _roteiro(monkeypatch, "ocupado")
    r = ldap_service.autenticar(_cfg(), "joao.silva", "certa")
    assert r.motivo == "indisponivel" and len(usados) == ldap_service.TENTATIVAS


def _resposta(monkeypatch, motivo):
    from app.routers import auth

    monkeypatch.setattr(auth, "autenticar", lambda *a, **k: ResultadoLDAP(False, "x", motivo=motivo))


def test_login_com_ad_fora_nao_diz_senha_invalida(client, ad_ligado, monkeypatch):  # noqa: F811
    _criar_usuario(client, ad_ligado, login_ad="joao.silva")
    _resposta(monkeypatch, "indisponivel")
    r = client.post("/api/v1/auth/login", data={"username": "joao.silva", "password": "certa"})
    assert r.status_code == 503
    assert "servidor de rede" in r.json()["detail"]


def test_login_com_conta_bloqueada_explica(client, ad_ligado, monkeypatch):  # noqa: F811
    _criar_usuario(client, ad_ligado, login_ad="joao.silva")
    _resposta(monkeypatch, "bloqueada")
    r = client.post("/api/v1/auth/login", data={"username": "joao.silva", "password": "x"})
    assert r.status_code == 403 and "bloqueada" in r.json()["detail"]


def test_bloqueio_de_quem_nao_tem_cadastro_continua_generico(client, ad_ligado, monkeypatch):  # noqa: F811
    _resposta(monkeypatch, "bloqueada")
    r = client.post("/api/v1/auth/login", data={"username": "fulano.qualquer", "password": "x"})
    assert r.status_code == 401


def test_senha_errada_continua_401(client, ad_ligado, monkeypatch):  # noqa: F811
    _criar_usuario(client, ad_ligado, login_ad="joao.silva")
    _resposta(monkeypatch, "senha")
    r = client.post("/api/v1/auth/login", data={"username": "joao.silva", "password": "errada"})
    assert r.status_code == 401
