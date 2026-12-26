/**
 * Sino de notificações da barra superior.
 *
 * Avisa o que precisa de atenção AGORA — principalmente empréstimos: quando
 * chega o dia de devolver, quando atrasou e quando está chegando a hora.
 *
 * @module notificacoes
 */
import { api } from "./api.js";
import { state } from "./state.js";
import { el, icon, alinharAoBotao } from "./ui.js";
import { t, tServidor } from "./idioma.js";

// Reconsulta de tempos em tempos: o sino precisa estar certo mesmo com a
// página aberta o dia inteiro.
const INTERVALO_MS = 5 * 60 * 1000;

const CORES = {
  erro: "erro",
  urgente: "urgente",
  info: "info",
};

function irPara(item, fechar) {
  fechar();

  // Aviso gravado (impressora, conferência, agente...): marca como lido e
  // segue a rota que o servidor montou.
  if (item.aviso_id) {
    if (!item.lido) {
      api.post(`/avisos/${item.aviso_id}/lido`, {})
        .then(() => window.dispatchEvent(new CustomEvent("nexus:avisos-lidos")))
        .catch(() => {});
    }
    location.hash = item.rota || "#/avisos";
    return;
  }

  // Transferência pendente: leva direto para a tela de decisão.
  if (item.transferencia_id) {
    location.hash = "#/movimentacoes" + (item.dominio ? `?inventario=${item.dominio}` : "");
    return;
  }

  // Contrato NÃO tem ativo. Antes caía no destino padrão e a busca virava
  // a palavra "undefined" — porque `item.patrimonio` não existe e
  // `encodeURIComponent(undefined)` produz a string `"undefined"`.
  if (String(item.tipo || "").startsWith("contrato")) {
    location.hash = "#/calendario";
    return;
  }

  // Só monta a busca quando há ativo e identificador de verdade.
  if (item.ativo_id) {
    const busca = item.patrimonio || item.numero_serie || "";
    location.hash = `#/ativos?busca=${encodeURIComponent(busca)}&destaque=${item.ativo_id}&inventario=${item.dominio}`;
    return;
  }

  // Sem destino específico: a tela de avisos lista tudo e nunca é um
  // caminho errado.
  location.hash = "#/avisos";
}

function abrirPainel(dados, fechar) {
  const itens = dados.itens || [];
  const naoLidos = dados.nao_lidos || 0;
  const painel = el("div", { class: "notif-painel" },
    el("div", { class: "notif-cabecalho" },
      el("strong", {}, t("Notificações")),
      itens.length
        ? el("span", { class: "muted" }, [naoLidos === 1 ? t("1 não lida") : naoLidos ? t("{n} não lidas", { n: naoLidos }) : "", t("{n} no total", { n: itens.length })].filter(Boolean).join(" · "))
        : null,
    ),
  );

  if (!itens.length) {
    painel.append(el("div", { class: "notif-vazio" }, t("Nada pendente por aqui. Tudo em dia. 🎉")));
  } else {
    itens.forEach((n) => {
      const lido = n.aviso_id && n.lido;
      const linha = el("button", { type: "button", class: `notif-item ${CORES[n.nivel] || "info"}${lido ? " lido" : ""}` },
        el("span", { class: "notif-ponto" }),
        el("span", { class: "notif-texto" },
          el("strong", {}, tServidor(n.titulo)),
          el("span", { class: "notif-detalhe" }, tServidor(n.detalhe || "")),
          n.aviso_id && n.acao ? el("span", { class: "notif-acao" }, tServidor(n.acao)) : null,
        ),
      );
      linha.addEventListener("click", () => irPara(n, fechar));
      painel.append(linha);
    });
  }

  // ## Por que t("Ver todas") existe
  //
  // O painel é bom para três ou quatro avisos. Com trinta, ele passa da
  // altura da tela e a pessoa perde o fim da lista — o sino vira um lugar
  // onde ninguém rola até o final.
  //
  // A tela completa usa a mesma API e mostra os mesmos itens com espaço:
  // dá para ler, filtrar por urgência e agir.
  painel.append(el("div", { class: "notif-rodape" },
    naoLidos ? el("button", {
      type: "button", class: "btn text small",
      onclick: async () => {
        try { await api.post("/avisos/lidos", {}); } catch { return; }
        fechar();
        window.dispatchEvent(new CustomEvent("nexus:avisos-lidos"));
      },
    }, t("Marcar como lidas")) : null,
    el("button", {
      type: "button", class: "btn text small",
      onclick: () => { fechar(); location.hash = "#/avisos"; },
    }, t("Ver todas")),
    state.podeModulo("calendario") ? el("button", {
      type: "button", class: "btn text small",
      onclick: () => { fechar(); location.hash = "#/calendario"; },
    }, t("Abrir calendário")) : null,
  ));

  return painel;
}

/**
 * Cria o botão do sino já ligado à API.
 * @returns {HTMLElement}
 */
export function sinoNotificacoes() {
  let aberto = null;
  let dados = { total: 0, urgentes: 0, itens: [] };

  const contador = el("span", { class: "notif-contador hidden" });
  const botao = el("button", {
    class: "iconbtn notif-sino",
    title: t("Notificações"),
    html: icon("bell", 22),
  });
  botao.append(contador);

  function fechar() {
    if (!aberto) return;
    aberto.remove();
    aberto = null;
    document.removeEventListener("click", foraDoPainel);
    document.removeEventListener("keydown", porEsc);
  }

  function foraDoPainel(ev) {
    if (aberto && !aberto.contains(ev.target) && !botao.contains(ev.target)) fechar();
  }

  function porEsc(ev) {
    if (ev.key === "Escape") fechar();
  }

  function alternar() {
    if (aberto) { fechar(); return; }
    aberto = abrirPainel(dados, fechar);
    // Abre sob o sino, alinhada a ele, e não no fim da barra.
    const ancora = botao.parentElement;
    ancora.style.position = "relative";
    ancora.append(aberto);
    alinharAoBotao(aberto, botao, ancora, 8);
    // Um tick de espera para o clique atual não fechar o painel na hora.
    setTimeout(() => {
      document.addEventListener("click", foraDoPainel);
      document.addEventListener("keydown", porEsc);
    }, 0);
  }

  function pintar() {
    // Não lidos, como a aba da tela de avisos; servidor antigo manda só urgentes.
    const n = dados.nao_lidos ?? dados.urgentes ?? 0;
    if (!n) {
      contador.classList.add("hidden");
    } else {
      contador.textContent = n > 99 ? "99+" : String(n);
      contador.classList.remove("hidden");
      botao.classList.toggle("tem-urgente", dados.itens.some((i) => i.nivel === "erro"));
    }
  }

  async function atualizar() {
    try {
      dados = await api.get("/notificacoes");
    } catch {
      // Sem resposta (offline, por exemplo): mantém o que já tinha.
      return;
    }
    pintar();
    if (aberto) { fechar(); alternar(); }
  }

  botao.addEventListener("click", (ev) => { ev.stopPropagation(); alternar(); });
  botao.addEventListener("mousedown", (ev) => ev.preventDefault());

  atualizar();
  setInterval(atualizar, INTERVALO_MS);
  // A tela de avisos marca como lido: o número do sino acompanha na hora.
  window.addEventListener("nexus:avisos-lidos", atualizar);

  /** Permite reconsultar na hora (ex.: depois de registrar um empréstimo). */
  botao.atualizarNotificacoes = atualizar;
  return botao;
}
