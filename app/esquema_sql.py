"""Gera o `schema.sql` a partir dos modelos: o mesmo banco que o Nexus cria sozinho.

    python -m app.esquema_sql

Serve a quem prefere aplicar o esquema à mão (`AUTO_CREATE_TABLES=false`).
O arquivo não se edita: muda-se o modelo e gera-se de novo. Um teste compara os dois.
"""
from __future__ import annotations

import re
from itertools import groupby
from pathlib import Path

from sqlalchemy import create_mock_engine
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

import app.models  # noqa: F401 - registra todas as tabelas
from app.models.base import Base

ARQUIVO = Path(__file__).resolve().parent.parent / "schema.sql"

CABECALHO = """\
-- =====================================================================
-- Nexus: estrutura do banco para PostgreSQL 16
--
-- Para um banco VAZIO, quando AUTO_CREATE_TABLES=false:
--   psql -v ON_ERROR_STOP=1 -U estoque -d estoque -f schema.sql
--
-- Com AUTO_CREATE_TABLES=true (o padrão) não precisa: o Nexus cria e
-- atualiza as tabelas sozinho.
--
-- Gerado dos modelos. Não edite: rode  python -m app.esquema_sql
-- =====================================================================
"""


def _descricoes() -> dict[str, str]:
    """A primeira linha da explicação de cada modelo."""
    return {m.local_table.name: m.class_.__doc__.strip().splitlines()[0]
            for m in Base.registry.mappers if m.class_.__doc__ and not m.class_.__doc__.startswith(m.class_.__name__ + "(")}


def _tipo(comando: str) -> str:
    return "tabela" if "CREATE TABLE" in comando else comando.removeprefix("CREATE UNIQUE ").removeprefix("CREATE ").split()[0]


def gerar() -> str:
    descricoes, partes = _descricoes(), []

    def receber(comando, *_, **__) -> None:
        texto = str(comando.compile(dialect=postgresql.dialect()))
        texto = "\n".join(re.sub(r"^\t", "    ", linha).rstrip() for linha in texto.strip().splitlines())
        sobre = descricoes.get(comando.element.name) if isinstance(comando, CreateTable) else None
        partes.append((f"-- {sobre}\n" if sobre else "") + texto + ";")

    # `create_all` já resolve a ordem, os tipos (enum), os índices e as referências circulares.
    Base.metadata.create_all(create_mock_engine("postgresql+psycopg://", receber), checkfirst=False)
    # Índices de uma tabela e referências vêm em ordem variável: em ordem alfabética, o arquivo só muda quando o modelo muda.
    em_ordem = [p for tipo, grupo in groupby(partes, _tipo) for p in (grupo if tipo == "tabela" else sorted(grupo))]
    return "\n\n".join([CABECALHO + "\nBEGIN;", *em_ordem, "COMMIT;\n"])


if __name__ == "__main__":
    ARQUIVO.write_text(gerar(), encoding="utf-8", newline="\n")
    print(f"{ARQUIVO.name}: {len(Base.metadata.tables)} tabelas")
