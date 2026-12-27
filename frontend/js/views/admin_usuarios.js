/**
 * Administração → Usuários e permissões: o cadastro da pessoa e os perfis de acesso.
 *
 * O perfil é um modelo pronto. A pessoa tem uma linha por planta, com o perfil
 * daquela planta, e só guarda o que mudou em relação a ele.
 * @module views/admin_usuarios
 */
import { api } from "../api.js";
import { ROTULO_INVENTARIO, state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, confirmSheet, mostrarErro } from "../ui.js";
import { loadLookups } from "../lookups.js";
import { plural, t, tServidor } from "../idioma.js";

const NIVEIS = [t("Não"), t("Ver"), t("Editar"), t("Excluir")];
const ICONE_PERFIL = { ti: "manutencoes", ti_remoto: "ativos", consulta: "search", auditor: "doc", gestor: "user", rh: "cadastros" };
// O que cada opção especial faz, quando o nome não basta.
const AJUDA_ESPECIAL = {
  so_departamento: t("Vale para o Mapa 3D e o Painel do gestor."),
  dados_basicos: t("A pessoa abre só Ativos e Painel do gestor, sem valor nem responsável."),
};
const ROTA = "#/admin?aba=";
const ir = (destino) => { location.hash = ROTA + destino; };
const copia = (valor) => JSON.parse(JSON.stringify(valor));

// ---------------------------------------------------------------------------
// Regras: as mesmas do servidor (app/core/permissoes.py)
// ---------------------------------------------------------------------------
function comMudancas(perfil, mudancas = {}) {
  return {
    niveis: { ...perfil.niveis, ...mudancas.niveis },
    inventarios: mudancas.inventarios || perfil.inventarios,
    especiais: { ...perfil.especiais, ...mudancas.especiais },
  };
}

function diferencas(perfil, valor) {
  const saida = {};
  for (const grupo of ["niveis", "especiais"]) {
    const mudou = Object.entries(valor[grupo]).filter(([k, v]) => v !== perfil[grupo][k]);
    if (mudou.length) saida[grupo] = Object.fromEntries(mudou);
  }
  if (valor.inventarios.join() !== perfil.inventarios.join()) saida.inventarios = valor.inventarios;
  return saida;
}

export const contarMudancas = (m = {}) =>
  Object.keys(m.niveis || {}).length + Object.keys(m.especiais || {}).length + (m.inventarios ? 1 : 0);

const etiqueta = (texto, tom = "") => el("span", { class: `ac-et ${tom}` }, texto);
const personalizado = (n) => etiqueta(t("Personalizado · {n}", { n }), "mudou");

// ---------------------------------------------------------------------------
// O quadro Não / Ver / Editar / Excluir
// ---------------------------------------------------------------------------
let contador = 0;

/**
 * @param {object} catalogo áreas, especiais e inventários, do servidor
 * @param {object} valor permissões mostradas; o próprio objeto é alterado
 * @param {object|null} padrao permissões do perfil, para marcar o que está diferente
 */
