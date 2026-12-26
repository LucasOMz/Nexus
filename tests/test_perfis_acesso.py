"""Perfis de acesso, permissão por módulo e acesso a mais de uma planta.

## O que estes testes travam

* O nível vale **por módulo**: editar Ativos não dá direito de editar Contratos.
* Cada planta tem o próprio perfil, e uma pessoa não alcança planta sem linha.
* Mudar o perfil muda quem o usa; a personalização da pessoa continua.
* A conversão da versão anterior não dá nem tira acesso.
"""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.permissoes import (
    MODULOS,
    NIVEL_MAXIMO,
    PERFIS_PADRAO,
    permissoes_antigas,
    permissoes_efetivas,
)
from app.core.security import create_access_token
from app.main import app
from app.models.acesso import (
    AcessoUsuario,
    AjusteAcessoUsuario,
    GrupoAcesso,
    PerfilAcesso,
    UsuarioGrupoAcesso,
)
from app.models.core import Ativo, LogAuditoria, Planta, Produto, Usuario
from app.services.acesso_usuario import modulos_da_rota
from app.services.conversao_acessos import converter_todos
from tests.conftest import TestingSession

API = "/api/v1"


@pytest.fixture()
def base(client, auth_headers):
    with TestingSession.begin() as db:
        aurora = db.get(Planta, 1)
        aurora.nome = "Aurora"
        horizonte = Planta(nome="Horizonte", sigla="HOR", ativa=True, satelite=True)
        boreal = Planta(nome="Boreal", sigla="BOR", ativa=True)
        db.add_all([horizonte, boreal])
        db.flush()
        ativos = {}
        for p in (aurora, horizonte, boreal):
            a = Ativo(planta_id=p.id, patrimonio=f"NB-{p.sigla}", numero_serie=f"SN-{p.sigla}", dominio="ti",
                      status="em_uso", valor=5000)
            db.add(a)
            db.flush()
            ativos[p.sigla] = a.id
        ids = {"aurora": aurora.id, "horizonte": horizonte.id, "boreal": boreal.id}
    perfis = client.get(f"{API}/acessos/perfis", headers=auth_headers).json()["perfis"]
    return {**ids, "ativos": ativos, "perfis": {p["chave"]: p for p in perfis}}


def _criar(client, auth_headers, acessos, email="diego@example.com"):
    r = client.post(f"{API}/usuarios", headers=auth_headers, json={
        "nome": "Diego Rocha", "email": email, "senha": "senha123", "exigir_mfa": False, "acessos": acessos})
    assert r.status_code == 201, r.text
    with TestingSession.begin() as db:
        db.get(Usuario, r.json()["id"]).senha_temporaria = False
    return r.json(), {"Authorization": f"Bearer {create_access_token(r.json()['id'], 'ti')}"}


def _em(cab, planta_id):
    return {**cab, "X-Planta-Id": str(planta_id)}


