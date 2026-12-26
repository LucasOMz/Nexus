/**
 * Monitor de impressoras — indicadores, abas e cartões com os níveis de toner.
 *
 * ## Escopo por unidade
 *
 * O técnico vê **o parque da sua planta**, e não o da empresa toda. Quem
 * decide isso é o backend (`Depends(planta_ativa)`, que já limita a consulta)
 * — a tela apenas mostra o que recebe. Filtrar aqui seria teatro: quem
 * chamasse a API direto veria tudo.
 *
 * ## O cartão
 *
 * ```
 * ┌───────────────────────────────────────────┐
 * │ [🖨] IMP-CSP-01                 ● Online  │
 * │      HP LaserJet M432                     │
 * │ ⌖ Central-SP · Recepção                   │
 * │ K ▓░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░    8%  │
 * │ Contador   Últimos 30 dias   Lido         │
 * │ 128.442    +3.210            há 4 min     │
 * │ ⚠ Toner preto em 8% · troca em ~2 dias    │
 * └───────────────────────────────────────────┘
 * ```
 *
 * Peças e coletor de resíduos ficam fora do cartão: aparecem no aviso quando
 * pedem troca e, por inteiro, nos detalhes.
 *
 * ## A atualização de 15 em 15 segundos
 *
 * A tela faz uma consulta às leituras persistidas para a planta visível.
 * O processo de coleta faz SNMP separadamente, conforme a política da planta.
 *
 * @module views/monitor_impressoras
 */
import { criarPartes } from "../em_partes.js";
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, emptyState, skeleton, fmtDate, mostrarErro } from "../ui.js";
import { LOCALE, LOCALE_NUMEROS, plural, t, tServidor } from "../idioma.js";

// Intervalo de atualização da tela com a última leitura persistida.
const INTERVALO_MS = 15000;
const CHAVE_VISAO = "nexus.monitor.visao";

// Guardado no módulo para poder ser cancelado ao sair da tela. Sem isto, cada
// visita ao monitor deixaria um temporizador rodando para sempre — e depois
// de dez visitas seriam dez temporizadores consultando o parque.
let temporizador = null;
let aoTrocarVisibilidade = null;
// Aba e busca sobrevivem à troca de tela, como na lista de ativos.
let abaAtual = "todas";
let buscaAtual = "";

export async function renderMonitor(root) {
  ctx.setTitle(t("Monitor de impressoras"));
  ctx.setFab(null);
  root.innerHTML = "";

  pararAtualizacao();
  const sessao = new AbortController();
  ctx.limpar = () => { sessao.abort(); pararAtualizacao(); };

  const caixa = el("div", {}, skeleton(4));
  root.append(
    el("div", { class: "ativos-topo row between wrap" },
      el("div", {}, el("h1", { class: "page-title" }, t("Monitor de impressoras")),
        el("p", { class: "page-sub", id: "mon-sub" }, t("Carregando…"))),
      el("div", { class: "row wrap ativos-topo-acoes" },
        state.isAdmin ? el("button", { class: "btn outline", type: "button",
          onclick: () => configurarAlertas(caixa), html: icon("settings", 18) + " " + t("Configurar") }) : null,
        state.podeEditar("monitor")
          ? el("button", { class: "btn filled", id: "mon-coletar", type: "button",
              onclick: () => coletarTodas(caixa), html: icon("refresh", 18) + " " + t("Coletar agora") })
          : null,
      ),
    ),
    caixa,
  );

  await carregar(caixa, sessao.signal);
  if (!sessao.signal.aborted && caixa.isConnected) ligarAtualizacao(caixa);
  // Link direto (vindo de um aviso): #/monitor?impressora=ID abre o detalhe.
  const pedida = Number(new URLSearchParams(location.hash.split("?")[1] || "").get("impressora"));
  if (pedida && !sessao.signal.aborted) {
    const nome = await api.get(`/ativos/${pedida}`).then((a) => a.patrimonio).catch(() => null);
    abrirMonitoramentoImpressora(pedida, nome, sessao.signal);
  }
}

