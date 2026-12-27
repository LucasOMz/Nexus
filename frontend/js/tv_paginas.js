/**
 * As páginas de outros sistemas na TV. Cada uma fica aberta o tempo todo, por
 * cima do palco, e só aparece na vez dela: assim o login feito nela continua.
 *
 * @module tv_paginas
 */
import { t } from "./idioma.js";
import { el } from "./ui.js";
import { conferirPagina, quadroDaPagina } from "./views/telas.js";

const TEMPO = { suave: 700, deslizar: 600 };
const opcoes = (efeito) => ({ duration: TEMPO[efeito], easing: "ease-in-out" });
export const animarEntrada = (no, efeito, sentido) => no.animate(efeito === "suave" ? [{ opacity: 0 }, { opacity: 1 }] : [{ transform: `translateX(${100 * sentido}%)` }, { transform: "none" }], opcoes(efeito));
export const animarSaida = (no, efeito, sentido) => no.animate(efeito === "suave" ? [{ opacity: 1 }, { opacity: 1 }] : [{ transform: "none" }, { transform: `translateX(${-100 * sentido}%)` }], opcoes(efeito));

const passouDaHora = (p) => p.recarregar > 0 && Date.now() - p.desde > p.recarregar * 60000;

export function camadaDePaginas() {
  const no = el("div", { class: "tv-paginas" });
  const abertas = new Map(); // id → { no, url, desde, falhou }
  let atual = null;

  async function abrir(p) {
    p.desde = Date.now();
    p.falhou = false;
    try {
      const [quadro, r] = await Promise.all([quadroDaPagina(p.url), conferirPagina(p.url).catch(() => null)]);
      if (abertas.get(p.id) !== p) return;
      // Sem isto apareceria o quadro cinza de erro do navegador. Quando o site liberar, abre sozinha.
      if (r?.situacao === "recusa") { p.falhou = true; p.no.replaceChildren(el("p", { class: "tv-espera" }, t("Este site não deixa ser aberto dentro do Nexus."))); return; }
      // Um quadro novo a cada vez, para a volta do navegador não passar por ele.
      p.no.replaceChildren(el("iframe", { src: quadro, title: p.nome, allow: "autoplay" }));
    } catch (e) {
      p.falhou = true;
      // Sem conexão, o que já estava aberto continua na tela.
      if (e.status === 403) p.no.replaceChildren(el("p", { class: "tv-espera" }, t("Este endereço não está liberado. Peça a um administrador.")));
      else if (!p.no.firstChild) p.no.replaceChildren(el("p", { class: "tv-espera" }, t("Sem conexão com o servidor. Tentando de novo…")));
    }
  }

  return {
    no,
    /** Abre as que entraram e fecha as que saíram da lista. */
    usar(itens) {
      const paginas = itens.filter(i => i.pagina);
      for (const [id, p] of abertas) if (!paginas.some(i => i.id === id && i.pagina.url === p.url)) { p.no.remove(); abertas.delete(id); if (atual === p) atual = null; }
      return Promise.all(paginas.filter(i => !abertas.has(i.id)).map(i => {
        const p = { id: i.id, url: i.pagina.url, nome: i.pagina.nome, no: el("div", { class: "tv-pagina", inert: true }) };
        abertas.set(i.id, p);
        no.append(p.no);
        return abrir(p);
      }));
    },
    /** `sozinha`: não há outra tela para passar, então a hora de abrir de novo é agora. */
    tentarDeNovo(sozinha) { for (const p of abertas.values()) if (p.falhou || (sozinha && p.no.inert && passouDaHora(p))) void abrir(p); },
    /** Põe a página no lugar dela na tela desenhada (`tv`), ou esconde, se a tela não for página. */
    mostrar(item, tv, efeito = null, sentido = 0) {
      const saiu = atual, p = item.pagina ? abertas.get(item.id) : null;
      atual = p || null;
      if (p) {
        const lugar = tv.querySelector(".tv-lugar"), zoom = item.pagina.zoom / 100;
        Object.assign(p.no.style, { left: `${lugar.offsetLeft}px`, top: `${lugar.offsetTop}px`, width: `${lugar.offsetWidth}px`, height: `${lugar.offsetHeight}px`, borderRadius: getComputedStyle(lugar).borderRadius });
        p.no.style.setProperty("--zoom", zoom);
        p.recarregar = item.pagina.recarregar;
        p.no.classList.add("na-vez");
        if (efeito && saiu !== p) animarEntrada(p.no, efeito, sentido);
      }
      if (!saiu || saiu === p) return;
      const some = () => {
        if (atual === saiu) return;
        saiu.no.classList.remove("na-vez");
        // Só abre de novo quando ninguém está vendo.
        if (passouDaHora(saiu)) void abrir(saiu);
      };
      if (!efeito) { some(); return; }
      // Some por cima da tela nova: aqui a página é que clareia, porque está na frente.
      const saida = efeito === "suave" ? saiu.no.animate([{ opacity: 1 }, { opacity: 0 }], opcoes(efeito)) : animarSaida(saiu.no, efeito, sentido);
      saida.finished.catch(() => {}).then(some);
    },
    /** Deixa clicar e digitar na página da vez. */
    mexer(sim) { if (atual) { atual.no.inert = !sim; if (sim) atual.no.querySelector("iframe")?.focus(); } if (!sim) for (const p of abertas.values()) p.no.inert = true; },
  };
}
