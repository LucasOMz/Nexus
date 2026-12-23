"""Resumo cruzado, gráfico, campo calculado e envio com anexo dos relatórios montados."""
from __future__ import annotations

import base64
import io
import zipfile
from datetime import datetime, timedelta

import pytest
from PIL import Image

from app.models.core import Ativo, FiltroSalvo, LogAuditoria
from app.services import (
    email_service,
    relatorios_agendados,
    relatorios_arquivo,
    relatorios_montador,
)
from tests.conftest import TestingSession
from tests.test_relatorios_montador import (  # noqa: F401 — o parque de exemplo é o mesmo
    BASE,
    HOJE,
    _consultar,
    _conta,
    _def,
    _dias,
    _filtro,
    parque,
)


def _resumo(linhas="departamento", colunas=None, calcular="contar", campo=None, por="mes", **k):
    return {"linhas": {"campo": linhas, "por": por}, "colunas": {"campo": colunas} if colunas else None, "calcular": calcular, "campo": campo, **k}


def _pedir(client, h, resumo, status=200, **k):
    r = client.post(f"{BASE}/resumo", json={"definicao": _def(visao="resumo", resumo=resumo, **k)}, headers=h)
    assert r.status_code == status, r.text
    return r.json()


def _tabela(r):
    return {i["nome"]: ([c["t"] for c in i["celulas"]], i["total"]["t"]) for i in r["linhas"]}


def test_cruza_departamento_com_status(client, auth_headers, parque):  # noqa: F811
    r = _pedir(client, auth_headers, _resumo(colunas="status"))
    assert [c["nome"] for c in r["colunas"]] == ["Estoque", "Em uso"]
    assert _tabela(r) == {"Engenharia": (["—", "2"], "2"), "Financeiro": (["1", "—"], "1"), "Sem departamento": (["1", "1"], "2")}
    assert r["total_geral"]["t"] == "5" and r["total"] == 5
    soma = _pedir(client, auth_headers, _resumo(colunas="status", calcular="soma", campo="valor", ordem="menor"))
    assert [(i["nome"], i["total"]["t"]) for i in soma["linhas"]] == [
        ("Sem departamento", "R$ 500,00"), ("Engenharia", "R$ 3.000,00"), ("Financeiro", "R$ 3.000,00")]
    assert soma["total_geral"]["t"] == "R$ 6.500,00" and soma["grafico"]["titulo"] == "Valor por departamento"


@pytest.mark.parametrize("assunto", list(relatorios_montador.ASSUNTOS))
def test_todo_assunto_resume_por_qualquer_campo(client, auth_headers, parque, assunto):  # noqa: F811
    campos = next(a for a in client.get(f"{BASE}/assuntos", headers=auth_headers).json()["assuntos"] if a["chave"] == assunto)["campos"]
    eixos = [c["chave"] for c in campos if c["agrupavel"] and not c["so_filtro"]]
    contas = [("contar", None)] + [(op, c["chave"]) for c in campos if c["tipo"] == "numero" and not c["so_filtro"]
                                   for op in (["soma", "media"] if c["somar"] else ["media"])]
    total = _pedir(client, auth_headers, _resumo(eixos[0]), assunto=assunto)["total"]
    assert total, "o parque de exemplo tem registros de todos os assuntos"
    for i, eixo in enumerate(eixos):
        outro = eixos[i - 1] if len(eixos) > 1 else None
        r = _pedir(client, auth_headers, _resumo(eixo, colunas=outro), assunto=assunto)
        assert r["total"] == total == sum(x["total"]["n"] for x in r["linhas"]) == sum(c["total"]["n"] for c in r["colunas"]) or not outro, eixo
    for op, campo in contas:
        assert _pedir(client, auth_headers, _resumo(eixos[0], calcular=op, campo=campo), assunto=assunto)["total"] == total


def test_media_do_total_e_a_media_de_verdade(client, auth_headers, parque):  # noqa: F811
    r = _pedir(client, auth_headers, _resumo(calcular="media", campo="valor"))
    # 1000, 2000, 3000 e 500; o quinto não tem valor e não puxa a média para baixo.
    assert r["total_geral"]["t"] == "R$ 1.625,00" and _tabela(r)["Engenharia"][1] == "R$ 1.500,00"
    assert "rosca" not in r["grafico"]["tipos"], "médias não formam um todo"
    assert _pedir(client, auth_headers, _resumo(calcular="maior", campo="valor"))["total_geral"]["t"] == "R$ 3.000,00"


