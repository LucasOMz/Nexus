/**
 * Administração: saúde do sistema, usuários e permissões e o menu de todas as
 * configurações (acesso, estrutura, segurança e integrações).
 * @module views/admin
 */
import { api } from "../api.js";
import { fotoProtegida } from "../fotos.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, confirmSheet, skeleton, emptyState, mostrarErro } from "../ui.js";
import { loadLookups, optionsOf } from "../lookups.js";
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
import { renderPlantas } from "./admin_plantas.js";
import { abrirAcessoUsuario, renderAcessoUsuario, renderGruposAcesso } from "./admin_grupos_acesso.js";
import { renderApiIntegracao } from "./admin_integracao.js";
import { LOCALE, plural, t, tServidor } from "../idioma.js";

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

let meta = { modulos: [], inventarios: [] };

// ---------------------------------------------------------------------------
// Usuários & permissões
// ---------------------------------------------------------------------------
function blocoPermissoes(usuario, lookups) {
  const perms = usuario?.permissoes_efetivas || {};
  const modAtuais = perms.modulos || [];

  const modHtml = meta.modulos.map((m) => `
    <label class="perm-item ${modAtuais.includes(m.chave) ? "checked" : ""}">
      <input type="checkbox" name="mod_${m.chave}" ${modAtuais.includes(m.chave) ? "checked" : ""}>
      <span>${esc(m.rotulo)}</span>
    </label>`).join("");

  const inventarios = perms.inventarios || ["ti", "impressora"];
  const acessoTodos = inventarios.includes("ti") && inventarios.includes("impressora");
  const acessoValor = acessoTodos ? "ambos" : (inventarios[0] || "ambos");

  return `
    <div class="form-section">
      <h4>${t("Acesso aos inventários")}</h4>
      <p class="muted" style="margin:0 0 10px;font-size:13px">
        ${t("Define {quais} este usuário enxerga. A escolha vale para as telas de Ativos, Consumíveis, Relatórios, Leitura e Calendário.", { quais: `<b>${t("quais inventários")}</b>` })}
      </p>
      <div class="field">
        <select name="inventarios" id="usuario-inventarios">
          <option value="ambos" ${acessoValor === "ambos" ? "selected" : ""}>${t("Ambos — TI e Impressoras")}</option>
          <option value="ti" ${acessoValor === "ti" ? "selected" : ""}>${t("Somente TI")}</option>
          <option value="impressora" ${acessoValor === "impressora" ? "selected" : ""}>${t("Somente Impressoras")}</option>
        </select>
      </div>
    </div>
    <div class="form-section">
      <h4>${t("Módulos liberados")}</h4>
      <div class="perm-grid">${modHtml}</div>
    </div>
    <div class="form-section">
      <h4>${t("Assistente do Nexus")}</h4>
      <label class="perm-item">
        <input type="checkbox" name="chat_ia_ativo" ${usuario?.chat_ia_ativo !== false ? "checked" : ""}>
        <span>${t("Permitir acesso ao assistente e ao histórico pessoal")}</span>
      </label>
    </div>
    <div class="form-section">
      <h4>${t("Ações permitidas")}</h4>
      <div class="perm-grid">
        <label class="perm-item ${perms.pode_escrever ? "checked" : ""}">
          <input type="checkbox" name="pode_escrever" ${perms.pode_escrever ? "checked" : ""}>
          <span>${t("Criar / editar")}</span>
        </label>
        <label class="perm-item ${perms.pode_excluir ? "checked" : ""}">
          <input type="checkbox" name="pode_excluir" ${perms.pode_excluir ? "checked" : ""}>
          <span>${t("Excluir")}</span>
        </label>
        <label class="perm-item ${perms.pode_acoes_agente ? "checked" : ""}">
          <input type="checkbox" name="pode_acoes_agente" ${perms.pode_acoes_agente ? "checked" : ""}>
          <span>${t("Ações remotas do agente")}</span>
        </label>
      </div>
    </div>`;
}

const PAPEIS = { admin: t("Administrador"), ti: "TI", leitor: t("Consulta"), auditor: t("Auditor") };

