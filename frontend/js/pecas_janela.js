/**
 * As janelas da personalização e as peças dos seus formulários.
 *
 * @module pecas_janela
 */
import { t } from "./idioma.js";
import { dialog, el, icon } from "./ui.js";

export const opcao = (nome, marcada, ao) => el("button", { type: "button", class: "pz-opcao", "data-chave": `op-${nome}`, "aria-pressed": String(marcada), onclick: ao }, nome);
export const secao = (rotulo, ...conteudo) => el("fieldset", { class: "pz-secao" }, el("legend", {}, rotulo), ...conteudo);
export const escolhas = (rotulo, pares, atual, ao) => secao(rotulo, el("div", { class: "pz-opcoes" }, ...pares.map(([v, nome]) => opcao(nome, v === atual, () => ao(v)))));
export const chaves = (rotulo, pares, marcados, ao) => secao(rotulo, el("div", { class: "pz-chaves" }, ...pares.map(([v, nome]) =>
  el("label", {}, el("input", { type: "checkbox", "data-chave": v, checked: marcados.includes(v), onchange: (e) => ao(e.target.checked ? [...marcados, v] : marcados.filter(x => x !== v)) }), nome))));

/** Uma janela do sistema com X e Esc. `antesDeFechar`: devolve `false` para continuar aberta. */
export function janela(titulo, corpo, classe, actions = [], { fixa = false, antesDeFechar = null } = {}) {
  const j = dialog({ title: titulo, body: corpo, actions, fixa });
  const tecla = (e) => { if (e.key === "Escape" && j.overlay.isConnected) { if (antesDeFechar && j.overlay.nextElementSibling?.classList.contains("overlay")) return; e.stopImmediatePropagation(); fechar(); } else if (!j.overlay.isConnected) document.removeEventListener("keydown", tecla, true); };
  const fecharJa = () => { document.removeEventListener("keydown", tecla, true); j.close(); };
  const fechar = () => (antesDeFechar ? antesDeFechar().then(pode => pode && fecharJa()) : fecharJa());
  document.addEventListener("keydown", tecla, true);
  j.overlay.classList.add("pz-veu", `${classe}-veu`);
  j.dlg.classList.add("pz-janela", classe);
  j.dlg.setAttribute("role", "dialog");
  j.dlg.setAttribute("aria-label", titulo);
  j.dlg.append(el("button", { type: "button", class: "iconbtn lr-fechar", "aria-label": t("Fechar"), html: icon("close", 20), onclick: fechar }));
  j.dlg.tabIndex = -1;
  j.dlg.focus();
  return { ...j, close: fechar, fecharJa };
}
