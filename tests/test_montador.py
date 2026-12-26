"""Bloco montado pela pessoa: contas certas e nada além do que a conta pode ver."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core.security import create_access_token
from app.models.core import Ativo, Departamento, Manutencao, Planta, Usuario
from app.models.smartphone import LinhaMovel
from app.models.software import Licenca, Software
from app.models.ti import AtivoTI
from app.services import montador
from tests.conftest import TestingSession
from tests.test_tela_inicial import ROTA, dados, parque  # noqa: F401


def bloco(formato="numero", inventario=None, **montagem):
    return {"id": "m", "tipo": "montado", "largura": 4, "altura": 3,
            "opcoes": {"formato": formato, "inventario": inventario, "montagem": {"assunto": "equipamentos", **montagem}}}


def cond(campo, operador, *valores, numero=None, ou=False):
    return {"campo": campo, "operador": operador, "valores": list(valores), "numero": numero, "ou": ou}


def total(client, headers, **m):
    return dados(client, headers, bloco(**m))["m"]["total"]


def test_condicoes_com_e_com_ou(client, auth_headers, parque):  # noqa: F811
    def conta(*condicoes):
        return total(client, auth_headers, condicoes=list(condicoes))
    # N1, N2, N3, P1, P2 e S1: o descartado nunca entra.
    assert conta() == 6
    assert conta(cond("inventario", "igual", "ti")) == 3
    assert conta(cond("inventario", "igual", "ti", "impressora")) == 5
    assert conta(cond("inventario", "igual", "ti"), cond("situacao", "igual", "manutencao")) == 1
    assert conta(cond("inventario", "igual", "ti"), cond("situacao", "igual", "manutencao"), cond("situacao", "igual", "emprestado", ou=True)) == 2
    assert conta(cond("marca", "igual", "hp")) == 2
    assert conta(cond("marca", "diferente", "HP")) == 4
    assert conta(cond("modelo", "contem", "42")) == 1
    assert conta(cond("garantia", "proximos", numero=30)) == 1
    assert conta(cond("garantia", "proximos", numero=90)) == 2
    assert conta(cond("valor", "maior_que", numero=40)) == 2
    assert conta(cond("departamento", "vazio")) == 5
    assert conta(cond("conferido_em", "ha_mais_de", numero=365)) >= 4
    assert conta(cond("manutencoes", "maior_que", numero=0)) == 1


def test_contas(client, auth_headers, parque):  # noqa: F811
    def conta(**m):
        return total(client, auth_headers, **m)
    assert conta(calculo="somar", medida="valor") == 170
    assert conta(calculo="maior", medida="valor") == 100
    assert conta(calculo="menor", medida="valor") == 20
    assert conta(calculo="media", medida="valor") == 56.67
    assert conta(calculo="somar", medida="valor", conta={"operador": "vezes", "numero": 2}) == 340
    assert conta(calculo="maior", medida="valor", conta={"operador": "dividido", "numero": 0}) is None
    assert conta(calculo="porcentagem", condicoes=[cond("inventario", "igual", "ti")]) == 50
    assert conta(calculo="somar", medida="valor", condicoes=[cond("marca", "igual", "nenhuma")]) == 0


def test_separar_em_uma_e_duas_divisoes(client, auth_headers, parque):  # noqa: F811
    r = dados(client, auth_headers, bloco("barras", separar=["inventario"]))["m"]
    assert [(g["chave"], g["valor"]) for g in r["grupos"]] == [("ti", 3), ("impressora", 2), ("smartphone", 1)]
    assert r["total"] == 6
    r = dados(client, auth_headers, bloco("empilhado", separar=["inventario", "situacao"]))["m"]
    i, j = r["linhas"].index("ti"), r["colunas"].index("manutencao")
    assert r["valores"][i][j] == 1 and sum(map(sum, r["valores"])) == 6
    # Os que passam do limite são somados, não somem.
    with TestingSession.begin() as db:
        db.add_all([Ativo(planta_id=1, dominio="ti", numero_serie=f"X{i}", marca=f"Marca {i}") for i in range(5)])
    r = dados(client, auth_headers, bloco("barras", separar=["marca"], limite=3))["m"]
    assert len(r["grupos"]) == 3 and r["escondidos"] == 4 and sum(g["valor"] for g in r["grupos"]) + r["resto"] == r["total"] == 11


def test_por_mes_e_comparacao(client, auth_headers, parque):  # noqa: F811
    hoje = datetime.now(montador.FUSO)
    with TestingSession.begin() as db:
        ativo = db.query(Ativo).filter_by(patrimonio="N1").one().id
        db.query(Manutencao).delete()
        db.add_all([Manutencao(ativo_id=ativo, custo=c, data_abertura=q) for c, q in (
            (100, hoje - timedelta(minutes=1)), (50, hoje - timedelta(days=5)), (30, hoje - timedelta(days=40)), (7, hoje - timedelta(days=200)))])
    m = {"assunto": "manutencoes", "calculo": "somar", "medida": "custo", "data": "aberta_em"}
    r = dados(client, auth_headers, bloco(**m, periodo="30_dias", comparar="anterior"))["m"]
    assert (r["total"], r["antes"]) == (150, 30)
    r = dados(client, auth_headers, bloco("linha", **m, separar=["aberta_em"]))["m"]
    assert len(r["grupos"]) == 12 and r["grupos"][-1]["chave"] == f"{hoje:%Y-%m}" and sum(g["valor"] for g in r["grupos"]) == 187
    # Garantia olha para a frente.
    r = dados(client, auth_headers, bloco("colunas", separar=["garantia"], limite=5))["m"]
    assert r["grupos"][0]["chave"] == f"{hoje:%Y-%m}" and sum(g["valor"] for g in r["grupos"]) == 2


@pytest.mark.parametrize("hoje, periodo, comparar, esperado", [
    (date(2026, 3, 31), "mes", "anterior", (date(2026, 2, 1), date(2026, 3, 1))),
    (date(2026, 3, 10), "mes", "anterior", (date(2026, 2, 1), date(2026, 2, 11))),
    (date(2026, 1, 5), "mes", "anterior", (date(2025, 12, 1), date(2025, 12, 6))),
    (date(2028, 2, 29), "ano", "anterior", (date(2027, 1, 1), date(2027, 3, 1))),
    (date(2026, 3, 10), "mes", "ano_passado", (date(2025, 3, 1), date(2025, 3, 11))),
    (date(2026, 3, 10), "30_dias", "anterior", (date(2026, 1, 10), date(2026, 2, 9))),
])
def test_o_periodo_anterior_e_do_mesmo_tamanho(hoje, periodo, comparar, esperado):
    m = montador.Montagem(assunto="manutencoes", data="aberta_em", periodo=periodo, comparar=comparar)
    assert montador._periodo(m, hoje, antes=True) == esperado


def test_lista_calendario_e_detalhe_do_clique(client, auth_headers, parque):  # noqa: F811
    r = dados(client, auth_headers, bloco("lista", colunas=["marca", "garantia"], condicoes=[cond("inventario", "igual", "ti")]))["m"]
    assert r["quantos"] == 3 and {i["codigo"] for i in r["itens"]} == {"N1", "N2", "N3"}
    assert r["colunas"] == ["marca", "garantia"] and all(i["ativo_id"] and i["dominio"] == "ti" for i in r["itens"])
    r = dados(client, auth_headers, bloco("lista", colunas=["com_quem"], condicoes=[cond("situacao", "igual", "emprestado")]))["m"]
    assert [i["valores"]["com_quem"] for i in r["itens"]] == ["Ana"]
    venc = date.today() + timedelta(days=10)
    r = dados(client, auth_headers, bloco("calendario", data="garantia", mes=f"{venc:%Y-%m}"))["m"]
    assert [i["codigo"] for d in r["dias"] if d["dia"] == venc.day for i in d["itens"]] == ["N1"]

    def detalhe(grupo, **m):
        r = client.post(f"{ROTA}/montador/itens", json={"montagem": {"assunto": "equipamentos", **m}, "grupo": grupo}, headers=auth_headers)
        assert r.status_code == 200, r.text
        return sorted(i["codigo"] for i in r.json()["itens"])
    assert detalhe(["impressora"], separar=["inventario"]) == ["P1", "P2"]
    assert detalhe(["HP", "ti"], separar=["marca", "inventario"]) == ["N1"]
    assert detalhe([None], separar=["departamento"], condicoes=[cond("inventario", "igual", "ti")]) == ["N2", "N3"]


def test_todos_os_assuntos_campos_e_formatos_respondem(client, auth_headers, parque):  # noqa: F811
    catalogo = client.get(f"{ROTA}/montador", headers=auth_headers).json()
    assert {a["assunto"] for a in catalogo} == set(montador.ASSUNTOS)
    for a in catalogo:
        tipos = {c["campo"]: c["tipo"] for c in a["campos"]}
        data = next((n for n, t in tipos.items() if t == "data"), None)
        blocos = [{**bloco(f, assunto=a["assunto"], colunas=a["colunas"][:8]), "id": f} for f in ("lista", "tabela", "cartoes", "calendario")]
        for nome, tipo in tipos.items():
            blocos.append({**bloco("barras", assunto=a["assunto"], separar=[nome]), "id": f"s{nome}"})
            if tipo == "numero":
                blocos += [{**bloco("numero", assunto=a["assunto"], calculo=c, medida=nome), "id": f"{c}{nome}"} for c in ("somar", "media", "maior", "menor")]
            for op in montador.OPERADORES[tipo]:
                valor = next((c["opcoes"][0] for c in a["campos"] if c["campo"] == nome and c.get("opcoes")), "x")
                blocos.append({**bloco(assunto=a["assunto"], condicoes=[cond(nome, op, valor, numero=5)], data=data, periodo="mes", comparar="anterior"),
                               "id": f"{op}_{nome}"})
        for inicio in range(0, len(blocos), 40):
            for chave, conteudo in dados(client, auth_headers, *blocos[inicio:inicio + 40]).items():
                assert not conteudo.get("erro") and not conteudo.get("sem_acesso"), (a["assunto"], chave, conteudo)


@pytest.mark.parametrize("errado", [
    {"assunto": "segredos"}, {"separar": ["senha"]}, {"calculo": "somar"}, {"calculo": "somar", "medida": "marca"},
    {"condicoes": [cond("marca", "maior_que", numero=1)]}, {"condicoes": [cond("marca", "igual")]}, {"condicoes": [cond("valor", "maior_que")]},
    {"separar": ["marca", "marca"]}, {"data": "marca"}, {"calculo": "somar", "medida": "valor", "conta": {"operador": "mais"}},
    {"limite": 1000}, {"outra": 1},
])
def test_recusa_montagem_invalida(client, auth_headers, errado):
    assert client.post(f"{ROTA}/dados", json={"blocos": [bloco(**errado)]}, headers=auth_headers).status_code == 422


def test_texto_com_codigo_e_so_texto(client, auth_headers, parque):  # noqa: F811
    assert total(client, auth_headers, condicoes=[cond("marca", "igual", "HP' OR '1'='1")]) == 0
    assert total(client, auth_headers, condicoes=[cond("marca", "contem", "%")]) == 0


def test_disco_e_bateria_do_agente(client, auth_headers, parque):  # noqa: F811
    with TestingSession.begin() as db:
        ids = {a.patrimonio: a.id for a in db.query(Ativo)}
        db.add_all([
            AtivoTI(ativo_id=ids["N1"], inventario_json=json.dumps({"disco_sistema": {"total_gb": 200, "uso_pct": 91.5}, "bateria": {"saude_pct": 40}})),
            AtivoTI(ativo_id=ids["N2"], inventario_json='{"disco_sistema": {"uso_pct"'), AtivoTI(ativo_id=ids["N3"])])
    assert total(client, auth_headers, condicoes=[cond("disco_uso", "maior_que", numero=85)]) == 1
    assert total(client, auth_headers, calculo="menor", medida="bateria") == 40


def test_so_o_que_a_conta_pode_ver(client, parque):  # noqa: F811
    with TestingSession.begin() as db:
        outra = Planta(nome="Filial", sigla="FIL")
        db.add(outra)
        db.flush()
        db.add(Ativo(planta_id=outra.id, dominio="impressora", numero_serie="OUTRA", patrimonio="OUTRA", marca="Longe"))
        soft = Software(nome="Editor")
        db.add(soft)
        db.flush()
        db.add(Licenca(software_id=soft.id, tipo="assinatura", chave_cifrada=b"SEGREDO", chave_impressao="XFIM"))
        db.add(LinhaMovel(numero="11900000099", operadora="Operadora A", planta_id=1))
        conta = Usuario(nome="Só impressoras", email="montador1@empresa.com", senha_hash="x", papel="ti", ativo=True, planta_id=1,
                        permissoes={"modulos": ["ativos"], "inventarios": ["impressora"]})
        db.add(conta)
        db.flush()
        so_impressoras = {"Authorization": "Bearer " + create_access_token(conta.id, "ti")}
    assert total(client, so_impressoras) == 2
    # Pedir outro inventário não abre o que a conta não vê.
    assert dados(client, so_impressoras, bloco(inventario="ti"))["m"] == {"sem_acesso": True}
    assert total(client, so_impressoras, condicoes=[cond("inventario", "igual", "ti")]) == 0
    assert dados(client, so_impressoras, bloco(assunto="licencas"))["m"] == {"sem_acesso": True}
    assert dados(client, so_impressoras, bloco(calculo="somar", medida="valor"))["m"] == {"sem_acesso": True}
    catalogo = {a["assunto"]: {c["campo"] for c in a["campos"]} for a in client.get(f"{ROTA}/montador", headers=so_impressoras).json()}
    assert "equipamentos" in catalogo and "valor" not in catalogo["equipamentos"]
    assert not {"licencas", "linhas", "contratos", "niveis_toner"} & set(catalogo)
    marcas = client.get(f"{ROTA}/montador/valores", params={"assunto": "equipamentos", "campo": "marca"}, headers=so_impressoras).json()
    assert marcas == ["HP"]
    r = client.get(f"{ROTA}/montador/valores", params={"assunto": "licencas", "campo": "programa"}, headers=so_impressoras)
    assert r.json() == []
    r = client.post(f"{ROTA}/montador/itens", json={"montagem": {"assunto": "licencas"}}, headers=so_impressoras)
    assert r.json() == {"sem_acesso": True}


def test_a_chave_da_licenca_nao_e_um_campo():
    for a in montador.ASSUNTOS.values():
        assert not {n for n in a.campos if any(p in n for p in ("chave", "senha", "token", "pin", "imei"))}


def test_saldo_de_consumivel_so_com_todas_as_plantas(client, auth_headers, parque):  # noqa: F811
    m = {"assunto": "consumiveis", "condicoes": [cond("abaixo_do_minimo", "sim")]}
    assert "total" in dados(client, auth_headers, bloco(**m))["m"]
    r = client.post(f"{ROTA}/dados", json={"blocos": [bloco(**m)]}, headers={**auth_headers, "X-Planta-Id": "1"}).json()["blocos"]["m"]
    assert r == {"so_geral": True}


def test_guarda_a_montagem_e_a_aparencia(client, auth_headers):
    b = bloco("barras", separar=["marca"]) | {"nome": "Marcas", "aparencia": {"cor": "roxo", "fundo": "faixa", "esconder": ["seta"], "icone": "printerMonitor"}}
    assert client.put(ROTA, json={"telas": [{"id": "inicio", "blocos": [b]}]}, headers=auth_headers).status_code == 200
    lido = client.get(ROTA, headers=auth_headers).json()["telas"][0]["blocos"][0]
    assert lido["aparencia"]["cor"] == "roxo" and lido["opcoes"]["montagem"]["separar"] == ["marca"]
    b["aparencia"]["cor"] = "url(x)"
    assert client.put(ROTA, json={"telas": [{"id": "inicio", "blocos": [b]}]}, headers=auth_headers).status_code == 422


def test_departamento_de_outra_planta_nao_aparece(client, auth_headers):
    with TestingSession.begin() as db:
        outra = Planta(nome="Filial", sigla="FIL")
        db.add(outra)
        db.flush()
        dep = Departamento(nome="De lá", planta_id=outra.id)
        db.add(dep)
        db.flush()
        db.add(Ativo(planta_id=1, dominio="ti", numero_serie="A", departamento_id=dep.id))
    assert dados(client, auth_headers, bloco("barras", separar=["departamento"]))["m"]["grupos"] == [{"chave": None, "valor": 1}]
