/**
 * O desenho do modo TV: encaixa os blocos de uma tela numa imagem do tamanho
 * da TV, sem barra de rolagem, dividindo em partes quando não cabe.
 *
 * Serve à TV de verdade (`views/tv.js`) e às miniaturas de quem monta
 * (`views/tv_montar.js`).
 *
 * @module tv
 */
import { ehPequeno } from "./blocos_inicio.js";
import { LOCALE, plural, t, tServidor } from "./idioma.js";
import { haQuanto } from "./pecas_inicio.js";
import { desenharSemValores, el, icon } from "./ui.js";
import { moldura } from "./views/tela_personalizada.js";
import { doModelo, podeUsar } from "./views/telas.js";

export const TEMAS = { aurora: t("Aurora"), noite: t("Noite"), brasa: t("Brasa"), claro: t("Claro"), branco: t("Branco") };
export const MODELOS_DE_TV = { montada: t("Como montei"), painel: t("Painel"), destaque: t("Destaque"), quadros: t("Quadros"), um: t("Um só") };
export const PADRAO_DA_TV = { dia_noite: false, letra: "normal", efeito: "suave", relogio: true, rodape: true, pessoas: false, valores: true, parar: false };
export const telaNova = (id) => ({ id, segundos: 30, modelo: "montada", tema: "aurora" });

const LETRA = { normal: 1, grande: 1.2, enorme: 1.4 };
const ESCUROS = ["aurora", "noite", "brasa"];
const COLUNAS = 12, LINHA = 64, VAO = 14, LARGURA = 1440;
/** Quanto o conteúdo pode diminuir para a tela não se dividir por pouco. */
const APERTO = 0.86;
const POR_MODELO = { painel: 6, quadros: 6, destaque: 4, um: 1 };

/** O que o Nexus mostra em volta da página de outro sistema. */
export const EM_VOLTA = { nada: t("Sem nada"), topo: t("Só cabeçalho"), rodape: t("Só rodapé"), tudo: t("Cabeçalho e rodapé") };
export const paginaNova = (id, nome, url) => ({ ...telaNova(id), segundos: 30, pagina: { nome, url, em_volta: "nada", zoom: 100, recarregar: 30 } });

/** Os blocos que a TV mostra: os da tela, sem os botões de resolver. */
// O modelo nasce com ids novos a cada vez: guardado, os dados pedidos continuam batendo com os blocos.
const doPadrao = new WeakMap();
export function blocosDaTV(tela) {
  if (!tela.blocos && !doPadrao.has(tela)) doPadrao.set(tela, doModelo("padrao"));
  return (tela.blocos || doPadrao.get(tela)).filter(podeUsar).map(b => { const { agir, ...opcoes } = b.opcoes; return { ...b, opcoes }; });
}

/** O tema de agora: com "claro de dia, escuro à noite" ligado, o relógio manda. */
export function temaDeAgora(config, item, agora = new Date()) {
  if (!config.dia_noite) return item.tema;
  const dia = agora.getHours() >= 6 && agora.getHours() < 18, escuro = ESCUROS.includes(item.tema);
  return dia === !escuro ? item.tema : dia ? "claro" : "aurora";
}

// ---------------------------------------------------------------------------
// O encaixe
// ---------------------------------------------------------------------------
/** Ocupa os espaços livres na ordem dos blocos, como a grade da tela inicial. */
function encaixar(blocos) {
  const cheias = [];
  const livre = (x, y, l, a) => { for (let j = y; j < y + a; j++) for (let i = x; i < x + l; i++) if (cheias[j]?.[i]) return false; return true; };
  const itens = blocos.map(({ b, l, a }) => {
    for (let y = 0; ; y++) for (let x = 0; x + l <= COLUNAS; x++) {
      if (!livre(x, y, l, a)) continue;
      for (let j = y; j < y + a; j++) for (let i = x; i < x + l; i++) (cheias[j] ||= [])[i] = true;
      return { b, x, y, l, a };
    }
  });
  return { itens, linhas: cheias.length };
}

function comoMontei(blocos, cabem, emPe) {
  const partes = [];
  let atual = [];
  for (const b of blocos) {
    const item = { b, l: emPe ? (ehPequeno(b) ? 6 : COLUNAS) : b.largura, a: Math.min(b.altura, cabem) };
    if (atual.length && encaixar([...atual, item]).linhas > cabem) { partes.push(atual); atual = []; }
    atual.push(item);
  }
  if (atual.length) partes.push(atual);
  return partes.map(encaixar);
}

