/**
 * O modo TV: passa as telas da conta sozinho, uma depois da outra, em tela
 * cheia e sem menus. O endereço `#/tv` abre direto nele.
 *
 * @module views/tv
 */
import { api } from "../api.js";
import { t, tServidor } from "../idioma.js";
import { sairDaTV } from "../sessao.js";
import { PADRAO_DA_TV, acertarRelogio, ajustarConteudo, blocosDaTV, desenharTela, partesDaTela, telaNova, temAlerta, textoDoEvento } from "../tv.js";
import { el, icon } from "../ui.js";
import { animarEntrada, animarSaida, camadaDePaginas } from "../tv_paginas.js";
import { ROTA, conferirPagina, disponivel, nomeDaTela, quadroDaPagina, telasGuardadas } from "./telas.js";

const ATUALIZAR_MS = 60000, PASSO_MS = 250, EVENTO_MS = 9000, ESCONDER_MS = 3000;
const EVENTOS = { id: "tveventos", tipo: "atividade", largura: 6, altura: 4, opcoes: {} };

/** O que a TV mostra, na ordem. Sem nada escolhido, todas as telas. Tela excluída sai sozinha. */
export function configDaTV({ telas, tv }) {
  const itens = (tv?.telas || telas.map(x => telaNova(x.id))).filter(i => i.pagina || telas.some(x => x.id === i.id));
  return { ...PADRAO_DA_TV, ...tv, telas: itens.length ? itens : [telaNova(telas[0].id)] };
}

export const pedirDados = (blocos, config) => api.request("POST", `${ROTA}/dados`, { body: { blocos, esconder_pessoas: !config.pessoas }, enfileirar: false });

/** De onde a TV tira o que mostra. Esta é a da conta que entrou; a do link de convidado está em `tv_convidado.js`. */
const DA_CONTA = {
  telas: () => telasGuardadas(true),
  blocos: blocosDaTV,
  dados: (tela, blocos, config) => (blocos.length ? pedirDados(blocos, config) : { blocos: {} }),
  eventos: async (config) => (disponivel("atividade") ? (await pedirDados([EVENTOS], config)).blocos[EVENTOS.id].itens : []),
  sair: () => { location.hash = "#/tv/montar"; },
};
/** Os dois pedidos juntos: o quadro onde a página abre, e se o site deixa. */
const paginaDaConta = async ({ url }) => {
  const [quadro, r] = await Promise.all([quadroDaPagina(url), conferirPagina(url).catch(() => null)]);
  return { quadro, situacao: r?.situacao };
};
export const paginasDaConta = () => camadaDePaginas(paginaDaConta);

