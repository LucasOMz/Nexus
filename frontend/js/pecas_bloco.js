/**
 * As peças com que os blocos da tela inicial se desenham: número, lista,
 * barras, rosca, linha… Servem aos blocos prontos e aos montados pela pessoa.
 *
 * @module pecas_bloco
 */
import { LOCALE, LOCALE_NUMEROS, t } from "./idioma.js";
import { state } from "./state.js";
import { el, fmtDate } from "./ui.js";

export const inteiro = new Intl.NumberFormat(LOCALE_NUMEROS);

export const recado = (texto) => el("p", { class: "pz-recado" }, texto);

export function numero(valor, sub, tom = "") {
  return el("div", { class: "pz-num" }, el("strong", { class: valor.length > 8 ? "longo" : "" }, valor), sub ? el("span", { class: tom }, sub) : null);
}

/** Abre a ficha do equipamento; `null` quando a conta não chega nela. */
export const ficha = (i) => (i.ativo_id && state.podeModulo("ativos")
  ? () => { location.hash = `#/ativos?busca=${encodeURIComponent(i.codigo || "")}&destaque=${i.ativo_id}&inventario=${i.dominio}`; } : null);
export const nomeQueAbre = (texto, abrir, detalhe) => (abrir
  ? el("button", { type: "button", class: "pz-imp-nome", onclick: abrir }, el("b", {}, texto), detalhe ? el("small", {}, detalhe) : null)
  : el("span", {}, el("b", {}, texto), detalhe ? el("small", {}, detalhe) : null));

/** Números com nome embaixo: `[rótulo, valor, tom]`. */
export const quadro = (itens) => el("div", { class: "pz-resumo" }, ...itens.map(([rotulo, valor, tom]) => el("div", {}, el("strong", { class: tom || "" }, valor), el("span", {}, rotulo))));
export const esperando = () => el("div", { class: "pz-espera", "aria-busy": "true" }, el("span", { class: "skeleton" }), el("span", { class: "skeleton" }));
export const dia = (iso) => (iso ? fmtDate(`${iso.slice(0, 10)}T12:00`) : null);

/** Linhas de texto: `[texto, valor, tom, detalhe, abrir, botoes]`. */
export function lista(linhas, vazio) {
  if (!linhas.length) return recado(vazio);
  return el("ul", { class: "pz-lista" }, ...linhas.map(([texto, valor, tom, detalhe, abrir, botoes]) =>
    el("li", {}, abrir ? nomeQueAbre(texto, abrir, detalhe) : el("span", {}, texto, detalhe ? el("small", {}, detalhe) : null), el("b", { class: tom || "" }, valor), botoes)));
}

export function barras(itens, vazio) {
  if (!itens.length) return recado(vazio);
  const maximo = Math.max(1, ...itens.map(i => i.maximo ?? i.valor));
  return el("ul", { class: "pz-barras" }, ...itens.map(i => el("li", { title: `${i.nome}: ${i.dica || i.texto}` },
    i.abrir ? el("button", { type: "button", class: "pz-imp-nome", onclick: i.abrir }, i.nome) : el("span", {}, i.nome),
    el("span", { class: "pz-trilho" + (i.maximo ? " cheio" : ""), "aria-hidden": "true" },
      i.valor ? el("i", { class: i.classe || "", style: `width:${Math.min(100, 100 * i.valor / (i.maximo || maximo))}%` }) : null),
    el("b", { class: i.tom || "" }, i.texto))));
}

const SVG = "http://www.w3.org/2000/svg";
export function svg(tag, atributos, ...filhos) {
  const no = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(atributos)) no.setAttribute(k, v);
  no.append(...filhos.filter(Boolean));
  return no;
}
export const dica = (texto) => svg("title", {}, texto);