async function configurarAlertas(caixa) {
  const rota = "/monitor/impressoras/configuracao-coleta";
  let plantas;
  try { plantas = await api.get("/plantas/opcoes"); }
  catch (e) { mostrarErro(e, t("carregar as plantas")); return; }
  if (!caixa.isConnected) return;

  const escopo = el("select", { id: "mon-escopo" }, el("option", { value: 0 }, t("Padrão geral")),
    ...plantas.map(p => el("option", { value: p.id }, p.nome)));
  const campos = el("div");
  const janela = dialog({
    title: t("Configuração do monitor"), wide: true,
    body: el("div", {}, el("div", { class: "field" }, el("label", { for: "mon-escopo" }, t("Aplicar em")), escopo), campos),
    actions: [{ label: t("Fechar") }],
  });
  escopo.addEventListener("change", carregarPolitica);
  await carregarPolitica();

  async function carregarPolitica() {
    const id = Number(escopo.value);
    const destino = rota + "?escopo=" + id;
    campos.replaceChildren(skeleton(3));
    try {
      const atual = await api.get(destino);
      if (!janela.overlay.isConnected || Number(escopo.value) !== id) return;
      montar(atual, id, destino);
    } catch (e) { campos.replaceChildren(el("p", { role: "alert" }, e.message)); }
  }

  function montar(atual, id, destino) {
    const politica = atual.politica;
    const herdar = el("input", { type: "checkbox" });
    herdar.checked = atual.herdar;
    const origem = el("p", { class: "muted" });
    const form = el("form");
    const grupo = el("fieldset", { style: "border:0;padding:0;margin:0;min-width:0" });
    const inputs = {};
    function caixaOpcao(chave, rotulo) {
      const campo = el("input", { type: "checkbox" });
      campo.checked = politica[chave];
      inputs[chave] = campo;
      grupo.append(el("label", { class: "row", style: "gap:8px" }, campo, rotulo));
    }
    function numero(chave, rotulo, min, max) {
      const campo = el("input", { id: "mon-" + chave, type: "number", min, max, step: 1, required: true, value: politica[chave] });
      inputs[chave] = campo;
      grupo.append(el("div", { class: "field" }, el("label", { for: campo.id }, rotulo), campo));
    }
    caixaOpcao("coleta_ativa", t("Coletar automaticamente"));
    numero("intervalo_minutos", t("Intervalo por impressora (minutos)"), 1, 1440);
    if (!id) numero("maximo_servidor", t("Coletas simultâneas no servidor"), 1, 16);
    numero("simultaneas", t("Coletas simultâneas por planta"), 1, 16);
    numero("timeout_segundos", t("Tempo de espera SNMP (segundos)"), 1, 10);
    numero("retentativas", t("Retentativas SNMP por consulta"), 0, 2);
    numero("recuo_maximo", t("Multiplicador máximo do intervalo após falhas"), 1, 32);
    numero("percentual", t("Limite do alerta (%)"), 0, 100);
    caixaOpcao("alertar_pecas", t("Alertar por vida útil baixa de peças"));
    numero("amostra_horas", t("Intervalo entre amostras do histórico (horas, 0 desliga amostras)"), 0, 168);
    numero("retencao_dias", t("Retenção do histórico (dias)"), 1, 3650);
    grupo.append(el("p", { class: "muted" }, t("Quem recebe por e-mail fica na ficha de cada impressora, em Avisos por e-mail. Falhas seguidas espaçam novas tentativas. O limite do servidor vale para todas as plantas.")));
    function sincronizarCampos() {
      grupo.disabled = id !== 0 && herdar.checked;
      origem.textContent = !id ? t("Política padrão do servidor")
        : herdar.checked ? t("Configuração herdada do padrão geral") : t("Configuração própria desta planta");
    }
    herdar.addEventListener("change", sincronizarCampos);
    sincronizarCampos();
    const salvar = el("button", { type: "submit", class: "btn filled" }, t("Salvar configuração"));
    if (id) form.append(el("label", { class: "row", style: "gap:8px" }, herdar, t("Herdar padrão geral")));
    form.append(origem, grupo, salvar);
    form.addEventListener("submit", async evento => {
      evento.preventDefault();
      const valores = { ...politica };
      for (const [chave, input] of Object.entries(inputs)) {
        valores[chave] = input.type === "checkbox" ? input.checked : input.valueAsNumber;
      }
      salvar.disabled = escopo.disabled = true;
      try {
        const resposta = await api.put(destino, { herdar: herdar.checked, politica: valores });
        if (janela.overlay.isConnected) montar(resposta, id, destino);
        toast(t("Configuração do monitor salva"));
        await atualizarAposAcao(caixa);
      } catch (e) { mostrarErro(e, t("salvar a configuração do monitor")); }
      finally { salvar.disabled = escopo.disabled = false; }
    });
    campos.replaceChildren(form);
  }
}

/** Cancela o temporizador e o observador de visibilidade da tela anterior. */
function pararAtualizacao() {
  if (temporizador) { clearInterval(temporizador); temporizador = null; }
  if (aoTrocarVisibilidade) {
    document.removeEventListener("visibilitychange", aoTrocarVisibilidade);
    aoTrocarVisibilidade = null;
  }
}

function ligarAtualizacao(caixa) {
  const bate = async () => {
    // Aba escondida: não consulta. Ver o comentário no topo do arquivo.
    if (document.hidden) return;
    await relerSuprimentos(caixa);
  };

  temporizador = setInterval(bate, INTERVALO_MS);

  // Ao voltar para a aba, atualiza na hora — esperar até 15s para ver o dado
  // de uma tela que acabou de reaparecer parece travado.
  aoTrocarVisibilidade = () => { if (!document.hidden) bate(); };
  document.addEventListener("visibilitychange", aoTrocarVisibilidade);
}

