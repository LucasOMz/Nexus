"""Política, fila persistente e últimas leituras do monitor SNMP."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.core import Ativo, ConfiguracaoSistema, Planta
from app.models.impressora import (
    AtivoImpressora,
    EstadoMonitorImpressora,
    EventoMonitorImpressora,
    LeituraContador,
    PoliticaMonitorImpressoras,
)
from app.services import snmp_service


class PoliticaMonitor(BaseModel):
    model_config = ConfigDict(extra="forbid")
    coleta_ativa: bool = False
    intervalo_minutos: int = Field(default=10, ge=1, le=1440)
    simultaneas: int = Field(default=2, ge=1, le=16)
    timeout_segundos: int = Field(default=3, ge=1, le=10)
    retentativas: int = Field(default=1, ge=0, le=2)
    recuo_maximo: int = Field(default=8, ge=1, le=32)
    percentual: int = Field(default=25, ge=0, le=100)
    alertar_pecas: bool = True
    amostra_horas: int = Field(default=24, ge=0, le=168)
    retencao_dias: int = Field(default=90, ge=1, le=3650)
    # Sem uso: os e-mails agora são de cada impressora. Ficam para aceitar a política já gravada.
    destinatarios: list[int] = Field(default_factory=list, max_length=50)
    lembrete_horas: int = Field(default=0, ge=0, le=720)


class PoliticaGeral(PoliticaMonitor):
    maximo_servidor: int = Field(default=3, ge=1, le=16)


def utc(valor: datetime) -> datetime:
    return valor if valor.tzinfo else valor.replace(tzinfo=timezone.utc)


def agora_utc() -> datetime:
    return datetime.now(timezone.utc)


def endereco(ficha: AtivoImpressora | None) -> str | None:
    if ficha is None:
        return None
    return (ficha.ip or "").strip() or (ficha.hostname or "").strip() or None


def politicas(db: Session) -> tuple[PoliticaGeral, dict[int, PoliticaMonitor]]:
    linhas = {r.escopo_id: r.valores for r in db.scalars(select(PoliticaMonitorImpressoras))}
    valores = linhas.pop(0, None)
    if valores is None:
        legado = db.get(ConfiguracaoSistema, 1)
        valores = {}
        if legado and legado.impressoras_alerta_percentual is not None:
            valores["percentual"] = legado.impressoras_alerta_percentual
        if legado and legado.impressoras_alertar_pecas is not None:
            valores["alertar_pecas"] = legado.impressoras_alertar_pecas
    return PoliticaGeral.model_validate(valores), {k: PoliticaMonitor.model_validate(v) for k, v in linhas.items()}


def proxima(estado: EstadoMonitorImpressora | None, politica: PoliticaMonitor) -> datetime | None:
    if not politica.coleta_ativa or not estado or not estado.tentativa_em:
        return None
    atraso = politica.intervalo_minutos * min(2 ** min(estado.falhas, 5), politica.recuo_maximo)
    return utc(estado.tentativa_em) + timedelta(minutes=atraso)


def leitura(estado: EstadoMonitorImpressora | None, host: str | None, politica: PoliticaMonitor) -> dict:
    atual = estado if estado and estado.endereco == host else None
    suprimentos = [dict(s) for s in atual.suprimentos] if atual else []
    return {
        "comunicacao": atual.comunicacao if atual else ("aguardando" if host else "sem_endereco"),
        "verificado_em": utc(atual.tentativa_em) if atual and atual.tentativa_em else None,
        "ultimo_sucesso_em": utc(atual.sucesso_em) if atual and atual.sucesso_em else None,
        "proxima_coleta_em": proxima(atual, politica),
        "coleta_ativa": politica.coleta_ativa,
        "leitura_desatualizada": bool(atual and atual.sucesso_em and (
            agora_utc() - utc(atual.sucesso_em) > timedelta(minutes=2 * politica.intervalo_minutos)
        )),
        "fila": "coletando" if estado and estado.em_coleta else
        ("aguardando" if estado and estado.pedido_em else None),
        "suprimentos": suprimentos,
        "alertas": snmp_service.alertas_de_suprimento(suprimentos, politica.percentual, politica.alertar_pecas),
    }


def estado_bloqueado(db: Session, ativo_id: int) -> EstadoMonitorImpressora:
    # Plantas e API podem agendar ao mesmo tempo. A trava no ativo serializa
    # inclusive a criação da primeira linha de estado.
    db.execute(select(Ativo.id).where(Ativo.id == ativo_id).with_for_update()).scalar_one()
    estado = db.get(EstadoMonitorImpressora, ativo_id, populate_existing=True)
    if estado is None:
        estado = EstadoMonitorImpressora(ativo_id=ativo_id, suprimentos=[], alertas_abertos={})
        db.add(estado)
        db.flush()
    return estado


def enfileirar(db: Session, ativo_ids: list[int], *, contador: bool) -> int:
    agora = agora_utc()
    for ativo_id in sorted(ativo_ids):
        estado = estado_bloqueado(db, ativo_id)
        # Se a leitura em andamento já inclui o solicitado, ela atende o pedido.
        if not estado.em_coleta or (contador and not estado.coletar_contador):
            estado.pedido_em = estado.pedido_em or agora
            estado.coletar_contador = estado.coletar_contador or contador
    return len(ativo_ids)


@dataclass(frozen=True)
class Trabalho:
    ativo_id: int
    planta_id: int
    host: str
    politica: PoliticaMonitor
    contador: bool
    pedido: bool


def registrar(
    db: Session, trabalho: Trabalho, comunicacao: str, suprimentos: list[dict], contador: int | None,
    agora: datetime,
) -> None:
    estado = estado_bloqueado(db, trabalho.ativo_id)
    ativo = db.get(Ativo, trabalho.ativo_id)
    ficha = db.get(AtivoImpressora, trabalho.ativo_id)
    if ativo.deleted_at is not None or ativo.planta_id != trabalho.planta_id or endereco(ficha) != trabalho.host:
        estado.em_coleta = estado.coletar_contador = False
        estado.pedido_em = None
        return
    # O trabalho usa o ajuste vigente quando foi iniciado. Alertas são
    # classificados pela política mais recente no momento da gravação.
    geral, por_planta = politicas(db)
    politica = por_planta.get(ativo.planta_id, geral)

    def evento(tipo: str, dados: dict) -> None:
        db.add(EventoMonitorImpressora(ativo_id=ativo.id, planta_id=ativo.planta_id,
                                      momento=agora, tipo=tipo, dados=dados))

    if estado.endereco != trabalho.host:
        estado.endereco = trabalho.host
        estado.comunicacao = "aguardando"
        estado.sucesso_em = estado.amostra_em = None
        estado.suprimentos = []
        estado.alertas_abertos = {}
        estado.falhas = 0

    if estado.comunicacao != comunicacao:
        evento("comunicacao", {"de": estado.comunicacao, "para": comunicacao})
    estado.comunicacao = comunicacao
    estado.tentativa_em = agora
    estado.em_coleta = False
    contador_pendente = estado.coletar_contador and not trabalho.contador
    if not contador_pendente:
        estado.pedido_em = None
        estado.coletar_contador = False

    if comunicacao != "online":
        estado.falhas += 1
        return
    estado.falhas = 0
    if contador is not None and ficha.contador_paginas != contador:
        db.add(LeituraContador(ativo_id=ativo.id, contador=contador, observacoes="Coleta SNMP pelo monitor"))
        ficha.contador_paginas = contador
    anteriores = {str(s.get("indice")): s for s in estado.suprimentos}
    alertas = snmp_service.alertas_de_suprimento(suprimentos, politica.percentual, politica.alertar_pecas)
    recebidos = {str(s.get("indice")): s for s in suprimentos}
    for item in recebidos.values():
        item["observado_em"] = agora.isoformat()
    atualizados = {chave: s for chave, s in recebidos.items() if s.get("percentual") is not None}
    if not anteriores or atualizados:
        estado.sucesso_em = agora
    ativos = {}
    for alerta in alertas:
        chave = str(alerta["indice"])
        anterior = estado.alertas_abertos.get(chave)
        if anterior:
            ativos[chave] = {**alerta, "aberto_em": anterior["aberto_em"]}
        else:
            ativos[chave] = {**alerta, "aberto_em": agora.isoformat()}
            evento("alerta_aberto", alerta)
    for chave, anterior in estado.alertas_abertos.items():
        if chave in ativos:
            continue
        if chave in atualizados:
            evento("alerta_resolvido", {**anterior, "percentual_atual": atualizados[chave]["percentual"]})
        elif anterior["categoria"] != "peca" or politica.alertar_pecas:
            ativos[chave] = anterior

    for chave, item in atualizados.items():
        antes = anteriores.get(chave, {}).get("percentual")
        if antes is not None and item["percentual"] - antes >= 20:
            evento("aumento_detectado", {"descricao": item.get("descricao"), "de": antes, "para": item["percentual"]})
    if atualizados and politica.amostra_horas and (
        not estado.amostra_em or agora - utc(estado.amostra_em) >= timedelta(hours=politica.amostra_horas)
    ):
        evento("amostra", {"suprimentos": list(atualizados.values())})
        estado.amostra_em = agora
    # Caminhadas incompletas e níveis desconhecidos preservam o último valor
    # daquele item e seu horário em vez de simular recuperação do alerta.
    conhecidos = {**recebidos, **anteriores, **atualizados}
    estado.suprimentos = [conhecidos[chave] for chave in sorted(conhecidos)]
    estado.alertas_abertos = ativos


# Só o ritmo recente interessa: férias ou mudança de setor mudam o consumo.
JANELA_PREVISAO = timedelta(days=30)


def historico_de_niveis(db: Session, ativo_ids: list[int]) -> dict[int, list[tuple[datetime, list[dict]]]]:
    """Amostras recentes dos suprimentos de cada impressora, da mais antiga à mais nova."""
    if not ativo_ids:
        return {}
    E = EventoMonitorImpressora
    consulta = (select(E.ativo_id, E.momento, E.dados)
                .where(E.ativo_id.in_(ativo_ids), E.tipo == "amostra", E.momento >= agora_utc() - JANELA_PREVISAO)
                .order_by(E.momento, E.id))
    saida: dict[int, list[tuple[datetime, list[dict]]]] = {}
    for ativo_id, momento, dados in db.execute(consulta):
        saida.setdefault(ativo_id, []).append((utc(momento), dados.get("suprimentos") or []))
    return saida


def estimar(item: dict, amostras: list[tuple[datetime, list[dict]]], observado_em: str | None = None) -> dict:
    """Previsão de um suprimento (ou do alerta dele) pelas amostras da impressora."""
    quando = utc(datetime.fromisoformat(observado_em)) if observado_em else agora_utc()
    indice = str(item.get("indice"))
    niveis = [(momento, s["percentual"]) for momento, suprimentos in amostras for s in suprimentos
              if momento < quando and str(s.get("indice")) == indice and s.get("percentual") is not None]
    return snmp_service.estimar_duracao(item.get("percentual"), niveis, quando)


def buscar_impressoras():
    return (
        select(Ativo.id, Ativo.planta_id, AtivoImpressora.ip, AtivoImpressora.hostname, EstadoMonitorImpressora)
        .join(AtivoImpressora, AtivoImpressora.ativo_id == Ativo.id)
        .join(Planta, Planta.id == Ativo.planta_id)
        .outerjoin(EstadoMonitorImpressora, EstadoMonitorImpressora.ativo_id == Ativo.id)
        .where(Ativo.deleted_at.is_(None), Ativo.dominio == "impressora", Planta.ativa.is_(True))
    )
