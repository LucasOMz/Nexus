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

BEGIN;

-- Modelo pronto de permissões. Mudou o perfil, muda para quem o usa.
CREATE TABLE perfis_acesso (
    id SERIAL NOT NULL,
    chave VARCHAR(40),
    nome VARCHAR(120) NOT NULL,
    descricao TEXT,
    permissoes JSON NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    UNIQUE (chave)
);

CREATE TABLE grupos_acesso (
    id SERIAL NOT NULL,
    nome VARCHAR(120) NOT NULL,
    descricao TEXT,
    regras JSON NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id)
);

-- Planta / localidade da empresa.
CREATE TABLE plantas (
    id SERIAL NOT NULL,
    nome VARCHAR(160) NOT NULL,
    sigla VARCHAR(20) NOT NULL,
    cnpj VARCHAR(18),
    endereco VARCHAR(200),
    cidade VARCHAR(120),
    uf VARCHAR(2),
    observacoes TEXT,
    ativa BOOLEAN NOT NULL,
    satelite BOOLEAN NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    UNIQUE (sigla)
);

CREATE TABLE departamentos (
    id SERIAL NOT NULL,
    planta_id INTEGER,
    nome VARCHAR(120) NOT NULL,
    sigla VARCHAR(20),
    gestor_id INTEGER,
    centro_custo VARCHAR(30),
    arquivado_em TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    CONSTRAINT uq_departamento_planta_nome UNIQUE (planta_id, nome)
);

CREATE INDEX ix_departamentos_centro_custo ON departamentos (centro_custo);

CREATE INDEX ix_departamentos_planta_id ON departamentos (planta_id);

CREATE TABLE usuarios (
    id SERIAL NOT NULL,
    nome VARCHAR(160) NOT NULL,
    email VARCHAR(160) NOT NULL,
    senha_hash VARCHAR(255) NOT NULL,
    papel VARCHAR(30) NOT NULL,
    departamento_id INTEGER,
    planta_id INTEGER,
    ativo BOOLEAN NOT NULL,
    chat_ia_ativo BOOLEAN NOT NULL,
    origem VARCHAR(10) NOT NULL,
    login_ad VARCHAR(120),
    funcionario_id INTEGER,
    barra_favoritos TEXT,
    barra_ordem TEXT,
    tela_inicial TEXT,
    permissoes JSON,
    mfa_segredo TEXT,
    mfa_ativo BOOLEAN NOT NULL,
    mfa_ativado_em TIMESTAMP WITH TIME ZONE,
    mfa_recuperacao JSON,
    tema VARCHAR(20),
    paleta VARCHAR(20),
    fundo VARCHAR(20),
    estilo VARCHAR(20),
    idioma VARCHAR(5),
    senha_temporaria BOOLEAN NOT NULL,
    mfa_obrigatorio BOOLEAN NOT NULL,
    mfa_recadastro_pendente BOOLEAN NOT NULL,
    primeiro_acesso_em TIMESTAMP WITH TIME ZONE,
    tour_inicial_visto_em TIMESTAMP WITH TIME ZONE,
    ultimo_acesso_em TIMESTAMP WITH TIME ZONE,
    forcar_logout_em TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id)
);

CREATE INDEX ix_usuarios_funcionario_id ON usuarios (funcionario_id);

CREATE INDEX ix_usuarios_login_ad ON usuarios (login_ad);

CREATE INDEX ix_usuarios_planta_id ON usuarios (planta_id);

CREATE UNIQUE INDEX ix_usuarios_email ON usuarios (email);

-- Template de etiqueta — layout configurável pelo administrador.
CREATE TABLE templates_etiqueta (
    id SERIAL NOT NULL,
    nome VARCHAR(160) NOT NULL,
    descricao TEXT,
    largura_mm NUMERIC(6, 2) NOT NULL,
    altura_mm NUMERIC(6, 2) NOT NULL,
    dpi INTEGER NOT NULL,
    dominio VARCHAR(30),
    padrao BOOLEAN NOT NULL,
    config JSON NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id)
);

-- Horário e resultado da última sincronização (linha única, id=1).
CREATE TABLE sincronizacao_funcionarios (
    id SERIAL NOT NULL,
    frequencia VARCHAR(10) NOT NULL,
    hora VARCHAR(5) NOT NULL,
    agendada_desde TIMESTAMP WITH TIME ZONE,
    rodando_desde TIMESTAMP WITH TIME ZONE,
    tentativa_em TIMESTAMP WITH TIME ZONE,
    sucesso_em TIMESTAMP WITH TIME ZONE,
    duracao_s FLOAT,
    novos INTEGER NOT NULL,
    atualizados INTEGER NOT NULL,
    desligados INTEGER NOT NULL,
    nao_encontrados INTEGER NOT NULL,
    erro TEXT,
    PRIMARY KEY (id)
);

CREATE TABLE politicas_monitor_impressoras (
    escopo_id SERIAL NOT NULL,
    valores JSON NOT NULL,
    PRIMARY KEY (escopo_id)
);

CREATE TABLE credenciais_integracao (
    id SERIAL NOT NULL,
    nome VARCHAR(100) NOT NULL,
    segredo_hash VARCHAR(64) NOT NULL,
    prefixo VARCHAR(16) NOT NULL,
    permissoes JSON NOT NULL,
    expira_em TIMESTAMP WITH TIME ZONE NOT NULL,
    revogado_em TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (segredo_hash)
);

CREATE TABLE modelos_termo_entrega (
    id SERIAL NOT NULL,
    nome VARCHAR(120) NOT NULL,
    url_publica VARCHAR(300) NOT NULL,
    prazo_horas INTEGER NOT NULL,
    exigir_agente BOOLEAN NOT NULL,
    campos JSON NOT NULL,
    paginas JSON NOT NULL,
    pdf BYTEA NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id)
);

-- O perfil da pessoa em uma planta. `planta_id` nulo = todas as plantas.
CREATE TABLE acessos_usuario (
    id SERIAL NOT NULL,
    usuario_id INTEGER NOT NULL,
    planta_id INTEGER,
    perfil_id INTEGER NOT NULL,
    mudancas JSON NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_acessos_usuario_planta UNIQUE (usuario_id, planta_id),
    FOREIGN KEY(usuario_id) REFERENCES usuarios (id) ON DELETE CASCADE,
    FOREIGN KEY(planta_id) REFERENCES plantas (id) ON DELETE CASCADE,
    FOREIGN KEY(perfil_id) REFERENCES perfis_acesso (id)
);

CREATE INDEX ix_acessos_usuario_perfil_id ON acessos_usuario (perfil_id);

CREATE INDEX ix_acessos_usuario_planta_id ON acessos_usuario (planta_id);

CREATE INDEX ix_acessos_usuario_usuario_id ON acessos_usuario (usuario_id);

CREATE TABLE usuarios_grupos_acesso (
    usuario_id INTEGER NOT NULL,
    grupo_id INTEGER NOT NULL,
    PRIMARY KEY (usuario_id, grupo_id),
    FOREIGN KEY(usuario_id) REFERENCES usuarios (id) ON DELETE CASCADE,
    FOREIGN KEY(grupo_id) REFERENCES grupos_acesso (id) ON DELETE CASCADE
);

CREATE INDEX ix_usuarios_grupos_acesso_grupo_id ON usuarios_grupos_acesso (grupo_id);

CREATE TABLE ajustes_acesso_usuario (
    usuario_id INTEGER NOT NULL,
    ajustes JSON NOT NULL,
    PRIMARY KEY (usuario_id),
    FOREIGN KEY(usuario_id) REFERENCES usuarios (id) ON DELETE CASCADE
);

CREATE TABLE codigos_instalacao (
    id SERIAL NOT NULL,
    planta_id INTEGER,
    codigo_hash VARCHAR(64) NOT NULL,
    codigo_valor VARCHAR(32),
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
    FOREIGN KEY(planta_id) REFERENCES plantas (id),
    FOREIGN KEY(criado_por_id) REFERENCES usuarios (id)
);

CREATE INDEX ix_codigos_instalacao_planta_id ON codigos_instalacao (planta_id);

CREATE UNIQUE INDEX ix_codigos_instalacao_codigo_hash ON codigos_instalacao (codigo_hash);

CREATE TABLE coletas_agente_lote (
    id SERIAL NOT NULL,
    planta_id INTEGER,
    solicitante_nome VARCHAR(160) NOT NULL,
    solicitada_em TIMESTAMP WITH TIME ZONE NOT NULL,
    total INTEGER NOT NULL,
    sem_agente INTEGER NOT NULL,
    ja_solicitados INTEGER NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id)
);

CREATE INDEX ix_coletas_agente_lote_planta_id ON coletas_agente_lote (planta_id);

CREATE TABLE avisos_usuario (
    id SERIAL NOT NULL,
    usuario_id INTEGER NOT NULL,
    chave VARCHAR(120) NOT NULL,
    tipo VARCHAR(40) NOT NULL,
    nivel VARCHAR(12) NOT NULL,
    titulo VARCHAR(200) NOT NULL,
    detalhe TEXT,
    rota VARCHAR(200),
    acao VARCHAR(60),
    pede_acao BOOLEAN NOT NULL,
    criado_em TIMESTAMP WITH TIME ZONE NOT NULL,
    atualizado_em TIMESTAMP WITH TIME ZONE NOT NULL,
    resolvido_em TIMESTAMP WITH TIME ZONE,
    lido_em TIMESTAMP WITH TIME ZONE,
    silenciado_ate TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    CONSTRAINT uq_aviso_usuario_chave UNIQUE (usuario_id, chave),
    FOREIGN KEY(usuario_id) REFERENCES usuarios (id) ON DELETE CASCADE
);

