/**
 * Janela de filtros do montador: condições, grupos "ou", filtros salvos.
 *
 * O filtro é uma árvore `{ juntar, itens }`. Cada item é outra árvore ou uma
 * condição `{ campo, op, valor }`. O servidor confere tudo de novo.
 * @module views/relatorios_filtros
 */
import { api } from "../api.js";
import { el, icon, toast, dialog, confirmSheet, mostrarErro } from "../ui.js";
import { fmtNumero, menu } from "./relatorios_comum.js";

const SEM_VALOR = new Set(["vazio", "preenchido", "sim", "nao", "passou"]);
const PRAZO = new Set(["proximos", "ate_proximos", "ultimos", "ha_mais_de"]);
const LISTA = new Set(["um_destes", "nenhum_destes"]);
const JUNTAR = [["todas", "todas"], ["qualquer", "pelo menos uma"], ["nenhuma", "nenhuma"]];

const dias = (n) => ({ n, unidade: "dias" });
/** Atalhos de cada assunto. Só aparecem os que usam campos que a pessoa vê. */
const EXEMPLOS = {
  ativos_ti: [
    ["Garantia vence em 90 dias", { campo: "data_garantia", op: "proximos", valor: dias(90) }], ["Garantia vencida", { campo: "data_garantia", op: "passou" }],
    ["Comprado há mais de 3 anos", { campo: "data_aquisicao", op: "ha_mais_de", valor: { n: 3, unidade: "anos" } }],
    ["Memória até 8 GB", { campo: "ram_gb", op: "maximo", valor: "8" }], ["Sem ninguém vinculado", { campo: "com_quem", op: "vazio" }],
    ["Sem contato do agente há 15 dias", { campo: "inventario_em", op: "ha_mais_de", valor: dias(15) }],
    ["Tem um programa", { campo: "programa", op: "tem", valor: { nome: "" } }], ["Sala vazia no cadastro", { campo: "sala", op: "vazio" }],
  ],
  impressoras: [
    ["Toner até 10%", { campo: "toner_menor", op: "maximo", valor: "10" }], ["Sem resposta na rede", { campo: "comunicacao", op: "um_destes", valor: ["sem_resposta"] }],
    ["Só coloridas", { campo: "colorida", op: "sim" }], ["Mais de 100 mil páginas", { campo: "contador_paginas", op: "minimo", valor: "100000" }],
    ["Garantia vence em 90 dias", { campo: "data_garantia", op: "proximos", valor: dias(90) }],
  ],
  programas: [
    ["Um programa", { campo: "programa", op: "contem", valor: "" }], ["Versão antiga", { campo: "versao", op: "anterior", valor: "" }],
    ["Proibidos", { campo: "proibido", op: "sim" }], ["Fora do catálogo", { campo: "no_catalogo", op: "nao" }],
  ],
  licencas: [
    ["Vence em 90 dias", { campo: "validade", op: "proximos", valor: dias(90) }], ["Já venceu", { campo: "validade", op: "passou" }],
    ["Sem licença livre", { campo: "livres", op: "maximo", valor: "0" }], ["Compradas neste ano", { campo: "comprada_em", op: "periodo", valor: "este_ano" }],
  ],
  pessoas: [
    ["Com equipamento emprestado", { campo: "emprestados", op: "minimo", valor: "1" }], ["Devolução atrasada", { campo: "devolucao", op: "passou" }],
    ["Sem login há 60 dias", { campo: "ultimo_login", op: "ha_mais_de", valor: dias(60) }], ["Sem departamento", { campo: "departamento", op: "vazio" }],
  ],
  departamentos: [
    ["Só salas em uso", { campo: "equipamentos", op: "minimo", valor: "1" }], ["Sem nenhum equipamento", { campo: "equipamentos", op: "igual", valor: "0" }],
    ["Com equipamento parado", { campo: "estoque", op: "minimo", valor: "1" }], ["Sem departamento", { campo: "departamento", op: "vazio" }],
  ],
  movimentacoes: [
    ["Deste mês", { campo: "data", op: "periodo", valor: "este_mes" }], ["Só saídas", { campo: "tipo", op: "um_destes", valor: ["saida"] }],
    ["Só consumíveis", { campo: "consumivel", op: "preenchido" }], ["Entregas a pessoas", { campo: "tipo", op: "um_destes", valor: ["atribuicao"] }],
  ],
  transferencias: [
    ["Em trânsito", { campo: "status", op: "um_destes", valor: ["em_transito"] }],
    ["Esperando aprovação", { campo: "status", op: "um_destes", valor: ["aguardando_destino", "aguardando_admin"] }],
    ["Com avaria", { campo: "com_avaria", op: "sim" }], ["Deste ano", { campo: "solicitada_em", op: "periodo", valor: "este_ano" }],
  ],
  emprestimos: [
    ["Atrasados", { campo: "atrasado", op: "sim" }], ["Com alguém agora", { campo: "status", op: "um_destes", valor: ["retirado"] }],
    ["Devolução nos próximos 7 dias", { campo: "devolucao_prevista", op: "proximos", valor: dias(7) }], ["Voltou com avaria", { campo: "tem_avaria", op: "sim" }],
  ],
  manutencoes: [
    ["Em aberto", { campo: "em_aberto", op: "sim" }], ["Abertas neste mês", { campo: "aberta_em", op: "periodo", valor: "este_mes" }],
    ["Paradas há mais de 15 dias", { campo: "dias", op: "minimo", valor: "15" }], ["Custo acima de R$ 500", { campo: "custo", op: "minimo", valor: "500" }],
    ["Orçamento pendente", { campo: "orcamento_status", op: "um_destes", valor: ["pendente"] }],
  ],
  contratos: [
    ["Vence em 90 dias", { campo: "fim", op: "proximos", valor: dias(90) }], ["Vigentes", { campo: "vigente", op: "sim" }],
    ["Já venceu", { campo: "fim", op: "passou" }], ["Sem equipamento ligado", { campo: "equipamentos", op: "igual", valor: "0" }],
  ],
  consumiveis: [
    ["Preciso comprar", { campo: "comprar", op: "minimo", valor: "1" }], ["Abaixo do mínimo", { campo: "status", op: "um_destes", valor: ["zerado", "abaixo"] }],
    ["Acaba em 30 dias", { campo: "dura", op: "maximo", valor: "30" }], ["Sem saída há 6 meses", { campo: "ultima_saida", op: "ha_mais_de", valor: { n: 6, unidade: "meses" } }],
  ],
  paginas: [
    ["Mês passado", { campo: "lido_em", op: "periodo", valor: "mes_passado" }], ["Últimos 90 dias", { campo: "lido_em", op: "ultimos", valor: dias(90) }],
    ["Este ano", { campo: "lido_em", op: "periodo", valor: "este_ano" }], ["Só coloridas", { campo: "colorida", op: "sim" }],
  ],
  contagens: [
    ["Com equipamento faltando", { campo: "faltam", op: "minimo", valor: "1" }], ["Com algo fora do lugar", { campo: "fora_do_lugar", op: "minimo", valor: "1" }],
    ["Em andamento", { campo: "status", op: "um_destes", valor: ["aberta", "em_contagem"] }], ["Deste ano", { campo: "aberta_em", op: "periodo", valor: "este_ano" }],
  ],
  descarte: [
    ["Emitidos neste ano", { campo: "emitido_em", op: "periodo", valor: "este_ano" }], ["Dados do disco não informados", { campo: "tratamento", op: "vazio" }],
    ["Vendas", { campo: "motivo", op: "um_destes", valor: ["venda"] }], ["Lotes em rascunho", { campo: "status", op: "um_destes", valor: ["rascunho"] }],
  ],
  atividades: [
    ["Atrasadas", { campo: "status", op: "um_destes", valor: ["atrasada"] }], ["Vence nos próximos 7 dias", { campo: "prazo", op: "proximos", valor: dias(7) }],
    ["Sem responsável", { campo: "responsaveis", op: "vazio" }], ["Concluídas neste mês", { campo: "concluida_em", op: "periodo", valor: "este_mes" }],
  ],
  termos: [
    ["Falta assinar", { campo: "status", op: "nenhum_destes", valor: ["assinado", "substituido"] }], ["Assinados neste mês", { campo: "assinado_em", op: "periodo", valor: "este_mes" }],
    ["Link vencido", { campo: "status", op: "um_destes", valor: ["expirado", "codigo_expirado"] }], ["Nunca enviado", { campo: "status", op: "um_destes", valor: ["nao_enviado"] }],
  ],
  agentes: [
    ["Sem contato há 15 dias", { campo: "visto_em", op: "ha_mais_de", valor: dias(15) }], ["Versão antiga", { campo: "versao", op: "anterior", valor: "" }],
    ["Esperando aprovação", { campo: "status", op: "um_destes", valor: ["pendente"] }], ["Fora do domínio", { campo: "no_dominio", op: "nao" }],
  ],
  chamados: [
    ["Deste mês", { campo: "registrado_em", op: "periodo", valor: "este_mes" }], ["Parado há mais de 15 dias", { campo: "atualizado_em", op: "ha_mais_de", valor: dias(15) }],
  ],
  auditoria: [
    ["Hoje", { campo: "quando", op: "periodo", valor: "hoje" }], ["Últimos 30 dias", { campo: "quando", op: "ultimos", valor: dias(30) }],
    ["Só exclusões", { campo: "acao", op: "comeca", valor: "Excluiu" }], ["Uma pessoa", { campo: "quem", op: "um_destes", valor: [] }],
  ],
};

