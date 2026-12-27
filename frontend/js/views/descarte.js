/**
 * Descarte de equipamentos — lote, apagamento dos dados, destino e certificado.
 *
 * Um lote junta vários equipamentos que saem juntos para o mesmo destino.
 * Cada item registra o que foi feito com os dados (apagamento com método e
 * data, destruição física ou "não se aplica"). Quando as quatro etapas fecham,
 * "Emitir certificado" dá baixa nos ativos e guarda o certificado com o selo.
 *
 * A prévia à direita é o próprio certificado, montado a partir do lote: o que
 * se vê é o que vai ser impresso.
 *
 * @module views/descarte
 */
import { api } from "../api.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, mostrarErro, confirmSheet, fmtDate, fmtMoney } from "../ui.js";
import { LOCALE_NUMEROS, plural, t, tServidor } from "../idioma.js";

const ETAPAS = [["itens", t("Itens")], ["apagamento", t("Apagamento")], ["destino", t("Destino")], ["certificado", t("Certificado")]];
const TRATAMENTOS = [["apagamento", t("Apagamento dos dados")], ["destruicao", t("Destruição física do disco")], ["nao_aplica", t("Não guarda dados")]];
/** Data de hoje no fuso de quem usa (toISOString daria o dia em UTC). */
const hoje = () => { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); };
/** "2026-12-17" → "17/12", sem passar por Date (que leria como meia-noite UTC). */
const diaMes = (iso) => iso.split("-").reverse().slice(0, 2).join("/");

const CAMPOS = {
  destinador_nome: t("Nome do destinatário"),
  destinador_cnpj: "CNPJ",
  destinador_documento: t("Documento (CPF/CNPJ)"),
  destinador_licenca: t("Licença ambiental"),
  documento_fiscal: t("Documento fiscal (NF-e)"),
  numero_ocorrencia: t("Número da ocorrência"),
};

/** Ícone como elemento: `icon()` devolve o SVG em texto. */
const ic = (nome, tamanho) => el("span", { class: "dsc-ic", html: icon(nome, tamanho) });

