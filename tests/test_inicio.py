"""Tela Início: indicadores do parque, o que pede ação e atividade recente."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from app.core.security import create_access_token
from app.models.core import Ativo, Categoria, Departamento, Fornecedor, Manutencao, Planta, Usuario
from app.models.enums import Dominio, StatusAtivo, StatusManut, TipoItem
from tests.conftest import TestingSession

API = "/api/v1/inicio"


def _h(auth_headers):
    return {**auth_headers, "X-Planta-Id": "1"}


def _inicio(client, h):
    r = client.get(API, params={"dominio": "ti"}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _ativo(db, patrimonio, status=StatusAtivo.EM_USO, **extra):
    a = Ativo(planta_id=1, dominio=Dominio.TI, tipo_item=TipoItem.ATIVO, status=status,
              patrimonio=patrimonio, numero_serie=f"SN-{patrimonio}", **extra)
    db.add(a)
    db.flush()
    return a


def test_parque_separa_estoque_disponivel_e_garantias_do_mes(client, auth_headers):
    hoje = date.today()
    with TestingSession() as db:
        notebook = Categoria(planta_id=1, nome="Notebook")
        ti = Departamento(planta_id=1, nome="TI")
        db.add_all([notebook, ti])
        db.flush()
        _ativo(db, "P-1", departamento_id=ti.id, marca="Dell", modelo="Latitude", data_garantia=hoje + timedelta(days=10))
        _ativo(db, "P-2", departamento_id=ti.id, marca="Dell", modelo="Latitude", data_garantia=hoje + timedelta(days=20))
        _ativo(db, "P-3", data_garantia=hoje + timedelta(days=60))       # fora dos 30 dias
        _ativo(db, "P-4", StatusAtivo.ESTOQUE, categoria_id=notebook.id)
        _ativo(db, "P-5", StatusAtivo.ESTOQUE, categoria_id=notebook.id)
        _ativo(db, "P-6", StatusAtivo.RESERVADO)                          # já tem dono
        _ativo(db, "P-7", StatusAtivo.MANUTENCAO)
        _ativo(db, "P-8", StatusAtivo.DESCARTADO, data_garantia=hoje + timedelta(days=5))
        db.commit()

    d = _inicio(client, _h(auth_headers))
    p = d["parque"]
    assert p["total"] == 7, "descartado não faz parte do parque"
    assert (p["uso"], p["estoque"], p["manutencao"], p["outros"]) == (3, 2, 1, 1)
    assert p["estoque_resumo"] == "2 notebooks"
    assert p["garantias_30"] == 2
    assert p["garantias_grupo"] == {"nome": "Dell Latitude", "quantidade": 2}
    garantia = next(i for i in d["atencao"] if i["tipo"] == "garantia")
    assert garantia["quantidade"] == 2 and garantia["filtro"] == {"garantia": "30_dias"}
    assert d["departamentos"][0] == {"nome": "TI", "quantidade": 2}
    assert d["departamentos"][-1]["nome"] == "Sem departamento", "sem departamento vai para o fim"

    # O cartão leva para a lista com o mesmo número.
    r = client.get("/api/v1/ativos", params={"dominio": "ti", "garantia": "30_dias"}, headers=_h(auth_headers))
    assert r.status_code == 200, r.text
    assert {a["patrimonio"] for a in r.json()["items"]} == {"P-1", "P-2"}


def test_atencao_lista_devolucao_atrasada_e_manutencao_parada(client, auth_headers):
    hoje = date.today()
    with TestingSession() as db:
        fornecedor = Fornecedor(planta_id=1, nome="Assistência X")
        db.add(fornecedor)
        db.flush()
        _ativo(db, "L-1", StatusAtivo.EMPRESTADO, devolucao_prevista=hoje - timedelta(days=3))
        _ativo(db, "L-2", StatusAtivo.EMPRESTADO, devolucao_prevista=hoje + timedelta(days=3))
        parado = _ativo(db, "M-1", StatusAtivo.MANUTENCAO)
        recente = _ativo(db, "M-2", StatusAtivo.MANUTENCAO)
        antiga = datetime.now(timezone.utc) - timedelta(days=20)
        db.add_all([
            Manutencao(ativo_id=parado.id, status=StatusManut.EM_ANDAMENTO, fornecedor_id=fornecedor.id, data_abertura=antiga),
            Manutencao(ativo_id=recente.id, status=StatusManut.ABERTA, data_abertura=datetime.now(timezone.utc)),
        ])
        db.commit()

    d = _inicio(client, _h(auth_headers))
    itens = {i["tipo"]: i for i in d["atencao"]}
    assert itens["devolucao"]["quantidade"] == 1
    assert "L-1" in itens["devolucao"]["detalhe"] and "3 dias de atraso" in itens["devolucao"]["detalhe"]
    assert itens["manutencao"]["quantidade"] == 1
    assert itens["manutencao"]["detalhe"] == "1 com fornecedor externo"
    assert "nenhuma contagem pendente" in d["em_ordem"]


def test_atividade_recente_mostra_quem_fez(client, auth_headers):
    h = _h(auth_headers)
    r = client.post("/api/v1/ativos", json={"dominio": "ti", "patrimonio": "AT-1", "numero_serie": "NS-AT-1",
                                             "tipo_item": "ativo", "marca": "Dell", "modelo": "Latitude 5440"}, headers=h)
    assert r.status_code == 201, r.text
    atividade = _inicio(client, h)["atividade"]
    assert atividade[0]["quem"] == "Você"
    assert atividade[0]["frase"] == "cadastrou AT-1 · Dell Latitude 5440"
    assert atividade[0]["ativo_id"] == r.json()["id"]


def test_respeita_os_modulos_do_usuario(client, auth_headers):
    hoje = date.today()
    with TestingSession() as db:
        planta = db.get(Planta, 1)
        _ativo(db, "R-1", StatusAtivo.EMPRESTADO, devolucao_prevista=hoje - timedelta(days=2))
        so_kanban = Usuario(nome="Só Kanban", email="kanban@a.com", senha_hash="x", papel="ti", ativo=True,
                            planta_id=planta.id, permissoes={"modulos": ["kanban"]})
        db.add(so_kanban)
        db.commit()
        token = {"Authorization": f"Bearer {create_access_token(so_kanban.id, 'ti')}"}

    d = _inicio(client, token)
    assert d["parque"] is None and d["departamentos"] == [] and d["atividade"] == []
    assert d["atencao"] == [], "sem Empréstimos, não vê a devolução atrasada"
    assert d["pode_auditoria"] is False

    # O admin vê a devolução.
    assert any(i["tipo"] == "devolucao" for i in _inicio(client, _h(auth_headers))["atencao"])
