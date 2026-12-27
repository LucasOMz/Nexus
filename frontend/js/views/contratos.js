/**
 * Contratos de locação, comodato e compra — indicadores, lista, vencimentos
 * e o que pede decisão.
 *
 * A tela existe para tornar visível o que o financeiro já calcula: quanto
 * se paga por mês, quais contratos vencem e o que acontece quando alguém
 * exerce a opção de compra.
 *
 * Os números do topo saem da mesma lista que a tabela mostra (a da planta
 * ativa): não há como o indicador dizer uma coisa e a lista outra.
 *
 * @module views/contratos
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, mostrarErro, emptyState, skeleton } from "../ui.js";
import { blocoAvisos, carregarAvisos } from "./avisos_email.js";
import { LOCALE, LOCALE_NUMEROS, plural, t } from "../idioma.js";

const TIPOS = [
  ["locacao", t("Locação")],
  ["comodato", t("Comodato")],
  ["compra", t("Compra")],
];
const TIPO_ROTULO = Object.fromEntries(TIPOS);
const MESES = [t("jan"), t("fev"), t("mar"), t("abr"), t("mai"), t("jun"), t("jul"), t("ago"), t("set"), t("out"), t("nov"), t("dez")];
const NOME_INVENTARIO = {
  impressora: (n) => plural(n, "{n} impressora", "{n} impressoras"),
  smartphone: (n) => plural(n, "{n} smartphone ou tablet", "{n} smartphones e tablets"),
  infra: (n) => plural(n, "{n} equipamento em Infraestrutura", "{n} equipamentos em Infraestrutura"),
  ti: (n) => plural(n, "{n} equipamento em Computadores", "{n} equipamentos em Computadores"),
};

// Aba, busca e recorte sobrevivem a um recarregamento da tela.
let abaAtual = "todos";
let buscaAtual = "";
// Recorte vindo dos indicadores: "vencendo" (90 dias) ou "vencidos".
let recorte = "";

export async function renderContratos(root) {
  ctx.setTitle(t("Contratos"));
  ctx.setFab(null);
  root.innerHTML = "";

  const exportar = el("button", { class: "btn outline", type: "button", html: icon("download", 18) + " " + t("Exportar custos"),
    // Planilha de custo mensal. Existe porque o custo de locação não aparece
    // em lugar nenhum do financeiro tradicional — ele não é patrimônio nem
    // deprecia. É o que permite conferir a fatura do fornecedor.
    onclick: async (ev) => {
      const b = ev.currentTarget;
      b.disabled = true;
      try {
        const url = await api.blob("/financeiro/contratos.csv");
        const a = document.createElement("a");
        a.href = url;
        a.download = "nexus-contratos.csv";
        a.click();
        // Sem revogar, a URL temporária fica viva até a página recarregar.
        setTimeout(() => URL.revokeObjectURL(url), 5000);
      } catch (e) { mostrarErro(e); }
      b.disabled = false;
    } });

  const corpo = el("div", {}, skeleton(5));
  root.append(
    el("div", { class: "ativos-topo row between wrap" },
      el("div", {}, el("h1", { class: "page-title" }, t("Contratos")),
        el("p", { class: "page-sub" }, t("Locação, comodato e compra · custo mensal e vencimentos"))),
      el("div", { class: "row wrap ativos-topo-acoes" },
        state.podeModulo("financeiro") ? exportar : null,
        state.podeEditar("contratos") ? el("button", { class: "btn filled", type: "button", onclick: () => formulario(null, root),
          html: icon("add", 18) + " " + t("Novo contrato") }) : null)),
    corpo,
  );

  let contratos;
  try {
    contratos = await api.get("/contratos");
  } catch (e) {
    corpo.replaceChildren(el("p", { class: "text-error" }, e.message));
    return;
  }
  if (!corpo.isConnected) return;
  if (!contratos.length) {
    corpo.replaceChildren(emptyState("relatorios", t("Nenhum contrato cadastrado"),
      t("Cadastre uma locação para acompanhar o custo mensal e o vencimento.")));
    return;
  }

  const indicadores = el("div", { class: "mon-kpis ct-kpis" });
  const abas = el("div", { class: "ativos-abas mon-abas", role: "tablist", "aria-label": t("Tipo de contrato") });
  const campoBusca = el("input", { type: "search", placeholder: t("Número ou fornecedor"), "aria-label": t("Buscar contrato"), value: buscaAtual });
  const lista = el("div");
  corpo.replaceChildren(
    indicadores,
    el("div", { class: "ct-layout" },
      el("div", { class: "ct-principal" },
        el("div", { class: "mon-barra" }, abas,
          el("div", { class: "mon-barra-direita" },
            el("label", { class: "ativos-busca mon-busca" }, el("span", { html: icon("search", 18) }), campoBusca))),
        lista),
      el("aside", { class: "ct-lateral" }, linhaDoTempo(contratos, root), decidirAgora(contratos, root))),
  );
  campoBusca.addEventListener("input", () => { buscaAtual = campoBusca.value; desenharLista(); });

  function desenhar() {
    desenharIndicadores();
    desenharAbas();
    desenharLista();
  }

  function desenharIndicadores() {
    const locacoes = contratos.filter(c => c.tipo === "locacao" && emVigor(c));
    const mensal = locacoes.reduce((soma, c) => soma + Number(c.valor_mensal || 0), 0);
    const porTipo = tipo => contratos.filter(c => c.tipo === tipo && (tipo === "compra" || emVigor(c)))
      .reduce((soma, c) => soma + c.total_ativos, 0);
    const vencendo = contratos.filter(venceEm90);
    const emJogo = vencendo.reduce((soma, c) => soma + Number(c.valor_mensal || 0), 0);
    const vencidos = contratos.filter(vencidoSemRenovacao);
    const descobertos = vencidos.reduce((soma, c) => soma + c.total_ativos, 0);
    const filtro = (chave, cartao) => {
      cartao.classList.add("ct-kpi-filtro");
      cartao.classList.toggle("ativo", recorte === chave);
      cartao.tabIndex = 0;
      cartao.setAttribute("role", "button");
      cartao.setAttribute("aria-pressed", String(recorte === chave));
      const alternar = () => { recorte = recorte === chave ? "" : chave; desenhar(); };
      cartao.addEventListener("click", alternar);
      cartao.addEventListener("keydown", ev => { if (["Enter", " "].includes(ev.key)) { ev.preventDefault(); alternar(); } });
      return cartao;
    };
    indicadores.replaceChildren(
      indicador(t("Custo mensal"), moeda(mensal, 0), plural(locacoes.length, "{n} contrato de locação em vigor", "{n} contratos de locação em vigor")),
      indicador(t("Equipamentos em contrato"), inteiro(porTipo("locacao") + porTipo("comodato") + porTipo("compra")),
        `${inteiro(porTipo("locacao"))} locados · ${inteiro(porTipo("comodato"))} comodato · ${inteiro(porTipo("compra"))} comprados`),
      filtro("vencendo", indicador(t("Vencem em 90 dias"), String(vencendo.length),
        vencendo.length ? [el("b", { class: "ativos-aviso" }, t("{valor}/mês", { valor: moeda(emJogo, 0) })), " " + t("em jogo")] : t("Nenhum vencimento próximo"),
        vencendo.length ? "aviso" : "")),
      filtro("vencidos", indicador(t("Vencidos sem renovação"), String(vencidos.length),
        vencidos.length ? plural(descobertos, "{n} equipamento sem cobertura", "{n} equipamentos sem cobertura", { n: inteiro(descobertos) }) : t("Nenhum contrato vencido com equipamentos"),
        vencidos.length ? "erro" : "")),
    );
  }

  function desenharAbas() {
    const opcoes = [["todos", t("Todos")], ...TIPOS];
    abas.replaceChildren(...opcoes.map(([chave, rotulo]) => el("button", {
      type: "button", role: "tab", class: "ativos-aba" + (abaAtual === chave ? " ativa" : ""),
      "aria-selected": String(abaAtual === chave),
      onclick: () => { abaAtual = chave; desenharAbas(); desenharLista(); },
    }, rotulo, el("span", { class: "ativos-aba-qtd" },
      String(chave === "todos" ? contratos.length : contratos.filter(c => c.tipo === chave).length)))));
  }

  function desenharLista() {
    const termo = normalizar(buscaAtual);
    let visiveis = contratos.filter(c =>
      (abaAtual === "todos" || c.tipo === abaAtual)
      && (!termo || normalizar(`${c.numero} ${c.fornecedor_nome || ""}`).includes(termo))
      && (recorte !== "vencendo" || venceEm90(c))
      && (recorte !== "vencidos" || vencidoSemRenovacao(c)));
    // Com recorte de vencimento, o mais urgente primeiro.
    if (recorte) visiveis = [...visiveis].sort((a, b) => a.dias_para_vencer - b.dias_para_vencer);
    const aviso = recorte ? el("div", { class: "ct-recorte" },
      recorte === "vencendo" ? t("Mostrando só os que vencem em 90 dias.") : t("Mostrando só os vencidos com equipamentos."),
      el("button", { type: "button", class: "btn text small", onclick: () => { recorte = ""; desenhar(); } }, t("Mostrar todos"))) : null;
    if (!visiveis.length) {
      lista.replaceChildren(...[aviso, el("p", { class: "muted mon-vazio", role: "status" }, t("Nenhum contrato corresponde aos filtros."))].filter(Boolean));
      return;
    }
    lista.replaceChildren(...[aviso, tabela(visiveis, root)].filter(Boolean));
  }

  desenhar();
}

function emVigor(c) {
  return c.dias_para_vencer === null || c.dias_para_vencer >= 0;
}

function venceEm90(c) {
  return c.tipo !== "compra" && c.dias_para_vencer !== null && c.dias_para_vencer >= 0 && c.dias_para_vencer <= 90;
}

/** Venceu e ainda tem equipamento vinculado: está em uso sem cobertura. */
function vencidoSemRenovacao(c) {
  return c.tipo !== "compra" && c.dias_para_vencer !== null && c.dias_para_vencer < 0 && c.total_ativos > 0;
}

