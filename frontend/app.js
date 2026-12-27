/**
 * Bootstrap da aplicação:
 *  - Login → tela inicial (todos os inventários) → um inventário → módulos.
 *  - Shell M3 (topbar + Navigation Rail/Bottom Nav + FAB) com botão
 *    permanente de "voltar ao menu inicial" e botão de 3 barras (drawer).
 * @module app
 */
import { state, ICONE_INVENTARIO, ROTULO_INVENTARIO } from "./js/state.js";
import { api, encerrarSessao, replayOfflineQueue } from "./js/api.js";
import { entrarNaTV, lembrarDaTV, monitorarSessao, rotaDepoisDoLogin } from "./js/sessao.js";
import { abrirTV } from "./js/views/tv.js";
import { renderMontarTV } from "./js/views/tv_montar.js";
import { criarChatIa } from "./js/chat_ia.js";
import { Router } from "./js/router.js";
import { ctx } from "./js/context.js";
import { el, icon, toast, mostrarErro, dialog, alinharAoBotao } from "./js/ui.js";
import { abrirBusca, ligarAtalhoDeBusca } from "./js/views/busca.js";
import { APP_VERSION } from "./js/version.js";
import { renderLogin } from "./js/views/login.js";
import { renderHome, renderInventario } from "./js/views/inventario.js";
import { mostrarConviteDoTour } from "./js/views/tour_novidades.js";
import { renderAtivos } from "./js/views/ativos.js";
import { renderLinhas } from "./js/views/linhas.js";
import { renderRacks, renderRede } from "./js/views/rede.js";
import { renderImpressao } from "./js/views/impressao.js";
import { renderCalendario } from "./js/views/calendario.js";
import { renderKanban } from "./js/views/kanban.js";
import { renderMapa } from "./js/views/mapa.js";
import { renderReporte } from "./js/views/reporte.js";
import { renderProdutos } from "./js/views/produtos.js";
import { renderMovimentacoes } from "./js/views/movimentacoes.js";
import { renderContagens } from "./js/views/contagens.js";
import { renderFinanceiro } from "./js/views/financeiro.js";
import { renderContratos } from "./js/views/contratos.js";
import { renderDescarte } from "./js/views/descarte.js";
import { renderSoftware } from "./js/views/software.js";
import { renderEmprestimos } from "./js/views/emprestimos.js";
import { renderMonitor } from "./js/views/monitor_impressoras.js";
import { renderSeguranca } from "./js/views/seguranca.js";
import { renderRh } from "./js/views/rh.js";
import { renderDesligamentos } from "./js/views/desligamentos.js";
import { renderManutencoes } from "./js/views/manutencoes.js";
import { renderScanner, stopScanner } from "./js/views/scanner.js";
import { renderRelatorios } from "./js/views/relatorios.js";
import { renderCadastros } from "./js/views/cadastros.js";
import { renderAdmin } from "./js/views/admin.js";
import { renderHistorico } from "./js/views/admin_auditoria.js";
import { renderAvisos } from "./js/views/avisos.js";
import { botaoEasterEgg } from "./js/easteregg.js";
import * as barraLateral from "./js/barra_lateral.js";
import { abrirPainelModulos } from "./js/painel_modulos.js";
import * as ordenar from "./js/ordenar.js";
import { ehDeInventario, ficaNosDois, GRUPOS_GERAIS, inventariosDoModulo, modulosDeInventario, modulosDoInventario, telaDeEntrada } from "./js/niveis.js";
import { conferirVersaoDoServidor } from "./js/versao_servidor.js";
import { sinoNotificacoes } from "./js/notificacoes.js";
import { IDIOMA, IDIOMAS, t, guardarIdioma, escolhaNaEntrada } from "./js/idioma.js";

const MODULOS = {
  ativos: { rotulo: t("Equipamentos"), icone: "ativos" },
  linhas: { rotulo: t("Linhas"), icone: "chip" },
  racks: { rotulo: t("Racks"), icone: "modulos" },
  rede: { rotulo: t("Mapa da rede"), icone: "switchRede" },
  produtos: { rotulo: t("Consumíveis"), icone: "produtos" },
  movimentacoes: { rotulo: t("Transferências"), icone: "movimentacoes" },
  manutencoes: { rotulo: t("Manutenções"), icone: "manutencoes" },
  scanner: { rotulo: t("Leitura"), completo: t("Leitura de QR code"), icone: "scanner" },
  contagens: { rotulo: t("Contagens"), icone: "contagens" },
  financeiro: { rotulo: t("Financeiro"), icone: "wallet" },
  contratos: { rotulo: t("Contratos"), icone: "contract" },
  descarte: { rotulo: t("Descarte de equipamentos"), icone: "certificado" },
  software: { rotulo: t("Software e licenças"), icone: "software" },
  emprestimos: { rotulo: t("Empréstimos"), icone: "loan" },
  desligamentos: { rotulo: t("Desligamentos"), icone: "porta" },
  rh: { rotulo: t("Recursos Humanos"), icone: "cadastros" },
  monitor: { rotulo: t("Monitor de impressoras"), icone: "printerMonitor" },
  seguranca: { rotulo: t("Segurança da conta"), icone: "shield" },
  relatorios: { rotulo: t("Relatórios"), icone: "relatorios" },
  calendario: { rotulo: t("Calendário"), icone: "calendario" },
  kanban: { rotulo: t("Atividades da equipe"), icone: "kanban" },
  mapa: { rotulo: t("Mapa 3D"), icone: "cube3d" },
  impressao: { rotulo: t("Impressão"), icone: "print" },
  cadastros: { rotulo: t("Cadastros"), icone: "cadastros" },
  auditoria: { rotulo: t("Histórico de alterações"), icone: "historico" },
  reporte: { rotulo: t("Reporte de Erro"), icone: "reporte" },
  avisos: { rotulo: t("Avisos"), icone: "bell" },
  admin: { rotulo: t("Administração"), icone: "settings" },
};

const VIEWS = {
  home: renderHome,
  tv: renderMontarTV,
  inventario: renderInventario,
  ativos: renderAtivos,
  linhas: renderLinhas,
  racks: renderRacks,
  rede: renderRede,
  auditoria: renderHistorico,
  produtos: renderProdutos,
  movimentacoes: renderMovimentacoes,
  manutencoes: renderManutencoes,
  scanner: renderScanner,
  contagens: renderContagens,
  financeiro: renderFinanceiro,
  contratos: renderContratos,
  descarte: renderDescarte,
  software: renderSoftware,
  emprestimos: renderEmprestimos,
  desligamentos: renderDesligamentos,
  rh: renderRh,
  monitor: renderMonitor,
  avisos: renderAvisos,
  seguranca: renderSeguranca,
  relatorios: renderRelatorios,
  calendario: renderCalendario,
  kanban: renderKanban,
  mapa: renderMapa,
  impressao: renderImpressao,
  cadastros: renderCadastros,
  reporte: renderReporte,
  admin: renderAdmin,
};

// O que já vem no menu da tela inicial. O RH aparece para quem é do RH; o
// administrador tem tudo e o encontra em "Todos os módulos".
const ATALHOS_GERAIS = ["rh", "desligamentos", "manutencoes", "emprestimos", "relatorios", "financeiro", "contratos"];
const BOTTOM_GERAL = ["relatorios", "manutencoes", "scanner"];
const BOTTOM_INVENTARIO = ["ativos", "scanner"];

