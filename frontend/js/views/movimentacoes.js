/**
 * Transferências entre plantas: envio, trânsito e recebimento.
 *
 * Cada pedido passa por duas aprovações (quem recebe e o administrador); depois
 * a origem registra o envio e o destino confere a chegada, pelo QR ou à mão.
 * Se chegou com avaria, a manutenção abre dali mesmo.
 *
 * @module views/movimentacoes
 */
import { api } from "../api.js";
import { ctx } from "../context.js";
import { state } from "../state.js";
import { el, icon, toast, dialog, confirmSheet, emptyState, skeleton, fmtDate, mostrarErro } from "../ui.js";
import { menuDeAcoes } from "./ativos.js";
import { blocoAvisos, carregarAvisos, editarAvisos } from "./avisos_email.js";
import { LOCALE, LOCALE_NUMEROS } from "../idioma.js";

const MOTIVO_ROTULO = {
  emprestimo: "Empréstimo entre plantas",
  transferencia: "Transferência definitiva do ativo",
  outro: "Outro motivo",
};
const PENDENTES = ["aguardando_destino", "aguardando_admin"];
const DIAS_ATRASO = 5;
const MAX_POR_COLUNA = 4;
const DIA = 86400000;

let abaAtual = "abertas";
let origemAtual = "";
let destinoAtual = "";
let buscaAtual = "";

