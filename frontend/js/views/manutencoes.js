/**
 * Manutenções: ordens de serviço, prazo, orçamento, garantia e custo de reparo.
 *
 * O painel vem pronto de `/manutencoes/painel`: atraso em dias úteis contra o
 * prazo (SLA), reparos do equipamento em 12 meses e o alerta de troca quando
 * o conserto somado ao histórico passa de metade do valor pago.
 *
 * @module views/manutencoes
 */
import { criarPartes } from "../em_partes.js";
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, confirmSheet, emptyState, skeleton, fmtDate, fmtMoney, mostrarErro } from "../ui.js";
import { loadLookups, optionsOf } from "../lookups.js";
import { seletorDeAtivo } from "../seletor_ativo.js";
import { menuDeAcoes } from "./ativos.js";
import { LOCALE, LOCALE_NUMEROS } from "../idioma.js";

const STATUS_LABEL = { aberta: "Aberta", em_andamento: "Em andamento", concluida: "Concluída", cancelada: "Cancelada" };

let abaAtual = "abertas";
let fornecedorAtual = "";
let buscaAtual = "";
let selecionada = null;

const normalizar = (s) => String(s ?? "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const moeda = (n, casas = 0) => Number(n || 0).toLocaleString(LOCALE_NUMEROS,
  { style: "currency", currency: "BRL", minimumFractionDigits: casas, maximumFractionDigits: casas });

/**
 * Abre o formulário de manutenção.
 *
 * @param {object} lookups cadastros auxiliares (fornecedores etc.)
 * @param {object} [ativoFixo] quando vem da LEITURA: o ativo já está
 *   identificado, então não mostramos o seletor — a pessoa só preenche a
 *   manutenção. A ordem cai na guia Manutenções como qualquer outra.
 */
export async function openForm(lookups, ativoFixo = null) {
  // Com o ativo já identificado (leitura de QR Code) não há o que escolher.
  // Sem ele, um seletor com BUSCA no servidor.
  const seletor = ativoFixo ? null : seletorDeAtivo();

  const desc = el("textarea", { placeholder: "O que está acontecendo?" });
  const forSel = el("select", { html: optionsOf(lookups.fornecedores) });
  const tecnico = el("input", { placeholder: "Técnico responsável" });
  const prazo = el("input", { type: "number", min: "1", max: "365", placeholder: "5" });
  const orcamento = el("input", { type: "number", step: "0.01", min: "0", placeholder: "0,00" });
  const garantia = el("input", { type: "checkbox" });

  const campoAtivo = ativoFixo
    ? el("div", { class: "field" },
        el("label", {}, "Ativo"),
        el("div", { style: "font-weight:600" }, `${ativoFixo.patrimonio} — ${ativoFixo.modelo || "sem modelo"}`),
        el("span", { class: "hint" }, "Ao abrir, o ativo entra em manutenção."))
    : el("div", { class: "field" },
        el("label", {}, "Ativo *"),
        seletor.elemento,
        el("span", { class: "hint" }, "Digite parte do patrimônio, do modelo ou do nº de série."));

  dialog({
    title: "Abrir chamado",
    body: el("div", {},
      campoAtivo,
      el("div", { class: "field" }, el("label", {}, "Problema"), desc),
      el("div", { class: "row wrap", style: "gap:12px" },
        el("div", { class: "field", style: "flex:1 1 200px" }, el("label", {}, "Fornecedor"), forSel,
          el("span", { class: "hint" }, "Em branco: conserto pela equipe interna.")),
        el("div", { class: "field", style: "flex:1 1 140px" }, el("label", {}, "Prazo (dias úteis)"), prazo)),
      el("div", { class: "row wrap", style: "gap:12px" },
        el("div", { class: "field", style: "flex:1 1 200px" }, el("label", {}, "Técnico"), tecnico),
        el("div", { class: "field", style: "flex:1 1 140px" }, el("label", {}, "Orçamento (R$)"), orcamento)),
      el("label", { class: "row", style: "gap:8px" }, garantia, "Coberto pela garantia do fabricante"),
    ),
    actions: [
      { label: "Cancelar", variant: "text" },
      { label: "Abrir", variant: "filled", onClick: async (close) => {
        const idAtivo = ativoFixo ? ativoFixo.id : seletor.id();
        if (!idAtivo) { toast("Selecione o ativo na busca"); return; }
        const payload = {
          ativo_id: idAtivo, descricao: desc.value || null, tecnico: tecnico.value || null,
          fornecedor_id: forSel.value ? Number(forSel.value) : null,
          prazo_dias: prazo.value ? Number(prazo.value) : null,
          orcamento: orcamento.value ? Number(orcamento.value) : null,
          em_garantia: garantia.checked,
        };
        try {
          await api.post("/manutencoes", payload);
          close();
          toast("Chamado aberto — ativo em manutenção", "Ver manutenções", () => { location.hash = "#/manutencoes"; });
          // Veio da LEITURA: continua na tela para ler o próximo equipamento.
          if (!ativoFixo && location.hash.startsWith("#/manutencoes")) renderManutencoes(document.getElementById("view"));
        } catch (e) { mostrarErro(e, "abrir o chamado"); }
      } },
    ],
  });
}

