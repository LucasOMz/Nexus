/**
 * Resumo cruzado e gráfico do montador de relatórios.
 *
 * O servidor devolve os números já escritos e o filtro de cada linha e coluna:
 * clicar em um número abre os registros dele.
 * @module views/relatorios_resumo
 */
import { el, icon, emptyState } from "../ui.js";
import { COR_SITUACAO } from "./relatorios_comum.js";
import { t } from "../idioma.js";

const CONTAS = [["soma", t("Soma")], ["media", t("Valor médio")], ["menor", t("Menor valor")], ["maior", t("Maior valor")]];
const TIPOS = { barras: t("Barras"), colunas: t("Colunas"), linha: t("Linha"), rosca: t("Rosca") };
const PREFERIDOS = ["departamento", "status", "categoria", "tipo", "planta"];

/** Um primeiro resumo que faça sentido para o assunto. */
export function resumoInicial(campos, agrupar) {
  const servem = campos.filter((c) => c.agrupavel && !c.so_filtro);
  const ordem = [agrupar, ...PREFERIDOS, ...servem.filter((c) => c.tipo === "opcao").map((c) => c.chave), ...servem.filter((c) => c.tipo !== "data").map((c) => c.chave), ...servem.map((c) => c.chave)]
    .filter((k, i, todos) => servem.some((c) => c.chave === k) && todos.indexOf(k) === i);
  if (!ordem.length) return null;
  const outra = campos.find((c) => c.chave !== ordem[0] && c.chave.startsWith("status") && c.agrupavel);
  return { linhas: { campo: ordem[0], por: "mes" }, colunas: outra ? { campo: outra.chave, por: "mes" } : null, calcular: "contar", campo: null,
    ordem: "nome", destacar: true, grafico: "barras" };
}

/**
 * As escolhas do resumo ou do gráfico.
 * @param {object} resumo é alterado aqui mesmo; `aoMudar` pede os números de novo
 */
export function controles(resumo, campos, plural, grafico, aoMudar) {
  const eixos = campos.filter((c) => c.agrupavel && !c.so_filtro)
    .flatMap((c) => (c.tipo === "data" ? [[`${c.chave}|mes`, t("{rotulo} (mês)", { rotulo: c.rotulo })], [`${c.chave}|ano`, `${c.rotulo} (ano)`]] : [[`${c.chave}|mes`, c.rotulo]]));
  const ler = (v) => { const [campo, por] = v.split("|"); return { campo, por }; };
  const escrever = (e) => (e ? `${e.campo}|${e.por}` : "");
  const selecao = (rotulo, filhos, valor, mudar) => {
    const s = el("select", { class: "field" }, ...filhos);
    s.value = valor;
    s.addEventListener("change", () => { mudar(s.value); aoMudar(); });
    return el("label", { class: "rm-escolher" }, el("span", {}, rotulo), s);
  };
  const opcoes = (lista) => lista.map(([v, rotulo]) => el("option", { value: v }, rotulo));
  const numeros = campos.filter((c) => c.tipo === "numero" && !c.so_filtro);
  const contas = [el("option", { value: "contar|" }, t("Quantidade de {plural}", { plural })), ...CONTAS.map(([op, nome]) => {
    const servem = numeros.filter((c) => op !== "soma" || c.somar);
    return servem.length ? el("optgroup", { label: nome }, ...servem.map((c) => el("option", { value: `${op}|${c.chave}` }, `${nome}: ${c.rotulo}`))) : null;
  }).filter(Boolean)];
  return el("div", { class: "rm-controles" },
    selecao(grafico ? t("Comparar por") : t("Linhas da tabela"), opcoes(eixos), escrever(resumo.linhas), (v) => {
      resumo.linhas = ler(v);
      if (escrever(resumo.colunas) === v) resumo.colunas = null;
    }),
    grafico ? null : selecao(t("Colunas"), opcoes([["", t("Nenhuma")], ...eixos.filter(([v]) => v !== escrever(resumo.linhas))]), escrever(resumo.colunas), (v) => { resumo.colunas = v ? ler(v) : null; }),
    selecao(t("Calcular"), contas, `${resumo.calcular}|${resumo.campo || ""}`, (v) => { const [op, campo] = v.split("|"); resumo.calcular = op; resumo.campo = campo || null; }),
    grafico ? null : selecao(t("Destacar"), opcoes([["1", t("Maiores valores")], ["", t("Nada")]]), resumo.destacar ? "1" : "", (v) => { resumo.destacar = !!v; }));
}

