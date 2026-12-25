/**
 * Kanban — quadro de atividades.
 *
 * ## Por que um modal próprio
 *
 * O `dialog()` do sistema serve formulário de três campos. Aqui precisa de
 * título editável, abas (Detalhes / Checklist / Responsáveis), rodapé com
 * três ações e campos com borda por sombra. Encaixar isso no diálogo padrão
 * exigiria estender o componente compartilhado — e o pedido é manter o core
 * como está.
 *
 * As classes `kb-*` vivem em `styles.css` e partem dos tokens do tema, então
 * modo escuro e paleta continuam funcionando.
 *
 * ## Subatividades
 *
 * São os itens do checklist dentro do cartão. Cada um é marcável e tem
 * ordem; o progresso aparece na barra do rodapé.
 *
 * @module views/kanban
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, skeleton, emptyState, mostrarErro, dialog } from "../ui.js";
import { grade, calendario, graficos, linhaDoTempo } from "./kanban_views.js";
import { LOCALE, plural, t } from "../idioma.js";

let dados = [];
let busca = "";
let usuarios = [];
let filtroPrioridade = "";
let filtroEtiqueta = "";
// "" todos · "eu" · "ninguem" · id de usuário
let filtroResponsavel = "";

// Visualização atual. Só no navegador: qual formato cada pessoa prefere
// é escolha de quem olha, não dado do quadro.
let vista = "quadro";
let mesCalendario = null;

/** Colunas recolhidas — guardado no navegador, nao no servidor. */
/** Quem só pode "Ver" abre as tarefas, mas não cria, move nem altera. */
const podeEditar = () => state.podeEditar("kanban");

function colunasRecolhidas() {
  try {
    return new Set(JSON.parse(localStorage.getItem("nexus.kanban.recolhidas") || "[]"));
  } catch (e) {
    return new Set();
  }
}

function guardarRecolhidas(conjunto) {
  try {
    localStorage.setItem("nexus.kanban.recolhidas", JSON.stringify([...conjunto]));
  } catch (e) { /* modo privado pode bloquear */ }
}

/** Colunas com a seção "Concluídas" aberta — também só no navegador. */
function concluidasAbertas() {
  try {
    return new Set(JSON.parse(localStorage.getItem("nexus.kanban.concluidas-abertas") || "[]"));
  } catch (e) {
    return new Set();
  }
}

function guardarConcluidasAbertas(conjunto) {
  try {
    localStorage.setItem("nexus.kanban.concluidas-abertas", JSON.stringify([...conjunto]));
  } catch (e) { /* modo privado pode bloquear */ }
}

// ---------------------------------------------------------------------------
// Datas
// ---------------------------------------------------------------------------

function fmtPrazo(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString(LOCALE, { day: "2-digit", month: "short" });
}

function dias(iso) {
  if (!iso) return null;
  const d = new Date(iso);
  const hoje = new Date();
  d.setHours(0, 0, 0, 0);
  hoje.setHours(0, 0, 0, 0);
  return Math.round((d - hoje) / 86400000);
}

// ---------------------------------------------------------------------------
// Avatares
// ---------------------------------------------------------------------------

function iniciais(nome) {
  const partes = String(nome || "").trim().split(/\s+/).filter(Boolean);
  if (!partes.length) return "?";
  if (partes.length === 1) return partes[0].slice(0, 2).toUpperCase();
  return (partes[0][0] + partes[partes.length - 1][0]).toUpperCase();
}

const CORES_PRIORIDADE = {
  baixa: "var(--md-sys-color-outline-variant)",
  normal: "var(--md-sys-color-primary)",
  alta: "#d9822b",
  urgente: "var(--md-sys-color-error)",
};

/**
 * Confirmacao estilizada.
 *
 * O `confirm()` nativo bloqueia a thread, nao segue o tema e mostra o
 * dominio na barra de titulo. 120 linhas de CSS ja existem — usar o
 * navegador para a pergunta mais destrutiva da tela e incoerente.
 */
function confirmar(titulo, mensagem, { rotulo = t("Excluir"), perigo = true } = {}) {
  return new Promise((resolve) => {
    const fechar = (valor) => {
      fecharModal();
      resolve(valor);
    };

    modal({
      titulo,
      abas: [{
        id: "a",
        rotulo: t("Confirmar"),
        render: () => el("p", {
          style: "margin:0;font-size:14px;line-height:1.55;white-space:pre-wrap",
        }, mensagem),
      }],
      acoes: [
        { label: t("Cancelar"), classe: "", onClick: () => fechar(false) },
        {
          label: rotulo,
          classe: perigo ? "perigo" : "cheio",
          onClick: () => fechar(true),
        },
      ],
    });
  });
}

function corDoAvatar(nome) {
  const tons = ["#7c5cff", "#0a7ea4", "#0f9d58", "#d9822b", "#c43e6b", "#5b6abf"];
  let soma = 0;
  for (const ch of String(nome || "")) soma = (soma + ch.charCodeAt(0)) % 9973;
  return tons[soma % tons.length];
}

// ---------------------------------------------------------------------------
// Modal
// ---------------------------------------------------------------------------

let modalAberto = null;

/**
 * Abre um modal com abas.
 *
 * @param {object} opcoes
 * @param {string} opcoes.titulo
 * @param {Array<{id: string, rotulo: string, render: Function}>} opcoes.abas
 * @param {Array} opcoes.acoes
 */
function modal({ titulo, abas, acoes }) {
  fecharModal();

  const corpo = el("div", { class: "kb-modal-corpo" });
  const barraAbas = el("div", { class: "kb-tabs" });
  let abaAtiva = abas[0]?.id;

  const trocar = (id) => {
    abaAtiva = id;
    for (const b of barraAbas.children) b.classList.toggle("ativa", b.dataset.aba === id);
    corpo.innerHTML = "";
    const aba = abas.find((a) => a.id === id);
    if (aba) corpo.append(aba.render());
  };

  if (abas.length > 1) {
    for (const a of abas) {
      barraAbas.append(el("button", {
        class: "kb-tab" + (a.id === abaAtiva ? " ativa" : ""),
        "data-aba": a.id,
        onclick: () => trocar(a.id),
      }, a.rotulo));
    }
  }

  // Blindagem contra duplo clique: o menu fecha e este modal abre no centro
  // da tela, e o segundo clique do gesto cai no botao que acabou de nascer.
  // 320ms e o intervalo tipico entre os dois cliques.
  const nasceu = Date.now();
  const podeClicar = () => Date.now() - nasceu > 320;

  const caixa = el("div", { class: "kb-modal" },
    el("div", { class: "kb-modal-topo" },
      el("h2", {}, titulo),
      el("button", {
        class: "kb-fechar", title: t("Fechar"),
        onclick: () => fecharModal(),
        html: icon("close", 20),
      })),
    abas.length > 1 ? barraAbas : null,
    corpo,
    el("div", { class: "kb-modal-pe" }, ...acoes.map((a) => {
      // Um elemento já montado entra como está — é o caso do espaçador que
      // empurra o "Salvar" para a direita.
      if (a instanceof Node) return a;
      return el("button", {
        class: "kb-btn " + (a.classe || ""),
        onclick: () => {
          if (!podeClicar()) return;
          a.onClick(fecharModal);
        },
      }, a.label);
    })));

  const fundo = el("div", {
    class: "kb kb-fundo",
    onclick: (ev) => { if (ev.target === fundo) fecharModal(); },
  }, caixa);

  modalAberto = fundo;
  document.body.append(fundo);

  // Esc fecha — o mesmo atalho do resto do sistema.
  const aoTeclar = (ev) => {
    if (ev.key === "Escape") fecharModal();
  };
  document.addEventListener("keydown", aoTeclar);
  fundo._aoTeclar = aoTeclar;

  trocar(abaAtiva);
  return fundo;
}

function fecharModal() {
  if (!modalAberto) return;
  if (modalAberto._aoTeclar) document.removeEventListener("keydown", modalAberto._aoTeclar);
  modalAberto.remove();
  modalAberto = null;
}

/** Campo com rótulo, no padrão da tela. */
function campo(rotulo, entrada) {
  return el("div", { class: "kb-campo" }, el("label", {}, rotulo), entrada);
}

// ---------------------------------------------------------------------------
// Tela
// ---------------------------------------------------------------------------

