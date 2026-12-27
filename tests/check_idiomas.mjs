/**
 * As traduções estão completas?
 *
 * 1. Todo `t("texto")` tem tradução em cada idioma, com os mesmos `{valores}`.
 * 2. Nenhuma tradução sobrou: o texto em português ainda existe no sistema.
 * 3. Nas telas já traduzidas (`PRONTAS`), nenhum texto ficou fora do `t()`.
 *
 *     node tests/check_idiomas.mjs            confere
 *     node tests/check_idiomas.mjs --faltam   lista só o que falta traduzir
 */
import { spawnSync } from "node:child_process";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

// O analisador interno só é visível com esta opção: o script se chama de novo com ela.
if (!process.execArgv.includes("--expose-internals")) {
  const r = spawnSync(process.execPath, ["--expose-internals", fileURLToPath(import.meta.url), ...process.argv.slice(2)], { stdio: "inherit" });
  process.exit(r.status ?? 1);
}
const require = createRequire(import.meta.url);
const acorn = require("internal/deps/acorn/acorn/dist/acorn");
const { ancestor } = require("internal/deps/acorn/acorn-walk/dist/walk");

const RAIZ = fileURLToPath(new URL("..", import.meta.url));
const IDIOMAS = ["en", "es"];

/** Telas inteiras já traduzidas. Cada parte da tradução acrescenta as suas. */
const PRONTAS = ["frontend/app.js", "frontend/js/ui.js", "frontend/js/state.js", "frontend/js/em_partes.js", "frontend/js/painel_modulos.js",
  "frontend/js/notificacoes.js", "frontend/js/versao_servidor.js", "frontend/js/barra_lateral.js", "frontend/js/views/login.js",
  ...["seletor_ativo", "lookups", "label", "termos_entrega_ativo", "donos", "devolucao", "views/rh", "views/desligamentos", "charts", "views/inventario", "views/busca", "views/ativos", "views/smartphones", "views/linhas", "views/infraestrutura", "views/rede", "views/ativo_ficha",
    "views/ativo_detalhes", "views/ativo_acoes_agente", "views/ativos_delegados", "views/coleta_agente_lote", "views/importar_ativos",
    "views/impressao", "views/scanner", "views/monitor_impressoras", "views/avisos_email",
    "mapa_planta", "views/emprestimos", "views/movimentacoes", "views/manutencoes", "views/produtos", "views/contagens", "views/contagem_leitura",
    "views/mapa", "views/mapa_salas", "views/calendario", "views/avisos",
    "views/kanban", "views/kanban_views", "views/contratos", "views/descarte", "views/reporte", "views/software", "views/financeiro", "views/painel_gestor",
    "views/relatorios", "views/relatorios_calculado", "views/relatorios_comum", "views/relatorios_filtros", "views/relatorios_inicio",
    "views/relatorios_montador", "views/relatorios_resumo", "views/relatorios_idioma",
    "views/admin", "views/admin_agente", "views/admin_auditoria", "views/admin_auth", "views/admin_backups", "views/admin_banco", "views/admin_checklist",
    "views/admin_etiquetas", "views/admin_funcionarios", "views/admin_usuarios", "views/admin_integracao", "views/admin_lgpd", "views/admin_manutencao", "views/admin_notificacoes",
    "views/admin_ollama", "views/admin_plantas", "views/admin_sessao", "views/admin_termo_entrega", "views/cadastros", "views/dashboard", "views/seguranca",
    "views/tour_novidades", "blocos_inicio", "bloco_montado", "montador_nomes", "pecas_bloco", "pecas_janela", "views/montador", "views/tela_personalizada", "views/telas", "tv", "views/tv", "views/tv_montar", "views/tv_links", "tv_convidado", "views/tv_pagina", "tv_paginas", "views/config_livres", "blocos_livres", "acoes_de_bloco", "api", "erros", "chat_ia", "aviso_manutencao", "router"].map((tela) => `frontend/js/${tela}.js`)];

