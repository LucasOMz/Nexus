/**
 * Administração → Notificações: o servidor de e-mail e a mensagem padrão.
 *
 * Quem recebe cada aviso, e quando, fica na tela do empréstimo, da
 * transferência, do contrato ou da impressora (`avisos_email.js`).
 * @module views/admin_notificacoes
 */
import { api } from "../api.js";
import { el, toast, dialog, skeleton, mostrarErro } from "../ui.js";
import { chaveLiga } from "./relatorios_comum.js";

const campo = (rotulo, entrada, ajuda) => el("div", { class: "field" }, el("label", {}, rotulo), entrada, ajuda ? el("p", { class: "dica" }, ajuda) : null);

/** @param {HTMLElement} root */
export async function renderNotificacoes(root) {
  root.replaceChildren(skeleton(4));
  try {
    const [cfg, mensagem] = await Promise.all([api.get("/notificacoes-email/smtp"), api.get("/notificacoes-email/mensagem")]);
    const servidor = el("div");
    root.replaceChildren(servidor, cartaoMensagem(mensagem));
    servidor.append(cartaoServidor(cfg, servidor));
  } catch (e) {
    root.replaceChildren(el("p", { class: "text-error" }, e.message));
  }
}

function cartaoServidor(cfg, lugar) {
  const host = el("input", { placeholder: "smtp.empresa.com", value: cfg.host || "" });
  const porta = el("input", { type: "number", min: "1", max: "65535", value: String(cfg.porta || 587) });
  const seguranca = el("select", {}, ...[["tls", "STARTTLS (587)"], ["ssl", "SSL/TLS (465)"], ["nenhuma", "Sem cifra (25)"]].map(([v, r]) => el("option", { value: v }, r)));
  seguranca.value = cfg.seguranca;
  const usuario = el("input", { placeholder: "notificacoes@empresa.com", value: cfg.usuario || "", autocomplete: "off" });
  const senha = el("input", { type: "password", placeholder: cfg.tem_senha ? "•••••••• (guardada)" : "senha ou senha de aplicativo", autocomplete: "new-password" });
  const remetente = el("input", { type: "email", placeholder: "notificacoes@empresa.com", value: cfg.remetente_email || "" });
  const nome = el("input", { placeholder: "Nexus", value: cfg.remetente_nome || "Nexus" });
  const responder = el("input", { type: "email", placeholder: "ti@empresa.com", value: cfg.responder_para || "" });
  const hora = (valor, rotulo) => {
    const s = el("select", { "aria-label": rotulo }, ...Array.from({ length: 24 }, (_, h) => el("option", { value: String(h) }, `${String(h).padStart(2, "0")}h`)));
    s.value = String(valor);
    return s;
  };
  const inicio = hora(cfg.hora_inicio ?? 7, "Início do horário de envio");
  const fim = hora(cfg.hora_fim ?? 19, "Fim do horário de envio");

  // Configuração nova já nasce ligada: ninguém preenche o servidor para deixá-lo desligado.
  const campos = el("div");
  const { chave, elemento: linha } = chaveLiga("Servidor de e-mail (SMTP)", cfg.ativo || !cfg.host, el("div"));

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
      toast("Configuração salva");
      lugar.replaceChildren(cartaoServidor(novo, lugar));
    } catch (e) { mostrarErro(e, "salvar a configuração de e-mail"); }
  }

  function testar() {
    const destino = el("input", { type: "email", placeholder: "seu@empresa.com" });
    dialog({
      title: "Enviar teste",
      body: el("div", {}, el("p", { class: "muted", style: "margin-top:0" }, "O teste usa a configuração já salva."), campo("Enviar para", destino)),
      actions: [{ label: "Cancelar", variant: "text" }, { label: "Enviar", variant: "filled", onClick: async (fechar) => {
        if (!destino.value.trim()) { toast("Informe o e-mail que vai receber o teste"); destino.focus(); return; }
        try {
          const r = await api.request("POST", "/notificacoes-email/smtp/testar", { body: { destinatario: destino.value.trim() }, enfileirar: false });
          fechar();
          toast(r.mensagem || "Teste enviado");
        } catch (e) { mostrarErro(e, "enviar o teste"); }
      } }],
    });
    setTimeout(() => destino.focus(), 50);
  }

  campos.append(
    el("div", { class: "nt-campos" }, campo("Servidor", host), campo("Porta", porta), campo("Segurança", seguranca),
      campo("Usuário", usuario), campo("Senha", senha), campo("Nome do remetente", nome)),
    el("details", { class: "nt-mais" }, el("summary", {}, "Mais opções"),
      el("div", { class: "nt-campos duas" },
        campo("E-mail do remetente", remetente, "Em branco, usa o e-mail do usuário."),
        campo("Responder para", responder, "Opcional. Para onde vão as respostas.")),
      campo("Horário de envio dos avisos", el("div", { class: "nt-horario" }, inicio, "às", fim), "Fora dele, o aviso espera e sai no próximo horário.")),
    el("div", { class: "nt-rodape" },
      el("span", { class: `chip ${cfg.pronto ? "ok" : ""}` }, cfg.pronto ? "Configurado" : cfg.motivo || "Não configurado"),
      el("div", { class: "row", style: "gap:8px" },
        el("button", { type: "button", class: "btn outline", disabled: !cfg.pronto, onclick: testar }, "Enviar teste"),
        el("button", { type: "button", class: "btn filled", onclick: salvar }, "Salvar"))));
  return el("section", { class: "card nt-cartao" }, linha, campos);
}

