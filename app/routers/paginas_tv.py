"""Páginas de outros sistemas no modo TV."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_admin
from app.database import get_db
from app.models.core import Usuario
from app.services import paginas_tv
from app.services.audit_service import audit
from app.services.paginas_tv import Endereco

router = APIRouter(prefix="/tv/paginas", tags=["tv"])


class Pagina(BaseModel):
    url: Endereco


def _nexus(request: Request) -> str:
    """O endereço pelo qual a pessoa abriu o Nexus."""
    try:
        return paginas_tv.origem(request.headers.get("origin") or str(request.base_url))
    except ValueError:
        return paginas_tv.origem(str(request.base_url))


@router.post("/conferir")
def conferir(body: Pagina, request: Request, db: Session = Depends(get_db), _: Usuario = Depends(get_current_user)) -> dict:
    """Diz se a página aceita abrir dentro do Nexus. Só consulta endereço já liberado."""
    permitidos = paginas_tv.liberados(db)
    db.rollback()  # A consulta pode demorar: a conexão do banco não fica presa.
    return paginas_tv.conferir(body.url, _nexus(request), permitidos)


@router.post("/abrir")
def abrir(body: Pagina, db: Session = Depends(get_db), _: Usuario = Depends(get_current_user)) -> dict:
    if paginas_tv.origem(body.url) not in paginas_tv.liberados(db):
        raise HTTPException(403, "Este endereço não está liberado. Peça a um administrador.")
    return {"quadro": f"/api/v1/tv/paginas/quadro?passe={paginas_tv.passe(body.url)}"}


@router.get("/quadro", include_in_schema=False)
def quadro(passe: Annotated[str, Query(max_length=3000)], db: Session = Depends(get_db)) -> Response:
    url = paginas_tv.url_do_passe(passe)
    if url is None or paginas_tv.origem(url) not in paginas_tv.liberados(db):
        raise HTTPException(403, "Este endereço não está liberado. Peça a um administrador.")
    html, politica = paginas_tv.quadro(url)
    return Response(html, media_type="text/html", headers={"Content-Security-Policy": politica, "Cache-Control": "no-store"})


@router.get("/liberados")
def ver_liberados(db: Session = Depends(get_db), _: Usuario = Depends(require_admin)) -> list[str]:
    return paginas_tv.liberados(db)


def _mudar(db: Session, user: Usuario, request: Request, url: str, liberar: bool) -> list[str]:
    endereco = paginas_tv.origem(url)
    if liberar and endereco == _nexus(request):
        raise HTTPException(400, "Este é o endereço do próprio Nexus.")
    try:
        lista = paginas_tv.mudar_liberados(db, endereco, liberar)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    audit(db, user, "update", "configuracao", 1, ip=request.client.host if request.client else None,
          diff={"tv_endereco_liberado" if liberar else "tv_endereco_retirado": endereco})
    db.commit()
    return lista


@router.post("/liberados")
def liberar(body: Pagina, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> list[str]:
    """Libera o endereço (sem o caminho) para todas as TVs."""
    return _mudar(db, user, request, body.url, True)


@router.delete("/liberados")
def tirar(endereco: Annotated[Endereco, Query()], request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> list[str]:
    return _mudar(db, user, request, endereco, False)
