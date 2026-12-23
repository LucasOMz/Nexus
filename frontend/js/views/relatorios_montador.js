/**
 * Montador de relatórios: campos, filtros, ordem, grupos, salvar e exportar.
 * @module views/relatorios_montador
 */
import { api } from "../api.js";
import { el, icon, toast, dialog, mostrarErro, emptyState, skeleton } from "../ui.js";
import { COR_SITUACAO, chaveLiga, download, fmtNumero, formularioEnvio, irPara, janelaEnviar, nomeDeArquivo, semAcento } from "./relatorios_comum.js";
import { GRUPO_CALCULADOS, abrirCalculado, campoDe } from "./relatorios_calculado.js";
import { abrirFiltros, condicoesDe, vazio } from "./relatorios_filtros.js";
import { controles, desenharGrafico, resumoInicial, tabelaCruzada } from "./relatorios_resumo.js";

/** O que está sendo montado, por endereço: voltar e avançar no navegador não perde o trabalho. */
const rascunhos = new Map();
export const esquecerRascunho = (chave) => rascunhos.delete(chave);

const definicaoDe = (r) => ({ assunto: r.assunto, campos: r.campos, filtro: r.filtro, ordem: r.ordem, agrupar: r.agrupar,
  calculados: r.calculados, visao: r.visao, resumo: r.resumo });
const VISOES = [["lista", "Lista", "lista"], ["resumo", "Resumo cruzado", "grade"], ["grafico", "Gráfico", "graficos"]];
const retrato = (r) => JSON.stringify([r.nome, definicaoDe(r)]);

function comecar(cat, chave, salvo) {
  if (salvo) {
    const d = structuredClone(salvo.definicao);
    const r = { calculados: [], visao: "lista", resumo: null, ...d, nome: salvo.nome, salvoId: salvo.id };
    r.original = retrato(r);
    return r;
  }
  const a = cat.assuntos.find((x) => x.chave === chave);
  const padrao = cat.filtros.find((f) => f.assunto === chave && f.padrao);
  if (padrao) toast(`Filtro padrão “${padrao.nome}” aplicado`);
  const r = { assunto: chave, campos: [...a.padrao.campos], filtro: padrao ? structuredClone(padrao.filtro) : vazio(), ordem: structuredClone(a.padrao.ordem),
    agrupar: null, calculados: [], visao: "lista", resumo: null, nome: `Relatório de ${a.rotulo}`, salvoId: null };
  r.original = null;
  return r;
}

/**
 * @param {HTMLElement} root
 * @param {object} cat catálogo do montador, com relatórios e filtros salvos
 * @param {{novo?: string, salvo?: object}} alvo
 */
