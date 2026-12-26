/**
 * O que se preenche em cada bloco livre da tela inicial: texto, itens da lista,
 * botões, data e os "Vários números".
 *
 * @module views/config_livres
 */
import { ENDERECO, nomeDoNumero } from "../blocos_livres.js";
import { ctx } from "../context.js";
import { t } from "../idioma.js";
import { secao } from "../pecas_janela.js";
import { state } from "../state.js";
import { el, icon, toast } from "../ui.js";

const MAXIMO = { itens: 60, botoes: 12, numeros: 6 };
const mais = (rotulo, ao) => el("button", { type: "button", class: "btn text pz-sozinho", "data-chave": "mais", onclick: ao, html: icon("add", 17) + " " + rotulo });
const tirar = (rotulo, ao) => el("button", { type: "button", class: "pz-controle", title: rotulo, "aria-label": rotulo, onclick: ao, html: icon("close", 16) });

/**
 * `mudar(opcoes)`: guarda e redesenha a janela. `escrever(opcoes)`: guarda sem
 * redesenhar, para não atrapalhar quem digita. `montarNumero(i)`: abre o montador.
 */
export function secoesLivres(b, { mudar, escrever, montarNumero }) {
  const o = b.opcoes;
  return {
    recado: () => [secao(t("O que escrever"), el("textarea", { rows: 6, maxlength: 2000, "data-chave": "texto", "aria-label": t("O que escrever"), oninput: (e) => escrever({ texto: e.target.value.trim() || null }) }, o.texto || ""))],
    titulo: () => [secao(t("Texto menor, ao lado"), el("input", { type: "text", maxlength: 200, "data-chave": "texto", "aria-label": t("Texto menor, ao lado"), value: o.texto || "", placeholder: t("Opcional"), oninput: (e) => escrever({ texto: e.target.value.trim() || null }) }))],
    contagem_regressiva: () => [secao(t("Que dia é"), el("input", { type: "date", "data-chave": "ate", "aria-label": t("Que dia é"), value: o.ate || "", onchange: (e) => mudar({ ate: e.target.value || null }) }))],
    minha_lista: () => [secao(t("Um item por linha"), el("textarea", { rows: 7, "data-chave": "itens", "aria-label": t("Um item por linha"), oninput: (e) => {
      const antes = new Map((o.itens || []).map(i => [i.texto, i.feito]));
      escrever({ itens: e.target.value.split("\n").map(x => x.trim().slice(0, 200)).filter(Boolean).slice(0, MAXIMO.itens).map(texto => ({ texto, feito: antes.get(texto) || false })) });
    } }, (o.itens || []).map(i => i.texto).join("\n")), el("p", { class: "muted" }, t("Depois de concluir, dá para marcar e escrever direto na tela.")))],
    botoes: () => [secao(t("Seus botões"), ...(o.botoes || []).map((x, i) => linhaDoBotao(x, i)),
      (o.botoes || []).length < MAXIMO.botoes ? mais(t("Adicionar botão"), () => mudar({ botoes: [...(o.botoes || []), { nome: "", tela: Object.keys(ctx.modulos).find(c => state.podeModulo(c)) }] })) : null)],
    numeros: () => [secao(t("Quais números"), ...(o.numeros || []).map((n, i) => el("div", { class: "pz-linha-livre" }, el("b", {}, nomeDoNumero(n)),
      el("button", { type: "button", class: "pz-controle", title: t("Mudar"), "aria-label": `${t("Mudar")}: ${nomeDoNumero(n)}`, onclick: () => montarNumero(i), html: icon("edit", 16) }),
      tirar(`${t("Tirar")}: ${nomeDoNumero(n)}`, () => mudar({ numeros: o.numeros.filter((_, j) => j !== i) })))),
    (o.numeros || []).length < MAXIMO.numeros ? mais(t("Adicionar número"), () => montarNumero((o.numeros || []).length)) : null)],
  }[b.tipo]?.() || [];

  function linhaDoBotao(x, i) {
    const trocar = (novo) => o.botoes.map((y, j) => (j === i ? novo : y));
    const modulos = Object.entries(ctx.modulos).filter(([c]) => state.podeModulo(c));
    return el("div", { class: "pz-linha-livre" },
      el("select", { "data-chave": `bt${i}`, "aria-label": t("O que o botão abre"), onchange: (e) => mudar({ botoes: trocar({ nome: x.nome, ...(e.target.value ? { tela: e.target.value } : {}) }) }) },
        ...modulos.map(([c, m]) => el("option", { value: c, selected: c === x.tela }, m.rotulo)), el("option", { value: "", selected: !x.tela }, t("Um site…"))),
      tirar(t("Tirar botão"), () => mudar({ botoes: o.botoes.filter((_, j) => j !== i) })),
      x.tela ? null : el("input", { type: "text", inputmode: "url", maxlength: 500, "data-chave": `bu${i}`, "aria-label": t("Endereço do site"), placeholder: "https://", value: x.url || "", onchange: (e) => {
        const escrito = e.target.value.trim(), url = !escrito || /^[a-z][a-z\d+.-]*:/i.test(escrito) && !/^[^/]+:\d/.test(escrito) ? escrito : `https://${escrito}`;
        if (url && !ENDERECO.test(url)) { toast(t("Escreva um endereço que comece com http:// ou https://")); return; }
        // Sem redesenhar: quem já está escrevendo o nome não perde o que digitou.
        if (url) x.url = url; else delete x.url;
        e.target.value = url;
        escrever({});
      } }),
      el("input", { type: "text", maxlength: 40, "data-chave": `bn${i}`, "aria-label": t("Nome do botão"), placeholder: x.tela ? ctx.modulos[x.tela]?.rotulo || "" : t("Nome do botão"), value: x.nome, oninput: (e) => { x.nome = e.target.value.trim(); escrever({}); } }));
  }
}
