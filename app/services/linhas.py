"""Linhas de celular: o número e o chip da empresa, com ou sem aparelho.

"Em uso" é a linha que está num aparelho que está com alguém. A linha parada
num aparelho em estoque também é paga sem ninguém usar.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models.core import Ativo, Usuario
from app.models.enums import Dominio, StatusAtivo
from app.models.smartphone import LinhaMovel
from app.services import donos
from app.services.audit_service import audit

# Aparelho excluído ou descartado não segura a linha.
NO_APARELHO = and_(Ativo.id == LinhaMovel.ativo_id, Ativo.deleted_at.is_(None), Ativo.status != StatusAtivo.DESCARTADO)
EM_USO = and_(Ativo.id.is_not(None), Ativo.status.in_(donos.COM_PESSOA))


@dataclass
class Resumo:
    total: int
    em_uso: int
    custo: float
    custo_sem_uso: float

    @property
    def sem_uso(self) -> int:
        return self.total - self.em_uso


def so_digitos(texto: str | None) -> str:
    return "".join(c for c in texto or "" if c in "0123456789")


def limpar_numero(valor: str) -> str:
    """Só os dígitos, com DDD e sem o 55 do Brasil."""
    if re.search(r"[^\d\s().+/-]", valor):
        raise ValueError("Use só números no telefone. Exemplo: (11) 90000-0000.")
    digitos = so_digitos(valor)
    if len(digitos) in (12, 13) and digitos.startswith("55"):
        digitos = digitos[2:]
    if not 10 <= len(digitos) <= 15:
        raise ValueError("Informe o número com DDD. Exemplo: (11) 90000-0000.")
    return digitos


def fmt_numero(n: str) -> str:
    if len(n) not in (10, 11):
        return f"+{n}"
    return f"({n[:2]}) {n[2:-4]}-{n[-4:]}"


def consulta(planta_id: int | None):
    """Linhas da planta. A linha num aparelho acompanha a planta dele."""
    q = select(LinhaMovel, Ativo).outerjoin(Ativo, NO_APARELHO).where(LinhaMovel.deleted_at.is_(None))
    if planta_id is not None:
        q = q.where(func.coalesce(Ativo.planta_id, LinhaMovel.planta_id) == planta_id)
    return q


def filtrar(q, *, operadora: str | None = None, busca: str | None = None):
    if operadora:
        q = q.where(LinhaMovel.operadora == operadora)
    if busca and busca.strip():
        termo = f"%{busca.strip()}%"
        condicoes = [LinhaMovel.operadora.ilike(termo), LinhaMovel.plano.ilike(termo), Ativo.patrimonio.ilike(termo),
                     Ativo.modelo.ilike(termo), Ativo.ultimo_usuario.ilike(termo), donos.RESPONSAVEL.ilike(termo),
                     Ativo.emprestado_para_id.in_(select(Usuario.id).where(Usuario.nome.ilike(termo)))]
        if numero := numero_da_busca(busca):
            condicoes += [LinhaMovel.numero.contains(numero), LinhaMovel.chip_final.contains(numero)]
        q = q.where(or_(*condicoes))
    return q


def numero_da_busca(busca: str) -> str | None:
    """ "(11) 90000-0012" vira "11900000012"; texto com letras não é número."""
    return so_digitos(busca) or None if re.fullmatch(r"[\d\s().+-]+", busca.strip()) else None


def resumir(db: Session, q) -> Resumo:
    valor = func.coalesce(LinhaMovel.valor_mensal, 0)
    total, em_uso, custo, usado = db.execute(q.with_only_columns(
        func.count(LinhaMovel.id), func.coalesce(func.sum(case((EM_USO, 1), else_=0)), 0),
        func.coalesce(func.sum(valor), 0), func.coalesce(func.sum(case((EM_USO, valor), else_=0)), 0),
        maintain_column_froms=True)).one()
    return Resumo(int(total), int(em_uso), float(custo), float(custo - usado))


def descrever(db: Session, pares: list[tuple[LinhaMovel, Ativo | None]]) -> list[dict[str, Any]]:
    """As linhas prontas para a tela, com o aparelho e a pessoa."""
    em_uso = [a.id for _, a in pares if a is not None and a.status in donos.COM_PESSOA]
    posses = donos.posses(db, em_uso, termos=False)
    saida = []
    for linha, ativo in pares:
        usando = ativo is not None and ativo.status in donos.COM_PESSOA
        dono = next((p for p in reversed(posses.get(ativo.id) or []) if p.atual), None) if usando else None
        saida.append({
            "id": linha.id, "numero": linha.numero, "operadora": linha.operadora, "plano": linha.plano,
            "chip_final": linha.chip_final, "valor_mensal": float(linha.valor_mensal) if linha.valor_mensal is not None else None,
            "observacoes": linha.observacoes, "desde": linha.desde, "em_uso": usando,
            "aparelho": None if ativo is None else {
                "id": ativo.id, "codigo": ativo.patrimonio or ativo.numero_serie, "status": ativo.status.value,
                "nome": " ".join(filter(None, [ativo.marca, ativo.modelo]))},
            "com_quem": ((dono.nome if dono else None) or ativo.emprestado_para_nome or ativo.ultimo_usuario) if usando else None,
            "departamento": ativo.departamento.nome if usando and ativo.departamento else None,
        })
    return saida


def listar(db: Session, q, *, inicio: int = 0, limite: int | None = None) -> list[dict[str, Any]]:
    # Primeiro o que pede ação: as que ninguém está usando.
    q = q.order_by(case((EM_USO, 1), else_=0), LinhaMovel.numero).offset(inicio)
    if limite is not None:
        q = q.limit(limite)
    q = q.options(selectinload(Ativo.departamento), selectinload(Ativo.emprestado_para))
    return descrever(db, [(linha, ativo) for linha, ativo in db.execute(q)])


def buscar(db: Session, linha_id: int, planta_id: int | None) -> tuple[LinhaMovel, Ativo | None]:
    achada = db.execute(consulta(planta_id).where(LinhaMovel.id == linha_id).with_for_update(of=LinhaMovel)).first()
    if achada is None:
        raise HTTPException(404, "Linha não encontrada.")
    return achada[0], achada[1]


def conferir_numero(db: Session, numero: str, linha_id: int | None = None) -> None:
    if db.scalar(select(LinhaMovel.id).where(LinhaMovel.numero == numero, LinhaMovel.deleted_at.is_(None),
                                             LinhaMovel.id != (linha_id or 0)).limit(1)):
        raise HTTPException(409, f"A linha {fmt_numero(numero)} já está cadastrada.")


def soltar(db: Session, linha: LinhaMovel, ativo: Ativo | None, user: Usuario, ip: str | None) -> None:
    """Tira a linha do aparelho; ela fica guardada na planta em que o aparelho estava."""
    if ativo is not None:
        linha.planta_id = ativo.planta_id
        audit(db, user, "tirar_linha", "ativo", ativo.id, ip=ip, diff={"linha": fmt_numero(linha.numero), "linha_id": linha.id})
    linha.ativo_id = None
    linha.desde = date.today()
    db.flush()


def trocar(db: Session, ativo: Ativo, linha_id: int | None, planta_id: int | None, user: Usuario, ip: str | None) -> None:
    """Coloca a linha no aparelho. A que estava nele fica guardada, sem uso."""
    if ativo.dominio != Dominio.SMARTPHONE:
        raise HTTPException(400, "Só celular e tablet recebem linha.")
    atual = db.scalar(select(LinhaMovel).where(LinhaMovel.ativo_id == ativo.id, LinhaMovel.deleted_at.is_(None)).with_for_update(of=LinhaMovel))
    if linha_id == (atual.id if atual else None):
        return
    nova = None
    if linha_id is not None:
        if ativo.status == StatusAtivo.DESCARTADO:
            raise HTTPException(409, "O aparelho está descartado e não pode receber linha.")
        nova, onde = buscar(db, linha_id, planta_id)
        if onde is not None:
            raise HTTPException(409, f"A linha {fmt_numero(nova.numero)} já está no aparelho {onde.patrimonio or onde.numero_serie}.")
    if atual is not None:
        soltar(db, atual, ativo, user, ip)
    if nova is not None:
        nova.ativo_id, nova.planta_id, nova.desde = ativo.id, ativo.planta_id, date.today()
        audit(db, user, "colocar_linha", "ativo", ativo.id, ip=ip, diff={"linha": fmt_numero(nova.numero), "linha_id": nova.id})
    db.flush()
