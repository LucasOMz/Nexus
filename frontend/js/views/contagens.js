/**
 * Conferências (inventário cíclico) — conferência física, sala por sala.
 *
 * * **quadro** — indicadores, as conferências por situação, as divergências à
 *   espera de decisão (mover, extraviado, cadastrar) e as salas atrasadas
 * * **divergências** — em tela cheia: conforme, não encontrado e não cadastrado
 *
 * A tela de divergências é o que dá sentido ao trabalho: sem ela, escanear
 * milhares de itens não prova nada a uma auditoria.
 *
 * @module views/contagens
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, confirmSheet, emptyState, skeleton, fmtDate, fmtMoneyCurto, mostrarErro } from "../ui.js";
import { loadLookups, optionsOf } from "../lookups.js";
import { abrirLeitura } from "./contagem_leitura.js";
import { abrirNovoAtivo } from "./ativos.js";

let aba = "abertas";
let busca = "";
let filtroPlanta = "";
let lookupsCache = null;
let quadro = null;

const ROTULO_STATUS = {
  aberta: "Aberta",
  em_contagem: "Em contagem",
  finalizada: "Para aprovar",
  aprovada: "Aprovada",
  cancelada: "Cancelada",
};

const ABAS = [["abertas", "Abertas"], ["aprovadas", "Aprovadas"], ["canceladas", "Canceladas"]];
const aberta = (c) => c.status === "aberta" || c.status === "em_contagem";

export async function renderContagens(root) {
  ctx.setTitle("Conferências");
  ctx.setFab(null);
  root.innerHTML = "";
  root.append(
    el("div", { class: "cf-cab" },
      el("div", {},
        el("h1", { class: "page-title" }, "Conferências"),
        el("p", { class: "page-sub" }, "Inventário cíclico: conte sala por sala, aprove e corrija o cadastro")),
      el("div", { class: "cf-acoes" },
        el("button", { type: "button", class: "btn outline", html: icon("calendario", 18) + " Agenda de conferências",
          onclick: () => abrirAgenda(root) }),
        state.canWrite ? el("button", { type: "button", class: "btn filled", html: icon("plus", 18) + " Nova conferência",
          onclick: () => abrirNova(root) }) : null)),
    el("div", { class: "cf-corpo" }, skeleton(5)),
  );
  await carregar(root);
}

async function carregar(root) {
  const corpo = root.querySelector(".cf-corpo");
  if (!corpo) return;
  try {
    quadro = await api.get("/contagens/quadro", { aba });
  } catch (e) {
    corpo.replaceChildren(el("div", { class: "card" }, emptyState("contagens", "Não foi possível abrir as conferências", e.message)));
    return;
  }
  if (!root.isConnected) return;
  desenhar(root);
}

const recarregar = (root) => carregar(root);

function desenhar(root) {
  const corpo = root.querySelector(".cf-corpo");
  const lista = el("div", { class: "card cf-lista" });
  const campoBusca = el("input", { type: "search", placeholder: "Conferência ou sala", "aria-label": "Buscar conferência ou sala",
    value: busca, oninput: () => { busca = campoBusca.value; desenharLista(root, lista); } });

  const plantas = [...new Map(quadro.linhas.filter((l) => l.planta_id).map((l) => [String(l.planta_id), l.planta])).entries()];
  const seletorPlanta = plantas.length > 1 || filtroPlanta
    ? (() => {
      const sel = el("select", { class: "kb-chip-filtro" + (filtroPlanta ? " ativo" : ""), "aria-label": "Planta",
        onchange: () => { filtroPlanta = sel.value; desenhar(root); } },
      el("option", { value: "" }, filtroPlanta ? "Planta: todas" : "+ Planta"),
      ...plantas.map(([id, nome]) => el("option", { value: id }, `Planta: ${nome}`)));
      sel.value = filtroPlanta;
      return sel;
    })()
    : null;

  corpo.replaceChildren(
    indicadores(root),
    el("div", { class: "cf-layout" },
      el("div", { class: "cf-principal" },
        el("div", { class: "cf-barra" },
          el("div", { class: "fa-abas cf-abas", role: "tablist", "aria-label": "Situação" },
            ...ABAS.map(([chave, rotulo]) => el("button", {
              type: "button", role: "tab", class: aba === chave ? "on" : null, "aria-selected": String(aba === chave),
              onclick: () => { aba = chave; carregar(root); },
              html: `${rotulo} <em>${quadro.contagens[chave] ?? 0}</em>`,
            }))),
          el("div", { class: "cf-barra-direita" }, seletorPlanta,
            el("label", { class: "ativos-busca cf-busca" }, el("span", { html: icon("search", 18) }), campoBusca))),
        lista),
      el("aside", { class: "cf-lateral" }, painelDivergencias(root), painelAtrasadas(root))),
  );
  desenharLista(root, lista);
}

// ---------------------------------------------------------------------------
// Indicadores
// ---------------------------------------------------------------------------
function indicador(rotulo, valor, sub, tom = "") {
  return el("div", { class: "card mon-kpi " + tom },
    el("div", { class: "mon-kpi-rotulo" }, rotulo),
    el("div", { class: "mon-kpi-valor" }, valor),
    el("div", { class: "mon-kpi-sub" }, ...[sub].flat()));
}

function indicadores(root) {
  const k = quadro.kpis;
  const ac = k.acuracidade;
  const pct = (v) => `${v.toLocaleString("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`;
  const delta = ac.delta == null ? null
    : el("span", {}, el("b", { class: ac.delta >= 0 ? "cf-sobe" : "cf-desce" },
      `${ac.delta >= 0 ? "+" : "−"}${Math.abs(ac.delta).toLocaleString("pt-BR")} pt`), " no trimestre");
  const andamento = k.andamento.por_planta.map((p) => p.nome ? `${p.quantidade} em ${p.nome}` : `${p.quantidade} sem planta`)
    .join(" · ") || "nenhuma em leitura";
  const primeira = k.aprovacao.primeira;
  const atrasadas = k.atrasadas;
  const kpiAprovacao = indicador("Aguardando aprovação", String(k.aprovacao.total),
    primeira ? `${primeira.titulo} · ${plural(primeira.divergencias, "divergência", "divergências")}` : "nada à espera",
    k.aprovacao.total ? "aviso" : "");
  if (primeira) tornarClicavel(kpiAprovacao, () => abrirConferencia(root, quadro.linhas.find((l) => l.id === primeira.id) || { id: primeira.id }));
  const kpiAtrasadas = indicador(`Salas sem conferir há 90 dias`, String(atrasadas.total),
    atrasadas.alto_valor ? el("span", { class: "cf-alerta" }, `${atrasadas.alto_valor} com ativos de alto valor`)
      : atrasadas.total ? "fora do ciclo de 90 dias" : "todas em dia", atrasadas.total ? "erro" : "");
  if (atrasadas.total) tornarClicavel(kpiAtrasadas, () => abrirAgenda(root));
  return el("div", { class: "mon-kpis cf-kpis" },
    indicador("Acuracidade do inventário", ac.pct == null ? "—" : pct(ac.pct),
      ac.pct == null ? "aprove uma conferência para medir" : delta || `${plural(ac.conferencias, "conferência", "conferências")} em 90 dias`),
    indicador("Em andamento", String(k.andamento.total), andamento),
    kpiAprovacao,
    kpiAtrasadas);
}

function tornarClicavel(cartao, acao) {
  cartao.classList.add("ct-kpi-filtro");
  cartao.tabIndex = 0;
  cartao.setAttribute("role", "button");
  cartao.addEventListener("click", acao);
  cartao.addEventListener("keydown", (ev) => { if (["Enter", " "].includes(ev.key)) { ev.preventDefault(); acao(); } });
}

const plural = (n, um, varios) => `${n} ${n === 1 ? um : varios}`;

// ---------------------------------------------------------------------------
// Lista
// ---------------------------------------------------------------------------
function desenharLista(root, lista) {
  const termo = busca.trim().toLowerCase();
  const linhas = quadro.linhas.filter((l) => (!filtroPlanta || String(l.planta_id) === filtroPlanta)
    && (!termo || `${l.titulo} ${l.nome} ${l.sub}`.toLowerCase().includes(termo)));
  if (!linhas.length) {
    lista.replaceChildren(emptyState("contagens",
      termo || filtroPlanta ? "Nada encontrado" : aba === "abertas" ? "Nenhuma conferência aberta" : `Nenhuma conferência ${aba === "aprovadas" ? "aprovada" : "cancelada"}`,
      termo || filtroPlanta ? "Ajuste a busca ou o filtro de planta."
        : aba === "abertas" ? "Abra uma conferência para contar uma sala — ou agende as próximas." : ""));
    return;
  }
  lista.replaceChildren(
    ...linhas.map((l) => linha(root, l)),
    el("div", { class: "cf-rodape" },
      el("span", {}, "Uma conferência finalizada só altera o cadastro depois de aprovada"),
      aba === "abertas" ? el("button", { type: "button", class: "btn text small", onclick: () => { aba = "aprovadas"; carregar(root); } }, "Ver aprovadas") : null));
}

function quando(l) {
  const hoje = new Date(); hoje.setHours(0, 0, 0, 0);
  const dia = (iso) => { const d = new Date(iso); d.setHours(0, 0, 0, 0); return Math.round((hoje - d) / 86400000); };
  const hora = (iso) => new Date(iso).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  const relativo = (iso, verbo) => {
    const horas = (Date.now() - new Date(iso)) / 3600000;
    if (horas < 1) return `${verbo} agora há pouco`;
    if (horas < 12) return `${verbo} há ${Math.floor(horas)} h`;
    const d = dia(iso);
    return d === 0 ? `${verbo} hoje ${hora(iso)}` : d === 1 ? `${verbo} ontem` : `${verbo} em ${fmtDate(iso)}`;
  };
  if (l.status === "finalizada" && l.finalizada_em) return relativo(l.finalizada_em, "finalizada");
  if (l.status === "aprovada" && l.aprovada_em) return relativo(l.aprovada_em, "aprovada");
  if (l.status === "cancelada") return `aberta em ${fmtDate(l.aberta_em)}`;
  if (l.inicio) {
    const d = dia(l.inicio);
    return d === 0 ? `começou hoje ${hora(l.inicio)}` : d === 1 ? "começou ontem" : `começou em ${fmtDate(l.inicio)}`;
  }
  if (l.agendada_para) {
    const [a, m, d] = l.agendada_para.split("-");
    return `agendada p/ ${d}/${m}${Number(a) !== new Date().getFullYear() ? `/${a}` : ""}`;
  }
  return relativo(l.aberta_em, "aberta");
}

function linha(root, l) {
  const total = l.esperados || 0;
  const ok = total ? Math.min(100, (l.conferidos / total) * 100) : 0;
  const div = total ? Math.min(100 - ok, (l.divergencias / total) * 100) : 0;
  const tom = { finalizada: "aviso", em_contagem: "info", aberta: "neutro", aprovada: "ok", cancelada: "neutro" }[l.status];
  const agendadaFutura = l.status === "aberta" && l.agendada_para && new Date(`${l.agendada_para}T23:59`) > new Date();
  const acao = l.status === "finalizada" && quadro.pode_aprovar
    ? el("button", { type: "button", class: "btn filled", onclick: (ev) => { ev.stopPropagation(); aprovar(l, root); } }, "Aprovar")
    : el("button", { type: "button", class: "btn outline", onclick: (ev) => { ev.stopPropagation(); abrirConferencia(root, l); } }, "Abrir");
  return el("div", { class: "cf-linha", tabindex: "0", role: "button", "aria-label": `Abrir ${l.titulo}`,
    onclick: () => abrirConferencia(root, l),
    onkeydown: (ev) => { if (ev.key === "Enter" && ev.target === ev.currentTarget) abrirConferencia(root, l); } },
  el("div", { class: "cf-linha-nome" }, el("b", {}, l.titulo), el("span", {}, l.sub)),
  el("span", { class: `cf-status ${tom}` }, agendadaFutura ? "Agendada" : ROTULO_STATUS[l.status] || l.status),
  el("div", { class: "cf-progresso" },
    el("div", { class: "cf-barra-prog", role: "progressbar", "aria-valuenow": String(Math.round(ok)), "aria-valuemin": "0", "aria-valuemax": "100",
      "aria-label": "Conferidos" },
    el("span", { class: "ok", style: `width:${ok}%` }), el("span", { class: "div", style: `width:${div}%` })),
    el("span", {}, `${l.conferidos} de ${total} conferido${total === 1 ? "" : "s"}`,
      l.divergencias ? el("b", { class: "cf-div" }, ` · ${plural(l.divergencias, "divergência", "divergências")}`) : null,
      l.baixados ? ` · ${l.baixados} baixado${l.baixados === 1 ? "" : "s"}` : null)),
  el("span", { class: "cf-quando" }, quando(l)),
  acao);
}

// ---------------------------------------------------------------------------
// Detalhe de uma conferência: tudo o que dá para fazer com ela.
// ---------------------------------------------------------------------------
async function abrirConferencia(root, l) {
  let c;
  try { c = await api.get(`/contagens/${l.id}`); } catch (e) { mostrarErro(e); return; }
  const titulo = l.titulo || c.nome;
  const botoes = [];
  if (aberta(c) && state.canWrite) {
    botoes.push(el("button", { type: "button", class: "btn filled", html: icon("scanner", 17) + " Ler equipamentos",
      onclick: () => { fecharTudo(); iniciarLeitura(c, root); } }));
    botoes.push(el("button", { type: "button", class: "btn outline", html: icon("check", 17) + " Finalizar leitura",
      onclick: () => { fecharTudo(); finalizar(c, root); } }));
  }
  if (c.status === "finalizada" && quadro.pode_aprovar) {
    botoes.push(el("button", { type: "button", class: "btn filled", html: icon("check", 17) + " Aprovar",
      onclick: () => { fecharTudo(); aprovar({ ...l, nome: c.nome }, root); } }));
  }
  botoes.push(el("button", { type: "button", class: "btn outline", html: icon("relatorios", 17) + " Divergências",
    onclick: () => { fecharTudo(); verDivergencias(c.id); } }));
  if ((aberta(c) || c.status === "finalizada") && state.canWrite) {
    botoes.push(el("button", { type: "button", class: "btn text", onclick: () => { fecharTudo(); cancelar(c, root); } }, "Cancelar conferência"));
  }
  const total = c.esperados || 0;
  const d = dialog({
    title: titulo,
    body: el("div", { class: "cf-detalhe" },
      el("p", { class: "muted", style: "margin:0 0 12px" }, [l.sub, c.nome !== titulo ? c.nome : null].filter(Boolean).join(" · ")),
      el("div", { class: "cf-detalhe-num" },
        el("div", {}, el("b", {}, String(c.lidos || 0)), el("span", {}, "leituras")),
        el("div", {}, el("b", {}, String(total)), el("span", {}, "esperados")),
        el("div", {}, el("b", {}, String(l.divergencias ?? 0)), el("span", {}, "divergências"))),
      el("p", { class: "muted", style: "margin:12px 0" }, `${ROTULO_STATUS[c.status] || c.status} · ${quando({ ...l, ...c })}`),
      el("div", { class: "cf-detalhe-acoes" }, ...botoes)),
    actions: [{ label: "Fechar", variant: "text" }],
  });
  function fecharTudo() {
    d.close();
  }
}

// ---------------------------------------------------------------------------
// Divergências para aprovar
// ---------------------------------------------------------------------------
function itemDivergencia(root, dv) {
  if (dv.tipo === "fora") {
    return el("div", { class: "cf-item" },
      el("span", { class: "cf-ico aviso", html: icon("mapPin", 18) }),
      el("div", { class: "cf-item-texto" }, el("b", {}, `${dv.patrimonio} · fora do lugar`),
        el("span", {}, `cadastro: ${dv.cadastro} · lido no ${dv.lido}`)),
      dv.pode_mover && state.canWrite ? el("button", { type: "button", class: "btn outline small", onclick: () => mover(root, dv) }, "Mover") : null);
  }
  if (dv.tipo === "ausente") {
    return el("div", { class: "cf-item" },
      el("span", { class: "cf-ico erro", html: icon("semSinal", 18) }),
      el("div", { class: "cf-item-texto" }, el("b", {}, `${dv.patrimonio} · não encontrado`),
        el("span", {}, dv.extraviado ? `marcado como extraviado · baixa na aprovação` : `esperado no ${dv.esperado}`)),
      state.canWrite ? el("button", { type: "button", class: "btn outline small" + (dv.extraviado ? " on" : ""),
        "aria-pressed": String(dv.extraviado), onclick: () => extraviar(root, dv) }, dv.extraviado ? "Desfazer" : "Extraviado") : null);
  }
  return el("div", { class: "cf-item" },
    el("span", { class: "cf-ico info", html: icon("plus", 18) }),
    el("div", { class: "cf-item-texto" }, el("b", {}, `${plural(dv.quantidade, "item sem cadastro", "itens sem cadastro")}`),
      el("span", {}, `etiquetas lidas sem patrimônio · ${dv.lido}`)),
    state.canWrite ? el("button", { type: "button", class: "btn outline small", onclick: () => cadastrar(root, dv) }, "Cadastrar") : null);
}

function painelDivergencias(root) {
  const itens = quadro.divergencias;
  return el("section", { class: "card ct-painel cf-painel" },
    el("div", { class: "cf-painel-topo" }, el("h2", { class: "ct-painel-titulo" }, "Divergências para aprovar"),
      itens.length > 3 ? el("button", { type: "button", class: "btn text small", onclick: () => todasDivergencias(root) }, "Ver todas") : null),
    itens.length ? el("div", { class: "cf-itens" }, ...itens.slice(0, 3).map((dv) => itemDivergencia(root, dv)))
      : el("p", { class: "muted cf-vazio" }, "Nenhuma conferência finalizada à espera de decisão."));
}

function todasDivergencias(root) {
  dialog({
    title: "Divergências para aprovar",
    wide: true,
    body: el("div", { class: "cf-itens" }, ...quadro.divergencias.map((dv) => itemDivergencia(root, dv))),
    actions: [{ label: "Fechar", variant: "text" }],
  });
}

async function mover(root, dv) {
  try {
    const r = await api.post(`/contagens/${dv.contagem_id}/corrigir-local/${dv.ativo_id}`, {});
    toast(`${dv.patrimonio} agora consta em ${r.localizacao || dv.lido}`);
    fecharDialogos();
    await recarregar(root);
  } catch (e) { mostrarErro(e, "mover o equipamento"); }
}

async function extraviar(root, dv) {
  try {
    await api.post(`/contagens/${dv.contagem_id}/extraviado/${dv.ativo_id}`, { extraviado: !dv.extraviado });
    toast(dv.extraviado ? `${dv.patrimonio} não está mais marcado` : `${dv.patrimonio} marcado como extraviado — a baixa acontece na aprovação`);
    fecharDialogos();
    await recarregar(root);
  } catch (e) { mostrarErro(e, "marcar como extraviado"); }
}

function cadastrar(root, dv) {
  if (dv.codigos.length === 1) {
    abrirNovoAtivo({ patrimonio: dv.codigos[0] }, () => recarregar(root));
    return;
  }
  const d = dialog({
    title: "Itens sem cadastro",
    body: el("div", {},
      el("p", { class: "muted", style: "margin:0 0 10px" }, `Lidos no ${dv.lido} e sem ativo correspondente. Cadastre cada um:`),
      el("div", { class: "cf-itens" }, ...dv.codigos.map((codigo) => el("div", { class: "cf-item" },
        el("div", { class: "cf-item-texto" }, el("b", {}, codigo)),
        el("button", { type: "button", class: "btn outline small", onclick: () => {
          d.close();
          abrirNovoAtivo({ patrimonio: codigo }, () => recarregar(root));
        } }, "Cadastrar"))))),
    actions: [{ label: "Fechar", variant: "text" }],
  });
}

/** Fecha os diálogos abertos por esta tela (o `dialog()` monta um `.overlay`). */
function fecharDialogos() {
  document.querySelectorAll(".overlay").forEach((x) => x.remove());
}