// ---------------------------------------------------------------------------
// Carga principal
// ---------------------------------------------------------------------------
async function carregar(caixa, signal) {
  let d;
  try {
    d = await api.get("/monitor/impressoras");
  } catch (e) {
    caixa.replaceChildren(el("p", { class: "text-error" }, e.message));
    return;
  }
  if (signal.aborted) return;
  caixa.replaceChildren();

  if (!d.snmp_disponivel) {
    caixa.append(el("div", { class: "recado erro", style: "margin-bottom:16px" },
      el("b", {}, t("A leitura por SNMP não está disponível neste servidor.")),
      el("div", { style: "margin-top:6px" },
        t("Falta a biblioteca pysnmp. Enquanto isso, o contador só pode ser informado à mão e os níveis de toner não são lidos."))));
  }

  const monitor = { dados: d, leituras: null, signal, desenhar: () => {} };
  caixa._monitor = monitor;
  if (!d.itens?.length) {
    escreverSubtitulo(monitor);
    caixa.append(emptyState("print", t("Nenhuma impressora"),
      t("Cadastre impressoras no inventário de impressoras para monitorá-las. Se elas existem noutra unidade, troque a unidade no topo da tela.")));
    return;
  }

  const indicadores = el("div", { class: "mon-kpis" });
  const abas = el("div", { class: "ativos-abas mon-abas", role: "tablist", "aria-label": t("Situação das impressoras") });
  const campoBusca = el("input", { type: "search", placeholder: t("Nome, IP ou local"), "aria-label": t("Buscar impressora"), value: buscaAtual });
  const botoesVisao = [["cards", "cartoes", t("Cards")], ["lista", "lista", t("Lista")]].map(([valor, icone, rotulo]) =>
    [valor, el("button", { type: "button", class: "mon-visao-botao", "data-visao": valor,
      onclick: () => { localStorage.setItem(CHAVE_VISAO, valor); desenhar(); },
      html: icon(icone, 16) + " " + rotulo })]);
  const resultado = el("div", { class: "mon-resultado" });
  caixa.append(
    indicadores,
    el("div", { class: "mon-barra" }, abas,
      el("div", { class: "mon-barra-direita" },
        el("label", { class: "ativos-busca mon-busca" }, el("span", { html: icon("search", 18) }), campoBusca),
        el("div", { class: "mon-visao", role: "group", "aria-label": t("Forma de exibição") }, ...botoesVisao.map(([, b]) => b)))),
    resultado,
  );
  campoBusca.addEventListener("input", () => { buscaAtual = campoBusca.value; desenharResultado(); });

  let impressoras = [];
  function desenhar() {
    impressoras = d.itens.map(p => situacao(p, monitor.leituras?.[p.ativo_id]));
    escreverSubtitulo(monitor);
    desenharIndicadores(indicadores, impressoras, d, Boolean(monitor.leituras));
    desenharAbas();
    const visao = localStorage.getItem(CHAVE_VISAO) === "lista" ? "lista" : "cards";
    for (const [valor, botao] of botoesVisao) botao.setAttribute("aria-pressed", String(valor === visao));
    desenharResultado();
  }
  monitor.desenhar = desenhar;

  function desenharAbas() {
    const contagem = {
      todas: impressoras.length,
      alerta: impressoras.filter(i => i.alertas.length).length,
      sem_resposta: impressoras.filter(i => i.chave === "sem_resposta").length,
      sem_ip: impressoras.filter(i => i.chave === "sem_ip").length,
    };
    const opcoes = [["todas", t("Todas")], ["alerta", t("Com alerta")], ["sem_resposta", t("Sem resposta")]];
    // Sem IP só aparece quando existe: num parque todo cadastrado é ruído.
    if (contagem.sem_ip || abaAtual === "sem_ip") opcoes.push(["sem_ip", t("Sem IP")]);
    if (!opcoes.some(([chave]) => chave === abaAtual)) abaAtual = "todas";
    abas.replaceChildren(...opcoes.map(([chave, rotulo]) => el("button", {
      type: "button", role: "tab", class: "ativos-aba" + (abaAtual === chave ? " ativa" : ""),
      "aria-selected": String(abaAtual === chave),
      onclick: () => { abaAtual = chave; desenharAbas(); desenharResultado(); },
    }, rotulo, el("span", { class: "ativos-aba-qtd" }, String(contagem[chave])))));
  }

  const partes = criarPartes(() => desenharResultado());
  function desenharResultado() {
    const consulta = normalizarBusca(buscaAtual);
    const visiveis = impressoras.filter(i =>
      (abaAtual === "todas" || (abaAtual === "alerta" ? i.alertas.length > 0 : i.chave === abaAtual))
      && (!consulta || i.termos.includes(consulta)));
    const focado = document.activeElement?.closest?.("[data-impressora]")?.dataset.impressora;
    if (!visiveis.length) {
      resultado.replaceChildren(el("p", { class: "muted mon-vazio", role: "status" },
        t("Nenhuma impressora corresponde aos filtros.")));
      return;
    }
    const abrir = i => abrirMonitoramentoImpressora(i.p.ativo_id, i.p.patrimonio || i.p.endereco, signal);
    const naTela = partes.recortar(visiveis, abaAtual + "|" + consulta);
    resultado.replaceChildren(...[localStorage.getItem(CHAVE_VISAO) === "lista"
      ? tabela(naTela, abrir)
      : el("div", { class: "mon-grade" }, ...naTela.map(i => cartao(i, abrir))), partes.mais(visiveis)].filter(Boolean));
    if (focado) resultado.querySelector(`[data-impressora="${focado}"]`)?.focus({ preventScroll: true });
  }

  desenhar();
  // A primeira leitura dos níveis vem logo depois de pintar os cartões —
  // assim a tela aparece rápido e os níveis preenchem em seguida.
  relerSuprimentos(caixa);
}

function normalizarBusca(valor) {
  return valor.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase().trim();
}

/** O que a tela precisa saber de uma impressora, juntando cadastro e última leitura. */
function situacao(p, leitura) {
  const comunicacao = leitura?.comunicacao;
  const [chave, rotulo, tom] = !p.com_snmp ? ["sem_ip", t("Sem IP"), "neutro"]
    : leitura?.fila ? ["fila", leitura.fila === "coletando" ? t("Coletando") : t("Na fila"), "info"]
    : comunicacao === "online" ? ["online", t("Online"), "ok"]
    : comunicacao === "sem_resposta" ? ["sem_resposta", t("Sem resposta"), "erro"]
    : ["indisponivel", "falha_na_consulta"].includes(comunicacao) ? ["falha", t("Falha SNMP"), "aviso"]
    : ["aguardando", leitura ? t("Aguardando") : t("Lendo…"), "neutro"];
  const local = [p.planta, p.local || p.departamento].filter(Boolean).join(" · ");
  return {
    p, leitura, chave, rotulo, tom, local,
    alertas: leitura?.alertas || [],
    termos: normalizarBusca([p.patrimonio, p.marca, p.modelo, p.endereco, p.planta, p.local, p.departamento]
      .filter(Boolean).join(" ")),
  };
}

