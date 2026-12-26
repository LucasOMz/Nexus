/**
 * Empréstimos — a agenda dos equipamentos de reserva.
 *
 * Reserva → Retirada (termo + conferência) → Uso → Devolução (conferência)
 * → Vistoria. A agenda mostra a semana de cada equipamento; arrastar uma
 * reserva remarca as datas, e clicar num dia vazio já abre a reserva dele.
 * Os painéis do lado trazem o que pede ação: quem atrasou e quem devolve hoje.
 *
 * A tela não decide o ciclo: pergunta ao servidor quais passos são válidos e
 * mostra o motivo quando não são.
 *
 * @module views/emprestimos
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { filtroInventario } from "../filtro_inventario.js";
import { el, icon, toast, dialog, confirmSheet, emptyState, skeleton, fmtDate, mostrarErro } from "../ui.js";
import { menuDeAcoes } from "./ativos.js";
import { blocoAvisos, carregarAvisos, editarAvisos } from "./avisos_email.js";
import { LOCALE, plural, t, tServidor } from "../idioma.js";

const ROTULO = {
  reservado: t("Reservado"), retirado: t("Em uso"), devolvido: t("Aguardando vistoria"),
  vistoriado: t("Concluído"), cancelado: t("Cancelado"),
};
const TOM = { reservado: "reservado", retirado: "retirado", devolvido: "devolvido", vistoriado: "ok", cancelado: "" };
const DIA = 86400000;

// O estado fica no módulo: a tela é redesenhada a cada ação e não pode
// perder a aba, a semana nem a busca.
let abaAtual = "agenda";
let semanaAtual = null;          // segunda-feira (YYYY-MM-DD); null = esta semana
let buscaAtual = "";
let raiz = null;
let aoMudarFora = null;

/**
 * As ações do empréstimo para outra tela usar (o Calendário), sem duplicar
 * o checklist, a vistoria e a cobrança. `aoMudar` redesenha quem chamou.
 */
export function acoesDeEmprestimo(aoMudar) {
  aoMudarFora = aoMudar;
  return { receber, cobrar, novo: abrirReserva, mudarDatas, cancelar, retirar };
}

// --- datas ---------------------------------------------------------------
const pad = (n) => String(n).padStart(2, "0");
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const local = (s) => new Date(String(s).slice(0, 10) + "T12:00");
const somar = (d, dias) => new Date(d.getTime() + dias * DIA);
const diasEntre = (a, b) => Math.round((local(b) - local(a)) / DIA);
const paraApi = (s) => (s ? `${s}T12:00:00Z` : null);

function rotuloSemana(inicio) {
  const a = local(inicio), b = somar(a, 6);
  const mes = (d) => d.toLocaleDateString(LOCALE, { month: "long" });
  if (a.getMonth() === b.getMonth()) return `${a.getDate()} – ${t("{dia} de {mes}", { dia: b.getDate(), mes: mes(b) })}`;
  return [a, b].map((d) => t("{dia} de {mes}", { dia: d.getDate(), mes: mes(d).slice(0, 3) })).join(" – ");
}

function quandoVolta(item, hoje) {
  if (!item.devolucao_prevista) return t("sem prazo");
  const d = diasEntre(hoje, item.devolucao_prevista);
  if (d === 0) return t("devolve hoje");
  if (d === 1) return t("devolve amanhã");
  const dia = local(item.devolucao_prevista).toLocaleDateString(LOCALE, d > -7 && d < 7 ? { weekday: "long" } : { day: "2-digit", month: "2-digit" });
  return d < 0 ? t("devia voltar {dia}", { dia: dia.replace("-feira", "") }) : t("devolve {dia}", { dia: dia.replace("-feira", "") });
}

/** Redesenha depois de uma ação, sem perder o ponto da página onde se estava. */
async function recarregar() {
  if (!raiz?.isConnected) {
    // Ação disparada de outra tela (o Calendário): ela se redesenha.
    aoMudarFora?.();
    return;
  }
  const y = window.scrollY;
  await renderEmprestimos(raiz);
  window.scrollTo(0, y);
}

// =========================================================================
export async function renderEmprestimos(root) {
  raiz = root;
  ctx.setTitle(t("Empréstimos"));
  ctx.setFab(null);

  const corpo = el("div", {}, skeleton(4));
  root.replaceChildren(
    el("div", { class: "ativos-topo row between wrap" },
      el("div", {}, el("h1", { class: "page-title" }, t("Empréstimos")),
        el("p", { class: "page-sub" }, t("Equipamentos de reserva · {inventario}", { inventario: state.escopoNaFrase }))),
      el("div", { class: "row wrap ativos-topo-acoes" },
        el("button", { class: "btn outline", type: "button", onclick: verChecklist, html: icon("contagens", 18) + " " + t("Checklist") }),
        state.podeEditar("emprestimos") ? el("button", { class: "btn filled", type: "button", onclick: () => abrirReserva(),
          html: icon("add", 18) + " " + t("Novo empréstimo") }) : null)),
    filtroInventario() || "",
    corpo,
  );

  let dados, checklist;
  try {
    [dados, checklist] = await Promise.all([
      api.get("/emprestimos/painel", { dominio: state.dominioConsulta, ...(semanaAtual ? { inicio: semanaAtual } : {}) }),
      carregarChecklist("devolucao").catch(() => []),
    ]);
  } catch (e) {
    corpo.replaceChildren(el("p", { class: "text-error" }, e.message));
    return;
  }
  if (!corpo.isConnected) return;
  if (!dados.equipamentos.length) {
    corpo.replaceChildren(emptyState("loan", t("Nenhum equipamento de reserva ainda"),
      t("Registre o primeiro empréstimo: o equipamento entra na agenda e a retirada, a devolução e a vistoria ficam acompanhadas aqui.")));
    return;
  }

  const principal = el("div", { class: "ct-principal" });
  corpo.replaceChildren(
    indicadores(dados),
    el("div", { class: "ct-layout emp-layout" },
      principal,
      el("aside", { class: "ct-lateral" }, painelAtrasados(dados), painelHoje(dados, checklist))),
  );
  desenharPrincipal(principal, dados);
}

