"""Calendário de empréstimos.

Mostra, em visão mensal, quais ativos estão emprestados e até quando — a
"agenda" de devoluções. Alimentado pelos campos de empréstimo do ativo
(`numero_chamado`, `emprestado_em`, `devolucao_prevista`).
"""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from app.core.deps import get_current_user
from app.core.planta import aplicar_filtro, exigir_planta_do_usuario, planta_ativa
from app.database import get_db
from app.models.core import Ativo, Usuario
from app.models.enums import StatusAtivo

router = APIRouter(prefix="/calendario", tags=["calendario"])


class EmprestimoNoCalendario(BaseModel):
    ativo_id: int
    patrimonio: str
    modelo: str | None = None
    marca: str | None = None
    planta_sigla: str | None = None
    numero_chamado: str | None = None
    emprestado_em: date
    devolucao_prevista: date
    emprestado_para_nome: str | None = None
    localizacao: str | None = None
    atrasado: bool = False
    dias_restantes: int = 0


class ContratoNoCalendario(BaseModel):
    """Um contrato vencendo, para aparecer no dia.

    ## Por que ele entra na agenda

    A agenda mostrava **só empréstimo**. Mas contrato vencendo é compromisso
    com data, igual — e quem abre o mês para planejar precisa ver os dois no
    mesmo calendário, não descobrir o vencimento numa notificação solta.

    O sino já avisava (`_contratos_vencendo`); aqui o mesmo dado vira marca
    no dia.
    """

    contrato_id: int
    numero: str
    tipo: str | None = None
    fornecedor: str | None = None
    planta_sigla: str | None = None
    fim: date
    dias_restantes: int = 0
    valor_mensal: float | None = None


@router.get("/contratos")
def contratos(
    inicio: date | None = Query(default=None, description="Primeiro dia do período"),
    fim: date | None = Query(default=None, description="Último dia do período"),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa),
) -> list[ContratoNoCalendario]:
    """Contratos cujo vencimento cai no período visível.

    Sem filtro de status: contrato não tem ciclo, ele simplesmente vence. O
    que interessa é a data de fim dentro da janela que a tela está mostrando.
    """
    from app.models.contrato import Contrato

    hoje = date.today()
    primeiro = inicio or hoje.replace(day=1)
    ultimo = fim or (primeiro + timedelta(days=45))

    consulta = (
        db.query(Contrato)
        .options(selectinload(Contrato.planta), selectinload(Contrato.fornecedor))
        .filter(
            Contrato.deleted_at.is_(None),
            Contrato.fim.isnot(None),
            Contrato.fim >= primeiro,
            Contrato.fim <= ultimo,
        )
    )
    consulta = aplicar_filtro(consulta, Contrato, planta_id)

    return [
        ContratoNoCalendario(
            contrato_id=c.id,
            numero=c.numero or f"#{c.id}",
            tipo=getattr(c.tipo, "value", c.tipo),
            fornecedor=getattr(getattr(c, "fornecedor", None), "nome", None),
            planta_sigla=getattr(getattr(c, "planta", None), "sigla", None),
            fim=c.fim,
            dias_restantes=(c.fim - hoje).days,
            valor_mensal=float(c.valor_mensal) if c.valor_mensal is not None else None,
        )
        for c in consulta.order_by(Contrato.fim).all()
    ]