function normalizar(valor) {
  return valor.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase().trim();
}

function indicador(rotulo, valor, sub, tom = "") {
  return el("div", { class: "card mon-kpi " + tom },
    el("div", { class: "mon-kpi-rotulo" }, rotulo),
    el("div", { class: "mon-kpi-valor" }, valor),
    el("div", { class: "mon-kpi-sub" }, ...[sub].flat()));
}

function moeda(valor, casas = 2) {
  return Number(valor).toLocaleString(LOCALE_NUMEROS, { style: "currency", currency: "BRL",
    minimumFractionDigits: casas, maximumFractionDigits: casas });
}

function inteiro(n) {
  return Number(n).toLocaleString(LOCALE_NUMEROS);
}

function quantosEquipamentos(c) {
  const dominios = Object.entries(c.ativos_por_dominio || {});
  if (dominios.length === 1 && NOME_INVENTARIO[dominios[0][0]]) {
    return NOME_INVENTARIO[dominios[0][0]](c.total_ativos);
  }
  return plural(c.total_ativos, "{n} equipamento", "{n} equipamentos");
}

/** Texto e tom da coluna Situação. */
function situacao(c) {
  const dias = c.dias_para_vencer;
  if (c.tipo === "compra") return [c.valor_total ? t("Pago · {valor_total}", { valor_total: moeda(c.valor_total) }) : t("Compra registrada"), ""];
  if (dias === null) return [t("Prazo indeterminado"), ""];
  if (dias < 0) {
    const meses = Math.floor(-dias / 30);
    return [meses >= 1 ? plural(meses, "Vencido há {n} mês", "Vencido há {n} meses") : plural(-dias, "Vencido há {n} dia", "Vencido há {n} dias"), "erro"];
  }
  if (dias === 0) return [t("Vence hoje"), "erro"];
  if (dias <= 90) return [plural(dias, "Vence em {n} dia", "Vence em {n} dias"), dias <= 30 ? "erro" : "aviso"];
  return [t("Vigente"), ""];
}