export async function renderKanban(root) {
  ctx.setTitle(t("Atividades da equipe"));
  ctx.setFab(null);

  root.innerHTML = "";
  root.append(el("div", { class: "kb-carregando" }, skeleton(3)));

  try {
    const [quadro, lista] = await Promise.all([
      api.get("/kanban"),
      api.get("/usuarios").catch(() => []),
    ]);
    dados = Array.isArray(quadro) ? quadro : [];
    usuarios = Array.isArray(lista) ? lista : [];
  } catch (e) {
    root.innerHTML = "";
    root.append(emptyState("relatorios", t("Não foi possível carregar"), e.message));
    return;
  }

  desenhar(root);
}

/** As atividades que passam pelos filtros da barra — vale para todas as vistas. */
function passaNoFiltro(a) {
  if (filtroPrioridade && (a.prioridade || "normal") !== filtroPrioridade) return false;
  if (filtroEtiqueta && !(a.etiquetas || []).some((e) => e.toLowerCase() === filtroEtiqueta)) return false;
  if (filtroResponsavel === "eu" && !(a.responsaveis || []).some((r) => r.usuario_id === state.user?.id)) return false;
  if (filtroResponsavel === "ninguem" && (a.responsaveis || []).length) return false;
  if (/^\d+$/.test(filtroResponsavel) && !(a.responsaveis || []).some((r) => String(r.usuario_id) === filtroResponsavel)) return false;
  if (!busca) return true;
  return (a.titulo || "").toLowerCase().includes(busca)
    || (a.descricao || "").toLowerCase().includes(busca)
    || (a.etiquetas || []).some((e) => e.toLowerCase().includes(busca));
}

function dadosFiltrados() {
  return dados.map((b) => ({ ...b, atividades: b.atividades.filter(passaNoFiltro) }));
}

/** Um <select> com cara de chip: "+ Prioridade" vazio, "Prioridade: Alta" escolhido. */
function chipFiltro(rotulo, valor, opcoes, aoMudar) {
  const sel = el("select", { class: "kb-chip-filtro" + (valor ? " ativo" : ""), "aria-label": rotulo,
    onchange: (ev) => aoMudar(ev.target.value) },
  el("option", { value: "" }, valor ? t("{filtro}: todas", { filtro: rotulo }) : `+ ${rotulo}`),
  ...opcoes.map(([v, r]) => el("option", { value: v }, `${rotulo}: ${r}`)));
  sel.value = valor;
  return sel;
}

function desenhar(root) {
  const abertas = concluidasAbertas();
  root.querySelector(".kb")?.remove();
  root.querySelector(".kb-carregando")?.remove();

  const wrap = el("div", { class: "kb kb-pagina" });

  // --- cabeçalho --------------------------------------------------------
  const VISTAS_EXTRAS = [
    { id: "grade", rotulo: t("Grade"), icone: "grade" },
    { id: "graficos", rotulo: t("Gráficos"), icone: "graficos" },
    { id: "timeline", rotulo: t("Linha do tempo"), icone: "timeline" },
  ];
  const mais = el("button", {
    class: "kb-btn icone", title: t("Mais opções"), "aria-label": t("Mais opções"), "aria-haspopup": "menu",
    html: icon("dotsV", 18),
    onclick: (ev) => abrirMenu(ev.currentTarget, [
      ...VISTAS_EXTRAS.filter((v) => v.id !== vista).map((v) => [v.rotulo, v.icone, () => { vista = v.id; desenhar(root); }]),
      [t("Exportar"), "download", () => abrirExportar(dados)],
      ...(podeEditar() ? [[t("Nova coluna"), "plus", () => criarBucket(root)]] : []),
    ]),
  });
  const primeiraColuna = dados[0];
  wrap.append(el("div", { class: "kb-topo" },
    el("div", {},
      el("h1", { class: "page-title" }, t("Atividades da equipe")),
      el("p", { class: "page-sub" }, vista === "quadro"
        ? podeEditar() ? t("Quadro de tarefas de TI · arraste os cartões entre as colunas") : t("Quadro de tarefas de TI")
        : { calendario: t("Vendo em calendário"), grade: t("Vendo em grade"), graficos: t("Vendo em gráficos"), timeline: t("Vendo em linha do tempo") }[vista])),
    el("div", { class: "kb-acoes" },
      vista === "quadro"
        ? el("button", { class: "kb-btn", onclick: () => { vista = "calendario"; desenhar(root); } },
          el("span", { html: icon("calendario", 17) }), el("span", {}, t("Calendário")))
        : el("button", { class: "kb-btn", onclick: () => { vista = "quadro"; desenhar(root); } },
          el("span", { html: icon("kanban", 17) }), el("span", {}, t("Quadro"))),
      podeEditar() ? el("button", { class: "kb-btn", title: t("Colunas e atividades fora do quadro"), onclick: () => abrirArquivados(root) },
        el("span", { html: icon("arquivo", 17) }), el("span", {}, t("Arquivados"))) : null,
      mais,
      podeEditar() ? el("button", { class: "kb-btn cheio",
        onclick: () => (primeiraColuna ? criarAtividade(root, primeiraColuna.id) : criarBucket(root)) },
      el("span", { html: icon("plus", 18) }), el("span", {}, primeiraColuna ? t("Nova tarefa") : t("Nova coluna"))) : null)));

  // --- filtros ------------------------------------------------------------
  const campoBusca = el("input", {
    type: "search",
    placeholder: t("Buscar tarefas…"),
    "aria-label": t("Buscar tarefas"),
    value: busca,
    oninput: (ev) => {
      busca = ev.target.value.toLowerCase().trim();
      desenhar(root);
      const novo = root.querySelector(".kb-busca input");
      if (novo) {
        novo.focus();
        novo.setSelectionRange(novo.value.length, novo.value.length);
      }
    },
  });

  const todas = dados.flatMap((b) => b.atividades);
  const pessoas = new Map();
  for (const a of todas) for (const r of a.responsaveis || []) pessoas.set(String(r.usuario_id), r.nome);
  const etiquetas = new Map();
  for (const a of todas) for (const e of a.etiquetas || []) etiquetas.set(e.toLowerCase(), e);

  const responsavel = el("select", {
    class: "kb-chip-filtro destaque" + (filtroResponsavel ? " ativo" : ""), "aria-label": t("Responsável"),
    onchange: (ev) => { filtroResponsavel = ev.target.value; desenhar(root); },
  },
  el("option", { value: "" }, t("Responsável: todos")),
  el("option", { value: "eu" }, t("Responsável: eu")),
  el("option", { value: "ninguem" }, t("Responsável: ninguém")),
  ...[...pessoas].sort((x, y) => x[1].localeCompare(y[1])).map(([id, nome]) => el("option", { value: id }, t("Responsável: {nome}", { nome }))));
  responsavel.value = filtroResponsavel;

  const visiveis = todas.filter(passaNoFiltro);
  const atrasadas = visiveis.filter((a) => a.atrasada).length;
  const filtrando = busca || filtroPrioridade || filtroEtiqueta || filtroResponsavel;
  wrap.append(el("div", { class: "kb-filtros" },
    el("label", { class: "kb-busca" }, el("span", { html: icon("search", 17) }), campoBusca),
    responsavel,
    chipFiltro(t("Prioridade"), filtroPrioridade,
      [["urgente", t("Urgente")], ["alta", t("Alta")], ["normal", t("Média")], ["baixa", t("Baixa")]],
      (v) => { filtroPrioridade = v; desenhar(root); }),
    etiquetas.size ? chipFiltro(t("Etiqueta"), filtroEtiqueta,
      [...etiquetas].sort((x, y) => x[1].localeCompare(y[1])),
      (v) => { filtroEtiqueta = v; desenhar(root); }) : null,
    filtrando ? el("button", { class: "kb-limpar", onclick: () => {
      busca = ""; filtroPrioridade = ""; filtroEtiqueta = ""; filtroResponsavel = ""; desenhar(root);
    } }, t("Limpar filtros")) : null,
    el("span", { class: "kb-espaco" }),
    el("span", { class: "kb-resumo" + (atrasadas ? " alerta" : "") },
      plural(visiveis.length, "{n} tarefa", "{n} tarefas"),
      atrasadas ? el("b", {}, " · " + plural(atrasadas, "{n} atrasada", "{n} atrasadas")) : null)));

  // --- trilho -----------------------------------------------------------
  const trilho = el("div", { class: "kb-trilho" });

  if (!dados.length && vista === "quadro") {
    trilho.append(el("div", { class: "kb-nada" },
      el("div", { class: "kb-nada-titulo" }, t("Seu quadro está vazio")),
      el("div", { class: "kb-nada-texto" },
        t("Crie a primeira coluna — “A fazer”, “Em andamento” e “Concluído” é um bom começo."))));
  }

  const filtrados = dadosFiltrados();
  if (vista === "quadro") {
    filtrados.forEach((bucket, i) => {
      trilho.append(coluna(root, bucket, dados, abertas.has(String(bucket.id)), i));
    });
    wrap.append(trilho);
  } else {
    const acoes = {
      aoAbrir: (a) => abrirAtividade(root, a),
      aoConcluir: async (a) => {
        if (!podeEditar()) { toast(t("Seu usuário não tem permissão para criar/editar")); desenhar(root); return; }
        try {
          await concluir(a, !a.concluida);
          await recarregar(root);
        } catch (e) { mostrarErro(e); }
      },
    };

    let conteudo;
    if (vista === "grade") conteudo = grade(filtrados, acoes);
    else if (vista === "calendario") conteudo = calendario(filtrados, { ...acoes, mes: mesCalendario });
    else if (vista === "graficos") conteudo = graficos(filtrados);
    else conteudo = linhaDoTempo(filtrados, acoes);

    wrap.append(el("div", { class: "kb-vista-corpo" }, conteudo));
  }
  root.append(wrap);
}