function escreverSubtitulo(monitor) {
  const sub = document.getElementById("mon-sub");
  if (!sub) return;
  const d = monitor.dados;
  const partes = [plural(d.total ?? 0, "{n} impressora", "{n} impressoras")];
  const intervalos = d.coleta?.intervalos || [];
  if (!d.coleta?.ativa) partes.push(t("coleta automática desligada"));
  else if (intervalos.length === 1) partes.push(t("coleta automática a cada {n} min", { n: intervalos[0] }));
  else if (intervalos.length) partes.push(t("coleta automática a cada {intervalos} a {intervalos2} min", { intervalos: intervalos[0], intervalos2: intervalos.at(-1) }));
  const ultima = Object.values(monitor.leituras || {}).map(l => l?.verificado_em).filter(Boolean)
    .map(v => new Date(v)).sort((a, b) => b - a)[0];
  if (ultima) partes.push(t("última {quando}", { quando: haQuanto(ultima) }));
  sub.textContent = partes.join(" · ");
}

function desenharIndicadores(caixa, impressoras, d, lido) {
  const online = impressoras.filter(i => i.chave === "online").length;
  const semResposta = impressoras.filter(i => i.chave === "sem_resposta").length;
  const semIp = impressoras.filter(i => i.chave === "sem_ip").length;
  const comAlerta = impressoras.filter(i => i.alertas.length);
  const criticas = comAlerta.filter(i => i.alertas.some(a => a.gravidade === "alta")).length;
  const limites = [...new Set(comAlerta.map(i => i.leitura?.limite_alerta).filter(v => v != null))];
  const emAtencao = comAlerta.length - criticas;

  const cartoes = [
    indicador(t("Online"), lido ? [String(online), el("span", { class: "mon-kpi-total" }, " / " + impressoras.length)] : "—",
      [t("{n} sem resposta", { n: semResposta }), semIp ? ` · ${t("{n} sem IP", { n: semIp })}` : ""].join("")),
    indicador(t("Suprimentos em alerta"), lido ? String(comAlerta.length) : "—",
      !comAlerta.length ? t("Nenhum suprimento abaixo do limite")
        : [criticas ? el("span", { class: "ativos-erro" }, plural(criticas, "{n} crítico", "{n} críticos")) : null,
          criticas && emAtencao ? " · " : "",
          emAtencao ? (limites.length === 1 ? t("{emAtencao} abaixo de {limites}%", { emAtencao, limites: limites[0] }) : t("{emAtencao} em atenção", { emAtencao })) : ""],
      comAlerta.length ? "aviso" : ""),
    indicador(t("Páginas no mês"), inteiro(d.paginas_mes || 0),
      d.variacao_mes == null ? t("Sem leitura do mês anterior para comparar")
        : [el("span", { class: d.variacao_mes <= 0 ? "mon-queda" : "ativos-aviso" },
          (d.variacao_mes > 0 ? "+" : d.variacao_mes < 0 ? "−" : "") + Math.abs(d.variacao_mes).toLocaleString(LOCALE_NUMEROS) + "%"),
          " " + t("que no mesmo período do mês passado")]),
  ];
  // Custo é dado do financeiro: quem não tem o módulo não vê o cartão.
  if (state.podeModulo("financeiro")) {
    const custo = d.custo_pagina_locadas;
    cartoes.push(indicador(t("Custo por página"),
      custo ? custo.valor.toLocaleString(LOCALE_NUMEROS, { style: "currency", currency: "BRL", minimumFractionDigits: 3, maximumFractionDigits: 3 }) : "—",
      custo ? plural(custo.impressoras, "Média da impressora locada", "Média das {n} impressoras locadas") + " · " + t("30 dias")
        : t("Sem locadas com contrato e contador lido")));
  }
  caixa.classList.toggle("tres", cartoes.length === 3);
  caixa.replaceChildren(...cartoes);
}

function indicador(rotulo, valor, sub, tom = "") {
  return el("div", { class: "card mon-kpi " + tom },
    el("div", { class: "mon-kpi-rotulo" }, rotulo),
    el("div", { class: "mon-kpi-valor" }, ...[valor].flat()),
    el("div", { class: "mon-kpi-sub" }, ...[sub].flat().filter(v => v !== null && v !== "")));
}

// ---------------------------------------------------------------------------
// O cartão e a lista
// ---------------------------------------------------------------------------
const NOMES_COR = { C: "ciano", M: "magenta", Y: "amarelo", K: "preto" };
const LETRA_COR = { cyan: "C", ciano: "C", magenta: "M", yellow: "Y", amarelo: "Y", black: "K", preto: "K" };

/** Toner e tinta, na ordem C, M, Y, K. Peças e resíduos ficam nos detalhes. */
function toners(leitura) {
  const ordem = { C: 0, M: 1, Y: 2, K: 3 };
  return separarSuprimentos(leitura?.suprimentos || []).suprimentos
    .filter(s => s.categoria !== "residuos")
    .map(s => ({ ...s, letra: LETRA_COR[corDoSuprimento(normalizarBusca(s.descricao || ""))] }))
    .sort((a, b) => (ordem[a.letra] ?? 9) - (ordem[b.letra] ?? 9));
}

function tomDoSuprimento(s) {
  return ["critico", "vazio"].includes(s.situacao) ? "erro" : s.situacao === "atencao" ? "aviso" : "";
}

function linhaToner(s) {
  const pct = s.percentual;
  const tom = tomDoSuprimento(s);
  const cor = s.letra ? coresToner[NOMES_COR[s.letra]] : null;
  return el("div", { class: "mon-toner", title: s.descricao || "" },
    el("span", { class: "mon-toner-letra" }, s.letra || (s.descricao || "?").slice(0, 1).toUpperCase()),
    el("div", { class: "mon-toner-barra" },
      // O preto ganha classe própria: a cor dele precisa mudar no tema escuro.
      pct != null ? el("span", { class: tom ? "tom-" + tom : s.letra === "K" ? "toner-k" : "",
        style: `width:${Math.max(0, Math.min(100, pct))}%` + (cor && !tom && s.letra !== "K" ? `;background:${cor}` : "") }) : null),
    el("b", { class: tom ? "ativos-" + tom : "" }, pct != null ? Math.round(pct) + "%" : "—"));
}