@router.get("/emprestimos")
def emprestimos(
    inicio: date | None = Query(default=None, description="Primeiro dia do período"),
    fim: date | None = Query(default=None, description="Último dia do período"),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa),
) -> dict:
    """Empréstimos que **atravessam** o período pedido.

    Um empréstimo de 01/10 a 20/10 aparece em todos os dias entre eles — por
    isso o filtro é por interseção de intervalo, não por data exata.

    Cada usuário vê apenas a **sua planta**; o administrador vê todas.
    """
    planta_id = exigir_planta_do_usuario(user, planta_id)
    hoje = date.today()
    primeiro = inicio or hoje.replace(day=1)
    ultimo = fim or (primeiro + timedelta(days=45))

    consulta = (
        db.query(Ativo)
        .options(selectinload(Ativo.planta), selectinload(Ativo.emprestado_para), selectinload(Ativo.localizacao))
        .filter(
            Ativo.deleted_at.is_(None),
            Ativo.status.in_([StatusAtivo.EMPRESTADO, StatusAtivo.RESERVADO]),
            Ativo.devolucao_prevista.isnot(None),
            # Intersecção: começou antes do fim E termina depois do início.
            Ativo.emprestado_em <= ultimo,
            Ativo.devolucao_prevista >= primeiro,
        )
    )
    consulta = aplicar_filtro(consulta, Ativo, planta_id)

    itens = []
    for a in consulta.order_by(Ativo.devolucao_prevista).all():
        prevista = a.devolucao_prevista
        itens.append(
            EmprestimoNoCalendario(
                ativo_id=a.id,
                patrimonio=a.patrimonio,
                modelo=a.modelo,
                marca=a.marca,
                planta_sigla=a.planta_sigla,
                numero_chamado=a.numero_chamado,
                emprestado_em=a.emprestado_em or prevista,
                devolucao_prevista=prevista,
                emprestado_para_nome=a.emprestado_para_nome,
                localizacao=a.localizacao.nome if a.localizacao else None,
                atrasado=prevista < hoje,
                dias_restantes=(prevista - hoje).days,
            )
        )

    # Totais para o topo da tela.
    atrasados = [i for i in itens if i.atrasado]
    vencendo = [i for i in itens if not i.atrasado and i.dias_restantes <= 7]

    return {
        "periodo": {"inicio": primeiro.isoformat(), "fim": ultimo.isoformat()},
        "total": len(itens),
        "atrasados": len(atrasados),
        "vencendo_em_7_dias": len(vencendo),
        "itens": [i.model_dump() for i in itens],
    }


@router.get("/resumo")
def resumo(
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa),
) -> dict:
    """Números do calendário: quantos emprestados, atrasados e devolvidos hoje."""
    planta_id = exigir_planta_do_usuario(user, planta_id)
    hoje = date.today()
    base = db.query(Ativo).filter(
        Ativo.deleted_at.is_(None),
        Ativo.status.in_([StatusAtivo.EMPRESTADO, StatusAtivo.RESERVADO]),
        Ativo.devolucao_prevista.isnot(None),
    )
    base = aplicar_filtro(base, Ativo, planta_id)

    emprestados = base.count()
    atrasados = base.filter(Ativo.devolucao_prevista < hoje).count()
    hoje_mesmo = base.filter(Ativo.devolucao_prevista == hoje).count()
    semana = base.filter(
        Ativo.devolucao_prevista >= hoje, Ativo.devolucao_prevista <= hoje + timedelta(days=7)
    ).count()

    # Chamados distintos: um mesmo ticket pode cobrir vários equipamentos.
    chamados = (
        aplicar_filtro(
            db.query(Ativo.numero_chamado).filter(
                Ativo.deleted_at.is_(None),
                Ativo.status.in_([StatusAtivo.EMPRESTADO, StatusAtivo.RESERVADO]),
                Ativo.numero_chamado.isnot(None),
            ),
            Ativo,
            planta_id,
        )
        .distinct()
        .count()
    )

    return {
        "emprestados": emprestados,
        "atrasados": atrasados,
        "devolvem_hoje": hoje_mesmo,
        "proximos_7_dias": semana,
        "chamados_abertos": chamados,
    }


@router.get("/busca")
def busca_por_chamado(
    chamado: str = Query(min_length=1),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa),
) -> list[dict]:
    """Localiza empréstimos pelo número de chamado (ou parte dele)."""
    planta_id = exigir_planta_do_usuario(user, planta_id)
    consulta = (
        db.query(Ativo)
        .options(selectinload(Ativo.planta))
        .filter(
            Ativo.deleted_at.is_(None),
            Ativo.status.in_([StatusAtivo.EMPRESTADO, StatusAtivo.RESERVADO]),
            or_(
                Ativo.numero_chamado.ilike(f"%{chamado}%"),
                Ativo.patrimonio.ilike(f"%{chamado}%"),
            ),
        )
    )
    consulta = aplicar_filtro(consulta, Ativo, planta_id)
    return [
        {
            "ativo_id": a.id,
            "patrimonio": a.patrimonio,
            "modelo": a.modelo,
            "numero_chamado": a.numero_chamado,
            "devolucao_prevista": a.devolucao_prevista.isoformat() if a.devolucao_prevista else None,
            "planta_sigla": a.planta_sigla,
        }
        for a in consulta.order_by(Ativo.devolucao_prevista).all()
    ]


