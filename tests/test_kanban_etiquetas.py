"""Kanban: etiquetas, nota de espera e escopo por planta nas rotas com id."""
from __future__ import annotations

from app.models.core import Planta
from app.models.kanban import Atividade, Bucket
from tests.conftest import TestingSession

API = "/api/v1/kanban"


def _bucket(client, h, nome="A fazer"):
    r = client.post(f"{API}/buckets", headers=h, json={"nome": nome})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_etiquetas_e_espera_vao_e_voltam(client, auth_headers):
    b = _bucket(client, auth_headers)
    r = client.post(f"{API}/atividades", headers=auth_headers, json={
        "bucket_id": b, "titulo": "Orçamento de monitores", "prioridade": "normal",
        "etiquetas": ["Compras", "compras", " Rede,  Wi-Fi "], "aguardando": "esperando 2 fornecedores"})
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["etiquetas"] == ["Compras", "Rede Wi-Fi"], "repetida sai e a vírgula não quebra a etiqueta"
    assert a["aguardando"] == "esperando 2 fornecedores"

    # Editar só o título não apaga etiquetas nem a nota.
    r = client.patch(f"{API}/atividades/{a['id']}", headers=auth_headers,
                     json={"bucket_id": b, "titulo": "Orçamento de 10 monitores"})
    assert r.json()["etiquetas"] == ["Compras", "Rede Wi-Fi"] and r.json()["aguardando"]

    # Lista vazia e texto vazio limpam.
    r = client.patch(f"{API}/atividades/{a['id']}", headers=auth_headers,
                     json={"bucket_id": b, "titulo": "x", "etiquetas": [], "aguardando": ""})
    assert r.json()["etiquetas"] == [] and r.json()["aguardando"] is None

    quadro = client.get(API, headers=auth_headers).json()
    assert quadro[0]["atividades"][0]["etiquetas"] == []


def test_rotas_com_id_respeitam_a_planta(client, auth_headers):
    with TestingSession() as db:
        outra = Planta(nome="Filial KB", sigla="FKB", ativa=True)
        db.add(outra)
        db.flush()
        bucket = Bucket(nome="Deles", planta_id=outra.id, ordem=0)
        db.add(bucket)
        db.flush()
        tarefa = Atividade(bucket_id=bucket.id, titulo="Tarefa da filial", ordem=0)
        db.add(tarefa)
        db.commit()
        outra_id, bucket_id, tarefa_id = outra.id, bucket.id, tarefa.id

    # O administrador olhando a planta 1 no seletor não alcança a filial.
    h = {**auth_headers, "X-Planta-Id": "1"}
    assert client.patch(f"{API}/atividades/{tarefa_id}", headers=h,
                        json={"bucket_id": bucket_id, "titulo": "invadido"}).status_code == 404
    assert client.post(f"{API}/atividades/{tarefa_id}/concluir", headers=h).status_code == 404
    assert client.delete(f"{API}/atividades/{tarefa_id}", headers=h).status_code == 404
    assert client.post(f"{API}/atividades", headers=h,
                       json={"bucket_id": bucket_id, "titulo": "intruso"}).status_code == 404
    assert client.patch(f"{API}/buckets/{bucket_id}", headers=h, json={"nome": "x"}).status_code == 404
    with TestingSession() as db:
        assert db.get(Atividade, tarefa_id).titulo == "Tarefa da filial"

    # Na própria planta, segue normal.
    h2 = {**auth_headers, "X-Planta-Id": str(outra_id)}
    r = client.patch(f"{API}/atividades/{tarefa_id}", headers=h2, json={"bucket_id": bucket_id, "titulo": "ok"})
    assert r.status_code == 200, r.text


def test_editar_com_outro_bucket_move_o_cartao(client, auth_headers):
    a_fazer = _bucket(client, auth_headers, "A fazer")
    feito = _bucket(client, auth_headers, "Feito")
    ids = []
    for titulo in ("um", "dois"):
        r = client.post(f"{API}/atividades", headers=auth_headers, json={"bucket_id": a_fazer, "titulo": titulo})
        ids.append(r.json()["id"])
    r = client.patch(f"{API}/atividades/{ids[0]}", headers=auth_headers, json={"bucket_id": feito, "titulo": "um"})
    assert r.status_code == 200 and r.json()["bucket_id"] == feito
    quadro = {b["id"]: b for b in client.get(API, headers=auth_headers).json()}
    assert [a["titulo"] for a in quadro[feito]["atividades"]] == ["um"]
    assert [(a["titulo"], a["ordem"]) for a in quadro[a_fazer]["atividades"]] == [("dois", 0)], "a origem é renumerada"
