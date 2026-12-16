import { api } from "../api.js";
import { ctx } from "../context.js";
import { state } from "../state.js";
import { confirmSheet, dialog, el, fmtDate, fmtMoney, icon, mostrarErro, skeleton, toast } from "../ui.js";
import { abrirDetalhes } from "./ativo_detalhes.js";
import { precisaListaDelegada } from "./ativos_delegados.js";

const ROTA = "/painel-gestor";
const numero = new Intl.NumberFormat("pt-BR");
const titulos = {
  coleta: ["Cobertura de coleta", "ativos"],
  responsavel: ["Ativos sem responsável", "user"],
  termos: ["Termos pendentes", "contract"],
  alertas: ["Alertas operacionais", "bell"],
  garantias: ["Garantias a vencer", "shield"],
  contratos: ["Contratos a vencer", "contract"],
};
const motivosColeta = {
  atrasada: "Coleta atrasada",
  nunca: "Nunca coletou",
  sem_agente: "Sem agente vinculado",
};
const sessoes = new Map();

function filtrosVazios() {
  return { departamento_id: null, categoria_id: null, dominio: null };
}

function dadosLocais() {
  const id = state.user?.id;
  if (!sessoes.has(id)) sessoes.set(id, { filtros: filtrosVazios(), visaoId: null, carregado: false });
  return sessoes.get(id);
}

function chavePreferencia() {
  return "nexus.painel-gestor.visao." + state.user?.id;
}

function guardarPreferencia(id) {
  try {
    if (id) localStorage.setItem(chavePreferencia(), String(id));
    else localStorage.removeItem(chavePreferencia());
  } catch { /* armazenamento indisponível */ }
}

function restaurarPreferencia() {
  try { return Number(localStorage.getItem(chavePreferencia())); }
  catch { return 0; }
}

function fmtData(v) {
  if (!v) return "—";
  return v.length === 10 ? v.split("-").reverse().join("/") : fmtDate(v, true);
}

