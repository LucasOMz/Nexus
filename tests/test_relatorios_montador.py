"""Montador de relatórios: campos, filtros, grupos, exportação e o que fica salvo."""
from __future__ import annotations

import io
import zipfile
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core.security import create_access_token, hash_password
from app.models import DispositivoAgente, LeituraContador, Movimentacao, Produto
from app.models.contagem import Contagem, ContagemItem
from app.models.contrato import Contrato
from app.models.core import (
    Ativo,
    CampoExtra,
    Categoria,
    Departamento,
    FiltroSalvo,
    Localizacao,
    Manutencao,
    Planta,
    Termo,
    Transferencia,
    Usuario,
)
from app.models.descarte import ItemDescarte, LoteDescarte
from app.models.emprestimo import Emprestimo
from app.models.impressora import AtivoImpressora, EstadoMonitorImpressora
from app.models.integracao import ChamadoIntegracao
from app.models.kanban import Atividade, AtividadeItem, AtividadeResponsavel, Bucket
from app.models.infraestrutura import AtivoInfra
from app.models.smartphone import AtivoSmartphone, LinhaMovel
from app.models.software import AtribuicaoLicenca, Licenca, Software, SoftwareInstalado
from app.models.termo_entrega import EntregaTermo, ModeloTermoEntrega
from app.models.ti import AtivoTI
from app.models.usuario_ativo import UsuarioDoAtivo
from app.services import conferencias, relatorios_agendados, relatorios_filtros
from app.services.audit_service import audit
from app.services.relatorios_montador import ASSUNTOS
from tests.conftest import TestingSession

BASE = "/api/v1/relatorios/montador"
HOJE = datetime.now(relatorios_filtros.FUSO).date()
AGORA = datetime.now(timezone.utc)


def _dias(n: int) -> date:
    return HOJE + timedelta(days=n)


@pytest.fixture()
def parque(client):
    """Duas plantas, cinco computadores, duas impressoras e o que se liga a eles."""
    with TestingSession() as db:
        db.add(Planta(id=2, nome="Filial", sigla="FIL", ativa=True))
        db.add_all([Departamento(id=1, nome="Engenharia", planta_id=1), Departamento(id=2, nome="Financeiro", planta_id=1)])
        db.add(Categoria(id=1, nome="Notebook"))
        db.flush()
        ana = Usuario(id=10, nome="Ana Souza", email="ana@teste.com", senha_hash="x", papel="ti", ativo=True, planta_id=1,
                      departamento_id=1, login_ad="ana.souza")
        db.add(ana)
        db.flush()
        linhas = [
            (1, 1, "NB-1", "em_uso", 1, 16, _dias(30), 1000, "Ana Souza"), (2, 1, "NB-2", "em_uso", 1, 8, _dias(-5), 2000, None),
            (3, 1, "NB-3", "estoque", 2, 32, _dias(400), 3000, None), (4, 1, "NB-4", "estoque", None, None, None, None, None),
            (5, 2, "NB-5", "em_uso", None, 16, _dias(10), 500, None)]
        for id_, planta, pat, status, dep, ram, garantia, valor, quem in linhas:
            db.add(Ativo(id=id_, planta_id=planta, dominio="ti", patrimonio=pat, numero_serie=pat, modelo="Latitude Avançado", marca="Dell", status=status,
                         departamento_id=dep, categoria_id=1, data_garantia=garantia, valor=valor, ultimo_usuario=quem, qr_payload=pat,
                         campos_extras={"1": "azul", "2": 7, "3": True, "4": _dias(-1).isoformat()} if id_ == 1 else None))
            db.flush()
            db.add(AtivoTI(ativo_id=id_, hostname=f"PC{id_}", ram_gb=ram))
        for id_, preto in ((6, 5), (7, 80)):
            db.add(Ativo(id=id_, planta_id=1, dominio="impressora", patrimonio=f"IM-{id_}", numero_serie=f"I{id_}", modelo="M400", status="em_uso", qr_payload=f"i{id_}"))
            db.flush()
            db.add(AtivoImpressora(ativo_id=id_, ip=f"192.0.2.{id_}", contador_paginas=1000 * id_))
            db.add(EstadoMonitorImpressora(ativo_id=id_, comunicacao="online", sucesso_em=AGORA, suprimentos=[
                {"descricao": "Black Cartridge", "percentual": preto, "tipo": 3}, {"descricao": "Cyan Cartridge", "percentual": 50, "tipo": 3}]))
        db.add(Ativo(id=8, planta_id=1, dominio="smartphone", patrimonio="SM-8", numero_serie="S8", modelo="Galaxy A55", status="em_uso", qr_payload="s8"))
        db.flush()
        db.add(AtivoSmartphone(ativo_id=8, imei1="350000000000006", armazenamento_gb=128, cor="Azul"))
        db.add_all([LinhaMovel(numero="11900000012", operadora="Operadora A", valor_mensal=45, planta_id=1, ativo_id=8, desde=_dias(-40)),
                    LinhaMovel(numero="1533000001", operadora="Operadora B", valor_mensal=30, planta_id=1, desde=_dias(-5))])
        for id_, tipo, ficha in ((20, "rack", {"altura_u": 42}), (21, "switch", {"ip": "192.0.2.2", "mac": "02:00:00:00:00:21", "nome": "Principal", "firmware": "17.9",
                                                                              "rack_id": 20, "rack_u": 12, "suporte_empresa": "Fornecedor", "suporte_ate": HOJE + timedelta(days=20)})):
            db.add(Ativo(id=id_, planta_id=1, dominio="infra", patrimonio=f"IN-{id_}", numero_serie=f"R{id_}", modelo="Modelo", status="em_uso", qr_payload=f"r{id_}"))
            db.flush()
            db.add(AtivoInfra(ativo_id=id_, tipo=tipo, **ficha))
        db.add_all([CampoExtra(id=1, nome="Lacre", tipo="texto"), CampoExtra(id=2, nome="Ramal", tipo="numero"),
                    CampoExtra(id=3, nome="Seguro", tipo="sim_nao"), CampoExtra(id=4, nome="Vistoria", tipo="data")])
        chrome = Software(id=1, nome="Google Chrome", fabricante="Google")
        db.add(chrome)
        db.flush()
        for ativo, nome, versao in ((1, "Google Chrome", "99.0"), (2, "Google Chrome", "122.1"), (3, "Google Chrome", "100.0"), (1, "7-Zip", "9")):
            db.add(SoftwareInstalado(ativo_id=ativo, nome=nome, versao=versao, dominio="ti", coletado_em=AGORA))
        db.add(Licenca(id=1, software_id=1, tipo="assinatura", situacao="ativa", seats=10, validade=_dias(20), valor=900,
                       chave_impressao="Z9Z9", chave_hash="hash-secreto"))
        db.flush()
        db.add(AtribuicaoLicenca(licenca_id=1, usuario_id=10))
        db.add(UsuarioDoAtivo(ativo_id=1, nome="EMPRESA\\ana.souza", primeira_vez=AGORA, ultimo_login=AGORA))
        db.add(UsuarioDoAtivo(ativo_id=2, nome="mariana.souza", primeira_vez=AGORA, ultimo_login=AGORA))
        db.add(Manutencao(ativo_id=1, status="aberta", descricao="Tela", custo=150, data_abertura=AGORA - timedelta(days=3)))
        db.commit()
        _rotina(db)
        db.commit()