// --- indicadores ---------------------------------------------------------
function kpi(rotulo, valor, sub, tom = "") {
  return el("div", { class: "card mon-kpi " + tom },
    el("div", { class: "mon-kpi-rotulo" }, rotulo),
    el("div", { class: "mon-kpi-valor" }, valor),
    el("div", { class: "mon-kpi-sub" }, ...[sub].flat().filter((v) => v !== null && v !== "")));
}

function indicadores(dados) {
  const r = dados.resumo;
  const tipos = Object.entries(r.por_categoria).sort((a, b) => b[1] - a[1]).map(([nome, n]) => `${n} ${nome}`);
  const primeiro = dados.atrasados[0];
  const hora = r.lembrete_em ? new Date(r.lembrete_em).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }) : null;
  return el("div", { class: "mon-kpis" },
    kpi(t("Com alguém agora"), String(r.com_alguem),
      r.com_alguem ? tipos.slice(0, 3).join(" · ") : (r.reservados ? plural(r.reservados, "{n} reserva marcada", "{n} reservas marcadas") : t("Todos os equipamentos na TI"))),
    kpi(t("Atrasados"), String(r.atrasados),
      primeiro ? `${primeiro.patrimonio} · ${plural(primeiro.dias_atraso, "{n} dia", "{n} dias")} · ${primeiro.pessoa}` : t("Nenhuma devolução atrasada"),
      r.atrasados ? "erro" : ""),
    kpi(t("Devolvem hoje"), String(r.devolvem_hoje),
      !r.devolvem_hoje ? t("Nenhuma devolução para hoje") : hora ? t("lembrete enviado às {hora}", { hora }) : t("lembrete automático por e-mail")),
    kpi(t("Disponíveis para retirar"), String(r.disponiveis), plural(r.total_reserva, "de {n} equipamento de reserva", "de {n} equipamentos de reserva")),
  );
}

// --- abas e conteúdo principal ------------------------------------------
function desenharPrincipal(principal, dados) {
  const abas = el("div", { class: "ativos-abas mon-abas", role: "tablist", "aria-label": t("Visão dos empréstimos") },
    ...[["agenda", t("Agenda"), null], ["lista", t("Lista"), dados.abertos.length], ["historico", t("Histórico"), null]].map(([chave, rotulo, qtd]) =>
      el("button", { type: "button", role: "tab", class: "ativos-aba" + (abaAtual === chave ? " ativa" : ""),
        "aria-selected": String(abaAtual === chave), onclick: () => { abaAtual = chave; desenharPrincipal(principal, dados); } },
      rotulo, qtd != null ? el("span", { class: "ativos-aba-qtd" }, String(qtd)) : null)));

  let direita;
  const conteudo = el("div");
  if (abaAtual === "agenda") {
    const mudar = (dias) => { semanaAtual = iso(somar(local(dados.semana.inicio), dias)); recarregar(); };
    const ehEsta = dados.semana.inicio <= dados.semana.hoje && dados.semana.hoje <= dados.semana.fim;
    direita = el("div", { class: "mon-barra-direita emp-semana" },
      el("div", { class: "emp-semana-nav" },
        el("button", { type: "button", class: "icon-btn", "aria-label": t("Semana anterior"), onclick: () => mudar(-7), html: icon("chevL", 18) }),
        el("span", {}, rotuloSemana(dados.semana.inicio)),
        el("button", { type: "button", class: "icon-btn", "aria-label": t("Próxima semana"), onclick: () => mudar(7), html: icon("chevR", 18) })),
      el("button", { type: "button", class: "btn outline small", disabled: ehEsta, onclick: () => { semanaAtual = null; recarregar(); } }, t("Hoje")));
    conteudo.append(agenda(dados));
  } else {
    const campo = el("input", { type: "search", placeholder: t("Equipamento ou pessoa"), "aria-label": t("Buscar empréstimo"), value: buscaAtual });
    direita = el("div", { class: "mon-barra-direita" },
      el("label", { class: "ativos-busca mon-busca" }, el("span", { html: icon("search", 18) }), campo));
    if (abaAtual === "lista") {
      const pintar = () => conteudo.replaceChildren(listaAbertos(dados));
      let espera = null;
      campo.addEventListener("input", () => { buscaAtual = campo.value; clearTimeout(espera); espera = setTimeout(pintar, 150); });
      pintar();
    } else {
      let espera = null;
      campo.addEventListener("input", () => { buscaAtual = campo.value; clearTimeout(espera); espera = setTimeout(() => historico(conteudo), 320); });
      historico(conteudo);
    }
  }
  principal.replaceChildren(el("div", { class: "mon-barra" }, abas, direita), conteudo);
}

// --- agenda --------------------------------------------------------------
function rotuloFaixa(f) {
  if (f.atrasado) return `${plural(f.dias_atraso, "Atrasado {n} dia", "Atrasado {n} dias")} · ${f.pessoa}`;
  if (f.situacao === "devolvido") return `${f.pessoa} · ${t("devolvido")}`;
  return f.finalidade ? `${f.pessoa} · ${f.finalidade}` : f.pessoa;
}

