"""O envio dos avisos de empréstimo, transferência, contrato e impressora.

Quem recebe e quando está em cada objeto (`avisos_email`). Aqui, a cada ciclo
do agendador, o estado do banco diz o que há para avisar, e `emails_enviados`
diz o que já saiu. Um aviso que não saiu volta no ciclo seguinte.

O sino é outra coisa: mostra tudo a quem tem acesso, com ou sem e-mail.
"""
from __future__ import annotations

import logging
import zlib
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.contrato import Contrato
from app.models.core import Ativo, Transferencia
from app.models.desligamento import Desligamento
from app.models.emprestimo import Emprestimo, SituacaoEmprestimo
from app.models.impressora import AtivoImpressora, EstadoMonitorImpressora
from app.models.notificacao import AvisoEmail, ConfiguracaoSMTP, EmailEnviado
from app.services import (
    comprovante_devolucao,
    desligamentos,
    email_mensagem,
    email_service,
    snmp_service,
)
from app.services import monitor_impressoras as monitor
from app.services.audit_service import audit

log = logging.getLogger("app.notificacoes")

# Servidores de e-mail recusam a conexão depois de algumas dezenas por minuto.
# O que passa do teto sai no ciclo seguinte.
MAXIMO_POR_CICLO = 50
# Um endereço com erro só é tentado de novo depois de uma hora, e por um dia.
ESPERA_APOS_FALHA = timedelta(hours=1)
MAXIMO_DE_FALHAS = 24
# "Aprovada", "saiu" e "chegou" de dias atrás já não são notícia.
VALIDADE_DO_FATO = timedelta(days=3)
# Depois de avisar, o nível precisa subir além disto para um novo aviso valer.
FOLGA_DO_NIVEL = 5

# Chave de cada aviso, como aparece na Auditoria e na prévia da mensagem.
NOMES = {
    "emprestimo_proximo": "Devolução próxima",
    "emprestimo_hoje": "Devolução é hoje",
    "emprestimo_atrasado": "Devolução atrasada",
    "transferencia_pendente": "Transferência aguardando aprovação",
    "transferencia_aprovada": "Transferência aprovada",
    "transferencia_recusada": "Transferência recusada",
    "transferencia_enviada": "Transferência saiu para entrega",
    "transferencia_recebida": "Transferência recebida",
    "contrato_vencendo": "Contrato perto do fim",
    "impressora_suprimento": "Suprimento de impressora acabando",
    "devolucao_pedida": "Equipamentos para recolher",
    "devolucao_lembrete": "Recolher equipamentos amanhã",
    "devolucao_atrasada": "Devolução de desligamento atrasada",
    "devolucao_cancelada": "Devolução cancelada pelo RH",
    "devolucao_faltando": "Ainda falta devolver equipamento",
    "devolucao_concluida": "Devolução de desligamento concluída",
}


@dataclass(frozen=True)
class Item:
    """Um fato avisado uma vez só, e a linha dele na mensagem."""

    referencia: str
    rotulo: str
    valor: str


@dataclass
class Evento:
    chave: str
    frase: str
    emails: list[str]
    itens: list[Item]
    # O que identifica o assunto: "NB-0216". Com vários itens, vira "3 equipamentos".
    nome: str | None = None
    dados: list[tuple[str, str]] = field(default_factory=list)
    # Repete depois de tantos dias; sem valor, avisa uma vez.
    repetir_dias: int | None = None
    # (entidade, id) do registro na Auditoria.
    objeto: tuple[str, int | None] = ("email", None)


def _dias(n: int) -> str:
    return f"{n} dia" if n == 1 else f"{n} dias"


def _data(valor: date | datetime | None) -> date | None:
    return valor.date() if isinstance(valor, datetime) else valor


def _utc(valor: datetime) -> datetime:
    return valor if valor.tzinfo else valor.replace(tzinfo=timezone.utc)


def _equipamento(ativo: Ativo) -> str:
    return " · ".join(x for x in (_patrimonio(ativo), " ".join(x for x in (ativo.marca, ativo.modelo) if x)) if x)


def _patrimonio(ativo: Ativo) -> str:
    return ativo.patrimonio or ativo.numero_serie or f"#{ativo.id}"