const normalizar = (s) => String(s ?? "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const data = (iso) => (iso ? new Date(iso) : null);
const diasDesde = (iso) => (iso ? (Date.now() - new Date(iso).getTime()) / DIA : 0);

/** "há 3 h", "há 2 dias", "ontem 16:20"… */
function quando(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  const horas = (Date.now() - d.getTime()) / 3600000;
  const hora = d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
  if (horas < 1) return "agora há pouco";
  const hoje = new Date(); hoje.setHours(0, 0, 0, 0);
  if (d >= hoje) return horas < 6 ? `há ${Math.floor(horas)} h` : `hoje ${hora}`;
  if (d >= new Date(hoje.getTime() - DIA)) return `ontem ${hora}`;
  const dias = Math.round(horas / 24);
  return dias < 30 ? `há ${dias} dias` : fmtDate(iso);
}

// ---------------------------------------------------------------------------
// Situação de cada pedido
// ---------------------------------------------------------------------------
const emAndamento = (t) => PENDENTES.includes(t.status) || t.status === "em_transito" || (t.status === "aprovada" && t.requer_envio);
const aguardandoEnvio = (t) => PENDENTES.includes(t.status) || (t.status === "aprovada" && t.requer_envio);
const concluida = (t) => t.status === "recebida" || t.status === "transferida_direta" || (t.status === "aprovada" && !t.requer_envio);
const cancelada = (t) => t.status === "recusada" || t.status === "cancelada";
const atrasada = (t) => t.status === "em_transito" && diasDesde(t.enviado_em) > DIAS_ATRASO;
/** Quando chegou: conferida, transferida direto ou (pedidos antigos) aprovada. */
const chegadaEm = (t) => t.recebido_em || (t.status === "transferida_direta" ? t.criado_em : t.aprovado_admin_em) || t.criado_em;

function podeDecidir(t) {
  if (t.status === "aguardando_destino") return state.acessaTodasPlantas || state.plantaId === t.planta_destino_id;
  if (t.status === "aguardando_admin") return state.isAdmin;
  return false;
}
const naOrigem = (t) => state.acessaTodasPlantas || state.plantaId === t.planta_origem_id;
const noDestino = (t) => state.acessaTodasPlantas || state.plantaId === t.planta_destino_id;
const podeEnviar = (t) => state.canWrite && t.status === "aprovada" && t.requer_envio && naOrigem(t);
const podeReceber = (t) => state.canWrite && (t.status === "em_transito" || (t.status === "aprovada" && t.requer_envio)) && noDestino(t);
const podeCancelar = (t) => PENDENTES.includes(t.status) && (state.isAdmin || t.solicitado_por_id === state.user?.id);

// ---------------------------------------------------------------------------
// Tela
// ---------------------------------------------------------------------------
export async function renderMovimentacoes(root) {
  ctx.setTitle("Transferências");
  ctx.setFab(null);

  const recarregar = () => renderMovimentacoes(root);
  let itens = [];
  const exportar = el("button", { class: "btn outline", type: "button", html: icon("download", 18) + " Exportar",
    onclick: () => baixarCsv(filtrar(itens)) });
  const corpo = el("div", {}, skeleton(5));
  root.innerHTML = "";
  root.append(
    el("div", { class: "ativos-topo row between wrap" },
      el("div", {}, el("h1", { class: "page-title" }, "Transferências entre plantas"),
        el("p", { class: "page-sub" }, "Envio, trânsito e recebimento de equipamentos · com conferência por QR")),
      el("div", { class: "row wrap ativos-topo-acoes" }, exportar,
        state.canWrite ? el("button", { class: "btn filled", type: "button", onclick: () => novaTransferencia(itens, recarregar),
          html: icon("add", 18) + " Nova transferência" }) : null)),
    corpo,
  );

  let plantas = [];
  try {
    const [dados, opcoes] = await Promise.all([api.get("/transferencias"), api.get("/plantas/opcoes").catch(() => [])]);
    itens = dados.itens || [];
    plantas = opcoes || [];
  } catch (e) {
    corpo.replaceChildren(el("p", { class: "text-error" }, e.message));
    return;
  }
  if (!corpo.isConnected) return;
  if (!itens.length) {
    corpo.replaceChildren(emptyState("transferir", "Nenhuma transferência",
      "Envie um equipamento para outra planta: o pedido passa pelas aprovações, segue para o envio e é conferido na chegada."));
    return;
  }

  const abas = el("div", { class: "ativos-abas mon-abas", role: "tablist", "aria-label": "Situação das transferências" });
  const siglas = [...new Set(itens.flatMap(t => [t.planta_origem, t.planta_destino]).filter(Boolean))].sort();
  const filtroPlanta = (rotulo, valor, aoMudar) => {
    const sel = el("select", { "aria-label": rotulo },
      el("option", { value: "" }, `${rotulo}: qualquer`), ...siglas.map(s => el("option", { value: s }, `${rotulo}: ${s}`)));
    sel.value = valor;
    const caixa = el("label", { class: "tr-filtro" + (valor ? " ativo" : ""), html: icon("plantas", 16) }, sel);
    sel.addEventListener("change", () => { aoMudar(sel.value); caixa.classList.toggle("ativo", !!sel.value); desenhar(); });
    return caixa;
  };
  const campoBusca = el("input", { type: "search", placeholder: "Patrimônio ou nota", "aria-label": "Buscar transferência", value: buscaAtual });
  campoBusca.addEventListener("input", () => { buscaAtual = campoBusca.value; desenharConteudo(); });
  const conteudo = el("div");
  corpo.replaceChildren(
    indicadores(itens, plantas),
    el("div", { class: "mon-barra" }, abas,
      el("div", { class: "mon-barra-direita tr-filtros" },
        filtroPlanta("Origem", origemAtual, v => { origemAtual = v; }),
        filtroPlanta("Destino", destinoAtual, v => { destinoAtual = v; }),
        el("label", { class: "ativos-busca mon-busca" }, el("span", { html: icon("search", 18) }), campoBusca))),
    conteudo,
    el("p", { class: "muted tr-rodape", html: icon("info", 15) + " Etapas: solicitada · aprovada · em trânsito · recebida e conferida. "
      + "O equipamento só muda de planta na conferência da chegada." }),
  );

  function filtrar(lista) {
    const termo = normalizar(buscaAtual);
    return lista.filter(t => (!origemAtual || t.planta_origem === origemAtual)
      && (!destinoAtual || t.planta_destino === destinoAtual)
      && (!termo || normalizar(`${t.patrimonio} ${t.modelo || ""} ${t.nota || ""} ${t.lote || ""}`).includes(termo)));
  }

  function desenhar() { desenharAbas(); desenharConteudo(); }

  function desenharAbas() {
    const base = filtrar(itens);
    const opcoes = [["abertas", "Abertas", base.filter(emAndamento).length],
      ["concluidas", "Concluídas", base.filter(concluida).length],
      ["canceladas", "Canceladas", base.filter(cancelada).length]];
    abas.replaceChildren(...opcoes.map(([chave, rotulo, qtd]) => el("button", {
      type: "button", role: "tab", class: "ativos-aba" + (abaAtual === chave ? " ativa" : ""), "aria-selected": String(abaAtual === chave),
      onclick: () => { abaAtual = chave; desenhar(); },
    }, rotulo, el("span", { class: "ativos-aba-qtd" }, String(qtd)))));
  }

  function desenharConteudo() {
    const base = filtrar(itens);
    if (abaAtual === "abertas") {
      conteudo.replaceChildren(quadro(base, itens, recarregar));
      return;
    }
    const lista = base.filter(abaAtual === "concluidas" ? concluida : cancelada)
      .sort((a, b) => (data(chegadaEm(b)) || 0) - (data(chegadaEm(a)) || 0));
    conteudo.replaceChildren(lista.length ? tabela(lista, recarregar)
      : el("p", { class: "muted", style: "padding:24px 4px" }, "Nenhuma transferência com esse filtro."));
  }

  desenhar();
}

// ---------------------------------------------------------------------------
// Indicadores
// ---------------------------------------------------------------------------
function kpi(rotulo, valor, sub, tom = "") {
  return el("div", { class: "card mon-kpi " + tom },
    el("div", { class: "mon-kpi-rotulo" }, rotulo),
    el("div", { class: "mon-kpi-valor" }, valor),
    el("div", { class: "mon-kpi-sub" }, ...[sub].flat().filter(v => v !== null && v !== "")));
}

function maisComum(lista) {
  const contagem = new Map();
  for (const v of lista) contagem.set(v, (contagem.get(v) || 0) + 1);
  return [...contagem.entries()].sort((a, b) => b[1] - a[1])[0] || [null, 0];
}

function mediaDeEntrega(itens, desde, ate) {
  const prazos = itens.filter(t => t.status === "recebida" && t.enviado_em && t.recebido_em
    && Date.now() - data(t.recebido_em) >= desde * DIA && Date.now() - data(t.recebido_em) < ate * DIA)
    .map(t => (data(t.recebido_em) - data(t.enviado_em)) / DIA);
  return prazos.length ? prazos.reduce((s, v) => s + v, 0) / prazos.length : null;
}

function indicadores(itens) {
  const envio = itens.filter(aguardandoEnvio);
  const [origemTop, qtdTop] = maisComum(envio.map(t => t.planta_origem));
  const transito = itens.filter(t => t.status === "em_transito");
  const atrasadas = transito.filter(atrasada).length;
  const receber = itens.filter(t => (t.status === "em_transito" || (t.status === "aprovada" && t.requer_envio)) && noDestino(t));
  const destinos = [...new Set(receber.map(t => t.planta_destino))];
  const media = mediaDeEntrega(itens, 0, 30);
  const anterior = mediaDeEntrega(itens, 30, 60);
  const dias = (n) => n.toLocaleString(LOCALE_NUMEROS, { maximumFractionDigits: 1 });
  let comparacao = "Sem entregas conferidas em 30 dias";
  if (media != null) {
    comparacao = anterior == null ? "nos últimos 30 dias" : [
      el("b", { class: media <= anterior ? "ativos-ok" : "ativos-aviso" },
        `${media <= anterior ? "−" : "+"}${dias(Math.abs(media - anterior))} dia`), " vs. mês passado"];
  }
  return el("div", { class: "mon-kpis" },
    kpi("Aguardando envio", String(envio.length),
      envio.length ? `${qtdTop} sae${qtdTop === 1 ? "" : "m"} de ${origemTop}` : "Nada para despachar"),
    kpi("Em trânsito", String(transito.length),
      atrasadas ? el("b", { class: "ativos-aviso" }, `${atrasadas} há mais de ${DIAS_ATRASO} dias`)
        : transito.length ? "Nenhuma atrasada" : "Nada a caminho",
      atrasadas ? "aviso" : ""),
    kpi("Para você receber", String(receber.length),
      receber.length ? `chega${receber.length === 1 ? "" : "m"} em ${destinos.slice(0, 2).join(", ")}${destinos.length > 2 ? "…" : ""} · confira pelo QR`
        : "Nada chegando para você"),
    kpi("Tempo médio de entrega", media == null ? "—" : `${dias(media)} dia${media >= 1 && media < 2 ? "" : "s"}`, comparacao),
  );
}

// ---------------------------------------------------------------------------
// Quadro das abertas
// ---------------------------------------------------------------------------
function quadro(base, todos, recarregar) {
  const recentes = base.filter(t => (concluida(t) && diasDesde(chegadaEm(t)) <= 7) || t.avaria_pendente)
    .sort((a, b) => (b.avaria_pendente - a.avaria_pendente) || (data(chegadaEm(b)) - data(chegadaEm(a))));
  // Tamanho de cada lote, contando o pedido inteiro (não só o que está filtrado).
  const lotes = new Map();
  for (const t of todos) if (t.lote) lotes.set(t.lote, (lotes.get(t.lote) || 0) + 1);
  // Primeiro o que dá para enviar agora, depois o que espera a sua decisão.
  const peso = (t) => (podeEnviar(t) ? 2 : 0) + (podeDecidir(t) ? 1 : 0);
  const ordenarPorUrgencia = (a, b) => (peso(b) - peso(a)) || (data(a.criado_em) - data(b.criado_em));
  const colunas = [
    ["Aguardando envio", base.filter(aguardandoEnvio).sort(ordenarPorUrgencia)],
    ["Em trânsito", base.filter(t => t.status === "em_transito").sort((a, b) => data(a.enviado_em) - data(b.enviado_em))],
    ["Recebidas · 7 dias", recentes],
  ];
  return el("div", { class: "tr-quadro" }, ...colunas.map(([titulo, lista]) => coluna(titulo, lista, lotes, recarregar)));
}

function coluna(titulo, lista, lotes, recarregar) {
  const corpo = el("div", { class: "tr-coluna-corpo" });
  const desenhar = (todos) => {
    const visiveis = todos ? lista : lista.slice(0, MAX_POR_COLUNA);
    corpo.replaceChildren(...visiveis.map(t => cartao(t, lotes, recarregar)));
    if (!lista.length) corpo.append(el("p", { class: "muted tr-vazio" }, "Nada aqui."));
    const resto = lista.length - visiveis.length;
    if (resto > 0) corpo.append(el("button", { type: "button", class: "tr-mais", onclick: () => desenhar(true) },
      `+${resto} transferência${resto === 1 ? "" : "s"}`));
  };
  desenhar(false);
  return el("section", { class: "tr-coluna", "aria-label": titulo },
    el("h2", { class: "tr-coluna-titulo" }, titulo, el("span", {}, String(lista.length))), corpo);
}

/** As quatro etapas: solicitada, aprovada, em trânsito, recebida. */
function etapas(t) {
  const feitas = { aguardando_destino: 1, aguardando_admin: 1, aprovada: t.requer_envio ? 2 : 4, em_transito: 3 }[t.status] ?? 4;
  return el("span", { class: "tr-etapas", "aria-label": `Etapa ${feitas} de 4` },
    ...[1, 2, 3, 4].map(n => el("i", { class: n <= feitas ? (n === 3 && atrasada(t) ? "atraso" : "feito") : "" })));
}

function legenda(t) {
  switch (t.status) {
    case "aguardando_destino": return `Solicitada ${quando(t.criado_em)} por ${t.solicitado_por || "—"}`;
    case "aguardando_admin": return "Falta a aprovação do administrador";
    case "aprovada": return t.requer_envio ? `Aprovada ${quando(t.aprovado_admin_em)} · falta etiquetar e enviar` : "Aprovada";
    case "em_transito": return `Saiu ${quando(t.enviado_em)} · ${t.transporte}${t.nota ? ` · ${t.nota}` : ""}`;
    case "recebida": return `${t.conferido_qr ? "Conferida por QR" : "Recebida"} · ${quando(t.recebido_em)}`;
    case "transferida_direta": return `Transferida direto · ${quando(t.criado_em)}`;
    default: return t.status_rotulo;
  }
}

function cartao(t, lotes, recarregar) {
  const qtdLote = t.lote ? lotes.get(t.lote) || 1 : 1;
  const selo = atrasada(t) ? el("span", { class: "tr-selo aviso" }, "Atrasada")
    : qtdLote > 1 ? el("span", { class: "tr-selo" }, `Lote ${qtdLote} itens`)
    : podeDecidir(t) ? el("span", { class: "tr-selo acao" }, "Sua aprovação") : null;
  const acoes = [];
  if (podeDecidir(t)) {
    acoes.push(el("button", { type: "button", class: "btn filled small", onclick: () => aprovar(t, recarregar) }, "Aprovar"),
      el("button", { type: "button", class: "btn outline small", onclick: () => recusar(t, recarregar) }, "Recusar"));
  }
  if (podeEnviar(t)) acoes.push(el("button", { type: "button", class: "btn filled small", onclick: () => enviar(t, lotes, recarregar) }, "Registrar envio"));
  if (podeReceber(t)) acoes.push(el("button", { type: "button", class: "btn filled small", onclick: () => receber(t, recarregar) }, "Conferir chegada"));
  const avaria = t.avaria_pendente ? [
    el("p", { class: "tr-avaria", html: icon("reporte", 16) }, `Recebida com avaria: ${t.avaria}`),
    noDestino(t) && state.canWrite ? el("div", { class: "tr-acoes" },
      el("button", { type: "button", class: "btn filled small", onclick: () => tratarAvaria(t, "manutencao", recarregar) }, "Abrir manutenção"),
      el("button", { type: "button", class: "btn outline small", onclick: () => tratarAvaria(t, "ignorar", recarregar) }, "Ignorar")) : null,
  ] : [];
  const abrir = () => detalhe(t, recarregar);
  return el("article", { class: "card tr-cartao" + (t.avaria_pendente ? " avaria" : "") },
    el("div", { class: "tr-cartao-topo" },
      el("button", { type: "button", class: "tr-cartao-nome", onclick: abrir },
        el("b", {}, t.patrimonio), el("span", { class: "muted" }, t.modelo || "sem modelo")),
      selo),
    el("div", { class: "tr-rota" }, t.planta_origem, el("span", { html: icon("setaDir", 16), "aria-label": "para" }), t.planta_destino),
    el("div", { class: "tr-situacao" }, etapas(t), el("span", { class: "muted" }, legenda(t))),
    ...avaria,
    acoes.length ? el("div", { class: "tr-acoes" }, ...acoes) : null);
}

// ---------------------------------------------------------------------------
// Concluídas e canceladas
// ---------------------------------------------------------------------------
function tabela(lista, recarregar) {
  return el("div", { class: "card ativos-tabela-caixa mon-tabela-caixa" },
    el("table", { class: "data ativos-tabela tr-tabela" },
      el("thead", {}, el("tr", {}, ...["Equipamento", "Rota", "Motivo", "Data", "Situação"].map(c => el("th", {}, c)))),
      el("tbody", {}, ...lista.map(t => {
        const abrir = () => detalhe(t, recarregar);
        return el("tr", { tabindex: 0, onclick: abrir,
          onkeydown: ev => { if (["Enter", " "].includes(ev.key)) { ev.preventDefault(); abrir(); } } },
          el("td", {}, el("b", {}, t.patrimonio), el("div", { class: "muted mon-tabela-sub" }, t.modelo || "sem modelo")),
          el("td", {}, `${t.planta_origem} → ${t.planta_destino}`),
          el("td", {}, MOTIVO_ROTULO[t.motivo] || t.motivo),
          el("td", {}, fmtDate(cancelada(t) ? t.criado_em : chegadaEm(t))),
          el("td", { class: t.status === "recusada" ? "ativos-erro" : "" },
            t.status === "recebida" && t.avaria ? "Recebida com avaria" : t.status_rotulo));
      }))));
}

// ---------------------------------------------------------------------------
// Detalhe
// ---------------------------------------------------------------------------
function detalhe(t, recarregar) {
  const passos = [
    ["Solicitada", t.solicitado_por, t.criado_em],
    t.status === "transferida_direta" ? null : ["Aprovada por quem recebe", t.aprovado_destino_por, t.aprovado_destino_em],
    t.status === "transferida_direta" ? null : ["Aprovada pelo administrador", t.aprovado_admin_por, t.aprovado_admin_em],
    t.requer_envio ? ["Enviada" + (t.transporte ? ` · ${t.transporte}` : "") + (t.nota ? ` · ${t.nota}` : ""), t.enviado_por, t.enviado_em] : null,
    t.requer_envio ? [t.conferido_qr ? "Recebida e conferida por QR" : "Recebida", t.recebido_por, t.recebido_em] : null,
    t.status === "recusada" ? [`Recusada: ${t.motivo_recusa || ""}`, t.recusado_por, "x"] : null,
  ].filter(Boolean);
  const menu = [
    state.canWrite && emAndamento(t) ? ["Avisos por e-mail", "email", () => { fechar(); editarAvisos("transferencia", t.id, `Avisos por e-mail — ${t.patrimonio}`); }] : null,
    podeCancelar(t) ? ["Cancelar pedido", "close", () => cancelar(t, fechar, recarregar), true] : null,
    t.manutencao_id ? ["Ver manutenção", "manutencoes", () => { fechar(); location.hash = "#/manutencoes"; }] : null,
  ].filter(Boolean);
  const { close: fechar } = dialog({
    title: `${t.patrimonio} · ${t.planta_origem} → ${t.planta_destino}`,
    body: el("div", {},
      el("p", { class: "muted", style: "margin-top:0" }, `${t.modelo || "sem modelo"} · ${MOTIVO_ROTULO[t.motivo] || t.motivo}`
        + (t.motivo_detalhe ? ` (${t.motivo_detalhe})` : "") + (t.lote ? ` · lote ${t.lote}` : "")),
      el("ol", { class: "tr-linha" }, ...passos.map(([rotulo, quem, em]) => el("li", { class: em ? "feito" : "" },
        el("b", {}, rotulo), el("span", { class: "muted" }, em && em !== "x" ? `${quem || "—"} · ${fmtDate(em, true)}` : em === "x" ? quem || "" : "pendente")))),
      t.observacoes ? el("p", {}, el("b", {}, "Observações: "), t.observacoes) : null,
      t.avaria ? el("p", { class: "tr-avaria", html: icon("reporte", 16) }, `Avaria na chegada: ${t.avaria}`) : null,
      menu.length ? el("div", { class: "row", style: "justify-content:flex-end" }, el("button", { type: "button", class: "btn text small",
        html: icon("dotsV", 18) + " Mais ações", onclick: ev => menuDeAcoes(ev.currentTarget, menu) })) : null),
    actions: [{ label: "Fechar", variant: "text" }],
  });
}

// ---------------------------------------------------------------------------
// Ações
// ---------------------------------------------------------------------------
async function aprovar(t, recarregar) {
  const ok = await confirmSheet("Aprovar transferência",
    `Aprovar a ida de ${t.patrimonio} (${t.planta_origem} → ${t.planta_destino})?`
    + (t.status === "aguardando_destino" ? " Depois desta aprovação, o pedido segue para o administrador."
      : " Esta é a aprovação final: a origem já pode enviar. O equipamento muda de planta quando o destino conferir a chegada."),
    { confirmLabel: "Aprovar", danger: false });
  if (!ok) return;
  try {
    await api.post(`/transferencias/${t.id}/aprovar`);
    toast("Transferência aprovada");
    recarregar();
  } catch (e) { mostrarErro(e, "aprovar a transferência"); }
}

function recusar(t, recarregar) {
  const motivo = el("textarea", { rows: "3", placeholder: "Por que está recusando?" });
  const botao = el("button", { class: "btn danger", disabled: true, onclick: async () => {
    const dados = new FormData();
    dados.append("motivo_recusa", motivo.value.trim());
    try {
      await api.postForm(`/transferencias/${t.id}/recusar`, dados);
      fechar();
      toast("Transferência recusada");
      recarregar();
    } catch (e) { mostrarErro(e, "recusar a transferência"); }
  } }, "Recusar");
  motivo.addEventListener("input", () => { botao.disabled = motivo.value.trim().length < 3; });
  const { close: fechar } = dialog({
    title: `Recusar a transferência de ${t.patrimonio}`,
    body: el("div", {}, el("p", { class: "muted", style: "margin-top:0" }, `${t.planta_origem} → ${t.planta_destino}`),
      el("div", { class: "field" }, el("label", {}, "Motivo da recusa *"), motivo)),
    actions: [{ label: "Cancelar", variant: "text" }, { elemento: botao }],
  });
}

async function cancelar(t, fecharDetalhe, recarregar) {
  if (!await confirmSheet("Cancelar pedido", `Cancelar a transferência de ${t.patrimonio}?`, { confirmLabel: "Cancelar pedido" })) return;
  try {
    await api.post(`/transferencias/${t.id}/cancelar`);
    fecharDetalhe();
    toast("Pedido cancelado");
    recarregar();
  } catch (e) { mostrarErro(e, "cancelar a transferência"); }
}

/** Envio: transporte e nota. Num lote, dá para despachar todos os itens prontos juntos. */
function enviar(t, lotes, recarregar) {
  const transporte = el("select", {}, ...["Malote", "Correios", "Transportadora", "Motorista da empresa", "Em mãos"]
    .map(v => el("option", { value: v }, v)));
  const nota = el("input", { maxlength: "80", placeholder: "Nota fiscal, rastreio ou romaneio" });
  const prontos = t.lote && (lotes.get(t.lote) || 0) > 1 ? el("input", { type: "checkbox", checked: true }) : null;
  const botao = el("button", { class: "btn filled", onclick: async () => {
    botao.disabled = true;
    let alvos = [t];
    if (prontos?.checked) {
      const dados = await api.get("/transferencias").catch(() => ({ itens: [] }));
      alvos = (dados.itens || []).filter(x => x.lote === t.lote && podeEnviar(x));
    }
    let ok = 0;
    for (const alvo of alvos) {
      const form = new FormData();
      form.append("transporte", transporte.value);
      if (nota.value.trim()) form.append("nota", nota.value.trim());
      try { await api.postForm(`/transferencias/${alvo.id}/enviar`, form); ok++; }
      catch (e) { mostrarErro(e, `registrar o envio de ${alvo.patrimonio}`); }
    }
    fechar();
    if (ok) toast(ok === 1 ? "Envio registrado" : `${ok} itens enviados`);
    recarregar();
  } }, "Registrar envio");
  const { close: fechar } = dialog({
    title: `Enviar ${t.patrimonio} para ${t.planta_destino}`,
    body: el("div", {},
      el("p", { class: "muted", style: "margin-top:0" }, "Cole a etiqueta do equipamento antes de despachar: quem recebe confere a chegada lendo o QR, e só então ele passa para a outra planta."),
      el("div", { class: "field" }, el("label", {}, "Transporte *"), transporte),
      el("div", { class: "field" }, el("label", {}, "Nota ou rastreio"), nota),
      prontos ? el("label", { class: "row", style: "gap:8px" }, prontos, "Enviar junto os outros itens aprovados do lote") : null),
    actions: [{ label: "Cancelar", variant: "text" }, { elemento: botao }],
  });
}

/** Conferência: o leitor de QR digita o código no campo; sem etiqueta, confirma à mão. */
function receber(t, recarregar) {
  const codigo = el("input", { placeholder: "Leia o QR da etiqueta ou digite o patrimônio", autocomplete: "off" });
  const situacao = el("p", { class: "muted tr-conferencia" }, "Aguardando a leitura…");
  const comAvaria = el("input", { type: "checkbox" });
  const avaria = el("textarea", { rows: "2", placeholder: "O que chegou danificado?", class: "hidden" });
  comAvaria.addEventListener("change", () => avaria.classList.toggle("hidden", !comAvaria.checked));
  let conferido = false;
  const botao = el("button", { class: "btn filled" }, "Confirmar sem QR");
  const conferir = async () => {
    const texto = codigo.value.trim();
    if (!texto) return;
    try {
      const res = await api.post("/scanner/buscar", { codigo: texto });
      conferido = res.ativo?.id === t.ativo_id;
      situacao.className = "tr-conferencia " + (conferido ? "ativos-ok" : "ativos-erro");
      situacao.textContent = conferido ? `Conferido: ${t.patrimonio} é o equipamento esperado.`
        : `Este QR é de ${res.ativo?.patrimonio || "outro item"}, não de ${t.patrimonio}.`;
    } catch (e) {
      conferido = false;
      situacao.className = "tr-conferencia ativos-erro";
      situacao.textContent = e.message;
    }
    botao.textContent = conferido ? "Confirmar recebimento" : "Confirmar sem QR";
  };
  codigo.addEventListener("keydown", ev => { if (ev.key === "Enter") { ev.preventDefault(); conferir(); } });
  codigo.addEventListener("change", conferir);
  botao.addEventListener("click", async () => {
    if (comAvaria.checked && avaria.value.trim().length < 3) { toast("Descreva a avaria"); return; }
    const form = new FormData();
    form.append("conferido_qr", String(conferido));
    if (comAvaria.checked) form.append("avaria", avaria.value.trim());
    try {
      botao.disabled = true;
      await api.postForm(`/transferencias/${t.id}/receber`, form);
      fechar();
      toast(comAvaria.checked ? "Recebida com avaria: decida se abre manutenção" : "Recebimento conferido");
      recarregar();
    } catch (e) { mostrarErro(e, "conferir o recebimento"); botao.disabled = false; }
  });
  const { close: fechar } = dialog({
    title: `Conferir chegada de ${t.patrimonio}`,
    body: el("div", {},
      el("p", { class: "muted", style: "margin-top:0" }, `${t.modelo || "sem modelo"} · ${t.planta_origem} → ${t.planta_destino}`
        + (t.transporte ? ` · ${t.transporte}` : "")),
      el("div", { class: "field" }, el("label", {}, "QR da etiqueta"), codigo),
      situacao,
      el("label", { class: "row", style: "gap:8px;margin-top:8px" }, comAvaria, "Chegou com avaria"),
      avaria),
    actions: [{ label: "Cancelar", variant: "text" }, { elemento: botao }],
  });
  setTimeout(() => codigo.focus(), 50);
}

async function tratarAvaria(t, acao, recarregar) {
  if (acao === "ignorar" && !await confirmSheet("Ignorar avaria",
    `Dispensar o aviso de avaria de ${t.patrimonio}? A observação fica registrada na transferência.`,
    { confirmLabel: "Ignorar", danger: false })) return;
  const form = new FormData();
  form.append("acao", acao);
  try {
    await api.postForm(`/transferencias/${t.id}/avaria`, form);
    if (acao === "manutencao") toast("Manutenção aberta", "Ver manutenções", () => { location.hash = "#/manutencoes"; });
    else toast("Aviso de avaria dispensado");
    recarregar();
  } catch (e) { mostrarErro(e, acao === "manutencao" ? "abrir a manutenção" : "dispensar o aviso"); }
}

// ---------------------------------------------------------------------------
// Nova transferência: um ou vários equipamentos (vários viram um lote)
// ---------------------------------------------------------------------------
async function novaTransferencia(itens, recarregar) {
  const plantas = (await api.get("/plantas/opcoes").catch(() => [])).filter(p => p.ativa !== false);
  let avisos;
  try { avisos = blocoAvisos("transferencia", await carregarAvisos("transferencia")); } catch (e) { mostrarErro(e, "abrir a transferência"); return; }
  const ocupados = new Set(itens.filter(emAndamento).map(t => t.ativo_id));
  const escolhidos = new Map();
  const busca = el("input", { type: "search", placeholder: "Patrimônio, série ou modelo", autocomplete: "off" });
  const resultados = el("div", { class: "tr-resultados" });
  const selecionados = el("div", { class: "tr-escolhidos" });
  const destino = el("select", {});
  const motivo = el("select", {}, ...Object.entries(MOTIVO_ROTULO).map(([v, l]) => el("option", { value: v }, l)));
  const detalheCampo = el("input", { placeholder: "Descreva o motivo", maxlength: "200" });
  const caixaDetalhe = el("div", { class: "field hidden" }, el("label", {}, "Qual o motivo? *"), detalheCampo);
  const obs = el("textarea", { rows: "2", placeholder: "Observações (opcional)" });
  const exigir = state.isAdmin ? el("input", { type: "checkbox", checked: true }) : null;
  motivo.addEventListener("change", () => caixaDetalhe.classList.toggle("hidden", motivo.value !== "outro"));

  function atualizarDestinos() {
    const origens = new Set([...escolhidos.values()].map(a => a.planta_id));
    const atual = destino.value;
    destino.replaceChildren(...plantas.filter(p => !origens.has(p.id)).map(p => el("option", { value: p.id }, `${p.sigla} — ${p.nome}`)));
    if ([...destino.options].some(o => o.value === atual)) destino.value = atual;
  }
  function desenharEscolhidos() {
    selecionados.replaceChildren(...[...escolhidos.values()].map(a => el("span", { class: "chip selected" },
      `${a.patrimonio} · ${a.planta_sigla || "—"}`,
      el("button", { type: "button", class: "tr-tirar", "aria-label": `Tirar ${a.patrimonio}`, html: icon("close", 14),
        onclick: () => { escolhidos.delete(a.id); desenharEscolhidos(); } }))));
    if (!escolhidos.size) selecionados.append(el("span", { class: "muted" }, "Nenhum equipamento escolhido."));
    atualizarDestinos();
    botao.textContent = escolhidos.size > 1 ? `Solicitar ${escolhidos.size} transferências` : "Solicitar transferência";
  }
  let espera = null;
  busca.addEventListener("input", () => {
    clearTimeout(espera);
    espera = setTimeout(async () => {
      const termo = busca.value.trim();
      if (termo.length < 2) { resultados.replaceChildren(); return; }
      const dados = await api.get("/ativos", { page: 1, size: 8, search: termo }).catch(() => ({ items: [] }));
      resultados.replaceChildren(...dados.items.map(a => {
        const ocupado = ocupados.has(a.id);
        return el("button", { type: "button", class: "tr-resultado", disabled: ocupado || escolhidos.has(a.id),
          onclick: () => { escolhidos.set(a.id, a); desenharEscolhidos(); resultados.replaceChildren(); busca.value = ""; busca.focus(); } },
        el("b", {}, a.patrimonio), ` ${a.modelo || ""} · ${a.planta_sigla || "—"}`,
        ocupado ? el("span", { class: "muted" }, " · já em transferência") : null);
      }));
    }, 250);
  });

  const botao = el("button", { class: "btn filled", onclick: async () => {
    if (!escolhidos.size) { toast("Escolha ao menos um equipamento"); return; }
    if (!destino.value) { toast("Escolha a planta de destino"); return; }
    if (motivo.value === "outro" && detalheCampo.value.trim().length < 3) { toast("Descreva o motivo da transferência"); return; }
    const avisar = await avisos.ler();
    if (!avisar) return;
    botao.disabled = true;
    const lote = escolhidos.size > 1 ? `L-${Date.now().toString(36)}` : "";
    let ok = 0;
    const falhas = [];
    for (const a of escolhidos.values()) {
      const form = new FormData();
      form.append("ativo_id", a.id);
      form.append("planta_destino_id", destino.value);
      form.append("motivo", motivo.value);
      if (detalheCampo.value.trim()) form.append("motivo_detalhe", detalheCampo.value.trim());
      if (obs.value.trim()) form.append("observacoes", obs.value.trim());
      if (exigir) form.append("exigir_aprovacao", String(exigir.checked));
      if (lote) form.append("lote", lote);
      form.append("avisos", JSON.stringify(avisar));
      try { await api.postForm("/transferencias", form); ok++; }
      catch (e) { falhas.push(`${a.patrimonio}: ${e.message}`); }
    }
    fechar();
    if (falhas.length) {
      dialog({ title: `${ok} solicitada${ok === 1 ? "" : "s"}, ${falhas.length} não`,
        body: el("ul", { style: "margin:0;padding-left:18px" }, ...falhas.map(f => el("li", {}, f))),
        actions: [{ label: "Fechar", variant: "filled" }] });
    } else {
      toast(exigir && !exigir.checked ? `${ok} transferido${ok === 1 ? "" : "s"} direto` : `${ok} transferência${ok === 1 ? "" : "s"} solicitada${ok === 1 ? "" : "s"}`);
    }
    recarregar();
  } }, "Solicitar transferência");

  const { close: fechar } = dialog({
    title: "Nova transferência",
    wide: true,
    body: el("div", {},
      el("div", { class: "field" }, el("label", {}, "Equipamentos *"), busca, resultados, selecionados),
      el("div", { class: "field" }, el("label", {}, "Para a planta *"), destino),
      el("div", { class: "field" }, el("label", {}, "Motivo *"), motivo),
      caixaDetalhe,
      el("div", { class: "field" }, el("label", {}, "Observações"), obs),
      exigir ? el("label", { class: "row", style: "gap:8px" }, exigir, "Exigir aprovações (desmarque para transferir na hora)") : null,
      el("p", { class: "muted" }, "Vários equipamentos para a mesma planta formam um lote: aparecem juntos no quadro e podem ser enviados de uma vez."),
      avisos.elemento),
    actions: [{ label: "Cancelar", variant: "text" }, { elemento: botao }],
  });
  desenharEscolhidos();
  setTimeout(() => busca.focus(), 50);
}

// ---------------------------------------------------------------------------
// Exportar
// ---------------------------------------------------------------------------
function baixarCsv(lista) {
  const linhas = [["Patrimônio", "Modelo", "Origem", "Destino", "Motivo", "Situação", "Solicitada em", "Solicitada por",
    "Transporte", "Nota", "Enviada em", "Recebida em", "Conferida por QR", "Avaria", "Lote"],
  ...lista.map(t => [t.patrimonio, t.modelo || "", t.planta_origem, t.planta_destino, MOTIVO_ROTULO[t.motivo] || t.motivo,
    t.status_rotulo, fmtDate(t.criado_em, true), t.solicitado_por || "", t.transporte || "", t.nota || "",
    t.enviado_em ? fmtDate(t.enviado_em, true) : "", t.recebido_em ? fmtDate(t.recebido_em, true) : "",
    t.recebido_em ? (t.conferido_qr ? "sim" : "não") : "", t.avaria || "", t.lote || ""])];
  const csv = linhas.map(l => l.map(v => `"${String(v).replace(/"/g, '""')}"`).join(";")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `transferencias-${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
