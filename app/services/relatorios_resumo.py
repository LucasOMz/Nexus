"""Resumo cruzado e gráfico: um campo nas linhas, outro nas colunas e uma conta em cada encontro.

O banco devolve um pedaço por encontro (quantos, soma, menor e maior) e os totais
saem juntando esses pedaços. Assim a média do total é a média de verdade, e não a
média das médias.
"""
from __future__ import annotations

import calendar
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select

from app.services.filtros_ia import normalizar_texto, numero_legivel
from app.services.relatorios_assuntos import Assunto, Campo
from app.services.relatorios_montador import (
    VAZIO,
    Acesso,
    Consulta,
    Definicao,
    Eixo,
    Resumo,
    avisos_do_assunto,
    bruto,
    exibir,
    mes_de,
    nome_do_grupo,
)

MAX_COLUNAS, MAX_LINHAS_TELA, MAX_LINHAS_PDF, MAX_ENCONTROS = 12, 300, 1500, 200_000
MAX_PONTOS, MAX_MESES, MAX_FATIAS = 12, 36, 6
SOMAVEIS = {"contar", "soma"}
_CONTA = {"soma": "soma", "media": "média", "menor": "menor", "maior": "maior"}


@dataclass
class Parte:
    """O que se junta sem perder a conta: serve para um encontro, uma linha ou o total."""

    registros: int = 0
    com_valor: int = 0
    soma: float = 0
    menor: float | None = None
    maior: float | None = None

    def juntar(self, o: Parte) -> None:
        self.registros += o.registros
        self.com_valor += o.com_valor
        self.soma += o.soma
        self.menor = min((v for v in (self.menor, o.menor) if v is not None), default=None)
        self.maior = max((v for v in (self.maior, o.maior) if v is not None), default=None)

    def valor(self, calcular: str) -> float | None:
        if calcular == "contar":
            return self.registros or None
        if not self.com_valor:
            return None
        return {"soma": self.soma, "media": self.soma / self.com_valor, "menor": self.menor, "maior": self.maior}[calcular]


@dataclass
class Grupo:
    nome: str
    chave: Any = None
    # Condição que mostra só os registros deste grupo. Vazia em "Outros".
    filtro: dict | None = None
    total: Parte = field(default_factory=Parte)
    celulas: dict[int, Parte] = field(default_factory=dict)


@dataclass
class Cruzado:
    assunto: Assunto
    consulta: Consulta
    pedido: Resumo
    campo_linhas: Campo
    campo_colunas: Campo | None
    campo_valor: Campo | None
    linhas: list[Grupo]
    colunas: list[Grupo]
    total: Parte
    avisos: list[str]

    @property
    def medida(self) -> str:
        if self.campo_valor is None:
            return self.assunto.plural[:1].upper() + self.assunto.plural[1:]
        return self.campo_valor.rotulo + ("" if self.pedido.calcular == "soma" else f" ({_CONTA[self.pedido.calcular]})")

    def titulo(self) -> str:
        nome = self.campo_linhas.rotulo
        if nome[1:2].islower():
            nome = nome[:1].lower() + nome[1:]
        if self.campo_linhas.tipo == "data":
            nome += " (ano)" if self.pedido.linhas.por == "ano" else " (mês)"
        return f"{self.medida} por {nome}"

    def texto(self, parte: Parte | None) -> str:
        return self.escrever(parte.valor(self.pedido.calcular) if parte else None)

    def escrever(self, valor: float | None) -> str:
        if valor is None:
            return VAZIO
        return numero_legivel(valor, 0) if self.campo_valor is None else exibir(self.campo_valor, valor)

    def numero(self, parte: Parte | None) -> float | int | None:
        """O valor para a planilha."""
        valor = parte.valor(self.pedido.calcular) if parte else None
        if valor is None or self.campo_valor is None:
            return valor
        return round(valor, 2) if self.pedido.calcular == "media" else bruto(self.campo_valor, valor)


def _campo(consulta: Consulta, nome: str) -> Campo:
    campo = consulta.campos.get(nome)
    if campo is None:
        raise HTTPException(422, "O resumo usa um campo que não existe mais. Escolha outro.")
    if not consulta.acesso.ve_campo(campo):
        raise HTTPException(403, f"O resumo usa “{campo.rotulo}”, que seu usuário não pode ver.")
    return campo


def _eixo(consulta: Consulta, eixo: Eixo) -> tuple[Campo, Any]:
    campo = _campo(consulta, eixo.campo)
    if not campo.agrupavel or campo.so_filtro:
        raise HTTPException(422, f"“{campo.rotulo}” tem um valor diferente em quase todo registro e não serve para resumir.")
    coluna = consulta.expressao(eixo.campo)
    if campo.tipo == "data":
        coluna = mes_de(coluna) if eixo.por == "mes" else func.substr(mes_de(coluna), 1, 4)
    return campo, coluna


