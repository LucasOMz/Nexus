"""Espelho dos funcionários do AD: leitura das OUs, uma vez por dia.

O Nexus só lê o AD. As regras que protegem a lista:

* a pessoa é reconhecida pelo `objectGUID`, então mudar de nome ou de OU não
  cria cadastro repetido;
* OU que veio vazia ou muito menor que na última vez não muda nada: é mais
  provável um problema de permissão do que a planta inteira ter saído;
* se alguma OU falhou, ninguém é marcado como "não encontrado" naquela rodada;
* ninguém é apagado.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from datetime import datetime, time, timedelta, timezone
from time import monotonic
from zoneinfo import ZoneInfo

from ldap3.core.exceptions import LDAPException
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.core.inventarios import TODOS
from app.models.core import Ativo, ConfiguracaoSistema, Movimentacao, Usuario
from app.models.enums import StatusAtivo, TipoMov
from app.models.funcionario import Funcionario, OuFuncionarios, SincronizacaoFuncionarios
from app.services import ldap_service
from app.services.atribuicao_ad import ad_disponivel

log = logging.getLogger("app.funcionarios")

FUSO = ZoneInfo("America/Sao_Paulo")
# OU de ativos com menos que isto da leitura anterior fica retida, a partir de MINIMO_TRAVA pessoas.
FRACAO_TRAVA, MINIMO_TRAVA = 0.7, 10
# Processo que morreu no meio não pode prender a sincronização para sempre.
TRAVA_EXPIRA = timedelta(minutes=30)
NOVA_TENTATIVA = timedelta(hours=1)
SEM_AD = "A integração com o AD precisa estar ligada em Autenticação (AD)."
RETIDAS = ("vazia", "encolheu")


def agora() -> datetime:
    return datetime.now(timezone.utc)


def utc(valor: datetime | None) -> datetime | None:
    return valor.replace(tzinfo=timezone.utc) if valor is not None and valor.tzinfo is None else valor


def simplificar(texto: str | None) -> str:
    sem = unicodedata.normalize("NFD", texto or "")
    return " ".join("".join(c for c in sem if unicodedata.category(c) != "Mn").lower().split())


def obter_estado(db: Session) -> SincronizacaoFuncionarios:
    est = db.get(SincronizacaoFuncionarios, 1)
    if est is None:
        est = SincronizacaoFuncionarios(id=1, frequencia="diaria", hora="03:00")
        db.add(est)
        db.commit()
    return est


# ---------------------------------------------------------------------------
# Leitura
# ---------------------------------------------------------------------------
def eh_pessoa(p: dict) -> bool:
    """Conta com matrícula ou com nome completo. O resto costuma ser conta de serviço."""
    return bool(p["matricula"] or len((p["nome"] or "").split()) > 1)


def _dentro(dn: tuple, ou: tuple) -> bool:
    return len(dn) > len(ou) and dn[-len(ou):] == ou


def da_ou(pessoas: list[dict], caminho: str, todos: list[str]) -> tuple[list[dict], int]:
    """As pessoas que são desta OU e quantas contas ficaram de fora.

    Uma OU pode ficar dentro de outra (a de desligados dentro da planta): vale
    sempre a mais específica, mesmo que a leitura dela tenha falhado.
    """
    propria = ldap_service.partes_dn(caminho)
    internas = [o for o in map(ldap_service.partes_dn, todos) if _dentro(o, propria)]
    minhas = pessoas
    if internas:
        minhas = [p for p in pessoas if not any(_dentro(ldap_service.partes_dn(p["dn"]), o) for o in internas)]
    validas = [p for p in minhas if eh_pessoa(p)]
    return validas, len(minhas) - len(validas)


def _situacao_da_leitura(ou: OuFuncionarios, lidas: int) -> str:
    # Limpar a OU de desligados é rotina: ali, menos gente não é sinal de erro.
    if ou.tipo == "ativos" and not lidas:
        return "vazia"
    if ou.tipo == "ativos" and ou.pessoas >= MINIMO_TRAVA and lidas < ou.pessoas * FRACAO_TRAVA:
        return "encolheu"
    return "ok"


# ---------------------------------------------------------------------------
# Gravação
# ---------------------------------------------------------------------------
def _campos(p: dict, ou: OuFuncionarios) -> dict:
    campos = {"nome": (p["nome"] or p["cn"] or p["login"])[:200], "login": p["login"][:120],
              "matricula": (p["matricula"] or "")[:60] or None, "email": (p["email"] or "")[:200] or None,
              "departamento": (p["departamento"] or "")[:200] or None}
    if ou.tipo == "desligados":
        # Muita empresa limpa os dados ao desligar; o que já se sabia fica.
        campos = {k: v for k, v in campos.items() if v}
    else:
        campos["planta_id"] = ou.planta_id
    return campos


def _aplicar(db: Session, lidas: dict[int, list[dict]], ous: dict[int, OuFuncionarios], vistos: set[str],
             completa: bool, momento: datetime) -> dict[str, int]:
    guardados = {f.guid: f for f in db.scalars(select(Funcionario))}
    conta = dict.fromkeys(("novos", "atualizados", "desligados", "nao_encontrados"), 0)
    for ou_id, pessoas in lidas.items():
        ou = ous[ou_id]
        situacao = "desligado" if ou.tipo == "desligados" else "ativo"
        for p in pessoas:
            campos, f = _campos(p, ou), guardados.get(p["guid"])
            if f is None:
                f = Funcionario(guid=p["guid"], situacao=situacao, situacao_em=momento,
                                ja_desligado=situacao == "desligado")
                db.add(f)
                guardados[p["guid"]] = f
                conta["novos"] += 1
                mudou = False
            else:
                mudou = any(getattr(f, k) != v for k, v in campos.items())
                if f.situacao != situacao:
                    conta["desligados"] += situacao == "desligado"
                    mudou = mudou or situacao == "ativo"
                    f.situacao, f.situacao_em, f.ja_desligado = situacao, momento, False
            for k, v in campos.items():
                if getattr(f, k) != v:
                    setattr(f, k, v)
            if f.ou_id != ou_id:
                f.ou_id = ou_id
            busca = simplificar(" ".join(x for x in (f.nome, f.login, f.matricula, f.email) if x))
            if f.busca != busca:
                f.busca = busca
            conta["atualizados"] += mudou
    if completa:
        for f in guardados.values():
            if f.situacao == "ativo" and f.guid not in vistos:
                f.situacao, f.situacao_em = "nao_encontrado", momento
                conta["nao_encontrados"] += 1
    return conta


def _reservar(db: Session, momento: datetime) -> bool:
    """Só uma sincronização por vez, mesmo com mais de um processo."""
    obter_estado(db)
    e = SincronizacaoFuncionarios
    feito = db.execute(update(e).where(e.id == 1, or_(e.rodando_desde.is_(None), e.rodando_desde < momento - TRAVA_EXPIRA))
                       .values(rodando_desde=momento, tentativa_em=momento)
                       .execution_options(synchronize_session=False))
    db.commit()
    db.expire_all()
    return feito.rowcount == 1


def iniciar(db: Session) -> bool:
    """Reserva a vez. Devolve falso se já há uma sincronização em andamento."""
    return _reservar(db, agora())


def executar(db: Session, *, aceitar_ou: int | None = None) -> None:
    """Lê e aplica. Quem chama já reservou a vez com `iniciar`."""
    inicio = monotonic()
    erro = None
    try:
        erro = _executar(db, aceitar_ou)
    except Exception as exc:  # noqa: BLE001 - a falha vai para a tela e o log
        db.rollback()
        log.exception("Funcionários: a sincronização falhou")
        erro = f"Erro interno ({type(exc).__name__}). O detalhe está no log do servidor."
    est = obter_estado(db)
    est.rodando_desde, est.erro = None, erro
    if erro is None:
        est.sucesso_em, est.duracao_s = agora(), round(monotonic() - inicio, 1)
    db.commit()


def _executar(db: Session, aceitar_ou: int | None) -> str | None:
    cfg = db.get(ConfiguracaoSistema, 1)
    caminhos = {o.id: o.caminho for o in db.scalars(select(OuFuncionarios))}
    if not caminhos:
        return "Nenhuma OU cadastrada."
    if not ad_disponivel(cfg):
        return SEM_AD
    # A leitura pode demorar: nenhuma conexão do banco fica presa esperando o AD.
    db.expunge(cfg)
    db.rollback()
    ok, mensagem, achados = ldap_service.ler_ous(cfg, list(caminhos.values()))
    if not ok:
        return mensagem

    ous = {o.id: o for o in db.scalars(select(OuFuncionarios))}
    # Alguém mexeu nas OUs durante a leitura: o que foi lido não vale mais.
    if {i: o.caminho for i, o in ous.items()} != caminhos:
        return "As OUs foram alteradas durante a sincronização. Sincronize de novo."
    aplicar, vistos, completa = {}, set(), True
    for ou in ous.values():
        resposta = achados.get(ou.caminho, "sem resposta do AD")
        if isinstance(resposta, str):
            ou.situacao, ou.mensagem, ou.pessoas_lidas, completa = "erro", resposta, None, False
            continue
        pessoas, _ = da_ou(resposta, ou.caminho, list(caminhos.values()))
        vistos |= {p["guid"] for p in pessoas}
        situacao = _situacao_da_leitura(ou, len(pessoas))
        if situacao != "ok" and ou.id != aceitar_ou:
            ou.situacao, ou.mensagem, ou.pessoas_lidas = situacao, None, len(pessoas)
            continue
        ou.situacao, ou.mensagem, ou.pessoas_lidas, ou.pessoas = "ok", None, None, len(pessoas)
        aplicar[ou.id] = pessoas
    retidas = {o.id for o in ous.values() if o.situacao in RETIDAS}
    if retidas:
        # Quem é de uma OU retida não some por falta dela.
        vistos |= set(db.scalars(select(Funcionario.guid).where(Funcionario.ou_id.in_(retidas))))
    conta = _aplicar(db, aplicar, ous, vistos, completa, agora())
    est = obter_estado(db)
    for campo, valor in conta.items():
        setattr(est, campo, valor)
    db.commit()
    log.info("Funcionários: %s novo(s), %s atualizado(s), %s desligado(s), %s não encontrado(s)", *conta.values())
    return None


# ---------------------------------------------------------------------------
# Horário
# ---------------------------------------------------------------------------
def _horarios(est: SincronizacaoFuncionarios, base: datetime, passos: range) -> list[datetime]:
    hora, minuto = map(int, est.hora.split(":"))
    hoje = base.astimezone(FUSO).date()
    dias = [hoje + timedelta(days=n) for n in passos]
    return [datetime.combine(d, time(hora, minuto), FUSO).astimezone(timezone.utc) for d in dias
            if est.frequencia == "diaria" or d.weekday() < 5]


def proxima(est: SincronizacaoFuncionarios, momento: datetime) -> datetime | None:
    if est.frequencia == "manual":
        return None
    return next((h for h in _horarios(est, momento, range(0, 5)) if h > momento), None)


def na_hora(est: SincronizacaoFuncionarios, momento: datetime) -> bool:
    if est.frequencia == "manual" or est.agendada_desde is None:
        return False
    alvo = next((h for h in _horarios(est, momento, range(0, -5, -1)) if h <= momento), None)
    if alvo is None or alvo <= utc(est.agendada_desde):
        return False
    tentativa = utc(est.tentativa_em)
    if tentativa is None or tentativa < alvo:
        return True
    return bool(est.erro) and momento - tentativa >= NOVA_TENTATIVA


def verificar(db: Session) -> bool:
    """Chamado pelo agendador a cada ciclo; roda só quando chega a hora."""
    est = db.get(SincronizacaoFuncionarios, 1)
    if est is None or not na_hora(est, agora()):
        return False
    if not db.scalar(select(OuFuncionarios.id).limit(1)) or not iniciar(db):
        return False
    executar(db)
    return True


# ---------------------------------------------------------------------------
# Equipamentos no nome da pessoa
# ---------------------------------------------------------------------------
def _login_puro(login: str) -> str:
    """`DOMINIO\\joao` e `joao@empresa.local` são o login `joao`."""
    return re.sub(r"^.*\\|@.*$", "", login).strip().lower()


def equipamentos_de(db: Session, funcionarios: list[Funcionario], planta_id: int | None = None,
                    dominios: list[str] | None = None) -> dict[int, list[tuple[int, str]]]:
    """`{funcionario.id: [(ativo.id, patrimônio)]}`, só de quem tem algo no nome.

    O dono é o destino da última atribuição do equipamento ainda em uso ou
    emprestado: a mesma regra do termo e do painel do gestor.
    """
    if not funcionarios:
        return {}
    logins: dict[str, Funcionario] = {}
    emails: dict[str, Funcionario] = {}
    # O login pode passar para outra pessoa: fica com quem está ativo.
    for f in sorted(funcionarios, key=lambda f: f.situacao == "ativo"):
        logins[f.login.lower()] = f
        if f.email:
            emails[f.email.lower()] = f
    contas: dict[int, int] = {}
    for uid, login, email in db.execute(select(Usuario.id, Usuario.login_ad, Usuario.email)
                                        .where(Usuario.deleted_at.is_(None))):
        dono = logins.get(_login_puro(login)) if login else emails.get((email or "").lower())
        if dono is not None:
            contas[uid] = dono.id
    if not contas:
        return {}
    ultima = select(
        Movimentacao.ativo_id, Movimentacao.destino_usuario_id,
        func.row_number().over(partition_by=Movimentacao.ativo_id,
                               order_by=(Movimentacao.data_mov.desc(), Movimentacao.id.desc())).label("ordem"),
    ).where(Movimentacao.ativo_id.is_not(None), Movimentacao.deleted_at.is_(None),
            Movimentacao.tipo.in_((TipoMov.ATRIBUICAO, TipoMov.DEVOLUCAO)),
            Movimentacao.ativo_id.in_(select(Movimentacao.ativo_id).where(
                Movimentacao.destino_usuario_id.in_(contas)))).subquery()
    consulta = (select(Ativo.id, Ativo.patrimonio, Ativo.numero_serie, ultima.c.destino_usuario_id)
                .join(ultima, ultima.c.ativo_id == Ativo.id)
                .where(ultima.c.ordem == 1, ultima.c.destino_usuario_id.is_not(None), Ativo.deleted_at.is_(None),
                       Ativo.status.in_((StatusAtivo.EM_USO, StatusAtivo.EMPRESTADO)))
                .order_by(Ativo.patrimonio))
    if planta_id is not None:
        consulta = consulta.where(Ativo.planta_id == planta_id)
    if dominios is not None:
        consulta = consulta.where(Ativo.dominio.in_(dominios))
    saida: dict[int, list[tuple[int, str]]] = {}
    for ativo_id, patrimonio, serie, uid in db.execute(consulta.execution_options(**TODOS)):
        if uid in contas:
            saida.setdefault(contas[uid], []).append((ativo_id, patrimonio or serie))
    return saida


def saiu_com_equipamento(db: Session, planta_id: int | None = None, dominios: list[str] | None = None,
                         ) -> list[tuple[Funcionario, list[tuple[int, str]]]]:
    """Desligados e não encontrados que ainda têm equipamento no nome."""
    # Só quem tem conta aqui pode ter equipamento: a OU de desligados pode ter milhares.
    logins, emails = set(), set()
    for login, email in db.execute(select(Usuario.login_ad, Usuario.email).where(Usuario.deleted_at.is_(None))):
        if login:
            logins.add(_login_puro(login))
        elif email:
            emails.add(email.lower())
    fora = list(db.scalars(select(Funcionario).where(
        Funcionario.situacao != "ativo",
        or_(func.lower(Funcionario.login).in_(logins), func.lower(Funcionario.email).in_(emails)))
        .order_by(Funcionario.nome)))
    if not fora:
        return []
    # O login que voltou para alguém ativo é dessa pessoa, não de quem saiu.
    ativos = set(db.scalars(select(func.lower(Funcionario.login)).where(Funcionario.situacao == "ativo")))
    fora = [f for f in fora if f.login.lower() not in ativos]
    com = equipamentos_de(db, fora, planta_id, dominios)
    return [(f, com[f.id]) for f in fora if f.id in com]


def validar_caminho(caminho: str) -> str:
    limpo = " ".join(caminho.split())
    try:
        partes = ldap_service.partes_dn(limpo)
    except LDAPException:
        partes = ()
    if not partes or partes[0][0] not in ("ou", "cn"):
        raise ValueError("Caminho inválido. Use o formato OU=Usuarios,OU=Planta,DC=empresa,DC=local.")
    return limpo
