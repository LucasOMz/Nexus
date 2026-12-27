"""Motor e sessão do SQLAlchemy 2.0.

A URL vem de `settings.database_url`. No dev usamos SQLite (arquivo local);
em produção, PostgreSQL 16 via docker-compose. O mesmo código funciona nos
dois bancos graças aos tipos portáteis definidos em `app.models.base`.
"""
from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings

# SQLite exige check_same_thread=False quando usado com FastAPI (threads).
_connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}

engine = create_engine(
    settings.database_url,
    connect_args=_connect_args,
    pool_pre_ping=True,
    future=True,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False, future=True)


def caminho_sqlite() -> str | None:
    """Caminho do arquivo quando o banco é SQLite (None no PostgreSQL)."""
    if not settings.database_url.startswith("sqlite"):
        return None
    # sqlite:///./estoque.db  ->  ./estoque.db
    return settings.database_url.split("sqlite:///", 1)[-1]


def recriar_engine() -> None:
    """Recria o engine/conexões — usado depois de restaurar um backup.

    O `SessionLocal` é reconfigurado no lugar (e não recriado) para que as
    referências já importadas pelos outros módulos continuem válidas.
    """
    global engine
    engine.dispose()
    engine = create_engine(
        settings.database_url,
        connect_args=_connect_args,
        pool_pre_ping=True,
        future=True,
    )
    SessionLocal.configure(bind=engine)


