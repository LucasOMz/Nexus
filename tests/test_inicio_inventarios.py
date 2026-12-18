"""Seleção de inventário: os números de cada cartão."""
from app.models.core import Ativo
from tests.conftest import TestingSession
from tests.test_painel_gestor import token_usuario

ROTA = "/api/v1/inicio/inventarios"


def test_numeros_por_inventario(client, auth_headers):
    with TestingSession.begin() as db:
        for n, status in enumerate(["em_uso", "manutencao", "estoque", "descartado"]):
            db.add(Ativo(planta_id=1, dominio="ti", status=status, patrimonio=f"TI-{n}", numero_serie=f"TI{n}"))
        db.add(Ativo(planta_id=1, dominio="impressora", status="em_uso", patrimonio="IMP-1", numero_serie="IMP1"))
    d = client.get(ROTA, headers=auth_headers).json()
    por = {i["dominio"]: {n["rotulo"]: n["valor"] for n in i["numeros"]} for i in d["inventarios"]}
    assert por["ti"]["ativos"] == 3 and por["ti"]["em manutenção"] == 1
    assert por["impressora"] == {"impressoras": 1, "páginas/mês": 0, "offline": 0}


def test_so_os_inventarios_liberados(client):
    with TestingSession.begin() as db:
        cabecalho, _ = token_usuario(db, 1, "tecnico", ["ativos"])
    d = client.get(ROTA, headers=cabecalho).json()
    assert [i["dominio"] for i in d["inventarios"]] == ["ti"]
