/**
 * Mapa 3D por salas: cada andar da planta em perspectiva isométrica.
 *
 * Cada departamento da planta é uma sala — não precisa de desenho. Mostra onde está cada
 * equipamento, como estão as impressoras e o que a última conferência achou
 * fora do lugar. Sem retângulo gravado, a sala é encaixada sozinha; em
 * "Editar planta" a TI arrasta e redimensiona as salas e define o andar.
 */
import { api } from "../api.js";
import { ctx } from "../context.js";
import { state } from "../state.js";
import { confirmSheet, dialog, el, emptyState, icon, mostrarErro, toast } from "../ui.js";
import { abrirMonitoramentoImpressora } from "./monitor_impressoras.js";

const NS = "http://www.w3.org/2000/svg";
const ESCALA = 14;                    // pixels por metro antes do zoom
const COS = Math.cos(Math.PI / 6);
const SIN = 0.5;
const SEM_ANDAR = "";

const CHAVE_CAMADAS = "nexus.mapa.camadas";
const camadas = { ativos: true, impressoras: true, alertas: true, rede: false, ...lerJson(CHAVE_CAMADAS) };
let rotacao = 0;

function lerJson(chave) {
  try { return JSON.parse(localStorage.getItem(chave) || "{}"); } catch { return {}; }
}

function svg(tag, attrs = {}, ...filhos) {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) n.setAttribute(k, v);
  for (const f of filhos) if (f) n.append(f);
  return n;
}

const plural = (n, um, varios) => `${n} ${n === 1 ? um : varios}`;

function haDias(iso) {
  if (!iso) return "";
  const dias = Math.floor((Date.now() - new Date(iso)) / 86400000);
  return dias < 1 ? "hoje" : dias === 1 ? "ontem" : `há ${dias} dias`;
}

