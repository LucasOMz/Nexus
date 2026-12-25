import { api } from "../api.js";
import { el, dialog, mostrarErro, skeleton, toast } from "../ui.js";
import { plural, t, tServidor } from "../idioma.js";

const ROTA = "/acessos";
const enviarAcesso = (metodo, rota, body) => api.request(metodo, rota, { body, enfileirar: false });
const carregarCatalogo = async () => {
  const dados = await api.get(ROTA + "/catalogo");
  for (const regra of dados.regras) for (const item of [regra, ...regra.acoes]) item.rotulo = tServidor(item.rotulo);
  return { ...dados, porChave: new Map(dados.regras.map(r => [r.chave, r])) };
};
const opcoesPlanta = plantas => [["", t("Planta principal do usuário")], ...plantas.map(p => [p.id, p.nome])];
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
    const planta = selecionar(opcoesPlanta(plantas), dados.planta_id, t("Planta"));
    const modulo = el("select", { "aria-label": t("Tipo de acesso") });
    const acao = el("select", { "aria-label": t("Permissão") });
    const efeitos = [["permitir", t("Permitir")], ["bloquear", t("Bloquear")]];
    if (usuario) efeitos.unshift(["herdar", t("Herdar")]);
    const efeito = selecionar(efeitos, dados.efeito, usuario ? t("Ajuste individual") : t("Efeito da regra"));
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
        ? [...disponiveis, { ...anterior, rotulo: t("{rotulo} (planta principal)", { rotulo: anterior.rotulo }) }] : disponiveis;
      preencher(modulo, opcoes, valor);
      ajustarAcoes(acaoAnterior);
    }
    modulo.addEventListener("change", () => ajustarAcoes());
    planta.addEventListener("change", () => ajustarModulos());
    ajustarModulos(dados.modulo, dados.acao, true);
    const item = { planta, modulo, acao, efeito };
    const linha = el("div", { class: "row acesso-regra" }, planta, modulo, acao, efeito,
      el("button", { class: "btn text", type: "button", onclick: () => { linhas.delete(item); linha.remove(); } }, t("Remover")));
    linhas.add(item);
    lista.append(linha);
  }
  for (const regra of valores) adicionar(regra);
  const adicionarRegra = el("button", { class: "btn outline", type: "button",
    onclick: () => adicionar() }, usuario ? t("Adicionar ajuste") : t("Adicionar regra"));
  return {
    elemento: el("div", {}, lista, adicionarRegra, !usuario ? adicionarEmLote() : null),
    ler: () => [...linhas].map(({ planta, modulo, acao, efeito }) => ({
      planta_id: planta.value ? Number(planta.value) : null, modulo: modulo.value, acao: acao.value,
      efeito: efeito.value,
    })),
  };

  function adicionarEmLote() {
    const planta = selecionar(opcoesPlanta(plantas), "", t("Planta das regras em lote"));
    const efeito = selecionar([["permitir", t("Permitir")], ["bloquear", t("Bloquear")]], "permitir", t("Efeito das regras em lote"));
    const escolhas = catalogo.regras.flatMap(m => m.acoes.map(a => ({ modulo: m.chave, acao: a.chave,
      rotulo: a.chave === "ler" ? m.rotulo : (m.chave === "ativos" ? t("{rotulo} de ativos", { rotulo: a.rotulo }) : a.rotulo),
      caixa: el("input", { type: "checkbox" }) })));
    const secoes = [
      [t("Módulos"), escolhas.filter(e => e.acao === "ler")],
      [t("Inventários"), escolhas.filter(e => e.modulo === "inventarios")],
      [t("Ações da conta"), escolhas.filter(e => e.modulo === "acoes" || (e.modulo === "ativos" && e.acao !== "ler"))],
    ];
    const painel = el("details", { class: "acesso-lote" }, el("summary", {}, t("Adicionar várias permissões")),
      el("div", { class: "acesso-lote-controles" },
        el("label", { class: "field" }, el("span", {}, t("Planta")), planta),
        el("label", { class: "field" }, el("span", {}, t("Efeito")), efeito)),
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
      } }, t("Adicionar seleção")));
    return painel;
  }
}

