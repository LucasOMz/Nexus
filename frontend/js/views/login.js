/**
 * Tela de login — em etapas.
 *
 * O servidor decide o que ainda falta e devolve em `acao_requerida`. A tela não
 * adivinha: ela mostra a etapa que o servidor pediu. Isso mantém a regra num
 * lugar só (o backend) e evita a tela liberar algo que o servidor vai recusar.
 *
 * As etapas possíveis, nesta ordem:
 *
 * 1. **senha** — sempre ("Manter conectado" decide se a sessão dura 12 horas
 *    ou o prazo normal; quem decide é o servidor)
 * 2. **código** — quando o MFA já está cadastrado
 * 3. **troca de senha** — quando a senha foi definida pelo administrador
 * 4. **cadastro do MFA** — quando a conta é nova
 *
 * Não há "Esqueci a senha": a senha é a da rede. Quem a esqueceu troca no
 * domínio (AD) e a senha nova vale no próximo login.
 *
 * @module views/login
 */
import { state } from "../state.js";
import { api } from "../api.js";
import { el, icon, toast, mostrarErro } from "../ui.js";
import { erroDeResposta } from "../erros.js";

const CHAVE_MANTER = "nexus.manterConectado";

const ic = (nome, tamanho = 18) => el("span", { class: "lg-ic", html: icon(nome, tamanho) });

/** Campo com ícone à esquerda (e, na senha, o botão de mostrar). */
function campo(id, rotulo, entrada, nomeIcone, extra = null) {
  return el("div", { class: "field lg-campo" },
    el("label", { for: id }, rotulo),
    el("div", { class: "lg-entrada" }, ic(nomeIcone), entrada, extra));
}

function botaoOlho(entrada) {
  const b = el("button", { type: "button", class: "lg-olho", "aria-label": "Mostrar senha", title: "Mostrar senha", html: icon("olho", 18) });
  b.addEventListener("click", () => {
    const mostrar = entrada.type === "password";
    entrada.type = mostrar ? "text" : "password";
    b.innerHTML = icon(mostrar ? "olhoFechado" : "olho", 18);
    b.setAttribute("aria-label", mostrar ? "Esconder senha" : "Mostrar senha");
    b.title = b.getAttribute("aria-label");
    entrada.focus();
  });
  return b;
}

