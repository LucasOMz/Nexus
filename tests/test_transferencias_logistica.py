"""Depois da aprovação: envio, trânsito, conferência na chegada e avaria."""
from __future__ import annotations

from app.models.core import Transferencia
from tests.conftest import TestingSession
from tests.test_transferencias import _ativo, _planta, _solicitar, _usuario


def _aprovada(client, auth_headers):
    a = _planta(client, auth_headers, "Bonito", "BON")
    b = _planta(client, auth_headers, "Tatuí", "TAT")
    ha = _usuario(client, auth_headers, "origem@teste.com", a)
    hb = _usuario(client, auth_headers, "destino@teste.com", b)
    ativo = _ativo(client, ha, a, "TR-0100")
    t = _solicitar(client, ha, a, ativo["id"], b, lote="L-1").json()
    assert client.post(f"/api/v1/transferencias/{t['id']}/aprovar", headers=hb).status_code == 200
    r = client.post(f"/api/v1/transferencias/{t['id']}/aprovar", headers=auth_headers)
    assert r.json()["status"] == "aprovada" and r.json()["requer_envio"] is True
    return t["id"], ha, hb, ativo


def _url(tid, acao):
    return f"/api/v1/transferencias/{tid}/{acao}"


def test_envio_e_recebimento_com_conferencia(client, auth_headers):
    tid, ha, hb, _ = _aprovada(client, auth_headers)
    # Quem recebe não registra o envio.
    assert client.post(_url(tid, "enviar"), data={"transporte": "Malote"}, headers=hb).status_code == 403
    r = client.post(_url(tid, "enviar"), data={"transporte": "Correios", "nota": "BR123"}, headers=ha)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["status"] == "em_transito" and corpo["nota"] == "BR123" and corpo["enviado_em"]
    assert corpo["lote"] == "L-1"
    # A origem não confere a própria entrega.
    assert client.post(_url(tid, "receber"), headers=ha).status_code == 403
    r = client.post(_url(tid, "receber"), data={"conferido_qr": "true"}, headers=hb)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "recebida" and r.json()["conferido_qr"] is True
    assert r.json()["avaria_pendente"] is False
    # Não recebe duas vezes.
    assert client.post(_url(tid, "receber"), headers=hb).status_code == 400


def test_nova_transferencia_bloqueada_enquanto_a_caminho(client, auth_headers):
    tid, ha, hb, ativo = _aprovada(client, auth_headers)
    client.post(_url(tid, "enviar"), data={"transporte": "Motorista"}, headers=ha)
    with TestingSession() as db:
        destino = db.get(Transferencia, tid).planta_destino_id
        origem = db.get(Transferencia, tid).planta_origem_id
    # Ainda a caminho (e ainda da origem): não abre outro pedido para ele.
    r = _solicitar(client, ha, origem, ativo["id"], destino)
    assert r.status_code == 409


def test_avaria_abre_manutencao(client, auth_headers):
    tid, ha, hb, ativo = _aprovada(client, auth_headers)
    client.post(_url(tid, "enviar"), data={"transporte": "Correios"}, headers=ha)
    r = client.post(_url(tid, "receber"), data={"avaria": "Tela trincada"}, headers=hb)
    assert r.json()["avaria_pendente"] is True
    r = client.post(_url(tid, "avaria"), data={"acao": "manutencao"}, headers=hb)
    assert r.status_code == 200, r.text
    assert r.json()["avaria_pendente"] is False and r.json()["manutencao_id"]
    estado = client.get(f"/api/v1/ativos/{ativo['id']}", headers=auth_headers).json()["status"]
    assert estado == "manutencao"
    assert client.post(_url(tid, "avaria"), data={"acao": "ignorar"}, headers=hb).status_code == 400


def test_avaria_pode_ser_dispensada(client, auth_headers):
    tid, ha, hb, ativo = _aprovada(client, auth_headers)
    # Chegou em mãos: recebe direto da aprovada, sem envio registrado.
    r = client.post(_url(tid, "receber"), data={"avaria": "Risco na tampa"}, headers=hb)
    assert r.json()["status"] == "recebida"
    r = client.post(_url(tid, "avaria"), data={"acao": "ignorar"}, headers=hb)
    assert r.json()["avaria_pendente"] is False and r.json()["manutencao_id"] is None


def test_aprovada_antiga_nao_pede_envio(client, auth_headers):
    tid, ha, _, _ = _aprovada(client, auth_headers)
    with TestingSession() as db:
        db.get(Transferencia, tid).requer_envio = None   # como as aprovadas antes da logística
        db.commit()
    assert client.post(_url(tid, "enviar"), data={"transporte": "Malote"}, headers=ha).status_code == 400
    assert client.get("/api/v1/transferencias", headers=auth_headers).json()["em_andamento"] == 0


def test_pedido_antigo_muda_de_planta_na_aprovacao(client, auth_headers):
    a = _planta(client, auth_headers, "Bonito", "BON")
    b = _planta(client, auth_headers, "Tatuí", "TAT")
    ha = _usuario(client, auth_headers, "origem@teste.com", a)
    hb = _usuario(client, auth_headers, "destino@teste.com", b)
    ativo = _ativo(client, ha, a, "TR-0200")
    tid = _solicitar(client, ha, a, ativo["id"], b).json()["id"]
    with TestingSession() as db:
        db.get(Transferencia, tid).requer_envio = None   # aberto antes da etapa de envio
        db.commit()
    client.post(_url(tid, "aprovar"), headers=hb)
    client.post(_url(tid, "aprovar"), headers=auth_headers)
    assert client.get(f"/api/v1/ativos/{ativo['id']}", headers=auth_headers).json()["planta_id"] == b
