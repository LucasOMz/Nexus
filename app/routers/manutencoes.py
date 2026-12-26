"""Manutenções com transições de status, histórico e anexos.

Regra de negócio central: abrir manutenção move o ativo para `manutencao`;
concluir/cancelar restaura o status anterior (em_uso se havia atribuição,
senão estoque) — reflete os triggers documentados em schema.sql.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.core.deps import get_current_user, require_delete, require_write
from app.core.pagination import paginate
from app.core.planta import aplicar_filtro, planta_ativa_obrigatoria
from app.core.uploads import MAX_ANEXO, ler_arquivo, validar_anexo
from app.database import get_db
from app.models.core import Anexo, Ativo, Fornecedor, Manutencao, Movimentacao, Usuario
from app.models.enums import StatusAtivo, StatusManut, TipoMov
from app.schemas.common import Page
from app.schemas.manutencoes import ManutencaoCreate, ManutencaoOut, ManutencaoUpdate
from app.services.audit_service import audit

router = APIRouter(prefix="/manutencoes", tags=["manutencoes"])

# Prazo padrão de uma ordem, em dias úteis, quando não se combinou outro.
SLA_DIAS_UTEIS = 5
# Reparo somado ao histórico de 12 meses a partir desta fração do valor pago:
# vale avaliar a troca antes de aprovar mais um conserto.
LIMITE_TROCA = 0.5


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _restaurar_status_ativo(db: Session, ativo: Ativo) -> str:
    """Restaura o status do ativo após conclusão/cancelamento da manutenção."""
    # A última entrega ou devolução: quem já devolveu não volta a ser o dono.
    ultima = (
        db.query(Movimentacao.tipo)
        .filter(
            Movimentacao.ativo_id == ativo.id,
            Movimentacao.tipo.in_((TipoMov.ATRIBUICAO, TipoMov.DEVOLUCAO)),
            Movimentacao.deleted_at.is_(None),
        )
        .order_by(Movimentacao.data_mov.desc(), Movimentacao.id.desc())
        .limit(1)
        .scalar()
    )
    novo = StatusAtivo.EM_USO if ultima == TipoMov.ATRIBUICAO else StatusAtivo.ESTOQUE
    ativo.status = novo
    return novo.value


def _consulta_manutencoes(db: Session, planta: int | None):
    q = db.query(Manutencao).filter(Manutencao.deleted_at.is_(None))
    if planta is not None:
        q = q.filter(
            Manutencao.ativo_id.in_(select(Ativo.id).where(
                Ativo.planta_id == planta, Ativo.deleted_at.is_(None)
            ))
        )
    return q


def _buscar_manutencao(db: Session, manut_id: int, planta: int | None) -> Manutencao:
    manut = _consulta_manutencoes(db, planta).filter(Manutencao.id == manut_id).first()
    if manut is None:
        raise HTTPException(404, "Manutenção não encontrada")
    return manut


@router.get("", response_model=Page[ManutencaoOut])
def list_manutencoes(
    ativo_id: int | None = Query(default=None),
    status: StatusManut | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    _: Usuario = Depends(get_current_user),
    planta: int | None = Depends(planta_ativa_obrigatoria),
):
    q = _consulta_manutencoes(db, planta)
    if ativo_id is not None:
        q = q.filter(Manutencao.ativo_id == ativo_id)
    if status is not None:
        q = q.filter(Manutencao.status == status)
    result = paginate(q.order_by(Manutencao.data_abertura.desc()), page, size)
    return Page[ManutencaoOut](**result)


def _dias_uteis(inicio: date, fim: date) -> int:
    """Dias úteis (segunda a sexta) depois de `inicio` até `fim`."""
    if fim <= inicio:
        return 0
    semanas, resto = divmod((fim - inicio).days, 7)
    dias = semanas * 5
    for i in range(1, resto + 1):
        if (inicio + timedelta(days=i)).weekday() < 5:
            dias += 1
    return dias


def _data(d: datetime | None) -> date | None:
    return d.date() if d is not None else None


def _iso(d: datetime | date | None) -> str | None:
    if d is None:
        return None
    if isinstance(d, datetime) and d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.isoformat()


@router.get("/painel", response_model=dict)
def painel(
    dominio: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _: Usuario = Depends(get_current_user),
    planta: int | None = Depends(planta_ativa_obrigatoria),
) -> JSONResponse:
    """Ordens com prazo, garantia e histórico de reparo do equipamento.

    Tudo o que a tela de manutenções mostra num pedido só: a lista com o
    atraso já calculado em dias úteis, os indicadores do mês e os reparos
    que a garantia ainda cobre.
    """
    # Só as colunas da tela: a lista traz o histórico inteiro, e montar ordem,
    # ativo e fornecedor como objetos era a maior parte do tempo.
    q = (
        _consulta_manutencoes(db, planta)
        .outerjoin(Ativo, Ativo.id == Manutencao.ativo_id)
        .outerjoin(Fornecedor, Fornecedor.id == Manutencao.fornecedor_id)
        .outerjoin(Usuario, Usuario.id == Manutencao.concluido_por_id)
        .with_entities(
            Manutencao.id, Manutencao.ativo_id, Manutencao.fornecedor_id, Manutencao.status, Manutencao.descricao,
            Manutencao.custo, Manutencao.data_abertura, Manutencao.data_conclusao, Manutencao.tecnico,
            Manutencao.comentario_conclusao, Manutencao.prazo_dias, Manutencao.em_garantia, Manutencao.orcamento,
            Manutencao.orcamento_status, Ativo.patrimonio, Ativo.numero_serie, Ativo.marca, Ativo.modelo,
            Ativo.valor, Ativo.data_garantia, Fornecedor.nome.label("fornecedor_nome"),
            Usuario.nome.label("concluido_por_nome"),
        )
    )
    if dominio:
        q = q.filter(Ativo.dominio == dominio)
    ordens = q.order_by(Manutencao.data_abertura.desc()).all()

    hoje = date.today()
    ano_atras = hoje - timedelta(days=365)
    inicio_mes = hoje.replace(day=1)
    # Histórico por equipamento: quantos reparos e quanto custaram em 12 meses.
    reparos: dict[int, list] = {}
    for m in ordens:
        if m.status != StatusManut.CANCELADA and _data(m.data_abertura) >= ano_atras:
            reparos.setdefault(m.ativo_id, []).append(m)

    abertas = (StatusManut.ABERTA, StatusManut.EM_ANDAMENTO)
    itens = []
    for m in ordens:
        aberta = m.status in abertas
        fim = hoje if aberta else (_data(m.data_conclusao) or hoje)
        dias = _dias_uteis(_data(m.data_abertura), fim)
        prazo = m.prazo_dias or SLA_DIAS_UTEIS
        historico = reparos.get(m.ativo_id, [])
        custo_12m = sum(float(x.custo or 0) for x in historico if x.id != m.id)
        pendente = float(m.orcamento or 0) if m.orcamento_status == "pendente" else float(m.custo or 0)
        valor = float(m.valor) if m.valor else None
        garantia = m.data_garantia
        itens.append({
            "id": m.id,
            "os": f"OS-{m.id:04d}",
            "ativo_id": m.ativo_id,
            "patrimonio": m.patrimonio,
            "numero_serie": m.numero_serie,
            "modelo": " ".join(filter(None, [m.marca, m.modelo])),
            "descricao": m.descricao,
            "fornecedor_id": m.fornecedor_id,
            "fornecedor_nome": m.fornecedor_nome,
            "tecnico": m.tecnico,
            "em_garantia": bool(m.em_garantia),
            "status": m.status.value,
            "data_abertura": _iso(m.data_abertura),
            "data_conclusao": _iso(m.data_conclusao),
            "dias_uteis": dias,
            "prazo_dias": prazo,
            "fora_prazo": aberta and dias > prazo,
            "custo": float(m.custo) if m.custo is not None else None,
            "orcamento": float(m.orcamento) if m.orcamento is not None else None,
            "orcamento_status": m.orcamento_status,
            "garantia_fim": _iso(garantia),
            "garantia_vigente": garantia is not None and garantia >= hoje,
            "reparos_12m": len(historico),
            "custo_12m": round(custo_12m + pendente, 2),
            "valor_ativo": valor,
            "percentual_valor": round((custo_12m + pendente) / valor * 100) if valor else None,
            "avaliar_troca": bool(valor) and (custo_12m + pendente) >= valor * LIMITE_TROCA,
            "comentario_conclusao": m.comentario_conclusao,
            "concluido_por_nome": m.concluido_por_nome,
        })

    em_aberto = [i for i in itens if i["status"] in ("aberta", "em_andamento")]

    def no_mes(i: dict) -> bool:
        return i["status"] == "concluida" and i["data_conclusao"] is not None             and date.fromisoformat(i["data_conclusao"][:10]) >= inicio_mes

    def media_reparo(de: int, ate: int) -> float | None:
        prazos = [
            (m.data_conclusao - m.data_abertura).total_seconds() / 86400
            for m in ordens
            if m.status == StatusManut.CONCLUIDA and m.data_conclusao is not None
            and de <= (hoje - m.data_conclusao.date()).days < ate
        ]
        return round(sum(prazos) / len(prazos), 1) if prazos else None

    # Resposta pronta: já é só texto e número, sem a conversão item a item.
    return JSONResponse({
        "sla_dias": SLA_DIAS_UTEIS,
        "limite_troca": int(LIMITE_TROCA * 100),
        "resumo": {
            "abertas": len(em_aberto),
            "com_fornecedor": sum(1 for i in em_aberto if i["fornecedor_id"]),
            "com_equipe": sum(1 for i in em_aberto if not i["fornecedor_id"]),
            "fora_prazo": sum(1 for i in em_aberto if i["fora_prazo"]),
            "orcamentos_pendentes": sum(1 for i in em_aberto if i["orcamento_status"] == "pendente"),
            "custo_mes": round(sum(i["custo"] or 0 for i in itens if no_mes(i)), 2),
            "evitado_garantia_mes": round(sum(i["orcamento"] or 0 for i in itens if no_mes(i) and i["em_garantia"]), 2),
            "tempo_medio_dias": media_reparo(0, 90),
            "tempo_medio_anterior": media_reparo(90, 180),
        },
        "itens": itens,
        # Em conserto pago enquanto a garantia do fabricante ainda vale.
        "na_garantia": [i for i in em_aberto if i["garantia_vigente"] and not i["em_garantia"]],
    })


@router.post("/{manut_id}/orcamento")
def decidir_orcamento(
    manut_id: int,
    request: Request,
    aprovar: bool = Body(..., embed=True),
    db: Session = Depends(get_db),
    user: Usuario = Depends(require_write),
    planta: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Aprova o orçamento (vira o custo e a ordem segue) ou recusa."""
    manut = _buscar_manutencao(db, manut_id, planta)
    if manut.orcamento_status != "pendente":
        raise HTTPException(400, "Não há orçamento esperando decisão nesta ordem.")
    if manut.status not in (StatusManut.ABERTA, StatusManut.EM_ANDAMENTO):
        raise HTTPException(400, "A ordem já foi encerrada.")
    manut.orcamento_status = "aprovado" if aprovar else "recusado"
    manut.orcamento_decidido_por_id = user.id
    manut.orcamento_decidido_em = datetime.now(timezone.utc)
    if aprovar:
        manut.custo = 0 if manut.em_garantia else manut.orcamento
        manut.status = StatusManut.EM_ANDAMENTO
    audit(db, user, "orcamento_" + manut.orcamento_status, "manutencao", manut.id, ip=_ip(request),
          diff={"orcamento": float(manut.orcamento or 0)})
    db.commit()
    return {"id": manut.id, "orcamento_status": manut.orcamento_status, "status": manut.status.value,
            "custo": float(manut.custo) if manut.custo is not None else None}