export const vazio = () => ({ juntar: "todas", itens: [] });
const eGrupo = (i) => Array.isArray(i.itens);
const temTexto = (v) => String(v ?? "").trim() !== "";

/** Falta preencher alguma coisa nesta condição? */
function incompleta({ op, valor }) {
  if (SEM_VALOR.has(op)) return false;
  if (LISTA.has(op)) return !valor?.length;
  if (op === "entre") return !temTexto(valor?.[0]) || !temTexto(valor?.[1]);
  if (PRAZO.has(op)) return !temTexto(valor?.n);
  if (op.startsWith("tem") || op === "nao_tem") return !temTexto(valor?.nome) || ((op === "tem_anterior" || op === "tem_minima") && !temTexto(valor?.versao));
  return !temTexto(valor);
}

function limpar(grupo) {
  const itens = grupo.itens.map((i) => (eGrupo(i) ? limpar(i) : i)).filter((i) => !eGrupo(i) || i.itens.length);
  return { juntar: grupo.juntar, itens };
}

export const condicoesDe = (g) => g.itens.flatMap((i) => (eGrupo(i) ? condicoesDe(i) : [i]));
/** O que vai ao servidor: sem as marcas que só a tela usa. */
const paraEnviar = (g) => ({ juntar: g.juntar, itens: g.itens.map((i) => (eGrupo(i) ? paraEnviar(i)
  : { campo: i.campo, op: i.op, valor: SEM_VALOR.has(i.op) ? null : i.valor ?? null })) });