// ---------------------------------------------------------------------------
// Salas atrasadas e agenda
// ---------------------------------------------------------------------------
function textoAtraso(s) {
  const partes = [s.dias == null ? "nunca conferida" : `última há ${s.dias} dias`];
  if (s.alto_valor) partes.push(`${fmtMoneyCurto(s.valor)} em ativos`);
  return partes.join(" · ");
}

function painelAtrasadas(root) {
  const salas = quadro.salas_atrasadas;
  return el("section", { class: "card ct-painel cf-painel" },
    el("div", { class: "cf-painel-topo" }, el("h2", { class: "ct-painel-titulo" }, "Salas atrasadas"),
      state.canWrite ? el("button", { type: "button", class: "btn text small", onclick: () => abrirAgenda(root) }, "Agendar") : null),
    salas.length ? el("div", { class: "cf-itens" }, ...salas.slice(0, 5).map((s) => el("button", {
      type: "button", class: "cf-item cf-sala", title: state.canWrite ? "Abrir conferência desta sala" : null,
      disabled: !state.canWrite, onclick: () => abrirNova(root, { sala: s.id }) },
    el("span", { class: `cf-ico ${s.dias == null || s.dias > 120 || s.alto_valor ? "erro" : "aviso"}`, html: icon("porta", 18) }),
    el("div", { class: "cf-item-texto" }, el("b", {}, [s.nome, s.andar].filter(Boolean).join(" · ")),
      el("span", {}, textoAtraso(s))))))
      : el("p", { class: "muted cf-vazio" }, "Todas as salas com ativos foram conferidas nos últimos 90 dias."));
}

