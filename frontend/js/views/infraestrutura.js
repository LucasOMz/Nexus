/**
 * Infraestrutura: o cadastro por tipo, a ficha, as portas e a vinda de Computadores.
 *
 * A lista é a mesma de Ativos. Racks, mapa e panorama ficam em `views/rede.js`.
 * @module views/infraestrutura
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { topo, trilha } from "../devolucao.js";
import { dialog, el, emptyState, fmtDate, icon, mostrarErro, skeleton, STATUS_LABEL, toast } from "../ui.js";
import { loadLookups, optionsOf } from "../lookups.js";
import { camposExtras, diaMesAno, lerCamposExtras } from "./ativos.js";
import { plural, t, tServidor } from "../idioma.js";

/** Os tipos, na ordem em que a pessoa escolhe. */
export const TIPO_INFRA = {
  switch: [t("Switch"), "switchRede"], roteador: [t("Roteador"), "globo"], firewall: [t("Firewall"), "shield"],
  access_point: [t("Access point"), "wifi"], servidor: [t("Servidor"), "server"], storage: [t("Storage"), "disco"],
  nobreak: [t("Nobreak"), "bateria"], pdu: [t("Régua de energia"), "tomada"], camera: [t("Câmera"), "camera"], gravador: [t("Gravador"), "play"],
  patch_panel: [t("Patch panel"), "grade"], rack: [t("Rack"), "modulos"], outro: [t("Outro"), "cube3d"],
};
export const GRUPOS_INFRA = [["rede", t("Rede (todos)")], ["servidores", t("Servidores e storages")], ["energia", t("Energia")], ["cameras", t("Câmeras e gravadores")]];
export const nomeDoTipo = (tipo) => (TIPO_INFRA[tipo] || TIPO_INFRA.outro)[0];
export const iconeDoTipo = (tipo) => (TIPO_INFRA[tipo] || TIPO_INFRA.outro)[1];
export const FORA_DO_RACK = ["rack", "access_point", "camera"];
const ALTURA_RACK = 42;
/** "U25 a U26", contando de baixo. */
export const lugarNoRack = (u, altura = 1) => (!u ? null : altura > 1 ? t("U{de} a U{ate}", { de: u, ate: u + altura - 1 }) : `U${u}`);

const IMPORTANCIA = { alta: t("Alta: a empresa para"), media: t("Média: atrapalha um setor"), baixa: t("Baixa: dá para esperar") };
// [nome, rótulo, formato, exemplo]. O servidor confere os mesmos campos em `services/infraestrutura.TIPOS`.
const CAMPOS = {
  switch: [["portas", t("Quantas portas"), "n", "24"], ["portas_fibra", t("Portas de fibra"), "n"], ["velocidade", t("Velocidade"), "t", "1 Gbps"], ["poe", t("Alimenta pelo cabo (PoE)"), "sn"], ["poe_w", t("Potência do PoE (W)"), "n"]],
  roteador: [["portas", t("Quantas portas"), "n", "5"], ["velocidade", t("Velocidade"), "t", "1 Gbps"]],
  firewall: [["portas", t("Quantas portas"), "n", "8"], ["licenca", t("Licença"), "t"], ["licenca_ate", t("Licença até"), "d"]],
  access_point: [["redes", t("Redes Wi-Fi"), "t", t("Ex.: Empresa, Visitantes")], ["padrao", t("Padrão"), "t", "Wi-Fi 6"]],
  servidor: [["processador", t("Processador"), "t"], ["ram_gb", t("Memória (GB)"), "n"], ["discos", t("Discos"), "t"], ["sistema", t("Sistema"), "t"],
    ["funcao", t("Para que serve"), "t", t("Ex.: sistema de gestão")], ["importancia", t("Se parar"), "imp"], ["backup", t("Backup"), "t", t("Ex.: todo dia, às 22 h")]],
  storage: [["capacidade_tb", t("Capacidade (TB)"), "n"], ["discos", t("Discos"), "t"], ["raid", "RAID", "t", "RAID 5"]],
  nobreak: [["potencia_va", t("Potência (VA)"), "n", "3000"], ["autonomia_min", t("Autonomia (minutos)"), "n"], ["baterias", t("Quantas baterias"), "n"],
    ["bateria_troca", t("Baterias trocadas em"), "d"], ["bateria_ate", t("Trocar baterias até"), "d"]],
  pdu: [["tomadas", t("Quantas tomadas"), "n"], ["corrente_a", t("Corrente (A)"), "n"]],
  camera: [["aponta", t("O que ela filma"), "t", t("Ex.: portão da doca")], ["resolucao", t("Resolução"), "t", "2 MP"], ["gravador", t("Grava em"), "t"]],
  gravador: [["canais", t("Canais"), "n", "16"], ["capacidade_tb", t("Capacidade (TB)"), "n"], ["dias_gravacao", t("Dias de gravação"), "n"]],
  patch_panel: [["portas", t("Quantas portas"), "n", "24"]],
  rack: [["peso_max_kg", t("Peso máximo (kg)"), "n"]],
  outro: [["descricao", t("O que é"), "t"]],
};
const SEM_REDE = ["patch_panel", "rack"];

// ---------------------------------------------------------------------------
// Cadastro
// ---------------------------------------------------------------------------
let numeroDoCampo = 0;
export function campo(rotulo, entrada, ajuda = null) {
  entrada.id ||= `if-campo-${++numeroDoCampo}`;
  return el("div", { class: "field" }, el("label", { for: entrada.id }, rotulo), entrada, ajuda);
}
export const texto = (name, valor, extra = {}) => el("input", { name, value: valor ?? "", autocomplete: "off", ...extra });
export const escolha = (name, opcoes, valor) => el("select", { name }, ...opcoes.map(([v, r]) =>
  el("option", { value: v, selected: String(v) === String(valor ?? "") || null }, r)));
