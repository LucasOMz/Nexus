/**
 * Linhas de celular da empresa: os números e chips, em que aparelho estão,
 * quanto custam e quais ninguém está usando.
 *
 * "Em uso" é a linha num aparelho que está com alguém. O servidor decide.
 * @module views/linhas
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { iniciais } from "../donos.js";
import { topo } from "../devolucao.js";
import { confirmSheet, dialog, el, emptyState, fmtMoney, icon, mostrarErro, skeleton, STATUS_LABEL, toast } from "../ui.js";
import { diaMesAno, menuDeAcoes } from "./ativos.js";
import { plural, t, tServidor } from "../idioma.js";

const POR_PAGINA = 25;

/** "(11) 90000-0012". Número de outro país fica com o + na frente. */
export function fmtNumero(n) {
  if (!n) return "";
  return n.length === 10 || n.length === 11 ? `(${n.slice(0, 2)}) ${n.slice(2, -4)}-${n.slice(-4)}` : `+${n}`;
}
export const porMes = (valor) => (valor == null ? null : t("{valor}/mês", { valor: fmtMoney(valor) }));
const duas = (a, b, classe = "") => el("div", { class: "ativos-duas-linhas" }, el("span", { class: classe }, a), b ? el("small", { class: "muted" }, b) : null);

// ---------------------------------------------------------------------------
// Cadastro
// ---------------------------------------------------------------------------
let numeroDoCampo = 0;

/** `aoSalvar` recebe a linha gravada. */
export async function abrirLinha(linha, aoSalvar) {
  const conhecidas = await api.get("/linhas/operadoras").catch(() => []);
  const campo = (rotulo, nome, valor, extra = {}) => {
    const id = `ln-campo-${++numeroDoCampo}`;
    return el("div", { class: `field${extra.largo ? " span-2" : ""}` }, el("label", { for: id }, rotulo),
      extra.linhas ? el("textarea", { id, name: nome, rows: extra.linhas, maxlength: 1000 }, valor || "")
        : el("input", { id, name: nome, value: valor ?? "", autocomplete: "off", ...extra.attrs }));
  };
  const form = el("form", { class: "form-grid", novalidate: true },
    campo(t("Número com DDD *"), "numero", fmtNumero(linha?.numero), { attrs: { type: "tel", maxlength: 30, placeholder: "(11) 90000-0000" } }),
    campo(t("Operadora *"), "operadora", linha?.operadora, { attrs: { maxlength: 80, list: "ln-operadoras" } }),
    campo(t("Plano"), "plano", linha?.plano, { attrs: { maxlength: 80, placeholder: t("Ex.: 20 GB") } }),
    campo(t("Valor por mês (R$)"), "valor_mensal", linha?.valor_mensal, { attrs: { type: "number", step: "0.01", min: "0", inputmode: "decimal" } }),
    campo(t("Final do chip"), "chip_final", linha?.chip_final, { attrs: { maxlength: 6, inputmode: "numeric", placeholder: t("Os 4 últimos números") } }),
    campo(t("Observações"), "observacoes", linha?.observacoes, { linhas: 2, largo: true }),
    el("datalist", { id: "ln-operadoras" }, ...conhecidas.map((o) => el("option", { value: o }))),
    el("button", { type: "submit", hidden: true }));
  const cancelar = el("button", { type: "button", class: "btn text" }, t("Cancelar"));
  const salvar = el("button", { type: "button", class: "btn filled", onclick: () => form.requestSubmit() }, t("Salvar"));
  const modal = dialog({ title: linha ? t("Editar linha") : t("Nova linha"), body: form, wide: true, fixa: true, actions: [{ elemento: cancelar }, { elemento: salvar }] });
  cancelar.onclick = modal.close;
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (salvar.disabled) return;
    const d = Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, v.trim() || null]));
    const falta = (nome, aviso) => { toast(aviso); form.querySelector(`[name="${nome}"]`).focus(); };
    if (!d.numero) return falta("numero", t("Informe o número com DDD"));
    if (!d.operadora) return falta("operadora", t("Informe a operadora"));
    if (d.chip_final && !/^\d{1,6}$/.test(d.chip_final)) return falta("chip_final", t("O final do chip tem só números"));
    salvar.disabled = true;
    try {
      const salva = linha ? await api.put(`/linhas/${linha.id}`, d) : await api.post("/linhas", d);
      modal.close();
      toast(linha ? t("Linha atualizada") : t("Linha cadastrada"));
      aoSalvar(salva);
    } catch (erro) { mostrarErro(erro, t("salvar a linha")); salvar.disabled = false; }
  });
}

