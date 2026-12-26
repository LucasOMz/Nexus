/**
 * Como se desenha um bloco montado pela pessoa ("Monte o seu bloco") e o que
 * acontece ao clicar nele. Quem monta é `views/montador.js`.
 *
 * @module bloco_montado
 */
import { TEM_ACAO, botoesDe } from "./acoes_de_bloco.js";
import { api } from "./api.js";
import { LOCALE, plural, t } from "./idioma.js";
import { DINHEIRO, PORCENTO, nomeDoAssunto, nomeDoCampo, nomeDoValor } from "./montador_nomes.js";
import { barras, dia, esperando, ficha, inteiro, linha, lista, mesCurto, nomeQueAbre, numero, recado, rosca, svg } from "./pecas_bloco.js";
import { janela } from "./pecas_janela.js";
import { state } from "./state.js";
import { el, fmtMoney, fmtMoneyCurto, icon } from "./ui.js";

const ROTA = "/inicio/tela";
const FATIAS = 6;
const TELAS = {
  equipamentos: "ativos", manutencoes: "manutencoes", emprestimos: "emprestimos", movimentacoes: "movimentacoes", transferencias: "movimentacoes",
  niveis_toner: "monitor", leituras_contador: "monitor", consumiveis: "produtos", linhas: "linhas", licencas: "software", softwares_instalados: "software",
  contratos: "contratos", contagens: "contagens", descartes: "descarte",
};
export const telaDoAssunto = (m) => TELAS[m?.assunto] || "";

/** Quantas divisões cada desenho usa. A tabela aceita qualquer número. */
export const DIVISOES = { numero: 0, medidor: 0, lista: 0, cartoes: 0, calendario: 0, barras: 1, colunas: 1, rosca: 1, linha: 1, empilhado: 2, mapa: 2 };
/** Desenhos que mostram os registros, sem conta nenhuma. */
export const mostraItens = (formato, m) => ["lista", "cartoes", "calendario"].includes(formato) || (formato === "tabela" && !m.separar.length);

const CONTAS = { somar: v => t("{oque}: soma de {campo}", v), media: v => t("{oque}: média de {campo}", v), maior: v => t("{oque}: maior {campo}", v), menor: v => t("{oque}: menor {campo}", v) };

export function nomeMontado(m, formato) {
  if (!m) return t("Monte o seu bloco");
  const oque = nomeDoAssunto(m.assunto), campo = m.medida ? nomeDoCampo(m.medida).toLowerCase() : "";
  if (formato === "calendario" && m.data) return `${oque} · ${nomeDoCampo(m.data).toLowerCase()}`;
  if (mostraItens(formato, m)) return oque;
  const conta = CONTAS[m.calculo] ? CONTAS[m.calculo]({ oque, campo }) : m.calculo === "porcentagem" ? t("{oque} (%)", { oque }) : oque;
  if (DIVISOES[formato] === 0 || !m.separar.length) return conta;
  const [a, b] = m.separar.map(c => nomeDoCampo(c).toLowerCase());
  return b ? t("{oque} por {campo} e {outro}", { oque: conta, campo: a, outro: b }) : t("{oque} por {campo}", { oque: conta, campo: a });
}

// ---------------------------------------------------------------------------
// Valores
// ---------------------------------------------------------------------------
const ehDinheiro = (m) => DINHEIRO.has(m.medida) && !(m.conta?.campo && m.conta.operador === "dividido" && DINHEIRO.has(m.conta.campo));
function formatador(m) {
  if (m.calculo === "porcentagem" || (m.calculo !== "contar" && PORCENTO.has(m.medida) && !m.conta)) return n => (n == null ? "—" : `${curto(n)}%`);
  if (m.calculo !== "contar" && ehDinheiro(m)) return n => (n == null ? "—" : fmtMoneyCurto(n));
  return n => (n == null ? "—" : curto(n));
}
/** Casa decimal só em número pequeno: 82%, mas 4,5%. */
const curto = (n) => inteiro.format(Math.abs(n) >= 10 ? Math.round(n) : Math.round(n * 10) / 10);

