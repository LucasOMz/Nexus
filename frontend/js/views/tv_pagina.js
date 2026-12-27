/**
 * Pôr na TV a página de outro sistema: o endereço, o nome e a conferência se
 * ela aceita abrir dentro do Nexus.
 *
 * @module views/tv_pagina
 */
import { t, tServidor } from "../idioma.js";
import { janela, secao } from "../pecas_janela.js";
import { state } from "../state.js";
import { enderecoCurto } from "../tv.js";
import { el, icon, mostrarErro, toast } from "../ui.js";
import { conferirPagina, enderecosLiberados, liberarEndereco, tirarEndereco } from "./telas.js";

const ehAdmin = () => state.user?.papel === "admin";
const ehZabbix = (url) => /\/zabbix\.php\?|zabbix/i.test(url);

const doYouTube = (url) => /^https?:\/\/((www|m|music)\.)?(youtube\.com|youtu\.be)(\/|$)/i.test(url);

/** O link comum de um vídeo do YouTube vira o de incorporar, que é o que abre dentro de outro site. */
export function linkQueAbre(url) {
  if (!doYouTube(url)) return url;
  const u = new URL(url), partes = u.pathname.split("/").filter(Boolean), lista = u.searchParams.get("list");
  const video = u.hostname.endsWith("youtu.be") ? partes[0] : u.pathname === "/watch" ? u.searchParams.get("v") : ["live", "shorts"].includes(partes[0]) ? partes[1] : null;
  // Sem som, senão o navegador não começa sozinho. Terminou, começa de novo.
  const jeito = "autoplay=1&mute=1&loop=1";
  if (lista) return `https://www.youtube.com/embed/videoseries?list=${encodeURIComponent(lista)}&${jeito}`;
  return video ? `https://www.youtube.com/embed/${encodeURIComponent(video)}?${jeito}&playlist=${encodeURIComponent(video)}` : url;
}

/** O painel do Zabbix tem um modo sem menus, ligado no próprio endereço. */
function semMenu(url, sim) {
  const u = new URL(url);
  if (sim) u.searchParams.set("kiosk", "1"); else u.searchParams.delete("kiosk");
  return u.href;
}
const temModoSemMenu = (url) => /\/zabbix\.php\?(.*&)?action=dashboard\.view/i.test(url);
const estaSemMenu = (url) => /[?&]kiosk=1\b/.test(url);

/** `[jeito, frase, o que fazer]` do que a conferência achou. */
function explicar(r, url) {
  const zabbix = ehZabbix(url);
  return {
    abre: ["ok", t("Pronto: a página abre dentro do Nexus.")],
    proprio: ["erro", t("Este é o endereço do próprio Nexus."), t("Para mostrar uma tela do Nexus, use “Nova tela”.")],
    nao_liberado: ["aviso", t("{endereco} ainda não foi liberado.", { endereco: r.endereco }), ehAdmin() ? t("Libere só sites em que você confia, da empresa ou de fora. Vale para todas as TVs.") : t("Peça a um administrador para liberar aqui nesta janela.")],
    sem_https: ["erro", t("O Nexus abre com https e esta página com http. O navegador não deixa misturar."), t("Coloque https também no outro sistema, por exemplo no Nginx Proxy Manager.")],
    recusa: ["erro", t("Este site não deixa ser aberto dentro do Nexus."),
      doYouTube(url) ? t("Do YouTube, cole o link de um vídeo, de uma transmissão ou de uma playlist. A página inicial e os canais não abrem.") : zabbix ? t("No Zabbix: Administração > Geral > Outros, na parte Segurança. Em “X-Frame-Options”, coloque: {valor}", { valor: `'self' ${location.host}` }) : t("Se o sistema for da empresa, libere {endereco} nas configurações dele (opção de iframe). Se for um site de fora, só abre se ele oferecer um link de “incorporar” (embed).", { endereco: location.origin })],
    outro_endereco: ["aviso", t("A página leva para {endereco}, que ainda não foi liberado.", { endereco: r.destino }), ehAdmin() ? "" : t("Peça a um administrador para liberar aqui nesta janela.")],
    certificado: ["aviso", t("O certificado do outro sistema não foi reconhecido."), t("Se ele abrir sem aviso de segurança no navegador da TV, vai funcionar.")],
    erro: ["erro", t("O outro sistema respondeu com erro {codigo}.", { codigo: r.codigo }), t("Confira se o endereço está completo.")],
    sem_resposta: ["aviso", t("O servidor do Nexus não conseguiu abrir este endereço para conferir."), t("Confira se está certo. Se ele abrir no navegador da TV, pode funcionar mesmo assim.")],
  }[r.situacao];
}