export async function renderPainelGestor(root) {
  const sessao = dadosLocais();
  let visoes = [];
  let plantas = [];
  let opcoes = {};
  let consultaAtual = 0;
  let filtros = { ...sessao.filtros };
  let resumo;
  root.replaceChildren(skeleton(4));

  try {
    [visoes, plantas] = await Promise.all([
      api.get(ROTA + "/visoes"), state.acessaTodasPlantas ? api.get("/plantas/opcoes") : [],
    ]);
    if (!root.isConnected) return;
    if (!sessao.carregado) {
      sessao.carregado = true;
      const salva = visoes.find(v => v.id === restaurarPreferencia());
      if (salva && aplicarVisao(salva)) return;
    }
    opcoes = await api.get(ROTA + "/opcoes");
    if (!root.isConnected) return;
  } catch (erro) {
    root.replaceChildren(el("p", { class: "text-error", role: "alert" }, erro.message));
    return;
  }
  const bloco = el("div");
  const feedback = el("p", { class: "muted", role: "status" });
  const titulo = el("h1", { class: "page-title", tabindex: "-1" }, "Painel diário do gestor");
  const filtrosVisuais = el("div", { class: "gestor-filtros" });
  const expor = el("div", { class: "gestor-conteudo" });
  const selecionarVisao = el("select", { id: "gestor-visao", onchange: trocarVisao });
  const apagar = el("button", { type: "button", class: "btn text", onclick: apagarVisao }, "Excluir visão");
  const salvar = el("button", { type: "button", class: "btn outline", onclick: salvarVisao }, "Salvar visão");
  const acoes = el("div", { class: "row gestor-acoes" },
    el("div", { class: "field" }, el("label", { for: "gestor-visao" }, "Visões salvas"), selecionarVisao), salvar, apagar);
  bloco.append(titulo, filtrosVisuais, acoes, feedback, expor);
  root.replaceChildren(bloco);
  montarFiltros();
  montarVisoes();
  await atualizarResumo();

  function atualizarFiltro(chave, valor) {
    filtros[chave] = valor;
    sessao.filtros = { ...filtros };
    sessao.visaoId = null;
    guardarPreferencia(null);
    montarVisoes();
    void atualizarResumo();
  }

  function montarFiltros() {
    const campo = (id, titulo, opcoes, valor, alterar) => {
      const select = el("select", { id: "gestor-" + id, onchange: e => alterar(e.target.value) },
        ...opcoes.map(o => el("option", { value: o.id }, o.nome)));
      select.value = valor == null ? "" : String(valor);
      return el("div", { class: "field" }, el("label", { for: select.id }, titulo), select);
    };
    const ativos = opcoes.departamentos || [];
    const categorias = opcoes.categorias || [];
    if (!ativos.some(d => d.id === filtros.departamento_id)) filtros.departamento_id = null;
    if (!categorias.some(c => c.id === filtros.categoria_id)) filtros.categoria_id = null;
    const dominios = state.inventariosPermitidos().map(id => ({ id, nome: id === "ti" ? "TI" : "Impressoras" }));
    if (!dominios.some(d => d.id === filtros.dominio)) filtros.dominio = null;
    const planta = state.acessaTodasPlantas
      ? campo("planta", "Planta", [{ id: "", nome: "Todas as plantas" }, ...plantas], state.plantaAtiva, valor => {
        sessao.filtros = { ...filtros, departamento_id: null, categoria_id: null };
        sessao.visaoId = null;
        guardarPreferencia(null);
        state.plantaAtiva = valor ? Number(valor) : null;
        ctx.rerender();
      })
      : el("div", { class: "gestor-planta-fixa" }, el("span", { class: "muted" }, "Planta"),
        el("strong", {}, state.escopoAcesso?.nome || state.user?.planta_sigla || "—"));
    filtrosVisuais.replaceChildren(planta,
      campo("departamento", "Departamento", [{ id: "", nome: "Todos" }, ...ativos],
        filtros.departamento_id, valor => atualizarFiltro("departamento_id", valor ? Number(valor) : null)),
      campo("categoria", "Categoria", [{ id: "", nome: "Todas" }, ...categorias],
        filtros.categoria_id, valor => atualizarFiltro("categoria_id", valor ? Number(valor) : null)),
      campo("inventario", "Inventário", [{ id: "", nome: "Todos" }, ...dominios],
        filtros.dominio, valor => atualizarFiltro("dominio", valor || null)));
    sessao.filtros = { ...filtros };
  }

  function montarVisoes() {
    selecionarVisao.replaceChildren(el("option", { value: "" }, "Selecionar visão"),
      ...visoes.map(v => el("option", { value: v.id }, v.nome)));
    selecionarVisao.value = sessao.visaoId == null ? "" : String(sessao.visaoId);
    apagar.disabled = sessao.visaoId == null;
  }

  function aplicarVisao(visao) {
    filtros = { ...filtrosVazios(), departamento_id: visao.filtros.departamento_id,
      categoria_id: visao.filtros.categoria_id, dominio: visao.filtros.dominio };
    sessao.filtros = { ...filtros };
    sessao.visaoId = visao.id;
    guardarPreferencia(visao.id);
    const planta = visao.filtros.planta_id;
    if (state.acessaTodasPlantas && (planta === null || plantas.some(p => p.id === planta)) && planta !== state.plantaAtiva) {
      state.plantaAtiva = planta;
      ctx.rerender();
      return true;
    }
    return false;
  }

  function trocarVisao() {
    const visao = visoes.find(v => v.id === Number(selecionarVisao.value));
    if (visao && aplicarVisao(visao)) return;
    if (!visao) {
      sessao.visaoId = null;
      guardarPreferencia(null);
      filtros = filtrosVazios();
    }
    montarFiltros();
    montarVisoes();
    void atualizarResumo();
  }

  function salvarVisao() {
    const nome = el("input", { id: "gestor-nome-visao", maxlength: 120, required: true,
      value: visoes.find(v => v.id === sessao.visaoId)?.nome || "" });
    const enviar = el("button", { class: "btn filled", type: "submit" }, "Salvar");
    const form = el("form", {}, el("div", { class: "field" }, el("label", { for: nome.id }, "Nome da visão"), nome), enviar);
    const janela = dialog({ title: "Salvar visão", body: form, actions: [{ label: "Cancelar" }] });
    form.addEventListener("submit", async evento => {
      evento.preventDefault();
      enviar.disabled = true;
      try {
        const visao = await api.post(ROTA + "/visoes", { nome: nome.value, filtros });
        sessao.visaoId = visao.id;
        guardarPreferencia(visao.id);
        visoes = [...visoes.filter(v => v.id !== visao.id), visao].sort((a, b) => a.nome.localeCompare(b.nome));
        montarVisoes();
        janela.close();
        toast("Visão salva");
      } catch (erro) { mostrarErro(erro, "salvar visão"); }
      finally { enviar.disabled = false; }
    });
    nome.focus();
  }

  async function apagarVisao() {
    const id = sessao.visaoId;
    if (!id || !await confirmSheet("Excluir visão salva", "Excluir esta configuração de filtros?")) return;
    try {
      await api.del(ROTA + "/visoes/" + id);
      if (sessao.visaoId === id) {
        sessao.visaoId = null;
        guardarPreferencia(null);
      }
      visoes = visoes.filter(v => v.id !== id);
      montarVisoes();
      toast("Visão excluída");
    } catch (erro) { mostrarErro(erro, "excluir visão"); }
  }

  async function atualizarResumo() {
    const pedido = ++consultaAtual;
    feedback.textContent = "Carregando indicadores…";
    expor.replaceChildren(skeleton(3));
    try {
      const recebido = await api.get(ROTA, filtros);
      if (!root.isConnected || consultaAtual !== pedido) return;
      resumo = recebido;
      mostrarResumo();
    } catch (erro) {
      if (consultaAtual === pedido) feedback.textContent = erro.message;
    }
  }

  function cartao(secao, dados) {
    const [rotulo, icone] = titulos[secao];
    const coleta = secao === "coleta";
    return el("button", { class: "card inicio-indicador gestor-indicador", type: "button",
      onclick: () => listar(secao) },
    el("span", { class: "inicio-indicador-rotulo" }, el("span", { html: icon(icone, 21) }), rotulo),
    el("strong", {}, coleta ? numero.format(dados.recentes) + " de " + numero.format(dados.total)
      : numero.format(dados.total)),
    coleta && dados.total ? el("progress", { value: dados.recentes, max: dados.total,
      "aria-label": "Computadores com coleta recente" }) : null,
    el("span", { class: "muted" }, coleta ? "Últimos " + resumo.dias_coleta + " dias · " + dados.pendentes + " pendências"
      : "Ver lista"));
  }

  function mostrarResumo() {
    const dados = resumo.indicadores;
    titulo.textContent = "Painel diário do gestor";
    filtrosVisuais.hidden = acoes.hidden = false;
    feedback.textContent = "Atualizado em " + fmtDate(resumo.atualizado_em, true);
    const topo = ["coleta", "responsavel", "termos", "alertas"].filter(secao => dados[secao]);
    const vencimentos = ["garantias", "contratos"].filter(secao => dados[secao]);
    expor.replaceChildren();
    if (topo.length) expor.append(el("div", { class: "inicio-indicadores" }, ...topo.map(s => cartao(s, dados[s]))));
    if (vencimentos.length) {
      const garantias = dados.garantias;
      const conhecidos = garantias && Object.hasOwn(garantias, "valor_compra_conhecido") && garantias.total;
      expor.append(el("section", { class: "card gestor-vencimentos" },
        el("h2", { class: "section-title" }, "Próximos vencimentos"),
        el("p", { class: "muted" }, "Próximos " + resumo.dias_vencimento + " dias. Garantias ajudam a montar a lista de revisão para renovação."),
        ...vencimentos.map(secao => el("button", { class: "inicio-pendencia", type: "button", onclick: () => listar(secao) },
          el("span", { html: icon(titulos[secao][1], 18) }), titulos[secao][0],
          el("strong", {}, numero.format(dados[secao].total)), el("span", { html: icon("chevR", 16) }))),
        conhecidos ? el("p", { class: "muted" }, "Valor de compra registrado dos ativos com garantia a vencer: "
          + fmtMoney(garantias.valor_compra_conhecido) + " · " + garantias.sem_valor + " sem valor cadastrado.") : null));
    }
    if (!topo.length && !vencimentos.length) expor.append(el("p", { class: "muted" },
      "Os indicadores disponíveis dependem dos módulos e inventários liberados para sua conta."));
  }

  async function listar(secao, pagina = 1, estado = "") {
    const pedido = ++consultaAtual;
    filtrosVisuais.hidden = acoes.hidden = true;
    titulo.textContent = secao === "coleta" ? "Pendências de coleta" : titulos[secao][0];
    feedback.textContent = "Carregando lista…";
    const voltar = el("button", { class: "btn text", type: "button", onclick: () => {
      consultaAtual++;
      mostrarResumo();
      titulo.focus();
    } }, "Voltar ao painel");
    const csv = el("button", { class: "btn outline", type: "button",
      onclick: () => baixarCsv(secao, { ...filtros, estado }) }, "Exportar CSV");
    const barra = el("div", { class: "row between gestor-detalhe-acoes" }, voltar, csv);
    expor.replaceChildren(barra, skeleton(2));
    try {
      const r = await api.get(ROTA + "/itens/" + secao, { ...filtros, pagina, estado });
      if (!root.isConnected || pedido !== consultaAtual) return;
      feedback.textContent = numero.format(r.total) + (r.total === 1 ? " registro" : " registros");
      const chips = el("div", { class: "row gestor-chips" },
        el("span", { class: "chip" }, state.acessaTodasPlantas
          ? (plantas.find(p => p.id === state.plantaAtiva)?.nome || "Todas as plantas")
          : (state.escopoAcesso?.nome || state.user?.planta_sigla || "—")),
        ...[opcoes.departamentos.find(x => x.id === filtros.departamento_id)?.nome,
          opcoes.categorias.find(x => x.id === filtros.categoria_id)?.nome,
          filtros.dominio === "ti" ? "TI" : filtros.dominio === "impressora" ? "Impressoras" : null]
          .filter(Boolean).map(x => el("span", { class: "chip" }, x)));
      const botoesColeta = secao === "coleta" ? el("div", { class: "row gestor-chips" },
        ...[["", "Todas as pendências"], ...Object.entries(motivosColeta)].map(([valor, rotulo]) =>
          el("button", { class: "btn " + (estado === valor ? "tonal" : "outline"), type: "button",
            "aria-pressed": String(estado === valor), onclick: () => listar(secao, 1, valor) },
          valor ? rotulo + " · " + (resumo.indicadores.coleta.situacoes[valor] || 0) : rotulo))) : null;
      const paginacao = r.total > 25 ? el("div", { class: "row between gestor-paginacao" },
        el("button", { class: "btn outline", disabled: pagina === 1, onclick: () => listar(secao, pagina - 1, estado) }, "Anterior"),
        el("span", {}, "Página " + pagina + " de " + Math.ceil(r.total / 25)),
        el("button", { class: "btn outline", disabled: pagina * 25 >= r.total, onclick: () => listar(secao, pagina + 1, estado) }, "Próxima")) : null;
      expor.replaceChildren(barra, chips);
      if (botoesColeta) expor.append(botoesColeta);
      expor.append(tabela(secao, r.itens));
      if (paginacao) expor.append(paginacao);
    } catch (erro) {
      if (pedido === consultaAtual) {
        feedback.textContent = erro.message;
        expor.replaceChildren(voltar);
      }
    }
  }
}