const router = new Router();
let shellBuilt = false;
let fabEl = null;
let chatIa = null;
let consultaChat = 0;
let timerChat;
let currentPath = "home";
let revisaoTela = 0;

const currentRoute = () => (location.hash || "#/home").replace(/^#\/?/, "").split(/[?/]/)[0] || "home";

// ---------------------------------------------------------------------------
// Shell
// ---------------------------------------------------------------------------
function buildShell() {
  const root = document.getElementById("app");
  root.innerHTML = "";

  const menuMobile = el("button", { class: "iconbtn nexus-menu-mobile", type: "button",
    title: t("Menu"), "aria-label": t("Menu"), "aria-haspopup": "dialog",
    onclick: () => openDrawer(), html: icon("menu") });
  const homeBtn = el("button", { class: "iconbtn nexus-home-mobile", title: t("Início"), "aria-label": t("Início"), onclick: () => router.go("home"), html: icon("home") });

/**
 * Seletor da planta que a tela está mostrando.
 *
 * Administradores podem consolidar todas as plantas. Quem atua em mais de uma
 * planta escolhe entre as suas.
 */
function seletorDePlanta() {
  if (!state.acessaTodasPlantas && state.plantasAcesso.length < 2) return state.user?.planta_sigla
    ? el("span", { class: "nexus-planta-fixa", title: t("Planta da sua conta") }, state.user.planta_sigla)
    : null;

  const caixa = el("select", {
    class: "seletor-planta",
    title: t("Planta que esta tela está mostrando"),
    "aria-label": t("Planta que esta tela está mostrando"),
    onchange: (ev) => {
      const valor = ev.target.value;
      state.plantaAtiva = valor === "" ? null : Number(valor);
      // Redesenha a tela atual: os dados visíveis mudam de escopo. `ctx.rerender`
      // é o mesmo caminho que o botão de recarregar usa — não inventa navegação.
      if (ctx.rerender) ctx.rerender();
      else location.reload();
    },
  },
    state.acessaTodasPlantas ? el("option", { value: "" }, t("Todas as plantas")) : null,
  );

  // As plantas vêm do servidor. Falha em silêncio: sem a lista, o seletor
  // fica só com "Todas", que é o comportamento anterior.
  const opcoes = state.acessaTodasPlantas ? api.get("/plantas/opcoes") : Promise.resolve(state.plantasAcesso);
  opcoes.then((lista) => {
    const atual = state.plantaAtiva;
    for (const p of lista || []) {
      caixa.append(el("option", { value: String(p.id) }, p.nome || p.sigla || String(p.id)));
    }
    caixa.value = atual === null || atual === undefined ? "" : String(atual);
  }).catch(() => {});

  return caixa;
}

  const badge = el("div", { class: "inv-lugar", id: "inv-lugar" });
  const nome = state.user?.nome?.trim() || "Nexus";
  const iniciais = nome.split(/\s+/).slice(0, 2).map(parte => parte[0]).join("").toUpperCase();
  const conta = el("details", { class: "nexus-conta" },
    el("summary", { class: "nexus-avatar", "aria-label": t("Menu da conta de {nome}", { nome }), title: nome }, iniciais),
    el("div", { class: "nexus-conta-menu" },
      el("strong", {}, nome),
      el("button", { class: "btn outline", title: TITULO_TEMA, onclick: () => { conta.open = false; abrirSeletorDeTema(); } },
        el("span", { class: "nexus-conta-tema", html: iconeDoModo() }), t("Aparência")),
      state.soRh && state.podeModulo("seguranca") ? el("button", { class: "btn outline", onclick: () => { conta.open = false; router.go("seguranca"); } },
        el("span", { html: icon("shield", 18) }), t("Segurança da conta")) : null,
      el("button", { class: "btn outline", onclick: atualizarAplicativo },
        el("span", { html: icon("download", 18) }), t("Atualizar aplicativo")),
      el("button", { class: "btn outline", onclick: () => { conta.open = false; abrirSeletorDeIdioma(); } },
        el("span", { html: icon("globo", 18) }), t("Idioma")),
      el("button", { class: "btn outline", onclick: logout }, el("span", { html: icon("logout", 18) }), t("Sair")),
      el("small", { class: "muted" }, t("Versão {versao}", { versao: APP_VERSION }))));
  conta.addEventListener("focusout", ev => {
    if (ev.relatedTarget && !conta.contains(ev.relatedTarget)) conta.open = false;
  });
  conta.addEventListener("keydown", ev => {
    if (ev.key === "Escape" && conta.open) {
      conta.open = false;
      conta.querySelector("summary").focus();
    }
  });

  const topbar = el("header", { class: "topbar" },
    menuMobile,
    homeBtn,
    el("div", { class: "brand", html: '<span class="long">Nexus</span>' }),
    state.soRh ? null : el("button", { class: "nexus-busca", type: "button", onclick: abrirBusca,
      "aria-label": t("Buscar ativo, patrimônio ou ir para um módulo"), "aria-keyshortcuts": "Control+K Meta+K" },
      el("span", { html: icon("search", 20) }),
      el("span", { class: "nexus-busca-texto" }, t("Buscar ativo, patrimônio ou ir para um módulo")),
      el("kbd", { class: "nexus-busca-atalho" }, /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘ K" : "Ctrl K")),
    el("div", { class: "spacer" }),
    seletorDePlanta(),
    badge,
    sinoNotificacoes(),
    conta,
  );

  const lateral = el("aside", { class: "nexus-lateral" },
    el("button", { class: "nexus-marca", type: "button", onclick: () => router.go("home"), "aria-label": t("Nexus, início") },
      el("span", { class: "nexus-marca-icone", "aria-hidden": "true" }), "Nexus"),
    el("nav", { class: "nexus-nav", id: "rail", "aria-label": t("Atalhos da barra lateral") }),
    el("div", { class: "nexus-nav nexus-nav-admin", id: "nexus-nav-admin" }));
  const content = el("main", { class: "content", id: "view" });
  const bottomnav = el("nav", { class: "bottomnav", "data-nav": "bottom", id: "bottomnav" });

  root.append(topbar, el("div", { class: "shell" }, lateral, content), bottomnav);

  fabEl = el("button", { class: "fab hidden" });
  document.body.append(fabEl);

  shellBuilt = true;
  timerChat = setInterval(() => {
    if (document.hidden) return;
    atualizarChat();
    contarDesligamentos();
    contarInventarios();
  }, 30000);
  window.addEventListener("focus", atualizarChat);
  updateBadge();
}

// A disponibilidade da IA muda raramente (configuração do administrador):
// ao trocar de tela, só consulta de novo depois de um minuto.
let chatConsultadoEm = 0;
const CHAT_VALIDADE_MS = 60000;

async function atualizarChat({ seVencido = false } = {}) {
  if (!shellBuilt) return;
  if (seVencido && Date.now() - chatConsultadoEm < CHAT_VALIDADE_MS) {
    chatIa?.atualizarEscopo();
    return;
  }
  chatConsultadoEm = Date.now();
  const consulta = ++consultaChat;
  const dados = state.soDadosBasicos ? null : await api.get("/ia/disponibilidade").catch(() => null);
  if (!shellBuilt || consulta !== consultaChat) return;
  if (!dados?.disponivel) {
    chatIa?.elemento.remove();
    chatIa = null;
    return;
  }
  if (!chatIa) {
    chatIa = criarChatIa();
    document.body.append(chatIa.elemento);
  }
  chatIa.atualizarEscopo();
}

function destroyShell() {
  if (fabEl) { fabEl.remove(); fabEl = null; }
  clearInterval(timerChat);
  chatConsultadoEm = 0;
  window.removeEventListener("focus", atualizarChat);
  consultaChat++;
  chatIa?.elemento.remove();
  chatIa = null;
  shellBuilt = false;
}

/** Na tela inicial e nas telas gerais não há um inventário aberto: a troca some. */
function updateBadge() {
  const lugar = document.getElementById("inv-lugar");
  const mostrado = state.soRh || state.geral ? "" : state.dominio;
  if (!lugar || lugar.dataset.dominio === mostrado) return;
  lugar.dataset.dominio = mostrado;
  lugar.replaceChildren(...(mostrado ? [seletorInventario()] : []));
}

/**
 * As escolhas de aparência, uma lista por eixo.
 *
 * Os eixos são independentes e os valores são os MESMOS de `data-estilo`,
 * `data-theme`, `data-paleta` e `data-fundo` no CSS. `claro`/`escuro` são as
 * cores da amostra em cada modo.
 */
const ESTILOS = [
  { valor: "padrao", rotulo: t("Padrão"), dica: t("Cores sólidas") },
  { valor: "vidro", rotulo: t("Vidro"), dica: t("Translúcido, com desfoque") },
];
const MODOS = [
  { valor: "light", rotulo: t("Claro"), icone: "sun" },
  { valor: "dark", rotulo: t("Escuro"), icone: "moon" },
];
// Cor dos ÍCONES e dos botões — o destaque da tela.
const PALETAS = [
  { valor: "nexus", rotulo: t("Verde"), claro: "#087344", escuro: "#99D5B3" },
  { valor: "azul", rotulo: t("Azul"), claro: "#2C5A8C", escuro: "#A3C9F0" },
  { valor: "roxo", rotulo: t("Roxo"), claro: "#6A4C93", escuro: "#D3BBFF" },
  { valor: "ambar", rotulo: t("Âmbar"), claro: "#8A6000", escuro: "#F5C542" },
  { valor: "classico", rotulo: t("Vermelho"), claro: "#B3261E", escuro: "#FFB4AB" },
];
// Cor de FUNDO — escolha separada, para combinar como quiser.
const FUNDOS = [
  { valor: "verde", rotulo: t("Verde"), claro: "#D3E6D8", escuro: "#1D3325" },
  { valor: "neutro", rotulo: t("Neutro"), claro: "#DEDFE1", escuro: "#2E3033" },
  { valor: "azul", rotulo: t("Azul"), claro: "#CFDEF2", escuro: "#1B2E4A" },
  { valor: "areia", rotulo: t("Areia"), claro: "#EBDDC4", escuro: "#3B2F1F" },
];
const TITULO_TEMA = t("Aparência");
const ICONE_TEMA = { light: "sun", dark: "moon" };

/** Icone do botao, conforme o modo atual. */
function iconeDoModo() {
  return icon(ICONE_TEMA[state.theme] || "moon");
}

function atualizarIconeDoTema() {
  const glyph = document.querySelector(".nexus-conta-tema");
  if (glyph) glyph.innerHTML = iconeDoModo();
}

/**
 * Janela de aparência.
 *
 * NÃO fecha ao escolher: a mudança vale na hora e a própria tela atrás é a
 * prévia. As escolhas vão para a CONTA; só t("Reduzir transparência") fica neste
 * computador, porque depende do desempenho dele.
 */
function abrirSeletorDeTema() {
  const pintores = [];
  const repintar = () => pintores.forEach((pintar) => pintar());

  const grupo = (titulo, classe, lista, atual, aplicar, desenhar) => {
    const escolhido = el("span", { class: "ap-escolhido" });
    const botoes = lista.map((o) => el("button", {
      type: "button", class: "ap-opcao", "aria-label": `${titulo}: ${o.rotulo}`, title: o.rotulo,
      onclick: () => { aplicar(o.valor); repintar(); },
    }, ...desenhar(o)));
    pintores.push(() => {
      lista.forEach((o, i) => botoes[i].setAttribute("aria-pressed", String(o.valor === atual())));
      escolhido.textContent = lista.find((o) => o.valor === atual())?.rotulo || "";
    });
    return el("section", {},
      el("div", { class: "ap-titulo" }, el("h3", {}, titulo), escolhido),
      el("div", { class: classe }, ...botoes));
  };

  const amostra = (o) => {
    const cor = el("span", { class: "ap-cor", html: icon("check", 18) });
    pintores.push(() => { cor.style.background = state.theme === "dark" ? o.escuro : o.claro; });
    return [cor, el("span", {}, o.rotulo)];
  };
  const miniatura = (o) => [
    el("span", { class: `ap-mini ${o.valor}`, "aria-hidden": "true" },
      el("i", { class: "ap-mini-lado" }), el("i", { class: "ap-mini-topo" }),
      el("i"), el("i"), el("i", { class: "ap-mini-lista" })),
    el("b", {}, o.rotulo), el("small", {}, o.dica),
  ];

  const opaco = el("input", { type: "checkbox", onchange: () => state.setVidroOpaco(opaco.checked) });
  opaco.checked = state.vidroOpaco;
  const linhaOpaco = el("label", { class: "ap-opaco" }, opaco,
    el("span", {}, el("b", {}, t("Reduzir transparência")),
      el("small", {}, t("Só neste aparelho. Use se o sistema ficar lento."))));
  pintores.push(() => { linhaOpaco.hidden = state.estilo !== "vidro"; });

  const corpo = el("div", { class: "ap-corpo" },
    el("div", { class: "ap-coluna" },
      grupo(t("Estilo"), "ap-estilos", ESTILOS, () => state.estilo, (v) => state.setEstilo(v), miniatura),
      linhaOpaco),
    el("div", { class: "ap-coluna" },
      grupo(t("Modo"), "ap-modos", MODOS, () => state.theme,
        (v) => { state.setTheme(v); atualizarIconeDoTema(); },
        (o) => [el("span", { class: "ap-icone", html: icon(o.icone, 18) }), el("span", {}, o.rotulo)]),
      grupo(t("Cor de destaque"), "ap-cores destaque", PALETAS, () => state.paleta, (v) => state.setPaleta(v), amostra),
      grupo(t("Cor de fundo"), "ap-cores", FUNDOS, () => state.fundo, (v) => state.setFundo(v), amostra),
      el("p", { class: "ap-nota" }, t("Fica salvo na sua conta e acompanha você em qualquer computador."))));
  repintar();

  const { dlg } = dialog({ title: TITULO_TEMA, body: corpo, actions: [{ label: "Concluir", variant: "filled" }] });
  dlg.classList.add("ap-janela");
}

/**
 * Janela de idioma. Salva na conta e recarrega na mesma tela: todo o texto
 * da página muda de uma vez.
 */
function abrirSeletorDeIdioma() {
  let salvando = false;
  const escolher = async (valor) => {
    if (salvando) return;
    if (valor === IDIOMA) { janela.close(); return; }
    salvando = true;
    lista.setAttribute("inert", "");
    try {
      await salvarIdioma(valor);
      location.reload();
    } catch (e) {
      salvando = false;
      lista.removeAttribute("inert");
      mostrarErro(e, t("salvar o idioma"));
    }
  };
  const lista = el("div", { class: "idioma-lista" }, ...IDIOMAS.map(({ valor, nome }) => el("button", {
    type: "button", class: "idioma-opcao", lang: valor, "aria-pressed": String(valor === IDIOMA), onclick: () => escolher(valor),
  }, el("span", {}, nome), el("span", { class: "idioma-marca", html: icon("check", 20) }))));
  const janela = dialog({
    title: t("Idioma"),
    body: el("div", {}, lista,
      el("p", { class: "ap-nota" }, t("Fica salvo na sua conta. O que a empresa cadastrou, os e-mails e os arquivos continuam como estão."))),
    actions: [{ label: t("Fechar"), variant: "text" }],
  });
  janela.dlg.classList.add("idioma-janela");
}

/** Grava na conta. O navegador só muda depois que o servidor confirma. */
async function salvarIdioma(valor) {
  const salvo = await api.put("/auth/preferencias", { idioma: valor });
  if (state.user) state.setUser({ ...state.user, idioma: salvo.idioma });
  escolhaNaEntrada.limpar();
  guardarIdioma(valor);
}

/**
 * O idioma é da conta. Quem escolheu na tela de entrada leva a escolha para a
 * conta; senão, a página segue o que a conta já tinha.
 * @returns {Promise<boolean>} se a página precisa recarregar
 */
async function seguirIdiomaDaConta(usuario) {
  if (!usuario || usuario.idioma === undefined) return false; // servidor anterior a esta opção
  const daConta = usuario.idioma || "pt";
  const escolhido = escolhaNaEntrada.ler();
  if (escolhido) {
    if (escolhido === daConta) escolhaNaEntrada.limpar();
    // Sem conseguir salvar agora (primeiro acesso incompleto), tenta na próxima.
    else await salvarIdioma(escolhido).catch(() => {});
    return false;
  }
  if (daConta === IDIOMA) return false;
  guardarIdioma(daConta);
  return true;
}

function toggleTheme() {
  state.setTheme(state.theme === "dark" ? "light" : "dark");
  atualizarIconeDoTema();
  ctx.rerender();
}

async function logout() {
  await encerrarSessao();
  location.hash = "#/";
  location.reload();
}

/**
 * Indicador de inventário na barra superior — e, havendo mais de um
 * disponível, um atalho para trocar.
 *
 * Antes era só um rótulo: para trocar, era preciso abrir o menu e procurar
 * t("Trocar inventário"). Quem tem acesso aos dois alterna com frequência, e o
 * caminho longo não se justifica. Sem acesso ao outro inventário, o indicador
 * continua apenas informativo.
 */
function seletorInventario() {
  const permitidos = state.inventariosPermitidos();
  const atual = state.dominio;
  const iconeDe = (chave) => icon(ICONE_INVENTARIO[chave], 18);

  const botao = el("button", {
    type: "button",
    class: "inv-badge",
    id: "inv-badge",
    "aria-label": permitidos.length > 1 ? t("Trocar de inventário. Atual: {atual}", { atual: state.dominioLabel }) : state.dominioLabel,
    html: iconeDe(atual),
  }, el("span", { class: "inv-rotulo" },
    el("span", { class: "inv-rotulo-longo" }, state.dominioLabel),
    el("span", { class: "inv-rotulo-curto" }, state.dominioLabel)));

  // Com um inventário só não há escolha a oferecer.
  if (permitidos.length < 2) {
    botao.classList.add("sem-troca");
    botao.title = t("Seu acesso é somente a este inventário");
    return botao;
  }

  botao.title = t("Trocar de inventário");
  botao.append(el("span", { class: "inv-seta", html: icon("chevron", 14) }));

  let menu = null;
  const fora = (ev) => {
    if (menu && !menu.contains(ev.target) && !botao.contains(ev.target)) fechar();
  };
  const porEsc = (ev) => { if (ev.key === "Escape") fechar(); };

  function fechar() {
    if (!menu) return;
    menu.remove();
    menu = null;
    document.removeEventListener("click", fora, true);
    document.removeEventListener("keydown", porEsc, true);
  }

  function abrir() {
    menu = el("div", { class: "inv-seletor" },
      el("div", { class: "titulo" }, t("Trocar inventário")),
      ...permitidos.map((chave) => el("button", {
        type: "button",
        class: `inv-opcao${chave === atual ? " atual" : ""}`,
        // O ícone vai pelo `html`, e não como filho: um texto passado como
        // filho vira `textContent`, e a marcação do SVG aparecia escrita na
        // tela em vez de desenhada.
        html: iconeDe(chave)
          + `<span>${ROTULO_INVENTARIO[chave] || chave}</span>`
          + (chave === atual ? `<span class="marca">${icon("check", 16)}</span>` : ""),
        onclick: () => (chave === state.dominio ? fechar() : trocarInventario(chave)),
      })),
    );

    // Fica no contêiner do botão, mas alinhado ao PRÓPRIO botão.
    const ancora = botao.parentElement;
    ancora.style.position = "relative";
    ancora.append(menu);
    alinharAoBotao(menu, botao, ancora, 6);

    // Um tick para o clique atual não fechar o menu na hora.
    setTimeout(() => {
      document.addEventListener("click", fora, true);
      document.addEventListener("keydown", porEsc, true);
    }, 0);
  }

  botao.addEventListener("click", (ev) => {
    ev.stopPropagation();
    menu ? fechar() : abrir();
  });
  return botao;
}

/**
 * Troca o inventário ativo **mantendo a tela atual**.
 *
 * Quem está nos consumíveis de Computadores quer ver os de Impressoras, não
 * voltar ao começo a cada troca. A página recarrega porque tudo dentro do
 * inventário é filtrado por ele: recarregar garante que nenhuma tela continue
 * com dado do anterior.
 */
function trocarInventario(chave) {
  state.setDominio(chave);
  // Tela que o outro inventário não tem (Linhas, Monitor…): abre o resumo dele.
  const rota = currentRoute();
  if (!["inventario", "scanner", ...modulosDoInventario(chave)].includes(rota)) location.replace("#/inventario");
  location.reload();
}

/** Entra num inventário, já na tela pedida. */
function abrirNoInventario(dominio, rota = "inventario") {
  const destino = "#/" + rota;
  state.definirNivel(false);
  if (dominio !== state.dominio) {
    state.setDominio(dominio);
    location.hash = destino;
    location.reload();
  } else if (location.hash === destino) renderRoute(currentRoute());
  else location.hash = destino;
}

/**
 * Abre um módulo a partir da parte geral. O que é de inventário precisa saber
 * de qual: com um só possível, vai direto; com mais de um, pergunta.
 */
function abrirModulo(chave) {
  if (!ehDeInventario(chave)) { router.go(chave); return; }
  const opcoes = inventariosDoModulo(chave);
  if (opcoes.length === 1) { abrirNoInventario(opcoes[0], chave); return; }
  const janela = dialog({
    title: t("{modulo}: de qual inventário?", { modulo: MODULOS[chave].rotulo }),
    body: el("div", { class: "inv-escolha" }, ...opcoes.map(dominio => el("button", { type: "button", class: "btn outline",
      html: icon(ICONE_INVENTARIO[dominio], 20) + `<span>${ROTULO_INVENTARIO[dominio]}</span>`,
      onclick: () => { janela.close(); abrirNoInventario(dominio, chave); } }))),
    actions: [{ label: t("Cancelar"), variant: "text" }],
  });
}

/** Os módulos da parte geral que a conta pode abrir. */
function modulosGerais() {
  const permitidos = modulosPermitidos();
  return permitidos.filter(chave => !ehDeInventario(chave));
}

function modulosPermitidos() {
  return Object.keys(MODULOS).filter(chave => state.podeModulo(chave));
}

/** Dentro do inventário, a lista tem o nome do que ele guarda. */
function nomearModulos() {
  const { lista, icone } = state.geral ? state.itensDe("ti") : state.itens;
  Object.assign(MODULOS.ativos, { rotulo: lista, icone });
  MODULOS.monitor.rotulo = state.geral ? t("Monitor de impressoras") : t("Monitor");
}

// ---------------------------------------------------------------------------
// O número de desligamentos abertos, ao lado do nome no menu
// ---------------------------------------------------------------------------
let aRecolher = 0;
let recolherConsultadoEm = 0;
let recolherPlanta;

async function contarDesligamentos(agora = false) {
  if (!shellBuilt || !state.podeModulo("desligamentos")) return;
  if (!agora && recolherPlanta === state.plantaAtiva && Date.now() - recolherConsultadoEm < 60000) return;
  recolherPlanta = state.plantaAtiva;
  recolherConsultadoEm = Date.now();
  const antes = aRecolher;
  try { aRecolher = (await api.get("/desligamentos/quantos")).abertos; } catch { return; } // sem resposta: fica o número anterior
  if (shellBuilt && antes !== aRecolher) updateNav(currentPath);
}

// Quantos equipamentos há em cada inventário, ao lado do nome no menu.
let quantidades = {};
let quantidadesConsultadasEm = 0;
let quantidadesPlanta;

async function contarInventarios() {
  if (!shellBuilt || !state.geral || state.soRh) return;
  if (quantidadesPlanta === state.plantaAtiva && Date.now() - quantidadesConsultadasEm < 60000) return;
  quantidadesPlanta = state.plantaAtiva;
  quantidadesConsultadasEm = Date.now();
  const antes = JSON.stringify(quantidades);
  try { quantidades = await api.get("/inicio/quantidades"); } catch { return; }
  if (shellBuilt && antes !== JSON.stringify(quantidades)) updateNav(currentPath);
}

const itemDoMenu = ({ rotulo, icone, classe = "", ativo = false, acao, numero = null }) => el("button", {
  class: `nav-item ${classe}${ativo ? " active" : ""}`, type: "button", title: rotulo, "aria-current": ativo ? "page" : null, onclick: acao,
}, el("span", { class: "nexus-nav-icone", html: icon(icone, 21) }),
numero == null ? null : el("span", { class: "nav-total" }, numero > 9999 ? "9999+" : String(numero)),
el("span", {}, rotulo));

const tituloDoMenu = (texto, editar) => el("div", { class: "barra-titulo" }, el("span", {}, texto),
  editar ? el("button", { class: "barra-editar", type: "button", title: t("Personalizar barra lateral"),
    "aria-label": t("Personalizar barra lateral"), onclick: () => openDrawer(true), html: icon("edit", 15) }) : null);

/** O menu de dentro de um inventário: só o que é dele. */
function menuDoInventario(active) {
  const modulos = modulosDoInventario();
  return [
    itemDoMenu({ rotulo: t("Visão geral"), icone: "back", classe: "nav-voltar", acao: () => router.go("home") }),
    el("div", { class: "nav-inventario" },
      el("span", { class: `inv-icone ${state.dominio}`, html: icon(ICONE_INVENTARIO[state.dominio], 20) }), el("span", {}, state.dominioLabel)),
    itemDoMenu({ rotulo: t("Resumo"), icone: "graficos", ativo: active === "inventario", acao: () => router.go("inventario") }),
    ...modulos.map(chave => navButton(chave, active)),
    ...(MODULOS[active] && !modulos.includes(active) ? [tituloDoMenu(t("Aberto agora")), navButton(active, active)] : []),
  ];
}

/** O menu da parte geral. `chaves`: os módulos a mostrar, já em ordem. */
function menuGeral(active, chaves, { editar = false } = {}) {
  const grupos = GRUPOS_GERAIS.map(([nome, itens]) => [nome, chaves.filter(chave => itens.includes(chave))]).filter(([, itens]) => itens.length);
  if (editar && !grupos.length) grupos.push([t("Seus atalhos"), []]);
  return [
    navButton("home", active),
    ...(modulosDeInventario().length ? [tituloDoMenu(t("Inventários")),
      ...state.inventariosPermitidos().map(dominio => itemDoMenu({ rotulo: ROTULO_INVENTARIO[dominio], icone: ICONE_INVENTARIO[dominio],
        numero: quantidades[dominio], acao: () => abrirNoInventario(dominio) }))] : []),
    ...grupos.flatMap(([nome, itens], i) => [tituloDoMenu(nome, editar && i === 0), ...itens.map(chave => navButton(chave, active))]),
  ];
}

function navButton(key, active) {
  const meta = key === "home" ? { rotulo: t("Início"), icone: "home" } : MODULOS[key];
  const qtd = key === "desligamentos" ? aRecolher : 0;
  return el("button", {
    class: "nav-item" + (key === active ? " active" : ""),
    type: "button",
    title: meta.rotulo,
    "aria-current": key === active ? "page" : null,
    "aria-label": qtd ? t("{modulo}, {n} para recolher", { modulo: meta.rotulo, n: qtd }) : null,
    onclick: () => router.go(key),
  }, el("span", { class: "nexus-nav-icone", html: icon(meta.icone, 21) }),
  qtd ? el("b", { class: "nav-qtd" }, qtd > 99 ? "99+" : String(qtd)) : null,
  el("span", {}, meta.rotulo));
}

const CHAVE_RECOLHIDA = "nexus.barra.recolhida";
const atalhosPadrao = () => ATALHOS_GERAIS.filter(chave => chave !== "rh" || !state.isAdmin);
const barraRecolhida = () => localStorage.getItem(CHAVE_RECOLHIDA) === "1";

function alternarBarra() {
  localStorage.setItem(CHAVE_RECOLHIDA, barraRecolhida() ? "0" : "1");
  updateNav(currentPath);
  document.querySelector(".barra-recolher")?.focus();
}

async function fixarModulo(chave) {
  try {
    await barraLateral.alternar(chave, barraLateral.atalhos(modulosGerais(), atalhosPadrao()));
  } catch (e) {
    mostrarErro(e, "salvar a barra lateral");
  }
  updateNav(currentPath);
}

function abrirTodosOsModulos() {
  const permitidos = modulosPermitidos();
  abrirPainelModulos({
    modulos: MODULOS, permitidos, atual: currentPath,
    atalhos: () => barraLateral.atalhos(modulosGerais(), atalhosPadrao()),
    aoAbrir: abrirModulo, aoFixar: fixarModulo,
  });
}

/** A tela aberta que não é atalho: sem ela, nada ficaria marcado na barra. */
function abertoAgora(chave) {
  const rotulo = t("Fixar {modulo} na barra lateral", { modulo: MODULOS[chave].rotulo });
  return [
    el("div", { class: "barra-titulo" }, el("span", {}, t("Aberto agora"))),
    el("div", { class: "barra-aberto" }, navButton(chave, chave),
      el("button", { class: "barra-fixar", type: "button", title: t("Fixar na barra lateral"), "aria-label": rotulo,
        onclick: () => fixarModulo(chave), html: icon("star", 17) })),
  ];
}

function updateNav(active) {
  nomearModulos();
  const recolhida = barraRecolhida();
  document.body.classList.toggle("barra-recolhida", recolhida);
  const rail = document.getElementById("rail");
  const rodape = document.getElementById("nexus-nav-admin");
  const bottomnav = document.getElementById("bottomnav");
  const recolher = itemDoMenu({ rotulo: recolhida ? t("Expandir barra") : t("Recolher barra"), icone: "recolher",
    classe: "barra-recolher", acao: alternarBarra });
  if (state.soRh) {
    rail?.replaceChildren(navButton("rh", active));
    rodape?.replaceChildren(recolher);
    bottomnav?.replaceChildren(...modulosPermitidos().map(chave => navButton(chave, active)));
    return;
  }
  const inferior = state.geral ? BOTTOM_GERAL : BOTTOM_INVENTARIO;
  bottomnav?.replaceChildren(
    ...(state.geral ? [] : [itemDoMenu({ rotulo: t("Resumo"), icone: "graficos", ativo: active === "inventario", acao: () => router.go("inventario") })]),
    ...inferior.filter(chave => state.podeModulo(chave)).map(chave => navButton(chave, active)));
  if (!state.geral) {
    rail?.replaceChildren(...menuDoInventario(active), botaoEasterEgg());
    rodape?.replaceChildren(recolher);
    return;
  }
  const permitidos = modulosGerais();
  // A Administração tem lugar fixo no rodapé, fora da lista de atalhos.
  const atalhos = barraLateral.atalhos(permitidos, atalhosPadrao()).filter(chave => chave !== "admin");
  const foraDosAtalhos = active !== "admin" && permitidos.includes(active) && !atalhos.includes(active);
  rail?.replaceChildren(
    ...menuGeral(active, atalhos, { editar: true }),
    ...(foraDosAtalhos ? abertoAgora(active) : []),
    botaoEasterEgg(),
  );
  rodape?.replaceChildren(
    itemDoMenu({ rotulo: t("Todos os módulos"), icone: "modulos", classe: "barra-todos", acao: abrirTodosOsModulos }),
    ...(permitidos.includes("admin") ? [navButton("admin", active)] : []),
    recolher,
  );
}

function atualizarAplicativo() {
  toast(t("Atualizando…"));
  limparCacheFrontend(false);
}

function openDrawer(personalizar = false) {
  const focoAnterior = document.activeElement;
  const painel = el("dialog", {
    class: "nexus-drawer" + (personalizar ? " nexus-drawer-editar" : ""),
    "aria-labelledby": "nexus-drawer-titulo",
  });
  const lista = el("div", { class: "nexus-drawer-lista" });
  const retorno = el("p", { class: "nexus-drawer-retorno", role: "alert", hidden: true });
  const permitidos = modulosGerais();
  const telaAmpla = personalizar ? null : matchMedia("(min-width: 769px)");
  let salvando = false;

  function fechar() { painel.close(); }
  function aoMudarTela(evento) { if (evento.matches) fechar(); }
  telaAmpla?.addEventListener("change", aoMudarTela);
  painel.addEventListener("close", () => {
    telaAmpla?.removeEventListener("change", aoMudarTela);
    painel.remove();
    const origemVisivel = !telaAmpla?.matches && focoAnterior !== document.body
      && focoAnterior?.isConnected && focoAnterior.getClientRects().length;
    const controle = matchMedia("(min-width: 769px)").matches
      ? ".barra-editar"
      : ".nexus-menu-mobile";
    const foco = origemVisivel ? focoAnterior : document.querySelector(controle);
    foco?.focus();
  });
  painel.addEventListener("click", ev => { if (ev.target === painel) fechar(); });

  async function salvar(acao, foco) {
    if (salvando) return;
    salvando = true;
    retorno.hidden = true;
    lista.setAttribute("inert", "");
    try {
      await acao();
      updateNav(currentPath);
    } catch (e) {
      if (painel.open) {
        retorno.textContent = t("Não foi possível salvar.") + " " + t(e.message || "");
        retorno.hidden = false;
      } else mostrarErro(e, "salvar a barra lateral");
    } finally {
      salvando = false;
      lista.removeAttribute("inert");
      if (painel.open) {
        pintarLista();
        if (foco) {
          const controle = lista.querySelector(foco);
          (controle?.disabled ? controle.closest(".drawer-linha").querySelector(".favorito") : controle)?.focus();
        }
      }
    }
  }

  function pintarLista() {
    const ativos = barraLateral.atalhos(permitidos, atalhosPadrao());
    const padrao = [...new Set([...atalhosPadrao(), ...permitidos])]
      // Ao personalizar, a Administração fica fora: ela não sai do rodapé da barra.
      .filter(chave => permitidos.includes(chave) && !(personalizar && chave === "admin"));
    const ordem = barraLateral.ordenarModulos(padrao);
    if (!personalizar) {
      lista.replaceChildren(...(state.soRh ? ordem.map(chave => navButton(chave, currentPath))
        : state.geral ? menuGeral(currentPath, ordem) : menuDoInventario(currentPath)));
      for (const item of lista.querySelectorAll(".nav-item")) {
        item.classList.add("drawer-item");
        item.addEventListener("click", fechar, { capture: true });
      }
      return;
    }
    lista.replaceChildren(...ordem.map((key, indice) => {
      const { rotulo, icone } = MODULOS[key];
      const marcado = ativos.includes(key);
      const seletor = '[data-chave="' + key + '"] ';
      const mover = (deslocamento, iconeSeta, texto) => el("button", {
        class: "nexus-mover", type: "button", disabled: !ordem[indice + deslocamento],
        "data-direcao": iconeSeta, title: texto, "aria-label": texto,
        html: icon(iconeSeta, 16),
        onclick: () => {
          const nova = [...ordem];
          nova.splice(indice + deslocamento, 0, ...nova.splice(indice, 1));
          salvar(() => barraLateral.definirOrdem(nova), seletor + '[data-direcao="' + iconeSeta + '"]');
        },
      });

      return el("div", { class: "drawer-linha", "data-chave": key },
        el("span", { class: "empunhadura", title: t("Segure e arraste para reordenar"), html: icon("grip", 16) }),
        el("button", { class: "favorito" + (marcado ? " marcado" : ""), type: "button",
          "aria-pressed": String(marcado),
          "aria-label": marcado ? t("Remover {modulo} da barra lateral", { modulo: rotulo }) : t("Adicionar {modulo} à barra lateral", { modulo: rotulo }),
          title: marcado ? t("Remover da barra lateral") : t("Adicionar à barra lateral"),
          html: icon("star", 18),
          onclick: () => salvar(() => barraLateral.alternar(key, ativos), seletor + ".favorito"),
        }),
        el("span", { class: "nexus-drawer-modulo" }, el("span", { html: icon(icone, 20) }), rotulo),
        mover(-1, "up", t("Subir {modulo}", { modulo: rotulo })),
        mover(1, "down", t("Descer {modulo}", { modulo: rotulo })),
      );
    }));
  }

  if (personalizar) {
    ordenar.permitirReordenar(lista, ".drawer-linha", ordem => salvar(() => barraLateral.definirOrdem(ordem)), linha => linha.dataset.chave);
  }

  const titulo = personalizar ? t("Personalizar barra lateral") : t("Menu");
  const cabecalho = el("header", { class: "nexus-drawer-topo" },
    el("h2", { id: "nexus-drawer-titulo" }, titulo),
    el("button", { class: "iconbtn", type: "button", title: t("Fechar"), "aria-label": t("Fechar"), onclick: fechar, html: icon("close") }),
  );
  const atualizar = () => { fechar(); atualizarAplicativo(); };
  const acaoRodape = (icone, texto, acao) => el("button", { class: "btn outline", type: "button", onclick: acao },
    el("span", { html: icon(icone, 18) }), texto);

  painel.append(el("div", { class: "nexus-drawer-conteudo" },
    cabecalho,
    personalizar ? el("p", { class: "nexus-drawer-dica" }, t("Marque os atalhos que deseja ver. Arraste os módulos ou use as setas para mudar a ordem.")) : null,
    !personalizar && !state.soRh && state.geral ? acaoRodape("sliders", t("Personalizar barra lateral"), () => { fechar(); openDrawer(true); }) : null,
    retorno,
    lista,
    el("footer", { class: "nexus-drawer-rodape" },
      ...(personalizar
        ? [acaoRodape("refresh", t("Restaurar padrão"), () => salvar(barraLateral.restaurarPadrao))]
        : [
          acaoRodape("download", t("Atualizar aplicativo"), atualizar),
          acaoRodape("logout", t("Sair"), () => { fechar(); logout(); }),
          el("small", {}, t("Versão {versao}", { versao: APP_VERSION })),
        ]),
    ),
  ));
  pintarLista();
  document.body.append(painel);
  painel.showModal();
}

let verificarSessao = () => state.isAuthed;

/**
 * Põe o sistema no nível que a tela pede (geral ou dentro de um inventário) e
 * no inventário certo. Devolve `false` quando a página vai recarregar.
 */
function acertarNivel(path) {
  if (state.soRh) return true;
  const permitidos = state.inventariosPermitidos();
  if (ficaNosDois(path)) {
    if (!state.geral && !permitidos.includes(state.dominio)) state.definirNivel(true);
    return true;
  }
  if (!ehDeInventario(path)) {
    // Saindo de um inventário, as telas gerais já abrem filtradas por ele.
    if (path === "home") state.filtroGeral = null;
    else if (!state.geral && permitidos.length > 1) state.filtroGeral = state.dominio;
    if (!state.geral) state.definirNivel(true);
    return true;
  }
  const [rota, consulta = ""] = location.hash.split("?");
  const params = new URLSearchParams(consulta);
  const pedido = params.get("inventario");
  const possiveis = inventariosDoModulo(path);
  const dominio = [pedido, state.dominio].find(d => possiveis.includes(d)) || possiveis[0];
  if (pedido) {
    params.delete("inventario");
    history.replaceState(null, "", rota + (params.size ? `?${params}` : ""));
  }
  if (!dominio) { router.go("home"); return false; }
  if (state.geral) state.definirNivel(false);
  if (dominio === state.dominio) return true;
  state.setDominio(dominio);
  location.reload();
  return false;
}

function renderRoute(path) {
  if (!verificarSessao()) return;
  if (state.soRh && !MODULOS[path]) {
    location.replace("#/rh");
    return;
  }
  // Endereço da antiga tela de escolha do inventário.
  if (path === "selecao") {
    location.replace("#/home");
    return;
  }
  if (!acertarNivel(path)) return;
  const revisao = ++revisaoTela;
  ctx.limpar();
  ctx.limpar = () => {};
  currentPath = path;
  // A TV cobre tudo e não precisa dos menus. Montá-la é uma tela comum, em `#/tv/montar`.
  if (path === "tv" && location.hash === "#/tv") {
    entrarNaTV();
    ctx.limpar = abrirTV();
    return;
  }

  const modulo = ["home", "inventario", "tv"].includes(path) ? null : path;
  if (modulo && !state.podeModulo(modulo)) {
    toast(t("Seu usuário não tem acesso a este módulo"));
    router.go("home");
    return;
  }

  if (!shellBuilt) buildShell();
  chatIa?.atualizarEscopo();
  atualizarChat({ seVencido: true });
  ctx.setChrome(true);
  updateNav(path === "tv" ? "home" : path);
  contarDesligamentos();
  contarInventarios();
  updateBadge();

  const view = VIEWS[path] || renderHome;
  stopScanner();

  // Se uma tela quebrar, mostra o erro em vez de deixar a página em branco.
  // Já aconteceu: uma exceção na montagem da lista deixava a tela vazia, sem
  // nenhuma pista do que havia ocorrido.
  try {
    const resultado = view(document.getElementById("view"));
    if (resultado instanceof Promise) {
      resultado.catch((e) => {
        if (revisao === revisaoTela) mostrarTelaQuebrada(path, e);
      });
    }
  } catch (e) {
    mostrarTelaQuebrada(path, e);
  }
}

/** Substitui a tela por uma mensagem de erro legível (em vez de tela branca). */
function mostrarTelaQuebrada(path, erro) {
  console.error(`Falha ao montar a tela "${path}":`, erro);
  const alvo = document.getElementById("view");
  if (!alvo) return;
  alvo.innerHTML = "";
  alvo.append(
    el("div", { class: "card" },
      el("h2", { style: "margin:0 0 6px;font-size:17px" }, t("Não foi possível montar esta tela")),
      el("p", { class: "muted", style: "margin:0 0 14px;font-size:13.5px" },
        t("Ocorreu um erro inesperado ao desenhar a página. O restante do sistema continua funcionando.")),
      el("pre", { class: "erro-tecnico" }, String(erro && erro.message ? erro.message : erro)),
      el("div", { class: "row", style: "gap:8px;margin-top:14px" },
        el("button", { class: "btn tonal small", onclick: () => renderRoute(path) }, t("Tentar novamente")),
        el("button", { class: "btn text small", onclick: () => router.go("home") }, t("Voltar ao menu")),
      ),
    ),
  );
}

// ---------------------------------------------------------------------------
// Bootstrap
// ---------------------------------------------------------------------------
let atalhoDeBuscaLigado = false;

/**
 * Segue do login para o sistema na mesma página. Recarregar aqui deixava a
 * tela em branco enquanto todos os arquivos eram buscados de novo.
 * A tela de login fica visível até a próxima estar pronta.
 */
ctx.entrar = async (rota) => {
  rota ||= rotaDepoisDoLogin();
  history.replaceState(null, "", "#/" + rota);
  if (await seguirIdiomaDaConta(state.user)) {
    location.reload();
    return new Promise(() => {}); // a tela de entrada fica visível até recarregar
  }
  return boot();
};

/** Monta a tela de entrada. A promessa termina quando a primeira tela aparece. */
async function boot() {
  state.applyTheme();
  state.applyPaleta();
  state.applyFundo();
  state.applyEstilo();
  state.applyDominio();
  // Ctrl+K fica ligado uma vez, e não a cada tela: o atalho é global.
  //
  // Os módulos vão por parâmetro: a busca os usa para oferecer "Ir para …",
  // e importá-los aqui de dentro do `busca.js` criaria dependência circular.
  if (!atalhoDeBuscaLigado) {
    ligarAtalhoDeBusca(MODULOS);
    atalhoDeBuscaLigado = true;
  }

  // Registro do service worker é feito em registrarServiceWorker() no final.

  if (state.acaoRequerida === "trocar_senha") state.logout();
  if (state.isAuthed && state.acaoRequerida === "cadastrar_mfa") {
    const root = document.getElementById("app");
    const view = el("div", { class: "login-card card elevated", id: "view" });
    root.replaceChildren(el("div", { class: "login-wrap" }, view));
    document.title = t("Configurar verificação em duas etapas — Nexus");
    renderSeguranca(view);
    return;
  }

  if (!state.isAuthed) {
    lembrarDaTV();
    history.replaceState(null, "", "#/login");
    const root = document.getElementById("app");
    root.innerHTML = "";
    root.append(el("div", { class: "login-wrap", id: "login-root" }));
    const expirou = sessionStorage.getItem("nexus.sessaoExpirada");
    sessionStorage.removeItem("nexus.sessaoExpirada");
    renderLogin(document.getElementById("login-root"), expirou ? t("Sua sessão expirou. Entre novamente.") : undefined);
    return;
  }

  window.addEventListener("nexus:sessao-expirada", () => {
    sessionStorage.setItem("nexus.sessaoExpirada", "1");
    lembrarDaTV();
    history.replaceState(null, "", "#/login");
    document.getElementById("app").replaceChildren();
    document.querySelectorAll("dialog[open], .overlay").forEach((item) => item.remove());
    location.reload();
  }, { once: true });
  window.addEventListener("nexus:desligamentos", () => contarDesligamentos(true));
  verificarSessao = monitorarSessao();
  if (!verificarSessao()) return;

  // Injeta as funções de UI no contexto global das views.
  ctx.navigate = (p) => router.go(p);
  ctx.goHome = () => router.go("home");
  ctx.abrirNoInventario = abrirNoInventario;
  ctx.abrirModulo = abrirModulo;
  ctx.modulos = MODULOS;
  ctx.rerender = () => renderRoute(currentRoute());
  ctx.atualizarChat = atualizarChat;
  ctx.setChrome = () => {};
  ctx.setFab = (fab) => {
    if (!fabEl) return;
    if (!fab) { fabEl.classList.add("hidden"); return; }
    fabEl.classList.remove("hidden");
    fabEl.innerHTML = icon(fab.icon, 22) + (fab.label ? `<span>${fab.label}</span>` : "");
    fabEl.onclick = fab.onClick;
  };
  // O título da aba diz em QUAL inventário se está. É o canal que continua
  // visível mesmo com a janela atrás de outra, e o que aparece ao alternar
  // entre abas do navegador.
  ctx.setTitle = (titulo) => {
    if (state.soRh) { document.title = titulo ? `${t(titulo)} — Nexus` : "Nexus"; return; }
    const onde = state.geral ? "Nexus" : state.dominioLabel;
    const nome = titulo ? t(titulo) : onde;
    document.title = `${nome} — ${nome === onde ? "Nexus" : onde}`;
  };

  router.add("selecao", renderRoute);
  for (const rota of ["home", "inventario", "tv", ...Object.keys(MODULOS)]) router.add(rota, renderRoute);
  router.onChange = () => {};

  if (navigator.onLine) replayOfflineQueue();

  // Atualiza permissões a partir do servidor (podem ter mudado).
  await api.get("/auth/me").then(async (me) => {
    if (!state.isAuthed) return;
    state.setUser(me);
    // O idioma pode ter sido trocado em outro computador.
    if (await seguirIdiomaDaConta(me)) location.reload();
    if (state.isAuthed && !state.isAdmin) {
      const acesso = await api.get("/acessos/me");
      if (state.user?.id === me.id) state.definirPlantasAcesso(acesso.plantas);
    }
  }).catch(() => {
    // A API sinaliza a expiração. Falhas temporárias não apagam a sessão local.
  }).finally(() => {
    if (!verificarSessao()) return;
    if (!state.podeInventario(state.dominio)) state.setDominio(state.inventariosPermitidos()[0] || "ti");
    if (["", "#", "#/", "#/login"].includes(location.hash)) history.replaceState(null, "", "#/" + telaDeEntrada());
    router.start();
    if (!state.soRh) mostrarConviteDoTour(); // o tour mostra telas que o RH não tem
  });
}

// ---------------------------------------------------------------------------
// Service worker: garante que o usuário receba sempre a versão mais nova.
// O cache é versionado; quando um SW novo assume, a página recarrega sozinha.
// ---------------------------------------------------------------------------
function registrarServiceWorker() {
  if (!("serviceWorker" in navigator)) return;

  // Havia um service worker controlando a página ANTES deste carregamento?
  // Isso distingue "primeira instalação" de "atualização".
  const jaControlado = Boolean(navigator.serviceWorker.controller);

  navigator.serviceWorker.register("/sw.js").then((reg) => {
    reg.update?.().catch(() => {});
    // Se já existe um SW novo esperando, pede para assumir já.
    if (reg.waiting) reg.waiting.postMessage("skip-waiting");
    reg.addEventListener("updatefound", () => {
      const novo = reg.installing;
      novo?.addEventListener("statechange", () => {
        if (novo.state === "installed" && navigator.serviceWorker.controller) {
          novo.postMessage("skip-waiting");
        }
      });
    });
  }).catch(() => {});

  // Quando o controle muda (SW novo assumiu), recarrega UMA vez.
  //
  // ATENÇÃO: só recarrega se a página JÁ era controlada. Sem esta condição,
  // a PRIMEIRA instalação (clients.claim) dispara `controllerchange`, o reload
  // aborta a instalação do SW, ele reinstala no carregamento seguinte e
  // recarrega de novo — um laço infinito de recarregamento.
  let recarregou = false;
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (!jaControlado || recarregou) return;
    recarregou = true;
    location.reload();
  });
}

/**
 * Limpa service worker + caches + sessão local e recarrega.
 * Serve como "botão de pânico" quando o navegador insiste em uma versão antiga.
 */
async function limparCacheFrontend(limparSessao = true) {
  try {
    if ("serviceWorker" in navigator) {
      const registros = await navigator.serviceWorker.getRegistrations();
      await Promise.all(registros.map((r) => r.unregister()));
    }
  } catch { /* segue */ }
  try {
    if (globalThis.caches) {
      const chaves = await caches.keys();
      await Promise.all(chaves.map((k) => caches.delete(k)));
    }
  } catch { /* segue */ }
  try {
    if (limparSessao) localStorage.clear();
  } catch { /* segue */ }
  // Recarrega sem os parâmetros de reset.
  location.replace("/");
}

/** Suporta `?reset=1` na URL para forçar a limpeza total. */
async function tratarResetPorUrl() {
  const params = new URLSearchParams(location.search);
  if (params.get("reset") !== "1") return false;
  await limparCacheFrontend(true);
  return true;
}

// Se a URL pedir reset (?reset=1), limpa cache/sessão antes de iniciar.
tratarResetPorUrl().then((resetando) => {
  if (resetando) return;
  boot();
  registrarServiceWorker();
  // Avisa se o processo do servidor for mais antigo que este frontend.
  conferirVersaoDoServidor();
});
