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
if (IDIOMA !== "pt") {
  try {
    textos = (await import(`./idiomas/${IDIOMA}.js`)).default;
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

export function guardarIdioma(valor) {
  localStorage.setItem(CHAVE, valor);
}

/** A escolha feita na tela de entrada, que vale para a conta de quem entrar. */
export const escolhaNaEntrada = {
  ler: () => sessionStorage.getItem(CHAVE_ESCOLHA),
  guardar: (valor) => sessionStorage.setItem(CHAVE_ESCOLHA, valor),
  limpar: () => sessionStorage.removeItem(CHAVE_ESCOLHA),
};
