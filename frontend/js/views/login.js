/**
 * Tela de login — em etapas.
 *
 * O servidor decide o que ainda falta e devolve em `acao_requerida`. A tela não
 * adivinha: ela mostra a etapa que o servidor pediu. Isso mantém a regra num
 * lugar só (o backend) e evita a tela liberar algo que o servidor vai recusar.
 *
 * As etapas possíveis, nesta ordem:
 *
 * 1. **senha** — sempre
 * 2. **código** — quando o MFA já está cadastrado
 * 3. **troca de senha** — quando a senha foi definida pelo administrador
 * 4. **cadastro do MFA** — quando a conta é nova
 *
 * @module views/login
 */
import { state } from "../state.js";
import { api } from "../api.js";
import { el, icon, toast, mostrarErro } from "../ui.js";
import { erroDeResposta } from "../erros.js";

export function renderLogin(root, avisoInicial) {
  document.title = "Entrar — Nexus";
  root.innerHTML = "";

  const credenciais = { identificador: "", senha: "" };
  let desafioMfa = "";

  const miolo = el("div");
  const card = el("div", { class: "login-card card elevated" },
    el("div", { class: "login-logo" },
      el("span", { class: "nexus-marca-icone", "aria-hidden": "true" }),
      el("h2", {}, "Nexus"),
      el("p", { class: "muted" }, "Inventário de TI e Impressoras")),
    miolo,
  );
  root.append(card);

  // -------------------------------------------------------------------------
  function mostrarSenha(aviso) {
    miolo.innerHTML = "";
    const identificador = el("input", { id: "login-email", type: "text",
      autocomplete: "username", autocapitalize: "none", spellcheck: "false",
      required: "", value: credenciais.identificador });
    const senha = el("input", { id: "login-senha", type: "password",
      autocomplete: "current-password", required: "" });
    const botao = el("button", { class: "btn filled", type: "submit", style: "width:100%" }, "Entrar");

    const form = el("form", {},
      el("div", { class: "field" }, el("label", { for: "login-email" }, "E-mail ou usuário de rede"), identificador),
      el("div", { class: "field" }, el("label", { for: "login-senha" }, "Senha"), senha),
      aviso ? el("div", { class: "recado info" }, aviso) : null,
      botao,
    );
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      credenciais.identificador = identificador.value.trim();
      credenciais.senha = senha.value;
      botao.disabled = true;
      botao.textContent = "Entrando…";
      await tentar();
      botao.disabled = false;
      botao.textContent = "Entrar";
    });

    miolo.append(form);
    setTimeout(() => (credenciais.identificador ? senha : identificador).focus(), 60);
  }

  // -------------------------------------------------------------------------
  function mostrarCodigo() {
    miolo.innerHTML = "";
    const codigo = el("input", { id: "login-codigo",
      autocomplete: "one-time-code", maxlength: "10",
      style: "font-size:22px;letter-spacing:6px;text-align:center", required: "" });
    const botao = el("button", { class: "btn filled", type: "submit", style: "width:100%" }, "Confirmar");
    const voltar = el("button", { class: "btn text", style: "width:100%;margin-top:6px", type: "button",
      onclick: () => {
        desafioMfa = "";
        credenciais.senha = "";
        mostrarSenha("Entre novamente para reiniciar.");
      } }, "Voltar");

    const form = el("form", {},
      el("p", { class: "muted", style: "margin:0 0 12px" },
        "Abra o aplicativo autenticador e informe o código de 6 dígitos."),
      el("div", { class: "field" }, el("label", { for: "login-codigo" }, "Código"), codigo),
      el("div", { class: "field" }, el("span", { class: "dica" },
        "Perdeu o celular? Use um dos códigos de recuperação que você guardou — "
        + "eles também entram aqui.")),
      botao,
    );
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      codigo.value = codigo.value.trim();
      if (!codigo.reportValidity()) return;
      botao.disabled = voltar.disabled = true;
      botao.textContent = "Verificando…";
      await tentar(codigo.value);
      botao.disabled = voltar.disabled = false;
      botao.textContent = "Confirmar";
    });

    miolo.append(form, voltar);
    setTimeout(() => codigo.focus(), 60);
  }

  // -------------------------------------------------------------------------
  /** Troca obrigatória: a senha atual é a que o administrador definiu. */
  function mostrarTrocaSenha() {
    miolo.innerHTML = "";
    const atual = el("input", { type: "password", value: credenciais.senha, required: "" });
    const nova = el("input", { type: "password", autocomplete: "new-password", required: "" });
    const confirma = el("input", { type: "password", autocomplete: "new-password", required: "" });
    const botao = el("button", { class: "btn filled", type: "submit", style: "width:100%" }, "Definir nova senha");

    const form = el("form", {},
      el("div", { class: "recado info" },
        el("b", {}, "Primeiro acesso."),
        " Sua senha foi definida pelo administrador — escolha uma senha sua para continuar."),
      el("div", { class: "field" }, el("label", {}, "Senha atual"), atual),
      el("div", { class: "field" }, el("label", {}, "Nova senha"), nova,
        el("span", { class: "dica" }, "Pelo menos 8 caracteres, com letras e números.")),
      el("div", { class: "field" }, el("label", {}, "Repita a nova senha"), confirma),
      botao,
    );

    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      if (nova.value !== confirma.value) {
        mostrarErro(new Error("A confirmação não confere com a senha nova."));
        return;
      }
      botao.disabled = true;
      botao.textContent = "Salvando…";
      try {
        await api.post("/auth/trocar-senha", {
          senha_atual: atual.value,
          senha_nova: nova.value,
          confirmacao: confirma.value,
        });
        // A senha mudou: guardamos para o próximo login e seguimos.
        credenciais.senha = nova.value;
        toast("Senha alterada");
        state.logout();
        if (await tentar() === false) mostrarSenha("Entre novamente com a nova senha.");
      } catch (e) {
        mostrarErro(e);
        botao.disabled = false;
        botao.textContent = "Definir nova senha";
      }
    });

    miolo.append(
      el("p", { class: "muted", style: "margin:0 0 12px;font-size:13px" },
        `Entrando como ${credenciais.identificador}`),
      form,
    );
    setTimeout(() => nova.focus(), 60);
  }

  // -------------------------------------------------------------------------
  async function tentar(codigo) {
    try {
      const confirmar = Boolean(codigo && desafioMfa);
      const body = confirmar ? JSON.stringify({ desafio: desafioMfa, codigo })
        : new URLSearchParams({ username: credenciais.identificador, password: credenciais.senha });
      if (codigo && !confirmar) body.set("codigo", codigo);
      const res = await fetch(confirmar ? "/api/v1/auth/login/mfa" : "/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": confirmar ? "application/json" : "application/x-www-form-urlencoded" },
        body,
      });
      const data = await res.json().catch(() => ({}));

      // O servidor avisa que falta o código — sinal próprio, distinto de
      // "senha errada". Sem essa distinção a tela não saberia qual mostrar.
      if (res.status === 401 && data.detail === "mfa_necessario") {
        desafioMfa = res.headers.get("X-Nexus-Desafio-MFA") || "";
        if (desafioMfa) credenciais.senha = "";
        mostrarCodigo();
        return;
      }
      if (confirmar && res.status === 401 && data.detail === "desafio_mfa_invalido") {
        desafioMfa = "";
        mostrarSenha("Esta confirmação expirou ou já foi usada. Digite sua senha para tentar novamente.");
        return;
      }
      if (!res.ok) throw erroDeResposta(res.status, data);

      desafioMfa = "";
      state.setAuth(data);

      if (data.acao_requerida === "trocar_senha") { mostrarTrocaSenha(); return; }
      credenciais.senha = "";
      if (data.acao_requerida === "cadastrar_mfa") { irParaCadastroDoMfa(); return; }
      entrarNoSistema();
    } catch (err) {
      mostrarErro(err);
      return false;
    }
  }

  function irParaCadastroDoMfa() {
    location.hash = "#/seguranca";
    location.reload();
  }

  function entrarNoSistema() {
    location.hash = "#/selecao";
    location.reload();
  }

  mostrarSenha(avisoInicial);
}