/** A barra de vigência: quanto do prazo já passou, na cor da urgência. */
function vigencia(c) {
  if (c.tipo === "compra") return el("span", { class: "muted ct-vigencia-texto" }, t("Compra em {inicio}", { inicio: fmtData(c.inicio) }));
  const texto = el("div", { class: "muted ct-vigencia-texto" }, fmtData(c.inicio) + " → " + (c.fim ? fmtData(c.fim) : t("indeterminado")));
  if (!c.fim) return texto;
  const inicio = new Date(c.inicio + "T12:00").getTime();
  const fim = new Date(c.fim + "T12:00").getTime();
  const passado = Math.max(0, Math.min(100, ((Date.now() - inicio) / Math.max(1, fim - inicio)) * 100));
  const [, tom] = situacao(c);
  return el("div", {}, texto,
    el("div", { class: "ct-vigencia" }, el("span", { class: tom ? "tom-" + tom : "", style: `width:${passado}%` })));
}

function tabela(contratos, root) {
  return el("div", { class: "card ativos-tabela-caixa mon-tabela-caixa" },
    el("table", { class: "data ativos-tabela ct-tabela" },
      el("thead", {}, el("tr", {}, ...[t("Contrato"), t("Tipo"), t("Equipamentos"), t("Valor mensal"), t("Vigência"), t("Situação"), ""]
        .map(nome => el("th", {}, nome)))),
      el("tbody", {}, ...contratos.map(c => {
        const [texto, tom] = situacao(c);
        const abrir = () => detalhe(c.id, root);
        return el("tr", { tabindex: 0, onclick: abrir,
          onkeydown: ev => { if (ev.target === ev.currentTarget && ["Enter", " "].includes(ev.key)) { ev.preventDefault(); abrir(); } } },
          el("td", {}, el("b", {}, c.numero), el("div", { class: "muted mon-tabela-sub" }, c.fornecedor_nome || t("Sem fornecedor"))),
          el("td", {}, el("span", { class: "badge ct-tipo " + c.tipo }, el("span", { class: "dot" }), TIPO_ROTULO[c.tipo] || c.tipo)),
          el("td", {}, t("{total_ativos} equip.", { total_ativos: inteiro(c.total_ativos) })),
          el("td", { class: "num" }, c.tipo === "compra" ? "—" : moeda(c.valor_mensal || 0)),
          el("td", { class: "ct-vigencia-celula" }, vigencia(c)),
          el("td", { class: tom ? "ativos-" + tom : "" }, texto),
          el("td", { class: "ct-seta", html: icon("chevR", 18) }));
      }))));
}

