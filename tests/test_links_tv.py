"""Link de convidado do modo TV: só olha, só o que o dono escolheu, e para quando ele perde o acesso."""
import json
from datetime import timedelta

import pytest

from app.models.core import ConfiguracaoSistema, LogAuditoria, Planta, Usuario
from app.models.link_tv import LinkTV
from app.routers import links_tv as rotas
from app.services import links_tv, paginas_tv
from tests.conftest import TestingSession
from tests.test_painel_gestor import token_usuario
from tests.test_tela_inicial import bloco, guardar, parque, tela  # noqa: F401 — `parque` é fixture

LINKS, CONVIDADO = "/api/v1/tv/links", "/api/v1/tv/convidado"
ZABBIX = "https://zabbix.exemplo.com/painel"


@pytest.fixture(autouse=True)
def sem_limite(monkeypatch):
    for limite in (rotas._ERROS, rotas._PEDIDOS):
        monkeypatch.setattr(limite, "_hits", type(limite._hits)(limite._hits.default_factory))


def criar(client, headers, **extra):
    r = client.post(LINKS, json={"nome": "Recepção", **extra}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["links"][-1]


def assistir(client, codigo, **headers):
    return client.get(CONVIDADO, headers={"X-Nexus-Link": codigo, **headers})


def test_convidado_ve_as_telas_do_dono_sem_login(client, auth_headers, parque):  # noqa: F811
    guardar(client, auth_headers, tela(bloco("equipamentos"), bloco("atalhos", atalhos=["scanner"]), nome="Parque"), tela(bloco("recado", texto="Só minha"), id="t2"))
    link = criar(client, auth_headers, telas=["inicio"])
    r = assistir(client, link["codigo"])
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    d = r.json()
    assert d["nome"] == "Recepção" and [t["nome"] for t in d["telas"]] == ["Parque"] and [i["id"] for i in d["tv"]["telas"]] == ["inicio"]
    assert "Só minha" not in r.text, "a tela que não foi escolhida não vai"
    assert [b["tipo"] for b in d["telas"][0]["blocos"]] == ["equipamentos"], "atalho não serve para quem está de fora"
    assert d["telas"][0]["dados"]["equipamentos"]["total"] == 6
    # O que o dono muda aparece no mesmo link.
    guardar(client, auth_headers, tela(bloco("recado", texto="Nova"), nome="Parque"))
    assert assistir(client, link["codigo"]).json()["telas"][0]["blocos"][0]["opcoes"]["texto"] == "Nova"


def test_o_codigo_nao_serve_para_mais_nada(client, auth_headers):
    codigo = criar(client, auth_headers)["codigo"]
    for headers in ({"X-Nexus-Link": codigo}, {"Authorization": f"Bearer {codigo}"}):
        for metodo, rota in (("GET", LINKS), ("GET", "/api/v1/ativos"), ("GET", "/api/v1/inicio/tela"), ("POST", "/api/v1/inicio/tela/dados"),
                             ("GET", "/api/v1/tv/admin/links"), ("POST", "/api/v1/tv/paginas/abrir"), ("GET", "/api/v1/auth/me")):
            assert client.request(metodo, rota, headers=headers, json={} if metodo == "POST" else None).status_code == 401, rota
    assert client.post(CONVIDADO, headers={"X-Nexus-Link": codigo}).status_code == 405, "o convidado só lê"
    assert client.get(f"{CONVIDADO}?codigo={codigo}").status_code == 404, "no endereço o código não vale"
    with TestingSession() as db:
        link = db.query(LinkTV).one()
        assert codigo not in f"{link.codigo_hash}{link.codigo_cifrado}"
        assert codigo not in json.dumps([x.diff for x in db.query(LogAuditoria)])


def _linhas(d):
    return d["telas"][0]["dados"]


def test_nomes_e_valores_nem_saem_do_servidor(client, auth_headers, parque):  # noqa: F811
    por_pessoa = {"assunto": "emprestimos", "separar": ["pessoa"], "condicoes": [{"campo": "pessoa", "operador": "igual", "valores": ["Ana"]}]}
    soma = {"assunto": "equipamentos", "calculo": "somar", "medida": "valor", "separar": ["situacao"], "meta": 987}
    blocos = [bloco("emprestimos"), bloco("valor"), bloco("contratos"), bloco("gestao"), bloco("linhas", formato="tabela"), bloco("impressoras"),
              {**bloco("montado", montagem=por_pessoa, formato="barras"), "id": "m1"}, {**bloco("montado", montagem=soma, formato="barras"), "id": "m2"},
              {**bloco("montado", montagem={"assunto": "equipamentos", "colunas": ["valor"]}, formato="tabela"), "id": "m3"},
              {**bloco("montado", montagem={"assunto": "equipamentos", "separar": ["valor"]}, formato="barras"), "id": "m4"},
              bloco("numeros", numeros=[{"montagem": {**soma, "separar": []}}, {"montagem": {"assunto": "equipamentos"}}])]
    r = guardar(client, auth_headers, tela(*blocos))
    assert r.status_code == 200, r.text[:600]
    fechado = assistir(client, criar(client, auth_headers)["codigo"])
    d = _linhas(fechado.json())
    assert not [b for b, x in d.items() if x.get("erro")]
    assert "Ana" not in fechado.text and "987" not in fechado.text and "192.0.2.1" not in fechado.text and "11900000001" not in fechado.text
    assert d["valor"]["total"] == 0 and d["contratos"]["custo"] == 0 and d["linhas"]["custo"] == 0 and d["linhas"]["itens"][0]["valor"] == 0
    assert d["linhas"]["total"] == 1 and d["contratos"]["total"] == 1, "a quantidade continua"
    assert [x["valor"] for x in d["gestao"]["linhas"] if x["tipo"] == "moeda"] == [0] * len([x for x in d["gestao"]["linhas"] if x["tipo"] == "moeda"])
    assert max(g["valor"] for g in d["m2"]["grupos"]) == 100, "só a proporção das barras"
    assert {i["valores"]["valor"] for i in d["m3"]["itens"]} <= {0, None} and d["m4"] == {"sem_acesso": True}
    assert [n["total"] for n in d["numeros"]["numeros"]] == [0, 6]

    aberto = _linhas(assistir(client, criar(client, auth_headers, pessoas=True, valores=True)["codigo"]).json())
    assert aberto["emprestimos"]["itens"][0]["pessoa"] == "Ana" and aberto["valor"]["total"] == 170 and aberto["contratos"]["custo"] == 300


def test_vencido_trocado_e_cancelado_param_na_hora(client, auth_headers):
    link = criar(client, auth_headers, dias=1)
    assert link["expira_em"] and not link["vencido"]
    novo = client.post(f"{LINKS}/{link['id']}/trocar", headers=auth_headers).json()["links"][0]["codigo"]
    assert assistir(client, link["codigo"]).status_code == 404 and assistir(client, novo).status_code == 200
    with TestingSession.begin() as db:
        db.query(LinkTV).one().expira_em = links_tv.agora() - timedelta(seconds=1)
    assert assistir(client, novo).status_code == 404
    assert client.get(LINKS, headers=auth_headers).json()["links"][0]["vencido"] is True
    assert client.delete(f"{LINKS}/{link['id']}", headers=auth_headers).json()["links"] == []
    assert criar(client, auth_headers, dias=None)["expira_em"] is None
    assert client.post(LINKS, json={"nome": "x", "dias": 2}, headers=auth_headers).status_code == 422


def test_link_segue_o_acesso_do_dono(client, auth_headers, parque):  # noqa: F811
    with TestingSession.begin() as db:
        dono, dono_id = token_usuario(db, 1, "dono", ["ativos"])
        outro, _ = token_usuario(db, 1, "outro", ["ativos"])
        db.add(Planta(id=2, nome="Outra", sigla="OUT", ativa=True))
    guardar(client, dono, tela(bloco("equipamentos"), bloco("contratos")))
    link = criar(client, dono)
    d = assistir(client, link["codigo"], **{"X-Planta-Id": "2"}).json()
    assert _linhas(d) == {"equipamentos": {"total": 3, "grupos": [{"chave": "ti", "nome": None, "valor": 3}]}}, "só o módulo, o inventário e a planta do dono"
    # Um não vê nem mexe no do outro.
    assert client.get(LINKS, headers=outro).json()["links"] == []
    assert client.delete(f"{LINKS}/{link['id']}", headers=outro).status_code == 404
    assert client.post(f"{LINKS}/{link['id']}/trocar", headers=outro).status_code == 404
    with TestingSession.begin() as db:
        db.get(Usuario, dono_id).planta_id = 2
    assert assistir(client, link["codigo"]).status_code == 404, "mudou de planta"
    with TestingSession.begin() as db:
        db.get(Usuario, dono_id).planta_id = 1
    assert assistir(client, link["codigo"]).status_code == 200
    with TestingSession.begin() as db:
        db.get(Usuario, dono_id).ativo = False
    assert assistir(client, link["codigo"]).status_code == 404, "conta desligada"


def test_administrador_ve_desliga_e_cancela(client, auth_headers):
    with TestingSession.begin() as db:
        dono, _ = token_usuario(db, 1, "dono", ["ativos"])
    link = criar(client, dono)
    admin = "/api/v1/tv/admin/links"
    assert client.get(admin, headers=dono).status_code == 403 and client.put(admin, json={"permitir": False}, headers=dono).status_code == 403
    r = client.get(admin, headers=auth_headers)
    assert r.json()["links"][0]["dono"] == "dono" and link["codigo"] not in r.text
    assert client.put(admin, json={"permitir": False}, headers=auth_headers).json()["permitido"] is False
    assert assistir(client, link["codigo"]).status_code == 404 and client.post(LINKS, json={"nome": "x"}, headers=dono).status_code == 403
    client.put(admin, json={"permitir": True}, headers=auth_headers)
    assert assistir(client, link["codigo"]).status_code == 200
    assert client.delete(f"{admin}/{link['id']}", headers=auth_headers).json()["links"] == []
    assert assistir(client, link["codigo"]).status_code == 404
    with TestingSession() as db:
        assert [x.acao for x in db.query(LogAuditoria).filter(LogAuditoria.entidade == "link_tv").order_by(LogAuditoria.id)] == ["create", "delete"]


def test_limites_e_manutencao(client, auth_headers, monkeypatch):
    codigo = criar(client, auth_headers)["codigo"]
    for _ in range(links_tv.MAXIMO_POR_CONTA - 1):
        criar(client, auth_headers)
    assert client.post(LINKS, json={"nome": "x"}, headers=auth_headers).status_code == 409
    with TestingSession.begin() as db:
        cfg = db.query(ConfiguracaoSistema).first()
        cfg.manutencao_ativa = True
    assert assistir(client, codigo).status_code == 503
    with TestingSession.begin() as db:
        db.query(ConfiguracaoSistema).first().manutencao_ativa = False
    respostas = [assistir(client, "x" * 43).status_code for _ in range(21)]
    assert respostas == [404] * 20 + [429]
    assert assistir(client, codigo).status_code == 200, "quem tem o link certo não paga pelo erro dos outros"


def test_pagina_de_outro_sistema_so_a_do_link(client, auth_headers, monkeypatch):
    monkeypatch.setattr(paginas_tv, "conferir", lambda *a: {"situacao": "abre"})
    item = {"id": "p1", "pagina": {"nome": "Zabbix", "url": ZABBIX}}
    client.put("/api/v1/inicio/tela/tv", json={"telas": [{"id": "inicio"}, item]}, headers=auth_headers)
    com, sem = criar(client, auth_headers)["codigo"], criar(client, auth_headers, telas=["inicio"])["codigo"]
    abrir = lambda codigo, tela_id="p1": client.post(f"{CONVIDADO}/pagina/{tela_id}", headers={"X-Nexus-Link": codigo})  # noqa: E731
    assert abrir(com).status_code == 403, "ainda não liberado"
    client.post("/api/v1/tv/paginas/liberados", json={"url": ZABBIX}, headers=auth_headers)
    r = abrir(com).json()
    assert r["situacao"] == "abre" and client.get(r["quadro"]).status_code == 200
    assert abrir(sem).status_code == 404 and abrir(com, "inicio").status_code == 404
    assert "zabbix" not in assistir(client, sem).text.lower()


def test_quem_nunca_personalizou_mostra_a_tela_padrao(client, auth_headers, parque):  # noqa: F811
    d = assistir(client, criar(client, auth_headers)["codigo"]).json()
    assert [b["tipo"] for b in d["telas"][0]["blocos"]] == ["inventario"] * 4 + ["atencao", "gestao"]
    assert all(not x.get("erro") for x in _linhas(d).values()) and "Ana" not in json.dumps(d, ensure_ascii=False)
