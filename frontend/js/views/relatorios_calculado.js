/**
 * Campo calculado: tempo entre datas, conta ou textos juntos, criado no próprio relatório.
 * @module views/relatorios_calculado
 */
import { api } from "../api.js";
import { el, icon, toast, dialog, mostrarErro } from "../ui.js";
import { t, tServidor } from "../idioma.js";

export const GRUPO_CALCULADOS = t("Campos calculados");
const MAX = 10;
const OPERACOES = [["mais", t("mais (+)")], ["menos", t("menos (−)")], ["vezes", t("vezes (×)")], ["dividido", t("dividido por (÷)")]];
const TIPOS = [["tempo", t("Tempo entre datas"), "calendario"], ["conta", t("Conta"), "plus"], ["texto", t("Juntar textos"), "lista"]];

/** Como o campo aparece nas listas da tela. As regras de soma e grupo são as mesmas do servidor. */
export function campoDe(calc, campos) {
  const [a, b] = [calc.a, calc.b].map((k) => campos.find((c) => c.chave === k));
  const base = { chave: calc.id, rotulo: calc.nome, grupo: GRUPO_CALCULADOS, opcoes: [], unidade: "", somar: false, agrupavel: false, so_filtro: false, so_coluna: false };
  if (calc.tipo === "tempo") return { ...base, tipo: "numero", unidade: tServidor(calc.unidade), agrupavel: calc.unidade !== "dias" };
  if (calc.tipo === "texto") return { ...base, tipo: "texto", so_coluna: true };
  const soma = calc.op === "mais" || calc.op === "menos";
  const unidade = !soma && b?.unidade ? (calc.op === "dividido" ? "" : a?.unidade || b.unidade) : a?.unidade || "";
  const somar = soma ? a?.somar && (!b || b.somar) : calc.op === "vezes" ? a?.somar || b?.somar : a?.somar && !b;
  return { ...base, tipo: "numero", unidade, somar: !!somar };
}

/**
 * Cria ou muda um campo calculado.
 * @param {{assunto: object, calculados: object[], atual?: object, aoSalvar: (calc: object) => void}} opcoes
 *   `assunto` traz só os campos do sistema: um calculado não usa outro calculado.
 */
