"""Vínculo por chave do dispositivo (agente 1.2): rotas do agente e da TI.

Rotas do agente (sem login de pessoa; a prova é a assinatura da chave):

    POST /agente/dispositivos            inscrição de uma chave nova
    POST /agente/dispositivos/desafio    situação + desafio (se aprovado)
    POST /agente/dispositivos/sessao     desafio assinado → credencial de 1 h

Rotas da TI (administrador):

    GET  /admin/agente/resumo            números da tela e da fila
    GET  /admin/agente/dispositivos      lista por situação
    POST /admin/agente/dispositivos/{id}/aprovar | recusar | revogar
                                         | suspender | reativar | reconsiderar
    PUT  /admin/agente/dispositivos/{id}/ad      suspender com o AD (sim/não)
    GET  /admin/agente/politica   PUT /admin/agente/politica
"""
from __future__ import annotations

from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.deps import require_admin
from app.core.rate_limit import SlidingWindowLimiter, redis_contadores
from app.database import get_db
from app.models.agente import DispositivoAgente, EquipamentoPendente, TokenAgente
from app.models.core import Ativo, Planta, Usuario
from app.services import dispositivos_agente as svc
from app.services.audit_service import audit

router = APIRouter(tags=["agente-dispositivos"])

# Por endereço: inscrição é rara (instalação, imagem nova); desafio e sessão
# acontecem uma vez por hora por máquina, mais as consultas de quem espera
# aprovação. Os tetos cobrem um laboratório inteiro atrás do mesmo NAT.
_INSCRICAO = SlidingWindowLimiter(60, 600, redis=redis_contadores, grupo="agente_inscricao")
_DESAFIO = SlidingWindowLimiter(30, 300, redis=redis_contadores, grupo="agente_desafio")


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _erro(exc: svc.ErroDispositivo) -> HTTPException:
    return HTTPException(exc.status, exc.motivo)


# ---------------------------------------------------------------------------
# Agente
# ---------------------------------------------------------------------------
class InscricaoIn(BaseModel):
    chave: str = Field(max_length=200)
    assinatura: str = Field(max_length=200)
    protecao: str | None = Field(default=None, max_length=20)
    sistema: str | None = Field(default=None, max_length=20)
    versao: str | None = Field(default=None, max_length=40)
    hostname: str | None = Field(default=None, max_length=120)
    dominio: str | None = Field(default=None, max_length=160)
    no_dominio: bool = False
    serial: str | None = Field(default=None, max_length=120)
    uuid: str | None = Field(default=None, max_length=64)
    sid: str | None = Field(default=None, max_length=64)
    codigo: str | None = Field(default=None, max_length=64)
    planta_sigla: str | None = Field(default=None, max_length=20)
    usuario: str | None = Field(default=None, max_length=160)
    basico: dict = Field(default_factory=dict)
    detalhes: dict = Field(default_factory=dict)


@router.post("/agente/dispositivos")
def inscrever(body: InscricaoIn, request: Request, db: Session = Depends(get_db)) -> dict:
    ip = _ip(request)
    if not _INSCRICAO.is_allowed(ip or "-"):
        raise HTTPException(429, "muitas_tentativas")
    cabecalho = request.headers.get("Authorization") or ""
    legado = cabecalho[7:].strip() if cabecalho.lower().startswith("bearer ") else None
    try:
        return svc.inscrever(db, body.model_dump(), ip=ip, token_legado=legado)
    except svc.ErroDispositivo as exc:
        raise _erro(exc) from None


class DesafioIn(BaseModel):
    dispositivo_id: int = Field(ge=1)


@router.post("/agente/dispositivos/desafio")
def desafio(body: DesafioIn, request: Request, db: Session = Depends(get_db)) -> dict:
    if not _DESAFIO.is_allowed(f"{_ip(request)}:{body.dispositivo_id}"):
        raise HTTPException(429, "muitas_tentativas")
    try:
        return svc.desafio(db, body.dispositivo_id, _ip(request))
    except svc.ErroDispositivo as exc:
        raise _erro(exc) from None


class SessaoIn(BaseModel):
    dispositivo_id: int = Field(ge=1)
    desafio: str = Field(max_length=80)
    assinatura: str = Field(max_length=200)


@router.post("/agente/dispositivos/sessao")
def sessao(body: SessaoIn, request: Request, db: Session = Depends(get_db)) -> dict:
    if not _DESAFIO.is_allowed(f"{_ip(request)}:{body.dispositivo_id}:s"):
        raise HTTPException(429, "muitas_tentativas")
    try:
        return svc.abrir_sessao(db, body.dispositivo_id, body.desafio, body.assinatura)
    except svc.ErroDispositivo as exc:
        raise _erro(exc) from None