function quadro(catalogo, valor, padrao, aoMudar) {
  function segmentos(rotulo, opcoes, atual, incluir, escolher) {
    const nome = `ac-${++contador}`;
    const caixa = el("div", { class: "ac-niveis", role: "radiogroup", "aria-label": rotulo });
    const pintar = (v) => [...caixa.children].forEach((item, i) => {
      item.classList.toggle("on", i === v);
      // Quem edita também vê: os níveis abaixo do escolhido vêm junto.
      item.classList.toggle("junto", incluir && i > 0 && i < v);
    });
    opcoes.forEach((texto, i) => caixa.append(el("label", { class: i ? null : "nao" },
      el("input", { type: "radio", name: nome, checked: i === atual, onchange: () => { pintar(i); escolher(i); } }), texto)));
    pintar(atual);
    return caixa;
  }

  function linha(rotulo, ajuda, controle, doPerfil, mudou) {
    const nota = el("small", { hidden: true });
    const item = el("div", { class: "ac-item" }, el("div", {}, rotulo, ajuda ? el("small", {}, ajuda) : null, nota), controle);
    item.marcar = () => {
      const diferente = Boolean(padrao) && mudou();
      item.classList.toggle("mudou", diferente);
      nota.hidden = !diferente;
      nota.textContent = diferente ? t("no perfil: {valor}", { valor: doPerfil() }) : "";
    };
    item.marcar();
    return item;
  }

  const area = ({ nome, modulos }) => el("div", { class: "ac-area" }, el("h4", {}, tServidor(nome)), ...modulos.map((m) => {
    const rotulo = tServidor(m.rotulo);
    const item = linha(rotulo, null,
      segmentos(rotulo, NIVEIS.slice(0, m.maximo + 1), valor.niveis[m.chave], true, (v) => { valor.niveis[m.chave] = v; item.marcar(); aoMudar?.(); }),
      () => NIVEIS[padrao.niveis[m.chave]], () => valor.niveis[m.chave] !== padrao.niveis[m.chave]);
    return item;
  }));

  const simNao = [t("Não"), t("Sim")];
  const especiais = catalogo.especiais.map(({ chave, rotulo }) => {
    const texto = tServidor(rotulo);
    const item = linha(texto, AJUDA_ESPECIAL[chave],
      segmentos(texto, simNao, Number(valor.especiais[chave]), false, (v) => { valor.especiais[chave] = Boolean(v); item.marcar(); aoMudar?.(); }),
      () => simNao[Number(padrao.especiais[chave])], () => valor.especiais[chave] !== padrao.especiais[chave]);
    return item;
  });

  // Uma caixa por inventário; ao menos um fica marcado.
  const nomeDosInventarios = (lista) => (lista.length === Object.keys(ROTULO_INVENTARIO).length ? t("Todos") : lista.map((k) => ROTULO_INVENTARIO[k]).join(", "));
  const inventario = el("div", { class: "ac-inventarios", role: "group", "aria-label": t("Inventários que enxerga") }, ...Object.entries(ROTULO_INVENTARIO).map(([k, rotulo]) =>
    el("label", {}, el("input", { type: "checkbox", value: k, checked: valor.inventarios.includes(k) || null, onchange: (e) => {
      const marcados = [...inventario.querySelectorAll("input:checked")].map((x) => x.value);
      if (!marcados.length) { e.target.checked = true; toast(t("Deixe ao menos um inventário marcado")); return; }
      valor.inventarios = marcados;
      itemInventario.marcar();
      aoMudar?.();
    } }), rotulo)));
  const itemInventario = linha(t("Inventários que enxerga"), null, inventario,
    () => nomeDosInventarios(padrao.inventarios), () => [...valor.inventarios].sort().join() !== [...padrao.inventarios].sort().join());

  const areas = catalogo.areas.map(area);
  areas.push(el("div", { class: "ac-area" }, el("h4", {}, t("Especiais")), ...especiais, itemInventario));
  // Duas colunas de altura parecida; no celular viram uma só, na mesma ordem.
  return el("div", { class: "ac-quadro" }, el("div", {}, ...areas.slice(0, 2), ...areas.slice(3, 5)), el("div", {}, areas[2], areas[5]));
}

/** Título com voltar, no alto das telas de edição. */
function cabecalho(titulo, volta, ...acoes) {
  return el("div", { class: "ativos-topo row between wrap" },
    el("div", {}, el("a", { class: "ac-volta", href: ROTA + volta.rota, html: icon("chevL", 16) }, volta.nome), el("h1", { class: "page-title" }, titulo)),
    el("div", { class: "ativos-topo-acoes" }, ...acoes));
}

export function abasDeAcesso(atual) {
  return el("nav", { class: "ac-abas", "aria-label": t("Usuários e permissões") },
    ...[["usuarios", t("Usuários")], ["perfis", t("Perfis de acesso")]].map(([aba, nome]) =>
      el("a", { href: ROTA + aba, class: aba === atual ? "on" : null, "aria-current": aba === atual ? "page" : null }, nome)));
}