class TestPerfis:
    def test_nascem_prontos_e_nao_se_repetem(self, client, auth_headers, base):
        r = client.get(f"{API}/acessos/perfis", headers=auth_headers).json()
        assert [p["chave"] for p in r["perfis"]] == list(PERFIS_PADRAO)
        assert r["administradores"] == 1

    def test_catalogo_cobre_todos_os_modulos(self, client, auth_headers):
        r = client.get(f"{API}/acessos/catalogo", headers=auth_headers).json()
        mostrados = [m["chave"] for a in r["areas"] for m in a["modulos"]]
        assert sorted(mostrados) == sorted(MODULOS)

    def test_so_administrador(self, client, auth_headers, base):
        _, cab = _criar(client, auth_headers, [{"planta_id": base["aurora"], "perfil_id": base["perfis"]["ti"]["id"]}])
        for rota in ("perfis", "catalogo", "usuarios"):
            assert client.get(f"{API}/acessos/{rota}", headers=cab).status_code == 403
        corpo = {"nome": "X", "permissoes": base["perfis"]["ti"]["permissoes"]}
        assert client.post(f"{API}/acessos/perfis", headers=cab, json=corpo).status_code == 403
        assert client.put(f"{API}/acessos/perfis/1", headers=cab, json=corpo).status_code == 403

    def test_mudar_o_perfil_muda_quem_usa_e_respeita_a_personalizacao(self, client, auth_headers, base):
        ti = base["perfis"]["ti"]
        comum, cab = _criar(client, auth_headers, [{"planta_id": base["aurora"], "perfil_id": ti["id"]}])
        dif, _ = _criar(client, auth_headers, [{"planta_id": base["aurora"], "perfil_id": ti["id"],
                        "mudancas": {"niveis": {"contratos": 2, "contagens": 1}}}], "lara@example.com")
        assert client.get(f"{API}/contratos", headers=cab).status_code == 200
        novas = {**ti["permissoes"], "niveis": {**ti["permissoes"]["niveis"], "contratos": 0, "contagens": 1}}
        corpo = {"nome": "TI", "descricao": "x", "permissoes": novas}
        previa = client.post(f"{API}/acessos/perfis/{ti['id']}/previa", headers=auth_headers, json=corpo).json()["pessoas"]
        assert {p["usuario_id"]: {a["chave"] for a in p["alteracoes"]} for p in previa} == {
            comum["id"]: {"contratos", "contagens"}, dif["id"]: {"contratos"}}
        assert client.get(f"{API}/contratos", headers=cab).status_code == 200  # prévia não grava
        assert client.put(f"{API}/acessos/perfis/{ti['id']}", headers=auth_headers, json=corpo).status_code == 200
        assert client.get(f"{API}/contratos", headers=cab).status_code == 403
        with TestingSession() as db:
            assert db.scalar(select(LogAuditoria).where(LogAuditoria.acao == "alterar_perfil_acesso")) is not None

    def test_personalizacao_igual_ao_perfil_nao_e_personalizacao(self, client, auth_headers, base):
        ti = base["perfis"]["ti"]
        u, _ = _criar(client, auth_headers, [{"planta_id": base["aurora"], "perfil_id": ti["id"], "mudancas": {
            "niveis": {"ativos": 2, "contratos": 0}, "inventarios": ["ti", "impressora", "smartphone"]}}])
        linha, = client.get(f"{API}/acessos/usuarios", headers=auth_headers).json()[str(u["id"])]
        assert linha["mudancas"] == {"niveis": {"contratos": 0}}

    def test_perfil_do_sistema_ou_em_uso_nao_e_excluido(self, client, auth_headers, base):
        ti = base["perfis"]["ti"]
        assert client.delete(f"{API}/acessos/perfis/{ti['id']}", headers=auth_headers).status_code == 409
        novo = client.post(f"{API}/acessos/perfis", headers=auth_headers,
                           json={"nome": "Estágio", "permissoes": ti["permissoes"]}).json()
        u, _ = _criar(client, auth_headers, [{"planta_id": base["aurora"], "perfil_id": novo["id"]}])
        assert client.delete(f"{API}/acessos/perfis/{novo['id']}", headers=auth_headers).status_code == 409
        client.put(f"{API}/usuarios/{u['id']}", headers=auth_headers,
                   json={"acessos": [{"planta_id": base["aurora"], "perfil_id": ti["id"]}]})
        assert client.delete(f"{API}/acessos/perfis/{novo['id']}", headers=auth_headers).status_code == 204

    @pytest.mark.parametrize("mudanca", [
        {"niveis": {"relatorios": 2}}, {"niveis": {"inexistente": 1}}, {"niveis": {"ativos": -1}},
        {"especiais": {"root": True}}, {"inventarios": []},
    ])
    def test_recusa_permissao_que_nao_existe(self, client, auth_headers, base, mudanca):
        ti = base["perfis"]["ti"]
        corpo = {"nome": "Y", "permissoes": {**ti["permissoes"], **mudanca}}
        assert client.post(f"{API}/acessos/perfis", headers=auth_headers, json=corpo).status_code == 422
        assert client.post(f"{API}/usuarios", headers=auth_headers, json={
            "nome": "Y", "email": "y@example.com", "senha": "senha123",
            "acessos": [{"planta_id": 1, "perfil_id": ti["id"], "mudancas": mudanca}]}).status_code == 422

    def test_nome_repetido(self, client, auth_headers, base):
        for nome in ("ti", "Administrador"):
            r = client.post(f"{API}/acessos/perfis", headers=auth_headers,
                            json={"nome": nome, "permissoes": base["perfis"]["ti"]["permissoes"]})
            assert r.status_code == 409