const TIPO_MES = /^20\d\d-\d\d$/;
/** A chave de um grupo como a pessoa lê: "2026-03" vira "mar 26". */
function nomeDoGrupo(campo, chave) {
  if (typeof chave === "string" && TIPO_MES.test(chave)) return `${mesCurto(chave)} ${chave.slice(2, 4)}`;
  if (typeof chave === "number") return inteiro.format(chave);
  return nomeDoValor(campo, chave, CONHECIDOS.has(campo) ? "opcao" : "texto");
}
const CONHECIDOS = new Set(["inventario", "situacao", "status", "forma_aquisicao", "tipo", "tipo_suprimento", "cor", "metrica", "orcamento_status", "tipo_equipamento",
  "em_aberto", "em_garantia", "atrasado", "tem_avaria", "com_avaria", "abaixo_do_minimo", "proibido", "obrigatorio", "vigente"]);
/** Motivo é escolha da lista em Descartes e texto livre em Transferências. */
const nomear = (m, campo, chave) => (campo === "motivo" && m.assunto === "descartes" ? nomeDoValor(campo, chave, "opcao") : nomeDoGrupo(campo, chave));

const classeDoGrupo = (campo, chave, i) => (campo === "inventario" ? `pz-c-${chave}` : campo === "situacao" && ["em_uso", "manutencao", "estoque", "reservado", "emprestado"].includes(chave) ? `pz-s-${chave}` : `pz-f${i + 1}`);

