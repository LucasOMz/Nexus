/**
 * Administração → Funcionários: as pessoas da empresa, copiadas do AD.
 *
 * Duas abas: a lista e a sincronização (as OUs de cada planta e o horário).
 * Nada aqui cria acesso ao Nexus nem altera o AD.
 * @module views/admin_funcionarios
 */
import { api } from "../api.js";
import { el, icon, toast, dialog, confirmSheet, emptyState, mostrarErro, fmtDate } from "../ui.js";
import { botaoDoTermo, fimDoPeriodo, iniciais, seloDoTermo } from "../donos.js";
import { LOCALE, plural, t, tServidor } from "../idioma.js";

const ROTA = "#/admin?aba=funcionarios";
const PAGINA = 50;

const ic = (nome, tamanho = 18) => el("span", { class: "fn-ic", html: icon(nome, tamanho) });
const selo = (tipo, texto, dica) => el("span", { class: `ac-et ${tipo}`, title: dica || null }, texto);
const semDominio = (dn) => dn.split(/,(?=\s*DC=)/i)[0];

function quando(iso) {
  const d = new Date(iso);
  const hora = d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
  const ontem = new Date();
  ontem.setDate(ontem.getDate() - 1);
  if (d.toDateString() === new Date().toDateString()) return t("Hoje, {hora}", { hora });
  if (d.toDateString() === ontem.toDateString()) return t("Ontem, {hora}", { hora });
  return fmtDate(iso, true);
}

export async function renderFuncionarios(root) {
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  const naSincronizacao = params.get("ver") === "sincronizacao";
  const botao = el("button", { type: "button", class: `btn ${naSincronizacao ? "filled" : "outline"}` });
  const corpo = el("div", {});
  let painel = await api.get("/admin/funcionarios/sincronizacao");
  if (!root.isConnected) return;

  const aba = (rota, nome, ativa) => el("a", { href: rota, class: ativa ? "on" : null, "aria-current": ativa ? "page" : null }, nome);
  root.append(
    el("div", { class: "row between wrap adm-area-cab" },
      el("div", {}, el("h2", { class: "rl-titulo" }, t("Funcionários")),
        el("p", { class: "muted rl-meta" }, t("Todo mundo da empresa, copiado do AD. Estar aqui não dá acesso ao Nexus."))),
      botao),
    el("nav", { class: "ac-abas", "aria-label": t("Funcionários") },
      aba(ROTA, t("Lista"), !naSincronizacao), aba(`${ROTA}&ver=sincronizacao`, t("Sincronização com o AD"), naSincronizacao)),
    corpo);

  const desenhar = naSincronizacao ? desenharSincronizacao : await montarLista(corpo, params.get("situacao") || "");
  const atualizarBotao = () => {
    botao.disabled = painel.rodando || !painel.ad_ligado || !painel.ous.length;
    botao.innerHTML = `${icon("refresh", 18)} ${painel.rodando ? t("Sincronizando…") : t("Sincronizar agora")}`;
  };

  async function recarregar() {
    painel = await api.get("/admin/funcionarios/sincronizacao");
    if (!root.isConnected) return;
    atualizarBotao();
    await desenhar(corpo, painel, { recarregar, disparar });
  }

  /** Espera a leitura do AD terminar, sem prender a tela. */
  async function acompanhar() {
    while (root.isConnected && painel.rodando) {
      await new Promise((fim) => setTimeout(fim, 1500));
      if (!root.isConnected) return;
      painel = await api.get("/admin/funcionarios/sincronizacao").catch(() => painel);
    }
    if (!root.isConnected) return;
    toast(painel.erro ? tServidor(painel.erro) : t("Funcionários sincronizados"));
    await recarregar();
  }

  async function disparar(caminho = "/admin/funcionarios/sincronizar") {
    botao.disabled = true;
    try {
      await api.post(caminho);
      painel.rodando = true;
      atualizarBotao();
      await acompanhar();
    } catch (e) { atualizarBotao(); mostrarErro(e, t("sincronizar os funcionários")); }
  }

  botao.addEventListener("click", () => disparar());
  atualizarBotao();
  await desenhar(corpo, painel, { recarregar, disparar });
  if (painel.rodando) acompanhar().catch((e) => mostrarErro(e));
}