/** Menu flutuante simples: [rótulo, ícone, ação]. */
function abrirMenu(ancora, itens) {
  fecharMenu();
  const menu = el("div", { class: "kb kb-menu", role: "menu" },
    ...itens.map(([rotulo, ic, acao]) => el("button", { class: "kb-menu-item", role: "menuitem",
      onclick: () => { fecharMenu(); acao(); } },
    el("span", { html: icon(ic, 16) }), el("span", {}, rotulo))));
  document.body.append(menu);
  const r = ancora.getBoundingClientRect();
  menu.style.top = `${r.bottom + 6}px`;
  menu.style.left = `${Math.max(12, Math.min(r.right - 190, window.innerWidth - 202))}px`;
  const aoClicar = (ev) => { if (!menu.contains(ev.target)) fecharMenu(); };
  setTimeout(() => document.addEventListener("mousedown", aoClicar), 0);
  menuAberto = { elemento: menu, aoClicar };
}

/**
 * Move um bucket para a posição de outro e salva a ordem.
 *
 * A lista enviada é a ordem **final** — o servidor só grava `ordem = posição`.
 * Recalcular no servidor exigiria que ele soubesse o que estava na tela, e a
 * tela é quem tem a lista atual.
 */
/**
 * Janela de exportação: período, filtros e o que aparece no arquivo.
 *
 * ## Por que tantas opções
 *
 * Um PDF com tudo vira ilegível — descrição longa aperta a coluna do título
 * até sobrar uma palavra por linha. Quem exporta escolhe o que precisa: o
 * relatório de prestação de contas quer título e data; a planilha de análise
 * quer descrição e responsáveis.
 *
 * ## O download
 *
 * `window.open` num endereço da API manda o cookie/authorization do
 * navegador e o `Content-Disposition: attachment` faz o resto. Não há blob
 * nem base64 no caminho.
 */
function abrirExportar(buckets) {
  const hoje = new Date();
  const iso = (d) => d.toISOString().slice(0, 10);
  const inicioMes = new Date(hoje.getFullYear(), hoje.getMonth(), 1);

  const campoDe = el("input", {
    class: "field", type: "date", value: iso(inicioMes),
  });
  const campoAte = el("input", {
    class: "field", type: "date", value: iso(hoje),
  });

  const selPor = el("select", { class: "field" },
    el("option", { value: "prazo" }, t("Pelo prazo (quando vence)")),
    el("option", { value: "conclusao" }, t("Pela conclusão (quando saiu)")));

  const selStatus = el("select", { class: "field" },
    el("option", { value: "todas" }, t("Todas")),
    el("option", { value: "concluidas" }, t("Somente concluídas")),
    el("option", { value: "abertas" }, t("Somente abertas")));

  const selBucket = el("select", { class: "field" },
    el("option", { value: "" }, t("Todas as colunas")),
    ...(buckets || []).map((b) => el("option", { value: String(b.id) }, b.nome)));

  // Atalhos: o caso comum em dois cliques.
  const atalho = (rotulo, de, ate) => el("button", {
    class: "kb-btn pequeno",
    onclick: () => {
      campoDe.value = iso(de);
      campoAte.value = iso(ate);
    },
  }, rotulo);

  const seteDias = new Date(hoje.getTime() - 6 * 86400000);
  const trintaDias = new Date(hoje.getTime() - 29 * 86400000);

  const marcadores = {};
  const caixaCampos = el("div", { style: "display:flex;flex-wrap:wrap;gap:14px" });
  for (const [chave, rotulo, padrao] of [
    ["prazo", t("Prazo"), true],
    ["prioridade", t("Prioridade"), true],
    ["responsaveis", t("Responsáveis"), false],
    ["checklist", t("Checklist"), false],
    ["descricao", t("Descrição"), false],
  ]) {
    const cx = el("label", {
      style: "display:flex;align-items:center;gap:6px;font-size:13px;cursor:pointer",
    },
      el("input", { type: "checkbox", checked: padrao ? "checked" : undefined }),
      el("span", {}, rotulo));
    cx.querySelector("input").addEventListener("change", (ev) => {
      marcadores[chave] = ev.currentTarget.checked;
    });
    marcadores[chave] = padrao;
    caixaCampos.append(cx);
  }

  const baixar = (formato) => {
    const q = new URLSearchParams();
    q.set("formato", formato);
    if (campoDe.value) q.set("de", campoDe.value);
    if (campoAte.value) q.set("ate", campoAte.value);
    q.set("por", selPor.value);
    q.set("status", selStatus.value);
    if (selBucket.value) q.set("bucket_id", selBucket.value);

    const campos = Object.entries(marcadores)
      .filter(([, on]) => on)
      .map(([k]) => k);
    if (campos.length) q.set("campos", campos.join(","));

    // window.open nao manda o cabecalho Authorization — o servidor
    // responderia 401 e o arquivo nunca apareceria. pi.blob faz a busca
    // com o token e devolve uma URL local.
    api.blob("/kanban/exportar?" + q.toString())
      .then((url) => {
        const a = document.createElement("a");
        a.href = url;
        a.download = "kanban-" + new Date().toISOString().slice(0, 10) + "." + formato;
        document.body.append(a);
        a.click();
        a.remove();
        // Libera a memoria do blob — sem isto, cada exportacao fica residente.
        URL.revokeObjectURL(url);
        toast(t("Exportação gerada"));
      })
      .catch((e) => toast(e.message));

    fechar();
  };

  const fechar = () => janela.close();

  const janela = dialog({
    title: t("Exportar atividades"),
    body: el("div", {},
      el("div", { class: "row", style: "gap:8px;margin-bottom:10px;flex-wrap:wrap" },
        atalho(t("Hoje"), hoje, hoje),
        atalho(t("Últimos 7 dias"), seteDias, hoje),
        atalho(t("Últimos 30 dias"), trintaDias, hoje),
        atalho(t("Este mês"), inicioMes, hoje)),

      el("div", { class: "row", style: "gap:10px;margin-bottom:10px;flex-wrap:wrap" },
        el("div", { class: "field", style: "flex:1;min-width:150px" },
          el("label", {}, t("De")), campoDe),
        el("div", { class: "field", style: "flex:1;min-width:150px" },
          el("label", {}, t("Até")), campoAte)),

      el("div", { class: "row", style: "gap:10px;margin-bottom:10px;flex-wrap:wrap" },
        el("div", { class: "field", style: "flex:1;min-width:180px" },
          el("label", {}, t("Recortar por")), selPor),
        el("div", { class: "field", style: "flex:1;min-width:150px" },
          el("label", {}, t("Situação")), selStatus)),

      el("div", { class: "field", style: "margin-bottom:14px" },
        el("label", {}, t("Coluna")), selBucket),

      el("label", { style: "display:block;margin-bottom:8px;font-size:13px" },
        t("O que incluir")),
      caixaCampos),

    actions: [
      { label: t("Cancelar"), variant: "text", onClick: () => fechar() },
      { label: t("CSV"), variant: "outlined", onClick: () => baixar("csv") },
      { label: t("PDF"), variant: "tonal", onClick: () => baixar("pdf") },
    ],
  });
}


