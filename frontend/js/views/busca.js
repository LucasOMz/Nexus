/**
 * Busca global (Ctrl+K) — acha dados, telas **e** ações.
 *
 * ```
 * "latitude 54"  →  Ativos · 4               ← consulta a API
 *                   Telas e ações:
 *                     Ver todos em Ativos     ← leva à lista já filtrada
 *                     Abrir manutenção para PAT-1047
 * "contratos"    →  Contratos (tela)          ← local, sem ir ao servidor
 * "> novo"       →  só ações: Novo ativo …
 * ```
 *
 * As telas e as ações são **locais**: já estão no cliente, e procurar por elas
 * no servidor gastaria uma requisição por tecla para responder algo que o
 * navegador já sabe. Também funcionam **offline**.
 *
 * ## Quem vem primeiro
 *
 * Quem digita "contratos" quer **abrir a tela**; quem digita "latitude 54"
 * quer **o equipamento**. Por isso uma tela cujo nome começa com o termo vem
 * antes dos dados; nos outros casos, os dados vêm antes e as telas e ações
 * ficam embaixo — como no Enter, que abre o primeiro da lista.
 *
 * @module views/busca
 */
import { api } from "../api.js";
import { ehDeInventario, inventariosDoModulo, modulosDoInventario } from "../niveis.js";
import { ICONE_INVENTARIO, ROTULO_INVENTARIO, state } from "../state.js";
import { el, icon } from "../ui.js";
import { plural, t, tServidor } from "../idioma.js";

// Espera o usuário parar de digitar antes de consultar. Sem isto, "notebook"
// dispararia 8 requisições — uma por tecla.
const ESPERA_MS = 220;
const MINIMO = 2;

let aberto = null;

/** As telas do sistema (o `MODULOS` do `app.js`). */
let TELAS = {};

/**
 * Ações que a busca oferece. `pode` decide se aparecem para quem está logado;
 * `palavras` ajudam a achar ("chamado" acha "Abrir manutenção").
 */
const ACOES = [
  ...Object.keys(ROTULO_INVENTARIO).map((d) => ({ id: `novo-${d}`, titulo: state.itensDe(d).novo, icone: "add", rota: `#/ativos?novo=1&inventario=${d}`,
    palavras: "cadastrar criar ativo equipamento incluir", pode: () => state.podeEditar("ativos") && state.podeInventario(d) && (state.geral || state.dominio === d) })),
  { id: "manutencao", titulo: t("Abrir manutenção"), icone: "manutencoes", rota: "#/manutencoes?novo=1",
    palavras: "chamado conserto reparo defeito os", pode: () => state.podeEditar("manutencoes") },
  { id: "ler", titulo: t("Ler etiqueta (QR)"), icone: "qr", rota: "#/scanner",
    palavras: "scanner leitura camera conferir", pode: () => state.podeModulo("scanner") },
  { id: "relatorio-status", titulo: t("Relatório · Ativos por status"), icone: "relatorios", rota: "#/relatorios",
    palavras: "grafico situacao estoque uso dashboard", pode: () => state.podeModulo("relatorios") },
  { id: "transferir", titulo: t("Transferir ativo entre plantas"), icone: "movimentacoes", rota: "#/movimentacoes",
    palavras: "enviar mover planta filial", pode: () => state.podeModulo("movimentacoes") },
  { id: "avisos", titulo: t("Ver avisos"), icone: "bell", rota: "#/avisos",
    palavras: "notificacoes alertas sino", pode: () => state.podeModulo("avisos") },
];

export function buscaAberta() {
  return aberto !== null;
}

export function fecharBusca() {
  if (!aberto) return;
  aberto.overlay.remove();
  document.removeEventListener("keydown", aberto.teclas, true);
  aberto = null;
}

