"""Tela inicial personalizada: as telas e os blocos que cada pessoa escolheu ver.

A arrumação (quais telas e blocos, em que ordem, tamanho e opções) fica na conta,
e vale em qualquer computador. Os números de todos os blocos vêm num pedido só.
"""
from __future__ import annotations

import json
import secrets
from datetime import date, datetime, timezone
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
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.core.planta import planta_ativa_obrigatoria
from app.database import get_db
from app.models.core import Usuario
from app.models.enums import Dominio
from app.services import blocos_inicio, montador, paginas_tv

router = APIRouter(prefix="/inicio/tela", tags=["inicio"])

MAXIMO_DE_BLOCOS = 40
MAXIMO_DE_TELAS = 8
MAXIMO_NA_TV = 16
MAXIMO_GUARDADO = 30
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
    # Aviso no sino quando o número passa do limite escolhido.
    avisar: bool | None = None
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


class PaginaDaTV(BaseModel):
    """A página de outro sistema passando na TV, como uma das telas."""

    model_config = ConfigDict(extra="forbid")

    nome: _texto(40, 1)
    url: paginas_tv.Endereco
    # O que o Nexus mostra em volta dela.
    em_volta: Literal["nada", "topo", "rodape", "tudo"] = "nada"
    zoom: int = Field(default=100, ge=50, le=200)
    # De quantos em quantos minutos abre de novo (0 = nunca).
    recarregar: int = Field(default=30, ge=0, le=1440)


