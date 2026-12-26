/**
 * Recursos Humanos: procurar quem vai sair, ver o que está com a pessoa e pedir a devolução.
 *
 * `#/rh` a busca e as solicitações · `#/rh?pessoa=3` pedir · `#/rh/48` acompanhar.
 * O servidor só entrega gente da planta de quem está usando.
 * @module views/rh
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, confirmSheet, emptyState, fmtDate, mostrarErro } from "../ui.js";
import { QUEM_ENTREGA, abas, avisarMudanca, botaoComprovante, carregando, dataHora, detalhe, endereco, equipamento, hora, ic, naoAbriu, opcoes, pessoa,
  seloDoPedido, tabela, topo, trilha } from "../devolucao.js";
import { plural, t, tServidor } from "../idioma.js";

const ROTA = "#/rh";
const PAGINA = 50;
const TITULO = t("Recursos Humanos");
let busca = "";
let recemEnviada = null;

const pode = () => state.podeEditar("rh");
const quantos = (n) => (n ? plural(n, "{n} equipamento", "{n} equipamentos") : t("Nenhum equipamento"));

export async function renderRh(root) {
  ctx.setTitle(TITULO);
  ctx.setFab(null);
  const { id, params } = endereco();
  const pessoaId = Number(params.get("pessoa")) || null;
  if (id) return mostrarPedido(root, id);
  if (pessoaId) return mostrarPessoa(root, pessoaId);
  return mostrarInicio(root);
}

// ---------------------------------------------------------------------------
// Início
// ---------------------------------------------------------------------------
async function mostrarInicio(root) {
  const planta = state.plantasAcesso.find((p) => p.id === state.plantaAtiva)?.nome;
  const achados = el("div", {}), resumo = el("p", { class: "muted dv-nota", role: "status" });
  const lista = el("div", {});
  let espera, pedido = 0;
  const campo = el("input", { type: "search", value: busca, autocomplete: "off", spellcheck: "false",
    placeholder: t("Nome, login ou matrícula"), "aria-label": t("Nome, login ou matrícula"),
    oninput: () => { busca = campo.value; clearTimeout(espera); espera = setTimeout(procurar, 250); } });
  root.replaceChildren(
    topo(TITULO, planta ? t("Devolução de equipamentos de quem está saindo da empresa · planta {planta}", { planta })
      : t("Devolução de equipamentos de quem está saindo da empresa")),
    el("section", { class: "card dv-cartao" }, el("h2", {}, t("Quem vai sair?")), el("label", { class: "dv-busca" }, ic("search"), campo), achados, resumo),
    el("section", { class: "card dv-cartao" }, el("h2", {}, t("Solicitações da planta")), lista));

  async function procurar() {
    const meu = ++pedido, termo = busca.trim();
    let r = { itens: [] };
    if (termo.length > 1) {
      try { r = await api.get("/rh/pessoas", { busca: termo }); }
      catch (e) { if (meu === pedido) { achados.replaceChildren(); resumo.textContent = tServidor(e.message); } return; }
    }
    if (meu !== pedido || !root.isConnected) return;
    achados.replaceChildren(r.itens.length ? tabela(null, r.itens.map(linhaPessoa)) : "");
    resumo.textContent = termo.length < 2 ? "" : !r.itens.length ? t("Ninguém encontrado nesta planta.") : r.mais ? t("Há mais gente. Digite mais para filtrar.") : "";
  }
  procurar();
  await listar("abertos");

  async function listar(situacao) {
    let r;
    try { r = await api.get("/rh/pedidos", { situacao, limite: PAGINA }); }
    catch (e) { lista.replaceChildren(el("p", { role: "alert" }, tServidor(e.message))); return; }
    if (!root.isConnected) return;
    const itens = r.itens, corpo = el("div", {});
    const mais = el("button", { type: "button", class: "btn text small", onclick: async () => {
      mais.disabled = true;
      try { itens.push(...(await api.get("/rh/pedidos", { situacao, limite: PAGINA, inicio: itens.length })).itens); pintar(); }
      catch (e) { mostrarErro(e); }
      mais.disabled = false;
    } }, t("Mostrar mais"));
    const pintar = () => {
      corpo.replaceChildren(itens.length
        ? tabela([t("Pessoa"), t("Data da saída"), t("Equipamentos"), t("Situação"), ""], itens.map(linhaPedido))
        : situacao === "abertos" ? emptyState("check", t("Nenhuma solicitação aberta"), t("Procure acima quem vai sair para pedir a devolução."))
          : emptyState("doc", t("Nenhuma solicitação concluída"), t("Quando a TI terminar, o comprovante fica aqui.")));
      mais.hidden = situacao === "abertos" || itens.length >= r.concluidos;
    };
    pintar();
    lista.replaceChildren(abas(t("Solicitações da planta"), [["abertos", t("Abertas · {n}", { n: r.abertos })], ["concluidos", t("Concluídas · {n}", { n: r.concluidos })]],
      situacao, listar), corpo, mais);
  }
}

function linhaPessoa(p) {
  const acao = p.pedido ? el("a", { class: "btn outline", href: `${ROTA}/${p.pedido}` }, t("Ver solicitação"))
    : el("a", { class: "btn outline", href: `${ROTA}?pessoa=${p.id}`, "aria-label": t("Abrir {nome}", { nome: p.nome }) }, t("Abrir"));
  const nota = p.pedido ? t("devolução já solicitada") : p.desligado ? t("já desligado no AD") : null;
  return [pessoa(p), [quantos(p.equipamentos), nota ? el("small", {}, nota) : ""], acao];
}

function linhaPedido(p) {
  const feito = p.recebidos ? plural(p.itens, "{r} de {n} devolvido", "{r} de {n} devolvidos", { r: p.recebidos }) : quantos(p.itens);
  return [pessoa({ nome: p.nome, departamento: p.departamento }),
    p.saida_em ? [fmtDate(p.saida_em), el("small", {}, t("às {hora}", { hora: hora(p.saida_em) }))] : t("Sem data"), feito, seloDoPedido(p),
    el("a", { class: "btn text", href: `${ROTA}/${p.id}`, "aria-label": t("Ver a solicitação de {nome}", { nome: p.nome }) }, t("Ver"))];
}

// ---------------------------------------------------------------------------
// Pedir a devolução
// ---------------------------------------------------------------------------
function origem(i) {
  const data = fmtDate(i.desde);
  if (i.origem === "emprestimo") return i.desde ? t("Empréstimo de {data}", { data }) : t("Empréstimo");
  if (!i.desde) return "—";
  return i.origem === "termo" ? t("Termo assinado em {data}", { data }) : t("Entregue em {data}", { data });
}

/** Data, horário, quem entrega e o recado: os mesmos campos para pedir e para mudar. */
function camposDaSaida(atual = {}) {
  const doisDigitos = (n) => String(n).padStart(2, "0");
  const dia = (d) => `${d.getFullYear()}-${doisDigitos(d.getMonth() + 1)}-${doisDigitos(d.getDate())}`;
  const hoje = new Date(), limite = new Date(), saida = atual.saida_em ? new Date(atual.saida_em) : null;
  limite.setFullYear(limite.getFullYear() + 1);
  // Pedido atrasado: a data dele continua valendo no campo, para mudar só o recado.
  const minimo = saida && saida < hoje ? saida : hoje;
  const data = el("input", { id: "dv-data", type: "date", required: true, min: dia(minimo), max: dia(limite), value: saida ? dia(saida) : "" });
  const horario = el("input", { id: "dv-hora", type: "time", required: true, value: saida ? `${doisDigitos(saida.getHours())}:${doisDigitos(saida.getMinutes())}` : "17:00" });
  const recado = el("input", { id: "dv-recado", maxlength: 500, autocomplete: "off", placeholder: t("Ex.: vai entregar na portaria"), value: atual.recado || "" });
  let quem = atual.quem_entrega || "pessoa";
  const corpo = el("div", {},
    el("div", { class: "dv-par" },
      el("div", { class: "field" }, el("label", { for: "dv-data" }, t("Data") + " *"), data),
      el("div", { class: "field" }, el("label", { for: "dv-hora" }, t("Horário") + " *"), horario)),
    el("div", { class: "field" }, el("span", { class: "fn-rotulo" }, t("Quem entrega os equipamentos?")),
      opcoes(t("Quem entrega os equipamentos?"), QUEM_ENTREGA, quem, (v) => { quem = v; })),
    el("div", { class: "field" }, el("label", { for: "dv-recado" }, t("Recado para a TI (opcional)")), recado),
    el("p", { class: "muted dv-nota" }, t("Não escreva o motivo da saída. A TI só precisa saber quando recolher.")));
  return { corpo, ler: () => (data.reportValidity() && horario.reportValidity()
    ? { saida_em: new Date(`${data.value}T${horario.value}`).toISOString(), quem_entrega: quem, recado: recado.value.trim() } : null) };
}