async function reordenarBuckets(root, todos, arrastadoId, alvoId) {
  if (arrastadoId === alvoId) return;

  const lista = [...todos];
  const de = lista.findIndex((b) => b.id === arrastadoId);
  const para = lista.findIndex((b) => b.id === alvoId);
  if (de < 0 || para < 0) return;

  const [movido] = lista.splice(de, 1);
  lista.splice(para, 0, movido);

  try {
    await api.post("/kanban/buckets/ordem", { ids: lista.map((b) => b.id) });
    await recarregar(root);
  } catch (e) {
    toast(e.message);
    await recarregar(root);
  }
}


// Faixa do topo quando a coluna não tem cor escolhida: cinza, azul, âmbar e
// verde seguem a leitura natural do quadro (a fazer → feito).
const CORES_PADRAO = ["#8a8f98", "#2F6FDB", "#E3A23A", "#1E8A4C"];
const ROTULO_PRIO = { urgente: t("Urgente"), alta: t("Alta"), normal: t("Média"), baixa: t("Baixa") };
const DIA = 86400000;

function coluna(root, bucket, todos, expandirConcluidas, indice = 0) {
  const recolhidas = colunasRecolhidas();
  const recolhida = recolhidas.has(String(bucket.id));

  const col = el("div", {
    class: "kb-coluna" + (recolhida ? " recolhida" : ""),
    ondragover: (ev) => { ev.preventDefault(); col.classList.add("alvo"); },
    ondragleave: () => col.classList.remove("alvo"),
    ondrop: async (ev) => {
      ev.preventDefault();
      col.classList.remove("alvo");

      // Bucket primeiro: o `drop` recebe os dois tipos, e o de coluna tem
      // prioridade porque a área de soltura é a mesma.
      const bucketArrastado = Number(
        ev.dataTransfer.getData("application/x-bucket"),
      );
      if (bucketArrastado) {
        await reordenarBuckets(root, todos, bucketArrastado, bucket.id);
        return;
      }

      const id = Number(ev.dataTransfer.getData("text/plain"));
      if (id) await mover(root, id, bucket.id, { noFim: true });
    },
  });
  col.style.setProperty("--k-cor", bucket.cor || CORES_PADRAO[Math.min(indice, CORES_PADRAO.length - 1)]);

  // O cabeçalho é a alça de arrasto da coluna. `draggable` fica nele, e não
  // na coluna: os cartões também são arrastáveis, e a coluna inteira
  // arrastaria o cartão junto.
  const cabecalho = el("div", {
    class: "kb-cabecalho",
    draggable: String(podeEditar()),
    title: podeEditar() ? t("Arraste para reordenar") : null,
    ondragstart: (ev) => {
      ev.dataTransfer.setData("application/x-bucket", String(bucket.id));
      ev.dataTransfer.effectAllowed = "move";
      col.classList.add("arrastando");
    },
    ondragend: () => col.classList.remove("arrastando"),
  });

  const alternarRecolhida = () => {
    const atual = colunasRecolhidas();
    if (recolhida) atual.delete(String(bucket.id));
    else atual.add(String(bucket.id));
    guardarRecolhidas(atual);
    desenhar(root);
  };

  cabecalho.append(
    el("span", { class: "kb-titulo", title: bucket.nome, ondblclick: alternarRecolhida }, bucket.nome),
    el("span", { class: "kb-contagem", title: t("Atividades abertas") },
      String(bucket.atividades.filter((a) => !a.concluida).length)),
    el("button", {
      class: "kb-fechar", title: t("Opções da coluna"), "aria-label": t("Opções da coluna {nome}", { nome: bucket.nome }),
      onclick: (ev) => {
        ev.stopPropagation();
        abrirMenuBucket(root, bucket, ev.currentTarget, { recolhida, alternarRecolhida });
      },
      html: icon("dotsV", 16),
    }),
  );

  col.append(cabecalho);
  if (recolhida) {
    col.append(el("button", { class: "kb-expandir", onclick: alternarRecolhida }, t("Mostrar")));
    return col;
  }

  const lista = el("div", { class: "kb-cartoes" });
  const filtrando = busca || filtroPrioridade || filtroEtiqueta || filtroResponsavel;

  if (!bucket.atividades.length) {
    lista.append(el("p", { class: "kb-vazio" }, filtrando ? t("Nada encontrado.") : t("Nenhuma atividade.")));
  }

  // Como no Planner: as abertas em cima; as concluídas ficam na própria
  // coluna, recolhidas sob a seta "Concluídas", as mais recentes primeiro.
  for (const a of bucket.atividades) {
    if (!a.concluida) lista.append(cartao(root, a));
  }
  const concluidas = bucket.atividades.filter((a) => a.concluida)
    .sort((x, y) => new Date(y.concluida_em || 0) - new Date(x.concluida_em || 0));
  if (concluidas.length) {
    const secao = el("details", { class: "kb-concluidas", "data-bucket": bucket.id, open: expandirConcluidas },
      el("summary", { class: "kb-concluidas-controle" },
        el("span", { class: "kb-concluidas-seta", html: icon("chevron", 16) }),
        el("span", {}, t("Concluídas")),
        el("span", { class: "kb-concluidas-total" }, String(concluidas.length))),
      ...concluidas.map((a) => cartao(root, a)));
    secao.addEventListener("toggle", () => {
      const atual = concluidasAbertas();
      if (secao.open) atual.add(String(bucket.id));
      else atual.delete(String(bucket.id));
      guardarConcluidasAbertas(atual);
    });
    lista.append(secao);
  }

  if (podeEditar()) lista.append(el("button", {
    class: "kb-add",
    onclick: () => criarAtividade(root, bucket.id),
  },
  el("span", { html: icon("plus", 15) }),
  el("span", {}, t("Adicionar tarefa"))));
  col.append(lista);

  return col;
}

/** Cor estável por etiqueta — a mesma etiqueta tem a mesma cor em todo cartão. */
function tomEtiqueta(nome) {
  const tons = ["verde", "azul", "ambar", "roxo", "rosa", "ciano"];
  let soma = 0;
  for (const ch of String(nome).toLowerCase()) soma = (soma * 31 + ch.charCodeAt(0)) % 9973;
  return tons[soma % tons.length];
}

function textoPrazo(iso, concluida) {
  const d = dias(iso);
  if (concluida || d > 1 || d < -1) {
    return new Date(iso).toLocaleDateString(LOCALE, { day: "2-digit", month: "2-digit" });
  }
  return d === 0 ? t("hoje") : d === 1 ? t("amanhã") : t("ontem");
}

