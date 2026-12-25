/**
 * Administração → Notificações: o servidor de e-mail, a mensagem padrão e a assinatura.
 *
 * Quem recebe cada aviso, e quando, fica na tela do empréstimo, da
 * transferência, do contrato ou da impressora (`avisos_email.js`).
 * @module views/admin_notificacoes
 */
import { api } from "../api.js";
import { el, toast, dialog, skeleton, mostrarErro } from "../ui.js";
import { chaveLiga } from "./relatorios_comum.js";
import { t, tServidor } from "../idioma.js";

const campo = (rotulo, entrada, ajuda) => el("div", { class: "field" }, el("label", {}, rotulo), entrada, ajuda ? el("p", { class: "dica" }, ajuda) : null);

/** @param {HTMLElement} root */
export async function renderNotificacoes(root) {
  root.replaceChildren(skeleton(4));
  try {
    const [cfg, mensagem, assinatura] = await Promise.all(
      ["smtp", "mensagem", "assinatura"].map((parte) => api.get(`/notificacoes-email/${parte}`)));
    const servidor = el("div");
    const padrao = cartaoMensagem(mensagem);
    root.replaceChildren(servidor, padrao.cartao, cartaoAssinatura(assinatura, padrao.pintar));
    servidor.append(cartaoServidor(cfg, servidor));
  } catch (e) {
    root.replaceChildren(el("p", { class: "text-error" }, e.message));
  }
}

function cartaoServidor(cfg, lugar) {
  const host = el("input", { placeholder: "smtp.empresa.com", value: cfg.host || "" });
  const porta = el("input", { type: "number", min: "1", max: "65535", value: String(cfg.porta || 587) });
  const seguranca = el("select", {}, ...[["tls", "STARTTLS (587)"], ["ssl", "SSL/TLS (465)"], ["nenhuma", t("Sem cifra (25)")]].map(([v, r]) => el("option", { value: v }, r)));
  seguranca.value = cfg.seguranca;
  const usuario = el("input", { placeholder: "notificacoes@empresa.com", value: cfg.usuario || "", autocomplete: "off" });
  const senha = el("input", { type: "password", placeholder: cfg.tem_senha ? t("•••••••• (guardada)") : t("senha ou senha de aplicativo"), autocomplete: "new-password" });
  const remetente = el("input", { type: "email", placeholder: "notificacoes@empresa.com", value: cfg.remetente_email || "" });
  const nome = el("input", { placeholder: "Nexus", value: cfg.remetente_nome || "Nexus" });
  const responder = el("input", { type: "email", placeholder: "ti@empresa.com", value: cfg.responder_para || "" });
  const hora = (valor, rotulo) => {
    const s = el("select", { "aria-label": rotulo }, ...Array.from({ length: 24 }, (_, h) => el("option", { value: String(h) }, `${String(h).padStart(2, "0")}h`)));
    s.value = String(valor);
    return s;
  };
  const inicio = hora(cfg.hora_inicio ?? 7, t("Início do horário de envio"));
  const fim = hora(cfg.hora_fim ?? 19, t("Fim do horário de envio"));

  // Configuração nova já nasce ligada: ninguém preenche o servidor para deixá-lo desligado.
  const campos = el("div");
  const { chave, elemento: linha } = chaveLiga(t("Servidor de e-mail (SMTP)"), cfg.ativo || !cfg.host, el("div"));

  async function salvar() {
    const corpo = {
      ativo: chave.checked, host: host.value.trim() || null, porta: Number(porta.value) || 587, seguranca: seguranca.value,
      usuario: usuario.value.trim() || null, remetente_email: remetente.value.trim() || (usuario.value.includes("@") ? usuario.value.trim() : null),
      remetente_nome: nome.value.trim() || "Nexus", responder_para: responder.value.trim() || null,
      hora_inicio: Number(inicio.value), hora_fim: Number(fim.value),
    };
    // A senha nunca volta para o navegador: campo vazio mantém a guardada.
    if (senha.value !== "") corpo.senha = senha.value;
    try {
      const novo = await api.request("PUT", "/notificacoes-email/smtp", { body: corpo, enfileirar: false });
      toast(t("Configuração salva"));
      lugar.replaceChildren(cartaoServidor(novo, lugar));
    } catch (e) { mostrarErro(e, t("salvar a configuração de e-mail")); }
  }

  function testar() {
    const destino = el("input", { type: "email", placeholder: "seu@empresa.com" });
    dialog({
      title: t("Enviar teste"),
      body: el("div", {}, el("p", { class: "muted", style: "margin-top:0" }, t("O teste usa a configuração já salva.")), campo(t("Enviar para"), destino)),
      actions: [{ label: t("Cancelar"), variant: "text" }, { label: t("Enviar"), variant: "filled", onClick: async (fechar) => {
        if (!destino.value.trim()) { toast(t("Informe o e-mail que vai receber o teste")); destino.focus(); return; }
        try {
          const r = await api.request("POST", "/notificacoes-email/smtp/testar", { body: { destinatario: destino.value.trim() }, enfileirar: false });
          fechar();
          toast(r.mensagem || t("Teste enviado"));
        } catch (e) { mostrarErro(e, t("enviar o teste")); }
      } }],
    });
    setTimeout(() => destino.focus(), 50);
  }

  campos.append(
    el("div", { class: "nt-campos" }, campo(t("Servidor"), host), campo(t("Porta"), porta), campo(t("Segurança"), seguranca),
      campo(t("Usuário"), usuario), campo(t("Senha"), senha), campo(t("Nome do remetente"), nome)),
    el("details", { class: "nt-mais" }, el("summary", {}, t("Mais opções")),
      el("div", { class: "nt-campos duas" },
        campo(t("E-mail do remetente"), remetente, t("Em branco, usa o e-mail do usuário.")),
        campo(t("Responder para"), responder, t("Opcional. Para onde vão as respostas."))),
      campo(t("Horário de envio dos avisos"), el("div", { class: "nt-horario" }, inicio, t("às"), fim), t("Fora dele, o aviso espera e sai no próximo horário."))),
    el("div", { class: "nt-rodape" },
      el("span", { class: `chip ${cfg.pronto ? "ok" : ""}` }, cfg.pronto ? t("Configurado") : cfg.motivo || t("Não configurado")),
      el("div", { class: "row", style: "gap:8px" },
        el("button", { type: "button", class: "btn outline", disabled: !cfg.pronto, onclick: testar }, t("Enviar teste")),
        el("button", { type: "button", class: "btn filled", onclick: salvar }, t("Salvar")))));
  return el("section", { class: "card nt-cartao" }, linha, campos);
}

