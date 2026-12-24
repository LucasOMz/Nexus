/**
 * O que as telas de Relatórios dividem: baixar arquivo, menu, envio por e-mail.
 * @module views/relatorios_comum
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { el, icon, toast, dialog, mostrarErro } from "../ui.js";
import { LOCALE_NUMEROS, t, tServidor } from "../idioma.js";
import { nomeVisivel } from "./relatorios_idioma.js";

const DIAS_SEMANA = [t("Seg"), t("Ter"), t("Qua"), t("Qui"), t("Sex"), t("Sáb"), t("Dom")];
/** Situações com a mesma cor em toda tela e no PDF. */
// As mesmas cores do PDF (`CORES_SITUACAO`).
const CORES = {
  "#1e5bb8": ["Em uso", "Em andamento", "Em trânsito", "Retirado", "Em contagem", "Enviando", "Enviado", "Assinando"],
  "#0f7a4a": ["Estoque", "Aprovada", "Concluída", "Recebida", "Transferida sem aprovação", "Vistoriado", "Em dia", "Emitido", "Assinado", "Aprovado"],
  "#e0a33b": ["Manutenção", "Aberta", "Aguardando destino", "Aguardando administrador", "Devolvido", "Atenção", "Finalizada", "Rascunho", "Aguardando o computador", "Pendente", "Suspenso"],
  "#8e4fb8": ["Emprestado"],
  "#9aa5a0": ["Reservado", "Cancelada", "Cancelado", "Não iniciada", "Não enviado", "Substituído"],
  "#c62828": ["Descartado", "Atrasada", "Recusada", "Zerado", "Abaixo do mínimo", "Código vencido", "Link vencido", "Falha no envio", "Revogado", "Recusado"],
};
export const COR_SITUACAO = Object.fromEntries(Object.entries(CORES).flatMap(([cor, nomes]) => nomes.map((n) => [n, cor])));

/** "seg, qua, 08:00" ou "todo dia, 08:00": cada pedaço é traduzido por si. */
export const agendaVisivel = (resumo) => resumo.split(", ").map((parte) => tServidor(parte)).join(", ");