/** Planta e perfil de uma pessoa, para a lista de usuários. */
export function chipsDeAcesso(usuario, acessos, plantas) {
  if (usuario.papel === "admin") return el("div", { class: "ac-chips" }, el("div", {}, el("b", {}, t("Todas")), el("span", {}, etiqueta(t("Administrador")))));
  return el("div", { class: "ac-chips" }, ...acessos.map((a) => {
    const planta = plantas.find((p) => p.id === a.planta_id);
    const n = contarMudancas(a.mudancas);
    return el("div", {}, el("b", {}, a.planta_id == null ? t("Todas") : planta?.nome || "—"), el("span", {}, etiqueta(tServidor(a.perfil)),
      planta?.satelite ? etiqueta(t("Satélite"), "satelite") : null, n ? personalizado(n) : null));
  }));
}

// ---------------------------------------------------------------------------
// Cadastro da pessoa
// ---------------------------------------------------------------------------
const PERFIL_DO_PAPEL = { ti: "ti", leitor: "consulta", auditor: "auditor" };

function linhasIniciais(usuario, acessos, perfis) {
  if (!usuario) return [{ planta_id: undefined, perfil_id: perfis.find((p) => p.chave === "consulta").id, mudancas: {} }];
  if (usuario.papel === "admin") return [{ planta_id: null, perfil_id: "admin", mudancas: {} }];
  if (acessos.length) return acessos.map((a) => ({ planta_id: a.planta_id, perfil_id: a.perfil_id, mudancas: copia(a.mudancas) }));
  // Conta que ainda não passou pela conversão: mostra o que ela pode hoje.
  const perfil = perfis.find((p) => p.chave === PERFIL_DO_PAPEL[usuario.papel]);
  const hoje = usuario.permissoes_efetivas;
  return [{ planta_id: usuario.planta_id, perfil_id: perfil.id, mudancas: diferencas(perfil.permissoes, {
    niveis: hoje.niveis, inventarios: perfil.permissoes.inventarios.filter((i) => hoje.inventarios.includes(i)),
    especiais: { ...perfil.permissoes.especiais, acoes_agente: hoje.pode_acoes_agente, assistente: hoje.assistente,
      ver_chave: hoje.permissoes_extra.includes("licencas.ver_chave"),
      ver_senha_email: hoje.permissoes_extra.includes("smartphones.ver_senha_email"), so_departamento: hoje.so_departamento },
  }) }];
}

