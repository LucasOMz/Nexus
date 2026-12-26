"""Perguntas reais ao assistente, do pedido do modelo ao número do banco."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.config import settings
from app.core.permissoes import MODULOS
from app.core.rate_limit import SlidingWindowLimiter
from app.core.security import create_access_token
from app.models import (
    Ativo,
    AtivoImpressora,
    AtivoTI,
    Contrato,
    Departamento,
    Emprestimo,
    Fornecedor,
    LeituraContador,
    Manutencao,
    Movimentacao,
    Planta,
    Produto,
    Software,
    SoftwareInstalado,
    Usuario,
)
from app.models.impressora import EstadoMonitorImpressora
from app.models.smartphone import LinhaMovel
from app.models.software import Licenca
from app.models.usuario_ativo import UsuarioDoAtivo
from app.routers import ia
from app.services.filtros_ia import (
    escolher_opcao,
    ler_data,
    ler_numero,
    limpar_versao,
    versao_atende,
)
from app.services.registros_ia import (
    ASSUNTOS,
    ConsultaRegistros,
    consultar_registros,
    descrever_catalogo,
)
from tests.conftest import TestingSession

AGORA = datetime.now(timezone.utc)
TUDO = frozenset([*MODULOS, "admin"])
PC = {"campo": "tipo_equipamento", "operador": "igual", "valor": "computador"}
IMPRESSORA = {"campo": "tipo_equipamento", "operador": "igual", "valor": "impressora"}


def _toner(indice, nome, percentual):
    return {"indice": indice, "descricao": nome, "tipo": 3, "percentual": percentual, "observado_em": AGORA.isoformat()}


def popular(db):
    db.add(Planta(id=2, nome="Unidade Tatuí", sigla="UTU", cidade="Tatuí"))
    db.add(Usuario(id=2, nome="Leitor", email="leitor@teste.com", senha_hash="x", papel="leitor", planta_id=1,
                   permissoes={"inventarios": ["ti", "impressora"], "modulos": ["ativos"]}))
    db.flush()
    db.add_all([
        Departamento(id=1, nome="Tecnologia da Informação", planta_id=1), Departamento(id=2, nome="Financeiro", planta_id=2),
        Fornecedor(id=1, nome="Oficina Técnica Ltda", planta_id=1), Software(id=1, nome="Jogo Proibido", proibido=True, planta_id=None),
    ])
    db.flush()
    db.add(Contrato(id=1, numero="LOC-1", tipo="locacao", planta_id=1, inicio=date(2024, 1, 1), fim=date.today() + timedelta(days=20), valor_mensal=1500))
    db.flush()
    for i, planta, host, ram, valor in ((1, 1, "PC-1", 8, 3000), (2, 1, "PC-2", 16, 5000), (3, 2, "PC-3", 32, 7000)):
        db.add(Ativo(id=i, planta_id=planta, departamento_id=planta, dominio="ti", numero_serie=f"S{i}", patrimonio=f"P{i}",
                     marca="Dell Inc.", modelo="Latitude 5420", valor=valor, status="em_uso", data_aquisicao=date(2020 + i, 5, 1)))
        db.flush()
        db.add(AtivoTI(ativo_id=i, hostname=host, ram_gb=ram, so="Microsoft Windows 11 Pro", ip=f"10.0.0.{i}"))
    for i, planta, niveis in (
        (11, 2, [_toner("1", "Black Toner", 7), _toner("2", "Cyan Toner", 80)]), (12, 2, [_toner("1", "Black Toner", 45)]),
        (13, 1, [_toner("1", "Black Toner", 3)]), (14, 2, []),
        # Fusor gasto não é toner acabando.
        (15, 2, [_toner("1", "Black Toner", 90), {"indice": "9", "descricao": "Fuser Kit", "tipo": 15, "percentual": 2}]),
    ):
        db.add(Ativo(id=i, planta_id=planta, dominio="impressora", numero_serie=f"I{i}", patrimonio=f"IMP{i}", modelo="LaserJet", status="em_uso"))
        db.flush()
        db.add(AtivoImpressora(ativo_id=i, contador_paginas=i * 100, colorida=i == 11))
        db.add(EstadoMonitorImpressora(ativo_id=i, comunicacao="online", suprimentos=niveis, sucesso_em=AGORA))
    for ativo, nome, versao in (
        (1, "Google Chrome", "120.0.6099.130"), (2, "Google Chrome", "120.0.6099.71"), (3, "Google Chrome", "121.0.1"),
        (1, "Microsoft Office LTSC Professional Plus 2021 - pt-br", "16.0.14332"), (2, "Java 8 Update 401", "8.0.4010"),
        (3, "Java 18", "18.0.2"), (1, "7-Zip 23.01 (x64)", "23.01"),
    ):
        db.add(SoftwareInstalado(ativo_id=ativo, nome=nome, versao=versao))
    db.add(SoftwareInstalado(ativo_id=2, nome="Joguinho", versao="1", software_id=1))
    db.add_all([
        Manutencao(id=1, ativo_id=1, status="aberta", descricao="Tela", fornecedor_id=1, custo=200, data_abertura=AGORA - timedelta(days=40)),
        Manutencao(id=2, ativo_id=3, status="concluida", custo=350, data_abertura=AGORA - timedelta(days=5), data_conclusao=AGORA),
        Emprestimo(id=1, ativo_id=1, planta_id=1, situacao="retirado", retirado_por_nome="José da Silva", devolucao_prevista=AGORA - timedelta(days=2)),
        LeituraContador(ativo_id=11, contador=1000, data_leitura=AGORA - timedelta(days=20)),
        LeituraContador(ativo_id=11, contador=1250, data_leitura=AGORA - timedelta(days=10)),
        LeituraContador(ativo_id=11, contador=1400, data_leitura=AGORA - timedelta(days=1)),
        Licenca(id=1, software_id=1, tipo="assinatura", seats=5, planta_id=1, chave_impressao="SEGR", validade=date.today() + timedelta(days=10)),
        Produto(id=1, sku="TON-1", nome="Toner preto", dominio="impressora", estoque_minimo=5, preco_unitario=100),
        UsuarioDoAtivo(ativo_id=1, nome="maria.souza", primeira_vez=AGORA, ultimo_login=AGORA),
    ])
    db.flush()
    db.add_all([Movimentacao(produto_id=1, tipo="entrada", quantidade=10), Movimentacao(produto_id=1, tipo="saida", quantidade=7)])
    db.commit()


@pytest.fixture
def parque(client, monkeypatch):
    monkeypatch.setattr(settings, "nexus_ollama_url", "http://ollama:11434")
    monkeypatch.setattr(ia, "_limite_chat", SlidingWindowLimiter(100, 60))
    with TestingSession() as db:
        popular(db)


@pytest.fixture
def perguntar(client, auth_headers, parque, monkeypatch):
    def _perguntar(pergunta, ferramenta, argumentos, headers=None):
        monkeypatch.setattr(ia, "_perguntar", lambda *a, **k: {"tool_calls": [
            {"function": {"name": ferramenta, "arguments": argumentos}}]})
        resposta = client.post("/api/v1/ia/chat", headers=headers or auth_headers, json={"pergunta": pergunta})
        assert resposta.status_code == 200, resposta.text
        return resposta.json()
    return _perguntar


@pytest.mark.parametrize("software, total", [
    ({"nome": "Chrome", "versao": "120"}, 2),
    ({"nome": "chrome", "versao": "120.x"}, 2),
    ({"nome": "Chrome", "versao": 120}, 2),
    ({"nome": "Chrome 120"}, 2),
    ({"nome": "Chrome", "versao": "120.0.6099.130"}, 1),
    ({"nome": "Chrome", "versao": "12"}, 0),
    ({"nome": "Google Chrome", "versao": "120", "comparacao_versao": "igual"}, 2),
    ({"nome": "Chrome", "versao": "121", "comparacao_versao": "anterior_a"}, 2),
    ({"nome": "Chrome", "versao": "121", "comparacao_versao": "a_partir_de"}, 1),
    ({"nome": "Office 2021"}, 1),
    ({"nome": "Microsoft Office Professional 2021"}, 1),
    ({"nome": "Java 8"}, 1),
    ({"nome": "Chrome", "versao": "120", "situacao": "ausente"}, 1),
])
def test_quantos_computadores_com_programa_na_versao(perguntar, software, total):
    dados = perguntar("quantos computadores tenho com esse software nessa versão instalado em meu ambiente",
                      "consultar_inventario", {"operacao": "contar", "filtros": [PC], "softwares": [software]})
    assert dados["resultados"][0]["total"] == total, dados


def test_zero_explica_o_que_existe_no_banco(perguntar):
    dados = perguntar("quantos pcs com chrome 119?", "consultar_inventario",
                      {"operacao": "contar", "softwares": [{"nome": "Chrome", "versao": "119"}]})
    assert dados["resposta"].startswith("Encontrei 0 equipamentos.")
    assert "Google Chrome 121.0.1 (1)" in dados["resposta"]
    dados = perguntar("quantos com 7zip?", "consultar_inventario", {"operacao": "contar", "softwares": [{"nome": "7zip"}]})
    assert "Parecidos: 7-Zip 23.01" in dados["resposta"]


def test_impressoras_de_tatui_com_toner_abaixo_de_dez_por_cento(perguntar, client, auth_headers):
    pergunta = "em tatui quantas impressoras com menos de 10% em algum tonner"
    # Mesmo que o modelo esqueça a planta e o tipo, a pergunta cita os dois.
    for filtros in ([IMPRESSORA, {"campo": "planta", "operador": "igual", "valor": "tatui"}], []):
        dados = perguntar(pergunta, "consultar_inventario", {
            "operacao": "contar", "filtros": filtros, "suprimentos": [{"tipo": "toner", "operador": "menor_que", "percentual": "10%"}]})
        resultado = dados["resultados"][0]
        assert resultado["total"] == 1 and dados["resposta"] == "Encontrei 1 equipamento."
        assert "Toner abaixo de 10%" in resultado["criterios"]
        assert "sem esse nível lido" in resultado["observacoes"][0]
        achada = resultado["amostra_equipamentos"]["equipamentos"][0]
        assert achada["patrimonio"] == "IMP11"
        assert [(s["nome"], s["percentual"]) for s in achada["suprimentos"]] == [("Black Toner", 7)]
    csv = client.get(f"/api/v1/ia/mensagens/{dados['id']}/exportacao", headers=auth_headers).json()
    assert csv["resultados"][0]["equipamentos_exibidos"][0]["patrimonio"] == "IMP11"

    ciano = perguntar(pergunta, "consultar_inventario", {
        "operacao": "contar", "suprimentos": [{"cor": "ciano", "percentual": 90}]})
    assert ciano["resultados"][0]["total"] == 1


@pytest.mark.parametrize("argumentos, total", [
    ({"filtros": [PC, {"campo": "ram_gb", "operador": "menor_que", "valor": 16}]}, 1),
    ({"filtros": [PC, {"campo": "ram_gb", "operador": "no_minimo", "valor": "16 GB"}]}, 2),
    ({"filtros": [{"campo": "status", "operador": "igual", "valor": "em uso"}]}, 8),
    ({"filtros": [{"campo": "status", "operador": "diferente", "valor": "em uso"}]}, 0),
    ({"filtros": [{"campo": "marca", "operador": "igual", "valor": "dell"}]}, 3),
    ({"filtros": [{"campo": "so", "operador": "igual", "valor": "Windows 11"}], "agrupar_por": None}, 3),
    ({"filtros": [{"campo": "departamento", "operador": "igual", "valor": "TI"}]}, 2),
    ({"filtros": [{"campo": "colorida", "operador": "igual", "valor": True}]}, 1),
    ({"filtros": [{"campo": "data_aquisicao", "operador": "no_minimo", "valor": "01/01/2022"}]}, 2),
    ({"filtros": [{"campo": "ip", "operador": "igual", "valor": "10.0.0.2"}]}, 1),
    ({"filtros": [PC, {"campo": "valor", "operador": "maior_que", "valor": "R$ 4.000,00"}]}, 2),
    ({"filtros": [{"campo": "comunicacao", "operador": "igual", "valor": "online"}]}, 5),
])
def test_filtros_como_a_pessoa_fala(perguntar, argumentos, total):
    dados = perguntar("contagem", "consultar_inventario", {"operacao": "contar", **argumentos})
    assert dados["resultados"][0]["total"] == total, dados


def test_calculos_e_ranking_de_equipamentos(perguntar):
    dados = perguntar("média de ram", "consultar_inventario", {
        "operacao": "media", "medida": "ram_gb", "filtros": [PC], "agrupar_por": ["planta"]})
    assert dados["resposta"] == "Média de Memória RAM: 18,67 GB, em 3 equipamentos."
    assert [g["valor"] for g in dados["resultados"][0]["grupos"]] == [32, 12]
    dados = perguntar("qual impressora imprimiu mais", "consultar_inventario", {
        "operacao": "listar", "filtros": [IMPRESSORA], "ordenar_por": "contador_paginas", "limite": 1, "atributos": ["contador_paginas"]})
    assert dados["resultados"][0]["equipamentos"][0]["contador_paginas"] == "1.500"
    dados = perguntar("percentual com toner baixo", "consultar_inventario", {
        "operacao": "percentual", "filtros": [IMPRESSORA], "suprimentos_numerador": [{"percentual": 10}]})
    assert dados["resposta"] == "40% dos equipamentos: 2 de 5."


@pytest.mark.parametrize("argumentos, trecho", [
    ({"assunto": "softwares_instalados", "filtros": [{"campo": "programa", "operador": "contém", "valor": "chrome"}],
      "agrupar_por": ["versao"]}, "3 equipamentos"),
    ({"assunto": "softwares_instalados", "operacao": "contar", "filtros": [{"campo": "proibido", "valor": "sim"}]}, "1 equipamento."),
    ({"assunto": "niveis_toner", "filtros": [{"campo": "percentual", "operador": "menor_que", "valor": "10"},
                                             {"campo": "tipo_suprimento", "valor": "toner"}]}, "2 suprimentos"),
    ({"assunto": "niveis_toner", "filtros": [{"campo": "planta", "valor": "Tatui"}, {"campo": "cor", "valor": "preto"}]}, "3 suprimentos"),
    ({"assunto": "manutencoes", "operacao": "contar", "filtros": [{"campo": "status", "valor": "abertas"}, {"campo": "dias", "operador": "maior_que", "valor": "30"}]}, "1 registro"),
    ({"assunto": "manutencoes", "operacao": "somar", "medida": "custo", "agrupar_por": ["fornecedor"]}, "Soma de Custo (R$): 550."),
    ({"assunto": "manutencoes", "operacao": "contar", "filtros": [{"campo": "fornecedor", "valor": "oficina tecnica"}]}, "1 registro"),
    ({"assunto": "emprestimos", "filtros": [{"campo": "atrasado", "valor": "sim"}, {"campo": "pessoa", "operador": "contém", "valor": "jose"}]}, "1 registro"),
    ({"assunto": "contratos", "operacao": "somar", "medida": "valor_mensal", "filtros": [{"campo": "vigente", "valor": "sim"}]}, "1.500"),
    ({"assunto": "licencas", "filtros": [{"campo": "livres", "operador": "maior_que", "valor": "0"}]}, "1 registro"),
    ({"assunto": "leituras_contador", "operacao": "somar", "medida": "paginas_impressas"}, "400"),
    ({"assunto": "leituras_contador", "operacao": "somar", "medida": "paginas_impressas",
      "filtros": [{"campo": "lido_em", "operador": "desde", "valor": (AGORA - timedelta(days=5)).date().isoformat()}]}, "150"),
    ({"assunto": "consumiveis", "filtros": [{"campo": "abaixo_do_minimo", "valor": "sim"}]}, "1 registro"),
    ({"assunto": "pessoas_dos_equipamentos", "filtros": [{"campo": "pessoa", "operador": "contém", "valor": "maria"}]}, "1 registro"),
    ({"assunto": "departamentos", "ordenar_por": "equipamentos"}, "2 departamentos"),
    ({"assunto": "usuarios", "operacao": "contar", "agrupar_por": ["perfil"]}, "2 usuários"),
])
def test_perguntas_sobre_os_demais_registros(perguntar, argumentos, trecho):
    dados = perguntar("pergunta", "consultar_registros", argumentos)
    assert trecho in dados["resposta"], dados
    assert "SEGR" not in str(dados)


@pytest.mark.parametrize("nome", list(ASSUNTOS))
def test_todos_os_campos_de_cada_assunto_funcionam(parque, nome):
    """Lista, agrupa e filtra por cada campo, com e sem planta."""
    exemplo = {"numero": "1", "data": "2026-01-01", "sim_nao": "sim", "texto": "a"}
    with TestingSession() as db:
        conferir_assunto(db, nome, exemplo)


def conferir_assunto(db, nome, exemplo):
    for planta in (None, 1):
        for campo, dados in ASSUNTOS[nome].campos.items():
            valor = dados.opcoes[0] if dados.opcoes else "Matriz" if campo.startswith("planta") else exemplo[dados.tipo]
            pedidos = [{"operacao": "listar", "ordenar_por": campo, "filtros": [{"campo": campo, "operador": "preenchido"}]},
                       {"operacao": "contar", "agrupar_por": [campo], "filtros": [{"campo": campo, "operador": "igual", "valor": valor}]},
                       {"operacao": "contar_distintos", "medida": campo}]
            if dados.tipo == "numero":
                pedidos.append({"operacao": "media", "medida": campo})
            for pedido in pedidos:
                consulta = ConsultaRegistros.model_validate({"assunto": nome, **pedido})
                assert consultar_registros(db, consulta, planta, ("ti", "impressora", "smartphone"), TUDO, 1)["tipo"] == "informacoes"


def test_modelo_recebe_o_erro_e_corrige_a_consulta(client, auth_headers, parque, monkeypatch):
    recebidas = []

    def modelo(cliente, destino, mensagens, prazo, *, modelo, ferramentas):
        recebidas.append(mensagens[-1]["content"])
        campo = "custo_total" if len(recebidas) == 1 else "custo"
        # Alguns modelos escrevem a chamada no texto, com argumentos em string.
        return {"content": 'Vou consultar. {"name": "consultar_registros", "arguments": '
                           f'{{"assunto": "manutencoes", "operacao": "somar", "medida": "{campo}"}}}}'}
    monkeypatch.setattr(ia, "_perguntar", modelo)
    dados = client.post("/api/v1/ia/chat", headers=auth_headers, json={"pergunta": "quanto gastamos com manutenção?"}).json()
    assert dados["resposta"] == "Soma de Custo (R$): 550."
    assert "custo_total não existe" in recebidas[1] and "orcamento" in recebidas[1]


def test_numero_sem_consulta_ao_banco_nunca_e_exibido(client, auth_headers, parque, monkeypatch):
    monkeypatch.setattr(ia, "_perguntar", lambda *a, **k: {"content": "Você tem 42 computadores."})
    dados = client.post("/api/v1/ia/chat", headers=auth_headers, json={"pergunta": "Quantos computadores?"}).json()
    assert "42" not in dados["resposta"]
    monkeypatch.setattr(ia, "_perguntar", lambda *a, **k: {"content": "De qual planta você quer saber?"})
    dados = client.post("/api/v1/ia/chat", headers=auth_headers, json={"pergunta": "E lá?"}).json()
    assert dados["resposta"] == "De qual planta você quer saber?"


def test_permissoes_e_planta_valem_para_as_consultas_novas(perguntar):
    leitor = {"Authorization": f"Bearer {create_access_token(2, 'leitor')}"}
    recusas = [
        ("consultar_inventario", {"operacao": "contar", "suprimentos": [{"percentual": 10}]}, "monitor de impressoras"),
        ("consultar_inventario", {"operacao": "somar", "medida": "valor"}, "financeiro"),
        ("consultar_registros", {"assunto": "manutencoes"}, "não tem acesso a Manutenções"),
        ("consultar_registros", {"assunto": "usuarios"}, "não tem acesso a Usuários"),
        ("consultar_registros", {"assunto": "auditoria"}, "não tem acesso a Auditoria"),
    ]
    for ferramenta, argumentos, trecho in recusas:
        dados = perguntar("pergunta", ferramenta, argumentos, leitor)
        assert trecho in dados["resposta"]
        assert not dados["resultados"][0]["blocos"]
    dados = perguntar("quem usa", "consultar_registros", {"assunto": "plantas"}, leitor)
    assert "Tatuí" not in str(dados["resultados"])
    with TestingSession() as db:
        consulta = ConsultaRegistros(assunto="pessoas_dos_equipamentos")
        assert "não tem acesso" in consultar_registros(db, consulta, 1, ("ti",), TUDO, 1, reservados=False)["resumo"]
        # Sem o inventário de impressoras, nem os níveis aparecem.
        niveis = consultar_registros(db, ConsultaRegistros(assunto="niveis_toner"), None, ("ti",), TUDO, 1)
        assert niveis["blocos"] == []


def test_linhas_de_celular(perguntar):
    with TestingSession.begin() as db:
        db.add(Ativo(id=21, planta_id=1, dominio="smartphone", numero_serie="C1", patrimonio="SM-1", modelo="Galaxy", status="em_uso", ultimo_usuario="Ana Lima"))
        db.flush()
        db.add_all([LinhaMovel(numero="11900000012", operadora="Operadora A", valor_mensal=45, planta_id=1, ativo_id=21, desde=date(2026, 1, 5)),
                    LinhaMovel(numero="11900000033", operadora="Operadora B", valor_mensal=30, planta_id=2)])
    filtro = [{"campo": "numero", "operador": "igual", "valor": "11 90000-0012"}]
    dados = perguntar("com quem está a linha?", "consultar_registros", {"assunto": "linhas", "filtros": filtro})
    assert "Ana Lima" in str(dados["resultados"]) and "1 registro" in dados["resposta"], dados
    todas = perguntar("quais linhas temos?", "consultar_registros", {"assunto": "linhas"})["resultados"][0]["blocos"]
    assert [b["titulo"] for b in todas] == ["(11) 90000-0012", "(11) 90000-0033"], "cada linha uma vez, pelo número"
    dados = perguntar("quanto pagamos à toa?", "consultar_registros", {
        "assunto": "linhas", "operacao": "somar", "medida": "valor_mensal", "filtros": [{"campo": "situacao", "operador": "igual", "valor": "sem_uso"}]})
    assert "30" in dados["resposta"], dados
    # Esta conta só tem Computadores e Impressoras.
    leitor = {"Authorization": f"Bearer {create_access_token(2, 'leitor')}"}
    assert "não tem acesso a Linhas" in perguntar("linhas", "consultar_registros", {"assunto": "linhas"}, leitor)["resposta"]
    assert "- linhas:" in descrever_catalogo(TUDO) and "- linhas:" not in descrever_catalogo(TUDO, dominios=("ti",))


def test_catalogo_enviado_ao_modelo_segue_as_permissoes_e_nao_tem_segredos():
    completo = descrever_catalogo(TUDO)
    restrito = descrever_catalogo(frozenset({"ativos"}))
    assert "manutencoes" in completo and "manutencoes" not in restrito
    assert "usuarios:" in completo and "usuarios:" not in restrito
    for segredo in ("senha", "token", "chave", "segredo", "hash", "mfa_segredo"):
        assert segredo not in completo.lower()
    assert "$ref" not in str(ia._ESQUEMAS) and "$defs" not in str(ia._ESQUEMAS)


def test_leitura_tolerante_de_valores():
    assert [ler_numero(v) for v in ("10%", "16 GB", "1.500,50", "R$ 3000", "1 TB")] == [10, 16, 1500.5, 3000, 1024]
    assert ler_data("05/03/2026") == ler_data("2026-03-05T10:00:00") == date(2026, 3, 5)
    assert escolher_opcao("em manutenção", ("em_uso", "manutencao")) == ["manutencao"]
    assert escolher_opcao("abertas", ("aberta", "concluida")) == ["aberta"]
    assert limpar_versao("v120.x") == "120"
    assert versao_atende("9.10", "acima_de", "9.9") and not versao_atende("120.0.1", "acima_de", "120")
    with pytest.raises(ValueError):
        escolher_opcao("voando", ("em_uso",))


@pytest.mark.parametrize("pergunta, total", [
    ("quantos computadores tenho hoje no meu parque?", 3), ("Quantas impressoras temos?", 5),
    ("quantos equipamentos existem no total", 8), ("quantas impressoras tenho em tatui?", 4),
    ("quantos computadores tem na planta de Tatuí hoje?", 1), ("quantos notebooks tenho em tatui com windows?", None),
    ("quantos computadores tenho com chrome?", None), ("quantos computadores tenho em manutenção?", None),
])
def test_contagem_simples_responde_sem_esperar_o_modelo(client, auth_headers, parque, monkeypatch, pergunta, total):
    chamadas = []
    monkeypatch.setattr(ia, "_perguntar", lambda *a, **k: chamadas.append(1) or {"content": "Qual?"})
    dados = client.post("/api/v1/ia/chat", headers=auth_headers, json={"pergunta": pergunta}).json()
    if total is None:
        assert chamadas
    else:
        assert not chamadas and dados["resultados"][0]["total"] == total
