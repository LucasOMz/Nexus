import { api } from "../api.js";
import { dialog, el, icon, skeleton } from "../ui.js";
import { LOCALE_NUMEROS, t, tServidor } from "../idioma.js";

const numeros = new Intl.NumberFormat(LOCALE_NUMEROS);
const regras = {
  auditoria: [t("Logs de auditoria"), t("Preserva o histórico de ações. A limpeza desvincula o usuário e oculta o IP.")],
  movimentacoes: [t("Movimentações de patrimônio"), t("Preserva o histórico de entradas, saídas e transferências.")],
  manutencoes: [t("Histórico de manutenções"), t("Preserva o histórico dos serviços realizados nos equipamentos.")],
  reportes: [t("Reportes de erro"), ""],
  logs_acesso: [t("Logs de acesso"), ""],
  notificacoes: [t("Notificações"), ""],
  fotos: [t("Fotos de ativos"), ""],
};

function quantidade(valor, singular, plural) {
  return numeros.format(valor) + " " + (valor === 1 ? singular : plural);
}

function descreverPrazo(regra) {
  if (!regra.dias) return t("Enquanto o ativo estiver cadastrado");
  const prazo = regra.dias % 365 === 0
    ? quantidade(regra.dias / 365, t("ano"), t("anos"))
    : quantidade(regra.dias, t("dia"), t("dias"));
  if (regra.acao === "manter") return t("Guarda mínima de {prazo}", { prazo });
  return prazo + (regra.acao === "anonimizar" ? " " + t("antes de anonimizar") : " " + t("antes de excluir"));
}

function itemPolitica(item) {
  const [nome, descricao] = regras[item.tipo] || [item.tipo, tServidor(item.motivo)];
  const badge = item.pendentes
    ? el("span", { class: "badge aviso" }, quantidade(item.pendentes, t("pendente"), t("pendentes")))
    : item.acao === "manter" ? el("span", { class: "badge" }, t("Preservado")) : null;
  return el("details", { class: "lgpd-regra" },
    el("summary", {},
      el("span", { class: "lgpd-regra-texto" }, el("strong", {}, nome), el("small", { class: "muted" }, descreverPrazo(item))),
      badge, el("span", { class: "lgpd-seta", "aria-hidden": "true", html: icon("chevron", 16) })),
    el("div", { class: "lgpd-regra-detalhe" },
      el("p", {}, descricao),
      el("small", { class: "muted" }, quantidade(item.total, t("registro no histórico"), t("registros no histórico")))));
}

function explicacaoOutros(tipos) {
  if (!tipos.length) return null;
  return el("details", { class: "lgpd-regra" },
    el("summary", {}, el("strong", { class: "lgpd-regra-texto" }, t("Dados fora desta limpeza")),
      el("span", { class: "lgpd-seta", "aria-hidden": "true", html: icon("chevron", 16) })),
    el("p", { class: "lgpd-regra-detalhe muted" }, tipos.map(tipo => regras[tipo]?.[0] || tipo).join(" · ")));
}

function efeitos(apagar, anonimizar) {
  return [
    apagar ? quantidade(apagar, t("registro para excluir"), t("registros para excluir")) : "",
    anonimizar ? quantidade(anonimizar, t("registro para anonimizar"), t("registros para anonimizar")) : "",
  ].filter(Boolean).join(" · ");
}

