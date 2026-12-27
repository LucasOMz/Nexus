/**
 * Smartphones e tablets: o cadastro, a ficha e a vinda de Computadores.
 *
 * A lista é a mesma de Ativos. O que muda é o que se guarda do aparelho: IMEI,
 * cor, armazenamento e o que foi entregue junto. Senha, PIN, mensagens e
 * localização nunca são guardados.
 * @module views/smartphones
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { atribuir, iniciais } from "../donos.js";
import { topo, trilha } from "../devolucao.js";
import { dialog, el, emptyState, fmtDate, fmtMoney, icon, mostrarErro, skeleton, statusBadge, STATUS_LABEL, toast } from "../ui.js";
import { loadLookups, optionsOf } from "../lookups.js";
import { camposDaConta, cartaoDaConta } from "./conta_aparelho.js";
import { camposExtras, diaMesAno, lerCamposExtras, nomeEquipamento } from "./ativos.js";
import { cartaoDaLinha, escolhaDeLinha } from "./linhas.js";
import { plural, t, tServidor } from "../idioma.js";

const ACESSORIOS = ["Carregador", "Cabo USB-C", "Capa", "Película", "Fone"];
const NOME_ACESSORIO = { Carregador: t("Carregador"), "Cabo USB-C": t("Cabo USB-C"), Capa: t("Capa"), "Película": t("Película"), Fone: t("Fone") };
const ARMAZENAMENTOS = [16, 32, 64, 128, 256, 512, 1024];
export const TIPO_APARELHO = { smartphone: t("Smartphone"), tablet: t("Tablet") };

/** "35 000000 000000 6", como aparece no aparelho e na caixa. */
export const fmtImei = (v) => (/^\d{15}$/.test(v || "") ? `${v.slice(0, 2)} ${v.slice(2, 8)} ${v.slice(8, 14)} ${v.slice(14)}` : v || "");
export const fmtGb = (n) => (n ? (n >= 1024 && n % 1024 === 0 ? `${n / 1024} TB` : `${n} GB`) : null);
/** "128 GB · Azul" ou "Tablet · 64 GB". */
export const resumoDoAparelho = (s) => (s ? [s.tipo === "tablet" ? TIPO_APARELHO.tablet : null, fmtGb(s.armazenamento_gb), s.cor].filter(Boolean).join(" · ") : "");

/** O último dígito do IMEI confere os outros catorze. */
export function imeiCerto(texto) {
  const v = texto.replace(/[\s.\-/]/g, "");
  if (!/^\d{15}$/.test(v)) return false;
  let soma = 0;
  for (let i = 0; i < 15; i++) {
    const n = Number(v[i]) * (i % 2 ? 2 : 1);
    soma += n > 9 ? n - 9 : n;
  }
  return soma % 10 === 0;
}

// ---------------------------------------------------------------------------
// Cadastro
// ---------------------------------------------------------------------------
let numeroDoCampo = 0;
function campo(rotulo, entrada, ajuda = null) {
  entrada.id ||= `sm-campo-${++numeroDoCampo}`;
  return el("div", { class: "field" }, el("label", { for: entrada.id }, rotulo), entrada, ajuda);
}
const texto = (name, valor, extra = {}) => el("input", { name, value: valor ?? "", autocomplete: "off", ...extra });
const escolha = (name, opcoes, valor) => el("select", { name }, ...opcoes.map(([v, r]) =>
  el("option", { value: v, selected: String(v) === String(valor ?? "") || null }, r)));
const cartao = (titulo, ...filhos) => el("section", { class: "card dv-cartao" }, titulo ? el("h2", {}, titulo) : null, ...filhos);

function campoImei(name, rotulo, valor) {
  const entrada = texto(name, fmtImei(valor), { inputmode: "numeric", maxlength: 30, spellcheck: "false" });
  const erro = el("span", { class: "sm-erro", role: "alert" });
  const linha = campo(rotulo, el("div", { class: "sm-imei" }, entrada, el("span", { class: "sm-imei-ok", html: icon("check", 17), "aria-hidden": "true" })), erro);
  linha.querySelector("label").htmlFor = entrada.id = `sm-campo-${++numeroDoCampo}`;
  /** Enquanto se digita só confirma o certo; o erro aparece ao sair do campo. */
  const conferir = (final) => {
    const v = entrada.value.trim();
    const certo = imeiCerto(v);
    linha.classList.toggle("sm-ok", certo);
    const errado = Boolean(v) && !certo && final;
    linha.classList.toggle("sm-errado", errado);
    entrada.setAttribute("aria-invalid", String(errado));
    erro.textContent = errado ? t("Número digitado errado. Confira o IMEI.") : "";
    if (certo && final) entrada.value = fmtImei(v.replace(/\D/g, ""));
    return !v || certo;
  };
  entrada.addEventListener("input", () => conferir(false));
  entrada.addEventListener("blur", () => conferir(true));
  if (valor) conferir(true);
  return { linha, entrada, conferir, ler: () => entrada.value.trim() || null };
}