CREATE INDEX ix_avisos_usuario_criado_em ON avisos_usuario (criado_em);

CREATE INDEX ix_avisos_usuario_tipo ON avisos_usuario (tipo);

CREATE INDEX ix_avisos_usuario_usuario_id ON avisos_usuario (usuario_id);

CREATE TABLE chat_inventario_mensagens (
    id SERIAL NOT NULL,
    conversa_id UUID NOT NULL,
    usuario_id INTEGER NOT NULL,
    planta_id INTEGER,
    inventarios VARCHAR(128) NOT NULL,
    pergunta TEXT NOT NULL,
    resposta TEXT NOT NULL,
    resultados JSON NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(usuario_id) REFERENCES usuarios (id) ON DELETE CASCADE,
    FOREIGN KEY(planta_id) REFERENCES plantas (id) ON DELETE CASCADE
);

CREATE INDEX ix_chat_inventario_escopo ON chat_inventario_mensagens (usuario_id, planta_id, inventarios, conversa_id, id);

CREATE INDEX ix_chat_inventario_retencao ON chat_inventario_mensagens (created_at);

CREATE TABLE plantas_localidades_hostname (
    codigo VARCHAR(3) NOT NULL,
    planta_id INTEGER NOT NULL,
    PRIMARY KEY (codigo),
    FOREIGN KEY(planta_id) REFERENCES plantas (id) ON DELETE CASCADE
);

CREATE INDEX ix_plantas_localidades_hostname_planta_id ON plantas_localidades_hostname (planta_id);

CREATE TABLE localizacoes (
    id SERIAL NOT NULL,
    planta_id INTEGER,
    nome VARCHAR(120) NOT NULL,
    descricao TEXT,
    departamento_id INTEGER,
    andar VARCHAR(40),
    mapa_x FLOAT,
    mapa_y FLOAT,
    mapa_largura FLOAT,
    mapa_altura FLOAT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id),
    FOREIGN KEY(departamento_id) REFERENCES departamentos (id)
);

CREATE INDEX ix_localizacoes_departamento_id ON localizacoes (departamento_id);

CREATE INDEX ix_localizacoes_planta_id ON localizacoes (planta_id);

CREATE TABLE fornecedores (
    id SERIAL NOT NULL,
    planta_id INTEGER,
    nome VARCHAR(160) NOT NULL,
    cnpj VARCHAR(18),
    contato VARCHAR(120),
    telefone VARCHAR(30),
    email VARCHAR(160),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id)
);

CREATE INDEX ix_fornecedores_planta_id ON fornecedores (planta_id);

CREATE TABLE categorias (
    id SERIAL NOT NULL,
    planta_id INTEGER,
    nome VARCHAR(120) NOT NULL,
    dominio VARCHAR(30),
    descricao TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id)
);

CREATE INDEX ix_categorias_planta_id ON categorias (planta_id);

-- Reporte de erro enviado por qualquer usuário.
CREATE TABLE reportes_erro (
    id SERIAL NOT NULL,
    usuario_id INTEGER NOT NULL,
    planta_id INTEGER,
    titulo VARCHAR(200) NOT NULL,
    descricao TEXT NOT NULL,
    imagem VARCHAR(300),
    mime_type VARCHAR(80),
    tela VARCHAR(120),
    status VARCHAR(20) NOT NULL,
    observacao_admin TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(usuario_id) REFERENCES usuarios (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id)
);

CREATE INDEX ix_reportes_erro_planta_id ON reportes_erro (planta_id);

CREATE INDEX ix_reportes_erro_status ON reportes_erro (status);

CREATE INDEX ix_reportes_erro_usuario_id ON reportes_erro (usuario_id);

CREATE TABLE anexos (
    id SERIAL NOT NULL,
    entidade VARCHAR(40) NOT NULL,
    entidade_id INTEGER NOT NULL,
    nome_arquivo VARCHAR(255) NOT NULL,
    caminho VARCHAR(500) NOT NULL,
    mime_type VARCHAR(120),
    tamanho INTEGER,
    uploaded_by INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(uploaded_by) REFERENCES usuarios (id)
);

-- Filtros de relatório salvos por usuário.
CREATE TABLE filtros_salvos (
    id SERIAL NOT NULL,
    usuario_id INTEGER NOT NULL,
    nome VARCHAR(120) NOT NULL,
    tipo VARCHAR(40) NOT NULL,
    filtros JSON NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(usuario_id) REFERENCES usuarios (id)
);

CREATE INDEX ix_filtros_salvos_usuario_id ON filtros_salvos (usuario_id);

-- Log de auditoria append-only (sem soft delete de propósito).
CREATE TABLE logs_auditoria (
    id SERIAL NOT NULL,
    usuario_id INTEGER,
    acao VARCHAR(40) NOT NULL,
    entidade VARCHAR(40) NOT NULL,
    entidade_id INTEGER,
    ip VARCHAR(45),
    diff JSON,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    hash_anterior VARCHAR(64),
    hash VARCHAR(64),
    PRIMARY KEY (id),
    FOREIGN KEY(usuario_id) REFERENCES usuarios (id)
);

CREATE INDEX ix_logs_auditoria_criado ON logs_auditoria (created_at);

CREATE INDEX ix_logs_auditoria_entidade_criado ON logs_auditoria (entidade, created_at);

CREATE INDEX ix_logs_auditoria_entidade_id ON logs_auditoria (entidade_id);

CREATE INDEX ix_logs_auditoria_hash ON logs_auditoria (hash);

CREATE INDEX ix_logs_auditoria_usuario ON logs_auditoria (usuario_id);

-- Banco de Fotos (estilo Zabbix): imagens reutilizáveis atribuíveis a ativos.
CREATE TABLE imagens (
    id SERIAL NOT NULL,
    nome VARCHAR(160) NOT NULL,
    descricao TEXT,
    tags VARCHAR(200),
    dominio VARCHAR(30),
    caminho VARCHAR(500) NOT NULL,
    mime_type VARCHAR(120),
    tamanho INTEGER,
    uploaded_by INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(uploaded_by) REFERENCES usuarios (id)
);

-- Destino de impressão cadastrável (fila compartilhada Windows, agente ou CUPS).
CREATE TABLE dispositivos_impressao (
    id SERIAL NOT NULL,
    planta_id INTEGER,
    nome VARCHAR(160) NOT NULL,
    tipo VARCHAR(30) NOT NULL,
    hostname VARCHAR(160),
    compartilhamento VARCHAR(300),
    agente_url VARCHAR(300),
    fila_cups VARCHAR(160),
    formato VARCHAR(10) NOT NULL,
    dominio VARCHAR(30),
    padrao BOOLEAN NOT NULL,
    ativo BOOLEAN NOT NULL,
    observacoes TEXT,
    template_id INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id),
    FOREIGN KEY(template_id) REFERENCES templates_etiqueta (id)
);

CREATE INDEX ix_dispositivos_impressao_planta_id ON dispositivos_impressao (planta_id);

-- Configuração global editável pela tela de Administração (linha única, id=1).
CREATE TABLE configuracoes (
    id SERIAL NOT NULL,
    ollama_url VARCHAR(500),
    ollama_modelo VARCHAR(250),
    ollama_chat_ativo BOOLEAN NOT NULL,
    ollama_historico_dias INTEGER,
    smartphones_liberados BOOLEAN,
    tv_enderecos TEXT,
    tv_links BOOLEAN,
    ia_provedor_externo VARCHAR(20),
    ia_externa_ativa BOOLEAN,
    ia_modelo_externo VARCHAR(250),
    ia_token_externo TEXT,
    sessao_inatividade_minutos INTEGER,
    impressoras_alerta_percentual INTEGER,
    impressoras_alertar_pecas BOOLEAN,
    ldap_ativo BOOLEAN NOT NULL,
    ldap_servidor VARCHAR(300),
    ldap_porta INTEGER NOT NULL,
    ldap_tls BOOLEAN NOT NULL,
    ldap_permitir_sem_tls BOOLEAN NOT NULL,
    ldap_base_dn VARCHAR(300),
    ldap_bind_dn VARCHAR(300),
    ldap_bind_senha VARCHAR(500),
    ldap_filtro_usuario VARCHAR(300) NOT NULL,
    ldap_grupo_acesso VARCHAR(300),
    ldap_grupo_admin VARCHAR(300),
    ldap_provisionar BOOLEAN NOT NULL,
    ldap_grupos_aninhados BOOLEAN NOT NULL,
    ldap_ignorar_certificado BOOLEAN NOT NULL,
    ldap_admin_por_cargo BOOLEAN NOT NULL,
    ldap_ultimo_teste_ok VARCHAR(40),
    ldap_ultimo_teste_msg TEXT,
    ldap_sincronizado_em TIMESTAMP WITH TIME ZONE,
    ldap_sincronizado_msg TEXT,
    empresa_nome VARCHAR(160),
    empresa_logo VARCHAR(300),
    empresa_favicon VARCHAR(300),
    empresa_rodape VARCHAR(200),
    manutencao_ativa BOOLEAN NOT NULL,
    manutencao_mensagem VARCHAR(500),
    manutencao_desde TIMESTAMP WITH TIME ZONE,
    manutencao_por_id INTEGER,
    intervalo_software_horas INTEGER NOT NULL,
    intervalo_inventario_minutos INTEGER NOT NULL,
    senha_fechamento_hash VARCHAR(200),
    agente_aprovacao_automatica BOOLEAN NOT NULL,
    agente_dominios_permitidos TEXT,
    agente_verificar_conta_ad BOOLEAN NOT NULL,
    agente_aprovar_com_codigo BOOLEAN NOT NULL,
    agente_exigir_codigo BOOLEAN NOT NULL,
    agente_aprovar_reinstalacao BOOLEAN NOT NULL,
    agente_suspender_ad_desativado BOOLEAN NOT NULL,
    agente_aceitar_token_legado BOOLEAN NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(manutencao_por_id) REFERENCES usuarios (id)
);

