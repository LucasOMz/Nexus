/**
 * "Modo TV": escolher quais telas passam na TV, a ordem, o tempo e o jeito de
 * cada uma. Tudo o que muda aqui é guardado na hora.
 *
 * @module views/tv_montar
 */
import { ctx } from "../context.js";
import { t } from "../idioma.js";
import { chaves, escolhas, janela, secao } from "../pecas_janela.js";
import { MODELOS_DE_TV, TEMAS, acertarRelogio, ajustarConteudo, blocosDaTV, desenharTela, emPartes, partesDaTela, telaNova } from "../tv.js";
import { el, icon, mostrarErro, toast } from "../ui.js";
import { escolherTela, gravarTV, nomeDaTela, novaTela, telaAtual, telasGuardadas } from "./telas.js";
import { configDaTV, pedirDados } from "./tv.js";

const L = 1600, A = 900, GUARDAR_MS = 500;
const TEMPOS = [15, 30, 60, 120];
const MOSTRAR = { relogio: t("Relógio e data"), rodape: t("Últimos acontecimentos no rodapé"), pessoas: t("Nomes de pessoas"), valores: t("Valores em dinheiro"), parar: t("Parar na tela que tiver alerta") };

export async function renderMontarTV(root) {
  document.title = t("Modo TV — Nexus");
  ctx.setFab(null);
  const pagina = el("div");
  root.replaceChildren(pagina);
  const quadro = el("div", { class: "tm-quadro" }), nota = el("div", { class: "tm-nota" }), fila = el("div", { class: "tm-fila" }), painel = el("div", { class: "card tm-painel" });
  pagina.replaceChildren(
    el("div", { class: "ini-cabecalho" }, el("div", {}, el("h1", { class: "page-title" }, t("Modo TV")), el("p", { class: "page-sub" }, t("Suas telas passando sozinhas em uma TV ou monitor."))),
      el("div", { class: "ini-acoes" }, el("button", { type: "button", class: "btn outline", onclick: endereco }, t("Usar em outra TV")),
        el("button", { type: "button", class: "btn filled", onclick: abrir, html: icon("tela", 18) + " " + t("Abrir em tela cheia") }))),
    el("div", { class: "tm" }, el("div", { class: "tm-lado" }, quadro, nota, fila), painel));

  let guardado;
  try { guardado = await telasGuardadas(true); } catch (e) { quadro.append(el("p", { class: "tv-espera" }, t("Não foi possível carregar agora."))); mostrarErro(e, t("abrir o modo TV")); return; }
  if (!pagina.isConnected) return;
  const config = configDaTV(guardado);
  const dados = new Map();
  let escolhida = config.telas[0].id, parte = 0, espera = 0, gravando = Promise.resolve();
  const telaDe = (id) => guardado.telas.find(x => x.id === id);
  const atual = () => config.telas.find(i => i.id === escolhida);

  const buscar = () => Promise.all(guardado.telas.map(async (x) => {
    const blocos = blocosDaTV(x);
    try { dados.set(x.id, blocos.length ? await pedirDados(blocos, config) : { blocos: {} }); } catch { dados.set(x.id, { blocos: Object.fromEntries(blocos.map(b => [b.id, { erro: true }])) }); }
  })).then(() => pagina.isConnected && desenhar());

  /** Uma tela da TV em miniatura: a mesma imagem, reduzida. */
  function miniatura(item, qual = 0) {
    const tela = telaDe(item.id), partes = partesDaTela(blocosDaTV(tela), item, config, L, A);
    const no = desenharTela({ nome: nomeDaTela(tela), parte: Math.min(qual, partes.length - 1), partes, item, config, dados: dados.get(item.id), L, A, nomes: config.telas.map(i => [nomeDaTela(telaDe(i.id)), i === item]) });
    acertarRelogio(no);
    return { partes: partes.length, no: el("div", { class: "tm-mini" }, no) };
  }
  const ajustar = new ResizeObserver((lista) => { for (const { target, contentRect } of lista) target.style.setProperty("--escala", contentRect.width / L); });

  function desenhar() {
    const rolagem = painel.scrollTop, foco = painel.contains(document.activeElement) && document.activeElement.dataset.chave;
    const { no, partes } = miniatura(atual(), parte);
    ajustar.disconnect();
    quadro.replaceChildren(no);
    ajustar.observe(no);
    ajustarConteudo(no);
    nota.replaceChildren(partes > 1 ? el("span", { class: "tm-partes" }, t("Não cabe de uma vez: a TV mostra em {partes}.", { partes: emPartes(partes) }), ...Array.from({ length: partes }, (_, i) =>
      el("button", { type: "button", class: "pz-opcao", "aria-pressed": String(i === Math.min(parte, partes - 1)), "aria-label": t("Ver a parte {n}", { n: i + 1 }), onclick: () => { parte = i; desenhar(); } }, i + 1))) : el("span", { class: "muted" }, t("Assim aparece na TV, com os seus dados.")),
    el("button", { type: "button", class: "btn text", onclick: () => { escolherTela(escolhida); location.hash = "#/home?editar=1"; }, html: icon("sliders", 17) + " " + t("Mudar os blocos") }));
    fila.replaceChildren(...config.telas.map(cartao), ...guardado.telas.filter(x => !config.telas.some(i => i.id === x.id)).map(deFora),
      el("button", { type: "button", class: "tm-nova", onclick: () => novaTela(() => { config.telas.push(telaNova(telaAtual().id)); void guardar(); location.hash = "#/home?editar=1"; }) }, el("span", { html: icon("add", 26) }), t("Nova tela")));
    fila.querySelectorAll(".tm-mini").forEach(n => { ajustar.observe(n); ajustarConteudo(n); });
    painel.replaceChildren(...opcoes());
    painel.scrollTop = rolagem;
    if (foco) painel.querySelector(`[data-chave="${CSS.escape(foco)}"]`)?.focus({ preventScroll: true });
  }

  function cartao(item, i) {
    const nome = nomeDaTela(telaDe(item.id));
    const controle = (icone, rotulo, acao, pode) => el("button", { type: "button", class: "pz-controle", title: rotulo, "aria-label": `${rotulo}: ${nome}`, disabled: !pode, onclick: acao, html: icon(icone, 17) });
    const mover = (passo) => { config.telas.splice(i + passo, 0, ...config.telas.splice(i, 1)); mudou(); };
    return el("div", { class: "tm-tela" + (item.id === escolhida ? " escolhida" : "") },
      el("button", { type: "button", class: "tm-ver", "aria-pressed": String(item.id === escolhida), "aria-label": nome, onclick: () => { escolhida = item.id; parte = 0; desenhar(); } }, miniatura(item).no),
      el("div", { class: "tm-pe" }, el("b", {}, nome), el("small", {}, tempo(item.segundos)),
        controle("chevL", t("Passar antes"), () => mover(-1), i > 0), controle("chevR", t("Passar depois"), () => mover(1), i < config.telas.length - 1),
        controle("close", t("Tirar da TV"), () => { config.telas.splice(i, 1); if (escolhida === item.id) { escolhida = config.telas[0].id; parte = 0; } mudou(); }, config.telas.length > 1)));
  }
  const deFora = (tela) => el("button", { type: "button", class: "tm-nova", onclick: () => { config.telas.push(telaNova(tela.id)); escolhida = tela.id; parte = 0; mudou(); } },
    el("span", { html: icon("add", 26) }), t("Pôr “{nome}” na TV", { nome: nomeDaTela(tela) }));

  function opcoes() {
    const item = atual(), daTela = (chave) => (v) => { item[chave] = v; parte = 0; mudou(); }, geral = (chave) => (v) => { config[chave] = v; parte = 0; mudou(); };
    return [
      el("h2", {}, nomeDaTela(telaDe(item.id))),
      secao(t("Arrumação dos blocos"), el("div", { class: "tm-modelos" }, ...Object.entries(MODELOS_DE_TV).map(([m, nome]) => el("button", { type: "button", "data-chave": `m-${m}`, "aria-pressed": String(item.modelo === m), onclick: () => daTela("modelo")(m) },
        el("span", { class: `tm-desenho ${m}`, "aria-hidden": "true" }, ...Array.from({ length: { montada: 4, painel: 5, destaque: 3, quadros: 4, um: 1 }[m] }, () => el("i"))), nome)))),
      escolhas(t("Tempo na tela"), [...new Set([...TEMPOS, item.segundos])].sort((a, b) => a - b).map(n => [n, tempo(n)]), item.segundos, daTela("segundos")),
      secao(t("Tema"), el("div", { class: "tm-temas" }, ...Object.entries(TEMAS).map(([c, nome]) => el("button", { type: "button", class: "tv-amostra", "data-tema": c, "data-chave": `t-${c}`, title: nome, "aria-label": nome, "aria-pressed": String(item.tema === c), onclick: () => daTela("tema")(c) })))),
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
    ];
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
  ctx.limpar = () => { ajustar.disconnect(); if (espera) void guardar(); };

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