# ---------------------------------------------------------------------------
# O que há para avisar agora
# ---------------------------------------------------------------------------
def coletar(db: Session, hoje: date | None = None) -> list[Evento]:
    """Só olha os objetos com avisos ligados. Atualiza a queda de nível das impressoras."""
    hoje = hoje or date.today()
    por_tipo: dict[str, dict[int, AvisoEmail]] = defaultdict(dict)
    for a in db.scalars(select(AvisoEmail).order_by(AvisoEmail.id)):
        if a.config.get("ativo"):
            por_tipo[a.tipo][a.referencia_id] = a
    return [
        *_emprestimos(db, por_tipo["emprestimo"], hoje),
        *_transferencias(db, por_tipo["transferencia"]),
        *_contratos(db, por_tipo["contrato"], hoje),
        *_impressoras(db, por_tipo["impressora"]),
        *_desligamentos(db),
    ]


def _com_aviso(tipo: str):
    return select(AvisoEmail.referencia_id).where(AvisoEmail.tipo == tipo)


def emails_do_emprestimo(emp: Emprestimo, config: dict) -> list[str]:
    emails = list(config["emails"]) if config["ti"] else []
    if config["pessoa"]:
        conta = emp.usuario
        da_conta = conta.email if conta is not None and conta.ativo and conta.deleted_at is None else None
        if da_pessoa := config.get("pessoa_email") or da_conta:
            emails.append(da_pessoa)
    return list({e.lower(): e for e in reversed(emails)}.values())[::-1]


def _emprestimos(db: Session, avisos: dict[int, AvisoEmail], hoje: date) -> list[Evento]:
    if not avisos:
        return []
    eventos = []
    # Reservado ainda não saiu: não há o que devolver.
    consulta = select(Emprestimo).options(
        selectinload(Emprestimo.ativo).selectinload(Ativo.planta), selectinload(Emprestimo.usuario),
    ).where(
        Emprestimo.id.in_(_com_aviso("emprestimo")), Emprestimo.situacao == SituacaoEmprestimo.RETIRADO, Emprestimo.deleted_at.is_(None),
        Emprestimo.devolucao_prevista.isnot(None),
    ).order_by(Emprestimo.devolucao_prevista)
    for emp in db.scalars(consulta):
        aviso = avisos.get(emp.id)
        if aviso is None or emp.ativo is None:
            continue
        c = aviso.config
        prazo = _data(emp.devolucao_prevista)
        dias = (prazo - hoje).days
        repetir = None
        if dias < 0 and c["atraso"]:
            chave, repetir = "emprestimo_atrasado", c["atraso"]
            frase = f"O prazo de devolução do equipamento terminou há {_dias(-dias)}."
        elif dias == 0 and c["no_dia"]:
            chave, frase = "emprestimo_hoje", "O equipamento precisa ser devolvido hoje."
        elif dias > 0 and c["antes"] and dias <= c["antes"]:
            chave = "emprestimo_proximo"
            frase = "O equipamento precisa ser devolvido amanhã." if dias == 1 else f"Faltam {_dias(dias)} para devolver o equipamento."
        else:
            continue
        eventos.append(Evento(
            chave, frase, emails_do_emprestimo(emp, c),
            # O prazo faz parte: estendeu, avisa de novo.
            [Item(f"{emp.id}:{prazo.isoformat()}", "Equipamento", _equipamento(emp.ativo))],
            nome=_patrimonio(emp.ativo), repetir_dias=repetir, objeto=("emprestimo", emp.id),
            dados=[("Com", emp.retirado_por_nome_final or "—"), ("Prazo", prazo.strftime("%d/%m/%Y")),
                   ("Planta", emp.ativo.planta_sigla or "—")],
        ))
    return eventos


def _fato_da_transferencia(t: Transferencia, c: dict) -> list[tuple[str, str, datetime | None]]:
    """(chave, frase, quando) de cada etapa avisada. Sem data, vale enquanto durar."""
    fatos: list[tuple[str, str, datetime | None]] = []
    if c["aprovacao"] and t.status == "aguardando_destino":
        fatos.append(("transferencia_pendente", "Uma transferência espera a aprovação da planta de destino.", None))
    if c["aprovacao"] and t.status == "aguardando_admin":
        fatos.append(("transferencia_pendente", "Uma transferência espera a aprovação do administrador.", None))
    if c["decisao"] and t.aprovado_admin_em:
        fatos.append(("transferencia_aprovada", "A transferência foi aprovada.", t.aprovado_admin_em))
    if c["decisao"] and t.status == "recusada" and t.recusado_em:
        fatos.append(("transferencia_recusada", "A transferência foi recusada.", t.recusado_em))
    if c["envio"] and t.enviado_em:
        fatos.append(("transferencia_enviada", "O equipamento saiu para entrega.", t.enviado_em))
    if c["recebimento"] and t.recebido_em:
        fatos.append(("transferencia_recebida", "O equipamento chegou e foi conferido no destino.", t.recebido_em))
    if c["recebimento"] and t.status == "transferida_direta":
        fatos.append(("transferencia_recebida", "O equipamento foi transferido, sem etapa de aprovação.", t.created_at))
    return fatos