/** Uma linha por mês, dos próximos 12: cada bloco é um contrato que termina nele. */
function linhaDoTempo(contratos, root) {
  const hoje = new Date();
  const meses = Array.from({ length: 12 }, (_, i) => new Date(hoje.getFullYear(), hoje.getMonth() + i, 1));
  const colunas = meses.map(mes => {
    const doMes = contratos.filter(c => c.tipo !== "compra" && c.fim && c.dias_para_vencer >= 0
      && new Date(c.fim + "T12:00").getMonth() === mes.getMonth()
      && new Date(c.fim + "T12:00").getFullYear() === mes.getFullYear());
    return el("div", { class: "ct-mes" },
      el("div", { class: "ct-mes-blocos" }, ...doMes.map(c => el("button", {
        type: "button", class: "ct-bloco " + (c.dias_para_vencer <= 30 ? "erro" : c.dias_para_vencer <= 90 ? "aviso" : ""),
        title: t("{numero} · vence em {fim}", { numero: c.numero, fim: fmtData(c.fim) }), "aria-label": t("{numero}, vence em {fim}", { numero: c.numero, fim: fmtData(c.fim) }),
        onclick: () => detalhe(c.id, root) }))),
      el("span", { class: "ct-mes-nome" }, MESES[mes.getMonth()]));
  });
  const ano = meses[0].getFullYear() === meses[11].getFullYear() ? String(meses[0].getFullYear())
    : `${MESES[meses[0].getMonth()]}/${String(meses[0].getFullYear()).slice(2)} a ${MESES[meses[11].getMonth()]}/${String(meses[11].getFullYear()).slice(2)}`;
  return el("div", { class: "card ct-painel" },
    el("h2", { class: "ct-painel-titulo" }, t("Vencimentos · {ano}", { ano })),
    el("div", { class: "ct-meses" }, ...colunas),
    el("p", { class: "muted ct-painel-nota" }, t("Cada bloco é um contrato que termina no mês. Vermelho: em até 30 dias.")));
}

