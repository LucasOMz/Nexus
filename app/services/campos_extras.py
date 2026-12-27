"""Campos extras do ativo: quais valem para ele e como o valor é guardado.

O valor fica em `Ativo.campos_extras`, pela chave do id do campo. O servidor
confere o que chega: campo que não vale para o ativo é descartado, o tipo é
convertido (número, data, sim/não) e a opção de lista precisa existir.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import String, cast, or_, select
from sqlalchemy.orm import Session

from app.models.core import Ativo, CampoExtra


def aplicaveis(db: Session, *, dominio: str | None, categoria_id: int | None, planta_id: int | None) -> list[CampoExtra]:
    """Os campos que aparecem na ficha de um ativo deste inventário, categoria e planta."""
    q = db.query(CampoExtra).filter(CampoExtra.deleted_at.is_(None))
    if planta_id is not None:
        q = q.filter(or_(CampoExtra.planta_id.is_(None), CampoExtra.planta_id == planta_id))
    if dominio:
        q = q.filter(or_(CampoExtra.dominio.is_(None), CampoExtra.dominio == dominio))
    q = q.filter(or_(CampoExtra.categoria_id.is_(None), CampoExtra.categoria_id == categoria_id))
    return q.order_by(CampoExtra.ordem, CampoExtra.nome).all()


def condicoes_de_busca(db: Session) -> list:
    """O valor de cada campo pesquisável, em texto, para comparar com o que foi digitado."""
    return [cast(Ativo.campos_extras[str(campo_id)].as_string(), String) for campo_id in db.scalars(
        select(CampoExtra.id).where(CampoExtra.deleted_at.is_(None), CampoExtra.tipo.in_(("texto", "lista", "numero"))))]


def achado(ativo: Ativo, termo: str) -> str | None:
    """O valor que casou, para a busca mostrar por que o equipamento apareceu."""
    alvo = termo.strip().lower()
    return next((str(v) for v in (ativo.campos_extras or {}).values()
                 if not isinstance(v, bool) and v is not None and alvo and alvo in str(v).lower()), None)


def _converter(campo: CampoExtra, valor: Any) -> Any:
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None
    try:
        if campo.tipo == "numero":
            numero = float(str(valor).replace(",", "."))
            return int(numero) if numero.is_integer() else numero
        if campo.tipo == "data":
            return date.fromisoformat(str(valor)[:10]).isoformat()
        if campo.tipo == "sim_nao":
            if isinstance(valor, bool):
                return valor
            return str(valor).strip().lower() in ("1", "true", "sim", "s", "yes")
    except ValueError:
        raise HTTPException(400, f'O campo "{campo.nome}" espera {"um número" if campo.tipo == "numero" else "uma data"}.') from None
    texto = str(valor).strip()[:500]
    if campo.tipo == "lista" and texto not in (campo.opcoes or []):
        raise HTTPException(400, f'"{texto}" não é uma opção do campo "{campo.nome}".')
    return texto


def validar(db: Session, valores: dict | None, *, dominio: str | None, categoria_id: int | None,
            planta_id: int | None) -> dict | None:
    """O que gravar em `Ativo.campos_extras`. Recusa obrigatório vazio."""
    valores = valores or {}
    saida: dict[str, Any] = {}
    for campo in aplicaveis(db, dominio=dominio, categoria_id=categoria_id, planta_id=planta_id):
        valor = _converter(campo, valores.get(str(campo.id)))
        if valor is None:
            if campo.obrigatorio:
                raise HTTPException(400, f'Preencha o campo "{campo.nome}".')
            continue
        saida[str(campo.id)] = valor
    return saida or None