def _transferencias(db: Session, avisos: dict[int, AvisoEmail]) -> list[Evento]:
    if not avisos:
        return []
    corte = datetime.now(timezone.utc) - VALIDADE_DO_FATO
    vivas = select(Transferencia).options(
        selectinload(Transferencia.ativo), selectinload(Transferencia.planta_origem),
        selectinload(Transferencia.planta_destino), selectinload(Transferencia.solicitado_por),
    ).where(Transferencia.id.in_(_com_aviso("transferencia")), Transferencia.status != "cancelada").order_by(Transferencia.id)
    # Os equipamentos de um lote vão juntos na mesma mensagem.
    juntos: dict[tuple, Evento] = {}
    for t in db.scalars(vivas):
        aviso = avisos.get(t.id)
        if aviso is None or t.ativo is None:
            continue
        emails = aviso.config["emails"]
        for chave, frase, quando in _fato_da_transferencia(t, aviso.config):
            if quando is not None and _utc(quando) < corte:
                continue
            etapa = t.status if chave == "transferencia_pendente" else "feito"
            motivo = t.motivo_recusa if chave == "transferencia_recusada" else None
            grupo = (chave, etapa, t.lote or t.id, tuple(emails), motivo)
            if grupo not in juntos:
                dados = [("De", t.planta_origem.nome if t.planta_origem else "—"),
                         ("Para", t.planta_destino.nome if t.planta_destino else "—"),
                         ("Pedido por", t.solicitado_por.nome if t.solicitado_por else "—")]
                if motivo:
                    dados.append(("Motivo da recusa", motivo))
                if chave == "transferencia_enviada" and t.transporte:
                    dados.append(("Transporte", t.transporte))
                juntos[grupo] = Evento(chave, frase, emails, [], dados=dados, objeto=("transferencia", t.id))
            juntos[grupo].itens.append(Item(f"{t.id}:{etapa}", "Equipamento", _equipamento(t.ativo)))
    return list(juntos.values())


def _contratos(db: Session, avisos: dict[int, AvisoEmail], hoje: date) -> list[Evento]:
    if not avisos:
        return []
    eventos = []
    consulta = select(Contrato).where(Contrato.id.in_(_com_aviso("contrato")), Contrato.deleted_at.is_(None), Contrato.fim >= hoje).order_by(Contrato.fim)
    for ct in db.scalars(consulta):
        aviso = avisos.get(ct.id)
        if aviso is None:
            continue
        c = aviso.config
        dias = (ct.fim - hoje).days
        if dias == 0:
            if not c["ultimo_dia"]:
                continue
            marco, frase = 0, "Hoje é o último dia do contrato."
        else:
            # Só o marco mais próximo: quem já passou do lembrete não recebe o primeiro aviso.
            marcos = [m for m in (c["antes"], c["lembrete"]) if m and dias <= m]
            if not marcos:
                continue
            marco = min(marcos)
            frase = "O contrato termina amanhã." if dias == 1 else f"O contrato termina em {_dias(dias)}."
        dados = [("Fim", ct.fim.strftime("%d/%m/%Y")), ("Fornecedor", ct.fornecedor.nome if ct.fornecedor else "—")]
        if ct.valor_mensal is not None:
            dados.append(("Valor mensal", "R$ " + f"{ct.valor_mensal:,.2f}".translate(str.maketrans(",.", ".,"))))
        if ct.planta:
            dados.append(("Planta", ct.planta.nome))
        eventos.append(Evento("contrato_vencendo", frase, c["emails"], [Item(f"{ct.id}:{ct.fim.isoformat()}:{marco}", "Contrato", ct.numero)],
                              nome=ct.numero, dados=dados, objeto=("contrato", ct.id)))
    return eventos


