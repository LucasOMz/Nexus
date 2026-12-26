/**
 * Dono do equipamento: a janela de atribuir e as peças do histórico.
 *
 * A pessoa vem da lista de funcionários copiada do AD. Quem não está nela
 * continua podendo ser escolhido entre as contas do Nexus ou pelo login de rede.
 * @module donos
 */
import { api } from "./api.js";
import { abrirTermoEntrega } from "./termos_entrega_ativo.js";
import { el, icon, dialog, toast, fmtDate, mostrarErro } from "./ui.js";
import { plural, t, tServidor } from "./idioma.js";

export const iniciais = (nome) => (nome || "?").trim().split(/\s+/).slice(0, 2).map((p) => p[0]).join("").toUpperCase();

/** Janela de atribuir, usada pela lista de ativos, pela ficha e pelo leitor. */
export function atribuir(ativo, aoConcluir = () => {}) {
  const base = `/ativos/${ativo.id}`;
  let escolha = null, pedido = 0, espera, salvando = false, todas = false, temAD = false;

  const busca = el("input", { id: "atribuir-busca", type: "search", autocomplete: "off", spellcheck: "false",
    placeholder: t("Nome, login ou matrícula") });
  const lista = el("div", { class: "dn-lista", role: "group", "aria-label": t("Pessoas") });
  const resumo = el("p", { class: "muted dn-nota", role: "status" });
  const plantas = el("button", { type: "button", class: "fa-link" });
  const dono = el("div", {});
  const textoDono = el("span", {});
  let donoAtual = null;
  const aviso = el("p", { class: "muted", role: "status" });
  const cancelar = el("button", { type: "button", class: "btn text" }, t("Cancelar"));
  const confirmar = el("button", { type: "button", class: "btn filled", disabled: true }, t("Atribuir e gerar Termo"));

  // Quem entrou na empresa hoje ainda não está na lista: o AD responde na hora.
  const login = el("input", { id: "atribuir-login-ad", type: "text", required: true, maxlength: 120,
    placeholder: t("Ex.: joao.silva"), autocomplete: "off", spellcheck: "false" });
  const buscarAD = el("button", { type: "submit", class: "btn tonal" }, t("Buscar no AD"));
  const retorno = el("p", { class: "muted", role: "status" });
  const ad = el("details", { class: "dn-ad", hidden: true },
    el("summary", {}, t("Não achou? Buscar direto no AD")),
    el("form", { class: "field" }, el("label", { for: login.id }, t("Login de rede")),
      el("div", { class: "ac-rede" }, login, buscarAD), retorno));

  const modal = dialog({
    title: t("Atribuir {patrimonio}", { patrimonio: ativo.patrimonio || ativo.numero_serie }),
    body: el("div", {},
      el("div", { class: "field" }, el("label", { for: busca.id }, t("Quem vai ficar com ele?")), busca),
      lista, dono, resumo, ad, aviso),
    actions: [{ elemento: cancelar }, { elemento: confirmar }],
  });
  modal.dlg.setAttribute("role", "dialog");
  modal.dlg.setAttribute("aria-modal", "true");
  modal.dlg.setAttribute("aria-label", t("Atribuir equipamento"));

  const chave = (p) => (p.funcionario_id ? `f${p.funcionario_id}` : `u${p.usuario_id}`);
  function atualizar() {
    confirmar.disabled = salvando || !escolha;
    for (const campo of [cancelar, busca, login, buscarAD, plantas]) campo.disabled = salvando;
    if (donoAtual) {
      textoDono.textContent = escolha?.atual ? t("Ele já está com esta pessoa. Confirmar só gera um termo novo.")
        : t("Hoje está com {nome}, desde {data}. Ao trocar, o período dessa pessoa é encerrado e o termo dela continua guardado.",
          { nome: donoAtual.nome || t("pessoa não informada"), data: fmtDate(donoAtual.desde) });
    }
    for (const b of lista.querySelectorAll("button")) {
      const on = b.dataset.chave === escolha?.chave;
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", String(on));
      b.disabled = salvando;
    }
  }
  function escolher(nova) { escolha = nova; aviso.textContent = ""; atualizar(); }

  function linha(p) {
    const detalhe = p.funcionario_id
      ? [p.login, p.matricula ? t("Matrícula {n}", { n: p.matricula }) : null, p.departamento, todas ? p.planta : null]
      : [p.email, t("Só no Nexus")];
    const lado = p.atual ? t("está com ele") : p.equipamentos == null ? ""
      : p.equipamentos ? plural(p.equipamentos, "{n} equipamento", "{n} equipamentos") : t("nenhum");
    return el("button", { type: "button", class: "dn-pessoa", "data-chave": chave(p), onclick: () => escolher({
      chave: chave(p), atual: p.atual, termo: p.funcionario_id ? true : p.conta_ad,
      corpo: p.funcionario_id ? { funcionario_id: p.funcionario_id } : { usuario_id: p.usuario_id } }) },
    el("span", { class: "dn-a", "aria-hidden": "true" }, iniciais(p.nome)),
    el("span", { class: "dn-t" }, el("b", {}, p.nome), el("small", {}, detalhe.filter(Boolean).join(" · "))),
    el("span", { class: "dn-lado" }, lado));
  }

  async function procurar() {
    const meu = ++pedido;
    let r;
    try {
      r = await api.get(`${base}/pessoas`, { busca: busca.value.trim() || undefined, todas: todas || undefined });
    } catch (e) { if (meu === pedido) resumo.textContent = tServidor(e.message); return; }
    if (meu !== pedido || !lista.isConnected) return;
    if (escolha && !r.itens.some((p) => chave(p) === escolha.chave)) escolha = null;
    lista.replaceChildren(...r.itens.map(linha));
    lista.hidden = !r.itens.length;
    const frases = [];
    if (!r.itens.length) frases.push(t("Ninguém encontrado."));
    else if (r.mais) frases.push(t("Há mais gente. Digite para filtrar."));
    if (r.lista && r.planta) frases.push(todas ? t("Procurando em todas as plantas.") : t("Funcionários ativos da planta {planta}.", { planta: r.planta }));
    plantas.textContent = todas ? t("Só a planta {planta}", { planta: r.planta }) : t("Procurar em todas as plantas");
    resumo.replaceChildren(frases.join(" "), " ", r.lista && r.todas && r.planta ? plantas : "");
    dono.replaceChildren(r.dono ? el("div", { class: "fn-faixa aviso" }, el("span", { class: "fn-ic", html: icon("alerta", 18) }),
      textoDono) : "");
    donoAtual = r.dono;
    ad.hidden = !temAD || (r.lista && r.itens.length > 0 && !ad.open);
    atualizar();
  }

  busca.addEventListener("input", () => { clearTimeout(espera); espera = setTimeout(procurar, 250); });
  plantas.onclick = () => { todas = !todas; procurar(); };
  cancelar.onclick = modal.close;
  login.oninput = () => { retorno.textContent = ""; if (escolha?.chave === "ad") escolher(null); };
  ad.querySelector("form").onsubmit = async (evento) => {
    evento.preventDefault();
    const rede = login.value.trim();
    if (buscarAD.disabled || !rede) return;
    buscarAD.disabled = true;
    retorno.textContent = t("Buscando no Active Directory…");
    try {
      const pessoa = await api.request("POST", `${base}/atribuicao-ad`, { body: { login_ad: rede }, enfileirar: false });
      if (login.value.trim() !== rede) return;
      retorno.replaceChildren(el("strong", {}, pessoa.nome), ` · ${pessoa.login} · ${pessoa.email}`);
      escolher({ chave: "ad", termo: true, corpo: { login_ad: rede } });
    } catch (erro) { retorno.textContent = tServidor(erro.message); }
    finally { buscarAD.disabled = salvando; }
  };

  confirmar.onclick = async () => {
    if (confirmar.disabled) return;
    const { corpo, termo } = escolha;
    salvando = true;
    atualizar();
    aviso.textContent = t("Registrando a atribuição e gerando o termo…");
    try {
      await api.request("POST", `${base}/atribuir`, { body: corpo, enfileirar: false });
      modal.close();
      toast(t("Ativo atribuído. Termo gerado."));
      aoConcluir();
      if (termo) abrirTermoEntrega(ativo.id, true);
    } catch (erro) { aviso.textContent = tServidor(erro.message); }
    finally { salvando = false; atualizar(); }
  };
  modal.overlay.addEventListener("click", (evento) => {
    if (salvando && evento.target === modal.overlay) evento.stopImmediatePropagation();
  }, { capture: true });

  api.get(`${base}/atribuicao-ad`).then((r) => { temAD = r.disponivel; }).catch(() => {}).finally(procurar);
  setTimeout(() => busca.focus(), 50);
}

