/**
 * Tela do modo manutenção: cobre o sistema enquanto o administrador trabalha.
 *
 * Mostra o texto escrito por quem ligou o modo. Sozinha, confere de minuto em
 * minuto se o sistema voltou e recarrega a página.
 * @module aviso_manutencao
 */
import { el, icon } from "./ui.js";
import { t, tServidor } from "./idioma.js";

const PADRAO = t("O Nexus está em manutenção. Tente novamente em alguns minutos.");
let aberta = null;

/**
 * @param {string|null} mensagem texto do administrador.
 * @param {{ voltou: () => Promise<boolean>, sair: () => Promise<void> }} acoes
 */
export function mostrarManutencao(mensagem, { voltou, sair }) {
  if (aberta) return;
  const situacao = el("p", { class: "manut-situacao", role: "status" });
  const tentar = el("button", { type: "button", class: "btn filled" }, t("Tentar de novo"));
  const outraConta = el("button", { type: "button", class: "btn text" }, t("Sair da conta"));

  async function conferir(avisar) {
    tentar.disabled = true;
    const ok = await voltou().catch(() => false);
    if (ok) { location.reload(); return; }
    tentar.disabled = false;
    if (avisar) situacao.textContent = t("Ainda em manutenção. Esta tela se atualiza sozinha quando o sistema voltar.");
  }
  tentar.addEventListener("click", () => conferir(true));
  outraConta.addEventListener("click", async () => { await sair(); location.reload(); });

  aberta = el("div", { class: "manut-tela", role: "alertdialog", "aria-modal": "true", "aria-labelledby": "manut-titulo" },
    el("div", { class: "card manut-cartao" },
      el("span", { class: "manut-icone", html: icon("manutencoes", 32) }),
      el("h1", { id: "manut-titulo" }, t("Sistema em manutenção")),
      el("p", {}, tServidor(mensagem) || PADRAO),
      situacao,
      el("div", { class: "manut-acoes" }, tentar, outraConta)));
  document.body.append(aberta);
  tentar.focus();
  setInterval(() => conferir(false), 60000);
}
