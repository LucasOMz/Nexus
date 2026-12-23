"""Filtros do montador de relatórios.

O filtro é uma árvore: condições e grupos, cada grupo juntando seus itens com
"todas", "qualquer" ou "nenhuma". Datas podem ser relativas ("próximos 90
dias", "este mês"): são calculadas a cada uso, então um filtro salvo não
envelhece. Aqui ficam a leitura, a condição do banco e o texto que a pessoa lê.
"""
from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, false, func, not_, or_, true

from app.services.filtros_ia import (
    FUSO_INVENTARIO,
    condicao_texto,
    condicao_vazio,
    inicio_do_dia,
    ler_data,
    ler_numero,
    normalizar_texto,
    numero_legivel,
    texto_normal,
)

FUSO = ZoneInfo(FUSO_INVENTARIO)
MAX_ITENS, MAX_NIVEIS, MAX_LISTA = 25, 3, 60

_VAZIO = (("vazio", "está vazio"), ("preenchido", "está preenchido"))
# tipo do campo -> operadores na ordem em que aparecem na tela.
OPERADORES: dict[str, tuple[tuple[str, str], ...]] = {
    "texto": (("um_destes", "é um destes"), ("nenhum_destes", "não é nenhum destes"), ("contem", "contém"),
              ("nao_contem", "não contém"), ("comeca", "começa com"), *_VAZIO),
    "opcao": (("um_destes", "é um destes"), ("nenhum_destes", "não é nenhum destes"), *_VAZIO),
    "versao": (("anterior", "é anterior a"), ("minima", "é a partir de"), ("comeca", "começa com"),
               ("um_destes", "é uma destas"), *_VAZIO),
    "numero": (("minimo", "é no mínimo"), ("maximo", "é no máximo"), ("igual", "é igual a"), ("diferente", "é diferente de"),
               ("entre", "está entre"), *_VAZIO),
    "data": (("proximos", "é nos próximos"), ("ate_proximos", "já passou ou é nos próximos"), ("passou", "já passou"),
             ("ultimos", "foi nos últimos"), ("ha_mais_de", "foi há mais de"), ("periodo", "é em"),
             ("entre", "está entre"), ("desde", "é a partir de"), ("ate", "é até"), *_VAZIO),
    "sim_nao": (("sim", "sim"), ("nao", "não")),
    "programa": (("tem", "tem instalado"), ("nao_tem", "não tem instalado"), ("tem_anterior", "tem versão anterior a"),
                 ("tem_minima", "tem versão a partir de")),
}
PERIODOS = {"hoje": "hoje", "esta_semana": "esta semana", "este_mes": "este mês", "mes_passado": "mês passado",
            "proximo_mes": "próximo mês", "este_ano": "este ano", "ano_passado": "ano passado"}
_LIMITE_PRAZO = {"dias": 3650, "meses": 240, "anos": 50}
_UM = {"dias": "dia", "meses": "mês", "anos": "ano"}


class Condicao(BaseModel):
    model_config = ConfigDict(extra="forbid")
    campo: str = Field(min_length=1, max_length=60)
    op: str = Field(min_length=1, max_length=20)
    valor: Any = None


class Grupo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    juntar: Literal["todas", "qualquer", "nenhuma"] = "todas"
    itens: list[Grupo | Condicao] = Field(default_factory=list, max_length=MAX_ITENS)


def condicoes(grupo: Grupo, nivel: int = 1) -> list[Condicao]:
    """Todas as condições da árvore, recusando grupos dentro de grupos demais."""
    if nivel > MAX_NIVEIS:
        raise ValueError("Há grupos demais, um dentro do outro.")
    achadas: list[Condicao] = []
    for item in grupo.itens:
        achadas += condicoes(item, nivel + 1) if isinstance(item, Grupo) else [item]
    return achadas


def limpar(grupo: Grupo) -> Grupo:
    """Tira os grupos sem nenhuma condição: vazios, eles não significam nada."""
    itens = [limpar(i) if isinstance(i, Grupo) else i for i in grupo.itens]
    return Grupo(juntar=grupo.juntar, itens=[i for i in itens if isinstance(i, Condicao) or i.itens])


def juntar(modo: str, partes: list):
    if not partes:
        return true()
    if modo == "todas":
        return and_(*partes)
    qualquer = or_(*partes)
    # Sem o coalesce, um campo vazio deixaria a linha de fora do "nenhuma destas".
    return qualquer if modo == "qualquer" else not_(func.coalesce(qualquer, false()))


def hoje(agora: datetime) -> date:
    return agora.astimezone(FUSO).date()