function cartaoMensagem(m) {
  const prefixo = el("input", { maxlength: "40", value: m.assunto_prefixo || "" });
  const saudacao = el("input", { maxlength: "200", value: m.saudacao });
  const assinatura = el("textarea", { rows: "4", maxlength: "2000" }, m.assinatura);
  const aviso = el("select", {}, ...m.avisos.map((a) => el("option", { value: a.chave }, tServidor(a.nome))));
  const assunto = el("b");
  const folha = folhaDePrevia(t("Prévia do e-mail"));
  const valores = () => ({ assunto_prefixo: prefixo.value, saudacao: saudacao.value, assinatura: assinatura.value });

  let espera = null;
  let vez = 0;
  async function pintar() {
    const minha = ++vez;
    try {
      const r = await api.request("POST", "/notificacoes-email/mensagem/previa", { body: { ...valores(), aviso: aviso.value }, enfileirar: false });
      if (minha !== vez) return;
      assunto.textContent = r.assunto;
      folha.srcdoc = papel(r.html);
    } catch (e) { if (minha === vez) assunto.textContent = e.message; }
  }
  for (const c of [prefixo, saudacao, assinatura]) c.addEventListener("input", () => { clearTimeout(espera); espera = setTimeout(pintar, 300); });
  aviso.addEventListener("change", pintar);
  pintar();

  const cartao = el("section", { class: "card nt-cartao" },
    el("h2", {}, t("Mensagem padrão")),
    el("p", { class: "muted" }, t("Vale para todos os e-mails. O sistema preenche o meio conforme o aviso.")),
    el("div", { class: "nt-mensagem" },
      el("div", {}, campo(t("Começo do assunto"), prefixo), campo(t("Saudação"), saudacao, t("{nome} vira o nome de quem recebe.")), campo(t("Despedida"), assinatura, t("Fica acima da assinatura de e-mail. Com ela ligada, o texto de fábrica vira \"Atenciosamente,\".")),
        el("button", { type: "button", class: "btn filled", onclick: async () => {
          try {
            await api.request("PUT", "/notificacoes-email/mensagem", { body: valores(), enfileirar: false });
            toast(t("Mensagem padrão salva"));
          } catch (e) { mostrarErro(e, t("salvar a mensagem")); }
        } }, t("Salvar"))),
      el("div", {}, campo(t("Ver como fica em"), aviso),
        el("div", { class: "nt-previa" }, el("p", {}, el("span", {}, t("Assunto")), assunto), folha))),
    el("p", { class: "muted nt-onde" }, t("Quem recebe e quando: escolha em cada empréstimo, transferência, contrato e na ficha da impressora. O que já foi enviado aparece em Auditoria.")));
  return { cartao, pintar };
}

const papel = (html, margem = "0") => `<!doctype html><style>html{background:#fff}body{margin:${margem}}</style>${html}`;

