/**
 * Relatórios no idioma da pessoa.
 *
 * Nomes de campos, situações e frases vêm do servidor em português, que é
 * também o idioma dos arquivos exportados. Aqui eles ganham tradução só para a
 * tela; o original fica guardado em `<chave>_pt`.
 * @module views/relatorios_idioma
 */
import { IDIOMA, LOCALE, LOCALE_NUMEROS, numeroDoServidor, plural, t, tServidor } from "../idioma.js";

const TEXTOS = ["rotulo", "grupo", "unidade", "singular", "plural", "exemplo", "titulo"];

function traduzir(dado, chaves = TEXTOS) {
  for (const k of chaves) {
    if (typeof dado[k] !== "string" || `${k}_pt` in dado) continue;
    dado[`${k}_pt`] = dado[k];
    dado[k] = tServidor(dado[k]);
  }
}

/** "Baixa" é prioridade nas atividades e saída do patrimônio nas movimentações. */
const opcaoVisivel = (campo, texto) => (IDIOMA !== "pt" && campo.chave === "tipo" && texto === "Baixa" ? t("Baixa de equipamento") : tServidor(texto));

/** Assuntos, campos, comparações, períodos e relatórios prontos. */
export function traduzirCatalogo(cat) {
  for (const a of cat.assuntos) {
    traduzir(a);
    for (const c of a.campos) {
      // Campo criado pela empresa fica com o nome que ela deu.
      traduzir(c, c.chave.startsWith("extra_") ? ["grupo"] : TEXTOS);
      c.rotulo_pt ??= c.rotulo;
      for (const o of c.opcoes) { o.rotulo_pt ??= o.rotulo; o.rotulo = opcaoVisivel(c, o.rotulo_pt); }
    }
  }
  for (const o of [...Object.values(cat.operadores).flat(), ...cat.periodos, ...cat.grupos.flatMap((g) => g.relatorios)]) traduzir(o);
  return cat;
}

const nomePadrao = (assunto) => `Relatório de ${assunto.rotulo_pt}`;
export { nomePadrao };

/** O nome que o próprio sistema deu aparece traduzido; o que a pessoa escreveu, não. */
export function nomeVisivel(cat, nome) {
  const a = cat.assuntos.find((x) => nomePadrao(x) === nome);
  if (a) return t("Relatório de {assunto}", { assunto: a.rotulo });
  return cat.grupos.flatMap((g) => g.relatorios).find((r) => r.titulo_pt === nome)?.titulo || nome;
}

/** O nome do sistema, se não foi mudado, continua gravado em português: ele também sai no arquivo. */
export const nomeParaGravar = (cat, digitado, original) => (digitado.trim() === nomeVisivel(cat, original) ? original : digitado.trim());

const pt = (campo) => campo.rotulo_pt ?? campo.rotulo;
const minuscula = (nome) => (/^.\p{Ll}/u.test(nome) ? nome[0].toLowerCase() + nome.slice(1) : nome);

/** O valor de uma célula. Texto livre é dado da empresa e não muda. */
export function valorVisivel(campo, valor) {
  if (IDIOMA === "pt" || !campo) return valor;
  if (campo.tipo === "opcao") return opcaoVisivel(campo, valor);
  if (campo.tipo === "numero") return typeof valor === "string" ? valor.split(" ").map((p) => (/^-?\d/.test(p) ? numeroDoServidor(p) : p === "R$" ? p : tServidor(p))).join(" ") : valor;
  return campo.tipo === "sim_nao" ? tServidor(valor) : valor;
}

/** O nome de uma linha, coluna ou grupo: um valor do campo, um mês, "Sem ..." ou "Outros". */
export function grupoVisivel(campo, nome) {
  if (IDIOMA === "pt" || !campo) return nome;
  const outros = /^Outros( \([\d.]+\))?$/.exec(nome);
  if (outros) return t("Outros") + (outros[1] || "");
  if (nome === `Sem ${pt(campo).toLowerCase()}`) return t("Sem {campo}", { campo: minuscula(campo.rotulo) });
  if (campo.tipo === "data") {
    const mes = /^(\p{L}+) de (\d{4})$/u.exec(nome);
    if (!mes) return tServidor(nome);
    const frase = t("{mes} de {ano}", { mes: t(mes[1].toLowerCase()), ano: mes[2] });
    return frase[0].toUpperCase() + frase.slice(1);
  }
  if (campo.tipo === "sim_nao") return `${campo.rotulo}: ${tServidor(nome.slice(pt(campo).length + 2))}`;
  return valorVisivel(campo, nome);
}

