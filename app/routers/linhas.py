"""Linhas de celular da empresa: número, chip, plano, custo e em que aparelho estão."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.deps import (
    get_current_user,
    require_admin,
    require_delete,
    require_module,
    require_write,
)
from app.core.permissoes import pode_inventario, so_dados_basicos
from app.core.planta import exigir_planta, planta_ativa_obrigatoria
from app.database import get_db
from app.models.core import Ativo, Usuario
from app.models.enums import Dominio
from app.models.smartphone import LinhaMovel
from app.routers.importacao_ativos import ler_csv
from app.schemas.common import SemVazios
from app.services import importar_linhas, linhas
from app.services.audit_service import audit

LINHAS_NO_ARQUIVO = 5000


def _ve_smartphones(user: Usuario = Depends(get_current_user)) -> None:
    if not pode_inventario(user, "smartphone"):
        raise HTTPException(403, "Sem acesso a este inventário")
    # Quem só vê os dados básicos não vê valor nem com quem está, como em Ativos.
    if so_dados_basicos(user):
        raise HTTPException(403, "Sem acesso às linhas nesta planta")


router = APIRouter(prefix="/linhas", tags=["linhas"],
                   dependencies=[Depends(require_module("ativos")), Depends(_ve_smartphones)])

Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Situacao = Literal["em_uso", "sem_uso"]


class LinhaIn(SemVazios):
    model_config = ConfigDict(extra="forbid")

    numero: str = Field(min_length=1, max_length=30)
    operadora: Texto
    plano: Texto | None = None
    # Só o final: o número inteiro do chip (ICCID) não é preciso para achá-lo na gaveta.
    chip_final: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\d{1,6}$")] | None = None
    valor_mensal: Decimal | None = Field(default=None, ge=0, le=100_000, max_digits=10, decimal_places=2)
    observacoes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None


class TrocarLinha(SemVazios):
    model_config = ConfigDict(extra="forbid")

    linha_id: int | None


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _limpar(db: Session, body: LinhaIn, linha_id: int | None = None) -> dict:
    try:
        body.numero = linhas.limpar_numero(body.numero)
    except ValueError as erro:
        raise HTTPException(400, str(erro)) from None
    linhas.conferir_numero(db, body.numero, linha_id)
    return body.model_dump()


def _gravar(db: Session) -> None:
    """Duas pessoas ao mesmo tempo: quem decide é o banco."""
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Outra pessoa acabou de mudar esta linha. Abra de novo e confira.") from None


def _com_situacao(q, situacao: str | None):
    if situacao is None:
        return q
    return q.where(linhas.EM_USO if situacao == "em_uso" else ~linhas.EM_USO | Ativo.id.is_(None))


@router.get("")
def listar(
    situacao: Situacao | None = None, operadora: str | None = None, search: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1), size: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_db), planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    base = linhas.consulta(planta_id)
    filtrada = linhas.filtrar(base, operadora=operadora, busca=search)
    geral = linhas.resumir(db, base)
    abas = linhas.resumir(db, filtrada) if operadora or search else geral
    return {
        "items": linhas.listar(db, _com_situacao(filtrada, situacao), inicio=(page - 1) * size, limite=size),
        "total": {None: abas.total, "em_uso": abas.em_uso, "sem_uso": abas.sem_uso}[situacao],
        "abas": {"todas": abas.total, "em_uso": abas.em_uso, "sem_uso": abas.sem_uso},
        "resumo": {"total": geral.total, "em_uso": geral.em_uso, "sem_uso": geral.sem_uso,
                   "custo": geral.custo, "custo_sem_uso": geral.custo_sem_uso},
    }


@router.get("/operadoras")
def operadoras(db: Session = Depends(get_db), planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> list[str]:
    q = linhas.consulta(planta_id).with_only_columns(LinhaMovel.operadora, maintain_column_froms=True)
    return list(db.scalars(q.distinct().order_by(LinhaMovel.operadora)))


@router.get("/livres")
def livres(db: Session = Depends(get_db), planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> list[dict]:
    """As que não estão em nenhum aparelho, para escolher no cadastro e na ficha."""
    return linhas.listar(db, linhas.consulta(planta_id).where(Ativo.id.is_(None)))


@router.get("/exportar")
def exportar(
    situacao: Situacao | None = None, operadora: str | None = None, search: str | None = Query(default=None, max_length=120),
    formato: Literal["csv", "pdf"] = "csv", db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    """Exporta o que a tela mostra, com os mesmos filtros."""
    from app.routers.relatorios import _deliver

    q = _com_situacao(linhas.filtrar(linhas.consulta(planta_id), operadora=operadora, busca=search), situacao)
    cabecalho = ["Número", "Chip final", "Operadora", "Plano", "Valor por mês", "Patrimônio", "Aparelho", "Com quem está",
                 "Departamento", "Situação", "Desde"]
    dados = [[linhas.fmt_numero(i["numero"]), i["chip_final"], i["operadora"], i["plano"], i["valor_mensal"],
              i["aparelho"] and i["aparelho"]["codigo"], i["aparelho"] and i["aparelho"]["nome"], i["com_quem"], i["departamento"],
              "Em uso" if i["em_uso"] else "Sem uso", i["desde"]] for i in linhas.listar(db, q, limite=LINHAS_NO_ARQUIVO)]
    return _deliver(formato, f"linhas.{formato}", "Linhas", cabecalho, dados, db=db, user=user)


# --- Importação por planilha --------------------------------------------------

@router.get("/importar/colunas")
def colunas_da_importacao(_: Usuario = Depends(require_admin)) -> dict:
    return {"colunas": [{"nome": n, "obrigatoria": o, "descricao": d} for n, o, d in importar_linhas.COLUNAS]}


@router.get("/importar/modelo")
def modelo_da_importacao(_: Usuario = Depends(require_admin)) -> Response:
    return Response(importar_linhas.modelo_csv(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="modelo-linhas.csv"', "Cache-Control": "no-store"})


@router.post("/importar/analisar")
def analisar_importacao(
    arquivo: UploadFile = File(...), db: Session = Depends(get_db), _: Usuario = Depends(require_admin),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Confere o arquivo sem gravar nada."""
    a = importar_linhas.analisar(ler_csv(arquivo), db, planta_id)
    return {
        "erro_geral": a.erro_geral, "colunas_desconhecidas": a.colunas_desconhecidas, "total": len(a.linhas),
        "validas": len(a.validas), "invalidas": len(a.invalidas),
        "linhas": [{
            "numero": i.numero, "ok": i.ok, "erros": i.erros, "telefone": i.dados.get("numero"), "operadora": i.dados.get("operadora"),
            "plano": i.dados.get("plano"), "valor_mensal": float(v) if (v := i.dados.get("valor_mensal")) is not None else None,
            "aparelho": (ativo.patrimonio or ativo.numero_serie) if (ativo := i.dados.get("ativo")) else None,
        } for i in a.linhas],
    }


