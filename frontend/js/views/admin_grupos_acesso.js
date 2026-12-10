import { api } from "../api.js";
import { el, dialog, mostrarErro, skeleton, toast } from "../ui.js";

const ROTA = "/acessos";
const enviarAcesso = (metodo, rota, body) => api.request(metodo, rota, { body, enfileirar: false });
const carregarCatalogo = async () => {
  const dados = await api.get(ROTA + "/catalogo");
  return { ...dados, porChave: new Map(dados.regras.map(r => [r.chave, r])) };
};
const opcoesPlanta = plantas => [["", "Planta principal do usuário"], ...plantas.map(p => [p.id, p.nome])];
const rotuloRegra = (catalogo, regra) => {
  const modulo = catalogo.porChave.get(regra.modulo);
  const acao = modulo?.acoes.find(a => a.chave === regra.acao);
  return `${modulo?.rotulo || regra.modulo} · ${acao?.rotulo || regra.acao}`;
};

function selecionar(itens, valor, rotulo) {
  const campo = el("select", { "aria-label": rotulo },
    ...itens.map(([id, nome]) => el("option", { value: id }, nome)));
  campo.value = String(valor ?? itens[0]?.[0] ?? "");
  return campo;
}

function caixaComRotulo(caixa, texto) {
  return el("label", { class: "acesso-check" }, caixa, el("span", {}, texto));
}

function editorRegras(plantas, valores, catalogo, usuario = null) {
  const lista = el("div", { class: "acesso-regras" });
  const linhas = new Set();
  function modulosDaPlanta(planta) {
    return usuario && planta && Number(planta) !== usuario.planta_id
      ? catalogo.regras.filter(m => catalogo.delegaveis.includes(m.chave)) : catalogo.regras;
  }
  function adicionar(dados = {}) {
    const planta = selecionar(opcoesPlanta(plantas), dados.planta_id, "Planta");
    const modulo = el("select", { "aria-label": "Tipo de acesso" });
    const acao = el("select", { "aria-label": "Permissão" });
    const efeitos = [["permitir", "Permitir"], ["bloquear", "Bloquear"]];
    if (usuario) efeitos.unshift(["herdar", "Herdar"]);
    const efeito = selecionar(efeitos, dados.efeito, usuario ? "Ajuste individual" : "Efeito da regra");
    function preencher(campo, opcoes, valor) {
      campo.replaceChildren(...opcoes.map(o => el("option", { value: o.chave }, o.rotulo)));
      if (opcoes.some(o => o.chave === valor)) campo.value = valor;
    }
    function ajustarAcoes(valor = acao.value) {
      preencher(acao, catalogo.porChave.get(modulo.value)?.acoes || [], valor);
    }
    function ajustarModulos(valor = modulo.value, acaoAnterior = acao.value, preservar = false) {
      const disponiveis = modulosDaPlanta(planta.value);
      // Preserva regras salvas se a planta principal da conta for trocada.
      const anterior = catalogo.porChave.get(valor);
      const opcoes = preservar && anterior && !disponiveis.includes(anterior)
        ? [...disponiveis, { ...anterior, rotulo: anterior.rotulo + " (planta principal)" }] : disponiveis;
      preencher(modulo, opcoes, valor);
      ajustarAcoes(acaoAnterior);
    }
    modulo.addEventListener("change", () => ajustarAcoes());
    planta.addEventListener("change", () => ajustarModulos());
    ajustarModulos(dados.modulo, dados.acao, true);
    const item = { planta, modulo, acao, efeito };
    const linha = el("div", { class: "row acesso-regra" }, planta, modulo, acao, efeito,
      el("button", { class: "btn text", type: "button", onclick: () => { linhas.delete(item); linha.remove(); } }, "Remover"));
    linhas.add(item);
    lista.append(linha);
  }
  for (const regra of valores) adicionar(regra);
  const adicionarRegra = el("button", { class: "btn outline", type: "button",
    onclick: () => adicionar() }, usuario ? "Adicionar ajuste" : "Adicionar regra");
  return {
    elemento: el("div", {}, lista, adicionarRegra, !usuario ? adicionarEmLote() : null),
    ler: () => [...linhas].map(({ planta, modulo, acao, efeito }) => ({
      planta_id: planta.value ? Number(planta.value) : null, modulo: modulo.value, acao: acao.value,
      efeito: efeito.value,
    })),
  };

  function adicionarEmLote() {
    const planta = selecionar(opcoesPlanta(plantas), "", "Planta das regras em lote");
    const efeito = selecionar([["permitir", "Permitir"], ["bloquear", "Bloquear"]], "permitir", "Efeito das regras em lote");
    const escolhas = catalogo.regras.flatMap(m => m.acoes.map(a => ({ modulo: m.chave, acao: a.chave,
      rotulo: a.chave === "ler" ? m.rotulo : (m.chave === "ativos" ? `${a.rotulo} de ativos` : a.rotulo),
      caixa: el("input", { type: "checkbox" }) })));
    const secoes = [
      ["Módulos", escolhas.filter(e => e.acao === "ler")],
      ["Inventários", escolhas.filter(e => e.modulo === "inventarios")],
      ["Ações da conta", escolhas.filter(e => e.modulo === "acoes" || (e.modulo === "ativos" && e.acao !== "ler"))],
    ];
    const painel = el("details", { class: "acesso-lote" }, el("summary", {}, "Adicionar várias permissões"),
      el("div", { class: "acesso-lote-controles" },
        el("label", { class: "field" }, el("span", {}, "Planta"), planta),
        el("label", { class: "field" }, el("span", {}, "Efeito"), efeito)),
      ...secoes.filter(([, opcoes]) => opcoes.length).map(([titulo, opcoes]) =>
        el("fieldset", { class: "acesso-lote-secao" }, el("legend", {}, titulo),
          el("div", { class: "acesso-lote-grade" }, ...opcoes.map(e => caixaComRotulo(e.caixa, e.rotulo))))),
      el("button", { type: "button", class: "btn outline", onclick: () => {
        for (const e of escolhas.filter(e => e.caixa.checked)) {
          const jaExiste = [...linhas].some(r => r.planta.value === planta.value &&
            r.modulo.value === e.modulo && r.acao.value === e.acao);
          if (!jaExiste) adicionar({ planta_id: planta.value, modulo: e.modulo, acao: e.acao, efeito: efeito.value });
          e.caixa.checked = false;
        }
        painel.open = false;
      } }, "Adicionar seleção"));
    return painel;
  }
}