def _baixos(ativo: Ativo, c: dict, estado: EstadoMonitorImpressora | None, host: str | None,
            politica: monitor.PoliticaMonitor) -> tuple[dict[str, tuple[str, str]], set[str]]:
    """O que está baixo agora (chave → rótulo e valor) e o que não dá para saber."""
    baixos: dict[str, tuple[str, str]] = {}
    incertos: set[str] = set()
    if c["estoque"]:
        for s in ativo.suprimentos:
            # Mínimo zero é o valor de quem nunca preencheu.
            if s.deleted_at is None and s.estoque_minimo > 0 and s.estoque_atual <= s.estoque_minimo:
                nome = " ".join(x for x in (s.tipo.value.capitalize(), s.modelo, s.cor) if x)
                baixos[f"estoque-{s.id}"] = (nome, f"{s.estoque_atual} em estoque (mínimo {s.estoque_minimo})")
    leitura = monitor.leitura(estado, host, politica) if estado is not None else None
    confiavel = leitura is not None and leitura["comunicacao"] == "online" and not leitura["leitura_desatualizada"]
    anteriores = (estado.suprimentos if estado is not None else [])
    for s in anteriores:
        chave, nivel = f"nivel-{s.get('indice')}", s.get("percentual")
        peca = snmp_service.categoria_suprimento(s) in ("peca", "residuos")
        limite = (politica.percentual if c["pecas"] else None) if peca else c["toner"]
        if limite is None:
            continue
        if not confiavel or nivel is None:
            incertos.add(chave)
        elif nivel <= limite:
            baixos[chave] = (s.get("descricao") or "Suprimento", f"{round(nivel)}%")
        elif nivel <= limite + FOLGA_DO_NIVEL:
            incertos.add(chave)
    return baixos, incertos


def _impressoras(db: Session, avisos: dict[int, AvisoEmail]) -> list[Evento]:
    if not avisos:
        return []
    geral, plantas = monitor.politicas(db)
    ids = _com_aviso("impressora")
    fichas = {f.ativo_id: f for f in db.scalars(select(AtivoImpressora).where(AtivoImpressora.ativo_id.in_(ids)))}
    estados = {e.ativo_id: e for e in db.scalars(select(EstadoMonitorImpressora).where(EstadoMonitorImpressora.ativo_id.in_(ids)))}
    agora = datetime.now(timezone.utc).isoformat()
    eventos = []
    consulta = select(Ativo).options(selectinload(Ativo.suprimentos), selectinload(Ativo.planta)).where(
        Ativo.id.in_(ids), Ativo.deleted_at.is_(None)).order_by(Ativo.id)
    for ativo in db.scalars(consulta):
        aviso = avisos.get(ativo.id)
        if aviso is None:
            continue
        politica = plantas.get(ativo.planta_id, geral)
        baixos, incertos = _baixos(ativo, aviso.config, estados.get(ativo.id), monitor.endereco(fichas.get(ativo.id)), politica)
        antes = aviso.estado or {}
        # Continua aberto o que segue baixo, e o que não deu para ler agora.
        abertos = {k: v for k, v in antes.items() if k in baixos or k in incertos}
        abertos.update({k: agora for k in baixos if k not in abertos})
        if abertos != antes:
            aviso.estado = abertos
        if baixos:
            eventos.append(Evento(
                "impressora_suprimento", "A impressora precisa de atenção.", aviso.config["emails"],
                [Item(f"{ativo.id}:{k}:{abertos[k]}", rotulo, valor) for k, (rotulo, valor) in baixos.items()],
                nome=_patrimonio(ativo), objeto=("ativo", ativo.id),
                dados=[("Impressora", _equipamento(ativo)), ("Planta", ativo.planta_sigla or "—")]))
    return eventos


