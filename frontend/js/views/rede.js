/**
 * As telas próprias de Infraestrutura: o panorama, os racks, o mapa da rede e
 * a descoberta automática (um extra, que nasce desligado).
 * @module views/rede
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { topo, trilha } from "../devolucao.js";
import { confirmSheet, dialog, el, emptyState, fmtDate, icon, mostrarErro, skeleton, statusBadge, toast } from "../ui.js";
import { importarAtivos } from "./importar_ativos.js";
import { botaoTrazerInfra, campo, escolha, iconeDoTipo, lugarNoRack, nomeDoPrazo, nomeDoTipo, quandoVence, texto, vagasDoRack } from "./infraestrutura.js";
import { plural, t, tServidor } from "../idioma.js";

const parametros = () => new URLSearchParams(location.hash.split("?")[1] || "");
const link = (rotulo, href) => el("a", { class: "fa-link", href }, rotulo);
const nomeInteiro = (a) => (a.nome === a.codigo ? a.codigo : `${a.codigo} · ${a.nome}`);
const podeEditar = () => state.podeEditar("ativos");
const falhou = (root, titulo, e) => { if (root.isConnected) root.replaceChildren(topo(titulo, []), emptyState("server", t("Não foi possível carregar"), tServidor(e.message))); };
const barra = (pct, rotulo) => el("div", { class: `if-barra${pct >= 90 ? " cheia" : ""}`, role: "progressbar", "aria-label": rotulo, "aria-valuenow": String(Math.round(pct)), "aria-valuemin": "0", "aria-valuemax": "100" },
  el("span", { style: `width:${Math.min(100, pct)}%` }));

// ---------------------------------------------------------------------------
// Panorama
// ---------------------------------------------------------------------------
const GRUPOS = [["rede", t("Rede"), "switchRede", ["switch", "roteador", "firewall", "access_point", "patch_panel"], t("switches, roteadores e access points")],
  ["servidores", t("Servidores"), "server", ["servidor", "storage"], t("servidores e storages")], ["energia", t("Energia"), "bateria", ["nobreak", "pdu"], t("nobreaks e réguas")],
  ["cameras", t("Câmeras"), "camera", ["camera", "gravador"], t("câmeras e gravadores")]];

export async function renderPanorama(root) {
  if (parametros().get("descoberta")) return renderDescoberta(root);
  ctx.setTitle(t("Infraestrutura"));
  ctx.setFab(null);
  root.replaceChildren(skeleton(6));
  let r, descoberta, achados;
  try {
    [r, descoberta, achados] = await Promise.all([api.get("/infraestrutura/resumo"), api.get("/infraestrutura/descoberta").catch(() => null),
      api.get("/infraestrutura/descoberta/achados").catch(() => [])]);
  } catch (e) { falhou(root, t("Infraestrutura"), e); return; }
  if (!root.isConnected) return;
  document.title = t("{dominioLabel} — Resumo", { dominioLabel: state.dominioLabel });
  const novos = achados.filter((a) => !a.ignorado).length;
  const soma = (tipos, quais) => quais.reduce((n, k) => n + (tipos[k] || 0), 0);
  const cabecalho = topo(t("Infraestrutura"), plural(r.total, "{n} equipamento cadastrado", "{n} equipamentos cadastrados"),
    state.isAdmin || descoberta?.ligada ? el("a", { class: "btn text", href: "#/inventario?descoberta=1", html: icon("sliders", 18) + " " + t("Descoberta automática") }) : null,
    botaoTrazerInfra(() => renderPanorama(root)),
    state.isAdmin ? el("button", { type: "button", class: "btn outline", html: icon("upload", 18) + " " + t("Importar"), onclick: () => importarAtivos(() => renderPanorama(root)) }) : null,
    podeEditar() ? el("a", { class: "btn filled", href: "#/ativos?cadastro=1", html: icon("add", 18) + " " + t("Novo equipamento") }) : null);
  if (!r.total) {
    root.replaceChildren(cabecalho, el("section", { class: "card if-comeco" }, el("span", { class: "if-comeco-ic", html: icon("server", 34) }), el("h2", {}, t("Comece pelo que não pode parar")),
      el("p", { class: "muted" }, t("Cadastre primeiro o rack, o switch principal e o nobreak. O desenho do rack e o mapa da rede se montam sozinhos com o que você preencher.")),
      podeEditar() ? el("div", { class: "if-comeco-tipos" }, ...["rack", "switch", "nobreak", "servidor"].map((k) => el("a", { class: "if-tipo", href: `#/ativos?cadastro=1&tipo=${k}` },
        el("span", { html: icon(iconeDoTipo(k), 24) }), el("span", {}, nomeDoTipo(k))))) : null));
    return;
  }
  const contas = el("div", { class: "if-contas" }, ...GRUPOS.map(([chave, nome, ic, tipos, quais]) => el("a", { class: "card if-conta", href: `#/ativos?grupo=${chave}` },
    el("span", { class: "ativos-miniatura", html: icon(ic, 22) }), el("span", {}, el("small", {}, nome), el("b", {}, String(soma(r.tipos, tipos))), el("small", {}, quais)))));
  const atencao = [...r.prazos.map((p) => el("a", { class: "if-linha", href: `#/ativos?id=${p.ativo_id}` },
    el("span", { class: `ativos-miniatura ${p.dias < 0 ? "if-erro" : "if-aviso"}`, html: icon(p.qual === "bateria" ? "bateria" : p.qual === "licenca" ? "certificado" : "telefone", 20) }),
    el("span", {}, el("b", {}, `${nomeDoPrazo(p.qual)}: ${quandoVence(p.dias)}`), el("small", {}, nomeInteiro(p))), el("span", { html: icon("chevR", 18) }))),
  r.manutencao ? el("a", { class: "if-linha", href: "#/ativos?status=manutencao" }, el("span", { class: "ativos-miniatura if-aviso", html: icon("manutencoes", 20) }),
    el("span", {}, el("b", {}, plural(r.manutencao, "{n} equipamento em manutenção", "{n} equipamentos em manutenção"))), el("span", { html: icon("chevR", 18) })) : null].filter(Boolean);
  const contaDoLocal = (l) => GRUPOS.map(([chave, nome, ic, tipos]) => [chave, nome, ic, soma(l.tipos, tipos)]).filter((x) => x[3]);
  root.replaceChildren(cabecalho,
    novos ? el("a", { class: "fn-faixa if-novos", href: "#/inventario?descoberta=1" }, el("span", { class: "fn-ic", html: icon("search", 18) }),
      el("span", {}, plural(novos, "A descoberta achou {n} equipamento que não está cadastrado.", "A descoberta achou {n} equipamentos que não estão cadastrados.")), el("b", {}, t("Ver"))) : "",
    contas,
    el("div", { class: "if-duas" },
      el("section", { class: "card" }, el("h2", { class: "if-h2" }, t("Precisa de atenção")), ...(atencao.length ? atencao
        : [el("p", { class: "if-tudo-bem" }, el("span", { html: icon("check", 18) }), t("Nenhuma bateria, licença ou suporte vencendo."))])),
      el("section", { class: "card" }, el("div", { class: "fa-linha" }, el("h2", {}, t("Racks")), link(t("Abrir"), "#/racks")),
        ...(r.racks.length ? r.racks.map((k) => el("a", { class: "if-rack-linha", href: `#/racks?id=${k.id}` }, el("span", {}, el("b", {}, k.codigo), k.local ? ` · ${k.local}` : ""),
          el("small", {}, t("{n} de {total} U em uso", { n: k.usadas_u, total: k.total_u })), barra(k.usadas_u / k.total_u * 100, k.codigo)))
          : [el("p", { class: "muted sm-dica" }, t("Nenhum rack cadastrado."))]))),
    el("h2", { class: "if-secao" }, t("Por local")),
    el("div", { class: "if-locais" }, ...r.locais.map((l) => el("a", { class: "card if-local", href: l.id ? `#/ativos?local=${l.id}` : "#/ativos" },
      el("div", { class: "fa-linha" }, el("b", {}, l.nome || t("Sem local")), l.prazos || l.manutencao
        ? el("span", { class: "bd b-amarelo" }, plural(l.prazos + l.manutencao, "{n} pendência", "{n} pendências")) : el("span", { class: "bd b-verde" }, t("Tudo certo"))),
      el("div", { class: "if-local-contas" }, ...contaDoLocal(l).map(([, nome, ic, n]) => el("span", { title: nome }, el("i", { html: icon(ic, 18) }), el("b", {}, String(n)), el("small", {}, nome))))))));
}

// ---------------------------------------------------------------------------
// Racks
// ---------------------------------------------------------------------------
export async function renderRacks(root) {
  ctx.setTitle(t("Racks"));
  ctx.setFab(null);
  root.replaceChildren(skeleton(6));
  let dados;
  try { dados = await api.get("/infraestrutura/racks"); }
  catch (e) { falhou(root, t("Racks"), e); return; }
  if (!root.isConnected) return;
  const id = Number(parametros().get("id"));
  const rack = dados.racks.find((r) => r.id === id);
  if (rack) { desenharRack(root, rack, dados); return; }
  root.replaceChildren(topo(t("Racks"), dados.racks.length ? plural(dados.racks.length, "{n} rack", "{n} racks") : null,
    podeEditar() ? el("a", { class: "btn filled", href: "#/ativos?cadastro=1&tipo=rack", html: icon("add", 18) + " " + t("Novo rack") }) : null),
  dados.racks.length ? el("div", { class: "if-racks" }, ...dados.racks.map((r) => el("a", { class: "card if-rack-cartao", href: `#/racks?id=${r.id}` }, armacao(r, { mini: true }),
    el("div", {}, el("b", {}, r.nome), el("small", {}, [r.nome === r.codigo ? null : r.codigo, r.local].filter(Boolean).join(" · ")),
      el("span", { class: "if-livre" }, el("b", {}, String(r.livres_u)), " ", t("U livres")), barra(r.usadas_u / r.total_u * 100, r.codigo),
      el("small", {}, plural(r.itens.length, "{n} equipamento", "{n} equipamentos"))))))
    : el("section", { class: "card if-comeco" }, el("span", { class: "if-comeco-ic", html: icon("modulos", 34) }), el("h2", {}, t("Nenhum rack cadastrado")),
      el("p", { class: "muted" }, t("Cadastre o rack e depois coloque cada equipamento na posição dele. O desenho aparece aqui, igual ao de verdade."))));
}

/** O rack de frente. A posição 1 é a de baixo. */
function armacao(rack, { mini = false, marcado = null, aoClicar = null, aoVago = null } = {}) {
  const ocupadas = new Set();
  const itens = rack.itens.filter((i) => i.rack_u).map((i) => {
    for (let u = i.rack_u; u < i.rack_u + i.altura_u; u++) ocupadas.add(u);
    const enfeite = ["switch", "patch_panel", "roteador", "firewall"].includes(i.tipo) ? "furos" : ["servidor", "storage", "gravador"].includes(i.tipo) ? "gavetas" : null;
    const onde = `top:calc(var(--u) * ${rack.total_u - i.rack_u - i.altura_u + 1});height:calc(var(--u) * ${i.altura_u})`;
    const dentro = [mini ? null : el("b", {}, i.codigo), mini || !enfeite ? null : el("i", { class: enfeite }), mini ? null : el("em", { class: i.status === "em_uso" ? "" : "parado" })];
    return mini ? el("span", { class: `rk-item t-${i.tipo}`, style: onde }, ...dentro)
      : el("button", { type: "button", class: `rk-item t-${i.tipo}${i.id === marcado ? " sel" : ""}`, style: onde, "aria-pressed": String(i.id === marcado),
        title: `${nomeInteiro(i)} · ${lugarNoRack(i.rack_u, i.altura_u)}`, "aria-label": `${nomeInteiro(i)}, ${lugarNoRack(i.rack_u, i.altura_u)}`, onclick: () => aoClicar(i) }, ...dentro);
  });
  const us = Array.from({ length: rack.total_u }, (_, i) => rack.total_u - i);
  const vagas = aoVago ? us.filter((u) => !ocupadas.has(u)).map((u) => el("button", { type: "button", class: "rk-vaga", tabindex: "-1", style: `top:calc(var(--u) * ${rack.total_u - u})`,
    title: t("Colocar equipamento na posição U{u}", { u }), "aria-label": t("Colocar equipamento na posição U{u}", { u }), onclick: () => aoVago(u) }, el("span", { html: icon("add", 12) }))) : [];
  return el("div", { class: `rk${mini ? " mini" : ""}`, "aria-hidden": mini ? "true" : null },
    mini ? null : el("div", { class: "rk-numeros", "aria-hidden": "true" }, ...us.map((u) => el("i", {}, String(u)))), el("div", { class: "rk-corpo", style: `height:calc(var(--u) * ${rack.total_u})` }, ...vagas, ...itens));
}

