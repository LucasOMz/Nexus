"""Funcionários copiados do AD, com um AD simulado na memória."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from ldap3 import MOCK_SYNC, OFFLINE_AD_2012_R2, Connection, Server

from app.core.security import create_access_token
from app.models.core import Ativo, LogAuditoria, Movimentacao, Planta, Usuario
from app.models.funcionario import Funcionario, OuFuncionarios, SincronizacaoFuncionarios
from app.routers import funcionarios as rotas
from app.services import avisos, funcionarios_ad, ldap_service
from tests.conftest import TestingSession
from tests.test_ad_acesso import ad_ligado  # noqa: F401

API = "/api/v1/admin/funcionarios"
RAIZ = "DC=empresa,DC=local"
OU_A, OU_B, TRASH = f"OU=Usuarios,OU=Aurora,{RAIZ}", f"OU=Usuarios,OU=Boreal,{RAIZ}", f"OU=Trash,{RAIZ}"


class AD:
    """Pessoas guardadas por OU; monta uma conexão ldap3 de mentira a cada leitura."""

    def __init__(self):
        self.pessoas: dict[str, dict] = {}
        self.ous = {OU_A, OU_B, TRASH, f"OU=Aurora,{RAIZ}", f"OU=Boreal,{RAIZ}"}
        self.fora = False

    def por(self, login, ou, nome=None, **extra):
        antes = self.pessoas.get(login, {"guid": uuid.uuid4()})
        self.pessoas[login] = {**antes, "ou": ou, "nome": nome if nome is not None else antes.get("nome"), **extra}

    def tirar(self, login):
        del self.pessoas[login]

    def conectar(self, _cfg):
        if self.fora:
            raise OSError("sem rota")
        conn = Connection(Server("falso", get_info=OFFLINE_AD_2012_R2), client_strategy=MOCK_SYNC)
        for ou in self.ous:
            conn.strategy.add_entry(ou, {"objectClass": "organizationalUnit", "ou": ou[3:].split(",")[0]})
        for login, p in self.pessoas.items():
            atributos = {"objectClass": ["person", "user"], "objectCategory": "person", "sAMAccountName": login,
                         "objectGUID": p["guid"].bytes_le, "displayName": p["nome"], "employeeID": p.get("matricula"),
                         "mail": p.get("email"), "department": p.get("departamento")}
            conn.strategy.add_entry(f"CN={login},{p['ou']}", {k: v for k, v in atributos.items() if v})
        return conn


@pytest.fixture
def ad(monkeypatch):
    falso = AD()
    monkeypatch.setattr(ldap_service, "_conectar", falso.conectar)

    class NaHora:
        """A sincronização roda na própria requisição."""

        def __init__(self, target, args=(), **_):
            self.rodar = lambda: target(*args)

        def start(self):
            self.rodar()

    monkeypatch.setattr(rotas, "SessionLocal", TestingSession)
    monkeypatch.setattr(rotas, "threading", SimpleNamespace(Thread=NaHora))
    return falso


@pytest.fixture
def pronto(client, ad_ligado, ad):  # noqa: F811
    """Duas plantas com OU, a de desligados e três pessoas já lidas."""
    with TestingSession.begin() as db:
        db.add(Planta(nome="Boreal", sigla="BOR", ativa=True))
    ad.por("bruno.costa", OU_A, "Bruno Costa", matricula="204655", email="bruno@empresa.com", departamento="Engenharia")
    ad.por("julia.santos", OU_A, "Júlia Santos", matricula="204790")
    ad.por("diego.rocha", OU_B, "Diego Rocha", matricula="301122")
    for caminho, tipo, planta in ((OU_A, "ativos", 1), (OU_B, "ativos", 2), (TRASH, "desligados", None)):
        r = client.post(f"{API}/ous", json={"caminho": caminho, "tipo": tipo, "planta_id": planta}, headers=ad_ligado)
        assert r.status_code == 201, r.text
    sincronizar(client, ad_ligado)
    return SimpleNamespace(client=client, h=ad_ligado, ad=ad)


def sincronizar(client, headers):
    assert client.post(f"{API}/sincronizar", headers=headers).status_code == 202
    return client.get(f"{API}/sincronizacao", headers=headers).json()


def listar(p, **filtros):
    return p.client.get(API, params=filtros, headers=p.h).json()


def pessoa(p, busca):
    itens = listar(p, busca=busca)["itens"]
    assert len(itens) == 1, itens
    return itens[0]


def dar_equipamento(login, patrimonio="NB-0001", planta_id=1, dominio="ti", **conta):
    with TestingSession.begin() as db:
        u = Usuario(nome=login, email=conta.get("email", f"{login}@conta.local"), senha_hash="x", papel="leitor", ativo=False,
                    login_ad=conta.get("login_ad", login), origem="ad", planta_id=planta_id)
        a = Ativo(patrimonio=patrimonio, numero_serie=patrimonio, dominio=dominio, status="em_uso", planta_id=planta_id)
        db.add_all([u, a])
        db.flush()
        db.add(Movimentacao(tipo="atribuicao", ativo_id=a.id, destino_usuario_id=u.id, usuario_id=1))
        return a.id


# ---------------------------------------------------------------------------
# Leitura e lista
# ---------------------------------------------------------------------------
def test_primeira_leitura_traz_planta_login_e_matricula(pronto):
    p = pessoa(pronto, "bruno")
    assert (p["login"], p["matricula"], p["email"], p["departamento"], p["planta"], p["situacao"]) == (
        "bruno.costa", "204655", "bruno@empresa.com", "Engenharia", "Matriz", "ativo")
    assert pessoa(pronto, "diego")["planta"] == "Boreal"
    painel = pronto.client.get(f"{API}/sincronizacao", headers=pronto.h).json()
    assert (painel["novos"], painel["atualizados"], painel["desligados"], painel["erro"]) == (3, 0, 0, None)
    assert [(o["pessoas"], o["situacao"]) for o in painel["ous"]] == [(2, "ok"), (1, "ok"), (0, "ok")]


def test_entrar_na_lista_nao_cria_conta_no_nexus(pronto):
    with TestingSession() as db:
        assert db.query(Usuario).count() == 1


def test_busca_sem_acento_por_login_matricula_e_filtros(pronto):
    for termo in ("julia santos", "JÚLIA", "204790", "julia.santos"):
        assert pessoa(pronto, termo)["nome"] == "Júlia Santos"
    assert listar(pronto, busca="%")["total"] == 0
    assert listar(pronto, planta_id=2)["total"] == 1
    r = listar(pronto, limite=2, inicio=2)
    assert (len(r["itens"]), r["total"], r["geral"]) == (1, 3, 3)


def test_segunda_leitura_igual_nao_muda_nada(pronto):
    r = sincronizar(pronto.client, pronto.h)
    assert (r["novos"], r["atualizados"], r["desligados"], r["nao_encontrados"]) == (0, 0, 0, 0)


def test_troca_de_nome_login_e_planta_continua_a_mesma_pessoa(pronto):
    antes = pessoa(pronto, "204790")
    dados = pronto.ad.pessoas.pop("julia.santos")
    pronto.ad.pessoas["julia.lima"] = {**dados, "nome": "Júlia Lima", "ou": OU_B}
    r = sincronizar(pronto.client, pronto.h)
    depois = pessoa(pronto, "204790")
    assert (r["novos"], r["atualizados"], r["nao_encontrados"]) == (0, 1, 0)
    assert depois["id"] == antes["id"] and (depois["nome"], depois["login"], depois["planta"]) == ("Júlia Lima", "julia.lima", "Boreal")


def test_conta_sem_nome_completo_fica_de_fora(pronto):
    pronto.ad.por("svc.backup", OU_A, "backup")
    pronto.ad.por("svc.vazio", OU_A)
    pronto.ad.por("so.matricula", OU_A, matricula="999")
    sincronizar(pronto.client, pronto.h)
    assert listar(pronto, busca="svc")["total"] == 0
    assert pessoa(pronto, "999")["nome"] == "so.matricula"


def test_mais_de_uma_pagina_do_ad(pronto, monkeypatch):
    monkeypatch.setattr(ldap_service, "_PAGINA", 7)
    for n in range(40):
        pronto.ad.por(f"pessoa.{n}", OU_A, f"Pessoa Numero{n}")
    sincronizar(pronto.client, pronto.h)
    assert listar(pronto, planta_id=1)["total"] == 42


# ---------------------------------------------------------------------------
# Quem saiu
# ---------------------------------------------------------------------------
def test_foi_para_a_ou_de_desligados_e_voltou(pronto):
    pronto.ad.por("bruno.costa", TRASH, departamento=None, email=None)
    r = sincronizar(pronto.client, pronto.h)
    p = pessoa(pronto, "bruno")
    assert r["desligados"] == 1
    # A planta e os dados que o AD apagou continuam valendo.
    assert (p["situacao"], p["planta"], p["departamento"]) == ("desligado", "Matriz", "Engenharia") and p["situacao_em"]
    pronto.ad.por("bruno.costa", OU_B)
    sincronizar(pronto.client, pronto.h)
    assert (pessoa(pronto, "bruno")["situacao"], pessoa(pronto, "bruno")["planta"]) == ("ativo", "Boreal")


def test_ja_estava_desligada_entra_sem_planta_e_sem_data(pronto):
    pronto.ad.por("otavio.pires", TRASH, "Otávio Pires")
    r = sincronizar(pronto.client, pronto.h)
    p = pessoa(pronto, "otavio")
    assert (p["situacao"], p["planta"], p["situacao_em"], r["desligados"]) == ("desligado", None, None, 0)


def test_sumiu_do_ad_fica_como_nao_encontrada(pronto):
    pronto.ad.tirar("julia.santos")
    r = sincronizar(pronto.client, pronto.h)
    assert r["nao_encontrados"] == 1 and pessoa(pronto, "julia")["situacao"] == "nao_encontrado"


# ---------------------------------------------------------------------------
# Travas
# ---------------------------------------------------------------------------
def test_ou_vazia_nao_muda_ninguem_e_avisa(pronto):
    pronto.ad.tirar("diego.rocha")
    pronto.ad.tirar("julia.santos")
    r = sincronizar(pronto.client, pronto.h)
    assert (r["ous"][1]["situacao"], r["ous"][1]["pessoas"], r["ous"][1]["pessoas_lidas"]) == ("vazia", 1, 0)
    assert pessoa(pronto, "diego")["situacao"] == "ativo"
    # A outra planta continua sendo conferida normalmente.
    assert pessoa(pronto, "julia")["situacao"] == "nao_encontrado"
    with TestingSession() as db:
        fatos = [f for f in avisos.atuais(db, db.get(Usuario, 1)) if f["tipo"] == "funcionario"]
    assert [f["detalhe"] for f in fatos] == [OU_B]
    # Era de verdade: aceitar aplica.
    assert pronto.client.post(f"{API}/ous/2/aceitar", headers=pronto.h).status_code == 202
    assert pessoa(pronto, "diego")["situacao"] == "nao_encontrado"


def test_ou_que_encolheu_muito_fica_retida(pronto):
    for n in range(20):
        pronto.ad.por(f"pessoa.{n}", OU_A, f"Pessoa Numero{n}")
    sincronizar(pronto.client, pronto.h)
    for n in range(12):
        pronto.ad.tirar(f"pessoa.{n}")
    r = sincronizar(pronto.client, pronto.h)
    assert (r["ous"][0]["situacao"], r["ous"][0]["pessoas"], r["ous"][0]["pessoas_lidas"]) == ("encolheu", 22, 10)
    assert listar(pronto, situacao="nao_encontrado")["total"] == 0


def test_ad_fora_do_ar_nao_muda_nada_e_registra_o_erro(pronto):
    pronto.ad.fora = True
    r = sincronizar(pronto.client, pronto.h)
    assert "Não foi possível conectar" in r["erro"] and not r["rodando"] and r["sucesso_em"]
    assert listar(pronto, situacao="ativo")["total"] == 3


def test_ou_apagada_no_ad_nao_marca_ninguem(pronto):
    pronto.ad.ous.discard(OU_B)
    pronto.ad.tirar("diego.rocha")
    pronto.ad.tirar("julia.santos")
    r = sincronizar(pronto.client, pronto.h)
    assert r["ous"][1]["situacao"] == "erro" and r["ous"][1]["mensagem"]
    # Sem ler todas as OUs não dá para dizer que alguém sumiu.
    assert listar(pronto, situacao="nao_encontrado")["total"] == 0


def test_ou_de_desligados_dentro_da_planta(pronto):
    dentro = f"OU=Desligados,{OU_A}"
    pronto.ad.ous.add(dentro)
    r = pronto.client.post(f"{API}/ous", json={"caminho": dentro, "tipo": "desligados"}, headers=pronto.h)
    assert r.status_code == 201
    pronto.ad.por("julia.santos", dentro)
    r = sincronizar(pronto.client, pronto.h)
    assert pessoa(pronto, "julia")["situacao"] == "desligado" and r["ous"][0]["pessoas"] == 1


def test_uma_sincronizacao_por_vez(pronto):
    with TestingSession() as db:
        assert funcionarios_ad.iniciar(db)
        assert not funcionarios_ad.iniciar(db)
    assert pronto.client.post(f"{API}/sincronizar", headers=pronto.h).status_code == 409
    assert pronto.client.delete(f"{API}/ous/1", headers=pronto.h).status_code == 409
    # Processo que morreu no meio não prende para sempre.
    with TestingSession.begin() as db:
        db.get(SincronizacaoFuncionarios, 1).rodando_desde = datetime.now(timezone.utc) - timedelta(hours=1)
    assert sincronizar(pronto.client, pronto.h)["erro"] is None


# ---------------------------------------------------------------------------
# Equipamentos e avisos
# ---------------------------------------------------------------------------
def test_equipamento_no_nome_e_aviso_de_quem_saiu(pronto):
    dar_equipamento("Bruno.Costa")
    assert [e["patrimonio"] for e in pessoa(pronto, "bruno")["equipamentos"]] == ["NB-0001"]
    pronto.ad.por("bruno.costa", TRASH)
    r = sincronizar(pronto.client, pronto.h)
    assert r["com_equipamento"] == 1
    assert [p["nome"] for p in listar(pronto, situacao="pendente")["itens"]] == ["Bruno Costa"]
    with TestingSession() as db:
        fatos = [f for f in avisos.atuais(db, db.get(Usuario, 1)) if f["tipo"] == "funcionario"]
    assert [(f["titulo"], f["detalhe"]) for f in fatos] == [("Falta recolher o equipamento de Bruno Costa", "NB-0001")]
    # Devolvido: some do aviso.
    with TestingSession.begin() as db:
        a = db.query(Ativo).one()
        a.status = "estoque"
        db.add(Movimentacao(tipo="devolucao", ativo_id=a.id, usuario_id=1))
    assert listar(pronto, situacao="pendente")["total"] == 0


def test_login_com_dominio_e_conta_so_com_email(pronto):
    dar_equipamento("a", "NB-1", login_ad="EMPRESA\\bruno.costa")
    dar_equipamento("b", "NB-2", login_ad=None, email="BRUNO@empresa.com")
    assert [e["patrimonio"] for e in pessoa(pronto, "bruno")["equipamentos"]] == ["NB-1", "NB-2"]


def test_login_reaproveitado_e_da_pessoa_ativa(pronto):
    dar_equipamento("bruno.costa")
    velho = pronto.ad.pessoas.pop("bruno.costa")
    pronto.ad.por("bruno.costa", OU_A, "Bruno Costa Novo")
    sincronizar(pronto.client, pronto.h)
    assert velho["guid"] != pronto.ad.pessoas["bruno.costa"]["guid"]
    itens = {p["situacao"]: len(p["equipamentos"]) for p in listar(pronto, busca="bruno")["itens"]}
    assert itens == {"nao_encontrado": 0, "ativo": 1}
    assert listar(pronto, situacao="pendente")["total"] == 0


def test_tecnico_e_avisado_so_da_planta_e_do_inventario_dele(pronto):
    dar_equipamento("bruno.costa")
    dar_equipamento("diego.rocha", "IMP-1", planta_id=2, dominio="impressora")
    pronto.ad.por("bruno.costa", TRASH)
    pronto.ad.por("diego.rocha", TRASH)
    # As duas OUs não podem ficar vazias, senão a trava segura.
    pronto.ad.por("outra.pessoa", OU_B, "Outra Pessoa")
    sincronizar(pronto.client, pronto.h)
    with TestingSession.begin() as db:
        db.add(Usuario(id=90, nome="TI", email="ti@teste.com", senha_hash="x", papel="ti", ativo=True, planta_id=1))
        db.add(Usuario(id=91, nome="Leitor", email="leitor@teste.com", senha_hash="x", papel="leitor", ativo=True, planta_id=1))
    with TestingSession() as db:
        do_ti = [f for f in avisos.atuais(db, db.get(Usuario, 90)) if f["tipo"] == "funcionario"]
        assert [f["titulo"] for f in do_ti] == ["Falta recolher o equipamento de Bruno Costa"]
        assert do_ti[0]["rota"].startswith("#/ativos?id=")
        assert not [f for f in avisos.atuais(db, db.get(Usuario, 91)) if f["tipo"] == "funcionario"]


# ---------------------------------------------------------------------------
# Configuração
# ---------------------------------------------------------------------------
def test_testar_mostra_exemplos_sem_gravar(pronto):
    pronto.ad.por("svc.backup", OU_B, "backup")
    pronto.ad.por("lara.nunes", OU_B, "Lara Nunes")
    r = pronto.client.post(f"{API}/ous/testar", json={"caminho": OU_B.lower()}, headers=pronto.h).json()
    assert (r["ok"], r["pessoas"], r["fora"], r["sem_matricula"], r["exemplos"]) == (True, 2, 1, 1, ["Diego Rocha", "Lara Nunes"])
    assert listar(pronto)["geral"] == 3
    r = pronto.client.post(f"{API}/ous/testar", json={"caminho": f"OU=Nada,{RAIZ}"}, headers=pronto.h).json()
    assert r["ok"] is False and r["mensagem"]


def test_procurar_lista_as_ous(pronto):
    r = pronto.client.get(f"{API}/ous/procurar", headers=pronto.h).json()
    assert {OU_A, OU_B, TRASH} <= set(r["ous"])


@pytest.mark.parametrize("corpo, codigo", [
    ({"caminho": "qualquer coisa", "tipo": "desligados"}, 422),
    ({"caminho": f"OU=Outra,{RAIZ}", "tipo": "ativos"}, 422),
    ({"caminho": f"OU=Outra,{RAIZ}", "tipo": "ativos", "planta_id": 99}, 404),
    ({"caminho": f"ou=usuarios, ou=aurora, {RAIZ.lower()}", "tipo": "ativos", "planta_id": 1}, 409),
])
def test_ou_invalida_ou_repetida(pronto, corpo, codigo):
    r = pronto.client.post(f"{API}/ous", json=corpo, headers=pronto.h)
    assert r.status_code == codigo and isinstance(r.json()["detail"], str)


def test_editar_e_excluir_ou_com_auditoria(pronto):
    r = pronto.client.put(f"{API}/ous/2", json={"caminho": OU_B, "tipo": "ativos", "planta_id": 1}, headers=pronto.h)
    assert r.status_code == 200
    sincronizar(pronto.client, pronto.h)
    assert pessoa(pronto, "diego")["planta"] == "Matriz"
    assert pronto.client.delete(f"{API}/ous/2", headers=pronto.h).status_code == 200
    assert pessoa(pronto, "diego")["situacao"] == "ativo"
    sincronizar(pronto.client, pronto.h)
    assert pessoa(pronto, "diego")["situacao"] == "nao_encontrado"
    with TestingSession() as db:
        feitas = {(a.acao, a.entidade) for a in db.query(LogAuditoria)}
        assert db.query(OuFuncionarios).count() == 2 and db.query(Funcionario).count() == 3
    assert {("criar", "ou_funcionarios"), ("editar", "ou_funcionarios"), ("excluir", "ou_funcionarios"),
            ("sincronizar", "funcionario")} <= feitas


def test_planta_usada_por_uma_ou_nao_e_excluida(pronto):
    r = pronto.client.delete("/api/v1/admin/plantas/2", headers=pronto.h)
    assert r.status_code == 409 and "Funcionários" in r.json()["detail"]
    pronto.client.delete(f"{API}/ous/2", headers=pronto.h)
    assert pronto.client.delete("/api/v1/admin/plantas/2", headers=pronto.h).status_code == 204
    assert pessoa(pronto, "diego")["planta"] is None


def test_so_o_administrador_acessa(pronto):
    with TestingSession.begin() as db:
        db.add(Usuario(id=90, nome="TI", email="ti@teste.com", senha_hash="x", papel="ti", ativo=True, planta_id=1))
    h = {"Authorization": "Bearer " + create_access_token(90, "ti")}
    for metodo, rota in (("get", ""), ("get", "/sincronizacao"), ("post", "/sincronizar"), ("get", "/ous/procurar"), ("delete", "/ous/1")):
        assert getattr(pronto.client, metodo)(API + rota, headers=h).status_code == 403


def test_sem_ad_configurado_explica(client, auth_headers):
    r = client.post(f"{API}/ous/testar", json={"caminho": OU_A}, headers=auth_headers)
    assert r.status_code == 409 and "Autenticação" in r.json()["detail"]
    assert client.post(f"{API}/sincronizar", headers=auth_headers).status_code == 409


# ---------------------------------------------------------------------------
# Horário
# ---------------------------------------------------------------------------
def _sp(dia, hora):
    return datetime(2026, 12, dia, hora, 5, tzinfo=funcionarios_ad.FUSO).astimezone(timezone.utc)


def _estado(**campos):
    return SincronizacaoFuncionarios(**{"frequencia": "diaria", "hora": "03:00", "agendada_desde": _sp(21, 10), **campos})


def test_roda_uma_vez_por_dia_no_horario():
    na_hora = funcionarios_ad.na_hora
    # 21/12/2026 é segunda. Configurado às 10h: o das 3h de hoje já passou.
    assert not na_hora(_estado(), _sp(21, 11))
    assert not na_hora(_estado(), _sp(22, 2))
    assert na_hora(_estado(), _sp(22, 3))
    assert not na_hora(_estado(tentativa_em=_sp(22, 3)), _sp(22, 9))
    # Servidor desligado às 3h: roda quando voltar.
    assert na_hora(_estado(tentativa_em=_sp(22, 3)), _sp(23, 8))
    # Falhou: tenta de novo depois de uma hora.
    assert not na_hora(_estado(tentativa_em=_sp(22, 3), erro="x"), _sp(22, 3))
    assert na_hora(_estado(tentativa_em=_sp(22, 3), erro="x"), _sp(22, 4))


def test_dias_uteis_e_manual():
    # 26/12 é sábado.
    assert not funcionarios_ad.na_hora(_estado(frequencia="uteis", tentativa_em=_sp(25, 3)), _sp(26, 4))
    assert funcionarios_ad.proxima(_estado(frequencia="uteis"), _sp(26, 4)).astimezone(funcionarios_ad.FUSO).day == 28
    assert not funcionarios_ad.na_hora(_estado(frequencia="manual"), _sp(26, 4))
    assert funcionarios_ad.proxima(_estado(frequencia="manual"), _sp(26, 4)) is None


def test_agendador_dispara_e_horario_e_validado(pronto, monkeypatch):
    r = pronto.client.put(f"{API}/sincronizacao", json={"frequencia": "diaria", "hora": "25:00"}, headers=pronto.h)
    assert r.status_code == 422
    r = pronto.client.put(f"{API}/sincronizacao", json={"frequencia": "diaria", "hora": "04:30"}, headers=pronto.h)
    assert r.json()["proxima"]
    pronto.ad.por("nova.pessoa", OU_A, "Nova Pessoa")
    with TestingSession() as db:
        assert funcionarios_ad.verificar(db) is False
        amanha = datetime.now(timezone.utc) + timedelta(days=1)
        monkeypatch.setattr(funcionarios_ad, "agora", lambda: amanha)
        assert funcionarios_ad.verificar(db) is True
        assert funcionarios_ad.verificar(db) is False
    assert pessoa(pronto, "nova")["situacao"] == "ativo"
