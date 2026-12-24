/**
 * Painel financeiro — valor do parque, custo mensal, previsão, centro de
 * custo, maior custo total de propriedade e garantias.
 *
 * Tudo aqui é **derivado**: o valor vem do cadastro do ativo, a manutenção das
 * ordens de serviço, a locação dos contratos e o software das assinaturas.
 * Nada é digitado duas vezes.
 *
 * O painel abre a tela; os detalhes (resumo por natureza, centro de custo,
 * garantias, TCO e custo por página) continuam a um clique, nas mesmas
 * listas de antes.
 *
 * @module views/financeiro
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, fmtMoney, skeleton, mostrarErro } from "../ui.js";
import { menuDeAcoes } from "./ativos.js";
import { LOCALE_NUMEROS } from "../idioma.js";

const DETALHES = [
  ["resumo", "Resumo do parque"],
  ["rateio", "Centro de custo"],
  ["garantias", "Garantias"],
  ["tco", "Custo total de propriedade"],
  ["pagina", "Custo por página"],
];
const MESES_LONGOS = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"];

let aba = "painel";
let periodo = 12;
const formatoQuantidade = new Intl.NumberFormat(LOCALE_NUMEROS, { maximumFractionDigits: 0 });

export async function renderFinanceiro(root) {
  ctx.setTitle("Financeiro");
  ctx.setFab(null);
  root.innerHTML = "";

  const caixa = el("div", {}, skeleton(4));
  if (aba !== "painel") {
    const [, rotulo] = DETALHES.find(([chave]) => chave === aba) || [];
    root.append(
      el("button", { type: "button", class: "btn text small fin-voltar", onclick: () => { aba = "painel"; renderFinanceiro(root); },
        html: icon("chevL", 16) + " Painel financeiro" }),
      el("h1", { class: "page-title" }, rotulo || "Financeiro"),
      el("div", { class: "fin-detalhes", role: "navigation", "aria-label": "Detalhes do financeiro" },
        ...DETALHES.map(([chave, nome]) => el("button", {
          type: "button", class: "fin-detalhe" + (chave === aba ? " atual" : ""), "aria-current": chave === aba ? "page" : null,
          onclick: () => { aba = chave; renderFinanceiro(root); } }, nome))),
      caixa);
    try {
      if (aba === "resumo") await telaResumo(caixa);
      else if (aba === "garantias") await telaGarantias(caixa);
      else if (aba === "rateio") await telaRateio(caixa);
      else if (aba === "tco") await telaTco(caixa);
      else await telaPagina(caixa);
    } catch (e) {
      caixa.replaceChildren(el("p", { class: "text-error" }, e.message));
    }
    return;
  }

  const subtitulo = el("p", { class: "page-sub" }, "Valor do parque, custo mensal e garantias");
  const seletor = el("select", { class: "fin-periodo", "aria-label": "Período da previsão" },
    ...[6, 12, 24].map(m => el("option", { value: m, selected: m === periodo ? "selected" : null }, `Próximos ${m} meses`)));
  seletor.addEventListener("change", () => { periodo = Number(seletor.value); renderFinanceiro(root); });
  let dados = null;
  const exportar = el("button", { class: "btn outline", type: "button", "aria-haspopup": "menu",
    html: icon("download", 18) + " Exportar",
    onclick: ev => menuDeAcoes(ev.currentTarget, [
      ["Previsão mensal", "grade", () => dados && baixarPrevisao(dados)],
      ["Custo por contrato", "contract", baixarContratos],
    ]) });
  root.append(
    el("div", { class: "ativos-topo row between wrap" },
      el("div", {}, el("h1", { class: "page-title" }, "Financeiro"), subtitulo),
      el("div", { class: "row wrap ativos-topo-acoes" },
        el("label", { class: "fin-periodo-caixa" }, el("span", { html: icon("calendario", 17) }), seletor), exportar)),
    caixa);

  let plantas = [];
  try {
    [dados, plantas] = await Promise.all([
      api.get("/financeiro/painel", { meses: periodo, dominio: state.dominio }),
      api.get("/plantas/opcoes").catch(() => []),
    ]);
  } catch (e) {
    caixa.replaceChildren(el("p", { class: "text-error" }, e.message));
    return;
  }
  if (!caixa.isConnected) return;
  const planta = state.plantaAtiva == null ? "todas as plantas"
    : (plantas.find(p => p.id === state.plantaAtiva)?.sigla || "planta selecionada");
  const inventario = state.dominioNaFrase;
  subtitulo.textContent = `Valor do parque, custo mensal e garantias · ${inventario} · ${planta}`;

  const abrir = chave => { aba = chave; renderFinanceiro(root); };
  caixa.replaceChildren(
    indicadores(dados),
    el("div", { class: "fin-grade" }, grafico(dados), centrosDeCusto(dados, abrir)),
    el("div", { class: "fin-grade" }, maioresTco(dados, abrir), garantias(dados, abrir)),
    el("div", { class: "fin-rodape" }, el("span", { class: "muted" }, "Mais detalhes:"),
      ...DETALHES.map(([chave, nome]) => el("button", { type: "button", class: "btn text small", onclick: () => abrir(chave) }, nome))),
  );
}

// ---------------------------------------------------------------------------
// Painel
// ---------------------------------------------------------------------------
function reais(valor) {
  return Number(valor || 0).toLocaleString(LOCALE_NUMEROS, { style: "currency", currency: "BRL", maximumFractionDigits: 0 });
}

function porcento(parte, total) {
  return total ? Math.round((parte / total) * 100) : 0;
}

function nomeDoMes(iso) {
  return MESES_LONGOS[Number(iso.slice(5, 7)) - 1];
}

function kpi(rotulo, valor, sub, tom = "") {
  return el("div", { class: "card mon-kpi " + tom },
    el("div", { class: "mon-kpi-rotulo" }, rotulo),
    el("div", { class: "mon-kpi-valor" }, valor),
    el("div", { class: "mon-kpi-sub" }, ...[sub].flat().filter(v => v !== null && v !== "")));
}

function indicadores(d) {
  const parque = d.valor_parque;
  const custo = d.custo_mensal;
  const partes = [["Locação", custo.locacao], ["software", custo.software], ["manutenção", custo.manutencao]]
    .filter(([, v]) => v > 0).map(([nome, v]) => `${nome} ${porcento(v, custo.total)}%`);
  const variacao = d.custo_por_ativo.variacao_6_meses;
  const queda = d.queda;
  return el("div", { class: "mon-kpis" },
    kpi("Valor do parque hoje", reais(parque.atual),
      parque.aquisicao ? `Comprado ${reais(parque.aquisicao)} · depreciado ${Math.round(parque.percentual_depreciado)}%`
        : "Nenhum equipamento comprado"),
    kpi("Custo mensal", reais(custo.total), partes.length ? partes.join(" · ").replace(/^./, c => c.toUpperCase()) : "Sem locação, assinatura ou manutenção"),
    kpi("Custo por ativo / mês", d.custo_por_ativo.valor != null ? reais(d.custo_por_ativo.valor) : "—",
      variacao == null ? `${formatoQuantidade.format(d.custo_por_ativo.ativos)} ativos no parque`
        : [el("span", { class: variacao <= 0 ? "mon-queda" : "ativos-aviso" },
          (variacao > 0 ? "+" : variacao < 0 ? "−" : "") + Math.abs(variacao).toLocaleString(LOCALE_NUMEROS) + "%"),
          " nos últimos 6 meses"]),
    kpi(`Próximos ${d.periodo.meses} meses`, reais(d.periodo.total),
      queda ? [el("b", { class: "ativos-aviso" }, `−${reais(queda.valor)}/mês`), ` a partir de ${nomeDoMes(queda.mes)}`]
        : "Custo estável no período", queda ? "aviso" : ""),
  );
}

function grafico(d) {
  const maior = Math.max(...d.previsao.map(p => p.total), 1);
  const anos = [...new Set(d.previsao.map(p => p.mes.slice(0, 4)))];
  const series = [["locacao", "Locação"], ["software", "Software"], ["manutencao", "Manutenção"]];
  const queda = d.queda;
  const explicacao = queda
    ? (queda.contratos.length
      ? `A queda em ${nomeDoMes(queda.mes)} é o fim ${queda.contratos.length === 1 ? "do contrato" : "dos contratos"} `
        + queda.contratos.map(c => c.numero + (c.fornecedor ? ` (${c.fornecedor})` : "")).join(", ") + ", se não for renovado."
      : `O custo cai ${reais(queda.valor)}/mês em ${nomeDoMes(queda.mes)}, com o fim de assinaturas de software.`)
    : "A manutenção prevista é a média dos últimos 12 meses.";
  return el("div", { class: "card fin-painel" },
    el("div", { class: "fin-painel-topo" },
      el("h2", { class: "ct-painel-titulo" }, "Custo mensal previsto · " + [anos[0], anos.at(-1)].filter((a, i, l) => l.indexOf(a) === i).join("–")),
      el("div", { class: "fin-legenda" }, ...series.map(([chave, nome]) =>
        el("span", {}, el("i", { class: "fin-cor " + chave }), nome)))),
    el("div", { class: "fin-barras", role: "img",
      "aria-label": "Custo mensal previsto: " + d.previsao.map(p => `${p.rotulo} ${reais(p.total)}`).join(", ") },
      ...d.previsao.map(p => el("div", { class: "fin-coluna", title: `${nomeDoMes(p.mes)}: ${reais(p.total)}\n`
        + series.map(([chave, nome]) => `${nome}: ${reais(p[chave])}`).join("\n") },
        el("div", { class: "fin-pilha", style: `height:${(p.total / maior) * 100}%` },
          ...series.filter(([chave]) => p[chave] > 0).map(([chave]) =>
            el("span", { class: "fin-cor " + chave, style: `flex:${p[chave]}` }))),
        el("span", { class: "fin-mes" }, p.rotulo)))),
    el("p", { class: "fin-nota" }, el("span", { html: icon("info", 15) }), explicacao));
}

function centrosDeCusto(d, abrir) {
  const itens = d.centros_de_custo.slice(0, 6);
  const maior = Math.max(...itens.map(i => i.mensal), 1);
  return el("div", { class: "card fin-painel" },
    el("div", { class: "fin-painel-topo" },
      el("h2", { class: "ct-painel-titulo" }, "Custo por centro de custo"),
      el("button", { type: "button", class: "fin-link", onclick: () => abrir("rateio") }, "Detalhar")),
    itens.length
      ? el("div", { class: "fin-centros" }, ...itens.map(i => el("div", { class: "fin-centro" },
        el("span", { class: "fin-centro-nome" }, i.departamento),
        el("div", { class: "fin-centro-barra" }, el("span", { style: `width:${(i.mensal / maior) * 100}%` })),
        el("b", {}, reais(i.mensal)))))
      : el("p", { class: "muted ct-painel-nota" }, "Sem locação ou manutenção por departamento."),
    el("p", { class: "muted fin-centro-nota" }, "Por mês: locação rateada e média de manutenção."));
}

function maioresTco(d, abrir) {
  return el("div", { class: "card fin-painel" },
    el("div", { class: "fin-painel-topo" },
      el("h2", { class: "ct-painel-titulo" }, "Maior custo total de propriedade"),
      el("button", { type: "button", class: "fin-link", onclick: () => abrir("tco") }, "Ver todos")),
    d.tco.length
      ? el("table", { class: "data fin-tabela" },
        el("thead", {}, el("tr", {}, ...["Ativo", "Aquisição", "Manutenção", "TCO", "Sugestão"].map(t => el("th", {}, t)))),
        el("tbody", {}, ...d.tco.slice(0, 4).map(t => {
          const trocar = t.sugestao === "avaliar_troca";
          return el("tr", {},
            el("td", {}, el("b", {}, t.patrimonio || `Ativo #${t.ativo_id}`),
              el("div", { class: "muted mon-tabela-sub" }, t.equipamento || "—")),
            el("td", { class: "num" }, t.forma_aquisicao === "locado" && !t.aquisicao ? "Locado" : reais(t.aquisicao)),
            el("td", { class: "num" + (trocar ? " ativos-aviso" : "") }, reais(t.manutencao)),
            el("td", { class: "num" }, el("b", {}, reais(t.total))),
            el("td", {}, el("span", { class: "badge fin-sugestao " + (trocar ? "trocar" : "manter"), title: t.motivo || "" },
              el("span", { class: "dot" }), trocar ? "Avaliar troca" : "Manter")));
        })))
      : el("p", { class: "muted ct-painel-nota" }, "Sem valores de compra ou manutenção cadastrados."));
}

function garantias(d, abrir) {
  const g = d.garantias;
  const total = g.vigentes + g.vencem_90 + g.vencidas;
  const faixas = [["vigentes", "Vigentes", g.vigentes], ["vencem", "Vencem em 90 dias", g.vencem_90], ["vencidas", "Vencidas", g.vencidas]];
  const lote = g.lote;
  return el("div", { class: "card fin-painel" },
    el("div", { class: "fin-painel-topo" },
      el("h2", { class: "ct-painel-titulo" }, "Garantias"),
      el("button", { type: "button", class: "fin-link", onclick: () => abrir("garantias") }, "Ver lista")),
    total
      ? el("div", {},
        el("div", { class: "fin-garantia-barra", role: "img", "aria-label": faixas.map(([, n, v]) => `${n} ${v}`).join(", ") },
          ...faixas.filter(([, , v]) => v > 0).map(([chave, , v]) => el("span", { class: chave, style: `flex:${v}` }))),
        el("div", { class: "fin-legenda fin-garantia-legenda" }, ...faixas.map(([chave, nome, v]) =>
          el("span", {}, el("i", { class: "fin-cor " + chave }), `${nome} ${v}`))))
      : el("p", { class: "muted ct-painel-nota" }, "Nenhum equipamento com data de garantia."),
    lote ? el("div", { class: "ct-decidir fin-lote" },
      el("span", { class: "ct-decidir-icone aviso", html: icon("shield", 19) }),
      el("div", { class: "ct-decidir-texto" },
        el("b", {}, `Renovar ${lote.quantidade} ${lote.equipamento} juntos`),
        el("div", { class: "muted" }, `Todos vencem em ${nomeDoMes(lote.mes)} · negociar em lote`))) : null);
}

// ---------------------------------------------------------------------------
// Exportação
// ---------------------------------------------------------------------------
function baixar(url, nome) {
  const a = document.createElement("a");
  a.href = url;
  a.download = nome;
  a.click();
  // Sem revogar, a URL temporária fica viva até a página recarregar.
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

function baixarPrevisao(d) {
  const linhas = [["Mês", "Locação", "Software", "Manutenção", "Total"],
    ...d.previsao.map(p => [p.mes, p.locacao, p.software, p.manutencao, p.total])];
  // Ponto e vírgula e vírgula decimal: é o que o Excel em português abre certo.
  const csv = linhas.map(l => l.map(v => typeof v === "number" ? v.toFixed(2).replace(".", ",") : v).join(";")).join("\r\n");
  baixar(URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8" })), "nexus-previsao-custos.csv");
}

async function baixarContratos() {
  try { baixar(await api.blob("/financeiro/contratos.csv"), "nexus-contratos.csv"); }
  catch (e) { mostrarErro(e); }
}

async function telaTco(caixa) {
  const r = await api.get("/financeiro/tco", { dominio: state.dominio, size: 200 });
  const itens = r.items || [];
  caixa.innerHTML = "";
  if (!itens.length) {
    caixa.append(el("p", { class: "muted" }, "Nenhum ativo com valor ou manutenção cadastrados."));
    return;
  }
  caixa.append(
    el("p", { class: "muted", style: "margin:0 0 14px" },
      "Compra + manutenção + consumíveis, do mais caro para o mais barato."
      + (r.total > itens.length ? ` Mostrando os ${itens.length} primeiros de ${r.total}.` : "")),
    el("div", { class: "card ativos-tabela-caixa mon-tabela-caixa" },
      el("table", { class: "data fin-tabela" },
        el("thead", {}, el("tr", {}, ...["Ativo", "Departamento", "Aquisição", "Manutenção", "Consumíveis", "TCO", "Por mês"]
          .map(t => el("th", {}, t)))),
        el("tbody", {}, ...itens.map(t => el("tr", {},
          el("td", {}, el("b", {}, t.patrimonio || `Ativo #${t.ativo_id}`),
            el("div", { class: "muted mon-tabela-sub" }, [t.marca, t.modelo].filter(Boolean).join(" ") || "—")),
          el("td", {}, t.departamento || "—"),
          el("td", { class: "num" }, dinheiro(t.valor_aquisicao)),
          el("td", { class: "num" }, dinheiro(t.custo_manutencao)),
          el("td", { class: "num" }, dinheiro(t.custo_consumiveis)),
          el("td", { class: "num" }, el("b", {}, dinheiro(t.total))),
          el("td", { class: "num" }, t.custo_por_mes != null ? dinheiro(t.custo_por_mes) : "—")))))),
  );
}

function numero(texto, rotulo, tom = "") {
  return el("div", { class: `numero ${tom}` },
    el("span", { class: "numero-valor" }, texto),
    el("span", { class: "numero-rotulo" }, rotulo));
}

function quantidade(valor, rotulo, tom) {
  return numero(formatoQuantidade.format(valor ?? 0), rotulo, tom);
}

function dinheiro(v) {
  return fmtMoney(v ?? 0) || "R$ 0,00";
}

// ---------------------------------------------------------------------------
async function telaResumo(caixa) {
  const r = await api.get("/financeiro/resumo");
  const g = r.garantias || {};
  caixa.innerHTML = "";

  const comp = r.comprado || {};
  const loc = r.locado || {};
  // As assinaturas de software — a terceira natureza. Vem do backend em
  // `resumo.software`; o `|| {}` evita quebra se a API for anterior a este
  // bloco e não devolver a chave.
  const sw = r.software || {};

  caixa.append(...[
    el("p", { class: "muted", style: "font-size:12.5px;margin:0 0 12px" },
      "Comprado e locado têm naturezas diferentes: um é patrimônio que perde "
      + "valor, o outro é serviço pago todo mês. Por isso os números vêm "
      + "separados — somá-los daria um valor que não corresponde a nada."),

    // --- Comprado: patrimônio -------------------------------------------
    el("h3", { style: "margin:6px 0 10px" }, "Comprado (patrimônio)"),
    (comp.ativos ?? 0) === 0
      ? el("p", { class: "muted" },
          "Nenhum equipamento comprado. Todo o parque é locado — não há "
          + "patrimônio a depreciar.")
      : el("div", { class: "resumo-numeros" },
          quantidade(comp.ativos, "Ativos"),
          numero(dinheiro(comp.valor_aquisicao), "Valor de compra"),
          numero(dinheiro(comp.valor_atual), "Valor hoje", "ok"),
          numero(dinheiro(comp.valor_depreciado), "Já depreciado", "aviso"),
          numero(`${comp.percentual_depreciado ?? 0}%`, "Depreciado"),
          numero(dinheiro(comp.custo_manutencao), "Manutenção"),
          numero(dinheiro(comp.tco), "TCO"),
        ),

    // --- Locado: serviço -------------------------------------------------
    // O bloco só aparece se houver locação: um painel cheio de zeros sugere
    // problema onde não há.
    (loc.ativos ?? 0) > 0
      ? el("div", {},
          el("h3", { style: "margin:26px 0 10px" }, "Locado (serviço)"),
          el("div", { class: "resumo-numeros" },
            quantidade(loc.ativos, "Ativos"),
            numero(dinheiro(loc.custo_mensal), "Custo mensal"),
            numero(dinheiro(loc.custo_12_meses), "Próximos 12 meses", "aviso"),
            numero(dinheiro(loc.custo_acumulado), "Pago até hoje"),
            numero(dinheiro(loc.custo_manutencao), "Manutenção"),
            numero(dinheiro(loc.tco), "TCO"),
            Number(loc.residual_total) > 0
              ? numero(dinheiro(loc.residual_total), "Opção de compra")
              : null,
          ),
          el("p", { class: "muted", style: "font-size:12.5px;margin-top:10px" },
            "Equipamento locado não deprecia: ele não é patrimônio da empresa. "
            + "O custo é o que já foi pago de mensalidade."),
        )
      : null,

    // --- Software: assinatura --------------------------------------------
    // A TERCEIRA natureza. Fica fora do parque porque não há equipamento
    // nenhum associado — é serviço pago todo mês. Somar ao patrimônio daria
    // um "valor do parque" que não corresponde a nada.
    (sw.titulos ?? 0) > 0
      ? el("div", {},
          el("h3", { style: "margin:26px 0 10px" }, "Software (assinatura)"),
          el("div", { class: "resumo-numeros" },
            quantidade(sw.titulos, "Títulos"),
            quantidade(sw.seats, "Seats"),
            numero(dinheiro(sw.custo_mensal), "Custo mensal"),
            numero(dinheiro(sw.custo_anual), "Próximos 12 meses", "aviso"),
            (sw.vencendo || []).length > 0
              ? quantidade(sw.vencendo.length, "A vencer (60 dias)", "erro")
              : null,
          ),
          // A frase vem do BACKEND, não daqui: assim quem consumir a API por
          // outro caminho recebe o mesmo aviso.
          el("p", { class: "muted", style: "font-size:12.5px;margin-top:10px" },
            sw.observacao || ""),
          (sw.vencendo || []).length
            ? el("div", { class: "table-wrap", style: "margin-top:12px" },
                el("table", { class: "tabela-numeros" },
                  el("thead", {}, el("tr", {},
                    el("th", {}, "Assinatura"),
                    el("th", { class: "num" }, "Mensal"),
                    el("th", {}, "Vence"))),
                  el("tbody", {}, ...sw.vencendo.map((v) => el("tr", {},
                    el("td", { class: "col-nome" }, v.nome),
                    el("td", { class: "num" }, dinheiro(v.valor_mensal)),
                    // Vencida aparece como vencida: `dias` negativo é o caso
                    // mais grave e não pode ser lido como "faltam -10".
                    el("td", {}, el("span", { class: `chip ${v.urgente ? "erro" : "aviso"}` },
                      v.dias < 0
                        ? `vencida há ${Math.abs(v.dias)} dias`
                        : `${v.dias} dias`)),
                  )))))
            : null)
      : null,

    // --- Garantias (só fazem sentido no comprado) ------------------------
    el("h3", { style: "margin:26px 0 10px" }, "Garantias por situação"),
    el("div", { class: "resumo-numeros" },
      quantidade(g.vigente, "Vigentes", "ok"),
      quantidade(g.atencao, "Atenção (90 dias)"),
      quantidade(g.vencendo, "Vencendo (30 dias)", (g.vencendo ?? 0) > 0 ? "erro" : ""),
      quantidade(g.vencida, "Vencidas"),
      quantidade(g.nao_informada, "Sem data"),
    ),
    el("p", { class: "muted", style: "font-size:12.5px;margin-top:10px" },
      "A depreciação é linear: 20% ao ano para TI, 10% para impressoras. "
      + "Só se aplica ao que é comprado."),
  ].filter(Boolean));
}

async function telaGarantias(caixa) {
  const r = await api.get("/financeiro/garantias", { dias: 120 });
  caixa.innerHTML = "";

  const itens = r.itens || [];
  if (!itens.length) {
    caixa.append(el("p", { class: "muted" },
      "Nenhuma garantia vencendo nos próximos 120 dias. 👍"));
    return;
  }

  caixa.append(
    el("p", { class: "muted", style: "margin:0 0 14px" },
      `${itens.length} equipamento(s) com garantia vencendo — vale reparar antes de perdê-la.`),
    el("div", { class: "cartoes" },
      ...itens.map((g) => el("div", { class: "cartao-contagem" },
        el("div", { class: "row between wrap", style: "gap:10px" },
          el("b", {}, g.patrimonio || "(sem patrimônio)"),
          el("span", { class: `chip ${g.situacao === "vencendo" ? "aviso" : "info"}` },
            `${g.dias_restantes} dia(s)`),
        ),
        el("div", { class: "muted", style: "font-size:12.5px;margin-top:4px" },
          [g.marca, g.modelo].filter(Boolean).join(" "),
          g.departamento ? ` · ${g.departamento}` : "",
          g.valor ? ` · ${dinheiro(g.valor)}` : ""),
      ))),
  );
}

async function telaRateio(caixa) {
  const r = await api.get("/financeiro/rateio");
  const itens = r.itens || [];
  caixa.innerHTML = "";

  if (!itens.length) {
    caixa.append(el("p", { class: "muted" }, "Nenhum ativo cadastrado ainda."));
    return;
  }

  const maior = Math.max(...itens.map((x) => x.total || 0), 1);
  caixa.append(el("div", { class: "cartoes" },
    ...itens.map((d) => el("div", { class: "cartao-contagem" },
      el("div", { class: "row between wrap", style: "gap:10px" },
        el("b", { style: "font-size:15px" }, d.departamento),
        el("span", { class: "chip" }, `${d.ativos} ativo(s)`)),
      el("div", { class: "progresso" },
        el("div", { class: "progresso-barra",
          style: `width:${Math.round(((d.total || 0) / maior) * 100)}%` })),
      el("div", { class: "muted", style: "font-size:12.5px;margin-top:8px" },
        `Compra ${dinheiro(d.valor_aquisicao)} · hoje ${dinheiro(d.valor_atual)} `
        + `· manutenção ${dinheiro(d.custo_manutencao)}`),
      el("div", { style: "font-weight:600;margin-top:4px" }, `Total ${dinheiro(d.total)}`),
    ))),
  );
}

async function telaPagina(caixa) {
  const r = await api.get("/financeiro/custo-por-pagina");
  caixa.innerHTML = "";

  const itens = r.items || [];
  if (!itens.length) {
    caixa.append(el("p", { class: "muted" },
      r.sem_dados
        ? `${r.sem_dados} impressora(s) sem contador ou consumível registrado — `
          + "sem esses dados o custo por página não é confiável."
        : "Nenhuma impressora cadastrada ainda."));
    return;
  }

  caixa.append(
    el("p", { class: "muted", style: "margin:0 0 14px" },
      "Da mais cara para a mais barata, por página impressa. "
      + "O custo do consumível é o REAL — gasto dividido pelas páginas do período."),
    el("div", { class: "cartoes" },
      ...itens.map((p, i) => el("div", { class: "cartao-contagem" },
        el("div", { class: "row between wrap", style: "gap:10px" },
          el("b", {}, `${i + 1}. ${p.patrimonio || "(sem patrimônio)"}`),
          el("span", { class: "chip aviso" }, `${dinheiro(p.custo_por_pagina_total)}/pág.`)),
        el("div", { class: "muted", style: "font-size:12.5px;margin-top:6px" },
          [p.marca, p.modelo].filter(Boolean).join(" "),
          p.paginas_impressas ? ` · ${Number(p.paginas_impressas).toLocaleString(LOCALE_NUMEROS)} páginas` : ""),
        el("div", { class: "muted", style: "font-size:12px;margin-top:6px" },
          `consumível ${p.custo_por_pagina_consumivel_real != null ? dinheiro(p.custo_por_pagina_consumivel_real) : "—"}`
          + ` · manutenção ${p.custo_por_pagina_manutencao != null ? dinheiro(p.custo_por_pagina_manutencao) : "—"}`
          + ` · depreciação ${p.custo_por_pagina_depreciacao != null ? dinheiro(p.custo_por_pagina_depreciacao) : "—"}`),
        p.custo_total_estimado
          ? el("div", { style: "margin-top:6px;font-weight:600" },
              `Gasto estimado no período: ${dinheiro(p.custo_total_estimado)}`)
          : null,
      ))),
    r.sem_dados
      ? el("p", { class: "muted", style: "margin-top:14px;font-size:12.5px" },
          `${r.sem_dados} impressora(s) ficaram de fora por falta de contador ou consumível.`)
      : null,
  );
}
