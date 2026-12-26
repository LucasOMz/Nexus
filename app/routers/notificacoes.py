"""Notificações do dia — o que o usuário precisa saber agora.

Fonte principal: **empréstimos**. Avisa no dia em que o equipamento precisa ser
devolvido, quando está atrasado e quando a devolução está próxima.

Cada usuário vê apenas o que é da **sua planta** (o administrador vê todas),
pela mesma regra usada no calendário.
"""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.core.deps import get_current_user
from app.core.inventarios import TODOS
from app.core.permissoes import (
    EDITAR,
    acessa_todas_as_plantas,
    eh_admin,
    planta_em_uso,
    pode_modulo,
    pode_nivel,
)
from app.core.planta import aplicar_filtro, planta_ativa
from app.database import get_db
from app.models.core import Ativo, Usuario
from app.models.enums import StatusAtivo

router = APIRouter(prefix="/notificacoes", tags=["notificacoes"])

# Quantos dias antes começa o aviso de "está chegando a hora".
DIAS_DE_ANTECEDENCIA = 3


def _texto_dias(dias: int) -> str:
    if dias == 0:
        return "hoje"
    if dias == 1:
        return "amanhã"
    return f"em {dias} dias"


@router.get("")
def listar(
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa),
) -> dict:
    """Notificações do usuário, das mais urgentes para as menos.

    Usuário comum sem planta recebe lista vazia em vez de erro: o sino não deve
    virar um alerta vermelho só porque falta configurar a planta.
    """
    if not acessa_todas_as_plantas(user) and planta_id is None:
        return {"total": 0, "urgentes": 0, "nao_lidos": 0, "itens": []}

    hoje = date.today()
    consulta = (
        db.query(Ativo)
        .options(selectinload(Ativo.planta), selectinload(Ativo.emprestado_para))
        .filter(
            Ativo.deleted_at.is_(None),
            Ativo.status == StatusAtivo.EMPRESTADO,
            Ativo.devolucao_prevista.isnot(None),
            Ativo.devolucao_prevista <= hoje + timedelta(days=DIAS_DE_ANTECEDENCIA),
        )
    )
    consulta = aplicar_filtro(consulta, Ativo, planta_id)

    itens: list[dict] = []
    # Quem não tem estas telas (o RH, por exemplo) não fica sabendo dos empréstimos pelo sino.
    ve_emprestimos = any(pode_modulo(user, m) for m in ("emprestimos", "ativos", "calendario"))
    for a in consulta.order_by(Ativo.devolucao_prevista).all() if ve_emprestimos else []:
        dias = (a.devolucao_prevista - hoje).days
        chamado = a.numero_chamado or "sem chamado"
        onde = f" · {a.planta_sigla}" if a.planta_sigla else ""
        quem = f" · com {a.emprestado_para_nome}" if a.emprestado_para_nome else ""

        if dias < 0:
            itens.append({
                "tipo": "emprestimo_atrasado",
                "nivel": "erro",
                "titulo": f"Devolução atrasada há {abs(dias)} dia(s)",
                "detalhe": f"{a.patrimonio} — {a.modelo or 'sem modelo'}{onde}. Chamado {chamado}{quem}.",
                "ativo_id": a.id,
                "dominio": a.dominio.value,
                "patrimonio": a.patrimonio,
                "dias": dias,
            })
        elif dias == 0:
            itens.append({
                "tipo": "emprestimo_hoje",
                "nivel": "urgente",
                "titulo": "Devolução é HOJE",
                "detalhe": f"Pegar {a.patrimonio} — {a.modelo or 'sem modelo'}{onde}. Chamado {chamado}{quem}.",
                "ativo_id": a.id,
                "dominio": a.dominio.value,
                "patrimonio": a.patrimonio,
                "dias": 0,
            })
        else:
            itens.append({
                "tipo": "emprestimo_proximo",
                "nivel": "info",
                "titulo": f"Devolução {_texto_dias(dias)}",
                "detalhe": f"{a.patrimonio} — {a.modelo or 'sem modelo'}{onde}. Chamado {chamado}{quem}.",
                "ativo_id": a.id,
                "dominio": a.dominio.value,
                "patrimonio": a.patrimonio,
                "dias": dias,
            })

    # Ordena por urgência: atrasado, hoje, depois os próximos.
    ordem = {"emprestimo_atrasado": 0, "emprestimo_hoje": 1, "emprestimo_proximo": 2}
    itens.sort(key=lambda i: (ordem.get(i["tipo"], 9), i["dias"]))

    # --- Transferências esperando decisão deste usuário --------------------
    for item in _transferencias_pendentes(db, user):
        itens.insert(0, item)

    # --- Contratos de locação perto do fim ---------------------------------
    # No FIM da lista, e não no topo: os avisos do topo são de empréstimo
    # atrasado, que se resolve hoje. Contrato vencendo é negociação, e cabe
    # melhor depois.
    if pode_modulo(user, "contratos"):
        itens.extend(_contratos_vencendo(db, user))

    # O sino mostra quantos avisos ainda não foram lidos — a mesma conta da
    # aba "Não lidos" da tela de avisos.
    from app.services import avisos

    avisos.sincronizar(db, user)
    db.commit()

    # ## O painel precisa mostrar o que o número conta
    #
    # O número vem dos avisos gravados (impressoras sem resposta, suprimento
    # baixo, conferências, máquinas do agente na fila...), mas a lista só
    # trazia empréstimos, transferências e contratos. Resultado: o sino
    # mostrava "3" e, ao abrir, "Tudo em dia". Agora os avisos dos outros
    # tipos entram na lista, com o id para marcar como lido e a rota certa.
    ja_listados = {"emprestimo", "transferencia", "contrato"}
    momento = avisos.agora()
    from sqlalchemy import select as _select

    from app.models.aviso import AvisoUsuario

    gravados = db.scalars(_select(AvisoUsuario).where(
        AvisoUsuario.usuario_id == user.id, AvisoUsuario.resolvido_em.is_(None),
        AvisoUsuario.tipo.notin_(ja_listados)).order_by(AvisoUsuario.criado_em.desc())).all()
    extras = []
    for a in gravados:
        if avisos.silenciado(a, momento):
            continue
        dados = avisos.serializar(a)
        extras.append({**dados, "aviso_id": a.id, "nivel": {"aviso": "urgente"}.get(a.nivel, a.nivel)})
    # Não lidos primeiro; entre eles, os mais graves.
    peso = {"erro": 0, "urgente": 1, "info": 2}
    extras.sort(key=lambda i: (i["lido"], peso.get(i["nivel"], 3)))
    # O que o número do sino conta vem primeiro; os já lidos vão para o fim.
    itens[:0] = [i for i in extras if not i["lido"]]
    itens.extend(i for i in extras if i["lido"])
    return {
        "total": len(itens),
        "urgentes": sum(1 for i in itens if i["nivel"] in ("erro", "urgente")),
        "nao_lidos": avisos.nao_lidos(db, user),
        "itens": itens,
    }