/** O que fica em português de propósito: arquivo exportado, palavras da busca e nomes que o servidor usa. */
const EM_PORTUGUES = {
  "frontend/js/views/scanner.js": ["Encontrado", "De outro local", "Fora do inventário", "Situação", "Patrimônio", "Nº de série / código lido", "Modelo",
    "Com quem", "Cadastrado em", "Lido em", "Faltando"],
  "frontend/js/views/busca.js": ["Ativos", "Linhas", "cadastrar criar ativo equipamento incluir", "chamado conserto reparo defeito os", "scanner leitura camera conferir",
    "grafico situacao estoque uso dashboard", "enviar mover planta filial", "notificacoes alertas sino"],
  "frontend/js/views/inventario.js": ["Sem departamento"],
  // O acessório é guardado em português, como as etapas do checklist; a tela traduz os comuns.
  "frontend/js/views/smartphones.js": ["Carregador", "Cabo USB-C", "Capa", "Película", "Fone"],
  "frontend/js/views/mapa_salas.js": ["Outros equipamentos", "ões"],
  "frontend/js/views/contagem_leitura.js": ["Contagem da planta", "Contagem · "],
  "frontend/js/views/painel_gestor.js": ["Sem departamento"],
  // O certificado é um documento da empresa.
  "frontend/js/views/descarte.js": ["foram entregues a", "para destinação conforme a Política Nacional de Resíduos Sólidos (Lei 12.305/2010).", " para destinação conforme a Política Nacional de Resíduos Sólidos (Lei 12.305/2010).",
    ", com nota fiscal de saída.", "foram devolvidos ao fornecedor ", "foram baixados por perda, roubo ou furto, com o registro da ocorrência.",
    "Baixa patrimonial e destinação ambientalmente adequada", "Certificamos que", "do patrimônio da empresa,", "o equipamento abaixo foi retirado",
    "equipamentos abaixo foram retirados", "tiveram seus dados apagados de forma irrecuperável ou o meio de armazenamento destruído, e ", "Patrimônio", "Equipamento",
    "Nº de série", "Tratamento dos dados", "Responsável de TI", "Registro", "Empresa recicladora", "Autenticidade:", "PRÉVIA", "Certificado"],
  // Os valores do servidor, em português, escolhem a cor.
  "frontend/js/views/relatorios_comum.js": ["Em trânsito", "Retirado", "Enviando", "Enviado", "Assinando", "Estoque", "Aprovada", "Concluída", "Recebida",
    "Transferida sem aprovação", "Vistoriado", "Emitido", "Assinado", "Aprovado", "Manutenção", "Aberta", "Aguardando destino", "Aguardando administrador",
    "Devolvido", "Atenção", "Finalizada", "Rascunho", "Aguardando o computador", "Pendente", "Suspenso", "Emprestado", "Reservado", "Cancelada", "Cancelado",
    "Não iniciada", "Não enviado", "Substituído", "Descartado", "Atrasada", "Recusada", "Zerado", "Abaixo do mínimo", "Código vencido", "Link vencido",
    "Falha no envio", "Revogado", "Recusado"],
  "frontend/js/views/relatorios_filtros.js": ["Excluiu"],
  "frontend/js/views/relatorios_idioma.js": ["Baixa", "Relatório de", "Sem"],
  "frontend/js/views/relatorios_resumo.js": ["Outros"],
  // Nome do arquivo baixado.
  "frontend/js/views/relatorios.js": ["inventário", "ativos_por_usuário", "movimentações", "manutenções", "consumíveis_abaixo_do_mínimo"],
  // CSV exportado.
  "frontend/js/views/financeiro.js": ["Mês", "Locação", "Software", "Manutenção", "Total"],
  "frontend/js/views/movimentacoes.js": ["Empréstimo entre plantas", "Transferência definitiva do ativo", "Outro motivo", "Malote", "Correios",
    "Transportadora", "Motorista da empresa", "Em mãos", "Patrimônio", "Modelo", "Origem", "Destino", "Motivo", "Situação", "Solicitada em",
    "Solicitada por", "Transporte", "Nota", "Enviada em", "Recebida em", "Conferida por QR", "Avaria", "Lote", "não"],
  "frontend/js/views/manutencoes.js": ["Aberta", "Em andamento", "Concluída", "Cancelada", "Patrimônio", "Equipamento", "Problema", "Com quem", "Status",
    "Abertura", "Conclusão", "Dias úteis", "Prazo", "Fora do prazo", "Orçamento", "Situação do orçamento", "Custo", "Garantia", "não"],
  "frontend/js/views/produtos.js": ["Código", "Produto", "Categoria", "Em estoque", "Mínimo", "Consumo/mês", "Comprar", "Preço unitário", "Total"],
  "frontend/js/api.js": ["Retry-After"],
  // Pedaços da mensagem do servidor e nomes técnicos.
  "frontend/js/erros.js": ["extra inputs are not permitted", "já existe", "já cadastrado", "não tem permissão", "permissão insuficiente", "obrigatório",
    "Hostname", "Driver", "Base DN", "Payload"],
  // Palavras da busca de configurações.
  "frontend/js/views/admin.js": ["pessoas acesso login perfil grupo planta permissão senha mfa", "active directory ldap senha domínio login de rede",
    "sessão expiração login timeout segurança minutos", "localidades unidade filial cnpj site", "template layout design qr", "impressoras zpl tspl rede térmica",
    "inventário vistoria", "entrega aceite assinatura checklist pdf", "imagem galeria mídia anexo", "histórico trilha quem fez rastro logs",
    "dados retenção anonimização expurgo", "cópia restaurar segurança dump salvar", "sessão derrubar logado online bloqueio", "instalação serial token pendente coleta",
    "ollama openai openrouter token modelo inteligência artificial", "api token chamados credencial integração", "email smtp aviso alerta toner devolução",
    "postgresql servidor sqlite mysql dba", "colaboradores matrícula ou espelho active directory sincronização desligados rh"],
  "frontend/js/views/admin_backups.js": ["America/"],
  "frontend/js/views/admin_etiquetas.js": ["80 × 40 mm", "60 × 40 mm", "50 × 30 mm", "40 × 25 mm", "30 × 20 mm"],
  "frontend/js/views/admin_integracao.js": ["Notebook sem rede", "Aberto", "card row between"],
  "frontend/js/views/admin_ollama.js": ["Ollama", "OpenAI"],
  // O termo é um documento da empresa: os rótulos impressos ficam em português.
  "frontend/js/views/admin_termo_entrega.js": ["Aceite de leitura", "Texto livre", "Matrícula", "Nome do colaborador", "Patrimônio do equipamento", "Acessórios entregues",
    "Data", "Assinatura", "Termo de entrega"],
  "frontend/js/views/seguranca.js": ["recado erro oculto"],
  "frontend/js/montador_nomes.js": ["Raspberry"],
  "frontend/js/views/montador.js": ["÷"],
  // Pedaços da descrição que o servidor manda em português.
  "frontend/js/chat_ia.js": ["começa com ", "até ", "no mínimo ", "no máximo ", "com nível lido", "Sem", "Por ", "Início"],
};

