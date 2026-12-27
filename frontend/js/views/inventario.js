/**
 * A tela inicial (todos os inventários juntos) e o resumo de cada inventário.
 * @module views/inventario
 */
import { state } from "../state.js";
import { api } from "../api.js";
import { ctx } from "../context.js";
import { el, icon, skeleton } from "../ui.js";
import { modulosDeInventario } from "../niveis.js";
import { cartaoInventario, haQuanto, numero, painelAtencao, painelAtividade, painelGestao } from "../pecas_inicio.js";
import { renderPainelGestor } from "./painel_gestor.js";
import { abrirLeituraRapida } from "./leitura_rapida.js";
import { montarTela, personalizar, emEdicao } from "./tela_personalizada.js";
import { renderPanorama } from "./rede.js";
import { abasDasTelas, escolherTela, telaAtual, telasGuardadas } from "./telas.js";
import { cartaoTourNovidades } from "./tour_novidades.js";
import { t, tServidor } from "../idioma.js";

const TONS_STATUS = [["uso", t("Em uso")], ["estoque", t("Em estoque")], ["manutencao", t("Em manutenção")], ["outros", t("Outros")]];
function saudacao() {
  const h = new Date().getHours();
  const periodo = h < 5 ? t("Boa noite") : h < 12 ? t("Bom dia") : h < 18 ? t("Boa tarde") : t("Boa noite");
  const primeiro = (state.user?.nome || "").trim().split(/\s+/)[0];
  return primeiro ? `${periodo}, ${primeiro}` : periodo;
}

/** Abre a tela de ativos já filtrada (por status ou garantia). */
function abrirAtivos(filtro = {}) {
  if (filtro.status) sessionStorage.setItem("filtro_status", filtro.status);
  if (filtro.garantia) sessionStorage.setItem("filtro_garantia", filtro.garantia);
  ctx.navigate("ativos");
}

function linkCartao(rotulo, acao) {
  return el("button", { type: "button", class: "ini-kpi-link", title: rotulo, "aria-label": rotulo, onclick: acao, html: icon("abrir", 16) });
}

function kpi({ rotulo, valor, sub, tom = "", acao, rotuloLink, extra }) {
  return el("div", { class: `card ini-kpi ${tom}` },
    el("div", { class: "ini-kpi-topo" }, el("span", {}, rotulo), acao ? linkCartao(rotuloLink || rotulo, acao) : null),
    el("strong", { class: "ini-kpi-valor" }, valor),
    extra || null,
    sub ? el("span", { class: "ini-kpi-sub" }, sub) : null);
}

function cartoesParque(p) {
  const total = p.total || 0;
  const barra = el("div", { class: "ini-pilha", role: "img",
    "aria-label": TONS_STATUS.filter(([k]) => p[k]).map(([k, r]) => `${r}: ${p[k]}`).join(", ") },
  ...TONS_STATUS.filter(([k]) => p[k]).map(([k]) => el("span", { class: `ini-pilha-${k}`, style: `flex:${p[k]}` })));
  const legenda = el("div", { class: "ini-legenda" },
    ...TONS_STATUS.filter(([k]) => p[k]).map(([k, r]) => el("span", {}, el("i", { class: `ini-pilha-${k}` }), `${r} ${numero.format(p[k])}`)));
  const delta = p.taxa_delta;
  const subTaxa = delta == null ? t("{uso} de {total} em uso", { uso: numero.format(p.uso), total: numero.format(total) })
    : delta === 0 ? t("estável nos últimos 30 dias")
      : t("{delta} pts nos últimos 30 dias", { delta: (delta > 0 ? "+" : "−") + numero.format(Math.abs(delta)) });
  const vencendo = p.garantias_30;
  return [
    kpi({ rotulo: state.itens.lista, valor: numero.format(total), extra: total ? el("div", {}, barra, legenda) : null,
      sub: total ? null : t("nada cadastrado ainda"), acao: () => abrirAtivos(), rotuloLink: t("Ver a lista completa") }),
    kpi({ rotulo: t("Taxa de uso"), valor: p.taxa_uso == null ? "—" : `${numero.format(Math.round(p.taxa_uso))}%`, sub: subTaxa,
      tom: delta > 0 ? "ini-sobe" : delta < 0 ? "ini-desce" : "", acao: () => abrirAtivos({ status: "em_uso" }), rotuloLink: t("Ver o que está em uso") }),
    kpi({ rotulo: t("Estoque disponível"), valor: numero.format(p.estoque), sub: p.estoque_resumo ? tServidor(p.estoque_resumo) : t("nada em estoque"),
      acao: () => abrirAtivos({ status: "estoque" }), rotuloLink: t("Ver o que está em estoque") }),
    kpi({ rotulo: t("Garantias em 30 dias"), valor: numero.format(vencendo), tom: vencendo ? "aviso" : "",
      sub: vencendo ? t("{garantias_pct}% do parque · planejar renovação", { garantias_pct: p.garantias_pct }) : t("nenhuma vencendo no próximo mês"),
      acao: () => abrirAtivos({ garantia: "30_dias" }), rotuloLink: t("Ver garantias vencendo em 30 dias") }),
  ];
}