def _chave(campo: Campo, valor: Any) -> Any:
    """Escritas diferentes do mesmo texto ficam juntas, como nos filtros."""
    if campo.tipo == "sim_nao":
        return bool(valor)
    if valor is None or valor == "":
        return None
    if campo.tipo in {"texto", "versao"}:
        return normalizar_texto(str(valor)) or None
    return float(valor) if campo.tipo == "numero" else str(valor)


def _filtro(campo: Campo, nome: str, chave: Any, valor: Any) -> dict:
    if campo.tipo == "sim_nao":
        return {"campo": nome, "op": "sim" if chave else "nao", "valor": None}
    if chave is None:
        return {"campo": nome, "op": "vazio", "valor": None}
    if campo.tipo == "data":
        ano, _, mes = chave.partition("-")
        inicio, fim = (int(mes), int(mes)) if mes else (1, 12)
        return {"campo": nome, "op": "entre", "valor": [
            date(int(ano), inicio, 1).isoformat(), date(int(ano), fim, calendar.monthrange(int(ano), fim)[1]).isoformat()]}
    if campo.tipo == "numero":
        return {"campo": nome, "op": "igual", "valor": chave}
    return {"campo": nome, "op": "um_destes", "valor": [str(valor)]}


def _posicao(campo: Campo, g: Grupo) -> tuple:
    if g.chave is None:
        return (1, 0)
    if campo.tipo == "opcao" and g.chave in campo.opcoes:
        return (0, campo.opcoes.index(g.chave), "")
    return (0, len(campo.opcoes), g.chave) if campo.tipo == "opcao" else (0, g.chave)


def _grupos(campo: Campo, nome: str, valores: Iterable[tuple[Any, Parte]]) -> dict[Any, Grupo]:
    saida: dict[Any, Grupo] = {}
    maior: dict[Any, int] = {}
    for valor, parte in valores:
        chave = _chave(campo, valor)
        g = saida.setdefault(chave, Grupo("", chave))
        # Entre "Dell" e "DELL", vale a escrita mais usada.
        if parte.registros > maior.get(chave, 0):
            maior[chave] = parte.registros
            g.nome = nome_do_grupo(campo, chave if campo.tipo in {"sim_nao", "numero"} else valor)
            g.filtro = _filtro(campo, nome, chave, valor)
        g.total.juntar(parte)
    return saida


def _peso(g: Grupo, calcular: str) -> tuple:
    valor = g.total.valor(calcular)
    return (valor is not None, abs(valor) if valor is not None and calcular in SOMAVEIS else valor or 0, g.total.registros)


def _cortar(grupos: list[Grupo], campo: Campo, limite: int, calcular: str) -> tuple[list[Grupo], list[Grupo]]:
    """Mantém os mais importantes na ordem em que estavam: datas mais novas, ou maiores valores."""
    if len(grupos) <= limite:
        return grupos, []
    if campo.tipo == "data":
        com_data = [g for g in grupos if g.chave is not None]
        ficam = {id(g) for g in com_data[-(limite - 1):]}
    else:
        ficam = {id(g) for g in sorted(grupos, key=lambda g: _peso(g, calcular), reverse=True)[:limite - 1]}
    return [g for g in grupos if id(g) in ficam], [g for g in grupos if id(g) not in ficam]


def _outros(resto: list[Grupo]) -> Grupo:
    g = Grupo(f"Outros ({numero_legivel(len(resto), 0)})")
    for r in resto:
        g.total.juntar(r.total)
        for n, parte in r.celulas.items():
            g.celulas.setdefault(n, Parte()).juntar(parte)
    return g


