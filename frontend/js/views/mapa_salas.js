/**
 * Mapa 3D por departamento: cada departamento tem o seu mapa, escolhido no
 * seletor do topo. O gestor da área só recebe do servidor os departamentos dele,
 * então só vê o próprio parque; a TI escolhe entre todos.
 *
 * Cada departamento da planta é uma sala — não precisa de desenho. Mostra onde está cada
 * equipamento, como estão as impressoras e o que a última contagem achou
 * fora do lugar. Na consulta a sala aparece sozinha, do tamanho que o conteúdo
 * pede; em "Editar planta" a TI vê o andar inteiro, arrasta e redimensiona as
 * salas e define o andar.
 */
import { api } from "../api.js";
import { ctx } from "../context.js";
import { state } from "../state.js";
import { confirmSheet, dialog, el, emptyState, icon, mostrarErro, toast } from "../ui.js";
import { abrirMonitoramentoImpressora } from "./monitor_impressoras.js";
import { IDIOMA, LOCALE, plural, t, tServidor } from "../idioma.js";

const NS = "http://www.w3.org/2000/svg";
const ESCALA = 14;                    // pixels por metro antes do zoom
const COS = Math.cos(Math.PI / 6);
const SIN = 0.5;
const SEM_ANDAR = "";

const CHAVE_CAMADAS = "nexus.mapa.camadas";
const camadas = { ativos: true, impressoras: true, alertas: true, rede: true, estacoes: true, ...lerJson(CHAVE_CAMADAS) };
let rotacao = 0;

// Altura, em pixels, de um metro "para cima" na perspectiva isométrica.
const ALTURA = ESCALA * 0.9;
const MAX_ESTACOES = 14;

/**
 * Volume de cada tipo de equipamento: [largura, profundidade, base, altura, classe], em metros.
 * Um tipo pode ter mais de uma peça (a mesa e o monitor em cima dela).
 */
const VOLUMES = {
  desktop: [[1.2, 0.7, 0, 0.74, "mesa"], [0.55, 0.12, 0.74, 0.42, "tela"]],
  notebook: [[1.1, 0.65, 0, 0.74, "mesa"], [0.38, 0.28, 0.74, 0.05, "tela"]],
  printer: [[0.65, 0.55, 0, 0.95, "impressora"]],
  switch: [[0.6, 0.5, 0, 0.9, "suporte"], [0.62, 0.38, 0.9, 0.14, "rede"]],
  router: [[0.5, 0.4, 0, 0.9, "suporte"], [0.42, 0.3, 0.9, 0.12, "rede"]],
  firewall: [[0.6, 0.5, 0, 0.9, "suporte"], [0.55, 0.36, 0.9, 0.12, "seguranca"]],
  rack: [[0.7, 0.8, 0, 2.0, "rack"]],
  server: [[0.5, 0.75, 0, 1.0, "rack"]],
  ap: [[0.45, 0.45, 2.55, 0.08, "wifi"]],
  antenna: [[0.14, 0.14, 0, 2.3, "mastro"], [0.36, 0.1, 1.9, 0.6, "wifi"]],
  camera: [[0.26, 0.26, 2.45, 0.22, "camera"]],
  nobreak: [[0.32, 0.45, 0, 0.5, "energia"]],
};

const ICONE_TIPO = {
  printer: "print", switch: "switchRede", router: "switchRede", firewall: "shield", rack: "server", server: "server",
  ap: "wifi", antenna: "antena", camera: "camera", nobreak: "bateria", phone: "telefone", monitor: "tela",
  projector: "tela", smartphone: "celular", tablet: "celular", scanner: "scanner", notebook: "notebook", desktop: "ativos",
};
const iconeTipo = (tipo) => ICONE_TIPO[tipo] || "ativos";
const normalizar = (v) => String(v ?? "").normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();

function lerJson(chave) {
  try { return JSON.parse(localStorage.getItem(chave) || "{}"); } catch { return {}; }
}

function svg(tag, attrs = {}, ...filhos) {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) n.setAttribute(k, v);
  for (const f of filhos) if (f) n.append(f);
  return n;
}


function haDias(iso) {
  if (!iso) return "";
  const dias = Math.floor((Date.now() - new Date(iso)) / 86400000);
  return dias < 1 ? t("hoje") : dias === 1 ? t("ontem") : plural(dias, "há {n} dia", "há {n} dias");
}

function hora(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return Date.now() - d < 86400000
    ? d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString(LOCALE);
}

// ---------------------------------------------------------------------------
// Encaixe automático das salas sem retângulo
// ---------------------------------------------------------------------------
function encaixar(salas) {
  const temRet = (s) => s.x !== null && s.largura;
  const fixas = salas.filter(temRet).map((s) => ({ ...s, ret: { x: s.x, y: s.y, w: s.largura, h: s.altura } }));
  const livres = salas.filter((s) => !temRet(s)).sort((a, b) => b.ativos - a.ativos || a.nome.localeCompare(b.nome, "pt-BR"));
  const areas = livres.map((s) => 34 + 8 * Math.min(s.ativos, 40));
  const largura = Math.max(30, ...fixas.map((s) => s.ret.x + s.ret.w),
    Math.round(Math.sqrt(areas.reduce((termo, a) => termo + a, 0)) * 1.3));
  let y = fixas.length ? Math.max(...fixas.map((s) => s.ret.y + s.ret.h)) + 2 : 0;
  let x = 0;
  let linha = 0;
  const encaixadas = livres.map((s, i) => {
    const w = Math.max(6, Math.round(Math.sqrt(areas[i] * 1.5)));
    const h = Math.max(4, Math.round(areas[i] / w));
    if (x > 0 && x + w > largura) { x = 0; y += linha + 2; linha = 0; }
    const ret = { x, y, w, h };
    x += w + 0.6;
    linha = Math.max(linha, h);
    return { ...s, ret };
  });
  return [...fixas, ...encaixadas];
}

function limites(salas) {
  if (!salas.length) return { x: 0, y: 0, w: 20, h: 14 };
  const x0 = Math.min(...salas.map((s) => s.ret.x)) - 1.5;
  const y0 = Math.min(...salas.map((s) => s.ret.y)) - 1.5;
  const x1 = Math.max(...salas.map((s) => s.ret.x + s.ret.w)) + 1.5;
  const y1 = Math.max(...salas.map((s) => s.ret.y + s.ret.h)) + 1.5;
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}

/** Gira o retângulo em passos de 90° dentro dos limites do andar. */
function girarRet(r, b, passos) {
  let { x, y, w, h } = { x: r.x - b.x, y: r.y - b.y, w: r.w, h: r.h };
  let W = b.w, H = b.h;
  for (let i = 0; i < passos; i++) {
    [x, y, w, h] = [H - y - h, x, h, w];
    [W, H] = [H, W];
  }
  return { x, y, w, h };
}