/** O aviso do rodapé do cartão: o problema mais urgente, em uma linha. */
function aviso(i) {
  if (i.chave === "sem_resposta") {
    const desde = i.leitura?.ultimo_sucesso_em;
    return ["erro", desde ? t("Não responde desde {desde}", { desde: horaOuData(desde) }) : t("Não respondeu a nenhuma coleta")];
  }
  const [alerta, ...outros] = i.alertas;
  if (!alerta) return null;
  const letra = LETRA_COR[corDoSuprimento(normalizarBusca(alerta.descricao || ""))];
  const nome = alerta.categoria === "toner" && letra ? t("Toner {cor}", { cor: t(NOMES_COR[letra]) })
    : alerta.categoria === "tinta" && letra ? t("Tinta {cor}", { cor: t(NOMES_COR[letra]) }) : alerta.descricao;
  let texto = alerta.categoria === "residuos" ? tServidor(alerta.mensagem).replace(/\.$/, "")
    : alerta.percentual != null ? t("{nome} em {pct}%", { nome, pct: alerta.percentual }) : tServidor(alerta.mensagem);
  const est = alerta.estimativa;
  if (est?.aplicavel) texto += est.dias_restantes < 1 ? " · " + t("acaba hoje") : " · " + plural(est.dias_restantes, "troca em ~{n} dia", "troca em ~{n} dias");
  if (outros.length) texto += " · " + plural(outros.length, "+{n} alerta", "+{n} alertas");
  return [alerta.gravidade === "alta" ? "erro" : "aviso", texto.charAt(0).toUpperCase() + texto.slice(1)];
}

function contadorAtual(p) {
  const valor = p.ultima_leitura ?? p.contador_cadastro;
  return valor != null ? inteiro(valor) : "—";
}

function trintaDias(p) {
  return p.paginas_30_dias != null ? "+" + inteiro(p.paginas_30_dias) : "—";
}

function lidoEm(i) {
  const quando = i.leitura?.ultimo_sucesso_em || i.leitura?.verificado_em;
  return quando ? haQuanto(new Date(quando)) : "—";
}

function badge(i) {
  return el("span", { class: "badge mon-badge " + i.tom }, el("span", { class: "dot" }), i.rotulo);
}

function abrirComTeclado(abrir) {
  return ev => {
    if (ev.target !== ev.currentTarget || ![t("Enter"), " "].includes(ev.key)) return;
    ev.preventDefault();
    abrir();
  };
}

function cartao(i, abrir) {
  const p = i.p;
  const lista = toners(i.leitura);
  const recado = aviso(i);
  const abrirEste = () => abrir(i);
  return el("article", {
    class: "card mon-card" + (i.chave === "sem_resposta" ? " off" : ""), tabindex: 0, role: "button",
    "data-impressora": p.ativo_id, "aria-label": t("{patrimonio} · {rotulo}. Abrir detalhes", { patrimonio: p.patrimonio || t("Impressora"), rotulo: i.rotulo }),
    onclick: abrirEste, onkeydown: abrirComTeclado(abrirEste),
  },
    el("div", { class: "mon-card-topo" },
      el("span", { class: "mon-card-icone", html: icon("printerMonitor", 20) }),
      el("div", { class: "mon-card-nome" },
        el("b", {}, p.patrimonio || t("Ativo #{ativo_id}", { ativo_id: p.ativo_id })),
        el("span", {}, [p.marca, p.modelo].filter(Boolean).join(" ") || t("Sem modelo"))),
      badge(i)),
    el("div", { class: "mon-card-local" }, el("span", { html: icon("mapPin", 15) }),
      i.local || (p.endereco ? p.endereco : t("Sem local cadastrado"))),
    el("div", { class: "mon-toners" },
      ...(lista.length ? lista.map(linhaToner) : [el("span", { class: "muted mon-sem-nivel" },
        !p.com_snmp ? t("Sem IP ou hostname — não há como ler os níveis.")
          : !i.leitura ? t("Lendo níveis…")
          : i.leitura.verificado_em ? t("A impressora não informou os níveis.") : t("Aguardando primeira coleta."))])),
    el("div", { class: "mon-card-rodape" },
      el("div", {}, el("span", {}, t("Contador")), el("b", {}, contadorAtual(p))),
      el("div", {}, el("span", {}, t("Últimos 30 dias")), el("b", {}, trintaDias(p))),
      el("div", {}, el("span", {}, t("Lido")), el("b", {}, lidoEm(i)))),
    recado ? el("div", { class: "mon-aviso " + recado[0] }, el("span", { html: icon("reporte", 16) }), recado[1]) : null,
  );
}

