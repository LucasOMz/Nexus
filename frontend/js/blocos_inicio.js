/**
 * Os blocos da tela inicial: o que existe, o que cada um deixa escolher e como
 * se desenha. Quem arruma os blocos na tela é `views/tela_personalizada.js`.
 *
 * @module blocos_inicio
 */
import { ctx } from "./context.js";
import { LOCALE, LOCALE_NUMEROS, plural, t, tServidor } from "./idioma.js";
import { ehDeInventario } from "./niveis.js";
import { cartaoInventario, painelAtencao, painelAtividade, painelGestao, resolver } from "./pecas_inicio.js";
import { ROTULO_INVENTARIO, state } from "./state.js";
import { STATUS_LABEL, el, fmtDate, fmtMoney, fmtMoneyCurto, icon } from "./ui.js";
import { abrirMonitoramentoImpressora, corDoToner } from "./views/monitor_impressoras.js";

const inteiro = new Intl.NumberFormat(LOCALE_NUMEROS);
const FATIAS = 6;

export const FORMATOS = {
  numero: t("Número"), barras: t("Barras"), rosca: t("Rosca"), lista: t("Lista"), linha: t("Linha"),
  tabela: t("Tabela"), resumo: t("Resumo"), semana: t("Próximos 7 dias"), cartoes: t("Cartões"), toner: t("Só o toner"), alertas: t("Toner acabando"),
};
export const SEPARAR = {
  inventario: t("Inventário"), status: t("Situação"), departamento: t("Departamento"), planta: t("Planta"), categoria: t("Categoria"),
};
const MOSTRAR = {
  toner: t("Toner por cor"), situacao: t("Situação (online)"), acaba: t("Quando acaba"), local: t("Local"),
  paginas: t("Páginas em 30 dias"), contador: t("Contador"), modelo: t("Modelo"), endereco: t("Endereço IP"),
};
export const TAMANHOS = { pequeno: [t("Pequeno"), 3, 2], medio: [t("Médio"), 4, 3], grande: [t("Grande"), 6, 4], toda: [t("Largura toda"), 12, 4] };
export const GRUPOS = { inventarios: t("Inventários"), dia: t("Dia a dia"), impressao: t("Impressão"), custos: t("Custos") };

/**
 * `pede`: as opções que o bloco oferece. `campos` e `padrao`: o que dá para
 * mostrar de cada item e o que já vem marcado. `quais`: os filtros além de "Todos".
 * `soAlerta`: formatos que nascem mostrando só o que pede ação.
 */