export async function renderDescarte(root) {
  ctx.setTitle(t("Descarte de equipamentos"));
  ctx.setFab(null);
  root.innerHTML = "";

  let dados;
  const corpo = el("div", { class: "dsc-grade" });
  const btnEmitir = el("button", { class: "btn filled", type: "button", disabled: "disabled" }, ic("certificado", 18), t("Emitir certificado"));
  const btnHistorico = el("button", { class: "btn outline", type: "button" }, ic("historico", 18), t("Histórico de descartes"));
  btnHistorico.addEventListener("click", () => historico());
  btnEmitir.addEventListener("click", () => emitir());

  root.append(
    el("div", { class: "dsc-topo" },
      el("div", {},
        el("h1", { class: "page-title" }, t("Descarte de equipamentos")),
        el("p", { class: "muted dsc-sub" }, t("Baixa do patrimônio com certificado · o disco é apagado antes de sair"))),
      el("div", { class: "dsc-acoes" }, btnHistorico, btnEmitir)),
    corpo);

  async function carregar() {
    try {
      dados = await api.get("/descarte/painel");
    } catch (e) {
      corpo.replaceChildren(el("p", { class: "text-error" }, e.message));
      return;
    }
    pintar();
  }

  function pintar() {
    const lote = dados.lote;
    btnEmitir.disabled = !(lote?.pronto && dados.pode_escrever);
    btnEmitir.title = lote && !lote.pronto ? t("Complete as etapas do lote para emitir") : "";
    corpo.replaceChildren(
      el("div", { class: "dsc-coluna" }, lote ? cartaoLote(lote) : semLote(), cartaoAno()),
      el("div", { class: "card dsc-folha-card" }, folha(lote?.itens.length ? previa(lote, dados) : null)));
  }

  // --- Coluna da esquerda ---------------------------------------------------
  function semLote() {
    const iniciar = el("button", { class: "btn filled", type: "button" }, ic("add", 18), t("Iniciar lote de descarte"));
    iniciar.disabled = !dados.pode_escrever;
    iniciar.addEventListener("click", () => novoLote());
    return el("div", { class: "card dsc-lote" },
      el("h2", { class: "dsc-titulo" }, t("Nenhum lote em montagem")),
      el("p", { class: "muted" }, t("Junte os equipamentos que vão sair para o mesmo destino. O certificado sai no fim, com a baixa do patrimônio.")),
      sugestoes(),
      el("div", { class: "row", style: "margin-top:14px" }, iniciar));
  }

  function sugestoes(lote) {
    if (!dados.sugestoes.length) return null;
    const lista = el("div", { class: "dsc-sugestoes" },
      el("div", { class: "dsc-rotulo" }, t("{n} prontos para sair · depreciados e parados", { n: dados.sugestoes.length })));
    for (const s of dados.sugestoes.slice(0, 6)) {
      const b = el("button", { type: "button", class: "dsc-sugestao", title: t("Incluir no lote") },
        ic("add", 16), el("b", {}, s.patrimonio), el("span", { class: "muted" }, s.equipamento || ""));
      b.disabled = !dados.pode_escrever;
      b.addEventListener("click", () => incluir([s.id], lote));
      lista.append(b);
    }
    return lista;
  }

  function cartaoLote(lote) {
    const etapas = el("div", { class: "dsc-etapas" },
      ...ETAPAS.map(([k, rot]) => el("span", { class: lote.etapas[k] ? "ok" : "pendente" }, el("i"), rot)));
    const selo = lote.pronto
      ? el("span", { class: "dsc-selo ok" }, el("i"), t("Pronto para emitir"))
      : el("span", { class: "dsc-selo" }, el("i"), t("Em montagem"));

    const itens = el("div", { class: "dsc-itens" });
    if (!lote.itens.length) itens.append(el("p", { class: "muted", style: "margin:8px 0" }, t("Nenhum equipamento ainda.")));
    for (const it of lote.itens) itens.append(linhaItem(lote, it));

    const busca = buscaAtivo(lote);
    const destino = el("button", { type: "button", class: "dsc-destino" + (lote.etapas.destino ? "" : " falta") },
      ic("refresh", 18),
      el("span", {}, lote.destinador_nome
        ? [t("Destino: {nome}", { nome: lote.destinador_nome }), lote.destinador_cnpj ? ` · CNPJ ${lote.destinador_cnpj}` : "",
          lote.destinador_licenca ? " · " + t("licença {destinador_licenca}", { destinador_licenca: lote.destinador_licenca }) : ""].join("")
        : t("Definir destino ({motivo})", { motivo: tServidor(lote.motivo_rotulo) })));
    destino.addEventListener("click", () => editarDestino(lote));

    const faltas = [...lote.pendencias.apagamento, ...lote.pendencias.destino];
    const cancelar = el("button", { class: "btn text", type: "button" }, t("Cancelar lote"));
    cancelar.addEventListener("click", () => cancelarLote(lote));

    return el("div", { class: "card dsc-lote" },
      el("div", { class: "dsc-cab" }, el("h2", { class: "dsc-titulo" }, t("Lote {numero}", { numero: lote.numero })), selo),
      etapas, itens, dados.pode_escrever ? busca : null, sugestoes(lote), destino,
      faltas.length ? el("ul", { class: "dsc-faltas" }, ...faltas.slice(0, 4).map((f) => el("li", {}, tServidor(f)))) : null,
      dados.pode_escrever ? el("div", { class: "dsc-rodape" }, cancelar) : null);
  }

  function linhaItem(lote, it) {
    const tom = it.valor_contabil > 0 ? "perda" : (it.tratamento ? "" : "falta");
    const simbolo = it.dominio === "impressora" || /impressora/i.test(it.categoria || "") ? "print" : it.dominio === "smartphone" ? "celular" : it.dominio === "infra" ? "server"
      : /notebook|laptop/i.test(it.categoria || "") ? "ativos" : "tela";
    let sub;
    if (!it.tratamento) sub = t("falta registrar o que foi feito com os dados");
    else if (it.tratamento === "nao_aplica") sub = t("sem armazenamento");
    else if (it.tratamento === "destruicao") sub = t("disco destruído fisicamente") + (it.tratado_em ? ` · ${diaMes(it.tratado_em)}` : "");
    else sub = `${t("disco apagado")} · ${it.metodo ? tServidor(it.metodo).split(" ").slice(0, 2).join(" ") : t("método?")}${it.tratado_em ? ` · ${diaMes(it.tratado_em)}` : ""}`;
    if (it.valor_contabil > 0) sub = t("valor contábil {valor_contabil} · baixa com perda", { valor_contabil: fmtMoney(it.valor_contabil) });
    const linha = el("button", { type: "button", class: `dsc-item ${tom}` },
      el("span", { class: "dsc-item-ic" }, ic(simbolo, 20)),
      el("span", { class: "dsc-item-texto" },
        el("b", {}, `${it.patrimonio || it.numero_serie} · ${it.equipamento}`),
        el("span", {}, sub)),
      it.valor_contabil === null ? null : el("b", { class: "dsc-item-valor" }, fmtMoney(it.valor_contabil || 0)));
    linha.addEventListener("click", () => editarItem(lote, it));
    return linha;
  }

  function buscaAtivo(lote) {
    const entrada = el("input", { placeholder: t("Adicionar equipamento: patrimônio, série, hostname…"), autocomplete: "off" });
    const lista = el("div", { class: "vinculo-lista", style: "display:none" });
    let timer = null;
    let geracao = 0;
    entrada.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        const termo = entrada.value.trim();
        if (termo.length < 2) { lista.style.display = "none"; return; }
        const minha = ++geracao;
        try {
          const r = await api.get("/ativos", { search: termo, size: 8 });
          if (minha !== geracao) return;
          const presentes = new Set(lote.itens.map((i) => i.ativo_id));
          const itens = (r.items || []).filter((a) => !presentes.has(a.id) && a.status !== "descartado");
          lista.replaceChildren(...(itens.length ? itens.map((a) => {
            const b = el("button", { type: "button", class: "busca-item" }, el("b", {}, a.patrimonio),
              el("span", { class: "busca-modelo" }, [a.marca, a.modelo, a.hostname].filter(Boolean).join(" · ")));
            b.addEventListener("click", () => incluir([a.id], lote));
            return b;
          }) : [el("p", { class: "muted" }, t("Nada encontrado."))]));
          lista.style.display = "";
        } catch { /* busca auxiliar */ }
      }, 220);
    });
    return el("div", { class: "dsc-busca" }, ic("search", 18), entrada, lista);
  }

  function cartaoAno() {
    const a = dados.ano;
    const peso = a.peso_kg >= 1000 ? `${(a.peso_kg / 1000).toLocaleString(LOCALE_NUMEROS, { maximumFractionDigits: 1 })} t`
      : `${Math.round(a.peso_kg).toLocaleString(LOCALE_NUMEROS)} kg`;
    return el("div", { class: "card dsc-ano" },
      el("h2", { class: "dsc-titulo" }, t("Este ano")),
      el("div", { class: "dsc-ano-num" },
        el("div", {}, el("b", {}, String(a.equipamentos)), el("span", { class: "muted" }, t("equipamentos descartados"))),
        el("div", {}, el("b", {}, peso), el("span", { class: "muted" }, t("enviadas para reciclagem")))));
  }

  // --- Ações ---------------------------------------------------------------
  async function novoLote() {
    try {
      await api.post("/descarte/lotes", {});
      await carregar();
    } catch (e) { mostrarErro(e); }
  }

  async function incluir(ids, lote) {
    try {
      if (!lote) lote = await api.post("/descarte/lotes", {});
      await api.post(`/descarte/lotes/${lote.id}/itens`, { ativo_ids: ids });
      await carregar();
    } catch (e) { mostrarErro(e); }
  }

  function editarItem(lote, it) {
    if (!dados.pode_escrever) return;
    const sel = el("select", {}, ...TRATAMENTOS.map(([v, r]) => el("option", { value: v }, r)));
    sel.value = it.tratamento || (it.guarda_dados ? "apagamento" : "nao_aplica");
    const metodo = el("select", {}, ...dados.metodos.map((m) => el("option", { value: m }, tServidor(m))));
    metodo.value = it.metodo || dados.metodos[0];
    const data = el("input", { type: "date", max: hoje() });
    data.value = it.tratado_em || hoje();
    const peso = el("input", { type: "number", min: "0", step: "0.1" });
    peso.value = it.peso_kg ?? "";
    const cMetodo = el("div", { class: "field" }, el("label", {}, t("Método")), metodo);
    const cData = el("div", { class: "field" }, el("label", {}, t("Data")), data);
    const ajustar = () => {
      cMetodo.hidden = sel.value !== "apagamento";
      cData.hidden = sel.value === "nao_aplica";
    };
    sel.addEventListener("change", ajustar);
    ajustar();
    dialog({
      title: `${it.patrimonio} · ${it.equipamento}`,
      body: el("div", { class: "grade" },
        el("div", { class: "field", style: "grid-column:1/-1" }, el("label", {}, t("O que foi feito com os dados")), sel),
        cMetodo, cData,
        el("div", { class: "field" }, el("label", {}, t("Peso (kg)")), peso),
        it.guarda_dados ? null : el("p", { class: "muted", style: "grid-column:1/-1;margin:0" }, t("Este tipo de equipamento normalmente não guarda dados."))),
      actions: [
        { label: t("Retirar do lote"), variant: "text", onClick: async (fechar) => {
          try { await api.del(`/descarte/lotes/${lote.id}/itens/${it.id}`); await carregar(); fechar(); } catch (e) { mostrarErro(e); }
        } },
        { label: t("Cancelar"), variant: "text" },
        { label: t("Salvar"), variant: "filled", onClick: async (fechar) => {
          const corpo = { tratamento: sel.value, peso_kg: peso.value === "" ? null : Number(peso.value) };
          if (sel.value === "apagamento") corpo.metodo = metodo.value;
          if (sel.value !== "nao_aplica") corpo.tratado_em = data.value || null;
          try { await api.patch(`/descarte/lotes/${lote.id}/itens/${it.id}`, corpo); await carregar(); fechar(); } catch (e) { mostrarErro(e); }
        } },
      ],
    });
  }

  function editarDestino(lote) {
    if (!dados.pode_escrever) return;
    const sel = el("select", {}, ...dados.motivos.map((m) => el("option", { value: m.valor }, tServidor(m.rotulo))));
    sel.value = lote.motivo;
    const campos = el("div", { class: "grade", style: "grid-column:1/-1" });
    const entradas = {};
    const fundamento = el("p", { class: "muted", style: "grid-column:1/-1;margin:0" });
    const montar = () => {
      const m = dados.motivos.find((x) => x.valor === sel.value);
      campos.replaceChildren();
      for (const chave of m.exige) {
        entradas[chave] ??= el("input", { value: lote[chave] || "" });
        campos.append(el("div", { class: "field" }, el("label", {}, `${CAMPOS[chave]} *`), entradas[chave]));
      }
      fundamento.textContent = tServidor(m.fundamento);
    };
    sel.addEventListener("change", montar);
    montar();
    const obs = el("textarea", { rows: "2" });
    obs.value = lote.observacoes || "";
    dialog({
      title: t("Destino do lote"),
      body: el("div", { class: "grade" },
        el("div", { class: "field", style: "grid-column:1/-1" }, el("label", {}, t("Motivo")), sel),
        fundamento, campos,
        el("div", { class: "field", style: "grid-column:1/-1" }, el("label", {}, t("Observações")), obs)),
      actions: [
        { label: t("Cancelar"), variant: "text" },
        { label: t("Salvar"), variant: "filled", onClick: async (fechar) => {
          const m = dados.motivos.find((x) => x.valor === sel.value);
          const corpo = { motivo: sel.value, observacoes: obs.value };
          for (const chave of m.exige) corpo[chave] = entradas[chave].value;
          try { await api.put(`/descarte/lotes/${lote.id}`, corpo); await carregar(); fechar(); } catch (e) { mostrarErro(e); }
        } },
      ],
    });
  }

  async function cancelarLote(lote) {
    const ok = await confirmSheet(t("Cancelar o lote?"), t("O lote {numero} é descartado e os equipamentos continuam no patrimônio.", { numero: lote.numero }),
      { confirmLabel: t("Cancelar lote"), danger: true });
    if (!ok) return;
    try { await api.del(`/descarte/lotes/${lote.id}`); await carregar(); } catch (e) { mostrarErro(e); }
  }

  async function emitir() {
    const lote = dados.lote;
    const ok = await confirmSheet(t("Emitir o certificado?"),
      plural(lote.quantidade, "{n} equipamento sai do patrimônio como descartado. O certificado não muda depois de emitido.", "{n} equipamentos saem do patrimônio como descartados. O certificado não muda depois de emitido."),
      { confirmLabel: t("Emitir certificado") });
    if (!ok) return;
    btnEmitir.disabled = true;
    try {
      const r = await api.post(`/descarte/lotes/${lote.id}/emitir`, {});
      toast(t("Certificado {numero} emitido", { numero: r.numero }));
      await carregar();
      verCertificado(r);
    } catch (e) {
      const p = (e.detalhe || e.detail)?.pendencias;
      mostrarErro(p ? new Error(t("Ainda falta: {faltas}", { faltas: [...p.itens, ...p.apagamento, ...p.destino].map((f) => tServidor(f)).join(" ") })) : e);
      btnEmitir.disabled = false;
    }
  }

  async function historico() {
    let lotes;
    try { lotes = await api.get("/descarte/lotes", { status: "emitido" }); } catch (e) { mostrarErro(e); return; }
    const lista = el("div", { class: "dsc-historico" });
    if (!lotes.length) lista.append(el("p", { class: "muted" }, t("Nenhum certificado emitido ainda.")));
    for (const l of lotes) {
      const b = el("button", { type: "button", class: "dsc-hist-item" },
        el("b", {}, l.numero),
        el("span", {}, plural(l.quantidade, "{n} equipamento · {destinador_nome}", "{n} equipamentos · {destinador_nome}", { destinador_nome: l.destinador_nome || tServidor(l.motivo_rotulo) })),
        el("span", { class: "muted" }, fmtDate(l.emitido_em)));
      b.addEventListener("click", async () => {
        try { verCertificado(await api.get(`/descarte/lotes/${l.id}`)); } catch (e) { mostrarErro(e); }
      });
      lista.append(b);
    }
    dialog({ title: t("Histórico de descartes"), body: lista, actions: [{ label: t("Fechar"), variant: "text" }] });
  }

  await carregar();
}

