"""As contas do Início são feitas no banco: precisam dar o mesmo que item a item."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.models.core import Ativo, LogAuditoria, Movimentacao, Produto, Usuario
from app.routers.inicio import _taxa_30_dias
from app.routers.produtos import abaixo_do_minimo, painel_produtos
from tests.conftest import TestingSession


@pytest.mark.parametrize("dominio", [None, "ti", "impressora"])
def test_consumiveis_abaixo_do_minimo_batem_com_o_painel(client, dominio):
    with TestingSession() as db:
        # (mínimo, entrada, saída): sem movimento, zerado, negativo, abaixo, no limite e folgado.
        casos = [(0, 0, 0), (5, 0, 0), (5, 10, 10), (0, 2, 5), (5, 10, 6), (5, 10, 5), (5, 100, 1), (0, 3, 0)]
        for n, (minimo, entra, sai) in enumerate(casos):
            p = Produto(nome=f"Item {n}", sku=f"S{n}", dominio="ti" if n % 2 else "impressora", estoque_minimo=minimo)
            db.add(p)
            db.flush()
            for tipo, qtd in (("entrada", entra), ("saida", sai)):
                if qtd:
                    db.add(Movimentacao(tipo=tipo, quantidade=qtd, produto_id=p.id))
        db.add(Produto(nome="Excluído", sku="X", dominio="ti", deleted_at=datetime.now(timezone.utc)))
        db.commit()
        admin = db.get(Usuario, 1)
        baixos = [i["nome"] for i in painel_produtos(dominio, db, admin)["itens"] if i["situacao"] in ("zerado", "abaixo")]
        assert baixos
        assert abaixo_do_minimo(db, admin, dominio) == (len(baixos), baixos[:2])


def test_taxa_de_uso_de_30_dias_atras_desfaz_as_mudancas(client):
    agora = datetime.now(timezone.utc)
    antigo, recente = agora - timedelta(days=90), agora - timedelta(days=5)
    with TestingSession() as db:
        def ativo(n, status, criado, *logs):
            a = Ativo(planta_id=1, dominio="ti", patrimonio=f"T{n}", numero_serie=f"T{n}", status=status, created_at=criado)
            db.add(a)
            db.flush()
            for i, (acao, diff) in enumerate(logs):
                db.add(LogAuditoria(entidade="ativo", entidade_id=a.id, acao=acao, diff=diff, usuario_id=1,
                                    created_at=recente + timedelta(hours=i)))

        ativo(1, "em_uso", antigo)                                            # em uso, sem mudança
        ativo(2, "estoque", antigo)                                           # estoque, sem mudança
        ativo(3, "em_uso", antigo, ("atribuir", None))                        # estava em estoque
        ativo(4, "estoque", antigo, ("status", {"de": "em_uso"}), ("status", {"de": "manutencao"}))  # vale a 1ª
        ativo(5, "estoque", antigo, ("devolucao", {}))                        # estava emprestado
        ativo(6, "em_uso", recente, ("create", {"modelo": "x"}))              # não existia
        ativo(7, "em_uso", recente)                                           # não existia (sem log)
        db.commit()
        base = db.query(Ativo).filter(Ativo.deleted_at.is_(None))
        assert _taxa_30_dias(db, base, agora) == 60.0                         # 1, 4 e 5 em uso, de cinco
        assert _taxa_30_dias(db, base.filter(Ativo.patrimonio == "T7"), agora) is None
