/**
 * A tela inicial montada por cada pessoa: a grade de blocos e o modo
 * "Personalizar" (arrastar, mudar o tamanho, configurar, adicionar e tirar).
 *
 * No computador a grade tem 12 colunas e os blocos ficam na ordem escolhida,
 * ocupando os espaços livres. No celular a ordem é a mesma, em uma ou duas colunas.
 *
 * @module views/tela_personalizada
 */
import { api } from "../api.js";
import { abrirMontador, catalogo, daReceita, receitasDisponiveis, secoesDeAparencia } from "./montador.js";
import { GRUPOS, SEPARAR, TAMANHOS, TIPOS, abrirDestino, camposDe, complementoDe, desenharConteudo, destinoDe, ehPequeno, formatoDe, nomeDe, nomeDoFormato, podeAgir, quaisDe, tamanhoPara } from "../blocos_inicio.js";
import { secoesLivres } from "./config_livres.js";
import { MODELOS, ROTA, blocosDaLista, copiaDoBloco, disponivel, doModelo, escolherTela, estaTela, gravarBlocos, inventarios, modelosDaConta, novo, podeUsar, telaAtual, tirarDaLista, usarDeNovo, usuario } from "./telas.js";
import { ctx } from "../context.js";
import { plural, t } from "../idioma.js";
import { chaves, escolhas, janela, opcao, secao } from "../pecas_janela.js";
import { ROTULO_INVENTARIO, state } from "../state.js";
import { confirmSheet, el, fmtDate, icon, mostrarErro, toast } from "../ui.js";

const ATUALIZAR_MS = 60000;
const MAXIMO = 40;
const ATALHOS_PADRAO = ["scanner", "manutencoes", "emprestimos", "relatorios"];
const LIMITES = [10, 15, 25];

let rascunho = null; // { usuario, tela, blocos }: sair no meio não perde a arrumação
const filtros = new Map(); // "usuário/tela" -> { departamento, periodo }: vale até sair do sistema

const copiar = (blocos) => JSON.parse(JSON.stringify(blocos));

export function emEdicao() {
  if (rascunho?.usuario !== usuario()) return false;
  escolherTela(rascunho.tela);
  return true;
}

// ---------------------------------------------------------------------------
// A tela pronta
// ---------------------------------------------------------------------------
const buscar = (blocos, filtro = {}) => api.request("POST", `${ROTA}/dados`, { body: { blocos, filtro }, enfileirar: false });

const PERIODOS = [["", t("Período de cada bloco")], ["mes", t("Este mês")], ["30_dias", t("Últimos 30 dias")], ["ano", t("Este ano")], ["12_meses", t("Últimos 12 meses")]];

/** O filtro geral: só aparece o que muda algum bloco desta tela. */
function filtroGeral(filtro, servem, departamentos, trocar) {
  const seletor = (chave, rotulo, pares) => el("select", { "data-chave": chave, "aria-label": rotulo, class: filtro[chave] ? "on" : null, onchange: (e) => trocar({ ...filtro, [chave]: e.target.value || undefined }) },
    ...pares.map(([v, nome]) => el("option", { value: v, selected: v === (filtro[chave] || "") }, nome)));
  const nomes = departamentos.includes(filtro.departamento) || !filtro.departamento ? departamentos : [filtro.departamento, ...departamentos];
  const partes = [servem.has("departamento") && nomes.length ? seletor("departamento", t("Departamento"), [["", t("Todos os departamentos")], ...nomes.map(n => [n, n])]) : null,
    servem.has("periodo") ? seletor("periodo", t("Período"), PERIODOS) : null].filter(Boolean);
  if (!partes.length) return [];
  return [el("span", {}, t("Filtrar tudo")), ...partes,
    Object.values(filtro).some(Boolean) ? el("button", { type: "button", class: "pz-controle", title: t("Limpar filtros"), "aria-label": t("Limpar filtros"), onclick: () => trocar({}), html: icon("close", 16) }) : null].filter(Boolean);
}