def _rotina(db):
    """O dia a dia do parque: uma situação de cada para os assuntos que não são cadastro."""
    db.add_all([Localizacao(id=1, nome="Engenharia", planta_id=1, departamento_id=1, andar="1º"),
                Localizacao(id=2, nome="Almoxarifado", planta_id=1), Localizacao(id=3, nome="Sala vazia", planta_id=1),
                Departamento(id=3, nome="Jurídico", planta_id=1)])
    db.flush()
    db.get(Ativo, 3).localizacao_id = 2
    contagem = Contagem(id=1, nome="Almoxarifado de julho", planta_id=1, status="em_contagem", dominio="ti", localizacao_id=2, aberta_por_id=10)
    db.add_all([contagem, Contagem(id=2, nome="Encerrada", planta_id=1, status="finalizada", esperados_final=10, conferidos_final=8,
                                   aberta_em=AGORA - timedelta(days=9))])
    db.flush()
    # NB-3 é desta sala e foi lido duas vezes; NB-1 é de outra; o último código não existe.
    for ativo, codigo in ((3, "NB-3"), (3, "nb-3"), (1, "NB-1"), (None, "XPTO"), (None, " xpto ")):
        db.add(ContagemItem(contagem_id=1, ativo_id=ativo, codigo_lido=codigo, resultado="conforme" if ativo else "nao_cadastrado"))
    db.add_all([Produto(id=1, sku="TN-1", nome="Toner preto", dominio="impressora", tipo_item="consumivel", estoque_minimo=5, preco_unitario=100),
                Produto(id=2, sku="CB-1", nome="Cabo", dominio="ti", tipo_item="consumivel", estoque_minimo=0)])
    db.flush()
    for tipo, quantos, dias in (("entrada", 10, 200), ("saida", 2, 150), ("saida", 6, 10)):
        db.add(Movimentacao(tipo=tipo, produto_id=1, quantidade=quantos, data_mov=AGORA - timedelta(days=dias), usuario_id=10))
    db.add(Movimentacao(tipo="atribuicao", ativo_id=1, quantidade=1, destino_usuario_id=10, usuario_id=10, origem_localizacao_id=2, destino_localizacao_id=1))
    db.add(Movimentacao(tipo="entrada", ativo_id=5, quantidade=1, usuario_id=10))
    db.add(Transferencia(ativo_id=1, planta_origem_id=1, planta_destino_id=2, motivo="transferencia", solicitado_por_id=10,
                         status="em_transito", enviado_em=datetime.now() - timedelta(days=4)))  # noqa: DTZ005
    db.add_all([Emprestimo(ativo_id=2, planta_id=1, usuario_id=10, situacao="retirado", retirado_em=AGORA - timedelta(days=20),
                           devolucao_prevista=AGORA - timedelta(days=5, hours=1)),
                # O NB-5 foi emprestado aqui antes de mudar para a Filial.
                Emprestimo(ativo_id=5, planta_id=1, retirado_por_nome="Visitante", situacao="vistoriado", retirado_em=AGORA - timedelta(days=90),
                           devolvido_em=AGORA - timedelta(days=80), devolucao_prevista=AGORA - timedelta(days=85))])
    db.add_all([Contrato(numero="C-1", planta_id=1, tipo="locacao", inicio=_dias(-100), fim=_dias(30), valor_mensal=700),
                Contrato(numero="C-2", planta_id=1, tipo="locacao", inicio=_dias(-900), fim=_dias(-30), valor_mensal=300)])
    for dias, contador in ((40, 1000), (20, 1500), (1, 1800)):
        db.add(LeituraContador(ativo_id=6, contador=contador, data_leitura=AGORA - timedelta(days=dias)))
    db.add_all([LoteDescarte(id=1, planta_id=1, numero="D-1", status="emitido", motivo="venda", emitido_em=AGORA),
                LoteDescarte(id=2, planta_id=1, numero="D-2", status="cancelado", motivo="sucata")])
    db.flush()
    db.add_all([ItemDescarte(lote_id=1, ativo_id=4, valor_contabil=250, peso_kg=2), ItemDescarte(lote_id=2, ativo_id=4, valor_contabil=999)])
    db.add(Bucket(id=1, planta_id=1, nome="Fazer"))
    db.flush()
    db.add_all([Atividade(id=1, bucket_id=1, titulo="Trocar cabos", prazo=AGORA - timedelta(days=2, hours=1)),
                Atividade(id=2, bucket_id=1, titulo="Pronta", prazo=AGORA - timedelta(days=2), concluida_em=AGORA),
                Atividade(id=3, bucket_id=1, titulo="Guardada", arquivada_em=AGORA)])
    db.flush()
    db.add_all([AtividadeResponsavel(atividade_id=1, usuario_id=10), AtividadeItem(atividade_id=1, texto="a", feito=True), AtividadeItem(atividade_id=1, texto="b")])
    db.add(ModeloTermoEntrega(id=1, nome="Padrão", url_publica="https://nexus.example", prazo_horas=48, exigir_agente=False, campos=[], paginas=[], pdf=b"x"))
    db.add_all([Termo(id=n, ativo_id=ativo, usuario_id=10, hash_sha256="0" * 64, entrega_elegivel=True) for n, ativo in ((1, 1), (2, 1), (3, 2), (4, 3), (5, 4))])
    db.flush()
    for termo, estado, horas in ((1, "enviado", 5), (2, "enviado", -5), (3, "assinado", -5), (4, "enviado", 5)):
        db.add(EntregaTermo(termo_id=termo, modelo_id=1, criado_por=10, destinatario="ana@teste.com", login_ad="ana.souza", colaborador="Ana Souza",
                            estado=estado, convite_hash=f"c{termo}", expira_em=AGORA + timedelta(hours=horas)))
    db.add_all([DispositivoAgente(chave_publica="PUBLICA", chave_hash="H1", codigo_conferencia="123-456", hostname="PC1", estado="aprovado", planta_id=1,
                                  ativo_id=1, versao_agente="1.10.0", visto_em=AGORA - timedelta(days=9, hours=1)),
                DispositivoAgente(chave_publica="PUBLICA2", chave_hash="H2", codigo_conferencia="999-999", hostname="PC-NOVO", versao_agente="1.9.0", visto_em=AGORA)])
    db.add_all([ChamadoIntegracao(ativo_id=1, referencia="CH-1", titulo="Tela piscando", situacao="aberto"), ChamadoIntegracao(ativo_id=5, referencia="CH-2")])
    audit(db, None, "redefinir_mfa_servidor", "usuario", 10)