function desenharRack(root, rack, dados) {
  let marcado = Number(parametros().get("item")) || null;
  let modo = localStorage.getItem("nexus.rack.modo") === "lista" ? "lista" : "desenho";
  const recarregar = () => renderRacks(root);
  const corpo = el("div");
  const botaoModo = (k, rotulo, ic) => el("button", { type: "button", "aria-pressed": String(modo === k), class: modo === k ? "on" : null, html: icon(ic, 17) + " " + rotulo,
    onclick: () => { modo = k; localStorage.setItem("nexus.rack.modo", k); desenhar(); } });
  const seletor = el("div", { class: "if-modos", role: "group", "aria-label": t("Como mostrar") });
  const colocar = (u) => colocarNoRack(rack, dados.sem_rack, u, recarregar);

  function desenhar() {
    seletor.replaceChildren(botaoModo("desenho", t("Desenho"), "modulos"), botaoModo("lista", t("Lista"), "lista"));
    const semPosicao = rack.itens.filter((i) => !i.rack_u);
    const soltos = semPosicao.length ? el("section", { class: "card" }, el("h2", { class: "if-h2" }, t("Neste rack, sem posição")), ...semPosicao.map((i) => el("div", { class: "if-linha" },
      el("span", { class: "ativos-miniatura", html: icon(iconeDoTipo(i.tipo), 20) }), el("span", {}, el("b", {}, i.codigo), el("small", {}, i.nome)),
      podeEditar() ? el("button", { type: "button", class: "btn outline small", onclick: () => mudarPosicao(rack, i, recarregar) }, t("Escolher posição")) : null))) : null;
    if (modo === "lista") {
      corpo.replaceChildren(el("div", { class: "table-wrap" }, el("table", { class: "data ativos-tabela if-tabela" },
        el("thead", {}, el("tr", {}, ...[t("Posição"), t("Equipamento"), t("Tipo"), "IP", t("Status")].map((x) => el("th", {}, x)))),
        el("tbody", {}, ...rack.itens.map((i) => el("tr", {}, el("td", {}, el("strong", {}, lugarNoRack(i.rack_u, i.altura_u) || "—")),
          el("td", {}, link(nomeInteiro(i), `#/ativos?id=${i.id}`)), el("td", {}, nomeDoTipo(i.tipo)), el("td", {}, i.ip || "—"), el("td", { html: statusBadge(i.status) }))),
        rack.itens.length ? null : el("tr", {}, el("td", { colspan: "5", class: "muted" }, t("O rack está vazio.")))))));
      return;
    }
    const i = rack.itens.find((x) => x.id === marcado);
    const par = (rotulo, valor) => (valor ? [el("dt", {}, rotulo), el("dd", {}, valor)] : []);
    const energia = i?.energia_id ? dados.energia.find((e) => e.id === i.energia_id) : null;
    const conta = (rotulo, valor, abaixo) => el("div", { class: "card if-numero" }, el("small", {}, rotulo), el("b", {}, valor), abaixo ? el("small", {}, abaixo) : null);
    corpo.replaceChildren(el("div", { class: "if-rack" },
      el("section", { class: "card if-rack-frente" }, armacao(rack, { marcado, aoClicar: (x) => { marcado = x.id === marcado ? null : x.id; desenhar(); corpo.querySelector(".rk-item.sel")?.focus({ preventScroll: true });
          // No celular os dados ficam abaixo do desenho.
          if (marcado && matchMedia("(max-width: 1100px)").matches) corpo.querySelector(".if-rack-lado").scrollIntoView({ block: "center", behavior: "smooth" }); },
        aoVago: podeEditar() ? colocar : null })),
      el("div", { class: "if-rack-lado" },
        i ? el("section", { class: "card" }, el("div", { class: "fa-linha" }, el("h2", {}, nomeInteiro(i)), el("span", { html: statusBadge(i.status) })),
          el("dl", { class: "fa-dados" }, ...par(t("Posição"), lugarNoRack(i.rack_u, i.altura_u)), ...par(t("Tipo"), nomeDoTipo(i.tipo)), ...par(t("Modelo"), i.modelo), ...par("IP", i.ip),
            ...par(t("Energia"), energia ? nomeInteiro(energia) : null), ...par(t("Portas"), i.portas ? String(i.portas) : null)),
          el("div", { class: "if-botoes" }, el("a", { class: "btn filled", href: `#/ativos?id=${i.id}` }, t("Abrir ficha")),
            podeEditar() ? el("button", { type: "button", class: "btn outline", onclick: () => mudarPosicao(rack, i, recarregar) }, t("Mudar de posição")) : null,
            podeEditar() ? el("button", { type: "button", class: "btn text", onclick: () => tirar(rack, i, recarregar) }, t("Tirar do rack")) : null))
          : el("section", { class: "card" }, el("p", { class: "muted if-dica" }, el("span", { html: icon("cursor", 18) }),
            !rack.itens.length ? t("O rack está vazio. Clique em uma posição para colocar o primeiro equipamento.")
              : podeEditar() ? t("Clique em um equipamento para ver os dados, ou em uma posição vazia para colocar outro.") : t("Clique em um equipamento para ver os dados."))),
        el("div", { class: "if-numeros" }, conta(t("Espaço livre"), `${rack.livres_u} U`, maiorVao(rack)),
          rack.consumo_total ? conta(t("Consumo"), `${rack.consumo_total} W`, rack.energia.join(", ")) : null,
          rack.peso_total ? conta(t("Peso"), `${rack.peso_total} kg`, rack.peso_max ? t("limite {n} kg", { n: rack.peso_max }) : null) : null),
        soltos)));
  }
  root.replaceChildren(topo(rack.nome, trilha("#/racks", t("Racks"), [rack.codigo, `${rack.total_u} U`, rack.local].filter(Boolean).join(" · ")), seletor,
    el("a", { class: "btn outline", href: `#/ativos?id=${rack.id}` }, t("Ficha do rack")),
    podeEditar() ? el("button", { type: "button", class: "btn filled", html: icon("add", 18) + " " + t("Colocar equipamento"), onclick: () => colocar(null) }) : null), corpo);
  desenhar();
}

