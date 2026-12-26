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
import { LOCALE, LOCALE_NUMEROS, plural, t, tServidor } from "../idioma.js";

// No CSV exportado o motivo continua em português.
const MOTIVOS = { emprestimo: "Empréstimo entre plantas", transferencia: "Transferência definitiva do ativo", outro: "Outro motivo" };
const MOTIVO_ROTULO = {
  emprestimo: t("Empréstimo entre plantas"),
  transferencia: t("Transferência definitiva do ativo"),
  outro: t("Outro motivo"),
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
  if (horas < 1) return t("agora há pouco");
  const hoje = new Date(); hoje.setHours(0, 0, 0, 0);
  if (d >= hoje) return horas < 6 ? t("há {n} h", { n: Math.floor(horas) }) : t("hoje {hora}", { hora });
  if (d >= new Date(hoje.getTime() - DIA)) return t("ontem {hora}", { hora });
  const dias = Math.round(horas / 24);
  return dias < 30 ? plural(dias, "há {n} dia", "há {n} dias") : fmtDate(iso);
}

// ---------------------------------------------------------------------------
// Situação de cada pedido
// ---------------------------------------------------------------------------
const emAndamento = (transf) => PENDENTES.includes(transf.status) || transf.status === "em_transito" || (transf.status === "aprovada" && transf.requer_envio);
const aguardandoEnvio = (transf) => PENDENTES.includes(transf.status) || (transf.status === "aprovada" && transf.requer_envio);
const concluida = (transf) => transf.status === "recebida" || transf.status === "transferida_direta" || (transf.status === "aprovada" && !transf.requer_envio);
const cancelada = (transf) => transf.status === "recusada" || transf.status === "cancelada";
const atrasada = (transf) => transf.status === "em_transito" && diasDesde(transf.enviado_em) > DIAS_ATRASO;
/** Quando chegou: conferida, transferida direto ou (pedidos antigos) aprovada. */
const chegadaEm = (transf) => transf.recebido_em || (transf.status === "transferida_direta" ? transf.criado_em : transf.aprovado_admin_em) || transf.criado_em;

function podeDecidir(transf) {
  if (transf.status === "aguardando_destino") return state.acessaTodasPlantas || state.plantaAtiva === transf.planta_destino_id;
  if (transf.status === "aguardando_admin") return state.isAdmin;
  return false;
}
const naOrigem = (transf) => state.acessaTodasPlantas || state.plantaAtiva === transf.planta_origem_id;
const noDestino = (transf) => state.acessaTodasPlantas || state.plantaAtiva === transf.planta_destino_id;
const podeEnviar = (transf) => state.podeEditar("movimentacoes") && transf.status === "aprovada" && transf.requer_envio && naOrigem(transf);
const podeReceber = (transf) => state.podeEditar("movimentacoes") && (transf.status === "em_transito" || (transf.status === "aprovada" && transf.requer_envio)) && noDestino(transf);
const podeCancelar = (transf) => PENDENTES.includes(transf.status) && (state.isAdmin || transf.solicitado_por_id === state.user?.id);

