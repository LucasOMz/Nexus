"""`schema.sql` precisa criar o mesmo banco que os modelos.

O sistema cria as tabelas sozinho (`AUTO_CREATE_TABLES`), então ninguém percebe
quando o arquivo fica para trás: só descobre quem tenta usá-lo em um banco vazio.
Por isso ele é gerado (`python -m app.esquema_sql`) e estes testes cobram isso.
"""
from __future__ import annotations

import re
from pathlib import Path

from app.esquema_sql import gerar
from app.models.base import Base

SCHEMA = Path(__file__).resolve().parent.parent / "schema.sql"


def _sql() -> str:
    return SCHEMA.read_text(encoding="utf-8")


def _tabelas_do_sql() -> set[str]:
    return set(re.findall(r"CREATE TABLE(?: IF NOT EXISTS)? (\w+)", _sql()))


def _colunas_do_sql(tabela: str) -> set[str]:
    """As colunas declaradas num `CREATE TABLE`."""
    m = re.search(
        rf"CREATE TABLE(?: IF NOT EXISTS)? {tabela} \((.*?)\n\);",
        _sql(),
        re.S,
    )
    if not m:
        return set()
    colunas = set()
    for linha in m.group(1).split("\n"):
        limpa = linha.strip()
        if not limpa or limpa.startswith("--") or limpa.startswith("CONSTRAINT"):
            continue
        # Primeira palavra é o nome da coluna; o resto é tipo e modificadores.
        nome = limpa.split()[0]
        if nome.isidentifier():
            colunas.add(nome)
    return colunas


def test_o_arquivo_esta_em_dia_com_os_modelos():
    assert _sql() == gerar(), "O `schema.sql` ficou para trás. Rode: python -m app.esquema_sql"


def test_tem_todas_as_tabelas_dos_modelos_e_nenhuma_a_mais():
    assert _tabelas_do_sql() == set(Base.metadata.tables)


def test_nenhuma_tabela_aponta_para_outra_que_ainda_nao_existe():
    """Era assim que ele falhava em um banco vazio: `plantas` nem chegava a ser criada."""
    criadas: set[str] = set()
    for comando in _sql().split(";\n"):
        nova = re.search(r"CREATE TABLE (\w+)", comando)
        if nova:
            criadas.add(nova[1])
        faltando = set(re.findall(r"REFERENCES (\w+)", comando)) - criadas
        assert not faltando, f"{nova and nova[1]} aponta para {faltando}"


class TestEstruturaDoArquivo:
    def test_termina_com_commit(self):
        assert _sql().rstrip().endswith("COMMIT;")

    def test_as_novas_tabelas_entram_antes_do_commit(self):
        """Fora da transação, a instalação ficaria pela metade se algo
        falhasse no meio."""
        c = _sql()
        pos_commit = c.rfind("COMMIT;")
        for tabela in ("softwares", "licencas", "atribuicoes_licenca"):
            i = c.find(f"CREATE TABLE {tabela} (")
            assert i > 0 and i < pos_commit, f"{tabela} ficou fora da transação"

    def test_a_chave_nunca_e_gravada_em_claro(self):
        """A garantia que o esquema documentado também precisa carregar."""
        colunas = _colunas_do_sql("licencas")
        assert "chave" not in colunas, (
            "`schema.sql` declara uma coluna `chave` em claro — a chave de "
            "licença é um segredo e só pode existir cifrada"
        )
        assert {"chave_cifrada", "chave_versao", "chave_impressao", "chave_hash"} <= colunas
