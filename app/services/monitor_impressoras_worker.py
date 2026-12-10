"""Processo independente de coleta SNMP para a stack do Nexus."""
from __future__ import annotations

import logging
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from time import sleep

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import load_only

from app.database import SessionLocal, engine
from app.models.core import Ativo
from app.models.impressora import EstadoMonitorImpressora, EventoMonitorImpressora
from app.services import monitor_impressoras as monitor
from app.services import snmp_service

log = logging.getLogger("nexus.monitor")
CHAVE_WORKER = 0x4E45585553534E4D


def selecionar(db, iniciado_em, agora) -> tuple[list[monitor.Trabalho], dict]:
    geral, plantas = monitor.politicas(db)
    candidatos = []
    consulta = monitor.buscar_impressoras().options(load_only(
        EstadoMonitorImpressora.endereco, EstadoMonitorImpressora.falhas,
        EstadoMonitorImpressora.tentativa_em, EstadoMonitorImpressora.pedido_em,
    ))
    automaticas = (Ativo.planta_id.not_in([i for i, p in plantas.items() if not p.coleta_ativa])
                   if geral.coleta_ativa else
                   Ativo.planta_id.in_([i for i, p in plantas.items() if p.coleta_ativa]))
    consulta = consulta.where(or_(EstadoMonitorImpressora.pedido_em.is_not(None), automaticas))
    for ativo_id, planta_id, ip, hostname, estado in db.execute(consulta):
        host = (ip or "").strip() or (hostname or "").strip()
        if not host:
            continue
        politica = plantas.get(planta_id, geral)
        pedido = estado.pedido_em if estado else None
        if pedido is None and not politica.coleta_ativa:
            continue
        prazo = monitor.proxima(estado, politica) if estado and estado.endereco == host else None
        if prazo is None:
            # O limite global e o da planta já dosam a primeira verificação.
            prazo = iniciado_em
        if pedido is None and prazo > agora:
            continue
        candidatos.append((pedido is None, monitor.utc(pedido) if pedido else prazo, ativo_id,
                           planta_id, host, politica))

    vagas_por_planta: Counter[int] = Counter()
    trabalhos = []
    for automatico, _, ativo_id, planta_id, host, politica in sorted(candidatos):
        if vagas_por_planta[planta_id] >= politica.simultaneas:
            continue
        estado = monitor.estado_bloqueado(db, ativo_id)
        estado.em_coleta = True
        trabalhos.append(monitor.Trabalho(ativo_id, planta_id, host, politica,
                                           bool(estado.coletar_contador), not automatico))
        vagas_por_planta[planta_id] += 1
        if len(trabalhos) >= geral.maximo_servidor:
            break
    return trabalhos, {0: geral, **plantas}


def executar(trabalho: monitor.Trabalho) -> None:
    politica = trabalho.politica
    suprimentos, contador = [], None
    try:
        suprimentos, respondeu = snmp_service.monitorar_suprimentos(
            trabalho.host, timeout_s=politica.timeout_segundos, tentativas=politica.retentativas,
        )
        comunicacao = "online" if respondeu else "sem_resposta"
        if respondeu and trabalho.contador:
            try:
                contador = snmp_service.coletar(
                    trabalho.host, timeout_s=politica.timeout_segundos,
                    somente_contador=True, tentativas=politica.retentativas,
                ).get("contador")
            except Exception:
                log.warning("Contador indisponível para o ativo %s", trabalho.ativo_id)
    except snmp_service.SNMPIndisponivel:
        comunicacao = "indisponivel"
    except Exception:
        comunicacao = "falha_na_consulta"
        log.warning("Falha na consulta do ativo %s", trabalho.ativo_id)
    with SessionLocal.begin() as db:
        monitor.registrar(db, trabalho, comunicacao, suprimentos, contador, monitor.agora_utc())


def limpar_historico(db, politicas, agora):
    for escopo_id, politica in politicas.items():
        escopo = EventoMonitorImpressora.planta_id == escopo_id if escopo_id else (
            EventoMonitorImpressora.planta_id.not_in([p for p in politicas if p])
        )
        db.execute(delete(EventoMonitorImpressora).where(
            escopo, EventoMonitorImpressora.momento < agora - timedelta(days=politica.retencao_dias),
        ))


def rodar() -> None:
    # O lock de sessão impede que outra réplica inicie um segundo agendador.
    # A conexão de coordenação fica separada das sessões breves de trabalho.
    with engine.connect() as lider:
        if lider.dialect.name == "postgresql":
            if not lider.scalar(select(func.pg_try_advisory_lock(CHAVE_WORKER))):
                log.info("Já existe um coletor de impressoras ativo neste banco.")
                return
            lider.commit()
        with SessionLocal.begin() as db:
            db.execute(update(EstadoMonitorImpressora).where(EstadoMonitorImpressora.em_coleta.is_(True))
                       .values(em_coleta=False))
        inicio = limpar_em = monitor.agora_utc()
        log.info("Coletor de impressoras iniciado. SNMP disponível: %s", snmp_service.disponivel())
        with ThreadPoolExecutor(max_workers=16) as executor:
            while True:
                lider.execute(select(1))
                lider.commit()
                agora = monitor.agora_utc()
                with SessionLocal.begin() as db:
                    trabalhos, configuracoes = selecionar(db, inicio, agora)
                    if agora >= limpar_em:
                        limpar_historico(db, configuracoes, agora)
                        limpar_em = agora + timedelta(hours=6)
                for _ in executor.map(executar, trabalhos):
                    pass
                if not trabalhos:
                    sleep(3)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    rodar()
