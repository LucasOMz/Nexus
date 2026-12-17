"""Descarte em lote: etapas, baixa do patrimônio e certificado com selo."""
from datetime import date, timedelta

from app.models.core import Ativo, Categoria, Planta
from tests.conftest import TestingSession
from tests.test_painel_gestor import token_usuario

ROTA = "/api/v1/descarte"


def cadastrar(db, planta, nome, **campos):
    campos.setdefault("status", "em_uso")
    ativo = Ativo(planta_id=planta, dominio="ti", patrimonio=nome, numero_serie=nome, **campos)
    db.add(ativo)
    db.flush()
    return ativo


def _h(auth_headers, planta=1):
    return {**auth_headers, "X-Planta-Id": str(planta)}


def _ativos():
    with TestingSession.begin() as db:
        desktop = Categoria(nome="Desktop", planta_id=1)
        impressora = Categoria(nome="Impressora", planta_id=1)
        db.add_all([desktop, impressora])
        db.flush()
        antigo = date.today() - timedelta(days=365 * 8)
        pc = cadastrar(db, 1, "PAT-0412", categoria_id=desktop.id, marca="HP", modelo="EliteDesk 600",
                       status="estoque", valor=3000, data_aquisicao=antigo)
        imp = cadastrar(db, 1, "IMP-02", categoria_id=impressora.id, marca="HP", modelo="M402", status="estoque")
        novo = cadastrar(db, 1, "PAT-0391", categoria_id=desktop.id, valor=4000, data_aquisicao=date.today() - timedelta(days=400))
        return pc.id, imp.id, novo.id


def test_lote_completo_emite_certificado_e_da_baixa(client, auth_headers):
    pc, imp, novo = _ativos()
    h = _h(auth_headers)

    painel = client.get(ROTA + "/painel", headers=h).json()
    assert painel["lote"] is None
    assert pc in {s["id"] for s in painel["sugestoes"]}  # depreciado e parado

    lote = client.post(ROTA + "/lotes", json={}, headers=h)
    assert lote.status_code == 201, lote.text
    lote = lote.json()
    assert lote["numero"] == f"DSC-{date.today().year}-001"

    lote = client.post(f"{ROTA}/lotes/{lote['id']}/itens", json={"ativo_ids": [pc, imp, novo]}, headers=h).json()
    itens = {i["patrimonio"]: i for i in lote["itens"]}
    assert itens["IMP-02"]["tratamento"] == "nao_aplica"  # impressora não guarda dados
    assert itens["PAT-0412"]["peso_kg"] == 7.5
    assert itens["PAT-0391"]["valor_contabil"] > 0  # ainda tem valor: baixa com perda
    assert lote["etapas"] == {"itens": True, "apagamento": False, "destino": False, "certificado": False}

    # Não emite com pendência — e diz o que falta.
    r = client.post(f"{ROTA}/lotes/{lote['id']}/emitir", headers=h)
    assert r.status_code == 400
    faltas = r.json()["detail"]["pendencias"]
    assert any("PAT-0412" in f for f in faltas["apagamento"]) and faltas["destino"]

    hoje = date.today().isoformat()
    for pat in ("PAT-0412", "PAT-0391"):
        r = client.patch(f"{ROTA}/lotes/{lote['id']}/itens/{itens[pat]['id']}",
                         json={"tratamento": "apagamento", "metodo": "DoD 5220.22-M", "tratado_em": hoje}, headers=h)
        assert r.status_code == 200, r.text
    futuro = (date.today() + timedelta(days=2)).isoformat()
    assert client.patch(f"{ROTA}/lotes/{lote['id']}/itens/{itens['PAT-0412']['id']}",
                        json={"tratado_em": futuro}, headers=h).status_code == 400

    lote = client.put(f"{ROTA}/lotes/{lote['id']}", json={"motivo": "sucata", "destinador_nome": "EcoTech Reciclagem",
                                                          "destinador_cnpj": "12.345.678/0001-90", "destinador_licenca": "CETESB 123"},
                      headers=h).json()
    assert lote["pronto"] is True

    # Um ativo não entra em dois lotes abertos.
    outro = client.post(ROTA + "/lotes", json={}, headers=h).json()
    r = client.post(f"{ROTA}/lotes/{outro['id']}/itens", json={"ativo_ids": [pc]}, headers=h)
    assert r.status_code == 409 and lote["numero"] in r.json()["detail"]
    client.delete(f"{ROTA}/lotes/{outro['id']}", headers=h)

    r = client.post(f"{ROTA}/lotes/{lote['id']}/emitir", headers=h)
    assert r.status_code == 200, r.text
    emitido = r.json()
    assert emitido["status"] == "emitido" and emitido["conferido"] is True
    assert [i["tratamento"] for i in emitido["certificado"]["itens"]] == ["Apagamento DoD 5220.22-M", "Não se aplica", "Apagamento DoD 5220.22-M"]
    with TestingSession() as db:
        assert {db.get(Ativo, i).status.value for i in (pc, imp, novo)} == {"descartado"}

    # Emitido não muda mais.
    assert client.put(f"{ROTA}/lotes/{lote['id']}", json={"destinador_nome": "X"}, headers=h).status_code == 409

    painel = client.get(ROTA + "/painel", headers=h).json()
    assert painel["ano"]["equipamentos"] == 3
    assert painel["ano"]["peso_kg"] == 7.5 + 9.0 + 7.5
    historico = client.get(ROTA + "/lotes", params={"status": "emitido"}, headers=h).json()
    assert [x["numero"] for x in historico] == [lote["numero"]]


def test_lote_de_outra_planta_nao_aparece(client, auth_headers):
    with TestingSession.begin() as db:
        outra = Planta(nome="Filial", sigla="FIL", ativa=True)
        db.add(outra)
        db.flush()
        outra_id = outra.id
        estranho = cadastrar(db, outra_id, "EXT-1").id
    lote = client.post(ROTA + "/lotes", json={}, headers=_h(auth_headers)).json()
    r = client.post(f"{ROTA}/lotes/{lote['id']}/itens", json={"ativo_ids": [estranho]}, headers=_h(auth_headers))
    assert r.status_code == 404
    assert client.get(f"{ROTA}/lotes/{lote['id']}", headers=_h(auth_headers, outra_id)).status_code == 404


def test_sem_modulo_nao_acessa_e_sem_financeiro_nao_ve_valor(client, auth_headers):
    pc, _, _ = _ativos()
    with TestingSession.begin() as db:
        sem, _ = token_usuario(db, 1, "estagiario", ["ativos"])
        leitor, _ = token_usuario(db, 1, "operador", ["ativos", "descarte"])
    assert client.get(ROTA + "/painel", headers=sem).status_code == 403
    lote = client.post(ROTA + "/lotes", json={}, headers=_h(auth_headers)).json()
    client.post(f"{ROTA}/lotes/{lote['id']}/itens", json={"ativo_ids": [pc]}, headers=_h(auth_headers))
    d = client.get(ROTA + "/painel", headers=leitor).json()
    assert d["lote"]["itens"][0]["valor_contabil"] is None