function mudancas(alteracoes, catalogo) {
  return alteracoes.length ? el("ul", {}, ...alteracoes.map(a => el("li", {},
    a.planta + " · " + rotuloRegra(catalogo, a) + " · " + (a.permitido ? "Liberado" : "Retirado"))))
    : el("p", { class: "muted" }, "Nenhuma alteração no acesso efetivo.");
}

function efetivo(plantas, catalogo) {
  return plantas.length ? el("div", {}, ...plantas.map(p => el("div", { class: "card acesso-efetivo" },
    el("strong", {}, p.nome), el("ul", {}, ...p.acoes.map(a => el("li", {},
      rotuloRegra(catalogo, a) + " · " + (a.permitido ? "Permitido" : "Bloqueado")
      + (a.origens.length ? " · " + a.origens.join(", ") : "")))))))
    : el("p", { class: "muted" }, "Nenhuma permissão efetiva.");
}

function revisar(titulo, conteudo, salvar, aoSalvar, recarregar) {
  const confirmar = el("button", { type: "button", class: "btn filled", onclick: async () => {
    confirmar.disabled = true;
    try {
      await salvar();
      revisao.close();
      aoSalvar();
      if (recarregar) await recarregar();
    } catch (e) { mostrarErro(e, "salvar acesso"); }
    finally { confirmar.disabled = false; }
  } }, "Confirmar alteração");
  const revisao = dialog({ title: titulo, wide: true, body: conteudo,
    actions: [{ label: "Voltar" }, { elemento: confirmar }] });
}

