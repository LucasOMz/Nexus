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
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, confirmSheet, emptyState, skeleton, fmtMoney, mostrarErro } from "../ui.js";
import { loadLookups } from "../lookups.js";
import { LOCALE, LOCALE_NUMEROS } from "../idioma.js";

let secaoAtiva = "departamentos";
let busca = "";
let plantasFiltro = new Set();
// Vindo de "Precisa de atenção": a lista abre só com o que falta arrumar.
let pendencia = null;
const PENDENCIAS = {
  sem_andar: { secao: "localizacoes", rotulo: "Só salas sem andar", filtro: (x) => !x.andar },
  sem_gestor: { secao: "departamentos", rotulo: "Só sem gestor", filtro: (x) => !x.gestor_id && !x.arquivado },
};
let raiz = null;

const numero = new Intl.NumberFormat(LOCALE_NUMEROS);
const dinheiro = (v) => fmtMoney(v || 0).replace(/,00$/, "");
const iniciais = (nome) => (nome || "?").trim().split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0].toUpperCase()).join("");
const ROTULO_INVENTARIO = { ti: "TI", impressora: "Impressoras" };
const ROTULO_TIPO = { texto: "Texto", numero: "Número", data: "Data", lista: "Lista", sim_nao: "Sim/não" };

function haQuanto(iso) {
  if (!iso) return "";
  const min = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));
  if (min < 1) return "agora";
  if (min < 60) return `há ${min} min`;
  const h = Math.round(min / 60);
  if (h < 24) return `há ${h} h`;
  const d = new Date(iso);
  const ontem = new Date(); ontem.setDate(ontem.getDate() - 1);
  if (d.toDateString() === ontem.toDateString()) return "ontem";
  return d.toLocaleDateString(LOCALE, { day: "2-digit", month: "2-digit" });
}

function quandoCurto(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (d.toDateString() === new Date().toDateString()) return "hoje";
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
    { label: "Cancelar", variant: "text" },
    { label: "Salvar", variant: "filled", onClick: async (close) => {
      const dados = {};
      for (const [k, v] of new FormData(form).entries()) dados[k] = typeof v === "string" ? v.trim() : v;
      for (const cb of form.querySelectorAll("input[type=checkbox]")) dados[cb.name] = cb.checked;
      try { await salvar(dados); close(); toast("Cadastro salvo"); recarregar(); }
      catch (e) { mostrarErro(e, "salvar o cadastro"); }
    } },
  ] });
}

const nulo = (v) => (v === "" || v === undefined ? null : v);