function cartao(root, a) {
  const d = dias(a.prazo);
  const prio = a.prioridade || "normal";
  const card = el("div", {
    class: "kb-cartao" + (a.concluida ? " concluida" : ""),
    draggable: String(podeEditar()),
    tabindex: "0",
    role: "button",
    "aria-label": t("{titulo}. Abrir tarefa", { titulo: a.titulo }),
    onclick: (ev) => { if (!ev.target.closest("button")) abrirAtividade(root, a); },
    onkeydown: (ev) => { if (ev.key === "Enter" && ev.target === card) abrirAtividade(root, a); },
    ondragstart: (ev) => {
      ev.dataTransfer.setData("text/plain", String(a.id));
      ev.dataTransfer.effectAllowed = "move";
      card.classList.add("arrastando");
    },
    ondragend: () => card.classList.remove("arrastando"),

    // Soltar sobre um cartao insere antes dele. E o que permite reordenar
    // dentro da coluna — antes o drop so existia na coluna inteira.
    ondragover: (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      card.classList.add("alvo-antes");
    },
    ondragleave: () => card.classList.remove("alvo-antes"),
    ondrop: async (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      card.classList.remove("alvo-antes");
      const id = Number(ev.dataTransfer.getData("text/plain"));
      if (id && id !== a.id) await mover(root, id, a.bucket_id, { antesDeId: a.id });
    },
  });

  // A prioridade aparece sempre, inclusive "Média": esconder uma faria a
  // pessoa achar que a tarefa não tem prioridade.
  card.append(el("div", { class: "kb-chips" },
    el("span", { class: `kb-chip prio-${prio}` }, ROTULO_PRIO[prio] || prio),
    ...(a.etiquetas || []).map((e) => el("span", { class: `kb-chip tag-${tomEtiqueta(e)}` }, e))));

  // Círculo de concluir, como no Planner. Fica no próprio cartão (antes era
  // um botão que só aparecia ao passar o mouse).
  const check = el("input", {
    type: "checkbox", class: "kb-check", disabled: !podeEditar(),
    title: a.concluida ? t("Reabrir") : t("Concluir"),
    "aria-label": a.concluida ? t("Reabrir {titulo}", { titulo: a.titulo }) : t("Concluir {titulo}", { titulo: a.titulo }),
    onclick: (ev) => ev.stopPropagation(),
    onchange: async (ev) => {
      try {
        await concluir(a, ev.target.checked);
        await recarregar(root);
      } catch (e) { ev.target.checked = a.concluida; mostrarErro(e); }
    },
  });
  check.checked = !!a.concluida;
  card.append(el("div", { class: "kb-linha-titulo" }, check, el("div", { class: "kb-titulo-cartao" }, a.titulo)));

  if (a.aguardando && !a.concluida) {
    card.append(el("div", { class: "kb-aguardando" },
      el("span", { html: icon("historico", 14) }), el("span", {}, a.aguardando)));
  }

  if (a.progresso > 0 && !a.concluida) {
    card.append(el("div", { class: "kb-progresso", role: "progressbar", "aria-label": t("Progresso"),
      "aria-valuenow": String(a.progresso), "aria-valuemin": "0", "aria-valuemax": "100" },
    el("span", { style: `width:${a.progresso}%` })));
  }

  const icones = [];
  if (a.prazo) {
    const classe = a.concluida ? "" : d < 0 ? " atrasado" : d === 0 ? " hoje" : "";
    icones.push(el("span", { class: "kb-selo" + classe, title: t("Prazo: {prazo}", { prazo: new Date(a.prazo).toLocaleDateString(LOCALE) }) },
      el("span", { html: icon("calendario", 14) }),
      el("span", {}, textoPrazo(a.prazo, a.concluida))));
  }
  if (a.total_itens) {
    icones.push(el("span", {
      class: "kb-selo" + (a.itens_feitos === a.total_itens ? " completo" : ""),
      title: t("Checklist"),
    },
    el("span", { html: icon("check", 14) }),
    el("span", {}, `${a.itens_feitos}/${a.total_itens}`)));
  }

  const avatares = (a.responsaveis || []).slice(0, 3).map((r) =>
    el("span", { class: "kb-avatar", title: r.nome }, iniciais(r.nome)));
  const extras = (a.responsaveis || []).length - avatares.length;

  card.append(el("div", { class: "kb-rodape" },
    ...icones,
    el("span", { class: "kb-espaco" }),
    ...avatares,
    extras > 0 ? el("span", { class: "kb-avatar extra" }, `+${extras}`) : null));

  // Ações que aparecem ao passar o mouse (ou com o foco no cartão).
  if (podeEditar()) card.append(el("div", { class: "kb-acoes-cartao" },
    el("button", {
      class: "kb-acao-cartao perigo", title: t("Excluir"), "aria-label": t("Excluir {titulo}", { titulo: a.titulo }),
      onclick: async (ev) => {
        ev.stopPropagation();
        if (!(await confirmar(t("Excluir atividade"),
          t("\"{titulo}\" será removida do quadro.", { titulo: a.titulo }), { rotulo: t("Excluir") }))) return;
        try {
          await api.del(`/kanban/atividades/${a.id}`);
          await recarregar(root);
        } catch (e) { mostrarErro(e); }
      },
      html: icon("trash", 15),
    })));

  return card;
}

// ---------------------------------------------------------------------------
// Dados
// ---------------------------------------------------------------------------

/**
 * Conclui ou reabre com o estado pedido, nunca "o contrário do que está".
 *
 * A rota alternava: um clique duplo concluía e reabria na hora, e o cartão
 * "não concluía". Com o estado explícito, repetir o clique não desfaz nada.
 * O servidor leva o cartão para a coluna de concluídas (ou de volta).
 */
const concluindo = new Set();
async function concluir(a, concluida) {
  if (concluindo.has(a.id)) return;
  concluindo.add(a.id);
  try {
    await api.post(`/kanban/atividades/${a.id}/concluir`, { concluida });
  } finally {
    concluindo.delete(a.id);
  }
}

async function recarregar(root) {
  try {
    dados = await api.get("/kanban");
  } catch (e) { mostrarErro(e); }
  desenhar(root);
}

/**
 * Move o cartão.
 *
 * `antesDeId` insere imediatamente antes daquele cartão; sem ele, `noFim`
 * põe no fim da coluna. Quem calcula o índice é o servidor — o cliente só
 * descreve o que o usuário fez. Mandar "ordem: 0" sempre era o bug: todo
 * cartão arrastado ia para o topo e os demais não se mexiam.
 */
async function mover(root, atividadeId, bucketId, { antesDeId = null, noFim = false } = {}) {
  try {
    await api.post(`/kanban/atividades/${atividadeId}/mover`, {
      bucket_id: bucketId,
      antes_de_id: antesDeId,
      no_fim: noFim,
    });
    await recarregar(root);
  } catch (e) { mostrarErro(e); }
}

// ---------------------------------------------------------------------------
// Colunas
// ---------------------------------------------------------------------------

const CORES = [
  { valor: "", nome: t("Sem cor") },
  { valor: "#0f9d58", nome: t("Verde") },
  { valor: "#0a7ea4", nome: t("Azul") },
  { valor: "#7c5cff", nome: t("Roxo") },
  { valor: "#d9822b", nome: t("Laranja") },
  { valor: "#c43e6b", nome: t("Rosa") },
  { valor: "#8a8f98", nome: t("Cinza") },
];

let menuAberto = null;

/** Fecha o menu de contexto, se houver. */
function fecharMenu() {
  if (!menuAberto) return;
  document.removeEventListener("mousedown", menuAberto.aoClicar);
  document.removeEventListener("keydown", menuAberto.aoTeclar);
  menuAberto.elemento.remove();
  menuAberto = null;
}

/**
 * Menu de três pontos da coluna.
 *
 * Posicionado por `fixed`, a partir do botão que o abriu — assim não é
 * cortado pelo `overflow` do trilho, que é horizontal.
 */
function abrirMenuBucket(root, bucket, ancora, { recolhida = false, alternarRecolhida = null } = {}) {
  fecharMenu();

  const menu = el("div", { class: "kb kb-menu" },
    alternarRecolhida ? el("button", {
      class: "kb-menu-item",
      onclick: () => { fecharMenu(); alternarRecolhida(); },
    }, el("span", { html: icon(recolhida ? "abrir" : "menos", 16) }), el("span", {}, recolhida ? t("Expandir coluna") : t("Recolher coluna"))) : null,

    ...(podeEditar() ? [el("button", {
      class: "kb-menu-item",
      onclick: () => { fecharMenu(); renomearBucket(root, bucket); },
    }, el("span", { html: icon("edit", 16) }), el("span", {}, t("Renomear"))),

    el("button", {
      class: "kb-menu-item",
      onclick: () => { fecharMenu(); alterarCor(root, bucket); },
    }, el("span", { html: icon("paleta", 16) }), el("span", {}, t("Alterar cor"))),

    el("button", {
      class: "kb-menu-item perigo",
      onclick: () => { fecharMenu(); excluirBucket(root, bucket); },
    }, el("span", { html: icon("trash", 16) }), el("span", {}, t("Arquivar coluna")))] : []));

  document.body.append(menu);

  // Posiciona abaixo do botão, preso à direita da tela se faltar espaço.
  const r = ancora.getBoundingClientRect();
  const largura = 180;
  menu.style.top = `${r.bottom + 6}px`;
  menu.style.left = `${Math.min(r.left, window.innerWidth - largura - 12)}px`;

  const aoClicar = (ev) => {
    if (!menu.contains(ev.target)) fecharMenu();
  };

  // `mousedown` e não `click`: fecha antes de o próximo botão receber o
  // evento, evitando que o menu do anterior fique aberto.
  setTimeout(() => document.addEventListener("mousedown", aoClicar), 0);
  const aoTeclar = (ev) => { if (ev.key === "Escape") fecharMenu(); };
  document.addEventListener("keydown", aoTeclar);

  menuAberto = { elemento: menu, aoClicar, aoTeclar };
}

