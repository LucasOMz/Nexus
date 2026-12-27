"""Recursos da tela de Ativos: garantia vencendo, busca por pessoa, ações em
lote, visões salvas, exportação e histórico.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.core.security import create_access_token
from app.models.core import Ativo, Departamento, Localizacao, Planta, Usuario
from app.models.enums import Dominio, StatusAtivo, TipoItem
from tests.conftest import TestingSession

API = "/api/v1/ativos"


@pytest.fixture()
def cenario(client):
    hoje = date.today()
    with TestingSession() as db:
        matriz = db.query(Planta).filter_by(sigla="MAT").one()
        filial = Planta(nome="Filial", sigla="FIL", ativa=True)
        db.add(filial)
        db.flush()
        ana = Usuario(nome="Ana Souza", email="ana@teste.com", senha_hash="x", papel="leitor",
                      ativo=True, planta_id=matriz.id)
        tecnico = Usuario(nome="TI Matriz", email="ti.matriz@teste.com", senha_hash="x",
                          papel="ti", ativo=True, planta_id=matriz.id)
        financeiro = Departamento(nome="Financeiro", planta_id=matriz.id)
        rh_filial = Departamento(nome="RH", planta_id=filial.id)
        andar = Localizacao(nome="2º andar", planta_id=matriz.id)
        db.add_all([ana, tecnico, financeiro, rh_filial, andar])
        db.flush()
        itens = [
            # (planta, status, garantia em dias, último usuário, emprestado para)
            (matriz, StatusAtivo.EM_USO, 30, "marcos.lima", None),
            (matriz, StatusAtivo.EM_USO, 200, None, None),
            (matriz, StatusAtivo.ESTOQUE, -10, None, None),
            (matriz, StatusAtivo.EMPRESTADO, 60, None, ana.id),
            (matriz, StatusAtivo.DESCARTADO, 15, None, None),
            (filial, StatusAtivo.ESTOQUE, 45, None, None),
        ]
        ids = []
        for n, (planta, status, dias, ultimo, emprestado) in enumerate(itens):
            ativo = Ativo(planta_id=planta.id, dominio=Dominio.TI, tipo_item=TipoItem.ATIVO,
                          status=status, modelo="Latitude", patrimonio=f"PAT-{n}",
                          numero_serie=f"SN-{n}", data_garantia=hoje + timedelta(days=dias),
                          ultimo_usuario=ultimo, emprestado_para_id=emprestado)
            db.add(ativo)
            db.flush()
            ids.append(ativo.id)
        db.commit()
        return {
            "ids": ids,
            "filial": filial.id,
            "financeiro": financeiro.id,
            "rh_filial": rh_filial.id,
            "andar": andar.id,
            "tecnico": {"Authorization": f"Bearer {create_access_token(tecnico.id, 'ti')}"},
        }


def _get(client, headers, caminho="", **params):
    resposta = client.get(f"{API}{caminho}", params={"dominio": "ti", **params}, headers=headers)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


# --- Garantia vencendo -------------------------------------------------------
def test_conta_garantia_vencendo_nos_proximos_90_dias(client, auth_headers, cenario):
    # Entram: 30, 60 (Matriz) e 45 (Filial). Ficam de fora: 200 dias, a
    # vencida e a do descartado.
    assert _get(client, auth_headers, "/contagem")["garantia_vencendo"] == 3


def test_lista_garantia_vencendo_bate_com_a_contagem(client, auth_headers, cenario):
    lista = _get(client, auth_headers, garantia="vencendo")
    assert lista["total"] == 3
    assert {a["patrimonio"] for a in lista["items"]} == {"PAT-0", "PAT-3", "PAT-5"}


def test_garantia_vencendo_respeita_a_planta(client, cenario):
    headers = {**cenario["tecnico"], "X-Planta-Id": str(cenario["filial"])}
    assert _get(client, headers, "/contagem")["garantia_vencendo"] == 2


# --- Busca por pessoa --------------------------------------------------------
def test_busca_acha_pelo_usuario_logado_na_maquina(client, auth_headers, cenario):
    lista = _get(client, auth_headers, search="marcos")
    assert [a["patrimonio"] for a in lista["items"]] == ["PAT-0"]


def test_busca_acha_por_quem_recebeu_o_emprestimo(client, auth_headers, cenario):
    lista = _get(client, auth_headers, search="Ana Souza")
    assert [a["patrimonio"] for a in lista["items"]] == ["PAT-3"]


# --- Status em lote ----------------------------------------------------------
def test_altera_status_em_lote_e_registra_no_historico(client, auth_headers, cenario):
    alvo = cenario["ids"][:3]
    resposta = client.post(f"{API}/lote/status", json={"ids": alvo, "status": "manutencao"},
                           headers=auth_headers)
    assert resposta.status_code == 200, resposta.text
    assert resposta.json() == {"alterados": 3, "sem_mudanca": 0}
    with TestingSession() as db:
        assert {db.get(Ativo, i).status for i in alvo} == {StatusAtivo.MANUTENCAO}
    historico = client.get(f"{API}/{alvo[0]}/historico", headers=auth_headers).json()
    assert historico[0]["descricao"] == "Status: Em uso → Em manutenção"


def test_status_em_lote_encerra_o_emprestimo(client, auth_headers, cenario):
    emprestado = cenario["ids"][3]
    resposta = client.post(f"{API}/lote/status", json={"ids": [emprestado], "status": "estoque"},
                           headers=auth_headers)
    assert resposta.status_code == 200, resposta.text
    with TestingSession() as db:
        assert db.get(Ativo, emprestado).emprestado_para_id is None


def test_status_em_lote_nao_empresta(client, auth_headers, cenario):
    resposta = client.post(f"{API}/lote/status", json={"ids": cenario["ids"][:1], "status": "emprestado"},
                           headers=auth_headers)
    assert resposta.status_code == 400


def test_lote_com_ativo_de_outra_planta_nao_altera_nada(client, cenario):
    # O técnico é da Matriz; o último id é da Filial.
    ids = [cenario["ids"][0], cenario["ids"][5]]
    resposta = client.post(f"{API}/lote/status", json={"ids": ids, "status": "estoque"},
                           headers=cenario["tecnico"])
    assert resposta.status_code == 404
    with TestingSession() as db:
        assert db.get(Ativo, cenario["ids"][0]).status == StatusAtivo.EM_USO


# --- Transferência em lote ---------------------------------------------------
def test_transfere_em_lote_para_departamento_e_local(client, auth_headers, cenario):
    alvo = cenario["ids"][:2]
    resposta = client.post(
        f"{API}/lote/transferir",
        json={"ids": alvo, "departamento_id": cenario["financeiro"], "localizacao_id": cenario["andar"]},
        headers=auth_headers,
    )
    assert resposta.status_code == 200, resposta.text
    with TestingSession() as db:
        for i in alvo:
            ativo = db.get(Ativo, i)
            assert (ativo.departamento_id, ativo.localizacao_id) == (cenario["financeiro"], cenario["andar"])
    historico = client.get(f"{API}/{alvo[0]}/historico", headers=auth_headers).json()
    assert historico[0]["descricao"] == "Transferido para Financeiro · 2º andar"


def test_transferencia_em_lote_nao_muda_de_planta(client, auth_headers, cenario):
    resposta = client.post(
        f"{API}/lote/transferir",
        json={"ids": cenario["ids"][:1], "departamento_id": cenario["rh_filial"]},
        headers=auth_headers,
    )
    assert resposta.status_code == 400
    assert "outra planta" in resposta.json()["detail"]


def test_transferencia_em_lote_exige_destino(client, auth_headers, cenario):
    resposta = client.post(f"{API}/lote/transferir", json={"ids": cenario["ids"][:1]}, headers=auth_headers)
    assert resposta.status_code == 400


# --- Visões salvas -----------------------------------------------------------
def test_salva_lista_e_exclui_visao(client, auth_headers, cenario):
    criada = client.post(f"{API}/visoes", json={
        "nome": "Notebooks em estoque", "dominio": "ti",
        "filtros": {"status": "estoque", "search": "Latitude", "invalido": "x"},
    }, headers=auth_headers)
    assert criada.status_code == 201, criada.text
    visao = criada.json()
    assert visao["filtros"] == {"status": "estoque", "search": "Latitude"}

    assert [v["nome"] for v in _get(client, auth_headers, "/visoes")] == ["Notebooks em estoque"]
    assert _get(client, auth_headers, "/visoes", dominio="impressora") == []
    # Não aparece entre os filtros salvos de Relatórios.
    filtros = client.get("/api/v1/relatorios/filtros", headers=auth_headers).json()
    assert all(f["id"] != visao["id"] for f in filtros)

    assert client.delete(f"{API}/visoes/{visao['id']}", headers=auth_headers).status_code == 204
    assert _get(client, auth_headers, "/visoes") == []


def test_visao_de_outra_pessoa_nao_pode_ser_excluida(client, auth_headers, cenario):
    visao = client.post(f"{API}/visoes", json={"nome": "Minha", "filtros": {"status": "em_uso"}},
                        headers=auth_headers).json()
    resposta = client.delete(f"{API}/visoes/{visao['id']}", headers=cenario["tecnico"])
    assert resposta.status_code == 404


def test_visao_sem_filtro_e_recusada(client, auth_headers, cenario):
    resposta = client.post(f"{API}/visoes", json={"nome": "Vazia", "filtros": {}}, headers=auth_headers)
    assert resposta.status_code == 400


# --- Exportação e histórico --------------------------------------------------
def test_exporta_so_o_que_a_lista_filtrou(client, auth_headers, cenario):
    resposta = client.get(f"{API}/exportar", params={"dominio": "ti", "garantia": "vencendo"},
                          headers=auth_headers)
    assert resposta.status_code == 200, resposta.text
    linhas = resposta.content.decode("utf-8-sig").strip().splitlines()
    assert linhas[0].startswith("Patrimônio;Hostname")
    assert len(linhas) == 1 + 3


def test_historico_de_ativo_de_outra_planta_da_404(client, cenario):
    headers = {**cenario["tecnico"]}
    resposta = client.get(f"{API}/{cenario['ids'][5]}/historico", headers=headers)
    assert resposta.status_code == 404


# --- Com quem está -----------------------------------------------------------
def test_com_quem_esta_mostra_o_responsavel_em_toda_tela(client, auth_headers, cenario):
    """O responsável vale mais que o último usuário visto pelo agente, e é o mesmo da ficha."""
    h, visto, novo = auth_headers, cenario["ids"][0], cenario["ids"][2]
    with TestingSession() as db:
        ana = db.query(Usuario).filter_by(email="ana@teste.com").one().id
    antes = {i["id"]: i["com_quem"] for i in _get(client, h, size=50)["items"]}
    assert antes[visto] == "marcos.lima", "sem responsável, vale quem o agente viu"
    assert antes[novo] is None

    for ativo in (visto, novo):
        r = client.post(f"{API}/{ativo}/atribuir", json={"usuario_id": ana}, headers=h)
        assert r.status_code == 200, r.text
        assert _get(client, h, f"/{ativo}")["com_quem"] == "Ana Souza"
        assert client.get(f"{API}/{ativo}/ficha", headers=h).json()["responsavel"]["nome"] == "Ana Souza"
    lista = {i["id"]: i["com_quem"] for i in _get(client, h, size=50)["items"]}
    assert (lista[visto], lista[novo]) == ("Ana Souza", "Ana Souza")
    # A pessoa também é achada pela busca da lista, pela busca geral e pela leitura.
    assert {visto, novo} <= {i["id"] for i in _get(client, h, search="ana souza", size=50)["items"]}
    achados = client.get("/api/v1/busca", params={"q": "ana souza"}, headers=h)
    assert achados.status_code == 200 and "PAT-2" in achados.text
    lido = client.post("/api/v1/scanner/buscar", json={"codigo": "PAT-2"}, headers=h).json()["ativo"]
    assert lido["com_quem"] == "Ana Souza"
    assert "Ana Souza" in client.get(f"{API}/exportar", params={"dominio": "ti", "search": "PAT-2"}, headers=h).content.decode("utf-8-sig")

    # Devolvido, ninguém fica no lugar.
    assert client.patch(f"{API}/{novo}/status", json={"status": "estoque"}, headers=h).status_code == 200
    assert _get(client, h, f"/{novo}")["com_quem"] is None
    assert novo not in {i["id"] for i in _get(client, h, search="ana souza", size=50)["items"]}


def test_com_quem_esta_fica_escondido_no_acesso_delegado(client, cenario):
    from app.routers.ativos import _ativo_visivel
    from app.schemas.ativos import AtivoOut

    assert "com_quem" in AtivoOut.model_fields
    with TestingSession() as db:
        ativo = db.get(Ativo, cenario["ids"][0])
        ativo.com_quem = "Alguém"
        gestor = Usuario(nome="G", papel="gestor", ativo=True, permissoes={"escopo": "x"})
        from unittest.mock import patch
        with patch("app.routers.ativos.so_dados_basicos", return_value=True):
            assert _ativo_visivel(ativo, gestor).com_quem is None
