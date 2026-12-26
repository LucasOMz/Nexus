"""Linhas de celular: número, onde estão, custo e o que ninguém está usando."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.security import create_access_token, hash_password
from app.models.core import Ativo, Planta, Usuario
from app.models.enums import StatusAtivo
from app.models.smartphone import LinhaMovel
from app.services import linhas
from tests.conftest import TestingSession

API = "/api/v1"
A, B, C = "(11) 90000-0012", "(11) 90000-0033", "(15) 3300-0001"


@pytest.fixture
def h(auth_headers):
    return {**auth_headers, "X-Planta-Id": "1"}


def _linha(client, h, numero=A, **dados):
    r = client.post(f"{API}/linhas", headers=h, json={"numero": numero, "operadora": "Operadora A", "valor_mensal": 45, **dados})
    assert r.status_code == 201, r.text
    return r.json()


def _aparelho(client, h, serie="S1", status="em_uso", **dados):
    r = client.post(f"{API}/ativos", headers=h, json={"dominio": "smartphone", "numero_serie": serie, "patrimonio": f"SM-{serie}", "marca": "Samsung",
                                                     "modelo": "Galaxy", "status": status, "smartphone": {"tipo": "tablet"}, **dados})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _colocar(client, h, ativo_id, linha_id):
    return client.put(f"{API}/linhas/aparelho/{ativo_id}", headers=h, json={"linha_id": linha_id})


def _tela(client, h, **p):
    r = client.get(f"{API}/linhas", headers=h, params=p)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize(("valor", "saida"), [
    (A, "11900000012"), ("+55 11 90000-0012", "11900000012"), ("1133000001", "1133000001"), ("55 9000-00012", "55900000012"),
    ("90000-0012", None), ("11 9000 ramal", None), ("", None), ("+351 912 345 678", "351912345678"),
])
def test_numero(valor, saida):
    if saida is None:
        with pytest.raises(ValueError):
            linhas.limpar_numero(valor)
    else:
        assert linhas.limpar_numero(valor) == saida


def test_cadastro_custo_e_situacao(client, h):
    usada, livre = _linha(client, h), _linha(client, h, B, valor_mensal=30.5)
    aparelho = _aparelho(client, h)
    assert _colocar(client, h, aparelho, usada["id"]).status_code == 204

    tela = _tela(client, h)
    assert tela["resumo"] == {"total": 2, "em_uso": 1, "sem_uso": 1, "custo": 75.5, "custo_sem_uso": 30.5}
    assert [i["id"] for i in tela["items"]] == [livre["id"], usada["id"]]  # a sem uso vem primeiro
    assert tela["items"][1]["aparelho"]["codigo"] == "SM-S1" and tela["items"][0]["aparelho"] is None
    assert [i["id"] for i in _tela(client, h, situacao="sem_uso")["items"]] == [livre["id"]]
    assert _tela(client, h, situacao="em_uso", search="0012")["total"] == 1
    assert [i["id"] for i in _tela(client, h, search="(11) 90000-0033")["items"]] == [livre["id"]]
    assert [i["id"] for i in client.get(f"{API}/linhas/livres", headers=h).json()] == [livre["id"]]

    # Aparelho de volta ao estoque com o chip dentro: continua paga, sem ninguém usando.
    client.patch(f"{API}/ativos/{aparelho}/status", headers=h, json={"status": "estoque"})
    tela = _tela(client, h)
    assert tela["resumo"]["sem_uso"] == 2 and tela["resumo"]["custo_sem_uso"] == 75.5
    cartao = next(i for i in client.get(f"{API}/inicio/inventarios", headers=h).json()["inventarios"] if i["dominio"] == "smartphone")
    assert [n["valor"] for n in cartao["numeros"]] == [1, 2, 2]


def test_trocar_linha_guarda_a_anterior_e_entra_no_historico(client, h):
    a, b = _linha(client, h), _linha(client, h, B, operadora="Operadora B")
    um, dois = _aparelho(client, h), _aparelho(client, h, "S2")
    _colocar(client, h, um, a["id"])
    r = _colocar(client, h, dois, a["id"])
    assert r.status_code == 409 and "SM-S1" in r.json()["detail"]
    assert _colocar(client, h, um, b["id"]).status_code == 204
    ativo = client.get(f"{API}/ativos/{um}", headers=h).json()
    assert ativo["smartphone"]["linha"]["numero"] == "11900000033"
    assert _colocar(client, h, dois, a["id"]).status_code == 204
    descricoes = [e["descricao"] for e in client.get(f"{API}/ativos/{um}/historico", headers=h).json()]
    assert descricoes[:3] == [f"Linha {B} colocada", f"Linha {A} retirada", f"Linha {A} colocada"]

    lista = client.get(f"{API}/ativos", headers=h, params={"dominio": "smartphone", "operadora": "Operadora B"}).json()
    assert [i["id"] for i in lista["items"]] == [um] and lista["items"][0]["smartphone"]["linha"]["operadora"] == "Operadora B"
    assert client.get(f"{API}/ativos/contagem", headers=h, params={"dominio": "smartphone", "operadora": "Operadora B"}).json()["total"] == 1
    assert client.get(f"{API}/ativos", headers=h, params={"dominio": "smartphone", "search": "90000-0033"}).json()["total"] == 1

    assert _colocar(client, h, um, None).status_code == 204
    assert client.get(f"{API}/ativos", headers=h, params={"dominio": "smartphone", "operadora": "-"}).json()["items"][0]["id"] == um


def test_excluir_em_lote_respeita_o_filtro_de_operadora(client, h):
    a = _linha(client, h)
    um, dois = _aparelho(client, h), _aparelho(client, h, "S2")
    _colocar(client, h, um, a["id"])
    r = client.post(f"{API}/ativos/excluir-lote", headers=h, json={"todos_do_filtro": True, "dominio": "smartphone", "operadora": "Operadora A"})
    assert r.status_code == 200 and r.json()["excluidos"] == 1
    assert client.get(f"{API}/ativos/{dois}", headers=h).status_code == 200
    # O aparelho excluído soltou a linha: ela pode ir para outro.
    assert _tela(client, h)["items"][0]["aparelho"] is None
    assert _colocar(client, h, dois, a["id"]).status_code == 204


def test_numero_repetido_edicao_e_exclusao(client, h):
    a, b = _linha(client, h), _linha(client, h, B)
    corpo = {"numero": A, "operadora": "Operadora A"}
    assert client.post(f"{API}/linhas", headers=h, json=corpo).status_code == 409
    assert client.put(f"{API}/linhas/{b['id']}", headers=h, json=corpo).status_code == 409
    r = client.put(f"{API}/linhas/{a['id']}", headers=h, json={**corpo, "plano": "Plano 20 GB", "chip_final": "4112"})
    assert r.status_code == 200 and r.json()["plano"] == "Plano 20 GB" and r.json()["valor_mensal"] is None
    assert client.post(f"{API}/linhas", headers=h, json={**corpo, "numero": C, "chip_final": "89550000000000000001"}).status_code == 422

    aparelho = _aparelho(client, h)
    _colocar(client, h, aparelho, a["id"])
    assert client.delete(f"{API}/linhas/{a['id']}", headers=h).status_code == 204
    assert client.get(f"{API}/ativos/{aparelho}", headers=h).json()["smartphone"]["linha"] is None
    _linha(client, h)  # o número volta a ficar livre


def test_linha_acompanha_a_planta_do_aparelho(client, h):
    with TestingSession.begin() as db:
        db.add(Planta(id=2, nome="Outra", sigla="OUT", ativa=True))
    a = _linha(client, h)
    aparelho = _aparelho(client, h)
    _colocar(client, h, aparelho, a["id"])
    with TestingSession.begin() as db:
        db.get(Ativo, aparelho).planta_id = 2
    outra = {**h, "X-Planta-Id": "2"}
    assert _tela(client, h)["total"] == 0 and _tela(client, outra)["total"] == 1
    assert client.put(f"{API}/linhas/{a['id']}", headers=h, json={"numero": A, "operadora": "X"}).status_code == 404
    assert _colocar(client, outra, aparelho, None).status_code == 204
    with TestingSession() as db:
        assert db.scalar(select(LinhaMovel.planta_id)) == 2


def test_aparelho_descartado_solta_a_linha(client, h):
    a, aparelho = _linha(client, h), _aparelho(client, h)
    _colocar(client, h, aparelho, a["id"])
    with TestingSession.begin() as db:
        db.get(Ativo, aparelho).status = StatusAtivo.DESCARTADO
    assert [i["id"] for i in client.get(f"{API}/linhas/livres", headers=h).json()] == [a["id"]]
    b = _linha(client, h, B)
    assert _colocar(client, h, aparelho, b["id"]).status_code == 409


def test_busca_geral_exportacao_e_so_celular(client, h):
    a = _linha(client, h, chip_final="4112")
    aparelho = _aparelho(client, h)
    _colocar(client, h, aparelho, a["id"])
    grupos = {g["nome"]: g["itens"] for g in client.get(f"{API}/busca", headers=h, params={"q": "(11) 90000-0012"}).json()["grupos"]}
    assert grupos["Linhas"][0]["titulo"] == A and grupos["Ativos"][0]["rota"] == f"#/ativos?id={aparelho}"
    csv = client.get(f"{API}/linhas/exportar", headers=h)
    assert csv.status_code == 200 and A in csv.text and "SM-S1" in csv.text
    assert client.get(f"{API}/linhas/exportar", headers=h, params={"formato": "pdf"}).content[:4] == b"%PDF"
    assert client.get(f"{API}/linhas/operadoras", headers=h).json() == ["Operadora A"]
    notebook = client.post(f"{API}/ativos", headers=h, json={"dominio": "ti", "numero_serie": "N1", "modelo": "Latitude"}).json()["id"]
    assert _colocar(client, h, notebook, a["id"]).status_code == 404


def test_so_quem_abre_smartphones(client, h):
    _linha(client, h)
    with TestingSession.begin() as db:
        db.add(Usuario(id=50, nome="Técnico", email="t50@teste.com", senha_hash=hash_password("x" * 12), ativo=True, papel="ti",
                       planta_id=1, permissoes={"inventarios": ["ti"]}))
        db.add(Usuario(id=51, nome="Consulta", email="t51@teste.com", senha_hash=hash_password("x" * 12), ativo=True, papel="leitor",
                       planta_id=1, permissoes={"inventarios": ["smartphone"], "modulos": ["ativos"], "pode_escrever": False}))
    sem = {"Authorization": f"Bearer {create_access_token(50, 'ti')}"}
    assert client.get(f"{API}/linhas", headers=sem).status_code == 403
    assert "Linhas" not in client.get(f"{API}/busca", headers=sem, params={"q": "90000"}).text
    ver = {"Authorization": f"Bearer {create_access_token(51, 'leitor')}"}
    assert client.get(f"{API}/linhas", headers=ver).status_code == 200
    assert client.post(f"{API}/linhas", headers=ver, json={"numero": B, "operadora": "A"}).status_code == 403
