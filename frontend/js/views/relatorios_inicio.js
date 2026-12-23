/**
 * Início dos Relatórios: escolher o assunto, abrir um salvo ou um pronto.
 * @module views/relatorios_inicio
 */
import { api } from "../api.js";
import { el, icon, toast, dialog, confirmSheet, mostrarErro } from "../ui.js";
import { agendarEnvio, irPara, menu, semAcento } from "./relatorios_comum.js";
import { esquecerRascunho } from "./relatorios_montador.js";

/** `prontos`: [{chave, titulo, icone}]. `cat` junta o catálogo antigo e o do montador. */
export function renderInicio(root, cat, prontos) {
  const busca = el("input", { type: "search", placeholder: "Buscar relatório ou campo", "aria-label": "Buscar relatório ou campo" });
  const corpo = el("div", {});
  const novo = (a) => { esquecerRascunho(`novo=${a.chave}`); irPara(`novo=${a.chave}`); };

  function grade(termo, aoEscolher = novo) {
    const achados = cat.assuntos.map((a) => {
      const campos = termo ? a.campos.filter((c) => semAcento(c.rotulo).includes(termo)).map((c) => c.rotulo) : [];
      return { a, campos, serve: !termo || semAcento(a.rotulo).includes(termo) || campos.length };
    }).filter((x) => x.serve);
    return achados.map(({ a, campos }) => el("button", { type: "button", class: "rm-assunto", onclick: () => aoEscolher(a) },
      el("span", { class: "rm-assunto-ic", html: icon(a.icone, 20) }),
      el("span", {}, el("b", {}, a.rotulo), el("small", {}, campos.length ? `Campo: ${campos.slice(0, 3).join(", ")}` : a.exemplo))));
  }

  function escolherAssunto() {
    const j = dialog({ title: "Novo relatório sobre…", wide: true, body: el("div", { class: "rm-assuntos" }, ...grade("", (a) => { j.close(); novo(a); })),
      actions: [{ label: "Cancelar", variant: "text" }] });
  }

  const quem = (r) => (r.meu === false ? `de ${r.dono}` : r.compartilhado ? "Equipe" : "Só eu");
  const caminho = (r) => (r.definicao ? `salvo=${r.id}` : `ver=${r.relatorio}&salvo=${r.id}`);
  const assuntoDe = (r) => (r.definicao ? cat.assuntos.find((a) => a.chave === r.definicao.assunto)?.rotulo : prontos.find((p) => p.chave === r.relatorio)?.titulo) || "Relatório";

  async function compartilhar(r) {
    try {
      Object.assign(r, await api.put(`/relatorios/montador/relatorios/${r.id}`, { nome: r.nome, definicao: r.definicao, compartilhado: !r.compartilhado }));
      toast(r.compartilhado ? "Relatório compartilhado. Cada pessoa vê só o que já pode ver." : "Agora só você vê este relatório");
      desenhar();
    } catch (e) { mostrarErro(e, "compartilhar o relatório"); }
  }

  async function excluir(r) {
    if (!await confirmSheet("Excluir relatório salvo", `Excluir “${r.nome}”${r.agenda ? " e cancelar o envio agendado" : ""}?`, { confirmLabel: "Excluir" })) return;
    try {
      await api.del(r.definicao ? `/relatorios/montador/relatorios/${r.id}` : `/relatorios/filtros/${r.id}`);
      const lista = r.definicao ? cat.relatorios : cat.salvos;
      lista.splice(lista.indexOf(r), 1);
      desenhar();
      toast("Relatório excluído");
    } catch (e) { mostrarErro(e, "excluir o relatório"); }
  }

  function linhaSalvo(r) {
    const meu = r.meu !== false;
    return el("div", { class: "rm-linha" },
      el("button", { type: "button", class: "rm-linha-abrir", onclick: () => irPara(caminho(r)) },
        el("span", { class: "rm-linha-nome" }, el("b", {}, r.nome), el("small", {}, assuntoDe(r))),
        el("span", { class: "rm-linha-info" }, el("span", { class: "rm-ic", html: icon("calendario", 15) }), r.agenda?.resumo || "sem envio"),
        el("span", { class: "rm-linha-info" }, quem(r))),
      el("button", { type: "button", class: "iconbtn", "aria-label": `Opções de ${r.nome}`, html: icon("dotsV", 18), onclick: (e) => menu(e.currentTarget, [
        ["Abrir", "abrir", () => irPara(caminho(r))],
        meu ? [r.agenda ? "Mudar envio" : "Agendar envio", "calendario", () => agendarEnvio(r, cat.pode_agendar_outros, desenhar)] : null,
        meu && r.definicao ? [r.compartilhado ? "Deixar só para mim" : "Compartilhar com a equipe", r.compartilhado ? "cadeado" : "cadastros", () => compartilhar(r)] : null,
        meu || cat.pode_agendar_outros ? ["Excluir", "trash", () => excluir(r)] : null,
      ]) }));
  }

  function desenhar() {
    const termo = semAcento(busca.value.trim());
    const casa = (t) => !termo || semAcento(t).includes(termo);
    const assuntos = grade(termo);
    const salvos = [...cat.relatorios, ...cat.salvos].filter((r) => casa(r.nome) || casa(assuntoDe(r))).sort((a, b) => a.nome.localeCompare(b.nome, "pt-BR"));
    const lista = prontos.filter((p) => casa(p.titulo));
    corpo.replaceChildren(
      el("section", { class: "card rm-cartao" },
        el("div", { class: "row between" }, el("h2", {}, "Montar um relatório sobre…"), termo ? null : el("span", { class: "muted" }, `${cat.assuntos.length} assuntos`)),
        assuntos.length ? el("div", { class: "rm-assuntos" }, ...assuntos) : el("p", { class: "muted" }, "Nenhum assunto ou campo com esse nome.")),
      el("div", { class: "rm-colunas" },
        el("section", { class: "card rm-cartao" }, el("h2", {}, "Meus relatórios"),
          ...(salvos.length ? salvos.map(linhaSalvo) : [el("p", { class: "muted" }, termo ? "Nenhum relatório salvo com esse nome."
            : "Monte um relatório e clique em Salvar. Ele fica aqui para abrir de novo com um clique.")])),
        el("section", { class: "card rm-cartao" }, el("h2", {}, "Prontos para usar"),
          ...(lista.length ? lista.map((p) => el("button", { type: "button", class: "rm-pronto", onclick: () => irPara(`ver=${p.chave}`) },
            el("span", { class: "rm-ic", html: icon(p.icone, 18) }), el("span", {}, p.titulo), el("span", { class: "rm-ic", html: icon("chevR", 16) })))
            : [el("p", { class: "muted" }, "Nenhum relatório pronto com esse nome.")]))));
  }

  busca.addEventListener("input", desenhar);
  root.replaceChildren(
    el("div", { class: "ativos-topo row between wrap" },
      el("div", {}, el("h1", { class: "page-title" }, "Relatórios"), el("p", { class: "page-sub" }, "Escolha um assunto e monte do seu jeito, ou use um pronto")),
      el("div", { class: "ativos-topo-acoes rm-inicio-acoes row" }, el("label", { class: "ativos-busca" }, el("span", { html: icon("search", 18) }), busca),
        el("button", { type: "button", class: "btn filled", html: `${icon("plus", 18)} Novo relatório`, onclick: escolherAssunto }))),
    corpo);
  desenhar();
}
