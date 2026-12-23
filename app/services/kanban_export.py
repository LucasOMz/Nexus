"""Exportação das atividades do Kanban para PDF e CSV.

## O que se exporta, e por quê

O Kanban serve para acompanhar o trabalho; o PDF serve para **prestar contas** —
é o que vai anexado num relatório mensal, o que o gestor assina. Por isso o
padrão é conservador: só o essencial, e o resto só se pedido.

## Filtros

* **período** — por `prazo` (quando vence) ou por `concluida_em` (quando saiu)
* **bucket** — uma coluna específica
* **situação** — concluídas, abertas ou todas

## Campos opcionais

Descrição, responsáveis, checklist, prazo e prioridade são opcionais porque
cada um aumenta a largura da linha. Um PDF com tudo vira ilegível; um PDF com
título e data cabe numa página por 40 atividades.
"""
from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from datetime import date, datetime

from app.services import pdf_relatorio
from app.services.pdf_relatorio import Coluna

# Colunas possíveis, na ordem em que aparecem. `True` = pedida pelo cliente.
CAMPOS = ("descricao", "responsaveis", "checklist", "prazo", "prioridade")


def aplicar_filtros(
    consulta,
    *,
    de: date | None = None,
    ate: date | None = None,
    bucket_id: int | None = None,
    status: str = "todas",
    por: str = "prazo",
):
    """Refina a consulta de atividades.

    ## Por que `por` importa

    "Atividades do mês" é ambíguo: pode ser o que **vence** no mês ou o que foi
    **concluído** no mês. As duas listas são diferentes, e escolher a errada
    produz um relatório que parece certo e está errado.
    """
    from app.models.kanban import Atividade

    if bucket_id is not None:
        consulta = consulta.filter(Atividade.bucket_id == bucket_id)

    coluna = Atividade.concluida_em if por == "conclusao" else Atividade.prazo

    if de is not None:
        consulta = consulta.filter(coluna >= de)
    if ate is not None:
        consulta = consulta.filter(coluna <= ate)

    if status == "concluidas":
        consulta = consulta.filter(Atividade.concluida_em.isnot(None))
    elif status == "abertas":
        consulta = consulta.filter(Atividade.concluida_em.is_(None))

    return consulta


def _fmt_data(valor) -> str:
    if not valor:
        return ""
    if isinstance(valor, (date, datetime)):
        return valor.strftime("%d/%m/%Y")
    return str(valor)[:10]


def _fmt_data_hora(valor) -> str:
    if not valor:
        return ""
    if isinstance(valor, datetime):
        return valor.strftime("%d/%m/%Y %H:%M")
    return str(valor)


def _rotulo_situacao(a) -> str:
    return "Concluída" if a.concluida_em else "Aberta"


def _responsaveis(a, nomes: dict[int, str]) -> str:
    """Nomes dos responsáveis, pelo mapa `usuario_id -> nome`.

    `AtividadeResponsavel` guarda só o id: não há relação ORM para `Usuario`,
    e carregar um a um seria uma consulta por atividade.
    """
    return ", ".join(
        nomes[r.usuario_id] for r in (a.responsaveis or []) if r.usuario_id in nomes
    )


def _itens(a) -> tuple[int, int]:
    itens = a.itens or []
    return sum(1 for i in itens if i.feito), len(itens)


# ---------------------------------------------------------------- CSV
def para_csv(
    atividades: Iterable, campos: set[str], nomes: dict[int, str] | None = None
) -> bytes:
    """Planilha para análise — separador `;` e BOM, para abrir no Excel em pt-BR."""
    nomes = nomes or {}
    buf = io.StringIO()
    escritor = csv.writer(buf, delimiter=";", lineterminator="\r\n")

    cabecalho = ["ID", "Título", "Coluna", "Situação"]
    if "prazo" in campos:
        cabecalho += ["Prazo", "Atrasada"]
    if "prioridade" in campos:
        cabecalho.append("Prioridade")
    if "responsaveis" in campos:
        cabecalho.append("Responsáveis")
    if "checklist" in campos:
        cabecalho.append("Checklist")
    if "descricao" in campos:
        cabecalho.append("Descrição")
    cabecalho.append("Concluída em")

    escritor.writerow(cabecalho)

    for a in atividades:
        linha = [a.id, a.titulo, a.bucket.nome if a.bucket else "", _rotulo_situacao(a)]

        if "prazo" in campos:
            # Mesma regra do quadro (`prazo` é data e hora; comparar com
            # `date.today()` dava TypeError e derrubava a exportação).
            linha += [_fmt_data(a.prazo), "sim" if a.atrasada else "não"]
        if "prioridade" in campos:
            linha.append(getattr(a.prioridade, "value", a.prioridade) or "")
        if "responsaveis" in campos:
            linha.append(_responsaveis(a, nomes))
        if "checklist" in campos:
            feito, total = _itens(a)
            linha.append(f"{feito}/{total}" if total else "")
        if "descricao" in campos:
            linha.append((a.descricao or "").replace("\n", " ").strip())

        linha.append(_fmt_data_hora(a.concluida_em))
        escritor.writerow(linha)

    # BOM: sem ele, o Excel em português abre "Concluída" como "ConcluÃ­da".
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


# ---------------------------------------------------------------- PDF
def para_pdf(
    atividades: Iterable,
    campos: set[str],
    *,
    titulo: str,
    periodo: str,
    filtros: str,
    nomes: dict[int, str] | None = None,
    empresa: str | None = None,
    autor: str | None = None,
) -> bytes:
    """Relatório no mesmo visual dos demais: contagem no subtítulo e a tabela."""
    nomes = nomes or {}
    itens = list(atividades)
    concluidas = sum(1 for a in itens if a.concluida_em)
    atrasadas = sum(1 for a in itens if a.atrasada)

    colunas = [Coluna("#"), Coluna("Título", forte=True), Coluna("Coluna"), Coluna("Situação", situacao=True)]
    opcionais = {"prazo": "Prazo", "prioridade": "Prioridade", "responsaveis": "Responsáveis",
                 "checklist": "Checklist", "descricao": "Descrição"}
    pedidos = [c for c in opcionais if c in campos]
    colunas += [Coluna(opcionais[c]) for c in pedidos]

    linhas = []
    for n, a in enumerate(itens, start=1):
        feito, total = _itens(a)
        extras = {
            "prazo": _fmt_data(a.prazo),
            "prioridade": str(getattr(a.prioridade, "value", a.prioridade) or "").capitalize(),
            "responsaveis": _responsaveis(a, nomes),
            "checklist": f"{feito}/{total}" if total else "",
            "descricao": (a.descricao or "")[:300],
        }
        situacao = "Atrasada" if a.atrasada else _rotulo_situacao(a)
        linhas.append([str(n), a.titulo or "—", a.bucket.nome if a.bucket else "—", situacao,
                       *(extras[c] or "—" for c in pedidos)])

    subtitulo = "  ·  ".join(p for p in (
        f"Período: {periodo}",
        f"Filtros: {filtros}" if filtros else "",
        f"{len(itens)} {'atividade' if len(itens) == 1 else 'atividades'}: {concluidas} concluídas, "
        f"{len(itens) - concluidas} abertas, {atrasadas} atrasadas",
    ) if p)
    return pdf_relatorio.gerar(titulo, subtitulo, colunas, linhas, empresa=empresa, autor=autor)