function painelDepartamentos(deps) {
  const maximo = Math.max(1, ...deps.map(d => d.quantidade));
  return el("section", { class: "card ini-deps" },
    el("div", { class: "ini-titulo" }, el("h2", { class: "section-title" }, t("{itens} por departamento", { itens: state.itens.lista })),
      state.podeModulo("relatorios") ? el("button", { type: "button", class: "btn text", onclick: () => ctx.navigate("relatorios") }, t("Relatório completo")) : null),
    deps.length ? el("ul", {}, ...deps.map(d => el("li", {},
      el("span", { class: d.nome === "Sem departamento" ? "muted" : "" }, d.nome === "Sem departamento" ? t("Sem departamento") : d.nome),
      el("span", { class: "inicio-barra", "aria-hidden": "true" }, el("span", { style: `width:${100 * d.quantidade / maximo}%` })),
      el("strong", {}, numero.format(d.quantidade)))))
      : el("p", { class: "muted" }, t("Nada em uso por departamento neste inventário.")));
}

async function carregarResumo(root) {
  let dados;
  try {
    dados = await api.get("/inicio", { dominio: state.dominio });
  } catch (e) {
    if (!root.isConnected) return;
    root.replaceChildren(el("p", { class: "muted", role: "status" }, t("Os indicadores estão indisponíveis. Os módulos continuam acessíveis no menu.")));
    return;
  }
  if (!root.isConnected) return;
  const sub = document.querySelector(".ini-sub");
  if (sub) sub.textContent = `${dados.planta || t("Todas as plantas")} · ${t("atualizado {quando}", { quando: haQuanto(dados.gerado_em) })}`;

  const grade = el("div", { class: "ini-grade" },
    painelAtencao(dados),
    dados.parque ? painelDepartamentos(dados.departamentos || []) : null,
    dados.parque ? painelAtividade(dados) : null);
  root.replaceChildren(dados.parque ? el("div", { class: "ini-kpis" }, ...cartoesParque(dados.parque)) : "", grade);
}

const abasInicio = new Map();

/** Tela inicial. Quem tem o Painel do gestor o encontra na aba "Gestão". */
export function renderHome(root) {
  if (!state.podeModulo("painel_gestor")) {
    renderGeral(root);
    return;
  }
  const usuario = state.user?.id;
  const navegacao = el("div", { class: "ini-segmento", role: "group", "aria-label": t("Visão da página inicial") });
  const corpo = el("div");
  root.replaceChildren(navegacao, corpo);
  const botoes = [["geral", t("Visão geral")], ["gestao", t("Gestão")]].map(([chave, rotulo]) =>
    [chave, el("button", { type: "button", onclick: () => selecionar(chave) }, rotulo)]);
  navegacao.append(...botoes.map(([, botao]) => botao));
  selecionar(abasInicio.get(usuario) || "geral");

  function selecionar(chave) {
    abasInicio.set(usuario, chave);
    for (const [id, botao] of botoes) {
      botao.classList.toggle("on", id === chave);
      botao.setAttribute("aria-pressed", String(id === chave));
    }
    const painel = el("div");
    corpo.replaceChildren(painel);
    if (chave === "geral") renderGeral(painel);
    else {
      document.title = t("Painel do gestor — Nexus");
      ctx.setFab(null);
      ctx.setChrome(true);
      void renderPainelGestor(painel);
    }
  }
}

const botaoLer = () => (state.podeModulo("scanner") ? el("button", { type: "button", class: "btn outline",
  onclick: abrirLeituraRapida, html: icon("qr", 18) + " " + t("Ler QR code") }) : null);

