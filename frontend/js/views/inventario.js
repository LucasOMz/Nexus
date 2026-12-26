/**
 * A tela inicial (todos os inventários juntos) e o resumo de cada inventário.
 * @module views/inventario
 */
import { ICONE_INVENTARIO, ROTULO_INVENTARIO, state } from "../state.js";
import { api } from "../api.js";
import { ctx } from "../context.js";
import { el, icon, skeleton } from "../ui.js";
import { etiquetaInventario } from "../filtro_inventario.js";
import { ehDeInventario, modulosDeInventario } from "../niveis.js";
import { renderPainelGestor } from "./painel_gestor.js";
import { abrirLeituraRapida } from "./leitura_rapida.js";
import { cartaoTourNovidades } from "./tour_novidades.js";
import { LOCALE, LOCALE_NUMEROS, t, tServidor } from "../idioma.js";

const numero = new Intl.NumberFormat(LOCALE_NUMEROS);
const moeda = new Intl.NumberFormat(LOCALE_NUMEROS, { style: "currency", currency: "BRL", maximumFractionDigits: 0 });
const TONS_STATUS = [["uso", t("Em uso")], ["estoque", t("Em estoque")], ["manutencao", t("Em manutenção")], ["outros", t("Outros")]];
const ICONE_ATENCAO = { devolucao: "historico", transferencia: "transferir", garantia: "shield", manutencao: "manutencoes",
  consumivel: "produtos", conferencia: "contagens", linha: "chip", impressora: "print", desligamento: "porta" };
const ICONE_ATIVIDADE = { create: "add", status: "refresh", atribuir: "user", emprestimo: "loan", devolucao: "loan",
  transferir: "transferir", anexo: "arquivo", corrigir_local: "mapPin", certificado_descarte: "certificado" };

function saudacao() {
  const h = new Date().getHours();
  const periodo = h < 5 ? t("Boa noite") : h < 12 ? t("Bom dia") : h < 18 ? t("Boa tarde") : t("Boa noite");
  const primeiro = (state.user?.nome || "").trim().split(/\s+/)[0];
  return primeiro ? `${periodo}, ${primeiro}` : periodo;
}

function haQuanto(iso) {
  if (!iso) return "";
  const min = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));
  if (min < 1) return t("agora");
  if (min < 60) return t("há {n} min", { n: min });
  const h = Math.round(min / 60);
  if (h < 24) return t("há {n} h", { n: h });
  const d = Math.round(h / 24);
  return d === 1 ? t("ontem") : t("há {n} dias", { n: d });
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

/** Leva ao que o item pede, no inventário dele. */
function resolver(item) {
  const { destino, dominio, filtro } = item;
  if (filtro?.status) sessionStorage.setItem("filtro_status", filtro.status);
  if (filtro?.garantia) sessionStorage.setItem("filtro_garantia", filtro.garantia);
  if (!state.geral) return ctx.navigate(destino);
  const [modulo] = destino.split("?");
  if (ehDeInventario(modulo)) return ctx.abrirNoInventario(dominio || state.dominio, destino);
  state.filtroGeral = dominio || null;
  return ctx.navigate(destino);
}