/** Divide as 12 colunas entre os blocos da linha, conforme o tamanho de cada um. */
function dividir(linha, porIgual) {
  const pesos = linha.map(b => (porIgual ? 1 : Math.min(6, Math.max(3, b.largura)))), soma = pesos.reduce((s, p) => s + p, 0);
  const larguras = pesos.map(p => Math.floor(p * COLUNAS / soma));
  for (let sobra = COLUNAS - larguras.reduce((s, l) => s + l, 0), i = 0; sobra; sobra--, i++) larguras[i % larguras.length] += 1;
  return larguras;
}

function arrumar(modelo, blocos) {
  if (modelo === "um") return { itens: [{ b: blocos[0], x: 0, y: 0, l: COLUNAS, a: 1 }], linhas: 1 };
  if (modelo === "destaque" && blocos.length > 1) {
    const maior = blocos.reduce((m, b) => (b.largura * b.altura > m.largura * m.altura ? b : m)), outros = blocos.filter(b => b !== maior);
    return { itens: [{ b: maior, x: 0, y: 0, l: 8, a: outros.length }, ...outros.map((b, y) => ({ b, x: 8, y, l: 4, a: 1 }))], linhas: outros.length };
  }
  const linhas = blocos.length > 3 ? [blocos.slice(0, Math.ceil(blocos.length / 2)), blocos.slice(Math.ceil(blocos.length / 2))] : [blocos];
  return { linhas: linhas.length, itens: linhas.flatMap((linha, y) => { let x = 0; return dividir(linha, modelo === "quadros").map((l, i) => { const item = { b: linha[i], x, y, l, a: 1 }; x += l; return item; }); }) };
}

/** As partes de uma tela numa TV de `L`×`A`. Cada parte: `{ itens: [{ b, x, y, l, a }], linhas }`. */
export function partesDaTela(blocos, item, config, L, A) {
  if (item.pagina) return [{ itens: [], linhas: 1 }];
  const emPe = L < A;
  const z = escala(config, L, A);
  if (emPe || item.modelo === "montada") {
    const cabem = Math.max(2, Math.floor((alturaDaGrade(config, A, z) / (z * APERTO) + VAO) / (LINHA + VAO)));
    return comoMontei(blocos, cabem, emPe);
  }
  const uteis = blocos.filter(b => b.tipo !== "titulo"), n = POR_MODELO[item.modelo], partes = [];
  for (let i = 0; i < uteis.length; i += n) partes.push(arrumar(item.modelo, uteis.slice(i, i + n)));
  return partes;
}

const escala = (config, L, A) => (L < A ? L / 620 : Math.min(L / LARGURA, A / 760)) * LETRA[config.letra];
// Cabeçalho, rodapé e margens, na mesma escala da letra.
const alturaDaGrade = (config, A, z) => A - z * (84 + 20 + (config.rodape ? 46 : 16));

// ---------------------------------------------------------------------------
// O desenho
// ---------------------------------------------------------------------------
/**
 * `dados`: `{ blocos, planta }`, a resposta do servidor. `nomes`: `[nome, atual]`
 * de todas as telas, para o rodapé. Devolve o nó pronto.
 */