// ---------------------------------------------------------------------------
// Linha no aparelho (cadastro e ficha)
// ---------------------------------------------------------------------------
const colocar = (ativoId, linhaId) => api.request("PUT", `/linhas/aparelho/${ativoId}`, { body: { linha_id: linhaId }, enfileirar: false });

const NA_LISTA = 30;
const semAcento = (v) => String(v || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

/** A escolha da linha: a do aparelho e as guardadas, achadas pelo número, pela operadora ou pelo final do chip. */
export async function escolhaDeLinha(atual) {
  const livres = await api.get("/linhas/livres");
  let escolhida = atual || null, aberta = false, marcado = 0, achadas = [];
  const id = `ln-busca-${Date.now()}`;
  const busca = el("input", { type: "search", autocomplete: "off", spellcheck: "false", placeholder: t("Número, operadora ou final do chip"),
    "aria-label": t("Buscar linha"), role: "combobox", "aria-expanded": "false", "aria-controls": id, "aria-autocomplete": "list" });
  const lista = el("div", { class: "ln-achadas", id, role: "listbox", "aria-label": t("Linhas livres"), hidden: true });
  const ajuda = el("p", { class: "muted sm-dica", "aria-live": "polite" });
  const posta = el("div", { class: "ln-posta" });
  const detalhe = (l) => [l.operadora, l.plano, l.chip_final ? t("chip final {n}", { n: l.chip_final }) : null].filter(Boolean).join(" · ");

  function filtrar() {
    const texto = semAcento(busca.value).trim();
    const digitos = /^[\d\s().+-]+$/.test(texto) ? texto.replace(/\D/g, "") : "";
    const palavras = texto.split(/\s+/).filter(Boolean);
    return livres.filter((l) => {
      if (l.id === escolhida?.id) return false;
      if (digitos) return l.numero.includes(digitos) || (l.chip_final || "").includes(digitos);
      const alvo = semAcento(`${l.numero} ${l.operadora} ${l.plano || ""} ${l.chip_final || ""}`);
      return palavras.every((p) => alvo.includes(p));
    });
  }
  function escolher(l) {
    escolhida = l;
    busca.value = "";
    fechar();
  }
  function desenhar() {
    achadas = filtrar();
    marcado = Math.min(marcado, Math.max(0, Math.min(achadas.length, NA_LISTA) - 1));
    lista.replaceChildren(...achadas.slice(0, NA_LISTA).map((l, i) => el("div", { role: "option", id: `${id}-${i}`, class: "ln-achada", "aria-selected": String(i === marcado),
      // `mousedown`: o clique vale antes de o campo perder o foco.
      onmousedown: (e) => { e.preventDefault(); escolher(l); } },
    el("span", {}, el("b", {}, fmtNumero(l.numero)), el("small", {}, detalhe(l))),
    l.valor_mensal != null ? el("small", {}, porMes(l.valor_mensal)) : null)));
    lista.hidden = !aberta || !achadas.length;
    busca.setAttribute("aria-expanded", String(!lista.hidden));
    if (lista.hidden) busca.removeAttribute("aria-activedescendant");
    else busca.setAttribute("aria-activedescendant", `${id}-${marcado}`);
    posta.replaceChildren(...(escolhida ? [el("div", { class: "ln-cartao" }, el("span", { class: "ativos-miniatura", html: icon("chip", 20) }),
      el("div", {}, el("b", {}, fmtNumero(escolhida.numero)), el("small", { class: "muted" }, detalhe(escolhida))),
      el("button", { type: "button", class: "btn text small", onclick: () => { escolhida = null; desenhar(); busca.focus(); } }, t("Tirar")))] : []));
    const total = livres.length;
    ajuda.textContent = !total ? t("Nenhuma linha guardada. Cadastre em Linhas.")
      : busca.value.trim() ? (achadas.length ? t("{n} de {total} linhas livres", { n: achadas.length, total }) : t("Nenhuma linha livre com esse texto."))
        : achadas.length > NA_LISTA && aberta ? t("Mostrando {n} de {total}. Digite para achar a linha.", { n: NA_LISTA, total: achadas.length })
          : t("Só aparecem linhas que não estão em nenhum aparelho.");
  }
  const abrir = () => { aberta = true; desenhar(); };
  function fechar() { aberta = false; marcado = 0; desenhar(); }
  busca.addEventListener("input", () => { marcado = 0; abrir(); });
  busca.addEventListener("click", abrir);
  busca.addEventListener("blur", fechar);
  busca.addEventListener("keydown", (e) => {
    const quantas = Math.min(achadas.length, NA_LISTA);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!aberta) { abrir(); return; }
      if (quantas) marcado = (marcado + (e.key === "ArrowDown" ? 1 : quantas - 1)) % quantas;
      desenhar();
      lista.children[marcado]?.scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter") {
      e.preventDefault(); // Não salva o cadastro sem querer.
      if (aberta && quantas) escolher(achadas[marcado]);
    } else if (e.key === "Escape" && aberta) { e.stopPropagation(); fechar(); }
  });
  desenhar();
  return {
    corpo: el("div", { class: "field ln-escolha" }, posta, busca, lista, ajuda),
    /** Grava se mudou. */
    salvar: async (ativoId) => {
      const novo = escolhida?.id ?? null;
      if (novo !== (atual?.id ?? null)) await colocar(ativoId, novo);
    },
  };
}