async function mudarStatus(m, novoStatus) {
  // Concluir passa por uma janela que EXIGE o comentário do que foi feito.
  if (novoStatus === "concluida") return concluirManutencao(m);

  try {
    await api.patch(`/manutencoes/${m.id}`, { status: novoStatus });
    toast(`Manutenção ${STATUS_LABEL[novoStatus].toLowerCase()}`);
    renderManutencoes(document.getElementById("view"));
  } catch (e) { mostrarErro(e); }
}

/**
 * Janela de conclusão: pede o comentário do que foi feito.
 *
 * O botão só libera com o campo preenchido — e o backend também recusa sem
 * comentário, porque a regra não pode depender só da tela.
 */
function concluirManutencao(m) {
  const comentario = el("textarea", {
    placeholder: "O que foi feito nesta manutenção?",
    rows: "4",
  });

  // Botão montado à parte para ficar DESABILITADO até haver comentário.
  const botaoConcluir = el("button", {
    class: "btn filled",
    disabled: true,
    onclick: async () => {
      const texto = comentario.value.trim();
      if (!texto) { toast("Escreva o comentário do que foi feito"); return; }
      try {
        await api.patch(`/manutencoes/${m.id}`, {
          status: "concluida",
          comentario_conclusao: texto,
        });
        fecharDialogo();
        toast("Manutenção concluída");
        renderManutencoes(document.getElementById("view"));
      } catch (e) { mostrarErro(e, "concluir a manutenção"); }
    },
  }, "Concluir manutenção");

  // Libera o botão assim que houver texto (e trava de novo se apagar tudo).
  comentario.addEventListener("input", () => {
    botaoConcluir.disabled = comentario.value.trim().length === 0;
  });

  const { close: fecharDialogo } = dialog({
    title: `Concluir manutenção #${m.id}`,
    body: el("div", {},
      el("p", { class: "muted", style: "margin-top:0;font-size:13px" },
        "Descreva o que foi feito. O comentário fica registrado junto com o seu nome "
        + "como responsável pela conclusão."),
      el("div", { class: "field" }, el("label", {}, "Comentário *"), comentario),
    ),
    actions: [
      { label: "Cancelar", variant: "text" },
      { elemento: botaoConcluir },
    ],
  });

  setTimeout(() => comentario.focus(), 50);
}

async function anexar(m) {
  const input = el("input", { type: "file", accept: ".pdf,.txt,image/png,image/jpeg,image/webp,image/gif" });
  dialog({
    title: "Anexar arquivo",
    body: el("div", { class: "field" }, el("label", {}, "Arquivo"), input,
      el("span", { class: "hint" }, "PDF, TXT, PNG, JPG, WebP ou GIF. Limite de 20 MB.")),
    actions: [
      { label: "Cancelar", variant: "text" },
      { label: "Enviar", variant: "filled", onClick: async (close) => {
        if (!input.files.length) { toast("Selecione um arquivo"); return; }
        if (input.files[0].size > 20 * 1024 * 1024) { toast("O anexo pode ter até 20 MB"); return; }
        const fd = new FormData();
        fd.append("file", input.files[0]);
        try {
          await api.postForm(`/manutencoes/${m.id}/anexos`, fd);
          close(); toast("Anexo enviado");
        } catch (e) { mostrarErro(e, "enviar o anexo"); }
      } },
    ],
  });
}

