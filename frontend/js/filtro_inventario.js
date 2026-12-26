/**
 * Os botões "Todos · Computadores · Impressoras · Smartphones" das telas que
 * mostram todos os inventários juntos.
 *
 * Dentro de um inventário (ou para quem só tem um) não há o que escolher, e
 * a função devolve `null`.
 *
 * @module filtro_inventario
 */
import { ctx } from "./context.js";
import { ICONE_INVENTARIO, ROTULO_INVENTARIO, state } from "./state.js";
import { t } from "./idioma.js";
import { dialog, el, icon } from "./ui.js";

export function filtroInventario(aoMudar = () => ctx.rerender()) {
  const permitidos = state.inventariosPermitidos();
  if (!state.geral || permitidos.length < 2) return null;
  return el("div", { class: "inv-filtro", role: "group", "aria-label": t("Inventário") },
    ...[null, ...permitidos].map((dominio) => el("button", { type: "button", class: "inv-filtro-item",
      "aria-pressed": String(state.filtroGeral === dominio),
      html: (dominio ? icon(ICONE_INVENTARIO[dominio], 17) : "") + `<span>${dominio ? ROTULO_INVENTARIO[dominio] : t("Todos")}</span>`,
      onclick: () => { if (state.filtroGeral !== dominio) { state.filtroGeral = dominio; aoMudar(); } } })));
}

/**
 * Antes de cadastrar um equipamento fora dos inventários (Leitura): de qual
 * inventário ele é? Dentro de um, ou com `dominio` já sabido, não pergunta.
 * @returns {Promise<boolean>} se há um inventário escolhido
 */
export async function escolherInventario(dominio = null) {
  const permitidos = state.inventariosPermitidos();
  if (!state.geral) return true;
  let escolhido = permitidos.includes(dominio) ? dominio : permitidos.length === 1 ? permitidos[0] : null;
  if (!escolhido) {
    escolhido = await new Promise((resolver) => {
      const janela = dialog({ title: t("O que você vai cadastrar?"),
        body: el("div", { class: "inv-escolha" }, ...permitidos.map((d) => el("button", { type: "button", class: "btn outline",
          html: icon(ICONE_INVENTARIO[d], 20) + `<span>${state.itensDe(d).novo}</span>`, onclick: () => { resolver(d); janela.close(); } }))),
        actions: [{ label: t("Cancelar"), variant: "text" }] });
      janela.dlg.addEventListener("close", () => resolver(null));
    });
  }
  if (escolhido) state.setDominio(escolhido);
  return Boolean(escolhido);
}

/** A etiqueta que diz de qual inventário é um item de uma lista geral. */
export function etiquetaInventario(dominio) {
  return el("span", { class: `inv-tag ${dominio || ""}` }, dominio ? ROTULO_INVENTARIO[dominio] : t("Todos os inventários"));
}