// ---------------------------------------------------------------------------
// Lista
// ---------------------------------------------------------------------------
async function montarLista(corpo, situacaoInicial) {
  const plantas = await api.get("/admin/plantas").catch(() => []);
  const seletor = (rotulo, opcoes, valor = "") => {
    const s = el("select", { "aria-label": rotulo, onchange: () => buscar() }, ...opcoes.map(([v, nome]) => el("option", { value: v }, nome)));
    s.value = valor;
    return s;
  };
  const planta = seletor(t("Planta"), [["", t("Todas as plantas")], ...plantas.map((p) => [p.id, p.nome])]);
  const situacao = seletor(t("Situação"), [["", t("Ativos e desligados")], ["ativo", t("Só ativos")], ["desligado", t("Só desligados")],
    ["pendente", t("Falta devolver")], ["nao_encontrado", t("Não encontrados no AD")]], situacaoInicial);
  let espera;
  const busca = el("input", { type: "search", placeholder: t("Nome, login, matrícula ou e-mail"), "aria-label": t("Nome, login, matrícula ou e-mail"),
    oninput: () => { clearTimeout(espera); espera = setTimeout(() => buscar(), 250); } });
  const linhas = el("tbody", {});
  const tabela = el("div", { class: "table-wrap" }, el("table", { class: "data adm-usuarios fn-tabela" },
    el("thead", {}, el("tr", {}, ...[t("Funcionário"), t("Departamento"), t("Planta"), t("Equipamentos"), t("Situação")].map((r) => el("th", { scope: "col" }, r)))),
    linhas));
  const vazio = el("div", {});
  const resumo = el("span", { role: "status" });
  const mais = el("button", { type: "button", class: "btn text small", onclick: () => buscar(true) }, t("Mostrar mais"));
  corpo.append(el("section", { class: "card ac-secao" },
    el("div", { class: "fn-filtros adm-filtros-dir" }, el("label", { class: "ativos-busca" }, ic("search"), busca), planta, situacao),
    tabela, vazio, el("div", { class: "fn-rodape" }, resumo, mais)));

  let pedido = 0, total = 0;
  async function buscar(continuar = false) {
    const meu = ++pedido;
    const inicio = continuar ? linhas.children.length : 0;
    let r;
    try {
      r = await api.get("/admin/funcionarios", { busca: busca.value.trim() || undefined, planta_id: planta.value || undefined,
        situacao: situacao.value || undefined, limite: PAGINA, inicio });
    } catch (e) { if (meu === pedido) mostrarErro(e, t("carregar os funcionários")); return; }
    if (meu !== pedido || !corpo.isConnected) return;
    if (!continuar) linhas.replaceChildren();
    linhas.append(...r.itens.map(linhaPessoa));
    total = r.total;
    const n = linhas.children.length;
    tabela.hidden = !n;
    mais.hidden = n >= total;
    vazio.replaceChildren(...(n ? [] : [r.geral
      ? emptyState("search", t("Ninguém encontrado"), t("Ajuste a busca ou os filtros."))
      : emptyState("user", t("Nenhum funcionário ainda"), t("Abra a aba Sincronização com o AD, cadastre as OUs e sincronize."))]));
    const leitura = r.sucesso_em ? ` · ${t("última sincronização")}: ${quando(r.sucesso_em)}` : "";
    resumo.textContent = r.geral ? t("Mostrando {n} de {n2}", { n, n2: total }) + leitura : "";
  }
  return () => buscar();
}

function linhaPessoa(p) {
  const n = p.equipamentos.length;
  return el("tr", {},
    el("td", {}, el("div", { class: "pes" }, el("span", { class: "a" }, iniciais(p.nome)),
      el("div", { class: "pt", title: p.email || null }, el("button", { type: "button", class: "fn-nome", onclick: () => verPessoa(p) }, p.nome),
        el("span", {}, p.login, p.matricula ? " · " : null, p.matricula ? el("span", { class: "fn-junto" }, t("Matrícula {n}", { n: p.matricula })) : null)))),
    el("td", {}, p.departamento || "—"),
    el("td", {}, p.planta || "—"),
    el("td", {}, n ? el("button", { type: "button", class: "fn-qtd", title: t("Ver equipamentos"), onclick: () => verPessoa(p) }, String(n)) : "0"),
    el("td", {}, seloDaPessoa(p, n)));
}

