/**
 * Consumíveis: estoque, consumo e reposição.
 *
 * O saldo é derivado das movimentações (entradas menos saídas) e o consumo é a
 * média das saídas dos últimos 90 dias. Dele saem o "dura até" e a lista de
 * compra — o painel vem pronto do servidor em `/produtos/painel`.
 *
 * @module views/produtos
 */
import { criarPartes } from "../em_partes.js";
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, confirmSheet, emptyState, skeleton, fmtDate, mostrarErro } from "../ui.js";
import { loadLookups, optionsOf } from "../lookups.js";
import { menuDeAcoes } from "./ativos.js";
import { LOCALE_NUMEROS } from "../idioma.js";

let abaAtual = "todos";
let buscaAtual = "";
let lookupsCache = null;

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const normalizar = (s) => String(s ?? "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const inteiro = (n) => Number(n || 0).toLocaleString(LOCALE_NUMEROS, { maximumFractionDigits: 0 });
const moeda = (n, casas = 2) => Number(n || 0).toLocaleString(LOCALE_NUMEROS,
  { style: "currency", currency: "BRL", minimumFractionDigits: casas, maximumFractionDigits: casas });

function openForm(produto, lookups) {
  const isEdit = Boolean(produto);
  const p = produto || {};
  const form = el("form", { html: `
    <div class="form-grid">
      <div class="field"><label>SKU *</label><input name="sku" required value="${esc(p.sku)}"></div>
      <div class="field"><label>Nome *</label><input name="nome" required value="${esc(p.nome)}"></div>
      <div class="field"><label>Categoria</label><select name="categoria_id">${optionsOf(lookups.categorias)}</select></div>
      <div class="field"><label>Fornecedor</label><select name="fornecedor_id">${optionsOf(lookups.fornecedores)}</select></div>
      <div class="field"><label>Unidade</label><input name="unidade" value="${esc(p.unidade || "un")}"></div>
      <div class="field"><label>Estoque mínimo</label><input type="number" name="estoque_minimo" value="${p.estoque_minimo ?? 0}"></div>
      <div class="field"><label>Preço unitário (R$)</label><input type="number" step="0.01" name="preco_unitario" value="${p.preco_unitario ?? ""}"></div>
    </div>
    <div class="field"><label>Descrição</label><textarea name="descricao">${esc(p.descricao)}</textarea></div>` });
  if (isEdit) {
    form.querySelector('[name="categoria_id"]').value = p.categoria_id || "";
    form.querySelector('[name="fornecedor_id"]').value = p.fornecedor_id || "";
  }
  dialog({
    title: isEdit ? "Editar consumível" : "Novo consumível",
    body: form,
    wide: true,
    actions: [
      { label: "Cancelar", variant: "text" },
      { label: "Salvar", variant: "filled", onClick: async (close) => {
        const fd = new FormData(form);
        const data = Object.fromEntries(fd.entries());
        for (const k of ["estoque_minimo", "preco_unitario", "categoria_id", "fornecedor_id"]) {
          data[k] = data[k] === "" ? null : Number(data[k]);
        }
        data.dominio = state.dominio;
        data.tipo_item = "consumivel";
        try {
          if (isEdit) await api.put(`/produtos/${p.id}`, data);
          else await api.post("/produtos", data);
          close(); toast(isEdit ? "Consumível atualizado" : "Consumível criado");
          renderProdutos(document.getElementById("view"));
        } catch (e) { mostrarErro(e, isEdit ? "salvar as alterações do produto" : "cadastrar o produto"); }
      } },
    ],
  });
}

function movimentar(produto, { tipo = "entrada", itens = [], aoSalvar } = {}) {
  const tipoSel = el("select", {}, el("option", { value: "entrada" }, "Entrada"), el("option", { value: "saida" }, "Saída"));
  tipoSel.value = tipo;
  // Sem produto escolhido (botões Entrada/Saída do topo), o primeiro campo é ele.
  const produtoSel = produto ? null : el("select", { "aria-label": "Consumível" },
    el("option", { value: "" }, "— escolha o consumível —"),
    ...itens.map(i => el("option", { value: i.id }, `${i.nome} · ${i.sku} (saldo ${i.saldo})`)));
  const qtd = el("input", { type: "number", min: 1, value: 1 });
  const obs = el("input", { placeholder: "Observações" });

  // --- Finalidade (só em SAÍDA) -----------------------------------------
  // "Saíram 2 unidades" não responde o que importa: foi descarte ou foi usado
  // numa máquina — e em qual.
  const finalidadeSel = el("select", {},
    el("option", { value: "" }, "— não informar —"),
    el("option", { value: "descarte" }, "Descarte"),
    el("option", { value: "instalacao" }, "Instalação em um ativo"),
  );
  const buscaAtivo = el("input", { placeholder: "Patrimônio, hostname ou nº de série" });
  const resultados = el("div", { class: "busca-ativos" });
  const escolhido = el("div", { class: "ativo-escolhido oculto" });

  const blocoFinalidade = el("div", { class: "field" },
    el("label", {}, "Finalidade"), finalidadeSel);
  const blocoAtivo = el("div", { class: "field" },
    el("label", {}, "Em qual ativo foi instalado?"),
    buscaAtivo, escolhido, resultados);

  // O ativo escolhido fica guardado aqui — a busca só preenche a lista.
  let ativoEscolhido = null;
  // Número da última busca: respostas fora de ordem são descartadas. Sem isto
  // uma consulta lenta sobrescrevia o resultado de outra mais recente, e a
  // lista "piscava" com o conteúdo errado.
  let buscaAtual = 0;

  function limparResultados() {
    resultados.innerHTML = "";
    resultados.classList.remove("aberto");
  }

  function mostrarEscolhido(ativo) {
    ativoEscolhido = ativo;
    buscaAtivo.value = "";
    limparResultados();
    escolhido.innerHTML = "";
    escolhido.classList.remove("oculto");
    escolhido.append(
      el("span", { class: "chip" }, `${ativo.patrimonio}${ativo.hostname ? ` · ${ativo.hostname}` : ""}`),
      el("button", {
        type: "button", class: "iconbtn", title: "Trocar de ativo", html: icon("close", 16),
        onclick: () => {
          ativoEscolhido = null;
          escolhido.classList.add("oculto");
          escolhido.innerHTML = "";
          buscaAtivo.focus();
        },
      }),
    );
  }

  function hostnameDe(a) {
    // Na listagem o hostname vem dentro de `ti`; aceitamos as duas formas para
    // não depender do formato exato do resumo.
    return a.ti?.hostname || a.hostname || "";
  }

  let timer = null;
  buscaAtivo.addEventListener("input", () => {
    ativoEscolhido = null;
    escolhido.classList.add("oculto");
    clearTimeout(timer);
    const termo = buscaAtivo.value.trim();
    if (termo.length < 2) { limparResultados(); return; }

    timer = setTimeout(async () => {
      const meu = ++buscaAtual;
      try {
        const r = await api.get("/ativos", { search: termo, size: 15, dominio: state.dominio });
        if (meu !== buscaAtual) return;   // chegou atrasada: ignora
        const itens = r.items || [];
        resultados.innerHTML = "";
        resultados.classList.add("aberto");

        if (!itens.length) {
          resultados.append(el("div", { class: "busca-vazia" },
            `Nenhum ativo encontrado para "${termo}".`));
          return;
        }
        for (const a of itens) {
          const host = hostnameDe(a);
          resultados.append(el("button", {
            type: "button", class: "busca-item",
            onclick: () => mostrarEscolhido({ id: a.id, patrimonio: a.patrimonio, hostname: host }),
          },
            el("b", {}, a.patrimonio || "(sem patrimônio)"),
            host ? el("span", { class: "busca-host" }, host) : null,
            el("span", { class: "busca-modelo" }, [a.marca, a.modelo].filter(Boolean).join(" ") || ""),
          ));
        }
      } catch (e) {
        if (meu !== buscaAtual) return;
        resultados.innerHTML = "";
        resultados.classList.add("aberto");
        resultados.append(el("div", { class: "busca-vazia" }, e.message || "Falha na busca."));
      }
    }, 250);
  });

  const atualizarVisibilidade = () => {
    const ehSaida = tipoSel.value === "saida";
    blocoFinalidade.classList.toggle("oculto", !ehSaida);
    blocoAtivo.classList.toggle("oculto", !ehSaida || finalidadeSel.value !== "instalacao");
    if (!ehSaida) { finalidadeSel.value = ""; }
    if (finalidadeSel.value !== "instalacao") {
      buscaAtivo.value = "";
      ativoEscolhido = null;
      escolhido.classList.add("oculto");
      limparResultados();
    }
  };
  tipoSel.addEventListener("change", atualizarVisibilidade);
  finalidadeSel.addEventListener("change", atualizarVisibilidade);

  atualizarVisibilidade();

  dialog({
    title: produto ? `Movimentar: ${produto.nome}` : "Registrar movimentação",
    body: el("div", {},
      produtoSel ? el("div", { class: "field" }, el("label", {}, "Consumível"), produtoSel) : null,
      el("div", { class: "field" }, el("label", {}, "Tipo"), tipoSel),
      el("div", { class: "field" }, el("label", {}, "Quantidade"), qtd),
      blocoFinalidade,
      blocoAtivo,
      el("div", { class: "field" }, el("label", {}, "Observações"), obs),
    ),
    actions: [
      { label: "Cancelar", variant: "text" },
      { label: "Registrar", variant: "filled", onClick: async (close) => {
        const produtoId = produto ? produto.id : Number(produtoSel.value);
        if (!produtoId) { mostrarErro(new Error("Escolha o consumível.")); return; }
        const corpo = {
          tipo: tipoSel.value,
          produto_id: produtoId,
          quantidade: Number(qtd.value) || 1,
          observacoes: obs.value || null,
        };
        if (tipoSel.value === "saida" && finalidadeSel.value) {
          corpo.finalidade = finalidadeSel.value;
          if (finalidadeSel.value === "instalacao") {
            if (!ativoEscolhido) {
              mostrarErro(new Error(
                "Escolha o ativo na lista — digite ao menos 2 letras do patrimônio ou do hostname."));
              return;
            }
            corpo.ativo_instalado_id = ativoEscolhido.id;
          }
        }
        try {
          await api.post("/movimentacoes", corpo);
          close();
          toast(tipoSel.value === "entrada" ? "Entrada registrada" : "Saída registrada");
          aoSalvar?.();
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
}

/**
 * Histórico de entrada e saída de um consumível.
 *
 * Mostra **quem** movimentou e **quando** — os dois dados já existiam na
 * movimentação; o que faltava era uma forma legível de lê-los.
 */
async function verHistorico(produto) {
  const caixa = el("div", {}, el("p", { class: "muted" }, "Carregando…"));

  dialog({
    title: `Histórico — ${produto.nome}`,
    wide: true,
    body: caixa,
    actions: [{ label: "Fechar", variant: "text" }],
  });

  let r;
  try {
    r = await api.get("/movimentacoes", { produto_id: produto.id, size: 100 });
  } catch (e) {
    caixa.innerHTML = "";
    caixa.append(el("p", { class: "text-error" }, e.message));
    return;
  }

  caixa.innerHTML = "";
  const itens = r.items || [];
  if (!itens.length) {
    caixa.append(el("p", { class: "muted", style: "margin:0" },
      "Nenhuma entrada ou saída registrada para este consumível ainda."));
    return;
  }

  const entrada = (t) => String(t).toLowerCase().includes("entrada");
  const totalE = itens.filter((m) => entrada(m.tipo)).reduce((s, m) => s + m.quantidade, 0);
  const totalS = itens.filter((m) => !entrada(m.tipo)).reduce((s, m) => s + m.quantidade, 0);

  caixa.append(
    el("div", { class: "row", style: "gap:8px;flex-wrap:wrap;margin-bottom:14px" },
      el("span", { class: "chip" }, `${itens.length} movimentação(ões)`),
      el("span", { class: "chip" }, `Entradas: ${totalE}`),
      el("span", { class: "chip" }, `Saídas: ${totalS}`),
    ),
    el("div", { class: "historico" },
      ...itens.map((m) => el("div", { class: `hist-linha ${entrada(m.tipo) ? "entrada" : "saida"}` },
        el("span", { class: "hist-tipo", html: icon(entrada(m.tipo) ? "down" : "up", 16) }),
        el("span", { class: "hist-qtd" }, `${entrada(m.tipo) ? "+" : "−"}${m.quantidade}`),
        el("span", { class: "hist-info" },
          el("b", {}, entrada(m.tipo) ? "Entrada" : "Saída"),
          ` · ${m.usuario_nome || "usuário não identificado"}`,
          ` · ${fmtDate(m.data_mov, true)}`,
          m.observacoes ? el("span", { class: "muted" }, ` — ${m.observacoes}`) : null,
          // Finalidade da saída: descarte, ou em qual equipamento foi instalado.
          // O hostname acompanha o patrimônio: é por ele que a máquina é
          // conhecida no dia a dia.
          m.finalidade_rotulo
            ? el("span", { class: "hist-finalidade" },
                m.finalidade === "instalacao" && m.ativo_instalado_patrimonio
                  ? ` · ${m.finalidade_rotulo}: ${m.ativo_instalado_patrimonio}`
                    + (m.ativo_instalado_hostname ? ` (${m.ativo_instalado_hostname})` : "")
                  : ` · ${m.finalidade_rotulo}`)
            : null,
        ),
      )),
    ),
  );
}

// ---------------------------------------------------------------------------
// Tela
// ---------------------------------------------------------------------------
export async function renderProdutos(root) {
  const busca = new URLSearchParams(location.hash.split("?")[1]).get("busca");
  if (busca !== null) {
    buscaAtual = busca;
    history.replaceState(null, "", "#/produtos");
  }
  ctx.setTitle("Consumíveis");
  ctx.setFab(null);

  let dados = null;
  const recarregar = () => renderProdutos(root);
  const mover = (tipo) => movimentar(null, { tipo, itens: dados?.itens || [], aoSalvar: recarregar });
  const corpo = el("div", {}, skeleton(5));
  root.innerHTML = "";
  root.append(
    el("div", { class: "ativos-topo row between wrap" },
      el("div", {}, el("h1", { class: "page-title" }, "Consumíveis"),
        el("p", { class: "page-sub" }, `Toner, cabos e periféricos · estoque, consumo e reposição · ${state.dominioNaFrase}`)),
      state.canWrite ? el("div", { class: "row wrap ativos-topo-acoes" },
        el("button", { class: "btn text", type: "button", onclick: () => openForm(null, lookupsCache), html: icon("add", 18) + " Novo consumível" }),
        el("button", { class: "btn outline", type: "button", onclick: () => mover("entrada"), html: icon("down", 18) + " Entrada" }),
        el("button", { class: "btn filled", type: "button", onclick: () => mover("saida"), html: icon("up", 18) + " Saída" })) : null),
    corpo,
  );

  try {
    [dados, lookupsCache] = await Promise.all([api.get("/produtos/painel", { dominio: state.dominio }), loadLookups()]);
  } catch (e) {
    corpo.replaceChildren(el("p", { class: "text-error" }, e.message));
    return;
  }
  if (!corpo.isConnected) return;
  if (!dados.itens.length) {
    corpo.replaceChildren(emptyState("produtos", "Nenhum consumível",
      "Cadastre toner, cabos e periféricos para acompanhar o estoque e saber quando comprar."));
    return;
  }

  const abas = el("div", { class: "ativos-abas mon-abas", role: "tablist", "aria-label": "Filtrar consumíveis" });
  const campoBusca = el("input", { type: "search", placeholder: "Produto ou código", "aria-label": "Buscar consumível", value: buscaAtual });
  const lista = el("div");
  corpo.replaceChildren(
    indicadores(dados.resumo),
    el("div", { class: "ct-layout" },
      el("div", { class: "ct-principal" },
        el("div", { class: "mon-barra" }, abas,
          el("div", { class: "mon-barra-direita" },
            el("label", { class: "ativos-busca mon-busca" }, el("span", { html: icon("search", 18) }), campoBusca))),
        lista),
      el("aside", { class: "ct-lateral" }, listaDeCompra(dados), ultimas(dados, recarregar))),
  );
  campoBusca.addEventListener("input", () => { buscaAtual = campoBusca.value; desenharLista(); });

  // Abas: todos, abaixo do mínimo e as duas categorias com mais itens.
  const porCategoria = new Map();
  for (const i of dados.itens) if (i.categoria) porCategoria.set(i.categoria, (porCategoria.get(i.categoria) || 0) + 1);
  const categorias = [...porCategoria.entries()].sort((a, b) => b[1] - a[1]).slice(0, 2);
  const opcoes = [["todos", "Todos", dados.itens.length],
    ["abaixo", "Abaixo do mínimo", dados.resumo.abaixo_minimo],
    ...categorias.map(([nome, qtd]) => ["cat:" + nome, nome, qtd])];
  if (!opcoes.some(([chave]) => chave === abaAtual)) abaAtual = "todos";

  function desenharAbas() {
    abas.replaceChildren(...opcoes.map(([chave, rotulo, qtd]) => el("button", {
      type: "button", role: "tab", class: "ativos-aba" + (abaAtual === chave ? " ativa" : ""),
      "aria-selected": String(abaAtual === chave),
      onclick: () => { abaAtual = chave; desenharAbas(); desenharLista(); },
    }, rotulo, el("span", { class: "ativos-aba-qtd" }, String(qtd)))));
  }

  const partes = criarPartes(() => desenharLista());
  function desenharLista() {
    const termo = normalizar(buscaAtual);
    const visiveis = dados.itens.filter(i =>
      (abaAtual === "todos"
        || (abaAtual === "abaixo" && ["zerado", "abaixo"].includes(i.situacao))
        || (abaAtual.startsWith("cat:") && i.categoria === abaAtual.slice(4)))
      && (!termo || normalizar(`${i.nome} ${i.sku} ${i.descricao || ""}`).includes(termo)));
    lista.replaceChildren(...(visiveis.length
      ? [tabela(partes.recortar(visiveis, abaAtual + "|" + termo), recarregar), partes.mais(visiveis)].filter(Boolean)
      : [el("p", { class: "muted", style: "padding:24px 4px" }, "Nenhum consumível com esse filtro.")]));
  }

  desenharAbas();
  desenharLista();
}

function kpi(rotulo, valor, sub, tom = "") {
  return el("div", { class: "card mon-kpi " + tom },
    el("div", { class: "mon-kpi-rotulo" }, rotulo),
    el("div", { class: "mon-kpi-valor" }, valor),
    el("div", { class: "mon-kpi-sub" }, ...[sub].flat().filter(v => v !== null && v !== "")));
}

function indicadores(r) {
  return el("div", { class: "mon-kpis" },
    kpi("Abaixo do mínimo", inteiro(r.abaixo_minimo),
      r.zerando_7_dias ? el("b", { class: "ativos-erro" }, `${r.zerando_7_dias} acaba${r.zerando_7_dias === 1 ? "" : "m"} em até 7 dias`)
        : r.abaixo_minimo ? "Veja a lista de compra" : "Todos acima do mínimo",
      r.abaixo_minimo ? "erro" : ""),
    kpi("Valor em estoque", moeda(r.valor_estoque, 0),
      `${inteiro(r.produtos)} ite${r.produtos === 1 ? "m" : "ns"} · ${inteiro(r.categorias)} categoria${r.categorias === 1 ? "" : "s"}`),
    kpi("Saídas no mês", inteiro(r.saidas_mes),
      r.saidas_mes ? moeda(r.saidas_mes_valor, 0) + (r.percentual_instalado != null ? ` · ${r.percentual_instalado}% instalado em equipamentos` : "")
        : "Nenhuma saída neste mês"),
    kpi("Compra sugerida", moeda(r.compra_total, 0),
      r.compra_itens ? [el("b", { class: "ativos-aviso" }, `${r.compra_itens} ite${r.compra_itens === 1 ? "m" : "ns"}`), ` para ${r.cobertura_dias} dias sem faltar`]
        : "Nada a comprar agora", r.compra_itens ? "aviso" : ""),
  );
}

function barraDeEstoque(i) {
  // A escala vai até o dobro do mínimo (ou o saldo, se for maior): assim a
  // marca do mínimo fica sempre no mesmo lugar relativo e dá para comparar.
  const escala = Math.max(i.saldo, i.estoque_minimo * 2, 1);
  const tom = { zerado: "erro", abaixo: "erro", atencao: "aviso" }[i.situacao] || "";
  return el("div", { class: "cons-estoque" },
    el("b", { class: tom ? "ativos-" + tom : "" }, inteiro(i.saldo)),
    el("div", { class: "cons-barra", role: "img", "aria-label": `${i.saldo} em estoque, mínimo ${i.estoque_minimo}` },
      el("span", { class: tom, style: `width:${Math.max(0, i.saldo) / escala * 100}%` }),
      i.estoque_minimo ? el("i", { style: `left:${i.estoque_minimo / escala * 100}%` }) : null),
    i.estoque_minimo ? el("span", { class: "muted cons-minimo" }, `mín. ${inteiro(i.estoque_minimo)}`) : null);
}

function duraAte(i) {
  if (i.saldo <= 0) return ["Sem estoque", "erro"];
  if (i.dias_restantes == null) return ["Sem consumo", ""];
  const d = i.dias_restantes;
  const texto = d < 60 ? `${d} dia${d === 1 ? "" : "s"}` : d < 365 ? `${Math.round(d / 30)} meses` : "Mais de 1 ano";
  return [texto, d <= 7 ? "erro" : d <= 30 ? "aviso" : ""];
}

function tabela(itens, recarregar) {
  return el("div", { class: "card ativos-tabela-caixa mon-tabela-caixa" },
    el("table", { class: "data ativos-tabela cons-tabela" },
      el("thead", {}, el("tr", {}, ...["Produto", "Categoria", "Estoque", "Consumo", "Dura até", "Preço", ""].map(t => el("th", {}, t)))),
      el("tbody", {}, ...itens.map(i => {
        const [dura, tom] = duraAte(i);
        return el("tr", {},
          el("td", {}, el("b", {}, i.nome), el("div", { class: "muted mon-tabela-sub" }, i.sku)),
          el("td", {}, i.categoria || "—"),
          el("td", {}, barraDeEstoque(i)),
          el("td", {}, i.consumo_mensal ? `${i.consumo_mensal.toLocaleString(LOCALE_NUMEROS)}/mês` : "—"),
          el("td", { class: tom ? "ativos-" + tom : "" }, dura),
          el("td", { class: "num" }, i.preco_unitario != null ? moeda(i.preco_unitario) : "—"),
          el("td", { class: "cons-acoes" }, el("button", {
            type: "button", class: "iconbtn", title: "Ações", "aria-label": `Ações de ${i.nome}`, "aria-haspopup": "menu",
            html: icon("dotsV", 18), onclick: ev => menuDeAcoes(ev.currentTarget, [
              ["Histórico", "historico", () => verHistorico(i)],
              state.canWrite ? ["Movimentar", "swap", () => movimentar(i, { tipo: "saida", aoSalvar: recarregar })] : null,
              state.canWrite ? ["Editar", "edit", () => openForm(i, lookupsCache)] : null,
              state.canDelete ? ["Excluir", "trash", () => excluir(i, recarregar), true] : null,
            ]) })));
      }))));
}

async function excluir(produto, recarregar) {
  if (!await confirmSheet("Excluir consumível", `Excluir ${produto.nome}? O histórico de movimentações é mantido.`)) return;
  try {
    await api.del(`/produtos/${produto.id}`);
    toast("Consumível excluído");
    recarregar();
  } catch (e) { mostrarErro(e, "excluir o consumível"); }
}

function listaDeCompra(dados) {
  const caixa = el("div", { class: "card ct-painel" },
    el("div", { class: "fin-painel-topo" }, el("h2", { class: "ct-painel-titulo" }, "Lista de compra")));
  if (!dados.compra.length) {
    caixa.append(el("p", { class: "muted ct-painel-nota" }, "Tudo abastecido: nenhum item abaixo do mínimo ou acabando em 30 dias."));
    return caixa;
  }
  for (const i of dados.compra.slice(0, 6)) {
    const tom = ["zerado", "abaixo"].includes(i.situacao) ? "erro" : "aviso";
    caixa.append(el("div", { class: "ct-decidir cons-compra" },
      el("span", { class: "ct-decidir-icone " + tom, html: icon(i.categoria && /toner|tinta|impress/i.test(i.categoria) ? "print" : "produtos", 19) }),
      el("div", { class: "ct-decidir-texto" },
        el("b", {}, i.nome),
        el("div", { class: "muted" }, `Comprar ${inteiro(i.comprar)} · ${i.saldo <= 0 ? "sem estoque" : `tem ${inteiro(i.saldo)}`}`)),
      el("b", { class: "cons-compra-valor" }, i.valor_compra != null ? moeda(i.valor_compra, 0) : "sem preço")));
  }
  if (dados.compra.length > 6) caixa.append(el("p", { class: "muted ct-painel-nota" }, `+${dados.compra.length - 6} itens no pedido`));
  caixa.append(el("button", { type: "button", class: "btn filled cons-pedido", onclick: () => baixarPedido(dados),
    html: icon("download", 18) + " Gerar pedido de compra" }),
  el("p", { class: "muted ct-painel-nota" }, `Quantidade para ${dados.resumo.cobertura_dias} dias de consumo acima do mínimo.`));
  return caixa;
}

function baixarPedido(dados) {
  const linhas = [["Código", "Produto", "Categoria", "Em estoque", "Mínimo", "Consumo/mês", "Comprar", "Preço unitário", "Total"],
    ...dados.compra.map(i => [i.sku, i.nome, i.categoria || "", i.saldo, i.estoque_minimo, i.consumo_mensal,
      i.comprar, i.preco_unitario ?? "", i.valor_compra ?? ""])];
  // Ponto e vírgula e vírgula decimal: é o que o Excel em português abre certo.
  const celula = v => typeof v === "number" ? String(v).replace(".", ",") : `"${String(v).replace(/"/g, '""')}"`;
  const csv = linhas.map(l => l.map(celula).join(";")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `pedido-consumiveis-${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

function ultimas(dados, recarregar) {
  const caixa = el("div", { class: "card ct-painel" },
    el("h2", { class: "ct-painel-titulo" }, "Últimas movimentações"));
  if (!dados.ultimas.length) {
    caixa.append(el("p", { class: "muted ct-painel-nota" }, "Nenhuma entrada ou saída registrada ainda."));
    return caixa;
  }
  caixa.append(el("ul", { class: "cons-ultimas" }, ...dados.ultimas.map(m => {
    const entrada = m.tipo === "entrada";
    const detalhe = m.finalidade === "instalacao" && m.ativo_instalado ? `Instalado em ${m.ativo_instalado}`
      : m.finalidade === "descarte" ? "Descarte" : (m.observacoes || (m.usuario ? `por ${m.usuario}` : ""));
    return el("li", { class: entrada ? "entrada" : "saida" },
      el("span", { class: "cons-ultimas-icone", html: icon(entrada ? "down" : "up", 15) }),
      el("div", {},
        el("div", {}, `${entrada ? "Entrada" : "Saída"} · ${inteiro(m.quantidade)} ${m.produto || ""}`),
        el("div", { class: "muted" }, [detalhe, m.data ? fmtDate(m.data, true) : ""].filter(Boolean).join(" · "))));
  })));
  if (state.canWrite) caixa.append(el("div", { class: "row", style: "gap:8px;margin-top:10px" },
    el("button", { type: "button", class: "btn outline small", onclick: () => movimentar(null, { tipo: "entrada", itens: dados.itens, aoSalvar: recarregar }) }, "Registrar entrada"),
    el("button", { type: "button", class: "btn outline small", onclick: () => movimentar(null, { tipo: "saida", itens: dados.itens, aoSalvar: recarregar }) }, "Registrar saída")));
  return caixa;
}
