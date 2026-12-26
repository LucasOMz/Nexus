/**
 * "Monte o seu bloco": a janela em que a pessoa escolhe o assunto, as condições,
 * a conta e o desenho, com a prévia ao lado usando os dados de verdade. Traz
 * também as receitas (blocos já montados, para começar) e as escolhas de aparência.
 *
 * @module views/montador
 */
import { api } from "../api.js";
import { FORMATOS, TAMANHOS, nomeDe, podeAgir, tamanhoPara } from "../blocos_inicio.js";
import { DIVISOES, mostraItens } from "../bloco_montado.js";
import { t } from "../idioma.js";
import { ASSUNTOS, COM_NUMERO, DINHEIRO, OPERADORES, PORCENTO, nomeDoCampo, nomeDoValor } from "../montador_nomes.js";
import { chaves, escolhas, janela, opcao, secao } from "../pecas_janela.js";
import { ROTULO_INVENTARIO, state } from "../state.js";
import { confirmSheet, el, icon } from "../ui.js";
import { usarDeNovo } from "./telas.js";

const ROTA = "/inicio/tela/montador";
const ESPERA_MS = 300;

let guardado = null; // { usuario, planta, assuntos }: o que a conta pode usar

export async function catalogo() {
  const chave = `${state.user?.id}/${state.plantaAtiva ?? ""}`;
  if (guardado?.chave !== chave) guardado = { chave, assuntos: new Map((await api.get(ROTA)).map(a => [a.assunto, { ...a, campos: new Map(a.campos.map(c => [c.campo, c])) }])) };
  return guardado.assuntos;
}

// ---------------------------------------------------------------------------
// Receitas
// ---------------------------------------------------------------------------
const cond = (campo, operador, extra = {}) => ({ campo, operador, valores: [], numero: null, ou: false, ...extra });
const RECEITAS = [
  { nome: t("Computadores para trocar"), sobre: t("Os que já têm mais de 4 anos"), icone: "notebook", tamanho: [4, 4], cor: "laranja", formato: "lista", inventario: "ti",
    montagem: { assunto: "equipamentos", condicoes: [cond("idade_anos", "maior_que", { numero: 4 })], medida: "idade_anos", colunas: ["modelo", "com_quem", "idade_anos"] } },
  { nome: t("Pouco espaço em disco"), sobre: t("Computadores com o disco quase cheio"), icone: "server", tamanho: [4, 4], cor: "vermelho", formato: "lista",
    montagem: { assunto: "equipamentos", condicoes: [cond("disco_uso", "maior_que", { numero: 80 })], medida: "disco_uso", colunas: ["modelo", "com_quem", "disco_uso"], aviso: 80, perigo: 90 } },
  { nome: t("Baterias fracas"), sobre: t("Notebooks com menos de 60% de saúde"), icone: "bateria", tamanho: [4, 4], cor: "laranja", formato: "lista",
    montagem: { assunto: "equipamentos", condicoes: [cond("bateria", "menor_que", { numero: 60 })], medida: "bateria", ordem: "menor", colunas: ["modelo", "com_quem", "bateria"], aviso: 60, perigo: 40, sentido: "abaixo" } },
  { nome: t("Toner baixo"), sobre: t("O que resta em cada impressora, do menor para o maior"), icone: "printerMonitor", tamanho: [4, 4], cor: "azul", formato: "lista",
    montagem: { assunto: "niveis_toner", condicoes: [cond("tipo_suprimento", "igual", { valores: ["toner", "tinta"] }), cond("percentual", "menor_que", { numero: 25 })], medida: "percentual", ordem: "menor",
      colunas: ["cor", "modelo", "departamento", "percentual"], aviso: 25, perigo: 10, sentido: "abaixo" } },
  { nome: t("Equipamentos que mais quebram"), sobre: t("Quantas manutenções cada um teve em 12 meses"), icone: "manutencoes", tamanho: [4, 4], cor: "vermelho", formato: "barras",
    montagem: { assunto: "manutencoes", separar: ["patrimonio"], data: "aberta_em", periodo: "12_meses" } },
  { nome: t("Gasto por fornecedor"), sobre: t("Manutenções deste ano"), icone: "wallet", tamanho: [4, 4], cor: "verde", formato: "colunas",
    montagem: { assunto: "manutencoes", calculo: "somar", medida: "custo", separar: ["fornecedor"], limite: 5, data: "aberta_em", periodo: "ano" } },
  { nome: t("Manutenções mês a mês"), sobre: t("Quais tipos de equipamento mais param"), icone: "graficos", tamanho: [8, 4], cor: "laranja", formato: "mapa",
    montagem: { assunto: "manutencoes", separar: ["categoria", "aberta_em"], limite: 5 } },
  { nome: t("Linhas pagas sem uso"), sobre: t("O que dá para cancelar"), icone: "chip", tamanho: [4, 4], cor: "roxo", formato: "lista",
    montagem: { assunto: "linhas", condicoes: [cond("situacao", "igual", { valores: ["sem_uso"] }), cond("valor_mensal", "maior_que", { numero: 0 })], medida: "valor_mensal", colunas: ["numero", "operadora", "plano", "valor_mensal"] } },
  { nome: t("Calendário de garantias"), sobre: t("O que vence em cada dia do mês"), icone: "calendario", tamanho: [6, 6], cor: "azul", formato: "calendario",
    montagem: { assunto: "equipamentos", data: "garantia", colunas: ["modelo", "fornecedor"] } },
  { nome: t("Pronto para entregar"), sobre: t("O que está no estoque, por categoria"), icone: "produtos", tamanho: [4, 4], cor: "verde", formato: "barras",
    montagem: { assunto: "equipamentos", condicoes: [cond("situacao", "igual", { valores: ["estoque"] })], separar: ["categoria"] } },
  { nome: t("Sem conferência há um ano"), sobre: t("Equipamentos que ninguém conferiu"), icone: "contagens", tamanho: [4, 2], cor: "laranja", formato: "numero",
    montagem: { assunto: "equipamentos", condicoes: [cond("conferido_em", "ha_mais_de", { numero: 365 })], aviso: 1 } },
  { nome: t("Situação por departamento"), sobre: t("Em uso, no estoque e parados"), icone: "building", tamanho: [6, 5], cor: "azul", formato: "empilhado",
    montagem: { assunto: "equipamentos", separar: ["departamento", "situacao"] } },
];

