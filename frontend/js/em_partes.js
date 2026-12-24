/**
 * Listas longas em partes.
 *
 * Desenhar milhares de linhas de uma vez travava o navegador. A lista abre
 * com as primeiras e o botão traz as próximas; busca, abas e exportação
 * continuam valendo para a lista inteira.
 * @module em_partes
 */
import { el } from "./ui.js";
import { LOCALE_NUMEROS, t } from "./idioma.js";

export const POR_PARTE = 60;

/**
 * Guarda quantos itens mostrar. Mudou o filtro (`chave`), volta ao começo;
 * a mesma chave (uma releitura automática, por exemplo) mantém o que já abriu.
 */
export function criarPartes(redesenhar) {
  let limite = POR_PARTE;
  let atual = null;
  return {
    recortar(itens, chave) {
      if (chave !== atual) { atual = chave; limite = POR_PARTE; }
      return itens.slice(0, limite);
    },
    /** O botão "Mostrar mais", ou null quando tudo já está na tela. */
    mais(itens) {
      const faltam = itens.length - limite;
      if (faltam <= 0) return null;
      return el("div", { class: "lista-mais" }, el("button", { type: "button", class: "btn outline",
        onclick: () => { limite += POR_PARTE; redesenhar(); } },
      t("Mostrar mais ({quantos})", { quantos: faltam.toLocaleString(LOCALE_NUMEROS) })));
    },
  };
}
