"""Smartphones: trazer os celulares e tablets que estão em Computadores.

Cadastro, lista e ficha são os de sempre (`/ativos`, com `dominio=smartphone`).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_module, require_write
from app.core.permissoes import pode_inventario
from app.core.planta import planta_ativa_obrigatoria
from app.database import get_db
from app.models.core import Usuario
from app.services import donos, smartphones

router = APIRouter(prefix="/smartphones", tags=["smartphones"], dependencies=[Depends(require_module("ativos"))])


def _dois_inventarios(user: Usuario = Depends(get_current_user)) -> Usuario:
    if not (pode_inventario(user, "ti") and pode_inventario(user, "smartphone")):
        raise HTTPException(403, "Seu usuário precisa ter acesso a Computadores e a Smartphones.")
    return user


class Trazer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[int] = Field(min_length=1, max_length=2000)


@router.get("/em-computadores")
def em_computadores(
    db: Session = Depends(get_db), _: Usuario = Depends(_dois_inventarios), user: Usuario = Depends(require_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> list[dict]:
    """Celulares e tablets cadastrados em Computadores nesta planta."""
    saida = []
    achados = smartphones.candidatos(db, planta_id)
    posses = donos.posses(db, [a.id for a, _ in achados], termos=False)
    for ativo, tipo in achados:
        dono = next((p for p in reversed(posses.get(ativo.id) or []) if p.atual), None)
        saida.append({"id": ativo.id, "tipo": tipo, "codigo": ativo.patrimonio or ativo.numero_serie,
                      "aparelho": " ".join(filter(None, [ativo.marca, ativo.modelo])) or None,
                      "com_quem": (dono.nome if dono else None) or ativo.emprestado_para_nome or ativo.ultimo_usuario})
    return saida


@router.post("/trazer")
def trazer(
    body: Trazer, request: Request, db: Session = Depends(get_db), _: Usuario = Depends(_dois_inventarios),
    user: Usuario = Depends(require_write), planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    ip = request.client.host if request.client else None
    quantidade = smartphones.trazer(db, body.ids, planta_id, user, ip)
    db.commit()
    return {"quantidade": quantidade}