/** A tabela cruzada. `aoAbrir(condicoes, nome)` mostra os registros de um número. */
export function tabelaCruzada(r, resumo, aoMudar, aoAbrir) {
  const comColunas = r.colunas.length > 0;
  const valores = (comColunas ? r.linhas.flatMap((l) => l.celulas) : r.linhas.map((l) => l.total)).map((c) => Math.abs(c.n || 0));
  const maximo = Math.max(...valores, 0);
  const numero = (c, condicoes, nome, classe = "", cor = false) => {
    const forca = cor && resumo.destacar && c.n && maximo ? Math.round((Math.abs(c.n) / maximo) * 38) + 4 : 0;
    // "Outros" junta vários valores e não tem um filtro só.
    const abre = c.n !== null && condicoes.every(Boolean);
    return el("td", { class: `num ${classe}`, style: forca ? `--forca:${forca}%` : null },
      abre ? el("button", { type: "button", class: "rm-numero", title: t("Ver os registros de {nome}", { nome }), onclick: () => aoAbrir(condicoes, nome) }, c.t) : c.t);
  };
  const ordenar = (ordem, texto, classe) => el("th", { class: classe, "aria-sort": resumo.ordem === "nome" ? (classe ? null : "ascending") : classe ? (resumo.ordem === "maior" ? "descending" : "ascending") : null },
    el("button", { type: "button", class: "rm-th", title: t("Clique para ordenar"), onclick: () => { resumo.ordem = ordem; aoMudar(); } }, texto,
      classe && resumo.ordem !== "nome" ? el("span", { class: "rm-ic", html: icon(resumo.ordem === "maior" ? "down" : "up", 13) }) : null));
  return el("div", { class: "table-wrap rm-tabela-caixa rm-cruzada-caixa" }, el("table", { class: "data ativos-tabela rl-tabela rm-tabela rm-cruzada" },
    el("thead", {}, el("tr", {}, ordenar("nome", r.rotulo, ""), ...r.colunas.map((c) => el("th", { class: "num" }, c.nome)),
      ordenar(resumo.ordem === "maior" ? "menor" : "maior", comColunas ? t("Total") : r.medida, "num"))),
    el("tbody", {}, ...r.linhas.map((l) => el("tr", {}, el("td", { class: "forte", title: l.nome }, l.nome),
      ...l.celulas.map((c, i) => numero(c, [l.filtro, r.colunas[i].filtro], `${l.nome} · ${r.colunas[i].nome}`, "rm-celula", true)),
      numero(l.total, [l.filtro], l.nome, comColunas ? "forte" : "rm-celula", !comColunas)))),
    el("tfoot", {}, el("tr", { class: "rm-total" }, el("td", {}, t("Total")), ...r.colunas.map((c) => numero(c.total, [c.filtro], c.nome)), el("td", { class: "num" }, r.total_geral.t)))));
}

// --- Gráficos -----------------------------------------------------------------

const cor = (g, p) => (g.situacao && COR_SITUACAO[p.nome_pt ?? p.nome]) || null;

/** Do menor ao maior valor, sempre com o zero dentro. */
function escala(pontos) {
  const menor = Math.min(0, ...pontos.map((p) => p.valor));
  const maior = Math.max(0, ...pontos.map((p) => p.valor));
  const faixa = maior - menor || 1;
  return { zero: (-menor / faixa) * 100, parte: (v) => (Math.abs(v) / faixa) * 100, altura: (v) => ((v - menor) / faixa) * 100 };
}

/** Cada ponto vira botão quando dá para abrir os registros dele. */
function clicavel(p, classe, aoAbrir, ...filhos) {
  const dica = `${p.nome}: ${p.texto}`;
  return p.filtro ? el("button", { type: "button", class: classe, title: t("{dica}. Clique para ver os registros.", { dica }), onclick: () => aoAbrir([p.filtro], p.nome) }, ...filhos)
    : el("div", { class: classe, title: dica }, ...filhos);
}

function barras(g, aoAbrir) {
  const e = escala(g.pontos);
  return el("div", { class: "rm-barras" }, ...g.pontos.map((p) => clicavel(p, "rm-barra-linha", aoAbrir, el("span", { class: "rm-barra-nome" }, p.nome),
    el("span", { class: "rm-trilho" }, el("i", { class: p.valor < 0 ? "negativa" : null, style: `left:${p.valor < 0 ? e.zero - e.parte(p.valor) : e.zero}%;width:${e.parte(p.valor)}%;${cor(g, p) ? `background:${cor(g, p)}` : ""}` }),
      el("b", { style: `left:${e.zero + (p.valor > 0 ? e.parte(p.valor) : 0)}%` }, p.texto)))));
}

/** "Setembro de 2026" ou "September 2026" vira "set/2026" para caber embaixo do gráfico. */
const mesCurto = (nome) => nome.replace(/^(\p{L}{3})\p{L}*(?: de)? (\d+)$/u, (_, mes, ano) => `${mes.toLowerCase()}/${ano}`);

/** Com muitos nomes, mostra um sim e outros não; o último sempre aparece. */
const pular = (pontos, cabem) => Math.max(1, Math.ceil(pontos.length / cabem));

