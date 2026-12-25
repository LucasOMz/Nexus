/**
 * Administração → Plantas (localidades).
 *
 * Cada planta é um inventário próprio: os ativos e as etiquetas pertencem a
 * uma planta, e o usuário só trabalha na planta dele.
 * @module views/admin_plantas
 */
import { api } from "../api.js";
import { el, icon, toast, dialog, confirmSheet, emptyState, mostrarErro } from "../ui.js";
import { plural, t } from "../idioma.js";

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

let _root = null;

/** Recarrega a aba depois de salvar/excluir. */
const recarregar = () => _root && renderPlantas(_root);

function abrirPlanta(planta) {
  const p = planta || { nome: "", sigla: "", ativa: true };
  const form = el("form", {});
  form.innerHTML = `
    <div class="form-grid">
      <div class="field span-2"><label>${t("Nome da planta *")}</label>
        <input name="nome" required value="${esc(p.nome)}" placeholder="${t("Ex.: Unidade Campinas")}"></div>
      <div class="field"><label>${t("Sigla *")}</label>
        <input name="sigla" required maxlength="20" value="${esc(p.sigla)}" placeholder="${t("Ex.: CPS")}">
        <span class="hint">${t("É o que aparece na coluna {planta} da tela de Ativos. Use algo curto.", { planta: `<b>${t("Planta")}</b>` })}</span></div>
      <div class="field"><label>CNPJ</label><input name="cnpj" value="${esc(p.cnpj)}" placeholder="00.000.000/0000-00"></div>
      <div class="field span-2"><label for="planta-localidades-hostname">${t("Códigos de localidade no hostname")}</label>
        <input id="planta-localidades-hostname" name="codigos_localidade" value="${esc((p.codigos_localidade || []).join(", "))}"
          placeholder="TAT, MTZ" autocapitalize="characters" spellcheck="false" aria-describedby="planta-localidades-ajuda">
        <span class="hint" id="planta-localidades-ajuda">${t("Use três letras por código. Separe por vírgulas. Em DTAT0020, NTAT0020 e RTAT0020, a localidade é TAT.")}</span></div>
      <div class="field span-2"><label>${t("Endereço")}</label><input name="endereco" value="${esc(p.endereco)}"></div>
      <div class="field"><label>${t("Cidade")}</label><input name="cidade" value="${esc(p.cidade)}"></div>
      <div class="field"><label>${t("UF")}</label><input name="uf" maxlength="2" value="${esc(p.uf)}" placeholder="SP"></div>
      <div class="field span-2"><label>${t("Observações")}</label><textarea name="observacoes">${esc(p.observacoes)}</textarea></div>
    </div>
    <label class="switch" style="margin-top:8px"><input type="checkbox" name="ativa" ${p.ativa !== false ? "checked" : ""}> ${t("Planta ativa (aparece nos seletores)")}</label>
    <label class="switch" style="margin-top:8px"><input type="checkbox" name="satelite" ${p.satelite ? "checked" : ""}> ${t("Planta satélite (atendida à distância por outra planta)")}</label>`;

  dialog({
    title: planta ? t("Editar planta: {nome}", { nome: planta.nome }) : t("Nova planta"),
    body: form,
    wide: true,
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Salvar"), variant: "filled", onClick: async (close) => {
        const fd = new FormData(form);
        const dados = {
          nome: (fd.get("nome") || "").trim(),
          sigla: (fd.get("sigla") || "").trim().toUpperCase(),
          codigos_localidade: String(fd.get("codigos_localidade") || "").split(/[,\s]+/).filter(Boolean),
          cnpj: fd.get("cnpj") || null,
          endereco: fd.get("endereco") || null,
          cidade: fd.get("cidade") || null,
          uf: fd.get("uf") || null,
          observacoes: fd.get("observacoes") || null,
          ativa: Boolean(fd.get("ativa")),
          satelite: Boolean(fd.get("satelite")),
        };
        if (!dados.nome || !dados.sigla) { toast(t("Informe o nome e a sigla")); return; }
        try {
          if (planta) await api.put(`/admin/plantas/${planta.id}`, dados);
          else await api.post("/admin/plantas", dados);
          close();
          toast(planta ? t("Planta atualizada") : t("Planta cadastrada"));
          recarregar();
        } catch (e) { mostrarErro(e, planta ? t("salvar a planta") : t("cadastrar a planta")); }
      } },
    ],
  });
}

export async function renderPlantas(root) {
  _root = root;
  const plantas = await api.get("/admin/plantas").catch((e) => { mostrarErro(e, t("carregar as plantas")); return []; });

  root.innerHTML = "";
  root.append(el("div", { class: "card" },
    el("div", { class: "row between" },
      el("div", {},
        el("div", { class: "section-title", style: "margin:0" }, t("Plantas / localidades")),
        el("div", { class: "muted", style: "font-size:13px" },
          t("Cada planta tem o seu inventário. O usuário trabalha apenas na planta dele; o administrador enxerga todas e escolhe qual acessar.")),
      ),
      el("button", { class: "btn tonal small", onclick: () => abrirPlanta(null), html: icon("add", 18) + " " + t("Nova planta") }),
    ),
  ));

  const lista = el("div", { class: "card" });
  if (!plantas.length) {
    lista.append(emptyState("ativos", t("Nenhuma planta"), t("Cadastre a primeira planta para começar a usar o inventário.")));
    root.append(lista);
    return;
  }

  for (const p of plantas) {
    lista.append(el("div", { class: "list-row" },
      el("div", { class: "list-main" },
        el("div", { class: "list-title" }, `${p.sigla} — ${p.nome}${p.satelite ? " · " + t("Satélite") : ""}${p.ativa ? "" : " " + t("(inativa)")}`),
        el("div", { class: "list-sub" },
          plural(p.total_ativos, "{n} ativo", "{n} ativos") + " · " + plural(p.total_usuarios, "{n} usuário", "{n} usuários")
          + (p.cidade ? ` · ${p.cidade}${p.uf ? `/${p.uf}` : ""}` : "")
          + (p.codigos_localidade?.length ? " · " + t("Hostnames") + ` ${p.codigos_localidade.join(", ")}` : "")),
      ),
      el("div", { class: "row" },
        el("button", { class: "iconbtn", title: t("Editar"), onclick: () => abrirPlanta(p), html: icon("edit", 20) }),
        el("button", { class: "iconbtn danger", title: t("Excluir"), onclick: async () => {
          if (!await confirmSheet(t("Excluir planta"), t("Excluir a planta {sigla}? Só é possível se ela não tiver ativos nem usuários.", { sigla: p.sigla }))) return;
          try {
            await api.del(`/admin/plantas/${p.id}`);
            toast(t("Planta excluída"));
            recarregar();
          } catch (e) { mostrarErro(e, t("excluir a planta")); }
        }, html: icon("trash", 20) }),
      ),
    ));
  }
  root.append(lista);
}
