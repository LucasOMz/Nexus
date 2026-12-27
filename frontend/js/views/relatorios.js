/**
 * Relatórios: catálogo (cada relatório com gráficos, destaques e tabela),
 * relatórios salvos e agendados, gráficos de visão geral e exportações em lista.
 * @module views/relatorios
 */
import { api } from "../api.js";
import { ICONE_INVENTARIO, state } from "../state.js";
import { ctx } from "../context.js";
import { filtroInventario } from "../filtro_inventario.js";
import { STATUS_LABEL, el, icon, toast, dialog, confirmSheet, skeleton, fmtMoney, fmtMoneyCurto, statusBadge, mostrarErro, emptyState } from "../ui.js";
import { agendaVisivel, download, fmtNumero, irPara, janelaEnviar, menu, nomeDeArquivo } from "./relatorios_comum.js";
import { nomeParaGravar, nomeVisivel, semCadastro, traduzirCatalogo, traduzirPronto } from "./relatorios_idioma.js";
import { renderInicio } from "./relatorios_inicio.js";
import { renderMontador } from "./relatorios_montador.js";
import { donut, barsH, barsV, linhaMensal } from "../charts.js";
import { LOCALE, LOCALE_NUMEROS, plural, t, tServidor } from "../idioma.js";

/**
 * Filtros dos gráficos.
 *
 * ## O que eles filtram
 *
 * Tudo. O backend calcula as condições **uma vez** e as espalha em todos os
 * blocos (`_condicoes` em `app/routers/graficos.py`) — então o filtro vale do
 * primeiro ao último gráfico.
 *
 * Isso é o que impede o pior caso: alguns gráficos filtrados e outros não, em
 * que os números **parecem** filtrados e não são.
 *
 * `inicio`/`fim` são sobre a DATA DE AQUISIÇÃO: respondem "quanto entrou
 * neste período".
 */
const filtrosGraficos = {
  inicio: "",
  fim: "",
  planta_id: "",
  forma_aquisicao: "",
  contrato_id: "",
};

/** Os filtros que estão ativos, no formato da query. */
function filtrosAtivos() {
  const q = {};
  for (const [k, v] of Object.entries(filtrosGraficos)) {
    if (k === "planta_id" && (!state.acessaTodasPlantas || state.plantaAtiva)) continue;
    if (v) q[k] = v;
  }
  return q;
}


// ---------------------------------------------------------------------------
// Parque: comprado x locado
// ---------------------------------------------------------------------------
/**
 * Bloco do parque por forma de aquisição.
 *
 * Depois da locação, "valor do parque" deixou de ser um número só. Somar
 * patrimônio com mensalidade daria um valor sem significado — por isso os
 * dois aparecem **separados**, e nunca somados.
 */
function blocoParque(p) {
  if (!p) return el("div");

  // Duas formatações, de propósito.
  //
  // O mensal de um contrato é da ordem de milhares: os centavos são ruído.
  // Já o custo POR EQUIPAMENTO fica na casa das dezenas — ali "R$ 20" em vez
  // de "R$ 19,89" esconde justamente a diferença que se quer comparar entre
  // contratos.
  const reaisGrande = (v) => Number(v || 0).toLocaleString(LOCALE_NUMEROS, {
    style: "currency", currency: "BRL", maximumFractionDigits: 0,
  });
  const reaisExato = (v) => Number(v || 0).toLocaleString(LOCALE_NUMEROS, {
    style: "currency", currency: "BRL", minimumFractionDigits: 2,
  });
  const inteiro = (v) => Number(v || 0).toLocaleString(LOCALE_NUMEROS);

  const semLocacao = !p.locados;
  const semCompra = !p.comprados;

  const cartoes = [
    el("div", { class: "chart-card" },
      el("h3", {}, t("Composição do parque")),
      el("p", { class: "chart-sub" }, t("Quanto é nosso e quanto é alugado")),
      el("div", { html: donut(doSistema(p.composicao)) }),
    ),
    el("div", { class: "chart-card" },
      el("h3", {}, t("Financeiro")),
      el("p", { class: "chart-sub" }, t("As duas naturezas, separadas")),
      el("div", { class: "parque-numeros" },
        el("div", {},
          el("div", { class: "dica" }, t("Patrimônio (comprado)")),
          el("b", {}, reaisGrande(p.valor_patrimonial)),
          el("div", { class: "muted", style: "font-size:12px" },
            semCompra ? t("Nenhum equipamento comprado") : plural(p.comprados, "{n} ativo", "{n} ativos"))),
        el("div", {},
          el("div", { class: "dica" }, t("Custo mensal (locado)")),
          el("b", {}, reaisGrande(p.custo_mensal)),
          el("div", { class: "muted", style: "font-size:12px" },
            semLocacao ? t("Nenhum contrato ativo") : plural(p.locados, "{n} ativo", "{n} ativos"))),
        el("div", {},
          el("div", { class: "dica" }, t("Locação — próximos 12 meses")),
          el("b", {}, reaisGrande(p.custo_12_meses))),
      ),
      // A frase que evita a leitura errada: sem ela, alguém soma os dois e
      // conclui que o parque vale patrimônio + mensalidade.
      el("p", { class: "muted", style: "font-size:12px;margin:12px 0 0" },
        t("Equipamento locado não é patrimônio da empresa: ele não entra no valor patrimonial nem deprecia. O custo dele é a mensalidade.")),
    ),
  ];

  // O ranking só faz sentido se houver locação.
  if (!semLocacao && (p.top_contratos || []).length) {
    const linhas = p.top_contratos.map((c) => el("tr", {},
      // `num` alinha à direita e usa números tabulares: sem isso, as colunas
      // de valor ficam com os dígitos desencontrados, e comparar duas linhas
      // exige ler cada número inteiro.
      el("td", { class: "col-nome" }, c.contrato),
      el("td", { class: "num" }, inteiro(c.ativos)),
      el("td", { class: "num" }, reaisGrande(c.mensal)),
      el("td", { class: "num destaque" }, reaisExato(c.por_ativo)),
    ));
    cartoes.push(el("div", { class: "chart-card", style: "grid-column:1/-1" },
      el("h3", {}, t("Maiores contratos de locação")),
      el("p", { class: "chart-sub" },
        t("Onde a renovação vale negociação. O custo por equipamento usa só este inventário.")),
      el("div", { class: "table-wrap" },
        el("table", { class: "tabela-numeros" },
          el("thead", {}, el("tr", {},
            el("th", {}, t("Contrato")),
            el("th", { class: "num" }, t("Ativos")),
            el("th", { class: "num" }, t("Mensal")),
            el("th", { class: "num" }, t("Por equipamento")))),
          el("tbody", {}, ...linhas))),
    ));
  }

  return el("div", {},
    el("h2", { class: "section-title", style: "margin:24px 0 12px" },
      t("Parque: comprado e locado")),
    el("div", { class: "charts-grid" }, ...cartoes),
  );
}