function agenda(dados) {
  const { inicio, hoje } = dados.semana;
  const dias = [...Array(7)].map((_, i) => iso(somar(local(inicio), i)));
  const colHoje = dias.indexOf(hoje);

  const cabeca = el("div", { class: "emp-linha emp-cabeca" },
    el("div", { class: "emp-nome" }, t("Equipamento")),
    ...dias.map((d, i) => {
      const data = local(d);
      return el("div", { class: "emp-dia" + (i === colHoje ? " hoje" : ""), style: `grid-column:${i + 2}` },
        `${data.toLocaleDateString(LOCALE, { weekday: "short" }).replace(".", "")} ${data.getDate()}`);
    }));

  const linhas = dados.equipamentos.map((eq) => {
    const linha = el("div", { class: "emp-linha" },
      el("div", { class: "emp-nome" }, el("b", {}, eq.nome), el("span", { class: "muted" }, eq.patrimonio || "—")));
    dias.forEach((d, i) => {
      const livre = !eq.faixas.some((f) => f.inicio <= d && d <= f.fim);
      const celula = el(state.podeEditar("emprestimos") && livre && d >= hoje ? "button" : "div", {
        class: "emp-celula" + (i === colHoje ? " hoje" : ""), style: `grid-column:${i + 2}`,
      });
      if (celula.tagName === "BUTTON") {
        celula.type = "button";
        celula.title = t("Reservar {patrimonio} a partir de {d}", { patrimonio: eq.patrimonio || eq.nome, d: local(d).toLocaleDateString(LOCALE) });
        celula.setAttribute("aria-label", celula.title);
        celula.addEventListener("click", () => abrirReserva({ ativo: { id: eq.ativo_id, patrimonio: eq.patrimonio, nome: eq.nome }, dia: d }));
      }
      linha.append(celula);
    });
    for (const f of eq.faixas) linha.append(faixa(f, dias, linha));
    return linha;
  });

  return el("div", { class: "card emp-agenda" },
    el("div", { class: "emp-grade" }, cabeca, ...linhas),
    el("div", { class: "emp-legenda" },
      el("span", { class: "emp-chave retirado" }, t("Retirado")),
      el("span", { class: "emp-chave reservado" }, t("Reservado")),
      el("span", { class: "emp-chave atrasado" }, t("Atrasado")),
      el("span", { class: "emp-chave devolvido" }, t("Devolvido")),
      state.podeEditar("emprestimos") ? el("span", { class: "muted emp-legenda-dica" }, t("Arraste para remarcar uma reserva · clique num dia livre para reservar")) : null));
}

function faixa(f, dias, linha) {
  const ini = Math.max(0, diasEntre(dias[0], f.inicio));
  const fim = Math.min(6, diasEntre(dias[0], f.fim));
  const tom = f.atrasado ? "atrasado" : TOM[f.situacao] || "";
  const arrasta = state.podeEditar("emprestimos") && f.situacao === "reservado";
  const b = el("button", {
    type: "button",
    class: `emp-faixa ${tom}` + (f.inicio < dias[0] ? " corta-ini" : "") + (f.fim > dias[6] ? " corta-fim" : "") + (arrasta ? " arrasta" : ""),
    style: `grid-column:${ini + 2} / ${fim + 3}`,
    title: t("{patrimonio} · {pessoa} · {inicio} a {fim}", { patrimonio: f.patrimonio, pessoa: f.pessoa, inicio: local(f.inicio).toLocaleDateString(LOCALE), fim: local(f.fim).toLocaleDateString(LOCALE) }),
  }, rotuloFaixa(f));

  if (!arrasta) {
    b.addEventListener("click", () => abrirDetalhe(f));
    return b;
  }
  // Arrastar na horizontal remarca a reserva; um toque sem arrastar abre o detalhe.
  let x0 = null, largura = 0, moveu = 0;
  b.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0) return;
    x0 = ev.clientX; moveu = 0;
    largura = (linha.clientWidth - linha.firstChild.offsetWidth) / 7;
    b.setPointerCapture(ev.pointerId);
  });
  b.addEventListener("pointermove", (ev) => {
    if (x0 == null) return;
    moveu = ev.clientX - x0;
    if (Math.abs(moveu) > 4) { b.classList.add("arrastando"); b.style.transform = `translateX(${moveu}px)`; }
  });
  const soltar = async (ev, cancelado) => {
    if (x0 == null) return;
    x0 = null;
    b.classList.remove("arrastando");
    b.style.transform = "";
    if (cancelado) return;
    if (Math.abs(moveu) <= 4) { abrirDetalhe(f); return; }
    const delta = Math.round(moveu / largura);
    if (!delta) return;
    const ret = iso(somar(local(f.retirada_prevista || f.inicio), delta));
    const dev = iso(somar(local(f.devolucao_prevista || f.fim), delta));
    if (ret < dias[0] && ret < iso(new Date())) { toast(t("A reserva não pode começar no passado")); return; }
    try {
      await api.post(`/emprestimos/${f.id}/datas`, { retirada_prevista: paraApi(ret), devolucao_prevista: paraApi(dev) });
      toast(t("Reserva remarcada para {ret}", { ret: local(ret).toLocaleDateString(LOCALE) }));
      recarregar();
    } catch (e) { mostrarErro(e, t("remarcar a reserva")); }
  };
  b.addEventListener("pointerup", (ev) => soltar(ev, false));
  b.addEventListener("pointercancel", (ev) => soltar(ev, true));
  b.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); abrirDetalhe(f); } });
  return b;
}

