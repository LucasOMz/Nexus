"""Leitura tolerante dos valores enviados pelo modelo e comparações usadas pelo chat.

O modelo escreve como a pessoa fala: "em uso", "10%", "Tatui", "120.x". Aqui
esses valores viram comparações que encontram o que está cadastrado, com o
mesmo resultado no PostgreSQL e no SQLite.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from math import isfinite
from unicodedata import combining, normalize
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, model_validator
from sqlalchemy import Date, DateTime, Float, String, or_
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement

FUSO_INVENTARIO = "America/Sao_Paulo"
_ACENTOS = "áàâãäéèêëíìîïóòôõöúùûüçñ"
_SEM_ACENTO = "aaaaaeeeeiiiiooooouuuucn"


class EntradaModelo(BaseModel):
    """Aceita variações inofensivas da resposta do modelo, sem aceitar campos desconhecidos."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, coerce_numbers_to_str=True)

    @model_validator(mode="before")
    @classmethod
    def _descartar_vazios(cls, dados):
        if not isinstance(dados, dict):
            return dados
        limpos = {chave: valor for chave, valor in dados.items() if valor is not None}
        if isinstance(limpos.get("valor"), bool):
            limpos["valor"] = "sim" if limpos["valor"] else "não"
        limite = limpos.get("limite")
        if isinstance(limite, (int, float)) and not isinstance(limite, bool):
            limpos["limite"] = max(1, min(30, int(limite)))
        return limpos


class texto_normal(FunctionElement):
    """Texto em minúsculas, sem acentos e com `_` lido como espaço."""

    type = String()
    inherit_cache = True


@compiles(texto_normal)
def _texto_normal_padrao(elemento, compilador, **kw):
    sql = f"lower({compilador.process(elemento.clauses, **kw)})"
    # O lower() do SQLite não altera letras acentuadas, por isso as duas formas.
    for de, para in zip(_ACENTOS + _ACENTOS.upper() + "_", _SEM_ACENTO * 2 + " ", strict=True):
        sql = f"replace({sql}, '{de}', '{para}')"
    return sql


@compiles(texto_normal, "postgresql")
def _texto_normal_postgres(elemento, compilador, **kw):
    return f"translate(lower({compilador.process(elemento.clauses, **kw)}), '{_ACENTOS}_', '{_SEM_ACENTO} ')"


class dias_entre(FunctionElement):
    """Dias corridos do primeiro ao segundo instante."""

    type = Float()
    inherit_cache = True


@compiles(dias_entre)
def _dias_entre_padrao(elemento, compilador, **kw):
    inicio, fim = (compilador.process(c, **kw) for c in elemento.clauses)
    return f"(julianday({fim}) - julianday({inicio}))"


@compiles(dias_entre, "postgresql")
def _dias_entre_postgres(elemento, compilador, **kw):
    inicio, fim = (compilador.process(c, **kw) for c in elemento.clauses)
    return f"(EXTRACT(EPOCH FROM (CAST({fim} AS TIMESTAMP) - CAST({inicio} AS TIMESTAMP))) / 86400.0)"


def normalizar_texto(valor: str | None) -> str:
    decomposto = normalize("NFD", (valor or "").casefold())
    return " ".join("".join(c for c in decomposto if not combining(c)).replace("_", " ").split())


def ler_numero(valor: str) -> float:
    """Lê "16", "10%", "16 GB" e "1.500,50"."""
    achado = re.fullmatch(r"(?:r\$)?\s*(-?[\d.,]+)\s*(?:%|gb|tb|reais|paginas|dias|un)?", normalizar_texto(valor))
    if not achado:
        raise ValueError(f"“{valor}” não é um número.")
    texto = achado[1]
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    try:
        numero = float(texto)
    except ValueError:
        raise ValueError(f"“{valor}” não é um número.") from None
    if not isfinite(numero):
        raise ValueError(f"“{valor}” não é um número.")
    return numero * (1024 if normalizar_texto(valor).endswith("tb") else 1)


def ler_data(valor: str) -> date:
    """Lê AAAA-MM-DD, com ou sem hora, e DD/MM/AAAA."""
    texto = valor.strip()
    brasileira = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", texto)
    try:
        if brasileira:
            return date(int(brasileira[3]), int(brasileira[2]), int(brasileira[1]))
        return date.fromisoformat(texto[:10])
    except ValueError:
        raise ValueError(f"“{valor}” não é uma data. Use AAAA-MM-DD.") from None


def ler_sim_nao(valor: str) -> bool:
    texto = normalizar_texto(valor)
    if texto in {"sim", "s", "true", "verdadeiro", "1", "yes"}:
        return True
    if texto in {"nao", "n", "false", "falso", "0", "no"}:
        return False
    raise ValueError(f"Use sim ou não em vez de “{valor}”.")


def _raiz(palavra: str) -> str:
    return re.sub(r"(?<=\w{3})[aeo]s?$", "", palavra)


def escolher_opcao(valor: str, opcoes: Iterable[str]) -> list[str]:
    """Opções cadastradas que correspondem ao valor, tolerando gênero, plural e frase."""
    opcoes = tuple(opcoes)
    termo = normalizar_texto(valor)
    for combina in (
        lambda opcao: opcao == termo,
        lambda opcao: [_raiz(p) for p in opcao.split()] == [_raiz(p) for p in termo.split()],
        lambda opcao: {_raiz(p) for p in opcao.split()} <= {_raiz(p) for p in termo.split()},
        lambda opcao: {_raiz(p) for p in termo.split()} <= {_raiz(p) for p in opcao.split()},
    ):
        achadas = [opcao for opcao in opcoes if combina(normalizar_texto(opcao))]
        if achadas:
            return achadas
    raise ValueError(f"“{valor}” não existe neste campo. Valores aceitos: {', '.join(opcoes)}.")


