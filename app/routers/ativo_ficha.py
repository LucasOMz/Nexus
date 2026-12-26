"""Página do ativo: resumo da ficha, anexos e lembrete de renovação da garantia."""
from __future__ import annotations

import os
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.core.deps import get_current_user, require_delete, require_module, require_write
from app.core.permissoes import pode_inventario, pode_modulo, so_dados_basicos
from app.core.planta import aplicar_filtro, planta_ativa_obrigatoria
from app.core.uploads import MAX_ANEXO, ler_arquivo, validar_anexo
from app.database import get_db
from app.models.core import Anexo, Ativo, Usuario
from app.models.kanban import Atividade, AtividadeResponsavel, Bucket
from app.services import donos, ficha_ativo
from app.services.audit_service import audit

router = APIRouter(prefix="/ativos", tags=["ativos"], dependencies=[Depends(require_module("ativos"))])

ANTECEDENCIA_LEMBRETE = timedelta(days=30)


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _ativo(db: Session, ativo_id: int, planta_id: int | None, user: Usuario) -> Ativo:
    ativo = aplicar_filtro(
        db.query(Ativo).filter(Ativo.id == ativo_id, Ativo.deleted_at.is_(None)), Ativo, planta_id,
    ).first()
    if ativo is None or not pode_inventario(user, ativo.dominio.value):
        raise HTTPException(404, "Ativo não encontrado")
    return ativo