CREATE TABLE lotes_descarte (
    id SERIAL NOT NULL,
    planta_id INTEGER,
    numero VARCHAR(20) NOT NULL,
    status VARCHAR(20) NOT NULL,
    motivo VARCHAR(20) NOT NULL,
    destinador_nome VARCHAR(160),
    destinador_cnpj VARCHAR(20),
    destinador_documento VARCHAR(30),
    destinador_licenca VARCHAR(80),
    documento_fiscal VARCHAR(60),
    numero_ocorrencia VARCHAR(60),
    observacoes TEXT,
    criado_por_id INTEGER,
    emitido_por_id INTEGER,
    emitido_em TIMESTAMP WITH TIME ZONE,
    certificado JSON,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id),
    UNIQUE (numero),
    FOREIGN KEY(criado_por_id) REFERENCES usuarios (id),
    FOREIGN KEY(emitido_por_id) REFERENCES usuarios (id)
);

CREATE INDEX ix_lotes_descarte_planta_id ON lotes_descarte (planta_id);

CREATE INDEX ix_lotes_descarte_status ON lotes_descarte (status);

-- Uma pasta (OU) do AD e a planta que ela alimenta.
CREATE TABLE ous_funcionarios (
    id SERIAL NOT NULL,
    caminho VARCHAR(500) NOT NULL,
    tipo VARCHAR(12) NOT NULL,
    planta_id INTEGER,
    pessoas INTEGER NOT NULL,
    situacao VARCHAR(12) NOT NULL,
    mensagem TEXT,
    pessoas_lidas INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id)
);

CREATE INDEX ix_ous_funcionarios_planta_id ON ous_funcionarios (planta_id);

CREATE TABLE kanban_buckets (
    id SERIAL NOT NULL,
    planta_id INTEGER,
    nome VARCHAR(80) NOT NULL,
    ordem INTEGER NOT NULL,
    cor VARCHAR(20),
    arquivado_em TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id)
);

CREATE INDEX ix_kanban_buckets_ordem ON kanban_buckets (ordem);

CREATE INDEX ix_kanban_buckets_planta_id ON kanban_buckets (planta_id);

CREATE TABLE links_tv (
    id SERIAL NOT NULL,
    usuario_id INTEGER NOT NULL,
    nome VARCHAR(60) NOT NULL,
    codigo_hash VARCHAR(64) NOT NULL,
    codigo_cifrado TEXT NOT NULL,
    telas JSON,
    planta_id INTEGER,
    pessoas BOOLEAN NOT NULL,
    valores BOOLEAN NOT NULL,
    criado_em TIMESTAMP WITH TIME ZONE NOT NULL,
    expira_em TIMESTAMP WITH TIME ZONE,
    visto_em TIMESTAMP WITH TIME ZONE,
    visto_ip VARCHAR(64),
    PRIMARY KEY (id),
    FOREIGN KEY(usuario_id) REFERENCES usuarios (id) ON DELETE CASCADE,
    UNIQUE (codigo_hash),
    FOREIGN KEY(planta_id) REFERENCES plantas (id) ON DELETE CASCADE
);

CREATE INDEX ix_links_tv_usuario_id ON links_tv (usuario_id);

-- A planta de uma unidade: imagem de fundo, escala e paredes.
CREATE TABLE mapas_projeto (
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
    FOREIGN KEY(planta_id) REFERENCES plantas (id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX ix_mapas_projeto_planta_id ON mapas_projeto (planta_id);

-- A conta de envio do sistema.
CREATE TABLE config_smtp (
    id SERIAL NOT NULL,
    ativo BOOLEAN NOT NULL,
    host VARCHAR(200),
    porta INTEGER NOT NULL,
    seguranca VARCHAR(12) NOT NULL,
    usuario VARCHAR(200),
    senha_cifrada BYTEA,
    senha_versao INTEGER,
    remetente_email VARCHAR(200),
    remetente_nome VARCHAR(120) NOT NULL,
    responder_para VARCHAR(200),
    assunto_prefixo VARCHAR(40) NOT NULL,
    saudacao VARCHAR(200),
    assinatura TEXT,
    assinatura_email JSON,
    assinatura_logo BYTEA,
    hora_inicio INTEGER NOT NULL,
    hora_fim INTEGER NOT NULL,
    atualizado_em TIMESTAMP WITH TIME ZONE NOT NULL,
    atualizado_por_id INTEGER,
    PRIMARY KEY (id),
    FOREIGN KEY(atualizado_por_id) REFERENCES usuarios (id) ON DELETE SET NULL
);

-- Sem uso: o texto por aviso da configuração antiga.
CREATE TABLE templates_notificacao (
    id SERIAL NOT NULL,
    chave VARCHAR(60) NOT NULL,
    assunto VARCHAR(300),
    corpo TEXT,
    atualizado_em TIMESTAMP WITH TIME ZONE NOT NULL,
    atualizado_por_id INTEGER,
    PRIMARY KEY (id),
    FOREIGN KEY(atualizado_por_id) REFERENCES usuarios (id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX ix_templates_notificacao_chave ON templates_notificacao (chave);

-- Sem uso: o que cada técnico recebia na configuração antiga.
CREATE TABLE preferencias_notificacao (
    id SERIAL NOT NULL,
    usuario_id INTEGER NOT NULL,
    chave VARCHAR(60) NOT NULL,
    ativo BOOLEAN NOT NULL,
    frequencia VARCHAR(12) NOT NULL,
    hora INTEGER NOT NULL,
    dias_semana VARCHAR(20),
    atualizado_em TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_preferencia_usuario_chave UNIQUE (usuario_id, chave),
    FOREIGN KEY(usuario_id) REFERENCES usuarios (id) ON DELETE CASCADE
);

CREATE INDEX ix_preferencias_notificacao_chave ON preferencias_notificacao (chave);

CREATE INDEX ix_preferencias_notificacao_usuario_id ON preferencias_notificacao (usuario_id);

-- O que já saiu, para não repetir.
CREATE TABLE emails_enviados (
    id SERIAL NOT NULL,
    usuario_id INTEGER,
    chave VARCHAR(60) NOT NULL,
    referencia VARCHAR(80),
    destinatario VARCHAR(200) NOT NULL,
    assunto VARCHAR(300) NOT NULL,
    resumo TEXT,
    enviado_em TIMESTAMP WITH TIME ZONE NOT NULL,
    ok BOOLEAN NOT NULL,
    erro TEXT,
    PRIMARY KEY (id),
    FOREIGN KEY(usuario_id) REFERENCES usuarios (id) ON DELETE CASCADE
);

CREATE INDEX ix_emails_enviados_chave ON emails_enviados (chave);

CREATE INDEX ix_emails_enviados_enviado_em ON emails_enviados (enviado_em);

CREATE INDEX ix_emails_enviados_referencia ON emails_enviados (referencia);

CREATE INDEX ix_emails_enviados_usuario_id ON emails_enviados (usuario_id);

-- Quem recebe os e-mails de um empréstimo, transferência, contrato ou impressora, e quando.
CREATE TABLE avisos_email (
    id SERIAL NOT NULL,
    tipo VARCHAR(20) NOT NULL,
    referencia_id INTEGER NOT NULL,
    config JSON NOT NULL,
    estado JSON NOT NULL,
    atualizado_em TIMESTAMP WITH TIME ZONE NOT NULL,
    atualizado_por_id INTEGER,
    PRIMARY KEY (id),
    CONSTRAINT uq_aviso_email_objeto UNIQUE (tipo, referencia_id),
    FOREIGN KEY(atualizado_por_id) REFERENCES usuarios (id) ON DELETE SET NULL
);

CREATE INDEX ix_avisos_email_atualizado_por_id ON avisos_email (atualizado_por_id);

CREATE TABLE sessoes_usuarios (
    id VARCHAR(32) NOT NULL,
    usuario_id INTEGER NOT NULL,
    refresh_hash VARCHAR(64),
    expira_em TIMESTAMP WITH TIME ZONE NOT NULL,
    revogada_em TIMESTAMP WITH TIME ZONE,
    ultima_atividade_em TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(usuario_id) REFERENCES usuarios (id) ON DELETE CASCADE
);

CREATE INDEX ix_sessoes_usuarios_expira_em ON sessoes_usuarios (expira_em);

CREATE INDEX ix_sessoes_usuarios_usuario_id ON sessoes_usuarios (usuario_id);

-- A descoberta automática de uma planta. Nasce desligada.
CREATE TABLE infra_descoberta (
    planta_id INTEGER NOT NULL,
    ligada BOOLEAN NOT NULL,
    endereco VARCHAR(45),
    comunidade_cifrada BYTEA,
    comunidade_versao INTEGER,
    intervalo_horas INTEGER,
    lendo_desde TIMESTAMP WITH TIME ZONE,
    ultima_em TIMESTAMP WITH TIME ZONE,
    ultimo_erro TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (planta_id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id) ON DELETE CASCADE
);

-- O produto de software, sem relação com quantas licenças existem dele.
CREATE TABLE softwares (
    id SERIAL NOT NULL,
    nome VARCHAR(200) NOT NULL,
    fabricante VARCHAR(120),
    versao VARCHAR(60),
    categoria VARCHAR(80),
    plataforma VARCHAR(30) NOT NULL,
    descricao TEXT,
    padroes TEXT,
    site VARCHAR(300),
    obrigatorio BOOLEAN NOT NULL,
    proibido BOOLEAN NOT NULL,
    planta_id INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id)
);

CREATE INDEX ix_softwares_categoria ON softwares (categoria);

CREATE INDEX ix_softwares_fabricante ON softwares (fabricante);

CREATE INDEX ix_softwares_nome ON softwares (nome);

-- Uma sessão de contagem física.
CREATE TABLE contagens (
    id SERIAL NOT NULL,
    nome VARCHAR(120) NOT NULL,
    planta_id INTEGER,
    status VARCHAR(30) NOT NULL,
    dominio VARCHAR(20),
    categoria_id INTEGER,
    localizacao_id INTEGER,
    observacoes TEXT,
    aberta_por_id INTEGER,
    aberta_em TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    finalizada_em TIMESTAMP WITH TIME ZONE,
    aprovada_por_id INTEGER,
    aprovada_em TIMESTAMP WITH TIME ZONE,
    baixados INTEGER NOT NULL,
    agendada_para DATE,
    esperados_final INTEGER,
    conferidos_final INTEGER,
    extraviados TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id),
    FOREIGN KEY(categoria_id) REFERENCES categorias (id),
    FOREIGN KEY(localizacao_id) REFERENCES localizacoes (id),
    FOREIGN KEY(aberta_por_id) REFERENCES usuarios (id),
    FOREIGN KEY(aprovada_por_id) REFERENCES usuarios (id)
);

CREATE INDEX ix_contagens_agendada_para ON contagens (agendada_para);

CREATE INDEX ix_contagens_planta_id ON contagens (planta_id);

CREATE INDEX ix_contagens_status ON contagens (status);

-- Contrato de locação, comodato ou compra.
CREATE TABLE contratos (
    id SERIAL NOT NULL,
    planta_id INTEGER,
    numero VARCHAR(80) NOT NULL,
    tipo VARCHAR(30) NOT NULL,
    fornecedor_id INTEGER,
    inicio DATE NOT NULL,
    fim DATE,
    valor_mensal NUMERIC(14, 2),
    valor_total NUMERIC(14, 2),
    dia_vencimento INTEGER,
    observacoes TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id),
    FOREIGN KEY(fornecedor_id) REFERENCES fornecedores (id)
);

CREATE INDEX ix_contratos_fim ON contratos (fim);

CREATE INDEX ix_contratos_fornecedor_id ON contratos (fornecedor_id);

CREATE INDEX ix_contratos_inicio ON contratos (inicio);

CREATE INDEX ix_contratos_planta_id ON contratos (planta_id);

CREATE INDEX ix_contratos_tipo ON contratos (tipo);

CREATE UNIQUE INDEX ix_contratos_numero ON contratos (numero);

-- Campo que a empresa acrescenta à ficha do ativo (ex.: "Ramal", "Lacre").
CREATE TABLE campos_extras (
    id SERIAL NOT NULL,
    planta_id INTEGER,
    nome VARCHAR(80) NOT NULL,
    tipo VARCHAR(20) NOT NULL,
    opcoes JSON,
    dominio VARCHAR(30),
    categoria_id INTEGER,
    obrigatorio BOOLEAN NOT NULL,
    ordem INTEGER NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id),
    FOREIGN KEY(categoria_id) REFERENCES categorias (id)
);

