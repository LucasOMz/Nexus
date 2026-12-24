"""O que não pode ir ao ar: páginas técnicas, versões soltas e anexos perigosos."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from app.models.core import Ativo, Manutencao
from tests.conftest import TestingSession

RAIZ = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("ambiente,publicadas", [("production", False), ("development", True)])
def test_paginas_tecnicas_so_fora_da_producao(ambiente, publicadas):
    env = {**os.environ, "ENV": ambiente, "DATABASE_URL": "postgresql+psycopg://u:p@localhost/x",
           "SECRET_KEY": "k" * 64, "QR_SECRET": "q" * 64, "REDIS_URL": "redis://localhost:6379/0"}
    codigo = "from app.main import app; print('ROTAS', app.docs_url, app.redoc_url, app.openapi_url)"
    r = subprocess.run([sys.executable, "-c", codigo], cwd=RAIZ, env=env, capture_output=True, text=True, timeout=60)
    assert "ROTAS" in r.stdout, r.stderr[-800:]
    assert ("ROTAS None None None" in r.stdout) is not publicadas


def test_imagem_docker_usa_versoes_fixas():
    fixas = {n.lower().replace("_", "-") for n in
             re.findall(r"^([\w.-]+)==[\w.]+$", (RAIZ / "constraints.txt").read_text(), re.M)}
    for arquivo in ("requirements.txt", "requirements-snmp.txt"):
        for linha in (RAIZ / arquivo).read_text(encoding="utf-8-sig").splitlines():
            nome = re.match(r"[A-Za-z][\w.-]*", linha)
            if nome:
                assert nome[0].lower().replace("_", "-") in fixas, f"{nome[0]} sem versão em constraints.txt"
    if (dockerfile := RAIZ / "Dockerfile").exists():
        for linha in re.findall(r"pip install.*", dockerfile.read_text()):
            assert "-c constraints.txt" in linha


_SCRIPT = b"<html><script>alert(1)</script></html>"
_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>'


@pytest.mark.parametrize("nome,conteudo,tipo", [
    ("pagina.html", _SCRIPT, "text/html"),
    ("desenho.svg", _SVG, "image/svg+xml"),
    ("foto.png", _SCRIPT, "image/png"),
    ("foto.png", _SVG, "image/png"),
    ("relatorio.pdf", _SCRIPT, "application/pdf"),
    ("relatorio.pdf", b"%PDF-1.7\n" + _SCRIPT, "application/pdf"),
    ("nota.pdf.exe", b"MZ\x90\x00" + b"\0" * 64, "application/pdf"),
    ("texto.txt", b"MZ\x90\x00" + b"\0" * 64, "text/plain"),
    ("rotina.php", b"<?php system($_GET['c']);", "image/png"),
])
def test_anexo_perigoso_e_recusado(client, auth_headers, onde, nome, conteudo, tipo):
    for destino in onde:
        r = client.post(destino, headers=auth_headers, files={"file": (nome, conteudo, tipo)})
        assert r.status_code == 400, (destino, r.text)


def test_anexo_e_baixado_sem_executar_nem_escapar_da_pasta(client, auth_headers, onde):
    """HTML dentro de um .txt é texto: baixa como arquivo, nunca abre como página."""
    for destino in onde:
        r = client.post(destino, headers=auth_headers, files={"file": ("../../fuga.txt", _SCRIPT, "text/html")})
        assert r.status_code in (200, 201), r.text
        assert r.json()["nome_arquivo"] == "fuga.txt"
        b = client.get(f"{destino}/{r.json()['id']}/download", headers=auth_headers)
        assert b.status_code == 200 and b.content == _SCRIPT
        assert b.headers["content-type"].startswith("text/plain")
        assert b.headers["content-disposition"].startswith("attachment")
        assert b.headers["x-content-type-options"] == "nosniff"
        assert client.get(f"{destino}/{r.json()['id']}/download").status_code == 401


@pytest.fixture
def onde(client, tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "media_dir", str(tmp_path))
    with TestingSession.begin() as db:
        ativo = Ativo(planta_id=1, patrimonio="ANX-1", numero_serie="ANX-S", modelo="M", dominio="ti", status="estoque")
        db.add(ativo)
        db.flush()
        manut = Manutencao(ativo_id=ativo.id, descricao="x", status="aberta")
        db.add(manut)
        db.flush()
        return [f"/api/v1/ativos/{ativo.id}/anexos", f"/api/v1/manutencoes/{manut.id}/anexos"]
