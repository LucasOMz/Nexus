import { api } from "../api.js";
import { ctx } from "../context.js";
import { ROTULO_INVENTARIO, state } from "../state.js";
import { confirmSheet, dialog, el, fmtDate, fmtMoney, icon, mostrarErro, skeleton, toast } from "../ui.js";
import { abrirDetalhes } from "./ativo_detalhes.js";
import { precisaListaDelegada } from "./ativos_delegados.js";
import { ehDeInventario } from "../niveis.js";
import { LOCALE_NUMEROS, plural, t, tServidor } from "../idioma.js";

const ROTA = "/painel-gestor";
const numero = new Intl.NumberFormat(LOCALE_NUMEROS);
const titulos = {
  coleta: [t("Cobertura de coleta"), "ativos"],
  responsavel: [t("Ativos sem responsável"), "user"],
  termos: [t("Termos pendentes"), "contract"],
  alertas: [t("Alertas operacionais"), "bell"],
  garantias: [t("Garantias a vencer"), "shield"],
  contratos: [t("Contratos a vencer"), "contract"],
};
const motivosColeta = {
  atrasada: t("Coleta atrasada"),
  nunca: t("Nunca coletou"),
  sem_agente: t("Sem agente vinculado"),
};
const sessoes = new Map();
const PERIODOS = [[7, t("Últimos 7 dias")], [30, t("Últimos 30 dias")], [90, t("Últimos 90 dias")]];
const CHAVE_PERIODO = "nexus.painel-gestor.periodo";

function periodoSalvo() {
  try { const v = Number(localStorage.getItem(CHAVE_PERIODO)); return [7, 30, 90].includes(v) ? v : 30; }
  catch { return 30; }
}

/** "R$ 1,84 mi", "R$ 18,4 mil", "R$ 9.820": curto para caber no cartão. */
function reaisCurto(v) {
  const n = Number(v) || 0;
  const fmt = (x, casas) => x.toLocaleString(LOCALE_NUMEROS, { minimumFractionDigits: casas, maximumFractionDigits: casas });
  if (Math.abs(n) >= 1e6) return `R$ ${fmt(n / 1e6, 2)} ${t("mi")}`;
  if (Math.abs(n) >= 1e4) return `R$ ${fmt(n / 1e3, n >= 1e5 ? 0 : 1)} ${t("mil")}`;
  return fmtMoney(n).replace(/[.,]00$/, "");
}

function filtrosVazios() {
  return { departamento_id: null, categoria_id: null, dominio: null };
}

function dadosLocais() {
  const id = state.user?.id;
  if (!sessoes.has(id)) sessoes.set(id, { filtros: filtrosVazios(), visaoId: null, carregado: false });
  return sessoes.get(id);
}

function chavePreferencia() {
  return "nexus.painel-gestor.visao." + state.user?.id;
}

function guardarPreferencia(id) {
  try {
    if (id) localStorage.setItem(chavePreferencia(), String(id));
    else localStorage.removeItem(chavePreferencia());
  } catch { /* armazenamento indisponível */ }
}

function restaurarPreferencia() {
  try { return Number(localStorage.getItem(chavePreferencia())); }
  catch { return 0; }
}

function fmtData(v) {
  if (!v) return "—";
  return v.length === 10 ? v.split("-").reverse().join("/") : fmtDate(v, true);
}