CREATE INDEX ix_campos_extras_planta_id ON campos_extras (planta_id);

-- Consumíveis (toners, cabos, etc.) — extensível a qualquer item de estoque.
CREATE TABLE produtos (
    id SERIAL NOT NULL,
    sku VARCHAR(80) NOT NULL,
    nome VARCHAR(200) NOT NULL,
    descricao TEXT,
    categoria_id INTEGER,
    fornecedor_id INTEGER,
    dominio VARCHAR(30) NOT NULL,
    tipo_item VARCHAR(30) NOT NULL,
    unidade VARCHAR(20) NOT NULL,
    estoque_minimo INTEGER NOT NULL,
    preco_unitario NUMERIC(12, 2),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    UNIQUE (sku),
    FOREIGN KEY(categoria_id) REFERENCES categorias (id),
    FOREIGN KEY(fornecedor_id) REFERENCES fornecedores (id)
);

CREATE TABLE funcionarios (
    id SERIAL NOT NULL,
    guid VARCHAR(36) NOT NULL,
    nome VARCHAR(200) NOT NULL,
    login VARCHAR(120) NOT NULL,
    matricula VARCHAR(60),
    email VARCHAR(200),
    departamento VARCHAR(200),
    busca TEXT NOT NULL,
    planta_id INTEGER,
    ou_id INTEGER,
    situacao VARCHAR(16) NOT NULL,
    situacao_em TIMESTAMP WITH TIME ZONE NOT NULL,
    ja_desligado BOOLEAN NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (guid),
    FOREIGN KEY(planta_id) REFERENCES plantas (id),
    FOREIGN KEY(ou_id) REFERENCES ous_funcionarios (id) ON DELETE SET NULL
);

CREATE INDEX ix_funcionarios_login ON funcionarios (login);

CREATE INDEX ix_funcionarios_matricula ON funcionarios (matricula);

CREATE INDEX ix_funcionarios_nome ON funcionarios (nome);

CREATE INDEX ix_funcionarios_ou_id ON funcionarios (ou_id);

CREATE INDEX ix_funcionarios_planta_id ON funcionarios (planta_id);

CREATE INDEX ix_funcionarios_situacao ON funcionarios (situacao);

-- Um item do modelo de checklist — o que se pergunta.
CREATE TABLE checklist_itens (
    id SERIAL NOT NULL,
    ordem INTEGER NOT NULL,
    rotulo VARCHAR(160) NOT NULL,
    ajuda TEXT,
    na_entrega BOOLEAN NOT NULL,
    na_devolucao BOOLEAN NOT NULL,
    categoria_id INTEGER,
    dominio VARCHAR(20),
    ativo BOOLEAN NOT NULL,
    abre_manutencao BOOLEAN NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(categoria_id) REFERENCES categorias (id)
);

CREATE TABLE kanban_atividades (
    id SERIAL NOT NULL,
    bucket_id INTEGER NOT NULL,
    titulo VARCHAR(200) NOT NULL,
    descricao TEXT,
    ordem INTEGER NOT NULL,
    prazo TIMESTAMP WITH TIME ZONE,
    concluida_em TIMESTAMP WITH TIME ZONE,
    prioridade VARCHAR(10) NOT NULL,
    progresso INTEGER NOT NULL,
    data_inicio TIMESTAMP WITH TIME ZONE,
    etiquetas VARCHAR(300),
    aguardando VARCHAR(200),
    arquivada_em TIMESTAMP WITH TIME ZONE,
    criado_por_id INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(bucket_id) REFERENCES kanban_buckets (id),
    FOREIGN KEY(criado_por_id) REFERENCES usuarios (id)
);

CREATE INDEX ix_kanban_atividades_arquivada_em ON kanban_atividades (arquivada_em);

CREATE INDEX ix_kanban_atividades_bucket_id ON kanban_atividades (bucket_id);

CREATE INDEX ix_kanban_atividades_ordem ON kanban_atividades (ordem);

CREATE INDEX ix_kanban_atividades_prazo ON kanban_atividades (prazo);

CREATE INDEX ix_kanban_atividades_prioridade ON kanban_atividades (prioridade);

CREATE INDEX ix_kanban_atividades_titulo ON kanban_atividades (titulo);

-- Ativo patrimonial — núcleo comum. Extensões TI/Impressora são 1:1.
CREATE TABLE ativos (
    id SERIAL NOT NULL,
    planta_id INTEGER,
    dominio VARCHAR(30) NOT NULL,
    tipo_item VARCHAR(30) NOT NULL,
    numero_serie VARCHAR(160) NOT NULL,
    patrimonio VARCHAR(80),
    modelo VARCHAR(160),
    marca VARCHAR(120),
    status VARCHAR(30) NOT NULL,
    categoria_id INTEGER,
    fornecedor_id INTEGER,
    localizacao_id INTEGER,
    departamento_id INTEGER,
    data_aquisicao DATE,
    data_garantia DATE,
    valor NUMERIC(14, 2),
    forma_aquisicao VARCHAR(30),
    contrato_id INTEGER,
    valor_residual NUMERIC(14, 2),
    nota_fiscal VARCHAR(60),
    observacoes TEXT,
    campos_extras JSON,
    qr_payload TEXT,
    foto_id INTEGER,
    numero_chamado VARCHAR(60),
    emprestado_em DATE,
    devolucao_prevista DATE,
    emprestado_para_id INTEGER,
    ultimo_usuario VARCHAR(120),
    ultimo_usuario_em TIMESTAMP WITH TIME ZONE,
    mapa_x FLOAT,
    mapa_z FLOAT,
    mapa_rotacao FLOAT,
    mapa_escala FLOAT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id),
    FOREIGN KEY(categoria_id) REFERENCES categorias (id),
    FOREIGN KEY(fornecedor_id) REFERENCES fornecedores (id),
    FOREIGN KEY(localizacao_id) REFERENCES localizacoes (id),
    FOREIGN KEY(departamento_id) REFERENCES departamentos (id),
    FOREIGN KEY(contrato_id) REFERENCES contratos (id),
    FOREIGN KEY(foto_id) REFERENCES imagens (id),
    FOREIGN KEY(emprestado_para_id) REFERENCES usuarios (id)
);