const camposDaReceita = (m) => [...(m.condicoes || []).map(c => c.campo), ...(m.separar || []), ...(m.colunas || []), m.medida, m.data].filter(Boolean);

/** Só as receitas que a conta consegue ver inteiras. */
export function receitasDisponiveis(assuntos) {
  return RECEITAS.filter(r => { const a = assuntos.get(r.montagem.assunto);
    return a && camposDaReceita(r.montagem).every(c => a.campos.has(c)) && (!r.inventario || state.inventariosPermitidos().includes(r.inventario)); });
}

export const daReceita = (r) => ({ nome: r.nome, largura: r.tamanho[0], altura: r.tamanho[1], aparencia: { cor: r.cor, icone: r.icone },
  opcoes: { formato: r.formato, ...(r.inventario ? { inventario: r.inventario } : {}), montagem: { ...NOVA, ...JSON.parse(JSON.stringify(r.montagem)) } } });

// ---------------------------------------------------------------------------
// Aparência
// ---------------------------------------------------------------------------
const CORES = { verde: t("Verde"), azul: t("Azul"), roxo: t("Roxo"), rosa: t("Rosa"), laranja: t("Laranja"), vermelho: t("Vermelho"), turquesa: t("Turquesa"), cinza: t("Cinza") };
const ICONES = ["ativos", "notebook", "tela", "server", "celular", "chip", "printerMonitor", "print", "software", "certificado", "produtos", "manutencoes", "loan", "calendario", "contagens", "wallet", "contract", "graficos",
  "building", "user", "alerta", "bell", "shield", "bateria", "star", "bandeira"];

/** As seções de aparência. `mudar(aparencia)` recebe o conjunto novo, ou `null` para o padrão. */
export function secoesDeAparencia(b, mudar) {
  const a = b.aparencia || {};
  const trocar = (chave, valor) => { const novo = { ...a, [chave]: valor }; for (const [k, v] of Object.entries(novo)) if (v == null || (Array.isArray(v) && !v.length)) delete novo[k]; mudar(Object.keys(novo).length ? novo : null); };
  const comTitulo = b.tipo !== "inventario";
  return [
    secao(t("Cor"), el("div", { class: "pz-opcoes" }, opcao(t("Do sistema"), !a.cor, () => trocar("cor", null)), ...Object.entries(CORES).map(([c, nome]) =>
      el("button", { type: "button", class: "pz-cor", "data-cor": c, "data-chave": `cor-${c}`, title: nome, "aria-label": nome, "aria-pressed": String(a.cor === c), onclick: () => trocar("cor", c) })))),
    comTitulo ? secao(t("Ícone"), el("div", { class: "pz-opcoes" }, opcao(t("Sem ícone"), !a.icone, () => trocar("icone", null)), ...ICONES.map((i, n) =>
      el("button", { type: "button", class: "pz-icone", "data-chave": `ic-${i}`, "aria-label": t("Ícone {n}", { n: n + 1 }), "aria-pressed": String(a.icone === i), onclick: () => trocar("icone", i), html: icon(i, 19) })))) : null,
    escolhas(t("Fundo"), [[undefined, t("Normal")], ["faixa", t("Faixa de cor")], ["colorido", t("Fundo colorido")], ["sem", t("Sem fundo")]], a.fundo, v => trocar("fundo", v)),
    escolhas(t("Tamanho do número"), [["pequeno", t("Pequeno")], [undefined, t("Médio")], ["grande", t("Grande")]], a.numero, v => trocar("numero", v)),
    escolhas(t("Espaço entre as linhas"), [["junto", t("Junto")], [undefined, t("Normal")], ["folgado", t("Folgado")]], a.espaco, v => trocar("espaco", v)),
    comTitulo ? chaves(t("O que aparece"), [["titulo", t("Título")], ["texto", t("Texto embaixo do número")], ["seta", t("Seta para abrir a tela")]], ["titulo", "texto", "seta"].filter(x => !a.esconder?.includes(x)),
      v => trocar("esconder", ["titulo", "texto", "seta"].filter(x => !v.includes(x)))) : null,
    b.aparencia ? el("button", { type: "button", class: "btn text pz-sozinho", onclick: () => mudar(null) }, t("Voltar à aparência do sistema")) : null,
  ].filter(Boolean);
}