function mudancas(alteracoes, catalogo) {
  return alteracoes.length ? el("ul", {}, ...alteracoes.map(a => el("li", {},
    a.planta + " · " + rotuloRegra(catalogo, a) + " · " + (a.permitido ? t("Liberado") : t("Retirado")))))
    : el("p", { class: "muted" }, t("Nenhuma alteração no acesso efetivo."));
}

function efetivo(plantas, catalogo) {
  return plantas.length ? el("div", {}, ...plantas.map(p => el("div", { class: "card acesso-efetivo" },
    el("strong", {}, p.nome), el("ul", {}, ...p.acoes.map(a => el("li", {},
      rotuloRegra(catalogo, a) + " · " + (a.permitido ? t("Permitido") : t("Bloqueado"))
      + (a.origens.length ? " · " + a.origens.join(", ") : "")))))))
    : el("p", { class: "muted" }, t("Nenhuma permissão efetiva."));
}

function revisar(titulo, conteudo, salvar, aoSalvar, recarregar) {
  const confirmar = el("button", { type: "button", class: "btn filled", onclick: async () => {
    confirmar.disabled = true;
    try {
      await salvar();
      revisao.close();
      aoSalvar();
      if (recarregar) await recarregar();
    } catch (e) { mostrarErro(e, t("salvar acesso")); }
    finally { confirmar.disabled = false; }
  } }, t("Confirmar alteração"));
  const revisao = dialog({ title: titulo, wide: true, body: conteudo,
    actions: [{ label: t("Voltar") }, { elemento: confirmar }] });
}

