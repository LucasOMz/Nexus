import { api } from "../api.js";
import { confirmSheet, dialog, el, fmtDate, mostrarErro, skeleton, toast } from "../ui.js";
import { t } from "../idioma.js";

const ROTA = "/admin/integracao/credenciais";
const ROTULOS = { consultar_ativos: t("Consultar plantas e ativos"), vincular_chamados: t("Vincular e atualizar chamados") };
const enviar = (metodo, rota, body) => api.request(metodo, rota, { body, enfileirar: false });

export async function renderApiIntegracao(root) {
  root.replaceChildren(skeleton(2));
  let itens;
  try { itens = await api.get(ROTA); }
  catch (e) { root.replaceChildren(el("p", { role: "alert" }, e.message)); return; }
  if (!root.isConnected) return;
  const base = location.origin + "/api/v1/integracao";
  root.replaceChildren(
    el("div", { class: "row between" }, el("h2", { class: "section-title" }, t("API de integração")),
      el("button", { type: "button", class: "btn filled", onclick: criar }, t("Gerar credencial"))),
    el("p", { class: "muted" }, t("Use um token para todas as plantas e selecione as permissões do sistema de chamados.")),
    itens.length ? el("div", {}, ...itens.map(linha)) : el("p", { class: "muted" }, t("Nenhuma credencial criada.")),
    el("details", { class: "card" }, el("summary", {}, t("Como integrar")),
      el("p", {}, t("Endereço da API") + " ", el("code", {}, base)),
      el("p", {}, t("Envie o cabeçalho") + " ", el("code", {}, "Authorization: Bearer SEU_TOKEN"), " " + t("em cada requisição.")),
      el("p", { class: "muted" }, t("Use HTTPS para enviar o token entre os sistemas.")),
      el("ul", {},
        el("li", {}, el("code", {}, "GET /plantas"), " " + t("lista as plantas para localizar seus códigos.")),
        el("li", {}, el("code", {}, "GET /ativos?patrimonio=TP98000011212"), " " + t("consulta ativos. Use planta_id para filtrar uma planta. Também aceita hostname, numero_serie, dominio, pagina e limite.")),
        el("li", {}, el("code", {}, "PUT /ativos/{id}/chamados"), " " + t("cria ou atualiza o vínculo na ficha do ativo."))),
      el("p", {}, t("Exemplo de corpo para vincular um chamado")),
      el("pre", {}, JSON.stringify({ referencia: "CH-124", titulo: "Notebook sem rede", situacao: "Aberto", url: "https://chamados.exemplo.com/CH-124" }, null, 2))),
  );

  function linha(c) {
    const revogada = Boolean(c.revogado_em);
    const expirada = Date.parse(c.expira_em) <= Date.now();
    return el("article", { class: "card row between" },
      el("div", {}, el("strong", {}, c.nome), el("div", { class: "muted" }, t("{prefixo}… · Todas as plantas · Validade {expira_em}", { prefixo: c.prefixo, expira_em: fmtDate(c.expira_em, true) })),
        el("small", {}, c.permissoes.map(p => ROTULOS[p] || p).join(" · "))),
      el("div", { class: "row" }, el("span", { class: "chip" }, revogada ? t("Revogada") : expirada ? t("Expirada") : t("Ativa")),
        !revogada && !expirada ? el("button", { type: "button", class: "btn outline", onclick: async () => {
          if (!await confirmSheet(t("Revogar credencial"), t("O token de {nome} perderá o acesso à API.", { nome: c.nome }))) return;
          try { await enviar("DELETE", ROTA + "/" + c.id); await renderApiIntegracao(root); }
          catch (e) { mostrarErro(e, t("revogar credencial")); }
        } }, t("Revogar")) : null));
  }

  function criar() {
    const nome = el("input", { required: true, maxlength: 100, placeholder: t("Sistema de chamados") });
    const dias = el("input", { type: "number", min: 1, max: 365, required: true, value: 90 });
    const escolhas = Object.entries(ROTULOS).map(([chave, rotulo]) => ({ chave, rotulo,
      caixa: el("input", { type: "checkbox", checked: chave === "consultar_ativos" }) }));
    const botao = el("button", { type: "submit", class: "btn filled" }, t("Gerar token"));
    const form = el("form", {},
      el("label", { class: "field" }, t("Nome da integração"), nome),
      el("label", { class: "field" }, t("Validade em dias"), dias),
      el("p", { class: "muted" }, t("Escopo · Todas as plantas")),
      ...escolhas.map(({ caixa, rotulo }) => el("label", { class: "acesso-check" }, caixa, el("span", {}, rotulo))),
      botao);
    const janela = dialog({ title: t("Nova credencial de integração"), body: form, actions: [{ label: t("Cancelar") }] });
    form.addEventListener("submit", async evento => {
      evento.preventDefault();
      const permissoes = escolhas.filter(e => e.caixa.checked).map(e => e.chave);
      if (!permissoes.length) { toast(t("Selecione pelo menos uma permissão")); return; }
      botao.disabled = true;
      try {
        const gerada = await enviar("POST", ROTA, { nome: nome.value, dias: dias.valueAsNumber, permissoes });
        janela.close();
        mostrarToken(gerada.token);
        await renderApiIntegracao(root);
      } catch (e) { mostrarErro(e, t("gerar credencial")); }
      finally { botao.disabled = false; }
    });
  }
}

function mostrarToken(token) {
  const campo = el("input", { readonly: true, value: token, "aria-label": t("Token de integração") });
  dialog({ title: t("Token gerado"), body: el("div", {},
    el("p", {}, t("Copie o token agora e guarde-o no sistema de chamados. Ele é exibido uma única vez.")),
    el("div", { class: "field" }, campo)), actions: [{ label: t("Fechar") }, { label: t("Copiar token"), variant: "filled",
    onClick: async () => {
      try { await navigator.clipboard.writeText(campo.value); toast(t("Token copiado")); }
      catch { campo.focus(); campo.select(); toast(t("Token selecionado. Use Ctrl+C para copiar.")); }
    } }] });
}