function maiorVao(rack) {
  const livres = new Set(vagasDoRack(rack, 1));
  let melhor = [0, 0], inicio = null;
  for (let u = 1; u <= rack.total_u + 1; u++) {
    if (livres.has(u)) { inicio ??= u; continue; }
    if (inicio !== null && u - inicio > melhor[1]) melhor = [inicio, u - inicio];
    inicio = null;
  }
  return melhor[1] ? t("maior espaço: {lugar}", { lugar: lugarNoRack(...melhor) }) : t("sem espaço");
}

async function gravarPosicao(ativo, corpo, aoConcluir, aviso) {
  try {
    await api.put(`/infraestrutura/${ativo.id}/posicao`, corpo);
    toast(aviso);
    aoConcluir();
    return true;
  } catch (e) { mostrarErro(e, t("mudar a posição")); return false; }
}
const tirar = async (rack, i, aoConcluir) => {
  if (await confirmSheet(t("Tirar do rack"), t("Tirar {nome} do rack? O cadastro dele continua.", { nome: nomeInteiro(i) }))) gravarPosicao(i, { rack_id: null }, aoConcluir, t("Equipamento fora do rack"));
};

function seletorDeVaga(rack, ativoId, altura, atual) {
  const alto = texto("altura_u", altura, { type: "number", min: "1", max: "60", inputmode: "numeric" });
  const vaga = el("select", { name: "rack_u" });
  let pedida = atual;
  const desenhar = () => {
    const n = Math.max(1, Number(alto.value) || 1), livres = vagasDoRack(rack, n, ativoId);
    vaga.replaceChildren(...(livres.length ? livres.map((u) => el("option", { value: u, selected: u === pedida || null }, lugarNoRack(u, n))) : [el("option", { value: "" }, t("Não cabe neste rack"))]));
  };
  alto.addEventListener("input", desenhar);
  vaga.addEventListener("change", () => { pedida = Number(vaga.value); });
  desenhar();
  return { corpo: el("div", { class: "if-dois" }, campo(t("Altura (U)"), alto), campo(t("Posição livre"), vaga)), altura: alto,
    ler: () => ({ rack_id: rack.id, rack_u: Number(vaga.value) || null, altura_u: Math.max(1, Number(alto.value) || 1) }) };
}

