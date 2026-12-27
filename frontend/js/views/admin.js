/**
 * Administração: saúde do sistema, usuários e permissões e o menu de todas as
 * configurações (acesso, estrutura, segurança e integrações).
 * @module views/admin
 */
import { api } from "../api.js";
import { fotoProtegida } from "../fotos.js";
import { ROTULO_INVENTARIO, state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, confirmSheet, skeleton, emptyState, mostrarErro } from "../ui.js";
import { loadLookups } from "../lookups.js";
import { erroDeResposta } from "../erros.js";
import { renderTemplates } from "./admin_etiquetas.js";
import { renderBackups } from "./admin_backups.js";
import { renderAuth } from "./admin_auth.js";
import { renderLgpd } from "./admin_lgpd.js";
import { renderTermoEntrega } from "./admin_termo_entrega.js";
import { renderChecklist } from "./admin_checklist.js";
import { renderBanco } from "./admin_banco.js";
import { renderAuditoria } from "./admin_auditoria.js";
import { renderNotificacoes } from "./admin_notificacoes.js";
import { renderAgenteIA } from "./admin_ollama.js";
import { renderSessao } from "./admin_sessao.js";
import { renderManutencao } from "./admin_manutencao.js";
import { renderAgente } from "./admin_agente.js";
import { renderFuncionarios } from "./admin_funcionarios.js";
import { renderPlantas } from "./admin_plantas.js";
import { abasDeAcesso, chipsDeAcesso, renderEditorPerfil, renderEditorUsuario, renderPerfis } from "./admin_usuarios.js";
import { renderApiIntegracao } from "./admin_integracao.js";
import { LOCALE, plural, t, tServidor } from "../idioma.js";

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// ---------------------------------------------------------------------------
// Usuários & permissões (o cadastro e os perfis ficam em admin_usuarios.js)
// ---------------------------------------------------------------------------
async function abaUsuarios(root, contexto = {}) {
  const [usuarios, acessos, perfis, lookups, painel] = await Promise.all([
    api.get("/usuarios"), api.get("/acessos/usuarios"), api.get("/acessos/perfis").then((r) => r.perfis),
    loadLookups(true),
    contexto.painel ? Promise.resolve(contexto.painel) : api.get("/admin/painel").catch(() => null),
  ]);
  if (!root.isConnected) return;

  const contas = painel?.contas || {};
  const parados = new Set(painel?.parados || []);
  const diasSemAcesso = painel?.dias_sem_acesso || 30;
  const filtro = { perfil: "", planta: "", semMfa: contexto.filtro === "sem-mfa", parados: false, termo: "" };

  const plantas = lookups.plantas || [];
  const seletor = (chave, rotulo, opcoes) => {
    const s = el("select", { "aria-label": rotulo, onchange: () => { filtro[chave] = s.value; desenhar(); } },
      ...opcoes.map(([v, r]) => el("option", { value: v }, r)));
    return s;
  };
  const selPlanta = seletor("planta", t("Planta"), [["", t("Todas as plantas")], ...plantas.map((p) => [p.id, p.nome])]);
  const selPerfil = seletor("perfil", t("Perfil de acesso"), [["", t("Todos os perfis")], ["admin", t("Administrador")], ...perfis.map((p) => [p.id, tServidor(p.nome)])]);
  const chipMfa = el("button", { type: "button", class: "rl-chip", onclick: () => { filtro.semMfa = !filtro.semMfa; desenhar(); } });
  const busca = el("input", { type: "search", placeholder: t("Nome ou login"), "aria-label": t("Buscar por nome ou login"),
    oninput: () => { filtro.termo = normalizarBuscaAdmin(busca.value); desenhar(); } });
  const tabela = el("div", { class: "tw adm-tabela" });
  const nota = el("p", { class: "muted adm-nota", html: icon("historico", 16) + " " + t("Toda mudança de perfil, planta ou permissão fica registrada na auditoria, com quem fez e o antes e depois.") });

  root.append(
    el("div", { class: "adm-filtros" }, el("label", { class: "ativos-busca adm-busca" }, el("span", { html: icon("search", 18) }), busca),
      el("div", { class: "adm-filtros-dir" }, selPlanta, selPerfil, chipMfa)),
    tabela, nota);

  const semMfa = (u) => u.ativo && contas[u.id] && !contas[u.id].mfa_ativo;
  const iniciais = (nome) => nome.trim().split(/\s+/).slice(0, 2).map((s) => s[0]).join("").toUpperCase();
  const login = (u) => u.login_ad || u.email;

  function quando(iso) {
    if (!iso) return t("nunca");
    const min = Math.round((Date.now() - new Date(iso)) / 60000);
    if (min < 2) return t("agora");
    if (min < 60) return t("há {n} min", { n: min });
    const h = Math.round(min / 60);
    if (h < 24) return t("há {n} h", { n: h });
    const d = Math.round(h / 24);
    return d === 1 ? t("ontem") : t("há {n} dias", { n: d });
  }

  function menuConta(ancora, u) {
    document.querySelector(".rl-menu")?.remove();
    const opcoes = [
      [t("Editar"), "edit", () => { location.hash = `#/admin?aba=usuarios&usuario=${u.id}`; }],
      u.id !== state.user?.id ? [u.ativo ? t("Desativar") : t("Reativar"), u.ativo ? "close" : "check", () => alternarAtivo([u], !u.ativo)] : null,
      u.id !== state.user?.id ? [t("Excluir"), "trash", async () => {
        if (!await confirmSheet(t("Excluir usuário"), t("Excluir {nome}? Prefira desativar: a conta some, mas o histórico dela continua.", { nome: u.nome }))) return;
        try { await api.del(`/usuarios/${u.id}`); toast(t("Usuário excluído")); renderAdmin(document.getElementById("view")); }
        catch (e) { mostrarErro(e); }
      }] : null,
    ].filter(Boolean);
    const menu = el("div", { class: "rl-menu card", role: "menu" }, ...opcoes.map(([rotulo, ic, acao]) =>
      el("button", { type: "button", role: "menuitem", class: rotulo === t("Excluir") ? "perigo" : null,
        html: icon(ic, 17) + " " + rotulo, onclick: () => { menu.remove(); acao(); } })));
    const r = ancora.getBoundingClientRect();
    menu.style.top = `${r.bottom + window.scrollY + 4}px`;
    menu.style.left = `${Math.max(8, r.right + window.scrollX - 200)}px`;
    document.body.append(menu);
    menu.querySelector("button")?.focus();
    menu.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); menu.remove(); ancora.focus(); } });
    setTimeout(() => document.addEventListener("pointerdown", (e) => { if (!menu.contains(e.target)) menu.remove(); }, { once: true }), 0);
  }

  async function alternarAtivo(lista, ativo) {
    const nomes = lista.length === 1 ? lista[0].nome : t("{n} contas", { n: lista.length });
    if (!ativo && !await confirmSheet(t("Desativar acesso"), t("Desativar {nomes}? A pessoa não entra mais no Nexus, mas o histórico e os ativos dela continuam. Dá para reativar depois.", { nomes }))) return;
    try {
      for (const u of lista) await api.put(`/usuarios/${u.id}`, { ativo, chat_ia_ativo: u.chat_ia_ativo !== false });
      toast(ativo ? t("Conta reativada") : (lista.length === 1 ? t("Conta desativada") : t("{n} contas desativadas", { n: lista.length })));
      renderAdmin(document.getElementById("view"));
    } catch (e) { mostrarErro(e, t("alterar o acesso")); }
  }

  function linha(u) {
    const c = contas[u.id] || {};
    const parado = parados.has(u.id);
    return el("tr", { class: u.ativo ? null : "adm-inativo" },
      el("td", {}, el("div", { class: "pes" }, el("span", { class: "a" }, iniciais(u.nome)),
        el("div", { class: "pt", title: `${u.nome} · ${u.email}` },
          el("a", { href: `#/admin?aba=usuarios&usuario=${u.id}` }, el("b", {}, u.nome)), el("span", {}, login(u)),
          u.ativo ? null : el("span", { class: "bd b-cinza" }, t("Inativa"))))),
      el("td", {}, chipsDeAcesso(u, acessos[u.id] || [], plantas),
        u.chat_ia_ativo === false && u.papel === "admin" ? el("span", { class: "adm-mod bloq" }, t("IA bloqueada")) : null),
      el("td", {}, c.mfa_ativo
        ? el("span", { class: "adm-mfa ok", html: icon("shield", 16) + " " + t("Ativado") })
        : el("span", { class: "adm-mfa nao", html: icon("shield", 16) + " " + t("Sem MFA") })),
      el("td", { class: parado ? "aviso" : null, title: c.ultimo_acesso_em ? new Date(c.ultimo_acesso_em).toLocaleString(LOCALE) : null },
        quando(c.ultimo_acesso_em)),
      el("td", { class: "adm-acao" }, el("button", { type: "button", class: "iconbtn", "aria-label": t("Ações para {nome}", { nome: u.nome }),
        "aria-haspopup": "menu", html: icon("dotsV", 20), onclick: (e) => menuConta(e.currentTarget, u) })));
  }

  function desenhar() {
    const nMfa = usuarios.filter(semMfa).length;
    chipMfa.className = `rl-chip${filtro.semMfa ? " ativo" : ""}`;
    chipMfa.innerHTML = filtro.semMfa ? `${t("Sem MFA")} ${icon("close", 14)}` : `${icon("plus", 15)} ${t("Sem MFA")}${nMfa ? ` · ${nMfa}` : ""}`;
    chipMfa.setAttribute("aria-pressed", String(filtro.semMfa));

    const lista = usuarios.filter((u) => (!filtro.perfil || (u.papel === "admin" ? filtro.perfil === "admin" : (acessos[u.id] || []).some((a) => String(a.perfil_id) === filtro.perfil)))
      && (!filtro.planta || u.papel === "admin" || (acessos[u.id] || []).some((a) => a.planta_id == null || String(a.planta_id) === filtro.planta))
      && (!filtro.semMfa || semMfa(u)) && (!filtro.parados || parados.has(u.id))
      && (!filtro.termo || normalizarBuscaAdmin(`${u.nome} ${u.email} ${u.login_ad || ""}`).includes(filtro.termo)));
    if (!lista.length) {
      tabela.replaceChildren(usuarios.length
        ? emptyState("search", t("Nenhum usuário encontrado"), t("Ajuste os filtros."))
        : emptyState("user", t("Sem usuários"), t("Cadastre o primeiro usuário.")));
      return;
    }
    const contasParadas = usuarios.filter((u) => parados.has(u.id));
    const aviso = filtro.parados
      ? el("span", { class: "row", style: "gap:8px" },
        el("button", { type: "button", class: "btn text small", onclick: () => { filtro.parados = false; desenhar(); } }, t("Ver todas")),
        el("button", { type: "button", class: "btn filled small", onclick: () => alternarAtivo(contasParadas, false) }, t("Desativar {n}", { n: contasParadas.length })))
      : contasParadas.length
        ? el("button", { type: "button", class: "adm-parados", html: icon("user", 16) + " " + plural(contasParadas.length, "{n} conta sem acesso há mais de {dias} dias · desativar?", "{n} contas sem acesso há mais de {dias} dias · desativar?", { dias: diasSemAcesso }),
          onclick: () => { filtro.parados = true; desenhar(); } })
        : null;
    tabela.replaceChildren(
      el("div", { class: "table-wrap" }, el("table", { class: "data ativos-tabela adm-usuarios" },
        el("thead", {}, el("tr", {}, ...[t("Usuário"), t("Planta e perfil"), "MFA", t("Último acesso"), ""].map((r) =>
          el("th", { scope: "col" }, r)))),
        el("tbody", {}, ...lista.map(linha)))),
      el("div", { class: "rl-rodape" },
        el("span", {}, t("Mostrando {n} de {n2}", { n: lista.length, n2: usuarios.length })),
        aviso));
  }
  desenhar();
}