export function renderMontador(root, cat, { novo, salvo }) {
  const endereco = salvo ? `salvo=${salvo.id}` : `novo=${novo}`;
  if (!rascunhos.has(endereco)) rascunhos.set(endereco, comecar(cat, novo, salvo));
  const r = rascunhos.get(endereco);
  const original = cat.assuntos.find((a) => a.chave === r.assunto);
  // O assunto com os campos calculados deste relatório, refeito quando eles mudam.
  let assunto;
  let campos;
  let colunaveis;
  function atualizarCampos() {
    assunto = { ...original, campos: [...original.campos, ...r.calculados.map((c) => campoDe(c, original.campos))] };
    campos = new Map(assunto.campos.map((c) => [c.chave, c]));
    colunaveis = assunto.campos.filter((c) => !c.so_filtro);
  }
  atualizarCampos();
  // Campo excluído do sistema ou que a pessoa não vê: o servidor avisa, e aqui não vira opção.
  const rotulo = (chave) => campos.get(chave)?.rotulo || "Campo indisponível";
  const salvoAtual = () => cat.relatorios.find((x) => x.id === r.salvoId) || null;
  const mudou = () => r.original !== retrato(r);

  let dados = null;
  let pedido = 0;

  // --- Cabeçalho -------------------------------------------------------------
  const nome = el("input", { class: "rm-nome", type: "text", maxlength: "120", value: r.nome, "aria-label": "Nome do relatório", title: "Clique para mudar o nome" });
  const ajustarNome = () => { if (!CSS.supports("field-sizing", "content")) nome.style.width = `${Math.max(12, nome.value.length + 1)}ch`; };
  nome.addEventListener("input", () => { r.nome = nome.value; ajustarNome(); desenharSalvar(); });
  nome.addEventListener("keydown", (e) => { if (e.key === "Enter") nome.blur(); });
  nome.addEventListener("blur", () => { if (!nome.value.trim()) { nome.value = r.nome = salvoAtual()?.nome || `Relatório de ${assunto.rotulo}`; ajustarNome(); } });
  ajustarNome();
  const resumo = el("p", { class: "muted rm-resumo", role: "status" });
  const btnSalvar = el("button", { type: "button", class: "btn outline", onclick: () => salvar() });
  const btnExportar = el("button", { type: "button", class: "btn filled", html: `${icon("download", 18)} Exportar`, onclick: () => exportar() });
  const chips = el("div", { class: "rl-chips rm-chips" });
  const painel = el("aside", { class: "card rm-campos" });
  const area = el("section", { class: "card rm-area" });
  const segundo = el("section", { class: "card rm-area" });
  const layout = el("div", { class: "rm-layout" }, painel, el("div", { class: "rm-principal" }, area, segundo));
  segundo.hidden = true;

  root.replaceChildren(
    el("div", { class: "rm-topo" },
      el("div", { class: "rm-titulo" },
        el("button", { type: "button", class: "iconbtn", "aria-label": "Voltar para Relatórios", title: "Voltar", html: icon("back", 22), onclick: () => irPara() }),
        el("div", {}, el("label", { class: "rm-nome-caixa" }, nome, el("span", { class: "rm-ic muted", html: icon("edit", 17) })), resumo)),
      el("div", { class: "rm-acoes" }, btnSalvar,
        el("button", { type: "button", class: "btn outline", html: `${icon("email", 18)} Enviar por e-mail`, onclick: () => enviar() }), btnExportar)),
    chips, layout);

  function desenharSalvar() {
    const salvo_ = salvoAtual();
    btnSalvar.innerHTML = `${icon(salvo_ && !mudou() ? "check" : "star", 18)} ${salvo_ && !mudou() ? "Salvo" : "Salvar"}`;
  }

  // --- Filtros ---------------------------------------------------------------
  function editarFiltros(novoFiltro = false) {
    abrirFiltros({ cat, assunto: { ...assunto, campos: assunto.campos.filter((c) => !c.so_coluna) }, calculados: r.calculados, filtro: r.filtro, novo: novoFiltro, aoAplicar: (f) => { r.filtro = f; carregar(); }, aoMudarSalvos: () => {} });
  }

  function desenharChips() {
    const textos = dados?.filtros || [];
    const juntar = { qualquer: "Pelo menos uma destas:", nenhuma: "Nenhuma destas:" }[r.filtro.juntar];
    chips.replaceChildren(
      juntar && textos.length > (r.filtro.juntar === "nenhuma" ? 0 : 1) ? el("span", { class: "muted" }, juntar) : "",
      ...(textos.length === r.filtro.itens.length ? textos : []).map((t, i) => el("span", { class: "rl-chip ativo" },
        el("button", { type: "button", class: "rl-chip-btn", title: "Mudar filtros", onclick: () => editarFiltros() }, t),
        el("button", { type: "button", class: "rl-chip-x", "aria-label": `Tirar filtro ${t}`, html: icon("close", 14),
          onclick: () => { r.filtro.itens.splice(i, 1); carregar(); } }))),
      el("button", { type: "button", class: "rl-chip", html: `${icon("plus", 15)} Adicionar filtro`, onclick: () => editarFiltros(r.filtro.itens.length > 0) }));
  }

  // --- Campos ----------------------------------------------------------------
  const busca = el("input", { class: "field", type: "search", placeholder: "Buscar campo", "aria-label": "Buscar campo" });
  const listaCampos = el("div", {});
  const escolhidos = el("div", { class: "rm-escolhidos" });
  const quantos = el("span", { class: "muted" });
  busca.addEventListener("input", desenharLista);
  painel.append(
    el("button", { type: "button", class: "rm-campos-topo", "aria-expanded": "false", onclick: (e) => {
      e.currentTarget.setAttribute("aria-expanded", String(painel.classList.toggle("aberto")));
    } }, el("h2", {}, "Campos"), quantos, el("span", { class: "rm-ic rm-so-celular", html: icon("chevron", 18) })),
    el("div", { class: "rm-campos-corpo" }, busca, escolhidos, listaCampos),
    el("button", { type: "button", class: "btn text small rm-criar", html: `${icon("plus", 16)} Criar campo calculado`, onclick: () => calculado() }));

  function calculado(atual) {
    abrirCalculado({ assunto: original, calculados: r.calculados, atual, aoSalvar: (calc) => {
      if (atual) r.calculados = r.calculados.map((c) => (c.id === calc.id ? calc : c));
      else { r.calculados = [...r.calculados, calc]; r.campos = [...r.campos, calc.id]; }
      atualizarCampos();
      // Uma mudança pode tirar o campo do que ele servia antes.
      if (r.agrupar === calc.id && !campos.get(calc.id).agrupavel) r.agrupar = null;
      if (usadoNoResumo(calc.id)) r.resumo = null;
      carregar();
      toast(atual ? "Campo atualizado" : `Campo “${calc.nome}” criado`);
    } });
  }

  const usadoNoResumo = (id) => r.resumo && [r.resumo.linhas.campo, r.resumo.colunas?.campo, r.resumo.campo].includes(id);

  function excluirCalculado(calc) {
    if (condicoesDe(r.filtro).some((c) => c.campo === calc.id)) { toast("Um filtro usa este campo. Tire o filtro antes."); return; }
    if (r.campos.length === 1 && r.campos[0] === calc.id) { toast("O relatório precisa de ao menos um campo"); return; }
    r.calculados = r.calculados.filter((c) => c.id !== calc.id);
    r.campos = r.campos.filter((c) => c !== calc.id);
    r.ordem = r.ordem.filter((o) => o.campo !== calc.id);
    if (r.agrupar === calc.id) r.agrupar = null;
    if (usadoNoResumo(calc.id)) r.resumo = null;
    atualizarCampos();
    carregar();
  }

  function marcar(chave, ligar) {
    if (!ligar && r.campos.length === 1) { toast("O relatório precisa de ao menos um campo"); desenharCampos(); return; }
    r.campos = ligar ? [...r.campos, chave] : r.campos.filter((c) => c !== chave);
    carregar();
  }

  function moverCampo(chave, destino) {
    const de = r.campos.indexOf(chave);
    if (de < 0 || destino < 0 || destino >= r.campos.length || de === destino) return;
    r.campos.splice(destino, 0, r.campos.splice(de, 1)[0]);
    carregar();
  }

  function itemEscolhido(chave) {
    const linha = el("div", { class: "rm-item", "data-campo": chave },
      el("button", { type: "button", class: "rm-grip", title: "Arraste para mudar a ordem", "aria-label": `Mover ${rotulo(chave)}. Use as setas para cima e para baixo.`, html: icon("grip", 16),
        onkeydown: (e) => {
          const passo = { ArrowUp: -1, ArrowDown: 1 }[e.key];
          if (!passo) return;
          e.preventDefault();
          moverCampo(chave, r.campos.indexOf(chave) + passo);
          escolhidos.querySelector(`[data-campo="${chave}"] .rm-grip`)?.focus();
        },
        onpointerdown: (e) => arrastar(e, linha) }),
      el("span", { class: "rm-item-nome" }, rotulo(chave)),
      el("button", { type: "button", class: "rl-chip-x", "aria-label": `Tirar ${rotulo(chave)}`, html: icon("close", 14), onclick: () => marcar(chave, false) }));
    return linha;
  }

  /** Arraste com ponteiro: funciona igual no mouse e no dedo. */
  function arrastar(e, linha) {
    if (e.button) return;
    e.preventDefault();
    linha.classList.add("arrastando");
    const mover = (ev) => {
      const outros = [...escolhidos.querySelectorAll(".rm-item:not(.arrastando)")];
      const depois = outros.find((o) => { const c = o.getBoundingClientRect(); return ev.clientY < c.top + c.height / 2; });
      if (depois) depois.before(linha); else outros.at(-1)?.after(linha);
    };
    const soltar = () => {
      document.removeEventListener("pointermove", mover);
      document.removeEventListener("pointerup", soltar);
      document.removeEventListener("pointercancel", soltar);
      linha.classList.remove("arrastando");
      const nova = [...escolhidos.querySelectorAll(".rm-item")].map((i) => i.dataset.campo);
      if (nova.join() !== r.campos.join()) { r.campos = nova; carregar(); }
    };
    // No documento: mudar a linha de lugar na página soltaria uma captura feita nela.
    document.addEventListener("pointermove", mover);
    document.addEventListener("pointerup", soltar);
    document.addEventListener("pointercancel", soltar);
  }

  function desenharLista() {
    const termo = semAcento(busca.value.trim());
    const grupos = new Map();
    for (const c of colunaveis) if (!termo || semAcento(c.rotulo).includes(termo)) grupos.set(c.grupo, [...(grupos.get(c.grupo) || []), c]);
    escolhidos.hidden = !!termo;
    listaCampos.replaceChildren(...(grupos.size ? [...grupos].flatMap(([g, cs]) => [el("h3", { class: "rl-grupo" }, g), ...cs.map((c) => {
      const caixa = el("input", { type: "checkbox", onchange: () => marcar(c.chave, caixa.checked) });
      caixa.checked = r.campos.includes(c.chave);
      const linha = el("label", { class: "rl-pop-opcao" }, caixa, c.rotulo);
      const calc = c.grupo === GRUPO_CALCULADOS && r.calculados.find((x) => x.id === c.chave);
      return calc ? el("div", { class: "rm-calculado" }, linha,
        el("button", { type: "button", class: "rl-chip-x", "aria-label": `Mudar ${c.rotulo}`, title: "Mudar", html: icon("edit", 14), onclick: () => calculado(calc) }),
        el("button", { type: "button", class: "rl-chip-x", "aria-label": `Excluir ${c.rotulo}`, title: "Excluir", html: icon("trash", 14), onclick: () => excluirCalculado(calc) })) : linha;
    })]) : [el("p", { class: "muted" }, "Nenhum campo com esse nome.")]));
  }

  function desenharCampos() {
    quantos.textContent = `${r.campos.length} ${r.campos.length === 1 ? "escolhido" : "escolhidos"}`;
    escolhidos.replaceChildren(el("h3", { class: "rl-grupo" }, "Na tabela, nesta ordem"), ...r.campos.map(itemEscolhido));
    desenharLista();
  }

  // --- Lista, resumo ou gráfico ----------------------------------------------
  function abas() {
    return el("div", { class: "rm-seg rm-abas", role: "group", "aria-label": "Como mostrar" }, ...VISOES.map(([v, nomeVisao, ic]) =>
      el("button", { type: "button", "aria-pressed": String(r.visao === v), html: `${icon(ic, 16)} ${nomeVisao}`, onclick: () => trocarVisao(v) })));
  }

  function trocarVisao(v) {
    if (r.detalhe) { r.filtro = r.detalhe.filtro; r.detalhe = null; }
    if (v !== "lista" && !r.resumo) {
      r.resumo = resumoInicial(colunaveis, r.agrupar);
      if (!r.resumo) { toast("Este assunto não tem campos para resumir"); return; }
    }
    r.visao = v;
    dados = null;
    carregar();
  }

  /** Mostra na lista os registros de um número, guardando o caminho de volta. */
  function abrirRegistros(condicoes, nomeGrupo) {
    r.detalhe = { filtro: r.filtro, visao: r.visao, nome: nomeGrupo };
    r.filtro = r.filtro.juntar === "todas" || !r.filtro.itens.length ? { juntar: "todas", itens: [...r.filtro.itens, ...condicoes] }
      : { juntar: "todas", itens: [r.filtro, ...condicoes] };
    r.visao = "lista";
    dados = null;
    carregar();
  }

  const voltarDoDetalhe = () => (r.detalhe ? el("div", { class: "rm-aviso rm-detalhe" },
    el("button", { type: "button", class: "btn outline small", html: `${icon("back", 16)} Voltar ao ${r.detalhe.visao === "grafico" ? "gráfico" : "resumo"}`, onclick: () => trocarVisao(r.detalhe.visao) }),
    el("span", {}, "Mostrando: ", el("b", {}, r.detalhe.nome))) : "");

  function desenharTopo(d) {
    resumo.replaceChildren("Assunto: ", el("b", {}, assunto.rotulo),
      d.filtros.length ? ` · ${fmtNumero(d.total)} de ${fmtNumero(d.de)} ${assunto.plural}` : ` · ${fmtNumero(d.total)} ${d.unidade}`);
    return d.avisos.map((a) => el("p", { class: "rm-aviso" }, el("span", { class: "rm-ic", html: icon("info", 16) }), a));
  }

  function desenharResumo() {
    const grafico = r.visao === "grafico";
    const avisos = desenharTopo(dados);
    const topo = [el("div", { class: "rm-barra" }, abas(), dados.total ? el("span", { class: "muted rm-clique" }, `Clique em um ${grafico ? "item" : "número"} para ver os registros`) : null),
      controles(r.resumo, colunaveis, assunto.plural, grafico, carregar)];
    segundo.hidden = grafico || !dados.total;
    if (!dados.total) {
      area.replaceChildren(...topo, ...avisos, emptyState("relatorios", "Nada para mostrar", dados.filtros.length ? "Nenhum registro atende a estes filtros." : "Ainda não há registros deste assunto."));
      return;
    }
    const desenho = desenharGrafico(dados.grafico, r.resumo, desenharSalvar, abrirRegistros);
    if (grafico) area.replaceChildren(...topo, ...avisos, desenho);
    else {
      area.replaceChildren(...topo, ...avisos, tabelaCruzada(dados, r.resumo, carregar, abrirRegistros));
      segundo.replaceChildren(desenho);
    }
  }

  // --- Tabela ----------------------------------------------------------------
  function barra() {
    const opcoes = (lista, vazia) => [el("option", { value: "" }, vazia), ...lista.map((c) => el("option", { value: c.chave }, c.tipo === "data" && vazia === "Não agrupar" ? `${c.rotulo} (mês)` : c.rotulo))];
    const agrupar = el("select", { "aria-label": "Agrupar por", onchange: () => { r.agrupar = agrupar.value || null; carregar(); } },
      ...opcoes(colunaveis.filter((c) => c.agrupavel), "Não agrupar"));
    agrupar.value = r.agrupar || "";
    const o = r.ordem[0];
    const ordenar = el("select", { "aria-label": "Ordenar por", onchange: () => { r.ordem = ordenar.value ? [{ campo: ordenar.value, desc: false }] : []; carregar(); } },
      ...opcoes(colunaveis, "Sem ordem"));
    ordenar.value = o?.campo || "";
    return el("div", { class: "rm-barra" }, abas(), el("div", { class: "rm-ferramentas" },
      el("label", { class: "rl-agrupar" }, el("span", { class: "muted" }, "Agrupar"), agrupar),
      el("label", { class: "rl-agrupar" }, el("span", { class: "muted" }, "Ordenar"), ordenar),
      o ? el("button", { type: "button", class: "iconbtn", title: o.desc ? "Do maior para o menor" : "Do menor para o maior", "aria-label": o.desc ? "Ordem decrescente. Trocar" : "Ordem crescente. Trocar",
        html: icon(o.desc ? "down" : "up", 18), onclick: () => ordenarPor(o.campo) }) : null));
  }

  function ordenarPor(chave) {
    const atual = r.ordem[0];
    r.ordem = [{ campo: chave, desc: atual?.campo === chave ? !atual.desc : false }];
    carregar();
  }

  function cabecalho(c) {
    const o = r.ordem[0];
    const th = el("th", { class: c.tipo === "numero" ? "num" : null, draggable: "true", "aria-sort": o?.campo === c.chave ? (o.desc ? "descending" : "ascending") : null },
      el("button", { type: "button", class: "rm-th", title: "Clique para ordenar. Arraste para mudar de lugar.", onclick: () => ordenarPor(c.chave) },
        el("span", { class: "rm-ic rm-th-grip", html: icon("grip", 12) }), c.rotulo, o?.campo === c.chave ? el("span", { class: "rm-ic", html: icon(o.desc ? "down" : "up", 13) }) : null));
    th.addEventListener("dragstart", (e) => { e.dataTransfer.setData("text/x-campo", c.chave); e.dataTransfer.effectAllowed = "move"; });
    th.addEventListener("dragover", (e) => { if (e.dataTransfer.types.includes("text/x-campo")) { e.preventDefault(); th.classList.add("rm-alvo"); } });
    th.addEventListener("dragleave", () => th.classList.remove("rm-alvo"));
    th.addEventListener("drop", (e) => { e.preventDefault(); th.classList.remove("rm-alvo"); moverCampo(e.dataTransfer.getData("text/x-campo"), r.campos.indexOf(c.chave)); });
    return th;
  }

  /** Linha de grupo ou de total: o nome ocupa as colunas até a primeira soma. */
  function linhaDeSoma(classe, texto, extra, somas) {
    const cols = dados.colunas;
    const primeira = cols.findIndex((c, i) => i > 0 && somas[c.chave] !== undefined);
    const ate = primeira < 0 ? cols.length : primeira;
    const naPrimeira = somas[cols[0].chave];
    return el("tr", { class: classe }, el("td", { colspan: String(ate) }, texto, extra ? el("span", { class: "muted" }, ` · ${extra}`) : null, naPrimeira !== undefined ? ` · ${naPrimeira}` : null),
      ...cols.slice(ate).map((c) => el("td", { class: "num" }, somas[c.chave] ?? "")));
  }

  function linhasDaTabela(pagina, anterior) {
    const linhas = [];
    let grupo = anterior;
    for (const l of pagina.linhas) {
      const g = pagina.agrupar ? pagina.grupos[l.g] : null;
      if (g && (!grupo || grupo.nome !== g.nome || grupo.total !== g.total)) linhas.push(linhaDeSoma("rm-grupo-linha", g.nome, fmtNumero(g.total), g.somas));
      grupo = g || grupo;
      linhas.push(el("tr", {}, ...l.v.map((v, i) => {
        const c = pagina.colunas[i];
        const cor = c.situacao && COR_SITUACAO[v];
        const classes = [i === 0 ? "forte" : "", c.tipo === "numero" ? "num" : "", l.passou?.includes(i) ? "rm-passou" : ""].filter(Boolean).join(" ");
        return el("td", { class: classes || null, title: v.length > 40 ? v : null }, cor ? el("i", { class: "rm-ponto", style: `background:${cor}` }) : null, v);
      })));
    }
    return [linhas, grupo];
  }

  function desenharTabela() {
    const d = dados;
    const avisos = [voltarDoDetalhe(), ...desenharTopo(d)];
    if (!d.total) {
      area.replaceChildren(barra(), ...avisos, emptyState("relatorios", "Nada para mostrar", d.filtros.length ? "Nenhum registro atende a estes filtros." : "Ainda não há registros deste assunto."));
      return;
    }
    const corpo = el("tbody", {});
    let [linhas, ultimo] = linhasDaTabela(d, null);
    corpo.append(...linhas);
    let proximo = d.proximo;
    const rodape = el("div", { class: "rl-rodape rm-rodape" });
    const mostrarRodape = () => rodape.replaceChildren(...(proximo ? [
      el("span", {}, `Mostrando ${fmtNumero(proximo)} de ${fmtNumero(d.total)}. O arquivo exportado traz tudo.`),
      el("button", { type: "button", class: "btn text small", onclick: async (e) => {
        const botao = e.currentTarget;
        const meu = pedido;
        botao.disabled = true;
        try {
          const mais = await pedir(proximo);
          if (meu !== pedido) return;
          [linhas, ultimo] = linhasDaTabela(mais, ultimo);
          corpo.append(...linhas);
          proximo = mais.proximo;
          mostrarRodape();
        } catch (erro) { botao.disabled = false; mostrarErro(erro, "carregar mais linhas"); }
      } }, "Mostrar mais")] : []));
    mostrarRodape();
    area.replaceChildren(barra(), ...avisos, el("div", { class: "table-wrap rm-tabela-caixa" }, el("table", { class: "data ativos-tabela rl-tabela rm-tabela" },
      el("thead", {}, el("tr", {}, ...d.colunas.map(cabecalho))), corpo,
      el("tfoot", {}, linhaDeSoma("rm-total", `Total: ${fmtNumero(d.total)} ${d.unidade}`, "", d.totais)))), rodape);
  }

  const pedirResumo = () => api.request("POST", "/relatorios/montador/resumo", { body: { definicao: definicaoDe(r) }, enfileirar: false });
  const pedir = (inicio) => api.request("POST", "/relatorios/montador/consultar", { body: { definicao: definicaoDe(r), inicio }, enfileirar: false });

  async function carregar() {
    const meu = ++pedido;
    const lista = r.visao === "lista";
    if (!lista && !r.resumo) r.resumo = resumoInicial(colunaveis, r.agrupar);
    layout.classList.toggle("sem-campos", !lista);
    if (lista) segundo.hidden = true;
    desenharCampos();
    desenharSalvar();
    area.setAttribute("aria-busy", "true");
    if (!dados) area.replaceChildren(skeleton(6));
    try {
      const resposta = await (lista ? pedir(0) : pedirResumo());
      if (meu !== pedido) return;
      dados = resposta;
      if (lista) desenharTabela(); else desenharResumo();
    } catch (e) {
      if (meu !== pedido) return;
      dados = null;
      resumo.textContent = `Assunto: ${assunto.rotulo}`;
      segundo.hidden = true;
      area.replaceChildren(...(lista ? [barra(), voltarDoDetalhe()] : [el("div", { class: "rm-barra" }, abas()), controles(r.resumo, colunaveis, assunto.plural, r.visao === "grafico", carregar)]),
        el("p", { class: "text-error rm-falha" }, e.message),
        r.filtro.itens.length ? el("button", { type: "button", class: "btn outline small", onclick: () => editarFiltros() }, "Rever filtros") : "");
    } finally {
      if (meu === pedido) { area.removeAttribute("aria-busy"); btnExportar.disabled = !dados?.total; desenharChips(); }
    }
  }

  // --- Salvar, agendar e exportar -------------------------------------------
  function salvar(depois) {
    const atual = salvoAtual();
    const meu = atual?.meu;
    const campoNome = el("input", { type: "text", maxlength: "120", value: r.nome });
    const equipe = el("input", { type: "checkbox" });
    equipe.checked = !!(meu && atual.compartilhado);
    const gravar = async (close, comoNovo) => {
      if (!campoNome.value.trim()) { toast("Dê um nome ao relatório"); campoNome.focus(); return; }
      const corpo = { nome: campoNome.value.trim(), definicao: definicaoDe(r), compartilhado: equipe.checked };
      try {
        const s = comoNovo ? await api.post("/relatorios/montador/relatorios", corpo) : await api.put(`/relatorios/montador/relatorios/${atual.id}`, corpo);
        if (comoNovo) cat.relatorios.push(s); else Object.assign(atual, s);
        close();
        toast(comoNovo ? "Relatório salvo em Meus relatórios" : "Relatório atualizado");
        // O endereço passa a ser o do salvo: recarregar a página abre o mesmo relatório.
        const proprio = { ...structuredClone(definicaoDe(r)), nome: s.nome, salvoId: s.id };
        proprio.original = retrato(proprio);
        rascunhos.delete(endereco);
        rascunhos.set(`salvo=${s.id}`, proprio);
        if (`salvo=${s.id}` === endereco) renderMontador(root, cat, { salvo: s });
        else { history.replaceState(null, "", `#/relatorios?salvo=${s.id}`); renderMontador(root, cat, { salvo: s }); }
        depois?.(s);
      } catch (e) { mostrarErro(e, "salvar o relatório"); }
    };
    dialog({
      title: "Salvar relatório",
      body: el("div", {}, el("p", { class: "muted", style: "margin-top:0" }, "Guarda os campos, os filtros, a ordem, o resumo e o gráfico. Datas como “próximos 90 dias” são refeitas a cada uso."),
        el("div", { class: "field" }, el("label", {}, "Nome"), campoNome),
        el("label", { class: "rl-pop-opcao" }, equipe, "Compartilhar com a equipe (cada pessoa vê só o que já pode ver)")),
      actions: [{ label: "Cancelar", variant: "text" },
        meu ? { label: "Salvar como novo", variant: "outline", onClick: (c) => gravar(c, true) } : null,
        { label: "Salvar", variant: "filled", onClick: (c) => gravar(c, !meu) }].filter(Boolean),
    });
    campoNome.select();
  }

  const tituloAtual = () => r.nome.trim() || `Relatório de ${assunto.rotulo}`;
  /** O que o envio por e-mail precisa saber deste relatório. */
  function dadosDoEnvio(opcoes) {
    const s = salvoAtual()?.meu ? salvoAtual() : null;
    return { ag: s?.agenda, pedido: () => ({ nome: tituloAtual(), definicao: definicaoDe(r), opcoes: opcoes?.() || s?.agenda?.opcoes || null }),
      // A agenda repete o relatório salvo: o que mudou é salvo antes, com um nome.
      salvo: (depois) => { if (s && !mudou()) return depois(s); toast("Dê um nome ao relatório para agendar"); return salvar(depois); } };
  }
  const enviar = () => { if (dados?.total) janelaEnviar(cat, dadosDoEnvio()); else toast("Não há registros para enviar"); };

  function exportar() {
    let formato = "pdf";
    const escolha = (nomeOpcao, texto, ligado) => { const c = el("input", { type: "checkbox", name: nomeOpcao }); c.checked = ligado; return [c, el("label", { class: "rl-pop-opcao" }, c, texto)]; };
    const [total, linhaTotal] = escolha("total", "Totais em destaque", true);
    const [filtros, linhaFiltros] = escolha("filtros", "Filtros usados", true);
    const lista = r.visao === "lista";
    const [grafico, linhaGrafico] = escolha("grafico", "Gráfico", true);
    const [tabela, linhaTabela] = escolha("tabela", "Tabela", true);
    const [assinatura, linhaAssinatura] = escolha("assinatura", "Espaço para assinatura", false);
    const folha = el("select", {}, el("option", { value: "auto" }, "Automática"), el("option", { value: "retrato" }, "Em pé"), el("option", { value: "paisagem" }, "Deitada"));
    const quebrar = el("select", {}, el("option", { value: "" }, "Não"), el("option", { value: "1" }, `A cada grupo (${rotulo(r.agrupar)})`));
    const soPdf = el("div", {}, el("h3", { class: "rl-secao" }, "O que entra no PDF"), el("div", { class: "rm-duas" }, linhaTotal, !lista || r.agrupar ? linhaGrafico : null, lista ? null : linhaTabela, r.filtro.itens.length ? linhaFiltros : null, linhaAssinatura),
      el("div", { class: "rm-duas" }, el("div", { class: "field" }, el("label", {}, "Folha"), folha), lista && r.agrupar ? el("div", { class: "field" }, el("label", {}, "Começar outra página"), quebrar) : null));
    const explicacao = el("p", { class: "muted" });
    const titulo = tituloAtual();
    const opcoesPdf = () => ({ total: total.checked, filtros: filtros.checked, grafico: grafico.checked, tabela: tabela.checked,
      assinatura: assinatura.checked, folha: folha.value, quebrar: !!quebrar.value });
    const opcoes = () => ({ definicao: definicaoDe(r), titulo, ...opcoesPdf() });
    const semConteudo = () => !lista && !grafico.checked && !tabela.checked;
    const folhaPrevia = el("div", { class: "rm-previa-folha", "aria-live": "polite" });
    const notaPrevia = el("p", { class: "muted" });
    const previa = el("div", { class: "rm-previa" }, folhaPrevia, notaPrevia);
    let vez = 0, espera;
    /** A primeira página do PDF, refeita quando uma opção muda. */
    const verPrevia = async () => {
      const minha = ++vez;
      const avisar = (texto) => { folhaPrevia.replaceChildren(el("p", { class: "muted" }, texto)); notaPrevia.textContent = ""; };
      if (semConteudo()) { folhaPrevia.removeAttribute("aria-busy"); avisar("Marque o gráfico ou a tabela para ver a prévia."); return; }
      folhaPrevia.setAttribute("aria-busy", "true");
      if (!folhaPrevia.querySelector("img")) avisar("Montando a prévia…");
      try {
        const p = await api.request("POST", "/relatorios/montador/previa", { body: opcoes(), enfileirar: false });
        if (minha !== vez) return;
        const imagem = () => el("img", { src: p.imagem, alt: "Primeira página do PDF" });
        folhaPrevia.replaceChildren(el("button", { type: "button", "aria-label": "Ampliar a prévia", title: "Ampliar", onclick: () => {
          const { dlg } = dialog({ title: "Prévia do PDF", body: el("div", { class: "rm-previa-folha" }, imagem()), actions: [{ label: "Fechar", variant: "text" }] });
          dlg.classList.add("rm-ampliada");
        } }, imagem()));
        notaPrevia.textContent = !p.mais_paginas ? "Clique na folha para ampliar." : assinatura.checked ? "Esta é a primeira página. A assinatura sai na última." : "Esta é a primeira página. Clique nela para ampliar.";
      } catch (e) { if (minha === vez) avisar(e.message); }
      if (minha === vez) folhaPrevia.removeAttribute("aria-busy");
    };
    soPdf.addEventListener("change", () => { clearTimeout(espera); espera = setTimeout(verPrevia, 250); });
    const baixar = el("button", { type: "button", class: "btn filled" });
    const formatos = [["pdf", "PDF", "doc", ""], ["xlsx", "Excel", "grade", "Números e datas prontos para somar e filtrar, com as setas de filtro no topo."],
      ["csv", "CSV", "lista", "Texto simples, separado por ponto e vírgula. Bom para importar em outro sistema."]];
    const botoes = formatos.map(([f, texto, ic]) => el("button", { type: "button", html: `${icon(ic, 16)} ${texto}`, onclick: () => { formato = f; desenhar(); } }));
    let j;
    const desenhar = () => {
      const [, texto, , ajuda] = formatos.find(([f]) => f === formato);
      botoes.forEach((b, i) => b.setAttribute("aria-pressed", String(formatos[i][0] === formato)));
      soPdf.hidden = previa.hidden = formato !== "pdf";
      j?.dlg.classList.toggle("rm-exportar", formato === "pdf");
      explicacao.hidden = formato === "pdf";
      explicacao.textContent = ajuda;
      baixar.innerHTML = `${icon("download", 18)} Baixar ${texto}`;
    };
    const envio = formularioEnvio(cat, { ...dadosDoEnvio(opcoesPdf), formato: () => formato, aoTerminar: () => j.close() });
    envio.corpo.append(el("div", { class: "rm-envio-acao" }, envio.botao));
    // Ligar uma chave abre campos embaixo: o botão de enviar continua à vista.
    const mostrarBotao = () => envio.botao.scrollIntoView({ block: "nearest", behavior: "smooth" });
    const porEmail = el("div", { class: "rm-por-email", onchange: (e) => { if (e.target.role === "switch" && e.target.checked) mostrarBotao(); } }, chaveLiga("Enviar por e-mail", false, envio.corpo).elemento, envio.corpo);
    j = dialog({ title: "Exportar relatório", body: el("div", { class: "rm-exportar-corpo" }, el("div", {},
      el("p", { class: "muted", style: "margin-top:0" }, lista
        ? `${fmtNumero(dados.total)} ${dados.unidade}, com ${dados.colunas.length} ${dados.colunas.length === 1 ? "campo" : "campos"}.`
        : `${dados.grafico.titulo}, com ${fmtNumero(dados.total)} ${dados.unidade}.`),
      el("div", { class: "rm-seg", role: "group", "aria-label": "Formato" }, ...botoes), soPdf, explicacao, porEmail), previa),
    actions: [{ label: "Cancelar", variant: "text" }, { elemento: baixar }] });
    baixar.addEventListener("click", async () => {
      if (formato === "pdf" && semConteudo()) { toast("Marque o gráfico ou a tabela"); return; }
      baixar.disabled = true;
      baixar.textContent = "Gerando…";
      const ok = await download("/relatorios/montador/arquivo", nomeDeArquivo(titulo, formato), { ...opcoes(), formato });
      if (ok) { j.close(); toast("Arquivo baixado"); } else { baixar.disabled = false; desenhar(); }
    });
    desenhar();
    verPrevia();
  }

  desenharChips();
  carregar();
}