class TestNivelPorModulo:
    def test_editar_um_modulo_nao_libera_outro(self, client, auth_headers, base):
        with TestingSession.begin() as db:
            toner = Produto(nome="Toner", sku="T-1", dominio="impressora")
            db.add(toner)
            db.flush()
            consumivel = f"{API}/produtos/{toner.id}"
        _, cab = _criar(client, auth_headers, [{"planta_id": base["aurora"], "perfil_id": base["perfis"]["ti"]["id"],
                        "mudancas": {"niveis": {"produtos": 1, "ativos": 3, "mapa": 1, "movimentacoes": 1}}}])
        ficha = f"{API}/ativos/{base['ativos']['MAT']}"
        assert client.get(consumivel, headers=cab).status_code == 200
        assert client.put(consumivel, headers=cab, json={"nome": "Outro"}).status_code == 403
        assert client.delete(consumivel, headers=cab).status_code == 403
        assert client.put(f"{API}/mapas/{base['aurora']}/estado", headers=cab, json={}).status_code == 403
        assert client.post(f"{API}/transferencias", headers=cab, data={
            "ativo_id": base["ativos"]["MAT"], "planta_destino_id": base["boreal"], "motivo": "outro"}).status_code == 403
        assert client.put(ficha, headers=cab, json={"modelo": "E14"}).status_code == 200
        assert client.delete(ficha, headers=cab).status_code == 204

    def test_quadro_so_com_ver_nao_grava(self, client, auth_headers, base):
        _, cab = _criar(client, auth_headers, [{"planta_id": base["aurora"], "perfil_id": base["perfis"]["ti"]["id"],
                        "mudancas": {"niveis": {"kanban": 1}}}])
        assert client.get(f"{API}/kanban", headers=cab).status_code == 200
        assert client.post(f"{API}/kanban/buckets", headers=cab, json={"nome": "A"}).status_code == 403

    def test_historico_e_do_auditor_e_so_da_planta_dele(self, client, auth_headers, base):
        p = base["perfis"]
        _, ti = _criar(client, auth_headers, [{"planta_id": base["boreal"], "perfil_id": p["ti"]["id"]}])
        _, auditor = _criar(client, auth_headers, [{"planta_id": base["boreal"], "perfil_id": p["auditor"]["id"]}],
                            "livia@example.com")
        assert client.put(f"{API}/ativos/{base['ativos']['BOR']}", headers=ti, json={"modelo": "Z"}).status_code == 200
        assert client.get(f"{API}/admin/auditoria", headers=ti).status_code == 403
        r = client.get(f"{API}/admin/auditoria", headers=auditor).json()
        assert {i["usuario_nome"] for i in r["itens"]} == {"Diego Rocha"}
        assert len(client.get(f"{API}/admin/auditoria/filtros", headers=auditor).json()["usuarios"]) == 2
        assert client.get(f"{API}/admin/auditoria/integridade", headers=auditor).status_code == 403

    def test_toda_rota_que_grava_tem_modulo(self):
        """Rota nova com `require_write` sem módulo aceitaria quem edita qualquer outra tela."""
        def exige(dep):
            return any(getattr(d.call, "__qualname__", "").startswith("_requer_acao") or exige(d) for d in dep.dependencies)

        soltas = []
        for grupo in app.routes:
            for ctx in getattr(grupo, "effective_route_contexts", list)():
                rota = ctx.path.removeprefix("/api/v1")
                caminho = rota.replace("{tipo}", "contrato")
                if exige(ctx.dependant) and not modulos_da_rota(rota, caminho):
                    soltas.append(rota)
        assert soltas == []