function seloDaPessoa(p, n) {
  if (p.situacao === "ativo") return selo("ganha", t("Ativo no AD"));
  const naoEncontrado = p.situacao === "nao_encontrado";
  const data = p.situacao_em && fmtDate(p.situacao_em);
  if (n) return selo("mudou", naoEncontrado ? t("Não encontrado · falta devolver") : t("Desligado · falta devolver"), data);
  if (naoEncontrado) return selo("fn-neutro", t("Não encontrado no AD"), data);
  return selo("fn-neutro", data ? t("Desligado em {data}", { data }) : t("Desligado"));
}

async function verPessoa(p) {
  const corpo = el("div", {}, el("p", { class: "muted", role: "status" }, t("Carregando…")));
  const n = p.equipamentos.length;
  const d = dialog({ title: p.nome, wide: true, actions: [{ label: t("Fechar") }], body: el("div", { class: "dn-ficha" },
    el("p", { class: "muted" }, [p.login, p.matricula ? t("Matrícula {n}", { n: p.matricula }) : null, p.departamento, p.planta].filter(Boolean).join(" · "),
      " ", seloDaPessoa(p, n)), corpo) });
  let itens;
  try { itens = await api.get(`/admin/funcionarios/${p.id}/equipamentos`); }
  catch (e) { corpo.replaceChildren(el("p", { role: "alert" }, tServidor(e.message))); return; }
  const quadro = (titulo, linhas, periodo) => [el("h3", {}, `${titulo} · ${linhas.length}`),
    linhas.length ? el("div", { class: "table-wrap" }, el("table", { class: "data dn-tabela" },
      el("thead", {}, el("tr", {}, ...[t("Equipamento"), ...periodo, t("Termo"), ""].map((r) => el("th", { scope: "col" }, r)))),
      el("tbody", {}, ...linhas.map((a) => el("tr", {},
        el("td", {}, a.excluido ? el("b", {}, a.patrimonio)
          : el("a", { class: "fa-link", href: `#/ativos?id=${a.ativo_id}`, onclick: () => d.close() }, a.patrimonio),
        el("small", {}, [a.modelo, a.atual && a.status === "manutencao" ? t("em manutenção") : null, a.excluido ? t("excluído do inventário") : null].filter(Boolean).join(" · "))),
        el("td", {}, fmtDate(a.de)),
        a.atual ? null : el("td", {}, ...fimDoPeriodo(a)),
        el("td", {}, seloDoTermo(a)),
        el("td", {}, a.excluido ? null : botaoDoTermo(a, a.ativo_id, `/admin/funcionarios/${p.id}/termos/${a.termo?.id}/pdf`, `termo-${a.patrimonio}.pdf`)))))))
      : el("p", { class: "muted" }, t("Nenhum."))];
  corpo.replaceChildren(...quadro(t("Equipamentos atuais"), itens.filter((a) => a.atual), [t("Desde")]),
    ...quadro(t("Já devolveu"), itens.filter((a) => !a.atual), [t("De"), t("Até")]));
}

// ---------------------------------------------------------------------------
// Sincronização
// ---------------------------------------------------------------------------
async function desenharSincronizacao(corpo, p, { recarregar, disparar }) {
  const cartao = (rotulo, valor, detalhe) => el("div", { class: "card" }, el("span", {}, rotulo), el("b", {}, String(valor)), el("span", {}, detalhe));
  const rodou = Boolean(p.sucesso_em);
  const segundos = Math.max(1, Math.round(p.duracao_s || 0));
  const semRodar = t("ainda não rodou");
  const partes = [];
  if (!p.ad_ligado) {
    partes.push(el("div", { class: "fn-faixa aviso" }, ic("alerta"), el("span", {}, t("A integração com o AD está desligada.")),
      el("a", { href: "#/admin?aba=auth" }, t("Abrir Autenticação (AD)"))));
  } else if (p.erro && p.ous.length) {
    partes.push(el("div", { class: "fn-faixa aviso", role: "alert" }, ic("alerta"),
      el("span", {}, el("b", {}, t("A última tentativa falhou.")), " ", tServidor(p.erro))));
  }
  partes.push(
    el("div", { class: "fn-numeros" },
      cartao(t("Última sincronização"), rodou ? quando(p.sucesso_em) : "—",
        rodou ? plural(segundos, "levou {n} segundo", "levou {n} segundos") : semRodar),
      cartao(t("Novos"), rodou ? p.novos : "—", t("entraram na lista")),
      cartao(t("Atualizados"), rodou ? p.atualizados : "—", t("nome, setor ou planta")),
      cartao(t("Desligados"), rodou ? p.desligados : "—", [
        p.com_equipamento ? plural(p.com_equipamento, "{n} pessoa ainda tem equipamento", "{n} pessoas ainda têm equipamento") : t("nada para devolver"),
        p.nao_encontrados ? plural(p.nao_encontrados, "{n} não encontrado no AD", "{n} não encontrados no AD") : "",
      ].filter(Boolean).join(" · "))),
    secaoOus(p, recarregar, disparar), secaoHorario(p));
  corpo.replaceChildren(...partes);
}