export async function renderEditorUsuario(root, id) {
  const [usuarios, acessos, { perfis }, catalogo, lookups] = await Promise.all([
    api.get("/usuarios"), api.get("/acessos/usuarios"), api.get("/acessos/perfis"), api.get("/acessos/catalogo"), loadLookups(true)]);
  if (!root.isConnected) return;
  const usuario = id === "novo" ? null : usuarios.find((u) => u.id === Number(id));
  if (id !== "novo" && !usuario) { toast(t("Usuário não encontrado")); ir("usuarios"); return; }

  const u = usuario || {};
  const linhas = linhasIniciais(usuario, acessos[u.id] || [], perfis);
  let escolhida = 0;
  const ehAdmin = () => linhas[0].perfil_id === "admin";
  const perfilDe = (l) => perfis.find((p) => p.id === l.perfil_id);
  const ehRh = (l) => l.perfil_id !== "admin" && comMudancas(perfilDe(l).permissoes, l.mudancas).niveis.rh > 0;
  const nomePlanta = (l) => l.planta_id === null ? t("todas as plantas") : lookups.plantas.find((p) => p.id === l.planta_id)?.nome;

  const quem = secaoQuemE(u, lookups);
  const lista = el("div", { class: "ac-linhas" });
  const adicionar = el("button", { type: "button", class: "btn outline", html: icon("add", 18), onclick: () => {
    linhas.push({ planta_id: undefined, perfil_id: (perfis.find((p) => p.chave === "ti_remoto") || perfis[0]).id, mudancas: {} });
    escolhida = linhas.length - 1;
    desenhar();
    lista.lastElementChild.querySelector("select").focus();
  } }, t("Adicionar planta"));
  const oQuePode = el("section", { class: "card ac-secao" });
  const assistente = el("input", { type: "checkbox", checked: u.chat_ia_ativo !== false });

  function desenharLinhas() {
    lista.replaceChildren(...linhas.map((l, i) => {
      const usadas = new Set(linhas.filter((x) => x !== l).map((x) => x.planta_id));
      const planta = lookups.plantas.find((p) => p.id === l.planta_id);
      const selPlanta = el("select", { "aria-label": t("Planta"), disabled: ehAdmin(), onchange: () => {
        l.planta_id = selPlanta.value === "todas" ? null : Number(selPlanta.value); escolhida = i; desenhar();
      } },
      l.planta_id === undefined ? el("option", { value: "", selected: true, disabled: true }, t("Escolha a planta")) : null,
      ...lookups.plantas.filter((p) => (p.ativa || p.id === l.planta_id) && !usadas.has(p.id))
        .map((p) => el("option", { value: p.id, selected: p.id === l.planta_id }, p.nome)),
      // O RH só vê gente da planta dele: aqui a planta é obrigatória.
      linhas.length === 1 && (!ehRh(l) || l.planta_id === null) ? el("option", { value: "todas", selected: l.planta_id === null, disabled: ehRh(l) }, t("Todas as plantas")) : null);
      const selPerfil = el("select", { "aria-label": t("Perfil de acesso"), onchange: () => {
        l.perfil_id = selPerfil.value === "admin" ? "admin" : Number(selPerfil.value);
        // Trocar o perfil troca a lista inteira: as mudanças eram sobre o anterior.
        l.mudancas = {};
        if (ehAdmin()) l.planta_id = null;
        else if (ehRh(l) && l.planta_id === null) l.planta_id = undefined;
        escolhida = i;
        desenhar();
      } },
      ...perfis.map((p) => el("option", { value: p.id, selected: p.id === l.perfil_id }, tServidor(p.nome))),
      linhas.length === 1 ? el("option", { value: "admin", selected: l.perfil_id === "admin" }, t("Administrador")) : null);
      const n = contarMudancas(l.mudancas);
      return el("div", { class: `ac-linha${i === escolhida ? " on" : ""}`, onclick: (ev) => {
        if (i === escolhida || ev.target.closest("select, button")) return;
        escolhida = i; desenhar();
      } },
      selPlanta, selPerfil,
      el("div", { class: "ac-linha-estado" }, linhas.length > 1 && !i ? etiqueta(t("Principal")) : null,
        planta?.satelite ? etiqueta(t("Satélite"), "satelite") : null,
        ehAdmin() ? null : n ? personalizado(n) : el("span", { class: "muted" }, t("Padrão do perfil"))),
      linhas.length > 1 ? el("div", { class: "ac-linha-acoes" },
        i === escolhida ? null : el("button", { type: "button", class: "btn text small", onclick: () => { escolhida = i; desenhar(); } }, t("Ver acesso")),
        i ? el("button", { type: "button", class: "btn text small", onclick: () => { linhas.unshift(...linhas.splice(i, 1)); escolhida = 0; desenhar(); } }, t("Tornar principal")) : null,
        el("button", { type: "button", class: "iconbtn", title: t("Remover"), "aria-label": t("Remover"), html: icon("trash", 18),
          onclick: () => { linhas.splice(i, 1); escolhida = 0; desenhar(); } })) : null);
    }));
    adicionar.hidden = ehAdmin() || linhas[0].planta_id === null || linhas.length >= lookups.plantas.filter((p) => p.ativa).length;
  }

  function desenharAcesso() {
    if (ehAdmin()) {
      oQuePode.replaceChildren(el("h2", {}, t("3. O que pode fazer")),
        el("p", { class: "muted" }, t("O Administrador faz tudo, em todas as plantas, inclusive cadastrar usuários e mudar as configurações do sistema.")),
        el("label", { class: "switch" }, assistente, t("Permitir acesso ao assistente e ao histórico pessoal")));
      return;
    }
    const l = linhas[escolhida], perfil = perfilDe(l), nome = tServidor(perfil.nome);
    const valor = copia(comMudancas(perfil.permissoes, l.mudancas));
    const nota = el("p", { class: "muted" });
    const voltar = el("button", { type: "button", class: "btn outline", onclick: () => { l.mudancas = {}; desenhar(); } }, t("Voltar ao padrão do perfil"));
    const contar = () => {
      const n = contarMudancas(l.mudancas);
      voltar.hidden = !n;
      nota.textContent = n ? plural(n, "Perfil {perfil}, com {n} mudança só para esta pessoa, em amarelo.", "Perfil {perfil}, com {n} mudanças só para esta pessoa, em amarelo.", { perfil: nome })
        : t("Já preenchido pelo perfil {perfil}. Mude o que quiser só para esta pessoa.", { perfil: nome });
    };
    contar();
    oQuePode.replaceChildren(
      el("div", { class: "row between wrap" }, el("div", {}, el("h2", {}, nomePlanta(l) ? t("3. O que pode fazer em {planta}", { planta: nomePlanta(l) }) : t("3. O que pode fazer")), nota), voltar),
      quadro(catalogo, valor, perfil.permissoes, () => { l.mudancas = diferencas(perfil.permissoes, valor); contar(); desenharLinhas(); }));
  }
  const desenhar = () => { desenharLinhas(); desenharAcesso(); };

  const salvar = el("button", { type: "button", class: "btn filled", onclick: async () => {
    const dados = quem.ler();
    if (!dados) return;
    if (linhas.some((l) => l.planta_id === undefined)) { toast(t("Escolha a planta")); lista.querySelector('option[value=""]')?.parentElement.focus(); return; }
    Object.assign(dados, ehAdmin()
      ? { papel: "admin", planta_id: u.papel === "admin" ? u.planta_id : null, chat_ia_ativo: assistente.checked }
      : { acessos: linhas });
    if (ehAdmin() && u.papel !== "admin" && !await confirmSheet(t("Tornar administrador"),
      t("{nome} vai poder tudo no Nexus, em todas as plantas, inclusive mudar usuários e configurações.", { nome: dados.nome }))) return;
    salvar.disabled = true;
    try {
      if (usuario) await api.request("PUT", `/usuarios/${u.id}`, { body: dados, enfileirar: false });
      else await api.request("POST", "/usuarios", { body: { ...dados, ativo: true }, enfileirar: false });
      if (u.id === state.user?.id) ctx.atualizarChat();
      toast(t("Usuário salvo"));
      ir("usuarios");
    } catch (e) { mostrarErro(e, usuario ? t("salvar as alterações do usuário") : t("cadastrar o usuário")); }
    salvar.disabled = false;
  } }, t("Salvar"));

  desenhar();
  root.replaceChildren(
    cabecalho(usuario ? t("Editar usuário: {nome}", { nome: u.nome }) : t("Novo usuário"), { rota: "usuarios", nome: t("Usuários e permissões") },
      el("a", { class: "btn text", href: ROTA + "usuarios" }, t("Cancelar")), salvar),
    quem.elemento,
    el("section", { class: "card ac-secao" },
      el("div", { class: "row between wrap" }, el("div", {}, el("h2", {}, t("2. Onde trabalha e com qual perfil")),
        el("p", { class: "muted" }, t("Uma linha por planta. A lista de baixo mostra o que a linha marcada libera."))), adicionar),
      lista),
    oQuePode,
    ...(usuario ? [secaoMfa(u)] : []));
}