/**
 * Barra de filtros dos gráficos.
 *
 * Carrega as opções de planta e contrato do servidor — e **tolera falha**:
 * se uma delas não vier, a barra aparece sem aquele campo em vez de derrubar
 * o relatório inteiro. Filtro é acessório; os gráficos é que são o conteúdo.
 */
async function barraFiltros(container) {
  const podeFiltrarPlanta = state.acessaTodasPlantas && !state.plantaAtiva;
  const [plantas, contratos] = await Promise.all([
    podeFiltrarPlanta ? api.get("/plantas/opcoes").catch(() => []) : [],
    api.get("/contratos").catch(() => []),
  ]);

  const campo = (rotulo, entrada) =>
    el("div", { class: "field", style: "margin:0" }, el("label", {}, rotulo), entrada);

  const inicio = el("input", { type: "date", value: filtrosGraficos.inicio || "" });
  const fim = el("input", { type: "date", value: filtrosGraficos.fim || "" });
  const planta = el("select", {},
    el("option", { value: "" }, t("Todas")),
    ...(plantas || []).map((p) => el("option", {
      value: p.id, selected: String(filtrosGraficos.planta_id) === String(p.id) ? "selected" : null,
    }, `${p.sigla} — ${p.nome}`)));
  const forma = el("select", {},
    el("option", { value: "" }, t("Todas")),
    el("option", { value: "comprado", selected: filtrosGraficos.forma_aquisicao === "comprado" ? "selected" : null }, t("Comprados")),
    el("option", { value: "locado", selected: filtrosGraficos.forma_aquisicao === "locado" ? "selected" : null }, t("Locados")));
  const contrato = el("select", {},
    el("option", { value: "" }, t("Todos")),
    ...(contratos || []).map((c) => el("option", {
      value: c.id, selected: String(filtrosGraficos.contrato_id) === String(c.id) ? "selected" : null,
    }, c.numero)));

  // Aplicar recarrega só os gráficos, sem recarregar a página.
  function aplicar() {
    filtrosGraficos.inicio = inicio.value;
    filtrosGraficos.fim = fim.value;
    filtrosGraficos.planta_id = planta.value;
    filtrosGraficos.forma_aquisicao = forma.value;
    filtrosGraficos.contrato_id = contrato.value;
    renderGraficos(container);
  }
  for (const campo_ of [inicio, fim, planta, forma, contrato]) {
    campo_.addEventListener("change", aplicar);
  }

  const limpar = el("button", {
    class: "btn text small", type: "button",
    onclick: () => {
      for (const k of Object.keys(filtrosGraficos)) filtrosGraficos[k] = "";
      inicio.value = ""; fim.value = "";
      planta.value = ""; forma.value = ""; contrato.value = "";
      renderGraficos(container);
    },
  }, t("Limpar filtros"));

  const ativos = Object.keys(filtrosAtivos()).length;

  return el("div", { class: "card", style: "margin-bottom:14px" },
    el("div", { class: "row between wrap", style: "gap:10px;align-items:center" },
      el("div", {},
        el("div", { class: "section-title", style: "margin:0" }, t("Filtros")),
        el("p", { class: "muted", style: "font-size:12.5px;margin:4px 0 0" },
          ativos
            // Dizer que há recorte aplicado evita ler os números como se
            // fossem do parque inteiro.
            ? plural(ativos, "{n} filtro aplicado — os números abaixo refletem só este recorte.", "{n} filtros aplicados — os números abaixo refletem só este recorte.")
            : t("Valem para todos os gráficos. A data é a de aquisição."))),
      ativos ? limpar : null),
    el("div", { class: "grade", style: "margin-top:12px" },
      campo(t("Adquirido de"), inicio),
      campo(t("Adquirido até"), fim),
      podeFiltrarPlanta ? campo(t("Planta"), planta) : null,
      campo(t("Aquisição"), forma),
      campo(t("Contrato"), contrato),
    ),
  );
}

/** O nome que aparece no gráfico; `rotulo` continua o do servidor, que abre a lista ao clicar. */
const doSistema = (itens) => (itens || []).map((d) => ({ ...d, nome: tServidor(d.rotulo) }));
const comSem = (itens) => (itens || []).map((d) => ({ ...d, nome: semCadastro(d.rotulo) }));

function chartCard(titulo, subtitulo, svgHtml) {
  const card = el("div", { class: "chart-card" },
    el("h3", {}, titulo),
    subtitulo ? el("p", { class: "chart-sub" }, subtitulo) : null,
    el("div", { html: svgHtml }),
  );
  return card;
}

// ---------------------------------------------------------------------------
// Indicadores rápidos (conteúdo do antigo Dashboard, agora no topo)
// ---------------------------------------------------------------------------
function kpi(label, valor, icone) {
  return el("div", { class: "kpi" },
    el("div", { class: "kpi-icon", html: icon(icone, 28) }),
    el("div", { class: "kpi-value" }, String(valor)),
    el("div", { class: "kpi-label" }, label),
  );
}

/** KPIs do dashboard no topo dos relatórios. Sem dados, não mostra nada. */
function linhaKpis(stats) {
  if (!stats) return null;
  const isTI = state.dominioConsulta !== "impressora";
  const cards = [
    kpi(t("Total de ativos"), stats.total ?? 0, ICONE_INVENTARIO[state.dominioConsulta] || "ativos"),
    kpi(t("Alocados"), stats.alocados ?? 0, "user"),
    kpi(t("Em manutenção"), stats.por_status?.manutencao ?? 0, "manutencoes"),
    isTI
      ? kpi(t("Em estoque"), stats.por_status?.estoque ?? 0, "produtos")
      : kpi(t("Contador total"), stats.extra?.contador_total ?? 0, "counter"),
  ];
  if (!isTI) cards.push(kpi(t("Suprimentos baixos"), stats.extra?.suprimentos_baixos ?? 0, "produtos"));
  return el("div", { class: "kpi-grid" }, ...cards);
}

