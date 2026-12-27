"""Transferência de equipamentos entre plantas, com dupla aprovação.

Fluxo:

1. O técnico da planta de origem **solicita** a transferência, escolhendo o
   motivo (empréstimo, transferência de ativo ou outro).
2. **Quem vai receber** aprova — qualquer técnico ou administrador da planta de
   destino. O primeiro que decidir move o processo.
3. Aprovado pelo destino, vai para o **administrador** dar a palavra final.
4. Com as duas aprovações, a origem **envia** (transporte e nota).
5. Quem recebe **confere** a chegada, pelo QR ou à mão: só então o ativo muda
   de planta. Se chegou com avaria, dá para abrir a manutenção dali.

Pedidos abertos antes da etapa de envio existir (`requer_envio` nulo) mantêm
a regra antiga: mudam de planta na aprovação do administrador.

Em qualquer etapa alguém com poder de decisão pode **recusar**, com justificativa.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from pydantic import ValidationError
from sqlalchemy import or_
from sqlalchemy.orm import Session, object_session, selectinload

from app.core.deps import get_current_user, require_write
from app.core.permissoes import acessa_todas_as_plantas, planta_em_uso
from app.core.planta import planta_ativa
from app.database import get_db
from app.models.core import Ativo, Manutencao, Planta, Transferencia, Usuario
from app.models.enums import StatusAtivo
from app.services import avisos_email, infraestrutura
from app.services.audit_service import audit
from app.services.avisos_email import AvisosTransferencia

router = APIRouter(prefix="/transferencias", tags=["transferencias"])

MOTIVOS = {
    "emprestimo": "Empréstimo entre plantas",
    "transferencia": "Transferência definitiva do ativo",
    "outro": "Outro motivo",
}
STATUS_ROTULO = {
    "aguardando_destino": "Aguardando aprovação de quem recebe",
    "aguardando_admin": "Aguardando aprovação do administrador",
    "aprovada": "Aprovada · aguardando envio",
    "em_transito": "Em trânsito",
    "recebida": "Recebida e conferida",
    "transferida_direta": "Transferida sem aprovação",
    "recusada": "Recusada",
    "cancelada": "Cancelada",
}

# Situações em que a transferência ainda está em andamento.
PENDENTES = ("aguardando_destino", "aguardando_admin")


def _em_andamento(t: Transferencia) -> bool:
    """Ainda não chegou: em decisão, esperando envio ou a caminho."""
    return t.status in PENDENTES or t.status == "em_transito" or (t.status == "aprovada" and bool(t.requer_envio))


def _iso(d: datetime | None) -> str | None:
    if d is None:
        return None
    return d.isoformat() + ("" if d.tzinfo else "+00:00")


def _papel(user: Usuario) -> str:
    return getattr(user.papel, "value", user.papel)


def _serializar(t: Transferencia) -> dict:
    return {
        "id": t.id,
        "ativo_id": t.ativo_id,
        "patrimonio": t.ativo.patrimonio if t.ativo else None,
        "modelo": t.ativo.modelo if t.ativo else None,
        "planta_origem": t.planta_origem.sigla if t.planta_origem else None,
        "planta_origem_id": t.planta_origem_id,
        "planta_destino": t.planta_destino.sigla if t.planta_destino else None,
        "planta_destino_id": t.planta_destino_id,
        "motivo": t.motivo,
        "motivo_rotulo": MOTIVOS.get(t.motivo, t.motivo),
        "motivo_detalhe": t.motivo_detalhe,
        "observacoes": t.observacoes,
        "status": t.status,
        "status_rotulo": STATUS_ROTULO.get(t.status, t.status),
        "solicitado_por": t.solicitado_por.nome if t.solicitado_por else None,
        "solicitado_por_id": t.solicitado_por_id,
        "criado_em": _iso(t.created_at),
        "aprovado_destino_por": t.aprovado_destino_por.nome if t.aprovado_destino_por else None,
        "aprovado_destino_em": t.aprovado_destino_em.isoformat() if t.aprovado_destino_em else None,
        "aprovado_admin_por": t.aprovado_admin_por.nome if t.aprovado_admin_por else None,
        "aprovado_admin_em": t.aprovado_admin_em.isoformat() if t.aprovado_admin_em else None,
        "recusado_por": t.recusado_por.nome if t.recusado_por else None,
        "motivo_recusa": t.motivo_recusa,
        "requer_envio": bool(t.requer_envio),
        "lote": t.lote,
        "transporte": t.transporte,
        "nota": t.nota,
        "enviado_por": t.enviado_por.nome if t.enviado_por else None,
        "enviado_em": _iso(t.enviado_em),
        "recebido_por": t.recebido_por.nome if t.recebido_por else None,
        "recebido_em": _iso(t.recebido_em),
        "conferido_qr": bool(t.conferido_qr),
        "avaria": t.avaria,
        "avaria_pendente": bool(t.avaria) and t.avaria_resolvida_em is None,
        "manutencao_id": t.manutencao_id,
    }


def _carregar(db: Session, transferencia_id: int) -> Transferencia:
    t = (
        db.query(Transferencia)
        .options(
            selectinload(Transferencia.ativo),
            selectinload(Transferencia.planta_origem),
            selectinload(Transferencia.planta_destino),
            selectinload(Transferencia.solicitado_por),
            selectinload(Transferencia.aprovado_destino_por),
            selectinload(Transferencia.aprovado_admin_por),
            selectinload(Transferencia.recusado_por),
            selectinload(Transferencia.enviado_por),
            selectinload(Transferencia.recebido_por),
        )
        .filter(Transferencia.id == transferencia_id)
        .first()
    )
    if t is None:
        raise HTTPException(404, "Transferência não encontrada")
    return t


def _pode_aprovar_destino(t: Transferencia, user: Usuario) -> bool:
    """Quem recebe aprova: quem tem acesso a todas as plantas ou pertence à
    planta de destino."""
    if acessa_todas_as_plantas(user):
        return True
    return planta_em_uso(user) == t.planta_destino_id


def _mover_ativo(ativo: Ativo, planta_id: int) -> None:
    # O rack, a tomada e os cabos ficaram na planta antiga.
    if db := object_session(ativo):
        infraestrutura.soltar(db, ativo)
    ativo.planta_id = planta_id
    ativo.mapa_x = ativo.mapa_z = ativo.mapa_rotacao = ativo.mapa_escala = None


@router.get("/motivos")
def motivos(_: Usuario = Depends(get_current_user)) -> list[dict]:
    return [{"valor": k, "rotulo": v} for k, v in MOTIVOS.items()]


@router.get("/pendentes")
def pendentes_para_mim(
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
) -> dict:
    """O que **este usuário** precisa decidir agora (alimenta o sino)."""
    itens: list[Transferencia] = []
    base = db.query(Transferencia).options(
        selectinload(Transferencia.ativo),
        selectinload(Transferencia.planta_origem),
        selectinload(Transferencia.planta_destino),
        selectinload(Transferencia.solicitado_por),
        selectinload(Transferencia.aprovado_destino_por),
        selectinload(Transferencia.aprovado_admin_por),
        selectinload(Transferencia.recusado_por),
    )

    if _papel(user) == "admin":
        # O administrador decide o que já passou pelo destino.
        itens = base.filter(Transferencia.status == "aguardando_admin").all()
    elif planta_em_uso(user) is None:
        # Acesso a todas as plantas: recebe por qualquer uma delas.
        itens = base.filter(Transferencia.status == "aguardando_destino").all()
    else:
        itens = base.filter(
            Transferencia.status == "aguardando_destino",
            Transferencia.planta_destino_id == planta_em_uso(user),
        ).all()

    return {"total": len(itens), "itens": [_serializar(t) for t in itens]}


@router.get("")
def listar(
    status: str | None = Query(default=None),
    dominio: str | None = Query(default=None, pattern="^(ti|impressora|smartphone|infra)$"),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa),
) -> dict:
    """Transferências que envolvem a planta do usuário (origem ou destino).

    O administrador vê todas.
    """
    consulta = db.query(Transferencia).options(
        selectinload(Transferencia.ativo),
        selectinload(Transferencia.planta_origem),
        selectinload(Transferencia.planta_destino),
        selectinload(Transferencia.solicitado_por),
        selectinload(Transferencia.aprovado_destino_por),
        selectinload(Transferencia.aprovado_admin_por),
        selectinload(Transferencia.recusado_por),
        selectinload(Transferencia.enviado_por),
        selectinload(Transferencia.recebido_por),
    )

    if not acessa_todas_as_plantas(user):
        if planta_id is None:
            return {"total": 0, "pendentes": 0, "itens": []}
        consulta = consulta.filter(
            or_(
                Transferencia.planta_origem_id == planta_id,
                Transferencia.planta_destino_id == planta_id,
            )
        )
    elif planta_id is not None:
        consulta = consulta.filter(
            or_(
                Transferencia.planta_origem_id == planta_id,
                Transferencia.planta_destino_id == planta_id,
            )
        )

    if status:
        consulta = consulta.filter(Transferencia.status == status)
    if dominio:
        consulta = consulta.filter(Transferencia.ativo.has(Ativo.dominio == dominio))

    itens = consulta.order_by(Transferencia.id.desc()).all()
    return {
        "total": len(itens),
        "pendentes": sum(1 for t in itens if t.status in PENDENTES),
        "em_andamento": sum(1 for t in itens if _em_andamento(t)),
        "itens": [_serializar(t) for t in itens],
    }


@router.post("", status_code=201)
def solicitar(
    request: Request,
    ativo_id: int = Form(...),
    planta_destino_id: int = Form(...),
    motivo: str = Form(...),
    motivo_detalhe: str | None = Form(default=None),
    observacoes: str | None = Form(default=None),
    exigir_aprovacao: bool = Form(default=True),
    lote: str | None = Form(default=None, max_length=40),
    avisos: str | None = Form(default=None, max_length=8000, description="AvisosTransferencia em JSON"),
    db: Session = Depends(get_db),
    user: Usuario = Depends(require_write),
) -> dict:
    """Abre a solicitação de transferência (técnico da planta de origem)."""
    if motivo not in MOTIVOS:
        raise HTTPException(400, f"Motivo inválido. Use: {', '.join(MOTIVOS)}.")
    if motivo == "outro" and not (motivo_detalhe or "").strip():
        raise HTTPException(400, "Descreva o motivo da transferência.")

    if not exigir_aprovacao and _papel(user) != "admin":
        raise HTTPException(403, "Somente administradores podem transferir sem aprovação.")

    avisar = None
    if avisos:
        try:
            avisar = AvisosTransferencia.model_validate_json(avisos)
        except ValidationError as e:
            raise HTTPException(422, e.errors()[0]["msg"].removeprefix("Value error, ")) from e

    ativo = db.get(Ativo, ativo_id, populate_existing=True, with_for_update={"of": Ativo})
    if ativo is None or ativo.deleted_at is not None:
        raise HTTPException(404, "Ativo não encontrado")
    if not acessa_todas_as_plantas(user) and ativo.planta_id != planta_em_uso(user):
        raise HTTPException(403, "Este ativo não é da sua planta.")

    destino = db.get(Planta, planta_destino_id)
    if destino is None:
        raise HTTPException(404, "Planta de destino não encontrada")
    if not destino.ativa:
        raise HTTPException(400, f"A planta {destino.sigla} está inativa.")
    if destino.id == ativo.planta_id:
        raise HTTPException(400, "O ativo já está nesta planta.")

    # Um ativo não pode ter duas transferências em andamento ao mesmo tempo
    # (nem uma nova enquanto a anterior ainda não chegou).
    em_curso = next((
        x for x in db.query(Transferencia).filter(
            Transferencia.ativo_id == ativo.id,
            Transferencia.status.in_((*PENDENTES, "aprovada", "em_transito")),
        ) if _em_andamento(x)), None)
    if em_curso:
        raise HTTPException(
            409,
            f"Este ativo já tem uma transferência em andamento "
            f"(#{em_curso.id}, {STATUS_ROTULO.get(em_curso.status, em_curso.status)}).",
        )

    t = Transferencia(
        ativo_id=ativo.id,
        planta_origem_id=ativo.planta_id,
        planta_destino_id=destino.id,
        motivo=motivo,
        motivo_detalhe=(motivo_detalhe or "").strip() or None,
        observacoes=(observacoes or "").strip() or None,
        solicitado_por_id=user.id,
        status="aguardando_destino" if exigir_aprovacao else "transferida_direta",
        requer_envio=exigir_aprovacao,
        lote=(lote or "").strip() or None,
    )
    db.add(t)
    db.flush()

    ip = request.client.host if request.client else None
    com_avisos = {}
    if avisar is not None:
        avisos_email.guardar(db, user, "transferencia", t.id, avisar)
        com_avisos = {"avisos": avisar.model_dump()}
    if exigir_aprovacao:
        audit(db, user, "transferencia_solicitada", "transferencia", t.id, ip=ip,
              diff={"ativo": ativo.patrimonio, "destino": destino.sigla, "motivo": motivo, **com_avisos})
    else:
        _mover_ativo(ativo, destino.id)
        audit(db, user, "transferencia_direta", "transferencia", t.id, ip=ip,
              diff={"ativo": ativo.patrimonio, "ativo_id": ativo.id, "de": t.planta_origem_id,
                    "para": destino.id, "motivo": motivo, "motivo_detalhe": t.motivo_detalhe,
                    "exigir_aprovacao": False, **com_avisos})
    db.commit()
    return _serializar(_carregar(db, t.id))


@router.post("/{transferencia_id}/aprovar")
def aprovar(
    transferencia_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(require_write),
) -> dict:
    """Aprova a etapa atual: quem recebe primeiro, depois o administrador."""
    t = _carregar(db, transferencia_id)
    agora = datetime.now(timezone.utc)
    ip = request.client.host if request.client else None

    if t.status == "aguardando_destino":
        if not _pode_aprovar_destino(t, user):
            raise HTTPException(403, "Só quem vai receber o equipamento pode aprovar esta etapa.")
        t.status = "aguardando_admin"
        t.aprovado_destino_por = user   # objeto, nao so o id: o relacionamento fica em cache
        t.aprovado_destino_em = agora
        audit(db, user, "transferencia_aprovada_destino", "transferencia", t.id, ip=ip)
        db.commit()
        return _serializar(_carregar(db, t.id))

    if t.status == "aguardando_admin":
        if _papel(user) != "admin":
            raise HTTPException(403, "Esta etapa é do administrador.")
        # Aprovação final: libera o envio. O ativo só muda de planta quando o
        # destino conferir a chegada (pedidos antigos: muda já aqui).
        ativo = db.get(Ativo, t.ativo_id, populate_existing=True, with_for_update={"of": Ativo})
        if ativo is None or ativo.deleted_at is not None:
            raise HTTPException(404, "O ativo desta transferência não existe mais.")

        origem = t.planta_origem_id
        if not t.requer_envio:
            _mover_ativo(ativo, t.planta_destino_id)
        t.status = "aprovada"
        t.aprovado_admin_por = user
        t.aprovado_admin_em = agora

        audit(db, user, "transferencia_aprovada", "transferencia", t.id, ip=ip,
              diff={"ativo": ativo.patrimonio, "de": origem, "para": t.planta_destino_id})
        db.commit()
        return _serializar(_carregar(db, t.id))

    raise HTTPException(400, f"Esta transferência está '{STATUS_ROTULO.get(t.status, t.status)}'.")


@router.post("/{transferencia_id}/recusar")
def recusar(
    transferencia_id: int,
    request: Request,
    motivo_recusa: str = Form(..., min_length=3),
    db: Session = Depends(get_db),
    user: Usuario = Depends(require_write),
) -> dict:
    """Recusa a transferência, com justificativa. Paralisa o processo."""
    t = _carregar(db, transferencia_id)

    if t.status not in PENDENTES:
        raise HTTPException(400, "Esta transferência já foi decidida.")

    # Só decide quem teria poder na etapa atual.
    if t.status == "aguardando_destino" and not _pode_aprovar_destino(t, user):
        raise HTTPException(403, "Só quem vai receber o equipamento pode recusar nesta etapa.")
    if t.status == "aguardando_admin" and _papel(user) != "admin":
        raise HTTPException(403, "Esta etapa é do administrador.")

    t.status = "recusada"
    t.recusado_por = user
    t.recusado_em = datetime.now(timezone.utc)
    t.motivo_recusa = motivo_recusa.strip()

    audit(db, user, "transferencia_recusada", "transferencia", t.id,
          ip=request.client.host if request.client else None, diff={"motivo": t.motivo_recusa})
    db.commit()
    return _serializar(_carregar(db, t.id))


@router.post("/{transferencia_id}/cancelar")
def cancelar(
    transferencia_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
) -> dict:
    """Quem pediu (ou o administrador) desiste antes de qualquer aprovação."""
    t = _carregar(db, transferencia_id)
    if t.status not in PENDENTES:
        raise HTTPException(400, "Esta transferência já foi decidida.")
    if _papel(user) != "admin" and t.solicitado_por_id != user.id:
        raise HTTPException(403, "Só quem solicitou (ou o administrador) pode cancelar.")

    t.status = "cancelada"
    audit(db, user, "transferencia_cancelada", "transferencia", t.id,
          ip=request.client.host if request.client else None)
    db.commit()
    return _serializar(_carregar(db, t.id))


def _pode_agir_na_origem(t: Transferencia, user: Usuario) -> bool:
    return acessa_todas_as_plantas(user) or planta_em_uso(user) == t.planta_origem_id


@router.post("/{transferencia_id}/enviar")
def enviar(
    transferencia_id: int,
    request: Request,
    transporte: str = Form(..., min_length=2, max_length=60),
    nota: str | None = Form(default=None, max_length=80),
    db: Session = Depends(get_db),
    user: Usuario = Depends(require_write),
) -> dict:
    """A origem despacha o equipamento aprovado: começa o trânsito."""
    t = _carregar(db, transferencia_id)
    if t.status != "aprovada" or not t.requer_envio:
        raise HTTPException(400, "Só dá para enviar uma transferência aprovada que ainda não saiu.")
    if not _pode_agir_na_origem(t, user):
        raise HTTPException(403, "Só a planta de origem registra o envio.")
    t.status = "em_transito"
    t.transporte = transporte.strip()
    t.nota = (nota or "").strip() or None
    t.enviado_por = user
    t.enviado_em = datetime.now(timezone.utc)
    audit(db, user, "transferencia_enviada", "transferencia", t.id,
          ip=request.client.host if request.client else None,
          diff={"transporte": t.transporte, "nota": t.nota})
    db.commit()
    return _serializar(_carregar(db, t.id))


@router.post("/{transferencia_id}/receber")
def receber(
    transferencia_id: int,
    request: Request,
    conferido_qr: bool = Form(default=False),
    avaria: str | None = Form(default=None, max_length=500),
    db: Session = Depends(get_db),
    user: Usuario = Depends(require_write),
) -> dict:
    """Quem recebe confere a chegada (pelo QR ou à mão) e aponta avaria, se houver.

    Uma transferência aprovada que chegou em mãos, sem envio registrado, também
    pode ser recebida direto.
    """
    t = _carregar(db, transferencia_id)
    if not (t.status == "em_transito" or (t.status == "aprovada" and t.requer_envio)):
        raise HTTPException(400, "Esta transferência não está a caminho.")
    if not _pode_aprovar_destino(t, user):
        raise HTTPException(403, "Só a planta de destino confere o recebimento.")
    ativo = db.get(Ativo, t.ativo_id, populate_existing=True, with_for_update={"of": Ativo})
    if ativo is None or ativo.deleted_at is not None:
        raise HTTPException(404, "O ativo desta transferência não existe mais.")
    # Chegou e foi conferido: agora o equipamento é da planta de destino.
    _mover_ativo(ativo, t.planta_destino_id)
    t.status = "recebida"
    t.recebido_por = user
    t.recebido_em = datetime.now(timezone.utc)
    t.conferido_qr = conferido_qr
    t.avaria = (avaria or "").strip() or None
    audit(db, user, "transferencia_recebida", "transferencia", t.id,
          ip=request.client.host if request.client else None,
          diff={"ativo": ativo.patrimonio, "de": t.planta_origem_id, "para": t.planta_destino_id,
                "conferido_qr": conferido_qr, "avaria": t.avaria})
    db.commit()
    return _serializar(_carregar(db, t.id))


@router.post("/{transferencia_id}/avaria")
def tratar_avaria(
    transferencia_id: int,
    request: Request,
    acao: str = Form(..., pattern="^(manutencao|ignorar)$"),
    db: Session = Depends(get_db),
    user: Usuario = Depends(require_write),
) -> dict:
    """Avaria apontada na chegada: abre a manutenção do ativo ou dispensa o aviso."""
    t = _carregar(db, transferencia_id)
    if not t.avaria or t.avaria_resolvida_em is not None:
        raise HTTPException(400, "Não há avaria pendente nesta transferência.")
    if not _pode_aprovar_destino(t, user):
        raise HTTPException(403, "Só a planta de destino trata a avaria.")
    ip = request.client.host if request.client else None
    if acao == "manutencao":
        ativo = db.get(Ativo, t.ativo_id)
        if ativo is None or ativo.deleted_at is not None:
            raise HTTPException(404, "O ativo desta transferência não existe mais.")
        if ativo.status == StatusAtivo.DESCARTADO:
            raise HTTPException(400, "Ativo descartado não pode ir para manutenção.")
        manut = Manutencao(ativo_id=ativo.id, descricao=f"Recebido com avaria na transferência #{t.id}: {t.avaria}")
        db.add(manut)
        db.flush()
        ativo.status = StatusAtivo.MANUTENCAO
        t.manutencao_id = manut.id
        audit(db, user, "create", "manutencao", manut.id, ip=ip, diff={"transferencia": t.id, "avaria": t.avaria})
    t.avaria_resolvida_em = datetime.now(timezone.utc)
    audit(db, user, "transferencia_avaria_" + acao, "transferencia", t.id, ip=ip)
    db.commit()
    return _serializar(_carregar(db, t.id))