function secaoQuemE(u, lookups) {
  const campo = (rotulo, entrada, dica) => el("div", { class: "field" }, el("label", { for: entrada.id }, rotulo), entrada, dica || null);
  // Nomes próprios e `autocomplete` desligado: o navegador preenchia o login
  // de rede com o e-mail de quem estava cadastrando.
  const rede = el("input", { id: "usuario-rede", name: "conta-de-rede", autocomplete: "off", "data-lpignore": "true", placeholder: t("ex.: 20110030") });
  const nome = el("input", { id: "usuario-nome", name: "nome-da-pessoa", autocomplete: "off", required: true });
  const email = el("input", { id: "usuario-email", name: "email-da-pessoa", type: "email", autocomplete: "off", required: true });
  const senha = el("input", { id: "usuario-senha", name: "senha-inicial", type: "password", autocomplete: "new-password" });
  rede.value = u.login_ad || ""; nome.value = u.nome || ""; email.value = u.email || "";
  const departamento = el("select", { id: "usuario-departamento" }, el("option", { value: "" }, t("Sem departamento")),
    ...lookups.departamentos.map((d) => el("option", { value: d.id, selected: d.id === u.departamento_id }, d.nome)));
  const resultado = el("span", { class: "hint", role: "status" }, t("Em branco = conta local, com senha do próprio sistema."));
  const dicaSenha = el("span", { class: "hint" });

  function modo() {
    const ehRede = Boolean(rede.value.trim());
    // Senha digitada em conta de rede seria ignorada: melhor não deixar digitar.
    senha.disabled = ehRede;
    if (ehRede) senha.value = "";
    dicaSenha.textContent = ehRede ? t("Conta de rede: a senha é a do próprio AD.")
      : u.id ? t("Deixe em branco para manter a atual.") : t("A pessoa troca a senha no primeiro acesso.");
  }
  rede.addEventListener("input", modo);
  modo();

  const buscar = el("button", { type: "button", class: "btn outline", onclick: async () => {
    const login = rede.value.trim();
    if (!login) { toast(t("Digite o usuário de rede")); rede.focus(); return; }
    resultado.classList.remove("text-error");
    resultado.textContent = t("Consultando o diretório…");
    buscar.disabled = true;
    try {
      const r = await api.post("/admin/config/buscar-ad", { usuario: login });
      if (!r.ok) { resultado.textContent = tServidor(r.mensagem); return; }
      const d = r.dados || {};
      nome.value = d.nome || ""; email.value = d.email || ""; rede.value = d.login || login;
      modo();
      const texto = t("Encontrado: {nome}", { nome: d.nome }) + (d.departamento ? ` · ${d.departamento}` : "");
      const outro = r.ja_cadastrado && r.ja_cadastrado.id !== u.id;
      resultado.classList.toggle("text-error", Boolean(outro));
      resultado.textContent = outro ? t("{texto} — ATENÇÃO: já cadastrado como \"{nome}\".", { texto, nome: r.ja_cadastrado.nome }) : texto;
    } catch (e) {
      resultado.textContent = t("Não foi possível consultar o AD.");
      mostrarErro(e, t("buscar no AD"));
    } finally { buscar.disabled = false; }
  } }, t("Buscar no AD"));

  return {
    elemento: el("section", { class: "card ac-secao" }, el("h2", {}, t("1. Quem é")),
      el("div", { class: "ac-campos" },
        el("div", { class: "field" }, el("label", { for: rede.id }, t("Usuário de rede")), el("div", { class: "ac-rede" }, rede, buscar), resultado),
        campo(t("Nome *"), nome), campo(t("E-mail *"), email),
        campo(u.id ? t("Nova senha") : t("Senha"), senha, dicaSenha), campo(t("Departamento"), departamento))),
    ler() {
      for (const entrada of [nome, email]) if (!entrada.reportValidity()) return null;
      const dados = { nome: nome.value.trim(), email: email.value.trim(), login_ad: rede.value.trim() || null,
        departamento_id: departamento.value ? Number(departamento.value) : null };
      if (senha.value) dados.senha = senha.value;
      if (!u.id && !dados.login_ad && !dados.senha) { toast(t("Informe uma senha (conta local) ou busque o usuário no AD")); senha.focus(); return null; }
      return dados;
    },
  };
}