def _contratos_vencendo(db: Session, user: Usuario) -> list[dict]:
    """Avisa sobre contratos de locação perto do fim.

    ## Um aviso por CONTRATO, não por ativo

    Um contrato com 50 notebooks geraria 50 itens idênticos — e o sino vira
    ruído que ninguém olha. O que vence é o **contrato**; os equipamentos
    vão junto.

    ## Por que este aviso importa mais que os outros

    Devolver equipamento locado depois do prazo costuma gerar multa, e a
    renovação tem que ser negociada com antecedência. É o aviso com maior
    custo por ser ignorado.

    Só contratos com `fim` definido entram: prazo indeterminado não vence.
    """
    from app.models.contrato import Contrato
    from app.models.enums import TipoContrato

    # Janela de 90 dias: além disso não é decisão de agora, e encheria a
    # lista de coisas para depois.
    limite = date.today() + timedelta(days=90)

    q = (
        db.query(Contrato)
        .filter(
            Contrato.deleted_at.is_(None),
            Contrato.fim.isnot(None),
            Contrato.fim <= limite,
            Contrato.tipo.in_([TipoContrato.LOCACAO, TipoContrato.COMODATO]),
        )
    )
    q = aplicar_filtro(q, Contrato, planta_em_uso(user))

    contratos = q.order_by(Contrato.fim).all()
    # Uma contagem agrupada, em vez de uma consulta por contrato.
    por_contrato = dict(
        db.query(Ativo.contrato_id, func.count(Ativo.id))
        .filter(Ativo.contrato_id.in_([c.id for c in contratos]), Ativo.deleted_at.is_(None))
        .group_by(Ativo.contrato_id).execution_options(**TODOS).all()
    ) if contratos else {}

    saida = []
    for c in contratos:
        dias = (c.fim - date.today()).days

        if dias < 0:
            nivel, titulo = "erro", f"Contrato {c.numero} venceu há {abs(dias)} dia(s)"
        elif dias == 0:
            nivel, titulo = "erro", f"Contrato {c.numero} vence HOJE"
        elif dias <= 30:
            nivel, titulo = "urgente", f"Contrato {c.numero} vence em {dias} dia(s)"
        else:
            nivel, titulo = "info", f"Contrato {c.numero} vence {_texto_dias(dias)}"

        quantos = por_contrato.get(c.id, 0)
        fornecedor = getattr(c.fornecedor, "nome", None) if c.fornecedor else None

        detalhe = (
            f"{c.fim.strftime('%d/%m/%Y')} · {quantos} equipamento(s)"
            + (f" · {fornecedor}" if fornecedor else "")
        )
        if dias < 0:
            detalhe += ". Devolver atrasado pode gerar multa."
        elif dias <= 30:
            detalhe += ". Renove ou devolva antes do prazo."
        else:
            detalhe += ". Vale começar a negociação da renovação."

        saida.append({
            "tipo": "contrato_vencendo",
            "nivel": nivel,
            "titulo": titulo,
            "detalhe": detalhe,
            "contrato_id": c.id,
            "contrato_numero": c.numero,
            "fim": c.fim.isoformat(),
            "dias": dias,
            # Para onde clicar leva.
            "rota": f"#/contratos/{c.id}",
        })
    return saida