@pytest.mark.parametrize(("linhas", "por"), [("departamento", "mes"), ("status", "mes"), ("data_garantia", "mes"), ("data_garantia", "ano"), ("ram_gb", "mes"),
                                             ("cadastrado_em", "mes"), ("extra_3", "mes")])
def test_clicar_num_numero_abre_os_mesmos_registros(client, auth_headers, parque, linhas, por):  # noqa: F811
    r = _pedir(client, auth_headers, _resumo(linhas, colunas="modelo" if linhas != "modelo" else None, por=por))
    assert sum(i["total"]["n"] for i in r["linhas"]) == 5
    for i in r["linhas"]:
        lista = _consultar(client, auth_headers, _def(filtro={"juntar": "todas", "itens": [i["filtro"]]}))
        assert lista["total"] == i["total"]["n"], i


def test_escritas_diferentes_ficam_juntas_e_sobra_vira_outros(client, auth_headers, parque):  # noqa: F811
    with TestingSession() as db:
        for n in range(20):
            db.add(Ativo(id=100 + n, planta_id=1, dominio="ti", patrimonio=f"X-{n}", numero_serie=f"X{n}", modelo=f"Modelo {n:02}", marca="DELL" if n else "HP",
                         status="estoque", qr_payload=f"x{n}", valor=n))
        db.commit()
    r = _pedir(client, auth_headers, _resumo("marca", colunas="modelo"))
    assert {i["nome"]: i["total"]["n"] for i in r["linhas"]} in ({"DELL": 24, "HP": 1}, {"Dell": 24, "HP": 1})
    assert len(r["colunas"]) == 12 and r["colunas"][-1]["nome"] == "Outros (10)" and r["colunas"][-1]["filtro"] is None
    assert sum(c["total"]["n"] for c in r["colunas"]) == 25 and "Outros" in r["avisos"][0]
    g = _pedir(client, auth_headers, _resumo("modelo"))["grafico"]
    assert len(g["pontos"]) == 12 and g["pontos"][-1]["nome"] == "Outros" and sum(p["valor"] for p in g["pontos"]) == 25
    assert len(g["fatias"]) == 6 and sum(p["valor"] for p in g["fatias"]) == 25


def test_linha_do_tempo_mostra_o_mes_vazio(client, auth_headers, parque):  # noqa: F811
    g = _pedir(client, auth_headers, _resumo("data_garantia", grafico="linha"))["grafico"]
    assert g["tipo"] == "linha" and "sem data" in g["nota"]
    primeiro, ultimo = _dias(-5), _dias(400)
    assert len(g["pontos"]) == (ultimo.year - primeiro.year) * 12 + ultimo.month - primeiro.month + 1
    assert sum(p["valor"] for p in g["pontos"]) == 4
    # Linha entre departamentos não quer dizer nada: cai para barras.
    assert _pedir(client, auth_headers, _resumo(grafico="linha"))["grafico"]["tipo"] == "barras"


@pytest.mark.parametrize(("resumo", "status", "trecho"), [
    (None, 422, "linhas do resumo"), (_resumo("patrimonio"), 422, "não serve para resumir"), (_resumo("nada"), 422, "não existe mais"),
    (_resumo(calcular="soma"), 422, "Escolha o número"), (_resumo(calcular="soma", campo="ram_gb"), 422, "não serve para essa conta"),
    (_resumo(calcular="media", campo="modelo"), 422, "não serve para essa conta"), (_resumo(colunas="departamento"), 422, "campos diferentes")])
def test_resumo_errado_explica_o_problema(client, auth_headers, parque, resumo, status, trecho):  # noqa: F811
    assert trecho in _pedir(client, auth_headers, resumo, status)["detail"]


# --- Campo calculado ----------------------------------------------------------

def _calc(tipo, a=None, b=None, **k):
    return {"id": "calc_1", "nome": "Meu campo", "tipo": tipo, "a": a, "b": b, **k}