export function desenharTela({ nome, parte, partes, item, config, dados, L, A, nomes = [] }) {
  const z = escala(config, L, A), tema = temaDeAgora(config, item);
  if (item.pagina) config = { ...config, rodape: ["rodape", "tudo"].includes(item.pagina.em_volta), acontecimentos: config.rodape };
  const topo = !item.pagina || ["topo", "tudo"].includes(item.pagina.em_volta);
  const altura = alturaDaGrade(config, A, z), largura = L - z * 48;
  const { itens, linhas } = partes[parte] || { itens: [], linhas: 1 };
  const vao = VAO * z;
  const medida = ({ l, a }) => [(largura + vao) * l / COLUNAS - vao, (altura + vao) * a / linhas - vao];
  // A mesma escala em todos os blocos, para os títulos terem o mesmo tamanho. Como foi montada, a tela pode apertar um pouco.
  const aperto = item.modelo === "montada" ? Math.min(1, ...itens.map(i => medida(i)[1] / (i.a * (LINHA + VAO) - VAO) / z)) : itens.length === 1 ? 1.3 : 1;
  const ampliar = z * Math.max(APERTO, aperto);
  const nos = desenharSemValores(!config.valores, () => itens.map(({ b, x, y, l, a }) => {
    const [larg, alt] = medida({ l, a });
    const no = moldura({ ...b, largura: Math.min(COLUNAS, Math.max(2, Math.round(larg / ampliar / 116))), altura: Math.max(2, Math.round((alt / ampliar + VAO) / (LINHA + VAO))) }, dados?.blocos[b.id]);
    no.style.gridArea = `${y + 1} / ${x + 1} / span ${a} / span ${l}`;
    no.style.zoom = ampliar;
    return no;
  }));
  return el("div", { class: "tv", "data-tema": tema, "data-escuro": ESCUROS.includes(tema) ? "" : null, "data-em-pe": L < A ? "" : null, "data-pagina": item.pagina?.em_volta, inert: true, style: `width:${L}px;height:${A}px;--z:${z}` },
    topo ? el("header", { class: "tv-topo" }, el("span", { class: "tv-marca", "aria-hidden": "true" }),
      el("div", {}, el("h1", {}, nome, partes.length > 1 ? el("small", {}, t("{n} de {total}", { n: parte + 1, total: partes.length })) : null), config.relogio ? el("p", { class: "tv-data" }) : null),
      item.pagina ? null : el("span", { class: "tv-sinal" }), dados && !item.pagina ? el("span", { class: "tv-planta" }, dados.planta || t("Todas as plantas")) : null, config.relogio ? el("time", { class: "tv-hora" }) : null) : null,
    item.pagina ? el("div", { class: "tv-lugar" }, el("span", { html: icon("globo", 64) }), el("b", {}, item.pagina.nome), el("small", {}, enderecoCurto(item.pagina.url)))
      : el("div", { class: "tv-grade", style: `grid-template-rows:repeat(${linhas},minmax(0,1fr))` }, ...nos.length ? nos : [el("p", { class: "tv-vazia" }, t("Esta tela ainda não tem blocos."))]),
    config.rodape ? el("footer", { class: "tv-rodape" }, el("div", { class: "tv-nomes" }, ...nomes.flatMap(([n, atual]) => [el("span", { class: atual ? "atual" : "" }, n), atual ? el("i", { class: "tv-tempo", "aria-hidden": "true" }, el("i")) : null])),
      config.acontecimentos === false ? null : el("p", { class: "tv-evento" })) : null);
}

/**
 * Listas, cartões e quadros usam o espaço que sobra no bloco, ou apertam um
 * pouco para não precisar rolar. Chamar com o nó já na página.
 */
export function ajustarConteudo(no) {
  const alvos = [...no.querySelectorAll(":is(.pz-imps, .pz-resumo, .pz-barras, .pz-empilhado, .pz-lista, .pz-tabela, .pz-um, .pz-avisos, .ini-atencao-lista, .ini-atividade, .ini-gestao)")].filter(n => n.parentElement.matches(".pz-corpo"));
  for (const n of alvos) {
    const corpo = n.parentElement;
    const cabe = (f) => { n.style.zoom = f; return corpo.scrollHeight <= corpo.clientHeight + 1 && corpo.scrollWidth <= corpo.clientWidth + 1; };
    if (![1.45, 1.3, 1.15, 1, .93, .86].some(cabe)) n.style.zoom = "";
  }
}

/** O que muda sozinho no cabeçalho. `parada`: desde quando a TV está sem resposta. */
export function acertarRelogio(no, parada = null) {
  const agora = new Date(), hora = (d) => d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
  const por = (classe, texto) => { const alvo = no.querySelector(classe); if (alvo && alvo.textContent !== texto) alvo.textContent = texto; };
  por(".tv-hora", hora(agora));
  por(".tv-data", agora.toLocaleDateString(LOCALE, { weekday: "long", day: "numeric", month: "long" }));
  por(".tv-sinal", parada ? t("Sem conexão desde {hora}", { hora: hora(parada) }) : t("Ao vivo"));
  no.querySelector(".tv-sinal")?.classList.toggle("parada", Boolean(parada));
}

/** Uma linha do rodapé: "Ana entregou NB-0001 · há 4 min". */
export function textoDoEvento(e) {
  const frase = tServidor(e.frase);
  return `${e.quem ? `${tServidor(e.quem)} ${frase}` : frase.replace(/^./, c => c.toUpperCase())} · ${haQuanto(e.quando)}`;
}

/** Algo em vermelho nesta tela? Vale o que o bloco já mostra em vermelho. */
export const temAlerta = (blocos, dados) => Boolean(dados) && blocos.some(b => dados.blocos[b.id] && moldura(b, dados.blocos[b.id]).querySelector(".erro, .pz-erro"));

/** "https://zabbix.empresa.com/x?y" → "zabbix.empresa.com". */
export function enderecoCurto(url) { try { return new URL(url).host; } catch { return url; } }

export const emPartes = (n) => plural(n, "{n} parte", "{n} partes");
