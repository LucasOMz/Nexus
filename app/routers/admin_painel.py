"""Administração: saúde do sistema, dados de acesso por conta e sincronização com o AD.

Fica fora de `/usuarios` de propósito: aquela lista é lida por qualquer
pessoa logada (para escolher responsável, por exemplo). MFA e último acesso
são informação de segurança e só saem para administradores.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import require_admin
from app.core.permissoes import eh_admin, pode_modulo
from app.database import get_db
from app.models.core import Usuario
from app.services import backup_service, ldap_service
from app.services.audit_service import audit
from app.services.config_service import obter_config
from app.services.painel_gestor import DIAS_COLETA, PainelGestor

router = APIRouter(prefix="/admin", tags=["admin"])

DIAS_SEM_ACESSO = 30


class _SemFiltros:
    departamento_id = categoria_id = dominio = None


def _utc(valor: datetime | None) -> datetime | None:
    if valor is not None and valor.tzinfo is None:
        return valor.replace(tzinfo=timezone.utc)
    return valor


def _saude_backup() -> dict:
    try:
        painel = backup_service.painel_backups()["status"]
    except Exception as exc:  # noqa: BLE001 — a tela não pode cair por causa da pasta
        return {"ok": False, "mensagem": f"Não foi possível ler a pasta de backups ({type(exc).__name__})."}
    ultimo = painel.get("ultimo") or {}
    return {"ok": bool(painel.get("ok")) and not painel.get("alerta_atrasado"),
            "horas_atras": ultimo.get("horas_atras"), "total": painel.get("total", 0),
            "mensagem": painel.get("mensagem")}


def _saude_ad(db: Session) -> dict:
    cfg = obter_config(db)
    contas = db.scalar(db.query(func.count(Usuario.id)).filter(
        Usuario.deleted_at.is_(None), Usuario.origem == "ad").statement) or 0
    return {"ativo": bool(cfg.ldap_ativo and cfg.ldap_servidor), "contas": contas,
            "sincronizado_em": _utc(cfg.ldap_sincronizado_em), "mensagem": cfg.ldap_sincronizado_msg}


def _saude_agente(db: Session, user: Usuario) -> dict:
    try:
        coleta = PainelGestor(db, user, None, _SemFiltros()).resumo("coleta")
    except Exception:  # noqa: BLE001
        return {"total": 0, "recentes": 0, "pendentes": 0, "dias": DIAS_COLETA}
    return {"total": coleta["total"], "recentes": coleta["recentes"], "pendentes": coleta["pendentes"],
            "situacoes": coleta["situacoes"], "dias": DIAS_COLETA}


@router.get("/painel")
def painel(db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> dict:
    usuarios = db.query(Usuario).filter(Usuario.deleted_at.is_(None)).all()
    agora = datetime.now(timezone.utc)
    limite = agora - timedelta(days=DIAS_SEM_ACESSO)
    ativos = [u for u in usuarios if u.ativo]
    sem_mfa = [u for u in ativos if not u.mfa_ativo]
    parados = [u for u in ativos if u.id != user.id and (_utc(u.ultimo_acesso_em) or _utc(u.created_at) or agora) < limite]
    return {
        "saude": {
            "backup": _saude_backup(),
            "ad": _saude_ad(db),
            "agente": _saude_agente(db, user),
            "mfa": {"sem_mfa": len(sem_mfa),
                    "com_financeiro": sum(1 for u in sem_mfa if eh_admin(u) or pode_modulo(u, "financeiro"))},
        },
        "dias_sem_acesso": DIAS_SEM_ACESSO,
        "parados": [u.id for u in parados],
        "contas": {u.id: {"mfa_ativo": bool(u.mfa_ativo), "ultimo_acesso_em": _utc(u.ultimo_acesso_em)} for u in usuarios},
    }


@router.post("/ad/sincronizar")
def sincronizar_ad(request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> dict:
    """Confere as contas do AD com o diretório.

    O AD manda no **nome**; o Nexus manda no acesso. Por isso a sincronização
    só atualiza nomes. Conta desativada ou apagada no diretório não é
    desativada aqui sozinha: volta na lista para o administrador decidir.
    """
    cfg = obter_config(db)
    if not (cfg.ldap_ativo and cfg.ldap_servidor):
        raise HTTPException(400, "A autenticação pelo AD não está ativa. Configure em Autenticação (AD).")
    contas = (db.query(Usuario)
              .filter(Usuario.deleted_at.is_(None), Usuario.origem == "ad", Usuario.login_ad.isnot(None)).all())
    ok, mensagem, achados = ldap_service.buscar_varios(cfg, [u.login_ad for u in contas])
    agora = datetime.now(timezone.utc)
    if not ok:
        cfg.ldap_sincronizado_msg = mensagem
        db.commit()
        raise HTTPException(502, mensagem)
    renomeados, fora = [], []
    for u in contas:
        dados = achados.get(u.login_ad)
        if dados is None or dados["desativada"]:
            if u.ativo:
                fora.append({"id": u.id, "nome": u.nome, "login": u.login_ad,
                             "motivo": "desativada no AD" if dados else "não existe mais no AD"})
            continue
        if dados["nome"] and dados["nome"] != u.nome:
            renomeados.append({"id": u.id, "de": u.nome, "para": dados["nome"]})
            u.nome = dados["nome"]
    cfg.ldap_sincronizado_em = agora
    cfg.ldap_sincronizado_msg = (f"{len(contas)} contas conferidas · {len(renomeados)} nome(s) atualizado(s)"
                                 + (f" · {len(fora)} fora do AD" if fora else ""))
    audit(db, user, "sincronizar_ad", "usuario", None, ip=request.client.host if request.client else None,
          diff={"conferidas": len(contas), "renomeados": renomeados, "fora_do_ad": [f["id"] for f in fora]})
    db.commit()
    return {"conferidas": len(contas), "renomeados": renomeados, "fora_do_ad": fora,
            "mensagem": cfg.ldap_sincronizado_msg, "sincronizado_em": agora}
