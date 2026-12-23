"""Campos que a pessoa cria no próprio relatório: tempo entre datas, conta e texto junto.

O campo calculado só usa campos do assunto, e quem não vê a origem também não vê
o resultado. A pessoa escolhe opções; nenhum texto digitado vira consulta.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Float, Integer, String, case, cast, func, literal
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement

from app.services import relatorios_filtros as rf
from app.services.filtros_ia import FUSO_INVENTARIO, tem_hora
from app.services.relatorios_assuntos import Campo

GRUPO = "Campos calculados"
MAX_CALCULADOS = 10


class Calculado(BaseModel):
    """`a` e `b` são campos do assunto. Num tempo, vazio quer dizer hoje."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    id: str = Field(pattern=r"^calc_\d{1,3}$")
    nome: str = Field(min_length=1, max_length=60)
    tipo: Literal["tempo", "conta", "texto"]
    a: str | None = Field(default=None, max_length=60)
    b: str | None = Field(default=None, max_length=60)
    unidade: Literal["dias", "meses", "anos"] = "anos"
    op: Literal["mais", "menos", "vezes", "dividido"] = "mais"
    numero: float | None = Field(default=None, ge=-1e9, le=1e9)

    @field_validator("nome")
    @classmethod
    def _nome(cls, v: str) -> str:
        limpo = " ".join(v.split())
        if not limpo:
            raise ValueError("Dê um nome ao campo.")
        return limpo


# --- Datas como texto AAAA-MM-DD, no horário de Brasília ----------------------

class dia_de(FunctionElement):
    type = String()
    inherit_cache = True


@compiles(dia_de)
def _dia_padrao(elemento, compilador, **kw):
    coluna, = elemento.clauses
    fuso = ", '-3 hours'" if tem_hora(coluna) else ""
    return f"strftime('%Y-%m-%d', {compilador.process(coluna, **kw)}{fuso})"


@compiles(dia_de, "postgresql")
def _dia_postgres(elemento, compilador, **kw):
    coluna, = elemento.clauses
    valor = compilador.process(coluna, **kw)
    if tem_hora(coluna):
        valor = f"CAST({valor} AS TIMESTAMP WITH TIME ZONE) AT TIME ZONE '{FUSO_INVENTARIO}'"
    return f"to_char({valor}, 'YYYY-MM-DD')"


class dias_ate(FunctionElement):
    """Dias do primeiro ao segundo dia."""

    type = Integer()
    inherit_cache = True


@compiles(dias_ate)
def _dias_padrao(elemento, compilador, **kw):
    de, ate = (compilador.process(c, **kw) for c in elemento.clauses)
    return f"CAST(julianday({ate}) - julianday({de}) AS INTEGER)"


@compiles(dias_ate, "postgresql")
def _dias_postgres(elemento, compilador, **kw):
    de, ate = (compilador.process(c, **kw) for c in elemento.clauses)
    return f"(CAST({ate} AS DATE) - CAST({de} AS DATE))"


def _meses_completos(de, ate):
    def parte(dia, inicio: int, tamanho: int):
        return cast(func.substr(dia, inicio, tamanho), Integer)
    meses = (parte(ate, 1, 4) - parte(de, 1, 4)) * 12 + parte(ate, 6, 2) - parte(de, 6, 2)
    return meses - case((parte(ate, 9, 2) < parte(de, 9, 2), 1), else_=0)