async function mostrarPessoa(root, id) {
  carregando(root);
  let p;
  try { p = await api.get(`/rh/pessoas/${id}`); } catch (e) { if (root.isConnected) naoAbriu(root, ROTA, TITULO, e); return; }
  if (!root.isConnected) return;
  if (p.pedido) { location.replace(`${ROTA}/${p.pedido}`); return; }

  const extras = [], chips = el("div", { class: "dv-extras" });
  const extra = el("input", { type: "text", maxlength: 120, autocomplete: "off", placeholder: t("Ex.: headset, carregador, pendrive"),
    "aria-label": t("Outro item com a pessoa"), onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); adicionar(); } } });
  function adicionar() {
    const nome = extra.value.trim();
    if (!nome) { extra.focus(); return; }
    if (extras.length >= 20) { toast(t("Dá para informar até 20 itens.")); return; }
    if (!extras.some((x) => x.toLowerCase() === nome.toLowerCase())) extras.push(nome);
    extra.value = "";
    pintarExtras();
    extra.focus();
  }
  function pintarExtras() {
    chips.replaceChildren(...extras.map((nome, n) => el("span", { class: "dv-extra" }, nome, el("button", { type: "button", class: "iconbtn",
      "aria-label": t("Tirar {item}", { item: nome }), html: icon("close", 14), onclick: () => { extras.splice(n, 1); pintarExtras(); } }))));
  }

  const saida = camposDaSaida();
  const enviar = el("button", { type: "button", class: "btn filled dv-largo", html: icon("enviar", 18), onclick: async () => {
    if (extra.value.trim()) adicionar(); // digitou e não clicou em Adicionar
    const dados = saida.ler();
    if (!dados) return;
    enviar.disabled = true;
    try {
      const novo = await api.request("POST", "/rh/pedidos", { body: { funcionario_id: id, ...dados, extras }, enfileirar: false });
      recemEnviada = novo.id;
      busca = "";
      avisarMudanca();
      location.replace(`${ROTA}/${novo.id}`);
    } catch (e) { enviar.disabled = false; mostrarErro(e, t("solicitar a devolução")); }
  } }, t("Solicitar devolução"));

  const n = p.lista.length;
  root.replaceChildren(
    topo(t("Solicitar devolução"), trilha(ROTA, TITULO, p.nome), el("a", { class: "btn outline", href: ROTA }, t("Procurar outra pessoa"))),
    el("div", { class: "dv-duo" },
      el("section", { class: "card dv-cartao" }, el("div", { class: "dv-cab" }, pessoa(p, true),
        p.desligado ? el("span", { class: "ac-et fn-neutro" }, t("Já desligado no AD")) : null),
      el("h2", {}, n ? plural(n, "{n} equipamento no nome desta pessoa", "{n} equipamentos no nome desta pessoa") : t("Nenhum equipamento no nome desta pessoa")),
      el("p", { class: "muted dv-nota" }, n ? t("Dos termos de entrega e dos empréstimos registrados no Nexus.") : t("Você ainda pode pedir: a TI confere se ficou alguma coisa com a pessoa.")),
      n ? tabela([t("Equipamento"), t("Patrimônio"), t("Origem")], p.lista.map((i) => [equipamento(i), el("b", {}, i.patrimonio || "—"), origem(i)])) : null,
      pode() ? el("div", { class: "dv-mais" }, el("b", {}, t("Tem mais alguma coisa com a pessoa?")),
        el("small", {}, t("Se souber de um item que não está na lista, escreva aqui. A TI confere.")),
        el("div", { class: "ac-rede" }, extra, el("button", { type: "button", class: "btn outline", onclick: adicionar }, t("Adicionar"))), chips) : null),
      pode() ? el("section", { class: "card dv-cartao" }, el("h2", {}, t("Quando vai sair?")), saida.corpo, enviar) : null));
}

