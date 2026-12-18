"""Mapa 3D repensado: tipo de cada equipamento, andar da sala e a visão do gestor da área."""
from __future__ import annotations

import pytest

from app.core.security import create_access_token
from app.models import Ativo, Departamento, Usuario
from app.models.enums import Dominio, StatusAtivo, TipoItem
from app.services.tipo_equipamento import tipo_por_texto
from tests.conftest import TestingSession


@pytest.mark.parametrize(("categoria", "modelo", "esperado"), [
    ("Rede", "Switch Cisco Catalyst 2960", "switch"),
    ("Rede", "Access Point UniFi U6", "ap"),
    ("Wi-Fi", "U6 Lite", "ap"),
    ("Rede", "Antena LiteBeam 5AC", "antenna"),
    ("Rede", "FortiGate 60F", "firewall"),
    ("Rede", "MikroTik hEX", "router"),
    ("Segurança", "Câmera dome Intelbras VIP 3230", "camera"),
    ("Energia", "Nobreak SMS 1500VA", "nobreak"),
    ("Monitor", "Dell P2422H", "monitor"),
    ("Celular", "Galaxy A54", "smartphone"),
    ("Notebook", "Qualquer", "notebook"),
    ("Desktop", "OptiPlex 7010", "desktop"),
    (None, "Latitude 5440", "notebook"),
    # A categoria decide antes do modelo.
    ("Switch", "Dell 1234", "switch"),
])
def test_classifica_o_equipamento_pelo_cadastro(categoria, modelo, esperado):
    assert tipo_por_texto(categoria, modelo) == esperado


def _cenario():
    """Planta 1 com três departamentos; o gestor gere Financeiro e é lotado em RH."""
    with TestingSession() as db:
        financeiro = Departamento(nome="Financeiro G", planta_id=1)
        rh = Departamento(nome="RH G", planta_id=1)
        comercial = Departamento(nome="Comercial G", planta_id=1)
        db.add_all([financeiro, rh, comercial])
        db.flush()
        gestor = Usuario(nome="Gestora Ana", email="gestora@teste.com", senha_hash="x", papel="leitor", ativo=True,
                         planta_id=1, departamento_id=rh.id,
                         permissoes={"inventarios": ["ti"], "modulos": ["mapa"]})
        sem_vinculo = Usuario(nome="Sem vínculo", email="semvinculo@teste.com", senha_hash="x", papel="leitor",
                              ativo=True, planta_id=1, permissoes={"inventarios": ["ti"], "modulos": ["mapa"]})
        db.add_all([gestor, sem_vinculo])
        db.flush()
        financeiro.gestor_id = gestor.id
        for i, (dep, modelo) in enumerate([(financeiro, "Switch Catalyst"), (financeiro, "ThinkPad E14"),
                                           (rh, "OptiPlex"), (comercial, "Access Point UniFi")]):
            db.add(Ativo(planta_id=1, departamento_id=dep.id, dominio=Dominio.TI, tipo_item=TipoItem.ATIVO,
                         status=StatusAtivo.EM_USO, patrimonio=f"GT-{i}", numero_serie=f"NS-GT-{i}", modelo=modelo))
        db.commit()
        return (
            {"Authorization": f"Bearer {create_access_token(gestor.id, 'leitor')}"},
            {"Authorization": f"Bearer {create_access_token(sem_vinculo.id, 'leitor')}"},
        )


