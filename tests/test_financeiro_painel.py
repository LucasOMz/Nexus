"""Painel do Financeiro: previsão mês a mês, queda explicada, centro de custo,
TCO com sugestão e garantias em lote.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from app.core.security import create_access_token
from app.models.contrato import Contrato
from app.models.core import Ativo, Departamento, Fornecedor, Manutencao, Usuario
from app.models.enums import FormaAquisicao, TipoContrato
from app.routers.financeiro import _mes
from tests.conftest import TestingSession

API = "/api/v1/financeiro/painel"


def _ativo(db, n, **campos):
    ativo = Ativo(planta_id=1, dominio="ti", tipo_item="ativo", status="em_uso",
                  patrimonio=f"PAT-{n}", numero_serie=f"SN-{n}", **campos)
    db.add(ativo)
    db.flush()
    return ativo


def test_previsao_mostra_a_queda_quando_o_contrato_termina(client, auth_headers):
    hoje = date.today()
    _, fim_do_mes_que_vem = _mes(hoje, 1)
    with TestingSession() as db:
        fornecedor = Fornecedor(nome="Simpress")
        ti = Departamento(nome="TI")
        db.add_all([fornecedor, ti])
        db.flush()
        acaba = Contrato(numero="LOC-ACABA", tipo=TipoContrato.LOCACAO, inicio=hoje - timedelta(days=400),
                         fim=fim_do_mes_que_vem, valor_mensal=1000, fornecedor_id=fornecedor.id)
        segue = Contrato(numero="LOC-SEGUE", tipo=TipoContrato.LOCACAO, inicio=hoje - timedelta(days=400),
                         fim=None, valor_mensal=600)
        db.add_all([acaba, segue])
        db.flush()
        for n in range(2):
            _ativo(db, n, forma_aquisicao=FormaAquisicao.LOCADO, contrato_id=acaba.id, departamento_id=ti.id)
        _ativo(db, 9, forma_aquisicao=FormaAquisicao.LOCADO, contrato_id=segue.id)
        comprado = _ativo(db, 10, forma_aquisicao=FormaAquisicao.COMPRADO, valor=1000,
                          data_aquisicao=hoje - timedelta(days=200), departamento_id=ti.id)
        # 1.200 em 12 meses: média de 100/mês.
        db.add(Manutencao(ativo_id=comprado.id, custo=1200, data_abertura=datetime.now(timezone.utc) - timedelta(days=30)))
        db.commit()

    dados = client.get(API, params={"meses": 6}, headers=auth_headers).json()
    assert [p["total"] for p in dados["previsao"]] == [1700.0, 1700.0, 700.0, 700.0, 700.0, 700.0]
    assert dados["custo_mensal"] == {"total": 1700.0, "locacao": 1600.0, "software": 0.0, "manutencao": 100.0}
    assert dados["periodo"]["total"] == 1700 * 2 + 700 * 4
    assert dados["queda"]["valor"] == 1000.0
    assert dados["queda"]["contratos"] == [{"id": 1, "numero": "LOC-ACABA", "fornecedor": "Simpress"}]
    # Custo por ativo: 1.700 / 4 ativos.
    assert dados["custo_por_ativo"]["valor"] == 425.0
    # TI: 2 × 500 de locação + 100 de manutenção média.
    assert dados["centros_de_custo"][0] == {"departamento": "TI", "mensal": 1100.0}


def test_tco_sugere_troca_quando_a_manutencao_pesa_e_garantias_agrupam_lote(client, auth_headers):
    hoje = date.today()
    _, fim_do_mes_que_vem = _mes(hoje, 2)
    with TestingSession() as db:
        caro = _ativo(db, 1, forma_aquisicao=FormaAquisicao.COMPRADO, valor=4000,
                      data_aquisicao=hoje - timedelta(days=700), marca="HP", modelo="EliteDesk")
        db.add(Manutencao(ativo_id=caro.id, custo=2500, data_abertura=datetime.now(timezone.utc)))
        _ativo(db, 2, forma_aquisicao=FormaAquisicao.COMPRADO, valor=3000,
               data_aquisicao=hoje - timedelta(days=100), marca="Dell", modelo="Latitude")
        for n in range(3, 6):
            _ativo(db, n, marca="Dell", modelo="Latitude 5440", data_garantia=fim_do_mes_que_vem)
        _ativo(db, 7, data_garantia=hoje - timedelta(days=5))
        _ativo(db, 8, data_garantia=hoje + timedelta(days=400))
        db.commit()

    dados = client.get(API, headers=auth_headers).json()
    assert [(t["patrimonio"], t["sugestao"]) for t in dados["tco"][:2]] == [("PAT-1", "avaliar_troca"), ("PAT-2", "manter")]
    assert dados["garantias"]["vencidas"] == 1
    assert dados["garantias"]["vigentes"] == 1
    assert dados["garantias"]["vencem_90"] == 3
    assert dados["garantias"]["lote"]["quantidade"] == 3
    assert dados["garantias"]["lote"]["equipamento"] == "Dell Latitude 5440"


def test_painel_exige_o_modulo_financeiro(client):
    with TestingSession() as db:
        sem = Usuario(nome="Sem fin", email="sem.fin@teste.com", senha_hash="x", papel="ti", ativo=True,
                      permissoes={"modulos": ["ativos"], "inventarios": ["ti"]})
        db.add(sem)
        db.commit()
        cabecalho = {"Authorization": f"Bearer {create_access_token(sem.id, 'ti')}"}
    assert client.get(API, headers=cabecalho).status_code == 403
