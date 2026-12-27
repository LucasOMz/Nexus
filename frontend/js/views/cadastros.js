/**
 * Cadastros — as listas que o resto do sistema usa.
 *
 * Menu à esquerda (organização, ativos, compras), a lista escolhida com o
 * uso de cada cadastro (ativos, pessoas, valor) e, embaixo, o que precisa de
 * atenção e as últimas alterações. Usuários e permissões ficam na
 * Administração.
 *
 * @module views/cadastros
 */
import { api } from "../api.js";
import { ROTULO_INVENTARIO, state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, confirmSheet, emptyState, skeleton, fmtMoney, mostrarErro } from "../ui.js";
import { loadLookups } from "../lookups.js";
import { LOCALE, LOCALE_NUMEROS, plural, t, tServidor } from "../idioma.js";

let secaoAtiva = "departamentos";
let busca = "";
let plantasFiltro = new Set();
// Vindo de "Precisa de atenção": a lista abre só com o que falta arrumar.
let pendencia = null;
const PENDENCIAS = {
  sem_andar: { secao: "localizacoes", rotulo: t("Só salas sem andar"), filtro: (x) => !x.andar },
  sem_gestor: { secao: "departamentos", rotulo: t("Só sem gestor"), filtro: (x) => !x.gestor_id && !x.arquivado },
};
let raiz = null;

const numero = new Intl.NumberFormat(LOCALE_NUMEROS);
const dinheiro = (v) => fmtMoney(v || 0).replace(/,00$/, "");
const iniciais = (nome) => (nome || "?").trim().split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0].toUpperCase()).join("");
const COLUNAS_NUMERO = [t("Pessoas"), t("Ativos"), t("Valor em ativos"), t("Contratos"), t("Preenchidos")];
const ROTULO_TIPO = { texto: t("Texto"), numero: t("Número"), data: t("Data"), lista: t("Lista"), sim_nao: t("Sim/não") };

function haQuanto(iso) {
  if (!iso) return "";
  const min = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));
  if (min < 1) return t("agora");
  if (min < 60) return t("há {min} min", { min });
  const h = Math.round(min / 60);
  if (h < 24) return t("há {h} h", { h });
  const d = new Date(iso);
  const ontem = new Date(); ontem.setDate(ontem.getDate() - 1);
  if (d.toDateString() === ontem.toDateString()) return t("ontem");
  return d.toLocaleDateString(LOCALE, { day: "2-digit", month: "2-digit" });
}

function quandoCurto(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (d.toDateString() === new Date().toDateString()) return t("hoje");
  return haQuanto(iso);
}

// ---------------------------------------------------------------------------
// Formulários
// ---------------------------------------------------------------------------
function campoTexto(nome, rotulo, valor, extra = {}) {
  const input = el("input", { name: nome, value: valor ?? "", ...extra });
  return el("div", { class: `field${extra.span ? " span-2" : ""}` }, el("label", {}, rotulo), input,
    extra.dica ? el("span", { class: "hint" }, extra.dica) : null);
}

function campoSelect(nome, rotulo, valor, opcoes, dica) {
  const sel = el("select", { name: nome }, ...opcoes.map(([v, r]) => el("option", { value: v, selected: String(v) === String(valor ?? "") || null }, r)));
  return el("div", { class: "field" }, el("label", {}, rotulo), sel, dica ? el("span", { class: "hint" }, dica) : null);
}

async function formulario({ titulo, campos, salvar }) {
  const form = el("form", { class: "form-grid", onsubmit: (e) => e.preventDefault() }, ...campos);
  dialog({ title: titulo, body: form, wide: true, actions: [
    { label: t("Cancelar"), variant: "text" },
    { label: t("Salvar"), variant: "filled", onClick: async (close) => {
      const dados = {};
      for (const [k, v] of new FormData(form).entries()) dados[k] = typeof v === "string" ? v.trim() : v;
      for (const cb of form.querySelectorAll("input[type=checkbox]")) dados[cb.name] = cb.checked;
      try { await salvar(dados); close(); toast(t("Cadastro salvo")); recarregar(); }
      catch (e) { mostrarErro(e, t("salvar o cadastro")); }
    } },
  ] });
}

const nulo = (v) => (v === "" || v === undefined ? null : v);

async function formDepartamento(d = {}, centros = []) {
  const usuarios = await api.get("/usuarios").catch(() => []);
  const lista = el("datalist", { id: "cad-centros" }, ...centros.map((c) => el("option", { value: c })));
  formulario({
    titulo: d.id ? t("Editar departamento") : t("Novo departamento"),
    campos: [
      campoTexto("nome", t("Nome do departamento"), d.nome, { required: true, maxlength: 120 }),
      campoTexto("sigla", t("Sigla"), d.sigla, { placeholder: t("Ex.: TI"), maxlength: 20 }),
      campoSelect("gestor_id", t("Gestor"), d.gestor_id, [["", "— " + t("Sem gestor —")],
        ...usuarios.filter((u) => u.ativo !== false).map((u) => [u.id, u.nome])], t("Recebe os avisos dos ativos do departamento.")),
      campoTexto("centro_custo", t("Centro de custo"), d.centro_custo, { list: "cad-centros", maxlength: 30, placeholder: t("Ex.: 4100"), dica: t("O código usado pelo financeiro.") }),
      lista,
    ],
    salvar: async (x) => {
      const corpo = { nome: x.nome, sigla: nulo(x.sigla), gestor_id: x.gestor_id ? Number(x.gestor_id) : null, centro_custo: nulo(x.centro_custo) };
      return d.id ? api.put(`/departamentos/${d.id}`, corpo) : api.post("/departamentos", corpo);
    },
  });
}

