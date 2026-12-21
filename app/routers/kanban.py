"""Kanban — buckets, atividades, checklist e responsáveis.

## Permissão

Tudo passa por `require_module("kanban")`, que é o mesmo mecanismo das
outras telas: o administrador libera o módulo no cadastro do usuário. Sem
ele, a rota responde 403 e o menu não mostra o ícone.

**Atribuir responsável é só do administrador** — é o que separa "eu organizo
minhas tarefas" de "eu distribuo tarefas para os outros".

## Escopo por planta

Bucket tem `planta_id`; atividade herda. `aplicar_filtro` garante que um
técnico da planta A não veja o quadro da B — a mesma regra de ativos.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, selectinload

from app.core.deps import get_current_user, require_admin, require_module
from app.core.planta import aplicar_filtro, exigir_planta, planta_ativa, planta_ativa_obrigatoria
from app.database import get_db
from app.models.core import Usuario
from app.models.kanban import Atividade, AtividadeItem, AtividadeResponsavel, Bucket

router = APIRouter(
    prefix="/kanban",
    tags=["kanban"],
    dependencies=[Depends(require_module("kanban"))],
)


# ---------------------------------------------------------------------------
# Saída
# ---------------------------------------------------------------------------


class ItemOut(BaseModel):
    id: int
    texto: str
    feito: bool
    ordem: int

    model_config = {"from_attributes": True}


class ResponsavelOut(BaseModel):
    usuario_id: int
    nome: str
    email: str


class AtividadeOut(BaseModel):
    id: int
    bucket_id: int
    titulo: str
    descricao: str | None = None
    ordem: int
    prazo: datetime | None = None
    data_inicio: datetime | None = None
    prioridade: str = "normal"
    progresso: int = 0
    etiquetas: list[str] = []
    aguardando: str | None = None
    concluida_em: datetime | None = None
    concluida: bool = False
    atrasada: bool = False
    total_itens: int = 0
    itens_feitos: int = 0
    itens: list[ItemOut] = []
    responsaveis: list[ResponsavelOut] = []


class BucketOut(BaseModel):
    id: int
    nome: str
    ordem: int
    cor: str | None = None
    conclui: bool = False
    atividades: list[AtividadeOut] = []



# ---------------------------------------------------------------------------
# Escopo por planta nas rotas que recebem um id
# ---------------------------------------------------------------------------
#
# O quadro já filtrava por planta, mas criar, editar, mover, concluir e
# excluir buscavam o registro só pelo id: quem conhecesse o número de uma
# tarefa de outra unidade conseguia alterá-la. Fora do escopo, a resposta é
# a mesma de "não existe" (404) — sem confirmar que o id é real.


def _etiquetas(texto: str | None) -> list[str]:
    return [e.strip() for e in (texto or "").split(",") if e.strip()]


def _juntar_etiquetas(lista: list[str]) -> str | None:
    """Sem repetidas (ignorando maiúsculas), sem vírgula dentro, 30 letras cada."""
    vistas: dict[str, str] = {}
    for e in lista:
        limpa = " ".join(e.replace(",", " ").split())[:30]
        if limpa and limpa.lower() not in vistas:
            vistas[limpa.lower()] = limpa
    return ", ".join(vistas.values()) or None


def _bucket(db: Session, planta_id: int | None, bucket_id: int) -> Bucket | None:
    bucket = db.get(Bucket, bucket_id)
    if bucket is None or (planta_id is not None and bucket.planta_id != planta_id):
        return None
    return bucket


def _atividade(db: Session, planta_id: int | None, atividade_id: int) -> Atividade | None:
    atividade = db.get(Atividade, atividade_id)
    if atividade is None or _bucket(db, planta_id, atividade.bucket_id) is None:
        return None
    return atividade


def _item(db: Session, planta_id: int | None, item_id: int) -> AtividadeItem | None:
    item = db.get(AtividadeItem, item_id)
    if item is None or _atividade(db, planta_id, item.atividade_id) is None:
        return None
    return item


def _nome_de_conclusao(nome: str) -> bool:
    """O mesmo critério da migração: "Concluído", "Concluídas", "Finalizado", "Feito"."""
    n = nome.strip().lower()
    return n.startswith(("conclu", "finaliz")) or n == "feito"


def _coluna_de_conclusao(db: Session, bucket: Bucket) -> Bucket | None:
    """A coluna de concluídas da mesma planta do bucket, se houver."""
    return (
        db.query(Bucket)
        .filter(Bucket.planta_id == bucket.planta_id, Bucket.conclui.is_(True),
                Bucket.arquivado_em.is_(None), Bucket.deleted_at.is_(None))
        .order_by(Bucket.ordem, Bucket.id).first()
    )


def _primeira_coluna_aberta(db: Session, bucket: Bucket) -> Bucket | None:
    """Para onde volta o cartão reaberto: a primeira coluna que não é a de concluídas."""
    return (
        db.query(Bucket)
        .filter(Bucket.planta_id == bucket.planta_id, Bucket.conclui.is_(False),
                Bucket.arquivado_em.is_(None), Bucket.deleted_at.is_(None))
        .order_by(Bucket.ordem, Bucket.id).first()
    )


def _colocar(db: Session, atividade: Atividade, destino: Bucket, *, no_topo: bool) -> None:
    """Põe o cartão no topo ou no fim de outra coluna, fechando o buraco na de origem."""
    origem = atividade.bucket_id
    irmaos = (db.query(Atividade)
              .filter(Atividade.bucket_id == destino.id, Atividade.id != atividade.id)
              .order_by(Atividade.ordem, Atividade.id).all())
    atividade.bucket_id = destino.id
    irmaos.insert(0 if no_topo else len(irmaos), atividade)
    for posicao, item in enumerate(irmaos):
        item.ordem = posicao
    db.flush()
    if origem != destino.id:
        _renumerar(db, origem)


def _definir_conclusao(db: Session, atividade: Atividade, concluida: bool) -> None:
    """Conclui ou reabre, e leva o cartão para a coluna que combina.

    Concluir manda para o topo da coluna de concluídas (a mais recente
    primeiro). Reabrir quem está nela devolve para a primeira coluna. Sem
    coluna de concluídas na planta, só muda a marca, como antes.
    """
    if concluida == (atividade.concluida_em is not None):
        return
    atividade.concluida_em = datetime.now(timezone.utc) if concluida else None
    bucket = db.get(Bucket, atividade.bucket_id)
    if concluida:
        destino = _coluna_de_conclusao(db, bucket)
        if destino is not None and destino.id != bucket.id:
            _colocar(db, atividade, destino, no_topo=True)
    elif bucket.conclui:
        destino = _primeira_coluna_aberta(db, bucket)
        if destino is not None:
            _colocar(db, atividade, destino, no_topo=False)


def _seguir_coluna(atividade: Atividade, origem: Bucket | None, destino: Bucket) -> None:
    """Depois de mover: entrar na coluna de concluídas conclui; sair dela reabre."""
    if destino.conclui and atividade.concluida_em is None:
        atividade.concluida_em = datetime.now(timezone.utc)
    elif not destino.conclui and origem is not None and origem.conclui and atividade.concluida_em is not None:
        atividade.concluida_em = None


def _serializar(atividade: Atividade, nomes: dict[int, tuple[str, str]]) -> AtividadeOut:
    return AtividadeOut(
        id=atividade.id,
        bucket_id=atividade.bucket_id,
        titulo=atividade.titulo,
        descricao=atividade.descricao,
        ordem=atividade.ordem,
        prazo=atividade.prazo,
        data_inicio=atividade.data_inicio,
        prioridade=atividade.prioridade or "normal",
        progresso=atividade.progresso or 0,
        etiquetas=_etiquetas(atividade.etiquetas),
        aguardando=atividade.aguardando,
        concluida_em=atividade.concluida_em,
        concluida=atividade.concluida,
        atrasada=atividade.atrasada,
        total_itens=atividade.total_itens,
        itens_feitos=atividade.itens_feitos,
        itens=[
            ItemOut(id=i.id, texto=i.texto, feito=i.feito, ordem=i.ordem)
            for i in sorted(atividade.itens, key=lambda x: (x.ordem, x.id))
        ],
        responsaveis=[
            ResponsavelOut(
                usuario_id=r.usuario_id,
                nome=nomes.get(r.usuario_id, ("", ""))[0],
                email=nomes.get(r.usuario_id, ("", ""))[1],
            )
            for r in atividade.responsaveis
        ],
    )


# ---------------------------------------------------------------------------
# Quadro
# ---------------------------------------------------------------------------


@router.get("", response_model=list[BucketOut])
def quadro(
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa),
) -> list[BucketOut]:
    """O quadro inteiro: buckets com as atividades dentro."""
    consulta = aplicar_filtro(db.query(Bucket), Bucket, planta_id).filter(
        Bucket.arquivado_em.is_(None)
    )
    buckets = (
        consulta.options(
            selectinload(Bucket.atividades).selectinload(Atividade.itens),
            selectinload(Bucket.atividades).selectinload(Atividade.responsaveis),
        )
        .order_by(Bucket.ordem, Bucket.id)
        .all()
    )

    # Nomes dos responsáveis numa consulta só — evita N+1.
    ids = {r.usuario_id for b in buckets for a in b.atividades for r in a.responsaveis}
    nomes: dict[int, tuple[str, str]] = {}
    if ids:
        for u in db.query(Usuario).filter(Usuario.id.in_(ids)).all():
            nomes[u.id] = (u.nome, u.email)

    return [
        BucketOut(
            id=b.id,
            nome=b.nome,
            ordem=b.ordem,
            cor=b.cor,
            conclui=b.conclui,
            atividades=[
                _serializar(a, nomes)
                for a in sorted(b.atividades, key=lambda x: (x.ordem, x.id))
                if a.arquivada_em is None
            ],
        )
        for b in buckets
    ]


# ---------------------------------------------------------------------------
# Buckets
# ---------------------------------------------------------------------------


class BucketEntrada(BaseModel):
    nome: str = Field(min_length=1, max_length=80)
    cor: str | None = Field(default=None, max_length=20)


@router.post("/buckets", response_model=BucketOut)
def criar_bucket(
    entrada: BucketEntrada,
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa),
) -> BucketOut:
    destino = exigir_planta(db, planta_id, "criar bucket")
    ultimo = (
        db.query(Bucket.ordem).filter(Bucket.planta_id == destino)
        .order_by(Bucket.ordem.desc()).first()
    )
    nome = entrada.nome.strip()
    # Quem cria "Concluído" quer a coluna de concluídas: nasce marcada,
    # se a planta ainda não tem uma.
    ja_tem = db.query(Bucket.id).filter(
        Bucket.planta_id == destino, Bucket.conclui.is_(True), Bucket.arquivado_em.is_(None),
    ).first()
    bucket = Bucket(
        planta_id=destino,
        nome=nome,
        cor=entrada.cor,
        ordem=(ultimo[0] + 1) if ultimo else 0,
        conclui=not ja_tem and _nome_de_conclusao(nome),
    )
    db.add(bucket)
    db.commit()
    db.refresh(bucket)
    return BucketOut(id=bucket.id, nome=bucket.nome, ordem=bucket.ordem,
                     cor=bucket.cor, conclui=bucket.conclui, atividades=[])


class BucketPatch(BaseModel):
    """Edicao parcial: nome e cor sao independentes.

    `cor = ""` LIMPA a cor. Antes, `None` significava "nao mexer" e nao havia
    como remover uma cor escolhida por engano.
    """

    nome: str | None = Field(default=None, min_length=1, max_length=80)
    cor: str | None = Field(default=None, max_length=20)
    # Marca (ou desmarca) como a coluna de concluídas. Só uma por planta:
    # marcar esta tira a marca da anterior.
    conclui: bool | None = None


@router.patch("/buckets/{bucket_id}", response_model=BucketOut)
def editar_bucket(
    bucket_id: int,
    entrada: BucketPatch,
    db: Session = Depends(get_db),
    planta_id: int | None = Depends(planta_ativa),
    user: Usuario = Depends(get_current_user),
) -> BucketOut:
    bucket = _bucket(db, planta_id, bucket_id)
    if bucket is None:
        raise HTTPException(404, "Bucket não encontrado.")
    if entrada.nome is not None:
        bucket.nome = entrada.nome.strip()
    if entrada.cor is not None:
        bucket.cor = entrada.cor.strip() or None
    if entrada.conclui is not None and entrada.conclui != bucket.conclui:
        if entrada.conclui:
            db.query(Bucket).filter(Bucket.planta_id == bucket.planta_id, Bucket.id != bucket.id,
                                    Bucket.conclui.is_(True)).update({"conclui": False})
            # O que já está na coluna passa a contar como concluído.
            agora = datetime.now(timezone.utc)
            for a in bucket.atividades:
                if a.concluida_em is None and a.arquivada_em is None:
                    a.concluida_em = agora
        bucket.conclui = entrada.conclui
    db.commit()
    db.refresh(bucket)
    return BucketOut(id=bucket.id, nome=bucket.nome, ordem=bucket.ordem,
                     cor=bucket.cor, conclui=bucket.conclui, atividades=[])


@router.delete("/buckets/{bucket_id}")
def excluir_bucket(
    bucket_id: int,
    com_atividades: bool = False,
    db: Session = Depends(get_db),
    planta_id: int | None = Depends(planta_ativa),
    user: Usuario = Depends(get_current_user),
) -> dict:
    """Exclui uma coluna. Vazia, direto; com atividades, só com declaração.

    ## A trava

    Apagar um bucket leva as atividades junto (cascade). Sem `com_atividades`,
    o servidor **recusa** quando há itens dentro e devolve a contagem — o
    cliente usa esse número para montar a confirmação.

    Isso não substitui a confirmação na tela; impede que ela seja a **única**
    barreira. Bug de interface, duplo clique ou requisição manual param aqui.
    """
    bucket = _bucket(db, planta_id, bucket_id)
    if bucket is None:
        raise HTTPException(404, "Bucket não encontrado.")

    quantas = (
        db.query(Atividade)
        .filter(Atividade.bucket_id == bucket.id, Atividade.arquivada_em.is_(None))
        .count()
    )

    # Sem `com_atividades`, **arquiva** — a operação segura.
    if not com_atividades:
        agora = datetime.now(timezone.utc)
        bucket.arquivado_em = agora
        db.query(Atividade).filter(
            Atividade.bucket_id == bucket.id,
            Atividade.arquivada_em.is_(None),
        ).update({Atividade.arquivada_em: agora}, synchronize_session=False)
        db.commit()
        return {"ok": True, "arquivado": True, "atividades_arquivadas": quantas}

    # Com a declaração explícita, apaga de verdade.
    db.delete(bucket)
    db.commit()
    return {"ok": True, "arquivado": False, "atividades_excluidas": quantas}


class OrdemEntrada(BaseModel):
    ids: list[int] = Field(min_length=1)


@router.post("/buckets/ordem")
def reordenar_buckets(
    entrada: OrdemEntrada,
    db: Session = Depends(get_db),
    planta_id: int | None = Depends(planta_ativa),
    user: Usuario = Depends(get_current_user),
) -> dict:
    """Reescreve a ordem dos buckets conforme a lista recebida."""
    for posicao, bucket_id in enumerate(entrada.ids):
        bucket = _bucket(db, planta_id, bucket_id)
        if bucket is not None:
            bucket.ordem = posicao
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Atividades
# ---------------------------------------------------------------------------


class AtividadeEntrada(BaseModel):
    bucket_id: int
    titulo: str = Field(min_length=1, max_length=200)
    descricao: str | None = None
    prazo: datetime | None = None
    data_inicio: datetime | None = None
    # `Literal` barra valor inventado: sem isso, "urgentissimo" entraria e
    # o filtro simplesmente nao o encontraria, sem erro nenhum.
    prioridade: Literal["baixa", "normal", "alta", "urgente"] = "normal"
    progresso: int = Field(default=0, ge=0, le=100)
    # Ausente (None) na edição = não mexer: quem edita só o título não apaga
    # etiquetas nem a nota de espera. Lista vazia / texto vazio limpam.
    etiquetas: list[str] | None = Field(default=None, max_length=6)
    aguardando: str | None = Field(default=None, max_length=200)


@router.post("/atividades", response_model=AtividadeOut)
def criar_atividade(
    entrada: AtividadeEntrada,
    db: Session = Depends(get_db),
    planta_id: int | None = Depends(planta_ativa),
    user: Usuario = Depends(get_current_user),
) -> AtividadeOut:
    bucket = _bucket(db, planta_id, entrada.bucket_id)
    if bucket is None:
        raise HTTPException(404, "Bucket não encontrado.")

    ultimo = (
        db.query(Atividade.ordem).filter(Atividade.bucket_id == bucket.id)
        .order_by(Atividade.ordem.desc()).first()
    )
    atividade = Atividade(
        bucket_id=bucket.id,
        titulo=entrada.titulo.strip(),
        descricao=entrada.descricao,
        prazo=entrada.prazo,
        data_inicio=entrada.data_inicio,
        prioridade=entrada.prioridade,
        progresso=entrada.progresso,
        etiquetas=_juntar_etiquetas(entrada.etiquetas or []),
        aguardando=(entrada.aguardando or "").strip() or None,
        ordem=(ultimo[0] + 1) if ultimo else 0,
        criado_por_id=user.id,
        concluida_em=datetime.now(timezone.utc) if bucket.conclui else None,
    )
    db.add(atividade)
    db.commit()
    db.refresh(atividade)
    return _serializar(atividade, {})


@router.patch("/atividades/{atividade_id}", response_model=AtividadeOut)
def editar_atividade(
    atividade_id: int,
    entrada: AtividadeEntrada,
    db: Session = Depends(get_db),
    planta_id: int | None = Depends(planta_ativa),
    user: Usuario = Depends(get_current_user),
) -> AtividadeOut:
    atividade = _atividade(db, planta_id, atividade_id)
    if atividade is None:
        raise HTTPException(404, "Atividade não encontrada.")
    atividade.titulo = entrada.titulo.strip()
    atividade.descricao = entrada.descricao
    atividade.prazo = entrada.prazo
    atividade.data_inicio = entrada.data_inicio
    atividade.prioridade = entrada.prioridade
    atividade.progresso = entrada.progresso
    # O editor tem o campo "Bucket": trocar ali move o cartão para o fim da
    # coluna escolhida. Antes o valor chegava e era ignorado.
    if entrada.bucket_id != atividade.bucket_id:
        destino = _bucket(db, planta_id, entrada.bucket_id)
        if destino is None:
            raise HTTPException(404, "Bucket não encontrado.")
        origem = atividade.bucket_id
        ultimo = (db.query(Atividade.ordem).filter(Atividade.bucket_id == destino.id)
                  .order_by(Atividade.ordem.desc()).first())
        atividade.bucket_id = destino.id
        atividade.ordem = (ultimo[0] + 1) if ultimo else 0
        db.flush()
        _renumerar(db, origem)
        _seguir_coluna(atividade, db.get(Bucket, origem), destino)
    if entrada.etiquetas is not None:
        atividade.etiquetas = _juntar_etiquetas(entrada.etiquetas)
    if entrada.aguardando is not None:
        atividade.aguardando = entrada.aguardando.strip() or None
    db.commit()
    db.refresh(atividade)
    return _serializar(atividade, {})


class MoverEntrada(BaseModel):
    bucket_id: int
    # Índice desejado (0 = topo). Ignorado quando `antes_de_id` vem.
    ordem: int = 0
    # Soltar sobre um cartão: entra imediatamente antes dele.
    antes_de_id: int | None = None
    # Soltar no vazio da coluna: vai para o fim.
    no_fim: bool = False


def _renumerar(db: Session, bucket_id: int) -> None:
    """Reatribui 0..n-1 às atividades de um bucket, na ordem atual.

    Sem isto cada arraste deixa dois cartões com a mesma `ordem`, e o banco
    passa a devolver uma sequência arbitrária — o sintoma que apareceu:
    "o bucket joga na ordem que quiser".
    """
    itens = (
        db.query(Atividade)
        .filter(Atividade.bucket_id == bucket_id)
        .order_by(Atividade.ordem, Atividade.id)
        .all()
    )
    for posicao, item in enumerate(itens):
        item.ordem = posicao


@router.post("/atividades/{atividade_id}/mover", response_model=AtividadeOut)
def mover_atividade(
    atividade_id: int,
    entrada: MoverEntrada,
    db: Session = Depends(get_db),
    planta_id: int | None = Depends(planta_ativa),
    user: Usuario = Depends(get_current_user),
) -> AtividadeOut:
    """Move o cartão para outro bucket e/ou outra posição."""
    atividade = _atividade(db, planta_id, atividade_id)
    if atividade is None:
        raise HTTPException(404, "Atividade não encontrada.")
    destino = _bucket(db, planta_id, entrada.bucket_id)
    if destino is None:
        raise HTTPException(404, "Bucket de destino não encontrado.")

    origem_id = atividade.bucket_id

    # Tira do lugar de origem antes de calcular a posição nova, senão ela
    # própria entra na contagem.
    atividade.bucket_id = destino.id
    atividade.ordem = 10_000
    db.flush()

    irmaos = (
        db.query(Atividade)
        .filter(
            Atividade.bucket_id == destino.id,
            Atividade.id != atividade.id,
        )
        .order_by(Atividade.ordem, Atividade.id)
        .all()
    )

    if entrada.antes_de_id is not None:
        indice = next(
            (i for i, x in enumerate(irmaos) if x.id == entrada.antes_de_id),
            len(irmaos),
        )
    elif entrada.no_fim:
        indice = len(irmaos)
    else:
        indice = max(0, min(entrada.ordem, len(irmaos)))

    irmaos.insert(indice, atividade)

    for posicao, item in enumerate(irmaos):
        item.ordem = posicao

    # A coluna de origem também precisa fechar o buraco deixado.
    if origem_id != destino.id:
        _renumerar(db, origem_id)
        _seguir_coluna(atividade, db.get(Bucket, origem_id), destino)

    db.commit()
    db.refresh(atividade)
    return _serializar(atividade, {})


class ConclusaoEntrada(BaseModel):
    # O estado que a tela quer. Sem ele a rota alterna, como antes — e um
    # clique duplo, ou uma tela desatualizada, desfazia o que o usuário pediu.
    concluida: bool | None = None


@router.post("/atividades/{atividade_id}/concluir", response_model=AtividadeOut)
def concluir_atividade(
    atividade_id: int,
    entrada: ConclusaoEntrada | None = None,
    db: Session = Depends(get_db),
    planta_id: int | None = Depends(planta_ativa),
    user: Usuario = Depends(get_current_user),
) -> AtividadeOut:
    """Conclui ou reabre, levando o cartão para a coluna que combina."""
    atividade = _atividade(db, planta_id, atividade_id)
    if atividade is None:
        raise HTTPException(404, "Atividade não encontrada.")

    quer = entrada.concluida if entrada and entrada.concluida is not None else atividade.concluida_em is None
    _definir_conclusao(db, atividade, quer)
    db.commit()
    db.refresh(atividade)
    return _serializar(atividade, {})


@router.delete("/atividades/{atividade_id}")
def excluir_atividade(
    atividade_id: int,
    definitivo: bool = False,
    db: Session = Depends(get_db),
    planta_id: int | None = Depends(planta_ativa),
    user: Usuario = Depends(get_current_user),
) -> dict:
    """Arquiva a atividade. Com `definitivo=true`, apaga de verdade."""
    atividade = _atividade(db, planta_id, atividade_id)
    if atividade is None:
        raise HTTPException(404, "Atividade não encontrada.")

    if definitivo:
        db.delete(atividade)
        db.commit()
        return {"ok": True, "arquivado": False}

    atividade.arquivada_em = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True, "arquivado": True}


# ---------------------------------------------------------------------------
# Arquivados
# ---------------------------------------------------------------------------


class ArquivadoBucket(BaseModel):
    id: int
    nome: str
    arquivado_em: datetime
    atividades: int


class ArquivadoAtividade(BaseModel):
    id: int
    titulo: str
    bucket_nome: str
    arquivada_em: datetime


@router.get("/arquivados")
def listar_arquivados(
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa),
) -> dict:
    """O que está fora do quadro: colunas e atividades arquivadas."""
    colunas = aplicar_filtro(db.query(Bucket), Bucket, planta_id).filter(
        Bucket.arquivado_em.is_not(None)
    ).all()

    atividades = (
        db.query(Atividade)
        .join(Bucket, Atividade.bucket_id == Bucket.id)
        .filter(
            Atividade.arquivada_em.is_not(None),
            Bucket.arquivado_em.is_(None),
        )
        .order_by(Atividade.arquivada_em.desc())
        .limit(200)
        .all()
    )

    nomes = {b.id: b.nome for b in db.query(Bucket).all()}

    return {
        "buckets": [
            ArquivadoBucket(
                id=b.id,
                nome=b.nome,
                arquivado_em=b.arquivado_em,
                atividades=sum(1 for a in b.atividades if a.arquivada_em is not None),
            )
            for b in colunas
        ],
        "atividades": [
            ArquivadoAtividade(
                id=a.id,
                titulo=a.titulo,
                bucket_nome=nomes.get(a.bucket_id, "—"),
                arquivada_em=a.arquivada_em,
            )
            for a in atividades
        ],
    }


@router.post("/buckets/{bucket_id}/restaurar")
def restaurar_bucket(
    bucket_id: int,
    db: Session = Depends(get_db),
    planta_id: int | None = Depends(planta_ativa),
    user: Usuario = Depends(get_current_user),
) -> dict:
    """Devolve a coluna ao quadro, com as atividades que estavam nela."""
    bucket = _bucket(db, planta_id, bucket_id)
    if bucket is None:
        raise HTTPException(404, "Bucket não encontrado.")

    bucket.arquivado_em = None
    # Enquanto ela esteve arquivada, outra pode ter virado a de concluídas.
    if bucket.conclui and db.query(Bucket.id).filter(
        Bucket.planta_id == bucket.planta_id, Bucket.id != bucket.id, Bucket.conclui.is_(True),
        Bucket.arquivado_em.is_(None), Bucket.deleted_at.is_(None),
    ).first():
        bucket.conclui = False
    db.query(Atividade).filter(Atividade.bucket_id == bucket.id).update(
        {Atividade.arquivada_em: None}, synchronize_session=False
    )
    db.commit()
    return {"ok": True}


@router.post("/atividades/{atividade_id}/restaurar")
def restaurar_atividade(
    atividade_id: int,
    db: Session = Depends(get_db),
    planta_id: int | None = Depends(planta_ativa),
    user: Usuario = Depends(get_current_user),
) -> dict:
    atividade = _atividade(db, planta_id, atividade_id)
    if atividade is None:
        raise HTTPException(404, "Atividade não encontrada.")
    atividade.arquivada_em = None
    # Coluna arquivada: a atividade "voltava" mas não aparecia em lugar
    # nenhum. Vai para a coluna que combina com ela.
    bucket = db.get(Bucket, atividade.bucket_id)
    if bucket.arquivado_em is not None:
        destino = (_coluna_de_conclusao(db, bucket) if atividade.concluida_em is not None else None) \
            or _primeira_coluna_aberta(db, bucket) or _coluna_de_conclusao(db, bucket)
        if destino is None:
            raise HTTPException(409, "A coluna desta atividade está arquivada. Restaure a coluna primeiro.")
        _colocar(db, atividade, destino, no_topo=atividade.concluida_em is not None)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Checklist
# ---------------------------------------------------------------------------


class ItemEntrada(BaseModel):
    texto: str = Field(min_length=1, max_length=300)


@router.post("/atividades/{atividade_id}/itens", response_model=AtividadeOut)
def criar_item(
    atividade_id: int,
    entrada: ItemEntrada,
    db: Session = Depends(get_db),
    planta_id: int | None = Depends(planta_ativa),
    user: Usuario = Depends(get_current_user),
) -> AtividadeOut:
    atividade = _atividade(db, planta_id, atividade_id)
    if atividade is None:
        raise HTTPException(404, "Atividade não encontrada.")
    ultimo = (
        db.query(AtividadeItem.ordem)
        .filter(AtividadeItem.atividade_id == atividade.id)
        .order_by(AtividadeItem.ordem.desc()).first()
    )
    db.add(AtividadeItem(
        atividade_id=atividade.id,
        texto=entrada.texto.strip(),
        ordem=(ultimo[0] + 1) if ultimo else 0,
    ))
    db.commit()
    db.refresh(atividade)
    return _serializar(atividade, {})


@router.post("/itens/{item_id}/alternar", response_model=AtividadeOut)
def alternar_item(
    item_id: int,
    db: Session = Depends(get_db),
    planta_id: int | None = Depends(planta_ativa),
    user: Usuario = Depends(get_current_user),
) -> AtividadeOut:
    item = _item(db, planta_id, item_id)
    if item is None:
        raise HTTPException(404, "Item não encontrado.")
    item.feito = not item.feito
    db.commit()
    atividade = _atividade(db, planta_id, item.atividade_id)
    db.refresh(atividade)
    return _serializar(atividade, {})


@router.delete("/itens/{item_id}")
def excluir_item(
    item_id: int,
    db: Session = Depends(get_db),
    planta_id: int | None = Depends(planta_ativa),
    user: Usuario = Depends(get_current_user),
) -> dict:
    item = _item(db, planta_id, item_id)
    if item is None:
        raise HTTPException(404, "Item não encontrado.")
    db.delete(item)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Responsáveis — só administrador
# ---------------------------------------------------------------------------


class ResponsaveisEntrada(BaseModel):
    usuario_ids: list[int] = Field(default_factory=list)


@router.post("/atividades/{atividade_id}/responsaveis", response_model=AtividadeOut)
def definir_responsaveis(
    atividade_id: int,
    entrada: ResponsaveisEntrada,
    db: Session = Depends(get_db),
    planta_id: int | None = Depends(planta_ativa),
    user: Usuario = Depends(require_admin),
) -> AtividadeOut:
    """Substitui a lista de responsáveis da atividade.

    **Só administrador.** É o que separa "eu organizo minhas tarefas" de
    "eu distribuo tarefas para os outros".

    Recebe a lista completa em vez de adicionar um por vez: a tela marca e
    desmarca várias pessoas, e mandar o conjunto evita requisição por clique.
    """
    atividade = _atividade(db, planta_id, atividade_id)
    if atividade is None:
        raise HTTPException(404, "Atividade não encontrada.")

    validos = {
        u.id for u in db.query(Usuario.id)
        .filter(Usuario.id.in_(entrada.usuario_ids), Usuario.deleted_at.is_(None))
        .all()
    } if entrada.usuario_ids else set()

    db.query(AtividadeResponsavel).filter(
        AtividadeResponsavel.atividade_id == atividade.id
    ).delete(synchronize_session=False)

    for usuario_id in validos:
        db.add(AtividadeResponsavel(atividade_id=atividade.id, usuario_id=usuario_id))

    db.commit()
    db.refresh(atividade)
    return _serializar(atividade, {})


@router.get("/exportar")
def exportar(
    formato: str = Query(default="pdf", pattern="^(pdf|csv)$"),
    de: date | None = Query(default=None),
    ate: date | None = Query(default=None),
    bucket_id: int | None = Query(default=None),
    status: str = Query(default="todas", pattern="^(todas|concluidas|abertas)$"),
    por: str = Query(default="prazo", pattern="^(prazo|conclusao)$"),
    campos: str = Query(default=""),
    db: Session = Depends(get_db),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> Response:
    """Exporta as atividades em PDF ou CSV.

    ## Filtros

    `de`/`ate` recortam o período, e `por` decide **qual data** é recortada:
    `prazo` (quando vence) ou `conclusao` (quando saiu). São listas
    diferentes — "atividades do mês" pode significar as duas.

    `campos` é uma lista separada por vírgula: `descricao,responsaveis,prazo`.
    O padrão traz só o essencial, porque cada campo opcional aperta a coluna
    do título.

    ## Escopo

    Sai apenas o que o usuário enxerga: o quadro da planta ativa. Sem isso,
    um usuário de filial exportaria o trabalho das outras.
    """
    from app.services import kanban_export

    consulta = (
        db.query(Atividade)
        .join(Bucket, Bucket.id == Atividade.bucket_id)
        .filter(
            Atividade.arquivada_em.is_(None),
            Bucket.arquivado_em.is_(None),
            Bucket.deleted_at.is_(None),
        )
        .options(
            selectinload(Atividade.bucket),
            selectinload(Atividade.responsaveis),
            selectinload(Atividade.itens),
        )
    )

    if planta_id is not None:
        consulta = consulta.filter(Bucket.planta_id == planta_id)

    consulta = kanban_export.aplicar_filtros(
        consulta, de=de, ate=ate, bucket_id=bucket_id, status=status, por=por
    )

    atividades = consulta.order_by(Atividade.prazo, Atividade.id).all()

    # Nomes dos responsáveis numa consulta só. `AtividadeResponsavel` guarda
    # apenas o id; buscar um a um seria uma ida ao banco por atividade.
    ids = {r.usuario_id for a in atividades for r in (a.responsaveis or [])}
    nomes: dict[int, str] = {}
    if ids:
        from app.models.core import Usuario as _U

        for uid, nome in db.query(_U.id, _U.nome).filter(_U.id.in_(ids)).all():
            nomes[uid] = nome

    pedidos = {c.strip() for c in campos.split(",") if c.strip()}
    pedidos &= set(kanban_export.CAMPOS)

    # Texto dos filtros, para o cabeçalho do PDF dizer o que foi recortado.
    partes = []
    if de or ate:
        partes.append(
            f"{'prazo' if por == 'prazo' else 'conclusão'} "
            f"de {de.strftime('%d/%m/%Y') if de else '...'} "
            f"a {ate.strftime('%d/%m/%Y') if ate else '...'}"
        )
    if bucket_id is not None:
        q = db.query(Bucket).filter(Bucket.id == bucket_id, Bucket.deleted_at.is_(None))
        b = aplicar_filtro(q, Bucket, planta_id).first()
        partes.append("coluna " + (b.nome if b else str(bucket_id)))
    if status != "todas":
        partes.append(
            {"concluidas": "somente concluídas", "abertas": "somente abertas"}[status]
        )

    carimbo = datetime.now().strftime("%Y%m%d-%H%M")
    nome = f"kanban-{carimbo}"

    if formato == "csv":
        conteudo = kanban_export.para_csv(atividades, pedidos, nomes)
        return Response(
            content=conteudo,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{nome}.csv"'},
        )

    conteudo = kanban_export.para_pdf(
        atividades,
        pedidos,
        titulo="Relatório de atividades — Kanban",
        periodo=(
            f"{de.strftime('%d/%m/%Y') if de else 'início'} a "
            f"{ate.strftime('%d/%m/%Y') if ate else 'hoje'}"
        ),
        filtros="; ".join(partes),
        nomes=nomes,
    )
    return Response(
        content=conteudo,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{nome}.pdf"'},
    )