function secaoOus(p, recarregar, disparar) {
  const cab = el("div", { class: "row between wrap fn-secao-cab" },
    el("div", {}, el("h2", {}, t("OUs do AD")), el("p", { class: "muted" }, t("Cada OU alimenta uma planta. Na de desligados, a pessoa mantém a última planta."))),
    el("button", { type: "button", class: "btn outline", disabled: p.rodando || null, onclick: () => abrirOu(null, recarregar),
      html: `${icon("add", 18)} ${t("Adicionar OU")}` }));
  if (!p.ous.length) {
    return el("section", { class: "card ac-secao" }, cab,
      emptyState("integracoes", t("Nenhuma OU cadastrada"), t("Adicione a OU de usuários de cada planta e a OU de desligados.")));
  }
  const estado = (o) => {
    if (o.situacao === "ok") return selo("ganha", t("Tudo certo"));
    if (o.situacao === "vazia") return selo("mudou", t("Veio vazia · nada mudou"));
    if (o.situacao === "encolheu") return selo("mudou", t("Veio só com {n} · nada mudou", { n: o.pessoas_lidas }));
    if (o.situacao === "erro") return el("div", {}, selo("perde", t("Não foi lida")), el("small", { class: "fn-motivo" }, tServidor(o.mensagem)));
    return selo("fn-neutro", t("Ainda não lida"));
  };
  const aceitar = async (o) => {
    if (await confirmSheet(t("Aceitar a mudança"),
      plural(o.pessoas_lidas, "A OU agora tem {n} pessoa; antes eram {antes}. Quem saiu dela fica como não encontrado no AD. Aceite só se a mudança é de verdade.",
        "A OU agora tem {n} pessoas; antes eram {antes}. Quem saiu dela fica como não encontrado no AD. Aceite só se a mudança é de verdade.", { antes: o.pessoas }),
      { confirmLabel: t("Aceitar"), danger: false })) await disparar(`/admin/funcionarios/ous/${o.id}/aceitar`);
  };
  return el("section", { class: "card ac-secao" }, cab,
    el("div", { class: "table-wrap" }, el("table", { class: "data adm-usuarios fn-tabela" },
      el("thead", {}, el("tr", {}, ...["OU", t("Tipo"), t("Planta"), t("Pessoas"), t("Situação"), ""].map((r) => el("th", { scope: "col" }, r)))),
      el("tbody", {}, ...p.ous.map((o) => el("tr", {},
        el("td", { title: o.caminho }, el("code", { class: "fn-ou" }, ...semDominio(o.caminho).split(/(?<=,)/).flatMap((parte) => [parte, el("wbr")]))),
        el("td", {}, o.tipo === "ativos" ? t("Funcionários") : t("Desligados")),
        el("td", {}, o.tipo === "ativos" ? o.planta || "—" : t("Mantém a última")),
        el("td", {}, String(o.pessoas)),
        el("td", {}, estado(o)),
        el("td", { class: "fn-acoes" },
          o.pessoas && ["vazia", "encolheu"].includes(o.situacao)
            ? el("button", { type: "button", class: "btn text small", disabled: p.rodando || null, onclick: () => aceitar(o) }, t("Aceitar")) : null,
          el("button", { type: "button", class: "btn text small", disabled: p.rodando || null, onclick: () => abrirOu(o, recarregar) }, t("Editar")))))))));
}

