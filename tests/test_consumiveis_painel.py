"""Painel de consumíveis: saldo derivado, consumo, "dura até" e lista de compra."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.core.security import create_access_token
from app.models.core import Movimentacao, Usuario
from tests.conftest import TestingSession

API = "/api/v1/produtos/painel"


def _produto(client, h, sku, minimo, preco):
    return client.post("/api/v1/produtos", json={
        "sku": sku, "nome": f"Item {sku}", "dominio": "ti", "estoque_minimo": minimo, "preco_unitario": preco,
    }, headers=h).json()["id"]


def _mov(produto_id, tipo, quantidade, dias_atras=1, **extra):
    with TestingSession() as db:
        db.add(Movimentacao(produto_id=produto_id, tipo=tipo, quantidade=quantidade,
                            data_mov=datetime.now(timezone.utc) - timedelta(days=dias_atras), **extra))
        db.commit()


def test_saldo_consumo_e_compra(client, auth_headers):
    toner = _produto(client, auth_headers, "TON", 6, 100)
    mouse = _produto(client, auth_headers, "MOU", 5, 50)
    _mov(toner, "entrada", 20, dias_atras=60)
    _mov(toner, "saida", 18, dias_atras=10)   # 18 em 90 dias = 6/mês, 0,2/dia
    _mov(mouse, "entrada", 30, dias_atras=60)
    _mov(mouse, "saida", 3, dias_atras=120)   # fora da janela: não conta no consumo

    dados = client.get(API, params={"dominio": "ti"}, headers=auth_headers).json()
    itens = {i["sku"]: i for i in dados["itens"]}

    assert itens["TON"]["saldo"] == 2
    assert itens["TON"]["consumo_mensal"] == 6.0
    assert itens["TON"]["dias_restantes"] == 10
    assert itens["TON"]["situacao"] == "abaixo"
    # Alvo: mínimo 6 + 45 dias × 0,2/dia = 15; tem 2, compra 13.
    assert itens["TON"]["comprar"] == 13
    assert itens["TON"]["valor_compra"] == 1300.0

    assert itens["MOU"]["saldo"] == 27
    assert itens["MOU"]["consumo_mensal"] == 0
    assert itens["MOU"]["dias_restantes"] is None
    assert itens["MOU"]["situacao"] == "ok"
    assert itens["MOU"]["comprar"] == 0

    r = dados["resumo"]
    assert r["abaixo_minimo"] == 1
    assert r["valor_estoque"] == 2 * 100 + 27 * 50
    assert r["compra_itens"] == 1 and r["compra_total"] == 1300.0
    assert [c["sku"] for c in dados["compra"]] == ["TON"]
    assert dados["ultimas"][0]["tipo"] == "saida"


def test_saidas_do_mes_e_parte_instalada(client, auth_headers):
    toner = _produto(client, auth_headers, "TON2", 0, 10)
    _mov(toner, "entrada", 10, dias_atras=0)
    _mov(toner, "saida", 3, dias_atras=0, finalidade="instalacao")
    _mov(toner, "saida", 1, dias_atras=0, finalidade="descarte")

    r = client.get(API, headers=auth_headers).json()["resumo"]
    assert r["saidas_mes"] == 4
    assert r["saidas_mes_valor"] == 40.0
    assert r["percentual_instalado"] == 75


def test_saldo_zerado_entra_na_compra_mesmo_sem_minimo(client, auth_headers):
    cabo = _produto(client, auth_headers, "CAB", 0, 5)
    _mov(cabo, "entrada", 2, dias_atras=30)
    _mov(cabo, "saida", 2, dias_atras=5)

    item = client.get(API, headers=auth_headers).json()["itens"][0]
    assert item["situacao"] == "zerado"
    assert item["comprar"] == 1   # 2 em 90 dias × 45 dias = 1


def test_painel_exige_o_modulo(client):
    with TestingSession() as db:
        sem = Usuario(nome="Sem consumíveis", email="sem.cons@teste.com", senha_hash="x", papel="ti", ativo=True,
                      permissoes={"modulos": ["ativos"], "inventarios": ["ti"]})
        db.add(sem)
        db.commit()
        cabecalho = {"Authorization": f"Bearer {create_access_token(sem.id, 'ti')}"}
    assert client.get(API, headers=cabecalho).status_code == 403


def test_historico_do_consumivel_aparece_para_quem_e_de_uma_planta(client, auth_headers):
    from app.core.security import create_access_token
    from app.models.core import Planta, Usuario
    from tests.conftest import TestingSession

    r = client.post("/api/v1/produtos", json={"sku": "TON-H", "nome": "Toner", "dominio": "impressora"}, headers=auth_headers)
    produto = r.json()["id"]
    for tipo, qtd in (("entrada", 5), ("saida", 2)):
        r = client.post("/api/v1/movimentacoes", json={"tipo": tipo, "produto_id": produto, "quantidade": qtd,
                                                       **({"finalidade": "descarte"} if tipo == "saida" else {})}, headers=auth_headers)
        assert r.status_code == 201, r.text
    with TestingSession() as db:
        matriz = db.query(Planta).filter_by(sigla="MAT").one().id
        todos = {"modulos": ["produtos", "movimentacoes"], "inventarios": ["ti", "impressora"]}
        contas = [Usuario(nome=n, email=f"{n}@t.com", senha_hash="x", papel="ti", ativo=True, planta_id=matriz, permissoes=p)
                  for n, p in (("tec", None), ("so_ti", {**todos, "inventarios": ["ti"]}), ("sem_consumo", {**todos, "modulos": ["movimentacoes"]}))]
        db.add_all(contas)
        db.commit()
        tec, so_ti, sem = ({"Authorization": f"Bearer {create_access_token(c.id, 'ti')}"} for c in contas)

    def ver(h):
        return client.get("/api/v1/movimentacoes", params={"produto_id": produto}, headers=h).json()["items"]

    itens = ver(tec)
    assert sorted((i["tipo"], i["quantidade"]) for i in itens) == [("entrada", 5), ("saida", 2)]
    assert client.get(f"/api/v1/movimentacoes/{itens[0]['id']}", headers=tec).status_code == 200
    assert ver(so_ti) == [], "outro inventário"
    assert ver(sem) == [], "sem acesso a Consumíveis"
