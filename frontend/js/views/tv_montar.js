/**
 * "Modo TV": escolher quais telas passam na TV, a ordem, o tempo e o jeito de
 * cada uma. Tudo o que muda aqui é guardado na hora.
 *
 * @module views/tv_montar
 */
import { ctx } from "../context.js";
import { t } from "../idioma.js";
import { chaves, escolhas, janela, secao } from "../pecas_janela.js";
import { EM_VOLTA, MODELOS_DE_TV, TEMAS, acertarRelogio, ajustarConteudo, blocosDaTV, desenharTela, emPartes, enderecoCurto, paginaNova, partesDaTela, telaNova } from "../tv.js";
import { camadaDePaginas } from "../tv_paginas.js";
import { confirmSheet, el, icon, mostrarErro, toast } from "../ui.js";
import { conferirPagina, escolherTela, gravarTV, nomeDaTela, novaTela, novoId, telaAtual, telasGuardadas } from "./telas.js";
import { configDaTV, pedirDados } from "./tv.js";
import { avisoDaPagina, janelaDaPagina } from "./tv_pagina.js";

const L = 1600, A = 900, GUARDAR_MS = 500, NA_TV = 16;
const TEMPOS = [15, 30, 60, 120], TAMANHOS = [75, 100, 125, 150], RECARREGAR = [0, 5, 30, 60];
const MOSTRAR = { relogio: t("Relógio e data"), rodape: t("Últimos acontecimentos no rodapé"), pessoas: t("Nomes de pessoas"), valores: t("Valores em dinheiro"), parar: t("Parar na tela que tiver alerta") };

