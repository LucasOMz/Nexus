import { api } from "./api.js";
import { baixarCsv } from "./chat_ia_csv.js";
import { ctx } from "./context.js";
import { ehDeInventario } from "./niveis.js";
import { state } from "./state.js";
import { el, icon } from "./ui.js";
import { IDIOMA, LOCALE, LOCALE_NUMEROS, numeroDoServidor, t, tServidor } from "./idioma.js";

const numero = new Intl.NumberFormat(LOCALE_NUMEROS);
const dataConversa = new Intl.DateTimeFormat(LOCALE, { dateStyle: "short", timeStyle: "short" });
const atributosTecnicos = {
  ram_gb: ["RAM", " GB"],
  armazenamento_gb: [t("Armazenamento"), " GB"],
  cpu: [t("Processador"), ""],
  so: [t("Sistema operacional"), ""],
};

// Campos em que o valor é uma palavra do sistema, e não um dado cadastrado pela empresa.
const camposDoSistema = /^(Status|Situação|Prioridade|Tipo|Inventário|Colorida|Comunicação|Estado|Evento|Conta ativa|Suprimento|Momento|Primeiro login)/;

// O servidor descreve em português como entendeu a pergunta. Aqui cada pedaço é traduzido, sem tocar no que a empresa cadastrou.
const COMPARACOES = [
  ["diferente de ", t("diferente de {valor}")], ["começa com ", t("começa com {valor}")], ["desde ", t("desde {valor}")],
  ["antes de ", t("antes de {valor}")], ["depois de ", t("depois de {valor}")], ["até ", t("até {valor}")],
  ["no mínimo ", t("no mínimo {valor}")], ["no máximo ", t("no máximo {valor}")], ["acima de ", t("acima de {valor}")],
  ["abaixo de ", t("abaixo de {valor}")], ["anterior a ", t("anterior a {valor}")], ["a partir de ", t("a partir de {valor}")], ["em ", t("em {valor}")],
];

function comparacao(texto, doSistema) {
  if (["sem cadastro", "preenchido", "com nível lido"].includes(texto) || (doSistema && !texto.startsWith("diferente de "))) return tServidor(texto);
  const [inicio, frase] = COMPARACOES.find(([p]) => texto.startsWith(p)) || [];
  if (!inicio) return texto;
  const valor = texto.slice(inicio.length);
  return frase.replace("{valor}", () => (doSistema ? tServidor(valor) : valor));
}

/** "Início" também é o nome da tela inicial; aqui é a data do contrato ou do empréstimo. */
const nomeDoCampo = (campo) => (campo === "Início" ? t("Início da vigência") : tServidor(campo));

function criterio(texto) {
  if (IDIOMA === "pt") return texto;
  const programa = /^(Com|Sem) (.+?)(?: versão (.+))?$/.exec(texto);
  if (programa) {
    const [, tem, nome, versao] = programa;
    return (tem === "Sem" ? t("Sem {nome}", { nome }) : t("Com {nome}", { nome })) + (versao ? ` ${t("versão {versao}", { versao: comparacao(versao) })}` : "");
  }
  const nivel = /^(.+?) ((?:diferente de|no mínimo|no máximo|acima de|abaixo de|em) [\d.,]+%|com nível lido)$/.exec(texto);
  if (nivel) return `${tServidor(nivel[1])} ${comparacao(nivel[2])}`;
  const campo = /^([^:]+): ([^]*)$/.exec(texto);
  return campo ? `${nomeDoCampo(campo[1])}: ${comparacao(campo[2], camposDoSistema.test(campo[1]))}` : texto;
}

function respostaDoServidor(texto) {
  if (IDIOMA === "pt" || !texto) return texto;
  const [, resumo, filtros, resto = ""] = /^([^]*?) Critérios: ([^]*?)\.((?: Mostrando | Não há | Suprimentos sem )[^]*)?$/.exec(texto) || [null, texto];
  const total = /^([^:.\n]{2,60}): ([\d.,]+) (valores diferentes|\S+)\.$/.exec(resumo);
  const frase = total ? `${tServidor(total[1])}: ${numeroDoServidor(total[2])} ${tServidor(total[3])}.` : resumo.split(/(?<=[.?]) /).map((parte) => {
    const traduzida = tServidor(parte);
    return parte.endsWith(".") && (traduzida === parte || parte.includes(" · ")) ? `${tServidor(parte.slice(0, -1))}.` : traduzida;
  }).join(" ");
  return frase + (filtros ? ` ${t("Critérios")}: ${filtros.split(" · ").map(criterio).join(" · ")}.` : "") + resto.replace(/[^.]+\./g, (f) => ` ${tServidor(f.trim())}`);
}