// ---------------------------------------------------------------------------
// Acompanhar
// ---------------------------------------------------------------------------
async function mostrarPedido(root, id) {
  carregando(root);
  let p;
  try { p = await api.get(`/rh/pedidos/${id}`); } catch (e) { if (root.isConnected) naoAbriu(root, ROTA, TITULO, e); return; }
  if (!root.isConnected) return;
  const enviada = recemEnviada === id;
  recemEnviada = null;
  desenhar();

  function desenhar(faixa = enviada) {
    const aberto = !["concluido", "cancelado"].includes(p.situacao), acoes = [];
    if (aberto && pode()) {
      if (!p.recebidos) acoes.push(el("button", { type: "button", class: "btn text", onclick: cancelar }, t("Cancelar pedido")));
      acoes.push(el("button", { type: "button", class: "btn outline", onclick: mudar }, t("Mudar data ou horário")));
    }
    if (p.situacao === "concluido") acoes.push(botaoComprovante("/rh/pedidos", id));
    root.replaceChildren(topo(t("Solicitação nº {n}", { n: id }), trilha(ROTA, TITULO, p.nome), ...acoes),
      faixa ? el("div", { class: "fn-faixa", role: "status" }, ic("check"), el("span", {}, el("b", {}, t("Solicitação enviada.")), " ", t("A equipe de TI já foi avisada."))) : "",
      detalhe(p));
  }

  async function cancelar() {
    if (!await confirmSheet(t("Cancelar pedido"), t("A TI deixa de recolher os equipamentos de {nome} nesta data. Dá para pedir de novo depois.", { nome: p.nome }),
      { confirmLabel: t("Cancelar pedido"), cancelLabel: t("Voltar") })) return;
    try {
      p = await api.request("POST", `/rh/pedidos/${id}/cancelar`, { enfileirar: false });
      avisarMudanca();
      toast(t("Pedido cancelado"));
      desenhar(false);
    } catch (e) { mostrarErro(e, t("cancelar o pedido")); }
  }

  function mudar() {
    const saida = camposDaSaida(p);
    dialog({ title: t("Mudar data ou horário"), fixa: true, body: saida.corpo, actions: [{ label: t("Cancelar"), variant: "text" },
      { label: t("Salvar"), variant: "filled", onClick: async (fechar) => {
        const dados = saida.ler();
        if (!dados) return;
        try {
          p = await api.request("PUT", `/rh/pedidos/${id}`, { body: dados, enfileirar: false });
          fechar();
          avisarMudanca();
          toast(p.saida_em ? t("Saída: {quando}", { quando: dataHora(p.saida_em) }) : t("Salvo"));
          desenhar(false);
        } catch (e) { mostrarErro(e, t("mudar a saída")); }
      } }] });
  }
}
