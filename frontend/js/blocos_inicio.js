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
  cartoes: t("Cartões"), toner: t("Só o toner"), alertas: t("Toner acabando"),
};
export const SEPARAR = {
  inventario: t("Inventário"), status: t("Situação"), departamento: t("Departamento"), planta: t("Planta"), categoria: t("Categoria"),
};
export const MOSTRAR = {
  toner: t("Toner por cor"), situacao: t("Situação (online)"), acaba: t("Quando acaba"), local: t("Local"),
  paginas: t("Páginas em 30 dias"), contador: t("Contador"), modelo: t("Modelo"), endereco: t("Endereço IP"),
};
const MOSTRAR_PADRAO = ["toner", "situacao", "acaba", "local"];
export const TAMANHOS = { pequeno: [t("Pequeno"), 3, 2], medio: [t("Médio"), 4, 3], grande: [t("Grande"), 6, 4], toda: [t("Largura toda"), 12, 4] };
export const GRUPOS = { inventarios: t("Inventários"), dia: t("Dia a dia"), impressao: t("Impressão"), custos: t("Custos") };

/** `pede`: as opções que o bloco oferece. `padrao`: como ele nasce. */
export const TIPOS = {
  impressoras: { nome: t("Impressoras"), sobre: t("Toner, situação e quando acaba"), grupo: "impressao", icone: "printerMonitor", tamanho: [8, 4],
    formatos: ["cartoes", "lista", "toner", "alertas", "numero"], pede: ["quais", "mostrar", "limite"], destino: "monitor", desenhar: impressoras },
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
  manutencoes: { nome: t("Manutenções"), sobre: t("Abertas e fora do prazo"), grupo: "dia", icone: "manutencoes", tamanho: [3, 2],
    formatos: ["numero", "lista"], pede: ["inventario"], destino: "manutencoes", desenhar: manutencoes },
  emprestimos: { nome: t("Empréstimos"), sobre: t("Com quem está e atrasos"), grupo: "dia", icone: "loan", tamanho: [5, 4],
    formatos: ["lista", "numero"], pede: ["inventario"], destino: "emprestimos", desenhar: emprestimos },
  consumiveis: { nome: t("Consumíveis"), sobre: t("Estoque e mínimo de cada item"), grupo: "dia", icone: "produtos", tamanho: [5, 4],
    formatos: ["barras", "lista", "numero"], pede: ["inventario"], destino: "produtos", desenhar: consumiveis },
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
  linhas: { nome: t("Linhas de celular"), sobre: t("Custo e linhas paradas"), grupo: "custos", icone: "chip", tamanho: [3, 2],
    formatos: ["numero", "lista"], pede: [], destino: "linhas", desenhar: linhasDeCelular },
  contratos: { nome: t("Contratos"), sobre: t("Custo e vencimentos"), grupo: "custos", icone: "contract", tamanho: [3, 2],
    formatos: ["numero", "lista"], pede: ["dias"], dias: 60, destino: "contratos", desenhar: contratos },
};

export const formatoDe = (b) => b.opcoes.formato || TIPOS[b.tipo].formatos?.[0] || null;
/** Cabe em meia tela no celular. */
export const ehPequeno = (b) => b.largura <= 4 && formatoDe(b) === "numero";

/** Número cabe em bloco pequeno; gráfico e lista precisam de espaço para serem lidos. */
export const tamanhoPara = (b, formato) => formato === "numero" ? [3, 2] : [Math.max(4, b.largura), Math.max(3, b.altura)];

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
  if (b.tipo === "linhas" && formatoDe(b) === "lista") return t("Linhas sem ninguém usando");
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
  if (!dados) return el("div", { class: "pz-espera", "aria-busy": "true" }, el("span", { class: "skeleton" }), el("span", { class: "skeleton" }));
  if (dados.sem_acesso) return recado(t("Sua conta não tem acesso a esta informação."));
  if (dados.erro) return recado(t("Não foi possível carregar este bloco agora."));
  return TIPOS[b.tipo].desenhar(dados, { ...b.opcoes, formato: formatoDe(b), largura: b.largura });
}

