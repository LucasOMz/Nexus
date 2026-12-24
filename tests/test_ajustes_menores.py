"""Valor recusado pelo banco é erro de quem enviou, e a verificação do backup funciona."""
from __future__ import annotations

import subprocess
import sys

import pytest
from sqlalchemy.exc import DataError

from app.services import backup_service
from scripts import verificar_backup


def test_valor_recusado_pelo_banco_vira_400(client, auth_headers, monkeypatch):
    # O SQLite dos testes aceita o que o PostgreSQL recusa: simula a recusa.
    def recusar(*_a, **_k):
        raise DataError("SELECT 1", {}, Exception("NUL (0x00) characters"))
    monkeypatch.setattr("app.routers.manutencoes._buscar_manutencao", recusar)
    r = client.get("/api/v1/manutencoes/1", headers=auth_headers)
    assert r.status_code == 400
    assert "não é válido" in r.json()["detail"] and "NUL" not in r.text


@pytest.fixture
def pasta(tmp_path, monkeypatch):
    chamadas = {}

    def criar(motivo, *, aplicar_retencao=True):
        chamadas["retencao"] = aplicar_retencao
        (tmp_path / "backup_x.dump").write_bytes(b"d" * 5000)
        (tmp_path / "backup_x.json").write_text("{}")
        return {"arquivo": "backup_x.dump"}

    (tmp_path / "backup_antigo.dump").write_bytes(b"real")
    monkeypatch.setattr(backup_service, "pasta_backups", lambda: tmp_path)
    monkeypatch.setattr(backup_service, "criar_backup", criar)
    monkeypatch.setattr(backup_service, "_eh_sqlite", lambda: True)
    monkeypatch.setattr(sys, "argv", ["verificar_backup.py"])
    return tmp_path, chamadas


@pytest.mark.parametrize("valido,codigo", [(True, 0), (False, 1)])
def test_verificacao_confere_o_arquivo_certo_e_limpa(pasta, monkeypatch, valido, codigo):
    tmp_path, chamadas = pasta
    nomes = []
    monkeypatch.setattr(backup_service, "validar_backup",
                        lambda nome: nomes.append(nome) or {"ok": valido, "resumo": {"ativos": 1}, "mensagem": "x"})
    assert verificar_backup.main() == codigo
    assert nomes == ["backup_x.dump"]
    # O teste não pode empurrar para fora, nem apagar, um backup de verdade.
    assert chamadas["retencao"] is False
    assert [p.name for p in tmp_path.iterdir()] == ["backup_antigo.dump"]


def test_verificacao_tem_ajuda():
    r = subprocess.run([sys.executable, verificar_backup.__file__, "--help"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "--manter" in r.stdout