/** `faixa`: onde fica o filtro geral, ao lado das abas. */
export function montarTela(root, tela, { aoCarregar, faixa }) {
  const visiveis = tela.blocos.filter(podeUsar);
  if (!visiveis.length) {
    root.replaceChildren(el("div", { class: "card pz-vazia" }, el("b", {}, t("Sua tela está vazia")), el("p", {}, t("Toque em Personalizar para escolher o que ver aqui."))));
    return;
  }
  const chave = `${usuario()}/${tela.id}`;
  let dados = {}, aceitos = {}, vez = 0;
  const filtro = () => filtros.get(chave) || {};
  const grade = el("div", { class: "pz-grade" });
  const lugarDoFiltro = el("div", { class: "pz-filtro" });
  faixa.append(lugarDoFiltro);
  const desenhar = () => grade.replaceChildren(...visiveis.map(b => moldura(b, dados[b.id], null, { filtro: filtro(), aceita: aceitos[b.id], recarregar: () => carregar(true), aoMudarLista: (itens) => { b.opcoes.itens = itens; } })));
  root.replaceChildren(el("div", { class: "pz-tela" }, grade));
  desenhar();

  const trocarFiltro = (novo) => {
    filtros.set(chave, Object.fromEntries(Object.entries(novo).filter(([, v]) => v)));
    grade.setAttribute("aria-busy", "true");
    carregar(true);
  };
  /** `agora`: a pessoa mudou algo e espera ver, mesmo com o foco dentro de um bloco. */
  async function carregar(agora = false) {
    const minha = ++vez;
    try {
      const r = await buscar(visiveis, filtro());
      if (!grade.isConnected || minha !== vez) return;
      const rolagem = visiveis.map((b, i) => grade.children[i].querySelector(".pz-corpo").scrollTop);
      dados = r.blocos;
      aceitos = r.filtros;
      const foco = grade.contains(document.activeElement);
      // Quem está com o teclado dentro de um bloco não perde o lugar por causa da atualização.
      if (agora || !foco || !grade.dataset.pronta) desenhar();
      grade.dataset.pronta = "1";
      visiveis.forEach((b, i) => { grade.children[i].querySelector(".pz-corpo").scrollTop = rolagem[i]; });
      if (!lugarDoFiltro.contains(document.activeElement) || agora) {
        const eraFoco = lugarDoFiltro.contains(document.activeElement) && document.activeElement.dataset.chave;
        lugarDoFiltro.replaceChildren(...filtroGeral(filtro(), new Set(Object.values(aceitos).flat()), r.departamentos, trocarFiltro));
        if (eraFoco) lugarDoFiltro.querySelector(`[data-chave="${eraFoco}"]`)?.focus();
      }
      aoCarregar(r.planta);
    } catch (e) {
      if (!grade.isConnected || minha !== vez) return;
      if (agora) mostrarErro(e, t("atualizar a tela"));
      if (grade.dataset.pronta) return;
      dados = Object.fromEntries(visiveis.map(b => [b.id, { erro: true }]));
      desenhar();
    } finally { if (minha === vez) grade.removeAttribute("aria-busy"); }
  }
  carregar();
  const relogio = setInterval(() => {
    if (!grade.isConnected) clearInterval(relogio);
    else if (!document.hidden) carregar();
  }, ATUALIZAR_MS);
}

/** O filtro ligado que este bloco não tem como seguir: a pessoa precisa saber. */
function ignoraFiltro(b, dados, tela) {
  if (!tela?.filtro || !dados || dados.sem_acesso || dados.erro || TIPOS[b.tipo].livre || ["numeros", "atalhos"].includes(b.tipo)) return false;
  return Object.keys(tela.filtro).some(f => !tela.aceita?.includes(f));
}

/** `edicao`: `{ mover, tamanho, configurar, tirar }` põe os controles no lugar do link. `tela`: o filtro e como atualizar. */
export function moldura(b, dados, edicao = null, tela = undefined) {
  const cartao = b.tipo === "inventario" && dados && !dados.sem_acesso && !dados.erro;
  const nome = nomeDe(b);
  const complemento = complementoDe(b);
  const a = b.aparencia || {};
  const oculto = (parte) => !edicao && a.esconder?.includes(parte);
  const titulo = [a.icone ? el("span", { class: "pz-titulo-ic", "aria-hidden": "true", html: icon(a.icone, 18) }) : null, el("h2", {}, nome), complemento ? el("small", {}, complemento) : null];
  const destino = destinoDe(b);
  const controle = (icone, rotulo, acao, classe = "") => el("button", { type: "button", class: `pz-controle ${classe}`, title: rotulo, "aria-label": `${rotulo}: ${nome}`, onclick: acao, html: icon(icone, 17) });
  const cabeca = edicao
    ? el("header", { class: "pz-cabeca" },
      el("button", { type: "button", class: "pz-controle pz-alca", title: t("Arrastar"), "aria-label": t("Mover {nome}. Use as setas do teclado.", { nome }), onkeydown: (e) => edicao.mover(e), html: icon("grip", 18) }),
      ...titulo, controle("settings", t("Configurar"), edicao.configurar, "pz-engrenagem"), controle("close", t("Tirar da tela"), edicao.tirar))
    : cartao || b.tipo === "titulo" || oculto("titulo") ? null
      : el("header", { class: "pz-cabeca" }, ...titulo,
        destino && !oculto("seta") ? el("button", { type: "button", class: "pz-controle pz-link", title: t("Abrir {tela}", { tela: ctx.modulos[destino]?.rotulo || nome }), "aria-label": t("Abrir {tela}", { tela: ctx.modulos[destino]?.rotulo || nome }),
          onclick: () => abrirDestino(b), html: icon("abrir", 16) }) : null);
  const corpo = el("div", { class: "pz-corpo", inert: edicao ? true : null }, desenharConteudo(b, dados, tela));
  const semFiltro = ignoraFiltro(b, dados, tela) ? el("small", { class: "pz-sem-filtro", title: t("Este bloco não tem como seguir o filtro geral.") }, t("sem filtro")) : null;
  if (semFiltro) (cabeca?.querySelector("h2") || corpo.firstChild).after(semFiltro);
  const no = el("section", { class: `card pz-b pz-t-${b.tipo}` + (cartao && !edicao ? " pz-cartao" : "") + (ehPequeno(b) ? " pz-pequeno" : "") + (edicao ? " pz-editavel" : ""), "data-bloco": b.id, "aria-label": nome, "data-cor": a.cor, "data-fundo": a.fundo, "data-numero": a.numero, "data-espaco": a.espaco,
    "data-sem-texto": a.esconder?.includes("texto") ? "" : null }, cabeca, corpo,
    edicao ? el("button", { type: "button", class: "pz-canto", title: t("Mudar o tamanho"), "aria-label": t("Mudar o tamanho de {nome}. Use as setas do teclado.", { nome }), onkeydown: (e) => edicao.tamanho(e) }) : null);
  dimensionar(no, b);
  return no;
}