function abrirUsuario(usuario, lookups) {
  const isEdit = Boolean(usuario);
  const u = usuario || {};
  const form = el("form", { html: `
    <div class="form-section" id="bloco-ad">
      <h4>${t("Conta de rede (Active Directory)")}</h4>
      <p class="muted" style="margin:0 0 12px;font-size:13px">
        ${t("Digite o {usuario} da pessoa e clique em Buscar: o nome e o e-mail vêm preenchidos do diretório. A senha dela é a {senha} — não é cadastrada aqui. O acesso só existe depois que você salvar.", { usuario: `<b>${t("usuário de logon")}</b>`, senha: `<b>${t("senha de rede")}</b>` })}
      </p>
      <div class="form-grid">
        <div class="field span-2"><label>${t("Usuário de rede")}</label>
          <div class="row" style="gap:8px;align-items:flex-start">
            <input name="login_ad" id="usuario-login-ad" style="flex:1"
                   placeholder="${t("ex.: 20110030")}" value="${esc(u.login_ad)}">
            <button type="button" class="btn outlined" id="usuario-buscar-ad"
                    style="white-space:nowrap">${t("Buscar no AD")}</button>
          </div>
          <span class="hint" id="usuario-ad-resultado">${t("Em branco = conta local, com senha do próprio sistema.")}</span>
        </div>
      </div>
    </div>
    <div class="form-grid">
      <div class="field"><label>${t("Nome *")}</label><input name="nome" required value="${esc(u.nome)}"></div>
      <div class="field"><label>${t("E-mail *")}</label><input type="email" name="email" required value="${esc(u.email)}"></div>
      <div class="field"><label>${t("Perfil")}</label>
        <select name="papel">${["admin", "ti", "leitor", "auditor"].map((p) => `<option value="${p}" ${u.papel === p ? "selected" : ""}>${PAPEIS[p]}</option>`).join("")}</select>
        <span class="hint">${t("O perfil define as permissões padrão; ajuste abaixo se quiser.")}</span>
      </div>
      <div class="field"><label>${t("Departamento")}</label><select name="departamento_id">${optionsOf(lookups.departamentos, { placeholder: t("Sem departamento") })}</select></div>
      <div class="field"><label>${t("Planta")}</label>
        <select name="planta_id">
          <option value="">${t("Acesso a TODAS as plantas")}</option>
          ${(lookups.plantas || []).map((p) => `<option value="${p.id}" ${u.planta_id === p.id ? "selected" : ""}>${esc(p.sigla)} — ${esc(p.nome)}</option>`).join("")}
        </select>
        <span class="hint">${t("Tudo o que este usuário cadastrar ficará nesta planta. Em {todas}, ele escolhe a planta no seletor do topo e vê todas, sempre com as permissões do perfil.", { todas: `<b>${t("TODAS")}</b>` })}</span>
      </div>
      <div class="field span-2"><label>${isEdit ? t("Nova senha (deixe vazio para manter)") : t("Senha (contas locais)")}</label>
        <input type="password" name="senha">
        <span class="hint">${t("Para conta de {rede} deixe vazio — a senha validada é a do AD.", { rede: `<b>${t("rede")}</b>` })}</span></div>
      <div class="field span-2" id="usuario-modo-conta"></div>
    </div>
    ${blocoPermissoes(usuario, lookups)}
  ` });
  if (u.departamento_id) form.querySelector('[name="departamento_id"]').value = u.departamento_id;
  if (u.planta_id) form.querySelector('[name="planta_id"]').value = u.planta_id;

  // Busca no AD: preenche nome e e-mail a partir do usuário de logon.
  // É só uma conveniência — nada é liberado aqui; quem libera é o "Salvar".
  const campoLoginAd = form.querySelector("#usuario-login-ad");
  const resultadoAd = form.querySelector("#usuario-ad-resultado");
  const campoSenha = form.querySelector('[name="senha"]');
  const avisoModo = form.querySelector("#usuario-modo-conta");

  // Deixa EXPLÍCITO qual tipo de conta será criada.
  //
  // Antes, bastava o campo de rede ter qualquer conteúdo para a conta nascer
  // como conta de AD — e a senha digitada era descartada em silêncio. Ao
  // tentar entrar com ela, a resposta era "senha incorreta", sem que nada
  // estivesse quebrado: aquela senha nunca chegou a ser gravada.
  function pintarModo(loginAd, nomeAd) {
    const ehRede = Boolean((loginAd || "").trim());
    if (!avisoModo) return;

    if (ehRede) {
      avisoModo.innerHTML = `<div class="recado info" style="margin:0">
        <b>${t("Conta de rede (AD)")}</b>${nomeAd ? ` — ${esc(nomeAd)}` : ""}<br>
        ${t("A senha abaixo {nao}: quem valida é o diretório, com a senha de rede da pessoa. Deixe o campo de senha em branco.", { nao: `<b>${t("não será usada")}</b>` })}
      </div>`;
    } else {
      avisoModo.innerHTML = `<div class="recado" style="margin:0">
        <b>${t("Conta local")}</b><br>
        ${t("A senha abaixo é a que a pessoa vai usar no primeiro acesso — e o sistema vai {troca} assim que ela entrar.", { troca: `<b>${t("exigir a troca")}</b>` })}
      </div>`;
    }
    if (campoSenha) {
      // Com conta de rede o campo fica desabilitado: evita digitar uma senha
      // que seria ignorada.
      campoSenha.disabled = ehRede;
      if (ehRede) campoSenha.value = "";
    }
  }
  pintarModo(campoLoginAd.value);
  campoLoginAd.addEventListener("input", () => pintarModo(campoLoginAd.value));

  form.querySelector("#usuario-buscar-ad")?.addEventListener("click", async () => {
    const login = campoLoginAd.value.trim();
    if (!login) { toast(t("Digite o usuário de rede")); return; }

    resultadoAd.textContent = t("Consultando o diretório…");
    try {
      const r = await api.post("/admin/config/buscar-ad", { usuario: login });
      if (!r.ok) {
        resultadoAd.textContent = r.mensagem;
        toast(r.mensagem);
        return;
      }
      const d = r.dados || {};
      form.querySelector('[name="nome"]').value = d.nome || "";
      form.querySelector('[name="email"]').value = d.email || "";
      campoLoginAd.value = d.login || login;

      let texto = t("Encontrado: {nome}", { nome: d.nome });
      if (d.departamento) texto += ` · ${d.departamento}`;
      resultadoAd.textContent = texto;
      if (r.ja_cadastrado) {
        resultadoAd.textContent = t("{texto} — ATENÇÃO: já cadastrado como \"{nome}\".", { texto, nome: r.ja_cadastrado.nome });
        resultadoAd.style.color = "var(--md-sys-color-error)";
      } else {
        resultadoAd.style.color = "";
      }
    } catch (e) {
      resultadoAd.textContent = t("Não foi possível consultar o AD.");
      mostrarErro(e, t("buscar no AD"));
    }
  });

  // Marca visualmente os itens ao alternar.
  form.querySelectorAll(".perm-item input").forEach((inp) => {
    inp.addEventListener("change", () => inp.closest(".perm-item").classList.toggle("checked", inp.checked));
  });

  if (isEdit) form.prepend(secaoMfaUsuario(u));
  const grupos = isEdit && u.papel !== "admin" ? el("div", { class: "usuario-grupos-editor" }) : null;
  if (isEdit) form.prepend(el("section", { class: "card usuario-grupos-acesso" },
    el("strong", {}, t("Grupos de acesso")), grupos || el("p", { class: "muted" },
      t("O perfil Administrador tem acesso global. A atribuição de grupos está disponível para os demais perfis."))));

  dialog({
    title: isEdit ? t("Editar usuário: {nome}", { nome: u.nome }) : t("Novo usuário"),
    body: form,
    wide: true,
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Salvar"), variant: "filled", onClick: async (close) => {
        const fd = new FormData(form);
        const modulos = meta.modulos.map((m) => m.chave).filter((k) => fd.get(`mod_${k}`));
        // "ambos" vira a lista completa; a escolha única garante que NUNCA
        // fique sem inventário (os dois checkboxes antigos permitiam isso).
        const escolhaInv = fd.get("inventarios") || "ambos";
        const inventarios = escolhaInv === "ambos" ? ["ti", "impressora"] : [escolhaInv];
        const payload = {
          nome: fd.get("nome"),
          email: fd.get("email"),
          papel: fd.get("papel"),
          departamento_id: fd.get("departamento_id") ? Number(fd.get("departamento_id")) : null,
          planta_id: fd.get("planta_id") ? Number(fd.get("planta_id")) : null,
          ativo: true,
          chat_ia_ativo: Boolean(fd.get("chat_ia_ativo")),
          // Usuário de logon no AD. Preenchido = conta de rede (sem senha local).
          login_ad: (fd.get("login_ad") || "").trim() || null,
          permissoes: {
            inventarios,
            modulos,
            pode_escrever: Boolean(fd.get("pode_escrever")),
            pode_excluir: Boolean(fd.get("pode_excluir")),
            pode_acoes_agente: Boolean(fd.get("pode_acoes_agente")),
            permissoes_extra: usuario?.permissoes?.permissoes_extra || [],
          },
        };
        const senha = fd.get("senha");
        const contaDeRede = Boolean(payload.login_ad);

        if (!contaDeRede && !senha && !isEdit) {
          toast(t("Informe uma senha (conta local) ou busque o usuário no AD"));
          return;
        }
        try {
          // A senha entra no corpo **nos dois caminhos**.
          //
          // Antes ela só era anexada no cadastro novo: ao editar, o campo era
          // lido, o formulário aceitava, a tela dizia "Usuário salvo" — e a
          // senha nunca chegava ao servidor. Quem tentasse entrar recebia
          // "senha incorreta", sem nada estar quebrado.
          const corpo = senha ? { ...payload, senha } : payload;
          if (isEdit) await api.put(`/usuarios/${u.id}`, corpo);
          else await api.post("/usuarios", corpo);
          if (u.id === state.user?.id) ctx.atualizarChat();
          close();
          toast(t("Usuário salvo"));
          renderAdmin(document.getElementById("view"));
        } catch (e) { mostrarErro(e, isEdit ? t("salvar as alterações do usuário") : t("cadastrar o usuário")); }
      } },
    ],
  });
  if (grupos) void renderAcessoUsuario(u, grupos);
}

