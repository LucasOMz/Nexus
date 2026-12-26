"""Avisos por usuário: aparecem, ficam lidos, silenciam e viram histórico."""
from datetime import date, datetime, timedelta, timezone

from app.models.aviso import AvisoUsuario
from app.models.core import Ativo, Usuario
from app.models.impressora import EstadoMonitorImpressora
from app.services import avisos
from tests.conftest import TestingSession
from tests.test_painel_gestor import token_usuario

ROTA = "/api/v1/avisos"


def _emprestado(db, patrimonio, dias, planta=1):
    a = Ativo(planta_id=planta, dominio="ti", status="emprestado", patrimonio=patrimonio, numero_serie=patrimonio,
              modelo="Latitude", devolucao_prevista=date.today() + timedelta(days=dias))
    db.add(a)
    db.flush()
    return a


def test_ciclo_de_um_aviso(client, auth_headers):
    with TestingSession.begin() as db:
        atrasado = _emprestado(db, "PAT-0870", -5).id
        _emprestado(db, "PAT-0900", 2)

    d = client.get(ROTA, headers=auth_headers).json()
    titulos = {a["titulo"]: a for a in d["itens"]}
    assert "PAT-0870 deveria ter voltado" in titulos
    assert "5 dias de atraso" in titulos["PAT-0870 deveria ter voltado"]["detalhe"]
    assert titulos["PAT-0870 deveria ter voltado"]["rota"] == f"#/ativos?id={atrasado}"
    assert d["contagens"] == {"todos": 2, "nao_lidos": 2, "acao": 1}
    assert [a["titulo"] for a in client.get(ROTA, params={"filtro": "acao"}, headers=auth_headers).json()["itens"]] \
        == ["PAT-0870 deveria ter voltado"]

    # Sincronizar de novo não duplica.
    assert client.get(ROTA, headers=auth_headers).json()["contagens"]["todos"] == 2

    # O sino mostra os não lidos.
    assert client.get("/api/v1/notificacoes", headers=auth_headers).json()["nao_lidos"] == 2

    proximo = titulos["PAT-0900 volta em 2 dias"]["id"]
    assert client.post(f"{ROTA}/{proximo}/lido", headers=auth_headers).status_code == 200
    assert client.get(ROTA, headers=auth_headers).json()["contagens"]["nao_lidos"] == 1

    # Silenciar tira da lista e aparece em "Silenciados".
    alvo = titulos["PAT-0870 deveria ter voltado"]["id"]
    assert client.post(f"{ROTA}/{alvo}/silenciar", json={"horas": 24}, headers=auth_headers).status_code == 200
    d = client.get(ROTA, headers=auth_headers).json()
    assert alvo not in {a["id"] for a in d["itens"]}
    assert [s["id"] for s in d["silenciados"]] == [alvo]
    client.delete(f"{ROTA}/{alvo}/silenciar", headers=auth_headers)

    # Devolvido: o aviso fica no histórico como resolvido e sai de "pedem ação".
    with TestingSession.begin() as db:
        db.get(Ativo, atrasado).status = "estoque"
    d = client.get(ROTA, headers=auth_headers).json()
    resolvido = next(a for a in d["itens"] if a["id"] == alvo)
    assert resolvido["resolvido"] is True and resolvido["pede_acao"] is False
    assert d["contagens"]["acao"] == 0

    r = client.post(f"{ROTA}/lidos", json={}, headers=auth_headers).json()
    assert r["nao_lidos"] == 0


def test_aviso_que_piora_volta_a_ser_nao_lido(client, auth_headers):
    with TestingSession.begin() as db:
        a = _emprestado(db, "PAT-1", 1)
        ativo_id = a.id
    item = client.get(ROTA, headers=auth_headers).json()["itens"][0]
    client.post(f"{ROTA}/{item['id']}/lido", headers=auth_headers)
    # A mesma data de devolução, agora vencida: mesmo fato, pior.
    with TestingSession.begin() as db:
        aviso = db.get(AvisoUsuario, item["id"])
        aviso.nivel = "info"
        db.get(Ativo, ativo_id).devolucao_prevista = date.today() + timedelta(days=1)
    with TestingSession.begin() as db:
        db.query(AvisoUsuario).filter(AvisoUsuario.id == item["id"]).update({"chave": f"emprestimo:{ativo_id}:{date.today().isoformat()}"})
        db.get(Ativo, ativo_id).devolucao_prevista = date.today()
    d = client.get(ROTA, headers=auth_headers).json()
    atual = next(x for x in d["itens"] if x["id"] == item["id"])
    assert atual["titulo"] == "PAT-1 volta hoje" and atual["lido"] is False


def test_cada_um_ve_so_os_seus_e_respeita_planta_e_modulo(client, auth_headers):
    with TestingSession.begin() as db:
        _emprestado(db, "PAT-A", -1, planta=1)
        tecnico, _ = token_usuario(db, 1, "tecnico", ["ativos", "emprestimos"])
        sem_monitor, _ = token_usuario(db, 1, "suporte", ["ativos"])
        impressora = Ativo(planta_id=1, dominio="impressora", status="em_uso", patrimonio="IMP-RJ-01", numero_serie="IMP-RJ-01")
        db.add(impressora)
        db.flush()
        db.add(EstadoMonitorImpressora(ativo_id=impressora.id, comunicacao="sem_resposta",
                                       sucesso_em=datetime.now(timezone.utc) - timedelta(hours=2)))
    admin = client.get(ROTA, headers=auth_headers).json()
    titulos = [a["titulo"] for a in admin["itens"]]
    assert "IMP-RJ-01 sem resposta há 2 horas" in titulos
    meu = next(a for a in admin["itens"] if a["titulo"].startswith("PAT-A"))

    tec = client.get(ROTA, headers=tecnico).json()
    assert [a["titulo"] for a in tec["itens"]] == ["PAT-A deveria ter voltado"]
    # O id de um aviso de outra pessoa não existe para quem chama.
    assert client.post(f"{ROTA}/{meu['id']}/lido", headers=tecnico).status_code == 404
    # Sem o módulo do monitor, não recebe aviso de impressora.
    assert not any("IMP-RJ-01" in a["titulo"] for a in client.get(ROTA, headers=sem_monitor).json()["itens"])


def test_lidos_somem_depois_de_90_dias(client, auth_headers):
    with TestingSession.begin() as db:
        admin = db.query(Usuario).filter(Usuario.papel == "admin").first().id
        velho = datetime.now(timezone.utc) - timedelta(days=91)
        db.add(AvisoUsuario(usuario_id=admin, chave="velho", tipo="contrato", titulo="Antigo",
                            criado_em=velho, lido_em=velho, resolvido_em=velho))
    d = client.get(ROTA, headers=auth_headers).json()
    assert "Antigo" not in [a["titulo"] for a in d["itens"]]
    assert d["retencao_dias"] == 90


def test_duas_abas_ao_mesmo_tempo_nao_dao_erro(client, auth_headers, monkeypatch):
    """A outra aba grava os mesmos avisos entre a leitura e a gravação desta."""
    with TestingSession.begin() as db:
        _emprestado(db, "PAT-0870", -5)
    gravar = avisos._gravar_novos

    def outra_aba_antes(db, novos):
        gravar(db, [dict(a) for a in novos])
        gravar(db, novos)

    monkeypatch.setattr(avisos, "_gravar_novos", outra_aba_antes)
    assert client.get("/api/v1/notificacoes", headers=auth_headers).status_code == 200
    assert client.get(ROTA, headers=auth_headers).json()["contagens"]["todos"] == 1
