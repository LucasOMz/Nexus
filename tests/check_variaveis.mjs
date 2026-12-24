/**
 * Toda variável usada no frontend está declarada?
 *
 * `financeiro.js` já usou `sw.titulos` sem nunca ter declarado `sw`: é
 * JavaScript válido, `node --check` e os outros testes passaram, e a tela
 * quebrou com `sw is not defined`.
 *
 * A primeira versão procurava por texto e acusava o que estava certo. Esta lê
 * a árvore do código com o analisador que já vem no Node (acorn), então
 * respeita escopo, desestruturação e template — sem instalar nada.
 *
 *     node tests/check_variaveis.mjs
 */
import { spawnSync } from "node:child_process";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { createRequire } from "node:module";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";

// O analisador interno só é visível com esta opção: o script se chama de novo com ela.
if (!process.execArgv.includes("--expose-internals")) {
  const r = spawnSync(process.execPath, ["--expose-internals", fileURLToPath(import.meta.url)], { stdio: "inherit" });
  process.exit(r.status ?? 1);
}
const require = createRequire(import.meta.url);
const acorn = require("internal/deps/acorn/acorn/dist/acorn");
const { ancestor } = require("internal/deps/acorn/acorn-walk/dist/walk");

const RAIZ = fileURLToPath(new URL("..", import.meta.url));

/** O que o navegador oferece e o Node não. O resto vem de `globalThis`. */
const NAVEGADOR = new Set(`window document localStorage sessionStorage location history self alert confirm prompt
  FileReader Image Audio HTMLElement Element Node NodeFilter matchMedia getComputedStyle requestAnimationFrame
  cancelAnimationFrame IntersectionObserver MutationObserver ResizeObserver DOMPoint DOMParser XMLSerializer
  indexedDB Notification BarcodeDetector ClipboardItem CSS caches clients skipWaiting registration arguments`.split(/\s+/));

const ehFuncao = (n) => /Function/.test(n.type);
const ehEscopo = (n) => ehFuncao(n) || /^(Program|BlockStatement|For\w*Statement|SwitchStatement|CatchClause|Class\w+)$/.test(n.type);

/** Nomes criados por um padrão: `a`, `{ a, b: c = 1 }`, `[a, ...b]`. */
function nomesDe(p) {
  if (!p) return [];
  if (p.type === "Identifier") return [p.name];
  if (p.type === "ObjectPattern") return p.properties.flatMap((x) => nomesDe(x.value || x.argument));
  if (p.type === "ArrayPattern") return p.elements.flatMap(nomesDe);
  if (p.type === "AssignmentPattern") return nomesDe(p.left);
  if (p.type === "RestElement") return nomesDe(p.argument);
  return [];
}

/** `[nome, linha]` de cada variável lida ou atribuída sem declaração ao alcance. */
export function soltas(fonte) {
  const arvore = acorn.parse(fonte, { ecmaVersion: "latest", sourceType: "module", locations: true });
  const escopos = new Map();
  const declarar = (no, nomes) => {
    if (!escopos.has(no)) escopos.set(no, new Set());
    nomes.forEach((n) => escopos.get(no).add(n));
  };
  const acima = (pais, teste) => pais.slice(0, -1).reverse().find(teste);
  const funcao = (n, _s, pais) => {
    declarar(n, n.params.flatMap(nomesDe));
    if (n.id) declarar(n.type === "FunctionDeclaration" ? acima(pais, ehEscopo) : n, [n.id.name]);
  };
  ancestor(arvore, {
    ImportDeclaration(n) { declarar(arvore, n.specifiers.map((s) => s.local.name)); },
    VariableDeclaration(n, _s, pais) {
      const dono = acima(pais, n.kind === "var" ? (x) => ehFuncao(x) || x.type === "Program" : ehEscopo);
      declarar(dono, n.declarations.flatMap((d) => nomesDe(d.id)));
    },
    FunctionDeclaration: funcao, FunctionExpression: funcao, ArrowFunctionExpression: funcao,
    ClassDeclaration(n, _s, pais) { declarar(acima(pais, ehEscopo), [n.id.name]); },
    ClassExpression(n) { if (n.id) declarar(n, [n.id.name]); },
    CatchClause(n) { declarar(n, nomesDe(n.param)); },
  });
  const achadas = [];
  const conferir = (n, _s, pais) => {
    if (pais.some((p) => escopos.get(p)?.has(n.name)) || n.name in globalThis || NAVEGADOR.has(n.name)) return;
    // `typeof x` é o jeito certo de perguntar se x existe.
    if (pais.at(-2)?.type === "UnaryExpression" && pais.at(-2).operator === "typeof") return;
    achadas.push([n.name, n.loc.start.line]);
  };
  ancestor(arvore, { Identifier: conferir, VariablePattern: conferir });
  return achadas;
}

// O próprio verificador precisa acusar o erro que existe para pegar, e só ele.
const EXEMPLOS = [
  ["export function f() { return sw.titulos; }", ["sw"]],
  ["function f() { { const a = 1; } return a; }", ["a"]],
  ["x = 1;", ["x"]],
  ["const o = { get perms() { return 1; }, async b(q) { return `${q} ${`${q}`}`; } }; o.b();", []],
  ["const f = ({ a, b: [c] = [] }, ...d) => a + c + d.length; f({});", []],
  ["for (const i of []) i.x; try { g(); } catch (e) { e.x; } function g() {}", []],
];
for (const [fonte, esperado] of EXEMPLOS) {
  const obtido = soltas(fonte).map(([n]) => n);
  if (JSON.stringify(obtido) !== JSON.stringify(esperado)) {
    console.log(`O verificador está errado em: ${fonte}\n  esperado [${esperado}], obtido [${obtido}]`);
    process.exit(1);
  }
}

function arquivosJs(dir) {
  return readdirSync(dir).flatMap((nome) => {
    const caminho = join(dir, nome);
    if (statSync(caminho).isDirectory()) return arquivosJs(caminho);
    return nome.endsWith(".js") && !nome.endsWith(".min.js") ? [caminho] : [];
  });
}

const arquivos = [...arquivosJs(join(RAIZ, "frontend", "js")), join(RAIZ, "frontend", "sw.js")];
let problemas = 0;
for (const arquivo of arquivos) {
  for (const [nome, linha] of soltas(readFileSync(arquivo, "utf8"))) {
    console.log(`  FALHA  ${relative(RAIZ, arquivo)}:${linha}  '${nome}' é usado mas não foi declarado`);
    problemas++;
  }
}
console.log(problemas ? `\n  ${problemas} variável(is) não declarada(s) em ${arquivos.length} arquivo(s).`
  : `  ${arquivos.length} arquivo(s) verificados, nenhuma variável solta.`);
process.exit(problemas ? 1 : 0);