const cartao = (titulo, ...filhos) => el("section", { class: "card dv-cartao" }, titulo ? el("h2", {}, titulo) : null, ...filhos);

/** As posições em que o equipamento cabe, contando de baixo. */
export function vagasDoRack(rack, altura, ativoId) {
  const ocupadas = new Set();
  for (const i of rack.itens) if (i.rack_u && i.id !== ativoId) for (let u = i.rack_u; u < i.rack_u + i.altura_u; u++) ocupadas.add(u);
  const livres = [];
  for (let u = rack.total_u - altura + 1; u >= 1; u--) if (Array.from({ length: altura }, (_, i) => u + i).every((n) => !ocupadas.has(n))) livres.push(u);
  return livres;
}

function camposDoTipo(tipo, dados) {
  return CAMPOS[tipo].map(([nome, rotulo, formato, exemplo]) => {
    const valor = dados[nome];
    const entrada = formato === "sn" ? escolha(`d_${nome}`, [["", t("— Não informado —")], ["true", t("Sim")], ["false", t("Não")]], valor)
      : formato === "imp" ? escolha(`d_${nome}`, [["", t("— Não informado —")], ...Object.entries(IMPORTANCIA)], valor)
        : texto(`d_${nome}`, valor, { ...(formato === "n" ? { type: "number", min: "0", step: "any" } : formato === "d" ? { type: "date" } : { maxlength: 300 }), ...(exemplo ? { placeholder: exemplo } : {}) });
    return campo(rotulo, entrada);
  });
}

