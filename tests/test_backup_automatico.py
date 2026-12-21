"""Backup automático: horários, retenção escalonada, arquivos incrementais e tela.

O banco dos testes é SQLite em memória (sem arquivo para copiar), então o dump
do banco é simulado onde precisa; o resto roda de verdade numa pasta temporária.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from app.config import settings
from app.services import avisos, backup_agendamento, backup_arquivos, backup_service

API = "/api/v1"
SP = timezone(timedelta(hours=-3))


@pytest.fixture()
def pastas(tmp_path, monkeypatch):
    backups = tmp_path / "backups"
    media = tmp_path / "media"
    media.mkdir()
    monkeypatch.setattr(settings, "backup_dir", str(backups))
    monkeypatch.setattr(settings, "media_dir", str(media))
    backups.mkdir()
    return backups, media


def _cfg(**campos):
    return backup_agendamento.normalizar(campos)


# ---------------------------------------------------------------------------
# Horários
# ---------------------------------------------------------------------------
def test_tres_vezes_por_dia_a_partir_das_duas():
    assert backup_agendamento.horarios_do_dia(_cfg(intervalo_horas=8, inicio="02:00")) == ["02:00", "10:00", "18:00"]
    assert backup_agendamento.horarios_do_dia(_cfg(intervalo_horas=24, inicio="23:30")) == ["23:30"]


def test_horarios_seguem_o_fuso_e_os_dias_da_semana():
    cfg = _cfg(intervalo_horas=8, inicio="02:00", dias_semana=[0, 1, 2, 3, 4])  # seg a sex
    sexta_19h = datetime(2026, 12, 18, 19, 0, tzinfo=SP)
    assert backup_agendamento.ultimo_horario(cfg, sexta_19h) == datetime(2026, 12, 18, 18, 0, tzinfo=SP)
    # Sábado e domingo ficam de fora: o próximo é segunda às 02:00 (05:00 UTC).
    assert backup_agendamento.proximo_horario(cfg, sexta_19h) == datetime(2026, 12, 21, 5, 0, tzinfo=timezone.utc)


def test_horario_perdido_roda_uma_vez_e_falha_tenta_de_novo_em_30_min():
    cfg = _cfg(intervalo_horas=8, inicio="02:00")
    agora = datetime(2026, 12, 18, 11, 0, tzinfo=SP)
    alvo = datetime(2026, 12, 18, 10, 0, tzinfo=SP)
    assert backup_agendamento.pendente(cfg, {}, agora) == alvo
    feito = {"ultimo_horario_feito": alvo.isoformat()}
    assert backup_agendamento.pendente(cfg, feito, agora) is None
    falhou = {"ultima_tentativa": (agora - timedelta(minutes=10)).isoformat()}
    assert backup_agendamento.pendente(cfg, falhou, agora) is None
    falhou = {"ultima_tentativa": (agora - timedelta(minutes=40)).isoformat()}
    assert backup_agendamento.pendente(cfg, falhou, agora) == alvo
    assert backup_agendamento.pendente(_cfg(ativo=False), {}, agora) is None


def test_configuracao_invalida_e_recusada():
    for campos in ({"intervalo_horas": 5}, {"inicio": "25:00"}, {"dias_semana": []},
                   {"manter_todos_dias": 40, "manter_diarios_dias": 30}, {"fuso": "Lua/Base"}):
        with pytest.raises(ValueError):
            _cfg(**campos)


# ---------------------------------------------------------------------------
# Retenção escalonada
# ---------------------------------------------------------------------------
def test_retencao_escalonada_de_3_por_dia_em_90_dias():
    cfg = _cfg(manter_todos_dias=7, manter_diarios_dias=30, manter_semanais_dias=90)
    agora = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
    datas = [agora - timedelta(hours=8 * i) for i in range(3 * 120)]  # 120 dias, 3 por dia
    ficam = backup_agendamento.a_manter(cfg, datas, agora)
    idades = sorted((agora - datas[i]).days for i in ficam)
    assert len([d for d in idades if d < 7]) == 21           # tudo da última semana
    assert len({d for d in idades if 7 < d <= 29}) == len([d for d in idades if 7 < d <= 29])  # 1 por dia
    assert max(idades) <= 90                                  # nada além de 90 dias
    assert 50 <= len(ficam) <= 60                             # ~53 cópias no lugar de 270


def _backup_falso(pasta: Path, quando: datetime, motivo: str, arquivos: str | None = None) -> str:
    base = f"backup_{quando.strftime('%Y-%m-%d_%H%M%S')}_{motivo}"
    (pasta / f"{base}.db").write_bytes(b"x")
    (pasta / f"{base}.json").write_text(json.dumps({
        "arquivo": f"{base}.db", "criado_em": quando.isoformat(), "motivo": motivo, "arquivos": arquivos}))
    return f"{base}.db"


def test_aplicar_retencao_separa_automaticos_dos_manuais(pastas, monkeypatch):
    backups, _ = pastas
    agora = datetime.now(timezone.utc)
    for i in range(3 * 40):
        _backup_falso(backups, agora - timedelta(hours=8 * i, minutes=1), "automatico")
    for i in range(5):
        _backup_falso(backups, agora - timedelta(days=i, minutes=7), "manual")
    backup_agendamento.salvar_config({"manter_outros": 3})
    saidos = backup_agendamento.aplicar_retencao(agora)
    restantes = backup_service.listar_backups()
    assert len([b for b in restantes if b["motivo"] == "manual"]) == 3
    assert saidos["banco"] == 2 + (3 * 40 - len([b for b in restantes if b["motivo"] == "automatico"]))
    assert max(agora - datetime.fromisoformat(b["criado_em"]) for b in restantes) <= timedelta(days=90)


# ---------------------------------------------------------------------------
# Fotos, termos e anexos
# ---------------------------------------------------------------------------
def _escrever(media: Path, rel: str, conteudo: str) -> None:
    caminho = media / rel
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(conteudo, encoding="utf-8")


def test_completo_incremental_e_restauracao_de_cada_ponto(pastas):
    backups, media = pastas
    _escrever(media, "fotos/a.jpg", "A1")
    _escrever(media, "termos/t1.pdf", "T1")
    completo = backup_arquivos.criar(backups)
    assert completo["tipo"] == "completo" and completo["incluidos"] == 2

    time.sleep(0.02)
    _escrever(media, "fotos/a.jpg", "A2 alterada")
    _escrever(media, "fotos/b.jpg", "B1")
    (media / "termos/t1.pdf").unlink()
    inc = backup_arquivos.criar(backups)
    assert inc["tipo"] == "incremental" and inc["base"] == completo["arquivo"]
    assert inc["incluidos"] == 2 and inc["removidos"] == ["termos/t1.pdf"]

    # Volta ao ponto do completo: a.jpg antiga, t1 de volta, b.jpg some.
    backup_arquivos.restaurar(backups, completo["arquivo"])
    assert (media / "fotos/a.jpg").read_text(encoding="utf-8") == "A1"
    assert (media / "termos/t1.pdf").exists() and not (media / "fotos/b.jpg").exists()

    # E ao ponto do incremental.
    backup_arquivos.restaurar(backups, inc["arquivo"])
    assert (media / "fotos/a.jpg").read_text(encoding="utf-8") == "A2 alterada"
    assert (media / "fotos/b.jpg").exists() and not (media / "termos/t1.pdf").exists()


def test_completo_volta_depois_do_prazo(pastas):
    backups, media = pastas
    _escrever(media, "x.png", "1")
    primeiro = backup_arquivos.criar(backups)
    meta = backups / primeiro["arquivo"].replace(".tar", ".json")
    dados = json.loads(meta.read_text())
    dados["criado_em"] = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
    meta.write_text(json.dumps(dados))
    assert backup_arquivos.criar(backups, completo_a_cada_dias=30)["tipo"] == "completo"


def test_cadeia_quebrada_nao_restaura(pastas):
    backups, media = pastas
    _escrever(media, "x.png", "1")
    completo = backup_arquivos.criar(backups)
    _escrever(media, "y.png", "2")
    inc = backup_arquivos.criar(backups)
    (backups / completo["arquivo"]).unlink()
    assert not backup_arquivos.cadeia_ok(backups, inc["arquivo"])
    with pytest.raises(FileNotFoundError):
        backup_arquivos.restaurar(backups, inc["arquivo"])


# ---------------------------------------------------------------------------
# Execução e situação
# ---------------------------------------------------------------------------
def _dump_falso(pasta: Path):
    def criar(motivo="manual", *, arquivos=None, aplicar_retencao=True):
        nome = _backup_falso(pasta, datetime.now(timezone.utc), motivo, arquivos)
        return json.loads((pasta / nome.replace(".db", ".json")).read_text())
    return criar


def test_executar_grava_banco_e_arquivos_ligados(pastas, monkeypatch):
    backups, media = pastas
    _escrever(media, "fotos/a.jpg", "A")
    monkeypatch.setattr(backup_service, "criar_backup", _dump_falso(backups))
    horario = datetime.now(timezone.utc).replace(microsecond=0)
    r = backup_agendamento.executar(horario=horario)
    assert r["ok"], r
    assert r["banco"]["arquivos"] == r["arquivos"]["arquivo"]
    sit = backup_agendamento.situacao()
    assert sit["ultimo_sucesso"] and not sit["ultima_falha"]
    assert backup_agendamento.estado()["ultimo_horario_feito"] == horario.isoformat()


def test_falha_aparece_na_situacao_e_no_sino(pastas, monkeypatch):
    def quebra(*_a, **_k):
        raise RuntimeError("pg_dump falhou: disco cheio")
    monkeypatch.setattr(backup_service, "criar_backup", quebra)
    assert not backup_agendamento.executar()["ok"]
    sit = backup_agendamento.situacao()
    assert "disco cheio" in sit["falha_mensagem"]

    monkeypatch.setattr("app.core.permissoes.eh_admin", lambda u: True)
    itens = avisos._backup(object())
    assert itens and itens[0]["nivel"] == "erro" and "disco cheio" in itens[0]["detalhe"]


def test_um_backup_por_vez(pastas):
    with backup_agendamento._Trava() as primeira:
        assert primeira.ok
        assert backup_agendamento.executar()["mensagem"] == "Já existe um backup em andamento."


# ---------------------------------------------------------------------------
# Tela
# ---------------------------------------------------------------------------
def test_tela_salva_e_mostra_o_agendamento(pastas, client, auth_headers):
    r = client.get(f"{API}/admin/backups/agendamento", headers=auth_headers)
    assert r.status_code == 200 and r.json()["config"]["intervalo_horas"] == 8
    corpo = {**r.json()["config"], "intervalo_horas": 12, "inicio": "01:30", "manter_outros": 10}
    r = client.put(f"{API}/admin/backups/agendamento", json=corpo, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["horarios"] == ["01:30", "13:30"]
    assert json.loads((pastas[0] / "agendamento.json").read_text())["manter_outros"] == 10
    corpo["intervalo_horas"] = 7
    assert client.put(f"{API}/admin/backups/agendamento", json=corpo, headers=auth_headers).status_code == 422
    painel = client.get(f"{API}/admin/backups", headers=auth_headers).json()
    assert painel["status"]["agendamento"]["config"]["inicio"] == "01:30"


# ---------------------------------------------------------------------------
# Estrutura
# ---------------------------------------------------------------------------
def test_diferencas_de_estrutura_de_um_backup_antigo():
    from app.models import Base

    estrutura = {t: {c.name for c in tab.columns} for t, tab in Base.metadata.tables.items()}
    del estrutura["dispositivos_agente"]                 # surgiu depois do backup
    estrutura["ativos"].discard("forma_aquisicao")       # coluna nova
    estrutura["tabela_que_saiu"] = {"id"}                # o sistema não usa mais
    estrutura["ocs_hardware"] = {"id"}                   # removida de propósito
    d = backup_service.diferencas_de_estrutura(estrutura)
    assert "dispositivos_agente" in d["criadas_vazias"]
    assert "ativos.forma_aquisicao" in d["colunas_novas"]
    assert d["sem_uso"] == ["tabela_que_saiu"] and d["removidas"] == ["ocs_hardware"]


def test_mudancas_de_estrutura_detecta_coluna_e_tabela_novas(tmp_path):
    from app.database import mudancas_de_estrutura

    engine = create_engine(f"sqlite:///{tmp_path / 'antigo.db'}")
    assert mudancas_de_estrutura(engine) == {"tabelas": [], "colunas": []}  # banco novo: nada a proteger
    with engine.begin() as con:
        con.execute(text("create table ativos (id integer primary key, patrimonio varchar)"))
    mudancas = mudancas_de_estrutura(engine)
    assert "usuarios" in mudancas["tabelas"] and "ativos.numero_serie" in mudancas["colunas"]
    engine.dispose()
    os.remove(tmp_path / "antigo.db")


def test_atraso_so_conta_depois_que_o_agendador_comecou(pastas):
    agora = datetime.now(timezone.utc)
    assert not backup_agendamento.situacao(agora)["atrasado"]  # instalação nova: ainda não houve chance
    backup_agendamento._atualizar_estado(agendador_desde=(agora - timedelta(days=2)).isoformat())
    assert backup_agendamento.situacao(agora)["atrasado"]
    backup_agendamento._atualizar_estado(ultimo_sucesso=agora.isoformat())
    assert not backup_agendamento.situacao(agora)["atrasado"]
