"""Backup das fotos, termos e anexos (a pasta `media/`), completo e incremental.

## Por que incremental aqui, e não no banco

O banco cabe inteiro num dump compactado de poucas dezenas de MB, e restaurar
um dump completo é um passo só. Já a pasta `media/` cresce com cada foto e PDF
e quase não muda de um dia para o outro: copiar tudo três vezes por dia
gastaria disco à toa.

## Como funciona

* **Completo** — um `.tar` com todos os arquivos da pasta.
* **Incremental** — um `.tar` só com o que é novo ou mudou desde o backup
  anterior da mesma cadeia, mais a lista do que foi apagado.

Cada backup grava ao lado um `.json` com o **estado inteiro** da pasta naquele
momento (caminho → tamanho e data de modificação). É ele que diz o que mudou
na próxima vez e quais arquivos devem existir ao restaurar aquele ponto.

Uma cadeia é um completo seguido dos incrementais que partem dele. Restaurar
um ponto aplica o completo e os incrementais até aquele ponto, e depois apaga o
que não existia naquele momento.

Fotos e PDFs já vêm comprimidos: o `.tar` vai sem gzip, que só gastaria
processador para ganhar quase nada.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import settings

PREFIXO = "arquivos_"
_NOME = re.compile(r"arquivos_[0-9_-]+_(completo|incremental)\.tar")


def pasta_media() -> Path:
    return Path(os.path.abspath(settings.media_dir))


def _agora_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _estado_atual(origem: Path) -> dict[str, list[int]]:
    """Caminho relativo → [tamanho, mtime em ns] de cada arquivo da pasta."""
    estado: dict[str, list[int]] = {}
    if not origem.exists():
        return estado
    for raiz, _dirs, arquivos in os.walk(origem):
        for nome in arquivos:
            caminho = Path(raiz) / nome
            try:
                info = caminho.stat()
            except OSError:
                continue  # apagado durante a varredura: entra no próximo backup
            estado[caminho.relative_to(origem).as_posix()] = [info.st_size, info.st_mtime_ns]
    return estado


def listar(pasta: Path) -> list[dict[str, Any]]:
    """Backups de arquivos da pasta, do mais antigo para o mais novo."""
    itens = []
    for meta_path in pasta.glob(f"{PREFIXO}*.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(meta, dict) or not _NOME.fullmatch(str(meta.get("arquivo", ""))):
            continue
        tar = pasta / meta["arquivo"]
        meta["existe"] = tar.exists()
        meta["caminho_meta"] = str(meta_path)
        itens.append(meta)
    itens.sort(key=lambda m: m.get("criado_em", ""))
    return itens


def resumo(meta: dict[str, Any]) -> dict[str, Any]:
    """Metadados sem o estado completo da pasta (que pode ter milhares de linhas)."""
    return {k: v for k, v in meta.items() if k not in ("estado", "caminho_meta")}


def criar(pasta: Path, *, completo_a_cada_dias: int = 30, forcar_completo: bool = False) -> dict[str, Any]:
    """Cria o próximo backup de arquivos: completo se for a vez, senão incremental."""
    origem = pasta_media()
    estado = _estado_atual(origem)
    existentes = [m for m in listar(pasta) if m.get("existe")]
    anterior = existentes[-1] if existentes else None
    ultimo_completo = next((m for m in reversed(existentes) if m.get("tipo") == "completo"), None)

    completo = forcar_completo or anterior is None or ultimo_completo is None
    if not completo and ultimo_completo is not None:
        try:
            idade = datetime.now(timezone.utc) - datetime.fromisoformat(ultimo_completo["criado_em"])
            completo = idade.total_seconds() >= max(1, completo_a_cada_dias) * 86400
        except (KeyError, ValueError):
            completo = True

    if completo:
        incluir = sorted(estado)
        removidos: list[str] = []
        base = None
    else:
        antes = anterior.get("estado") or {}
        incluir = sorted(p for p, info in estado.items() if antes.get(p) != info)
        removidos = sorted(p for p in antes if p not in estado)
        base = anterior.get("base") or anterior["arquivo"]

    tipo = "completo" if completo else "incremental"
    nome = f"{PREFIXO}{datetime.now().strftime('%Y-%m-%d_%H%M%S')}_{tipo}.tar"
    destino = pasta / nome
    parcial = destino.with_suffix(".tar.parcial")
    with tarfile.open(parcial, "w") as tar:
        for rel in incluir:
            caminho = origem / rel
            try:
                tar.add(caminho, arcname=rel, recursive=False)
            except OSError:
                continue  # sumiu entre a varredura e a cópia
    os.replace(parcial, destino)

    meta = {
        "arquivo": nome,
        "tipo": tipo,
        "base": None if completo else base,
        "anterior": None if completo else anterior["arquivo"],
        "criado_em": _agora_iso(),
        "incluidos": len(incluir),
        "removidos": removidos,
        "total_arquivos": len(estado),
        "total_bytes": sum(v[0] for v in estado.values()),
        "tamanho_bytes": destino.stat().st_size,
        "estado": estado,
    }
    destino.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return meta


def _cadeia(pasta: Path, nome: str) -> list[dict[str, Any]]:
    """Completo + incrementais necessários para chegar ao ponto `nome`."""
    todos = {m["arquivo"]: m for m in listar(pasta)}
    alvo = todos.get(os.path.basename(nome))
    if alvo is None:
        raise FileNotFoundError(f"Backup de arquivos não encontrado: {nome}")
    cadeia = [alvo]
    atual = alvo
    while atual.get("tipo") == "incremental":
        atual = todos.get(atual.get("anterior") or "")
        if atual is None:
            raise FileNotFoundError("A cadeia deste backup está incompleta: falta um backup de arquivos anterior.")
        cadeia.append(atual)
    cadeia.reverse()
    faltando = [m["arquivo"] for m in cadeia if not m.get("existe")]
    if faltando:
        raise FileNotFoundError(f"Arquivo de backup ausente: {', '.join(faltando)}")
    return cadeia


def cadeia_ok(pasta: Path, nome: str) -> bool:
    try:
        _cadeia(pasta, nome)
    except FileNotFoundError:
        return False
    return True


def restaurar(pasta: Path, nome: str) -> dict[str, Any]:
    """Deixa a pasta `media/` exatamente como estava no ponto `nome`.

    Monta o resultado numa pasta temporária ao lado dos backups e só depois
    copia para `media/`: um `.tar` corrompido no meio da cadeia não deixa a
    pasta pela metade.
    """
    cadeia = _cadeia(pasta, nome)
    alvo = cadeia[-1].get("estado") or {}
    destino = pasta_media()
    destino.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=pasta, prefix=".restaurando_arquivos_") as tmp:
        montagem = Path(tmp)
        for meta in cadeia:
            with tarfile.open(pasta / meta["arquivo"], "r") as tar:
                tar.extractall(montagem, filter="data")
        # Sobrou o que foi apagado depois do completo: fora.
        for rel in list(_estado_atual(montagem)):
            if rel not in alvo:
                (montagem / rel).unlink(missing_ok=True)

        copiados = 0
        for rel in alvo:
            origem = montagem / rel
            if not origem.exists():
                continue
            final = destino / rel
            final.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(origem, final)
            copiados += 1
        removidos = 0
        for rel in _estado_atual(destino):
            if rel not in alvo:
                (destino / rel).unlink(missing_ok=True)
                removidos += 1
    return {"arquivo": nome, "restaurados": copiados, "removidos": removidos}


def excluir(pasta: Path, meta: dict[str, Any]) -> None:
    for caminho in (pasta / meta["arquivo"], Path(meta.get("caminho_meta") or pasta / (meta["arquivo"][:-4] + ".json"))):
        try:
            caminho.unlink()
        except FileNotFoundError:
            pass