const normalizarBuscaAdmin = (texto) => String(texto).normalize("NFD").replace(/\p{M}/gu, "").trim().toLowerCase();

// ---------------------------------------------------------------------------
// Dispositivos de impressão
// ---------------------------------------------------------------------------
// Dispositivos de impressão
//
// Esta aba é usada em DOIS lugares: dentro da Administração e na tela
// "Impressão" (perfil TI). O recarregamento precisa voltar para a tela de
// origem — antes estava fixo em `renderAdmin`, o que jogava o técnico de TI
// para uma tela sem acesso e só o F5 resolvia.
// ---------------------------------------------------------------------------
let recarregarImpressoras = () => renderAdmin(document.getElementById("view"));

async function abrirDispositivo(disp) {
  const isEdit = Boolean(disp);
  const d = disp || { tipo: "compartilhamento", formato: "zpl", ativo: true, padrao: false };
  // Lista de plantas para o administrador escolher. Para o perfil TI o
  // endpoint responde 403 e a lista vem vazia — a planta dele é usada.
  const plantas = await api.get("/admin/plantas").catch(() => []);
  const plantaPadraoId = plantas.length ? plantas[0].id : null;
  const form = el("form", { html: `
    <div class="form-grid">
      <div class="field span-2"><label>${t("Planta")} ${plantas.length ? "*" : ""}</label>
        <select name="planta_id" ${plantas.length ? "required" : "disabled"}>
          ${plantas.length
            ? plantas.map((p) => `<option value="${p.id}" ${(d.planta_id === p.id || (!d.planta_id && plantaPadraoId === p.id)) ? "selected" : ""}>${esc(p.sigla)} — ${esc(p.nome)}</option>`).join("")
            : `<option value="">${t("Sua planta (definida no seu usuário)")}</option>`}
        </select>
        <span class="hint">${t("Cada planta imprime na sua própria impressora. Como administrador você escolhe a planta aqui; o técnico de TI só enxerga a dele.")}</span>
      </div>
      <div class="field"><label>${t("Nome do dispositivo *")}</label><input name="nome" required value="${esc(d.nome)}" placeholder="${esc(t("Ex.: Recepção"))}"></div>
      <div class="field"><label>${t("Hostname")}</label><input name="hostname" value="${esc(d.hostname)}" placeholder="RTAT0001"></div>
      <div class="field span-2"><label>${t("Como enviar a impressão")}</label>
        <select name="tipo">
          <option value="compartilhamento" ${d.tipo === "compartilhamento" ? "selected" : ""}>${t("Windows — fila compartilhada (\\\\host\\impressora)")}</option>
          <option value="agente" ${d.tipo === "agente" ? "selected" : ""}>${t("Agente no Raspberry Pi (HTTPS)")}</option>
          <option value="cups" ${d.tipo === "cups" ? "selected" : ""}>${t("Fila local do CUPS (lp)")}</option>
        </select>
      </div>
      <div class="field span-2"><label>${t("Compartilhamento")}</label>
        <input name="compartilhamento" value="${esc(d.compartilhamento)}" placeholder="\\\\DTAT7777\\SATO">
        <span class="hint">${t("Fila compartilhada no formato {formato} — ex.: {exemplo}. Se o nome do computador não funcionar, use o IP. A conta que imprime fica nas variáveis {usuario} e {senha} do servidor. Use formato ZPL ou TSPL.", {
          formato: `<code>\\\\${t("servidor")}\\${t("impressora")}</code>`, exemplo: "<code>\\\\DTAT7777\\SATO</code>", usuario: "<code>PRINT_SMB_USUARIO</code>", senha: "<code>PRINT_SMB_SENHA</code>" })}</span>
      </div>
      <div class="field"><label>${t("URL do agente")}</label><input name="agente_url" value="${esc(d.agente_url)}" placeholder="https://impressao.exemplo.com:9100"></div>
      <div class="field"><label>${t("Fila no CUPS")}</label><input name="fila_cups" value="${esc(d.fila_cups)}" placeholder="sip"></div>
      <div class="field"><label>${t("Formato da etiqueta")}</label>
        <select name="formato">${["zpl", "tspl", "pdf"].map((f) => `<option ${d.formato === f ? "selected" : ""}>${f}</option>`).join("")}</select>
      </div>
      <div class="field"><label>${t("Inventário")}</label>
        <select name="dominio">
          <option value="">${t("Ambos")}</option>
          <option value="ti" ${d.dominio === "ti" ? "selected" : ""}>${t("Computadores")}</option>
          <option value="impressora" ${d.dominio === "impressora" ? "selected" : ""}>${t("Impressoras")}</option>
          <option value="smartphone" ${d.dominio === "smartphone" ? "selected" : ""}>${t("Smartphones")}</option>
          <option value="infra" ${d.dominio === "infra" ? "selected" : ""}>${t("Infraestrutura")}</option>
        </select>
      </div>
      <div class="field span-2"><label>${t("Observações")}</label><textarea name="observacoes">${esc(d.observacoes)}</textarea></div>
    </div>
    <div class="row" style="gap:20px;margin-top:6px">
      <label class="switch"><input type="checkbox" name="padrao" ${d.padrao ? "checked" : ""}> ${t("Usar como padrão")}</label>
      <label class="switch"><input type="checkbox" name="ativo" ${d.ativo !== false ? "checked" : ""}> ${t("Conta ativa")}</label>
    </div>
  ` });

  dialog({
    title: isEdit ? t("Editar: {nome}", { nome: d.nome }) : t("Novo dispositivo de impressão"),
    body: form,
    wide: true,
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Salvar"), variant: "filled", onClick: async (close) => {
        const fd = new FormData(form);
        const payload = {
          nome: fd.get("nome"),
          tipo: fd.get("tipo"),
          hostname: fd.get("hostname") || null,
          compartilhamento: fd.get("compartilhamento") || null,
          agente_url: fd.get("agente_url") || null,
          fila_cups: fd.get("fila_cups") || null,
          formato: fd.get("formato"),
          dominio: fd.get("dominio") || null,
          padrao: Boolean(fd.get("padrao")),
          ativo: Boolean(fd.get("ativo")),
          observacoes: fd.get("observacoes") || null,
          planta_id: fd.get("planta_id") ? Number(fd.get("planta_id")) : null,
        };
        try {
          if (isEdit) await api.put(`/admin/dispositivos/${d.id}`, payload);
          else await api.post("/admin/dispositivos", payload);
          close(); toast(t("Dispositivo salvo"));
          recarregarImpressoras();
        } catch (e) { mostrarErro(e, isEdit ? t("salvar as alterações da impressora") : t("cadastrar a impressora")); }
      } },
    ],
  });
}