async function baixarCsv(secao, filtros) {
  const qs = new URLSearchParams(Object.entries(filtros).filter(([, valor]) => valor != null && valor !== ""));
  try {
    const url = await api.blob(ROTA + "/exportar/" + secao + "?" + qs);
    el("a", { href: url, download: "nexus-" + secao + ".csv" }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (erro) { mostrarErro(erro, "exportar lista"); }
}

function tabela(secao, linhas) {
  if (!linhas.length) return el("p", { class: "card muted" }, "Nenhuma pendência para estes filtros.");
  const contratos = secao === "contratos";
  const ficha = state.podeModulo("ativos") && !contratos;
  const colunas = contratos ? [["numero", "Contrato"], ["planta", "Planta"], ["vencimento", "Vencimento"]]
    : [["patrimonio", "Patrimônio / série"], ["planta", "Planta"], ["departamento", "Departamento"]];
  const extras = {
    coleta: [["hostname", "Hostname"], ["ultima_coleta", "Última coleta"], ["situacao", "Situação"]],
    responsavel: [["modelo", "Equipamento"], ["situacao", "Situação"]],
    termos: [["colaborador", "Colaborador"], ["enviado_em", "Enviado em"], ["vencimento", "Validade"], ["situacao", "Situação"]],
    alertas: [["situacao", "Alerta"], ["motivo", "Itens"], ["ultima_coleta", "Última leitura"]],
    garantias: [["modelo", "Equipamento"], ["vencimento", "Vencimento"]],
  };
  colunas.push(...(extras[secao] || []));
  if (state.podeModulo("financeiro")) {
    if (contratos) colunas.push(["valor_mensal", "Valor mensal"], ["valor_total", "Valor total"]);
    if (secao === "garantias") colunas.push(["valor_compra", "Valor de compra"]);
  }
  const formato = (campo, item) => {
    const valor = item[campo];
    if (campo === "patrimonio") return valor || item.numero_serie || "—";
    if (campo.startsWith("valor_")) return valor == null ? "—" : fmtMoney(valor);
    if (["vencimento", "enviado_em", "ultima_coleta"].includes(campo)) return fmtData(valor);
    return valor || "—";
  };
  return el("div", { class: "card gestor-tabela" }, el("table", { class: "data" },
    el("thead", {}, el("tr", {}, ...colunas.map(([, rotulo]) => el("th", { scope: "col" }, rotulo)),
      ficha ? el("th", { scope: "col" }, "Ficha") : null)),
    el("tbody", {}, ...linhas.map(item => el("tr", {},
      ...colunas.map(([campo]) => el("td", {}, formato(campo, item))),
      ficha ? el("td", {}, el("button", { class: "btn text", type: "button",
        onclick: () => {
          if (precisaListaDelegada()) {
            location.hash = `#/ativos?destaque=${item.ativo_id}`;
          } else abrirDetalhes({ ...item, id: item.ativo_id });
        } }, "Abrir ficha")) : null)))));
}