async function verDetalhe(m, lookups) {
  const anexos = await api.get(`/manutencoes/${m.id}/anexos`).catch(() => []);
  const rows = [
    ["Status", STATUS_LABEL[m.status] || m.status],
    ["Ativo", m.patrimonio ? `${m.patrimonio}${m.modelo ? ` · ${m.modelo}` : ""}` : `#${m.ativo_id}`],
    ["Fornecedor", lookups.fornecedores.find((f) => f.id === m.fornecedor_id)?.nome || "—"],
    ["Custo", fmtMoney(m.custo)], ["Técnico", m.tecnico || "—"],
    ["Abertura", fmtDate(m.data_abertura, true)], ["Conclusão", m.data_conclusao ? fmtDate(m.data_conclusao, true) : "—"],
    // Preenchido pelo sistema com o usuário logado que fechou a ordem.
    ["Concluída por", m.concluido_por_nome || "—"],
    ["Descrição", m.descricao || "—"],
    ...(m.comentario_conclusao
      ? [["Comentário da conclusão", m.comentario_conclusao]]
      : []),
  ];
  dialog({
    title: `Manutenção ${m.os || `#${m.id}`}`,
    body: el("div", {},
      ...rows.map(([k, v]) => el("div", { class: "row", style: "justify-content:space-between;border-bottom:1px solid var(--md-sys-color-outline-variant);padding:6px 0" }, el("span", { class: "muted" }, k), el("span", {}, String(v)))),
      el("h4", { class: "muted", style: "margin:12px 0 4px" }, "Anexos"),
      ...(anexos.length ? anexos.map((a) => el("div", { class: "row", style: "justify-content:space-between" }, el("span", {}, a.nome_arquivo), el("button", {
        class: "iconbtn", title: "Baixar anexo",
        // O download precisa do token: um `<a href="/api/...">` abriria sem o
        // cabeçalho de autorização e o servidor responderia 401.
        onclick: async () => {
          try {
            const url = await api.blob(`/manutencoes/${m.id}/anexos/${a.id}/download`);
            const link = document.createElement("a");
            link.href = url;
            link.download = a.nome_arquivo;
            link.click();
            setTimeout(() => URL.revokeObjectURL(url), 5000);
          } catch (e) { mostrarErro(e, "baixar o anexo"); }
        },
        html: icon("download", 18),
      }))) : [el("p", { class: "muted" }, "Sem anexos")]),
    ),
    actions: [
      { label: "Fechar", variant: "text" },
      ...(state.canWrite && (m.status === "aberta" || m.status === "em_andamento") ? [
        { label: "Concluir", variant: "filled", onClick: (close) => { close(); mudarStatus(m, "concluida"); } },
        ...(m.status === "aberta" ? [{ label: "Iniciar", variant: "tonal", onClick: (close) => { close(); mudarStatus(m, "em_andamento"); } }] : []),
        { label: "Cancelar", variant: "outlined", onClick: (close) => { close(); mudarStatus(m, "cancelada"); } },
        { label: "Anexar", variant: "outlined", onClick: () => anexar(m) },
      ] : []),
    ],
  });
}

// ---------------------------------------------------------------------------
// Edição rápida e orçamento
// ---------------------------------------------------------------------------
function editar(m, lookups) {
  const forSel = el("select", { html: optionsOf(lookups.fornecedores) });
  forSel.value = m.fornecedor_id ? String(m.fornecedor_id) : "";
  const tecnico = el("input", { value: m.tecnico || "" });
  const prazo = el("input", { type: "number", min: "1", max: "365", value: m.prazo_dias || "" });
  const orcamento = el("input", { type: "number", step: "0.01", min: "0", value: m.orcamento ?? "" });
  const garantia = el("input", { type: "checkbox" });
  garantia.checked = !!m.em_garantia;
  dialog({
    title: `Editar ${m.os}`,
    body: el("div", {},
      el("div", { class: "field" }, el("label", {}, "Fornecedor"), forSel),
      el("div", { class: "field" }, el("label", {}, "Técnico"), tecnico),
      el("div", { class: "row wrap", style: "gap:12px" },
        el("div", { class: "field", style: "flex:1 1 140px" }, el("label", {}, "Prazo (dias úteis)"), prazo),
        el("div", { class: "field", style: "flex:1 1 140px" }, el("label", {}, "Orçamento (R$)"), orcamento)),
      el("label", { class: "row", style: "gap:8px" }, garantia, "Coberto pela garantia do fabricante"),
      el("p", { class: "muted" }, "Mudar o valor do orçamento faz ele voltar a esperar aprovação.")),
    actions: [
      { label: "Cancelar", variant: "text" },
      { label: "Salvar", variant: "filled", onClick: async (close) => {
        const corpo = {
          fornecedor_id: forSel.value ? Number(forSel.value) : null,
          tecnico: tecnico.value.trim() || null,
          prazo_dias: prazo.value ? Number(prazo.value) : null,
          em_garantia: garantia.checked,
        };
        if (orcamento.value !== "") corpo.orcamento = Number(orcamento.value);
        try {
          await api.patch(`/manutencoes/${m.id}`, corpo);
          close();
          toast("Chamado atualizado");
          renderManutencoes(document.getElementById("view"));
        } catch (e) { mostrarErro(e, "salvar o chamado"); }
      } },
    ],
  });
}

