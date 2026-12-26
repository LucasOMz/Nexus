"""Layout dos relatórios em PDF: conteúdo, paginação e casos que quebravam o desenho."""
from __future__ import annotations

import time
from datetime import date, datetime
from decimal import Decimal

import pypdfium2 as pdfium

from app.services import pdf_relatorio


def _paginas(pdf: bytes) -> list[str]:
    doc = pdfium.PdfDocument(pdf)
    try:
        return [doc[i].get_textpage().get_text_range() for i in range(len(doc))]
    finally:
        doc.close()


def _dados(**extra) -> dict:
    return {
        "titulo": "Garantias a vencer", "total": 2, "unidade": "ativos", "fonte": "inventário de computadores", "planta": "todas",
        "composicao": None, "ranking": None, "destaques": [],
        "tabela": {"colunas": [{"chave": "p", "rotulo": "Patrimônio", "tipo": "texto", "forte": True},
                               {"chave": "s", "rotulo": "Status", "tipo": "texto", "forte": False},
                               {"chave": "d", "rotulo": "Dias restantes", "tipo": "numero", "forte": False}]},
        **extra,
    }


def test_lista_formata_valores_brutos():
    pdf = pdf_relatorio.de_lista(
        "Inventário", ["Patrimônio", "Status", "Garantia", "Abertura", "Valor", "Qtd"],
        [["NB-1", "em_uso", date(2027, 1, 12), datetime(2026, 5, 3, 14, 7), Decimal("4250.5"), 1500],
         ["NB-2", "manutencao", None, None, None, 2]],
        "Equipamentos de TI", empresa="Aurora & Filhos <SA>", autor="Ana Ribeiro")
    texto = _paginas(pdf)[0]
    for esperado in ("Em uso", "Manutenção", "12/01/2027", "03/05/2026 14:07", "R$ 4.250,50", "1.500", "—",
                     "Aurora & Filhos <SA>", "por Ana Ribeiro", "Página 1 de 1"):
        assert esperado in texto, esperado
    assert "em_uso" not in texto


def test_todas_as_linhas_saem_e_o_cabecalho_se_repete():
    linhas = [[f"NB-{n:05d}", "em_uso"] for n in range(300)]
    paginas = _paginas(pdf_relatorio.de_lista("Ativos", ["Patrimônio", "Status"], linhas))
    assert len(paginas) > 3
    tudo = "\n".join(paginas)
    assert all(tudo.count(linha[0]) == 1 for linha in linhas)
    for n, pagina in enumerate(paginas, start=1):
        assert "Patrimônio" in pagina
        assert f"Página {n} de {len(paginas)}" in pagina


def test_texto_longo_quebra_sem_derrubar_nem_sumir():
    serie = "X" * 180
    linhas = [["A1", serie, "observação longa " * 400, *["dado"] * 11]]
    headers = ["Patrimônio", "Nº de série", "Observações", *[f"Coluna {n}" for n in range(11)]]
    paginas = _paginas(pdf_relatorio.de_lista("Ativos", headers, linhas))
    assert len(paginas) == 1
    assert "…" in paginas[0], "o corte precisa ficar visível"


def test_catalogo_com_graficos_zerados_e_muitas_fatias():
    dados = _dados(
        composicao={"titulo": "Por categoria", "itens": [{"rotulo": f"Categoria {n}", "valor": 20 - n} for n in range(12)]},
        ranking={"titulo": "Custo", "moeda": True, "itens": [{"rotulo": "Fornecedor <A> & B", "valor": 0}]},
        destaques=[{"tom": "erro", "titulo": "6 <sem> garantia & uso", "texto": "renove"}])
    texto = _paginas(pdf_relatorio.do_catalogo(dados, [["NB-1", "Em uso", "-61"], ["NB-2", "Estoque", "20"]]))[0]
    for esperado in ("Todas as plantas", "Outros", "Fornecedor <A> & B", "R$ 0", "6 <sem> garantia & uso", "-61"):
        assert esperado in texto, esperado
    assert "Categoria 11" not in texto


def test_relatorio_vazio_avisa():
    assert "Nenhum registro encontrado" in _paginas(pdf_relatorio.do_catalogo(_dados(total=0), []))[0]
    assert "Nenhum registro encontrado" in _paginas(pdf_relatorio.de_lista("Ativos", ["Patrimônio"], []))[0]


def test_lista_grande_nao_demora():
    linhas = [[datetime(2026, 1, 1), "entrada", f"NB-{n}", "", 1, 2, 3, "troca de equipamento"] for n in range(5000)]
    inicio = time.monotonic()
    pdf_relatorio.de_lista("Movimentações", ["Data", "Tipo", "Ativo", "Produto", "Qtd", "Origem", "Destino", "Observações"], linhas)
    assert time.monotonic() - inicio < 30


def test_numeros_e_assinatura_reservam_espaco():
    """Sem altura, os números saíam impressos por cima do título."""
    for bloco in (pdf_relatorio.Numeros(400, [("64", "Ativos")]), pdf_relatorio.Assinatura(400)):
        assert bloco.wrap(400, 800)[1] > 40
