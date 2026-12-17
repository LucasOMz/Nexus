"""Cada departamento da planta é uma sala do mapa 3D.

A sala é uma `Localizacao` ligada ao departamento por `departamento_id`: é ela
que guarda o andar e o retângulo no mapa, e é nela que a conferência e as
transferências já sabem trabalhar. Esta sincronização cria a sala que falta,
acompanha o nome do departamento e tira do mapa a sala de departamento
excluído.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.core import Ativo, Departamento, Localizacao


def departamentos_da_planta(db: Session, planta_id: int) -> list[Departamento]:
    """Os da planta, mais os legados (sem planta) que têm ativos nela."""
    legados_em_uso = {
        d for (d,) in db.query(Ativo.departamento_id)
        .filter(Ativo.planta_id == planta_id, Ativo.deleted_at.is_(None), Ativo.departamento_id.isnot(None))
        .distinct()
    }
    return (
        db.query(Departamento)
        .filter(Departamento.deleted_at.is_(None), Departamento.arquivado_em.is_(None),
                (Departamento.planta_id == planta_id)
                | (Departamento.planta_id.is_(None) & Departamento.id.in_(legados_em_uso or {0})))
        .order_by(Departamento.nome)
        .all()
    )


def sincronizar(db: Session, planta_id: int) -> bool:
    """Deixa uma sala por departamento da planta. Devolve se mudou algo (sem commit)."""
    departamentos = departamentos_da_planta(db, planta_id)
    por_id = {d.id: d for d in departamentos}
    salas = (
        db.query(Localizacao)
        .filter(Localizacao.planta_id == planta_id, Localizacao.deleted_at.is_(None))
        .all()
    )
    ligadas = {s.departamento_id: s for s in salas if s.departamento_id is not None}
    avulsas = {s.nome.strip().casefold(): s for s in salas if s.departamento_id is None}
    mudou = False

    for dep in departamentos:
        sala = ligadas.get(dep.id)
        if sala is None:
            # Já existe uma sala avulsa com o mesmo nome? Ela vira a do
            # departamento — evita "Financeiro" duas vezes no mapa.
            sala = avulsas.pop(dep.nome.strip().casefold(), None)
            if sala is None:
                sala = Localizacao(planta_id=planta_id, nome=dep.nome)
                db.add(sala)
            sala.departamento_id = dep.id
            mudou = True
        if sala.nome != dep.nome:
            sala.nome = dep.nome
            mudou = True

    # Departamento excluído (ou que mudou de planta): a sala sai do mapa. Se
    # ainda guarda ativos, continua como sala avulsa para não sumir com eles.
    for dep_id, sala in ligadas.items():
        if dep_id in por_id:
            continue
        com_ativos = db.query(Ativo.id).filter(
            Ativo.localizacao_id == sala.id, Ativo.deleted_at.is_(None)).first() is not None
        if com_ativos:
            sala.departamento_id = None
        else:
            sala.deleted_at = datetime.now(timezone.utc)
        mudou = True

    if mudou:
        db.flush()
    return mudou