async function formDepartamento(d = {}, centros = []) {
  const usuarios = await api.get("/usuarios").catch(() => []);
  const lista = el("datalist", { id: "cad-centros" }, ...centros.map((c) => el("option", { value: c })));
  formulario({
    titulo: d.id ? "Editar departamento" : "Novo departamento",
    campos: [
      campoTexto("nome", "Nome do departamento", d.nome, { required: true, maxlength: 120 }),
      campoTexto("sigla", "Sigla", d.sigla, { placeholder: "Ex.: TI", maxlength: 20 }),
      campoSelect("gestor_id", "Gestor", d.gestor_id, [["", "— Sem gestor —"],
        ...usuarios.filter((u) => u.ativo !== false).map((u) => [u.id, u.nome])], "Recebe os avisos dos ativos do departamento."),
      campoTexto("centro_custo", "Centro de custo", d.centro_custo, { list: "cad-centros", maxlength: 30, placeholder: "Ex.: 4100", dica: "O código usado pelo financeiro." }),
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
    titulo: l.id ? "Editar sala" : "Nova sala",
    campos: [
      campoTexto("nome", "Nome da sala ou local", l.nome, { required: true, maxlength: 120 }),
      campoTexto("andar", "Andar", l.andar, { list: "cad-andares", maxlength: 40, placeholder: "Ex.: 3º andar", dica: "Sem andar, a sala não aparece no Mapa 3D." }),
      el("datalist", { id: "cad-andares" }, ...andares.map((a) => el("option", { value: a }))),
      el("div", { class: "field span-2" }, el("label", {}, "Descrição"), el("textarea", { name: "descricao" }, l.descricao || "")),
    ],
    salvar: (x) => {
      const corpo = { nome: x.nome, andar: nulo(x.andar), descricao: nulo(x.descricao) };
      return l.id ? api.put(`/localizacoes/${l.id}`, corpo) : api.post("/localizacoes", corpo);
    },
  });
}

function formCategoria(c = {}) {
  formulario({
    titulo: c.id ? "Editar categoria" : "Nova categoria",
    campos: [
      campoTexto("nome", "Nome da categoria", c.nome, { required: true, maxlength: 120 }),
      campoSelect("dominio", "Inventário", c.dominio, [["", "Os dois"], ["ti", "TI"], ["impressora", "Impressoras"]]),
      el("div", { class: "field span-2" }, el("label", {}, "Descrição"), el("textarea", { name: "descricao" }, c.descricao || "")),
    ],
    salvar: (x) => {
      const corpo = { nome: x.nome, dominio: nulo(x.dominio), descricao: nulo(x.descricao) };
      return c.id ? api.put(`/categorias/${c.id}`, corpo) : api.post("/categorias", corpo);
    },
  });
}

function formFornecedor(f = {}) {
  formulario({
    titulo: f.id ? "Editar fornecedor" : "Novo fornecedor",
    campos: [
      campoTexto("nome", "Razão social / nome", f.nome, { required: true, maxlength: 160 }),
      campoTexto("cnpj", "CNPJ", f.cnpj, { placeholder: "00.000.000/0000-00", maxlength: 18 }),
      campoTexto("contato", "Pessoa de contato", f.contato, { maxlength: 120 }),
      campoTexto("telefone", "Telefone", f.telefone, { maxlength: 30 }),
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
    el("label", {}, "Opções da lista"), el("textarea", { name: "opcoes", placeholder: "Uma opção por linha" }, (c.opcoes || []).join("\n")));
  const tipo = campoSelect("tipo", "Tipo", c.tipo || "texto", Object.entries(ROTULO_TIPO));
  tipo.querySelector("select").addEventListener("change", (e) => { opcoes.hidden = e.target.value !== "lista"; });
  formulario({
    titulo: c.id ? "Editar campo extra" : "Novo campo extra",
    campos: [
      campoTexto("nome", "Nome do campo", c.nome, { required: true, maxlength: 80, placeholder: "Ex.: Ramal, Lacre, Número do chamado" }),
      tipo,
      opcoes,
      campoSelect("dominio", "Inventário", c.dominio, [["", "Os dois"], ["ti", "TI"], ["impressora", "Impressoras"]]),
      campoSelect("categoria_id", "Categoria", c.categoria_id, [["", "Todas as categorias"], ...categorias.map((x) => [x.id, x.nome])],
        "Só aparece na ficha dos ativos desta categoria."),
      campoTexto("ordem", "Ordem na ficha", c.ordem ?? 0, { type: "number", min: 0, max: 999 }),
      el("label", { class: "field cad-check" }, el("input", { type: "checkbox", name: "obrigatorio", checked: c.obrigatorio || null }),
        "Obrigatório no cadastro do ativo"),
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
    d.nome, d.centro_custo && d.centro_custo !== c.codigo ? el("span", { class: "muted" }, ` · hoje em ${d.centro_custo}`) : null));
  const codigo = el("input", { value: c.codigo || "", maxlength: 30, required: true, placeholder: "Ex.: 4100" });
  dialog({ title: c.codigo ? `Centro de custo ${c.codigo}` : "Novo centro de custo", wide: true,
    body: el("div", {},
      el("div", { class: "field" }, el("label", {}, "Código"), codigo),
      el("p", { class: "muted", style: "margin:4px 0 8px" }, "Os departamentos que lançam neste centro:"),
      el("div", { class: "cad-opcoes" }, ...caixas)),
    actions: [
      { label: "Cancelar", variant: "text" },
      { label: "Salvar", variant: "filled", onClick: async (close) => {
        const novo = codigo.value.trim();
        if (!novo) { mostrarErro(new Error("Informe o código do centro de custo.")); return; }
        try {
          for (const [i, d] of deps.entries()) {
            const marcado = caixas[i].querySelector("input").checked;
            const era = d.centro_custo === c.codigo && c.codigo;
            if (marcado && d.centro_custo !== novo) await api.put(`/departamentos/${d.id}`, { nome: d.nome, centro_custo: novo });
            else if (!marcado && era) await api.put(`/departamentos/${d.id}`, { nome: d.nome, centro_custo: null });
          }
          close(); toast("Centro de custo salvo"); recarregar();
        } catch (e) { mostrarErro(e, "salvar o centro de custo"); }
      } },
    ] });
}

function formPadronizar(m, todas) {
  const marcas = [...new Set(todas.map((x) => x.marca).filter(Boolean))].sort();
  const modelos = [...new Set(todas.map((x) => x.modelo).filter(Boolean))].sort();
  const sugestao = m.parecidos?.[0];
  formulario({
    titulo: `Padronizar ${[m.marca, m.modelo].filter(Boolean).join(" ")}`,
    campos: [
      el("p", { class: "muted span-2", style: "margin:0" },
        `Os ${m.ativos} ativo(s) com esta grafia passam a usar a marca e o modelo abaixo. Use para juntar grafias diferentes do mesmo equipamento.`),
      campoTexto("para_marca", "Marca", m.marca, { list: "cad-marcas", maxlength: 120 }),
      campoTexto("para_modelo", "Modelo", m.modelo, { list: "cad-modelos", maxlength: 160 }),
      el("datalist", { id: "cad-marcas" }, ...marcas.map((v) => el("option", { value: v }))),
      el("datalist", { id: "cad-modelos" }, ...modelos.map((v) => el("option", { value: v }))),
      sugestao ? el("p", { class: "hint span-2", style: "margin:0" }, `Grafia parecida já usada: ${sugestao}`) : null,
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
  const previa = el("div", { class: "cad-previa muted" }, `Colunas aceitas: ${cfg.colunas.join(", ")}. A primeira linha é o cabeçalho; "nome" é obrigatório.`);
  let novos = [];
  const nomes = new Set(existentes.map((x) => sem(x.nome)));
  arquivo.addEventListener("change", async () => {
    const f = arquivo.files[0];
    if (!f) return;
    const linhas = lerCsv((await f.text()).replace(/^﻿/, ""));
    const cab = (linhas.shift() || []).map(sem);
    const iNome = cab.indexOf("nome");
    if (iNome < 0) { previa.textContent = 'A planilha precisa de uma coluna "nome".'; novos = []; return; }
    const vistos = new Set();
    novos = [];
    let repetidos = 0;
    for (const l of linhas) {
      const item = {};
      cfg.colunas.forEach((c) => { const i = cab.indexOf(c); if (i >= 0 && String(l[i] || "").trim()) item[c] = String(l[i]).trim(); });
      if (!item.nome) continue;
      if (nomes.has(sem(item.nome)) || vistos.has(sem(item.nome))) { repetidos++; continue; }
      if (item.dominio) item.dominio = { ti: "ti", impressora: "impressora", impressoras: "impressora" }[sem(item.dominio)] || null;
      vistos.add(sem(item.nome));
      novos.push(item);
    }
    previa.textContent = `${novos.length} novo(s) para cadastrar${repetidos ? ` · ${repetidos} já existe(m) e fica(m) de fora` : ""}.`;
  });
  dialog({ title: "Importar planilha", body: el("div", {}, el("div", { class: "field" }, el("label", {}, "Arquivo CSV"), arquivo), previa), actions: [
    { label: "Cancelar", variant: "text" },
    { label: "Importar", variant: "filled", onClick: async (close) => {
      if (!novos.length) { mostrarErro(new Error("Nada novo para importar nesta planilha.")); return; }
      let ok = 0;
      const falhas = [];
      for (const item of novos) {
        try { await api.post(cfg.rota, item); ok++; } catch (e) { falhas.push(`${item.nome}: ${e.message}`); }
      }
      close();
      toast(`${ok} cadastrado(s)${falhas.length ? ` · ${falhas.length} com erro` : ""}`);
      if (falhas.length) mostrarErro(new Error(falhas.slice(0, 5).join("\n")));
      recarregar();
    } },
  ] });
}

// ---------------------------------------------------------------------------
// As listas
// ---------------------------------------------------------------------------
const podeEscrever = () => state.canWrite;

function menuAcoes(itens) {
  const botao = el("button", { type: "button", class: "iconbtn cad-mais", title: "Mais ações", "aria-label": "Mais ações", html: icon("dotsV", 18) });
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
    editar ? el("button", { type: "button", class: "iconbtn", title: "Editar", "aria-label": "Editar", onclick: editar, html: icon("edit", 17) }) : null,
    mais?.length ? menuAcoes(mais) : null);
}

async function excluir(rota, nome, singular) {
  if (!(await confirmSheet(`Excluir ${singular}`, `Excluir "${nome}"? Esta ação não pode ser desfeita pela tela.`, { confirmLabel: "Excluir" }))) return;
  try { await api.del(rota); toast("Excluído"); recarregar(); } catch (e) { mostrarErro(e); }
}

function abrirAtivos(filtro) {
  for (const [k, v] of Object.entries(filtro)) sessionStorage.setItem(k, v);
  ctx.navigate("ativos");
}

const SECOES = {
  departamentos: {
    grupo: "Organização", rotulo: "Departamentos", icone: "building", singular: "departamento", novo: "Novo departamento",
    busca: "Buscar departamento", aviso: "Um departamento com ativos não pode ser excluído, só arquivado",
    colunas: ["Departamento", "Gestor", "Pessoas", "Ativos", "Valor em ativos", ""],
    criar: (d) => formDepartamento({}, centrosDe(d)),
    linha: (x, d) => el("tr", { class: x.arquivado ? "arquivado" : "" },
      el("td", {}, el("b", {}, x.nome), x.sigla && x.sigla !== x.nome ? el("small", { class: "cad-sub" }, x.sigla) : null,
        x.arquivado ? el("span", { class: "cad-selo" }, "arquivado") : null, x.planta && !state.plantaAtiva ? el("span", { class: "cad-planta" }, x.planta) : null),
      el("td", {}, x.gestor ? el("span", { class: "cad-pessoa" }, el("span", { class: "cad-avatar" }, iniciais(x.gestor)), x.gestor) : el("span", { class: "muted" }, "—")),
      el("td", { class: "num" }, numero.format(x.pessoas)),
      el("td", { class: "num" }, numero.format(x.ativos)),
      el("td", { class: "num" }, dinheiro(x.valor)),
      acoesLinha(() => formDepartamento(x, centrosDe(d)), [
        x.ativos ? ["Ver os ativos", "ativos", () => abrirAtivos({ filtro_departamento: String(x.id) })] : null,
        x.arquivado ? ["Reativar", "refresh", () => arquivar(x, false)] : ["Arquivar", "arquivo", () => arquivar(x, true)],
        !x.ativos ? ["Excluir", "trash", () => excluir(`/departamentos/${x.id}`, x.nome, "departamento"), true] : null,
      ])),
    rodape: (d) => `${d.linhas.length - d.arquivados} departamento${d.linhas.length - d.arquivados === 1 ? "" : "s"}${d.arquivados ? ` · ${d.arquivados} arquivado${d.arquivados > 1 ? "s" : ""}` : ""}`,
  },
  localizacoes: {
    grupo: "Organização", rotulo: "Localizações", icone: "mapPin", singular: "sala", novo: "Nova sala",
    busca: "Buscar sala ou local", aviso: "Cada departamento já vira uma sala no Mapa 3D",
    colunas: ["Sala", "Andar", "Departamento", "Ativos", ""],
    criar: (d) => formLocalizacao({}, andaresDe(d)),
    linha: (x, d) => el("tr", {},
      el("td", {}, el("b", {}, x.nome), x.descricao ? el("small", { class: "cad-sub" }, x.descricao) : null,
        x.planta && !state.plantaAtiva ? el("span", { class: "cad-planta" }, x.planta) : null),
      el("td", {}, x.andar || el("span", { class: "cad-falta" }, "sem andar")),
      el("td", {}, x.departamento || el("span", { class: "muted" }, "avulsa")),
      el("td", { class: "num" }, numero.format(x.ativos)),
      acoesLinha(() => formLocalizacao(x, andaresDe(d)), [
        x.ativos ? ["Ver os ativos", "ativos", () => abrirAtivos({ filtro_localizacao: String(x.id) })] : null,
        x.departamento ? null : ["Excluir", "trash", () => excluir(`/localizacoes/${x.id}`, x.nome, "sala"), true],
      ])),
    rodape: (d) => `${d.linhas.length} sala${d.linhas.length === 1 ? "" : "s"} · ${d.linhas.filter((x) => !x.andar).length} sem andar`,
  },
  plantas: {
    grupo: "Organização", rotulo: "Plantas", icone: "plantas", singular: "planta", novo: null,
    busca: "Buscar planta", aviso: "Plantas e acessos são cadastrados na Administração",
    colunas: ["Planta", "Sigla", "Ativos", "Valor em ativos", ""],
    linha: (x) => el("tr", { class: x.ativa ? "" : "arquivado" },
      el("td", {}, el("b", {}, x.nome), x.ativa ? null : el("span", { class: "cad-selo" }, "inativa")),
      el("td", {}, x.sigla),
      el("td", { class: "num" }, numero.format(x.ativos)),
      el("td", { class: "num" }, dinheiro(x.valor)),
      state.isAdmin ? el("td", { class: "cad-acoes" }, el("button", { type: "button", class: "iconbtn", title: "Abrir na Administração",
        onclick: () => { location.hash = "#/admin?aba=plantas"; }, html: icon("abrir", 17) })) : el("td")),
    rodape: (d) => `${d.linhas.length} planta${d.linhas.length === 1 ? "" : "s"}`,
  },
  categorias: {
    grupo: "Ativos", rotulo: "Categorias", icone: "grade", singular: "categoria", novo: "Nova categoria",
    busca: "Buscar categoria", aviso: "A categoria agrupa os ativos nos relatórios e no estoque",
    colunas: ["Categoria", "Inventário", "Ativos", "Valor em ativos", ""],
    criar: () => formCategoria(),
    linha: (x) => el("tr", {},
      el("td", {}, el("b", {}, x.nome), x.descricao ? el("small", { class: "cad-sub" }, x.descricao) : null),
      el("td", {}, ROTULO_INVENTARIO[x.dominio] || "Os dois"),
      el("td", { class: "num" }, numero.format(x.ativos)),
      el("td", { class: "num" }, dinheiro(x.valor)),
      acoesLinha(() => formCategoria(x), [
        x.ativos ? ["Ver os ativos", "ativos", () => abrirAtivos({ filtro_categoria: String(x.id) })] : null,
        ["Excluir", "trash", () => excluir(`/categorias/${x.id}`, x.nome, "categoria"), true],
      ])),
    rodape: (d) => `${d.linhas.length} categoria${d.linhas.length === 1 ? "" : "s"}`,
  },
  marcas: {
    grupo: "Ativos", rotulo: "Marcas e modelos", icone: "tag", singular: "modelo", novo: null,
    busca: "Buscar marca ou modelo", aviso: "Vêm do cadastro de cada ativo; padronize as grafias diferentes",
    colunas: ["Marca", "Modelo", "Categoria", "Ativos", "Valor em ativos", ""],
    linha: (x, d) => el("tr", {},
      el("td", {}, el("b", {}, x.marca || "—")),
      el("td", {}, x.modelo || el("span", { class: "muted" }, "—"),
        x.parecidos?.length ? el("span", { class: "cad-selo aviso", title: `Também escrito como: ${x.parecidos.join(", ")}` }, "grafia parecida") : null),
      el("td", {}, x.categoria || el("span", { class: "muted" }, "—")),
      el("td", { class: "num" }, numero.format(x.ativos)),
      el("td", { class: "num" }, dinheiro(x.valor)),
      podeEscrever() ? el("td", { class: "cad-acoes" }, el("button", { type: "button", class: "btn outline cad-btn",
        onclick: () => formPadronizar(x, d.linhas) }, "Padronizar")) : el("td")),
    rodape: (d) => `${d.linhas.length} combinaç${d.linhas.length === 1 ? "ão" : "ões"} de marca e modelo · ${d.linhas.filter((x) => x.parecidos?.length).length} com grafia parecida`,
  },
  campos_extras: {
    grupo: "Ativos", rotulo: "Campos extras", icone: "colunas", singular: "campo", novo: "Novo campo",
    busca: "Buscar campo", aviso: "Aparecem no formulário e na ficha do ativo",
    colunas: ["Campo", "Tipo", "Onde aparece", "Preenchidos", ""],
    criar: () => formCampoExtra(),
    linha: (x) => el("tr", {},
      el("td", {}, el("b", {}, x.nome), x.obrigatorio ? el("span", { class: "cad-selo" }, "obrigatório") : null),
      el("td", {}, ROTULO_TIPO[x.tipo] || x.tipo, x.tipo === "lista" && x.opcoes?.length ? el("small", { class: "cad-sub" }, x.opcoes.join(" · ")) : null),
      el("td", {}, [ROTULO_INVENTARIO[x.dominio] ? `Inventário de ${ROTULO_INVENTARIO[x.dominio]}` : "Os dois inventários", x.categoria].filter(Boolean).join(" · ")),
      el("td", { class: "num" }, numero.format(x.preenchidos)),
      acoesLinha(() => formCampoExtra(x), [["Excluir", "trash", () => excluir(`/campos-extras/${x.id}`, x.nome, "campo"), true]])),
    rodape: (d) => `${d.linhas.length} campo${d.linhas.length === 1 ? "" : "s"} · ${d.linhas.filter((x) => x.obrigatorio).length} obrigatório(s)`,
  },
  fornecedores: {
    grupo: "Compras", rotulo: "Fornecedores", icone: "loja", singular: "fornecedor", novo: "Novo fornecedor",
    busca: "Buscar fornecedor ou CNPJ", aviso: "Usados nos ativos, contratos e manutenções",
    colunas: ["Fornecedor", "Contato", "Ativos", "Contratos", ""],
    criar: () => formFornecedor(),
    linha: (x) => el("tr", {},
      el("td", {}, el("b", {}, x.nome), el("small", { class: x.cnpj ? "cad-sub" : "cad-sub cad-falta" }, x.cnpj || "sem CNPJ")),
      el("td", {}, [x.contato, x.telefone, x.email].filter(Boolean).join(" · ") || el("span", { class: "muted" }, "—")),
      el("td", { class: "num" }, numero.format(x.ativos)),
      el("td", { class: "num" }, numero.format(x.contratos)),
      acoesLinha(() => formFornecedor(x), [["Excluir", "trash", () => excluir(`/fornecedores/${x.id}`, x.nome, "fornecedor"), true]])),
    rodape: (d) => `${d.linhas.length} fornecedor${d.linhas.length === 1 ? "" : "es"}`,
  },
  centros_custo: {
    grupo: "Compras", rotulo: "Centros de custo", icone: "wallet", singular: "centro de custo", novo: "Novo centro de custo",
    busca: "Buscar centro de custo", aviso: "O código fica no departamento; o financeiro soma por ele",
    colunas: ["Centro de custo", "Departamentos", "Ativos", "Valor em ativos", ""],
    criar: () => formCentroCusto(),
    linha: (x) => el("tr", {},
      el("td", {}, el("b", {}, x.codigo)),
      el("td", {}, x.departamentos.join(", ")),
      el("td", { class: "num" }, numero.format(x.ativos)),
      el("td", { class: "num" }, dinheiro(x.valor)),
      acoesLinha(() => formCentroCusto(x), null)),
    rodape: (d) => `${d.linhas.length} centro${d.linhas.length === 1 ? "" : "s"} de custo${d.departamentos_sem_centro ? ` · ${d.departamentos_sem_centro} departamento(s) sem centro` : ""}`,
  },
};

const centrosDe = () => [...new Set((cacheDeps?.linhas || []).map((x) => x.centro_custo).filter(Boolean))];
const andaresDe = (d) => [...new Set((d?.linhas || []).map((x) => x.andar).filter(Boolean))].sort();
let cacheDeps = null;

async function arquivar(x, arquivado) {
  if (arquivado && !(await confirmSheet("Arquivar departamento",
    `"${x.nome}" sai dos formulários e do Mapa 3D. Os ${x.ativos} ativo(s) dele continuam apontando para ele.`, { confirmLabel: "Arquivar", danger: false }))) return;
  try { await api.post(`/departamentos/${x.id}/arquivar`, { arquivado }); toast(arquivado ? "Departamento arquivado" : "Departamento reativado"); recarregar(); }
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
    el("h2", { class: "section-title" }, "Precisa de atenção"),
    painel.atencao.length
      ? el("div", {}, ...painel.atencao.map((a) => el("div", { class: "cad-atencao" },
        el("span", { class: "cad-atencao-ic", html: icon(icones[a.tipo] || "alerta", 19) }),
        el("div", {}, el("b", {}, a.titulo), el("small", {}, a.detalhe)),
        el("button", { type: "button", class: "btn outline cad-btn", onclick: acoes[a.tipo] }, a.acao))))
      : el("p", { class: "cad-ok" }, el("span", { html: icon("check", 18) }), "Tudo em ordem nos cadastros."));
}

function painelAlteracoes(painel) {
  return el("section", { class: "card cad-painel" },
    el("div", { class: "cad-painel-titulo" }, el("h2", { class: "section-title" }, "Últimas alterações"),
      painel.pode_auditoria ? el("button", { type: "button", class: "btn text", onclick: () => { location.hash = "#/admin?aba=auditoria"; } }, "Auditoria") : null),
    painel.alteracoes.length
      ? el("ol", { class: "cad-linha-tempo" }, ...painel.alteracoes.map((a) => el("li", {},
        el("b", {}, a.titulo), el("small", {}, [quandoCurto(a.quando), a.quem, a.detalhe].filter(Boolean).join(" · ")))))
      : el("p", { class: "muted" }, "Nenhuma alteração registrada ainda."));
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
  ctx.setTitle("Cadastros");
  ctx.setFab(null);
  const cfg = SECOES[secaoAtiva];
  if (pendencia && PENDENCIAS[pendencia].secao !== secaoAtiva) pendencia = null;

  const acoesTopo = el("div", { class: "cad-topo-acoes" });
  root.replaceChildren(
    el("div", { class: "cad-topo" },
      el("div", {}, el("h1", { class: "page-title" }, "Cadastros"),
        el("p", { class: "page-sub" }, "As listas que o resto do sistema usa · usuários e permissões ficam na Administração")),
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
      html: icon("upload", 18) + " Importar planilha" }));
  }
  if (podeEscrever() && cfg.novo && cfg.criar) {
    acoesTopo.append(el("button", { type: "button", class: "btn filled", onclick: () => cfg.criar(dados), html: icon("add", 18) + ` ${cfg.novo}` }));
  }

  // --- menu da esquerda ----------------------------------------------------
  const grupos = [...new Set(Object.values(SECOES).map((s) => s.grupo))];
  const menu = el("nav", { class: "card cad-menu-lateral", "aria-label": "Listas de cadastro" },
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
    vazio.replaceChildren(linhas.length ? "" : emptyState(cfg.icone, busca || plantasFiltro.size ? "Nada encontrado" : "Nada cadastrado",
      busca || plantasFiltro.size ? "Tente outra busca ou limpe o filtro de planta." : cfg.novo ? `Use "${cfg.novo}" para cadastrar o primeiro.` : ""));
  };
  const campoBusca = el("input", { type: "search", placeholder: cfg.busca, value: busca, "aria-label": cfg.busca,
    oninput: (e) => { busca = e.target.value; desenhar(); } });
  const chipPlanta = plantas.length > 1 && !state.plantaAtiva ? (() => {
    const sel = el("select", { class: "cad-chip", "aria-label": "Filtrar por planta",
      onchange: (e) => { plantasFiltro = new Set(e.target.value ? [Number(e.target.value)] : []); desenhar(); } },
    el("option", { value: "" }, "+ Planta"), ...plantas.map(([id, sigla]) => el("option", { value: id, selected: plantasFiltro.has(id) || null }, sigla)));
    return sel;
  })() : null;

  const ad = painel.ad?.ativo && secaoAtiva === "departamentos" && painel.ad.sincronizado_em
    ? `Sincronizado com o AD ${haQuanto(painel.ad.sincronizado_em)}` : null;
  const tabela = el("div", { class: "card cad-tabela" },
    el("div", { class: "cad-rolagem" },
      el("table", {}, el("thead", {}, el("tr", {}, ...cfg.colunas.map((c, i) => el("th", { class: [2, 3, 4].includes(i) && c && /Pessoas|Ativos|Valor|Contratos|Preenchidos/.test(c) ? "num" : "" }, c)))),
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
        pendencia ? el("button", { type: "button", class: "cad-chip on", title: "Mostrar todos",
          onclick: (e) => { pendencia = null; e.currentTarget.remove(); desenhar(); } },
        PENDENCIAS[pendencia].rotulo, el("span", { html: icon("close", 14) })) : null,
        el("span", { class: "cad-aviso" }, el("span", { html: icon("info", 15) }), cfg.aviso)),
      tabela,
      el("div", { class: "cad-paineis" }, painelAtencao(painel), painelAlteracoes(painel)))));
}