async function montarFormulario(ativo, opcoes = {}) {
  const [lookups, extras, fotos, rk] = await Promise.all([loadLookups(), api.get("/campos-extras", { dominio: "infra", todos: true }).catch(() => []),
    api.get("/admin/fotos", { dominio: "infra" }).catch(() => []), api.get("/infraestrutura/racks").catch(() => ({ racks: [], energia: [] }))]);
  const a = { ...(opcoes.preencher || {}), ...(ativo || {}) };
  const f = a.infra || { rack_id: opcoes.rack || null };
  const dados = { ...(f.dados || {}) };
  const novo = !ativo;
  let tipo = f.tipo || opcoes.tipo || "switch";
  const lista = (nome, itens, valor) => {
    const sel = el("select", { name: nome, html: optionsOf(itens) });
    sel.value = valor ?? "";
    return sel;
  };

  // --- O tipo -------------------------------------------------------------
  const tipos = el("div", { class: "if-tipos", role: "radiogroup", "aria-label": t("Tipo do equipamento") });
  const tituloDados = el("h2");
  const caixaDados = el("div", { class: "sm-campos" });
  function guardarDados() {
    for (const e of caixaDados.querySelectorAll("[name^=d_]")) dados[e.name.slice(2)] = e.value;
  }
  function escolher(novoTipo, focar) {
    guardarDados();
    tipo = novoTipo;
    desenharTipo();
    if (focar) tipos.querySelector("[aria-checked=true]")?.focus();
  }
  function desenharTipo() {
    const chaves = Object.keys(TIPO_INFRA);
    tipos.replaceChildren(...chaves.map((k) => el("button", { type: "button", role: "radio", class: `if-tipo${k === tipo ? " on" : ""}`, "aria-checked": String(k === tipo),
      tabindex: k === tipo ? "0" : "-1", onclick: () => escolher(k, true),
      onkeydown: (e) => {
        const passo = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
        if (passo) { e.preventDefault(); escolher(chaves[(chaves.indexOf(tipo) + passo + chaves.length) % chaves.length], true); }
      } }, el("span", { html: icon(iconeDoTipo(k), 24), "aria-hidden": "true" }), el("span", {}, nomeDoTipo(k)))));
    tituloDados.textContent = t("Dados: {tipo}", { tipo: nomeDoTipo(tipo) });
    caixaDados.replaceChildren(...camposDoTipo(tipo, dados));
    caixaRede.hidden = SEM_REDE.includes(tipo);
    linhaRack.hidden = linhaVaga.hidden = FORA_DO_RACK.includes(tipo);
    linhaEnergia.hidden = tipo === "rack";
    linhaAltura.hidden = FORA_DO_RACK.includes(tipo) && tipo !== "rack";
    linhaAltura.querySelector("label").textContent = tipo === "rack" ? t("Altura do rack (U)") : t("Altura (U)");
    altura.placeholder = tipo === "rack" ? String(ALTURA_RACK) : "1";
    desenharVagas();
  }

  // --- Onde fica ------------------------------------------------------------
  const rack = escolha("rack_id", [["", rk.racks.length ? t("Fora do rack") : t("Nenhum rack cadastrado")], ...rk.racks.map((r) => [r.id, [r.codigo, r.nome !== r.codigo ? r.nome : null, r.local].filter(Boolean).join(" · ")])], f.rack_id);
  const vaga = el("select", { name: "rack_u" });
  const altura = texto("altura_u", f.altura_u, { type: "number", min: "1", max: "60", inputmode: "numeric" });
  const energia = escolha("energia_id", [["", t("Direto na tomada")], ...rk.energia.filter((e) => e.id !== ativo?.id).map((e) => [e.id, e.nome === e.codigo ? e.codigo : `${e.codigo} · ${e.nome}`])], f.energia_id);
  let vagaPedida = f.rack_u || opcoes.posicao || "";
  function desenharVagas() {
    const r = rk.racks.find((x) => String(x.id) === rack.value);
    const livres = r ? vagasDoRack(r, Math.max(1, Number(altura.value) || 1), ativo?.id) : [];
    vaga.replaceChildren(el("option", { value: "" }, !r ? "—" : livres.length ? t("Sem posição definida") : t("Não cabe neste rack")),
      ...livres.map((u) => el("option", { value: u }, lugarNoRack(u, Math.max(1, Number(altura.value) || 1)))));
    vaga.disabled = !r;
    vaga.value = livres.includes(Number(vagaPedida)) ? String(vagaPedida) : "";
  }
  vaga.addEventListener("change", () => { vagaPedida = vaga.value; });
  rack.addEventListener("change", desenharVagas);
  altura.addEventListener("input", desenharVagas);
  const linhaRack = campo(t("Rack"), rack), linhaVaga = campo(t("Posição livre"), vaga), linhaAltura = campo(t("Altura (U)"), altura), linhaEnergia = campo(t("Ligado na energia de"), energia);
  const caixaRede = cartao(t("Rede"), el("div", { class: "sm-campos" },
    campo(t("Endereço IP"), texto("ip", f.ip, { maxlength: 45, placeholder: "192.0.2.10", spellcheck: "false" })),
    campo("MAC", texto("mac", f.mac, { maxlength: 30, spellcheck: "false", placeholder: "02:00:5E:10:00:01" })),
    campo(t("Versão do sistema"), texto("firmware", f.firmware, { maxlength: 120 }))));

  const form = el("form", { class: "sm-form", novalidate: true },
    opcoes.qrPayload ? el("div", { class: "fn-faixa" }, el("span", { class: "fn-ic", html: icon("qr", 18) }),
      el("span", {}, el("b", {}, t("Etiqueta em branco: {codigo}", { codigo: opcoes.codigo })), " ",
        t("Ao salvar, esta etiqueta fica vinculada ao equipamento. Depois disso a leitura abre o ativo normalmente."))) : null,
    cartao(t("O que é"), tipos),
    el("div", { class: "sm-duo" },
      el("div", { class: "sm-col" },
        cartao(t("Identificação"), el("div", { class: "sm-campos" },
          campo(t("Nome"), texto("nome", f.nome, { maxlength: 120, placeholder: t("Ex.: Switch da expedição") })),
          campo(t("Marca"), texto("marca", a.marca, { maxlength: 120 })), campo(t("Modelo"), texto("modelo", a.modelo, { maxlength: 150 })),
          campo(t("Nº de série *"), texto("numero_serie", a.numero_serie, { maxlength: 120 })),
          campo(t("Patrimônio"), texto("patrimonio", a.patrimonio, { maxlength: 60 })),
          campo(t("Situação"), escolha("status", ["em_uso", "estoque", "reservado", "manutencao", "descartado", ...(a.status === "emprestado" ? ["emprestado"] : [])]
            .map((v) => [v, STATUS_LABEL[v]]), a.status || "em_uso")))),
        el("section", { class: "card dv-cartao" }, tituloDados, caixaDados),
        caixaRede,
        cartao(t("Compra e garantia"), el("div", { class: "sm-campos" },
          campo(t("Data da compra"), texto("data_aquisicao", a.data_aquisicao, { type: "date" })),
          campo(t("Garantia até"), texto("data_garantia", a.data_garantia, { type: "date" })),
          campo(t("Valor (R$)"), texto("valor", a.valor, { type: "number", step: "0.01", min: "0" })),
          campo(t("Aquisição"), escolha("forma_aquisicao", [["", t("— Não informado —")], ["comprado", t("Comprado")], ["locado", t("Locado")]], a.forma_aquisicao)),
          campo(t("Fornecedor"), lista("fornecedor_id", lookups.fornecedores, a.fornecedor_id)),
          campo(t("Nota fiscal"), texto("nota_fiscal", a.nota_fiscal, { maxlength: 60 })))),
        cartao(t("Suporte"), el("div", { class: "sm-campos" }, campo(t("Empresa"), texto("suporte_empresa", f.suporte_empresa, { maxlength: 120 })),
          campo(t("Telefone"), texto("suporte_telefone", f.suporte_telefone, { type: "tel", maxlength: 40 })),
          campo(t("Contrato"), texto("suporte_contrato", f.suporte_contrato, { maxlength: 60 })),
          campo(t("Suporte até"), texto("suporte_ate", f.suporte_ate, { type: "date" }))))),
      el("div", { class: "sm-col" },
        cartao(t("Onde fica"), campo(t("Localização"), lista("localizacao_id", lookups.localizacoes, a.localizacao_id)),
          linhaAltura, linhaRack, linhaVaga, linhaEnergia),
        cartao(t("Mais informações"),
          campo(t("Departamento"), lista("departamento_id", lookups.departamentos, a.departamento_id)),
          campo(t("Categoria"), lista("categoria_id", lookups.categorias, a.categoria_id)),
          campo(t("Peso (kg)"), texto("peso_kg", f.peso_kg, { type: "number", min: "0", step: "0.1" })),
          campo(t("Consumo (W)"), texto("consumo_w", f.consumo_w, { type: "number", min: "0" })),
          campo(t("Foto do ativo (Banco de Fotos)"), escolha("foto_id", [["", t("Sem foto")], ...fotos.map((x) => [x.id, x.nome])], a.foto_id)),
          campo(t("Observações"), el("textarea", { name: "observacoes", rows: "3" }, a.observacoes || "")),
          el("p", { class: "muted sm-dica" }, t("Não anote senhas nas observações."))))));
  const blocoExtras = camposExtras(form, extras, a.campos_extras, "infra");
  if (blocoExtras) form.querySelectorAll(".sm-col")[1].append(el("section", { class: "card dv-cartao sm-extras" }, blocoExtras));
  desenharTipo();

  /** Salva e devolve o equipamento; `null` quando falta algum campo. */
  async function salvar() {
    const d = Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, v.trim()]));
    if (!d.numero_serie) {
      toast(t("Informe o número de série — é ele que identifica o ativo"));
      form.querySelector("[name=numero_serie]").focus();
      return null;
    }
    const numero = (v) => (v ? Number(v) : null), ou = (v) => v || null;
    const noRack = !FORA_DO_RACK.includes(tipo) && d.rack_id;
    const corpo = {
      dominio: "infra", tipo_item: "ativo", numero_serie: d.numero_serie, patrimonio: ou(d.patrimonio), marca: ou(d.marca), modelo: ou(d.modelo), status: d.status,
      categoria_id: numero(d.categoria_id), departamento_id: numero(d.departamento_id), localizacao_id: numero(d.localizacao_id), fornecedor_id: numero(d.fornecedor_id),
      foto_id: numero(d.foto_id), data_aquisicao: ou(d.data_aquisicao), data_garantia: ou(d.data_garantia), valor: d.valor ? Number(d.valor) : null,
      forma_aquisicao: ou(d.forma_aquisicao), nota_fiscal: ou(d.nota_fiscal), observacoes: ou(d.observacoes),
      infra: { tipo, nome: ou(d.nome), ip: SEM_REDE.includes(tipo) ? null : ou(d.ip), mac: SEM_REDE.includes(tipo) ? null : ou(d.mac), firmware: ou(d.firmware),
        rack_id: noRack ? Number(d.rack_id) : null, rack_u: noRack ? numero(d.rack_u) : null, altura_u: numero(d.altura_u),
        energia_id: tipo === "rack" ? null : numero(d.energia_id), peso_kg: numero(d.peso_kg), consumo_w: numero(d.consumo_w),
        suporte_empresa: ou(d.suporte_empresa), suporte_telefone: ou(d.suporte_telefone), suporte_contrato: ou(d.suporte_contrato), suporte_ate: ou(d.suporte_ate),
        dados: Object.fromEntries(CAMPOS[tipo].map(([nome]) => [nome, d[`d_${nome}`]]).filter(([, v]) => v)) },
    };
    if (opcoes.qrPayload) corpo.qr_payload = opcoes.qrPayload;
    if (extras.length) {
      corpo.campos_extras = lerCamposExtras(form, extras);
      if (corpo.campos_extras === null) return null;
    }
    try {
      const salvo = await api.request(ativo ? "PUT" : "POST", ativo ? `/ativos/${ativo.id}` : "/ativos", { body: corpo });
      toast(novo ? t("Equipamento cadastrado") : t("Equipamento atualizado"));
      return salvo;
    } catch (e) { mostrarErro(e, ativo ? t("salvar as alterações do ativo") : t("cadastrar o ativo")); return null; }
  }
  return { form, salvar };
}

