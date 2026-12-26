"""Administração → Funcionários: a lista copiada do AD e a configuração das OUs."""
from __future__ import annotations

import logging
import threading
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.deps import require_admin
from app.database import SessionLocal, get_db
from app.models.core import ConfiguracaoSistema, Planta, Usuario
from app.models.funcionario import Funcionario, OuFuncionarios
from app.routers.ativos import download_termo
from app.routers.termo_entrega import pdf_assinado
from app.services import donos, ldap_service
from app.services import funcionarios_ad as servico
from app.services.atribuicao_ad import ad_disponivel
from app.services.audit_service import audit

log = logging.getLogger(__name__)
router = APIRouter(prefix="/admin/funcionarios", tags=["funcionarios"])


class OuIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    caminho: str = Field(min_length=3, max_length=500)
    tipo: Literal["ativos", "desligados"]
    planta_id: int | None = None


class TesteOu(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    caminho: str = Field(min_length=3, max_length=500)


class HorarioIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    frequencia: Literal["diaria", "uteis", "manual"]
    hora: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _iso(valor: datetime | None) -> str | None:
    return servico.utc(valor).isoformat() if valor else None


def _configuracao_ad(db: Session) -> ConfiguracaoSistema:
    """A configuração do AD fora da sessão: a leitura não prende conexão do banco."""
    cfg = db.get(ConfiguracaoSistema, 1)
    if not ad_disponivel(cfg):
        raise HTTPException(409, servico.SEM_AD)
    db.expunge(cfg)
    db.rollback()
    return cfg


def _caminho(valor: str) -> str:
    try:
        return servico.validar_caminho(valor)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


def _conferir_ou(db: Session, body: OuIn, ou_id: int | None = None) -> None:
    body.caminho = _caminho(body.caminho)
    if body.tipo == "desligados":
        body.planta_id = None
    elif body.planta_id is None:
        raise HTTPException(422, "Escolha a planta desta OU.")
    elif db.get(Planta, body.planta_id) is None:
        raise HTTPException(404, "Planta não encontrada.")
    partes = ldap_service.partes_dn(body.caminho)
    for o in db.scalars(select(OuFuncionarios)):
        if o.id != ou_id and ldap_service.partes_dn(o.caminho) == partes:
            raise HTTPException(409, "Esta OU já está cadastrada.")


def _obter_ou(db: Session, ou_id: int) -> OuFuncionarios:
    ou = db.get(OuFuncionarios, ou_id)
    if ou is None:
        raise HTTPException(404, "OU não encontrada.")
    return ou


def _livre(db: Session) -> None:
    if _rodando(db):
        raise HTTPException(409, "Há uma sincronização em andamento. Espere ela terminar.")


def _rodando(db: Session) -> bool:
    desde = servico.utc(servico.obter_estado(db).rodando_desde)
    return desde is not None and servico.agora() - desde < servico.TRAVA_EXPIRA


# ---------------------------------------------------------------------------
# Lista
# ---------------------------------------------------------------------------
@router.get("")
def listar(
    busca: str = Query("", max_length=120), planta_id: int | None = None,
    situacao: Literal["", "ativo", "desligado", "nao_encontrado", "pendente"] = "",
    limite: int = Query(50, ge=1, le=200), inicio: int = Query(0, ge=0),
    db: Session = Depends(get_db), _: Usuario = Depends(require_admin),
) -> dict:
    q = select(Funcionario)
    if situacao == "pendente":
        q = q.where(Funcionario.id.in_([f.id for f, _ in servico.saiu_com_equipamento(db)]))
    elif situacao:
        q = q.where(Funcionario.situacao == situacao)
    if planta_id is not None:
        q = q.where(Funcionario.planta_id == planta_id)
    for palavra in servico.simplificar(busca).split():
        q = q.where(Funcionario.busca.contains(palavra, autoescape=True))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    linhas = list(db.scalars(q.options(selectinload(Funcionario.planta))
                             .order_by(Funcionario.nome, Funcionario.id).limit(limite).offset(inicio)))
    equipamentos = servico.equipamentos_de(db, linhas)
    itens = []
    for f in linhas:
        itens.append({
            "id": f.id, "nome": f.nome, "login": f.login, "matricula": f.matricula, "email": f.email,
            "departamento": f.departamento, "planta": f.planta.nome if f.planta else None, "planta_id": f.planta_id,
            "situacao": f.situacao, "situacao_em": None if f.ja_desligado else _iso(f.situacao_em),
            "equipamentos": [{"id": i, "patrimonio": p} for i, p in equipamentos.get(f.id, [])],
        })
    return {"itens": itens, "total": total, "geral": db.scalar(select(func.count(Funcionario.id))) or 0,
            "sucesso_em": _iso(servico.obter_estado(db).sucesso_em)}


def _funcionario(db: Session, funcionario_id: int) -> Funcionario:
    f = db.get(Funcionario, funcionario_id)
    if f is None:
        raise HTTPException(404, "Funcionário não encontrado.")
    return f


@router.get("/{funcionario_id}/equipamentos")
def equipamentos(funcionario_id: int, db: Session = Depends(get_db), _: Usuario = Depends(require_admin)) -> list[dict]:
    """O que está com a pessoa e o que ela já devolveu, com os termos."""
    return [{**donos.saida(p), "ativo_id": a.id, "patrimonio": a.patrimonio or a.numero_serie,
             "modelo": " ".join(x for x in (a.marca, a.modelo) if x) or None, "status": a.status.value,
             "excluido": a.deleted_at is not None}
            for a, p in servico.historico_de(db, _funcionario(db, funcionario_id))]


@router.get("/{funcionario_id}/termos/{termo_id}/pdf")
def termo_pdf(funcionario_id: int, termo_id: int, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)):
    """O PDF do termo da pessoa, seja qual for a planta escolhida no topo."""
    posse = next((p for _, p in servico.historico_de(db, _funcionario(db, funcionario_id))
                  if p.termo and p.termo["id"] == termo_id), None)
    if posse is None:
        raise HTTPException(404, "Termo não encontrado")
    if posse.termo["entrega_id"]:
        return pdf_assinado(posse.ativo_id, posse.termo["entrega_id"], db=db, user=user, planta_id=None)
    return download_termo(posse.ativo_id, termo_id, db=db, user=user, planta_id=None)