async function decidirOrcamento(m, aprovar) {
  const pergunta = aprovar
    ? `Aprovar o orçamento de ${moeda(m.orcamento, 2)} para ${m.os}?` + (m.em_garantia ? " Coberto pela garantia: o custo fica zero." : " O valor vira o custo da ordem.")
    : `Recusar o orçamento de ${moeda(m.orcamento, 2)}? A ordem continua aberta para outro orçamento ou cancelamento.`;
  if (!await confirmSheet(aprovar ? "Aprovar orçamento" : "Recusar orçamento", pergunta,
    { confirmLabel: aprovar ? "Aprovar" : "Recusar", danger: !aprovar })) return;
  try {
    await api.post(`/manutencoes/${m.id}/orcamento`, { aprovar });
    toast(aprovar ? "Orçamento aprovado" : "Orçamento recusado");
    renderManutencoes(document.getElementById("view"));
  } catch (e) { mostrarErro(e, "decidir o orçamento"); }
}

// ---------------------------------------------------------------------------
// Tela
// ---------------------------------------------------------------------------
export async function renderManutencoes(root) {
  ctx.setTitle("Manutenções");
  ctx.setFab(null);

  let dados = null;
  let lookups = null;
  const exportar = el("button", { class: "btn outline", type: "button", html: icon("download", 18) + " Exportar",
    onclick: () => dados && baixarCsv(filtrar(dados.itens)) });
  const corpo = el("div", {}, skeleton(6));
  root.innerHTML = "";
  root.append(
    el("div", { class: "ativos-topo row between wrap" },
      el("div", {}, el("h1", { class: "page-title" }, "Manutenções"),
        el("p", { class: "page-sub" }, `Ordens de serviço, garantia e custo de reparo · ${state.dominioNaFrase}`)),
      el("div", { class: "row wrap ativos-topo-acoes" }, exportar,
        state.canWrite ? el("button", { class: "btn filled", type: "button", onclick: () => lookups && openForm(lookups),
          html: icon("add", 18) + " Abrir chamado" }) : null)),
    corpo,
  );

  try {
    [dados, lookups] = await Promise.all([api.get("/manutencoes/painel", { dominio: state.dominio }), loadLookups()]);
  } catch (e) {
    corpo.replaceChildren(el("p", { class: "text-error" }, e.message));
    return;
  }
  if (!corpo.isConnected) return;
  // Vindo da busca (Ctrl+K → "Abrir manutenção"): abre o chamado, já com o
  // ativo quando ele veio no endereço.
  const pedido = new URLSearchParams(location.hash.split("?")[1] || "");
  if (pedido.get("novo") === "1") {
    history.replaceState(null, "", "#/manutencoes");
    if (state.canWrite) {
      const ativoId = Number(pedido.get("ativo"));
      const ativo = ativoId ? await api.get(`/ativos/${ativoId}`).catch(() => null) : null;
      openForm(lookups, ativo);
    }
  }
  if (!dados.itens.length) {
    corpo.replaceChildren(emptyState("manutencoes", "Nenhuma manutenção",
      "Abra um chamado quando um equipamento quebrar: o prazo, o orçamento e a garantia ficam acompanhados aqui."));
    return;
  }

  const abas = el("div", { class: "ativos-abas mon-abas", role: "tablist", "aria-label": "Situação das ordens" });
  const fornecedores = [...new Map(dados.itens.filter(i => i.fornecedor_id).map(i => [i.fornecedor_id, i.fornecedor_nome])).entries()]
    .sort((a, b) => String(a[1]).localeCompare(String(b[1])));
  const selFornecedor = el("select", { "aria-label": "Fornecedor" },
    el("option", { value: "" }, "Fornecedor: qualquer"), el("option", { value: "interno" }, "Equipe interna"),
    ...fornecedores.map(([id, nome]) => el("option", { value: id }, nome)));
  selFornecedor.value = fornecedorAtual;
  const filtroFornecedor = el("label", { class: "tr-filtro" + (fornecedorAtual ? " ativo" : ""), html: icon("building", 16) }, selFornecedor);
  selFornecedor.addEventListener("change", () => {
    fornecedorAtual = selFornecedor.value;
    filtroFornecedor.classList.toggle("ativo", !!fornecedorAtual);
    desenhar();
  });
  const campoBusca = el("input", { type: "search", placeholder: "OS, patrimônio ou problema", "aria-label": "Buscar ordem", value: buscaAtual });
  campoBusca.addEventListener("input", () => { buscaAtual = campoBusca.value; desenhar(); });
  const lista = el("div");
  const lateral = el("aside", { class: "ct-lateral" });
  corpo.replaceChildren(
    indicadores(dados),
    el("div", { class: "ct-layout mt-layout" },
      el("div", { class: "ct-principal" },
        el("div", { class: "mon-barra" }, abas,
          el("div", { class: "mon-barra-direita tr-filtros" }, filtroFornecedor,
            el("label", { class: "ativos-busca mon-busca" }, el("span", { html: icon("search", 18) }), campoBusca))),
        lista),
      lateral),
  );

  const naAba = (i) => abaAtual === "abertas" ? ["aberta", "em_andamento"].includes(i.status) : i.status === (abaAtual === "concluidas" ? "concluida" : "cancelada");
  function filtrar(itens) {
    const termo = normalizar(buscaAtual);
    return itens.filter(i => (!fornecedorAtual || (fornecedorAtual === "interno" ? !i.fornecedor_id : String(i.fornecedor_id) === fornecedorAtual))
      && (!termo || normalizar(`${i.os} ${i.patrimonio} ${i.numero_serie} ${i.descricao} ${i.modelo}`).includes(termo)));
  }

  const partes = criarPartes(() => desenhar());
  function desenhar() {
    const base = filtrar(dados.itens);
    abas.replaceChildren(...[["abertas", "Em aberto", "aberta"], ["concluidas", "Concluídas", "concluida"], ["canceladas", "Canceladas", "cancelada"]]
      .map(([chave, rotulo]) => {
        const anterior = abaAtual;
        abaAtual = chave;
        const qtd = base.filter(naAba).length;
        abaAtual = anterior;
        return el("button", { type: "button", role: "tab", class: "ativos-aba" + (abaAtual === chave ? " ativa" : ""),
          "aria-selected": String(abaAtual === chave), onclick: () => { abaAtual = chave; selecionada = null; desenhar(); } },
        rotulo, el("span", { class: "ativos-aba-qtd" }, String(qtd)));
      }));
    // Em aberto: o mais urgente primeiro (orçamento esperando, depois fora do prazo).
    const peso = (i) => (i.orcamento_status === "pendente" ? 4 : 0) + (i.fora_prazo ? 2 : 0);
    const visiveis = base.filter(naAba).sort((a, b) => abaAtual === "abertas"
      ? (peso(b) - peso(a)) || (b.dias_uteis - a.dias_uteis)
      : String(b.data_conclusao || b.data_abertura).localeCompare(String(a.data_conclusao || a.data_abertura)));
    const atual = visiveis.find(i => i.id === selecionada) || visiveis[0] || null;
    selecionada = atual?.id ?? null;
    const naTela = partes.recortar(visiveis, [abaAtual, fornecedorAtual, buscaAtual].join("|"));
    lista.replaceChildren(...(visiveis.length ? [tabela(naTela, atual, (i) => {
      selecionada = i.id;
      desenhar();
      // Com o painel abaixo da lista (telas estreitas), leva até ele.
      if (matchMedia("(max-width: 1200px)").matches) lateral.scrollIntoView({ behavior: "smooth", block: "start" });
    }), partes.mais(visiveis)].filter(Boolean)
      : [el("p", { class: "muted", style: "padding:24px 4px" }, "Nenhuma ordem com esse filtro.")]));
    lateral.replaceChildren(...[atual ? painelDaOrdem(atual, dados, lookups) : null, aindaNaGarantia(dados, lookups)].filter(Boolean));
  }

  desenhar();
}