// --- lista dos abertos ---------------------------------------------------
const normalizar = (espera) => String(espera || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().trim();

function seloSituacao(item) {
  if (item.atrasado) return el("span", { class: "emp-selo atrasado" }, plural(item.dias_atraso, "Atrasado {n} dia", "Atrasado {n} dias"));
  return el("span", { class: "emp-selo " + (TOM[item.situacao] || "") }, ROTULO[item.situacao] || item.situacao);
}

function listaAbertos(dados) {
  const termo = normalizar(buscaAtual);
  const itens = dados.abertos.filter((i) => !termo || normalizar(`${i.patrimonio} ${i.modelo} ${i.pessoa} ${i.finalidade}`).includes(termo));
  if (!itens.length) return el("p", { class: "muted", style: "padding:24px 4px" }, termo ? t("Nenhum empréstimo com essa busca.") : t("Nenhum empréstimo em aberto."));
  const hoje = dados.semana.hoje;
  return el("div", { class: "card ativos-tabela-caixa mon-tabela-caixa" },
    el("table", { class: "data ativos-tabela emp-tabela" },
      el("thead", {}, el("tr", {}, ...[t("Equipamento"), t("Com quem"), t("Situação"), t("Saída"), t("Devolução"), ""].map((c) => el("th", {}, c)))),
      el("tbody", {}, ...itens.map((i) => el("tr", { tabindex: 0, onclick: (ev) => { if (!ev.target.closest(".emp-mais")) abrirDetalhe(i); },
        onkeydown: (ev) => { if (ev.key === "Enter") abrirDetalhe(i); } },
        el("td", {}, el("b", {}, i.patrimonio || "—"), el("div", { class: "muted mon-tabela-sub" }, i.modelo || i.categoria || "—")),
        el("td", {}, i.pessoa, i.finalidade ? el("div", { class: "muted mon-tabela-sub" }, i.finalidade) : null),
        el("td", {}, seloSituacao(i)),
        el("td", { class: "emp-col-data" }, fmtDate(i.retirado_em || i.retirada_prevista || i.inicio + "T12:00")),
        el("td", { class: "emp-col-data" + (i.atrasado ? " ativos-erro" : "") },
          i.situacao === "devolvido" ? t("devolvido") : i.devolucao_prevista ? fmtDate(i.devolucao_prevista) : t("sem prazo"),
          i.situacao === "retirado" && i.devolucao_prevista ? el("div", { class: "muted mon-tabela-sub" }, quandoVolta(i, hoje)) : null),
        el("td", { class: "emp-col-acao" }, state.podeEditar("emprestimos") ? el("button", { type: "button", class: "icon-btn emp-mais", "aria-label": t("Ações"),
          html: icon("dotsV", 18), onclick: (ev) => menuDeAcoes(ev.currentTarget, acoesDe(i)) }) : null))))));
}

function acoesDe(i) {
  const lista = [];
  if (i.situacao === "reservado") lista.push([t("Registrar retirada"), "loan", () => retirar(i)], [t("Remarcar"), "calendario", () => mudarDatas(i)]);
  if (i.situacao === "retirado") lista.push([t("Receber e vistoriar"), "check", () => receber(i)], [t("Estender prazo"), "calendario", () => mudarDatas(i)],
    [t("Cobrar devolução"), "enviar", () => cobrar(i)]);
  if (i.situacao === "devolvido") lista.push([t("Vistoriar"), "check", () => vistoriar(i)]);
  lista.push([t("Ver detalhes"), "info", () => abrirDetalhe(i)]);
  if (i.situacao === "reservado") lista.push([t("Cancelar reserva"), "close", () => cancelar(i), true]);
  return lista;
}

// --- histórico -----------------------------------------------------------
async function historico(caixa, pagina = 1, anteriores = []) {
  if (pagina === 1) caixa.replaceChildren(skeleton(3));
  let r;
  try {
    r = await api.get("/emprestimos", { encerrados: true, page: pagina, size: 30, ...(buscaAtual.trim() ? { search: buscaAtual.trim() } : {}) });
  } catch (e) { caixa.replaceChildren(el("p", { class: "text-error" }, e.message)); return; }
  const itens = [...anteriores, ...r.items];
  if (!itens.length) {
    caixa.replaceChildren(el("p", { class: "muted", style: "padding:24px 4px" }, buscaAtual ? t("Nada no histórico com essa busca.") : t("Nenhum empréstimo encerrado ainda.")));
    return;
  }
  const periodo = (i) => i.situacao === "cancelado" ? t("não saiu")
    : `${fmtDate(i.retirado_em)} → ${fmtDate(i.devolvido_em)}`;
  caixa.replaceChildren(
    el("div", { class: "card ativos-tabela-caixa mon-tabela-caixa" },
      el("table", { class: "data ativos-tabela emp-tabela" },
        el("thead", {}, el("tr", {}, ...[t("Equipamento"), t("Com quem"), t("Período"), t("Resultado")].map((c) => el("th", {}, c)))),
        el("tbody", {}, ...itens.map((i) => el("tr", {},
          el("td", {}, el("b", {}, i.ativo_patrimonio || `#${i.ativo_id}`), i.finalidade ? el("div", { class: "muted mon-tabela-sub" }, i.finalidade) : null),
          el("td", {}, i.retirado_por || "—"),
          el("td", { class: "emp-col-data" }, periodo(i)),
          el("td", {}, i.situacao === "cancelado" ? el("span", { class: "emp-selo" }, t("Cancelado"))
            : i.tem_avaria ? el("span", { class: "emp-selo atrasado" }, t("Voltou com avaria")) : el("span", { class: "emp-selo ok" }, t("Voltou sem avaria")))))))),
    itens.length < r.total
      ? el("div", { class: "row", style: "justify-content:center;margin-top:12px" },
        el("button", { type: "button", class: "btn outline", onclick: () => historico(caixa, pagina + 1, itens) }, t("Carregar mais ({v})", { v: r.total - itens.length })))
      : "",
  );
}

// --- painéis do lado -----------------------------------------------------
function painelAtrasados(dados) {
  const itens = dados.atrasados;
  const hoje = dados.semana.hoje;
  return el("section", { class: "card ct-painel" },
    el("h2", { class: "ct-painel-titulo" }, itens.length > 1 ? t("Atrasados ({n})", { n: itens.length }) : t("Atrasado")),
    ...(itens.length ? itens.slice(0, 4).map((i) => el("div", { class: "ct-decidir" },
      el("span", { class: "ct-decidir-icone erro", html: icon("historico", 19) }),
      el("div", { class: "ct-decidir-texto" },
        el("button", { type: "button", class: "ct-decidir-nome", onclick: () => abrirDetalhe(i) }, `${i.patrimonio}${i.modelo ? " · " + i.modelo : ""}`),
        el("div", { class: "muted" }, `${i.pessoa} · ${quandoVolta(i, hoje)}`),
        i.ultima_cobranca_em ? el("div", { class: "muted emp-cobrado" }, t("cobrado em {ultima_cobranca_em}", { ultima_cobranca_em: fmtDate(i.ultima_cobranca_em, true) })) : null,
        state.podeEditar("emprestimos") ? el("div", { class: "ct-decidir-acoes" },
          el("button", { type: "button", class: "btn filled small", onclick: () => cobrar(i), html: icon("enviar", 16) + " " + t("Cobrar") }),
          el("button", { type: "button", class: "btn outline small", onclick: () => mudarDatas(i) }, t("Estender")),
          el("button", { type: "button", class: "btn outline small", onclick: () => receber(i) }, t("Receber"))) : null)))
      : [el("p", { class: "ativos-ok emp-vazio" }, t("Nenhuma devolução atrasada."))]),
    itens.length > 4 ? el("p", { class: "muted ct-painel-nota" }, t("E mais {v} na aba Lista.", { v: itens.length - 4 })) : null);
}

function painelHoje(dados, checklist) {
  const hoje = dados.semana.hoje;
  const paraVistoriar = dados.abertos.filter((i) => i.situacao === "devolvido");
  const itens = [...dados.devolvem_hoje, ...paraVistoriar];
  const nomes = checklist.map((c) => c.rotulo.toLowerCase());
  return el("section", { class: "card ct-painel" },
    el("h2", { class: "ct-painel-titulo" }, t("Devolução de hoje")),
    ...(itens.length ? itens.slice(0, 5).map((i) => el("div", { class: "ct-decidir emp-hoje" },
      el("span", { class: "ct-decidir-icone ok", html: icon(i.situacao === "devolvido" ? "check" : "ativos", 19) }),
      el("div", { class: "ct-decidir-texto" },
        el("button", { type: "button", class: "ct-decidir-nome", onclick: () => abrirDetalhe(i) }, `${i.patrimonio}${i.modelo ? " · " + i.modelo : ""}`),
        el("div", { class: "muted" }, `${i.pessoa} · ${i.situacao === "devolvido" ? t("já devolveu, falta vistoriar") : quandoVolta(i, hoje)}`)),
      state.podeEditar("emprestimos") ? el("button", { type: "button", class: "btn outline small emp-hoje-acao",
        onclick: () => (i.situacao === "devolvido" ? vistoriar(i) : receber(i)) }, t("Vistoriar")) : null))
      : [el("p", { class: "muted emp-vazio" }, t("Nada para receber hoje."))]),
    el("p", { class: "muted ct-painel-nota emp-nota", html: icon("contagens", 16) },
      nomes.length ? t("A vistoria usa o checklist: {nomes}", { nomes: nomes.slice(0, 4).join(", ") + (nomes.length > 4 ? "…" : ".") })
        : t("Sem checklist de devolução: cadastre os itens em Administração.")));
}

// --- detalhe -------------------------------------------------------------
async function abrirDetalhe(item) {
  let e;
  try { e = await api.get(`/emprestimos/${item.id}`); } catch (err) { mostrarErro(err); return; }
  const linha = (rotulo, valor) => valor ? el("div", { class: "emp-det-linha" }, el("span", { class: "muted" }, rotulo), el("span", {}, valor)) : null;
  const alerta = e.alerta || {};
  const passos = state.podeEditar("emprestimos") ? acoesDe({ ...item, situacao: e.situacao }).filter(([r]) => r !== t("Ver detalhes")) : [];
  const d = dialog({
    title: `${item.patrimonio || e.ativo_patrimonio}${item.modelo ? " · " + item.modelo : ""}`,
    body: el("div", {},
      el("div", { class: "row", style: "gap:8px;margin-bottom:12px" }, seloSituacao({ ...item, situacao: e.situacao })),
      linha(e.situacao === "reservado" ? t("Para") : t("Com"), e.retirado_por),
      linha(t("Finalidade"), e.finalidade),
      linha(t("Reservado em"), fmtDate(e.reservado_em, true)),
      linha(e.retirado_em ? t("Retirado em") : t("Retirada prevista"), e.retirado_em ? fmtDate(e.retirado_em, true) : e.retirada_prevista ? fmtDate(e.retirada_prevista) : t("assim que reservado")),
      linha(t("Devolução prevista"), e.devolucao_prevista ? fmtDate(e.devolucao_prevista) : t("sem prazo")),
      linha(t("Devolvido em"), e.devolvido_em ? fmtDate(e.devolvido_em, true) : null),
      item.ultima_cobranca_em ? linha(t("Última cobrança"), fmtDate(item.ultima_cobranca_em, true)) : null,
      alerta.nivel > 0 ? el("div", { class: `recado ${alerta.nivel >= 3 ? "erro" : "info"}`, style: "margin-top:12px" }, tServidor(alerta.mensagem)) : null,
      e.tem_avaria ? el("div", { class: "recado erro", style: "margin-top:8px" }, t("Avaria registrada na devolução.")) : null,
      e.pendencias?.length ? el("p", { class: "muted", style: "margin:12px 0 0;font-size:.85rem" }, t("Pendente: {pendencias}", { pendencias: e.pendencias.map(tServidor).join(" · ") })) : null),
    actions: [
      ...passos.map(([rotulo, , acao, perigo], n) => ({
        label: rotulo, variant: perigo ? "text" : n === 0 ? "filled" : "outline", onClick: (close) => { close(); acao(); },
      })),
      state.podeEditar("emprestimos") && ["reservado", "retirado"].includes(e.situacao)
        ? { label: t("Avisos por e-mail"), variant: "text", onClick: (close) => { close(); editarAvisos("emprestimo", item.id, t("Avisos por e-mail — {patrimonio}", { patrimonio: item.patrimonio || e.ativo_patrimonio })); } } : null,
      { label: t("Fechar"), variant: "text" },
    ].filter(Boolean),
  });
  return d;
}

// --- ações ---------------------------------------------------------------
async function cobrar(i) {
  try {
    const r = await api.post(`/emprestimos/${i.id}/cobrar`, {});
    toast(t("Cobrança enviada para {para}", { para: r.para }));
    recarregar();
  } catch (e) { mostrarErro(e, t("enviar a cobrança")); }
}

async function cancelar(i) {
  if (!(await confirmSheet(t("Cancelar reserva"), t("Descartar a reserva de {patrimonio} para {pessoa}?", { patrimonio: i.patrimonio, pessoa: i.pessoa }), { confirmLabel: t("Cancelar reserva"), danger: true }))) return;
  try {
    await api.post(`/emprestimos/${i.id}/cancelar`, {});
    toast(t("Reserva cancelada"));
    recarregar();
  } catch (e) { mostrarErro(e); }
}

/** Estende o prazo (em uso) ou remarca as duas datas (reservado). */
function mudarDatas(i) {
  const reservado = i.situacao === "reservado";
  const hoje = iso(new Date());
  const prevista = i.devolucao_prevista ? String(i.devolucao_prevista).slice(0, 10) : null;
  const sugestao = iso(somar(local(prevista && prevista > hoje ? prevista : hoje), 7));
  const retirada = el("input", { type: "date", min: hoje, value: (i.retirada_prevista ? String(i.retirada_prevista).slice(0, 10) : i.inicio) || hoje });
  const devolucao = el("input", { type: "date", min: hoje, value: reservado ? (prevista || "") : sugestao });
  const atalhos = reservado ? null : el("div", { class: "row wrap", style: "gap:6px;margin-top:8px" },
    ...[[3, t("+3 dias")], [7, t("+1 semana")], [14, t("+2 semanas")]].map(([n, r]) => el("button", { type: "button", class: "chip",
      onclick: () => { devolucao.value = iso(somar(local(prevista && prevista > hoje ? prevista : hoje), n)); } }, r)));
  dialog({
    title: reservado ? t("Remarcar reserva — {patrimonio}", { patrimonio: i.patrimonio }) : t("Estender prazo — {patrimonio}", { patrimonio: i.patrimonio }),
    body: el("div", {},
      el("p", { class: "muted", style: "margin-top:0" }, reservado
        ? t("Reserva de {pessoa}. As datas não podem cruzar com outro empréstimo do equipamento.", { pessoa: i.pessoa })
        : prevista
        ? t("{pessoa} está com o equipamento desde {retirado}; o prazo era {prazo}.", { pessoa: i.pessoa, retirado: fmtDate(i.retirado_em), prazo: fmtDate(prevista + "T12:00") })
        : t("{pessoa} está com o equipamento.", { pessoa: i.pessoa })),
      reservado ? el("div", { class: "field" }, el("label", {}, t("Retirada")), retirada) : null,
      el("div", { class: "field" }, el("label", {}, reservado ? t("Devolução prevista") : t("Novo prazo de devolução")), devolucao, atalhos)),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: reservado ? t("Remarcar") : t("Estender"), variant: "filled", onClick: async (close) => {
        if (!devolucao.value && !reservado) { mostrarErro(new Error(t("Escolha o novo prazo."))); return; }
        const corpo = { devolucao_prevista: paraApi(devolucao.value) };
        if (reservado) corpo.retirada_prevista = paraApi(retirada.value);
        try {
          await api.post(`/emprestimos/${i.id}/datas`, corpo);
          close();
          toast(reservado ? t("Reserva remarcada") : t("Prazo estendido até {value}", { value: local(devolucao.value).toLocaleDateString(LOCALE) }));
          recarregar();
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
}

const retirar = (i) => conferir(i, "entrega").then((r) => { if (r) recarregar(); });

/** Recebe de volta (checklist da devolução) e já segue para a vistoria. */
async function receber(i) {
  const r = await conferir(i, "devolucao");
  if (!r) return;
  recarregar();
  vistoriar({ ...i, tem_avaria: r.tem_avaria, situacao: "devolvido" });
}

async function carregarChecklist(momento, dominio = state.dominioConsulta) {
  const r = await api.get("/emprestimos/checklist/modelo", { dominio });
  return (r || []).filter((i) => (momento === "entrega" ? i.na_entrega : i.na_devolucao));
}

/** Conferência da retirada ou da devolução. Resolve com o empréstimo atualizado, ou null. */
async function conferir(i, momento) {
  let itens;
  try { itens = await carregarChecklist(momento, i.dominio || undefined); } catch (e) { mostrarErro(e); return null; }
  if (!itens.length) {
    mostrarErro(new Error(t("Nenhum item de checklist cadastrado. Cadastre em Administração antes de conferir.")));
    return null;
  }
  const entrega = momento === "entrega";
  const marcados = {};
  const linhas = itens.map((c) => {
    const cb = el("input", { type: "checkbox" });
    cb.checked = true;
    marcados[c.rotulo] = cb;
    return el("label", { class: "opcao" }, cb,
      el("span", { class: "opcao-texto" },
        el("span", { class: "opcao-titulo" }, c.rotulo),
        c.ajuda ? el("span", { class: "opcao-dica" }, c.ajuda) : null));
  });
  const termo = el("input", { type: "checkbox" });
  const obs = el("textarea", { rows: 2, placeholder: entrega ? t("Ex.: com capa e mouse") : t("Ex.: tela com risco no canto") });

  return new Promise((resolver) => {
    let feito = null;
    const d = dialog({
      title: entrega ? t("Retirada — {patrimonio}", { patrimonio: i.patrimonio }) : t("Devolução — {patrimonio}", { patrimonio: i.patrimonio }),
      wide: true,
      body: el("div", {},
        el("p", { class: "muted", style: "margin:0 0 12px" }, entrega
          ? t("Entregando para {pessoa}. Confira o estado do equipamento: é esta conferência que permite cobrar depois.", { pessoa: i.pessoa })
          : t("Recebendo de {pessoa}. Desmarque o que voltou com problema: o que estava bom na entrega e voltou pior conta como avaria.", { pessoa: i.pessoa })),
        ...linhas,
        el("div", { class: "field", style: "margin-top:10px" }, el("label", {}, t("Observações")), obs),
        entrega ? el("label", { class: "opcao", style: "margin-top:12px" }, termo,
          el("span", { class: "opcao-texto" },
            el("span", { class: "opcao-titulo" }, t("Termo de responsabilidade assinado")),
            el("span", { class: "opcao-dica" }, t("Ao marcar, o sistema registra o termo com data e assinatura digital.")))) : null),
      actions: [
        { label: t("Cancelar"), variant: "text" },
        { label: entrega ? t("Registrar retirada") : t("Registrar devolução"), variant: "filled", onClick: async (close) => {
          const corpo = {
            itens: itens.map((c) => ({ rotulo: c.rotulo, ok: marcados[c.rotulo].checked })),
            observacoes: obs.value.trim() || null,
            confirmar_termo: entrega ? termo.checked : false,
          };
          try {
            const r = await api.post(`/emprestimos/${i.id}/${entrega ? "retirar" : "devolver"}`, corpo);
            feito = r;
            if (r.laudo?.avarias?.length) toast(plural(r.laudo.avarias.length, "{n} avaria registrada", "{n} avarias registradas"));
            else toast(entrega ? t("Retirada registrada") : t("Devolução registrada"));
            close();
          } catch (e) { mostrarErro(e); }
        } },
      ],
    });
    // Fechou sem registrar (fora da caixa ou em Cancelar): resolve com null.
    const vigia = new MutationObserver(() => {
      if (!d.overlay.isConnected) { vigia.disconnect(); resolver(feito); }
    });
    vigia.observe(document.body, { childList: true });
  });
}

function vistoriar(i) {
  const cb = el("input", { type: "checkbox" });
  cb.checked = !!i.tem_avaria;
  dialog({
    title: t("Vistoria — {patrimonio}", { patrimonio: i.patrimonio }),
    body: el("div", {},
      el("p", { class: "muted", style: "margin:0 0 12px" }, t("Concluir o ciclo deste empréstimo? O equipamento volta a ficar disponível para reserva.")),
      i.tem_avaria
        ? el("label", { class: "opcao" }, cb,
          el("span", { class: "opcao-texto" },
            el("span", { class: "opcao-titulo" }, t("Abrir manutenção")),
            el("span", { class: "opcao-dica" }, t("A devolução apontou avaria. Cria a ordem de serviço com a descrição já preenchida."))))
        : el("div", { class: "recado info" }, t("Nenhuma avaria na devolução — nada a consertar."))),
    actions: [
      { label: t("Depois"), variant: "text" },
      { label: t("Concluir vistoria"), variant: "filled", onClick: async (close) => {
        try {
          const r = await api.post(`/emprestimos/${i.id}/vistoriar`, { abrir_manutencao: !!i.tem_avaria && cb.checked });
          close();
          toast(r.manutencao_id ? t("Concluído — manutenção aberta") : t("Empréstimo concluído"));
          recarregar();
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
}

async function verChecklist() {
  let entrega, devolucao;
  try { [entrega, devolucao] = await Promise.all([carregarChecklist("entrega"), carregarChecklist("devolucao")]); } catch (e) { mostrarErro(e); return; }
  const bloco = (titulo, itens) => el("div", { class: "emp-check-bloco" },
    el("h3", {}, titulo),
    itens.length ? el("ol", {}, ...itens.map((c) => el("li", {}, c.rotulo, c.ajuda ? el("div", { class: "muted" }, c.ajuda) : null)))
      : el("p", { class: "muted" }, t("Nenhum item.")));
  dialog({
    title: t("Checklist de empréstimo"),
    body: el("div", {},
      el("p", { class: "muted", style: "margin-top:0" }, t("O que se confere com a pessoa na retirada e na devolução. Comparar as duas é o que revela a avaria.")),
      el("div", { class: "emp-check" }, bloco(t("Na retirada"), entrega), bloco(t("Na devolução"), devolucao))),
    actions: [
      { label: t("Fechar"), variant: "text" },
      state.isAdmin ? { label: t("Editar itens"), variant: "filled", onClick: (close) => { close(); location.hash = "#/admin?aba=checklist"; } } : null,
    ].filter(Boolean),
  });
}

// --- nova reserva --------------------------------------------------------
/**
 * @param {{ativo?: {id:number, patrimonio:string, nome:string}, dia?: string}} [preset]
 *   Vindo da agenda: o equipamento e o dia já escolhidos.
 */
async function abrirReserva(preset = {}) {
  let avisos;
  try { avisos = blocoAvisos("emprestimo", await carregarAvisos("emprestimo")); } catch (e) { mostrarErro(e, t("abrir o empréstimo")); return; }
  const hoje = iso(new Date());
  // --- equipamento ---------------------------------------------------------
  // A busca do servidor cobre patrimônio, nº de série, modelo, marca, hostname e IP.
  const busca = el("input", { placeholder: t("Patrimônio, nº de série, hostname ou IP") });
  const resultados = el("div", { class: "busca-ativos" });
  const escolhido = el("div", { class: "ativo-escolhido oculto" });

  // --- pessoa ----------------------------------------------------------------
  // Procura nos usuários (nome ou e-mail); sem achar, vale o nome digitado —
  // nem todo mundo que leva um equipamento tem conta no sistema.
  const buscaPessoa = el("input", { placeholder: t("Nome ou e-mail — ou digite um nome livre") });
  const listaPessoas = el("div", { class: "busca-ativos" });
  const pessoaEscolhida = el("div", { class: "ativo-escolhido oculto" });

  const inicio = el("input", { type: "date", min: hoje, value: preset.dia && preset.dia > hoje ? preset.dia : hoje });
  const fim = el("input", { type: "date", min: hoje });
  const finalidade = el("input", { maxlength: 200, placeholder: t("Ex.: visita a cliente, treinamento, viagem") });
  inicio.addEventListener("change", () => { fim.min = inicio.value || hoje; if (fim.value && fim.value < inicio.value) fim.value = inicio.value; });

  let ativo = null;
  let pessoa = null;
  let seq = 0;
  let timer = null;
  let usuarios = [];
  api.get("/usuarios").then((r) => { usuarios = r || []; }).catch(() => {});

  function mostrarAtivo(a, host, detalhe) {
    ativo = a;
    escolhido.classList.remove("oculto");
    escolhido.replaceChildren(
      el("span", { class: "chip" }, a.patrimonio || a.numero_serie || `#${a.id}`),
      el("span", { class: "muted", style: "font-size:12.5px;margin-left:8px" }, detalhe || ""),
      preset.ativo ? "" : el("button", { type: "button", class: "btn text small", style: "margin-left:auto",
        onclick: () => { ativo = null; escolhido.classList.add("oculto"); busca.classList.remove("oculto"); busca.focus(); } }, t("Trocar")));
    busca.classList.add("oculto");
  }
  if (preset.ativo) mostrarAtivo(preset.ativo, "", preset.ativo.nome);

  busca.addEventListener("input", () => {
    clearTimeout(timer);
    const termo = busca.value.trim();
    if (termo.length < 2) { resultados.innerHTML = ""; resultados.classList.remove("aberto"); return; }
    timer = setTimeout(async () => {
      const meu = ++seq;
      try {
        const r = await api.get("/ativos", { search: termo, size: 12, dominio: state.dominioConsulta });
        if (meu !== seq) return;
        resultados.innerHTML = "";
        resultados.classList.add("aberto");
        if (!r.items?.length) { resultados.append(el("div", { class: "busca-vazia" }, t("Nenhum ativo encontrado."))); return; }
        for (const a of r.items) {
          const host = a.ti?.hostname || a.hostname || "";
          const modelo = [a.marca, a.modelo].filter(Boolean).join(" ");
          resultados.append(el("button", {
            type: "button", class: "busca-item",
            onclick: () => {
              busca.value = "";
              resultados.innerHTML = "";
              resultados.classList.remove("aberto");
              mostrarAtivo(a, host, [a.numero_serie, host, modelo].filter(Boolean).join(" · "));
            },
          }, el("b", {}, a.patrimonio || a.numero_serie || t("(sem identificação)")),
          host ? el("span", { class: "busca-host" }, host) : null,
          el("span", { class: "busca-modelo" }, modelo)));
        }
      } catch { /* busca auxiliar */ }
    }, 250);
  });

  buscaPessoa.addEventListener("input", () => {
    pessoa = null;
    avisos.definirPessoa({ nome: buscaPessoa.value.trim() });
    pessoaEscolhida.classList.add("oculto");
    const alvo = normalizar(buscaPessoa.value);
    if (alvo.length < 2) { listaPessoas.innerHTML = ""; listaPessoas.classList.remove("aberto"); return; }
    const achados = usuarios.filter((u) => normalizar(u.nome).includes(alvo) || normalizar(u.email).includes(alvo)).slice(0, 8);
    listaPessoas.innerHTML = "";
    listaPessoas.classList.add("aberto");
    if (!achados.length) {
      listaPessoas.append(el("div", { class: "busca-vazia" }, t("Nenhum usuário com esse nome. O texto digitado será usado como está.")));
      return;
    }
    for (const u of achados) {
      listaPessoas.append(el("button", {
        type: "button", class: "busca-item",
        onclick: () => {
          pessoa = u;
          avisos.definirPessoa(u);
          listaPessoas.innerHTML = "";
          listaPessoas.classList.remove("aberto");
          pessoaEscolhida.classList.remove("oculto");
          pessoaEscolhida.replaceChildren(el("span", { class: "chip" }, u.nome),
            el("span", { class: "muted", style: "font-size:12.5px;margin-left:8px" }, u.email || ""));
        },
      }, el("b", {}, u.nome), el("span", { class: "busca-modelo" }, u.email || "")));
    }
  });

  dialog({
    title: t("Novo empréstimo"),
    wide: true,
    body: el("div", {},
      el("div", { class: "field" }, el("label", {}, t("Equipamento")), busca, escolhido, resultados),
      el("div", { class: "field" }, el("label", {}, t("Para quem")), buscaPessoa, pessoaEscolhida, listaPessoas),
      el("div", { class: "emp-datas" },
        el("div", { class: "field" }, el("label", {}, t("Retirada")), inicio),
        el("div", { class: "field" }, el("label", {}, t("Devolução prevista")), fim)),
      el("div", { class: "field" }, el("label", {}, t("Finalidade")), finalidade),
      el("p", { class: "dica" },
        t("A retirada é registrada depois, com o termo e a conferência. Com data futura, dá para reservar um equipamento que ainda está com outra pessoa, desde que as datas não se cruzem.")),
      avisos.elemento),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Reservar"), variant: "filled", onClick: async (close) => {
        if (!ativo) { mostrarErro(new Error(t("Escolha o equipamento na lista."))); return; }
        const nomeLivre = buscaPessoa.value.trim();
        if (!pessoa && !nomeLivre) { mostrarErro(new Error(t("Informe para quem é o empréstimo."))); return; }
        const avisar = await avisos.ler();
        if (!avisar) return;
        try {
          await api.post("/emprestimos", {
            avisos: avisar,
            ativo_id: ativo.id,
            // Id E nome: o nome fica no registro mesmo se a conta for removida.
            usuario_id: pessoa?.id ?? null,
            retirado_por_nome: pessoa ? pessoa.nome : nomeLivre,
            finalidade: finalidade.value.trim() || null,
            retirada_prevista: inicio.value && inicio.value > hoje ? paraApi(inicio.value) : null,
            devolucao_prevista: paraApi(fim.value),
          });
          close();
          toast(t("Empréstimo reservado"));
          recarregar();
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
}
