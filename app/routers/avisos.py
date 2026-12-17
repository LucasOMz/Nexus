"""Avisos do usuário: lista com abas, lido, silenciar e como cada aviso chega.

Cada pessoa só mexe nos próprios avisos: os ids são sempre procurados junto
com o `usuario_id` de quem chama, e um id de outra pessoa responde 404.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.database import get_db
from app.models.aviso import AvisoUsuario
from app.models.core import Usuario
from app.models.notificacao import ConfiguracaoSMTP, PreferenciaNotificacao
from app.services import avisos as svc
from app.services import notificacoes_email

router = APIRouter(prefix="/avisos", tags=["avisos"])
DIAS_SEMANA = {1: "segunda", 2: "terça", 3: "quarta", 4: "quinta", 5: "sexta", 6: "sábado", 7: "domingo"}


def _recebimento(db: Session, user: Usuario) -> dict:
    """O que chega por e-mail e quando sai o resumo, lido das preferências."""
    smtp = db.get(ConfiguracaoSMTP, 1)
    smtp_ok = bool(smtp and smtp.ativo and smtp.host)
    prefs = {p.chave: p for p in db.scalars(select(PreferenciaNotificacao).where(PreferenciaNotificacao.usuario_id == user.id))}
    por_email, semanais = [], []
    for chave, meta in notificacoes_email.CATALOGO.items():
        p = prefs.get(chave)
        ligado = p.ativo if p else True
        freq = p.frequencia if p else meta["padrao"]
        if not ligado or freq == "desligada":
            continue
        por_email.append(chave)
        if freq == "semanal":
            semanais.append(p)
    resumo = None
    if semanais:
        p = next((x for x in semanais if x is not None), None)
        dias = [int(d) for d in ((p.dias_semana if p else None) or "1").split(",") if d.strip().isdigit()]
        resumo = {"dias": ", ".join(DIAS_SEMANA.get(d, "?") for d in dias) or "segunda", "hora": f"{(p.hora if p else 8):02d}:00"}
    grupos = [rot.lower() for tipo, (rot, _) in svc.TIPOS.items() if any(c in por_email for c in svc.EMAIL_DO_TIPO.get(tipo, ()))]
    return {"email_ativo": smtp_ok and bool(user.email), "smtp_configurado": smtp_ok, "tem_email": bool(user.email),
            "email_tipos": grupos, "email_chaves": por_email, "resumo_semanal": resumo}


@router.get("")
def listar(
    filtro: Literal["todos", "nao_lidos", "acao"] = Query(default="todos"),
    tipo: str | None = Query(default=None, max_length=40),
    limite: int = Query(default=30, ge=1, le=200),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
) -> dict:
    svc.sincronizar(db, user)
    db.commit()
    momento = svc.agora()
    todos = db.scalars(select(AvisoUsuario).where(AvisoUsuario.usuario_id == user.id)
                       .order_by(AvisoUsuario.criado_em.desc(), AvisoUsuario.id.desc())).all()
    visiveis = [a for a in todos if not svc.silenciado(a, momento)]
    silenciados = [a for a in todos if svc.silenciado(a, momento) and a.resolvido_em is None]

    def passa(a: AvisoUsuario, aba: str) -> bool:
        if aba == "nao_lidos":
            return a.lido_em is None and a.resolvido_em is None
        if aba == "acao":
            return a.pede_acao and a.resolvido_em is None
        return True

    contagens = {aba: sum(1 for a in visiveis if passa(a, aba)) for aba in ("todos", "nao_lidos", "acao")}
    tipos = {}
    for a in visiveis:
        if passa(a, filtro):
            tipos[a.tipo] = tipos.get(a.tipo, 0) + 1
    lista = [a for a in visiveis if passa(a, filtro) and (not tipo or a.tipo == tipo)]
    recebimento = _recebimento(db, user)
    chaves_email = set(recebimento["email_chaves"])
    por_email = sum(1 for a in visiveis if passa(a, "nao_lidos")
                    and any(c in chaves_email for c in svc.EMAIL_DO_TIPO.get(a.tipo, ()))) if recebimento["email_ativo"] else 0
    return {
        "itens": [svc.serializar(a) for a in lista[:limite]],
        "tem_mais": len(lista) > limite,
        "contagens": contagens,
        "tipos": [{"tipo": t, "rotulo": svc.TIPOS.get(t, (t, ""))[0], "quantidade": n} for t, n in sorted(tipos.items())],
        "silenciados": [svc.serializar(a) for a in silenciados],
        "recebimento": recebimento,
        "novos_por_email": por_email,
        "retencao_dias": svc.DIAS_RETENCAO,
    }


def _meu(db: Session, user: Usuario, aviso_id: int) -> AvisoUsuario:
    aviso = db.scalar(select(AvisoUsuario).where(AvisoUsuario.id == aviso_id, AvisoUsuario.usuario_id == user.id))
    if aviso is None:
        raise HTTPException(404, "Aviso não encontrado.")
    return aviso


class LidosIn(BaseModel):
    ids: list[int] | None = Field(default=None, max_length=500)


@router.post("/lidos")
def marcar_lidos(body: LidosIn | None = None, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    """Marca como lidos os ids enviados, ou todos os não lidos."""
    q = select(AvisoUsuario).where(AvisoUsuario.usuario_id == user.id, AvisoUsuario.lido_em.is_(None))
    if body and body.ids is not None:
        q = q.where(AvisoUsuario.id.in_(body.ids))
    momento = svc.agora()
    n = 0
    for a in db.scalars(q):
        a.lido_em = momento
        n += 1
    db.commit()
    return {"marcados": n, "nao_lidos": svc.nao_lidos(db, user)}


@router.post("/{aviso_id}/lido")
def marcar_lido(aviso_id: int, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    aviso = _meu(db, user, aviso_id)
    aviso.lido_em = aviso.lido_em or svc.agora()
    db.commit()
    return svc.serializar(aviso)


@router.post("/{aviso_id}/nao-lido")
def marcar_nao_lido(aviso_id: int, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    aviso = _meu(db, user, aviso_id)
    aviso.lido_em = None
    db.commit()
    return svc.serializar(aviso)


class SilenciarIn(BaseModel):
    horas: int = Field(default=24, ge=1, le=24 * 7)


@router.post("/{aviso_id}/silenciar")
def silenciar(aviso_id: int, body: SilenciarIn | None = None, db: Session = Depends(get_db),
              user: Usuario = Depends(get_current_user)) -> dict:
    aviso = _meu(db, user, aviso_id)
    aviso.silenciado_ate = svc.agora() + timedelta(hours=(body or SilenciarIn()).horas)
    aviso.lido_em = aviso.lido_em or svc.agora()
    db.commit()
    return svc.serializar(aviso)


@router.delete("/{aviso_id}/silenciar")
def reativar(aviso_id: int, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    aviso = _meu(db, user, aviso_id)
    aviso.silenciado_ate = None
    db.commit()
    return svc.serializar(aviso)
