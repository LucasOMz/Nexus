"""Acesso pelo AD: o diretório autentica, o sistema autoriza.

Mudança de modelo:
  * ANTES — quem estivesse num grupo do AD entrava (e podia ser criado sozinho).
  * AGORA — o AD só confirma a senha de rede. Quem entra é quem o
    **administrador cadastrou**, com a planta e o acesso que ele definir.

O AD também serve para **buscar o nome** da pessoa na tela de cadastro.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from app.core import cripto
from app.core.rate_limit import login_limiter, scan_limiter
from app.core.security import decode_token
from app.models.core import Usuario
from app.models.sessao import SessaoUsuario
from app.services import plataforma
from app.services.ldap_service import ResultadoLDAP
from tests.conftest import TestingSession, marcar_primeiro_acesso_concluido


@pytest.fixture(autouse=True)
def _liberar_rate_limit():
    login_limiter._hits.clear()
    scan_limiter._hits.clear()
    yield
    login_limiter._hits.clear()
    scan_limiter._hits.clear()


@pytest.fixture
def ad_ligado(client, auth_headers):
    """Liga o AD na configuração, apontando para um servidor fictício."""
    client.put("/api/v1/admin/config", json={
        "ldap_ativo": True,
        "ldap_servidor": "dc01.empresa.local",
        "ldap_base_dn": "DC=empresa,DC=local",
        "ldap_bind_dn": "svc@empresa.local",
        "ldap_bind_senha": "senha-servico",
    }, headers=auth_headers)
    return auth_headers


def _autentica(monkeypatch, ok=True, nome="João da Silva", login="joao.silva",
               email="joao.silva@empresa.com", conferir_login=False):
    """Substitui a validação no AD por uma resposta fixa."""
    from app.routers import auth as auth_router

    def falso(cfg, usuario, senha, *, email_alternativo=None):
        if not ok or (conferir_login and usuario != login):
            return ResultadoLDAP(False, "Usuário ou senha inválidos.")
        return ResultadoLDAP(True, "Autenticado.", dn=f"CN={nome},DC=empresa,DC=local",
                             email=email, nome=nome, login=login, grupos=[])

    monkeypatch.setattr(auth_router, "autenticar", falso)


def _criar_usuario(client, auth_headers, **extra):
    dados = {
        "nome": "João da Silva", "email": "joao.silva@empresa.com",
        "papel": "leitor", "senha": "senha123",
    }
    dados.update(extra)
    return client.post("/api/v1/usuarios", json=dados, headers=auth_headers)


def test_recadastra_conta_excluida_com_validacao_pelo_ad(client, ad_ligado, monkeypatch):
    from app.models.core import Usuario
    from tests.conftest import TestingSession

    local = _criar_usuario(client, ad_ligado)
    assert local.status_code == 201, local.text
    local_id = local.json()["id"]
    excluido = client.delete(f"/api/v1/usuarios/{local_id}", headers=ad_ligado)
    assert excluido.status_code == 204, excluido.text

    rede = _criar_usuario(client, ad_ligado, login_ad="joao.silva", senha=None, exigir_mfa=False)
    assert rede.status_code == 201, rede.text
    assert rede.json()["id"] != local_id
    assert rede.json()["email"] == local.json()["email"]
    assert rede.json()["origem"] == "ad"
    with TestingSession() as db:
        assert db.get(Usuario, local_id).deleted_at is not None

    duplicado = _criar_usuario(client, ad_ligado)
    assert duplicado.status_code == 409
    assert duplicado.json()["detail"] == "E-mail já cadastrado"

    _autentica(monkeypatch, login="joao.silva")
    login = client.post("/api/v1/auth/login", data={"username": "joao.silva", "password": "senha-de-rede"})
    assert login.status_code == 200, login.text
    assert login.json()["user"]["id"] == rede.json()["id"]


def test_editar_usuario_permite_email_de_conta_excluida(client, auth_headers):
    antigo = _criar_usuario(client, auth_headers)
    assert antigo.status_code == 201, antigo.text
    novo = _criar_usuario(client, auth_headers, email="novo@empresa.com")
    assert novo.status_code == 201, novo.text
    excluido = client.delete(f"/api/v1/usuarios/{antigo.json()['id']}", headers=auth_headers)
    assert excluido.status_code == 204, excluido.text

    editado = client.put(f"/api/v1/usuarios/{novo.json()['id']}",
                         json={"email": antigo.json()["email"]}, headers=auth_headers)
    assert editado.status_code == 200, editado.text
    assert editado.json()["email"] == antigo.json()["email"]


class TestRemocaoDoAcessoPorGrupo:
    """O grupo do AD não libera mais nada."""

    def test_config_nao_tem_mais_grupo_de_acesso(self, client, auth_headers):
        # Os campos de grupo continuam existindo no banco (compatibilidade),
        # mas a decisão de acesso não passa mais por eles.
        import inspect

        from app.routers.auth import login
        fonte = inspect.getsource(login)
        assert "ldap_grupo_acesso" not in fonte
        assert "ldap_provisionar" not in fonte
        assert "provisionar_usuario" not in fonte

    def test_nao_existe_mais_provisionamento_automatico(self):
        from app.routers import auth as auth_router
        assert not hasattr(auth_router, "_provisionar_usuario"), \
            "a criação automática de usuário deveria ter sido removida"

    def test_login_nao_verifica_grupo(self):
        import inspect

        from app.services.ldap_service import autenticar

        fonte = inspect.getsource(autenticar)
        assert "_grupo_confere(grupos, cfg.ldap_grupo_acesso)" not in fonte


class TestADNaoLiberaAcesso:
    """Senha de rede válida não basta: precisa estar cadastrado."""

    def test_usuario_de_rede_sem_cadastro_recebe_explicacao(self, client, ad_ligado, monkeypatch):
        _autentica(monkeypatch, ok=True, login="ninguem.cadastrado")

        r = client.post("/api/v1/auth/login",
                        data={"username": "ninguem.cadastrado", "password": "senha-de-rede"})
        assert r.status_code == 403
        assert "não tem acesso" in r.json()["detail"]
        assert "administrador" in r.json()["detail"].lower()

    def test_senha_errada_continua_generica(self, client, ad_ligado, monkeypatch):
        """Não pode revelar se a pessoa existe."""
        _autentica(monkeypatch, ok=False)

        r = client.post("/api/v1/auth/login",
                        data={"username": "joao.silva", "password": "errada"})
        assert r.status_code == 401

    @pytest.mark.parametrize("cenario", ["sucesso", "redefinido", "expirado", "vinculo_alterado", "ad_desativado"])
    def test_mfa_do_ad_confirma_sem_reautenticar(self, client, ad_ligado, monkeypatch, cenario):
        from app.routers import auth

        criado = _criar_usuario(client, ad_ligado, login_ad="joao.silva").json()
        segredo = plataforma.gerar_segredo()
        with TestingSession() as db:
            user = db.get(Usuario, criado["id"])
            user.mfa_ativo = True
            user.mfa_segredo = cripto.cifrar(segredo)
            db.commit()
        validar_ad = Mock(return_value=ResultadoLDAP(True, "Autenticado.", nome="Nome atualizado no AD"))
        monkeypatch.setattr(auth, "autenticar", validar_ad)
        r = client.post("/api/v1/auth/login", data={"username": "joao.silva", "password": "senha-de-rede"})
        assert r.status_code == 401 and r.json()["detail"] == "mfa_necessario"
        desafio = r.headers["X-Nexus-Desafio-MFA"]
        assert "access_token" not in r.json()
        assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {desafio}"}).status_code == 401
        if cenario == "redefinido":
            assert client.post(f"/api/v1/usuarios/{criado['id']}/mfa/redefinir", headers=ad_ligado).status_code == 204
        elif cenario == "expirado":
            with TestingSession() as db:
                db.get(SessaoUsuario, decode_token(desafio)["sid"]).expira_em = datetime.now(timezone.utc) - timedelta(seconds=1)
                db.commit()
        elif cenario == "vinculo_alterado":
            assert client.put(f"/api/v1/usuarios/{criado['id']}", headers=ad_ligado,
                              json={"login_ad": "outro.usuario"}).status_code == 200
        elif cenario == "ad_desativado":
            assert client.put("/api/v1/admin/config", headers=ad_ligado, json={"ldap_ativo": False}).status_code == 200

        endpoint = "/api/v1/auth/login/mfa"
        codigo = plataforma.gerar_codigo(segredo)
        if cenario == "sucesso":
            invalido = client.post(endpoint, json={"desafio": desafio, "codigo": "invalido"})
            assert invalido.status_code == 401 and invalido.json()["detail"] != "desafio_mfa_invalido"
        resposta = client.post(endpoint, json={"desafio": desafio, "codigo": codigo})
        if cenario == "sucesso":
            assert resposta.status_code == 200, resposta.text
            assert resposta.json()["user"]["nome"] == "Nome atualizado no AD"
            sessao = resposta.json()["access_token"]
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {sessao}"}).status_code == 200
            resposta = client.post(endpoint, json={"desafio": desafio, "codigo": codigo})
        assert resposta.status_code == 401 and resposta.json()["detail"] == "desafio_mfa_invalido"
        validar_ad.assert_called_once()

    def test_usuario_cadastrado_entra_com_senha_de_rede(self, client, ad_ligado, monkeypatch):
        """O fluxo pedido: cadastro feito pelo admin, login com a senha de rede."""
        _criar_usuario(client, ad_ligado, login_ad="joao.silva")
        _autentica(monkeypatch, ok=True, login="joao.silva")

        r = client.post("/api/v1/auth/login",
                        data={"username": "joao.silva", "password": "senha-de-rede"})
        assert r.status_code == 200, r.text
        assert r.json()["user"]["nome"] == "João da Silva"

    @pytest.mark.parametrize("identificador", ["20110030", "joao.silva@empresa.com"])
    def test_login_funciona_por_matricula_e_email(self, client, ad_ligado, monkeypatch, identificador):
        criado = _criar_usuario(client, ad_ligado, login_ad="20110030")
        assert criado.status_code == 201, criado.text
        _autentica(monkeypatch, login="20110030", conferir_login=True)

        r = client.post("/api/v1/auth/login",
                        data={"username": identificador, "password": "senha-de-rede"})
        assert r.status_code == 200, r.text
        assert r.json()["user"]["id"] == criado.json()["id"]

    def test_nome_acompanha_o_diretorio(self, client, ad_ligado, monkeypatch):
        """O AD manda no nome; o sistema manda no resto."""
        _criar_usuario(client, ad_ligado, login_ad="joao.silva", nome="Nome Antigo")
        _autentica(monkeypatch, ok=True, login="joao.silva", nome="João da Silva Novo")

        client.post("/api/v1/auth/login",
                    data={"username": "joao.silva", "password": "senha-de-rede"})

        lista = client.get("/api/v1/usuarios", headers=ad_ligado).json()
        joao = next(u for u in lista if u.get("login_ad") == "joao.silva")
        assert joao["nome"] == "João da Silva Novo"

    def test_nome_novo_nao_muda_o_papel(self, client, ad_ligado, monkeypatch):
        """Promover a pessoa é decisão do administrador, não do diretório."""
        _criar_usuario(client, ad_ligado, login_ad="joao.silva", papel="leitor")
        _autentica(monkeypatch, ok=True, login="joao.silva")

        client.post("/api/v1/auth/login",
                    data={"username": "joao.silva", "password": "senha-de-rede"})

        lista = client.get("/api/v1/usuarios", headers=ad_ligado).json()
        joao = next(u for u in lista if u.get("login_ad") == "joao.silva")
        assert joao["papel"] == "leitor", "o AD não pode promover ninguém"


class TestCadastroDeContaDeRede:
    def test_conta_de_rede_nao_exige_senha(self, client, auth_headers):
        r = _criar_usuario(client, auth_headers, login_ad="maria.souza", senha=None)
        assert r.status_code == 201, r.text
        assert r.json()["login_ad"] == "maria.souza"
        assert r.json()["origem"] == "ad"

    def test_conta_local_sem_senha_e_recusada(self, client, auth_headers):
        r = _criar_usuario(client, auth_headers, senha=None)
        assert r.status_code == 400
        assert "senha" in r.json()["detail"].lower()

    def test_login_de_rede_nao_pode_repetir(self, client, auth_headers):
        _criar_usuario(client, auth_headers, login_ad="joao.silva")
        r = _criar_usuario(client, auth_headers, login_ad="JOAO.SILVA",
                           email="outro@empresa.com")
        assert r.status_code == 409
        assert "já está cadastrado" in r.json()["detail"]

    def test_conta_de_rede_nao_guarda_senha_util(self, client, auth_headers):
        """A senha local de uma conta de rede é aleatória e inútil."""
        # Envia senha JUNTO de propósito: ela não pode ser gravada.
        rid = _criar_usuario(client, auth_headers, login_ad="pedro@empresa.com",
                             senha="senha123").json()["id"]

        from app.database import get_db
        from app.models.core import Usuario

        sessao = next(client.app.dependency_overrides[get_db]())
        u = sessao.get(Usuario, rid)
        from app.core.security import verify_password
        assert not verify_password("senha123", u.senha_hash), (
            "a senha enviada não pode ser gravada numa conta de rede"
        )
        assert not verify_password("", u.senha_hash)

    def test_administrador_define_a_planta(self, client, auth_headers):
        pid = client.post("/api/v1/admin/plantas", json={"nome": "Bonito", "sigla": "BON"},
                          headers=auth_headers).json()["id"]
        r = _criar_usuario(client, auth_headers, login_ad="ana@empresa.com", planta_id=pid)
        assert r.json()["planta_id"] == pid


class TestBuscaNoAD:
    def test_busca_recusada_para_nao_admin(self, client, auth_headers):
        client.post("/api/v1/usuarios",
                    json={"nome": "Tec", "email": "tec.adbusca@teste.com", "papel": "ti",
                          "senha": "senha123"}, headers=auth_headers)
        marcar_primeiro_acesso_concluido("tec.adbusca@teste.com")
        login = client.post("/api/v1/auth/login",
                            data={"username": "tec.adbusca@teste.com", "password": "senha123"})
        h = {"Authorization": f"Bearer {login.json()['access_token']}"}

        r = client.post("/api/v1/admin/config/buscar-ad", json={"usuario": "joao"}, headers=h)
        assert r.status_code == 403

    def test_sem_servidor_configurado_avisa(self, client, auth_headers):
        r = client.post("/api/v1/admin/config/buscar-ad", json={"usuario": "joao"},
                        headers=auth_headers).json()
        assert r["ok"] is False
        assert "AD" in r["mensagem"] or "Autenticação" in r["mensagem"]

    def test_busca_devolve_nome_e_email(self, client, ad_ligado, monkeypatch):
        from app.services import ldap_service

        monkeypatch.setattr(ldap_service, "buscar_usuario", lambda cfg, login: (
            True, "Encontrado.",
            {"login": login, "nome": "João da Silva", "email": "joao.silva@empresa.com",
             "departamento": "TI", "cargo": "Analista", "dn": "CN=João,DC=empresa,DC=local"},
        ))

        r = client.post("/api/v1/admin/config/buscar-ad", json={"usuario": "joao.silva"},
                        headers=ad_ligado).json()
        assert r["ok"] is True
        assert r["dados"]["nome"] == "João da Silva"
        assert r["dados"]["email"] == "joao.silva@empresa.com"
        assert r["dados"]["departamento"] == "TI"

    def test_busca_avisa_se_ja_tem_cadastro(self, client, ad_ligado, monkeypatch):
        from app.services import ldap_service

        _criar_usuario(client, ad_ligado, login_ad="joao.silva")
        monkeypatch.setattr(ldap_service, "buscar_usuario", lambda cfg, login: (
            True, "Encontrado.",
            {"login": "joao.silva", "nome": "João da Silva", "email": "joao.silva@empresa.com"},
        ))

        r = client.post("/api/v1/admin/config/buscar-ad", json={"usuario": "joao.silva"},
                        headers=ad_ligado).json()
        assert r["ja_cadastrado"] is not None
        assert r["ja_cadastrado"]["nome"] == "João da Silva"

    def test_busca_nao_encontrado(self, client, ad_ligado, monkeypatch):
        from app.services import ldap_service

        monkeypatch.setattr(ldap_service, "buscar_usuario",
                            lambda cfg, login: (False, f"'{login}' não foi encontrado no diretório.", {}))

        r = client.post("/api/v1/admin/config/buscar-ad", json={"usuario": "fantasma"},
                        headers=ad_ligado).json()
        assert r["ok"] is False
        assert "não foi encontrado" in r["mensagem"]

    def test_busca_nao_autentica_ninguem(self, client, ad_ligado, monkeypatch):
        """A busca é só leitura: não cria usuário nem libera acesso."""
        from app.services import ldap_service

        monkeypatch.setattr(ldap_service, "buscar_usuario", lambda cfg, login: (
            True, "Encontrado.", {"login": login, "nome": "Fulano", "email": "fulano@empresa.com"},
        ))
        client.post("/api/v1/admin/config/buscar-ad", json={"usuario": "fulano"}, headers=ad_ligado)

        # Mesmo "encontrado" no AD, sem cadastro não entra.
        _autentica(monkeypatch, ok=True, login="fulano")
        r = client.post("/api/v1/auth/login",
                        data={"username": "fulano", "password": "senha-de-rede"})
        assert r.status_code == 403
