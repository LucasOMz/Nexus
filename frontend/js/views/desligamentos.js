/**
 * Desligamentos: a fila da TI. O que recolher de quem está saindo e a conferência do que voltou.
 *
 * `#/desligamentos` a fila · `#/desligamentos/48` conferir.
 * O equipamento só sai do nome da pessoa quando a conferência é salva.
 * @module views/desligamentos
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, emptyState, fmtDate, mostrarErro } from "../ui.js";
import { RECEBIDO, abas, avisarMudanca, botaoComprovante, carregando, dataHora, detalhe, diasAte, endereco, faltaNoAparelho, hora, iconeDoItem, itensDoPedido, naoAbriu,
  nomesDosItens, opcoes, pessoa, seloDoItem, seloDoPedido, tabela, textoDaVerificacao, topo, trilha } from "../devolucao.js";
import { fmtImei } from "./smartphones.js";
import { desenharCamera, ligarCamera, stopScanner } from "./scanner.js";
import { plural, t, tServidor } from "../idioma.js";

const ROTA = "#/desligamentos";
const PAGINA = 50;
const TITULO = t("Desligamentos");
const pode = () => state.podeEditar("desligamentos");

export async function renderDesligamentos(root) {
  ctx.setTitle(TITULO);
  ctx.setFab(null);
  const { id } = endereco();
  return id ? mostrarPedido(root, id) : mostrarFila(root);
}

// ---------------------------------------------------------------------------
// Fila
// ---------------------------------------------------------------------------
function quandoSai(p) {
  if (!p.saida_em) return [el("b", {}, t("Sem data")), p.desligado_em ? el("small", {}, t("fora do AD desde {data}", { data: fmtDate(p.desligado_em) })) : ""];
  const n = diasAte(p.saida_em);
  const texto = n === 0 ? t("hoje") : n === 1 ? t("amanhã") : n > 1 ? plural(n, "em {n} dia", "em {n} dias") : plural(-n, "passou há {n} dia", "passou há {n} dias");
  return [el("b", {}, dataHora(p.saida_em)), ["concluido"].includes(p.situacao) ? "" : el("small", {}, texto)];
}

async function mostrarFila(root) {
  const corpo = el("div", {});
  root.replaceChildren(topo(TITULO, t("Equipamentos para recolher · em ordem de horário")), corpo);
  await listar("abertos");

  async function listar(situacao) {
    let r;
    try { r = await api.get("/desligamentos", { situacao, limite: PAGINA }); }
    catch (e) { corpo.replaceChildren(el("p", { role: "alert" }, tServidor(e.message))); return; }
    if (!root.isConnected) return;
    const itens = r.itens, quadro = el("div", {});
    const mais = el("button", { type: "button", class: "btn text small", onclick: async () => {
      mais.disabled = true;
      try { itens.push(...(await api.get("/desligamentos", { situacao, limite: PAGINA, inicio: itens.length })).itens); pintar(); }
      catch (e) { mostrarErro(e); }
      mais.disabled = false;
    } }, t("Mostrar mais"));
    const pintar = () => {
      const abertos = situacao === "abertos";
      const linhas = [...itens.map(abertos ? linhaAberta : linhaConcluida), ...r.sem_pedido.map(linhaSemPedido)];
      quadro.replaceChildren(linhas.length
        ? tabela([t("Pessoa"), t("Data da saída"), abertos ? t("Recolher") : t("Equipamentos"), t("Situação"), ""], linhas)
        : abertos ? emptyState("check", t("Nada para recolher"), t("Quando o RH pedir uma devolução, ela aparece aqui."))
          : emptyState("doc", t("Nenhuma devolução concluída"), t("As conferências terminadas ficam aqui, com o comprovante.")));
      mais.hidden = abertos || itens.length >= r.concluidos;
    };
    pintar();
    corpo.replaceChildren(abas(TITULO, [["abertos", t("Abertos · {n}", { n: r.abertos })], ["concluidos", t("Concluídos")]], situacao, listar),
      el("section", { class: "card dv-cartao" }, quadro, mais));
  }
}

const quem = (p) => pessoa({ nome: p.nome, departamento: p.departamento });
const abrir = (p, texto, classe) => el("a", { class: `btn ${classe}`, href: `${ROTA}/${p.id}`, "aria-label": `${texto}: ${p.nome}` }, texto);

function linhaAberta(p) {
  return [quem(p), quandoSai(p),
    [p.faltam.length || !p.incompletos.length ? nomesDosItens(p.faltam) : "", ...p.incompletos.map((x) => el(p.faltam.length ? "small" : "div", {}, faltaNoAparelho(x.codigo, x.falta))), p.recebidos ? el("small", {}, plural(p.itens, "{r} de {n} já devolvido", "{r} de {n} já devolvidos", { r: p.recebidos })) : ""],
    [seloDoPedido(p), p.pedido_do_rh ? "" : el("small", {}, t("RH não pediu"))],
    abrir(p, pode() ? t("Conferir") : t("Ver"), p.situacao === "atrasado" ? "filled" : "outline")];
}

function linhaConcluida(p) {
  const faltou = p.faltam.length || p.incompletos.length;
  return [quem(p), quandoSai(p), plural(p.itens, "{r} de {n} devolvido", "{r} de {n} devolvidos", { r: p.recebidos }),
    [seloDoPedido(p), faltou ? el("small", {}, t("com pendência")) : ""], abrir(p, t("Ver"), "text")];
}

/** Já saiu do AD com equipamento e ninguém abriu solicitação: a TI começa por aqui. */
function linhaSemPedido(p) {
  const botao = pode() ? el("button", { type: "button", class: "btn outline", "aria-label": `${t("Conferir")}: ${p.nome}`, onclick: async () => {
    botao.disabled = true;
    try {
      const novo = await api.request("POST", `/desligamentos/sem-pedido/${p.funcionario_id}`, { enfileirar: false });
      avisarMudanca();
      location.hash = `${ROTA}/${novo.id}`;
    } catch (e) { botao.disabled = false; mostrarErro(e, t("abrir a conferência")); }
  } }, t("Conferir")) : null;
  const nota = !p.encontrado ? t("não está mais no AD") : p.desligado_em ? t("fora do AD desde {data}", { data: fmtDate(p.desligado_em) }) : t("fora do AD");
  return [quem(p), [el("b", {}, t("Sem data")), el("small", {}, nota)], nomesDosItens(p.faltam),
    el("span", { class: "ac-et satelite" }, t("RH não pediu")), botao || ""];
}