export async function renderGruposAcesso(root) {
  root.replaceChildren(skeleton(3));
  let grupos, plantas, catalogo;
  try { [grupos, plantas, catalogo] = await Promise.all([api.get(ROTA + "/grupos"), api.get("/plantas/opcoes"), carregarCatalogo()]); }
  catch (e) { root.replaceChildren(el("p", { class: "text-error" }, e.message)); return; }
  if (!root.isConnected) return;
  root.replaceChildren(
    el("div", { class: "row between" }, el("h2", { class: "section-title" }, "Grupos de acesso"),
      el("button", { type: "button", class: "btn filled", onclick: () => abrirGrupo() }, "Novo grupo")),
    el("p", { class: "muted" }, "Use a planta principal para configurar módulos, inventários e ações da conta. Em outras plantas, a delegação cobre Ativos e Painel do gestor."),
    ...grupos.map(g => el("article", { class: "card row between" },
      el("div", {}, el("strong", {}, g.nome), g.descricao ? el("p", { class: "muted" }, g.descricao) : null,
        el("small", {}, g.regras.length + " regra(s)")),
      el("div", { class: "row" },
        el("button", { type: "button", class: "btn outline", onclick: () => abrirGrupo(g) }, "Editar"),
        el("button", { type: "button", class: "btn text", onclick: () => abrirGrupo(g, true) }, "Duplicar"),
        el("button", { type: "button", class: "btn text", onclick: () => arquivar(g) }, "Arquivar")))));

  async function arquivar(grupo) {
    try {
      const r = await enviarAcesso("POST", ROTA + "/grupos/" + grupo.id + "/previa", { ...corpoGrupo(grupo), regras: [] });
      revisar("Arquivar " + grupo.nome, impactos(r), () => enviarAcesso("DELETE", ROTA + "/grupos/" + grupo.id),
        () => toast("Grupo arquivado"), () => renderGruposAcesso(root));
    } catch (e) { mostrarErro(e, "prever impacto"); }
  }

  const corpoGrupo = grupo => ({ nome: grupo.nome, descricao: grupo.descricao, regras: grupo.regras });

  function impactos(resposta) {
    return resposta.usuarios.length ? el("div", {},
      ...resposta.usuarios.map(u => el("div", { class: "card acesso-efetivo" },
        el("strong", {}, u.nome), mudancas(u.alteracoes, catalogo))))
      : el("p", { class: "muted" }, "Nenhum usuário vinculado a este grupo.");
  }

  function abrirGrupo(grupo, duplicar = false) {
    const editar = grupo && !duplicar;
    const nome = el("input", { id: "acesso-grupo-nome", required: true, maxlength: 120,
      value: duplicar ? ("Cópia de " + grupo.nome).slice(0, 120) : grupo?.nome || "" });
    const descricao = el("textarea", { id: "acesso-grupo-descricao", rows: 2, maxlength: 500 }, grupo?.descricao || "");
    const regras = editorRegras(plantas, (grupo?.regras || []).flatMap(r => r.acoes.map(acao => ({ ...r, acao }))), catalogo);
    const enviar = el("button", { type: "submit", class: "btn filled" }, editar ? "Revisar impacto" : "Criar grupo");
    const form = el("form", {},
      el("div", { class: "field" }, el("label", { for: nome.id }, "Nome"), nome),
      el("div", { class: "field" }, el("label", { for: descricao.id }, "Descrição"), descricao),
      regras.elemento, enviar);
    const janela = dialog({ title: editar ? "Editar grupo" : "Novo grupo", wide: true, body: form,
      actions: [{ label: "Cancelar" }] });
    form.addEventListener("submit", async ev => {
      ev.preventDefault();
      const dados = { nome: nome.value, descricao: descricao.value, regras: regras.ler().map(r => ({
        planta_id: r.planta_id, modulo: r.modulo, acoes: [r.acao], efeito: r.efeito,
      })) };
      enviar.disabled = true;
      try {
        if (editar) {
          const rota = ROTA + "/grupos/" + grupo.id;
          revisar("Impacto da mudança", impactos(await enviarAcesso("POST", rota + "/previa", dados)),
            () => enviarAcesso("PUT", rota, dados), () => { janela.close(); toast("Grupo atualizado"); },
            () => renderGruposAcesso(root));
        } else {
          await enviarAcesso("POST", ROTA + "/grupos", dados);
          janela.close();
          toast("Grupo criado");
          await renderGruposAcesso(root);
        }
      } catch (e) { mostrarErro(e, "configurar grupo"); }
      finally { enviar.disabled = false; }
    });
  }
}

