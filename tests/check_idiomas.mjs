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
  "frontend/js/notificacoes.js", "frontend/js/versao_servidor.js", "frontend/js/barra_lateral.js", "frontend/js/views/login.js"];

/** Parece texto para a pessoa ler: começa com maiúscula ou tem acento, e não é código. */
const PARECE_TEXTO = /^\s*[A-ZÀ-Ú][a-zà-ú]{2,}|[à-úÀ-Ú]|[a-zà-ú]{2,} [a-zà-ú]{2,} [a-zà-ú]{2,}/;
const NAO_E_TEXTO = [/^Nexus$/, /^Ctrl /, /^(btn|login-card) /, /^(Escape|Enter|Tab|Control|Backspace)/, /^Arrow/, /^Content-Type$/, /^Mac\|/, /^[\w-]+(\/|\.)[\w.-]+/, /^Falha ao montar/, /^Tradução indisponível/,
  /^(Bearer|Authorization|GET|POST)/, /^Method Not/, /^M\d/, /^<(circle|path|rect|svg|line|poly|ellipse)/];

function arquivos(pasta, extensao) {
  return readdirSync(join(RAIZ, pasta)).flatMap((nome) => {
    const caminho = `${pasta}/${nome}`;
    if (statSync(join(RAIZ, caminho)).isDirectory()) return /^(lib|idiomas|__pycache__)$/.test(nome) ? [] : arquivos(caminho, extensao);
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
  const conferir = (no, texto, pais) => {
    const pai = pais.at(-2);
    const chamada = pais.findLast((p) => p.type === "CallExpression");
    const nome = chamada?.callee.name || chamada?.callee.property?.name;
    if (pai?.type === "CallExpression" && pai.callee.name === "t" && pai.arguments[0] === no) { diretos.add(texto); usados.set(texto, `${arquivo}:${no.loc.start.line}`); return; }
    // Botões de diálogo e mensagens passam pelo `t()` dentro do próprio componente.
    const traduzSozinho = (pai?.type === "Property" && pai.key.name === "label")
      || (pai?.type === "AssignmentPattern" && pai.left.name === "confirmLabel")
      || (["toast", "mostrarErro"].includes(nome) && chamada.arguments.includes(no));
    if (traduzSozinho && texto) { usados.set(texto, `${arquivo}:${no.loc.start.line}`); return; }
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
const servidor = arquivos("app", ".py").map((a) => readFileSync(join(RAIZ, a), "utf8")).join("\n").replace(/"\s*\n\s*f?"/g, "");

const problemas = [];
const valores = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join();
const falta = new Set();
for (const idioma of IDIOMAS) {
  const { default: textos } = await import(pathToFileURL(join(RAIZ, `frontend/js/idiomas/${idioma}.js`)));
  for (const [texto, onde] of usados) {
    const obrigatorio = diretos.has(texto) || PRONTAS.includes(onde.split(":")[0]);
    if (!obrigatorio || Object.hasOwn(textos, texto)) continue;
    falta.add(texto);
    problemas.push(`${idioma}: falta ${JSON.stringify(texto)} (${onde})`);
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
