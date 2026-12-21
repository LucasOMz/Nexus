"""Concluir e a coluna "Concluído" andam juntos.

## O bug

Concluir só marcava a atividade: ela ficava escondida na coluna onde estava
("+1 concluída esta semana") e nunca chegava em "Concluído". Arrastar para
"Concluído" não concluía, e o cartão ali mostrava o botão de concluir; já os
concluídos mostravam o de reabrir ("voltar atividade"). E a rota alternava:
um clique duplo, ou uma tela desatualizada, desfazia a conclusão.
"""
from __future__ import annotations

API = "/api/v1/kanban"


def _bucket(client, h, nome):
    r = client.post(f"{API}/buckets", headers=h, json={"nome": nome})
    assert r.status_code == 200, r.text
    return r.json()


def _atividade(client, h, bucket_id, titulo):
    r = client.post(f"{API}/atividades", headers=h, json={"bucket_id": bucket_id, "titulo": titulo})
    assert r.status_code == 200, r.text
    return r.json()


def _quadro(client, h):
    return {b["nome"]: b for b in client.get(API, headers=h).json()}


def _concluir(client, h, atividade_id, concluida):
    r = client.post(f"{API}/atividades/{atividade_id}/concluir", headers=h, json={"concluida": concluida})
    assert r.status_code == 200, r.text
    return r.json()


def _montar(client, h):
    fazer = _bucket(client, h, "A fazer")
    andamento = _bucket(client, h, "Em andamento")
    feito = _bucket(client, h, "Concluído")
    return fazer, andamento, feito


def test_coluna_concluido_nasce_marcada_e_so_uma_por_planta(client, auth_headers):
    fazer, _, feito = _montar(client, auth_headers)
    assert feito["conclui"] and not fazer["conclui"]
    assert not _bucket(client, auth_headers, "Concluídas 2025")["conclui"], "a planta já tem uma"


def test_concluir_leva_para_concluido_no_topo_e_reabrir_devolve(client, auth_headers):
    fazer, andamento, feito = _montar(client, auth_headers)
    antiga = _atividade(client, auth_headers, feito["id"], "antiga")
    assert antiga["concluida"], "criar direto em Concluído já nasce concluída"
    tarefa = _atividade(client, auth_headers, andamento["id"], "trocar switch")

    r = _concluir(client, auth_headers, tarefa["id"], True)
    assert r["concluida"] and r["bucket_id"] == feito["id"]
    q = _quadro(client, auth_headers)
    assert [a["titulo"] for a in q["Concluído"]["atividades"]] == ["trocar switch", "antiga"]
    assert q["Em andamento"]["atividades"] == []

    r = _concluir(client, auth_headers, tarefa["id"], False)
    assert not r["concluida"] and r["bucket_id"] == fazer["id"], "reaberta volta para a primeira coluna"


def test_clique_duplo_nao_desfaz(client, auth_headers):
    fazer, _, feito = _montar(client, auth_headers)
    tarefa = _atividade(client, auth_headers, fazer["id"], "x")
    _concluir(client, auth_headers, tarefa["id"], True)
    r = _concluir(client, auth_headers, tarefa["id"], True)
    assert r["concluida"] and r["bucket_id"] == feito["id"]


def test_arrastar_para_concluido_conclui_e_tirar_reabre(client, auth_headers):
    fazer, andamento, feito = _montar(client, auth_headers)
    tarefa = _atividade(client, auth_headers, fazer["id"], "x")
    r = client.post(f"{API}/atividades/{tarefa['id']}/mover", headers=auth_headers,
                    json={"bucket_id": feito["id"], "no_fim": True}).json()
    assert r["concluida"]
    r = client.post(f"{API}/atividades/{tarefa['id']}/mover", headers=auth_headers,
                    json={"bucket_id": andamento["id"], "no_fim": True}).json()
    assert not r["concluida"]
    # Pelo campo "Bucket" do editor também.
    r = client.patch(f"{API}/atividades/{tarefa['id']}", headers=auth_headers,
                     json={"bucket_id": feito["id"], "titulo": "x"}).json()
    assert r["concluida"]


