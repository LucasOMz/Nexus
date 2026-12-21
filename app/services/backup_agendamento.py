"""Backup automático: agendamento, execução e retenção escalonada.

## Onde fica a configuração

Num arquivo dentro da própria pasta de backups (`agendamento.json`), e não no
banco. Restaurar um banco de dois meses atrás não pode desfazer a política de
backup que vale hoje — e é exatamente o momento em que ela mais importa.
O estado (último sucesso, última falha) fica ao lado, em `agendamento_estado.json`.

## Quando roda

Nos horários do dia gerados por "a cada N horas a partir de HH:MM", nos dias
da semana marcados, no fuso configurado. Se o servidor estava desligado no
horário, o backup que ficou para trás roda assim que ele voltar (uma vez só).
Uma falha é tentada de novo a cada 30 minutos até o próximo horário.

## O que roda

Banco completo (sempre — é pequeno e restaura num passo só) e, se ligado, o
backup de arquivos: completo a cada N dias, incremental nos outros horários.

## Retenção escalonada

Vale só para os backups automáticos:

* todos os dos últimos `manter_todos_dias`;
* um por dia até `manter_diarios_dias`;
* um por semana até `manter_semanais_dias`;
* o resto sai.

Manuais e os feitos antes de importar, excluir, restaurar ou atualizar seguem
a regra antiga: os `manter_outros` mais recentes. Nunca se apaga o backup
automático mais recente, e uma cadeia de arquivos só sai inteira, quando nenhum
backup do banco que ficou depende dela.

## A regra de todo agendador deste projeto

Falha aqui não derruba a aplicação: é registrada, aparece na tela e no sino,
e o laço continua.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.config import settings

log = logging.getLogger("app.backup")

ARQ_CONFIG = "agendamento.json"
ARQ_ESTADO = "agendamento_estado.json"
ARQ_TRAVA = "agendamento.trava"

INTERVALOS = (1, 2, 3, 4, 6, 8, 12, 24)
CARENCIA_INICIO = 180      # s depois de subir: deixa a atualização do banco terminar antes
REPETIR_FALHA = 1800       # s entre tentativas de um horário que falhou
TRAVA_VENCIDA = 3 * 3600   # s: trava mais velha que isso é de um processo que morreu

PADRAO: dict[str, Any] = {
    "ativo": True,
    "intervalo_horas": 8,
    "inicio": "02:00",
    "dias_semana": [0, 1, 2, 3, 4, 5, 6],  # segunda = 0
    "fuso": "America/Sao_Paulo",
    "arquivos_ativo": True,
    "arquivos_completo_dias": 30,
    "manter_todos_dias": 7,
    "manter_diarios_dias": 30,
    "manter_semanais_dias": 90,
    "manter_outros": None,  # None = BACKUP_RETER do ambiente
}

_trava_local = threading.Lock()
_parar = threading.Event()
_thread: threading.Thread | None = None
_em_execucao: dict[str, Any] = {}


# ---------------------------------------------------------------------------
# Configuração e estado
# ---------------------------------------------------------------------------
def _pasta() -> Path:
    from app.services.backup_service import pasta_backups

    return pasta_backups()


def _ler_json(caminho: Path) -> dict[str, Any]:
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _gravar_json(caminho: Path, dados: dict[str, Any]) -> None:
    temporario = caminho.with_suffix(caminho.suffix + ".tmp")
    temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporario, caminho)


def normalizar(dados: dict[str, Any]) -> dict[str, Any]:
    """Valida e completa a configuração. Levanta ValueError com mensagem para a tela."""
    cfg = {**PADRAO, **{k: v for k, v in (dados or {}).items() if k in PADRAO}}
    cfg["ativo"] = bool(cfg["ativo"])
    cfg["arquivos_ativo"] = bool(cfg["arquivos_ativo"])
    if int(cfg["intervalo_horas"]) not in INTERVALOS:
        raise ValueError("Escolha um intervalo de 1, 2, 3, 4, 6, 8, 12 ou 24 horas.")
    cfg["intervalo_horas"] = int(cfg["intervalo_horas"])
    try:
        h, m = (int(x) for x in str(cfg["inicio"]).split(":"))
        if not (0 <= h < 24 and 0 <= m < 60):
            raise ValueError
    except ValueError:
        raise ValueError("Horário inicial inválido. Use HH:MM.") from None
    cfg["inicio"] = f"{h:02d}:{m:02d}"
    dias = sorted({int(d) for d in cfg["dias_semana"] or [] if 0 <= int(d) <= 6})
    if not dias:
        raise ValueError("Marque pelo menos um dia da semana.")
    cfg["dias_semana"] = dias
    try:
        ZoneInfo(str(cfg["fuso"]))
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"Fuso horário desconhecido: {cfg['fuso']}") from None
    limites = {"arquivos_completo_dias": (1, 365), "manter_todos_dias": (1, 365),
               "manter_diarios_dias": (1, 3650), "manter_semanais_dias": (1, 3650)}
    for campo, (minimo, maximo) in limites.items():
        valor = int(cfg[campo])
        if not minimo <= valor <= maximo:
            raise ValueError(f"Valor fora do intervalo em {campo}: use de {minimo} a {maximo}.")
        cfg[campo] = valor
    if not cfg["manter_todos_dias"] <= cfg["manter_diarios_dias"] <= cfg["manter_semanais_dias"]:
        raise ValueError("A retenção precisa crescer: todos ≤ um por dia ≤ um por semana.")
    if cfg["manter_outros"] not in (None, ""):
        cfg["manter_outros"] = max(1, min(1000, int(cfg["manter_outros"])))
    else:
        cfg["manter_outros"] = None
    return cfg


def config() -> dict[str, Any]:
    try:
        return normalizar(_ler_json(_pasta() / ARQ_CONFIG))
    except (OSError, RuntimeError, ValueError):
        return dict(PADRAO)


def salvar_config(dados: dict[str, Any]) -> dict[str, Any]:
    cfg = normalizar(dados)
    _gravar_json(_pasta() / ARQ_CONFIG, cfg)
    return cfg


def estado() -> dict[str, Any]:
    try:
        return _ler_json(_pasta() / ARQ_ESTADO)
    except (OSError, RuntimeError):
        return {}


def _atualizar_estado(**campos: Any) -> None:
    caminho = _pasta() / ARQ_ESTADO
    _gravar_json(caminho, {**_ler_json(caminho), **campos})


def manter_outros(cfg: dict[str, Any]) -> int:
    return int(cfg.get("manter_outros") or settings.backup_reter or 30)


# ---------------------------------------------------------------------------
# Horários
# ---------------------------------------------------------------------------
def horarios_do_dia(cfg: dict[str, Any]) -> list[str]:
    h, m = (int(x) for x in cfg["inicio"].split(":"))
    inicio = h * 60 + m
    passo = cfg["intervalo_horas"] * 60
    minutos = sorted({(inicio + k * passo) % 1440 for k in range(24 // cfg["intervalo_horas"])})
    return [f"{x // 60:02d}:{x % 60:02d}" for x in minutos]


def _horarios_em(cfg: dict[str, Any], dia: date, fuso: ZoneInfo) -> list[datetime]:
    if dia.weekday() not in cfg["dias_semana"]:
        return []
    saida = []
    for hm in horarios_do_dia(cfg):
        h, m = (int(x) for x in hm.split(":"))
        saida.append(datetime(dia.year, dia.month, dia.day, h, m, tzinfo=fuso).astimezone(timezone.utc))
    return saida


def ultimo_horario(cfg: dict[str, Any], agora: datetime) -> datetime | None:
    fuso = ZoneInfo(cfg["fuso"])
    hoje = agora.astimezone(fuso).date()
    for atras in range(8):
        passados = [t for t in _horarios_em(cfg, hoje - timedelta(days=atras), fuso) if t <= agora]
        if passados:
            return max(passados)
    return None


def proximo_horario(cfg: dict[str, Any], agora: datetime) -> datetime | None:
    if not cfg["ativo"]:
        return None
    fuso = ZoneInfo(cfg["fuso"])
    hoje = agora.astimezone(fuso).date()
    for adiante in range(8):
        futuros = [t for t in _horarios_em(cfg, hoje + timedelta(days=adiante), fuso) if t > agora]
        if futuros:
            return min(futuros)
    return None


def _iso(valor: datetime | None) -> str | None:
    return valor.isoformat(timespec="seconds") if valor else None


def _data(valor: Any) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(valor))
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def pendente(cfg: dict[str, Any], est: dict[str, Any], agora: datetime) -> datetime | None:
    """O horário que está esperando para rodar, ou None."""
    if not cfg["ativo"]:
        return None
    alvo = ultimo_horario(cfg, agora)
    if alvo is None:
        return None
    feito = _data(est.get("ultimo_horario_feito"))
    if feito is not None and feito >= alvo:
        return None
    tentativa = _data(est.get("ultima_tentativa"))
    if tentativa is not None and tentativa >= alvo and (agora - tentativa).total_seconds() < REPETIR_FALHA:
        return None
    return alvo


# ---------------------------------------------------------------------------
# Retenção escalonada
# ---------------------------------------------------------------------------
def a_manter(cfg: dict[str, Any], datas: list[datetime], agora: datetime) -> set[int]:
    """Índices de `datas` (backups automáticos) que ficam."""
    fuso = ZoneInfo(cfg["fuso"])
    ordem = sorted(range(len(datas)), key=lambda i: datas[i], reverse=True)
    manter: set[int] = set(ordem[:1])  # o mais recente fica sempre
    dias_vistos: set[date] = set()
    semanas_vistas: set[tuple[int, int]] = set()
    for i in ordem:
        idade = (agora - datas[i]).total_seconds() / 86400
        local = datas[i].astimezone(fuso)
        if idade <= cfg["manter_todos_dias"]:
            manter.add(i)
        elif idade <= cfg["manter_diarios_dias"]:
            if local.date() not in dias_vistos:
                manter.add(i)
        elif idade <= cfg["manter_semanais_dias"]:
            semana = tuple(local.isocalendar()[:2])
            if semana not in semanas_vistas:
                manter.add(i)
        dias_vistos.add(local.date())
        semanas_vistas.add(tuple(local.isocalendar()[:2]))
    return manter


def aplicar_retencao(agora: datetime | None = None) -> dict[str, int]:
    """Apaga o que passou da política. Devolve quantos saíram de cada tipo."""
    from app.services import backup_arquivos, backup_service

    agora = agora or datetime.now(timezone.utc)
    cfg = config()
    pasta = _pasta()
    backups = backup_service.listar_backups()
    automaticos = [b for b in backups if b.get("motivo") == "automatico" and _data(b.get("criado_em"))]
    outros = [b for b in backups if b.get("motivo") != "automatico"]

    ficam = a_manter(cfg, [_data(b["criado_em"]) for b in automaticos], agora)
    sair = [b for i, b in enumerate(automaticos) if i not in ficam]
    sair += outros[manter_outros(cfg):]  # listar_backups vem do mais novo para o mais antigo
    for b in sair:
        for caminho in (b.get("caminho"), b.get("caminho_meta")):
            if caminho and os.path.exists(caminho):
                try:
                    os.unlink(caminho)
                except OSError:
                    log.warning("Backup: não foi possível apagar %s", caminho)

    # Arquivos: uma cadeia sai inteira quando já existe um completo mais novo,
    # nenhum backup do banco que ficou aponta para ela e o mais novo dela
    # passou do horizonte da retenção.
    restantes = backup_service.listar_backups()
    usados = {b.get("arquivos") for b in restantes if b.get("arquivos")}
    cadeias: dict[str, list[dict[str, Any]]] = {}
    for meta in backup_arquivos.listar(pasta):
        cadeias.setdefault(meta.get("base") or meta["arquivo"], []).append(meta)
    completos = sorted(cadeias)  # nomes começam pela data: ordem alfabética = cronológica
    horizonte = agora - timedelta(days=cfg["manter_semanais_dias"])
    arquivos_saidos = 0
    for base, membros in cadeias.items():
        if base == (completos[-1] if completos else None):
            continue
        mais_novo = max((_data(m.get("criado_em")) for m in membros), default=None)
        if any(m["arquivo"] in usados for m in membros) or mais_novo is None or mais_novo > horizonte:
            continue
        for meta in membros:
            backup_arquivos.excluir(pasta, meta)
            arquivos_saidos += 1
    return {"banco": len(sair), "arquivos": arquivos_saidos}


# ---------------------------------------------------------------------------
# Execução
# ---------------------------------------------------------------------------
class _Trava:
    """Um backup automático por vez, também entre processos (arquivo na pasta)."""

    def __init__(self) -> None:
        self.caminho = _pasta() / ARQ_TRAVA
        self.ok = False

    def __enter__(self) -> _Trava:
        if not _trava_local.acquire(blocking=False):
            return self
        try:
            try:
                if time.time() - self.caminho.stat().st_mtime > TRAVA_VENCIDA:
                    self.caminho.unlink(missing_ok=True)
            except FileNotFoundError:
                pass
            fd = os.open(self.caminho, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            self.ok = True
        except FileExistsError:
            _trava_local.release()
        return self

    def __exit__(self, *_: Any) -> None:
        if self.ok:
            self.caminho.unlink(missing_ok=True)
            _trava_local.release()


def em_execucao() -> dict[str, Any]:
    return dict(_em_execucao)


def executar(*, origem: str = "agendado", arquivos_completo: bool = False,
             horario: datetime | None = None) -> dict[str, Any]:
    """Roda um backup automático agora: banco + arquivos, e depois a retenção."""
    from app.services import backup_arquivos, backup_service

    cfg = config()
    agora = datetime.now(timezone.utc)
    with _Trava() as trava:
        if not trava.ok:
            return {"ok": False, "mensagem": "Já existe um backup em andamento."}
        _em_execucao.update(inicio=_iso(agora), origem=origem)
        _atualizar_estado(ultima_tentativa=_iso(agora))
        try:
            arquivos = None
            if cfg["arquivos_ativo"]:
                arquivos = backup_arquivos.criar(_pasta(), completo_a_cada_dias=cfg["arquivos_completo_dias"],
                                                 forcar_completo=arquivos_completo)
            meta = backup_service.criar_backup(
                motivo="automatico", arquivos=arquivos["arquivo"] if arquivos else None, aplicar_retencao=False)
            saidos = aplicar_retencao()
        except Exception as exc:  # noqa: BLE001 — o motivo vai para a tela e o sino
            mensagem = str(exc) or type(exc).__name__
            log.exception("Backup automático falhou")
            _atualizar_estado(ultima_falha=_iso(datetime.now(timezone.utc)), falha_mensagem=mensagem[:500])
            return {"ok": False, "mensagem": mensagem}
        finally:
            _em_execucao.clear()
        fim = datetime.now(timezone.utc)
        campos: dict[str, Any] = {"ultimo_sucesso": _iso(fim), "ultimo_arquivo": meta["arquivo"],
                                  "duracao_s": round((fim - agora).total_seconds(), 1)}
        if horario is not None:
            campos["ultimo_horario_feito"] = _iso(horario)
        _atualizar_estado(**campos)
        log.info("Backup automático concluído: %s (%s)", meta["arquivo"], origem)
        return {"ok": True, "banco": meta, "arquivos": backup_arquivos.resumo(arquivos) if arquivos else None,
                "retencao": saidos}


def executar_em_segundo_plano(**kwargs: Any) -> bool:
    """Dispara `executar` numa thread. False se já houver um backup rodando."""
    if _em_execucao or _trava_local.locked():
        return False
    threading.Thread(target=executar, kwargs=kwargs, name="backup-manual", daemon=True).start()
    return True


# ---------------------------------------------------------------------------
# Situação para a tela, o painel e o sino
# ---------------------------------------------------------------------------
def situacao(agora: datetime | None = None) -> dict[str, Any]:
    agora = agora or datetime.now(timezone.utc)
    cfg = config()
    est = estado()
    sucesso = _data(est.get("ultimo_sucesso"))
    falha = _data(est.get("ultima_falha"))
    atrasado = False
    desde = _data(est.get("agendador_desde"))
    if cfg["ativo"] and desde is not None:
        # Atrasado: passou um horário inteiro, mais folga, sem nenhum sucesso.
        # Só conta horário depois que o agendador começou a rodar: logo após
        # instalar ou religar, ainda não houve chance de fazer o backup.
        anterior = ultimo_horario(cfg, agora - timedelta(hours=cfg["intervalo_horas"], minutes=30))
        atrasado = (anterior is not None and anterior >= desde + timedelta(seconds=CARENCIA_INICIO)
                    and (sucesso is None or sucesso < anterior))
    return {
        "config": cfg,
        "horarios": horarios_do_dia(cfg),
        "proximo": _iso(proximo_horario(cfg, agora)),
        "ultimo_sucesso": est.get("ultimo_sucesso"),
        "ultimo_arquivo": est.get("ultimo_arquivo"),
        "duracao_s": est.get("duracao_s"),
        "ultima_falha": est.get("ultima_falha") if falha and (sucesso is None or falha > sucesso) else None,
        "falha_mensagem": est.get("falha_mensagem") if falha and (sucesso is None or falha > sucesso) else None,
        "atrasado": atrasado,
        "em_execucao": em_execucao() or None,
        "manter_outros": manter_outros(cfg),
    }


# ---------------------------------------------------------------------------
# Laço
# ---------------------------------------------------------------------------
def _laco() -> None:
    log.info("Backup: agendador iniciado")
    try:
        if not estado().get("agendador_desde"):
            _atualizar_estado(agendador_desde=_iso(datetime.now(timezone.utc)))
    except (OSError, RuntimeError):
        log.warning("Backup: pasta de backups indisponível ao iniciar o agendador")
    if _parar.wait(CARENCIA_INICIO):
        return
    while not _parar.is_set():
        try:
            cfg = config()
            alvo = pendente(cfg, estado(), datetime.now(timezone.utc))
            if alvo is not None:
                executar(origem="agendado", horario=alvo)
        except Exception:  # noqa: BLE001
            log.exception("Backup: erro no agendador (segue no próximo ciclo)")
        _parar.wait(60)


def iniciar() -> None:
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    _parar.clear()
    _thread = threading.Thread(target=_laco, name="backup-agendador", daemon=True)
    _thread.start()


def parar() -> None:
    _parar.set()