@router.get("/{manut_id}", response_model=ManutencaoOut)
def get_manutencao(
    manut_id: int, db: Session = Depends(get_db), _: Usuario = Depends(get_current_user),
    planta: int | None = Depends(planta_ativa_obrigatoria),
):
    return _buscar_manutencao(db, manut_id, planta)


@router.post("", response_model=ManutencaoOut, status_code=201)
def create_manutencao(
    body: ManutencaoCreate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_write),
    planta: int | None = Depends(planta_ativa_obrigatoria),
):
    q = db.query(Ativo).filter(Ativo.id == body.ativo_id, Ativo.deleted_at.is_(None))
    ativo = aplicar_filtro(q, Ativo, planta).first()
    if ativo is None:
        raise HTTPException(404, "Ativo não encontrado")
    if ativo.status == StatusAtivo.DESCARTADO:
        raise HTTPException(400, "Ativo descartado não pode ir para manutenção")

    manut = Manutencao(**body.model_dump())
    if manut.orcamento is not None:
        manut.orcamento_status = "pendente"
    db.add(manut)
    db.flush()
    # Abrir manutenção → status do ativo vira manutencao.
    ativo.status = StatusAtivo.MANUTENCAO
    audit(db, user, "create", "manutencao", manut.id, ip=_ip(request), diff=body.model_dump())
    db.commit()
    db.refresh(manut)
    return manut


