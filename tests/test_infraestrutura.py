"""Inventário de Infraestrutura: cadastro, rack, portas, mapa, permissão e descoberta automática."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.security import create_access_token, hash_password
from app.models.core import Ativo, Categoria, LogAuditoria, Planta, Usuario
from app.models.infraestrutura import AchadoInfra, AtivoInfra, DescobertaInfra, PortaInfra
from app.models.ti import AtivoTI
from app.services import csv_service, importar_ativos, infra_descoberta
from app.services import infraestrutura as infra
from tests.conftest import TestingSession

API = "/api/v1"
CHAVE = "chave-de-teste-com-tamanho-suficiente-1234567890"


@pytest.fixture
def criar(client, auth_headers):
    def _criar(serie, tipo="switch", espera=201, dados=None, **ficha):
        r = client.post(f"{API}/ativos", headers=auth_headers, json={
            "dominio": "infra", "numero_serie": serie, "patrimonio": serie, "marca": "Marca", "modelo": "Modelo", "status": "em_uso",
            "infra": {"tipo": tipo, "dados": dados, **ficha}})
        assert r.status_code == espera, r.text
        return r.json()
    return _criar


def _conta(inventarios, uid=60) -> dict[str, str]:
    with TestingSession.begin() as db:
        db.add(Usuario(id=uid, nome="Técnico", email=f"t{uid}@teste.com", senha_hash=hash_password("x" * 12), ativo=True, papel="ti",
                       planta_id=1, permissoes={"inventarios": inventarios} if inventarios else None))
    return {"Authorization": f"Bearer {create_access_token(uid, 'ti')}"}


def test_cadastra_edita_e_acha(client, auth_headers, criar):
    sw = criar("SW-1", nome="Switch da expedição", ip=" 192.0.2.6 ", mac="02-00-5e-10-00-01", dados={"portas": "24", "poe": True, "processador": "não é deste tipo"})
    ficha = sw["infra"]
    assert ficha["ip"] == "192.0.2.6" and ficha["mac"] == "02:00:5E:10:00:01"
    assert ficha["dados"] == {"portas": 24, "poe": True}
    for busca in ("192.0.2.6", "expedição", "02:00:5E"):
        assert client.get(f"{API}/ativos", params={"dominio": "infra", "search": busca}, headers=auth_headers).json()["total"] == 1
        assert client.get(f"{API}/busca", params={"q": busca}, headers=auth_headers).json()["total"] == 1
    assert client.get(f"{API}/ativos", params={"dominio": "infra", "grupo": "rede"}, headers=auth_headers).json()["total"] == 1
    assert client.get(f"{API}/ativos", params={"dominio": "infra", "grupo": "energia"}, headers=auth_headers).json()["total"] == 0
    # Editar só o que é comum não mexe na ficha.
    r = client.put(f"{API}/ativos/{sw['id']}", json={"modelo": "Outro"}, headers=auth_headers)
    assert r.status_code == 200 and r.json()["infra"]["nome"] == "Switch da expedição"
    assert client.get(f"{API}/ativos/{sw['id']}/ficha", headers=auth_headers).status_code == 200


@pytest.mark.parametrize("ficha", [{"ip": "300.1.1.1"}, {"mac": "123"}, {"tipo": "foguete"}, {"dados": {"portas": "muitas"}}, {"dados": {"portas": 9999}}])
def test_recusa_dado_errado(client, auth_headers, ficha):
    corpo = {"dominio": "infra", "numero_serie": "X", "infra": {"tipo": "switch", **ficha}}
    assert client.post(f"{API}/ativos", headers=auth_headers, json=corpo).status_code in (400, 422)


def test_rack_nao_aceita_dois_no_mesmo_lugar(client, auth_headers, criar):
    rack = criar("RK-1", "rack", altura_u=12)
    servidor = criar("SRV-1", "servidor", rack_id=rack["id"], rack_u=5, altura_u=2)
    assert "Posição ocupada" in criar("SW-1", espera=409, rack_id=rack["id"], rack_u=6)["detail"]
    assert "Não cabe" in criar("SW-2", espera=409, rack_id=rack["id"], rack_u=12, altura_u=2)["detail"]
    sw = criar("SW-3", rack_id=rack["id"], rack_u=7)
    dados = client.get(f"{API}/infraestrutura/racks", headers=auth_headers).json()["racks"][0]
    assert [i["codigo"] for i in dados["itens"]] == ["SW-3", "SRV-1"] and dados["livres_u"] == 9
    # O próprio lugar não conta como ocupado, e dá para trocar pela tela do rack.
    url = f"{API}/infraestrutura/{servidor['id']}/posicao"
    assert client.put(url, json={"rack_id": rack["id"], "rack_u": 4}, headers=auth_headers).status_code == 200
    assert client.put(url, json={"rack_id": rack["id"], "rack_u": 6}, headers=auth_headers).status_code == 409
    # Diminuir o rack com equipamento no alto é recusado.
    r = client.put(f"{API}/ativos/{rack['id']}", json={"infra": {"tipo": "rack", "altura_u": 6}}, headers=auth_headers)
    assert r.status_code == 409
    # Descartado, o equipamento libera a posição.
    assert client.put(f"{API}/ativos/{sw['id']}", json={"status": "descartado"}, headers=auth_headers).status_code == 200
    criar("SW-4", rack_id=rack["id"], rack_u=7)


def test_energia_nao_da_a_volta(client, auth_headers, criar):
    nobreak = criar("UPS-1", "nobreak")
    regua = criar("PDU-1", "pdu", energia_id=nobreak["id"])
    criar("SW-1", energia_id=regua["id"])
    criar("SW-2", espera=400, energia_id=criar("SW-9")["id"])
    r = client.put(f"{API}/ativos/{nobreak['id']}", json={"infra": {"tipo": "nobreak", "energia_id": regua["id"]}}, headers=auth_headers)
    assert r.status_code == 400 and "volta" in r.json()["detail"]
    mapa = client.get(f"{API}/infraestrutura/mapa", params={"ver": "energia"}, headers=auth_headers).json()
    assert len(mapa["ligacoes"]) == 2
    # Excluído, ninguém fica ligado em algo que não existe.
    assert client.delete(f"{API}/ativos/{regua['id']}", headers=auth_headers).status_code == 204
    with TestingSession() as db:
        assert db.scalar(select(AtivoInfra.energia_id).join(Ativo, Ativo.id == AtivoInfra.ativo_id).where(Ativo.numero_serie == "SW-1")) is None


def test_portas_na_mao_e_mapa(client, auth_headers, criar):
    a, b = criar("SW-1", dados={"portas": 4}), criar("SW-2", dados={"portas": 4})
    url = f"{API}/infraestrutura/{a['id']}/portas"
    portas = client.put(f"{url}/1", json={"ligado_em_id": b["id"], "vlan": 30}, headers=auth_headers).json()
    assert portas[0]["ligado_em"]["codigo"] == "SW-2" and portas[0]["situacao"] == "em_uso" and portas[1]["situacao"] == "livre"
    client.put(f"{url}/2", json={"ligado_em_texto": "Telefone da recepção", "ponto": "ADM-13"}, headers=auth_headers)
    client.put(f"{url}/3", json={"desativada": True}, headers=auth_headers)
    assert client.put(f"{url}/5", json={"ponto": "x"}, headers=auth_headers).status_code == 404
    assert client.put(f"{url}/4", json={"ligado_em_id": a["id"]}, headers=auth_headers).status_code == 400
    # Do outro lado, aparece de onde vem o cabo.
    chega = client.get(f"{API}/infraestrutura/{b['id']}/ligacoes", headers=auth_headers).json()["portas"][-1]
    assert chega["situacao"] == "chega" and chega["ligado_em"]["codigo"] == "SW-1" and chega["porta"] == 1
    mapa = client.get(f"{API}/infraestrutura/mapa", headers=auth_headers).json()
    assert len(mapa["nos"]) == 2 and mapa["ligacoes"] == [{"de": a["id"], "para": b["id"], "portas": {str(a["id"]): [1]}, "manual": True}]
    assert next(n for n in mapa["nos"] if n["id"] == a["id"])["pontas"] == {"outros": 1}


def test_so_abre_para_quem_o_administrador_marcar(client, auth_headers, criar):
    sw = criar("SW-1", dados={"portas": 2})
    padrao = _conta(None)
    for caminho in ("/infraestrutura/resumo", "/infraestrutura/racks", f"/infraestrutura/{sw['id']}/ligacoes", f"/ativos/{sw['id']}"):
        assert client.get(f"{API}{caminho}", headers=padrao).status_code in (403, 404), caminho
    assert client.get(f"{API}/ativos", params={"dominio": "infra"}, headers=padrao).status_code == 403
    assert "infra" not in client.get(f"{API}/inicio/quantidades", headers=padrao).json()
    marcado = _conta(["infra"], 61)
    assert client.get(f"{API}/infraestrutura/resumo", headers=marcado).json()["tipos"] == {"switch": 1}
    # Quem não abre Computadores vê que a porta está em uso, mas não por quem.
    with TestingSession.begin() as db:
        db.add(Ativo(id=900, planta_id=1, dominio="ti", numero_serie="NB", patrimonio="NB-1", status="em_uso", qr_payload="q900"))
        db.flush()
        db.add(PortaInfra(ativo_id=sw["id"], numero=1, ligado_em_id=900))
    porta = client.get(f"{API}/infraestrutura/{sw['id']}/ligacoes", headers=marcado).json()["portas"][0]
    assert porta["situacao"] == "em_uso" and porta["oculto"] and porta["ligado_em"] is None
    # Só o administrador mexe na descoberta.
    assert client.put(f"{API}/infraestrutura/descoberta", json={"ligada": False}, headers=marcado).status_code == 403


def test_traz_de_computadores_sem_perder_nada(client, auth_headers):
    with TestingSession.begin() as db:
        db.add(Categoria(id=70, nome="Servidor", dominio="ti"))
        for i, (serie, categoria) in enumerate((("S1", 70), ("S2", 70), ("S3", None)), 910):
            db.add(Ativo(id=i, planta_id=1, dominio="ti", numero_serie=serie, categoria_id=categoria, status="em_uso", qr_payload=f"q{i}"))
        db.flush()
        db.add(AtivoTI(ativo_id=910, hostname="SRV-ARQ", ip="192.0.2.12", mac_address="020000000012", ram_gb=64, armazenamento_gb=2000))
    achados = client.get(f"{API}/infraestrutura/em-computadores", headers=auth_headers).json()
    assert [a["codigo"] for a in achados] == ["S1", "S2"] and achados[0]["tipo"] == "servidor"
    assert client.post(f"{API}/infraestrutura/trazer", json={"ids": [912]}, headers=auth_headers).status_code == 409
    assert client.post(f"{API}/infraestrutura/trazer", json={"ids": [910]}, headers=auth_headers).json() == {"quantidade": 1}
    a = client.get(f"{API}/ativos/910", headers=auth_headers).json()
    assert a["dominio"] == "infra" and a["ti"] is None and a["qr_payload"] == "q910"
    assert a["infra"]["nome"] == "SRV-ARQ" and a["infra"]["mac"] == "02:00:00:00:00:12" and a["infra"]["dados"] == {"ram_gb": 64, "discos": "2000 GB"}
    with TestingSession() as db:
        # Ainda há um servidor em Computadores: a categoria passa a valer para todos.
        assert db.get(Categoria, 70).dominio is None
        assert db.scalar(select(LogAuditoria).where(LogAuditoria.acao == "mudar_inventario")) is not None


def test_transferido_sai_do_rack_e_dos_cabos(criar):
    rack, nobreak = criar("RK-1", "rack"), criar("UPS-1", "nobreak")
    sw = criar("SW-1", rack_id=rack["id"], rack_u=3, energia_id=nobreak["id"], dados={"portas": 2})
    outro = criar("SW-2", dados={"portas": 2})
    from app.routers.transferencias import _mover_ativo
    with TestingSession.begin() as db:
        db.add(Planta(id=2, nome="Boreal", sigla="BOR"))
        db.add_all([PortaInfra(ativo_id=outro["id"], numero=1, ligado_em_id=sw["id"]), PortaInfra(ativo_id=sw["id"], numero=1, ligado_em_id=outro["id"])])
        db.flush()
        _mover_ativo(db.get(Ativo, sw["id"]), 2)
    with TestingSession() as db:
        f = db.get(AtivoInfra, sw["id"])
        assert (f.rack_id, f.rack_u, f.energia_id) == (None, None, None)
        assert db.scalars(select(PortaInfra.ligado_em_id)).all() == [None, None]


def test_avisos_de_bateria_e_suporte(client, auth_headers, criar):
    criar("UPS-1", "nobreak", dados={"bateria_ate": (date.today() - timedelta(days=2)).isoformat()})
    criar("UPS-2", "nobreak", dados={"bateria_ate": (date.today() + timedelta(days=200)).isoformat()})
    criar("FW-1", "firewall", suporte_ate=(date.today() + timedelta(days=20)).isoformat())
    prazos = client.get(f"{API}/infraestrutura/resumo", headers=auth_headers).json()["prazos"]
    assert [(p["qual"], p["codigo"]) for p in prazos] == [("bateria", "UPS-1"), ("suporte", "FW-1")]
    titulos = [a["titulo"] for a in client.get(f"{API}/avisos", headers=auth_headers).json()["itens"]]
    assert "Bateria do UPS-1 venceu" in titulos and "Suporte do FW-1 vence em 20 dias" in titulos
    atencao = client.get(f"{API}/inicio/geral", headers=auth_headers).json()["atencao"]
    assert {"Baterias de nobreak para trocar", "Suporte de equipamento vencendo"} <= {i["titulo"] for i in atencao}


def test_importa_pela_planilha_e_volta_no_csv(client, monkeypatch):
    monkeypatch.setattr("app.services.backup_service.criar_backup", lambda *a, **k: {"arquivo": "teste.dump", "tamanho": 0})
    cab = "patrimonio;dominio;numero_serie;tipo;nome;ip;rack;rack_u;altura_u;portas"
    csv = "\n".join((cab, "RK-1;infraestrutura;R1;rack;Rack do CPD;;;;20;", "SW-1;infraestrutura;S1;switch;Principal;192.0.2.2;RK-1;12;1;48"))
    with TestingSession() as db:
        r = importar_ativos.importar(csv.encode(), db, 1)
        assert not r.get("erros"), r
        sw = db.scalar(select(Ativo).where(Ativo.patrimonio == "SW-1"))
        assert sw.infra.rack_u == 12 and sw.infra.dados == {"portas": 48} and sw.infra.rack_id
        pacote = csv_service.exportar_zip(db)
        # O pacote refaz a ficha, o rack e a posição.
        for a in db.scalars(select(Ativo)):
            a.infra = None
        db.commit()
        csv_service.importar_zip(db, pacote, dry_run=False)
        db.commit()
    with TestingSession() as db:
        sw = db.scalar(select(Ativo).where(Ativo.patrimonio == "SW-1"))
        rack = db.scalar(select(Ativo.id).where(Ativo.patrimonio == "RK-1"))
        assert (sw.infra.rack_id, sw.infra.rack_u, sw.infra.dados) == (rack, 12, {"portas": 48})


# ---------------------------------------------------------------------------
# Descoberta
# ---------------------------------------------------------------------------
def _tabelas(portas=4, *, macs=(), lldp=()):
    """Como um switch responde: interfaces 101, 102… e a VLAN 1, que não é porta."""
    ifs = [str(100 + n) for n in range(1, portas + 1)]
    t = {"if_tipo": [(i, 6) for i in ifs] + [("1", 53)], "if_descr": [(i, f"GigabitEthernet1/0/{int(i) - 100}".encode()) for i in ifs] + [("1", b"Vlan1")],
         "if_situacao": [(i, 1 if n < 3 else 2) for n, i in enumerate(ifs)], "if_mbps": [(i, 1000) for i in ifs],
         "ponte_if": [(str(n), int(i)) for n, i in enumerate(ifs, 1)], "vlan_porta": [(str(n), 10) for n in range(1, portas + 1)],
         "serie": [("1", b""), ("1001", b"SERIE-1")], "if_mac": [("101", bytes([2, 0, 0, 0, 1, 1]))],
         "mac_porta_vlan": [(f"10.{'.'.join(str(int(x, 16)) for x in mac.split(':'))}", porta) for mac, porta in macs]}
    for porta, ip, nome, faz in lldp:
        i = f"0.{porta}.1"
        t.setdefault("lldp_nome", []).append((i, nome.encode()))
        t.setdefault("lldp_faz", []).append((i, bytes([faz, 0])))
        t.setdefault("lldp_ip", []).append((f"{i}.1.4.{ip}", 1))
    return t


def test_traduz_a_resposta_do_switch():
    lido = infra_descoberta.interpretar("192.0.2.2", {"nome": b"CORE", "descricao": b"Cisco  Catalyst\r\n9200"}, _tabelas(
        macs=[("02:00:00:00:00:AA", 1), ("01:00:5E:00:00:01", 1)], lldp=[(2, "192.0.2.3", "SW-EXP", 0x28), (3, "192.0.2.9", "Fone", 0x24), (4, "8.8.8.8", "Fora", 0x28)]))
    assert (lido.nome, lido.descricao, lido.serie, lido.mac) == ("CORE", "Cisco Catalyst 9200", "SERIE-1", "02:00:00:00:01:01")
    assert [p.numero for p in lido.portas] == [1, 2, 3, 4] and [p.em_uso for p in lido.portas] == [True, True, True, False]
    assert lido.portas[0].macs == ["02:00:00:00:00:AA"] and lido.portas[0].vlan == 10 and lido.portas[3].velocidade is None
    assert lido.portas[1].vizinho.papel == "rede" and lido.portas[1].vizinho.ip == "192.0.2.3"
    assert lido.portas[2].vizinho.papel == "outro"
    # Endereço da internet nunca é seguido: a senha de leitura não sai da rede.
    assert lido.portas[3].vizinho.ip is None


REDE = {
    "192.0.2.2": lambda: infra_descoberta.interpretar("192.0.2.2", {"nome": b"CORE", "descricao": b"Cisco Catalyst 9200"}, _tabelas(
        macs=[("02:00:00:00:00:AA", 1), ("02:00:00:00:00:BB", 3)], lldp=[(2, "192.0.2.3", "SW-EXP", 0x28)])),
    "192.0.2.3": lambda: infra_descoberta.interpretar("192.0.2.3", {"nome": b"SW-EXP", "descricao": b"Aruba 6000 switch"}, {
        **_tabelas(lldp=[(1, "192.0.2.2", "CORE", 0x28), (2, "192.0.2.8", "AP-1", 0x10)]), "serie": [("1", b"SERIE-2")],
        "if_mac": [("101", bytes([2, 0, 0, 0, 2, 2]))]}),
}


def _ler(ip, _senha):
    return REDE[ip]() if ip in REDE else None


@pytest.fixture
def descoberta(client, auth_headers, monkeypatch):
    monkeypatch.setenv("NEXUS_CHAVE_LICENCAS", CHAVE)
    monkeypatch.setattr(infra_descoberta, "SessionLocal", TestingSession)
    monkeypatch.setattr(infra_descoberta, "iniciar_leitura", lambda planta: infra_descoberta.executar(planta, _ler))
    planta = {**auth_headers, "X-Planta-Id": "1"}

    def configurar(**corpo):
        return client.put(f"{API}/infraestrutura/descoberta", json={"endereco": "192.0.2.2", "senha": "so-leitura", "ligada": True, **corpo}, headers=planta)
    return planta, configurar


def test_descoberta_nasce_desligada_e_pode_ser_desligada(client, criar, descoberta):
    planta, configurar = descoberta
    url = f"{API}/infraestrutura/descoberta"
    assert client.get(url, headers=planta).json()["ligada"] is False
    assert client.post(f"{url}/ler", headers=planta).status_code == 409
    assert configurar(endereco="8.8.8.8").status_code == 400 and configurar(senha=None).status_code == 400
    # O cadastro na mão funciona sem ela.
    criar("SW-1", dados={"portas": 2})

    assert configurar().json()["ligada"] is True
    texto = client.get(url, headers=planta).text
    assert "so-leitura" not in texto and '"tem_senha":true' in texto
    with TestingSession() as db:
        assert b"so-leitura" not in db.get(DescobertaInfra, 1).comunidade_cifrada
        assert "so-leitura" not in str([x.diff for x in db.scalars(select(LogAuditoria))])
    assert client.post(f"{url}/ler", headers=planta).status_code == 202
    assert len(client.get(f"{url}/achados", headers=planta).json()) == 3

    # Desligar mantém a senha guardada, e nada mais é lido nem mostrado.
    assert configurar(ligada=False, senha=None).json() | {"ultima_em": None} == {
        "ligada": False, "endereco": "192.0.2.2", "tem_senha": True, "intervalo_horas": None, "lendo": False, "ultima_em": None,
        "ultimo_erro": None, "disponivel": True, "precisa_planta": False}
    assert client.get(f"{url}/achados", headers=planta).json() == []
    with TestingSession() as db:
        assert infra_descoberta.vencidas(db) == [] and infra_descoberta.reservar(db, 1) is False
    assert client.delete(f"{url}/senha", headers=planta).status_code == 204
    assert client.get(url, headers=planta).json()["tem_senha"] is False


def test_descoberta_segue_os_vizinhos_e_nao_apaga_o_que_foi_digitado(client, auth_headers, criar, descoberta):
    planta, configurar = descoberta
    core = criar("CORE-1", ip="192.0.2.2", nome="Switch principal", dados={"portas": 3})
    with TestingSession.begin() as db:
        db.add(Ativo(id=920, planta_id=1, dominio="ti", numero_serie="NB", patrimonio="NB-0271", status="em_uso", qr_payload="q920"))
        db.flush()
        db.add(AtivoTI(ativo_id=920, hostname="NB-ANA", mac_address="02-00-00-00-00-aa"))
    client.put(f"{API}/infraestrutura/{core['id']}/portas/3", json={"ligado_em_texto": "Relógio de ponto", "ponto": "P-3"}, headers=planta)
    configurar()
    client.post(f"{API}/infraestrutura/descoberta/ler", headers=planta)
    achados = client.get(f"{API}/infraestrutura/descoberta/achados", headers=planta).json()
    # O principal já era cadastrado; os outros dois esperam aprovação.
    assert {(a["ip"], a["tipo"], a["respondeu"]) for a in achados} == {("192.0.2.3", "switch", True), ("192.0.2.8", "access_point", False)}

    def portas():
        return client.get(f"{API}/infraestrutura/{core['id']}/ligacoes", headers=planta).json()["portas"]
    p = portas()
    assert p[0]["ligado_em"]["codigo"] == "NB-0271" and not p[0]["manual"] and p[0]["velocidade"] == 1000
    assert p[1]["ligado_em"] is None and p[1]["texto"] == "SW-EXP"
    assert len([x for x in p if x["numero"]]) == 4 and p[3]["situacao"] == "livre"
    # Aprovado, o vizinho vira cadastro e os dois lados se enxergam.
    ids = [a["id"] for a in achados if a["ip"] == "192.0.2.3"]
    assert client.post(f"{API}/infraestrutura/descoberta/adicionar", json={"ids": ids}, headers=planta).json() == {"quantidade": 1}
    p = portas()
    assert p[1]["ligado_em"]["nome"] == "SW-EXP"
    mapa = client.get(f"{API}/infraestrutura/mapa", headers=planta).json()
    assert len(mapa["ligacoes"]) == 1 and mapa["ligacoes"][0]["manual"] is False
    client.post(f"{API}/infraestrutura/descoberta/ler", headers=planta)
    with TestingSession() as db:
        porta = db.scalar(select(PortaInfra).where(PortaInfra.ativo_id == core["id"], PortaInfra.numero == 3))
        assert porta.ligado_em_texto == "Relógio de ponto" and porta.ponto == "P-3" and porta.lida_vizinho.startswith("Desconhecido")
        assert db.scalars(select(AchadoInfra.ip).where(AchadoInfra.ativo_id.is_(None))).all() == ["192.0.2.8"]
    # Ignorado, continua na lista para quem quiser voltar atrás.
    ap = [a["id"] for a in achados if a["ip"] == "192.0.2.8"]
    client.post(f"{API}/infraestrutura/descoberta/ignorar", json={"ids": ap}, headers=planta)
    assert [a["ignorado"] for a in client.get(f"{API}/infraestrutura/descoberta/achados", headers=planta).json()] == [True]


def test_switch_que_nao_responde_explica_o_que_conferir(client, descoberta):
    planta, configurar = descoberta
    configurar(endereco="192.0.2.99")
    client.post(f"{API}/infraestrutura/descoberta/ler", headers=planta)
    estado = client.get(f"{API}/infraestrutura/descoberta", headers=planta).json()
    assert "não respondeu" in estado["ultimo_erro"] and not estado["lendo"] and estado["ligada"]


def test_tipo_pelo_texto():
    assert [infra.tipo_infra(c, m, None) for c, m in (("Patch panel", None), ("DVR", None), ("Storage", None), ("Notebook", None), (None, "UniFi AP"))] == [
        "patch_panel", "gravador", "storage", None, "access_point"]


def test_consulta_pelo_tipo_conta_so_a_infraestrutura(client, criar):
    from app.services.inventario_ia import ConsultaInventario, Filtro, executar_consulta
    criar("SW-1", nome="Um")
    criar("SW-2", nome="Dois")
    criar("SRV-1", "servidor", nome="Três")
    with TestingSession() as db:
        for nome, esperado in (("switches", 2), ("servidores", 1), ("nobreaks", 0)):
            r = executar_consulta(db, ConsultaInventario(operacao="contar", filtros=[Filtro(campo="tipo_equipamento", operador="igual", valor=nome)]), None, ("ti", "infra"))
            assert r["total"] == esperado, (nome, r)


def test_access_point_anunciado_pelo_cdp():
    assert infra_descoberta._papel_cdp(b"\x00\x00\x00\x02") == "access_point"
    assert infra_descoberta._papel_cdp(b"\x00\x00\x00\x0a") == "rede"


def test_traz_de_computadores_o_que_foi_escolhido_na_mao(client, auth_headers):
    with TestingSession.begin() as db:
        db.add(Ativo(id=920, planta_id=1, dominio="ti", numero_serie="CX-1", modelo="Caixa 100%", status="em_uso", qr_payload="q920"))
        db.add(Ativo(id=921, planta_id=1, dominio="ti", numero_serie="CX-2", modelo="Com agente", status="em_uso", qr_payload="q921"))
        db.flush()
        db.add(AtivoTI(ativo_id=921, inventario_em=datetime(2026, 1, 1, tzinfo=timezone.utc)))
    url = f"{API}/infraestrutura/em-computadores"
    assert client.get(url, headers=auth_headers).json() == []
    assert [(a["id"], a["tipo"]) for a in client.get(url, params={"busca": "100%"}, headers=auth_headers).json()] == [(920, None)]
    assert client.get(url, params={"busca": "agente"}, headers=auth_headers).json() == []
    trazer = lambda **corpo: client.post(f"{API}/infraestrutura/trazer", json=corpo, headers=auth_headers).status_code  # noqa: E731
    assert trazer(ids=[920]) == 409 and trazer(ids=[920], tipos={"920": "inventado"}) == 422
    assert trazer(ids=[921], tipos={"921": "switch"}) == 409
    assert trazer(ids=[920], tipos={"920": "switch"}) == 200
    assert client.get(f"{API}/ativos/920", headers=auth_headers).json()["infra"]["tipo"] == "switch"
