"""Conexão do pg_dump a partir da DATABASE_URL e limpeza quando ele falha."""
from __future__ import annotations

import subprocess

import pytest

from app.config import settings
from app.services import backup_service


def test_senha_codificada_e_ssl_chegam_ao_pg_dump(monkeypatch):
    monkeypatch.setattr(settings, "database_url",
                        "postgresql+psycopg://nexus:P%40ss%232026%2F@10.0.0.50:5433/dados?sslmode=require")
    env = backup_service._pg_env()
    assert env["PGPASSWORD"] == "P@ss#2026/"
    assert (env["PGUSER"], env["PGHOST"], env["PGPORT"], env["PGDATABASE"]) == ("nexus", "10.0.0.50", "5433", "dados")
    assert env["PGSSLMODE"] == "require"


@pytest.mark.parametrize("falha", ["erro", "tempo"])
def test_dump_que_falha_nao_deixa_arquivo(monkeypatch, tmp_path, falha):
    monkeypatch.setattr(settings, "backup_dir", str(tmp_path))
    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://a:b@localhost:1/c")
    monkeypatch.setattr(backup_service, "_eh_sqlite", lambda: False)

    def pg_dump(comando, **_):
        open(comando[-1], "w").close()
        if falha == "tempo":
            raise subprocess.TimeoutExpired(comando, 600)
        return subprocess.CompletedProcess(comando, 1, "", "sem conexão")

    monkeypatch.setattr(backup_service.subprocess, "run", pg_dump)
    with pytest.raises((RuntimeError, subprocess.TimeoutExpired)):
        backup_service.criar_backup()
    assert list(tmp_path.iterdir()) == []
