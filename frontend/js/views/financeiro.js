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
import { filtroInventario } from "../filtro_inventario.js";
import { el, icon, fmtMoney, skeleton, mostrarErro } from "../ui.js";
import { menuDeAcoes } from "./ativos.js";
import { LOCALE_NUMEROS, plural, t, tServidor } from "../idioma.js";

const DETALHES = [
  ["resumo", t("Resumo do parque")],
  ["rateio", t("Centro de custo")],
  ["garantias", t("Garantias")],
  ["tco", t("Custo total de propriedade")],
  ["pagina", t("Custo por página")],
];
const MESES_LONGOS = [t("janeiro"), t("fevereiro"), t("março"), t("abril"), t("maio"), t("junho"), t("julho"), t("agosto"), t("setembro"), t("outubro"), t("novembro"), t("dezembro")];

let aba = "painel";
let periodo = 12;
const formatoQuantidade = new Intl.NumberFormat(LOCALE_NUMEROS, { maximumFractionDigits: 0 });

export async function renderFinanceiro(root) {
  ctx.setTitle(t("Financeiro"));
  ctx.setFab(null);
  root.innerHTML = "";

  const caixa = el("div", {}, skeleton(4));
  if (aba !== "painel") {
    const [, rotulo] = DETALHES.find(([chave]) => chave === aba) || [];
    root.append(
      el("button", { type: "button", class: "btn text small fin-voltar", onclick: () => { aba = "painel"; renderFinanceiro(root); },
        html: icon("chevL", 16) + " " + t("Painel financeiro") }),
      el("h1", { class: "page-title" }, rotulo || t("Financeiro")),
      el("div", { class: "fin-detalhes", role: "navigation", "aria-label": t("Detalhes do financeiro") },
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

  const subtitulo = el("p", { class: "page-sub" }, t("Valor do parque, custo mensal e garantias"));
  const seletor = el("select", { class: "fin-periodo", "aria-label": t("Período da previsão") },
    ...[6, 12, 24].map(m => el("option", { value: m, selected: m === periodo ? "selected" : null }, t("Próximos {m} meses", { m }))));
  seletor.addEventListener("change", () => { periodo = Number(seletor.value); renderFinanceiro(root); });
  let dados = null;
  const exportar = el("button", { class: "btn outline", type: "button", "aria-haspopup": "menu",
    html: icon("download", 18) + " " + t("Exportar"),
    onclick: ev => menuDeAcoes(ev.currentTarget, [
      [t("Previsão mensal"), "grade", () => dados && baixarPrevisao(dados)],
      [t("Custo por contrato"), "contract", baixarContratos],
    ]) });
  root.append(
    el("div", { class: "ativos-topo row between wrap" },
      el("div", {}, el("h1", { class: "page-title" }, t("Financeiro")), subtitulo),
      el("div", { class: "row wrap ativos-topo-acoes" },
        el("label", { class: "fin-periodo-caixa" }, el("span", { html: icon("calendario", 17) }), seletor), exportar)),
    filtroInventario() || "",
    caixa);

  let plantas = [];
  try {
    [dados, plantas] = await Promise.all([
      api.get("/financeiro/painel", { meses: periodo, dominio: state.dominioConsulta }),
      api.get("/plantas/opcoes").catch(() => []),
    ]);
  } catch (e) {
    caixa.replaceChildren(el("p", { class: "text-error" }, e.message));
    return;
  }
  if (!caixa.isConnected) return;
  const planta = state.plantaAtiva == null ? t("todas as plantas")
    : (plantas.find(p => p.id === state.plantaAtiva)?.sigla || t("planta selecionada"));
  const inventario = state.escopoNaFrase;
  subtitulo.textContent = t("Valor do parque, custo mensal e garantias · {inventario} · {planta}", { inventario, planta });

  const abrir = chave => { aba = chave; renderFinanceiro(root); };
  caixa.replaceChildren(
    indicadores(dados),
    el("div", { class: "fin-grade" }, grafico(dados), centrosDeCusto(dados, abrir)),
    el("div", { class: "fin-grade" }, maioresTco(dados, abrir), garantias(dados, abrir)),
    el("div", { class: "fin-rodape" }, el("span", { class: "muted" }, t("Mais detalhes:")),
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

/** "jul", como nos outros gráficos. */
function mesCurto(iso) {
  return nomeDoMes(iso).slice(0, 3);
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
  const partes = [[t("Locação"), custo.locacao], [t("Software"), custo.software], [t("Manutenção"), custo.manutencao]]
    .filter(([, v]) => v > 0).map(([nome, v]) => `${nome} ${porcento(v, custo.total)}%`);
  const variacao = d.custo_por_ativo.variacao_6_meses;
  const queda = d.queda;
  return el("div", { class: "mon-kpis" },
    kpi(t("Valor do parque hoje"), reais(parque.atual),
      parque.aquisicao ? t("Comprado {aquisicao} · depreciado {n}%", { aquisicao: reais(parque.aquisicao), n: Math.round(parque.percentual_depreciado) })
        : t("Nenhum equipamento comprado")),
    kpi(t("Custo mensal"), reais(custo.total), partes.length ? partes.join(" · ") : t("Sem locação, assinatura ou manutenção")),
    kpi(t("Custo por ativo / mês"), d.custo_por_ativo.valor != null ? reais(d.custo_por_ativo.valor) : "—",
      variacao == null ? t("{ativos} ativos no parque", { ativos: formatoQuantidade.format(d.custo_por_ativo.ativos) })
        : [el("span", { class: variacao <= 0 ? "mon-queda" : "ativos-aviso" },
          (variacao > 0 ? "+" : variacao < 0 ? "−" : "") + Math.abs(variacao).toLocaleString(LOCALE_NUMEROS) + "%"),
          " " + t("nos últimos 6 meses")]),
    kpi(t("Próximos {meses} meses", { meses: d.periodo.meses }), reais(d.periodo.total),
      queda ? [el("b", { class: "ativos-aviso" }, t("−{valor}/mês", { valor: reais(queda.valor) })), ` ${t("a partir de {mes}", { mes: nomeDoMes(queda.mes) })}`]
        : t("Custo estável no período"), queda ? "aviso" : ""),
  );
}

function grafico(d) {
  const maior = Math.max(...d.previsao.map(p => p.total), 1);
  const anos = [...new Set(d.previsao.map(p => p.mes.slice(0, 4)))];
  const series = [["locacao", t("Locação")], ["software", t("Software")], ["manutencao", t("Manutenção")]];
  const queda = d.queda;
  const explicacao = queda
    ? (queda.contratos.length
      ? plural(queda.contratos.length, "A queda em {mes} é o fim do contrato {contratos}, se não for renovado.", "A queda em {mes} é o fim dos contratos {contratos}, se não for renovado.", { mes: nomeDoMes(queda.mes), contratos: queda.contratos.map(c => c.numero + (c.fornecedor ? ` (${c.fornecedor})` : "")).join(", ") })
      : t("O custo cai {valor}/mês em {mes}, com o fim de assinaturas de software.", { valor: reais(queda.valor), mes: nomeDoMes(queda.mes) }))
    : t("A manutenção prevista é a média dos últimos 12 meses.");
  return el("div", { class: "card fin-painel" },
    el("div", { class: "fin-painel-topo" },
      el("h2", { class: "ct-painel-titulo" }, t("Custo mensal previsto · {v}", { v: [anos[0], anos.at(-1)].filter((a, i, l) => l.indexOf(a) === i).join("–") })),
      el("div", { class: "fin-legenda" }, ...series.map(([chave, nome]) =>
        el("span", {}, el("i", { class: "fin-cor " + chave }), nome)))),
    el("div", { class: "fin-barras", role: "img",
      "aria-label": t("Custo mensal previsto: {previsao}", { previsao: d.previsao.map(p => `${mesCurto(p.mes)} ${reais(p.total)}`).join(", ") }) },
      ...d.previsao.map(p => el("div", { class: "fin-coluna", title: `${nomeDoMes(p.mes)}: ${reais(p.total)}\n`
        + series.map(([chave, nome]) => `${nome}: ${reais(p[chave])}`).join("\n") },
        el("div", { class: "fin-pilha", style: `height:${(p.total / maior) * 100}%` },
          ...series.filter(([chave]) => p[chave] > 0).map(([chave]) =>
            el("span", { class: "fin-cor " + chave, style: `flex:${p[chave]}` }))),
        el("span", { class: "fin-mes" }, mesCurto(p.mes))))),
    el("p", { class: "fin-nota" }, el("span", { html: icon("info", 15) }), explicacao));
}

function centrosDeCusto(d, abrir) {
  const itens = d.centros_de_custo.slice(0, 6);
  const maior = Math.max(...itens.map(i => i.mensal), 1);
  return el("div", { class: "card fin-painel" },
    el("div", { class: "fin-painel-topo" },
      el("h2", { class: "ct-painel-titulo" }, t("Custo por centro de custo")),
      el("button", { type: "button", class: "fin-link", onclick: () => abrir("rateio") }, t("Detalhar"))),
    itens.length
      ? el("div", { class: "fin-centros" }, ...itens.map(i => el("div", { class: "fin-centro" },
        el("span", { class: "fin-centro-nome" }, i.departamento),
        el("div", { class: "fin-centro-barra" }, el("span", { style: `width:${(i.mensal / maior) * 100}%` })),
        el("b", {}, reais(i.mensal)))))
      : el("p", { class: "muted ct-painel-nota" }, t("Sem locação ou manutenção por departamento.")),
    el("p", { class: "muted fin-centro-nota" }, t("Por mês: locação rateada e média de manutenção.")));
}

function maioresTco(d, abrir) {
  return el("div", { class: "card fin-painel" },
    el("div", { class: "fin-painel-topo" },
      el("h2", { class: "ct-painel-titulo" }, t("Maior custo total de propriedade")),
      el("button", { type: "button", class: "fin-link", onclick: () => abrir("tco") }, t("Ver todos"))),
    d.tco.length
      ? el("table", { class: "data fin-tabela" },
        el("thead", {}, el("tr", {}, ...[t("Ativo"), t("Aquisição"), t("Manutenção"), "TCO", t("Sugestão")].map(nome => el("th", {}, nome)))),
        el("tbody", {}, ...d.tco.slice(0, 4).map(linha => {
          const trocar = linha.sugestao === "avaliar_troca";
          return el("tr", {},
            el("td", {}, el("b", {}, linha.patrimonio || t("Ativo #{ativo_id}", { ativo_id: linha.ativo_id })),
              el("div", { class: "muted mon-tabela-sub" }, linha.equipamento || "—")),
            el("td", { class: "num" }, linha.forma_aquisicao === "locado" && !linha.aquisicao ? t("Locado") : reais(linha.aquisicao)),
            el("td", { class: "num" + (trocar ? " ativos-aviso" : "") }, reais(linha.manutencao)),
            el("td", { class: "num" }, el("b", {}, reais(linha.total))),
            el("td", {}, el("span", { class: "badge fin-sugestao " + (trocar ? "trocar" : "manter"), title: tServidor(linha.motivo || "") },
              el("span", { class: "dot" }), trocar ? t("Avaliar troca") : t("Manter"))));
        })))
      : el("p", { class: "muted ct-painel-nota" }, t("Sem valores de compra ou manutenção cadastrados.")));
}

function garantias(d, abrir) {
  const g = d.garantias;
  const total = g.vigentes + g.vencem_90 + g.vencidas;
  const faixas = [["vigentes", t("Vigentes"), g.vigentes], ["vencem", t("Vencem em 90 dias"), g.vencem_90], ["vencidas", t("Vencidas"), g.vencidas]];
  const lote = g.lote;
  return el("div", { class: "card fin-painel" },
    el("div", { class: "fin-painel-topo" },
      el("h2", { class: "ct-painel-titulo" }, t("Garantias")),
      el("button", { type: "button", class: "fin-link", onclick: () => abrir("garantias") }, t("Ver lista"))),
    total
      ? el("div", {},
        el("div", { class: "fin-garantia-barra", role: "img", "aria-label": faixas.map(([, n, v]) => `${n} ${v}`).join(", ") },
          ...faixas.filter(([, , v]) => v > 0).map(([chave, , v]) => el("span", { class: chave, style: `flex:${v}` }))),
        el("div", { class: "fin-legenda fin-garantia-legenda" }, ...faixas.map(([chave, nome, v]) =>
          el("span", {}, el("i", { class: "fin-cor " + chave }), `${nome} ${v}`))))
      : el("p", { class: "muted ct-painel-nota" }, t("Nenhum equipamento com data de garantia.")),
    lote ? el("div", { class: "ct-decidir fin-lote" },
      el("span", { class: "ct-decidir-icone aviso", html: icon("shield", 19) }),
      el("div", { class: "ct-decidir-texto" },
        el("b", {}, t("Renovar {quantidade} {equipamento} juntos", { quantidade: lote.quantidade, equipamento: lote.equipamento })),
        el("div", { class: "muted" }, t("Todos vencem em {mes} · negociar em lote", { mes: nomeDoMes(lote.mes) })))) : null);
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
  const r = await api.get("/financeiro/tco", { dominio: state.dominioConsulta, size: 200 });
  const itens = r.items || [];
  caixa.innerHTML = "";
  if (!itens.length) {
    caixa.append(el("p", { class: "muted" }, t("Nenhum ativo com valor ou manutenção cadastrados.")));
    return;
  }
  caixa.append(
    el("p", { class: "muted", style: "margin:0 0 14px" },
      t("Compra + manutenção + consumíveis, do mais caro para o mais barato.")
      , r.total > itens.length ? ` ${t("Mostrando os {n} primeiros de {total}.", { n: itens.length, total: r.total })}` : ""),
    el("div", { class: "card ativos-tabela-caixa mon-tabela-caixa" },
      el("table", { class: "data fin-tabela" },
        el("thead", {}, el("tr", {}, ...[t("Ativo"), t("Departamento"), t("Aquisição"), t("Manutenção"), t("Consumíveis"), "TCO", t("Por mês")]
          .map(nome => el("th", {}, nome)))),
        el("tbody", {}, ...itens.map(linha => el("tr", {},
          el("td", {}, el("b", {}, linha.patrimonio || t("Ativo #{ativo_id}", { ativo_id: linha.ativo_id })),
            el("div", { class: "muted mon-tabela-sub" }, [linha.marca, linha.modelo].filter(Boolean).join(" ") || "—")),
          el("td", {}, linha.departamento || "—"),
          el("td", { class: "num" }, dinheiro(linha.valor_aquisicao)),
          el("td", { class: "num" }, dinheiro(linha.custo_manutencao)),
          el("td", { class: "num" }, dinheiro(linha.custo_consumiveis)),
          el("td", { class: "num" }, el("b", {}, dinheiro(linha.total))),
          el("td", { class: "num" }, linha.custo_por_mes != null ? dinheiro(linha.custo_por_mes) : "—")))))),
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
      t("Comprado e locado têm naturezas diferentes: um é patrimônio que perde valor, o outro é serviço pago todo mês. Por isso os números vêm separados — somá-los daria um valor que não corresponde a nada.")),

    // --- Comprado: patrimônio -------------------------------------------
    el("h3", { style: "margin:6px 0 10px" }, t("Comprado (patrimônio)")),
    (comp.ativos ?? 0) === 0
      ? el("p", { class: "muted" },
          t("Nenhum equipamento comprado. Todo o parque é locado — não há patrimônio a depreciar."))
      : el("div", { class: "resumo-numeros" },
          quantidade(comp.ativos, t("Ativos")),
          numero(dinheiro(comp.valor_aquisicao), t("Valor de compra")),
          numero(dinheiro(comp.valor_atual), t("Valor hoje"), "ok"),
          numero(dinheiro(comp.valor_depreciado), t("Já depreciado"), "aviso"),
          numero(`${comp.percentual_depreciado ?? 0}%`, t("Depreciado")),
          numero(dinheiro(comp.custo_manutencao), t("Manutenção")),
          numero(dinheiro(comp.tco), "TCO"),
        ),

    // --- Locado: serviço -------------------------------------------------
    // O bloco só aparece se houver locação: um painel cheio de zeros sugere
    // problema onde não há.
    (loc.ativos ?? 0) > 0
      ? el("div", {},
          el("h3", { style: "margin:26px 0 10px" }, t("Locado (serviço)")),
          el("div", { class: "resumo-numeros" },
            quantidade(loc.ativos, t("Ativos")),
            numero(dinheiro(loc.custo_mensal), t("Custo mensal")),
            numero(dinheiro(loc.custo_12_meses), t("Próximos 12 meses"), "aviso"),
            numero(dinheiro(loc.custo_acumulado), t("Pago até hoje")),
            numero(dinheiro(loc.custo_manutencao), t("Manutenção")),
            numero(dinheiro(loc.tco), "TCO"),
            Number(loc.residual_total) > 0
              ? numero(dinheiro(loc.residual_total), t("Opção de compra"))
              : null,
          ),
          el("p", { class: "muted", style: "font-size:12.5px;margin-top:10px" },
            t("Equipamento locado não deprecia: ele não é patrimônio da empresa. O custo é o que já foi pago de mensalidade.")),
        )
      : null,

    // --- Software: assinatura --------------------------------------------
    // A TERCEIRA natureza. Fica fora do parque porque não há equipamento
    // nenhum associado — é serviço pago todo mês. Somar ao patrimônio daria
    // um "valor do parque" que não corresponde a nada.
    (sw.titulos ?? 0) > 0
      ? el("div", {},
          el("h3", { style: "margin:26px 0 10px" }, t("Software (assinatura)")),
          el("div", { class: "resumo-numeros" },
            quantidade(sw.titulos, t("Títulos")),
            quantidade(sw.seats, t("Seats")),
            numero(dinheiro(sw.custo_mensal), t("Custo mensal")),
            numero(dinheiro(sw.custo_anual), t("Próximos 12 meses"), "aviso"),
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
                    el("th", {}, t("Assinatura")),
                    el("th", { class: "num" }, t("Mensal")),
                    el("th", {}, t("Vence")))),
                  el("tbody", {}, ...sw.vencendo.map((v) => el("tr", {},
                    el("td", { class: "col-nome" }, v.nome),
                    el("td", { class: "num" }, dinheiro(v.valor_mensal)),
                    // Vencida aparece como vencida: `dias` negativo é o caso
                    // mais grave e não pode ser lido como "faltam -10".
                    el("td", {}, el("span", { class: `chip ${v.urgente ? "erro" : "aviso"}` },
                      v.dias < 0
                        ? plural(-v.dias, "vencida há {n} dia", "vencida há {n} dias")
                        : plural(v.dias, "{n} dia", "{n} dias"))),
                  )))))
            : null)
      : null,

    // --- Garantias (só fazem sentido no comprado) ------------------------
    el("h3", { style: "margin:26px 0 10px" }, t("Garantias por situação")),
    el("div", { class: "resumo-numeros" },
      quantidade(g.vigente, t("Vigentes"), "ok"),
      quantidade(g.atencao, t("Atenção (90 dias)")),
      quantidade(g.vencendo, t("Vencendo (30 dias)"), (g.vencendo ?? 0) > 0 ? "erro" : ""),
      quantidade(g.vencida, t("Vencidas")),
      quantidade(g.nao_informada, t("Sem data")),
    ),
    el("p", { class: "muted", style: "font-size:12.5px;margin-top:10px" },
      t("A depreciação é linear: 20% ao ano para computadores, 10% para impressoras. Só se aplica ao que é comprado.")),
  ].filter(Boolean));
}

async function telaGarantias(caixa) {
  const r = await api.get("/financeiro/garantias", { dias: 120 });
  caixa.innerHTML = "";

  const itens = r.itens || [];
  if (!itens.length) {
    caixa.append(el("p", { class: "muted" },
      t("Nenhuma garantia vencendo nos próximos 120 dias. 👍")));
    return;
  }

  caixa.append(
    el("p", { class: "muted", style: "margin:0 0 14px" },
      plural(itens.length, "{n} equipamento com garantia vencendo — vale reparar antes de perdê-la.", "{n} equipamentos com garantia vencendo — vale reparar antes de perdê-la.")),
    el("div", { class: "cartoes" },
      ...itens.map((g) => el("div", { class: "cartao-contagem" },
        el("div", { class: "row between wrap", style: "gap:10px" },
          el("b", {}, g.patrimonio || t("(sem patrimônio)")),
          el("span", { class: `chip ${g.situacao === "vencendo" ? "aviso" : "info"}` },
            plural(g.dias_restantes, "{n} dia", "{n} dias")),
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
    caixa.append(el("p", { class: "muted" }, t("Nenhum ativo cadastrado ainda.")));
    return;
  }

  const maior = Math.max(...itens.map((x) => x.total || 0), 1);
  caixa.append(el("div", { class: "cartoes" },
    ...itens.map((d) => el("div", { class: "cartao-contagem" },
      el("div", { class: "row between wrap", style: "gap:10px" },
        el("b", { style: "font-size:15px" }, d.departamento),
        el("span", { class: "chip" }, plural(d.ativos, "{n} ativo", "{n} ativos"))),
      el("div", { class: "progresso" },
        el("div", { class: "progresso-barra",
          style: `width:${Math.round(((d.total || 0) / maior) * 100)}%` })),
      el("div", { class: "muted", style: "font-size:12.5px;margin-top:8px" },
        t("Compra {valor_aquisicao} · hoje {valor_atual} · manutenção {custo_manutencao}", { valor_aquisicao: dinheiro(d.valor_aquisicao), valor_atual: dinheiro(d.valor_atual), custo_manutencao: dinheiro(d.custo_manutencao) })),
      el("div", { style: "font-weight:600;margin-top:4px" }, t("Total {total}", { total: dinheiro(d.total) })),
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
        ? plural(r.sem_dados, "{n} impressora sem contador ou consumível registrado — sem esses dados o custo por página não é confiável.", "{n} impressoras sem contador ou consumível registrado — sem esses dados o custo por página não é confiável.")
        : t("Nenhuma impressora cadastrada ainda.")));
    return;
  }

  caixa.append(
    el("p", { class: "muted", style: "margin:0 0 14px" },
      t("Da mais cara para a mais barata, por página impressa. O custo do consumível é o REAL — gasto dividido pelas páginas do período.")),
    el("div", { class: "cartoes" },
      ...itens.map((p, i) => el("div", { class: "cartao-contagem" },
        el("div", { class: "row between wrap", style: "gap:10px" },
          el("b", {}, `${i + 1}. ${p.patrimonio || t("(sem patrimônio)")}`),
          el("span", { class: "chip aviso" }, t("{valor}/pág.", { valor: dinheiro(p.custo_por_pagina_total) }))),
        el("div", { class: "muted", style: "font-size:12.5px;margin-top:6px" },
          [p.marca, p.modelo].filter(Boolean).join(" "),
          p.paginas_impressas ? " · " + t("{paginas_impressas} páginas", { paginas_impressas: Number(p.paginas_impressas).toLocaleString(LOCALE_NUMEROS) }) : ""),
        el("div", { class: "muted", style: "font-size:12px;margin-top:6px" },
          t("consumível {v} · manutenção {v2} · depreciação {v3}", { v: p.custo_por_pagina_consumivel_real != null ? dinheiro(p.custo_por_pagina_consumivel_real) : "—", v2: p.custo_por_pagina_manutencao != null ? dinheiro(p.custo_por_pagina_manutencao) : "—", v3: p.custo_por_pagina_depreciacao != null ? dinheiro(p.custo_por_pagina_depreciacao) : "—" })),
        p.custo_total_estimado
          ? el("div", { style: "margin-top:6px;font-weight:600" },
              t("Gasto estimado no período: {custo_total_estimado}", { custo_total_estimado: dinheiro(p.custo_total_estimado) }))
          : null,
      ))),
    r.sem_dados
      ? el("p", { class: "muted", style: "margin-top:14px;font-size:12.5px" },
          plural(r.sem_dados, "{n} impressora ficou de fora por falta de contador ou consumível.", "{n} impressoras ficaram de fora por falta de contador ou consumível."))
      : "",
  );
}
