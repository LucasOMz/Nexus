import { api } from "../api.js";
import { el, dialog, mostrarErro, skeleton, toast } from "../ui.js";

const ROTA = "/acessos";
const modulos = { ativos: "Ativos", painel_gestor: "Painel do gestor" };
const rotulos = { ler: "Consultar", editar: "Editar" };
const vazio = () => el("p", { class: "muted" }, "Nenhuma permissão efetiva nestes módulos.");
const enviarAcesso = (metodo, rota, body) => api.request(metodo, rota, { body, enfileirar: false });

function selecionar(itens, valor, rotulo) {
  const campo = el("select", { "aria-label": rotulo },
    ...itens.map(([id, nome]) => el("option", { value: id }, nome)));
  campo.value = String(valor ?? itens[0]?.[0] ?? "");
  return campo;
}

function editorRegras(plantas, valores, individual) {
  const lista = el("div", { class: "acesso-regras" });
  const linhas = new Set();
  function adicionar(dados = {}) {
    const planta = selecionar(plantas.map(p => [p.id, p.nome]), dados.planta_id, "Planta");
    const modulo = selecionar(Object.entries(modulos), dados.modulo, "Módulo");
    const acao = selecionar(Object.entries(rotulos), dados.acao, "Ação");
    const efeito = individual ? selecionar([["herdar", "Herdar"], ["permitir", "Permitir"], ["bloquear", "Bloquear"]],
      dados.efeito, "Ajuste individual") : null;
    function ajustarAcoes() {
      const opcao = acao.querySelector('[value="editar"]');
      opcao.disabled = modulo.value !== "ativos";
      if (opcao.disabled && acao.value === "editar") acao.value = "ler";
    }
    modulo.addEventListener("change", ajustarAcoes);
    ajustarAcoes();
    const item = { planta, modulo, acao, efeito };
    const linha = el("div", { class: "row acesso-regra" }, planta, modulo, acao, efeito,
      el("button", { class: "btn text", type: "button", onclick: () => { linhas.delete(item); linha.remove(); } }, "Remover"));
    linhas.add(item);
    lista.append(linha);
  }
  for (const regra of valores) adicionar(regra);
  const adicionarRegra = el("button", { class: "btn outline", type: "button", disabled: !plantas.length,
    onclick: () => adicionar() }, individual ? "Adicionar ajuste" : "Adicionar regra");
  return {
    elemento: el("div", {}, lista, adicionarRegra),
    ler: () => [...linhas].map(({ planta, modulo, acao, efeito }) => ({
      planta_id: Number(planta.value), modulo: modulo.value, acao: acao.value,
      ...(efeito ? { efeito: efeito.value } : {}),
    })),
  };
}

function mudancas(alteracoes) {
  return alteracoes.length ? el("ul", {}, ...alteracoes.map(a => el("li", {},
    a.planta + " · " + modulos[a.modulo] + " · " + rotulos[a.acao] + " · " + (a.permitido ? "Liberado" : "Retirado"))))
    : el("p", { class: "muted" }, "Nenhuma alteração no acesso efetivo.");
}

function efetivo(plantas) {
  return plantas.length ? el("div", {}, ...plantas.map(p => el("div", { class: "card acesso-efetivo" },
    el("strong", {}, p.nome), el("ul", {}, ...p.acoes.map(a => el("li", {},
      modulos[a.modulo] + " · " + rotulos[a.acao] + " · " + (a.permitido ? "Permitido" : "Bloqueado")
      + (a.origens.length ? " · " + a.origens.join(", ") : ""))))))) : vazio();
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
  let grupos, plantas;
  try { [grupos, plantas] = await Promise.all([api.get(ROTA + "/grupos"), api.get("/plantas/opcoes")]); }
  catch (e) { root.replaceChildren(el("p", { class: "text-error" }, e.message)); return; }
  if (!root.isConnected) return;
  root.replaceChildren(
    el("div", { class: "row between" }, el("h2", { class: "section-title" }, "Grupos de acesso"),
      el("button", { type: "button", class: "btn filled", onclick: () => abrirGrupo() }, "Novo grupo")),
    el("p", { class: "muted" }, "Use regras por planta para Ativos e Painel do gestor. Para editar dados básicos de ativos, inclua também a ação Consultar na mesma planta."),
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
        el("strong", {}, u.nome), mudancas(u.alteracoes))))
      : el("p", { class: "muted" }, "Nenhum usuário vinculado a este grupo.");
  }

  function abrirGrupo(grupo, duplicar = false) {
    const editar = grupo && !duplicar;
    const nome = el("input", { id: "acesso-grupo-nome", required: true, maxlength: 120,
      value: duplicar ? ("Cópia de " + grupo.nome).slice(0, 120) : grupo?.nome || "" });
    const descricao = el("textarea", { id: "acesso-grupo-descricao", rows: 2, maxlength: 500 }, grupo?.descricao || "");
    const regras = editorRegras(plantas, (grupo?.regras || []).flatMap(r => r.acoes.map(acao => ({ ...r, acao }))), false);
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
        planta_id: r.planta_id, modulo: r.modulo, acoes: [r.acao],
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

export async function abrirAcessoUsuario(usuario) {
  const rota = ROTA + "/usuarios/" + usuario.id;
  try {
    const [grupos, plantas, acesso] = await Promise.all([
      api.get(ROTA + "/grupos"), api.get("/plantas/opcoes"), api.get(rota),
    ]);
    const editor = editorRegras(plantas, acesso.ajustes, true);
    const escolhas = grupos.map(g => ({ g, caixa: el("input", { type: "checkbox", checked: acesso.grupos.includes(g.id) }) }));
    const gruposLista = el("div", { class: "acesso-grupos-lista" },
      ...escolhas.map(({ g, caixa }) => el("label", { class: "row acesso-check" }, caixa, g.nome)));
    const corpo = el("div", {},
      el("h3", {}, "Grupos de acesso"),
      escolhas.length ? gruposLista : el("p", { class: "muted" }, "Cadastre grupos na seção Grupos de acesso."),
      el("details", {}, el("summary", {}, "Ajustes individuais"), editor.elemento),
      el("details", {}, el("summary", {}, "Acesso efetivo atual"), efetivo(acesso.efetivo)),
    );
    const janela = dialog({ title: "Acesso de " + usuario.nome, wide: true, body: corpo,
      actions: [{ label: "Fechar" }, { label: "Revisar impacto", variant: "filled", onClick: async () => {
        const proposta = { grupos: escolhas.filter(o => o.caixa.checked).map(o => o.g.id), ajustes: editor.ler() };
        try {
          const previa = await enviarAcesso("POST", rota + "/previa", proposta);
          revisar("Revisar acesso de " + usuario.nome,
            el("div", {}, mudancas(previa.alteracoes),
              el("details", {}, el("summary", {}, "Acesso efetivo após salvar"), efetivo(previa.efetivo))),
            () => enviarAcesso("PUT", rota, proposta), () => { janela.close(); toast("Acesso atualizado"); });
        } catch (e) { mostrarErro(e, "prever permissões"); }
      } }] });
  } catch (e) { mostrarErro(e, "carregar acesso"); }
}