/** A visão geral: a tela que a pessoa montou ou, sem ela, a padrão do sistema. */
function renderGeral(root) {
  document.title = t("Início — Nexus");
  ctx.setFab(null);
  ctx.setChrome(true);

  const sub = el("p", { class: "page-sub ini-sub" }, t("Visão geral da empresa"));
  const acoes = el("div", { class: "ini-acoes" }, botaoLer());
  const faixa = el("div", { class: "pz-faixa" });
  const corpo = el("div", {}, el("div", { class: "ini-resumo" }, skeleton(3)));
  root.replaceChildren(
    el("div", { class: "ini-cabecalho" }, el("div", {}, el("h1", { class: "page-title" }, saudacao()), sub), acoes), faixa, corpo);
  const aoCarregar = (planta) => { sub.textContent = `${t("Visão geral da empresa")} · ${planta || t("todas as plantas")}`; };
  const editar = (aba) => {
    if (!root.isConnected) return;
    acoes.hidden = true;
    faixa.replaceChildren();
    personalizar(corpo, { aoCarregar, aba, aoSair: () => { acoes.hidden = false; abrir(true); } });
  };
  // Antes de editar, pega o que mudou em outro aparelho; sem rede, segue com o que tem.
  const comecarEdicao = (aba = "") => telasGuardadas(true).catch(() => {}).then(() => editar(aba));
  const abrir = (comTelas) => {
    if (!root.isConnected) return;
    acoes.querySelectorAll(".pz-abrir").forEach(n => n.remove());
    faixa.replaceChildren();
    if (comTelas && emEdicao()) { editar(); return; }
    // Sem a resposta do servidor não há o que personalizar: fica a tela padrão.
    if (!comTelas) { visaoPadrao(corpo, aoCarregar); return; }
    acoes.prepend(el("button", { type: "button", class: "btn outline pz-abrir", onclick: () => comecarEdicao(), html: icon("sliders", 18) + " " + t("Personalizar") }),
      el("button", { type: "button", class: "btn outline pz-abrir pz-tv", onclick: () => { location.hash = "#/tv/montar"; }, html: icon("tela", 18) + " " + t("Modo TV") }));
    faixa.append(abasDasTelas({ aoTrocar: () => abrir(true), aoCriar: () => editar() }) || "");
    const tela = telaAtual();
    if (tela.blocos) montarTela(corpo, tela, { aoCarregar, faixa });
    else visaoPadrao(corpo, aoCarregar);
  };
  // `#/home?tela=…` vem do sino; `editar` e `recebidos` abrem a personalização.
  const pedido = new URLSearchParams(location.hash.split("?")[1]);
  if (pedido.size) history.replaceState(null, "", "#/home");
  telasGuardadas(pedido.has("recebidos")).then(() => {
    if (pedido.has("tela")) escolherTela(pedido.get("tela"));
    if (pedido.has("editar") || pedido.has("recebidos")) void comecarEdicao(pedido.has("recebidos") ? "recebidos" : "");
    else abrir(true);
  }, () => abrir(false));
}

/** Os inventários lado a lado, o que pede ação e os totais da empresa. */
function visaoPadrao(root, aoCarregar) {
  const cartoes = new Map(modulosDeInventario().length ? state.inventariosPermitidos().map(d => [d, cartaoInventario(d)]) : []);
  const resumo = el("div", { class: "ini-resumo" }, skeleton(3));
  root.replaceChildren(
    cartoes.size ? el("div", { class: "inv-cards" }, ...cartoes.values()) : "",
    resumo,
    cartaoTourNovidades() || "");

  api.get("/inicio/geral").then((dados) => {
    if (!root.isConnected) return;
    aoCarregar(dados.planta);
    for (const inv of dados.inventarios) cartoes.get(inv.dominio)?.replaceWith(cartaoInventario(inv.dominio, inv));
    resumo.replaceChildren(el("div", { class: "ini-grade" }, painelAtencao(dados), painelGestao(dados.gestao)));
  }).catch(() => {
    if (!root.isConnected) return;
    for (const [dominio, cartao] of cartoes) cartao.replaceWith(cartaoInventario(dominio, { numeros: [], alerta: null }));
    resumo.replaceChildren(el("p", { class: "muted", role: "status" }, t("Os indicadores estão indisponíveis. Os módulos continuam acessíveis no menu.")));
  });
}

/** O resumo de um inventário: indicadores, pendências e atividade só dele. */
export function renderInventario(root) {
  if (state.dominio === "infra" && !state.soDadosBasicos && state.podeModulo("ativos")) return renderPanorama(root);
  document.title = t("{dominioLabel} — Resumo", { dominioLabel: state.dominioLabel });
  ctx.setFab(null);
  ctx.setChrome(true);

  const resumo = el("div", { class: "ini-resumo" }, skeleton(3));
  root.replaceChildren(
    el("div", { class: "ini-cabecalho" },
      el("div", {}, el("h1", { class: "page-title" }, state.dominioLabel), el("p", { class: "page-sub ini-sub" }, t("Carregando…"))),
      el("div", { class: "ini-acoes" }, botaoLer(),
        state.podeEditar("ativos") ? el("button", { type: "button", class: "btn filled", html: icon("add", 18) + " " + state.itens.novo,
          onclick: async () => {
            if (state.dominio === "smartphone") { location.hash = "#/ativos?cadastro=1"; return; }
            const { abrirNovoAtivo } = await import("./ativos.js"); abrirNovoAtivo(null, () => ctx.rerender()); } }) : null)),
    resumo);
  carregarResumo(resumo);
}