/**
 * Aba de impressoras. Exportada porque o perfil **TI** também a usa, numa tela
 * própria (Impressão), sem acesso ao restante da administração.
 *
 * @param {HTMLElement} root onde renderizar
 * @param {() => void} [aoAtualizar] para onde voltar depois de salvar/excluir.
 *   Sem ele, recarrega a própria Administração.
 */
export async function abaDispositivos(root, aoAtualizar) {
  recarregarImpressoras = aoAtualizar || (() => renderAdmin(document.getElementById("view")));
  const dispositivos = await api.get("/admin/dispositivos").catch(() => []);
  root.append(el("div", { class: "card" },
    el("div", { class: "row between" },
      el("div", {},
        el("div", { class: "section-title", style: "margin:0" }, t("Dispositivos de impressão")),
        el("div", { class: "muted", style: "font-size:13px" }, t("Cadastre o Raspberry Pi (hostname) e o compartilhamento da impressora térmica.")),
      ),
      el("button", { class: "btn tonal small", onclick: () => abrirDispositivo(null), html: icon("add", 18) + " " + t("Novo dispositivo") }),
    ),
  ));

  const lista = el("div", { class: "card" });
  if (!dispositivos.length) {
    lista.append(emptyState("print", t("Nenhum dispositivo"), t("Cadastre o primeiro destino de impressão (ex.: hostname RTAT0001 e compartilhamento \\\\RTAT0001\\sip).")));
  }
  const TIPO = { compartilhamento: t("Fila compartilhada (Windows)"), agente: t("Agente Raspberry"), cups: "CUPS" };
  dispositivos.forEach((d) => {
    lista.append(el("div", { class: "list-row" },
      el("div", { class: "list-main" },
        el("div", { class: "list-title" }, [d.nome, d.padrao && t("padrão"), !d.ativo && t("inativo")].filter(Boolean).join(" · ")),
        el("div", { class: "list-sub" }, `${TIPO[d.tipo] || d.tipo}${d.hostname ? ` · ${d.hostname}` : ""}${d.compartilhamento ? ` · ${d.compartilhamento}` : ""}${d.formato ? ` · ${d.formato.toUpperCase()}` : ""}`),
      ),
      el("div", { class: "row" },
        el("button", { class: "iconbtn", title: t("Editar"), onclick: () => abrirDispositivo(d), html: icon("edit", 20) }),
        el("button", { class: "iconbtn", title: t("Excluir"), onclick: async () => {
          if (await confirmSheet(t("Excluir dispositivo"), t("Excluir {nome}?", { nome: d.nome }))) {
            try { await api.del(`/admin/dispositivos/${d.id}`); toast(t("Excluído")); recarregarImpressoras(); }
            catch (e) { mostrarErro(e); }
          }
        }, html: icon("trash", 20) }),
      ),
    ));
  });
  root.append(lista);
}