/** Avisos e notas são frases inteiras, uma depois da outra. */
export const frasesVisiveis = (texto) => (texto || "").split(/(?<=\.) /)
  .map((f) => tServidor(f).replace(/\b\d{1,3}(\.\d{3})+\b/g, numeroDoServidor)).join(" ");

/** Traduz a resposta do resumo cruzado e do gráfico. */
export function traduzirResumo(dados, resumo, campos, assunto) {
  if (IDIOMA === "pt") return dados;
  const linhas = campos.get(resumo.linhas.campo);
  const colunas = campos.get(resumo.colunas?.campo);
  const valor = resumo.calcular === "contar" ? null : campos.get(resumo.campo);
  const numero = (c) => { c.t = valorVisivel(valor, c.t); };
  const nomear = (g, campo) => { g.nome_pt = g.nome; g.nome = grupoVisivel(campo, g.nome); };
  for (const l of dados.linhas) { nomear(l, linhas); numero(l.total); l.celulas.forEach(numero); }
  for (const c of dados.colunas) { nomear(c, colunas); numero(c.total); }
  numero(dados.total_geral);
  dados.rotulo = linhas.rotulo;
  const conta = { media: t("média"), menor: t("menor"), maior: t("maior") }[resumo.calcular];
  dados.medida = valor ? valor.rotulo + (conta ? ` (${conta})` : "") : assunto.plural[0].toUpperCase() + assunto.plural.slice(1);
  const g = dados.grafico;
  for (const p of [...g.pontos, ...g.fatias]) { nomear(p, linhas); p.texto = valorVisivel(valor, p.texto); }
  g.total = valorVisivel(valor, g.total);
  g.nota = frasesVisiveis(g.nota);
  const por = linhas.tipo !== "data" ? "" : resumo.linhas.por === "ano" ? ` (${t("ano")})` : ` (${t("mês")})`;
  g.titulo = t("{medida} por {campo}", { medida: dados.medida, campo: minuscula(linhas.rotulo) + por });
  return dados;
}

const data = (iso) => new Date(`${String(iso).slice(0, 10)}T12:00`).toLocaleDateString(LOCALE);
const lista = (valor) => (Array.isArray(valor) ? valor : [valor]);

/** Uma condição do filtro em palavras, como o servidor escreve em português. */
function condicaoVisivel({ campo: chave, op, valor }, campos, periodos) {
  const c = campos.get(chave);
  if (!c) return "—";
  const campo = c.rotulo;
  if (c.tipo === "programa") {
    const { nome, versao } = valor;
    return { tem: t("Com {nome}", { nome }), nao_tem: t("Sem {nome}", { nome }), tem_anterior: t("{nome} anterior à versão {versao}", { nome, versao }),
      tem_minima: t("{nome} a partir da versão {versao}", { nome, versao }) }[op];
  }
  const numero = (v) => {
    const n = Number(String(v).replace(",", "."));
    const texto = Number.isNaN(n) ? v : n.toLocaleString(LOCALE_NUMEROS);
    return c.unidade === "R$" ? `R$ ${texto}` : c.unidade ? `${texto} ${c.unidade}` : texto;
  };
  const prazo = () => ({ dias: plural(Number(valor.n), "{n} dia", "{n} dias"), meses: plural(Number(valor.n), "{n} mês", "{n} meses"),
    anos: plural(Number(valor.n), "{n} ano", "{n} anos") }[valor.unidade]);
  const nomes = () => {
    const todos = lista(valor).map((v) => c.opcoes.find((o) => o.valor === v)?.rotulo || v);
    return todos.length > 4 ? t("{nomes} e mais {n}", { nomes: todos.slice(0, 4).join(", "), n: todos.length - 4 }) : todos.join(", ");
  };
  const simples = c.tipo === "data" ? data : numero;
  const frases = {
    vazio: () => t("vazio"), preenchido: () => t("preenchido"), sim: () => t("sim"), nao: () => t("não"), passou: () => t("já passou"),
    entre: () => t("de {inicio} a {fim}", { inicio: simples(valor[0]), fim: simples(valor[1]) }),
    minimo: () => t("no mínimo {valor}", { valor: numero(valor) }), maximo: () => t("até {valor}", { valor: numero(valor) }),
    igual: () => numero(valor), diferente: () => t("diferente de {valor}", { valor: numero(valor) }),
    periodo: () => tServidor(periodos.find((p) => p.valor === valor)?.rotulo),
    proximos: () => t("próximos {prazo}", { prazo: prazo() }), ate_proximos: () => t("já passou ou próximos {prazo}", { prazo: prazo() }),
    ultimos: () => t("últimos {prazo}", { prazo: prazo() }), ha_mais_de: () => t("há mais de {prazo}", { prazo: prazo() }),
    ate: () => t("até {valor}", { valor: data(valor) }), desde: () => t("a partir de {valor}", { valor: data(valor) }),
    um_destes: nomes, nenhum_destes: () => t("exceto {nomes}", { nomes: nomes() }),
    contem: () => t("contém {valor}", { valor }), nao_contem: () => t("não contém {valor}", { valor }), comeca: () => t("começa com {valor}", { valor }),
    anterior: () => t("anterior a {valor}", { valor }), minima: () => t("a partir de {valor}", { valor }),
  };
  return `${campo}: ${frases[op]?.() ?? valor}`;
}