CREATE INDEX ix_ativos_categoria_id ON ativos (categoria_id);

CREATE INDEX ix_ativos_contrato_id ON ativos (contrato_id);

CREATE INDEX ix_ativos_data_garantia ON ativos (data_garantia);

CREATE INDEX ix_ativos_departamento_id ON ativos (departamento_id);

CREATE INDEX ix_ativos_devolucao_prevista ON ativos (devolucao_prevista);

CREATE INDEX ix_ativos_dominio ON ativos (dominio);

CREATE INDEX ix_ativos_dominio_deleted_status ON ativos (dominio, deleted_at, status);

CREATE INDEX ix_ativos_forma_aquisicao ON ativos (forma_aquisicao);

CREATE INDEX ix_ativos_fornecedor_id ON ativos (fornecedor_id);

CREATE INDEX ix_ativos_localizacao_id ON ativos (localizacao_id);

CREATE INDEX ix_ativos_numero_chamado ON ativos (numero_chamado);

CREATE INDEX ix_ativos_patrimonio ON ativos (patrimonio);

CREATE INDEX ix_ativos_planta_deleted ON ativos (planta_id, deleted_at);

CREATE INDEX ix_ativos_planta_id ON ativos (planta_id);

CREATE INDEX ix_ativos_status ON ativos (status);

CREATE UNIQUE INDEX ix_ativos_numero_serie ON ativos (numero_serie);

CREATE TABLE desligamentos (
    id SERIAL NOT NULL,
    funcionario_id INTEGER NOT NULL,
    planta_id INTEGER NOT NULL,
    nome VARCHAR(200) NOT NULL,
    login VARCHAR(120),
    matricula VARCHAR(60),
    departamento VARCHAR(200),
    status VARCHAR(12) NOT NULL,
    saida_em TIMESTAMP WITH TIME ZONE,
    quem_entrega VARCHAR(10) NOT NULL,
    recado TEXT,
    pedido_do_rh BOOLEAN NOT NULL,
    aberto_por_id INTEGER,
    remarcado_em TIMESTAMP WITH TIME ZONE,
    encerrado_em TIMESTAMP WITH TIME ZONE,
    encerrado_por_id INTEGER,
    justificativa TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(funcionario_id) REFERENCES funcionarios (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id),
    FOREIGN KEY(aberto_por_id) REFERENCES usuarios (id) ON DELETE SET NULL,
    FOREIGN KEY(encerrado_por_id) REFERENCES usuarios (id) ON DELETE SET NULL
);

CREATE INDEX ix_desligamentos_funcionario_id ON desligamentos (funcionario_id);

CREATE INDEX ix_desligamentos_planta_id ON desligamentos (planta_id);

CREATE INDEX ix_desligamentos_status ON desligamentos (status);

CREATE UNIQUE INDEX uq_desligamento_aberto ON desligamentos (funcionario_id) WHERE status = 'aberto';

-- Uma caixinha de checklist dentro do cartão.
CREATE TABLE kanban_itens (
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

CREATE INDEX ix_kanban_itens_atividade_id ON kanban_itens (atividade_id);

-- Quem responde pela atividade.
CREATE TABLE kanban_responsaveis (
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

CREATE INDEX ix_kanban_responsaveis_atividade_id ON kanban_responsaveis (atividade_id);

CREATE INDEX ix_kanban_responsaveis_usuario_id ON kanban_responsaveis (usuario_id);

-- O direito de uso: uma compra, uma assinatura ou um contrato.
CREATE TABLE licencas (
    id SERIAL NOT NULL,
    software_id INTEGER NOT NULL,
    tipo VARCHAR(30) NOT NULL,
    situacao VARCHAR(30) NOT NULL,
    chave_cifrada BYTEA,
    chave_versao INTEGER NOT NULL,
    chave_impressao VARCHAR(8),
    chave_hash VARCHAR(64),
    seats INTEGER NOT NULL,
    metrica VARCHAR(30) NOT NULL,
    validade DATE,
    numero_pedido VARCHAR(80),
    fornecedor_id INTEGER,
    contrato_id INTEGER,
    valor NUMERIC(14, 2),
    valor_mensal NUMERIC(14, 2),
    data_compra DATE,
    observacoes TEXT,
    planta_id INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(software_id) REFERENCES softwares (id),
    FOREIGN KEY(fornecedor_id) REFERENCES fornecedores (id),
    FOREIGN KEY(contrato_id) REFERENCES contratos (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id)
);

CREATE INDEX ix_licencas_chave_hash ON licencas (chave_hash);

CREATE INDEX ix_licencas_metrica ON licencas (metrica);

CREATE INDEX ix_licencas_situacao ON licencas (situacao);

CREATE INDEX ix_licencas_software_id ON licencas (software_id);

CREATE INDEX ix_licencas_tipo ON licencas (tipo);

CREATE INDEX ix_licencas_validade ON licencas (validade);

CREATE TABLE tokens_agente (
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
    aceita_token_fixo BOOLEAN NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id)
);

CREATE INDEX ix_tokens_agente_ativo_id ON tokens_agente (ativo_id);

CREATE UNIQUE INDEX ix_tokens_agente_token_hash ON tokens_agente (token_hash);

CREATE TABLE equipamentos_pendentes (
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

CREATE INDEX ix_equipamentos_pendentes_hostname ON equipamentos_pendentes (hostname);

CREATE INDEX ix_equipamentos_pendentes_mac ON equipamentos_pendentes (mac);

CREATE INDEX ix_equipamentos_pendentes_motivo ON equipamentos_pendentes (motivo);

CREATE INDEX ix_equipamentos_pendentes_serial_bruto ON equipamentos_pendentes (serial_bruto);

-- Uma leitura dentro de uma contagem.
CREATE TABLE contagem_itens (
    id SERIAL NOT NULL,
    contagem_id INTEGER NOT NULL,
    ativo_id INTEGER,
    codigo_lido VARCHAR(500) NOT NULL,
    resultado VARCHAR(30) NOT NULL,
    lido_por_id INTEGER,
    lido_em TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    observacoes TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(contagem_id) REFERENCES contagens (id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id),
    FOREIGN KEY(lido_por_id) REFERENCES usuarios (id)
);

CREATE INDEX ix_contagem_itens_ativo_id ON contagem_itens (ativo_id);

CREATE INDEX ix_contagem_itens_contagem_id ON contagem_itens (contagem_id);

-- Histórico de movimentações de ativos e consumíveis.
CREATE TABLE movimentacoes (
    id SERIAL NOT NULL,
    tipo VARCHAR(30) NOT NULL,
    ativo_id INTEGER,
    produto_id INTEGER,
    quantidade INTEGER NOT NULL,
    origem_localizacao_id INTEGER,
    destino_localizacao_id INTEGER,
    origem_usuario_id INTEGER,
    destino_usuario_id INTEGER,
    data_mov TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    observacoes TEXT,
    usuario_id INTEGER,
    finalidade VARCHAR(20),
    ativo_instalado_id INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id),
    FOREIGN KEY(produto_id) REFERENCES produtos (id),
    FOREIGN KEY(origem_localizacao_id) REFERENCES localizacoes (id),
    FOREIGN KEY(destino_localizacao_id) REFERENCES localizacoes (id),
    FOREIGN KEY(origem_usuario_id) REFERENCES usuarios (id),
    FOREIGN KEY(destino_usuario_id) REFERENCES usuarios (id),
    FOREIGN KEY(usuario_id) REFERENCES usuarios (id),
    FOREIGN KEY(ativo_instalado_id) REFERENCES ativos (id)
);

CREATE INDEX ix_movimentacoes_ativo_id ON movimentacoes (ativo_id);

CREATE INDEX ix_movimentacoes_ativo_instalado_id ON movimentacoes (ativo_instalado_id);

CREATE INDEX ix_movimentacoes_data_mov ON movimentacoes (data_mov);

CREATE INDEX ix_movimentacoes_produto_id ON movimentacoes (produto_id);

CREATE TABLE manutencoes (
    id SERIAL NOT NULL,
    ativo_id INTEGER NOT NULL,
    fornecedor_id INTEGER,
    status VARCHAR(30) NOT NULL,
    descricao TEXT,
    custo NUMERIC(14, 2),
    data_abertura TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    data_conclusao TIMESTAMP WITH TIME ZONE,
    tecnico VARCHAR(160),
    observacoes TEXT,
    concluido_por_id INTEGER,
    comentario_conclusao TEXT,
    prazo_dias INTEGER,
    em_garantia BOOLEAN,
    orcamento NUMERIC(14, 2),
    orcamento_status VARCHAR(20),
    orcamento_decidido_por_id INTEGER,
    orcamento_decidido_em TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id),
    FOREIGN KEY(fornecedor_id) REFERENCES fornecedores (id),
    FOREIGN KEY(concluido_por_id) REFERENCES usuarios (id),
    FOREIGN KEY(orcamento_decidido_por_id) REFERENCES usuarios (id)
);

CREATE INDEX ix_manutencoes_ativo_id ON manutencoes (ativo_id);

-- Termo de Responsabilidade — integridade garantida por hash SHA-256.
CREATE TABLE termos (
    id SERIAL NOT NULL,
    ativo_id INTEGER NOT NULL,
    usuario_id INTEGER NOT NULL,
    hash_sha256 VARCHAR(64) NOT NULL,
    data_assinatura TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    pdf_path VARCHAR(500),
    observacoes TEXT,
    entrega_elegivel BOOLEAN,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id),
    FOREIGN KEY(usuario_id) REFERENCES usuarios (id)
);