export async function renderMontarTV(root) {
  document.title = t("Modo TV — Nexus");
  ctx.setFab(null);
  const pagina = el("div");
  root.replaceChildren(pagina);
  const quadro = el("div", { class: "tm-quadro" }), nota = el("div", { class: "tm-nota" }), situacao = el("div"), fila = el("div", { class: "tm-fila" }), painel = el("div", { class: "card tm-painel" });
  pagina.replaceChildren(
    el("div", { class: "ini-cabecalho" }, el("div", {}, el("h1", { class: "page-title" }, t("Modo TV")), el("p", { class: "page-sub" }, t("Suas telas passando sozinhas em uma TV ou monitor."))),
      el("div", { class: "ini-acoes" }, el("button", { type: "button", class: "btn outline", onclick: endereco }, t("Usar em outra TV")),
        el("button", { type: "button", class: "btn filled", onclick: abrir, html: icon("tela", 18) + " " + t("Abrir em tela cheia") }))),
    el("div", { class: "tm" }, el("div", { class: "tm-lado" }, quadro, situacao, nota, fila), painel));

  let guardado;
  try { guardado = await telasGuardadas(true); } catch (e) { quadro.append(el("p", { class: "tv-espera" }, t("Não foi possível carregar agora."))); mostrarErro(e, t("abrir o modo TV")); return; }
  if (!pagina.isConnected) return;
  const config = configDaTV(guardado);
  const dados = new Map();
  let escolhida = config.telas[0].id, parte = 0, espera = 0, gravando = Promise.resolve();
  const telaDe = (id) => guardado.telas.find(x => x.id === id);
  const atual = () => config.telas.find(i => i.id === escolhida);
  const nomeDe = (item) => item.pagina?.nome || nomeDaTela(telaDe(item.id));
  // A página de verdade fica aberta por cima da imagem, no mesmo tamanho reduzido.
  const paginas = camadaDePaginas(), conferidas = new Map();
  paginas.no.classList.add("tm-paginas");

  const buscar = () => Promise.all(guardado.telas.map(async (x) => {
    const blocos = blocosDaTV(x);
    try { dados.set(x.id, blocos.length ? await pedirDados(blocos, config) : { blocos: {} }); } catch { dados.set(x.id, { blocos: Object.fromEntries(blocos.map(b => [b.id, { erro: true }])) }); }
  })).then(() => pagina.isConnected && desenhar());

  /** Uma tela da TV em miniatura: a mesma imagem, reduzida. */
  function miniatura(item, qual = 0) {
    const partes = partesDaTela(item.pagina ? [] : blocosDaTV(telaDe(item.id)), item, config, L, A);
    const no = desenharTela({ nome: nomeDe(item), parte: Math.min(qual, partes.length - 1), partes, item, config, dados: dados.get(item.id), L, A, nomes: config.telas.map(i => [nomeDe(i), i === item]) });
    acertarRelogio(no);
    return { partes: partes.length, no: el("div", { class: "tm-mini" }, no) };
  }
  const ajustar = new ResizeObserver((lista) => { for (const { target, contentRect } of lista) target.style.setProperty("--escala", contentRect.width / L); });

  function desenhar() {
    const rolagem = painel.scrollTop, foco = painel.contains(document.activeElement) && document.activeElement.dataset.chave;
    const { no, partes } = miniatura(atual(), parte);
    ajustar.disconnect();
    if (!paginas.no.isConnected) quadro.replaceChildren(paginas.no);
    // A camada das páginas não sai do lugar: mudar um quadro de lugar faz ele abrir de novo.
    quadro.querySelector(":scope > .tm-mini")?.remove();
    quadro.prepend(no);
    ajustar.observe(no);
    ajustar.observe(quadro);
    ajustarConteudo(no);
    void paginas.usar(atual().pagina ? [atual()] : []);
    paginas.mostrar(atual(), no.firstElementChild);
    void conferir();
    nota.replaceChildren(partes > 1 ? el("span", { class: "tm-partes" }, t("Não cabe de uma vez: a TV mostra em {partes}.", { partes: emPartes(partes) }), ...Array.from({ length: partes }, (_, i) =>
      el("button", { type: "button", class: "pz-opcao", "aria-pressed": String(i === Math.min(parte, partes - 1)), "aria-label": t("Ver a parte {n}", { n: i + 1 }), onclick: () => { parte = i; desenhar(); } }, i + 1))) : el("span", { class: "muted" }, atual().pagina ? t("Assim aparece na TV.") : t("Assim aparece na TV, com os seus dados.")),
    atual().pagina ? el("button", { type: "button", class: "btn text", onclick: mudarPagina, html: icon("edit", 17) + " " + t("Mudar a página") }) : el("button", { type: "button", class: "btn text", onclick: () => { escolherTela(escolhida); location.hash = "#/home?editar=1"; }, html: icon("sliders", 17) + " " + t("Mudar os blocos") }));
    fila.replaceChildren(...config.telas.map(cartao), ...guardado.telas.filter(x => !config.telas.some(i => i.id === x.id)).map(deFora),
      el("button", { type: "button", class: "tm-nova", onclick: () => novaTela(() => { config.telas.push(telaNova(telaAtual().id)); void guardar(); location.hash = "#/home?editar=1"; }) }, el("span", { html: icon("add", 26) }), t("Nova tela")),
      el("button", { type: "button", class: "tm-nova", onclick: () => config.telas.length >= NA_TV ? toast(t("O limite é de {n} telas.", { n: NA_TV })) : janelaDaPagina(null, (p) => { const item = paginaNova(novoId("p"), p.nome, p.url); config.telas.push(item); escolhida = item.id; parte = 0; mudou(); }) }, el("span", { html: icon("globo", 26) }), t("Página de outro sistema")));
    fila.querySelectorAll(".tm-mini").forEach(n => { ajustar.observe(n); ajustarConteudo(n); });
    painel.replaceChildren(...opcoes());
    painel.scrollTop = rolagem;
    if (foco) painel.querySelector(`[data-chave="${CSS.escape(foco)}"]`)?.focus({ preventScroll: true });
  }

  function cartao(item, i) {
    const nome = nomeDe(item);
    const tirar = () => { config.telas.splice(i, 1); if (escolhida === item.id) { escolhida = config.telas[0].id; parte = 0; } mudou(); };
    const controle = (icone, rotulo, acao, pode) => el("button", { type: "button", class: "pz-controle", title: rotulo, "aria-label": `${rotulo}: ${nome}`, disabled: !pode, onclick: acao, html: icon(icone, 17) });
    const mover = (passo) => { config.telas.splice(i + passo, 0, ...config.telas.splice(i, 1)); mudou(); };
    return el("div", { class: "tm-tela" + (item.id === escolhida ? " escolhida" : "") },
      el("button", { type: "button", class: "tm-ver", "aria-pressed": String(item.id === escolhida), "aria-label": nome, onclick: () => { escolhida = item.id; parte = 0; desenhar(); } }, miniatura(item).no),
      el("div", { class: "tm-pe" }, el("b", {}, nome), el("small", {}, tempo(item.segundos)),
        controle("chevL", t("Passar antes"), () => mover(-1), i > 0), controle("chevR", t("Passar depois"), () => mover(1), i < config.telas.length - 1),
        controle("close", t("Tirar da TV"), async () => { if (!item.pagina || await confirmSheet(t("Tirar “{nome}” da TV?", { nome }), t("O endereço e as escolhas desta página são apagados."), { confirmLabel: t("Tirar"), cancelLabel: t("Cancelar") })) tirar(); }, config.telas.length > 1)));
  }
  const deFora = (tela) => el("button", { type: "button", class: "tm-nova", onclick: () => { config.telas.push(telaNova(tela.id)); escolhida = tela.id; parte = 0; mudou(); } },
    el("span", { html: icon("add", 26) }), t("Pôr “{nome}” na TV", { nome: nomeDaTela(tela) }));

  function mudarPagina() {
    const item = atual();
    janelaDaPagina(item.pagina, (p) => { Object.assign(item.pagina, p); mudou(); });
  }
  /** Mostra embaixo da imagem o que impede a página de abrir. */
  async function conferir(deNovo = false) {
    const url = atual().pagina?.url;
    if (!url) { situacao.replaceChildren(); return; }
    if (deNovo || !conferidas.has(url)) { situacao.replaceChildren(); try { conferidas.set(url, await conferirPagina(url)); } catch { return; } }
    if (atual().pagina?.url !== url) return;
    const r = conferidas.get(url);
    situacao.replaceChildren(r.situacao === "abre" && r.login ? "" : avisoDaPagina(r, url, () => { void paginas.usar([]); desenhar(); void conferir(true); }));
  }
  function opcoesDaPagina(item) {
    const p = item.pagina, muda = (chave) => (v) => { p[chave] = v; mudou(); };
    return [
      secao(t("Em volta da página"), el("div", { class: "tm-modelos tm-volta" }, ...Object.entries(EM_VOLTA).map(([v, nome]) => el("button", { type: "button", "data-chave": `v-${v}`, "aria-pressed": String(p.em_volta === v), onclick: () => muda("em_volta")(v) },
        el("span", { class: `tm-desenho volta-${v}`, "aria-hidden": "true" }, el("i")), nome)))),
      escolhas(t("Tamanho da página"), [...new Set([...TAMANHOS, p.zoom])].sort((a, b) => a - b).map(n => [n, `${n}%`]), p.zoom, muda("zoom")),
      escolhas(t("Abrir a página de novo"), [...new Set([...RECARREGAR, p.recarregar])].sort((a, b) => a - b).map(n => [n, n ? t("a cada {tempo}", { tempo: n === 60 ? "1 h" : t("{n} min", { n }) }) : t("Nunca")]), p.recarregar, muda("recarregar")),
    ];
  }

  function opcoes() {
    const item = atual(), daTela = (chave) => (v) => { item[chave] = v; parte = 0; mudou(); }, geral = (chave) => (v) => { config[chave] = v; parte = 0; mudou(); };
    return [
      el("h2", {}, nomeDe(item)),
      item.pagina ? el("p", { class: "tm-endereco muted" }, enderecoCurto(item.pagina.url)) : null,
      ...item.pagina ? opcoesDaPagina(item) : [secao(t("Arrumação dos blocos"), el("div", { class: "tm-modelos" }, ...Object.entries(MODELOS_DE_TV).map(([m, nome]) => el("button", { type: "button", "data-chave": `m-${m}`, "aria-pressed": String(item.modelo === m), onclick: () => daTela("modelo")(m) },
        el("span", { class: `tm-desenho ${m}`, "aria-hidden": "true" }, ...Array.from({ length: { montada: 4, painel: 5, destaque: 3, quadros: 4, um: 1 }[m] }, () => el("i"))), nome))))],
      escolhas(t("Tempo na tela"), [...new Set([...TEMPOS, item.segundos])].sort((a, b) => a - b).map(n => [n, tempo(n)]), item.segundos, daTela("segundos")),
      item.pagina?.em_volta === "nada" ? null : secao(t("Tema"), el("div", { class: "tm-temas" }, ...Object.entries(TEMAS).map(([c, nome]) => el("button", { type: "button", class: "tv-amostra", "data-tema": c, "data-chave": `t-${c}`, title: nome, "aria-label": nome, "aria-pressed": String(item.tema === c), onclick: () => daTela("tema")(c) })))),
      el("h2", {}, t("Em todas as telas")),
      escolhas(t("Trocar de tema sozinho"), [[false, t("Não")], [true, t("Claro de dia, escuro à noite")]], config.dia_noite, geral("dia_noite")),
      escolhas(t("Tamanho das letras"), [["normal", t("Normal")], ["grande", t("Grande")], ["enorme", t("Muito grande")]], config.letra, geral("letra")),
      escolhas(t("Entre uma tela e outra"), [["nenhum", t("Sem efeito")], ["suave", t("Suave")], ["deslizar", t("Deslizar")]], config.efeito, geral("efeito")),
      chaves(t("Mostrar"), Object.entries(MOSTRAR), Object.keys(MOSTRAR).filter(c => config[c]), (v) => {
        const pessoas = config.pessoas;
        for (const c of Object.keys(MOSTRAR)) config[c] = v.includes(c);
        mudou();
        if (pessoas !== config.pessoas) void buscar();
      }),
    ].filter(Boolean);
  }

  function mudou() {
    desenhar();
    clearTimeout(espera);
    espera = setTimeout(guardar, GUARDAR_MS);
  }
  /** Uma gravação de cada vez, para a última valer. */
  function guardar() {
    clearTimeout(espera);
    espera = 0;
    const copia = JSON.parse(JSON.stringify(config));
    return (gravando = gravando.then(() => gravarTV(copia)).catch(e => mostrarErro(e, t("guardar o modo TV"))));
  }
  ctx.limpar = () => { ajustar.disconnect(); void paginas.usar([]); if (espera) void guardar(); };

  desenhar();
  void buscar();
}