export const TIPOS = {
  impressoras: { nome: t("Impressoras"), sobre: t("Toner, situação e quando acaba"), grupo: "impressao", icone: "printerMonitor", tamanho: [8, 4],
    formatos: ["cartoes", "lista", "toner", "alertas", "numero"], quais: { alerta: t("Só com alerta"), escolhidas: t("Eu escolho") },
    campos: MOSTRAR, padrao: ["toner", "situacao", "acaba", "local"], pede: ["quais", "mostrar", "limite"], destino: "monitor", desenhar: impressoras },
  equipamentos: { nome: t("Equipamentos"), sobre: t("Total, por situação ou departamento"), grupo: "inventarios", icone: "ativos", tamanho: [4, 3],
    formatos: ["rosca", "barras", "lista", "numero"], pede: ["inventario", "separar"], destino: "ativos", desenhar: (d, o) => separado(d, o, inteiro.format, t("no total")) },
  atencao: { nome: t("Precisa da sua atenção"), sobre: t("As pendências, com o botão para resolver"), grupo: "dia", icone: "alerta", tamanho: [7, 5],
    pede: ["inventario"], destino: "avisos", desenhar: d => painelAtencao(d, true) },
  inventario: { nome: t("Cartão do inventário"), sobre: t("Os números e o aviso de um inventário"), grupo: "inventarios", icone: "notebook", tamanho: [4, 3],
    pede: ["inventario"], obrigatorio: true, destino: "", desenhar: d => cartaoInventario(d.dominio, d) },
  taxa_uso: { nome: t("Taxa de uso"), sobre: t("Quanto está com alguém"), grupo: "inventarios", icone: "graficos", tamanho: [3, 2],
    formatos: ["numero", "barras"], pede: ["inventario"], destino: "ativos", filtro: { status: "em_uso" }, desenhar: taxaDeUso },
  garantias: { nome: t("Garantias vencendo"), sobre: t("Em 30, 60 ou 90 dias"), grupo: "inventarios", icone: "shield", tamanho: [3, 2],
    formatos: ["numero", "lista"], pede: ["inventario", "dias"], dias: 30, destino: "ativos", desenhar: garantias },
  desligamentos: { nome: t("Desligamentos"), sobre: t("Equipamentos para recolher"), grupo: "dia", icone: "porta", tamanho: [3, 2],
    formatos: ["numero", "lista"], pede: [], destino: "desligamentos", desenhar: desligamentos },
  equipamento: { nome: t("Um equipamento"), sobre: t("Situação, garantia e alertas de um só"), grupo: "inventarios", icone: "tela", tamanho: [4, 5],
    campos: { responsavel: t("Com quem está"), local: t("Local"), garantia: t("Garantia"), sistema: t("Sistema"), disco: t("Disco"), memoria: t("Memória"), bateria: t("Bateria"), coleta: t("Última comunicação"), alertas: t("Alertas") },
    padrao: ["responsavel", "local", "garantia", "disco", "alertas"], pede: ["um", "mostrar"], destino: "", desenhar: umEquipamento },
  manutencoes: { nome: t("Manutenções"), sobre: t("Abertas, prazos e custos"), grupo: "dia", icone: "manutencoes", tamanho: [3, 2],
    formatos: ["numero", "lista", "tabela", "barras", "resumo"], nomes: { barras: t("Por fornecedor") }, quais: { alerta: t("Só fora do prazo") },
    campos: { modelo: t("Modelo"), nome: t("Defeito"), fornecedor: t("Fornecedor"), dias: t("Dias úteis"), custo: t("Custo") },
    padrao: ["nome", "fornecedor", "dias"], pede: ["inventario", "quais", "mostrar"], destino: "manutencoes", desenhar: manutencoes },
  emprestimos: { nome: t("Empréstimos"), sobre: t("Com quem está, atrasos e a semana"), grupo: "dia", icone: "loan", tamanho: [5, 4],
    formatos: ["lista", "tabela", "semana", "numero"], quais: { alerta: t("Só atrasados") },
    campos: { modelo: t("Modelo"), pessoa: t("Com quem está"), desde: t("Desde"), volta: t("Devolução"), finalidade: t("Finalidade") },
    padrao: ["pessoa", "volta"], pede: ["inventario", "quais", "mostrar"], destino: "emprestimos", desenhar: emprestimos },
  consumiveis: { nome: t("Consumíveis"), sobre: t("Estoque, duração e o que comprar"), grupo: "dia", icone: "produtos", tamanho: [5, 4],
    formatos: ["barras", "lista", "tabela", "numero"], quais: { alerta: t("Só abaixo do mínimo"), escolhidas: t("Eu escolho") }, soAlerta: ["lista"],
    campos: { saldo: t("Em estoque"), minimo: t("Mínimo"), dias: t("Duração"), consumo: t("Uso por mês"), comprar: t("Comprar") },
    padrao: ["saldo", "minimo", "dias", "comprar"], pede: ["inventario", "quais", "mostrar"], destino: "produtos", desenhar: consumiveis },
  transferencias: { nome: t("Transferências"), sobre: t("O que está mudando de planta"), grupo: "dia", icone: "movimentacoes", tamanho: [5, 4],
    formatos: ["lista", "tabela", "barras", "numero"], nomes: { barras: t("Por etapa") }, quais: { alerta: t("Só as que eu decido") },
    campos: { modelo: t("Modelo"), origem: t("Origem"), destino: t("Destino"), etapa: t("Etapa"), pedido_por: t("Pedido por"), quando: t("Data") },
    padrao: ["origem", "destino", "etapa"], pede: ["inventario", "quais", "mostrar"], destino: "movimentacoes", desenhar: transferencias },
  contagens: { nome: t("Contagens"), sobre: t("Andamento, acerto e salas atrasadas"), grupo: "dia", icone: "contagens", tamanho: [5, 3],
    formatos: ["barras", "lista", "numero"], nomes: { barras: t("Em andamento"), lista: t("Salas atrasadas"), numero: t("Taxa de acerto") },
    pede: ["inventario"], destino: "contagens", desenhar: contagens },
  atividade: { nome: t("Atividade recente"), sobre: t("As últimas alterações nos equipamentos"), grupo: "dia", icone: "historico", tamanho: [5, 4],
    pede: ["inventario"], destino: "auditoria", desenhar: d => painelAtividade({ atividade: d.itens }, true) },
  atalhos: { nome: t("Atalhos"), sobre: t("Seus botões de uso rápido"), grupo: "dia", icone: "modulos", tamanho: [4, 2],
    pede: ["atalhos"], destino: "", desenhar: atalhos },
  paginas: { nome: t("Páginas impressas"), sobre: t("Mês a mês"), grupo: "impressao", icone: "print", tamanho: [6, 3],
    formatos: ["linha", "barras", "numero"], pede: ["meses"], destino: "monitor", desenhar: paginas },
  gestao: { nome: t("Gestão"), sobre: t("Valores, contratos e linhas"), grupo: "custos", icone: "relatorios", tamanho: [5, 5],
    pede: [], destino: "relatorios", desenhar: d => painelGestao(d.linhas, true) },
  valor: { nome: t("Valor dos equipamentos"), sobre: t("Total ou por inventário"), grupo: "custos", icone: "wallet", tamanho: [3, 2],
    formatos: ["numero", "barras", "rosca", "lista"], pede: ["inventario", "separar"], destino: "financeiro",
    desenhar: (d, o) => separado(d, o, fmtMoneyCurto, plural(d.quantidade, "{n} equipamento", "{n} equipamentos")) },
  linhas: { nome: t("Linhas de celular"), sobre: t("Custo, com quem está e linhas paradas"), grupo: "custos", icone: "chip", tamanho: [3, 2],
    formatos: ["numero", "lista", "tabela", "barras"], nomes: { barras: t("Por operadora") }, quais: { alerta: t("Só sem ninguém usando") }, soAlerta: ["lista"],
    campos: { operadora: t("Operadora"), plano: t("Plano"), com_quem: t("Com quem está"), departamento: t("Departamento"), aparelho: t("Aparelho"), valor: t("Valor") },
    padrao: ["operadora", "com_quem", "valor"], pede: ["quais", "mostrar"], destino: "linhas", desenhar: linhasDeCelular },
  software: { nome: t("Software e licenças"), sobre: t("Uso, vencimentos e gasto"), grupo: "custos", icone: "software", tamanho: [5, 4],
    formatos: ["barras", "lista", "tabela", "resumo", "numero"], nomes: { barras: t("Uso das licenças"), lista: t("Pendências"), numero: t("Em dia") },
    campos: { fabricante: t("Fabricante"), em_uso: t("Em uso"), licencas: t("Licenças"), validade: t("Validade"), gasto: t("Gasto por ano") },
    padrao: ["em_uso", "licencas", "validade", "gasto"], pede: ["mostrar"], destino: "software", desenhar: software },
  contratos: { nome: t("Contratos"), sobre: t("Custo e vencimentos"), grupo: "custos", icone: "contract", tamanho: [3, 2],
    formatos: ["numero", "lista"], pede: ["dias"], dias: 60, destino: "contratos", desenhar: contratos },
};

export const formatoDe = (b) => b.opcoes.formato || TIPOS[b.tipo].formatos?.[0] || null;
export const nomeDoFormato = (tipo, formato) => TIPOS[tipo].nomes?.[formato] || FORMATOS[formato];
export const camposDe = (b) => b.opcoes.mostrar || TIPOS[b.tipo].padrao || [];
export const quaisDe = (b) => b.opcoes.quais || (TIPOS[b.tipo].soAlerta?.includes(formatoDe(b)) ? "alerta" : "todas");
/** Cabe em meia tela no celular. */
export const ehPequeno = (b) => b.largura <= 4 && formatoDe(b) === "numero";

/** Número cabe em bloco pequeno; gráfico e lista precisam de espaço para serem lidos. */
export const tamanhoPara = (b, formato) => formato === "numero" ? [3, 2]
  : [Math.max({ semana: 8, tabela: 6, resumo: 6 }[formato] || 4, b.largura), Math.max(3, b.altura)];

