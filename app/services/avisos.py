"""Avisos de cada usuário: o que está acontecendo, guardado com lido/silenciado.

`atuais` descreve os fatos de agora, já no texto da tela. `sincronizar` grava
esses fatos em `avisos_usuario`: fato novo vira aviso não lido; fato que
continua só atualiza o texto; fato que piorou (o "volta amanhã" virou atraso)
volta a ficar não lido; fato que deixou de existir fica como resolvido, no
histórico.

O escopo é o do **usuário** (a planta dele, ou todas para quem acessa todas),
e não a planta escolhida no topo: trocar de planta no seletor não pode marcar
avisos como resolvidos.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session, selectinload

from app.core.inventarios import TODOS
from app.core.permissoes import (
    EDITAR,
    acessa_todas_as_plantas,
    eh_admin,
    planta_em_uso,
    pode_inventario,
    pode_modulo,
    pode_nivel,
    so_dados_basicos,
)
from app.core.planta import aplicar_filtro
from app.models.aviso import AvisoUsuario
from app.models.core import Ativo, Usuario
from app.models.enums import StatusAtivo

log = logging.getLogger("app")

DIAS_RETENCAO = 90
DIAS_DEVOLUCAO = 3
MINUTOS_SEM_RESPOSTA = 30
DIAS_CONTAGEM_APROVADA = 7
DIAS_LINHA_PARADA = 30
DIAS_DESLIGAMENTO_CONCLUIDO = 7
MAXIMO_DE_VIGIAS = 10
ORDEM_NIVEL = {"info": 0, "aviso": 1, "urgente": 2, "erro": 3}

# Rótulo do filtro "Tipo" e ícone de cada tipo de aviso.
TIPOS: dict[str, tuple[str, str]] = {
    "emprestimo": ("Empréstimos", "loan"),
    "transferencia": ("Transferências", "transferir"),
    "contrato": ("Contratos", "contract"),
    "impressora": ("Impressoras", "print"),
    "suprimento": ("Suprimentos", "estoque"),
    "contagem": ("Contagens", "contagens"),
    "agente": ("Agente", "ativos"),
    "funcionario": ("Funcionários", "user"),
    "desligamento": ("Desligamentos", "porta"),
    "linha": ("Linhas", "chip"),
    "infra": ("Infraestrutura", "server"),
    "bloco": ("Tela inicial", "home"),
}


def agora() -> datetime:
    return datetime.now(timezone.utc)


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _escopo(user: Usuario) -> int | None:
    return None if acessa_todas_as_plantas(user) else planta_em_uso(user)


def _tempo(delta: timedelta) -> str:
    minutos = int(delta.total_seconds() // 60)
    if minutos < 60:
        return f"{max(minutos, 1)} min"
    horas = minutos // 60
    if horas < 48:
        return f"{horas} hora{'s' if horas > 1 else ''}"
    return f"{horas // 24} dias"


def _equipamento(a: Ativo) -> str:
    return " ".join(x for x in (a.marca, a.modelo) if x) or getattr(a.categoria, "nome", None) or "Equipamento"


# ---------------------------------------------------------------------------
# Fontes
# ---------------------------------------------------------------------------
def _emprestimos(db: Session, user: Usuario, escopo: int | None) -> list[dict]:
    if not pode_modulo(user, "emprestimos") and not pode_modulo(user, "ativos"):
        return []
    hoje = date.today()
    q = (db.query(Ativo).options(selectinload(Ativo.emprestado_para), selectinload(Ativo.categoria))
         .filter(Ativo.deleted_at.is_(None), Ativo.status == StatusAtivo.EMPRESTADO,
                 Ativo.devolucao_prevista.isnot(None),
                 Ativo.devolucao_prevista <= hoje + timedelta(days=DIAS_DEVOLUCAO)))
    saida = []
    for a in aplicar_filtro(q, Ativo, escopo).all():
        dias = (a.devolucao_prevista - hoje).days
        com = f" com {a.emprestado_para_nome}" if a.emprestado_para_nome else ""
        pat = a.patrimonio or a.numero_serie
        if dias < 0:
            titulo, nivel = f"{pat} deveria ter voltado", "erro"
            detalhe = f"{_equipamento(a)}{com} · {abs(dias)} dia{'s' if dias < -1 else ''} de atraso"
        elif dias == 0:
            titulo, nivel = f"{pat} volta hoje", "urgente"
            detalhe = f"{_equipamento(a)}{com}"
        else:
            titulo, nivel = f"{pat} volta {'amanhã' if dias == 1 else f'em {dias} dias'}", "info"
            detalhe = f"{_equipamento(a)}{com}"
        saida.append({"chave": f"emprestimo:{a.id}:{a.devolucao_prevista.isoformat()}", "tipo": "emprestimo",
                      "nivel": nivel, "titulo": titulo, "detalhe": detalhe, "rota": f"#/ativos?id={a.id}",
                      "acao": "Ver empréstimo", "pede_acao": dias <= 0})
    return saida


def _transferencias(db: Session, user: Usuario) -> list[dict]:
    if not pode_modulo(user, "movimentacoes"):
        return []
    from app.models.core import Transferencia

    base = db.query(Transferencia).options(selectinload(Transferencia.ativo), selectinload(Transferencia.planta_origem),
                                           selectinload(Transferencia.planta_destino))
    if eh_admin(user):
        pendentes = base.filter(Transferencia.status.in_(("aguardando_admin", "aguardando_destino"))).all()
    elif pode_nivel(user, "movimentacoes", EDITAR):
        q = base.filter(Transferencia.status == "aguardando_destino")
        if planta_em_uso(user) is not None:
            q = q.filter(Transferencia.planta_destino_id == planta_em_uso(user))
        pendentes = q.all()
    else:
        return []
    saida = []
    for t in pendentes:
        a = t.ativo
        origem = t.planta_origem.nome if t.planta_origem else "?"
        quando = _utc(t.created_at)
        dias = (agora() - quando).days if quando else 0
        saiu = "hoje" if dias == 0 else "ontem" if dias == 1 else f"há {dias} dias"
        if t.status == "aguardando_admin":
            titulo, acao = "Transferência esperando sua aprovação", "Aprovar transferência"
        else:
            titulo, acao = "Transferência chegando para você conferir", "Ver transferência"
        saida.append({"chave": f"transferencia:{t.id}:{t.status}", "tipo": "transferencia", "nivel": "urgente",
                      "titulo": titulo,
                      "detalhe": f"{a.patrimonio if a else '?'} · {_equipamento(a) if a else ''} · saiu de {origem} {saiu}",
                      "rota": "#/movimentacoes" + (f"?inventario={a.dominio.value}" if a else ""), "acao": acao, "pede_acao": True, "momento": quando})
    return saida


def _contratos(db: Session, user: Usuario, escopo: int | None) -> list[dict]:
    if not pode_modulo(user, "contratos"):
        return []
    from app.models.contrato import Contrato

    hoje = date.today()
    q = db.query(Contrato).filter(Contrato.deleted_at.is_(None), Contrato.fim.isnot(None),
                                  Contrato.fim >= hoje - timedelta(days=30), Contrato.fim <= hoje + timedelta(days=60))
    saida = []
    financeiro = pode_modulo(user, "financeiro")
    contratos = aplicar_filtro(q, Contrato, escopo).all()
    # Uma contagem agrupada, em vez de uma consulta por contrato.
    por_contrato = dict(
        db.query(Ativo.contrato_id, func.count(Ativo.id))
        .filter(Ativo.contrato_id.in_([c.id for c in contratos]), Ativo.deleted_at.is_(None))
        .group_by(Ativo.contrato_id).execution_options(**TODOS).all()
    ) if contratos else {}
    for c in contratos:
        dias = (c.fim - hoje).days
        tipo = {"locacao": "locação", "comodato": "comodato"}.get(getattr(c.tipo, "value", c.tipo), str(getattr(c.tipo, "value", c.tipo) or ""))
        if dias < 0:
            titulo, nivel = f"Contrato de {tipo} venceu há {abs(dias)} dia{'s' if dias < -1 else ''}", "erro"
        elif dias == 0:
            titulo, nivel = f"Contrato de {tipo} vence hoje", "erro"
        else:
            titulo, nivel = f"Contrato de {tipo} vence em {dias} dia{'s' if dias > 1 else ''}", "urgente" if dias <= 30 else "info"
        n = por_contrato.get(c.id, 0)
        partes = [getattr(c.fornecedor, "nome", None) or c.numero, f"{n} equipamento{'s' if n != 1 else ''}"]
        if financeiro and c.valor_mensal:
            partes.append(f"R$ {float(c.valor_mensal):,.0f}/mês".replace(",", "."))
        saida.append({"chave": f"contrato:{c.id}:{c.fim.isoformat()}", "tipo": "contrato", "nivel": nivel, "titulo": titulo,
                      "detalhe": " · ".join(partes), "rota": f"#/contratos/{c.id}", "acao": "Ver contrato",
                      "pede_acao": dias <= 30})
    return saida


def _impressoras(db: Session, user: Usuario, escopo: int | None) -> list[dict]:
    if not (pode_modulo(user, "monitor") and pode_inventario(user, "impressora")):
        return []
    from app.models.impressora import EstadoMonitorImpressora, SuprimentoImpressora

    saida = []
    limite = agora() - timedelta(minutes=MINUTOS_SEM_RESPOSTA)
    q = (db.query(Ativo, EstadoMonitorImpressora)
         .join(EstadoMonitorImpressora, EstadoMonitorImpressora.ativo_id == Ativo.id)
         .options(selectinload(Ativo.planta), selectinload(Ativo.localizacao))
         .filter(Ativo.deleted_at.is_(None), EstadoMonitorImpressora.sucesso_em.isnot(None),
                 EstadoMonitorImpressora.comunicacao.notin_(("online", "aguardando"))))
    for a, estado in aplicar_filtro(q, Ativo, escopo).all():
        sucesso = _utc(estado.sucesso_em)
        if sucesso > limite:
            continue
        onde = [x for x in (getattr(a.planta, "nome", None), getattr(a.localizacao, "nome", None)) if x]
        saida.append({"chave": f"impressora:{a.id}:{sucesso.isoformat()}", "tipo": "impressora", "nivel": "erro",
                      "titulo": f"{a.patrimonio or a.numero_serie} sem resposta há {_tempo(agora() - sucesso)}",
                      "detalhe": " · ".join([_equipamento(a), *onde]), "rota": f"#/monitor?impressora={a.id}",
                      "acao": "Abrir impressora", "pede_acao": True,
                      "momento": sucesso + timedelta(minutes=MINUTOS_SEM_RESPOSTA)})

    q = (db.query(SuprimentoImpressora).join(Ativo, Ativo.id == SuprimentoImpressora.ativo_id)
         .options(selectinload(SuprimentoImpressora.ativo))
         .filter(SuprimentoImpressora.deleted_at.is_(None), Ativo.deleted_at.is_(None),
                 SuprimentoImpressora.estoque_minimo > 0,
                 SuprimentoImpressora.estoque_atual <= SuprimentoImpressora.estoque_minimo))
    for s in aplicar_filtro(q, Ativo, escopo).all():
        nome = s.modelo or str(getattr(s.tipo, "value", s.tipo) or "Suprimento").capitalize()
        saida.append({"chave": f"suprimento:{s.id}", "tipo": "suprimento", "nivel": "aviso",
                      "titulo": f"{nome} abaixo do mínimo",
                      "detalhe": f"restam {s.estoque_atual} · mínimo {s.estoque_minimo} · {s.ativo.patrimonio}",
                      "rota": f"#/monitor?impressora={s.ativo_id}", "acao": "Ver impressora", "pede_acao": True})
    return saida


def _contagens(db: Session, user: Usuario, escopo: int | None) -> list[dict]:
    if not pode_modulo(user, "contagens"):
        return []
    from app.models.contagem import Contagem, ContagemItem, ResultadoItem, StatusContagem

    desde = agora() - timedelta(days=DIAS_CONTAGEM_APROVADA)
    q = db.query(Contagem).filter(Contagem.deleted_at.is_(None), (
        (Contagem.status == StatusContagem.FINALIZADA)
        | ((Contagem.status == StatusContagem.APROVADA) & (Contagem.aprovada_em >= desde))))
    saida = []
    for c in aplicar_filtro(q, Contagem, escopo).all():
        # "Conferência Conferência · Sala 2" não: muita contagem já se chama assim.
        nome = c.nome if c.nome.lower().startswith(("conferência", "conferencia", "contagem")) else f"Contagem {c.nome}"
        lidos = dict(db.query(ContagemItem.resultado, func.count(ContagemItem.id))
                     .filter(ContagemItem.contagem_id == c.id).group_by(ContagemItem.resultado).all())
        conformes = lidos.get(ResultadoItem.CONFORME, 0)
        fora = lidos.get(ResultadoItem.NAO_CADASTRADO, 0)
        rota = "#/contagens" + (f"?inventario={c.dominio}" if c.dominio else "")
        if c.status == StatusContagem.FINALIZADA:
            saida.append({"chave": f"contagem:{c.id}:finalizada", "tipo": "contagem", "nivel": "aviso",
                          "titulo": f"{nome} aguarda decisão",
                          "detalhe": f"{conformes} conferido{'s' if conformes != 1 else ''}"
                                     + (f" · {fora} fora do cadastro" if fora else ""),
                          "rota": rota, "acao": "Revisar", "pede_acao": True,
                          "momento": _utc(c.finalizada_em)})
        else:
            div = (c.baixados or 0) + fora
            saida.append({"chave": f"contagem:{c.id}:aprovada", "tipo": "contagem", "nivel": "info",
                          "titulo": f"{nome} aprovada",
                          "detalhe": f"{conformes} conferido{'s' if conformes != 1 else ''} · "
                                     + ("nenhuma divergência" if not div else f"{div} divergência{'s' if div > 1 else ''}"),
                          "rota": rota, "acao": None, "pede_acao": False, "momento": _utc(c.aprovada_em)})
    return saida


def _agente(db: Session, user: Usuario) -> list[dict]:
    """Máquinas esperando a TI: fila de aprovação e suspensas pelo AD.

    Um aviso por situação, não por máquina: um laboratório de 40 PCs
    recém-formatados não pode virar 40 linhas no sino. A chave carrega o
    maior id da fila, então uma máquina nova reabre o aviso como não lido.
    """

    if not eh_admin(user):
        return []
    from app.models.agente import DispositivoAgente, EquipamentoPendente

    saida = []
    fila = db.execute(select(DispositivoAgente.id, DispositivoAgente.hostname, DispositivoAgente.motivos)
                      .where(DispositivoAgente.estado == "pendente").order_by(DispositivoAgente.id)).all()
    antigos = db.execute(select(EquipamentoPendente.id, EquipamentoPendente.hostname)
                         .where(EquipamentoPendente.resolvido_em.is_(None), EquipamentoPendente.deleted_at.is_(None))
                         .order_by(EquipamentoPendente.id)).all()
    total = len(fila) + len(antigos)
    if total:
        nomes = [h for _, h, *_ in [*fila, *antigos] if h][:3]
        conflitos = sum(1 for *_, m in fila if "serial_duplicado" in (m or "").split(","))
        resto = total - len(nomes)
        detalhe = ", ".join(nomes) + (f" e mais {resto}" if resto > 0 else "")
        if conflitos:
            detalhe += f" · {conflitos} com serial duplicado"
        maior = max([i for i, *_ in fila] + [0])
        maior_antigo = max([i for i, _ in antigos] + [0])
        saida.append({"chave": f"agente:fila:{maior}:{maior_antigo}", "tipo": "agente",
                      "nivel": "erro" if conflitos else "aviso",
                      "titulo": f"{total} máquina{'s' if total > 1 else ''} aguardando aprovação",
                      "detalhe": detalhe or "Abra a fila do agente para decidir.",
                      "rota": "#/admin?aba=agente", "acao": "Abrir fila", "pede_acao": True})
    suspensos = db.execute(select(DispositivoAgente.id, DispositivoAgente.hostname).where(
        DispositivoAgente.estado == "suspenso", DispositivoAgente.motivo_estado == "ad_desativado")
        .order_by(DispositivoAgente.id)).all()
    if suspensos:
        n = len(suspensos)
        nomes = ", ".join(h for _, h in suspensos[:3] if h) + (f" e mais {n - 3}" if n > 3 else "")
        saida.append({"chave": f"agente:suspensos:{max(i for i, _ in suspensos)}", "tipo": "agente", "nivel": "info",
                      "titulo": f"{n} máquina{'s' if n > 1 else ''} suspensa{'s' if n > 1 else ''} — desativada{'s' if n > 1 else ''} no AD",
                      "detalhe": nomes, "rota": "#/admin?aba=agente&ver=dispositivos", "acao": "Ver máquinas",
                      "pede_acao": False})
    return saida


def _backup(user: Usuario) -> list[dict]:
    """Backup automático que falhou ou ficou para trás. Só para administradores.

    A chave carrega a data da falha (ou do último sucesso): uma falha nova
    reabre o aviso como não lido; resolvida, ele some sozinho.
    """

    if not eh_admin(user):
        return []
    from app.services import backup_agendamento

    try:
        sit = backup_agendamento.situacao()
    except Exception:  # noqa: BLE001 — pasta inacessível não derruba o sino
        return []
    if not sit["config"]["ativo"]:
        return []
    if sit.get("ultima_falha"):
        return [{"chave": f"backup:falha:{sit['ultima_falha']}", "tipo": "backup", "nivel": "erro",
                 "titulo": "O backup automático falhou",
                 "detalhe": (sit.get("falha_mensagem") or "Abra a tela de backups para ver o motivo.")[:200],
                 "rota": "#/admin?aba=backups", "acao": "Ver backups", "pede_acao": True}]
    if sit.get("atrasado"):
        return [{"chave": f"backup:atrasado:{sit.get('ultimo_sucesso')}", "tipo": "backup", "nivel": "aviso",
                 "titulo": "Backup automático atrasado",
                 "detalhe": "Nenhum backup terminou no último horário agendado.",
                 "rota": "#/admin?aba=backups", "acao": "Ver backups", "pede_acao": True}]
    return []


def _funcionarios(db: Session, user: Usuario, escopo: int | None) -> list[dict]:
    """Quem saiu e ainda tem equipamento no nome; e a leitura do AD que não deu certo."""
    from app.models.funcionario import Funcionario, OuFuncionarios, SincronizacaoFuncionarios
    from app.services import desligamentos, funcionarios_ad

    if db.scalar(select(Funcionario.id).limit(1)) is None and not eh_admin(user):
        return []
    admin, saida = eh_admin(user), []
    if admin or pode_nivel(user, "ativos", EDITAR):
        pendentes = desligamentos.sem_pedido(db, escopo, desligamentos.dominios_da_conta(user))
        if pendentes:
            # Um aviso só; quem sair depois muda a chave e volta como não lido.
            ultima = max(funcionarios_ad.utc(f.situacao_em) for f, _ in pendentes)
            n, (pessoa, itens) = len(pendentes), pendentes[0]
            nomes = ", ".join(f.nome for f, _ in pendentes[:3]) + (f" e mais {n - 3}" if n > 3 else "")
            confere = pode_nivel(user, "desligamentos", EDITAR)
            rota = "#/desligamentos" if confere else f"#/ativos?id={itens[0][0]}"
            saida.append({
                "chave": f"funcionario:pendente:{int(ultima.timestamp())}", "tipo": "funcionario", "nivel": "urgente",
                "titulo": f"Falta recolher o equipamento de {pessoa.nome if n == 1 else f'{n} pessoas'}",
                "detalhe": (", ".join(p for _, p in itens[:4]) if n == 1 else nomes)[:200],
                "rota": rota, "acao": "Ver desligamentos" if confere else "Ver equipamento", "pede_acao": True})
    if not admin:
        return saida
    ous = list(db.scalars(select(OuFuncionarios).order_by(OuFuncionarios.id)))
    if not ous:
        return saida
    rota = "#/admin?aba=funcionarios&ver=sincronizacao"
    est = db.get(SincronizacaoFuncionarios, 1)
    if est is not None and est.erro:
        saida.append({"chave": "funcionario:erro", "tipo": "funcionario", "nivel": "erro",
                      "titulo": "A sincronização dos funcionários falhou", "detalhe": est.erro[:200],
                      "rota": rota, "acao": "Ver sincronização", "pede_acao": True})
    for ou in ous:
        if ou.situacao in (*funcionarios_ad.RETIDAS, "erro"):
            saida.append({"chave": f"funcionario:ou:{ou.id}", "tipo": "funcionario", "nivel": "aviso",
                          "titulo": "Confira uma OU do AD: nada foi mudado nela", "detalhe": ou.caminho[:200],
                          "rota": rota, "acao": "Ver sincronização", "pede_acao": True})
    return saida


def _desligamentos(db: Session, user: Usuario, escopo: int | None) -> list[dict]:
    """Para a TI, o que recolher; para quem pediu, o que faltou e o que terminou."""
    from app.models.desligamento import Desligamento
    from app.services import comprovante_devolucao, desligamentos

    saida = []
    base = (select(Desligamento).options(selectinload(Desligamento.itens), selectinload(Desligamento.aberto_por))
            .order_by(Desligamento.id).execution_options(**TODOS))
    if pode_nivel(user, "desligamentos", EDITAR):
        q = base.where(Desligamento.status == "aberto", Desligamento.pedido_do_rh.is_(True))
        for p in db.scalars(q if escopo is None else q.where(Desligamento.planta_id == escopo)):
            falta = _utc(p.saida_em) - agora()
            n = len(desligamentos.a_recolher(p))
            coisas = f"{n} equipamento{'s' if n != 1 else ''}"
            if not n:
                titulo, nivel = "Desligamento sem nada a recolher: falta concluir", "aviso"
            elif falta < timedelta(0):
                titulo, nivel = f"Devolução atrasada: falta recolher {coisas}", "erro"
            else:
                titulo, nivel = f"Desligamento: recolher {coisas}", "urgente" if falta <= timedelta(days=1) else "aviso"
            # A data faz parte da chave: remarcou, o aviso volta como não lido.
            saida.append({"chave": f"desligamento:{p.id}:{int(_utc(p.saida_em).timestamp())}", "tipo": "desligamento",
                          "nivel": nivel, "titulo": titulo,
                          "detalhe": f"{p.nome} · saída {comprovante_devolucao.quando(p.saida_em)}"[:200],
                          "rota": f"#/desligamentos/{p.id}", "acao": "Conferir", "pede_acao": True})
    if not pode_modulo(user, "rh"):
        return saida
    desde = agora() - timedelta(days=DIAS_DESLIGAMENTO_CONCLUIDO)
    q = base.where(Desligamento.aberto_por_id == user.id, Desligamento.pedido_do_rh.is_(True), (
        (Desligamento.status == "aberto") | ((Desligamento.status == "concluido") & (Desligamento.encerrado_em >= desde))))
    for p in db.scalars(q if escopo is None else q.where(Desligamento.planta_id == escopo)):
        faltando = [i.patrimonio or i.nome for i in p.itens if i.situacao == "faltando"]
        if p.status == "aberto" and not faltando:
            continue
        fim = p.status == "concluido"
        saida.append({
            "chave": f"desligamento:rh:{p.id}:{'fim' if fim else 'falta'}", "tipo": "desligamento",
            "nivel": "aviso" if faltando else "info",
            "titulo": "Devolução encerrada com pendência" if fim and faltando else "Devolução concluída" if fim
                      else "Ainda falta devolver equipamento",
            "detalhe": " · ".join([p.nome, *faltando[:4]])[:200], "rota": f"#/rh/{p.id}", "acao": "Ver solicitação",
            "pede_acao": not fim, "momento": _utc(p.encerrado_em) if fim else None})
    return saida


def _linhas(db: Session, user: Usuario, escopo: int | None) -> list[dict]:
    """Linha paga que ninguém usa há um mês: ou volta a ser usada, ou é cancelada na operadora."""
    if not pode_nivel(user, "ativos", EDITAR) or not pode_inventario(user, "smartphone") or so_dados_basicos(user):
        return []
    from app.models.smartphone import LinhaMovel
    from app.services import donos, linhas

    corte = agora().date() - timedelta(days=DIAS_LINHA_PARADA)
    # Valor zero é linha sem custo; sem valor é só um cadastro incompleto.
    q = linhas.consulta(escopo).where(~linhas.EM_USO | Ativo.id.is_(None), func.coalesce(LinhaMovel.valor_mensal, 1) > 0,
                                      func.coalesce(LinhaMovel.desde, corte) <= corte)
    pares = db.execute(q.order_by(LinhaMovel.numero).execution_options(**TODOS)).all()
    if not pares:
        return []
    # O aparelho que voltou há pouco conta a partir da devolução.
    posses = donos.posses(db, [a.id for _, a in pares if a is not None], termos=False)
    paradas = []
    for linha, ativo in pares:
        volta = max((_utc(p.ate).date() for p in posses.get(ativo.id, []) if p.ate), default=None) if ativo is not None else None
        desde = max(filter(None, (linha.desde, volta)), default=corte)
        if desde <= corte:
            paradas.append((desde, linha))
    if not paradas:
        return []
    n = len(paradas)
    custo = float(sum(linha.valor_mensal or 0 for _, linha in paradas))
    numeros = ", ".join(linhas.fmt_numero(linha.numero) for _, linha in paradas[:3]) + (f" e mais {n - 3}" if n > 3 else "")
    partes = [f"R$ {custo:,.2f}/mês".translate(str.maketrans(",.", ".,"))] if custo else []
    # A linha que passar do prazo depois muda a chave e o aviso volta como não lido.
    return [{"chave": f"linha:parada:{max(d for d, _ in paradas).isoformat()}", "tipo": "linha", "nivel": "aviso",
             "titulo": f"{n} linhas pagas sem ninguém usando" if n > 1 else "1 linha paga sem ninguém usando",
             "detalhe": " · ".join([*partes, numeros])[:200], "rota": "#/linhas?situacao=sem_uso", "acao": "Ver linhas", "pede_acao": True}]


def _infra(db: Session, user: Usuario, escopo: int | None) -> list[dict]:
    """Bateria de nobreak, licença de firewall e suporte que venceram ou vencem logo."""
    if not pode_nivel(user, "ativos", EDITAR) or not pode_inventario(user, "infra") or so_dados_basicos(user):
        return []
    from app.services import infraestrutura as infra

    nomes = {"bateria": "Bateria do", "licenca": "Licença do", "suporte": "Suporte do"}
    saida = []
    for a in infra.da_planta(db, escopo):
        for p in infra.prazos(a):
            quando = "venceu" if p["dias"] < 0 else "vence hoje" if p["dias"] == 0 else f"vence em {p['dias']} dia{'s' if p['dias'] > 1 else ''}"
            # A troca muda a data, e com ela a chave: o próximo prazo é um aviso novo.
            saida.append({"chave": f"infra:{p['qual']}:{a.id}:{p['ate'].isoformat()}{':v' if p['dias'] < 0 else ''}", "tipo": "infra",
                          "nivel": "erro" if p["dias"] < 0 else "aviso", "titulo": f"{nomes[p['qual']]} {infra.codigo_de(a)} {quando}",
                          "detalhe": infra.nome_de(a)[:200], "rota": f"#/ativos?id={a.id}", "acao": "Abrir a ficha", "pede_acao": True})
    return saida


def _blocos(db: Session, user: Usuario, escopo: int | None) -> list[dict]:
    """O que vem da tela inicial da própria pessoa: números que passaram do limite e blocos que um colega enviou."""
    if not user.tela_inicial:
        return []
    from app.routers.tela_inicial import Bloco, _ler
    from app.services import montador

    lido, saida = _ler(user.tela_inicial), []
    vigiados = [(tela["id"], Bloco.model_validate(b)) for tela in lido["telas"] for b in tela["blocos"] or [] if b["opcoes"].get("avisar") and b["opcoes"].get("montagem") and b["opcoes"].get("formato") in ("numero", "medidor")]
    for tela, b in vigiados[:MAXIMO_DE_VIGIAS]:
        m, inventario = b.opcoes.montagem, b.opcoes.inventario
        if inventario and not pode_inventario(user, inventario.value):
            continue
        try:
            with db.begin_nested():
                total = montador.montar(db, user, escopo, m, "numero", inventario.value if inventario else None).get("total")
        except Exception:  # noqa: BLE001 — um bloco com defeito não derruba o sino
            log.exception("O aviso de um bloco da tela inicial falhou")
            continue
        limite, nivel = montador.limite_passado(m, total)
        if limite is None:
            continue
        saida.append({"chave": f"bloco:{b.id}", "tipo": "bloco", "nivel": nivel, "titulo": b.nome or montador.ASSUNTOS[m.assunto].rotulo,
                      "detalhe": f"Está em {montador.por_extenso(m, total)}. O limite é {montador.por_extenso(m, limite)}.",
                      "rota": f"#/home?tela={tela}", "acao": "Ver na tela inicial", "pede_acao": False})
    if lido["recebidos"]:
        nomes = dict(db.execute(select(Usuario.id, Usuario.nome).where(Usuario.id.in_({r["de_id"] for r in lido["recebidos"]}))).all())
        saida += [{"chave": f"recebido:{r['id']}", "tipo": "bloco", "nivel": "info", "titulo": f"{nomes[r['de_id']]} enviou um bloco para você" if r["de_id"] in nomes else "Um colega enviou um bloco para você",
                   "detalhe": r["nome"], "rota": "#/home?recebidos=1", "acao": "Ver o bloco", "pede_acao": False,
                   "momento": datetime.fromisoformat(r["em"])} for r in lido["recebidos"]]
    return saida


def atuais(db: Session, user: Usuario) -> list[dict]:
    escopo = _escopo(user)
    if escopo is None and not acessa_todas_as_plantas(user):
        return []
    return [*_emprestimos(db, user, escopo), *_transferencias(db, user), *_contratos(db, user, escopo),
            *_impressoras(db, user, escopo), *_contagens(db, user, escopo), *_agente(db, user), *_backup(user),
            *_funcionarios(db, user, escopo), *_desligamentos(db, user, escopo), *_linhas(db, user, escopo), *_infra(db, user, escopo), *_blocos(db, user, escopo)]


# ---------------------------------------------------------------------------
# Gravação
# ---------------------------------------------------------------------------
CAMPOS = ("tipo", "nivel", "titulo", "detalhe", "rota", "acao", "pede_acao")


def _gravar_novos(db: Session, novos: list[dict]) -> None:
    """Duas abas abertas juntas acham os mesmos avisos: o que a outra já gravou é ignorado."""
    if not novos:
        return
    inserir = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    # Sempre na mesma ordem, para uma aba não travar a outra.
    novos.sort(key=lambda a: a["chave"])
    db.execute(inserir(AvisoUsuario).on_conflict_do_nothing(index_elements=["usuario_id", "chave"]), novos)


def sincronizar(db: Session, user: Usuario) -> None:
    momento = agora()
    fatos = {f["chave"]: f for f in atuais(db, user)}
    guardados = {a.chave: a for a in db.scalars(select(AvisoUsuario).where(AvisoUsuario.usuario_id == user.id))}
    novos = []
    for chave, f in fatos.items():
        aviso = guardados.get(chave)
        if aviso is None:
            novos.append({"usuario_id": user.id, "chave": chave, "criado_em": f.get("momento") or momento,
                          "atualizado_em": momento, **{k: f.get(k) for k in CAMPOS}})
            continue
        piorou = ORDEM_NIVEL.get(f["nivel"], 0) > ORDEM_NIVEL.get(aviso.nivel, 0)
        if aviso.resolvido_em is not None:
            aviso.resolvido_em, aviso.lido_em, aviso.criado_em = None, None, momento
        elif piorou:
            aviso.lido_em, aviso.criado_em = None, momento
        mudou = any(getattr(aviso, k) != f.get(k) for k in CAMPOS)
        for k in CAMPOS:
            setattr(aviso, k, f.get(k))
        if mudou:
            aviso.atualizado_em = momento
    for chave, aviso in guardados.items():
        if chave not in fatos and aviso.resolvido_em is None:
            aviso.resolvido_em = momento
    # Avisos lidos (ou resolvidos há muito) somem depois de 90 dias.
    corte = momento - timedelta(days=DIAS_RETENCAO)
    for aviso in guardados.values():
        lido, resolvido = _utc(aviso.lido_em), _utc(aviso.resolvido_em)
        if (lido and lido < corte) or (resolvido and resolvido < corte):
            db.delete(aviso)
    db.flush()
    _gravar_novos(db, novos)


def silenciado(aviso: AvisoUsuario, momento: datetime | None = None) -> bool:
    ate = _utc(aviso.silenciado_ate)
    return ate is not None and ate > (momento or agora())


def serializar(a: AvisoUsuario) -> dict:
    return {"id": a.id, "tipo": a.tipo, "icone": TIPOS.get(a.tipo, ("", "bell"))[1], "nivel": a.nivel,
            "titulo": a.titulo, "detalhe": a.detalhe, "rota": a.rota, "acao": a.acao,
            "pede_acao": a.pede_acao and a.resolvido_em is None,
            "criado_em": _utc(a.criado_em).isoformat(), "lido": a.lido_em is not None,
            "resolvido": a.resolvido_em is not None,
            "silenciado_ate": _utc(a.silenciado_ate).isoformat() if a.silenciado_ate else None}


def nao_lidos(db: Session, user: Usuario) -> int:
    momento = agora()
    return sum(1 for a in db.scalars(select(AvisoUsuario).where(
        AvisoUsuario.usuario_id == user.id, AvisoUsuario.lido_em.is_(None), AvisoUsuario.resolvido_em.is_(None)))
        if not silenciado(a, momento))
