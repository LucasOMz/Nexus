"""A integração com o OCS saiu: o inventário vem só do agente do Nexus.

Um banco que ainda tem o que sobrou dela (tabelas com a senha da integração e
colunas em `ativos_ti`) é limpo ao subir, e a limpeza pode rodar de novo sem erro.
"""
from __future__ import annotations

from sqlalchemy import create_engine, inspect, text

from app.database import _remover_residuos_do_ocs


def test_boot_apaga_os_restos_do_ocs(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'antigo.db'}")
    with engine.begin() as c:
        c.execute(text("CREATE TABLE ativos_ti (id INTEGER PRIMARY KEY, nome TEXT, ocs_id VARCHAR(40), ocs_ultimo_contato VARCHAR(40))"))
        c.execute(text("CREATE INDEX ix_ativos_ti_ocs_id ON ativos_ti (ocs_id)"))
        c.execute(text("INSERT INTO ativos_ti (nome, ocs_id) VALUES ('PC-01', '123')"))
        c.execute(text("CREATE TABLE ocs_config (id INTEGER PRIMARY KEY, ocs_senha TEXT)"))
        c.execute(text("CREATE TABLE ocs_sincronizacoes (id INTEGER PRIMARY KEY)"))

    feito = _remover_residuos_do_ocs(engine)

    insp = inspect(engine)
    assert {"ocs_config", "ocs_sincronizacoes"}.isdisjoint(insp.get_table_names())
    assert {c["name"] for c in insp.get_columns("ativos_ti")} == {"id", "nome"}
    assert set(feito) == {"ocs_config", "ocs_sincronizacoes", "ativos_ti.ocs_id", "ativos_ti.ocs_ultimo_contato"}
    with engine.connect() as c:
        assert c.execute(text("SELECT nome FROM ativos_ti")).scalar_one() == "PC-01", "os ativos continuam"

    # Segunda vez: nada a fazer.
    assert _remover_residuos_do_ocs(engine) == []
    engine.dispose()


def test_ativo_nao_tem_mais_campos_do_ocs():
    from app.models.software import SoftwareInstalado
    from app.models.ti import AtivoTI

    assert not [c for c in AtivoTI.__table__.columns.keys() if c.startswith("ocs")]
    assert SoftwareInstalado.__table__.c.origem.default.arg == "agente"
