/**
 * Contagens (inventário cíclico) — contagem física, sala por sala.
 *
 * * **quadro** — indicadores, as contagens por situação, as divergências à
 *   espera de decisão (mover, extraviado, cadastrar) e as salas atrasadas
 * * **divergências** — em tela cheia: conforme, não encontrado e não cadastrado
 *
 * A tela de divergências é o que dá sentido ao trabalho: sem ela, escanear
 * milhares de itens não prova nada a uma auditoria.
 *
 * @module views/contagens
 */
import { api } from "../api.js";
import { ROTULO_INVENTARIO, state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, confirmSheet, emptyState, skeleton, fmtDate, fmtMoneyCurto, mostrarErro } from "../ui.js";
import { loadLookups } from "../lookups.js";
import { abrirLeitura, nomeDaContagem, NOME_DA_PLANTA, NOME_DA_SALA } from "./contagem_leitura.js";
import { abrirNovoAtivo } from "./ativos.js";
import { IDIOMA, LOCALE, LOCALE_NUMEROS, plural, t, tServidor } from "../idioma.js";

// Em espanhol a contagem é "el recuento": a situação fica no masculino.
const situacao = (texto) => (IDIOMA === "es" ? texto.replace(/a(s?)$/, "o$1") : texto);
let aba = "abertas";
let busca = "";
let filtroPlanta = "";
let lookupsCache = null;
let quadro = null;

const ROTULO_STATUS = {
  aberta: situacao(t("Aberta")),
  em_contagem: t("Em contagem"),
  finalizada: t("Para aprovar"),
  aprovada: situacao(t("Aprovada")),
  cancelada: situacao(t("Cancelada")),
};

const ABAS = [["abertas", situacao(t("Abertas"))], ["aprovadas", situacao(t("Aprovadas"))], ["canceladas", situacao(t("Canceladas"))]];
const aberta = (c) => c.status === "aberta" || c.status === "em_contagem";

export async function renderContagens(root) {
  ctx.setTitle(t("Contagens"));
  ctx.setFab(null);
  root.innerHTML = "";
  root.append(
    el("div", { class: "cf-cab" },
      el("div", {},
        el("h1", { class: "page-title" }, t("Contagens")),
        el("p", { class: "page-sub" }, t("Conte sala por sala, aprove e corrija o cadastro · {inventario}", { inventario: state.dominioNaFrase }))),
      el("div", { class: "cf-acoes" },
        el("button", { type: "button", class: "btn outline", html: icon("calendario", 18) + " " + t("Agenda de contagens"),
          onclick: () => abrirAgenda(root) }),
        state.podeEditar("contagens") ? el("button", { type: "button", class: "btn filled", html: icon("plus", 18) + " " + t("Nova contagem"),
          onclick: () => abrirNova(root) }) : null)),
    el("div", { class: "cf-corpo" }, skeleton(5)),
  );
  await carregar(root);
}

async function carregar(root) {
  const corpo = root.querySelector(".cf-corpo");
  if (!corpo) return;
  try {
    quadro = await api.get("/contagens/quadro", { aba, dominio: state.dominio });
  } catch (e) {
    corpo.replaceChildren(el("div", { class: "card" }, emptyState("contagens", t("Não foi possível abrir as contagens"), e.message)));
    return;
  }
  if (!root.isConnected) return;
  desenhar(root);
}

const recarregar = (root) => carregar(root);