function kpi(rotulo, valor, sub, tom = "") {
  return el("div", { class: "card mon-kpi " + tom },
    el("div", { class: "mon-kpi-rotulo" }, rotulo),
    el("div", { class: "mon-kpi-valor" }, valor),
    el("div", { class: "mon-kpi-sub" }, ...[sub].flat().filter(v => v !== null && v !== "")));
}

function indicadores(dados) {
  const r = dados.resumo;
  const dias = (n) => n.toLocaleString(LOCALE_NUMEROS, { maximumFractionDigits: 1 });
  let tempo = "Nenhuma concluída em 90 dias";
  if (r.tempo_medio_dias != null) {
    tempo = r.tempo_medio_anterior == null ? "nos últimos 90 dias" : [
      el("b", { class: r.tempo_medio_dias <= r.tempo_medio_anterior ? "ativos-ok" : "ativos-aviso" },
        `${r.tempo_medio_dias <= r.tempo_medio_anterior ? "−" : "+"}${dias(Math.abs(r.tempo_medio_dias - r.tempo_medio_anterior))} dia`),
      " vs. trimestre anterior"];
  }
  return el("div", { class: "mon-kpis" },
    kpi("Abertas", String(r.abertas),
      r.abertas ? `${r.com_fornecedor} com fornecedor · ${r.com_equipe} com a equipe` : "Nenhum equipamento parado"),
    kpi("Fora do prazo", String(r.fora_prazo), `SLA de ${dados.sla_dias} dias úteis`, r.fora_prazo ? "erro" : ""),
    kpi("Custo no mês", moeda(r.custo_mes),
      r.evitado_garantia_mes ? [el("b", { class: "ativos-ok" }, moeda(r.evitado_garantia_mes)), " evitados pela garantia"]
        : r.orcamentos_pendentes ? el("b", { class: "ativos-aviso" }, `${r.orcamentos_pendentes} orçamento${r.orcamentos_pendentes === 1 ? "" : "s"} para aprovar`)
          : "Ordens concluídas neste mês"),
    kpi("Tempo médio de reparo", r.tempo_medio_dias == null ? "—" : `${dias(r.tempo_medio_dias)} dia${r.tempo_medio_dias >= 1 && r.tempo_medio_dias < 2 ? "" : "s"}`, tempo),
  );
}