// ---------------------------------------------------------------------------
// Histórico
// ---------------------------------------------------------------------------
/** "1 ano e 10 meses", "3 meses", "12 dias". */
export function duracao(de, ate) {
  const a = new Date(de), b = new Date(ate);
  let meses = (b.getFullYear() - a.getFullYear()) * 12 + b.getMonth() - a.getMonth();
  if (b.getDate() < a.getDate()) meses -= 1;
  if (meses < 1) {
    const dias = Math.round((b - a) / 86400000);
    return dias < 1 ? t("menos de um dia") : plural(dias, "{n} dia", "{n} dias");
  }
  const anos = Math.floor(meses / 12), resto = meses % 12;
  const textoAnos = plural(anos, "{n} ano", "{n} anos"), textoMeses = plural(resto, "{n} mês", "{n} meses");
  if (!anos) return textoMeses;
  return resto ? t("{anos} e {meses}", { anos: textoAnos, meses: textoMeses }) : textoAnos;
}

/** Até quando ficou: hoje, a data com a duração, ou nada quando ninguém registrou a volta. */
export function fimDoPeriodo(p) {
  if (p.atual) return [el("b", {}, t("hoje"))];
  if (!p.ate) return [el("span", { class: "muted" }, t("sem registro"))];
  return [fmtDate(p.ate), el("small", {}, duracao(p.de, p.ate))];
}

