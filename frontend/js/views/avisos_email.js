/**
 * O bloco "Avisos por e-mail" de empréstimos, transferências, contratos e impressoras.
 * @module views/avisos_email
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { el, toast, dialog, mostrarErro } from "../ui.js";
import { avisoSemSmtp, campoEmails, chaveLiga, EMAIL } from "./relatorios_comum.js";

// [campo, texto antes do número, texto depois, valor sugerido, máximo]; sem número, só o texto.
const MOMENTOS = {
  emprestimo: [["antes", "Antes da devolução:", "dias antes", 3, 365], ["no_dia", "No dia da devolução"], ["atraso", "Em atraso: repetir a cada", "dia(s), até devolver", 1, 365]],
  transferencia: [["aprovacao", "Aguardando aprovação"], ["decisao", "Aprovada ou recusada"], ["envio", "Saiu para entrega"], ["recebimento", "Recebida no destino"]],
  contrato: [["antes", "Primeiro aviso:", "dias antes do fim", 30, 365], ["lembrete", "Lembrete:", "dias antes do fim", 7, 365], ["ultimo_dia", "No último dia do contrato"]],
  impressora: [["toner", "Toner ou tinta abaixo de", "%", 15, 99], ["estoque", "Estoque de suprimento no mínimo"], ["pecas", "Peça ou coletor no fim"]],
};

/** Os valores com que o cadastro abre: os últimos que a pessoa usou, ou tudo ligado. */
export const carregarAvisos = (tipo, id) => api.get(`/avisos-email/${tipo}${id ? `/${id}` : ""}`);

function momento([campo, texto, depois, sugerido, maximo], valor) {
  const marca = el("input", { type: "checkbox" });
  marca.checked = depois ? valor != null : !!valor;
  const numero = depois ? el("input", { type: "number", min: "1", max: String(maximo), step: "1", value: String(valor ?? sugerido), "aria-label": `${texto} ${depois}` }) : null;
  if (numero) {
    marca.addEventListener("change", () => { numero.disabled = !marca.checked; });
    numero.disabled = !marca.checked;
  }
  return {
    campo,
    elemento: el("div", { class: "ae-momento" }, el("label", {}, marca, el("span", {}, texto)), numero, depois ? el("span", {}, depois) : null),
    /** `undefined` quando o número não vale. */
    ler() {
      if (!depois) return marca.checked;
      if (!marca.checked) return null;
      const n = numero.valueAsNumber;
      if (Number.isInteger(n) && n >= 1 && n <= maximo) return n;
      toast(`${texto.replace(/:$/, "")}: use um número de 1 a ${maximo}`);
      numero.focus();
      return undefined;
    },
  };
}

/** Quem está com o equipamento: usa o e-mail da conta, ou pede um. */
function blocoPessoa(avisos) {
  const nome = el("b");
  const conta = el("small");
  const digitado = el("input", { type: "email", placeholder: "E-mail da pessoa (opcional)", "aria-label": "E-mail da pessoa", autocomplete: "off", maxlength: "160", value: avisos.pessoa_email || "" });
  const campo = el("div", { class: "field" }, digitado);
  let daConta = null;
  const { chave, elemento } = chaveLiga("", avisos.pessoa, el("div"));
  chave.addEventListener("change", desenhar);
  elemento.querySelector("b").replaceWith(el("span", { class: "ae-pessoa" }, nome, conta));
  function desenhar() {
    conta.textContent = daConta || "";
    campo.hidden = !!daConta || !chave.checked;
  }
  return {
    elemento: el("div", { class: "ae-cartao" }, elemento, campo),
    definir(pessoa) {
      nome.textContent = pessoa?.nome || "Pessoa do empréstimo";
      daConta = pessoa?.email || null;
      desenhar();
    },
    /** `null` quando o e-mail digitado não vale. */
    ler() {
      const email = daConta ? "" : digitado.value.trim();
      if (chave.checked && email && !EMAIL.test(email)) { toast("Confira o e-mail da pessoa"); digitado.focus(); return null; }
      return { pessoa: chave.checked, pessoa_email: chave.checked && email ? email : null, recebe: chave.checked && !!(daConta || email) };
    },
  };
}

/**
 * @param {string} tipo emprestimo, transferencia, contrato ou impressora
 * @param {object} dados o que `carregarAvisos` devolveu
 * @returns {{elemento: HTMLElement, ler: () => Promise<object|null>, definirPessoa?: (p: object) => void}}
 *   `ler` devolve `null` depois de dizer na tela o que falta.
 */