def _conta(id_: int, **k) -> dict[str, str]:
    with TestingSession() as db:
        db.add(Usuario(id=id_, nome=f"Pessoa {id_}", email=f"p{id_}@teste.com", senha_hash=hash_password("x" * 12), ativo=True,
                       **{"papel": "ti", "planta_id": 1, **k}))
        db.commit()
    return {"Authorization": f"Bearer {create_access_token(id_, k.get('papel', 'ti'))}"}


def _filtro(*itens, juntar="todas"):
    return {"juntar": juntar, "itens": [i if isinstance(i, dict) else dict(zip(("campo", "op", "valor"), i, strict=False)) for i in itens]}


def _def(assunto="ativos_ti", campos=("patrimonio",), **k):
    return {"assunto": assunto, "campos": list(campos), **k}


def _consultar(client, h, definicao, status=200, **k):
    r = client.post(f"{BASE}/consultar", json={"definicao": definicao, **k}, headers=h)
    assert r.status_code == status, r.text
    return r.json()


def _patrimonios(client, h, *itens, assunto="ativos_ti", juntar="todas"):
    corpo = _consultar(client, h, _def(assunto, filtro=_filtro(*itens, juntar=juntar), ordem=[{"campo": "patrimonio"}]))
    return [linha["v"][0] for linha in corpo["linhas"]]


def _exemplo(campo: dict, op: str):
    if op in {"vazio", "preenchido", "sim", "nao", "passou"}:
        return None
    if op in {"um_destes", "nenhum_destes"}:
        return [campo["opcoes"][0]["valor"]] if campo["opcoes"] else ["Dell"]
    if op == "entre":
        return ["2024-01-01", "2026-12-31"] if campo["tipo"] == "data" else [1, 50]
    if campo["tipo"] == "data":
        return {"periodo": "este_mes", "desde": "2024-01-01", "ate": "31/12/2026"}.get(op, {"n": 3, "unidade": "meses"})
    if campo["tipo"] == "programa":
        return {"nome": "Chrome", "versao": "120"}
    return 10 if campo["tipo"] == "numero" else "10"


def test_linhas_de_celular(client, auth_headers, parque):
    h = auth_headers
    campos = ("numero", "valor_mensal", "situacao", "patrimonio")
    corpo = _consultar(client, h, _def("linhas", campos))
    assert [linha["v"][0] for linha in corpo["linhas"]] == ["(11) 90000-0012", "(15) 3300-0001"]
    # O número é achado escrito de qualquer jeito.
    for op, valor in (("contem", "11900000012"), ("contem", "(11) 90000"), ("comeca", "11 9"), ("um_destes", ["(11) 90000-0012"])):
        achadas = _consultar(client, h, _def("linhas", campos, filtro=_filtro(("numero", op, valor))))
        assert [linha["v"][3] for linha in achadas["linhas"]] == ["SM-8"], (op, valor)
    assert _consultar(client, h, _def("linhas", campos, filtro=_filtro(("situacao", "um_destes", ["sem_uso"]))))["total"] == 1
    assert _patrimonios(client, h, ("linha", "contem", "0012"), assunto="smartphones") == ["SM-8"]