def cruzar(acesso: Acesso, d: Definicao, *, max_linhas: int | None = MAX_LINHAS_TELA) -> Cruzado:
    r = d.resumo
    if r is None:
        raise HTTPException(422, "Escolha o que vai nas linhas do resumo.")
    nomes = [r.linhas.campo, *([r.colunas.campo] if r.colunas else []), *([r.campo] if r.campo and r.calcular != "contar" else [])]
    q = Consulta(acesso, d.assunto, d.filtro, extras=tuple(nomes), calculados=d.calculados)
    if r.colunas and r.colunas == r.linhas:
        raise HTTPException(422, "Escolha campos diferentes para as linhas e as colunas.")
    campo_l, linha = _eixo(q, r.linhas)
    campo_c, coluna = _eixo(q, r.colunas) if r.colunas else (None, None)
    valor = None
    if r.calcular != "contar":
        if not r.campo:
            raise HTTPException(422, "Escolha o número que será calculado.")
        valor = _campo(q, r.campo)
        if valor.tipo != "numero" or valor.so_filtro or (r.calcular == "soma" and not valor.somar):
            raise HTTPException(422, f"“{valor.rotulo}” não serve para essa conta.")

    # Agrupa por fora: o banco não reconhece como iguais duas cópias da mesma expressão com parâmetros.
    dentro = q.selecao.with_entities(
        linha.label("l"), *([coluna.label("c")] if r.colunas else []), *([q.expressao(r.campo).label("v")] if valor else [])).subquery()
    chaves = [dentro.c.l, *([dentro.c.c] if r.colunas else [])]
    contas = [func.count(), *([func.count(dentro.c.v), func.sum(dentro.c.v), func.min(dentro.c.v), func.max(dentro.c.v)] if valor else [])]
    encontros = acesso.db.execute(select(*chaves, *contas).group_by(*chaves).limit(MAX_ENCONTROS + 1)).all()
    if len(encontros) > MAX_ENCONTROS:
        raise HTTPException(422, "Este resumo ficou grande demais. Escolha campos com menos valores diferentes ou filtre mais.")

    partes = []
    for encontro in encontros:
        li, co, resto = (encontro[0], encontro[1], encontro[2:]) if r.colunas else (encontro[0], None, encontro[1:])
        registros, com_valor, soma, menor, maior = resto if valor else (resto[0], 0, 0, None, None)
        partes.append((li, co, Parte(registros, com_valor, float(soma or 0), *(None if v is None else float(v) for v in (menor, maior)))))

    por_linha = _grupos(campo_l, r.linhas.campo, ((li, p) for li, _, p in partes))
    por_coluna = _grupos(campo_c, r.colunas.campo, ((co, p) for _, co, p in partes)) if campo_c else {}
    colunas, sobra = _cortar(sorted(por_coluna.values(), key=lambda g: _posicao(campo_c, g)), campo_c, MAX_COLUNAS, r.calcular) if campo_c else ([], [])
    indice = {g.chave: n for n, g in enumerate(colunas)}
    if sobra:
        colunas = [*colunas, _outros(sobra)]
    total = Parte()
    for li, co, parte in partes:
        total.juntar(parte)
        if campo_c:
            n = indice.get(_chave(campo_c, co), len(colunas) - 1)
            por_linha[_chave(campo_l, li)].celulas.setdefault(n, Parte()).juntar(parte)

    linhas = sorted(por_linha.values(), key=lambda g: _posicao(campo_l, g))
    if r.ordem != "nome":
        def tamanho(g: Grupo) -> tuple:
            v = g.total.valor(r.calcular)
            return (v is None, -v if r.ordem == "maior" and v is not None else v or 0)
        linhas.sort(key=tamanho)
    avisos = avisos_do_assunto(acesso, q.assunto)
    if sobra:
        avisos.append(f"São {numero_legivel(len(por_coluna), 0)} colunas. As {'mais antigas' if campo_c.tipo == 'data' else 'menores'} estão juntas em “Outros”.")
    if max_linhas:
        linhas, resto = _cortar(linhas, campo_l, max_linhas, r.calcular)
        if resto:
            linhas = [*linhas, _outros(resto)]
            avisos.append(f"São {numero_legivel(len(por_linha), 0)} linhas. As {'mais antigas' if campo_l.tipo == 'data' else 'menores'} estão juntas em “Outros”."
                          " O Excel e o CSV trazem todas.")
    return Cruzado(q.assunto, q, r, campo_l, campo_c, valor, linhas, colunas, total, avisos)


# --- Gráfico ------------------------------------------------------------------

def _meses_do_meio(primeiro: str, ultimo: str) -> list[str]:
    if "-" not in primeiro:
        return [str(ano) for ano in range(int(primeiro), int(ultimo) + 1)]
    (a, m), (af, mf) = (map(int, x.split("-")) for x in (primeiro, ultimo))
    return [f"{n // 12:04d}-{n % 12 + 1:02d}" for n in range(a * 12 + m - 1, af * 12 + mf)]