function secaoMfa(usuario) {
  const titulo = el("h2", {}, t("Verificação em duas etapas (MFA)"));
  if (usuario.id === state.user?.id) {
    return el("section", { class: "card ac-secao" }, titulo,
      el("p", { class: "muted" }, t("Se perdeu o acesso ao autenticador, peça a outro administrador para redefinir seu MFA nesta tela.")));
  }
  const redefinir = el("button", { type: "button", class: "btn outline", onclick: async () => {
    if (!await confirmSheet(t("Redefinir MFA"), t("Redefinir o MFA de {nome} ({email})? As sessões serão encerradas. No próximo login, essa pessoa precisará cadastrar um autenticador.", { nome: usuario.nome, email: usuario.email }))) return;
    redefinir.disabled = true;
    try {
      await api.request("POST", `/usuarios/${usuario.id}/mfa/redefinir`, { enfileirar: false });
      toast(t("MFA redefinido. O usuário deve cadastrar um autenticador no próximo login."));
    } catch (e) { mostrarErro(e, t("redefinir o MFA")); }
    redefinir.disabled = false;
  } }, t("Redefinir MFA"));
  return el("section", { class: "card ac-secao" }, el("div", { class: "row between wrap" },
    el("div", {}, titulo, el("p", { class: "muted" }, t("Use quando a pessoa perder ou trocar o celular."))), redefinir));
}

