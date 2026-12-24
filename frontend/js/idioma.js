/**
 * Idioma da interface.
 *
 * O texto em português é a própria chave: `t("Sair")`. Sem tradução, aparece o
 * português, nunca um código. O dicionário é carregado antes das telas, então
 * trocar de idioma recarrega a página.
 *
 * Só a interface é traduzida. O que a empresa cadastrou fica como foi escrito.
 *
 * @module idioma
 */
const CHAVE = "gp_idioma";
const CHAVE_ESCOLHA = "nexus.idiomaEscolhido";

/** Cada nome no próprio idioma: quem abriu no idioma errado precisa se achar. */
export const IDIOMAS = [
  { valor: "pt", nome: "Português", datas: "pt-BR", numeros: "pt-BR" },
  { valor: "en", nome: "English", datas: "en-GB", numeros: "en-GB" }, // dia antes do mês, como nos arquivos do sistema
  { valor: "es", nome: "Español", datas: "es", numeros: "pt-BR" }, // R$ 1.234,50, como na América do Sul
];

const salvo = localStorage.getItem(CHAVE);
const atual = IDIOMAS.find((i) => i.valor === salvo) || IDIOMAS[0];

export const IDIOMA = atual.valor;
/** Formato de datas e horas. */
export const LOCALE = atual.datas;
/** Formato de números e valores em dinheiro. */
export const LOCALE_NUMEROS = atual.numeros;

let textos = {};
let frasesDoServidor = [];
if (IDIOMA !== "pt") {
  try {
    const dicionario = await import(`./idiomas/${IDIOMA}.js`);
    textos = dicionario.default;
    frasesDoServidor = Object.entries(dicionario.servidor).map(montarFrase).sort((a, b) => b.fixo - a.fixo);
  } catch (e) {
    console.error("Tradução indisponível; seguindo em português.", e);
  }
}
document.documentElement.lang = LOCALE;

/**
 * Traduz um texto da interface.
 * @param {string} texto - o texto em português, com `{nome}` onde entra um valor
 * @param {Record<string, unknown>} [valores]
 */
export function t(texto, valores) {
  const frase = Object.hasOwn(textos, texto) ? textos[texto] : texto;
  return valores ? frase.replace(/\{(\w+)\}/g, (marca, nome) => (nome in valores ? String(valores[nome]) : marca)) : frase;
}

/** Singular ou plural, com `{n}` no lugar do número. */
export function plural(n, um, varios, valores = {}) {
  return t(n === 1 ? um : varios, { n: typeof n === "number" ? n.toLocaleString(LOCALE_NUMEROS) : n, ...valores });
}

function montarFrase([modelo, traducao]) {
  const nomes = [];
  const partes = modelo.split(/\{(\w+)\}/);
  const regra = partes.map((parte, i) => {
    if (i % 2 === 0) return parte.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    nomes.push(parte);
    // Um valor nunca atravessa o " · ": cada pedaço da frase é traduzido por si.
    return "((?:(?! · )[^])+?)";
  }).join("");
  return { nomes, traducao, regra: new RegExp(`^${regra}$`), fixo: partes.filter((_, i) => i % 2 === 0).join("").length };
}

function fraseDoServidor(texto) {
  if (Object.hasOwn(textos, texto)) return textos[texto];
  for (const { nomes, traducao, regra } of frasesDoServidor) {
    const achado = regra.exec(texto);
    if (!achado) continue;
    // `{_nome}` também se traduz (situação, tipo); os outros são dado da empresa.
    const valores = Object.fromEntries(nomes.map((nome, i) =>
      [nome, nome.startsWith("_") ? emPartes(achado[i + 1]) : achado[i + 1]]));
    return traducao.replace(/\{(\w+)\}/g, (_, nome) => valores[nome]);
  }
  return null;
}

const emPartes = (texto) => fraseDoServidor(texto)
  ?? texto.split(" · ").map((parte) => fraseDoServidor(parte) ?? parte).join(" · ");

/** "1.234,50" vira "1,234.50" onde os números se escrevem assim. */
export const numeroDoServidor = (texto) => (LOCALE_NUMEROS === "pt-BR" ? texto : texto.replace(/[.,]/g, (c) => (c === "." ? "," : ".")));

/**
 * Traduz uma frase que o servidor já mandou pronta, com nomes e números dentro.
 * O que não estiver no dicionário continua em português.
 */
export function tServidor(texto) {
  if (IDIOMA === "pt" || typeof texto !== "string" || !texto) return texto;
  return emPartes(texto).replace(/R\$ \d[\d.,]*\d/g, numeroDoServidor);
}

export function guardarIdioma(valor) {
  localStorage.setItem(CHAVE, valor);
}

/** A escolha feita na tela de entrada, que vale para a conta de quem entrar. */
export const escolhaNaEntrada = {
  ler: () => sessionStorage.getItem(CHAVE_ESCOLHA),
  guardar: (valor) => sessionStorage.setItem(CHAVE_ESCOLHA, valor),
  limpar: () => sessionStorage.removeItem(CHAVE_ESCOLHA),
};
