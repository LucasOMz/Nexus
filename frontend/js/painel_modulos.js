/**
 * Painel t("Todos os módulos"), aberto pela barra lateral no computador.
 *
 * A barra mostra só os atalhos. Este painel mostra o resto, separado por
 * assunto, e a estrela fixa ou solta um módulo sem sair daqui.
 *
 * @module painel_modulos
 */
import { el, icon } from "./ui.js";
import { t } from "./idioma.js";
import { ehDeInventario, GRUPOS_GERAIS, inventariosDoModulo } from "./niveis.js";
import { ROTULO_INVENTARIO } from "./state.js";

/** Separa os módulos por assunto. Um módulo novo, sem grupo, cai em t("Outros"). */
export function agrupar(permitidos) {
  const grupos = [[t("Inventários"), permitidos.filter(ehDeInventario)], ...GRUPOS_GERAIS];
  const agrupados = new Set(grupos.flatMap(([, chaves]) => chaves));
  return [...grupos, [t("Outros"), permitidos.filter(chave => !agrupados.has(chave))]]
    .map(([nome, chaves]) => [nome, chaves.filter(chave => permitidos.includes(chave))])
    .filter(([, chaves]) => chaves.length);
}

/** Em quais inventários o módulo existe. */
function onde(chave) {
  if (!ehDeInventario(chave)) return null;
  const lista = inventariosDoModulo(chave);
  return lista.length === 1 ? t("só {inventario}", { inventario: ROTULO_INVENTARIO[lista[0]] }) : t("em todos os inventários");
}

/**
 * @param {object} opcoes
 * @param {object} opcoes.modulos catálogo com rótulo e ícone
 * @param {string[]} opcoes.permitidos módulos que a conta pode abrir
 * @param {string} opcoes.atual tela aberta
 * @param {() => string[]} opcoes.atalhos atalhos fixados neste momento
 * @param {(chave: string) => void} opcoes.aoAbrir
 * @param {(chave: string) => Promise<void>} opcoes.aoFixar
 */
export function abrirPainelModulos({ modulos, permitidos, atual, atalhos, aoAbrir, aoFixar }) {
  const painel = el("dialog", { class: "barra-painel", "aria-labelledby": "barra-painel-titulo" });
  const grupos = el("div", { class: "barra-grupos" });
  const telaPequena = matchMedia("(max-width: 768px)");
  const fechar = () => painel.close();

  function linha(chave, fixados) {
    const { rotulo, completo = rotulo, icone } = modulos[chave];
    const lugar = onde(chave);
    const fixado = fixados.includes(chave);
    return el("div", { class: "barra-modulo" + (chave === atual ? " atual" : "") },
      el("button", { type: "button", class: "barra-modulo-abrir", "aria-current": chave === atual ? "page" : null,
        onclick: () => { fechar(); aoAbrir(chave); } },
      el("span", { html: icon(icone, 20) }), el("span", {}, completo, lugar ? el("small", {}, lugar) : null)),
      // A Administração tem lugar fixo no rodapé da barra; os módulos dos
      // inventários ficam no menu de cada um.
      chave === "admin" || lugar ? null : el("button", { type: "button", class: "barra-estrela" + (fixado ? " marcado" : ""),
        "data-fixar": chave, "aria-pressed": String(fixado), "aria-label": t("Fixar {modulo} na barra lateral", { modulo: rotulo }),
        title: fixado ? t("Remover da barra lateral") : t("Fixar na barra lateral"), html: icon("star", 17),
        onclick: () => fixar(chave) }));
  }

  function pintar() {
    const fixados = atalhos();
    grupos.replaceChildren(...agrupar(permitidos).map(([nome, chaves]) => el("section", {},
      el("h3", {}, nome), ...chaves.map(chave => linha(chave, fixados)))));
  }

  async function fixar(chave) {
    if (grupos.inert) return;
    grupos.inert = true;
    await aoFixar(chave);
    grupos.inert = false;
    pintar();
    grupos.querySelector(`[data-fixar="${chave}"]`)?.focus();
  }

  painel.addEventListener("click", ev => { if (ev.target === painel) fechar(); });
  telaPequena.addEventListener("change", fechar);
  painel.addEventListener("close", () => {
    telaPequena.removeEventListener("change", fechar);
    painel.remove();
    document.querySelector(".barra-todos")?.focus();
  });
  painel.append(
    el("header", { class: "barra-painel-topo" },
      el("div", {}, el("h2", { id: "barra-painel-titulo" }, t("Todos os módulos")),
        el("p", {}, t("{n} módulos. Clique para abrir ou use a estrela para fixar na barra.", { n: permitidos.length }))),
      el("button", { class: "iconbtn", type: "button", title: t("Fechar"), "aria-label": t("Fechar"), onclick: fechar, html: icon("close") })),
    grupos);
  pintar();
  document.body.append(painel);
  painel.showModal();
}
