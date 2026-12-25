/**
 * Administração → Autenticação (AD/LDAP).
 * Permite configurar servidor, conta de serviço e o filtro de busca pela
 * própria interface, com teste antes de ativar.
 *
 * O AD aqui é usado para AUTENTICAR (conferir a senha de rede) e para BUSCAR
 * o nome da pessoa no cadastro. Quem pode entrar é decidido no cadastro de
 * usuário, feito pelo administrador — grupo do AD não libera acesso.
 * @module views/admin_auth
 */
import { api } from "../api.js";
import { el, icon, toast, dialog, mostrarErro } from "../ui.js";
import { plural, t, tServidor } from "../idioma.js";

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

/**
 * Uma opção de ligar/desligar, como LINHA própria.
 *
 * Os interruptores ficavam soltos dentro da grade de campos, misturados com os
 * inputs de texto — a leitura virava uma sequência irregular e o mais
 * importante (ativar o AD) parecia só mais um campo entre vários.
 */
function opcao(nome, titulo, dica, marcado) {
  return `
    <label class="opcao">
      <input type="checkbox" name="${nome}" ${marcado ? "checked" : ""}>
      <span class="opcao-texto">
        <span class="opcao-titulo">${esc(titulo)}</span>
        ${dica ? `<span class="opcao-dica">${dica}</span>` : ""}
      </span>
    </label>`;
}