function dimensionar(no, b) {
  no.style.setProperty("--l", b.largura);
  no.style.setProperty("--a", b.altura);
  // Em telas médias a grade tem 6 colunas: um terço vira metade; o resto, a linha toda.
  no.style.setProperty("--m", b.largura <= 4 ? 3 : 6);
}

// ---------------------------------------------------------------------------
// Personalizar
// ---------------------------------------------------------------------------
export function personalizar(root, { aoCarregar, aoSair, aba = "" }) {
  if (!emEdicao()) rascunho = { usuario: usuario(), tela: telaAtual().id, blocos: copiar(telaAtual().blocos || doModelo("padrao")) };
  const blocos = rascunho.blocos;
  let dados = {};
  const grade = el("div", { class: "pz-grade pz-edita" });
  const botao = (icone, rotulo, acao, classe = "outline") => el("button", { type: "button", class: `btn ${classe}`, onclick: acao, html: icon(icone, 17) + " " + rotulo });
  const concluir = botao("check", t("Concluir"), salvar, "filled");
  root.replaceChildren(el("div", { class: "pz-tela" },
    el("div", { class: "card pz-barra" },
      el("div", {}, el("b", {}, t("Personalizando a sua tela")), el("p", {}, t("Arraste para mudar de lugar. Puxe o canto para mudar o tamanho.")),
        el("p", { class: "pz-toque" }, t("Arraste pelos pontinhos para mudar de lugar. O tamanho fica na engrenagem."))),
      botao("add", t("Adicionar bloco"), () => adicionar()), botao("grade", t("Modelos"), modelos), botao("tela", t("Esta tela"), () => estaTela(rascunho.tela, { aoSair: sair })),
      el("button", { type: "button", class: "btn text", onclick: cancelar }, t("Cancelar")), concluir),
    grade));
  desenhar();
  carregar(blocos);
  ligarArrastar();
  if (aba) adicionar(aba);

  function desenhar() {
    grade.replaceChildren(...blocos.map(b => moldura(b, dados[b.id], {
      mover: (e) => teclaMover(e, b), tamanho: (e) => teclaTamanho(e, b), configurar: () => configurar(b), tirar: () => tirar(b) })));
    if (!blocos.length) grade.append(el("button", { type: "button", class: "pz-vaga", onclick: () => adicionar() }, t("Adicionar bloco")));
  }

  const noDe = (b) => grade.querySelector(`[data-bloco="${b.id}"]`);
  function redesenhar(b) {
    noDe(b)?.replaceWith(moldura(b, dados[b.id], { mover: (e) => teclaMover(e, b), tamanho: (e) => teclaTamanho(e, b), configurar: () => configurar(b), tirar: () => tirar(b) }));
  }

  async function carregar(quais) {
    if (!quais.length) return;
    const pedido = copiar(quais);
    try {
      const r = await buscar(pedido);
      // A opção pode ter mudado de novo enquanto a resposta vinha.
      for (const p of pedido) {
        const atual = blocos.find(b => b.id === p.id);
        if (atual && JSON.stringify(atual.opcoes) === JSON.stringify(p.opcoes)) dados[p.id] = r.blocos[p.id];
      }
      if (!grade.isConnected) return;
      aoCarregar(r.planta);
    } catch {
      for (const p of pedido) dados[p.id] ||= { erro: true };
    }
    if (grade.isConnected && !grade.querySelector(".pz-arrastando")) for (const p of pedido) { const b = blocos.find(x => x.id === p.id); if (b) redesenhar(b); }
  }

  function sair() {
    rascunho = null;
    document.removeEventListener("keydown", teclaSair);
    aoSair();
  }
  function teclaSair(e) {
    if (!grade.isConnected) document.removeEventListener("keydown", teclaSair);
    else if (e.key === "Escape" && !document.querySelector(".overlay, dialog[open]")) cancelar();
  }
  document.addEventListener("keydown", teclaSair);

  async function salvar() {
    concluir.disabled = true;
    try {
      await gravarBlocos(rascunho.tela, blocos);
      toast(t("Sua tela foi salva"));
      sair();
    } catch (e) { mostrarErro(e, t("salvar a sua tela")); }
    finally { concluir.disabled = false; }
  }

  async function cancelar() {
    const mudou = JSON.stringify(semId(blocos)) !== JSON.stringify(semId(telaAtual().blocos || doModelo("padrao")));
    if (mudou && !await confirmSheet(t("Sair sem salvar?"), t("As mudanças que você fez nesta tela serão descartadas."), { confirmLabel: t("Descartar"), cancelLabel: t("Continuar editando") })) return;
    sair();
  }

  function tirar(b) {
    const onde = blocos.indexOf(b);
    blocos.splice(onde, 1);
    desenhar();
    toast(t("“{nome}” saiu da tela", { nome: nomeDe(b) }), t("Desfazer"), () => { if (!grade.isConnected) return; blocos.splice(Math.min(onde, blocos.length), 0, b); desenhar(); });
  }

  // --- mover e mudar o tamanho ----------------------------------------------
  function teclaMover(e, b) {
    const passo = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key];
    if (!passo) return;
    e.preventDefault();
    const de = blocos.indexOf(b), para = de + passo;
    if (para < 0 || para >= blocos.length) return;
    blocos.splice(para, 0, ...blocos.splice(de, 1));
    desenhar();
    noDe(b).querySelector(".pz-alca").focus();
    noDe(b).scrollIntoView({ block: "nearest" });
  }

  function mudarTamanho(b, largura, altura) {
    b.largura = Math.min(12, Math.max(2, largura));
    b.altura = Math.min(12, Math.max(TIPOS[b.tipo].minimo || 2, altura));
    const no = noDe(b);
    dimensionar(no, b);
    no.classList.toggle("pz-pequeno", ehPequeno(b));
  }

  function teclaTamanho(e, b) {
    const [l, a] = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key] || [];
    if (l === undefined) return;
    e.preventDefault();
    mudarTamanho(b, b.largura + l, b.altura + a);
  }

  function ligarArrastar() {
    grade.addEventListener("pointerdown", (e) => {
      const no = e.target.closest(".pz-b");
      if (!no || e.button) return;
      const b = blocos.find(x => x.id === no.dataset.bloco);
      if (e.target.closest(".pz-canto")) puxar(e, no, b);
      // No toque, só a alça arrasta: o resto do bloco continua rolando a página.
      else if (e.target.closest(".pz-alca") || (e.pointerType === "mouse" && !e.target.closest("button"))) arrastar(e, no, b);
    });
  }

  /** Acompanha o ponteiro até soltar. As duas ações usam o mesmo ciclo. */
  function acompanhar(e, mover, soltar) {
    const id = e.pointerId;
    const aoMover = (ev) => { if (ev.pointerId === id) { ev.preventDefault(); mover(ev); } };
    const aoSoltar = (ev) => {
      if (ev.pointerId !== id) return;
      for (const [tipo, f] of escutas) window.removeEventListener(tipo, f);
      soltar();
    };
    const escutas = [["pointermove", aoMover], ["pointerup", aoSoltar], ["pointercancel", aoSoltar]];
    for (const [tipo, f] of escutas) window.addEventListener(tipo, f, { passive: false });
  }

  function puxar(e, no, b) {
    e.preventDefault();
    const estilo = getComputedStyle(grade);
    const vao = parseFloat(estilo.columnGap), linha = parseFloat(estilo.gridAutoRows) + parseFloat(estilo.rowGap);
    const coluna = (grade.clientWidth + vao) / 12;
    const { x, y } = { x: e.clientX, y: e.clientY + window.scrollY };
    const [largura, altura] = [b.largura, b.altura];
    no.classList.add("pz-puxando");
    acompanhar(e, (ev) => mudarTamanho(b, largura + Math.round((ev.clientX - x) / coluna), altura + Math.round((ev.clientY + window.scrollY - y) / linha)),
      () => { no.classList.remove("pz-puxando"); redesenhar(b); });
  }

  function arrastar(e, no, b) {
    e.preventDefault();
    const inicio = { x: e.clientX, y: e.clientY };
    const caixa = no.getBoundingClientRect();
    let copia = null, ultimo = null, espera = 0, quadro = 0, ponto = inicio;
    const ordem = [...blocos];

    const posicionar = () => { copia.style.transform = `translate(${ponto.x - inicio.x}px, ${ponto.y - inicio.y}px)`; };
    const aplicarOrdem = () => ordem.forEach((x, i) => { noDe(x).style.order = i; });
    const rolar = () => {
      const margem = 70;
      const passo = ponto.y < margem ? -12 : ponto.y > window.innerHeight - margem ? 12 : 0;
      if (passo) { window.scrollBy(0, passo); trocar(); }
      quadro = requestAnimationFrame(rolar);
    };
    const comecar = () => {
      copia = no.cloneNode(true);
      copia.className += " pz-voando";
      Object.assign(copia.style, { left: `${caixa.left}px`, top: `${caixa.top}px`, width: `${caixa.width}px`, height: `${caixa.height}px` });
      document.body.append(copia);
      no.classList.add("pz-arrastando");
      no.dataset.solte = t("Solte aqui");
      aplicarOrdem();
      quadro = requestAnimationFrame(rolar);
    };
    /** Troca de lugar com o bloco sob o ponteiro, uma vez por entrada nele. */
    const trocar = () => {
      const alvo = document.elementsFromPoint(ponto.x, ponto.y).map(n => n.closest?.(".pz-b:not(.pz-voando)")).find(Boolean);
      if (!alvo || alvo === no) { ultimo = null; return; }
      if (alvo === ultimo || performance.now() < espera) return;
      ultimo = alvo;
      espera = performance.now() + 180;
      const de = ordem.indexOf(b), para = ordem.findIndex(x => x.id === alvo.dataset.bloco);
      if (para < 0) return;
      const antes = new Map([...grade.children].map(n => [n, n.getBoundingClientRect()]));
      ordem.splice(para, 0, ...ordem.splice(de, 1));
      aplicarOrdem();
      if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      for (const [n, r] of antes) {
        const agora = n.getBoundingClientRect();
        if (n !== no && (agora.left !== r.left || agora.top !== r.top)) n.animate([{ transform: `translate(${r.left - agora.left}px, ${r.top - agora.top}px)` }, { transform: "none" }], { duration: 170, easing: "ease-out" });
      }
    };
    acompanhar(e, (ev) => {
      ponto = { x: ev.clientX, y: ev.clientY };
      if (!copia && Math.hypot(ponto.x - inicio.x, ponto.y - inicio.y) < 5) return;
      if (!copia) comecar();
      posicionar();
      trocar();
    }, () => {
      cancelAnimationFrame(quadro);
      if (!copia) return;
      copia.remove();
      blocos.splice(0, blocos.length, ...ordem);
      if (grade.isConnected) desenhar();
    });
  }

  // --- adicionar, modelos e configurar --------------------------------------
  function adicionar(inicio = "") {
    if (blocos.length >= MAXIMO) { toast(t("O limite é de {n} blocos por tela.", { n: MAXIMO })); return; }
    const tipos = Object.keys(TIPOS).filter(c => c !== "montado" && disponivel(c));
    let grupo = "", receitas = [], aba = blocosDaLista(inicio).length ? inicio : "prontos";
    const lista = el("div", { class: "pz-catalogo" });
    const filtros = el("div", { class: "pz-opcoes" });
    const abas = el("div", { class: "pz-opcoes pz-abas" });
    const montar = disponivel("montado") ? el("button", { type: "button", class: "pz-montar", onclick: () => { j.close(); montarNovo(); } },
      el("span", { class: "pz-item-ic", html: icon(TIPOS.montado.icone, 26) }), el("span", {}, el("b", {}, t("Monte o seu bloco")), el("small", {}, t("Você escolhe o assunto, as condições, a conta e o desenho"))), el("span", { html: icon("setaDir", 20) })) : null;
    const j = janela(t("Adicionar bloco"), el("div", {}, montar, abas, filtros, lista), "pz-larga");
    if (montar) catalogo().then(c => { receitas = receitasDisponiveis(c); if (j.overlay.isConnected) mostrar(); }, () => {});
    const mostrar = () => {
      const partes = [["prontos", t("Prontos")], receitas.length ? ["receitas", t("Receitas")] : null, ...[["guardados", t("Guardados")], ["recebidos", t("Enviados para mim")]].filter(([c]) => blocosDaLista(c).length)].filter(Boolean);
      if (!partes.some(([c]) => c === aba) && aba !== "receitas") aba = "prontos";
      abas.replaceChildren(...(partes.length > 1 ? partes.map(([c, nome]) => opcao(nome, c === aba, () => { aba = c; mostrar(); })) : []));
      if (aba === "guardados" || aba === "recebidos") {
        filtros.replaceChildren();
        lista.replaceChildren(...blocosDaLista(aba).map(doGuardado));
        return;
      }
      if (aba === "receitas") {
        filtros.replaceChildren(el("p", { class: "muted" }, t("Blocos já montados para começar. Depois de colocar, mude o que quiser na engrenagem.")));
        lista.replaceChildren(...receitas.map(r => el("button", { type: "button", class: "pz-item", "data-cor": r.cor, onclick: () => { j.close(); colocar(comId(daReceita(r))); } },
          el("span", { class: "pz-item-ic", html: icon(r.icone, 24) }), el("b", {}, r.nome), el("small", {}, r.sobre))));
        return;
      }
      const grupos = Object.entries(GRUPOS).filter(([g]) => tipos.some(c => TIPOS[c].grupo === g));
      filtros.replaceChildren(...[["", t("Todos")], ...grupos].map(([g, nome]) => opcao(nome, g === grupo, () => { grupo = g; mostrar(); })));
      lista.replaceChildren(...tipos.filter(c => !grupo || TIPOS[c].grupo === grupo).map(c => {
        const ja = blocos.filter(b => b.tipo === c).length;
        return el("button", { type: "button", class: "pz-item", onclick: () => incluir(c) },
          el("span", { class: "pz-item-ic", html: icon(TIPOS[c].icone, 24) }), el("b", {}, TIPOS[c].nome), el("small", {}, TIPOS[c].sobre),
          ja ? el("em", {}, plural(ja, "{n} na tela", "{n} na tela")) : null);
      }));
    };
    const doGuardado = (g) => {
      const def = TIPOS[g.bloco.tipo], pode = podeUsar(g.bloco);
      const tirar = async () => { try { await tirarDaLista(aba, g.id); if (j.overlay.isConnected) mostrar(); } catch (e) { mostrarErro(e, t("tirar o bloco")); } };
      return el("div", { class: "pz-guardado" },
        el("button", { type: "button", class: "pz-item", "data-cor": g.bloco.aparencia?.cor, disabled: !pode, onclick: () => { j.close(); colocar(copiaDoBloco(g.bloco)); } },
          el("span", { class: "pz-item-ic", html: icon(g.bloco.aparencia?.icone || def.icone, 24) }), el("b", {}, g.nome),
          el("small", {}, !pode ? t("Sua conta não tem acesso a esta informação.") : aba === "recebidos" ? t("De {nome} em {data}", { nome: g.de || "—", data: fmtDate(g.em) }) : def.nome)),
        el("button", { type: "button", class: "pz-controle", title: t("Tirar da lista"), "aria-label": `${t("Tirar da lista")}: ${g.nome}`, onclick: tirar, html: icon("trash", 16) }));
    };
    const incluir = (tipo) => {
      const opcoes = {};
      if (tipo === "inventario") opcoes.inventario = inventarios().find(d => !blocos.some(b => b.tipo === tipo && b.opcoes.inventario === d)) || inventarios()[0];
      if (tipo === "atalhos") opcoes.atalhos = ATALHOS_PADRAO.filter(c => state.podeModulo(c));
      const b = novo(tipo, 0, 0, opcoes);
      j.close();
      colocar(b);
      configurar(b);
    };
    mostrar();
  }

  function colocar(b) {
    blocos.push(b);
    desenhar();
    carregar([b]);
    noDe(b).scrollIntoView({ block: "center", behavior: "smooth" });
  }

  const comId = (b) => ({ ...novo("montado"), ...b });
  const montador = (bloco, ehNovo, aoSalvar) => abrirMontador({ bloco, ehNovo, aoSalvar, buscar, moldura }).catch(e => mostrarErro(e, t("abrir o montador")));
  /** Um dos "Vários números" passa pelo mesmo montador; depois a janela do bloco volta. */
  function montarNumero(b, i) {
    const atual = b.opcoes.numeros?.[i];
    const bloco = { ...novo("montado", 3, 2, atual ? { formato: "numero", montagem: atual.montagem, ...(atual.inventario ? { inventario: atual.inventario } : {}) } : {}), ...(atual?.nome ? { nome: atual.nome } : {}) };
    abrirMontador({ bloco, ehNovo: !atual, soNumero: true, buscar, moldura, aoSalvar: ({ nome, opcoes: { montagem, inventario } }) => {
      const numeros = [...(b.opcoes.numeros || [])];
      numeros[i] = { montagem, ...(nome ? { nome } : {}), ...(inventario ? { inventario } : {}) };
      b.opcoes.numeros = numeros;
      delete dados[b.id];
      redesenhar(b);
      carregar([b]);
      configurar(b);
    } }).catch(e => mostrarErro(e, t("abrir o montador")));
  }
  const montarNovo = () => montador(novo("montado"), true, colocar);

  function mudarMontado(b) {
    montador(b, false, (pronto) => {
      const onde = blocos.findIndex(x => x.id === b.id);
      if (onde < 0) return;
      blocos[onde] = pronto;
      delete dados[b.id];
      desenhar();
      carregar([pronto]);
    });
  }

  function modelos() {
    const chaves = modelosDaConta();
    const j = janela(t("Começar por um modelo"), el("div", {}, el("p", { class: "muted" }, t("Escolha um e depois mude o que quiser. Ele entra no lugar dos blocos atuais.")),
      el("div", { class: "pz-modelos" }, ...chaves.map(c => el("button", { type: "button", class: "pz-modelo", onclick: () => {
        blocos.splice(0, blocos.length, ...doModelo(c));
        dados = {};
        j.close();
        desenhar();
        carregar(blocos);
      } }, el("span", { class: "pz-esquema", "aria-hidden": "true" }, ...doModelo(c).map(b => el("i", { style: `grid-column:span ${b.largura};grid-row:span ${b.altura}` }))),
      el("b", {}, MODELOS[c][0]), el("small", {}, MODELOS[c][1]))))), "pz-larga");
  }

  function configurar(b) {
    if (b.tipo === "montado") { mudarMontado(b); return; }
    const def = TIPOS[b.tipo];
    const corpo = el("div", { class: "pz-config" });
    const { close } = janela(t("Configurar bloco"), corpo, "pz-lado", [
      { label: t("Tirar da tela"), variant: "text", onClick: (fechar) => { fechar(); tirar(b); } }, { label: t("Pronto"), variant: "filled" }]);
    noDe(b)?.classList.add("pz-escolhido");
    const pede = def.pede;
    let opcoesDeItem = null, parte = "conteudo";
    const livres = { mudar: (m) => mudar(m, !def.livre), montarNumero: (i) => { close(); montarNumero(b, i); },
      escrever: (m) => { for (const [k, v] of Object.entries(m)) if (v == null) delete b.opcoes[k]; else b.opcoes[k] = v; redesenhar(b); noDe(b)?.classList.add("pz-escolhido"); } };

    const mudar = (mudancas, buscarDeNovo = true) => {
      for (const [k, v] of Object.entries(mudancas)) if (v == null) delete b.opcoes[k]; else b.opcoes[k] = v;
      redesenhar(b);
      noDe(b)?.classList.add("pz-escolhido");
      montar();
      // Só o equipamento escolhido aparece na própria janela, e o nome dele vem com a resposta.
      if (buscarDeNovo) carregar([b]).then(() => { if (b.tipo === "equipamento" && corpo.isConnected) montar(); });
    };
    const trocarFormato = (v) => {
      if (v === formatoDe(b)) return;
      mudarTamanho(b, ...tamanhoPara(b, v));
      mudar({ formato: v });
    };
    function montar() {
      const foco = document.activeElement?.dataset?.chave;
      const rolagem = corpo.closest(".dialog")?.scrollTop;
      const o = b.opcoes, formato = formatoDe(b);
      const invs = inventarios().map(d => [d, ROTULO_INVENTARIO[d]]);
      const abas = el("div", { class: "pz-opcoes pz-abas" }, ...[["conteudo", t("Conteúdo")], ["aparencia", t("Aparência")]].map(([p, nome]) => opcao(nome, p === parte, () => { parte = p; montar(); })));
      const jeito = (a) => { if (a) b.aparencia = a; else delete b.aparencia; redesenhar(b); noDe(b)?.classList.add("pz-escolhido"); montar(); };
      corpo.replaceChildren(...parte === "aparencia" ? [abas, ...secoesDeAparencia(b, jeito)] : [abas,
        el("p", { class: "pz-tipo" }, el("span", { html: icon(def.icone, 20) }), el("span", {}, el("b", {}, def.nome), el("small", {}, def.sobre))),
        pede.includes("inventario") && invs.length > 1 ? escolhas(t("De qual inventário"), def.obrigatorio ? invs : [[undefined, t("Todos")], ...invs], o.inventario, v => mudar({ inventario: v })) : null,
        def.formatos ? escolhas(t("Como exibir"), def.formatos.map(f => [f, nomeDoFormato(b.tipo, f)]), formato, trocarFormato) : null,
        pede.includes("separar") && formato !== "numero" ? escolhas(t("Separar por"), Object.entries(SEPARAR), o.separar || "inventario", v => mudar({ separar: v })) : null,
        pede.includes("dias") ? escolhas(t("Prazo"), [30, 60, 90].map(n => [n, t("{n} dias", { n })]), o.dias || def.dias, v => mudar({ dias: v })) : null,
        pede.includes("meses") && formato !== "numero" ? escolhas(t("Período"), [6, 12].map(n => [n, t("{n} meses", { n })]), o.meses || 6, v => mudar({ meses: v })) : null,
        pede.includes("um") ? escolherUm(o) : null,
        ...secoesDeItens(o, formato),
        pede.includes("atalhos") ? chaves(t("Quais atalhos"), Object.entries(ctx.modulos).filter(([c]) => state.podeModulo(c)).map(([c, m]) => [c, m.rotulo]), o.atalhos || [],
          v => { if (v.length > 12) { toast(t("Escolha até 12 atalhos.")); montar(); } else mudar({ atalhos: v }, false); }) : null,
        ...secoesLivres(b, livres),
        podeAgir(b) ? chaves(t("Botões"), [["agir", t("Resolver direto na lista")]], o.agir ? ["agir"] : [], v => mudar({ agir: v.length ? true : null }, false)) : null,
        tamanhos(),
        b.tipo === "inventario" ? null : secao(b.tipo === "titulo" ? t("Título") : t("Nome do bloco"), el("input", { type: "text", maxlength: 60, "data-chave": "nome", value: b.nome || "", placeholder: nomeDe({ ...b, nome: "" }), "aria-label": t("Nome do bloco"),
          oninput: (e) => { const nome = e.target.value.trim(); if (nome) b.nome = nome; else delete b.nome; redesenhar(b); noDe(b)?.classList.add("pz-escolhido"); } })),
        ["inventario", "atalhos"].includes(b.tipo) || def.grupo === "livres" ? null : secao(t("A seta do bloco abre"), destinos(o)),
        usarDeNovo(() => b, nomeDe),
      ].filter(Boolean));
      if (foco) corpo.querySelector(`[data-chave="${foco}"]`)?.focus();
      const dlg = corpo.closest(".dialog");
      if (dlg && rolagem) dlg.scrollTop = rolagem;
    }

    function tamanhos() {
      return secao(t("Tamanho"), el("div", { class: "pz-tamanhos" }, ...Object.values(TAMANHOS).map(([nome, largura, altura]) =>
        el("button", { type: "button", "aria-pressed": String(b.largura === largura && b.altura === altura), onclick: () => { mudarTamanho(b, largura, altura); redesenhar(b); noDe(b)?.classList.add("pz-escolhido"); montar(); } },
          el("span", { class: "pz-mini", "aria-hidden": "true" }, el("i", { style: `width:${100 * largura / 12}%;height:${25 * altura}%` })), nome))));
    }

    function destinos(o) {
      const atual = o.abrir ?? def.destino;
      const lista = Object.entries(ctx.modulos).filter(([c]) => state.podeModulo(c));
      return el("select", { "data-chave": "abrir", "aria-label": t("A seta do bloco abre"), onchange: (e) => mudar({ abrir: e.target.value === def.destino ? null : e.target.value }, false) },
        el("option", { value: "", selected: !atual }, t("Nada")), ...lista.map(([c, m]) => el("option", { value: c, selected: c === atual }, m.rotulo)));
    }

    function secoesDeItens(o, formato) {
      const partes = [];
      const comLista = !["numero", "barras", "resumo", "semana"].includes(formato) || (b.tipo === "consumiveis" && formato === "barras");
      if (pede.includes("quais") && (comLista || b.tipo === "impressoras")) {
        const quais = quaisDe(b);
        partes.push(escolhas(t("Quais aparecem"), [["todas", t("Todos")], ...Object.entries(def.quais)], quais, v => mudar({ quais: v })));
        if (quais === "escolhidas") partes.push(escolher(o));
      }
      if (def.campos && (!def.formatos || formato === "tabela" || (b.tipo === "impressoras" && ["cartoes", "lista"].includes(formato)))) {
        partes.push(chaves(t("O que mostrar"), Object.entries(def.campos), camposDe(b), v => mudar({ mostrar: v }, false)));
      }
      if (pede.includes("limite") && formato !== "numero") partes.push(destaque(o.limite || 25));
      return partes;
    }

    /** A lista com caixinhas para marcar item por item. */
    function escolher(o) {
      if (!opcoesDeItem) {
        buscar([{ ...novo(b.tipo), id: "lista" }]).then(r => { opcoesDeItem = r.blocos.lista.itens || []; }, () => { opcoesDeItem = []; }).then(() => { if (corpo.isConnected) montar(); });
        return el("p", { class: "muted" }, t("Carregando…"));
      }
      if (!opcoesDeItem.length) return el("p", { class: "muted" }, t("Nada cadastrado ainda."));
      const marcados = o.ids || [];
      return el("div", { class: "pz-chaves pz-rola" }, ...opcoesDeItem.map(i => { const id = i.id || i.ativo_id; return el("label", {},
        el("input", { type: "checkbox", "data-chave": `i${id}`, checked: marcados.includes(id), onchange: (e) => mudar({ ids: e.target.checked ? [...marcados, id] : marcados.filter(x => x !== id) }) }),
        el("span", {}, i.nome, i.ativo_id ? el("small", {}, [i.modelo, i.local].filter(Boolean).join(" · ")) : null)); }));
    }

    /** Procura e escolhe um equipamento só. */
    function escolherUm(o) {
      const achados = el("div", { class: "pz-achados", "aria-live": "polite" });
      let vez = 0, espera;
      const procurar = async (texto) => {
        const minha = ++vez;
        if (texto.length < 2) { achados.replaceChildren(); return; }
        try {
          const r = await api.get("/ativos", { search: texto, size: 8 });
          if (minha !== vez) return;
          achados.replaceChildren(...(r.items.length ? r.items.map(a => el("button", { type: "button", "aria-pressed": String((o.ids || [])[0] === a.id), onclick: () => mudar({ ids: [a.id] }) },
            el("b", {}, a.patrimonio || a.numero_serie), el("small", {}, [[a.marca, a.modelo].filter(Boolean).join(" "), a.ultimo_usuario].filter(Boolean).join(" · ")))) : [el("p", { class: "muted" }, t("Nenhum equipamento encontrado."))]));
        } catch { if (minha === vez) achados.replaceChildren(el("p", { class: "muted" }, t("Não foi possível procurar agora."))); }
      };
      const atual = dados[b.id]?.codigo;
      return secao(t("Qual equipamento"), atual ? el("p", { class: "pz-atual" }, el("b", {}, atual), dados[b.id].modelo ? ` · ${dados[b.id].modelo}` : "") : null,
        el("input", { type: "text", "data-chave": "um", placeholder: t("Patrimônio, série, modelo ou pessoa"), "aria-label": t("Procurar equipamento"),
          oninput: (e) => { clearTimeout(espera); const texto = e.target.value.trim(); espera = setTimeout(() => procurar(texto), 300); } }), achados);
    }

    function destaque(limite) {
      const outro = !LIMITES.includes(limite);
      const livre = el("input", { type: "number", min: 1, max: 100, value: limite, "data-chave": "limite", "aria-label": t("Destacar toner abaixo de (%)"),
        onchange: (e) => mudar({ limite: Math.min(100, Math.max(1, Math.round(Number(e.target.value)) || 25)) }) });
      return secao(t("Destacar toner abaixo de"), el("div", { class: "pz-opcoes" }, ...LIMITES.map(n => opcao(`${n}%`, n === limite, () => mudar({ limite: n }))),
        opcao(t("Outro valor"), outro, () => mudar({ limite: outro ? limite : 20 })), outro ? livre : null));
    }

    montar();
    const vigia = new MutationObserver(() => { if (!corpo.isConnected) { vigia.disconnect(); noDe(b)?.classList.remove("pz-escolhido"); } });
    vigia.observe(document.body, { childList: true });
    return close;
  }
}

const semId = (blocos) => blocos.map(({ id, ...resto }) => resto);