/** Parece texto para a pessoa ler: começa com maiúscula ou tem acento, e não é código. */
const PARECE_TEXTO = /^\s*[A-ZÀ-Ú][a-zà-ú]{2,}|[à-úÀ-Ú]|[a-zà-ú]{2,} [a-zà-ú]{2,} [a-zà-ú]{2,}/;
const NAO_E_TEXTO = [/^Nexus$/, /^Ctrl /, /^(btn|kb-btn|login-card|row|busca-caixa|ativos-topo|ativos-topo-acoes) /, /^[a-z-]+:\d/, /^;border|^justify-content/, /^[A-Z][a-z]+([A-Z][a-z]+)+$/, /^[×≈]$/, /^(Escape|Enter|Tab|Control|Backspace)/, /^Arrow/, /^Content-Type$/, /^Mac\|/, /^[\w-]+(\/|\.)[\w.-]+/, /^Falha ao montar/, /^Tradução indisponível/,
  /^(Bearer|Authorization|GET|POST)/, /^Method Not/, /^M\d/, /^<(circle|path|rect|svg|line|poly|ellipse)/];

function arquivos(pasta, extensao) {
  return readdirSync(join(RAIZ, pasta)).flatMap((nome) => {
    const caminho = `${pasta}/${nome}`;
    if (statSync(join(RAIZ, caminho)).isDirectory()) return /^(idiomas|__pycache__|addons)$|^three\./.test(nome) ? [] : arquivos(caminho, extensao);
    return nome.endsWith(extensao) ? [caminho] : [];
  });
}