export function seloDoTermo(p) {
  if (p.emprestimo) return el("span", { class: "ac-et fn-neutro" }, t("Empréstimo"));
  if (!p.termo) return el("span", { class: "ac-et fn-neutro" }, t("Sem termo"));
  return el("span", { class: `bd ${p.termo.assinado ? "b-verde" : "b-amarelo"}` }, p.termo.assinado ? t("Assinado") : t("Não assinado"));
}

/** Botão do termo: abre o PDF; o da entrega atual ainda sem assinatura abre o envio. */
export function botaoDoTermo(p, ativoId, caminhoPdf, nomeArquivo) {
  if (p.atual && p.termo && !p.termo.assinado && !p.emprestimo) {
    return el("button", { type: "button", class: "fa-link", onclick: () => abrirTermoEntrega(ativoId) }, t("Abrir termo"));
  }
  if (!p.termo?.tem_pdf) return null;
  return el("button", { type: "button", class: "fa-link", onclick: async (e) => {
    const botao = e.currentTarget;
    botao.disabled = true;
    try {
      const url = await api.blob(caminhoPdf);
      const link = el("a", { href: url, download: nomeArquivo });
      document.body.append(link); link.click(); link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1500);
    } catch (erro) { mostrarErro(erro, t("baixar o arquivo")); }
    botao.disabled = false;
  } }, t("Baixar PDF"));
}

/** "Quem já ficou com ele": o quadro da aba Histórico da ficha. */
export function quadroDeDonos(ativo, donos) {
  const codigo = ativo.patrimonio || ativo.numero_serie;
  const pessoas = new Set(donos.map((d) => `${d.nome}|${d.matricula || ""}`)).size;
  return el("section", { class: "card fa-lista" },
    el("div", { class: "fa-linha" }, el("h2", {}, t("Quem já ficou com ele")), el("span", { class: "muted" }, plural(pessoas, "{n} pessoa", "{n} pessoas"))),
    el("div", { class: "table-wrap" }, el("table", { class: "data dn-tabela" },
      el("thead", {}, el("tr", {}, ...[t("Pessoa"), t("De"), t("Até"), t("Termo"), ""].map((r) => el("th", { scope: "col" }, r)))),
      el("tbody", {}, ...donos.map((d) => el("tr", {},
        el("td", {}, el("div", { class: "dn-quem" }, el("span", { class: "dn-a", "aria-hidden": "true" }, iniciais(d.nome)),
          el("div", {}, el("b", {}, d.nome || t("Pessoa não informada")),
            el("small", {}, [d.matricula ? t("Matrícula {n}", { n: d.matricula }) : null,
              d.entregue_por ? t("entregue por {nome}", { nome: d.entregue_por }) : null].filter(Boolean).join(" · "))))),
        el("td", {}, fmtDate(d.de)),
        el("td", {}, ...fimDoPeriodo(d)),
        el("td", {}, seloDoTermo(d)),
        el("td", {}, botaoDoTermo(d, ativo.id, d.termo?.assinado ? `/ativos/${ativo.id}/termo-entrega/${d.termo.entrega_id}/pdf`
          : `/ativos/${ativo.id}/termos/${d.termo?.id}/pdf`, `termo-${codigo}.pdf`))))))));
}