export function blocoAvisos(tipo, dados) {
  const a = dados.avisos;
  const para = campoEmails(dados, a.emails, "");
  const momentos = MOMENTOS[tipo].map((m) => momento(m, a[m[0]]));
  const pessoa = tipo === "emprestimo" ? blocoPessoa(a) : null;
  pessoa?.definir(dados.pessoa);
  const ti = pessoa ? chaveLiga("TI", a.ti, para.elemento) : null;
  const campos = el("div", { class: "rm-envio-campos" },
    dados.email_pronto ? null : avisoSemSmtp("Pode preencher: os avisos começam a sair assim que o SMTP for configurado."),
    el("div", { class: "ae-colunas" },
      el("div", {}, el("h4", {}, "Quem recebe"), ...(pessoa ? [pessoa.elemento, el("div", { class: "ae-cartao" }, ti.elemento, para.elemento)] : [para.elemento])),
      el("div", {}, el("h4", {}, "Quando avisar"), el("div", { class: "ae-momentos" }, ...momentos.map((m) => m.elemento)))));
  const { chave, elemento: linha } = chaveLiga("Avisos por e-mail", a.ativo, campos);

  return {
    elemento: el("div", { class: `ae-bloco ae-${tipo}` }, linha, campos),
    definirPessoa: pessoa?.definir,
    async ler() {
      // Desligado guarda o que estava, para voltar igual quando religar.
      if (!chave.checked) return { ...a, ativo: false };
      const saida = { ativo: true };
      const quem = pessoa?.ler();
      if (quem === null) return null;
      if (quem) Object.assign(saida, { pessoa: quem.pessoa, pessoa_email: quem.pessoa_email, ti: ti.chave.checked });
      if (!ti || ti.chave.checked) {
        saida.emails = await para.ler();
        if (!saida.emails) return null;
      } else {
        saida.emails = a.emails;
        if (!quem.recebe) { toast("Informe quem recebe os avisos, ou desligue a chave"); return null; }
      }
      for (const m of momentos) {
        saida[m.campo] = m.ler();
        if (saida[m.campo] === undefined) return null;
      }
      if (!momentos.some((m) => saida[m.campo])) { toast("Escolha quando avisar, ou desligue a chave"); return null; }
      return saida;
    },
  };
}

/** Muda os avisos de algo já cadastrado, numa janela. */
export async function editarAvisos(tipo, id, titulo) {
  let dados;
  try { dados = await carregarAvisos(tipo, id); } catch (e) { mostrarErro(e, "abrir os avisos"); return; }
  // Nunca teve avisos: mostra desligado, que é como está hoje.
  if (!dados.configurado) dados.avisos.ativo = false;
  const bloco = blocoAvisos(tipo, dados);
  dialog({
    title: titulo, wide: true, body: bloco.elemento,
    actions: [{ label: "Cancelar", variant: "text" }, { label: "Salvar", variant: "filled", onClick: async (fechar) => {
      const avisos = await bloco.ler();
      if (!avisos) return;
      try {
        await api.request("PUT", `/avisos-email/${tipo}/${id}`, { body: avisos, enfileirar: false });
        fechar();
        toast(avisos.ativo ? "Avisos por e-mail salvos" : "Avisos por e-mail desligados");
      } catch (e) { mostrarErro(e, "salvar os avisos"); }
    } }],
  });
}

/** O cartão da ficha da impressora. */
export async function cartaoAvisosImpressora(id) {
  const dados = await carregarAvisos("impressora", id);
  if (!dados.configurado) dados.avisos.ativo = false;
  const bloco = blocoAvisos("impressora", dados);
  const salvar = (plantaToda) => async (ev) => {
    const botao = ev.currentTarget;
    const avisos = await bloco.ler();
    if (!avisos) return;
    botao.disabled = true;
    try {
      const r = await api.request("PUT", `/avisos-email/impressora/${id}${plantaToda ? "?planta_toda=true" : ""}`, { body: avisos, enfileirar: false });
      toast(plantaToda ? `Avisos salvos em ${r.quantidade} impressora${r.quantidade === 1 ? "" : "s"}` : avisos.ativo ? "Avisos por e-mail salvos" : "Avisos por e-mail desligados");
    } catch (e) { mostrarErro(e, "salvar os avisos"); }
    botao.disabled = false;
  };
  const confirmar = (ev) => {
    const botao = ev.currentTarget;
    dialog({
      title: "Usar em todas as impressoras da planta?",
      body: el("p", { style: "margin:0" }, "Os avisos por e-mail das outras impressoras desta planta serão trocados pelos desta tela."),
      actions: [{ label: "Cancelar", variant: "text" }, { label: "Usar em todas", variant: "filled", onClick: (fechar) => { fechar(); salvar(true)({ currentTarget: botao }); } }],
    });
  };
  return el("section", { class: "card ae-ficha" }, bloco.elemento,
    state.canWrite ? el("div", { class: "ae-acoes" },
      el("button", { type: "button", class: "btn text", onclick: confirmar }, "Usar em todas as impressoras da planta"),
      el("button", { type: "button", class: "btn filled", onclick: salvar(false) }, "Salvar")) : null);
}
