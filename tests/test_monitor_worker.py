from datetime import datetime, timedelta

from app.models.core import Ativo, Planta, Usuario
from app.models.impressora import (
    AtivoImpressora,
    EstadoMonitorImpressora,
    EventoMonitorImpressora,
    LeituraContador,
)
from app.services import monitor_impressoras as monitor
from app.services import monitor_impressoras_worker as worker
from app.services import notificacoes_email, snmp_service
from tests.conftest import TestingSession


def impressora(db, patrimonio, planta_id=1):
    ativo = Ativo(planta_id=planta_id, dominio="impressora", tipo_item="ativo", status="em_uso",
                  patrimonio=patrimonio, numero_serie=patrimonio)
    db.add(ativo)
    db.flush()
    db.add(AtivoImpressora(ativo_id=ativo.id, hostname=patrimonio.lower()))
    return ativo.id


def test_monitor_admin_configura_heranca_e_usuario_comum_nao_altera(client, auth_headers):
    rota = "/api/v1/monitor/impressoras/configuracao-coleta"
    atual = client.get(rota, headers=auth_headers).json()["politica"]
    assert atual["intervalo_minutos"] == 10 and not atual["coleta_ativa"]
    resposta = client.put(f"{rota}?escopo=1", headers=auth_headers, json={
        "politica": {**atual, "coleta_ativa": True, "intervalo_minutos": 30, "maximo_servidor": 10},
    })
    assert resposta.status_code == 200, resposta.text
    assert resposta.json()["politica"]["intervalo_minutos"] == 30
    assert resposta.json()["politica"]["maximo_servidor"] == 3
    assert client.put(f"{rota}?escopo=1", headers=auth_headers,
                      json={"herdar": True, "politica": atual}).json()["herdar"]

    from app.core.security import create_access_token
    with TestingSession.begin() as db:
        usuario = Usuario(nome="Técnico", email="tecnico@teste.com", senha_hash="s",
                          papel="ti", ativo=True, planta_id=1)
        db.add(usuario)
        db.flush()
        token = create_access_token(usuario.id, "ti")
    tecnico = {"Authorization": f"Bearer {token}"}
    assert client.get(rota, headers=tecnico).status_code == 403
    assert client.put(rota, headers=tecnico, json={"politica": atual}).status_code == 403


def test_fila_worker_historico_email_e_preservacao_da_leitura(client, auth_headers, monkeypatch):
    with TestingSession.begin() as db:
        ativo_id = impressora(db, "IMP1")

    rota = "/api/v1/monitor/impressoras"
    politica = client.get(rota + "/configuracao-coleta", headers=auth_headers).json()["politica"]
    assert client.put(rota + "/configuracao-coleta", headers=auth_headers,
                      json={"politica": {**politica, "destinatarios": [1]}}).status_code == 200
    for _ in range(2):
        assert client.post(rota + "/fila", headers=auth_headers, json={"ativo_id": ativo_id}).status_code == 202
    assert client.get(rota + "/leituras", headers=auth_headers).json()[str(ativo_id)]["fila"] == "aguardando"

    monkeypatch.setattr(worker, "SessionLocal", TestingSession)
    agora = monitor.agora_utc()
    respostas = iter([
        ([{"indice": "1", "tipo": 21, "descricao": "Toner preto", "percentual": 8}], True),
        ([], False),
        ([{"indice": "1", "tipo": 21, "descricao": "Toner preto", "percentual": 98}], True),
    ])
    chamadas = []

    def snmp(host, **opcoes):
        chamadas.append((host, opcoes))
        return next(respostas)

    monkeypatch.setattr(snmp_service, "monitorar_suprimentos", snmp)
    for i in range(3):
        if i:
            client.post(rota + "/fila", headers=auth_headers, json={"ativo_id": ativo_id})
        with TestingSession.begin() as db:
            trabalhos, _ = worker.selecionar(db, agora, monitor.agora_utc())
        assert len(trabalhos) == 1
        worker.executar(trabalhos[0])
        situacao = client.get(f"{rota}/{ativo_id}/situacao?armazenada=true", headers=auth_headers).json()
        assert situacao["suprimentos"][0]["percentual"] == (98 if i == 2 else 8)
        assert situacao["comunicacao"] == ("sem_resposta" if i == 1 else "online")
        assert situacao["fila"] is None
        assert len(chamadas) == i + 1
        with TestingSession() as db:
            assert len(notificacoes_email._alertas_monitor(db)) == (1 if i == 0 else 0)

    tipos = [evento["tipo"] for evento in situacao["historico"]]
    assert tipos.count("alerta_aberto") == tipos.count("alerta_resolvido") == tipos.count("amostra") == 1
    assert "aumento_detectado" in tipos
    with TestingSession.begin() as db:
        _, politicas = worker.selecionar(db, agora, agora)
        worker.limpar_historico(db, politicas, agora + timedelta(days=91))
    with TestingSession() as db:
        assert db.query(EventoMonitorImpressora).count() == 0
        assert db.get(EstadoMonitorImpressora, ativo_id).suprimentos[0]["percentual"] == 98


