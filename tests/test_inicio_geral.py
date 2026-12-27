"""Tela inicial: todos os inventários juntos, e as telas que passaram a filtrar por inventário."""
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.models.contagem import Contagem, StatusContagem
from app.models.contrato import Contrato
from app.models.core import Ativo, Planta, Transferencia, Usuario
from tests.conftest import TestingSession
from tests.test_painel_gestor import token_usuario

API = "/api/v1"
ROTA = f"{API}/inicio/geral"


def _ativo(db, codigo, dominio, status="em_uso", **extra):
    a = Ativo(planta_id=1, dominio=dominio, status=status, patrimonio=codigo, numero_serie=f"SN{codigo}", **extra)
    db.add(a)
    db.flush()
    return a


@pytest.fixture
def parque(client):
    hoje = date.today()
    with TestingSession.begin() as db:
        for n, status in enumerate(["em_uso", "manutencao", "estoque", "descartado"]):
            _ativo(db, f"TI-{n}", "ti", status, valor=100)
        _ativo(db, "TI-9", "ti", "emprestado", devolucao_prevista=hoje - timedelta(days=2), valor=100)
        _ativo(db, "IMP-1", "impressora", valor=50)
        _ativo(db, "IMP-2", "impressora", valor=1000, forma_aquisicao="locado")
        _ativo(db, "SM-1", "smartphone", data_garantia=hoje + timedelta(days=5), valor=30)
        db.add_all([Contrato(planta_id=1, numero=n, tipo="locacao", inicio=hoje - timedelta(days=90), fim=fim, valor_mensal=200)
                    for n, fim in (("C-1", hoje + timedelta(days=30)), ("C-2", None), ("C-3", hoje - timedelta(days=1)))])


def test_junta_os_inventarios_com_a_etiqueta_de_cada_um(client, auth_headers, parque):
    d = client.get(ROTA, headers=auth_headers).json()
    por = {i["dominio"]: i for i in d["inventarios"]}
    assert list(por) == ["ti", "impressora", "smartphone", "infra"]
    assert {n["rotulo"]: n["valor"] for n in por["ti"]["numeros"]} == {"equipamentos": 4, "em uso": 2, "em estoque": 1}
    assert por["ti"]["total"] == 4 and por["impressora"]["total"] == 2
    assert por["ti"]["alerta"]["titulo"] == "Devolução atrasada", "o mais grave aparece no cartão"
    assert por["impressora"]["alerta"] is None
    assert {(i["tipo"], i["dominio"]) for i in d["atencao"]} >= {("devolucao", "ti"), ("garantia", "smartphone")}
    assert d["atencao"][0]["tom"] == "erro"
    gestao = {g["rotulo"]: g["valor"] for g in d["gestao"]}
    assert gestao["Valor dos equipamentos"] == 480, "sem o descartado e sem o que é locado"
    assert gestao["Contratos por mês"] == 400 and gestao["Contratos vencendo em 60 dias"] == 1
    assert gestao["Equipamentos em manutenção"] == 1


def test_contagem_sem_inventario_aparece_uma_vez_so(client, auth_headers):
    with TestingSession.begin() as db:
        db.add_all([Contagem(nome=n, planta_id=1, dominio=dom, status=StatusContagem.FINALIZADA)
                    for n, dom in (("Tudo", None), ("Só impressoras", "impressora"))])
    itens = [i for i in client.get(ROTA, headers=auth_headers).json()["atencao"] if i["tipo"] == "conferencia"]
    assert {(i["quantidade"], i["dominio"]) for i in itens} == {(1, None), (1, "impressora")}
    assert client.get(f"{API}/inicio/quantidades", headers=auth_headers).json() == {"ti": 0, "impressora": 0, "smartphone": 0, "infra": 0}
    for dominio, esperado in (("ti", 1), ("impressora", 2)):
        i = next(i for i in client.get(f"{API}/inicio", params={"dominio": dominio}, headers=auth_headers).json()["atencao"]
                 if i["tipo"] == "conferencia")
        assert i["quantidade"] == esperado
        quadro = client.get(f"{API}/contagens/quadro", params={"dominio": dominio}, headers=auth_headers).json()
        assert len(quadro["linhas"]) == esperado
    assert len(client.get(f"{API}/contagens/quadro", headers=auth_headers).json()["linhas"]) == 2


def test_so_o_que_a_conta_pode_ver(client, parque):
    with TestingSession.begin() as db:
        cabecalho, _ = token_usuario(db, 1, "tecnico", ["ativos"])
    d = client.get(ROTA, headers=cabecalho).json()
    assert [i["dominio"] for i in d["inventarios"]] == ["ti"]
    assert {i["dominio"] for i in d["atencao"]} <= {"ti"}
    assert d["gestao"] == [], "sem Financeiro, Contratos nem Manutenções não há total"


def test_transferencias_de_um_inventario(client, auth_headers):
    with TestingSession.begin() as db:
        db.add(Planta(id=2, nome="Outra", sigla="OUT"))
        db.flush()
        admin = db.scalar(select(Usuario.id).where(Usuario.papel == "admin"))
        for codigo, dominio in (("TI-1", "ti"), ("SM-1", "smartphone")):
            db.add(Transferencia(ativo_id=_ativo(db, codigo, dominio).id, planta_origem_id=1, planta_destino_id=2,
                                 motivo="outro", status="aguardando_admin", solicitado_por_id=admin))
    def codigos(**params):
        return {i["patrimonio"] for i in client.get(f"{API}/transferencias", params=params, headers=auth_headers).json()["itens"]}
    assert codigos() == {"TI-1", "SM-1"}
    assert codigos(dominio="smartphone") == {"SM-1"}


def test_relatorios_com_todos_os_inventarios(client, auth_headers, parque):
    def total(rota, **params):
        r = client.get(f"{API}/{rota}", params=params, headers=auth_headers)
        assert r.status_code == 200, r.text
        return r.json()
    assert total("dashboard/stats", dominio="todos")["total"] == 8
    assert total("dashboard/stats", dominio="impressora")["total"] == 2
    assert sum(s["valor"] for s in total("relatorios/graficos", dominio="todos")["status"]) == 8
    todos = total("relatorios/ver/ativos_status", dominio="todos")
    assert todos["total"] == 7 and "todos os inventários" in todos["fonte"]
    assert total("relatorios/ver/ativos_status")["total"] == 4, "relatório salvo antes, sem inventário, continua em Computadores"
    csv = client.get(f"{API}/relatorios/inventario", params={"dominio": "todos"}, headers=auth_headers).text
    assert "TI-1" in csv and "IMP-1" in csv and "SM-1" in csv


def test_todos_nao_passa_do_que_a_conta_pode_ver(client, parque):
    with TestingSession.begin() as db:
        cabecalho, _ = token_usuario(db, 1, "tecnico", ["ativos", "relatorios"])
    assert client.get(f"{API}/dashboard/stats", params={"dominio": "todos"}, headers=cabecalho).json()["total"] == 5
    assert client.get(f"{API}/dashboard/stats", params={"dominio": "impressora"}, headers=cabecalho).status_code == 403
    csv = client.get(f"{API}/relatorios/inventario", params={"dominio": "todos"}, headers=cabecalho).text
    assert "TI-1" in csv and "IMP-1" not in csv