function mudarPosicao(rack, i, aoConcluir) {
  const lugar = seletorDeVaga(rack, i.id, i.altura_u, i.rack_u);
  dialog({ title: t("Posição de {codigo}", { codigo: i.codigo }), body: el("div", { class: "nc-form" }, lugar.corpo), actions: [{ label: t("Cancelar"), variant: "text" },
    { label: t("Salvar"), variant: "filled", onClick: async (close) => { if (await gravarPosicao(i, lugar.ler(), aoConcluir, t("Posição salva"))) close(); } }] });
}

function colocarNoRack(rack, soltos, u, aoConcluir) {
  const novo = `#/ativos?cadastro=1&rack=${rack.id}${u ? `&u=${u}` : ""}`;
  if (!soltos.length) { location.hash = novo; return; }
  const qual = escolha("ativo", soltos.map((s) => [s.id, `${nomeInteiro(s)} (${nomeDoTipo(s.tipo)})`]), soltos[0].id);
  const lugar = seletorDeVaga(rack, null, soltos[0].altura_u, u);
  qual.addEventListener("change", () => { lugar.altura.value = soltos.find((s) => String(s.id) === qual.value).altura_u; lugar.altura.dispatchEvent(new Event("input")); });
  const modal = dialog({ title: t("Colocar equipamento"), body: el("div", { class: "nc-form" }, campo(t("Equipamento já cadastrado"), qual), lugar.corpo,
    el("p", { class: "muted sm-dica" }, t("Não está na lista?"), " ", el("a", { class: "fa-link", href: novo, onclick: () => modal.close() }, t("Cadastrar um novo")))),
  actions: [{ label: t("Cancelar"), variant: "text" }, { label: t("Colocar"), variant: "filled", onClick: async (close) => {
    if (await gravarPosicao({ id: qual.value }, lugar.ler(), aoConcluir, t("Equipamento no rack"))) close();
  } }] });
}