class TestVariasPlantas:
    def test_cada_planta_com_o_seu_perfil(self, client, auth_headers, base):
        p, at = base["perfis"], base["ativos"]
        _, cab = _criar(client, auth_headers, [
            {"planta_id": base["aurora"], "perfil_id": p["ti"]["id"]},
            {"planta_id": base["horizonte"], "perfil_id": p["consulta"]["id"]}])
        aurora, horizonte = _em(cab, base["aurora"]), _em(cab, base["horizonte"])
        assert client.put(f"{API}/ativos/{at['MAT']}", headers=aurora, json={"modelo": "A"}).status_code == 200
        visto = client.get(f"{API}/ativos/{at['HOR']}", headers=horizonte)
        assert visto.status_code == 200 and visto.json()["valor"] == 5000
        assert client.get(f"{API}/ativos/{at['HOR']}/ficha", headers=horizonte).status_code == 200
        assert client.put(f"{API}/ativos/{at['HOR']}", headers=horizonte, json={"modelo": "B"}).status_code == 403
        assert client.get(f"{API}/ativos/{at['MAT']}", headers=horizonte).status_code == 404
        assert client.get(f"{API}/ativos", headers=_em(cab, base["boreal"])).status_code == 403
        assert client.get(f"{API}/ativos", headers={**cab, "X-Planta-Id": "todas"}).json()["total"] == 1
        minhas = client.get(f"{API}/acessos/me", headers=cab).json()["plantas"]
        assert [(x["nome"], x["perfil"], x["pode_escrever"]) for x in minhas] == [
            ("Aurora", "TI", True), ("Horizonte", "Consulta", False)]
        assert len(client.get(f"{API}/plantas/minhas", headers=cab).json()) == 2

    def test_cadastra_na_planta_escolhida(self, client, auth_headers, base):
        ti = base["perfis"]["ti"]["id"]
        _, cab = _criar(client, auth_headers, [{"planta_id": base["aurora"], "perfil_id": ti},
                                               {"planta_id": base["horizonte"], "perfil_id": ti}])
        r = client.post(f"{API}/ativos", headers=_em(cab, base["horizonte"]),
                        json={"dominio": "ti", "patrimonio": "NB-9", "numero_serie": "SN-9"})
        assert r.status_code == 201, r.text
        with TestingSession() as db:
            assert db.get(Ativo, r.json()["id"]).planta_id == base["horizonte"]
            assert db.scalar(select(Usuario.planta_id).where(Usuario.email == "diego@example.com")) == base["aurora"]

    def test_combinacoes_recusadas(self, client, auth_headers, base):
        ti = base["perfis"]["ti"]["id"]
        for acessos in ([], [{"planta_id": 1, "perfil_id": ti}] * 2, [{"planta_id": 1, "perfil_id": 999}],
                        [{"planta_id": 999, "perfil_id": ti}],
                        [{"planta_id": None, "perfil_id": ti}, {"planta_id": 1, "perfil_id": ti}]):
            r = client.post(f"{API}/usuarios", headers=auth_headers, json={
                "nome": "Z", "email": "z@example.com", "senha": "senha123", "acessos": acessos})
            assert r.status_code == 422, acessos

    def test_vira_administrador_e_volta(self, client, auth_headers, base):
        ti = base["perfis"]["ti"]["id"]
        u, cab = _criar(client, auth_headers, [{"planta_id": base["aurora"], "perfil_id": ti}])
        rota = f"{API}/usuarios/{u['id']}"
        assert client.put(rota, headers=auth_headers, json={"papel": "admin", "planta_id": None}).json()["papel"] == "admin"
        assert client.get(f"{API}/admin/plantas", headers=cab).status_code == 200
        r = client.put(rota, headers=auth_headers, json={"acessos": [{"planta_id": base["boreal"], "perfil_id": ti}]})
        assert (r.json()["papel"], r.json()["planta_id"]) == ("ti", base["boreal"])
        assert client.get(f"{API}/admin/plantas", headers=cab).status_code == 403

    def test_formato_anterior_continua_aceito(self, client, auth_headers, base):
        ti = base["perfis"]["ti"]["id"]
        u, _ = _criar(client, auth_headers, [{"planta_id": base["aurora"], "perfil_id": ti,
                                              "mudancas": {"niveis": {"contratos": 0}}}])
        client.put(f"{API}/usuarios/{u['id']}", headers=auth_headers, json={"planta_id": base["boreal"]})
        linha, = client.get(f"{API}/acessos/usuarios", headers=auth_headers).json()[str(u["id"])]
        assert (linha["planta_id"], linha["mudancas"]) == (base["boreal"], {"niveis": {"contratos": 0}})

    def test_planta_satelite_nao_libera_nada(self, client, auth_headers, base):
        _, cab = _criar(client, auth_headers, [{"planta_id": base["aurora"], "perfil_id": base["perfis"]["ti"]["id"]}])
        assert client.get(f"{API}/ativos/{base['ativos']['HOR']}", headers=_em(cab, base["horizonte"])).status_code == 404


