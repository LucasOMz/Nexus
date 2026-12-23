/**
 * Campo calculado: tempo entre datas, conta ou textos juntos, criado no próprio relatório.
 * @module views/relatorios_calculado
 */
import { api } from "../api.js";
import { el, icon, toast, dialog, mostrarErro } from "../ui.js";

export const GRUPO_CALCULADOS = "Campos calculados";
const MAX = 10;
const OPERACOES = [["mais", "mais (+)"], ["menos", "menos (−)"], ["vezes", "vezes (×)"], ["dividido", "dividido por (÷)"]];
const TIPOS = [["tempo", "Tempo entre datas", "calendario"], ["conta", "Conta", "plus"], ["texto", "Juntar textos", "lista"]];

/** Como o campo aparece nas listas da tela. As regras de soma e grupo são as mesmas do servidor. */
export function campoDe(calc, campos) {
  const [a, b] = [calc.a, calc.b].map((k) => campos.find((c) => c.chave === k));
  const base = { chave: calc.id, rotulo: calc.nome, grupo: GRUPO_CALCULADOS, opcoes: [], unidade: "", somar: false, agrupavel: false, so_filtro: false, so_coluna: false };
  if (calc.tipo === "tempo") return { ...base, tipo: "numero", unidade: calc.unidade, agrupavel: calc.unidade !== "dias" };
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
  if (!atual && calculados.length >= MAX) { toast(`Um relatório pode ter até ${MAX} campos calculados`); return; }
  const de = (...tipos) => assunto.campos.filter((c) => !c.so_filtro && tipos.includes(c.tipo));
  const datas = de("data");
  const numeros = de("numero");
  const textos = de("texto", "versao");
  const servem = { tempo: datas.length, conta: numeros.length, texto: textos.length > 1 };
  const possiveis = TIPOS.filter(([t]) => servem[t]);
  if (!possiveis.length) { toast("Este assunto não tem campos para calcular"); return; }

  const livre = Math.max(0, ...calculados.map((c) => Number(c.id.slice(5)))) + 1;
  const inicial = datas.find((c) => /compra/i.test(c.rotulo)) || datas.find((c) => !/garantia|prevista|prazo|validade|fim/i.test(c.rotulo)) || datas[0];
  const c = atual ? { ...atual } : { id: `calc_${livre}`, nome: "", tipo: possiveis[0][0], a: null, b: null, unidade: "anos", op: "vezes", numero: null };
  let comNumero = !atual || atual.numero !== null;
  let nomeProprio = !!atual;

  const nome = el("input", { type: "text", maxlength: "60", value: c.nome, placeholder: "Nome do campo" });
  nome.addEventListener("input", () => { nomeProprio = !!nome.value.trim(); });
  const partes = el("div", {});
  const previa = el("p", { class: "muted rm-previa", role: "status" });
  const botoes = possiveis.map(([t, rotulo, ic]) => el("button", { type: "button", html: `${icon(ic, 16)} ${rotulo}`, onclick: () => { c.tipo = t; preparar(); desenhar(); } }));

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
    nome.value = c.tipo === "tempo" ? (!c.b ? `Tempo desde ${meio(c.a)}` : !c.a ? `Falta para ${meio(c.b)}` : `De ${meio(c.a)} até ${meio(c.b)}`)
      : c.tipo === "texto" ? `${r(c.a)} e ${meio(c.b)}` : comNumero ? `${r(c.a)} calculado` : `${r(c.a)} e ${meio(c.b)}`;
    nome.value = nome.value.slice(0, 60);
  }

  const selecao = (rotulo, opcoes, valor, aoMudar) => {
    const s = el("select", {}, ...opcoes.map(([v, t]) => el("option", { value: v }, t)));
    s.value = valor;
    s.addEventListener("change", () => { aoMudar(s.value); desenhar(); });
    return el("div", { class: "field" }, el("label", {}, rotulo), s);
  };
  const nomes = (lista) => lista.map((x) => [x.chave, x.rotulo]);

  function desenhar() {
    botoes.forEach((b, i) => b.setAttribute("aria-pressed", String(possiveis[i][0] === c.tipo)));
    if (c.tipo === "tempo") {
      const comHoje = [["", "Hoje"], ...nomes(datas)];
      partes.replaceChildren(el("div", { class: "rm-tres" },
        selecao("De", comHoje, c.a || "", (v) => { c.a = v || null; if (!v && !c.b) c.b = inicial.chave; }),
        selecao("Até", comHoje, c.b || "", (v) => { c.b = v || null; if (!v && !c.a) c.a = inicial.chave; }),
        selecao("Mostrar em", [["anos", "Anos completos"], ["meses", "Meses completos"], ["dias", "Dias"]], c.unidade, (v) => { c.unidade = v; })));
    } else if (c.tipo === "conta") {
      const numero = el("input", { type: "number", step: "any", value: c.numero ?? "", placeholder: "Ex.: 0,8" });
      numero.addEventListener("input", () => { c.numero = numero.value === "" ? null : Number(numero.value); conferir(); });
      partes.replaceChildren(el("div", { class: "rm-tres" },
        selecao("Campo", nomes(numeros), c.a, (v) => { c.a = v; }), selecao("Conta", OPERACOES, c.op, (v) => { c.op = v; }),
        selecao("Com", [["", "Um número"], ...nomes(numeros)], comNumero ? "" : c.b, (v) => { comNumero = !v; if (v) c.b = v; })),
      comNumero ? el("div", { class: "field" }, el("label", {}, "Número"), numero) : "");
    } else {
      partes.replaceChildren(el("div", { class: "rm-duas" }, selecao("Primeiro", nomes(textos), c.a, (v) => { c.a = v; }), selecao("Depois", nomes(textos), c.b, (v) => { c.b = v; })));
    }
    sugerirNome();
    conferir();
  }

  const pronto = () => ({ id: c.id, nome: nome.value.trim() || "Campo", tipo: c.tipo, a: c.a, b: c.tipo === "conta" && comNumero ? null : c.b,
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
    if (calc.tipo === "conta" && comNumero && calc.numero === null) { previa.textContent = "Digite o número para ver um exemplo."; return; }
    espera = setTimeout(async () => {
      try {
        const r = await consultar(calc);
        if (meu !== pedido) return;
        const exemplos = r.linhas.map((l) => l.v[0]);
        previa.replaceChildren(...(exemplos.length ? ["Exemplos: ", el("b", {}, exemplos.join(" · "))] : ["Nenhum registro tem esses campos preenchidos."]));
        previa.classList.remove("text-error");
      } catch (e) {
        if (meu !== pedido) return;
        previa.textContent = e.message;
        previa.classList.add("text-error");
      }
    }, 250);
  }

  dialog({
    title: atual ? "Mudar campo calculado" : "Criar campo calculado", fixa: true,
    body: el("div", {}, possiveis.length > 1 ? el("div", { class: "rm-seg", role: "group", "aria-label": "Tipo de campo", style: `grid-template-columns:repeat(${possiveis.length},1fr)` }, ...botoes) : null,
      partes, el("div", { class: "field" }, el("label", {}, "Nome do campo"), nome), previa),
    actions: [{ label: "Cancelar", variant: "text" }, { label: atual ? "Salvar campo" : "Criar campo", variant: "filled", onClick: async (close) => {
      const calc = pronto();
      if (!nome.value.trim()) { toast("Dê um nome ao campo"); nome.focus(); return; }
      if (calc.tipo === "conta" && comNumero && calc.numero === null) { toast("Digite o número da conta"); return; }
      try { await consultar(calc); } catch (e) { mostrarErro(e, "criar o campo"); return; }
      close();
      aoSalvar(calc);
    } }],
  });
  if (!atual) preparar();
  desenhar();
}