export function rosca(itens, centro, legendaCentro) {
  const total = itens.reduce((s, i) => s + i.valor, 0);
  if (!total) return recado(t("Nada para mostrar ainda."));
  const R = 44;
  const volta = 2 * Math.PI * R;
  // O vão entre as fatias só existe quando há mais de uma.
  const vao = itens.filter(i => i.valor).length > 1 ? 2.5 : 0;
  let inicio = 0;
  const arcos = itens.filter(i => i.valor).map(i => {
    const tamanho = i.valor / total * volta;
    const arco = svg("circle", { r: R, cx: 60, cy: 60, class: i.classe, "stroke-dasharray": `${Math.max(tamanho - vao, 1)} ${volta}`,
      "stroke-dashoffset": -inicio, transform: "rotate(-90 60 60)" }, dica(`${i.nome}: ${i.texto} (${Math.round(100 * i.valor / total)}%)`));
    inicio += tamanho;
    return arco;
  });
  return el("div", { class: "pz-rosca" },
    svg("svg", { viewBox: "0 0 120 120", role: "img", "aria-label": itens.map(i => `${i.nome}: ${i.texto}`).join(", ") }, ...arcos,
      svg("text", { x: 60, y: 63, class: "pz-rosca-n" + (centro.length > 5 ? " longo" : "") }, centro), svg("text", { x: 60, y: 77, class: "pz-rosca-s" }, legendaCentro)),
    el("ul", {}, ...itens.map(i => el("li", {}, el("i", { class: i.classe }), i.abrir ? el("button", { type: "button", class: "pz-imp-nome", onclick: i.abrir }, i.nome) : el("span", {}, i.nome), el("b", {}, i.texto)))));
}

export const mesCurto = (mes) => new Date(`${mes}-15T12:00`).toLocaleDateString(LOCALE, { month: "short" }).replace(".", "");

/**
 * `pontos`: `{ rotulo, valor, texto, abrir }`. `largura`: colunas do bloco; o
 * desenho acompanha, para a letra não crescer junto. `meta`: linha tracejada.
 * `altura`: linhas do bloco, para o desenho ocupar o bloco alto.
 */
export function linha(pontos, largura, meta = null, altura = 3) {
  const L = matchMedia("(max-width: 768px)").matches ? 420 : Math.max(420, largura * 95), A = Math.max(150, altura * 70 - 70), topo = 24, base = A - 24;
  const valores = pontos.map(p => p.valor || 0);
  const maximo = Math.max(...valores, meta || 0, 0) || 1;
  const x = (i) => 26 + i * (L - 52) / Math.max(1, pontos.length - 1);
  const y = (n) => base - Math.max(0, n) / maximo * (base - topo);
  // Mês sem leitura interrompe a linha: não é mês com zero.
  const trechos = [];
  let atual = null;
  pontos.forEach((p, i) => {
    if (p.valor == null) { atual = null; return; }
    if (!atual) trechos.push(atual = []);
    atual.push(`${x(i)},${y(p.valor)}`);
  });
  const maior = pontos.findIndex(p => p.valor != null && p.valor === Math.max(...valores));
  const ultimo = pontos.findLastIndex(p => p.valor != null);
  // Com muitos meses, um rótulo sim e outro não.
  const pulo = Math.ceil(pontos.length / (L / 38));
  return el("div", { class: "pz-linha" }, svg("svg", { viewBox: `0 0 ${L} ${A}`, role: "img", "aria-label": pontos.map(p => `${p.rotulo}: ${p.valor == null ? "—" : p.texto}`).join(", ") },
    svg("line", { x1: 14, x2: L - 14, y1: base, y2: base, class: "pz-eixo" }),
    meta ? svg("line", { x1: 14, x2: L - 14, y1: y(meta), y2: y(meta), class: "pz-meta" }) : null,
    ...trechos.map(p => svg("polyline", { points: p.join(" ") })),
    ...pontos.flatMap((p, i) => {
      const alvo = svg("rect", { x: x(i) - 20, y: 0, width: 40, height: A, class: "pz-alvo" + (p.abrir ? " pz-abre" : "") }, dica(`${p.rotulo}: ${p.dica || p.texto}`));
      if (p.abrir) alvo.addEventListener("click", p.abrir);
      const ancora = i === 0 ? "start" : i === pontos.length - 1 ? "end" : "middle";
      return [p.valor == null ? null : svg("circle", { cx: x(i), cy: y(p.valor), r: 4 }),
        p.valor != null && (i === ultimo || i === maior) ? svg("text", { x: x(i) + (i === 0 ? -8 : i === pontos.length - 1 ? 8 : 0), y: y(p.valor) - 10, class: "forte", style: `text-anchor:${ancora}` }, p.texto) : null,
        i % pulo ? null : svg("text", { x: x(i), y: A - 6 }, p.rotulo), alvo];
    })));
}