/** Da lista e da ficha abre a página; da leitura e da conferência, uma janela. */
export async function abrirCadastroInfra(ativo, opcoes = {}) {
  if (!opcoes.semAtualizar) {
    location.hash = ativo ? `#/ativos?editar=${ativo.id}` : "#/ativos?cadastro=1";
    return;
  }
  const { form, salvar } = await montarFormulario(ativo, opcoes);
  form.addEventListener("submit", (e) => e.preventDefault());
  dialog({ title: t("Novo equipamento"), body: form, wide: true, fixa: true, actions: [
    { label: t("Cancelar"), variant: "text" },
    { label: t("Salvar"), variant: "filled", onClick: async (close) => {
      const salvo = await salvar();
      if (salvo) { close(); opcoes.onSaved?.(salvo); }
    } }] });
}

export async function renderCadastroInfra(root, id) {
  const titulo = id ? t("Editar equipamento") : t("Novo equipamento");
  ctx.setTitle(titulo);
  ctx.setFab(null);
  root.replaceChildren(skeleton(6));
  const pedido = new URLSearchParams(location.hash.split("?")[1] || "");
  let ativo = null, form, salvar;
  try {
    if (id) ativo = await api.get(`/ativos/${id}`);
    ({ form, salvar } = await montarFormulario(ativo, { tipo: TIPO_INFRA[pedido.get("tipo")] ? pedido.get("tipo") : null, rack: pedido.get("rack"), posicao: pedido.get("u") }));
  } catch (e) {
    if (root.isConnected) root.replaceChildren(topo(t("Infraestrutura"), []), emptyState("server", t("Não foi possível carregar"), tServidor(e.message)));
    return;
  }
  if (!root.isConnected) return;
  const cancelar = () => el("a", { class: "btn text", href: id ? `#/ativos?id=${id}` : "#/ativos" }, t("Cancelar"));
  const botoes = [0, 1].map(() => el("button", { type: "button", class: "btn filled", html: icon("check", 18) + " " + t("Salvar"), onclick: () => form.requestSubmit() }));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (botoes[0].disabled) return;
    botoes.forEach((b) => { b.disabled = true; });
    const salvo = await salvar();
    botoes.forEach((b) => { b.disabled = false; });
    if (salvo) location.hash = `#/ativos?id=${salvo.id}`;
  });
  form.append(el("button", { type: "submit", hidden: true }));
  root.replaceChildren(topo(titulo, trilha("#/ativos", t("Equipamentos"), id ? ativo.patrimonio || ativo.numero_serie : t("Novo")), cancelar(), botoes[0]),
    form, el("div", { class: "sm-rodape" }, cancelar(), botoes[1]));
}