// ---------------------------------------------------------------------------
// Perfis de acesso
// ---------------------------------------------------------------------------
/** Uma frase com o que o perfil libera, montada a partir do que está marcado. */
function resumoDoPerfil(perfil, catalogo) {
  const { niveis, especiais } = perfil.permissoes;
  const modulos = catalogo.areas.flatMap((a) => a.modulos);
  const contar = (minimo) => modulos.filter((m) => niveis[m.chave] >= minimo).length;
  const partes = [plural(contar(1), "Vê {n} tela", "Vê {n} telas")];
  partes.push(contar(2) ? t("edita {n}", { n: contar(2) }) : t("não altera nada"));
  if (contar(3)) partes.push(t("exclui em {n}", { n: contar(3) }));
  const extras = catalogo.especiais.filter((e) => e.chave !== "assistente" && especiais[e.chave]).map((e) => tServidor(e.rotulo));
  return [partes.join(", ") + ".", ...extras.map((e) => e + ".")].join(" ");
}

export async function renderPerfis(root) {
  const [{ perfis, administradores }, catalogo] = await Promise.all([api.get("/acessos/perfis"), api.get("/acessos/catalogo")]);
  if (!root.isConnected) return;
  const pessoas = (n) => n ? plural(n, "{n} pessoa", "{n} pessoas") : t("Ninguém ainda");
  const cartao = (icone, nome, descricao, resumo, n, acao) => el("article", { class: "card ac-perfil" },
    el("div", { class: "ac-perfil-topo" }, el("span", { class: "ac-icone", html: icon(icone, 20) }), el("h3", {}, nome)),
    descricao ? el("p", { class: "muted" }, descricao) : null, el("p", {}, resumo),
    el("div", { class: "ac-perfil-pe" }, el("span", { class: "muted" }, pessoas(n)), acao));
  root.append(
    el("div", { class: "row between wrap ac-intro" },
      el("p", { class: "muted" }, t("O perfil é um modelo pronto. Mudou o perfil, muda para todo mundo que usa ele.")),
      el("a", { class: "btn filled", href: ROTA + "perfis&perfil=novo", html: icon("add", 18) }, t("Novo perfil"))),
    el("div", { class: "ac-perfis" },
      cartao("shield", t("Administrador"), t("Cuida do sistema inteiro."), t("Tudo, em todas as plantas, inclusive usuários e configurações."), administradores, etiqueta(t("Fixo"))),
      ...perfis.map((p) => cartao(ICONE_PERFIL[p.chave] || "cadastros", tServidor(p.nome), p.descricao && tServidor(p.descricao), resumoDoPerfil(p, catalogo), p.pessoas,
        el("a", { class: "btn text", href: `${ROTA}perfis&perfil=${p.id}`, "aria-label": t("Editar perfil {nome}", { nome: tServidor(p.nome) }) }, t("Editar"))))));
}

