"""Backup e restauração do banco de dados.

Suporta os dois bancos usados pelo sistema:

* **SQLite** (desenvolvimento) — cópia consistente via API de backup do próprio
  SQLite (segura mesmo com o sistema rodando).
* **PostgreSQL** (produção/Docker) — `pg_dump -Fc`, que é o formato correto
  (copiar o volume de dados cru pode gerar backup inconsistente).

Cada backup gera **dois arquivos** na pasta configurada (`BACKUP_DIR`, que pode
apontar para um compartilhamento de rede):

* `backup_<data>.<ext>` — o dump
* `backup_<data>.json`  — metadados (data, versão, motivo, resumo das tabelas)

A restauração segue sempre o mesmo rito: **valida em banco temporário** antes de
trocar, e faz um **backup automático do estado atual** antes de qualquer coisa.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app import __version__
from app.config import settings
from app.database import caminho_sqlite

# Campos que formam o "resumo" exibido na listagem/validação.
_TABELAS_RESUMO = [
    "usuarios", "ativos", "ativos_ti", "ativos_impressora", "ativos_smartphone", "ativos_infra", "linhas_moveis", "produtos",
    "movimentacoes", "manutencoes", "imagens", "dispositivos_impressao",
]
_TABELAS_OBRIGATORIAS = ["usuarios", "ativos", "categorias"]


def pasta_backups() -> Path:
    pasta = Path(settings.backup_path)
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def _pasta_gravavel() -> Path:
    try:
        pasta = pasta_backups()
        with tempfile.TemporaryFile(dir=pasta):
            pass
    except OSError as exc:
        raise RuntimeError(
            "Pasta de backups indisponível para gravação. No Docker, confira o caminho "
            "e as permissões de NEXUS_BACKUP_DIR no host."
        ) from exc
    return pasta


def _eh_sqlite() -> bool:
    return caminho_sqlite() is not None


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _nome_base(motivo: str) -> str:
    return f"backup_{datetime.now().strftime('%Y-%m-%d_%H%M%S')}_{motivo}"


def _tabelas_com_soft_delete() -> set[str]:
    """Nomes de tabela que têm a coluna `deleted_at`.

    ## Por que o resumo precisa disto

    O resumo contava `select count(*) from {tabela}` — **incluindo as linhas
    excluídas**. Quem apagou 5 das 8 fotos via o backup dizer "8 fotos": o
    número certo para quem olha a tela é **3**, e o backup parecia não ter
    capturado a exclusão.

    O dump **continua** trazendo as excluídas (é uma foto fiel, e restaurar
    deve devolver o estado exato, inclusive as marcas de exclusão). O que
    estava errado era o **número mostrado**.

    ## Por que consultar o schema, e não uma lista fixa

    Uma lista à mão ficaria desatualizada na primeira tabela nova com soft
    delete — e o erro voltaria em silêncio.
    """
    try:
        saida = subprocess.run(
            ["psql", "-tAc",
             "select table_name from information_schema.columns "
             "where column_name = 'deleted_at' and table_schema = 'public'"],
            capture_output=True, text=True, timeout=30, env=_pg_env(),
        )
        if saida.returncode == 0:
            return {linha.strip() for linha in saida.stdout.splitlines() if linha.strip()}
    except (OSError, subprocess.SubprocessError):
        pass
    return set()


def _resumo_sqlite(caminho: str) -> dict[str, int]:
    resumo: dict[str, int] = {}
    con = sqlite3.connect(caminho)
    try:
        nomes = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
        for tabela in _TABELAS_RESUMO:
            if tabela not in nomes:
                continue
            # Só as vivas: é o número que a tela mostra, e é o que a pessoa
            # espera ver no resumo do backup.
            tem_soft = any(
                r[1] == "deleted_at"
                for r in con.execute(f"pragma table_info({tabela})")  # noqa: S608
            )
            filtro = " where deleted_at is null" if tem_soft else ""
            resumo[tabela] = con.execute(
                f"select count(*) from {tabela}{filtro}"  # noqa: S608
            ).fetchone()[0]
    except sqlite3.Error:
        pass
    finally:
        con.close()
    return resumo


def _pg_env() -> dict[str, str]:
    """Variáveis do psql/pg_dump a partir da DATABASE_URL."""
    from sqlalchemy.engine import make_url

    env = dict(os.environ)
    # A mesma leitura que a conexão do sistema faz: decodifica `%40` e afins.
    url = make_url(settings.database_url)
    valores = {
        "PGUSER": url.username, "PGPASSWORD": url.password, "PGHOST": url.host,
        "PGPORT": str(url.port or 5432), "PGDATABASE": url.database,
    }
    # Banco gerenciado costuma exigir SSL, e o pg_dump precisa saber disso também.
    for opcao in ("sslmode", "sslrootcert", "sslcert", "sslkey"):
        valores[f"PG{opcao.upper()}"] = url.query.get(opcao)
    env.update({chave: str(valor) for chave, valor in valores.items() if valor})
    return env


def _resumo_postgres() -> dict[str, int]:
    resumo: dict[str, int] = {}
    com_soft = _tabelas_com_soft_delete()
    for tabela in _TABELAS_RESUMO:
        try:
            # Só as vivas — o dump traz as excluídas, mas o resumo é do que
            # está em uso agora.
            filtro = " where deleted_at is null" if tabela in com_soft else ""
            saida = subprocess.run(
                ["psql", "-tAc", f"select count(*) from {tabela}{filtro}"],
                capture_output=True, text=True, timeout=30, env=_pg_env(),
            )
            if saida.returncode == 0 and saida.stdout.strip().isdigit():
                resumo[tabela] = int(saida.stdout.strip())
        except (OSError, subprocess.SubprocessError):
            break
    return resumo


# ---------------------------------------------------------------------------
# Criar
# ---------------------------------------------------------------------------
def _baixa_prioridade(comando: list[str]) -> list[str]:
    """Roda o comando com prioridade baixa no Linux: o sistema sempre tem a preferência."""
    return ["nice", "-n", "10", *comando] if shutil.which("nice") else comando


def criar_backup(motivo: str = "manual", *, arquivos: str | None = None,
                 aplicar_retencao: bool = True) -> dict[str, Any]:
    """Cria um backup e devolve os metadados gravados.

    `arquivos` é o backup de fotos/termos/anexos feito junto (agendado ou
    manual), para a restauração poder trazer os dois do mesmo momento.
    """
    pasta = _pasta_gravavel()
    base = _nome_base(motivo)

    if _eh_sqlite():
        origem = caminho_sqlite() or ""

        # --- Banco sem arquivo não tem o que copiar ---------------------
        #
        # `sqlite3.connect("")` não falha: ele abre um banco **temporário
        # vazio**. O `.backup()` copia esse vazio e grava um arquivo com
        # sucesso — um backup de ZERO byte que parece legítimo.
        #
        # O efeito não é cosmético. A exclusão em lote exige backup antes de
        # apagar; com o backup "dando certo", ela apagaria sem ter cópia
        # nenhuma. Foi o que o CI apontou num teste que passava no Windows e
        # falhava no Linux — mesma causa, comportamento diferente.
        #
        # Aqui a regra é explícita: sem arquivo, sem backup. Quem chama
        # recebe o erro e decide — e a exclusão em lote recusa.
        if not origem or not Path(origem).exists():
            raise RuntimeError(
                "O banco atual não tem arquivo para copiar "
                "(SQLite em memória). Backup automático indisponível."
            )

        destino = pasta / f"{base}.db"
        # API de backup do SQLite: cópia consistente mesmo com o banco em uso.
        con_origem = sqlite3.connect(origem)
        con_destino = sqlite3.connect(str(destino))
        try:
            con_origem.backup(con_destino)
        finally:
            con_destino.close()
            con_origem.close()
        resumo = _resumo_sqlite(str(destino))
        tipo = "sqlite"
    else:
        destino = pasta / f"{base}.dump"
        try:
            proc = subprocess.run(
                _baixa_prioridade(["pg_dump", "-Fc", "-f", str(destino)]),
                capture_output=True, text=True, timeout=600, env=_pg_env(),
            )
            if proc.returncode != 0:
                raise RuntimeError(f"pg_dump falhou: {proc.stderr.strip()}")
        except BaseException:
            # O pg_dump cria o arquivo antes de conectar. Sem isto, sobra um
            # `.dump` vazio ou pela metade com cara de backup.
            destino.unlink(missing_ok=True)
            raise
        resumo = _resumo_postgres()
        tipo = "postgres"

    meta = {
        "arquivo": destino.name,
        "criado_em": _agora(),
        "app_version": __version__,
        "tipo": tipo,
        "motivo": motivo,
        "tamanho_bytes": destino.stat().st_size,
        "resumo": resumo,
        "banco": "SQLite" if tipo == "sqlite" else "PostgreSQL",
        "arquivos": arquivos,
    }
    (pasta / f"{base}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    if aplicar_retencao:
        _aplicar_retencao()
    return meta


def _aplicar_retencao() -> None:
    """Retenção escalonada dos automáticos e os N mais recentes dos outros."""
    from app.services import backup_agendamento

    backup_agendamento.aplicar_retencao()


# ---------------------------------------------------------------------------
# Listar / ler
# ---------------------------------------------------------------------------
def listar_backups() -> list[dict[str, Any]]:
    """Lista os backups da pasta, do mais novo para o mais antigo."""
    pasta = pasta_backups()
    itens: list[dict[str, Any]] = []
    for meta_path in sorted(pasta.glob("backup_*.json"), reverse=True):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        dump = pasta / meta.get("arquivo", "")
        meta["caminho"] = str(dump)
        meta["caminho_meta"] = str(meta_path)
        meta["existe"] = dump.exists()
        if dump.exists():
            meta["tamanho_bytes"] = dump.stat().st_size
        itens.append(meta)
    itens.sort(key=lambda m: m.get("criado_em", ""), reverse=True)
    return itens


def painel_backups() -> dict[str, Any]:
    """Retorna o histórico acessível e o estado da pasta de backups."""
    status = {"pasta": settings.backup_path, "retencao": settings.backup_reter, "gravavel": True}
    backups = []
    try:
        backups = listar_backups()
        _pasta_gravavel()
    except OSError:
        status.update(gravavel=False, mensagem="Pasta de backups inacessível. Confira NEXUS_BACKUP_DIR no host.")
    except RuntimeError as exc:
        status.update(gravavel=False, mensagem=str(exc))
    from app.services import backup_agendamento, backup_arquivos

    arquivos: list[dict[str, Any]] = []
    try:
        status["agendamento"] = backup_agendamento.situacao()
        arquivos = [backup_arquivos.resumo(m) for m in reversed(backup_arquivos.listar(pasta_backups()))]
    except (OSError, RuntimeError):
        status["agendamento"] = None
    status["espaco"] = {
        "banco": sum(b.get("tamanho_bytes") or 0 for b in backups if b.get("existe")),
        "arquivos": sum(m.get("tamanho_bytes") or 0 for m in arquivos if m.get("existe")),
    }
    status.update(total=len(backups), ultimo=None, ok=False)
    if not backups:
        status.setdefault("mensagem", "Nenhum backup encontrado.")
        return {"status": status, "itens": backups, "arquivos": arquivos}
    ultimo = backups[0]
    try:
        quando = datetime.fromisoformat(ultimo["criado_em"])
        horas = (datetime.now(timezone.utc) - quando).total_seconds() / 3600
        ultimo["horas_atras"] = round(horas, 1)
        alerta = horas > 72
    except (KeyError, ValueError):
        alerta = False
    # Com o agendamento ligado, "atrasado" segue os horários dele, não 72 h fixas.
    agenda = status.get("agendamento") or {}
    if agenda.get("config", {}).get("ativo"):
        alerta = bool(agenda.get("atrasado") or agenda.get("ultima_falha"))
    status.update(ultimo=ultimo, ok=bool(ultimo.get("existe") and status["gravavel"]), alerta_atrasado=alerta)
    return {"status": status, "itens": backups, "arquivos": arquivos}


def _resolver(nome: str) -> tuple[Path, dict[str, Any]]:
    """Localiza um backup pelo nome do arquivo, com segurança (sem path traversal)."""
    pasta = pasta_backups()
    arquivo = pasta / os.path.basename(nome)
    if not arquivo.exists() or arquivo.parent != pasta:
        raise FileNotFoundError(f"Backup não encontrado: {nome}")
    meta_path = arquivo.with_suffix(".json")
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    return arquivo, meta


def excluir_backup(nome: str) -> None:
    """Remove o dump e os metadados da cópia selecionada na pasta de backups."""
    if not re.fullmatch(r"backup_[^/\\:\x00]+\.(?:db|dump)", nome):
        raise FileNotFoundError("Backup não encontrado.")
    arquivo = pasta_backups() / nome
    metadados = arquivo.with_suffix(".json")
    encontrados = []
    for caminho in (arquivo, metadados):
        try:
            modo = caminho.lstat().st_mode
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(modo):
            raise FileNotFoundError("Backup não encontrado.")
        encontrados.append(caminho)

    if metadados in encontrados:
        try:
            dados = json.loads(metadados.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FileNotFoundError("Os metadados do backup são inválidos.") from exc
        if not isinstance(dados, dict) or dados.get("arquivo") != nome:
            raise FileNotFoundError("Os metadados não correspondem ao backup selecionado.")

    removidos = False
    for caminho in encontrados:
        try:
            caminho.unlink()
            removidos = True
        except FileNotFoundError:
            continue
    if not removidos:
        raise FileNotFoundError("Backup não encontrado.")


# ---------------------------------------------------------------------------
# Validar (restaura num banco TEMPORÁRIO e inspeciona)
# ---------------------------------------------------------------------------
def validar_backup(nome: str) -> dict[str, Any]:
    """Confere se o backup é íntegro e compatível — SEM tocar no banco atual."""
    arquivo, meta = _resolver(nome)
    avisos: list[str] = []

    if arquivo.suffix == ".db":
        with tempfile.TemporaryDirectory() as tmp:
            copia = Path(tmp) / "validacao.db"
            shutil.copy2(arquivo, copia)
            try:
                con = sqlite3.connect(str(copia))
                tabelas = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
                faltando = [t for t in _TABELAS_OBRIGATORIAS if t not in tabelas]
                estrutura = {t: {r[1] for r in con.execute(f'pragma table_info("{t}")')} for t in tabelas}
                resumo = {}
                for tabela in _TABELAS_RESUMO:
                    if tabela in tabelas:
                        resumo[tabela] = con.execute(f"select count(*) from {tabela}").fetchone()[0]  # noqa: S608
                try:
                    con.execute("pragma integrity_check").fetchone()
                except sqlite3.Error as exc:
                    avisos.append(f"Verificação de integridade reportou: {exc}")
                con.close()
            except sqlite3.Error as exc:
                return {"ok": False, "mensagem": f"Arquivo inválido ou corrompido: {exc}", "avisos": avisos}
    else:
        # PostgreSQL: restaura num banco temporário.
        env = _pg_env()
        banco_original = env.get("PGDATABASE", "estoque")
        banco_tmp = f"{banco_original}_validacao"
        try:
            subprocess.run(["dropdb", "--if-exists", banco_tmp], capture_output=True, text=True, timeout=120, env=env)
            criar = subprocess.run(["createdb", banco_tmp], capture_output=True, text=True, timeout=120, env=env)
            if criar.returncode != 0:
                return {"ok": False, "mensagem": f"Não foi possível criar o banco de validação: {criar.stderr.strip()}", "avisos": avisos}
            rest = subprocess.run(
                ["pg_restore", "-d", banco_tmp, "--no-owner", "--no-privileges", str(arquivo)],
                capture_output=True, text=True, timeout=1800, env=env,
            )
            if rest.returncode != 0:
                avisos.append(f"pg_restore reportou avisos: {rest.stderr.strip()[:400]}")
            env_tmp = {**env, "PGDATABASE": banco_tmp}
            resumo = {}
            for tabela in _TABELAS_RESUMO:
                saida = subprocess.run(["psql", "-tAc", f"select count(*) from {tabela}"],
                                       capture_output=True, text=True, timeout=30, env=env_tmp)
                if saida.returncode == 0 and saida.stdout.strip().isdigit():
                    resumo[tabela] = int(saida.stdout.strip())
            saida_tab = subprocess.run(
                ["psql", "-tAc", "select tablename from pg_tables where schemaname='public'"],
                capture_output=True, text=True, timeout=30, env=env_tmp,
            )
            tabelas = set(saida_tab.stdout.split())
            faltando = [t for t in _TABELAS_OBRIGATORIAS if t not in tabelas]
            saida_col = subprocess.run(
                ["psql", "-tAF", "|", "-c",
                 "select table_name, column_name from information_schema.columns where table_schema='public'"],
                capture_output=True, text=True, timeout=60, env=env_tmp,
            )
            estrutura: dict[str, set[str]] = {t: set() for t in tabelas}
            for linha in saida_col.stdout.splitlines():
                if "|" in linha:
                    tabela, coluna = linha.split("|", 1)
                    estrutura.setdefault(tabela, set()).add(coluna)
            subprocess.run(["dropdb", "--if-exists", banco_tmp], capture_output=True, text=True, timeout=120, env=env)
        except (OSError, subprocess.SubprocessError) as exc:
            return {"ok": False, "mensagem": f"Falha ao validar no PostgreSQL: {exc}", "avisos": avisos}

    if faltando:
        return {
            "ok": False,
            "mensagem": f"Backup incompatível: faltam as tabelas {', '.join(faltando)}.",
            "resumo": resumo, "avisos": avisos, "meta": meta,
        }

    diferencas = diferencas_de_estrutura(estrutura)
    if not resumo.get("usuarios"):
        avisos.append("O backup não contém usuários — verifique antes de restaurar.")

    return {
        "ok": True,
        "mensagem": "Backup íntegro e compatível. Pode restaurar com segurança.",
        "resumo": resumo,
        "avisos": avisos,
        "meta": meta,
        "diferencas": diferencas,
        "arquivos": _arquivos_do_backup(meta),
    }


# Tabelas que uma atualização removeu de propósito: voltam do backup e a
# limpeza da subida as tira de novo (ver `database._remover_residuos_do_ocs`).
_REMOVIDAS_PELO_SISTEMA = ("ocs_",)
_TABELAS_INTERNAS = ("alembic_version", "sqlite_sequence", "sqlite_stat1", "sqlite_stat4")


def diferencas_de_estrutura(estrutura: dict[str, set[str]]) -> dict[str, list[str]]:
    """O que muda entre a estrutura do backup e a do sistema atual.

    * `criadas_vazias` — tabelas que o sistema tem e o backup não: são criadas
      vazias depois de restaurar (o que foi cadastrado nelas depois da data do
      backup não está nele).
    * `colunas_novas` — colunas novas em tabelas que já existiam: recebem o
      valor padrão.
    * `sem_uso` — tabelas que vêm do backup mas o sistema atual não usa: os
      dados ficam guardados no banco, sem aparecer nas telas.
    * `removidas` — tabelas que uma atualização removeu de propósito: a
      limpeza da subida as tira de novo.
    """
    from app.models import Base

    modelo = Base.metadata.tables
    criadas = sorted(t for t in modelo if t not in estrutura)
    colunas = sorted(f"{t}.{c.name}" for t, tabela in modelo.items() if t in estrutura
                     for c in tabela.columns if c.name not in estrutura[t])
    extras = [t for t in estrutura if t not in modelo and t not in _TABELAS_INTERNAS]
    removidas = sorted(t for t in extras if t.startswith(_REMOVIDAS_PELO_SISTEMA))
    sem_uso = sorted(t for t in extras if not t.startswith(_REMOVIDAS_PELO_SISTEMA))
    return {"criadas_vazias": criadas, "colunas_novas": colunas, "sem_uso": sem_uso, "removidas": removidas}


def _arquivos_do_backup(meta: dict[str, Any]) -> dict[str, Any] | None:
    """O backup de fotos/termos/anexos feito junto com este, se ainda restaurável."""
    from app.services import backup_arquivos

    nome = meta.get("arquivos")
    if not nome:
        return None
    return {"arquivo": nome, "disponivel": backup_arquivos.cadeia_ok(pasta_backups(), nome)}


# ---------------------------------------------------------------------------
# Restaurar
# ---------------------------------------------------------------------------
def _sql_literal(texto: str) -> str:
    """Valor como literal SQL, entre aspas simples e escapado.

    Nome de banco vem do DATABASE_URL, não de entrada do usuário — mas
    concatenar direto numa consulta é hábito ruim, e um ' no nome quebraria
    a sintaxe.
    """
    return "'" + str(texto).replace("'", "''") + "'"


def _erros_graves_do_restore(stderr: str) -> list[str]:
    """Erros do pg_restore que **não** são ruído de versão.

    ## Por que isto existe

    Um dump feito por cliente mais novo carrega SET de parâmetros que o
    servidor antigo não conhece:

        pg_restore: error: could not execute query: ERROR: unrecognized
        configuration parameter "transaction_timeout"
        Command was: SET transaction_timeout = 0;
        pg_restore: warning: errors ignored on restore: 1

    O pg_restore **já ignorou** e terminou — 	ransaction_timeout é ajuste
    de sessão, não dado. Mas o código de saída é diferente de zero, e o
    restore era abortado **depois de ter restaurado tudo**.

    Nesse caso o usuário via "pg_restore falhou" com o banco já pronto, e a
    próxima tentativa desperdiçava a janela de manutenção.

    ## O que NÃO é ignorado

    Qualquer outro pg_restore: error — tabela inexistente, permissão,
    sintaxe. Só o parâmetro de sessão desconhecido passa, e o resto continua
    abortando. Ignorar tudo mascararia restauração parcial, que é pior que
    falhar.
    """
    IGNORAVEIS = (
        "unrecognized configuration parameter",
        "transaction_timeout",
        "errors ignored on restore",
    )
    graves: list[str] = []
    for linha in (stderr or "").splitlines():
        texto = linha.strip()
        if not texto.lower().startswith("pg_restore: error"):
            continue
        if any(ruido in texto.lower() for ruido in IGNORAVEIS):
            continue
        graves.append(texto)
    return graves


def restaurar_backup(nome: str, *, restaurar_arquivos: bool = False) -> dict[str, Any]:
    """Restaura um backup, com backup automático do estado atual antes.

    Ordem: backup de segurança → validação no banco temporário → troca →
    estrutura atualizada na hora → (opcional) fotos, termos e anexos do mesmo
    momento.
    """
    # 1) Backup automático do estado atual (permite voltar atrás).
    seguranca = criar_backup(motivo="pre-restore")

    # 2) Validação — só troca se estiver tudo certo.
    validacao = validar_backup(nome)
    if not validacao.get("ok"):
        return {"ok": False, "mensagem": validacao.get("mensagem"), "validacao": validacao, "backup_seguranca": seguranca}

    arquivo, _meta = _resolver(nome)

    # 3) Troca.
    from sqlalchemy import URL, create_engine
    from sqlalchemy.exc import SQLAlchemyError

    from app.database import engine as _engine
    from app.database import recriar_engine
    from app.services import sessoes

    avisos: list[str] = []
    if arquivo.suffix == ".db":
        destino = Path(caminho_sqlite() or "")
        try:
            with tempfile.TemporaryDirectory(dir=destino.parent) as pasta:
                copia = Path(pasta) / destino.name
                shutil.copy2(arquivo, copia)
                motor_temporario = create_engine(URL.create("sqlite", database=str(copia)))
                try:
                    sessoes.limpar_em_banco_restaurado(motor_temporario)
                finally:
                    motor_temporario.dispose()
                recriar_engine()
                os.replace(copia, destino)
        except OSError as exc:
            return {"ok": False, "mensagem": f"Falha ao substituir o banco: {exc}", "backup_seguranca": seguranca}
        except SQLAlchemyError:
            return {
                "ok": False,
                "mensagem": "Não foi possível limpar as sessões na cópia do banco restaurado.",
                "backup_seguranca": seguranca,
            }
    else:
        env = _pg_env()
        banco = env.get("PGDATABASE", "estoque")
        banco_tmp = f"{banco}_restore"
        banco_antigo = f"{banco}_anterior"

        # Avisos que não impedem a restauração mas precisam ser mostrados —
        # ex.: dump feito por cliente mais novo que o servidor.
        try:
            subprocess.run(["dropdb", "--if-exists", banco_tmp], capture_output=True, text=True, timeout=120, env=env)
            subprocess.run(["createdb", banco_tmp], capture_output=True, text=True, timeout=120, env=env)
            rest = subprocess.run(
                ["pg_restore", "-d", banco_tmp, "--no-owner", "--no-privileges", str(arquivo)],
                capture_output=True, text=True, timeout=1800, env=env,
            )
            if rest.returncode != 0:
                graves = _erros_graves_do_restore(rest.stderr)
                if graves:
                    return {
                        "ok": False,
                        "mensagem": f"pg_restore falhou: {' | '.join(graves)[:300]}",
                        "backup_seguranca": seguranca,
                    }
                # Só ruído de versão: o restore **aconteceu**. Segue, mas
                # registra — quem restaurou precisa saber que houve aviso.
                avisos.append(
                    "pg_restore ignorou parâmetros de sessão desconhecidos. "
                    "O cliente que gerou o dump é mais novo que este servidor."
                )
            motor_temporario = create_engine(_engine.url.set(database=banco_tmp))
            try:
                sessoes.limpar_em_banco_restaurado(motor_temporario)
            except SQLAlchemyError:
                return {
                    "ok": False,
                    "mensagem": "Não foi possível limpar as sessões no banco temporário.",
                    "backup_seguranca": seguranca,
                }
            finally:
                motor_temporario.dispose()
            # --- fecha o pool, mas NÃO reconecta ----------------------
            #
            # ## A diferença que custou dados invisíveis
            #
            # `recriar_engine()` faz dispose() E cria outra conexão.
            # Chamado antes da troca, ele reconectava ao banco AINDA com o
            # nome antigo — e a troca seguinte movia esse mesmo banco físico
            # para estoque_anterior.
            #
            # Renomear não move conexão: as sessões abertas continuam ligadas
            # ao mesmo banco, agora com outro nome. O app seguia lendo os
            # dados VELHOS, com o status dizendo "restaurado".
            #
            # Por isso: aqui só se FECHA. A reconexão acontece depois da
            # troca, quando o nome novo já é o certo.
            _engine.dispose()

            # --- derruba as conexões antes de renomear --------------------
            #
            # ## Por que isto é obrigatório
            #
            # `ALTER DATABASE ... RENAME` **falha enquanto houver qualquer
            # sessão conectada** — inclusive a da própria aplicação. E o erro
            # não é claro:
            #
            #     ERROR: database "estoque" is being accessed by other users
            #
            # A versão anterior chamava `recriar_engine()` e torcia. Não
            # funciona: recriar o engine faz ele **reconectar**, então a
            # sessão continua lá.
            #
            # Pior: o resultado do primeiro rename era ignorado, então o
            # segundo falhava com "database estoque already exists" — e a
            # mensagem culpava o passo errado. O banco restaurado ficava em
            # `estoque_restore`, invisível, e o sistema seguia no banco velho.
            def _derruba_conexoes(nome_banco: str) -> None:
                subprocess.run(
                    ["psql", "-d", "postgres", "-tAc",
                     f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                     f"WHERE datname = {_sql_literal(nome_banco)} "
                     f"AND pid <> pg_backend_pid()"],
                    capture_output=True, text=True, timeout=60,
                    env={**env, "PGDATABASE": "postgres"},
                )

            def _renomeia(de: str, para: str) -> tuple[bool, str]:
                _derruba_conexoes(de)
                r = subprocess.run(
                    ["psql", "-d", "postgres", "-c",
                     f'ALTER DATABASE "{de}" RENAME TO "{para}"'],
                    capture_output=True, text=True, timeout=120,
                    env={**env, "PGDATABASE": "postgres"},
                )
                return r.returncode == 0, (r.stderr or "").strip()

            subprocess.run(["dropdb", "--if-exists", banco_antigo],
                           capture_output=True, text=True, timeout=120, env=env)

            ok_antigo, erro_antigo = _renomeia(banco, banco_antigo)
            if not ok_antigo:
                return {
                    "ok": False,
                    "mensagem": (
                        f"Não foi possível mover o banco atual para "
                        f"'{banco_antigo}': {erro_antigo[:200]}. "
                        f"O banco restaurado continua em '{banco_tmp}' — "
                        "nada foi perdido."
                    ),
                    "backup_seguranca": seguranca,
                }

            ok_troca, erro_troca = _renomeia(banco_tmp, banco)
            if not ok_troca:
                # Volta atrás: sem isto, o sistema ficaria sem banco nenhum.
                _renomeia(banco_antigo, banco)
                return {
                    "ok": False,
                    "mensagem": (
                        f"Falha ao promover o banco restaurado: {erro_troca[:200]}. "
                        "O banco anterior foi devolvido ao lugar."
                    ),
                    "backup_seguranca": seguranca,
                }

            # Agora sim: o nome estoque aponta para o banco restaurado.
            recriar_engine()
        except (OSError, subprocess.SubprocessError) as exc:
            return {"ok": False, "mensagem": f"Falha na restauração: {exc}", "backup_seguranca": seguranca}

    # --- o banco restaurado tem algo VISÍVEL? -------------------------
    #
    # ## O problema que isto resolve
    #
    # O backup é uma **foto**, inclusive das exclusões. Restaurar um backup
    # tirado depois de excluir traz os ativos de volta — **marcados como
    # excluídos**. A tela responde "restaurado", o banco ocupa 13 MB, e a
    # lista aparece **vazia**.
    #
    # Aconteceu de verdade: foram horas de diagnóstico, os dados estavam lá
    # o tempo todo, e nada na interface dizia isso.
    #
    # Restaurar não é "desfazer exclusão". Quem restaurou precisa saber a
    # diferença na hora, não depois de investigar.
    try:
        from app.database import SessionLocal
        from app.models.core import Ativo

        sessao = SessionLocal()
        try:
            total = sessao.query(Ativo).count()
            vivos = sessao.query(Ativo).filter(Ativo.deleted_at.is_(None)).count()
        finally:
            sessao.close()

        if total and not vivos:
            avisos.append(
                f"O banco foi restaurado, mas os {total} ativo(s) estão marcados "
                "como EXCLUÍDOS e por isso não aparecem na lista. Restaurar não "
                "desfaz exclusão: o backup é uma foto, e essa foto foi tirada "
                "depois da exclusão. Para voltar a vê-los, reative os registros."
            )
        elif total:
            avisos.append(f"{vivos} de {total} ativo(s) visíveis.")
    except Exception:  # noqa: BLE001
        # Uma checagem informativa não pode derrubar o restore, que já deu certo.
        pass

    # --- estrutura do sistema atual, sem esperar reiniciar ----------------
    # Um backup antigo não tem as tabelas e colunas que surgiram depois dele.
    # Sem isto, as telas que usam essas tabelas dão erro até alguém reiniciar
    # o servidor.
    try:
        from app.database import sincronizar_estrutura

        sincronizar_estrutura()
    except Exception as exc:  # noqa: BLE001
        avisos.append(f"Não foi possível atualizar a estrutura agora ({exc}). Reinicie o servidor.")

    arquivos = None
    if restaurar_arquivos and _meta.get("arquivos"):
        from app.services import backup_arquivos

        try:
            # Cópia de segurança dos arquivos de agora, como a do banco.
            backup_arquivos.criar(pasta_backups())
            arquivos = backup_arquivos.restaurar(pasta_backups(), _meta["arquivos"])
        except (OSError, FileNotFoundError, RuntimeError, ValueError) as exc:
            avisos.append(f"O banco foi restaurado, mas as fotos, termos e anexos não: {exc}")

    return {
        "ok": True,
        "mensagem": "Backup restaurado. Todos os usuários precisam entrar novamente.",
        "resumo": validacao.get("resumo"),
        "avisos": [*validacao.get("avisos", []), *avisos],
        "backup_seguranca": seguranca.get("arquivo"),
        "arquivos": arquivos,
    }