const comQuem = (i) => (i.fornecedor_nome || (i.tecnico ? i.tecnico : "Equipe interna")) + (i.em_garantia ? " (garantia)" : "");

function abertaHa(i) {
  if (i.status === "concluida") return ["concluída", ""];
  if (i.status === "cancelada") return ["cancelada", ""];
  const texto = i.dias_uteis === 0 ? "hoje" : `${i.dias_uteis} dia${i.dias_uteis === 1 ? "" : "s"}`;
  return [texto, i.fora_prazo ? "erro" : i.dias_uteis >= i.prazo_dias ? "aviso" : ""];
}

function seloStatus(status) {
  const tom = { aberta: "erro", em_andamento: "aviso", concluida: "ok", cancelada: "" }[status];
  return el("span", { class: "mt-status " + tom }, el("span", { class: "dot" }), STATUS_LABEL[status] || status);
}

function custoDa(i) {
  if (i.orcamento_status === "pendente") return el("span", { class: "ativos-aviso", title: "Orçamento esperando aprovação" }, moeda(i.orcamento) + "?");
  if (i.custo != null) return moeda(i.custo);
  return "—";
}

function tabela(itens, atual, escolher) {
  return el("div", { class: "card ativos-tabela-caixa mon-tabela-caixa" },
    el("table", { class: "data ativos-tabela mt-tabela" },
      el("thead", {}, el("tr", {}, ...["OS", "Problema", "Com quem", "Aberta há", "Custo", "Status"].map(c => el("th", {}, c)))),
      el("tbody", {}, ...itens.map(i => {
        const [ha, tom] = abertaHa(i);
        return el("tr", { tabindex: 0, class: atual?.id === i.id ? "selecionada" : "", "aria-selected": String(atual?.id === i.id),
          onclick: () => escolher(i),
          onkeydown: ev => { if (["Enter", " "].includes(ev.key)) { ev.preventDefault(); escolher(i); } } },
        el("td", {}, el("b", {}, i.os), el("div", { class: "muted mon-tabela-sub" }, i.patrimonio || i.numero_serie || "—")),
        el("td", { class: "mt-problema" }, el("b", {}, i.descricao || "Sem descrição"), el("div", { class: "muted mon-tabela-sub" }, i.modelo || "—")),
        el("td", {}, comQuem(i)),
        el("td", { class: tom ? "ativos-" + tom : "" }, ha),
        el("td", { class: "num" }, custoDa(i)),
        el("td", {}, seloStatus(i.status)));
      }))));
}