function campoAcessorios(marcados) {
  const nomes = [...new Set([...ACESSORIOS, ...marcados])];
  const ligados = new Set(marcados);
  const caixa = el("div", { class: "sm-tags", role: "group", "aria-label": t("Acessórios que vieram") });
  const novo = el("input", { class: "sm-outro", maxlength: 60, placeholder: t("Qual acessório?"), "aria-label": t("Outro acessório"), hidden: true });
  function guardarNovo() {
    const nome = novo.value.trim();
    if (nome && ligados.size < 20) {
      const existente = nomes.find((n) => n.toLowerCase() === nome.toLowerCase());
      if (!existente) nomes.push(nome);
      ligados.add(existente || nome);
    }
    novo.value = "";
    novo.hidden = true;
    desenhar();
  }
  novo.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); guardarNovo(); }
  });
  novo.addEventListener("blur", () => { if (!novo.hidden) guardarNovo(); });
  function desenhar() {
    caixa.replaceChildren(...nomes.map((nome) => el("button", {
      type: "button", class: `sm-tag${ligados.has(nome) ? " on" : ""}`, "aria-pressed": String(ligados.has(nome)),
      onclick: (e) => {
        if (!ligados.delete(nome)) ligados.add(nome);
        const indice = [...caixa.children].indexOf(e.currentTarget);
        desenhar();
        caixa.children[indice]?.focus();
      },
    }, ligados.has(nome) ? el("span", { html: icon("check", 15) }) : null, NOME_ACESSORIO[nome] || nome)),
    novo, el("button", { type: "button", class: "sm-tag", onclick: () => { novo.hidden = false; novo.focus(); } }, t("+ Outro")));
  }
  desenhar();
  return { caixa, ler: () => { if (novo.value.trim()) guardarNovo(); return nomes.filter((n) => ligados.has(n)); } };
}

