"""Inventários (TI / Impressoras) que a conta pode ver, aplicados na consulta.

Quem só tem acesso a um inventário não pode ver nem mexer nos registros do
outro. As telas ligadas a equipamento (manutenções, empréstimos, contagens,
transferências, financeiro...) têm dezenas de consultas; conferir uma por uma
deixaria a próxima de fora. `limitar_inventarios`, declarada no router, marca
a sessão do banco e toda leitura dela passa a trazer só o que a conta alcança.

Administrador e conta com os dois inventários não são marcados: para eles as
consultas são exatamente as mesmas.

Onde a regra precisa do total de verdade (o rateio de um contrato, o
fechamento de uma contagem), use ``.execution_options(**TODOS)`` na consulta
ou ``with todos_os_inventarios(db)``.
"""
from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from functools import lru_cache
from typing import Literal

from fastapi import Depends, HTTPException
from sqlalchemy import and_, event, or_, select
from sqlalchemy.orm import Session, with_loader_criteria

from app.core.deps import get_current_user
from app.core.permissoes import INVENTARIOS, eh_admin, permissoes_efetivas, pode_inventario
from app.database import get_db
from app.models.base import Base
from app.models.contagem import Contagem
from app.models.core import Ativo, Produto, Usuario
from app.models.enums import Dominio

_CHAVE = "inventarios_da_conta"
# O que os relatórios aceitam em `dominio`.
InventarioOuTodos = Literal["ti", "impressora", "smartphone", "infra", "todos"]
TODOS = {"todos_inventarios": True}
# O total de licenças em uso vale para a empresa toda: esconder um lugar
# ocupado deixaria atribuir acima do contratado.
_FORA = {"AtribuicaoLicenca"}
# Onde o consumível foi instalado não decide quem vê a saída (é o consumível):
# escondê-la erraria o saldo do estoque.
_COLUNAS_FORA = {"ativo_instalado_id"}
SEM_ACESSO = "Seu usuário não tem acesso a este inventário."


@lru_cache(maxsize=16)
def _criterios(inventarios: tuple[str, ...]) -> tuple:
    ativos, produtos = Ativo.__table__, Produto.__table__
    visiveis = {
        ativos: select(ativos.c.id).where(ativos.c.dominio.in_(inventarios)),
        produtos: select(produtos.c.id).where(produtos.c.dominio.in_(inventarios)),
    }
    condicoes = {
        Ativo: Ativo.dominio.in_(inventarios),
        Produto: Produto.dominio.in_(inventarios),
        Contagem: or_(Contagem.dominio.is_(None), Contagem.dominio.in_(inventarios)),
    }
    # Tudo que aponta para um equipamento ou consumível segue o dono.
    for mapper in Base.registry.mappers:
        if mapper.class_ in condicoes or mapper.class_.__name__ in _FORA:
            continue
        regras = []
        for coluna in mapper.local_table.columns:
            if coluna.key in _COLUNAS_FORA:
                continue
            for fk in coluna.foreign_keys:
                if fk.column.table in visiveis:
                    atributo = getattr(mapper.class_, mapper.get_property_by_column(coluna).key)
                    dentro = atributo.in_(visiveis[fk.column.table])
                    regras.append(or_(atributo.is_(None), dentro) if coluna.nullable else dentro)
        if regras:
            condicoes[mapper.class_] = and_(*regras)
    return tuple(
        with_loader_criteria(classe, condicao, include_aliases=True, propagate_to_loaders=False)
        for classe, condicao in condicoes.items()
    )


@event.listens_for(Session, "do_orm_execute")
def _aplicar(estado) -> None:
    inventarios = estado.session.info.get(_CHAVE)
    if (inventarios is None or not estado.is_select or estado.is_column_load
            or estado.execution_options.get("todos_inventarios")):
        return
    estado.statement = estado.statement.options(*_criterios(inventarios))


def limitar_inventarios(db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> None:
    """Dependência de router: a requisição só lê os inventários da conta."""
    permitidos = tuple(i for i in INVENTARIOS if i in (permissoes_efetivas(user).get("inventarios") or []))
    if not eh_admin(user) and len(permitidos) < len(INVENTARIOS):
        db.info[_CHAVE] = permitidos


@contextmanager
def so_os_da_conta(db: Session, user: Usuario) -> Generator[None, None, None]:
    """O mesmo limite de `limitar_inventarios`, só num trecho."""
    antes = db.info.get(_CHAVE)
    limitar_inventarios(db, user)
    try:
        yield
    finally:
        if antes is None:
            db.info.pop(_CHAVE, None)
        else:
            db.info[_CHAVE] = antes


@contextmanager
def todos_os_inventarios(db: Session) -> Generator[None, None, None]:
    """Suspende o limite num trecho que precisa do total. Não devolva os registros lidos aqui."""
    antes = db.info.pop(_CHAVE, None)
    try:
        yield
    finally:
        if antes is not None:
            db.info[_CHAVE] = antes


def inventarios_pedidos(user: Usuario, dominio: str | None) -> tuple[Dominio, ...]:
    """O inventário pedido ou, com "todos", os que a conta pode ver."""
    if dominio == "todos":
        return tuple(Dominio(i) for i in INVENTARIOS if pode_inventario(user, i))
    if not pode_inventario(user, dominio or "ti"):
        raise HTTPException(403, SEM_ACESSO)
    return (Dominio(dominio or "ti"),)


def exigir_inventario(db: Session, dominio) -> None:
    permitidos = db.info.get(_CHAVE)
    if dominio is not None and permitidos is not None and getattr(dominio, "value", dominio) not in permitidos:
        raise HTTPException(403, SEM_ACESSO)