/** O aviso da conferência. `aoLiberar`: chamado depois que um administrador libera. */
export function avisoDaPagina(r, url, aoLiberar) {
  const [jeito, frase, fazer] = explicar(r, url), falta = r.situacao === "nao_liberado" ? r.endereco : r.situacao === "outro_endereco" ? r.destino : null;
  const liberar = async (e) => {
    e.target.disabled = true;
    try { await liberarEndereco(falta); aoLiberar(); } catch (erro) { e.target.disabled = false; mostrarErro(erro, t("liberar o endereço")); }
  };
  const abre = ["abre", "certificado", "sem_resposta"].includes(r.situacao);
  return el("div", { class: `tp-aviso ${jeito}`, role: "status" }, el("span", { html: icon(jeito === "ok" ? "check" : "alerta", 20) }),
    el("div", {}, el("b", {}, frase), fazer ? el("p", {}, fazer) : null,
      abre && !r.login ? el("p", {}, t("O login feito nela pode não ficar guardado, porque os dois endereços são muito diferentes. O ideal é algo como nexus.empresa.com e zabbix.empresa.com.")) : null,
      falta && ehAdmin() ? el("button", { type: "button", class: "btn filled", onclick: liberar }, t("Liberar este endereço")) : null));
}

/** `pagina`: a que já existe, para mudar. `aoSalvar({ nome, url })`. */
export function janelaDaPagina(pagina, aoSalvar) {
  const url = el("input", { type: "text", inputmode: "url", maxlength: 1000, value: pagina?.url || "", placeholder: "https://zabbix.empresa.com/zabbix.php?action=dashboard.view", "aria-label": t("Endereço da página"), autocomplete: "off", spellcheck: "false" });
  const nome = el("input", { type: "text", maxlength: 40, value: pagina?.nome || "", placeholder: t("Exemplo: Monitoramento"), "aria-label": t("Nome na TV") });
  const retorno = el("div", { class: "tp-retorno" }), extra = el("div"), lista = el("div");
  let conferida = "", pedido = 0;

  /** O endereço digitado, completo. `null` com o aviso na janela, se não servir. */
  function lido() {
    let texto = url.value.trim();
    if (texto && !/^[a-z]+:\/\//i.test(texto)) texto = `https://${texto}`;
    try { const u = new URL(texto); if (!/^https?:$/.test(u.protocol) || u.username || u.password) throw 0; return (url.value = linkQueAbre(u.href)); }
    catch { if (texto) retorno.replaceChildren(el("p", { class: "lr-retorno erro", role: "alert" }, t("Escreva o endereço completo, sem usuário nem senha."))); return null; }
  }
  async function conferir(deNovo = false) {
    const endereco = lido();
    if (!endereco || (endereco === conferida && !deNovo)) return;
    conferida = endereco;
    const meu = ++pedido;
    extras();
    retorno.replaceChildren(el("p", { class: "muted", role: "status" }, t("Conferindo…")));
    let aviso;
    try { aviso = avisoDaPagina(await conferirPagina(endereco), endereco, () => { void conferir(true); void liberados(); }); }
    catch (e) { aviso = el("p", { class: "lr-retorno erro", role: "alert" }, tServidor(e.message)); }
    if (meu === pedido) retorno.replaceChildren(aviso);
  }
  function extras() {
    extra.replaceChildren(...(temModoSemMenu(url.value) ? [el("label", { class: "tp-chave" }, el("input", { type: "checkbox", checked: estaSemMenu(url.value), onchange: (e) => { url.value = semMenu(url.value, e.target.checked); void conferir(); } }), t("Abrir sem os menus do Zabbix"))] : []));
  }
  async function liberados() {
    if (!ehAdmin()) return;
    let enderecos;
    try { enderecos = await enderecosLiberados(); } catch { return; }
    lista.replaceChildren(enderecos.length ? secao(t("Endereços liberados"), el("ul", { class: "tp-lista" }, ...enderecos.map(e => el("li", {}, el("span", {}, e),
      el("button", { type: "button", class: "pz-controle", title: t("Tirar"), "aria-label": `${t("Tirar")}: ${e}`, html: icon("trash", 16), onclick: async () => {
        try { await tirarEndereco(e); void liberados(); void conferir(true); } catch (erro) { mostrarErro(erro, t("tirar o endereço")); }
      } }))))) : "");
  }
  const salvar = () => {
    const endereco = lido();
    if (!endereco) { url.focus(); if (!url.value.trim()) retorno.replaceChildren(el("p", { class: "lr-retorno erro", role: "alert" }, t("Cole o endereço da página."))); return; }
    aoSalvar({ nome: nome.value.trim() || enderecoCurto(endereco).slice(0, 40), url: endereco });
    j.close();
    if (!pagina) toast(t("Página colocada na TV"));
  };
  url.addEventListener("change", () => conferir());
  for (const campo of [url, nome]) campo.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); salvar(); } });
  const j = janela(pagina ? t("Mudar a página") : t("Página de outro sistema"), el("div", { class: "pz-config" },
    el("p", { class: "muted" }, t("Para mostrar o Zabbix, o Grafana ou outro sistema junto com as suas telas.")),
    secao(t("Endereço da página"), el("div", { class: "tp-endereco" }, url, el("button", { type: "button", class: "btn outline", onclick: () => conferir(true) }, t("Testar"))), extra), retorno,
    secao(t("Nome na TV"), nome), lista), "pz-media", [
    { label: t("Cancelar"), variant: "text" }, { label: pagina ? t("Salvar") : t("Pôr na TV"), variant: "filled", onClick: () => { salvar(); return false; } }]);
  url.focus();
  if (pagina) void conferir();
  void liberados();
}