def _desligamentos(db: Session) -> list[Evento]:
    """Para a TI da planta: pedido, véspera, atraso e cancelamento. Para quem pediu: o resultado."""
    agora = datetime.now(timezone.utc)
    # O dia da empresa: à noite, o servidor em UTC já está no dia seguinte.
    corte, hoje = agora - VALIDADE_DO_FATO, agora.astimezone(desligamentos.FUSO).date()
    consulta = select(Desligamento).options(
        selectinload(Desligamento.itens), selectinload(Desligamento.planta), selectinload(Desligamento.aberto_por),
    ).where(Desligamento.pedido_do_rh.is_(True),
            (Desligamento.status == "aberto") | (Desligamento.encerrado_em >= corte)).order_by(Desligamento.id)
    eventos: list[Evento] = []
    equipes: dict[int, list[str]] = {}
    pedidos = list(db.scalars(consulta))
    desligamentos.acompanhar(db, pedidos)
    for p in pedidos:
        if p.planta_id not in equipes:
            equipes[p.planta_id] = desligamentos.equipe(db, p.planta_id)
        ti = equipes[p.planta_id]
        saida = _utc(p.saida_em)
        marca = f"{p.id}:{saida.isoformat()}"
        nomes = ", ".join(i.patrimonio or i.nome for i in desligamentos.a_recolher(p)) or "Nenhum"
        faltando = ", ".join(i.patrimonio or i.nome for i in p.itens if i.situacao == "faltando")

        def avisar(chave: str, frase: str, emails: list[str], ref: str, recolher: str | None = None,
                   repetir: int | None = None, *, p: Desligamento = p) -> None:
            dados = [("Saída", comprovante_devolucao.quando(p.saida_em)), ("Planta", p.planta.nome)]
            if recolher:
                dados.append(("Equipamentos", recolher))
            if p.recado and chave == "devolucao_pedida":
                dados.append(("Recado do RH", p.recado))
            eventos.append(Evento(chave, frase, emails, [Item(ref, "Pessoa", p.nome)],
                                  # O assunto vai para a Auditoria: o nome fica só no corpo da mensagem.
                                  nome=f"solicitação nº {p.id}", dados=dados,
                                  repetir_dias=repetir, objeto=("desligamento", p.id)))

        conta = p.aberto_por
        rh = [conta.email] if conta is not None and conta.ativo and conta.deleted_at is None and conta.email else []
        if p.status == "cancelado":
            avisar("devolucao_cancelada", "O RH cancelou esta solicitação. Não é preciso recolher nada.", ti, str(p.id))
        elif p.status == "concluido":
            avisar("devolucao_concluida", "A TI encerrou a solicitação, mas nem tudo voltou." if faltando
                   else "A TI conferiu tudo. O comprovante está no Nexus.", rh, str(p.id), faltando)
        else:
            dias = (saida.astimezone(desligamentos.FUSO).date() - hoje).days
            if saida < agora:
                avisar("devolucao_atrasada", "O horário da saída já passou e ainda há o que recolher.", ti, marca, nomes, 1)
            else:
                avisar("devolucao_pedida", "O RH mudou a data ou o horário da saída." if p.remarcado_em
                       else "O RH pediu para recolher os equipamentos de uma pessoa que vai sair.", ti, marca, nomes)
                if dias == 1 and _utc(p.remarcado_em or p.created_at).astimezone(desligamentos.FUSO).date() < hoje:
                    avisar("devolucao_lembrete", "A saída é amanhã.", ti, marca, nomes)
            if faltando:
                avisar("devolucao_faltando", "A TI conferiu, mas falta devolver equipamento.", rh,
                       f"{p.id}:{zlib.crc32(faltando.encode())}", faltando)
    return eventos


# ---------------------------------------------------------------------------
# Mensagem
# ---------------------------------------------------------------------------
def montar(evento: Evento, itens: list[Item]) -> tuple[str, str, str]:
    """Assunto, texto e HTML. A saudação e a assinatura entram no envio."""
    nome = evento.nome or (itens[0].valor.split(" · ")[0] if len(itens) == 1 else f"{len(itens)} equipamentos")
    linhas = [*((i.rotulo, i.valor) for i in itens), *evento.dados]
    texto = evento.frase + "\n\n" + "\n".join(f"{r}: {v}" for r, v in linhas)
    return f"{NOMES[evento.chave]}: {nome}", texto, email_mensagem.paragrafos(evento.frase) + email_mensagem.tabela(linhas)


EXEMPLOS = {
    "emprestimo_atrasado": Evento("emprestimo_atrasado", "O prazo de devolução do equipamento terminou há 2 dias.", [],
                                  [Item("", "Equipamento", "NB-0001 · Notebook de exemplo")], nome="NB-0001",
                                  dados=[("Com", "Maria Silva"), ("Prazo", "10/03/2026"), ("Planta", "MTZ")]),
    "transferencia_pendente": Evento("transferencia_pendente", "Uma transferência espera a aprovação da planta de destino.", [],
                                     [Item("", "Equipamento", "NB-0001 · Notebook de exemplo")],
                                     dados=[("De", "Matriz"), ("Para", "Filial"), ("Pedido por", "Maria Silva")]),
    "contrato_vencendo": Evento("contrato_vencendo", "O contrato termina em 30 dias.", [],
                                [Item("", "Contrato", "LOC-001")], nome="LOC-001",
                                dados=[("Fim", "10/04/2026"), ("Fornecedor", "Fornecedor de exemplo")]),
    "impressora_suprimento": Evento("impressora_suprimento", "A impressora precisa de atenção.", [],
                                    [Item("", "Toner preto", "12%")], nome="IMP-0001",
                                    dados=[("Impressora", "IMP-0001 · Impressora de exemplo"), ("Planta", "MTZ")]),
    "devolucao_pedida": Evento("devolucao_pedida", "O RH pediu para recolher os equipamentos de uma pessoa que vai sair.", [],
                               [Item("", "Pessoa", "Maria Silva")], nome="solicitação nº 1",
                               dados=[("Saída", "10/03/2026 às 17:00"), ("Planta", "Matriz"), ("Equipamentos", "NB-0001, CL-0001")]),
}


