"""Indicadores do Monitor de impressoras: páginas do mês e dos últimos 30 dias,
custo por página das locadas e previsão de troca no alerta.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import event

from app.core.security import create_access_token
from app.models.contrato import Contrato
from app.models.core import Ativo, Usuario
from app.models.enums import FormaAquisicao, TipoContrato
from app.models.impressora import (
    AtivoImpressora,
    EstadoMonitorImpressora,
    EventoMonitorImpressora,
    LeituraContador,
)
from tests.conftest import TestingSession, engine

API = "/api/v1/monitor/impressoras"


def _impressora(db, patrimonio, **extra):
    ativo = Ativo(planta_id=1, dominio="impressora", tipo_item="ativo", status="em_uso",
                  patrimonio=patrimonio, numero_serie=patrimonio, **extra)
    db.add(ativo)
    db.flush()
    db.add(AtivoImpressora(ativo_id=ativo.id, hostname=patrimonio.lower()))
    return ativo


def _leituras(db, ativo_id, *pontos):
    agora = datetime.now(timezone.utc)
    for horas_atras, contador in pontos:
        db.add(LeituraContador(ativo_id=ativo_id, contador=contador,
                               data_leitura=agora - timedelta(hours=horas_atras)))


def test_paginas_dos_30_dias_contam_da_leitura_anterior_e_ignoram_contador_zerado(client, auth_headers):
    with TestingSession() as db:
        normal = _impressora(db, "IMP-1")
        trocou_placa = _impressora(db, "IMP-2")
        sem_historico = _impressora(db, "IMP-3")
        # A base é a última leitura ANTES da janela: as 500 páginas entre o
        # dia 40 e o dia 20 contam, porque foram impressas no período.
        _leituras(db, normal.id, (40 * 24, 1000), (20 * 24, 1500), (1, 1800))
        # Placa trocada: o contador volta a zero e não pode virar consumo negativo.
        _leituras(db, trocou_placa.id, (10 * 24, 5000), (5 * 24, 100), (1, 300))
        _leituras(db, sem_historico.id, (1, 900))
        db.commit()

    itens = {i["patrimonio"]: i for i in client.get(API, headers=auth_headers).json()["itens"]}
    assert itens["IMP-1"]["paginas_30_dias"] == 800
    assert itens["IMP-2"]["paginas_30_dias"] == 200
    # Uma leitura só não diz quanto se imprimiu: fica vazio, não zero.
    assert itens["IMP-3"]["paginas_30_dias"] is None
    assert itens["IMP-1"]["planta"] == "Matriz"


def test_custo_por_pagina_rateia_o_contrato_e_so_aparece_para_quem_ve_o_financeiro(client, auth_headers):
    with TestingSession() as db:
        contrato = Contrato(numero="LOC-1", tipo=TipoContrato.LOCACAO, inicio=date(2024, 1, 1),
                            valor_mensal=400, planta_id=1)
        db.add(contrato)
        db.flush()
        imprimiu = _impressora(db, "IMP-L1", forma_aquisicao=FormaAquisicao.LOCADO, contrato_id=contrato.id)
        # Parada: entra no divisor do contrato, mas não no custo por página.
        _impressora(db, "IMP-L2", forma_aquisicao=FormaAquisicao.LOCADO, contrato_id=contrato.id)
        comprada = _impressora(db, "IMP-C1", forma_aquisicao=FormaAquisicao.COMPRADO)
        _leituras(db, imprimiu.id, (25 * 24, 10_000), (1, 10_800))
        _leituras(db, comprada.id, (25 * 24, 0), (1, 5_000))
        sem_financeiro = Usuario(nome="Sem financeiro", email="semfin@teste.com", senha_hash="x",
                                 papel="ti", ativo=True,
                                 permissoes={"modulos": ["monitor"], "inventarios": ["impressora"]})
        db.add(sem_financeiro)
        db.commit()
        cabecalho = {"Authorization": f"Bearer {create_access_token(sem_financeiro.id, 'ti')}"}

    dados = client.get(API, headers=auth_headers).json()
    # 400 / 2 impressoras = 200 de mensalidade; 200 / 800 páginas = 0,25.
    assert dados["custo_pagina_locadas"] == {"valor": 0.25, "impressoras": 1}
    assert dados["paginas_mes"] >= 0

    resposta = client.get(API, headers=cabecalho)
    assert resposta.status_code == 200
    assert resposta.json()["custo_pagina_locadas"] is None


def test_variacao_compara_com_o_mesmo_trecho_do_mes_anterior(client, auth_headers):
    agora = datetime.now().astimezone()
    inicio_mes = agora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    inicio_anterior = (inicio_mes - timedelta(days=1)).replace(day=1)
    decorrido = agora - inicio_mes
    with TestingSession() as db:
        impressora = _impressora(db, "IMP-V")
        pontos = [
            (inicio_anterior - timedelta(hours=1), 0),
            # Mesmo trecho do mês anterior: 1.000 páginas.
            (inicio_anterior + decorrido * 0.5, 1000),
            # Depois desse trecho, ainda no mês anterior: não entra na comparação.
            (inicio_mes - timedelta(minutes=1), 9000),
            # Mês corrente: 500 páginas.
            (inicio_mes + decorrido * 0.5, 9500),
        ]
        for em, contador in pontos:
            db.add(LeituraContador(ativo_id=impressora.id, contador=contador, data_leitura=em))
        db.commit()

    dados = client.get(API, headers=auth_headers).json()
    assert dados["paginas_mes"] == 500
    assert dados["variacao_mes"] == -50.0


def test_alerta_de_toner_traz_previsao_de_troca(client, auth_headers):
    agora = datetime.now(timezone.utc)
    toner = lambda pct: {"indice": 1, "descricao": "Black Toner", "tipo": 3, "percentual": pct}  # noqa: E731
    with TestingSession() as db:
        com, sem = _impressora(db, "IMP-A"), _impressora(db, "IMP-B")
        for impressora in (com, sem):
            # Contador lido há pouco: era o que fazia todo alerta dizer "acaba hoje".
            _leituras(db, impressora.id, (24, 1000), (1, 3000))
            db.add(EstadoMonitorImpressora(
                ativo_id=impressora.id, endereco=impressora.patrimonio.lower(), comunicacao="online",
                tentativa_em=agora, sucesso_em=agora, suprimentos=[toner(20)], alertas_abertos={}))
        for dias in range(10, 0, -1):
            db.add(EventoMonitorImpressora(ativo_id=com.id, planta_id=com.planta_id, tipo="amostra",
                                           momento=agora - timedelta(days=dias), dados={"suprimentos": [toner(20 + dias)]}))
        db.commit()
        com, sem = com.id, sem.id

    leituras = client.get(API + "/leituras", headers=auth_headers).json()
    assert leituras[str(com)]["limite_alerta"] == 25
    [alerta] = leituras[str(com)]["alertas"]
    assert alerta["estimativa"]["aplicavel"] is True
    assert alerta["estimativa"]["dias_restantes"] in (19, 20)
    [alerta] = leituras[str(sem)]["alertas"]
    assert alerta["estimativa"]["aplicavel"] is False

    ficha = client.get(f"{API}/{com}/situacao?armazenada=true", headers=auth_headers).json()
    assert ficha["suprimentos"][0]["estimativa"]["dias_restantes"] in (19, 20)


def test_ultima_e_penultima_leitura_sem_uma_consulta_por_impressora(client, auth_headers):
    with TestingSession() as db:
        ativa, parada, unica, _nunca = (_impressora(db, f"IMP-{n}") for n in range(4))
        _leituras(db, ativa.id, (100, 10), (52, 30), (2, 70))
        # Sem leitura há meses: a penúltima está fora do período carregado.
        _leituras(db, parada.id, (200 * 24, 100), (190 * 24, 180), (180 * 24, 260))
        _leituras(db, unica.id, (180 * 24, 5))
        db.commit()

    def consultas() -> tuple[dict, int]:
        feitas = []

        def contar(*args):
            feitas.append(args[2])

        event.listen(engine, "before_cursor_execute", contar)
        try:
            corpo = client.get(API, headers=auth_headers).json()
        finally:
            event.remove(engine, "before_cursor_execute", contar)
        return {i["patrimonio"]: i for i in corpo["itens"]}, len(feitas)

    itens, antes = consultas()
    campos = ("ultima_leitura", "consumo_desde_a_anterior", "dias_entre_leituras")
    assert {p: tuple(i[c] for c in campos) for p, i in itens.items()} == {
        "IMP-0": (70, 40, 2), "IMP-1": (260, 80, 10), "IMP-2": (5, None, None), "IMP-3": (None, None, None)}

    with TestingSession() as db:
        for n in range(4, 24):
            _leituras(db, _impressora(db, f"IMP-{n}").id, (50, n), (2, n * 2))
        db.commit()
    assert consultas()[1] == antes
