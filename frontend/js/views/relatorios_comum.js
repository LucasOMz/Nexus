/**
 * O que as telas de Relatórios dividem: baixar arquivo, menu, agenda de envio.
 * @module views/relatorios_comum
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { el, icon, toast, dialog, mostrarErro } from "../ui.js";

const DIAS_SEMANA = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"];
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

export const fmtNumero = (v) => Number(v).toLocaleString("pt-BR");
export const irPara = (consulta = "") => { location.hash = `#/relatorios${consulta ? `?${consulta}` : ""}`; };
export const semAcento = (t) => String(t || "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** Baixa um arquivo; com `corpo`, o pedido vai por POST. Devolve se deu certo. */
export async function download(path, filename, corpo) {
  try {
    const a = document.createElement("a");
    a.href = await api.blob(path, true, corpo);
    a.download = filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    return true;
  } catch (e) { mostrarErro(e, "baixar o relatório"); return false; }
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

/** Janela dos dias, hora e destinatários. `aoMudar` recebe o relatório salvo com a agenda nova. */
export function agendarEnvio(salvo, podeOutros, aoMudar) {
  const ag = salvo.agenda;
  const dias = DIAS_SEMANA.map((rotulo, i) => {
    const c = el("input", { type: "checkbox", value: i });
    c.checked = ag ? ag.dias.includes(i) : i === 0;
    return el("label", { class: "rl-dia" }, c, rotulo);
  });
  const hora = el("input", { type: "time", value: ag?.hora || "08:00", required: "" });
  const escolhidos = new Set(ag ? ag.destinatarios.map((u) => u.id) : [state.user.id]);
  let destinos = el("p", { style: "margin:0" }, `Para você (${state.user.email || "sem e-mail"})`);
  if (podeOutros) {
    destinos = el("div", { class: "rl-pop-lista" }, el("p", { class: "muted" }, "Carregando usuários…"));
    api.get("/usuarios").then((us) => {
      destinos.replaceChildren(...us.filter((u) => u.ativo !== false && u.email).map((u) => {
        const c = el("input", { type: "checkbox", value: u.id });
        c.checked = escolhidos.has(u.id);
        c.addEventListener("change", () => { if (c.checked) escolhidos.add(u.id); else escolhidos.delete(u.id); });
        return el("label", { class: "rl-pop-opcao" }, c, `${u.nome} · ${u.email}`);
      }));
    }).catch((e) => destinos.replaceChildren(el("p", { class: "text-error" }, e.message)));
  }
  const gravar = async (close, corpo, aviso) => {
    try {
      const { agenda } = await api.put(`/relatorios/salvos/${salvo.id}/agenda`, corpo);
      salvo.agenda = agenda;
      close();
      toast(aviso(agenda));
      aoMudar(salvo);
    } catch (e) { mostrarErro(e, "agendar o envio"); }
  };
  // Agenda nova já vem com o arquivo; a que existe fica como a pessoa deixou.
  const marca = (texto, ligado) => { const c = el("input", { type: "checkbox" }); c.checked = ligado; return [c, el("label", { class: "rl-pop-opcao" }, c, texto)]; };
  const [anexar, linhaAnexar] = marca("Anexar o arquivo no e-mail", ag ? !!ag.anexo : true);
  const [soCom, linhaSoCom] = marca("Só enviar se houver algum resultado", ag ? !!ag.so_com_resultado : true);
  const formato = el("select", { "aria-label": "Formato do anexo" }, ...[["pdf", "PDF"], ["xlsx", "Excel"], ["csv", "CSV"]].map(([v, t]) => el("option", { value: v }, t)));
  formato.value = ag?.anexo || "pdf";
  const mostrarFormato = () => { formato.hidden = !anexar.checked; };
  anexar.addEventListener("change", mostrarFormato);
  mostrarFormato();
  const acoes = [{ label: "Cancelar", variant: "text" }];
  if (ag) acoes.push({ label: "Parar envio", variant: "text", onClick: (close) => gravar(close, undefined, () => "Envio cancelado") });
  acoes.push({ label: "Agendar", variant: "filled", onClick: (close) => {
    const marcados = dias.map((d) => d.querySelector("input")).filter((c) => c.checked).map((c) => Number(c.value));
    if (!marcados.length) { toast("Escolha ao menos um dia"); return; }
    if (!hora.value) { toast("Escolha o horário"); return; }
    if (!escolhidos.size) { toast("Escolha quem recebe"); return; }
    gravar(close, { dias: marcados, hora: hora.value, destinatarios: [...escolhidos], anexo: anexar.checked ? formato.value : null, so_com_resultado: soCom.checked }, (a) => `Agendado: ${a.resumo}`);
  } });
  dialog({
    title: `Agendar envio · ${salvo.nome}`,
    body: el("div", {},
      el("p", { class: "muted", style: "margin-top:0" }, "O relatório é gerado na hora do envio, com os filtros salvos. O começo dele aparece no próprio e-mail."),
      el("div", { class: "field" }, el("label", {}, "Dias"), el("div", { class: "rl-dias" }, ...dias)),
      el("div", { class: "field" }, el("label", {}, "Horário"), hora),
      el("div", { class: "field" }, el("label", {}, "Quem recebe"), destinos),
      el("div", { class: "field" }, el("div", { class: "rm-anexo" }, linhaAnexar, formato), linhaSoCom),
      ag?.ultimo_erro ? el("p", { class: "text-error" }, `Último envio falhou: ${ag.ultimo_erro}`) : null),
    actions: acoes,
  });
}