/** Abre a TV por cima de tudo. Devolve a função que desmonta. */
export function abrirTV(fonte = DA_CONTA) {
  document.title = t("Modo TV — Nexus");
  const palco = el("div", { class: "tv-palco" });
  const botao = (icone, rotulo, acao) => el("button", { type: "button", class: "tv-botao", title: rotulo, "aria-label": rotulo, onclick: acao, html: icon(icone, 24) });
  const paginas = fonte.pagina ? camadaDePaginas(fonte.pagina) : paginasDaConta();
  const botaoMexer = el("button", { type: "button", class: "tv-botao com-nome", onclick: () => mexerNaPagina(true), html: icon("cursor", 22) + " " + t("Mexer na página") });
  const pronto = el("button", { type: "button", class: "tv-pronto", onclick: () => mexerNaPagina(false), html: icon("play", 18) + " " + t("Pronto, continuar passando") });
  const botaoPausa = botao("pause", t("Pausar"), () => pausar());
  const controles = el("div", { class: "tv-controles", role: "toolbar", "aria-label": t("Controles da TV") },
    botao("chevL", t("Tela anterior"), () => mudar(-1)), botaoPausa, botao("chevR", t("Próxima tela"), () => mudar(1)),
    botaoMexer, botao("tela", t("Tela cheia"), telaCheia), fonte.sair ? botao("close", t("Sair do modo TV"), sair) : null);
  const raiz = el("div", { class: "tv-cheia" }, palco, paginas.no, pronto, controles);
  document.body.append(raiz);

  let config = null, telas = [], assinatura = ""; // telas: [{ item, nome, blocos, dados, partes, alerta }]
  let vez = 0, parte = 0, passou = 0, pausada = false, parada = null, eventos = [], evento = 0, desdeEvento = 0, mexeu = 0, vigilia = null, mexendo = false, fim = false;

  // --- dados ----------------------------------------------------------------
  /** Traz de novo as telas e os números. O que mudou no computador aparece aqui sozinho. */
  async function atualizar() {
    try {
      const guardado = await fonte.telas();
      const nova = JSON.stringify([guardado.telas, guardado.tv]);
      const novaConfig = configDaTV(guardado);
      const lista = nova === assinatura ? telas : novaConfig.telas.map(item => {
        if (item.pagina) return { item, nome: item.pagina.nome, blocos: [], dados: null };
        const tela = guardado.telas.find(x => x.id === item.id);
        return { item, nome: nomeDaTela(tela), tela, blocos: fonte.blocos(tela), dados: null };
      });
      const pedidos = lista.map(x => (x.tela ? fonte.dados(x.tela, x.blocos, novaConfig) : { blocos: {} }));
      if (novaConfig.rodape) pedidos.push(fonte.eventos(novaConfig));
      const respostas = await Promise.all(pedidos);
      if (fim) return;
      lista.forEach((x, i) => { x.dados = respostas[i]; x.alerta = novaConfig.parar && temAlerta(x.blocos, x.dados); });
      eventos = respostas[lista.length] || [];
      if (nova !== assinatura) { const atual = telas[vez]?.item.id; [config, telas, assinatura] = [novaConfig, lista, nova]; vez = Math.max(0, telas.findIndex(x => x.item.id === atual)); encaixarTudo(); void paginas.usar(telas.map(x => x.item)); }
      else paginas.tentarDeNovo(telas.length === 1);
      parada = null;
      controles.hidden = false;
      desenhar();
    } catch (e) {
      if (fim) return;
      // O link venceu ou foi cancelado: nada do que estava na tela continua.
      if (e.fechado) {
        [telas, assinatura, parada] = [[], "", null];
        mexerNaPagina(false);
        controles.hidden = true;
        void paginas.usar([]);
        palco.replaceChildren(el("p", { class: "tv-espera" }, tServidor(e.message)));
        return;
      }
      // A última informação continua na tela, com o aviso de desde quando está parada.
      parada ||= new Date();
      if (!telas.length) palco.replaceChildren(el("p", { class: "tv-espera" }, t("Sem conexão com o servidor. Tentando de novo…")));
    }
  }

  // --- desenho --------------------------------------------------------------
  function encaixarTudo() {
    for (const x of telas) x.partes = partesDaTela(x.blocos, x.item, config, window.innerWidth, window.innerHeight);
    parte = Math.min(parte, Math.max(0, (telas[vez]?.partes.length || 1) - 1));
  }

  function desenhar(sentido = 0) {
    if (!telas.length) return;
    const x = telas[vez], anterior = palco.lastElementChild;
    const rolagem = sentido ? [] : [...palco.querySelectorAll(".pz-corpo")].map(n => n.scrollTop);
    const no = desenharTela({ nome: x.nome, parte, partes: x.partes, item: x.item, config, dados: x.dados, L: window.innerWidth, A: window.innerHeight, nomes: telas.map(y => [y.nome, y === x]) });
    acertarRelogio(no, parada);
    palco.append(no);
    ajustarConteudo(no);
    botaoMexer.hidden = !x.item.pagina;
    if (!x.item.pagina && mexendo) mexerNaPagina(false);
    if (!sentido) no.querySelectorAll(".pz-corpo").forEach((n, i) => { n.scrollTop = rolagem[i] || 0; });
    mostrarEvento(no);
    acertarTempo();
    const calmo = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const semEfeito = !sentido || !anterior || config.efeito === "nenhum" || calmo;
    paginas.mostrar(x.item, no, semEfeito ? null : config.efeito, sentido);
    if (semEfeito) { palco.replaceChildren(no); return; }
    animarEntrada(no, config.efeito, sentido);
    const saida = animarSaida(anterior, config.efeito, sentido);
    saida.finished.catch(() => {}).then(() => anterior.remove());
  }

  function mostrarEvento(no = palco.lastElementChild) {
    const alvo = no?.querySelector(".tv-evento");
    if (alvo) alvo.textContent = eventos.length ? textoDoEvento(eventos[evento % eventos.length]) : "";
  }
  const duracao = () => telas[vez].item.segundos * 1000;
  function acertarTempo() {
    const barra = palco.lastElementChild?.querySelector(".tv-tempo > i"), partes = telas[vez].partes.length || 1;
    if (barra) barra.style.width = `${100 * Math.min(1, (parte + passou / duracao()) / partes)}%`;
  }

  // --- a troca --------------------------------------------------------------
  function mudar(sentido) {
    if (!telas.length) return;
    passou = 0;
    const partes = telas[vez].partes.length, antes = [vez, parte];
    if (telas[vez].partes[parte + sentido]) parte += sentido;
    else {
      // Com alerta em alguma tela e "parar" ligado, só passam as que têm alerta.
      const passam = telas.some(x => x.alerta) ? telas.filter(x => x.alerta) : telas;
      do vez = (vez + sentido + telas.length) % telas.length; while (!passam.includes(telas[vez]));
      parte = sentido > 0 ? 0 : Math.max(0, telas[vez].partes.length - 1);
    }
    if (partes > 1 || antes[0] !== vez) desenhar(sentido);
    else acertarTempo();
  }

  function pausar() {
    pausada = !pausada;
    botaoPausa.innerHTML = icon(pausada ? "play" : "pause", 24);
    botaoPausa.title = pausada ? t("Continuar") : t("Pausar");
    botaoPausa.setAttribute("aria-label", botaoPausa.title);
    raiz.classList.toggle("pausada", pausada);
  }

  /** Para entrar com um login ou escolher algo na página. A troca espera. */
  function mexerNaPagina(sim) {
    if (sim === mexendo) return;
    mexendo = sim;
    raiz.classList.toggle("na-pagina", sim);
    paginas.mexer(sim);
    if (sim) botaoMexer.blur(); else mexeu = performance.now();
  }

  /** Lista maior que o bloco desce devagar até o fim, espera e volta. */
  function rolar() {
    const tempo = passou / 1000;
    for (const corpo of palco.lastElementChild?.querySelectorAll(".pz-corpo") || []) {
      const sobra = corpo.scrollHeight - corpo.clientHeight;
      if (sobra < 6) continue;
      const ida = Math.max(4, sobra / 24), t0 = tempo % (ida + 7);
      corpo.scrollTo({ top: t0 < 3 ? 0 : Math.min(sobra, sobra * (t0 - 3) / ida), behavior: "instant" });
    }
  }

  let ultimo = performance.now();
  const relogio = setInterval(() => {
    const agora = performance.now(), foi = Math.min(2000, agora - ultimo);
    ultimo = agora;
    raiz.classList.toggle("mexendo", agora - mexeu < ESCONDER_MS || controles.contains(document.activeElement));
    if (!telas.length || document.hidden) return;
    acertarRelogio(palco.lastElementChild, parada);
    if (agora - desdeEvento > EVENTO_MS) { desdeEvento = agora; evento += 1; mostrarEvento(); }
    if (pausada || mexendo) return;
    passou += foi;
    acertarTempo();
    if (passou >= duracao()) mudar(1);
  }, PASSO_MS);
  let quadro = requestAnimationFrame(function passo() { if (!pausada && telas.length) rolar(); quadro = requestAnimationFrame(passo); });
  const busca = setInterval(atualizar, ATUALIZAR_MS);

  // --- teclado, mouse e tela ------------------------------------------------
  let estavaCheia = Boolean(document.fullscreenElement);
  function telaCheia() {
    if (document.fullscreenElement) { estavaCheia = false; document.exitFullscreen(); }
    else document.documentElement.requestFullscreen?.().catch(() => {});
  }
  function sair() {
    estavaCheia = false;
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    fonte.sair?.();
  }
  const parar = new AbortController(), escuta = { signal: parar.signal };
  document.addEventListener("keydown", (e) => {
    const acao = { " ": pausar, ArrowRight: () => mudar(1), ArrowLeft: () => mudar(-1), Escape: sair, f: telaCheia, F: telaCheia }[e.key];
    if (!acao || e.ctrlKey || e.metaKey || e.altKey || (e.key === " " && controles.contains(e.target))) return;
    e.preventDefault();
    acao();
  }, escuta);
  for (const tipo of ["pointermove", "pointerdown", "keydown"]) document.addEventListener(tipo, () => { mexeu = performance.now(); raiz.classList.add("mexendo"); }, escuta);
  // Esc em tela cheia só avisa o navegador: sair dela também sai da TV.
  document.addEventListener("fullscreenchange", () => { if (document.fullscreenElement) estavaCheia = true; else if (estavaCheia) sair(); }, escuta);
  window.addEventListener("resize", () => { if (telas.length) { encaixarTudo(); desenhar(); } }, escuta);
  /** Não deixa a tela apagar, quando o navegador permite. */
  const acordada = async () => { try { if (!document.hidden) vigilia = await navigator.wakeLock?.request("screen"); } catch { /* a TV segue a configuração dela */ } };
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { void acordada(); void atualizar(); } }, escuta);

  palco.append(el("p", { class: "tv-espera" }, t("Carregando…")));
  void acordada();
  void atualizar();
  return () => {
    fim = true;
    clearInterval(relogio);
    clearInterval(busca);
    cancelAnimationFrame(quadro);
    parar.abort();
    vigilia?.release().catch(() => {});
    raiz.remove();
    sairDaTV();
  };
}
