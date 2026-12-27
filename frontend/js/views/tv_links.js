/**
 * Links de convidado do modo TV: criar, copiar e cancelar os seus, e a lista de
 * todos para o administrador.
 *
 * @module views/tv_links
 */
import { api } from "../api.js";
import { t, tServidor } from "../idioma.js";
import { chaves, escolhas, janela, secao } from "../pecas_janela.js";
import { haQuanto } from "../pecas_inicio.js";
import { confirmSheet, el, fmtDate, icon, mostrarErro, toast } from "../ui.js";

const ROTA = "/tv/links", TODOS = "/tv/admin/links";
const PRAZOS = [[1, t("1 dia")], [7, t("7 dias")], [30, t("30 dias")], [90, t("90 dias")], [365, t("1 ano")], [null, t("Sem prazo")]];
const pedir = (metodo, rota, body) => api.request(metodo, rota, { body, enfileirar: false });
const enderecoDe = (codigo) => `${location.origin}/tv.html#${codigo}`;

async function copiar(texto) {
  try { await navigator.clipboard.writeText(texto); toast(t("Link copiado")); }
  catch {
    // Sem HTTPS o navegador não deixa copiar sozinho.
    const campo = el("input", { type: "text", readonly: true, value: texto, "aria-label": t("Link") });
    janela(t("Copie o link"), el("div", { class: "pz-config" }, campo, el("p", { class: "muted" }, t("Use Ctrl+C para copiar."))), "pz-media", [{ label: t("Fechar"), variant: "text" }]);
    campo.select();
  }
}

/** "Vale até 26/01/2027 · aberto há 2 min" */
function resumo(x) {
  return [x.vencido ? t("Vencido") : x.expira_em ? t("Vale até {data}", { data: fmtDate(x.expira_em) }) : t("Sem prazo"),
    x.visto_em ? t("aberto {quando}", { quando: haQuanto(x.visto_em) }) : t("ainda não foi aberto")].join(" · ");
}
const mostra = (x) => [x.pessoas ? t("nomes de pessoas") : "", x.valores ? t("valores em dinheiro") : ""].filter(Boolean).join(t(" e "));

function linha(x, detalhe, ...acoes) {
  return el("li", { class: x.vencido ? "vencido" : "" }, el("div", {}, el("b", {}, x.nome), el("small", {}, resumo(x)), detalhe ? el("small", {}, detalhe) : null), el("div", { class: "tl-acoes" }, ...acoes));
}
const acao = (icone, rotulo, nome, ao) => el("button", { type: "button", class: "iconbtn", title: rotulo, "aria-label": `${rotulo}: ${nome}`, onclick: ao, html: icon(icone, 18) });