function formLocalizacao(l = {}, andares = []) {
  formulario({
    titulo: l.id ? t("Editar sala") : t("Nova sala"),
    campos: [
      campoTexto("nome", t("Nome da sala ou local"), l.nome, { required: true, maxlength: 120 }),
      campoTexto("andar", t("Andar"), l.andar, { list: "cad-andares", maxlength: 40, placeholder: t("Ex.: 3º andar"), dica: t("Sem andar, a sala não aparece no Mapa 3D.") }),
      el("datalist", { id: "cad-andares" }, ...andares.map((a) => el("option", { value: a }))),
      el("div", { class: "field span-2" }, el("label", {}, t("Descrição")), el("textarea", { name: "descricao" }, l.descricao || "")),
    ],
    salvar: (x) => {
      const corpo = { nome: x.nome, andar: nulo(x.andar), descricao: nulo(x.descricao) };
      return l.id ? api.put(`/localizacoes/${l.id}`, corpo) : api.post("/localizacoes", corpo);
    },
  });
}

function formCategoria(c = {}) {
  formulario({
    titulo: c.id ? t("Editar categoria") : t("Nova categoria"),
    campos: [
      campoTexto("nome", t("Nome da categoria"), c.nome, { required: true, maxlength: 120 }),
      campoSelect("dominio", t("Inventário"), c.dominio, [["", t("Todos")], ...Object.entries(ROTULO_INVENTARIO)]),
      el("div", { class: "field span-2" }, el("label", {}, t("Descrição")), el("textarea", { name: "descricao" }, c.descricao || "")),
    ],
    salvar: (x) => {
      const corpo = { nome: x.nome, dominio: nulo(x.dominio), descricao: nulo(x.descricao) };
      return c.id ? api.put(`/categorias/${c.id}`, corpo) : api.post("/categorias", corpo);
    },
  });
}

function formFornecedor(f = {}) {
  formulario({
    titulo: f.id ? t("Editar fornecedor") : t("Novo fornecedor"),
    campos: [
      campoTexto("nome", t("Razão social / nome"), f.nome, { required: true, maxlength: 160 }),
      campoTexto("cnpj", "CNPJ", f.cnpj, { placeholder: "00.000.000/0000-00", maxlength: 18 }),
      campoTexto("contato", t("Pessoa de contato"), f.contato, { maxlength: 120 }),
      campoTexto("telefone", t("Telefone"), f.telefone, { maxlength: 30 }),
      campoTexto("email", "E-mail", f.email, { type: "email", span: true }),
    ],
    salvar: (x) => {
      const corpo = { nome: x.nome, cnpj: nulo(x.cnpj), contato: nulo(x.contato), telefone: nulo(x.telefone), email: nulo(x.email) };
      return f.id ? api.put(`/fornecedores/${f.id}`, corpo) : api.post("/fornecedores", corpo);
    },
  });
}

async function formCampoExtra(c = {}) {
  const categorias = (await loadLookups().catch(() => ({})))?.categorias || [];
  const opcoes = el("div", { class: "field span-2", hidden: c.tipo !== "lista" },
    el("label", {}, t("Opções da lista")), el("textarea", { name: "opcoes", placeholder: t("Uma opção por linha") }, (c.opcoes || []).join("\n")));
  const tipo = campoSelect("tipo", t("Tipo"), c.tipo || "texto", Object.entries(ROTULO_TIPO));
  tipo.querySelector("select").addEventListener("change", (e) => { opcoes.hidden = e.target.value !== "lista"; });
  formulario({
    titulo: c.id ? t("Editar campo extra") : t("Novo campo extra"),
    campos: [
      campoTexto("nome", t("Nome do campo"), c.nome, { required: true, maxlength: 80, placeholder: t("Ex.: Ramal, Lacre, Número do chamado") }),
      tipo,
      opcoes,
      campoSelect("dominio", t("Inventário"), c.dominio, [["", t("Todos")], ...Object.entries(ROTULO_INVENTARIO)]),
      campoSelect("categoria_id", t("Categoria"), c.categoria_id, [["", t("Todas as categorias")], ...categorias.map((x) => [x.id, x.nome])],
        t("Só aparece na ficha dos ativos desta categoria.")),
      campoTexto("ordem", t("Ordem na ficha"), c.ordem ?? 0, { type: "number", min: 0, max: 999 }),
      el("label", { class: "field cad-check" }, el("input", { type: "checkbox", name: "obrigatorio", checked: c.obrigatorio || null }),
        t("Obrigatório no cadastro do ativo")),
    ],
    salvar: (x) => {
      const corpo = { nome: x.nome, tipo: x.tipo, dominio: nulo(x.dominio), categoria_id: x.categoria_id ? Number(x.categoria_id) : null,
        obrigatorio: Boolean(x.obrigatorio), ordem: Number(x.ordem) || 0,
        opcoes: x.tipo === "lista" ? String(x.opcoes || "").split("\n").map((o) => o.trim()).filter(Boolean) : null };
      return c.id ? api.put(`/campos-extras/${c.id}`, corpo) : api.post("/campos-extras", corpo);
    },
  });
}

