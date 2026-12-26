/**
 * Calendário de empréstimos — quando cada equipamento deve voltar e o que
 * está reservado.
 *
 * A grade (semana ou mês) marca no dia a devolução prevista, a reserva e o
 * atraso; ao lado ficam o que é para hoje, os atrasados e os próximos 7 dias.
 * As ações (receber, cobrar, novo empréstimo) são as mesmas da tela de
 * Empréstimos: o checklist e a vistoria não se repetem aqui.
 *
 * @module views/calendario
 */
import { api } from "../api.js";
import { ctx } from "../context.js";
import { state } from "../state.js";
import { filtroInventario } from "../filtro_inventario.js";
import { el, icon, dialog, skeleton, mostrarErro } from "../ui.js";
import { acoesDeEmprestimo } from "./emprestimos.js";
import { LOCALE, plural, t, tServidor } from "../idioma.js";

const DIAS = [t("Seg"), t("Ter"), t("Qua"), t("Qui"), t("Sex"), t("Sáb"), t("Dom")];
const DIAS_LONGOS = [t("domingo"), t("segunda"), t("terça"), t("quarta"), t("quinta"), t("sexta"), t("sábado")];
const MESES = [t("Janeiro"), t("Fevereiro"), t("Março"), t("Abril"), t("Maio"), t("Junho"),
  t("Julho"), t("Agosto"), t("Setembro"), t("Outubro"), t("Novembro"), t("Dezembro")];
const POR_DIA = 2; // etiquetas por dia no mês; o resto vira "+N"

let foco = new Date();          // um dia do período aberto
let modo = localStorage.getItem("nexus.calendario.modo") || "mes";   // mes | semana | lista
let raiz = null;

/** O mês no meio da frase: só o inglês mantém a maiúscula. */
const mesNaFrase = (d) => (LOCALE.startsWith("en") ? MESES[d.getMonth()] : MESES[d.getMonth()].toLowerCase());
const diaDoMes = (d) => t("{dia} de {mes}", { dia: d.getDate(), mes: mesNaFrase(d) });

const pad = (n) => String(n).padStart(2, "0");
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const local = (s) => { const [a, m, d] = String(s).slice(0, 10).split("-").map(Number); return new Date(a, m - 1, d); };
const somar = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
const segunda = (d) => somar(d, -((d.getDay() + 6) % 7));
const hojeIso = () => iso(new Date());
// Data sem fuso: "2026-12-18" é dia 18 em qualquer lugar (fmtDate leria como UTC).
const fmtDia = (s) => (s ? local(s).toLocaleDateString(LOCALE) : "—");

function periodo() {
  if (modo === "semana") {
    const ini = segunda(foco);
    return { ini, fim: somar(ini, 6) };
  }
  const primeiro = new Date(foco.getFullYear(), foco.getMonth(), 1);
  const ultimo = new Date(foco.getFullYear(), foco.getMonth() + 1, 0);
  const ini = segunda(primeiro);
  return { ini, fim: somar(segunda(ultimo), 6) };
}

function rotuloPeriodo() {
  if (modo !== "semana") return `${MESES[foco.getMonth()]} ${foco.getFullYear()}`;
  const { ini, fim } = periodo();
  return ini.getMonth() === fim.getMonth()
    ? `${ini.getDate()} – ${diaDoMes(fim)}`
    : [ini, fim].map((d) => t("{dia} de {mes}", { dia: d.getDate(), mes: mesNaFrase(d).slice(0, 3) })).join(" – ");
}

function mover(delta) {
  foco = modo === "semana" ? somar(foco, 7 * delta) : new Date(foco.getFullYear(), foco.getMonth() + delta, 1);
  renderCalendario(raiz);
}

const acoes = () => acoesDeEmprestimo(() => renderCalendario(raiz));
const podeAgir = () => state.podeEditar("emprestimos");