/** O que precisa de alguém: vencendo em 90 dias e vencidos com equipamento. */
function decidirAgora(contratos, root) {
  const itens = [...contratos.filter(vencidoSemRenovacao), ...contratos.filter(venceEm90)]
    .sort((a, b) => a.dias_para_vencer - b.dias_para_vencer);
  const caixa = el("div", { class: "card ct-painel" }, el("h2", { class: "ct-painel-titulo" }, t("Decidir agora")));
  if (!itens.length) {
    caixa.append(el("p", { class: "muted ct-painel-nota" }, t("Nenhum contrato vencendo nos próximos 90 dias.")));
    return caixa;
  }
  for (const c of itens) {
    const vencido = c.dias_para_vencer < 0;
    const tom = vencido || c.dias_para_vencer <= 30 ? "erro" : "aviso";
    const sub = vencido
      ? plural(c.total_ativos, "Vencido · {equipamentos} ainda vinculado", "Vencido · {equipamentos} ainda vinculados", { equipamentos: quantosEquipamentos(c) })
      : `${situacao(c)[0]} · ${quantosEquipamentos(c)}`;
    const acoes = state.podeEditar("contratos") ? el("div", { class: "ct-decidir-acoes" },
      el("button", { type: "button", class: "btn outline small", onclick: () => renovar(c, root) }, t("Renovar")),
      c.tipo === "locacao" && c.ativos_locados
        ? el("button", { type: "button", class: "btn outline small", onclick: () => detalhe(c.id, root) }, t("Exercer compra"))
        : null) : null;
    caixa.append(el("div", { class: "ct-decidir" },
      el("span", { class: "ct-decidir-icone " + tom, html: icon(vencido ? "reporte" : "calendario", 19) }),
      el("div", { class: "ct-decidir-texto" },
        el("button", { type: "button", class: "ct-decidir-nome", onclick: () => detalhe(c.id, root) },
          c.numero + (c.fornecedor_nome ? " · " + c.fornecedor_nome : "")),
        el("div", { class: "muted" }, sub),
        acoes)));
  }
  return caixa;
}