// ---------------------------------------------------------------------------
// Mapa da rede e da energia
// ---------------------------------------------------------------------------
const L = 184, A = 58, VAO = 18, NIVEL = 104, FILA = 4;
const RAIZ = { firewall: 3, roteador: 4, switch: 2, nobreak: 5, pdu: 1 };

/** Desenha de cima para baixo: quem alimenta os outros no alto; pontas empilhadas de quatro em quatro. */
export function arrumar(nos, ligacoes) {
  const vizinhos = new Map(nos.map((n) => [n.id, []]));
  for (const c of ligacoes) { vizinhos.get(c.de)?.push(c.para); vizinhos.get(c.para)?.push(c.de); }
  const ordem = [...nos].filter((n) => vizinhos.get(n.id).length).sort((a, b) => (RAIZ[b.tipo] || 0) - (RAIZ[a.tipo] || 0) || vizinhos.get(b.id).length - vizinhos.get(a.id).length);
  const lugar = new Map(), arvore = new Set(), vistos = new Set();
  let esquerda = 0, fundo = 0;
  function filhosDe(raiz) {
    const filhos = new Map(), fila = [raiz];
    vistos.add(raiz);
    while (fila.length) {
      const id = fila.shift();
      const novos = vizinhos.get(id).filter((v, i, todos) => !vistos.has(v) && todos.indexOf(v) === i);
      novos.forEach((v) => { vistos.add(v); arvore.add(`${Math.min(id, v)}-${Math.max(id, v)}`); });
      filhos.set(id, novos);
      fila.push(...novos);
    }
    return filhos;
  }
  function por(id, filhos, x, y) {
    const meus = filhos.get(id);
    const ramos = meus.filter((f) => filhos.get(f).length), folhas = meus.filter((f) => !filhos.get(f).length);
    let cursor = x;
    for (const r of ramos) cursor = por(r, filhos, cursor, y + NIVEL) + VAO;
    for (let i = 0; i < folhas.length; i += FILA) {
      folhas.slice(i, i + FILA).forEach((f, j) => { lugar.set(f, { x: cursor, y: y + NIVEL + j * (A + 10), fila: j }); fundo = Math.max(fundo, y + NIVEL + j * (A + 10) + A); });
      cursor += L + VAO;
    }
    const fim = Math.max(x + L, cursor - VAO);
    lugar.set(id, { x: x + (fim - x - L) / 2, y, fila: 0 });
    fundo = Math.max(fundo, y + A);
    return fim;
  }
  for (const n of ordem) if (!vistos.has(n.id)) esquerda = por(n.id, filhosDe(n.id), esquerda, 0) + VAO * 2;
  return { lugar, arvore, largura: Math.max(0, esquerda - VAO * 2), altura: fundo, soltos: nos.filter((n) => !lugar.has(n.id)) };
}

const DE_FORA = { ti: (n) => plural(n, "{n} computador", "{n} computadores"), impressora: (n) => plural(n, "{n} impressora", "{n} impressoras"),
  smartphone: (n) => plural(n, "{n} aparelho", "{n} aparelhos"), outros: (n) => plural(n, "{n} outra ponta", "{n} outras pontas") };
const pontasDe = (n) => Object.entries(n.pontas).map(([k, v]) => (DE_FORA[k] || DE_FORA.outros)(v)).join(" · ");