export async function renderPainelGestor(root) {
  const sessao = dadosLocais();
  let visoes = [];
  let plantas = [];
  let opcoes = {};
  let consultaAtual = 0;
  let filtros = { ...sessao.filtros };
  let resumo;
  root.replaceChildren(skeleton(4));

  try {
    [visoes, plantas] = await Promise.all([
      api.get(ROTA + "/visoes"), state.acessaTodasPlantas ? api.get("/plantas/opcoes") : [],
    ]);
    if (!root.isConnected) return;
    if (!sessao.carregado) {
      sessao.carregado = true;
      const salva = visoes.find(v => v.id === restaurarPreferencia());
      if (salva && aplicarVisao(salva)) return;
    }
    opcoes = await api.get(ROTA + "/opcoes");
    if (!root.isConnected) return;
  } catch (erro) {
    root.replaceChildren(el("p", { class: "text-error", role: "alert" }, erro.message));
    return;
  }
  const bloco = el("div");
  const feedback = el("p", { class: "muted gestor-status", role: "status" });
  const titulo = el("h1", { class: "page-title", tabindex: "-1" }, t("Painel do gestor"));
  const inventario = filtros.dominio;
  const subtitulo = el("p", { class: "page-sub" }, inventario === "impressora"
    ? t("Saúde do inventário de impressoras · o que precisa da sua decisão esta semana")
    : inventario === "smartphone" ? t("Saúde do inventário de smartphones · o que precisa da sua decisão esta semana")
    : inventario === "infra" ? t("Saúde do inventário de infraestrutura · o que precisa da sua decisão esta semana")
    : inventario === "ti" ? t("Saúde do inventário de computadores · o que precisa da sua decisão esta semana")
    : t("Saúde dos inventários · o que precisa da sua decisão esta semana"));
  let periodo = periodoSalvo();
  const seletorPeriodo = el("label", { class: "btn outline gw-periodo" }, el("span", { html: icon("calendario", 18) }),
    el("select", { "aria-label": t("Período"), onchange: (e) => {
      periodo = Number(e.target.value);
      try { localStorage.setItem(CHAVE_PERIODO, String(periodo)); } catch { /* sem armazenamento */ }
      void atualizarResumo();
    } }, ...PERIODOS.map(([v, r]) => el("option", { value: v, selected: v === periodo || null }, r))));
  const enviar = el("button", { type: "button", class: "btn filled", html: icon("email", 18) + " " + t("Enviar resumo por e-mail"),
    onclick: enviarResumo });
  const acoesTopo = el("div", { class: "gw-topo-acoes" }, seletorPeriodo, enviar);
  const topo = el("div", { class: "gw-topo" }, el("div", {}, titulo, subtitulo), acoesTopo);
  const filtrosVisuais = el("div", { class: "gestor-filtros" });
  const expor = el("div", { class: "gestor-conteudo" });
  const selecionarVisao = el("select", { id: "gestor-visao", onchange: trocarVisao });
  const apagar = el("button", { type: "button", class: "btn text", onclick: apagarVisao }, t("Excluir visão"));
  const salvar = el("button", { type: "button", class: "btn outline", onclick: salvarVisao }, t("Salvar visão"));
  const acoes = el("div", { class: "row gestor-acoes" },
    el("div", { class: "field" }, el("label", { for: "gestor-visao" }, t("Visões salvas")), selecionarVisao), salvar, apagar);
  // Filtros e visões continuam aqui, recolhidos: o painel abre direto nos números.
  const recorte = el("details", { class: "gw-recorte" },
    el("summary", {}, el("span", { html: icon("filter", 16) }), t("Filtros e visões salvas"), el("span", { class: "gw-recorte-qtd" })),
    filtrosVisuais, acoes);
  bloco.append(topo, recorte, expor, feedback);
  root.replaceChildren(bloco);
  montarFiltros();
  montarVisoes();
  await atualizarResumo();

  function atualizarFiltro(chave, valor) {
    filtros[chave] = valor;
    sessao.filtros = { ...filtros };
    sessao.visaoId = null;
    guardarPreferencia(null);
    montarVisoes();
    void atualizarResumo();
  }

  function montarFiltros() {
    const campo = (id, titulo, opcoes, valor, alterar) => {
      const select = el("select", { id: "gestor-" + id, onchange: e => alterar(e.target.value) },
        ...opcoes.map(o => el("option", { value: o.id }, o.nome)));
      select.value = valor == null ? "" : String(valor);
      return el("div", { class: "field" }, el("label", { for: select.id }, titulo), select);
    };
    const ativos = opcoes.departamentos || [];
    const categorias = opcoes.categorias || [];
    if (!ativos.some(d => d.id === filtros.departamento_id)) filtros.departamento_id = null;
    if (!categorias.some(c => c.id === filtros.categoria_id)) filtros.categoria_id = null;
    const dominios = state.inventariosPermitidos().map(id => ({ id, nome: ROTULO_INVENTARIO[id] }));
    if (!dominios.some(d => d.id === filtros.dominio)) filtros.dominio = null;
    const planta = state.acessaTodasPlantas
      ? campo("planta", t("Planta"), [{ id: "", nome: t("Todas as plantas") }, ...plantas], state.plantaAtiva, valor => {
        sessao.filtros = { ...filtros, departamento_id: null, categoria_id: null };
        sessao.visaoId = null;
        guardarPreferencia(null);
        state.plantaAtiva = valor ? Number(valor) : null;
        ctx.rerender();
      })
      : el("div", { class: "gestor-planta-fixa" }, el("span", { class: "muted" }, t("Planta")),
        el("strong", {}, state.escopoAcesso?.nome || state.user?.planta_sigla || "—"));
    filtrosVisuais.replaceChildren(planta,
      campo("departamento", t("Departamento"), [{ id: "", nome: t("Todos") }, ...ativos],
        filtros.departamento_id, valor => atualizarFiltro("departamento_id", valor ? Number(valor) : null)),
      campo("categoria", t("Categoria"), [{ id: "", nome: t("Todas") }, ...categorias],
        filtros.categoria_id, valor => atualizarFiltro("categoria_id", valor ? Number(valor) : null)),
      campo("inventario", t("Inventário"), [{ id: "", nome: t("Todos") }, ...dominios],
        filtros.dominio, valor => atualizarFiltro("dominio", valor || null)));
    sessao.filtros = { ...filtros };
    const aplicados = [filtros.departamento_id, filtros.categoria_id, filtros.dominio].filter(v => v != null).length;
    recorte.querySelector(".gw-recorte-qtd").textContent = aplicados ? String(aplicados) : "";
    if (aplicados) recorte.open = true;
  }

  async function enviarResumo() {
    enviar.disabled = true;
    try {
      const r = await api.post(ROTA + "/resumo-email" + "?" + new URLSearchParams(
        Object.entries(filtros).filter(([, v]) => v != null && v !== "")), { dias: periodo });
      toast(t("Resumo enviado para {enviado_para}", { enviado_para: r.enviado_para }));
    } catch (erro) { mostrarErro(erro, t("enviar o resumo")); }
    finally { enviar.disabled = false; }
  }

  function montarVisoes() {
    selecionarVisao.replaceChildren(el("option", { value: "" }, t("Selecionar visão")),
      ...visoes.map(v => el("option", { value: v.id }, v.nome)));
    selecionarVisao.value = sessao.visaoId == null ? "" : String(sessao.visaoId);
    apagar.disabled = sessao.visaoId == null;
  }

  function aplicarVisao(visao) {
    filtros = { ...filtrosVazios(), departamento_id: visao.filtros.departamento_id,
      categoria_id: visao.filtros.categoria_id, dominio: visao.filtros.dominio };
    sessao.filtros = { ...filtros };
    sessao.visaoId = visao.id;
    guardarPreferencia(visao.id);
    const planta = visao.filtros.planta_id;
    if (state.acessaTodasPlantas && (planta === null || plantas.some(p => p.id === planta)) && planta !== state.plantaAtiva) {
      state.plantaAtiva = planta;
      ctx.rerender();
      return true;
    }
    return false;
  }

  function trocarVisao() {
    const visao = visoes.find(v => v.id === Number(selecionarVisao.value));
    if (visao && aplicarVisao(visao)) return;
    if (!visao) {
      sessao.visaoId = null;
      guardarPreferencia(null);
      filtros = filtrosVazios();
    }
    montarFiltros();
    montarVisoes();
    void atualizarResumo();
  }

  function salvarVisao() {
    const nome = el("input", { id: "gestor-nome-visao", maxlength: 120, required: true,
      value: visoes.find(v => v.id === sessao.visaoId)?.nome || "" });
    const enviar = el("button", { class: "btn filled", type: "submit" }, t("Salvar"));
    const form = el("form", {}, el("div", { class: "field" }, el("label", { for: nome.id }, t("Nome da visão")), nome), enviar);
    const janela = dialog({ title: t("Salvar visão"), body: form, actions: [{ label: t("Cancelar") }] });
    form.addEventListener("submit", async evento => {
      evento.preventDefault();
      enviar.disabled = true;
      try {
        const visao = await api.post(ROTA + "/visoes", { nome: nome.value, filtros });
        sessao.visaoId = visao.id;
        guardarPreferencia(visao.id);
        visoes = [...visoes.filter(v => v.id !== visao.id), visao].sort((a, b) => a.nome.localeCompare(b.nome));
        montarVisoes();
        janela.close();
        toast(t("Visão salva"));
      } catch (erro) { mostrarErro(erro, t("salvar visão")); }
      finally { enviar.disabled = false; }
    });
    nome.focus();
  }

  async function apagarVisao() {
    const id = sessao.visaoId;
    if (!id || !await confirmSheet(t("Excluir visão salva"), t("Excluir esta configuração de filtros?"))) return;
    try {
      await api.del(ROTA + "/visoes/" + id);
      if (sessao.visaoId === id) {
        sessao.visaoId = null;
        guardarPreferencia(null);
      }
      visoes = visoes.filter(v => v.id !== id);
      montarVisoes();
      toast(t("Visão excluída"));
    } catch (erro) { mostrarErro(erro, t("excluir visão")); }
  }

  async function atualizarResumo() {
    const pedido = ++consultaAtual;
    feedback.textContent = "";
    expor.replaceChildren(skeleton(3));
    try {
      const recebido = await api.get(ROTA + "/visao", { ...filtros, dias: periodo });
      if (!root.isConnected || consultaAtual !== pedido) return;
      resumo = recebido;
      mostrarResumo();
    } catch (erro) {
      if (consultaAtual === pedido) {
        feedback.textContent = erro.message;
        expor.replaceChildren();
      }
    }
  }

  function irPara(item) {
    if (item.secao) return listar(item.secao);
    if (item.filtro?.garantia) sessionStorage.setItem("filtro_garantia", item.filtro.garantia);
    if (!item.destino) return;
    if (ehDeInventario(item.destino.split("?")[0])) ctx.abrirNoInventario(filtros.dominio || state.dominio, item.destino);
    else ctx.navigate(item.destino);
  }

  function kpi({ rotulo, valor, detalhe, tom = "", onclick }) {
    return el(onclick ? "button" : "div", { class: `card gw-kpi ${tom}`, type: onclick ? "button" : null, onclick },
      el("span", { class: "gw-kpi-rotulo" }, rotulo),
      el("strong", { class: "gw-kpi-valor" }, valor),
      detalhe ? el("span", { class: "gw-kpi-detalhe" }, ...[].concat(detalhe)) : null);
  }

  function indicadores(k) {
    const cartoes = [];
    if (k.valor) {
      const locado = k.valor.locado_mensal ? ` · ${t("locado {valor}/mês", { valor: reaisCurto(k.valor.locado_mensal) })}` : "";
      cartoes.push(kpi({ rotulo: t("Valor do parque"), valor: reaisCurto(k.valor.valor_aquisicao),
        detalhe: t("valor atual {valor}", { valor: reaisCurto(k.valor.valor_atual) }) + locado,
        onclick: state.podeModulo("financeiro") ? () => ctx.navigate("financeiro") : null }));
    }
    if (k.coleta && k.coleta.total) {
      const sem = k.coleta.atrasada + k.coleta.nunca + k.coleta.sem_agente;
      cartoes.push(kpi({ rotulo: t("Cobertura da coleta"), valor: `${k.coleta.pct}%`, tom: k.coleta.pct < 90 ? "aviso" : "",
        detalhe: sem ? [el("b", {}, plural(sem, "{n} máquina", "{n} máquinas")), " " + t("sem reportar há {dias} dias", { dias: k.coleta.dias })]
          : t("todas reportaram na última semana"),
        onclick: () => listar("coleta") }));
    }
    if (k.manutencao) {
      const d = k.manutencao.delta_pct;
      cartoes.push(kpi({ rotulo: t("Custo de manutenção"), valor: reaisCurto(k.manutencao.valor),
        detalhe: d == null ? t("nos últimos {periodo} dias", { periodo: resumo.periodo })
          : [el("b", { class: d <= 0 ? "gw-bom" : "gw-ruim" }, `${d > 0 ? "+" : d < 0 ? "−" : ""}${Math.abs(d)}%`), " " + t("vs. período anterior")],
        onclick: state.podeModulo("manutencoes") ? () => ctx.navigate("manutencoes") : null }));
    }
    if (k.termos) {
      cartoes.push(kpi({ rotulo: t("Termos pendentes"), valor: numero.format(k.termos.total), tom: k.termos.parados ? "erro" : "",
        detalhe: k.termos.parados ? el("b", { class: "gw-ruim" }, t("{parados} há mais de {dias} dias", { parados: k.termos.parados, dias: k.termos.dias }))
          : k.termos.total ? t("aguardando assinatura") : t("nenhum aguardando"),
        onclick: () => listar("termos") }));
    }
    return cartoes.length ? el("div", { class: "gw-kpis" }, ...cartoes) : null;
  }

  function linhaItem(item, comBotao) {
    return el("div", { class: "gw-item" },
      el("span", { class: `gw-item-ic ${item.tom || ""}`, html: icon(item.icone || "alerta", 19) }),
      el("button", { type: "button", class: "gw-item-texto", onclick: () => irPara(item) },
        el("b", {}, tServidor(item.titulo)), el("small", {}, tServidor(item.detalhe))),
      comBotao && item.acao ? el("button", { type: "button", class: `btn ${item.primaria ? "filled" : "outline"} gw-btn`,
        onclick: () => irPara(item) }, tServidor(item.acao)) : null);
  }

  function painelLista(tituloPainel, itens, vazio, comBotao) {
    return el("section", { class: "card gw-painel" },
      el("h2", { class: "section-title" }, tituloPainel),
      itens.length ? el("div", { class: "gw-lista" }, ...itens.map(i => linhaItem(i, comBotao)))
        : el("p", { class: "gw-vazio" }, el("span", { html: icon("check", 18) }), vazio));
  }

  function painelCobertura(c) {
    const raio = 42, volta = 2 * Math.PI * raio;
    const pct = c.pct ?? 0;
    const svg = `<svg viewBox="0 0 100 100" aria-hidden="true"><circle cx="50" cy="50" r="${raio}" class="gw-anel-fundo"/>`
      + `<circle cx="50" cy="50" r="${raio}" class="gw-anel" stroke-dasharray="${(pct / 100) * volta} ${volta}" transform="rotate(-90 50 50)"/></svg>`;
    const legenda = [["recente", t("Coletando"), c.recentes, "ok"], ["atrasada", t("Coleta atrasada"), c.atrasada, "aviso"],
      ["nunca", t("Nunca coletou"), c.nunca, "erro"], ["sem_agente", t("Sem agente"), c.sem_agente, "neutro"]];
    return el("section", { class: "card gw-painel gw-cobertura" },
      el("div", { class: "gw-painel-titulo" }, el("h2", { class: "section-title" }, t("Cobertura de coleta")),
        el("button", { type: "button", class: "btn text", onclick: () => listar("coleta") }, t("Ver máquinas"))),
      el("div", { class: "gw-donut" },
        el("div", { class: "gw-anel-caixa", role: "img", "aria-label": t("{pct}% das máquinas coletando", { pct }) },
          el("div", { html: svg }), el("div", { class: "gw-anel-texto" }, el("b", {}, `${pct}%`), el("small", {}, t("{recentes} de {total}", { recentes: c.recentes, total: c.total })))),
        el("ul", { class: "gw-legenda" }, ...legenda.map(([estado, rotulo, n, tom]) => el("li", {},
          el("button", { type: "button", onclick: () => listar("coleta", 1, estado === "recente" ? "" : estado), disabled: estado === "recente" || !n },
            el("i", { class: tom }), el("span", {}, rotulo), el("b", {}, numero.format(n))))))),
      c.departamentos.length ? el("div", { class: "gw-deps" }, el("div", { class: "gw-deps-titulo" }, t("Por departamento")),
        ...c.departamentos.map(d => el("div", { class: "gw-dep" },
          el("span", {}, d.nome === "Sem departamento" ? t("Sem departamento") : d.nome),
          el("span", { class: "gw-barra" }, el("i", { class: d.pct >= 80 ? "ok" : d.pct >= 50 ? "aviso" : "erro", style: `width:${d.pct}%` })),
          el("b", {}, `${d.pct}%`)))) : null);
  }

  function mostrarResumo() {
    titulo.textContent = t("Painel do gestor");
    acoesTopo.hidden = subtitulo.hidden = recorte.hidden = false;
    feedback.textContent = t("Atualizado em {atualizado_em}", { atualizado_em: fmtDate(resumo.atualizado_em, true) });
    const k = resumo.indicadores;
    const paineis = [
      painelLista(t("Decisões pendentes"), resumo.decisoes, t("Nada esperando a sua decisão."), true),
      painelLista(t("Riscos"), resumo.riscos, t("Nenhum risco aberto neste recorte."), false),
      k.coleta && k.coleta.total ? painelCobertura(k.coleta) : null,
    ].filter(Boolean);
    expor.replaceChildren(...[indicadores(k), el("div", { class: `gw-paineis n${paineis.length}` }, ...paineis)].filter(Boolean));
  }

  async function listar(secao, pagina = 1, estado = "") {
    const pedido = ++consultaAtual;
    acoesTopo.hidden = subtitulo.hidden = recorte.hidden = true;
    titulo.textContent = secao === "coleta" ? t("Pendências de coleta") : titulos[secao][0];
    feedback.textContent = t("Carregando lista…");
    const voltar = el("button", { class: "btn text", type: "button", onclick: () => {
      consultaAtual++;
      mostrarResumo();
      titulo.focus();
    } }, t("Voltar ao painel"));
    const csv = el("button", { class: "btn outline", type: "button",
      onclick: () => baixarCsv(secao, { ...filtros, estado }) }, t("Exportar CSV"));
    const barra = el("div", { class: "row between gestor-detalhe-acoes" }, voltar, csv);
    expor.replaceChildren(barra, skeleton(2));
    try {
      const r = await api.get(ROTA + "/itens/" + secao, { ...filtros, pagina, estado });
      if (!root.isConnected || pedido !== consultaAtual) return;
      feedback.textContent = plural(r.total, "{n} registro", "{n} registros");
      const chips = el("div", { class: "row gestor-chips" },
        el("span", { class: "chip" }, state.acessaTodasPlantas
          ? (plantas.find(p => p.id === state.plantaAtiva)?.nome || t("Todas as plantas"))
          : (state.escopoAcesso?.nome || state.user?.planta_sigla || "—")),
        ...[opcoes.departamentos.find(x => x.id === filtros.departamento_id)?.nome,
          opcoes.categorias.find(x => x.id === filtros.categoria_id)?.nome,
          ROTULO_INVENTARIO[filtros.dominio] || null]
          .filter(Boolean).map(x => el("span", { class: "chip" }, x)));
      const botoesColeta = secao === "coleta" ? el("div", { class: "row gestor-chips" },
        ...[["", t("Todas as pendências")], ...Object.entries(motivosColeta)].map(([valor, rotulo]) =>
          el("button", { class: "btn " + (estado === valor ? "tonal" : "outline"), type: "button",
            "aria-pressed": String(estado === valor), onclick: () => listar(secao, 1, valor) },
          valor ? rotulo + " · " + (resumo.indicadores.coleta?.[valor] || 0) : rotulo))) : null;
      const paginacao = r.total > 25 ? el("div", { class: "row between gestor-paginacao" },
        el("button", { class: "btn outline", disabled: pagina === 1, onclick: () => listar(secao, pagina - 1, estado) }, t("Anterior")),
        el("span", {}, t("Página {pagina} de {n}", { pagina, n: Math.ceil(r.total / 25) })),
        el("button", { class: "btn outline", disabled: pagina * 25 >= r.total, onclick: () => listar(secao, pagina + 1, estado) }, t("Próxima"))) : null;
      expor.replaceChildren(barra, chips);
      if (botoesColeta) expor.append(botoesColeta);
      expor.append(tabela(secao, r.itens));
      if (paginacao) expor.append(paginacao);
    } catch (erro) {
      if (pedido === consultaAtual) {
        feedback.textContent = erro.message;
        expor.replaceChildren(voltar);
      }
    }
  }
}