/** Renovar: novo fim e, se houve reajuste, nova mensalidade. */
function renovar(c, root) {
  const fimAtual = c.fim ? new Date(c.fim + "T12:00") : new Date();
  const duracao = c.fim ? new Date(c.fim + "T12:00").getFullYear() - new Date(c.inicio + "T12:00").getFullYear() : 1;
  // Sugestão: o mesmo prazo de novo, a partir do fim atual.
  const sugerido = new Date(fimAtual);
  sugerido.setFullYear(sugerido.getFullYear() + Math.max(1, duracao));
  const fim = el("input", { type: "date", value: sugerido.toISOString().slice(0, 10) });
  const valor = el("input", { inputmode: "decimal", placeholder: c.valor_mensal ? String(c.valor_mensal) : "",
    value: c.valor_mensal ? String(c.valor_mensal) : "" });
  dialog({
    title: t("Renovar {numero}", { numero: c.numero }),
    body: el("div", {},
      el("p", { class: "muted", style: "margin:0 0 12px;font-size:13px" },
        c.fim ? `${t("Hoje termina em {data}.", { data: fmtData(c.fim) })} ` : "",
        t("A renovação fica registrada na auditoria com o prazo e o valor anteriores.")),
      el("div", { class: "grade" },
        el("div", { class: "field" }, el("label", {}, t("Novo fim")), fim,
          el("span", { class: "dica" }, t("Em branco = prazo indeterminado."))),
        c.tipo === "locacao" ? el("div", { class: "field" }, el("label", {}, t("Valor mensal (R$)")), valor,
          el("span", { class: "dica" }, t("Mude só se houve reajuste."))) : null)),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Renovar"), variant: "filled", onClick: async (close) => {
        const corpo = { fim: fim.value || null };
        const novoValor = valor.value.trim().replace(",", ".");
        if (c.tipo === "locacao" && novoValor && Number(novoValor) !== Number(c.valor_mensal)) corpo.valor_mensal = novoValor;
        try {
          await api.post(`/contratos/${c.id}/renovar`, corpo);
          close();
          toast(t("Contrato renovado"));
          renderContratos(root);
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
}

// ---------------------------------------------------------------------------
async function detalhe(id, root) {
  let c;
  try {
    c = await api.get(`/contratos/${id}`);
  } catch (e) { return mostrarErro(e); }

  let ativos = [];
  try {
    const r = await api.get(`/ativos?contrato_id=${id}&size=100`);
    ativos = r.items || [];
  } catch { /* a lista de ativos é complemento */ }

  const corpo = el("div", {},
    el("div", { class: "row between wrap", style: "gap:10px" },
      el("div", {},
        el("b", { style: "font-size:16px" }, c.numero),
        el("div", { class: "muted", style: "font-size:12.5px" },
          [TIPO_ROTULO[c.tipo] || c.tipo, c.fornecedor_nome].filter(Boolean).join(" · "))),
      c.valor_mensal
        ? el("div", { style: "text-align:right" },
            el("b", {}, `R$ ${Number(c.valor_mensal).toLocaleString(LOCALE_NUMEROS, { minimumFractionDigits: 2 })}`),
            el("div", { class: "muted", style: "font-size:12px" }, t("por mês")))
        : null,
    ),

    el("div", { class: "grade", style: "margin-top:16px" },
      campo(t("Início"), fmtData(c.inicio)),
      campo(t("Fim"), c.fim ? fmtData(c.fim) : t("Prazo indeterminado")),
      campo(t("Equipamentos"), String(c.total_ativos)),
      campo(t("Rateio por equipamento"),
        c.valor_mensal_por_ativo
          ? `R$ ${Number(c.valor_mensal_por_ativo).toLocaleString(LOCALE_NUMEROS, { minimumFractionDigits: 2 })}`
          : "—"),
    ),

    c.observacoes
      ? el("div", { class: "recado info" }, c.observacoes)
      : null,

    el("p", { class: "dica", style: "margin:18px 0 8px" },
      t("Equipamentos vinculados ({n})", { n: ativos.length })),
    ativos.length
      ? el("div", {}, ...ativos.map((a) => linhaDeAtivo(a, c, root)))
      : el("p", { class: "muted" }, t("Nenhum equipamento vinculado ainda.")),

    el("div", { class: "row", style: "margin-top:14px" },
      el("button", { class: "btn tonal", type: "button",
        onclick: () => vincularAtivos(c, root, ativos), _fecha: true },
        t("Vincular equipamentos")),
    ),
  );

  dialog({
    title: t("Contrato"),
    wide: true,
    body: corpo,
    actions: [
      ...(state.podeEditar("contratos") && c.tipo !== "compra"
        ? [{ label: t("Renovar"), variant: "text", onClick: (close) => { close(); renovar(c, root); } }] : []),
      ...(state.podeEditar("contratos") ? [{ label: t("Editar"), variant: "text", onClick: () => formulario(c, root) }] : []),
      { label: t("Fechar"), variant: "filled" },
    ],
  });
}

function linhaDeAtivo(a, c, root) {
  const locado = a.forma_aquisicao === "locado";
  return el("div", { class: "row between wrap", style: "gap:8px;padding:8px 0;border-bottom:1px solid var(--md-sys-color-outline-variant)" },
    el("div", {},
      el("b", {}, a.patrimonio),
      el("div", { class: "muted", style: "font-size:12px" },
        [a.hostname, a.modelo, a.marca].filter(Boolean).join(" · ") || t("sem detalhes"))),
    locado
      ? el("button", {
          class: "btn tonal", type: "button",
          onclick: () => exercerCompra(c, a, root),
        }, t("Exercer compra"))
      : el("span", { class: "chip ok" }, t("Comprado")),
  );
}

function campo(rotulo, valor) {
  return el("div", {},
    el("div", { class: "dica" }, rotulo),
    el("div", {}, valor));
}

function fmtData(iso) {
  return new Date(iso + "T12:00").toLocaleDateString(LOCALE);
}

// ---------------------------------------------------------------------------
async function formulario(c, root) {
  let fornecedores = [];
  try { fornecedores = await api.get("/fornecedores"); } catch { /* o campo fica só com "sem fornecedor" */ }
  let avisos;
  try {
    const dados = await carregarAvisos("contrato", c?.id);
    if (c && !dados.configurado) dados.avisos.ativo = false;
    avisos = blocoAvisos("contrato", dados);
  } catch (e) { return mostrarErro(e, t("abrir o contrato")); }
  const v = (nome, valor = "") => el("input", { name: nome, value: valor });
  const campos = {
    numero: v("numero", c?.numero || ""),
    tipo: el("select", { name: "tipo" },
      ...TIPOS.map(([k, r]) => el("option", { value: k, selected: c?.tipo === k ? "selected" : null }, r))),
    inicio: el("input", { type: "date", name: "inicio", value: c?.inicio || "" }),
    fim: el("input", { type: "date", name: "fim", value: c?.fim || "" }),
    valor_mensal: el("input", { name: "valor_mensal", inputmode: "decimal",
      value: c?.valor_mensal ? String(c.valor_mensal) : "" }),
    fornecedor_id: el("select", { name: "fornecedor_id" }, el("option", { value: "" }, t("Sem fornecedor")),
      ...fornecedores.map(f => el("option", { value: f.id, selected: c?.fornecedor_id === f.id ? "selected" : null }, f.nome))),
    valor_total: el("input", { name: "valor_total", inputmode: "decimal",
      value: c?.valor_total ? String(c.valor_total) : "" }),
    dia_vencimento: el("input", { name: "dia_vencimento", type: "number", min: "1", max: "31",
      value: c?.dia_vencimento ? String(c.dia_vencimento) : "" }),
    observacoes: el("textarea", { name: "observacoes", rows: "3" }, c?.observacoes || ""),
  };

  // O campo de mensalidade some no comodato: não há cobrança, e deixá-lo à
  // vista convidaria a preencher um valor que o servidor vai recusar.
  const campoMensal = el("div", { class: "field" },
    el("label", {}, t("Valor mensal (R$)")), campos.valor_mensal,
    el("span", { class: "dica" }, t("O valor do CONTRATO, não de cada equipamento.")));
  const campoTotal = el("div", { class: "field" },
    el("label", {}, t("Valor pago (R$)")), campos.valor_total);
  const atualizarTipo = () => {
    const tipo = campos.tipo.value;
    campoMensal.classList.toggle("oculto", t === "comodato" || t === "compra");
    campoTotal.classList.toggle("oculto", t !== "compra");
    campos.valor_mensal.required = t === "locacao";
  };
  campos.tipo.addEventListener("change", atualizarTipo);
  atualizarTipo();

  dialog({
    title: c ? t("Editar contrato") : t("Novo contrato"),
    wide: true,
    body: el("div", { class: "grade" },
      el("div", { class: "field" }, el("label", {}, t("Número *")), campos.numero),
      el("div", { class: "field" }, el("label", {}, t("Tipo")), campos.tipo),
      el("div", { class: "field" }, el("label", {}, t("Fornecedor")), campos.fornecedor_id),
      el("div", { class: "field" }, el("label", {}, t("Início *")), campos.inicio),
      el("div", { class: "field" }, el("label", {}, t("Fim")),
        campos.fim,
        el("span", { class: "dica" }, t("Em branco = prazo indeterminado."))),
      campoMensal,
      campoTotal,
      el("div", { class: "field" }, el("label", {}, t("Dia do vencimento")), campos.dia_vencimento),
      el("div", { class: "field", style: "grid-column:1/-1" },
        el("label", {}, t("Observações")), campos.observacoes),
      avisos.elemento,
    ),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Salvar"), variant: "filled", onClick: async (close) => {
        const corpo = {
          numero: campos.numero.value.trim(),
          tipo: campos.tipo.value,
          inicio: campos.inicio.value,
          fim: campos.fim.value || null,
          fornecedor_id: campos.fornecedor_id.value ? Number(campos.fornecedor_id.value) : null,
          // O valor que não vale para o tipo vai vazio: o servidor recusaria
          // mensalidade em comodato, e o campo escondido pode ter sobrado.
          valor_mensal: campos.tipo.value === "locacao" ? campos.valor_mensal.value || null : null,
          valor_total: campos.tipo.value === "compra" ? campos.valor_total.value || null : null,
          dia_vencimento: campos.dia_vencimento.value || null,
          observacoes: campos.observacoes.value.trim() || null,
        };
        if (!corpo.numero || !corpo.inicio) {
          return mostrarErro(new Error(t("Número e início são obrigatórios.")));
        }
        corpo.avisos = await avisos.ler();
        if (!corpo.avisos) return;
        try {
          if (c) await api.put(`/contratos/${c.id}`, corpo);
          else await api.post("/contratos", corpo);
          close();
          toast(c ? t("Contrato atualizado") : t("Contrato criado"));
          renderContratos(root);
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
}

// ---------------------------------------------------------------------------
/**
 * Vincular equipamentos ao contrato.
 *
 * Busca no servidor e deixa marcar vários: um contrato de locação costuma
 * chegar com dezenas de equipamentos de uma vez, e vincular um a um seria
 * inviável.
 */
async function vincularAtivos(c, root, jaVinculados) {
  const escolhidos = new Set();
  const lista = el("div", { class: "vinculo-lista" },
    el("p", { class: "muted" }, t("Digite para buscar equipamentos.")));
  const campo = el("input", {
    placeholder: t("Patrimônio, hostname, série, modelo…"),
    autocomplete: "off",
  });
  const contagem = el("span", { class: "muted", style: "font-size:12.5px" }, t("Nenhum selecionado"));
  const marcarLocado = el("input", { type: "checkbox", checked: "checked" });

  let timer = null;
  let geracao = 0;

  async function buscar() {
    const termo = campo.value.trim();
    if (termo.length < 2) {
      lista.innerHTML = "";
      lista.append(el("p", { class: "muted" }, t("Digite ao menos 2 letras.")));
      return;
    }
    const meu = ++geracao;
    try {
      const r = await api.get(`/ativos?search=${encodeURIComponent(termo)}&size=20`);
      if (meu !== geracao) return;
      pintar(r.items || []);
    } catch { /* busca auxiliar */ }
  }

  function pintar(itens) {
    lista.innerHTML = "";
    if (!itens.length) {
      lista.append(el("p", { class: "muted" }, t("Nada encontrado.")));
      return;
    }
    for (const a of itens) {
      // Quem já está no contrato aparece marcado e travado: vincular de novo
      // não muda nada, e desmarcar aqui daria a impressão de desvincular —
      // que é outra operação, com outra consequência no rateio.
      const jaEsta = jaVinculados.some((x) => x.id === a.id);
      const cx = el("input", {
        type: "checkbox",
        checked: jaEsta || escolhidos.has(a.id) ? "checked" : null,
        disabled: jaEsta ? "disabled" : null,
      });
      if (!jaEsta) {
        cx.addEventListener("change", () => {
          if (cx.checked) escolhidos.add(a.id);
          else escolhidos.delete(a.id);
          contagem.textContent = escolhidos.size
            ? plural(escolhidos.size, "{n} selecionado", "{n} selecionados")
            : t("Nenhum selecionado");
        });
      }
      lista.append(el("label", { class: "vinculo-item" }, cx,
        el("span", {},
          el("b", {}, a.patrimonio),
          el("span", { class: "muted", style: "font-size:12px;display:block" },
            [a.hostname, a.modelo, a.marca].filter(Boolean).join(" · ")
            || t("sem detalhes")))));
    }
  }

  campo.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(buscar, 220);
  });

  dialog({
    title: t("Vincular equipamentos"),
    wide: true,
    body: el("div", {},
      el("p", { class: "muted", style: "margin:0 0 10px;font-size:13px" },
        t("Equipamentos entram no contrato {numero} e passam a ser rateados entre os demais.", { numero: c.numero })),
      el("div", { class: "field" }, campo),
      lista,
      el("div", { class: "row between wrap", style: "gap:10px;margin-top:14px" },
        contagem,
        el("label", { class: "opcao", style: "margin:0" }, marcarLocado,
          el("span", { class: "opcao-texto" },
            el("span", { class: "opcao-titulo" }, t("Marcar como locado")),
            el("span", { class: "opcao-dica" },
              t("Desmarque para contrato de compra em lote."))))),
    ),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Vincular"), variant: "filled", onClick: async (close) => {
        if (!escolhidos.size) {
          return mostrarErro(new Error(t("Selecione ao menos um equipamento.")));
        }
        try {
          await api.post(`/contratos/${c.id}/ativos`, {
            ativo_ids: [...escolhidos],
            marcar_como_locado: marcarLocado.checked,
          });
          close();
          toast(plural(escolhidos.size, "{n} equipamento vinculado", "{n} equipamentos vinculados"));
          renderContratos(root);
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
  setTimeout(() => campo.focus(), 100);
}

// ---------------------------------------------------------------------------
/**
 * Exercer a opção de compra.
 *
 * A confirmação explica o que muda — é uma mudança de natureza patrimonial, e
 * quem clica precisa saber que o equipamento sai do rateio e passa a
 * depreciar.
 */
async function exercerCompra(c, a, root) {
  const valor = el("input", {
    inputmode: "decimal",
    value: a.valor_residual ? String(a.valor_residual) : "",
  });
  const data = el("input", { type: "date", value: new Date().toISOString().slice(0, 10) });

  dialog({
    title: t("Exercer a compra"),
    body: el("div", {},
      el("div", { class: "recado info" },
        el("b", {}, t("Comprar {patrimonio}.", { patrimonio: a.patrimonio })), " ",
        t("O equipamento sai da locação e passa a ser patrimônio da empresa.")),
      el("p", { class: "muted", style: "font-size:13px;margin:12px 0" },
        t("A depreciação começa na data da compra — não retroage ao início da locação. E o rateio dos equipamentos que ficam no contrato sobe, porque a mensalidade não muda.")),
      el("div", { class: "grade" },
        el("div", { class: "field" }, el("label", {}, t("Valor pago (R$) *")), valor),
        el("div", { class: "field" }, el("label", {}, t("Data da compra")), data),
      ),
    ),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Confirmar compra"), variant: "filled", onClick: async (close) => {
        try {
          await api.post(`/contratos/${c.id}/ativos/${a.id}/exercer-compra`, {
            valor: valor.value, data: data.value || null,
          });
          close();
          toast(t("Compra registrada"));
          renderContratos(root);
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
}
