"""Painel do gestor: indicadores, decisões, riscos e o resumo por e-mail."""
from datetime import date, datetime, timedelta, timezone

from app.models.agente import TokenAgente
from app.models.core import Categoria, Departamento, Manutencao, Planta, Transferencia, Usuario
from app.models.ti import AtivoTI
from tests.conftest import TestingSession
from tests.test_painel_gestor import cadastrar, token_usuario

ROTA = "/api/v1/painel-gestor"


def _h(auth_headers):
    return {**auth_headers, "X-Planta-Id": "1"}


def test_visao_monta_indicadores_decisoes_riscos_e_cobertura(client, auth_headers):
    agora = datetime.now(timezone.utc)
    hoje = date.today()
    with TestingSession.begin() as db:
        outra = Planta(nome="Filial", sigla="FIL", ativa=True)
        ti = Departamento(nome="TI", planta_id=1)
        rh = Departamento(nome="RH", planta_id=1)
        notebook = Categoria(nome="Notebook", planta_id=1)
        db.add_all([outra, ti, rh, notebook])
        db.flush()
        a = cadastrar(db, 1, "PC-1", departamento_id=ti.id, categoria_id=notebook.id, valor=1000,
                      data_garantia=hoje - timedelta(days=10))
        b = cadastrar(db, 1, "PC-2", departamento_id=ti.id, categoria_id=notebook.id, valor=2000)
        c = cadastrar(db, 1, "PC-3", departamento_id=rh.id, categoria_id=notebook.id)
        for i, (ativo, coleta) in enumerate([(a, agora), (b, agora - timedelta(days=10)), (c, None)]):
            db.add(AtivoTI(ativo_id=ativo.id, hostname=ativo.patrimonio, inventario_em=coleta))
            db.add(TokenAgente(ativo_id=ativo.id, token_hash=f"visao-{i}", prefixo="visao"))
        # Manutenção: 300 neste período, 200 no anterior → +50%.
        db.add_all([
            Manutencao(ativo_id=a.id, status="concluida", custo=300, data_conclusao=agora - timedelta(days=3)),
            Manutencao(ativo_id=b.id, status="concluida", custo=200, data_conclusao=agora - timedelta(days=40)),
            Manutencao(ativo_id=b.id, status="aberta", orcamento=450, orcamento_status="pendente"),
        ])
        admin_id = db.query(Usuario).filter(Usuario.papel == "admin").first().id
        db.add(Transferencia(ativo_id=c.id, planta_origem_id=1, planta_destino_id=outra.id, motivo="realocacao",
                             solicitado_por_id=admin_id, status="aguardando_admin"))

    d = client.get(ROTA + "/visao", params={"dias": 30}, headers=_h(auth_headers))
    assert d.status_code == 200, d.text
    d = d.json()
    k = d["indicadores"]
    assert k["valor"]["valor_aquisicao"] == 3000
    assert (k["coleta"]["total"], k["coleta"]["recentes"], k["coleta"]["pct"]) == (3, 1, 33)
    assert (k["coleta"]["atrasada"], k["coleta"]["nunca"]) == (1, 1)
    assert {x["nome"]: x["pct"] for x in k["coleta"]["departamentos"]} == {"TI": 50, "RH": 0}
    assert k["manutencao"] == {"valor": 300, "anterior": 200, "delta_pct": 50}

    decisoes = {x["tipo"]: x for x in d["decisoes"]}
    assert decisoes["transferencia"]["titulo"] == "1 transferência para aprovar"
    assert "→ Filial" in decisoes["transferencia"]["detalhe"]
    assert decisoes["orcamento"]["detalhe"].startswith("R$ 450")

    riscos = {x["tipo"]: x for x in d["riscos"]}
    assert riscos["garantia"]["titulo"] == "1 em uso com garantia vencida"
    assert riscos["garantia"]["filtro"] == {"garantia": "vencida_em_uso"}

    # O mesmo filtro abre a lista de ativos.
    lista = client.get("/api/v1/ativos", params={"dominio": "ti", "garantia": "vencida_em_uso"}, headers=_h(auth_headers)).json()
    itens = lista["items"] if isinstance(lista, dict) else lista
    assert [x["patrimonio"] for x in itens] == ["PC-1"]

    assert client.get(ROTA + "/visao", params={"dias": 15}, headers=_h(auth_headers)).status_code == 422


def test_sem_responsavel_conta_cada_ativo_uma_vez(client, auth_headers):
    """Duas subqueries do parque viravam produto cartesiano: cada categoria
    era contada uma vez por ativo do parque (20 mil ativos → 480 s)."""
    with TestingSession.begin() as db:
        notebook = Categoria(nome="Notebook", planta_id=1)
        monitor = Categoria(nome="Monitor", planta_id=1)
        db.add_all([notebook, monitor])
        db.flush()
        cadastrar(db, 1, "NB-1", categoria_id=notebook.id)
        cadastrar(db, 1, "NB-2", categoria_id=notebook.id)
        cadastrar(db, 1, "MON-1", categoria_id=monitor.id)
        # No estoque: fazem parte do parque, mas não do risco.
        for i in range(4):
            cadastrar(db, 1, f"EST-{i}", categoria_id=monitor.id).status = "estoque"

    d = client.get(ROTA + "/visao", headers=_h(auth_headers))
    assert d.status_code == 200, d.text
    risco = {x["tipo"]: x for x in d.json()["riscos"]}["responsavel"]
    assert risco["titulo"] == "3 ativos sem responsável"
    assert risco["detalhe"] == "2 deles notebooks"


def test_sem_financeiro_nao_ve_dinheiro(client):
    with TestingSession.begin() as db:
        cadastrar(db, 1, "PC-9", valor=5000)
        gestor, _ = token_usuario(db, 1, "gerente", ["painel_gestor", "ativos", "manutencoes"])
    d = client.get(ROTA + "/visao", headers=gestor).json()
    assert d["indicadores"]["valor"] is None
    assert d["indicadores"]["manutencao"] is None
    assert all("R$" not in x["detalhe"] for x in d["decisoes"] + d["riscos"])


def test_resumo_por_email_vai_so_para_quem_pediu(client, auth_headers, monkeypatch):
    enviados = []
    from app.services import email_service

    monkeypatch.setattr(email_service, "enviar", lambda db, para, assunto, corpo, html=None: enviados.append((para, assunto, corpo)))
    r = client.post(ROTA + "/resumo-email", json={"dias": 7}, headers=_h(auth_headers))
    assert r.status_code == 200, r.text
    with TestingSession() as db:
        email = db.query(Usuario).filter(Usuario.papel == "admin").first().email
    assert r.json() == {"enviado_para": email}
    assert len(enviados) == 1 and enviados[0][0] == email
    assert "últimos 7 dias" in enviados[0][2]
    # Um destinatário no corpo é ignorado: o resumo só vai para o e-mail de quem pediu.
    r = client.post(ROTA + "/resumo-email", json={"dias": 7, "para": "fora@exemplo.com"}, headers=_h(auth_headers))
    assert r.status_code == 200 and enviados[-1][0] == email


def test_resumo_por_email_sem_smtp_explica(client, auth_headers):
    r = client.post(ROTA + "/resumo-email", json={"dias": 30}, headers=_h(auth_headers))
    assert r.status_code == 409
    assert "não está configurado" in r.json()["detail"]