async function abrirAgenda(root) {
  let agendadas = [];
  try {
    const q = await api.get("/contagens/quadro", { aba: "abertas" });
    agendadas = q.linhas.filter((l) => l.status === "aberta" && l.agendada_para)
      .sort((a, b) => a.agendada_para.localeCompare(b.agendada_para));
  } catch { /* mostra só o formulário */ }
  const atrasadas = quadro.salas_atrasadas;
  dialog({
    title: "Agenda de conferências",
    wide: true,
    body: el("div", { class: "cf-agenda" },
      el("h3", { class: "map-secao" }, "Próximas"),
      agendadas.length ? el("div", { class: "cf-itens" }, ...agendadas.map((l) => el("div", { class: "cf-item" },
        el("span", { class: "cf-ico info", html: icon("calendario", 18) }),
        el("div", { class: "cf-item-texto" }, el("b", {}, l.titulo), el("span", {}, quando(l)))))
      ) : el("p", { class: "muted" }, "Nada agendado."),
      atrasadas.length ? el("h3", { class: "map-secao" }, "Salas atrasadas") : null,
      atrasadas.length ? el("div", { class: "cf-itens" }, ...atrasadas.map((s) => el("div", { class: "cf-item" },
        el("span", { class: "cf-ico erro", html: icon("porta", 18) }),
        el("div", { class: "cf-item-texto" }, el("b", {}, [s.nome, s.andar].filter(Boolean).join(" · ")), el("span", {}, textoAtraso(s))),
        state.canWrite ? el("button", { type: "button", class: "btn outline small",
          onclick: () => { fecharDialogos(); abrirNova(root, { sala: s.id, agendar: true }); } }, "Agendar") : null))) : null),
    actions: [
      { label: "Fechar", variant: "text" },
      ...(state.canWrite ? [{ label: "Agendar conferência", variant: "filled", onClick: (close) => { close(); abrirNova(root, { agendar: true }); } }] : []),
    ],
  });
}