export const fmtNumero = (v) => Number(v).toLocaleString(LOCALE_NUMEROS);
export const irPara = (consulta = "") => { location.hash = `#/relatorios${consulta ? `?${consulta}` : ""}`; };
export const semAcento = (texto) => String(texto || "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** Baixa um arquivo; com `corpo`, o pedido vai por POST. Devolve se deu certo. */
export async function download(path, filename, corpo) {
  try {
    const a = document.createElement("a");
    a.href = await api.blob(path, true, corpo);
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    return true;
  } catch (e) { mostrarErro(e, t("baixar o relatório")); return false; }
}

export const nomeDeArquivo = (titulo, formato) => `${semAcento(titulo).replace(/[^a-z\d]+/g, "_").replace(/^_|_$/g, "") || "relatorio"}.${formato}`;

/** Menu pequeno preso a um botão. `itens`: [rótulo, ícone, ação]. */
export function menu(ancora, itens) {
  document.querySelector(".rl-menu")?.remove();
  const caixa = el("div", { class: "rl-menu card", role: "menu" }, ...itens.filter(Boolean).map(([rotulo, ic, acao]) =>
    el("button", { type: "button", role: "menuitem", onclick: () => { caixa.remove(); acao(); } }, el("span", { class: "rm-ic", html: icon(ic, 17) }), rotulo)));
  document.body.append(caixa);
  const r = ancora.getBoundingClientRect();
  const largura = caixa.offsetWidth;
  caixa.style.top = `${Math.min(r.bottom + 6, window.innerHeight - caixa.offsetHeight - 8) + window.scrollY}px`;
  caixa.style.left = `${Math.max(8, r.right - largura) + window.scrollX}px`;
  const fora = (e) => {
    if (e.type === "keydown" ? e.key !== "Escape" : caixa.contains(e.target)) return;
    caixa.remove();
    document.removeEventListener("pointerdown", fora);
    document.removeEventListener("keydown", fora);
    if (e.type === "keydown") ancora.focus();
  };
  setTimeout(() => { document.addEventListener("pointerdown", fora); document.addEventListener("keydown", fora); }, 0);
  caixa.querySelector("button")?.focus();
}

export const EMAIL = /^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$/;
/** Quem recebeu o último envio desta sessão já vem marcado no próximo. */
let usados = [];
const mesmo = (a, b) => a.toLowerCase() === b.toLowerCase();

/** Os e-mails que a pessoa guardou: clicar escolhe quem recebe, o X tira da lista. */
export function campoEmails(cat, marcados, rotulo = t("Para")) {
  const escolhidos = new Set(marcados || (usados.some((e) => cat.emails.includes(e)) ? usados.filter((e) => cat.emails.includes(e)) : cat.emails.slice(0, 1)));
  const caixa = el("div", { class: "rm-emails" });
  const novo = el("input", { type: "email", placeholder: t("nome@empresa.com"), "aria-label": t("Adicionar e-mail"), autocomplete: "off", maxlength: "160" });
  const guardar = async (emails) => {
    try {
      cat.emails = (await api.request("PUT", "/avisos-email/emails", { body: { emails }, enfileirar: false })).emails;
      return true;
    } catch (e) { mostrarErro(e, t("guardar o e-mail")); return false; }
  };
  const desenhar = () => {
    // Uma agenda pode usar um endereço que já saiu da lista.
    const todos = [...cat.emails, ...[...escolhidos].filter((e) => !cat.emails.some((x) => mesmo(x, e)))];
    caixa.replaceChildren(...todos.map((email) => el("span", { class: `rm-email${escolhidos.has(email) ? " sim" : ""}` },
      el("button", { type: "button", class: "rm-email-nome", "aria-pressed": String(escolhidos.has(email)), title: escolhidos.has(email) ? t("Vai receber. Clique para desmarcar.") : t("Clique para enviar a este e-mail"),
        onclick: () => { if (!escolhidos.delete(email)) escolhidos.add(email); desenhar(); } }, el("span", { class: "rm-ic", html: escolhidos.has(email) ? icon("check", 15) : icon("plus", 15) }), el("span", {}, email)),
      el("button", { type: "button", class: "rm-email-x", "aria-label": t("Excluir {email} da lista", { email }), title: t("Excluir da lista"), html: icon("close", 14), onclick: async () => {
        if (cat.emails.includes(email) && !await guardar(cat.emails.filter((x) => x !== email))) return;
        escolhidos.delete(email);
        desenhar();
      } }))));
    caixa.hidden = !todos.length;
  };
  const adicionar = async () => {
    const email = novo.value.trim();
    if (!email) return true;
    if (!EMAIL.test(email)) { toast(t("Confira o e-mail digitado")); novo.focus(); return false; }
    const existente = cat.emails.find((x) => mesmo(x, email));
    if (!existente && !await guardar([...cat.emails, email])) return false;
    escolhidos.add(existente || email);
    novo.value = "";
    desenhar();
    return true;
  };
  novo.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); adicionar(); } });
  desenhar();
  return {
    elemento: el("div", { class: "field" }, rotulo ? el("label", {}, rotulo) : null, caixa,
      el("div", { class: "rm-email-novo" }, novo, el("button", { type: "button", class: "btn outline", onclick: async () => { await adicionar(); novo.focus(); } }, t("Adicionar")))),
    /** O que ficou digitado sem clicar em Adicionar também vale. */
    async ler() {
      if (!await adicionar()) return null;
      if (!escolhidos.size) { toast(t("Escolha ou digite quem recebe")); return null; }
      usados = [...escolhidos];
      return usados;
    },
  };
}

/** O recado de quando ainda não há servidor de e-mail, com o atalho para quem pode configurar. */
export const avisoSemSmtp = (texto) => el("div", { class: "rm-envio-aviso" }, el("span", { class: "rm-ic", html: icon("alerta", 18) }), el("span", {},
  el("b", {}, t("O SMTP ainda não está configurado em Administração. ")), texto,
  state.user.papel === "admin" ? el("a", { href: "#/admin?aba=notificacoes", onclick: () => document.querySelectorAll(".overlay").forEach((o) => o.remove()) }, t("Configurar SMTP")) : null));

/** Uma chave de ligar e desligar que mostra ou esconde `campos`. */
export function chaveLiga(texto, ligado, campos, aoMudar = () => {}) {
  const chave = el("input", { type: "checkbox", role: "switch" });
  chave.checked = ligado;
  const mudar = () => { campos.hidden = !chave.checked; aoMudar(chave.checked); };
  chave.addEventListener("change", mudar);
  mudar();
  return { chave, elemento: el("label", { class: "rm-envio-chave" }, el("b", {}, texto), chave) };
}

/**
 * Enviar um relatório por e-mail agora ou, se a pessoa quiser, agendar.
 * @param {object} cat o catálogo, com `emails`, `fila` e `email_pronto`
 * @param {{ag?: object, editar?: boolean, formato?: () => string, pedido?: () => object, salvo?: (depois: Function) => void, aoTerminar: Function}} o
 *   `editar`: só a agenda. `formato`: o formato já escolhido fora daqui. `pedido`: o relatório de agora.
 *   `salvo`: entrega o relatório salvo, pedindo um nome se precisar.
 */