# ---------------------------------------------------------------------------
# Sincronização
# ---------------------------------------------------------------------------
@router.get("/sincronizacao")
def painel(db: Session = Depends(get_db), _: Usuario = Depends(require_admin)) -> dict:
    est = servico.obter_estado(db)
    ous = db.scalars(select(OuFuncionarios).options(selectinload(OuFuncionarios.planta)).order_by(OuFuncionarios.id))
    lista = [{"id": o.id, "caminho": o.caminho, "tipo": o.tipo, "planta_id": o.planta_id,
              "planta": o.planta.nome if o.planta else None, "pessoas": o.pessoas, "situacao": o.situacao,
              "mensagem": o.mensagem, "pessoas_lidas": o.pessoas_lidas} for o in ous]
    proxima = servico.proxima(est, servico.agora()) if lista else None
    return {
        "ad_ligado": ad_disponivel(db.get(ConfiguracaoSistema, 1)), "rodando": _rodando(db),
        "frequencia": est.frequencia, "hora": est.hora, "proxima": _iso(proxima),
        "tentativa_em": _iso(est.tentativa_em), "sucesso_em": _iso(est.sucesso_em), "duracao_s": est.duracao_s,
        "novos": est.novos, "atualizados": est.atualizados, "desligados": est.desligados,
        "nao_encontrados": est.nao_encontrados, "erro": est.erro,
        "com_equipamento": len(servico.saiu_com_equipamento(db)), "ous": lista,
    }


@router.put("/sincronizacao")
def salvar_horario(body: HorarioIn, request: Request, db: Session = Depends(get_db),
                   user: Usuario = Depends(require_admin)) -> dict:
    est = servico.obter_estado(db)
    if (est.frequencia, est.hora) != (body.frequencia, body.hora):
        audit(db, user, "editar", "sincronizacao_funcionarios", 1, ip=_ip(request),
              diff={"antes": {"frequencia": est.frequencia, "hora": est.hora}, "depois": body.model_dump()})
        est.frequencia, est.hora, est.agendada_desde = body.frequencia, body.hora, servico.agora()
        db.commit()
    return {"proxima": _iso(servico.proxima(est, servico.agora()))}


def _em_segundo_plano(aceitar_ou: int | None) -> None:
    with SessionLocal() as db:
        servico.executar(db, aceitar_ou=aceitar_ou)