export async function renderRede(root) {
  const ver = parametros().get("ver") === "energia" ? "energia" : "rede";
  const titulo = ver === "rede" ? t("Mapa da rede") : t("Mapa da energia");
  ctx.setTitle(titulo);
  ctx.setFab(null);
  root.replaceChildren(skeleton(6));
  let m;
  try { m = await api.get("/infraestrutura/mapa", { ver }); }
  catch (e) { falhou(root, titulo, e); return; }
  if (!root.isConnected) return;
  const cabecalho = topo(titulo, ver === "rede" ? t("Montado sozinho com as portas preenchidas nos switches.") : t("Quem alimenta quem: o que para junto se um nobreak falhar."),
    el("div", { class: "if-modos", role: "group", "aria-label": t("O que mostrar") }, ...[["rede", t("Rede"), "switchRede"], ["energia", t("Energia"), "bateria"]].map(([k, nome, ic]) =>
      el("a", { href: k === "rede" ? "#/rede" : "#/rede?ver=energia", class: ver === k ? "on" : null, "aria-current": ver === k ? "page" : null, html: icon(ic, 17) + " " + nome }))));
  if (!m.nos.length || !m.ligacoes.length) {
    root.replaceChildren(cabecalho, el("section", { class: "card if-comeco" }, el("span", { class: "if-comeco-ic", html: icon(ver === "rede" ? "switchRede" : "bateria", 34) }),
      el("h2", {}, t("O mapa ainda não tem ligações")), el("p", { class: "muted" }, ver === "rede" ? t("Abra a ficha de um switch, clique em uma porta e diga o que está ligado nela. A ligação aparece aqui na hora.")
        : t("No cadastro de cada equipamento, escolha o nobreak ou a régua em que ele está ligado.")),
      el("a", { class: "btn filled", href: `#/ativos?grupo=${ver === "rede" ? "rede" : "energia"}` }, ver === "rede" ? t("Ver os switches") : t("Ver os nobreaks"))));
    return;
  }
  const { lugar, arvore, largura, altura, soltos } = arrumar(m.nos, m.ligacoes);
  const porId = new Map(m.nos.map((n) => [n.id, n]));
  const cabosDe = (id) => m.ligacoes.filter((c) => c.de === id || c.para === id);
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("width", largura);
  svg.setAttribute("height", altura);
  svg.setAttribute("aria-hidden", "true");
  const tracos = m.ligacoes.map((c) => {
    let [a, b] = [lugar.get(c.de), lugar.get(c.para)];
    if (a.y > b.y) [a, b] = [b, a];
    const deArvore = arvore.has(`${Math.min(c.de, c.para)}-${Math.max(c.de, c.para)}`);
    const x1 = a.x + L / 2, y1 = a.y + A, x2 = b.x + L / 2, meio = y1 + (NIVEL - A) / 2;
    const d = !deArvore ? `M${x1} ${a.y + A / 2}C${x1} ${a.y + A / 2 + 70} ${x2} ${b.y - 50} ${x2} ${b.y + A / 2}`
      : b.fila ? `M${x1} ${y1}V${meio}H${b.x - 8}V${b.y + A / 2}H${b.x}` : `M${x1} ${y1}V${meio}H${x2}V${b.y}`;
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", d);
    p.setAttribute("class", deArvore ? "cabo" : "cabo extra");
    svg.append(p);
    return [c, p];
  });
  const detalhe = el("section", { class: "card if-mapa-detalhe", "aria-live": "polite" });
  const palco = el("div", { class: "if-mapa-palco", style: `width:${largura}px;height:${altura}px` }, svg);
  let marcado = null;
  const botoes = new Map();
  for (const n of m.nos) {
    const p = lugar.get(n.id);
    if (!p) continue;
    const sub = n.nome !== n.codigo ? n.nome : pontasDe(n) || nomeDoTipo(n.tipo);
    const b = el("button", { type: "button", class: `if-no${n.status === "manutencao" ? " parado" : ""}`, style: `left:${p.x}px;top:${p.y}px;width:${L}px;height:${A}px`, title: [nomeInteiro(n), pontasDe(n)].filter(Boolean).join(" · "), onclick: () => { marcado = marcado === n.id ? null : n.id; marcar(); } },
      el("span", { html: icon(iconeDoTipo(n.tipo), 20) }), el("span", {}, el("b", {}, n.codigo), el("small", {}, sub)));
    botoes.set(n.id, b);
    palco.append(b);
  }
  function marcar() {
    const meus = marcado ? cabosDe(marcado) : [];
    const acesos = new Set([marcado, ...meus.flatMap((c) => [c.de, c.para])]);
    botoes.forEach((b, id) => { b.classList.toggle("sel", id === marcado); b.classList.toggle("apagado", Boolean(marcado) && !acesos.has(id)); b.setAttribute("aria-pressed", String(id === marcado)); });
    tracos.forEach(([c, p]) => { p.classList.toggle("aceso", meus.includes(c)); p.classList.toggle("apagado", Boolean(marcado) && !meus.includes(c)); });
    if (!marcado) { detalhe.replaceChildren(el("p", { class: "muted if-dica" }, el("span", { html: icon("cursor", 18) }), t("Clique em um equipamento para ver em que ele está ligado."))); return; }
    const n = porId.get(marcado);
    detalhe.replaceChildren(el("div", { class: "fa-linha" }, el("h2", {}, nomeInteiro(n)), el("a", { class: "btn outline small", href: `#/ativos?id=${n.id}` }, t("Abrir ficha"))),
      el("p", { class: "muted" }, [nomeDoTipo(n.tipo), n.ip, pontasDe(n)].filter(Boolean).join(" · ")),
      el("ul", { class: "if-ligacoes" }, ...[...meus].sort((a, b) => (a.portas[marcado]?.[0] ?? 9999) - (b.portas[marcado]?.[0] ?? 9999)).map((c) => {
        const outro = porId.get(c.de === marcado ? c.para : c.de);
        const minhas = c.portas[marcado], dele = c.portas[outro.id];
        return el("li", {}, el("small", {}, minhas ? plural(minhas.length, "Porta {portas}", "Portas {portas}", { portas: minhas.join(", ") }) : ver === "energia" ? (c.de === marcado ? t("Alimenta") : t("Alimentado por")) : t("Ligado em")),
          link(nomeInteiro(outro), `#/ativos?id=${outro.id}`), dele ? ` · ${plural(dele.length, "porta {portas} dele", "portas {portas} dele", { portas: dele.join(", ") })}` : "");
      })));
  }
  root.replaceChildren(cabecalho, el("section", { class: "card if-mapa", tabindex: "0", "aria-label": titulo }, palco), detalhe,
    soltos.length ? el("section", { class: "card" }, el("h2", { class: "if-h2" }, t("Sem ligação informada")), el("div", { class: "if-juntos neutro" }, ...soltos.map((n) =>
      el("a", { href: `#/ativos?id=${n.id}` }, el("span", { html: icon(iconeDoTipo(n.tipo), 16) }), n.codigo, el("small", {}, [n.nome === n.codigo ? null : n.nome, pontasDe(n)].filter(Boolean).join(" · ")))))) : "");
  marcar();
  const area = palco.parentElement;
  area.scrollLeft = (area.scrollWidth - area.clientWidth) / 2;
}