// --- Certificado ---------------------------------------------------------------
function previa(lote, dados) {
  return {
    numero: lote.numero, data: new Date().toISOString(), rascunho: true,
    responsavel: dados.responsavel, empresa: dados.empresa,
    destinador: lote.destinador_nome, motivo: lote.motivo,
    itens: lote.itens.map((i) => ({ patrimonio: i.patrimonio, equipamento: i.equipamento, numero_serie: i.numero_serie,
      tratamento: i.tratamento ? i.tratamento_texto : "—" })),
  };
}

function deCertificado(c) {
  return {
    numero: c.numero, data: c.emitido_em, destinador: c.destinacao?.destinador_nome, motivo: c.motivo,
    responsavel: c.responsavel, empresa: c.empresa?.nome, hash: c.hash, itens: c.itens,
  };
}

const TEXTO_MOTIVO = {
  sucata: (d) => ["foram entregues a ", el("b", {}, d || "—"), " para destinação conforme a Política Nacional de Resíduos Sólidos (Lei 12.305/2010)."],
  doacao: (d) => ["foram doados a ", el("b", {}, d || "—"), "."],
  venda: (d) => ["foram vendidos a ", el("b", {}, d || "—"), ", com nota fiscal de saída."],
  devolucao: (d) => ["foram devolvidos ao fornecedor ", el("b", {}, d || "—"), "."],
  perda: () => ["foram baixados por perda, roubo ou furto, com o registro da ocorrência."],
};