export function renderLogin(root, avisoInicial) {
  document.title = "Entrar — Nexus";
  root.innerHTML = "";
  root.classList.add("lg-raiz");

  const credenciais = { identificador: "", senha: "" };
  let desafioMfa = "";
  let tela = { ad_ativo: true, mfa_administrador: false, versao: "", ambiente: "" };

  const rodape = el("p", { class: "lg-rodape" });
  const frase = el("p", { class: "lg-frase" });
  const miolo = el("div", { class: "lg-miolo" });

  root.append(
    el("section", { class: "lg-marca", "aria-hidden": "true" },
      el("div", { class: "lg-logo" }, el("span", { class: "nexus-marca-icone" }), "Nexus"),
      el("div", { class: "lg-chamada" },
        el("h1", {}, "Cada equipamento da empresa, no lugar certo e com dono."),
        el("p", {}, "Inventário de TI e impressoras com conferência por QR, monitoramento em tempo real e o custo de cada ativo à vista."),
        el("ul", { class: "lg-recursos" },
          el("li", {}, ic("qr", 20), "Conferência de salas pelo celular"),
          el("li", {}, ic("print", 20), "Toner e falhas das impressoras antes do chamado"),
          el("li", {}, ic("shield", 20), "Acesso por perfil, planta e módulo, com auditoria")),
        frase),
      rodape),
    el("main", { class: "lg-lado" },
      el("div", { class: "lg-logo lg-logo-celular" }, el("span", { class: "nexus-marca-icone" }), "Nexus"),
      miolo),
  );

  // Versão, ambiente e o que esta instalação oferece. Sem resposta, a tela
  // funciona do mesmo jeito: são só detalhes.
  const pronto = fetch("/api/v1/auth/tela-login", { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : null))
    .then((d) => {
      if (!d) return;
      tela = d;
      rodape.textContent = [`v${d.versao}`, `ambiente de ${d.ambiente}`, d.empresa].filter(Boolean).join(" · ");
      if (d.frase) frase.textContent = d.frase;
    })
    .catch(() => {});

  function cabecalho(titulo, sub) {
    return [el("h2", { class: "lg-titulo" }, titulo), sub ? el("p", { class: "lg-sub" }, sub) : null];
  }

  // -------------------------------------------------------------------------
  function mostrarSenha(aviso) {
    const identificador = el("input", { id: "login-email", type: "text",
      autocomplete: "username", autocapitalize: "none", spellcheck: "false",
      required: "", value: credenciais.identificador, placeholder: tela.ad_ativo ? "nome.sobrenome" : "voce@empresa.com" });
    const senha = el("input", { id: "login-senha", type: "password",
      autocomplete: "current-password", required: "" });
    const manter = el("input", { type: "checkbox", id: "login-manter" });
    manter.checked = localStorage.getItem(CHAVE_MANTER) !== "0";
    const botao = el("button", { class: "btn filled lg-botao", type: "submit" }, "Entrar");
    const nota = el("p", { class: "lg-nota" }, ic("shield", 15),
      "Contas de administrador pedem o código do aplicativo autenticador no próximo passo.");
    nota.hidden = !tela.mfa_administrador;

    const form = el("form", { class: "lg-form" },
      ...cabecalho("Entrar no Nexus", tela.ad_ativo ? "Use seu usuário de rede ou e-mail" : "Use seu e-mail"),
      aviso ? el("div", { class: "recado info" }, aviso) : null,
      campo("login-email", tela.ad_ativo ? "Usuário ou e-mail" : "E-mail", identificador, "user"),
      campo("login-senha", "Senha", senha, "cadeado", botaoOlho(senha)),
      el("div", { class: "lg-linha" },
        el("label", { class: "lg-manter", for: "login-manter" }, manter,
          el("span", {}, "Manter conectado neste computador"))),
      botao,
      nota,
    );
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      credenciais.identificador = identificador.value.trim();
      credenciais.senha = senha.value;
      credenciais.manter = manter.checked;
      localStorage.setItem(CHAVE_MANTER, manter.checked ? "1" : "0");
      botao.disabled = true;
      botao.textContent = "Entrando…";
      await tentar();
      botao.disabled = false;
      botao.textContent = "Entrar";
    });

    miolo.replaceChildren(form);
    setTimeout(() => (credenciais.identificador ? senha : identificador).focus(), 60);
  }

  // -------------------------------------------------------------------------
  function mostrarCodigo() {
    const codigo = el("input", { id: "login-codigo", class: "lg-codigo", inputmode: "numeric",
      autocomplete: "one-time-code", maxlength: "10", required: "" });
    const botao = el("button", { class: "btn filled lg-botao", type: "submit" }, "Confirmar");
    const voltar = el("button", { class: "btn text lg-voltar", type: "button",
      onclick: () => {
        desafioMfa = "";
        credenciais.senha = "";
        mostrarSenha("Entre novamente para reiniciar.");
      } }, "Voltar");

    const form = el("form", { class: "lg-form" },
      ...cabecalho("Verificação em duas etapas", "Abra o aplicativo autenticador e informe o código de 6 dígitos."),
      el("div", { class: "field" }, el("label", { for: "login-codigo" }, "Código"), codigo),
      el("p", { class: "lg-nota" },
        "Perdeu o celular? Use um dos códigos de recuperação que você guardou — eles também entram aqui."),
      botao, voltar,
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

    miolo.replaceChildren(form);
    setTimeout(() => codigo.focus(), 60);
  }

  // -------------------------------------------------------------------------
  /** Troca obrigatória: a senha atual é a que o administrador definiu. */
  function mostrarTrocaSenha() {
    const atual = el("input", { type: "password", value: credenciais.senha, required: "" });
    const nova = el("input", { id: "troca-nova", type: "password", autocomplete: "new-password", required: "" });
    const confirma = el("input", { id: "troca-confirma", type: "password", autocomplete: "new-password", required: "" });
    const botao = el("button", { class: "btn filled lg-botao", type: "submit" }, "Definir nova senha");

    const form = el("form", { class: "lg-form" },
      ...cabecalho("Escolha sua senha", `Entrando como ${credenciais.identificador}`),
      el("div", { class: "recado info" },
        el("b", {}, "Primeiro acesso."),
        " Sua senha foi definida pelo administrador — escolha uma senha sua para continuar."),
      el("div", { class: "field" }, el("label", {}, "Senha atual"), atual),
      campo("troca-nova", "Nova senha", nova, "cadeado", botaoOlho(nova)),
      el("span", { class: "dica lg-dica" }, "Pelo menos 8 caracteres, com letras e números."),
      campo("troca-confirma", "Repita a nova senha", confirma, "cadeado"),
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

    miolo.replaceChildren(form);
    setTimeout(() => nova.focus(), 60);
  }

  // -------------------------------------------------------------------------
  async function tentar(codigo) {
    try {
      const confirmar = Boolean(codigo && desafioMfa);
      const body = confirmar ? JSON.stringify({ desafio: desafioMfa, codigo })
        : new URLSearchParams({ username: credenciais.identificador, password: credenciais.senha,
          manter_conectado: credenciais.manter === false ? "false" : "true" });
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

  // Mostra a etapa já com o que a instalação oferece (AD, MFA); sem
  // resposta em 1,5 s, segue com o padrão.
  Promise.race([pronto, new Promise((r) => setTimeout(r, 1500))]).then(() => {
    mostrarSenha(avisoInicial);
  });
}