// ---------------------------------------------------------------------------
// Banco de fotos
// ---------------------------------------------------------------------------
function abrirUploadFoto() {
  const file = el("input", { type: "file", accept: "image/png,image/jpeg,image/webp,image/gif" });
  const nome = el("input", { placeholder: t("Ex.: Notebook Dell Latitude") });
  const tags = el("input", { placeholder: t("notebook, dell, ti") });
  const dominio = el("select", {}, el("option", { value: "" }, t("Todos")), ...Object.entries(ROTULO_INVENTARIO).map(([v, r]) => el("option", { value: v }, r)));
  const descricao = el("textarea", { placeholder: t("Descrição (opcional)") });

  dialog({
    title: t("Salvar foto no banco"),
    body: el("div", {},
      el("div", { class: "field" }, el("label", {}, t("Arquivo de imagem *")), file,
        el("span", { class: "hint" }, t("PNG, JPG, WebP ou GIF. Limite de 12 MB."))),
      el("div", { class: "field" }, el("label", {}, t("Nome *")), nome),
      el("div", { class: "form-grid" },
        el("div", { class: "field" }, el("label", {}, t("Etiquetas (tags)")), tags),
        el("div", { class: "field" }, el("label", {}, t("Inventário")), dominio),
      ),
      el("div", { class: "field" }, el("label", {}, t("Descrição")), descricao),
    ),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Enviar"), variant: "filled", onClick: async (close) => {
        if (!file.files.length || !nome.value.trim()) { toast(t("Informe o arquivo e o nome")); return; }
        if (file.files[0].size > 12 * 1024 * 1024) { toast(t("A foto pode ter até 12 MB")); return; }
        const fd = new FormData();
        fd.append("file", file.files[0]);
        fd.append("nome", nome.value.trim());
        if (tags.value) fd.append("tags", tags.value);
        if (dominio.value) fd.append("dominio", dominio.value);
        if (descricao.value) fd.append("descricao", descricao.value);
        try {
          const res = await fetch("/api/v1/admin/fotos", { method: "POST", headers: { Authorization: "Bearer " + state.access }, body: fd });
          if (!res.ok) throw erroDeResposta(res.status, await res.json().catch(() => null));
          close(); toast(t("Foto salva no banco"));
          renderAdmin(document.getElementById("view"));
        } catch (e) { mostrarErro(e, t("enviar a foto")); }
      } },
    ],
  });
}