const tempo = (s) => (s % 60 ? t("{n} s", { n: s }) : t("{n} min", { n: s / 60 }));

/** O navegador só deixa entrar em tela cheia a partir de um clique. */
function abrir() {
  document.documentElement.requestFullscreen?.().catch(() => {});
  location.hash = "#/tv";
}

function endereco() {
  const link = `${location.origin}/#/tv`;
  const campo = el("input", { type: "text", readonly: true, value: link, "aria-label": t("Endereço da TV"), onfocus: (e) => e.target.select() });
  const copiar = async () => { try { await navigator.clipboard.writeText(link); toast(t("Endereço copiado")); } catch { campo.focus(); toast(t("Endereço selecionado. Use Ctrl+C para copiar.")); } };
  janela(t("Usar em outra TV"), el("div", { class: "pz-config" },
    el("ol", { class: "tm-passos" }, el("li", {}, t("No navegador da TV, ou do computador ligado nela, abra este endereço:")), el("li", {}, t("Entre com a conta que montou as telas.")), el("li", {}, t("O que você mudar aqui aparece lá em até 1 minuto."))), campo,
    el("p", { class: "muted" }, t("A TV fica aberta sem pedir senha de novo. Ao sair do modo TV depois de um tempo parada, o sistema pede para entrar outra vez.")),
    el("p", { class: "muted" }, t("Para uma TV em lugar de passagem, o melhor é criar uma conta que só consulta e montar as telas nela."))), "pz-media", [
    { label: t("Fechar"), variant: "text" }, { label: t("Copiar endereço"), variant: "filled", onClick: copiar }]);
}
