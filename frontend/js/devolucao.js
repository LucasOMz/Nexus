/**
 * Devolução de quem está saindo: as peças que a tela do RH e a fila da TI dividem.
 * @module devolucao
 */
import { api } from "./api.js";
import { iniciais } from "./donos.js";
import { el, icon, fmtDate, mostrarErro } from "./ui.js";
import { LOCALE, plural, t, tServidor } from "./idioma.js";

export const RECEBIDO = ["devolvido", "dano"];
export const QUEM_ENTREGA = [["pessoa", t("A própria pessoa")], ["gestor", t("O gestor")], ["rh", t("O RH")]];

/** O que vem depois da barra (`#/rh/48`) e depois da interrogação (`#/rh?pessoa=3`). */
export function endereco() {
  const [caminho, consulta] = location.hash.replace(/^#\/?/, "").split("?");
  return { id: Number(caminho.split("/")[1]) || null, params: new URLSearchParams(consulta || "") };
}

export const ic = (nome, tamanho = 18) => el("span", { class: "fn-ic", html: icon(nome, tamanho) });
const selo = (tipo, texto) => el("span", { class: `ac-et ${tipo}` }, texto);
export const hora = (iso) => new Date(iso).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
export const dataHora = (iso) => (iso ? t("{data} às {hora}", { data: fmtDate(iso), hora: hora(iso) }) : t("Sem data"));

/** Dias do calendário até a data: 0 é hoje, negativo já passou. */
export function diasAte(iso) {
  const dia = (d) => Date.UTC(d.getFullYear(), d.getMonth(), d.getDate());
  return Math.round((dia(new Date(iso)) - dia(new Date())) / 86400000);
}

export function topo(titulo, sub, ...acoes) {
  return el("div", { class: "dv-topo" },
    el("div", {}, el("h1", { class: "page-title" }, titulo), el("p", { class: "page-sub" }, ...[sub].flat())),
    el("div", { class: "dv-acoes" }, ...acoes));
}
export const trilha = (rota, nome, atual) => [el("a", { class: "fa-link", href: rota }, nome), ` › ${atual}`];

export function pessoa(p, comPlanta = false) {
  const partes = [p.login, p.matricula ? t("Matrícula {n}", { n: p.matricula }) : null, p.departamento, comPlanta ? p.planta : null];
  return el("div", { class: "dv-pessoa" }, el("span", { class: "dn-a", "aria-hidden": "true" }, iniciais(p.nome)),
    el("div", {}, el("b", {}, p.nome), el("small", {}, partes.filter(Boolean).join(" · "))));
}

const ICONES = [[/notebook|laptop/i, "notebook"], [/monitor|tela|tv|projetor/i, "tela"], [/celular|smartphone|tablet|coletor/i, "celular"],
  [/impressora|multifuncional/i, "print"], [/telefone|headset/i, "telefone"]];
export function iconeDoItem(i) {
  const achado = ICONES.find(([regra]) => regra.test(`${i.tipo || ""} ${i.origem === "rh" ? i.nome : ""}`));
  return el("span", { class: "dv-icone", html: icon(achado ? achado[1] : "ativos", 18) });
}
export const equipamento = (i) => el("div", { class: "dv-pessoa" }, iconeDoItem(i),
  el("div", {}, el("b", {}, i.nome), el("small", {}, i.origem === "rh" ? t("Informado pelo RH") : i.tipo || t("Equipamento"))));

export function seloDoPedido(p) {
  if (p.situacao === "atrasado") {
    const dias = -diasAte(p.saida_em);
    return selo("perde", dias > 0 ? plural(dias, "Atrasado {n} dia", "Atrasado {n} dias") : t("Atrasado"));
  }
  return { pendente: () => selo("mudou", t("Pendente")), conferencia: () => selo("satelite", t("Em conferência")),
    concluido: () => selo("ganha", t("Concluído")), cancelado: () => selo("fn-neutro", t("Cancelado")) }[p.situacao]();
}
export function seloDoItem(i) {
  return { pendente: () => selo("mudou", t("A devolver")), devolvido: () => selo("ganha", t("Devolvido")),
    dano: () => selo("perde", t("Com dano")), faltando: () => selo("perde", t("Não devolvido")) }[i.situacao]();
}

/** O que conferir no celular recebido: [título, por quê, nome curto do que falta]. */
export function textoDaVerificacao(v) {
  return { conta: [t("Conta Google ou iCloud removida"), t("Sem isso, o aparelho fica travado para a próxima pessoa."), t("remover a conta Google ou iCloud")],
    apagado: [t("Aparelho apagado"), t("Voltou para a configuração de fábrica."), t("apagar o aparelho")],
    chip: [t("Chip {numero} devolvido", { numero: v.numero }), t("A linha fica guardada, pronta para outra pessoa."), t("chip {numero}", { numero: v.numero })] }[v.chave];
}
/** "Falta no SM-0031: apagar o aparelho, chip (11) 90000-0012." */
export const faltaNoAparelho = (codigo, verificacoes) => t("Falta no {item}: {falta}.", { item: codigo,
  falta: verificacoes.filter((v) => !v.ok).map((v) => textoDaVerificacao(v)[2]).join(", ") });

/** "Notebook, monitor e celular"; um só vai com o patrimônio. */
export function nomesDosItens(itens) {
  if (!itens.length) return t("Nada a recolher");
  const nome = (i) => i.tipo || i.nome;
  if (itens.length === 1) return [...new Set([nome(itens[0]), itens[0].patrimonio])].filter(Boolean).join(" ");
  const nomes = itens.map((i, n) => (n && i.tipo && !/^\p{Lu}{2}/u.test(i.tipo) ? i.tipo[0].toLowerCase() + i.tipo.slice(1) : nome(i)));
  if (nomes.length > 3) nomes.splice(2, nomes.length, plural(itens.length - 2, "mais {n}", "mais {n}"));
  return new Intl.ListFormat(LOCALE, { type: "conjunction" }).format(nomes);
}

/** Tabela que no celular vira uma lista de blocos. */
export function tabela(titulos, linhas) {
  return el("table", { class: "dv-tabela" },
    titulos ? el("thead", {}, el("tr", {}, ...titulos.map((r) => el("th", { scope: "col" }, r)))) : null,
    el("tbody", {}, ...linhas.map((celulas) => el("tr", {}, ...celulas.map((c) => el("td", {}, ...[c].flat()))))));
}

export function abas(rotulo, opcoes, atual, aoTrocar) {
  return el("div", { class: "ac-abas", role: "group", "aria-label": rotulo }, ...opcoes.map(([chave, nome]) => el("button", {
    type: "button", class: chave === atual ? "on" : null, "aria-pressed": String(chave === atual), onclick: () => aoTrocar(chave) }, nome)));
}

/** Uma escolha entre poucas. `aoEscolher` recebe o valor. */
export function opcoes(rotulo, lista, atual, aoEscolher, tons = {}) {
  const botoes = lista.map(([valor, nome]) => el("button", { type: "button", "data-valor": valor,
    onclick: () => { marcar(valor); aoEscolher(valor); } }, nome));
  const marcar = (valor) => botoes.forEach((b) => {
    const on = b.dataset.valor === valor;
    b.className = on ? `on ${tons[valor] || ""}` : "";
    b.setAttribute("aria-pressed", String(on));
  });
  marcar(atual);
  return el("div", { class: "dv-opcoes", role: "group", "aria-label": rotulo }, ...botoes);
}

export async function baixarComprovante(base, id, botao) {
  botao.disabled = true;
  try {
    const url = await api.blob(`${base}/${id}/comprovante`);
    const link = el("a", { href: url, download: `comprovante-devolucao-${id}.pdf` });
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  } catch (e) { mostrarErro(e, t("baixar o arquivo")); }
  botao.disabled = false;
}
export const botaoComprovante = (base, id) => el("button", { type: "button", class: "btn filled", html: icon("download", 18),
  onclick: (e) => baixarComprovante(base, id, e.currentTarget) }, t("Baixar comprovante"));

/** Os itens que contam: o que foi devolvido por outra tela sai da lista. */
export const itensDoPedido = (p) => p.lista.filter((i) => i.situacao !== "fora");

function resumoDaConferencia(itens) {
  const conta = (s) => itens.filter((i) => i.situacao === s).length;
  const ordem = conta("devolvido"), dano = conta("dano"), falta = conta("faltando"), resta = conta("pendente");
  return [ordem ? plural(ordem, "{n} em ordem", "{n} em ordem") : null, dano ? plural(dano, "{n} com dano", "{n} com dano") : null,
    falta ? plural(falta, "{n} não devolvido", "{n} não devolvidos") : null, resta ? plural(resta, "falta {n}", "faltam {n}") : null].filter(Boolean).join(" · ");
}

/** Os quatro passos do pedido, do que já foi feito ao que falta. */
export function andamento(p) {
  const itens = itensDoPedido(p), assinado = (nome, iso) => [nome, dataHora(iso)].filter(Boolean).join(" · ");
  const conferidos = itens.filter((i) => i.conferido_em).sort((a, b) => a.conferido_em.localeCompare(b.conferido_em));
  const recebidos = conferidos.filter((i) => RECEBIDO.includes(i.situacao));
  const fim = p.situacao === "concluido", passos = [];
  passos.push(["feito", p.pedido_do_rh ? t("RH solicitou") : t("TI começou sem pedido do RH"), assinado(p.aberto_por, p.criado_em)]);
  if (p.situacao === "cancelado") {
    passos.push(["feito", t("Solicitação cancelada"), assinado(p.encerrado_por, p.encerrado_em)]);
  } else {
    if (recebidos.length) passos.push(["feito", t("TI recebeu"), assinado(recebidos[0].conferido_por, recebidos[0].conferido_em)]);
    else if (fim) passos.push(["feito", t("TI recebeu"), t("Nenhum equipamento")]);
    else passos.push(["agora", t("TI recebe os equipamentos"), p.saida_em ? t("Até {quando}", { quando: dataHora(p.saida_em) }) : t("Sem data")]);
    const resumo = resumoDaConferencia(itens);
    if (fim) passos.push(["feito", t("TI conferiu"), resumo || t("Nada a conferir")]);
    else passos.push([recebidos.length ? "agora" : "", t("TI confere"), conferidos.length ? resumo : t("Estado e acessórios")]);
    passos.push(fim ? ["feito", p.justificativa ? t("Encerrado com pendência") : t("Concluído"), assinado(p.encerrado_por, p.encerrado_em)]
      : ["", t("Concluído"), t("O comprovante aparece aqui")]);
  }
  return el("section", { class: "card dv-cartao" }, el("h2", {}, t("Andamento")),
    el("ol", { class: "dv-passos" }, ...passos.map(([estado, titulo, sub], n) => el("li", {},
      el("span", { class: `dv-bola ${estado}`, "aria-hidden": "true", html: estado === "feito" ? icon("check", 14) : String(n + 1) }),
      el("div", {}, el("b", {}, titulo), el("small", {}, sub))))),
    p.justificativa ? el("div", { class: "dv-justificativa" }, el("small", {}, t("Justificativa da TI")), el("p", {}, p.justificativa)) : null);
}

function estadoDoItem(i) {
  const faltou = (i.acessorios || []).filter((a) => !a.ok && !a.chave).map((a) => a.rotulo);
  const noAparelho = (i.acessorios || []).filter((a) => !a.ok && a.chave).map((a) => textoDaVerificacao(a)[2]);
  const notas = [i.observacao, faltou.length ? t("Sem: {itens}", { itens: faltou.join(", ") }) : null,
    noAparelho.length ? t("Falta: {itens}", { itens: noAparelho.join(", ") }) : null].filter(Boolean);
  return [seloDoItem(i), notas.length ? el("small", {}, notas.join(" · ")) : ""];
}

/** A solicitação para ler: quem, quando, os itens e o andamento. */
export function detalhe(p) {
  const itens = itensDoPedido(p);
  const nome = new Map(QUEM_ENTREGA).get(p.quem_entrega);
  const saida = p.saida_em ? new Date(p.saida_em).toLocaleDateString(LOCALE, { weekday: "long" }).replace("-feira", "") : null;
  const dado = (rotulo, valor) => el("div", {}, el("small", {}, rotulo), el("b", {}, valor));
  return el("div", { class: "dv-duo" },
    el("section", { class: "card dv-cartao" },
      el("div", { class: "dv-cab" }, pessoa(p, true), seloDoPedido(p)),
      el("div", { class: "dv-dados" },
        dado(t("Data da saída"), saida ? `${saida[0].toUpperCase()}${saida.slice(1)}, ${dataHora(p.saida_em)}` : t("Sem data")),
        p.pedido_do_rh ? dado(t("Quem entrega"), nome) : null,
        p.recado ? dado(t("Recado para a TI"), p.recado) : null),
      itens.length ? tabela([t("Equipamento"), t("Patrimônio"), t("Situação")], itens.map((i) => [equipamento(i), el("b", {}, i.patrimonio || "—"), p.situacao === "cancelado" ? "—" : estadoDoItem(i)]))
        : el("p", { class: "muted" }, t("Nenhum equipamento no nome desta pessoa."))),
    andamento(p));
}

export function carregando(root) {
  root.replaceChildren(el("p", { class: "muted", role: "status" }, t("Carregando…")));
}
export function naoAbriu(root, rota, nome, erro) {
  root.replaceChildren(topo(nome, trilha(rota, nome, t("Solicitação"))), el("section", { class: "card dv-cartao", role: "alert" }, tServidor(erro.message)));
}
/** O número do menu e o do sino mudam junto com o pedido. */
export function avisarMudanca() {
  window.dispatchEvent(new CustomEvent("nexus:desligamentos"));
  window.dispatchEvent(new CustomEvent("nexus:avisos-lidos"));
}
