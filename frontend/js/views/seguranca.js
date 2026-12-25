/**
 * Segurança da conta — cadastro e remoção da verificação em duas etapas.
 *
 * O ponto crítico desta tela é o **momento dos códigos de recuperação**: eles
 * aparecem UMA vez. Se a pessoa fechar sem guardar, e depois perder o celular,
 * ela perde o acesso à conta — e a saída seria pedir para um administrador
 * mexer no banco.
 *
 * Por isso a tela não deixa avançar sem uma confirmação explícita de que os
 * códigos foram guardados.
 *
 * @module views/seguranca
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, confirmSheet, skeleton, mostrarErro } from "../ui.js";
import { LOCALE, plural, t } from "../idioma.js";

export async function renderSeguranca(root) {
  ctx.setTitle(t("Segurança da conta"));
  ctx.setFab(null);
  root.innerHTML = "";

  root.append(
    el("h1", { class: "page-title" }, t("Segurança da conta")),
    el("p", { class: "muted", style: "margin:0 0 18px" },
      t("A verificação em duas etapas protege o acesso mesmo que a senha seja descoberta.")),
  );

  const caixa = el("div", {}, skeleton(3));
  root.append(caixa);
  if (state.acaoRequerida === "cadastrar_mfa") {
    root.append(el("button", { class: "btn text", onclick: () => {
      state.logout();
      location.reload();
    } }, t("Voltar ao login")));
  }
  await carregar(caixa, root);
}

async function carregar(caixa, root) {
  let d;
  try {
    d = await api.get("/mfa/situacao");
  } catch (e) {
    caixa.innerHTML = "";
    caixa.append(el("p", { class: "text-error" }, e.message));
    return;
  }

  caixa.innerHTML = "";
  caixa.append(d.ativo ? cartaoAtivo(d, root) : cartaoInativo(d, root));
}

function cartaoInativo(d, root) {
  return el("div", { class: "cartao-contagem" },
    el("div", { class: "row between wrap", style: "gap:10px" },
      el("b", { style: "font-size:15px" }, t("Verificação em duas etapas")),
      el("span", { class: "chip aviso" }, t("Desativada")),
    ),
    el("p", { class: "muted", style: "margin:10px 0 0" },
      t("Ao entrar, além da senha, o sistema vai pedir um código de 6 dígitos gerado por um aplicativo no seu celular.")),
    d.exigido
      ? el("div", { class: "recado info", style: "margin-top:12px" },
          el("b", {}, t("Obrigatória para a sua conta.")),
          " " + t("Contas de administrador podem alterar permissões, apagar ativos e restaurar backups — uma senha sozinha é pouca proteção."))
      : null,
    el("div", { class: "row", style: "margin-top:14px" },
      el("button", { class: "btn filled", onclick: () => iniciar(root),
        html: icon("check", 18) + " " + t("Ativar agora") }),
    ),
  );
}

function cartaoAtivo(d, root) {
  return el("div", { class: "cartao-contagem" },
    el("div", { class: "row between wrap", style: "gap:10px" },
      el("b", { style: "font-size:15px" }, t("Verificação em duas etapas")),
      el("span", { class: "chip ok" }, t("Ativada")),
    ),
    el("div", { class: "muted", style: "font-size:12.5px;margin-top:6px" },
      d.ativado_em ? t("Ativada em {ativado_em}", { ativado_em: new Date(d.ativado_em).toLocaleString(LOCALE) }) : ""),
    el("div", { class: "muted", style: "font-size:12.5px;margin-top:4px" },
      plural(d.codigos_restantes, "{n} código de recuperação não usado", "{n} códigos de recuperação não usados")),
    (d.codigos_restantes ?? 0) <= 2
      ? el("div", { class: "recado erro", style: "margin-top:12px" },
          t("Restam poucos códigos de recuperação. Gere novos antes que acabem — sem eles, perder o celular significa perder o acesso."))
      : null,
    el("div", { class: "row", style: "margin-top:14px" },
      el("button", { class: "btn text", onclick: () => desativar(root, d.exigido) },
        d.exigido ? t("Trocar autenticador") : t("Desativar")),
    ),
  );
}

// ---------------------------------------------------------------------------
async function iniciar(root) {
  let dados;
  try {
    dados = await api.post("/mfa/iniciar", {});
  } catch (e) {
    return mostrarErro(e);
  }

  // O QR vem como imagem protegida: `<img src>` não manda o token, então
  // buscamos como blob — o mesmo tratamento já usado nos anexos.
  let urlQr = null;
  try {
    urlQr = await api.blob("/mfa/qrcode");
  } catch { /* sem QR ainda dá para digitar o segredo */ }

  const codigo = el("input", {
    inputmode: "numeric", autocomplete: "one-time-code",
    placeholder: "000000", maxlength: "6",
    style: "font-size:22px;letter-spacing:6px;text-align:center",
  });
  const erro = el("div", { class: "recado erro oculto" });

  dialog({
    title: t("Ativar verificação em duas etapas"),
    wide: true,
    body: el("div", {},
      el("p", { class: "muted", style: "margin:0 0 14px" },
        t("Instale um aplicativo autenticador (Google Authenticator, Microsoft Authenticator, Authy) e aponte a câmera para o código abaixo.")),

      el("div", { style: "text-align:center;margin-bottom:16px" },
        urlQr
          ? el("img", { src: urlQr, alt: t("QR Code para o aplicativo autenticador"),
                        style: "width:200px;height:200px;border-radius:12px;background:#fff;padding:8px" })
          : el("div", { class: "recado info" },
              t("Não foi possível gerar o QR Code. Use o código abaixo no aplicativo.")),
      ),

      el("div", { class: "field" },
        el("label", {}, t("Ou digite este código no aplicativo")),
        el("input", { value: dados.segredo, readonly: "readonly",
                      style: "font-family:ui-monospace,monospace;font-size:13px",
                      onclick: (e) => e.target.select() }),
        el("span", { class: "dica" }, t("Toque para selecionar, se precisar copiar.")),
      ),

      el("div", { class: "field" },
        el("label", {}, t("Código de 6 dígitos que o aplicativo mostra")),
        codigo,
      ),
      erro,
    ),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Confirmar"), variant: "filled", onClick: async (close) => {
        const valor = codigo.value.trim();
        if (!valor) { codigo.focus(); return; }
        try {
          const r = await api.post("/mfa/confirmar", { codigo: valor });
          const primeiroAcesso = state.acaoRequerida === "cadastrar_mfa";
          state.setAuth(r.sessao);
          close();
          if (urlQr) URL.revokeObjectURL(urlQr);
          mostrarCodigos(r.codigos_recuperacao, root, primeiroAcesso);
        } catch (e) {
          erro.classList.remove("oculto");
          erro.textContent = e.message;
          codigo.value = "";
          codigo.focus();
        }
      } },
    ],
  });
  setTimeout(() => codigo.focus(), 100);
}

