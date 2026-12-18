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

const TILES = [
  { path: "ativos", modulo: "ativos", rotulo: "Ativos", icone: "ativos", desc: "Cadastro, patrimônio e QR Code" },
  { path: "produtos", modulo: "produtos", rotulo: "Consumíveis", icone: "produtos", desc: "Toners, cabos, lotes e mínimo" },
  { path: "movimentacoes", modulo: "movimentacoes", rotulo: "Transferências", icone: "movimentacoes", desc: "Entradas, saídas e transferências" },
  { path: "manutencoes", modulo: "manutencoes", rotulo: "Manutenções", icone: "manutencoes", desc: "Ordens, custos e anexos" },
  { path: "scanner", modulo: "scanner", rotulo: "Leitura", icone: "scanner", desc: "Leitor de QR Code e baixa por patrimônio" },
  { path: "seguranca", modulo: "seguranca", rotulo: "Segurança da conta", icone: "shield", desc: "Verificação em duas etapas e códigos de recuperação" },
  { path: "monitor", modulo: "monitor", rotulo: "Monitor de impressoras", icone: "printerMonitor", desc: "Contadores e níveis dos suprimentos" },
  { path: "emprestimos", modulo: "emprestimos", rotulo: "Empréstimos", icone: "loan", desc: "Reserva, retirada com termo, devolução e vistoria" },
  { path: "software", modulo: "software", rotulo: "Software e licenças", icone: "software", desc: "Licenças, conformidade e o que está instalado" },
  { path: "descarte", modulo: "descarte", rotulo: "Certificado de descarte", icone: "certificado", desc: "Baixa de ativo com destino, fundamento e selo de conferência" },
  { path: "contratos", modulo: "contratos", rotulo: "Contratos", icone: "contract", desc: "Locação, comodato e compra — custo mensal e vencimento" },
  { path: "financeiro", modulo: "financeiro", rotulo: "Financeiro", icone: "wallet", desc: "Valor do parque, garantias, custo por departamento e por página" },
  { path: "contagens", modulo: "contagens", rotulo: "Contagens", icone: "contagens", desc: "Inventário cíclico: conferência física e divergências" },
  { path: "relatorios", modulo: "relatorios", rotulo: "Relatórios", icone: "relatorios", desc: "Indicadores, gráficos, CSV e PDF" },
  { path: "impressao", modulo: "impressao", rotulo: "Impressão", icone: "print", desc: "Impressora da minha planta e etiqueta padrão" },
  { path: "avisos", modulo: "avisos", rotulo: "Avisos", icone: "bell", desc: "Devoluções, contratos vencendo e pendências" },
  { path: "calendario", modulo: "calendario", rotulo: "Calendário", icone: "calendario", desc: "Agenda de empréstimos, devoluções e contratos" },
  // Quadro de tarefas. Liberado por usuário, como as demais telas.
  { path: "kanban", modulo: "kanban", rotulo: "Kanban", icone: "kanban", desc: "Tarefas em colunas, com checklist e prazos" },
  { path: "mapa", modulo: "mapa", rotulo: "Mapa 3D", icone: "cube3d", desc: "Encontre equipamentos na planta da unidade" },
  { path: "cadastros", modulo: "cadastros", rotulo: "Cadastros", icone: "cadastros", desc: "Departamentos, locais e fornecedores" },
  // Canal de retorno da implantação — some do menu quando desativado.
  { path: "reporte", modulo: "reporte", rotulo: "Reporte de Erro", icone: "reporte", desc: "Encontrou um problema? Avise a equipe de TI" },
  { path: "admin", modulo: "admin", rotulo: "Administração", icone: "settings", desc: "Usuários, permissões, impressoras e fotos" },
];

const INVENTARIOS = {
  ti: { titulo: "Inventário de TI", icone: "ativos", tom: "ti",
    desc: "Computadores, celulares, monitores e periféricos" },
  impressora: { titulo: "Impressoras", icone: "print", tom: "imp",
    desc: "Parque de impressão próprio e locado, toner e contadores" },
};
const POR_EXTENSO = ["nenhum", "um", "dois", "três", "quatro"];
const chaveFixo = () => `nexus.inventarioFixo.${state.user?.id ?? "anon"}`;

/** O inventário que abre direto depois do login, se a pessoa escolheu um. */
export function inventarioFixo() {
  const d = localStorage.getItem(chaveFixo());
  return d && state.podeInventario(d) ? d : null;
}

