"""Ficha do ativo: resumo, alertas do agente, anexos, lembrete da garantia e escopo de planta."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from io import BytesIO

from PIL import Image

from app.core.security import create_access_token, hash_password
from app.models.core import Ativo, Planta, Usuario
from app.models.kanban import Atividade
from app.models.software import SoftwareInstalado
from app.models.ti import AtivoTI
from tests.conftest import TestingSession

API = "/api/v1/ativos"


def _ativo(client, h, serie, **extra):
    corpo = {"dominio": "ti", "patrimonio": serie, "numero_serie": serie, "modelo": "Latitude 5440",
             "marca": "Dell", **extra}
    r = client.post(API, json=corpo, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _coleta(ativo_id, detalhes, quando=None):
    with TestingSession() as db:
        ficha = db.get(AtivoTI, ativo_id) or AtivoTI(ativo_id=ativo_id)
        ficha.cpu, ficha.ram_gb, ficha.so, ficha.hostname = "Core i5-1345U", 16, "Windows 11 Pro", "NB-ANA"
        ficha.inventario_json = json.dumps(detalhes)
        ficha.inventario_em = quando or datetime.now(timezone.utc)
        db.add(ficha)
        db.commit()


def test_ficha_traz_hardware_e_alertas_do_agente(client, auth_headers):
    fim = date.today() + timedelta(days=52)
    aid = _ativo(client, auth_headers, "PAT-1047", data_aquisicao=str(date.today() - timedelta(days=1000)),
                 data_garantia=str(fim), valor=7480, nota_fiscal="55.120")
    _coleta(aid, {
        "bios_versao": "1.18.0", "usuario_logado": "ana.souza",
        "disco_sistema": {"unidade": "C:", "total_gb": 512, "livre_gb": 110, "uso_pct": 78},
        "bateria": {"carga_pct": 90, "saude_pct": 64},
        "antivirus": [{"nome": "Windows Defender", "ativo": True, "atualizado": True, "assinatura_dias": 9}],
        "bitlocker": {"unidade": "C:", "protegido": True},
    })
    r = client.get(f"{API}/{aid}/ficha", headers=auth_headers)
    assert r.status_code == 200, r.text
    f = r.json()
    hw = f["hardware"]
    assert hw["online"] and hw["bios"] == "1.18.0" and hw["disco_uso_pct"] == 78 and hw["bateria_saude_pct"] == 64
    titulos = [a["titulo"] for a in f["alertas"]]
    assert "Antivírus desatualizado" in titulos
    assert "Disco com 78% de uso" in titulos
    assert "Garantia vence em 52 dias" in titulos
    assert titulos[-1] == "BitLocker ativo", "o que está bem vem por último"
    assert f["garantia"]["dias_restantes"] == 52 and 0 < f["garantia"]["pct_decorrido"] < 100
    assert f["valor_contabil"] is not None and f["valor_contabil"] < 7480
    assert client.get(f"{API}/{aid}", headers=auth_headers).json()["nota_fiscal"] == "55.120"


def test_coleta_atrasada_vira_alerta(client, auth_headers):
    aid = _ativo(client, auth_headers, "PAT-VELHO")
    assert client.patch(f"{API}/{aid}/status", json={"status": "em_uso"}, headers=auth_headers).status_code == 200
    _coleta(aid, {}, quando=datetime.now(timezone.utc) - timedelta(days=12))
    f = client.get(f"{API}/{aid}/ficha", headers=auth_headers).json()
    assert not f["hardware"]["online"]
    assert any(a["titulo"] == "Sem reportar há 12 dias" for a in f["alertas"])


def test_anexos_enviar_listar_baixar_excluir(client, auth_headers):
    aid = _ativo(client, auth_headers, "PAT-NF")
    img = BytesIO()
    Image.new("RGB", (8, 8), "white").save(img, format="PNG")
    r = client.post(f"{API}/{aid}/anexos", files={"file": ("nota.png", img.getvalue(), "image/png")}, headers=auth_headers)
    assert r.status_code == 201, r.text
    anexo = r.json()
    assert client.get(f"{API}/{aid}/ficha", headers=auth_headers).json()["contagens"]["anexos"] == 1
    lista = client.get(f"{API}/{aid}/anexos", headers=auth_headers).json()
    assert [a["nome_arquivo"] for a in lista] == ["nota.png"]
    baixado = client.get(f"{API}/{aid}/anexos/{anexo['id']}/download", headers=auth_headers)
    assert baixado.status_code == 200 and baixado.content.startswith(b"\x89PNG")
    assert client.delete(f"{API}/{aid}/anexos/{anexo['id']}", headers=auth_headers).status_code == 204
    assert client.get(f"{API}/{aid}/anexos", headers=auth_headers).json() == []


def test_lembrete_de_garantia_cria_atividade_uma_vez(client, auth_headers):
    fim = date.today() + timedelta(days=120)
    aid = _ativo(client, auth_headers, "PAT-GAR", data_garantia=str(fim))
    r = client.post(f"{API}/{aid}/lembrete-garantia", headers=auth_headers)
    assert r.status_code == 201, r.text
    assert r.json()["criada"] is True
    prazo = datetime.fromisoformat(r.json()["prazo"]).date()
    assert prazo == fim - timedelta(days=30)
    de_novo = client.post(f"{API}/{aid}/lembrete-garantia", headers=auth_headers).json()
    assert de_novo["criada"] is False and de_novo["id"] == r.json()["id"]
    with TestingSession() as db:
        atividade = db.get(Atividade, r.json()["id"])
        assert atividade.titulo == "Renovar garantia · PAT-GAR"
        assert [x.usuario_id for x in atividade.responsaveis] == [1]
    assert client.get(f"{API}/{aid}/ficha", headers=auth_headers).json()["garantia"]["lembrete_id"] == r.json()["id"]


def test_lembrete_exige_garantia(client, auth_headers):
    aid = _ativo(client, auth_headers, "PAT-SEM")
    assert client.post(f"{API}/{aid}/lembrete-garantia", headers=auth_headers).status_code == 400


def test_outra_planta_nao_ve_ficha_anexos_nem_software(client, auth_headers):
    with TestingSession() as db:
        outra = Planta(nome="Filial", sigla="FIL", ativa=True)
        db.add(outra)
        db.flush()
        alheio = Ativo(dominio="ti", tipo_item="ativo", patrimonio="FIL-1", numero_serie="NS-FIL-1",
                       planta_id=outra.id, status="estoque")
        db.add(alheio)
        db.flush()
        db.add(SoftwareInstalado(nome="Office", ativo_id=alheio.id, dominio="ti"))
        u = Usuario(nome="Técnico", email="tec@teste.com", senha_hash=hash_password("x12345"), papel="ti",
                    ativo=True, planta_id=1)
        db.add(u)
        db.commit()
        alheio_id, uid = alheio.id, u.id
    h = {"Authorization": f"Bearer {create_access_token(uid, 'ti', 'tec@teste.com')}"}
    assert client.get(f"{API}/{alheio_id}/ficha", headers=h).status_code == 404
    assert client.get(f"{API}/{alheio_id}/anexos", headers=h).status_code == 404
    assert client.get(f"{API}/{alheio_id}/software", headers=h).status_code == 404
    proprio = _ativo(client, auth_headers, "PAT-MEU")
    assert client.get(f"{API}/{proprio}/software", headers=h).status_code == 200


def test_qr_de_outra_planta_nao_sai(client, auth_headers):
    with TestingSession() as db:
        outra = Planta(nome="Filial QR", sigla="FQR", ativa=True)
        db.add(outra)
        db.flush()
        alheio = Ativo(dominio="ti", tipo_item="ativo", patrimonio="FQR-1", numero_serie="NS-FQR-1",
                       planta_id=outra.id, status="estoque")
        db.add(alheio)
        u = Usuario(nome="Técnico QR", email="tecqr@teste.com", senha_hash=hash_password("x12345"), papel="ti",
                    ativo=True, planta_id=1)
        db.add(u)
        db.commit()
        alheio_id, uid = alheio.id, u.id
    h = {"Authorization": f"Bearer {create_access_token(uid, 'ti', 'tecqr@teste.com')}"}
    assert client.get(f"/api/v1/qrcode/{alheio_id}", headers=h).status_code == 404
    assert client.post(f"/api/v1/qrcode/generate/{alheio_id}", headers=h).status_code == 404
    proprio = _ativo(client, auth_headers, "PAT-QR")
    r = client.get(f"/api/v1/qrcode/{proprio}", headers=h)
    assert r.status_code == 200 and r.json()["qr_data_url"].startswith("data:image/png")