async function baixarCsv(secao, filtros) {
  const qs = new URLSearchParams(Object.entries(filtros).filter(([, valor]) => valor != null && valor !== ""));
  try {
    const url = await api.blob(ROTA + "/exportar/" + secao + "?" + qs);
    el("a", { href: url, download: "nexus-" + secao + ".csv" }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (erro) { mostrarErro(erro, t("exportar lista")); }
}

function tabela(secao, linhas) {
  if (!linhas.length) return el("p", { class: "card muted" }, t("Nenhuma pendência para estes filtros."));
  const contratos = secao === "contratos";
  const ficha = state.podeModulo("ativos") && !contratos;
  const colunas = contratos ? [["numero", t("Contrato")], ["planta", t("Planta")], ["vencimento", t("Vencimento")]]
    : [["patrimonio", t("Patrimônio / série")], ["planta", t("Planta")], ["departamento", t("Departamento")]];
  const extras = {
    coleta: [["hostname", t("Hostname")], ["ultima_coleta", t("Última coleta")], ["situacao", t("Situação")]],
    responsavel: [["modelo", t("Equipamento")], ["situacao", t("Situação")]],
    termos: [["colaborador", t("Colaborador")], ["enviado_em", t("Enviado em")], ["vencimento", t("Validade")], ["situacao", t("Situação")]],
    alertas: [["situacao", t("Alerta")], ["motivo", t("Itens")], ["ultima_coleta", t("Última leitura")]],
    garantias: [["modelo", t("Equipamento")], ["vencimento", t("Vencimento")]],
  };
  colunas.push(...(extras[secao] || []));
  if (state.podeModulo("financeiro")) {
    if (contratos) colunas.push(["valor_mensal", t("Valor mensal")], ["valor_total", t("Valor total")]);
    if (secao === "garantias") colunas.push(["valor_compra", t("Valor de compra")]);
  }
  const formato = (campo, item) => {
    const valor = item[campo];
    if (campo === "patrimonio") return valor || item.numero_serie || "—";
    if (campo.startsWith("valor_")) return valor == null ? "—" : fmtMoney(valor);
    if (["vencimento", "enviado_em", "ultima_coleta"].includes(campo)) return fmtData(valor);
    if (["situacao", "motivo"].includes(campo)) return valor ? tServidor(valor) : "—";
    return valor || "—";
  };
  return el("div", { class: "card gestor-tabela" }, el("table", { class: "data" },
    el("thead", {}, el("tr", {}, ...colunas.map(([, rotulo]) => el("th", { scope: "col" }, rotulo)),
      ficha ? el("th", { scope: "col" }, t("Ficha")) : null)),
    el("tbody", {}, ...linhas.map(item => el("tr", {},
      ...colunas.map(([campo]) => el("td", {}, formato(campo, item))),
      ficha ? el("td", {}, el("button", { class: "btn text", type: "button",
        onclick: () => {
          if (precisaListaDelegada()) {
            location.hash = `#/ativos?destaque=${item.ativo_id}`;
          } else abrirDetalhes({ ...item, id: item.ativo_id });
        } }, t("Abrir ficha"))) : null)))));
}