// --- detalhe ---------------------------------------------------------------
function verEvento(ev) {
  const reserva = ev.tipo === "reserva";
  const linhas = [
    [t("Equipamento"), `${ev.patrimonio || "—"} · ${ev.nome}`],
    [reserva ? t("Reservado para") : t("Com"), ev.pessoa],
    [t("Departamento"), ev.departamento],
    [t("Finalidade"), ev.finalidade],
    [reserva ? t("Retirada") : t("Saiu em"), fmtDia(reserva ? ev.data : ev.inicio)],
    [t("Devolução prevista"), ev.devolucao_prevista ? fmtDia(ev.devolucao_prevista) : t("sem prazo")],
    [t("Situação"), reserva ? t("Reservado") : ev.atrasado ? plural(ev.dias_atraso, "Atrasado há {n} dia", "Atrasado há {n} dias") : t("Com a pessoa")],
  ].filter(([, v]) => v);
  const corpo = el("dl", { class: "ca-detalhe" }, ...linhas.flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, String(v))]));
  if (ev.origem === "ativo") {
    corpo.append(el("p", { class: "muted", style: "grid-column:1/-1;margin:8px 0 0" },
      t("Marcado como emprestado na ficha do ativo, sem empréstimo registrado: receba pela ficha.")));
  }
  const a = acoes();
  const lista = [{ label: t("Fechar"), variant: "text" }];
  lista.push({ label: t("Ver o ativo"), variant: "outline", onClick: (close) => { close(); location.hash = `#/ativos?id=${ev.ativo_id}`; } });
  if (podeAgir() && ev.id) {
    if (reserva) lista.push({ label: t("Remarcar"), variant: "outline", onClick: (close) => { close(); a.mudarDatas(ev); } });
    else {
      if (ev.atrasado && ev.pode_cobrar) lista.push({ label: t("Cobrar"), variant: "outline", onClick: (close) => { close(); a.cobrar(ev); } });
      lista.push({ label: t("Receber"), variant: "filled", onClick: (close) => { close(); a.receber(ev); } });
    }
  }
  dialog({ title: reserva ? t("Reserva") : t("Devolução prevista"), body: corpo, actions: lista });
}

function verDia(dia, eventos, contratos) {
  const corpo = el("div", { class: "ca-dia-lista" });
  if (!eventos.length && !contratos.length) corpo.append(el("p", { class: "muted", style: "margin:0" }, t("Nada agendado para este dia.")));
  for (const ev of eventos) {
    corpo.append(el("button", { type: "button", class: `ca-linha ${tom(ev)}`, onclick: () => verEvento(ev) },
      el("span", { class: "ca-ponto" }),
      el("span", { class: "ca-linha-txt" }, el("b", {}, rotuloLongo(ev)), el("small", {}, subtitulo(ev))),
      el("span", { class: "muted" }, ev.tipo === "reserva" ? t("reserva") : ev.atrasado ? t("{dias_atraso}d de atraso", { dias_atraso: ev.dias_atraso }) : t("devolução"))));
  }
  for (const c of contratos) {
    corpo.append(el("div", { class: "ca-linha contrato" }, el("span", { class: "ca-ponto" }),
      el("span", { class: "ca-linha-txt" }, el("b", {}, t("Contrato {numero} vence", { numero: c.numero })),
        el("small", {}, [c.tipo, c.fornecedor, c.planta_sigla].filter(Boolean).join(" · "))),
      el("span", { class: "muted" }, t("contrato"))));
  }
  const acoesDia = [{ label: t("Fechar"), variant: "text" }];
  if (podeAgir() && iso(dia) >= hojeIso()) {
    acoesDia.push({ label: t("Reservar neste dia"), variant: "filled", onClick: (close) => { close(); acoes().novo({ dia: iso(dia) }); } });
  }
  dialog({ title: `${DIAS_LONGOS[dia.getDay()].replace(/^./, (x) => x.toUpperCase())}, ${diaDoMes(dia)}`,
    body: corpo, actions: acoesDia });
}

// --- etiquetas -------------------------------------------------------------
const tom = (ev) => (ev.tipo === "reserva" ? "reserva" : ev.atrasado ? "atrasado" : "devolucao");
const rotuloCurto = (ev) => (ev.tipo === "reserva" ? ev.nome : [ev.patrimonio, ev.nome].filter(Boolean).join(" · "));
const rotuloLongo = (ev) => (ev.tipo === "reserva" ? t("{nome} reservado", { nome: ev.nome }) : `${ev.patrimonio} · ${ev.nome}`);
const subtitulo = (ev) => [ev.tipo === "reserva" ? `${ev.patrimonio} · ${t("para {pessoa}", { pessoa: ev.pessoa })}` : t("com {pessoa}", { pessoa: ev.pessoa }), ev.departamento]
  .filter(Boolean).join(" · ");