def grafico(x: Cruzado) -> dict:
    """Os pontos do gráfico, iguais na tela e no PDF. O total de cada linha é um ponto."""
    calcular, com_data = x.pedido.calcular, x.campo_linhas.tipo == "data"
    linhas = [g for g in x.linhas if g.total.valor(calcular) is not None]
    notas = []

    def ponto(g: Grupo) -> dict:
        return {"nome": g.nome, "valor": float(g.total.valor(calcular)), "texto": x.texto(g.total), "filtro": g.filtro}

    if com_data:
        # Na linha do tempo a ordem é sempre a das datas, e o mês sem nada aparece como zero.
        datadas = sorted((g for g in linhas if g.chave is not None), key=lambda g: g.chave)
        if len(datadas) < len(linhas):
            notas.append("Registros sem data não entram no gráfico.")
        existe = {g.chave: g for g in datadas}
        chaves = list(existe)
        if chaves and calcular in SOMAVEIS:
            inicio = max(chaves[0], _meses_do_meio(chaves[0], chaves[-1])[-MAX_MESES:][0])
            chaves = _meses_do_meio(inicio, chaves[-1])
        if len(chaves) > MAX_MESES or (chaves and chaves[0] != datadas[0].chave):
            chaves = chaves[-MAX_MESES:]
            notas.append(f"O gráfico mostra os últimos {len(chaves)} {'anos' if x.pedido.linhas.por == 'ano' else 'meses'}.")
        pontos = [ponto(existe[k]) if k in existe else {"nome": nome_do_grupo(x.campo_linhas, k), "valor": 0.0, "texto": x.escrever(0), "filtro": None}
                  for k in chaves]
    else:
        ordenadas = linhas if x.pedido.ordem == "menor" else sorted(linhas, key=lambda g: g.total.valor(calcular), reverse=True)
        # "Outros" criado no corte da tabela não disputa lugar com os demais.
        ordenadas.sort(key=lambda g: g.filtro is None)
        ficam = ordenadas if len(ordenadas) <= MAX_PONTOS else ordenadas[:MAX_PONTOS - 1 if calcular in SOMAVEIS else MAX_PONTOS]
        if x.campo_linhas.tipo == "numero" and x.pedido.ordem == "nome":
            # Uma idade ou uma memória se lê do menor para o maior.
            ficam = [g for g in linhas if any(g is f for f in ficam)]
        pontos = [ponto(g) for g in ficam]
        if resto := ordenadas[len(ficam):]:
            if calcular in SOMAVEIS:
                juntos = _outros(resto)
                pontos.append({**ponto(juntos), "nome": "Outros"})
            else:
                notas.append(f"O gráfico mostra {len(ficam)} de {numero_legivel(len(ordenadas), 0)}.")
    tipos = ["barras", "colunas"]
    if com_data and len(pontos) > 1:
        tipos.append("linha")
    # Fatia só existe quando as partes formam um todo.
    if calcular in SOMAVEIS and len(pontos) > 1 and all(p["valor"] >= 0 for p in pontos) and not com_data:
        tipos.append("rosca")
    return {"titulo": x.titulo(), "pontos": pontos, "tipos": tipos, "nota": " ".join(notas), "total": x.texto(x.total),
            "tipo": x.pedido.grafico if x.pedido.grafico in tipos else tipos[0],
            "fatias": fatias(pontos, x.escrever) if "rosca" in tipos else [],
            "situacao": x.pedido.linhas.campo.startswith("status")}


def fatias(pontos: list[dict], escrever) -> list[dict]:
    """A rosca mostra até seis partes: mais do que isso não se distingue."""
    if len(pontos) <= MAX_FATIAS:
        return pontos
    resto = sum(p["valor"] for p in pontos[MAX_FATIAS - 1:])
    return [*pontos[:MAX_FATIAS - 1], {"nome": "Outros", "valor": resto, "texto": escrever(resto), "filtro": None}]


def para_tela(acesso: Acesso, d: Definicao) -> dict:
    x = cruzar(acesso, d)
    q, calcular = x.consulta, x.pedido.calcular

    def celula(parte: Parte | None) -> dict:
        valor = parte.valor(calcular) if parte else None
        return {"t": x.escrever(valor), "n": None if valor is None else float(valor)}

    registros = x.total.registros
    return {
        "linhas": [{"nome": i.nome, "filtro": i.filtro, "total": celula(i.total), "celulas": [celula(i.celulas.get(n)) for n in range(len(x.colunas))]}
                   for i in x.linhas],
        "colunas": [{"nome": c.nome, "filtro": c.filtro, "total": celula(c.total)} for c in x.colunas],
        "total_geral": celula(x.total), "rotulo": x.campo_linhas.rotulo, "medida": x.medida, "grafico": grafico(x),
        "total": registros, "de": q.contar(q.base) if q.filtro.itens else registros,
        "unidade": x.assunto.singular if registros == 1 else x.assunto.plural, "filtros": q.descrever(), "avisos": x.avisos,
    }