/** A janela "Compartilhar". `telas`: `[id, nome]` das que passam na TV. */
export async function compartilhar(telas) {
  const corpo = el("div", { class: "pz-config tl" });
  janela(t("Compartilhar"), corpo, "pz-media");
  let dados;
  const tentar = async (metodo, rota, body, oQue) => { try { dados = await pedir(metodo, rota, body); return true; } catch (e) { mostrarErro(e, oQue); return false; } };
  if (!await tentar("GET", ROTA, undefined, t("ver os links"))) return;

  function lista() {
    const nomes = new Map(telas);
    const quais = (x) => (x.telas ? x.telas.map(id => nomes.get(id)).filter(Boolean).join(", ") || t("Nenhuma tela") : t("Todas as telas"));
    corpo.replaceChildren(
      el("p", { class: "tl-explica" }, t("Quem abre o link vê suas telas sem precisar de login. Só olha: não mexe em nada e não entra no resto do Nexus.")),
      dados.links.length ? el("ul", { class: "tl-lista" }, ...dados.links.map(x => linha(x, [quais(x), mostra(x) && t("mostra {o_que}", { o_que: mostra(x) })].filter(Boolean).join(" · "),
        x.vencido || !x.codigo ? null : el("button", { type: "button", class: "btn outline", "aria-label": t("Copiar o link {nome}", { nome: x.nome }), onclick: () => copiar(enderecoDe(x.codigo)) }, t("Copiar")),
        x.vencido ? null : acao("refresh", t("Trocar o link"), x.nome, () => trocar(x)), acao("trash", t("Cancelar o link"), x.nome, () => cancelar(x))))) : "",
      dados.permitido ? el("div", {}, el("button", { type: "button", class: "btn filled", disabled: dados.links.length >= dados.maximo, onclick: formulario, html: icon("add", 18) + " " + t("Criar link") }))
        : el("p", { class: "tl-aviso" }, t("O administrador desligou os links de convidado.")),
      el("p", { class: "muted" }, t("Para usar a sua própria conta em outra TV, abra {endereco} nela e entre.", { endereco: `${location.origin}/#/tv` })));
  }
  async function trocar(x) {
    if (await confirmSheet(t("Trocar o link “{nome}”?", { nome: x.nome }), t("O link atual para de funcionar na hora. Você copia o novo e manda de novo."), { confirmLabel: t("Trocar"), cancelLabel: t("Voltar") })
      && await tentar("POST", `${ROTA}/${x.id}/trocar`, undefined, t("trocar o link"))) { lista(); await copiar(enderecoDe(dados.links.find(y => y.id === x.id).codigo)); }
  }
  async function cancelar(x) {
    if (await confirmSheet(t("Cancelar o link “{nome}”?", { nome: x.nome }), t("Quem estiver com ele aberto para de ver em até 1 minuto."), { confirmLabel: t("Cancelar o link"), cancelLabel: t("Voltar") })
      && await tentar("DELETE", `${ROTA}/${x.id}`, undefined, t("cancelar o link"))) lista();
  }

  function formulario() {
    const novo = { nome: "", telas: telas.map(([id]) => id), dias: 30, mostrar: [] };
    const nome = el("input", { type: "text", maxlength: 60, autocomplete: "off", placeholder: t("Ex.: TV da recepção"), "aria-label": t("Nome do link"), oninput: () => { novo.nome = nome.value; retorno.textContent = ""; } });
    const retorno = el("p", { class: "lr-retorno", role: "alert" });
    const falta = (texto) => { retorno.textContent = texto; retorno.classList.add("erro"); };
    const criar = async (evento) => {
      if (!novo.nome.trim()) { falta(t("Dê um nome ao link.")); nome.focus(); return; }
      if (!novo.telas.length) { falta(t("Escolha pelo menos uma tela.")); return; }
      evento.target.disabled = true;
      try {
        dados = await pedir("POST", ROTA, { nome: novo.nome.trim(), dias: novo.dias, telas: novo.telas.length === telas.length ? null : novo.telas,
          pessoas: novo.mostrar.includes("pessoas"), valores: novo.mostrar.includes("valores") });
      } catch (e) { evento.target.disabled = false; falta(tServidor(e.message)); return; }
      lista();
      await copiar(enderecoDe(dados.links.at(-1).codigo));
    };
    const opcoes = el("div", { class: "pz-config" });
    const desenhar = () => {
      const foco = opcoes.contains(document.activeElement) && document.activeElement.dataset.chave;
      opcoes.replaceChildren(
        telas.length > 1 ? chaves(t("Quais telas"), telas, novo.telas, (v) => { novo.telas = v; desenhar(); }) : "",
        escolhas(t("Vale por"), PRAZOS, novo.dias, (v) => { novo.dias = v; desenhar(); }),
        chaves(t("Mostrar também"), [["pessoas", t("Nomes de pessoas")], ["valores", t("Valores em dinheiro")]], novo.mostrar, (v) => { novo.mostrar = v; desenhar(); }));
      if (foco) opcoes.querySelector(`[data-chave="${CSS.escape(foco)}"]`)?.focus();
    };
    desenhar();
    corpo.replaceChildren(secao(t("Nome do link"), nome), opcoes,
      el("p", { class: "tl-aviso" }, t("Qualquer pessoa com o link vê estas telas. Mande só para quem precisa.")), retorno,
      el("div", { class: "tl-acoes" }, el("button", { type: "button", class: "btn text", onclick: lista }, t("Voltar")), el("button", { type: "button", class: "btn filled", onclick: criar }, t("Criar e copiar"))));
    nome.focus();
  }
  lista();
}

/** O cartão do administrador, em Sessão e inatividade. */
export async function linksDeTodos(root) {
  const cartao = el("section", { class: "card tl" });
  root.replaceChildren(cartao);
  const mudar = async (metodo, rota, body, oQue) => { try { desenhar(await pedir(metodo, rota, body)); } catch (e) { mostrarErro(e, oQue); await buscar(); } };
  const buscar = async () => { try { desenhar(await pedir("GET", TODOS)); } catch (e) { cartao.replaceChildren(el("h2", {}, t("Links de convidado da TV")), el("p", { role: "alert" }, tServidor(e.message))); } };
  function desenhar(d) {
    cartao.replaceChildren(el("h2", {}, t("Links de convidado da TV")),
      el("p", { class: "muted" }, t("Abrem as telas do modo TV sem login, só para olhar. Cada link mostra o que a pessoa que o criou pode ver.")),
      el("label", { class: "tl-chave" }, el("input", { type: "checkbox", checked: d.permitido, onchange: (e) => mudar("PUT", TODOS, { permitir: e.target.checked }, t("mudar a permissão")) }), t("Permitir links de convidado")),
      d.permitido ? "" : el("p", { class: "tl-aviso" }, t("Desligado: nenhum link abre, nem os que já existem.")),
      d.links.length ? el("ul", { class: "tl-lista" }, ...d.links.map(x => linha(x, [t("de {nome}", { nome: x.dono }), x.planta || t("Todas as plantas"), x.visto_ip].filter(Boolean).join(" · "),
        acao("trash", t("Cancelar o link"), x.nome, async () => {
          if (await confirmSheet(t("Cancelar o link “{nome}”?", { nome: x.nome }), t("Quem estiver com ele aberto para de ver em até 1 minuto."), { confirmLabel: t("Cancelar o link"), cancelLabel: t("Voltar") }))
            await mudar("DELETE", `${TODOS}/${x.id}`, undefined, t("cancelar o link"));
        })))) : el("p", { class: "muted" }, t("Nenhum link criado.")));
  }
  await buscar();
}