function celula(m, campo, valor) {
  if (valor == null || valor === "") return "—";
  if (typeof valor === "boolean") return valor ? t("Sim") : t("Não");
  if (typeof valor === "string" && /^\d{4}-\d\d-\d\d/.test(valor)) return dia(valor.length > 10 ? localISO(valor) : valor);
  if (typeof valor === "number") return DINHEIRO.has(campo) ? fmtMoney(valor) : PORCENTO.has(campo) ? `${inteiro.format(valor)}%` : inteiro.format(valor);
  return nomear(m, campo, valor);
}
/** O dia de um instante, no horário de quem está vendo. */
function localISO(instante) {
  const d = new Date(instante);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** Amarelo ou vermelho conforme os limites escolhidos. */
function tomDe(m, n) {
  if (n == null || (m.aviso == null && m.perigo == null)) return "";
  const passou = (limite) => limite != null && (m.sentido === "abaixo" ? n <= limite : n >= limite);
  return passou(m.perigo) ? "erro" : passou(m.aviso) ? "aviso" : "ok";
}

// ---------------------------------------------------------------------------
// O clique
// ---------------------------------------------------------------------------
const agir = (o, i) => (o?.agir && TEM_ACAO.includes(o.montagem.assunto) ? botoesDe(o.montagem.assunto, i, o.recarregar) : null);

function tabelaDeItens(m, d, o = null) {
  const botoes = d.itens.map(i => agir(o, i));
  const comCodigo = d.itens.some(i => i.codigo);
  const colunas = comCodigo ? d.colunas : d.colunas.slice(1);
  const primeira = comCodigo ? t("Equipamento") : nomeDoCampo(d.colunas[0]);
  return el("table", { class: "pz-tabela" }, el("thead", {}, el("tr", {}, el("th", {}, primeira), ...colunas.map(c => el("th", {}, nomeDoCampo(c))), botoes.some(Boolean) ? el("th", {}) : null)),
    el("tbody", {}, ...d.itens.map((i, n) => el("tr", {}, el("td", {}, nomeQueAbre(nomeDoItem(m, d, i), ficha(i))),
      ...colunas.map(c => el("td", {}, colorida(m, c, i.valores[c]))), botoes.some(Boolean) ? el("td", { class: "pz-col-acao" }, botoes[n]) : null))));
}
const nomeDoItem = (m, d, i) => i.codigo || celula(m, d.colunas[0], i.valores[d.colunas[0]]);
const colorida = (m, campo, valor) => { const tom = campo === m.medida && tomDe(m, valor); const texto = celula(m, campo, valor);
  return tom && tom !== "ok" ? el("span", { class: `pz-baixo ${tom}` }, texto) : texto; };

/** Mostra, sem sair da tela, os registros por trás do número ou da fatia. */
async function verItens(o, grupo, titulo) {
  const m = o.montagem;
  const corpo = el("div", { class: "pz-ver" }, esperando());
  janela(titulo || o.nome, corpo, "pz-larga");
  try {
    const d = await api.request("POST", `${ROTA}/montador/itens`, { body: { montagem: m, inventario: o.inventario || null, grupo: grupo.map(g => (g == null ? null : String(g))), filtro: o.filtro || {} }, enfileirar: false });
    if (d.sem_acesso) corpo.replaceChildren(recado(t("Sua conta não tem acesso a esta informação.")));
    else if (!d.itens.length) corpo.replaceChildren(recado(t("Nada para mostrar.")));
    else corpo.replaceChildren(el("p", { class: "muted" }, d.quantos > d.itens.length ? t("Mostrando {n} de {total}", { n: d.itens.length, total: inteiro.format(d.quantos) }) : plural(d.quantos, "{n} registro", "{n} registros")), tabelaDeItens(m, d));
  } catch { corpo.replaceChildren(recado(t("Não foi possível carregar agora."))); }
}

function aoClicar(o, grupo, titulo) {
  if (o.montagem.clicar === "nada") return null;
  if (o.montagem.clicar === "abrir") {
    const tela = telaDoAssunto(o.montagem);
    return state.podeModulo(tela) ? () => { location.hash = `#/${tela}`; } : null;
  }
  return () => verItens(o, grupo, titulo);
}

// ---------------------------------------------------------------------------
// Desenhos
// ---------------------------------------------------------------------------
const NADA = t("Nada para mostrar.");
const COR_OUTROS = "pz-f-outros";

function comparacao(m, d) {
  if (d.antes == null || d.total == null) return "";
  const contra = m.comparar === "ano_passado" ? t("um ano antes") : t("o período anterior");
  if (d.antes === d.total) return t("igual a {quando}", { quando: contra });
  if (!d.antes) return t("antes: {n}", { n: formatador(m)(d.antes) });
  const pct = Math.round(100 * Math.abs(d.total - d.antes) / Math.abs(d.antes));
  return d.total > d.antes ? t("{n}% a mais que {quando}", { n: inteiro.format(pct), quando: contra }) : t("{n}% a menos que {quando}", { n: inteiro.format(pct), quando: contra });
}

function legenda(m, d) {
  const partes = [comparacao(m, d), m.meta && d.total != null ? t("{n}% da meta de {meta}", { n: inteiro.format(Math.round(100 * d.total / m.meta)), meta: formatador(m)(m.meta) }) : ""].filter(Boolean);
  if (partes.length) return partes.join(" · ");
  if (m.periodo) return { mes: t("neste mês"), ano: t("neste ano"), "30_dias": t("nos últimos 30 dias"), "12_meses": t("nos últimos 12 meses") }[m.periodo];
  return "";
}

function numeroMontado(m, d, formatar) {
  const tom = tomDe(m, d.total), passou = tom && tom !== "ok";
  const no = numero(formatar(d.total), [passou ? (m.sentido === "abaixo" ? t("abaixo do limite") : t("acima do limite")) : "", legenda(m, d)].filter(Boolean).join(" · "), tom);
  if (passou) no.classList.add(tom);
  return no;
}

/** Um dos "Vários números": menor, com o nome embaixo. */
export function numeroPequeno(d, o) {
  const m = o.montagem, tom = tomDe(m, d.total);
  const no = el("div", {}, el("strong", { class: tom === "ok" ? "" : tom }, d.sem_acesso || d.so_geral ? "—" : formatador(m)(d.total)), el("span", {}, o.nome),
    d.so_geral ? el("span", {}, t("só com todas as plantas")) : legenda(m, d) ? el("span", {}, legenda(m, d)) : null);
  return d.sem_acesso || d.so_geral ? no : comClique(no, aoClicar(o, []), `${o.nome}: ${formatador(m)(d.total)}`);
}

function comClique(no, acao, rotulo) {
  return acao ? el("button", { type: "button", class: "pz-clica", onclick: acao, "aria-label": rotulo }, no) : no;
}

function medidor(m, d, o) {
  const texto = formatador(m)(d.total), tom = tomDe(m, d.total);
  const cheio = m.meta || (m.calculo === "porcentagem" || PORCENTO.has(m.medida) ? 100 : redondo(d.total));
  const parte = Math.min(1, Math.max(0, (d.total || 0) / cheio));
  const volta = Math.PI * 50;
  const arco = "M10 60 A50 50 0 0 1 110 60";
  const no = el("div", { class: "pz-medidor" + (tom ? ` ${tom}` : "") }, svg("svg", { viewBox: "0 0 120 72", role: "img", "aria-label": `${texto} / ${formatador(m)(cheio)}` },
    svg("path", { d: arco, class: "pz-medidor-fundo" }), parte ? svg("path", { d: arco, class: "pz-medidor-cheio", "stroke-dasharray": `${volta * parte} ${volta * 2}` }) : null,
    svg("text", { x: 60, y: 57, class: "pz-rosca-n" + (texto.length > 4 ? " longo" : "") }, texto)),
  el("span", { class: "pz-medidor-pontas", "aria-hidden": "true" }, el("i", {}, "0"), el("i", {}, formatador(m)(cheio))), legenda({ ...m, meta: null }, d) ? el("small", {}, legenda({ ...m, meta: null }, d)) : null);
  return comClique(no, aoClicar(o, []), `${o.nome}: ${texto}`);
}
/** O próximo número redondo: sem meta, é o fim do medidor. */
function redondo(n) {
  if (!n || n < 0) return 100;
  const base = 10 ** Math.floor(Math.log10(n));
  return [1, 2, 5, 10].map(x => x * base).find(x => x >= n);
}

function colunas(m, itens) {
  const maximo = Math.max(...itens.map(i => i.valor || 0), m.meta || 0) || 1;
  const altura = (n) => `${Math.max(0, 100 * (n || 0) / maximo)}%`;
  return el("div", { class: "pz-colunas" }, el("div", { class: "pz-colunas-area" }, m.meta ? el("span", { class: "pz-colunas-meta", style: `bottom:${altura(m.meta)}`, title: t("Meta: {n}", { n: formatador(m)(m.meta) }) }) : null,
    ...itens.map(i => el(i.abrir ? "button" : "div", { type: i.abrir ? "button" : null, class: "pz-coluna", onclick: i.abrir, title: `${i.nome}: ${i.dica || i.texto}` },
      el("span", { class: "pz-coluna-area" }, el("b", { style: `bottom:${altura(i.valor)}` }, i.texto), el("i", { class: i.classe || "", style: `height:${altura(i.valor)}` })), el("small", {}, i.nome)))));
}

/** Uma barra por linha, dividida em cores. */
function empilhado(m, d, o) {
  const formatar = formatador(m), [a, b] = m.separar;
  const cores = d.colunas.map((c, j) => classeDoGrupo(b, c, j));
  const somas = d.linhas.map((_, i) => d.valores[i].reduce((s, n) => s + (n || 0), 0) + (d.outros?.[i] || 0));
  const maximo = Math.max(...somas) || 1;
  const nomes = d.colunas.map(c => nomear(m, b, c));
  const legendas = [...nomes.map((n, j) => [n, cores[j]]), ...(d.outros ? [[t("Outros"), COR_OUTROS]] : [])];
  return el("div", { class: "pz-empilhado" }, el("ul", { class: "pz-legenda" }, ...legendas.map(([n, c]) => el("li", {}, el("i", { class: c }), n))),
    ...d.linhas.map((l, i) => { const nome = nomear(m, a, l);
      return el("div", { class: "pz-pilha" }, el("span", { title: nome }, nome), el("span", { class: "pz-pilha-barra", style: `width:${100 * somas[i] / maximo}%` },
        ...d.valores[i].map((n, j) => { if (!n) return null; const dica = `${nome} · ${nomes[j]}: ${formatar(n)}`; const abrir = aoClicar(o, [l, d.colunas[j]], `${nome} · ${nomes[j]}`);
          return el(abrir ? "button" : "span", { type: abrir ? "button" : null, class: cores[j], style: `flex-grow:${n}`, title: dica, "aria-label": dica, onclick: abrir }); }),
        d.outros?.[i] ? el("span", { class: COR_OUTROS, style: `flex-grow:${d.outros[i]}`, title: `${nome} · ${t("Outros")}: ${formatar(d.outros[i])}` }) : null), el("b", {}, formatar(somas[i]))); }));
}

/** Linhas por colunas: a tabela cruzada e, com cor, o mapa de calor. */
function cruzada(m, d, o, comCor) {
  const formatar = formatador(m), [a, b] = m.separar;
  const maximo = Math.max(...d.valores.flat().map(n => n || 0)) || 1;
  return el("table", { class: "pz-tabela" + (comCor ? " pz-calor" : " pz-cruzada") }, el("thead", {}, el("tr", {}, el("th", {}, nomeDoCampo(a)), ...d.colunas.map(c => el("th", {}, nomear(m, b, c))))),
    el("tbody", {}, ...d.linhas.map((l, i) => el("tr", {}, el("td", {}, el("b", {}, nomear(m, a, l))), ...d.valores[i].map((n, j) => {
      const titulo = `${nomear(m, a, l)} · ${nomear(m, b, d.colunas[j])}`, abrir = n ? aoClicar(o, [l, d.colunas[j]], titulo) : null;
      return el("td", { style: comCor && n ? `--forca:${Math.round(8 + 57 * n / maximo)}%` : null, title: `${titulo}: ${formatar(n)}` },
        abrir ? el("button", { type: "button", class: "pz-imp-nome", onclick: abrir }, formatar(n)) : n ? formatar(n) : el("span", { class: "pz-sem" }, "·")); })))));
}

function cartoes(m, d) {
  return el("div", { class: "pz-imps" }, ...d.itens.map(i => { const abrir = ficha(i);
    const campos = i.codigo ? d.colunas : d.colunas.slice(1);
    return el(abrir ? "button" : "div", { type: abrir ? "button" : null, class: "pz-imp" + (abrir ? "" : " pz-parado"), onclick: abrir }, el("b", {}, nomeDoItem(m, d, i)),
      ...campos.filter(c => i.valores[c] != null && i.valores[c] !== "").map(c => el("span", { class: "pz-campo" }, el("small", {}, nomeDoCampo(c)), el("span", {}, colorida(m, c, i.valores[c]))))); }));
}

const mesesVistos = new Map(); // bloco -> mês que a pessoa abriu com as setas

function calendario(m, d, o) {
  if (d.sem_data) return recado(t("Este assunto não tem datas para o calendário."));
  if (!d.dias) return esperando();
  const raiz = el("div", { class: "pz-calendario" });
  const pedir = async (mes) => {
    mesesVistos.set(o.id, mes);
    try {
      const r = await api.request("POST", `${ROTA}/dados`, { body: { blocos: [{ id: "mes", tipo: "montado", largura: 4, altura: 4, opcoes: { formato: "calendario", inventario: o.inventario || null, montagem: { ...m, mes } } }], filtro: o.filtro || {} }, enfileirar: false });
      if (mesesVistos.get(o.id) === mes) desenhar(r.blocos.mes);
    } catch { /* Continua no mês que está à vista. */ }
  };
  const desenhar = (dados) => {
    if (!dados.dias) return;
    const [ano, mes] = dados.mes.split("-").map(Number);
    const primeiro = new Date(ano, mes - 1, 1), quantos = new Date(ano, mes, 0).getDate();
    const outro = (n) => { const x = new Date(ano, mes - 1 + n, 1); return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}`; };
    const seta = (n, nome, icone) => el("button", { type: "button", class: "pz-controle", title: nome, "aria-label": nome, onclick: () => pedir(outro(n)), html: icon(icone, 17) });
    const porDia = new Map(dados.dias.map(x => [x.dia, x.itens]));
    const semana = Array.from({ length: 7 }, (_, i) => new Date(2026, 1, 1 + i).toLocaleDateString(LOCALE, { weekday: "short" }).replace(".", "").slice(0, 3));
    const comNomes = o.largura >= 6 && o.altura >= 6;
    raiz.replaceChildren(
      el("div", { class: "pz-calendario-topo" }, seta(-1, t("Mês anterior"), "chevL"), el("b", { "aria-live": "polite" }, primeiro.toLocaleDateString(LOCALE, { month: "long", year: "numeric" })), seta(1, t("Próximo mês"), "chevR"),
        el("small", {}, plural(dados.quantos, "{n} no mês", "{n} no mês"))),
      el("div", { class: "pz-calendario-dias" }, ...semana.map(s => el("small", { "aria-hidden": "true" }, s)), ...Array.from({ length: primeiro.getDay() }, () => el("span", { "aria-hidden": "true" })),
        ...Array.from({ length: quantos }, (_, i) => {
          const itens = porDia.get(i + 1), hoje = dados.hoje === `${dados.mes}-${String(i + 1).padStart(2, "0")}`;
          const titulo = new Date(ano, mes - 1, i + 1).toLocaleDateString(LOCALE, { day: "numeric", month: "long" });
          const classe = (hoje ? "hoje" : "") + (itens ? " tem" : "");
          if (!itens) return el("span", { class: classe }, String(i + 1));
          return el("button", { type: "button", class: classe, title: plural(itens.length, "{n} registro", "{n} registros"), onclick: () => janela(`${o.nome} · ${titulo}`, el("div", { class: "pz-ver" }, tabelaDeItens(m, { itens, colunas: dados.colunas })), "pz-larga") },
            String(i + 1), ...(comNomes ? [...itens.slice(0, 2).map(x => el("small", {}, nomeDoItem(m, dados, x))), itens.length > 2 ? el("small", {}, `+${itens.length - 2}`) : null] : [el("b", {}, String(itens.length))]));
        })));
  };
  desenhar(d);
  const visto = mesesVistos.get(o.id);
  if (visto && visto !== d.mes) pedir(visto);
  return raiz;
}

export function desenharMontado(d, o) {
  if (!o.montagem || d.montar) return recado(t("Toque em Personalizar e depois na engrenagem para montar este bloco."));
  // Com o período geral ligado, a legenda fala dele, não do período do bloco.
  const geral = o.aceita?.includes("periodo") && o.filtro?.periodo;
  const m = geral ? { ...o.montagem, periodo: geral, comparar: o.montagem.periodo ? o.montagem.comparar : null } : o.montagem;
  if (d.so_geral) return recado(t("O estoque não é separado por planta. Escolha todas as plantas no topo para ver este bloco."));
  const f = o.formato, formatar = formatador(m);
  if (f === "calendario") return calendario(m, d, o);
  if (mostraItens(f, m)) {
    if (!d.itens) return esperando();
    if (!d.itens.length) return recado(t("Nada para mostrar."));
    const resto = d.quantos > d.itens.length ? el("p", { class: "pz-sem" }, t("Mostrando {n} de {total}", { n: d.itens.length, total: inteiro.format(d.quantos) })) : null;
    if (f === "tabela") return el("div", {}, tabelaDeItens(m, d, o), resto);
    if (f === "cartoes") return el("div", {}, cartoes(m, d), resto);
    const campos = d.itens.some(i => i.codigo) ? d.colunas : d.colunas.slice(1);
    // À direita, o que interessa: o número escolhido ou a última coluna.
    const destaque = campos.includes(m.medida) ? m.medida : campos.at(-1);
    return el("div", {}, lista(d.itens.map(i => { const tom = destaque === m.medida ? tomDe(m, i.valores[destaque]) : "";
      return [nomeDoItem(m, d, i), destaque ? celula(m, destaque, i.valores[destaque]) : "", tom === "ok" ? "" : tom, campos.filter(c => c !== destaque && i.valores[c] != null && i.valores[c] !== "").map(c => celula(m, c, i.valores[c])).join(" · "), ficha(i), agir(o, i)]; }), NADA), resto);
  }
  if (d.itens || d.dias || !("total" in d)) return esperando();
  if (f === "numero") return comClique(numeroMontado(m, d, formatar), aoClicar(o, []), `${o.nome}: ${formatar(d.total)}`);
  if (f === "medidor") return medidor(m, d, o);
  if (m.separar.length === 2) {
    if (!d.linhas) return esperando();
    if (!d.valores.flat().some(Boolean)) return recado(NADA);
    return f === "empilhado" ? empilhado(m, d, o) : cruzada(m, d, o, f === "mapa");
  }
  if (!d.grupos) return esperando();
  if (!d.grupos.some(g => g.valor)) return recado(NADA);
  const [campo] = m.separar;
  const itens = d.grupos.map((g, i) => { const nome = nomear(m, campo, g.chave), tom = tomDe(m, g.valor);
    return { nome, valor: g.valor, texto: formatar(g.valor), dica: g.antes == null ? "" : `${formatar(g.valor)} (${t("antes: {n}", { n: formatar(g.antes) })})`, tom: tom === "ok" ? "" : tom,
      classe: classeDoGrupo(campo, g.chave, i), abrir: g.valor ? aoClicar(o, [g.chave], nome) : null }; });
  if (f === "linha") return linha(itens.map(i => ({ rotulo: i.nome.replace(/ \d\d$/, ""), valor: i.valor, texto: i.texto, dica: i.dica, abrir: i.abrir })), o.largura, m.meta, o.altura);
  // Em barras a cor é uma só, a não ser a dos inventários e a dos limites.
  const corDaBarra = (i) => (i.tom ? `pz-${i.tom}` : campo === "inventario" ? i.classe : "");
  if (f === "colunas") return colunas(m, itens.map(i => ({ ...i, classe: corDaBarra(i) })));
  const resto = d.escondidos ? el("p", { class: "pz-sem" }, d.resto == null ? plural(d.escondidos, "e mais {n}", "e mais {n}") : t("e mais {n}, somando {total}", { n: d.escondidos, total: formatar(d.resto) })) : null;
  if (f === "barras") return el("div", {}, barras(itens.map(i => ({ ...i, classe: corDaBarra(i) })), NADA), resto);
  if (f === "tabela") return el("div", {}, el("table", { class: "pz-tabela" }, el("thead", {}, el("tr", {}, el("th", {}, nomeDoCampo(campo)), el("th", {}, m.calculo === "contar" ? t("Quantidade") : m.medida ? nomeDoCampo(m.medida) : "%"), d.grupos.some(g => g.antes != null) ? el("th", {}, t("Antes")) : null)),
    el("tbody", {}, ...itens.map((i, n) => el("tr", {}, el("td", {}, nomeQueAbre(i.nome, i.abrir)), el("td", {}, i.tom ? el("span", { class: `pz-baixo ${i.tom}` }, i.texto) : i.texto), d.grupos[n].antes == null ? null : el("td", {}, formatar(d.grupos[n].antes)))))), resto);
  return fatias(m, d, itens, formatar);
}

function fatias(m, d, itens, formatar) {
  let visiveis = itens, resto = d.resto || 0;
  if (itens.length > FATIAS || resto) {
    visiveis = itens.slice(0, FATIAS - 1);
    resto += itens.slice(FATIAS - 1).reduce((s, i) => s + (i.valor || 0), 0);
    if (resto) visiveis = [...visiveis, { nome: t("Outros"), valor: resto, texto: formatar(resto), classe: COR_OUTROS }];
  }
  const total = formatar(d.total);
  return rosca(visiveis, total.replace(/^R\$\s*/, ""), total.startsWith("R$") ? "R$" : t("no total"));
}
