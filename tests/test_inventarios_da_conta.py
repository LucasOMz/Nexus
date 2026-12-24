"""Quem só acessa TI não vê nem mexe em impressora, em nenhuma tela."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core.permissoes import MODULOS
from app.main import app
from app.models.contagem import Contagem, ContagemItem, StatusContagem
from app.models.contrato import Contrato
from app.models.core import (
    Ativo,
    Manutencao,
    Movimentacao,
    Produto,
    Transferencia,
    Usuario,
)
from app.models.emprestimo import Emprestimo
from tests.conftest import TestingSession, create_access_token

SEGREDO = "SOIMPRESSORA"


def _rotas(rotas):
    for r in rotas:
        if hasattr(r, "dependant"):
            yield r
        elif hasattr(r, "original_router"):
            yield from _rotas(r.original_router.routes)


@pytest.fixture
def cenario(client):
    agora = datetime.now(timezone.utc)
    with TestingSession.begin() as db:
        contrato = Contrato(numero="CTR-1", planta_id=1, inicio=date.today(), valor_mensal=100,
                            fim=date.today() + timedelta(days=20))
        db.add(contrato)
        db.flush()

        def equipamento(dominio, marca):
            a = Ativo(planta_id=1, patrimonio=f"{marca}-1", numero_serie=f"{marca}-S", modelo=marca, dominio=dominio, status="emprestado",
                      valor=100, data_garantia=date.today() + timedelta(days=5), contrato_id=contrato.id,
                      forma_aquisicao="locado", devolucao_prevista=date.today() - timedelta(days=3))
            p = Produto(nome=marca, sku=marca, dominio=dominio, estoque_minimo=4)
            db.add_all([a, p])
            db.flush()
            m = Manutencao(ativo_id=a.id, descricao=marca, status="aberta", data_abertura=agora)
            e = Emprestimo(ativo_id=a.id, planta_id=1, usuario_id=1)
            mv = Movimentacao(tipo="atribuicao", ativo_id=a.id, quantidade=1, observacoes=marca, usuario_id=1)
            t = Transferencia(ativo_id=a.id, planta_origem_id=1, planta_destino_id=1, motivo="outro",
                              status="aguardando_destino", solicitado_por_id=1)
            db.add_all([m, e, mv, t])
            db.flush()
            return {"ativo_id": a.id, "manut_id": m.id, "emp_id": e.id, "mov_id": mv.id,
                    "transferencia_id": t.id, "produto_id": p.id}

        ti, imp = equipamento("ti", "COISADETI"), equipamento("impressora", SEGREDO)
        contagem = Contagem(nome="Geral", planta_id=1)
        so_impressoras = Contagem(nome="Das impressoras", planta_id=1, dominio="impressora")
        db.add_all([contagem, so_impressoras])
        db.flush()
        db.add(ContagemItem(contagem_id=contagem.id, ativo_id=imp["ativo_id"], codigo_lido=SEGREDO))
        u = Usuario(nome="Só TI", email="soti@teste.com", senha_hash="x", papel="ti", ativo=True, planta_id=1,
                    permissoes={"modulos": list(MODULOS), "inventarios": ["ti"], "pode_escrever": True,
                                "pode_excluir": True})
        db.add(u)
        db.flush()
        for ids in (ti, imp):
            ids.update(contagem_id=contagem.id, contrato_id=contrato.id)
        return {"h": {"Authorization": "Bearer " + create_access_token(u.id, "ti")}, "ti": ti, "imp": imp,
                "so_impressoras": so_impressoras.id}


def test_nenhuma_leitura_mostra_o_outro_inventario(client, cenario):
    vazou, falhou = [], []
    for rota in _rotas(app.routes):
        if "GET" not in rota.methods:
            continue
        caminho = re.sub(r"\{(\w+)[^}]*\}", lambda x: str(cenario["imp"].get(x[1], 1)), rota.path)
        caminho = caminho if caminho.startswith("/api") else "/api/v1" + caminho
        for filtro in ("", "?dominio=impressora"):
            r = client.get(caminho + filtro, headers=cenario["h"])
            if r.status_code >= 500 and r.status_code != 503:
                falhou.append((caminho + filtro, r.status_code))
            if r.status_code < 400 and SEGREDO in r.text:
                vazou.append(caminho + filtro)
    assert not vazou
    assert not falhou


def test_o_proprio_inventario_continua_aparecendo(client, cenario):
    for caminho in ("manutencoes/painel", "emprestimos/painel", "movimentacoes", "transferencias",
                    "financeiro/garantias"):
        r = client.get("/api/v1/" + caminho, headers=cenario["h"])
        assert r.status_code == 200 and "COISADETI" in r.text, caminho


def test_administrador_continua_vendo_tudo(client, cenario, auth_headers):
    for caminho in ("manutencoes/painel", "emprestimos/painel", "movimentacoes", "financeiro/garantias"):
        r = client.get("/api/v1/" + caminho, headers=auth_headers)
        assert SEGREDO in r.text and "COISADETI" in r.text, caminho


def test_nao_altera_o_outro_inventario(client, cenario):
    h, i, api = cenario["h"], cenario["imp"], "/api/v1"
    a, m, e, t = i["ativo_id"], i["manut_id"], i["emp_id"], i["transferencia_id"]
    tentativas = [
        ("POST", "/manutencoes", {"ativo_id": a, "descricao": "x"}),
        ("PATCH", f"/manutencoes/{m}", {"descricao": "x"}),
        ("DELETE", f"/manutencoes/{m}", None),
        ("POST", "/emprestimos", {"ativo_id": a, "usuario_id": 1}),
        ("POST", f"/emprestimos/{e}/cancelar", {"motivo": "teste de acesso"}),
        ("POST", "/movimentacoes", {"tipo": "devolucao", "ativo_id": a, "quantidade": 1}),
        ("POST", "/movimentacoes", {"tipo": "entrada", "produto_id": i["produto_id"], "quantidade": 1}),
        ("POST", f"/transferencias/{t}/cancelar", {"motivo": "teste de acesso"}),
        ("POST", f"/contratos/{i['contrato_id']}/ativos", {"ativo_ids": [a]}),
    ]
    for metodo, caminho, corpo in tentativas:
        r = client.request(metodo, api + caminho, headers=h, json=corpo)
        assert r.status_code in (403, 404), (metodo, caminho, r.status_code, r.text)
    client.delete(f"{api}/contratos/{i['contrato_id']}/ativos?ativo_ids={a}", headers=h)
    with TestingSession() as db:
        ativo = db.get(Ativo, a)
        assert ativo.status.value == "emprestado" and ativo.contrato_id == i["contrato_id"]
        assert db.get(Manutencao, m).deleted_at is None


def test_contagem_respeita_o_inventario(client, cenario):
    h, base = cenario["h"], "/api/v1/contagens"
    assert client.get(f"{base}/{cenario['so_impressoras']}", headers=h).status_code == 404
    assert client.post(base, headers=h, json={"nome": "X", "dominio": "impressora"}).status_code == 403
    cid = cenario["imp"]["contagem_id"]
    # Não pode virar "não cadastrado": o equipamento existe.
    r = client.post(f"{base}/{cid}/ler", headers=h, json={"codigo": SEGREDO + "-1"})
    assert r.status_code == 403
    assert client.post(f"{base}/{cid}/ler", headers=h, json={"codigo": "COISADETI-1"}).status_code == 201
    assert client.post(f"{base}/{cid}/finalizar", headers=h).status_code == 200
    with TestingSession() as db:
        contagem = db.get(Contagem, cid)
        assert contagem.status == StatusContagem.FINALIZADA
        assert (contagem.esperados_final, contagem.conferidos_final) == (2, 2)


def test_rateio_do_contrato_usa_todos_os_equipamentos(client, cenario, auth_headers):
    """Esconder a impressora não pode dobrar a mensalidade do computador."""
    def do_computador(h):
        itens = client.get("/api/v1/financeiro/tco", headers=h).json()
        itens = itens.get("items", itens.get("itens")) if isinstance(itens, dict) else itens
        return next(i for i in itens if i["patrimonio"] == "COISADETI-1")
    assert do_computador(cenario["h"]) == do_computador(auth_headers)