async function formCentroCusto(c = {}) {
  const deps = (await api.get("/cadastros/painel/departamentos").catch(() => ({ linhas: [] }))).linhas.filter((d) => !d.arquivado);
  const marcados = new Set(c.departamentos || []);
  const caixas = deps.map((d) => el("label", { class: "cad-check" },
    el("input", { type: "checkbox", value: d.id, checked: marcados.has(d.nome) || null }),
    d.nome, d.centro_custo && d.centro_custo !== c.codigo ? el("span", { class: "muted" }, " · " + t("hoje em {centro_custo}", { centro_custo: d.centro_custo })) : null));
  const codigo = el("input", { value: c.codigo || "", maxlength: 30, required: true, placeholder: t("Ex.: 4100") });
  dialog({ title: c.codigo ? t("Centro de custo {codigo}", { codigo: c.codigo }) : t("Novo centro de custo"), wide: true,
    body: el("div", {},
      el("div", { class: "field" }, el("label", {}, t("Código")), codigo),
      el("p", { class: "muted", style: "margin:4px 0 8px" }, t("Os departamentos que lançam neste centro:")),
      el("div", { class: "cad-opcoes" }, ...caixas)),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Salvar"), variant: "filled", onClick: async (close) => {
        const novo = codigo.value.trim();
        if (!novo) { mostrarErro(new Error(t("Informe o código do centro de custo."))); return; }
        try {
          for (const [i, d] of deps.entries()) {
            const marcado = caixas[i].querySelector("input").checked;
            const era = d.centro_custo === c.codigo && c.codigo;
            if (marcado && d.centro_custo !== novo) await api.put(`/departamentos/${d.id}`, { nome: d.nome, centro_custo: novo });
            else if (!marcado && era) await api.put(`/departamentos/${d.id}`, { nome: d.nome, centro_custo: null });
          }
          close(); toast(t("Centro de custo salvo")); recarregar();
        } catch (e) { mostrarErro(e, t("salvar o centro de custo")); }
      } },
    ] });
}

function formPadronizar(m, todas) {
  const marcas = [...new Set(todas.map((x) => x.marca).filter(Boolean))].sort();
  const modelos = [...new Set(todas.map((x) => x.modelo).filter(Boolean))].sort();
  const sugestao = m.parecidos?.[0];
  formulario({
    titulo: t("Padronizar {nome}", { nome: [m.marca, m.modelo].filter(Boolean).join(" ") }),
    campos: [
      el("p", { class: "muted span-2", style: "margin:0" },
        t("{ativos} Use para juntar grafias diferentes do mesmo equipamento.", { ativos: plural(m.ativos, "{n} ativo com esta grafia passa a usar a marca e o modelo abaixo.", "{n} ativos com esta grafia passam a usar a marca e o modelo abaixo.") })),
      campoTexto("para_marca", t("Marca"), m.marca, { list: "cad-marcas", maxlength: 120 }),
      campoTexto("para_modelo", t("Modelo"), m.modelo, { list: "cad-modelos", maxlength: 160 }),
      el("datalist", { id: "cad-marcas" }, ...marcas.map((v) => el("option", { value: v }))),
      el("datalist", { id: "cad-modelos" }, ...modelos.map((v) => el("option", { value: v }))),
      sugestao ? el("p", { class: "hint span-2", style: "margin:0" }, t("Grafia parecida já usada: {sugestao}", { sugestao })) : null,
    ],
    salvar: (x) => api.post("/cadastros/marcas/padronizar", { de_marca: m.marca, de_modelo: m.modelo,
      para_marca: nulo(x.para_marca), para_modelo: nulo(x.para_modelo) }),
  });
}

// ---------------------------------------------------------------------------
// Importar planilha (CSV com cabeçalho)
// ---------------------------------------------------------------------------
const IMPORTAVEIS = {
  departamentos: { rota: "/departamentos", colunas: ["nome", "sigla", "centro_custo"] },
  localizacoes: { rota: "/localizacoes", colunas: ["nome", "andar", "descricao"] },
  categorias: { rota: "/categorias", colunas: ["nome", "dominio", "descricao"] },
  fornecedores: { rota: "/fornecedores", colunas: ["nome", "cnpj", "contato", "telefone", "email"] },
};

function lerCsv(texto) {
  const sep = (texto.split("\n")[0].match(/;/g) || []).length >= (texto.split("\n")[0].match(/,/g) || []).length ? ";" : ",";
  const linhas = [];
  let campo = "", linha = [], aspas = false;
  for (let i = 0; i < texto.length; i++) {
    const ch = texto[i];
    if (aspas) {
      if (ch === '"' && texto[i + 1] === '"') { campo += '"'; i++; } else if (ch === '"') aspas = false; else campo += ch;
    } else if (ch === '"') aspas = true;
    else if (ch === sep) { linha.push(campo); campo = ""; }
    else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && texto[i + 1] === "\n") i++;
      linha.push(campo); campo = "";
      if (linha.some((c) => c.trim())) linhas.push(linha);
      linha = [];
    } else campo += ch;
  }
  linha.push(campo);
  if (linha.some((c) => c.trim())) linhas.push(linha);
  return linhas;
}