/** O formulário e a função que salva. Serve à página e à janela aberta pela leitura. */
async function montarFormulario(ativo, opcoes = {}) {
  const [lookups, extras, fotos, linha] = await Promise.all([
    loadLookups(), api.get("/campos-extras", { dominio: "smartphone", todos: true }).catch(() => []),
    api.get("/admin/fotos", { dominio: "smartphone" }).catch(() => []), escolhaDeLinha(ativo?.smartphone?.linha).catch(() => null)]);
  const a = { ...(opcoes.preencher || {}), ...(ativo || {}) };
  const s = a.smartphone || {};
  const novo = !ativo;

  const imei1 = campoImei("imei1", t("IMEI 1"), s.imei1);
  const imei2 = campoImei("imei2", t("IMEI 2"), s.imei2);
  const tipo = escolha("tipo", Object.entries(TIPO_APARELHO), s.tipo || "smartphone");
  // Tablet sem chip não tem IMEI; o aparelho que já existe pode recebê-lo depois.
  const exigeImei = () => novo && tipo.value === "smartphone";
  const rotularImei = () => { imei1.linha.querySelector("label").textContent = exigeImei() ? t("IMEI 1 *") : t("IMEI 1"); };
  tipo.addEventListener("change", rotularImei);
  rotularImei();
  const conta = camposDaConta(s, campo);
  const acessorios = campoAcessorios(s.acessorios || []);
  const tamanhos = [...new Set([...ARMAZENAMENTOS, ...(s.armazenamento_gb ? [s.armazenamento_gb] : [])])].sort((x, y) => x - y);
  const lista = (nome, itens, valor) => {
    const sel = el("select", { name: nome, html: optionsOf(itens) });
    sel.value = valor ?? "";
    return sel;
  };

  const form = el("form", { class: "sm-form", novalidate: true },
    opcoes.qrPayload ? el("div", { class: "fn-faixa" }, el("span", { class: "fn-ic", html: icon("qr", 18) }),
      el("span", {}, el("b", {}, t("Etiqueta em branco: {codigo}", { codigo: opcoes.codigo })), " ",
        t("Ao salvar, esta etiqueta fica vinculada ao equipamento. Depois disso a leitura abre o ativo normalmente."))) : null,
    el("div", { class: "sm-duo" },
      el("div", { class: "sm-col" },
        cartao(t("Aparelho"),
          el("div", { class: "sm-campos" },
            campo(t("Marca *"), texto("marca", a.marca, { maxlength: 120 })), campo(t("Modelo *"), texto("modelo", a.modelo, { maxlength: 150 })),
            campo(t("Tipo"), tipo), imei1.linha, imei2.linha,
            campo(t("Nº de série *"), texto("numero_serie", a.numero_serie, { maxlength: 120 })),
            campo(t("Patrimônio"), texto("patrimonio", a.patrimonio, { maxlength: 60 })),
            campo(t("Armazenamento"), escolha("armazenamento_gb", [["", "—"], ...tamanhos.map((n) => [n, fmtGb(n)])], s.armazenamento_gb)),
            campo(t("Cor"), texto("cor", s.cor, { maxlength: 40 }))),
          el("p", { class: "muted sm-dica" }, t("Para ver o IMEI, digite *#06# no aparelho."))),
        cartao(t("Conta do aparelho"), conta.corpo),
        cartao(t("Acessórios que vieram"), acessorios.caixa),
        cartao(t("Compra e garantia"),
          el("div", { class: "sm-campos" },
            campo(t("Data da compra"), texto("data_aquisicao", a.data_aquisicao, { type: "date" })),
            campo(t("Garantia até"), texto("data_garantia", a.data_garantia, { type: "date" })),
            campo(t("Valor (R$)"), texto("valor", a.valor, { type: "number", step: "0.01", min: "0" })),
            campo(t("Aquisição"), escolha("forma_aquisicao", [["", t("— Não informado —")], ["comprado", t("Comprado")], ["locado", t("Locado")]], a.forma_aquisicao)),
            campo(t("Nota fiscal"), texto("nota_fiscal", a.nota_fiscal, { maxlength: 60 }))))),
      el("div", { class: "sm-col" },
        linha ? cartao(t("Linha (opcional)"), linha.corpo) : null,
        cartao(t("Onde fica"),
          campo(t("Departamento"), lista("departamento_id", lookups.departamentos, a.departamento_id)),
          campo(t("Localização"), lista("localizacao_id", lookups.localizacoes, a.localizacao_id)),
          // Emprestar tem fluxo próprio, com chamado e devolução: só aparece se já estiver emprestado.
          campo(t("Situação"), escolha("status", ["estoque", "reservado", "em_uso", "manutencao", "descartado", ...(a.status === "emprestado" ? ["emprestado"] : [])]
            .map((v) => [v, STATUS_LABEL[v]]), a.status || "estoque"))),
        cartao(t("Mais informações"),
          campo(t("Categoria"), lista("categoria_id", lookups.categorias, a.categoria_id)),
          campo(t("Sistema"), texto("so", s.so, { maxlength: 120, placeholder: t("Ex.: Android 16") })),
          campo(t("Foto do ativo (Banco de Fotos)"), escolha("foto_id", [["", t("Sem foto")], ...fotos.map((f) => [f.id, f.nome])], a.foto_id)),
          campo(t("Observações"), el("textarea", { name: "observacoes", rows: "3" }, a.observacoes || ""))),
        el("section", { class: "card dv-cartao sm-aviso" }, el("p", {}, el("b", {}, t("Não anote senha nem PIN nas observações.")), " ",
          t("A senha do e-mail tem campo próprio e fica criptografada."))))));
  const blocoExtras = camposExtras(form, extras, a.campos_extras, "smartphone");
  if (blocoExtras) form.querySelector(".sm-col").append(el("section", { class: "card dv-cartao sm-extras" }, blocoExtras));

  /** Salva e devolve o aparelho; `null` quando falta ou está errado algum campo. */
  async function salvar() {
    const d = Object.fromEntries(new FormData(form).entries());
    const falta = (nome, aviso) => { toast(aviso); form.querySelector(`[name="${nome}"]`).focus(); return null; };
    if (!d.marca.trim()) return falta("marca", t("Informe a marca"));
    if (!d.modelo.trim()) return falta("modelo", t("Informe o modelo"));
    if (!d.numero_serie.trim()) return falta("numero_serie", t("Informe o número de série — é ele que identifica o ativo"));
    if (exigeImei() && !imei1.ler()) return falta("imei1", t("Informe o IMEI 1. Para ver, digite *#06# no aparelho."));
    const certos = [imei1, imei2].filter((i) => !i.conferir(true));
    if (certos.length) { certos[0].entrada.focus(); toast(t("Número digitado errado. Confira o IMEI.")); return null; }
    if (!conta.certo()) return null;
    const numero = (v) => (v ? Number(v) : null);
    const corpo = {
      dominio: "smartphone", tipo_item: "ativo", numero_serie: d.numero_serie.trim(), patrimonio: d.patrimonio.trim() || null,
      marca: d.marca.trim(), modelo: d.modelo.trim(), status: d.status,
      categoria_id: numero(d.categoria_id), departamento_id: numero(d.departamento_id), localizacao_id: numero(d.localizacao_id), foto_id: numero(d.foto_id),
      data_aquisicao: d.data_aquisicao || null, data_garantia: d.data_garantia || null, valor: d.valor === "" ? null : Number(d.valor),
      forma_aquisicao: d.forma_aquisicao || null, nota_fiscal: d.nota_fiscal.trim() || null, observacoes: d.observacoes.trim() || null,
      smartphone: { tipo: d.tipo, imei1: imei1.ler(), imei2: imei2.ler(), armazenamento_gb: numero(d.armazenamento_gb),
        cor: d.cor.trim() || null, so: d.so.trim() || null, acessorios: acessorios.ler(), ...conta.ler() },
    };
    if (opcoes.qrPayload) corpo.qr_payload = opcoes.qrPayload;
    if (extras.length) {
      corpo.campos_extras = lerCamposExtras(form, extras);
      if (corpo.campos_extras === null) return null;
    }
    try {
      // Com senha, o pedido não pode esperar guardado no navegador até a rede voltar.
      const enfileirar = !corpo.smartphone.senha_email;
      const salvo = await api.request(ativo ? "PUT" : "POST", ativo ? `/ativos/${ativo.id}` : "/ativos", { body: corpo, enfileirar });
      toast(ativo ? t("Aparelho atualizado") : t("Aparelho cadastrado"));
      // O aparelho já está salvo: se a linha falhar, ela é colocada na ficha.
      if (d.status !== "descartado") await linha?.salvar(salvo.id).catch((e) => mostrarErro(e, t("colocar a linha")));
      return salvo;
    } catch (e) { mostrarErro(e, ativo ? t("salvar as alterações do ativo") : t("cadastrar o ativo")); return null; }
  }
  return { form, salvar };
}