export async function trocarLinha(ativo, aoConcluir) {
  let escolha;
  try { escolha = await escolhaDeLinha(ativo.smartphone?.linha); }
  catch (e) { mostrarErro(e, t("carregar as linhas")); return; }
  dialog({ title: ativo.smartphone?.linha ? t("Trocar linha") : t("Colocar linha"),
    body: el("div", {}, escolha.corpo,
      ativo.smartphone?.linha ? el("p", { class: "muted" }, t("A linha que sair daqui fica guardada, pronta para outro aparelho.")) : null),
    actions: [{ label: t("Cancelar"), variant: "text" }, { label: t("Salvar"), variant: "filled", onClick: async (close) => {
      try { await escolha.salvar(ativo.id); close(); aoConcluir(); }
      catch (e) { mostrarErro(e, t("trocar a linha")); }
    } }] });
}

/** O cartão da ficha do aparelho. */
export function cartaoDaLinha(ativo, recarregar) {
  const l = ativo.smartphone?.linha;
  const pode = state.podeEditar("ativos") && ativo.status !== "descartado";
  return el("section", { class: "card dv-cartao" },
    el("div", { class: "dv-cab" }, el("h2", {}, t("Linha neste aparelho")),
      l ? el("a", { class: "fa-link", href: `#/linhas?busca=${l.numero}` }, t("Ver linha")) : null),
    l ? el("div", { class: "ln-cartao" }, el("span", { class: "ativos-miniatura", html: icon("chip", 20) }),
      el("div", {}, el("b", {}, fmtNumero(l.numero)),
        el("small", { class: "muted" }, [l.operadora, l.plano, l.desde ? t("desde {data}", { data: diaMesAno(l.desde) }) : null].filter(Boolean).join(" · "))),
      l.valor_mensal != null ? el("strong", {}, porMes(l.valor_mensal)) : null)
      : el("div", { class: "ln-cartao" }, el("div", { class: "muted" }, t("Sem linha.")),
        pode ? el("button", { type: "button", class: "btn outline small", onclick: () => trocarLinha(ativo, recarregar) }, t("Colocar linha")) : null));
}