def test_ti_e_computadores_no_inventario_e_ti_no_perfil(client, auth_headers):
    assuntos = {a["chave"]: a for a in client.get(f"{BASE}/assuntos", headers=auth_headers).json()["assuntos"]}
    assert assuntos["ativos_ti"]["rotulo"] == "Computadores"
    rotulos = {(c["rotulo"], o["valor"]): o["rotulo"] for a in assuntos.values() for c in a["campos"] for o in c["opcoes"]}
    assert rotulos["Inventário", "ti"] == "Computadores"
    assert rotulos["Inventário", "impressora"] == "Impressoras"
    assert rotulos["Perfil", "ti"] == "TI"


@pytest.mark.parametrize("assunto", list(ASSUNTOS))
def test_todo_campo_vira_coluna_ordem_grupo_e_filtro(client, auth_headers, parque, assunto):
    corpo = client.get(f"{BASE}/assuntos", headers=auth_headers).json()
    dados = next(a for a in corpo["assuntos"] if a["chave"] == assunto)
    colunas = [c["chave"] for c in dados["campos"] if not c["so_filtro"]]
    todas = _consultar(client, auth_headers, _def(assunto, colunas[:40]))
    assert todas["total"] >= 1 and all(len(linha["v"]) == len(todas["colunas"]) for linha in todas["linhas"])
    for campo in dados["campos"]:
        if not campo["so_filtro"]:
            pedido = _def(assunto, [campo["chave"]], ordem=[{"campo": campo["chave"], "desc": True}])
            assert _consultar(client, auth_headers, pedido)["total"] == todas["total"]
        if campo["agrupavel"]:
            grupos = _consultar(client, auth_headers, _def(assunto, colunas[:2], agrupar=campo["chave"]))
            assert sum(g["total"] for g in grupos["grupos"]) == todas["total"], campo["chave"]
            assert [linha["g"] for linha in grupos["linhas"]].count(None) == 0
        for op in corpo["operadores"][campo["tipo"]]:
            filtro = _filtro((campo["chave"], op["valor"], _exemplo(campo, op["valor"])))
            r = client.post(f"{BASE}/contar", json={"assunto": assunto, "filtro": filtro}, headers=auth_headers)
            assert r.status_code == 200, (campo["chave"], op["valor"], r.text)
            assert r.json()["de"] == todas["total"] and len(r.json()["filtros"]) == 1


def test_filtros_de_lista_numero_e_texto(client, auth_headers, parque):
    h = auth_headers
    assert _patrimonios(client, h, ("status", "um_destes", ["estoque"])) == ["NB-3", "NB-4"]
    assert _patrimonios(client, h, ("departamento", "nenhum_destes", ["engenharia"])) == ["NB-3", "NB-4", "NB-5"]
    assert _patrimonios(client, h, ("modelo", "contem", "avancado")) == ["NB-1", "NB-2", "NB-3", "NB-4", "NB-5"]
    assert _patrimonios(client, h, ("ram_gb", "maximo", 16)) == ["NB-1", "NB-2", "NB-5"]
    assert _patrimonios(client, h, ("ram_gb", "entre", [16, 32])) == ["NB-1", "NB-3", "NB-5"]
    assert _patrimonios(client, h, ("valor", "vazio")) == ["NB-4"]


def test_filtros_de_data_acompanham_o_dia(client, auth_headers, parque):
    h = auth_headers
    noventa = {"n": 90, "unidade": "dias"}
    assert _patrimonios(client, h, ("data_garantia", "proximos", noventa)) == ["NB-1", "NB-5"]
    assert _patrimonios(client, h, ("data_garantia", "ate_proximos", noventa)) == ["NB-1", "NB-2", "NB-5"]
    assert _patrimonios(client, h, ("data_garantia", "passou")) == ["NB-2"]
    assert _patrimonios(client, h, ("data_garantia", "ha_mais_de", {"n": 4, "unidade": "dias"})) == ["NB-2"]
    assert _patrimonios(client, h, ("cadastrado_em", "periodo", "hoje")) == ["NB-1", "NB-2", "NB-3", "NB-4", "NB-5"]


@pytest.mark.parametrize(("op", "valor", "esperado"), [
    ("proximos", {"n": 1, "unidade": "meses"}, (date(2026, 1, 31), date(2026, 3, 1))),
    ("ultimos", {"n": 1, "unidade": "anos"}, (date(2025, 1, 31), date(2026, 2, 1))),
    ("periodo", "mes_passado", (date(2025, 12, 1), date(2026, 1, 1))),
    ("periodo", "esta_semana", (date(2026, 1, 26), date(2026, 2, 2))),
    ("periodo", "ano_passado", (date(2025, 1, 1), date(2026, 1, 1))),
    ("ate", "2026-01-10", (None, date(2026, 1, 11))),
])
def test_intervalo_das_datas_relativas(op, valor, esperado):
    assert relatorios_filtros.intervalo(op, valor, date(2026, 1, 31)) == esperado


