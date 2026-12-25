/**
 * O bloco t("Avisos por e-mail") de empréstimos, transferências, contratos e impressoras.
 * @module views/avisos_email
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { el, toast, dialog, mostrarErro } from "../ui.js";
import { t, plural } from "../idioma.js";
import { avisoSemSmtp, campoEmails, chaveLiga, EMAIL } from "./relatorios_comum.js";

// [campo, texto antes do número, texto depois, valor sugerido, máximo]; sem número, só o texto.
const MOMENTOS = {
  emprestimo: [["antes", t("Antes da devolução:"), t("dias antes"), 3, 365], ["no_dia", t("No dia da devolução")], ["atraso", t("Em atraso: repetir a cada"), t("dia(s), até devolver"), 1, 365]],
  transferencia: [["aprovacao", t("Aguardando aprovação")], ["decisao", t("Aprovada ou recusada")], ["envio", t("Saiu para entrega")], ["recebimento", t("Recebida no destino")]],
  contrato: [["antes", t("Primeiro aviso:"), t("dias antes do fim"), 30, 365], ["lembrete", t("Lembrete:"), t("dias antes do fim"), 7, 365], ["ultimo_dia", t("No último dia do contrato")]],
  impressora: [["toner", t("Toner ou tinta abaixo de"), "%", 15, 99], ["estoque", t("Estoque de suprimento no mínimo")], ["pecas", t("Peça ou coletor no fim")]],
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
      toast(t("{campo}: use um número de 1 a {maximo}", { campo: texto.replace(/:$/, ""), maximo }));
      numero.focus();
      return undefined;
    },
  };
}

/** Quem está com o equipamento: usa o e-mail da conta, ou pede um. */
function blocoPessoa(avisos) {
  const nome = el("b");
  const conta = el("small");
  const digitado = el("input", { type: "email", placeholder: t("E-mail da pessoa (opcional)"), "aria-label": t("E-mail da pessoa"), autocomplete: "off", maxlength: "160", value: avisos.pessoa_email || "" });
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
      nome.textContent = pessoa?.nome || t("Pessoa do empréstimo");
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
  const ti = pessoa ? chaveLiga(t("TI"), a.ti, para.elemento) : null;
  const campos = el("div", { class: "rm-envio-campos" },
    dados.email_pronto ? null : avisoSemSmtp(t("Pode preencher: os avisos começam a sair assim que o SMTP for configurado.")),
    el("div", { class: "ae-colunas" },
      el("div", {}, el("h4", {}, t("Quem recebe")), ...(pessoa ? [pessoa.elemento, el("div", { class: "ae-cartao" }, ti.elemento, para.elemento)] : [para.elemento])),
      el("div", {}, el("h4", {}, t("Quando avisar")), el("div", { class: "ae-momentos" }, ...momentos.map((m) => m.elemento)))));
  const { chave, elemento: linha } = chaveLiga(t("Avisos por e-mail"), a.ativo, campos);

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
  try { dados = await carregarAvisos(tipo, id); } catch (e) { mostrarErro(e, t("abrir os avisos")); return; }
  // Nunca teve avisos: mostra desligado, que é como está hoje.
  if (!dados.configurado) dados.avisos.ativo = false;
  const bloco = blocoAvisos(tipo, dados);
  dialog({
    title: titulo, wide: true, body: bloco.elemento,
    actions: [{ label: "Cancelar", variant: "text" }, { label: t("Salvar"), variant: "filled", onClick: async (fechar) => {
      const avisos = await bloco.ler();
      if (!avisos) return;
      try {
        await api.request("PUT", `/avisos-email/${tipo}/${id}`, { body: avisos, enfileirar: false });
        fechar();
        toast(avisos.ativo ? t("Avisos por e-mail salvos") : t("Avisos por e-mail desligados"));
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
      toast(plantaToda ? plural(r.quantidade, "Avisos salvos em {n} impressora", "Avisos salvos em {n} impressoras") : avisos.ativo ? t("Avisos por e-mail salvos") : t("Avisos por e-mail desligados"));
    } catch (e) { mostrarErro(e, "salvar os avisos"); }
    botao.disabled = false;
  };
  const confirmar = (ev) => {
    const botao = ev.currentTarget;
    dialog({
      title: t("Usar em todas as impressoras da planta?"),
      body: el("p", { style: "margin:0" }, t("Os avisos por e-mail das outras impressoras desta planta serão trocados pelos desta tela.")),
      actions: [{ label: "Cancelar", variant: "text" }, { label: "Usar em todas", variant: "filled", onClick: (fechar) => { fechar(); salvar(true)({ currentTarget: botao }); } }],
    });
  };
  return el("section", { class: "card ae-ficha" }, bloco.elemento,
    state.podeEditar("ativos") ? el("div", { class: "ae-acoes" },
      el("button", { type: "button", class: "btn text", onclick: confirmar }, t("Usar em todas as impressoras da planta")),
      el("button", { type: "button", class: "btn filled", onclick: salvar(false) }, t("Salvar"))) : null);
}