const sem = (s) => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").trim().toLowerCase();

function importarPlanilha(secao, existentes) {
  const cfg = IMPORTAVEIS[secao];
  const arquivo = el("input", { type: "file", accept: ".csv,text/csv" });
  const previa = el("div", { class: "cad-previa muted" }, t("Colunas aceitas: {colunas}. A primeira linha é o cabeçalho; \"nome\" é obrigatório.", { colunas: cfg.colunas.join(", ") }));
  let novos = [];
  const nomes = new Set(existentes.map((x) => sem(x.nome)));
  arquivo.addEventListener("change", async () => {
    const f = arquivo.files[0];
    if (!f) return;
    const linhas = lerCsv((await f.text()).replace(/^﻿/, ""));
    const cab = (linhas.shift() || []).map(sem);
    const iNome = cab.indexOf("nome");
    if (iNome < 0) { previa.textContent = t("A planilha precisa de uma coluna \"nome\"."); novos = []; return; }
    const vistos = new Set();
    novos = [];
    let repetidos = 0;
    for (const l of linhas) {
      const item = {};
      cfg.colunas.forEach((c) => { const i = cab.indexOf(c); if (i >= 0 && String(l[i] || "").trim()) item[c] = String(l[i]).trim(); });
      if (!item.nome) continue;
      if (nomes.has(sem(item.nome)) || vistos.has(sem(item.nome))) { repetidos++; continue; }
      if (item.dominio) item.dominio = { ti: "ti", computador: "ti", computadores: "ti", impressora: "impressora", impressoras: "impressora",
        smartphone: "smartphone", smartphones: "smartphone", celular: "smartphone", celulares: "smartphone",
        infra: "infra", infraestrutura: "infra", rede: "infra" }[sem(item.dominio)] || null;
      vistos.add(sem(item.nome));
      novos.push(item);
    }
    previa.textContent = plural(novos.length, "{n} novo para cadastrar", "{n} novos para cadastrar") + (repetidos ? " · " + plural(repetidos, "{n} já existe e fica de fora", "{n} já existem e ficam de fora") : "") + ".";
  });
  dialog({ title: t("Importar planilha"), body: el("div", {}, el("div", { class: "field" }, el("label", {}, t("Arquivo CSV")), arquivo), previa), actions: [
    { label: t("Cancelar"), variant: "text" },
    { label: t("Importar"), variant: "filled", onClick: async (close) => {
      if (!novos.length) { mostrarErro(new Error(t("Nada novo para importar nesta planilha."))); return; }
      let ok = 0;
      const falhas = [];
      for (const item of novos) {
        try { await api.post(cfg.rota, item); ok++; } catch (e) { falhas.push(`${item.nome}: ${e.message}`); }
      }
      close();
      toast(plural(ok, "{n} cadastrado", "{n} cadastrados") + (falhas.length ? " · " + t("{n} com erro", { n: falhas.length }) : ""));
      if (falhas.length) mostrarErro(new Error(falhas.slice(0, 5).join("\n")));
      recarregar();
    } },
  ] });
}

// ---------------------------------------------------------------------------
// As listas
// ---------------------------------------------------------------------------
const podeEscrever = () => state.podeEditar("cadastros");

function menuAcoes(itens) {
  const botao = el("button", { type: "button", class: "iconbtn cad-mais", title: t("Mais ações"), "aria-label": t("Mais ações"), html: icon("dotsV", 18) });
  botao.addEventListener("click", (e) => {
    e.stopPropagation();
    document.querySelector(".cad-menu")?.remove();
    const r = botao.getBoundingClientRect();
    const menu = el("div", { class: "cad-menu", role: "menu", style: `top:${r.bottom + window.scrollY + 4}px;left:${Math.max(8, r.right - 200)}px` },
      ...itens.filter(Boolean).map(([rotulo, ic, acao, perigo]) => el("button", { type: "button", role: "menuitem", class: perigo ? "perigo" : "",
        onclick: () => { menu.remove(); acao(); }, html: icon(ic, 16) + ` ${rotulo}` })));
    document.body.append(menu);
    setTimeout(() => document.addEventListener("click", () => menu.remove(), { once: true }));
  });
  return botao;
}

function acoesLinha(editar, mais) {
  if (!podeEscrever()) return el("td");
  return el("td", { class: "cad-acoes" },
    editar ? el("button", { type: "button", class: "iconbtn", title: t("Editar"), "aria-label": t("Editar"), onclick: editar, html: icon("edit", 17) }) : null,
    mais?.length ? menuAcoes(mais) : null);
}

async function excluir(rota, nome, singular) {
  if (!(await confirmSheet(t("Excluir {tipo}", { tipo: singular }), t("Excluir \"{nome}\"? Esta ação não pode ser desfeita pela tela.", { nome }), { confirmLabel: t("Excluir") }))) return;
  try { await api.del(rota); toast(t("Excluído")); recarregar(); } catch (e) { mostrarErro(e); }
}

function abrirAtivos(filtro) {
  for (const [k, v] of Object.entries(filtro)) sessionStorage.setItem(k, v);
  ctx.abrirModulo("ativos");
}