function confirmarLimpeza(dados, executar) {
  const limite = el("input", { id: "lgpd-limite", type: "number", min: 1, max: 50000, step: 1,
    value: 5000, required: true, "aria-describedby": "lgpd-limite-dica" });
  const aviso = el("p", { class: "lgpd-aviso", role: "status" });
  const confirmar = el("button", { type: "submit", form: "lgpd-confirmar", class: "btn danger" }, t("Confirmar limpeza"));
  const cancelar = el("button", { type: "button", class: "btn text" }, t("Cancelar"));
  const form = el("form", { id: "lgpd-confirmar" },
    el("p", {}, efeitos(dados.a_apagar, dados.a_anonimizar)),
    el("p", { class: "muted" }, t("As alterações são permanentes. A anonimização preserva a ação registrada no histórico.")),
    el("details", { class: "lgpd-regra" },
      el("summary", {}, t("Limite do lote"), el("span", { class: "lgpd-seta", "aria-hidden": "true", html: icon("chevron", 16) })),
      el("div", { class: "field lgpd-regra-detalhe" }, el("label", { for: "lgpd-limite" }, t("Máximo por tipo de registro")),
        limite, el("small", { id: "lgpd-limite-dica", class: "muted" }, t("Se houver mais registros, execute a limpeza novamente.")))),
    aviso);
  const modal = dialog({ title: t("Executar limpeza de dados"), body: form,
    actions: [{ elemento: cancelar }, { elemento: confirmar }] });
  modal.dlg.setAttribute("role", "dialog");
  modal.dlg.setAttribute("aria-modal", "true");
  modal.dlg.setAttribute("aria-label", t("Executar limpeza de dados"));
  limite.addEventListener("invalid", () => { limite.closest("details").open = true; });
  cancelar.focus();
  cancelar.onclick = modal.close;
  modal.overlay.addEventListener("click", (evento) => {
    if (evento.target === modal.overlay && confirmar.disabled) evento.stopImmediatePropagation();
  }, { capture: true });
  form.onsubmit = async (evento) => {
    evento.preventDefault();
    if (confirmar.disabled) return;
    const maximo = limite.valueAsNumber;
    confirmar.disabled = cancelar.disabled = limite.disabled = true;
    aviso.textContent = t("Limpando os registros…");
    try {
      const resultado = await api.request("POST", "/admin/lgpd/expurgar", {
        query: { confirmo: true, limite: maximo }, enfileirar: false,
      });
      modal.close();
      await executar(resultado);
    } catch (erro) {
      aviso.textContent = erro.message;
      confirmar.disabled = cancelar.disabled = limite.disabled = false;
    }
  };
}

export async function renderLgpd(root) {
  const painel = el("div", { class: "lgpd-painel" }, skeleton(3));
  root.replaceChildren(painel);

  async function carregar(botaoAtualizar, botaoLimpar, ultimaLimpeza) {
    if (botaoAtualizar) botaoAtualizar.disabled = true;
    if (botaoLimpar) botaoLimpar.disabled = true;
    try {
      const dados = await api.get("/admin/lgpd/retencao");
      if (!painel.isConnected) return;
      const atualizar = el("button", { class: "btn outline", type: "button",
        onclick: () => carregar(atualizar, limpar) }, el("span", { html: icon("refresh", 17) }), t("Atualizar"));
      const limpar = el("button", { type: "button", class: "btn filled", disabled: !dados.pendentes,
        onclick: () => confirmarLimpeza(dados, resultado => carregar(atualizar, limpar, resultado)) }, t("Executar limpeza"));
      const resumo = ultimaLimpeza && el("p", { class: "recado ok", role: "status" },
        ultimaLimpeza.total
          ? t("Limpeza concluída. {v}", { v: [
              quantidade(Object.values(ultimaLimpeza.apagados).reduce((soma, n) => soma + n, 0), t("registro excluído"), t("registros excluídos")),
              quantidade(ultimaLimpeza.anonimizados, t("registro anonimizado"), t("registros anonimizados")),
            ].join(" · ") })
          : t("Não havia registros pendentes quando a limpeza foi executada."));
      painel.replaceChildren(
        el("section", { class: "card lgpd-resumo" },
          el("div", { class: "lgpd-topo" },
            el("div", {},
              el("h2", { class: "section-title" }, t("Limpeza de dados")),
              el("p", { class: "muted" }, t("Revise os registros com prazo vencido e inicie a limpeza quando precisar."))),
            el("div", { class: "lgpd-acoes" }, atualizar, limpar)),
          el("div", { class: "lgpd-situacao" },
            el("span", { class: "badge " + (dados.pendentes ? "aviso" : "ok") },
              dados.pendentes ? quantidade(dados.pendentes, t("registro pendente"), t("registros pendentes")) : t("Sem limpeza pendente")),
            dados.pendentes ? el("small", {}, efeitos(dados.a_apagar, dados.a_anonimizar)) : null),
          resumo),
        el("section", { class: "card lgpd-politica" },
          el("h2", { class: "section-title" }, t("Prazos de guarda")),
          el("p", { class: "muted" }, t("Abra um item para ver o que fica no histórico.")),
          ...(dados.itens || []).map(itemPolitica),
          explicacaoOutros(dados.sem_tabela || [])));
      if (botaoAtualizar) (ultimaLimpeza && !limpar.disabled ? limpar : atualizar).focus();
    } catch (erro) {
      if (!painel.isConnected) return;
      painel.replaceChildren(el("div", { class: "card" },
        ultimaLimpeza ? el("p", { class: "recado ok" }, tServidor(ultimaLimpeza.mensagem)) : null,
        el("p", { role: "alert" }, erro.message),
        el("button", { class: "btn tonal", type: "button", onclick: () => carregar() }, t("Tentar novamente"))));
    }
  }

  await carregar();
}
