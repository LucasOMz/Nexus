"""Tela inicial personalizada: os blocos que cada pessoa escolheu ver.

A arrumação (quais blocos, em que ordem, tamanho e opções) fica na conta, e vale
em qualquer computador. Os números de todos os blocos vêm num pedido só.
"""
from __future__ import annotations

import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.core.planta import planta_ativa_obrigatoria
from app.database import get_db
from app.models.core import Usuario
from app.models.enums import Dominio
from app.services import blocos_inicio

router = APIRouter(prefix="/inicio/tela", tags=["inicio"])

MAXIMO_DE_BLOCOS = 40
Chave = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,40}$")]


class Opcoes(BaseModel):
    """Tudo o que se escolhe num bloco. Cada tipo usa só as suas."""

    model_config = ConfigDict(extra="forbid")

    inventario: Dominio | None = None
    separar: Literal["inventario", "status", "departamento", "planta", "categoria"] | None = None
    formato: Literal["numero", "barras", "rosca", "lista", "linha", "cartoes", "toner", "alertas", "tabela", "resumo", "semana"] | None = None
    dias: Literal[30, 60, 90] | None = None
    meses: Literal[6, 12] | None = None
    # Quais itens aparecem ("alerta": só os que pedem ação) e o que mostrar de cada um.
    quais: Literal["todas", "alerta", "escolhidas"] | None = None
    ids: list[Annotated[int, Field(ge=1)]] | None = Field(default=None, max_length=200)
    mostrar: list[Chave] | None = Field(default=None, max_length=12)
    # Impressoras: abaixo de quantos por cento o toner é destacado.
    limite: int | None = Field(default=None, ge=1, le=100)
    atalhos: list[Chave] | None = Field(default=None, max_length=12)
    # Para onde o título leva. Vazio = não abre nada; ausente = o padrão do bloco.
    abrir: Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{0,40}$")] | None = None


class Bloco(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Chave
    tipo: Literal[tuple(blocos_inicio.TIPOS)]
    largura: int = Field(ge=2, le=12)
    altura: int = Field(ge=2, le=12)
    nome: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] | None = None
    opcoes: Opcoes = Opcoes()


class Tela(BaseModel):
    blocos: list[Bloco] = Field(max_length=MAXIMO_DE_BLOCOS)


def _ler(texto: str | None) -> list[dict] | None:
    """A tela gravada. Um bloco que não existe mais sai, sem derrubar os outros."""
    if not texto:
        return None
    blocos = []
    for bruto in json.loads(texto):
        try:
            blocos.append(Bloco.model_validate(bruto).model_dump(mode="json", exclude_none=True))
        except ValidationError:
            continue
    return blocos


@router.get("")
def ver(db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    """A tela da conta (`null` = a padrão) e os blocos que ela pode usar."""
    return {"blocos": _ler(user.tela_inicial), "disponiveis": blocos_inicio.disponiveis(user)}


@router.put("")
def salvar(body: Tela, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    """Guarda a tela de quem está usando. Não existe como mudar a de outra pessoa."""
    user.tela_inicial = json.dumps(body.model_dump(mode="json", exclude_none=True)["blocos"], ensure_ascii=False)
    db.commit()
    return ver(db, user)


@router.delete("")
def voltar_ao_padrao(db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    user.tela_inicial = None
    db.commit()
    return ver(db, user)


@router.post("/dados")
def dados(body: Tela, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
          planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict:
    """O conteúdo de cada bloco. É POST só porque a lista de blocos vai no corpo: não grava nada."""
    return blocos_inicio.montar(db, user, planta_id, body.blocos)