// ---------------------------------------------------------------------------
// Drill-down: clicar num gráfico abre a lista daquele item
// ---------------------------------------------------------------------------
const ROTULO_PARA_STATUS = {
  "em estoque": "estoque", reservado: "reservado", "em uso": "em_uso",
  manutenção: "manutencao", descartado: "descartado", emprestado: "emprestado",
};

/** Converte o nome exibido no gráfico no id da entidade (categoria, local…). */
async function idPorNome(rota, nome) {
  try {
    const itens = await api.get(`/${rota}`);
    const achado = (itens || []).find((i) => (i.nome || "").toLowerCase() === String(nome).toLowerCase());
    return achado ? achado.id : null;
  } catch { return null; }
}

/** Abre a lista de ativos correspondente ao item clicado no gráfico. */
async function abrirDrill(campo, rotulo, nome) {
  const query = { dominio: state.dominioConsulta, size: 200 };
  let aproximado = false;

  if (campo === "status") {
    query.status = ROTULO_PARA_STATUS[String(rotulo).toLowerCase()] || String(rotulo).toLowerCase();
  } else if (campo === "categoria" || campo === "localizacao" || campo === "departamento") {
    const rota = { categoria: "categorias", localizacao: "localizacoes", departamento: "departamentos" }[campo];
    const id = await idPorNome(rota, rotulo);
    if (id) query[`${campo}_id`] = id;
    else { query.search = rotulo; aproximado = true; }
  } else {
    // Garantias, SO, RAM, contador e suprimentos não têm filtro dedicado.
    query.search = String(rotulo).replace(/\s*(dias|GB)$/i, "").trim();
    aproximado = true;
  }

  const box = el("div", {});
  dialog({ title: nome, wide: true, body: box, actions: [{ label: t("Fechar"), variant: "text" }] });
  box.append(skeleton(2));

  try {
    const dados = await api.get("/ativos", query);
    const itens = dados.items || [];
    box.innerHTML = "";
    box.append(el("p", { class: "muted", style: "margin-top:0" },
      aproximado
        ? plural(dados.total, "{n} ativo neste inventário — resultado aproximado (busca por texto).", "{n} ativos neste inventário — resultado aproximado (busca por texto).")
        : plural(dados.total, "{n} ativo neste inventário.", "{n} ativos neste inventário.")));
    if (!itens.length) {
      box.append(el("p", { class: "muted" }, t("Nenhum ativo encontrado com esse critério.")));
      return;
    }
    const lista = el("div", {});
    itens.forEach((a) => {
      const linha = el("div", { class: "list-row", style: "cursor:pointer" },
        el("div", { class: "list-main" },
          el("div", { class: "list-title" }, a.patrimonio),
          el("div", { class: "list-sub" }, `${a.modelo || t("sem modelo")} · ${a.marca || t("sem marca")}`),
        ),
        el("div", { class: "row" }, el("span", { html: statusBadge(a.status) })),
      );
      linha.addEventListener("click", () => {
        // Leva para Ativos já filtrado pelo item e com ele destacado, para a
        // pessoa não se perder na lista depois de clicar no gráfico.
        location.hash = `#/ativos?busca=${encodeURIComponent(a.patrimonio)}&destaque=${a.id}&inventario=${a.dominio}`;
      });
      lista.append(linha);
    });
    box.append(lista);
  } catch (e) {
    box.innerHTML = "";
    box.append(el("p", { class: "text-error" }, e.message));
  }
}

