-- =====================================================================
-- Gestão Patrimonial Unificada — Schema PostgreSQL 16
-- DDL de produção com ENUMs nativos, MACADDR, JSONB, CHECKs e triggers.
--
-- Uso manual (sem alembic):
--   psql -U estoque -d estoque -f schema.sql
--
-- Observação: o backend também cria o schema via SQLAlchemy
-- (Base.metadata.create_all) usando tipos portáteis, o que permite rodar
-- em SQLite no desenvolvimento. Este arquivo documenta o schema otimizado
-- de produção com recursos nativos do PostgreSQL.
-- =====================================================================

BEGIN;

-- ---------------------------------------------------------------------
-- ENUMs
-- ---------------------------------------------------------------------
CREATE TYPE dominio AS ENUM ('ti', 'impressora', 'smartphone');
CREATE TYPE tipo_item AS ENUM ('ativo', 'consumivel');
CREATE TYPE status_ativo AS ENUM ('estoque', 'reservado', 'em_uso', 'manutencao', 'descartado', 'emprestado');
CREATE TYPE tipo_mov AS ENUM ('entrada', 'saida', 'transferencia', 'atribuicao', 'devolucao', 'baixa');
CREATE TYPE papel_usuario AS ENUM ('admin', 'ti', 'leitor', 'auditor');
CREATE TYPE status_manut AS ENUM ('aberta', 'em_andamento', 'concluida', 'cancelada');
CREATE TYPE tipo_impressao AS ENUM ('laser', 'jato', 'termica', 'matricial', 'plotter');
CREATE TYPE conectividade AS ENUM ('usb', 'rede', 'wifi', 'paralela', 'serial');
CREATE TYPE tipo_suprimento AS ENUM ('toner', 'cartucho', 'fita', 'cilindro', 'papel', 'outro');

-- ---------------------------------------------------------------------
-- Núcleo compartilhado
-- ---------------------------------------------------------------------