// ---------------------------------------------------------------------------
// Tela
// ---------------------------------------------------------------------------
export async function renderMovimentacoes(root) {
  ctx.setTitle(t("Transferências"));
  ctx.setFab(null);

  const recarregar = () => renderMovimentacoes(root);
  let itens = [];
  const exportar = el("button", { class: "btn outline", type: "button", html: icon("download", 18) + " " + t("Exportar"),
    onclick: () => baixarCsv(filtrar(itens)) });
  const corpo = el("div", {}, skeleton(5));
  root.innerHTML = "";
  root.append(
    el("div", { class: "ativos-topo row between wrap" },
      el("div", {}, el("h1", { class: "page-title" }, t("Transferências entre plantas")),
        el("p", { class: "page-sub" }, t("Envio, trânsito e recebimento com conferência por QR · {inventario}", { inventario: state.dominioNaFrase }))),
      el("div", { class: "row wrap ativos-topo-acoes" }, exportar,
        state.podeEditar("movimentacoes") ? el("button", { class: "btn filled", type: "button", onclick: () => novaTransferencia(itens, recarregar),
          html: icon("add", 18) + " " + t("Nova transferência") }) : null)),
    corpo,
  );

  let plantas = [];
  try {
    const [dados, opcoes] = await Promise.all([api.get("/transferencias", { dominio: state.dominio }), api.get("/plantas/opcoes").catch(() => [])]);
    itens = dados.itens || [];
    plantas = opcoes || [];
  } catch (e) {
    corpo.replaceChildren(el("p", { class: "text-error" }, e.message));
    return;
  }
  if (!corpo.isConnected) return;
  if (!itens.length) {
    corpo.replaceChildren(emptyState("transferir", t("Nenhuma transferência"),
      t("Envie um equipamento para outra planta: o pedido passa pelas aprovações, segue para o envio e é conferido na chegada.")));
    return;
  }

  const abas = el("div", { class: "ativos-abas mon-abas", role: "tablist", "aria-label": t("Situação das transferências") });
  const siglas = [...new Set(itens.flatMap(transf => [transf.planta_origem, transf.planta_destino]).filter(Boolean))].sort();
  const filtroPlanta = (rotulo, valor, aoMudar) => {
    const sel = el("select", { "aria-label": rotulo },
      el("option", { value: "" }, t("{rotulo}: qualquer", { rotulo })), ...siglas.map(s => el("option", { value: s }, `${rotulo}: ${s}`)));
    sel.value = valor;
    const caixa = el("label", { class: "tr-filtro" + (valor ? " ativo" : ""), html: icon("plantas", 16) }, sel);
    sel.addEventListener("change", () => { aoMudar(sel.value); caixa.classList.toggle("ativo", !!sel.value); desenhar(); });
    return caixa;
  };
  const campoBusca = el("input", { type: "search", placeholder: t("Patrimônio ou nota"), "aria-label": t("Buscar transferência"), value: buscaAtual });
  campoBusca.addEventListener("input", () => { buscaAtual = campoBusca.value; desenharConteudo(); });
  const conteudo = el("div");
  corpo.replaceChildren(
    indicadores(itens, plantas),
    el("div", { class: "mon-barra" }, abas,
      el("div", { class: "mon-barra-direita tr-filtros" },
        filtroPlanta(t("Origem"), origemAtual, v => { origemAtual = v; }),
        filtroPlanta(t("Destino"), destinoAtual, v => { destinoAtual = v; }),
        el("label", { class: "ativos-busca mon-busca" }, el("span", { html: icon("search", 18) }), campoBusca))),
    conteudo,
    el("p", { class: "muted tr-rodape", html: icon("info", 15) + " " + t("Etapas: solicitada · aprovada · em trânsito · recebida e conferida. O equipamento só muda de planta na conferência da chegada.") }),
  );

  function filtrar(lista) {
    const termo = normalizar(buscaAtual);
    return lista.filter(transf => (!origemAtual || transf.planta_origem === origemAtual)
      && (!destinoAtual || transf.planta_destino === destinoAtual)
      && (!termo || normalizar(`${transf.patrimonio} ${transf.modelo || ""} ${transf.nota || ""} ${transf.lote || ""}`).includes(termo)));
  }

  function desenhar() { desenharAbas(); desenharConteudo(); }

  function desenharAbas() {
    const base = filtrar(itens);
    const opcoes = [["abertas", t("Abertas"), base.filter(emAndamento).length],
      ["concluidas", t("Concluídas"), base.filter(concluida).length],
      ["canceladas", t("Canceladas"), base.filter(cancelada).length]];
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
      : el("p", { class: "muted", style: "padding:24px 4px" }, t("Nenhuma transferência com esse filtro.")));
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
  const prazos = itens.filter(transf => transf.status === "recebida" && transf.enviado_em && transf.recebido_em
    && Date.now() - data(transf.recebido_em) >= desde * DIA && Date.now() - data(transf.recebido_em) < ate * DIA)
    .map(transf => (data(transf.recebido_em) - data(transf.enviado_em)) / DIA);
  return prazos.length ? prazos.reduce((s, v) => s + v, 0) / prazos.length : null;
}