// ---------------------------------------------------------------------------
// A janela
// ---------------------------------------------------------------------------
const NOVA = { condicoes: [], calculo: "contar", medida: null, conta: null, separar: [], limite: 10, ordem: "maior", data: null, periodo: null, comparar: null, colunas: [], meta: null, aviso: null, perigo: null, sentido: "acima", clicar: "ver" };
const DIVISAO_INICIAL = { equipamentos: "categoria", manutencoes: "fornecedor", emprestimos: "situacao", movimentacoes: "tipo", transferencias: "status", niveis_toner: "cor", leituras_contador: "lido_em",
  consumiveis: "categoria", linhas: "operadora", licencas: "programa", softwares_instalados: "programa", contratos: "fornecedor", contagens: "status", descartes: "motivo" };
const POR_TIPO = {
  opcao: ["igual", "diferente", "vazio", "preenchido"], texto: ["igual", "diferente", "contem", "vazio", "preenchido"], numero: ["maior_que", "menor_que", "igual", "diferente", "vazio", "preenchido"],
  sim_nao: ["sim", "nao"], passada: ["ultimos", "ha_mais_de", "este_mes", "este_ano", "vazio", "preenchido"], futura: ["proximos", "passou", "este_mes", "este_ano", "vazio", "preenchido"],
};
const NUMEROS_QUE_SEPARAM = ["memoria_gb", "dia_vencimento"];

const operadoresDe = (campo) => POR_TIPO[campo.tipo === "data" ? (campo.futura ? "futura" : "passada") : campo.tipo];
const comLista = (campo, c) => ["igual", "diferente"].includes(c.operador) && ["opcao", "texto"].includes(campo.tipo);
const pedeNumero = (campo, c) => COM_NUMERO.has(c.operador) || (campo.tipo === "numero" && ["igual", "diferente"].includes(c.operador));
const pronta = (campo, c) => (pedeNumero(campo, c) ? c.numero != null : comLista(campo, c) || c.operador === "contem" ? c.valores.length > 0 : true);

/**
 * `bloco`: o que será montado (ou mudado). `moldura`: desenha o bloco como na
 * tela. `buscar`: traz os dados. `aoSalvar(bloco)` recebe o bloco pronto.
 * `soNumero`: monta um número para o bloco "Vários números", sem escolher desenho.
 */