function alterarCor(root, bucket) {
  const atual = bucket.cor || "";

  const paleta = el("div", { class: "kb-cores" });
  let escolhida = atual;

  for (const c of CORES) {
    const botao = el("button", {
      class: "kb-cor-opcao" + (c.valor === atual ? " escolhida" : "") +
             (c.valor ? "" : " sem-cor"),
      title: c.nome,
      style: c.valor ? `background:${c.valor}` : "",
      onclick: () => {
        escolhida = c.valor;
        for (const outro of paleta.children) {
          outro.classList.toggle("escolhida", outro === botao);
        }
      },
    }, c.valor ? "" : "—");

    paleta.append(botao);
  }

  modal({
    titulo: t("Cor da coluna"),
    abas: [{
      id: "a",
      rotulo: t("Cor"),
      render: () => el("div", {},
        el("p", {
          style: "margin:0 0 14px;font-size:13px;color:var(--md-sys-color-on-surface-variant)",
        }, t("A cor aparece como contorno da coluna.")),
        paleta),
    }],
    acoes: [
      { label: t("Cancelar"), classe: "", onClick: (fechar) => fechar() },
      {
        label: t("Aplicar"),
        classe: "cheio",
        onClick: async (fechar) => {
          try {
            await api.patch(`/kanban/buckets/${bucket.id}`, { cor: escolhida });
            fechar();
            await recarregar(root);
          } catch (e) { mostrarErro(e); }
        },
      },
    ],
  });
}

function criarBucket(root) {
  const entrada = el("input", { placeholder: t("Ex.: Em andamento") });

  modal({
    titulo: t("Nova coluna"),
    abas: [{ id: "a", rotulo: t("Coluna"), render: () => campo(t("Nome da coluna"), entrada) }],
    acoes: [
      { label: t("Cancelar"), classe: "", onClick: (fechar) => fechar() },
      {
        label: t("Criar"),
        classe: "cheio",
        onClick: async (fechar) => {
          const nome = entrada.value.trim();
          if (!nome) { toast(t("Informe o nome.")); return; }
          try {
            await api.post("/kanban/buckets", { nome });
            fechar();
            await recarregar(root);
          } catch (e) { mostrarErro(e); }
        },
      },
    ],
  });
  setTimeout(() => entrada.focus(), 60);
}

function renomearBucket(root, bucket) {
  const entrada = el("input", { value: bucket.nome });

  modal({
    titulo: t("Renomear coluna"),
    abas: [{ id: "a", rotulo: t("Coluna"), render: () => campo(t("Nome da coluna"), entrada) }],
    acoes: [
      { label: t("Cancelar"), classe: "", onClick: (fechar) => fechar() },
      {
        label: t("Salvar"),
        classe: "cheio",
        onClick: async (fechar) => {
          const nome = entrada.value.trim();
          if (!nome) { toast(t("Informe o nome.")); return; }
          try {
            await api.patch(`/kanban/buckets/${bucket.id}`, { nome });
            fechar();
            await recarregar(root);
          } catch (e) { mostrarErro(e); }
        },
      },
    ],
  });
  setTimeout(() => entrada.select(), 60);
}

async function excluirBucket(root, bucket) {
  const quantas = bucket.atividades.length;
  const aviso = quantas
    ? plural(quantas, "A {n} atividade dela vai junto para o arquivo.", "As {n} atividades dela vão junto para o arquivo.")
    : t("A coluna está vazia.");

  const ok = await confirmar(t("Arquivar coluna"),
    [t("A coluna \"{nome}\" sai do quadro.", { nome: bucket.nome }), aviso, t("Nada é apagado: dá para restaurar em Arquivados.")].join("\n\n"),
    { rotulo: t("Arquivar"), perigo: false });

  if (!ok) return;

  try {
    // Sem `com_atividades=true`, o servidor **arquiva** — sai do quadro e
    // continua no banco. O caminho destrutivo existe, mas é explícito e
    // este botão não o usa.
    await api.del(`/kanban/buckets/${bucket.id}`);
    toast(t("Coluna arquivada."));
    await recarregar(root);
  } catch (e) { mostrarErro(e); }
}


/**
 * Lista o que está fora do quadro, com opção de restaurar.
 *
 * ## Por que isto existe
 *
 * Excluir uma coluna levava as atividades junto, sem volta. Arquivar resolve
 * o acidente — mas só resolve se houver como **voltar atrás**. Sem esta
 * tela, arquivado seria apenas "sumiu para sempre, com nome diferente".
 */
async function abrirArquivados(root) {
  let dados;

  try {
    dados = await api.get("/kanban/arquivados");
  } catch (e) {
    mostrarErro(e);
    return;
  }

  const colunas = dados?.buckets || [];
  const atividades = dados?.atividades || [];

  const corpo = el("div", {});

  // --- colunas ---------------------------------------------------------
  corpo.append(el("h3", { class: "kb-secao-titulo" }, t("Colunas arquivadas")));

  if (!colunas.length) {
    corpo.append(el("p", { class: "kb-vazio" }, t("Nenhuma coluna arquivada.")));
  } else {
    for (const b of colunas) {
      corpo.append(el("div", { class: "kb-arq-linha" },
        el("div", { class: "kb-arq-info" },
          el("div", { class: "kb-arq-nome" }, b.nome),
          el("div", { class: "kb-arq-data" },
            `${plural(b.atividades, "{n} atividade", "{n} atividades")} · ${fmtPrazo(b.arquivado_em)}`)),
        el("button", {
          class: "kb-btn pequeno tonal",
          onclick: async (ev) => {
            ev.stopPropagation();
            try {
              await api.post(`/kanban/buckets/${b.id}/restaurar`);
              toast(t("Coluna restaurada."));
              fecharModal();
              await recarregar(root);
            } catch (e) { mostrarErro(e); }
          },
        }, t("Restaurar"))));
    }
  }

  // --- atividades ------------------------------------------------------
  corpo.append(el("h3", {
    class: "kb-secao-titulo",
    style: "margin-top:22px",
  }, t("Atividades arquivadas")));

  if (!atividades.length) {
    corpo.append(el("p", { class: "kb-vazio" }, t("Nenhuma atividade arquivada.")));
  } else {
    for (const a of atividades) {
      corpo.append(el("div", { class: "kb-arq-linha" },
        el("div", { class: "kb-arq-info" },
          el("div", { class: "kb-arq-nome" }, a.titulo),
          el("div", { class: "kb-arq-data" },
            `${a.bucket_nome} · ${fmtPrazo(a.arquivada_em)}`)),
        el("button", {
          class: "kb-btn pequeno tonal",
          onclick: async (ev) => {
            ev.stopPropagation();
            try {
              await api.post(`/kanban/atividades/${a.id}/restaurar`);
              toast(t("Atividade restaurada."));
              fecharModal();
              await recarregar(root);
            } catch (e) { mostrarErro(e); }
          },
        }, t("Restaurar"))));
    }
  }

  modal({
    titulo: t("Arquivados"),
    abas: [{ id: "a", rotulo: t("Arquivados"), render: () => corpo }],
    acoes: [{ label: t("Fechar"), classe: "cheio", onClick: (fechar) => fechar() }],
  });
}

// ---------------------------------------------------------------------------
// Atividades
// ---------------------------------------------------------------------------

/** Sugestões de etiquetas já usadas no quadro, para não nascer "Rede" e "rede ". */
function listaEtiquetas() {
  const usadas = new Map();
  for (const b of dados) for (const a of b.atividades) for (const e of a.etiquetas || []) usadas.set(e.toLowerCase(), e);
  return el("datalist", { id: "kb-etiquetas-usadas" }, ...[...usadas.values()].map((e) => el("option", { value: e })));
}

function separarEtiquetas(texto) {
  return String(texto || "").split(",").map((e) => e.trim()).filter(Boolean).slice(0, 6);
}

