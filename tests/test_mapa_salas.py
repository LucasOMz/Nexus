"""Mapa 3D por salas: andares, ocupação, impressoras e divergências da conferência."""
from __future__ import annotations

from tests.conftest import TestingSession


def _local(client, h, nome):
    r = client.post("/api/v1/localizacoes", json={"nome": nome}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _ativo(client, h, patrimonio, **extra):
    corpo = {"dominio": "ti", "patrimonio": patrimonio, "numero_serie": f"NS-{patrimonio}",
             "tipo_item": "ativo", "modelo": "ThinkPad", **extra}
    r = client.post("/api/v1/ativos", json=corpo, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def _sala(resposta, sala_id):
    return next(s for s in resposta["salas"] if s["id"] == sala_id)


def test_salas_trazem_ocupacao_e_impressora_sem_resposta(client, auth_headers):
    comercial = _local(client, auth_headers, "Comercial")
    a = _ativo(client, auth_headers, "MS-01", localizacao_id=comercial)
    _ativo(client, auth_headers, "MS-02", localizacao_id=comercial)
    imp = _ativo(client, auth_headers, "MS-IMP", dominio="impressora", localizacao_id=comercial, modelo="M432")
    with TestingSession() as db:
        from app.models.core import Ativo
        from app.models.impressora import EstadoMonitorImpressora
        db.get(Ativo, a["id"]).ultimo_usuario = "Juliana Reis"
        db.add(EstadoMonitorImpressora(ativo_id=imp["id"], endereco=None, comunicacao="sem_resposta",
                                       suprimentos=[], alertas_abertos={}))
        db.commit()

    r = client.get("/api/v1/mapas/1/salas", headers=auth_headers)
    assert r.status_code == 200, r.text
    corpo = r.json()
    sala = _sala(corpo, comercial)
    assert sala["ativos"] == 3
    assert sala["impressoras"] == 1
    assert sala["pessoas"] == 1
    assert sala["grupos"][0]["quantidade"] == 2
    assert corpo["editar"] is True


def test_layout_grava_andar_e_posicao(client, auth_headers):
    sala = _local(client, auth_headers, "Diretoria")
    _ativo(client, auth_headers, "MS-05", localizacao_id=sala)
    r = client.put("/api/v1/mapas/1/salas", headers=auth_headers, json={"salas": [
        {"id": sala, "andar": "2º andar", "x": 4, "y": 6, "largura": 10, "altura": 8}]})
    assert r.status_code == 200, r.text
    corpo = client.get("/api/v1/mapas/1/salas", headers=auth_headers).json()
    assert corpo["andares"] == ["2º andar"]
    s = _sala(corpo, sala)
    assert (s["andar"], s["x"], s["y"], s["largura"], s["altura"]) == ("2º andar", 4, 6, 10, 8)

    # Retângulo incompleto volta ao encaixe automático.
    client.put("/api/v1/mapas/1/salas", headers=auth_headers, json={"salas": [{"id": sala, "andar": "2º andar", "x": 1}]})
    s = _sala(client.get("/api/v1/mapas/1/salas", headers=auth_headers).json(), sala)
    assert s["x"] is None and s["largura"] is None


def test_layout_recusa_sala_inexistente(client, auth_headers):
    r = client.put("/api/v1/mapas/1/salas", headers=auth_headers, json={"salas": [{"id": 99999, "andar": "1º"}]})
    assert r.status_code == 404


def test_corrigir_aplica_o_que_a_conferencia_achou_fora_do_lugar(client, auth_headers):
    comercial = _local(client, auth_headers, "Comercial")
    almox = _local(client, auth_headers, "Almoxarifado")
    _ativo(client, auth_headers, "MS-10", localizacao_id=comercial)
    fora = _ativo(client, auth_headers, "MS-20", localizacao_id=almox)

    assert client.post(f"/api/v1/mapas/1/salas/{comercial}/corrigir", headers=auth_headers).status_code == 400

    cid = client.post("/api/v1/contagens", json={"nome": "Comercial", "localizacao_id": comercial, "dominio": "ti"},
                      headers=auth_headers).json()["id"]
    for codigo in ("MS-10", "MS-20"):
        client.post(f"/api/v1/contagens/{cid}/ler", json={"codigo": codigo}, headers=auth_headers)
    client.post(f"/api/v1/contagens/{cid}/finalizar", headers=auth_headers)

    sala = _sala(client.get("/api/v1/mapas/1/salas", headers=auth_headers).json(), comercial)
    assert [f["patrimonio"] for f in sala["conferencia"]["fora_do_lugar"]] == ["MS-20"]

    r = client.post(f"/api/v1/mapas/1/salas/{comercial}/corrigir", headers=auth_headers)
    assert r.status_code == 200 and r.json()["corrigidos"] == 1
    assert client.get(f"/api/v1/ativos/{fora['id']}", headers=auth_headers).json()["localizacao_id"] == comercial
    sala = _sala(client.get("/api/v1/mapas/1/salas", headers=auth_headers).json(), comercial)
    assert sala["conferencia"]["fora_do_lugar"] == []


# ---------------------------------------------------------------------------
# Cada departamento da planta é uma sala
# ---------------------------------------------------------------------------
def _departamento(client, h, nome):
    r = client.post("/api/v1/departamentos", json={"nome": nome}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _salas_por_nome(client, h):
    r = client.get("/api/v1/mapas/1/salas", headers=h)
    assert r.status_code == 200, r.text
    return {s["nome"]: s for s in r.json()["salas"]}


def test_departamento_vira_sala_com_os_ativos_dele(client, auth_headers):
    h = {**auth_headers, "X-Planta-Id": "1"}
    rh = _departamento(client, h, "RH")
    _departamento(client, h, "Diretoria")
    _ativo(client, h, "DEP-01", departamento_id=rh)
    _ativo(client, h, "DEP-02", departamento_id=rh)

    salas = _salas_por_nome(client, h)
    assert salas["RH"]["departamento_id"] == rh
    assert salas["RH"]["ativos"] == 2
    assert salas["Diretoria"]["ativos"] == 0, "departamento sem ativo também é sala"

    # Abrir de novo não duplica.
    assert len([s for s in _salas_por_nome(client, h) if s == "RH"]) == 1
    with TestingSession() as db:
        from app.models.core import Localizacao
        assert db.query(Localizacao).filter(Localizacao.departamento_id == rh).count() == 1


def test_sala_avulsa_de_mesmo_nome_e_aproveitada_e_nome_acompanha(client, auth_headers):
    h = {**auth_headers, "X-Planta-Id": "1"}
    sala = _local(client, h, "Compras")
    _ativo(client, h, "DEP-10", localizacao_id=sala)
    dep = _departamento(client, h, "compras")

    salas = _salas_por_nome(client, h)
    assert salas["compras"]["id"] == sala, "liga a sala que já existia, sem criar outra"
    assert salas["compras"]["ativos"] == 1

    assert client.put(f"/api/v1/departamentos/{dep}", json={"nome": "Suprimentos"}, headers=h).status_code == 200
    salas = _salas_por_nome(client, h)
    assert "Suprimentos" in salas and salas["Suprimentos"]["id"] == sala


def test_departamento_excluido_sai_do_mapa(client, auth_headers):
    h = {**auth_headers, "X-Planta-Id": "1"}
    dep = _departamento(client, h, "Marketing")
    assert "Marketing" in _salas_por_nome(client, h)
    assert client.delete(f"/api/v1/departamentos/{dep}", headers=h).status_code == 204
    assert "Marketing" not in _salas_por_nome(client, h)


def test_corrigir_na_sala_do_departamento_passa_o_ativo_para_ele(client, auth_headers):
    h = {**auth_headers, "X-Planta-Id": "1"}
    ti = _departamento(client, h, "TI")
    fin = _departamento(client, h, "Financeiro")
    a = _ativo(client, h, "DEP-20", departamento_id=fin)
    sala_ti = _salas_por_nome(client, h)["TI"]["id"]
    with TestingSession() as db:
        from app.models.contagem import Contagem, ContagemItem, StatusContagem
        c = Contagem(nome="Conf TI", planta_id=1, localizacao_id=sala_ti, status=StatusContagem.FINALIZADA)
        db.add(c)
        db.flush()
        db.add(ContagemItem(contagem_id=c.id, ativo_id=a["id"], codigo_lido="DEP-20"))
        db.commit()

    salas = _salas_por_nome(client, h)
    assert [x["id"] for x in salas["TI"]["conferencia"]["fora_do_lugar"]] == [a["id"]]
    r = client.post(f"/api/v1/mapas/1/salas/{sala_ti}/corrigir", headers=h)
    assert r.status_code == 200 and r.json()["corrigidos"] == 1, r.text
    with TestingSession() as db:
        from app.models.core import Ativo
        assert db.get(Ativo, a["id"]).departamento_id == ti
    assert _salas_por_nome(client, h)["TI"]["ativos"] == 1


def _andar(client, h, sala, andar, **geo):
    r = client.put("/api/v1/mapas/1/salas", headers=h, json={"salas": [{"id": sala, "andar": andar, **geo}]})
    assert r.status_code == 200, r.text


def test_renomear_andar_troca_em_todas_as_salas_e_mantem_a_posicao(client, auth_headers):
    a, b = _local(client, auth_headers, "Sala A"), _local(client, auth_headers, "Sala B")
    _ativo(client, auth_headers, "MS-RA", localizacao_id=a)
    _ativo(client, auth_headers, "MS-RB", localizacao_id=b)
    _andar(client, auth_headers, a, "1 andar", x=2, y=3, largura=6, altura=5)
    _andar(client, auth_headers, b, "1 andar")

    r = client.post("/api/v1/mapas/1/andares/renomear", headers=auth_headers, json={"de": "1 andar", "para": "1º andar"})
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "salas": 2, "juntou": False}
    corpo = client.get("/api/v1/mapas/1/salas", headers=auth_headers).json()
    assert corpo["andares"] == ["1º andar"]
    assert _sala(corpo, a)["andar"] == _sala(corpo, b)["andar"] == "1º andar"
    assert _sala(corpo, a)["x"] == 2, "renomear não mexe na posição"


def test_renomear_para_andar_existente_junta_os_dois(client, auth_headers):
    a, b = _local(client, auth_headers, "Sala C"), _local(client, auth_headers, "Sala D")
    _ativo(client, auth_headers, "MS-RC", localizacao_id=a)
    _ativo(client, auth_headers, "MS-RD", localizacao_id=b)
    _andar(client, auth_headers, a, "Térreo")
    _andar(client, auth_headers, b, "Terreo", x=1, y=1, largura=4, altura=4)
    r = client.post("/api/v1/mapas/1/andares/renomear", headers=auth_headers, json={"de": "Terreo", "para": "Térreo"})
    assert r.json()["juntou"] is True
    corpo = client.get("/api/v1/mapas/1/salas", headers=auth_headers).json()
    assert corpo["andares"] == ["Térreo"]
    assert _sala(corpo, b)["x"] is None, "no andar de destino a sala se encaixa ao lado das outras"


def test_excluir_andar_manda_as_salas_para_sem_andar(client, auth_headers):
    a = _local(client, auth_headers, "Sala E")
    _ativo(client, auth_headers, "MS-AND", localizacao_id=a)
    _andar(client, auth_headers, a, "Mezanino", x=1, y=1, largura=4, altura=4)

    r = client.post("/api/v1/mapas/1/andares/excluir", headers=auth_headers, json={"nome": "Mezanino"})
    assert r.status_code == 200, r.text
    corpo = client.get("/api/v1/mapas/1/salas", headers=auth_headers).json()
    assert "Mezanino" not in corpo["andares"]
    sala = _sala(corpo, a)
    assert sala["andar"] is None and sala["x"] is None
    assert sala["ativos"] == 1, "a sala e os ativos continuam"

    assert client.post("/api/v1/mapas/1/andares/excluir", headers=auth_headers, json={"nome": "Mezanino"}).status_code == 404
    assert client.post("/api/v1/mapas/1/andares/renomear", headers=auth_headers,
                       json={"de": "Mezanino", "para": "X"}).status_code == 404