-- Etiqueta QR gerada EM BRANCO, para colar no equipamento e cadastrar depois.
CREATE TABLE qr_zerados (
    id SERIAL NOT NULL,
    planta_id INTEGER,
    codigo VARCHAR(24) NOT NULL,
    payload VARCHAR(300) NOT NULL,
    lote VARCHAR(40) NOT NULL,
    dominio VARCHAR(12),
    status VARCHAR(12) NOT NULL,
    ativo_id INTEGER,
    usado_em TIMESTAMP WITH TIME ZONE,
    impresso_em TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id),
    UNIQUE (payload),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id)
);

CREATE INDEX ix_qr_zerados_lote ON qr_zerados (lote);

CREATE INDEX ix_qr_zerados_planta_id ON qr_zerados (planta_id);

CREATE INDEX ix_qr_zerados_status ON qr_zerados (status);

CREATE UNIQUE INDEX ix_qr_zerados_codigo ON qr_zerados (codigo);

CREATE TABLE itens_descarte (
    id SERIAL NOT NULL,
    lote_id INTEGER NOT NULL,
    ativo_id INTEGER NOT NULL,
    tratamento VARCHAR(20),
    metodo VARCHAR(80),
    tratado_em DATE,
    peso_kg NUMERIC(8, 2),
    valor_contabil NUMERIC(14, 2),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(lote_id) REFERENCES lotes_descarte (id) ON DELETE CASCADE,
    FOREIGN KEY(ativo_id) REFERENCES ativos (id)
);

CREATE INDEX ix_itens_descarte_ativo_id ON itens_descarte (ativo_id);

CREATE INDEX ix_itens_descarte_lote_id ON itens_descarte (lote_id);

CREATE TABLE historico_inventario (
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

CREATE INDEX ix_historico_inventario_ativo_id ON historico_inventario (ativo_id);

CREATE INDEX ix_historico_inventario_quando ON historico_inventario (quando);

-- Relacionamento 1:1 com `Ativo` (ativo_id é PK e FK).
CREATE TABLE ativos_impressora (
    ativo_id INTEGER NOT NULL,
    ip VARCHAR(45),
    hostname VARCHAR(120),
    driver VARCHAR(200),
    tipo_impressao VARCHAR(30) NOT NULL,
    colorida BOOLEAN NOT NULL,
    contador_paginas INTEGER NOT NULL,
    conectividade VARCHAR(30) NOT NULL,
    PRIMARY KEY (ativo_id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id) ON DELETE CASCADE
);

CREATE INDEX ix_ativos_impressora_ip ON ativos_impressora (ip);

CREATE TABLE suprimentos_impressora (
    id SERIAL NOT NULL,
    ativo_id INTEGER NOT NULL,
    tipo VARCHAR(30) NOT NULL,
    modelo VARCHAR(160),
    cor VARCHAR(60),
    rendimento_paginas INTEGER,
    estoque_atual INTEGER NOT NULL,
    estoque_minimo INTEGER NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id) ON DELETE CASCADE
);

CREATE INDEX ix_suprimentos_impressora_ativo_id ON suprimentos_impressora (ativo_id);

-- Histórico de leitura do contador de páginas da impressora.
CREATE TABLE leituras_contador (
    id SERIAL NOT NULL,
    ativo_id INTEGER NOT NULL,
    data_leitura TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    contador INTEGER NOT NULL,
    observacoes TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id) ON DELETE CASCADE
);

CREATE INDEX ix_leituras_contador_ativo_data ON leituras_contador (ativo_id, data_leitura);

CREATE INDEX ix_leituras_contador_ativo_id ON leituras_contador (ativo_id);

CREATE TABLE estados_monitor_impressoras (
    ativo_id INTEGER NOT NULL,
    endereco VARCHAR(120),
    tentativa_em TIMESTAMP WITH TIME ZONE,
    sucesso_em TIMESTAMP WITH TIME ZONE,
    amostra_em TIMESTAMP WITH TIME ZONE,
    comunicacao VARCHAR(30) NOT NULL,
    falhas INTEGER NOT NULL,
    pedido_em TIMESTAMP WITH TIME ZONE,
    em_coleta BOOLEAN NOT NULL,
    coletar_contador BOOLEAN NOT NULL,
    suprimentos JSON NOT NULL,
    alertas_abertos JSON NOT NULL,
    PRIMARY KEY (ativo_id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id) ON DELETE CASCADE
);

CREATE INDEX ix_estados_monitor_impressoras_pedido_em ON estados_monitor_impressoras (pedido_em);

CREATE TABLE eventos_monitor_impressoras (
    id SERIAL NOT NULL,
    ativo_id INTEGER NOT NULL,
    planta_id INTEGER NOT NULL,
    momento TIMESTAMP WITH TIME ZONE NOT NULL,
    tipo VARCHAR(32) NOT NULL,
    dados JSON NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id) ON DELETE CASCADE,
    FOREIGN KEY(planta_id) REFERENCES plantas (id)
);

CREATE INDEX ix_eventos_monitor_impressoras_ativo_id ON eventos_monitor_impressoras (ativo_id);

CREATE INDEX ix_eventos_monitor_impressoras_momento ON eventos_monitor_impressoras (momento);

CREATE INDEX ix_eventos_monitor_impressoras_planta_id ON eventos_monitor_impressoras (planta_id);

CREATE TABLE chamados_integracao (
    id SERIAL NOT NULL,
    ativo_id INTEGER NOT NULL,
    referencia VARCHAR(100) NOT NULL,
    titulo VARCHAR(200),
    situacao VARCHAR(60),
    url VARCHAR(2048),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_chamado_integracao_ativo_ref UNIQUE (ativo_id, referencia),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id) ON DELETE CASCADE
);

-- Relacionamento 1:1 com `Ativo` (ativo_id é PK e FK).
CREATE TABLE ativos_infra (
    ativo_id INTEGER NOT NULL,
    tipo VARCHAR(20) NOT NULL,
    nome VARCHAR(120),
    ip VARCHAR(45),
    mac VARCHAR(17),
    firmware VARCHAR(120),
    rack_id INTEGER,
    rack_u INTEGER,
    altura_u INTEGER,
    energia_id INTEGER,
    peso_kg FLOAT,
    consumo_w INTEGER,
    suporte_empresa VARCHAR(120),
    suporte_telefone VARCHAR(40),
    suporte_contrato VARCHAR(60),
    suporte_ate DATE,
    dados JSON,
    PRIMARY KEY (ativo_id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id) ON DELETE CASCADE,
    FOREIGN KEY(rack_id) REFERENCES ativos (id) ON DELETE SET NULL,
    FOREIGN KEY(energia_id) REFERENCES ativos (id) ON DELETE SET NULL
);

CREATE INDEX ix_ativos_infra_energia_id ON ativos_infra (energia_id);

CREATE INDEX ix_ativos_infra_ip ON ativos_infra (ip);

CREATE INDEX ix_ativos_infra_mac ON ativos_infra (mac);

CREATE INDEX ix_ativos_infra_rack_id ON ativos_infra (rack_id);

CREATE INDEX ix_ativos_infra_tipo ON ativos_infra (tipo);

-- Uma porta de switch, roteador, firewall ou patch panel.
CREATE TABLE portas_infra (
    id SERIAL NOT NULL,
    ativo_id INTEGER NOT NULL,
    numero INTEGER NOT NULL,
    ligado_em_id INTEGER,
    ligado_em_texto VARCHAR(120),
    ponto VARCHAR(60),
    vlan INTEGER,
    observacao VARCHAR(200),
    desativada BOOLEAN NOT NULL,
    lida_nome VARCHAR(80),
    lida_em_uso BOOLEAN,
    lida_velocidade INTEGER,
    lida_vlan INTEGER,
    lida_ligado_em_id INTEGER,
    lida_vizinho VARCHAR(160),
    lida_macs JSON,
    lida_em TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_portas_infra_numero UNIQUE (ativo_id, numero),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id) ON DELETE CASCADE,
    FOREIGN KEY(ligado_em_id) REFERENCES ativos (id) ON DELETE SET NULL,
    FOREIGN KEY(lida_ligado_em_id) REFERENCES ativos (id) ON DELETE SET NULL
);

CREATE INDEX ix_portas_infra_ativo_id ON portas_infra (ativo_id);

CREATE INDEX ix_portas_infra_lida_ligado_em_id ON portas_infra (lida_ligado_em_id);

CREATE INDEX ix_portas_infra_ligado_em_id ON portas_infra (ligado_em_id);

-- Um equipamento de rede visto pela descoberta. Só vira cadastro se alguém aprovar.
CREATE TABLE infra_achados (
    id SERIAL NOT NULL,
    planta_id INTEGER NOT NULL,
    ip VARCHAR(45) NOT NULL,
    tipo VARCHAR(20) NOT NULL,
    nome VARCHAR(160),
    descricao VARCHAR(300),
    numero_serie VARCHAR(120),
    mac VARCHAR(17),
    portas INTEGER,
    respondeu BOOLEAN NOT NULL,
    ignorado BOOLEAN NOT NULL,
    ativo_id INTEGER,
    visto_em TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_infra_achados_ip UNIQUE (planta_id, ip),
    FOREIGN KEY(planta_id) REFERENCES plantas (id) ON DELETE CASCADE,
    FOREIGN KEY(ativo_id) REFERENCES ativos (id) ON DELETE SET NULL
);

