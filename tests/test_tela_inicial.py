"""Tela inicial personalizada: a arrumação é de cada conta e cada bloco respeita a permissão."""
import json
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


def telas(client, headers):
    return client.get(ROTA, headers=headers).json()["telas"]


def guardar(client, headers, *lista):
    return client.put(ROTA, json={"telas": list(lista)}, headers=headers)


def tela(*blocos, id="inicio", **extra):
    return {"id": id, "blocos": list(blocos), **extra}


PADRAO = [{"id": "inicio", "blocos": None}]


def test_guarda_as_telas_na_conta_e_volta_ao_padrao(client, auth_headers):
    inicio = client.get(ROTA, headers=auth_headers).json()
    assert inicio["telas"] == PADRAO and set(inicio["disponiveis"]) == set(blocos_inicio.TIPOS)
    primeira = tela({**bloco("equipamentos", separar="status", formato="rosca"), "nome": "Meu parque"}, bloco("atalhos", atalhos=["scanner"]))
    segunda = tela(bloco("recado", texto="Ligar"), id="t2", nome="Impressoras")
    assert guardar(client, auth_headers, primeira, segunda).json()["telas"] == [primeira, segunda]
    assert telas(client, auth_headers) == [primeira, segunda]
    with TestingSession.begin() as db:
        outra, _ = token_usuario(db, 1, "outra", ["ativos"])
    assert telas(client, outra) == PADRAO, "a tela de um não aparece para o outro"
    assert guardar(client, auth_headers, tela(), {"id": "t2"}).json()["telas"] == [tela(), {"id": "t2", "blocos": None}], "tela vazia é escolha, não é o padrão"
    assert client.delete(ROTA, headers=auth_headers).json()["telas"] == PADRAO


def test_tela_gravada_antes_de_existirem_as_abas_continua_igual(client, auth_headers):
    client.put(ROTA, json={"telas": [tela()]}, headers=auth_headers)
    with TestingSession.begin() as db:
        u = db.query(Usuario).filter(Usuario.tela_inicial.isnot(None)).one()
        u.tela_inicial = json.dumps([bloco("atencao"), {"id": "x", "tipo": "aposentado", "largura": 4, "altura": 3}])
    # O bloco que deixou de existir sai, sem derrubar os outros.
    assert telas(client, auth_headers) == [tela(bloco("atencao"))]


@pytest.mark.parametrize("errado", [
    {"tipo": "senhas"}, {"largura": 13}, {"altura": 0}, {"id": "<b>"}, {"nome": "x" * 61}, {"opcoes": {"sql": "1"}},
    {"opcoes": {"abrir": "javascript:x"}}, {"opcoes": {"dias": 31}}, {"opcoes": {"ids": [0]}},
    {"opcoes": {"botoes": [{"nome": "x", "url": "javascript:alert(1)"}]}}, {"opcoes": {"botoes": [{"nome": "x", "url": "https://"}]}},
    {"opcoes": {"itens": [{"texto": " "}]}}, {"opcoes": {"texto": "x" * 2001}},
])
def test_recusa_bloco_fora_do_combinado(client, auth_headers, errado):
    assert guardar(client, auth_headers, tela({**bloco("equipamentos"), **errado})).status_code == 422
    assert telas(client, auth_headers) == PADRAO


def test_limites_das_telas(client, auth_headers):
    assert guardar(client, auth_headers, tela(*[bloco("atalhos")] * 41)).status_code == 422
    assert guardar(client, auth_headers, *[tela(id=f"t{n}") for n in range(9)]).status_code == 422
    assert guardar(client, auth_headers, tela(), tela()).status_code == 422, "duas telas com o mesmo id"
    assert guardar(client, auth_headers).status_code == 422


def test_marcar_na_lista_grava_so_ela(client, auth_headers):
    lista = bloco("minha_lista", itens=[{"texto": "Toner", "feito": False}])
    guardar(client, auth_headers, tela(bloco("recado", texto="Oi")), tela(lista, id="t2"))
    feito = [{"texto": "Toner", "feito": True}, {"texto": "Etiquetas", "feito": False}]
    assert client.put(f"{ROTA}/lista/minha_lista", json=feito, headers=auth_headers).status_code == 204
    assert telas(client, auth_headers) == [tela(bloco("recado", texto="Oi")), tela(bloco("minha_lista", itens=feito), id="t2")]
    assert client.put(f"{ROTA}/lista/recado", json=feito, headers=auth_headers).status_code == 404
    with TestingSession.begin() as db:
        outra, _ = token_usuario(db, 1, "outra", ["ativos"])
    assert client.put(f"{ROTA}/lista/minha_lista", json=[], headers=outra).status_code == 404