function criarAtividade(root, bucketId) {
  const entrada = el("input", { placeholder: t("O que precisa ser feito?") });
  const prazo = el("input", { type: "date" });
  const prioridade = el("select", {},
    el("option", { value: "baixa" }, t("Baixa")), el("option", { value: "normal" }, t("Média")),
    el("option", { value: "alta" }, t("Alta")), el("option", { value: "urgente" }, t("Urgente")));
  prioridade.value = "normal";
  const etiquetas = el("input", { placeholder: t("Rede, Onboarding…"), list: "kb-etiquetas-usadas" });
  const coluna = el("select", {}, ...dados.map((b) => el("option", { value: String(b.id) }, b.nome)));
  coluna.value = String(bucketId);

  modal({
    titulo: t("Nova atividade"),
    abas: [{
      id: "a",
      rotulo: t("Detalhes"),
      render: () => el("div", {},
        campo(t("Título"), entrada),
        campo(t("Coluna"), coluna),
        campo(t("Prazo"), prazo),
        campo(t("Prioridade"), prioridade),
        campo(t("Etiquetas (separadas por vírgula)"), etiquetas),
        listaEtiquetas()),
    }],
    acoes: [
      { label: t("Cancelar"), classe: "", onClick: (fechar) => fechar() },
      {
        label: t("Criar"),
        classe: "cheio",
        onClick: async (fechar) => {
          const titulo = entrada.value.trim();
          if (!titulo) { toast(t("Informe o título.")); return; }
          try {
            await api.post("/kanban/atividades", {
              bucket_id: Number(coluna.value) || bucketId,
              titulo,
              prazo: prazo.value ? `${prazo.value}T12:00:00` : null,
              prioridade: prioridade.value,
              etiquetas: separarEtiquetas(etiquetas.value),
            });
            fechar();
            await recarregar(root);
          } catch (e) { mostrarErro(e); }
        },
      },
    ],
  });
  setTimeout(() => entrada.focus(), 60);
}

/**
 * Seletor próprio: botão que abre uma lista estilizada.
 *
 * Devolve `{ elemento, valor() }`. O `elemento` entra no lugar do `<select>`;
 * `valor()` lê a escolha atual na hora de salvar.
 *
 * `opcoes` é `[{ valor, rotulo }]`.
 */
function seletor(inicial, opcoes, { icone = null, ponto = false, aoMudar = null } = {}) {
  let atual = inicial;
  let aberto = false;

  const rotulo = el("span", { class: "kb-seletor-rotulo" });
  const caixa = el("div", { class: "kb-seletor" });

  const desenhar = () => {
    rotulo.textContent = opcoes.find((o) => o.valor === atual)?.rotulo || "";
  };

  const botao = el("button", {
    type: "button",
    class: "kb-seletor-botao",
    onclick: (ev) => {
      ev.stopPropagation();
      abrir();
    },
  },
    icone ? el("span", { class: "kb-campo-icone-svg", html: icon(icone, 15) }) : null,
    ponto ? el("span", { class: "kb-seletor-ponto" }) : null,
    rotulo,
    el("span", { class: "kb-seletor-seta" }));

  caixa.append(botao);
  desenhar();

  function fechar() {
    if (!aberto) return;
    aberto = false;
    caixa.querySelector(".kb-menu")?.remove();
    document.removeEventListener("mousedown", fora);
  }

  function fora(ev) {
    if (!caixa.contains(ev.target)) fechar();
  }

  function abrir() {
    if (aberto) { fechar(); return; }
    aberto = true;

    const lista = el("div", { class: "kb-menu kb-lista" });
    for (const o of opcoes) {
      lista.append(el("button", {
        type: "button",
        class: "kb-menu-item" + (o.valor === atual ? " escolhido" : ""),
        onclick: () => {
          atual = o.valor;
          desenhar();
          if (aoMudar) aoMudar(atual);
          fechar();
        },
      },
        el("span", { class: "kb-lista-rotulo" }, o.rotulo),
        o.valor === atual ? el("span", { class: "kb-lista-marca", html: icon("check", 14) }) : null));
    }

    caixa.append(lista);
    setTimeout(() => document.addEventListener("mousedown", fora), 0);
  }

  return { elemento: caixa, valor: () => atual };
}

