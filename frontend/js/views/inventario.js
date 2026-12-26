/**
 * Tela inicial de SELEÇÃO DE INVENTÁRIO e o MENU INICIAL de cada inventário.
 * @module views/inventario
 */
import { state } from "../state.js";
import { api } from "../api.js";
import { ctx } from "../context.js";
import { dialog, el, icon, skeleton } from "../ui.js";
import { renderPainelGestor } from "./painel_gestor.js";
import { cartaoTourNovidades } from "./tour_novidades.js";
import { LOCALE, LOCALE_NUMEROS, t, tServidor } from "../idioma.js";

const TILES = [
  { path: "ativos", modulo: "ativos", rotulo: t("Ativos"), icone: "ativos", desc: t("Cadastro, patrimônio e QR Code") },
  { path: "linhas", modulo: "linhas", rotulo: t("Linhas"), icone: "chip", desc: t("Números, chips e o que ninguém está usando") },
  { path: "produtos", modulo: "produtos", rotulo: t("Consumíveis"), icone: "produtos", desc: t("Toners, cabos, lotes e mínimo") },
  { path: "movimentacoes", modulo: "movimentacoes", rotulo: t("Transferências"), icone: "movimentacoes", desc: t("Entradas, saídas e transferências") },
  { path: "manutencoes", modulo: "manutencoes", rotulo: t("Manutenções"), icone: "manutencoes", desc: t("Ordens, custos e anexos") },
  { path: "scanner", modulo: "scanner", rotulo: t("Leitura"), icone: "scanner", desc: t("Leitor de QR Code e baixa por patrimônio") },
  { path: "seguranca", modulo: "seguranca", rotulo: t("Segurança da conta"), icone: "shield", desc: t("Verificação em duas etapas e códigos de recuperação") },
  { path: "monitor", modulo: "monitor", rotulo: t("Monitor de impressoras"), icone: "printerMonitor", desc: t("Contadores e níveis dos suprimentos") },
  { path: "emprestimos", modulo: "emprestimos", rotulo: t("Empréstimos"), icone: "loan", desc: t("Reserva, retirada com termo, devolução e vistoria") },
  { path: "desligamentos", modulo: "desligamentos", rotulo: t("Desligamentos"), icone: "porta", desc: t("O que recolher de quem está saindo") },
  { path: "rh", modulo: "rh", rotulo: t("Recursos Humanos"), icone: "cadastros", desc: t("Pedir a devolução de quem está saindo") },
  { path: "software", modulo: "software", rotulo: t("Software e licenças"), icone: "software", desc: t("Licenças, conformidade e o que está instalado") },
  { path: "descarte", modulo: "descarte", rotulo: t("Descarte de equipamentos"), icone: "certificado", desc: t("Baixa de ativo com destino, fundamento e selo de conferência") },
  { path: "contratos", modulo: "contratos", rotulo: t("Contratos"), icone: "contract", desc: t("Locação, comodato e compra — custo mensal e vencimento") },
  { path: "financeiro", modulo: "financeiro", rotulo: t("Financeiro"), icone: "wallet", desc: t("Valor do parque, garantias, custo por departamento e por página") },
  { path: "contagens", modulo: "contagens", rotulo: t("Contagens"), icone: "contagens", desc: t("Inventário cíclico: conferência física e divergências") },
  { path: "relatorios", modulo: "relatorios", rotulo: t("Relatórios"), icone: "relatorios", desc: t("Indicadores, gráficos, CSV e PDF") },
  { path: "impressao", modulo: "impressao", rotulo: t("Impressão"), icone: "print", desc: t("Impressora da minha planta e etiqueta padrão") },
  { path: "avisos", modulo: "avisos", rotulo: t("Avisos"), icone: "bell", desc: t("Devoluções, contratos vencendo e pendências") },
  { path: "calendario", modulo: "calendario", rotulo: t("Calendário"), icone: "calendario", desc: t("Agenda de empréstimos, devoluções e contratos") },
  // Quadro de tarefas. Liberado por usuário, como as demais telas.
  { path: "kanban", modulo: "kanban", rotulo: t("Atividades da equipe"), icone: "kanban", desc: t("Tarefas em colunas, com checklist e prazos") },
  { path: "mapa", modulo: "mapa", rotulo: t("Mapa 3D"), icone: "cube3d", desc: t("Encontre equipamentos na planta da unidade") },
  { path: "auditoria", modulo: "auditoria", rotulo: t("Histórico de alterações"), icone: "historico", desc: t("Quem fez, o que mudou e quando") },
  { path: "cadastros", modulo: "cadastros", rotulo: t("Cadastros"), icone: "cadastros", desc: t("Departamentos, locais e fornecedores") },
  // Canal de retorno da implantação — some do menu quando desativado.
  { path: "reporte", modulo: "reporte", rotulo: t("Reporte de Erro"), icone: "reporte", desc: t("Encontrou um problema? Avise a equipe de TI") },
  { path: "admin", modulo: "admin", rotulo: t("Administração"), icone: "settings", desc: t("Usuários, permissões, impressoras e fotos") },
];