def test_limite_global_e_por_planta_com_monitor_fechado(client):
    with TestingSession.begin() as db:
        outra = Planta(nome="Outra", sigla="OUT", ativa=True)
        db.add(outra)
        db.flush()
        for i in range(4):
            impressora(db, f"IMP1-{i}")
            impressora(db, f"IMP2-{i}", outra.id)
        from app.models.impressora import PoliticaMonitorImpressoras
        politica = monitor.PoliticaGeral(coleta_ativa=True, maximo_servidor=3, simultaneas=2)
        db.add(PoliticaMonitorImpressoras(escopo_id=0, valores=politica.model_dump()))

    agora = monitor.agora_utc()
    with TestingSession.begin() as db:
        trabalhos, _ = worker.selecionar(db, agora - timedelta(minutes=11), agora)
        assert len(trabalhos) == 3
        assert len({trabalho.planta_id for trabalho in trabalhos}) == 2


def test_ativacao_automaticamente_inicia_primeira_coleta_e_publica_horarios(client, auth_headers, monkeypatch):
    rota = "/api/v1/monitor/impressoras"
    agora = monitor.agora_utc()
    with TestingSession.begin() as db:
        ativo_id = impressora(db, "IMP-AUTOMATICA")
        trabalhos, _ = worker.selecionar(db, agora, agora)
        assert trabalhos == []

    politica = client.get(rota + "/configuracao-coleta", headers=auth_headers).json()["politica"]
    resposta = client.put(rota + "/configuracao-coleta", headers=auth_headers,
                           json={"politica": {**politica, "coleta_ativa": True, "intervalo_minutos": 20}})
    assert resposta.status_code == 200
    assert client.get(rota + "/leituras", headers=auth_headers).json()[str(ativo_id)]["verificado_em"] is None
    with TestingSession.begin() as db:
        trabalhos, _ = worker.selecionar(db, agora, agora)
        assert len(trabalhos) == 1 and not trabalhos[0].pedido

    monkeypatch.setattr(worker, "SessionLocal", TestingSession)
    monkeypatch.setattr(monitor, "agora_utc", lambda: agora)
    monkeypatch.setattr(snmp_service, "monitorar_suprimentos", lambda *_args, **_opcoes: ([], True))
    worker.executar(trabalhos[0])
    r = client.get(rota + "/leituras", headers=auth_headers)
    assert r.headers["cache-control"] == "no-store"
    leitura = r.json()[str(ativo_id)]
    assert leitura["comunicacao"] == "online"
    assert datetime.fromisoformat(leitura["verificado_em"]) == agora
    assert leitura["ultima_leitura_em"] is None

    with TestingSession.begin() as db:
        db.add(LeituraContador(ativo_id=ativo_id, contador=420, data_leitura=agora))
        antes, _ = worker.selecionar(db, agora, agora + timedelta(minutes=19))
        assert antes == []
        no_prazo, _ = worker.selecionar(db, agora, agora + timedelta(minutes=20))
        assert len(no_prazo) == 1
    atualizada = client.get(rota + "/leituras", headers=auth_headers).json()[str(ativo_id)]
    assert atualizada["ultima_leitura_em"] == leitura["verificado_em"]