def _disparar(db: Session, user: Usuario, request: Request, aceitar_ou: int | None = None) -> dict:
    if not ad_disponivel(db.get(ConfiguracaoSistema, 1)):
        raise HTTPException(409, servico.SEM_AD)
    if not db.scalar(select(OuFuncionarios.id).limit(1)):
        raise HTTPException(409, "Cadastre pelo menos uma OU antes de sincronizar.")
    if not servico.iniciar(db):
        raise HTTPException(409, "Há uma sincronização em andamento. Espere ela terminar.")
    audit(db, user, "sincronizar", "funcionario", None, ip=_ip(request),
          diff={"aceitar_ou": aceitar_ou} if aceitar_ou else None)
    db.commit()
    try:
        threading.Thread(target=_em_segundo_plano, args=(aceitar_ou,), name="funcionarios-ad", daemon=True).start()
    except RuntimeError:
        log.exception("Funcionários: não foi possível abrir a tarefa")
        servico.obter_estado(db).rodando_desde = None
        db.commit()
        raise HTTPException(503, "O servidor está ocupado. Tente novamente em instantes.") from None
    return {"rodando": True}


@router.post("/sincronizar", status_code=202)
def sincronizar(request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> dict:
    return _disparar(db, user, request)


@router.post("/ous/{ou_id}/aceitar", status_code=202)
def aceitar(ou_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> dict:
    """A OU encolheu de verdade: sincroniza de novo sem a trava dela."""
    if _obter_ou(db, ou_id).situacao not in servico.RETIDAS:
        raise HTTPException(409, "Esta OU não está esperando confirmação.")
    return _disparar(db, user, request, ou_id)


# ---------------------------------------------------------------------------
# OUs
# ---------------------------------------------------------------------------
@router.get("/ous/procurar")
def procurar(db: Session = Depends(get_db), _: Usuario = Depends(require_admin)) -> dict:
    ok, mensagem, caminhos = ldap_service.listar_ous(_configuracao_ad(db))
    if not ok:
        raise HTTPException(502, mensagem)
    return {"ous": caminhos}


@router.post("/ous/testar")
def testar(body: TesteOu, db: Session = Depends(get_db), _: Usuario = Depends(require_admin)) -> dict:
    caminho = _caminho(body.caminho)
    outras = list(db.scalars(select(OuFuncionarios.caminho)))
    ok, mensagem, achados = ldap_service.ler_ous(_configuracao_ad(db), [caminho])
    resposta = achados.get(caminho)
    if not ok or not isinstance(resposta, list):
        return {"ok": False, "mensagem": mensagem or resposta}
    pessoas, fora = servico.da_ou(resposta, caminho, outras)
    return {"ok": True, "pessoas": len(pessoas), "fora": fora,
            "sem_matricula": sum(not p["matricula"] for p in pessoas),
            "exemplos": sorted(p["nome"] or p["cn"] or p["login"] for p in pessoas)[:3]}


@router.post("/ous", status_code=201)
def criar_ou(body: OuIn, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> dict:
    _livre(db)
    _conferir_ou(db, body)
    ou = OuFuncionarios(**body.model_dump())
    db.add(ou)
    db.flush()
    est = servico.obter_estado(db)
    if est.agendada_desde is None:
        est.agendada_desde = servico.agora()
    audit(db, user, "criar", "ou_funcionarios", ou.id, ip=_ip(request), diff=body.model_dump())
    db.commit()
    return {"id": ou.id}


@router.put("/ous/{ou_id}")
def editar_ou(ou_id: int, body: OuIn, request: Request, db: Session = Depends(get_db),
              user: Usuario = Depends(require_admin)) -> dict:
    _livre(db)
    ou = _obter_ou(db, ou_id)
    _conferir_ou(db, body, ou_id)
    antes = {"caminho": ou.caminho, "tipo": ou.tipo, "planta_id": ou.planta_id}
    depois = body.model_dump()
    if antes != depois:
        if (ou.caminho, ou.tipo) != (body.caminho, body.tipo):
            # Outra pasta: a contagem antiga não serve de comparação.
            ou.pessoas, ou.situacao, ou.mensagem, ou.pessoas_lidas = 0, "nova", None, None
        for campo, valor in depois.items():
            setattr(ou, campo, valor)
        audit(db, user, "editar", "ou_funcionarios", ou.id, ip=_ip(request), diff={"antes": antes, "depois": depois})
        db.commit()
    return {"id": ou.id}


@router.delete("/ous/{ou_id}")
def excluir_ou(ou_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> dict:
    _livre(db)
    ou = _obter_ou(db, ou_id)
    for f in db.scalars(select(Funcionario).where(Funcionario.ou_id == ou_id)):
        f.ou_id = None
    db.flush()
    audit(db, user, "excluir", "ou_funcionarios", ou.id, ip=_ip(request),
          diff={"caminho": ou.caminho, "tipo": ou.tipo, "planta_id": ou.planta_id})
    db.delete(ou)
    db.commit()
    return {"ok": True}
