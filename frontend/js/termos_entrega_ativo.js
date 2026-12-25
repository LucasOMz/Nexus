import { api } from "./api.js";
import { state } from "./state.js";
import { dialog, el, fmtDate, toast } from "./ui.js";
import { t, tServidor } from "./idioma.js";

const estados = { enviado: t("Enviado · aguardando aceite"), assinando: t("Finalizando"),
  aguardando_agente: t("Aguardando confirmação no computador"), codigo_expirado: t("Código do agente vencido"),
  expirado: t("Link expirado"), assinado: t("Termo assinado"), substituido: t("Atribuição substituída"),
  enviando: t("Enviando"), falha_envio: t("Falha no envio") };

export function abrirTermoEntrega(ativoId, prepararAgora = false) {
  const rota = `/ativos/${ativoId}/termo-entrega`;
  const corpo = el("div", { class: "termo-historico" });
  const modal = dialog({ title: t("Termo de entrega"), body: corpo, wide: true,
    actions: [{ label: t("Fechar"), variant: "text" }] });
  async function carregar(preparar = false) {
    corpo.replaceChildren(el("p", { role: "status" }, t("Carregando…")));
    try {
      const dados = await api.get(rota);
      if (!corpo.isConnected) return;
      const atual = dados.entregas.find(e => e.termo_id === dados.termo_atual);
      const enviar = el("button", { type: "button", class: "btn filled" }, atual ? t("Preparar novo envio") : t("Preparar envio"));
      const status = el("p", { role: "status", class: "muted" });
      const envio = el("div");
      const podeEnviar = state.podeEditar("ativos") && dados.termo_atual &&
        (!atual || ["expirado", "falha_envio", "enviando"].includes(atual.estado));
      corpo.replaceChildren(
        el("p", { class: "muted" }, atual ? estados[atual.estado] : dados.termo_atual ? t("Termo ainda não enviado.") : t("Atribua o computador a um colaborador primeiro.")),
        podeEnviar ? enviar : null, status, envio,
        ...dados.entregas.map(item => {
          const c = item.comprovante;
          const detalhe = el("details", {},
            el("summary", {}, `${estados[item.estado] || item.estado} · ${item.destinatario}`),
            el("p", {}, item.assinado_em ? t("Assinado em {assinado_em}", { assinado_em: fmtDate(item.assinado_em, true) }) : t("Validade até {expira_em}", { expira_em: fmtDate(item.expira_em, true) })));
          if (c) {
            const baixar = el("button", { class: "btn tonal", type: "button", onclick: async () => {
              baixar.disabled = true;
              try {
                const url = await api.blob(`${rota}/${item.id}/pdf`);
                const link = el("a", { href: url, download: `termo-entrega-${item.id}.pdf` });
                document.body.append(link); link.click(); link.remove();
                setTimeout(() => URL.revokeObjectURL(url), 1500);
              } catch (erro) { status.textContent = tServidor(erro.message); }
              finally { baixar.disabled = false; }
            } }, t("Baixar termo assinado"));
            detalhe.append(el("dl", {},
              el("dt", {}, t("Colaborador confirmado no AD")), el("dd", {}, c.colaborador + " · " + c.login_ad),
              el("dt", {}, t("Evidência do computador")), el("dd", {}, c.agente ? tServidor(c.confirmacao_agente) : t("Sem confirmação pelo agente")),
              el("dt", {}, t("Integridade do PDF (SHA-256)")), el("dd", {}, el("code", {}, c.hash_pdf)),
              el("dt", {}, t("Selo Nexus")), el("dd", {}, el("code", {}, c.selo))), baixar);
            if (item.respostas?.length) detalhe.append(el("h3", {}, t("Checklist respondido")),
              el("dl", {}, ...item.respostas.flatMap(resposta => [
                el("dt", {}, t("{rotulo} · página {pagina}", { rotulo: resposta.rotulo, pagina: resposta.pagina })),
                el("dd", {}, typeof resposta.valor === "boolean" ? resposta.valor ? t("Confirmado") : t("Não marcado") : resposta.valor || t("Em branco")),
              ])));
          }
          return detalhe;
        }));
      enviar.onclick = async () => {
        enviar.disabled = true;
        status.textContent = t("Consultando o e-mail no AD…");
        try {
          const pessoa = await api.request("POST", `${rota}/${dados.termo_atual}/preparar`, { enfileirar: false });
          if (!corpo.isConnected) return;
          status.textContent = "";
          const confirmar = el("button", { type: "button", class: "btn filled" }, t("Enviar termo"));
          confirmar.onclick = async () => {
            confirmar.disabled = true;
            status.textContent = t("Enviando o termo…");
            try {
              await api.request("POST", `${rota}/${dados.termo_atual}/enviar`, { body: { email: pessoa.email }, enfileirar: false });
              toast(t("Termo enviado por e-mail"));
              await carregar();
            } catch (erro) {
              status.textContent = tServidor(erro.message);
              confirmar.disabled = false;
            }
          };
          envio.replaceChildren(el("section", { class: "card" },
            el("strong", {}, t("Confirme o destinatário")), el("p", {}, pessoa.colaborador + " · " + pessoa.email),
            el("p", { class: "muted" }, t("Validade do link de {prazo_horas} h.", { prazo_horas: pessoa.prazo_horas })), confirmar));
        } catch (erro) {
          status.textContent = tServidor(erro.message);
          enviar.disabled = false;
        }
      };
      if (preparar && podeEnviar) enviar.click();
    } catch (erro) {
      corpo.replaceChildren(el("p", { role: "alert" }, tServidor(erro.message)));
    }
  }
  carregar(prepararAgora);
  return modal;
}