/** As quatro etapas: aberta, com quem conserta, orçamento, concluída. */
function etapas(m) {
  const feitas = m.status === "concluida" ? 4
    : m.orcamento_status === "aprovado" ? 3 : m.orcamento_status === "pendente" ? 2.5 : (m.fornecedor_id || m.tecnico) ? 2 : 1;
  const nomes = ["Aberta", m.fornecedor_id ? "Fornecedor" : "Equipe", "Orçamento", "Concluída"];
  return el("ol", { class: "mt-etapas" }, ...nomes.map((nome, n) => el("li", {
    class: n + 1 <= feitas ? "feito" : n + 0.5 === feitas ? "atual" : "" }, nome)));
}

function garantiaTexto(m) {
  if (!m.garantia_fim) return ["Sem garantia cadastrada", "muted"];
  const d = new Date(m.garantia_fim + "T12:00");
  if (m.garantia_vigente) return [`Até ${d.toLocaleDateString(LOCALE)}`, "ativos-ok"];
  return [`Vencida em ${d.toLocaleDateString(LOCALE, { month: "2-digit", year: "numeric" })}`, ""];
}

function painelDaOrdem(m, dados, lookups) {
  const aberta = ["aberta", "em_andamento"].includes(m.status);
  const [garantia, tomGarantia] = garantiaTexto(m);
  const orcamento = m.orcamento == null ? ["Sem orçamento", "muted"]
    : m.orcamento_status === "pendente" ? [`${moeda(m.orcamento)} aguardando aprovação`, "ativos-aviso"]
      : m.orcamento_status === "recusado" ? [`${moeda(m.orcamento)} recusado`, "ativos-erro"]
        : [`${moeda(m.orcamento)} aprovado${m.em_garantia ? " · coberto pela garantia" : ""}`, ""];
  const reparos = `${m.reparos_12m}º em 12 meses` + (m.custo_12m ? ` · ${moeda(m.custo_12m)}` : "");
  const linha = (rotulo, valor, tom = "") => el("div", { class: "mt-linha" }, el("span", { class: "muted" }, rotulo), el("b", { class: tom }, valor));
  const pendente = aberta && m.orcamento_status === "pendente" && state.canWrite;
  const menu = [
    ["Detalhes e anexos", "doc", () => verDetalhe(m, lookups)],
    ...(aberta && state.canWrite ? [
      ["Editar prazo e orçamento", "edit", () => editar(m, lookups)],
      m.status === "aberta" ? ["Iniciar reparo", "manutencao", () => mudarStatus(m, "em_andamento")] : null,
      ["Anexar arquivo", "upload", () => anexar(m)],
      ["Cancelar ordem", "close", () => mudarStatus(m, "cancelada"), true],
    ] : []),
  ].filter(Boolean);
  return el("section", { class: "card ct-painel mt-ordem", "aria-label": `Ordem ${m.os}` },
    el("div", { class: "mt-ordem-topo" },
      el("div", {}, el("div", { class: "muted mon-tabela-sub" }, `${m.os} · ${m.patrimonio || m.numero_serie || "—"}`),
        el("h2", { class: "mt-ordem-nome" }, m.modelo || m.descricao || "Equipamento")),
      seloStatus(m.status)),
    etapas(m),
    linha(m.fornecedor_id ? "Fornecedor" : "Com quem", `${comQuem(m)} · prazo ${m.prazo_dias} dias`),
    linha("Orçamento", ...orcamento),
    linha("Garantia", garantia, tomGarantia),
    linha("Reparos", reparos, m.avaliar_troca ? "ativos-erro" : ""),
    m.avaliar_troca && aberta ? el("div", { class: "mt-alerta" },
      el("span", { class: "mt-alerta-icone", html: icon("graficos", 20) }),
      el("div", {}, el("b", {}, `Reparo + histórico = ${m.percentual_valor}% do valor`),
        el("div", { class: "muted" }, m.orcamento_status === "pendente" ? "Vale avaliar a troca antes de aprovar"
          : "Considere trocar o equipamento no próximo defeito"))) : null,
    el("div", { class: "mt-ordem-acoes" },
      pendente ? el("button", { type: "button", class: "btn filled", onclick: () => decidirOrcamento(m, true) }, "Aprovar orçamento") : null,
      pendente ? el("button", { type: "button", class: "btn outline", onclick: () => decidirOrcamento(m, false) }, "Recusar") : null,
      !pendente && aberta && state.canWrite ? el("button", { type: "button", class: "btn filled", onclick: () => mudarStatus(m, "concluida") }, "Concluir") : null,
      !pendente && aberta && state.canWrite && m.orcamento == null ? el("button", { type: "button", class: "btn outline", onclick: () => editar(m, lookups) }, "Registrar orçamento") : null,
      el("button", { type: "button", class: "iconbtn", title: "Mais ações", "aria-label": `Mais ações de ${m.os}`, "aria-haspopup": "menu",
        html: icon("dotsV", 20), onclick: ev => menuDeAcoes(ev.currentTarget, menu) })),
    m.comentario_conclusao ? el("p", { class: "muted mt-laudo" }, `Laudo: ${m.comentario_conclusao}`) : null);
}