def _coluna(client, h, calc, **k):
    r = _consultar(client, h, _def(campos=["patrimonio", "calc_1"], calculados=[calc], ordem=[{"campo": "patrimonio"}], **k))
    return {i["v"][0]: i["v"][1] for i in r["linhas"]}, r


def _ha_anos(n: int, dias: int = 0):
    dia = HOJE + timedelta(days=dias)
    try:
        return dia.replace(year=dia.year - n)
    except ValueError:
        return dia.replace(year=dia.year - n, day=28)


def test_idade_conta_anos_completos(client, auth_headers, parque):  # noqa: F811
    with TestingSession() as db:
        db.get(Ativo, 1).data_aquisicao = _ha_anos(3)
        db.get(Ativo, 2).data_aquisicao = _ha_anos(3, 1)
        db.get(Ativo, 3).data_aquisicao = _dias(40)
        db.commit()
    anos, r = _coluna(client, auth_headers, _calc("tempo", "data_aquisicao"))
    assert anos["NB-1"] == "3 anos" and anos["NB-2"] in {"2 anos", "3 anos"} and anos["NB-3"] == "0 anos" and anos["NB-4"] == "—"
    if (HOJE.month, HOJE.day) not in {(2, 28), (2, 29)}:
        assert anos["NB-2"] == "2 anos", "o aniversário é amanhã"
    assert r["colunas"][1]["rotulo"] == "Meu campo"
    dias, _ = _coluna(client, auth_headers, _calc("tempo", "data_aquisicao", unidade="dias"))
    assert dias["NB-3"] == "-40 dias" and dias["NB-1"] == f"{(HOJE - _ha_anos(3)).days:,} dias".replace(",", ".")
    # Hoje até uma data, e um campo de data que a empresa criou.
    assert _coluna(client, auth_headers, _calc("tempo", None, "data_garantia", unidade="dias"))[0]["NB-1"] == "30 dias"
    assert _coluna(client, auth_headers, _calc("tempo", "extra_4", unidade="dias"))[0]["NB-1"] == "1 dia"
    assert _coluna(client, auth_headers, _calc("tempo", "data_aquisicao", "data_garantia", unidade="meses"))[0]["NB-1"] in {"36 meses", "37 meses"}


def test_conta_e_texto_juntos(client, auth_headers, parque):  # noqa: F811
    h = auth_headers
    valores, r = _coluna(client, h, _calc("conta", "valor", op="vezes", numero=0.8))
    assert valores["NB-1"] == "R$ 800,00" and valores["NB-4"] == "—" and r["totais"]["calc_1"] == "R$ 5.200,00"
    por_gb, r = _coluna(client, h, _calc("conta", "valor", "ram_gb", op="dividido"))
    assert por_gb["NB-2"] == "250" and "calc_1" not in r["totais"], "divisão entre campos não se soma"
    assert _coluna(client, h, _calc("texto", "marca", "modelo"))[0]["NB-1"] == "Dell - Latitude Avançado"
    assert _coluna(client, h, _calc("texto", "com_quem", "modelo"))[0]["NB-3"] == "Latitude Avançado", "sem um dos lados, fica só o outro"
    # Serve para filtrar, ordenar, agrupar e resumir.
    filtrado = _consultar(client, h, _def(calculados=[_calc("conta", "valor", op="dividido", numero=1000)], ordem=[{"campo": "calc_1", "desc": True}],
                                          filtro=_filtro(("calc_1", "minimo", 2))))
    assert [i["v"][0] for i in filtrado["linhas"]] == ["NB-3", "NB-2"]
    idade = _calc("tempo", "data_garantia", unidade="meses")
    assert _pedir(client, h, _resumo("calc_1"), calculados=[idade])["total"] == 5
    assert _pedir(client, h, _resumo(calcular="media", campo="calc_1"), calculados=[idade])["total_geral"]["t"].endswith(("mês", "meses"))
    agrupado = _consultar(client, h, _def(calculados=[idade], agrupar="calc_1"))
    assert sum(g["total"] for g in agrupado["grupos"]) == 5
    contar = client.post(f"{BASE}/contar", headers=h, json={"assunto": "ativos_ti", "filtro": _filtro(("calc_1", "vazio")), "calculados": [idade]})
    assert contar.json()["total"] == 1