const SECOES = {
  departamentos: {
    grupo: t("Organização"), rotulo: t("Departamentos"), icone: "building", novo: t("Novo departamento"),
    busca: t("Buscar departamento"), aviso: t("Um departamento com ativos não pode ser excluído, só arquivado"),
    colunas: [t("Departamento"), t("Gestor"), t("Pessoas"), t("Ativos"), t("Valor em ativos"), ""],
    criar: (d) => formDepartamento({}, centrosDe(d)),
    linha: (x, d) => el("tr", { class: x.arquivado ? "arquivado" : "" },
      el("td", {}, el("b", {}, x.nome), x.sigla && x.sigla !== x.nome ? el("small", { class: "cad-sub" }, x.sigla) : null,
        x.arquivado ? el("span", { class: "cad-selo" }, t("arquivado")) : null, x.planta && !state.plantaAtiva ? el("span", { class: "cad-planta" }, x.planta) : null),
      el("td", {}, x.gestor ? el("span", { class: "cad-pessoa" }, el("span", { class: "cad-avatar" }, iniciais(x.gestor)), x.gestor) : el("span", { class: "muted" }, "—")),
      el("td", { class: "num" }, numero.format(x.pessoas)),
      el("td", { class: "num" }, numero.format(x.ativos)),
      el("td", { class: "num" }, dinheiro(x.valor)),
      acoesLinha(() => formDepartamento(x, centrosDe(d)), [
        x.ativos ? [t("Ver os ativos"), "ativos", () => abrirAtivos({ filtro_departamento: String(x.id) })] : null,
        x.arquivado ? [t("Reativar"), "refresh", () => arquivar(x, false)] : [t("Arquivar"), "arquivo", () => arquivar(x, true)],
        !x.ativos ? [t("Excluir"), "trash", () => excluir(`/departamentos/${x.id}`, x.nome, t("departamento")), true] : null,
      ])),
    rodape: (d) => plural(d.linhas.length - d.arquivados, "{n} departamento", "{n} departamentos") + (d.arquivados ? " · " + plural(d.arquivados, "{n} arquivado", "{n} arquivados") : ""),
  },
  localizacoes: {
    grupo: t("Organização"), rotulo: t("Localizações"), icone: "mapPin", novo: t("Nova sala"),
    busca: t("Buscar sala ou local"), aviso: t("Cada departamento já vira uma sala no Mapa 3D"),
    colunas: [t("Sala"), t("Andar"), t("Departamento"), t("Ativos"), ""],
    criar: (d) => formLocalizacao({}, andaresDe(d)),
    linha: (x, d) => el("tr", {},
      el("td", {}, el("b", {}, x.nome), x.descricao ? el("small", { class: "cad-sub" }, x.descricao) : null,
        x.planta && !state.plantaAtiva ? el("span", { class: "cad-planta" }, x.planta) : null),
      el("td", {}, x.andar || el("span", { class: "cad-falta" }, t("sem andar"))),
      el("td", {}, x.departamento || el("span", { class: "muted" }, t("avulsa"))),
      el("td", { class: "num" }, numero.format(x.ativos)),
      acoesLinha(() => formLocalizacao(x, andaresDe(d)), [
        x.ativos ? [t("Ver os ativos"), "ativos", () => abrirAtivos({ filtro_localizacao: String(x.id) })] : null,
        x.departamento ? null : [t("Excluir"), "trash", () => excluir(`/localizacoes/${x.id}`, x.nome, t("sala")), true],
      ])),
    rodape: (d) => plural(d.linhas.length, "{n} sala · {valor} sem andar", "{n} salas · {valor} sem andar", { valor: d.linhas.filter((x) => !x.andar).length }),
  },
  plantas: {
    grupo: t("Organização"), rotulo: t("Plantas"), icone: "plantas", novo: null,
    busca: t("Buscar planta"), aviso: t("Plantas e acessos são cadastrados na Administração"),
    colunas: [t("Planta"), t("Sigla"), t("Ativos"), t("Valor em ativos"), ""],
    linha: (x) => el("tr", { class: x.ativa ? "" : "arquivado" },
      el("td", {}, el("b", {}, x.nome), x.ativa ? null : el("span", { class: "cad-selo" }, t("inativa"))),
      el("td", {}, x.sigla),
      el("td", { class: "num" }, numero.format(x.ativos)),
      el("td", { class: "num" }, dinheiro(x.valor)),
      state.isAdmin ? el("td", { class: "cad-acoes" }, el("button", { type: "button", class: "iconbtn", title: t("Abrir na Administração"),
        onclick: () => { location.hash = "#/admin?aba=plantas"; }, html: icon("abrir", 17) })) : el("td")),
    rodape: (d) => plural(d.linhas.length, "{n} planta", "{n} plantas"),
  },
  categorias: {
    grupo: t("Ativos"), rotulo: t("Categorias"), icone: "grade", novo: t("Nova categoria"),
    busca: t("Buscar categoria"), aviso: t("A categoria agrupa os ativos nos relatórios e no estoque"),
    colunas: [t("Categoria"), t("Inventário"), t("Ativos"), t("Valor em ativos"), ""],
    criar: () => formCategoria(),
    linha: (x) => el("tr", {},
      el("td", {}, el("b", {}, x.nome), x.descricao ? el("small", { class: "cad-sub" }, x.descricao) : null),
      el("td", {}, ROTULO_INVENTARIO[x.dominio] || t("Os dois")),
      el("td", { class: "num" }, numero.format(x.ativos)),
      el("td", { class: "num" }, dinheiro(x.valor)),
      acoesLinha(() => formCategoria(x), [
        x.ativos ? [t("Ver os ativos"), "ativos", () => abrirAtivos({ filtro_categoria: String(x.id) })] : null,
        [t("Excluir"), "trash", () => excluir(`/categorias/${x.id}`, x.nome, t("categoria")), true],
      ])),
    rodape: (d) => plural(d.linhas.length, "{n} categoria", "{n} categorias"),
  },
  marcas: {
    grupo: t("Ativos"), rotulo: t("Marcas e modelos"), icone: "tag", novo: null,
    busca: t("Buscar marca ou modelo"), aviso: t("Vêm do cadastro de cada ativo; padronize as grafias diferentes"),
    colunas: [t("Marca"), t("Modelo"), t("Categoria"), t("Ativos"), t("Valor em ativos"), ""],
    linha: (x, d) => el("tr", {},
      el("td", {}, el("b", {}, x.marca || "—")),
      el("td", {}, x.modelo || el("span", { class: "muted" }, "—"),
        x.parecidos?.length ? el("span", { class: "cad-selo aviso", title: t("Também escrito como: {parecidos}", { parecidos: x.parecidos.join(", ") }) }, t("grafia parecida")) : null),
      el("td", {}, x.categoria || el("span", { class: "muted" }, "—")),
      el("td", { class: "num" }, numero.format(x.ativos)),
      el("td", { class: "num" }, dinheiro(x.valor)),
      podeEscrever() ? el("td", { class: "cad-acoes" }, el("button", { type: "button", class: "btn outline cad-btn",
        onclick: () => formPadronizar(x, d.linhas) }, t("Padronizar"))) : el("td")),
    rodape: (d) => plural(d.linhas.length, "{n} combinação de marca e modelo", "{n} combinações de marca e modelo") + " · " + t("{n} com grafia parecida", { n: d.linhas.filter((x) => x.parecidos?.length).length }),
  },
  campos_extras: {
    grupo: t("Ativos"), rotulo: t("Campos extras"), icone: "colunas", novo: t("Novo campo"),
    busca: t("Buscar campo"), aviso: t("Aparecem no formulário e na ficha do ativo"),
    colunas: [t("Campo"), t("Tipo"), t("Onde aparece"), t("Preenchidos"), ""],
    criar: () => formCampoExtra(),
    linha: (x) => el("tr", {},
      el("td", {}, el("b", {}, x.nome), x.obrigatorio ? el("span", { class: "cad-selo" }, t("obrigatório")) : null),
      el("td", {}, ROTULO_TIPO[x.tipo] || x.tipo, x.tipo === "lista" && x.opcoes?.length ? el("small", { class: "cad-sub" }, x.opcoes.join(" · ")) : null),
      el("td", {}, [ROTULO_INVENTARIO[x.dominio] ? ROTULO_INVENTARIO[x.dominio] : t("Os dois inventários"), x.categoria].filter(Boolean).join(" · ")),
      el("td", { class: "num" }, numero.format(x.preenchidos)),
      acoesLinha(() => formCampoExtra(x), [[t("Excluir"), "trash", () => excluir(`/campos-extras/${x.id}`, x.nome, t("campo")), true]])),
    rodape: (d) => plural(d.linhas.length, "{n} campo", "{n} campos") + " · " + plural(d.linhas.filter((x) => x.obrigatorio).length, "{n} obrigatório", "{n} obrigatórios"),
  },
  fornecedores: {
    grupo: t("Compras"), rotulo: t("Fornecedores"), icone: "loja", novo: t("Novo fornecedor"),
    busca: t("Buscar fornecedor ou CNPJ"), aviso: t("Usados nos ativos, contratos e manutenções"),
    colunas: [t("Fornecedor"), t("Contato"), t("Ativos"), t("Contratos"), ""],
    criar: () => formFornecedor(),
    linha: (x) => el("tr", {},
      el("td", {}, el("b", {}, x.nome), el("small", { class: x.cnpj ? "cad-sub" : "cad-sub cad-falta" }, x.cnpj || t("sem CNPJ"))),
      el("td", {}, [x.contato, x.telefone, x.email].filter(Boolean).join(" · ") || el("span", { class: "muted" }, "—")),
      el("td", { class: "num" }, numero.format(x.ativos)),
      el("td", { class: "num" }, numero.format(x.contratos)),
      acoesLinha(() => formFornecedor(x), [[t("Excluir"), "trash", () => excluir(`/fornecedores/${x.id}`, x.nome, t("fornecedor")), true]])),
    rodape: (d) => plural(d.linhas.length, "{n} fornecedor", "{n} fornecedores"),
  },
  centros_custo: {
    grupo: t("Compras"), rotulo: t("Centros de custo"), icone: "wallet", novo: t("Novo centro de custo"),
    busca: t("Buscar centro de custo"), aviso: t("O código fica no departamento; o financeiro soma por ele"),
    colunas: [t("Centro de custo"), t("Departamentos"), t("Ativos"), t("Valor em ativos"), ""],
    criar: () => formCentroCusto(),
    linha: (x) => el("tr", {},
      el("td", {}, el("b", {}, x.codigo)),
      el("td", {}, x.departamentos.join(", ")),
      el("td", { class: "num" }, numero.format(x.ativos)),
      el("td", { class: "num" }, dinheiro(x.valor)),
      acoesLinha(() => formCentroCusto(x), null)),
    rodape: (d) => plural(d.linhas.length, "{n} centro de custo", "{n} centros de custo") + (d.departamentos_sem_centro ? " · " + plural(d.departamentos_sem_centro, "{n} departamento sem centro", "{n} departamentos sem centro") : ""),
  },
};