function indicadores(itens) {
  const envio = itens.filter(aguardandoEnvio);
  const [origemTop, qtdTop] = maisComum(envio.map(transf => transf.planta_origem));
  const transito = itens.filter(transf => transf.status === "em_transito");
  const atrasadas = transito.filter(atrasada).length;
  const receber = itens.filter(transf => (transf.status === "em_transito" || (transf.status === "aprovada" && transf.requer_envio)) && noDestino(transf));
  const destinos = [...new Set(receber.map(transf => transf.planta_destino))];
  const media = mediaDeEntrega(itens, 0, 30);
  const anterior = mediaDeEntrega(itens, 30, 60);
  const dias = (n) => n.toLocaleString(LOCALE_NUMEROS, { maximumFractionDigits: 1 });
  let comparacao = t("Sem entregas conferidas em 30 dias");
  if (media != null) {
    comparacao = anterior == null ? t("nos últimos 30 dias") : [
      el("b", { class: media <= anterior ? "ativos-ok" : "ativos-aviso" },
        t("{valor} dia", { valor: `${media <= anterior ? "−" : "+"}${dias(Math.abs(media - anterior))}` })), " " + t("vs. mês passado")];
  }
  return el("div", { class: "mon-kpis" },
    kpi(t("Aguardando envio"), String(envio.length),
      envio.length ? plural(qtdTop, "{n} sai de {origem}", "{n} saem de {origem}", { origem: origemTop }) : t("Nada para despachar")),
    kpi(t("Em trânsito"), String(transito.length),
      atrasadas ? el("b", { class: "ativos-aviso" }, t("{atrasadas} há mais de {DIAS_ATRASO} dias", { atrasadas, DIAS_ATRASO }))
        : transito.length ? t("Nenhuma atrasada") : t("Nada a caminho"),
      atrasadas ? "aviso" : ""),
    kpi(t("Para você receber"), String(receber.length),
      receber.length ? plural(receber.length, "chega em {destinos} · confira pelo QR", "chegam em {destinos} · confira pelo QR", { destinos: destinos.slice(0, 2).join(", ") + (destinos.length > 2 ? "…" : "") })
        : t("Nada chegando para você")),
    kpi(t("Tempo médio de entrega"), media == null ? "—" : plural(media >= 1 && media < 2 ? 1 : 2, "{valor} dia", "{valor} dias", { valor: dias(media) }), comparacao),
  );
}

// ---------------------------------------------------------------------------
// Quadro das abertas
// ---------------------------------------------------------------------------
function quadro(base, todos, recarregar) {
  const recentes = base.filter(transf => (concluida(transf) && diasDesde(chegadaEm(transf)) <= 7) || transf.avaria_pendente)
    .sort((a, b) => (b.avaria_pendente - a.avaria_pendente) || (data(chegadaEm(b)) - data(chegadaEm(a))));
  // Tamanho de cada lote, contando o pedido inteiro (não só o que está filtrado).
  const lotes = new Map();
  for (const transf of todos) if (transf.lote) lotes.set(transf.lote, (lotes.get(transf.lote) || 0) + 1);
  // Primeiro o que dá para enviar agora, depois o que espera a sua decisão.
  const peso = (transf) => (podeEnviar(transf) ? 2 : 0) + (podeDecidir(transf) ? 1 : 0);
  const ordenarPorUrgencia = (a, b) => (peso(b) - peso(a)) || (data(a.criado_em) - data(b.criado_em));
  const colunas = [
    [t("Aguardando envio"), base.filter(aguardandoEnvio).sort(ordenarPorUrgencia)],
    [t("Em trânsito"), base.filter(transf => transf.status === "em_transito").sort((a, b) => data(a.enviado_em) - data(b.enviado_em))],
    [t("Recebidas · 7 dias"), recentes],
  ];
  return el("div", { class: "tr-quadro" }, ...colunas.map(([titulo, lista]) => coluna(titulo, lista, lotes, recarregar)));
}

function coluna(titulo, lista, lotes, recarregar) {
  const corpo = el("div", { class: "tr-coluna-corpo" });
  const desenhar = (todos) => {
    const visiveis = todos ? lista : lista.slice(0, MAX_POR_COLUNA);
    corpo.replaceChildren(...visiveis.map(transf => cartao(transf, lotes, recarregar)));
    if (!lista.length) corpo.append(el("p", { class: "muted tr-vazio" }, t("Nada aqui.")));
    const resto = lista.length - visiveis.length;
    if (resto > 0) corpo.append(el("button", { type: "button", class: "tr-mais", onclick: () => desenhar(true) },
      plural(resto, "+{n} transferência", "+{n} transferências")));
  };
  desenhar(false);
  return el("section", { class: "tr-coluna", "aria-label": titulo },
    el("h2", { class: "tr-coluna-titulo" }, titulo, el("span", {}, String(lista.length))), corpo);
}

/** As quatro etapas: solicitada, aprovada, em trânsito, recebida. */
function etapas(transf) {
  const feitas = { aguardando_destino: 1, aguardando_admin: 1, aprovada: transf.requer_envio ? 2 : 4, em_transito: 3 }[transf.status] ?? 4;
  return el("span", { class: "tr-etapas", "aria-label": t("Etapa {feitas} de 4", { feitas }) },
    ...[1, 2, 3, 4].map(n => el("i", { class: n <= feitas ? (n === 3 && atrasada(transf) ? "atraso" : "feito") : "" })));
}

