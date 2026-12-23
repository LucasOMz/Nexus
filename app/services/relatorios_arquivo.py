"""O relatório montado em PDF, Excel, CSV ou no corpo do e-mail. Vale para lista, resumo e gráfico."""
from __future__ import annotations

import base64
import csv
import io
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.models.core import ConfiguracaoSistema
from app.services import pdf_relatorio, pdf_termo_entrega, xlsx_simples
from app.services import relatorios_catalogo as catalogo
from app.services import relatorios_montador as montador
from app.services import relatorios_resumo as resumo
from app.services.relatorios_montador import Acesso, Definicao, Eixo, Resumo

TIPOS = {"pdf": "application/pdf", "csv": "text/csv; charset=utf-8",
         "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


class Opcoes(BaseModel):
    """O que entra no PDF."""

    model_config = ConfigDict(extra="forbid")
    total: bool = True
    filtros: bool = True
    grafico: bool = True
    tabela: bool = True
    assinatura: bool = False
    folha: Literal["auto", "retrato", "paisagem"] = "auto"
    quebrar: bool = False


@dataclass
class Arquivo:
    conteudo: bytes
    linhas: int
    detalhes: dict = field(default_factory=dict)


def _seguro(valor: str) -> str:
    """Texto que começaria uma fórmula no Excel vira texto comum."""
    return "'" + valor if valor[:1] in ("=", "+", "@", "\t", "\r") or (valor[:1] == "-" and not valor[1:2].isdigit()) else valor


def _csv(cabecalho: Sequence[str], linhas: Iterable[Sequence[Any]]) -> bytes:
    """Número vai sem ponto de milhar e com vírgula; texto que parece fórmula é neutralizado."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow([_seguro(c) for c in cabecalho])
    for linha in linhas:
        w.writerow(["" if v is None else str(v).replace(".", ",") if isinstance(v, (int, float)) else _seguro(v) for v in linha])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def _empresa(db: Session) -> str | None:
    return db.query(ConfiguracaoSistema.empresa_nome).limit(1).scalar()


def _cabecalho_pdf(acesso: Acesso, a: montador.Assunto) -> dict:
    planta = montador.planta_do_relatorio(acesso, a)
    return {"subtitulo": f"{f'Planta {planta.nome}' if planta else 'Todas as plantas'}  ·  {a.rotulo}",
            "empresa": _empresa(acesso.db), "autor": acesso.user.nome}


def _folha(o: Opcoes) -> bool | None:
    return {"retrato": False, "paisagem": True}.get(o.folha)


# --- Lista --------------------------------------------------------------------

def _pdf_lista(r: dict, titulo: str, d: Definicao, o: Opcoes, acesso: Acesso, cortado: bool = False) -> bytes:
    campos, nomes, a = r["campos"], r["nomes"], r["assunto"]

    def somas(valores: dict) -> tuple[str, ...]:
        return tuple(montador.exibir(c, valores[n] or 0) if n in valores else "" for n, c in zip(nomes, campos, strict=True))

    linhas: list = []
    atual = object()
    for linha in r["linhas"]:
        if r["agrupar"] and linha.grupo != atual:
            atual = linha.grupo
            g = r["grupos"][atual]
            linhas.append(pdf_relatorio.Faixa(f"{g['nome']}  ·  {montador.numero_legivel(g['total'], 0)}", somas(g["somas"])))
        linhas.append([montador.exibir(c, v) for c, v in zip(campos, linha[1:], strict=False)])
    unidade = a.singular if r["total"] == 1 else a.plural
    quantos = montador.numero_legivel(r["total"], 0)
    if linhas and (o.total or r["totais"]):
        linhas.append(pdf_relatorio.Faixa(f"Total: {quantos} {unidade}", somas(r["totais"]), total=True))
    numeros = [(quantos, unidade[:1].upper() + unidade[1:])] if o.total else []
    if o.total:
        numeros += [(montador.exibir(c, r["totais"][n] or 0), c.rotulo) for n, c in zip(nomes, campos, strict=True) if n in r["totais"]]
    colunas = [pdf_relatorio.Coluna(c.rotulo, direita=c.tipo == "numero", forte=i == 0, situacao=n.startswith("status"))
               for i, (n, c) in enumerate(zip(nomes, campos, strict=True))]
    desenho = None
    if o.grafico and r["agrupar"] and linhas:
        # Um relatório agrupado já diz o que comparar: a primeira soma da tabela ou a quantidade.
        somado = next(iter(r["totais"]), None)
        pedido = Resumo(linhas=Eixo(campo=r["agrupar"]), calcular="soma" if somado else "contar", campo=somado)
        desenho = resumo.grafico(resumo.cruzar(acesso, d.model_copy(update={"resumo": pedido})))
    return pdf_relatorio.gerar(
        titulo, colunas=colunas, linhas=linhas, numeros=numeros, filtros=r["consulta"].frase() if o.filtros else "", deitada=_folha(o),
        quebrar_grupos=o.quebrar and bool(r["agrupar"]), assinatura=o.assinatura, grafico=desenho, cortado=cortado, **_cabecalho_pdf(acesso, a))


def _lista(acesso: Acesso, d: Definicao, formato: str, titulo: str, o: Opcoes) -> Arquivo:
    r = montador.para_arquivo(acesso, d, formato)
    campos = r["campos"]
    if formato == "pdf":
        conteudo = _pdf_lista(r, titulo, d, o, acesso)
    elif formato == "xlsx":
        conteudo = xlsx_simples.gerar(titulo, [c.rotulo for c in campos], (
            [montador.bruto(c, v) for c, v in zip(campos, linha[1:], strict=False)] for linha in r["linhas"]), filtro=True)
    else:
        def valor(campo, bruto):
            if campo.tipo == "numero":
                return montador.bruto(campo, bruto)
            texto = montador.exibir(campo, bruto)
            return None if texto == montador.VAZIO else texto
        conteudo = _csv([c.rotulo for c in campos], ([valor(c, v) for c, v in zip(campos, linha[1:], strict=False)] for linha in r["linhas"]))
    return Arquivo(conteudo, r["total"], {"campos": r["nomes"], "filtros": r["consulta"].descrever()})


# --- Resumo cruzado e gráfico -------------------------------------------------

def _tabela_do_resumo(x: resumo.Cruzado, valor) -> tuple[list[str], list[list], list]:
    """Cabeçalho, linhas e linha de total. ``valor`` diz como cada número sai."""
    n = range(len(x.colunas))
    # Sem colunas, o único número de cada linha é a própria medida.
    cabecalho = [x.campo_linhas.rotulo, *(c.nome for c in x.colunas), "Total" if x.colunas else x.medida]
    linhas = [[g.nome, *(valor(g.celulas.get(i)) for i in n), valor(g.total)] for g in x.linhas]
    return cabecalho, linhas, ["Total", *(valor(c.total) for c in x.colunas), valor(x.total)]


def _pdf_resumo(x: resumo.Cruzado, titulo: str, d: Definicao, o: Opcoes, acesso: Acesso) -> bytes:
    cabecalho, linhas, total = _tabela_do_resumo(x, x.texto)
    colunas = [pdf_relatorio.Coluna(c, direita=i > 0, forte=i in {0, len(cabecalho) - 1}, situacao=i == 0 and x.pedido.linhas.campo.startswith("status"))
               for i, c in enumerate(cabecalho)]
    # Um PDF só de tabela sem tabela ficaria em branco.
    com_grafico = o.grafico and bool(linhas)
    com_tabela = o.tabela or not com_grafico
    prontas = [*linhas, pdf_relatorio.Faixa("Total", ("", *total[1:]), total=True)] if linhas and com_tabela else []
    a, registros = x.assunto, x.total.registros
    unidade = a.singular if registros == 1 else a.plural
    numeros = [(montador.numero_legivel(registros, 0), unidade[:1].upper() + unidade[1:])] if o.total else []
    if o.total and x.campo_valor:
        numeros.append((x.texto(x.total), x.medida))
    return pdf_relatorio.gerar(
        titulo, colunas=colunas, linhas=prontas, numeros=numeros, filtros=x.consulta.frase() if o.filtros else "", deitada=_folha(o),
        assinatura=o.assinatura, grafico=resumo.grafico(x) if com_grafico else None, sem_tabela=not com_tabela, **_cabecalho_pdf(acesso, a))


def _resumo(acesso: Acesso, d: Definicao, formato: str, titulo: str, o: Opcoes) -> Arquivo:
    x = resumo.cruzar(acesso, d, max_linhas=resumo.MAX_LINHAS_PDF if formato == "pdf" else None)
    montador.conferir_tamanho(len(x.linhas), formato)
    if formato == "pdf":
        conteudo = _pdf_resumo(x, titulo, d, o, acesso)
    else:
        cabecalho, linhas, total = _tabela_do_resumo(x, x.numero)
        if formato == "xlsx":
            conteudo = xlsx_simples.gerar(titulo, cabecalho, [*linhas, total], filtro=False)
        else:
            conteudo = _csv(cabecalho, [*linhas, total])
    campos = [e.campo for e in (d.resumo.linhas, d.resumo.colunas) if e]
    return Arquivo(conteudo, x.total.registros, {"campos": campos, "filtros": x.consulta.descrever(), "visao": d.visao})


def gerar(acesso: Acesso, d: Definicao, formato: str, titulo: str, opcoes: Opcoes | None = None) -> Arquivo:
    monta = _lista if d.visao == "lista" else _resumo
    return montador.executar_seguro(monta, acesso, d, formato, titulo, opcoes or Opcoes())


# --- Prévia -------------------------------------------------------------------

# Mais do que cabe numa página: a primeira sai igual sem ler o relatório inteiro.
LINHAS_PREVIA = 80


def _previa(acesso: Acesso, d: Definicao, titulo: str, o: Opcoes) -> tuple[bytes, bool]:
    """O PDF que basta para a primeira página e se ele ficou sem o resto das linhas."""
    if d.visao == "lista":
        r = montador.montar(acesso, d, limite=LINHAS_PREVIA)
        montador.conferir_tamanho(r["total"], "pdf")
        cortado = r["total"] > LINHAS_PREVIA
        return _pdf_lista(r, titulo, d, o, acesso, cortado), cortado
    return _pdf_resumo(resumo.cruzar(acesso, d, max_linhas=resumo.MAX_LINHAS_PDF), titulo, d, o, acesso), False


def previa(acesso: Acesso, d: Definicao, titulo: str, opcoes: Opcoes) -> dict:
    """A primeira página do PDF como imagem, com as mesmas opções do arquivo."""
    pdf, cortado = montador.executar_seguro(_previa, acesso, d, titulo, opcoes)
    imagem = pdf_termo_entrega.imagem_pagina(pdf, 1, 1.9)
    return {"imagem": "data:image/png;base64," + base64.b64encode(imagem).decode(),
            "mais_paginas": cortado or pdf_termo_entrega.total_de_paginas(pdf) > 1}


# --- Relatórios prontos -------------------------------------------------------

def gerar_pronto(db: Session, dados: dict, formato: str, autor: str) -> bytes:
    """O arquivo de um relatório pronto, já consultado."""
    colunas, linhas = dados["tabela"]["colunas"], dados["tabela"]["linhas"]
    cabecalho = [c["rotulo"] for c in colunas]
    textos = [[catalogo.valor_texto(c, linha.get(c["chave"])) for c in colunas] for linha in linhas]
    if formato == "pdf":
        return pdf_relatorio.do_catalogo(dados, textos, empresa=_empresa(db), autor=autor)
    if formato == "csv":
        return _csv(cabecalho, textos)
    # Na planilha, número é número: dá para somar e filtrar.
    return xlsx_simples.gerar(dados["titulo"], cabecalho, [
        [linha.get(c["chave"]) if c["tipo"] in ("numero", "moeda") else texto for c, texto in zip(colunas, prontos, strict=True)]
        for linha, prontos in zip(linhas, textos, strict=True)])


# --- E-mail -------------------------------------------------------------------

def _para_email(acesso: Acesso, nome: str, d: Definicao, limite: int) -> dict:
    if d.visao == "lista":
        r = montador.montar(acesso, d, limite=limite)
        q, a, total, linhas_no_total = r["consulta"], r["assunto"], r["total"], r["total"]
        cabecalho = [c.rotulo for c in r["campos"]]
        linhas = [[montador.exibir(c, v) for c, v in zip(r["campos"], linha[1:], strict=False)] for linha in r["linhas"]]
    else:
        x = resumo.cruzar(acesso, d)
        q, a, total = x.consulta, x.assunto, x.total.registros
        cabecalho, linhas, soma = _tabela_do_resumo(x, x.texto)
        linhas_no_total = len(linhas)
        # O total acompanha a tabela mesmo quando ela é cortada.
        linhas = [*linhas[:limite - 1], soma] if linhas else []
        linhas_no_total += len(linhas) > 0
    planta = montador.planta_do_relatorio(acesso, a)
    chaves = [f"c{i}" for i in range(len(cabecalho))]
    return {
        "titulo": nome, "total": total, "unidade": a.singular if total == 1 else a.plural, "fonte": a.rotulo,
        "planta": planta.nome if planta else "todas",
        "destaques": [{"titulo": "Filtros", "texto": q.frase()}] if q.filtro.itens else [],
        "tabela": {"colunas": [{"chave": k, "rotulo": c, "tipo": "texto"} for k, c in zip(chaves, cabecalho, strict=True)],
                   # O e-mail mostra só o começo; a diferença vira "…e mais N linhas".
                   "linhas": [dict(zip(chaves, linha, strict=True)) for linha in linhas], "total": linhas_no_total},
    }


def para_email(acesso: Acesso, nome: str, d: Definicao, limite: int) -> dict:
    """O relatório no formato que o envio agendado já sabe desenhar."""
    return montador.executar_seguro(_para_email, acesso, nome, d, limite)