@pytest.mark.parametrize(("calc", "trecho"), [
    (_calc("tempo"), "ao menos uma data"), (_calc("tempo", "modelo"), "precisa de uma data"), (_calc("conta", "valor"), "digite um número"),
    (_calc("conta", "valor", op="dividido", numero=0), "dividir por zero"), (_calc("conta", "valor", "ram_gb", op="mais"), "tipos diferentes"),
    (_calc("texto", "modelo"), "Escolha os campos")])
def test_calculo_errado_explica_o_problema(client, auth_headers, parque, calc, trecho):  # noqa: F811
    assert trecho in _consultar(client, auth_headers, _def(campos=["patrimonio", "calc_1"], calculados=[calc]), status=422)["detail"]


def test_calculo_nao_revela_o_que_a_conta_nao_ve(client, auth_headers, parque):  # noqa: F811
    client.get("/api/v1/auth/me", headers=auth_headers)
    sem_valor = _conta(30, permissoes={"modulos": ["relatorios", "ativos"], "inventarios": ["ti"], "acoes": []})
    calc = _calc("conta", "valor", op="mais", numero=1)
    r = _consultar(client, sem_valor, _def(campos=["patrimonio", "calc_1"], calculados=[calc]))
    assert [c["chave"] for c in r["colunas"]] == ["patrimonio"] and "Meu campo" in r["avisos"][0]
    _consultar(client, sem_valor, _def(calculados=[calc], filtro=_filtro(("calc_1", "minimo", 1))), status=403)
    _pedir(client, sem_valor, _resumo(calcular="soma", campo="calc_1"), 403, calculados=[calc])
    _pedir(client, sem_valor, _resumo(calcular="soma", campo="valor"), 403)


def test_idades_no_grafico_vao_da_menor_para_a_maior(client, auth_headers, parque):  # noqa: F811
    pontos = _pedir(client, auth_headers, _resumo("ram_gb"))["grafico"]["pontos"]
    assert [p["nome"] for p in pontos] == ["8 GB", "16 GB", "32 GB", "Sem memória"]


def test_filtro_salvo_nao_guarda_campo_calculado(client, auth_headers, parque):  # noqa: F811
    r = client.post(f"{BASE}/filtros", headers=auth_headers, json={"nome": "x", "assunto": "ativos_ti", "filtro": _filtro(("calc_1", "minimo", 1))})
    assert r.status_code == 422 and "campo calculado" in r.json()["detail"]


# --- Arquivos e envio ---------------------------------------------------------

def _baixar(client, h, definicao, formato, **k):
    r = client.post(f"{BASE}/arquivo", headers=h, json={"definicao": definicao, "formato": formato, "titulo": "Resumo", **k})
    assert r.status_code == 200, r.text
    return r.content


def test_resumo_sai_nos_tres_formatos(client, auth_headers, parque):  # noqa: F811
    d = _def(visao="resumo", resumo=_resumo(colunas="status", calcular="soma", campo="valor"))
    linhas = _baixar(client, auth_headers, d, "csv").decode("utf-8-sig").splitlines()
    assert linhas[0].startswith("Departamento;") and linhas[0].endswith(";Total") and linhas[-1].startswith("Total;") and linhas[-1].endswith(";6500")
    with zipfile.ZipFile(io.BytesIO(_baixar(client, auth_headers, d, "xlsx"))) as z:
        assert "<v>6500</v>" in z.read("xl/worksheets/sheet1.xml").decode()
    com, sem = (_baixar(client, auth_headers, d, "pdf", grafico=g) for g in (True, False))
    assert com[:4] == b"%PDF" == sem[:4] and len(com) > len(sem)
    for tipo, eixo in (("barras", "departamento"), ("colunas", "status"), ("rosca", "status"), ("linha", "data_garantia")):
        assert _baixar(client, auth_headers, _def(visao="grafico", resumo=_resumo(eixo, grafico=tipo)), "pdf", tabela=False)[:4] == b"%PDF"
    negativo = _def(visao="grafico", resumo=_resumo(calcular="soma", campo="calc_1"), calculados=[_calc("conta", "valor", op="menos", numero=1800)])
    assert _baixar(client, auth_headers, negativo, "pdf")[:4] == b"%PDF"
    vazio = _def(visao="grafico", resumo=_resumo(), filtro=_filtro(("modelo", "contem", "nada disso")))
    assert _baixar(client, auth_headers, vazio, "pdf", tabela=False)[:4] == b"%PDF"
    assert _baixar(client, auth_headers, _def(agrupar="departamento", campos=["patrimonio", "valor"]), "pdf")[:4] == b"%PDF"