// ---------------------------------------------------------------------------
// Tela
// ---------------------------------------------------------------------------
export async function renderLinhas(root) {
  ctx.setTitle(t("Linhas"));
  const consulta = new URLSearchParams(location.hash.split("?")[1] || "");
  if (consulta.has("busca") || consulta.has("situacao")) history.replaceState(null, "", "#/linhas");
  let situacao = consulta.get("situacao") === "sem_uso" ? "sem_uso" : "", pagina = 1, operadora = "", pedido = 0, espera;
  const podeEditar = state.podeEditar("ativos");
  const nova = () => abrirLinha(null, () => { pagina = 1; carregarOperadoras(); carregar(); });
  // Só quem importa carrega o assistente da planilha.
  const importar = async () => (await import("./importar_ativos.js")).importarLinhas(() => { pagina = 1; carregarOperadoras(); carregar(); });
  ctx.setFab(podeEditar ? { label: t("Nova linha"), icon: "add", onClick: nova } : null);

  const busca = el("input", { type: "search", value: consulta.get("busca") ? fmtNumero(consulta.get("busca")) : "",
    placeholder: t("Número, chip, aparelho ou pessoa"), "aria-label": t("Buscar linhas"),
    oninput: () => { clearTimeout(espera); espera = setTimeout(() => { pagina = 1; carregar(); }, 250); } });
  const seletor = el("select", { class: "ln-operadora", "aria-label": t("Operadora"), hidden: true, onchange: (e) => { operadora = e.target.value; pagina = 1; carregar(); } });
  const filtros = () => ({ situacao: situacao || undefined, operadora: operadora || undefined, search: busca.value.trim() || undefined });

  async function carregarOperadoras() {
    const nomes = await api.get("/linhas/operadoras").catch(() => []);
    if (!nomes.includes(operadora)) operadora = "";
    seletor.replaceChildren(el("option", { value: "" }, t("Todas as operadoras")), ...nomes.map((n) => el("option", { value: n }, n)));
    seletor.value = operadora;
    seletor.hidden = nomes.length < 2;
  }

  async function exportar(formato) {
    try {
      const query = new URLSearchParams(Object.entries({ formato, ...filtros() }).filter(([, v]) => v));
      const a = el("a", { href: await api.blob(`/linhas/exportar?${query}`), download: `linhas.${formato}` });
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    } catch (e) { mostrarErro(e, t("exportar as linhas")); }
  }

  const numeros = el("div", { class: "fn-numeros ln-numeros" });
  const abas = el("div", { class: "ativos-abas", role: "group", "aria-label": t("Situação") });
  const lista = el("div", {}, skeleton(5));
  root.replaceChildren(
    topo(t("Linhas"), t("Números e chips da empresa"),
      state.isAdmin ? el("button", { type: "button", class: "btn outline", html: icon("upload", 18) + " " + t("Importar"), onclick: importar }) : null,
      el("button", { type: "button", class: "btn outline", "aria-haspopup": "menu", html: icon("download", 18) + " " + t("Exportar"),
        onclick: (e) => menuDeAcoes(e.currentTarget, [[t("Planilha (CSV)"), "grade", () => exportar("csv")], ["PDF", "doc", () => exportar("pdf")]]) }),
      podeEditar ? el("button", { type: "button", class: "btn filled ln-nova", html: icon("add", 18) + " " + t("Nova linha"), onclick: nova }) : null),
    numeros, abas,
    el("div", { class: "ativos-filtros" }, el("label", { class: "ativos-busca" }, el("span", { html: icon("search", 18), "aria-hidden": "true" }), busca), seletor),
    lista);

  function desenharNumeros(r) {
    const cartao = (rotulo, valor, aviso) => el("div", { class: `card${aviso ? " aviso" : ""}` }, el("span", {}, rotulo), el("b", {}, valor));
    numeros.replaceChildren(cartao(t("Linhas"), String(r.total)), cartao(t("Em uso"), String(r.em_uso)), cartao(t("Custo por mês"), fmtMoney(r.custo)),
      cartao(t("Pagas sem ninguém usando"), r.sem_uso ? [r.sem_uso, r.custo_sem_uso ? porMes(r.custo_sem_uso) : null].filter(Boolean).join(" · ") : "0", r.sem_uso > 0));
  }

  function desenharAbas(q) {
    abas.replaceChildren(...[["", t("Todas"), q.todas], ["em_uso", t("Em uso"), q.em_uso], ["sem_uso", t("Sem uso"), q.sem_uso]].map(([chave, rotulo, n]) =>
      el("button", { type: "button", class: `ativos-aba${situacao === chave ? " ativa" : ""}`, "aria-pressed": String(situacao === chave),
        onclick: () => { situacao = chave; pagina = 1; carregar(); } }, rotulo, el("span", { class: "ativos-aba-qtd" }, String(n)))));
  }

  const acoes = (botao, l) => menuDeAcoes(botao, [
    l.aparelho && [t("Abrir aparelho"), "celular", () => { location.hash = `#/ativos?id=${l.aparelho.id}`; }],
    podeEditar && [t("Editar"), "edit", () => abrirLinha(l, () => { carregarOperadoras(); carregar(); })],
    podeEditar && l.aparelho && [t("Tirar do aparelho"), "logout", () => tirar(l)],
    state.podeApagar("ativos") && [t("Excluir linha"), "trash", () => excluir(l), true],
  ]);

  async function tirar(l) {
    if (!await confirmSheet(t("Tirar do aparelho"), t("A linha {numero} sai do {aparelho} e fica guardada, pronta para outro.", { numero: fmtNumero(l.numero), aparelho: l.aparelho.codigo }),
      { confirmLabel: t("Tirar"), danger: false })) return;
    try { await colocar(l.aparelho.id, null); toast(t("Linha guardada")); carregar(); }
    catch (e) { mostrarErro(e, t("tirar a linha")); }
  }
  async function excluir(l) {
    if (!await confirmSheet(t("Excluir linha"), t("Excluir a linha {numero}? Use quando ela for cancelada na operadora.", { numero: fmtNumero(l.numero) }), { confirmLabel: t("Excluir") })) return;
    try { await api.del(`/linhas/${l.id}`); toast(t("Linha excluída")); carregarOperadoras(); carregar(); }
    catch (e) { mostrarErro(e, t("excluir a linha")); }
  }

  function linhaDaTabela(l) {
    const temAcao = l.aparelho || podeEditar || state.podeApagar("ativos");
    const semPessoa = !l.aparelho ? (l.desde ? t("Guardada desde {data}", { data: diaMesAno(l.desde) }) : "")
      : l.em_uso ? l.departamento : t("Aparelho: {situacao}", { situacao: (STATUS_LABEL[l.aparelho.status] || l.aparelho.status).toLowerCase() });
    return el("tr", {},
      el("td", { class: "ln-n" }, duas(fmtNumero(l.numero), l.chip_final ? t("Chip final {n}", { n: l.chip_final }) : "", "ln-forte")),
      el("td", { class: "ln-op" }, duas(l.operadora, l.plano)),
      el("td", { class: "ln-valor" }, l.valor_mensal == null ? "—" : fmtMoney(l.valor_mensal)),
      el("td", { class: "ln-ap" }, l.aparelho ? el("div", { class: "ativos-duas-linhas" }, el("a", { class: "fa-link", href: `#/ativos?id=${l.aparelho.id}` }, l.aparelho.codigo),
        el("small", { class: "muted" }, l.aparelho.nome)) : el("span", { class: "muted" }, t("Sem aparelho"))),
      el("td", { class: "ln-quem" }, el("div", { class: "ativos-pessoa" },
        l.com_quem ? el("span", { class: "ativos-avatar", "aria-hidden": "true" }, iniciais(l.com_quem)) : null, duas(l.com_quem || "—", semPessoa))),
      el("td", { class: "ln-sit" }, el("span", { class: `ac-et ${l.em_uso ? "satelite" : "mudou"}` }, l.em_uso ? t("Em uso") : t("Sem uso"))),
      el("td", { class: "actions" }, temAcao ? el("button", { type: "button", class: "iconbtn ativos-kebab", title: t("Ações"), "aria-haspopup": "menu",
        "aria-label": t("Ações de {patrimonio}", { patrimonio: fmtNumero(l.numero) }), html: icon("dotsV", 18), onclick: (e) => acoes(e.currentTarget, l) }) : null));
  }

  async function carregar() {
    const meu = ++pedido;
    let r;
    try { r = await api.get("/linhas", { ...filtros(), page: pagina, size: POR_PAGINA }); }
    catch (e) {
      if (meu === pedido && root.isConnected) lista.replaceChildren(emptyState("chip", t("Não foi possível carregar"), tServidor(e.message)));
      return;
    }
    if (meu !== pedido || !lista.isConnected) return;
    // A última da página saiu: volta para a anterior.
    if (!r.items.length && r.total && pagina > 1) { pagina = Math.ceil(r.total / POR_PAGINA); carregar(); return; }
    desenharNumeros(r.resumo);
    desenharAbas(r.abas);
    if (!r.items.length) {
      lista.replaceChildren(r.resumo.total ? emptyState("search", t("Nenhuma linha encontrada"), t("Ajuste a busca ou os filtros."))
        : emptyState("chip", t("Nenhuma linha ainda"), podeEditar ? t("Clique em Nova linha para cadastrar a primeira.") : t("As linhas da empresa aparecem aqui.")));
      return;
    }
    const inicio = (pagina - 1) * POR_PAGINA + 1;
    const mudar = (n) => { pagina = n; carregar(); };
    lista.replaceChildren(el("div", { class: "table-wrap" }, el("div", { class: "ativos-rolagem" }, el("table", { class: "data ativos-tabela ln-lista" },
      el("thead", {}, el("tr", {}, ...[t("Número"), t("Operadora e plano"), t("Por mês"), t("Aparelho"), t("Com quem está"), t("Situação")].map((c) => el("th", { scope: "col" }, c)),
        el("th", { class: "actions", "aria-label": t("Ações") }))),
      el("tbody", {}, ...r.items.map(linhaDaTabela)))),
    el("div", { class: "ativos-paginacao" }, el("span", { role: "status" }, t("Mostrando {inicio}–{fim} de {total}", { inicio, fim: inicio + r.items.length - 1, total: r.total })),
      el("span", { class: "spacer" }),
      r.total > POR_PAGINA ? el("nav", { class: "ativos-paginas", "aria-label": t("Páginas") },
        el("button", { type: "button", class: "iconbtn", disabled: pagina <= 1 || null, "aria-label": t("Página anterior"), onclick: () => mudar(pagina - 1), html: icon("chevL", 18) }),
        el("span", { class: "ativos-pagina atual" }, String(pagina)),
        el("button", { type: "button", class: "iconbtn", disabled: pagina * POR_PAGINA >= r.total || null, "aria-label": t("Próxima página"), onclick: () => mudar(pagina + 1), html: icon("chevR", 18) })) : null)));
  }

  carregarOperadoras();
  await carregar();
}