# ---------------------------------------------------------------------------
# TI
# ---------------------------------------------------------------------------
def _disp(db: Session, dispositivo_id: int) -> DispositivoAgente:
    disp = db.get(DispositivoAgente, dispositivo_id)
    if disp is None:
        raise HTTPException(404, "Máquina não encontrada.")
    return disp


@router.get("/admin/agente/resumo")
def resumo(db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> dict:
    contagem = dict(db.execute(select(DispositivoAgente.estado, func.count()).group_by(DispositivoAgente.estado)).all())
    dia = svc.agora() - timedelta(hours=24)
    reportando = db.scalar(select(func.count()).select_from(DispositivoAgente).where(
        DispositivoAgente.estado == "aprovado", DispositivoAgente.visto_em >= dia)) or 0
    legados = len(_grupos_antigos(db))  # máquinas, não vínculos repetidos
    pendentes_antigos = db.scalar(select(func.count()).select_from(EquipamentoPendente).where(
        EquipamentoPendente.resolvido_em.is_(None))) or 0
    tpm = db.scalar(select(func.count()).select_from(DispositivoAgente).where(
        DispositivoAgente.estado.in_(svc.ESTADOS_ATIVOS), DispositivoAgente.protecao == "tpm")) or 0
    return {
        "pendentes": contagem.get("pendente", 0), "aprovados": contagem.get("aprovado", 0),
        "suspensos": contagem.get("suspenso", 0), "recusados": contagem.get("recusado", 0),
        "revogados": contagem.get("revogado", 0), "reportando_24h": reportando, "legados": legados,
        "pendentes_agente_antigo": pendentes_antigos, "com_tpm": tpm, "ad_configurado": svc.ad_configurado(db),
    }


@router.get("/admin/agente/dispositivos")
def listar(
    situacao: Literal["fila", "ativos", "recusados", "todos"] = Query(default="fila"),
    busca: str | None = Query(default=None, max_length=80),
    limite: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
    user: Usuario = Depends(require_admin),
) -> dict:
    estados = {"fila": ("pendente",), "ativos": ("aprovado", "suspenso", svc.RECONECTANDO),
               "recusados": ("recusado", "revogado"), "todos": None}[situacao]
    q = select(DispositivoAgente)
    if estados:
        q = q.where(DispositivoAgente.estado.in_(estados))
    else:
        q = q.where(DispositivoAgente.estado != "substituido")
    if busca:
        termo = f"%{busca.strip().lower()}%"
        q = q.where(or_(func.lower(DispositivoAgente.hostname).like(termo),
                        func.lower(DispositivoAgente.serial).like(termo),
                        func.lower(DispositivoAgente.ip).like(termo),
                        func.lower(DispositivoAgente.mac).like(termo),
                        func.lower(DispositivoAgente.codigo_conferencia).like(termo)))
    ordem = DispositivoAgente.visto_em.desc() if situacao != "fila" else DispositivoAgente.id.asc()
    itens = db.scalars(q.order_by(ordem, DispositivoAgente.id.desc()).limit(limite + 1)).all()
    return {"itens": [svc.serializar(db, d) for d in itens[:limite]], "tem_mais": len(itens) > limite}


class AprovarIn(BaseModel):
    acao: Literal["vincular", "criar"] = "vincular"
    ativo_id: int | None = Field(default=None, ge=1)
    planta_id: int | None = Field(default=None, ge=1)
    patrimonio: str | None = Field(default=None, max_length=60)


@router.post("/admin/agente/dispositivos/{dispositivo_id}/aprovar")
def aprovar(dispositivo_id: int, body: AprovarIn, request: Request, db: Session = Depends(get_db),
            user: Usuario = Depends(require_admin)) -> dict:
    disp = _disp(db, dispositivo_id)
    if disp.estado not in ("pendente", "recusado"):
        raise HTTPException(409, "Só máquinas na fila ou recusadas podem ser aprovadas.")
    ativo = planta = None
    if body.acao == "vincular":
        alvo = body.ativo_id or disp.ativo_id
        ativo = db.get(Ativo, alvo) if alvo else None
        if ativo is None or ativo.deleted_at is not None:
            raise HTTPException(422, "Escolha o ativo que receberá esta máquina.")
    else:
        planta = db.get(Planta, body.planta_id) if body.planta_id else None
        if planta is None or planta.deleted_at is not None:
            raise HTTPException(422, "Escolha a planta do novo ativo.")
        patrimonio = (body.patrimonio or "").strip() or None
        if patrimonio and db.scalar(select(Ativo.id).where(Ativo.patrimonio == patrimonio, Ativo.deleted_at.is_(None))):
            raise HTTPException(409, "Já existe um ativo com este patrimônio.")
    try:
        svc.aprovar(db, disp, ativo=ativo, planta=planta, criar_novo=body.acao == "criar",
                    patrimonio=(body.patrimonio or "").strip() or None, usuario=user)
    except svc.ErroDispositivo as exc:
        raise HTTPException(exc.status, exc.motivo) from None
    audit(db, user, "aprovar", "dispositivo_agente", disp.id, _ip(request),
          {"hostname": disp.hostname, "ativo_id": disp.ativo_id, "acao": body.acao})
    db.commit()
    return svc.serializar(db, disp)


class MotivoIn(BaseModel):
    motivo: str | None = Field(default=None, max_length=400)


def _transicao(dispositivo_id: int, acao: str, body: MotivoIn | None, request: Request, db: Session,
               user: Usuario) -> dict:
    disp = _disp(db, dispositivo_id)
    motivo = (body.motivo if body else None) or None
    permitidos = {"recusar": ("pendente",), "revogar": ("aprovado", "suspenso", "pendente", "recusado"),
                  "suspender": ("aprovado",), "reativar": ("suspenso",), "reconsiderar": ("recusado",)}
    if disp.estado not in permitidos[acao]:
        raise HTTPException(409, "Esta ação não vale para a situação atual da máquina.")
    if acao == "recusar":
        svc.recusar(db, disp, motivo, user)
    elif acao == "revogar":
        svc.revogar(db, disp, motivo, user)
    elif acao == "suspender":
        svc.suspender(db, disp, motivo or "Suspenso pela TI.", user)
    elif acao == "reativar":
        svc.reativar(disp, user)
        disp.ad_verificado_em = None
    else:
        disp.estado, disp.motivo_estado, disp.avaliado_em = "pendente", None, None
    audit(db, user, acao, "dispositivo_agente", disp.id, _ip(request), {"hostname": disp.hostname, "motivo": motivo})
    db.commit()
    return svc.serializar(db, disp)


@router.post("/admin/agente/dispositivos/{dispositivo_id}/recusar")
def recusar(dispositivo_id: int, request: Request, body: MotivoIn | None = None, db: Session = Depends(get_db),
            user: Usuario = Depends(require_admin)) -> dict:
    return _transicao(dispositivo_id, "recusar", body, request, db, user)


@router.post("/admin/agente/dispositivos/{dispositivo_id}/revogar")
def revogar(dispositivo_id: int, request: Request, body: MotivoIn | None = None, db: Session = Depends(get_db),
            user: Usuario = Depends(require_admin)) -> dict:
    return _transicao(dispositivo_id, "revogar", body, request, db, user)


@router.post("/admin/agente/dispositivos/{dispositivo_id}/suspender")
def suspender(dispositivo_id: int, request: Request, body: MotivoIn | None = None, db: Session = Depends(get_db),
              user: Usuario = Depends(require_admin)) -> dict:
    return _transicao(dispositivo_id, "suspender", body, request, db, user)


@router.post("/admin/agente/dispositivos/{dispositivo_id}/reativar")
def reativar(dispositivo_id: int, request: Request, db: Session = Depends(get_db),
             user: Usuario = Depends(require_admin)) -> dict:
    return _transicao(dispositivo_id, "reativar", None, request, db, user)


@router.post("/admin/agente/dispositivos/{dispositivo_id}/reconsiderar")
def reconsiderar(dispositivo_id: int, request: Request, db: Session = Depends(get_db),
                 user: Usuario = Depends(require_admin)) -> dict:
    return _transicao(dispositivo_id, "reconsiderar", None, request, db, user)


@router.post("/admin/agente/dispositivos/{dispositivo_id}/reconectar")
def forcar_reconexao(dispositivo_id: int, request: Request, db: Session = Depends(get_db),
                     user: Usuario = Depends(require_admin)) -> dict:
    """O agente descarta a chave e se inscreve de novo; a mesma placa volta como reinstalação."""
    disp = _disp(db, dispositivo_id)
    if disp.estado not in svc.ESTADOS_ATIVOS:
        raise HTTPException(409, "Só máquinas aprovadas ou suspensas podem ser reconectadas.")
    svc.forcar_reconexao(db, disp, user)
    audit(db, user, "forcar_reconexao", "dispositivo_agente", disp.id, _ip(request), {"hostname": disp.hostname})
    db.commit()
    return svc.serializar(db, disp)


@router.delete("/admin/agente/dispositivos/{dispositivo_id}")
def excluir_do_historico(dispositivo_id: int, request: Request, db: Session = Depends(get_db),
                         user: Usuario = Depends(require_admin)) -> dict:
    """Apaga a identidade. Máquina em uso não: suspenda, revogue ou force a reconexão antes."""
    disp = _disp(db, dispositivo_id)
    if disp.estado in svc.ESTADOS_ATIVOS:
        raise HTTPException(409, "Máquina em uso. Revogue ou force a reconexão antes de excluir.")
    audit(db, user, "excluir", "dispositivo_agente", disp.id, _ip(request),
          {"hostname": disp.hostname, "serial": disp.serial, "estado": disp.estado})
    svc.excluir(db, disp)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Vínculos do agente 1.1 (token fixo), uma linha por máquina
# ---------------------------------------------------------------------------
def _tokens_antigos(db: Session) -> list[tuple[TokenAgente, Ativo | None]]:
    return db.execute(
        select(TokenAgente, Ativo).outerjoin(Ativo, Ativo.id == TokenAgente.ativo_id)
        .where(TokenAgente.revogado_em.is_(None), TokenAgente.deleted_at.is_(None),
               TokenAgente.aceita_token_fixo.is_(True))
    ).all()


def _maquina(token: TokenAgente) -> tuple[str, str]:
    return ((token.serial or "").strip().lower(), (token.hostname or "").strip().lower())


def _grupos_antigos(db: Session) -> list[list[tuple[TokenAgente, Ativo | None]]]:
    """Agrupa por serial + hostname; o primeiro de cada grupo é o vínculo em uso."""
    grupos: dict[tuple[str, str], list] = {}
    for token, ativo in _tokens_antigos(db):
        chave = _maquina(token)
        if chave == ("", ""):
            chave = ("#", str(token.id))
        grupos.setdefault(chave, []).append((token, ativo))
    def recencia(par):
        uso = svc._utc(par[0].ultimo_uso_em)
        return (uso is not None, uso.timestamp() if uso else 0, par[0].id)
    lista = [sorted(itens, key=recencia, reverse=True) for itens in grupos.values()]
    return sorted(lista, key=lambda g: recencia(g[0]), reverse=True)


def _aposentar(tokens: list[TokenAgente]) -> None:
    momento = svc.agora()
    for token in tokens:
        token.revogado_em = token.revogado_em or momento
        token.deleted_at = momento


@router.get("/admin/agente/vinculos-antigos")
def vinculos_antigos(db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> dict:
    itens = []
    for grupo in _grupos_antigos(db):
        token, ativo = grupo[0]
        itens.append({
            "token_id": token.id, "ativo_id": token.ativo_id, "hostname": token.hostname, "serial": token.serial,
            "patrimonio": ativo.patrimonio if ativo is not None else None, "ultimo_ip": token.ultimo_ip,
            "ultimo_uso_em": token.ultimo_uso_em, "repetidos": len(grupo) - 1,
        })
    return {"itens": itens, "repetidos": sum(i["repetidos"] for i in itens)}


@router.post("/admin/agente/vinculos-antigos/limpar-repetidos")
def limpar_repetidos(request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> dict:
    """Mantém só o vínculo usado por último de cada máquina; os outros saem do histórico."""
    sobras = [token for grupo in _grupos_antigos(db) for token, _ in grupo[1:]]
    _aposentar(sobras)
    audit(db, user, "limpar_repetidos", "token_agente", None, _ip(request), {"removidos": len(sobras)})
    db.commit()
    return {"removidos": len(sobras)}


@router.post("/admin/agente/vinculos-antigos/{token_id}/reconectar")
def reconectar_antigo(token_id: int, request: Request, db: Session = Depends(get_db),
                      user: Usuario = Depends(require_admin)) -> dict:
    """Tira do histórico todos os vínculos 1.1 desta máquina. Ela volta ao se conectar de novo."""
    alvo = db.get(TokenAgente, token_id)
    if alvo is None or alvo.deleted_at is not None:
        raise HTTPException(404, "Vínculo não encontrado.")
    chave = _maquina(alvo)
    tokens = [t for t, _ in _tokens_antigos(db) if t.id == alvo.id or (chave != ("", "") and _maquina(t) == chave)]
    _aposentar(tokens)
    audit(db, user, "forcar_reconexao", "token_agente", alvo.id, _ip(request),
          {"hostname": alvo.hostname, "serial": alvo.serial, "removidos": len(tokens)})
    db.commit()
    return {"removidos": len(tokens)}


class RegraAdIn(BaseModel):
    suspender_por_ad: bool


@router.put("/admin/agente/dispositivos/{dispositivo_id}/ad")
def regra_ad(dispositivo_id: int, body: RegraAdIn, request: Request, db: Session = Depends(get_db),
             user: Usuario = Depends(require_admin)) -> dict:
    disp = _disp(db, dispositivo_id)
    disp.ignorar_ad = not body.suspender_por_ad
    if disp.estado in svc.ESTADOS_ATIVOS:
        svc.conferir_suspensao_ad(db, disp, svc.politica(db), forcar=True)
    audit(db, user, "regra_ad", "dispositivo_agente", disp.id, _ip(request),
          {"suspender_por_ad": body.suspender_por_ad})
    db.commit()
    return svc.serializar(db, disp)


@router.post("/admin/agente/dispositivos/{dispositivo_id}/verificar-ad")
def verificar_ad(dispositivo_id: int, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> dict:
    disp = _disp(db, dispositivo_id)
    pol = svc.politica(db)
    if disp.estado in svc.ESTADOS_ATIVOS:
        svc.conferir_suspensao_ad(db, disp, pol, forcar=True)
    else:
        svc.verificar_ad(db, disp, svc.VERIFICAR_AD_PENDENTE, forcar=True)
        if disp.estado == "pendente":
            svc.aplicar_avaliacao(db, disp, pol)
    db.commit()
    return svc.serializar(db, disp)


# ---------------------------------------------------------------------------
# Política
# ---------------------------------------------------------------------------
class PoliticaIn(BaseModel):
    aprovacao_automatica: bool
    dominios: str = Field(default="", max_length=2000)
    verificar_conta_ad: bool
    aprovar_com_codigo: bool
    exigir_codigo: bool
    aprovar_reinstalacao: bool
    suspender_ad_desativado: bool
    aceitar_token_legado: bool


def _politica_saida(db: Session) -> dict:
    pol = svc.politica(db)
    return {
        "aprovacao_automatica": pol.aprovacao_automatica, "dominios": list(pol.dominios),
        "verificar_conta_ad": pol.verificar_conta_ad, "aprovar_com_codigo": pol.aprovar_com_codigo,
        "exigir_codigo": pol.exigir_codigo, "aprovar_reinstalacao": pol.aprovar_reinstalacao,
        "suspender_ad_desativado": pol.suspender_ad_desativado, "aceitar_token_legado": pol.aceitar_token_legado,
        "ad_configurado": svc.ad_configurado(db),
    }


@router.get("/admin/agente/politica")
def ler_politica(db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> dict:
    return _politica_saida(db)


@router.put("/admin/agente/politica")
def salvar_politica(body: PoliticaIn, request: Request, db: Session = Depends(get_db),
                    user: Usuario = Depends(require_admin)) -> dict:
    from app.services import config_service

    dominios = svc.dominios_da_lista(body.dominios)
    for d in dominios:
        if len(d) > 160 or not all(p and len(p) <= 63 and p.replace("-", "").isalnum() for p in d.split(".")):
            raise HTTPException(422, f"Domínio inválido: {d}")
    cfg = config_service.obter_config(db)
    cfg.agente_aprovacao_automatica = body.aprovacao_automatica
    cfg.agente_dominios_permitidos = "\n".join(dominios) or None
    cfg.agente_verificar_conta_ad = body.verificar_conta_ad
    cfg.agente_aprovar_com_codigo = body.aprovar_com_codigo
    cfg.agente_exigir_codigo = body.exigir_codigo
    cfg.agente_aprovar_reinstalacao = body.aprovar_reinstalacao
    cfg.agente_suspender_ad_desativado = body.suspender_ad_desativado
    cfg.agente_aceitar_token_legado = body.aceitar_token_legado
    # A fila é reavaliada com a regra nova no próximo contato de cada máquina.
    db.query(DispositivoAgente).filter(DispositivoAgente.estado == "pendente").update(
        {"avaliado_em": None}, synchronize_session=False)
    audit(db, user, "politica_agente", "configuracao_sistema", 1, _ip(request), body.model_dump())
    db.commit()
    return _politica_saida(db)