function cartaoMensagem(m) {
  const prefixo = el("input", { maxlength: "40", value: m.assunto_prefixo || "" });
  const saudacao = el("input", { maxlength: "200", value: m.saudacao });
  const assinatura = el("textarea", { rows: "4", maxlength: "2000" }, m.assinatura);
  const aviso = el("select", {}, ...m.avisos.map((a) => el("option", { value: a.chave }, a.nome)));
  const assunto = el("b");
  const folha = el("iframe", { title: "Prévia do e-mail", sandbox: "allow-same-origin" });
  folha.addEventListener("load", () => { folha.style.height = `${folha.contentDocument.documentElement.offsetHeight}px`; });
  const valores = () => ({ assunto_prefixo: prefixo.value, saudacao: saudacao.value, assinatura: assinatura.value });

  let espera = null;
  let vez = 0;
  async function pintar() {
    const minha = ++vez;
    try {
      const r = await api.request("POST", "/notificacoes-email/mensagem/previa", { body: { ...valores(), aviso: aviso.value }, enfileirar: false });
      if (minha !== vez) return;
      assunto.textContent = r.assunto;
      folha.srcdoc = `<!doctype html><style>html{background:#fff}body{margin:0}</style>${r.html}`;
    } catch (e) { if (minha === vez) assunto.textContent = e.message; }
  }
  for (const c of [prefixo, saudacao, assinatura]) c.addEventListener("input", () => { clearTimeout(espera); espera = setTimeout(pintar, 300); });
  aviso.addEventListener("change", pintar);
  pintar();

  return el("section", { class: "card nt-cartao" },
    el("h2", {}, "Mensagem padrão"),
    el("p", { class: "muted" }, "Vale para todos os e-mails. O sistema preenche o meio conforme o aviso."),
    el("div", { class: "nt-mensagem" },
      el("div", {}, campo("Começo do assunto", prefixo), campo("Saudação", saudacao, "{nome} vira o nome de quem recebe."), campo("Despedida e assinatura", assinatura),
        el("button", { type: "button", class: "btn filled", onclick: async () => {
          try {
            await api.request("PUT", "/notificacoes-email/mensagem", { body: valores(), enfileirar: false });
            toast("Mensagem padrão salva");
          } catch (e) { mostrarErro(e, "salvar a mensagem"); }
        } }, "Salvar")),
      el("div", {}, campo("Ver como fica em", aviso),
        el("div", { class: "nt-previa" }, el("p", {}, el("span", {}, "Assunto"), assunto), folha))),
    el("p", { class: "muted nt-onde" }, "Quem recebe e quando: escolha em cada empréstimo, transferência, contrato e na ficha da impressora. O que já foi enviado aparece em Auditoria."));
}