function folhaDePrevia(titulo) {
  const folha = el("iframe", { title: titulo, sandbox: "allow-same-origin" });
  folha.addEventListener("load", () => { folha.style.height = `${folha.contentDocument.documentElement.offsetHeight}px`; });
  return folha;
}

/**
 * A assinatura com logo, uma só para todos os e-mails do sistema.
 * @param {object} a o que está salvo
 * @param {() => void} aoSalvar atualiza a prévia da mensagem padrão
 */
function cartaoAssinatura(a, aoSalvar) {
  const texto = (chave, limite, extra = {}) => el("input", { maxlength: String(limite), value: a[chave] || "", ...extra });
  const entradas = {
    nome: texto("nome", 80), setor: texto("setor", 120), telefone: texto("telefone", 60, { type: "tel" }),
    email: texto("email", 200, { type: "email", placeholder: "ti@empresa.com" }), site: texto("site", 200, { placeholder: "www.empresa.com" }),
    rodape: texto("rodape", 400),
  };
  // undefined = manter o salvo; "" = o do Nexus; texto = a imagem escolhida.
  let logo;
  const folha = folhaDePrevia(t("Prévia da assinatura"));
  const erro = el("p", { class: "dica text-error", role: "status" });
  const valores = () => ({ ativa: chave.checked, logo, ...Object.fromEntries(Object.entries(entradas).map(([k, e]) => [k, e.value])) });

  let espera = null;
  let vez = 0;
  async function pintar() {
    const minha = ++vez;
    try {
      const r = await api.request("POST", "/notificacoes-email/assinatura/previa", { body: valores(), enfileirar: false });
      if (minha === vez) { folha.srcdoc = papel(r.html, "0 18px 18px"); erro.textContent = ""; }
    } catch (e) { if (minha === vez) erro.textContent = e.message; }
  }
  for (const e of Object.values(entradas)) e.addEventListener("input", () => { clearTimeout(espera); espera = setTimeout(pintar, 300); });

  const arquivo = el("input", { type: "file", accept: "image/png,image/jpeg", hidden: true });
  const voltar = el("button", { type: "button", class: "btn text", onclick: () => { logo = ""; voltar.classList.add("hidden"); pintar(); } }, t("Usar o do Nexus"));
  voltar.classList.toggle("hidden", !a.tem_logo);
  arquivo.addEventListener("change", () => {
    const [imagem] = arquivo.files;
    arquivo.value = "";
    if (!imagem) return;
    if (!["image/png", "image/jpeg"].includes(imagem.type) || imagem.size > 1024 * 1024) { toast(t("Escolha uma imagem PNG ou JPG de até 1 MB")); return; }
    const leitor = new FileReader();
    leitor.addEventListener("load", () => { logo = leitor.result; voltar.classList.remove("hidden"); pintar(); });
    leitor.addEventListener("error", () => toast(t("Não foi possível ler a imagem")));
    leitor.readAsDataURL(imagem);
  });

  const campos = el("div", {}, el("div", { class: "nt-mensagem" },
    el("div", {},
      campo(t("Nome"), entradas.nome), campo(t("Setor ou descrição"), entradas.setor),
      el("div", { class: "nt-campos duas" }, campo(t("Telefone"), entradas.telefone), campo("E-mail", entradas.email)),
      campo(t("Site"), entradas.site),
      el("div", { class: "field" }, el("label", {}, t("Logo")),
        el("div", { class: "row wrap", style: "gap:8px" }, el("button", { type: "button", class: "btn outline", onclick: () => arquivo.click() }, t("Trocar imagem")), voltar, arquivo),
        el("p", { class: "dica" }, t("PNG ou JPG, até 1 MB."))),
      campo(t("Texto pequeno do final"), entradas.rodape)),
    el("div", {}, el("div", { class: "field" }, el("label", {}, t("Como fica no e-mail")), el("div", { class: "nt-previa" }, folha), erro))));
  const { chave, elemento: linha } = chaveLiga(t("Assinatura de e-mail"), a.ativa, campos, (ligada) => { if (ligada) setTimeout(pintar); });

  const salvar = el("button", { type: "button", class: "btn filled", style: "margin-top:12px", onclick: async () => {
    salvar.disabled = true;
    try {
      await api.request("PUT", "/notificacoes-email/assinatura", { body: valores(), enfileirar: false });
      logo = undefined;
      toast(chave.checked ? t("Assinatura salva. Ela já vale para os próximos e-mails.") : t("Assinatura desligada"));
      aoSalvar();
    } catch (e) { mostrarErro(e, t("salvar a assinatura")); } finally { salvar.disabled = false; }
  } }, t("Salvar"));

  return el("section", { class: "card nt-cartao" }, linha,
    el("p", { class: "muted" }, t("Vai no fim de todos os e-mails enviados pelo Nexus. O que ficar em branco não aparece.")),
    campos, salvar);
}