/** Tela de seleção de inventário (após o login e pelo "Trocar inventário"). */
export function renderSelecao(root) {
  document.title = "Selecionar inventário — Nexus";
  ctx.setFab(null);

  const permitidos = state.inventariosPermitidos();
  const atual = permitidos.includes(state.dominio) ? state.dominio : permitidos[0];
  const numeros = new Map();

  function abrir(d) {
    const trocou = d !== state.dominio;
    state.setDominio(d);
    // Dentro do sistema, trocar de inventário recarrega (como o seletor do
    // topo): tudo, do menu aos contadores, é filtrado por inventário.
    if (trocou && document.getElementById("view")) {
      location.hash = "#/home";
      location.reload();
      return;
    }
    ctx.goHome();
  }

  const cards = permitidos.map((d) => {
    const meta = INVENTARIOS[d] || { titulo: d, icone: "ativos", tom: "ti", desc: "" };
    const linha = el("div", { class: "sel-numeros" }, skeleton(1));
    numeros.set(d, linha);
    const principal = d === atual;
    const card = el("article", { class: `sel-card${principal ? " atual" : ""}` },
      el("span", { class: `sel-icone ${meta.tom}`, html: icon(meta.icone, 28) }),
      el("h2", {}, meta.titulo),
      el("p", { class: "sel-desc" }, meta.desc),
      linha,
      el("button", { type: "button", class: `btn ${principal ? "filled" : "outline"} sel-abrir`, onclick: () => abrir(d),
        "aria-label": `Abrir ${meta.titulo}`, html: `Abrir ${icon("setaDir", 18)}` }));
    card.addEventListener("click", (e) => { if (!e.target.closest("button")) abrir(d); });
    return card;
  });

  const qtd = permitidos.length;
  const sub = qtd > 1
    ? `Você tem acesso a ${POR_EXTENSO[qtd] || qtd} · dá para trocar a qualquer momento pelo seletor no topo`
    : "Este é o inventário liberado para o seu usuário";

  const conteudo = [
    el("h1", { class: "sel-titulo" }, "Qual inventário você quer abrir?"),
    el("p", { class: "sel-sub" }, sub),
  ];
  if (!cards.length) {
    conteudo.push(el("p", { class: "text-error" }, "Seu usuário não tem acesso a nenhum inventário. Fale com o administrador."),
      el("button", { class: "btn outline", type: "button", onclick: () => { state.logout(); location.reload(); },
        html: icon("logout", 18) + " Sair" }));
  } else {
    conteudo.push(el("div", { class: `sel-cards n${qtd}` }, ...cards));
    if (qtd > 1) {
      const caixa = el("input", { type: "checkbox", id: "sel-fixo" });
      const rotulo = el("b", {});
      const desenhar = () => {
        const fixo = inventarioFixo();
        caixa.checked = fixo === atual;
        rotulo.textContent = `Abrir sempre o ${INVENTARIOS[atual]?.titulo || atual}`;
      };
      caixa.addEventListener("change", () => {
        if (caixa.checked) localStorage.setItem(chaveFixo(), atual);
        else localStorage.removeItem(chaveFixo());
      });
      desenhar();
      conteudo.push(el("label", { class: "sel-fixo", for: "sel-fixo" },
        el("span", { class: "sel-fixo-ic", html: icon("pin", 20) }),
        el("span", { class: "sel-fixo-txt" }, rotulo, el("span", {}, "pula esta tela nos próximos acessos")),
        caixa));
    }
  }
  root.replaceChildren(el("div", { class: "sel-wrap" }, ...conteudo));

  if (!cards.length) return;
  api.get("/inicio/inventarios").then((dados) => {
    if (!root.isConnected) return;
    for (const inv of dados.inventarios || []) {
      const alvo = numeros.get(inv.dominio);
      if (!alvo) continue;
      alvo.replaceChildren(...inv.numeros.map((n) => el("div", {},
        el("strong", {}, n.valor == null ? "—" : numero.format(n.valor)),
        el("span", {}, n.rotulo))));
    }
  }).catch(() => {
    for (const alvo of numeros.values()) alvo.replaceChildren();
  });
}