function legenda(transf) {
  switch (transf.status) {
    case "aguardando_destino": return t("Solicitada {criado_em} por {solicitado_por}", { criado_em: quando(transf.criado_em), solicitado_por: transf.solicitado_por || "—" });
    case "aguardando_admin": return t("Falta a aprovação do administrador");
    case "aprovada": return transf.requer_envio ? t("Aprovada {aprovado_admin_em} · falta etiquetar e enviar", { aprovado_admin_em: quando(transf.aprovado_admin_em) }) : t("Aprovada");
    case "em_transito": return [t("Saiu {quando}", { quando: quando(transf.enviado_em) }), tServidor(transf.transporte), transf.nota].filter(Boolean).join(" · ");
    case "recebida": return `${transf.conferido_qr ? t("Conferida por QR") : t("Recebida")} · ${quando(transf.recebido_em)}`;
    case "transferida_direta": return t("Transferida direto · {criado_em}", { criado_em: quando(transf.criado_em) });
    default: return tServidor(transf.status_rotulo);
  }
}

/** O que dá para fazer agora com a transferência: `[nome, ação]`. A primeira é a principal. */
export function acoesDaTransferencia(transf, lotes, recarregar) {
  return [
    ...(podeDecidir(transf) ? [[t("Aprovar"), () => aprovar(transf, recarregar)], [t("Recusar"), () => recusar(transf, recarregar)]] : []),
    podeEnviar(transf) ? [t("Registrar envio"), () => enviar(transf, lotes, recarregar)] : null,
    podeReceber(transf) ? [t("Conferir chegada"), () => receber(transf, recarregar)] : null,
  ].filter(Boolean);
}

function cartao(transf, lotes, recarregar) {
  const qtdLote = transf.lote ? lotes.get(transf.lote) || 1 : 1;
  const selo = atrasada(transf) ? el("span", { class: "tr-selo aviso" }, t("Atrasada"))
    : qtdLote > 1 ? el("span", { class: "tr-selo" }, t("Lote {qtdLote} itens", { qtdLote }))
    : podeDecidir(transf) ? el("span", { class: "tr-selo acao" }, t("Sua aprovação")) : null;
  const recusa = t("Recusar");
  const acoes = acoesDaTransferencia(transf, lotes, recarregar).map(([nome, ao]) => el("button", { type: "button", class: `btn ${nome === recusa ? "outline" : "filled"} small`, onclick: ao }, nome));
  const avaria = transf.avaria_pendente ? [
    el("p", { class: "tr-avaria", html: icon("reporte", 16) }, t("Recebida com avaria: {avaria}", { avaria: transf.avaria })),
    noDestino(transf) && state.podeEditar("movimentacoes") ? el("div", { class: "tr-acoes" },
      el("button", { type: "button", class: "btn filled small", onclick: () => tratarAvaria(transf, "manutencao", recarregar) }, t("Abrir manutenção")),
      el("button", { type: "button", class: "btn outline small", onclick: () => tratarAvaria(transf, "ignorar", recarregar) }, t("Ignorar"))) : null,
  ] : [];
  const abrir = () => detalhe(transf, recarregar);
  return el("article", { class: "card tr-cartao" + (transf.avaria_pendente ? " avaria" : "") },
    el("div", { class: "tr-cartao-topo" },
      el("button", { type: "button", class: "tr-cartao-nome", onclick: abrir },
        el("b", {}, transf.patrimonio), el("span", { class: "muted" }, transf.modelo || t("sem modelo"))),
      selo),
    el("div", { class: "tr-rota" }, transf.planta_origem, el("span", { html: icon("setaDir", 16), "aria-label": t("para") }), transf.planta_destino),
    el("div", { class: "tr-situacao" }, etapas(transf), el("span", { class: "muted" }, legenda(transf))),
    ...avaria,
    acoes.length ? el("div", { class: "tr-acoes" }, ...acoes) : null);
}

// ---------------------------------------------------------------------------
// Concluídas e canceladas
// ---------------------------------------------------------------------------
function tabela(lista, recarregar) {
  return el("div", { class: "card ativos-tabela-caixa mon-tabela-caixa" },
    el("table", { class: "data ativos-tabela tr-tabela" },
      el("thead", {}, el("tr", {}, ...[t("Equipamento"), t("Rota"), t("Motivo"), t("Data"), t("Situação")].map(c => el("th", {}, c)))),
      el("tbody", {}, ...lista.map(transf => {
        const abrir = () => detalhe(transf, recarregar);
        return el("tr", { tabindex: 0, onclick: abrir,
          onkeydown: ev => { if ([t("Enter"), " "].includes(ev.key)) { ev.preventDefault(); abrir(); } } },
          el("td", {}, el("b", {}, transf.patrimonio), el("div", { class: "muted mon-tabela-sub" }, transf.modelo || t("sem modelo"))),
          el("td", {}, `${transf.planta_origem} → ${transf.planta_destino}`),
          el("td", {}, MOTIVO_ROTULO[transf.motivo] || transf.motivo),
          el("td", {}, fmtDate(cancelada(transf) ? transf.criado_em : chegadaEm(transf))),
          el("td", { class: transf.status === "recusada" ? "ativos-erro" : "" },
            transf.status === "recebida" && transf.avaria ? t("Recebida com avaria") : tServidor(transf.status_rotulo)));
      }))));
}