CREATE INDEX ix_infra_achados_ativo_id ON infra_achados (ativo_id);

CREATE INDEX ix_infra_achados_planta_id ON infra_achados (planta_id);

-- Relacionamento 1:1 com `Ativo` (ativo_id é PK e FK).
CREATE TABLE ativos_smartphone (
    ativo_id INTEGER NOT NULL,
    tipo VARCHAR(20) NOT NULL,
    imei1 VARCHAR(15),
    imei2 VARCHAR(15),
    armazenamento_gb INTEGER,
    cor VARCHAR(40),
    so VARCHAR(120),
    acessorios JSON,
    email_dono VARCHAR(160),
    senha_email_cifrada BYTEA,
    senha_email_versao INTEGER,
    PRIMARY KEY (ativo_id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id) ON DELETE CASCADE
);

CREATE INDEX ix_ativos_smartphone_imei1 ON ativos_smartphone (imei1);

CREATE INDEX ix_ativos_smartphone_imei2 ON ativos_smartphone (imei2);

-- Uma linha da empresa: o número, o chip e o plano. Sem aparelho, está guardada.
CREATE TABLE linhas_moveis (
    id SERIAL NOT NULL,
    planta_id INTEGER NOT NULL,
    numero VARCHAR(15) NOT NULL,
    operadora VARCHAR(80) NOT NULL,
    plano VARCHAR(80),
    chip_final VARCHAR(6),
    valor_mensal NUMERIC(10, 2),
    observacoes TEXT,
    ativo_id INTEGER,
    desde DATE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id),
    UNIQUE (ativo_id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id) ON DELETE SET NULL
);

CREATE INDEX ix_linhas_moveis_planta_id ON linhas_moveis (planta_id);

CREATE UNIQUE INDEX uq_linhas_moveis_numero ON linhas_moveis (numero) WHERE deleted_at IS NULL;

-- Onde uma licença está aplicada: numa máquina ou numa pessoa.
CREATE TABLE atribuicoes_licenca (
    id SERIAL NOT NULL,
    licenca_id INTEGER NOT NULL,
    ativo_id INTEGER,
    usuario_id INTEGER,
    versao_instalada VARCHAR(60),
    data_atribuicao DATE,
    origem VARCHAR(40),
    observacoes TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(licenca_id) REFERENCES licencas (id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id),
    FOREIGN KEY(usuario_id) REFERENCES usuarios (id)
);

CREATE INDEX ix_atribuicoes_licenca_ativo_id ON atribuicoes_licenca (ativo_id);

CREATE INDEX ix_atribuicoes_licenca_licenca_id ON atribuicoes_licenca (licenca_id);

CREATE INDEX ix_atribuicoes_licenca_usuario_id ON atribuicoes_licenca (usuario_id);

-- O que o agente do Nexus reportou instalado numa máquina.
CREATE TABLE softwares_instalados (
    id SERIAL NOT NULL,
    ativo_id INTEGER NOT NULL,
    nome VARCHAR(300) NOT NULL,
    versao VARCHAR(80),
    fabricante VARCHAR(120),
    dominio VARCHAR(20),
    origem VARCHAR(40) NOT NULL,
    coletado_em TIMESTAMP WITHOUT TIME ZONE,
    software_id INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id),
    FOREIGN KEY(software_id) REFERENCES softwares (id)
);

CREATE INDEX ix_softwares_instalados_ativo_id ON softwares_instalados (ativo_id);

CREATE INDEX ix_softwares_instalados_dominio ON softwares_instalados (dominio);

CREATE INDEX ix_softwares_instalados_nome ON softwares_instalados (nome);

CREATE INDEX ix_softwares_instalados_software_id ON softwares_instalados (software_id);

-- Relacionamento 1:1 com `Ativo` (ativo_id é PK e FK).
CREATE TABLE ativos_ti (
    ativo_id INTEGER NOT NULL,
    hostname VARCHAR(120),
    mac_address VARCHAR(17),
    ip VARCHAR(45),
    so VARCHAR(120),
    dominio_ad VARCHAR(120),
    cpu VARCHAR(120),
    ram_gb INTEGER,
    armazenamento_gb INTEGER,
    inventario_json TEXT,
    inventario_em TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (ativo_id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id) ON DELETE CASCADE
);

CREATE INDEX ix_ativos_ti_hostname ON ativos_ti (hostname);

CREATE TABLE usuarios_do_ativo (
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

CREATE INDEX ix_usuarios_do_ativo_ativo_id ON usuarios_do_ativo (ativo_id);

CREATE INDEX ix_usuarios_do_ativo_nome ON usuarios_do_ativo (nome);

CREATE INDEX ix_usuarios_do_ativo_ultimo_login ON usuarios_do_ativo (ultimo_login);

-- Máquina identificada pela própria chave (agente 1.2 em diante).
CREATE TABLE dispositivos_agente (
    id SERIAL NOT NULL,
    chave_publica VARCHAR(200) NOT NULL,
    chave_hash VARCHAR(64) NOT NULL,
    protecao VARCHAR(20),
    sistema VARCHAR(20),
    versao_agente VARCHAR(40),
    estado VARCHAR(20) NOT NULL,
    motivos VARCHAR(400),
    motivo_estado VARCHAR(400),
    codigo_conferencia VARCHAR(12) NOT NULL,
    hostname VARCHAR(120),
    dominio VARCHAR(160),
    no_dominio BOOLEAN NOT NULL,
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
    codigo_id INTEGER,
    planta_id INTEGER,
    ativo_id INTEGER,
    token_agente_id INTEGER,
    substituido_por_id INTEGER,
    visto_em TIMESTAMP WITH TIME ZONE,
    avaliado_em TIMESTAMP WITH TIME ZONE,
    aprovacao VARCHAR(30),
    aprovado_em TIMESTAMP WITH TIME ZONE,
    aprovado_por_id INTEGER,
    decidido_em TIMESTAMP WITH TIME ZONE,
    decidido_por_id INTEGER,
    ad_estado VARCHAR(20),
    ad_verificado_em TIMESTAMP WITH TIME ZONE,
    ignorar_ad BOOLEAN NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(codigo_id) REFERENCES codigos_instalacao (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id),
    FOREIGN KEY(token_agente_id) REFERENCES tokens_agente (id),
    FOREIGN KEY(substituido_por_id) REFERENCES dispositivos_agente (id),
    FOREIGN KEY(aprovado_por_id) REFERENCES usuarios (id),
    FOREIGN KEY(decidido_por_id) REFERENCES usuarios (id)
);

CREATE INDEX ix_dispositivos_agente_ativo ON dispositivos_agente (ativo_id, estado);

CREATE INDEX ix_dispositivos_agente_estado ON dispositivos_agente (estado, id);

CREATE INDEX ix_dispositivos_agente_hostname ON dispositivos_agente (hostname);

CREATE INDEX ix_dispositivos_agente_serial ON dispositivos_agente (serial);

CREATE INDEX ix_dispositivos_agente_uuid_placa ON dispositivos_agente (uuid_placa);

CREATE UNIQUE INDEX ix_dispositivos_agente_chave_hash ON dispositivos_agente (chave_hash);

CREATE TABLE acoes_agente (
    id SERIAL NOT NULL,
    token_id INTEGER NOT NULL,
    ativo_id INTEGER NOT NULL,
    planta_id INTEGER,
    solicitante_id INTEGER,
    solicitante_nome VARCHAR(160) NOT NULL,
    tipo VARCHAR(32) NOT NULL,
    estado VARCHAR(20) NOT NULL,
    solicitada_em TIMESTAMP WITH TIME ZONE NOT NULL,
    expira_em TIMESTAMP WITH TIME ZONE NOT NULL,
    encerrada_em TIMESTAMP WITH TIME ZONE,
    resultado VARCHAR(32),
    lote_id INTEGER,
    lote_alvo VARCHAR(160),
    lote_entregue_em TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(token_id) REFERENCES tokens_agente (id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id),
    FOREIGN KEY(solicitante_id) REFERENCES usuarios (id) ON DELETE SET NULL,
    FOREIGN KEY(lote_id) REFERENCES coletas_agente_lote (id)
);

CREATE INDEX ix_acoes_agente_fila ON acoes_agente (token_id, estado, id);

CREATE INDEX ix_acoes_agente_historico ON acoes_agente (ativo_id, planta_id, id);

CREATE INDEX ix_acoes_agente_lote_entrega ON acoes_agente (lote_entregue_em);

CREATE INDEX ix_acoes_agente_lote_itens ON acoes_agente (lote_id, id);

-- Transferência de um ativo entre plantas, com dupla aprovação.
CREATE TABLE transferencias (
    id SERIAL NOT NULL,
    ativo_id INTEGER NOT NULL,
    planta_origem_id INTEGER NOT NULL,
    planta_destino_id INTEGER NOT NULL,
    motivo VARCHAR(30) NOT NULL,
    motivo_detalhe TEXT,
    observacoes TEXT,
    solicitado_por_id INTEGER NOT NULL,
    status VARCHAR(30) NOT NULL,
    aprovado_destino_por_id INTEGER,
    aprovado_destino_em TIMESTAMP WITHOUT TIME ZONE,
    aprovado_admin_por_id INTEGER,
    aprovado_admin_em TIMESTAMP WITHOUT TIME ZONE,
    recusado_por_id INTEGER,
    recusado_em TIMESTAMP WITHOUT TIME ZONE,
    motivo_recusa TEXT,
    requer_envio BOOLEAN,
    lote VARCHAR(40),
    transporte VARCHAR(60),
    nota VARCHAR(80),
    enviado_por_id INTEGER,
    enviado_em TIMESTAMP WITHOUT TIME ZONE,
    recebido_por_id INTEGER,
    recebido_em TIMESTAMP WITHOUT TIME ZONE,
    conferido_qr BOOLEAN,
    avaria TEXT,
    avaria_resolvida_em TIMESTAMP WITHOUT TIME ZONE,
    manutencao_id INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id),
    FOREIGN KEY(planta_origem_id) REFERENCES plantas (id),
    FOREIGN KEY(planta_destino_id) REFERENCES plantas (id),
    FOREIGN KEY(solicitado_por_id) REFERENCES usuarios (id),
    FOREIGN KEY(aprovado_destino_por_id) REFERENCES usuarios (id),
    FOREIGN KEY(aprovado_admin_por_id) REFERENCES usuarios (id),
    FOREIGN KEY(recusado_por_id) REFERENCES usuarios (id),
    FOREIGN KEY(enviado_por_id) REFERENCES usuarios (id),
    FOREIGN KEY(recebido_por_id) REFERENCES usuarios (id),
    FOREIGN KEY(manutencao_id) REFERENCES manutencoes (id)
);