const numero = new Intl.NumberFormat("pt-BR");
const ATALHOS_PADRAO = ["mapa", "monitor", "produtos", "relatorios", "calendario"];
const MAX_ATALHOS = 8;
const TONS_STATUS = [["uso", "Em uso"], ["estoque", "Em estoque"], ["manutencao", "Em manutenção"], ["outros", "Outros"]];
const ICONE_ATENCAO = { devolucao: "historico", transferencia: "transferir", garantia: "shield", manutencao: "manutencoes",
  consumivel: "produtos", conferencia: "contagens" };
const ICONE_ATIVIDADE = { create: "add", status: "refresh", atribuir: "user", emprestimo: "loan", devolucao: "loan",
  transferir: "transferir", anexo: "arquivo", corrigir_local: "mapPin", certificado_descarte: "certificado" };

function saudacao() {
  const h = new Date().getHours();
  const periodo = h < 5 ? "Boa noite" : h < 12 ? "Bom dia" : h < 18 ? "Boa tarde" : "Boa noite";
  const primeiro = (state.user?.nome || "").trim().split(/\s+/)[0];
  return primeiro ? `${periodo}, ${primeiro}` : periodo;
}

function haQuanto(iso) {
  if (!iso) return "";
  const min = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));
  if (min < 1) return "agora";
  if (min < 60) return `há ${min} min`;
  const h = Math.round(min / 60);
  if (h < 24) return `há ${h} h`;
  const d = Math.round(h / 24);
  return d === 1 ? "ontem" : `há ${d} dias`;
}

const chaveAtalhos = () => `nexus.inicio.atalhos.${state.user?.id ?? "anon"}.${state.dominio}`;
function lerAtalhos(disponiveis) {
  let lista = ATALHOS_PADRAO;
  try { const salvo = JSON.parse(localStorage.getItem(chaveAtalhos())); if (Array.isArray(salvo)) lista = salvo; } catch { /* padrão */ }
  return lista.map(path => disponiveis.find(t => t.path === path)).filter(Boolean);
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
    el("div", { class: "ini-kpi-topo" }, el("span", {}, rotulo), acao ? linkCartao(rotuloLink || `Abrir ${rotulo.toLowerCase()}`, acao) : null),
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
  const subTaxa = delta == null ? `${numero.format(p.uso)} de ${numero.format(total)} ativos em uso`
    : delta === 0 ? "estável nos últimos 30 dias"
      : `${delta > 0 ? "+" : "−"}${numero.format(Math.abs(delta))} pts nos últimos 30 dias`;
  const vencendo = p.garantias_30;
  return [
    kpi({ rotulo: "Parque de ativos", valor: numero.format(total), extra: total ? el("div", {}, barra, legenda) : null,
      sub: total ? null : "nenhum ativo cadastrado", acao: () => abrirAtivos(), rotuloLink: "Ver todos os ativos" }),
    kpi({ rotulo: "Taxa de uso", valor: p.taxa_uso == null ? "—" : `${numero.format(Math.round(p.taxa_uso))}%`, sub: subTaxa,
      tom: delta > 0 ? "ini-sobe" : delta < 0 ? "ini-desce" : "", acao: () => abrirAtivos({ status: "em_uso" }), rotuloLink: "Ver ativos em uso" }),
    kpi({ rotulo: "Estoque disponível", valor: numero.format(p.estoque), sub: p.estoque_resumo || "nada em estoque",
      acao: () => abrirAtivos({ status: "estoque" }), rotuloLink: "Ver ativos em estoque" }),
    kpi({ rotulo: "Garantias em 30 dias", valor: numero.format(vencendo), tom: vencendo ? "aviso" : "",
      sub: vencendo ? `${p.garantias_pct}% do parque · planejar renovação` : "nenhuma vencendo no próximo mês",
      acao: () => abrirAtivos({ garantia: "30_dias" }), rotuloLink: "Ver garantias vencendo em 30 dias" }),
  ];
}