/** O nome escolhido ou, sem ele, um que diga o que o bloco está mostrando. */
export function nomeDe(b) {
  if (b.nome) return b.nome;
  const { inventario, separar, dias } = b.opcoes;
  const oQue = inventario ? ROTULO_INVENTARIO[inventario] : TIPOS[b.tipo].nome;
  if (b.tipo === "inventario") return ROTULO_INVENTARIO[inventario] || oQue;
  if (b.tipo === "equipamentos") {
    if (formatoDe(b) === "numero") return oQue;
    return { inventario: t("{oque} por inventário", { oque: oQue }), status: t("{oque} por situação", { oque: oQue }),
      departamento: t("{oque} por departamento", { oque: oQue }), planta: t("{oque} por planta", { oque: oQue }),
      categoria: t("{oque} por categoria", { oque: oQue }) }[separar || "inventario"];
  }
  if (b.tipo === "garantias") return t("Garantias em {n} dias", { n: dias || 30 });
  if (b.tipo === "impressoras" && formatoDe(b) === "alertas") return t("Toner acabando");
  if (b.tipo === "impressoras" && formatoDe(b) === "numero") return t("Impressoras online");
  if (b.tipo === "consumiveis" && formatoDe(b) === "numero") return t("Consumíveis abaixo do mínimo");
  if (b.tipo === "linhas" && quaisDe(b) === "alerta" && ["lista", "tabela"].includes(formatoDe(b))) return t("Linhas sem ninguém usando");
  if (b.tipo === "contagens" && formatoDe(b) !== "barras") return { lista: t("Salas sem conferência"), numero: t("Acerto das contagens") }[formatoDe(b)];
  if (b.tipo === "software" && ["lista", "barras", "numero"].includes(formatoDe(b))) return { lista: t("Pendências de software"), barras: t("Uso das licenças"), numero: t("Software em dia") }[formatoDe(b)];
  if (["manutencoes", "transferencias", "linhas"].includes(b.tipo) && formatoDe(b) === "barras") return `${TIPOS[b.tipo].nome} · ${TIPOS[b.tipo].nomes.barras.toLowerCase()}`;
  if (b.tipo === "emprestimos" && formatoDe(b) === "semana") return t("Devoluções da semana");
  if (b.tipo === "contratos" && formatoDe(b) === "lista") return t("Contratos vencendo em {n} dias", { n: dias || 60 });
  return TIPOS[b.tipo].nome;
}

/** O que mostrar ao lado do nome: o inventário, quando o nome não o diz. */
export function complementoDe(b) {
  const { inventario } = b.opcoes;
  return inventario && !b.nome && !["inventario", "equipamentos"].includes(b.tipo) ? ROTULO_INVENTARIO[inventario] : "";
}

/** A tela que o título abre, ou `null`. */
export function destinoDe(b) {
  const chave = b.opcoes.abrir ?? TIPOS[b.tipo].destino;
  return chave && state.podeModulo(chave) ? chave : null;
}

export function abrirDestino(b) {
  const chave = destinoDe(b);
  if (!chave) return;
  const { inventario, dias } = b.opcoes;
  if (chave === TIPOS[b.tipo].destino && chave === "ativos") {
    const filtro = b.tipo === "garantias" && (dias || 30) === 30 ? { garantia: "30_dias" } : TIPOS[b.tipo].filtro;
    if (filtro && inventario) { resolver({ destino: "ativos", dominio: inventario, filtro }); return; }
  }
  if (inventario && ehDeInventario(chave)) ctx.abrirNoInventario(inventario, chave);
  else {
    if (!ehDeInventario(chave)) state.filtroGeral = inventario || null;
    ctx.abrirModulo(chave);
  }
}

export function desenharConteudo(b, dados) {
  if (!dados) return esperando();
  if (dados.sem_acesso) return recado(t("Sua conta não tem acesso a esta informação."));
  if (dados.erro) return recado(t("Não foi possível carregar este bloco agora."));
  return TIPOS[b.tipo].desenhar(dados, { ...b.opcoes, formato: formatoDe(b), mostrar: camposDe(b), quais: quaisDe(b), largura: b.largura });
}

// ---------------------------------------------------------------------------
// Peças
// ---------------------------------------------------------------------------
const recado = (texto) => el("p", { class: "pz-recado" }, texto);

function numero(valor, sub, tom = "") {
  return el("div", { class: "pz-num" }, el("strong", { class: valor.length > 8 ? "longo" : "" }, valor), sub ? el("span", { class: tom }, sub) : null);
}

/** Abre a ficha do equipamento; `null` quando a conta não chega nela. */
const ficha = (i) => (i.ativo_id && state.podeModulo("ativos")
  ? () => { location.hash = `#/ativos?busca=${encodeURIComponent(i.codigo || "")}&destaque=${i.ativo_id}&inventario=${i.dominio}`; } : null);
const nomeQueAbre = (texto, abrir, detalhe) => (abrir
  ? el("button", { type: "button", class: "pz-imp-nome", onclick: abrir }, el("b", {}, texto), detalhe ? el("small", {}, detalhe) : null)
  : el("span", {}, el("b", {}, texto), detalhe ? el("small", {}, detalhe) : null));

/** `colunas`: `{ chave: item => texto | [texto, tom] }`, na ordem de `campos`. */
function tabela(tipo, itens, o, primeira, nome, colunas, vazio) {
  if (!itens.length) return recado(vazio);
  const chaves = Object.keys(TIPOS[tipo].campos).filter(c => o.mostrar.includes(c));
  return el("table", { class: "pz-tabela" },
    el("thead", {}, el("tr", {}, el("th", {}, primeira), ...chaves.map(c => el("th", {}, TIPOS[tipo].campos[c])))),
    el("tbody", {}, ...itens.map(i => el("tr", {}, el("td", {}, nomeQueAbre(nome(i), ficha(i))),
      ...chaves.map(c => { const [texto, tom] = [colunas[c](i)].flat(); return el("td", {}, tom ? el("span", { class: `pz-baixo ${tom}` }, texto) : texto || "—"); })))));
}

/** Números com nome embaixo: `[rótulo, valor, tom]`. */
const quadro = (itens) => el("div", { class: "pz-resumo" }, ...itens.map(([rotulo, valor, tom]) => el("div", {}, el("strong", { class: tom || "" }, valor), el("span", {}, rotulo))));
const esperando = () => el("div", { class: "pz-espera", "aria-busy": "true" }, el("span", { class: "skeleton" }), el("span", { class: "skeleton" }));
const dia = (iso) => (iso ? fmtDate(`${iso.slice(0, 10)}T12:00`) : null);

/** Linhas de texto: `[texto, valor, tom, detalhe, abrir]`. */
function lista(linhas, vazio) {
  if (!linhas.length) return recado(vazio);
  return el("ul", { class: "pz-lista" }, ...linhas.map(([texto, valor, tom, detalhe, abrir]) =>
    el("li", {}, abrir ? nomeQueAbre(texto, abrir, detalhe) : el("span", {}, texto, detalhe ? el("small", {}, detalhe) : null), el("b", { class: tom || "" }, valor))));
}

function barras(itens, vazio) {
  if (!itens.length) return recado(vazio);
  const maximo = Math.max(1, ...itens.map(i => i.maximo ?? i.valor));
  return el("ul", { class: "pz-barras" }, ...itens.map(i => el("li", { title: `${i.nome}: ${i.texto}` },
    el("span", {}, i.nome),
    el("span", { class: "pz-trilho" + (i.maximo ? " cheio" : ""), "aria-hidden": "true" },
      i.valor ? el("i", { class: i.classe || "", style: `width:${Math.min(100, 100 * i.valor / (i.maximo || maximo))}%` }) : null),
    el("b", { class: i.tom || "" }, i.texto))));
}