function desenhar(root) {
  const corpo = root.querySelector(".cf-corpo");
  const lista = el("div", { class: "card cf-lista" });
  const campoBusca = el("input", { type: "search", placeholder: t("Contagem ou sala"), "aria-label": t("Buscar contagem ou sala"),
    value: busca, oninput: () => { busca = campoBusca.value; desenharLista(root, lista); } });

  const plantas = [...new Map(quadro.linhas.filter((l) => l.planta_id).map((l) => [String(l.planta_id), l.planta])).entries()];
  const seletorPlanta = plantas.length > 1 || filtroPlanta
    ? (() => {
      const sel = el("select", { class: "kb-chip-filtro" + (filtroPlanta ? " ativo" : ""), "aria-label": t("Planta"),
        onchange: () => { filtroPlanta = sel.value; desenhar(root); } },
      el("option", { value: "" }, filtroPlanta ? t("Planta: todas") : "+ " + t("Planta")),
      ...plantas.map(([id, nome]) => el("option", { value: id }, t("Planta: {nome}", { nome }))));
      sel.value = filtroPlanta;
      return sel;
    })()
    : null;

  corpo.replaceChildren(
    indicadores(root),
    el("div", { class: "cf-layout" },
      el("div", { class: "cf-principal" },
        el("div", { class: "cf-barra" },
          el("div", { class: "fa-abas cf-abas", role: "tablist", "aria-label": t("Situação") },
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
  const pct = (v) => `${v.toLocaleString(LOCALE_NUMEROS, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`;
  const delta = ac.delta == null ? null
    : el("span", {}, el("b", { class: ac.delta >= 0 ? "cf-sobe" : "cf-desce" },
      t("{valor} pt", { valor: `${ac.delta >= 0 ? "+" : "−"}${Math.abs(ac.delta).toLocaleString(LOCALE_NUMEROS)}` })), " " + t("no trimestre"));
  const andamento = k.andamento.por_planta.map((p) => p.nome ? t("{n} em {nome}", { n: p.quantidade, nome: p.nome }) : t("{quantidade} sem planta", { quantidade: p.quantidade }))
    .join(" · ") || t("nenhuma em leitura");
  const primeira = k.aprovacao.primeira;
  const atrasadas = k.atrasadas;
  const kpiAprovacao = indicador(t("Aguardando aprovação"), String(k.aprovacao.total),
    primeira ? `${nomeDaContagem(primeira.titulo)} · ${plural(primeira.divergencias, "{n} divergência", "{n} divergências")}` : t("nada à espera"),
    k.aprovacao.total ? "aviso" : "");
  if (primeira) tornarClicavel(kpiAprovacao, () => abrirConferencia(root, quadro.linhas.find((l) => l.id === primeira.id) || { id: primeira.id }));
  const kpiAtrasadas = indicador(t("Salas sem conferir há 90 dias"), String(atrasadas.total),
    atrasadas.alto_valor ? el("span", { class: "cf-alerta" }, t("{alto_valor} com ativos de alto valor", { alto_valor: atrasadas.alto_valor }))
      : atrasadas.total ? t("fora do ciclo de 90 dias") : t("todas em dia"), atrasadas.total ? "erro" : "");
  if (atrasadas.total) tornarClicavel(kpiAtrasadas, () => abrirAgenda(root));
  return el("div", { class: "mon-kpis cf-kpis" },
    indicador(t("Acuracidade do inventário"), ac.pct == null ? "—" : pct(ac.pct),
      ac.pct == null ? t("aprove uma contagem para medir") : delta || plural(ac.conferencias, "{n} contagem em 90 dias", "{n} contagens em 90 dias")),
    indicador(t("Em andamento"), String(k.andamento.total), andamento),
    kpiAprovacao,
    kpiAtrasadas);
}

function tornarClicavel(cartao, acao) {
  cartao.classList.add("ct-kpi-filtro");
  cartao.tabIndex = 0;
  cartao.setAttribute("role", "button");
  cartao.addEventListener("click", acao);
  cartao.addEventListener("keydown", (ev) => { if ([t("Enter"), " "].includes(ev.key)) { ev.preventDefault(); acao(); } });
}


// ---------------------------------------------------------------------------
// Lista
// ---------------------------------------------------------------------------
function desenharLista(root, lista) {
  const termo = busca.trim().toLowerCase();
  const linhas = quadro.linhas.filter((l) => (!filtroPlanta || String(l.planta_id) === filtroPlanta)
    && (!termo || `${l.titulo} ${nomeDaContagem(l.titulo)} ${l.nome} ${l.sub}`.toLowerCase().includes(termo)));
  if (!linhas.length) {
    lista.replaceChildren(emptyState("contagens",
      termo || filtroPlanta ? t("Nada encontrado") : aba === "abertas" ? t("Nenhuma contagem aberta") : aba === "aprovadas" ? t("Nenhuma contagem aprovada") : t("Nenhuma contagem cancelada"),
      termo || filtroPlanta ? t("Ajuste a busca ou o filtro de planta.")
        : aba === "abertas" ? t("Abra uma contagem para contar uma sala — ou agende as próximas.") : ""));
    return;
  }
  lista.replaceChildren(
    ...linhas.map((l) => linha(root, l)),
    el("div", { class: "cf-rodape" },
      el("span", {}, t("Uma contagem finalizada só altera o cadastro depois de aprovada")),
      aba === "abertas" ? el("button", { type: "button", class: "btn text small", onclick: () => { aba = "aprovadas"; carregar(root); } }, t("Ver aprovadas")) : null));
}

function quando(l) {
  const hoje = new Date(); hoje.setHours(0, 0, 0, 0);
  const dia = (iso) => { const d = new Date(iso); d.setHours(0, 0, 0, 0); return Math.round((hoje - d) / 86400000); };
  const hora = (iso) => new Date(iso).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
  const relativo = (iso, verbo) => {
    const horas = (Date.now() - new Date(iso)) / 3600000;
    if (horas < 1) return t("{verbo} agora há pouco", { verbo });
    if (horas < 12) return t("{verbo} há {n} h", { verbo, n: Math.floor(horas) });
    const d = dia(iso);
    return d === 0 ? t("{verbo} hoje {hora}", { verbo, hora: hora(iso) }) : d === 1 ? t("{verbo} ontem", { verbo }) : t("{verbo} em {data}", { verbo, data: fmtDate(iso) });
  };
  if (l.status === "finalizada" && l.finalizada_em) return relativo(l.finalizada_em, t("finalizada"));
  if (l.status === "aprovada" && l.aprovada_em) return relativo(l.aprovada_em, t("aprovada"));
  if (l.status === "cancelada") return t("aberta em {aberta_em}", { aberta_em: fmtDate(l.aberta_em) });
  if (l.inicio) {
    const d = dia(l.inicio);
    return d === 0 ? t("começou hoje {hora}", { hora: hora(l.inicio) }) : d === 1 ? t("começou ontem") : t("começou em {inicio}", { inicio: fmtDate(l.inicio) });
  }
  if (l.agendada_para) {
    const [a, m, d] = l.agendada_para.split("-");
    return t("agendada p/ {data}", { data: `${d}/${m}${Number(a) !== new Date().getFullYear() ? `/${a}` : ""}` });
  }
  return relativo(l.aberta_em, t("aberta"));
}

function linha(root, l) {
  const total = l.esperados || 0;
  const ok = total ? Math.min(100, (l.conferidos / total) * 100) : 0;
  const div = total ? Math.min(100 - ok, (l.divergencias / total) * 100) : 0;
  const tom = { finalizada: "aviso", em_contagem: "info", aberta: "neutro", aprovada: "ok", cancelada: "neutro" }[l.status];
  const agendadaFutura = l.status === "aberta" && l.agendada_para && new Date(`${l.agendada_para}T23:59`) > new Date();
  const acao = l.status === "finalizada" && quadro.pode_aprovar
    ? el("button", { type: "button", class: "btn filled", onclick: (ev) => { ev.stopPropagation(); aprovar(l, root); } }, t("Aprovar"))
    : el("button", { type: "button", class: "btn outline", onclick: (ev) => { ev.stopPropagation(); abrirConferencia(root, l); } }, t("Abrir"));
  return el("div", { class: "cf-linha", tabindex: "0", role: "button", "aria-label": t("Abrir {titulo}", { titulo: nomeDaContagem(l.titulo) }),
    onclick: () => abrirConferencia(root, l),
    onkeydown: (ev) => { if (ev.key === "Enter" && ev.target === ev.currentTarget) abrirConferencia(root, l); } },
  el("div", { class: "cf-linha-nome" }, el("b", {}, nomeDaContagem(l.titulo)), el("span", {}, tServidor(l.sub))),
  el("span", { class: `cf-status ${tom}` }, agendadaFutura ? situacao(t("Agendada")) : ROTULO_STATUS[l.status] || l.status),
  el("div", { class: "cf-progresso" },
    el("div", { class: "cf-barra-prog", role: "progressbar", "aria-valuenow": String(Math.round(ok)), "aria-valuemin": "0", "aria-valuemax": "100",
      "aria-label": t("Conferidos") },
    el("span", { class: "ok", style: `width:${ok}%` }), el("span", { class: "div", style: `width:${div}%` })),
    el("span", {}, plural(total, "{conferidos} de {n} conferido", "{conferidos} de {n} conferidos", { conferidos: l.conferidos }),
      l.divergencias ? el("b", { class: "cf-div" }, ` · ${plural(l.divergencias, "{n} divergência", "{n} divergências")}`) : null,
      l.baixados ? " · " + plural(l.baixados, "{n} baixado", "{n} baixados") : null)),
  el("span", { class: "cf-quando" }, quando(l)),
  acao);
}

// ---------------------------------------------------------------------------
// Detalhe de uma contagem: tudo o que dá para fazer com ela.
// ---------------------------------------------------------------------------
async function abrirConferencia(root, l) {
  let c;
  try { c = await api.get(`/contagens/${l.id}`); } catch (e) { mostrarErro(e); return; }
  const titulo = l.titulo || c.nome;
  const botoes = [];
  if (aberta(c) && state.podeEditar("contagens")) {
    botoes.push(el("button", { type: "button", class: "btn filled", html: icon("scanner", 17) + " " + t("Ler equipamentos"),
      onclick: () => { fecharTudo(); iniciarLeitura(c, root); } }));
    botoes.push(el("button", { type: "button", class: "btn outline", html: icon("check", 17) + " " + t("Finalizar leitura"),
      onclick: () => { fecharTudo(); finalizar(c, root); } }));
  }
  if (c.status === "finalizada" && quadro.pode_aprovar) {
    botoes.push(el("button", { type: "button", class: "btn filled", html: icon("check", 17) + " " + t("Aprovar"),
      onclick: () => { fecharTudo(); aprovar({ ...l, nome: c.nome }, root); } }));
  }
  botoes.push(el("button", { type: "button", class: "btn outline", html: icon("relatorios", 17) + " " + t("Divergências"),
    onclick: () => { fecharTudo(); verDivergencias(c.id); } }));
  if ((aberta(c) || c.status === "finalizada") && state.podeEditar("contagens")) {
    botoes.push(el("button", { type: "button", class: "btn text", onclick: () => { fecharTudo(); cancelar(c, root); } }, t("Cancelar contagem")));
  }
  const total = c.esperados || 0;
  const d = dialog({
    title: nomeDaContagem(titulo),
    body: el("div", { class: "cf-detalhe" },
      el("p", { class: "muted", style: "margin:0 0 12px" }, [tServidor(l.sub), c.nome !== titulo ? nomeDaContagem(c.nome) : null].filter(Boolean).join(" · ")),
      el("div", { class: "cf-detalhe-num" },
        el("div", {}, el("b", {}, String(c.lidos || 0)), el("span", {}, t("leituras"))),
        el("div", {}, el("b", {}, String(total)), el("span", {}, t("esperados"))),
        el("div", {}, el("b", {}, String(l.divergencias ?? 0)), el("span", {}, t("divergências")))),
      el("p", { class: "muted", style: "margin:12px 0" }, `${ROTULO_STATUS[c.status] || c.status} · ${quando({ ...l, ...c })}`),
      el("div", { class: "cf-detalhe-acoes" }, ...botoes)),
    actions: [{ label: t("Fechar"), variant: "text" }],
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
      el("div", { class: "cf-item-texto" }, el("b", {}, t("{patrimonio} · fora do lugar", { patrimonio: dv.patrimonio })),
        el("span", {}, t("cadastro: {cadastro} · lido no {lido}", { cadastro: tServidor(dv.cadastro), lido: dv.lido }))),
      dv.pode_mover && state.podeEditar("contagens") ? el("button", { type: "button", class: "btn outline small", onclick: () => mover(root, dv) }, t("Mover")) : null);
  }
  if (dv.tipo === "ausente") {
    return el("div", { class: "cf-item" },
      el("span", { class: "cf-ico erro", html: icon("semSinal", 18) }),
      el("div", { class: "cf-item-texto" }, el("b", {}, t("{patrimonio} · não encontrado", { patrimonio: dv.patrimonio })),
        el("span", {}, dv.extraviado ? t("marcado como extraviado · baixa na aprovação") : t("esperado no {esperado}", { esperado: dv.esperado }))),
      state.podeEditar("contagens") ? el("button", { type: "button", class: "btn outline small" + (dv.extraviado ? " on" : ""),
        "aria-pressed": String(dv.extraviado), onclick: () => extraviar(root, dv) }, dv.extraviado ? t("Desfazer") : t("Extraviado")) : null);
  }
  return el("div", { class: "cf-item" },
    el("span", { class: "cf-ico info", html: icon("plus", 18) }),
    el("div", { class: "cf-item-texto" }, el("b", {}, plural(dv.quantidade, "{n} item sem cadastro", "{n} itens sem cadastro")),
      el("span", {}, t("etiquetas lidas sem patrimônio · {lido}", { lido: dv.lido }))),
    state.podeEditar("contagens") ? el("button", { type: "button", class: "btn outline small", onclick: () => cadastrar(root, dv) }, t("Cadastrar")) : null);
}

function painelDivergencias(root) {
  const itens = quadro.divergencias;
  return el("section", { class: "card ct-painel cf-painel" },
    el("div", { class: "cf-painel-topo" }, el("h2", { class: "ct-painel-titulo" }, t("Divergências para aprovar")),
      itens.length > 3 ? el("button", { type: "button", class: "btn text small", onclick: () => todasDivergencias(root) }, t("Ver todas")) : null),
    itens.length ? el("div", { class: "cf-itens" }, ...itens.slice(0, 3).map((dv) => itemDivergencia(root, dv)))
      : el("p", { class: "muted cf-vazio" }, t("Nenhuma contagem finalizada à espera de decisão.")));
}

function todasDivergencias(root) {
  dialog({
    title: t("Divergências para aprovar"),
    wide: true,
    body: el("div", { class: "cf-itens" }, ...quadro.divergencias.map((dv) => itemDivergencia(root, dv))),
    actions: [{ label: t("Fechar"), variant: "text" }],
  });
}

async function mover(root, dv) {
  try {
    const r = await api.post(`/contagens/${dv.contagem_id}/corrigir-local/${dv.ativo_id}`, {});
    toast(t("{patrimonio} agora consta em {localizacao}", { patrimonio: dv.patrimonio, localizacao: r.localizacao || dv.lido }));
    fecharDialogos();
    await recarregar(root);
  } catch (e) { mostrarErro(e, t("mover o equipamento")); }
}

async function extraviar(root, dv) {
  try {
    await api.post(`/contagens/${dv.contagem_id}/extraviado/${dv.ativo_id}`, { extraviado: !dv.extraviado });
    toast(dv.extraviado ? t("{patrimonio} não está mais marcado", { patrimonio: dv.patrimonio }) : t("{patrimonio} marcado como extraviado — a baixa acontece na aprovação", { patrimonio: dv.patrimonio }));
    fecharDialogos();
    await recarregar(root);
  } catch (e) { mostrarErro(e, t("marcar como extraviado")); }
}

function cadastrar(root, dv) {
  if (dv.codigos.length === 1) {
    abrirNovoAtivo({ patrimonio: dv.codigos[0] }, () => recarregar(root));
    return;
  }
  const d = dialog({
    title: t("Itens sem cadastro"),
    body: el("div", {},
      el("p", { class: "muted", style: "margin:0 0 10px" }, t("Lidos no {lido} e sem ativo correspondente. Cadastre cada um:", { lido: dv.lido })),
      el("div", { class: "cf-itens" }, ...dv.codigos.map((codigo) => el("div", { class: "cf-item" },
        el("div", { class: "cf-item-texto" }, el("b", {}, codigo)),
        el("button", { type: "button", class: "btn outline small", onclick: () => {
          d.close();
          abrirNovoAtivo({ patrimonio: codigo }, () => recarregar(root));
        } }, t("Cadastrar")))))),
    actions: [{ label: t("Fechar"), variant: "text" }],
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
  const partes = [s.dias == null ? t("nunca conferida") : plural(s.dias, "última há {n} dia", "última há {n} dias")];
  if (s.alto_valor) partes.push(t("{valor} em ativos", { valor: fmtMoneyCurto(s.valor) }));
  return partes.join(" · ");
}

function painelAtrasadas(root) {
  const salas = quadro.salas_atrasadas;
  return el("section", { class: "card ct-painel cf-painel" },
    el("div", { class: "cf-painel-topo" }, el("h2", { class: "ct-painel-titulo" }, t("Salas atrasadas")),
      state.podeEditar("contagens") ? el("button", { type: "button", class: "btn text small", onclick: () => abrirAgenda(root) }, t("Agendar")) : null),
    salas.length ? el("div", { class: "cf-itens" }, ...salas.slice(0, 5).map((s) => el("button", {
      type: "button", class: "cf-item cf-sala", title: state.podeEditar("contagens") ? t("Abrir contagem desta sala") : null,
      disabled: !state.podeEditar("contagens"), onclick: () => abrirNova(root, { sala: s.id }) },
    el("span", { class: `cf-ico ${s.dias == null || s.dias > 120 || s.alto_valor ? "erro" : "aviso"}`, html: icon("porta", 18) }),
    el("div", { class: "cf-item-texto" }, el("b", {}, [s.nome, s.andar].filter(Boolean).join(" · ")),
      el("span", {}, textoAtraso(s))))))
      : el("p", { class: "muted cf-vazio" }, t("Todas as salas com ativos foram conferidas nos últimos 90 dias.")));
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
    title: t("Agenda de contagens"),
    wide: true,
    body: el("div", { class: "cf-agenda" },
      el("h3", { class: "map-secao" }, t("Próximas")),
      agendadas.length ? el("div", { class: "cf-itens" }, ...agendadas.map((l) => el("div", { class: "cf-item" },
        el("span", { class: "cf-ico info", html: icon("calendario", 18) }),
        el("div", { class: "cf-item-texto" }, el("b", {}, nomeDaContagem(l.titulo)), el("span", {}, quando(l)))))
      ) : el("p", { class: "muted" }, t("Nada agendado.")),
      atrasadas.length ? el("h3", { class: "map-secao" }, t("Salas atrasadas")) : null,
      atrasadas.length ? el("div", { class: "cf-itens" }, ...atrasadas.map((s) => el("div", { class: "cf-item" },
        el("span", { class: "cf-ico erro", html: icon("porta", 18) }),
        el("div", { class: "cf-item-texto" }, el("b", {}, [s.nome, s.andar].filter(Boolean).join(" · ")), el("span", {}, textoAtraso(s))),
        state.podeEditar("contagens") ? el("button", { type: "button", class: "btn outline small",
          onclick: () => { fecharDialogos(); abrirNova(root, { sala: s.id, agendar: true }); } }, t("Agendar")) : null))) : null),
    actions: [
      { label: t("Fechar"), variant: "text" },
      ...(state.podeEditar("contagens") ? [{ label: t("Agendar contagem"), variant: "filled", onClick: (close) => { close(); abrirNova(root, { agendar: true }); } }] : []),
    ],
  });
}

// ---------------------------------------------------------------------------
async function abrirNova(root, { sala = null, agendar = false } = {}) {
  if (!lookupsCache) lookupsCache = await loadLookups(["categorias", "localizacoes"]);

  const localizacao = el("select", {}, el("option", { value: "" }, t("Toda a planta")),
    ...lookupsCache.localizacoes.map((x) => el("option", { value: x.id }, x.nome)));
  if (sala) localizacao.value = String(sala);
  const nome = el("input", { placeholder: t("Ex.: contagem mensal (opcional)") });
  const dominio = el("select", {},
    el("option", { value: "" }, t("Todos os inventários")),
    ...Object.entries(ROTULO_INVENTARIO).map(([v, r]) => el("option", { value: v }, r)),
  );
  dominio.value = state.dominio;
  const categoria = el("select", {}, el("option", { value: "" }, t("Todas as categorias")),
    ...lookupsCache.categorias.map((x) => el("option", { value: x.id }, x.nome)));
  const data = el("input", { type: "date", min: new Date().toISOString().slice(0, 10) });
  if (agendar) {
    const amanha = new Date(Date.now() + 86400000);
    data.value = amanha.toISOString().slice(0, 10);
  }

  dialog({
    title: agendar ? t("Agendar contagem") : t("Nova contagem"),
    body: el("div", {},
      el("div", { class: "field" }, el("label", {}, t("Sala")), localizacao),
      el("div", { class: "grade" },
        el("div", { class: "field" }, el("label", {}, t("Inventário")), dominio),
        el("div", { class: "field" }, el("label", {}, t("Categoria")), categoria)),
      el("div", { class: "grade" },
        el("div", { class: "field" }, el("label", {}, t("Descrição")), nome),
        el("div", { class: "field" }, el("label", {}, t("Agendar para (opcional)")), data)),
      el("div", { class: "recado info" },
        t("Sem sala, a contagem cobre o inventário inteiro da planta. Uma contagem agendada fica aberta, à espera do dia.")),
    ),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: agendar ? t("Agendar") : t("Abrir contagem"), variant: "filled", onClick: async (close) => {
        const salaEscolhida = lookupsCache.localizacoes.find((x) => String(x.id) === localizacao.value);
        const titulo = nome.value.trim() || (salaEscolhida ? NOME_DA_SALA + salaEscolhida.nome : NOME_DA_PLANTA);
        try {
          const c = await api.post("/contagens", {
            nome: titulo,
            dominio: dominio.value || null,
            categoria_id: categoria.value ? Number(categoria.value) : null,
            localizacao_id: localizacao.value ? Number(localizacao.value) : null,
            agendada_para: data.value || null,
          });
          close();
          toast(data.value ? plural(c.esperados ?? 0, "Contagem agendada — {n} item no escopo", "Contagem agendada — {n} itens no escopo")
            : plural(c.esperados ?? 0, "Contagem aberta — {n} item no escopo", "Contagem aberta — {n} itens no escopo"));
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
      toast(t("Esta contagem não aceita mais leituras"));
      renderContagens(root);
      return;
    }
    abrirLeitura(atual);
  } catch (e) { mostrarErro(e); }
}

async function finalizar(c, root) {
  if (!(await confirmSheet(t("Finalizar contagem"),
      t("Encerrar a leitura de \"{nome}\"? Depois disso não é mais possível escanear.", { nome: nomeDaContagem(c.nome) })))) return;
  try {
    await api.post(`/contagens/${c.id}/finalizar`, {});
    toast(t("Contagem finalizada"));
    renderContagens(root);
  } catch (e) { mostrarErro(e); }
}

async function cancelar(c, root) {
  if (!(await confirmSheet(t("Cancelar contagem"),
      t("Descartar \"{nome}\"? As leituras ficam guardadas para consulta.", { nome: nomeDaContagem(c.nome) })))) return;
  try {
    await api.post(`/contagens/${c.id}/cancelar`, {});
    toast(t("Contagem cancelada"));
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
    title: t("Aprovar contagem"),
    wide: true,
    body: el("div", {},
      el("p", { class: "muted", style: "margin:0 0 14px" },
        t("Aprovar o resultado de \"{titulo}\"? A contagem será encerrada.", { titulo: nomeDaContagem(c.titulo || c.nome) })),
      el("div", { class: "recado info", style: "margin:0" },
        el("b", {}, t("Encontrado na contagem")),
        el("ul", { style: "margin-top:6px" },
          el("li", {}, t("{conformes} de {esperados} ativos conferidos", { conformes: divergencias.conformes ?? 0, esperados: divergencias.esperados ?? 0 })),
          el("li", {}, plural(qtdNaoEncontrados, "{n} não encontrado", "{n} não encontrados")),
          el("li", {}, plural(divergencias.nao_cadastrados?.length || 0, "{n} não cadastrado", "{n} não cadastrados")),
        ),
      ),
      c.extraviados
        ? el("p", { class: "recado aviso", style: "margin:12px 0 0" },
          plural(c.extraviados, "{n} ativo marcado como extraviado recebe baixa nesta aprovação.", "{n} ativos marcados como extraviado recebem baixa nesta aprovação."))
        : null,
      qtdNaoEncontrados
        ? el("label", { class: "opcao", style: "margin-top:14px" },
            baixar,
            el("span", {},
              el("strong", {}, t("Dar baixa nos {qtdNaoEncontrados} não encontrados", { qtdNaoEncontrados })),
              el("span", { class: "dica" },
                t("Sai das listas e relatórios; o histórico permanece. Deixe desmarcado se algum item pode estar em manutenção, emprestado ou em outro setor.")),
            ),
          )
        : el("p", { class: "muted", style: "margin-top:12px" }, t("Nada a baixar: tudo foi conferido.")),
    ),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Aprovar"), variant: "filled", onClick: async (close) => {
        try {
          const r = await api.post(`/contagens/${c.id}/aprovar`, {
            baixar_nao_encontrados: baixar.checked,
          });
          close();
          toast(r.baixados ? plural(r.baixados, "Aprovada — {n} baixado", "Aprovada — {n} baixados") : t("Contagem aprovada"));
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
      el("button", { class: "iconbtn", onclick: fechar, html: icon("close", 22), title: t("Fechar") }),
      el("b", { id: "titulo-divergencias" }, t("Divergências")),
      el("div", { class: "spacer" }),
      el("button", { class: "iconbtn", title: t("Imprimir / salvar em PDF"),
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
      numero(d.esperados ?? 0, t("Esperados")),
      numero(d.conformes ?? 0, t("Conferidos"), "ok"),
      numero(d.nao_encontrados?.length || 0, t("Não encontrados"), "erro"),
      numero(d.nao_cadastrados?.length || 0, t("Não cadastrados"), "aviso"),
      numero(`${d.percentual ?? 0}%`, t("Conformidade")),
    ),
    el("div", { class: "progresso", style: "margin:18px 0 24px" },
      el("div", { class: "progresso-barra", style: `width:${Math.min(100, d.percentual || 0)}%` }),
    ),

    secao(t("Não encontrados"),
      t("Estão no cadastro deste escopo e não foram lidos na contagem."),
      d.nao_encontrados, (x) => [
        el("b", {}, x.patrimonio || t("(sem patrimônio)")),
        el("span", { class: "muted" }, [x.marca, x.modelo].filter(Boolean).join(" ")),
        x.numero_serie ? el("span", { class: "muted" }, t("série {numero_serie}", { numero_serie: x.numero_serie })) : null,
      ], "erro"),

    secao(t("Não cadastrados"),
      t("Foram lidos e não pertencem a este escopo — achado que precisa de análise."),
      d.nao_cadastrados, (x) => [
        el("b", {}, x.patrimonio || x.codigo_lido),
        x.patrimonio ? el("span", { class: "muted" }, t("código lido: {codigo_lido}", { codigo_lido: x.codigo_lido })) : null,
        el("span", { class: "muted" },
          [x.lido_por, x.lido_em ? fmtDate(x.lido_em, true) : null].filter(Boolean).join(" · ")),
      ], "aviso"),

    d.repetidos?.length
      ? secao(t("Lidos mais de uma vez"),
          t("Podem indicar etiqueta duplicada ou leitura repetida sem perceber."),
          d.repetidos, (x) => [
            el("b", {}, t("Ativo #{ativo_id}", { ativo_id: x.ativo_id })),
            el("span", { class: "muted" }, plural(x.vezes, "{n} leitura", "{n} leituras")),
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
      : el("p", { class: "muted", style: "padding:14px" }, t("Nada aqui. 👍")),
  );
}