function secaoHorario(p) {
  const frequencia = el("select", { "aria-label": t("Dias") }, ...[["diaria", t("Todos os dias")], ["uteis", t("Segunda a sexta")], ["manual", t("Só manual")]]
    .map(([v, nome]) => el("option", { value: v }, nome)));
  frequencia.value = p.frequencia;
  const hora = el("input", { type: "time", value: p.hora, "aria-label": t("Horário"), required: "" });
  const ajustar = () => { hora.hidden = frequencia.value === "manual"; };
  frequencia.addEventListener("change", ajustar);
  ajustar();
  const proxima = el("p", { class: "muted" });
  const mostrarProxima = (iso) => { proxima.textContent = iso ? t("Próxima: {data}", { data: fmtDate(iso, true) }) : ""; proxima.hidden = !iso; };
  mostrarProxima(p.proxima);
  const salvar = el("button", { type: "button", class: "btn filled" }, t("Salvar"));
  salvar.addEventListener("click", async () => {
    if (!hora.reportValidity()) return;
    salvar.disabled = true;
    try {
      mostrarProxima((await api.put("/admin/funcionarios/sincronizacao", { frequencia: frequencia.value, hora: hora.value })).proxima);
      toast(t("Horário salvo"));
    } catch (e) { mostrarErro(e, t("salvar o horário")); }
    salvar.disabled = false;
  });
  return el("section", { class: "card ac-secao" }, el("div", { class: "row between wrap" },
    el("div", {}, el("h2", {}, t("Horário")), el("p", { class: "muted" }, t("O Nexus só lê o AD, nunca altera nada nele.")), proxima),
    el("div", { class: "adm-filtros-dir fn-horario" }, frequencia, hora, salvar)));
}

