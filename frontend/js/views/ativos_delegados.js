import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { dialog, el, mostrarErro, skeleton, toast, STATUS_LABEL } from "../ui.js";
import { t } from "../idioma.js";

export function precisaListaDelegada() {
  if (state.isAdmin || !state.escopoAcesso) return false;
  return state.acessoDelegado || state.escopoAcesso.editar_ativos !== Boolean(state.perms.pode_escrever);
}

export async function renderAtivosDelegados(root) {
  ctx.setTitle(t("Ativos"));
  ctx.setFab(null);
  const busca = el("input", { type: "search", placeholder: t("Patrimônio, hostname, modelo ou série"), "aria-label": t("Buscar ativos") });
  const parametros = new URLSearchParams(location.hash.split("?")[1]);
  busca.value = parametros.get("busca") || "";
  const destaque = parametros.get("destaque");
  if (busca.value || destaque) history.replaceState(null, "", "#/ativos");
  const formulario = el("form", { class: "row" }, busca, el("button", { type: "submit", class: "btn outline" }, t("Buscar")));
  const lista = el("div");
  const nome = state.escopoAcesso?.nome || state.user?.planta_sigla || "";
  root.replaceChildren(el("div", { class: "row between" }, el("h1", { class: "page-title" }, t("Ativos")),
    el("span", { class: "chip" }, nome)), formulario, lista);
  formulario.addEventListener("submit", evento => { evento.preventDefault(); void carregar(); });
  let revisao = 0;
  await carregar();
  if (/^\d+$/.test(destaque || "") && lista.isConnected) {
    try {
      const ficha = await api.get("/ativos/" + destaque);
      if (lista.isConnected) abrirFichaDelegada(ficha, carregar);
    } catch (e) { if (lista.isConnected) mostrarErro(e, t("abrir ativo")); }
  }

  async function carregar(pagina = 1) {
    const atual = ++revisao;
    lista.replaceChildren(skeleton(2));
    try {
      const r = await api.get("/ativos", { dominio: state.dominio, search: busca.value, page: pagina, size: 25 });
      if (!lista.isConnected || revisao !== atual) return;
      if (!r.items.length) { lista.replaceChildren(el("p", { class: "muted" }, t("Nenhum ativo encontrado."))); return; }
      lista.replaceChildren(el("div", { class: "card gestor-tabela" },
        el("table", { class: "data" },
          el("thead", {}, el("tr", {}, ...[t("Patrimônio"), t("Modelo"), t("Marca"), t("Situação"), t("Ações")].map(s => el("th", { scope: "col" }, s)))),
          el("tbody", {}, ...r.items.map(item => el("tr", {},
            el("td", {}, item.patrimonio || item.numero_serie), el("td", {}, item.modelo || "—"),
            el("td", {}, item.marca || "—"), el("td", {}, STATUS_LABEL[item.status] || item.status),
            el("td", {}, el("button", { class: "btn text", type: "button", onclick: () => abrirFichaDelegada(item, () => carregar(pagina)) },
              state.escopoAcesso.editar_ativos ? t("Ver ou editar") : t("Ver ficha")))))))));
      if (r.total > 25) lista.append(el("div", { class: "row between" },
        el("button", { class: "btn outline", disabled: pagina <= 1, onclick: () => carregar(pagina - 1) }, t("Anterior")),
        el("span", {}, t("Página {pagina} de {n}", { pagina, Math: Math.ceil(r.total / 25) })),
        el("button", { class: "btn outline", disabled: pagina * 25 >= r.total, onclick: () => carregar(pagina + 1) }, t("Próxima"))));
    } catch (e) { if (revisao === atual) lista.replaceChildren(el("p", { class: "text-error" }, e.message)); }

  }
}

function abrirFichaDelegada(item, recarregar) {
  const campos = { patrimonio: t("Patrimônio"), modelo: t("Modelo"), marca: t("Marca"), observacoes: t("Observações") };
  const editar = state.escopoAcesso.editar_ativos;
  const planta = state.plantaAtiva;
  const form = el("form");
  for (const [chave, rotulo] of Object.entries(campos)) {
    const input = el(chave === "observacoes" ? "textarea" : "input",
      { id: "ativo-delegado-" + chave, name: chave, readonly: !editar });
    input.value = item[chave] || "";
    form.append(el("div", { class: "field" }, el("label", { for: input.id }, rotulo), input));
  }
  const salvar = el("button", { class: "btn filled", type: "submit" }, t("Salvar"));
  if (editar) form.append(salvar);
  const janela = dialog({ title: t("Ativo {patrimonio}", { patrimonio: item.patrimonio || item.numero_serie }), body: form,
    actions: [{ label: t("Fechar") }] });
  form.addEventListener("submit", async ev => {
    ev.preventDefault();
    if (!editar) return;
    const dados = Object.fromEntries([...new FormData(form)]
      .filter(([chave, valor]) => valor !== (item[chave] || ""))
      .map(([chave, valor]) => [chave, valor.trim() || null]));
    if (!Object.keys(dados).length) { janela.close(); return; }
    salvar.disabled = true;
    try {
      await api.request("PUT", "/ativos/" + item.id, { body: dados, planta, enfileirar: false });
      janela.close();
      toast(t("Ativo atualizado"));
      await recarregar();
    } catch (e) { mostrarErro(e, t("editar ativo")); }
    finally { salvar.disabled = false; }
  });
}