// ---------------------------------------------------------------------------
// Detalhe
// ---------------------------------------------------------------------------
function detalhe(transf, recarregar) {
  const passos = [
    [t("Solicitada"), transf.solicitado_por, transf.criado_em],
    transf.status === "transferida_direta" ? null : [t("Aprovada por quem recebe"), transf.aprovado_destino_por, transf.aprovado_destino_em],
    transf.status === "transferida_direta" ? null : [t("Aprovada pelo administrador"), transf.aprovado_admin_por, transf.aprovado_admin_em],
    transf.requer_envio ? [[t("Enviada"), tServidor(transf.transporte), transf.nota].filter(Boolean).join(" · "), transf.enviado_por, transf.enviado_em] : null,
    transf.requer_envio ? [transf.conferido_qr ? t("Recebida e conferida por QR") : t("Recebida"), transf.recebido_por, transf.recebido_em] : null,
    transf.status === "recusada" ? [t("Recusada: {motivo_recusa}", { motivo_recusa: transf.motivo_recusa || "" }), transf.recusado_por, "x"] : null,
  ].filter(Boolean);
  const menu = [
    state.podeEditar("movimentacoes") && emAndamento(transf) ? [t("Avisos por e-mail"), "email", () => { fechar(); editarAvisos("transferencia", transf.id, t("Avisos por e-mail — {patrimonio}", { patrimonio: transf.patrimonio })); }] : null,
    podeCancelar(transf) ? [t("Cancelar pedido"), "close", () => cancelar(transf, fechar, recarregar), true] : null,
    transf.manutencao_id ? [t("Ver manutenção"), "manutencoes", () => { fechar(); location.hash = "#/manutencoes"; }] : null,
  ].filter(Boolean);
  const { close: fechar } = dialog({
    title: `${transf.patrimonio} · ${transf.planta_origem} → ${transf.planta_destino}`,
    body: el("div", {},
      el("p", { class: "muted", style: "margin-top:0" }, `${transf.modelo || t("sem modelo")} · ${MOTIVO_ROTULO[transf.motivo] || transf.motivo}`
        + (transf.motivo_detalhe ? ` (${transf.motivo_detalhe})` : "") + (transf.lote ? " · " + t("lote {lote}", { lote: transf.lote }) : "")),
      el("ol", { class: "tr-linha" }, ...passos.map(([rotulo, quem, em]) => el("li", { class: em ? "feito" : "" },
        el("b", {}, rotulo), el("span", { class: "muted" }, em && em !== "x" ? `${quem || "—"} · ${fmtDate(em, true)}` : em === "x" ? quem || "" : t("pendente"))))),
      transf.observacoes ? el("p", {}, el("b", {}, t("Observações") + ": "), transf.observacoes) : null,
      transf.avaria ? el("p", { class: "tr-avaria", html: icon("reporte", 16) }, t("Avaria na chegada: {avaria}", { avaria: transf.avaria })) : null,
      menu.length ? el("div", { class: "row", style: "justify-content:flex-end" }, el("button", { type: "button", class: "btn text small",
        html: icon("dotsV", 18) + " " + t("Mais ações"), onclick: ev => menuDeAcoes(ev.currentTarget, menu) })) : null),
    actions: [{ label: t("Fechar"), variant: "text" }],
  });
}

// ---------------------------------------------------------------------------
// Ações
// ---------------------------------------------------------------------------
async function aprovar(transf, recarregar) {
  const ok = await confirmSheet(t("Aprovar transferência"),
    `${t("Aprovar a ida de {patrimonio} ({origem} → {destino})?", { patrimonio: transf.patrimonio, origem: transf.planta_origem, destino: transf.planta_destino })} ${
      transf.status === "aguardando_destino" ? t("Depois desta aprovação, o pedido segue para o administrador.")
        : t("Esta é a aprovação final: a origem já pode enviar. O equipamento muda de planta quando o destino conferir a chegada.")}`,
    { confirmLabel: t("Aprovar"), danger: false });
  if (!ok) return;
  try {
    await api.post(`/transferencias/${transf.id}/aprovar`);
    toast(t("Transferência aprovada"));
    recarregar();
  } catch (e) { mostrarErro(e, t("aprovar a transferência")); }
}