// ---------------------------------------------------------------------------
// Ficha
// ---------------------------------------------------------------------------
const PRAZO = { bateria: t("Troca das baterias"), licenca: t("Licença"), suporte: t("Suporte") };
export const nomeDoPrazo = (qual) => PRAZO[qual];
export function quandoVence(dias) {
  if (dias < 0) return plural(-dias, "venceu há {n} dia", "venceu há {n} dias");
  return dias === 0 ? t("vence hoje") : plural(dias, "vence em {n} dia", "vence em {n} dias");
}
const linkDe = (a, resto = "") => el("a", { class: "fa-link", href: `#/ativos?id=${a.id}` }, a.nome === a.codigo ? a.codigo : `${a.codigo} · ${a.nome}`, resto);

/** Os três números do alto da ficha. */
export function resumoDaFicha(ativo, lig) {
  const f = ativo.infra || {};
  const portas = lig?.portas.filter((p) => p.numero) || [];
  return [
    SEM_REDE.includes(f.tipo) ? [t("Tipo"), nomeDoTipo(f.tipo)] : ["IP", f.ip, t("Não informado")],
    f.tipo === "rack" ? [t("Altura"), `${f.altura_u || ALTURA_RACK} U`] : FORA_DO_RACK.includes(f.tipo) ? [t("Tipo"), nomeDoTipo(f.tipo)]
      : [t("Rack"), lig?.rack ? [lig.rack.codigo, lugarNoRack(f.rack_u, f.altura_u || 1)].filter(Boolean).join(" · ") : null, t("Fora do rack")],
    portas.length ? [t("Portas em uso"), t("{n} de {total}", { n: portas.filter((p) => p.situacao === "em_uso").length, total: portas.length })]
      : [t("Suporte até"), f.suporte_ate ? diaMesAno(f.suporte_ate) : null, t("Não informado")],
  ];
}

export function cartoesLateraisInfra(ativo, lig) {
  const f = ativo.infra || {};
  const suporte = f.suporte_empresa || f.suporte_telefone || f.suporte_contrato || f.suporte_ate;
  const vivos = lig?.prazos || [];
  return [
    vivos.length ? el("section", { class: `card if-prazos${vivos.some((p) => p.dias < 0) ? " erro" : ""}` }, ...vivos.map((p) => el("div", {}, el("span", { html: icon("alerta", 18) }),
      el("span", {}, el("b", {}, `${PRAZO[p.qual]}: `), quandoVence(p.dias), el("small", {}, diaMesAno(p.ate)))))) : null,
    suporte ? el("section", { class: "card" }, el("div", { class: "fa-linha" }, el("h2", {}, t("Suporte")), f.suporte_ate ? el("span", { class: "muted" }, t("até {data}", { data: diaMesAno(f.suporte_ate) })) : null),
      el("p", { class: "muted if-suporte" }, ...[f.suporte_empresa, f.suporte_contrato ? t("Contrato {numero}", { numero: f.suporte_contrato }) : null].filter(Boolean).map((x) => el("span", {}, x)),
        f.suporte_telefone ? el("a", { class: "fa-link", href: `tel:${f.suporte_telefone.replace(/[^\d+]/g, "")}` }, f.suporte_telefone) : null)) : null,
  ];
}

function valorDoCampo(formato, v) {
  if (v == null || v === "") return null;
  return formato === "sn" ? (v ? t("Sim") : t("Não")) : formato === "imp" ? IMPORTANCIA[v] : formato === "d" ? diaMesAno(v) : String(v);
}

export function painelDados(painel, ativo, lig) {
  const f = ativo.infra || { tipo: "outro" };
  const tile = (rotulo, valor) => (valor ? el("div", { class: "fa-tile" }, el("span", {}, rotulo), el("b", { title: typeof valor === "string" ? valor : null }, valor)) : null);
  const tiles = [tile(t("Tipo"), nomeDoTipo(f.tipo)), tile("IP", f.ip), tile("MAC", f.mac), tile(t("Versão do sistema"), f.firmware),
    ...(CAMPOS[f.tipo] || []).map(([nome, rotulo, formato]) => tile(rotulo, valorDoCampo(formato, f.dados?.[nome]))),
    tile(t("Altura (U)"), f.altura_u ? String(f.altura_u) : null), tile(t("Peso (kg)"), f.peso_kg ? String(f.peso_kg) : null), tile(t("Consumo (W)"), f.consumo_w ? String(f.consumo_w) : null)].filter(Boolean);
  const onde = [lig?.rack ? el("li", {}, el("small", {}, t("Rack")), linkDe(lig.rack), f.rack_u ? ` · ${lugarNoRack(f.rack_u, f.altura_u || 1)}` : "") : null,
    lig?.energia ? el("li", {}, el("small", {}, t("Energia")), linkDe(lig.energia)) : null,
    ...(lig?.conectado_em || []).map((c) => el("li", {}, el("small", {}, t("Rede")), linkDe(c.equipamento), ` · ${t("porta {n}", { n: c.porta })}`))].filter(Boolean);
  painel.replaceChildren(
    el("section", { class: "card" }, el("h2", { class: "if-h2" }, t("Dados do equipamento")), el("div", { class: "fa-tiles" }, ...tiles),
      tiles.length < 3 && state.podeEditar("ativos") ? el("p", { class: "muted sm-dica" }, t("Quanto mais completo, mais rápido alguém resolve quando ele parar."), " ",
        el("a", { class: "fa-link", href: `#/ativos?editar=${ativo.id}` }, t("Completar"))) : null),
    ...(onde.length ? [el("section", { class: "card" }, el("h2", { class: "if-h2" }, t("Ligações")), el("ul", { class: "if-ligacoes" }, ...onde))] : []),
    ...(lig?.alimenta.length ? [el("section", { class: "card" }, el("h2", { class: "if-h2" }, t("Se ele parar, param junto")),
      el("div", { class: "if-juntos" }, ...lig.alimenta.map((a) => el("a", { href: `#/ativos?id=${a.id}` }, el("span", { html: icon(iconeDoTipo(a.tipo), 16) }), a.codigo, el("small", {}, a.nome === a.codigo ? "" : a.nome)))))] : []),
    ...(f.tipo === "rack" ? [el("section", { class: "card" }, el("a", { class: "btn outline", href: `#/racks?id=${ativo.id}`, html: icon("modulos", 18) + " " + t("Ver o desenho do rack") }))] : []));
}