def test_grupos_de_filtro_ou_e_nenhuma(client, auth_headers, parque):
    ou = _filtro(("data_garantia", "passou"), ("ram_gb", "minimo", 32), juntar="qualquer")
    assert _patrimonios(client, auth_headers, ("modelo", "contem", "Latitude"), ou) == ["NB-2", "NB-3"]
    nenhuma = _filtro(("status", "um_destes", ["estoque"]), ("ram_gb", "maximo", 8), juntar="nenhuma")
    assert _patrimonios(client, auth_headers, nenhuma) == ["NB-1", "NB-5"]
    # Campo vazio não some do resultado de "nenhuma destas".
    assert "NB-4" in _patrimonios(client, auth_headers, _filtro(("ram_gb", "minimo", 1), juntar="nenhuma"))
    corpo = _consultar(client, auth_headers, _def(filtro=_filtro(("status", "um_destes", ["em_uso"]), ou)))
    assert corpo["filtros"] == ["Status: Em uso", "Garantia: já passou ou Memória: no mínimo 32 GB"]
    assert (corpo["total"], corpo["de"]) == (1, 5)
    # Grupo sem condição não filtra nada.
    assert len(_patrimonios(client, auth_headers, _filtro(juntar="nenhuma"))) == 5


def test_programa_instalado_e_versao_comparam_numeros(client, auth_headers, parque):
    h = auth_headers
    assert _patrimonios(client, h, ("programa", "tem", {"nome": "chrome"})) == ["NB-1", "NB-2", "NB-3"]
    assert _patrimonios(client, h, ("programa", "tem_anterior", {"nome": "chrome", "versao": "122"})) == ["NB-1", "NB-3"]
    # NB-4 e NB-5 nunca mandaram a lista de programas: não dá para afirmar que não têm.
    assert _patrimonios(client, h, ("programa", "nao_tem", {"nome": "7-Zip"})) == ["NB-2", "NB-3"]
    corpo = _consultar(client, h, _def("programas", ["hostname", "versao"], filtro=_filtro(
        ("programa", "um_destes", ["google chrome"]), ("versao", "minima", "100")), ordem=[{"campo": "hostname"}]))
    assert [linha["v"] for linha in corpo["linhas"]] == [["PC2", "122.1"], ["PC3", "100.0"]]


def test_agrupa_com_subtotal_e_pagina(client, auth_headers, parque):
    pedido = _def(campos=["patrimonio", "valor"], agrupar="departamento", ordem=[{"campo": "valor", "desc": True}])
    corpo = _consultar(client, auth_headers, pedido)
    assert [(g["nome"], g["total"], g["somas"]["valor"]) for g in corpo["grupos"]].count(("Engenharia", 2, "R$ 3.000,00")) == 1
    assert corpo["totais"] == {"valor": "R$ 6.500,00"}
    vistos = [(corpo["grupos"][linha["g"]]["nome"], linha["v"][0]) for linha in corpo["linhas"]]
    assert vistos == [("Engenharia", "NB-2"), ("Engenharia", "NB-1"), ("Financeiro", "NB-3"), ("Sem departamento", "NB-5"), ("Sem departamento", "NB-4")]
    pagina = _consultar(client, auth_headers, pedido, inicio=1, limite=2)
    assert [linha["v"][0] for linha in pagina["linhas"]] == ["NB-1", "NB-3"] and pagina["proximo"] == 3
    # O subtotal é do grupo inteiro, não só do pedaço que está na página.
    assert next(g for g in pagina["grupos"] if g["nome"] == "Engenharia")["total"] == 2
    por_mes = _consultar(client, auth_headers, _def(agrupar="data_garantia"))
    assert "Sem data" in {g["nome"] for g in por_mes["grupos"]} and any(" de 20" in g["nome"] for g in por_mes["grupos"])


def test_toner_campos_da_empresa_e_pessoas(client, auth_headers, parque):
    corpo = _consultar(client, auth_headers, _def("impressoras", ["patrimonio", "toner_menor", "toner_ciano"], filtro=_filtro(("toner_preto", "maximo", 10))))
    assert [linha["v"] for linha in corpo["linhas"]] == [["IM-6", "5%", "50%"]]
    corpo = _consultar(client, auth_headers, _def(campos=["extra_1", "extra_2", "extra_3", "extra_4"], filtro=_filtro(
        ("extra_3", "sim"), ("extra_2", "igual", 7), ("extra_4", "passou"))))
    assert [linha["v"] for linha in corpo["linhas"]] == [["azul", "7", "Sim", _dias(-1).strftime("%d/%m/%Y")]]
    corpo = _consultar(client, auth_headers, _def("pessoas", ["nome", "computadores", "licencas"], filtro=_filtro(("nome", "contem", "ana"))))
    assert corpo["linhas"][0]["v"] == ["Ana Souza", "1", "1"], "mariana.souza não é ana.souza"


def _linhas(client, h, assunto, campos, *itens, **k):
    corpo = _consultar(client, h, _def(assunto, campos, filtro=_filtro(*itens), ordem=[{"campo": campos[0]}], **k))
    return [linha["v"] for linha in corpo["linhas"]]


def test_departamentos_e_salas_contam_cada_equipamento_uma_vez(client, auth_headers, parque):
    corpo = _consultar(client, auth_headers, _def("departamentos", ["departamento", "sala", "equipamentos", "em_uso", "ocupacao", "valor"],
                                                  filtro=_filtro(("planta", "um_destes", ["Matriz"])), ordem=[{"campo": "departamento"}, {"campo": "sala"}]))
    assert [linha["v"] for linha in corpo["linhas"]] == [
        ["Engenharia", "Engenharia", "2", "2", "100%", "R$ 3.000,00"], ["Financeiro", "Almoxarifado", "1", "0", "0%", "R$ 3.000,00"],
        ["Jurídico", "—", "0", "0", "—", "—"], ["—", "Sala vazia", "0", "0", "—", "—"], ["—", "—", "6", "5", "83%", "—"]]
    assert corpo["totais"]["equipamentos"] == "9"


