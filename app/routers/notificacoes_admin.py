"""Administração → Notificações: o servidor de e-mail, a mensagem padrão e a assinatura.

Quem recebe cada aviso, e quando, fica na tela do próprio empréstimo,
transferência, contrato ou impressora (`avisos_email.py`). O que saiu fica na
Auditoria.
"""
from __future__ import annotations

import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.core import segredos
from app.core.deps import require_admin
from app.database import get_db
from app.models.core import Usuario
from app.models.notificacao import ConfiguracaoSMTP
from app.services import email_assinatura, email_mensagem, email_service, notificacoes_email
from app.services.audit_service import audit

router = APIRouter(prefix="/notificacoes-email", tags=["notificacoes-email"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------
class SMTPIn(BaseModel):
    ativo: bool = False
    host: str | None = None
    porta: int = Field(default=587, ge=1, le=65535)
    seguranca: str = Field(default="tls", pattern="^(tls|ssl|nenhuma)$")
    usuario: str | None = None
    # `None` = não mexer na senha guardada. String vazia = apagar.
    senha: str | None = None
    remetente_email: str | None = None
    remetente_nome: str = "Nexus"
    responder_para: str | None = None
    hora_inicio: int = Field(default=7, ge=0, le=23)
    hora_fim: int = Field(default=19, ge=0, le=23)


class SMTPOut(BaseModel):
    ativo: bool
    host: str | None
    porta: int
    seguranca: str
    usuario: str | None
    tem_senha: bool
    remetente_email: str | None
    remetente_nome: str
    responder_para: str | None
    hora_inicio: int
    hora_fim: int
    pronto: bool
    motivo: str


class TesteIn(BaseModel):
    destinatario: str


class MensagemIn(BaseModel):
    """O que todo e-mail tem em comum. Texto vazio tira aquela parte."""

    assunto_prefixo: str = Field(default="[Nexus]", max_length=40)
    saudacao: str = Field(default=email_mensagem.SAUDACAO, max_length=200)
    assinatura: str = Field(default=email_mensagem.ASSINATURA, max_length=2000)

    @field_validator("assunto_prefixo", "saudacao")
    @classmethod
    def _uma_linha(cls, v: str) -> str:
        return " ".join(v.split())


class AssinaturaIn(BaseModel):
    """Campo vazio não aparece na assinatura."""

    ativa: bool = False
    nome: str = Field(default="", max_length=80)
    setor: str = Field(default="", max_length=120)
    telefone: str = Field(default="", max_length=60)
    email: str = Field(default="", max_length=200)
    site: str = Field(default="", max_length=200)
    rodape: str = Field(default="", max_length=400)
    # `None` = manter o logo guardado. Vazio = voltar ao do Nexus. Texto = imagem em base64.
    logo: str | None = None

    @field_validator("nome", "setor", "telefone", "email", "site", "rodape")
    @classmethod
    def _uma_linha(cls, v: str) -> str:
        return " ".join(v.split())


class PreviaIn(MensagemIn):
    aviso: str = "emprestimo_atrasado"


# ---------------------------------------------------------------------------
# SMTP (administrador)
# ---------------------------------------------------------------------------
def _config_ou_404(db: Session) -> ConfiguracaoSMTP:
    cfg = email_service.configuracao(db)
    if cfg is None:
        raise HTTPException(404, "SMTP não configurado.")
    return cfg


@router.get("/smtp", response_model=SMTPOut)
def obter_smtp(db: Session = Depends(get_db), _: Usuario = Depends(require_admin)) -> SMTPOut:
    """A configuração atual.

    A senha **nunca** volta — só o booleano `tem_senha`. Devolver o valor
    cifrado daria a quem lê a resposta uma cópia para quebrar offline.
    """
    cfg = email_service.configuracao(db)
    ok, motivo = email_service.pronto(db)

    if cfg is None:
        return SMTPOut(
            ativo=False, host=None, porta=587, seguranca="tls", usuario=None,
            tem_senha=False, remetente_email=None, remetente_nome="Nexus",
            responder_para=None, hora_inicio=7,
            hora_fim=19, pronto=False, motivo=motivo,
        )

    return SMTPOut(
        ativo=cfg.ativo,
        host=cfg.host,
        porta=cfg.porta,
        seguranca=cfg.seguranca,
        usuario=cfg.usuario,
        tem_senha=bool(cfg.senha_cifrada),
        remetente_email=cfg.remetente_email,
        remetente_nome=cfg.remetente_nome or "Nexus",
        responder_para=cfg.responder_para,
        hora_inicio=cfg.hora_inicio,
        hora_fim=cfg.hora_fim,
        pronto=ok,
        motivo=motivo,
    )


@router.put("/smtp", response_model=SMTPOut)
def salvar_smtp(
    body: SMTPIn,
    db: Session = Depends(get_db),
    user: Usuario = Depends(require_admin),
) -> SMTPOut:
    """Grava a configuração.

    ## A senha tem três estados

    - **ausente** (`None`) — mantém a guardada
    - **vazia** (`""`) — apaga
    - **com valor** — substitui, cifrada

    Sem essa distinção, abrir a tela e salvar apagaria a senha — porque ela
    nunca é enviada de volta ao navegador.
    """
    cfg = email_service.configuracao(db)
    if cfg is None:
        cfg = ConfiguracaoSMTP(id=1)
        db.add(cfg)

    cfg.ativo = body.ativo
    cfg.host = (body.host or "").strip() or None
    cfg.porta = body.porta
    cfg.seguranca = body.seguranca
    cfg.usuario = (body.usuario or "").strip() or None
    cfg.remetente_email = (body.remetente_email or "").strip() or None
    cfg.remetente_nome = (body.remetente_nome or "Nexus").strip()
    cfg.responder_para = (body.responder_para or "").strip() or None
    cfg.hora_inicio = body.hora_inicio
    cfg.hora_fim = body.hora_fim
    cfg.atualizado_em = datetime.now()
    cfg.atualizado_por_id = user.id

    if body.senha is not None:
        if body.senha == "":
            cfg.senha_cifrada = None
            cfg.senha_versao = None
        else:
            try:
                segredo = segredos.cifrar(body.senha)
            except segredos.ChaveMestraAusente as e:
                raise HTTPException(
                    400,
                    "A chave mestra não está configurada (NEXUS_CHAVE_LICENCAS). "
                    "Sem ela a senha não pode ser guardada com segurança.",
                ) from e
            if segredo is not None:
                cfg.senha_cifrada = segredo.cifrado
                cfg.senha_versao = segredo.versao

    db.commit()
    db.refresh(cfg)
    return obter_smtp(db, user)


@router.post("/smtp/testar")
def testar_smtp(
    body: TesteIn,
    db: Session = Depends(get_db),
    _: Usuario = Depends(require_admin),
) -> dict:
    """Envia uma mensagem de teste para o endereço informado.

    O erro volta com a mensagem do serviço, e não como 500: quem está
    configurando precisa saber **o que** falhou — credencial, porta ou DNS.
    """
    destinatario = (body.destinatario or "").strip()
    if not destinatario or "@" not in destinatario:
        raise HTTPException(400, "Informe um e-mail válido para o teste.")

    try:
        email_service.testar(db, destinatario)
    except email_service.SMTPNaoConfigurado as e:
        raise HTTPException(400, str(e)) from e
    except email_service.FalhaEnvio as e:
        raise HTTPException(400, str(e)) from e

    return {"ok": True, "mensagem": f"Teste enviado para {destinatario}."}


# ---------------------------------------------------------------------------
# Mensagem padrão (administrador)
# ---------------------------------------------------------------------------
@router.get("/mensagem")
def obter_mensagem(db: Session = Depends(get_db), _: Usuario = Depends(require_admin)) -> dict:
    cfg = email_service.configuracao(db)
    padrao = MensagemIn()
    return {
        "assunto_prefixo": cfg.assunto_prefixo if cfg else padrao.assunto_prefixo,
        "saudacao": cfg.saudacao if cfg and cfg.saudacao is not None else padrao.saudacao,
        "assinatura": cfg.assinatura if cfg and cfg.assinatura is not None else padrao.assinatura,
        "avisos": [{"chave": k, "nome": notificacoes_email.NOMES[k]} for k in notificacoes_email.EXEMPLOS],
    }


@router.put("/mensagem")
def salvar_mensagem(body: MensagemIn, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> dict:
    cfg = email_service.configuracao(db)
    if cfg is None:
        cfg = ConfiguracaoSMTP(id=1)
        db.add(cfg)
    cfg.assunto_prefixo, cfg.saudacao, cfg.assinatura = body.assunto_prefixo, body.saudacao, body.assinatura.strip()
    cfg.atualizado_em, cfg.atualizado_por_id = datetime.now(), user.id
    audit(db, user, "mensagem_padrao", "configuracao", None, ip=request.client.host if request.client else None, diff=body.model_dump())
    db.commit()
    return {"ok": True}


@router.post("/mensagem/previa")
def previa(body: PreviaIn, db: Session = Depends(get_db), _: Usuario = Depends(require_admin)) -> dict:
    """Como o e-mail fica com o texto que está na tela, antes de salvar."""
    exemplo = notificacoes_email.EXEMPLOS.get(body.aviso)
    if exemplo is None:
        raise HTTPException(404, "Aviso desconhecido.")
    assunto, texto, html = notificacoes_email.montar(exemplo, exemplo.itens)
    salva = email_service.configuracao(db)
    cfg = ConfiguracaoSMTP(
        saudacao=body.saudacao, assinatura=body.assinatura,
        assinatura_email=salva.assinatura_email if salva else None, assinatura_logo=salva.assinatura_logo if salva else None)
    pronto = email_mensagem.vestir(cfg, "Maria Silva", texto, html)[1]
    return {"assunto": f"{body.assunto_prefixo} {assunto}".strip(), "html": email_assinatura.para_a_tela(pronto, cfg)}


# ---------------------------------------------------------------------------
# Assinatura de e-mail (administrador)
# ---------------------------------------------------------------------------
@router.get("/assinatura")
def obter_assinatura(db: Session = Depends(get_db), _: Usuario = Depends(require_admin)) -> dict:
    cfg = email_service.configuracao(db)
    return {**email_assinatura.dados(cfg), "tem_logo": bool(cfg and cfg.assinatura_logo)}


def _aplicar_assinatura(cfg: ConfiguracaoSMTP, body: AssinaturaIn) -> None:
    cfg.assinatura_email = body.model_dump(exclude={"logo"})
    if body.logo is not None:
        cfg.assinatura_logo = email_assinatura.ler_logo(body.logo) if body.logo else None


@router.put("/assinatura")
def salvar_assinatura(body: AssinaturaIn, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> dict:
    if body.ativa and not body.nome:
        raise HTTPException(400, "Informe o nome que aparece na assinatura.")
    if body.email and not re.fullmatch(r"[^@\s]+@[^@\s]+", body.email):
        raise HTTPException(400, "Confira o e-mail da assinatura.")
    if body.site and not re.fullmatch(r"(https?://)?[\w.-]+(:\d+)?(/\S*)?", body.site):
        raise HTTPException(400, "Confira o site da assinatura.")
    cfg = email_service.configuracao(db)
    if cfg is None:
        cfg = ConfiguracaoSMTP(id=1)
        db.add(cfg)
    _aplicar_assinatura(cfg, body)
    cfg.atualizado_em, cfg.atualizado_por_id = datetime.now(), user.id
    diff = {**(cfg.assinatura_email or {}), "logo": "da empresa" if cfg.assinatura_logo else "do Nexus"}
    audit(db, user, "assinatura_email", "configuracao", None, ip=request.client.host if request.client else None, diff=diff)
    db.commit()
    return obter_assinatura(db, user)


@router.post("/assinatura/previa")
def previa_assinatura(body: AssinaturaIn, db: Session = Depends(get_db), _: Usuario = Depends(require_admin)) -> dict:
    """A assinatura com o que está na tela, antes de salvar."""
    salva = email_service.configuracao(db)
    cfg = ConfiguracaoSMTP(assinatura_logo=salva.assinatura_logo if salva else None)
    _aplicar_assinatura(cfg, body)
    return {"html": email_assinatura.para_a_tela(email_assinatura.em_html(cfg), cfg)}