// ---------------------------------------------------------------------------
async function abrirNova(root, { sala = null, agendar = false } = {}) {
  if (!lookupsCache) lookupsCache = await loadLookups(["categorias", "localizacoes"]);

  const localizacao = el("select", {}, el("option", { value: "" }, "Toda a planta"),
    ...optionsOf(lookupsCache.localizacoes));
  if (sala) localizacao.value = String(sala);
  const nome = el("input", { placeholder: "Ex.: conferência mensal (opcional)" });
  const dominio = el("select", {},
    el("option", { value: "" }, "Todos os inventários"),
    el("option", { value: "ti" }, "Ativos de TI"),
    el("option", { value: "impressora" }, "Impressoras"),
  );
  if (state.dominio === "ti" || state.dominio === "impressora") dominio.value = state.dominio;
  const categoria = el("select", {}, el("option", { value: "" }, "Todas as categorias"),
    ...optionsOf(lookupsCache.categorias));
  const data = el("input", { type: "date", min: new Date().toISOString().slice(0, 10) });
  if (agendar) {
    const amanha = new Date(Date.now() + 86400000);
    data.value = amanha.toISOString().slice(0, 10);
  }

  dialog({
    title: agendar ? "Agendar conferência" : "Nova conferência",
    body: el("div", {},
      el("div", { class: "field" }, el("label", {}, "Sala"), localizacao),
      el("div", { class: "grade" },
        el("div", { class: "field" }, el("label", {}, "Inventário"), dominio),
        el("div", { class: "field" }, el("label", {}, "Categoria"), categoria)),
      el("div", { class: "grade" },
        el("div", { class: "field" }, el("label", {}, "Descrição"), nome),
        el("div", { class: "field" }, el("label", {}, "Agendar para (opcional)"), data)),
      el("div", { class: "recado info" },
        "Sem sala, a conferência cobre o inventário inteiro da planta. Uma conferência agendada fica aberta, à espera do dia."),
    ),
    actions: [
      { label: "Cancelar", variant: "text" },
      { label: agendar ? "Agendar" : "Abrir conferência", variant: "filled", onClick: async (close) => {
        const salaEscolhida = lookupsCache.localizacoes.find((x) => String(x.id) === localizacao.value);
        const titulo = nome.value.trim() || (salaEscolhida ? `Conferência · ${salaEscolhida.nome}` : "Conferência da planta");
        try {
          const c = await api.post("/contagens", {
            nome: titulo,
            dominio: dominio.value || null,
            categoria_id: categoria.value ? Number(categoria.value) : null,
            localizacao_id: localizacao.value ? Number(localizacao.value) : null,
            agendada_para: data.value || null,
          });
          close();
          toast(data.value ? `Conferência agendada — ${c.esperados ?? 0} item(ns) no escopo`
            : `Conferência aberta — ${c.esperados ?? 0} item(ns) no escopo`);
          aba = "abertas";
          await recarregar(root);
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
}

/**
 * Abre o modo leitura.
 *
 * Relê a contagem antes: entre a lista e o toque, ela pode ter sido finalizada
 * em outro aparelho. Melhor avisar do que deixar o técnico escanear para
 * receber erro a cada bip.
 */
async function iniciarLeitura(c, root) {
  try {
    const atual = await api.get(`/contagens/${c.id}`);
    if (atual.status !== "aberta" && atual.status !== "em_contagem") {
      toast("Esta contagem não aceita mais leituras");
      renderContagens(root);
      return;
    }
    abrirLeitura(atual);
  } catch (e) { mostrarErro(e); }
}

async function finalizar(c, root) {
  if (!(await confirmSheet("Finalizar conferência",
      `Encerrar a leitura de "${c.nome}"? Depois disso não é mais possível escanear.`))) return;
  try {
    await api.post(`/contagens/${c.id}/finalizar`, {});
    toast("Conferência finalizada");
    renderContagens(root);
  } catch (e) { mostrarErro(e); }
}

async function cancelar(c, root) {
  if (!(await confirmSheet("Cancelar conferência",
      `Descartar "${c.nome}"? As leituras ficam guardadas para consulta.`))) return;
  try {
    await api.post(`/contagens/${c.id}/cancelar`, {});
    toast("Conferência cancelada");
    renderContagens(root);
  } catch (e) { mostrarErro(e); }
}

// ---------------------------------------------------------------------------
/**
 * Aprovação — a etapa que decide sobre patrimônio.
 *
 * A baixa dos não encontrados vem **desmarcada** de propósito: ausência numa
 * contagem é indício, não prova. O ativo pode estar em manutenção, emprestado
 * ou no setor errado. Apagar patrimônio por ausência é o tipo de erro que não
 * se desfaz.
 */
async function aprovar(c, root) {
  let divergencias = { nao_encontrados: [], nao_cadastrados: [] };
  try {
    divergencias = await api.get(`/contagens/${c.id}/divergencias`);
  } catch { /* segue sem o número exato */ }

  const qtdNaoEncontrados = divergencias.nao_encontrados?.length || 0;
  const baixar = el("input", { type: "checkbox" });
  baixar.checked = false;

  dialog({
    title: "Aprovar conferência",
    wide: true,
    body: el("div", {},
      el("p", { class: "muted", style: "margin:0 0 14px" },
        `Aprovar o resultado de "${c.titulo || c.nome}"? A conferência será encerrada.`),
      el("div", { class: "recado info", style: "margin:0" },
        el("b", {}, "Encontrado na conferência"),
        el("ul", { style: "margin-top:6px" },
          el("li", {}, `${divergencias.conformes ?? 0} de ${divergencias.esperados ?? 0} ativos conferidos`),
          el("li", {}, `${qtdNaoEncontrados} não encontrado(s)`),
          el("li", {}, `${divergencias.nao_cadastrados?.length || 0} não cadastrado(s)`),
        ),
      ),
      c.extraviados
        ? el("p", { class: "recado aviso", style: "margin:12px 0 0" },
          `${c.extraviados === 1 ? "1 ativo marcado" : `${c.extraviados} ativos marcados`} como extraviado`
          + ` ${c.extraviados === 1 ? "recebe" : "recebem"} baixa nesta aprovação.`)
        : null,
      qtdNaoEncontrados
        ? el("label", { class: "opcao", style: "margin-top:14px" },
            baixar,
            el("span", {},
              el("strong", {}, `Dar baixa nos ${qtdNaoEncontrados} não encontrados`),
              el("span", { class: "dica" },
                "Sai das listas e relatórios; o histórico permanece. Deixe desmarcado se "
                + "algum item pode estar em manutenção, emprestado ou em outro setor."),
            ),
          )
        : el("p", { class: "muted", style: "margin-top:12px" }, "Nada a baixar: tudo foi conferido."),
    ),
    actions: [
      { label: "Cancelar", variant: "text" },
      { label: "Aprovar", variant: "filled", onClick: async (close) => {
        try {
          const r = await api.post(`/contagens/${c.id}/aprovar`, {
            baixar_nao_encontrados: baixar.checked,
          });
          close();
          toast(r.baixados ? `Aprovada — ${r.baixados} baixado(s)` : "Conferência aprovada");
          renderContagens(root);
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
}

// ---------------------------------------------------------------------------
/** Divergências em tela cheia: é o documento que a auditoria lê. */
async function verDivergencias(id) {
  const overlay = el("div", { class: "tela-cheia" });
  const corpo = el("div", { class: "tela-cheia-corpo" }, skeleton(5));

  const fechar = () => {
    overlay.remove();
    document.removeEventListener("keydown", esc);
  };
  const esc = (e) => { if (e.key === "Escape") fechar(); };
  document.addEventListener("keydown", esc);

  overlay.append(
    el("header", { class: "tela-cheia-topo" },
      el("button", { class: "iconbtn", onclick: fechar, html: icon("close", 22), title: "Fechar" }),
      el("b", { id: "titulo-divergencias" }, "Divergências"),
      el("div", { class: "spacer" }),
      el("button", { class: "iconbtn", title: "Imprimir / salvar em PDF",
        onclick: () => window.print(), html: icon("print", 20) }),
    ),
    corpo,
  );
  document.body.append(overlay);

  let d;
  try {
    d = await api.get(`/contagens/${id}/divergencias`);
  } catch (e) {
    corpo.innerHTML = "";
    corpo.append(el("p", { class: "text-error" }, e.message));
    return;
  }

  corpo.innerHTML = "";
  corpo.append(
    el("div", { class: "resumo-numeros" },
      numero(d.esperados ?? 0, "Esperados"),
      numero(d.conformes ?? 0, "Conferidos", "ok"),
      numero(d.nao_encontrados?.length || 0, "Não encontrados", "erro"),
      numero(d.nao_cadastrados?.length || 0, "Não cadastrados", "aviso"),
      numero(`${d.percentual ?? 0}%`, "Conformidade"),
    ),
    el("div", { class: "progresso", style: "margin:18px 0 24px" },
      el("div", { class: "progresso-barra", style: `width:${Math.min(100, d.percentual || 0)}%` }),
    ),

    secao("Não encontrados",
      "Estão no cadastro deste escopo e não foram lidos na conferência.",
      d.nao_encontrados, (x) => [
        el("b", {}, x.patrimonio || "(sem patrimônio)"),
        el("span", { class: "muted" }, [x.marca, x.modelo].filter(Boolean).join(" ")),
        x.numero_serie ? el("span", { class: "muted" }, `série ${x.numero_serie}`) : null,
      ], "erro"),

    secao("Não cadastrados",
      "Foram lidos e não pertencem a este escopo — achado que precisa de análise.",
      d.nao_cadastrados, (x) => [
        el("b", {}, x.patrimonio || x.codigo_lido),
        x.patrimonio ? el("span", { class: "muted" }, `código lido: ${x.codigo_lido}`) : null,
        el("span", { class: "muted" },
          [x.lido_por, x.lido_em ? fmtDate(x.lido_em, true) : null].filter(Boolean).join(" · ")),
      ], "aviso"),

    d.repetidos?.length
      ? secao("Lidos mais de uma vez",
          "Podem indicar etiqueta duplicada ou leitura repetida sem perceber.",
          d.repetidos, (x) => [
            el("b", {}, `Ativo #${x.ativo_id}`),
            el("span", { class: "muted" }, `${x.vezes} leituras`),
          ], "neutro")
      : null,
  );
}

function numero(valor, rotulo, tom = "") {
  return el("div", { class: `numero ${tom}` },
    el("span", { class: "numero-valor" }, String(valor)),
    el("span", { class: "numero-rotulo" }, rotulo),
  );
}

function secao(titulo, descricao, itens, render, tom) {
  const lista = itens?.length ? itens : [];
  return el("section", { class: "secao-divergencia" },
    el("div", { class: `secao-topo ${tom}` },
      el("b", {}, `${titulo} (${lista.length})`),
      el("p", { class: "muted", style: "margin:4px 0 0" }, descricao),
    ),
    lista.length
      ? el("div", { class: "lista-divergencia" },
          ...lista.map((x) => el("div", { class: "linha-divergencia" },
            ...render(x).filter(Boolean))))
      : el("p", { class: "muted", style: "padding:14px" }, "Nada aqui. 👍"),
  );
}
