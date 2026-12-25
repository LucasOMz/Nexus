import { api } from "../api.js";
import { state } from "../state.js";
import { el, icon, toast } from "../ui.js";
import { IDIOMA, t } from "../idioma.js";

const TOUR = `/tour-novidades.html${IDIOMA === "pt" ? "" : `?idioma=${IDIOMA}`}`;

export function abrirTourNovidades() {
  if (document.querySelector(".tour-janela[open]")) return;
  const focoAnterior = document.activeElement;
  const frame = el("iframe", {
    class: "tour-apresentacao", src: TOUR, title: t("Apresentação interativa do Nexus"),
    sandbox: "allow-scripts allow-downloads allow-modals", referrerpolicy: "no-referrer",
  });
  const fechar = el("button", { class: "btn tonal small", type: "button", autofocus: true, onclick: () => janela.close() }, t("Fechar"));
  const janela = el("dialog", { class: "tour-janela", "aria-labelledby": "tour-janela-titulo" },
    el("header", { class: "tour-janela-topo" },
      el("h2", { id: "tour-janela-titulo" }, t("Tour e Novidades")),
      fechar),
    frame,
  );
  janela.addEventListener("close", () => {
    janela.remove();
    if (focoAnterior?.isConnected) focoAnterior.focus();
  }, { once: true });
  document.body.append(janela);
  janela.showModal();
}

export function cartaoTourNovidades() {
  return el("section", { class: "card inicio-tour", "aria-labelledby": "inicio-tour-titulo" },
    el("span", { class: "inicio-tour-icone", "aria-hidden": "true", html: icon("doc", 24) }),
    el("div", {},
      el("h2", { id: "inicio-tour-titulo" }, t("Tour e Novidades")),
      el("p", { class: "muted" }, t("Explore as telas do Nexus, acompanhe as novidades e pratique com exemplos fictícios."))),
    el("button", { class: "btn tonal", type: "button", onclick: abrirTourNovidades }, t("Abrir Tour e Novidades")));
}

export function mostrarConviteDoTour() {
  if (state.user?.tour_inicial_pendente !== true || state.acaoRequerida || document.querySelector(".tour-convite[open]")) return;
  const acesso = state.access;
  const chave = `nexus.tour-inicial.${state.user.id}.${state.sessaoId || "sessao"}`;
  if (sessionStorage.getItem(chave)) return;

  const iniciar = el("button", { class: "btn filled", type: "button", autofocus: true, onclick: () => escolher(true) }, t("Iniciar Tour pelo Sistema"));
  const pular = el("button", { class: "btn text", type: "button", onclick: () => escolher(false) }, t("Pular tour"));
  const formulario = el("dialog", {
    class: "tour-convite", closedby: "none",
    "aria-labelledby": "tour-convite-titulo", "aria-describedby": "tour-convite-descricao",
  },
  el("span", { class: "inicio-tour-icone", "aria-hidden": "true", html: icon("doc", 25) }),
  el("h2", { id: "tour-convite-titulo" }, t("Bem-vindo ao Nexus")),
  el("p", { id: "tour-convite-descricao", class: "muted" },
    t("Veja as principais telas e acompanhe um notebook da etiqueta QR ao Termo de Entrega. Você pode abrir a apresentação depois em Início → Tour e Novidades.")),
  el("div", { class: "tour-convite-acoes" }, pular, iniciar));

  formulario.addEventListener("cancel", ev => ev.preventDefault());
  formulario.addEventListener("close", () => formulario.remove(), { once: true });
  document.body.append(formulario);
  formulario.showModal();

  async function escolher(abrir) {
    iniciar.disabled = pular.disabled = true;
    try {
      await api.request("PUT", "/auth/tour-inicial", { enfileirar: false, prazoMs: 5000 });
      if (state.mesmaSessao(acesso)) state.setUser({ ...state.user, tour_inicial_pendente: false });
    } catch {
      if (state.mesmaSessao(acesso)) {
        sessionStorage.setItem(chave, "1");
        toast(t("A escolha vale para esta sessão. O servidor não confirmou o registro."));
      }
    }
    formulario.close();
    if (abrir && state.mesmaSessao(acesso)) abrirTourNovidades();
  }
}