function tabela(impressoras, abrir) {
  return el("div", { class: "card ativos-tabela-caixa mon-tabela-caixa" },
    el("table", { class: "data ativos-tabela mon-tabela" },
      el("thead", {}, el("tr", {}, ...[t("Impressora"), t("Local"), t("Situação"), t("Suprimentos"), t("Contador"), t("30 dias"), t("Lido")]
        .map(cabecalho => el("th", {}, cabecalho)))),
      el("tbody", {}, ...impressoras.map(i => {
        const recado = aviso(i);
        const abrirEste = () => abrir(i);
        return el("tr", { tabindex: 0, "data-impressora": i.p.ativo_id, onclick: abrirEste, onkeydown: abrirComTeclado(abrirEste) },
          el("td", {}, el("b", {}, i.p.patrimonio || t("Ativo #{ativo_id}", { ativo_id: i.p.ativo_id })),
            el("div", { class: "muted mon-tabela-sub" }, [i.p.marca, i.p.modelo].filter(Boolean).join(" ") || t("Sem modelo"))),
          el("td", {}, i.local || "—"),
          el("td", {}, badge(i), recado ? el("div", { class: "mon-tabela-aviso ativos-" + recado[0] }, recado[1]) : null),
          el("td", {}, el("div", { class: "mon-tabela-toners" }, ...toners(i.leitura).map(s =>
            el("span", { class: tomDoSuprimento(s) ? "ativos-" + tomDoSuprimento(s) : "", title: s.descricao || "" },
              (s.letra || "?") + " " + (s.percentual != null ? Math.round(s.percentual) + "%" : "—"))))),
          el("td", { class: "num" }, contadorAtual(i.p)),
          el("td", { class: "num" }, trintaDias(i.p)),
          el("td", {}, lidoEm(i)));
      }))));
}

function haQuanto(data) {
  const minutos = Math.max(0, Math.round((Date.now() - data.getTime()) / 60000));
  if (minutos < 1) return t("agora há pouco");
  if (minutos < 60) return t("há {n} min", { n: minutos });
  const horas = Math.round(minutos / 60);
  if (horas < 24) return t("há {n} h", { n: horas });
  const dias = Math.round(horas / 24);
  return plural(dias, "há {n} dia", "há {n} dias");
}

function horaOuData(valor) {
  const data = new Date(valor);
  const hora = data.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
  return data.toDateString() === new Date().toDateString() ? hora
    : data.toLocaleDateString(LOCALE, { day: "2-digit", month: "2-digit" }) + " " + hora;
}

function atualizarAposAcao(caixa) {
  if (caixa.dataset.lendo) caixa.dataset.relerAoTerminar = "true";
  else return relerSuprimentos(caixa);
}

// ---------------------------------------------------------------------------
// As leituras — a parte que se atualiza sozinha
// ---------------------------------------------------------------------------
async function relerSuprimentos(caixa) {
  const monitor = caixa._monitor;
  if (!monitor || !monitor.dados.itens?.length || caixa.dataset.lendo || !caixa.isConnected || document.hidden) return;
  caixa.dataset.lendo = "true";
  try {
    const leituras = await api.get("/monitor/impressoras/leituras");
    if (!caixa.isConnected || monitor.signal.aborted) return;
    monitor.leituras = leituras;
    monitor.desenhar();
  } catch (e) {
    const sub = document.getElementById("mon-sub");
    if (sub?.isConnected && !monitor.leituras) sub.textContent = t("Leituras indisponíveis: {motivo}", { motivo: tServidor(e.message) });
  } finally {
    delete caixa.dataset.lendo;
    if (caixa.dataset.relerAoTerminar) {
      delete caixa.dataset.relerAoTerminar;
      void relerSuprimentos(caixa);
    }
  }
}

const coresToner = {
  cyan: "#007ea5", ciano: "#007ea5", magenta: "#c12474", yellow: "#b68100",
  amarelo: "#b68100", black: "#34403b", preto: "#34403b",
};

/** A letra (C, M, Y, K) e a cor de um toner, pelo nome que a impressora informa. */
export function corDoToner(nome) {
  const cor = corDoSuprimento(normalizarBusca(nome || ""));
  return { letra: LETRA_COR[cor] || null, cor: coresToner[cor] || null };
}

function corDoSuprimento(descricao) {
  return descricao.match(/\b(cyan|ciano|magenta|yellow|amarelo|black|preto)\b/)?.[0];
}

function separarSuprimentos(itens) {
  const suprimentos = [];
  const pecas = [];
  for (const item of itens) (item.categoria === "peca" ? pecas : suprimentos).push(item);
  return { suprimentos, pecas };
}

function grupoPecas(pecas, linhas, avisos = null) {
  const alertas = pecas.filter(s => ["atencao", "critico", "vazio"].includes(s.situacao)).length;
  return el("details", { class: "mon-pecas" },
    el("summary", {}, t("Peças"), el("span", { class: "muted mon-pecas-contagem" }, String(pecas.length)),
      alertas ? el("span", { class: "mon-sup-pct aviso" }, plural(alertas, "{n} alerta", "{n} alertas")) : null),
    el("div", { class: "mon-pecas-corpo" }, avisos,
      el("div", { class: "mon-suprimentos" }, ...linhas)));
}

/**
 * Uma linha de suprimento: nome, barra e porcentagem.
 *
 * A cor da barra vem da **situação** informada pelo backend, não do
 * percentual. Algumas impressoras devolvem 100% quando o cartucho é novo e
 * outras usam a mesma faixa para "desconhecido" — quem decide o que é crítico
 * é a regra do servidor, aplicada uma vez, e não uma conta refeita aqui.
 */
export function barraSuprimento(s) {
  const pct = s.percentual;
  const tom = s.situacao === "ok" ? "ok"
    : s.situacao === "atencao" ? "aviso"
    : ["critico", "vazio"].includes(s.situacao) ? "erro" : "info";

  const descricao = normalizarBusca(s.descricao || "");
  const cor = s.categoria === "residuos" ? null : corDoSuprimento(descricao);
  return el("div", { class: "mon-sup", style: cor ? `--monitor-toner: ${coresToner[cor]}` : null },
    el("div", { class: "mon-sup-topo" },
      el("span", { class: "mon-sup-nome", title: [s.descricao, s.observado_em ? fmtDate(s.observado_em, true) : ""].filter(Boolean).join(" · ") },
        s.descricao || t("Suprimento {indice}", { indice: s.indice })),
      el("span", { class: `mon-sup-pct ${tom}` },
        pct != null ? `${Math.round(pct)}%${s.categoria === "residuos" ? " " + t("livre") : ""}` : "—")),
    el("div", { class: "progresso mon-sup-barra" },
      pct != null
        ? el("div", { class: `progresso-barra ${tom}`, style: `width:${Math.max(0, Math.min(100, pct))}%` })
        : null),
  );
}