const SVG = "http://www.w3.org/2000/svg";
function svg(tag, atributos, ...filhos) {
  const no = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(atributos)) no.setAttribute(k, v);
  no.append(...filhos.filter(Boolean));
  return no;
}
const dica = (texto) => svg("title", {}, texto);

function rosca(itens, centro, legendaCentro) {
  const total = itens.reduce((s, i) => s + i.valor, 0);
  if (!total) return recado(t("Nada para mostrar ainda."));
  const R = 44;
  const volta = 2 * Math.PI * R;
  // O vão entre as fatias só existe quando há mais de uma.
  const vao = itens.filter(i => i.valor).length > 1 ? 2.5 : 0;
  let inicio = 0;
  const arcos = itens.filter(i => i.valor).map(i => {
    const tamanho = i.valor / total * volta;
    const arco = svg("circle", { r: R, cx: 60, cy: 60, class: i.classe, "stroke-dasharray": `${Math.max(tamanho - vao, 1)} ${volta}`,
      "stroke-dashoffset": -inicio, transform: "rotate(-90 60 60)" }, dica(`${i.nome}: ${i.texto} (${Math.round(100 * i.valor / total)}%)`));
    inicio += tamanho;
    return arco;
  });
  return el("div", { class: "pz-rosca" },
    svg("svg", { viewBox: "0 0 120 120", role: "img", "aria-label": itens.map(i => `${i.nome}: ${i.texto}`).join(", ") }, ...arcos,
      svg("text", { x: 60, y: 63, class: "pz-rosca-n" + (centro.length > 5 ? " longo" : "") }, centro), svg("text", { x: 60, y: 77, class: "pz-rosca-s" }, legendaCentro)),
    el("ul", {}, ...itens.map(i => el("li", {}, el("i", { class: i.classe }), el("span", {}, i.nome), el("b", {}, i.texto)))));
}

const mesCurto = (mes) => new Date(`${mes}-15T12:00`).toLocaleDateString(LOCALE, { month: "short" }).replace(".", "");

/** `largura`: colunas do bloco. O desenho acompanha, para a letra não crescer junto. */
function linha(meses, largura) {
  const L = matchMedia("(max-width: 768px)").matches ? 420 : Math.max(420, largura * 95), A = 150, topo = 24, base = A - 24;
  const maximo = Math.max(1, ...meses.map(m => m.paginas || 0));
  const x = (i) => 26 + i * (L - 52) / Math.max(1, meses.length - 1);
  const y = (n) => base - n / maximo * (base - topo);
  // Mês sem leitura interrompe a linha: não é mês com zero página.
  const trechos = [];
  let atual = null;
  meses.forEach((m, i) => {
    if (m.paginas == null) { atual = null; return; }
    if (!atual) trechos.push(atual = []);
    atual.push(`${x(i)},${y(m.paginas)}`);
  });
  const maior = meses.findIndex(m => m.paginas === maximo);
  const ultimo = meses.findLastIndex(m => m.paginas != null);
  return el("div", { class: "pz-linha" }, svg("svg", { viewBox: `0 0 ${L} ${A}`, role: "img",
    "aria-label": meses.map(m => `${mesCurto(m.mes)}: ${m.paginas == null ? "—" : inteiro.format(m.paginas)}`).join(", ") },
  svg("line", { x1: 14, x2: L - 14, y1: base, y2: base, class: "pz-eixo" }),
  ...trechos.map(p => svg("polyline", { points: p.join(" ") })),
  ...meses.flatMap((m, i) => [
    m.paginas == null ? null : svg("circle", { cx: x(i), cy: y(m.paginas), r: 4 }),
    m.paginas != null && (i === ultimo || i === maior) ? svg("text", { x: x(i), y: y(m.paginas) - 10, class: "forte" }, inteiro.format(m.paginas)) : null,
    svg("text", { x: x(i), y: A - 6 }, mesCurto(m.mes)),
    svg("rect", { x: x(i) - 20, y: 0, width: 40, height: A, class: "pz-alvo" },
      dica(`${mesCurto(m.mes)}: ${m.paginas == null ? t("sem leitura") : plural(m.paginas, "{n} página", "{n} páginas")}`)),
  ])));
}

// ---------------------------------------------------------------------------
// Conteúdo de cada bloco
// ---------------------------------------------------------------------------
function separado(d, o, formatar, sub) {
  const por = o.separar || "inventario";
  if (o.formato === "numero") return numero(formatar(d.total), o.inventario || por !== "inventario" || d.grupos.length < 2 ? sub
    : plural(d.grupos.length, "em {n} inventário", "em {n} inventários"));
  const nomear = (g) => (por === "inventario" ? ROTULO_INVENTARIO[g.chave] : por === "status" ? STATUS_LABEL[g.chave] || g.chave
    : g.nome || { departamento: t("Sem departamento"), planta: t("Sem planta"), categoria: t("Sem categoria") }[por]);
  let itens = d.grupos.map((g, i) => ({ nome: nomear(g), valor: g.valor, texto: formatar(g.valor),
    classe: por === "inventario" ? `pz-c-${g.chave}` : por === "status" ? `pz-s-${g.chave}` : `pz-f${i + 1}` }));
  if (o.formato === "lista") return lista(itens.map(i => [i.nome, i.texto]), t("Nada para mostrar ainda."));
  if (o.formato === "barras") return barras(itens.map(i => (por === "inventario" ? i : { ...i, classe: o.inventario ? `pz-c-${o.inventario}` : "" })), t("Nada para mostrar ainda."));
  if (itens.length > FATIAS) {
    // Cor demais não se distingue: o resto vira uma fatia só, cinza.
    const resto = itens.slice(FATIAS - 1).reduce((s, i) => s + i.valor, 0);
    itens = [...itens.slice(0, FATIAS - 1), { nome: t("Outros"), valor: resto, texto: formatar(resto), classe: "pz-f-outros" }];
  }
  return rosca(itens, formatar(d.total).replace(/^R\$\s*/, ""), formatar === fmtMoneyCurto ? "R$" : t("no total"));
}

function taxaDeUso(d, o) {
  const pct = (g) => Math.round(100 * g.uso / g.total);
  if (!d.total) return recado(t("Nada para mostrar ainda."));
  if (o.formato === "barras") return barras(d.grupos.map(g => ({ nome: ROTULO_INVENTARIO[g.chave], valor: pct(g), maximo: 100, texto: `${pct(g)}%`, classe: `pz-c-${g.chave}` })));
  return numero(`${pct(d)}%`, t("{uso} de {total} em uso", { uso: inteiro.format(d.uso), total: inteiro.format(d.total) }));
}

