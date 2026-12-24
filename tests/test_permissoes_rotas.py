"""Rotas que aceitavam qualquer conta logada, sem olhar perfil nem módulo."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from app.core.permissoes import MODULOS
from app.core.security import create_access_token
from app.models.agente import EquipamentoPendente
from app.models.core import Ativo, LogAuditoria, Planta, Produto, Usuario
from tests.conftest import TestingSession

API = "/api/v1"


def _conta(papel="ti", planta_id=1, **permissoes):
    with TestingSession.begin() as db:
        n = db.query(Usuario).count()
        u = Usuario(nome=f"Pessoa {n}", email=f"pessoa{n}@teste.com", senha_hash="x", papel=papel, ativo=True,
                    planta_id=planta_id, login_ad=f"rede{n}", permissoes=permissoes or None)
        db.add(u)
        db.flush()
        return {"Authorization": "Bearer " + create_access_token(u.id, papel)}


@pytest.fixture()
def base(client):
    with TestingSession.begin() as db:
        agora = datetime.now(timezone.utc)
        ti = Ativo(planta_id=1, patrimonio="ZQX-TI", numero_serie="ZQX-TI", dominio="ti", status="estoque")
        imp = Ativo(planta_id=1, patrimonio="ZQX-IMP", numero_serie="ZQX-IMP", dominio="impressora", status="estoque")
        toner = Produto(nome="ZQX toner", sku="ZQX-1", dominio="impressora")
        fila = EquipamentoPendente(hostname="PC-FILA", mac="AA", payload_json=json.dumps({"basico": {"modelo": "X1"}}),
                                   motivo="sem_serial", visto_em=agora, ultima_vez_em=agora)
        db.add_all([ti, imp, toner, fila])
        db.flush()
        return {"ti": ti.id, "imp": imp.id, "toner": toner.id, "fila": fila.id}


class TestFilaDoAgente:
    def test_so_o_administrador_resolve(self, client, base):
        rota = f"{API}/admin/agentes/pendentes/{base['fila']}"
        for papel in ("ti", "leitor", "auditor"):
            conta = _conta(papel)
            assert client.post(rota, headers=conta, json={"ignorar": True}).status_code == 403
            assert client.post(rota, headers=conta, json={"patrimonio": "N1", "numero_serie": "N1"}).status_code == 403
        with TestingSession() as db:
            assert db.get(EquipamentoPendente, base["fila"]).resolvido_em is None

    def test_vai_para_a_planta_escolhida_e_fica_na_auditoria(self, client, auth_headers, base):
        with TestingSession.begin() as db:
            outra = Planta(nome="Filial", sigla="FIL", ativa=True)
            db.add(outra)
            db.flush()
            outra_id = outra.id
        rota = f"{API}/admin/agentes/pendentes/{base['fila']}"
        corpo = {"patrimonio": "N1", "numero_serie": "N1"}
        # Com "Todas" e mais de uma planta, o destino precisa ser escolhido.
        assert client.post(rota, headers=auth_headers, json=corpo).status_code == 409
        r = client.post(rota, headers={**auth_headers, "X-Planta-Id": str(outra_id)}, json=corpo)
        assert r.status_code == 200, r.text
        with TestingSession() as db:
            assert db.get(Ativo, r.json()["ativo_id"]).planta_id == outra_id
            assert db.query(LogAuditoria).filter_by(acao="create", entidade="ativo", entidade_id=r.json()["ativo_id"]).count() == 1

    def test_com_uma_planta_so_nao_pergunta_e_ignorar_fica_na_auditoria(self, client, auth_headers, base):
        rota = f"{API}/admin/agentes/pendentes/{base['fila']}"
        assert client.post(rota, headers=auth_headers, json={"ignorar": True}).status_code == 200
        with TestingSession() as db:
            assert db.query(LogAuditoria).filter_by(acao="agente_pendente_ignorado").count() == 1
            fila = db.get(EquipamentoPendente, base["fila"])
            fila.resolvido_em = None
            db.commit()
        r = client.post(rota, headers=auth_headers, json={"patrimonio": "N1", "numero_serie": "N1"})
        assert r.status_code == 200, r.text


class TestListaDeUsuarios:
    def test_administrador_recebe_completa(self, client, auth_headers):
        _conta("ti")
        pessoa = client.get(f"{API}/usuarios", headers=auth_headers).json()[-1]
        assert {"login_ad", "papel", "permissoes", "email"} <= set(pessoa)

    def test_quem_cadastra_recebe_nome_e_email(self, client):
        lista = client.get(f"{API}/usuarios", headers=_conta("ti")).json()
        assert set(lista[0]) == {"id", "nome", "email", "ativo", "conta_ad"}
        assert {p["nome"]: p["conta_ad"] for p in lista} == {"Admin": False, "Pessoa 1": True}
        assert all(p["email"] for p in lista)

    def test_leitor_recebe_so_o_nome(self, client):
        r = client.get(f"{API}/usuarios", headers=_conta("leitor"))
        assert r.status_code == 200 and all(p["email"] is None for p in r.json())
        assert "@" not in r.text and "rede" not in r.text


class TestMonitor:
    ROTAS = [("GET", ""), ("GET", "/leituras"), ("POST", "/coletar-todas"), ("POST", "/{imp}/coletar"),
             ("GET", "/{imp}/alertas"), ("GET", "/{imp}/situacao"), ("POST", "/fila")]

    @pytest.mark.parametrize("permissoes", [
        {"modulos": ["ativos"], "pode_escrever": True},
        {"modulos": list(MODULOS), "inventarios": ["ti"], "pode_escrever": True},
    ])
    def test_exige_modulo_e_inventario(self, client, base, permissoes):
        conta = _conta("ti", **permissoes)
        for metodo, rota in self.ROTAS:
            r = client.request(metodo, f"{API}/monitor/impressoras{rota.format(**base)}", headers=conta,
                               json={"contador": True} if rota == "/fila" else None)
            assert r.status_code == 403, (metodo, rota, r.text)

    def test_quem_tem_acesso_continua_vendo(self, client, base):
        r = client.get(f"{API}/monitor/impressoras", headers=_conta("leitor"))
        assert r.status_code == 200 and r.json()["total"] == 1


class TestBusca:
    @staticmethod
    def _grupos(client, conta):
        r = client.get(f"{API}/busca", params={"q": "ZQX"}, headers=conta).json()
        return {g["nome"]: [i["titulo"] for i in g["itens"]] for g in r["grupos"]}

    def test_so_mostra_o_que_a_pessoa_abre(self, client, base, auth_headers):
        assert self._grupos(client, _conta("leitor", modulos=[], inventarios=[])) == {}
        assert self._grupos(client, _conta("leitor", modulos=["ativos"], inventarios=["ti"])) == {"Ativos": ["ZQX-TI"]}
        assert set(self._grupos(client, _conta("leitor", modulos=["produtos"]))) == {"Produtos"}
        assert set(self._grupos(client, _conta("leitor"))) == {"Ativos", "Produtos"}
        assert set(self._grupos(client, auth_headers)) == {"Ativos", "Produtos"}


class TestConsumiveis:
    def test_editar_nao_da_direito_de_excluir(self, client, base):
        rota = f"{API}/produtos/{base['toner']}"
        tecnico = _conta("ti")
        assert client.put(rota, headers=tecnico, json={"nome": "Outro nome"}).status_code == 200
        assert client.delete(rota, headers=tecnico).status_code == 403
        assert client.delete(rota, headers=_conta("ti", pode_excluir=True)).status_code == 204

    def test_respeita_o_inventario(self, client, base):
        conta = _conta("ti", inventarios=["ti"])
        assert client.get(f"{API}/produtos/{base['toner']}", headers=conta).status_code == 404
        assert client.get(f"{API}/produtos", headers=conta).json()["total"] == 0
        r = client.post(f"{API}/produtos", headers=conta, json={"nome": "Toner", "sku": "T-9", "dominio": "impressora"})
        assert r.status_code == 403


class TestAtivoDeOutroInventario:
    def test_nao_abre_nem_altera_nem_imprime(self, client, base):
        conta = _conta("ti", inventarios=["ti"], pode_excluir=True)
        rota = f"{API}/ativos/{base['imp']}"
        assert client.get(rota, headers=conta).status_code == 404
        assert client.put(rota, headers=conta, json={"modelo": "X"}).status_code == 404
        assert client.delete(rota, headers=conta).status_code == 404
        assert client.get(f"{API}/print/etiqueta/{base['imp']}.pdf", headers=conta).status_code == 404
        assert client.get(f"{API}/print/etiqueta/{base['ti']}.pdf", headers=conta).status_code == 200

    def test_etiqueta_exige_uma_das_telas(self, client, base):
        rota = f"{API}/print/etiqueta/{base['ti']}.pdf"
        assert client.get(rota, headers=_conta("ti", modulos=["kanban"])).status_code == 403
        assert client.get(rota, headers=_conta("ti", modulos=["impressao"])).status_code == 200