const centrosDe = () => [...new Set((cacheDeps?.linhas || []).map((x) => x.centro_custo).filter(Boolean))];
const andaresDe = (d) => [...new Set((d?.linhas || []).map((x) => x.andar).filter(Boolean))].sort();
let cacheDeps = null;

async function arquivar(x, arquivado) {
  if (arquivado && !(await confirmSheet(t("Arquivar departamento"),
    t("\"{nome}\" sai dos formulários e do Mapa 3D.", { nome: x.nome }) + (x.ativos ? " " + plural(x.ativos, "{n} ativo dele continua apontando para ele.", "{n} ativos dele continuam apontando para ele.") : ""), { confirmLabel: t("Arquivar"), danger: false }))) return;
  try { await api.post(`/departamentos/${x.id}/arquivar`, { arquivado }); toast(arquivado ? t("Departamento arquivado") : t("Departamento reativado")); recarregar(); }
  catch (e) { mostrarErro(e); }
}

// ---------------------------------------------------------------------------
// Painéis de baixo
// ---------------------------------------------------------------------------
function painelAtencao(painel) {
  const acoes = {
    sem_departamento: () => abrirAtivos({ filtro_departamento: "0" }),
    sem_andar: () => { pendencia = "sem_andar"; secaoAtiva = "localizacoes"; busca = ""; recarregar(false); },
    sem_gestor: () => { pendencia = "sem_gestor"; secaoAtiva = "departamentos"; busca = ""; recarregar(false); },
  };
  const icones = { sem_departamento: "user", sem_andar: "mapPin", sem_gestor: "building" };
  return el("section", { class: "card cad-painel" },
    el("h2", { class: "section-title" }, t("Precisa de atenção")),
    painel.atencao.length
      ? el("div", {}, ...painel.atencao.map((a) => el("div", { class: "cad-atencao" },
        el("span", { class: "cad-atencao-ic", html: icon(icones[a.tipo] || "alerta", 19) }),
        el("div", {}, el("b", {}, tServidor(a.titulo)), el("small", {}, tServidor(a.detalhe))),
        el("button", { type: "button", class: "btn outline cad-btn", onclick: acoes[a.tipo] }, tServidor(a.acao)))))
      : el("p", { class: "cad-ok" }, el("span", { html: icon("check", 18) }), t("Tudo em ordem nos cadastros.")));
}