/** Sem caixa e sem acento: "manutencoes" acha "Manutenções". */
function normalizar(texto) {
  return String(texto || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
}

function podeVer(fn) {
  try { return fn(); } catch { return true; }   // sem estado de permissão (boot): não bloqueia
}

/** Todas as palavras do termo aparecem no texto? */
function casa(texto, termo) {
  const alvo = normalizar(texto);
  return normalizar(termo).split(/\s+/).filter(Boolean).every((p) => alvo.includes(p));
}

/** Onde o módulo abre. O que é de inventário aparece uma vez para cada um. */
function enderecos(id, meta) {
  if (!ehDeInventario(id)) return [{ titulo: meta.rotulo, rota: `#/${id}`, icone: meta.icone || "home" }];
  const possiveis = inventariosDoModulo(id);
  const lista = !state.geral && modulosDoInventario().includes(id) ? [state.dominio] : possiveis;
  return lista.map((d) => ({ titulo: id === "ativos" ? state.itensDe(d).lista : meta.rotulo, rota: `#/${id}?inventario=${d}`,
    icone: id === "ativos" ? ICONE_INVENTARIO[d] : meta.icone, lado: ROTULO_INVENTARIO[d] }));
}

function telasQueCasam(termo) {
  const alvo = normalizar(termo);
  const saida = [];
  for (const [id, meta] of Object.entries(TELAS)) {
    if (!meta?.rotulo || !podeVer(() => state.podeModulo(id))) continue;
    for (const tela of enderecos(id, meta)) {
      // Sem nada digitado, na parte geral, os módulos dos inventários não entram: seriam muitas linhas repetidas.
      if (!alvo && state.geral && ehDeInventario(id)) continue;
      if (!alvo || casa(`${tela.titulo} ${meta.completo || ""} ${tela.lado || ""} ${id}`, alvo)) saida.push({ ...tela, comeca: normalizar(tela.titulo).startsWith(alvo) });
    }
  }
  if (state.podeModulo("ativos") || state.podeModulo("produtos")) {
    for (const d of state.inventariosPermitidos()) {
      if (!alvo || casa(ROTULO_INVENTARIO[d], alvo)) saida.push({ titulo: ROTULO_INVENTARIO[d], rota: `#/inventario?inventario=${d}`,
        icone: ICONE_INVENTARIO[d], lado: t("Inventário"), comeca: normalizar(ROTULO_INVENTARIO[d]).startsWith(alvo) });
    }
  }
  saida.sort((a, b) => (b.comeca - a.comeca) || a.titulo.localeCompare(b.titulo, "pt-BR"));
  return saida;
}

function acoesQueCasam(termo) {
  return ACOES.filter((a) => podeVer(a.pode) && (!termo || casa(`${a.titulo} ${a.palavras}`, termo)));
}

/** Encurta o termo para caber na frase "Ver todos os "…" em Ativos". */
function resumo(termo) {
  const curto = termo.length > 14 ? `${termo.slice(0, 12)}…` : termo;
  return curto.charAt(0).toUpperCase() + curto.slice(1);
}

export function abrirBusca() {
  if (state.soRh) return; // esta conta não tem o que buscar fora da própria tela
  if (aberto) { aberto.campo.focus(); return; }

  const campo = el("input", {
    class: "busca-campo", type: "search", autocomplete: "off", spellcheck: "false",
    placeholder: t("Buscar ativo, patrimônio ou ir para um módulo"),
    "aria-label": t("Buscar"), role: "combobox", "aria-expanded": "true", "aria-controls": "busca-lista",
  });
  const lista = el("div", { class: "busca-lista", id: "busca-lista", role: "listbox" });
  const rodape = el("div", { class: "busca-rodape" },
    el("span", { class: "busca-dicas" },
      el("span", {}, el("kbd", {}, "↑↓"), " " + t("navegar")),
      el("span", {}, el("kbd", {}, t("Enter")), " " + t("abrir")),
      el("span", {}, el("kbd", {}, ">"), " " + t("só ações"))),
    el("span", { class: "busca-ajuda" }, t("Busca por patrimônio, série, IMEI, telefone, pessoa ou tela")));

  const caixa = el("div", { class: "busca-caixa card elevated", role: "dialog", "aria-label": t("Busca") },
    el("div", { class: "busca-topo" },
      el("span", { class: "busca-lupa", html: icon("search", 22) }),
      campo,
      el("kbd", { class: "busca-esc", title: t("Fechar") }, t("Esc"))),
    lista,
    rodape);
  const overlay = el("div", { class: "busca-overlay", onclick: (e) => { if (e.target === overlay) fecharBusca(); } }, caixa);

  let destacado = 0;
  let itens = [];
  let timer = null;
  // Só a última consulta pode pintar: uma resposta lenta de "lat" não pode
  // sobrescrever a de "latitude".
  let geracao = 0;

  function grupoDeDados(g) {
    return { nome: `${tServidor(g.nome)} · ${g.total ?? g.itens.length}`,
      itens: g.itens.map((it) => ({ ...it, icone: it.icone || "search" })) };
  }

  /** `dados` pode ser `null`: telas e ações aparecem mesmo sem a API. */
  function pintar(dados, entrada) {
    lista.innerHTML = "";
    itens = [];
    destacado = 0;

    const soAcoes = entrada.startsWith(">");
    const termo = (soAcoes ? entrada.slice(1) : entrada).trim();
    const grupos = [];

    if (soAcoes) {
      const acoes = acoesQueCasam(termo);
      if (acoes.length) grupos.push({ nome: t("Ações"), itens: acoes });
    } else if (!termo) {
      const acoes = acoesQueCasam("");
      if (acoes.length) grupos.push({ nome: t("Ações"), itens: acoes });
      grupos.push({ nome: t("Telas"), itens: telasQueCasam("") });
    } else {
      const telas = telasQueCasam(termo).slice(0, 6);
      const ativos = (dados?.grupos || []).find((g) => g.nome === "Ativos");
      const extras = [];
      if (ativos?.total) {
        const por = dados.por_inventario || { [state.dominio]: ativos.total };
        for (const [d, n] of Object.entries(por)) {
          extras.push({ titulo: t("Ver todos os \"{termo}\" em {inventario}", { termo: resumo(termo), inventario: ROTULO_INVENTARIO[d] }), icone: "filter",
            rota: `#/ativos?busca=${encodeURIComponent(termo)}&inventario=${d}`, lado: plural(n, "{n} resultado", "{n} resultados") });
        }
        const primeiro = ativos.itens[0];
        const id = /[?&]id=(\d+)/.exec(primeiro?.rota || "")?.[1];
        if (id && podeVer(ACOES.find((a) => a.id === "manutencao").pode)) {
          extras.push({ titulo: t("Abrir manutenção para {titulo}", { titulo: primeiro.titulo.split(" · ")[0] }), icone: "manutencoes",
            rota: `#/manutencoes?novo=1&ativo=${id}` });
        }
      }
      const linhas = (dados?.grupos || []).find((g) => g.nome === "Linhas");
      if (linhas && linhas.total > linhas.itens.length) {
        extras.push({ titulo: t("Ver todas as linhas com \"{termo}\"", { termo: resumo(termo) }), icone: "filter",
          rota: `#/linhas?busca=${encodeURIComponent(termo)}`, lado: plural(linhas.total, "{n} resultado", "{n} resultados") });
      }
      const acoes = acoesQueCasam(termo).filter((a) => !(extras.some((x) => x.icone === "manutencoes") && a.id === "manutencao"));
      const telasEAcoes = [...extras, ...telas, ...acoes];

      const telaPrimeiro = telas[0]?.comeca;
      const dadosAgrupados = (dados?.grupos || []).map(grupoDeDados);
      if (telaPrimeiro && telasEAcoes.length) grupos.push({ nome: t("Telas e ações"), itens: telasEAcoes });
      grupos.push(...dadosAgrupados);
      if (!telaPrimeiro && telasEAcoes.length) grupos.push({ nome: t("Telas e ações"), itens: telasEAcoes });
    }

    if (!grupos.some((g) => g.itens.length)) {
      const msg = soAcoes ? t("Nenhuma ação com esse nome.")
        : termo.length < MINIMO ? t("Digite ao menos 2 letras para buscar nos dados.")
          : t("Nada encontrado. Tente o patrimônio, a série ou o nome da pessoa.");
      lista.append(el("p", { class: "busca-vazio muted" }, msg));
      return;
    }

    for (const g of grupos) {
      if (!g.itens.length) continue;
      lista.append(el("p", { class: "busca-grupo" }, g.nome));
      for (const it of g.itens) {
        const i = itens.length;
        const linha = el("button", {
          type: "button", class: "busca-item", role: "option", id: `busca-op-${i}`,
          onclick: () => ir(it.rota),
          onmousemove: () => { if (destacado !== i) { destacado = i; marcar(); } },
        },
          el("span", { class: "busca-item-icone", html: icon(it.icone || "search", 20) }),
          el("span", { class: "busca-item-texto" },
            el("span", { class: "busca-item-titulo" }, it.titulo),
            it.detalhe ? el("span", { class: "busca-item-detalhe" }, tServidor(it.detalhe)) : null),
          it.lado ? el("span", { class: "busca-item-lado" }, it.lado) : null,
          el("kbd", { class: "busca-item-enter" }, t("Enter")));
        itens.push({ el: linha, rota: it.rota });
        lista.append(linha);
      }
    }
    marcar();
  }

  function marcar() {
    itens.forEach((it, i) => {
      it.el.classList.toggle("destacado", i === destacado);
      it.el.setAttribute("aria-selected", i === destacado ? "true" : "false");
    });
    if (itens[destacado]) {
      campo.setAttribute("aria-activedescendant", itens[destacado].el.id);
      itens[destacado].el.scrollIntoView({ block: "nearest" });
    }
  }

  function ir(rota) {
    fecharBusca();
    location.hash = String(rota).replace(/^#/, "");
  }

  async function consultar() {
    const entrada = campo.value.trim();
    const termo = entrada.replace(/^>/, "").trim();
    if (entrada.startsWith(">") || termo.length < MINIMO) { pintar(null, entrada); return; }

    const meu = ++geracao;
    try {
      let dados = null;
      if (!state.soDadosBasicos && (!state.escopoAcesso || state.podeModulo("ativos"))) {
        dados = await api.get("/busca", { q: termo });
      } else if (state.podeModulo("ativos")) {
        const ativos = await api.get("/ativos", { dominio: state.dominio, search: termo, size: 5 });
        const lista = ativos.items.map((a) => ({
          titulo: [a.patrimonio || a.numero_serie, [a.marca, a.modelo].filter(Boolean).join(" ")].filter(Boolean).join(" · "),
          detalhe: a.hostname || "", rota: `#/ativos?id=${a.id}`, icone: "ativos" }));
        dados = { total: ativos.total, grupos: lista.length ? [{ nome: t("Ativos"), total: ativos.total, itens: lista }] : [] };
      }
      if (meu !== geracao) return;
      pintar(dados, entrada);
    } catch (e) {
      if (meu !== geracao) return;
      pintar(null, entrada);   // as telas e ações continuam úteis sem a API
      if (!itens.length) {
        lista.innerHTML = "";
        lista.append(el("p", { class: "busca-vazio text-error" }, e.message));
      }
    }
  }

  campo.addEventListener("input", () => {
    clearTimeout(timer);
    const entrada = campo.value.trim();
    // Telas e ações respondem na hora; os dados, depois da pausa.
    if (entrada.startsWith(">") || entrada.length < MINIMO) { geracao++; pintar(null, entrada); return; }
    timer = setTimeout(consultar, ESPERA_MS);
  });

  function teclas(e) {
    if (e.key === "Escape") { e.preventDefault(); fecharBusca(); return; }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!itens.length) return;
      destacado = (destacado + (e.key === "ArrowDown" ? 1 : -1) + itens.length) % itens.length;
      marcar();
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      if (itens[destacado]) ir(itens[destacado].rota);
    }
  }

  document.addEventListener("keydown", teclas, true);
  document.body.append(overlay);
  aberto = { overlay, campo, teclas };
  campo.focus();
  pintar(null, "");
}

/**
 * Liga o atalho global Ctrl+K (Cmd+K no Mac). O `preventDefault` é essencial:
 * sem ele, o atalho do navegador vence e a busca nunca abre.
 */
export function ligarAtalhoDeBusca(modulos = null) {
  if (modulos) TELAS = modulos;
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      if (!state.access) return;
      abrirBusca();
    }
  });
}