// ---------------------------------------------------------------------------
// Portas
// ---------------------------------------------------------------------------
const DE_REDE = ["switch", "roteador", "firewall", "access_point", "patch_panel"];
const estadoDaPorta = (p) => (p.situacao === "em_uso" && p.ligado_em && DE_REDE.includes(p.ligado_em.tipo) ? "rede" : p.situacao);
const NOME_ESTADO = { em_uso: t("Em uso"), rede: t("Ligação de rede"), livre: t("Livre"), desativada: t("Desativada") };
const oQueHa = (p) => (p.ligado_em ? `${p.ligado_em.codigo}${p.ligado_em.nome !== p.ligado_em.codigo ? ` · ${p.ligado_em.nome}` : ""}`
  : p.oculto ? t("Equipamento de outro inventário") : p.texto || null);
const fmtMbps = (n) => (!n ? null : n >= 1000 ? t("{n} Gbps", { n: n / 1000 }) : t("{n} Mbps", { n }));

export function painelPortas(painel, ativo, lig, aoMudar) {
  const podeEditar = state.podeEditar("ativos") && ativo.status !== "descartado";
  let portas = lig?.portas || [];
  let marcada = null;
  const numeradas = () => portas.filter((p) => p.numero);
  if (!numeradas().length) {
    painel.replaceChildren(el("section", { class: "card" }, emptyState("switchRede", t("Quantas portas ele tem?"), t("Informe o número de portas na ficha e elas aparecem aqui, prontas para preencher.")),
      podeEditar ? el("div", { class: "if-centro" }, el("a", { class: "btn filled", href: `#/ativos?editar=${ativo.id}` }, t("Informar as portas"))) : null));
    return;
  }
  const quadro = el("div", { class: "if-portas" });
  const detalhe = el("section", { class: "card if-porta-detalhe", "aria-live": "polite" });
  const chegadas = el("div");

  function desenhar() {
    const todas = numeradas();
    // Blocos de 12, ímpares em cima, como na frente de um switch.
    const blocos = [];
    for (let i = 0; i < todas.length; i += 12) blocos.push(todas.slice(i, i + 12));
    quadro.replaceChildren(...blocos.map((bloco) => el("div", { class: "if-bloco" }, ...bloco.map((p) => {
      const estado = estadoDaPorta(p);
      const dito = [t("Porta {n}", { n: p.numero }), NOME_ESTADO[estado], oQueHa(p)].filter(Boolean).join(" · ");
      return el("button", { type: "button", class: `if-porta ${estado}${p === marcada ? " sel" : ""}`, title: dito, "aria-label": dito, "aria-pressed": String(p === marcada),
        onclick: () => { marcada = p; desenhar(); quadro.querySelector(".sel")?.focus({ preventScroll: true }); } }, el("i"), el("span", {}, String(p.numero)));
    }))));
    desenharDetalhe();
    const chegam = portas.filter((p) => p.situacao === "chega");
    chegadas.replaceChildren(...(chegam.length ? [el("section", { class: "card" }, el("h2", { class: "if-h2" }, t("Cabos que chegam aqui")),
      el("ul", { class: "if-ligacoes" }, ...chegam.map((p) => el("li", {}, el("small", {}, t("De")), linkDe(p.ligado_em), ` · ${t("porta {n}", { n: p.porta })}`))))] : []));
  }
  function desenharDetalhe() {
    if (!marcada) {
      detalhe.replaceChildren(el("p", { class: "muted if-dica" }, el("span", { html: icon("cursor", 18) }), podeEditar ? t("Clique em uma porta para ver ou dizer o que está ligado nela.") : t("Clique em uma porta para ver o que está ligado nela.")));
      return;
    }
    const p = marcada;
    const par = (rotulo, valor) => (valor ? [el("dt", {}, rotulo), el("dd", {}, valor)] : []);
    detalhe.replaceChildren(...[
      el("div", { class: "fa-linha" }, el("h2", {}, t("Porta {n}", { n: p.numero })), el("span", { class: `if-estado ${estadoDaPorta(p)}` }, el("i"), NOME_ESTADO[estadoDaPorta(p)]),
        podeEditar ? el("button", { type: "button", class: "btn outline small", html: icon("edit", 16) + " " + t("Editar"), onclick: () => editarPorta(ativo, p, (novas) => {
          portas = novas;
          marcada = portas.find((x) => x.numero === p.numero);
          desenhar();
          aoMudar(novas);
        }) }) : null),
      el("dl", { class: "fa-dados" },
        ...par(t("Ligada em"), p.ligado_em && ["infra", "ti", "impressora", "smartphone"].includes(p.ligado_em.dominio) ? linkDe(p.ligado_em) : oQueHa(p)),
        ...par(t("Ponto na parede"), p.ponto), ...par("VLAN", p.vlan ? String(p.vlan) : null), ...par(t("Velocidade"), fmtMbps(p.velocidade)),
        ...par(t("Nome no equipamento"), p.nome), ...par(t("Observação"), p.observacao)),
      p.situacao === "livre" && !p.ponto ? el("p", { class: "muted sm-dica" }, t("Nada ligado nesta porta.")) : null,
      p.lida_em ? el("p", { class: "muted sm-dica" }, t("Lida automaticamente em {data}.", { data: fmtDate(p.lida_em, true) }), p.manual ? ` ${t("O que a equipe preencheu tem prioridade.")}` : "") : null].filter(Boolean));
  }
  const legenda = el("div", { class: "if-legenda" }, ...["em_uso", "rede", "livre", "desativada"].map((k) => el("span", { class: k }, el("i"), NOME_ESTADO[k])));
  painel.replaceChildren(el("section", { class: "card" }, el("div", { class: "fa-linha" }, el("h2", {}, t("Portas")),
    el("button", { type: "button", class: "btn text small", html: icon("download", 16) + " " + t("Baixar planilha"), onclick: () => baixarPortas(ativo, numeradas()) })), quadro, legenda), detalhe, chegadas);
  desenhar();
}

