/**
 * Monitor de impressoras — cartões com foto, suprimentos e detalhes por SNMP.
 *
 * ## Escopo por unidade
 *
 * O técnico vê **o parque da sua planta**, e não o da empresa toda. Quem
 * decide isso é o backend (`Depends(planta_ativa)`, que já limita a consulta)
 * — a tela apenas mostra o que recebe. Filtrar aqui seria teatro: quem
 * chamasse a API direto veria tudo.
 *
 * O administrador vê todas as unidades, porque é o que `planta_ativa`
 * significa para ele.
 *
 * ## O cartão
 *
 * ```
 * ┌────────┬──────────────────────────────┬──────────┐
 * │        │  Toner preto   ▓▓▓▓▓░░  68%  │          │
 * │  foto  │  Ciano         ▓▓░░░░░  31%  │ Detalhes │
 * │        │  Magenta       ▓░░░░░░  12%  │          │
 * │        │  ▸ Peças                     │          │
 * └────────┴──────────────────────────────┴──────────┘
 * ```
 *
 * ## A atualização de 15 em 15 segundos
 *
 * A tela faz uma consulta às leituras persistidas para a planta visível.
 * O processo de coleta faz SNMP separadamente, conforme a política da planta.
 *
 * @module views/monitor_impressoras
 */
import { api } from "../api.js";
import { fotoProtegida } from "../fotos.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, emptyState, skeleton, fmtDate, mostrarErro } from "../ui.js";

// Intervalo de atualização da tela com a última leitura persistida.
const INTERVALO_MS = 15000;

// Guardado no módulo para poder ser cancelado ao sair da tela. Sem isto, cada
// visita ao monitor deixaria um temporizador rodando para sempre — e depois
// de dez visitas seriam dez temporizadores consultando o parque.
let temporizador = null;
let aoTrocarVisibilidade = null;

export async function renderMonitor(root) {
  ctx.setTitle("Monitor de impressoras");
  ctx.setFab(null);
  root.innerHTML = "";

  pararAtualizacao();
  const sessao = new AbortController();
  ctx.limpar = () => { sessao.abort(); pararAtualizacao(); };

  root.append(
    el("div", { class: "row between wrap monitor-topo", style: "gap:10px" },
      el("div", { class: "nexus-pagina-titulo" },
        el("span", { class: "nexus-pagina-icone", html: icon("printerMonitor", 26) }),
        el("div", {}, el("h1", { class: "page-title" }, "Monitor de impressoras"),
          el("p", { class: "page-sub" }, "Acompanhe os contadores e níveis de suprimentos por SNMP."))),
      el("div", { class: "row wrap", style: "gap:8px" },
        el("span", { class: "chip ok", id: "mon-vivo" }, "atualizando"),
        el("button", { class: "btn outline", type: "button", onclick: () => relerSuprimentos(caixa),
          html: icon("refresh", 18) + " Atualizar painel" }),
        state.canWrite
          ? el("button", { class: "btn filled", id: "mon-coletar",
              onclick: () => coletarTodas(caixa),
              html: icon("download", 18) + " Coletar de todas" })
          : null,
        state.isAdmin ? el("button", { class: "btn outline", type: "button",
          title: "Configurar monitor", "aria-label": "Configurar monitor",
          onclick: () => configurarAlertas(caixa), html: icon("settings", 18) }) : null,
      ),
    ),
  );

  const caixa = el("div", { style: "margin-top:18px" }, skeleton(4));
  root.append(caixa);

  await carregar(caixa, sessao.signal);
  if (!sessao.signal.aborted && caixa.isConnected) ligarAtualizacao(caixa);
}

