/**
 * As peças da tela inicial que aparecem em mais de um lugar: na visão padrão,
 * no resumo de cada inventário e nos blocos da tela personalizada.
 *
 * @module pecas_inicio
 */
import { ctx } from "./context.js";
import { etiquetaInventario } from "./filtro_inventario.js";
import { LOCALE, LOCALE_NUMEROS, t, tServidor } from "./idioma.js";
import { ehDeInventario } from "./niveis.js";
import { ICONE_INVENTARIO, ROTULO_INVENTARIO, state } from "./state.js";
import { el, icon } from "./ui.js";

export const numero = new Intl.NumberFormat(LOCALE_NUMEROS);
const moeda = new Intl.NumberFormat(LOCALE_NUMEROS, { style: "currency", currency: "BRL", maximumFractionDigits: 0 });
const ICONE_ATENCAO = { devolucao: "historico", transferencia: "transferir", garantia: "shield", manutencao: "manutencoes",
  consumivel: "produtos", conferencia: "contagens", linha: "chip", impressora: "print", desligamento: "porta" };
const ICONE_ATIVIDADE = { create: "add", status: "refresh", atribuir: "user", emprestimo: "loan", devolucao: "loan",
  transferir: "transferir", anexo: "arquivo", corrigir_local: "mapPin", certificado_descarte: "certificado" };

export function haQuanto(iso) {
  if (!iso) return "";
  const min = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));
  if (min < 1) return t("agora");
  if (min < 60) return t("há {n} min", { n: min });
  const h = Math.round(min / 60);
  if (h < 24) return t("há {n} h", { n: h });
  const d = Math.round(h / 24);
  return d === 1 ? t("ontem") : t("há {n} dias", { n: d });
}

/** Leva ao que o item pede, no inventário dele. */
export function resolver(item) {
  const { destino, dominio, filtro } = item;
  if (filtro?.status) sessionStorage.setItem("filtro_status", filtro.status);
  if (filtro?.garantia) sessionStorage.setItem("filtro_garantia", filtro.garantia);
  if (!state.geral) return ctx.navigate(destino);
  const [modulo] = destino.split("?");
  if (ehDeInventario(modulo)) return ctx.abrirNoInventario(dominio || state.dominio, destino);
  state.filtroGeral = dominio || null;
  return ctx.navigate(destino);
}

/** `solto`: só as linhas, para quem já tem moldura e título (os blocos). */
export function painelAtencao(dados, solto = false) {
  const itens = dados.atencao || [];
  const linhas = itens.map(i => el("div", { class: `ini-atencao-linha ${i.tom}` },
    el("span", { class: "ini-atencao-ic", html: icon(ICONE_ATENCAO[i.tipo] || "alerta", 19) }),
    el("div", { class: "ini-atencao-txt" }, el("b", {}, tServidor(i.titulo), state.geral ? etiquetaInventario(i.dominio) : null), i.detalhe ? el("span", {}, tServidor(i.detalhe)) : null),
    el("strong", { class: "ini-atencao-qtd" }, numero.format(i.quantidade)),
    el("button", { type: "button", class: "btn outline ini-atencao-btn",
      onclick: () => resolver(i) }, tServidor(i.acao))));
  const ok = dados.em_ordem || [];
  const rodape = ok.length ? el("p", { class: "ini-atencao-ok" }, el("span", { html: icon("check", 16) }),
    ok.map(tServidor).join(" · ").replace(/^./, c => c.toUpperCase())) : null;
  if (solto && linhas.length) return el("div", { class: "ini-atencao-lista" }, ...linhas);
  if (solto) return el("p", { class: "ini-vazio" }, el("span", { html: icon("check", 20) }), t("Tudo em dia. Nada pede ação agora."));
  return el("section", { class: "card ini-atencao" },
    el("div", { class: "ini-titulo" }, el("h2", { class: "section-title" }, t("Precisa da sua atenção")),
      state.podeModulo("avisos") ? el("button", { type: "button", class: "btn text", onclick: () => ctx.navigate("avisos") }, t("Ver todas")) : null),
    linhas.length ? el("div", { class: "ini-atencao-lista" }, ...linhas)
      : el("p", { class: "ini-vazio" }, el("span", { html: icon("check", 20) }), t("Tudo em dia. Nada pede ação agora.")),
    linhas.length ? rodape : null);
}

