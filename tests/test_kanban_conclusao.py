"""Concluir no estilo do Planner.

A atividade concluída fica na própria coluna (a tela a mostra recolhida sob
"Concluídas"). Nada muda de coluna ao concluir nem ao arrastar.

## Os bugs travados aqui

* A rota alternava: um clique duplo, ou uma tela desatualizada, concluía e
  reabria na hora. Agora a tela manda o estado desejado.
* Restaurar uma atividade cuja coluna estava arquivada a deixava invisível.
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


def _concluir(client, h, atividade_id, concluida):
    r = client.post(f"{API}/atividades/{atividade_id}/concluir", headers=h, json={"concluida": concluida})
    assert r.status_code == 200, r.text
    return r.json()


def test_concluir_e_reabrir_ficam_na_mesma_coluna(client, auth_headers):
    fazer = _bucket(client, auth_headers, "A fazer")
    _bucket(client, auth_headers, "Concluído")
    tarefa = _atividade(client, auth_headers, fazer["id"], "trocar switch")

    r = _concluir(client, auth_headers, tarefa["id"], True)
    assert r["concluida"] and r["concluida_em"] and r["bucket_id"] == fazer["id"]
    r = _concluir(client, auth_headers, tarefa["id"], False)
    assert not r["concluida"] and r["concluida_em"] is None and r["bucket_id"] == fazer["id"]


def test_clique_duplo_nao_desfaz(client, auth_headers):
    fazer = _bucket(client, auth_headers, "A fazer")
    tarefa = _atividade(client, auth_headers, fazer["id"], "x")
    primeira = _concluir(client, auth_headers, tarefa["id"], True)
    segunda = _concluir(client, auth_headers, tarefa["id"], True)
    assert segunda["concluida"] and segunda["concluida_em"] == primeira["concluida_em"]


def test_arrastar_nao_muda_a_conclusao(client, auth_headers):
    fazer = _bucket(client, auth_headers, "A fazer")
    feito = _bucket(client, auth_headers, "Concluído")
    tarefa = _atividade(client, auth_headers, fazer["id"], "x")
    r = client.post(f"{API}/atividades/{tarefa['id']}/mover", headers=auth_headers,
                    json={"bucket_id": feito["id"], "no_fim": True}).json()
    assert r["bucket_id"] == feito["id"] and not r["concluida"]


def test_sem_corpo_continua_alternando(client, auth_headers):
    fazer = _bucket(client, auth_headers, "A fazer")
    tarefa = _atividade(client, auth_headers, fazer["id"], "x")
    assert client.post(f"{API}/atividades/{tarefa['id']}/concluir", headers=auth_headers).json()["concluida"]
    assert not client.post(f"{API}/atividades/{tarefa['id']}/concluir", headers=auth_headers).json()["concluida"]


def test_restaurar_atividade_de_coluna_arquivada_aparece(client, auth_headers):
    fazer = _bucket(client, auth_headers, "A fazer")
    andamento = _bucket(client, auth_headers, "Em andamento")
    tarefa = _atividade(client, auth_headers, andamento["id"], "x")
    assert client.delete(f"{API}/buckets/{andamento['id']}", headers=auth_headers).status_code == 200
    assert client.post(f"{API}/atividades/{tarefa['id']}/restaurar", headers=auth_headers).status_code == 200
    quadro = {b["nome"]: b for b in client.get(API, headers=auth_headers).json()}
    assert [a["id"] for a in quadro["A fazer"]["atividades"]] == [tarefa["id"]]
    assert fazer["id"] == quadro["A fazer"]["id"]
