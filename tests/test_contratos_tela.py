"""Recursos da tela de Contratos: fornecedor na lista, busca por fornecedor,
contagem por inventário e renovação.
"""
from __future__ import annotations

from app.models.core import Ativo, Fornecedor, LogAuditoria
from app.models.enums import FormaAquisicao
from tests.conftest import TestingSession

API = "/api/v1/contratos"


def _contrato(client, auth_headers, **campos):
    corpo = {"numero": "LOC-1", "tipo": "locacao", "inicio": "2025-01-01", "fim": "2026-12-31",
             "valor_mensal": "1000.00", **campos}
    resposta = client.post(API, json=corpo, headers=auth_headers)
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


def test_lista_traz_fornecedor_e_contagem_por_inventario(client, auth_headers):
    with TestingSession() as db:
        fornecedor = Fornecedor(nome="Simpress")
        db.add(fornecedor)
        db.commit()
        fornecedor_id = fornecedor.id
    contrato = _contrato(client, auth_headers, fornecedor_id=fornecedor_id)
    with TestingSession() as db:
        for n, (dominio, forma) in enumerate([("impressora", FormaAquisicao.LOCADO),
                                              ("impressora", FormaAquisicao.LOCADO),
                                              ("ti", FormaAquisicao.COMPRADO)]):
            db.add(Ativo(planta_id=1, dominio=dominio, tipo_item="ativo", status="em_uso",
                         patrimonio=f"P-{n}", numero_serie=f"S-{n}", contrato_id=contrato["id"],
                         forma_aquisicao=forma))
        db.commit()

    [item] = client.get(API, headers=auth_headers).json()
    assert item["fornecedor_nome"] == "Simpress"
    assert item["total_ativos"] == 3
    assert item["ativos_locados"] == 2
    assert item["ativos_por_dominio"] == {"impressora": 2, "ti": 1}

    assert [c["numero"] for c in client.get(API, params={"busca": "simp"}, headers=auth_headers).json()] == ["LOC-1"]
    assert client.get(API, params={"busca": "brother"}, headers=auth_headers).json() == []


def test_renovar_estende_prazo_reajusta_e_registra_na_auditoria(client, auth_headers):
    contrato = _contrato(client, auth_headers)
    resposta = client.post(f"{API}/{contrato['id']}/renovar",
                           json={"fim": "2028-12-31", "valor_mensal": "1100.00"}, headers=auth_headers)
    assert resposta.status_code == 200, resposta.text
    assert resposta.json()["fim"] == "2028-12-31"
    assert float(resposta.json()["valor_mensal"]) == 1100.0

    with TestingSession() as db:
        log = db.query(LogAuditoria).filter_by(acao="renovar", entidade="contrato").one()
        assert log.diff["antes"] == {"fim": "2026-12-31", "valor_mensal": "1000.00"}
        assert log.diff["depois"]["fim"] == "2028-12-31"


def test_renovar_recusa_prazo_que_nao_avanca_e_contrato_de_compra(client, auth_headers):
    contrato = _contrato(client, auth_headers)
    assert client.post(f"{API}/{contrato['id']}/renovar", json={"fim": "2026-06-30"},
                       headers=auth_headers).status_code == 422
    compra = _contrato(client, auth_headers, numero="CMP-1", tipo="compra", valor_mensal=None,
                       valor_total="5000.00")
    assert client.post(f"{API}/{compra['id']}/renovar", json={"fim": "2030-01-01"},
                       headers=auth_headers).status_code == 400


def test_renovar_sem_fim_torna_o_prazo_indeterminado(client, auth_headers):
    contrato = _contrato(client, auth_headers)
    resposta = client.post(f"{API}/{contrato['id']}/renovar", json={"fim": None}, headers=auth_headers)
    assert resposta.status_code == 200
    assert resposta.json()["fim"] is None
    assert resposta.json()["dias_para_vencer"] is None