/** A folha do certificado. Serve para a prévia, para a consulta e para a impressão. */
function folha(c, extra = {}) {
  if (!c) {
    return el("div", { class: "dsc-folha vazia" },
      ic("certificado", 40), el("p", { class: "muted" }, t("A prévia do certificado aparece aqui quando o lote tiver equipamentos.")));
  }
  const n = c.itens.length;
  return el("div", { class: "dsc-folha" + (c.rascunho ? " rascunho" : "") },
    el("div", { class: "dsc-folha-topo" },
      el("span", { class: "dsc-marca" }, el("img", { src: "/icons/marca.svg", alt: "" }), c.empresa || "Nexus"),
      el("span", { class: "muted" }, `Nº ${c.numero} · ${fmtDate(c.data)}`)),
    el("h2", {}, "CERTIFICADO DE DESCARTE DE EQUIPAMENTOS"),
    el("p", { class: "dsc-folha-sub" }, "Baixa patrimonial e destinação ambientalmente adequada"),
    el("p", { class: "dsc-folha-texto" },
      `Certificamos que ${n === 1 ? "o equipamento abaixo foi retirado" : `os ${n} equipamentos abaixo foram retirados`} do patrimônio da empresa, `
      + "tiveram seus dados apagados de forma irrecuperável ou o meio de armazenamento destruído, e ",
      ...(TEXTO_MOTIVO[c.motivo] || TEXTO_MOTIVO.sucata)(c.destinador)),
    el("table", { class: "dsc-tabela" },
      el("thead", {}, el("tr", {}, ...["Patrimônio", "Equipamento", "Nº de série", "Tratamento dos dados"].map((t) => el("th", {}, t)))),
      el("tbody", {}, ...c.itens.map((i) => el("tr", {},
        el("td", {}, i.patrimonio || "—"), el("td", {}, i.equipamento || "—"), el("td", {}, i.numero_serie || "—"), el("td", {}, i.tratamento || "—"))))),
    el("div", { class: "dsc-assinaturas" },
      el("div", {}, el("span", {}, "Responsável de TI"), el("b", {}, c.responsavel || extra.responsavel || "—")),
      el("div", {}, el("span", {}, c.motivo === "perda" ? "Registro" : "Empresa recicladora"), el("b", {}, c.destinador || "—"))),
    c.hash ? el("p", { class: "dsc-hash" }, `Autenticidade: ${c.hash}`) : null,
    c.rascunho ? el("span", { class: "dsc-marca-dagua" }, "PRÉVIA") : null);
}