@router.patch("/{manut_id}", response_model=ManutencaoOut)
def update_manutencao(
    manut_id: int, body: ManutencaoUpdate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_write),
    planta: int | None = Depends(planta_ativa_obrigatoria),
):
    manut = _buscar_manutencao(db, manut_id, planta)
    data = body.model_dump(exclude_unset=True)
    novo_status = data.get("status")

    # Concluir EXIGE comentário (o que foi feito / laudo). A validação fica aqui
    # e não só na tela: a tela pode ser contornada, a regra de negócio não.
    if novo_status == StatusManut.CONCLUIDA:
        comentario = (data.get("comentario_conclusao") or manut.comentario_conclusao or "").strip()
        if not comentario:
            raise HTTPException(
                400,
                "Informe um comentário do que foi feito para concluir a manutenção.",
            )
        data["comentario_conclusao"] = comentario

    # Orçamento novo (ou outro valor) volta a esperar a decisão.
    if data.get("orcamento") is not None and (
        manut.orcamento is None or float(manut.orcamento) != float(data["orcamento"])
    ):
        manut.orcamento_status = "pendente"
        manut.orcamento_decidido_por_id = None
        manut.orcamento_decidido_em = None

    for k, v in data.items():
        setattr(manut, k, v)

    if novo_status in (StatusManut.CONCLUIDA, StatusManut.CANCELADA):
        manut.data_conclusao = manut.data_conclusao or datetime.now(timezone.utc)
        # Registra AUTOMATICAMENTE quem fechou a ordem, pelo usuário logado.
        if manut.concluido_por_id is None:
            manut.concluido_por_id = user.id
        _restaurar_status_ativo(db, manut.ativo)
    elif novo_status in (StatusManut.ABERTA, StatusManut.EM_ANDAMENTO):
        manut.ativo.status = StatusAtivo.MANUTENCAO
        # Reabrir a ordem limpa a conclusão anterior.
        manut.data_conclusao = None
        manut.concluido_por_id = None
        manut.comentario_conclusao = None

    audit(db, user, "update", "manutencao", manut.id, ip=_ip(request), diff=data)
    db.commit()
    db.refresh(manut)
    return manut