def test_contagem_tem_os_mesmos_numeros_da_tela(client, auth_headers, parque):
    campos = ["nome", "esperados", "conferidos", "faltam", "fora_do_lugar", "sem_cadastro"]
    assert _linhas(client, auth_headers, "contagens", campos) == [["Almoxarifado de julho", "1", "1", "0", "1", "1"], ["Encerrada", "10", "8", "2", "0", "0"]]
    with TestingSession() as db:
        tela = conferencias.situacao(db, db.get(Contagem, 1), 1)
    assert (tela["esperados"], tela["conferidos"]) == (1, 1)


def test_consumiveis_iguais_ao_painel(client, auth_headers, parque):
    painel = {i["sku"]: i for i in client.get("/api/v1/produtos/painel", headers=auth_headers).json()["itens"]}
    campos = ["sku", "saldo", "status", "consumo", "dura", "comprar", "valor_estoque", "valor_compra"]
    cabo, toner = _linhas(client, auth_headers, "consumiveis", campos)
    assert toner == ["TN-1", "2", "Abaixo do mínimo", "2", "30 dias", "6", "R$ 200,00", "R$ 600,00"] and cabo[1:3] == ["0", "Zerado"]
    assert [painel["TN-1"][k] for k in ("saldo", "situacao", "consumo_mensal", "dias_restantes", "comprar", "valor_compra")] == [2, "abaixo", 2.0, 30, 6, 600.0]
    # O estoque é um só para a empresa, e quem está numa planta fica sabendo.
    corpo = _consultar(client, _conta(20), _def("consumiveis", ["sku"]))
    assert corpo["total"] == 2 and "empresa toda" in corpo["avisos"][0]


def test_prazos_atrasos_e_periodos(client, auth_headers, parque):
    h = auth_headers
    assert _linhas(client, h, "emprestimos", ["patrimonio", "pessoa", "status", "dias_atraso", "dias"]) == [
        ["NB-2", "Ana Souza", "Retirado", "5 dias", "20 dias"], ["NB-5", "Visitante", "Vistoriado", "—", "10 dias"]]
    assert _linhas(client, _conta(20), "emprestimos", ["patrimonio"]) == [["NB-2"], ["NB-5"]], "vale a planta do empréstimo"
    assert _linhas(client, h, "transferencias", ["patrimonio", "planta_origem", "planta_destino", "status", "dias"]) == [["NB-1", "Matriz", "Filial", "Em trânsito", "4 dias"]]
    assert _linhas(client, h, "contratos", ["numero", "valor_mensal", "vigente"], ("fim", "proximos", {"n": 60, "unidade": "dias"})) == [["C-1", "R$ 700,00", "Sim"]]
    paginas = _consultar(client, h, _def("paginas", ["patrimonio", "paginas"], agrupar="patrimonio", filtro=_filtro(("lido_em", "ultimos", {"n": 30, "unidade": "dias"}))))
    assert paginas["totais"] == {"paginas": "800"} and paginas["grupos"][0]["nome"] == "IM-6"
    assert _linhas(client, h, "atividades", ["titulo", "status", "responsaveis", "itens", "itens_feitos", "dias_atraso"]) == [
        ["Pronta", "Concluída", "—", "0", "0", "—"], ["Trocar cabos", "Atrasada", "Ana Souza", "2", "1", "2 dias"]]
    assert _linhas(client, h, "descarte", ["lote", "patrimonio", "motivo", "valor_contabil"]) == [["D-1", "NB-4", "Venda ou leilão", "R$ 250,00"]], "lote cancelado não conta"


def test_termos_mostram_a_situacao_da_ficha(client, auth_headers, parque):
    assert sorted(_linhas(client, auth_headers, "termos", ["patrimonio", "status"])) == [
        ["NB-1", "Link vencido"], ["NB-1", "Substituído"], ["NB-2", "Assinado"], ["NB-3", "Enviado"], ["NB-4", "Não enviado"]]


def test_movimentacoes_mostram_nomes_e_respeitam_a_planta(client, auth_headers, parque):
    campos = ["item", "tipo", "origem", "destino", "destinatario", "registrado_por"]
    assert _linhas(client, _conta(20), "movimentacoes", campos) == [["Latitude Avançado", "Atribuição", "Almoxarifado", "Engenharia", "Ana Souza", "Ana Souza"]]
    assert len(_linhas(client, auth_headers, "movimentacoes", campos)) == 5


def test_agentes_e_auditoria_so_para_administrador(client, auth_headers, parque):
    ti = _conta(20)
    for assunto in ("agentes", "auditoria"):
        assert _consultar(client, ti, _def(assunto, ["ip"]), status=403)
    assert _linhas(client, auth_headers, "agentes", ["computador", "status", "dias_sem_contato"], ("versao", "minima", "1.10")) == [["PC1", "Aprovado", "9 dias"]]
    assert _linhas(client, auth_headers, "auditoria", ["quem", "acao", "registro"], ("quem", "um_destes", ["Sistema"])) == [
        ["Sistema", "Redefiniu pelo servidor o MFA", "Usuário"]]


def test_chamados_seguem_a_planta(client, auth_headers, parque):
    assert _linhas(client, _conta(20), "chamados", ["referencia", "patrimonio"]) == [["CH-1", "NB-1"]]


def test_valores_existentes_para_escolher(client, auth_headers, parque):
    def pedir(**q):
        return client.get(f"{BASE}/valores", params=q, headers=auth_headers)
    assert pedir(assunto="ativos_ti", campo="departamento").json() == ["Engenharia", "Financeiro"]
    assert pedir(assunto="ativos_ti", campo="programa", busca="chro").json() == ["Google Chrome"]
    assert pedir(assunto="ativos_ti", campo="valor").status_code == 422