/** Da lista e da ficha abre a página; da leitura e da conferência, uma janela, para não perder o lugar. */
export async function abrirCadastro(ativo, opcoes = {}) {
  if (!opcoes.semAtualizar) {
    location.hash = ativo ? `#/ativos?editar=${ativo.id}` : "#/ativos?cadastro=1";
    return;
  }
  const { form, salvar } = await montarFormulario(ativo, opcoes);
  form.addEventListener("submit", (e) => e.preventDefault());
  dialog({ title: t("Novo smartphone"), body: form, wide: true, fixa: true, actions: [
    { label: t("Cancelar"), variant: "text" },
    { label: t("Salvar"), variant: "filled", onClick: async (close) => {
      const salvo = await salvar();
      if (salvo) { close(); opcoes.onSaved?.(salvo); }
    } }] });
}

export async function renderCadastro(root, id) {
  ctx.setTitle(id ? t("Editar smartphone") : t("Novo smartphone"));
  ctx.setFab(null);
  root.replaceChildren(skeleton(6));
  let ativo = null, form, salvar;
  try {
    if (id) ativo = await api.get(`/ativos/${id}`);
    ({ form, salvar } = await montarFormulario(ativo));
  } catch (e) {
    if (root.isConnected) root.replaceChildren(topo(t("Smartphones"), []), emptyState("celular", t("Não foi possível carregar"), tServidor(e.message)));
    return;
  }
  if (!root.isConnected) return;
  const voltar = id ? `#/ativos?id=${id}` : "#/ativos";
  const cancelar = () => el("a", { class: "btn text", href: voltar }, t("Cancelar"));
  const botoes = [0, 1].map(() => el("button", { type: "button", class: "btn filled", html: icon("check", 18) + " " + t("Salvar"), onclick: () => form.requestSubmit() }));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (botoes[0].disabled) return;
    botoes.forEach((b) => { b.disabled = true; });
    const salvo = await salvar();
    botoes.forEach((b) => { b.disabled = false; });
    if (salvo) location.hash = `#/ativos?id=${salvo.id}`;
  });
  // Enter dentro de um campo também salva.
  form.append(el("button", { type: "submit", hidden: true }));
  root.replaceChildren(
    topo(id ? t("Editar smartphone") : t("Novo smartphone"), trilha("#/ativos", t("Smartphones"), id ? ativo.patrimonio || ativo.numero_serie : t("Novo")), cancelar(), botoes[0]),
    form, el("div", { class: "sm-rodape" }, cancelar(), botoes[1]));
}