function painelAtencao(dados) {
  const itens = dados.atencao || [];
  const linhas = itens.map(i => el("div", { class: `ini-atencao-linha ${i.tom}` },
    el("span", { class: "ini-atencao-ic", html: icon(ICONE_ATENCAO[i.tipo] || "alerta", 19) }),
    el("div", { class: "ini-atencao-txt" }, el("b", {}, i.titulo), i.detalhe ? el("span", {}, i.detalhe) : null),
    el("strong", { class: "ini-atencao-qtd" }, numero.format(i.quantidade)),
    el("button", { type: "button", class: "btn outline ini-atencao-btn",
      onclick: () => (i.filtro ? abrirAtivos(i.filtro) : ctx.navigate(i.destino)) }, i.acao)));
  const ok = dados.em_ordem || [];
  const rodape = ok.length ? el("p", { class: "ini-atencao-ok" }, el("span", { html: icon("check", 16) }),
    ok.join(" · ").replace(/^./, c => c.toUpperCase())) : null;
  return el("section", { class: "card ini-atencao" },
    el("div", { class: "ini-titulo" }, el("h2", { class: "section-title" }, "Precisa da sua atenção"),
      state.podeModulo("avisos") ? el("button", { type: "button", class: "btn text", onclick: () => ctx.navigate("avisos") }, "Ver todas") : null),
    linhas.length ? el("div", { class: "ini-atencao-lista" }, ...linhas)
      : el("p", { class: "ini-vazio" }, el("span", { html: icon("check", 20) }), "Tudo em dia. Nada pede ação agora."),
    linhas.length ? rodape : null);
}

function painelDepartamentos(deps) {
  const maximo = Math.max(1, ...deps.map(d => d.quantidade));
  return el("section", { class: "card ini-deps" },
    el("div", { class: "ini-titulo" }, el("h2", { class: "section-title" }, "Ativos por departamento"),
      state.podeModulo("relatorios") ? el("button", { type: "button", class: "btn text", onclick: () => ctx.navigate("relatorios") }, "Relatório completo") : null),
    deps.length ? el("ul", {}, ...deps.map(d => el("li", {},
      el("span", { class: d.nome === "Sem departamento" ? "muted" : "" }, d.nome),
      el("span", { class: "inicio-barra", "aria-hidden": "true" }, el("span", { style: `width:${100 * d.quantidade / maximo}%` })),
      el("strong", {}, numero.format(d.quantidade)))))
      : el("p", { class: "muted" }, "Nenhum ativo por departamento neste inventário."));
}

function painelAtividade(dados) {
  const lista = dados.atividade || [];
  return el("section", { class: "card ini-atividade" },
    el("div", { class: "ini-titulo" }, el("h2", { class: "section-title" }, "Atividade recente"),
      dados.pode_auditoria ? el("button", { type: "button", class: "btn text", onclick: () => { location.hash = "#/admin?aba=auditoria"; } }, "Auditoria") : null),
    lista.length ? el("ul", {}, ...lista.map(a => el("li", {},
      el("button", { type: "button", class: "ini-atividade-item", onclick: () => { location.hash = `#/ativos?id=${a.ativo_id}`; } },
        el("span", { class: "ini-atividade-ic", html: icon(ICONE_ATIVIDADE[a.acao] || "edit", 17) }),
        el("span", { class: "ini-atividade-txt" }, el("span", {}, el("b", {}, a.quem), ` ${a.frase}`),
          a.detalhe ? el("small", {}, a.detalhe) : null),
        el("time", { datetime: a.quando, title: a.quando ? new Date(a.quando).toLocaleString("pt-BR") : "" }, haQuanto(a.quando))))))
      : el("p", { class: "muted" }, "Nenhuma alteração recente nos ativos."));
}

function painelAtalhos(disponiveis, aoMudar) {
  const escolhidos = lerAtalhos(disponiveis);
  const tile = (t) => el("button", { type: "button", class: "ini-atalho", onclick: () => ctx.navigate(t.path) },
    el("span", { class: "ini-atalho-ic", html: icon(t.icone === "settings" ? "cadastros" : t.icone, 21) }), el("span", {}, t.rotulo));
  const podeAdicionar = escolhidos.length < Math.min(MAX_ATALHOS, disponiveis.length);
  return el("section", { class: "card ini-atalhos" },
    el("div", { class: "ini-titulo" }, el("h2", { class: "section-title" }, "Seus atalhos"),
      el("button", { type: "button", class: "btn text", onclick: () => personalizarAtalhos(disponiveis, aoMudar) }, "Personalizar")),
    el("div", { class: "ini-atalhos-grade" }, ...escolhidos.map(tile),
      podeAdicionar ? el("button", { type: "button", class: "ini-atalho ini-atalho-novo", onclick: () => personalizarAtalhos(disponiveis, aoMudar) },
        el("span", { class: "ini-atalho-ic", html: icon("plus", 20) }), el("span", {}, "Adicionar")) : null));
}