def condicao_texto(coluna, operador: str, valor: str):
    texto = texto_normal(coluna)
    termo = normalizar_texto(valor)
    if operador == "igual":
        return texto == termo
    if operador == "diferente":
        return or_(coluna.is_(None), texto != termo)
    if operador == "começa_com":
        return texto.startswith(termo, autoescape=True)
    condicao = None
    for palavra in termo.split():
        parte = texto.contains(palavra, autoescape=True)
        condicao = parte if condicao is None else condicao & parte
    return condicao


def condicao_vazio(coluna, *, texto: bool):
    from sqlalchemy import func
    return or_(coluna.is_(None), func.trim(coluna) == "") if texto else coluna.is_(None)


def condicao_numero(coluna, operador: str, valor: str):
    n = ler_numero(valor)
    return {
        "igual": lambda: coluna == n, "diferente": lambda: or_(coluna.is_(None), coluna != n),
        "maior_que": lambda: coluna > n, "menor_que": lambda: coluna < n,
        "no_minimo": lambda: coluna >= n, "no_maximo": lambda: coluna <= n,
    }[operador]()


def inicio_do_dia(dia: date) -> datetime:
    return datetime(dia.year, dia.month, dia.day, tzinfo=ZoneInfo(FUSO_INVENTARIO)).astimezone(timezone.utc)


def condicao_data(coluna, operador: str, valor: str, *, com_hora: bool):
    from datetime import timedelta
    dia = ler_data(valor)
    limite = inicio_do_dia if com_hora else (lambda d: d)
    seguinte = dia + timedelta(days=1)
    if operador == "igual":
        return (coluna >= limite(dia)) & (coluna < limite(seguinte))
    return {
        "desde": lambda: coluna >= limite(dia), "antes_de": lambda: coluna < limite(dia),
        "ate": lambda: coluna < limite(seguinte), "depois_de": lambda: coluna >= limite(seguinte),
    }[operador]()


def tem_hora(coluna) -> bool:
    return isinstance(coluna.type, DateTime) and not isinstance(coluna.type, Date)


# O modelo troca os nomes entre datas e números. A intenção é a mesma.
_PARA_DATA = {"maior_que": "depois_de", "menor_que": "antes_de", "no_minimo": "desde", "no_maximo": "ate"}
_PARA_NUMERO = {"depois_de": "maior_que", "antes_de": "menor_que", "desde": "no_minimo", "ate": "no_maximo"}


def ajustar_operador(operador: str, tipo: str) -> str:
    """Operador equivalente para o tipo do campo, ou erro que o modelo consegue corrigir."""
    if operador in {"vazio", "preenchido"}:
        return operador
    if tipo in {"data", "numero"}:
        operador = (_PARA_DATA if tipo == "data" else _PARA_NUMERO).get(operador, operador)
        aceitos = {"igual", *(_PARA_DATA.values() if tipo == "data" else (*_PARA_NUMERO.values(), "diferente"))}
        if operador not in aceitos:
            raise ValueError(f"Este campo é {'uma data' if tipo == 'data' else 'um número'}. Use {', '.join(sorted(aceitos))}.")
        return operador
    if operador not in {"igual", "diferente", "contém", "começa_com"}:
        raise ValueError("Limites se aplicam só a números e datas. Use igual, diferente ou contém.")
    return operador if tipo == "texto" or operador == "diferente" else "igual"


def chave_versao(versao: str | None) -> tuple[int, ...]:
    return tuple(int(parte) for parte in re.findall(r"\d+", versao or ""))


def limpar_versao(versao: str) -> str:
    """"v120.x" e "versão 120.*" pedem a família 120."""
    return re.sub(r"(?:\.(?:x|\*))+$", "", re.sub(r"^(?:versao|version|v)\.?\s*(?=\d)", "", normalizar_texto(versao)))


def versao_atende(versao: str | None, comparacao: str, pedida: str) -> bool:
    atual, alvo = chave_versao(versao), chave_versao(pedida)
    if not atual or not alvo:
        return False
    familia = atual[:len(alvo)] + (0,) * (len(alvo) - len(atual))
    return {"anterior_a": familia < alvo, "ate": familia <= alvo,
            "a_partir_de": familia >= alvo, "acima_de": familia > alvo}[comparacao]


def valor_legivel(valor):
    """Valor pronto para a tela, no formato brasileiro."""
    if isinstance(valor, datetime):
        instante = valor if valor.tzinfo else valor.replace(tzinfo=timezone.utc)
        return instante.astimezone(ZoneInfo(FUSO_INVENTARIO)).strftime("%d/%m/%Y %H:%M")
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, Enum):
        return str(valor.value).replace("_", " ")
    if isinstance(valor, bool):
        return "Sim" if valor else "Não"
    if isinstance(valor, Decimal):
        return str(valor).replace(".", ",")
    return valor


def numero_legivel(valor: float | int | Decimal | None, casas: int = 2) -> str:
    if valor is None:
        return "sem valor"
    texto = f"{float(valor):,.{casas}f}".rstrip("0").rstrip(".") if casas else f"{float(valor):,.0f}"
    return texto.replace(",", "_").replace(".", ",").replace("_", ".")