class TelaDaTV(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Chave
    segundos: int = Field(default=30, ge=5, le=600)
    # Como os blocos se arrumam na TV, sem mexer na tela de quem montou.
    modelo: Literal["montada", "painel", "destaque", "quadros", "um"] = "montada"
    tema: Literal["aurora", "claro", "noite", "brasa", "branco"] = "aurora"
    pagina: PaginaDaTV | None = None


class TV(BaseModel):
    """O modo TV: quais telas passam, em que ordem, e o jeito de mostrar."""

    model_config = ConfigDict(extra="forbid")

    telas: list[TelaDaTV] = Field(min_length=1, max_length=MAXIMO_NA_TV)
    dia_noite: bool = False
    letra: Literal["normal", "grande", "enorme"] = "normal"
    efeito: Literal["nenhum", "suave", "deslizar"] = "suave"
    relogio: bool = True
    rodape: bool = True
    # É uma tela na parede: nome de pessoa só aparece se quem montou pedir.
    pessoas: bool = False
    valores: bool = True
    parar: bool = False


class Guardar(BaseModel):
    nome: _texto(120, 1)
    bloco: Bloco


class Enviar(Guardar):
    para: _texto(160, 1)


class Filtro(BaseModel):
    """O filtro geral: vale para todos os blocos que têm a informação."""

    model_config = ConfigDict(extra="forbid")

    departamento: Annotated[str, StringConstraints(min_length=1, max_length=160)] | None = None
    periodo: Literal["mes", "ano", "30_dias", "12_meses"] | None = None


class Pedido(BaseModel):
    blocos: Blocos
    filtro: Filtro = Filtro()
    esconder_pessoas: bool = False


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


def _ler(texto: str | None) -> dict:
    """O que está gravado na conta: `telas`, `tv`, `guardados` e `recebidos`.

    No começo havia uma tela só, guardada como a lista dos blocos dela.
    """
    lido = json.loads(texto) if texto else {}
    if isinstance(lido, list):
        lido = {"telas": [{"id": "inicio", "blocos": lido}]}
    telas = [{**t, "blocos": None if t.get("blocos") is None else _validos(t["blocos"])} for t in lido.get("telas") or PADRAO]
    return {"telas": telas, "tv": lido.get("tv"),
            **{lista: [{**g, "bloco": v[0]} for g in lido.get(lista, []) if (v := _validos([g["bloco"]]))] for lista in ("guardados", "recebidos")}}


def _gravar(db: Session, user: Usuario, **mudancas) -> None:
    """Troca só o que mudou. Uma função recebe o que está gravado agora e devolve o novo.

    A linha fica presa até gravar: um colega pode estar enviando um bloco neste momento.
    """
    db.refresh(user, attribute_names=["tela_inicial"], with_for_update=True)
    atual = _ler(user.tela_inicial)
    novo = {k: v for k, v in {**atual, **{k: v(atual[k]) if callable(v) else v for k, v in mudancas.items()}}.items() if v}
    if novo.get("telas") == PADRAO:
        del novo["telas"]
    user.tela_inicial = json.dumps(novo, ensure_ascii=False) if novo else None
    db.commit()


def _novo_id(letra: str) -> str:
    return letra + secrets.token_hex(6)


@router.get("")
def ver(db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    """As telas da conta (blocos `null` = a padrão), a TV, os blocos guardados e o que ela pode usar."""
    lido = _ler(user.tela_inicial)
    nomes = dict(db.execute(select(Usuario.id, Usuario.nome).where(Usuario.id.in_({r["de_id"] for r in lido["recebidos"]}))).all()) if lido["recebidos"] else {}
    return {**lido, "recebidos": [{"id": r["id"], "de": nomes.get(r["de_id"]), "em": r["em"], "nome": r["nome"], "bloco": r["bloco"]} for r in lido["recebidos"]],
            "disponiveis": blocos_inicio.disponiveis(user)}


@router.put("")
def salvar(body: Telas, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    """Guarda as telas de quem está usando. Não existe como mudar as de outra pessoa."""
    _gravar(db, user, telas=body.model_dump(mode="json", exclude_none=True)["telas"])
    return ver(db, user)


@router.put("/lista/{bloco_id}", status_code=204)
def salvar_lista(bloco_id: Chave, body: Itens, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> None:
    """Marcar um item de "Minha lista" grava só ela, sem mexer no resto da tela."""
    telas = _ler(user.tela_inicial)["telas"]
    alvo = next((b for t in telas for b in t["blocos"] or [] if b["id"] == bloco_id and b["tipo"] == "minha_lista"), None)
    if alvo is None:
        raise HTTPException(404, "Esta lista não está mais na sua tela.")
    alvo["opcoes"]["itens"] = [i.model_dump() for i in body]
    _gravar(db, user, telas=telas)


@router.delete("")
def voltar_ao_padrao(db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    """As telas voltam ao padrão. A TV e os blocos guardados continuam."""
    _gravar(db, user, telas=PADRAO)
    return ver(db, user)


@router.put("/tv")
def salvar_tv(body: TV, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    _gravar(db, user, tv=body.model_dump(mode="json", exclude_none=True))
    return ver(db, user)


@router.post("/guardados")
def guardar(body: Guardar, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    """Guarda um bloco pronto, para usar de novo em qualquer tela."""
    if len(_ler(user.tela_inicial)["guardados"]) >= MAXIMO_GUARDADO:
        raise HTTPException(409, f"O limite é de {MAXIMO_GUARDADO} blocos guardados. Tire um para guardar outro.")
    novo = {"id": _novo_id("g"), **body.model_dump(mode="json", exclude_none=True)}
    _gravar(db, user, guardados=lambda atuais: [*atuais, novo])
    return ver(db, user)


@router.delete("/{lista}/{item_id}")
def tirar_da_lista(lista: Literal["guardados", "recebidos"], item_id: Chave, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    _gravar(db, user, **{lista: lambda atuais: [g for g in atuais if g["id"] != item_id]})
    return ver(db, user)


@router.post("/enviar", status_code=204)
def enviar(body: Enviar, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> None:
    """Manda uma cópia do bloco para um colega. Vai só a montagem: os números são os que ele pode ver.

    A pessoa é achada pelo e-mail ou login exatos; o sistema não lista quem tem conta.
    """
    quem = body.para.lower()
    colega = db.scalar(select(Usuario).where(Usuario.ativo.is_(True), Usuario.deleted_at.is_(None),
                                             or_(func.lower(Usuario.email) == quem, func.lower(Usuario.login_ad) == quem)).limit(1))
    if colega is None:
        raise HTTPException(404, "Não encontramos ninguém com este e-mail ou login.")
    if colega.id == user.id:
        raise HTTPException(400, "Este é o seu próprio e-mail. Para usar de novo, guarde o bloco.")
    novo = {"id": _novo_id("r"), "de_id": user.id, "em": datetime.now(timezone.utc).isoformat(), "nome": body.nome,
            "bloco": body.bloco.model_dump(mode="json", exclude_none=True)}
    # Os mais antigos saem: ninguém consegue encher a conta de outra pessoa.
    _gravar(db, colega, recebidos=lambda atuais: [*atuais, novo][-MAXIMO_GUARDADO:])


@router.post("/dados")
def dados(body: Pedido, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
          planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict:
    """O conteúdo de cada bloco. É POST só porque a lista de blocos vai no corpo: não grava nada."""
    return blocos_inicio.montar(db, user, planta_id, body.blocos, body.filtro.departamento, body.filtro.periodo, body.esconder_pessoas)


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