// ---------------------------------------------------------------------------
// Tela
// ---------------------------------------------------------------------------
export async function renderMapaSalas(root, planta, { plantas, abrirDetalhada }) {
  ctx.setTitle(t("Mapa 3D"));
  ctx.setFab(null);
  const ciclo = new AbortController();
  const { signal } = ciclo;
  ctx.limpar = () => ciclo.abort();
  signal.addEventListener("abort", () => { vista3d?.destruir(); vista3d = null; });

  const podeMonitorar = state.podeModulo("monitor") && state.podeInventario("impressora");
  const chaveAndar = `nexus.mapa.andar.${planta}`;
  const chaveDepto = `nexus.mapa.depto.${planta}`;
  let dados = null;
  let andar = null;
  let selecionada = null;
  let editando = false;
  let rascunho = null;              // salas em edição: id -> {andar, ret}
  let vista = null;                 // {x, y, w, h} do viewBox
  let destaque = null;              // ativo encontrado pela busca
  let focar = null;                 // sala para aproximar no próximo desenho
  let vista3d = null;               // cena 3D da visão por departamento (WebGL)
  let modulo3d = null;
  let versaoDados = 0;
  // "Ver no mapa" (ficha do ativo): #/mapa?ativo=ID.
  let pedidoAtivo = Number(new URLSearchParams(location.hash.split("?")[1] || "").get("ativo")) || null;
  const unidade = plantas.find((p) => p.id === Number(planta));
  const nomePlanta = unidade?.nome || unidade?.sigla || t("Planta {planta}", { planta });

  async function carregar() {
    try {
      const [resposta, mod] = await Promise.all([
        api.get(`/mapas/${planta}/salas`, consultaDoMapa()),
        modulo3d ? modulo3d : import("../../lib/mapa3d/departamentos3d.js").catch(() => null),
      ]);
      dados = resposta;
      modulo3d = mod;
      versaoDados++;
    } catch (e) {
      if (signal.aborted) return;
      if (e.status === 403) { abrirDetalhada(); return; }
      root.replaceChildren(el("div", { class: "card" }, emptyState("cube3d", t("Não foi possível abrir o mapa"), e.message)));
      return;
    }
    if (signal.aborted) return;
    const andares = listaAndares();
    const salvo = localStorage.getItem(chaveAndar);
    andar = andares.includes(andar) ? andar : andares.includes(salvo) ? salvo : andares[0] ?? SEM_ANDAR;
    if (pedidoAtivo) {
      const id = pedidoAtivo;
      pedidoAtivo = null;
      history.replaceState(null, "", "#/mapa");
      if (localizar(id)) return;
      // O equipamento pedido é de outro inventário: mostra todos para achá-lo.
      if (!todosNoMapa && state.inventariosPermitidos().length > 1) {
        todosNoMapa = true;
        pedidoAtivo = id;
        return carregar();
      }
    }
    desenhar();
  }

  /** Todos os ativos das salas (de todos os andares), com a sala de cada um. */
  function todosItens() {
    return dados.salas.flatMap((sala) => (sala.itens || []).map((item) => ({ item, sala })));
  }

  /** Vai ao andar e à sala do ativo e o destaca. Devolve se achou. */
  function localizar(id) {
    const achado = todosItens().find(({ item }) => item.id === Number(id));
    if (!achado) {
      desenhar();
      explicarAusencia(Number(id));
      return false;
    }
    andar = achado.sala.andar || SEM_ANDAR;
    localStorage.setItem(chaveAndar, andar);
    selecionada = achado.sala.id;
    destaque = achado.item.id;
    vista = null;
    focar = achado.sala.id;
    desenhar();
    return true;
  }

  /** Diz por que o ativo pedido não está em nenhuma sala. */
  async function explicarAusencia(id) {
    const a = await api.get(`/ativos/${id}`).catch(() => null);
    if (signal.aborted) return;
    if (!a) { toast(t("Ativo não encontrado ou fora do seu acesso.")); return; }
    const nome = a.patrimonio || `#${id}`;
    if (a.status === "descartado") toast(t("{nome} foi descartado: ativos descartados saem do mapa.", { nome }));
    else if (a.planta_id && a.planta_id !== Number(planta)) toast(t("{nome} é de outra planta: troque a planta no topo.", { nome }));
    else if (!a.departamento_id && !a.localizacao_id) toast(t("{nome} não tem departamento nem local: sem isso ele não entra em nenhuma sala.", { nome }));
    else toast(t("{nome} não está em nenhuma sala do mapa.", { nome }));
  }

  function caixaBusca() {
    const entrada = el("input", { type: "search", placeholder: t("Encontrar ativo: patrimônio, usuário, hostname…"),
      "aria-label": t("Encontrar ativo no mapa"), autocomplete: "off" });
    const lista = el("div", { class: "map-busca-lista", role: "listbox", hidden: "" });
    const mostrar = () => {
      const termos = normalizar(entrada.value).split(/\s+/).filter(Boolean);
      if (!termos.length) { lista.hidden = true; return; }
      const achados = todosItens().filter(({ item, sala }) => {
        const texto = normalizar([item.patrimonio, item.hostname, item.quem, item.marca, item.modelo, item.numero_serie,
          item.tipo_rotulo, tServidor(item.tipo_rotulo), item.categoria, sala.nome].join(" "));
        return termos.every((termo) => texto.includes(termo));
      }).slice(0, 8);
      lista.replaceChildren(...(achados.length ? achados.map(({ item, sala }) => el("button", { type: "button", role: "option",
        class: "map-busca-item", onmousedown: (e) => e.preventDefault(),
        onclick: () => { entrada.value = ""; lista.hidden = true; localizar(item.id); } },
      el("span", { class: "map-linha-icone", html: icon(iconeTipo(item.tipo), 17) }),
      el("span", { class: "map-linha-texto" },
        el("b", {}, item.patrimonio || item.hostname || t("Ativo #{id}", { id: item.id })),
        el("span", { class: "muted" }, [tServidor(item.tipo_rotulo), item.quem, `${sala.nome} · ${nomeAndar(sala.andar || SEM_ANDAR)}`]
          .filter(Boolean).join(" · ")))))
        : [el("p", { class: "muted map-busca-vazio" }, t("Nada encontrado nas salas desta planta."))]));
      lista.hidden = false;
    };
    entrada.addEventListener("input", mostrar);
    entrada.addEventListener("focus", mostrar);
    entrada.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); lista.querySelector("button")?.click(); }
      if (e.key === "Escape") lista.hidden = true;
    });
    entrada.addEventListener("blur", () => { lista.hidden = true; });
    return el("div", { class: "map-busca" }, el("span", { class: "map-busca-ic", html: icon("search", 17) }), entrada, lista);
  }

  /** Muda a sala de andar na hora (fora do modo de edição). */
  async function moverDeAndar(sala, destino) {
    try {
      // Sem retângulo: no andar novo a sala se encaixa sozinha ao lado das outras.
      await api.put(`/mapas/${planta}/salas`, { salas: [{ id: sala.id, andar: destino || null }] });
      andar = destino || SEM_ANDAR;
      localStorage.setItem(chaveAndar, andar);
      selecionada = sala.id;
      vista = null;
      toast(t("{nome} agora está em {destino}", { nome: sala.nome, destino: destino || t("Sem andar") }));
      await carregar();
    } catch (e) { mostrarErro(e, t("mudar a sala de andar")); }
  }

  function pedirNovoAndar(aoEscolher) {
    const campo = el("input", { maxlength: "40", placeholder: t("Ex.: Térreo, 1º andar, Mezanino"), required: true });
    dialog({
      title: t("Novo andar"),
      body: el("div", { class: "field" }, el("label", {}, t("Nome do andar")), campo),
      actions: [
        { label: t("Cancelar"), variant: "text" },
        { label: t("Mover para este andar"), variant: "filled", onClick: (fechar) => {
          const nome = campo.value.trim();
          if (!nome) { campo.focus(); return; }
          fechar();
          aoEscolher(nome);
        } },
      ],
    });
    setTimeout(() => campo.focus(), 50);
  }

  /**
   * Renomear ou excluir andares. O andar é o texto gravado nas salas: renomear
   * troca em todas; excluir manda as salas para "Sem andar". Vale na hora.
   */
  function gerenciarAndares() {
    const lista = el("div", { class: "map-andares-lista" });
    let janela = null;
    const recarregar = async () => {
      await carregar();
      if (!dados.andares.length) { janela?.close(); return; }
      montar();
    };
    const montar = () => lista.replaceChildren(...dados.andares.map((nome) => {
      const qtd = dados.salas.filter((s) => s.andar === nome).length;
      const campo = el("input", { value: nome, maxlength: "40", "aria-label": t("Nome do andar {nome}", { nome }) });
      const salvar = el("button", { type: "button", class: "btn outline small", disabled: "" }, t("Renomear"));
      campo.addEventListener("input", () => { salvar.disabled = !campo.value.trim() || campo.value.trim() === nome; });
      campo.addEventListener("keydown", (e) => { if (e.key === "Enter" && !salvar.disabled) salvar.click(); });
      salvar.addEventListener("click", async () => {
        const para = campo.value.trim();
        const junta = dados.andares.includes(para);
        if (junta && !await confirmSheet(t("Juntar andares?"),
          t("Já existe o andar “{para}”. As salas de “{nome}” vão para ele e os dois viram um só.", { para, nome }), { confirmLabel: t("Juntar"), danger: false })) return;
        salvar.disabled = true;
        try {
          await api.post(`/mapas/${planta}/andares/renomear`, { de: nome, para });
          if (localStorage.getItem(chaveAndar) === nome) localStorage.setItem(chaveAndar, para);
          toast(junta ? t("“{nome}” foi juntado a “{para}”", { nome, para }) : t("Andar renomeado para “{para}”", { para }));
          await recarregar();
        } catch (e) { mostrarErro(e, t("renomear o andar")); salvar.disabled = false; }
      });
      const excluir = el("button", { type: "button", class: "btn text small perigo", title: t("Excluir {nome}", { nome }),
        "aria-label": t("Excluir o andar {nome}", { nome }), html: icon("trash", 17) });
      excluir.addEventListener("click", async () => {
        if (!await confirmSheet(t("Excluir “{nome}”?", { nome }),
          `${plural(qtd, "{n} sala vai para “Sem andar” e se encaixa sozinha lá.", "{n} salas vão para “Sem andar” e se encaixam sozinhas lá.")} ${t("Nenhum departamento ou ativo é apagado.")}`, { confirmLabel: t("Excluir andar") })) return;
        try {
          await api.post(`/mapas/${planta}/andares/excluir`, { nome });
          toast(t("Andar “{nome}” excluído", { nome }));
          await recarregar();
        } catch (e) { mostrarErro(e, t("excluir o andar")); }
      });
      return el("div", { class: "map-andar-item" },
        el("div", { class: "map-andar-campo" }, campo, el("span", { class: "muted" }, plural(qtd, "{n} sala", "{n} salas"))),
        salvar, excluir);
    }));
    montar();
    janela = dialog({
      title: t("Andares"),
      body: el("div", {}, el("p", { class: "muted", style: "margin-top:0" },
        t("Um andar existe enquanto alguma sala estiver nele. Para criar um, mude uma sala de andar e escolha “Novo andar…”.")), lista),
      actions: [{ label: t("Fechar"), variant: "filled" }],
    });
  }

  /** Seletor de andar: lista os existentes, "Sem andar" e "Novo andar…". */
  function seletorAndar(atual, aoEscolher) {
    const andares = [...new Set([...dados.andares, ...(rascunho ? Object.values(rascunho).map((x) => x.andar).filter(Boolean) : [])])];
    const sel = el("select", { "aria-label": t("Andar da sala") },
      el("option", { value: "" }, dados.andares.length ? t("Sem andar") : t("Andar único")),
      ...andares.map((a) => el("option", { value: a }, a)),
      el("option", { value: "__novo" }, t("Novo andar…")));
    sel.value = atual || "";
    sel.addEventListener("change", () => {
      if (sel.value === "__novo") {
        sel.value = atual || "";
        pedirNovoAndar(aoEscolher);
      } else if (sel.value !== (atual || "")) aoEscolher(sel.value);
    });
    return sel;
  }

  function listaAndares() {
    const lista = [...dados.andares];
    if (!lista.length || dados.salas.some((s) => !s.andar)) lista.push(SEM_ANDAR);
    return lista;
  }

  const nomeAndar = (a) => a === SEM_ANDAR ? (dados.andares.length ? t("Sem andar") : t("Andar único")) : a;

  function salasDoAndar() {
    const doAndar = dados.salas
      .map((s) => rascunho?.[s.id] ? { ...s, andar: rascunho[s.id].andar, ...rascunho[s.id].geo } : s)
      .filter((s) => (s.andar || SEM_ANDAR) === andar);
    return encaixar(doAndar);
  }

  // --- Cabeçalho ------------------------------------------------------------
  function cabecalho() {
    const andares = listaAndares();
    const seletorPlanta = state.acessaTodasPlantas && plantas.length > 1
      ? el("label", { class: "map-planta" }, el("span", { html: icon("building", 17) }),
        (() => {
          const sel = el("select", { "aria-label": t("Planta"), onchange: () => {
            state.plantaAtiva = Number(sel.value);
            const global = document.querySelector(".seletor-planta");
            if (global) global.value = sel.value;
            ctx.rerender();
          } }, ...plantas.map((p) => el("option", { value: p.id }, p.nome || p.sigla)));
          sel.value = String(planta);
          return sel;
        })())
      : el("span", { class: "map-planta" }, el("span", { html: icon("building", 17) }), nomePlanta);
    const segmentos = !editando ? seletorDepartamento() : andares.length > 1
      ? el("div", { class: "lt-modos", role: "tablist", "aria-label": t("Andar") }, ...andares.map((a) =>
        el("button", { type: "button", role: "tab", class: a === andar ? "ativo" : "", "aria-selected": String(a === andar),
          onclick: () => { andar = a; localStorage.setItem(chaveAndar, a); selecionada = null; vista = null; desenhar(); } },
        nomeAndar(a), el("span", { class: "map-andar-qtd" }, String(dados.salas.filter((s) => (s.andar || SEM_ANDAR) === a).length)))))
      : null;
    const acoes = el("div", { class: "map-topo-acoes" }, editando ? null : caixaBusca(), seletorPlanta, segmentos,
      editando ? null : seletorDeInventario(() => carregar()),
      editando ? null : seletorVisao("departamentos", abrirDetalhada),
      dados.editar && !editando ? el("button", { type: "button", class: "btn outline", html: icon("edit", 17) + " " + t("Editar planta"),
        onclick: iniciarEdicao }) : null,
      dados.editar && !editando && dados.andares.length ? el("button", { type: "button", class: "btn outline",
        html: icon("plantas", 17) + " " + t("Andares"), title: t("Renomear ou excluir andares"), onclick: gerenciarAndares }) : null,
      dados.editar && !editando ? el("button", { type: "button", class: "btn filled", html: icon("plus", 17) + " " + t("Nova sala"),
        title: t("Cada sala é um departamento da planta"), onclick: novaSala }) : null,
      editando ? el("button", { type: "button", class: "btn text", onclick: cancelarEdicao }, t("Cancelar")) : null,
      editando ? el("button", { type: "button", class: "btn filled", html: icon("check", 17) + " " + t("Salvar planta"), onclick: salvarEdicao }) : null);
    const atual = !editando && dados.salas.find((s) => s.id === selecionada);
    const sub = (atual
      ? [atual.gestor ? t("Gestor da área: {gestor}", { gestor: atual.gestor }) : t("Parque do departamento"), nomePlanta,
        dados.andares.length ? nomeAndar(atual.andar || SEM_ANDAR) : null]
      : [dados.escopo ? t("Parque de {escopo}", { escopo: dados.escopo.join(", ") }) : t("Onde está cada equipamento"), nomePlanta,
        listaAndares().length > 1 || dados.andares.length ? nomeAndar(andar) : null])
      .filter(Boolean).join(" · ");
    return el("div", { class: "ativos-topo row between wrap" },
      el("div", {}, el("h1", { class: "page-title" }, editando ? t("Editar planta") : atual ? atual.nome : t("Mapa 3D")),
        el("p", { class: "page-sub" }, editando
          ? t("Arraste as salas para a posição real · puxe o canto para redimensionar · troque o andar no painel ao lado") : sub)),
      acoes);
  }

  /**
   * Cada departamento tem o seu mapa: o seletor troca qual se vê. A lista vem do
   * servidor já recortada pelo acesso — o gestor da área só tem os dele.
   */
  function seletorDepartamento() {
    const salas = [...dados.salas].sort((a, b) => a.nome.localeCompare(b.nome, "pt-BR"));
    const opcao = (s) => el("option", { value: s.id }, `${s.nome} · ${plural(s.ativos, "{n} ativo", "{n} ativos")}`);
    if (salas.length === 1) {
      return el("span", { class: "map-planta map-depto" }, el("span", { html: icon("porta", 17) }), salas[0].nome);
    }
    const porAndar = dados.andares.length > 1 || (dados.andares.length && salas.some((s) => !s.andar));
    const grupos = porAndar
      ? listaAndares().map((a) => {
        const doAndar = salas.filter((s) => (s.andar || SEM_ANDAR) === a);
        return doAndar.length ? el("optgroup", { label: nomeAndar(a) }, ...doAndar.map(opcao)) : null;
      })
      : salas.map(opcao);
    const sel = el("select", { "aria-label": t("Departamento"), onchange: () => escolherDepartamento(Number(sel.value)) }, ...grupos);
    sel.value = String(selecionada);
    return el("label", { class: "map-planta map-depto", title: t("Departamento") }, el("span", { html: icon("porta", 17) }), sel);
  }

  function escolherDepartamento(id) {
    selecionada = id;
    destaque = null;
    vista = null;
    localStorage.setItem(chaveDepto, String(id));
    desenhar();
  }

  /** O departamento em foco: o escolhido, o último visto ou o de mais ativos. */
  function departamentoAtual() {
    const existe = (id) => dados.salas.some((s) => s.id === id);
    if (!existe(selecionada)) {
      const salvo = Number(localStorage.getItem(chaveDepto));
      selecionada = existe(salvo) ? salvo : [...dados.salas].sort((a, b) => b.ativos - a.ativos)[0].id;
    }
    localStorage.setItem(chaveDepto, String(selecionada));
    const sala = dados.salas.find((s) => s.id === selecionada);
    andar = sala.andar || SEM_ANDAR;
    // Sozinho no palco, com o tamanho que o conteúdo pede.
    return { ...sala, ret: modulo3d?.dimensionarSala ? modulo3d.dimensionarSala(sala) : { x: 0, y: 0, w: 12, h: 9 } };
  }

  // --- Desenho --------------------------------------------------------------
  function desenhar() {
    if (signal.aborted || !root.isConnected) return;
    if (!dados.salas.length) {
      root.replaceChildren(cabecalho(), el("div", { class: "card" }, emptyState("porta", t("Nenhuma sala ainda"),
        t("Cada departamento da planta é uma sala do mapa. Crie a primeira em “Nova sala” — ou cadastre os departamentos em Administração — e os ativos do departamento aparecem nela."))));
      return;
    }
    const salas = editando ? salasDoAndar() : [departamentoAtual()];
    if (!selecionada || !salas.some((s) => s.id === selecionada)) {
      selecionada = [...salas].sort((a, b) => b.ativos - a.ativos)[0]?.id ?? null;
    }
    const palco = el("section", { class: "card map-palco" });
    root.replaceChildren(cabecalho(), el("div", { class: "ct-layout map-layout" },
      el("div", { class: "ct-principal" }, palco),
      el("aside", { class: "ct-lateral" }, ...(editando ? [painelEdicao(salas)] : [painelSala(salas), painelAlertas(salas)]))));
    desenharPalco(palco, salas);
  }

  function obterVista3d() {
    if (vista3d || !modulo3d) return vista3d;
    try {
      vista3d = modulo3d.criarVistaDepartamentos({
        aoSelecionarSala: (id) => { selecionada = id; focar = id; desenhar(); },
        aoSelecionarAtivo: (id, sala) => { selecionada = sala; destaque = id; desenhar(); },
      });
    } catch (e) {
      // Sem WebGL: fica a perspectiva desenhada em SVG.
      console.warn("[Mapa] 3D indisponível", e);
      modulo3d = null;
    }
    return vista3d;
  }

  function desenharPalco(palco, salas) {
    if (!editando && obterVista3d()) {
      palco.classList.add("map-palco-3d");
      const alvo = focar;
      focar = null;
      vista3d.mostrar({ salas, selecionada, destaque, camadas: { ...camadas }, focar: alvo,
        chaveDados: `${versaoDados}|${selecionada}` });
      const controles = el("div", { class: "map-zoom", role: "group", "aria-label": t("Navegação") },
        el("button", { type: "button", title: t("Aproximar"), "aria-label": t("Aproximar"), html: icon("plus", 18), onclick: () => vista3d.zoom(0.75) }),
        el("button", { type: "button", title: t("Afastar"), "aria-label": t("Afastar"), html: icon("menos", 18), onclick: () => vista3d.zoom(1.33) }),
        el("button", { type: "button", title: t("Girar 90°"), "aria-label": t("Girar 90°"), html: icon("girar", 18), onclick: () => vista3d.girar() }),
        el("button", { type: "button", title: t("Enquadrar"), "aria-label": t("Enquadrar o departamento"), html: icon("foco", 18), onclick: () => vista3d.enquadrar() }));
      const legenda = el("div", { class: "map-legenda" },
        el("span", { class: "map-chave ok" }, t("Impressora ok")), el("span", { class: "map-chave toner" }, t("Toner baixo")),
        el("span", { class: "map-chave sem_resposta" }, t("Sem resposta")), el("span", { class: "map-chave wifi" }, t("Cobertura Wi-Fi")),
        el("span", { class: "map-chave dica" }, t("Arraste para girar · role para aproximar")));
      palco.replaceChildren(vista3d.el, chipsCamadas(), controles, legenda);
      return;
    }
    const b = limites(salas);
    const passos = editando ? 0 : rotacao;
    const vertical = passos % 2 === 1;
    const bw = vertical ? b.h : b.w;
    const bh = vertical ? b.w : b.h;
    const ret = (s) => girarRet(s.ret, b, passos);
    // Edição: vista de cima, sem perspectiva — arrastar fica previsível.
    const matriz = editando ? `matrix(${ESCALA},0,0,${ESCALA},0,0)` : `matrix(${COS * ESCALA},${SIN * ESCALA},${-COS * ESCALA},${SIN * ESCALA},0,0)`;
    const projetar = (x, y) => editando ? [x * ESCALA, y * ESCALA] : [(x - y) * COS * ESCALA, (x + y) * SIN * ESCALA];
    const cantos = [[0, 0], [bw, 0], [0, bh], [bw, bh]].map(([x, y]) => projetar(x, y));
    const xs = cantos.map((c) => c[0]), ys = cantos.map((c) => c[1]);
    const total = { x: Math.min(...xs) - 30, y: Math.min(...ys) - 30, w: Math.max(...xs) - Math.min(...xs) + 60, h: Math.max(...ys) - Math.min(...ys) + 70 };
    vista ??= { ...total };
    const alvo = focar && salas.find((s) => s.id === focar);
    focar = null;
    if (alvo && !editando) {
      // Aproxima a sala encontrada, com folga para o pino e o nome.
      const r = ret(alvo);
      const pts = [[r.x, r.y], [r.x + r.w, r.y], [r.x, r.y + r.h], [r.x + r.w, r.y + r.h]].map(([x, y]) => projetar(x, y));
      const px = pts.map((p) => p[0]), py = pts.map((p) => p[1]);
      const w = Math.max(Math.max(...px) - Math.min(...px) + 160, total.w * 0.35);
      const h = Math.max(Math.max(...py) - Math.min(...py) + 200, total.h * 0.35);
      const cx = (Math.max(...px) + Math.min(...px)) / 2, cy = (Math.max(...py) + Math.min(...py)) / 2 - 30;
      vista = { x: cx - w / 2, y: cy - h / 2, w, h };
    }

    const desenho = svg("svg", { class: `map-svg${editando ? " editando" : ""}`, role: "img",
      "aria-label": t("Planta de {andar}", { andar: nomeAndar(andar) }), viewBox: `${vista.x} ${vista.y} ${vista.w} ${vista.h}` });
    const plano = svg("g", { transform: matriz });
    const espessura = svg("g", { transform: `translate(0 ${editando ? 0 : 9}) ${matriz}` },
      svg("rect", { x: 0, y: 0, width: bw, height: bh, rx: 0.6, class: "map-laje-sombra" }));
    plano.append(svg("rect", { x: 0, y: 0, width: bw, height: bh, rx: 0.6, class: "map-laje" }));
    if (editando) {
      const grade = svg("g", { class: "map-grade" });
      for (let x = 0; x <= bw; x += 1) grade.append(svg("line", { x1: x, y1: 0, x2: x, y2: bh }));
      for (let y = 0; y <= bh; y += 1) grade.append(svg("line", { x1: 0, y1: y, x2: bw, y2: y }));
      plano.append(grade);
    }

    for (const s of salas) {
      const r = ret(s);
      const tom = editando ? "" : camadas.alertas && s.alerta ? ` alerta-${s.alerta}` : "";
      const achada = !editando && destaque && (s.itens || []).some((i) => i.id === destaque) ? " encontrada" : "";
      const g = svg("g", { class: `map-sala${s.id === selecionada ? " selecionada" : ""}${tom}${achada}`, "data-id": s.id, tabindex: "0",
        role: "button", "aria-label": `${s.nome}: ${plural(s.ativos, "{n} ativo", "{n} ativos")}` },
      svg("title", {}, s.nome),
      svg("rect", { x: r.x + 0.15, y: r.y + 0.15, width: Math.max(r.w - 0.3, 0.5), height: Math.max(r.h - 0.3, 0.5), rx: 0.35 }));
      const maxChars = Math.max(4, Math.floor(r.w / 0.62));
      const nome = s.nome.length > maxChars ? s.nome.slice(0, maxChars - 1) + "…" : s.nome;
      g.append(svg("text", { x: r.x + 0.9, y: r.y + 1.9, class: "map-sala-nome" }, document.createTextNode(nome)));
      if ((camadas.ativos || editando) && r.h > 3) {
        const partes = [plural(s.ativos, "{n} ativo", "{n} ativos"), s.impressoras ? plural(s.impressoras, "{n} impressora", "{n} impressoras") : null].filter(Boolean).join(" · ");
        g.append(svg("text", { x: r.x + 0.9, y: r.y + 3.1, class: "map-sala-sub" }, document.createTextNode(partes)));
      }
      if (editando) g.append(svg("rect", { x: r.x + r.w - 1.1, y: r.y + r.h - 1.1, width: 0.9, height: 0.9, rx: 0.2, class: "map-alca" }));
      g.addEventListener("click", () => {
        // Um arraste para mover a vista não seleciona a sala onde terminou.
        if (editando || performance.now() - (desenho.fimArraste || 0) < 250) return;
        selecionada = s.id;
        desenhar();
      });
      g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); selecionada = s.id; desenhar(); } });
      plano.append(g);
    }

    if (!editando) desenho.append(espessura);
    desenho.append(plano);
    if (!editando) desenho.append(desenharVolumes(salas, ret, projetar, desenho));

    const zoom = (f) => {
      const cx = vista.x + vista.w / 2, cy = vista.y + vista.h / 2;
      const w = Math.min(Math.max(vista.w * f, total.w * 0.2), total.w * 3);
      const h = w * vista.h / vista.w;
      vista = { x: cx - w / 2, y: cy - h / 2, w, h };
      desenho.setAttribute("viewBox", `${vista.x} ${vista.y} ${vista.w} ${vista.h}`);
    };
    desenho.addEventListener("wheel", (e) => { e.preventDefault(); zoom(e.deltaY > 0 ? 1.12 : 1 / 1.12); }, { passive: false });
    if (editando) ligarEdicao(desenho, salas);
    else ligarArraste(desenho);

    const chips = chipsCamadas();
    const controles = el("div", { class: "map-zoom", role: "group", "aria-label": t("Navegação") },
      el("button", { type: "button", title: t("Aproximar"), "aria-label": t("Aproximar"), html: icon("plus", 18), onclick: () => zoom(1 / 1.25) }),
      el("button", { type: "button", title: t("Afastar"), "aria-label": t("Afastar"), html: icon("menos", 18), onclick: () => zoom(1.25) }),
      editando ? null : el("button", { type: "button", title: t("Girar 90°"), "aria-label": t("Girar 90°"), html: icon("girar", 18),
        onclick: () => { rotacao = (rotacao + 1) % 4; vista = null; desenhar(); } }),
      el("button", { type: "button", title: t("Enquadrar"), "aria-label": t("Enquadrar o andar"), html: icon("foco", 18),
        onclick: () => { vista = null; desenhar(); } }));
    const legenda = editando ? null : el("div", { class: "map-legenda" },
      el("span", { class: "map-chave ok" }, t("Impressora ok")), el("span", { class: "map-chave toner" }, t("Toner baixo")),
      el("span", { class: "map-chave sem_resposta" }, t("Sem resposta")), el("span", { class: "map-chave rede" }, t("Rede")),
      el("span", { class: "map-chave wifi" }, t("Wi-Fi")), el("span", { class: "map-chave seguranca" }, t("Segurança")),
      el("span", { class: "map-chave estacao" }, t("Estação")));
    palco.replaceChildren(...[desenho, editando ? null : chips, controles, legenda].filter(Boolean));
  }

  function chipsCamadas() {
    return el("div", { class: "map-camadas", role: "group", "aria-label": t("Camadas") }, ...[
      ["ativos", t("Ativos por sala")], ["estacoes", t("Estações de trabalho")], ["impressoras", t("Impressoras")],
      ["rede", t("Rede e infraestrutura")], ["alertas", t("Alertas")],
    ].map(([chave, rotulo]) => el("button", { type: "button", role: "switch", class: "map-camada", "aria-checked": String(camadas[chave]),
      onclick: () => { camadas[chave] = !camadas[chave]; localStorage.setItem(CHAVE_CAMADAS, JSON.stringify(camadas)); desenhar(); } },
    el("span", { class: "map-camada-check", html: camadas[chave] ? icon("check", 14) : "" }), rotulo)));
  }

  function ligarArraste(desenho) {
    let inicio = null;
    desenho.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      inicio = { x: e.clientX, y: e.clientY, vista: { ...vista }, moveu: false };
    });
    desenho.addEventListener("pointermove", (e) => {
      if (!inicio) return;
      const dx = e.clientX - inicio.x, dy = e.clientY - inicio.y;
      if (!inicio.moveu && Math.hypot(dx, dy) < 5) return;
      if (!inicio.moveu) { inicio.moveu = true; desenho.setPointerCapture(e.pointerId); desenho.classList.add("arrastando"); }
      const k = vista.w / desenho.clientWidth;
      vista = { ...inicio.vista, x: inicio.vista.x - dx * k, y: inicio.vista.y - dy * k };
      desenho.setAttribute("viewBox", `${vista.x} ${vista.y} ${vista.w} ${vista.h}`);
    });
    const soltar = (e) => {
      if (inicio?.moveu) {
        desenho.classList.remove("arrastando");
        desenho.fimArraste = performance.now();
      }
      inicio = null;
      if (e.pointerId !== undefined && desenho.hasPointerCapture?.(e.pointerId)) desenho.releasePointerCapture(e.pointerId);
    };
    desenho.addEventListener("pointerup", soltar);
    desenho.addEventListener("pointercancel", soltar);
  }

  // --- Edição da planta -----------------------------------------------------
  function iniciarEdicao() {
    editando = true;
    vista = null;
    // Congela o encaixe atual: o que aparece é o que será gravado.
    rascunho = {};
    for (const a of listaAndares()) {
      const atual = andar;
      andar = a;
      for (const s of salasDoAndar()) rascunho[s.id] = { andar: s.andar || "", geo: { x: s.ret.x, y: s.ret.y, largura: s.ret.w, altura: s.ret.h } };
      andar = atual;
    }
    desenhar();
  }

  function cancelarEdicao() {
    editando = false;
    rascunho = null;
    vista = null;
    desenhar();
  }

  async function salvarEdicao() {
    const salas = Object.entries(rascunho).map(([id, r]) => ({ id: Number(id), andar: r.andar || null, ...arredondar(r.geo) }));
    try {
      await api.put(`/mapas/${planta}/salas`, { salas });
      toast(t("Planta salva"));
      editando = false;
      rascunho = null;
      vista = null;
      await carregar();
    } catch (e) { mostrarErro(e, t("salvar a planta")); }
  }

  /** Nova sala = novo departamento da planta; o mapa cria a sala dele ao recarregar. */
  function novaSala() {
    const nome = el("input", { maxlength: "120", placeholder: t("Ex.: Financeiro"), required: true });
    const sigla = el("input", { maxlength: "20", placeholder: t("Ex.: FIN") });
    const andares = dados.andares;
    const andarSala = el("input", { maxlength: "40", placeholder: t("Ex.: Térreo, 1º andar"), list: "map-andares",
      value: andar && andar !== SEM_ANDAR ? andar : "" });
    dialog({
      title: t("Nova sala"),
      body: el("div", {},
        el("p", { class: "muted", style: "margin:0 0 12px" },
          t("A sala é um departamento de {nomePlanta}: os ativos ligados a ele aparecem dentro dela.", { nomePlanta })),
        el("div", { class: "field" }, el("label", {}, t("Departamento")), nome),
        el("div", { class: "field" }, el("label", {}, t("Sigla (opcional)")), sigla),
        el("div", { class: "field" }, el("label", {}, t("Andar")), andarSala,
          el("datalist", { id: "map-andares" }, ...andares.map((a) => el("option", { value: a })))),
      ),
      actions: [
        { label: t("Cancelar"), variant: "text" },
        { label: t("Criar sala"), variant: "filled", onClick: async (fechar) => {
          const texto = nome.value.trim();
          if (!texto) { nome.focus(); return; }
          try {
            const dep = await api.post("/departamentos", { nome: texto, sigla: sigla.value.trim() || null });
            const atual = await api.get(`/mapas/${planta}/salas`, consultaDoMapa());
            const sala = atual.salas.find((s) => s.departamento_id === dep.id);
            const andarEscolhido = andarSala.value.trim();
            if (sala && andarEscolhido) {
              await api.put(`/mapas/${planta}/salas`, { salas: [{ id: sala.id, andar: andarEscolhido }] });
              andar = andarEscolhido;
              localStorage.setItem(chaveAndar, andar);
            }
            selecionada = sala?.id ?? null;
            fechar();
            toast(t("Sala {texto} criada", { texto }));
            await carregar();
          } catch (e) { mostrarErro(e, t("criar a sala")); }
        } },
      ],
    });
    setTimeout(() => nome.focus(), 50);
  }

  const arredondar = (g) => Object.fromEntries(Object.entries(g).map(([k, v]) => [k, Math.round(v * 2) / 2]));

  function ligarEdicao(desenho, salas) {
    let arraste = null;
    const ponto = (e) => {
      const m = desenho.getScreenCTM();
      const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse());
      return { x: p.x / ESCALA, y: p.y / ESCALA };
    };
    const b = limites(salas);
    desenho.addEventListener("pointerdown", (e) => {
      const g = e.target.closest(".map-sala");
      if (!g) return;
      const id = Number(g.dataset.id);
      selecionada = id;
      desenho.querySelectorAll(".map-sala").forEach((n) => n.classList.toggle("selecionada", n === g));
      arraste = { id, g, origem: ponto(e), geo: { ...rascunho[id].geo }, redimensionar: e.target.classList.contains("map-alca") };
      desenho.setPointerCapture(e.pointerId);
      atualizarPainelEdicao();
    });
    desenho.addEventListener("pointermove", (e) => {
      if (!arraste) return;
      const p = ponto(e);
      const dx = p.x - arraste.origem.x, dy = p.y - arraste.origem.y;
      const geo = { ...arraste.geo };
      if (arraste.redimensionar) {
        geo.largura = Math.max(2, Math.round((arraste.geo.largura + dx) * 2) / 2);
        geo.altura = Math.max(2, Math.round((arraste.geo.altura + dy) * 2) / 2);
      } else {
        geo.x = Math.round((arraste.geo.x + dx) * 2) / 2;
        geo.y = Math.round((arraste.geo.y + dy) * 2) / 2;
      }
      rascunho[arraste.id].geo = geo;
      // Move só o grupo: redesenhar a cada pixel perderia o ponteiro.
      const r = { x: geo.x - b.x, y: geo.y - b.y };
      const [ret, nome, sub, alca] = [arraste.g.querySelector("rect"), ...arraste.g.querySelectorAll("text"), arraste.g.querySelector(".map-alca")];
      ret.setAttribute("x", r.x + 0.15); ret.setAttribute("y", r.y + 0.15);
      ret.setAttribute("width", Math.max(geo.largura - 0.3, 0.5)); ret.setAttribute("height", Math.max(geo.altura - 0.3, 0.5));
      nome?.setAttribute("x", r.x + 0.9); nome?.setAttribute("y", r.y + 1.9);
      if (sub && sub.tagName === "text") { sub.setAttribute("x", r.x + 0.9); sub.setAttribute("y", r.y + 3.1); }
      const handle = alca || arraste.g.querySelector(".map-alca");
      handle?.setAttribute("x", r.x + geo.largura - 1.1); handle?.setAttribute("y", r.y + geo.altura - 1.1);
    });
    const soltar = () => {
      if (!arraste) return;
      arraste = null;
      desenhar();
    };
    desenho.addEventListener("pointerup", soltar);
    desenho.addEventListener("pointercancel", soltar);
  }

  let atualizarPainelEdicao = () => {};

  function painelEdicao() {
    const caixa = el("section", { class: "card ct-painel map-sala-painel" });
    atualizarPainelEdicao = () => {
      const s = dados.salas.find((x) => x.id === selecionada);
      if (!s) {
        caixa.replaceChildren(el("h2", { class: "ct-painel-titulo" }, t("Editar planta")),
          el("p", { class: "muted" }, t("Selecione uma sala para mudar o andar ou o tamanho.")));
        return;
      }
      const r = rascunho[s.id];
      // Trocar o andar vale na hora (no rascunho): a sala vai para o outro
      // andar e a tela acompanha. O tamanho continua no "Aplicar".
      const sel = seletorAndar(r.andar, (destino) => {
        r.andar = destino;
        andar = destino || SEM_ANDAR;
        normalizarNovoAndar(s.id);
        toast(t("{nome} foi para {destino} · salve a planta para gravar", { nome: s.nome, destino: destino || t("Sem andar") }));
        vista = null;
        desenhar();
      });
      const largura = el("input", { type: "number", min: "2", max: "200", step: "0.5", value: r.geo.largura });
      const altura = el("input", { type: "number", min: "2", max: "200", step: "0.5", value: r.geo.altura });
      caixa.replaceChildren(
        el("span", { class: "muted map-sala-andar" }, t("Sala selecionada")),
        el("h2", { class: "map-sala-nome-h" }, s.nome),
        el("div", { class: "field" }, el("label", {}, t("Andar")), sel),
        el("div", { class: "map-medidas" },
          el("div", { class: "field" }, el("label", {}, t("Largura (m)")), largura),
          el("div", { class: "field" }, el("label", {}, t("Profundidade (m)")), altura)),
        el("button", { type: "button", class: "btn outline", onclick: () => {
          r.geo.largura = Math.max(2, Number(largura.value) || r.geo.largura);
          r.geo.altura = Math.max(2, Number(altura.value) || r.geo.altura);
          vista = null;
          desenhar();
        } }, t("Aplicar tamanho")),
        el("p", { class: "ct-painel-nota" }, t("Tudo é gravado ao clicar em Salvar planta.")));
    };
    atualizarPainelEdicao();
    return caixa;
  }

  /** Coloca a sala recém-chegada ao lado das que já estão no andar. */
  function normalizarNovoAndar(id) {
    const outros = Object.entries(rascunho).filter(([k, r]) => Number(k) !== id && (r.andar || SEM_ANDAR) === andar);
    const direita = outros.length ? Math.max(...outros.map(([, r]) => r.geo.x + r.geo.largura)) + 1 : 0;
    rascunho[id].geo.x = direita;
    rascunho[id].geo.y = 0;
    if (!dados.andares.includes(andar) && andar !== SEM_ANDAR) dados.andares = [...dados.andares, andar];
  }

  // --- Painéis --------------------------------------------------------------
  function rotuloPonto(p) {
    if (p.tipo === "rede") return t("rede");
    if (p.situacao === "sem_resposta") return t("sem resposta");
    if (p.situacao === "toner") return tServidor(p.alerta) || t("toner baixo");
    return t("online");
  }

  function painelSala(salas) {
    const s = salas.find((x) => x.id === selecionada);
    if (!s) return el("section", { class: "card ct-painel" }, el("p", { class: "muted" }, t("Nenhuma sala neste andar.")));
    const linhas = [];
    for (const p of s.pontos.filter((x) => x.tipo === "impressora")) {
      const sup = p.suprimento ? ` · ${(p.suprimento.descricao || "toner").toLowerCase()} ${p.suprimento.percentual}%` : "";
      const estado = { online: t("Online"), sem_resposta: t("Sem resposta"), falha_na_consulta: t("Sem resposta"), aguardando: t("Aguardando leitura"),
        sem_endereco: t("Sem IP cadastrado"), indisponivel: t("Monitor indisponível") }[p.comunicacao] || p.comunicacao;
      const selo = p.situacao === "toner" ? el("span", { class: "map-selo toner" }, t("Toner"))
        : p.situacao === "sem_resposta" ? el("span", { class: "map-selo sem_resposta" }, t("Offline")) : null;
      linhas.push(el("button", { type: "button", class: "map-linha", onclick: () => abrirImpressora(p) },
        el("span", { class: `map-linha-icone ${p.situacao}`, html: icon("print", 19) }),
        el("span", { class: "map-linha-texto" }, el("b", {}, [p.patrimonio, p.marca].filter(Boolean).join(" · ")),
          el("span", { class: "muted" }, estado + sup)),
        selo || el("span", { class: "map-chevron", html: icon("chevR", 16) })));
    }
    for (const p of s.pontos.filter((x) => x.tipo === "rede")) {
      linhas.push(el("button", { type: "button", class: "map-linha", onclick: () => { location.hash = `#/ativos?busca=${encodeURIComponent(p.patrimonio || "")}&destaque=${p.ativo_id}`; } },
        el("span", { class: `map-linha-icone rede${p.ativo_id === destaque ? " destaque" : ""}`, html: icon(iconeTipo(p.modelo3d), 19) }),
        el("span", { class: "map-linha-texto" }, el("b", {}, [p.patrimonio || t("Equipamento de rede"), tServidor(p.rotulo)].filter(Boolean).join(" · ")),
          el("span", { class: "muted" }, [p.marca, p.modelo].filter(Boolean).join(" ") || t("Rede"))),
        el("span", { class: "map-chevron", html: icon("chevR", 16) })));
    }
    for (const g of s.grupos) {
      const nome = tServidor(g.nome).toLowerCase();
      const itens = (s.itens || []).filter((i) => (i.categoria || "Outros equipamentos") === g.nome
        && !s.pontos.some((p) => p.ativo_id === i.id));
      const detalhe = el("div", { class: "map-itens", hidden: "" }, ...itens.map(linhaItem));
      const aberto = itens.some((i) => i.id === destaque);
      if (aberto) detalhe.hidden = false;
      const seta = el("span", { class: "map-chevron", html: icon(aberto ? "down" : "chevR", 16) });
      linhas.push(el("button", { type: "button", class: "map-linha", "aria-expanded": String(aberto),
        onclick: (e) => {
          detalhe.hidden = !detalhe.hidden;
          e.currentTarget.setAttribute("aria-expanded", String(!detalhe.hidden));
          seta.innerHTML = icon(detalhe.hidden ? "chevR" : "down", 16);
        } },
      el("span", { class: "map-linha-icone", html: icon(iconeTipo(itens[0]?.tipo) || "ativos", 19) }),
      el("span", { class: "map-linha-texto" }, el("b", {}, `${g.quantidade} ${g.quantidade === 1 ? nome : pluralizar(nome)}`),
        el("span", { class: "muted" }, g.modelos.join(" · ") || "—")),
      seta), detalhe);
    }
    linhas.push(linhaConferencia(s));
    const achado = (s.itens || []).find((i) => i.id === destaque);

    const divergencias = s.conferencia?.fora_do_lugar.length || 0;
    const linhaAndar = dados.editar
      ? el("div", { class: "map-andar-linha" }, el("label", {}, el("span", { html: icon("plantas", 16) }), t("Andar")),
        seletorAndar(s.andar, (destino) => moverDeAndar(s, destino)))
      : null;
    return el("section", { class: "card ct-painel map-sala-painel" },
      achado ? cartaoEncontrado(achado, s) : null,
      el("div", { class: "lt-lista-topo" },
        el("div", {}, el("span", { class: "muted map-sala-andar" }, nomeAndar(andar)),
          el("h2", { class: "map-sala-nome-h" }, s.nome),
          s.gestor ? el("span", { class: "muted map-gestor" }, t("Gestor da área: {gestor}", { gestor: s.gestor })) : null),
        el("button", { type: "button", class: "btn outline small", onclick: () => { location.hash = `#/ativos?local=${s.id}`; } }, t("Abrir na lista"))),
      el("div", { class: "map-numeros" },
        el("div", {}, el("b", {}, String(s.ativos)), el("span", {}, s.ativos === 1 ? t("ativo") : t("ativos"))),
        el("div", {}, el("b", {}, String(s.pessoas)), el("span", {}, s.pessoas === 1 ? t("pessoa") : t("pessoas"))),
        el("div", { class: divergencias ? "aviso" : "" }, el("b", {}, String(divergencias)), el("span", {}, divergencias === 1 ? t("divergência") : t("divergências")))),
      linhaAndar,
      el("h3", { class: "map-secao" }, t("Nesta sala")),
      ...linhas);
  }

  function linhaItem(i) {
    return el("button", { type: "button", class: `map-item${i.id === destaque ? " destaque" : ""}`,
      onclick: () => { location.hash = `#/ativos?id=${i.id}`; } },
    el("span", { class: "map-item-ic", html: icon(iconeTipo(i.tipo), 15) }),
    el("b", {}, i.patrimonio || i.hostname || `#${i.id}`),
    el("span", { class: "muted" }, [i.quem, [i.marca, i.modelo].filter(Boolean).join(" ")].filter(Boolean).join(" · ") || tServidor(i.tipo_rotulo)));
  }

  function cartaoEncontrado({ id, patrimonio, hostname, tipo, tipo_rotulo, quem, marca, modelo }, s) {
    return el("div", { class: "map-encontrado" },
      el("span", { class: "map-linha-icone ok", html: icon(iconeTipo(tipo), 19) }),
      el("div", { class: "map-linha-texto" },
        el("span", { class: "muted" }, t("Encontrado em {nome} · {nomeAndar}", { nome: s.nome, nomeAndar: nomeAndar(s.andar || SEM_ANDAR) })),
        el("b", {}, [patrimonio || hostname || t("Ativo #{id}", { id }), tServidor(tipo_rotulo)].filter(Boolean).join(" · ")),
        el("span", { class: "muted" }, [quem, [marca, modelo].filter(Boolean).join(" ")].filter(Boolean).join(" · "))),
      el("div", { class: "map-encontrado-acoes" },
        el("button", { type: "button", class: "btn outline small", onclick: () => { location.hash = `#/ativos?id=${id}`; } }, t("Abrir ficha")),
        el("button", { type: "button", class: "btn text small", "aria-label": t("Limpar destaque"),
          onclick: () => { destaque = null; desenhar(); }, html: icon("close", 16) })));
  }

  // --- Equipamentos em volume ---------------------------------------------------
  /**
   * Desenha cada equipamento como um bloco em perspectiva dentro da sala:
   * switch baixo e largo, rack alto, access point no teto, antena em mastro,
   * estação = mesa com monitor. A posição é a ordem dentro da sala (o mapa
   * por salas não guarda coordenada por ativo; a planta detalhada guarda).
   */
  function desenharVolumes(salas, ret, projetar, desenho) {
    const camada = svg("g", { class: "map-volumes" });
    const blocos = [];
    for (const s of salas) {
      const r = ret(s);
      const infra = s.pontos.filter((p) => p.tipo === "rede" && camadas.rede)
        .map((p) => ({ id: p.ativo_id, tipo: p.modelo3d, titulo: `${p.patrimonio || ""} · ${tServidor(p.rotulo) || t("Rede")}` }));
      const impressoras = s.pontos.filter((p) => p.tipo === "impressora" && camadas.impressoras)
        .map((p) => ({ id: p.ativo_id, tipo: "printer", situacao: p.situacao, titulo: `${p.patrimonio || ""} · ${rotuloPonto(p)}` }));
      const estacoes = camadas.estacoes ? (s.itens || []).filter((i) => i.tipo === "desktop" || i.tipo === "notebook")
        .sort((a, b) => (b.id === destaque) - (a.id === destaque))
        .slice(0, MAX_ESTACOES)
        .map((i) => ({ id: i.id, tipo: i.tipo, titulo: [i.patrimonio, i.quem].filter(Boolean).join(" · ") })) : [];
      const fila = [...infra, ...impressoras, ...estacoes];
      if (!fila.length) continue;
      // Área livre: abaixo do nome da sala, com margem nas bordas.
      const topo = r.h > 6 ? 3.9 : r.h * 0.42;
      const area = { x: r.x + 0.7, y: r.y + topo, w: r.w - 1.4, h: r.h - topo - 0.5 };
      if (area.w < 1 || area.h < 0.8) continue;
      const colunas = Math.max(1, Math.floor(area.w / 1.55));
      const linhas = Math.max(1, Math.floor(area.h / 1.25));
      fila.slice(0, colunas * linhas).forEach((item, n) => {
        const cx = area.x + (n % colunas + 0.5) * (area.w / colunas);
        const cy = area.y + (Math.floor(n / colunas) + 0.5) * (area.h / linhas);
        blocos.push({ ...item, cx, cy, sala: s.id });
      });
    }
    // Pintor: o que está mais ao fundo é desenhado antes.
    blocos.sort((a, b) => (a.cx + a.cy) - (b.cx + b.cy));
    const P = (x, y, z) => { const [sx, sy] = projetar(x, y); return `${sx},${sy - z * ALTURA}`; };
    for (const b of blocos) {
      const g = svg("g", { class: `map-volume${b.id === destaque ? " destaque" : ""}${b.situacao ? ` sit-${b.situacao}` : ""}`,
        "data-ativo": b.id }, svg("title", {}, b.titulo));
      for (const [w, d, base, h, classe] of VOLUMES[b.tipo] || VOLUMES.desktop) {
        const x = b.cx - w / 2, y = b.cy - d / 2, z0 = base, z1 = base + h;
        g.append(
          svg("polygon", { class: `map-vol ${classe} lado-a`, points: [P(x + w, y, z0), P(x + w, y + d, z0), P(x + w, y + d, z1), P(x + w, y, z1)].join(" ") }),
          svg("polygon", { class: `map-vol ${classe} lado-b`, points: [P(x, y + d, z0), P(x + w, y + d, z0), P(x + w, y + d, z1), P(x, y + d, z1)].join(" ") }),
          svg("polygon", { class: `map-vol ${classe} topo`, points: [P(x, y, z1), P(x + w, y, z1), P(x + w, y + d, z1), P(x, y + d, z1)].join(" ") }));
      }
      if (b.id === destaque) {
        // Pino sobre o ativo encontrado.
        const [px, py] = projetar(b.cx, b.cy);
        const alto = py - 3.4 * ALTURA;
        g.append(svg("line", { class: "map-pino-haste", x1: px, y1: py - 1.2 * ALTURA, x2: px, y2: alto }),
          svg("circle", { class: "map-pino", cx: px, cy: alto, r: 7 }));
      }
      g.addEventListener("click", (e) => {
        e.stopPropagation();
        if (performance.now() - (desenho.fimArraste || 0) < 250) return;
        selecionada = b.sala;
        destaque = b.id;
        desenhar();
      });
      camada.append(g);
    }
    return camada;
  }

  function linhaConferencia(s) {
    const c = s.conferencia;
    if (!c) {
      return el("div", { class: "map-linha" },
        el("span", { class: "map-linha-icone", html: icon("contagens", 19) }),
        el("span", { class: "map-linha-texto" }, el("b", {}, t("Sala ainda não conferida")),
          el("span", { class: "muted" }, t("Leia os equipamentos da sala para comparar com o cadastro"))),
        state.podeModulo("contagens") ? el("button", { type: "button", class: "btn outline small", onclick: () => { location.hash = "#/scanner"; } }, t("Conferir")) : null);
    }
    const n = c.fora_do_lugar.length;
    if (!n) {
      return el("div", { class: "map-linha" },
        el("span", { class: "map-linha-icone ok", html: icon("check", 19) }),
        el("span", { class: "map-linha-texto" }, el("b", {}, t("Tudo no lugar")),
          el("span", { class: "muted" }, t("Última contagem {em}", { em: haDias(c.em) }))));
    }
    return el("div", { class: "map-linha" },
      el("span", { class: "map-linha-icone toner", html: icon("mapPin", 19) }),
      el("span", { class: "map-linha-texto" },
        el("b", {}, plural(n, "{n} lido aqui, cadastrado em outra sala", "{n} lidos aqui, cadastrados em outra sala")),
        el("span", { class: "muted" }, `${c.fora_do_lugar.map((a) => a.patrimonio).slice(0, 3).join(", ")}${n > 3 ? "…" : ""} · ${t("última contagem {quando}", { quando: haDias(c.em) })}`)),
      dados.editar ? el("button", { type: "button", class: "btn filled small", onclick: () => corrigir(s) }, t("Corrigir")) : null);
  }

  async function corrigir(s) {
    const n = s.conferencia.fora_do_lugar.length;
    const ok = await confirmSheet(t("Corrigir o local"),
      plural(n, "O equipamento lido em {sala} na última contagem passa a constar nesta sala.", "Os {n} equipamentos lidos em {sala} na última contagem passam a constar nesta sala.", { sala: s.nome }),
      { confirmLabel: t("Corrigir"), danger: false });
    if (!ok) return;
    try {
      const r = await api.post(`/mapas/${planta}/salas/${s.id}/corrigir`, {});
      toast(r.corrigidos ? plural(r.corrigidos, "{n} ativo corrigido para {sala}", "{n} ativos corrigidos para {sala}", { sala: r.sala }) : t("Nada a corrigir: já estava tudo no lugar"));
      await carregar();
    } catch (e) { mostrarErro(e, t("corrigir o local")); }
  }

  function abrirImpressora(p) {
    if (podeMonitorar) abrirMonitoramentoImpressora(p.ativo_id, p.patrimonio, signal);
    else location.hash = `#/ativos?busca=${encodeURIComponent(p.patrimonio || "")}&destaque=${p.ativo_id}`;
  }

  function painelAlertas(salas) {
    const ids = new Set(salas.map((s) => s.id));
    const alertas = dados.alertas.filter((a) => ids.has(a.sala_id));
    const itens = alertas.map((a) => el("button", { type: "button", class: "map-linha",
      onclick: () => { selecionada = a.sala_id; desenhar(); } },
    el("span", { class: `map-linha-icone ${a.tipo}`, html: icon(a.tipo === "sem_resposta" ? "semSinal" : "print", 19) }),
    el("span", { class: "map-linha-texto" }, el("b", {}, a.patrimonio),
      el("span", { class: "muted" }, a.tipo === "sem_resposta"
        ? (a.desde ? t("Sem resposta desde {desde}", { desde: hora(a.desde) }) : t("Sem resposta"))
        : tServidor(a.texto) || t("Toner baixo")))));
    return el("section", { class: "card ct-painel" },
      el("h2", { class: "ct-painel-titulo" }, t("Alertas do departamento")),
      ...(itens.length ? itens : [el("p", { class: "muted map-vazio" }, t("Nenhuma impressora com problema neste departamento."))]),
      dados.sem_sala ? el("p", { class: "ct-painel-nota" }, plural(dados.sem_sala, "{n} ativo desta planta sem sala cadastrada não aparece no mapa.", "{n} ativos desta planta sem sala cadastrada não aparecem no mapa.")) : null);
  }

  root.replaceChildren(el("div", { class: "card" }, el("p", { class: "muted", style: "margin:0" }, t("Carregando o mapa…"))));
  await carregar();
}