@router.post("/importar/confirmar")
def confirmar_importacao(
    request: Request, arquivo: UploadFile = File(...), db: Session = Depends(get_db), user: Usuario = Depends(require_admin),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Confere de novo e grava, com um backup antes."""
    resultado = importar_linhas.importar(ler_csv(arquivo), db, planta_id, user, _ip(request))
    if not resultado["ok"]:
        raise HTTPException(409, resultado["mensagem"])
    return resultado


@router.post("", status_code=201)
def criar(
    body: LinhaIn, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    dados = _limpar(db, body)
    linha = LinhaMovel(**dados, planta_id=exigir_planta(db, planta_id, "cadastrar a linha"), desde=date.today())
    db.add(linha)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, f"A linha {linhas.fmt_numero(body.numero)} já está cadastrada.") from None
    audit(db, user, "create", "linha", linha.id, ip=_ip(request), diff=body.model_dump(mode="json"))
    _gravar(db)
    return linhas.descrever(db, [(linha, None)])[0]


@router.put("/aparelho/{ativo_id}", status_code=204)
def trocar(
    ativo_id: int, body: TrocarLinha, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> None:
    """Coloca, troca ou (com `linha_id` nulo) tira a linha do aparelho."""
    q = select(Ativo).where(Ativo.id == ativo_id, Ativo.deleted_at.is_(None), Ativo.dominio == Dominio.SMARTPHONE).with_for_update(of=Ativo)
    if planta_id is not None:
        q = q.where(Ativo.planta_id == planta_id)
    ativo = db.scalar(q)
    if ativo is None:
        raise HTTPException(404, "Ativo não encontrado")
    try:
        linhas.trocar(db, ativo, body.linha_id, planta_id, user, _ip(request))
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Outra pessoa acabou de mudar esta linha. Abra de novo e confira.") from None
    _gravar(db)


@router.put("/{linha_id}")
def editar(
    linha_id: int, body: LinhaIn, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    linha, ativo = linhas.buscar(db, linha_id, planta_id)
    for campo, valor in _limpar(db, body, linha.id).items():
        setattr(linha, campo, valor)
    audit(db, user, "update", "linha", linha.id, ip=_ip(request), diff=body.model_dump(mode="json"))
    _gravar(db)
    return linhas.descrever(db, [(linha, ativo)])[0]


@router.delete("/{linha_id}", status_code=204)
def excluir(
    linha_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_delete),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> None:
    linha, ativo = linhas.buscar(db, linha_id, planta_id)
    linhas.soltar(db, linha, ativo, user, _ip(request))
    linha.deleted_at = datetime.now(timezone.utc)
    audit(db, user, "delete", "linha", linha.id, ip=_ip(request), diff={"linha": linhas.fmt_numero(linha.numero)})
    db.commit()