const INVENTARIOS = {
  ti: { titulo: t("Computadores"), icone: "ativos", tom: "ti",
    desc: t("Computadores, monitores e outros equipamentos de TI") },
  impressora: { titulo: t("Impressoras"), icone: "print", tom: "imp",
    desc: t("Parque de impressão próprio e locado, toner e contadores") },
  smartphone: { titulo: t("Smartphones"), icone: "celular", tom: "cel",
    desc: t("Celulares e tablets da empresa, linhas e chips") },
};

/**
 * Tela de seleção de inventário, em tela cheia (sem menu nem barra do topo).
 * `recarregar`: veio de dentro do sistema; trocar de inventário recarrega a
 * página, como o seletor do topo, porque tudo é filtrado por inventário.
 */
export function renderSelecao(root, { recarregar = false } = {}) {
  document.title = t("Selecionar inventário — Nexus");
  ctx.setFab(null);

  const permitidos = state.inventariosPermitidos();
  const atual = permitidos.includes(state.dominio) ? state.dominio : permitidos[0];
  const numeros = new Map();

  function abrir(d) {
    const trocou = d !== state.dominio;
    state.setDominio(d);
    if (trocou && recarregar) {
      location.hash = "#/home";
      location.reload();
      return;
    }
    ctx.goHome();
  }

  const cards = permitidos.map((d) => {
    const meta = INVENTARIOS[d] || { titulo: d, icone: "ativos", tom: "ti", desc: "" };
    const linha = el("div", { class: "sel-numeros", "aria-busy": "true" },
      ...[1, 2].map(() => el("div", {}, el("strong", { class: "sel-espera" }, "\u00a0"), el("span", { class: "sel-espera" }, "\u00a0"))));
    numeros.set(d, linha);
    const principal = d === atual;
    const card = el("article", { class: `sel-card${principal ? " atual" : ""}` },
      el("span", { class: `sel-icone ${meta.tom}`, html: icon(meta.icone, 28) }),
      el("h2", {}, meta.titulo),
      el("p", { class: "sel-desc" }, meta.desc),
      linha,
      el("button", { type: "button", class: `btn ${principal ? "filled" : "outline"} sel-abrir`, onclick: () => abrir(d),
        "aria-label": t("Abrir {inventario}", { inventario: meta.titulo }), html: `${t("Abrir")} ${icon("setaDir", 18)}` }));
    card.addEventListener("click", (e) => { if (!e.target.closest("button")) abrir(d); });
    return card;
  });

  const qtd = permitidos.length;
  const sub = qtd > 1
    ? t("Você tem acesso a {n} · dá para trocar a qualquer momento pelo seletor no topo", { n: qtd })
    : t("Este é o inventário liberado para o seu usuário");

  const conteudo = [
    el("h1", { class: "sel-titulo" }, t("Qual inventário você quer abrir?")),
    el("p", { class: "sel-sub" }, sub),
  ];
  if (!cards.length) {
    conteudo.push(el("p", { class: "text-error" }, t("Seu usuário não tem acesso a nenhum inventário. Fale com o administrador.")),
      el("button", { class: "btn outline", type: "button", onclick: () => { state.logout(); location.reload(); },
        html: `${icon("logout", 18)} ${t("Sair")}` }));
  } else {
    conteudo.push(el("div", { class: `sel-cards n${qtd}` }, ...cards));
  }
  root.replaceChildren(el("div", { class: "sel-wrap" }, ...conteudo));

  if (!cards.length) return;
  api.get("/inicio/inventarios").then((dados) => {
    if (!root.isConnected) return;
    for (const inv of dados.inventarios || []) {
      const alvo = numeros.get(inv.dominio);
      if (!alvo) continue;
      alvo.removeAttribute("aria-busy");
      alvo.replaceChildren(...inv.numeros.map((n) => el("div", {},
        el("strong", {}, n.valor == null ? "—" : numero.format(n.valor)),
        el("span", {}, t(n.rotulo)))));
    }
  }).catch(() => {
    for (const alvo of numeros.values()) alvo.replaceChildren();
  });
}