// ---------------------------------------------------------------------------
// Conferência
// ---------------------------------------------------------------------------
const ESCOLHAS = [["devolvido", t("Devolvido")], ["dano", t("Com dano")], ["faltando", t("Não devolvido")]];
const nomeDoItem = (i) => [i.patrimonio, i.nome].filter(Boolean).join(" · ");

async function mostrarPedido(root, id) {
  carregando(root);
  let p;
  try { p = await api.get(`/desligamentos/${id}`); } catch (e) { if (root.isConnected) naoAbriu(root, ROTA, TITULO, e); return; }
  if (!root.isConnected) return;
  const numero = t("Solicitação nº {n}", { n: id });
  let respostas = new Map(), incompletos = new Map();
  desenhar();

  function desenhar() {
    if (["concluido", "cancelado"].includes(p.situacao)) {
      root.replaceChildren(topo(numero, trilha(ROTA, TITULO, p.nome), p.situacao === "concluido" ? botaoComprovante("/desligamentos", id) : null), detalhe(p));
      return;
    }
    if (!pode()) { root.replaceChildren(topo(numero, trilha(ROTA, TITULO, p.nome)), detalhe(p)); return; }
    desenharConferencia();
  }

  function desenharConferencia() {
    const itens = itensDoPedido(p), abertos = itens.filter((i) => !RECEBIDO.includes(i.situacao));
    // O celular que já voltou, mas ainda não ficou pronto para outra pessoa.
    incompletos = new Map(itens.filter((i) => i.liberado && RECEBIDO.includes(i.situacao) && i.aparelho.some((v) => !v.ok))
      .map((i) => [i.id, i.aparelho.map((v) => ({ ...v, feito: v.ok }))]));
    const conferiveis = abertos.filter((i) => i.liberado);
    respostas = new Map(conferiveis.map((i) => [i.id, { situacao: i.situacao === "faltando" ? "faltando" : null, observacao: i.observacao || "",
      acessorios: new Map(i.conferir.map((rotulo) => [rotulo, true])), aparelho: i.aparelho.map((v) => ({ ...v })), lido: null }]));
    const cartoes = new Map(itens.map((i) => [i.id, cartao(i)]));

    const contagem = el("tbody", {}), falta = el("p", { class: "muted dv-nota" }), noAparelho = el("div", {});
    const salvar = el("button", { type: "button", class: "btn filled dv-largo", onclick: () => gravar(salvar) });
    const encerrar = el("button", { type: "button", class: "btn text dv-largo", onclick: () => pedirJustificativa() }, t("Encerrar com pendência"));
    const situacaoAgora = (i) => respostas.get(i.id)?.situacao || i.situacao;

    function atualizar() {
      const conta = (s) => itens.filter((i) => situacaoAgora(i) === s).length;
      const linhas = [...ESCOLHAS.map(([valor, nome]) => [nome, conta(valor)]), [t("A conferir"), conta("pendente")]];
      contagem.replaceChildren(...linhas.map(([nome, n]) => el("tr", {}, el("td", {}, nome), el("td", {}, el("b", {}, String(n))))));
      const faltam = itens.filter((i) => !RECEBIDO.includes(situacaoAgora(i)));
      const semTerminar = itens.map((i) => [i, incompletos.get(i.id) || (RECEBIDO.includes(respostas.get(i.id)?.situacao) ? respostas.get(i.id).aparelho : [])])
        .filter(([, lista]) => lista.some((v) => !v.ok));
      noAparelho.replaceChildren(...semTerminar.map(([i, lista]) => el("p", { class: "dv-nota dv-falta" }, faltaNoAparelho(i.patrimonio || i.nome, lista))));
      falta.textContent = !faltam.length && semTerminar.length ? t("O pedido continua aberto até completar ou até a TI encerrar com justificativa.") : !faltam.length ? t("Ao salvar, o pedido se conclui e o comprovante fica pronto.")
        : plural(faltam.length, "Falta: {itens}. O pedido continua aberto até chegar ou até a TI encerrar com justificativa.",
          "Faltam: {itens}. O pedido continua aberto até chegarem ou até a TI encerrar com justificativa.", { itens: faltam.map((i) => i.patrimonio || i.nome).join(", ") });
      salvar.textContent = abertos.length || incompletos.size ? t("Salvar conferência") : t("Concluir solicitação");
      salvar.disabled = (abertos.length > 0 || incompletos.size > 0) && !mudancas().length;
      encerrar.hidden = !faltam.length && !semTerminar.length;
    }

    function cartao(i) {
      const r = respostas.get(i.id), daRh = !i.patrimonio && i.origem === "rh";
      const etiqueta = el("small", {}), pe = el("div", {});
      const mostrarEtiqueta = () => {
        const lido = r?.lido || i.lido_em;
        etiqueta.textContent = [daRh ? t("Informado pelo RH") : i.tipo, i.imei ? `IMEI ${fmtImei(i.imei)}` : null, lido ? t("etiqueta lida às {hora}", { hora: hora(lido) }) : null].filter(Boolean).join(" · ");
      };
      mostrarEtiqueta();
      const no = el("article", { class: "dv-item" }, el("div", { class: "dv-cab" },
        el("div", { class: "dv-pessoa" }, iconeDoItem(i), el("div", {}, el("b", {}, nomeDoItem(i)), etiqueta)), r ? null : seloDoItem(i)), pe);
      if (!r) {
        pe.append(el("p", { class: "muted dv-nota" }, RECEBIDO.includes(i.situacao)
          ? [t("Conferido por {nome} em {quando}", { nome: i.conferido_por || "—", quando: dataHora(i.conferido_em) }), i.observacao].filter(Boolean).join(" · ")
          : t("É de outro inventário. Quem tem acesso a ele faz esta conferência.")));
        if (incompletos.has(i.id)) pe.append(listaDoAparelho(incompletos.get(i.id)));
        return { no };
      }
      const dano = el("input", { type: "text", maxlength: 500, value: r.observacao, autocomplete: "off", placeholder: t("Ex.: risco na tela"),
        "aria-label": t("Qual é o dano?"), oninput: () => { r.observacao = dano.value; destinoAgora(); atualizar(); } });
      const checklist = el("div", { class: "dv-opcoes dv-check", role: "group", "aria-label": t("Acessórios e estado") }, ...i.conferir.map((rotulo) => {
        const b = el("button", { type: "button", onclick: () => { r.acessorios.set(rotulo, !r.acessorios.get(rotulo)); pintar(); } });
        const pintar = () => {
          const ok = r.acessorios.get(rotulo);
          b.replaceChildren(ic16(ok ? "check" : "close"), rotulo);
          b.className = ok ? "" : "nao";
          b.setAttribute("aria-pressed", String(ok));
        };
        pintar();
        return b;
      }));
      const doAparelho = r.aparelho.length ? listaDoAparelho(r.aparelho) : null;
      const destino = el("p", { class: "muted dv-nota" });
      const destinoAgora = () => { destino.textContent = r.situacao ? `→ ${paraOndeVai(i, r, daRh)}` : t("Marque como o item chegou."); };
      const mostrar = () => {
        dano.hidden = r.situacao !== "dano";
        checklist.hidden = !RECEBIDO.includes(r.situacao) || !i.conferir.length;
        if (doAparelho) doAparelho.hidden = !RECEBIDO.includes(r.situacao);
        destinoAgora();
      };
      let escolha;
      const pintarEscolha = () => {
        const nova = opcoes(nomeDoItem(i), ESCOLHAS, r.situacao, (v) => {
          r.situacao = v;
          mostrar(); atualizar();
          if (v === "dano") dano.focus();
        }, { dano: "alerta", faltando: "ruim" });
        if (escolha) escolha.replaceWith(nova);
        escolha = nova;
      };
      pintarEscolha();
      pe.append(...[escolha, dano, doAparelho, checklist, destino].filter(Boolean));
      mostrar();
      return { no, lido() {
        r.lido = new Date().toISOString();
        if (r.situacao !== "dano") r.situacao = "devolvido";
        pintarEscolha(); mostrar(); mostrarEtiqueta(); atualizar();
      } };
    }

    /** Conta removida, aparelho apagado e chip. O que já foi gravado não volta atrás. */
    function listaDoAparelho(lista) {
      return el("div", { class: "dv-aparelho", role: "group", "aria-label": t("O que conferir no aparelho") }, ...lista.map((v) => {
        const [titulo, porque] = textoDaVerificacao(v);
        return el("label", {}, el("input", { type: "checkbox", checked: v.ok || null, disabled: v.feito || null, onchange: (e) => { v.ok = e.target.checked; atualizar(); } }),
          el("span", {}, el("b", {}, titulo), el("small", {}, porque)));
      }));
    }

    function pedirJustificativa() {
      const texto = el("textarea", { id: "dv-just", rows: 3, required: true, minlength: 5, maxlength: 500, placeholder: t("Ex.: perdido; o gestor já foi avisado") });
      dialog({ title: t("Encerrar com pendência"), fixa: true,
        body: el("div", {}, el("p", { class: "muted" }, t("O que não voltou continua no nome da pessoa e o RH é avisado. O que você já marcou aqui é salvo junto.")),
          el("div", { class: "field" }, el("label", { for: "dv-just" }, t("Justificativa") + " *"), texto)),
        actions: [{ label: t("Voltar"), variant: "text" }, { label: t("Encerrar com pendência"), variant: "filled", onClick: async (fechar) => {
          texto.value = texto.value.trim();
          if (!texto.reportValidity()) return;
          if (texto.value.length < 5) { toast(t("Escreva a justificativa.")); texto.focus(); return; }
          if (mudancas().length && !await gravar(null)) return;
          if (p.situacao !== "concluido") {
            try { p = await api.request("POST", `/desligamentos/${id}/encerrar`, { body: { justificativa: texto.value }, enfileirar: false }); }
            catch (e) { mostrarErro(e, t("encerrar a solicitação")); return; }
          }
          fechar();
          avisarMudanca();
          toast(t("Solicitação encerrada"));
          desenhar();
        } }] });
    }

    atualizar();
    root.replaceChildren(
      topo(t("Conferir devolução"), trilha(ROTA, TITULO, numero), conferiveis.some((i) => i.patrimonio || i.numero_serie)
        ? el("button", { type: "button", class: "btn outline", html: icon("qr", 18), onclick: () => lerEtiquetas(id, cartoes) }, t("Ler QR code")) : null),
      el("div", { class: "dv-duo" },
        el("section", { class: "card dv-cartao" },
          el("div", { class: "dv-cab" }, pessoa(p, true), el("span", { class: "dv-saida" }, t("Data da saída") + ": ", el("b", {}, dataHora(p.saida_em)), " ", seloDoPedido(p))),
          p.recado ? el("div", { class: "fn-faixa" }, el("span", { class: "fn-ic", html: icon("info", 18) }), el("span", {}, el("b", {}, t("Recado do RH:")), " ", p.recado)) : null,
          ...(itens.length ? [...cartoes.values()].map((c) => c.no) : [el("p", { class: "muted" }, t("Nenhum equipamento no nome desta pessoa."))])),
        el("section", { class: "card dv-cartao" }, el("h2", {}, t("Resumo")), el("table", { class: "dv-resumo" }, contagem), noAparelho, falta, salvar, encerrar)));
  }

  /** Só o que mudou desde a última conferência. */
  function mudancas() {
    const marcadas = (lista) => Object.fromEntries(lista.map((v) => [v.chave, v.ok]));
    const completados = p.lista.filter((i) => incompletos.get(i.id)?.some((v) => v.ok && !v.feito))
      .map((i) => ({ id: i.id, situacao: i.situacao, aparelho: marcadas(incompletos.get(i.id)) }));
    return [...completados, ...p.lista.filter((i) => {
      const r = respostas.get(i.id);
      return r?.situacao && (r.situacao !== i.situacao || r.lido);
    }).map((i) => {
      const r = respostas.get(i.id);
      return { id: i.id, situacao: r.situacao, observacao: r.situacao === "dano" ? r.observacao.trim() : "", lido: Boolean(r.lido),
        aparelho: RECEBIDO.includes(r.situacao) ? marcadas(r.aparelho) : {},
        acessorios: RECEBIDO.includes(r.situacao) ? [...r.acessorios].map(([rotulo, ok]) => ({ rotulo, ok })) : [] };
    })];
  }

  async function gravar(botao) {
    const itens = mudancas(), semDano = itens.find((i) => i.situacao === "dano" && !i.observacao && !incompletos.has(i.id));
    if (semDano) { toast(t("Escreva qual é o dano de {item}.", { item: nomeDoItem(p.lista.find((i) => i.id === semDano.id)) })); return false; }
    if (botao) botao.disabled = true;
    try {
      p = await api.request("POST", `/desligamentos/${id}/conferir`, { body: { itens }, enfileirar: false });
    } catch (e) {
      if (botao) botao.disabled = false;
      mostrarErro(e, t("salvar a conferência"));
      return false;
    }
    avisarMudanca();
    // Com a janela da justificativa aberta, quem chama redesenha no fim.
    if (botao) toast(p.situacao === "concluido" ? t("Devolução concluída. O comprovante está pronto.") : t("Conferência salva"));
    if (root.isConnected) desenhar();
    return true;
  }
}