// ---------------------------------------------------------------------------
// Peças
// ---------------------------------------------------------------------------
const recado = (texto) => el("p", { class: "pz-recado" }, texto);

function numero(valor, sub, tom = "") {
  return el("div", { class: "pz-num" }, el("strong", { class: valor.length > 8 ? "longo" : "" }, valor), sub ? el("span", { class: tom }, sub) : null);
}

/** Linhas de texto: `[texto, valor, tom, detalhe]`. */
function lista(linhas, vazio) {
  if (!linhas.length) return recado(vazio);
  return el("ul", { class: "pz-lista" }, ...linhas.map(([texto, valor, tom, detalhe]) =>
    el("li", {}, el("span", {}, texto, detalhe ? el("small", {}, detalhe) : null), el("b", { class: tom || "" }, valor))));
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
  if (o.formato === "lista") return lista(d.itens.map(i => [`${i.os} · ${i.codigo || "—"}`, i.dias ? plural(i.dias, "{n} dia útil", "{n} dias úteis") : t("hoje"), i.fora_prazo ? "erro" : "", i.nome]),
    t("Nenhuma manutenção aberta."));
  return numero(inteiro.format(d.total), d.fora_prazo ? t("{n} fora do prazo", { n: d.fora_prazo }) : d.total ? t("todas no prazo") : t("nenhuma aberta"), d.fora_prazo ? "erro" : "ok");
}

function emprestimos(d, o) {
  if (o.formato === "lista") return lista(d.itens.map(i => [i.codigo || "—", i.atraso ? plural(i.atraso, "{n} dia de atraso", "{n} dias de atraso")
    : i.volta ? t("volta em {data}", { data: fmtDate(`${i.volta}T12:00`) }) : t("sem data"), i.atraso ? "erro" : "", i.pessoa]), t("Nada emprestado agora."));
  return numero(inteiro.format(d.total), d.atrasados ? plural(d.atrasados, "{n} atrasado", "{n} atrasados") : d.total ? t("todos no prazo") : t("nada emprestado"), d.atrasados ? "erro" : "ok");
}

function consumiveis(d, o) {
  if (o.formato === "numero") return numero(inteiro.format(d.abaixo), d.abaixo ? plural(d.abaixo, "precisa de reposição", "precisam de reposição") : t("tudo acima do mínimo"), d.abaixo ? "aviso" : "ok");
  if (o.formato === "lista") return lista(d.itens.filter(i => i.baixo).map(i => [i.nome, t("{n} em estoque", { n: i.saldo }), "erro", t("mínimo {n}", { n: i.minimo })]), t("Nada abaixo do mínimo."));
  // A barra cheia é três vezes o mínimo: dá para ver a folga de cada item.
  return barras(d.itens.map(i => ({ nome: i.nome, valor: Math.max(0, i.saldo), maximo: Math.max(3 * i.minimo, i.saldo, 1), texto: `${i.saldo} · ${t("mín. {n}", { n: i.minimo })}`,
    classe: i.baixo ? "pz-erro" : "", tom: i.baixo ? "erro" : "" })), t("Nenhum consumível cadastrado."));
}

function linhasDeCelular(d, o) {
  if (o.formato === "lista") return lista(d.itens.map(i => [i.numero, i.valor == null ? "—" : fmtMoney(i.valor), "", i.operadora]), t("Nenhuma linha parada."));
  return numero(fmtMoneyCurto(d.custo), d.sem_uso ? plural(d.sem_uso, "{n} linha sem ninguém usando", "{n} linhas sem ninguém usando") : plural(d.total, "{n} linha, em uso", "{n} linhas, todas em uso"), d.sem_uso ? "aviso" : "ok");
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
  const mostrar = new Set(o.mostrar || MOSTRAR_PADRAO);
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
