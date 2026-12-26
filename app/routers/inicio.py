"""Tela Início: o resumo do inventário e o que pede ação agora.

Uma chamada só, para a tela não fazer seis pedidos ao abrir. Cada bloco
respeita o módulo que o usuário pode ver: quem não tem Empréstimos não recebe
"devolução atrasada", quem não tem Relatórios não vê os números do parque.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session, selectinload

from app.core.deps import get_current_user
from app.core.permissoes import eh_admin, pode_inventario, pode_modulo
from app.core.planta import aplicar_filtro, planta_ativa_obrigatoria
from app.database import get_db
from app.models.contagem import Contagem, StatusContagem
from app.models.core import (
    Ativo,
    Categoria,
    Departamento,
    LogAuditoria,
    Manutencao,
    Planta,
    Transferencia,
    Usuario,
)
from app.models.enums import Dominio, StatusAtivo, StatusManut
from app.services import linhas

router = APIRouter(prefix="/inicio", tags=["inicio"])

_USO = (StatusAtivo.EM_USO, StatusAtivo.EMPRESTADO)
_ESTOQUE = (StatusAtivo.ESTOQUE,)  # reservado já tem dono: não está disponível
DIAS_MANUTENCAO_LONGA = 15
# Ações que não dizem nada a quem abre o Início (leitura, coleta automática).
_RUIDO = {"scan", "qrcode", "coletar_snmp", "solicitar_acao_agente", "print", "lembrete_garantia"}


def _iso(valor: datetime | None) -> str | None:
    if valor is None:
        return None
    if valor.tzinfo is None:
        valor = valor.replace(tzinfo=timezone.utc)
    return valor.isoformat()


def plural_categoria(nome: str, n: int) -> str:
    """Plural simples em português para nomes de categoria: notebooks, monitores."""
    nome = (nome or "outros").strip().lower()
    if n == 1 or nome.endswith("s"):
        return nome
    if nome.endswith(("r", "z")):
        return nome + "es"
    if nome.endswith("m"):
        return nome[:-1] + "ns"
    if nome.endswith("l"):
        return nome[:-1] + "is"
    return nome + "s"


def _dias(desde: datetime | date, hoje: date) -> int:
    d = desde.date() if isinstance(desde, datetime) else desde
    return (hoje - d).days


def _taxa_30_dias(db: Session, base, agora: datetime) -> float | None:
    """Taxa de uso de 30 dias atrás, desfazendo as mudanças de status do período."""
    corte = agora - timedelta(days=30)
    # Só a janela de 30 dias (índice `entidade, created_at`), e do diff só o
    # campo usado. A primeira mudança de cada ativo diz como ele estava antes.
    logs = (
        db.query(LogAuditoria.entidade_id, LogAuditoria.acao, LogAuditoria.diff["de"].as_string())
        .filter(LogAuditoria.entidade == "ativo", LogAuditoria.created_at >= corte,
                LogAuditoria.acao.in_(("create", "status", "atribuir", "emprestimo", "devolucao")))
        .order_by(LogAuditoria.created_at, LogAuditoria.id)
        .all()
    )
    padrao = {"atribuir": StatusAtivo.ESTOQUE.value, "emprestimo": StatusAtivo.ESTOQUE.value,
              "devolucao": StatusAtivo.EMPRESTADO.value}
    antes: dict[int, str | None] = {}
    for ativo_id, acao, de in logs:
        if ativo_id is not None and ativo_id not in antes:
            # Cadastrado no período: ainda não existia.
            antes[ativo_id] = None if acao == "create" else de or padrao.get(acao)

    em_uso = {s.value for s in _USO}
    ja_existia = or_(Ativo.created_at.is_(None), Ativo.created_at <= corte)
    # O status de hoje de quem já existia, contado no banco...
    total = uso = 0
    for status, n in base.filter(ja_existia).with_entities(Ativo.status, func.count(Ativo.id)).group_by(Ativo.status):
        total += n
        uso += n if status.value in em_uso else 0
    # ...corrigido só para os ativos que mudaram desde então.
    ids = list(antes)
    for inicio in range(0, len(ids), 5000):
        mudaram = base.filter(Ativo.id.in_(ids[inicio:inicio + 5000])).with_entities(
            Ativo.id, Ativo.status, case((ja_existia, 1), else_=0))
        for ativo_id, status, contado in mudaram:
            if contado:
                total -= 1
                uso -= status.value in em_uso
            if antes[ativo_id] is not None:
                total += 1
                uso += antes[ativo_id] in em_uso
    return round(uso / total * 100, 1) if total else None


def _parque(db: Session, base, agora: datetime) -> dict:
    # Contagens feitas no banco: carregar o parque inteiro para contar aqui
    # deixava o Início lento e segurava as outras telas junto.
    por_status = Counter({s.value: n for s, n in base.with_entities(Ativo.status, func.count(Ativo.id)).group_by(Ativo.status)})
    total = sum(por_status.values())
    uso = sum(por_status[s.value] for s in _USO)
    estoque = sum(por_status[s.value] for s in _ESTOQUE)
    manutencao = por_status[StatusAtivo.MANUTENCAO.value]
    taxa = round(uso / total * 100, 1) if total else None
    antes = _taxa_30_dias(db, base, agora) if total else None

    qtd = func.count(Ativo.id)
    por_categoria = [(nome or "outros", n) for nome, n in
                     base.outerjoin(Categoria, Categoria.id == Ativo.categoria_id).filter(Ativo.status.in_(_ESTOQUE))
                     .with_entities(Categoria.nome, qtd).group_by(Categoria.nome).order_by(qtd.desc(), Categoria.nome)]
    partes = [f"{n} {plural_categoria(nome, n)}" for nome, n in por_categoria[:2]]
    resto = sum(n for _, n in por_categoria[2:])
    if resto:
        partes.append(f"{resto} {'outro' if resto == 1 else 'outros'}")

    hoje = agora.date()
    grupos: Counter[str] = Counter()
    for marca, modelo, n in (base.filter(Ativo.data_garantia.between(hoje, hoje + timedelta(days=30)))
                             .with_entities(Ativo.marca, Ativo.modelo, qtd).group_by(Ativo.marca, Ativo.modelo)
                             .order_by(Ativo.marca, Ativo.modelo)):
        grupos[" ".join(filter(None, [marca, modelo])) or "sem modelo"] += n
    vencendo = sum(grupos.values())
    maior = grupos.most_common(1)
    return {
        "total": total,
        "uso": uso,
        "estoque": estoque,
        "manutencao": manutencao,
        "outros": total - uso - estoque - manutencao,
        "taxa_uso": taxa,
        "taxa_delta": round(taxa - antes, 1) if taxa is not None and antes is not None else None,
        "estoque_resumo": " · ".join(partes),
        "garantias_30": vencendo,
        "garantias_pct": round(vencendo / total * 100) if total else 0,
        "garantias_grupo": {"nome": maior[0][0], "quantidade": maior[0][1]} if maior else None,
    }


def _atencao(db: Session, user: Usuario, base, dominio: Dominio, planta_id: int | None,
             parque: dict | None, agora: datetime) -> tuple[list[dict], list[str]]:
    """Os itens que pedem ação (com contagem) e os que estão em ordem."""
    hoje = agora.date()
    itens: list[dict] = []
    em_ordem: list[str] = []

    if pode_modulo(user, "emprestimos"):
        q = base.filter(Ativo.status == StatusAtivo.EMPRESTADO, Ativo.devolucao_prevista.isnot(None),
                        Ativo.devolucao_prevista < hoje)
        atrasados = q.with_entities(func.count(Ativo.id)).scalar() or 0
        if atrasados:
            a = q.order_by(Ativo.devolucao_prevista, Ativo.id).first()
            dias = _dias(a.devolucao_prevista, hoje)
            nome = (a.categoria.nome if a.categoria else None) or a.modelo or "Ativo"
            onde = (a.departamento.nome if a.departamento else None) or a.emprestado_para_nome
            itens.append({"tipo": "devolucao", "titulo": "Devolução atrasada" if atrasados == 1 else "Devoluções atrasadas",
                          "detalhe": " · ".join(filter(None, [f"{nome} {a.patrimonio or ''}".strip(), onde,
                                                              f"{dias} dia{'s' if dias != 1 else ''} de atraso"])),
                          "quantidade": atrasados, "acao": "Cobrar", "destino": "emprestimos", "tom": "erro"})
        else:
            em_ordem.append("nenhuma devolução atrasada")

    if pode_modulo(user, "movimentacoes"):
        q = (db.query(Transferencia).options(selectinload(Transferencia.planta_origem), selectinload(Transferencia.planta_destino))
             .join(Ativo, Ativo.id == Transferencia.ativo_id).filter(Ativo.dominio == dominio))
        if eh_admin(user):
            q = q.filter(Transferencia.status.in_(("aguardando_destino", "aguardando_admin")))
        else:
            q = q.filter(Transferencia.status == "aguardando_destino")
            if planta_id is not None:
                q = q.filter(Transferencia.planta_destino_id == planta_id)
        pendentes = q.order_by(Transferencia.created_at).all()
        if pendentes:
            t = pendentes[0]
            dias = _dias(t.created_at, hoje) if t.created_at else 0
            desde = "desde hoje" if dias <= 0 else "desde ontem" if dias == 1 else f"há {dias} dias"
            rota = " → ".join(p.nome if p else "?" for p in (t.planta_origem, t.planta_destino))
            itens.append({"tipo": "transferencia", "titulo": "Transferências aguardando aprovação" if len(pendentes) > 1
                          else "Transferência aguardando aprovação", "detalhe": f"{rota} · {desde}",
                          "quantidade": len(pendentes), "acao": "Aprovar", "destino": "movimentacoes", "tom": "info"})
        else:
            em_ordem.append("nenhuma transferência pendente")

    if parque is not None:
        if parque["garantias_30"]:
            grupo = parque["garantias_grupo"]
            itens.append({"tipo": "garantia", "titulo": "Garantias vencendo em 30 dias",
                          "detalhe": f"Maior grupo: {grupo['nome']} ({grupo['quantidade']})" if grupo else "",
                          "quantidade": parque["garantias_30"], "acao": "Revisar", "destino": "ativos",
                          "filtro": {"garantia": "30_dias"}, "tom": "aviso"})
        else:
            em_ordem.append("nenhuma garantia vencendo")

    if pode_modulo(user, "manutencoes"):
        limite = agora - timedelta(days=DIAS_MANUTENCAO_LONGA)
        longas, externas = (
            db.query(func.count(Manutencao.id), func.count(Manutencao.fornecedor_id))
            .filter(Manutencao.deleted_at.is_(None), Manutencao.status.in_((StatusManut.ABERTA, StatusManut.EM_ANDAMENTO)),
                    Manutencao.data_abertura < limite, Manutencao.ativo_id.in_(base.with_entities(Ativo.id))).one())
        if longas:
            itens.append({"tipo": "manutencao", "titulo": f"Ativos em manutenção há mais de {DIAS_MANUTENCAO_LONGA} dias",
                          "detalhe": f"{externas} com fornecedor externo" if externas else "todos com a equipe interna",
                          "quantidade": longas, "acao": "Abrir", "destino": "manutencoes", "tom": "aviso"})
        else:
            em_ordem.append("nenhuma manutenção parada")

    if pode_modulo(user, "produtos"):
        from app.routers.produtos import abaixo_do_minimo
        baixos, nomes = abaixo_do_minimo(db, user, dominio)
        if baixos:
            itens.append({"tipo": "consumivel", "titulo": "Consumíveis abaixo do mínimo",
                          "detalhe": f"Repor: {', '.join(nomes)}" + (f" e mais {baixos - 2}" if baixos > 2 else ""),
                          "quantidade": baixos, "acao": "Repor", "destino": "produtos", "tom": "aviso"})
        else:
            em_ordem.append("sem consumíveis abaixo do mínimo")

    if pode_modulo(user, "contagens"):
        q = aplicar_filtro(db.query(Contagem).filter(Contagem.deleted_at.is_(None),
                                                     Contagem.status == StatusContagem.FINALIZADA), Contagem, planta_id)
        para_aprovar = q.count()
        if para_aprovar:
            itens.append({"tipo": "conferencia", "titulo": "Contagens aguardando aprovação",
                          "detalhe": "a correção do cadastro só vale depois de aprovada",
                          "quantidade": para_aprovar, "acao": "Aprovar" if eh_admin(user) else "Abrir",
                          "destino": "contagens", "tom": "info"})
        else:
            em_ordem.append("nenhuma contagem pendente")
    return itens, em_ordem


_VERBOS = {
    "create": "cadastrou", "update": "atualizou", "status": "mudou o status de", "emprestimo": "emprestou",
    "devolucao": "recebeu a devolução de", "transferir": "transferiu", "anexo": "anexou um arquivo a",
    "enviar_termo_entrega": "enviou o termo de entrega de", "assinar_termo_entrega": "registrou a assinatura do termo de",
    "certificado_descarte": "emitiu o certificado de descarte de", "corrigir_local": "corrigiu o local de",
    "mudar_inventario": "levou para Smartphones o aparelho",
    "colocar_linha": "colocou linha no aparelho", "tirar_linha": "tirou a linha do aparelho",
    "excluir": "excluiu", "delete": "excluiu", "exercer_compra": "registrou a compra de",
}
_ROTULO_STATUS = {"estoque": "estoque", "reservado": "reservado", "em_uso": "em uso", "manutencao": "manutenção",
                  "descartado": "descartado", "emprestado": "emprestado"}


def _atividade(db: Session, user: Usuario, base, limite: int = 5) -> list[dict]:
    logs = (
        db.query(LogAuditoria)
        .filter(LogAuditoria.entidade == "ativo", LogAuditoria.usuario_id.isnot(None),
                LogAuditoria.acao.notin_(_RUIDO),
                # EXISTS correlacionado: o banco percorre os logs do mais novo
                # para o mais antigo e para no 5º. Com `IN (subconsulta)` ele
                # sondava os logs de cada um dos ativos visíveis (1,3 s).
                base.with_entities(Ativo.id).filter(Ativo.id == LogAuditoria.entidade_id).exists())
        .order_by(LogAuditoria.created_at.desc(), LogAuditoria.id.desc())
        .limit(limite)
        .all()
    )
    if not logs:
        return []
    ativos = {a.id: a for a in db.query(Ativo).options(selectinload(Ativo.planta), selectinload(Ativo.departamento))
              .filter(Ativo.id.in_({log.entidade_id for log in logs}))}
    ids_usuarios = {log.usuario_id for log in logs}
    for log in logs:
        if (log.diff or {}).get("usuario_id"):
            ids_usuarios.add(log.diff["usuario_id"])
    nomes = {u.id: u.nome for u in db.query(Usuario).filter(Usuario.id.in_(ids_usuarios))}
    saida = []
    for log in logs:
        a = ativos.get(log.entidade_id)
        if a is None:
            continue
        diff = log.diff or {}
        quem = "Você" if log.usuario_id == user.id else nomes.get(log.usuario_id, "Alguém")
        equipamento = a.patrimonio or a.numero_serie
        modelo = " ".join(filter(None, [a.marca, a.modelo]))
        if log.acao == "atribuir":
            para = nomes.get(diff.get("usuario_id"))
            frase = f"entregou {equipamento}" + (f" para {para}" if para else "")
            detalhe = modelo
        elif log.acao == "status" and diff.get("para"):
            frase = f"passou {equipamento} para {_ROTULO_STATUS.get(diff['para'], diff['para'])}"
            detalhe = modelo
        else:
            frase = f"{_VERBOS.get(log.acao, log.acao.replace('_', ' '))} {equipamento}"
            detalhe = None
            if log.acao == "create":
                frase += f" · {modelo}" if modelo else ""
                detalhe = " · ".join(filter(None, [a.planta.nome if a.planta else None,
                                                   a.departamento.nome if a.departamento else None]))
            else:
                detalhe = modelo
        saida.append({"quem": quem, "frase": frase, "detalhe": detalhe or None, "acao": log.acao,
                      "ativo_id": a.id, "quando": _iso(log.created_at)})
    return saida


@router.get("")
def inicio(
    dominio: Dominio = Query(default=Dominio.TI),
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Tudo o que a tela Início mostra, de uma vez."""
    if not pode_inventario(user, dominio.value):
        raise HTTPException(403, "Sem acesso a este inventário")
    agora = datetime.now(timezone.utc)
    base = aplicar_filtro(
        db.query(Ativo).filter(Ativo.deleted_at.is_(None), Ativo.dominio == dominio, Ativo.status != StatusAtivo.DESCARTADO),
        Ativo, planta_id)

    ve_numeros = pode_modulo(user, "ativos") or pode_modulo(user, "relatorios")
    parque = _parque(db, base, agora) if ve_numeros else None
    atencao, em_ordem = _atencao(db, user, base, dominio, planta_id, parque, agora)

    departamentos = []
    if ve_numeros:
        linhas = (base.outerjoin(Departamento, Departamento.id == Ativo.departamento_id)
                  .with_entities(Departamento.nome, func.count(Ativo.id))
                  .group_by(Departamento.nome).all())
        contagem: dict[str, int] = defaultdict(int)
        for nome, n in linhas:
            contagem[nome or "Sem departamento"] += n
        departamentos = [{"nome": n, "quantidade": q} for n, q in sorted(contagem.items(), key=lambda x: (x[0] == "Sem departamento", -x[1], x[0]))[:5]]

    planta = db.get(Planta, planta_id) if planta_id else None
    return {
        "planta": planta.nome if planta else None,
        "gerado_em": _iso(agora),
        "parque": parque,
        "atencao": atencao,
        "em_ordem": em_ordem,
        "departamentos": departamentos,
        "atividade": _atividade(db, user, base) if ve_numeros else [],
        "pode_auditoria": pode_modulo(user, "auditoria"),
    }