/** Os textos dos filtros aplicados, um por item. Em português valem os do servidor. */
export function filtrosVisiveis(textos, filtro, campos, periodos) {
  if (IDIOMA === "pt" || textos.length !== filtro.itens.length) return textos;
  const descrever = (item, dentro) => {
    if (!item.itens) return condicaoVisivel(item, campos, periodos);
    const partes = item.itens.map((i) => descrever(i, true));
    const frase = partes.join(item.juntar === "todas" ? ` ${t("e")} ` : ` ${t("ou")} `);
    if (item.juntar === "nenhuma") return t("Nenhuma destas: {frase}", { frase });
    return dentro && partes.length > 1 ? `(${frase})` : frase;
  };
  return filtro.itens.map((i) => descrever(i, false));
}

/** Nas listas de departamento, sala e pessoa, só o "Sem ..." é texto do sistema. */
export const semCadastro = (nome) => (/^(Sem (departamento|categoria|sala|planta)|Equipe interna)$/.test(nome) ? tServidor(nome) : nome);

/** Traduz um relatório pronto. As colunas de situação trazem palavras do sistema; as outras, dados. */
export function traduzirPronto(dados) {
  traduzir(dados, ["titulo", "unidade", "fonte"]);
  if (IDIOMA === "pt") return dados;
  const doSistema = /^Por (status|situação|prazo|tipo)$/;
  for (const bloco of [dados.composicao, dados.ranking].filter(Boolean)) {
    const visivel = doSistema.test(bloco.titulo) ? tServidor : semCadastro;
    for (const i of bloco.itens) i.rotulo = visivel(i.rotulo);
    bloco.titulo = tServidor(bloco.titulo);
  }
  for (const d of dados.destaques) { 
    d.titulo = tServidor(d.titulo);
    const parte = /^([\d.]+) de ([\d.]+)$/.exec(d.texto || "");
    d.texto = parte ? t("{n} de {total}", { n: numeroDoServidor(parte[1]), total: numeroDoServidor(parte[2]) }) : tServidor(d.texto);
  }
  dados.agrupamentos = dados.agrupamentos.map(([k, r]) => [k, tServidor(r)]);
  const { colunas, linhas } = dados.tabela;
  for (const c of colunas) {
    if (c.tipo === "texto") {
      const visivel = ["status", "situacao", "tipo", "motivo"].includes(c.chave) ? tServidor : semCadastro;
      for (const l of linhas) l[c.chave] = visivel(l[c.chave]);
    }
    c.rotulo = tServidor(c.rotulo);
  }
  dados.tabela.rodape = tServidor(dados.tabela.rodape);
  return dados;
}