function recusar(transf, recarregar) {
  const motivo = el("textarea", { rows: "3", placeholder: t("Por que está recusando?") });
  const botao = el("button", { class: "btn danger", disabled: true, onclick: async () => {
    const dados = new FormData();
    dados.append("motivo_recusa", motivo.value.trim());
    try {
      await api.postForm(`/transferencias/${transf.id}/recusar`, dados);
      fechar();
      toast(t("Transferência recusada"));
      recarregar();
    } catch (e) { mostrarErro(e, t("recusar a transferência")); }
  } }, t("Recusar"));
  motivo.addEventListener("input", () => { botao.disabled = motivo.value.trim().length < 3; });
  const { close: fechar } = dialog({
    title: t("Recusar a transferência de {patrimonio}", { patrimonio: transf.patrimonio }),
    body: el("div", {}, el("p", { class: "muted", style: "margin-top:0" }, `${transf.planta_origem} → ${transf.planta_destino}`),
      el("div", { class: "field" }, el("label", {}, t("Motivo da recusa *")), motivo)),
    actions: [{ label: t("Cancelar"), variant: "text" }, { elemento: botao }],
  });
}

async function cancelar(transf, fecharDetalhe, recarregar) {
  if (!await confirmSheet(t("Cancelar pedido"), t("Cancelar a transferência de {patrimonio}?", { patrimonio: transf.patrimonio }), { confirmLabel: t("Cancelar pedido") })) return;
  try {
    await api.post(`/transferencias/${transf.id}/cancelar`);
    fecharDetalhe();
    toast(t("Pedido cancelado"));
    recarregar();
  } catch (e) { mostrarErro(e, t("cancelar a transferência")); }
}

/** Envio: transporte e nota. Num lote, dá para despachar todos os itens prontos juntos. */
function enviar(transf, lotes, recarregar) {
  const transporte = el("select", {}, // O valor gravado continua em português; só o rótulo muda.
    ...[["Malote", t("Malote")], ["Correios", t("Correios")], ["Transportadora", t("Transportadora")],
      ["Motorista da empresa", t("Motorista da empresa")], ["Em mãos", t("Em mãos")]].map(([v, rotulo]) => el("option", { value: v }, rotulo)));
  const nota = el("input", { maxlength: "80", placeholder: t("Nota fiscal, rastreio ou romaneio") });
  const prontos = transf.lote && (lotes.get(transf.lote) || 0) > 1 ? el("input", { type: "checkbox", checked: true }) : null;
  const botao = el("button", { class: "btn filled", onclick: async () => {
    botao.disabled = true;
    let alvos = [transf];
    if (prontos?.checked) {
      const dados = await api.get("/transferencias").catch(() => ({ itens: [] }));
      alvos = (dados.itens || []).filter(x => x.lote === transf.lote && podeEnviar(x));
    }
    let ok = 0;
    for (const alvo of alvos) {
      const form = new FormData();
      form.append("transporte", transporte.value);
      if (nota.value.trim()) form.append("nota", nota.value.trim());
      try { await api.postForm(`/transferencias/${alvo.id}/enviar`, form); ok++; }
      catch (e) { mostrarErro(e, t("registrar o envio de {patrimonio}", { patrimonio: alvo.patrimonio })); }
    }
    fechar();
    if (ok) toast(plural(ok, "Envio registrado", "{n} itens enviados"));
    recarregar();
  } }, t("Registrar envio"));
  const { close: fechar } = dialog({
    title: t("Enviar {patrimonio} para {planta_destino}", { patrimonio: transf.patrimonio, planta_destino: transf.planta_destino }),
    body: el("div", {},
      el("p", { class: "muted", style: "margin-top:0" }, t("Cole a etiqueta do equipamento antes de despachar: quem recebe confere a chegada lendo o QR, e só então ele passa para a outra planta.")),
      el("div", { class: "field" }, el("label", {}, t("Transporte *")), transporte),
      el("div", { class: "field" }, el("label", {}, t("Nota ou rastreio")), nota),
      prontos ? el("label", { class: "row", style: "gap:8px" }, prontos, t("Enviar junto os outros itens aprovados do lote")) : null),
    actions: [{ label: t("Cancelar"), variant: "text" }, { elemento: botao }],
  });
}