// ---------------------------------------------------------------------------
// Ficha
// ---------------------------------------------------------------------------
/** O que é só do aparelho: usado pela ficha (`ativo_ficha.js`). */
export function cartoesDoAparelho(ativo, ficha, recarregar) {
  const s = ativo.smartphone || {};
  const g = ficha.garantia;
  const dado = (rotulo, valor) => (valor ? el("div", {}, el("small", {}, rotulo), el("b", {}, valor)) : null);
  const semImei = !s.imei1 && s.tipo !== "tablet" && !ficha.restrito && state.podeEditar("ativos");
  return [
    cartao(null,
      el("div", { class: "dv-cab" }, el("h2", {}, t("Aparelho")), el("span", { html: statusBadge(ativo.status) })),
      el("div", { class: "sm-dados" },
        dado(t("Patrimônio"), ativo.patrimonio), dado(t("Nº de série"), ativo.numero_serie),
        dado(t("IMEI 1"), fmtImei(s.imei1)), dado(t("IMEI 2"), fmtImei(s.imei2)), dado(t("Tipo"), TIPO_APARELHO[s.tipo]),
        dado(t("Armazenamento"), fmtGb(s.armazenamento_gb)), dado(t("Cor"), s.cor), dado(t("Sistema"), s.so),
        dado(t("Categoria"), ficha.categoria), dado(t("Local"), ficha.local),
        dado(t("Garantia"), g ? t("até {data}", { data: diaMesAno(g.fim) }) : null),
        dado(t("Valor"), ativo.valor ? fmtMoney(ativo.valor) : null), dado(t("Fornecedor"), ficha.fornecedor), dado(t("Nota fiscal"), ativo.nota_fiscal),
        ...(ficha.campos_extras || []).map((c) => dado(c.nome, c.valor))),
      semImei ? el("div", { class: "fn-faixa aviso" }, el("span", { class: "fn-ic", html: icon("alerta", 18) }),
        el("span", {}, t("Falta o IMEI deste aparelho.")), el("a", { href: `#/ativos?editar=${ativo.id}` }, t("Preencher"))) : null),
    cartaoDaConta(ativo),
    cartaoDaLinha(ativo, recarregar),
    cartao(t("Entregue junto"), s.acessorios?.length
      ? el("div", { class: "sm-tags" }, ...s.acessorios.map((x) => el("span", { class: "sm-tag on" }, el("span", { html: icon("check", 15) }), NOME_ACESSORIO[x] || x)))
      : el("p", { class: "muted sm-dica" }, t("Nenhum acessório anotado."))),
  ];
}

export function cartaoComQuemEsta(ativo, ficha, termo, recarregar) {
  const r = ficha.responsavel;
  return cartao(t("Com quem está"), r
    ? el("div", { class: "dv-pessoa" }, el("span", { class: "dn-a", "aria-hidden": "true" }, iniciais(r.nome)),
      el("div", {}, el("b", {}, r.nome), el("small", {}, r.departamento || ""),
        r.desde ? el("small", {}, t("desde {data}", { data: fmtDate(r.desde) })) : null))
    : el("p", { class: "muted sm-dica" }, ativo.status === "estoque" ? t("Ninguém. Está em estoque.") : t("Ninguém.")),
  !r && state.podeEditar("ativos") && ativo.status !== "descartado"
    ? el("button", { type: "button", class: "btn outline sm-bloco", html: icon("user", 18) + " " + t("Atribuir a alguém"), onclick: () => atribuir(ativo, recarregar) }) : null,
  termo);
}