function colunas(g, aoAbrir) {
  const e = escala(g.pontos);
  const maior = Math.max(...g.pontos.map((p) => p.texto.length));
  return el("div", { class: "rm-rolar" }, el("div", { class: "rm-col-area", style: `min-width:${g.pontos.length * Math.max(44, maior * 7.4 + 8)}px` },
    ...g.pontos.map((p) => clicavel(p, "rm-col", aoAbrir, el("span", { class: "rm-col-pista" },
      el("i", { class: p.valor < 0 ? "negativa" : null, style: `bottom:${p.valor < 0 ? e.zero - e.parte(p.valor) : e.zero}%;height:${e.parte(p.valor)}%;${cor(g, p) ? `background:${cor(g, p)}` : ""}` }),
      el("b", { style: `bottom:${e.zero + (p.valor > 0 ? e.parte(p.valor) : 0)}%` }, p.texto)), el("span", { class: "rm-col-nome" }, p.nome)))));
}

function linha(g, aoAbrir) {
  const e = escala(g.pontos);
  const x = (i) => ((i + .5) / g.pontos.length) * 100;
  const traco = g.pontos.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(2)} ${(100 - e.altura(p.valor)).toFixed(2)}`).join("");
  const maior = g.pontos.reduce((m, p, i) => (p.valor > g.pontos[m].valor ? i : m), 0);
  const salto = pular(g.pontos, 9);
  const ultimo = g.pontos.length - 1;
  return el("div", { class: "rm-rolar" }, el("div", { class: "rm-linha-area" },
    el("div", { class: "rm-linha-tela" },
      el("span", { html: `<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><path class="grade" d="M0 0H100M0 50H100M0 100H100"/><path class="traco" d="${traco}"/></svg>` }),
      ...g.pontos.map((p, i) => {
        const ponto = clicavel(p, `rm-ponto-linha${i === maior || i === ultimo ? " com-valor" : ""}`, aoAbrir, el("i", { style: `bottom:${e.altura(p.valor)}%` }),
          el("b", { style: `bottom:${e.altura(p.valor)}%` }, p.texto, el("small", {}, p.nome)));
        ponto.style.width = `${100 / g.pontos.length}%`;
        return ponto;
      })),
    el("div", { class: "rm-linha-nomes" }, ...g.pontos.map((p, i) => el("span", {}, (ultimo - i) % salto === 0 ? el("em", {}, mesCurto(p.nome)) : null)))));
}

function rosca(g, aoAbrir) {
  const soma = g.fatias.reduce((s, p) => s + p.valor, 0) || 1;
  const volta = 2 * Math.PI * 40;
  let antes = 0;
  const cores = g.fatias.map((p, i) => cor(g, p) || ((p.nome_pt ?? p.nome) === "Outros" ? "var(--rm-outros)" : `var(--rm-serie-${i + 1})`));
  const arcos = g.fatias.map((p, i) => {
    const parte = (p.valor / soma) * volta;
    // Um fio do fundo separa as fatias vizinhas.
    const arco = `<circle cx="50" cy="50" r="40" stroke="${cores[i]}" stroke-dasharray="${Math.max(parte - (g.fatias.length > 1 ? .9 : 0), .4).toFixed(2)} ${volta.toFixed(2)}" stroke-dashoffset="${(-antes).toFixed(2)}"/>`;
    antes += parte;
    return arco;
  }).join("");
  return el("div", { class: "rm-rosca" },
    el("div", { class: "rm-rosca-anel" }, el("span", { html: `<svg viewBox="0 0 100 100" aria-hidden="true"><g transform="rotate(-90 50 50)" fill="none" stroke-width="14">${arcos}</g></svg>` }),
      el("b", { class: g.total.length > 9 ? "comprido" : null }, g.total)),
    el("div", { class: "rm-legenda" }, ...g.fatias.map((p, i) => clicavel(p, "rm-legenda-item", aoAbrir, el("i", { style: `background:${cores[i]}` }), el("span", {}, p.nome),
      el("b", {}, p.texto), el("small", {}, `${Math.round((p.valor / soma) * 100)}%`)))));
}

/** O gráfico com a escolha do tipo. Trocar o tipo não consulta de novo. */
export function desenharGrafico(g, resumo, aoTrocar, aoAbrir) {
  const corpo = el("div", {});
  const botoes = Object.entries(TIPOS).filter(([tipo]) => g.tipos.includes(tipo)).map(([tipo, nome]) => el("button", { type: "button", "data-tipo": tipo, onclick: () => {
    resumo.grafico = g.tipo = tipo;
    desenhar();
    aoTrocar();
  } }, nome));
  const desenhar = () => {
    botoes.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.tipo === g.tipo)));
    corpo.replaceChildren(g.pontos.length ? { barras, colunas, linha, rosca }[g.tipo](g, aoAbrir) : emptyState("graficos", t("Nada para mostrar"), t("Nenhum registro tem os campos deste gráfico preenchidos.")));
  };
  desenhar();
  return el("div", { class: "rm-grafico" },
    el("div", { class: "rm-grafico-topo" }, el("h2", {}, g.titulo), el("div", { class: "rm-seg rm-abas", role: "group", "aria-label": t("Tipo de gráfico") }, ...botoes)),
    corpo, g.nota ? el("p", { class: "muted rm-nota" }, g.nota) : null);
}
