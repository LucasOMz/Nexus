/**
 * As telas (abas) da tela inicial de cada conta: quais existem, qual está
 * aberta, criar, renomear, mudar a ordem e excluir. Os blocos de cada uma são
 * com `views/tela_personalizada.js`.
 *
 * @module views/telas
 */
import { api } from "../api.js";
import { TIPOS } from "../blocos_inicio.js";
import { t } from "../idioma.js";
import { escolhas, janela, secao } from "../pecas_janela.js";
import { state } from "../state.js";
import { confirmSheet, el, icon, mostrarErro, toast } from "../ui.js";

export const ROTA = "/inicio/tela";
const MAXIMO = 8;

let guardada = null; // { usuario, telas, disponiveis }
const abertas = new Map(); // usuário -> a tela que ele estava vendo

export const usuario = () => state.user?.id;
const doServidor = (r) => { guardada = { usuario: usuario(), ...r }; return guardada; };

/** As telas desta conta. Vêm uma vez por sessão; `deNovo` pega o que mudou em outro aparelho. */
export async function telasGuardadas(deNovo = false) {
  return deNovo || guardada?.usuario !== usuario() ? doServidor(await api.get(ROTA)) : guardada;
}

export const telaAtual = () => guardada.telas.find(x => x.id === abertas.get(usuario())) || guardada.telas[0];
export const escolherTela = (id) => abertas.set(usuario(), id);
export const disponivel = (tipo) => guardada.disponiveis.includes(tipo);
export const podeUsar = (b) => disponivel(b.tipo);
export const nomeDaTela = (tela) => tela.nome || t("Minha tela");

export async function gravarTelas(telas) {
  // Só a padrão, sem nome: é o mesmo que nunca ter personalizado.
  const intacta = telas.length === 1 && !telas[0].blocos && !telas[0].nome;
  return doServidor(await (intacta ? api.request("DELETE", ROTA, { enfileirar: false }) : api.request("PUT", ROTA, { body: { telas }, enfileirar: false })));
}

/** Grava os blocos de uma tela. Se ela foi excluída em outro aparelho, volta a existir. */
export function gravarBlocos(id, blocos) {
  const outras = guardada.telas;
  return gravarTelas(outras.some(x => x.id === id) ? outras.map(x => (x.id === id ? { ...x, blocos } : x)) : [...outras, { id, blocos }]);
}

// ---------------------------------------------------------------------------
// Modelos
// ---------------------------------------------------------------------------
let sequencia = 0;
const novoId = (letra) => `${letra}${Date.now().toString(36)}${(sequencia++).toString(36)}`;
export function novo(tipo, largura, altura, opcoes = {}) {
  const def = TIPOS[tipo];
  return { id: novoId("b"), tipo, largura: largura || def.tamanho[0], altura: altura || def.tamanho[1], opcoes: { ...(["emprestimos", "manutencoes", "transferencias"].includes(tipo) ? { agir: true } : {}), ...opcoes },
    ...(def.aparencia ? { aparencia: { ...def.aparencia } } : {}) };
}

export const inventarios = () => state.inventariosPermitidos();
export const MODELOS = {
  padrao: [t("Padrão"), t("Inventários, pendências e gestão"), () => [
    ...inventarios().map(inventario => novo("inventario", Math.floor(12 / inventarios().length), 3, { inventario })), novo("atencao", 7, 7), novo("gestao", 5, 5)]],
  dia: [t("Dia a dia"), t("Pendências, empréstimos e manutenções"), () => [
    novo("atencao", 8, 5), novo("desligamentos", 4, 2), novo("manutencoes", 4, 3, { formato: "lista" }), novo("emprestimos", 6, 4), novo("consumiveis", 6, 4)]],
  gestao: [t("Gestão"), t("Valores, custos e gráficos"), () => [
    novo("valor", 3, 2), novo("linhas", 3, 2), novo("garantias", 3, 2), novo("taxa_uso", 3, 2), novo("equipamentos", 4, 3), novo("paginas", 8, 3),
    novo("equipamentos", 6, 4, { separar: "departamento", formato: "barras" }), novo("emprestimos", 6, 4)]],
  impressao: [t("Impressoras"), t("Toner, situação e páginas"), () => [
    novo("impressoras", 3, 3, { formato: "numero" }), novo("paginas", 3, 3, { formato: "numero" }), novo("impressoras", 6, 3, { formato: "alertas" }),
    novo("impressoras", 12, 6), novo("paginas", 12, 3)]],
};
export const modelosDaConta = () => Object.keys(MODELOS).filter(c => c !== "impressao" || disponivel("impressoras"));
export const doModelo = (chave) => MODELOS[chave][2]().filter(podeUsar);
const copiaDe = (blocos) => JSON.parse(JSON.stringify(blocos)).map(b => ({ ...b, id: novoId("b") }));

// ---------------------------------------------------------------------------
// As abas
// ---------------------------------------------------------------------------
/** As abas das telas. Quem nunca personalizou não vê nada a mais. */
export function abasDasTelas({ aoTrocar, aoCriar }) {
  if (guardada.telas.length === 1 && !guardada.telas[0].blocos) return null;
  const atual = telaAtual();
  return el("nav", { class: "pz-telas", "aria-label": t("Suas telas") },
    ...guardada.telas.map(x => el("button", { type: "button", "aria-pressed": String(x === atual), onclick: () => { if (x !== telaAtual()) { escolherTela(x.id); aoTrocar(); } } }, nomeDaTela(x))),
    guardada.telas.length < MAXIMO ? el("button", { type: "button", class: "pz-nova-tela", onclick: () => novaTela(aoCriar), html: icon("add", 16) + " " + t("Nova tela") }) : null);
}

