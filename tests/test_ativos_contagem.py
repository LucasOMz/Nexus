"""Contagem de ativos por status (abas da tela de Ativos).

O número de cada aba precisa bater com o que a lista mostra ao clicar nela:
mesmos filtros, mesma planta, mesmo inventário.
"""
from __future__ import annotations

import pytest

from app.core.security import create_access_token
from app.models.core import Ativo, Categoria, Planta, Usuario
from app.models.enums import Dominio, StatusAtivo, TipoItem
from tests.conftest import TestingSession

URL = "/api/v1/ativos/contagem"


@pytest.fixture()
def cenario(client):
    with TestingSession() as db:
        matriz = db.query(Planta).filter_by(sigla="MAT").one()
        filial = Planta(nome="Filial", sigla="FIL", ativa=True)
        notebook = Categoria(nome="Notebook")
        db.add_all([filial, notebook])
        db.flush()
        itens = [
            (matriz, Dominio.TI, StatusAtivo.EM_USO, "Latitude", notebook.id),
            (matriz, Dominio.TI, StatusAtivo.EM_USO, "ThinkPad", notebook.id),
            (matriz, Dominio.TI, StatusAtivo.ESTOQUE, "Monitor LG", None),
            (matriz, Dominio.TI, StatusAtivo.MANUTENCAO, "Latitude", notebook.id),
            (matriz, Dominio.IMPRESSORA, StatusAtivo.EM_USO, "LaserJet", None),
            (filial, Dominio.TI, StatusAtivo.ESTOQUE, "Latitude", notebook.id),
        ]
        for n, (planta, dominio, status, modelo, categoria) in enumerate(itens):
            db.add(Ativo(planta_id=planta.id, dominio=dominio, tipo_item=TipoItem.ATIVO,
                         status=status, modelo=modelo, categoria_id=categoria,
                         patrimonio=f"PAT-{n}", numero_serie=f"SN-{n}"))
        tecnico = Usuario(nome="TI Matriz", email="ti.matriz@teste.com", senha_hash="x",
                          papel="ti", ativo=True, planta_id=matriz.id)
        db.add(tecnico)
        db.commit()
        return {
            "filial": filial.id,
            "notebook": notebook.id,
            "tecnico": {"Authorization": f"Bearer {create_access_token(tecnico.id, 'ti')}"},
        }


def _contagem(client, headers, **params):
    resposta = client.get(URL, params={"dominio": "ti", **params}, headers=headers)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def test_conta_por_status_em_todas_as_plantas(client, auth_headers, cenario):
    corpo = _contagem(client, auth_headers)
    assert corpo["total"] == 5
    assert corpo["por_status"]["em_uso"] == 2
    assert corpo["por_status"]["estoque"] == 2
    assert corpo["por_status"]["manutencao"] == 1
    # Status sem nenhum ativo aparece zerado, para a aba existir com "0".
    assert corpo["por_status"]["descartado"] == 0


def test_respeita_o_inventario(client, auth_headers, cenario):
    corpo = _contagem(client, auth_headers, dominio="impressora")
    assert corpo["total"] == 1
    assert corpo["por_status"]["em_uso"] == 1


def test_respeita_a_planta_escolhida(client, auth_headers, cenario):
    headers = {**auth_headers, "X-Planta-Id": str(cenario["filial"])}
    corpo = _contagem(client, headers)
    assert corpo["total"] == 1
    assert corpo["por_status"]["estoque"] == 1


def test_conta_presa_a_uma_planta_so_conta_a_dela(client, cenario):
    headers = {**cenario["tecnico"], "X-Planta-Id": str(cenario["filial"])}
    corpo = _contagem(client, headers)
    assert corpo["total"] == 4


def test_aplica_os_filtros_da_lista(client, auth_headers, cenario):
    por_categoria = _contagem(client, auth_headers, categoria_id=cenario["notebook"])
    assert por_categoria["total"] == 4
    assert por_categoria["por_status"]["em_uso"] == 2

    por_busca = _contagem(client, auth_headers, search="Latitude")
    assert por_busca["total"] == 3


def test_bate_com_o_total_da_lista(client, auth_headers, cenario):
    corpo = _contagem(client, auth_headers)
    for status, quantidade in corpo["por_status"].items():
        lista = client.get("/api/v1/ativos", params={"dominio": "ti", "status": status},
                           headers=auth_headers)
        assert lista.status_code == 200, lista.text
        assert lista.json()["total"] == quantidade, status


def test_sem_acesso_ao_inventario_da_403(client, cenario):
    with TestingSession() as db:
        so_ti = Usuario(nome="Só TI", email="so.ti@teste.com", senha_hash="x", papel="ti",
                        ativo=True, planta_id=None, permissoes={"inventarios": ["ti"]})
        db.add(so_ti)
        db.commit()
        headers = {"Authorization": f"Bearer {create_access_token(so_ti.id, 'ti')}"}
    resposta = client.get(URL, params={"dominio": "impressora"}, headers=headers)
    assert resposta.status_code == 403