@router.get("/{ativo_id}/ficha")
def ficha(
    ativo_id: int, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    ativo = _ativo(db, ativo_id, planta_id, user)
    return ficha_ativo.montar(db, ativo, user, restrito=so_dados_basicos(user))


@router.get("/{ativo_id}/donos")
def donos_do_ativo(
    ativo_id: int, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> list[dict]:
    """Quem já ficou com o equipamento, do mais novo para o mais antigo."""
    ativo = _ativo(db, ativo_id, planta_id, user)
    if so_dados_basicos(user):
        return []
    return [donos.saida(p) for p in reversed(donos.posses(db, [ativo.id])[ativo.id])]


# ---------------------------------------------------------------------------
# Anexos (nota fiscal, laudo, foto da etiqueta...)
# ---------------------------------------------------------------------------
def _anexo_saida(anexo: Anexo) -> dict:
    return {"id": anexo.id, "nome_arquivo": anexo.nome_arquivo, "tamanho": anexo.tamanho,
            "mime_type": anexo.mime_type, "enviado_em": ficha_ativo.utc(anexo.created_at),
            "enviado_por": getattr(anexo.usuario, "nome", None)}


def _anexo(db: Session, ativo: Ativo, anexo_id: int) -> Anexo:
    anexo = db.scalar(select(Anexo).where(Anexo.id == anexo_id, Anexo.entidade == "ativo",
                                          Anexo.entidade_id == ativo.id, Anexo.deleted_at.is_(None)))
    if anexo is None:
        raise HTTPException(404, "Anexo não encontrado")
    return anexo


@router.get("/{ativo_id}/anexos")
def listar_anexos(
    ativo_id: int, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> list[dict]:
    ativo = _ativo(db, ativo_id, planta_id, user)
    if so_dados_basicos(user):
        return []
    anexos = db.scalars(select(Anexo).where(Anexo.entidade == "ativo", Anexo.entidade_id == ativo.id,
                                            Anexo.deleted_at.is_(None)).order_by(Anexo.id.desc())).all()
    return [_anexo_saida(a) for a in anexos]


@router.post("/{ativo_id}/anexos", status_code=201)
def enviar_anexo(
    ativo_id: int, request: Request, file: UploadFile = File(...), db: Session = Depends(get_db),
    user: Usuario = Depends(require_write), planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    ativo = _ativo(db, ativo_id, planta_id, user)
    conteudo = ler_arquivo(file, MAX_ANEXO)
    nome = (file.filename or "arquivo").replace("\\", "/").rsplit("/", 1)[-1]
    mime, extensao = validar_anexo(conteudo, nome)
    radical = "".join(c for c in Path(nome).stem if c.isprintable()).strip(" .") or "arquivo"
    pasta = Path(settings.media_dir) / "anexos"
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / uuid4().hex
    anexo = Anexo(entidade="ativo", entidade_id=ativo.id, nome_arquivo=f"{radical[:240]}{extensao}",
                  caminho=str(destino), mime_type=mime, tamanho=len(conteudo), uploaded_by=user.id)
    try:
        destino.write_bytes(conteudo)
        db.add(anexo)
        audit(db, user, "anexo", "ativo", ativo.id, ip=_ip(request), diff={"arquivo": anexo.nome_arquivo})
        db.commit()
    except Exception:
        db.rollback()
        destino.unlink(missing_ok=True)
        raise
    db.refresh(anexo)
    return _anexo_saida(anexo)


@router.get("/{ativo_id}/anexos/{anexo_id}/download")
def baixar_anexo(
    ativo_id: int, anexo_id: int, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    ativo = _ativo(db, ativo_id, planta_id, user)
    if so_dados_basicos(user):
        raise HTTPException(404, "Anexo não encontrado")
    anexo = _anexo(db, ativo, anexo_id)
    if not os.path.exists(anexo.caminho):
        raise HTTPException(404, "Anexo não encontrado")
    return FileResponse(anexo.caminho, media_type=anexo.mime_type or "application/octet-stream",
                        filename=anexo.nome_arquivo, headers={"Cache-Control": "private, no-store"})


@router.delete("/{ativo_id}/anexos/{anexo_id}", status_code=204)
def excluir_anexo(
    ativo_id: int, anexo_id: int, request: Request, db: Session = Depends(get_db),
    user: Usuario = Depends(require_delete), planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> None:
    ativo = _ativo(db, ativo_id, planta_id, user)
    anexo = _anexo(db, ativo, anexo_id)
    anexo.deleted_at = datetime.now(timezone.utc)
    audit(db, user, "excluir_anexo", "ativo", ativo.id, ip=_ip(request), diff={"arquivo": anexo.nome_arquivo})
    db.commit()


# ---------------------------------------------------------------------------
# Lembrete de renovação da garantia → vira uma atividade no Kanban
# ---------------------------------------------------------------------------
@router.post("/{ativo_id}/lembrete-garantia", status_code=201)
def lembrar_garantia(
    ativo_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Cria a atividade "Renovar garantia" para quem clicou, 30 dias antes do fim.

    Se já existe uma aberta para o mesmo ativo, devolve a existente em vez
    de duplicar.
    """
    if not pode_modulo(user, "kanban"):
        raise HTTPException(403, "Seu usuário não tem acesso às Atividades.")
    ativo = _ativo(db, ativo_id, planta_id, user)
    if ativo.data_garantia is None:
        raise HTTPException(400, "Informe a data de fim da garantia antes de criar o lembrete.")
    titulo = ficha_ativo.titulo_lembrete(ativo)
    existente = db.scalar(select(Atividade).where(
        Atividade.titulo == titulo, Atividade.deleted_at.is_(None),
        Atividade.concluida_em.is_(None), Atividade.arquivada_em.is_(None)).limit(1))
    if existente is not None:
        return {"id": existente.id, "prazo": existente.prazo, "criada": False}

    bucket = db.scalar(select(Bucket).where(
        Bucket.planta_id == ativo.planta_id, Bucket.deleted_at.is_(None), Bucket.arquivado_em.is_(None),
    ).order_by(Bucket.ordem, Bucket.id).limit(1))
    if bucket is None:
        bucket = Bucket(planta_id=ativo.planta_id, nome="A fazer", ordem=0)
        db.add(bucket)
        db.flush()
    fim = datetime.combine(ativo.data_garantia, time(9), timezone.utc)
    prazo = max(fim - ANTECEDENCIA_LEMBRETE, datetime.now(timezone.utc))
    ultimo = db.scalar(select(Atividade.ordem).where(Atividade.bucket_id == bucket.id)
                       .order_by(Atividade.ordem.desc()).limit(1))
    modelo = " ".join(x for x in (ativo.marca, ativo.modelo) if x)
    atividade = Atividade(
        bucket_id=bucket.id, titulo=titulo, prazo=prazo, prioridade="normal", criado_por_id=user.id,
        ordem=(ultimo + 1) if ultimo is not None else 0,
        descricao=(f"{modelo} · NS {ativo.numero_serie}\nGarantia termina em "
                   f"{ativo.data_garantia.strftime('%d/%m/%Y')}. Renove ou planeje a troca."),
    )
    db.add(atividade)
    db.flush()
    db.add(AtividadeResponsavel(atividade_id=atividade.id, usuario_id=user.id))
    audit(db, user, "lembrete_garantia", "ativo", ativo.id, ip=_ip(request), diff={"atividade_id": atividade.id})
    db.commit()
    return {"id": atividade.id, "prazo": prazo, "criada": True}