def _somar(dia: date, quantos: int, unidade: str) -> date:
    if unidade == "dias":
        return dia + timedelta(days=quantos)
    meses = dia.year * 12 + dia.month - 1 + quantos * (12 if unidade == "anos" else 1)
    ano, mes = divmod(meses, 12)
    return date(ano, mes + 1, min(dia.day, monthrange(ano, mes + 1)[1]))


def ler_prazo(valor: Any) -> tuple[int, str]:
    dados = valor if isinstance(valor, dict) else {"n": valor}
    unidade = dados.get("unidade") or "dias"
    try:
        n = int(dados.get("n"))
    except (TypeError, ValueError):
        raise ValueError("Informe a quantidade de dias, meses ou anos.") from None
    if unidade not in _LIMITE_PRAZO or not 0 <= n <= _LIMITE_PRAZO[unidade]:
        raise ValueError("O prazo informado é grande demais.")
    return n, unidade


def ler_lista(valor: Any) -> list[str]:
    itens = valor if isinstance(valor, list) else [valor]
    limpos = list(dict.fromkeys(str(v).strip()[:200] for v in itens if v not in (None, "") and str(v).strip()))
    if not limpos:
        raise ValueError("Escolha ao menos um valor.")
    if len(limpos) > MAX_LISTA:
        raise ValueError(f"Escolha no máximo {MAX_LISTA} valores.")
    return limpos


def ler_texto(valor: Any) -> str:
    texto = str(valor).strip()[:200] if isinstance(valor, (str, int, float)) else ""
    if not normalizar_texto(texto):
        raise ValueError("Informe um valor.")
    return texto


def _numero(valor: Any) -> float:
    if valor in (None, "") or isinstance(valor, (dict, list, bool)):
        raise ValueError("Informe um número.")
    return ler_numero(str(valor))


def _data(valor: Any) -> date:
    if not isinstance(valor, str) or not valor:
        raise ValueError("Informe uma data.")
    dia = ler_data(valor)
    if not 1900 <= dia.year <= 2200:
        raise ValueError("Informe uma data entre 1900 e 2200.")
    return dia


def _par(valor: Any) -> tuple[Any, Any]:
    if not isinstance(valor, list) or len(valor) != 2:
        raise ValueError("Informe o começo e o fim.")
    return valor[0], valor[1]


def intervalo(op: str, valor: Any, ref: date) -> tuple[date | None, date | None]:
    """Começo (incluído) e fim (não incluído) do que o filtro de data pede."""
    amanha = ref + timedelta(days=1)
    if op == "passou":
        return None, ref
    if op in {"proximos", "ate_proximos", "ultimos", "ha_mais_de"}:
        n, unidade = ler_prazo(valor)
        if op in {"proximos", "ate_proximos"}:
            return (ref if op == "proximos" else None), _somar(ref, n, unidade) + timedelta(days=1)
        antes = _somar(ref, -n, unidade)
        return (antes, amanha) if op == "ultimos" else (None, antes)
    if op == "periodo":
        mes = ref.replace(day=1)
        semana = ref - timedelta(days=ref.weekday())
        ano = date(ref.year, 1, 1)
        periodos = {
            "hoje": (ref, amanha), "esta_semana": (semana, semana + timedelta(days=7)),
            "este_mes": (mes, _somar(mes, 1, "meses")), "mes_passado": (_somar(mes, -1, "meses"), mes),
            "proximo_mes": (_somar(mes, 1, "meses"), _somar(mes, 2, "meses")),
            "este_ano": (ano, _somar(ano, 1, "anos")), "ano_passado": (_somar(ano, -1, "anos"), ano)}
        if not isinstance(valor, str) or valor not in periodos:
            raise ValueError("Escolha o período.")
        return periodos[valor]
    if op == "entre":
        inicio, fim = map(_data, _par(valor))
        if fim < inicio:
            raise ValueError("A data final é anterior à inicial.")
        return inicio, fim + timedelta(days=1)
    dia = _data(valor)
    return (dia, None) if op == "desde" else (None, dia + timedelta(days=1))