@router.delete("/{manut_id}", status_code=204)
def delete_manutencao(
    manut_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_delete),
    planta: int | None = Depends(planta_ativa_obrigatoria),
):
    manut = _buscar_manutencao(db, manut_id, planta)
    manut.deleted_at = datetime.now(timezone.utc)
    audit(db, user, "delete", "manutencao", manut.id, ip=_ip(request))
    db.commit()


# ---------------------------------------------------------------------------
# Anexos
# ---------------------------------------------------------------------------
@router.post("/{manut_id}/anexos")
def upload_anexo(
    manut_id: int,
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: Usuario = Depends(require_write),
    planta: int | None = Depends(planta_ativa_obrigatoria),
):
    _buscar_manutencao(db, manut_id, planta)

    conteudo = ler_arquivo(file, MAX_ANEXO)
    nome = (file.filename or "arquivo").replace("\\", "/").rsplit("/", 1)[-1]
    mime, extensao = validar_anexo(conteudo, nome)
    radical = "".join(c for c in Path(nome).stem if c.isprintable()).strip(" .") or "arquivo"
    pasta = Path(settings.media_dir) / "anexos"
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / uuid4().hex
    anexo = Anexo(
        entidade="manutencao",
        entidade_id=manut_id,
        nome_arquivo=f"{radical[:240]}{extensao}",
        caminho=str(destino),
        mime_type=mime,
        tamanho=len(conteudo),
        uploaded_by=user.id,
    )
    try:
        destino.write_bytes(conteudo)
        db.add(anexo)
        audit(db, user, "anexo", "manutencao", manut_id, ip=_ip(request), diff={"arquivo": anexo.nome_arquivo})
        db.commit()
    except Exception:
        db.rollback()
        destino.unlink(missing_ok=True)
        raise
    db.refresh(anexo)
    return {"id": anexo.id, "nome_arquivo": anexo.nome_arquivo, "tamanho": anexo.tamanho, "mime_type": anexo.mime_type}


@router.get("/{manut_id}/anexos")
def list_anexos(
    manut_id: int, db: Session = Depends(get_db), _: Usuario = Depends(get_current_user),
    planta: int | None = Depends(planta_ativa_obrigatoria),
):
    _buscar_manutencao(db, manut_id, planta)
    return db.query(Anexo).filter(Anexo.entidade == "manutencao", Anexo.entidade_id == manut_id, Anexo.deleted_at.is_(None)).all()


@router.get("/{manut_id}/anexos/{anexo_id}/download")
def download_anexo(
    manut_id: int, anexo_id: int, db: Session = Depends(get_db), _: Usuario = Depends(get_current_user),
    planta: int | None = Depends(planta_ativa_obrigatoria),
):
    _buscar_manutencao(db, manut_id, planta)
    anexo = (
        db.query(Anexo)
        .filter(Anexo.id == anexo_id, Anexo.entidade == "manutencao", Anexo.entidade_id == manut_id, Anexo.deleted_at.is_(None))
        .first()
    )
    if anexo is None or not os.path.exists(anexo.caminho):
        raise HTTPException(404, "Anexo não encontrado")
    return FileResponse(anexo.caminho, media_type=anexo.mime_type or "application/octet-stream",
                        filename=anexo.nome_arquivo, headers={"Cache-Control": "private, no-store"})