def _tempo(calc: Calculado, a: Campo | None, b: Campo | None) -> Campo:
    if a is None and b is None:
        raise HTTPException(422, f"Escolha ao menos uma data para “{calc.nome}”.")

    def dia(campo: Campo | None, c):
        if campo is None:
            return cast(literal(rf.hoje(c.agora).isoformat()), String)
        coluna = campo.expressao(c)
        return func.nullif(coluna, "") if campo.data_em_texto else dia_de(coluna)

    def expressao(c):
        de, ate = dia(a, c), dia(b, c)
        if calc.unidade == "dias":
            return dias_ate(de, ate)
        # De trás para a frente o tempo é negativo: um ano atrasado aparece como -1 ano.
        meses = case((ate < de, -_meses_completos(ate, de)), else_=_meses_completos(de, ate))
        return meses if calc.unidade == "meses" else cast(meses // 12, Integer)

    return Campo(calc.nome, GRUPO, expressao, "numero", unidade=calc.unidade, agrupavel=calc.unidade != "dias")


def _conta(calc: Calculado, a: Campo, b: Campo | None) -> Campo:
    if b is None and calc.numero is None:
        raise HTTPException(422, f"Escolha o segundo campo ou digite um número para “{calc.nome}”.")
    soma = calc.op in {"mais", "menos"}
    if b is not None and soma and a.unidade != b.unidade:
        raise HTTPException(422, f"“{calc.nome}” soma ou subtrai valores de tipos diferentes: {a.rotulo} e {b.rotulo}.")
    if b is None and calc.op == "dividido" and calc.numero == 0:
        raise HTTPException(422, f"“{calc.nome}” não pode dividir por zero.")

    def expressao(c):
        x = cast(a.expressao(c), Float)
        y = cast(b.expressao(c), Float) if b is not None else cast(literal(calc.numero), Float)
        return {"mais": lambda: x + y, "menos": lambda: x - y, "vezes": lambda: x * y, "dividido": lambda: x / func.nullif(y, 0)}[calc.op]()

    unidade, outra = a.unidade, b.unidade if b is not None else ""
    if not soma and outra:
        # Reais por real é um número puro; o resto fica com a unidade que sobrar.
        unidade = "" if calc.op == "dividido" else unidade or outra
    # Somar uma divisão entre dois campos não diz nada: 10/2 + 6/3 não é 16/5.
    somar = {"mais": a.somar and (b is None or b.somar), "menos": a.somar and (b is None or b.somar),
             "vezes": a.somar or bool(b and b.somar), "dividido": a.somar and b is None}[calc.op]
    return Campo(calc.nome, GRUPO, expressao, "numero", unidade=unidade, somar=somar, agrupavel=False)


def _texto(calc: Calculado, a: Campo, b: Campo) -> Campo:
    def expressao(c):
        x, y = (func.nullif(func.trim(campo.expressao(c)), "") for campo in (a, b))
        return func.coalesce(x + " - " + y, x, y)
    return Campo(calc.nome, GRUPO, expressao, agrupavel=False, so_coluna=True)


_ACEITA = {"tempo": ({"data"}, "uma data"), "conta": ({"numero"}, "um número"), "texto": ({"texto", "versao"}, "um texto")}


def campos_calculados(calculados: list[Calculado], campos: dict[str, Campo]) -> dict[str, Campo]:
    """Os campos calculados que ainda dá para montar. Sem a origem, o campo fica de fora, com aviso."""
    saida: dict[str, Campo] = {}
    for calc in calculados:
        if calc.id in saida:
            raise HTTPException(422, "Dois campos calculados têm o mesmo código. Exclua um deles e crie de novo.")
        origem: dict[str, Any] = {nome: campos.get(nome) for nome in (calc.a, calc.b) if nome}
        if None in origem.values():
            continue
        tipos, nome_do_tipo = _ACEITA[calc.tipo]
        if errado := next((c for c in origem.values() if c.tipo not in tipos or c.so_filtro), None):
            raise HTTPException(422, f"“{calc.nome}” precisa de {nome_do_tipo}, e {errado.rotulo} não é.")
        a, b = origem.get(calc.a), origem.get(calc.b)
        if calc.tipo == "tempo":
            campo = _tempo(calc, a, b)
        elif a is None or (calc.tipo == "texto" and b is None):
            raise HTTPException(422, f"Escolha os campos de “{calc.nome}”.")
        else:
            campo = _conta(calc, a, b) if calc.tipo == "conta" else _texto(calc, a, b)
        # Quem não vê a origem não vê o resultado.
        saida[calc.id] = replace(campo, origem=tuple(origem.items()))
    return saida