def condicao(coluna, tipo: str, op: str, valor: Any, agora: datetime, *, com_hora: bool = False, data_em_texto: bool = False):
    """Condição do banco para os tipos comuns. Versão e programa são resolvidos por quem chama."""
    if op not in {o for o, _ in OPERADORES[tipo]}:
        raise ValueError("Esta comparação não serve para este campo.")
    if op in {"vazio", "preenchido"}:
        vazio = condicao_vazio(coluna, texto=tipo in {"texto", "opcao", "versao"} or data_em_texto)
        return vazio if op == "vazio" else not_(vazio)
    if tipo == "sim_nao":
        sim = func.coalesce(coluna, false())
        return sim if op == "sim" else not_(sim)
    if tipo == "numero":
        if op == "entre":
            menor, maior = map(_numero, _par(valor))
            return and_(coluna >= menor, coluna <= maior)
        n = _numero(valor)
        return {"minimo": coluna >= n, "maximo": coluna <= n, "igual": coluna == n,
                "diferente": or_(coluna.is_(None), coluna != n)}[op]
    if tipo == "data":
        inicio, fim = intervalo(op, valor, hoje(agora))
        limite = date.isoformat if data_em_texto else inicio_do_dia if com_hora else (lambda d: d)
        partes = [coluna >= limite(inicio)] if inicio else []
        if fim:
            partes.append(coluna < limite(fim))
        if data_em_texto:
            partes.append(coluna != "")
        return and_(*partes)
    if op in {"um_destes", "nenhum_destes"}:
        lista = ler_lista(valor)
        dentro = coluna.in_(lista) if tipo == "opcao" else texto_normal(coluna).in_([normalizar_texto(v) for v in lista])
        return dentro if op == "um_destes" else or_(coluna.is_(None), not_(dentro))
    texto = ler_texto(valor)
    if op == "nao_contem":
        return or_(coluna.is_(None), not_(condicao_texto(coluna, "contém", texto)))
    return condicao_texto(coluna, {"contem": "contém", "comeca": "começa_com"}[op], texto)


def _br(dia: date) -> str:
    return dia.strftime("%d/%m/%Y")


def descrever(rotulo: str, tipo: str, op: str, valor: Any, agora: datetime, *, opcoes: dict[str, str] | None = None,
              sufixo: str = "") -> str:
    """Uma condição em português, como aparece na tela, no PDF e no e-mail."""
    if op == "vazio":
        return f"{rotulo}: vazio"
    if op == "preenchido":
        return f"{rotulo}: preenchido"
    if tipo == "sim_nao":
        return f"{rotulo}: {'sim' if op == 'sim' else 'não'}"
    if tipo == "programa":
        nome, versao = valor.get("nome"), valor.get("versao")
        return {"tem": f"Com {nome}", "nao_tem": f"Sem {nome}", "tem_anterior": f"{nome} anterior à versão {versao}",
                "tem_minima": f"{nome} a partir da versão {versao}"}[op]
    if tipo == "numero":
        def n(v):
            return ("R$ " if sufixo == "R$" else "") + numero_legivel(_numero(v)) + ("" if sufixo in {"", "R$"} else f" {sufixo}")
        if op == "entre":
            menor, maior = _par(valor)
            return f"{rotulo}: de {n(menor)} a {n(maior)}"
        return f"{rotulo}: " + {"minimo": "no mínimo ", "maximo": "até ", "igual": "", "diferente": "diferente de "}[op] + n(valor)
    if tipo == "data":
        if op == "passou":
            return f"{rotulo}: já passou"
        if op == "periodo":
            return f"{rotulo}: {PERIODOS[valor]}"
        if op in {"proximos", "ate_proximos", "ultimos", "ha_mais_de"}:
            quantos, unidade = ler_prazo(valor)
            prazo = f"{quantos} {_UM[unidade] if quantos == 1 else unidade}"
            return f"{rotulo}: " + {"proximos": "próximos ", "ate_proximos": "já passou ou próximos ", "ultimos": "últimos ",
                                    "ha_mais_de": "há mais de "}[op] + prazo
        inicio, fim = intervalo(op, valor, hoje(agora))
        ultimo = _br(fim - timedelta(days=1)) if fim else ""
        return f"{rotulo}: " + {"entre": f"de {_br(inicio) if inicio else ''} a {ultimo}", "ate": f"até {ultimo}",
                                "desde": f"a partir de {_br(inicio) if inicio else ''}"}[op]
    if op in {"um_destes", "nenhum_destes"}:
        nomes = [(opcoes or {}).get(v, v) for v in ler_lista(valor)]
        lista = ", ".join(nomes[:4]) + (f" e mais {len(nomes) - 4}" if len(nomes) > 4 else "")
        return f"{rotulo}: {'exceto ' if op == 'nenhum_destes' else ''}{lista}"
    frase = {"contem": "contém ", "nao_contem": "não contém ", "comeca": "começa com ", "anterior": "anterior a ", "minima": "a partir de "}[op]
    return f"{rotulo}: {frase}{ler_texto(valor)}"
