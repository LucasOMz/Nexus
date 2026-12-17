"""Tela de login: o que ela mostra antes de entrar, e "Esqueci a senha".

## Esqueci a senha

1. `POST /auth/esqueci-senha` sempre responde a mesma coisa, exista a conta ou
   não: a resposta não pode servir para descobrir quem tem acesso.
2. Só contas **locais** com e-mail recebem o link. Conta de rede (AD) troca a
   senha no domínio; o Nexus não guarda essa senha.
3. O link leva um token aleatório; o banco guarda só o hash. Vale 30 minutos,
   uma vez, e um pedido novo invalida o anterior.
4. `POST /auth/redefinir-senha` troca a senha e encerra todas as sessões
   abertas. A verificação em duas etapas continua valendo: redefinir a senha
   não dá acesso a quem não tem o celular.
"""
from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import __version__
from app.config import settings
from app.core.security import hash_password
from app.database import get_db
from app.models.core import Usuario
from app.models.senha import RedefinicaoSenha
from app.services import email_service, sessoes
from app.services.audit_service import audit
from app.services.config_service import obter_config


def _limite(chave: str) -> bool:
    # O mesmo limitador do login, lido na hora: os testes o trocam no módulo `auth`.
    from app.routers import auth

    return auth.login_limiter.is_allowed(chave)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

VALIDADE = timedelta(minutes=30)
RESPOSTA_PEDIDO = ("Se houver uma conta do Nexus com esse usuário, enviamos um link para o e-mail cadastrado. "
                   "O link vale 30 minutos.")


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _smtp_ok(db: Session) -> bool:
    return email_service.pronto(db)[0]


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.get("/tela-login")
def tela_login(db: Session = Depends(get_db)) -> dict:
    """O que a tela de login mostra antes de alguém entrar.

    Nada aqui identifica usuário: versão, ambiente, se o AD está ligado e se a
    recuperação de senha por e-mail funciona.
    """
    cfg = obter_config(db)
    producao = settings.env.lower() == "production"
    return {
        "versao": __version__,
        "ambiente": "produção" if producao else ("homologação" if settings.env.lower() in ("staging", "homologacao") else "desenvolvimento"),
        "empresa": cfg.empresa_nome,
        "frase": cfg.empresa_rodape,
        "ad_ativo": bool(cfg.ldap_ativo),
        # Em produção o administrador sempre tem verificação em duas etapas.
        "mfa_administrador": producao,
        "recuperar_por_email": _smtp_ok(db),
    }


class PedidoIn(BaseModel):
    identificador: str = Field(min_length=1, max_length=200)


@router.post("/esqueci-senha", status_code=202)
def esqueci_senha(body: PedidoIn, request: Request, db: Session = Depends(get_db)) -> dict:
    ip = _ip(request)
    ident = body.identificador.strip().lower()
    for chave in (f"senha:{ip}", f"senha:{ident}"):
        if not _limite(chave):
            raise HTTPException(429, "Muitos pedidos. Aguarde um instante.", headers={"Retry-After": "60"})
    if not _smtp_ok(db):
        # Sem e-mail configurado não há como entregar o link. Isso é da
        # instalação, não da conta: dizer não revela nada sobre o usuário.
        raise HTTPException(409, "A recuperação por e-mail não está configurada. Peça ao administrador para redefinir sua senha.")

    user = db.scalar(select(Usuario).where(
        or_(func.lower(Usuario.email) == ident, func.lower(Usuario.login_ad) == ident), Usuario.deleted_at.is_(None)))
    if user is None or not user.ativo or user.origem != "local" or not user.email:
        return {"mensagem": RESPOSTA_PEDIDO}

    # Um pedido novo invalida os anteriores: só o último link funciona.
    for antigo in db.scalars(select(RedefinicaoSenha).where(RedefinicaoSenha.usuario_id == user.id,
                                                            RedefinicaoSenha.usado_em.is_(None))):
        antigo.usado_em = _agora()
    token = secrets.token_urlsafe(32)
    db.add(RedefinicaoSenha(usuario_id=user.id, token_hash=_hash(token), expira_em=_agora() + VALIDADE, ip=ip))
    origem = str(request.base_url).rstrip("/")
    link = f"{origem}/#/redefinir-senha?token={token}"
    corpo = (f"Olá, {user.nome or ''}\n\nRecebemos um pedido para redefinir a senha do Nexus.\n\n"
             f"Para escolher uma senha nova, abra o link abaixo (vale 30 minutos e uma única vez):\n{link}\n\n"
             "Se não foi você, ignore este e-mail: sua senha continua a mesma.")
    try:
        email_service.enviar(db, user.email, "Redefinição de senha do Nexus", corpo)
    except Exception:  # noqa: BLE001 — a falha não pode revelar se a conta existe
        log.exception("Falha ao enviar o e-mail de redefinição de senha")
        db.rollback()
        return {"mensagem": RESPOSTA_PEDIDO}
    audit(db, user, "pedir_redefinicao_senha", "usuario", user.id, ip=ip)
    db.commit()
    return {"mensagem": RESPOSTA_PEDIDO}


class RedefinirIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    senha_nova: str = Field(max_length=200)
    confirmacao: str = Field(max_length=200)


@router.post("/redefinir-senha")
def redefinir_senha(body: RedefinirIn, request: Request, db: Session = Depends(get_db)) -> dict:
    from app.routers.auth import _validar_senha_nova

    ip = _ip(request)
    if not _limite(f"redefinir:{ip}"):
        raise HTTPException(429, "Muitas tentativas. Aguarde um instante.", headers={"Retry-After": "60"})
    pedido = db.scalar(select(RedefinicaoSenha).where(RedefinicaoSenha.token_hash == _hash(body.token))
                       .with_for_update())
    invalido = HTTPException(400, "Este link de redefinição expirou ou já foi usado. Peça um novo em \"Esqueci a senha\".")
    if pedido is None or pedido.usado_em is not None or _utc(pedido.expira_em) <= _agora():
        raise invalido
    user = db.get(Usuario, pedido.usuario_id)
    if user is None or user.deleted_at is not None or not user.ativo or user.origem != "local":
        raise invalido
    if body.senha_nova != body.confirmacao:
        raise HTTPException(400, "A confirmação não confere com a senha nova.")
    _validar_senha_nova(body.senha_nova, user.nome)

    pedido.usado_em = _agora()
    sessoes.revogar_do_usuario(db, user)
    user.senha_hash = hash_password(body.senha_nova)
    user.senha_temporaria = False
    audit(db, user, "redefinir_senha", "usuario", user.id, ip=ip)
    db.commit()
    return {"ok": True, "mensagem": "Senha redefinida. Entre com a senha nova."}