function baixarPortas(ativo, portas) {
  // Texto que começa com = + - @ viraria fórmula no Excel.
  const celula = (v) => `"${String(v ?? "").replace(/^[=+\-@]/, "'$&").replace(/"/g, '""')}"`;
  const linhas = [[t("Porta"), t("Situação"), t("Ligada em"), t("Ponto na parede"), "VLAN", t("Velocidade"), t("Observação")],
    ...portas.map((p) => [p.numero, NOME_ESTADO[estadoDaPorta(p)], oQueHa(p), p.ponto, p.vlan, fmtMbps(p.velocidade), p.observacao])];
  const a = el("a", { href: URL.createObjectURL(new Blob(["\ufeff" + linhas.map((l) => l.map(celula).join(";")).join("\r\n")], { type: "text/csv" })), download: `portas-${ativo.patrimonio || ativo.id}.csv` });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

function editarPorta(ativo, p, aoSalvar) {
  let escolhido = p.manual ? p.ligado_em : null, espera = 0, pedido = 0;
  const busca = el("input", { type: "search", autocomplete: "off", placeholder: t("Patrimônio, nome ou IP") });
  const achados = el("div", { class: "ln-achadas", role: "listbox", "aria-label": t("Equipamentos encontrados"), hidden: true });
  const posto = el("div", { class: "ln-posta" });
  const livre = texto("ligado_em_texto", p.manual ? p.texto : "", { maxlength: 120, placeholder: t("Ex.: telefone da recepção") });
  const linhaLivre = campo(t("Ou escreva o que é"), livre);
  function desenhar() {
    posto.replaceChildren(...(escolhido ? [el("div", { class: "ln-cartao" }, el("span", { class: "ativos-miniatura", html: icon(escolhido.tipo ? iconeDoTipo(escolhido.tipo) : escolhido.dominio === "impressora" ? "printerMonitor" : "ativos", 20) }),
      el("div", {}, el("b", {}, escolhido.codigo), el("small", { class: "muted" }, escolhido.nome)),
      el("button", { type: "button", class: "btn text small", onclick: () => { escolhido = null; desenhar(); busca.focus(); } }, t("Tirar")))] : []));
    linhaLivre.hidden = busca.hidden = Boolean(escolhido);
  }
  busca.addEventListener("input", () => {
    clearTimeout(espera);
    const termo = busca.value.trim();
    const este = ++pedido;
    if (termo.length < 2) { achados.hidden = true; return; }
    espera = setTimeout(async () => {
      const lista = (await api.get("/infraestrutura/equipamentos", { busca: termo }).catch(() => [])).filter((x) => x.id !== ativo.id);
      if (este !== pedido) return;
      achados.hidden = false;
      achados.replaceChildren(...(lista.length ? lista.map((x) => el("button", { type: "button", role: "option", class: "ln-achada if-achada", onclick: () => {
        escolhido = x;
        busca.value = "";
        achados.hidden = true;
        desenhar();
      } }, el("span", {}, el("b", {}, x.codigo), el("small", {}, x.nome)))) : [el("p", { class: "muted if-nada" }, t("Nenhum equipamento com esse texto."))]));
    }, 250);
  });
  const desativada = el("input", { type: "checkbox", name: "desativada", checked: p.desativada || null });
  const form = el("form", { class: "nc-form", novalidate: true },
    el("div", { class: "field" }, el("label", { for: "if-busca" }, t("Equipamento ligado")), posto, busca, achados), linhaLivre,
    el("div", { class: "if-dois" }, campo(t("Ponto na parede"), texto("ponto", p.ponto, { maxlength: 60, placeholder: "ADM-13" })),
      campo("VLAN", texto("vlan", p.vlan_manual, { type: "number", min: "1", max: "4094" }))),
    campo(t("Observação"), texto("observacao", p.observacao, { maxlength: 200 })),
    el("label", { class: "nc-marca" }, desativada, t("Porta desativada")));
  busca.id = "if-busca";
  desenhar();
  const salvar = async (close) => {
    const d = Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, v.trim() || null]));
    try {
      const novas = await api.put(`/infraestrutura/${ativo.id}/portas/${p.numero}`, { ligado_em_id: escolhido?.id || null, ligado_em_texto: escolhido ? null : d.ligado_em_texto,
        ponto: d.ponto, vlan: d.vlan ? Number(d.vlan) : null, observacao: d.observacao, desativada: desativada.checked });
      close();
      toast(t("Porta {n} salva", { n: p.numero }));
      aoSalvar(novas);
    } catch (e) { mostrarErro(e, t("salvar a porta")); }
  };
  const modal = dialog({ title: t("Porta {n}", { n: p.numero }), body: form, fixa: true, actions: [{ label: t("Cancelar"), variant: "text" }, { label: t("Salvar"), variant: "filled", onClick: salvar }] });
  form.addEventListener("submit", (e) => { e.preventDefault(); salvar(modal.close); });
}