/** Escolhe valores que existem no sistema, marcando em vez de digitar. */
function seletorDeValores(assunto, campo, escolhidos, aoMudar, foco) {
  const marcas = el("div", { class: "rm-marcas" });
  const busca = el("input", { class: "field", type: "search", placeholder: "Escolher…", "aria-label": `Buscar em ${campo.rotulo}`, autocomplete: "off" });
  const lista = el("div", { class: "rm-valores" });
  lista.hidden = true;
  let pedido = 0;
  const mudar = (v) => {
    const i = escolhidos.indexOf(v);
    if (i >= 0) escolhidos.splice(i, 1); else escolhidos.push(v);
    desenhar();
    aoMudar();
  };
  const desenhar = () => marcas.replaceChildren(...escolhidos.map((v) => el("span", { class: "rm-marca" }, v,
    el("button", { type: "button", "aria-label": `Tirar ${v}`, html: icon("close", 13), onclick: () => { mudar(v); if (!lista.hidden) procurar(); } }))));
  async function procurar() {
    const meu = ++pedido;
    lista.hidden = false;
    try {
      const valores = await api.get("/relatorios/montador/valores", { assunto, campo: campo.chave, busca: busca.value.trim() });
      if (meu !== pedido) return;
      lista.replaceChildren(...(valores.length ? valores.map((v) => {
        const c = el("input", { type: "checkbox" });
        c.checked = escolhidos.includes(v);
        c.addEventListener("change", () => mudar(v));
        return el("label", { class: "rl-pop-opcao" }, c, v);
      }) : [el("p", { class: "muted" }, busca.value.trim() ? "Nada com esse nome." : "Ninguém preencheu este campo ainda.")]));
    } catch (e) { if (meu === pedido) lista.replaceChildren(el("p", { class: "text-error" }, e.message)); }
  }
  let espera;
  busca.addEventListener("focus", () => { if (lista.hidden) procurar(); });
  busca.addEventListener("input", () => { clearTimeout(espera); espera = setTimeout(procurar, 250); });
  busca.addEventListener("keydown", (e) => { if (e.key === "Escape" && !lista.hidden) { e.stopPropagation(); lista.hidden = true; } });
  const caixa = el("div", { class: "rm-escolha" }, marcas, busca, lista);
  // Fechar no `focusout` moveria os botões da janela no meio do clique, e o clique se perderia.
  caixa.addEventListener("keydown", (e) => { if (e.key === "Tab") setTimeout(() => { if (!caixa.contains(document.activeElement)) lista.hidden = true; }, 0); });
  desenhar();
  if (foco) setTimeout(() => busca.focus(), 0);
  return caixa;
}