function tituloDoGrupo(texto) {
  if (IDIOMA === "pt" || !texto.startsWith("Por ")) return tServidor(texto);
  return t("Por {campos}", { campos: texto.slice(4).split(" e ").map((c) => tServidor(c[0].toUpperCase() + c.slice(1)).toLowerCase()).join(" · ") });
}

function rotuloSoftware({ situacao, nome, versao }) {
  return (situacao === "ausente" ? t("Sem {nome}", { nome }) : nome) + (versao ? " · " + t("versão {versao}", { versao }) : "");
}

function botaoIcone(icone, rotulo, classe, tipo = "button") {
  return el("button", { type: tipo, class: classe, title: rotulo, "aria-label": rotulo, html: icon(icone, 20) });
}

function metricas(dados) {
  if ("valor" in dados) return dados.valor == null ? t("Sem valor") : `${numero.format(dados.valor)}${dados.unidade ? tServidor(dados.unidade) : ""}`;
  if (dados.operacao === "percentual" || "percentual" in dados) {
    return dados.percentual === null ? t("Sem equipamentos no grupo")
      : t("{percentual}% · {n} de {total}", { percentual: numero.format(dados.percentual), n: numero.format(dados.correspondentes), total: numero.format(dados.total) });
  }
  return numero.format(dados.total);
}

function listaEquipamentos(dados) {
  if (dados.aviso) return el("p", {}, tServidor(dados.aviso));
  const { equipamentos, total } = dados;
  const lista = el("ul", { class: "chat-ia-lista" });
  for (const ativo of equipamentos) {
    const nome = ativo.hostname || ativo.modelo || t("Equipamento #{id}", { id: ativo.id });
    const detalhes = [ativo.patrimonio ? t("Patrimônio {patrimonio}", { patrimonio: ativo.patrimonio }) : t("Sem patrimônio"),
      ativo.numero_serie, ativo.departamento, ativo.planta];
    const linha = el("li", {}, el("strong", {}, nome), el("small", {}, detalhes.filter(Boolean).join(" · ")));
    for (const campo of dados.atributos || []) {
      const [rotulo, unidade] = dados.rotulos?.[campo] || atributosTecnicos[campo] || [campo, ""];
      const valor = ativo[campo];
      const texto = valor == null || valor === "" ? t("Sem informação cadastrada") : `${valor}${unidade}`;
      linha.append(el("small", {}, `${rotulo} · ${texto}`));
    }
    for (const software of ativo.softwares || []) {
      linha.append(el("small", {}, `${software.nome} · ${software.versao || t("Sem versão registrada")}`));
    }
    for (const item of ativo.suprimentos || []) {
      const lido = item.lido_em ? " · " + t("lido em {dataConversa}", { dataConversa: dataConversa.format(new Date(item.lido_em)) }) : "";
      linha.append(el("small", {}, `${item.nome} · ${numero.format(item.percentual)}%${lido}`));
    }
    lista.append(linha);
  }
  const legenda = total
    ? t("Mostrando {n} de {total} equipamentos", { n: numero.format(equipamentos.length), total: numero.format(total) })
    : t("Nenhum equipamento encontrado.");
  return el("div", {}, el("small", {}, legenda), lista);
}

