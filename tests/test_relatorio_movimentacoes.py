"""O relatório pronto de Movimentações mostra nomes em Origem e Destino, e não números."""
from __future__ import annotations

import csv
import io

from app.models.core import Ativo, Localizacao, Movimentacao, Usuario
from app.routers import relatorios
from tests.conftest import TestingSession


def _linhas(client, headers):
    r = client.get("/api/v1/relatorios/movimentacoes", headers=headers)
    assert r.status_code == 200, r.text
    return {linha["Observações"]: (linha["Origem"], linha["Destino"])
            for linha in csv.DictReader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";")}


def test_origem_e_destino_com_nomes(client, auth_headers, monkeypatch):
    with TestingSession() as db:
        db.add_all([Localizacao(id=71, nome="Almoxarifado"), Localizacao(id=72, nome="Sala 2"),
                    Usuario(id=71, nome="Maria Souza", email="maria@empresa.example", senha_hash="x", papel="tecnico"),
                    Usuario(id=72, nome="João Lima", email="joao@empresa.example", senha_hash="x", papel="tecnico"),
                    Ativo(id=71, dominio="ti", status="em_uso", patrimonio="PAT-71", numero_serie="SN-71")])
        db.flush()
        db.add_all([
            Movimentacao(tipo="transferencia", ativo_id=71, origem_localizacao_id=71, destino_localizacao_id=72, observacoes="salas"),
            Movimentacao(tipo="atribuicao", ativo_id=71, origem_usuario_id=71, destino_usuario_id=72, observacoes="pessoas"),
            Movimentacao(tipo="atribuicao", ativo_id=71, destino_usuario_id=72, destino_localizacao_id=72, observacoes="os dois"),
            Movimentacao(tipo="entrada", ativo_id=71, observacoes="nada"),
        ])
        db.commit()

    assert _linhas(client, auth_headers) == {
        "salas": ("Almoxarifado", "Sala 2"), "pessoas": ("Maria Souza", "João Lima"),
        "os dois": ("", "João Lima · Sala 2"), "nada": ("", ""),
    }

    monkeypatch.setattr(relatorios, "so_dados_basicos", lambda _: True)
    assert _linhas(client, auth_headers)["os dois"] == ("", "Sala 2")
    assert _linhas(client, auth_headers)["pessoas"] == ("", "")