function etiqueta(ev) {
  return el("button", { type: "button", class: `ca-item ${tom(ev)}`, title: `${rotuloLongo(ev)} — ${subtitulo(ev)}`,
    onclick: (e) => { e.stopPropagation(); verEvento(ev); } }, rotuloCurto(ev));
}

function etiquetaContrato(c, dia, eventos, contratos) {
  return el("button", { type: "button", class: "ca-item contrato", title: t("Contrato {numero} vence", { numero: c.numero }),
    onclick: (e) => { e.stopPropagation(); verDia(dia, eventos, contratos); } },
  el("span", { html: icon("contract", 12) }), c.numero);
}

// --- grade -----------------------------------------------------------------
function grade(dados) {
  const { ini, fim } = periodo();
  const semana = modo === "semana";
  const hoje = hojeIso();
  const porDia = new Map();
  for (const ev of dados.eventos) (porDia.get(ev.data) || porDia.set(ev.data, []).get(ev.data)).push(ev);
  const contratosPorDia = new Map();
  for (const c of dados.contratos) (contratosPorDia.get(c.fim) || contratosPorDia.set(c.fim, []).get(c.fim)).push(c);

  const corpo = el("div", { class: `ca-grade${semana ? " semana" : ""}`, role: "grid", "aria-label": rotuloPeriodo() },
    ...DIAS.map((d) => el("div", { class: "ca-cab", role: "columnheader" }, d)));
  for (let d = new Date(ini); d <= fim; d = somar(d, 1)) {
    const dia = new Date(d);
    const chave = iso(dia);
    const eventos = porDia.get(chave) || [];
    const contratos = contratosPorDia.get(chave) || [];
    const fora = !semana && dia.getMonth() !== foco.getMonth();
    const limite = semana ? Infinity : POR_DIA;
    const todos = [...contratos.map((c) => ({ c })), ...eventos.map((ev) => ({ ev }))];
    const visiveis = todos.slice(0, limite);
    const sobra = todos.length - visiveis.length;
    const celula = el("div", { class: `ca-dia${fora ? " fora" : ""}${chave === hoje ? " hoje" : ""}`, role: "gridcell",
      tabindex: "0", "aria-label": `${diaDoMes(dia)}: ${todos.length ? plural(todos.length, "{n} item", "{n} itens") : t("nada agendado")}` },
    el("span", { class: "ca-num" }, semana ? `${DIAS[(dia.getDay() + 6) % 7]} ${dia.getDate()}` : String(dia.getDate())),
    el("div", { class: "ca-itens" },
      ...visiveis.map((x) => (x.c ? etiquetaContrato(x.c, dia, eventos, contratos) : etiqueta(x.ev))),
      sobra > 0 ? el("button", { type: "button", class: "ca-item mais", onclick: (e) => { e.stopPropagation(); verDia(dia, eventos, contratos); } }, `+${sobra}`) : null));
    celula.addEventListener("click", () => verDia(dia, eventos, contratos));
    celula.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); verDia(dia, eventos, contratos); } });
    corpo.append(celula);
  }
  return el("div", { class: "card ca-quadro" }, corpo);
}

function lista(dados) {
  const dias = [...new Set([...dados.eventos.map((e) => e.data), ...dados.contratos.map((c) => c.fim)])].sort();
  if (!dias.length) return el("div", { class: "card ca-quadro" }, el("p", { class: "muted ca-vazio" }, t("Nada agendado neste mês.")));
  return el("div", { class: "card ca-quadro ca-lista" }, ...dias.map((dia) => {
    const d = local(dia);
    return el("section", {},
      el("h3", { class: dia === hojeIso() ? "hoje" : "" }, `${DIAS_LONGOS[d.getDay()].replace(/^./, (x) => x.toUpperCase())}, ${diaDoMes(d)}`),
      ...dados.eventos.filter((e) => e.data === dia).map((ev) => el("button", { type: "button", class: `ca-linha ${tom(ev)}`, onclick: () => verEvento(ev) },
        el("span", { class: "ca-ponto" }),
        el("span", { class: "ca-linha-txt" }, el("b", {}, rotuloLongo(ev)), el("small", {}, subtitulo(ev))),
        el("span", { class: "muted" }, ev.tipo === "reserva" ? t("reserva") : ev.atrasado ? t("{dias_atraso}d de atraso", { dias_atraso: ev.dias_atraso }) : t("devolução")))),
      ...dados.contratos.filter((c) => c.fim === dia).map((c) => el("div", { class: "ca-linha contrato" }, el("span", { class: "ca-ponto" }),
        el("span", { class: "ca-linha-txt" }, el("b", {}, t("Contrato {numero} vence", { numero: c.numero })),
          el("small", {}, [c.tipo, c.fornecedor].filter(Boolean).join(" · "))), el("span", { class: "muted" }, t("contrato")))));
  }));
}