async function configurarAlertas(caixa) {
  const rota = "/monitor/impressoras/configuracao-coleta";
  let plantas;
  try { plantas = await api.get("/plantas/opcoes"); }
  catch (e) { mostrarErro(e, "carregar as plantas"); return; }
  if (!caixa.isConnected) return;

  const escopo = el("select", { id: "mon-escopo" }, el("option", { value: 0 }, "Padrão geral"),
    ...plantas.map(p => el("option", { value: p.id }, p.nome)));
  const campos = el("div");
  const janela = dialog({
    title: "Configuração do monitor", wide: true,
    body: el("div", {}, el("div", { class: "field" }, el("label", { for: "mon-escopo" }, "Aplicar em"), escopo), campos),
    actions: [{ label: "Fechar" }],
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
    caixaOpcao("coleta_ativa", "Coletar automaticamente");
    numero("intervalo_minutos", "Intervalo por impressora (minutos)", 1, 1440);
    if (!id) numero("maximo_servidor", "Coletas simultâneas no servidor", 1, 16);
    numero("simultaneas", "Coletas simultâneas por planta", 1, 16);
    numero("timeout_segundos", "Tempo de espera SNMP (segundos)", 1, 10);
    numero("retentativas", "Retentativas SNMP por consulta", 0, 2);
    numero("recuo_maximo", "Multiplicador máximo do intervalo após falhas", 1, 32);
    numero("percentual", "Limite do alerta (%)", 0, 100);
    caixaOpcao("alertar_pecas", "Alertar por vida útil baixa de peças");
    numero("amostra_horas", "Intervalo entre amostras do histórico (horas, 0 desliga amostras)", 0, 168);
    numero("retencao_dias", "Retenção do histórico (dias)", 1, 3650);
    numero("lembrete_horas", "Intervalo entre lembretes por e-mail (horas, 0 avisa uma vez)", 0, 720);
    const destinatarios = atual.destinatarios.map(usuario => ({
      usuario,
      caixa: el("input", { type: "checkbox", checked: politica.destinatarios.includes(usuario.id) }),
    }));
    const listaDestinatarios = el("div", { class: "mon-destinatarios-lista" },
      ...destinatarios.map(({ usuario, caixa }) =>
        el("label", { class: "mon-destinatario" }, caixa, el("span", {}, usuario.nome))));
    grupo.append(el("fieldset", { class: "mon-destinatarios" },
      el("legend", {}, "Destinatários de e-mail"),
      destinatarios.length ? listaDestinatarios : el("p", { class: "muted" }, "Nenhum usuário disponível."),
      el("p", { class: "muted" }, "Sem destinatários marcados, o aviso fica na tela. E-mails seguem SMTP e preferências de notificação. "
        + "Falhas seguidas espaçam novas tentativas. O limite do servidor vale para todas as plantas.")));
    function sincronizarCampos() {
      grupo.disabled = id !== 0 && herdar.checked;
      origem.textContent = !id ? "Política padrão do servidor"
        : herdar.checked ? "Configuração herdada do padrão geral" : "Configuração própria desta planta";
    }
    herdar.addEventListener("change", sincronizarCampos);
    sincronizarCampos();
    const salvar = el("button", { type: "submit", class: "btn filled" }, "Salvar configuração");
    if (id) form.append(el("label", { class: "row", style: "gap:8px" }, herdar, "Herdar padrão geral"));
    form.append(origem, grupo, salvar);
    form.addEventListener("submit", async evento => {
      evento.preventDefault();
      const valores = { ...politica };
      for (const [chave, input] of Object.entries(inputs)) {
        valores[chave] = input.type === "checkbox" ? input.checked : input.valueAsNumber;
      }
      valores.destinatarios = destinatarios.filter(({ caixa }) => caixa.checked).map(({ usuario }) => usuario.id);
      salvar.disabled = escopo.disabled = true;
      try {
        const resposta = await api.put(destino, { herdar: herdar.checked, politica: valores });
        if (janela.overlay.isConnected) montar(resposta, id, destino);
        toast("Configuração do monitor salva");
        await atualizarAposAcao(caixa);
      } catch (e) { mostrarErro(e, "salvar a configuração do monitor"); }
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
    caixa.innerHTML = "";
    caixa.append(el("p", { class: "text-error" }, e.message));
    return;
  }
  if (signal.aborted) return;

  caixa.innerHTML = "";

  if (!d.snmp_disponivel) {
    caixa.append(el("div", { class: "recado erro", style: "margin-bottom:16px" },
      el("b", {}, "A leitura por SNMP não está disponível neste servidor."),
      el("div", { style: "margin-top:6px" },
        "Falta a biblioteca pysnmp. Enquanto isso, o contador só pode ser "
        + "informado à mão e os níveis de tonner não são lidos.")));
  }

  const numeroAlertas = numero("—", "Com alertas", "reporte", "aviso");
  const numeroOnline = numero("—", "Online por SNMP", "check", "ok");
  caixa.append(
    el("div", { class: "monitor-indicadores" }, numero(d.total ?? 0, "Impressoras", "printerMonitor"), numeroOnline, numeroAlertas),
    el("p", { class: "muted monitor-cobertura" },
      `${d.com_snmp ?? 0} com endereço · ${(d.total ?? 0) - (d.com_snmp ?? 0)} sem IP ou hostname`),
  );

  if (!d.itens?.length) {
    caixa.append(emptyState("print", "Nenhuma impressora",
      "Cadastre impressoras no inventário de impressoras para monitorá-las. "
      + "Se elas existem noutra unidade, troque a unidade no topo da tela."));
    return;
  }

  const lista = el("div", { class: "card monitor-lista" },
    el("h2", { class: "section-title" }, "Impressoras"));
  const painel = el("div", { class: "monitor-ficha" });
  const busca = el("input", { class: "search-input", type: "search", placeholder: "Patrimônio, modelo, endereço ou departamento" });
  const filtro = el("select", { class: "search-input" },
    ...[["", "Todos os estados"], ["alerta", "Com alertas"], ["lida", "Com leitura"], ["sem-leitura", "Sem leitura"], ["sem-endereco", "Sem IP ou hostname"]]
      .map(([value, rotulo]) => el("option", { value }, rotulo)));
  const vazio = el("p", { class: "muted", hidden: true, role: "status" }, "Nenhuma impressora corresponde aos filtros.");
  lista.append(el("div", { class: "monitor-filtros" }, el("label", {}, "Buscar", busca), el("label", {}, "Estado da leitura", filtro)));
  lista.append(el("div", { class: "monitor-lista-colunas", "aria-hidden": "true" },
    el("span", {}, ""), el("span", {}, "Patrimônio"), el("span", {}, "Modelo"), el("span", {}, "Departamento"), el("span", {}, "Estado")));
  const registros = d.itens.map(p => {
    const id = String(p.ativo_id);
    const estado = el("small", { class: "monitor-estado", "data-monitor-estado": id, "data-estado": p.com_snmp ? "pendente" : "sem-endereco" },
      p.com_snmp ? "Aguardando leitura" : "Sem IP/hostname");
    const botao = el("button", { type: "button", class: "monitor-item", onclick: () => selecionar(id) },
      el("span", { class: "monitor-item-icone", html: icon("printerMonitor", 21) }),
      el("strong", {}, p.patrimonio || `Ativo #${id}`),
      el("span", { class: "monitor-item-modelo" }, [p.marca, p.modelo].filter(Boolean).join(" ") || "Sem modelo"),
      el("span", { class: "monitor-item-departamento" }, p.departamento || "—"),
      estado);
    const ficha = cartao(p, caixa, signal);
    lista.append(botao);
    painel.append(ficha);
    const termos = normalizarBusca([p.patrimonio, p.marca, p.modelo, p.endereco, p.departamento].filter(Boolean).join(" "));
    return { id, botao, ficha, estado, termos };
  });
  lista.append(vazio);

  function selecionar(id) {
    if (id) caixa.dataset.impressora = id;
    for (const registro of registros) {
      const atual = registro.id === id;
      registro.botao.setAttribute("aria-pressed", String(atual));
      registro.ficha.hidden = !atual;
    }
  }

  function filtrar() {
    const consulta = normalizarBusca(busca.value);
    for (const r of registros) {
      r.botao.hidden = !r.termos.includes(consulta) || (Boolean(filtro.value) && r.estado.dataset.estado !== filtro.value);
    }
    const visiveis = registros.filter(r => !r.botao.hidden);
    vazio.hidden = visiveis.length > 0;
    selecionar((visiveis.find(r => r.id === caixa.dataset.impressora) || visiveis[0])?.id);
  }

  const layout = el("div", { class: "monitor-layout" }, lista, painel);
  layout.addEventListener("leiturasatualizadas", () => {
    const alertas = registros.filter(r => r.estado.dataset.estado === "alerta").length;
    const leiturasValidas = registros.some(r => ["lida", "alerta"].includes(r.estado.dataset.estado));
    const online = registros.filter(r => r.estado.dataset.online === "true").length;
    const houveVerificacao = registros.some(r => r.estado.dataset.online !== undefined);
    numeroAlertas.querySelector(".numero-valor").textContent = leiturasValidas ? String(alertas) : "—";
    numeroOnline.querySelector(".numero-valor").textContent = houveVerificacao ? String(online) : "—";
    if (filtro.value) filtrar();
  });
  busca.addEventListener("input", filtrar);
  filtro.addEventListener("change", filtrar);
  filtrar();
  caixa.append(layout);

  // A primeira leitura de suprimentos acontece logo depois de pintar os
  // cartões — assim a tela aparece rápido e os níveis preenchem em seguida.
  relerSuprimentos(caixa);
}

function normalizarBusca(valor) {
  return valor.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase().trim();
}

function numero(valor, rotulo, icone, tom = "") {
  return el("div", { class: `card monitor-indicador ${tom}` },
    el("span", { class: "monitor-indicador-icone", html: icon(icone, 25) }),
    el("div", {}, el("span", {}, rotulo), el("strong", { class: "numero-valor" }, String(valor))));
}

// ---------------------------------------------------------------------------
// O cartão
// ---------------------------------------------------------------------------
function cartao(p, caixa, signal) {
  const foto = p.foto_id
    ? fotoProtegida(p.foto_id, {
        class: "mon-foto", loading: "lazy",
        alt: `Impressora ${p.patrimonio || p.ativo_id}`,
      })
    : el("div", { class: "mon-foto mon-foto-vazia", html: icon("print", 32) });

  return el("div", { class: "mon-cartao", "data-ativo": p.ativo_id },
    // --- esquerda: a foto -------------------------------------------------
    el("div", { class: "mon-esquerda" }, foto),

    // --- centro: identificação curta e suprimentos -------------------------
    el("div", { class: "mon-centro" },
      el("div", { class: "mon-titulo" },
        el("b", {}, p.patrimonio || `Ativo #${p.ativo_id}`),
        p.com_snmp
          ? el("span", { class: "chip ok" }, p.endereco)
          : el("span", { class: "chip aviso" }, "sem IP"),
      ),
      el("div", { class: "muted mon-sub" },
        [p.marca, p.modelo].filter(Boolean).join(" ") || "—"),
      el("dl", { class: "monitor-ficha-dados" },
        el("div", {}, el("dt", {}, "Departamento"), el("dd", {}, p.departamento || "Sem departamento")),
        el("div", {}, el("dt", {}, "Última verificação SNMP"), el("dd", { "data-verificacao-snmp": "" }, "—")),
        el("div", {}, el("dt", {}, "Último registro do contador"),
          el("dd", { "data-registro-contador": "" }, p.ultima_leitura_em ? fmtDate(p.ultima_leitura_em, true) : "Sem coleta")),
      ),

      el("div", { class: "mon-suprimentos", "data-suprimentos": p.com_snmp ? p.ativo_id : null },
        p.com_snmp
          ? el("span", { class: "muted mon-carregando" }, "lendo níveis…")
          : el("span", { class: "muted mon-carregando" },
              "Sem IP ou hostname — não há como ler os níveis."),
      ),
    ),

    // --- direita: detalhes -------------------------------------------------
    el("div", { class: "mon-direita" },
      el("button", { class: "btn tonal small", onclick: () => abrirMonitoramentoImpressora(p.ativo_id, p.patrimonio || p.endereco, signal),
        html: icon("relatorios", 15) + " Detalhes" }),
      p.com_snmp && state.canWrite
        ? el("button", { class: "btn text small",
            onclick: (ev) => coletarUma(ev, p.ativo_id, caixa) }, "Coletar")
        : null,
    ),
  );
}

/** Coleta um ativo. Extraído do `onclick` — a versão inline embutia um
 *  `async` com `try/catch` dentro de um objeto literal, e o aninhamento
 *  ficava ilegível. */
async function coletarUma(evento, ativoId, caixa) {
  const botao = evento.target;
  botao.disabled = true;
  try {
    const r = await api.post(`/monitor/impressoras/${ativoId}/coletar`, {});
    toast(r.contador_gravado
      ? `Contador: ${Number(r.coletado.contador).toLocaleString("pt-BR")}`
      : r.mensagem);
    await atualizarAposAcao(caixa);
  } catch (e) {
    mostrarErro(e);
  } finally {
    botao.disabled = false;
  }
}

function atualizarAposAcao(caixa) {
  if (caixa.dataset.lendo) caixa.dataset.relerAoTerminar = "true";
  else return relerSuprimentos(caixa);
}

// ---------------------------------------------------------------------------
// Suprimentos dentro do cartão — a parte que se atualiza sozinha
// ---------------------------------------------------------------------------
async function relerSuprimentos(caixa) {
  const alvos = [...caixa.querySelectorAll("[data-suprimentos]")];
  if (!alvos.length || caixa.dataset.lendo || !caixa.isConnected || document.hidden) return;
  caixa.dataset.lendo = "true";

  const chip = document.getElementById("mon-vivo");
  if (chip) chip.textContent = "lendo…";

  try {
    const leituras = await api.get("/monitor/impressoras/leituras");
    if (!caixa.isConnected) return;
    let naFila = 0;
    for (const alvo of alvos) {
      if (!caixa.contains(alvo)) continue;
      const leitura = leituras[alvo.dataset.suprimentos];
      if (leitura?.fila) naFila++;
      pintarLeitura(alvo, { status: "fulfilled", value: leitura });
    }
    if (chip?.isConnected) chip.textContent = naFila ? naFila + " na fila" : "Leituras carregadas";
    caixa.querySelector(".monitor-layout")?.dispatchEvent(new Event("leiturasatualizadas"));
  } catch (e) {
    if (chip?.isConnected) chip.textContent = "Leituras indisponíveis";
  } finally {
    delete caixa.dataset.lendo;
    if (caixa.dataset.relerAoTerminar) {
      delete caixa.dataset.relerAoTerminar;
      void relerSuprimentos(caixa);
    }
  }

  function pintarLeitura(alvo, r) {
    if (r.value) {
      const ficha = alvo.closest(".mon-cartao");
      const verificacao = ficha.querySelector("[data-verificacao-snmp]");
      verificacao.textContent = r.value.verificado_em ? fmtDate(r.value.verificado_em, true)
        : r.value.coleta_ativa ? "Aguardando primeira coleta" : "Automática desativada";
      const contador = ficha.querySelector("[data-registro-contador]");
      if ("ultima_leitura_em" in r.value) {
        contador.textContent = r.value.ultima_leitura_em ? fmtDate(r.value.ultima_leitura_em, true) : "Sem coleta";
      }
    }
    const estado = caixa.querySelector(`[data-monitor-estado="${alvo.dataset.suprimentos}"]`);
    if (estado) {
      const suprimentos = r.value?.suprimentos || [];
      const alertas = r.value?.alertas || [];
      const alertaSuprimento = alertas.some(a => a.categoria !== "peca");
      const alertaPeca = alertas.some(a => a.categoria === "peca");
      const alerta = alertaSuprimento || alertaPeca;
      const comunicacao = r.value?.comunicacao;
      estado.textContent = r.value?.fila ? (r.value.fila === "coletando" ? "Coletando" : "Na fila")
        : r.status === "rejected" ? "Leitura indisponível"
        : comunicacao === "sem_resposta" ? "Sem resposta"
        : comunicacao === "indisponivel" ? "SNMP indisponível"
        : comunicacao === "falha_na_consulta" ? "Falha na consulta SNMP"
        : alertaSuprimento && alertaPeca ? "Alertas de suprimentos e peças"
        : alertaSuprimento ? "Alerta de suprimento" : alertaPeca ? "Alerta de peça"
        : comunicacao === "online" ? "Online" : suprimentos.length ? "Suprimentos lidos" : "Sem leitura de suprimentos";
      estado.classList.toggle("aviso", alerta);
      estado.title = alertas.map(a => `${a.descricao} · ${a.mensagem}`).join("\n");
      estado.classList.toggle("ok", comunicacao === "online" && !alerta);
      if (["online", "sem_resposta"].includes(comunicacao)) estado.dataset.online = String(comunicacao === "online");
      else delete estado.dataset.online;
      estado.dataset.estado = alerta ? "alerta" : comunicacao === "online" || suprimentos.length ? "lida" : "sem-leitura";
    }
    const resumoAnterior = alvo.querySelector(".mon-pecas > summary");
    const pecasAbertas = resumoAnterior?.parentElement.open;
    const focado = resumoAnterior === document.activeElement;
    alvo.replaceChildren();

    if (r.status === "rejected") {
      alvo.append(el("span", { class: "muted mon-carregando text-error" },
        r.reason?.message || "Não respondeu"));
      return;
    }
    if (r.value?.ultimo_sucesso_em) {
      alvo.append(el("small", { class: "muted" }, "Última leitura válida " + fmtDate(r.value.ultimo_sucesso_em, true)
        + (r.value.leitura_desatualizada ? " · Desatualizada" : "")));
    }
    const sup = r.value?.suprimentos || [];
    if (!sup.length) {
      alvo.append(el("span", { class: "muted mon-carregando" },
        r.value?.verificado_em ? "Sem nível de suprimentos disponível." : "Aguardando primeira coleta."));
      return;
    }
    const { suprimentos, pecas } = separarSuprimentos(sup);
    alvo.append(...suprimentos.map(barraSuprimento));
    if (!suprimentos.length) alvo.append(el("span", { class: "muted mon-carregando" }, "Sem leitura de suprimentos."));
    if (pecas.length) {
      const detalhes = grupoPecas(pecas, pecas.map(barraSuprimento));
      detalhes.open = Boolean(pecasAbertas);
      alvo.append(detalhes);
      if (focado) detalhes.firstElementChild.focus({ preventScroll: true });
    }
  }
}

const coresToner = {
  cyan: "#007ea5", ciano: "#007ea5", magenta: "#c12474", yellow: "#b68100",
  amarelo: "#b68100", black: "#34403b", preto: "#34403b",
};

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
    el("summary", {}, "Peças", el("span", { class: "muted mon-pecas-contagem" }, String(pecas.length)),
      alertas ? el("span", { class: "mon-sup-pct aviso" }, alertas === 1 ? "1 alerta" : `${alertas} alertas`) : null),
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
        s.descricao || `Suprimento ${s.indice}`),
      el("span", { class: `mon-sup-pct ${tom}` },
        pct != null ? `${Math.round(pct)}%${s.categoria === "residuos" ? " livre" : ""}` : "—")),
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
  const titulo = `Monitoramento · ${nome || `Ativo #${ativoId}`}`;
  const status = el("p", { class: "muted", role: "status" });
  const dados = el("div");
  const atualizar = el("button", { class: "btn tonal", type: "button", onclick: pedirColeta }, "Coletar agora");
  const janela = dialog({
    title: titulo,
    wide: true,
    body: el("div", {}, status, dados),
    actions: [...(state.canWrite && state.podeModulo("monitor") ? [{ elemento: atualizar }] : []), { label: "Fechar", onClick: fechar }],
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
    if (!dados.childElementCount) status.textContent = "Carregando leitura…";
    let proximoIntervalo = INTERVALO_MS;
    try {
      const pedido = leituraInicial || consultarSituacaoImpressora(ativoId);
      leituraInicial = null;
      const leitura = await pedido;
      if (!janela.overlay.isConnected) return;
      const [tom, mensagem] = comunicacaoImpressora[leitura.comunicacao] || comunicacaoImpressora.falha_na_consulta;
      status.replaceChildren(el("span", { class: `chip ${tom}` }, mensagem),
        leitura.ultimo_sucesso_em ? " · Último sucesso " + fmtDate(leitura.ultimo_sucesso_em, true) : "",
        leitura.verificado_em ? " · Última tentativa " + fmtDate(leitura.verificado_em, true) : "",
        leitura.proxima_coleta_em ? " · Próxima prevista " + fmtDate(leitura.proxima_coleta_em, true) : "",
        leitura.fila ? " · Coleta solicitada" : "",
        leitura.leitura_desatualizada ? " · Níveis desatualizados" : "",
        leitura.coleta_ativa ? " · A cada " + leitura.intervalo_minutos + " min (política " + leitura.politica_origem + ")" : " · Coleta automática desativada");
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
  const rotulos = { comunicacao: "Comunicação", alerta_aberto: "Alerta aberto",
    alerta_resolvido: "Alerta resolvido", aumento_detectado: "Aumento de nível detectado", amostra: "Amostra periódica" };
  const linhas = historico.map(({ momento, tipo, dados }) => {
    const resumo = tipo === "amostra"
      ? dados.suprimentos.map(s => (s.descricao || "Item") + " " + (s.percentual == null ? "—" : s.percentual + "%")).join(" · ")
      : tipo === "comunicacao"
        ? comunicacaoImpressora[dados.para]?.[1]
        : [dados.descricao, dados.mensagem, dados.percentual_atual != null ? "Agora " + dados.percentual_atual + "%" : "",
          tipo === "aumento_detectado" ? dados.de + "% → " + dados.para + "%" : ""].filter(Boolean).join(" · ");
    return [fmtDate(momento, true) + " · " + rotulos[tipo], resumo];
  });
  if (linhas.length) corpo.append(secao("Histórico de leituras · últimas 50 entradas", linhas));
}

export const comunicacaoImpressora = {
  aguardando: ["info", "Aguardando primeira coleta"],
  online: ["ok", "Online · respondeu por SNMP"],
  sem_resposta: ["aviso", "Sem resposta por SNMP"],
  sem_endereco: ["info", "Sem IP ou hostname cadastrado"],
  indisponivel: ["aviso", "SNMP indisponível no servidor"],
  falha_na_consulta: ["aviso", "Falha ao consultar por SNMP"],
};

function mostrarMonitoramento(corpo, p) {
  const { suprimentos, pecas } = separarSuprimentos(p.suprimentos);
  const alertasSuprimentos = [];
  const alertasPecas = [];
  for (const alerta of p.alertas) {
    (alerta.categoria === "peca" ? alertasPecas : alertasSuprimentos).push([alerta.descricao, alerta.mensagem]);
  }
  const linha = s => el("div", {}, barraSuprimento(s), s.estimativa?.aplicavel
    ? el("small", { class: "muted" }, `≈ ${s.estimativa.dias_restantes} dia(s) a ${inteiro(s.estimativa.paginas_por_dia)} págs/dia`)
    : null);
  corpo.append(el("div", { class: "mon-secao" },
    el("h3", { class: "mon-secao-titulo" }, "Suprimentos"),
    alertasSuprimentos.length ? secao("Alertas de suprimentos", alertasSuprimentos) : null,
    suprimentos.length ? el("div", { class: "mon-suprimentos" }, ...suprimentos.map(linha))
      : el("p", { class: "muted" }, p.comunicacao === "online"
        ? "A impressora não informou os níveis de suprimentos."
        : "Níveis indisponíveis nesta consulta."),
    pecas.length || alertasPecas.length ? grupoPecas(pecas, pecas.map(linha),
      alertasPecas.length ? secao("Alertas de peças", alertasPecas) : null) : null));

  // --- 1. Identificação --------------------------------------------------
  corpo.append(secao("Identificação", [
    ["Patrimônio", p.patrimonio || "—"],
    ["Endereço", p.endereco || "não cadastrado"],
    ["Marca / modelo", [p.marca, p.modelo].filter(Boolean).join(" ") || "—"],
    ["Tipo de impressão", p.tipo_impressao || "—"],
  ]));

  // --- 2. Contador -------------------------------------------------------
  const consumo = p.consumo_desde_a_anterior;
  corpo.append(secao("Contador de páginas", [
    ["Cadastro", p.contador_cadastro != null ? inteiro(p.contador_cadastro) : "—"],
    ["Última leitura", p.ultima_leitura != null ? inteiro(p.ultima_leitura) : "nunca lido"],
    ["Lido em", p.ultima_leitura_em ? fmtDate(p.ultima_leitura_em, true) : "—"],
    ["Consumo desde a anterior",
      consumo != null && consumo > 0
        ? `+${inteiro(consumo)}${p.dias_entre_leituras ? ` em ${p.dias_entre_leituras} dia(s)` : ""}`
        : "—"],
    ["Média por dia",
      consumo > 0 && p.dias_entre_leituras
        ? `${inteiro(Math.round(consumo / p.dias_entre_leituras))} páginas`
        : "—"],
  ]));

}

function inteiro(n) {
  return Number(n).toLocaleString("pt-BR");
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
async function coletarTodas(caixa) {
  const b = document.getElementById("mon-coletar");
  if (b) b.disabled = true;
  try {
    const r = await api.post("/monitor/impressoras/fila", { contador: true });
    toast(r.solicitadas + " solicitada(s) · " + r.sem_endereco + " sem endereço");
    await atualizarAposAcao(caixa);
  } catch (e) {
    mostrarErro(e);
  } finally {
    if (b) b.disabled = false;
  }
}