export async function renderEditorPerfil(root, id, base) {
  const [{ perfis }, catalogo] = await Promise.all([api.get("/acessos/perfis"), api.get("/acessos/catalogo")]);
  if (!root.isConnected) return;
  const novo = id === "novo";
  const perfil = novo ? null : perfis.find((p) => p.id === Number(id));
  if (!novo && !perfil) { toast(t("Perfil não encontrado")); ir("perfis"); return; }
  const modelo = perfil || perfis.find((p) => p.id === Number(base)) || perfis.find((p) => p.chave === "consulta");

  const nome = el("input", { id: "perfil-nome", required: true, maxlength: 120, autocomplete: "off" });
  const descricao = el("input", { id: "perfil-descricao", maxlength: 300, autocomplete: "off", placeholder: t("Ex.: Estagiário que só consulta equipamentos") });
  nome.value = perfil ? perfil.nome : base ? t("{nome} (cópia)", { nome: tServidor(modelo.nome) }) : "";
  descricao.value = perfil?.descricao || "";
  const valor = copia(modelo.permissoes);

  async function gravar(corpo) {
    salvar.disabled = true;
    try {
      await api.request(novo ? "POST" : "PUT", novo ? "/acessos/perfis" : `/acessos/perfis/${perfil.id}`, { body: corpo, enfileirar: false });
      toast(t("Perfil salvo"));
      ir("perfis");
    } catch (e) { mostrarErro(e, t("salvar o perfil")); }
    salvar.disabled = false;
  }
  const salvar = el("button", { type: "button", class: "btn filled", onclick: async () => {
    if (!nome.reportValidity()) return;
    const corpo = { nome: nome.value.trim(), descricao: descricao.value.trim() || null, permissoes: valor };
    if (!perfil?.pessoas) { await gravar(corpo); return; }
    salvar.disabled = true;
    try {
      const { pessoas } = await api.request("POST", `/acessos/perfis/${perfil.id}/previa`, { body: corpo, enfileirar: false });
      if (pessoas.length) confirmarImpacto(pessoas, () => gravar(corpo));
      else await gravar(corpo);
    } catch (e) { mostrarErro(e, t("salvar o perfil")); }
    salvar.disabled = false;
  } }, t("Salvar perfil"));
  const excluir = perfil && !perfil.chave ? el("button", { type: "button", class: "btn text danger", onclick: async () => {
    if (!await confirmSheet(t("Excluir perfil"), t("Excluir o perfil {nome}?", { nome: perfil.nome }))) return;
    try { await api.del(`/acessos/perfis/${perfil.id}`); toast(t("Perfil excluído")); ir("perfis"); }
    catch (e) { mostrarErro(e, t("excluir o perfil")); }
  } }, t("Excluir")) : null;

  root.replaceChildren(
    cabecalho(novo ? t("Novo perfil") : t("Perfil {nome}", { nome: tServidor(perfil.nome) }), { rota: "perfis", nome: t("Perfis de acesso") },
      excluir, novo ? null : el("a", { class: "btn outline", href: `${ROTA}perfis&perfil=novo&base=${perfil.id}` }, t("Duplicar")),
      el("a", { class: "btn text", href: ROTA + "perfis" }, t("Cancelar")), salvar),
    el("section", { class: "card ac-secao" }, el("div", { class: "ac-campos dois" },
      el("div", { class: "field" }, el("label", { for: nome.id }, t("Nome *")), nome),
      el("div", { class: "field" }, el("label", { for: descricao.id }, t("Para que serve")), descricao))),
    el("section", { class: "card ac-secao" }, el("h2", {}, t("O que este perfil pode fazer")),
      el("p", { class: "muted" }, t("Cada nível inclui o anterior: quem edita também vê, quem exclui também edita.")), quadro(catalogo, valor, null)),
    perfil ? el("section", { class: "card ac-secao" }, el("b", {}, plural(perfil.pessoas, "{n} pessoa usa este perfil", "{n} pessoas usam este perfil")),
      el("p", { class: "muted" }, t("Ao salvar, o Nexus mostra quem ganha e quem perde acesso antes de confirmar."))) : "");
}

function confirmarImpacto(pessoas, confirmar) {
  const valor = (a, v) => a.tipo === "nivel" ? NIVEIS[v] : v ? t("Sim") : t("Não");
  // "Só o departamento" e "só dados básicos" são limites: ligar tira acesso.
  const ganha = (a) => (Number(a.depois) > Number(a.antes)) !== ["so_departamento", "dados_basicos"].includes(a.chave);
  dialog({
    title: plural(pessoas.length, "{n} pessoa será afetada", "{n} pessoas serão afetadas"), wide: true,
    body: el("div", { class: "ac-impacto" }, ...pessoas.map((p) => el("div", {},
      el("b", {}, p.nome), el("span", { class: "muted" }, ` · ${p.planta || t("Todas as plantas")}${p.ativo ? "" : ` · ${t("Inativa")}`}`),
      el("ul", {}, ...p.alteracoes.map((a) => el("li", {},
        el("span", { class: `ac-et ${ganha(a) ? "ganha" : "perde"}` }, ganha(a) ? t("Ganha") : t("Perde")),
        ` ${tServidor(a.rotulo)}: ${valor(a, a.antes)} → ${valor(a, a.depois)}`)))))),
    actions: [{ label: t("Cancelar"), variant: "text" },
      { label: t("Confirmar e salvar"), variant: "filled", onClick: (fechar) => { fechar(); confirmar(); } }],
  });
}