def test_previa_mostra_a_primeira_pagina(client, auth_headers, parque):  # noqa: F811
    def ver(status=200, **k):
        r = client.post(f"{BASE}/previa", headers=auth_headers, json={"titulo": "Prévia", **k})
        assert r.status_code == status, r.text
        return r.json()

    def tamanho(p):
        return Image.open(io.BytesIO(base64.b64decode(p["imagem"].removeprefix("data:image/png;base64,")))).size

    lista = _def(campos=["patrimonio", "valor"])
    em_pe, deitada = ver(definicao=lista), ver(definicao=lista, folha="paisagem")
    assert tamanho(em_pe)[0] < tamanho(em_pe)[1] and tamanho(deitada)[0] > tamanho(deitada)[1]
    assert em_pe["mais_paginas"] is False and ver(definicao=lista, assinatura=True)["imagem"] != em_pe["imagem"]
    assert ver(definicao=_def(visao="grafico", resumo=_resumo()), tabela=False)["mais_paginas"] is False
    ver(422, definicao=_def(campos=["nao_existe"]))
    # Ver a prévia não é exportar.
    with TestingSession() as db:
        assert not db.query(LogAuditoria).filter(LogAuditoria.acao == "exportar_relatorio").count()


def test_previa_nao_le_o_relatorio_inteiro(client, auth_headers, parque, monkeypatch):  # noqa: F811
    corpo = {"titulo": "Prévia", "definicao": _def(campos=["patrimonio", "valor"])}
    monkeypatch.setattr(relatorios_arquivo, "LINHAS_PREVIA", 2)
    r = client.post(f"{BASE}/previa", headers=auth_headers, json=corpo)
    assert r.status_code == 200 and r.json()["mais_paginas"] is True
    monkeypatch.setitem(relatorios_montador.LIMITE_EXPORTACAO, "pdf", 3)
    r = client.post(f"{BASE}/previa", headers=auth_headers, json=corpo)
    assert r.status_code == 422 and "aceita até 3" in r.json()["detail"]


def _despachar(client, h, monkeypatch, definicao, **agenda):
    salvo = client.post(f"{BASE}/relatorios", json={"nome": "Garantias", "definicao": definicao}, headers=h).json()
    r = client.put(f"/api/v1/relatorios/salvos/{salvo['id']}/agenda", headers=h, json={"dias": [0], "hora": "08:00", "emails": ["ana@empresa.example"], **agenda})
    assert r.status_code == 200, r.text
    enviados = []
    monkeypatch.setattr("app.services.email_service.pronto", lambda db: (True, ""))
    monkeypatch.setattr("app.services.email_service.enviar", lambda db, para, assunto, texto, html=None, anexo=None: enviados.append((html, anexo)))
    with TestingSession() as db:
        relatorios_agendados.despachar(db, datetime(2026, 12, 14, 9, 0).astimezone())
        agenda = db.get(FiltroSalvo, salvo["id"]).filtros["agenda"]
    assert agenda["ultimo_erro"] is None and agenda["ultimo_envio"].startswith("2026-12-14")
    return enviados


def test_envio_leva_o_arquivo(client, auth_headers, parque, monkeypatch):  # noqa: F811
    (_, anexo), = _despachar(client, auth_headers, monkeypatch, _def(), anexo="pdf")
    assert anexo.nome.startswith("garantias") and anexo.nome.endswith(".pdf") and anexo.conteudo[:4] == b"%PDF"
    (html, anexo), = _despachar(client, auth_headers, monkeypatch, _def(visao="resumo", resumo=_resumo()), anexo="csv")
    assert "Engenharia" in html and "Engenharia;2" in anexo.conteudo.decode()
    (_, anexo), = _despachar(client, auth_headers, monkeypatch, _def())
    assert anexo is None


