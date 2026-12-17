/**
 * Relatórios: catálogo (cada relatório com gráficos, destaques e tabela),
 * relatórios salvos e agendados, gráficos de visão geral e exportações em lista.
 * @module views/relatorios
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, confirmSheet, skeleton, fmtMoney, fmtMoneyCurto, statusBadge, mostrarErro, emptyState } from "../ui.js";
import { donut, barsH, barsV, linhaMensal } from "../charts.js";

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


async function download(path, filename) {
  try {
    const a = document.createElement("a");
    a.href = await api.blob(path);
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  } catch (e) { mostrarErro(e, "baixar o relatório"); }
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
  const reaisGrande = (v) => Number(v || 0).toLocaleString("pt-BR", {
    style: "currency", currency: "BRL", maximumFractionDigits: 0,
  });
  const reaisExato = (v) => Number(v || 0).toLocaleString("pt-BR", {
    style: "currency", currency: "BRL", minimumFractionDigits: 2,
  });
  const inteiro = (v) => Number(v || 0).toLocaleString("pt-BR");

  const semLocacao = !p.locados;
  const semCompra = !p.comprados;

  const cartoes = [
    el("div", { class: "chart-card" },
      el("h3", {}, "Composição do parque"),
      el("p", { class: "chart-sub" }, "Quanto é nosso e quanto é alugado"),
      el("div", { html: donut(p.composicao || []) }),
    ),
    el("div", { class: "chart-card" },
      el("h3", {}, "Financeiro"),
      el("p", { class: "chart-sub" }, "As duas naturezas, separadas"),
      el("div", { class: "parque-numeros" },
        el("div", {},
          el("div", { class: "dica" }, "Patrimônio (comprado)"),
          el("b", {}, reaisGrande(p.valor_patrimonial)),
          el("div", { class: "muted", style: "font-size:12px" },
            semCompra ? "Nenhum equipamento comprado" : `${p.comprados} ativo(s)`)),
        el("div", {},
          el("div", { class: "dica" }, "Custo mensal (locado)"),
          el("b", {}, reaisGrande(p.custo_mensal)),
          el("div", { class: "muted", style: "font-size:12px" },
            semLocacao ? "Nenhum contrato ativo" : `${p.locados} ativo(s)`)),
        el("div", {},
          el("div", { class: "dica" }, "Locação — próximos 12 meses"),
          el("b", {}, reaisGrande(p.custo_12_meses))),
      ),
      // A frase que evita a leitura errada: sem ela, alguém soma os dois e
      // conclui que o parque vale patrimônio + mensalidade.
      el("p", { class: "muted", style: "font-size:12px;margin:12px 0 0" },
        "Equipamento locado não é patrimônio da empresa: ele não entra no "
        + "valor patrimonial nem deprecia. O custo dele é a mensalidade."),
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
      el("h3", {}, "Maiores contratos de locação"),
      el("p", { class: "chart-sub" },
        "Onde a renovação vale negociação. O custo por equipamento usa só "
        + "este inventário."),
      el("div", { class: "table-wrap" },
        el("table", { class: "tabela-numeros" },
          el("thead", {}, el("tr", {},
            el("th", {}, "Contrato"),
            el("th", { class: "num" }, "Ativos"),
            el("th", { class: "num" }, "Mensal"),
            el("th", { class: "num" }, "Por equipamento"))),
          el("tbody", {}, ...linhas))),
    ));
  }

  return el("div", {},
    el("h2", { class: "section-title", style: "margin:24px 0 12px" },
      "Parque: comprado e locado"),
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
    podeFiltrarPlanta ? api.get("/plantas").catch(() => []) : [],
    api.get("/contratos").catch(() => []),
  ]);

  const campo = (rotulo, entrada) =>
    el("div", { class: "field", style: "margin:0" }, el("label", {}, rotulo), entrada);

  const inicio = el("input", { type: "date", value: filtrosGraficos.inicio || "" });
  const fim = el("input", { type: "date", value: filtrosGraficos.fim || "" });
  const planta = el("select", {},
    el("option", { value: "" }, "Todas"),
    ...(plantas || []).map((p) => el("option", {
      value: p.id, selected: String(filtrosGraficos.planta_id) === String(p.id) ? "selected" : null,
    }, `${p.sigla} — ${p.nome}`)));
  const forma = el("select", {},
    el("option", { value: "" }, "Todas"),
    el("option", { value: "comprado", selected: filtrosGraficos.forma_aquisicao === "comprado" ? "selected" : null }, "Comprados"),
    el("option", { value: "locado", selected: filtrosGraficos.forma_aquisicao === "locado" ? "selected" : null }, "Locados"));
  const contrato = el("select", {},
    el("option", { value: "" }, "Todos"),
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
  }, "Limpar filtros");

  const ativos = Object.keys(filtrosAtivos()).length;

  return el("div", { class: "card", style: "margin-bottom:14px" },
    el("div", { class: "row between wrap", style: "gap:10px;align-items:center" },
      el("div", {},
        el("div", { class: "section-title", style: "margin:0" }, "Filtros"),
        el("p", { class: "muted", style: "font-size:12.5px;margin:4px 0 0" },
          ativos
            // Dizer que há recorte aplicado evita ler os números como se
            // fossem do parque inteiro.
            ? `${ativos} filtro(s) aplicado(s) — os números abaixo refletem só este recorte.`
            : "Valem para todos os gráficos. A data é a de aquisição.")),
      ativos ? limpar : null),
    el("div", { class: "grade", style: "margin-top:12px" },
      campo("Adquirido de", inicio),
      campo("Adquirido até", fim),
      podeFiltrarPlanta ? campo("Planta", planta) : null,
      campo("Aquisição", forma),
      campo("Contrato", contrato),
    ),
  );
}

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
  const isTI = state.dominio === "ti";
  const cards = [
    kpi("Total de ativos", stats.total ?? 0, isTI ? "ativos" : "print"),
    kpi("Alocados", stats.alocados ?? 0, "user"),
    kpi("Em manutenção", stats.por_status?.manutencao ?? 0, "manutencoes"),
    isTI
      ? kpi("Em estoque", stats.por_status?.estoque ?? 0, "produtos")
      : kpi("Contador total", stats.extra?.contador_total ?? 0, "counter"),
  ];
  if (!isTI) cards.push(kpi("Suprimentos baixos", stats.extra?.suprimentos_baixos ?? 0, "produtos"));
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
async function abrirDrill(campo, rotulo) {
  const query = { dominio: state.dominio, size: 200 };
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
  dialog({ title: `${rotulo}`, wide: true, body: box, actions: [{ label: "Fechar", variant: "text" }] });
  box.append(skeleton(2));

  try {
    const dados = await api.get("/ativos", query);
    const itens = dados.items || [];
    box.innerHTML = "";
    box.append(el("p", { class: "muted", style: "margin-top:0" },
      `${dados.total} ativo(s) neste inventário${aproximado ? " — resultado aproximado (busca por texto)" : ""}.`));
    if (!itens.length) {
      box.append(el("p", { class: "muted" }, "Nenhum ativo encontrado com esse critério."));
      return;
    }
    const lista = el("div", {});
    itens.forEach((a) => {
      const linha = el("div", { class: "list-row", style: "cursor:pointer" },
        el("div", { class: "list-main" },
          el("div", { class: "list-title" }, a.patrimonio),
          el("div", { class: "list-sub" }, `${a.modelo || "sem modelo"} · ${a.marca || "sem marca"}`),
        ),
        el("div", { class: "row" }, el("span", { html: statusBadge(a.status) })),
      );
      linha.addEventListener("click", () => {
        // Leva para Ativos já filtrado pelo item e com ele destacado, para a
        // pessoa não se perder na lista depois de clicar no gráfico.
        location.hash = `#/ativos?busca=${encodeURIComponent(a.patrimonio)}&destaque=${a.id}`;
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
          html: icon("refresh", 18) + " Tentar novamente",
        }),
      ),
    );
  };

  let g;
  let stats = null;
  try {
    g = await api.get("/relatorios/graficos", {
      dominio: state.dominio, meses: 6, ...filtrosAtivos(),
    });
    // Indicadores do antigo Dashboard, agora no topo (best-effort).
    stats = await api.get("/dashboard/stats", { dominio: state.dominio }).catch(() => null);
  } catch (e) {
    falhar(e.message);
    return;
  }

  // A montagem dos gráficos também pode falhar (dado inesperado). Sem este
  // try, o esqueleto de carregamento ficava na tela para sempre e sem aviso.
  try {
    const isTI = state.dominio === "ti";

    // `texto` é a versão curta (cabe na barra); `completo` vai no tooltip.
    const valorCategoria = (g.valor_categoria || []).map((d) => ({
      rotulo: d.rotulo,
      valor: d.valor,
      texto: fmtMoneyCurto(d.valor),
      completo: fmtMoney(d.valor),
    }));

    const cards = [
      chartCard("Ativos por status", "Situação atual do inventário", donut(g.status, { campo: "status" })),
      chartCard("Ativos por categoria", "Onde está concentrado o parque", barsH(g.categoria, { campo: "categoria" })),
      chartCard("Ativos por localização", "Distribuição física", barsH(g.localizacao, { campo: "localizacao" })),
      chartCard("Ativos por departamento", "Responsabilidade por área", barsH(g.departamento, { campo: "departamento" })),
      chartCard("Valor patrimonial por categoria", "Investimento por tipo de item", barsH(valorCategoria, { campo: "categoria" })),
      chartCard("Garantias a vencer", "Próximos 30, 60 e 90 dias", barsV(g.garantias, { campo: "garantia" })),
      chartCard("Movimentações por mês", "Entradas x saídas (últimos 6 meses)", linhaMensal(g.movimentacoes_mes)),
      chartCard("Manutenções por situação", "Ordens abertas, em andamento e concluídas", donut(g.manutencoes_status, { campo: "manutencao" })),
    ];

    if (isTI) {
      cards.push(chartCard("Sistemas operacionais", "Distribuição do parque de TI", barsH((g.extra || {}).por_so || [], { campo: "so" })));
      cards.push(chartCard("Memória RAM", "Capacidade instalada", barsH((g.extra || {}).por_ram || [], { campo: "ram" })));
    } else {
      cards.push(chartCard("Contador por impressora", "Volume de páginas impressas", barsH((g.extra || {}).contador_por_impressora || [], { campo: "contador" })));
      cards.push(chartCard("Suprimentos abaixo do mínimo", "Itens que precisam de reposição", barsH((g.extra || {}).suprimentos_baixos || [], { campo: "suprimento" })));
    }

    const grid = el("div", { class: "charts-grid" }, ...cards);

    // Um único listener para todos os gráficos: clicar abre a lista do item.
    grid.addEventListener("click", (ev) => {
      const alvo = ev.target.closest("[data-drill]");
      if (!alvo) return;
      abrirDrill(alvo.dataset.drill || "", alvo.dataset.rotulo || "");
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
    falhar(`Não foi possível montar os gráficos: ${e.message}`);
  }
}

// ---------------------------------------------------------------------------
// Exportação
// ---------------------------------------------------------------------------
function reportCard(title, desc, { buildUrl, inputs = [] }) {
  return el("div", { class: "card" },
    el("h3", { style: "margin:0 0 4px;font-size:15px" }, title),
    el("p", { class: "muted", style: "margin:0 0 14px;font-size:13px" }, desc),
    ...inputs,
    el("div", { class: "row", style: "gap:8px" },
      el("button", { class: "btn tonal small", onclick: () => download(buildUrl("csv"), `${title.toLowerCase().replace(/\s/g, "_")}.csv`) }, "Baixar CSV"),
      el("button", { class: "btn tonal small", onclick: () => download(buildUrl("pdf"), `${title.toLowerCase().replace(/\s/g, "_")}.pdf`) }, "Baixar PDF"),
    ),
  );
}

async function saveFilter() {
  const nome = el("input", { placeholder: "Nome do filtro" });
  const status = el("select", {}, el("option", { value: "" }, "Todos"), ...["estoque", "em_uso", "manutencao", "descartado"].map((s) => el("option", { value: s }, s)));
  dialog({
    title: "Salvar filtro de inventário",
    body: el("div", {},
      el("div", { class: "field" }, el("label", {}, "Nome"), nome),
      el("div", { class: "field" }, el("label", {}, "Status"), status),
    ),
    actions: [
      { label: "Cancelar", variant: "text" },
      { label: "Salvar", variant: "filled", onClick: async (close) => {
        if (!nome.value.trim()) { toast("Informe um nome"); return; }
        try {
          await api.post("/relatorios/filtros", { nome: nome.value.trim(), tipo: "inventario", filtros: { dominio: state.dominio, status: status.value } });
          close(); toast("Filtro salvo"); renderRelatorios(document.getElementById("view"));
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
}

async function filtrosSection(root) {
  const wrap = el("div", { class: "card mt" }, el("h3", { style: "margin:0 0 10px;font-size:15px" }, "Filtros salvos"));
  try {
    const filtros = await api.get("/relatorios/filtros");
    if (!filtros.length) wrap.append(el("p", { class: "muted", style: "margin:0" }, "Nenhum filtro salvo."));
    for (const f of filtros) {
      wrap.append(el("div", { class: "list-row" },
        el("div", { class: "list-main" },
          el("div", { class: "list-title" }, f.nome),
          el("div", { class: "list-sub" }, JSON.stringify(f.filtros || {})),
        ),
        el("div", { class: "row" },
          el("button", { class: "iconbtn", title: "Aplicar", onclick: () => { sessionStorage.setItem("filtro_status", f.filtros?.status || ""); ctx.navigate("ativos"); }, html: icon("check", 20) }),
          el("button", { class: "iconbtn", title: "Excluir", onclick: async () => {
            if (await confirmSheet("Excluir filtro", `Excluir ${f.nome}?`)) { await api.del(`/relatorios/filtros/${f.id}`); filtrosSection(root); }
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
  const invStatus = el("select", { class: "chip" }, el("option", { value: "" }, "Todos os status"), ...["estoque", "em_uso", "manutencao", "descartado", "emprestado", "reservado"].map((s) => el("option", { value: s }, s.replace(/_/g, " "))));
  const garDias = el("input", { type: "number", min: 1, max: 365, value: 90, class: "chip", style: "width:96px" });
  const movDe = el("input", { type: "date", class: "chip" });
  const movAte = el("input", { type: "date", class: "chip" });
  const cards = [
    reportCard("Inventário", "Lista de ativos do inventário atual.", {
      inputs: [invStatus],
      buildUrl: (f) => `${base}/inventario?dominio=${state.dominio}&status=${invStatus.value}&formato=${f}`,
    }),
    reportCard("Ativos por usuário", "Ativos atribuídos a colaboradores.", { buildUrl: (f) => `${base}/ativos-por-usuario?formato=${f}` }),
    reportCard("Movimentações", "Histórico por período.", {
      inputs: [el("div", { class: "row" }, movDe, movAte)],
      buildUrl: (f) => {
        const parametros = new URLSearchParams({ formato: f });
        if (movDe.value) parametros.set("data_inicio", new Date(movDe.value + "T00:00:00").toISOString());
        if (movAte.value) parametros.set("data_fim", new Date(movAte.value + "T23:59:59").toISOString());
        return `${base}/movimentacoes?${parametros}`;
      },
    }),
    reportCard("Manutenções", "Histórico completo de manutenções.", { buildUrl: (f) => `${base}/manutencoes?formato=${f}` }),
    reportCard("Garantias", "Garantias a vencer no período.", {
      inputs: [el("div", { class: "row" }, el("span", { class: "muted" }, "Dias:"), garDias)],
      buildUrl: (f) => `${base}/garantias?dias=${garDias.value || 90}&formato=${f}`,
    }),
  ];
  if (state.acessaTodasPlantas && !state.plantaAtiva) {
    cards.push(reportCard("Consumíveis abaixo do mínimo", "Itens com saldo abaixo do estoque mínimo.", {
      buildUrl: (f) => `${base}/consumiveis-minimo?dominio=${state.dominio}&formato=${f}`,
    }));
  }
  root.replaceChildren(
    el("div", { class: "rl-cab" }, el("div", {}, el("h2", { class: "rl-titulo" }, "Exportações em lista"),
      el("p", { class: "muted rl-meta" }, "As listas completas, direto em CSV ou PDF"))),
    el("div", { class: "charts-grid" }, ...cards),
    el("button", { class: "btn tonal mt", onclick: () => saveFilter(), html: icon("add", 18) + " Salvar filtro de inventário" }));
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
const DIAS_SEMANA = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"];

const ESPECIAIS = { visao: "Visão geral (gráficos)", arquivos: "Exportações em lista" };
let atual = { chave: "ativos_status", params: {}, salvoId: null };

const fmtNumero = (v) => Number(v).toLocaleString("pt-BR");
function fmtValor(col, v) {
  if (v === null || v === undefined || v === "") return "—";
  if (col.tipo === "moeda") return fmtMoney(v);
  if (col.tipo === "data") return new Date(String(v).slice(0, 10) + "T12:00").toLocaleDateString("pt-BR");
  if (col.tipo === "numero") return fmtNumero(v);
  return String(v);
}

function queryDe(params) {
  const q = { dominio: state.dominio };
  for (const [k, v] of Object.entries(params)) {
    if (Array.isArray(v) ? v.length : v) q[k] = Array.isArray(v) ? v.join(",") : v;
  }
  return q;
}

export async function renderRelatorios(root) {
  ctx.setTitle("Relatórios");
  ctx.setFab(null);
  let cat;
  try { cat = await api.get("/relatorios/catalogo"); }
  catch (e) {
    root.replaceChildren(el("h1", { class: "page-title" }, "Relatórios"), el("div", { class: "card" }, el("p", { class: "text-error" }, e.message)));
    return;
  }
  const todos = cat.grupos.flatMap((g) => g.relatorios);
  if (!ESPECIAIS[atual.chave] && !todos.some((r) => r.chave === atual.chave)) atual = { chave: todos[0]?.chave || "visao", params: {}, salvoId: null };

  let dados = null;
  const busca = el("input", { type: "search", placeholder: "Buscar relatório", "aria-label": "Buscar relatório" });
  const lista = el("nav", { class: "rl-lista", "aria-label": "Relatórios" });
  const palco = el("div", { class: "rl-palco" });
  const btnAgendar = el("button", { type: "button", class: "btn outline", html: icon("calendario", 18) + " Agendar envio", onclick: () => agendar() });
  const btnExportar = el("button", { type: "button", class: "btn filled", html: icon("download", 18) + " Exportar", onclick: (e) => menuExportar(e.currentTarget) });

  root.replaceChildren(
    el("div", { class: "ativos-topo row between wrap" },
      el("div", {}, el("h1", { class: "page-title" }, "Relatórios"),
        el("p", { class: "page-sub" }, "Monte, salve e agende relatórios do inventário")),
      el("div", { class: "ativos-topo-acoes" }, btnAgendar, btnExportar)),
    el("div", { class: "rl-layout" },
      el("aside", { class: "card rl-lado" }, el("label", { class: "ativos-busca rl-busca" }, el("span", { html: icon("search", 18) }), busca), lista),
      palco));
  busca.addEventListener("input", desenharLista);

  function item(chave, titulo, icone, { lado = null, params = {}, salvoId = null, excluir = null } = {}) {
    const ativo = atual.chave === chave && (salvoId ? atual.salvoId === salvoId : !atual.salvoId);
    return el("div", { class: `rl-item${ativo ? " ativo" : ""}` },
      el("button", { type: "button", class: "rl-item-btn", "aria-current": ativo ? "page" : null,
        onclick: () => { atual = { chave, params: structuredClone(params), salvoId }; desenharLista(); abrir(); } },
      el("span", { html: icon(icone, 19) }), el("span", { class: "rl-item-nome" }, titulo), lado ? el("span", { class: "rl-item-lado" }, lado) : null),
      excluir ? el("button", { type: "button", class: "rl-item-x", title: "Excluir", "aria-label": `Excluir ${titulo}`, html: icon("close", 15), onclick: excluir }) : null);
  }

  function desenharLista() {
    const q = busca.value.trim().toLowerCase();
    const casa = (t) => !q || t.toLowerCase().includes(q);
    const blocos = [];
    cat.grupos.forEach((g, i) => {
      const itens = g.relatorios.filter((r) => casa(r.titulo)).map((r) => item(r.chave, r.titulo, ICONE_RELATORIO[r.icone] || "relatorios"));
      if (i === 0 && casa(ESPECIAIS.visao)) itens.push(item("visao", ESPECIAIS.visao, "graficos"));
      if (itens.length) blocos.push(el("h3", { class: "rl-grupo" }, g.nome), ...itens);
    });
    if (casa(ESPECIAIS.arquivos)) blocos.push(el("h3", { class: "rl-grupo" }, "Arquivos"), item("arquivos", ESPECIAIS.arquivos, "download"));
    const salvos = cat.salvos.filter((s) => casa(s.nome));
    if (salvos.length) {
      blocos.push(el("h3", { class: "rl-grupo" }, "Meus relatórios"), ...salvos.map((s) => item(s.relatorio, s.nome, s.agenda ? "calendario" : "star", {
        lado: s.agenda ? abreviarAgenda(s.agenda.resumo) : "salvo", params: s.params, salvoId: s.id,
        excluir: async () => {
          if (!await confirmSheet("Excluir relatório salvo", `Excluir “${s.nome}”${s.agenda ? " e cancelar o envio agendado" : ""}?`)) return;
          try {
            await api.del(`/relatorios/filtros/${s.id}`);
            cat.salvos = cat.salvos.filter((x) => x.id !== s.id);
            if (atual.salvoId === s.id) atual.salvoId = null;
            desenharLista();
            toast("Relatório excluído");
          } catch (e) { mostrarErro(e); }
        },
      })));
    }
    lista.replaceChildren(...(blocos.length ? blocos : [el("p", { class: "muted rl-vazio" }, "Nenhum relatório com esse nome.")]));
  }

  const abreviarAgenda = (r) => (r || "").replace(/^toda (\w{3})\w*/, "toda $1.").replace(/^todo (\w{3})\w*/, "todo $1.").split(",")[0];
  const salvoAtual = () => cat.salvos.find((s) => s.id === atual.salvoId) || null;

  async function abrir() {
    const especial = !!ESPECIAIS[atual.chave];
    btnAgendar.style.display = btnExportar.style.display = especial ? "none" : "";
    if (atual.chave === "visao") {
      palco.replaceChildren(el("div", { class: "rl-cab" }, el("div", {}, el("h2", { class: "rl-titulo" }, ESPECIAIS.visao),
        el("p", { class: "muted rl-meta" }, `${state.dominioLabel} · indicadores e gráficos para leitura rápida`))));
      const box = el("div", {});
      palco.append(box);
      renderGraficos(box).catch((e) => box.replaceChildren(el("p", { class: "text-error" }, e.message)));
      return;
    }
    if (atual.chave === "arquivos") { await renderArquivos(palco); return; }
    palco.replaceChildren(el("section", { class: "card" }, skeleton(4)));
    try {
      dados = await api.get(`/relatorios/ver/${atual.chave}`, queryDe(atual.params));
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
      el("div", {}, el("h2", { class: "rl-titulo" }, salvo ? salvo.nome : d.titulo),
        el("p", { class: "muted rl-meta" }, [salvo ? d.titulo : null, "Gerado agora", `${fmtNumero(d.total)} ${d.unidade}`, `fonte: ${d.fonte}`].filter(Boolean).join(" · "))),
      el("div", { class: "rl-acoes" },
        el("button", { type: "button", class: "btn outline small", html: icon("star", 16) + (salvo ? " Salvar como" : " Salvar"), onclick: () => salvarComo() }),
        el("button", { type: "button", class: "btn outline small", html: icon("doc", 16) + " PDF", onclick: () => baixar("pdf") }),
        el("button", { type: "button", class: "btn outline small", html: icon("arquivo", 16) + " Excel", onclick: () => baixar("xlsx") })));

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
      const sel = el("select", { "aria-label": "Planta", onchange: () => {
        state.plantaAtiva = sel.value ? Number(sel.value) : null;
        const global = document.querySelector(".seletor-planta");
        if (global) global.value = sel.value;
        ctx.rerender();
      } }, el("option", { value: "" }, "Planta: todas"));
      api.get("/plantas/opcoes").then((ps) => {
        sel.append(...ps.map((x) => el("option", { value: x.id }, `Planta: ${x.nome || x.sigla}`)));
        sel.value = state.plantaAtiva ? String(state.plantaAtiva) : "";
      }).catch(() => {});
      linha.append(el("label", { class: "rl-chip ativo" }, sel, el("span", { html: icon("chevron", 14) })));
    } else {
      linha.append(el("span", { class: "rl-chip ativo" }, `Planta: ${d.planta}`));
    }
    const multi = (chave, rotulo, opcoes) => {
      const ids = p[chave] || [];
      if (ids.length) {
        const nomes = opcoes.filter((o) => ids.includes(o.id)).map((o) => o.nome).join(", ");
        linha.append(el("span", { class: "rl-chip ativo" },
          el("button", { type: "button", class: "rl-chip-btn", onclick: (e) => escolherVarios(e.currentTarget, rotulo, opcoes, chave) }, `${rotulo}: ${nomes}`),
          el("button", { type: "button", class: "rl-chip-x", "aria-label": `Tirar filtro de ${rotulo.toLowerCase()}`, html: icon("close", 14),
            onclick: () => { delete p[chave]; abrir(); } })));
      } else {
        linha.append(el("button", { type: "button", class: "rl-chip", html: icon("plus", 15) + " " + rotulo,
          onclick: (e) => escolherVarios(e.currentTarget, rotulo, opcoes, chave) }));
      }
    };
    if (d.filtros.includes("categoria")) multi("categorias", "Categoria", cat.opcoes.categorias);
    if (d.filtros.includes("departamento")) multi("departamentos", "Departamento", cat.opcoes.departamentos);
    if (d.filtros.includes("periodo")) {
      if (p.inicio || p.fim) {
        const f = (x) => x ? new Date(x + "T12:00").toLocaleDateString("pt-BR") : "…";
        linha.append(el("span", { class: "rl-chip ativo" },
          el("button", { type: "button", class: "rl-chip-btn", onclick: (e) => escolherPeriodo(e.currentTarget) }, `Período: ${f(p.inicio)} – ${f(p.fim)}`),
          el("button", { type: "button", class: "rl-chip-x", "aria-label": "Tirar o período", html: icon("close", 14),
            onclick: () => { delete p.inicio; delete p.fim; abrir(); } })));
      } else {
        linha.append(el("button", { type: "button", class: "rl-chip", html: icon("plus", 15) + " Período", onclick: (e) => escolherPeriodo(e.currentTarget) }));
      }
    }
    if (d.filtros.includes("dias")) {
      const padrao = d.chave === "contratos" ? 365 : 90;
      const sel = el("select", { "aria-label": "Janela", onchange: () => { p.dias = Number(sel.value); abrir(); } },
        ...[30, 60, 90, 180, 365].map((n) => el("option", { value: n }, `Próximos ${n} dias`)));
      sel.value = String(p.dias || padrao);
      linha.append(el("label", { class: "rl-chip ativo" }, sel, el("span", { html: icon("chevron", 14) })));
    }
    if (d.agrupamentos.length) {
      const sel = el("select", { "aria-label": "Agrupar por", onchange: () => { p.agrupar = sel.value; abrir(); } },
        ...d.agrupamentos.map(([k, r]) => el("option", { value: k }, r)));
      sel.value = d.agrupar;
      linha.append(el("label", { class: "rl-agrupar" }, el("span", { class: "muted" }, "Agrupar por"), sel));
    }
    return linha;
  }

  function popover(ancora, conteudo, aplicar) {
    document.querySelector(".rl-pop")?.remove();
    const pop = el("div", { class: "rl-pop card", role: "dialog" }, conteudo,
      el("div", { class: "rl-pop-acoes" },
        el("button", { type: "button", class: "btn text small", onclick: () => pop.remove() }, "Cancelar"),
        el("button", { type: "button", class: "btn filled small", onclick: () => { aplicar(); pop.remove(); abrir(); } }, "Aplicar")));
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
      ...(caixas.length ? caixas : [el("p", { class: "muted" }, "Nada cadastrado.")]))), () => {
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
    } }, `${dias} dias`);
    popover(ancora, el("div", {}, el("b", {}, "Período"),
      el("div", { class: "rl-pop-datas" }, el("label", {}, "De", ini), el("label", {}, "Até", fim)),
      el("div", { class: "rl-pop-atalhos" }, atalho(30), atalho(90), atalho(365))), () => {
      if (ini.value) atual.params.inicio = ini.value; else delete atual.params.inicio;
      if (fim.value) atual.params.fim = fim.value; else delete atual.params.fim;
    });
  }

  function composicao(c) {
    const total = c.itens.reduce((t, i) => t + i.valor, 0) || 1;
    const cor = (i, n) => COR[i.cor] || PALETA[n % PALETA.length];
    return el("div", { class: "rl-bloco" },
      el("h3", { class: "rl-secao" }, c.titulo),
      el("div", { class: "rl-pilha", role: "img", "aria-label": c.itens.map((i) => `${i.rotulo} ${i.valor}`).join(", ") },
        ...c.itens.map((i, n) => el("span", { style: `width:${(i.valor / total) * 100}%;background:${cor(i, n)}`, title: `${i.rotulo}: ${i.valor}` }))),
      el("div", { class: "rl-legenda" }, ...c.itens.map((i, n) => el("span", {},
        el("i", { style: `background:${cor(i, n)}` }), `${i.rotulo} ${fmtNumero(i.valor)}`))));
  }

  function destaques(lista) {
    return el("div", { class: "rl-bloco" }, el("h3", { class: "rl-secao" }, "Destaques"),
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
        : [el("p", { class: "muted" }, "Sem dados no período.")]));
  }

  function tabela() {
    const t = dados.tabela;
    const salvo = salvoAtual();
    if (!t.linhas.length) {
      return el("section", { class: "card rl-tabela-card" }, emptyState("relatorios", "Nada para mostrar", "Nenhum registro com estes filtros."));
    }
    const LIMITE = 200;
    const rodape = el("div", { class: "rl-rodape" },
      el("span", {}, t.linhas.length > LIMITE ? `${LIMITE} de ${t.linhas.length} linhas · exporte para ver tudo` : t.rodape),
      salvo?.agenda ? el("span", { class: "rl-agenda-nota", html: icon("calendario", 15) + " " +
        `Este relatório vai para ${salvo.agenda.destinatarios.map((u) => u.email).join(", ")} ${salvo.agenda.resumo}`.replace(/[<>&]/g, "") }) : null);
    return el("section", { class: "card rl-tabela-card" },
      el("div", { class: "table-wrap" }, el("table", { class: "data ativos-tabela rl-tabela" },
        el("thead", {}, el("tr", {}, ...t.colunas.map((c) => el("th", { class: c.tipo === "texto" || c.tipo === "data" ? "" : "num" }, c.rotulo)))),
        el("tbody", {}, ...t.linhas.slice(0, LIMITE).map((linha) => el("tr", {}, ...t.colunas.map((c) =>
          el("td", { class: [c.forte ? "forte" : "", c.tipo === "texto" || c.tipo === "data" ? "" : "num"].join(" ").trim() || null }, fmtValor(c, linha[c.chave])))))))),
      rodape);
  }

  // --- Ações ---------------------------------------------------------------
  async function baixar(formato) {
    const q = new URLSearchParams({ ...queryDe(atual.params), formato });
    const nome = `${(salvoAtual()?.nome || dados.titulo).toLowerCase().replace(/[^\p{L}\d]+/gu, "_")}.${formato}`;
    await download(`/relatorios/ver/${atual.chave}/arquivo?${q}`, nome);
  }

  function menuExportar(ancora) {
    if (!dados) return;
    document.querySelector(".rl-menu")?.remove();
    const menu = el("div", { class: "rl-menu card", role: "menu" },
      ...[["pdf", "PDF", "doc"], ["xlsx", "Excel (.xlsx)", "arquivo"], ["csv", "CSV", "download"]].map(([f, r, ic]) =>
        el("button", { type: "button", role: "menuitem", html: icon(ic, 17) + " " + r, onclick: () => { menu.remove(); baixar(f); } })));
    const r = ancora.getBoundingClientRect();
    menu.style.top = `${r.bottom + window.scrollY + 6}px`;
    menu.style.left = `${r.right + window.scrollX - 200}px`;
    document.body.append(menu);
    setTimeout(() => document.addEventListener("pointerdown", (e) => { if (!menu.contains(e.target)) menu.remove(); }, { once: true }), 0);
  }

  async function salvarComo(depois) {
    const nome = el("input", { type: "text", maxlength: "120", value: salvoAtual()?.nome || dados.titulo });
    dialog({
      title: "Salvar relatório",
      body: el("div", {}, el("p", { class: "muted", style: "margin-top:0" }, "Guarda este relatório com os filtros de agora em Meus relatórios."),
        el("div", { class: "field" }, el("label", {}, "Nome"), nome)),
      actions: [
        { label: "Cancelar", variant: "text" },
        { label: "Salvar", variant: "filled", onClick: async (close) => {
          if (!nome.value.trim()) { toast("Dê um nome ao relatório"); return; }
          try {
            const s = await api.post("/relatorios/salvos", { nome: nome.value.trim(), relatorio: atual.chave, params: queryParams() });
            cat.salvos.push(s);
            atual.salvoId = s.id;
            close();
            toast("Relatório salvo em Meus relatórios");
            desenharLista();
            desenharRelatorio();
            depois?.(s);
          } catch (e) { mostrarErro(e, "salvar o relatório"); }
        } },
      ],
    });
  }

  const queryParams = () => queryDe(atual.params);

  async function agendar() {
    if (!dados) return;
    const salvo = salvoAtual();
    if (!salvo) { salvarComo((s) => agendar(s)); return; }
    const ag = salvo.agenda;
    const dias = DIAS_SEMANA.map((rotulo, i) => {
      const c = el("input", { type: "checkbox", value: i });
      c.checked = ag ? ag.dias.includes(i) : i === 0;
      return el("label", { class: "rl-dia" }, c, rotulo);
    });
    const hora = el("input", { type: "time", value: ag?.hora || "08:00", required: "" });
    let escolhidos = new Set(ag ? ag.destinatarios.map((u) => u.id) : [state.user.id]);
    let destinos = el("p", { style: "margin:0" }, `Para você (${state.user.email || "sem e-mail"})`);
    if (cat.pode_agendar_outros) {
      destinos = el("div", { class: "rl-pop-lista" }, el("p", { class: "muted" }, "Carregando usuários…"));
      api.get("/usuarios").then((us) => {
        destinos.replaceChildren(...us.filter((u) => u.ativo !== false && u.email).map((u) => {
          const c = el("input", { type: "checkbox", value: u.id });
          c.checked = escolhidos.has(u.id);
          c.addEventListener("change", () => { if (c.checked) escolhidos.add(u.id); else escolhidos.delete(u.id); });
          return el("label", { class: "rl-pop-opcao" }, c, `${u.nome} · ${u.email}`);
        }));
      }).catch((e) => destinos.replaceChildren(el("p", { class: "text-error" }, e.message)));
    }
    const acoes = [{ label: "Cancelar", variant: "text" }];
    if (ag) acoes.push({ label: "Parar envio", variant: "text", onClick: async (close) => {
      try { Object.assign(salvo, await api.put(`/relatorios/salvos/${salvo.id}/agenda`)); close(); toast("Envio cancelado"); desenharLista(); desenharRelatorio(); }
      catch (e) { mostrarErro(e); }
    } });
    acoes.push({ label: "Agendar", variant: "filled", onClick: async (close) => {
      const marcados = dias.map((d) => d.querySelector("input")).filter((c) => c.checked).map((c) => Number(c.value));
      if (!marcados.length) { toast("Escolha ao menos um dia"); return; }
      if (!escolhidos.size) { toast("Escolha quem recebe"); return; }
      try {
        Object.assign(salvo, await api.put(`/relatorios/salvos/${salvo.id}/agenda`, { dias: marcados, hora: hora.value, destinatarios: [...escolhidos] }));
        close();
        toast(`Agendado: ${salvo.agenda.resumo}`);
        desenharLista();
        desenharRelatorio();
      } catch (e) { mostrarErro(e, "agendar o envio"); }
    } });
    dialog({
      title: `Agendar envio · ${salvo.nome}`,
      body: el("div", {},
        el("p", { class: "muted", style: "margin-top:0" }, "O relatório é gerado na hora do envio, com os filtros salvos, e vai por e-mail."),
        el("div", { class: "field" }, el("label", {}, "Dias"), el("div", { class: "rl-dias" }, ...dias)),
        el("div", { class: "field" }, el("label", {}, "Horário"), hora),
        el("div", { class: "field" }, el("label", {}, "Quem recebe"), destinos),
        ag?.ultimo_erro ? el("p", { class: "text-error" }, `Último envio falhou: ${ag.ultimo_erro}`) : null),
      actions: acoes,
    });
  }

  desenharLista();
  await abrir();
}
