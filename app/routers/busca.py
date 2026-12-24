"""Endpoint da busca global (Ctrl+K).

Só transporte: a regra de o que pesquisar e como pontuar vive em
`app/services/busca.py`, que é testável sem subir a API.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.core.permissoes import acessa_todas_as_plantas, permissoes_efetivas
from app.core.planta import planta_ativa
from app.database import get_db
from app.models.core import Usuario
from app.models.enums import PapelUsuario
from app.services import busca as servico

router = APIRouter(prefix="/busca", tags=["busca"])


@router.get("", response_model=dict)
def buscar(
    q: str = Query(default="", max_length=120, description="Termo pesquisado."),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa),
) -> dict:
    """Procura o termo em ativos, produtos, software, usuários e plantas.

    Respeita a planta ativa (a do seletor no topo, ou a única do usuário):
    quem está preso a uma planta não encontra ativos de outra. Sem isso, a
    busca furaria o isolamento multi-tenant, que é justamente o que o resto
    do sistema protege.

    Vale também o que a pessoa pode abrir: módulo ou inventário sem acesso
    não aparece no resultado.
    """
    resultado = servico.buscar(
        db, q, planta_id=planta_id, permissoes=permissoes_efetivas(user),
        ver_usuarios=user.papel == PapelUsuario.ADMIN,
        ver_plantas=acessa_todas_as_plantas(user),
    )
    return resultado.para_dict()