CREATE INDEX ix_transferencias_ativo_id ON transferencias (ativo_id);

CREATE INDEX ix_transferencias_lote ON transferencias (lote);

CREATE INDEX ix_transferencias_planta_destino_id ON transferencias (planta_destino_id);

CREATE INDEX ix_transferencias_planta_origem_id ON transferencias (planta_origem_id);

CREATE INDEX ix_transferencias_status ON transferencias (status);

CREATE TABLE desligamento_itens (
    id SERIAL NOT NULL,
    desligamento_id INTEGER NOT NULL,
    ativo_id INTEGER,
    nome VARCHAR(200) NOT NULL,
    tipo VARCHAR(160),
    patrimonio VARCHAR(120),
    numero_serie VARCHAR(160),
    origem VARCHAR(16) NOT NULL,
    desde TIMESTAMP WITH TIME ZONE,
    situacao VARCHAR(12) NOT NULL,
    observacao TEXT,
    acessorios JSON NOT NULL,
    lido_em TIMESTAMP WITH TIME ZONE,
    conferido_em TIMESTAMP WITH TIME ZONE,
    conferido_por_id INTEGER,
    manutencao_id INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(desligamento_id) REFERENCES desligamentos (id) ON DELETE CASCADE,
    FOREIGN KEY(ativo_id) REFERENCES ativos (id),
    FOREIGN KEY(conferido_por_id) REFERENCES usuarios (id) ON DELETE SET NULL,
    FOREIGN KEY(manutencao_id) REFERENCES manutencoes (id)
);

CREATE INDEX ix_desligamento_itens_ativo_id ON desligamento_itens (ativo_id);

CREATE INDEX ix_desligamento_itens_desligamento_id ON desligamento_itens (desligamento_id);

-- Um empréstimo, do pedido ao encerramento.
CREATE TABLE emprestimos (
    id SERIAL NOT NULL,
    ativo_id INTEGER NOT NULL,
    planta_id INTEGER,
    usuario_id INTEGER,
    retirado_por_nome VARCHAR(160),
    departamento_id INTEGER,
    situacao VARCHAR(30) NOT NULL,
    finalidade VARCHAR(200),
    observacoes TEXT,
    reservado_em TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    retirada_prevista TIMESTAMP WITH TIME ZONE,
    retirado_em TIMESTAMP WITH TIME ZONE,
    devolucao_prevista TIMESTAMP WITH TIME ZONE,
    devolvido_em TIMESTAMP WITH TIME ZONE,
    vistoriado_em TIMESTAMP WITH TIME ZONE,
    cancelado_em TIMESTAMP WITH TIME ZONE,
    reservado_por_id INTEGER,
    retirada_registrada_por_id INTEGER,
    devolucao_registrada_por_id INTEGER,
    vistoriado_por_id INTEGER,
    termo_id INTEGER,
    tem_avaria BOOLEAN NOT NULL,
    manutencao_id INTEGER,
    bloqueado BOOLEAN NOT NULL,
    ultima_cobranca_em TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(ativo_id) REFERENCES ativos (id),
    FOREIGN KEY(planta_id) REFERENCES plantas (id),
    FOREIGN KEY(usuario_id) REFERENCES usuarios (id),
    FOREIGN KEY(departamento_id) REFERENCES departamentos (id),
    FOREIGN KEY(reservado_por_id) REFERENCES usuarios (id),
    FOREIGN KEY(retirada_registrada_por_id) REFERENCES usuarios (id),
    FOREIGN KEY(devolucao_registrada_por_id) REFERENCES usuarios (id),
    FOREIGN KEY(vistoriado_por_id) REFERENCES usuarios (id),
    FOREIGN KEY(termo_id) REFERENCES termos (id),
    FOREIGN KEY(manutencao_id) REFERENCES manutencoes (id)
);

CREATE INDEX ix_emprestimos_ativo_id ON emprestimos (ativo_id);

CREATE INDEX ix_emprestimos_planta_id ON emprestimos (planta_id);

CREATE INDEX ix_emprestimos_situacao ON emprestimos (situacao);

CREATE TABLE entregas_termo (
    id SERIAL NOT NULL,
    termo_id INTEGER NOT NULL,
    modelo_id INTEGER NOT NULL,
    criado_por INTEGER NOT NULL,
    destinatario VARCHAR(160) NOT NULL,
    login_ad VARCHAR(120) NOT NULL,
    colaborador VARCHAR(160) NOT NULL,
    estado VARCHAR(24) NOT NULL,
    convite_hash VARCHAR(64) NOT NULL,
    expira_em TIMESTAMP WITH TIME ZONE NOT NULL,
    sessao_hash VARCHAR(64),
    sessao_expira_em TIMESTAMP WITH TIME ZONE,
    desafio_hash VARCHAR(64),
    desafio_expira_em TIMESTAMP WITH TIME ZONE,
    respostas JSON,
    imagem_assinatura BYTEA,
    aceite_em TIMESTAMP WITH TIME ZONE,
    assinado_em TIMESTAMP WITH TIME ZONE,
    comprovante JSON,
    pdf_assinado BYTEA,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(termo_id) REFERENCES termos (id) ON DELETE CASCADE,
    FOREIGN KEY(modelo_id) REFERENCES modelos_termo_entrega (id),
    FOREIGN KEY(criado_por) REFERENCES usuarios (id),
    UNIQUE (convite_hash),
    UNIQUE (desafio_hash)
);

CREATE INDEX ix_entregas_termo_termo_id ON entregas_termo (termo_id);

-- Número de uso único que o dispositivo assina para abrir uma sessão.
CREATE TABLE desafios_agente (
    id SERIAL NOT NULL,
    dispositivo_id INTEGER NOT NULL,
    valor_hash VARCHAR(64) NOT NULL,
    expira_em TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(dispositivo_id) REFERENCES dispositivos_agente (id) ON DELETE CASCADE,
    UNIQUE (valor_hash)
);

CREATE INDEX ix_desafios_agente_dispositivo_id ON desafios_agente (dispositivo_id);

-- Credencial curta (1 hora) de um dispositivo aprovado.
CREATE TABLE sessoes_agente (
    id SERIAL NOT NULL,
    dispositivo_id INTEGER NOT NULL,
    token_agente_id INTEGER NOT NULL,
    token_hash VARCHAR(64) NOT NULL,
    criada_em TIMESTAMP WITH TIME ZONE NOT NULL,
    expira_em TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(dispositivo_id) REFERENCES dispositivos_agente (id) ON DELETE CASCADE,
    FOREIGN KEY(token_agente_id) REFERENCES tokens_agente (id)
);

CREATE INDEX ix_sessoes_agente_dispositivo_id ON sessoes_agente (dispositivo_id);

CREATE UNIQUE INDEX ix_sessoes_agente_token_hash ON sessoes_agente (token_hash);

-- A resposta de um item do checklist num empréstimo.
CREATE TABLE emprestimo_itens (
    id SERIAL NOT NULL,
    emprestimo_id INTEGER NOT NULL,
    checklist_item_id INTEGER,
    momento VARCHAR(30) NOT NULL,
    rotulo VARCHAR(160) NOT NULL,
    ok BOOLEAN NOT NULL,
    observacoes TEXT,
    conferido_por_id INTEGER,
    conferido_em TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    deleted_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(emprestimo_id) REFERENCES emprestimos (id),
    FOREIGN KEY(checklist_item_id) REFERENCES checklist_itens (id),
    FOREIGN KEY(conferido_por_id) REFERENCES usuarios (id)
);

CREATE INDEX ix_emprestimo_itens_emprestimo_id ON emprestimo_itens (emprestimo_id);

CREATE INDEX ix_emprestimo_itens_momento ON emprestimo_itens (momento);

ALTER TABLE departamentos ADD FOREIGN KEY(gestor_id) REFERENCES usuarios (id);

ALTER TABLE departamentos ADD FOREIGN KEY(planta_id) REFERENCES plantas (id);

ALTER TABLE usuarios ADD FOREIGN KEY(departamento_id) REFERENCES departamentos (id);

ALTER TABLE usuarios ADD FOREIGN KEY(funcionario_id) REFERENCES funcionarios (id);

ALTER TABLE usuarios ADD FOREIGN KEY(planta_id) REFERENCES plantas (id);

COMMIT;