// --- painéis ao lado -------------------------------------------------------
function painelHoje(dados) {
  const agora = new Date();
  const amanha = iso(somar(agora, 1));
  const linhas = dados.hoje.map((ev) => {
    const reserva = ev.tipo === "reserva";
    const titulo = reserva ? ev.data === amanha ? t("{nome} sai amanhã", { nome: ev.nome }) : t("{nome} sai hoje", { nome: ev.nome }) : t("{patrimonio} volta hoje", { patrimonio: ev.patrimonio });
    const sub = reserva ? [ev.patrimonio, t("reserva de {pessoa}", { pessoa: ev.pessoa }), ev.departamento].filter(Boolean).join(" · ")
      : `${ev.nome} · ${t("com {pessoa}", { pessoa: ev.pessoa })}`;
    let botao = null;
    if (podeAgir() && ev.id) {
      botao = reserva
        ? (ev.data === hojeIso() ? el("button", { type: "button", class: "btn outline ca-btn", onclick: () => acoes().retirar(ev) }, t("Entregar")) : null)
        : el("button", { type: "button", class: "btn outline ca-btn", onclick: () => acoes().receber(ev) }, t("Receber"));
    }
    return el("div", { class: `ca-pendencia ${tom(ev)}` },
      el("span", { class: "ca-pendencia-ic", html: icon(reserva ? "calendario" : "historico", 18) }),
      el("button", { type: "button", class: "ca-pendencia-txt", onclick: () => verEvento(ev) }, el("b", {}, titulo), el("small", {}, sub)),
      botao);
  });
  return el("section", { class: "card ca-painel" },
    el("h2", { class: "section-title" }, t("Hoje · {DIAS_LONGOS}, {agora}", { DIAS_LONGOS: DIAS_LONGOS[agora.getDay()], agora: agora.getDate() })),
    linhas.length ? el("div", {}, ...linhas)
      : el("p", { class: "muted ca-vazio" }, t("Nenhuma devolução nem retirada para hoje ou amanhã.")));
}

function painelAtrasados(dados) {
  if (!dados.atrasados.length) return null;
  return el("section", { class: "card ca-painel" },
    el("h2", { class: "section-title" }, t("Atrasados")),
    ...dados.atrasados.slice(0, 5).map((ev) => el("div", { class: "ca-pendencia atrasado" },
      el("span", { class: "ca-pendencia-ic", html: icon("alerta", 18) }),
      el("button", { type: "button", class: "ca-pendencia-txt", onclick: () => verEvento(ev) },
        el("b", {}, `${ev.patrimonio} · ${ev.nome}`),
        el("small", {}, `${plural(ev.dias_atraso, "{n} dia", "{n} dias")} · ${t("com {pessoa}", { pessoa: ev.pessoa })}`)),
      podeAgir() && ev.id && ev.pode_cobrar
        ? el("button", { type: "button", class: "btn outline ca-btn", onclick: () => acoes().cobrar(ev) }, t("Cobrar"))
        : null)),
    dados.atrasados.length > 5
      ? el("button", { type: "button", class: "btn text", onclick: () => ctx.navigate("emprestimos") }, t("Ver os {n} atrasados", { n: dados.atrasados.length }))
      : null);
}

function painelProximos(dados) {
  return el("section", { class: "card ca-painel" },
    el("h2", { class: "section-title" }, t("Próximos 7 dias")),
    dados.proximos.length
      ? el("ol", { class: "ca-linha-tempo" }, ...dados.proximos.map((p) => el("li", { class: p.tipo },
        el("button", { type: "button", onclick: () => { foco = local(p.data); if (modo === "lista") modo = "mes"; renderCalendario(raiz); } },
          el("b", {}, tServidor(p.titulo)), el("small", {}, tServidor(p.detalhe))))))
      : el("p", { class: "muted ca-vazio" }, t("Nada previsto para a próxima semana.")));
}

