/**
 * Conta do aparelho: o e-mail do dono e a senha, que só aparece a pedido.
 * @module views/conta_aparelho
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { el, icon, mostrarErro, toast } from "../ui.js";
import { t } from "../idioma.js";

const SEGUNDOS = 30;
const PERMISSAO = "smartphones.ver_senha_email";

async function copiarTexto(texto, aviso) {
  try { await navigator.clipboard.writeText(texto); toast(aviso); return true; }
  catch { return false; } // Sem HTTPS o navegador não deixa copiar sozinho.
}

const botao = (nome, rotulo, onclick) => el("button", { type: "button", class: "btn outline small", html: icon(nome, 17) + " " + rotulo, onclick });

/** O cartão da ficha. */
export function cartaoDaConta(ativo) {
  const s = ativo.smartphone;
  if (!s) return null;
  const linhas = [];
  if (s.email_dono) {
    const valor = el("b", {}, s.email_dono);
    linhas.push(el("div", { class: "ct-linha" }, el("div", {}, el("small", {}, t("E-mail do dono")), valor),
      botao("doc", t("Copiar"), async () => {
        if (!await copiarTexto(s.email_dono, t("E-mail copiado"))) { selecionar(valor); toast(t("Selecionado. Use Ctrl+C para copiar.")); }
      })));
  }
  if (s.tem_senha_email) linhas.push(...linhaDaSenha(ativo));
  if (!linhas.length) {
    linhas.push(el("p", { class: "muted sm-dica" }, t("Nenhum e-mail anotado."), " ",
      state.podeEditar("ativos") && ativo.status !== "descartado" ? el("a", { href: `#/ativos?editar=${ativo.id}` }, t("Preencher")) : null));
  }
  return el("section", { class: "card dv-cartao" }, el("h2", {}, t("Conta do aparelho")), ...linhas);
}

function selecionar(no) {
  const faixa = document.createRange();
  faixa.selectNodeContents(no);
  const s = window.getSelection();
  s.removeAllRanges();
  s.addRange(faixa);
}

function linhaDaSenha(ativo) {
  const pode = state.podeExtra(PERMISSAO);
  const valor = el("b", { class: "ct-pontos", "aria-live": "polite" });
  const dica = el("p", { class: "muted sm-dica" });
  const ver = botao("olho", t("Mostrar"), () => (aberta ? esconder() : abrir()));
  const copiar = botao("doc", t("Copiar"), async () => {
    const senha = await buscar("copiar");
    if (senha === null) return;
    if (!await copiarTexto(senha, t("Senha copiada"))) { mostrar(senha); selecionar(valor); toast(t("Selecionado. Use Ctrl+C para copiar.")); }
  });
  let aberta = false, relogio = null;

  async function buscar(para) {
    ver.disabled = copiar.disabled = true;
    try { return (await api.request("POST", `/ativos/${ativo.id}/senha-email`, { body: { para }, enfileirar: false })).senha; }
    catch (e) { mostrarErro(e, t("ver a senha")); return null; }
    finally { ver.disabled = copiar.disabled = false; }
  }
  function esconder() {
    clearTimeout(relogio);
    aberta = false;
    valor.textContent = "••••••••••";
    valor.className = "ct-pontos";
    ver.innerHTML = icon("olho", 17) + " " + t("Mostrar");
    dica.textContent = pode ? t("Cada consulta fica registrada na auditoria.") : t("Só quem tem permissão pode ver a senha. Peça ao administrador.");
  }
  function mostrar(senha) {
    clearTimeout(relogio);
    aberta = true;
    valor.textContent = senha;
    valor.className = "ct-aberta";
    ver.innerHTML = icon("olhoFechado", 17) + " " + t("Ocultar");
    dica.textContent = t("A senha se esconde sozinha em {n} segundos.", { n: SEGUNDOS });
    relogio = setTimeout(esconder, SEGUNDOS * 1000);
  }
  async function abrir() {
    const senha = await buscar("mostrar");
    if (senha !== null) mostrar(senha);
  }
  esconder();
  return [el("div", { class: "ct-linha" }, el("div", {}, el("small", {}, t("Senha do e-mail")), valor), pode ? ver : null, pode ? copiar : null), dica];
}

/** O cartão do cadastro. `ler()` traz só o que mudou da senha. */
export function camposDaConta(s, campo) {
  const email = el("input", { name: "email_dono", type: "email", value: s.email_dono ?? "", maxlength: 160, autocomplete: "off", spellcheck: "false" });
  // `new-password`: o navegador não preenche aqui a senha de quem está usando o Nexus.
  const senha = el("input", { name: "senha_email", type: "password", maxlength: 200, autocomplete: "new-password", spellcheck: "false",
    placeholder: s.tem_senha_email ? "••••••••••" : null });
  const olho = el("button", { type: "button", class: "btn outline small" });
  const dica = el("small", { class: "muted" });
  let apagar = false;
  const pintar = () => {
    const oculta = senha.type === "password";
    olho.innerHTML = icon(oculta ? "olho" : "olhoFechado", 17) + " " + (oculta ? t("Mostrar") : t("Ocultar"));
    olho.hidden = !senha.value;
    remover.hidden = !s.tem_senha_email || Boolean(senha.value);
    remover.textContent = apagar ? t("Manter a senha") : t("Apagar a senha");
    dica.textContent = senha.value || !s.tem_senha_email ? t("Fica criptografada no banco.")
      : apagar ? t("A senha guardada será apagada ao salvar.") : t("Já tem uma senha guardada. Escreva só para trocar.");
  };
  const remover = el("button", { type: "button", class: "btn text small", onclick: () => { apagar = !apagar; pintar(); } });
  olho.addEventListener("click", () => { senha.type = senha.type === "password" ? "text" : "password"; pintar(); });
  senha.addEventListener("input", pintar);
  pintar();
  const linhaSenha = campo(t("Senha do e-mail"), el("div", { class: "ct-senha" }, senha, olho, remover), dica);
  linhaSenha.querySelector("label").htmlFor = senha.id = "sm-senha-email";
  return {
    corpo: el("div", { class: "sm-campos ct-campos" }, campo(t("E-mail do dono"), email), linhaSenha),
    certo: () => {
      email.value = email.value.trim();
      if (/^[^@\s]+@[^@\s]+$/.test(email.value) || !email.value) return true;
      toast(t("Confira o e-mail do dono"));
      email.focus();
      return false;
    },
    ler: () => ({ email_dono: email.value || null, ...(senha.value.trim() ? { senha_email: senha.value } : apagar ? { senha_email: null } : {}) }),
  };
}
