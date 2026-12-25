import { api } from "../api.js";
import { ctx } from "../context.js";
import { el, mostrarErro, skeleton, toast } from "../ui.js";
import { t } from "../idioma.js";

const caminho = "/admin/config/ollama";
const caminhoPolitica = caminho + "/politica";
const origens = {
  administracao: t("Configuração salva no Nexus"),
  ambiente: t("Configuração da stack"),
  sem_configuracao: t("Sem configuração"),
};

/** Liga e desliga o chat na hora. O prazo do histórico tem o seu próprio botão de salvar. */
function cartaoAcesso(politica) {
  const ativo = el("input", { type: "checkbox", role: "switch", checked: politica.chat_ativo });
  const situacao = el("span", { class: "badge" });
  const aviso = el("p", { class: "muted", role: "status" });
  const mostrar = () => {
    ativo.checked = politica.chat_ativo;
    situacao.textContent = politica.chat_ativo ? t("Ligado") : t("Desligado");
    aviso.textContent = politica.chat_ativo
      ? t("O chat aparece para as contas autorizadas em Usuários & Permissões.")
      : t("O chat está oculto para todas as contas. A configuração e o histórico continuam guardados.");
  };
  ativo.onchange = async () => {
    const ligar = ativo.checked;
    ativo.disabled = true;
    aviso.textContent = ligar ? t("Ligando…") : t("Desligando…");
    try {
      Object.assign(politica, await api.request("PUT", caminhoPolitica,
        { body: { ...politica, chat_ativo: ligar }, enfileirar: false }));
      mostrar();
      ctx.atualizarChat();
      if (ativo.isConnected) toast(ligar ? t("Chat ligado") : t("Chat desligado"));
    } catch (erro) {
      mostrar();
      aviso.textContent = erro.message;
    } finally {
      ativo.disabled = false;
    }
  };
  mostrar();
  return el("section", { class: "card" },
    el("div", { class: "row between ia-topo" }, el("h2", { class: "section-title" }, t("Chat no sistema")), situacao),
    el("label", { class: "switch ag-chave" }, ativo, el("span", {}, t("Habilitar o chat do assistente"))),
    aviso);
}

function formularioRetencao(politica) {
  const dias = el("input", { name: "historico_dias", id: "ollama-retencao", type: "number", min: 1, max: 3650, step: 1,
    value: politica.historico_dias ?? "", placeholder: t("Sem expiração"), "aria-describedby": "ollama-retencao-dica" });
  const aviso = el("p", { class: "muted", role: "status" });
  const salvar = el("button", { type: "submit", class: "btn filled" }, t("Salvar prazo"));
  return el("form", { class: "card", onsubmit: async ev => {
    ev.preventDefault();
    if (salvar.disabled) return;
    const historico_dias = dias.value === "" ? null : dias.valueAsNumber;
    dias.disabled = salvar.disabled = true;
    aviso.textContent = t("Salvando…");
    try {
      Object.assign(politica, await api.request("PUT", caminhoPolitica,
        { body: { ...politica, historico_dias }, enfileirar: false }));
      aviso.textContent = historico_dias ? t("Mensagens com mais de {historico_dias} dias são excluídas.", { historico_dias }) : t("Mensagens mantidas sem expiração.");
      if (salvar.isConnected) toast(t("Prazo do histórico salvo"));
    } catch (erro) {
      aviso.textContent = erro.message;
    } finally {
      dias.disabled = salvar.disabled = false;
    }
  } },
    el("h2", { class: "section-title" }, t("Histórico das conversas")),
    el("div", { class: "field" },
      el("label", { for: "ollama-retencao" }, t("Manter mensagens do histórico por quantos dias?")), dias,
      el("span", { class: "hint", id: "ollama-retencao-dica" },
        t("Deixe vazio para manter sem expiração. Ao salvar um prazo, mensagens mais antigas que ele são excluídas e o Nexus continua fazendo a limpeza automaticamente."))),
    aviso, salvar);
}