// ---------------------------------------------------------------------------
// Descoberta automática
// ---------------------------------------------------------------------------
const INTERVALOS = [["", t("Só quando eu pedir")], [1, t("A cada hora")], [6, t("A cada 6 horas")], [12, t("A cada 12 horas")], [24, t("Uma vez por dia")], [168, t("Uma vez por semana")]];

async function renderDescoberta(root) {
  ctx.setTitle(t("Descoberta automática"));
  ctx.setFab(null);
  root.replaceChildren(skeleton(4));
  let cfg, achados;
  try { [cfg, achados] = await Promise.all([api.get("/infraestrutura/descoberta"), api.get("/infraestrutura/descoberta/achados")]); }
  catch (e) { falhou(root, t("Descoberta automática"), e); return; }
  if (!root.isConnected) return;
  const cabecalho = topo(t("Descoberta automática"), trilha("#/inventario", t("Infraestrutura"), t("Opcional")));
  if (cfg.precisa_planta) {
    root.replaceChildren(cabecalho, el("section", { class: "card" }, emptyState("building", t("Escolha uma planta"), t("A descoberta é configurada em cada planta. Escolha uma no alto da tela."))));
    return;
  }
  const recarregar = () => { if (root.isConnected && parametros().get("descoberta")) renderDescoberta(root); };
  if (cfg.lendo) setTimeout(recarregar, 4000);
  root.replaceChildren(cabecalho, el("div", { class: "if-descoberta" }, cartaoConfig(cfg, recarregar), cfg.ligada ? cartaoLeitura(cfg, recarregar) : null, cfg.ligada ? cartaoAchados(achados, cfg, recarregar) : null));
}

function cartaoConfig(cfg, recarregar) {
  const chave = el("button", { type: "button", role: "switch", class: "if-chave", "aria-checked": String(cfg.ligada), "aria-label": t("Descoberta automática"), disabled: !state.isAdmin || null });
  const estado = el("b", {}, cfg.ligada ? t("Ligada") : t("Desligada"));
  const senha = el("input", { type: "password", name: "senha", maxlength: 120, autocomplete: "new-password", placeholder: cfg.tem_senha ? t("Guardada. Preencha só para trocar.") : "" });
  const form = el("form", { class: "if-config", novalidate: true, hidden: !cfg.ligada || !state.isAdmin },
    el("div", { class: "sm-campos" }, campo(t("IP do switch principal"), texto("endereco", cfg.endereco, { maxlength: 45, placeholder: "192.0.2.2", spellcheck: "false" })),
      campo(t("Senha de leitura (comunidade SNMP)"), senha), campo(t("Ler de novo"), escolha("intervalo_horas", INTERVALOS, cfg.intervalo_horas))),
    el("p", { class: "muted sm-dica" }, t("O SNMP precisa estar ligado no switch, só para leitura. O Nexus nunca altera nada nos equipamentos, e a senha fica criptografada.")),
    el("div", { class: "if-botoes" }, el("button", { type: "submit", class: "btn filled" }, cfg.ligada ? t("Salvar") : t("Ligar"))));
  const gravar = async (ligada) => {
    const d = Object.fromEntries(new FormData(form));
    try {
      // Com senha, o pedido não pode esperar guardado no navegador.
      await api.request("PUT", "/infraestrutura/descoberta", { enfileirar: false, body: { ligada, endereco: d.endereco.trim() || null, intervalo_horas: Number(d.intervalo_horas) || null, ...(d.senha ? { senha: d.senha } : {}) } });
      toast(ligada ? t("Descoberta ligada") : t("Descoberta desligada"));
      recarregar();
    } catch (e) { mostrarErro(e, t("salvar a descoberta")); }
  };
  form.addEventListener("submit", (e) => { e.preventDefault(); gravar(true); });
  chave.addEventListener("click", async () => {
    if (cfg.ligada) {
      if (await confirmSheet(t("Desligar a descoberta"), t("O Nexus para de ler os equipamentos. O que já está cadastrado continua."), { danger: false })) gravar(false);
      return;
    }
    // Ligar pede os dados primeiro; só vale depois de salvar.
    form.hidden = !form.hidden;
    if (!form.hidden) form.querySelector("[name=endereco]").focus();
  });
  return el("section", { class: "card dv-cartao" }, el("div", { class: "if-liga" }, el("div", {}, estado,
    el("p", { class: "muted" }, t("O cadastro na mão funciona sem isto. Ligada, ela lê os switches, preenche as portas e avisa do que ainda não está cadastrado. Nada entra no inventário sem a sua aprovação."))), chave),
  !state.isAdmin && !cfg.ligada ? el("p", { class: "muted sm-dica" }, t("Só o administrador pode ligar.")) : null,
  !cfg.disponivel ? el("div", { class: "fn-faixa aviso" }, el("span", { class: "fn-ic", html: icon("alerta", 18) }), el("span", {}, t("A leitura por SNMP não está instalada neste servidor."))) : null, form);
}

