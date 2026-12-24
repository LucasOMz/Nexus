import { api } from "../api.js";
import { el, fmtDate, icon } from "../ui.js";
import { LOCALE_NUMEROS, t, tServidor } from "../idioma.js";

const rota = "/acoes-agente/lotes";
const totalPt = new Intl.NumberFormat(LOCALE_NUMEROS);
const MOTIVOS = {
  falhou: t("O agente não conseguiu enviar o inventário."),
  cancelada: t("Vínculo ou acesso alterado."),
  expirada: t("Prazo esgotado sem retorno."),
};

export function abrirColetaAgenteLote(origem) {
  const janela = el("dialog", { class: "dialog coleta-agente-lote", "aria-labelledby": "coleta-lote-titulo" });
  const fechar = el("button", { class: "iconbtn", type: "button", "aria-label": t("Fechar"),
    autofocus: true, onclick: () => janela.close(), html: icon("close", 20) });
  const escopo = el("p", { class: "muted" });
  const iniciar = el("button", { class: "btn filled", type: "button", disabled: true, onclick: solicitar }, t("Iniciar coleta"));
  const mensagem = el("p", { class: "muted", role: "status", hidden: true });
  const seletor = el("select", { class: "search-input", "aria-label": t("Coletas recentes"), onchange: () => selecionar() });
  const selecao = el("label", { class: "coleta-lote-selecao", hidden: true }, t("Coletas recentes"), seletor);
  const progresso = el("div", { class: "coleta-lote-progresso" });
  let contexto;
  let timer;
  let revisao = 0;
  let paginaFalhas = 0;
  let idSelecionado = null;
  let enviando = false;
  let ultimoDesenho;
  let selecionadoEmAndamento = false;

  janela.append(
    el("header", { class: "row between coleta-lote-topo" },
      el("h2", { id: "coleta-lote-titulo" }, t("Coleta em lote")), fechar),
    escopo, iniciar, mensagem, selecao, progresso,
  );
  janela.addEventListener("close", () => {
    clearTimeout(timer);
    janela.remove();
    if (origem?.isConnected) origem.focus();
  });
  document.body.append(janela);
  janela.showModal();
  refrescarLotes();

  function avisar(texto) {
    mensagem.textContent = texto;
    mensagem.hidden = !texto;
  }

  async function refrescarLotes(preferido = null) {
    try {
      contexto = await api.get(rota);
      if (!janela.open) return;
      const abrangencia = contexto.planta_id === null ? t("Todas as plantas") : t("Planta ativa");
      escopo.textContent = `${abrangencia} · ${t("Computadores vinculados ao agente")} · ${t("Até {n} por minuto", { n: contexto.coletas_por_minuto })}`;
      selecao.hidden = !contexto.lotes.length;
      seletor.replaceChildren(...contexto.lotes.map(lote => el("option", { value: lote.id },
        `#${lote.id} · ${fmtDate(lote.solicitada_em, true)} · ${lote.solicitante}`)));
      seletor.value = String(preferido ?? contexto.lotes[0]?.id ?? "");
      await selecionar();
      atualizarIniciar();
    } catch (e) {
      if (janela.open) avisar(tServidor(e.message));
    }
  }

  function atualizarIniciar() {
    iniciar.disabled = !contexto || enviando;
  }

  async function solicitar() {
    if (enviando || !contexto) return;
    enviando = true;
    atualizarIniciar();
    avisar("");
    try {
      const lote = await api.request("POST", rota, { enfileirar: false });
      await refrescarLotes(lote.id);
    } catch (e) {
      if (janela.open) avisar(tServidor(e.message));
    } finally {
      enviando = false;
      atualizarIniciar();
    }
  }

  function selecionar() {
    paginaFalhas = 0;
    ultimoDesenho = null;
    selecionadoEmAndamento = false;
    idSelecionado = seletor.value;
    progresso.replaceChildren();
    return carregarProgresso();
  }

  async function carregarProgresso() {
    clearTimeout(timer);
    const atual = ++revisao;
    if (!idSelecionado || !janela.open) return;
    let continuar = true;
    try {
      const lote = await api.get(`${rota}/${idSelecionado}`, { falhas_offset: paginaFalhas });
      if (atual !== revisao || !janela.open) return;
      continuar = lote.aguardando + lote.em_execucao > 0;
      if (selecionadoEmAndamento && !continuar) avisar("");
      selecionadoEmAndamento = continuar;
      const desenho = JSON.stringify([paginaFalhas, lote]);
      if (ultimoDesenho !== desenho) {
        desenharProgresso(lote);
        ultimoDesenho = desenho;
      }
    } catch (e) {
      if (atual === revisao && janela.open) avisar(tServidor(e.message));
    } finally {
      if (atual === revisao && janela.open && continuar) timer = setTimeout(carregarProgresso, 8000);
    }
  }

  function desenharProgresso(lote) {
    const finalizadas = lote.concluidas + lote.total_falhas;
    const excluidos = [
      lote.sem_agente ? t("{sem_agente} sem agente", { sem_agente: totalPt.format(lote.sem_agente) }) : "",
      lote.ja_solicitados ? t("{ja_solicitados} com coleta já solicitada", { ja_solicitados: totalPt.format(lote.ja_solicitados) }) : "",
    ].filter(Boolean).join(" · ");
    const metricas = [[t("Na fila"), lote.aguardando], [t("Em execução"), lote.em_execucao],
      [t("Concluídas"), lote.concluidas], [t("Falhas"), lote.total_falhas]];
    progresso.replaceChildren(
      el("p", { class: "coleta-lote-contagem" }, t("{finalizadas} de {total} finalizadas", { finalizadas: totalPt.format(finalizadas), total: totalPt.format(lote.total) })),
      el("progress", { value: finalizadas, max: lote.total, "aria-label": t("Progresso da coleta em lote") }),
      el("dl", { class: "coleta-lote-metricas" }, ...metricas.map(([rotulo, valor]) => el("div", {},
        el("dt", { class: "muted" }, rotulo), el("dd", {}, totalPt.format(valor))))),
      excluidos ? el("p", { class: "muted" }, excluidos) : null,
      lote.total_falhas ? el("section", { class: "coleta-lote-falhas", "aria-label": t("Falhas da coleta") },
        el("h3", {}, t("Falhas")),
        el("ul", {}, ...lote.falhas.map(f => el("li", {},
          el("strong", {}, f.ativo), el("span", { class: "muted" }, MOTIVOS[f.estado])))),
        el("div", { class: "row wrap coleta-lote-paginas" },
          paginaFalhas > 0 ? el("button", { class: "btn text small", type: "button",
            onclick: () => mudarPagina(Math.max(0, paginaFalhas - 25)) }, t("Anteriores")) : null,
          lote.proximo_offset != null ? el("button", { class: "btn text small", type: "button",
            onclick: () => mudarPagina(lote.proximo_offset) }, t("Próximas falhas")) : null),
      ) : null,
    );
  }

  function mudarPagina(offset) {
    paginaFalhas = offset;
    carregarProgresso();
  }
}