function verCertificado(r) {
  const c = deCertificado(r.certificado);
  const papel = folha(c);
  dialog({
    title: t("Certificado {numero}", { numero: r.numero }),
    wide: true,
    body: el("div", {},
      el("div", { class: r.conferido ? "recado ok" : "recado erro" },
        r.conferido ? t("Selo conferido: o certificado corresponde ao que foi registrado na emissão.") : t("ATENÇÃO: o selo não conferiu.")),
      papel),
    actions: [
      { label: t("Fechar"), variant: "text" },
      { label: t("Imprimir"), variant: "filled", onClick: () => imprimir(papel, r.numero) },
    ],
  });
}

/** Imprime só a folha, numa janela própria, sem a barra lateral e os botões. */
function imprimir(papel, numero) {
  const janela = window.open("", "_blank", "width=900,height=1000");
  if (!janela) { toast(t("Permita janelas pop-up para imprimir")); return; }
  const estilos = [...document.querySelectorAll('link[rel="stylesheet"]')].map((l) => `<link rel="stylesheet" href="${l.href}">`).join("");
  janela.document.write(`<!DOCTYPE html><html lang="pt-BR" data-theme="light"><head><meta charset="utf-8">
    <title>Certificado ${numero}</title>${estilos}
    <style>body{background:#fff;padding:24px}.dsc-folha{box-shadow:none;border:0;max-width:820px;margin:0 auto}
    @media print{body{padding:0}}</style></head><body>${papel.outerHTML}</body></html>`);
  janela.document.close();
  janela.addEventListener("load", () => { janela.focus(); janela.print(); });
}