function aindaNaGarantia(dados, lookups) {
  if (!dados.na_garantia.length) return null;
  return el("section", { class: "card ct-painel" },
    el("h2", { class: "ct-painel-titulo" }, "Ainda na garantia"),
    ...dados.na_garantia.slice(0, 5).map(i => el("div", { class: "ct-decidir" },
      el("span", { class: "ct-decidir-icone ok", html: icon("shield", 19) }),
      el("div", { class: "ct-decidir-texto" },
        el("b", {}, `${i.patrimonio || i.numero_serie} · ${(i.descricao || "sem descrição").toLowerCase()}`),
        el("div", { class: "muted" }, `Garantia até ${new Date(i.garantia_fim + "T12:00").toLocaleDateString(LOCALE)} · acione o fabricante`),
        state.canWrite ? el("div", { class: "ct-decidir-acoes" },
          el("button", { type: "button", class: "btn outline small", onclick: async () => {
            try {
              await api.patch(`/manutencoes/${i.id}`, { em_garantia: true });
              toast(`${i.os} marcada como garantia`);
              renderManutencoes(document.getElementById("view"));
            } catch (e) { mostrarErro(e, "marcar a garantia"); }
          } }, "Usar a garantia"),
          el("button", { type: "button", class: "btn text small", onclick: () => editar(i, lookups) }, "Editar")) : null))),
    el("p", { class: "muted ct-painel-nota" }, "Ordens em aberto de equipamentos com garantia vigente, ainda sem a garantia acionada."));
}

function baixarCsv(itens) {
  const linhas = [["OS", "Patrimônio", "Equipamento", "Problema", "Com quem", "Status", "Abertura", "Conclusão", "Dias úteis",
    "Prazo", "Fora do prazo", "Orçamento", "Situação do orçamento", "Custo", "Garantia"],
  ...itens.map(i => [i.os, i.patrimonio || "", i.modelo || "", i.descricao || "", comQuem(i), STATUS_LABEL[i.status] || i.status,
    fmtDate(i.data_abertura), i.data_conclusao ? fmtDate(i.data_conclusao) : "", i.dias_uteis, i.prazo_dias,
    i.fora_prazo ? "sim" : "não", i.orcamento ?? "", i.orcamento_status || "", i.custo ?? "", i.garantia_fim || ""])];
  const celula = v => typeof v === "number" ? String(v).replace(".", ",") : `"${String(v).replace(/"/g, '""')}"`;
  const csv = linhas.map(l => l.map(celula).join(";")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `manutencoes-${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