// ---------------------------------------------------------------------------
// Detalhes — os dados do SNMP separados por categoria
// ---------------------------------------------------------------------------
export function consultarSituacaoImpressora(ativoId) {
  return api.get(`/monitor/impressoras/${ativoId}/situacao?armazenada=true`);
}

export function abrirMonitoramentoImpressora(ativoId, nome, signal, leituraInicial = null) {
  if (signal?.aborted) return;
  const focoAnterior = document.activeElement;
  const titulo = t("Monitoramento") + " · " + (nome || t("Ativo #{ativoId}", { ativoId }));
  const status = el("p", { class: "muted", role: "status" });
  const dados = el("div");
  const atualizar = el("button", { class: "btn tonal", type: "button", onclick: pedirColeta }, t("Coletar agora"));
  const janela = dialog({
    title: titulo,
    wide: true,
    body: el("div", {}, status, dados),
    actions: [...(state.podeEditar("monitor") ? [{ elemento: atualizar }] : []), { label: t("Fechar"), onClick: fechar }],
  });
  janela.dlg.setAttribute("role", "dialog");
  janela.dlg.setAttribute("aria-label", titulo);
  janela.dlg.tabIndex = -1;
  janela.dlg.focus();
  signal?.addEventListener("abort", fechar, { once: true });
  janela.overlay.addEventListener("click", ev => { if (ev.target === janela.overlay) fechar(); });
  janela.dlg.addEventListener("keydown", ev => {
    if (ev.key === "Escape") fechar();
  });
  let consultaPendente;
  let consultando = false;
  let ultimaLeitura;
  function aoExibir() { if (!document.hidden) void consultar(); }
  document.addEventListener("visibilitychange", aoExibir);
  consultar();

  async function pedirColeta() {
    atualizar.disabled = true;
    try {
      await api.post("/monitor/impressoras/fila", { ativo_id: ativoId });
      await consultar();
    } catch (e) {
      if (janela.overlay.isConnected) status.textContent = e.message;
      atualizar.disabled = false;
    }
  }

  function fechar() {
    clearTimeout(consultaPendente);
    document.removeEventListener("visibilitychange", aoExibir);
    signal?.removeEventListener("abort", fechar);
    janela.close();
    if (!signal?.aborted && focoAnterior?.isConnected) focoAnterior.focus();
  }

  async function consultar() {
    if (!janela.overlay.isConnected || consultando) return;
    clearTimeout(consultaPendente);
    if (document.hidden) return;
    consultando = true;
    atualizar.disabled = true;
    if (!dados.childElementCount) status.textContent = t("Carregando leitura…");
    let proximoIntervalo = INTERVALO_MS;
    try {
      const pedido = leituraInicial || consultarSituacaoImpressora(ativoId);
      leituraInicial = null;
      const leitura = await pedido;
      if (!janela.overlay.isConnected) return;
      const [tom, mensagem] = comunicacaoImpressora[leitura.comunicacao] || comunicacaoImpressora.falha_na_consulta;
      status.replaceChildren(el("span", { class: `chip ${tom}` }, mensagem),
        leitura.ultimo_sucesso_em ? " · " + t("Último sucesso {ultimo_sucesso_em}", { ultimo_sucesso_em: fmtDate(leitura.ultimo_sucesso_em, true) }) : "",
        leitura.verificado_em ? " · " + t("Última tentativa {verificado_em}", { verificado_em: fmtDate(leitura.verificado_em, true) }) : "",
        leitura.proxima_coleta_em ? " · " + t("Próxima prevista {proxima_coleta_em}", { proxima_coleta_em: fmtDate(leitura.proxima_coleta_em, true) }) : "",
        leitura.fila ? " · " + t("Coleta solicitada") : "",
        leitura.leitura_desatualizada ? " · " + t("Níveis desatualizados") : "",
        leitura.coleta_ativa ? " · " + t("A cada {n} min (política {origem})", { n: leitura.intervalo_minutos, origem: tServidor(leitura.politica_origem) }) : " · " + t("Coleta automática desativada"));
      const chave = JSON.stringify(leitura);
      if (chave !== ultimaLeitura) {
        ultimaLeitura = chave;
        const pecas = dados.querySelector(".mon-pecas");
        const abertas = pecas?.open;
        const focado = document.activeElement === pecas?.querySelector("summary");
        dados.replaceChildren();
        mostrarMonitoramento(dados, leitura);
        mostrarHistorico(dados, leitura.historico || []);
        const novasPecas = dados.querySelector(".mon-pecas");
        if (novasPecas) {
          novasPecas.open = Boolean(abertas);
          if (focado) novasPecas.querySelector("summary").focus({ preventScroll: true });
        }
      }
      if (leitura.fila) proximoIntervalo = 3000;
    } catch (e) {
      if (janela.overlay.isConnected) status.textContent = e.message;
    } finally {
      consultando = false;
      atualizar.disabled = false;
      if (janela.overlay.isConnected) consultaPendente = setTimeout(consultar, proximoIntervalo);
    }
  }
}

