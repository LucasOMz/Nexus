"""Busca global: várias palavras, pessoa, sala, trânsito, total e rotas que existem."""
from app.models.core import Ativo, Localizacao, Planta, Transferencia, Usuario
from tests.conftest import TestingSession
from tests.test_painel_gestor import token_usuario

ROTA = "/api/v1/busca"


def _ativos(resposta):
    return next((g for g in resposta.json()["grupos"] if g["nome"] == "Ativos"), {"itens": [], "total": 0})


def _cenario():
    with TestingSession.begin() as db:
        filial = Planta(nome="Filial-RJ", sigla="RJ", ativa=True)
        sala = Localizacao(nome="Sala 204", planta_id=1)
        ana = Usuario(nome="Ana Souza", email="ana@teste.com", senha_hash="x", papel="ti", ativo=True, planta_id=1)
        db.add_all([filial, sala, ana])
        db.flush()
        em_uso = Ativo(planta_id=1, dominio="ti", status="emprestado", patrimonio="PAT-1047", numero_serie="SN-1047",
                       marca="Dell", modelo="Latitude 5440", localizacao_id=sala.id, emprestado_para_id=ana.id)
        viajando = Ativo(planta_id=1, dominio="ti", status="estoque", patrimonio="PAT-1044", numero_serie="SN-1044",
                         marca="Dell", modelo="Latitude 5440")
        outro = Ativo(planta_id=1, dominio="ti", status="estoque", patrimonio="PAT-2000", numero_serie="SN-2000",
                      marca="Dell", modelo="OptiPlex 7010")
        db.add_all([em_uso, viajando, outro])
        db.flush()
        db.add(Transferencia(ativo_id=viajando.id, planta_origem_id=1, planta_destino_id=filial.id, motivo="outro",
                             solicitado_por_id=ana.id, status="em_transito"))
        return em_uso.id


def test_varias_palavras_pessoa_sala_e_transito(client, auth_headers):
    id_ana = _cenario()

    g = _ativos(client.get(ROTA, params={"q": "dell 5440"}, headers=auth_headers))
    assert g["total"] == 2
    itens = {i["titulo"]: i for i in g["itens"]}
    assert set(itens) == {"PAT-1047 · Dell Latitude 5440", "PAT-1044 · Dell Latitude 5440"}
    assert itens["PAT-1047 · Dell Latitude 5440"]["detalhe"] == "Emprestado · Ana Souza · Sala 204"
    assert itens["PAT-1047 · Dell Latitude 5440"]["rota"] == f"#/ativos?id={id_ana}"
    assert itens["PAT-1047 · Dell Latitude 5440"]["icone"] == "ativos"
    assert itens["PAT-1044 · Dell Latitude 5440"]["detalhe"].startswith("Em trânsito · ")
    assert itens["PAT-1044 · Dell Latitude 5440"]["detalhe"].endswith("→ Filial-RJ")

    # Pela pessoa e pela sala.
    assert [i["titulo"] for i in _ativos(client.get(ROTA, params={"q": "latitude ana"}, headers=auth_headers))["itens"]] \
        == ["PAT-1047 · Dell Latitude 5440"]
    assert _ativos(client.get(ROTA, params={"q": "sala 204"}, headers=auth_headers))["total"] == 1

    # Patrimônio idêntico vem primeiro.
    assert _ativos(client.get(ROTA, params={"q": "PAT-1044"}, headers=auth_headers))["itens"][0]["titulo"].startswith("PAT-1044")


def test_total_conta_alem_do_que_a_lista_mostra(client, auth_headers):
    with TestingSession.begin() as db:
        for n in range(8):
            db.add(Ativo(planta_id=1, dominio="ti", status="estoque", patrimonio=f"NB-{n:03}", numero_serie=f"NB{n}",
                         modelo="ThinkPad"))
    g = _ativos(client.get(ROTA, params={"q": "thinkpad"}, headers=auth_headers))
    assert g["total"] == 8 and len(g["itens"]) == 5


def test_quem_nao_administra_nao_ve_contas_nem_plantas(client, auth_headers):
    with TestingSession.begin() as db:
        cabecalho, _ = token_usuario(db, 1, "tecnica", ["ativos"])
        db.add(Ativo(planta_id=1, dominio="ti", status="estoque", patrimonio="TEC-1", numero_serie="TEC1"))
    nomes = {g["nome"] for g in client.get(ROTA, params={"q": "teste"}, headers=auth_headers).json()["grupos"]}
    assert "Usuários" in nomes
    nomes = {g["nome"] for g in client.get(ROTA, params={"q": "teste"}, headers=cabecalho).json()["grupos"]}
    assert "Usuários" not in nomes and "Plantas" not in nomes
    assert _ativos(client.get(ROTA, params={"q": "TEC-1"}, headers=cabecalho))["total"] == 1


def test_rotas_dos_outros_grupos_existem(client, auth_headers):
    d = client.get(ROTA, params={"q": "admin"}, headers=auth_headers).json()
    usuarios = next(g for g in d["grupos"] if g["nome"] == "Usuários")
    assert usuarios["itens"][0]["rota"] == "#/admin?aba=usuarios"