const numero = new Intl.NumberFormat(LOCALE_NUMEROS);
const ATALHOS_PADRAO = ["mapa", "monitor", "produtos", "relatorios", "calendario"];
const MAX_ATALHOS = 8;
const TONS_STATUS = [["uso", t("Em uso")], ["estoque", t("Em estoque")], ["manutencao", t("Em manutenção")], ["outros", t("Outros")]];
const ICONE_ATENCAO = { devolucao: "historico", transferencia: "transferir", garantia: "shield", manutencao: "manutencoes",
  consumivel: "produtos", conferencia: "contagens" };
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

const chaveAtalhos = () => `nexus.inicio.atalhos.${state.user?.id ?? "anon"}.${state.dominio}`;
function lerAtalhos(disponiveis) {
  let lista = ATALHOS_PADRAO;
  try { const salvo = JSON.parse(localStorage.getItem(chaveAtalhos())); if (Array.isArray(salvo)) lista = salvo; } catch { /* padrão */ }
  return lista.map(path => disponiveis.find(tela => tela.path === path)).filter(Boolean);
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
  const subTaxa = delta == null ? t("{uso} de {total} ativos em uso", { uso: numero.format(p.uso), total: numero.format(total) })
    : delta === 0 ? t("estável nos últimos 30 dias")
      : t("{delta} pts nos últimos 30 dias", { delta: (delta > 0 ? "+" : "−") + numero.format(Math.abs(delta)) });
  const vencendo = p.garantias_30;
  return [
    kpi({ rotulo: t("Parque de ativos"), valor: numero.format(total), extra: total ? el("div", {}, barra, legenda) : null,
      sub: total ? null : t("nenhum ativo cadastrado"), acao: () => abrirAtivos(), rotuloLink: t("Ver todos os ativos") }),
    kpi({ rotulo: t("Taxa de uso"), valor: p.taxa_uso == null ? "—" : `${numero.format(Math.round(p.taxa_uso))}%`, sub: subTaxa,
      tom: delta > 0 ? "ini-sobe" : delta < 0 ? "ini-desce" : "", acao: () => abrirAtivos({ status: "em_uso" }), rotuloLink: t("Ver ativos em uso") }),
    kpi({ rotulo: t("Estoque disponível"), valor: numero.format(p.estoque), sub: p.estoque_resumo ? tServidor(p.estoque_resumo) : t("nada em estoque"),
      acao: () => abrirAtivos({ status: "estoque" }), rotuloLink: t("Ver ativos em estoque") }),
    kpi({ rotulo: t("Garantias em 30 dias"), valor: numero.format(vencendo), tom: vencendo ? "aviso" : "",
      sub: vencendo ? t("{garantias_pct}% do parque · planejar renovação", { garantias_pct: p.garantias_pct }) : t("nenhuma vencendo no próximo mês"),
      acao: () => abrirAtivos({ garantia: "30_dias" }), rotuloLink: t("Ver garantias vencendo em 30 dias") }),
  ];
}