function hora(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return Date.now() - d < 86400000
    ? d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString("pt-BR");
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
    Math.round(Math.sqrt(areas.reduce((t, a) => t + a, 0)) * 1.3));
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
  ctx.setTitle("Mapa 3D");
  ctx.setFab(null);
  const ciclo = new AbortController();
  const { signal } = ciclo;
  ctx.limpar = () => ciclo.abort();

  const podeMonitorar = state.podeModulo("monitor") && state.podeInventario("impressora");
  const chaveAndar = `nexus.mapa.andar.${planta}`;
  let dados = null;
  let andar = null;
  let selecionada = null;
  let editando = false;
  let rascunho = null;              // salas em edição: id -> {andar, ret}
  let vista = null;                 // {x, y, w, h} do viewBox
  const unidade = plantas.find((p) => p.id === Number(planta));
  const nomePlanta = unidade?.nome || unidade?.sigla || `Planta ${planta}`;

  async function carregar() {
    try {
      dados = await api.get(`/mapas/${planta}/salas`);
    } catch (e) {
      if (signal.aborted) return;
      if (e.status === 403) { abrirDetalhada(); return; }
      root.replaceChildren(el("div", { class: "card" }, emptyState("cube3d", "Não foi possível abrir o mapa", e.message)));
      return;
    }
    if (signal.aborted) return;
    const andares = listaAndares();
    const salvo = localStorage.getItem(chaveAndar);
    andar = andares.includes(andar) ? andar : andares.includes(salvo) ? salvo : andares[0] ?? SEM_ANDAR;
    desenhar();
  }

  function listaAndares() {
    const lista = [...dados.andares];
    if (!lista.length || dados.salas.some((s) => !s.andar)) lista.push(SEM_ANDAR);
    return lista;
  }

  const nomeAndar = (a) => a === SEM_ANDAR ? (dados.andares.length ? "Sem andar" : "Andar único") : a;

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
          const sel = el("select", { "aria-label": "Planta", onchange: () => {
            state.plantaAtiva = Number(sel.value);
            const global = document.querySelector(".seletor-planta");
            if (global) global.value = sel.value;
            ctx.rerender();
          } }, ...plantas.map((p) => el("option", { value: p.id }, p.nome || p.sigla)));
          sel.value = String(planta);
          return sel;
        })())
      : el("span", { class: "map-planta" }, el("span", { html: icon("building", 17) }), nomePlanta);
    const segmentos = andares.length > 1
      ? el("div", { class: "lt-modos", role: "tablist", "aria-label": "Andar" }, ...andares.map((a) =>
        el("button", { type: "button", role: "tab", class: a === andar ? "ativo" : "", "aria-selected": String(a === andar),
          onclick: () => { andar = a; localStorage.setItem(chaveAndar, a); selecionada = null; vista = null; desenhar(); } }, nomeAndar(a))))
      : null;
    const acoes = el("div", { class: "map-topo-acoes" }, seletorPlanta, segmentos,
      editando ? null : el("button", { type: "button", class: "btn outline", html: icon("cube3d", 17) + " Planta detalhada",
        title: "Paredes, planta baixa e a posição de cada equipamento", onclick: abrirDetalhada }),
      dados.editar && !editando ? el("button", { type: "button", class: "btn outline", html: icon("edit", 17) + " Editar planta",
        onclick: iniciarEdicao }) : null,
      dados.editar && !editando ? el("button", { type: "button", class: "btn filled", html: icon("plus", 17) + " Nova sala",
        title: "Cada sala é um departamento da planta", onclick: novaSala }) : null,
      editando ? el("button", { type: "button", class: "btn text", onclick: cancelarEdicao }, "Cancelar") : null,
      editando ? el("button", { type: "button", class: "btn filled", html: icon("check", 17) + " Salvar planta", onclick: salvarEdicao }) : null);
    const sub = ["Onde está cada equipamento", nomePlanta, listaAndares().length > 1 || dados.andares.length ? nomeAndar(andar) : null]
      .filter(Boolean).join(" · ");
    return el("div", { class: "ativos-topo row between wrap" },
      el("div", {}, el("h1", { class: "page-title" }, editando ? "Editar planta" : "Mapa 3D"),
        el("p", { class: "page-sub" }, editando ? "Arraste as salas para a posição real · puxe o canto para redimensionar" : sub)),
      acoes);
  }

  // --- Desenho --------------------------------------------------------------
  function desenhar() {
    if (signal.aborted || !root.isConnected) return;
    if (!dados.salas.length) {
      root.replaceChildren(cabecalho(), el("div", { class: "card" }, emptyState("porta", "Nenhuma sala ainda",
        "Cada departamento da planta é uma sala do mapa. Crie a primeira em “Nova sala” — ou cadastre os departamentos "
        + "em Administração — e os ativos do departamento aparecem nela.")));
      return;
    }
    const salas = salasDoAndar();
    if (!selecionada || !salas.some((s) => s.id === selecionada)) {
      selecionada = [...salas].sort((a, b) => b.ativos - a.ativos)[0]?.id ?? null;
    }
    const palco = el("section", { class: "card map-palco" });
    root.replaceChildren(cabecalho(), el("div", { class: "ct-layout map-layout" },
      el("div", { class: "ct-principal" }, palco),
      el("aside", { class: "ct-lateral" }, ...(editando ? [painelEdicao(salas)] : [painelSala(salas), painelAlertas(salas)]))));
    desenharPalco(palco, salas);
  }

  function desenharPalco(palco, salas) {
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

    const desenho = svg("svg", { class: `map-svg${editando ? " editando" : ""}`, role: "img",
      "aria-label": `Planta de ${nomeAndar(andar)}`, viewBox: `${vista.x} ${vista.y} ${vista.w} ${vista.h}` });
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
      const g = svg("g", { class: `map-sala${s.id === selecionada ? " selecionada" : ""}${tom}`, "data-id": s.id, tabindex: "0",
        role: "button", "aria-label": `${s.nome}: ${plural(s.ativos, "ativo", "ativos")}` },
      svg("title", {}, s.nome),
      svg("rect", { x: r.x + 0.15, y: r.y + 0.15, width: Math.max(r.w - 0.3, 0.5), height: Math.max(r.h - 0.3, 0.5), rx: 0.35 }));
      const maxChars = Math.max(4, Math.floor(r.w / 0.62));
      const nome = s.nome.length > maxChars ? s.nome.slice(0, maxChars - 1) + "…" : s.nome;
      g.append(svg("text", { x: r.x + 0.9, y: r.y + 1.9, class: "map-sala-nome" }, document.createTextNode(nome)));
      if ((camadas.ativos || editando) && r.h > 3) {
        const partes = [plural(s.ativos, "ativo", "ativos"), s.impressoras ? plural(s.impressoras, "impressora", "impressoras") : null].filter(Boolean).join(" · ");
        g.append(svg("text", { x: r.x + 0.9, y: r.y + 3.1, class: "map-sala-sub" }, document.createTextNode(partes)));
      }
      if (!editando) {
        const pontos = s.pontos.filter((p) => (p.tipo === "impressora" && camadas.impressoras) || (p.tipo === "rede" && camadas.rede));
        pontos.forEach((p, i) => {
          const cx = r.x + r.w * (i + 1) / (pontos.length + 1);
          const cy = r.y + Math.max(r.h * 0.66, Math.min(4.2, r.h - 1));
          g.append(svg("circle", { cx, cy, r: 0.75, class: `map-ponto ${p.situacao}` },
            svg("title", {}, `${p.patrimonio || ""} · ${rotuloPonto(p)}`)));
        });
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

    const chips = el("div", { class: "map-camadas", role: "group", "aria-label": "Camadas" }, ...[
      ["ativos", "Ativos por sala"], ["impressoras", "Impressoras"], ["alertas", "Alertas"], ["rede", "Pontos de rede"],
    ].map(([chave, rotulo]) => el("button", { type: "button", role: "switch", class: "map-camada", "aria-checked": String(camadas[chave]),
      onclick: () => { camadas[chave] = !camadas[chave]; localStorage.setItem(CHAVE_CAMADAS, JSON.stringify(camadas)); desenhar(); } },
    el("span", { class: "map-camada-check", html: camadas[chave] ? icon("check", 14) : "" }), rotulo)));
    const controles = el("div", { class: "map-zoom", role: "group", "aria-label": "Navegação" },
      el("button", { type: "button", title: "Aproximar", "aria-label": "Aproximar", html: icon("plus", 18), onclick: () => zoom(1 / 1.25) }),
      el("button", { type: "button", title: "Afastar", "aria-label": "Afastar", html: icon("menos", 18), onclick: () => zoom(1.25) }),
      editando ? null : el("button", { type: "button", title: "Girar 90°", "aria-label": "Girar 90°", html: icon("girar", 18),
        onclick: () => { rotacao = (rotacao + 1) % 4; vista = null; desenhar(); } }),
      el("button", { type: "button", title: "Enquadrar", "aria-label": "Enquadrar o andar", html: icon("foco", 18),
        onclick: () => { vista = null; desenhar(); } }));
    const legenda = editando ? null : el("div", { class: "map-legenda" },
      el("span", { class: "map-chave ok" }, "Impressora ok"), el("span", { class: "map-chave toner" }, "Toner baixo"),
      el("span", { class: "map-chave sem_resposta" }, "Sem resposta"), el("span", { class: "map-chave rede" }, "Rede"));
    palco.replaceChildren(...[desenho, editando ? null : chips, controles, legenda].filter(Boolean));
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
      toast("Planta salva");
      editando = false;
      rascunho = null;
      vista = null;
      await carregar();
    } catch (e) { mostrarErro(e, "salvar a planta"); }
  }

  /** Nova sala = novo departamento da planta; o mapa cria a sala dele ao recarregar. */
  function novaSala() {
    const nome = el("input", { maxlength: "120", placeholder: "Ex.: Financeiro", required: true });
    const sigla = el("input", { maxlength: "20", placeholder: "Ex.: FIN" });
    const andares = dados.andares;
    const andarSala = el("input", { maxlength: "40", placeholder: "Ex.: Térreo, 1º andar", list: "map-andares",
      value: andar && andar !== SEM_ANDAR ? andar : "" });
    dialog({
      title: "Nova sala",
      body: el("div", {},
        el("p", { class: "muted", style: "margin:0 0 12px" },
          `A sala é um departamento de ${nomePlanta}: os ativos ligados a ele aparecem dentro dela.`),
        el("div", { class: "field" }, el("label", {}, "Departamento"), nome),
        el("div", { class: "field" }, el("label", {}, "Sigla (opcional)"), sigla),
        el("div", { class: "field" }, el("label", {}, "Andar"), andarSala,
          el("datalist", { id: "map-andares" }, ...andares.map((a) => el("option", { value: a })))),
      ),
      actions: [
        { label: "Cancelar", variant: "text" },
        { label: "Criar sala", variant: "filled", onClick: async (fechar) => {
          const texto = nome.value.trim();
          if (!texto) { nome.focus(); return; }
          try {
            const dep = await api.post("/departamentos", { nome: texto, sigla: sigla.value.trim() || null });
            const atual = await api.get(`/mapas/${planta}/salas`);
            const sala = atual.salas.find((s) => s.departamento_id === dep.id);
            const andarEscolhido = andarSala.value.trim();
            if (sala && andarEscolhido) {
              await api.put(`/mapas/${planta}/salas`, { salas: [{ id: sala.id, andar: andarEscolhido }] });
              andar = andarEscolhido;
              localStorage.setItem(chaveAndar, andar);
            }
            selecionada = sala?.id ?? null;
            fechar();
            toast(`Sala ${texto} criada`);
            await carregar();
          } catch (e) { mostrarErro(e, "criar a sala"); }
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
        caixa.replaceChildren(el("h2", { class: "ct-painel-titulo" }, "Editar planta"),
          el("p", { class: "muted" }, "Selecione uma sala para mudar o andar ou o tamanho."));
        return;
      }
      const r = rascunho[s.id];
      const andares = [...new Set([...dados.andares, ...Object.values(rascunho).map((x) => x.andar).filter(Boolean)])];
      const sel = el("select", {}, el("option", { value: "" }, dados.andares.length ? "Sem andar" : "Andar único"),
        ...andares.map((a) => el("option", { value: a }, a)), el("option", { value: "__novo" }, "Novo andar…"));
      sel.value = r.andar || "";
      const novo = el("input", { type: "text", maxlength: "40", placeholder: "Ex.: 2º andar", hidden: "" });
      sel.addEventListener("change", () => { novo.hidden = sel.value !== "__novo"; if (!novo.hidden) novo.focus(); });
      const largura = el("input", { type: "number", min: "2", max: "200", step: "0.5", value: r.geo.largura });
      const altura = el("input", { type: "number", min: "2", max: "200", step: "0.5", value: r.geo.altura });
      caixa.replaceChildren(
        el("span", { class: "muted map-sala-andar" }, "Sala selecionada"),
        el("h2", { class: "map-sala-nome-h" }, s.nome),
        el("div", { class: "field" }, el("label", {}, "Andar"), sel, novo),
        el("div", { class: "map-medidas" },
          el("div", { class: "field" }, el("label", {}, "Largura (m)"), largura),
          el("div", { class: "field" }, el("label", {}, "Profundidade (m)"), altura)),
        el("button", { type: "button", class: "btn outline", onclick: () => {
          const destino = sel.value === "__novo" ? novo.value.trim() : sel.value;
          if (sel.value === "__novo" && !destino) { toast("Dê um nome ao novo andar"); return; }
          r.andar = destino;
          r.geo.largura = Math.max(2, Number(largura.value) || r.geo.largura);
          r.geo.altura = Math.max(2, Number(altura.value) || r.geo.altura);
          if ((destino || SEM_ANDAR) !== andar) {
            // A sala foi para outro andar: entra no canto livre dele.
            r.geo.x = -1000;
            toast(`${s.nome} foi para ${destino || "Sem andar"}`);
            andar = destino || SEM_ANDAR;
            normalizarNovoAndar(s.id);
          }
          vista = null;
          desenhar();
        } }, "Aplicar"),
        el("p", { class: "ct-painel-nota" }, "Tudo é gravado ao clicar em Salvar planta."));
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
    if (p.tipo === "rede") return "rede";
    if (p.situacao === "sem_resposta") return "sem resposta";
    if (p.situacao === "toner") return p.alerta || "toner baixo";
    return "online";
  }

  function painelSala(salas) {
    const s = salas.find((x) => x.id === selecionada);
    if (!s) return el("section", { class: "card ct-painel" }, el("p", { class: "muted" }, "Nenhuma sala neste andar."));
    const linhas = [];
    for (const p of s.pontos.filter((x) => x.tipo === "impressora")) {
      const sup = p.suprimento ? ` · ${(p.suprimento.descricao || "toner").toLowerCase()} ${p.suprimento.percentual}%` : "";
      const estado = { online: "Online", sem_resposta: "Sem resposta", falha_na_consulta: "Sem resposta", aguardando: "Aguardando leitura",
        sem_endereco: "Sem IP cadastrado", indisponivel: "Monitor indisponível" }[p.comunicacao] || p.comunicacao;
      const selo = p.situacao === "toner" ? el("span", { class: "map-selo toner" }, "Toner")
        : p.situacao === "sem_resposta" ? el("span", { class: "map-selo sem_resposta" }, "Offline") : null;
      linhas.push(el("button", { type: "button", class: "map-linha", onclick: () => abrirImpressora(p) },
        el("span", { class: `map-linha-icone ${p.situacao}`, html: icon("print", 19) }),
        el("span", { class: "map-linha-texto" }, el("b", {}, [p.patrimonio, p.marca].filter(Boolean).join(" · ")),
          el("span", { class: "muted" }, estado + sup)),
        selo || el("span", { class: "map-chevron", html: icon("chevR", 16) })));
    }
    for (const p of s.pontos.filter((x) => x.tipo === "rede")) {
      linhas.push(el("button", { type: "button", class: "map-linha", onclick: () => { location.hash = `#/ativos?busca=${encodeURIComponent(p.patrimonio || "")}&destaque=${p.ativo_id}`; } },
        el("span", { class: "map-linha-icone rede", html: icon("server", 19) }),
        el("span", { class: "map-linha-texto" }, el("b", {}, p.patrimonio || "Equipamento de rede"),
          el("span", { class: "muted" }, [p.marca, p.modelo].filter(Boolean).join(" ") || "Rede")),
        el("span", { class: "map-chevron", html: icon("chevR", 16) })));
    }
    for (const g of s.grupos) {
      const nome = g.nome.toLowerCase();
      linhas.push(el("button", { type: "button", class: "map-linha",
        onclick: () => { location.hash = `#/ativos?local=${s.id}${g.categoria_id ? `&categoria=${g.categoria_id}` : ""}`; } },
      el("span", { class: "map-linha-icone", html: icon(/monitor|tela/.test(nome) ? "tela" : "ativos", 19) }),
      el("span", { class: "map-linha-texto" }, el("b", {}, `${g.quantidade} ${g.quantidade === 1 ? nome : pluralizar(nome)}`),
        el("span", { class: "muted" }, g.modelos.join(" · ") || "—")),
      el("span", { class: "map-chevron", html: icon("chevR", 16) })));
    }
    linhas.push(linhaConferencia(s));

    const divergencias = s.conferencia?.fora_do_lugar.length || 0;
    return el("section", { class: "card ct-painel map-sala-painel" },
      el("div", { class: "lt-lista-topo" },
        el("div", {}, el("span", { class: "muted map-sala-andar" }, `${nomeAndar(andar)} · selecionada`),
          el("h2", { class: "map-sala-nome-h" }, s.nome)),
        el("button", { type: "button", class: "btn outline small", onclick: () => { location.hash = `#/ativos?local=${s.id}`; } }, "Abrir na lista")),
      el("div", { class: "map-numeros" },
        el("div", {}, el("b", {}, String(s.ativos)), el("span", {}, s.ativos === 1 ? "ativo" : "ativos")),
        el("div", {}, el("b", {}, String(s.pessoas)), el("span", {}, s.pessoas === 1 ? "pessoa" : "pessoas")),
        el("div", { class: divergencias ? "aviso" : "" }, el("b", {}, String(divergencias)), el("span", {}, divergencias === 1 ? "divergência" : "divergências"))),
      el("h3", { class: "map-secao" }, "Nesta sala"),
      ...linhas);
  }

  function linhaConferencia(s) {
    const c = s.conferencia;
    if (!c) {
      return el("div", { class: "map-linha" },
        el("span", { class: "map-linha-icone", html: icon("contagens", 19) }),
        el("span", { class: "map-linha-texto" }, el("b", {}, "Sala ainda não conferida"),
          el("span", { class: "muted" }, "Leia os equipamentos da sala para comparar com o cadastro")),
        state.podeModulo("contagens") ? el("button", { type: "button", class: "btn outline small", onclick: () => { location.hash = "#/scanner"; } }, "Conferir") : null);
    }
    const n = c.fora_do_lugar.length;
    if (!n) {
      return el("div", { class: "map-linha" },
        el("span", { class: "map-linha-icone ok", html: icon("check", 19) }),
        el("span", { class: "map-linha-texto" }, el("b", {}, "Tudo no lugar"),
          el("span", { class: "muted" }, `Última conferência ${haDias(c.em)}`)));
    }
    return el("div", { class: "map-linha" },
      el("span", { class: "map-linha-icone toner", html: icon("mapPin", 19) }),
      el("span", { class: "map-linha-texto" },
        el("b", {}, n === 1 ? "1 lido aqui, cadastrado em outra sala" : `${n} lidos aqui, cadastrados em outra sala`),
        el("span", { class: "muted" }, `${c.fora_do_lugar.map((a) => a.patrimonio).slice(0, 3).join(", ")}${n > 3 ? "…" : ""} · última conferência ${haDias(c.em)}`)),
      dados.editar ? el("button", { type: "button", class: "btn filled small", onclick: () => corrigir(s) }, "Corrigir") : null);
  }

  async function corrigir(s) {
    const n = s.conferencia.fora_do_lugar.length;
    const ok = await confirmSheet("Corrigir o local",
      `${n === 1 ? "O equipamento lido" : `Os ${n} equipamentos lidos`} em ${s.nome} na última conferência passa${n === 1 ? "" : "m"} a constar nesta sala.`,
      { confirmLabel: "Corrigir", danger: false });
    if (!ok) return;
    try {
      const r = await api.post(`/mapas/${planta}/salas/${s.id}/corrigir`, {});
      toast(r.corrigidos ? `${plural(r.corrigidos, "ativo corrigido", "ativos corrigidos")} para ${r.sala}` : "Nada a corrigir: já estava tudo no lugar");
      await carregar();
    } catch (e) { mostrarErro(e, "corrigir o local"); }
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
    el("span", { class: "map-linha-texto" }, el("b", {}, `${a.patrimonio} · ${a.sala}`),
      el("span", { class: "muted" }, a.tipo === "sem_resposta"
        ? (a.desde ? `Sem resposta desde ${hora(a.desde)}` : "Sem resposta")
        : a.texto || "Toner baixo"))));
    return el("section", { class: "card ct-painel" },
      el("h2", { class: "ct-painel-titulo" }, "Alertas no andar"),
      ...(itens.length ? itens : [el("p", { class: "muted map-vazio" }, "Nenhuma impressora com problema neste andar.")]),
      dados.sem_sala ? el("p", { class: "ct-painel-nota" }, `${plural(dados.sem_sala, "ativo", "ativos")} desta planta sem sala cadastrada não aparece${dados.sem_sala === 1 ? "" : "m"} no mapa.`) : null);
  }

  root.replaceChildren(el("div", { class: "card" }, el("p", { class: "muted", style: "margin:0" }, "Carregando o mapa…")));
  await carregar();
}

function pluralizar(nome) {
  if (/(r|s|z)$/.test(nome)) return nome.endsWith("s") ? nome : nome + "es";
  if (/l$/.test(nome)) return nome.slice(0, -1) + "is";
  if (/ão$/.test(nome)) return nome.slice(0, -2) + "ões";
  return nome + "s";
}