function garantias(d, o) {
  if (o.formato === "lista") return lista(d.itens.map(i => [i.codigo, fmtDate(`${i.data}T12:00`), "", i.nome]), t("Nenhuma garantia vencendo."));
  return numero(inteiro.format(d.total), !d.total ? t("nenhuma vencendo") : d.maior.nome ? t("Mais: {nome} ({n})", { nome: d.maior.nome, n: d.maior.quantidade }) : "", d.total ? "aviso" : "ok");
}

function desligamentos(d, o) {
  if (o.formato === "lista") return lista(d.itens.map(i => [i.nome, plural(i.faltam, "{n} item", "{n} itens"), i.faltam ? "erro" : "", i.data ? t("saída em {data}", { data: fmtDate(i.data) }) : ""]),
    t("Ninguém saindo com equipamento."));
  return numero(inteiro.format(d.total), d.total ? plural(d.total, "pessoa com equipamento para recolher", "pessoas com equipamento para recolher") : t("nada para recolher"), d.total ? "erro" : "ok");
}

function manutencoes(d, o) {
  const dias = (i) => (i.dias ? plural(i.dias, "{n} dia útil", "{n} dias úteis") : t("hoje"));
  const vazio = o.quais === "alerta" ? t("Nenhuma manutenção fora do prazo.") : t("Nenhuma manutenção aberta.");
  if (o.formato === "tabela") return tabela("manutencoes", d.itens, o, t("Equipamento"), i => i.codigo || i.os, {
    modelo: i => i.modelo, nome: i => i.nome, fornecedor: i => i.fornecedor || t("Equipe interna"), dias: i => [inteiro.format(i.dias), i.fora_prazo ? "erro" : ""],
    custo: i => (i.custo == null ? "—" : i.orcamento_pendente ? [`${fmtMoney(i.custo)} · ${t("a aprovar")}`, "aviso"] : fmtMoney(i.custo)) }, vazio);
  if (o.formato === "barras") return !d.grupos ? esperando() : barras(d.grupos.map(g => ({ nome: g.nome || t("Equipe interna"), valor: g.valor, texto: inteiro.format(g.valor) })), t("Nenhuma manutenção aberta."));
  if (o.formato === "resumo") {
    const r = d.resumo;
    return !r ? esperando() : quadro([[t("abertas"), inteiro.format(r.abertas)], [t("fora do prazo"), inteiro.format(r.fora_prazo), r.fora_prazo ? "erro" : ""],
      [t("orçamentos a aprovar"), inteiro.format(r.orcamentos_pendentes), r.orcamentos_pendentes ? "aviso" : ""], [t("gasto no mês"), fmtMoneyCurto(r.custo_mes)],
      [t("tempo médio de reparo"), r.tempo_medio_dias == null ? "—" : plural(r.tempo_medio_dias, "{n} dia", "{n} dias")], [t("evitado pela garantia"), fmtMoneyCurto(r.evitado_garantia_mes)]]);
  }
  if (o.formato === "lista") return lista(d.itens.map(i => [`${i.os} · ${i.codigo || "—"}`, dias(i), i.fora_prazo ? "erro" : "", i.nome, ficha(i)]), vazio);
  return numero(inteiro.format(d.total), d.fora_prazo ? t("{n} fora do prazo", { n: d.fora_prazo }) : d.total ? t("todas no prazo") : t("nenhuma aberta"), d.fora_prazo ? "erro" : "ok");
}

function emprestimos(d, o) {
  const atraso = (i) => plural(i.atraso, "{n} dia de atraso", "{n} dias de atraso");
  const vazio = o.quais === "alerta" ? t("Nenhum empréstimo atrasado.") : t("Nada emprestado agora.");
  if (o.formato === "tabela") return tabela("emprestimos", d.itens, o, t("Equipamento"), i => i.codigo || "—", {
    modelo: i => i.modelo, pessoa: i => i.pessoa, desde: i => dia(i.desde), finalidade: i => i.finalidade,
    volta: i => (i.atraso ? [atraso(i), "erro"] : dia(i.volta) || t("sem data")) }, vazio);
  if (o.formato === "semana") return semana(d);
  if (o.formato === "lista") return lista(d.itens.map(i => [i.codigo || "—", i.atraso ? atraso(i)
    : i.volta ? t("volta em {data}", { data: dia(i.volta) }) : t("sem data"), i.atraso ? "erro" : "", i.pessoa, ficha(i)]), vazio);
  return numero(inteiro.format(d.total), d.atrasados ? plural(d.atrasados, "{n} atrasado", "{n} atrasados") : d.total ? t("todos no prazo") : t("nada emprestado"), d.atrasados ? "erro" : "ok");
}