export async function abrirMontador({ bloco, ehNovo, moldura, buscar, aoSalvar, soNumero = false }) {
  const assuntos = await catalogo();
  const b = JSON.parse(JSON.stringify(bloco));
  let m, condicoes, parte = "conteudo", dados = null, vez = 0, espera = 0;
  if (!b.opcoes.montagem) comecar(assuntos.has("equipamentos") ? "equipamentos" : [...assuntos.keys()][0]);
  b.opcoes.montagem = { ...NOVA, ...b.opcoes.montagem };
  const inicial = JSON.stringify(b);
  m = b.opcoes.montagem;
  condicoes = m.condicoes;
  const valoresDoCampo = new Map();

  const passos = el("div", { class: "pz-passos" });
  const previa = el("div", { class: "pz-previa-bloco", inert: true });
  const abas = el("div", { class: "pz-opcoes pz-abas" });
  const corpo = el("div", { class: "pz-montador-corpo" }, el("div", { class: "pz-previa" }, el("small", { class: "muted" }, t("Como vai ficar, com os seus dados")), previa), el("div", {}, abas, passos));
  const mudou = () => JSON.stringify({ ...b, opcoes: { ...b.opcoes, montagem: { ...m, condicoes } } }) !== inicial;
  const j = janela(soNumero ? (ehNovo ? t("Adicionar número") : t("Mudar o número")) : ehNovo ? t("Monte o seu bloco") : t("Mudar o bloco"), corpo, "pz-montador", [
    { label: t("Cancelar"), variant: "text", onClick: () => j.close() },
    { label: ehNovo && !soNumero ? t("Colocar na tela") : t("Pronto"), variant: "filled", onClick: () => { const pronto = montado(); j.fecharJa(); aoSalvar(pronto); } },
  ], { fixa: true, antesDeFechar: async () => !mudou() || confirmSheet(t("Sair sem guardar?"), t("O que você montou aqui será descartado."), { confirmLabel: t("Descartar"), cancelLabel: t("Continuar montando") }) });

  function comecar(assunto) {
    const a = assuntos.get(assunto), pede = DIVISAO_INICIAL[assunto];
    const paginas = assunto === "leituras_contador";
    b.opcoes = { formato: soNumero ? "numero" : paginas ? "linha" : "barras", ...(a.tem_inventario && b.opcoes.inventario ? { inventario: b.opcoes.inventario } : {}),
      montagem: { ...NOVA, condicoes: [], assunto, separar: soNumero ? [] : [a.campos.has(pede) ? pede : separaveis(a)[0]].filter(Boolean), ...(paginas ? { calculo: "somar", medida: "paginas_impressas" } : {}) } };
    m = b.opcoes.montagem;
    condicoes = m.condicoes;
  }

  /** O bloco sem as condições que ainda faltam preencher e sem o que o desenho não usa. */
  function montado() {
    const a = assuntos.get(m.assunto), f = b.opcoes.formato;
    const limpo = { ...m, condicoes: condicoes.filter(c => pronta(a.campos.get(c.campo), c)).map((c, i) => ({ ...c, ou: i > 0 && c.ou })) };
    if (limpo.conta && limpo.conta.campo == null && limpo.conta.numero == null) limpo.conta = null;
    if (!limpo.periodo) limpo.comparar = null;
    const { avisar, ...opcoes } = b.opcoes;
    const vigia = avisar && ["numero", "medidor"].includes(f) && (limpo.aviso != null || limpo.perigo != null);
    if (!limpo.periodo && f !== "calendario") limpo.data = null;
    if (f === "tabela" && !limpo.separar.length) limpo.calculo = "contar";
    return JSON.parse(JSON.stringify({ ...b, opcoes: { ...opcoes, ...(vigia ? { avisar } : {}), montagem: limpo } }));
  }

  // --- a prévia -------------------------------------------------------------
  function mostrarPrevia() {
    const no = moldura(montado(), dados);
    no.style.setProperty("--altura", `${b.altura * 78 - 14}px`);
    no.style.setProperty("--largura", `${Math.min(100, 100 * b.largura / 6)}%`);
    previa.replaceChildren(no);
  }
  function atualizar(buscarDeNovo = true) {
    montarPassos();
    mostrarPrevia();
    if (!buscarDeNovo) return;
    clearTimeout(espera);
    const minha = ++vez;
    espera = setTimeout(async () => {
      let r;
      try { r = (await buscar([montado()])).blocos[b.id]; } catch { r = { erro: true }; }
      if (minha !== vez || !corpo.isConnected) return;
      dados = r;
      mostrarPrevia();
    }, ESPERA_MS);
  }
  const mudar = (mudancas, buscarDeNovo = true) => { Object.assign(m, mudancas); atualizar(buscarDeNovo); };

  // --- escolhas que dependem umas das outras ----------------------------------
  function separaveis(a, formato = "") {
    return [...a.campos.values()].filter(c => (formato === "linha" ? c.tipo === "data" : c.tipo !== "numero" || NUMEROS_QUE_SEPARAM.includes(c.campo))).map(c => c.campo);
  }
  function trocarFormato(f) {
    const a = assuntos.get(m.assunto), pede = DIVISOES[f];
    const candidatos = separaveis(a, f);
    let separar = m.separar.filter(c => f !== "linha" || candidatos.includes(c));
    if (pede != null) {
      separar = separar.slice(0, pede);
      for (const c of [DIVISAO_INICIAL[m.assunto], "categoria", "situacao", "status", "planta", ...candidatos]) if (separar.length < pede && candidatos.includes(c) && !separar.includes(c)) separar.push(c);
    }
    // No mapa os meses ficam no topo, em ordem.
    if (f === "mapa" && a.campos.get(separar[0]).tipo === "data" && a.campos.get(separar[1]).tipo !== "data") separar.reverse();
    m.separar = separar;
    if (f === "calendario" && !m.data) m.data = (datas(a).find(c => c.futura) || datas(a)[0]).campo;
    if (f === "calendario") m.periodo = null;
    [b.largura, b.altura] = tamanhoPara(b, f);
    b.opcoes.formato = f;
    atualizar();
  }
  const datas = (a) => [...a.campos.values()].filter(c => c.tipo === "data");
  const formatosDe = (a) => Object.keys(DIVISOES).concat("tabela").filter(f => (f === "calendario" || f === "linha" ? datas(a).length : f !== "empilhado" && f !== "mapa" || separaveis(a).length > 1));

  // --- os passos --------------------------------------------------------------
  function montarPassos() {
    const foco = document.activeElement?.dataset?.chave, rolagem = passos.scrollTop, dlg = j.dlg.scrollTop;
    if (!soNumero) abas.replaceChildren(opcao(t("Conteúdo"), parte === "conteudo", () => { parte = "conteudo"; montarPassos(); }), opcao(t("Aparência"), parte === "aparencia", () => { parte = "aparencia"; montarPassos(); }));
    passos.replaceChildren(...(parte === "conteudo" ? conteudo() : [tamanho(), ...secoesDeAparencia(b, a => { if (a) b.aparencia = a; else delete b.aparencia; atualizar(false); })]).filter(Boolean));
    if (foco) j.dlg.querySelector(`[data-chave="${CSS.escape(foco)}"]`)?.focus({ preventScroll: true });
    passos.scrollTop = rolagem;
    j.dlg.scrollTop = dlg;
  }

  const selecionar = (chave, rotulo, pares, atual, ao) => el("select", { "data-chave": chave, "aria-label": rotulo, onchange: (e) => ao(e.target.value || null) },
    ...pares.map(([v, nome]) => el("option", { value: v ?? "", selected: (v ?? null) === (atual ?? null) }, nome)));
  const campoNumero = (chave, rotulo, atual, ao, sufixo = "") => el("label", { class: "pz-numero" }, rotulo ? el("span", {}, rotulo) : null, el("input", { type: "number", step: "any", "data-chave": chave, "aria-label": rotulo || t("Número"), value: atual ?? "",
    oninput: (e) => { clearTimeout(espera); const n = e.target.value === "" ? null : Number(e.target.value); if (!Number.isNaN(n)) ao(n); } }), sufixo ? el("span", {}, sufixo) : null);
  const nomes = (campos) => campos.map(c => [c, nomeDoCampo(c)]).sort((x, y) => x[1].localeCompare(y[1]));

  function conteudo() {
    const a = assuntos.get(m.assunto), f = b.opcoes.formato, itens = mostraItens(f, m);
    const invs = state.inventariosPermitidos();
    const numeros = [...a.campos.values()].filter(c => c.tipo === "numero").map(c => c.campo);
    return [
      passo(t("Sobre o quê"), el("div", { class: "pz-assuntos" }, ...[...assuntos.keys()].map(x => el("button", { type: "button", "data-chave": `as-${x}`, "aria-pressed": String(x === m.assunto),
        onclick: () => { if (x !== m.assunto) { comecar(x); atualizar(); } } }, el("span", { html: icon(ASSUNTOS[x][1], 19) }), ASSUNTOS[x][0]))),
      a.tem_inventario && invs.length > 1 ? el("div", { class: "pz-opcoes" }, opcao(t("Todos os inventários"), !b.opcoes.inventario, () => { delete b.opcoes.inventario; atualizar(); }),
        ...invs.map(i => opcao(ROTULO_INVENTARIO[i], b.opcoes.inventario === i, () => { b.opcoes.inventario = i; atualizar(); }))) : null),
      passo(t("Só os que têm"), ...condicoes.map((c, i) => linhaDaCondicao(a, c, i)), condicoes.length ? null : el("p", { class: "muted" }, t("Sem nenhuma condição, entram todos.")),
        condicoes.length < 8 ? el("button", { type: "button", class: "btn text pz-sozinho", "data-chave": "mais", onclick: () => { condicoes.push(nova(a)); atualizar(false); }, html: icon("add", 17) + " " + t("Adicionar condição") }) : null),
      soNumero ? null : passo(t("Como exibir"), el("div", { class: "pz-formatos" }, ...formatosDe(a).map(x => el("button", { type: "button", "data-chave": `f-${x}`, "aria-pressed": String(x === f), onclick: () => trocarFormato(x) }, desenhinho(x), FORMATOS[x])))),
      podeAgir(b) ? passo(t("Botões"), chaves("", [["agir", t("Resolver direto na lista")]], b.opcoes.agir ? ["agir"] : [], v => { if (v.length) b.opcoes.agir = true; else delete b.opcoes.agir; atualizar(false); }).querySelector(".pz-chaves")) : null,
      f === "calendario" ? passo(t("Qual data vai no calendário"), selecionar("data", t("Data"), nomes(datas(a).map(c => c.campo)), m.data, v => mudar({ data: v }))) : null,
      itens ? passo(t("O que mostrar de cada um"), oQueMostrar(a)) : passo(t("O que calcular"), ...calculo(a, numeros)),
      itens && f !== "calendario" && numeros.length ? passo(t("Ordenar por"), selecionar("ordenar", t("Ordenar por"), [[null, t("Automático")], ...nomes(numeros)], m.medida, v => mudar({ medida: v })), m.medida ? ordem() : null) : null,
      soNumero || (itens && f !== "tabela") ? null : passo(t("Separar por"), ...separar(a, f)),
      f === "calendario" ? null : passo(t("Período"), ...periodo(a, itens)),
      itens && !m.medida ? null : passo(t("Avisar com cor"), ...limites(itens)),
      soNumero || !["numero", "medidor"].includes(f) ? null : passo(t("Avisar no sino"), ...noSino()),
      itens ? null : passo(t("Ao clicar"), el("div", { class: "pz-opcoes" }, ...[["ver", t("Ver a lista aqui mesmo")], ["abrir", t("Abrir a tela do assunto")], ["nada", t("Nada")]].map(([v, nome]) => opcao(nome, m.clicar === v, () => mudar({ clicar: v }, false))))),
      passo(soNumero ? t("Nome do número") : t("Nome do bloco"), el("input", { type: "text", maxlength: 60, "data-chave": "nome", value: b.nome || "", placeholder: nomeDe({ ...b, nome: "" }), "aria-label": t("Nome do bloco"),
        oninput: (e) => { const nome = e.target.value.trim(); if (nome) b.nome = nome; else delete b.nome; mostrarPrevia(); } })),
      soNumero ? null : tamanho(),
      soNumero ? null : usarDeNovo(montado, nomeDe),
    ];
  }
  const passo = (titulo, ...conteudo) => { const s = secao(titulo, ...conteudo); s.classList.add("pz-passo"); return s; };

  function tamanho() {
    const s = secao(t("Tamanho"), el("div", { class: "pz-opcoes" }, ...Object.values(TAMANHOS).map(([nome, l, a]) => opcao(nome, b.largura === l && b.altura === a, () => { b.largura = l; b.altura = a; atualizar(false); }))));
    if (parte === "conteudo") s.classList.add("pz-passo");
    return s;
  }

  // --- condições --------------------------------------------------------------
  function nova(a) {
    const campo = ["situacao", "status", "categoria", ...a.campos.keys()].find(c => a.campos.has(c));
    return cond(campo, operadoresDe(a.campos.get(campo))[0]);
  }
  function linhaDaCondicao(a, c, i) {
    const campo = a.campos.get(c.campo);
    const trocar = (mudancas) => { Object.assign(c, mudancas); atualizar(); };
    return el("div", { class: "pz-condicao" },
      i ? selecionar(`e${i}`, t("Juntar com a de cima"), [["e", t("e")], ["ou", t("ou")]], c.ou ? "ou" : "e", v => trocar({ ou: v === "ou" })) : null,
      selecionar(`c${i}`, t("Campo"), nomes([...a.campos.keys()]), c.campo, v => trocar({ campo: v, operador: operadoresDe(a.campos.get(v))[0], valores: [], numero: null })),
      selecionar(`o${i}`, t("Comparação"), operadoresDe(campo).map(o => [o, OPERADORES[o]]), c.operador, v => trocar({ operador: v, ...(v === "contem" || c.operador === "contem" ? { valores: [] } : {}) })),
      pedeNumero(campo, c) ? campoNumero(`n${i}`, "", c.numero, n => { c.numero = n; atualizar(); }) : null,
      c.operador === "contem" ? el("input", { type: "text", maxlength: 160, "data-chave": `v${i}`, "aria-label": t("Texto"), value: c.valores[0] || "", oninput: (e) => { c.valores = e.target.value.trim() ? [e.target.value.trim()] : []; atualizar(); } }) : null,
      el("button", { type: "button", class: "pz-controle", title: t("Tirar condição"), "aria-label": t("Tirar condição"), onclick: () => { condicoes.splice(i, 1); atualizar(); }, html: icon("close", 16) }),
      comLista(campo, c) ? valores(campo, c, trocar) : null);
  }
  /** Marcar em vez de digitar: as opções vêm do que está cadastrado. */
  function valores(campo, c, trocar) {
    const alternar = (v) => trocar({ valores: c.valores.includes(v) ? c.valores.filter(x => x !== v) : [...c.valores, v].slice(0, 20) });
    if (campo.opcoes) return el("div", { class: "pz-opcoes pz-valores" }, ...campo.opcoes.map(v => opcao(nomeDoValor(c.campo, v), c.valores.includes(v), () => alternar(v))));
    const chave = `${m.assunto}/${c.campo}`, achados = valoresDoCampo.get(chave);
    if (!achados) {
      valoresDoCampo.set(chave, []);
      api.get(`${ROTA}/valores`, { assunto: m.assunto, campo: c.campo }).then(r => valoresDoCampo.set(chave, r), () => valoresDoCampo.delete(chave)).then(() => { if (corpo.isConnected && valoresDoCampo.has(chave)) montarPassos(); });
    }
    const restantes = (achados || []).filter(v => !c.valores.includes(v));
    return el("div", { class: "pz-opcoes pz-valores" }, ...c.valores.map(v => opcao(`${nomeDoValor(c.campo, v, campo.tipo)} ×`, true, () => alternar(v))),
      restantes.length || !c.valores.length ? selecionar(`l${condicoes.indexOf(c)}`, t("Escolher"), [[null, achados?.length === 0 ? t("Nada cadastrado") : t("Escolher…")], ...restantes.map(v => [v, nomeDoValor(c.campo, v, campo.tipo)])], null, v => v && alternar(v)) : null);
  }

  // --- conta, divisão, período e limites ----------------------------------------
  function oQueMostrar(a) {
    const marcadas = m.colunas.length ? m.colunas : a.colunas.filter(c => c !== "patrimonio");
    const s = chaves("", nomes([...a.campos.keys()].filter(c => c !== "patrimonio" || m.assunto === "softwares_instalados")), marcadas, v => { if (v.length && v.length <= 8) mudar({ colunas: v }); else montarPassos(); });
    return el("div", { class: "pz-rola pz-rola-solta" }, s.querySelector(".pz-chaves"));
  }
  function calculo(a, numeros) {
    const contas = [["contar", t("Quantidade")], ["porcentagem", t("Porcentagem")], ...(numeros.length ? [["somar", t("Soma")], ["media", t("Média")], ["maior", t("O maior")], ["menor", t("O menor")]] : [])];
    const comCampo = !["contar", "porcentagem"].includes(m.calculo);
    const preferido = numeros.find(c => DINHEIRO.has(c)) || numeros.find(c => PORCENTO.has(c)) || numeros[0];
    return [
      el("div", { class: "pz-opcoes" }, ...contas.map(([v, nome]) => opcao(nome, m.calculo === v, () => mudar({ calculo: v, medida: ["contar", "porcentagem"].includes(v) ? null : m.medida || preferido, conta: comCampo ? m.conta : null })))),
      m.calculo === "porcentagem" ? el("p", { class: "muted" }, t("De todos, quantos por cento atendem às condições acima.")) : null,
      comCampo ? el("div", { class: "pz-condicao" }, el("span", {}, t("de")), selecionar("medida", t("De qual número"), nomes(numeros), m.medida, v => mudar({ medida: v }))) : null,
      comCampo ? minhaConta(numeros) : null,
    ];
  }
  function minhaConta(numeros) {
    if (!m.conta) return el("button", { type: "button", class: "btn text pz-sozinho", "data-chave": "conta", onclick: () => mudar({ conta: { operador: "vezes", campo: null, numero: null } }, false), html: icon("add", 17) + " " + t("Fazer uma conta com este número") });
    const c = m.conta;
    return el("div", { class: "pz-condicao" },
      selecionar("co", t("Conta"), [["mais", "+"], ["menos", "−"], ["vezes", "×"], ["dividido", "÷"]], c.operador, v => mudar({ conta: { ...c, operador: v } })),
      selecionar("cc", t("Com o quê"), [[null, t("um número")], ...nomes(numeros)], c.campo, v => mudar({ conta: { ...c, campo: v, numero: null } })),
      c.campo ? null : campoNumero("cn", "", c.numero, n => mudar({ conta: { ...c, numero: n } })),
      el("button", { type: "button", class: "pz-controle", title: t("Tirar a conta"), "aria-label": t("Tirar a conta"), onclick: () => mudar({ conta: null }), html: icon("close", 16) }));
  }
  function separar(a, f) {
    const pares = nomes(separaveis(a, f));
    const trocar = (i, v) => {
      const lista = [...m.separar];
      if (v) lista[i] = v; else lista.splice(i);
      m.separar = [...new Set(lista)];
      // A divisão manda no desenho: sem divisão é um número; com duas, empilha.
      const n = m.separar.length, certo = DIVISOES[f];
      if (f !== "tabela" && certo !== n) { const novo = n === 0 ? "numero" : n === 1 ? "barras" : "empilhado"; b.opcoes.formato = novo; [b.largura, b.altura] = tamanhoPara(b, novo); }
      atualizar();
    };
    const [x, y] = m.separar;
    const porMes = [x, y].some(c => a.campos.get(c)?.tipo === "data");
    return [
      el("div", { class: "pz-condicao" }, selecionar("s0", t("Separar por"), [[null, t("Não separar")], ...pares], x, v => trocar(0, v)),
        x && f !== "linha" ? el("span", {}, t("e depois por")) : null, x && f !== "linha" ? selecionar("s1", t("Separar também por"), [[null, t("Nada")], ...nomes(separaveis(a)).filter(([c]) => c !== x)], y, v => trocar(1, v)) : null),
      x ? el("div", { class: "pz-opcoes" }, el("span", { class: "muted" }, porMes ? t("Meses") : t("Mostrar")), ...(porMes ? [[3, "3"], [5, "6"], [10, "12"], [20, "24"]] : [[3, "3"], [5, "5"], [10, "10"], [20, "20"], [30, "30"]]).map(([v, nome]) => opcao(nome, m.limite === v, () => mudar({ limite: v })))) : null,
      x && !porMes ? ordem(true) : null,
    ];
  }
  const ordem = (comNome) => el("div", { class: "pz-opcoes" }, ...[["maior", t("Maior primeiro")], ["menor", t("Menor primeiro")], ...(comNome ? [["nome", t("Por nome")]] : [])].map(([v, nome]) => opcao(nome, m.ordem === v, () => mudar({ ordem: v }))));
  function periodo(a, itens) {
    const lista = datas(a).filter(c => !c.futura).map(c => c.campo);
    if (!lista.length) return [el("p", { class: "muted" }, t("Este assunto mostra sempre o momento atual."))];
    const data = lista.includes(m.data) ? m.data : null;
    return [
      el("div", { class: "pz-opcoes" }, ...[[null, t("Tudo")], ["mes", t("Este mês")], ["30_dias", t("30 dias")], ["ano", t("Este ano")], ["12_meses", t("12 meses")]].map(([v, nome]) =>
        opcao(nome, m.periodo === v, () => mudar({ periodo: v, data: v ? data || lista[0] : m.data, comparar: v ? m.comparar : null })))),
      m.periodo && lista.length > 1 ? el("div", { class: "pz-condicao" }, el("span", {}, t("pela")), selecionar("dp", t("Data"), nomes(lista), data, v => mudar({ data: v }))) : null,
      m.periodo && !itens ? el("div", { class: "pz-opcoes" }, el("span", { class: "muted" }, t("Comparar com")), ...[[null, t("Nada")], ["anterior", t("Período anterior")], ["ano_passado", t("Um ano antes")]].map(([v, nome]) => opcao(nome, m.comparar === v, () => mudar({ comparar: v })))) : null,
    ];
  }
  function limites(itens) {
    return [
      el("div", { class: "pz-opcoes" }, el("span", { class: "muted" }, t("Quando estiver")), ...[["acima", t("Acima de")], ["abaixo", t("Abaixo de")]].map(([v, nome]) => opcao(nome, m.sentido === v, () => mudar({ sentido: v }, false)))),
      el("div", { class: "pz-condicao" }, campoNumero("aviso", t("Amarelo"), m.aviso, n => mudar({ aviso: n == null ? null : Math.max(0, n) }, false)), campoNumero("perigo", t("Vermelho"), m.perigo, n => mudar({ perigo: n == null ? null : Math.max(0, n) }, false)),
        itens ? null : campoNumero("meta", t("Meta"), m.meta, n => mudar({ meta: n > 0 ? n : null }, false))),
    ];
  }

  /** O aviso vale para a cor: sem um limite preenchido, não há o que avisar. */
  function noSino() {
    const limite = m.aviso != null || m.perigo != null;
    return [limite ? chaves("", [["avisar", t("Quando passar do limite, avisar no sino")]], b.opcoes.avisar ? ["avisar"] : [], v => { if (v.length) b.opcoes.avisar = true; else delete b.opcoes.avisar; atualizar(false); }).querySelector(".pz-chaves")
      : el("p", { class: "muted" }, t("Preencha o amarelo ou o vermelho acima para poder receber o aviso."))];
  }

  atualizar();
}