// ---------------------------------------------------------------------------
// Gráficos
// ---------------------------------------------------------------------------
async function renderGraficos(container) {
  container.innerHTML = "";
  container.append(skeleton(4));

  const falhar = (mensagem) => {
    container.innerHTML = "";
    container.append(
      el("div", { class: "card" },
        el("p", { class: "text-error", style: "margin:0 0 12px" }, mensagem),
        el("button", {
          class: "btn tonal small",
          onclick: () => renderGraficos(container),
          html: icon("refresh", 18) + " " + t("Tentar novamente"),
        }),
      ),
    );
  };

  let g;
  let stats = null;
  try {
    g = await api.get("/relatorios/graficos", {
      dominio: escopo(), meses: 6, ...filtrosAtivos(),
    });
    // Indicadores do antigo Dashboard, agora no topo (best-effort).
    stats = await api.get("/dashboard/stats", { dominio: escopo() }).catch(() => null);
  } catch (e) {
    falhar(e.message);
    return;
  }

  // A montagem dos gráficos também pode falhar (dado inesperado). Sem este
  // try, o esqueleto de carregamento ficava na tela para sempre e sem aviso.
  try {
    const isTI = state.dominioConsulta !== "impressora";

    // `texto` é a versão curta (cabe na barra); `completo` vai no tooltip.
    const valorCategoria = (g.valor_categoria || []).map((d) => ({
      rotulo: d.rotulo,
      nome: semCadastro(d.rotulo),
      valor: d.valor,
      texto: fmtMoneyCurto(d.valor),
      completo: fmtMoney(d.valor),
    }));

    const cards = [
      chartCard(t("Ativos por status"), t("Situação atual do inventário"), donut(doSistema(g.status), { campo: "status" })),
      chartCard(t("Ativos por categoria"), t("Onde está concentrado o parque"), barsH(comSem(g.categoria), { campo: "categoria" })),
      chartCard(t("Ativos por localização"), t("Distribuição física"), barsH(comSem(g.localizacao), { campo: "localizacao" })),
      chartCard(t("Ativos por departamento"), t("Responsabilidade por área"), barsH(comSem(g.departamento), { campo: "departamento" })),
      chartCard(t("Valor patrimonial por categoria"), t("Investimento por tipo de item"), barsH(valorCategoria, { campo: "categoria" })),
      chartCard(t("Garantias a vencer"), t("Próximos 30, 60 e 90 dias"), barsV(doSistema(g.garantias), { campo: "garantia" })),
      chartCard(t("Movimentações por mês"), t("Entradas x saídas (últimos 6 meses)"), linhaMensal(g.movimentacoes_mes)),
      chartCard(t("Manutenções por situação"), t("Ordens abertas, em andamento e concluídas"), donut(doSistema(g.manutencoes_status), { campo: "manutencao" })),
    ];

    if (!state.dominioConsulta) {
      // Com todos juntos, os gráficos de um inventário só não se aplicam.
    } else if (state.dominioConsulta === "smartphone") {
      cards.push(chartCard(t("Aparelhos por marca"), t("Quantos aparelhos de cada fabricante"), barsH((g.extra || {}).por_marca || [])));
    } else if (state.dominioConsulta === "infra") {
      cards.push(chartCard(t("Equipamentos por tipo"), t("O que há na infraestrutura"), barsH(doSistema((g.extra || {}).por_tipo || []))));
    } else if (isTI) {
      cards.push(chartCard(t("Sistemas operacionais"), t("Distribuição dos computadores"), barsH((g.extra || {}).por_so || [], { campo: "so" })));
      cards.push(chartCard(t("Memória RAM"), t("Capacidade instalada"), barsH((g.extra || {}).por_ram || [], { campo: "ram" })));
    } else {
      cards.push(chartCard(t("Contador por impressora"), t("Volume de páginas impressas"), barsH((g.extra || {}).contador_por_impressora || [], { campo: "contador" })));
      cards.push(chartCard(t("Suprimentos abaixo do mínimo"), t("Itens que precisam de reposição"), barsH((g.extra || {}).suprimentos_baixos || [], { campo: "suprimento" })));
    }

    const grid = el("div", { class: "charts-grid" }, ...cards);

    // Um único listener para todos os gráficos: clicar abre a lista do item.
    grid.addEventListener("click", (ev) => {
      const alvo = ev.target.closest("[data-drill]");
      if (!alvo) return;
      abrirDrill(alvo.dataset.drill || "", alvo.dataset.rotulo || "", alvo.dataset.nome || "");
    });

    const kpis = linhaKpis(stats);
    container.innerHTML = "";
    // A barra vem ANTES de tudo: os números abaixo são o resultado dela, e
    // quem chega precisa saber que há um recorte aplicado.
    container.append(await barraFiltros(container));
    if (kpis) container.append(kpis);
    // O parque vem ANTES dos gráficos de composição: é o número que a
    // gestão procura primeiro depois da locação — quanto é nosso e quanto
    // é alugado.
    container.append(blocoParque(g.parque));
    container.append(grid);
  } catch (e) {
    falhar(t("Não foi possível montar os gráficos: {message}", { message: e.message }));
  }
}

// ---------------------------------------------------------------------------
// Exportação
// ---------------------------------------------------------------------------
function reportCard(arquivo, title, desc, { buildUrl, inputs = [] }) {
  return el("div", { class: "card" },
    el("h3", { style: "margin:0 0 4px;font-size:15px" }, title),
    el("p", { class: "muted", style: "margin:0 0 14px;font-size:13px" }, desc),
    ...inputs,
    el("div", { class: "row", style: "gap:8px" },
      el("button", { class: "btn tonal small", onclick: () => download(buildUrl("csv"), `${arquivo}.csv`) }, t("Baixar CSV")),
      el("button", { class: "btn tonal small", onclick: () => download(buildUrl("pdf"), `${arquivo}.pdf`) }, t("Baixar PDF")),
    ),
  );
}