// ---------------------------------------------------------------------------
// Cadastro da OU
// ---------------------------------------------------------------------------
async function abrirOu(ou, recarregar) {
  let plantas;
  try { plantas = await api.get("/admin/plantas"); } catch (e) { mostrarErro(e, t("carregar as plantas")); return; }
  const caminho = el("input", { value: ou?.caminho || "", placeholder: "OU=Usuarios,OU=Planta,DC=empresa,DC=local", spellcheck: "false", autocomplete: "off", id: "fn-caminho" });
  const planta = el("select", { id: "fn-planta" }, el("option", { value: "" }, t("Escolha a planta")), ...plantas.map((p) => el("option", { value: p.id }, p.nome)));
  planta.value = ou?.planta_id || "";
  const campoPlanta = el("div", { class: "field" }, el("label", { for: "fn-planta" }, t("Planta")), planta);
  let tipo = ou?.tipo || "ativos";
  const tipos = [["ativos", t("Funcionários ativos")], ["desligados", t("Desligados (trash)")]].map(([valor, nome]) =>
    el("button", { type: "button", onclick: () => { tipo = valor; mostrarTipo(); } }, nome));
  const mostrarTipo = () => {
    tipos.forEach((b, i) => { const on = (i === 0) === (tipo === "ativos"); b.className = on ? "on" : ""; b.setAttribute("aria-pressed", String(on)); });
    campoPlanta.hidden = tipo !== "ativos";
  };
  mostrarTipo();

  const resultado = el("div", { role: "status" });
  const achadas = el("div", { class: "fn-achadas", hidden: "" });
  caminho.addEventListener("input", () => resultado.replaceChildren());
  const faixa = (classe, icone, ...conteudo) => resultado.replaceChildren(el("div", { class: `fn-faixa ${classe}` }, ic(icone), el("span", {}, ...conteudo)));

  const procurar = el("button", { type: "button", class: "btn outline" }, t("Procurar"));
  procurar.addEventListener("click", async () => {
    procurar.disabled = true;
    try {
      const { ous } = await api.get("/admin/funcionarios/ous/procurar");
      const filtro = el("input", { type: "search", placeholder: t("Filtrar OUs"), "aria-label": t("Filtrar OUs") });
      const lista = el("div", {});
      const listar = () => {
        const termo = filtro.value.trim().toLowerCase();
        const itens = ous.filter((dn) => dn.toLowerCase().includes(termo));
        lista.replaceChildren(...(itens.length ? itens.map((dn) => el("button", { type: "button", title: dn, onclick: () => {
          caminho.value = dn; achadas.hidden = true; resultado.replaceChildren();
        } }, semDominio(dn))) : [el("p", { class: "muted" }, t("Nenhuma OU encontrada."))]));
      };
      filtro.addEventListener("input", listar);
      listar();
      achadas.replaceChildren(filtro, lista);
      achadas.hidden = false;
      filtro.focus();
    } catch (e) { mostrarErro(e, t("procurar as OUs")); }
    procurar.disabled = false;
  });

  const testar = el("button", { type: "button", class: "btn outline" }, t("Testar"));
  testar.addEventListener("click", async () => {
    if (!caminho.value.trim()) { caminho.focus(); return; }
    const testado = caminho.value;
    testar.disabled = true;
    resultado.replaceChildren(el("p", { class: "muted" }, t("Lendo o AD…")));
    try {
      const r = await api.post("/admin/funcionarios/ous/testar", { caminho: testado });
      if (caminho.value === testado) mostrarTeste(r);
    } catch (e) { resultado.replaceChildren(); mostrarErro(e, t("testar a OU")); }
    testar.disabled = false;
  });
  function mostrarTeste(r) {
    if (!r.ok) { faixa("aviso", "alerta", tServidor(r.mensagem)); return; }
    if (!r.pessoas) faixa("aviso", "alerta", t("Nenhuma pessoa encontrada nesta OU."));
    else faixa("", "check", el("b", {}, plural(r.pessoas, "{n} pessoa encontrada.", "{n} pessoas encontradas.")), " ", t("Ex.: {nomes}.", { nomes: r.exemplos.join(", ") }));
    const notas = [r.sem_matricula ? plural(r.sem_matricula, "{n} pessoa está sem matrícula no AD.", "{n} pessoas estão sem matrícula no AD.") : "",
      r.fora ? plural(r.fora, "{n} conta sem nome completo ficou de fora.", "{n} contas sem nome completo ficaram de fora.") : ""].filter(Boolean);
    if (notas.length) resultado.append(el("p", { class: "muted fn-nota" }, notas.join(" ")));
  }

  const acoes = [];
  if (ou) {
    acoes.push({ label: t("Excluir"), variant: "text fn-excluir", onClick: async (fechar) => {
      if (!await confirmSheet(t("Excluir OU"), t("O Nexus deixa de ler esta OU. As pessoas dela continuam na lista e, na próxima sincronização, ficam como não encontradas no AD. Nada muda no AD."), { confirmLabel: t("Excluir") })) return;
      try { await api.del(`/admin/funcionarios/ous/${ou.id}`); fechar(); toast(t("OU excluída")); await recarregar(); }
      catch (e) { mostrarErro(e, t("excluir a OU")); }
    } });
  }
  acoes.push({ label: t("Cancelar"), variant: "text" }, { elemento: testar },
    { label: t("Salvar OU"), variant: "filled", onClick: async (fechar) => {
      if (!caminho.value.trim()) { toast(t("Informe o caminho da OU")); caminho.focus(); return; }
      if (tipo === "ativos" && !planta.value) { toast(t("Escolha a planta desta OU.")); planta.focus(); return; }
      const dados = { caminho: caminho.value, tipo, planta_id: tipo === "ativos" ? Number(planta.value) : null };
      try {
        if (ou) await api.put(`/admin/funcionarios/ous/${ou.id}`, dados);
        else await api.post("/admin/funcionarios/ous", dados);
        fechar();
        toast(t("OU salva. Ela entra na próxima sincronização."));
        await recarregar();
      } catch (e) { mostrarErro(e, t("salvar a OU")); }
    } });
  dialog({
    title: ou ? t("Editar OU") : t("Adicionar OU"),
    fixa: true,
    body: el("div", { class: "fn-form" },
      el("p", { class: "muted" }, t("Escolha a pasta do AD e a planta que ela alimenta.")),
      el("div", { class: "field" }, el("label", { for: "fn-caminho" }, t("Caminho da OU")), el("div", { class: "ac-rede" }, caminho, procurar)), achadas,
      el("div", { class: "field" }, el("span", { class: "fn-rotulo" }, t("Quem está nesta OU?")), el("div", { class: "fn-tipos" }, ...tipos)),
      campoPlanta, resultado),
    actions: acoes,
  });
}
