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
from app.core.permissoes import eh_admin, pode_inventario, pode_modulo, so_dados_basicos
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
from app.services import infraestrutura, linhas

router = APIRouter(prefix="/inicio", tags=["inicio"])

_USO = (StatusAtivo.EM_USO, StatusAtivo.EMPRESTADO)
_ESTOQUE = (StatusAtivo.ESTOQUE,)  # reservado já tem dono: não está disponível
DIAS_MANUTENCAO_LONGA = 15
_PESO = {"erro": 0, "aviso": 1, "info": 2}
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


def _parque(db: Session, base, agora: datetime, *, comparar: bool = True) -> dict:
    # Contagens feitas no banco: carregar o parque inteiro para contar aqui
    # deixava o Início lento e segurava as outras telas junto.
    por_status = Counter({s.value: n for s, n in base.with_entities(Ativo.status, func.count(Ativo.id)).group_by(Ativo.status)})
    total = sum(por_status.values())
    uso = sum(por_status[s.value] for s in _USO)
    estoque = sum(por_status[s.value] for s in _ESTOQUE)
    manutencao = por_status[StatusAtivo.MANUTENCAO.value]
    taxa = round(uso / total * 100, 1) if total else None
    antes = _taxa_30_dias(db, base, agora) if total and comparar else None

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
             parque: dict | None, agora: datetime, *, com_contagens: bool = True) -> tuple[list[dict], list[str]]:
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
                          "quantidade": atrasados, "acao": "Cobrar", "destino": "emprestimos", "tom": "erro",
                          "pessoa": None if a.departamento else a.emprestado_para_nome})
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

    if dominio == Dominio.SMARTPHONE and pode_modulo(user, "ativos") and not so_dados_basicos(user):
        uso = linhas.resumir(db, linhas.consulta(planta_id))
        if uso.sem_uso:
            custo = f"R$ {uso.custo_sem_uso:,.2f}/mês".translate(str.maketrans(",.", ".,")) if uso.custo_sem_uso else ""
            itens.append({"tipo": "linha", "titulo": "Linhas sem ninguém usando", "detalhe": custo,
                          "quantidade": uso.sem_uso, "acao": "Ver linhas", "destino": "linhas?situacao=sem_uso", "tom": "aviso"})
        elif uso.total:
            em_ordem.append("nenhuma linha sem uso")

    if dominio == Dominio.INFRA and pode_modulo(user, "ativos") and not so_dados_basicos(user):
        itens += infraestrutura.pendencias(db, planta_id)

    if dominio == Dominio.IMPRESSORA and pode_modulo(user, "monitor"):
        from app.models.impressora import EstadoMonitorImpressora
        fora = (db.query(func.count(EstadoMonitorImpressora.ativo_id))
                .filter(EstadoMonitorImpressora.ativo_id.in_(base.with_entities(Ativo.id)),
                        EstadoMonitorImpressora.comunicacao.in_(("sem_resposta", "falha_na_consulta"))).scalar()) or 0
        if fora:
            itens.append({"tipo": "impressora", "titulo": "Impressoras sem resposta na rede", "detalhe": "",
                          "quantidade": fora, "acao": "Ver monitor", "destino": "monitor", "tom": "erro"})

    if com_contagens and pode_modulo(user, "contagens"):
        # Sem inventário definido, a contagem vale para todos.
        para_aprovar = _contagens_para_aprovar(db, planta_id, or_(Contagem.dominio.is_(None), Contagem.dominio == dominio.value)).count()
        if para_aprovar:
            itens.append(_item_contagens(user, para_aprovar))
        else:
            em_ordem.append("nenhuma contagem pendente")
    return itens, em_ordem


def _contagens_para_aprovar(db: Session, planta_id: int | None, *filtros):
    return aplicar_filtro(db.query(Contagem).filter(
        Contagem.deleted_at.is_(None), Contagem.status == StatusContagem.FINALIZADA, *filtros), Contagem, planta_id)