def test_sem_coluna_de_concluidas_so_marca(client, auth_headers):
    fazer = _bucket(client, auth_headers, "A fazer")
    tarefa = _atividade(client, auth_headers, fazer["id"], "x")
    r = _concluir(client, auth_headers, tarefa["id"], True)
    assert r["concluida"] and r["bucket_id"] == fazer["id"]


def test_marcar_outra_coluna_tira_a_marca_da_anterior(client, auth_headers):
    fazer, andamento, feito = _montar(client, auth_headers)
    aberta = _atividade(client, auth_headers, andamento["id"], "na coluna")
    r = client.patch(f"{API}/buckets/{andamento['id']}", headers=auth_headers, json={"conclui": True})
    assert r.status_code == 200 and r.json()["conclui"]
    q = _quadro(client, auth_headers)
    assert not q["Concluído"]["conclui"]
    assert q["Em andamento"]["atividades"][0]["id"] == aberta["id"]
    assert q["Em andamento"]["atividades"][0]["concluida"], "o que já estava nela conta como concluído"


def test_restaurar_atividade_de_coluna_arquivada_aparece(client, auth_headers):
    fazer, andamento, feito = _montar(client, auth_headers)
    tarefa = _atividade(client, auth_headers, andamento["id"], "x")
    assert client.delete(f"{API}/buckets/{andamento['id']}", headers=auth_headers).status_code == 200
    assert client.post(f"{API}/atividades/{tarefa['id']}/restaurar", headers=auth_headers).status_code == 200
    q = _quadro(client, auth_headers)
    assert [a["id"] for a in q["A fazer"]["atividades"]] == [tarefa["id"]]


def test_sem_corpo_continua_alternando(client, auth_headers):
    fazer, _, feito = _montar(client, auth_headers)
    tarefa = _atividade(client, auth_headers, fazer["id"], "x")
    r = client.post(f"{API}/atividades/{tarefa['id']}/concluir", headers=auth_headers).json()
    assert r["concluida"] and r["bucket_id"] == feito["id"]
    r = client.post(f"{API}/atividades/{tarefa['id']}/concluir", headers=auth_headers).json()
    assert not r["concluida"] and r["bucket_id"] == fazer["id"]


def test_atualizacao_marca_concluido_e_recolhe_as_escondidas(tmp_path):
    """Banco de antes da correção: a coluna "Concluído" ganha a marca e as
    concluídas escondidas nas outras colunas vão para ela."""
    from sqlalchemy import create_engine, text

    from app.database import _adicionar_colunas_faltantes
    from app.models import Base

    engine = create_engine(f"sqlite:///{tmp_path / 'antigo.db'}")
    Base.metadata.create_all(engine)
    with engine.begin() as con:
        con.execute(text("ALTER TABLE kanban_buckets DROP COLUMN conclui"))
        for i, nome in enumerate(("A fazer", "Concluído")):
            con.execute(text("INSERT INTO kanban_buckets (id, nome, ordem, created_at, updated_at) "
                             "VALUES (:i, :n, :i, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"), {"i": i + 1, "n": nome})
        for i, concluida in ((1, None), (2, "2026-12-01 10:00:00")):
            con.execute(text("INSERT INTO kanban_atividades (id, bucket_id, titulo, ordem, prioridade, progresso, "
                             "concluida_em, created_at, updated_at) VALUES (:i, 1, 't', :i, 'normal', 0, :c, "
                             "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"), {"i": i, "c": concluida})
    assert "kanban_buckets.conclui" in _adicionar_colunas_faltantes(engine)
    with engine.connect() as con:
        assert dict(con.execute(text("SELECT nome, conclui FROM kanban_buckets")).all()) == {"A fazer": 0, "Concluído": 1}
        assert dict(con.execute(text("SELECT id, bucket_id FROM kanban_atividades")).all()) == {1: 1, 2: 2}
    engine.dispose()