/**
 * Os códigos de recuperação — mostrados UMA vez.
 *
 * A tela não fecha sem a confirmação explícita de que foram guardados. É a
 * única saída se o celular for perdido, e depois desta janela eles não podem
 * ser recuperados: o servidor guarda só o hash.
 */
function mostrarCodigos(codigos, root, primeiroAcesso) {
  if (!codigos?.length) { toast(t("Ativado")); return carregar(document.getElementById("view"), root); }

  const guardei = el("input", { type: "checkbox" });

  dialog({
    title: t("Guarde os códigos de recuperação"),
    wide: true,
    closeOnBackdrop: false,
    body: el("div", {},
      el("div", { class: "recado erro" },
        el("b", {}, t("Esta é a única vez que eles aparecem.")),
        " " + t("O sistema guarda apenas um código embaralhado — nem nós podemos mostrá-los de novo.")),

      el("p", { class: "muted", style: "margin:14px 0 8px" },
        t("Cada código serve UMA vez e substitui o aplicativo caso você perca o celular. Imprima, ou guarde num gerenciador de senhas.")),

      el("div", { style: "display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:8px" },
        ...codigos.map((c) => el("code", {
          style: "padding:10px;border-radius:8px;text-align:center;font-size:15px;"
               + "background:var(--md-sys-color-surface-container-high);letter-spacing:1px",
        }, c))),

      el("div", { class: "row", style: "gap:8px;margin-top:14px" },
        el("button", { class: "btn tonal", onclick: () => {
          navigator.clipboard?.writeText(codigos.join("\n"));
          toast(t("Códigos copiados"));
        }, html: icon("download", 16) + " " + t("Copiar todos") }),
        el("button", { class: "btn text", onclick: () => window.print() }, t("Imprimir")),
      ),

      el("label", { class: "opcao", style: "margin-top:16px" }, guardei,
        el("span", { class: "opcao-texto" },
          el("span", { class: "opcao-titulo" }, t("Guardei os códigos em lugar seguro")),
          el("span", { class: "opcao-dica" },
            t("Marque para concluir. Sem eles, perder o celular significa perder o acesso.")))),
    ),
    actions: [
      { label: t("Concluir"), variant: "filled", onClick: async (close) => {
        if (!guardei.checked) {
          mostrarErro(new Error(t("Marque que guardou os códigos antes de concluir.")));
          return;
        }
        close();
        toast(t("Verificação em duas etapas ativada"));
        if (primeiroAcesso) {
          await ctx.entrar("selecao");
          return;
        }
        await carregar(document.getElementById("view"), root);
      } },
    ],
  });
}

async function desativar(root, exigido) {
  const titulo = exigido ? t("Trocar autenticador") : t("Desativar verificação");
  const mensagem = exigido
    ? t("As sessões atuais serão encerradas. Cadastre o novo autenticador para voltar a usar o Nexus.")
    : t("Sua conta volta a depender só da senha. Continuar?");
  if (!(await confirmSheet(titulo, mensagem))) return;

  const codigo = el("input", {
    inputmode: "numeric", placeholder: t("Código do aplicativo ou de recuperação"),
  });

  dialog({
    title: titulo,
    body: el("div", {},
      el("p", { class: "muted", style: "margin:0 0 12px" },
        t("Informe um código válido para confirmar. A senha sozinha não desativa a proteção — isso evita que uma máquina destravada a desligue.")),
      el("div", { class: "field" }, el("label", {}, t("Código")), codigo),
    ),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: exigido ? t("Trocar") : t("Desativar"), variant: "filled", onClick: async (close) => {
        try {
          const r = await api.post("/mfa/desativar", { codigo: codigo.value.trim() });
          state.setAuth(r.sessao);
          close();
          if (r.sessao.acao_requerida === "cadastrar_mfa") {
            location.hash = "#/seguranca";
            location.reload();
            return;
          }
          toast(t("Verificação desativada"));
          await carregar(document.getElementById("view"), root);
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
  setTimeout(() => codigo.focus(), 100);
}