function abrirEdicaoFoto(foto) {
  const nome = el("input", { value: foto.nome });
  const tags = el("input", { value: foto.tags || "" });
  const descricao = el("textarea", {});
  descricao.value = foto.descricao || "";
  dialog({
    title: t("Editar foto"),
    body: el("div", {},
      fotoProtegida(foto.id, { class: "photo-preview mb", alt: foto.nome }),
      el("div", { class: "field" }, el("label", {}, t("Nome")), nome),
      el("div", { class: "field" }, el("label", {}, t("Etiquetas")), tags),
      el("div", { class: "field" }, el("label", {}, t("Descrição")), descricao),
    ),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Salvar"), variant: "filled", onClick: async (close) => {
        try {
          await api.put(`/admin/fotos/${foto.id}`, { nome: nome.value, tags: tags.value || null, descricao: descricao.value || null });
          close(); toast(t("Foto atualizada")); renderAdmin(document.getElementById("view"));
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
}

async function abaFotos(root) {
  const fotos = await api.get("/admin/fotos").catch(() => []);
  root.append(el("div", { class: "card" },
    el("div", { class: "row between" },
      el("div", {},
        el("div", { class: "section-title", style: "margin:0" }, t("Banco de fotos")),
        el("div", { class: "muted", style: "font-size:13px" }, t("Padrões de imagem reutilizáveis, que podem ser atribuídos aos ativos no inventário.")),
      ),
      el("button", { class: "btn tonal small", onclick: () => abrirUploadFoto(), html: icon("add", 18) + " " + t("Salvar foto") }),
    ),
  ));

  const card = el("div", { class: "card" });
  if (!fotos.length) {
    card.append(emptyState("image", t("Banco vazio"), t("Envie fotos de modelos de equipamentos para reutilizar nos ativos.")));
  } else {
    const grid = el("div", { class: "photo-grid" });
    fotos.forEach((f) => {
      grid.append(el("div", { class: "photo-card" },
        fotoProtegida(f.id, { alt: f.nome, loading: "lazy" }),
        el("div", { class: "photo-meta" },
          el("strong", {}, f.nome),
          el("div", { class: "muted" }, f.tags || t("sem tags")),
          el("div", { class: "row", style: "gap:2px;margin-top:6px;justify-content:flex-end" },
            el("button", { class: "iconbtn", title: t("Editar"), onclick: () => abrirEdicaoFoto(f), html: icon("edit", 18) }),
            el("button", { class: "iconbtn", title: t("Excluir"), onclick: async () => {
              if (await confirmSheet(t("Excluir foto"), t("Excluir {nome}?", { nome: f.nome }))) {
                try { await api.del(`/admin/fotos/${f.id}`); toast(t("Excluída")); renderAdmin(document.getElementById("view")); }
                catch (e) { mostrarErro(e); }
              }
            }, html: icon("trash", 18) }),
          ),
        ),
      ));
    });
    card.append(grid);
  }
  root.append(card);
}

// ---------------------------------------------------------------------------
// Navegação da Administração
// ---------------------------------------------------------------------------
// [chave, rótulo, ícone, descrição, render, palavras de busca]
const GRUPOS_ADMIN = [
  { nome: t("Acesso"), opcoes: [
    ["usuarios", t("Usuários e permissões"), "user", t("Contas, perfis, permissões e verificação em duas etapas."), abaUsuarios, "pessoas acesso login perfil grupo planta permissão senha mfa"],
    ["funcionarios", t("Funcionários"), "user", t("Pessoas da empresa, copiadas do AD."), renderFuncionarios, "colaboradores matrícula ou espelho active directory sincronização desligados rh"],
    ["auth", t("Autenticação (AD)"), "shield", t("Configure o acesso com as contas de rede."), renderAuth, "active directory ldap senha domínio login de rede"],
    ["sessao", t("Sessão e inatividade"), "historico", t("Defina quando o Nexus deve solicitar um novo login."), renderSessao, "sessão expiração login timeout segurança minutos"],
  ] },
  { nome: t("Estrutura"), opcoes: [
    ["plantas", t("Plantas"), "plantas", t("Unidades e localidades dos equipamentos."), renderPlantas, "localidades unidade filial cnpj site"],
    ["etiquetas", t("Etiquetas"), "tag", t("Gerencie os modelos de etiquetas de patrimônio."), renderTemplates, "template layout design qr"],
    ["dispositivos", t("Impressão"), "print", t("Configure as impressoras usadas para emitir etiquetas."), abaDispositivos, "impressoras zpl tspl rede térmica"],
    ["checklist", t("Checklist de empréstimo"), "lista", t("Defina os itens de conferência na retirada e na devolução."), renderChecklist, "inventário vistoria"],
    ["termo-entrega", t("Termo de entrega"), "doc", t("Importe o PDF e defina os campos, a validade e a confirmação do termo."), renderTermoEntrega, "entrega aceite assinatura checklist pdf"],
    ["fotos", t("Banco de fotos"), "image", t("Gerencie as imagens usadas nas fichas dos equipamentos."), abaFotos, "imagem galeria mídia anexo"],
  ] },
  { nome: t("Segurança"), opcoes: [
    ["auditoria", t("Auditoria"), "historico", t("Consulte a trilha de alterações do sistema."), renderAuditoria, "histórico trilha quem fez rastro logs"],
    ["lgpd", t("Privacidade (LGPD)"), "shield", t("Consulte os prazos de guarda e os registros pendentes de limpeza."), renderLgpd, "dados retenção anonimização expurgo"],
    ["backups", t("Backups"), "arquivo", t("Crie, baixe e restaure cópias do banco."), renderBackups, "cópia restaurar segurança dump salvar"],
    ["manutencao", t("Modo manutenção"), "manutencoes", t("Gerencie o acesso durante manutenções."), renderManutencao, "sessão derrubar logado online bloqueio"],
  ] },
  { nome: t("Integrações"), opcoes: [
    ["agente", t("Agente Nexus"), "ativos", t("Gerencie a integração com os agentes instalados nos equipamentos."), renderAgente, "instalação serial token pendente coleta"],
    ["agente-ia", t("Assistente de IA"), "chat", t("Ligue ou desligue o chat e configure o provedor e o histórico."), renderAgenteIA, "ollama openai openrouter token modelo inteligência artificial"],
    ["api-integracao", t("API de integração"), "integracoes", t("Gerencie tokens para sistemas de chamados em todas as plantas."), renderApiIntegracao, "api token chamados credencial integração"],
    ["notificacoes", t("Notificações"), "bell", t("Gerencie os envios e alertas do sistema."), renderNotificacoes, "email smtp aviso alerta toner devolução"],
    ["banco", t("Conexão com banco"), "server", t("Consulte a configuração atual da conexão com o banco."), renderBanco, "postgresql servidor sqlite mysql dba"],
  ] },
];
const OPCOES_ADMIN = GRUPOS_ADMIN.flatMap((g) => g.opcoes.map((o) => ({ grupo: g.nome, opcao: o })));
// Endereços antigos (`?secao=`) continuam abrindo a opção certa.
const SECAO_ANTIGA = { usuarios: "usuarios", plantas: "plantas", patrimonio: "etiquetas", auditoria: "auditoria",
  lgpd: "lgpd", sistema: "auth", integracoes: "api-integracao" };

const rotaOpcao = (chave) => `#/admin?aba=${chave}`;

function cartoesSaude(saude) {
  if (!saude) return null;
  const { backup, ad, agente, mfa } = saude;
  const horas = (h) => h == null ? "" : h < 1 ? t("há menos de 1 h") : h < 48 ? t("há {n} h", { n: Math.round(h) }) : t("há {n} dias", { n: Math.round(h / 24) });
  const desde = (iso) => {
    if (!iso) return t("nunca sincronizado");
    const min = Math.round((Date.now() - new Date(iso)) / 60000);
    return min < 60 ? t("há {n} min", { n: Math.max(1, min) }) : min < 2880 ? t("há {n} h", { n: Math.round(min / 60) }) : t("há {n} dias", { n: Math.round(min / 1440) });
  };
  const cartao = (tom, ic, titulo, sub, href) => el("a", { class: `card adm-saude ${tom}`, href },
    el("span", { class: "adm-saude-ic", html: icon(ic, 21) }), el("div", {}, el("b", {}, titulo), el("span", {}, sub)));
  return el("div", { class: "adm-saudes" },
    backup.total
      ? cartao(backup.ok ? "ok" : "aviso", "arquivo", backup.ok ? t("Backup ok") : t("Backup atrasado"), t("último {quando} · {n} guardados", { quando: horas(backup.horas_atras), n: backup.total }), rotaOpcao("backups"))
      : cartao("erro", "arquivo", t("Sem backup"), (backup.mensagem && tServidor(backup.mensagem)) || t("nenhuma cópia encontrada"), rotaOpcao("backups")),
    ad.ativo
      ? cartao(ad.mensagem && !ad.sincronizado_em ? "aviso" : "ok", "shield", ad.sincronizado_em ? t("AD sincronizado") : t("AD conectado"),
        `${plural(ad.contas, "{n} conta", "{n} contas")} · ${desde(ad.sincronizado_em)}`, rotaOpcao("auth"))
      : cartao("neutro", "shield", t("AD desligado"), t("só contas locais · configurar"), rotaOpcao("auth")),
    agente.total
      ? cartao(agente.pendentes ? "aviso" : "ok", "ativos", t("Agente {recentes} de {total}", { recentes: agente.recentes, total: agente.total }),
        agente.pendentes ? plural(agente.pendentes, "{n} máquina sem reportar há {dias} dias", "{n} máquinas sem reportar há {dias} dias", { dias: agente.dias }) : t("todas as máquinas reportando"), rotaOpcao("agente"))
      : cartao("neutro", "ativos", t("Agente sem máquinas"), t("instale o agente para coletar"), rotaOpcao("agente")),
    mfa.sem_mfa
      ? cartao("erro", "shield", plural(mfa.sem_mfa, "{n} usuário sem MFA", "{n} usuários sem MFA"),
        mfa.com_financeiro ? t("{com_financeiro} com acesso ao Financeiro", { com_financeiro: mfa.com_financeiro }) : t("verificação em duas etapas desligada"), "#/admin?aba=usuarios&filtro=sem-mfa")
      : cartao("ok", "shield", t("MFA em todos"), t("todas as contas ativas usam"), rotaOpcao("usuarios")));
}

async function sincronizarAd(botao) {
  botao.disabled = true;
  try {
    const r = await api.post("/admin/ad/sincronizar", {});
    const fora = r.fora_do_ad || [];
    dialog({
      title: t("Sincronização com o AD"),
      body: el("div", {},
        el("p", { style: "margin-top:0" }, r.mensagem),
        r.renomeados.length ? el("div", {}, el("b", {}, t("Nomes atualizados")),
          el("ul", {}, ...r.renomeados.map((x) => el("li", {}, `${x.de} → ${x.para}`)))) : null,
        fora.length ? el("div", {}, el("b", {}, t("Ativas no Nexus, mas fora do AD")),
          el("p", { class: "muted", style: "margin:4px 0" }, t("O Nexus não desativa sozinho: confira e desative pelo menu de cada conta.")),
          el("ul", {}, ...fora.map((x) => el("li", {}, `${x.nome} (${x.login}) · ${x.motivo}`)))) : null),
      actions: [{ label: t("Fechar"), variant: "filled", onClick: (close) => { close(); renderAdmin(document.getElementById("view")); } }],
    });
  } catch (e) { mostrarErro(e, t("sincronizar com o AD")); }
  finally { botao.disabled = false; }
}

export async function renderAdmin(root) {
  ctx.setTitle(t("Administração"));
  ctx.setFab(null);

  if (!state.isAdmin) {
    root.replaceChildren(emptyState("shield", t("Acesso restrito"), t("Somente administradores podem abrir esta área.")));
    return;
  }

  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  // O cadastro da pessoa e o do perfil usam a página inteira.
  const editor = params.get("usuario") ? () => renderEditorUsuario(root, params.get("usuario"))
    : params.get("perfil") ? () => renderEditorPerfil(root, params.get("perfil"), params.get("base")) : null;
  if (editor) {
    root.replaceChildren(skeleton(5));
    try { await editor(); } catch (e) { mostrarErro(e, t("abrir o cadastro")); }
    return;
  }
  const verPerfis = params.get("aba") === "perfis";
  const pedida = params.get("aba") === "ollama" ? "agente-ia"
    : params.get("aba") || SECAO_ANTIGA[params.get("secao")] || "usuarios";
  const atual = OPCOES_ADMIN.find((o) => o.opcao[0] === pedida) || OPCOES_ADMIN[0];
  const [chave, rotulo, , descricao, render] = atual.opcao;

  const painel = await api.get("/admin/painel").catch(() => null);
  if (!root.isConnected) return;

  const busca = el("input", { type: "search", placeholder: t("Buscar configuração"), "aria-label": t("Buscar configuração") });
  const lista = el("nav", { class: "cat-nav", "aria-label": t("Configurações da administração") });
  function desenharMenu() {
    const termo = normalizarBuscaAdmin(busca.value);
    const blocos = [];
    for (const g of GRUPOS_ADMIN) {
      const itens = g.opcoes.filter(([, r, , d, , p]) => !termo || normalizarBuscaAdmin(`${g.nome} ${r} ${d} ${p}`).includes(termo));
      if (!itens.length) continue;
      blocos.push(el("h3", { class: "rl-grupo" }, g.nome), ...itens.map(([k, r, ic, d]) =>
        el("div", { class: `rl-item${k === chave ? " ativo" : ""}` },
          el("a", { class: "rl-item-btn", href: rotaOpcao(k), title: d, "aria-current": k === chave ? "page" : null },
            el("span", { html: icon(ic, 19) }), el("span", { class: "rl-item-nome" }, r)))));
    }
    lista.replaceChildren(...(blocos.length ? blocos : [el("p", { class: "muted rl-vazio" }, t("Nenhuma configuração com esse nome."))]));
  }
  busca.addEventListener("input", desenharMenu);
  busca.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") lista.querySelector("a")?.click();
    if (ev.key === "Escape" && busca.value) { ev.stopPropagation(); busca.value = ""; desenharMenu(); }
  });
  desenharMenu();

  const acoes = [];
  const emFuncionarios = chave === "funcionarios";
  if (painel?.saude?.ad?.ativo && !emFuncionarios) {
    const b = el("button", { type: "button", class: "btn outline", html: icon("refresh", 18) + " " + t("Sincronizar com AD") });
    b.addEventListener("click", () => sincronizarAd(b));
    acoes.push(b);
  }
  if (!emFuncionarios) {
    acoes.push(el("button", { type: "button", class: "btn filled", html: icon("add", 18) + " " + t("Novo usuário"),
      onclick: () => { location.hash = "#/admin?aba=usuarios&usuario=novo"; } }));
  }

  // Em tela estreita o menu vira um seletor recolhido, para a configuração aberta vir primeiro.
  const lado = el("aside", { class: "card rl-lado adm-lado" });
  const alternar = el("button", { type: "button", class: "adm-nav-toggle", "aria-expanded": "false",
    html: `${icon("settings", 19)} <span>${esc(rotulo)}</span><small>${t("Trocar")} ${icon("down", 16)}</small>`,
    onclick: () => {
      const aberto = lado.classList.toggle("aberto");
      alternar.setAttribute("aria-expanded", String(aberto));
      if (aberto) busca.focus();
    } });
  lado.append(alternar, el("label", { class: "ativos-busca rl-busca" }, el("span", { html: icon("search", 18) }), busca), lista);
  const alvo = el("div", { class: "admin-conteudo" });
  const area = el("section", { class: "admin-area", "aria-label": rotulo }, alvo);
  if (chave !== "usuarios" && !emFuncionarios) {
    alvo.before(el("div", { class: "adm-area-cab" }, el("h2", { class: "rl-titulo" }, rotulo), el("p", { class: "muted rl-meta" }, descricao)));
  }
  root.replaceChildren(
    el("div", { class: "ativos-topo row between wrap" },
      el("div", {}, el("h1", { class: "page-title" }, t("Administração")),
        el("p", { class: "page-sub" }, t("Acesso, estrutura, segurança e integrações do Nexus"))),
      el("div", { class: "ativos-topo-acoes" }, ...acoes)),
    cartoesSaude(painel?.saude),
    el("div", { class: "adm-layout" },
      lado,
      area));

  const carregando = el("div", {}, skeleton(5));
  alvo.append(carregando);
  try {
    if (chave === "usuarios") alvo.prepend(abasDeAcesso(verPerfis ? "perfis" : "usuarios"));
    if (verPerfis) await renderPerfis(alvo);
    else if (chave === "usuarios") await abaUsuarios(alvo, { painel, filtro: params.get("filtro") });
    else await render(alvo);
  } finally {
    carregando.remove();
  }
}