@router.get("/inventarios")
def inventarios(
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Os números de cada inventário que a pessoa pode abrir (tela de seleção).

    Três números por cartão, os que ajudam a decidir por onde começar. Quem
    não vê os módulos de origem recebe `None` naquele número, não um zero
    que pareceria "nada a fazer".
    """
    from app.models.impressora import EstadoMonitorImpressora
    from app.routers.monitor_impressoras import _paginas, _series_de_contador

    agora = datetime.now(timezone.utc)
    ve_numeros = pode_modulo(user, "ativos") or pode_modulo(user, "relatorios")
    saida = []
    for dominio in Dominio:
        if not pode_inventario(user, dominio.value):
            continue
        base = aplicar_filtro(
            db.query(Ativo).filter(Ativo.deleted_at.is_(None), Ativo.dominio == dominio,
                                   Ativo.status != StatusAtivo.DESCARTADO),
            Ativo, planta_id)
        total = base.with_entities(func.count(Ativo.id)).scalar() if ve_numeros else None
        atencao, _ = _atencao(db, user, base, dominio, planta_id, None, agora)
        alertas = sum(int(i.get("quantidade") or 0) for i in atencao)
        if dominio == Dominio.SMARTPHONE:
            uso = linhas.resumir(db, linhas.consulta(planta_id)) if ve_numeros else None
            numeros = [{"valor": total, "rotulo": "aparelhos"}, {"valor": uso and uso.total, "rotulo": "linhas"},
                       {"valor": uso and uso.sem_uso, "rotulo": "linhas sem uso"}]
        elif dominio != Dominio.IMPRESSORA:
            manutencao = (base.filter(Ativo.status == StatusAtivo.MANUTENCAO)
                          .with_entities(func.count(Ativo.id)).scalar()) if ve_numeros else None
            numeros = [{"valor": total, "rotulo": "ativos"},
                       {"valor": manutencao, "rotulo": "em manutenção"},
                       {"valor": alertas, "rotulo": "alertas" if alertas != 1 else "alerta"}]
        else:
            paginas = offline = None
            if pode_modulo(user, "monitor"):
                ids = [i for (i,) in base.with_entities(Ativo.id).all()]
                inicio_mes = datetime.now().astimezone().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                series = _series_de_contador(db, ids, inicio_mes)
                paginas = sum(_paginas(series.get(i, []), inicio_mes, agora) or 0 for i in ids)
                offline = (db.query(func.count(EstadoMonitorImpressora.ativo_id))
                           .filter(EstadoMonitorImpressora.ativo_id.in_(ids),
                                   EstadoMonitorImpressora.comunicacao.in_(("sem_resposta", "falha_na_consulta")))
                           .scalar()) if ids else 0
                numeros = [{"valor": total, "rotulo": "impressoras"},
                           {"valor": paginas, "rotulo": "páginas/mês"},
                           {"valor": offline, "rotulo": "offline"}]
            else:
                numeros = [{"valor": total, "rotulo": "impressoras"},
                           {"valor": alertas, "rotulo": "alertas" if alertas != 1 else "alerta"}]
        saida.append({"dominio": dominio.value, "numeros": numeros})
    planta = db.get(Planta, planta_id) if planta_id else None
    return {"planta": planta.nome if planta else None, "inventarios": saida}