@pytest.mark.parametrize(("item", "trecho"), [
    (("status", "um_destes", ["voando"]), "valores da lista"), (("ram_gb", "minimo", "muito"), "não é um número"),
    (("ram_gb", "contem", "8"), "não serve"), (("data_garantia", "ate", "ontem"), "não é uma data"), (("senha_hash", "contem", "a"), "não existe"),
    (("programa", "tem", "x"), "Informe um valor"), (("data_garantia", "proximos", {"n": 10**9}), "grande demais"),
])
def test_filtro_errado_explica_o_problema(client, auth_headers, parque, item, trecho):
    r = client.post(f"{BASE}/contar", json={"assunto": "ativos_ti", "filtro": _filtro(item)}, headers=auth_headers)
    assert r.status_code == 422 and trecho in r.json()["detail"], r.text


def test_cada_conta_so_ve_o_que_ja_podia_ver(client, auth_headers, parque):
    h = _conta(20)
    assert _patrimonios(client, h) == ["NB-1", "NB-2", "NB-3", "NB-4"], "só a própria planta"
    assert client.get(f"{BASE}/valores", params={"assunto": "ativos_ti", "campo": "planta"}, headers=h).json() == ["Matriz"]
    campos = {a["chave"]: {c["chave"] for c in a["campos"]} for a in client.get(f"{BASE}/assuntos", headers=h).json()["assuntos"]}
    assert "login_rede" not in campos["pessoas"] and "valor" in campos["ativos_ti"]

    sem = _conta(21, permissoes={"modulos": ["relatorios", "ativos"], "inventarios": ["ti"]})
    assert {a["chave"] for a in client.get(f"{BASE}/assuntos", headers=sem).json()["assuntos"]} == {
        "ativos_ti", "pessoas", "departamentos", "termos", "chamados"}
    corpo = _consultar(client, sem, _def(campos=["patrimonio", "valor"], ordem=[{"campo": "valor"}]))
    assert [c["chave"] for c in corpo["colunas"]] == ["patrimonio"] and "Valor" in corpo["avisos"][0]
    # Filtrar por um dado escondido revelaria o dado.
    _consultar(client, sem, _def(filtro=_filtro(("valor", "minimo", 2000))), status=403)
    _consultar(client, sem, _def(filtro=_filtro(("programa", "tem", {"nome": "Chrome"}))), status=403)
    _consultar(client, sem, _def("impressoras"), status=403)
    assert client.get(f"{BASE}/valores", params={"assunto": "ativos_ti", "campo": "contrato"}, headers=sem).status_code == 422
    fora = _conta(22, permissoes={"modulos": ["ativos"]})
    assert client.get(f"{BASE}/assuntos", headers=fora).status_code == 403


def test_segredos_nao_estao_no_catalogo(client, auth_headers, parque):
    texto = client.get(f"{BASE}/assuntos", headers=auth_headers).text.lower()
    for proibido in ("chave_", "senha", "token", "segredo", "recuperacao", "hash"):
        assert proibido not in texto


def test_exporta_nos_tres_formatos(client, auth_headers, parque):
    import pypdfium2 as pdfium

    definicao = _def(campos=["patrimonio", "status", "ram_gb", "data_garantia", "valor"], agrupar="departamento", filtro=_filtro(("ram_gb", "preenchido")))

    def baixar(formato, **k):
        r = client.post(f"{BASE}/arquivo", json={"definicao": definicao, "formato": formato, "titulo": "Parque & garantias", **k}, headers=auth_headers)
        assert r.status_code == 200, r.text
        return r.content

    linhas = baixar("csv").decode("utf-8-sig").splitlines()
    assert linhas[0] == "Patrimônio;Status;Memória;Garantia;Valor" and len(linhas) == 5
    assert f"NB-1;Em uso;16;{_dias(30):%d/%m/%Y};1000" in linhas
    with zipfile.ZipFile(io.BytesIO(baixar("xlsx"))) as z:
        planilha = z.read("xl/worksheets/sheet1.xml").decode()
    assert '<autoFilter ref="A1:E5"/>' in planilha and 's="2"><v>' in planilha
    doc = pdfium.PdfDocument(baixar("pdf"))
    texto = doc[0].get_textpage().get_text_range()
    for trecho in ("Parque & garantias", "Engenharia", "R$ 3.000,00", "Total: 4 ativos", "Memória: preenchido"):
        assert trecho in texto, trecho
    assert len(doc) == 1
    separado = pdfium.PdfDocument(baixar("pdf", quebrar=True, filtros=False, assinatura=True, folha="paisagem"))
    assert len(separado) == 3 and separado[0].get_width() > separado[0].get_height()


def test_relatorio_grande_demais_para_o_formato_e_recusado(client, auth_headers, parque, monkeypatch):
    from app.services import relatorios_montador
    monkeypatch.setitem(relatorios_montador.LIMITE_EXPORTACAO, "pdf", 3)
    r = client.post(f"{BASE}/arquivo", json={"definicao": _def(), "formato": "pdf", "titulo": "x"}, headers=auth_headers)
    assert r.status_code == 422 and "5 linhas" in r.json()["detail"]


def test_csv_nao_executa_formula(client, auth_headers, parque):
    with TestingSession() as db:
        db.get(Ativo, 1).modelo = "=HYPERLINK(1)"
        db.commit()
    r = client.post(f"{BASE}/arquivo", json={"definicao": _def(campos=["modelo"]), "formato": "csv", "titulo": "x"}, headers=auth_headers)
    assert "\n'=HYPERLINK(1)" in r.text