/** Conferência: o leitor de QR digita o código no campo; sem etiqueta, confirma à mão. */
function receber(transf, recarregar) {
  const codigo = el("input", { placeholder: t("Leia o QR da etiqueta ou digite o patrimônio"), autocomplete: "off" });
  const situacao = el("p", { class: "muted tr-conferencia" }, t("Aguardando a leitura…"));
  const comAvaria = el("input", { type: "checkbox" });
  const avaria = el("textarea", { rows: "2", placeholder: t("O que chegou danificado?"), class: "hidden" });
  comAvaria.addEventListener("change", () => avaria.classList.toggle("hidden", !comAvaria.checked));
  let conferido = false;
  const botao = el("button", { class: "btn filled" }, t("Confirmar sem QR"));
  const conferir = async () => {
    const texto = codigo.value.trim();
    if (!texto) return;
    try {
      const res = await api.post("/scanner/buscar", { codigo: texto });
      conferido = res.ativo?.id === transf.ativo_id;
      situacao.className = "tr-conferencia " + (conferido ? "ativos-ok" : "ativos-erro");
      situacao.textContent = conferido ? t("Conferido: {patrimonio} é o equipamento esperado.", { patrimonio: transf.patrimonio })
        : t("Este QR é de {lido}, não de {esperado}.", { lido: res.ativo?.patrimonio || t("outro item"), esperado: transf.patrimonio });
    } catch (e) {
      conferido = false;
      situacao.className = "tr-conferencia ativos-erro";
      situacao.textContent = e.message;
    }
    botao.textContent = conferido ? t("Confirmar recebimento") : t("Confirmar sem QR");
  };
  codigo.addEventListener("keydown", ev => { if (ev.key === "Enter") { ev.preventDefault(); conferir(); } });
  codigo.addEventListener("change", conferir);
  botao.addEventListener("click", async () => {
    if (comAvaria.checked && avaria.value.trim().length < 3) { toast(t("Descreva a avaria")); return; }
    const form = new FormData();
    form.append("conferido_qr", String(conferido));
    if (comAvaria.checked) form.append("avaria", avaria.value.trim());
    try {
      botao.disabled = true;
      await api.postForm(`/transferencias/${transf.id}/receber`, form);
      fechar();
      toast(comAvaria.checked ? t("Recebida com avaria: decida se abre manutenção") : t("Recebimento conferido"));
      recarregar();
    } catch (e) { mostrarErro(e, t("conferir o recebimento")); botao.disabled = false; }
  });
  const { close: fechar } = dialog({
    title: t("Conferir chegada de {patrimonio}", { patrimonio: transf.patrimonio }),
    body: el("div", {},
      el("p", { class: "muted", style: "margin-top:0" }, `${transf.modelo || t("sem modelo")} · ${transf.planta_origem} → ${transf.planta_destino}`
        + (transf.transporte ? ` · ${tServidor(transf.transporte)}` : "")),
      el("div", { class: "field" }, el("label", {}, t("QR da etiqueta")), codigo),
      situacao,
      el("label", { class: "row", style: "gap:8px;margin-top:8px" }, comAvaria, t("Chegou com avaria")),
      avaria),
    actions: [{ label: t("Cancelar"), variant: "text" }, { elemento: botao }],
  });
  setTimeout(() => codigo.focus(), 50);
}

async function tratarAvaria(transf, acao, recarregar) {
  if (acao === "ignorar" && !await confirmSheet(t("Ignorar avaria"),
    t("Dispensar o aviso de avaria de {patrimonio}? A observação fica registrada na transferência.", { patrimonio: transf.patrimonio }),
    { confirmLabel: t("Ignorar"), danger: false })) return;
  const form = new FormData();
  form.append("acao", acao);
  try {
    await api.postForm(`/transferencias/${transf.id}/avaria`, form);
    if (acao === "manutencao") toast(t("Manutenção aberta"), t("Ver manutenções"), () => { location.hash = "#/manutencoes"; });
    else toast(t("Aviso de avaria dispensado"));
    recarregar();
  } catch (e) { mostrarErro(e, acao === "manutencao" ? t("abrir a manutenção") : t("dispensar o aviso")); }
}