/** O desenho pequeno de cada jeito de exibir. */
const TRACOS = {
  numero: '<text x="12" y="17" text-anchor="middle" font-size="14" font-weight="700" fill="currentColor" stroke="none">42</text>', medidor: '<path d="M3 18a9 9 0 0 1 18 0"/><path d="M12 18l4-6"/>',
  barras: '<path d="M4 6h15M4 12h10M4 18h6"/>', colunas: '<path d="M5 20v-8M12 20V5M19 20v-5"/>', empilhado: '<path d="M4 7h9m2 0h5M4 12h5m2 0h6M4 17h11m2 0h3"/>',
  rosca: '<circle cx="12" cy="12" r="7"/><path d="M12 5v0a7 7 0 0 1 7 7" stroke-width="4"/>', linha: '<path d="M3 17l5-6 5 3 8-9"/>', mapa: '<path d="M4 4h4v4H4zM10 4h4v4h-4zM16 4h4v4h-4zM4 10h4v4H4zM10 10h4v4h-4zM16 10h4v4h-4zM4 16h4v4H4zM10 16h4v4h-4zM16 16h4v4h-4z"/>',
  calendario: '<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M9 3v4M15 3v4"/>', lista: '<path d="M4 6h16M4 12h16M4 18h16"/>', tabela: '<rect x="3" y="5" width="18" height="14" rx="1"/><path d="M3 10h18M10 5v14"/>',
  cartoes: '<rect x="3" y="4" width="8" height="7" rx="1"/><rect x="13" y="4" width="8" height="7" rx="1"/><rect x="3" y="13" width="8" height="7" rx="1"/><rect x="13" y="13" width="8" height="7" rx="1"/>',
};
const desenhinho = (f) => el("span", { "aria-hidden": "true", html: `<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${TRACOS[f]}</svg>` });