def test_gestor_ve_so_os_departamentos_dele_sem_editar(client, auth_headers):
    gestor, sem_vinculo = _cenario()

    r = client.get("/api/v1/mapas/1/salas", headers=gestor)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["editar"] is False
    assert sorted(corpo["escopo"]) == ["Financeiro G", "RH G"]
    nomes = {s["nome"] for s in corpo["salas"]}
    assert nomes == {"Financeiro G", "RH G"}
    itens = [i["patrimonio"] for s in corpo["salas"] for i in s["itens"]]
    assert sorted(itens) == ["GT-0", "GT-1", "GT-2"]
    # O perfil de consulta não recebe o número de série.
    assert all(i["numero_serie"] is None for s in corpo["salas"] for i in s["itens"])
    financeiro = next(s for s in corpo["salas"] if s["nome"] == "Financeiro G")
    assert financeiro["gestor"] == "Gestora Ana"

    # Não pode mover sala de andar.
    sala = financeiro["id"]
    assert client.put("/api/v1/mapas/1/salas", headers=gestor, json={"salas": [{"id": sala, "andar": "1º"}]}).status_code == 403

    # Sem departamento nem gestão: o mapa explica o que falta.
    assert client.get("/api/v1/mapas/1/salas", headers=sem_vinculo).status_code == 403

    # A TI continua vendo a planta inteira.
    ti = client.get("/api/v1/mapas/1/salas", headers=auth_headers).json()
    assert ti["escopo"] is None and ti["editar"] is True
    assert {"Financeiro G", "RH G", "Comercial G"} <= {s["nome"] for s in ti["salas"]}


def test_equipamento_de_rede_vem_com_o_tipo_e_cada_ativo_listado(client, auth_headers):
    _cenario()
    corpo = client.get("/api/v1/mapas/1/salas", headers=auth_headers).json()
    financeiro = next(s for s in corpo["salas"] if s["nome"] == "Financeiro G")
    rede = [p for p in financeiro["pontos"] if p["tipo"] == "rede"]
    assert [(p["patrimonio"], p["modelo3d"], p["rotulo"]) for p in rede] == [("GT-0", "switch", "Switch")]
    assert {i["patrimonio"]: i["tipo"] for i in financeiro["itens"]} == {"GT-0": "switch", "GT-1": "notebook"}
    comercial = next(s for s in corpo["salas"] if s["nome"] == "Comercial G")
    assert comercial["pontos"][0]["modelo3d"] == "ap"


def test_mudar_de_andar_sem_retangulo_reencaixa_a_sala(client, auth_headers):
    _cenario()
    corpo = client.get("/api/v1/mapas/1/salas", headers=auth_headers).json()
    sala = next(s for s in corpo["salas"] if s["nome"] == "RH G")["id"]
    client.put("/api/v1/mapas/1/salas", headers=auth_headers,
               json={"salas": [{"id": sala, "andar": "Térreo", "x": 2, "y": 2, "largura": 8, "altura": 6}]})
    # O painel da sala manda só o andar novo: a sala chega lá sem posição e se encaixa sozinha.
    r = client.put("/api/v1/mapas/1/salas", headers=auth_headers, json={"salas": [{"id": sala, "andar": "3º andar"}]})
    assert r.status_code == 200, r.text
    corpo = client.get("/api/v1/mapas/1/salas", headers=auth_headers).json()
    s = next(x for x in corpo["salas"] if x["id"] == sala)
    assert s["andar"] == "3º andar" and s["x"] is None
    assert "3º andar" in corpo["andares"]


def test_planta_detalhada_traz_o_tipo_e_o_gestor_ve_os_setores_dele(client):
    gestor, _ = _cenario()
    corpo = client.get("/api/v1/mapas/1/ativos", headers=gestor).json()
    itens = corpo["pendentes"] + corpo["posicionados"]
    assert {i["patrimonio"]: i["tipo3d"] for i in itens} == {"GT-0": "switch", "GT-1": "notebook", "GT-2": "desktop"}
    assert corpo["acesso"]["editar"] is False
    assert sorted(corpo["acesso"]["departamento"].split(", ")) == ["Financeiro G", "RH G"]


def test_gestor_nao_renomeia_nem_exclui_andar(client, auth_headers):
    gestor, _ = _cenario()
    assert client.post("/api/v1/mapas/1/andares/renomear", headers=gestor, json={"de": "1º", "para": "2º"}).status_code == 403
    assert client.post("/api/v1/mapas/1/andares/excluir", headers=gestor, json={"nome": "1º"}).status_code == 403
