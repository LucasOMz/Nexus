"""Contratos de locação, comodato e compra.

## O endpoint que importa

`POST /contratos/{id}/exercer-compra` — a transição **locado → comprado**.

É o único ponto do sistema em que um ativo muda de natureza patrimonial. As
cinco regras dela estão em `_exercer_compra`, cada uma com o motivo.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_write
from app.core.permissoes import acessa_todas_as_plantas, permissoes_efetivas
from app.core.planta import aplicar_filtro, planta_ativa_obrigatoria
from app.database import get_db
from app.models.contrato import Contrato
from app.models.core import Ativo, Fornecedor, Usuario
from app.models.enums import FormaAquisicao, TipoContrato
from app.schemas.contratos import (
    ContratoIn,
    ContratoOut,
    ExercerCompraIn,
    RenovarIn,
    VincularAtivosIn,
)
from app.services import avisos_email
from app.services.audit_service import audit

log = logging.getLogger(__name__)

router = APIRouter(prefix="/contratos", tags=["contratos"])


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _carregar(db: Session, contrato_id: int, planta_id: int | None) -> Contrato:
    """Busca o contrato respeitando a planta ativa (None = visão consolidada).

    Contrato de outra planta responde 404, e não 403: confirmar que o id
    existe já seria vazar informação de outra unidade.
    """
    q = db.query(Contrato).filter(Contrato.id == contrato_id, Contrato.deleted_at.is_(None))
    c = aplicar_filtro(q, Contrato, planta_id).first()
    if c is None:
        raise HTTPException(404, "Contrato não encontrado.")
    return c


def _com_derivados(db: Session, c: Contrato) -> ContratoOut:
    """Serializa com os números calculados (contagem, rateio, vencimento)."""
    contagem = (
        db.query(Ativo.dominio, Ativo.forma_aquisicao, func.count(Ativo.id))
        .filter(Ativo.contrato_id == c.id, Ativo.deleted_at.is_(None))
        .group_by(Ativo.dominio, Ativo.forma_aquisicao)
        .all()
    )
    out = ContratoOut.model_validate(c)
    out.total_ativos = sum(n for _, _, n in contagem)
    out.ativos_locados = sum(n for _, forma, n in contagem if forma == FormaAquisicao.LOCADO)
    for dominio, _, n in contagem:
        chave = getattr(dominio, "value", dominio)
        out.ativos_por_dominio[chave] = out.ativos_por_dominio.get(chave, 0) + n
    out.fornecedor_nome = c.fornecedor.nome if c.fornecedor else None
    out.em_aberto = c.em_aberto
    out.dias_para_vencer = c.dias_para_vencer
    out.valor_mensal_por_ativo = c.valor_mensal_por_ativo
    return out


@router.get("", response_model=list[ContratoOut])
def listar(
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
    apenas_abertos: bool = Query(default=False),
    busca: str | None = Query(default=None),
):
    """Lista os contratos visíveis para o usuário."""
    q = db.query(Contrato).filter(Contrato.deleted_at.is_(None))
    # `Contrato` não tem coluna `planta_id` homônima em `aplicar_filtro`?
    # Tem — e é o que impede um contrato aparecer em outra unidade.
    q = aplicar_filtro(q, Contrato, planta_id)

    if busca:
        termo = f"%{busca.strip()}%"
        q = q.outerjoin(Fornecedor, Fornecedor.id == Contrato.fornecedor_id).filter(
            Contrato.numero.ilike(termo) | Fornecedor.nome.ilike(termo))

    contratos = q.order_by(Contrato.inicio.desc()).all()
    if apenas_abertos:
        contratos = [c for c in contratos if c.em_aberto]
    return [_com_derivados(db, c) for c in contratos]


@router.get("/{contrato_id}", response_model=ContratoOut)
def detalhe(
    contrato_id: int,
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    return _com_derivados(db, _carregar(db, contrato_id, planta_id))


@router.post("", response_model=ContratoOut, status_code=status.HTTP_201_CREATED)
def criar(
    body: ContratoIn,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    _: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    """Cadastra um contrato."""
    numero = body.numero.strip()
    if (
        db.query(Contrato)
        .filter(func.lower(Contrato.numero) == numero.lower(), Contrato.deleted_at.is_(None))
        .first()
    ):
        raise HTTPException(409, f"Já existe um contrato com o número '{numero}'.")

    # Usuário comum cria sempre na planta ativa dele. O administrador na
    # visão consolidada escolhe a planta no formulário; com uma planta
    # selecionada no seletor, o contrato nasce nela.
    planta_destino = body.planta_id if acessa_todas_as_plantas(user) and planta_id is None else planta_id

    obj = Contrato(**body.model_dump(exclude={"planta_id", "avisos"}), planta_id=planta_destino)
    db.add(obj)
    db.flush()
    if body.avisos is not None:
        avisos_email.guardar(db, user, "contrato", obj.id, body.avisos)
    audit(db, user, "create", "contrato", obj.id, ip=_ip(request),
          diff={**body.model_dump(mode="json")})
    db.commit()
    db.refresh(obj)
    return _com_derivados(db, obj)


@router.put("/{contrato_id}", response_model=ContratoOut)
def atualizar(
    contrato_id: int,
    body: ContratoIn,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    _: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    c = _carregar(db, contrato_id, planta_id)

    repetido = (
        db.query(Contrato)
        .filter(
            func.lower(Contrato.numero) == body.numero.strip().lower(),
            Contrato.id != c.id,
            Contrato.deleted_at.is_(None),
        )
        .first()
    )
    if repetido is not None:
        raise HTTPException(409, f"O número '{body.numero}' já é do contrato {repetido.id}.")

    for campo, valor in body.model_dump(exclude={"planta_id", "avisos"}).items():
        setattr(c, campo, valor)
    if body.avisos is not None:
        avisos_email.guardar(db, user, "contrato", c.id, body.avisos)

    audit(db, user, "update", "contrato", c.id, ip=_ip(request),
          diff={**body.model_dump(mode="json")})
    db.commit()
    db.refresh(c)
    return _com_derivados(db, c)


@router.delete("/{contrato_id}", status_code=status.HTTP_204_NO_CONTENT)
def encerrar(
    contrato_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    _: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    """Encerra o contrato (exclusão lógica).

    **Não desvincula os ativos.** Eles continuam apontando para o contrato
    encerrado — o histórico de onde cada equipamento veio não se apaga. Quem
    quiser tirá-los usa `DELETE /contratos/{id}/ativos`.
    """
    c = _carregar(db, contrato_id, planta_id)
    c.deleted_at = datetime.now(timezone.utc)
    audit(db, user, "delete", "contrato", c.id, ip=_ip(request))
    db.commit()


@router.post("/{contrato_id}/renovar", response_model=ContratoOut)
def renovar(
    contrato_id: int,
    body: RenovarIn,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    _: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    """Estende o prazo do contrato, com a mensalidade nova se houve reajuste.

    É uma ação própria, e não um "editar": o histórico precisa dizer que o
    contrato foi renovado, de quando a quando e com que valor — é o que se
    procura na auditoria quando a fatura muda.
    """
    c = _carregar(db, contrato_id, planta_id)
    if c.tipo == TipoContrato.COMPRA:
        raise HTTPException(400, "Contrato de compra não se renova.")
    if body.fim is not None and body.fim <= max(c.fim or c.inicio, c.inicio):
        raise HTTPException(422, "O novo fim precisa ser depois do fim atual.")
    if body.valor_mensal is not None and c.tipo == TipoContrato.COMODATO:
        raise HTTPException(422, "Comodato não tem mensalidade. Se há cobrança, o tipo é locação.")
    antes = {"fim": c.fim.isoformat() if c.fim else None,
             "valor_mensal": str(c.valor_mensal) if c.valor_mensal is not None else None}
    c.fim = body.fim
    if body.valor_mensal is not None:
        c.valor_mensal = body.valor_mensal
    depois = {"fim": c.fim.isoformat() if c.fim else None,
              "valor_mensal": str(c.valor_mensal) if c.valor_mensal is not None else None}
    audit(db, user, "renovar", "contrato", c.id, ip=_ip(request), diff={"antes": antes, "depois": depois})
    db.commit()
    db.refresh(c)
    return _com_derivados(db, c)


# ===========================================================================
# Vínculo de ativos
# ===========================================================================
@router.post("/{contrato_id}/ativos", response_model=ContratoOut)
def vincular_ativos(
    contrato_id: int,
    body: VincularAtivosIn,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    _: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    """Coloca ativos no contrato.

    Marcar como `locado` é o padrão e o caso comum. Desmarcar serve para o
    contrato de compra em lote, em que os ativos são comprados.
    """
    c = _carregar(db, contrato_id, planta_id)

    # Só entram ativos da planta do contrato (e visíveis para quem opera).
    # Sem isso, um contrato de uma unidade passava a ratear equipamentos de
    # outra.
    consulta = db.query(Ativo).filter(Ativo.id.in_(body.ativo_ids), Ativo.deleted_at.is_(None),
                                      Ativo.dominio.in_(permissoes_efetivas(user)["inventarios"]))
    consulta = aplicar_filtro(consulta, Ativo, planta_id)
    if c.planta_id is not None:
        consulta = consulta.filter(Ativo.planta_id == c.planta_id)
    ativos = consulta.all()
    faltando = set(body.ativo_ids) - {a.id for a in ativos}
    if faltando:
        raise HTTPException(404, f"Ativos não encontrados: {sorted(faltando)}")

    for a in ativos:
        a.contrato_id = c.id
        if body.marcar_como_locado:
            a.forma_aquisicao = FormaAquisicao.LOCADO
            # Locado não tem valor de compra. Se havia um (vindo de quando era
            # comprado), ele sai — senão o patrimônio continuaria contando um
            # bem que passou a ser alugado.
            a.valor = None
            a.data_aquisicao = None

    audit(db, user, "vincular", "contrato", c.id, ip=_ip(request),
          diff={"ativos": [a.id for a in ativos], "marcar_como_locado": body.marcar_como_locado})
    db.commit()
    db.refresh(c)
    return _com_derivados(db, c)


@router.delete("/{contrato_id}/ativos", response_model=ContratoOut)
def desvincular_ativos(
    contrato_id: int,
    request: Request,
    ativo_ids: list[int] = Query(..., description="Ids dos ativos a retirar"),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    _: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    """Retira ativos do contrato.

    **Não apaga nem devolve o equipamento** — só desfaz o vínculo. Quem
    recebeu de volta dá baixa pelo fluxo normal de movimentação.

    O rateio dos que ficam **sobe**: a mensalidade do contrato não cai.
    """
    c = _carregar(db, contrato_id, planta_id)
    ativos = (
        db.query(Ativo)
        .filter(Ativo.id.in_(ativo_ids), Ativo.contrato_id == c.id,
                Ativo.dominio.in_(permissoes_efetivas(user)["inventarios"]))
        .all()
    )
    for a in ativos:
        a.contrato_id = None

    audit(db, user, "desvincular", "contrato", c.id, ip=_ip(request),
          diff={"ativos": [a.id for a in ativos]})
    db.commit()
    db.refresh(c)
    return _com_derivados(db, c)


# ===========================================================================
# Transição locado -> comprado
# ===========================================================================
@router.post("/{contrato_id}/ativos/{ativo_id}/exercer-compra", response_model=dict)
def exercer_compra(
    contrato_id: int,
    ativo_id: int,
    body: ExercerCompraIn,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    _: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    """**Exercer a opção de compra** de um ativo locado.

    É o único ponto em que um ativo muda de natureza patrimonial. As cinco
    regras estão comentadas no corpo — cada uma existe por um motivo, e
    inverter qualquer delas produz número errado que ninguém percebe.
    """
    c = _carregar(db, contrato_id, planta_id)
    a = (
        db.query(Ativo)
        .filter(Ativo.id == ativo_id, Ativo.contrato_id == c.id, Ativo.deleted_at.is_(None))
        .first()
    )
    if a is None:
        raise HTTPException(404, "Ativo não encontrado neste contrato.")

    if a.forma_aquisicao == FormaAquisicao.COMPRADO:
        raise HTTPException(400, "Este ativo já é comprado.")

    antes = {
        "forma_aquisicao": getattr(a.forma_aquisicao, "value", a.forma_aquisicao),
        "valor": float(a.valor) if a.valor else None,
        "data_aquisicao": a.data_aquisicao.isoformat() if a.data_aquisicao else None,
        "contrato_id": a.contrato_id,
    }

    quando = body.data or date.today()

    # 1. Muda a natureza.
    a.forma_aquisicao = FormaAquisicao.COMPRADO
    # 2. O valor passa a ser o preço pago — é o que entra no patrimônio.
    a.valor = body.valor
    # 3. A aquisição é a data da compra, não o início da locação.
    a.data_aquisicao = quando
    # 4. Sai do rateio do contrato: deixa de ser custo mensal e passa a ser
    #    patrimônio. Continuar vinculado faria o rateio dos que ficaram
    #    dividir por um ativo que não é mais alugado.
    a.contrato_id = None
    # O preço do buyout já foi pago e virou `valor`. Mantê-lo faria parecer
    # que ainda há uma compra futura a fazer.
    a.valor_residual = None

    # 5. A depreciação começa AQUI — e não retroage ao início da locação.
    #    Antes desta data o equipamento não era patrimônio da empresa;
    #    depreciar desde o início inventaria perda de valor de um bem que não
    #    era dela. `data_aquisicao` acima é o que garante isso.

    audit(db, user, "exercer_compra", "ativo", a.id, ip=_ip(request),
          diff={"contrato": c.numero, "antes": antes,
                "depois": {"forma_aquisicao": "comprado", "valor": float(body.valor),
                           "data_aquisicao": quando.isoformat()},
                "observacoes": body.observacoes})
    db.commit()
    db.refresh(a)
    db.refresh(c)

    return {
        "ok": True,
        "ativo_id": a.id,
        "patrimonio": a.patrimonio,
        "forma_aquisicao": "comprado",
        "valor": float(a.valor or 0),
        "data_aquisicao": a.data_aquisicao.isoformat() if a.data_aquisicao else None,
        "mensagem": (
            f"Compra registrada. O ativo {a.patrimonio} saiu da locação e passou a "
            "depreciar a partir da data da compra."
        ),
        # O rateio dos que ficaram subiu — é a informação que a tela precisa
        # dar, senão o gestor não entende por que o custo por equipamento
        # mudou.
        "rateio_apos_compra": (
            float(c.valor_mensal_por_ativo) if c.valor_mensal_por_ativo else None
        ),
        "ativos_restantes": (
            db.query(func.count(Ativo.id))
            .filter(Ativo.contrato_id == c.id, Ativo.deleted_at.is_(None))
            .scalar()
            or 0
        ),
    }