/** O que volta em cada um dos próximos 7 dias. */
function semana(d) {
  if (!d.hoje) return esperando();
  const item = (i) => { const abrir = ficha(i); const texto = [el("b", {}, i.codigo || "—"), el("small", {}, i.pessoa)];
    return abrir ? el("button", { type: "button", onclick: abrir }, ...texto) : el("span", {}, ...texto); };
  const dias = Array.from({ length: 7 }, (_, n) => { const x = new Date(`${d.hoje}T12:00`); x.setDate(x.getDate() + n); return x; });
  const chave = (x) => `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
  const atrasados = d.itens.filter(i => i.atraso);
  return el("div", { class: "pz-dias" },
    atrasados.length ? el("section", { class: "atrasado" }, el("h3", {}, t("Atrasados")), ...atrasados.map(item)) : null,
    ...dias.map((x, n) => { const voltam = d.itens.filter(i => !i.atraso && i.volta === chave(x));
      return el("section", { class: n ? "" : "hoje" }, el("h3", {}, n ? x.toLocaleDateString(LOCALE, { weekday: "short", day: "numeric" }).replace(".", "") : t("Hoje")),
        ...(voltam.length ? voltam.map(item) : [el("small", { class: "pz-sem" }, "—")])); }));
}

function consumiveis(d, o) {
  const vazio = o.quais === "alerta" ? t("Nada abaixo do mínimo.") : o.quais === "escolhidas" ? t("Escolha os consumíveis em Configurar.") : t("Nenhum consumível cadastrado.");
  const dura = (i) => (i.dias == null ? t("sem uso recente") : i.dias < 1 ? t("acaba hoje") : plural(i.dias, "~{n} dia", "~{n} dias"));
  if (o.formato === "numero") return numero(inteiro.format(d.abaixo), d.abaixo ? plural(d.abaixo, "precisa de reposição", "precisam de reposição") : t("tudo acima do mínimo"), d.abaixo ? "aviso" : "ok");
  if (o.formato === "tabela") return tabela("consumiveis", d.itens, o, t("Item"), i => i.nome, {
    saldo: i => [inteiro.format(i.saldo), i.baixo ? "erro" : ""], minimo: i => inteiro.format(i.minimo), dias: dura, consumo: i => inteiro.format(i.consumo),
    comprar: i => (!i.comprar ? "—" : inteiro.format(i.comprar) + (i.valor_compra ? ` · ${fmtMoneyCurto(i.valor_compra)}` : "")) }, vazio);
  if (o.formato === "lista") return lista(d.itens.map(i => [i.nome, t("{n} em estoque", { n: i.saldo }), i.baixo ? "erro" : "", t("mínimo {n}", { n: i.minimo })]), vazio);
  // A barra cheia é três vezes o mínimo: dá para ver a folga de cada item.
  return barras(d.itens.map(i => ({ nome: i.nome, valor: Math.max(0, i.saldo), maximo: Math.max(3 * i.minimo, i.saldo, 1), texto: `${i.saldo} · ${t("mín. {n}", { n: i.minimo })}`,
    classe: i.baixo ? "pz-erro" : "", tom: i.baixo ? "erro" : "" })), vazio);
}

function linhasDeCelular(d, o) {
  const vazio = o.quais === "alerta" ? t("Nenhuma linha parada.") : t("Nenhuma linha cadastrada.");
  const valor = (i) => (i.valor == null ? "—" : fmtMoney(i.valor));
  if (o.formato === "tabela") return tabela("linhas", d.itens, o, t("Linha"), i => i.numero, {
    operadora: i => i.operadora, plano: i => i.plano, com_quem: i => (i.em_uso ? i.com_quem : [t("sem ninguém"), "aviso"]), departamento: i => i.departamento, aparelho: i => i.aparelho, valor }, vazio);
  if (o.formato === "barras") return !d.grupos ? esperando() : barras(d.grupos.map(g => ({ nome: g.nome || t("Sem operadora"), valor: g.valor, texto: `${fmtMoneyCurto(g.valor)} · ${plural(g.linhas, "{n} linha", "{n} linhas")}`, classe: "pz-c-smartphone" })), vazio);
  if (o.formato === "lista") return lista(d.itens.map(i => [i.numero, valor(i), "", [i.operadora, i.com_quem].filter(Boolean).join(" · ")]), vazio);
  return numero(fmtMoneyCurto(d.custo), d.sem_uso ? plural(d.sem_uso, "{n} linha sem ninguém usando", "{n} linhas sem ninguém usando") : plural(d.total, "{n} linha, em uso", "{n} linhas, todas em uso"), d.sem_uso ? "aviso" : "ok");
}

const ETAPAS = { aguardando_destino: t("Esperando quem recebe"), aguardando_admin: t("Esperando o administrador"), aprovada: t("Esperando envio"), em_transito: t("A caminho") };

function transferencias(d, o) {
  const vazio = o.quais === "alerta" ? t("Nada esperando a sua decisão.") : t("Nenhuma transferência em andamento.");
  const etapa = (i) => [ETAPAS[i.etapa], i.decidir ? "aviso" : ""];
  if (o.formato === "tabela") return tabela("transferencias", d.itens, o, t("Equipamento"), i => i.codigo || "—", {
    modelo: i => i.modelo, origem: i => i.origem, destino: i => i.destino, etapa, pedido_por: i => i.pedido_por, quando: i => dia(i.quando) }, vazio);
  if (o.formato === "barras") return barras(d.etapas.map(e => ({ nome: ETAPAS[e.chave], valor: e.valor, texto: inteiro.format(e.valor) })), t("Nenhuma transferência em andamento."));
  if (o.formato === "lista") return lista(d.itens.map(i => [i.codigo || "—", ...etapa(i), `${i.origem || "—"} → ${i.destino || "—"}`, ficha(i)]), vazio);
  return numero(inteiro.format(d.total), d.decidir ? plural(d.decidir, "{n} espera a sua decisão", "{n} esperam a sua decisão") : d.total ? t("em andamento") : t("nenhuma em andamento"), d.decidir ? "aviso" : "ok");
}

function contagens(d, o) {
  if (o.formato === "numero") return d.acuracidade == null ? numero("—", t("nenhuma contagem aprovada em 90 dias"))
    : numero(`${inteiro.format(d.acuracidade)}%`, t("dos equipamentos achados no lugar certo"), d.acuracidade >= 95 ? "ok" : "aviso");
  if (o.formato === "lista") return lista(d.salas.map(s => [s.nome, s.dias == null ? t("nunca conferida") : plural(s.dias, "há {n} dia", "há {n} dias"), s.dias == null ? "erro" : "aviso",
    [state.plantaAtiva ? null : s.planta, plural(s.ativos, "{n} equipamento", "{n} equipamentos")].filter(Boolean).join(" · ")]), t("Todas as salas em dia."));
  return barras(d.itens.map(i => ({ nome: i.nome, valor: i.conferidos, maximo: Math.max(1, i.esperados), tom: i.divergencias ? "aviso" : "",
    texto: i.status === "aberta" && i.agendada_para && !i.conferidos ? dia(i.agendada_para) : i.status === "finalizada" ? t("a aprovar") : t("{n} de {total}", { n: i.conferidos, total: i.esperados }) })), t("Nenhuma contagem em andamento."));
}

function software(d, o) {
  if (o.formato === "numero") return d.indice.pct == null ? numero("—", t("nenhum software cadastrado"))
    : numero(`${d.indice.pct}%`, t("{n} de {total} em dia", { n: d.indice.em_dia, total: d.indice.total }), d.indice.pct === 100 ? "ok" : "aviso");
  if (o.formato === "resumo") return quadro([[t("softwares em dia"), d.indice.pct == null ? "—" : `${d.indice.pct}%`, d.indice.pct != null && d.indice.pct < 100 ? "aviso" : ""], [t("licenças"), inteiro.format(d.licencas)],
    [t("gasto por ano"), fmtMoneyCurto(d.gasto)], [t("pago sem uso"), fmtMoneyCurto(d.ocioso), d.ocioso ? "aviso" : ""]]);
  if (o.formato === "lista") return !d.riscos.length ? recado(t("Nenhuma pendência de software."))
    : el("ul", { class: "pz-avisos" }, ...d.riscos.map(r => el("li", { class: r.nivel }, el("b", {}, tServidor(r.titulo)), el("small", {}, tServidor(r.detalhe)))));
  const vazio = t("Nenhuma licença cadastrada.");
  if (o.formato === "tabela") return tabela("software", d.itens, o, t("Software"), i => i.nome, {
    fabricante: i => i.fabricante, em_uso: i => [inteiro.format(i.em_uso), i.em_uso > i.licencas ? "erro" : ""], licencas: i => inteiro.format(i.licencas),
    validade: i => (i.vencida ? [t("vencida"), "erro"] : dia(i.validade) || t("não vence")), gasto: i => (i.gasto ? fmtMoneyCurto(i.gasto) : "—") }, vazio);
  return barras(d.itens.map(i => ({ nome: i.nome, valor: i.em_uso, maximo: Math.max(1, i.licencas), texto: t("{n} de {total}", { n: i.em_uso, total: i.licencas }),
    classe: i.em_uso > i.licencas || i.vencida ? "pz-erro" : "", tom: i.em_uso > i.licencas || i.vencida ? "erro" : "" })), vazio);
}

const TOM_STATUS = { em_uso: "ok", manutencao: "aviso", emprestado: "aviso", descartado: "erro" };

function umEquipamento(d, o) {
  if (d.escolher) return recado(t("Escolha o equipamento em Configurar."));
  if (d.fora) return recado(t("Equipamento não encontrado nesta planta."));
  const a = d.agente || {};
  const uso = a.disco_uso_pct == null ? null : Math.round(a.disco_uso_pct);
  const g = d.garantia;
  const quando = a.coletado_em ? new Date(a.coletado_em).toLocaleString(LOCALE, { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : null;
  const linhas = {
    responsavel: () => [d.responsavel || t("ninguém"), d.departamento],
    local: () => [d.local || "—"],
    garantia: () => (!g ? [t("não informada")] : [g.dias < 0 ? t("vencida em {data}", { data: dia(g.fim) }) : dia(g.fim), null, g.dias < 0 ? "erro" : g.dias <= 30 ? "aviso" : ""]),
    sistema: () => (a.sistema ? [a.sistema] : null),
    disco: () => (uso == null && !a.disco_gb ? null : [uso == null ? `${inteiro.format(a.disco_gb)} GB` : t("{n}% usado", { n: uso }), uso != null && a.disco_gb ? `${inteiro.format(a.disco_gb)} GB` : null, uso >= 90 ? "erro" : uso >= 75 ? "aviso" : ""]),
    memoria: () => (a.memoria_gb ? [`${inteiro.format(a.memoria_gb)} GB`] : null),
    bateria: () => (a.bateria_saude_pct == null ? null : [t("{n}% da capacidade", { n: Math.round(a.bateria_saude_pct) }), null, a.bateria_saude_pct < 60 ? "aviso" : ""]),
    coleta: () => (quando ? [quando, null, a.online ? "" : "aviso"] : null),
  };
  const campos = TIPOS.equipamento.campos;
  const partes = Object.keys(linhas).filter(c => o.mostrar.includes(c)).map(c => [c, linhas[c]()]).filter(([, v]) => v);
  return el("div", { class: "pz-um" },
    el("div", { class: "pz-um-topo" }, nomeQueAbre(d.codigo || "—", ficha(d), [d.modelo, d.categoria].filter(Boolean).join(" · ")),
      el("span", { class: `badge mon-badge ${TOM_STATUS[d.status] || "info"}` }, el("span", { class: "dot" }), STATUS_LABEL[d.status] || d.status)),
    partes.length ? el("dl", {}, ...partes.map(([c, [valor, detalhe, tom]]) => el("div", {}, el("dt", {}, campos[c]), el("dd", {}, el("b", { class: tom || "" }, valor), detalhe ? el("small", {}, detalhe) : null)))) : null,
    !o.mostrar.includes("alertas") ? null : d.alertas.length
      ? el("ul", { class: "pz-avisos" }, ...d.alertas.map(x => el("li", { class: x.nivel }, el("b", {}, tServidor(x.titulo)), el("small", {}, tServidor(x.detalhe)))))
      : el("p", { class: "pz-sem" }, t("Nenhum alerta")));
}

function contratos(d, o) {
  const vencendo = d.vencendo ? t("{n} vencendo em {dias} dias", { n: d.vencendo, dias: o.dias || 60 }) : t("nenhum vencendo");
  if (o.formato === "lista") return lista(d.itens.map(i => [i.numero, fmtDate(`${i.data}T12:00`), "", i.nome]), t("Nenhum contrato vencendo."));
  return d.custo == null ? numero(inteiro.format(d.total), vencendo, d.vencendo ? "aviso" : "ok")
    : numero(fmtMoneyCurto(d.custo), t("por mês") + " · " + vencendo, d.vencendo ? "aviso" : "");
}

function paginas(d, o) {
  if (o.formato === "numero") {
    const v = d.variacao;
    return numero(inteiro.format(d.mes), v == null ? t("neste mês") : v === 0 ? t("igual ao mês passado")
      : v > 0 ? t("{n}% a mais que no mês passado", { n: inteiro.format(v) }) : t("{n}% a menos que no mês passado", { n: inteiro.format(-v) }));
  }
  if (!d.meses.some(m => m.paginas != null)) return recado(t("Ainda não há leituras do contador."));
  if (o.formato === "linha") return linha(d.meses, o.largura);
  return barras(d.meses.map(m => ({ nome: mesCurto(m.mes), valor: m.paginas || 0, texto: m.paginas == null ? "—" : inteiro.format(m.paginas), classe: "pz-c-impressora" })));
}

function atalhos(d, o) {
  const chaves = (o.atalhos || []).filter(c => ctx.modulos[c] && state.podeModulo(c));
  if (!chaves.length) return recado(t("Escolha os atalhos em Configurar."));
  return el("div", { class: "pz-atalhos" }, ...chaves.map(c => el("button", { type: "button", onclick: () => ctx.abrirModulo(c) },
    el("span", { html: icon(ctx.modulos[c].icone, 22) }), ctx.modulos[c].rotulo)));
}

// ---------------------------------------------------------------------------
// Impressoras
// ---------------------------------------------------------------------------
const SITUACAO = { online: ["ok", t("Online")], sem_resposta: ["erro", t("Sem resposta")], falha_na_consulta: ["aviso", t("Falha SNMP")],
  indisponivel: ["aviso", t("Falha SNMP")], sem_endereco: ["info", t("Sem IP")] };

function impressoras(d, o) {
  const limite = o.limite || 25;
  const mostrar = new Set(o.mostrar);
  const tom = (pct) => (pct == null ? "" : pct <= limite / 2 ? "erro" : pct <= limite ? "aviso" : "");
  const abrir = (i) => abrirMonitoramentoImpressora(i.ativo_id, i.nome);
  const ordem = { C: 0, M: 1, Y: 2, K: 3 };
  const toner = (i) => i.toner.map(s => ({ ...s, ...corDoToner(s.nome) })).sort((a, b) => (ordem[a.letra] ?? 9) - (ordem[b.letra] ?? 9));
  const nomeToner = (s) => ({ C: t("Ciano"), M: t("Magenta"), Y: t("Amarelo"), K: t("Preto") }[s.letra] || s.nome || t("Toner"));
  const acaba = (s) => (s.dias < 1 ? t("acaba hoje") : plural(s.dias, "acaba em ~{n} dia", "acaba em ~{n} dias"));
  const menor = (i) => i.toner.filter(s => s.percentual != null).sort((a, b) => a.percentual - b.percentual)[0];
  const situacao = (i) => { const [cor, rotulo] = SITUACAO[i.comunicacao] || ["info", t("Aguardando")];
    return el("span", { class: `badge mon-badge ${cor}` }, el("span", { class: "dot" }), rotulo); };
  const semNivel = (i) => el("span", { class: "pz-sem" }, i.comunicacao === "sem_endereco" ? t("sem IP cadastrado") : t("sem leitura do toner"));
  const onde = (i) => [i.planta && !state.plantaAtiva ? i.planta : null, i.local].filter(Boolean).join(" · ");
  const niveis = (i) => { const l = toner(i); return !l.length ? semNivel(i) : el("div", { class: "pz-toner" }, ...l.map(s => el("div", { title: s.nome || "" },
    el("span", {}, s.letra || (s.nome || "?").slice(0, 1).toUpperCase()),
    el("span", { class: "pz-trilho" }, s.percentual == null ? null : el("i", { class: s.letra === "K" ? "pz-preto" : "", style: `width:${s.percentual}%` + (s.cor && s.letra !== "K" ? `;background:${s.cor}` : "") })),
    el("b", { class: tom(s.percentual) }, s.percentual == null ? "—" : `${Math.round(s.percentual)}%`)))); };
  const botao = (i, classe, ...filhos) => el("button", { type: "button", class: classe, onclick: () => abrir(i) }, ...filhos);

  if (o.formato === "numero") return numero(t("{n} de {total}", { n: d.online, total: d.vigiadas }), !d.vigiadas ? t("nenhuma com IP cadastrado")
    : d.online < d.vigiadas ? plural(d.vigiadas - d.online, "{n} sem resposta", "{n} sem resposta") : t("todas respondendo"), d.online < d.vigiadas ? "erro" : "ok");

  const itens = [...d.itens].sort((a, b) => (menor(a)?.percentual ?? 101) - (menor(b)?.percentual ?? 101));
  if (!itens.length) return recado(o.quais === "alerta" ? t("Nenhuma impressora com alerta.") : o.quais === "escolhidas" ? t("Escolha as impressoras em Configurar.") : t("Nenhuma impressora cadastrada."));

  if (o.formato === "alertas") {
    const baixos = itens.flatMap(i => toner(i).filter(s => s.percentual != null && s.percentual <= limite).map(s => [i, s])).sort((a, b) => a[1].percentual - b[1].percentual);
    if (!baixos.length) return recado(t("Nenhum toner abaixo de {n}%.", { n: limite }));
    return el("div", { class: "pz-linhas" }, ...baixos.map(([i, s]) => botao(i, "pz-imp-linha",
      el("span", {}, el("b", {}, i.nome), onde(i) ? el("small", {}, onde(i)) : null),
      el("span", { class: tom(s.percentual) }, `${nomeToner(s)} ${Math.round(s.percentual)}%`, s.dias == null ? null : el("small", {}, acaba(s))))));
  }
  if (o.formato === "lista") {
    const cab = [t("Impressora"), mostrar.has("situacao") && t("Situação"), mostrar.has("toner") && t("Toner"), mostrar.has("acaba") && t("Mais baixo"), mostrar.has("paginas") && t("30 dias"),
      mostrar.has("contador") && t("Contador"), mostrar.has("endereco") && t("Endereço IP")].filter(Boolean);
    return el("table", { class: "pz-tabela" }, el("thead", {}, el("tr", {}, ...cab.map(c => el("th", {}, c)))),
      el("tbody", {}, ...itens.map(i => { const m = menor(i); return el("tr", {},
        el("td", {}, botao(i, "pz-imp-nome", el("b", {}, i.nome), el("small", {}, [mostrar.has("local") && onde(i), mostrar.has("modelo") && i.modelo].filter(Boolean).join(" · ")))),
        mostrar.has("situacao") ? el("td", {}, situacao(i)) : null,
        mostrar.has("toner") ? el("td", {}, i.toner.length ? el("span", { class: "pz-cores" }, ...toner(i).map(s => el("span", { title: `${nomeToner(s)}: ${s.percentual == null ? "—" : Math.round(s.percentual) + "%"}` },
          el("i", { class: s.letra === "K" ? "pz-preto" : "", style: `height:${s.percentual || 0}%` + (s.cor && s.letra !== "K" ? `;background:${s.cor}` : "") })))) : "—") : null,
        mostrar.has("acaba") ? el("td", {}, m ? el("span", { class: "pz-baixo " + tom(m.percentual) }, `${nomeToner({ ...m, ...corDoToner(m.nome) })} ${Math.round(m.percentual)}%`, m.dias == null ? null : el("small", {}, acaba(m))) : "—") : null,
        mostrar.has("paginas") ? el("td", {}, i.paginas == null ? "—" : inteiro.format(i.paginas)) : null,
        mostrar.has("contador") ? el("td", {}, i.contador == null ? "—" : inteiro.format(i.contador)) : null,
        mostrar.has("endereco") ? el("td", {}, i.endereco || "—") : null); })));
  }
  const soToner = o.formato === "toner";
  return el("div", { class: "pz-imps" }, ...itens.map(i => {
    const urgente = !soToner && mostrar.has("acaba") ? toner(i).filter(s => s.dias != null && tom(s.percentual)).sort((a, b) => a.dias - b.dias)[0] : null;
    const numeros = soToner ? [] : [mostrar.has("paginas") && [t("30 dias"), i.paginas], mostrar.has("contador") && [t("Contador"), i.contador]].filter(Boolean);
    const sub = soToner ? "" : [mostrar.has("modelo") && i.modelo, mostrar.has("local") && onde(i), mostrar.has("endereco") && i.endereco].filter(Boolean).join(" · ");
    return botao(i, "pz-imp",
      el("span", { class: "pz-imp-topo" }, el("span", {}, el("b", {}, i.nome), sub ? el("small", {}, sub) : null), !soToner && mostrar.has("situacao") ? situacao(i) : null),
      soToner || mostrar.has("toner") ? niveis(i) : null,
      numeros.length ? el("span", { class: "pz-imp-numeros" }, ...numeros.map(([r, n]) => el("span", {}, r, el("b", {}, n == null ? "—" : inteiro.format(n))))) : null,
      urgente ? el("span", { class: "pz-imp-aviso " + tom(urgente.percentual) }, `${nomeToner(urgente)}: ${acaba(urgente)}`) : null);
  }));
}