const usados = new Map(); // texto -> onde
const diretos = new Set(); // os que passam por um t("...") escrito na tela
const soltos = [];
let codigo = "";
for (const arquivo of arquivos("frontend", ".js")) {
  const fonte = readFileSync(join(RAIZ, arquivo), "utf8").replace(/^\uFEFF/, "");
  codigo += fonte;
  const arvore = acorn.parse(fonte, { ecmaVersion: "latest", sourceType: "module", locations: true });
  const pronta = PRONTAS.includes(arquivo);
  const temPlural = /import \{[^}]*\bplural\b[^}]*\} from "[./]*idioma\.js"/.test(fonte); // há telas com uma função própria de mesmo nome
  const conferir = (no, texto, pais) => {
    const pai = pais.at(-2);
    const chamada = pais.findLast((p) => p.type === "CallExpression");
    const nome = chamada?.callee.name || chamada?.callee.property?.name;
    if (pai?.type === "CallExpression" && ((pai.callee.name === "t" && pai.arguments[0] === no)
      || (temPlural && pai.callee.name === "plural" && pai.arguments.slice(1, 3).includes(no)))) { diretos.add(texto); usados.set(texto, `${arquivo}:${no.loc.start.line}`); return; }
    // Botões de diálogo e mensagens passam pelo `t()` dentro do próprio componente.
    const traduzSozinho = (pai?.type === "Property" && pai.key.name === "label" && nome !== "optionsOf")
      || (pai?.type === "AssignmentPattern" && ["confirmLabel", "cancelLabel"].includes(pai.left.name))
      || (["toast", "mostrarErro"].includes(nome) && chamada.arguments.includes(no));
    if (traduzSozinho && texto) { usados.set(texto, `${arquivo}:${no.loc.start.line}`); return; }
    if (EM_PORTUGUES[arquivo]?.includes(texto)) return;
    if (!pronta || !PARECE_TEXTO.test(texto) || NAO_E_TEXTO.some((r) => r.test(texto))) return;
    if (pai?.type === "ImportDeclaration" || (pai?.type === "Property" && pai.key === no)) return;
    if (chamada?.callee.object?.name === "console") return;
    soltos.push(`${arquivo}:${no.loc.start.line}  ${JSON.stringify(texto.slice(0, 80))}`);
  };
  ancestor(arvore, {
    Literal(no, _, pais) { if (typeof no.value === "string") conferir(no, no.value, pais); },
    TemplateElement(no, _, pais) { conferir(no, (no.value.cooked || "").replace(/<[^>]*>/g, " ").trim(), pais); },
  });
}

// Mensagens do servidor também são traduzidas. O Python junta textos vizinhos.
const python = arquivos("app", ".py").map((a) => readFileSync(join(RAIZ, a), "utf8")).join("\n").replace(/"\s*\n\s*f?"/g, "");
// f"{n} dia{'s' if n != 1 else ''}" vale pelas duas formas.
const servidor = python + python.replace(/\{'s' if [^}]*\}/g, "s") + python.replace(/\{'s' if [^}]*\}/g, "");
const servidorMinusculo = servidor.toLowerCase();

const problemas = [];
const valores = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join();
const falta = new Set();
for (const idioma of IDIOMAS) {
  const { default: textos, servidor: frases } = await import(pathToFileURL(join(RAIZ, `frontend/js/idiomas/${idioma}.js`)));
  for (const [texto, onde] of usados) {
    const obrigatorio = diretos.has(texto) || PRONTAS.includes(onde.split(":")[0]);
    if (!obrigatorio || Object.hasOwn(textos, texto)) continue;
    falta.add(texto);
    problemas.push(`${idioma}: falta ${JSON.stringify(texto)} (${onde})`);
  }
  for (const [texto, traducao] of Object.entries(frases)) {
    if (valores(texto) !== valores(traducao)) problemas.push(`${idioma}: os {valores} não batem em ${JSON.stringify(texto)}`);
    // O servidor põe a maiúscula sozinho em alguns nomes ("suspensa" vira "Suspensa").
    if (!texto.split(/\{\w+\}/).every((trecho) => servidorMinusculo.includes(trecho.trim().toLowerCase()))) problemas.push(`${idioma}: o servidor não manda mais ${JSON.stringify(texto)}`);
  }
  for (const [texto, traducao] of Object.entries(textos)) {
    if (valores(texto) !== valores(traducao)) problemas.push(`${idioma}: os {valores} não batem em ${JSON.stringify(texto)}`);
    if (!traducao.trim()) problemas.push(`${idioma}: tradução vazia em ${JSON.stringify(texto)}`);
    if (!codigo.includes(JSON.stringify(texto)) && !servidor.includes(texto)) problemas.push(`${idioma}: sobrou ${JSON.stringify(texto)}`);
  }
}

if (process.argv.includes("--faltam")) {
  console.log([...falta].join("\n"));
  process.exit(0);
}
problemas.push(...soltos.map((s) => `fora do t(): ${s}`));
if (problemas.length) {
  console.error(problemas.join("\n"));
  console.error(`\n${problemas.length} problema(s) de tradução.`);
  process.exit(1);
}
console.log(`Traduções completas: ${usados.size} textos conferidos em ${IDIOMAS.length} idiomas; ${PRONTAS.length} arquivos sem texto solto.`);