export async function renderGruposAcesso(root) {
  root.replaceChildren(skeleton(3));
  let grupos, plantas, catalogo;
  try { [grupos, plantas, catalogo] = await Promise.all([api.get(ROTA + "/grupos"), api.get("/plantas/opcoes"), carregarCatalogo()]); }
  catch (e) { root.replaceChildren(el("p", { class: "text-error" }, e.message)); return; }
  if (!root.isConnected) return;
  root.replaceChildren(
    el("div", { class: "row between" }, el("h2", { class: "section-title" }, t("Grupos de acesso")),
      el("button", { type: "button", class: "btn filled", onclick: () => abrirGrupo() }, t("Novo grupo"))),
    el("p", { class: "muted" }, t("Use a planta principal para configurar módulos, inventários e ações da conta. Em outras plantas, a delegação cobre Ativos e Painel do gestor.")),
    ...grupos.map(g => el("article", { class: "card row between" },
      el("div", {}, el("strong", {}, g.nome), g.descricao ? el("p", { class: "muted" }, g.descricao) : null,
        el("small", {}, plural(g.regras.length, "{n} regra", "{n} regras"))),
      el("div", { class: "row" },
        el("button", { type: "button", class: "btn outline", onclick: () => abrirGrupo(g) }, t("Editar")),
        el("button", { type: "button", class: "btn text", onclick: () => abrirGrupo(g, true) }, t("Duplicar")),
        el("button", { type: "button", class: "btn text", onclick: () => arquivar(g) }, t("Arquivar"))))));

  async function arquivar(grupo) {
    try {
      const r = await enviarAcesso("POST", ROTA + "/grupos/" + grupo.id + "/previa", { ...corpoGrupo(grupo), regras: [] });
      revisar(t("Arquivar {nome}", { nome: grupo.nome }), impactos(r), () => enviarAcesso("DELETE", ROTA + "/grupos/" + grupo.id),
        () => toast(t("Grupo arquivado")), () => renderGruposAcesso(root));
    } catch (e) { mostrarErro(e, t("prever impacto")); }
  }

  const corpoGrupo = grupo => ({ nome: grupo.nome, descricao: grupo.descricao, regras: grupo.regras });

  function impactos(resposta) {
    return resposta.usuarios.length ? el("div", {},
      ...resposta.usuarios.map(u => el("div", { class: "card acesso-efetivo" },
        el("strong", {}, u.nome), mudancas(u.alteracoes, catalogo))))
      : el("p", { class: "muted" }, t("Nenhum usuário vinculado a este grupo."));
  }

  function abrirGrupo(grupo, duplicar = false) {
    const editar = grupo && !duplicar;
    const nome = el("input", { id: "acesso-grupo-nome", required: true, maxlength: 120,
      value: duplicar ? (t("Cópia de {nome}", { nome: grupo.nome })).slice(0, 120) : grupo?.nome || "" });
    const descricao = el("textarea", { id: "acesso-grupo-descricao", rows: 2, maxlength: 500 }, grupo?.descricao || "");
    const regras = editorRegras(plantas, (grupo?.regras || []).flatMap(r => r.acoes.map(acao => ({ ...r, acao }))), catalogo);
    const enviar = el("button", { type: "submit", class: "btn filled" }, editar ? t("Revisar impacto") : t("Criar grupo"));
    const form = el("form", {},
      el("div", { class: "field" }, el("label", { for: nome.id }, t("Nome")), nome),
      el("div", { class: "field" }, el("label", { for: descricao.id }, t("Descrição")), descricao),
      regras.elemento, enviar);
    const janela = dialog({ title: editar ? t("Editar grupo") : t("Novo grupo"), wide: true, body: form,
      actions: [{ label: t("Cancelar") }] });
    form.addEventListener("submit", async ev => {
      ev.preventDefault();
      const dados = { nome: nome.value, descricao: descricao.value, regras: regras.ler().map(r => ({
        planta_id: r.planta_id, modulo: r.modulo, acoes: [r.acao], efeito: r.efeito,
      })) };
      enviar.disabled = true;
      try {
        if (editar) {
          const rota = ROTA + "/grupos/" + grupo.id;
          revisar(t("Impacto da mudança"), impactos(await enviarAcesso("POST", rota + "/previa", dados)),
            () => enviarAcesso("PUT", rota, dados), () => { janela.close(); toast(t("Grupo atualizado")); },
            () => renderGruposAcesso(root));
        } else {
          await enviarAcesso("POST", ROTA + "/grupos", dados);
          janela.close();
          toast(t("Grupo criado"));
          await renderGruposAcesso(root);
        }
      } catch (e) { mostrarErro(e, t("configurar grupo")); }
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
        revisar(t("Revisar acesso de {nome}", { nome: usuario.nome }),
          el("div", {}, mudancas(previa.alteracoes, catalogo),
            el("details", {}, el("summary", {}, t("Acesso efetivo após salvar")), efetivo(previa.efetivo, catalogo))),
          () => enviarAcesso("PUT", rota, proposta), () => { toast(t("Acesso atualizado")); aoSalvar(); });
      } catch (e) { mostrarErro(e, t("prever permissões")); }
      finally { revisarAcesso.disabled = false; }
    } }, t("Revisar e salvar grupos"));
    alvo.replaceChildren(
      escolhas.length ? gruposLista : el("p", { class: "muted" }, t("Cadastre grupos na seção Grupos de acesso.")),
      escolhas.length ? el("p", { class: "muted" }, t("Se dois grupos discordarem, o bloqueio prevalece. Use um ajuste individual para abrir uma exceção.")) : null,
      el("details", {}, el("summary", {}, t("Ajustes individuais")),
        el("p", { class: "muted" }, t("Herdar mantém as regras dos grupos e do perfil. Permitir e Bloquear prevalecem para esta conta.")), editor.elemento),
      el("details", {}, el("summary", {}, t("Acesso efetivo atual")), efetivo(acesso.efetivo, catalogo)),
      revisarAcesso,
    );
  } catch (e) {
    alvo.replaceChildren(el("p", { class: "text-error", role: "alert" }, e.message),
      el("button", { type: "button", class: "btn outline", onclick: () => renderAcessoUsuario(usuario, alvo, aoSalvar) }, t("Tentar novamente")));
  }
}

export function abrirAcessoUsuario(usuario) {
  const corpo = el("div");
  const janela = dialog({ title: t("Grupos de acesso de {nome}", { nome: usuario.nome }), wide: true, body: corpo,
    actions: [{ label: t("Fechar") }] });
  void renderAcessoUsuario(usuario, corpo, janela.close);
}