export function criarChatIa() {
  const elemento = el("aside", { class: "chat-ia", "aria-label": t("Assistente do Nexus") });
  const abrir = botaoIcone("chat", t("Abrir assistente do Nexus"), "chat-ia-toggle");
  abrir.setAttribute("aria-controls", "chat-ia-painel");
  const limpar = botaoIcone("plus", t("Nova conversa"), "chat-ia-acao");
  const historico = botaoIcone("historico", t("Histórico de conversas"), "chat-ia-acao");
  historico.setAttribute("aria-controls", "chat-ia-historico");
  historico.setAttribute("aria-expanded", "false");
  const fechar = botaoIcone("close", t("Fechar chat"), "chat-ia-acao");
  const log = el("div", { class: "chat-ia-log", role: "log", "aria-label": t("Conversa") });
  const listaHistorico = el("div", { id: "chat-ia-historico", class: "chat-ia-log", hidden: true });
  const entrada = el("textarea", { rows: 2, maxlength: 1000, "aria-label": t("Pergunta ao Nexus"), placeholder: t("Pergunte sobre telas, recursos ou dados…") });
  const enviar = botaoIcone("enviar", t("Enviar pergunta"), "chat-ia-enviar", "submit");
  const formulario = el("form", { class: "chat-ia-form" }, entrada, enviar);
  const painel = el("section", { id: "chat-ia-painel", class: "chat-ia-painel", "aria-labelledby": "chat-ia-titulo", hidden: true },
    el("header", { class: "chat-ia-topo" },
      el("h2", { id: "chat-ia-titulo" }, t("Assistente do Nexus")),
      historico, limpar, fechar),
    log, listaHistorico, formulario);
  elemento.append(painel, abrir);

  let escopo;
  let geracao = 0;
  let conversaId = null;
  let requisicaoHistorico = 0;

  function mostrar(visivel) {
    painel.hidden = !visivel;
    abrir.setAttribute("aria-expanded", String(visivel));
    abrir.setAttribute("aria-label", visivel ? t("Fechar assistente do Nexus") : t("Abrir assistente do Nexus"));
    abrir.title = abrir.getAttribute("aria-label");
    abrir.innerHTML = icon(visivel ? "close" : "chat", 24);
    if (visivel) {
      fechar.focus();
      log.scrollTop = log.scrollHeight;
    } else if (elemento.contains(document.activeElement)) {
      abrir.focus();
    }
  }

  function mensagem(texto, classe = "") {
    const bloco = el("div", { class: `chat-ia-mensagem ${classe}` }, texto);
    log.append(bloco);
    log.scrollTop = log.scrollHeight;
    return bloco;
  }

  function reiniciar() {
    geracao++;
    conversaId = null;
    exibirHistorico(false);
    listaHistorico.replaceChildren();
    entrada.value = "";
    enviar.disabled = historico.disabled = limpar.disabled = false;
    log.replaceChildren();
    mensagem(t("Pergunte como usar o Nexus, onde encontrar uma tela ou quais dados estão cadastrados."));
  }

  function exibirHistorico(visivel) {
    requisicaoHistorico++;
    listaHistorico.hidden = !visivel;
    log.hidden = visivel;
    formulario.hidden = visivel;
    historico.setAttribute("aria-expanded", String(visivel));
  }

  function resultado(dados, atual, historica, mensagemId, indice) {
    const bloco = el("div", { class: "chat-ia-resultado" });
    if (dados.tipo === "informacoes") {
      for (const secao of dados.blocos || []) {
        const lista = el("dl", { class: "chat-ia-ficha" });
        for (const [campo, valor] of secao.linhas) lista.append(el("dt", {}, nomeDoCampo(campo)), el("dd", {}, camposDoSistema.test(campo) ? tServidor(valor) : valor));
        bloco.append(el("strong", {}, tituloDoGrupo(secao.titulo)), lista);
      }
      for (const link of dados.links || []) {
        const rota = /^#\/([a-z]+)(?:\?[^#]*)?$/.exec(link.rota);
        if (rota?.[1] !== link.modulo || !state.podeModulo(link.modulo)) continue;
        if (link.dominio && !state.podeInventario(link.dominio)) continue;
        bloco.append(el("a", { class: "chat-ia-ver", href: link.rota, onclick: ev => {
          if (ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) return;
          mostrar(false);
          if (!link.dominio) return;
          ev.preventDefault();
          if (ehDeInventario(rota[1])) { ctx.abrirNoInventario(link.dominio, link.rota.slice(2)); return; }
          if (state.geral) state.filtroGeral = link.dominio;
          location.hash = link.rota;
        } }, tServidor(link.rotulo)));
      }
      return bloco.childNodes.length ? bloco : null;
    }
    if (dados.aviso) {
      bloco.append(el("p", {}, tServidor(dados.aviso)));
      return bloco;
    }
    const cadastros = dados.cadastros_consultados;
    const escopoConsulta = [...(cadastros?.planta || []), ...(cadastros?.departamento || [])];
    // Respostas antigas não trazem os critérios por extenso.
    if (dados.criterios) escopoConsulta.splice(0, escopoConsulta.length, ...dados.criterios.map(criterio));
    const filtrosSoftware = [...(dados.consulta?.softwares || []), ...(dados.consulta?.softwares_numerador || [])];
    if (!dados.criterios) escopoConsulta.push(...filtrosSoftware.map(rotuloSoftware));
    if (escopoConsulta.length) bloco.append(el("small", {}, escopoConsulta.join(" · ")));
    if (filtrosSoftware.some(filtro => filtro.situacao === "ausente")) bloco.append(el("small", {}, t("A ausência considera ativos com software inventariado. Versões desconhecidas não confirmam ausência de uma versão.")));
    for (const nota of dados.observacoes || []) bloco.append(el("small", {}, tServidor(nota)));
    if (dados.operacao !== "listar") bloco.append(el("strong", {}, metricas(dados)), el("small", {}, tServidor(dados.medida) || t("Total da consulta")));
    if (dados.grupos?.length) {
      const grupos = el("ul", { class: "chat-ia-lista chat-ia-grupos" });
      for (const grupo of dados.grupos) {
        grupos.append(el("li", {}, el("span", {}, grupo.valores.map(v => v || t("Sem cadastro")).join(" · ")),
          el("strong", {}, metricas({ ...grupo, unidade: dados.unidade }))));
      }
      bloco.append(grupos);
      if (dados.truncado) bloco.append(el("small", {}, t("Todos os grupos estão disponíveis no CSV.")));
    }
    const primeira = dados.operacao === "listar" ? dados : historica ? null : dados.amostra_equipamentos;
    const detalhe = el("div", {});
    if (primeira) detalhe.append(listaEquipamentos(primeira));
    const proximo = primeira?.proximo ?? (primeira?.equipamentos.length < primeira?.total ? primeira.equipamentos.length : null);
    if ((dados.correspondentes ?? dados.total) > 0 && (!primeira || proximo != null)) {
      const ver = el("button", { type: "button", class: "chat-ia-ver" },
        primeira ? t("Carregar mais equipamentos") : historica ? t("Ver equipamentos atuais") : t("Ver equipamentos"));
      const aviso = el("small", { role: "status" });
      let inicio = proximo ?? 0;
      let carregados = primeira?.equipamentos || [];
      ver.addEventListener("click", async () => {
        ver.disabled = true;
        aviso.textContent = t("Carregando equipamentos…");
        try {
          const lista = await api.get(`/ia/mensagens/${mensagemId}/resultados/${indice}`, { inicio });
          if (atual !== geracao || !elemento.isConnected) return;
          carregados = [...carregados, ...(lista.equipamentos || [])];
          detalhe.replaceChildren(listaEquipamentos({ ...lista, equipamentos: carregados }));
          if (historica) detalhe.prepend(el("small", {}, t("Dados atuais do inventário")));
          aviso.textContent = "";
          inicio = lista.proximo;
          if (inicio == null) ver.remove();
          else ver.textContent = t("Carregar mais equipamentos");
        } catch (erro) {
          if (atual !== geracao || !elemento.isConnected) return;
          aviso.textContent = erro.message || t("Não foi possível carregar os equipamentos.");
        } finally {
          ver.disabled = false;
        }
      });
      bloco.append(detalhe, ver, aviso);
    } else if (primeira) {
      bloco.append(detalhe);
    }
    return bloco;
  }

  function montarResposta(turno, atual, historica = false) {
    const resposta = el("div", { class: "chat-ia-mensagem" }, respostaDoServidor(turno.resposta));
    for (const [indice, item] of turno.resultados.entries()) {
      const conteudo = resultado(item, atual, historica, turno.id, indice);
      if (conteudo) resposta.append(conteudo);
    }
    if (turno.resultados.length) {
      const aviso = el("small", { role: "status" });
      const botao = el("button", { type: "button", class: "chat-ia-ver chat-ia-exportar",
        onclick: async () => {
          botao.disabled = true;
          aviso.textContent = t("Buscando todos os resultados…");
          try {
            const dados = await api.request("GET", `/ia/mensagens/${turno.id}/exportacao`, { prazoMs: 120000 });
            if (atual !== geracao || !resposta.isConnected) return;
            baixarCsv(dados, historica);
            aviso.textContent = "";
          } catch (erro) {
            aviso.textContent = erro.message || t("Não foi possível exportar.");
          } finally {
            botao.disabled = false;
          }
        } }, t("Exportar CSV completo"));
      resposta.append(botao, aviso);
    }
    return resposta;
  }

  async function carregarHistorico(botao, antes) {
    const requisicao = requisicaoHistorico;
    botao.disabled = true;
    try {
      const dados = await api.get("/ia/conversas", { antes_de: antes });
      if (requisicao !== requisicaoHistorico || !elemento.isConnected) return;
      botao.remove();
      for (const item of dados.conversas) {
        listaHistorico.append(el("button", { type: "button", class: "chat-ia-conversa",
          onclick: () => abrirConversa(item.id) },
        el("strong", {}, item.titulo), el("small", {}, dataConversa.format(new Date(item.atualizada_em)))));
      }
      if (!antes && !dados.conversas.length) listaHistorico.append(el("p", {}, t("Nenhuma conversa neste escopo.")));
      if (dados.proximo) listaHistorico.append(el("button", { type: "button", class: "chat-ia-ver",
        onclick: ev => carregarHistorico(ev.currentTarget, dados.proximo) }, t("Mais conversas")));
    } catch (erro) {
      if (requisicao !== requisicaoHistorico || !elemento.isConnected) return;
      botao.disabled = false;
      botao.textContent = t("Tentar carregar conversas");
      listaHistorico.append(el("p", { role: "alert" }, erro.message));
    }
  }

  async function carregarMensagens(id, antes = null) {
    return api.get(`/ia/conversas/${id}`, { antes_de: antes });
  }

  function inserirMensagens(dados) {
    const atual = geracao;
    const fragmento = document.createDocumentFragment();
    if (dados.proximo) {
      const id = conversaId;
      const mais = el("button", { type: "button", class: "chat-ia-ver", onclick: async () => {
        mais.disabled = true;
        try {
          const anteriores = await carregarMensagens(id, dados.proximo);
          if (atual !== geracao || !elemento.isConnected) return;
          const altura = log.scrollHeight;
          mais.remove();
          inserirMensagens(anteriores);
          log.scrollTop += log.scrollHeight - altura;
        } catch {
          mais.textContent = t("Tentar carregar mensagens anteriores");
          mais.disabled = false;
        }
      } }, t("Mensagens anteriores"));
      fragmento.append(mais);
    }
    for (const turno of dados.mensagens) {
      fragmento.append(el("div", { class: "chat-ia-mensagem chat-ia-pergunta" }, turno.pergunta),
        montarResposta(turno, atual, true));
    }
    log.prepend(fragmento);
  }

  async function abrirConversa(id) {
    const requisicao = ++requisicaoHistorico;
    try {
      const dados = await carregarMensagens(id);
      if (requisicao !== requisicaoHistorico || !elemento.isConnected) return;
      reiniciar();
      conversaId = id;
      log.replaceChildren();
      inserirMensagens(dados);
      log.scrollTop = log.scrollHeight;
      entrada.focus();
    } catch (erro) {
      if (requisicao !== requisicaoHistorico || !elemento.isConnected) return;
      listaHistorico.append(el("p", { role: "alert" }, erro.message));
    }
  }

  abrir.addEventListener("click", () => mostrar(painel.hidden));
  fechar.addEventListener("click", () => mostrar(false));
  limpar.addEventListener("click", () => { reiniciar(); entrada.focus(); });
  historico.addEventListener("click", () => {
    const visivel = listaHistorico.hidden;
    exibirHistorico(visivel);
    if (!visivel) return;
    const carregando = el("button", { type: "button", class: "chat-ia-ver",
      onclick: ev => carregarHistorico(ev.currentTarget) }, t("Carregando conversas…"));
    listaHistorico.replaceChildren(carregando);
    carregarHistorico(carregando);
  });
  elemento.addEventListener("keydown", ev => {
    if (ev.key === "Escape" && !painel.hidden) {
      ev.stopPropagation();
      mostrar(false);
    }
  });
  entrada.addEventListener("keydown", ev => {
    if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) {
      ev.preventDefault();
      formulario.requestSubmit();
    }
  });
  formulario.addEventListener("submit", async ev => {
    ev.preventDefault();
    const pergunta = entrada.value.trim();
    if (!pergunta || enviar.disabled) return;
    const atual = geracao;
    const body = { pergunta, conversa_id: conversaId };
    mensagem(pergunta, "chat-ia-pergunta");
    entrada.value = "";
    enviar.disabled = historico.disabled = limpar.disabled = true;
    const aguardando = mensagem(t("Consultando o Nexus…"), "chat-ia-aguarde");
    try {
      const dados = await api.request("POST", "/ia/chat", { body, enfileirar: false, prazoMs: 315000 });
      if (atual !== geracao || !elemento.isConnected) return;
      conversaId = dados.conversa_id;
      aguardando.remove();
      const resposta = montarResposta({ pergunta, ...dados }, atual);
      log.append(resposta);
      log.scrollTop = resposta.offsetTop - log.offsetTop;
    } catch (erro) {
      if (atual !== geracao || !elemento.isConnected) return;
      aguardando.remove();
      mensagem(erro.message || t("Não foi possível consultar o inventário."));
      if (!entrada.value) entrada.value = pergunta;
    } finally {
      if (atual === geracao) enviar.disabled = historico.disabled = limpar.disabled = false;
    }
  });

  mostrar(false);
  return {
    elemento,
    atualizarEscopo() {
      const chave = JSON.stringify([state.user?.id, state.plantaAtiva, state.perms.inventarios, state.perms.modulos]);
      if (chave !== escopo) {
        escopo = chave;
        reiniciar();
      }
    },
  };
}