const campoNome = (valor, exemplo) => el("input", { type: "text", maxlength: 40, value: valor, placeholder: exemplo, "aria-label": t("Nome da tela") });

export function novaTela(aoCriar) {
  if (guardada.telas.length >= MAXIMO) { toast(t("O limite é de {n} telas.", { n: MAXIMO })); return; }
  const atual = telaAtual(), sugestao = t("Tela {n}", { n: guardada.telas.length + 1 });
  const nome = campoNome("", sugestao);
  let base = "vazia";
  const comeco = el("div");
  const desenhar = () => comeco.replaceChildren(escolhas(t("Começar com"), [["vazia", t("Vazia")], ["copia", t("Cópia de “{nome}”", { nome: nomeDaTela(atual) })], ...modelosDaConta().map(c => [c, MODELOS[c][0]])], base, v => { base = v; desenhar(); }));
  desenhar();
  const criar = async () => {
    const blocos = base === "vazia" ? [] : base === "copia" ? copiaDe(atual.blocos || doModelo("padrao")) : doModelo(base);
    const tela = { id: novoId("t"), nome: nome.value.trim() || sugestao, blocos };
    try { await gravarTelas([...guardada.telas, tela]); } catch (e) { mostrarErro(e, t("criar a tela")); return; }
    j.close();
    escolherTela(tela.id);
    aoCriar();
  };
  const j = janela(t("Nova tela"), el("div", { class: "pz-config" }, secao(t("Nome da tela"), nome), comeco), "pz-media", [
    { label: t("Cancelar"), variant: "text" }, { label: t("Criar tela"), variant: "filled", onClick: criar }]);
  nome.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); void criar(); } });
  nome.focus();
}

/** Nome, ordem, voltar ao padrão e excluir. `aoSair`: a tela mudou por inteiro e a edição acabou. */
export function estaTela(id, { aoSair }) {
  const tela = guardada.telas.find(x => x.id === id) || telaAtual();
  let ordem = [...guardada.telas];
  const nome = campoNome(tela.nome || "", t("Minha tela"));
  const lugar = el("div");
  const desenhar = () => {
    const i = ordem.indexOf(tela);
    const mover = (passo) => { ordem.splice(i + passo, 0, ...ordem.splice(i, 1)); desenhar(); };
    const seta = (passo, rotulo, icone) => el("button", { type: "button", class: "pz-controle", title: rotulo, "aria-label": rotulo, disabled: !ordem[i + passo], onclick: () => mover(passo), html: icon(icone, 18) });
    lugar.replaceChildren(ordem.length < 2 ? "" : secao(t("Lugar entre as abas"), el("div", { class: "pz-opcoes" }, seta(-1, t("Mais à esquerda"), "chevL"),
      ...ordem.map(x => el("span", { class: "pz-lugar" + (x === tela ? " esta" : "") }, x === tela ? nome.value.trim() || t("Minha tela") : nomeDaTela(x))), seta(1, t("Mais à direita"), "chevR"))));
  };
  desenhar();
  nome.addEventListener("input", desenhar);
  const gravar = async (telas, oQue) => { try { await gravarTelas(telas); j.close(); return true; } catch (e) { mostrarErro(e, oQue); return false; } };
  const padrao = async () => {
    if (!await confirmSheet(t("Voltar ao padrão?"), t("Esta tela volta a ser a original do sistema. A arrumação atual será apagada."), { confirmLabel: t("Voltar ao padrão") })) return;
    if (await gravar(guardada.telas.map(x => (x.id === id ? { ...x, blocos: undefined } : x)), t("voltar ao padrão"))) aoSair();
  };
  const excluir = async () => {
    if (!await confirmSheet(t("Excluir “{nome}”?", { nome: nomeDaTela(tela) }), t("Os blocos desta tela serão apagados. As outras telas continuam como estão."), { confirmLabel: t("Excluir tela") })) return;
    if (await gravar(guardada.telas.filter(x => x.id !== id), t("excluir a tela"))) aoSair();
  };
  const j = janela(t("Esta tela"), el("div", { class: "pz-config" }, secao(t("Nome da tela"), nome), lugar,
    el("div", { class: "pz-opcoes" }, el("button", { type: "button", class: "btn text", onclick: padrao, html: icon("refresh", 17) + " " + t("Voltar ao padrão") }),
      guardada.telas.length > 1 ? el("button", { type: "button", class: "btn text pz-perigo", onclick: excluir, html: icon("trash", 17) + " " + t("Excluir tela") }) : null)), "pz-media", [
    { label: t("Cancelar"), variant: "text" },
    { label: t("Pronto"), variant: "filled", onClick: () => { const { nome: _, ...resto } = tela; const nova = nome.value.trim() ? { ...resto, nome: nome.value.trim() } : resto; void gravar(ordem.map(x => (x === tela ? nova : x)), t("guardar a tela")); } }]);
}