export async function renderAcessoUsuario(usuario, alvo, aoSalvar = () => renderAcessoUsuario(usuario, alvo)) {
  const rota = ROTA + "/usuarios/" + usuario.id;
  alvo.replaceChildren(skeleton(2));
  try {
    const [grupos, plantas, acesso, catalogo] = await Promise.all([
      api.get(ROTA + "/grupos"), api.get("/plantas/opcoes"), api.get(rota), carregarCatalogo(),
    ]);
    if (!alvo.isConnected) return;
    const editor = editorRegras(plantas, acesso.ajustes, catalogo, usuario);
    const escolhas = grupos.map(g => ({ g, caixa: el("input", { type: "checkbox", checked: acesso.grupos.includes(g.id) }) }));
    const gruposLista = el("div", { class: "acesso-grupos-lista" },
      ...escolhas.map(({ g, caixa }) => caixaComRotulo(caixa, g.nome)));
    const revisarAcesso = el("button", { type: "button", class: "btn outline", onclick: async () => {
      const proposta = { grupos: escolhas.filter(o => o.caixa.checked).map(o => o.g.id), ajustes: editor.ler() };
      revisarAcesso.disabled = true;
      try {
        const previa = await enviarAcesso("POST", rota + "/previa", proposta);
        if (!alvo.isConnected) return;
        revisar("Revisar acesso de " + usuario.nome,
          el("div", {}, mudancas(previa.alteracoes, catalogo),
            el("details", {}, el("summary", {}, "Acesso efetivo após salvar"), efetivo(previa.efetivo, catalogo))),
          () => enviarAcesso("PUT", rota, proposta), () => { toast("Acesso atualizado"); aoSalvar(); });
      } catch (e) { mostrarErro(e, "prever permissões"); }
      finally { revisarAcesso.disabled = false; }
    } }, "Revisar e salvar grupos");
    alvo.replaceChildren(
      escolhas.length ? gruposLista : el("p", { class: "muted" }, "Cadastre grupos na seção Grupos de acesso."),
      escolhas.length ? el("p", { class: "muted" }, "Se dois grupos discordarem, o bloqueio prevalece. Use um ajuste individual para abrir uma exceção.") : null,
      el("details", {}, el("summary", {}, "Ajustes individuais"),
        el("p", { class: "muted" }, "Herdar mantém as regras dos grupos e do perfil. Permitir e Bloquear prevalecem para esta conta."), editor.elemento),
      el("details", {}, el("summary", {}, "Acesso efetivo atual"), efetivo(acesso.efetivo, catalogo)),
      revisarAcesso,
    );
  } catch (e) {
    alvo.replaceChildren(el("p", { class: "text-error", role: "alert" }, e.message),
      el("button", { type: "button", class: "btn outline", onclick: () => renderAcessoUsuario(usuario, alvo, aoSalvar) }, "Tentar novamente"));
  }
}

export function abrirAcessoUsuario(usuario) {
  const corpo = el("div");
  const janela = dialog({ title: "Grupos de acesso de " + usuario.nome, wide: true, body: corpo,
    actions: [{ label: "Fechar" }] });
  void renderAcessoUsuario(usuario, corpo, janela.close);
}