export function painelAtividade(dados, solto = false) {
  const lista = dados.atividade || [];
  return el("section", { class: solto ? "ini-atividade" : "card ini-atividade" },
    solto ? null :
    el("div", { class: "ini-titulo" }, el("h2", { class: "section-title" }, t("Atividade recente")),
      dados.pode_auditoria ? el("button", { type: "button", class: "btn text", onclick: () => { location.hash = "#/auditoria"; } }, t("Auditoria")) : null),
    lista.length ? el("ul", {}, ...lista.map(a => el("li", {},
      el("button", { type: "button", class: "ini-atividade-item", onclick: () => { location.hash = `#/ativos?id=${a.ativo_id}`; } },
        el("span", { class: "ini-atividade-ic", html: icon(ICONE_ATIVIDADE[a.acao] || "edit", 17) }),
        el("span", { class: "ini-atividade-txt" }, el("span", {}, el("b", {}, tServidor(a.quem)), ` ${tServidor(a.frase)}`),
          a.detalhe ? el("small", {}, a.detalhe) : null),
        el("time", { datetime: a.quando, title: a.quando ? new Date(a.quando).toLocaleString(LOCALE) : "" }, haQuanto(a.quando))))))
      : el("p", { class: "muted" }, t("Nenhuma alteração recente.")));
}

/** `dados` ausente: o cartão já abre o inventário enquanto os números não chegam. */
export function cartaoInventario(dominio, dados = null) {
  const numeros = dados ? dados.numeros.map(n => el("span", {}, el("strong", {}, numero.format(n.valor)), tServidor(n.rotulo)))
    : [1, 2].map(() => el("span", { class: "inv-card-espera" }, el("strong", {}, "\u00a0"), "\u00a0"));
  const alerta = dados?.alerta;
  return el("button", { type: "button", class: "card inv-card", "aria-busy": dados ? null : "true", onclick: () => ctx.abrirNoInventario(dominio) },
    el("span", { class: "inv-card-nome" }, el("span", { class: `inv-icone ${dominio}`, html: icon(ICONE_INVENTARIO[dominio], 21) }),
      ROTULO_INVENTARIO[dominio], el("span", { class: "inv-card-seta", html: icon("setaDir", 19) })),
    numeros.length ? el("span", { class: "inv-card-numeros" }, ...numeros) : null,
    dados && !numeros.length && !alerta ? null
      : el("span", { class: "inv-card-alerta" + (alerta ? ` ${alerta.tom}` : dados ? " ok" : "") },
        alerta ? `${tServidor(alerta.titulo)}: ${numero.format(alerta.quantidade)}` : dados ? t("Tudo em dia") : "\u00a0"));
}

export function painelGestao(linhas, solto = false) {
  if (!linhas.length && !solto) return null;
  const abrir = (destino) => (ehDeInventario(destino) ? ctx.abrirNoInventario("smartphone", destino) : ctx.navigate(destino));
  return el("section", { class: solto ? "ini-gestao" : "card ini-gestao" },
    solto ? null : el("div", { class: "ini-titulo" }, el("h2", { class: "section-title" }, t("Gestão")),
      state.podeModulo("relatorios") ? el("button", { type: "button", class: "btn text", onclick: () => ctx.navigate("relatorios") }, t("Relatórios")) : null),
    ...linhas.map(l => el("button", { type: "button", class: "ini-gestao-linha", onclick: () => abrir(l.destino) },
      el("span", {}, tServidor(l.rotulo)), el("strong", {}, (l.tipo === "moeda" ? moeda : numero).format(l.valor)))));
}