function painelAlteracoes(painel) {
  return el("section", { class: "card cad-painel" },
    el("div", { class: "cad-painel-titulo" }, el("h2", { class: "section-title" }, t("Últimas alterações")),
      painel.pode_auditoria ? el("button", { type: "button", class: "btn text", onclick: () => { location.hash = "#/auditoria"; } }, t("Auditoria")) : null),
    painel.alteracoes.length
      ? el("ol", { class: "cad-linha-tempo" }, ...painel.alteracoes.map((a) => el("li", {},
        el("b", {}, tServidor(a.titulo)), el("small", {}, [quandoCurto(a.quando), a.quem, tServidor(a.detalhe)].filter(Boolean).join(" · ")))))
      : el("p", { class: "muted" }, t("Nenhuma alteração registrada ainda.")));
}

// ---------------------------------------------------------------------------
// Tela
// ---------------------------------------------------------------------------
async function recarregar(mudou = true) {
  if (mudou) {
    // Os formulários de ativo usam estas listas: o cache delas fica velho.
    cacheDeps = null;
    loadLookups(true).catch(() => {});
  }
  if (raiz?.isConnected) await renderCadastros(raiz);
}

export async function renderCadastros(root) {
  raiz = root;
  ctx.setTitle(t("Cadastros"));
  ctx.setFab(null);
  const cfg = SECOES[secaoAtiva];
  if (pendencia && PENDENCIAS[pendencia].secao !== secaoAtiva) pendencia = null;

  const acoesTopo = el("div", { class: "cad-topo-acoes" });
  root.replaceChildren(
    el("div", { class: "cad-topo" },
      el("div", {}, el("h1", { class: "page-title" }, t("Cadastros")),
        el("p", { class: "page-sub" }, t("As listas que o resto do sistema usa · usuários e permissões ficam na Administração"))),
      acoesTopo),
    el("div", {}, skeleton(4)),
  );

  let painel, dados;
  try {
    [painel, dados] = await Promise.all([api.get("/cadastros/painel"), api.get(`/cadastros/painel/${secaoAtiva}`)]);
    if (secaoAtiva === "departamentos") cacheDeps = dados;
    else if (!cacheDeps) cacheDeps = await api.get("/cadastros/painel/departamentos").catch(() => null);
  } catch (e) {
    root.lastChild.replaceChildren(el("div", { class: "card" }, el("p", { class: "text-error" }, e.message)));
    mostrarErro(e);
    return;
  }
  if (root !== raiz || !root.isConnected) return;

  if (podeEscrever() && IMPORTAVEIS[secaoAtiva]) {
    acoesTopo.append(el("button", { type: "button", class: "btn outline", onclick: () => importarPlanilha(secaoAtiva, dados.linhas),
      html: icon("upload", 18) + " " + t("Importar planilha") }));
  }
  if (podeEscrever() && cfg.novo && cfg.criar) {
    acoesTopo.append(el("button", { type: "button", class: "btn filled", onclick: () => cfg.criar(dados), html: icon("add", 18) + ` ${cfg.novo}` }));
  }

  // --- menu da esquerda ----------------------------------------------------
  const grupos = [...new Set(Object.values(SECOES).map((s) => s.grupo))];
  const menu = el("nav", { class: "card cad-menu-lateral", "aria-label": t("Listas de cadastro") },
    ...grupos.flatMap((g) => [
      el("div", { class: "cad-grupo" }, g),
      ...Object.entries(SECOES).filter(([, s]) => s.grupo === g).map(([chave, s]) => el("button", {
        type: "button", class: chave === secaoAtiva ? "on" : "", "aria-current": chave === secaoAtiva ? "page" : null,
        onclick: () => { secaoAtiva = chave; busca = ""; pendencia = null; plantasFiltro = new Set(); recarregar(false); },
      }, el("span", { html: icon(s.icone, 18) }), el("span", { class: "cad-menu-rotulo" }, s.rotulo),
      el("em", {}, numero.format(painel.contagens[chave] ?? 0)))),
    ]));

  // --- a lista -------------------------------------------------------------
  const plantas = [...new Map(dados.linhas.filter((x) => x.planta).map((x) => [x.planta_id, x.planta])).entries()];
  const corpoTabela = el("tbody");
  const vazio = el("div");
  const desenhar = () => {
    const termo = sem(busca);
    const linhas = dados.linhas.filter((x) => (!termo || sem(Object.values(x).filter((v) => typeof v === "string").join(" ")).includes(termo))
      && (!plantasFiltro.size || plantasFiltro.has(x.planta_id))
      && (!pendencia || PENDENCIAS[pendencia].filtro(x)));
    corpoTabela.replaceChildren(...linhas.map((x) => cfg.linha(x, dados)));
    vazio.replaceChildren(linhas.length ? "" : emptyState(cfg.icone, busca || plantasFiltro.size ? t("Nada encontrado") : t("Nada cadastrado"),
      busca || plantasFiltro.size ? t("Tente outra busca ou limpe o filtro de planta.") : cfg.novo ? t("Use \"{novo}\" para cadastrar o primeiro.", { novo: cfg.novo }) : ""));
  };
  const campoBusca = el("input", { type: "search", placeholder: cfg.busca, value: busca, "aria-label": cfg.busca,
    oninput: (e) => { busca = e.target.value; desenhar(); } });
  const chipPlanta = plantas.length > 1 && !state.plantaAtiva ? (() => {
    const sel = el("select", { class: "cad-chip", "aria-label": t("Filtrar por planta"),
      onchange: (e) => { plantasFiltro = new Set(e.target.value ? [Number(e.target.value)] : []); desenhar(); } },
    el("option", { value: "" }, "+ " + t("Planta")), ...plantas.map(([id, sigla]) => el("option", { value: id, selected: plantasFiltro.has(id) || null }, sigla)));
    return sel;
  })() : null;

  const ad = painel.ad?.ativo && secaoAtiva === "departamentos" && painel.ad.sincronizado_em
    ? t("Sincronizado com o AD {sincronizado_em}", { sincronizado_em: haQuanto(painel.ad.sincronizado_em) }) : null;
  const tabela = el("div", { class: "card cad-tabela" },
    el("div", { class: "cad-rolagem" },
      el("table", {}, el("thead", {}, el("tr", {}, ...cfg.colunas.map((c, i) => el("th", { class: [2, 3, 4].includes(i) && COLUNAS_NUMERO.includes(c) ? "num" : "" }, c)))),
        corpoTabela)),
    vazio,
    el("div", { class: "cad-rodape" }, el("span", {}, cfg.rodape(dados)), ad ? el("span", {}, ad) : null));
  desenhar();

  root.lastChild.replaceChildren(el("div", { class: "cad-layout" },
    menu,
    el("div", { class: "cad-principal" },
      el("div", { class: "cad-barra" },
        el("label", { class: "cad-busca" }, el("span", { html: icon("search", 17) }), campoBusca),
        chipPlanta,
        pendencia ? el("button", { type: "button", class: "cad-chip on", title: t("Mostrar todos"),
          onclick: (e) => { pendencia = null; e.currentTarget.remove(); desenhar(); } },
        PENDENCIAS[pendencia].rotulo, el("span", { html: icon("close", 14) })) : null,
        el("span", { class: "cad-aviso" }, el("span", { html: icon("info", 15) }), cfg.aviso)),
      tabela,
      el("div", { class: "cad-paineis" }, painelAtencao(painel), painelAlteracoes(painel)))));
}