function painelAtencao(dados) {
  const itens = dados.atencao || [];
  const linhas = itens.map(i => el("div", { class: `ini-atencao-linha ${i.tom}` },
    el("span", { class: "ini-atencao-ic", html: icon(ICONE_ATENCAO[i.tipo] || "alerta", 19) }),
    el("div", { class: "ini-atencao-txt" }, el("b", {}, tServidor(i.titulo)), i.detalhe ? el("span", {}, tServidor(i.detalhe)) : null),
    el("strong", { class: "ini-atencao-qtd" }, numero.format(i.quantidade)),
    el("button", { type: "button", class: "btn outline ini-atencao-btn",
      onclick: () => (i.filtro ? abrirAtivos(i.filtro) : ctx.navigate(i.destino)) }, tServidor(i.acao))));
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
    el("div", { class: "ini-titulo" }, el("h2", { class: "section-title" }, t("Ativos por departamento")),
      state.podeModulo("relatorios") ? el("button", { type: "button", class: "btn text", onclick: () => ctx.navigate("relatorios") }, t("Relatório completo")) : null),
    deps.length ? el("ul", {}, ...deps.map(d => el("li", {},
      el("span", { class: d.nome === "Sem departamento" ? "muted" : "" }, d.nome === "Sem departamento" ? t("Sem departamento") : d.nome),
      el("span", { class: "inicio-barra", "aria-hidden": "true" }, el("span", { style: `width:${100 * d.quantidade / maximo}%` })),
      el("strong", {}, numero.format(d.quantidade)))))
      : el("p", { class: "muted" }, t("Nenhum ativo por departamento neste inventário.")));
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
      : el("p", { class: "muted" }, t("Nenhuma alteração recente nos ativos.")));
}

function painelAtalhos(disponiveis, aoMudar) {
  const escolhidos = lerAtalhos(disponiveis);
  const tile = (tela) => el("button", { type: "button", class: "ini-atalho", onclick: () => ctx.navigate(tela.path) },
    el("span", { class: "ini-atalho-ic", html: icon(tela.icone === "settings" ? "cadastros" : tela.icone, 21) }), el("span", {}, tela.rotulo));
  const podeAdicionar = escolhidos.length < Math.min(MAX_ATALHOS, disponiveis.length);
  return el("section", { class: "card ini-atalhos" },
    el("div", { class: "ini-titulo" }, el("h2", { class: "section-title" }, t("Seus atalhos")),
      el("button", { type: "button", class: "btn text", onclick: () => personalizarAtalhos(disponiveis, aoMudar) }, t("Personalizar"))),
    el("div", { class: "ini-atalhos-grade" }, ...escolhidos.map(tile),
      podeAdicionar ? el("button", { type: "button", class: "ini-atalho ini-atalho-novo", onclick: () => personalizarAtalhos(disponiveis, aoMudar) },
        el("span", { class: "ini-atalho-ic", html: icon("plus", 20) }), el("span", {}, t("Adicionar"))) : null));
}

function personalizarAtalhos(disponiveis, aoMudar) {
  const atuais = new Set(lerAtalhos(disponiveis).map(tela => tela.path));
  const aviso = el("p", { class: "muted", style: "margin:0 0 10px" }, t("Escolha até {MAX_ATALHOS} telas para abrir com um clique.", { MAX_ATALHOS }));
  const caixas = disponiveis.map(tela => el("label", { class: "ini-opcao" },
    el("input", { type: "checkbox", value: tela.path, checked: atuais.has(tela.path) || null }),
    el("span", { html: icon(tela.icone === "settings" ? "cadastros" : tela.icone, 18) }), tela.rotulo));
  const corpo = el("div", {}, aviso, el("div", { class: "ini-opcoes" }, ...caixas));
  corpo.addEventListener("change", () => {
    const marcadas = caixas.filter(c => c.querySelector("input").checked).length;
    for (const c of caixas) { const i = c.querySelector("input"); i.disabled = !i.checked && marcadas >= MAX_ATALHOS; }
  });
  corpo.dispatchEvent(new Event("change"));
  dialog({ title: t("Personalizar atalhos"), body: corpo, actions: [
    { label: t("Restaurar padrão"), onClick: (close) => { localStorage.removeItem(chaveAtalhos()); close(); aoMudar(); } },
    { label: t("Cancelar") },
    { label: t("Salvar"), variant: "filled", onClick: (close) => {
      // Mantém a ordem atual e põe as novas no fim.
      const marcadas = caixas.map(c => c.querySelector("input")).filter(i => i.checked).map(i => i.value);
      const ordem = [...[...atuais].filter(p => marcadas.includes(p)), ...marcadas.filter(p => !atuais.has(p))];
      localStorage.setItem(chaveAtalhos(), JSON.stringify(ordem));
      close(); aoMudar();
    } },
  ] });
}