function secaoMfaUsuario(usuario) {
  const titulo = el("h4", {}, t("Verificação em duas etapas (MFA)"));
  if (usuario.id === state.user?.id) {
    return el("section", { class: "usuario-seguranca" }, titulo,
      el("p", { class: "muted" }, t("Se perdeu o acesso ao autenticador, peça a outro administrador para redefinir seu MFA nesta tela.")));
  }
  const redefinir = el("button", { type: "button", class: "btn outlined", onclick: () => {
    redefinir.hidden = true;
    confirmacao.hidden = false;
    cancelar.focus();
  } }, t("Redefinir MFA"));
  const cancelar = el("button", { type: "button", class: "btn text", onclick: () => {
    recolherConfirmacao();
    redefinir.focus();
  } }, t("Cancelar redefinição"));
  const confirmar = el("button", { type: "button", class: "btn danger", onclick: async () => {
    confirmar.disabled = cancelar.disabled = true;
    try {
      await api.request("POST", `/usuarios/${usuario.id}/mfa/redefinir`, { enfileirar: false });
      recolherConfirmacao();
      redefinir.focus();
      toast(t("MFA redefinido. O usuário deve cadastrar um autenticador no próximo login."));
    } catch (e) {
      mostrarErro(e, t("redefinir o MFA"));
    } finally {
      confirmar.disabled = cancelar.disabled = false;
    }
  } }, t("Confirmar redefinição do MFA"));
  const confirmacao = el("div", { class: "recado erro", hidden: true },
    el("p", {}, t("Redefinir o MFA de {nome} ({email})? As sessões serão encerradas. No próximo login, essa pessoa precisará cadastrar um autenticador.", { nome: usuario.nome, email: usuario.email })),
    el("div", { class: "row wrap" }, cancelar, confirmar));
  function recolherConfirmacao() {
    confirmacao.hidden = true;
    redefinir.hidden = false;
  }

  return el("section", { class: "usuario-seguranca" },
    el("div", { class: "row between wrap" }, titulo, redefinir), confirmacao);
}

