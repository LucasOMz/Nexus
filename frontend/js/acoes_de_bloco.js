/**
 * Os botões que resolvem ali mesmo, nas listas da tela inicial: devolver um
 * empréstimo, concluir uma manutenção, decidir uma transferência. Cada um usa
 * a janela da tela de origem, com as mesmas conferências.
 *
 * @module acoes_de_bloco
 */
import { t } from "./idioma.js";
import { state } from "./state.js";
import { el } from "./ui.js";
import { acoesDeEmprestimo } from "./views/emprestimos.js";
import { concluirManutencao } from "./views/manutencoes.js";
import { acoesDaTransferencia } from "./views/movimentacoes.js";

export const TEM_ACAO = ["emprestimos", "manutencoes", "transferencias"];

/** `item`: `{ registro, codigo, dominio, pessoa, pedido }`. Sem nada a fazer, devolve `null`. */
export function botoesDe(assunto, item, recarregar) {
  const acoes = {
    emprestimos: () => (item.registro && state.podeEditar("emprestimos")
      ? [[t("Devolver"), () => acoesDeEmprestimo(recarregar).receber({ id: item.registro, patrimonio: item.codigo, dominio: item.dominio, pessoa: item.pessoa })]] : []),
    manutencoes: () => (item.registro && state.podeEditar("manutencoes") ? [[t("Concluir"), () => concluirManutencao({ id: item.registro }, recarregar)]] : []),
    transferencias: () => (item.pedido ? acoesDaTransferencia(item.pedido, new Map(), recarregar) : []),
  }[assunto]?.() || [];
  return acoes.length ? el("span", { class: "pz-acoes" }, ...acoes.map(([nome, ao]) => el("button", { type: "button", class: "pz-acao", "aria-label": `${nome}: ${item.codigo || ""}`, onclick: ao }, nome))) : null;
}