def test_envio_sem_resultado_ou_com_arquivo_grande(client, auth_headers, parque, monkeypatch):  # noqa: F811
    nada = _def(filtro=_filtro(("modelo", "contem", "nada disso")))
    assert _despachar(client, auth_headers, monkeypatch, nada, so_com_resultado=True, anexo="pdf") == []
    assert len(_despachar(client, auth_headers, monkeypatch, nada, anexo="pdf")) == 1
    monkeypatch.setitem(relatorios_montador.LIMITE_EXPORTACAO, "pdf", 2)
    (html, anexo), = _despachar(client, auth_headers, monkeypatch, _def(), anexo="pdf")
    assert anexo is None and "não foi anexado" in html and "NB-1" in html
    monkeypatch.setattr(relatorios_agendados, "MAX_ANEXO", 10)
    (html, anexo), = _despachar(client, auth_headers, monkeypatch, _def(), anexo="csv")
    assert anexo is None and "grande demais" in html


def test_sem_smtp_o_envio_espera_na_fila(client, auth_headers, parque, monkeypatch):  # noqa: F811
    assert client.get("/api/v1/relatorios/catalogo", headers=auth_headers).json()["email_pronto"] is False
    salvo = client.post(f"{BASE}/relatorios", json={"nome": "Garantias", "definicao": _def()}, headers=auth_headers).json()
    url, agenda = f"/api/v1/relatorios/salvos/{salvo['id']}/agenda", {"dias": [0], "hora": "08:00", "emails": ["ana@empresa.example"], "anexo": "pdf"}
    assert client.put(url, headers=auth_headers, json={**agenda, "opcoes": {"assinatura": True}}).status_code == 200
    enviados, opcoes = [], []
    original = relatorios_arquivo.gerar
    monkeypatch.setattr(relatorios_arquivo, "gerar", lambda *a: opcoes.append(a[-1]) or original(*a))
    monkeypatch.setattr("app.services.email_service.enviar", lambda db, para, *a, **k: enviados.append(para))

    def despachar(dia, hora=9):
        with TestingSession() as db:
            relatorios_agendados.despachar(db, datetime(2026, 12, dia, hora, 0).astimezone())
            return db.get(FiltroSalvo, salvo["id"]).filtros["agenda"]

    assert not despachar(14, 7).get("pendente"), "antes da hora não há o que esperar"
    na_fila = despachar(14)
    assert na_fila["pendente"].startswith("2026-12-14") and na_fila["ultimo_envio"] is None and not na_fila["ultimo_erro"]
    # Mudar a agenda não tira da fila nem desfaz as opções do PDF.
    assert client.put(url, headers=auth_headers, json=agenda).json()["agenda"]["opcoes"]["assinatura"] is True
    assert despachar(21)["pendente"] == na_fila["pendente"] and enviados == []
    # O SMTP foi configurado numa quarta: sai na hora, uma vez só.
    monkeypatch.setattr("app.services.email_service.pronto", lambda db: (True, ""))
    assert despachar(23)["pendente"] is None and len(enviados) == 1 and opcoes[0].assinatura
    despachar(23, 10)
    assert len(enviados) == 1


def test_mensagem_com_anexo_e_valida():
    cfg = type("Cfg", (), {"assunto_prefixo": "", "remetente_nome": "Nexus", "remetente_email": "nexus@empresa.example", "responder_para": None})()
    msg = email_service._montar(cfg, "a@empresa.example", "Relatório", "texto", "<p>html</p>", email_service.Anexo("março.csv", b"a;b", "text/csv; charset=utf-8"))
    anexo, = msg.iter_attachments()
    assert anexo.get_filename() == "março.csv" and anexo.get_content_type() == "text/csv" and anexo.get_payload(decode=True) == b"a;b"
    assert "html" in msg.get_body(("html",)).get_content()


def test_relatorio_salvo_antes_continua_abrindo(client, auth_headers, parque):  # noqa: F811
    with TestingSession() as db:
        db.add(FiltroSalvo(id=77, usuario_id=1, nome="Antigo", tipo="relatorio", filtros={"relatorio": "montador", "definicao": _def()}))
        db.commit()
    salvos = client.get(f"{BASE}/assuntos", headers=auth_headers).json()["relatorios"]
    assert [s["nome"] for s in salvos] == ["Antigo"]