CREATE TABLE departamentos (
    id          SERIAL PRIMARY KEY,
    nome        VARCHAR(120) NOT NULL UNIQUE,
    sigla       VARCHAR(20),
    deleted_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE localizacoes (
    id          SERIAL PRIMARY KEY,
    nome        VARCHAR(120) NOT NULL,
    descricao   TEXT,
    deleted_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE fornecedores (
    id          SERIAL PRIMARY KEY,
    nome        VARCHAR(160) NOT NULL,
    cnpj        VARCHAR(18),
    contato     VARCHAR(120),
    telefone    VARCHAR(30),
    email       VARCHAR(160),
    deleted_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE categorias (
    id          SERIAL PRIMARY KEY,
    nome        VARCHAR(120) NOT NULL,
    dominio     dominio,               -- NULL = comum aos dois domínios
    descricao   TEXT,
    deleted_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE usuarios (
    id              SERIAL PRIMARY KEY,
    nome            VARCHAR(160) NOT NULL,
    email           VARCHAR(160) NOT NULL UNIQUE,
    senha_hash      VARCHAR(255) NOT NULL,
    papel           papel_usuario NOT NULL DEFAULT 'leitor',
    departamento_id INTEGER REFERENCES departamentos(id),
    ativo           BOOLEAN NOT NULL DEFAULT TRUE,
    chat_ia_ativo   BOOLEAN NOT NULL DEFAULT TRUE,
    tour_inicial_visto_em TIMESTAMPTZ,
    deleted_at      TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE sessoes_usuarios (
    id              VARCHAR(32) PRIMARY KEY,
    usuario_id      INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    refresh_hash    VARCHAR(64),
    expira_em       TIMESTAMPTZ NOT NULL,
    revogada_em     TIMESTAMPTZ,
    ultima_atividade_em TIMESTAMPTZ
);
CREATE INDEX ix_sessoes_usuarios_usuario_id ON sessoes_usuarios(usuario_id);
CREATE INDEX ix_sessoes_usuarios_expira_em ON sessoes_usuarios(expira_em);

CREATE TABLE chat_inventario_mensagens (
    id           SERIAL PRIMARY KEY,
    conversa_id  UUID NOT NULL,
    usuario_id   INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    planta_id    INTEGER REFERENCES plantas(id) ON DELETE CASCADE,
    inventarios  VARCHAR(128) NOT NULL,
    pergunta     TEXT NOT NULL,
    resposta     TEXT NOT NULL,
    resultados   JSON NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_chat_inventario_escopo
    ON chat_inventario_mensagens(usuario_id, planta_id, inventarios, conversa_id, id);
CREATE INDEX ix_chat_inventario_retencao ON chat_inventario_mensagens(created_at);

CREATE TABLE produtos (
    id              SERIAL PRIMARY KEY,
    sku             VARCHAR(80) NOT NULL UNIQUE,
    nome            VARCHAR(200) NOT NULL,
    descricao       TEXT,
    categoria_id    INTEGER REFERENCES categorias(id),
    fornecedor_id   INTEGER REFERENCES fornecedores(id),
    dominio         dominio NOT NULL,
    tipo_item       tipo_item NOT NULL DEFAULT 'consumivel',
    unidade         VARCHAR(20) DEFAULT 'un',
    estoque_minimo  INTEGER NOT NULL DEFAULT 0,
    preco_unitario  NUMERIC(12,2),
    deleted_at      TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE ativos (
    id                SERIAL PRIMARY KEY,
    dominio           dominio NOT NULL,
    tipo_item         tipo_item NOT NULL DEFAULT 'ativo',
    patrimonio        VARCHAR(80) NOT NULL UNIQUE,
    numero_serie      VARCHAR(160),
    modelo            VARCHAR(160),
    marca             VARCHAR(120),
    status            status_ativo NOT NULL DEFAULT 'estoque',
    categoria_id      INTEGER REFERENCES categorias(id),
    fornecedor_id     INTEGER REFERENCES fornecedores(id),
    localizacao_id    INTEGER REFERENCES localizacoes(id),
    departamento_id   INTEGER REFERENCES departamentos(id),
    data_aquisicao    DATE,
    data_garantia     DATE,
    valor             NUMERIC(14,2),
    observacoes       TEXT,
    qr_payload        TEXT,
    deleted_at        TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE movimentacoes (
    id                      SERIAL PRIMARY KEY,
    tipo                    tipo_mov NOT NULL,
    ativo_id                INTEGER REFERENCES ativos(id),
    produto_id              INTEGER REFERENCES produtos(id),
    quantidade              INTEGER NOT NULL DEFAULT 1,
    origem_localizacao_id   INTEGER REFERENCES localizacoes(id),
    destino_localizacao_id  INTEGER REFERENCES localizacoes(id),
    origem_usuario_id       INTEGER REFERENCES usuarios(id),
    destino_usuario_id      INTEGER REFERENCES usuarios(id),
    data_mov                TIMESTAMPTZ NOT NULL DEFAULT now(),
    observacoes             TEXT,
    usuario_id              INTEGER REFERENCES usuarios(id),
    deleted_at              TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- Movimentação referencia OU um ativo OU um produto (nunca ambos/nem nenhum)
    CONSTRAINT mov_ref_check CHECK (
        (ativo_id IS NOT NULL AND produto_id IS NULL) OR
        (ativo_id IS NULL AND produto_id IS NOT NULL)
    )
);

CREATE TABLE manutencoes (
    id                SERIAL PRIMARY KEY,
    ativo_id          INTEGER NOT NULL REFERENCES ativos(id),
    fornecedor_id     INTEGER REFERENCES fornecedores(id),
    status            status_manut NOT NULL DEFAULT 'aberta',
    descricao         TEXT,
    custo             NUMERIC(14,2),
    data_abertura     TIMESTAMPTZ NOT NULL DEFAULT now(),
    data_conclusao    TIMESTAMPTZ,
    tecnico           VARCHAR(160),
    observacoes       TEXT,
    deleted_at        TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE termos (
    id              SERIAL PRIMARY KEY,
    ativo_id        INTEGER NOT NULL REFERENCES ativos(id),
    usuario_id      INTEGER NOT NULL REFERENCES usuarios(id),
    hash_sha256     VARCHAR(64) NOT NULL,
    data_assinatura TIMESTAMPTZ NOT NULL DEFAULT now(),
    pdf_path        VARCHAR(500),
    observacoes     TEXT,
    entrega_elegivel BOOLEAN,
    deleted_at      TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE modelos_termo_entrega (
    id SERIAL PRIMARY KEY, nome VARCHAR(120) NOT NULL, url_publica VARCHAR(300) NOT NULL,
    prazo_horas INTEGER NOT NULL, exigir_agente BOOLEAN NOT NULL, campos JSON NOT NULL, paginas JSON NOT NULL,
    pdf BYTEA NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE entregas_termo (
    id SERIAL PRIMARY KEY, termo_id INTEGER NOT NULL REFERENCES termos(id) ON DELETE CASCADE,
    modelo_id INTEGER NOT NULL REFERENCES modelos_termo_entrega(id), criado_por INTEGER NOT NULL REFERENCES usuarios(id),
    destinatario VARCHAR(160) NOT NULL, login_ad VARCHAR(120) NOT NULL, colaborador VARCHAR(160) NOT NULL,
    estado VARCHAR(24) NOT NULL, convite_hash VARCHAR(64) UNIQUE NOT NULL, expira_em TIMESTAMPTZ NOT NULL,
    sessao_hash VARCHAR(64), sessao_expira_em TIMESTAMPTZ, desafio_hash VARCHAR(64) UNIQUE,
    desafio_expira_em TIMESTAMPTZ, respostas JSON, imagem_assinatura BYTEA, aceite_em TIMESTAMPTZ,
    assinado_em TIMESTAMPTZ, comprovante JSON, pdf_assinado BYTEA, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_entregas_termo_termo_id ON entregas_termo(termo_id);

CREATE TABLE anexos (
    id          SERIAL PRIMARY KEY,
    entidade    VARCHAR(40) NOT NULL,
    entidade_id INTEGER NOT NULL,
    nome_arquivo VARCHAR(255) NOT NULL,
    caminho     VARCHAR(500) NOT NULL,
    mime_type   VARCHAR(120),
    tamanho     INTEGER,
    uploaded_by INTEGER REFERENCES usuarios(id),
    deleted_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE logs_auditoria (
    id          BIGSERIAL PRIMARY KEY,
    usuario_id  INTEGER REFERENCES usuarios(id),
    acao        VARCHAR(40) NOT NULL,
    entidade    VARCHAR(40) NOT NULL,
    entidade_id INTEGER,
    ip          VARCHAR(45),
    diff        JSONB,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------
-- Extensão TI (1:1 com ativos)
-- ---------------------------------------------------------------------
CREATE TABLE ativos_ti (
    ativo_id           INTEGER PRIMARY KEY REFERENCES ativos(id) ON DELETE CASCADE,
    hostname           VARCHAR(120),
    mac_address        MACADDR,
    ip                 INET,
    so                 VARCHAR(120),
    dominio_ad         VARCHAR(120),
    cpu                VARCHAR(120),
    ram_gb             INTEGER,
    armazenamento_gb   INTEGER
);

-- ---------------------------------------------------------------------
-- Extensão Impressora (1:1 com ativos)
-- ---------------------------------------------------------------------
CREATE TABLE ativos_impressora (
    ativo_id          INTEGER PRIMARY KEY REFERENCES ativos(id) ON DELETE CASCADE,
    ip                VARCHAR(45),
    hostname          VARCHAR(120),
    driver            VARCHAR(200),
    tipo_impressao    tipo_impressao NOT NULL DEFAULT 'laser',
    colorida          BOOLEAN NOT NULL DEFAULT FALSE,
    contador_paginas  BIGINT NOT NULL DEFAULT 0,
    conectividade     conectividade NOT NULL DEFAULT 'rede'
);

CREATE TABLE ativos_smartphone (
    ativo_id          INTEGER PRIMARY KEY REFERENCES ativos(id) ON DELETE CASCADE,
    tipo              VARCHAR(20) NOT NULL DEFAULT 'smartphone',
    imei1             VARCHAR(15),
    imei2             VARCHAR(15),
    armazenamento_gb  INTEGER,
    cor               VARCHAR(40),
    so                VARCHAR(120),
    acessorios        JSON
);

CREATE INDEX ix_ativos_smartphone_imei1 ON ativos_smartphone (imei1);
CREATE INDEX ix_ativos_smartphone_imei2 ON ativos_smartphone (imei2);

CREATE TABLE linhas_moveis (
    id            SERIAL PRIMARY KEY,
    planta_id     INTEGER NOT NULL REFERENCES plantas(id),
    numero        VARCHAR(15) NOT NULL,
    operadora     VARCHAR(80) NOT NULL,
    plano         VARCHAR(80),
    chip_final    VARCHAR(6),
    valor_mensal  NUMERIC(10, 2),
    observacoes   TEXT,
    ativo_id      INTEGER UNIQUE REFERENCES ativos(id) ON DELETE SET NULL,
    desde         DATE,
    deleted_at    TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX uq_linhas_moveis_numero ON linhas_moveis (numero) WHERE deleted_at IS NULL;
CREATE INDEX ix_linhas_moveis_planta_id ON linhas_moveis (planta_id);

CREATE TABLE suprimentos_impressora (
    id                  SERIAL PRIMARY KEY,
    ativo_id            INTEGER NOT NULL REFERENCES ativos(id) ON DELETE CASCADE,
    tipo                tipo_suprimento NOT NULL,
    modelo              VARCHAR(160),
    cor                 VARCHAR(60),
    rendimento_paginas  INTEGER,
    estoque_atual       INTEGER NOT NULL DEFAULT 0,
    estoque_minimo      INTEGER NOT NULL DEFAULT 0,
    deleted_at          TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE leituras_contador (
    id            BIGSERIAL PRIMARY KEY,
    ativo_id      INTEGER NOT NULL REFERENCES ativos(id) ON DELETE CASCADE,
    data_leitura  TIMESTAMPTZ NOT NULL DEFAULT now(),
    contador      BIGINT NOT NULL,
    observacoes   TEXT,
    deleted_at    TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------
-- Índices
-- ---------------------------------------------------------------------
CREATE INDEX idx_ativos_dominio_status ON ativos (dominio, status);
CREATE INDEX idx_ativos_garantia ON ativos (data_garantia);
CREATE INDEX idx_ativos_qr ON ativos (qr_payload);
CREATE INDEX idx_produtos_dominio ON produtos (dominio);
CREATE INDEX idx_movimentacoes_data ON movimentacoes (data_mov DESC);
CREATE INDEX idx_movimentacoes_ativo ON movimentacoes (ativo_id);
CREATE INDEX idx_movimentacoes_produto ON movimentacoes (produto_id);
CREATE INDEX idx_manutencoes_ativo_status ON manutencoes (ativo_id, status);
CREATE INDEX idx_ativos_ti_hostname ON ativos_ti (hostname);
CREATE INDEX idx_ativos_impressora_ip ON ativos_impressora (ip);
CREATE INDEX idx_auditoria_entidade ON logs_auditoria (entidade, entidade_id);
CREATE INDEX idx_suprimentos_ativo ON suprimentos_impressora (ativo_id);

-- ---------------------------------------------------------------------
-- Trigger: atualiza updated_at automaticamente
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'departamentos','localizacoes','fornecedores','categorias','usuarios',
        'produtos','ativos','movimentacoes','manutencoes','termos','suprimentos_impressora'
    ]
    LOOP
        EXECUTE format(
            'CREATE TRIGGER trg_%I_updated_at BEFORE UPDATE ON %I
             FOR EACH ROW EXECUTE FUNCTION set_updated_at()', t, t);
    END LOOP;
END $$;

-- ---------------------------------------------------------------------
-- Trigger: ao abrir manutenção, muda status do ativo para 'manutencao'
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION on_manutencao_aberta() RETURNS trigger AS $$
BEGIN
    IF NEW.status = 'aberta' OR NEW.status = 'em_andamento' THEN
        UPDATE ativos SET status = 'manutencao'
        WHERE id = NEW.ativo_id AND status <> 'descartado';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_manutencao_aberta
AFTER INSERT OR UPDATE OF status ON manutencoes
FOR EACH ROW EXECUTE FUNCTION on_manutencao_aberta();

-- ---------------------------------------------------------------------
-- Trigger: ao concluir manutenção, restaura status anterior (estoque)
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION on_manutencao_concluida() RETURNS trigger AS $$
BEGIN
    IF NEW.status = 'concluida' THEN
        -- Restaura para 'em_uso' se havia usuário atribuído; senão 'estoque'
        UPDATE ativos a SET status = CASE
            WHEN EXISTS (
                SELECT 1 FROM movimentacoes m
                WHERE m.ativo_id = a.id
                  AND m.tipo = 'atribuicao'
                  AND m.deleted_at IS NULL
                ORDER BY m.data_mov DESC LIMIT 1
            ) THEN 'em_uso'::status_ativo
            ELSE 'estoque'::status_ativo
        END
        WHERE a.id = NEW.ativo_id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_manutencao_concluida
AFTER UPDATE OF status ON manutencoes
FOR EACH ROW
WHEN (OLD.status IS DISTINCT FROM NEW.status)
EXECUTE FUNCTION on_manutencao_concluida();

-- ---------------------------------------------------------------------
-- Administração: permissões por usuário, banco de fotos e dispositivos
-- ---------------------------------------------------------------------

-- Permissões granulares por usuário (NULL = derivado do papel).
-- Estrutura: {"inventarios": [...], "modulos": [...], "pode_escrever": bool, "pode_excluir": bool}
ALTER TABLE usuarios ADD COLUMN permissoes JSONB;

-- Banco de Fotos (estilo Zabbix): imagens reutilizáveis atribuíveis a ativos.
CREATE TABLE imagens (
    id          SERIAL PRIMARY KEY,
    nome        VARCHAR(160) NOT NULL,
    descricao   TEXT,
    tags        VARCHAR(200),
    dominio     dominio,                  -- NULL = comum aos dois inventários
    caminho     VARCHAR(500) NOT NULL,
    mime_type   VARCHAR(120),
    tamanho     INTEGER,
    uploaded_by INTEGER REFERENCES usuarios(id),
    deleted_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Foto principal do ativo.
ALTER TABLE ativos ADD COLUMN foto_id INTEGER REFERENCES imagens(id);
CREATE INDEX idx_ativos_foto ON ativos (foto_id);

-- Destino de impressão cadastrável (Raspberry Pi, compartilhamento UNC ou CUPS).
-- Exemplo: nome='Recepcao', hostname='RTAT0001', compartilhamento='\\RTAT0001\sip'
CREATE TABLE dispositivos_impressao (
    id               SERIAL PRIMARY KEY,
    nome             VARCHAR(160) NOT NULL,
    tipo             VARCHAR(30) NOT NULL DEFAULT 'agente',   -- agente | compartilhamento | cups
    hostname         VARCHAR(160),
    compartilhamento VARCHAR(300),
    agente_url       VARCHAR(300),
    fila_cups        VARCHAR(160),
    formato          VARCHAR(10) NOT NULL DEFAULT 'zpl',      -- zpl | tspl | pdf
    dominio          dominio,
    padrao           BOOLEAN NOT NULL DEFAULT FALSE,
    ativo            BOOLEAN NOT NULL DEFAULT TRUE,
    observacoes      TEXT,
    deleted_at       TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_dispositivos_padrao ON dispositivos_impressao (padrao);

CREATE TRIGGER trg_imagens_updated_at BEFORE UPDATE ON imagens
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER trg_dispositivos_updated_at BEFORE UPDATE ON dispositivos_impressao
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- ---------------------------------------------------------------------
-- Configuração do sistema (LDAP/AD) e templates de etiqueta
-- ---------------------------------------------------------------------

-- Origem do login: 'local' (senha no sistema, inclui o root) ou 'ad'.
ALTER TABLE usuarios ADD COLUMN origem VARCHAR(10) NOT NULL DEFAULT 'local';

-- Configuração global (linha única, id = 1).
-- A senha da conta de serviço é gravada CIFRADA (app/core/cripto.py).
CREATE TABLE configuracoes (
    id                       INTEGER PRIMARY KEY DEFAULT 1,
    ollama_url               VARCHAR(500),
    ollama_modelo            VARCHAR(250),
    ollama_chat_ativo        BOOLEAN NOT NULL DEFAULT TRUE,
    ollama_historico_dias    INTEGER,
    ia_provedor_externo     VARCHAR(20),
    ia_externa_ativa        BOOLEAN,
    ia_modelo_externo       VARCHAR(250),
    ia_token_externo        TEXT,
    sessao_inatividade_minutos INTEGER,
    impressoras_alerta_percentual INTEGER,
    impressoras_alertar_pecas BOOLEAN,
    ldap_ativo               BOOLEAN NOT NULL DEFAULT FALSE,
    ldap_servidor            VARCHAR(300),
    ldap_porta               INTEGER NOT NULL DEFAULT 636,
    ldap_tls                 BOOLEAN NOT NULL DEFAULT TRUE,
    ldap_permitir_sem_tls    BOOLEAN NOT NULL DEFAULT FALSE,
    ldap_base_dn             VARCHAR(300),
    ldap_bind_dn             VARCHAR(300),
    ldap_bind_senha          VARCHAR(500),
    ldap_filtro_usuario      VARCHAR(300) NOT NULL DEFAULT '(sAMAccountName={usuario})',
    ldap_grupo_acesso        VARCHAR(300),   -- ex.: YM_ESTOQUE_TI
    ldap_grupo_admin         VARCHAR(300),
    ldap_provisionar         BOOLEAN NOT NULL DEFAULT TRUE,
    ldap_grupos_aninhados    BOOLEAN NOT NULL DEFAULT TRUE,
    ldap_ignorar_certificado BOOLEAN NOT NULL DEFAULT FALSE,
    ldap_admin_por_cargo     BOOLEAN NOT NULL DEFAULT FALSE,
    ldap_ultimo_teste_ok     VARCHAR(40),
    ldap_ultimo_teste_msg    TEXT,
    -- Política do vínculo dos agentes (1.2): fila de aprovação e AD.
    agente_aprovacao_automatica   BOOLEAN NOT NULL DEFAULT TRUE,
    agente_dominios_permitidos    TEXT,
    smartphones_liberados         BOOLEAN,
    tv_enderecos                  TEXT,
    agente_verificar_conta_ad     BOOLEAN NOT NULL DEFAULT TRUE,
    agente_aprovar_com_codigo     BOOLEAN NOT NULL DEFAULT FALSE,
    agente_exigir_codigo          BOOLEAN NOT NULL DEFAULT FALSE,
    agente_aprovar_reinstalacao   BOOLEAN NOT NULL DEFAULT TRUE,
    agente_suspender_ad_desativado BOOLEAN NOT NULL DEFAULT TRUE,
    agente_aceitar_token_legado   BOOLEAN NOT NULL DEFAULT TRUE,
    deleted_at               TIMESTAMPTZ,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT configuracao_unica CHECK (id = 1)
);

-- Templates de etiqueta (layout configurável; `config` guarda o detalhamento).
CREATE TABLE templates_etiqueta (
    id          SERIAL PRIMARY KEY,
    nome        VARCHAR(160) NOT NULL,
    descricao   TEXT,
    largura_mm  NUMERIC(6,2) NOT NULL DEFAULT 100.0,
    altura_mm   NUMERIC(6,2) NOT NULL DEFAULT 50.0,
    dpi         INTEGER NOT NULL DEFAULT 203,
    dominio     dominio,
    padrao      BOOLEAN NOT NULL DEFAULT FALSE,
    config      JSONB NOT NULL DEFAULT '{}'::jsonb,
    deleted_at  TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Cada dispositivo pode ter o seu template (NULL = usa o padrão).
ALTER TABLE dispositivos_impressao
    ADD COLUMN template_id INTEGER REFERENCES templates_etiqueta(id);

CREATE TRIGGER trg_configuracoes_updated_at BEFORE UPDATE ON configuracoes
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER trg_templates_updated_at BEFORE UPDATE ON templates_etiqueta
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- ===========================================================================
-- Software, licenças e locação
-- ===========================================================================
-- Duas frentes que chegaram depois do esquema original e nunca foram
-- refletidas aqui: os CONTRATOS (locação de equipamento) e o inventário de
-- SOFTWARE/LICENÇAS.
--
-- Uma instalação PostgreSQL que siga este arquivo ficava sem as tabelas — e
-- só funcionava com `AUTO_CREATE_TABLES` ligado. Este bloco fecha isso.
--
-- Os `IF NOT EXISTS` permitem rodar sobre uma base que já tenha as tabelas
-- criadas pelo SQLAlchemy: nada é sobrescrito nem perdido.

-- --- Locação: colunas novas no ativo -------------------------------------
-- `forma_aquisicao` é opcional: "não informado" e "comprado" são estados
-- diferentes, e preencher por padrão fazia o financeiro contar como
-- patrimônio próprio algo sem origem conhecida.
--
-- Os ativos criados antes deste campo existir continuam 'comprado' — na
-- época, era a única leitura possível. Não há migração de dado: o default
-- abaixo só se aplica a instalações que ainda não têm a coluna.
ALTER TABLE ativos
    ADD COLUMN IF NOT EXISTS forma_aquisicao VARCHAR(20) DEFAULT 'comprado';

-- Instalações que já rodaram o comando acima receberam `NOT NULL`. A
-- relaxação é feita em `init_db` (`_relaxar_colunas_agora_opcionais`), que
-- pode rodar sem erro em toda inicialização.
ALTER TABLE ativos
    ALTER COLUMN forma_aquisicao DROP NOT NULL;
ALTER TABLE ativos
    ADD COLUMN IF NOT EXISTS contrato_id INTEGER;
ALTER TABLE ativos
    ADD COLUMN IF NOT EXISTS valor_residual NUMERIC(14, 2);

-- --- Contratos -----------------------------------------------------------
CREATE TABLE IF NOT EXISTS contratos (
    id              SERIAL PRIMARY KEY,
    numero          VARCHAR(80) NOT NULL UNIQUE,
    tipo            VARCHAR(20) NOT NULL DEFAULT 'locacao',
    planta_id       INTEGER REFERENCES plantas(id),
    fornecedor_id   INTEGER REFERENCES fornecedores(id),
    inicio          DATE NOT NULL,
    fim             DATE,
    valor_mensal    NUMERIC(14, 2),
    valor_total     NUMERIC(14, 2),
    dia_vencimento  INTEGER,
    observacoes     TEXT,
    deleted_at      TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- A FK do ativo para o contrato entra DEPOIS: na primeira execução a tabela
-- `contratos` ainda não existia quando `ativos` foi criada.
DO $$
BEGIN
    ALTER TABLE ativos
        ADD CONSTRAINT fk_ativos_contrato
        FOREIGN KEY (contrato_id) REFERENCES contratos(id);
EXCEPTION
    WHEN duplicate_object THEN NULL;
END $$;

CREATE INDEX IF NOT EXISTS ix_ativos_contrato ON ativos(contrato_id);
CREATE INDEX IF NOT EXISTS ix_ativos_forma ON ativos(forma_aquisicao);

-- --- Software ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS softwares (
    id           SERIAL PRIMARY KEY,
    nome         VARCHAR(200) NOT NULL,
    fabricante   VARCHAR(120),
    versao       VARCHAR(60),
    categoria    VARCHAR(80),
    plataforma   VARCHAR(20) NOT NULL DEFAULT 'windows',
    descricao    TEXT,
    -- Padrões de reconhecimento separados por ';', casados contra o nome que
    -- o agente reporta. Sem eles o cruzamento não acha nada — ver
    -- app/services/conformidade.py.
    padroes      TEXT,
    site         VARCHAR(300),
    obrigatorio  BOOLEAN NOT NULL DEFAULT false,
    proibido     BOOLEAN NOT NULL DEFAULT false,
    planta_id    INTEGER REFERENCES plantas(id),
    deleted_at   TIMESTAMPTZ,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_softwares_nome ON softwares(nome);
CREATE INDEX IF NOT EXISTS ix_softwares_fabricante ON softwares(fabricante);

-- --- Licenças ------------------------------------------------------------
-- ATENÇÃO: a chave NÃO é gravada em claro.
--   chave_cifrada   → o valor, cifrado com a chave mestra (app/core/segredos.py)
--   chave_versao    → qual chave mestra abriu aquele valor (rotação)
--   chave_impressao → as 4 últimas posições, para conferência humana
--   chave_hash      → SHA-256 normalizado, para achar duplicata SEM decifrar
--
-- A chave mestra NÃO fica neste banco: sem ela, estas colunas são
-- irrecuperáveis, e é isso que impede que quem rouba o dump leia as licenças.
CREATE TABLE IF NOT EXISTS licencas (
    id               SERIAL PRIMARY KEY,
    software_id      INTEGER NOT NULL REFERENCES softwares(id),
    tipo             VARCHAR(20) NOT NULL,
    situacao         VARCHAR(20) NOT NULL DEFAULT 'ativa',
    chave_cifrada    BYTEA,
    chave_versao     INTEGER NOT NULL DEFAULT 1,
    chave_impressao  VARCHAR(8),
    chave_hash       VARCHAR(64),
    seats            INTEGER NOT NULL DEFAULT 1,
    -- Como a licença é CONTADA: por máquina ou por pessoa.
    --
    -- O agente conta máquinas; a licença conta seats. Para Office LTSC os dois
    -- são a mesma coisa. Para Microsoft 365 e Adobe CC NÃO são — o seat é
    -- por pessoa, e uma pessoa pode usar dois computadores.
    --
    -- O padrão 'dispositivo' existe para os registros anteriores a este
    -- campo. Na criação pela API o valor é OBRIGATÓRIO: o sistema pergunta
    -- em vez de assumir, porque um padrão silencioso deixaria o cálculo
    -- errado sem ninguém perceber.
    metrica          VARCHAR(20) NOT NULL DEFAULT 'dispositivo',
    validade         DATE,
    numero_pedido    VARCHAR(80),
    fornecedor_id    INTEGER REFERENCES fornecedores(id),
    -- Assinatura SaaS É locação: reusa o contrato, com mensalidade e
    -- vencimento — e o alerta de vencimento que já existe.
    contrato_id      INTEGER REFERENCES contratos(id),
    valor            NUMERIC(14, 2),
    valor_mensal     NUMERIC(14, 2),
    data_compra      DATE,
    observacoes      TEXT,
    planta_id        INTEGER REFERENCES plantas(id),
    deleted_at       TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_licencas_software ON licencas(software_id);
CREATE INDEX IF NOT EXISTS ix_licencas_validade ON licencas(validade);
-- Índice no hash: a checagem de duplicata é por igualdade, e não pode
-- exigir varredura da tabela inteira a cada cadastro.
CREATE INDEX IF NOT EXISTS ix_licencas_chave_hash ON licencas(chave_hash);

-- --- Software instalado (o que o agente do Nexus reporta) ---------------
CREATE TABLE IF NOT EXISTS softwares_instalados (
    id           SERIAL PRIMARY KEY,
    ativo_id     INTEGER NOT NULL REFERENCES ativos(id),
    -- O nome como o agente mandou, SEM normalizar: é o que permite explicar
    -- depois por que uma instalação contou (ou não) e corrigir o padrão.
    nome         VARCHAR(300) NOT NULL,
    versao       VARCHAR(80),
    fabricante   VARCHAR(120),
    dominio      VARCHAR(20),
    origem       VARCHAR(40) NOT NULL DEFAULT 'agente',
    coletado_em  TIMESTAMPTZ,
    -- Qual software cadastrado reconheceu esta instalação. Nulo = nenhum,
    -- e nulo é o caso que vira "sem licença" no relatório.
    software_id  INTEGER REFERENCES softwares(id),
    deleted_at   TIMESTAMPTZ,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_instalados_ativo ON softwares_instalados(ativo_id);
CREATE INDEX IF NOT EXISTS ix_instalados_nome ON softwares_instalados(nome);
CREATE INDEX IF NOT EXISTS ix_instalados_software ON softwares_instalados(software_id);
CREATE INDEX IF NOT EXISTS ix_instalados_dominio ON softwares_instalados(dominio);

-- --- Atribuições ---------------------------------------------------------
-- Uma licença aplicada numa MÁQUINA (Office LTSC, AutoCAD) ou numa PESSOA
-- (Microsoft 365, Adobe CC). Exatamente um dos dois é preenchido — modelar
-- só um caso obrigaria a inventar um "ativo virtual" para representar gente.
CREATE TABLE IF NOT EXISTS atribuicoes_licenca (
    id                SERIAL PRIMARY KEY,
    licenca_id        INTEGER NOT NULL REFERENCES licencas(id),
    ativo_id          INTEGER REFERENCES ativos(id),
    usuario_id        INTEGER REFERENCES usuarios(id),
    versao_instalada  VARCHAR(60),
    data_atribuicao   DATE,
    origem            VARCHAR(40),
    observacoes       TEXT,
    deleted_at        TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_atribuicao_um_dono
        CHECK ((ativo_id IS NULL) <> (usuario_id IS NULL))
);
CREATE INDEX IF NOT EXISTS ix_atribuicoes_licenca ON atribuicoes_licenca(licenca_id);
CREATE INDEX IF NOT EXISTS ix_atribuicoes_ativo ON atribuicoes_licenca(ativo_id);
CREATE INDEX IF NOT EXISTS ix_atribuicoes_usuario ON atribuicoes_licenca(usuario_id);

-- --- Gatilhos de updated_at ----------------------------------------------
CREATE TRIGGER trg_contratos_updated_at BEFORE UPDATE ON contratos
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER trg_softwares_updated_at BEFORE UPDATE ON softwares
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER trg_licencas_updated_at BEFORE UPDATE ON licencas
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER trg_instalados_updated_at BEFORE UPDATE ON softwares_instalados
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER trg_atribuicoes_updated_at BEFORE UPDATE ON atribuicoes_licenca
FOR EACH ROW EXECUTE FUNCTION set_updated_at();


COMMIT;

-- ===========================================================================
-- Notificacoes por e-mail
-- ===========================================================================
--
--   config_smtp               a conta de envio e a mensagem padrao
--   avisos_email              quem recebe e quando, por emprestimo,
--                             transferencia, contrato ou impressora
--   emails_enviados           o que ja saiu, para nao repetir
--
-- templates_notificacao e preferencias_notificacao eram a configuracao
-- antiga. Nada mais as le; ficam para nao apagar dado de quem atualiza.
-- ===========================================================================

CREATE TABLE IF NOT EXISTS config_smtp (
    id                SERIAL PRIMARY KEY,
    ativo             BOOLEAN NOT NULL DEFAULT FALSE,
    host              VARCHAR(200),
    porta             INTEGER NOT NULL DEFAULT 587,
    seguranca         VARCHAR(12) NOT NULL DEFAULT 'tls',
    usuario           VARCHAR(200),
    senha_cifrada     BYTEA,
    senha_versao      INTEGER,
    remetente_email   VARCHAR(200),
    remetente_nome    VARCHAR(120) NOT NULL DEFAULT 'Nexus',
    responder_para    VARCHAR(200),
    assunto_prefixo   VARCHAR(40) NOT NULL DEFAULT '[Nexus]',
    hora_inicio       INTEGER NOT NULL DEFAULT 7,
    hora_fim          INTEGER NOT NULL DEFAULT 19,
    saudacao          VARCHAR(200),
    assinatura        TEXT,
    assinatura_email  JSON,
    assinatura_logo   BYTEA,
    atualizado_em     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_por_id INTEGER REFERENCES usuarios(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS templates_notificacao (
    id                SERIAL PRIMARY KEY,
    chave             VARCHAR(60) NOT NULL UNIQUE,
    assunto           VARCHAR(300),
    corpo             TEXT,
    atualizado_em     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_por_id INTEGER REFERENCES usuarios(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS ix_templates_notificacao_chave ON templates_notificacao (chave);

CREATE TABLE IF NOT EXISTS preferencias_notificacao (
    id            SERIAL PRIMARY KEY,
    usuario_id    INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    chave         VARCHAR(60) NOT NULL,
    ativo         BOOLEAN NOT NULL DEFAULT TRUE,
    frequencia    VARCHAR(12) NOT NULL DEFAULT 'diaria',
    hora          INTEGER NOT NULL DEFAULT 8,
    dias_semana   VARCHAR(20),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_preferencia_usuario_chave UNIQUE (usuario_id, chave)
);

CREATE INDEX IF NOT EXISTS ix_preferencias_notificacao_usuario_id ON preferencias_notificacao (usuario_id);
CREATE INDEX IF NOT EXISTS ix_preferencias_notificacao_chave ON preferencias_notificacao (chave);

CREATE TABLE IF NOT EXISTS avisos_email (
    id                SERIAL PRIMARY KEY,
    tipo              VARCHAR(20) NOT NULL,
    referencia_id     INTEGER NOT NULL,
    config            JSON NOT NULL,
    estado            JSON NOT NULL,
    atualizado_em     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    atualizado_por_id INTEGER REFERENCES usuarios(id) ON DELETE SET NULL,
    CONSTRAINT uq_aviso_email_objeto UNIQUE (tipo, referencia_id)
);

CREATE INDEX IF NOT EXISTS ix_avisos_email_atualizado_por_id ON avisos_email (atualizado_por_id);

CREATE TABLE IF NOT EXISTS emails_enviados (
    id           SERIAL PRIMARY KEY,
    usuario_id   INTEGER REFERENCES usuarios(id) ON DELETE CASCADE,
    chave        VARCHAR(60) NOT NULL,
    referencia   VARCHAR(80),
    destinatario VARCHAR(200) NOT NULL,
    assunto      VARCHAR(300) NOT NULL,
    resumo       TEXT,
    enviado_em   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ok           BOOLEAN NOT NULL DEFAULT TRUE,
    erro         TEXT
);

CREATE INDEX IF NOT EXISTS ix_emails_enviados_usuario_id ON emails_enviados (usuario_id);
CREATE INDEX IF NOT EXISTS ix_emails_enviados_chave ON emails_enviados (chave);
CREATE INDEX IF NOT EXISTS ix_emails_enviados_referencia ON emails_enviados (referencia);
CREATE INDEX IF NOT EXISTS ix_emails_enviados_enviado_em ON emails_enviados (enviado_em);


Agentes — instalacao, tokens de maquina e fila de cadastro
   ===================================================================== */

CREATE TABLE IF NOT EXISTS codigos_instalacao (
	id SERIAL NOT NULL, 
	codigo_hash VARCHAR(64) NOT NULL, 
	prefixo VARCHAR(16) NOT NULL, 
	rotulo VARCHAR(120), 
	usos_max INTEGER NOT NULL, 
	usos_feitos INTEGER NOT NULL, 
	expira_em TIMESTAMP WITH TIME ZONE NOT NULL, 
	revogado_em TIMESTAMP WITH TIME ZONE, 
	criado_por_id INTEGER, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	deleted_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(criado_por_id) REFERENCES usuarios (id)
);

CREATE TABLE IF NOT EXISTS tokens_agente (
	id SERIAL NOT NULL, 
	token_hash VARCHAR(64) NOT NULL, 
	prefixo VARCHAR(16) NOT NULL, 
	ativo_id INTEGER NOT NULL, 
	hostname VARCHAR(120), 
	serial VARCHAR(120), 
	ultimo_uso_em TIMESTAMP WITH TIME ZONE, 
	ultimo_contato_acoes_em TIMESTAMP WITH TIME ZONE,
	ultimo_ip VARCHAR(64), 
	revogado_em TIMESTAMP WITH TIME ZONE, 
	-- Falso nos vínculos do agente 1.2: a credencial é a sessão curta.
	aceita_token_fixo BOOLEAN NOT NULL DEFAULT TRUE,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	deleted_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(ativo_id) REFERENCES ativos (id)
);

/* Agente 1.2: cada máquina se identifica pela própria chave (ECDSA P-256,
   no TPM quando existe). A fila de aprovação é a lista dos pendentes. */
CREATE TABLE IF NOT EXISTS dispositivos_agente (
	id SERIAL PRIMARY KEY,
	chave_publica VARCHAR(200) NOT NULL,
	chave_hash VARCHAR(64) NOT NULL UNIQUE,
	protecao VARCHAR(20),
	sistema VARCHAR(20),
	versao_agente VARCHAR(40),
	estado VARCHAR(20) NOT NULL DEFAULT 'pendente',
	motivos VARCHAR(400),
	motivo_estado VARCHAR(400),
	codigo_conferencia VARCHAR(12) NOT NULL,
	hostname VARCHAR(120),
	dominio VARCHAR(160),
	no_dominio BOOLEAN NOT NULL DEFAULT FALSE,
	serial VARCHAR(120),
	uuid_placa VARCHAR(64),
	sid_maquina VARCHAR(64),
	mac VARCHAR(64),
	ip VARCHAR(64),
	so VARCHAR(160),
	fabricante VARCHAR(120),
	modelo VARCHAR(160),
	usuario VARCHAR(160),
	inventario_json TEXT,
	codigo_id INTEGER REFERENCES codigos_instalacao (id),
	planta_id INTEGER REFERENCES plantas (id),
	ativo_id INTEGER REFERENCES ativos (id),
	token_agente_id INTEGER REFERENCES tokens_agente (id),
	substituido_por_id INTEGER REFERENCES dispositivos_agente (id),
	visto_em TIMESTAMP WITH TIME ZONE,
	avaliado_em TIMESTAMP WITH TIME ZONE,
	aprovacao VARCHAR(30),
	aprovado_em TIMESTAMP WITH TIME ZONE,
	aprovado_por_id INTEGER REFERENCES usuarios (id),
	decidido_em TIMESTAMP WITH TIME ZONE,
	decidido_por_id INTEGER REFERENCES usuarios (id),
	ad_estado VARCHAR(20),
	ad_verificado_em TIMESTAMP WITH TIME ZONE,
	ignorar_ad BOOLEAN NOT NULL DEFAULT FALSE,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	deleted_at TIMESTAMP WITH TIME ZONE
);

CREATE INDEX IF NOT EXISTS ix_dispositivos_agente_estado ON dispositivos_agente (estado, id);
CREATE INDEX IF NOT EXISTS ix_dispositivos_agente_ativo ON dispositivos_agente (ativo_id, estado);
CREATE INDEX IF NOT EXISTS ix_dispositivos_agente_hostname ON dispositivos_agente (hostname);
CREATE INDEX IF NOT EXISTS ix_dispositivos_agente_serial ON dispositivos_agente (serial);
CREATE INDEX IF NOT EXISTS ix_dispositivos_agente_uuid_placa ON dispositivos_agente (uuid_placa);

CREATE TABLE IF NOT EXISTS desafios_agente (
	id SERIAL PRIMARY KEY,
	dispositivo_id INTEGER NOT NULL REFERENCES dispositivos_agente (id) ON DELETE CASCADE,
	valor_hash VARCHAR(64) NOT NULL UNIQUE,
	expira_em TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_desafios_agente_dispositivo_id ON desafios_agente (dispositivo_id);

/* Credencial de 1 hora de um dispositivo aprovado (só o hash). */
CREATE TABLE IF NOT EXISTS sessoes_agente (
	id SERIAL PRIMARY KEY,
	dispositivo_id INTEGER NOT NULL REFERENCES dispositivos_agente (id) ON DELETE CASCADE,
	token_agente_id INTEGER NOT NULL REFERENCES tokens_agente (id),
	token_hash VARCHAR(64) NOT NULL UNIQUE,
	criada_em TIMESTAMP WITH TIME ZONE NOT NULL,
	expira_em TIMESTAMP WITH TIME ZONE NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_sessoes_agente_dispositivo_id ON sessoes_agente (dispositivo_id);

CREATE TABLE IF NOT EXISTS coletas_agente_lote (
	id SERIAL PRIMARY KEY,
	planta_id INTEGER REFERENCES plantas (id),
	solicitante_nome VARCHAR(160) NOT NULL,
	solicitada_em TIMESTAMP WITH TIME ZONE NOT NULL,
	total INTEGER NOT NULL,
	sem_agente INTEGER NOT NULL,
	ja_solicitados INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_coletas_agente_lote_planta_id ON coletas_agente_lote (planta_id);

CREATE TABLE IF NOT EXISTS acoes_agente (
	id SERIAL PRIMARY KEY,
	token_id INTEGER NOT NULL REFERENCES tokens_agente (id),
	ativo_id INTEGER NOT NULL REFERENCES ativos (id),
	planta_id INTEGER REFERENCES plantas (id),
	solicitante_id INTEGER REFERENCES usuarios (id) ON DELETE SET NULL,
	solicitante_nome VARCHAR(160) NOT NULL,
	tipo VARCHAR(32) NOT NULL,
	estado VARCHAR(20) NOT NULL,
	solicitada_em TIMESTAMP WITH TIME ZONE NOT NULL,
	expira_em TIMESTAMP WITH TIME ZONE NOT NULL,
	encerrada_em TIMESTAMP WITH TIME ZONE,
	resultado VARCHAR(32),
	lote_id INTEGER REFERENCES coletas_agente_lote (id),
	lote_alvo VARCHAR(160),
	lote_entregue_em TIMESTAMP WITH TIME ZONE
);

CREATE INDEX IF NOT EXISTS ix_acoes_agente_fila ON acoes_agente (token_id, estado, id);
CREATE INDEX IF NOT EXISTS ix_acoes_agente_historico ON acoes_agente (ativo_id, planta_id, id);
CREATE INDEX IF NOT EXISTS ix_acoes_agente_lote_entrega ON acoes_agente (lote_entregue_em);
CREATE INDEX IF NOT EXISTS ix_acoes_agente_lote_itens ON acoes_agente (lote_id, id);

CREATE TABLE IF NOT EXISTS equipamentos_pendentes (
	id SERIAL NOT NULL, 
	serial_bruto VARCHAR(120), 
	hostname VARCHAR(120), 
	mac VARCHAR(64), 
	ip VARCHAR(64), 
	payload_json TEXT NOT NULL, 
	motivo VARCHAR(40) NOT NULL, 
	visto_em TIMESTAMP WITH TIME ZONE NOT NULL, 
	ultima_vez_em TIMESTAMP WITH TIME ZONE, 
	resolvido_em TIMESTAMP WITH TIME ZONE, 
	resolvido_por_id INTEGER, 
	ativo_criado_id INTEGER, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	deleted_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(resolvido_por_id) REFERENCES usuarios (id), 
	FOREIGN KEY(ativo_criado_id) REFERENCES ativos (id)
);

/* =====================================================================
   Historico de alteracoes de hardware (agente)
   ===================================================================== */

CREATE TABLE IF NOT EXISTS historico_inventario (
	id SERIAL NOT NULL, 
	ativo_id INTEGER NOT NULL, 
	quando TIMESTAMP WITH TIME ZONE NOT NULL, 
	hash VARCHAR(64) NOT NULL, 
	snapshot_json TEXT NOT NULL, 
	mudancas_json TEXT NOT NULL, 
	origem VARCHAR(20) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	deleted_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(ativo_id) REFERENCES ativos (id)
);

/* =====================================================================
   Usuarios que ja usaram cada ativo (agente)
   ===================================================================== */

CREATE TABLE IF NOT EXISTS usuarios_do_ativo (
	id SERIAL NOT NULL, 
	ativo_id INTEGER NOT NULL, 
	nome VARCHAR(120) NOT NULL, 
	primeira_vez TIMESTAMP WITH TIME ZONE NOT NULL, 
	ultimo_login TIMESTAMP WITH TIME ZONE NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	deleted_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(ativo_id) REFERENCES ativos (id)
);

/* =====================================================================
   Kanban: buckets, atividades, checklist e responsaveis
   ===================================================================== */

CREATE TABLE IF NOT EXISTS kanban_buckets (
	id SERIAL NOT NULL, 
	planta_id INTEGER, 
	nome VARCHAR(80) NOT NULL, 
	ordem INTEGER NOT NULL, 
	cor VARCHAR(20), 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	deleted_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(planta_id) REFERENCES plantas (id)
);

CREATE TABLE IF NOT EXISTS kanban_atividades (
	id SERIAL NOT NULL, 
	bucket_id INTEGER NOT NULL, 
	titulo VARCHAR(200) NOT NULL, 
	descricao TEXT, 
	ordem INTEGER NOT NULL, 
	prazo TIMESTAMP WITH TIME ZONE, 
	concluida_em TIMESTAMP WITH TIME ZONE, 
	criado_por_id INTEGER, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	deleted_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(bucket_id) REFERENCES kanban_buckets (id), 
	FOREIGN KEY(criado_por_id) REFERENCES usuarios (id)
);

CREATE TABLE IF NOT EXISTS kanban_itens (
	id SERIAL NOT NULL, 
	atividade_id INTEGER NOT NULL, 
	texto VARCHAR(300) NOT NULL, 
	feito BOOLEAN NOT NULL, 
	ordem INTEGER NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	deleted_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(atividade_id) REFERENCES kanban_atividades (id)
);

CREATE TABLE IF NOT EXISTS kanban_responsaveis (
	id SERIAL NOT NULL, 
	atividade_id INTEGER NOT NULL, 
	usuario_id INTEGER NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	deleted_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_kanban_responsavel UNIQUE (atividade_id, usuario_id), 
	FOREIGN KEY(atividade_id) REFERENCES kanban_atividades (id), 
	FOREIGN KEY(usuario_id) REFERENCES usuarios (id)
);
-- Kanban: arquivamento. Excluir coluna leva as atividades junto, sem volta;
-- arquivar tira do quadro e deixa a porta aberta para restaurar.
ALTER TABLE kanban_buckets
    ADD COLUMN IF NOT EXISTS arquivado_em TIMESTAMPTZ;

ALTER TABLE kanban_atividades
    ADD COLUMN IF NOT EXISTS arquivada_em TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS ix_kanban_atividades_arquivada_em
    ON kanban_atividades(arquivada_em);
-- Cadastros de apoio por planta. Nullable: as linhas criadas antes deste
-- escopo continuam visiveis a todas as plantas, porque ativos e usuarios
-- ja apontam para elas.
ALTER TABLE departamentos ADD COLUMN IF NOT EXISTS planta_id INTEGER REFERENCES plantas(id);
ALTER TABLE localizacoes ADD COLUMN IF NOT EXISTS planta_id INTEGER REFERENCES plantas(id);
ALTER TABLE fornecedores ADD COLUMN IF NOT EXISTS planta_id INTEGER REFERENCES plantas(id);
ALTER TABLE categorias   ADD COLUMN IF NOT EXISTS planta_id INTEGER REFERENCES plantas(id);

CREATE INDEX IF NOT EXISTS ix_departamentos_planta_id ON departamentos(planta_id);
CREATE INDEX IF NOT EXISTS ix_localizacoes_planta_id  ON localizacoes(planta_id);
CREATE INDEX IF NOT EXISTS ix_fornecedores_planta_id  ON fornecedores(planta_id);
CREATE INDEX IF NOT EXISTS ix_categorias_planta_id    ON categorias(planta_id);
/* =====================================================================
   Mapa 3D: projeto da planta e posicao dos ativos
   ===================================================================== */

CREATE TABLE IF NOT EXISTS mapas_projeto (
	id SERIAL NOT NULL,
	planta_id INTEGER NOT NULL,
	imagem VARCHAR(300),
	largura_px INTEGER,
	altura_px INTEGER,
	escala_metros_por_pixel FLOAT NOT NULL,
	paredes TEXT,
	observacoes TEXT,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	deleted_at TIMESTAMP WITH TIME ZONE,
	PRIMARY KEY (id),
	UNIQUE (planta_id),
	FOREIGN KEY(planta_id) REFERENCES plantas (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_mapas_projeto_planta_id ON mapas_projeto (planta_id);

ALTER TABLE ativos ADD COLUMN IF NOT EXISTS mapa_x FLOAT;
ALTER TABLE ativos ADD COLUMN IF NOT EXISTS mapa_z FLOAT;
ALTER TABLE ativos ADD COLUMN IF NOT EXISTS mapa_rotacao FLOAT;
ALTER TABLE ativos ADD COLUMN IF NOT EXISTS mapa_escala FLOAT;

-- Perfis de acesso e o acesso de cada pessoa por planta (planta nula = todas).
ALTER TABLE plantas ADD COLUMN IF NOT EXISTS satelite BOOLEAN NOT NULL DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS perfis_acesso (
    id SERIAL PRIMARY KEY,
    chave VARCHAR(40) UNIQUE,
    nome VARCHAR(120) NOT NULL,
    descricao TEXT,
    permissoes JSON NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS acessos_usuario (
    id SERIAL PRIMARY KEY,
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    planta_id INTEGER REFERENCES plantas(id) ON DELETE CASCADE,
    perfil_id INTEGER NOT NULL REFERENCES perfis_acesso(id),
    mudancas JSON NOT NULL,
    CONSTRAINT uq_acessos_usuario_planta UNIQUE (usuario_id, planta_id)
);

CREATE INDEX IF NOT EXISTS ix_acessos_usuario_usuario_id ON acessos_usuario (usuario_id);
CREATE INDEX IF NOT EXISTS ix_acessos_usuario_planta_id ON acessos_usuario (planta_id);
CREATE INDEX IF NOT EXISTS ix_acessos_usuario_perfil_id ON acessos_usuario (perfil_id);

-- Grupos de acesso da versão anterior: lidos uma vez, na conversão para perfis.
CREATE TABLE IF NOT EXISTS grupos_acesso (
    id SERIAL PRIMARY KEY,
    nome VARCHAR(120) NOT NULL,
    descricao TEXT,
    regras JSON NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS usuarios_grupos_acesso (
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    grupo_id INTEGER NOT NULL REFERENCES grupos_acesso(id) ON DELETE CASCADE,
    PRIMARY KEY (usuario_id, grupo_id)
);

CREATE INDEX IF NOT EXISTS ix_usuarios_grupos_acesso_grupo_id ON usuarios_grupos_acesso (grupo_id);

CREATE TABLE IF NOT EXISTS ajustes_acesso_usuario (
    usuario_id INTEGER PRIMARY KEY REFERENCES usuarios(id) ON DELETE CASCADE,
    ajustes JSON NOT NULL
);

CREATE TABLE IF NOT EXISTS credenciais_integracao (
    id SERIAL PRIMARY KEY,
    nome VARCHAR(100) NOT NULL,
    segredo_hash VARCHAR(64) NOT NULL UNIQUE,
    prefixo VARCHAR(16) NOT NULL,
    permissoes JSON NOT NULL,
    expira_em TIMESTAMPTZ NOT NULL,
    revogado_em TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS chamados_integracao (
    id SERIAL PRIMARY KEY,
    ativo_id INTEGER NOT NULL REFERENCES ativos(id) ON DELETE CASCADE,
    referencia VARCHAR(100) NOT NULL,
    titulo VARCHAR(200),
    situacao VARCHAR(60),
    url VARCHAR(2048),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_chamado_integracao_ativo_ref UNIQUE (ativo_id, referencia)
);

-- Cadastros: gestor, centro de custo e arquivamento do departamento; campos
-- extras que a empresa define para a ficha do ativo.
ALTER TABLE departamentos ADD COLUMN IF NOT EXISTS gestor_id INTEGER REFERENCES usuarios(id);
ALTER TABLE departamentos ADD COLUMN IF NOT EXISTS centro_custo VARCHAR(30);
ALTER TABLE departamentos ADD COLUMN IF NOT EXISTS arquivado_em TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS ix_departamentos_centro_custo ON departamentos (centro_custo);
ALTER TABLE ativos ADD COLUMN IF NOT EXISTS campos_extras JSON;

CREATE TABLE IF NOT EXISTS campos_extras (
    id SERIAL PRIMARY KEY,
    planta_id INTEGER REFERENCES plantas(id),
    nome VARCHAR(80) NOT NULL,
    tipo VARCHAR(20) NOT NULL DEFAULT 'texto',
    opcoes JSON,
    dominio VARCHAR(20),
    categoria_id INTEGER REFERENCES categorias(id),
    obrigatorio BOOLEAN NOT NULL DEFAULT FALSE,
    ordem INTEGER NOT NULL DEFAULT 0,
    deleted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_campos_extras_planta_id ON campos_extras (planta_id);

-- Descarte em lote: vários equipamentos, um destino, um certificado com selo.
CREATE TABLE IF NOT EXISTS lotes_descarte (
    id SERIAL PRIMARY KEY,
    planta_id INTEGER REFERENCES plantas(id),
    numero VARCHAR(20) NOT NULL UNIQUE,
    status VARCHAR(20) NOT NULL DEFAULT 'rascunho',
    motivo VARCHAR(20) NOT NULL DEFAULT 'sucata',
    destinador_nome VARCHAR(160),
    destinador_cnpj VARCHAR(20),
    destinador_documento VARCHAR(30),
    destinador_licenca VARCHAR(80),
    documento_fiscal VARCHAR(60),
    numero_ocorrencia VARCHAR(60),
    observacoes TEXT,
    criado_por_id INTEGER REFERENCES usuarios(id),
    emitido_por_id INTEGER REFERENCES usuarios(id),
    emitido_em TIMESTAMPTZ,
    certificado JSON,
    deleted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_lotes_descarte_planta_id ON lotes_descarte (planta_id);
CREATE INDEX IF NOT EXISTS ix_lotes_descarte_status ON lotes_descarte (status);

CREATE TABLE IF NOT EXISTS itens_descarte (
    id SERIAL PRIMARY KEY,
    lote_id INTEGER NOT NULL REFERENCES lotes_descarte(id) ON DELETE CASCADE,
    ativo_id INTEGER NOT NULL REFERENCES ativos(id),
    tratamento VARCHAR(20),
    metodo VARCHAR(80),
    tratado_em DATE,
    peso_kg NUMERIC(8, 2),
    valor_contabil NUMERIC(14, 2),
    deleted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_itens_descarte_lote_id ON itens_descarte (lote_id);
CREATE INDEX IF NOT EXISTS ix_itens_descarte_ativo_id ON itens_descarte (ativo_id);

-- Avisos por usuário: quando apareceu, lido, silenciado e histórico de 90 dias.
CREATE TABLE IF NOT EXISTS avisos_usuario (
    id SERIAL PRIMARY KEY,
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    chave VARCHAR(120) NOT NULL,
    tipo VARCHAR(40) NOT NULL,
    nivel VARCHAR(12) NOT NULL DEFAULT 'info',
    titulo VARCHAR(200) NOT NULL,
    detalhe TEXT,
    rota VARCHAR(200),
    acao VARCHAR(60),
    pede_acao BOOLEAN NOT NULL DEFAULT FALSE,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolvido_em TIMESTAMPTZ,
    lido_em TIMESTAMPTZ,
    silenciado_ate TIMESTAMPTZ,
    CONSTRAINT uq_aviso_usuario_chave UNIQUE (usuario_id, chave)
);
CREATE INDEX IF NOT EXISTS ix_avisos_usuario_usuario_id ON avisos_usuario (usuario_id);
CREATE INDEX IF NOT EXISTS ix_avisos_usuario_tipo ON avisos_usuario (tipo);
CREATE INDEX IF NOT EXISTS ix_avisos_usuario_criado_em ON avisos_usuario (criado_em);

-- "Esqueci a senha" saiu: a senha é a da rede e se troca no AD.
DROP TABLE IF EXISTS redefinicoes_senha;

-- Código de localidade no hostname (ex.: TAT em NTAT0001) → planta.
CREATE TABLE IF NOT EXISTS plantas_localidades_hostname (
    codigo VARCHAR(3) PRIMARY KEY,
    planta_id INTEGER NOT NULL REFERENCES plantas(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_plantas_localidades_hostname_planta_id ON plantas_localidades_hostname (planta_id);

-- Monitor de impressoras: limites (escopo 0 = geral; demais = id da planta).
CREATE TABLE IF NOT EXISTS politicas_monitor_impressoras (
    escopo_id INTEGER PRIMARY KEY,
    valores JSONB NOT NULL
);

-- Monitor de impressoras: estado atual de cada impressora.
CREATE TABLE IF NOT EXISTS estados_monitor_impressoras (
    ativo_id INTEGER PRIMARY KEY REFERENCES ativos(id) ON DELETE CASCADE,
    endereco VARCHAR(120),
    tentativa_em TIMESTAMPTZ,
    sucesso_em TIMESTAMPTZ,
    amostra_em TIMESTAMPTZ,
    comunicacao VARCHAR(30) NOT NULL DEFAULT 'aguardando',
    falhas INTEGER NOT NULL DEFAULT 0,
    pedido_em TIMESTAMPTZ,
    em_coleta BOOLEAN NOT NULL DEFAULT FALSE,
    coletar_contador BOOLEAN NOT NULL DEFAULT FALSE,
    suprimentos JSONB NOT NULL DEFAULT '[]'::jsonb,
    alertas_abertos JSONB NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS ix_estados_monitor_impressoras_pedido_em ON estados_monitor_impressoras (pedido_em);

-- Monitor de impressoras: histórico (quedas, retornos, toner, contadores).
CREATE TABLE IF NOT EXISTS eventos_monitor_impressoras (
    id SERIAL PRIMARY KEY,
    ativo_id INTEGER NOT NULL REFERENCES ativos(id) ON DELETE CASCADE,
    planta_id INTEGER NOT NULL REFERENCES plantas(id),
    momento TIMESTAMPTZ NOT NULL,
    tipo VARCHAR(32) NOT NULL,
    dados JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_eventos_monitor_impressoras_ativo_id ON eventos_monitor_impressoras (ativo_id);
CREATE INDEX IF NOT EXISTS ix_eventos_monitor_impressoras_planta_id ON eventos_monitor_impressoras (planta_id);
CREATE INDEX IF NOT EXISTS ix_eventos_monitor_impressoras_momento ON eventos_monitor_impressoras (momento);

-- Funcionários copiados do AD (só consulta; não são contas do Nexus).
CREATE TABLE IF NOT EXISTS ous_funcionarios (
    id SERIAL PRIMARY KEY,
    caminho VARCHAR(500) NOT NULL,
    tipo VARCHAR(12) NOT NULL,
    planta_id INTEGER REFERENCES plantas(id),
    pessoas INTEGER NOT NULL DEFAULT 0,
    situacao VARCHAR(12) NOT NULL DEFAULT 'nova',
    mensagem TEXT,
    pessoas_lidas INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_ous_funcionarios_planta_id ON ous_funcionarios (planta_id);

CREATE TABLE IF NOT EXISTS funcionarios (
    id SERIAL PRIMARY KEY,
    guid VARCHAR(36) NOT NULL UNIQUE,
    nome VARCHAR(200) NOT NULL,
    login VARCHAR(120) NOT NULL,
    matricula VARCHAR(60),
    email VARCHAR(200),
    departamento VARCHAR(200),
    busca TEXT NOT NULL DEFAULT '',
    planta_id INTEGER REFERENCES plantas(id),
    ou_id INTEGER REFERENCES ous_funcionarios(id) ON DELETE SET NULL,
    situacao VARCHAR(16) NOT NULL DEFAULT 'ativo',
    situacao_em TIMESTAMPTZ NOT NULL,
    ja_desligado BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_funcionarios_nome ON funcionarios (nome);
CREATE INDEX IF NOT EXISTS ix_funcionarios_login ON funcionarios (login);
CREATE INDEX IF NOT EXISTS ix_funcionarios_matricula ON funcionarios (matricula);
CREATE INDEX IF NOT EXISTS ix_funcionarios_planta_id ON funcionarios (planta_id);
CREATE INDEX IF NOT EXISTS ix_funcionarios_ou_id ON funcionarios (ou_id);
CREATE INDEX IF NOT EXISTS ix_funcionarios_situacao ON funcionarios (situacao);

CREATE TABLE IF NOT EXISTS sincronizacao_funcionarios (
    id SERIAL PRIMARY KEY,
    frequencia VARCHAR(10) NOT NULL DEFAULT 'diaria',
    hora VARCHAR(5) NOT NULL DEFAULT '03:00',
    agendada_desde TIMESTAMPTZ,
    rodando_desde TIMESTAMPTZ,
    tentativa_em TIMESTAMPTZ,
    sucesso_em TIMESTAMPTZ,
    duracao_s DOUBLE PRECISION,
    novos INTEGER NOT NULL DEFAULT 0,
    atualizados INTEGER NOT NULL DEFAULT 0,
    desligados INTEGER NOT NULL DEFAULT 0,
    nao_encontrados INTEGER NOT NULL DEFAULT 0,
    erro TEXT
);

-- A integração com o OCS Inventory saiu: o inventário vem só do agente do Nexus.
-- Instalações antigas apagam o que sobrou dela (inclusive a senha guardada).
DROP TABLE IF EXISTS ocs_sincronizacoes;
DROP TABLE IF EXISTS ocs_config;
DROP INDEX IF EXISTS ix_ativos_ti_ocs_id;
ALTER TABLE ativos_ti DROP COLUMN IF EXISTS ocs_id;
ALTER TABLE ativos_ti DROP COLUMN IF EXISTS ocs_ultimo_contato;

-- A conta do Nexus ligada à pessoa da lista de funcionários: os equipamentos
-- continuam no nome dela quando o AD muda o nome, o login ou a planta.
ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS funcionario_id INTEGER REFERENCES funcionarios(id);
CREATE INDEX IF NOT EXISTS ix_usuarios_funcionario_id ON usuarios (funcionario_id);

-- Devolução de quem está saindo: o RH pede e a TI confere. O motivo da saída não é guardado.
CREATE TABLE IF NOT EXISTS desligamentos (
    id SERIAL PRIMARY KEY,
    funcionario_id INTEGER NOT NULL REFERENCES funcionarios(id),
    planta_id INTEGER NOT NULL REFERENCES plantas(id),
    nome VARCHAR(200) NOT NULL,
    login VARCHAR(120),
    matricula VARCHAR(60),
    departamento VARCHAR(200),
    status VARCHAR(12) NOT NULL DEFAULT 'aberto',
    saida_em TIMESTAMPTZ,
    quem_entrega VARCHAR(10) NOT NULL DEFAULT 'pessoa',
    recado TEXT,
    pedido_do_rh BOOLEAN NOT NULL DEFAULT TRUE,
    aberto_por_id INTEGER REFERENCES usuarios(id) ON DELETE SET NULL,
    remarcado_em TIMESTAMPTZ,
    encerrado_em TIMESTAMPTZ,
    encerrado_por_id INTEGER REFERENCES usuarios(id) ON DELETE SET NULL,
    justificativa TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_desligamentos_funcionario_id ON desligamentos (funcionario_id);
CREATE INDEX IF NOT EXISTS ix_desligamentos_planta_id ON desligamentos (planta_id);
CREATE INDEX IF NOT EXISTS ix_desligamentos_status ON desligamentos (status);
CREATE UNIQUE INDEX IF NOT EXISTS uq_desligamento_aberto ON desligamentos (funcionario_id) WHERE status = 'aberto';

CREATE TABLE IF NOT EXISTS desligamento_itens (
    id SERIAL PRIMARY KEY,
    desligamento_id INTEGER NOT NULL REFERENCES desligamentos(id) ON DELETE CASCADE,
    ativo_id INTEGER REFERENCES ativos(id),
    nome VARCHAR(200) NOT NULL,
    tipo VARCHAR(160),
    patrimonio VARCHAR(120),
    numero_serie VARCHAR(160),
    origem VARCHAR(16) NOT NULL,
    desde TIMESTAMPTZ,
    situacao VARCHAR(12) NOT NULL DEFAULT 'pendente',
    observacao TEXT,
    acessorios JSONB NOT NULL DEFAULT '[]'::jsonb,
    lido_em TIMESTAMPTZ,
    conferido_em TIMESTAMPTZ,
    conferido_por_id INTEGER REFERENCES usuarios(id) ON DELETE SET NULL,
    manutencao_id INTEGER REFERENCES manutencoes(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_desligamento_itens_desligamento_id ON desligamento_itens (desligamento_id);
CREATE INDEX IF NOT EXISTS ix_desligamento_itens_ativo_id ON desligamento_itens (ativo_id);

COMMIT;