_DIAS_SEMANA = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


def _nome_do_ativo(a: Ativo) -> str:
    return " ".join(x for x in (a.marca, a.modelo) if x) or (a.categoria.nome if a.categoria else None) or "Equipamento"


def _resumo_por_categoria(eventos: list[dict]) -> str:
    """'2 notebooks e 1 headset': o que volta no dia, sem listar um por um."""
    from collections import Counter

    from app.routers.inicio import plural_categoria

    contagem = Counter((e["categoria"] or "equipamento") for e in eventos).most_common()
    partes = [f"{n} {plural_categoria(nome, n)}" for nome, n in contagem]
    return partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " e " + partes[-1]


@router.get("/agenda")
def agenda(
    inicio: date | None = Query(default=None, description="Primeiro dia visível"),
    fim: date | None = Query(default=None, description="Último dia visível"),
    dominio: str | None = Query(default=None),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa),
) -> dict:
    """A agenda de empréstimos: devoluções previstas e reservas, dia a dia.

    ## A fonte é o empréstimo, não o ativo

    A reserva para depois (o equipamento ainda com outra pessoa) só existe na
    tabela de empréstimos: o ativo continua mostrando quem está com ele agora.
    Por isso a agenda lê os empréstimos. Um ativo marcado como emprestado à
    mão, sem empréstimo registrado, também entra: o prazo dele está no ativo.

    Além do período visível, devolve os painéis do lado, que não dependem do
    mês aberto: o que é para hoje, os atrasados e os próximos 7 dias.
    """
    from app.models.core import Departamento
    from app.models.emprestimo import Emprestimo, SituacaoEmprestimo
    from app.routers.emprestimos import _dia, _item_painel

    planta_id = exigir_planta_do_usuario(user, planta_id)
    hoje = date.today()
    primeiro = inicio or hoje.replace(day=1)
    ultimo = fim or (primeiro + timedelta(days=41))

    q = db.query(Emprestimo).filter(
        Emprestimo.deleted_at.is_(None),
        Emprestimo.situacao.in_((SituacaoEmprestimo.RESERVADO, SituacaoEmprestimo.RETIRADO)),
    )
    q = aplicar_filtro(q, Emprestimo, planta_id)
    if dominio:
        q = q.join(Ativo, Ativo.id == Emprestimo.ativo_id).filter(Ativo.dominio == dominio)
    abertos = [e for e in q.options(selectinload(Emprestimo.ativo).selectinload(Ativo.categoria),
                                    selectinload(Emprestimo.usuario)).all()
               if e.ativo is not None and e.ativo.deleted_at is None]
    deps = {d.id: d.nome for d in db.query(Departamento).filter(
        Departamento.id.in_({e.departamento_id for e in abertos if e.departamento_id}))}

    eventos: list[dict] = []
    for e in abertos:
        item = _item_painel(e, hoje)
        reserva = e.situacao == SituacaoEmprestimo.RESERVADO
        dia = (_dia(e.retirada_prevista) or _dia(e.reservado_em) or hoje) if reserva else _dia(e.devolucao_prevista)
        if dia is None:
            continue  # com alguém e sem prazo: não há dia para marcar
        eventos.append({**item, "tipo": "reserva" if reserva else "devolucao", "data": dia.isoformat(),
                        "nome": _nome_do_ativo(e.ativo), "departamento": deps.get(e.departamento_id),
                        "pode_cobrar": bool(e.usuario and e.usuario.email), "origem": "emprestimo"})

    # Emprestado à mão, sem empréstimo registrado.
    com_registro = {e.ativo_id for e in abertos}
    soltos = db.query(Ativo).options(selectinload(Ativo.categoria), selectinload(Ativo.emprestado_para),
                                     selectinload(Ativo.departamento)).filter(
        Ativo.deleted_at.is_(None), Ativo.status == StatusAtivo.EMPRESTADO, Ativo.devolucao_prevista.isnot(None))
    soltos = aplicar_filtro(soltos, Ativo, planta_id)
    if dominio:
        soltos = soltos.filter(Ativo.dominio == dominio)
    for a in soltos.all():
        if a.id in com_registro:
            continue
        atraso = max((hoje - a.devolucao_prevista).days, 0)
        eventos.append({
            "id": None, "ativo_id": a.id, "patrimonio": a.patrimonio, "modelo": _nome_do_ativo(a),
            "categoria": a.categoria.nome if a.categoria else None, "situacao": "retirado",
            "pessoa": a.emprestado_para_nome or "sem nome", "finalidade": None,
            "inicio": (a.emprestado_em or a.devolucao_prevista).isoformat(), "fim": a.devolucao_prevista.isoformat(),
            "devolucao_prevista": a.devolucao_prevista.isoformat(), "dias_atraso": atraso, "atrasado": atraso > 0,
            "tipo": "devolucao", "data": a.devolucao_prevista.isoformat(), "nome": _nome_do_ativo(a),
            "departamento": a.departamento.nome if a.departamento else None, "pode_cobrar": False, "origem": "ativo",
        })

    for ev in eventos:
        ev["categoria"] = (ev.get("categoria") or "").lower() or None
    eventos.sort(key=lambda ev: (ev["data"], ev["tipo"] != "devolucao", ev["patrimonio"] or ""))

    amanha = (hoje + timedelta(days=1)).isoformat()
    hoje_iso = hoje.isoformat()
    atrasados = sorted((ev for ev in eventos if ev["tipo"] == "devolucao" and ev["atrasado"]),
                       key=lambda ev: -ev["dias_atraso"])
    para_hoje = [ev for ev in eventos if ev["data"] == hoje_iso and not ev["atrasado"]]
    para_hoje += [ev for ev in eventos if ev["data"] == amanha and ev["tipo"] == "reserva"]

    # Próximos 7 dias: devoluções do mesmo dia viram uma linha só.
    proximos: list[dict] = []
    for n in range(1, 8):
        dia = hoje + timedelta(days=n)
        do_dia = [ev for ev in eventos if ev["data"] == dia.isoformat()]
        quando = f"{_DIAS_SEMANA[dia.weekday()]}, {dia.day}"
        devolucoes = [ev for ev in do_dia if ev["tipo"] == "devolucao"]
        if len(devolucoes) > 1:
            proximos.append({"data": dia.isoformat(), "tipo": "devolucao", "quantidade": len(devolucoes),
                             "titulo": f"{len(devolucoes)} devoluções {'no' if dia.weekday() >= 5 else 'na'} {quando}",
                             "detalhe": _resumo_por_categoria(devolucoes)})
        elif devolucoes:
            ev = devolucoes[0]
            proximos.append({"data": dia.isoformat(), "tipo": "devolucao", "quantidade": 1,
                             "titulo": f"{ev['patrimonio']} · {ev['nome']} volta",
                             "detalhe": " · ".join(filter(None, [quando, ev["pessoa"]]))})
        for ev in do_dia:
            if ev["tipo"] == "reserva":
                proximos.append({"data": dia.isoformat(), "tipo": "reserva", "quantidade": 1,
                                 "titulo": f"{ev['nome']} reservado",
                                 "detalhe": " · ".join(filter(None, [quando, ev["departamento"] or ev["pessoa"]]))})

    no_periodo = [ev for ev in eventos if primeiro.isoformat() <= ev["data"] <= ultimo.isoformat()]
    return {
        "periodo": {"inicio": primeiro.isoformat(), "fim": ultimo.isoformat(), "hoje": hoje_iso},
        "eventos": no_periodo,
        "hoje": para_hoje,
        "atrasados": atrasados,
        "proximos": proximos,
        "resumo": {
            "devolucoes": sum(1 for ev in no_periodo if ev["tipo"] == "devolucao"),
            "reservas": sum(1 for ev in no_periodo if ev["tipo"] == "reserva"),
            "atrasados": len(atrasados),
        },
    }
