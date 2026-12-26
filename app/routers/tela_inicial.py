"""Tela inicial personalizada: as telas e os blocos que cada pessoa escolheu ver.

A arrumação (quais telas e blocos, em que ordem, tamanho e opções) fica na conta,
e vale em qualquer computador. Os números de todos os blocos vêm num pedido só.
"""
from __future__ import annotations

import json
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
)
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.core.planta import planta_ativa_obrigatoria
from app.database import get_db
from app.models.core import Usuario
from app.models.enums import Dominio
from app.services import blocos_inicio, montador

router = APIRouter(prefix="/inicio/tela", tags=["inicio"])

MAXIMO_DE_BLOCOS = 40
MAXIMO_DE_TELAS = 8
Chave = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,40}$")]


def _texto(maximo: int, minimo: int = 0):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=minimo, max_length=maximo)]


class ItemDaLista(BaseModel):
    model_config = ConfigDict(extra="forbid")

    texto: _texto(200, 1)
    feito: bool = False


Itens = Annotated[list[ItemDaLista], Field(max_length=60)]


class Botao(BaseModel):
    """Abre uma tela do sistema ou um endereço da internet ou da rede."""

    model_config = ConfigDict(extra="forbid")

    nome: _texto(40)
    tela: Chave | None = None
    url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500, pattern=r"^https?://[^\s/]\S*$")] | None = None


class Numero(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nome: _texto(60) | None = None
    inventario: Dominio | None = None
    montagem: montador.Montagem


class Opcoes(BaseModel):
    """Tudo o que se escolhe num bloco. Cada tipo usa só as suas."""

    model_config = ConfigDict(extra="forbid")

    inventario: Dominio | None = None
    separar: Literal["inventario", "status", "departamento", "planta", "categoria"] | None = None
    formato: Literal["numero", "barras", "rosca", "lista", "linha", "cartoes", "toner", "alertas", "tabela", "resumo", "semana",
                     "medidor", "colunas", "empilhado", "mapa", "calendario"] | None = None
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
    # O bloco "Monte o seu".
    montagem: montador.Montagem | None = None
    # Botão para resolver na própria lista (devolver, concluir, aprovar).
    agir: bool | None = None
    # Os blocos livres: o que a pessoa escreveu ou juntou.
    texto: _texto(2000) | None = None
    itens: Itens | None = None
    botoes: list[Botao] | None = Field(default=None, max_length=12)
    numeros: list[Numero] | None = Field(default=None, max_length=6)
    ate: date | None = None


class Aparencia(BaseModel):
    """O jeito do bloco. O que não foi escolhido segue o tema."""

    model_config = ConfigDict(extra="forbid")

    cor: Literal["verde", "azul", "roxo", "rosa", "laranja", "vermelho", "turquesa", "cinza"] | None = None
    icone: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_]{1,40}$")] | None = None
    fundo: Literal["faixa", "colorido", "sem"] | None = None
    numero: Literal["pequeno", "grande"] | None = None
    espaco: Literal["junto", "folgado"] | None = None
    esconder: list[Literal["titulo", "texto", "seta"]] | None = Field(default=None, max_length=3)


class Bloco(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Chave
    tipo: Literal[tuple(blocos_inicio.TIPOS)]
    largura: int = Field(ge=2, le=12)
    altura: int = Field(ge=1, le=12)
    nome: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] | None = None
    opcoes: Opcoes = Opcoes()
    aparencia: Aparencia | None = None


Blocos = Annotated[list[Bloco], Field(max_length=MAXIMO_DE_BLOCOS)]


class Tela(BaseModel):
    """Uma aba da tela inicial. Sem blocos (`null`), é a padrão do sistema."""

    model_config = ConfigDict(extra="forbid")

    id: Chave
    nome: _texto(40) | None = None
    blocos: Blocos | None = None


class Telas(BaseModel):
    telas: list[Tela] = Field(min_length=1, max_length=MAXIMO_DE_TELAS)

    @field_validator("telas")
    @classmethod
    def sem_repetir(cls, telas: list[Tela]) -> list[Tela]:
        if len({t.id for t in telas}) != len(telas):
            raise ValueError("Há telas repetidas.")
        return telas