async function saveFilter() {
  const nome = el("input", { placeholder: t("Nome do filtro") });
  const status = el("select", {}, el("option", { value: "" }, t("Todos")), ...["estoque", "em_uso", "manutencao", "descartado"].map((s) => el("option", { value: s }, STATUS_LABEL[s] || s)));
  dialog({
    title: t("Salvar filtro de inventário"),
    body: el("div", {},
      el("div", { class: "field" }, el("label", {}, t("Nome")), nome),
      el("div", { class: "field" }, el("label", {}, t("Status")), status),
    ),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Salvar"), variant: "filled", onClick: async (close) => {
        if (!nome.value.trim()) { toast(t("Informe um nome")); return; }
        try {
          await api.post("/relatorios/filtros", { nome: nome.value.trim(), tipo: "inventario", filtros: { dominio: escopo(), status: status.value } });
          close(); toast(t("Filtro salvo")); renderRelatorios(document.getElementById("view"));
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
}

async function filtrosSection(root) {
  const wrap = el("div", { class: "card mt" }, el("h3", { style: "margin:0 0 10px;font-size:15px" }, t("Filtros salvos")));
  try {
    const filtros = await api.get("/relatorios/filtros");
    if (!filtros.length) wrap.append(el("p", { class: "muted", style: "margin:0" }, t("Nenhum filtro salvo.")));
    for (const f of filtros) {
      wrap.append(el("div", { class: "list-row" },
        el("div", { class: "list-main" },
          el("div", { class: "list-title" }, f.nome),
          el("div", { class: "list-sub" }, JSON.stringify(f.filtros || {})),
        ),
        el("div", { class: "row" },
          el("button", { class: "iconbtn", title: t("Aplicar"), onclick: () => { sessionStorage.setItem("filtro_status", f.filtros?.status || ""); ctx.abrirNoInventario(state.podeInventario(f.filtros?.dominio) ? f.filtros.dominio : state.dominio, "ativos"); }, html: icon("check", 20) }),
          el("button", { class: "iconbtn", title: t("Excluir"), onclick: async () => {
            if (await confirmSheet(t("Excluir filtro"), t("Excluir {nome}?", { nome: f.nome }))) { await api.del(`/relatorios/filtros/${f.id}`); filtrosSection(root); }
          }, html: icon("trash", 20) }),
        ),
      ));
    }
  } catch (e) { wrap.append(el("p", { class: "muted" }, e.message)); }
  root.append(wrap);
}

// ---------------------------------------------------------------------------
// Exportações antigas (CSV/PDF diretos) e filtros salvos de inventário
// ---------------------------------------------------------------------------
async function renderArquivos(root) {
  const base = "/relatorios";
  const invStatus = el("select", { class: "chip" }, el("option", { value: "" }, t("Todos os status")), ...["estoque", "em_uso", "manutencao", "descartado", "emprestado", "reservado"].map((s) => el("option", { value: s }, STATUS_LABEL[s] || s)));
  const garDias = el("input", { type: "number", min: 1, max: 365, value: 90, class: "chip", style: "width:96px" });
  const movDe = el("input", { type: "date", class: "chip" });
  const movAte = el("input", { type: "date", class: "chip" });
  const cards = [
    reportCard("inventário", t("Inventário"), t("Lista de equipamentos: {inventario}.", { inventario: state.escopoNaFrase }), {
      inputs: [invStatus],
      buildUrl: (f) => `${base}/inventario?dominio=${escopo()}&status=${invStatus.value}&formato=${f}`,
    }),
    reportCard("ativos_por_usuário", t("Ativos por usuário"), t("Ativos atribuídos a colaboradores."), { buildUrl: (f) => `${base}/ativos-por-usuario?formato=${f}` }),
    reportCard("movimentações", t("Movimentações"), t("Histórico por período."), {
      inputs: [el("div", { class: "row" }, movDe, movAte)],
      buildUrl: (f) => {
        const parametros = new URLSearchParams({ formato: f });
        if (movDe.value) parametros.set("data_inicio", new Date(movDe.value + "T00:00:00").toISOString());
        if (movAte.value) parametros.set("data_fim", new Date(movAte.value + "T23:59:59").toISOString());
        return `${base}/movimentacoes?${parametros}`;
      },
    }),
    reportCard("manutenções", t("Manutenções"), t("Histórico completo de manutenções."), { buildUrl: (f) => `${base}/manutencoes?formato=${f}` }),
    reportCard("garantias", t("Garantias"), t("Garantias a vencer no período."), {
      inputs: [el("div", { class: "row" }, el("span", { class: "muted" }, t("Dias:")), garDias)],
      buildUrl: (f) => `${base}/garantias?dias=${garDias.value || 90}&formato=${f}`,
    }),
  ];
  if (state.acessaTodasPlantas && !state.plantaAtiva) {
    cards.push(reportCard("consumíveis_abaixo_do_mínimo", t("Consumíveis abaixo do mínimo"), t("Itens com saldo abaixo do estoque mínimo."), {
      buildUrl: (f) => `${base}/consumiveis-minimo?dominio=${escopo()}&formato=${f}`,
    }));
  }
  root.replaceChildren(
    el("div", { class: "rl-cab" }, el("div", {}, el("h2", { class: "rl-titulo" }, t("Exportações em lista")),
      el("p", { class: "muted rl-meta" }, t("As listas completas, direto em CSV ou PDF")))),
    el("div", { class: "charts-grid" }, ...cards),
    el("button", { class: "btn tonal mt", onclick: () => saveFilter(), html: icon("add", 18) + " " + t("Salvar filtro de inventário") }));
  await filtrosSection(root);
}

// ---------------------------------------------------------------------------
// Catálogo
// ---------------------------------------------------------------------------
const ICONE_RELATORIO = {
  status: "lista", departamento: "building", garantia: "shield", conferencia: "contagens", transferencia: "transferir",
  emprestimo: "loan", consumivel: "produtos", manutencao: "manutencoes", impressora: "print", contrato: "contract",
};
const ICONE_DESTAQUE = { parado: "historico", garantia: "shield", tendencia: "graficos", alerta: "info", relogio: "historico",
  local: "mapPin", dinheiro: "wallet" };
const COR = { azul: "#1e5bb8", verde: "#0f7a4a", laranja: "#e0a33b", roxo: "#8e4fb8", cinza: "#9aa5a0", vermelho: "#c62828", amarelo: "#cfa81a" };
const PALETA = ["#0f7a4a", "#1e5bb8", "#e0a33b", "#8e4fb8", "#2a9d8f", "#c62828", "#9aa5a0"];

const ESPECIAIS = { visao: t("Visão geral (gráficos)"), arquivos: t("Exportações em lista") };
/** Relatório pronto aberto agora. Trocar de planta mantém os filtros escolhidos. */
let atual = { endereco: "", chave: "", params: {}, salvoId: null };

function fmtValor(col, v) {
  if (v === null || v === undefined || v === "") return "—";
  if (col.tipo === "moeda") return fmtMoney(v);
  if (col.tipo === "data") return new Date(String(v).slice(0, 10) + "T12:00").toLocaleDateString(LOCALE);
  if (col.tipo === "numero") return fmtNumero(v);
  return String(v);
}

/** O inventário dos relatórios: o marcado no filtro do topo ou todos. */
const escopo = () => state.dominioConsulta || "todos";

function queryDe(params) {
  const q = { dominio: escopo() };
  for (const [k, v] of Object.entries(params)) {
    if (Array.isArray(v) ? v.length : v) q[k] = Array.isArray(v) ? v.join(",") : v;
  }
  return q;
}

/** O endereço diz o que abrir: nada (início), `?novo=`, `?salvo=` ou `?ver=`. */
export async function renderRelatorios(root) {
  ctx.setTitle(t("Relatórios"));
  ctx.setFab(null);
  const endereco = location.hash;
  const pedido = new URLSearchParams(endereco.split("?")[1] || "");
  root.replaceChildren(el("h1", { class: "page-title" }, t("Relatórios")), skeleton(6));
  let cat;
  try {
    const [prontos, montador] = await Promise.all([api.get("/relatorios/catalogo"), api.get("/relatorios/montador/assuntos")]);
    cat = traduzirCatalogo({ ...prontos, ...montador });
  } catch (e) {
    root.replaceChildren(el("h1", { class: "page-title" }, t("Relatórios")), el("div", { class: "card" }, el("p", { class: "text-error" }, e.message)));
    return;
  }
  // A pessoa já foi para outra tela enquanto a lista carregava.
  if (location.hash !== endereco) return;

  const prontos = [...cat.grupos.flatMap((g) => g.relatorios).map((r) => ({ ...r, icone: ICONE_RELATORIO[r.icone] || "relatorios" })),
    { chave: "visao", titulo: ESPECIAIS.visao, icone: "graficos" }, { chave: "arquivos", titulo: ESPECIAIS.arquivos, icone: "download" }];
  const id = Number(pedido.get("salvo")) || null;
  if (pedido.has("ver")) {
    const salvo = cat.salvos.find((s) => s.id === id);
    if (prontos.some((p) => p.chave === pedido.get("ver"))) { await renderPronto(root, cat, endereco, pedido.get("ver"), salvo); return; }
  } else if (id) {
    const salvo = cat.relatorios.find((s) => s.id === id);
    if (salvo) { renderMontador(root, cat, { salvo }); return; }
    toast(t("Esse relatório não existe mais ou deixou de ser compartilhado"));
  } else if (cat.assuntos.some((a) => a.chave === pedido.get("novo"))) {
    renderMontador(root, cat, { novo: pedido.get("novo") });
    return;
  }
  renderInicio(root, cat, prontos);
}

// Relatórios que cobrem a empresa toda: o filtro de inventário não muda nada neles.
const SEM_INVENTARIO = ["conferencias", "transferencias", "emprestimos", "consumo", "manutencoes", "paginas", "contratos"];

async function renderPronto(root, cat, endereco, chave, salvo) {
  if (atual.endereco !== endereco) {
    const { dominio, ...params } = structuredClone(salvo?.params || {});
    atual = { endereco, chave, params, salvoId: salvo?.id || null };
    // O relatório salvo abre com o inventário que ele guardou.
    if (salvo && !SEM_INVENTARIO.includes(chave)) state.filtroGeral = dominio === "todos" ? null : dominio || "ti";
  }
  let dados = null;
  const palco = el("div", { class: "rl-palco" });
  const btnEnviar = el("button", { type: "button", class: "btn outline", html: icon("email", 18) + " " + t("Enviar por e-mail"), onclick: () => enviar() });
  const btnExportar = el("button", { type: "button", class: "btn filled", html: icon("download", 18) + " " + t("Exportar"), onclick: (e) => menuExportar(e.currentTarget) });
  root.replaceChildren(
    el("div", { class: "ativos-topo row between wrap" },
      el("button", { type: "button", class: "btn text", html: icon("back", 18) + " " + t("Relatórios"), onclick: () => irPara() }),
      el("div", { class: "ativos-topo-acoes row wrap" }, btnEnviar, btnExportar)),
    (!SEM_INVENTARIO.includes(chave) && filtroInventario(() => renderPronto(root, cat, endereco, chave, salvo))) || "",
    palco);

  const salvoAtual = () => cat.salvos.find((s) => s.id === atual.salvoId) || null;

  async function abrir() {
    const especial = !!ESPECIAIS[atual.chave];
    btnEnviar.style.display = btnExportar.style.display = especial ? "none" : "";
    if (atual.chave === "visao") {
      palco.replaceChildren(el("div", { class: "rl-cab" }, el("div", {}, el("h2", { class: "rl-titulo" }, ESPECIAIS.visao),
        el("p", { class: "muted rl-meta" }, t("{dominioLabel} · indicadores e gráficos para leitura rápida", { dominioLabel: state.escopoLabel })))));
      const box = el("div", {});
      palco.append(box);
      renderGraficos(box).catch((e) => box.replaceChildren(el("p", { class: "text-error" }, e.message)));
      return;
    }
    if (atual.chave === "arquivos") { await renderArquivos(palco); return; }
    palco.replaceChildren(el("section", { class: "card" }, skeleton(4)));
    try {
      dados = traduzirPronto(await api.get(`/relatorios/ver/${atual.chave}`, queryDe(atual.params)));
    } catch (e) {
      palco.replaceChildren(el("section", { class: "card" }, el("p", { class: "text-error", style: "margin:0" }, e.message)));
      return;
    }
    desenharRelatorio();
  }

  // --- Relatório -------------------------------------------------------------
  function desenharRelatorio() {
    const d = dados;
    const salvo = salvoAtual();
    const cab = el("div", { class: "rl-cab" },
      el("div", {}, el("h2", { class: "rl-titulo" }, salvo ? nomeVisivel(cat, salvo.nome) : d.titulo),
        el("p", { class: "muted rl-meta" }, [salvo ? d.titulo : null, t("Gerado agora"), `${fmtNumero(d.total)} ${d.unidade}`, t("fonte: {fonte}", { fonte: d.fonte })].filter(Boolean).join(" · "))),
      el("div", { class: "rl-acoes" },
        el("button", { type: "button", class: "btn outline small", html: icon("star", 16) + (salvo ? " " + t("Salvar como") : " " + t("Salvar")), onclick: () => salvarComo() }),
        el("button", { type: "button", class: "btn outline small", html: icon("doc", 16) + " PDF", onclick: () => baixar("pdf") }),
        el("button", { type: "button", class: "btn outline small", html: icon("arquivo", 16) + " " + t("Excel"), onclick: () => baixar("xlsx") })));

    const graficos = el("div", { class: "rl-graficos" },
      el("div", {}, d.composicao ? composicao(d.composicao) : null, d.destaques.length ? destaques(d.destaques) : null),
      d.ranking ? ranking(d.ranking) : null);
    const resumo = el("section", { class: "card rl-card" }, cab, chips(), graficos);
    palco.replaceChildren(resumo, tabela());
  }

  function chips() {
    const d = dados;
    const p = atual.params;
    const linha = el("div", { class: "rl-chips" });
    // Planta: a do seletor do topo, que vale para o sistema todo.
    if (state.acessaTodasPlantas) {
      const sel = el("select", { "aria-label": t("Planta"), onchange: () => {
        state.plantaAtiva = sel.value ? Number(sel.value) : null;
        const global = document.querySelector(".seletor-planta");
        if (global) global.value = sel.value;
        ctx.rerender();
      } }, el("option", { value: "" }, t("Planta: todas")));
      api.get("/plantas/opcoes").then((ps) => {
        sel.append(...ps.map((x) => el("option", { value: x.id }, t("Planta: {nome}", { nome: x.nome || x.sigla }))));
        sel.value = state.plantaAtiva ? String(state.plantaAtiva) : "";
      }).catch(() => {});
      linha.append(el("label", { class: "rl-chip ativo" }, sel, el("span", { html: icon("chevron", 14) })));
    } else {
      linha.append(el("span", { class: "rl-chip ativo" }, t("Planta: {nome}", { nome: d.planta })));
    }
    const multi = (chave, rotulo, opcoes) => {
      const ids = p[chave] || [];
      if (ids.length) {
        const nomes = opcoes.filter((o) => ids.includes(o.id)).map((o) => o.nome).join(", ");
        linha.append(el("span", { class: "rl-chip ativo" },
          el("button", { type: "button", class: "rl-chip-btn", onclick: (e) => escolherVarios(e.currentTarget, rotulo, opcoes, chave) }, `${rotulo}: ${nomes}`),
          el("button", { type: "button", class: "rl-chip-x", "aria-label": t("Tirar filtro de {rotulo}", { rotulo: rotulo.toLowerCase() }), html: icon("close", 14),
            onclick: () => { delete p[chave]; abrir(); } })));
      } else {
        linha.append(el("button", { type: "button", class: "rl-chip", html: icon("plus", 15) + " " + rotulo,
          onclick: (e) => escolherVarios(e.currentTarget, rotulo, opcoes, chave) }));
      }
    };
    if (d.filtros.includes("categoria")) multi("categorias", t("Categoria"), cat.opcoes.categorias);
    if (d.filtros.includes("departamento")) multi("departamentos", t("Departamento"), cat.opcoes.departamentos);
    if (d.filtros.includes("periodo")) {
      if (p.inicio || p.fim) {
        const f = (x) => x ? new Date(x + "T12:00").toLocaleDateString(LOCALE) : "…";
        linha.append(el("span", { class: "rl-chip ativo" },
          el("button", { type: "button", class: "rl-chip-btn", onclick: (e) => escolherPeriodo(e.currentTarget) }, t("Período: {inicio} – {fim}", { inicio: f(p.inicio), fim: f(p.fim) })),
          el("button", { type: "button", class: "rl-chip-x", "aria-label": t("Tirar o período"), html: icon("close", 14),
            onclick: () => { delete p.inicio; delete p.fim; abrir(); } })));
      } else {
        linha.append(el("button", { type: "button", class: "rl-chip", html: icon("plus", 15) + " " + t("Período"), onclick: (e) => escolherPeriodo(e.currentTarget) }));
      }
    }
    if (d.filtros.includes("dias")) {
      const padrao = d.chave === "contratos" ? 365 : 90;
      const sel = el("select", { "aria-label": t("Janela"), onchange: () => { p.dias = Number(sel.value); abrir(); } },
        ...[30, 60, 90, 180, 365].map((n) => el("option", { value: n }, t("Próximos {n} dias", { n }))));
      sel.value = String(p.dias || padrao);
      linha.append(el("label", { class: "rl-chip ativo" }, sel, el("span", { html: icon("chevron", 14) })));
    }
    if (d.agrupamentos.length) {
      const sel = el("select", { "aria-label": t("Agrupar por"), onchange: () => { p.agrupar = sel.value; abrir(); } },
        ...d.agrupamentos.map(([k, r]) => el("option", { value: k }, r)));
      sel.value = d.agrupar;
      linha.append(el("label", { class: "rl-agrupar" }, el("span", { class: "muted" }, t("Agrupar por")), sel));
    }
    return linha;
  }

  function popover(ancora, conteudo, aplicar) {
    document.querySelector(".rl-pop")?.remove();
    const pop = el("div", { class: "rl-pop card", role: "dialog" }, conteudo,
      el("div", { class: "rl-pop-acoes" },
        el("button", { type: "button", class: "btn text small", onclick: () => pop.remove() }, t("Cancelar")),
        el("button", { type: "button", class: "btn filled small", onclick: () => { aplicar(); pop.remove(); abrir(); } }, t("Aplicar"))));
    const r = ancora.getBoundingClientRect();
    pop.style.top = `${r.bottom + window.scrollY + 6}px`;
    pop.style.left = `${Math.min(r.left + window.scrollX, window.innerWidth - 300)}px`;
    document.body.append(pop);
    const fora = (e) => { if (!pop.contains(e.target) && e.target !== ancora) { pop.remove(); document.removeEventListener("pointerdown", fora); } };
    setTimeout(() => document.addEventListener("pointerdown", fora), 0);
    pop.querySelector("input, select")?.focus();
  }

  function escolherVarios(ancora, rotulo, opcoes, chave) {
    const marcados = new Set(atual.params[chave] || []);
    const caixas = opcoes.map((o) => {
      const c = el("input", { type: "checkbox", value: o.id });
      c.checked = marcados.has(o.id);
      return el("label", { class: "rl-pop-opcao" }, c, o.nome);
    });
    popover(ancora, el("div", {}, el("b", {}, rotulo), el("div", { class: "rl-pop-lista" },
      ...(caixas.length ? caixas : [el("p", { class: "muted" }, t("Nada cadastrado."))]))), () => {
      const ids = caixas.map((c) => c.querySelector("input")).filter((i) => i.checked).map((i) => Number(i.value));
      if (ids.length) atual.params[chave] = ids; else delete atual.params[chave];
    });
  }

  function escolherPeriodo(ancora) {
    const ini = el("input", { type: "date", value: atual.params.inicio || "" });
    const fim = el("input", { type: "date", value: atual.params.fim || "" });
    const atalho = (dias) => el("button", { type: "button", class: "btn outline small", onclick: () => {
      const hoje = new Date();
      fim.value = hoje.toISOString().slice(0, 10);
      ini.value = new Date(hoje - dias * 86400000).toISOString().slice(0, 10);
    } }, plural(dias, "{n} dia", "{n} dias"));
    popover(ancora, el("div", {}, el("b", {}, t("Período")),
      el("div", { class: "rl-pop-datas" }, el("label", {}, t("De"), ini), el("label", {}, t("Até"), fim)),
      el("div", { class: "rl-pop-atalhos" }, atalho(30), atalho(90), atalho(365))), () => {
      if (ini.value) atual.params.inicio = ini.value; else delete atual.params.inicio;
      if (fim.value) atual.params.fim = fim.value; else delete atual.params.fim;
    });
  }

  function composicao(c) {
    const total = c.itens.reduce((soma, i) => soma + i.valor, 0) || 1;
    const cor = (i, n) => COR[i.cor] || PALETA[n % PALETA.length];
    return el("div", { class: "rl-bloco" },
      el("h3", { class: "rl-secao" }, c.titulo),
      el("div", { class: "rl-pilha", role: "img", "aria-label": c.itens.map((i) => `${i.rotulo} ${i.valor}`).join(", ") },
        ...c.itens.map((i, n) => el("span", { style: `width:${(i.valor / total) * 100}%;background:${cor(i, n)}`, title: `${i.rotulo}: ${i.valor}` }))),
      el("div", { class: "rl-legenda" }, ...c.itens.map((i, n) => el("span", {},
        el("i", { style: `background:${cor(i, n)}` }), `${i.rotulo} ${fmtNumero(i.valor)}`))));
  }

  function destaques(lista) {
    return el("div", { class: "rl-bloco" }, el("h3", { class: "rl-secao" }, t("Destaques")),
      ...lista.map((d) => el("div", { class: "rl-destaque" },
        el("span", { class: `rl-destaque-icone ${d.tom}`, html: icon(ICONE_DESTAQUE[d.icone] || "info", 20) }),
        el("div", {}, el("b", {}, d.titulo), el("span", { class: "muted" }, d.texto)))));
  }

  function ranking(r) {
    const max = Math.max(...r.itens.map((i) => i.valor), 1);
    return el("div", { class: "rl-bloco" }, el("h3", { class: "rl-secao" }, r.titulo),
      ...(r.itens.length ? r.itens.map((i) => el("div", { class: "rl-rank" },
        el("span", { class: "rl-rank-nome", title: i.rotulo }, i.rotulo),
        el("span", { class: "rl-rank-barra" }, el("span", { style: `width:${(i.valor / max) * 100}%` })),
        el("b", {}, r.moeda ? fmtMoneyCurto(i.valor) : fmtNumero(i.valor))))
        : [el("p", { class: "muted" }, t("Sem dados no período."))]));
  }

  function tabela() {
    const tab = dados.tabela;
    const salvo = salvoAtual();
    if (!tab.linhas.length) {
      return el("section", { class: "card rl-tabela-card" }, emptyState("relatorios", t("Nada para mostrar"), t("Nenhum registro com estes filtros.")));
    }
    const LIMITE = 200;
    const rodape = el("div", { class: "rl-rodape" },
      el("span", {}, tab.linhas.length > LIMITE ? t("{LIMITE} de {n} linhas · exporte para ver tudo", { LIMITE, n: tab.linhas.length }) : tab.rodape),
      salvo?.agenda ? el("span", { class: "rl-agenda-nota", html: icon("calendario", 15) + " " +
        t("Este relatório vai para {emails} {quando}", { emails: salvo.agenda.emails.join(", "), quando: agendaVisivel(salvo.agenda.resumo) }).replace(/[<>&]/g, "") }) : null);
    return el("section", { class: "card rl-tabela-card" },
      el("div", { class: "table-wrap" }, el("table", { class: "data ativos-tabela rl-tabela" },
        el("thead", {}, el("tr", {}, ...tab.colunas.map((c) => el("th", { class: c.tipo === "texto" || c.tipo === "data" ? "" : "num" }, c.rotulo)))),
        el("tbody", {}, ...tab.linhas.slice(0, LIMITE).map((linha) => el("tr", {}, ...tab.colunas.map((c) =>
          el("td", { class: [c.forte ? "forte" : "", c.tipo === "texto" || c.tipo === "data" ? "" : "num"].join(" ").trim() || null }, fmtValor(c, linha[c.chave])))))))),
      rodape);
  }

  // --- Ações ---------------------------------------------------------------
  async function baixar(formato) {
    const q = new URLSearchParams({ ...queryDe(atual.params), formato });
    await download(`/relatorios/ver/${atual.chave}/arquivo?${q}`, nomeDeArquivo(salvoAtual()?.nome || dados.titulo_pt, formato));
  }

  function menuExportar(ancora) {
    if (!dados) return;
    menu(ancora, [["PDF", "doc", () => baixar("pdf")], [t("Excel (.xlsx)"), "arquivo", () => baixar("xlsx")], ["CSV", "download", () => baixar("csv")]]);
  }

  async function salvarComo(depois) {
    const nome = el("input", { type: "text", maxlength: "120", value: nomeVisivel(cat, salvoAtual()?.nome || dados.titulo_pt) });
    dialog({
      title: t("Salvar relatório"),
      body: el("div", {}, el("p", { class: "muted", style: "margin-top:0" }, t("Guarda este relatório com os filtros de agora em Meus relatórios.")),
        el("div", { class: "field" }, el("label", {}, t("Nome")), nome)),
      actions: [
        { label: t("Cancelar"), variant: "text" },
        { label: t("Salvar"), variant: "filled", onClick: async (close) => {
          if (!nome.value.trim()) { toast(t("Dê um nome ao relatório")); return; }
          try {
            const s = await api.post("/relatorios/salvos", { nome: nomeParaGravar(cat, nome.value, salvoAtual()?.nome || dados.titulo_pt), relatorio: atual.chave, params: queryParams() });
            cat.salvos.push(s);
            // O endereço passa a ser o do salvo, sem recarregar a tela.
            atual.salvoId = s.id;
            atual.endereco = `#/relatorios?ver=${atual.chave}&salvo=${s.id}`;
            history.replaceState(null, "", atual.endereco);
            close();
            toast(t("Relatório salvo em Meus relatórios"));
            desenharRelatorio();
            depois?.(s);
          } catch (e) { mostrarErro(e, t("salvar o relatório")); }
        } },
      ],
    });
  }

  const queryParams = () => queryDe(atual.params);

  function enviar() {
    if (!dados) return;
    const s = salvoAtual();
    janelaEnviar(cat, { ag: s?.agenda, aoTerminar: desenharRelatorio,
      pedido: () => ({ nome: s?.nome || dados.titulo_pt, relatorio: atual.chave, params: queryParams() }),
      // A agenda repete o relatório salvo: com outros filtros, ele é salvo antes.
      salvo: (depois) => (s && JSON.stringify(queryDe(s.params)) === JSON.stringify(queryParams()) ? depois(s) : salvarComo(depois)) });
  }

  await abrir();
}