export function abrirCalculado({ assunto, calculados, atual, aoSalvar }) {
  if (!atual && calculados.length >= MAX) { toast(t("Um relatório pode ter até {MAX} campos calculados", { MAX })); return; }
  const de = (...tipos) => assunto.campos.filter((c) => !c.so_filtro && tipos.includes(c.tipo));
  const datas = de("data");
  const numeros = de("numero");
  const textos = de("texto", "versao");
  const servem = { tempo: datas.length, conta: numeros.length, texto: textos.length > 1 };
  const possiveis = TIPOS.filter(([tipo]) => servem[tipo]);
  if (!possiveis.length) { toast(t("Este assunto não tem campos para calcular")); return; }

  const livre = Math.max(0, ...calculados.map((c) => Number(c.id.slice(5)))) + 1;
  const inicial = datas.find((c) => /compra/i.test(c.rotulo_pt)) || datas.find((c) => !/garantia|prevista|prazo|validade|fim/i.test(c.rotulo_pt)) || datas[0];
  const c = atual ? { ...atual } : { id: `calc_${livre}`, nome: "", tipo: possiveis[0][0], a: null, b: null, unidade: "anos", op: "vezes", numero: null };
  let comNumero = !atual || atual.numero !== null;
  let nomeProprio = !!atual;

  const nome = el("input", { type: "text", maxlength: "60", value: c.nome, placeholder: t("Nome do campo") });
  nome.addEventListener("input", () => { nomeProprio = !!nome.value.trim(); });
  const partes = el("div", {});
  const previa = el("p", { class: "muted rm-previa", role: "status" });
  const botoes = possiveis.map(([tipo, rotulo, ic]) => el("button", { type: "button", html: `${icon(ic, 16)} ${rotulo}`, onclick: () => { c.tipo = tipo; preparar(); desenhar(); } }));

  /** Ao trocar de tipo, começa com campos que servem para ele. */
  function preparar() {
    const lista = { tempo: datas, conta: numeros, texto: textos }[c.tipo];
    const serve = (k) => lista.some((x) => x.chave === k);
    if (c.tipo === "tempo") {
      if (!serve(c.a) && !serve(c.b)) { c.a = inicial.chave; c.b = null; }
      if (!serve(c.a)) c.a = null;
      if (!serve(c.b)) c.b = null;
      return;
    }
    if (!serve(c.a)) c.a = (lista.find((x) => x.somar) || lista[0]).chave;
    if (!serve(c.b)) c.b = lista.find((x) => x.chave !== c.a)?.chave || c.a;
  }

  function sugerirNome() {
    if (nomeProprio) return;
    const r = (k) => assunto.campos.find((x) => x.chave === k)?.rotulo || "";
    // No meio da frase, "Data da compra" vira "data da compra"; "IP" continua "IP".
    const meio = (k) => (/^.[a-zà-ú]/.test(r(k)) ? r(k)[0].toLowerCase() + r(k).slice(1) : r(k));
    nome.value = c.tipo === "tempo" ? (!c.b ? t("Tempo desde {campo}", { campo: meio(c.a) }) : !c.a ? t("Falta para {campo}", { campo: meio(c.b) }) : t("De {campo} até {outro}", { campo: meio(c.a), outro: meio(c.b) }))
      : c.tipo === "texto" ? t("{campo} e {outro}", { campo: r(c.a), outro: meio(c.b) }) : comNumero ? t("{campo} calculado", { campo: r(c.a) }) : t("{campo} e {outro}", { campo: r(c.a), outro: meio(c.b) });
    nome.value = nome.value.slice(0, 60);
  }

  const selecao = (rotulo, opcoes, valor, aoMudar) => {
    const s = el("select", {}, ...opcoes.map(([v, texto]) => el("option", { value: v }, texto)));
    s.value = valor;
    s.addEventListener("change", () => { aoMudar(s.value); desenhar(); });
    return el("div", { class: "field" }, el("label", {}, rotulo), s);
  };
  const nomes = (lista) => lista.map((x) => [x.chave, x.rotulo]);

  function desenhar() {
    botoes.forEach((b, i) => b.setAttribute("aria-pressed", String(possiveis[i][0] === c.tipo)));
    if (c.tipo === "tempo") {
      const comHoje = [["", t("Hoje")], ...nomes(datas)];
      partes.replaceChildren(el("div", { class: "rm-tres" },
        selecao(t("De"), comHoje, c.a || "", (v) => { c.a = v || null; if (!v && !c.b) c.b = inicial.chave; }),
        selecao(t("Até"), comHoje, c.b || "", (v) => { c.b = v || null; if (!v && !c.a) c.a = inicial.chave; }),
        selecao(t("Mostrar em"), [["anos", t("Anos completos")], ["meses", t("Meses completos")], ["dias", t("Dias")]], c.unidade, (v) => { c.unidade = v; })));
    } else if (c.tipo === "conta") {
      const numero = el("input", { type: "number", step: "any", value: c.numero ?? "", placeholder: t("Ex.: 0,8") });
      numero.addEventListener("input", () => { c.numero = numero.value === "" ? null : Number(numero.value); conferir(); });
      partes.replaceChildren(el("div", { class: "rm-tres" },
        selecao(t("Campo"), nomes(numeros), c.a, (v) => { c.a = v; }), selecao(t("Conta"), OPERACOES, c.op, (v) => { c.op = v; }),
        selecao(t("Com"), [["", t("Um número")], ...nomes(numeros)], comNumero ? "" : c.b, (v) => { comNumero = !v; if (v) c.b = v; })),
      comNumero ? el("div", { class: "field" }, el("label", {}, t("Número")), numero) : "");
    } else {
      partes.replaceChildren(el("div", { class: "rm-duas" }, selecao(t("Primeiro"), nomes(textos), c.a, (v) => { c.a = v; }), selecao(t("Depois"), nomes(textos), c.b, (v) => { c.b = v; })));
    }
    sugerirNome();
    conferir();
  }

  const pronto = () => ({ id: c.id, nome: nome.value.trim() || t("Campo"), tipo: c.tipo, a: c.a, b: c.tipo === "conta" && comNumero ? null : c.b,
    unidade: c.unidade, op: c.op, numero: c.tipo === "conta" && comNumero ? c.numero : null });
  const consultar = (calc) => api.request("POST", "/relatorios/montador/consultar", { enfileirar: false, body: { limite: 3,
    definicao: { assunto: assunto.chave, campos: [calc.id], calculados: [calc], filtro: { juntar: "todas", itens: [
      // A prévia mostra registros que têm o que calcular.
      ...[calc.a, calc.b].filter(Boolean).map((campo) => ({ campo, op: "preenchido", valor: null }))] } } } });

  let pedido = 0;
  let espera;
  /** Mostra exemplos do resultado com registros de verdade. */
  function conferir() {
    clearTimeout(espera);
    const meu = ++pedido;
    const calc = pronto();
    if (calc.tipo === "conta" && comNumero && calc.numero === null) { previa.textContent = t("Digite o número para ver um exemplo."); return; }
    espera = setTimeout(async () => {
      try {
        const r = await consultar(calc);
        if (meu !== pedido) return;
        const exemplos = r.linhas.map((l) => (calc.tipo === "texto" ? l.v[0] : tServidor(l.v[0])));
        previa.replaceChildren(...(exemplos.length ? [`${t("Exemplos:")} `, el("b", {}, exemplos.join(" · "))] : [t("Nenhum registro tem esses campos preenchidos.")]));
        previa.classList.remove("text-error");
      } catch (e) {
        if (meu !== pedido) return;
        previa.textContent = e.message;
        previa.classList.add("text-error");
      }
    }, 250);
  }

  dialog({
    title: atual ? t("Mudar campo calculado") : t("Criar campo calculado"), fixa: true,
    body: el("div", {}, possiveis.length > 1 ? el("div", { class: "rm-seg", role: "group", "aria-label": t("Tipo de campo"), style: `grid-template-columns:repeat(${possiveis.length},1fr)` }, ...botoes) : null,
      partes, el("div", { class: "field" }, el("label", {}, t("Nome do campo")), nome), previa),
    actions: [{ label: t("Cancelar"), variant: "text" }, { label: atual ? t("Salvar campo") : t("Criar campo"), variant: "filled", onClick: async (close) => {
      const calc = pronto();
      if (!nome.value.trim()) { toast(t("Dê um nome ao campo")); nome.focus(); return; }
      if (calc.tipo === "conta" && comNumero && calc.numero === null) { toast(t("Digite o número da conta")); return; }
      try { await consultar(calc); } catch (e) { mostrarErro(e, t("criar o campo")); return; }
      close();
      aoSalvar(calc);
    } }],
  });
  if (!atual) preparar();
  desenhar();
}