async function carregarResumo(root, disponiveis) {
  let dados;
  try {
    dados = await api.get("/inicio", { dominio: state.dominio });
  } catch (e) {
    if (!root.isConnected) return;
    root.replaceChildren(el("p", { class: "muted", role: "status" }, t("Os indicadores estão indisponíveis. Os módulos continuam acessíveis abaixo.")));
    return;
  }
  if (!root.isConnected) return;
  const sub = document.querySelector(".ini-sub");
  if (sub) sub.textContent = `${state.dominioLabel} · ${dados.planta || t("todas as plantas")} · ${t("atualizado {quando}", { quando: haQuanto(dados.gerado_em) })}`;

  const grade = el("div", { class: "ini-grade" },
    painelAtencao(dados),
    dados.parque ? painelDepartamentos(dados.departamentos || []) : null,
    dados.parque ? painelAtividade(dados) : null);
  // O painel de atalhos se redesenha sozinho ao personalizar.
  const trocar = () => grade.querySelector(".ini-atalhos").replaceWith(painelAtalhos(disponiveis, trocar));
  grade.append(painelAtalhos(disponiveis, trocar));
  root.replaceChildren(dados.parque ? el("div", { class: "ini-kpis" }, ...cartoesParque(dados.parque)) : "", grade);
}

/** Visão geral do inventário e acesso a todos os módulos disponíveis. */
const abasInicio = new Map();

export function renderHome(root) {
  if (!state.podeModulo("painel_gestor")) {
    renderVisaoGeral(root);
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
    if (chave === "geral") renderVisaoGeral(painel);
    else {
      document.title = t("Painel do gestor — Nexus");
      ctx.setFab(null);
      ctx.setChrome(true);
      void renderPainelGestor(painel);
    }
  }
}

function renderVisaoGeral(root) {
  document.title = t("{dominioLabel} — Início", { dominioLabel: state.dominioLabel });
  ctx.setFab(null);
  ctx.setChrome(true);

  const deCelular = state.dominio === "smartphone";
  const disponiveis = TILES.filter((tela) => state.podeModulo(tela.modulo))
    .map((tela) => (deCelular && tela.modulo === "ativos" ? { ...tela, rotulo: t("Smartphones"), icone: "celular", desc: t("Cadastro, IMEI e com quem está") } : tela));
  const resumo = el("div", { class: "ini-resumo" }, skeleton(3));
  const podeCadastrar = state.podeEditar("ativos");

  const tiles = disponiveis.map((tela) => el("button", { class: "home-tile", type: "button", onclick: () => ctx.navigate(tela.path) },
    el("div", { class: "tile-icon", html: icon(tela.icone === "settings" ? "cadastros" : tela.icone, 26) }),
    el("h3", {}, tela.rotulo),
    el("p", {}, tela.desc)));

  root.replaceChildren(
    el("div", { class: "ini-cabecalho" },
      el("div", {}, el("h1", { class: "page-title" }, saudacao()),
        el("p", { class: "page-sub ini-sub" }, t("{dominioLabel} · carregando…", { dominioLabel: state.dominioLabel }))),
      el("div", { class: "ini-acoes" },
        state.podeModulo("scanner") ? el("button", { type: "button", class: "btn outline", onclick: () => ctx.navigate("scanner"),
          html: icon("qr", 18) + " " + t("Ler QR code") }) : null,
        podeCadastrar ? el("button", { type: "button", class: "btn filled", html: icon("add", 18) + " " + (deCelular ? t("Novo smartphone") : t("Novo ativo")),
          onclick: async () => {
            if (deCelular) { location.hash = "#/ativos?cadastro=1"; return; }
            const { abrirNovoAtivo } = await import("./ativos.js"); abrirNovoAtivo(null, () => ctx.rerender()); } }) : null)),
    resumo,
    cartaoTourNovidades(),
    el("details", { class: "ini-modulos" },
      el("summary", {}, el("span", { class: "section-title" }, t("Todos os módulos")), el("span", { class: "muted" }, t("{n} disponíveis", { n: tiles.length }))),
      el("div", { class: "home-grid" }, ...tiles)),
  );
  carregarResumo(resumo, disponiveis);
}