def get_db() -> Generator[Session, None, None]:
    """Dependência FastAPI que fornece uma sessão por request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _default_sql(coluna, dialeto: str) -> str:  # noqa: ANN001 - Column do SQLAlchemy
    """Valor DEFAULT para uma coluna nova que seja NOT NULL.

    ## O caso `forma_aquisicao`

    A coluna deixou de ter default no modelo — ativo novo nasce "não
    informado". Mas **os ativos que já existiam foram tratados como
    comprados** durante todo este tempo, e mudá-los para vazio alteraria o
    valor patrimonial de um parque inteiro na primeira atualização.

    Por isso o default de **migração** é `'comprado'`, e o de **criação** não
    existe. São decisões diferentes: uma é sobre o histórico, a outra é sobre
    o cadastro novo.
    """
    BACKFILL = {"forma_aquisicao": "comprado"}

    nome = getattr(coluna, "name", "")
    if nome in BACKFILL:
        return "'" + BACKFILL[nome].replace("'", "''") + "'"

    padrao = getattr(coluna, "default", None)
    arg = getattr(padrao, "arg", None)
    if arg is not None and not callable(arg):
        if isinstance(arg, bool):
            return "TRUE" if arg else "FALSE" if dialeto == "postgresql" else ("1" if arg else "0")
        if isinstance(arg, (int, float)):
            return str(arg)
        if isinstance(arg, str):
            return "'" + arg.replace("'", "''") + "'"
    # Fallback pelo tipo da coluna.
    tipo = type(coluna.type).__name__.lower()
    if "bool" in tipo:
        return "FALSE" if dialeto == "postgresql" else "0"
    if any(t in tipo for t in ("int", "float", "numeric", "decimal")):
        return "0"
    if "datetime" in tipo or "date" in tipo:
        return "CURRENT_TIMESTAMP"
    if "json" in tipo:
        return "'{}'::jsonb" if dialeto == "postgresql" else "'{}'"
    return "''"


def _adicionar_colunas_faltantes(bind) -> list[str]:  # noqa: ANN001
    """Adiciona colunas presentes nos modelos mas ausentes no banco.

    Permite evoluir o sistema **sem apagar o banco** (o que era necessário nas
    versões anteriores). Não substitui o Alembic em produção: só adiciona
    colunas novas, nunca altera tipo nem remove nada.
    """
    from sqlalchemy import inspect, text

    from app.models import Base

    inspetor = inspect(bind)
    dialeto = bind.dialect.name
    adicionadas: list[str] = []

    for nome_tabela, tabela in Base.metadata.tables.items():
        if not inspetor.has_table(nome_tabela):
            continue
        existentes = {col["name"] for col in inspetor.get_columns(nome_tabela)}
        for coluna in tabela.columns:
            if coluna.name in existentes:
                continue
            ddl = f'ALTER TABLE "{nome_tabela}" ADD COLUMN "{coluna.name}" {coluna.type.compile(dialect=bind.dialect)}'
            if not coluna.nullable:
                ddl += f" DEFAULT {_default_sql(coluna, dialeto)}"
            try:
                with bind.begin() as conn:
                    conn.execute(text(ddl))
                    # ## Backfill do histórico
                    #
                    # `forma_aquisicao` perdeu o default no modelo: ativo NOVO
                    # nasce "não informado". Mas quem já existia foi tratado
                    # como comprado durante toda a vida do sistema, e deixá-los
                    # em branco mudaria o valor patrimonial de um parque
                    # inteiro na primeira atualização.
                    #
                    # O DEFAULT no DDL só entra quando a coluna é NOT NULL —
                    # coluna opcional nasce NULL. Daí o UPDATE explícito.
                    if coluna.name == "forma_aquisicao":
                        conn.execute(text(
                            f'UPDATE "{nome_tabela}" SET forma_aquisicao = '
                            "'comprado' WHERE forma_aquisicao IS NULL"
                        ))
                adicionadas.append(f"{nome_tabela}.{coluna.name}")
            except Exception:  # noqa: BLE001 - coluna problemática não deve impedir o boot
                continue
    return adicionadas


def _criar_indices_faltantes(bind) -> list[str]:  # noqa: ANN001
    """Cria índices presentes nos modelos mas ausentes no banco.

    `create_all` **não** adiciona índices a tabelas que já existem — então uma
    instalação antiga jamais receberia um índice novo, e continuaria lenta
    mesmo depois de atualizar o sistema. Este passo fecha essa lacuna.
    """
    from sqlalchemy import inspect

    from app.models import Base

    inspetor = inspect(bind)
    criados: list[str] = []

    for tabela in Base.metadata.tables.values():
        if not inspetor.has_table(tabela.name):
            continue
        existentes = {i["name"] for i in inspetor.get_indexes(tabela.name)}
        for indice in tabela.indexes:
            if indice.name in existentes:
                continue
            try:
                indice.create(bind, checkfirst=True)
                criados.append(indice.name)
            except Exception:  # noqa: BLE001 - índice problemático não deve impedir o boot
                continue
    return criados


def _relaxar_colunas_agora_opcionais(bind) -> list[str]:  # noqa: ANN001
    """Remove `NOT NULL` de colunas que o modelo passou a aceitar vazias.

    ## Por que isto existe

    `_adicionar_colunas_faltantes` cria colunas novas. **Não muda restrição de
    coluna existente** — e uma instalação antiga manteria `NOT NULL` para
    sempre, recusando gravações que o código novo considera válidas.

    Caso concreto: `forma_aquisicao` deixou de ser obrigatória. Em produção,
    sem este passo, todo ativo sem aquisição informada falharia com
    `not-null constraint violation` — enquanto nos testes passaria, porque o
    banco nasce do modelo.

    ## Por que a lista é explícita

    Descobrir "quais colunas ficaram opcionais" exigiria comparar o banco com
    o modelo em toda inicialização, e um falso positivo derrubaria uma
    restrição que alguém quis manter. Três linhas nomeando o caso é mais
    seguro que uma regra que adivinha.
    """
    from sqlalchemy import inspect, text

    ALVOS = [
        ("ativos", "forma_aquisicao"),
    ]

    inspetor = inspect(bind)
    alteradas: list[str] = []

    for tabela, coluna in ALVOS:
        if not inspetor.has_table(tabela):
            continue
        colunas = {c["name"]: c for c in inspetor.get_columns(tabela)}
        info = colunas.get(coluna)
        if info is None or info.get("nullable", True):
            continue
        try:
            with bind.begin() as conexao:
                conexao.execute(
                    text(f'ALTER TABLE {tabela} ALTER COLUMN "{coluna}" DROP NOT NULL')
                )
            alteradas.append(f"{tabela}.{coluna}")
        except Exception:  # noqa: BLE001 - SQLite não suporta; o banco nasce do modelo
            continue

    return alteradas


def _tem_estatisticas(bind) -> bool:  # noqa: ANN001
    """Já existe `sqlite_stat1`? (o ANALYZE cria essa tabela)."""
    try:
        from sqlalchemy import inspect

        return inspect(bind).has_table("sqlite_stat1")
    except Exception:  # noqa: BLE001
        return False


def _analisar(bind) -> None:  # noqa: ANN001
    """Atualiza as estatísticas que o planejador usa para escolher os índices.

    No SQLite é o `ANALYZE`; em outros bancos o equivalente seria o `VACUUM
    ANALYZE`/`pg_statistic`. Silencioso se o banco não suportar.
    """
    from sqlalchemy import text

    if bind.dialect.name != "sqlite":
        return
    with bind.begin() as conn:
        conn.execute(text("ANALYZE"))


def _ampliar_coluna_do_segredo_mfa(bind) -> None:
    """Permite armazenar Fernet nos bancos PostgreSQL com o esquema antigo."""
    from sqlalchemy import Text, inspect, text

    if bind.dialect.name != "postgresql":
        return
    colunas = inspect(bind).get_columns("usuarios")
    segredo = next(coluna for coluna in colunas if coluna["name"] == "mfa_segredo")
    if not isinstance(segredo["type"], Text):
        with bind.begin() as conexao:
            conexao.execute(text("ALTER TABLE usuarios ALTER COLUMN mfa_segredo TYPE TEXT"))


def _remover_residuos_do_ocs(bind) -> list[str]:
    """Apaga o que sobrou da integração com o OCS Inventory, que saiu do sistema.

    As tabelas guardavam a configuração da integração, com a senha. As colunas
    em `ativos_ti` não são mais lidas por ninguém. Idempotente: num banco limpo não
    encontra nada e não faz nada.
    """
    import logging

    from sqlalchemy import inspect, text

    insp = inspect(bind)
    tabelas = set(insp.get_table_names())
    feito: list[str] = []
    with bind.begin() as conexao:
        for tabela in ("ocs_sincronizacoes", "ocs_config"):
            if tabela in tabelas:
                conexao.execute(text(f"DROP TABLE {tabela}"))
                feito.append(tabela)
    if "ativos_ti" in tabelas:
        colunas = {c["name"] for c in insp.get_columns("ativos_ti")}
        indices = {i["name"] for i in insp.get_indexes("ativos_ti")}
        for coluna in ("ocs_id", "ocs_ultimo_contato"):
            if coluna not in colunas:
                continue
            try:
                with bind.begin() as conexao:
                    for indice in [i for i in indices if i and coluna in i]:
                        conexao.execute(text(f"DROP INDEX IF EXISTS {indice}"))
                    conexao.execute(text(f"ALTER TABLE ativos_ti DROP COLUMN {coluna}"))
                feito.append(f"ativos_ti.{coluna}")
            except Exception:  # noqa: BLE001 — coluna órfã e vazia não impede o sistema de subir
                logging.getLogger("app").warning("Não foi possível remover ativos_ti.%s", coluna, exc_info=True)
    return feito


def _remover_nome_unico_global(bind) -> list[str]:  # noqa: ANN001
    """Tira dos cadastros a regra antiga de nome único no sistema inteiro.

    Ela é de antes das plantas. Com ela, duas plantas não podem ter
    "Financeiro", e um cadastro excluído prende o nome para sempre. No
    departamento, a regra atual (única por planta) entra no lugar.
    """
    import logging

    from sqlalchemy import inspect, text

    if bind.dialect.name != "postgresql":
        return []  # no SQLite a regra não sai sem recriar a tabela, e a produção é PostgreSQL
    inspetor = inspect(bind)
    feito: list[str] = []
    for tabela in ("departamentos", "localizacoes", "fornecedores", "categorias"):
        if not inspetor.has_table(tabela):
            continue
        regras = [r["name"] for r in inspetor.get_unique_constraints(tabela) if r["column_names"] == ["nome"]]
        indices = [i["name"] for i in inspetor.get_indexes(tabela)
                   if i["unique"] and i["column_names"] == ["nome"] and not i.get("duplicates_constraint")]
        comandos = [f'ALTER TABLE {tabela} DROP CONSTRAINT "{nome}"' for nome in regras] + [f'DROP INDEX "{nome}"' for nome in indices]
        try:
            with bind.begin() as conexao:
                for comando in comandos:
                    conexao.execute(text(comando))
            feito += regras + indices
        except Exception:  # noqa: BLE001 — a regra antiga não impede o sistema de subir
            logging.getLogger("app").warning("Não foi possível tirar a regra de nome único de %s", tabela, exc_info=True)
    if inspetor.has_table("departamentos") and not any(
            r["column_names"] == ["planta_id", "nome"] for r in inspetor.get_unique_constraints("departamentos")):
        try:
            with bind.begin() as conexao:
                conexao.execute(text("ALTER TABLE departamentos ADD CONSTRAINT uq_departamento_planta_nome UNIQUE (planta_id, nome)"))
            feito.append("uq_departamento_planta_nome")
        except Exception:  # noqa: BLE001 — já existem repetidos na mesma planta
            logging.getLogger("app").warning("Há departamentos repetidos na mesma planta; a regra por planta não foi criada", exc_info=True)
    return feito


def mudancas_de_estrutura(bind=None) -> dict[str, list[str]]:
    """O que a próxima subida vai criar: tabelas e colunas que o código tem e o banco não.

    Banco vazio (instalação nova) devolve nada: não há dado a proteger.
    """
    from sqlalchemy import inspect as _inspect

    from app.models import Base

    inspetor = _inspect(bind or engine)
    existentes = set(inspetor.get_table_names())
    if not existentes:
        return {"tabelas": [], "colunas": []}
    tabelas, colunas = [], []
    for nome, tabela in Base.metadata.tables.items():
        if nome not in existentes:
            tabelas.append(nome)
            continue
        no_banco = {c["name"] for c in inspetor.get_columns(nome)}
        colunas += [f"{nome}.{c.name}" for c in tabela.columns if c.name not in no_banco]
    return {"tabelas": sorted(tabelas), "colunas": sorted(colunas)}


def sincronizar_estrutura() -> None:
    """Deixa a estrutura do banco igual à do código, sem apagar dado.

    Roda na subida (via `init_db`) e logo depois de restaurar um backup: um
    banco antigo restaurado recebe na hora as tabelas e colunas que surgiram
    depois dele, sem esperar o servidor reiniciar.
    """
    import logging

    from app.models import Base

    Base.metadata.create_all(bind=engine)
    novas = _adicionar_colunas_faltantes(engine)
    if novas:
        logging.getLogger("app").info("Colunas adicionadas automaticamente: %s", ", ".join(novas))
    _ampliar_coluna_do_segredo_mfa(engine)
    removidos = _remover_residuos_do_ocs(engine)
    if removidos:
        logging.getLogger("app").info("Restos do OCS removidos: %s", ", ".join(removidos))

    # Relaxa colunas que o modelo passou a aceitar vazias. Precisa vir
    # antes de qualquer escrita: sem isso, a primeira gravacao sem o
    # campo falha com not-null violation.
    _relaxar_colunas_agora_opcionais(engine)
    regras = _remover_nome_unico_global(engine)
    if regras:
        logging.getLogger("app").info("Regra de nome único dos cadastros atualizada: %s", ", ".join(regras))

    indices = _criar_indices_faltantes(engine)
    if indices:
        logging.getLogger("app").info("Índices criados automaticamente: %s", ", ".join(indices))

    # Valores novos em enum do PostgreSQL.
    #
    # `create_all` cria o TIPO, mas **não acrescenta valores** a um tipo que já
    # existe. Como o enum é gerado do modelo Python, um valor novo no código
    # (foi o caso de `tinta` em `tiposuprimento`) alcança instalação nova e não
    # alcança a que já está rodando — e aí gravar ou ler aquele valor falha no
    # PostgreSQL, com o banco certo e o código certo.
    #
    # Roda depois do create_all de propósito: em banco novo o tipo já nasce
    # completo, e a verificação não encontra nada a fazer.
    valores = _adicionar_valores_enum_faltantes(engine)
    if valores:
        logging.getLogger("app").info("Valores de enum adicionados: %s", ", ".join(valores))

    # Estatísticas do planejador. Medido com 50 mil ativos: sem ANALYZE o banco
    # escolhe planos ruins e os relatórios ficam ~3x mais lentos, mesmo com os
    # índices certos. Roda só quando algo mudou (índices novos ou banco novo).
    if indices or not _tem_estatisticas(engine):
        try:
            _analisar(engine)
            logging.getLogger("app").info("Estatísticas do banco atualizadas (ANALYZE).")
        except Exception as exc:  # noqa: BLE001 - não deve impedir o boot
            logging.getLogger("app").warning("ANALYZE falhou: %s", exc)



def init_db() -> None:
    """Cria/atualiza o schema e garante o usuário administrador inicial.

    `create_all` cria tabelas novas; `_adicionar_colunas_faltantes` cobre as
    colunas novas em tabelas que já existiam — assim uma atualização do sistema
    não exige apagar o banco. Em produção recomenda-se o Alembic.
    """
    import logging

    sincronizar_estrutura()

    # Seed do usuário administrador inicial.
    from app.core import cripto
    from app.core.security import hash_password, verify_password
    from app.core.segredos_instalacao import SENHAS_ADMIN_PADRAO_ANTIGAS, senha_admin_inicial
    from app.models.core import Ativo, DispositivoImpressao, Planta, Usuario
    from app.services import sessoes

    with SessionLocal() as db:
        for usuario in db.query(Usuario).filter(Usuario.mfa_segredo.isnot(None)).yield_per(200):
            if not cripto.esta_cifrado(usuario.mfa_segredo):
                usuario.mfa_segredo = cripto.cifrar(usuario.mfa_segredo)

        # --- Planta padrão ---------------------------------------------------
        # Todo ativo pertence a uma planta. Uma instalação nova (ou que veio de
        # uma versão anterior, sem plantas) ganha a "Matriz", e todo registro
        # existente é vinculado a ela — sem perder nada.
        planta = db.query(Planta).order_by(Planta.id).first()
        if planta is None:
            planta = Planta(nome="Central-SP", sigla="Central-SP", ativa=True)
            db.add(planta)
            db.flush()
            logging.getLogger("app").info("Planta padrão criada: %s", planta.sigla)
        elif planta.sigla == "MAT" and planta.nome == "Matriz":
            # Banco que já subiu com o nome provisório: renomeia para o real.
            planta.nome = "Central-SP"
            planta.sigla = "Central-SP"
            logging.getLogger("app").info("Planta padrão renomeada para Central-SP")

        for modelo in (Ativo, DispositivoImpressao):
            atualizados = (
                db.query(modelo).filter(modelo.planta_id.is_(None)).update({"planta_id": planta.id})
            )
            if atualizados:
                logging.getLogger("app").info(
                    "%s registro(s) de %s vinculados à planta %s", atualizados, modelo.__tablename__, planta.sigla
                )

        # --- Usuário administrador inicial -----------------------------------
        admin = db.query(Usuario).filter(Usuario.email == settings.seed_admin_email).first()
        if admin is None and not db.query(Usuario.id).filter(
            Usuario.papel == "admin", Usuario.ativo.is_(True), Usuario.deleted_at.is_(None),
        ).first():
            db.add(
                Usuario(
                    nome="Administrador",
                    email=settings.seed_admin_email,
                    senha_hash=hash_password(senha_admin_inicial(settings.seed_admin_password)),
                    papel="admin",
                    ativo=True,
                    origem="local",
                    senha_temporaria=True,
                    mfa_obrigatorio=True,
                    # O admin fica SEM planta: assim enxerga todas e pode
                    # escolher qual acessar no seletor do topo.
                )
            )
        elif (
            admin is not None
            and admin.papel == "admin"
            and admin.origem == "local"
            and settings.env.lower() == "production"
            and any(verify_password(padrao, admin.senha_hash) for padrao in SENHAS_ADMIN_PADRAO_ANTIGAS)
        ):
            admin.senha_hash = hash_password(senha_admin_inicial(settings.seed_admin_password))
            admin.senha_temporaria = True
            admin.mfa_obrigatorio = True
            sessoes.revogar_do_usuario(db, admin)
        db.commit()

    # Em transação própria: se a conversão falhar, o sistema sobe com as
    # permissões antigas de cada conta, que continuam valendo.
    from app.services.conversao_acessos import converter_todos

    with SessionLocal() as db:
        try:
            convertidas = converter_todos(db)
            db.commit()
            if convertidas:
                logging.getLogger("app").info("%s conta(s) convertida(s) para perfis de acesso", convertidas)
        except Exception:  # noqa: BLE001
            db.rollback()
            logging.getLogger("app").exception("Conversão para perfis de acesso não concluída")

    from app.services.smartphones import liberar_acesso

    with SessionLocal() as db:
        try:
            liberar_acesso(db)
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
            logging.getLogger("app").exception("Acesso ao inventário de smartphones não liberado")


def _adicionar_valores_enum_faltantes(engine) -> list[str]:
    """Acrescenta ao PostgreSQL valores de enum que só existem no código.

    ## O problema que isto resolve

    `create_all` **cria** um tipo enum, mas **nunca acrescenta valores** a um
    tipo que já existe. Como o enum é declarado no modelo Python, um valor
    novo no código alcança quem instala do zero e **não** alcança quem já está
    rodando — o caso de toda atualização.

    Foi o que aconteceu com `tinta` em `tiposuprimento`: 8.355 registros
    usavam o valor, o enum Python passou a reconhecê-lo, e o PostgreSQL da
    instalação existente continuava recusando gravar e ler.

    ## Por que no boot, e não numa migração

    Está no mesmo lugar das colunas e dos índices faltantes, pela mesma razão:
    a alternativa é pedir ao operador um comando de banco a cada valor novo.
    Num sistema com Alembic consolidado, isto pertenceria à migração — e o
    comentário do `init_db` já registra essa recomendação.

    ## Autocommit é obrigatório

    `ALTER TYPE ... ADD VALUE` não pode rodar dentro de um bloco de transação
    no PostgreSQL até a versão 12. Com a conexão em `AUTOCOMMIT`, funciona em
    todas.
    """
    if engine.dialect.name != "postgresql":
        # SQLite guarda enum como texto: não há tipo a alterar.
        return []

    try:
        from sqlalchemy import Enum as SAEnum
        from sqlalchemy import text

        from app.models import Base
    except Exception:  # pragma: no cover - import já feito por quem chamou
        return []

    # Tipos declarados no metadata, com os valores que o código espera.
    esperados: dict[str, set[str]] = {}
    for tabela in Base.metadata.tables.values():
        for coluna in tabela.columns:
            tipo = coluna.type
            if not isinstance(tipo, SAEnum) or not tipo.name or not tipo.enums:
                continue
            esperados.setdefault(tipo.name, set()).update(tipo.enums)

    if not esperados:
        return []

    feitos: list[str] = []
    conn = engine.connect()
    try:
        conn = conn.execution_options(isolation_level="AUTOCOMMIT")

        existentes: dict[str, set[str]] = {}
        linhas = conn.execute(text(
            "SELECT t.typname, e.enumlabel "
            "FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid"
        )).all()
        for typname, label in linhas:
            existentes.setdefault(typname, set()).add(label)

        for nome, valores in esperados.items():
            atuais = existentes.get(nome)
            if atuais is None:
                # O tipo não existe: o `create_all` já o criou completo, ou
                # não há nada a fazer aqui.
                continue
            for valor in sorted(valores - atuais):
                try:
                    # O valor entra por literal: `ALTER TYPE` não aceita
                    # parâmetro vinculado. Vem do metadata, não de entrada
                    # do usuário — mas ainda assim é escapado.
                    seguro = valor.replace("'", "''")
                    conn.execute(text(f"ALTER TYPE {nome} ADD VALUE '{seguro}'"))
                    feitos.append(f"{nome}.{valor}")
                except Exception:
                    # Já existe (corrida entre réplicas) ou sem permissão.
                    # Não interrompe o boot: os outros valores continuam.
                    continue
    except Exception:
        # Falha ao inspecionar não pode impedir a aplicação de subir.
        return feitos
    finally:
        conn.close()

    return feitos
