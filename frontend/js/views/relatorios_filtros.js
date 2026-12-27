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
import { t } from "../idioma.js";

const SEM_VALOR = new Set(["vazio", "preenchido", "sim", "nao", "passou"]);
const PRAZO = new Set(["proximos", "ate_proximos", "ultimos", "ha_mais_de"]);
const LISTA = new Set(["um_destes", "nenhum_destes"]);
const JUNTAR = [["todas", t("todas")], ["qualquer", t("pelo menos uma")], ["nenhuma", t("nenhuma")]];

const dias = (n) => ({ n, unidade: "dias" });
/** Atalhos de cada assunto. Só aparecem os que usam campos que a pessoa vê. */
const EXEMPLOS = {
  ativos_ti: [
    [t("Garantia vence em 90 dias"), { campo: "data_garantia", op: "proximos", valor: dias(90) }], [t("Garantia vencida"), { campo: "data_garantia", op: "passou" }],
    [t("Comprado há mais de 3 anos"), { campo: "data_aquisicao", op: "ha_mais_de", valor: { n: 3, unidade: "anos" } }],
    [t("Memória até 8 GB"), { campo: "ram_gb", op: "maximo", valor: "8" }], [t("Sem ninguém vinculado"), { campo: "com_quem", op: "vazio" }],
    [t("Sem contato do agente há 15 dias"), { campo: "inventario_em", op: "ha_mais_de", valor: dias(15) }],
    [t("Tem um programa"), { campo: "programa", op: "tem", valor: { nome: "" } }], [t("Sala vazia no cadastro"), { campo: "sala", op: "vazio" }],
  ],
  impressoras: [
    [t("Toner até 10%"), { campo: "toner_menor", op: "maximo", valor: "10" }], [t("Sem resposta na rede"), { campo: "comunicacao", op: "um_destes", valor: ["sem_resposta"] }],
    [t("Só coloridas"), { campo: "colorida", op: "sim" }], [t("Mais de 100 mil páginas"), { campo: "contador_paginas", op: "minimo", valor: "100000" }],
    [t("Garantia vence em 90 dias"), { campo: "data_garantia", op: "proximos", valor: dias(90) }],
  ],
  smartphones: [
    [t("Falta o IMEI"), { campo: "imei1", op: "vazio" }], [t("Sem ninguém vinculado"), { campo: "com_quem", op: "vazio" }],
    [t("Garantia vence em 90 dias"), { campo: "data_garantia", op: "proximos", valor: dias(90) }], [t("Só tablets"), { campo: "tipo", op: "um_destes", valor: ["tablet"] }],
  ],
  infraestrutura: [
    [t("Suporte vence em 90 dias"), { campo: "suporte_ate", op: "proximos", valor: dias(90) }], [t("Fora do rack"), { campo: "rack", op: "vazio" }],
    [t("Garantia vence em 90 dias"), { campo: "data_garantia", op: "proximos", valor: dias(90) }], [t("Falta o IP"), { campo: "ip", op: "vazio" }],
  ],
  linhas: [
    [t("Pagas sem ninguém usando"), { campo: "situacao", op: "um_destes", valor: ["sem_uso"] }], [t("Sem aparelho"), { campo: "patrimonio", op: "vazio" }],
    [t("Custam R$ 50 ou mais"), { campo: "valor_mensal", op: "minimo", valor: "50" }], [t("Falta o valor"), { campo: "valor_mensal", op: "vazio" }],
  ],
  programas: [
    [t("Um programa"), { campo: "programa", op: "contem", valor: "" }], [t("Versão antiga"), { campo: "versao", op: "anterior", valor: "" }],
    [t("Proibidos"), { campo: "proibido", op: "sim" }], [t("Fora do catálogo"), { campo: "no_catalogo", op: "nao" }],
  ],
  licencas: [
    [t("Vence em 90 dias"), { campo: "validade", op: "proximos", valor: dias(90) }], [t("Já venceu"), { campo: "validade", op: "passou" }],
    [t("Sem licença livre"), { campo: "livres", op: "maximo", valor: "0" }], [t("Compradas neste ano"), { campo: "comprada_em", op: "periodo", valor: "este_ano" }],
  ],
  pessoas: [
    [t("Com equipamento emprestado"), { campo: "emprestados", op: "minimo", valor: "1" }], [t("Devolução atrasada"), { campo: "devolucao", op: "passou" }],
    [t("Sem login há 60 dias"), { campo: "ultimo_login", op: "ha_mais_de", valor: dias(60) }], [t("Sem departamento"), { campo: "departamento", op: "vazio" }],
  ],
  departamentos: [
    [t("Só salas em uso"), { campo: "equipamentos", op: "minimo", valor: "1" }], [t("Sem nenhum equipamento"), { campo: "equipamentos", op: "igual", valor: "0" }],
    [t("Com equipamento parado"), { campo: "estoque", op: "minimo", valor: "1" }], [t("Sem departamento"), { campo: "departamento", op: "vazio" }],
  ],
  movimentacoes: [
    [t("Deste mês"), { campo: "data", op: "periodo", valor: "este_mes" }], [t("Só saídas"), { campo: "tipo", op: "um_destes", valor: ["saida"] }],
    [t("Só consumíveis"), { campo: "consumivel", op: "preenchido" }], [t("Entregas a pessoas"), { campo: "tipo", op: "um_destes", valor: ["atribuicao"] }],
  ],
  transferencias: [
    [t("Em trânsito"), { campo: "status", op: "um_destes", valor: ["em_transito"] }],
    [t("Esperando aprovação"), { campo: "status", op: "um_destes", valor: ["aguardando_destino", "aguardando_admin"] }],
    [t("Com avaria"), { campo: "com_avaria", op: "sim" }], [t("Deste ano"), { campo: "solicitada_em", op: "periodo", valor: "este_ano" }],
  ],
  emprestimos: [
    [t("Atrasados"), { campo: "atrasado", op: "sim" }], [t("Com alguém agora"), { campo: "status", op: "um_destes", valor: ["retirado"] }],
    [t("Devolução nos próximos 7 dias"), { campo: "devolucao_prevista", op: "proximos", valor: dias(7) }], [t("Voltou com avaria"), { campo: "tem_avaria", op: "sim" }],
  ],
  manutencoes: [
    [t("Em aberto"), { campo: "em_aberto", op: "sim" }], [t("Abertas neste mês"), { campo: "aberta_em", op: "periodo", valor: "este_mes" }],
    [t("Paradas há mais de 15 dias"), { campo: "dias", op: "minimo", valor: "15" }], [t("Custo acima de R$ 500"), { campo: "custo", op: "minimo", valor: "500" }],
    [t("Orçamento pendente"), { campo: "orcamento_status", op: "um_destes", valor: ["pendente"] }],
  ],
  contratos: [
    [t("Vence em 90 dias"), { campo: "fim", op: "proximos", valor: dias(90) }], [t("Vigentes"), { campo: "vigente", op: "sim" }],
    [t("Já venceu"), { campo: "fim", op: "passou" }], [t("Sem equipamento ligado"), { campo: "equipamentos", op: "igual", valor: "0" }],
  ],
  consumiveis: [
    [t("Preciso comprar"), { campo: "comprar", op: "minimo", valor: "1" }], [t("Abaixo do mínimo"), { campo: "status", op: "um_destes", valor: ["zerado", "abaixo"] }],
    [t("Acaba em 30 dias"), { campo: "dura", op: "maximo", valor: "30" }], [t("Sem saída há 6 meses"), { campo: "ultima_saida", op: "ha_mais_de", valor: { n: 6, unidade: "meses" } }],
  ],
  paginas: [
    [t("Mês passado"), { campo: "lido_em", op: "periodo", valor: "mes_passado" }], [t("Últimos 90 dias"), { campo: "lido_em", op: "ultimos", valor: dias(90) }],
    [t("Este ano"), { campo: "lido_em", op: "periodo", valor: "este_ano" }], [t("Só coloridas"), { campo: "colorida", op: "sim" }],
  ],
  contagens: [
    [t("Com equipamento faltando"), { campo: "faltam", op: "minimo", valor: "1" }], [t("Com algo fora do lugar"), { campo: "fora_do_lugar", op: "minimo", valor: "1" }],
    [t("Em andamento"), { campo: "status", op: "um_destes", valor: ["aberta", "em_contagem"] }], [t("Deste ano"), { campo: "aberta_em", op: "periodo", valor: "este_ano" }],
  ],
  descarte: [
    [t("Emitidos neste ano"), { campo: "emitido_em", op: "periodo", valor: "este_ano" }], [t("Dados do disco não informados"), { campo: "tratamento", op: "vazio" }],
    [t("Vendas"), { campo: "motivo", op: "um_destes", valor: ["venda"] }], [t("Lotes em rascunho"), { campo: "status", op: "um_destes", valor: ["rascunho"] }],
  ],
  atividades: [
    [t("Atrasadas"), { campo: "status", op: "um_destes", valor: ["atrasada"] }], [t("Vence nos próximos 7 dias"), { campo: "prazo", op: "proximos", valor: dias(7) }],
    [t("Sem responsável"), { campo: "responsaveis", op: "vazio" }], [t("Concluídas neste mês"), { campo: "concluida_em", op: "periodo", valor: "este_mes" }],
  ],
  termos: [
    [t("Falta assinar"), { campo: "status", op: "nenhum_destes", valor: ["assinado", "substituido"] }], [t("Assinados neste mês"), { campo: "assinado_em", op: "periodo", valor: "este_mes" }],
    [t("Link vencido"), { campo: "status", op: "um_destes", valor: ["expirado", "codigo_expirado"] }], [t("Nunca enviado"), { campo: "status", op: "um_destes", valor: ["nao_enviado"] }],
  ],
  agentes: [
    [t("Sem contato há 15 dias"), { campo: "visto_em", op: "ha_mais_de", valor: dias(15) }], [t("Versão antiga"), { campo: "versao", op: "anterior", valor: "" }],
    [t("Esperando aprovação"), { campo: "status", op: "um_destes", valor: ["pendente"] }], [t("Fora do domínio"), { campo: "no_dominio", op: "nao" }],
  ],
  chamados: [
    [t("Deste mês"), { campo: "registrado_em", op: "periodo", valor: "este_mes" }], [t("Parado há mais de 15 dias"), { campo: "atualizado_em", op: "ha_mais_de", valor: dias(15) }],
  ],
  auditoria: [
    [t("Hoje"), { campo: "quando", op: "periodo", valor: "hoje" }], [t("Últimos 30 dias"), { campo: "quando", op: "ultimos", valor: dias(30) }],
    [t("Só exclusões"), { campo: "acao", op: "comeca", valor: "Excluiu" }], [t("Uma pessoa"), { campo: "quem", op: "um_destes", valor: [] }],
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
  const busca = el("input", { class: "field", type: "search", placeholder: t("Escolher…"), "aria-label": t("Buscar em {rotulo}", { rotulo: campo.rotulo }), autocomplete: "off" });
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
    el("button", { type: "button", "aria-label": t("Tirar {v}", { v }), html: icon("close", 13), onclick: () => { mudar(v); if (!lista.hidden) procurar(); } }))));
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
      }) : [el("p", { class: "muted" }, busca.value.trim() ? t("Nada com esse nome.") : t("Ninguém preencheu este campo ainda."))]));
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
    if (condicoesDe(prontas).some(incompleta)) { contagem.className = "rm-contagem"; contagem.textContent = t("Preencha a condição para ver o total"); return; }
    espera = setTimeout(async () => {
      try {
        const r = await api.request("POST", "/relatorios/montador/contar", { body: { assunto: assunto.chave, filtro: paraEnviar(prontas), calculados }, enfileirar: false });
        if (meu !== pedido) return;
        contagem.className = "rm-contagem";
        contagem.replaceChildren(el("b", {}, fmtNumero(r.total)), ` ${t("de {total} {itens}", { total: fmtNumero(r.de), itens: assunto.plural })}`);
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
    const s = el("select", { class: "field", "aria-label": t("Campo"), onchange: () => {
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
      const nome = entrada("text", c.valor.nome, t("Nome do programa"), (v) => {
        c.valor.nome = v;
        clearTimeout(atraso);
        atraso = setTimeout(() => api.get("/relatorios/montador/valores", { assunto: assunto.chave, campo: campo.chave, busca: v })
          .then((vs) => sugestoes.replaceChildren(...vs.map((x) => el("option", { value: x })))).catch(() => {}), 250);
      }, { placeholder: t("Nome do programa"), list: id, maxlength: "180" });
      if (foco) setTimeout(() => nome.focus(), 0);
      return el("div", { class: "rm-par" }, nome, sugestoes, c.op === "tem_anterior" || c.op === "tem_minima"
        ? entrada("text", c.valor.versao, t("Versão"), (v) => { c.valor.versao = v; }, { placeholder: t("Versão"), class: "field rm-curto", maxlength: "40" }) : null);
    }
    if (PRAZO.has(c.op)) {
      return el("div", { class: "rm-par" }, entrada("number", c.valor.n, t("Quantidade"), (v) => { c.valor.n = v; }, { class: "field rm-curto", min: "0", max: "3650" }),
        selecao([["dias", t("dias")], ["meses", t("meses")], ["anos", t("anos")]], c.valor.unidade, t("Unidade"), (v) => { c.valor.unidade = v; contar(); }));
    }
    if (c.op === "periodo") return selecao(cat.periodos.map((p) => [p.valor, p.rotulo]), c.valor, t("Período"), (v) => { c.valor = v; contar(); });
    const tipo = campo.tipo === "data" ? "date" : "text";
    const extras = campo.tipo === "numero" ? { inputmode: "decimal" } : { maxlength: "200" };
    const unidade = campo.unidade ? el("span", { class: "rm-unidade" }, campo.unidade) : null;
    if (c.op === "entre") {
      return el("div", { class: "rm-par" }, entrada(tipo, c.valor[0], t("De"), (v) => { c.valor[0] = v; }, extras), el("span", { class: "muted" }, t("e")),
        entrada(tipo, c.valor[1], t("Até"), (v) => { c.valor[1] = v; }, extras), unidade);
    }
    const unico = entrada(tipo, c.valor, t("Valor"), (v) => { c.valor = v; }, extras);
    if (foco) setTimeout(() => unico.focus(), 0);
    return el("div", { class: "rm-par" }, unico, unidade);
  }

  function linha(c, dono) {
    const campo = campos.get(c.campo);
    const tirar = el("button", { type: "button", class: "iconbtn rm-tirar", "aria-label": t("Tirar condição"), title: t("Tirar"), html: icon("close", 17),
      onclick: () => { dono.itens.splice(dono.itens.indexOf(c), 1); desenhar(); } });
    if (!campo) return el("div", { class: "rm-cond rm-erro" }, el("span", {}, t("Este filtro usa um campo que você não vê ou que não existe mais.")), tirar);
    return el("div", { class: `rm-cond${c.falta ? " rm-falta" : ""}` }, seletorDeCampo(c),
      selecao(operadores(campo).map((o) => [o.valor, o.rotulo]), c.op, t("Comparação"), (v) => {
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
      el("div", { class: "rm-juntar" }, `${t("E")} `, selecao(JUNTAR, g.juntar, t("Como juntar o grupo"), (v) => { g.juntar = v; contar(); }), ` ${t("destas:")}`,
        el("button", { type: "button", class: "iconbtn rm-tirar", "aria-label": t("Tirar grupo"), title: t("Tirar grupo"), html: icon("close", 17),
          onclick: () => { dono.itens.splice(dono.itens.indexOf(g), 1); desenhar(); } })),
      ...g.itens.map((i) => (eGrupo(i) ? subgrupo(i, g) : linha(i, g))), botaoCondicao(g, t("Condição neste grupo")));
  }

  function desenhar() {
    const exemplos = (EXEMPLOS[assunto.chave] || []).filter(([, c]) => campos.has(c.campo));
    corpo.replaceChildren(
      el("div", { class: "rm-juntar" }, `${t("Mostrar {itens} que atendem a", { itens: assunto.plural })} `,
        selecao(JUNTAR, raiz.juntar, t("Como juntar as condições"), (v) => { raiz.juntar = v; contar(); }), ` ${t("das condições:")}`),
      el("div", { class: "rm-grupo" },
        raiz.itens.length ? null : el("p", { class: "muted rm-nenhum" }, t("Nenhum filtro ainda. Comece por um exemplo abaixo ou adicione uma condição.")),
        ...raiz.itens.map((i) => (eGrupo(i) ? subgrupo(i, raiz) : linha(i, raiz))),
        el("div", { class: "rm-mais" }, botaoCondicao(raiz, t("Condição")),
          el("button", { type: "button", class: "btn text small", html: `${icon("plus", 15)} ${t("Grupo “ou”")}`,
            onclick: () => { raiz.itens.push({ juntar: "qualquer", itens: [condicao()] }); desenhar(); } }))),
      exemplos.length ? el("div", { class: "rm-exemplos" }, el("h3", { class: "rl-secao" }, t("Exemplos prontos")),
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
      toast(t("Preencha ou tire a condição marcada em vermelho"));
      return null;
    }
    return paraEnviar(limpo);
  }

  // --- Filtros salvos --------------------------------------------------------
  function desenharSalvos() {
    const meus = cat.filtros.filter((f) => f.assunto === assunto.chave);
    salvos.hidden = !meus.length;
    salvos.replaceChildren(el("h3", { class: "rl-secao" }, t("Meus filtros")), el("div", { class: "rm-fila" }, ...meus.map((f) => el("span", { class: "rm-salvo" },
      el("button", { type: "button", class: "rm-salvo-usar", title: f.meu ? t("Usar este filtro") : t("Usar o filtro de {dono}", { dono: f.dono }), onclick: () => {
        raiz = structuredClone(f.filtro);
        desenhar();
      } }, f.padrao ? el("span", { class: "rm-ic rm-estrela", title: t("Filtro padrão"), html: icon("star", 14) }) : null, f.nome,
      f.compartilhado ? el("span", { class: "muted" }, f.meu ? t("equipe") : f.dono) : null),
      el("button", { type: "button", class: "rm-salvo-menu", "aria-label": t("Opções de {nome}", { nome: f.nome }), html: icon("dotsV", 15), onclick: (e) => opcoesDoSalvo(e.currentTarget, f) })))));
  }

  async function mudarSalvo(f, dados, aviso) {
    try {
      const novoF = await api.patch(`/relatorios/montador/filtros/${f.id}`, dados);
      if (novoF.padrao) for (const x of cat.filtros) if (x.assunto === f.assunto && x.meu) x.padrao = false;
      Object.assign(f, novoF);
      toast(aviso);
      desenharSalvos();
      aoMudarSalvos();
    } catch (e) { mostrarErro(e, t("mudar o filtro")); }
  }

  function opcoesDoSalvo(ancora, f) {
    menu(ancora, f.meu ? [
      f.padrao ? [t("Deixar de ser o padrão"), "star", () => mudarSalvo(f, { padrao: false }, t("Filtro padrão desligado"))]
        : [t("Usar como padrão"), "star", () => mudarSalvo(f, { padrao: true }, t("“{nome}” já vem aplicado em relatórios novos de {rotulo}", { nome: f.nome, rotulo: assunto.rotulo }))],
      [t("Gravar as condições de agora"), "refresh", () => { const p = pronto(); if (p) mudarSalvo(f, { filtro: p }, t("Filtro atualizado")); }],
      f.compartilhado ? [t("Deixar só para mim"), "cadeado", () => mudarSalvo(f, { compartilhado: false }, t("Agora só você vê este filtro"))]
        : [t("Compartilhar com a equipe"), "cadastros", () => mudarSalvo(f, { compartilhado: true }, t("Filtro compartilhado"))],
      [t("Excluir"), "trash", () => excluirSalvo(f)],
    ] : [[t("Salvar uma cópia para mim"), "star", () => salvarFiltro(f.filtro, f.nome)]]);
  }

  async function excluirSalvo(f) {
    if (!await confirmSheet(t("Excluir filtro"), t("Excluir o filtro “{nome}”? Os relatórios que já usam estas condições continuam iguais.", { nome: f.nome }), { confirmLabel: t("Excluir") })) return;
    try {
      await api.del(`/relatorios/montador/filtros/${f.id}`);
      cat.filtros.splice(cat.filtros.indexOf(f), 1);
      desenharSalvos();
      aoMudarSalvos();
      toast(t("Filtro excluído"));
    } catch (e) { mostrarErro(e, t("excluir o filtro")); }
  }

  function salvarFiltro(dados, sugestao = "") {
    if (!dados) return;
    if (!dados.itens.length) { toast(t("Adicione ao menos uma condição antes de salvar")); return; }
    const nome = el("input", { type: "text", maxlength: "120", value: sugestao, placeholder: t("Ex.: Notebooks sem garantia") });
    const padrao = el("input", { type: "checkbox" });
    const equipe = el("input", { type: "checkbox" });
    dialog({
      title: t("Salvar filtro"),
      body: el("div", {}, el("div", { class: "field" }, el("label", {}, t("Nome")), nome),
        el("label", { class: "rl-pop-opcao" }, padrao, t("Já aplicar em todo relatório novo de {rotulo}", { rotulo: assunto.rotulo })),
        el("label", { class: "rl-pop-opcao" }, equipe, t("Compartilhar com a equipe"))),
      actions: [{ label: t("Cancelar"), variant: "text" }, { label: t("Salvar"), variant: "filled", onClick: async (close) => {
        if (!nome.value.trim()) { toast(t("Dê um nome ao filtro")); nome.focus(); return; }
        try {
          const f = await api.post("/relatorios/montador/filtros", { nome: nome.value.trim(), assunto: assunto.chave, filtro: dados, padrao: padrao.checked, compartilhado: equipe.checked });
          if (f.padrao) for (const x of cat.filtros) if (x.assunto === f.assunto && x.meu) x.padrao = false;
          cat.filtros.push(f);
          close();
          toast(t("Filtro salvo em Meus filtros"));
          desenharSalvos();
          aoMudarSalvos();
        } catch (e) { mostrarErro(e, t("salvar o filtro")); }
      } }],
    });
    nome.focus();
  }

  if (novo) raiz.itens.push(condicao());
  const janela = dialog({
    title: t("Filtros"), wide: true, fixa: true,
    body: el("div", {}, el("p", { class: "muted rm-dica" }, t("Qualquer campo do assunto pode virar filtro.")), salvos, corpo),
    actions: [
      { elemento: el("div", { class: "rm-pe-esq" },
        el("button", { type: "button", class: "btn text", onclick: () => { raiz = vazio(); desenhar(); } }, t("Limpar tudo")),
        el("button", { type: "button", class: "btn text", html: `${icon("star", 16)} ${t("Salvar filtro")}`, onclick: () => salvarFiltro(pronto()) })) },
      { elemento: contagem },
      { label: t("Cancelar"), variant: "outline" },
      { label: t("Aplicar filtros"), variant: "filled", onClick: (close) => {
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