// ---------------------------------------------------------------------------
// Trazer de Computadores
// ---------------------------------------------------------------------------
/** O Nexus sugere o que reconhece pelo nome; o resto a pessoa procura. */
export function botaoTrazerInfra(aoConcluir) {
  if (!state.podeEditar("ativos") || !state.podeInventario("ti")) return null;
  const botao = el("button", { type: "button", class: "btn outline", "aria-haspopup": "dialog", onclick: async () => {
    botao.disabled = true;
    try { trazer(await api.get("/infraestrutura/em-computadores"), aoConcluir); } catch (e) { mostrarErro(e, t("procurar em Computadores")); } finally { botao.disabled = false; }
  } }, t("Trazer de Computadores"));
  return botao;
}

function trazer(achados, aoConcluir) {
  const escolhidos = new Set(achados.map((a) => a.id));
  const confirmar = el("button", { type: "button", class: "btn filled" });
  const cancelar = el("button", { type: "button", class: "btn text" }, t("Cancelar"));
  const contar = () => {
    confirmar.disabled = !escolhidos.size;
    confirmar.textContent = plural(escolhidos.size, "Trazer {n} equipamento", "Trazer {n} equipamentos");
  };
  const tipos = {};
  const descricao = (a) => el("span", {}, el("b", {}, [a.codigo, a.nome || a.aparelho].filter(Boolean).join(" · ")), el("small", {}, a.nome ? a.aparelho || "" : ""));
  const marca = (a) => el("input", { type: "checkbox", checked: true, "aria-label": a.codigo, onchange: (e) => { if (e.target.checked) escolhidos.add(a.id); else escolhidos.delete(a.id); contar(); } });
  const lista = el("div", { class: "sm-achados" }, ...achados.map((a) => el("label", { class: "sm-achado" }, marca(a), descricao(a), el("span", { class: "ac-et" }, nomeDoTipo(a.tipo)))));
  const naLista = new Set(escolhidos);
  const juntar = (a, linha) => {
    tipos[a.id] = a.tipo || "outro";
    escolhidos.add(a.id);
    naLista.add(a.id);
    const tipo = escolha("tipo", Object.keys(TIPO_INFRA).map((k) => [k, nomeDoTipo(k)]), tipos[a.id]);
    tipo.setAttribute("aria-label", t("Tipo de {codigo}", { codigo: a.codigo }));
    tipo.addEventListener("change", () => { tipos[a.id] = tipo.value; });
    lista.prepend(el("div", { class: "sm-achado" }, marca(a), descricao(a), tipo));
    lista.scrollTop = 0;
    linha.remove();
    contar();
    tipo.focus();
  };
  const resultado = el("div", { "aria-live": "polite" });
  const busca = el("input", { type: "search", autocomplete: "off", placeholder: t("Patrimônio, série, modelo ou nome") });
  let espera, pedido = 0;
  busca.addEventListener("input", () => {
    clearTimeout(espera);
    const texto = busca.value.trim(), este = ++pedido;
    if (texto.length < 2) { resultado.replaceChildren(); return; }
    espera = setTimeout(async () => {
      let vieram;
      try { vieram = await api.get(`/infraestrutura/em-computadores?busca=${encodeURIComponent(texto)}`); } catch (e) { mostrarErro(e, t("procurar em Computadores")); return; }
      if (este !== pedido) return;
      const novos = vieram.filter((a) => !naLista.has(a.id));
      resultado.replaceChildren(...(novos.length ? novos.map((a) => {
        const linha = el("div", { class: "sm-achado" }, descricao(a), el("button", { type: "button", class: "btn outline small", onclick: () => juntar(a, linha) }, t("Adicionar")));
        return linha;
      }) : [el("p", { class: "muted" }, t("Nada encontrado, ou já está na lista acima."))]));
    }, 300);
  });
  const modal = dialog({ title: t("Trazer de Computadores"), actions: [{ elemento: cancelar }, { elemento: confirmar }], body: el("div", {},
    el("p", { class: "muted" }, achados.length ? plural(achados.length, "O Nexus achou {n} equipamento de infraestrutura em Computadores.", "O Nexus achou {n} equipamentos de infraestrutura em Computadores.")
      : t("O Nexus não reconheceu nenhum equipamento de infraestrutura pelo nome. Procure abaixo e escolha o tipo."), " ", t("Histórico, manutenções e anexos vêm juntos.")),
    lista, campo(t("Falta algum? Procure em Computadores"), busca), resultado,
    el("p", { class: "muted" }, t("O patrimônio e a etiqueta não mudam. Servidor com o Agente instalado continua em Computadores."))) });
  cancelar.onclick = modal.close;
  confirmar.onclick = async () => {
    confirmar.disabled = true;
    try {
      const { quantidade } = await api.request("POST", "/infraestrutura/trazer", { body: { ids: [...escolhidos], tipos: Object.fromEntries(Object.entries(tipos).filter(([id]) => escolhidos.has(Number(id)))) }, enfileirar: false });
      modal.close();
      toast(plural(quantidade, "{n} equipamento veio de Computadores", "{n} equipamentos vieram de Computadores"));
      aoConcluir();
    } catch (e) { mostrarErro(e, t("trazer os equipamentos")); contar(); }
  };
  contar();
}