function formularioOllama(cfg, ativar) {
  const origem = el("span", { class: "badge" }, origens[cfg.origem]);
  const url = el("input", { id: "ollama-url", type: "url", required: true, maxlength: 500,
    value: cfg.url, placeholder: "http://192.168.7.50:11434", "aria-describedby": "ollama-url-dica" });
  const modelo = el("select", { id: "ollama-modelo", disabled: true });
  const testar = el("button", { type: "button", class: "btn tonal" }, t("Testar conexão"));
  const salvar = el("button", { type: "submit", class: "btn filled", disabled: true }, t("Salvar configuração"));
  const status = el("p", { class: "muted", role: "status" });
  let modelos = [];
  let trabalhando = false;

  function atualizarBotoes() {
    url.disabled = trabalhando;
    testar.disabled = trabalhando;
    modelo.disabled = trabalhando || !modelos.length;
    salvar.disabled = trabalhando || !modelos.includes(modelo.value);
  }

  function exibirModeloAtual() {
    modelo.replaceChildren(el("option", { value: "" },
      cfg.url && cfg.modelo ? t("Em uso: {modelo}", { modelo: cfg.modelo }) : t("Teste a conexão para carregar os modelos")));
  }

  const form = el("form", { class: "card" },
    el("div", { class: "row between ia-topo" }, el("h2", { class: "section-title" }, "Ollama"), origem),
    el("p", { class: "muted" }, t("Configure o servidor e o modelo usados pelo chat do inventário.")),
    el("div", { class: "form-grid" },
      el("div", { class: "field" },
        el("label", { for: "ollama-url" }, t("Endereço do Ollama")),
        url,
        el("span", { class: "hint", id: "ollama-url-dica" }, t("Use o IP privado ou o nome de rede do computador com Ollama."))),
      el("div", { class: "field" },
        el("label", { for: "ollama-modelo" }, t("Modelo")),
        modelo,
        el("span", { class: "hint" }, t("Escolha um modelo com suporte a ferramentas, como qwen3:32b.")))),
    status,
    el("div", { class: "row", style: "flex-wrap:wrap" }, testar, salvar));

  url.addEventListener("input", () => {
    modelos = [];
    status.textContent = "";
    exibirModeloAtual();
    atualizarBotoes();
  });
  modelo.addEventListener("change", atualizarBotoes);
  testar.addEventListener("click", async () => {
    if (!url.reportValidity()) return;
    const preferido = modelo.value || cfg.modelo;
    modelos = [];
    exibirModeloAtual();
    trabalhando = true;
    atualizarBotoes();
    status.textContent = t("Testando a partir do servidor Nexus…");
    try {
      const dados = await api.request("POST", caminho + "/testar", { body: { url: url.value }, enfileirar: false });
      modelos = dados.modelos;
      if (modelos.length) {
        modelo.replaceChildren(el("option", { value: "" }, t("Selecione um modelo")),
          ...modelos.map(nome => el("option", { value: nome }, nome)));
        modelo.value = modelos.includes(preferido) ? preferido : "";
      }
      status.textContent = modelos.length
        ? t("Conexão confirmada. Selecione um modelo e salve.")
        : t("Conexão confirmada. O servidor Ollama ainda não tem modelos instalados.");
    } catch (erro) {
      status.textContent = erro.message;
    } finally {
      trabalhando = false;
      atualizarBotoes();
    }
  });
  form.addEventListener("submit", async ev => {
    ev.preventDefault();
    if (salvar.disabled) return;
    trabalhando = true;
    atualizarBotoes();
    status.textContent = t("Salvando configuração…");
    try {
      cfg = await api.request("PUT", caminho, { body: { url: url.value, modelo: modelo.value }, enfileirar: false });
      url.value = cfg.url;
      origem.textContent = origens[cfg.origem];
      await ativar();
      status.textContent = t("Configuração salva. O chat já pode usar o modelo selecionado.");
      if (form.isConnected) toast(t("Configuração do Ollama salva"));
    } catch (erro) {
      status.textContent = erro.message;
      if (form.isConnected && erro.campos?.length) mostrarErro(erro);
    } finally {
      trabalhando = false;
      atualizarBotoes();
    }
  });

  exibirModeloAtual();
  return form;
}

const caminhoAgente = "/admin/config/agente-ia";
const provedores = { ollama: "Ollama", openai: "OpenAI", openrouter: "OpenRouter" };