function personalizarAtalhos(disponiveis, aoMudar) {
  const atuais = new Set(lerAtalhos(disponiveis).map(t => t.path));
  const aviso = el("p", { class: "muted", style: "margin:0 0 10px" }, `Escolha até ${MAX_ATALHOS} telas para abrir com um clique.`);
  const caixas = disponiveis.map(t => el("label", { class: "ini-opcao" },
    el("input", { type: "checkbox", value: t.path, checked: atuais.has(t.path) || null }),
    el("span", { html: icon(t.icone === "settings" ? "cadastros" : t.icone, 18) }), t.rotulo));
  const corpo = el("div", {}, aviso, el("div", { class: "ini-opcoes" }, ...caixas));
  corpo.addEventListener("change", () => {
    const marcadas = caixas.filter(c => c.querySelector("input").checked).length;
    for (const c of caixas) { const i = c.querySelector("input"); i.disabled = !i.checked && marcadas >= MAX_ATALHOS; }
  });
  corpo.dispatchEvent(new Event("change"));
  dialog({ title: "Personalizar atalhos", body: corpo, actions: [
    { label: "Restaurar padrão", onClick: (close) => { localStorage.removeItem(chaveAtalhos()); close(); aoMudar(); } },
    { label: "Cancelar" },
    { label: "Salvar", variant: "filled", onClick: (close) => {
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
    root.replaceChildren(el("p", { class: "muted", role: "status" }, "Os indicadores estão indisponíveis. Os módulos continuam acessíveis abaixo."));
    return;
  }
  if (!root.isConnected) return;
  const sub = document.querySelector(".ini-sub");
  if (sub) sub.textContent = `${state.dominioLabel} · ${dados.planta || "todas as plantas"} · atualizado ${haQuanto(dados.gerado_em)}`;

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
  const navegacao = el("div", { class: "ini-segmento", role: "group", "aria-label": "Visão da página inicial" });
  const corpo = el("div");
  root.replaceChildren(navegacao, corpo);
  const botoes = [["geral", "Visão geral"], ["gestao", "Gestão"]].map(([chave, rotulo]) =>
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
      document.title = "Painel do gestor — Nexus";
      ctx.setFab(null);
      ctx.setChrome(true);
      void renderPainelGestor(painel);
    }
  }
}

function renderVisaoGeral(root) {
  document.title = `${state.dominioLabel} — Início`;
  ctx.setFab(null);
  ctx.setChrome(true);

  const disponiveis = TILES.filter((t) => state.podeModulo(t.modulo));
  const resumo = el("div", { class: "ini-resumo" }, skeleton(3));
  const podeCadastrar = state.podeModulo("ativos") && state.canWrite;

  const tiles = disponiveis.map((t) => el("button", { class: "home-tile", type: "button", onclick: () => ctx.navigate(t.path) },
    el("div", { class: "tile-icon", html: icon(t.icone === "settings" ? "cadastros" : t.icone, 26) }),
    el("h3", {}, t.rotulo),
    el("p", {}, t.desc)));

  root.replaceChildren(
    el("div", { class: "ini-cabecalho" },
      el("div", {}, el("h1", { class: "page-title" }, saudacao()),
        el("p", { class: "page-sub ini-sub" }, `${state.dominioLabel} · carregando…`)),
      el("div", { class: "ini-acoes" },
        state.podeModulo("scanner") ? el("button", { type: "button", class: "btn outline", onclick: () => ctx.navigate("scanner"),
          html: icon("qr", 18) + " Ler QR code" }) : null,
        podeCadastrar ? el("button", { type: "button", class: "btn filled", html: icon("add", 18) + " Novo ativo",
          onclick: async () => { const { abrirNovoAtivo } = await import("./ativos.js"); abrirNovoAtivo(null, () => ctx.rerender()); } }) : null)),
    resumo,
    cartaoTourNovidades(),
    el("details", { class: "ini-modulos" },
      el("summary", {}, el("span", { class: "section-title" }, "Todos os módulos"), el("span", { class: "muted" }, `${tiles.length} disponíveis`)),
      el("div", { class: "home-grid" }, ...tiles)),
  );
  carregarResumo(resumo, disponiveis);
}