function mostrarHistorico(corpo, historico) {
  const rotulos = { comunicacao: t("Comunicação"), alerta_aberto: t("Alerta aberto"),
    alerta_resolvido: t("Alerta resolvido"), aumento_detectado: t("Aumento de nível detectado"), amostra: t("Amostra periódica") };
  const linhas = historico.map(({ momento, tipo, dados }) => {
    const resumo = tipo === "amostra"
      ? dados.suprimentos.map(s => (s.descricao || t("Item")) + " " + (s.percentual == null ? "—" : s.percentual + "%")).join(" · ")
      : tipo === "comunicacao"
        ? comunicacaoImpressora[dados.para]?.[1]
        : [dados.descricao, tServidor(dados.mensagem), dados.percentual_atual != null ? t("Agora {percentual_atual}%", { percentual_atual: dados.percentual_atual }) : "",
          tipo === "aumento_detectado" ? dados.de + "% → " + dados.para + "%" : ""].filter(Boolean).join(" · ");
    return [fmtDate(momento, true) + " · " + rotulos[tipo], resumo];
  });
  if (linhas.length) corpo.append(secao(t("Histórico de leituras · últimas 50 entradas"), linhas));
}

export const comunicacaoImpressora = {
  aguardando: ["info", t("Aguardando primeira coleta")],
  online: ["ok", t("Online · respondeu por SNMP")],
  sem_resposta: ["aviso", t("Sem resposta por SNMP")],
  sem_endereco: ["info", t("Sem IP ou hostname cadastrado")],
  indisponivel: ["aviso", t("SNMP indisponível no servidor")],
  falha_na_consulta: ["aviso", t("Falha ao consultar por SNMP")],
};

function mostrarMonitoramento(corpo, p) {
  const { suprimentos, pecas } = separarSuprimentos(p.suprimentos);
  const alertasSuprimentos = [];
  const alertasPecas = [];
  for (const alerta of p.alertas) {
    (alerta.categoria === "peca" ? alertasPecas : alertasSuprimentos).push([alerta.descricao, tServidor(alerta.mensagem)]);
  }
  const linha = s => el("div", {}, barraSuprimento(s), s.estimativa?.aplicavel
    ? el("small", { class: "muted" }, "≈ " + plural(s.estimativa.dias_restantes, "{n} dia a {paginas} págs/dia", "{n} dias a {paginas} págs/dia", { paginas: inteiro(s.estimativa.paginas_por_dia) }))
    : null);
  corpo.append(el("div", { class: "mon-secao" },
    el("h3", { class: "mon-secao-titulo" }, t("Suprimentos")),
    alertasSuprimentos.length ? secao(t("Alertas de suprimentos"), alertasSuprimentos) : null,
    suprimentos.length ? el("div", { class: "mon-suprimentos" }, ...suprimentos.map(linha))
      : el("p", { class: "muted" }, p.comunicacao === "online"
        ? t("A impressora não informou os níveis de suprimentos.")
        : t("Níveis indisponíveis nesta consulta.")),
    pecas.length || alertasPecas.length ? grupoPecas(pecas, pecas.map(linha),
      alertasPecas.length ? secao(t("Alertas de peças"), alertasPecas) : null) : null));

  // --- 1. Identificação --------------------------------------------------
  corpo.append(secao(t("Identificação"), [
    [t("Patrimônio"), p.patrimonio || "—"],
    [t("Endereço"), p.endereco || t("não cadastrado")],
    [t("Marca / modelo"), [p.marca, p.modelo].filter(Boolean).join(" ") || "—"],
    [t("Tipo de impressão"), p.tipo_impressao ? t(({ laser: t("Laser"), jato: t("Jato de tinta"), termica: t("Térmica"), matricial: t("Matricial"), plotter: t("Plotter") })[p.tipo_impressao] || p.tipo_impressao) : "—"],
  ]));

  // --- 2. Contador -------------------------------------------------------
  const consumo = p.consumo_desde_a_anterior;
  corpo.append(secao(t("Contador de páginas"), [
    [t("Cadastro"), p.contador_cadastro != null ? inteiro(p.contador_cadastro) : "—"],
    [t("Última leitura"), p.ultima_leitura != null ? inteiro(p.ultima_leitura) : t("nunca lido")],
    [t("Lido em"), p.ultima_leitura_em ? fmtDate(p.ultima_leitura_em, true) : "—"],
    [t("Consumo desde a anterior"),
      consumo != null && consumo > 0
        ? `+${inteiro(consumo)}${p.dias_entre_leituras ? " " + plural(p.dias_entre_leituras, "em {n} dia", "em {n} dias") : ""}`
        : "—"],
    [t("Média por dia"),
      consumo > 0 && p.dias_entre_leituras
        ? t("{n} páginas", { n: inteiro(Math.round(consumo / p.dias_entre_leituras)) })
        : "—"],
  ]));

}

function inteiro(n) {
  return Number(n).toLocaleString(LOCALE_NUMEROS);
}

/** Um bloco de detalhes com título e pares rótulo/valor. */
function secao(titulo, linhas) {
  return el("div", { class: "mon-secao" },
    el("h3", { class: "mon-secao-titulo" }, titulo),
    el("div", { class: "mon-secao-corpo" },
      ...linhas.map(([rotulo, valor]) => el("div", { class: "mon-linha" },
        el("span", { class: "mon-rotulo" }, rotulo),
        el("span", { class: "mon-valor" }, String(valor ?? "—"))))));
}

// ---------------------------------------------------------------------------
// ---------------------------------------------------------------------------
async function coletarTodas(caixa) {
  const b = document.getElementById("mon-coletar");
  if (b) b.disabled = true;
  try {
    const r = await api.post("/monitor/impressoras/fila", { contador: true });
    toast(plural(r.solicitadas, "{n} solicitada", "{n} solicitadas") + " · " + t("{n} sem endereço", { n: r.sem_endereco }));
    await atualizarAposAcao(caixa);
  } catch (e) {
    mostrarErro(e);
  } finally {
    if (b) b.disabled = false;
  }
}