def filtrados(client, headers, filtro, *blocos):
    r = client.post(f"{ROTA}/dados", json={"blocos": list(blocos), "filtro": filtro}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_filtro_por_departamento_vale_para_quem_tem_a_informacao(client, auth_headers, parque):
    tipos = ["equipamentos", "valor", "taxa_uso", "garantias", "atividade", "manutencoes", "emprestimos", "transferencias", "linhas", "impressoras", "contratos", "recado"]
    r = filtrados(client, auth_headers, {"departamento": "Engenharia"}, *map(bloco, tipos))
    d = r["blocos"]
    assert not [t for t in tipos if d[t].get("erro")]
    assert (d["equipamentos"]["total"], d["valor"]["total"], d["taxa_uso"]["total"], d["garantias"]["total"]) == (1, 100, 1, 1)
    assert d["manutencoes"]["total"] == d["emprestimos"]["total"] == d["linhas"]["total"] == 0 and d["impressoras"]["itens"] == []
    # Contrato não tem departamento: continua igual, e a tela avisa.
    assert d["contratos"]["total"] == 1 and r["filtros"]["contratos"] == r["filtros"]["recado"] == [] and r["filtros"]["valor"] == ["departamento"]
    assert r["departamentos"] == ["Engenharia"]
    assert filtrados(client, auth_headers, {}, bloco("contratos"))["departamentos"] == [], "sem bloco que use, nem pergunta"


def test_filtro_por_periodo_nos_montados(client, auth_headers, parque):
    def montado(id, assunto, **m):
        return {**bloco("montado", formato="numero", montagem={"assunto": assunto, **m}), "id": id}

    blocos = [montado("man", "manutencoes"), montado("emp", "emprestimos"), montado("eq", "equipamentos"),
              bloco("numeros", numeros=[{"montagem": {"assunto": "manutencoes"}}, {"nome": "Todos", "montagem": {"assunto": "equipamentos"}}])]
    livre = filtrados(client, auth_headers, {}, *blocos)["blocos"]
    r = filtrados(client, auth_headers, {"periodo": "30_dias"}, *blocos)
    assert (livre["man"]["total"], livre["emp"]["total"]) == (1, 1)
    assert (r["blocos"]["man"]["total"], r["blocos"]["emp"]["total"]) == (0, 1), "a manutenção abriu há 30 dias; o empréstimo, há 9"
    assert r["blocos"]["eq"]["total"] == 6 and r["filtros"]["eq"] == ["departamento"] and r["filtros"]["man"] == ["departamento", "periodo"]
    assert [n["total"] for n in r["blocos"]["numeros"]["numeros"]] == [0, 6]
    itens = client.post(f"{ROTA}/montador/itens", json={"montagem": {"assunto": "emprestimos"}, "filtro": {"departamento": "Engenharia"}}, headers=auth_headers).json()
    assert itens["quantos"] == 0, "a lista do clique segue o mesmo filtro do número"


def test_lista_montada_diz_o_que_da_para_resolver(client, auth_headers, parque):
    montados = [{**bloco("montado", formato="lista", montagem={"assunto": a}), "id": a} for a in ("emprestimos", "manutencoes", "equipamentos")]
    d = dados(client, auth_headers, *montados)
    emprestimo, manutencao = d["emprestimos"]["itens"][0], d["manutencoes"]["itens"][0]
    assert emprestimo["registro"] and emprestimo["pessoa"] == "Ana" and manutencao["registro"]
    assert all("registro" not in i for i in d["equipamentos"]["itens"])
    with TestingSession.begin() as db:
        db.query(Manutencao).update({"orcamento_status": "pendente"})
    assert "registro" not in dados(client, auth_headers, montados[1])["manutencoes"]["itens"][0], "orçamento sem resposta: não se conclui daqui"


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
    assert {t for t, v in dados(client, rh, *todos).items() if "sem_acesso" not in v} == {"atencao", "atalhos", "recado", "minha_lista", "botoes", "contagem_regressiva", "titulo"}
    assert client.post(f"{ROTA}/dados", json={"blocos": []}).status_code == 401


def test_um_bloco_com_defeito_nao_apaga_os_outros(client, auth_headers, parque, monkeypatch):
    def quebra(*_):
        raise RuntimeError("falhou")
    monkeypatch.setitem(blocos_inicio.TIPOS, "garantias", (lambda u: True, quebra))
    d = dados(client, auth_headers, bloco("garantias"), bloco("equipamentos"))
    assert d["garantias"] == {"erro": True} and d["equipamentos"]["total"] == 6
