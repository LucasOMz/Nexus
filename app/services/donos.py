"""Quem ficou com cada equipamento, de quando até quando, e com qual termo.

Nada é guardado à parte: os períodos saem das atribuições, devoluções e
empréstimos que o Nexus já registra. A ficha do ativo, a lista de funcionários
e os avisos usam este mesmo cálculo.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, time, timezone

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, aliased

from app.core.inventarios import TODOS
from app.models.core import Ativo, LogAuditoria, Movimentacao, Termo, Usuario
from app.models.emprestimo import Emprestimo
from app.models.enums import StatusAtivo, TipoMov
from app.models.funcionario import Funcionario
from app.models.termo_entrega import EntregaTermo

CUSTODIA = (TipoMov.ATRIBUICAO, TipoMov.DEVOLUCAO)
# Em manutenção o equipamento continua no nome da pessoa: ele volta para ela.
COM_PESSOA = (StatusAtivo.EM_USO, StatusAtivo.EMPRESTADO, StatusAtivo.MANUTENCAO)
DEVOLVIDO = {StatusAtivo.ESTOQUE.value, StatusAtivo.DESCARTADO.value}


@dataclass
class Posse:
    ativo_id: int
    conta_id: int | None
    funcionario_id: int | None
    nome: str | None
    matricula: str | None
    de: datetime
    entregue_por: str | None = None
    ate: datetime | None = None
    atual: bool = True
    emprestimo_id: int | None = None
    emprestimo: bool = False
    termo_id: int | None = None
    termo: dict | None = None

    def mesma_pessoa(self, outra: Posse) -> bool:
        if self.funcionario_id is not None:
            return self.funcionario_id == outra.funcionario_id
        return self.conta_id is not None and self.conta_id == outra.conta_id

    def encerrar(self, em: datetime | None) -> None:
        self.ate, self.atual = em, False


def _utc(valor: datetime) -> datetime:
    return valor.replace(tzinfo=timezone.utc) if valor.tzinfo is None else valor


def _para(diff: dict | None) -> str | None:
    """O status novo de um registro da auditoria, nos dois formatos já gravados."""
    dados = diff or {}
    status = dados.get("status")
    return dados.get("para") or (status.get("para") if isinstance(status, dict) else status)


def _eventos(db: Session, ids: list[int]) -> dict[int, list[tuple]]:
    """`{ativo: [(quando, ordem, tipo, registro)]}` em ordem de acontecimento."""
    saida: dict[int, list[tuple]] = {i: [] for i in ids}
    # Voltar ao estoque pelo status não gravava devolução; o registro da auditoria mostra quando foi.
    for log in db.scalars(select(LogAuditoria).where(
            LogAuditoria.entidade == "ativo", LogAuditoria.entidade_id.in_(ids),
            LogAuditoria.acao.in_(("status", "update")))):
        if _para(log.diff) in DEVOLVIDO:
            saida[log.entidade_id].append((_utc(log.created_at), (0, log.id), "fim", None))
    for mov in db.scalars(select(Movimentacao).where(
            Movimentacao.ativo_id.in_(ids), Movimentacao.deleted_at.is_(None), Movimentacao.tipo.in_(CUSTODIA))):
        tipo = "atribuicao" if mov.tipo == TipoMov.ATRIBUICAO else "fim"
        saida[mov.ativo_id].append((_utc(mov.data_mov), (1, mov.id), tipo, mov))
    for emp in db.scalars(select(Emprestimo).where(
            Emprestimo.ativo_id.in_(ids), Emprestimo.retirado_em.is_not(None))):
        saida[emp.ativo_id].append((_utc(emp.retirado_em), (2, emp.id), "emprestimo", emp))
        if emp.devolvido_em:
            saida[emp.ativo_id].append((_utc(emp.devolvido_em), (3, emp.id), "volta", emp))
    for lista in saida.values():
        lista.sort(key=lambda e: e[:2])
    return saida


def _pessoas(db: Session, contas: Iterable[int | None]) -> dict[int, tuple]:
    ids = {c for c in contas if c is not None}
    if not ids:
        return {}
    # Conta excluída continua no histórico.
    return {uid: (fid, nome_ad or nome, matricula) for uid, nome, fid, nome_ad, matricula in db.execute(
        select(Usuario.id, Usuario.nome, Usuario.funcionario_id, Funcionario.nome, Funcionario.matricula)
        .outerjoin(Funcionario, Funcionario.id == Usuario.funcionario_id).where(Usuario.id.in_(ids)))}


def _ligar_termos(db: Session, posses: dict[int, list[Posse]]) -> None:
    termos = list(db.scalars(select(Termo).where(Termo.ativo_id.in_(posses), Termo.deleted_at.is_(None)).order_by(Termo.id)))
    if not termos:
        return
    por_id = {t.id: t for t in termos}
    for termo in termos:
        # O termo é do último período daquela conta que já tinha começado.
        dona = next((p for p in reversed(posses[termo.ativo_id]) if p.emprestimo_id is None
                     and p.conta_id == termo.usuario_id and p.de <= _utc(termo.data_assinatura)), None)
        if dona is not None:
            dona.termo_id = termo.id
    usados = [p.termo_id for lista in posses.values() for p in lista if p.termo_id]
    assinados = {termo_id: entrega_id for termo_id, entrega_id in db.execute(
        select(EntregaTermo.termo_id, EntregaTermo.id)
        .where(EntregaTermo.termo_id.in_(usados), EntregaTermo.estado == "assinado").order_by(EntregaTermo.id))}
    for lista in posses.values():
        for p in lista:
            termo = por_id.get(p.termo_id)
            if termo is not None:
                p.termo = {"id": termo.id, "assinado": termo.id in assinados, "entrega_id": assinados.get(termo.id),
                           "tem_pdf": termo.id in assinados or bool(termo.pdf_path)}


def posses(db: Session, ativo_ids: Iterable[int], *, termos: bool = True) -> dict[int, list[Posse]]:
    """Os períodos de cada equipamento, do mais antigo para o mais novo."""
    ids = list(set(ativo_ids))
    if not ids:
        return {}
    ativos = {a.id: a for a in db.execute(
        select(Ativo.id, Ativo.status, Ativo.deleted_at, Ativo.emprestado_para_id, Ativo.emprestado_em)
        .where(Ativo.id.in_(ids)).execution_options(**TODOS))}
    eventos = _eventos(db, ids)
    contas = {a.emprestado_para_id for a in ativos.values()}
    for lista in eventos.values():
        for _, _, tipo, registro in lista:
            if tipo == "atribuicao":
                contas |= {registro.destino_usuario_id, registro.usuario_id}
            elif tipo == "emprestimo":
                contas |= {registro.usuario_id, registro.retirada_registrada_por_id}
    pessoas = _pessoas(db, contas)

    def nova(ativo_id: int, conta: int | None, de: datetime, por: int | None = None, **extra) -> Posse:
        fid, nome, matricula = pessoas.get(conta, (None, None, None))
        extra["nome"] = nome or extra.pop("nome", None)
        return Posse(ativo_id=ativo_id, conta_id=conta, funcionario_id=fid, matricula=matricula, de=de,
                     entregue_por=pessoas.get(por, (None, None, None))[1], **extra)

    saida: dict[int, list[Posse]] = {}
    for ativo_id, ativo in ativos.items():
        lista: list[Posse] = []
        aberta: Posse | None = None
        for quando, _, tipo, r in eventos[ativo_id]:
            if tipo == "volta" and (aberta is None or aberta.emprestimo_id != r.id):
                continue
            if tipo in ("fim", "volta"):
                if aberta is not None:
                    aberta.encerrar(quando)
                aberta = None
                continue
            if tipo == "atribuicao":
                seguinte = nova(ativo_id, r.destino_usuario_id, quando, r.usuario_id,
                                emprestimo=(r.observacoes or "").startswith("Empréstimo — chamado"))
                # Atribuir de novo à mesma pessoa só gera outro termo: o período é um só.
                if aberta is not None and aberta.emprestimo == seguinte.emprestimo and aberta.mesma_pessoa(seguinte):
                    aberta.conta_id = seguinte.conta_id
                    continue
            else:
                seguinte = nova(ativo_id, r.usuario_id, quando, r.retirada_registrada_por_id, nome=r.retirado_por_nome,
                                emprestimo=True, emprestimo_id=r.id, termo_id=r.termo_id)
            if aberta is not None:
                aberta.encerrar(quando)
            aberta = seguinte
            lista.append(aberta)
        if ativo.status == StatusAtivo.EMPRESTADO and ativo.emprestado_para_id and (
                aberta is None or aberta.conta_id != ativo.emprestado_para_id):
            # Empréstimo antigo, sem movimentação gravada.
            de = datetime.combine(ativo.emprestado_em, time(), timezone.utc) if ativo.emprestado_em else None
            if de is not None:
                if aberta is not None:
                    aberta.encerrar(de)
                aberta = nova(ativo_id, ativo.emprestado_para_id, de, emprestimo=True)
                lista.append(aberta)
        if aberta is not None and (ativo.deleted_at or ativo.status not in COM_PESSOA):
            # Saiu da pessoa sem registro de quando.
            aberta.encerrar(_utc(ativo.deleted_at) if ativo.deleted_at else None)
        saida[ativo_id] = lista
    if termos:
        _ligar_termos(db, saida)
    return saida


def atual(db: Session, ativo_id: int) -> Posse | None:
    """O período em aberto, se o equipamento está com alguém."""
    lista = posses(db, [ativo_id], termos=False).get(ativo_id)
    return lista[-1] if lista and lista[-1].atual else None


def nomes(db: Session, ativos: Iterable[Ativo]) -> dict[int, str | None]:
    """Quem aparece em "Com quem está", para uma lista de equipamentos.

    É a pessoa da ficha: o responsável pelo equipamento. Sem ninguém no
    registro, vale quem o agente viu usando a máquina.
    """
    ativos = [a for a in ativos if a is not None]
    ids = [a.id for a in ativos if a.status in COM_PESSOA]
    donos_de: dict[int, str | None] = {}
    for i in range(0, len(ids), 1000):
        for ativo_id, lista in posses(db, ids[i:i + 1000], termos=False).items():
            if lista and lista[-1].atual:
                donos_de[ativo_id] = lista[-1].nome
    return {a.id: donos_de.get(a.id) or a.emprestado_para_nome or a.ultimo_usuario for a in ativos}


def _responsavel_sql():
    ultima, conta, pessoa = aliased(Movimentacao), aliased(Usuario), aliased(Funcionario)
    qual = select(ultima.id).where(
        ultima.ativo_id == Ativo.id, ultima.deleted_at.is_(None), ultima.tipo.in_(CUSTODIA),
    ).order_by(ultima.data_mov.desc(), ultima.id.desc()).limit(1).correlate(Ativo).scalar_subquery()
    mov = aliased(Movimentacao)
    nome = (select(func.coalesce(pessoa.nome, conta.nome)).select_from(mov)
            .join(conta, conta.id == mov.destino_usuario_id).outerjoin(pessoa, pessoa.id == conta.funcionario_id)
            .where(mov.id == qual, mov.tipo == TipoMov.ATRIBUICAO).correlate(Ativo).scalar_subquery())
    return case((Ativo.status.in_((StatusAtivo.EM_USO, StatusAtivo.MANUTENCAO)), nome))


# O responsável em SQL, para busca, relatórios e blocos: a última atribuição sem
# devolução depois. No empréstimo, quem consulta usa a pessoa do empréstimo.
RESPONSAVEL = _responsavel_sql()


def registrar_volta(db: Session, ativo: Ativo, user: Usuario) -> None:
    """Grava a devolução quando o equipamento volta ao estoque ou é descartado pelo status."""
    ultima = db.scalar(select(Movimentacao).where(
        Movimentacao.ativo_id == ativo.id, Movimentacao.deleted_at.is_(None), Movimentacao.tipo.in_(CUSTODIA))
        .order_by(Movimentacao.data_mov.desc(), Movimentacao.id.desc()).limit(1))
    if ultima is not None and ultima.tipo == TipoMov.ATRIBUICAO:
        db.add(Movimentacao(tipo=TipoMov.DEVOLUCAO, ativo_id=ativo.id, usuario_id=user.id,
                            origem_usuario_id=ultima.destino_usuario_id))


def saida(p: Posse) -> dict:
    return {"nome": p.nome, "matricula": p.matricula, "de": p.de, "ate": p.ate, "atual": p.atual,
            "entregue_por": p.entregue_por, "emprestimo": p.emprestimo, "termo": p.termo}