const ic16 = (nome) => el("span", { class: "fn-ic", html: icon(nome, 14) });

function paraOndeVai(i, r, daRh) {
  if (r.situacao === "faltando") return daRh ? t("Fica registrado que não voltou") : t("Continua no nome da pessoa · o RH é avisado");
  if (r.situacao === "dano") {
    const nota = r.observacao.trim();
    return (daRh ? t("Fica registrado que voltou com dano") : t("Vai para manutenção")) + (nota ? ` · “${nota}”` : "");
  }
  if (daRh) return t("Fica registrado que voltou");
  return i.no_conserto ? t("Já está na manutenção · sai do nome da pessoa") : t("Volta para o estoque");
}

/** Lê uma etiqueta atrás da outra; cada uma marca o item como devolvido. */
function lerEtiquetas(id, cartoes) {
  const caixa = el("div", { class: "lt-camera" }), retorno = el("p", { class: "muted dv-nota", role: "status" });
  const codigo = el("input", { type: "text", autocomplete: "off", spellcheck: "false", placeholder: t("Patrimônio ou nº de série"), "aria-label": t("Patrimônio ou nº de série") });
  const ler = async (texto) => {
    const lido = texto.trim();
    if (!lido) return;
    try {
      const { item_id } = await api.request("POST", `/desligamentos/${id}/codigo`, { body: { codigo: lido }, enfileirar: false });
      const alvo = cartoes.get(item_id);
      alvo?.lido?.();
      retorno.textContent = `${alvo?.no.querySelector("b").textContent}: ${alvo?.lido ? t("etiqueta lida") : t("já conferido")}`;
      codigo.value = "";
    } catch (e) { retorno.textContent = tServidor(e.message); }
  };
  dialog({ title: t("Ler QR code"), fixa: true,
    body: el("div", { class: "dv-leitor" }, caixa, el("form", { class: "ac-rede", onsubmit: (e) => { e.preventDefault(); ler(codigo.value); } }, codigo,
      el("button", { type: "submit", class: "btn outline" }, t("Confirmar"))), retorno),
    actions: [{ label: t("Pronto"), variant: "filled", onClick: (fechar) => { stopScanner(); fechar(); } }] });
  desenharCamera(caixa, ler);
  if ("BarcodeDetector" in window) ligarCamera(caixa, ler);
  else codigo.focus();
}