# ---------------------------------------------------------------------------
# Envio
# ---------------------------------------------------------------------------
@dataclass
class Resultado:
    enviados: int = 0
    falhas: int = 0
    motivo: str = ""


def _falta_avisar(db: Session, evento: Evento, email: str, agora: datetime) -> list[Item]:
    """Os itens que este endereço ainda não recebeu, fora os que estão falhando."""
    linhas = db.execute(select(EmailEnviado.referencia, EmailEnviado.ok, func.max(EmailEnviado.enviado_em), func.count())
                        .where(EmailEnviado.chave == evento.chave, func.lower(EmailEnviado.destinatario) == email.lower(),
                               EmailEnviado.referencia.in_([i.referencia for i in evento.itens]))
                        .group_by(EmailEnviado.referencia, EmailEnviado.ok)).all()
    fora = set()
    for referencia, ok, ultimo, vezes in linhas:
        ultimo = _utc(ultimo)
        if ok:
            passou = evento.repetir_dias and (agora.date() - ultimo.astimezone(agora.tzinfo).date()).days >= evento.repetir_dias
            if not passou:
                fora.add(referencia)
        elif vezes >= MAXIMO_DE_FALHAS or agora - ultimo < ESPERA_APOS_FALHA:
            fora.add(referencia)
    return [i for i in evento.itens if i.referencia not in fora]


def _na_janela(cfg: ConfiguracaoSMTP, hora: int) -> bool:
    inicio = 0 if cfg.hora_inicio is None else cfg.hora_inicio
    fim = 23 if cfg.hora_fim is None else cfg.hora_fim
    # A janela pode virar o dia (22h às 6h).
    return inicio <= hora <= fim if inicio <= fim else hora >= inicio or hora <= fim


def despachar(db: Session, agora: datetime | None = None) -> Resultado:
    """Um ciclo de envio. Cada mensagem é confirmada no banco antes da próxima."""
    agora = agora or datetime.now().astimezone()
    r = Resultado()
    pronto, motivo = email_service.pronto(db)
    if not pronto:
        r.motivo = motivo
        return r
    cfg = email_service.configuracao(db)
    if cfg is not None and not _na_janela(cfg, agora.hour):
        r.motivo = "Fora do horário de envio."
        return r

    eventos = coletar(db, agora.date())
    db.commit()
    for evento in eventos:
        for email in evento.emails:
            if r.enviados >= MAXIMO_POR_CICLO:
                r.motivo = "Teto do ciclo atingido; o restante sai no próximo."
                return r
            itens = _falta_avisar(db, evento, email, agora)
            if not itens:
                continue
            assunto, texto, html = montar(evento, itens)
            erro = None
            servidor_fora = False
            try:
                email_service.enviar(db, email, assunto, texto, html)
            except email_service.DestinatarioRecusado as e:
                erro = str(e)
            except (email_service.FalhaEnvio, email_service.SMTPNaoConfigurado) as e:
                erro, servidor_fora = str(e), True
            for i in itens:
                db.add(EmailEnviado(chave=evento.chave, referencia=i.referencia, destinatario=email, assunto=assunto[:300],
                                    enviado_em=agora.astimezone(timezone.utc), ok=erro is None, erro=erro))
            audit(db, None, "aviso_email_falhou" if erro else "aviso_email", evento.objeto[0], evento.objeto[1],
                  diff={"aviso": NOMES[evento.chave], "para": email, "assunto": assunto, **({"erro": erro} if erro else {})})
            db.commit()
            if erro is None:
                r.enviados += 1
                continue
            r.falhas += 1
            log.warning("E-mail: falha ao avisar (%s): %s", evento.chave, erro)
            # Servidor fora do ar: insistir com os outros só prende o ciclo.
            if servidor_fora:
                r.motivo = erro
                return r
    return r