export async function renderAuth(root) {
  const cfg = await api.get("/admin/config").catch((e) => { mostrarErro(e); return {}; });
  const semTls = cfg.ldap_tls === false && cfg.ldap_permitir_sem_tls === true;

  root.innerHTML = "";
  root.append(el("div", { class: "card" },
    el("div", { class: "section-title", style: "margin:0" }, t("Autenticação via Active Directory (LDAP)")),
    el("div", { class: "muted", style: "font-size:13px" },
      t("O AD confirma quem é a pessoa (a senha de rede). Quem entra no sistema, e com qual perfil, é definido no cadastro de usuário. O administrador local (root) continua entrando pela senha do sistema, sem depender do AD — é a sua rota de emergência.")),
  ));

  const form = el("form", {}, );
  form.innerHTML = `    <div class="form-section">
      <div class="row between" style="flex-wrap:wrap;gap:10px;margin-bottom:4px">
        <h4 style="margin:0">${t("Situação")}</h4>
        <span class="badge ${cfg.ldap_ativo ? "ok" : "aviso"}" id="ad-situacao">
          ${cfg.ldap_ativo ? t("Ativado") : t("Desativado")}
        </span>
      </div>
      <p class="muted" style="margin:0 0 12px;font-size:13px">
        ${t("Enquanto estiver desativado, o login pelo AD fica indisponível e apenas o administrador local entra no sistema.")}
      </p>
      <div class="opcoes">
        ${opcao("ldap_ativo", t("Ativar login via AD"),
          t("Ligue somente depois de preencher os dados abaixo e o teste de conexão passar."),
          cfg.ldap_ativo)}
      </div>
    </div>

    <div class="form-section"><h4>${t("Conexão com o servidor")}</h4>
      <div class="form-grid">
        <div class="field"><label>${t("Servidor *")}</label><input name="ldap_servidor" value="${esc(cfg.ldap_servidor)}" placeholder="dc01.empresa.local"></div>
        <div class="field"><label for="ad-porta">${t("Porta")}</label>
          <input id="ad-porta" type="number" name="ldap_porta" min="1" max="65535" value="${cfg.ldap_porta ?? (semTls ? 389 : 636)}">
        </div>
        <div class="field span-2">
          <label for="ad-transporte">${t("Segurança da conexão")}</label>
          <select id="ad-transporte" name="ldap_transporte" aria-describedby="ad-dica-tls ad-dica-sem-tls">
            <option value="ldaps" ${semTls ? "" : "selected"}>${t("LDAPS (com TLS)")}</option>
            <option value="ldap" ${semTls ? "selected" : ""}>${t("LDAP sem TLS")}</option>
          </select>
          <span id="ad-dica-tls" class="hint" ${semTls ? "hidden" : ""}>
            ${t("Porta padrão 636. Use o nome DNS que consta no certificado do AD. Para uma CA interna, configure o PEM no servidor do Nexus.")}
          </span>
          <span id="ad-dica-sem-tls" class="hint text-error" ${semTls ? "" : "hidden"}>
            ${t("Porta padrão 389. Neste modo, a senha da conta de serviço e a senha de rede digitada no login trafegam sem criptografia até o AD.")}
          </span>
        </div>
      </div>
      ${(cfg.ldap_tls === false && !semTls) || cfg.ldap_ignorar_certificado
        ? `<p class="muted">${t("A configuração anterior precisa ser atualizada. Selecione o modo de conexão, confira o servidor e a porta e teste.")}</p>`
        : ""}
    </div>

    <div class="form-section"><h4>${t("Base e conta de serviço")}</h4>
      <p class="muted" style="margin:0 0 12px;font-size:13px">
        ${t("A conta de serviço é usada para consultar o diretório. Ela só precisa de permissão de {leitura} — não é uma conta de administrador do domínio.", { leitura: `<b>${t("leitura")}</b>` })}
      </p>
      <div class="form-grid">
        <div class="field span-2"><label>${t("Base DN *")}</label><input name="ldap_base_dn" value="${esc(cfg.ldap_base_dn)}" placeholder="DC=empresa,DC=local"></div>
        <div class="field"><label>${t("Conta de serviço *")}</label><input name="ldap_bind_dn" value="${esc(cfg.ldap_bind_dn)}" placeholder="svc_patrimonio@empresa.local"></div>
        <div class="field"><label>${t("Senha da conta de serviço")}</label>
          <input type="password" name="ldap_bind_senha" placeholder="${cfg.ldap_bind_senha_definida ? t("(definida — deixe vazio para manter)") : t("informe a senha")}">
          <span class="hint">${cfg.ldap_bind_senha_definida ? (cfg.ldap_bind_senha_cifrada ? t("Guardada cifrada no banco.") : t("Atenção: guardada sem cifra.")) : t("Ainda não definida.")}</span>
        </div>
      </div>
    </div>

    <div class="form-section"><h4>${t("Busca no diretório")}</h4>
      <p class="muted" style="margin:0 0 12px;font-size:13px">
        ${t("Com o AD ligado, a tela de {cadastro} ganha uma busca: você digita o usuário de rede (ex.: {codigo}) e o nome completo vem preenchido do diretório.", { cadastro: `<b>${t("cadastro de usuário")}</b>`, codigo: "<code>20110030</code>" })}
      </p>
      <div class="form-grid">
        <div class="field span-2"><label>${t("Filtro de busca do usuário")}</label>
          <input name="ldap_filtro_usuario" value="${esc(cfg.ldap_filtro_usuario || "(sAMAccountName={usuario})")}">
          <span class="hint">${t("Use {codigo} onde o login digitado deve entrar. Para UPN: {codigo2}.", { codigo: "<code>{usuario}</code>", codigo2: "<code>(userPrincipalName={usuario})</code>" })}</span></div>
      </div>
    </div>

    <div class="form-section"><h4>${t("Quem pode entrar no sistema")}</h4>
      <div class="avisos">
        <div class="aviso-linha">
          <span class="aviso-icone">${icon("lock", 18)}</span>
          <span>
            ${t("{destaque} Ele só confirma a identidade — a senha de rede. Quem entra, e com qual perfil, é definido no {cadastro}, feito por você.", { destaque: `<b>${t("O AD não libera mais o acesso.")}</b>`, cadastro: `<b>${t("cadastro de usuário")}</b>` })}
          </span>
        </div>
        <div class="aviso-linha">
          <span class="aviso-icone">${icon("user", 18)}</span>
          <span>
            ${t("Alguém com usuário e senha de rede válidos, mas {sem}, recebe a mensagem de que ainda não tem acesso — e nada é criado automaticamente.", { sem: `<b>${t("sem cadastro aqui")}</b>` })}
          </span>
        </div>
        <div class="aviso-linha">
          <span class="aviso-icone">${icon("check", 18)}</span>
          <span>
            ${t("O administrador local (root) continua entrando pela senha do sistema, sem depender do AD — é a sua rota de emergência.")}
          </span>
        </div>
      </div>
    </div>`;

  const resultadoBox = el("div");
  const transporte = form.elements.ldap_transporte;
  const porta = form.elements.ldap_porta;
  const dicaTls = form.querySelector("#ad-dica-tls");
  const dicaSemTls = form.querySelector("#ad-dica-sem-tls");
  const transporteSalvo = el("span");
  transporte.addEventListener("change", () => {
    const tls = transporte.value === "ldaps";
    if (!porta.value || Number(porta.value) === (tls ? 389 : 636)) porta.value = tls ? 636 : 389;
    dicaTls.hidden = !tls;
    dicaSemTls.hidden = tls;
  });

  function atualizarDiagnostico(tls, permitido, ignorarCertificado, caPrivada) {
    transporteSalvo.textContent = ignorarCertificado || (!tls && !permitido) ? t("Configuração pendente")
      : tls ? (caPrivada ? t("LDAPS · CA privada configurada") : t("LDAPS · CAs do sistema"))
        : t("LDAP sem TLS");
  }
  let caPrivada = false;

  // O distintivo de situação acompanha o interruptor enquanto se edita — assim
  // dá para ver o efeito antes mesmo de salvar.
  const interruptorAd = form.querySelector('[name="ldap_ativo"]');
  const distintivo = form.querySelector("#ad-situacao");
  interruptorAd?.addEventListener("change", () => {
    const ligado = interruptorAd.checked;
    distintivo.textContent = ligado ? t("Ativado") : t("Desativado");
    distintivo.className = `badge ${ligado ? "ok" : "aviso"}`;
  });

  async function salvar() {
    const fd = new FormData(form);
    const payload = {
      ldap_ativo: Boolean(fd.get("ldap_ativo")),
      ldap_servidor: fd.get("ldap_servidor") || null,
      ldap_porta: Number(fd.get("ldap_porta")) || (transporte.value === "ldaps" ? 636 : 389),
      ldap_tls: transporte.value === "ldaps",
      ldap_permitir_sem_tls: transporte.value === "ldap",
      ldap_ignorar_certificado: false,
      ldap_base_dn: fd.get("ldap_base_dn") || null,
      ldap_bind_dn: fd.get("ldap_bind_dn") || null,
      ldap_filtro_usuario: fd.get("ldap_filtro_usuario") || "(sAMAccountName={usuario})",
    };
    const senha = fd.get("ldap_bind_senha");
    if (senha) payload.ldap_bind_senha = senha;
    const salva = await api.put("/admin/config", payload);
    atualizarDiagnostico(salva.ldap_tls, salva.ldap_permitir_sem_tls, salva.ldap_ignorar_certificado, caPrivada);
    toast(t("Configuração salva"));
  }

  root.append(el("div", { class: "card" }, form,
    el("div", { class: "row", style: "gap:10px;margin-top:8px" },
      el("button", { class: "btn filled", type: "button", onclick: async () => {
        try { await salvar(); } catch (e) { mostrarErro(e); }
      }, html: icon("check", 18) + " " + t("Salvar") }),
      el("button", { class: "btn outlined", type: "button", onclick: async () => {
        try {
          await salvar();
          const r = await api.post("/admin/config/testar-ldap");
          resultadoBox.innerHTML = "";
          resultadoBox.append(el("p", { style: `font-weight:600;color:${r.ok ? "var(--cor-ok)" : "var(--md-sys-color-error)"}` }, (r.ok ? "✓ " : "✗ ") + tServidor(r.mensagem)));
        } catch (e) { mostrarErro(e); }
      }, html: icon("server", 18) + " " + t("Testar conexão") }),
      el("button", { class: "btn tonal", type: "button", onclick: () => testarLogin(resultadoBox), html: icon("user", 18) + " " + t("Testar login de usuário") }),
    ),
    resultadoBox,
  ));

  // Diagnóstico
  const diag = await api.get("/admin/config/diagnostico").catch(() => null);
  if (diag) {
    caPrivada = diag.ca_privada_configurada;
    atualizarDiagnostico(diag.tls, diag.permitir_sem_tls, diag.ignorar_certificado, caPrivada);
    root.append(el("div", { class: "card" },
      el("div", { class: "section-title", style: "margin:0 0 10px" }, t("Diagnóstico")),
      ...[
        [t("Login via AD"), diag.ldap_ativo ? t("ativado") : t("desativado")],
        [t("Conexão com o AD"), transporteSalvo],
        [t("Administrador local (não depende do AD)"), tServidor(diag.admin_local)],
        [t("Senha da conta de serviço guardada"), diag.senha_servico_guardada ? (diag.senha_servico_decifravel ? t("sim (cifrada)") : t("sim, mas não foi possível decifrar")) : t("não")],
        [t("Quem libera o acesso"), t("o cadastro de usuário (o AD não libera)")],
        [t("Assinatura do QR"), diag.qr_exigir_assinatura ? t("exigida") : t("opcional (etiquetas antigas continuam válidas)")],
        [t("Segredos de QR aceitos"), String(diag.segredos_qr_aceitos)],
        [t("Pasta de backups"), diag.pasta_backups],
      ].map(([k, v]) => el("div", { class: "row between", style: "border-bottom:1px solid var(--md-sys-color-outline-variant);padding:9px 0" },
        el("span", { class: "muted" }, k), v)),
    ));
  }
}