class TestConversao:
    def _conta(self, db, nome, papel="ti", planta=1, **perm):
        u = Usuario(nome=nome, email=f"{nome}@example.com", senha_hash="x", papel=papel, ativo=True, planta_id=planta,
                    permissoes=perm or None)
        db.add(u)
        db.flush()
        return u

    def test_ninguem_ganha_nem_perde(self, client, base):
        """Cada módulo, antes e depois, para todos os papéis e personalizações."""
        combinacoes = [
            (papel, planta, perm)
            for papel in ("ti", "leitor", "auditor") for planta in (1, None)
            for perm in ({}, {"modulos": ["ativos", "kanban"], "inventarios": ["ti"], "pode_escrever": False},
                         {"modulos": list(MODULOS), "inventarios": ["impressora"], "pode_escrever": True, "pode_excluir": True,
                          "pode_acoes_agente": True, "permissoes_extra": ["licencas.ver_chave"]},
                         {"modulos": [], "pode_escrever": True})
        ]
        with TestingSession.begin() as db:
            contas = [self._conta(db, f"c{i}", papel, planta, **perm) for i, (papel, planta, perm) in enumerate(combinacoes)]
            antes = {u.id: permissoes_antigas(u) for u in contas}
            papeis = {u.id: (u.papel, u.planta_id) for u in contas}
            assert converter_todos(db) == len(contas)
            assert converter_todos(db) == 0
        with TestingSession() as db:
            for id_, velho in antes.items():
                u = db.get(Usuario, id_)
                novo = permissoes_efetivas(u)
                assert u.acessos and (u.papel, u.planta_id) == papeis[id_]
                for chave in ("niveis", "pode_acoes_agente", "permissoes_extra", "so_departamento", "assistente"):
                    assert novo[chave] == velho[chave], (id_, chave)
                assert sorted(novo["inventarios"]) == sorted(velho["inventarios"])
                assert set(novo["modulos"]) == set(velho["modulos"])

    def test_padrao_de_ti_nao_vira_personalizado(self, client, base):
        with TestingSession.begin() as db:
            u = self._conta(db, "ana")
            converter_todos(db)
            assert u.acessos[0].mudancas == {}

    def test_exclusao_sem_edicao_nao_ganha_edicao(self, client, base):
        with TestingSession.begin() as db:
            u = self._conta(db, "ex", modulos=["ativos"], pode_escrever=False, pode_excluir=True)
            converter_todos(db)
            assert permissoes_efetivas(u)["niveis"]["ativos"] == 1

    def test_grupos_viram_planta_com_dados_basicos(self, client, base):
        regras = [{"planta_id": base["boreal"], "modulo": "ativos", "acoes": ["ler"]},
                  {"planta_id": base["boreal"], "modulo": "painel_gestor", "acoes": ["ler"]},
                  {"planta_id": 1, "modulo": "contratos", "acoes": ["ler"], "efeito": "bloquear"}]
        with TestingSession.begin() as db:
            a, b = self._conta(db, "a"), self._conta(db, "b")
            grupo = GrupoAcesso(nome="Apoio Boreal", regras=regras)
            db.add(grupo)
            db.flush()
            db.add_all([UsuarioGrupoAcesso(usuario_id=u.id, grupo_id=grupo.id) for u in (a, b)])
            db.add(AjusteAcessoUsuario(usuario_id=b.id, ajustes=[
                {"planta_id": base["boreal"], "modulo": "ativos", "acao": "editar", "efeito": "permitir"}]))
            db.flush()
            converter_todos(db)
            cab = {"Authorization": f"Bearer {create_access_token(a.id, 'ti')}"}
            cab_b = {"Authorization": f"Bearer {create_access_token(b.id, 'ti')}"}
            assert db.scalar(select(PerfilAcesso.id).where(PerfilAcesso.nome == "Apoio Boreal")) is not None
            assert len(db.scalars(select(AcessoUsuario).where(AcessoUsuario.usuario_id == a.id)).all()) == 2
        ficha, boreal = f"{API}/ativos/{base['ativos']['BOR']}", _em(cab, base["boreal"])
        r = client.get(ficha, headers=boreal)
        assert r.status_code == 200 and r.json()["valor"] is None
        assert client.put(ficha, headers=boreal, json={"modelo": "X"}).status_code == 403
        for rota in ("/ficha", "/termos", "/historico"):
            assert client.get(ficha + rota, headers=boreal).status_code == 403
        assert client.get(f"{API}/busca", headers=boreal, params={"q": "NB"}).status_code == 403
        assert client.get(f"{API}/painel-gestor", headers=boreal).status_code == 200
        assert client.put(ficha, headers=_em(cab_b, base["boreal"]), json={"modelo": "X"}).status_code == 200
        assert client.put(ficha, headers=_em(cab_b, base["boreal"]), json={"valor": 1}).status_code == 403
        assert client.get(f"{API}/contratos", headers=cab).status_code == 403
        assert client.put(f"{API}/ativos/{base['ativos']['MAT']}", headers=cab, json={"valor": 9}).status_code == 200


def test_niveis_padrao_respeitam_o_maximo():
    for *_, permissoes in PERFIS_PADRAO.values():
        assert all(n <= NIVEL_MAXIMO[m] for m, n in permissoes["niveis"].items())