function cartaoLeitura(cfg, recarregar) {
  return el("section", { class: "card dv-cartao" }, el("div", { class: "fa-linha" }, el("div", {}, el("h2", {}, t("Leitura")),
    el("p", { class: "muted sm-dica", role: "status" }, cfg.lendo ? t("Lendo os equipamentos… Pode levar alguns minutos.") : cfg.ultima_em ? t("Última leitura em {data}", { data: fmtDate(cfg.ultima_em, true) }) : t("Nenhuma leitura ainda."))),
  podeEditar() ? el("button", { type: "button", class: "btn outline", disabled: cfg.lendo || !cfg.disponivel || null, html: icon("refresh", 18) + " " + (cfg.lendo ? t("Lendo…") : t("Ler agora")), onclick: async (e) => {
    e.currentTarget.disabled = true;
    try { await api.request("POST", "/infraestrutura/descoberta/ler", { enfileirar: false }); } catch (erro) { mostrarErro(erro, t("começar a leitura")); }
    recarregar();
  } }) : null),
  cfg.ultimo_erro && !cfg.lendo ? el("div", { class: "fn-faixa aviso" }, el("span", { class: "fn-ic", html: icon("alerta", 18) }), el("span", {}, tServidor(cfg.ultimo_erro))) : null);
}

function cartaoAchados(achados, cfg, recarregar) {
  const novos = achados.filter((a) => !a.ignorado), ignorados = achados.filter((a) => a.ignorado);
  const escolhidos = new Set();
  const adicionar = el("button", { type: "button", class: "btn filled", disabled: true }), ignorar = el("button", { type: "button", class: "btn text", disabled: true }, t("Ignorar"));
  const contar = () => {
    adicionar.disabled = ignorar.disabled = !escolhidos.size;
    adicionar.textContent = escolhidos.size ? plural(escolhidos.size, "Cadastrar {n} equipamento", "Cadastrar {n} equipamentos") : t("Cadastrar");
  };
  const enviar = async (rota, ids, aviso) => {
    try { await api.request("POST", rota, { body: { ids }, enfileirar: false }); toast(aviso); recarregar(); }
    catch (e) { mostrarErro(e, t("atualizar a lista")); }
  };
  adicionar.onclick = () => enviar("/infraestrutura/descoberta/adicionar", [...escolhidos], t("Equipamentos cadastrados"));
  ignorar.onclick = () => enviar("/infraestrutura/descoberta/ignorar", [...escolhidos], t("Equipamentos ignorados"));
  const dados = (a) => el("span", {}, el("b", {}, a.nome || a.ip), el("small", {}, [a.nome ? a.ip : null, a.descricao].filter(Boolean).join(" · ")));
  contar();
  return el("section", { class: "card dv-cartao" }, el("h2", {}, t("Achados na rede")), novos.length ? el("p", { class: "muted sm-dica" }, t("Marque o que é da empresa. O resto pode ser ignorado.")) : null,
    novos.length ? el("div", {}, ...novos.map((a) => el(podeEditar() ? "label" : "div", { class: "sm-achado" },
      podeEditar() ? el("input", { type: "checkbox", onchange: (e) => { if (e.target.checked) escolhidos.add(a.id); else escolhidos.delete(a.id); contar(); } }) : el("span"),
      dados(a), el("span", { class: "ac-et" }, nomeDoTipo(a.tipo)), a.respondeu ? null : el("span", { class: "ac-et mudou", title: t("Outro equipamento informou que ele existe, mas ele não respondeu à leitura.") }, t("Não respondeu")))))
      : el("p", { class: "muted" }, cfg.ultima_em && !cfg.ultimo_erro ? t("Nada novo. Tudo o que a leitura viu já está cadastrado.") : t("O que a leitura encontrar aparece aqui.")),
    novos.length && podeEditar() ? el("div", { class: "if-botoes" }, adicionar, ignorar) : null,
    ignorados.length ? el("details", { class: "if-ignorados" }, el("summary", {}, plural(ignorados.length, "{n} ignorado", "{n} ignorados")), ...ignorados.map((a) => el("div", { class: "sm-achado" }, el("span"), dados(a),
      podeEditar() ? el("button", { type: "button", class: "btn text small", onclick: () => enviar("/infraestrutura/descoberta/ignorar?voltar=true", [a.id], t("De volta à lista")) }, t("Voltar")) : null))) : null);
}