function painelAtencao(dados) {
  const itens = dados.atencao || [];
  const linhas = itens.map(i => el("div", { class: `ini-atencao-linha ${i.tom}` },
    el("span", { class: "ini-atencao-ic", html: icon(ICONE_ATENCAO[i.tipo] || "alerta", 19) }),
    el("div", { class: "ini-atencao-txt" }, el("b", {}, tServidor(i.titulo), state.geral ? etiquetaInventario(i.dominio) : null), i.detalhe ? el("span", {}, tServidor(i.detalhe)) : null),
    el("strong", { class: "ini-atencao-qtd" }, numero.format(i.quantidade)),
    el("button", { type: "button", class: "btn outline ini-atencao-btn",
      onclick: () => resolver(i) }, tServidor(i.acao))));
  const ok = dados.em_ordem || [];
  const rodape = ok.length ? el("p", { class: "ini-atencao-ok" }, el("span", { html: icon("check", 16) }),
    ok.map(tServidor).join(" · ").replace(/^./, c => c.toUpperCase())) : null;
  return el("section", { class: "card ini-atencao" },
    el("div", { class: "ini-titulo" }, el("h2", { class: "section-title" }, t("Precisa da sua atenção")),
      state.podeModulo("avisos") ? el("button", { type: "button", class: "btn text", onclick: () => ctx.navigate("avisos") }, t("Ver todas")) : null),
    linhas.length ? el("div", { class: "ini-atencao-lista" }, ...linhas)
      : el("p", { class: "ini-vazio" }, el("span", { html: icon("check", 20) }), t("Tudo em dia. Nada pede ação agora.")),
    linhas.length ? rodape : null);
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

function painelAtividade(dados) {
  const lista = dados.atividade || [];
  return el("section", { class: "card ini-atividade" },
    el("div", { class: "ini-titulo" }, el("h2", { class: "section-title" }, t("Atividade recente")),
      dados.pode_auditoria ? el("button", { type: "button", class: "btn text", onclick: () => { location.hash = "#/auditoria"; } }, t("Auditoria")) : null),
    lista.length ? el("ul", {}, ...lista.map(a => el("li", {},
      el("button", { type: "button", class: "ini-atividade-item", onclick: () => { location.hash = `#/ativos?id=${a.ativo_id}`; } },
        el("span", { class: "ini-atividade-ic", html: icon(ICONE_ATIVIDADE[a.acao] || "edit", 17) }),
        el("span", { class: "ini-atividade-txt" }, el("span", {}, el("b", {}, tServidor(a.quem)), ` ${tServidor(a.frase)}`),
          a.detalhe ? el("small", {}, a.detalhe) : null),
        el("time", { datetime: a.quando, title: a.quando ? new Date(a.quando).toLocaleString(LOCALE) : "" }, haQuanto(a.quando))))))
      : el("p", { class: "muted" }, t("Nenhuma alteração recente.")));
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

/** Tela inicial: os inventários lado a lado, o que pede ação e os totais da empresa. */
function renderGeral(root) {
  document.title = t("Início — Nexus");
  ctx.setFab(null);
  ctx.setChrome(true);

  const cartoes = new Map(modulosDeInventario().length ? state.inventariosPermitidos().map(d => [d, cartaoInventario(d)]) : []);
  const resumo = el("div", { class: "ini-resumo" }, skeleton(3));
  const sub = el("p", { class: "page-sub ini-sub" }, t("Visão geral da empresa"));
  root.replaceChildren(
    el("div", { class: "ini-cabecalho" }, el("div", {}, el("h1", { class: "page-title" }, saudacao()), sub),
      el("div", { class: "ini-acoes" }, botaoLer())),
    cartoes.size ? el("div", { class: "inv-cards" }, ...cartoes.values()) : "",
    resumo,
    cartaoTourNovidades() || "");

  api.get("/inicio/geral").then((dados) => {
    if (!root.isConnected) return;
    sub.textContent = `${t("Visão geral da empresa")} · ${dados.planta || t("todas as plantas")}`;
    for (const inv of dados.inventarios) cartoes.get(inv.dominio)?.replaceWith(cartaoInventario(inv.dominio, inv));
    resumo.replaceChildren(el("div", { class: "ini-grade" }, painelAtencao(dados), painelGestao(dados.gestao)));
  }).catch(() => {
    if (!root.isConnected) return;
    for (const [dominio, cartao] of cartoes) cartao.replaceWith(cartaoInventario(dominio, { numeros: [], alerta: null }));
    resumo.replaceChildren(el("p", { class: "muted", role: "status" }, t("Os indicadores estão indisponíveis. Os módulos continuam acessíveis no menu.")));
  });
}

/** `dados` ausente: o cartão já abre o inventário enquanto os números não chegam. */
function cartaoInventario(dominio, dados = null) {
  const numeros = dados ? dados.numeros.map(n => el("span", {}, el("strong", {}, numero.format(n.valor)), tServidor(n.rotulo)))
    : [1, 2].map(() => el("span", { class: "inv-card-espera" }, el("strong", {}, "\u00a0"), "\u00a0"));
  const alerta = dados?.alerta;
  return el("button", { type: "button", class: "card inv-card", "aria-busy": dados ? null : "true", onclick: () => ctx.abrirNoInventario(dominio) },
    el("span", { class: "inv-card-nome" }, el("span", { class: `inv-icone ${dominio}`, html: icon(ICONE_INVENTARIO[dominio], 21) }),
      ROTULO_INVENTARIO[dominio], el("span", { class: "inv-card-seta", html: icon("setaDir", 19) })),
    numeros.length ? el("span", { class: "inv-card-numeros" }, ...numeros) : null,
    dados && !numeros.length && !alerta ? null
      : el("span", { class: "inv-card-alerta" + (alerta ? ` ${alerta.tom}` : dados ? " ok" : "") },
        alerta ? `${tServidor(alerta.titulo)}: ${numero.format(alerta.quantidade)}` : dados ? t("Tudo em dia") : "\u00a0"));
}

function painelGestao(linhas) {
  if (!linhas.length) return null;
  const abrir = (destino) => (ehDeInventario(destino) ? ctx.abrirNoInventario("smartphone", destino) : ctx.navigate(destino));
  return el("section", { class: "card ini-gestao" },
    el("div", { class: "ini-titulo" }, el("h2", { class: "section-title" }, t("Gestão")),
      state.podeModulo("relatorios") ? el("button", { type: "button", class: "btn text", onclick: () => ctx.navigate("relatorios") }, t("Relatórios")) : null),
    ...linhas.map(l => el("button", { type: "button", class: "ini-gestao-linha", onclick: () => abrir(l.destino) },
      el("span", {}, tServidor(l.rotulo)), el("strong", {}, (l.tipo === "moeda" ? moeda : numero).format(l.valor)))));
}

/** O resumo de um inventário: indicadores, pendências e atividade só dele. */
export function renderInventario(root) {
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