/**
 * Abre a janela. `aoAplicar` recebe o filtro pronto.
 * @param {{cat: object, assunto: object, filtro: object, novo?: boolean, aoAplicar: (f: object) => void, aoMudarSalvos?: () => void}} p
 */
export function abrirFiltros({ cat, assunto, calculados = [], filtro, novo = false, aoAplicar, aoMudarSalvos = () => {} }) {
  let raiz = structuredClone(filtro);
  const campos = new Map(assunto.campos.map((c) => [c.chave, c]));
  const corpo = el("div", {});
  const contagem = el("span", { class: "rm-contagem", role: "status" });
  const salvos = el("div", { class: "rm-salvos" });
  let focar = null;
  let escolherCampo = null;

  const operadores = (campo) => cat.operadores[campo.tipo];
  function condicao(chave = assunto.campos[0].chave) {
    const c = { campo: chave, op: operadores(campos.get(chave))[0].valor };
    c.valor = valorInicial(c.op);
    escolherCampo = c;
    return c;
  }
  function valorInicial(op, anterior) {
    if (LISTA.has(op)) return Array.isArray(anterior) ? anterior : [];
    if (op === "entre") return ["", ""];
    if (PRAZO.has(op)) return anterior?.unidade ? anterior : dias(30);
    if (op === "periodo") return "este_mes";
    if (op.startsWith("tem") || op === "nao_tem") return anterior?.nome !== undefined ? anterior : { nome: "", versao: "" };
    return SEM_VALOR.has(op) ? null : typeof anterior === "string" ? anterior : "";
  }

  // --- Contagem ao vivo ------------------------------------------------------
  let espera;
  let pedido = 0;
  function contar() {
    clearTimeout(espera);
    const meu = ++pedido;
    const prontas = limpar(raiz);
    if (condicoesDe(prontas).some(incompleta)) { contagem.className = "rm-contagem"; contagem.textContent = "Preencha a condição para ver o total"; return; }
    espera = setTimeout(async () => {
      try {
        const r = await api.request("POST", "/relatorios/montador/contar", { body: { assunto: assunto.chave, filtro: paraEnviar(prontas), calculados }, enfileirar: false });
        if (meu !== pedido) return;
        contagem.className = "rm-contagem";
        contagem.replaceChildren(el("b", {}, fmtNumero(r.total)), ` de ${fmtNumero(r.de)} ${assunto.plural}`);
      } catch (e) {
        if (meu !== pedido) return;
        contagem.className = "rm-contagem text-error";
        contagem.textContent = e.message;
      }
    }, 350);
  }

  // --- Desenho ---------------------------------------------------------------
  function selecao(opcoes, valor, rotulo, aoMudar) {
    const s = el("select", { class: "field", "aria-label": rotulo, onchange: () => aoMudar(s.value) }, ...opcoes.map(([v, r]) => el("option", { value: v }, r)));
    s.value = valor;
    return s;
  }

  function seletorDeCampo(c) {
    const grupos = new Map();
    for (const f of assunto.campos) grupos.set(f.grupo, [...(grupos.get(f.grupo) || []), f]);
    const s = el("select", { class: "field", "aria-label": "Campo", onchange: () => {
      Object.assign(c, condicao(s.value));
      focar = c;
      desenhar();
    } }, ...[...grupos].map(([nome, fs]) => el("optgroup", { label: nome }, ...fs.map((f) => el("option", { value: f.chave }, f.rotulo)))));
    s.value = c.campo;
    if (escolherCampo === c && focar !== c) setTimeout(() => s.focus(), 0);
    return s;
  }

  function entrada(tipo, valor, rotulo, aoMudar, extras = {}) {
    const i = el("input", { class: "field", type: tipo, "aria-label": rotulo, value: valor ?? "", ...extras });
    i.addEventListener("input", () => { aoMudar(i.value); i.classList.remove("rm-falta"); contar(); });
    return i;
  }

  function editorDeValor(c, campo) {
    const foco = focar === c;
    if (SEM_VALOR.has(c.op)) return el("span", {});
    if (campo.tipo === "opcao") {
      return el("div", { class: "rm-opcoes" }, ...campo.opcoes.map((o) => {
        const b = el("button", { type: "button", class: "rm-opcao", "aria-pressed": String(c.valor.includes(o.valor)), onclick: () => {
          const i = c.valor.indexOf(o.valor);
          if (i >= 0) c.valor.splice(i, 1); else c.valor.push(o.valor);
          b.setAttribute("aria-pressed", String(i < 0));
          contar();
        } }, o.rotulo);
        return b;
      }));
    }
    if (LISTA.has(c.op)) return seletorDeValores(assunto.chave, campo, c.valor, contar, foco);
    if (campo.tipo === "programa") {
      const id = `rm-prog-${Math.random().toString(36).slice(2)}`;
      const sugestoes = el("datalist", { id });
      let atraso;
      const nome = entrada("text", c.valor.nome, "Nome do programa", (v) => {
        c.valor.nome = v;
        clearTimeout(atraso);
        atraso = setTimeout(() => api.get("/relatorios/montador/valores", { assunto: assunto.chave, campo: campo.chave, busca: v })
          .then((vs) => sugestoes.replaceChildren(...vs.map((x) => el("option", { value: x })))).catch(() => {}), 250);
      }, { placeholder: "Nome do programa", list: id, maxlength: "180" });
      if (foco) setTimeout(() => nome.focus(), 0);
      return el("div", { class: "rm-par" }, nome, sugestoes, c.op === "tem_anterior" || c.op === "tem_minima"
        ? entrada("text", c.valor.versao, "Versão", (v) => { c.valor.versao = v; }, { placeholder: "Versão", class: "field rm-curto", maxlength: "40" }) : null);
    }
    if (PRAZO.has(c.op)) {
      return el("div", { class: "rm-par" }, entrada("number", c.valor.n, "Quantidade", (v) => { c.valor.n = v; }, { class: "field rm-curto", min: "0", max: "3650" }),
        selecao([["dias", "dias"], ["meses", "meses"], ["anos", "anos"]], c.valor.unidade, "Unidade", (v) => { c.valor.unidade = v; contar(); }));
    }
    if (c.op === "periodo") return selecao(cat.periodos.map((p) => [p.valor, p.rotulo]), c.valor, "Período", (v) => { c.valor = v; contar(); });
    const tipo = campo.tipo === "data" ? "date" : "text";
    const extras = campo.tipo === "numero" ? { inputmode: "decimal" } : { maxlength: "200" };
    const unidade = campo.unidade ? el("span", { class: "rm-unidade" }, campo.unidade) : null;
    if (c.op === "entre") {
      return el("div", { class: "rm-par" }, entrada(tipo, c.valor[0], "De", (v) => { c.valor[0] = v; }, extras), el("span", { class: "muted" }, "e"),
        entrada(tipo, c.valor[1], "Até", (v) => { c.valor[1] = v; }, extras), unidade);
    }
    const unico = entrada(tipo, c.valor, "Valor", (v) => { c.valor = v; }, extras);
    if (foco) setTimeout(() => unico.focus(), 0);
    return el("div", { class: "rm-par" }, unico, unidade);
  }

  function linha(c, dono) {
    const campo = campos.get(c.campo);
    const tirar = el("button", { type: "button", class: "iconbtn rm-tirar", "aria-label": "Tirar condição", title: "Tirar", html: icon("close", 17),
      onclick: () => { dono.itens.splice(dono.itens.indexOf(c), 1); desenhar(); } });
    if (!campo) return el("div", { class: "rm-cond rm-erro" }, el("span", {}, "Este filtro usa um campo que você não vê ou que não existe mais."), tirar);
    return el("div", { class: `rm-cond${c.falta ? " rm-falta" : ""}` }, seletorDeCampo(c),
      selecao(operadores(campo).map((o) => [o.valor, o.rotulo]), c.op, "Comparação", (v) => {
        c.valor = valorInicial(v, c.valor);
        c.op = v;
        focar = c;
        desenhar();
      }), editorDeValor(c, campo), tirar);
  }

  function botaoCondicao(grupo, texto) {
    return el("button", { type: "button", class: "btn text small", html: `${icon("plus", 15)} ${texto}`, onclick: () => { grupo.itens.push(condicao()); desenhar(); } });
  }

  function subgrupo(g, dono) {
    return el("div", { class: "rm-sub" },
      el("div", { class: "rm-juntar" }, "E ", selecao(JUNTAR, g.juntar, "Como juntar o grupo", (v) => { g.juntar = v; contar(); }), " destas:",
        el("button", { type: "button", class: "iconbtn rm-tirar", "aria-label": "Tirar grupo", title: "Tirar grupo", html: icon("close", 17),
          onclick: () => { dono.itens.splice(dono.itens.indexOf(g), 1); desenhar(); } })),
      ...g.itens.map((i) => (eGrupo(i) ? subgrupo(i, g) : linha(i, g))), botaoCondicao(g, "Condição neste grupo"));
  }

  function desenhar() {
    const exemplos = (EXEMPLOS[assunto.chave] || []).filter(([, c]) => campos.has(c.campo));
    corpo.replaceChildren(
      el("div", { class: "rm-juntar" }, `Mostrar ${assunto.plural} que atendem a `,
        selecao(JUNTAR, raiz.juntar, "Como juntar as condições", (v) => { raiz.juntar = v; contar(); }), " das condições:"),
      el("div", { class: "rm-grupo" },
        raiz.itens.length ? null : el("p", { class: "muted rm-nenhum" }, "Nenhum filtro ainda. Comece por um exemplo abaixo ou adicione uma condição."),
        ...raiz.itens.map((i) => (eGrupo(i) ? subgrupo(i, raiz) : linha(i, raiz))),
        el("div", { class: "rm-mais" }, botaoCondicao(raiz, "Condição"),
          el("button", { type: "button", class: "btn text small", html: `${icon("plus", 15)} Grupo “ou”`,
            onclick: () => { raiz.itens.push({ juntar: "qualquer", itens: [condicao()] }); desenhar(); } }))),
      exemplos.length ? el("div", { class: "rm-exemplos" }, el("h3", { class: "rl-secao" }, "Exemplos prontos"),
        el("div", { class: "rm-fila" }, ...exemplos.map(([texto, c]) => el("button", { type: "button", class: "rl-chip", onclick: () => {
          const nova = structuredClone(c);
          // A condição em branco, aberta junto com a janela, travaria a contagem.
          raiz.itens = [...raiz.itens.filter((i) => eGrupo(i) || !incompleta(i)), nova];
          focar = nova;
          desenhar();
        } }, el("span", { class: "rm-ic", html: icon("plus", 13) }), texto)))) : null);
    focar = null;
    escolherCampo = null;
    contar();
  }

  /** Marca o que falta preencher. Devolve o filtro limpo ou `null`. */
  function pronto() {
    const limpo = limpar(raiz);
    const condicoes = condicoesDe(limpo);
    for (const c of condicoes) c.falta = incompleta(c);
    if (condicoes.some((c) => c.falta)) {
      desenhar();
      toast("Preencha ou tire a condição marcada em vermelho");
      return null;
    }
    return paraEnviar(limpo);
  }

  // --- Filtros salvos --------------------------------------------------------
  function desenharSalvos() {
    const meus = cat.filtros.filter((f) => f.assunto === assunto.chave);
    salvos.hidden = !meus.length;
    salvos.replaceChildren(el("h3", { class: "rl-secao" }, "Meus filtros"), el("div", { class: "rm-fila" }, ...meus.map((f) => el("span", { class: "rm-salvo" },
      el("button", { type: "button", class: "rm-salvo-usar", title: f.meu ? "Usar este filtro" : `Usar o filtro de ${f.dono}`, onclick: () => {
        raiz = structuredClone(f.filtro);
        desenhar();
      } }, f.padrao ? el("span", { class: "rm-ic rm-estrela", title: "Filtro padrão", html: icon("star", 14) }) : null, f.nome,
      f.compartilhado ? el("span", { class: "muted" }, f.meu ? "equipe" : f.dono) : null),
      el("button", { type: "button", class: "rm-salvo-menu", "aria-label": `Opções de ${f.nome}`, html: icon("dotsV", 15), onclick: (e) => opcoesDoSalvo(e.currentTarget, f) })))));
  }

  async function mudarSalvo(f, dados, aviso) {
    try {
      const novoF = await api.patch(`/relatorios/montador/filtros/${f.id}`, dados);
      if (novoF.padrao) for (const x of cat.filtros) if (x.assunto === f.assunto && x.meu) x.padrao = false;
      Object.assign(f, novoF);
      toast(aviso);
      desenharSalvos();
      aoMudarSalvos();
    } catch (e) { mostrarErro(e, "mudar o filtro"); }
  }

  function opcoesDoSalvo(ancora, f) {
    menu(ancora, f.meu ? [
      f.padrao ? ["Deixar de ser o padrão", "star", () => mudarSalvo(f, { padrao: false }, "Filtro padrão desligado")]
        : ["Usar como padrão", "star", () => mudarSalvo(f, { padrao: true }, `“${f.nome}” já vem aplicado em relatórios novos de ${assunto.rotulo}`)],
      ["Gravar as condições de agora", "refresh", () => { const p = pronto(); if (p) mudarSalvo(f, { filtro: p }, "Filtro atualizado"); }],
      f.compartilhado ? ["Deixar só para mim", "cadeado", () => mudarSalvo(f, { compartilhado: false }, "Agora só você vê este filtro")]
        : ["Compartilhar com a equipe", "cadastros", () => mudarSalvo(f, { compartilhado: true }, "Filtro compartilhado")],
      ["Excluir", "trash", () => excluirSalvo(f)],
    ] : [["Salvar uma cópia para mim", "star", () => salvarFiltro(f.filtro, f.nome)]]);
  }

  async function excluirSalvo(f) {
    if (!await confirmSheet("Excluir filtro", `Excluir o filtro “${f.nome}”? Os relatórios que já usam estas condições continuam iguais.`, { confirmLabel: "Excluir" })) return;
    try {
      await api.del(`/relatorios/montador/filtros/${f.id}`);
      cat.filtros.splice(cat.filtros.indexOf(f), 1);
      desenharSalvos();
      aoMudarSalvos();
      toast("Filtro excluído");
    } catch (e) { mostrarErro(e, "excluir o filtro"); }
  }

  function salvarFiltro(dados, sugestao = "") {
    if (!dados) return;
    if (!dados.itens.length) { toast("Adicione ao menos uma condição antes de salvar"); return; }
    const nome = el("input", { type: "text", maxlength: "120", value: sugestao, placeholder: "Ex.: Notebooks sem garantia" });
    const padrao = el("input", { type: "checkbox" });
    const equipe = el("input", { type: "checkbox" });
    dialog({
      title: "Salvar filtro",
      body: el("div", {}, el("div", { class: "field" }, el("label", {}, "Nome"), nome),
        el("label", { class: "rl-pop-opcao" }, padrao, `Já aplicar em todo relatório novo de ${assunto.rotulo}`),
        el("label", { class: "rl-pop-opcao" }, equipe, "Compartilhar com a equipe")),
      actions: [{ label: "Cancelar", variant: "text" }, { label: "Salvar", variant: "filled", onClick: async (close) => {
        if (!nome.value.trim()) { toast("Dê um nome ao filtro"); nome.focus(); return; }
        try {
          const f = await api.post("/relatorios/montador/filtros", { nome: nome.value.trim(), assunto: assunto.chave, filtro: dados, padrao: padrao.checked, compartilhado: equipe.checked });
          if (f.padrao) for (const x of cat.filtros) if (x.assunto === f.assunto && x.meu) x.padrao = false;
          cat.filtros.push(f);
          close();
          toast("Filtro salvo em Meus filtros");
          desenharSalvos();
          aoMudarSalvos();
        } catch (e) { mostrarErro(e, "salvar o filtro"); }
      } }],
    });
    nome.focus();
  }

  if (novo) raiz.itens.push(condicao());
  const janela = dialog({
    title: "Filtros", wide: true, fixa: true,
    body: el("div", {}, el("p", { class: "muted rm-dica" }, "Qualquer campo do assunto pode virar filtro."), salvos, corpo),
    actions: [
      { elemento: el("div", { class: "rm-pe-esq" },
        el("button", { type: "button", class: "btn text", onclick: () => { raiz = vazio(); desenhar(); } }, "Limpar tudo"),
        el("button", { type: "button", class: "btn text", html: `${icon("star", 16)} Salvar filtro`, onclick: () => salvarFiltro(pronto()) })) },
      { elemento: contagem },
      { label: "Cancelar", variant: "outline" },
      { label: "Aplicar filtros", variant: "filled", onClick: (close) => {
        const p = pronto();
        if (!p) return;
        close();
        aoAplicar(p);
      } },
    ],
  });
  janela.dlg.classList.add("rm-janela");
  janela.dlg.addEventListener("click", (e) => {
    for (const caixa of corpo.querySelectorAll(".rm-escolha")) if (!caixa.contains(e.target)) caixa.querySelector(".rm-valores").hidden = true;
  });
  desenharSalvos();
  desenhar();
}