export function formularioEnvio(cat, { ag, editar = false, formato, pedido, salvo, aoTerminar }) {
  const para = campoEmails(cat, ag?.emails);
  const dias = DIAS_SEMANA.map((rotulo, i) => {
    const c = el("input", { type: "checkbox", value: i });
    c.checked = ag ? ag.dias.includes(i) : i === 0;
    return el("label", { class: "rl-dia" }, c, rotulo);
  });
  const hora = el("input", { type: "time", value: ag?.hora || "08:00", required: "" });
  const soCom = el("input", { type: "checkbox" });
  soCom.checked = ag ? !!ag.so_com_resultado : true;
  const anexo = el("select", {}, ...[["pdf", "PDF"], ["xlsx", t("Excel")], ["csv", "CSV"], ["", t("Sem arquivo, só no texto do e-mail")]].map(([v, rotulo]) => el("option", { value: v }, rotulo)));
  anexo.value = ag ? ag.anexo || "" : "pdf";
  const camposAgenda = el("div", { class: "rm-envio-campos" },
    el("div", { class: "field" }, el("label", {}, t("Dias")), el("div", { class: "rl-dias" }, ...dias)),
    el("div", { class: "field" }, el("label", {}, t("Horário")), hora),
    el("label", { class: "rl-pop-opcao" }, soCom, t("Só enviar se houver algum resultado")),
    ag?.ultimo_erro && cat.email_pronto ? el("p", { class: "text-error" }, t("Último envio falhou: {ultimo_erro}", { ultimo_erro: ag.ultimo_erro })) : null);
  const botao = el("button", { type: "button", class: "btn filled" });
  const nomear = (agendado) => { botao.innerHTML = agendado ? `${icon("calendario", 18)} ${t("Salvar agendamento")}` : `${icon("email", 18)} ${t("Enviar agora")}`; };
  const { chave, elemento: linhaAgendar } = chaveLiga(t("Agendar envio"), editar, camposAgenda, nomear);

  async function enviarAgora(emails) {
    const p = pedido();
    const r = await api.request("POST", "/relatorios/envios", { body: { ...p, emails, anexo: formato ? formato() : anexo.value || null }, enfileirar: false });
    if (r.na_fila) {
      cat.fila = (await api.get("/relatorios/envios")).fila;
      toast(t("Na fila: sai assim que o SMTP for configurado"));
    } else {
      const falhas = Object.keys(r.falhas);
      toast(falhas.length ? t("Enviado, mas não chegou a {emails}", { emails: falhas.join(", ") })
        : emails.length === 1 ? t("Enviado para {email}", { email: emails[0] }) : t("Enviado para {n} e-mails", { n: emails.length }));
    }
    aoTerminar();
  }

  async function agendar(emails) {
    const marcados = dias.map((d) => d.querySelector("input")).filter((c) => c.checked).map((c) => Number(c.value));
    if (!marcados.length) { toast(t("Escolha ao menos um dia")); return; }
    if (!hora.value) { toast(t("Escolha o horário")); return; }
    const corpo = { dias: marcados, hora: hora.value, emails, anexo: formato ? formato() : anexo.value || null, so_com_resultado: soCom.checked, opcoes: pedido?.().opcoes || null };
    await salvo(async (s) => {
      try {
        s.agenda = (await api.put(`/relatorios/salvos/${s.id}/agenda`, corpo)).agenda;
        toast(t("Agendado: {quando}", { quando: agendaVisivel(s.agenda.resumo) }));
        aoTerminar();
      } catch (e) { mostrarErro(e, t("agendar o envio")); }
    });
  }

  botao.addEventListener("click", async () => {
    botao.disabled = true;
    try {
      const emails = await para.ler();
      if (emails) await (chave.checked ? agendar(emails) : enviarAgora(emails));
    } catch (e) { mostrarErro(e, t("enviar o relatório")); }
    botao.disabled = false;
  });

  return {
    botao,
    corpo: el("div", { class: "rm-envio" },
      cat.email_pronto ? null : avisoSemSmtp(t("Pode enviar: a mensagem fica na fila e sai assim que o SMTP for configurado.")),
      para.elemento, formato ? null : el("div", { class: "field" }, el("label", {}, t("Arquivo anexado")), anexo),
      editar ? null : linhaAgendar, camposAgenda),
  };
}

/** Janela "Enviar por e-mail" do relatório aberto. */
export function janelaEnviar(cat, o) {
  const envio = formularioEnvio(cat, { ...o, aoTerminar: () => { j.close(); o.aoTerminar?.(); } });
  const j = dialog({ title: t("Enviar por e-mail"), body: envio.corpo, actions: [{ label: t("Cancelar"), variant: "text" }, { elemento: envio.botao }] });
}

/** Cria ou muda a agenda de um relatório salvo. */
export function editarAgenda(salvo, cat, aoMudar) {
  const envio = formularioEnvio(cat, { ag: salvo.agenda, editar: true, salvo: (depois) => depois(salvo), aoTerminar: () => { j.close(); aoMudar(); } });
  const j = dialog({ title: `${t("Agendamento")} · ${nomeVisivel(cat, salvo.nome)}`, body: envio.corpo, actions: [{ label: t("Cancelar"), variant: "text" }, { elemento: envio.botao }] });
}
