"""Tela inicial personalizada: a arrumação é de cada conta e cada bloco respeita a permissão."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.models.contagem import Contagem, ContagemItem
from app.models.contrato import Contrato
from app.models.core import Ativo, Departamento, Fornecedor, Manutencao, Movimentacao, Planta, Produto, Transferencia, Usuario
from app.models.emprestimo import Emprestimo
from app.models.impressora import AtivoImpressora, EstadoMonitorImpressora, LeituraContador
from app.models.smartphone import LinhaMovel
from app.models.software import Licenca, Software
from app.services import blocos_inicio
from tests.conftest import TestingSession
from tests.test_painel_gestor import token_usuario

ROTA = "/api/v1/inicio/tela"


def bloco(tipo, **opcoes):
    return {"id": tipo, "tipo": tipo, "largura": 4, "altura": 3, "opcoes": opcoes}


def dados(client, headers, *blocos):
    r = client.post(f"{ROTA}/dados", json={"blocos": list(blocos)}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["blocos"]


@pytest.fixture
def parque(client):
    hoje, agora = date.today(), datetime.now(timezone.utc)
    with TestingSession.begin() as db:
        eng = Departamento(nome="Engenharia", planta_id=1)
        db.add(eng)
        db.flush()

        def ativo(codigo, dominio="ti", status="em_uso", **extra):
            a = Ativo(planta_id=1, dominio=dominio, status=status, patrimonio=codigo, numero_serie=f"SN{codigo}", **extra)
            db.add(a)
            db.flush()
            return a

        n1 = ativo("N1", valor=100, departamento_id=eng.id, data_garantia=hoje + timedelta(days=10), marca="HP", modelo="440")
        n2 = ativo("N2", status="manutencao", valor=50, data_garantia=hoje + timedelta(days=80))
        n3 = ativo("N3", status="emprestado")
        ativo("N4", status="descartado", valor=999)
        p1, p2 = ativo("P1", "impressora", marca="HP", modelo="M428", valor=20), ativo("P2", "impressora")
        ativo("S1", "smartphone")
        db.add_all([AtivoImpressora(ativo_id=p1.id, ip="192.0.2.1"), AtivoImpressora(ativo_id=p2.id)])
        db.flush()
        db.add(EstadoMonitorImpressora(ativo_id=p1.id, endereco="192.0.2.1", comunicacao="online", sucesso_em=agora, tentativa_em=agora,
                                       alertas_abertos={}, suprimentos=[
            {"indice": 1, "descricao": "Black Toner", "percentual": 12, "tipo": 3},
            {"indice": 2, "descricao": "Waste Toner Box", "percentual": 80, "tipo": 4}]))
        db.add_all([LeituraContador(ativo_id=p1.id, contador=n, data_leitura=agora - timedelta(days=d)) for n, d in ((1000, 10), (1500, 0))])
        db.add_all([
            Manutencao(ativo_id=n2.id, descricao="Bateria", data_abertura=agora - timedelta(days=30)),
            Emprestimo(ativo_id=n3.id, planta_id=1, retirado_por_nome="Ana", situacao="retirado", retirado_em=agora - timedelta(days=9),
                       devolucao_prevista=agora - timedelta(days=3)),
            Contrato(planta_id=1, numero="C-1", tipo="locacao", inicio=hoje, fim=hoje + timedelta(days=20), valor_mensal=300),
            LinhaMovel(planta_id=1, numero="11900000001", operadora="Operadora A", valor_mensal=45),
        ])
        return {"p1": p1.id, "p2": p2.id, "n1": n1.id}


def test_guarda_a_tela_na_conta_e_volta_ao_padrao(client, auth_headers):
    inicio = client.get(ROTA, headers=auth_headers).json()
    assert inicio["blocos"] is None and set(inicio["disponiveis"]) == set(blocos_inicio.TIPOS)
    meus = [{**bloco("equipamentos", separar="status", formato="rosca"), "nome": "Meu parque"}, bloco("atalhos", atalhos=["scanner"])]
    assert client.put(ROTA, json={"blocos": meus}, headers=auth_headers).json()["blocos"] == meus
    assert client.get(ROTA, headers=auth_headers).json()["blocos"] == meus
    with TestingSession.begin() as db:
        outra, _ = token_usuario(db, 1, "outra", ["ativos"])
    assert client.get(ROTA, headers=outra).json()["blocos"] is None, "a tela de um não aparece para o outro"
    assert client.put(ROTA, json={"blocos": []}, headers=auth_headers).json()["blocos"] == [], "tela vazia é escolha, não é o padrão"
    assert client.delete(ROTA, headers=auth_headers).json()["blocos"] is None


@pytest.mark.parametrize("errado", [
    {"tipo": "senhas"}, {"largura": 13}, {"altura": 0}, {"id": "<b>"}, {"nome": "x" * 61}, {"opcoes": {"sql": "1"}},
    {"opcoes": {"abrir": "javascript:x"}}, {"opcoes": {"dias": 31}}, {"opcoes": {"ids": [0]}},
])
def test_recusa_bloco_fora_do_combinado(client, auth_headers, errado):
    assert client.put(ROTA, json={"blocos": [{**bloco("equipamentos"), **errado}]}, headers=auth_headers).status_code == 422
    assert client.put(ROTA, json={"blocos": [bloco("atalhos")] * 41}, headers=auth_headers).status_code == 422


def test_bloco_antigo_que_deixou_de_existir_nao_derruba_a_tela(client, auth_headers):
    client.put(ROTA, json={"blocos": [bloco("atencao")]}, headers=auth_headers)
    with TestingSession.begin() as db:
        u = db.query(Usuario).filter(Usuario.tela_inicial.isnot(None)).one()
        u.tela_inicial = u.tela_inicial[:-1] + ', {"id": "x", "tipo": "aposentado", "largura": 4, "altura": 3}]'
    assert [b["tipo"] for b in client.get(ROTA, headers=auth_headers).json()["blocos"]] == ["atencao"]


def test_todos_os_blocos_respondem(client, auth_headers, parque):
    d = dados(client, auth_headers, *[bloco(t) for t in blocos_inicio.TIPOS])
    assert set(d) == set(blocos_inicio.TIPOS)
    assert not [t for t, v in d.items() if "erro" in v or "sem_acesso" in v]
    assert d["equipamentos"]["total"] == 6
    assert [(g["chave"], g["valor"]) for g in d["equipamentos"]["grupos"]] == [("ti", 3), ("impressora", 2), ("smartphone", 1)]
    assert d["valor"]["total"] == 170
    assert (d["taxa_uso"]["uso"], d["taxa_uso"]["total"]) == (5, 6)
    assert d["garantias"]["total"] == 1 and d["garantias"]["itens"][0]["codigo"] == "N1"
    assert (d["manutencoes"]["total"], d["manutencoes"]["fora_prazo"]) == (1, 1)
    e = d["emprestimos"]["itens"][0]
    assert (e["codigo"], e["dominio"], e["pessoa"], e["atraso"]) == ("N3", "ti", "Ana", 3)
    assert (d["contratos"]["vencendo"], d["contratos"]["custo"]) == (1, 300)
    assert (d["linhas"]["sem_uso"], d["linhas"]["custo"], d["linhas"]["itens"][0]["numero"]) == (1, 45, "(11) 90000-0001")
    assert len(d["paginas"]["meses"]) == 6 and sum(m["paginas"] or 0 for m in d["paginas"]["meses"]) == 500


def test_opcoes_mudam_o_conteudo(client, auth_headers, parque):
    d = dados(client, auth_headers, bloco("equipamentos", inventario="ti", separar="departamento"),
              bloco("garantias", dias=90), bloco("paginas", meses=12), bloco("atencao", inventario="smartphone"))
    assert [(g["nome"], g["valor"]) for g in d["equipamentos"]["grupos"]] == [("Engenharia", 1), (None, 2)]
    assert d["garantias"]["total"] == 2 and len(d["paginas"]["meses"]) == 12
    assert all(i["dominio"] in (None, "smartphone") for i in d["atencao"]["atencao"])


def test_impressoras_escolhidas_ou_so_com_alerta(client, auth_headers, parque):
    todas = dados(client, auth_headers, bloco("impressoras"))["impressoras"]
    assert (todas["total"], todas["vigiadas"], todas["online"]) == (2, 1, 1)
    p1 = next(i for i in todas["itens"] if i["nome"] == "P1")
    assert [(s["nome"], s["percentual"]) for s in p1["toner"]] == [("Black Toner", 12)], "o coletor de resíduos não é toner"
    assert p1["toner"][0]["dias"] is not None and p1["modelo"] == "HP M428"
    assert next(i for i in todas["itens"] if i["nome"] == "P2")["comunicacao"] == "sem_endereco"

    def nomes(**op):
        return [i["nome"] for i in dados(client, auth_headers, bloco("impressoras", **op))["impressoras"]["itens"]]
    assert nomes(quais="alerta") == ["P1"] and nomes(quais="alerta", limite=10) == []
    assert nomes(quais="escolhidas", ids=[parque["p2"]]) == ["P2"] and nomes(quais="escolhidas") == []


def test_blocos_detalhados(client, auth_headers, parque):
    """Os mesmos números das telas de origem, e "alerta" só com o que pede ação."""
    with TestingSession.begin() as db:
        forn = Fornecedor(nome="Oficina")
        destino = Planta(nome="Outra", sigla="OUT")
        toner, cabo = (Produto(nome=n, sku=n, dominio="ti", estoque_minimo=2) for n in ("Toner", "Cabo"))
        db.add_all([forn, destino, toner, cabo])
        db.flush()
        n1 = db.get(Ativo, parque["n1"])
        db.add_all([
            Manutencao(ativo_id=n1.id, descricao="Tela", fornecedor_id=forn.id, orcamento=250, orcamento_status="pendente", prazo_dias=30),
            Movimentacao(produto_id=cabo.id, tipo="entrada", quantidade=9, usuario_id=1),
            Transferencia(ativo_id=n1.id, planta_origem_id=1, planta_destino_id=destino.id, motivo="outro", solicitado_por_id=1, status="aguardando_admin"),
            Transferencia(ativo_id=n1.id, planta_origem_id=1, planta_destino_id=destino.id, motivo="outro", solicitado_por_id=1, status="em_transito"),
            Transferencia(ativo_id=n1.id, planta_origem_id=1, planta_destino_id=destino.id, motivo="outro", solicitado_por_id=1, status="recebida"),
            Contagem(nome="Geral", planta_id=1, dominio="ti", status="em_contagem", itens=[ContagemItem(ativo_id=n1.id, codigo_lido="N1", resultado="conforme")]),
        ])
        ids = {"n1": n1.id, "cabo": cabo.id}

    def um(tipo, **op):
        return dados(client, auth_headers, bloco(tipo, **op))[tipo]
    m = um("manutencoes", formato="barras")
    assert m["total"] == 2 and {(g["nome"], g["valor"]) for g in m["grupos"]} == {("Oficina", 1), (None, 1)}
    assert next(i for i in m["itens"] if i["codigo"] == "N1")["custo"] == 250
    assert [i["codigo"] for i in um("manutencoes", quais="alerta")["itens"]] == ["N2"]
    r = um("manutencoes", formato="resumo")["resumo"]
    assert (r["abertas"], r["fora_prazo"], r["orcamentos_pendentes"]) == (2, 1, 1)
    assert [i["nome"] for i in um("consumiveis")["itens"]] == ["Toner", "Cabo"]
    assert [i["nome"] for i in um("consumiveis", formato="lista")["itens"]] == ["Toner"]
    assert [i["saldo"] for i in um("consumiveis", quais="escolhidas", ids=[ids["cabo"]])["itens"]] == [9]
    t = um("transferencias")
    assert (t["total"], t["decidir"]) == (2, 1) and [e["chave"] for e in t["etapas"]] == ["aguardando_admin", "em_transito"]
    assert [i["etapa"] for i in um("transferencias", quais="alerta")["itens"]] == ["aguardando_admin"]
    c = um("contagens")
    assert (c["itens"][0]["esperados"], c["itens"][0]["conferidos"]) == (4, 1)
    assert um("contagens", inventario="smartphone")["itens"] == []
    assert um("linhas", formato="barras")["grupos"] == [{"nome": "Operadora A", "valor": 45, "linhas": 1}]
    assert um("software")["itens"] == []
    e = um("equipamento", ids=[ids["n1"]])
    assert (e["codigo"], e["modelo"], e["departamento"], e["garantia"]["dias"]) == ("N1", "HP 440", "Engenharia", 10)
    assert um("equipamento") == {"escolher": True} and um("equipamento", ids=[99999]) == {"fora": True}


def test_software_nunca_leva_a_chave_da_licenca(client, auth_headers):
    with TestingSession.begin() as db:
        s = Software(nome="Editor", fabricante="ACME", planta_id=1)
        db.add(s)
        db.flush()
        db.add(Licenca(software_id=s.id, planta_id=1, tipo="assinatura", seats=5, valor_mensal=10, chave_cifrada=b"SEGREDO", chave_impressao="XFIM"))
    r = client.post(f"{ROTA}/dados", json={"blocos": [bloco("software")]}, headers=auth_headers)
    assert "SEGREDO" not in r.text and "XFIM" not in r.text and "chave" not in r.text
    d = r.json()["blocos"]["software"]
    assert (d["itens"][0]["nome"], d["itens"][0]["licencas"], d["itens"][0]["gasto"], d["gasto"]) == ("Editor", 5, 120, 120)


def test_equipamento_de_outro_inventario_ou_planta_nao_aparece(client, parque):
    with TestingSession.begin() as db:
        outra = Planta(nome="Outra", sigla="OUT")
        db.add(outra)
        db.flush()
        ti, _ = token_usuario(db, 1, "tecnico", ["ativos", "contagens", "movimentacoes"])
        fora, _ = token_usuario(db, outra.id, "vizinho", ["ativos"])
        db.add(Transferencia(ativo_id=parque["p1"], planta_origem_id=1, planta_destino_id=outra.id, motivo="outro", solicitado_por_id=1, status="aguardando_admin"))
        db.add(Contagem(nome="Impressoras", planta_id=1, dominio="impressora", status="aberta"))
    assert dados(client, ti, bloco("equipamento", ids=[parque["p1"]]))["equipamento"] == {"fora": True}
    assert dados(client, fora, bloco("equipamento", ids=[parque["n1"]]))["equipamento"] == {"fora": True}
    d = dados(client, ti, bloco("transferencias"), bloco("contagens"), bloco("software"))
    assert d["transferencias"]["total"] == 0 and d["contagens"]["itens"] == [] and d["software"] == {"sem_acesso": True}


def test_so_o_que_a_conta_pode_ver(client, parque):
    with TestingSession.begin() as db:
        ti, _ = token_usuario(db, 1, "tecnico", ["ativos", "monitor", "manutencoes"])  # só o inventário de computadores
        rh, _ = token_usuario(db, 1, "pessoas", ["rh"])
    todos = [bloco(t) for t in blocos_inicio.TIPOS]
    d = dados(client, ti, *todos)
    assert {t for t, v in d.items() if "sem_acesso" not in v} == set(client.get(ROTA, headers=ti).json()["disponiveis"])
    assert {"impressoras", "paginas", "linhas", "valor", "contratos", "desligamentos", "emprestimos"} <= {t for t, v in d.items() if "sem_acesso" in v}
    assert [g["chave"] for g in d["equipamentos"]["grupos"]] == ["ti"]
    assert dados(client, ti, bloco("equipamentos", inventario="impressora"))["equipamentos"] == {"sem_acesso": True}
    assert {t for t, v in dados(client, rh, *todos).items() if "sem_acesso" not in v} == {"atencao", "atalhos"}
    assert client.post(f"{ROTA}/dados", json={"blocos": []}).status_code == 401


def test_um_bloco_com_defeito_nao_apaga_os_outros(client, auth_headers, parque, monkeypatch):
    def quebra(*_):
        raise RuntimeError("falhou")
    monkeypatch.setitem(blocos_inicio.TIPOS, "garantias", (lambda u: True, quebra))
    d = dados(client, auth_headers, bloco("garantias"), bloco("equipamentos"))
    assert d["garantias"] == {"erro": True} and d["equipamentos"]["total"] == 6