function abrirAtividade(root, a) {
  let itens = a.itens || [];
  const escolhidos = new Set((a.responsaveis || []).map((r) => r.usuario_id));
  const podeAtribuir = state.isAdmin;

  const entradaTitulo = el("input", { value: a.titulo });
  const entradaDesc = el("textarea", {
    rows: "4",
    placeholder: t("Adicione uma descrição"),
  });
  entradaDesc.value = a.descricao || "";

  const campoInicio = el("input", {
    type: "date",
    value: a.data_inicio ? new Date(a.data_inicio).toISOString().slice(0, 10) : "",
  });
  const campoPrazo = el("input", {
    type: "date",
    value: a.prazo ? new Date(a.prazo).toISOString().slice(0, 10) : "",
  });
  const campoEtiquetas = el("input", {
    value: (a.etiquetas || []).join(", "),
    placeholder: t("Rede, Onboarding…"),
    list: "kb-etiquetas-usadas",
  });
  const campoAguardando = el("input", {
    value: a.aguardando || "",
    placeholder: t("Ex.: esperando 2 fornecedores"),
    maxlength: "200",
  });
  const rotuloProgresso = el("b", {}, `${a.progresso || 0}%`);
  const campoProgresso = el("input", {
    type: "range", min: "0", max: "100", step: "10", value: String(a.progresso || 0),
    "aria-label": t("Progresso"),
    oninput: (ev) => { rotuloProgresso.textContent = `${ev.target.value}%`; },
  });

  // --- status e prioridade ---------------------------------------------
  const corPrio = {
    baixa: "var(--k-texto-fraco)",
    normal: "var(--k-acento)",
    alta: "#d9822b",
    urgente: "#a4262c",
  };
  const seletorPrioridade = seletor(a.prioridade || "normal", [
    { valor: "baixa", rotulo: t("Baixa") },
    { valor: "normal", rotulo: t("Normal") },
    { valor: "alta", rotulo: t("Alta") },
    { valor: "urgente", rotulo: t("Urgente") },
  ], {
    icone: "bandeira",
    ponto: true,
    aoMudar: () => pintarPrioridade(),
  });

  function pintarPrioridade() {
    const ponto = seletorPrioridade.elemento.querySelector(".kb-seletor-ponto");
    if (ponto) ponto.style.background = corPrio[seletorPrioridade.valor()] || "";
  }

  // O status é derivado do que já existe: concluída ou não. Criar um campo
  // novo no banco só para repetir a mesma informação seria duplicação.
  const seletorStatus = seletor(a.concluida ? "concluida" : "aberta", [
    { valor: "aberta", rotulo: t("Em aberto") },
    { valor: "concluida", rotulo: t("Concluída") },
  ], { icone: "check" });

  const seletorBucket = seletor(String(a.bucket_id),
    dados.map((b) => ({ valor: String(b.id), rotulo: b.nome })),
    { icone: "kanban" });

  // --- checklist --------------------------------------------------------
  const listaItens = el("div", {});
  const contador = el("span", { class: "kb-secao-contagem" });

  const desenharItens = () => {
    listaItens.innerHTML = "";
    const feitos = itens.filter((i) => i.feito).length;
    contador.textContent = t("({feitos} de {n} itens concluídos)", { feitos, n: itens.length });

    if (!itens.length) {
      listaItens.append(el("p", { class: "kb-vazio" }, t("Nenhum item ainda.")));
      return;
    }

    for (const item of itens) {
      listaItens.append(el("div", { class: "kb-item" },
        el("input", {
          type: "checkbox",
          checked: item.feito ? "checked" : null,
          onchange: async () => {
            try {
              const r = await api.post(`/kanban/itens/${item.id}/alternar`);
              itens = r.itens;
              desenharItens();
              await recarregar(root);
            } catch (e) { mostrarErro(e); }
          },
        }),
        el("span", { class: "kb-item-texto" + (item.feito ? " riscado" : "") },
          item.texto),
        el("button", {
          class: "kb-remover",
          title: t("Remover"),
          style: "position:static;opacity:0;width:22px;height:22px",
          onclick: async () => {
            try {
              await api.del(`/kanban/itens/${item.id}`);
              itens = itens.filter((x) => x.id !== item.id);
              desenharItens();
              await recarregar(root);
            } catch (e) { mostrarErro(e); }
          },
          html: icon("trash", 14),
        })));
    }
  };
  desenharItens();

  const novoItem = el("input", {
    class: "kb-add-item",
    placeholder: t("Adicionar um item"),
    onkeydown: async (ev) => {
      if (ev.key !== "Enter") return;
      ev.preventDefault();
      const texto = ev.target.value.trim();
      if (!texto) return;
      try {
        const r = await api.post(`/kanban/atividades/${a.id}/itens`, { texto });
        itens = r.itens;
        ev.target.value = "";
        desenharItens();
        await recarregar(root);
      } catch (e) { mostrarErro(e); }
    },
  });

  // --- responsáveis -----------------------------------------------------
  const avatares = el("div", { class: "kb-membros" });

  const desenharAvatares = () => {
    avatares.innerHTML = "";
    const marcar = (a.responsaveis || []).filter((r) => escolhidos.has(r.usuario_id));

    for (const r of marcar) {
      avatares.append(el("span", {
        class: "kb-avatar grande",
        title: r.nome,
        style: `background:${corDoAvatar(r.nome)}`,
      }, iniciais(r.nome)));
    }

    if (podeAtribuir) {
      avatares.append(el("button", {
        class: "kb-add-membro",
        title: t("Adicionar responsável"),
        onclick: () => abrirResponsaveis(),
      }, "+"));
    } else if (!marcar.length) {
      avatares.append(el("span", { class: "kb-vazio" }, t("Sem responsável")));
    }
  };
  desenharAvatares();

  function abrirResponsaveis() {
    const opcoes = el("div", {});
    for (const u of usuarios) {
      opcoes.append(el("label", { class: "kb-pessoa" },
        el("input", {
          type: "checkbox",
          checked: escolhidos.has(u.id) ? "checked" : null,
          onchange: (ev) => {
            if (ev.target.checked) escolhidos.add(u.id);
            else escolhidos.delete(u.id);
          },
        }),
        el("span", {
          class: "kb-avatar",
          style: `background:${corDoAvatar(u.nome)}`,
        }, iniciais(u.nome)),
        el("span", { class: "kb-pessoa-nome" }, u.nome)));
    }

    modal({
      titulo: t("Responsáveis"),
      abas: [{ id: "a", rotulo: t("Pessoas"), render: () => opcoes }],
      acoes: [
        { label: t("Cancelar"), classe: "", onClick: (fechar) => fechar() },
        {
          label: t("Aplicar"),
          classe: "cheio",
          onClick: async (fechar) => {
            try {
              await api.post(`/kanban/atividades/${a.id}/responsaveis`,
                { usuario_ids: [...escolhidos] });
              a.responsaveis = usuarios
                .filter((u) => escolhidos.has(u.id))
                .map((u) => ({ usuario_id: u.id, nome: u.nome, email: u.email || "" }));
              desenharAvatares();
              fechar();
              await recarregar(root);
            } catch (e) { mostrarErro(e); }
          },
        },
      ],
    });
  }

  // --- corpo ------------------------------------------------------------
  const corpo = el("div", { class: "kb-detalhe" });

  // Título grande com círculo de status.
  const circulo = el("button", {
    class: "kb-status-circulo" + (a.concluida ? " feito" : ""),
    title: a.concluida ? t("Reabrir") : t("Concluir"),
    onclick: async () => {
      try {
        await concluir(a, !a.concluida);
        await recarregar(root);
        fecharModal();
      } catch (e) { mostrarErro(e); }
    },
  });

  corpo.append(el("div", { class: "kb-detalhe-titulo" },
    circulo,
    el("input", {
      class: "kb-titulo-grande",
      value: a.titulo,
      oninput: (ev) => { a._novoTitulo = ev.target.value; },
    })));

  corpo.append(el("p", { class: "kb-meta" },
    a.criado_por ? t("Criado por {criado_por}", { criado_por: a.criado_por }) : t("Atividade do quadro"),
    a.concluida_em ? " · " + t("concluída") : ""));
  corpo.append(el("div", { class: "kb-membros-linha" }, avatares));

  // Campos em grelha.
  corpo.append(el("div", { class: "kb-grelha-campos" },
    campoComIcone("check", t("Status"), seletorStatus.elemento),
    campoComIcone("bandeira", t("Prioridade"), seletorPrioridade.elemento),
    campoComIcone("calendario", t("Data de início"), campoInicio),
    campoComIcone("calendario", t("Data de conclusão"), campoPrazo),
    campoComIcone("kanban", t("Bucket"), seletorBucket.elemento, true),
    campoComIcone("tag", t("Etiquetas (separadas por vírgula)"), el("div", {}, campoEtiquetas, listaEtiquetas()), true),
    campoComIcone("historico", t("Aguardando"), campoAguardando, true),
    campoComIcone("graficos", t("Progresso"), el("div", { class: "kb-faixa" }, campoProgresso, rotuloProgresso), true)));

  corpo.append(el("div", { class: "kb-secao" },
    el("h3", { class: "kb-secao-titulo" }, t("Descrição")),
    entradaDesc));

  corpo.append(el("div", { class: "kb-secao" },
    el("h3", { class: "kb-secao-titulo" },
      t("Lista de verificação") + " ", contador),
    listaItens,
    novoItem));

  pintarPrioridade();

  // --- monta o modal ----------------------------------------------------
  fecharModal();

  const caixa = el("div", { class: "kb-modal kb-modal-tarefa" },
    el("div", { class: "kb-tarefa-topo" },
      el("span", { class: "kb-tarefa-plano" }, t("Atividades da equipe")),
      el("span", { style: "flex:1" }),
      el("button", {
        class: "kb-fechar", title: t("Fechar"),
        onclick: () => fecharModal(),
        html: icon("close", 17),
      })),
    el("div", { class: "kb-modal-corpo" }, corpo),
    podeEditar() ? el("div", { class: "kb-modal-pe" },
      // Só Salvar neste rodapé.
      //
      // Concluir saiu: é o checkbox do cartão, e o botão fechava o modal
      // sem salvar o que estava editado — dois caminhos para o mesmo gesto,
      // um deles destruindo o trabalho.
      //
      // Excluir saiu: vive no cartão e no menu da coluna, longe do Salvar.
      el("button", {
        class: "kb-btn pequeno cheio",
        onclick: async () => {
          try {
            await api.patch(`/kanban/atividades/${a.id}`, {
              bucket_id: Number(seletorBucket.valor()),
              titulo: (a._novoTitulo ?? a.titulo).trim() || a.titulo,
              descricao: entradaDesc.value.trim() || null,
              data_inicio: campoInicio.value ? `${campoInicio.value}T12:00:00` : null,
              prazo: campoPrazo.value ? `${campoPrazo.value}T12:00:00` : null,
              prioridade: seletorPrioridade.valor(),
              progresso: Number(campoProgresso.value) || 0,
              etiquetas: separarEtiquetas(campoEtiquetas.value),
              aguardando: campoAguardando.value.trim(),
            });

            // Status "concluída" é aplicado depois, porque a rota de concluir
            // é alternada — comparar evita fechar uma tarefa já fechada.
            const querConcluida = seletorStatus.valor() === "concluida";
            if (querConcluida !== a.concluida) {
              await concluir(a, querConcluida);
            }

            fecharModal();
            await recarregar(root);
          } catch (e) { mostrarErro(e); }
        },
      },
        el("span", { html: icon("check", 15) }),
        el("span", {}, t("Salvar")))) : null);
  corpo.inert = !podeEditar();

  const fundo = el("div", {
    class: "kb kb-fundo",
    onclick: (ev) => { if (ev.target === fundo) fecharModal(); },
  }, caixa);

  modalAberto = fundo;
  document.body.append(fundo);

  const aoTeclar = (ev) => {
    if (ev.key === "Escape") fecharModal();
    if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) {
      caixa.querySelector(".kb-modal-pe .kb-btn.cheio")?.click();
    }
  };
  document.addEventListener("keydown", aoTeclar);
  fundo._aoTeclar = aoTeclar;

  setTimeout(() => {
    const campo = caixa.querySelector(".kb-titulo-grande");
    if (campo) { campo.focus(); campo.setSelectionRange(campo.value.length, campo.value.length); }
  }, 60);
}

/** Campo com ícone à esquerda, como os seletores do Planner. */
function campoComIcone(nomeIcone, rotulo, entrada, larguraToda = false) {
  // O seletor próprio já desenha a própria caixa e o próprio ícone; envolver
  // de novo criaria borda dentro de borda e dois ícones.
  const jaTemCaixa = entrada.classList?.contains("kb-seletor");

  return el("div", {
    class: "kb-campo-icone" + (larguraToda ? " largura-toda" : ""),
  },
    el("label", {}, rotulo),
    jaTemCaixa
      ? entrada
      : el("div", { class: "kb-campo-caixa" },
          el("span", { class: "kb-campo-icone-svg", html: icon(nomeIcone, 15) }),
          entrada));
}

