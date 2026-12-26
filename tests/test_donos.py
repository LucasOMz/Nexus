"""Dono do equipamento: atribuição pela lista de funcionários e histórico com os termos."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings
from app.core.security import create_access_token
from app.models.core import Ativo, LogAuditoria, Manutencao, Movimentacao, Usuario
from app.models.emprestimo import Emprestimo
from app.models.funcionario import Funcionario
from app.models.termo_entrega import EntregaTermo, ModeloTermoEntrega
from app.services import donos
from tests.conftest import TestingSession
from tests.test_ad_acesso import ad_ligado  # noqa: F401
from tests.test_funcionarios import OU_A, OU_B, TRASH, ad, listar, pessoa, pronto, sincronizar  # noqa: F401

API = "/api/v1/ativos"


@pytest.fixture(autouse=True)
def pasta(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "media_dir", str(tmp_path))


@pytest.fixture
def novo(pronto):  # noqa: F811
    def criar(patrimonio="NB-1", planta_id=1, dominio="ti", status="estoque"):
        with TestingSession.begin() as db:
            a = Ativo(patrimonio=patrimonio, numero_serie=patrimonio, dominio=dominio, status=status, planta_id=planta_id)
            db.add(a)
            db.flush()
            return a.id
    return criar


def atribuir(p, ativo_id, busca=None, **corpo):
    corpo = corpo or {"funcionario_id": pessoa(p, busca)["id"]}
    r = p.client.post(f"{API}/{ativo_id}/atribuir", json=corpo, headers=p.h)
    assert r.status_code == 200, r.text
    return r.json()


def historico(p, ativo_id):
    r = p.client.get(f"{API}/{ativo_id}/donos", headers=p.h)
    assert r.status_code == 200, r.text
    return r.json()


def nomes(p, ativo_id):
    return [(d["nome"], d["atual"]) for d in historico(p, ativo_id)]


def conta(planta_id, papel="ti"):
    with TestingSession.begin() as db:
        u = Usuario(nome="Técnico", email=f"tec{planta_id}{papel}@teste.com", senha_hash="x", papel=papel, ativo=True, planta_id=planta_id)
        db.add(u)
        db.flush()
        return {"Authorization": f"Bearer {create_access_token(u.id, papel)}"}


# ---------------------------------------------------------------------------
# Escolher a pessoa
# ---------------------------------------------------------------------------
def test_busca_traz_ativos_da_planta_e_quem_so_tem_conta(pronto, novo):  # noqa: F811
    aid = novo()
    rota = f"{API}/{aid}/pessoas"
    r = pronto.client.get(rota, params={"busca": "204655"}, headers=pronto.h).json()
    assert [(i["nome"], i["login"], i["equipamentos"], i["atual"]) for i in r["itens"]] == [("Bruno Costa", "bruno.costa", 0, False)]
    assert (r["dono"], r["lista"], r["planta"]) == (None, True, "Matriz")
    # Diego é da outra planta; desligado não aparece em lugar nenhum.
    assert pronto.client.get(rota, params={"busca": "diego"}, headers=pronto.h).json()["itens"] == []
    assert len(pronto.client.get(rota, params={"busca": "diego", "todas": True}, headers=pronto.h).json()["itens"]) == 1
    with TestingSession.begin() as db:
        db.add(Usuario(nome="Recepção Aurora", email="recepcao@teste.com", senha_hash="x", papel="leitor"))
    so_conta = pronto.client.get(rota, params={"busca": "recepcao"}, headers=pronto.h).json()["itens"]
    assert [i["nome"] for i in so_conta] == ["Recepção Aurora"] and so_conta[0]["usuario_id"]
    atribuir(pronto, aid, "bruno")
    pronto.ad.por("bruno.costa", TRASH)
    sincronizar(pronto.client, pronto.h)
    assert pronto.client.get(rota, params={"busca": "bruno", "todas": True}, headers=pronto.h).json()["itens"] == []


def test_tecnico_de_uma_planta_nao_ve_nem_escolhe_gente_de_outra(pronto, novo):  # noqa: F811
    aid, tecnico = novo(), conta(1)
    r = pronto.client.get(f"{API}/{aid}/pessoas", params={"busca": "diego", "todas": True}, headers=tecnico).json()
    assert r["itens"] == [] and r["todas"] is False
    diego = pessoa(pronto, "diego")["id"]
    assert pronto.client.post(f"{API}/{aid}/atribuir", json={"funcionario_id": diego}, headers=tecnico).status_code == 404
    bruno = pessoa(pronto, "bruno")["id"]
    assert pronto.client.post(f"{API}/{aid}/atribuir", json={"funcionario_id": bruno}, headers=tecnico).status_code == 200
    leitor = conta(1, "leitor")
    assert pronto.client.get(f"{API}/{aid}/pessoas", headers=leitor).status_code == 403
    assert pronto.client.get(f"/api/v1/admin/funcionarios/{bruno}/equipamentos", headers=tecnico).status_code == 403


def test_atribuir_cria_uma_conta_sem_acesso_so_uma_vez(pronto, novo):  # noqa: F811
    a, b = novo("NB-1"), novo("NB-2")
    atribuir(pronto, a, "bruno")
    atribuir(pronto, b, "bruno")
    with TestingSession() as db:
        c = db.query(Usuario).filter(Usuario.funcionario_id.is_not(None)).one()
        assert (c.nome, c.login_ad, c.email, c.ativo, c.origem) == ("Bruno Costa", "bruno.costa", "bruno@empresa.com", False, "ad")
    assert [e["patrimonio"] for e in pessoa(pronto, "bruno")["equipamentos"]] == ["NB-1", "NB-2"]


def test_pessoa_sem_email_tambem_recebe(pronto, novo):  # noqa: F811
    aid = novo()
    atribuir(pronto, aid, "julia")
    assert nomes(pronto, aid) == [("Júlia Santos", True)]
    assert pronto.client.get("/api/v1/usuarios", headers=pronto.h).status_code == 200


def test_quem_ja_tem_conta_no_nexus_usa_a_mesma(pronto, novo):  # noqa: F811
    with TestingSession.begin() as db:
        db.add(Usuario(id=70, nome="Bruno", email="outro@teste.com", senha_hash="x", papel="ti", login_ad="EMPRESA\\bruno.costa", origem="ad"))
    # A conta não aparece repetida ao lado do funcionário.
    aid = novo()
    r = pronto.client.get(f"{API}/{aid}/pessoas", params={"busca": "bruno"}, headers=pronto.h).json()
    assert len(r["itens"]) == 1
    atribuir(pronto, aid, "bruno")
    with TestingSession() as db:
        assert db.query(Usuario).filter(Usuario.funcionario_id.is_not(None)).one().id == 70


def test_escolha_invalida(pronto, novo):  # noqa: F811
    aid = novo()
    f = pessoa(pronto, "bruno")["id"]
    enviar = lambda corpo: pronto.client.post(f"{API}/{aid}/atribuir", json=corpo, headers=pronto.h).status_code  # noqa: E731
    assert enviar({}) == 422
    assert enviar({"funcionario_id": f, "usuario_id": 1}) == 422
    assert enviar({"funcionario_id": 9999}) == 404
    pronto.ad.por("bruno.costa", TRASH)
    sincronizar(pronto.client, pronto.h)
    assert enviar({"funcionario_id": f}) == 409


# ---------------------------------------------------------------------------
# Fica com a pessoa, não com o login
# ---------------------------------------------------------------------------
def test_mudar_nome_login_e_planta_nao_perde_o_equipamento(pronto, novo):  # noqa: F811
    aid = novo()
    atribuir(pronto, aid, "julia")
    dados = pronto.ad.pessoas.pop("julia.santos")
    pronto.ad.pessoas["julia.lima"] = {**dados, "nome": "Júlia Lima", "ou": OU_B}
    sincronizar(pronto.client, pronto.h)
    assert [e["patrimonio"] for e in pessoa(pronto, "julia.lima")["equipamentos"]] == ["NB-1"]
    assert nomes(pronto, aid) == [("Júlia Lima", True)]
    # O login antigo passa para outra pessoa: os equipamentos não vão junto.
    pronto.ad.por("julia.santos", OU_A, "Júlia Santos Neta")
    sincronizar(pronto.client, pronto.h)
    assert pessoa(pronto, "neta")["equipamentos"] == []
    outro = novo("NB-2")
    atribuir(pronto, outro, "neta")
    assert [e["patrimonio"] for e in pessoa(pronto, "neta")["equipamentos"]] == ["NB-2"]
    assert [e["patrimonio"] for e in pessoa(pronto, "julia.lima")["equipamentos"]] == ["NB-1"]


def test_excluir_a_conta_nao_devolve_o_equipamento(pronto, novo):  # noqa: F811
    aid = novo()
    atribuir(pronto, aid, "bruno")
    with TestingSession.begin() as db:
        db.query(Usuario).filter(Usuario.funcionario_id.is_not(None)).one().deleted_at = datetime.now(timezone.utc)
    pronto.ad.por("bruno.costa", TRASH)
    sincronizar(pronto.client, pronto.h)
    assert listar(pronto, situacao="pendente")["total"] == 1


# ---------------------------------------------------------------------------
# Histórico
# ---------------------------------------------------------------------------
def test_troca_de_dono_encerra_o_anterior_e_guarda_o_termo(pronto, novo):  # noqa: F811
    aid = novo()
    atribuir(pronto, aid, "bruno")
    atribuir(pronto, aid, "bruno")
    atribuir(pronto, aid, "julia")
    julia, bruno = historico(pronto, aid)
    assert (julia["nome"], julia["atual"], julia["ate"], julia["matricula"]) == ("Júlia Santos", True, None, "204790")
    assert (bruno["nome"], bruno["atual"]) == ("Bruno Costa", False) and bruno["ate"]
    assert bruno["termo"]["id"] != julia["termo"]["id"] and not bruno["termo"]["assinado"]
    assert pronto.client.get(f"{API}/{aid}/termos/{bruno['termo']['id']}/pdf", headers=pronto.h).content[:4] == b"%PDF"
    pagina = pronto.client.get(f"{API}/{aid}/ficha", headers=pronto.h).json()
    assert pagina["responsavel"]["nome"] == "Júlia Santos"
    # Na pessoa: um devolvido, com o termo dela.
    fid = pessoa(pronto, "bruno")["id"]
    rota = f"/api/v1/admin/funcionarios/{fid}"
    item, = pronto.client.get(f"{rota}/equipamentos", headers=pronto.h).json()
    assert (item["patrimonio"], item["atual"], item["termo"]["id"]) == ("NB-1", False, bruno["termo"]["id"])
    assert pronto.client.get(f"{rota}/termos/{bruno['termo']['id']}/pdf", headers=pronto.h).content[:4] == b"%PDF"
    assert pronto.client.get(f"{rota}/termos/{julia['termo']['id']}/pdf", headers=pronto.h).status_code == 404


def test_termo_assinado_aparece_no_periodo_certo(pronto, novo):  # noqa: F811
    aid = novo()
    atribuir(pronto, aid, "bruno")
    with TestingSession.begin() as db:
        db.add(ModeloTermoEntrega(id=1, nome="M", url_publica="https://x", prazo_horas=1, exigir_agente=False, campos=[], paginas=[], pdf=b"x"))
        db.flush()
        db.add(EntregaTermo(termo_id=1, modelo_id=1, criado_por=1, destinatario="b@x", login_ad="b", colaborador="B",
                            estado="assinado", convite_hash="h", expira_em=datetime.now(timezone.utc)))
    atribuir(pronto, aid, "julia")
    assert [d["termo"]["assinado"] for d in historico(pronto, aid)] == [False, True]


@pytest.mark.parametrize("como", ["status", "lote", "editar"])
def test_voltar_ao_estoque_encerra_o_periodo(pronto, novo, como):  # noqa: F811
    aid = novo()
    atribuir(pronto, aid, "bruno")
    r = {"status": lambda: pronto.client.patch(f"{API}/{aid}/status", json={"status": "estoque"}, headers=pronto.h),
         "lote": lambda: pronto.client.post(f"{API}/lote/status", json={"ids": [aid], "status": "estoque"}, headers=pronto.h),
         "editar": lambda: pronto.client.put(f"{API}/{aid}", json={"status": "estoque"}, headers=pronto.h)}[como]()
    assert r.status_code == 200, r.text
    dono, = historico(pronto, aid)
    assert not dono["atual"] and dono["ate"]
    assert pessoa(pronto, "bruno")["equipamentos"] == []
    with TestingSession() as db:
        assert db.query(Movimentacao).filter_by(tipo="devolucao").count() == 1
    # Depois de devolvido, a manutenção não devolve o equipamento ao antigo dono.
    m = pronto.client.post("/api/v1/manutencoes", json={"ativo_id": aid, "descricao": "x"}, headers=pronto.h).json()
    assert historico(pronto, aid)[0]["atual"] is False
    pronto.client.patch(f"/api/v1/manutencoes/{m['id']}", json={"status": "concluida"}, headers=pronto.h)
    with TestingSession() as db:
        assert db.query(Manutencao).count() == 1
        assert db.get(Ativo, aid).status.value != "em_uso"


def test_em_manutencao_continua_com_a_pessoa(pronto, novo):  # noqa: F811
    aid = novo()
    atribuir(pronto, aid, "bruno")
    pronto.client.post("/api/v1/manutencoes", json={"ativo_id": aid, "descricao": "x"}, headers=pronto.h)
    assert nomes(pronto, aid) == [("Bruno Costa", True)]
    assert len(pessoa(pronto, "bruno")["equipamentos"]) == 1


def _antigo(aid, *eventos, status):
    """Dados gravados antes desta versão, com data."""
    base = datetime(2025, 1, 1, 12, tzinfo=timezone.utc)
    with TestingSession.begin() as db:
        for dia, tipo, valor in eventos:
            quando = base + timedelta(days=dia)
            if tipo == "log":
                db.add(LogAuditoria(entidade="ativo", entidade_id=aid, acao="status", usuario_id=1, diff=valor, created_at=quando))
            elif tipo == "emprestimo":
                db.add(Emprestimo(ativo_id=aid, planta_id=1, situacao="devolvido", retirado_por_nome=valor, retirado_em=quando,
                                  devolvido_em=quando + timedelta(days=5)))
            else:
                db.add(Movimentacao(tipo=tipo, ativo_id=aid, destino_usuario_id=valor, usuario_id=1, data_mov=quando))
        db.get(Ativo, aid).status = status


def test_historico_antigo_usa_a_auditoria_e_os_emprestimos(pronto, novo):  # noqa: F811
    aid = novo()
    _antigo(aid, (0, "atribuicao", 1), (10, "log", {"de": "em_uso", "para": "estoque"}), (20, "emprestimo", "Visitante"),
            (40, "atribuicao", 1), status="descartado")
    ultimo, emprestimo, primeiro = historico(pronto, aid)
    assert primeiro["ate"].startswith("2025-01-11") and not primeiro["emprestimo"]
    assert (emprestimo["nome"], emprestimo["emprestimo"]) == ("Visitante", True)
    assert emprestimo["de"].startswith("2025-01-21") and emprestimo["ate"].startswith("2025-01-26")
    # Saiu da pessoa, mas ninguém registrou quando.
    assert (ultimo["atual"], ultimo["ate"]) == (False, None)


def test_descarte_em_lote_no_formato_antigo_da_auditoria():
    assert donos._para({"status": {"de": "em_uso", "para": "descartado"}}) == "descartado"
    assert donos._para({"status": "estoque"}) == "estoque"
    assert donos._para(None) is None


def test_emprestimo_conta_para_quem_levou(pronto, novo):  # noqa: F811
    aid = novo()
    atribuir(pronto, aid, "bruno")
    with TestingSession.begin() as db:
        uid = db.query(Usuario).filter(Usuario.funcionario_id.is_not(None)).one().id
        db.add(Usuario(id=71, nome="Julia", email="j@teste.com", senha_hash="x", papel="leitor", login_ad="julia.santos", origem="ad"))
    assert uid != 71
    prazo = (datetime.now(timezone.utc) + timedelta(days=5)).date().isoformat()
    r = pronto.client.post(f"{API}/{aid}/emprestimo", headers=pronto.h, json={
        "numero_chamado": "9", "devolucao_prevista": prazo, "usuario_id": 71, "observacoes": "com fonte"})
    assert r.status_code == 200, r.text
    assert pessoa(pronto, "bruno")["equipamentos"] == [] and len(pessoa(pronto, "julia")["equipamentos"]) == 1
    assert [(d["nome"], d["emprestimo"]) for d in historico(pronto, aid)] == [("Julia", True), ("Bruno Costa", False)]


def test_ligacao_automatica_na_sincronizacao(pronto):  # noqa: F811
    with TestingSession.begin() as db:
        db.add(Usuario(id=72, nome="Diego", email="d@teste.com", senha_hash="x", papel="ti", login_ad="diego.rocha", origem="ad"))
    sincronizar(pronto.client, pronto.h)
    with TestingSession() as db:
        f = db.get(Funcionario, db.get(Usuario, 72).funcionario_id)
        assert f.login == "diego.rocha"
    # Trocar o login da conta desfaz a ligação.
    r = pronto.client.put("/api/v1/usuarios/72", json={"login_ad": "outra.pessoa"}, headers=pronto.h)
    assert r.status_code == 200, r.text
    with TestingSession() as db:
        assert db.get(Usuario, 72).funcionario_id is None