// ---------------------------------------------------------------------------
// Nova transferência: um ou vários equipamentos (vários viram um lote)
// ---------------------------------------------------------------------------
async function novaTransferencia(itens, recarregar) {
  const plantas = (await api.get("/plantas/opcoes").catch(() => [])).filter(p => p.ativa !== false);
  let avisos;
  try { avisos = blocoAvisos("transferencia", await carregarAvisos("transferencia")); } catch (e) { mostrarErro(e, t("abrir a transferência")); return; }
  const ocupados = new Set(itens.filter(emAndamento).map(transf => transf.ativo_id));
  const escolhidos = new Map();
  const busca = el("input", { type: "search", placeholder: t("Patrimônio, série ou modelo"), autocomplete: "off" });
  const resultados = el("div", { class: "tr-resultados" });
  const selecionados = el("div", { class: "tr-escolhidos" });
  const destino = el("select", {});
  const motivo = el("select", {}, ...Object.entries(MOTIVO_ROTULO).map(([v, l]) => el("option", { value: v }, l)));
  const detalheCampo = el("input", { placeholder: t("Descreva o motivo"), maxlength: "200" });
  const caixaDetalhe = el("div", { class: "field hidden" }, el("label", {}, t("Qual o motivo? *")), detalheCampo);
  const obs = el("textarea", { rows: "2", placeholder: t("Observações (opcional)") });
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
      el("button", { type: "button", class: "tr-tirar", "aria-label": t("Tirar {patrimonio}", { patrimonio: a.patrimonio }), html: icon("close", 14),
        onclick: () => { escolhidos.delete(a.id); desenharEscolhidos(); } }))));
    if (!escolhidos.size) selecionados.append(el("span", { class: "muted" }, t("Nenhum equipamento escolhido.")));
    atualizarDestinos();
    botao.textContent = escolhidos.size > 1 ? t("Solicitar {size} transferências", { size: escolhidos.size }) : t("Solicitar transferência");
  }
  let espera = null;
  busca.addEventListener("input", () => {
    clearTimeout(espera);
    espera = setTimeout(async () => {
      const termo = busca.value.trim();
      if (termo.length < 2) { resultados.replaceChildren(); return; }
      const dados = await api.get("/ativos", { page: 1, size: 8, search: termo, dominio: state.dominio }).catch(() => ({ items: [] }));
      resultados.replaceChildren(...dados.items.map(a => {
        const ocupado = ocupados.has(a.id);
        return el("button", { type: "button", class: "tr-resultado", disabled: ocupado || escolhidos.has(a.id),
          onclick: () => { escolhidos.set(a.id, a); desenharEscolhidos(); resultados.replaceChildren(); busca.value = ""; busca.focus(); } },
        el("b", {}, a.patrimonio), ` ${a.modelo || ""} · ${a.planta_sigla || "—"}`,
        ocupado ? el("span", { class: "muted" }, " · " + t("já em transferência")) : null);
      }));
    }, 250);
  });

  const botao = el("button", { class: "btn filled", onclick: async () => {
    if (!escolhidos.size) { toast(t("Escolha ao menos um equipamento")); return; }
    if (!destino.value) { toast(t("Escolha a planta de destino")); return; }
    if (motivo.value === "outro" && detalheCampo.value.trim().length < 3) { toast(t("Descreva o motivo da transferência")); return; }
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
      dialog({ title: `${plural(ok, "{n} solicitada", "{n} solicitadas")}, ${t("{n} não", { n: falhas.length })}`,
        body: el("ul", { style: "margin:0;padding-left:18px" }, ...falhas.map(f => el("li", {}, f))),
        actions: [{ label: t("Fechar"), variant: "filled" }] });
    } else {
      toast(exigir && !exigir.checked ? plural(ok, "{n} transferido direto", "{n} transferidos direto") : plural(ok, "{n} transferência solicitada", "{n} transferências solicitadas"));
    }
    recarregar();
  } }, t("Solicitar transferência"));

  const { close: fechar } = dialog({
    title: t("Nova transferência"),
    wide: true,
    body: el("div", {},
      el("div", { class: "field" }, el("label", {}, t("Equipamentos *")), busca, resultados, selecionados),
      el("div", { class: "field" }, el("label", {}, t("Para a planta *")), destino),
      el("div", { class: "field" }, el("label", {}, t("Motivo *")), motivo),
      caixaDetalhe,
      el("div", { class: "field" }, el("label", {}, t("Observações")), obs),
      exigir ? el("label", { class: "row", style: "gap:8px" }, exigir, t("Exigir aprovações (desmarque para transferir na hora)")) : null,
      el("p", { class: "muted" }, t("Vários equipamentos para a mesma planta formam um lote: aparecem juntos no quadro e podem ser enviados de uma vez.")),
      avisos.elemento),
    actions: [{ label: t("Cancelar"), variant: "text" }, { elemento: botao }],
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
  ...lista.map(transf => [transf.patrimonio, transf.modelo || "", transf.planta_origem, transf.planta_destino, MOTIVOS[transf.motivo] || transf.motivo,
    transf.status_rotulo, fmtDate(transf.criado_em, true), transf.solicitado_por || "", transf.transporte || "", transf.nota || "",
    transf.enviado_em ? fmtDate(transf.enviado_em, true) : "", transf.recebido_em ? fmtDate(transf.recebido_em, true) : "",
    transf.recebido_em ? (transf.conferido_qr ? "sim" : "não") : "", transf.avaria || "", transf.lote || ""])];
  const csv = linhas.map(l => l.map(v => `"${String(v).replace(/"/g, '""')}"`).join(";")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `transferencias-${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