/** "Devolver": encerra o período da pessoa e o aparelho volta para o estoque. */
export function devolver(ativo, pessoa, aoConcluir) {
  dialog({ title: t("Devolver {aparelho}", { aparelho: nomeEquipamento(ativo) }),
    body: el("div", {},
      el("p", {}, pessoa ? t("O aparelho volta para o estoque e o período de {nome} é encerrado. O termo e o histórico continuam guardados.", { nome: pessoa })
        : t("O aparelho volta para o estoque. O histórico continua guardado.")),
      ativo.smartphone?.email_dono || ativo.smartphone?.tem_senha_email
        ? el("p", {}, t("O e-mail e a senha guardados aqui são apagados, para não passarem para a próxima pessoa.")) : null,
      el("p", { class: "muted" }, t("Antes de guardar, tire a conta Google ou iCloud e apague o aparelho."))),
    actions: [{ label: t("Cancelar"), variant: "text" }, { label: t("Devolver"), variant: "filled", onClick: async (close) => {
      try {
        if (ativo.status === "emprestado") await api.post(`/ativos/${ativo.id}/devolucao`, {});
        else await api.patch(`/ativos/${ativo.id}/status`, { status: "estoque" });
        close();
        toast(t("Aparelho devolvido"));
        aoConcluir();
      } catch (e) { mostrarErro(e, t("devolver o aparelho")); }
    } }] });
}

// ---------------------------------------------------------------------------
// Trazer de Computadores
// ---------------------------------------------------------------------------
/** O botão só existe enquanto houver celular ou tablet em Computadores. */
export async function botaoTrazer(aoConcluir) {
  if (!state.podeEditar("ativos") || !state.podeInventario("ti")) return null;
  const achados = await api.get("/smartphones/em-computadores").catch(() => []);
  if (!achados.length) return null;
  return el("button", { type: "button", class: "btn outline", "aria-haspopup": "dialog", onclick: () => trazer(achados, aoConcluir) }, t("Trazer de Computadores"));
}

function trazer(achados, aoConcluir) {
  const escolhidos = new Set(achados.map((a) => a.id));
  const confirmar = el("button", { type: "button", class: "btn filled" });
  const cancelar = el("button", { type: "button", class: "btn text" }, t("Cancelar"));
  const contar = () => {
    confirmar.disabled = !escolhidos.size;
    confirmar.textContent = plural(escolhidos.size, "Trazer {n} aparelho", "Trazer {n} aparelhos");
  };
  const linhas = achados.map((a) => el("label", { class: "sm-achado" },
    el("input", { type: "checkbox", checked: true, onchange: (e) => { if (e.target.checked) escolhidos.add(a.id); else escolhidos.delete(a.id); contar(); } }),
    el("span", {}, el("b", {}, [a.codigo, a.aparelho].filter(Boolean).join(" · ")),
      el("small", {}, a.com_quem ? t("Com {nome}", { nome: a.com_quem }) : TIPO_APARELHO[a.tipo])),
    a.tipo === "smartphone" ? el("span", { class: "ac-et mudou" }, t("Falta o IMEI")) : null));
  const modal = dialog({ title: t("Trazer de Computadores"), actions: [{ elemento: cancelar }, { elemento: confirmar }],
    body: el("div", {},
      el("p", { class: "muted" }, plural(achados.length, "O Nexus achou {n} celular ou tablet em Computadores.", "O Nexus achou {n} celulares e tablets em Computadores."),
        " ", t("Dono, termos e histórico vêm juntos.")),
      el("div", { class: "sm-achados" }, ...linhas),
      el("p", { class: "muted" }, t("O patrimônio não muda. O IMEI pode ser preenchido depois, na ficha."))) });
  cancelar.onclick = modal.close;
  confirmar.onclick = async () => {
    confirmar.disabled = true;
    try {
      const { quantidade } = await api.request("POST", "/smartphones/trazer", { body: { ids: [...escolhidos] }, enfileirar: false });
      modal.close();
      toast(plural(quantidade, "{n} aparelho veio de Computadores", "{n} aparelhos vieram de Computadores"));
      aoConcluir();
    } catch (e) { mostrarErro(e, t("trazer os aparelhos")); contar(); }
  };
  contar();
}