def _transferencias_pendentes(db: Session, user: Usuario) -> list[dict]:
    """O que este usuário precisa decidir agora.

    O técnico decide o que chega para a planta dele; o administrador decide o
    que já passou pelo destino.
    """
    from app.models.core import Transferencia
    from app.routers.transferencias import MOTIVOS

    base = db.query(Transferencia).options(
        selectinload(Transferencia.ativo),
        selectinload(Transferencia.planta_origem),
        selectinload(Transferencia.planta_destino),
        selectinload(Transferencia.solicitado_por),
    )

    if eh_admin(user):
        pendentes = base.filter(Transferencia.status == "aguardando_admin").all()
        acao = "Aprovar como administrador"
    elif pode_nivel(user, "movimentacoes", EDITAR):
        # Sem planta = acesso a todas as plantas: recebe por qualquer uma.
        pendentes = base.filter(Transferencia.status == "aguardando_destino")
        if planta_em_uso(user) is not None:
            pendentes = pendentes.filter(Transferencia.planta_destino_id == planta_em_uso(user))
        pendentes = pendentes.all()
        acao = "Aprovar chegada"
    else:
        return []

    saida = []
    for t in pendentes:
        origem = t.planta_origem.sigla if t.planta_origem else "?"
        destino = t.planta_destino.sigla if t.planta_destino else "?"
        motivo = MOTIVOS.get(t.motivo, t.motivo)
        saida.append({
            "tipo": "transferencia_pendente",
            "nivel": "urgente",
            "titulo": f"Transferência aguardando você ({acao})",
            "detalhe": f"{(t.ativo.patrimonio if t.ativo else '?')} — {origem} → {destino}. "
                       f"{motivo}, pedido por {(t.solicitado_por.nome if t.solicitado_por else '—')}.",
            "transferencia_id": t.id,
            "dominio": t.ativo.dominio.value if t.ativo else None,
            "patrimonio": t.ativo.patrimonio if t.ativo else None,
            "dias": 0,
        })
    return saida