class Filtro(BaseModel):
    """O filtro geral: vale para todos os blocos que têm a informação."""

    model_config = ConfigDict(extra="forbid")

    departamento: Annotated[str, StringConstraints(min_length=1, max_length=160)] | None = None
    periodo: Literal["mes", "ano", "30_dias", "12_meses"] | None = None


class Pedido(BaseModel):
    blocos: Blocos
    filtro: Filtro = Filtro()


class Detalhe(BaseModel):
    """Uma parte de um bloco montado: a fatia, a coluna ou o número clicado."""

    montagem: montador.Montagem
    inventario: Dominio | None = None
    grupo: list[Annotated[str, StringConstraints(max_length=300)] | None] = Field(default_factory=list, max_length=2)
    filtro: Filtro = Filtro()


PADRAO = [{"id": "inicio", "blocos": None}]


def _validos(blocos: list) -> list[dict]:
    """Um bloco que não existe mais sai, sem derrubar os outros."""
    saida = []
    for bruto in blocos:
        try:
            saida.append(Bloco.model_validate(bruto).model_dump(mode="json", exclude_none=True))
        except ValidationError:
            continue
    return saida


def _ler(texto: str | None) -> list[dict]:
    """As telas gravadas. Antes havia uma só, guardada como a lista dos blocos dela."""
    if not texto:
        return PADRAO
    lido = json.loads(texto)
    telas = [{"id": "inicio", "blocos": lido}] if isinstance(lido, list) else lido["telas"]
    return [{**t, "blocos": None if t.get("blocos") is None else _validos(t["blocos"])} for t in telas]


def _gravar(db: Session, user: Usuario, telas: list[dict]) -> None:
    user.tela_inicial = json.dumps({"telas": telas}, ensure_ascii=False)
    db.commit()


@router.get("")
def ver(db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    """As telas da conta (blocos `null` = a padrão) e os blocos que ela pode usar."""
    return {"telas": _ler(user.tela_inicial), "disponiveis": blocos_inicio.disponiveis(user)}


@router.put("")
def salvar(body: Telas, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    """Guarda as telas de quem está usando. Não existe como mudar as de outra pessoa."""
    _gravar(db, user, body.model_dump(mode="json", exclude_none=True)["telas"])
    return ver(db, user)


@router.put("/lista/{bloco_id}", status_code=204)
def salvar_lista(bloco_id: Chave, body: Itens, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> None:
    """Marcar um item de "Minha lista" grava só ela, sem mexer no resto da tela."""
    telas = _ler(user.tela_inicial)
    alvo = next((b for t in telas for b in t["blocos"] or [] if b["id"] == bloco_id and b["tipo"] == "minha_lista"), None)
    if alvo is None:
        raise HTTPException(404, "Esta lista não está mais na sua tela.")
    alvo["opcoes"]["itens"] = [i.model_dump() for i in body]
    _gravar(db, user, telas)


@router.delete("")
def voltar_ao_padrao(db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    user.tela_inicial = None
    db.commit()
    return ver(db, user)


@router.post("/dados")
def dados(body: Pedido, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
          planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict:
    """O conteúdo de cada bloco. É POST só porque a lista de blocos vai no corpo: não grava nada."""
    return blocos_inicio.montar(db, user, planta_id, body.blocos, body.filtro.departamento, body.filtro.periodo)


@router.get("/montador")
def catalogo_do_montador(user: Usuario = Depends(get_current_user)) -> list[dict]:
    """O que a conta pode usar no "Monte o seu bloco"."""
    return montador.catalogo(user)


@router.get("/montador/valores")
def valores_do_montador(assunto: Literal[tuple(montador.ASSUNTOS)], campo: Chave, db: Session = Depends(get_db),
                        user: Usuario = Depends(get_current_user), planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> list[str]:
    return montador.valores(db, user, planta_id, assunto, campo)


@router.post("/montador/itens")
def itens_do_montador(body: Detalhe, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
                      planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict:
    """Os registros por trás do que foi clicado. É POST só porque a montagem vai no corpo."""
    return montador.detalhar(db, user, planta_id, body.montagem, body.inventario.value if body.inventario else None, body.grupo,
                             body.filtro.departamento, body.filtro.periodo)