// --- tela ------------------------------------------------------------------
export async function renderCalendario(root) {
  raiz = root;
  ctx.setTitle(t("Calendário"));
  ctx.setFab(null);

  const trocarModo = (m) => { modo = m; localStorage.setItem("nexus.calendario.modo", m); renderCalendario(root); };
  const corpo = el("div", {}, skeleton(4));
  root.replaceChildren(
    el("div", { class: "ca-topo" },
      el("div", {}, el("h1", { class: "page-title" }, t("Calendário de empréstimos")),
        el("p", { class: "page-sub" }, t("Quando cada equipamento deve voltar e o que está reservado"))),
      el("div", { class: "ca-topo-acoes" },
        el("button", { type: "button", class: `btn outline${modo === "lista" ? " on" : ""}`, "aria-pressed": String(modo === "lista"),
          onclick: () => trocarModo(modo === "lista" ? "mes" : "lista"), html: icon(modo === "lista" ? "calendario" : "doc", 18) + (modo === "lista" ? " " + t("Calendário") : " " + t("Lista")) }),
        podeAgir() ? el("button", { type: "button", class: "btn filled", onclick: () => acoes().novo(),
          html: icon("add", 18) + " " + t("Novo empréstimo") }) : null)),
    filtroInventario() || "",
    corpo,
  );

  const { ini, fim } = modo === "lista"
    ? { ini: new Date(foco.getFullYear(), foco.getMonth(), 1), fim: new Date(foco.getFullYear(), foco.getMonth() + 1, 0) }
    : periodo();
  let dados;
  try {
    const [agenda, contratos] = await Promise.all([
      api.get("/calendario/agenda", { inicio: iso(ini), fim: iso(fim), dominio: state.dominioConsulta }),
      // Contrato é acessório: se a rota falhar, a agenda continua útil.
      state.podeModulo("contratos") ? api.get("/calendario/contratos", { inicio: iso(ini), fim: iso(fim) }).catch(() => []) : [],
    ]);
    dados = { ...agenda, contratos: (Array.isArray(contratos) ? contratos : []).map((c) => ({ ...c, fim: String(c.fim).slice(0, 10) })) };
  } catch (e) {
    corpo.replaceChildren(el("div", { class: "card" }, el("p", { class: "text-error" }, e.message)));
    mostrarErro(e);
    return;
  }
  if (!corpo.isConnected) return;

  const legenda = [["devolucao", t("Devolução prevista")], ["reserva", t("Reserva")], ["atrasado", t("Atrasado")]];
  if (dados.contratos.length) legenda.push(["contrato", t("Contrato vencendo")]);
  const barra = el("div", { class: "ca-barra" },
    el("div", { class: "ca-nav" },
      el("button", { type: "button", class: "ca-seta", title: modo === "semana" ? t("Semana anterior") : t("Mês anterior"),
        "aria-label": modo === "semana" ? t("Semana anterior") : t("Mês anterior"), onclick: () => mover(-1), html: icon("chevL", 18) }),
      el("h2", { class: "ca-mes" }, rotuloPeriodo()),
      el("button", { type: "button", class: "ca-seta", title: modo === "semana" ? t("Próxima semana") : t("Próximo mês"),
        "aria-label": modo === "semana" ? t("Próxima semana") : t("Próximo mês"), onclick: () => mover(1), html: icon("chevR", 18) }),
      el("button", { type: "button", class: "btn outline ca-hoje", onclick: () => { foco = new Date(); renderCalendario(root); } }, t("Hoje"))),
    el("div", { class: "ca-legenda" }, ...legenda.map(([k, r]) => el("span", { class: k }, el("i"), r))),
    modo === "lista" ? null : el("div", { class: "ca-segmento", role: "group", "aria-label": t("Visão") },
      ...[["semana", t("Semana")], ["mes", t("Mês")]].map(([k, r]) => el("button", { type: "button", class: modo === k ? "on" : "",
        "aria-pressed": String(modo === k), onclick: () => trocarModo(k) }, r))));

  corpo.replaceChildren(
    barra,
    el("div", { class: "ca-layout" },
      el("div", { class: "ca-principal" },
        modo === "lista" ? lista(dados) : grade(dados),
        !dados.eventos.length && !dados.contratos.length && modo !== "lista"
          ? el("p", { class: "muted ca-vazio" }, t("Nenhuma devolução ou reserva neste período. Registre um empréstimo para ele aparecer aqui."))
          : null),
      el("aside", { class: "ca-lateral" }, painelHoje(dados), painelAtrasados(dados), painelProximos(dados))),
  );
}