def _item_contagens(user: Usuario, quantidade: int) -> dict:
    return {"tipo": "conferencia", "titulo": "Contagens aguardando aprovação",
            "detalhe": "a correção do cadastro só vale depois de aprovada", "quantidade": quantidade,
            "acao": "Aprovar" if eh_admin(user) else "Abrir", "destino": "contagens", "tom": "info"}


_VERBOS = {
    "create": "cadastrou", "update": "atualizou", "status": "mudou o status de", "emprestimo": "emprestou",
    "devolucao": "recebeu a devolução de", "transferir": "transferiu", "anexo": "anexou um arquivo a",
    "enviar_termo_entrega": "enviou o termo de entrega de", "assinar_termo_entrega": "registrou a assinatura do termo de",
    "certificado_descarte": "emitiu o certificado de descarte de", "corrigir_local": "corrigiu o local de",
    "mudar_inventario": "mudou de inventário o equipamento",
    "ver_senha_email": "viu a senha do e-mail de",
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


def _numeros(db: Session, user: Usuario, base, dominio: Dominio, planta_id: int | None, parque: dict, agora: datetime) -> list[dict]:
    """Os números do cartão de um inventário na tela inicial."""
    if dominio == Dominio.SMARTPHONE:
        numeros = [{"valor": parque["total"], "rotulo": "aparelhos"}]
        if pode_modulo(user, "ativos") and not so_dados_basicos(user):
            numeros.append({"valor": linhas.resumir(db, linhas.consulta(planta_id)).total, "rotulo": "linhas"})
        return numeros
    if dominio == Dominio.IMPRESSORA:
        from app.routers.monitor_impressoras import _paginas, _series_de_contador
        numeros = [{"valor": parque["total"], "rotulo": "impressoras"}]
        if pode_modulo(user, "monitor"):
            ids = [i for (i,) in base.with_entities(Ativo.id).all()]
            inicio_mes = datetime.now().astimezone().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            series = _series_de_contador(db, ids, inicio_mes)
            numeros.append({"valor": sum(_paginas(series.get(i, []), inicio_mes, agora) or 0 for i in ids), "rotulo": "páginas/mês"})
        return numeros
    return [{"valor": parque["total"], "rotulo": "equipamentos"}, {"valor": parque["uso"], "rotulo": "em uso"},
            {"valor": parque["estoque"], "rotulo": "em estoque"}]


def _gestao(db: Session, user: Usuario, planta_id: int | None, parques: dict[str, dict]) -> list[dict]:
    """Os totais da empresa. Cada linha só aparece para quem vê o módulo de onde ela sai."""
    from app.models.contrato import Contrato
    from app.models.enums import FormaAquisicao

    saida = []
    if pode_modulo(user, "financeiro"):
        valor = aplicar_filtro(db.query(func.coalesce(func.sum(Ativo.valor), 0)).filter(
            Ativo.deleted_at.is_(None), Ativo.status != StatusAtivo.DESCARTADO, Ativo.dominio.in_(tuple(parques)),
            or_(Ativo.forma_aquisicao.is_(None), Ativo.forma_aquisicao != FormaAquisicao.LOCADO)), Ativo, planta_id).scalar()
        saida.append({"rotulo": "Valor dos equipamentos", "valor": float(valor or 0), "tipo": "moeda", "destino": "financeiro"})
    if pode_modulo(user, "contratos"):
        hoje = date.today()
        abertos = (aplicar_filtro(db.query(Contrato).filter(
            Contrato.deleted_at.is_(None), or_(Contrato.fim.is_(None), Contrato.fim >= hoje)), Contrato, planta_id)
            .with_entities(Contrato.valor_mensal, Contrato.fim).all())
        if pode_modulo(user, "financeiro"):
            saida.append({"rotulo": "Contratos por mês", "valor": float(sum(c.valor_mensal or 0 for c in abertos)),
                          "tipo": "moeda", "destino": "contratos"})
        saida.append({"rotulo": "Contratos vencendo em 60 dias", "tipo": "numero", "destino": "contratos",
                      "valor": sum(1 for c in abertos if c.fim and (c.fim - hoje).days <= 60)})
    if Dominio.SMARTPHONE.value in parques and pode_modulo(user, "ativos") and not so_dados_basicos(user):
        saida.append({"rotulo": "Linhas de celular por mês", "valor": linhas.resumir(db, linhas.consulta(planta_id)).custo,
                      "tipo": "moeda", "destino": "linhas"})
    if parques and pode_modulo(user, "manutencoes"):
        saida.append({"rotulo": "Equipamentos em manutenção", "valor": sum(p["manutencao"] for p in parques.values()),
                      "tipo": "numero", "destino": "manutencoes"})
    return saida


@router.get("/quantidades")
def quantidades(
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict[str, int]:
    """Quantos equipamentos há em cada inventário, para os números do menu."""
    if not (pode_modulo(user, "ativos") or pode_modulo(user, "relatorios")):
        return {}
    por = dict(aplicar_filtro(db.query(Ativo.dominio, func.count(Ativo.id)).filter(
        Ativo.deleted_at.is_(None), Ativo.status != StatusAtivo.DESCARTADO), Ativo, planta_id).group_by(Ativo.dominio).all())
    return {d.value: por.get(d, 0) for d in Dominio if pode_inventario(user, d.value)}


@router.get("/geral")
def geral(
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """A tela inicial: todos os inventários da conta, o que pede ação neles e os totais.

    Quem não vê os módulos de origem não recebe o número, em vez de receber um
    zero que pareceria "nada a fazer".
    """
    agora = datetime.now(timezone.utc)
    ve_numeros = pode_modulo(user, "ativos") or pode_modulo(user, "relatorios")
    inventarios, atencao, parques = [], [], {}
    for dominio in Dominio:
        if not pode_inventario(user, dominio.value):
            continue
        base = aplicar_filtro(db.query(Ativo).filter(
            Ativo.deleted_at.is_(None), Ativo.dominio == dominio, Ativo.status != StatusAtivo.DESCARTADO), Ativo, planta_id)
        parque = _parque(db, base, agora, comparar=False) if ve_numeros else None
        itens, _ = _atencao(db, user, base, dominio, planta_id, parque, agora, com_contagens=False)
        itens = sorted(({**i, "dominio": dominio.value} for i in itens), key=lambda i: _PESO[i["tom"]])
        if parque is not None:
            parques[dominio.value] = parque
        inventarios.append({
            "dominio": dominio.value, "total": parque and parque["total"],
            "numeros": _numeros(db, user, base, dominio, planta_id, parque, agora) if parque else [],
            "alerta": {k: itens[0][k] for k in ("titulo", "quantidade", "tom")} if itens else None,
        })
        atencao += itens

    if pode_modulo(user, "desligamentos"):
        from app.routers.desligamentos import quantos
        if abertos := quantos(db, user, planta_id)["abertos"]:
            atencao.append({"tipo": "desligamento", "titulo": "Equipamentos para recolher", "detalhe": "quem está saindo da empresa",
                            "quantidade": abertos, "acao": "Conferir", "destino": "desligamentos", "tom": "erro", "dominio": None})
    if pode_modulo(user, "contagens"):
        por_inventario = (_contagens_para_aprovar(db, planta_id).with_entities(Contagem.dominio, func.count(Contagem.id))
                          .group_by(Contagem.dominio).all())
        atencao += [{**_item_contagens(user, n), "dominio": d} for d, n in por_inventario if d is None or pode_inventario(user, d)]

    planta = db.get(Planta, planta_id) if planta_id else None
    return {
        "planta": planta.nome if planta else None,
        "gerado_em": _iso(agora),
        "inventarios": inventarios,
        "atencao": sorted(atencao, key=lambda i: (_PESO[i["tom"]], i["dominio"] is not None)),
        "gestao": _gestao(db, user, planta_id, parques),
    }
