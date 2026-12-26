"""O que acontece com o equipamento quando um empréstimo termina.

Usado pela tela de empréstimos e pela conferência de quem está saindo.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy.orm import Session

from app.models.core import Ativo
from app.models.emprestimo import Emprestimo, SituacaoEmprestimo
from app.models.enums import StatusAtivo

ABERTAS = (SituacaoEmprestimo.RESERVADO, SituacaoEmprestimo.RETIRADO)


def dia(valor) -> date | None:
    if valor is None:
        return None
    return valor.date() if isinstance(valor, datetime) else valor


def abertos_do_ativo(db: Session, ativo_id: int, exceto: int | None = None) -> list[Emprestimo]:
    q = db.query(Emprestimo).filter(
        Emprestimo.ativo_id == ativo_id,
        Emprestimo.deleted_at.is_(None),
        Emprestimo.situacao.in_(ABERTAS),
    )
    if exceto is not None:
        q = q.filter(Emprestimo.id != exceto)
    return q.order_by(Emprestimo.id).all()


def liberar_ativo(db: Session, ativo: Ativo, emprestimo_id: int, *, com_dano: bool) -> None:
    ativo.emprestado_em = None
    ativo.emprestado_para_id = None
    ativo.devolucao_prevista = None
    ativo.status = StatusAtivo.MANUTENCAO if com_dano else StatusAtivo.ESTOQUE
    # Já tem a próxima reserva marcada: o equipamento volta separado para ela.
    proxima = abertos_do_ativo(db, ativo.id, exceto=emprestimo_id)
    if proxima and not com_dano:
        ativo.status = StatusAtivo.RESERVADO
        ativo.emprestado_em = dia(proxima[0].retirada_prevista) or date.today()
        ativo.emprestado_para_id = proxima[0].usuario_id
        ativo.devolucao_prevista = dia(proxima[0].devolucao_prevista)