function formularioExterno(provedor, config, salvarConfig) {
  const configurado = config.provedor_externo === provedor && config.token_salvo;
  const modelo = el("input", { id: "ia-modelo-externo", required: true, maxlength: 250,
    value: config.provedor_externo === provedor ? config.modelo_externo || "" : "" });
  const token = el("input", { id: "ia-token-externo", type: "password", maxlength: 512,
    required: !configurado, autocomplete: "new-password", placeholder: configurado ? t("Chave salva") : t("Cole a chave de API") });
  const status = el("p", { class: "muted", role: "status" });
  const testar = el("button", { type: "button", class: "btn tonal" }, t("Testar conexão"));
  const salvar = el("button", { type: "submit", class: "btn filled" }, t("Salvar e ativar"));
  const form = el("form", { class: "card" },
    el("h2", { class: "section-title" }, provedores[provedor]),
    el("p", { class: "muted" }, t("Neste modo, as perguntas e os trechos de resultados usados para compor as respostas são enviados ao provedor externo.")),
    el("div", { class: "form-grid" },
      el("div", { class: "field" }, el("label", { for: modelo.id }, t("Identificador do modelo")), modelo,
        el("span", { class: "hint" }, t("Informe o identificador de um modelo com suporte a chamadas de ferramentas."))),
      el("div", { class: "field" }, el("label", { for: token.id }, t("Chave de API")), token,
        configurado ? el("span", { class: "hint" }, t("Deixe vazio para continuar usando a chave salva.")) : null)),
    status, el("div", { class: "row", style: "flex-wrap:wrap" }, testar, salvar));

  async function executar(ativar) {
    if (!form.reportValidity() || testar.disabled) return;
    const body = { provedor, modelo: modelo.value.trim(), token: token.value.trim() || null };
    modelo.disabled = token.disabled = testar.disabled = salvar.disabled = true;
    status.textContent = ativar ? t("Validando e salvando…") : t("Testando modelo e chave a partir do servidor Nexus…");
    try {
      const dados = await api.request(ativar ? "PUT" : "POST", caminhoAgente + (ativar ? "/externa" : "/externa/testar"),
        { body, enfileirar: false });
      if (ativar) salvarConfig(dados, t("Provedor externo ativado"));
      else status.textContent = t("Conexão confirmada. O modelo respondeu à chamada de ferramenta.");
    } catch (erro) {
      status.textContent = erro.message;
    } finally {
      modelo.disabled = token.disabled = testar.disabled = salvar.disabled = false;
    }
  }
  testar.onclick = () => executar(false);
  form.onsubmit = (evento) => { evento.preventDefault(); executar(true); };
  return form;
}

export async function renderAgenteIA(root) {
  root.replaceChildren(skeleton(3));
  let ollama;
  let politica;
  let config;
  try {
    [ollama, politica, config] = await Promise.all([api.get(caminho), api.get(caminhoPolitica), api.get(caminhoAgente)]);
  } catch (erro) {
    root.replaceChildren(el("div", { class: "card" }, el("p", {}, erro.message),
      el("button", { type: "button", class: "btn tonal", onclick: () => renderAgenteIA(root) }, t("Tentar novamente"))));
    return;
  }
  const provedor = el("select", { id: "ia-provedor" },
    ...Object.entries(provedores).map(([chave, nome]) => el("option", { value: chave }, nome)));
  provedor.value = config.provedor;
  const ativo = el("span", { class: "badge", role: "status" });
  const recado = el("p", { class: "muted", role: "status" });
  const painel = el("div", { class: "ia-painel" });
  const usarOllama = el("button", { type: "button", class: "btn tonal" }, t("Usar configuração atual do Ollama"));
  const remover = el("button", { type: "button", class: "btn outline" }, t("Remover chave externa"));
  const local = formularioOllama(ollama, async () => {
    if (config.provedor !== "ollama") await selecionarLocal();
  });

  function mostrar() {
    ativo.textContent = t("Em uso: {provedores}", { provedores: provedores[config.provedor] });
    remover.hidden = !config.provedor_externo;
    usarOllama.hidden = provedor.value !== "ollama" || config.provedor === "ollama";
    if (provedor.value === "ollama" && painel.firstChild === local) return;
    painel.replaceChildren(provedor.value === "ollama" ? local : formularioExterno(provedor.value, config, concluir));
  }
  function concluir(dados, mensagem) {
    config = dados;
    provedor.value = config.provedor;
    mostrar();
    ctx.atualizarChat();
    if (root.isConnected) toast(mensagem);
  }
  async function selecionarLocal() {
    concluir(await api.request("PUT", caminhoAgente, { body: { provedor: "ollama" }, enfileirar: false }), t("Ollama ativado"));
  }
  async function acaoDoProvedor(botao, operacao) {
    botao.disabled = true;
    recado.textContent = "";
    try { await operacao(); }
    catch (erro) { recado.textContent = erro.message; }
    finally { botao.disabled = false; }
  }
  usarOllama.onclick = () => acaoDoProvedor(usarOllama, selecionarLocal);
  remover.onclick = () => {
    if (window.confirm(t("Remover a chave externa e voltar a usar o Ollama?"))) {
      acaoDoProvedor(remover, async () => {
        concluir(await api.request("DELETE", caminhoAgente + "/externa", { enfileirar: false }), t("Chave externa removida"));
      });
    }
  };
  provedor.onchange = () => { recado.textContent = ""; mostrar(); };
  mostrar();
  root.replaceChildren(
    cartaoAcesso(politica),
    el("section", { class: "card" },
      el("div", { class: "row between ia-topo" }, el("h2", { class: "section-title" }, t("Provedor do chat")), ativo),
      el("div", { class: "field" }, el("label", { for: provedor.id }, t("Provedor")), provedor),
      el("div", { class: "row ia-acoes", style: "flex-wrap:wrap" }, usarOllama, remover), recado),
    painel, formularioRetencao(politica));
}
