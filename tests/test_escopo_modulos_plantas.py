"""Bloqueio de módulo e escopo de planta aplicados na API, não só na tela.

## O que estes testes travam

* Financeiro, contratos, descarte, empréstimos, transferências e calendário
  recusam (403) quem não tem o módulo, mesmo chamando a API direto.
* A exportação de contratos (`/financeiro/contratos.csv`) aceita quem tem
  Contratos, porque a tela de contratos a usa.
* Contratos, cadastros, certificado de descarte e as rotas do agente lidas
  pela ficha do ativo respondem 404 para registros de outra planta.
* Vincular a um contrato só aceita ativos da planta do contrato.
"""
from __future__ import annotations

from datetime import date

import pytest

from app.core.permissoes import permissoes_padrao
from app.core.security import create_access_token
from app.models.contrato import Contrato
from app.models.core import Ativo, Categoria, Departamento, Fornecedor, Localizacao, Planta, Usuario
from app.models.enums import Dominio, StatusAtivo, TipoContrato, TipoItem
from tests.conftest import TestingSession


def _cenario() -> dict:
    """Duas plantas, um registro de cada tipo na B e dois usuários na A."""
    with TestingSession() as db:
        a = db.query(Planta).filter_by(sigla="MAT").one()
        b = Planta(nome="Beta", sigla="BET", ativa=True)
        db.add(b)
        db.flush()

        ativo_a = Ativo(planta_id=a.id, dominio=Dominio.TI, tipo_item=TipoItem.ATIVO,
                        status=StatusAtivo.ESTOQUE, patrimonio="A-1", numero_serie="SN-A-1")
        ativo_b = Ativo(planta_id=b.id, dominio=Dominio.TI, tipo_item=TipoItem.ATIVO,
                        status=StatusAtivo.ESTOQUE, patrimonio="B-1", numero_serie="SN-B-1")
        contrato_a = Contrato(planta_id=a.id, numero="CT-A", tipo=TipoContrato.LOCACAO, inicio=date(2026, 1, 1))
        contrato_b = Contrato(planta_id=b.id, numero="CT-B", tipo=TipoContrato.LOCACAO, inicio=date(2026, 1, 1))
        dep_b = Departamento(planta_id=b.id, nome="Dep B")
        loc_b = Localizacao(planta_id=b.id, nome="Loc B")
        for_b = Fornecedor(planta_id=b.id, nome="For B")
        cat_b = Categoria(planta_id=b.id, nome="Cat B")
        db.add_all([ativo_a, ativo_b, contrato_a, contrato_b, dep_b, loc_b, for_b, cat_b])
        db.flush()

        # Técnico da planta A com todos os módulos padrão do papel "ti",
        # exclusão liberada (para testar DELETE dos cadastros).
        base = permissoes_padrao("ti")
        tecnico = Usuario(nome="Tec A", email="tec@a.com", senha_hash="x", papel="ti", ativo=True,
                          planta_id=a.id, permissoes={"modulos": base["modulos"] + ["cadastros"],
                                                      "pode_excluir": True})
        # Usuário da planta A só com Ativos e Contratos.
        restrito = Usuario(nome="Restrito", email="restrito@a.com", senha_hash="x", papel="ti", ativo=True,
                           planta_id=a.id, permissoes={"modulos": ["ativos", "contratos"]})
        db.add_all([tecnico, restrito])
        db.commit()
        return {
            "a": a.id, "b": b.id,
            "ativo_a": ativo_a.id, "ativo_b": ativo_b.id,
            "contrato_a": contrato_a.id, "contrato_b": contrato_b.id,
            "dep_b": dep_b.id, "loc_b": loc_b.id, "for_b": for_b.id, "cat_b": cat_b.id,
            "tecnico": {"Authorization": f"Bearer {create_access_token(tecnico.id, 'ti')}"},
            "restrito": {"Authorization": f"Bearer {create_access_token(restrito.id, 'ti')}"},
        }


@pytest.fixture()
def cenario(client):
    return _cenario()


class TestBloqueioDeModulo:
    @pytest.mark.parametrize("rota", [
        "/api/v1/financeiro/resumo",
        "/api/v1/financeiro/garantias",
        "/api/v1/descarte/motivos",
        "/api/v1/emprestimos",
        "/api/v1/transferencias",
        "/api/v1/calendario/resumo",
    ])
    def test_sem_modulo_recebe_403(self, client, cenario, rota):
        r = client.get(rota, headers=cenario["restrito"])
        assert r.status_code == 403, (rota, r.status_code, r.text)

    def test_com_modulo_contratos_acessa_contratos_e_csv(self, client, cenario):
        assert client.get("/api/v1/contratos", headers=cenario["restrito"]).status_code == 200
        r = client.get("/api/v1/financeiro/contratos.csv", headers=cenario["restrito"])
        assert r.status_code == 200, r.text

    def test_sem_modulo_contratos_recebe_403(self, client, cenario):
        with TestingSession() as db:
            u = db.query(Usuario).filter_by(email="restrito@a.com").one()
            u.permissoes = {"modulos": ["ativos"]}
            db.commit()
        assert client.get("/api/v1/contratos", headers=cenario["restrito"]).status_code == 403
        assert client.get("/api/v1/financeiro/contratos.csv", headers=cenario["restrito"]).status_code == 403

    def test_admin_continua_com_acesso(self, client, auth_headers, cenario):
        for rota in ("/api/v1/financeiro/resumo", "/api/v1/emprestimos", "/api/v1/transferencias",
                     "/api/v1/calendario/resumo", "/api/v1/contratos", "/api/v1/descarte/motivos"):
            assert client.get(rota, headers=auth_headers).status_code == 200, rota