function testarLogin(resultadoBox) {
  const usuario = el("input", { placeholder: t("login ou usuario@empresa.com") });
  const senha = el("input", { type: "password" });
  dialog({
    title: t("Testar login de um usuário"),
    body: el("div", {},
      el("p", { class: "muted" }, t("Valida a senha no AD e informa se esta pessoa já tem cadastro no sistema. Nada é gravado.")),
      el("div", { class: "field" }, el("label", {}, t("Usuário")), usuario),
      el("div", { class: "field" }, el("label", {}, t("Senha")), senha),
    ),
    actions: [
      { label: t("Fechar"), variant: "text" },
      { label: t("Testar"), variant: "filled", onClick: async (close) => {
        try {
          const r = await api.post("/admin/config/testar-login", { usuario: usuario.value, senha: senha.value });
          close();
          resultadoBox.innerHTML = "";
          resultadoBox.append(
            el("p", { style: `font-weight:600;color:${r.ok ? "var(--cor-ok)" : "var(--md-sys-color-error)"}` }, (r.ok ? "✓ " : "✗ ") + tServidor(r.mensagem)),
            r.nome ? el("p", { class: "muted" }, `${r.nome} · ${r.email || ""}`) : null,
                        r.grupos && r.grupos.length ? el("details", {}, el("summary", { class: "muted" }, plural(r.grupos.length, "{n} grupo no diretório", "{n} grupos no diretório")), el("div", { class: "mono" }, r.grupos.join("\n"))) : null,
          );
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
}
