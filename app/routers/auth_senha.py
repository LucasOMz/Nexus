"""Tela de login: o que ela mostra antes de entrar.

Não há "Esqueci a senha" no Nexus: a senha é a da rede. Quem a esqueceu troca
no domínio (AD), pelo procedimento de TI, e a senha nova já vale no próximo
login, porque o Nexus confere direto no AD e não guarda essa senha.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import __version__
from app.config import settings
from app.database import get_db
from app.services.config_service import obter_config

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/tela-login")
def tela_login(db: Session = Depends(get_db)) -> dict:
    """O que a tela de login mostra antes de alguém entrar.

    Nada aqui identifica usuário: versão, ambiente e se o AD está ligado.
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
    }