// O mapa abre com o inventário aberto; quem quer ver a sala inteira marca "Tudo".
let todosNoMapa = false;
export const inventarioDoMapa = () => (todosNoMapa ? null : state.dominio);
const consultaDoMapa = () => ({ dominio: inventarioDoMapa() });

export function seletorDeInventario(aoMudar) {
  if (state.inventariosPermitidos().length < 2 || state.soDadosBasicos) return null;
  return el("div", { class: "lt-modos map-inventario", role: "group", "aria-label": t("Equipamentos no mapa") }, ...[
    [false, state.itens.lista], [true, t("Todos os equipamentos")],
  ].map(([todos, rotulo]) => el("button", { type: "button", class: todos === todosNoMapa ? "ativo" : "", "aria-pressed": String(todos === todosNoMapa),
    onclick: () => { if (todos !== todosNoMapa) { todosNoMapa = todos; aoMudar(); } } }, rotulo)));
}

/** Alterna entre a visão geral (planta baixa) e a visão por departamento. */
export function seletorVisao(atual, trocar) {
  return el("div", { class: "lt-modos map-visoes", role: "tablist", "aria-label": t("Visão do mapa") }, ...[
    ["geral", t("Visão geral"), "grade", t("Planta baixa da unidade, com paredes e a posição de cada equipamento")],
    ["departamentos", t("Por departamento"), "porta", t("Cada departamento em 3D, com os computadores e equipamentos dele")],
  ].map(([id, rotulo, ic, titulo]) => el("button", { type: "button", role: "tab", class: id === atual ? "ativo" : "",
    "aria-selected": String(id === atual), title: titulo, html: `${icon(ic, 16)} ${rotulo}`,
    onclick: () => { if (id !== atual) trocar(id); } })));
}

function pluralizar(nome) {
  if (IDIOMA === "en") return nome.endsWith("s") ? nome : nome + "s";
  if (IDIOMA === "es") return nome.endsWith("s") ? nome : nome + (/[lrndzj]$/.test(nome) ? "es" : "s");
  if (/(r|s|z)$/.test(nome)) return nome.endsWith("s") ? nome : nome + "es";
  if (/l$/.test(nome)) return nome.slice(0, -1) + "is";
  if (/ão$/.test(nome)) return nome.slice(0, -2) + "ões";
  return nome + "s";
}
