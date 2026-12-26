/**
 * Os blocos livres da tela inicial: o que a pessoa escreve (recado, lista,
 * título, contagem regressiva) ou junta (botões e vários números).
 *
 * @module blocos_livres
 */
import { api } from "./api.js";
import { numeroPequeno, nomeMontado } from "./bloco_montado.js";
import { ctx } from "./context.js";
import { LOCALE, plural, t } from "./idioma.js";
import { esperando, inteiro, recado } from "./pecas_bloco.js";
import { state } from "./state.js";
import { el, icon, mostrarErro } from "./ui.js";

const CONFIGURAR = t("Toque em Personalizar e depois na engrenagem para preencher este bloco.");
export const ENDERECO = /^https?:\/\/[^\s/]\S*$/;

export const desenharRecado = (d, o) => (o.texto ? el("p", { class: "pz-escrito" }, o.texto) : recado(CONFIGURAR));

export const desenharTitulo = (d, o) => el("div", { class: "pz-titulo" }, el("h2", {}, o.nome), o.texto ? el("p", {}, o.texto) : null);

export function desenharContagem(d, o) {
  if (!o.ate) return recado(CONFIGURAR);
  const [ano, mes, dia] = o.ate.split("-").map(Number), hoje = new Date();
  const faltam = Math.round((Date.UTC(ano, mes - 1, dia) - Date.UTC(hoje.getFullYear(), hoje.getMonth(), hoje.getDate())) / 86400000);
  const data = new Date(ano, mes - 1, dia).toLocaleDateString(LOCALE, { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  const [grande, texto] = faltam ? [inteiro.format(Math.abs(faltam)), faltam > 0 ? plural(faltam, "dia restante", "dias restantes") : plural(-faltam, "dia atrás", "dias atrás")] : [t("Hoje"), ""];
  return el("div", { class: "pz-num" + (faltam >= 0 && faltam <= 7 ? " aviso" : "") }, el("strong", {}, grande), el("span", {}, [texto, data].filter(Boolean).join(" · ")));
}

export function desenharBotoes(d, o) {
  const botoes = (o.botoes || []).filter(b => (b.tela ? ctx.modulos[b.tela] && state.podeModulo(b.tela) : ENDERECO.test(b.url || "")));
  if (!botoes.length) return recado(CONFIGURAR);
  return el("div", { class: "pz-atalhos" }, ...botoes.map(b => (b.tela
    ? el("button", { type: "button", onclick: () => ctx.abrirModulo(b.tela) }, el("span", { html: icon(ctx.modulos[b.tela].icone, 22) }), b.nome || ctx.modulos[b.tela].rotulo)
    : el("a", { href: b.url, target: "_blank", rel: "noopener noreferrer", title: b.url }, el("span", { html: icon("abrir", 22) }), b.nome || new URL(b.url).hostname))));
}

export const nomeDoNumero = (n) => n.nome || nomeMontado(n.montagem, "numero");

export function desenharNumeros(d, o) {
  if (!o.numeros?.length) return recado(CONFIGURAR);
  if (d.numeros?.length !== o.numeros.length) return esperando();
  return el("div", { class: "pz-resumo pz-numeros" }, ...o.numeros.map((n, i) => {
    const no = numeroPequeno(d.numeros[i], { montagem: n.montagem, inventario: n.inventario, nome: nomeDoNumero(n), filtro: o.filtro });
    const foraDoFiltro = Object.keys(o.filtro || {}).some(f => !d.numeros[i].aceita?.includes(f));
    if (foraDoFiltro && !d.numeros[i].sem_acesso) no.append(el("small", { class: "pz-sem-filtro" }, t("sem filtro")));
    return no;
  }));
}

/** Marcar, escrever e apagar já gravam na conta; se não der, a lista volta como estava. */
export function desenharLista(d, o) {
  let itens = o.itens || [];
  let gravando = Promise.resolve();
  const raiz = el("div", { class: "pz-afazeres" });
  const gravar = (novos) => {
    const antes = itens;
    itens = novos;
    desenhar();
    gravando = gravando.then(async () => {
      try { await api.request("PUT", `/inicio/tela/lista/${o.id}`, { body: novos, enfileirar: false }); o.aoMudarLista?.(novos); }
      catch (e) { if (itens === novos) { itens = antes; desenhar(); } mostrarErro(e, t("guardar a sua lista")); }
    });
  };
  function desenhar() {
    const novo = el("input", { type: "text", maxlength: 200, placeholder: t("Escrever outro item"), "aria-label": t("Escrever outro item") });
    const escrevia = raiz.contains(document.activeElement) && document.activeElement.type === "text";
    const feitos = itens.filter(i => i.feito).length;
    raiz.replaceChildren(
      itens.length ? el("ul", {}, ...itens.map(i => el("li", { class: i.feito ? "feito" : "" },
        el("label", {}, el("input", { type: "checkbox", checked: i.feito, onchange: () => gravar(itens.map(x => (x === i ? { ...i, feito: !i.feito } : x))) }), el("span", {}, i.texto)),
        el("button", { type: "button", class: "pz-controle", title: t("Apagar"), "aria-label": `${t("Apagar")}: ${i.texto}`, onclick: () => gravar(itens.filter(x => x !== i)), html: icon("close", 15) })))) : "",
      itens.length < 60 ? el("form", { onsubmit: (e) => { e.preventDefault(); const texto = novo.value.trim(); if (texto) gravar([...itens, { texto, feito: false }]); } },
        novo, el("button", { type: "submit", class: "pz-controle", title: t("Adicionar"), "aria-label": t("Adicionar"), html: icon("add", 18) })) : "",
      feitos ? el("button", { type: "button", class: "btn text small", onclick: () => gravar(itens.filter(i => !i.feito)) }, plural(feitos, "Apagar {n} feito", "Apagar {n} feitos")) : "");
    if (escrevia) novo.focus();
  }
  desenhar();
  return raiz;
}