async function abaUsuarios(root, contexto = {}) {
  const [usuarios, lookups, painel] = await Promise.all([
    api.get("/usuarios").catch(() => []),
    loadLookups(),
    contexto.painel ? Promise.resolve(contexto.painel) : api.get("/admin/painel").catch(() => null),
  ]);
  if (!root.isConnected) return;

  const contas = painel?.contas || {};
  const parados = new Set(painel?.parados || []);
  const diasSemAcesso = painel?.dias_sem_acesso || 30;
  const rotuloModulo = Object.fromEntries((meta.modulos || []).map((m) => [m.chave, tServidor(m.rotulo)]));
  // Nomes curtos, na ordem em que as pessoas reconhecem o acesso.
  const CURTO = { ativos: t("Ativos"), monitor: t("Monitor"), contratos: t("Contratos"), financeiro: t("Financeiro"),
    scanner: t("Leitura"), emprestimos: t("Empréstimos"), relatorios: t("Relatórios"), movimentacoes: t("Transferências"),
    manutencoes: t("Manutenções"), produtos: t("Consumíveis"), contagens: t("Contagens"), mapa: t("Mapa 3D"),
    software: t("Software"), descarte: t("Descarte"), seguranca: t("Segurança"), calendario: t("Calendário"),
    impressao: t("Impressão"), reporte: t("Avisos") };
  const ORDEM = Object.keys(CURTO);
  const PERFIS = [
    ["", t("Todos")], ["admin", t("Administradores")], ["ti", "TI"], ["auditor", t("Auditores")], ["leitor", t("Consulta")],
  ];
  const ROTULO_PERFIL = { admin: t("Administrador"), ti: "TI", auditor: t("Auditor"), leitor: t("Consulta") };
  const filtro = { perfil: "", semMfa: contexto.filtro === "sem-mfa", parados: false, termo: "" };

  const abas = el("div", { class: "vistas adm-abas", role: "tablist", "aria-label": t("Perfis") });
  const chipMfa = el("button", { type: "button", class: "rl-chip", onclick: () => { filtro.semMfa = !filtro.semMfa; desenhar(); } });
  const busca = el("input", { type: "search", placeholder: t("Nome ou login"), "aria-label": t("Buscar por nome ou login"),
    oninput: () => { filtro.termo = normalizarBuscaAdmin(busca.value); desenhar(); } });
  const tabela = el("div", { class: "tw adm-tabela" });
  const nota = el("p", { class: "muted adm-nota", html: icon("historico", 16) + " " + t("Toda mudança de perfil, planta ou módulo fica registrada na auditoria, com quem fez e o antes e depois.") });

  root.append(
    el("div", { class: "adm-filtros" }, abas, el("div", { class: "adm-filtros-dir" }, chipMfa,
      el("label", { class: "ativos-busca adm-busca" }, el("span", { html: icon("search", 18) }), busca))),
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

  function modulos(u) {
    const perms = u.permissoes_efetivas || {};
    const chips = [];
    if (u.papel === "admin") chips.push(el("span", { class: "adm-mod" }, t("Todos os módulos")));
    else {
      const chaves = [...(perms.modulos || [])].sort((x, y) => (ORDEM.indexOf(x) + 1 || 99) - (ORDEM.indexOf(y) + 1 || 99));
      const lista = chaves.map((m) => CURTO[m] || rotuloModulo[m] || m);
      chips.push(...lista.slice(0, 3).map((m, i) => el("span", { class: "adm-mod", title: rotuloModulo[chaves[i]] || m }, m)));
      if (lista.length > 3) chips.push(el("span", { class: "adm-mod mais", title: chaves.slice(3).map((k) => rotuloModulo[k] || k).join(", ") }, `+${lista.length - 3}`));
      if (!lista.length) chips.push(el("span", { class: "muted" }, t("nenhum")));
    }
    if (u.chat_ia_ativo === false) chips.push(el("span", { class: "adm-mod bloq" }, t("IA bloqueada")));
    return el("div", { class: "adm-mods" }, ...chips);
  }

  function menuConta(ancora, u) {
    document.querySelector(".rl-menu")?.remove();
    const opcoes = [
      [t("Editar"), "edit", () => abrirUsuario(u, lookups)],
      u.papel !== "admin" ? [t("Grupos de acesso"), "cadastros", () => abrirAcessoUsuario(u)] : null,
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
    const planta = (lookups.plantas || []).find((p) => p.id === u.planta_id);
    const parado = parados.has(u.id);
    return el("tr", { class: u.ativo ? null : "adm-inativo" },
      el("td", {}, el("div", { class: "pes" }, el("span", { class: "a" }, iniciais(u.nome)),
        el("div", { class: "pt", title: `${u.nome} · ${u.email}` }, el("b", {}, u.nome), el("span", {}, login(u))))),
      el("td", {}, el("span", { class: `bd adm-perfil ${u.papel}` }, ROTULO_PERFIL[u.papel] || u.papel),
        u.ativo ? null : el("span", { class: "bd b-cinza", style: "margin-left:6px" }, t("Inativa"))),
      el("td", {}, planta?.nome || u.planta_sigla || t("Todas")),
      el("td", {}, modulos(u)),
      el("td", {}, c.mfa_ativo
        ? el("span", { class: "adm-mfa ok", html: icon("shield", 16) + " " + t("Ativado") })
        : el("span", { class: "adm-mfa nao", html: icon("shield", 16) + " " + t("Sem MFA") })),
      el("td", { class: parado ? "aviso" : null, title: c.ultimo_acesso_em ? new Date(c.ultimo_acesso_em).toLocaleString(LOCALE) : null },
        quando(c.ultimo_acesso_em)),
      el("td", { class: "adm-acao" }, el("button", { type: "button", class: "iconbtn", "aria-label": t("Ações para {nome}", { nome: u.nome }),
        "aria-haspopup": "menu", html: icon("dotsV", 20), onclick: (e) => menuConta(e.currentTarget, u) })));
  }

  function desenhar() {
    abas.replaceChildren(...PERFIS.map(([papel, rotulo]) => {
      const n = usuarios.filter((u) => !papel || u.papel === papel).length;
      if (papel && !n) return null;
      return el("button", { type: "button", role: "tab", class: filtro.perfil === papel ? "on" : null,
        "aria-selected": String(filtro.perfil === papel), onclick: () => { filtro.perfil = papel; desenhar(); } },
      rotulo, el("em", {}, String(n)));
    }).filter(Boolean));
    const nMfa = usuarios.filter(semMfa).length;
    chipMfa.className = `rl-chip${filtro.semMfa ? " ativo" : ""}`;
    chipMfa.innerHTML = filtro.semMfa ? `${t("Sem MFA")} ${icon("close", 14)}` : `${icon("plus", 15)} ${t("Sem MFA")}${nMfa ? ` · ${nMfa}` : ""}`;
    chipMfa.setAttribute("aria-pressed", String(filtro.semMfa));

    const lista = usuarios.filter((u) => (!filtro.perfil || u.papel === filtro.perfil)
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
        el("thead", {}, el("tr", {}, ...[t("Usuário"), t("Perfil"), t("Plantas"), t("Módulos"), "MFA", t("Último acesso"), ""].map((r) =>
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
          <option value="ti" ${d.dominio === "ti" ? "selected" : ""}>TI</option>
          <option value="impressora" ${d.dominio === "impressora" ? "selected" : ""}>${t("Impressoras")}</option>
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
  const dominio = el("select", {}, el("option", { value: "" }, t("Ambos")), el("option", { value: "ti" }, "TI"), el("option", { value: "impressora" }, t("Impressoras")));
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
    ["usuarios", t("Usuários e permissões"), "user", t("Contas, perfis, permissões e verificação em duas etapas."), abaUsuarios, "pessoas acesso login papel senha mfa"],
    ["grupos-acesso", t("Grupos de acesso"), "cadastros", t("Regras reutilizáveis com escopo por planta."), renderGruposAcesso, "grupo perfil delegar acesso efetivo"],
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
  const pedida = params.get("aba") === "ollama" ? "agente-ia"
    : params.get("aba") || SECAO_ANTIGA[params.get("secao")] || "usuarios";
  const atual = OPCOES_ADMIN.find((o) => o.opcao[0] === pedida) || OPCOES_ADMIN[0];
  const [chave, rotulo, , descricao, render] = atual.opcao;

  const [painel] = await Promise.all([
    api.get("/admin/painel").catch(() => null),
    chave === "usuarios" ? api.get("/admin/metadados").then((m) => { meta = m; }).catch(() => {}) : null,
  ]);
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
  if (painel?.saude?.ad?.ativo) {
    const b = el("button", { type: "button", class: "btn outline", html: icon("refresh", 18) + " " + t("Sincronizar com AD") });
    b.addEventListener("click", () => sincronizarAd(b));
    acoes.push(b);
  }
  acoes.push(el("button", { type: "button", class: "btn filled", html: icon("add", 18) + " " + t("Novo usuário"),
    onclick: async () => {
      if (!meta.modulos.length) meta = await api.get("/admin/metadados").catch(() => meta);
      abrirUsuario(null, await loadLookups());
    } }));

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
  if (chave !== "usuarios") {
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
    if (chave === "usuarios") await abaUsuarios(alvo, { painel, filtro: params.get("filtro") });
    else await render(alvo);
  } finally {
    carregando.remove();
  }
}
