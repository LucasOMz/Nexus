"""Conta com "Acesso a TODAS as plantas" em qualquer perfil.

## O que estes testes travam

No cadastro de usuário, a planta vazia significa "Acesso a TODAS as plantas".
Antes, só o administrador era tratado assim: um técnico de TI configurado
desse jeito recebia "usuário sem planta" no monitor de impressoras, em Ativos
e nas demais telas com escopo de planta.

* A conta vê a visão consolidada e pode escolher uma planta pelo seletor.
* `/plantas/minhas` devolve todas as plantas ativas para ela.
* As permissões continuam sendo as do perfil (TI não exclui).
* Quem tem planta continua preso a ela, mesmo mandando outro cabeçalho.
"""
from __future__ import annotations

import pytest

from app.core.security import create_access_token
from app.models.core import Ativo, Planta, Usuario
from app.models.enums import Dominio, StatusAtivo, TipoItem
from tests.conftest import TestingSession


@pytest.fixture()
def cenario(client):
    with TestingSession() as db:
        a = db.query(Planta).filter_by(sigla="MAT").one()
        b = Planta(nome="Beta", sigla="BET", ativa=True)
        db.add(b)
        db.flush()
        ativos = {}
        for planta, sufixo in ((a, "A"), (b, "B")):
            for dominio, prefixo in ((Dominio.TI, "NB"), (Dominio.IMPRESSORA, "IMP")):
                ativo = Ativo(planta_id=planta.id, dominio=dominio, tipo_item=TipoItem.ATIVO,
                              status=StatusAtivo.ESTOQUE, patrimonio=f"{prefixo}-{sufixo}",
                              numero_serie=f"SN-{prefixo}-{sufixo}")
                db.add(ativo)
                db.flush()
                ativos[f"{prefixo}-{sufixo}"] = ativo.id
        todas = Usuario(nome="TI Todas", email="ti.todas@teste.com", senha_hash="x", papel="ti",
                        ativo=True, planta_id=None)
        so_a = Usuario(nome="TI A", email="ti.a@teste.com", senha_hash="x", papel="ti",
                       ativo=True, planta_id=a.id)
        db.add_all([todas, so_a])
        db.commit()
        return {
            "a": a.id, "b": b.id, "ativos": ativos,
            "todas": {"Authorization": f"Bearer {create_access_token(todas.id, 'ti')}"},
            "so_a": {"Authorization": f"Bearer {create_access_token(so_a.id, 'ti')}"},
        }


def _patrimonios(resposta) -> set[str]:
    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    return {i["patrimonio"] for i in corpo.get("itens", corpo.get("items", []))}


class TestMonitorDeImpressoras:
    def test_visao_consolidada_mostra_todas_as_plantas(self, client, cenario):
        r = client.get("/api/v1/monitor/impressoras", headers=cenario["todas"])
        assert _patrimonios(r) == {"IMP-A", "IMP-B"}

    def test_cabecalho_todas_tambem_funciona(self, client, cenario):
        h = {**cenario["todas"], "X-Planta-Id": "todas"}
        assert _patrimonios(client.get("/api/v1/monitor/impressoras", headers=h)) == {"IMP-A", "IMP-B"}

    def test_escolhe_uma_planta_pelo_seletor(self, client, cenario):
        h = {**cenario["todas"], "X-Planta-Id": str(cenario["b"])}
        assert _patrimonios(client.get("/api/v1/monitor/impressoras", headers=h)) == {"IMP-B"}

    def test_planta_inexistente_da_404(self, client, cenario):
        h = {**cenario["todas"], "X-Planta-Id": "9999"}
        assert client.get("/api/v1/monitor/impressoras", headers=h).status_code == 404

    def test_conta_com_planta_continua_presa_a_ela(self, client, cenario):
        h = {**cenario["so_a"], "X-Planta-Id": str(cenario["b"])}
        assert _patrimonios(client.get("/api/v1/monitor/impressoras", headers=h)) == {"IMP-A"}


class TestDemaisTelas:
    def test_ativos_consolidados_e_por_planta(self, client, cenario):
        h = cenario["todas"]
        assert {"NB-A", "NB-B"} <= _patrimonios(client.get("/api/v1/ativos?dominio=ti", headers=h))
        h_b = {**h, "X-Planta-Id": str(cenario["b"])}
        vistos = _patrimonios(client.get("/api/v1/ativos?dominio=ti", headers=h_b))
        assert "NB-B" in vistos and "NB-A" not in vistos

    def test_minhas_plantas_lista_todas(self, client, cenario):
        r = client.get("/api/v1/plantas/minhas", headers=cenario["todas"])
        assert r.status_code == 200, r.text
        assert {p["id"] for p in r.json()} == {cenario["a"], cenario["b"]}

    def test_conta_com_planta_ve_so_a_dela_em_minhas_plantas(self, client, cenario):
        r = client.get("/api/v1/plantas/minhas", headers=cenario["so_a"])
        assert [p["id"] for p in r.json()] == [cenario["a"]]

    def test_permissoes_do_perfil_continuam_valendo(self, client, cenario):
        """Ver todas as plantas não dá poderes de administrador: TI não exclui."""
        r = client.delete(f"/api/v1/ativos/{cenario['ativos']['NB-B']}", headers=cenario["todas"])
        assert r.status_code == 403, r.text
        assert client.get("/api/v1/admin/plantas", headers=cenario["todas"]).status_code == 403

    def test_transfere_ativo_de_qualquer_planta(self, client, cenario):
        r = client.post("/api/v1/transferencias", headers=cenario["todas"], data={
            "ativo_id": cenario["ativos"]["NB-B"], "planta_destino_id": cenario["a"],
            "motivo": "outro", "motivo_detalhe": "teste"})
        assert r.status_code == 201, r.text