def test_salvar_compartilhar_e_excluir_relatorio(client, auth_headers, parque):
    dona, colega, filial = _conta(20), _conta(21), _conta(22, planta_id=2)

    def lista(h):
        return client.get(f"{BASE}/assuntos", headers=h).json()["relatorios"]

    corpo = {"nome": " Para  trocar ", "definicao": _def(filtro=_filtro(("data_garantia", "proximos", {"n": 90, "unidade": "dias"})))}
    r = client.post(f"{BASE}/relatorios", json=corpo, headers=dona)
    assert r.status_code == 201, r.text
    salvo = r.json()
    assert salvo["nome"] == "Para trocar" and lista(dona)[0]["definicao"]["filtro"] == {**corpo["definicao"]["filtro"]}
    assert lista(colega) == []
    r = client.put(f"{BASE}/relatorios/{salvo['id']}", json={**corpo, "compartilhado": True}, headers=dona)
    assert r.status_code == 200, r.text
    assert (lista(colega)[0]["meu"], lista(colega)[0]["dono"], lista(filial)) == (False, "Pessoa 20", [])
    # Colega usa, mas não muda nem exclui. O administrador pode excluir o compartilhado.
    assert client.put(f"{BASE}/relatorios/{salvo['id']}", json=corpo, headers=colega).status_code == 404
    assert client.delete(f"{BASE}/relatorios/{salvo['id']}", headers=colega).status_code == 404
    assert client.delete(f"{BASE}/relatorios/{salvo['id']}", headers=auth_headers).status_code == 204
    assert lista(dona) == []
    # Relatório inválido não é salvo, e a tela antiga não mistura os dois tipos.
    assert client.post(f"{BASE}/relatorios", json={"nome": "x", "definicao": _def("nada")}, headers=dona).status_code == 404
    client.post(f"{BASE}/relatorios", json=corpo, headers=dona)
    assert client.get("/api/v1/relatorios/catalogo", headers=dona).json()["salvos"] == []


def test_conteudo_estranho_nao_derruba_a_lista(client, auth_headers, parque):
    with TestingSession() as db:
        db.add(FiltroSalvo(usuario_id=1, nome="x", tipo="relatorio", filtros={"relatorio": "montador", "definicao": "x", "compartilhado": True}))
        db.commit()
    assert client.get(f"{BASE}/assuntos", headers=auth_headers).json()["relatorios"] == []


def test_filtro_salvo_padrao_unico_por_assunto(client, auth_headers, parque):
    h = _conta(20)

    def salvar(nome, assunto="ativos_ti", campo="patrimonio", **k):
        r = client.post(f"{BASE}/filtros", headers=h, json={"nome": nome, "assunto": assunto, "filtro": _filtro((campo, "preenchido")), **k})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    a, b, c = salvar("A", padrao=True), salvar("B", padrao=True, compartilhado=True), salvar("C", "impressoras", padrao=True)
    padroes = {f["id"]: f["padrao"] for f in client.get(f"{BASE}/assuntos", headers=h).json()["filtros"]}
    assert padroes == {a: False, b: True, c: True}
    assert client.patch(f"{BASE}/filtros/{a}", json={"padrao": True, "nome": "A1"}, headers=h).json()["nome"] == "A1"
    # O padrão de um não vira o padrão de quem recebeu o filtro.
    assert [(f["nome"], f["padrao"], f["meu"]) for f in client.get(f"{BASE}/assuntos", headers=_conta(21)).json()["filtros"]] == [("B", False, False)]
    assert client.post(f"{BASE}/filtros", json={"nome": "v", "assunto": "ativos_ti", "filtro": _filtro()}, headers=h).status_code == 422
    assert client.delete(f"{BASE}/filtros/{a}", headers=h).status_code == 204
    # A lista genérica de filtros, usada por outras telas, não mostra os do montador.
    assert client.get("/api/v1/relatorios/filtros", headers=h).json() == []


def test_agendamento_envia_o_relatorio_montado(client, auth_headers, parque, monkeypatch):
    corpo = {"nome": "Garantias", "definicao": _def(campos=["patrimonio", "data_garantia"], filtro=_filtro(("data_garantia", "passou")))}
    salvo = client.post(f"{BASE}/relatorios", json=corpo, headers=auth_headers).json()
    r = client.put(f"/api/v1/relatorios/salvos/{salvo['id']}/agenda", headers=auth_headers, json={"dias": [0], "hora": "08:00", "emails": ["ana@empresa.example"]})
    assert r.status_code == 200, r.text
    # Salvar de novo não apaga a agenda.
    assert client.put(f"{BASE}/relatorios/{salvo['id']}", json=corpo, headers=auth_headers).json()["agenda"]["resumo"] == "toda segunda, 08:00"
    enviados = []
    monkeypatch.setattr("app.services.email_service.pronto", lambda db: (True, ""))
    monkeypatch.setattr("app.services.email_service.enviar", lambda db, para, assunto, texto, html=None: enviados.append((assunto, html)))
    monkeypatch.setattr(relatorios_agendados, "LINHAS_NO_EMAIL", 1)
    with TestingSession() as db:
        assert relatorios_agendados.despachar(db, datetime(2026, 12, 14, 9, 0).astimezone()) == 1
        assert db.get(FiltroSalvo, salvo["id"]).filtros["agenda"]["ultimo_erro"] is None
    assert enviados[0][0] == "Relatório: Garantias" and "NB-2" in enviados[0][1] and "Garantia: já passou" in enviados[0][1]