class TestContratosPorPlanta:
    def test_lista_so_da_planta(self, client, cenario):
        r = client.get("/api/v1/contratos", headers=cenario["tecnico"])
        assert r.status_code == 200, r.text
        assert [c["numero"] for c in r.json()] == ["CT-A"]

    def test_detalhe_edicao_e_exclusao_de_outra_planta_dao_404(self, client, cenario):
        h, cid = cenario["tecnico"], cenario["contrato_b"]
        assert client.get(f"/api/v1/contratos/{cid}", headers=h).status_code == 404
        corpo = {"numero": "CT-B2", "tipo": "locacao", "inicio": "2026-01-01", "valor_mensal": 100}
        assert client.put(f"/api/v1/contratos/{cid}", headers=h, json=corpo).status_code == 404
        assert client.delete(f"/api/v1/contratos/{cid}", headers=h).status_code == 404
        with TestingSession() as db:
            c = db.get(Contrato, cid)
            assert c.numero == "CT-B" and c.deleted_at is None

    def test_nao_vincula_ativo_de_outra_planta(self, client, cenario):
        r = client.post(f"/api/v1/contratos/{cenario['contrato_a']}/ativos", headers=cenario["tecnico"],
                        json={"ativo_ids": [cenario["ativo_b"]]})
        assert r.status_code == 404, r.text
        with TestingSession() as db:
            assert db.get(Ativo, cenario["ativo_b"]).contrato_id is None

    def test_vincula_ativo_da_mesma_planta(self, client, cenario):
        r = client.post(f"/api/v1/contratos/{cenario['contrato_a']}/ativos", headers=cenario["tecnico"],
                        json={"ativo_ids": [cenario["ativo_a"]]})
        assert r.status_code == 200, r.text

    def test_admin_nao_vincula_ativo_de_planta_diferente_da_do_contrato(self, client, auth_headers, cenario):
        r = client.post(f"/api/v1/contratos/{cenario['contrato_a']}/ativos", headers=auth_headers,
                        json={"ativo_ids": [cenario["ativo_b"]]})
        assert r.status_code == 404, r.text

    def test_criacao_usa_a_planta_do_usuario(self, client, cenario):
        corpo = {"numero": "CT-NOVO", "tipo": "locacao", "inicio": "2026-02-01", "valor_mensal": 100,
                 "planta_id": cenario["b"]}
        r = client.post("/api/v1/contratos", headers=cenario["tecnico"], json=corpo)
        assert r.status_code == 201, r.text
        with TestingSession() as db:
            assert db.query(Contrato).filter_by(numero="CT-NOVO").one().planta_id == cenario["a"]


class TestCadastrosPorPlanta:
    @pytest.mark.parametrize("rota,chave", [
        ("departamentos", "dep_b"), ("localizacoes", "loc_b"),
        ("fornecedores", "for_b"), ("categorias", "cat_b"),
    ])
    def test_edicao_e_exclusao_de_outra_planta_dao_404(self, client, cenario, rota, chave):
        h, obj_id = cenario["tecnico"], cenario[chave]
        r = client.put(f"/api/v1/{rota}/{obj_id}", headers=h, json={"nome": "Invadido"})
        assert r.status_code == 404, r.text
        r = client.delete(f"/api/v1/{rota}/{obj_id}", headers=h)
        assert r.status_code == 404, r.text

    def test_admin_na_visao_consolidada_edita(self, client, auth_headers, cenario):
        r = client.put(f"/api/v1/departamentos/{cenario['dep_b']}", headers=auth_headers, json={"nome": "Dep B2"})
        assert r.status_code == 200, r.text


class TestDescarteEAgentePorPlanta:
    def test_descarte_de_ativo_de_outra_planta_da_404(self, client, cenario):
        r = client.post("/api/v1/descarte", headers=cenario["tecnico"],
                        json={"ativo_id": cenario["ativo_b"], "motivo": "obsolescencia"})
        assert r.status_code == 404, r.text

    @pytest.mark.parametrize("rota", ["historico", "usuarios-do-ativo"])
    def test_rotas_do_agente_respeitam_a_planta(self, client, cenario, rota):
        h = cenario["tecnico"]
        assert client.get(f"/api/v1/admin/agentes/{rota}/{cenario['ativo_b']}", headers=h).status_code == 404
        assert client.get(f"/api/v1/admin/agentes/{rota}/{cenario['ativo_a']}", headers=h).status_code == 200

    def test_rotas_do_agente_exigem_modulo_ativos(self, client, cenario):
        with TestingSession() as db:
            u = db.query(Usuario).filter_by(email="restrito@a.com").one()
            u.permissoes = {"modulos": ["contratos"]}
            db.commit()
        r = client.get(f"/api/v1/admin/agentes/historico/{cenario['ativo_a']}", headers=cenario["restrito"])
        assert r.status_code == 403, r.text
