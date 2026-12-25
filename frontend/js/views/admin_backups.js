/**
 * Administração → Backups.
 * Lista/baixa/valida/restaura backups, e exporta/importa o CSV total.
 * @module views/admin_backups
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { el, icon, toast, dialog, emptyState, fmtDate, mostrarErro } from "../ui.js";
import { erroDeResposta } from "../erros.js";
import { LOCALE, t, tServidor } from "../idioma.js";

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function bytes(n) {
  if (!n) return "—";
  const u = ["B", "KB", "MB", "GB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v < 10 && i > 0 ? 1 : 0)} ${u[i]}`;
}

async function baixar(url, nome) {
  const res = await fetch(url, { headers: { Authorization: "Bearer " + state.access } });
  if (!res.ok) { toast(t("Falha ao baixar")); return; }
  const blob = await res.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = nome;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

function resumoTexto(resumo) {
  if (!resumo) return "";
  return Object.entries(resumo).map(([k, v]) => `${v} ${k}`).join(" · ");
}

function confirmarExclusao(item, root) {
  const aviso = el("p", { role: "status", class: "muted" });
  const excluir = el("button", { type: "button", class: "btn danger" }, t("Excluir definitivamente"));
  const cancelar = el("button", { type: "button", class: "btn text" }, t("Cancelar"));
  const modal = dialog({
    title: t("Excluir backup"),
    body: el("div", {}, el("p", {}, el("strong", {}, item.arquivo)),
      el("p", { class: "muted" }, t("O servidor removerá esta cópia e os dados da sua listagem. A exclusão é permanente.")),
      aviso),
    actions: [{ elemento: cancelar }, { elemento: excluir }],
  });
  modal.dlg.setAttribute("role", "dialog");
  modal.dlg.setAttribute("aria-modal", "true");
  modal.dlg.setAttribute("aria-label", t("Excluir backup"));
  cancelar.onclick = modal.close;
  cancelar.focus();
  modal.overlay.addEventListener("click", (evento) => {
    if (evento.target === modal.overlay && excluir.disabled) evento.stopImmediatePropagation();
  }, { capture: true });
  excluir.onclick = async () => {
    if (excluir.disabled) return;
    cancelar.disabled = excluir.disabled = true;
    aviso.textContent = t("Excluindo backup…");
    try {
      await api.request("DELETE", `/admin/backups/${encodeURIComponent(item.arquivo)}`, { enfileirar: false });
      modal.close();
      toast(t("Backup excluído"));
      if (root.isConnected) await renderBackups(root);
    } catch (erro) {
      aviso.textContent = erro.message;
      cancelar.disabled = excluir.disabled = false;
    }
  };
}

// ---------------------------------------------------------------------------
// Validação + restauração
// ---------------------------------------------------------------------------
async function validar(item) {
  toast(t("Validando o backup num banco temporário…"));
  const r = await api.post("/admin/backups/validar", { arquivo: item.arquivo });
  return r;
}

function blocoDiferencas(d) {
  if (!d) return null;
  const linhas = [
    [d.criadas_vazias, t("Serão criadas vazias (não existiam nesta data)")],
    [d.colunas_novas, t("Campos novos, preenchidos com o valor padrão")],
    [d.sem_uso, t("Voltam do backup, mas o sistema atual não usa (os dados ficam guardados)")],
    [d.removidas, t("Voltam do backup e são removidas de novo pela limpeza do sistema")],
  ].filter(([lista]) => lista && lista.length);
  if (!linhas.length) return el("p", { class: "muted", style: "font-size:13px" }, t("Estrutura igual à do sistema atual."));
  return el("div", { class: "bk-dif" },
    el("p", { style: "margin:0 0 6px;font-weight:600" }, t("Diferenças de estrutura")),
    ...linhas.map(([lista, texto]) => el("details", {},
      el("summary", {}, `${texto}: ${lista.length}`),
      el("p", { class: "muted mono", style: "font-size:12px;margin:6px 0 0" }, lista.join(", ")))));
}

async function restaurar(item) {
  let validacao;
  try {
    validacao = await validar(item);
  } catch (e) {
    mostrarErro(e);
    return;
  }

  const senha = el("input", { type: "password", placeholder: t("Sua senha de administrador") });
  const conf = el("input", { placeholder: t("Digite RESTAURAR") });
  const comArquivos = el("input", { type: "checkbox" });
  const arq = validacao.arquivos;
  comArquivos.checked = !!arq?.disponivel;
  comArquivos.disabled = !arq?.disponivel;

  const relatorio = el("div", { style: "margin-bottom:16px" },
    el("p", { style: `font-weight:600;color:${validacao.ok ? "var(--cor-ok)" : "var(--md-sys-color-error)"}` }, validacao.mensagem || ""),
    validacao.resumo ? el("p", { class: "muted", style: "font-size:13px" }, resumoTexto(validacao.resumo)) : null,
    ...(validacao.avisos || []).map((a) => el("p", { style: "color:var(--cor-aviso);font-size:13px;margin:4px 0" }, `⚠ ${a}`)),
    blocoDiferencas(validacao.diferencas),
  );

  dialog({
    title: t("Restaurar {arquivo}", { arquivo: item.arquivo }),
    body: el("div", {},
      relatorio,
      el("label", { class: "switch ag-chave", style: "margin-bottom:12px" }, comArquivos,
        el("span", {}, el("b", {}, t("Restaurar também fotos, termos e anexos deste momento")),
          el("small", { class: "muted" }, arq ? (arq.disponivel ? t("A pasta de arquivos volta exatamente como estava nesta data.")
            : t("O backup de arquivos deste momento não está mais completo na pasta."))
            : t("Este backup foi feito sem os arquivos. Eles continuam como estão hoje.")))),
      el("div", { class: "card", style: "background:var(--md-sys-color-surface-container)" },
        el("p", { style: "margin:0 0 10px;font-weight:600" }, t("Esta ação substitui TODOS os dados atuais.")),
        el("p", { class: "muted", style: "margin:0;font-size:13px" },
          t("Antes de restaurar, o sistema faz um backup do estado atual (banco e arquivos): se algo der errado, dá para voltar. Todos os usuários serão desconectados e precisarão entrar novamente.")),
      ),
      el("div", { class: "field", style: "margin-top:16px" }, el("label", {}, t("Confirme sua senha")), senha),
      el("div", { class: "field" }, el("label", {}, t("Digite RESTAURAR para confirmar")), conf),
    ),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Restaurar agora"), variant: "danger", onClick: async (close) => {
        if (!validacao.ok) { toast(t("O backup não passou na validação")); return; }
        if (!senha.value || conf.value.trim().toUpperCase() !== "RESTAURAR") {
          toast(t("Informe a senha e digite RESTAURAR")); return;
        }
        try {
          const r = await api.post("/admin/backups/restaurar", {
            arquivo: item.arquivo, senha: senha.value, confirmacao: conf.value.trim(),
            restaurar_arquivos: comArquivos.checked,
          });
          close();
          if (!r.ok) { toast(tServidor(r.mensagem) || t("Falha na restauração")); return; }
          // Sessões foram invalidadas: volta para o login.
          state.logout();
          toast(t("Backup restaurado. Entre novamente."));
          setTimeout(() => { location.href = "/"; }, 1200);
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
}

// ---------------------------------------------------------------------------
// CSV total
// ---------------------------------------------------------------------------
async function importarCsv() {
  const arquivo = el("input", { type: "file", accept: ".zip" });
  const atualizar = el("input", { type: "checkbox" });
  const resultadoBox = el("div", { class: "mt" });

  async function enviar(close, aplicar) {
    const file = arquivo.files[0];
    if (!file) { toast(t("Selecione o arquivo .zip exportado pelo sistema")); return; }
    const fd = new FormData();
    fd.append("file", file);
    const url = `/api/v1/admin/importar?dry_run=${aplicar ? "false" : "true"}&atualizar=${atualizar.checked}`;
    try {
      const res = await fetch(url, { method: "POST", headers: { Authorization: "Bearer " + state.access }, body: fd });
      const dados = await res.json();
      if (!res.ok) throw erroDeResposta(res.status, dados);
      const linhas = Object.entries(dados.tabelas || {})
        .filter(([, v]) => v.novos || v.duplicados || v.ignorados)
        .map(([k, v]) => el("div", { class: "list-row" },
          el("div", { class: "list-main" }, el("div", { class: "list-title" }, k),
            el("div", { class: "list-sub" }, t("novos: {novos} · duplicados: {duplicados} · ignorados: {ignorados}", { novos: v.novos, duplicados: v.duplicados, ignorados: v.ignorados }))),
        ));
      resultadoBox.innerHTML = "";
      resultadoBox.append(
        el("p", { style: "font-weight:600" }, dados.mensagem || ""),
        ...(linhas.length ? linhas : [el("p", { class: "muted" }, t("Nada a importar."))]),
        dados.dry_run ? el("p", { class: "muted", style: "font-size:13px" }, t("Nada foi alterado. Clique em “Aplicar importação” para gravar.")) : null,
      );
      if (!dados.dry_run) toast(t("Importação aplicada"));
    } catch (e) { mostrarErro(e); }
  }

  dialog({
    title: t("Importar CSV total"),
    body: el("div", {},
      el("p", { class: "muted" }, t("Envie o arquivo .zip gerado em “Exportar CSV total”. O sistema valida antes de gravar e ignora registros duplicados pela chave de cada entidade (patrimônio, SKU, e-mail, nome…).")),
      el("div", { class: "field" }, el("label", {}, t("Arquivo .zip")), arquivo),
      el("label", { class: "switch" }, atualizar, t("Atualizar registros já existentes (em vez de apenas ignorar)")),
      resultadoBox,
    ),
    wide: true,
    actions: [
      { label: t("Fechar"), variant: "text" },
      { label: t("Simular"), variant: "outlined", onClick: (close) => enviar(close, false) },
      { label: t("Aplicar importação"), variant: "filled", onClick: (close) => enviar(close, true) },
    ],
  });
}

// ---------------------------------------------------------------------------
// Tela
// ---------------------------------------------------------------------------
const MOTIVO = {
  automatico: [t("Automático"), "ok"], manual: [t("Manual"), "info"],
  "pre-importacao": [t("Antes de importar"), "neutro"], "pre-exclusao-lote": [t("Antes de excluir em lote"), "neutro"],
  "pre-restore": [t("Antes de restaurar"), "aviso"], "pre-atualizacao": [t("Antes de atualizar"), "aviso"],
};
const DIAS = [t("Seg"), t("Ter"), t("Qua"), t("Qui"), t("Sex"), t("Sáb"), t("Dom")];
const FUSOS = ["America/Sao_Paulo", "America/Manaus", "America/Cuiaba", "America/Belem", "America/Fortaleza",
  "America/Recife", "America/Bahia", "America/Porto_Velho", "America/Rio_Branco", "America/Noronha", "UTC"];

const selo = (texto, tom) => el("span", { class: `ag-selo ${tom || ""}` }, texto);

function quando(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  const hoje = new Date();
  const amanha = new Date(hoje); amanha.setDate(hoje.getDate() + 1);
  const hora = d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === hoje.toDateString()) return t("hoje às {hora}", { hora });
  if (d.toDateString() === amanha.toDateString()) return t("amanhã às {hora}", { hora });
  return t("{d} às {hora}", { d: d.toLocaleDateString(LOCALE, { day: "2-digit", month: "2-digit" }), hora });
}

function haQuanto(iso) {
  if (!iso) return t("nunca");
  const min = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (min < 1) return t("agora");
  if (min < 60) return t("há {min} min", { min });
  const h = Math.round(min / 60);
  return h < 48 ? t("há {h} h", { h }) : t("há {n} dias", { n: Math.round(h / 24) });
}

/** Cópias do banco que a retenção escalonada mantém, com a frequência atual. */
function estimarCopias(cfg) {
  const porDia = (24 / cfg.intervalo_horas) * (cfg.dias_semana.length / 7);
  const todos = Math.round(cfg.manter_todos_dias * porDia);
  const diarios = Math.max(0, cfg.manter_diarios_dias - cfg.manter_todos_dias) * Math.min(1, porDia);
  const semanais = Math.max(0, (cfg.manter_semanais_dias - cfg.manter_diarios_dias) / 7);
  return Math.round(todos + diarios + semanais);
}

function cartaoSituacao(status, recarregar) {
  const ag = status.agendamento;
  const cfg = ag?.config;
  const espaco = status.espaco || {};
  const rodando = ag?.em_execucao;
  let tom = "ok";
  let titulo = t("Backup automático ativo");
  if (status.gravavel === false) { tom = "erro"; titulo = t("Pasta de backups indisponível"); }
  else if (!cfg?.ativo) { tom = "neutro"; titulo = t("Backup automático desligado"); }
  else if (ag.ultima_falha) { tom = "erro"; titulo = t("O último backup automático falhou"); }
  else if (ag.atrasado) { tom = "aviso"; titulo = t("Backup automático atrasado"); }
  if (rodando) { tom = "info"; titulo = t("Backup em andamento…"); }

  const dado = (rotulo, valor) => el("div", { class: "ag-dado" }, el("span", {}, rotulo), el("b", {}, valor));
  const rodar = el("button", { class: "btn filled small", disabled: !!rodando || status.gravavel === false,
    html: icon("download", 18) + " " + t("Fazer backup agora") });
  rodar.onclick = async () => {
    rodar.disabled = true;
    try {
      await api.post("/admin/backups/agendamento/executar", { arquivos_completo: false });
      toast(t("Backup iniciado. A tela atualiza sozinha."));
      setTimeout(recarregar, 1500);
    } catch (e) { mostrarErro(e); rodar.disabled = false; }
  };

  return el("section", { class: `card bk-situacao ${tom}` },
    el("div", { class: "row between", style: "align-items:flex-start;gap:12px;flex-wrap:wrap" },
      el("div", {},
        el("div", { class: "row", style: "gap:8px;align-items:center" },
          el("span", { class: `bk-ponto ${tom}` }), el("div", { class: "section-title", style: "margin:0" }, titulo)),
        el("div", { class: "muted", style: "font-size:13px;margin-top:4px" }, t("Pasta: {pasta}", { pasta: status.pasta || "—" }))),
      el("div", { class: "row", style: "flex-wrap:wrap" },
        el("button", { class: "btn outlined small", onclick: () => baixar("/api/v1/admin/exportar", "nexus-csv.zip"), html: icon("download", 18) + " " + t("Exportar CSV total") }),
        el("button", { class: "btn tonal small", onclick: () => importarCsv(), html: icon("add", 18) + " " + t("Importar CSV") }),
        rodar)),
    status.gravavel === false ? el("p", { role: "alert", style: "color:var(--cor-aviso);font-weight:600" }, tServidor(status.mensagem)) : null,
    ag?.ultima_falha ? el("p", { role: "alert", class: "bk-falha" },
      `${quando(ag.ultima_falha)}: ${tServidor(ag.falha_mensagem) || t("erro desconhecido")}`) : null,
    el("div", { class: "ag-dados", style: "margin-top:14px" },
      dado(t("Último backup"), ag?.ultimo_sucesso ? `${haQuanto(ag.ultimo_sucesso)}${ag.duracao_s != null ? ` · ${Math.max(1, Math.round(ag.duracao_s))} s` : ""}`
        : status.ultimo ? `${haQuanto(status.ultimo.criado_em)} (${t("manual")})` : t("nenhum")),
      dado(t("Próximo"), cfg?.ativo ? quando(ag.proximo) : t("desligado")),
      dado(t("Horários"), cfg?.ativo ? ag.horarios.join(" · ") : "—"),
      dado(t("Espaço usado"), t("{banco} banco · {arquivos} arquivos", { banco: bytes(espaco.banco), arquivos: bytes(espaco.arquivos) }))));
}

function cartaoAgendamento(ag, recarregar) {
  const cfg = { ...ag.config };
  const chave = (rotulo, descricao, marcado) => {
    const caixa = el("input", { type: "checkbox" });
    caixa.checked = !!marcado;
    return { caixa, linha: el("label", { class: "switch ag-chave" }, caixa, el("span", {}, el("b", {}, rotulo), el("small", { class: "muted" }, descricao))) };
  };
  const numero = (valor, min, max) => el("input", { type: "number", min: String(min), max: String(max), value: String(valor), class: "bk-num" });

  const ativo = chave(t("Fazer backup automático"), t("O próprio Nexus faz o backup nos horários abaixo. Se o servidor estiver desligado no horário, o backup roda assim que ele voltar."), cfg.ativo);
  const intervalo = el("select", {}, ...[1, 2, 3, 4, 6, 8, 12, 24].map((h) =>
    el("option", { value: String(h), selected: h === cfg.intervalo_horas }, h === 24 ? t("1 vez por dia") : t("a cada {h} h ({v}× por dia)", { h, v: 24 / h }))));
  const inicio = el("input", { type: "time", value: cfg.inicio });
  const fuso = el("select", {}, ...[...new Set([cfg.fuso, ...FUSOS])].map((f) =>
    el("option", { value: f, selected: f === cfg.fuso }, f.replace("America/", "").replace("_", " "))));
  const dias = new Set(cfg.dias_semana);
  const chipsDias = el("div", { class: "row", style: "gap:6px;flex-wrap:wrap" });
  const desenharDias = () => chipsDias.replaceChildren(...DIAS.map((nome, i) => el("button", {
    type: "button", class: `chip small ${dias.has(i) ? "selected" : ""}`, "aria-pressed": String(dias.has(i)),
    onclick: () => { if (dias.has(i)) dias.delete(i); else dias.add(i); desenharDias(); atualizar(); },
  }, nome)));

  const arquivos = chave(t("Incluir fotos, termos e anexos"), t("Incremental: em cada backup vão só os arquivos novos ou alterados. De tempos em tempos, um completo."), cfg.arquivos_ativo);
  const completoDias = numero(cfg.arquivos_completo_dias, 1, 365);
  const todos = numero(cfg.manter_todos_dias, 1, 365);
  const diarios = numero(cfg.manter_diarios_dias, 1, 3650);
  const semanais = numero(cfg.manter_semanais_dias, 1, 3650);
  const outros = numero(cfg.manter_outros ?? ag.manter_outros, 1, 1000);

  const previa = el("p", { class: "bk-previa" });
  function lerForm() {
    return {
      ativo: ativo.caixa.checked, intervalo_horas: Number(intervalo.value), inicio: inicio.value || "02:00",
      dias_semana: [...dias].sort(), fuso: fuso.value, arquivos_ativo: arquivos.caixa.checked,
      arquivos_completo_dias: Number(completoDias.value), manter_todos_dias: Number(todos.value),
      manter_diarios_dias: Number(diarios.value), manter_semanais_dias: Number(semanais.value),
      manter_outros: Number(outros.value) || null,
    };
  }
  function atualizar() {
    const f = lerForm();
    const [h, m] = f.inicio.split(":").map(Number);
    const horas = [];
    for (let k = 0; k < 24 / f.intervalo_horas; k++) {
      const minutos = (h * 60 + m + k * f.intervalo_horas * 60) % 1440;
      horas.push(`${String(Math.floor(minutos / 60)).padStart(2, "0")}:${String(minutos % 60).padStart(2, "0")}`);
    }
    horas.sort();
    const ultimoBanco = Number(ag.ultimo_arquivo ? (ag.espaco_ultimo || 0) : 0);
    previa.replaceChildren(
      el("b", {}, f.ativo ? t("Backups às {horas}", { horas: horas.join(", ") }) : t("Backup automático desligado")),
      f.ativo ? ` · ${f.dias_semana.length === 7 ? t("todos os dias") : f.dias_semana.map((d) => DIAS[d]).join(", ")}` : "",
      el("br"),
      t("Guarda cerca de {f} cópias do banco, cobrindo {manter_semanais_dias} dias.", { f: estimarCopias(f), manter_semanais_dias: f.manter_semanais_dias }),
      ultimoBanco ? " " + t("Com o tamanho atual, perto de {bytes}.", { bytes: bytes(ultimoBanco * estimarCopias(f)) }) : "");
  }
  [intervalo, inicio, fuso, completoDias, todos, diarios, semanais, outros].forEach((c) => c.addEventListener("input", atualizar));
  ativo.caixa.addEventListener("change", atualizar);
  desenharDias();
  atualizar();

  const salvar = el("button", { class: "btn filled", html: icon("check", 18) + " " + t("Salvar agendamento") });
  salvar.onclick = async () => {
    salvar.disabled = true;
    try {
      await api.put("/admin/backups/agendamento", lerForm());
      toast(t("Agendamento salvo."));
      recarregar();
    } catch (e) { mostrarErro(e); salvar.disabled = false; }
  };
  const completoAgora = el("button", { class: "btn text small", html: t("Fazer completo dos arquivos agora") });
  completoAgora.onclick = async () => {
    completoAgora.disabled = true;
    try {
      await api.post("/admin/backups/agendamento/executar", { arquivos_completo: true });
      toast(t("Backup completo iniciado."));
      setTimeout(recarregar, 1500);
    } catch (e) { mostrarErro(e); completoAgora.disabled = false; }
  };

  const linha = (...filhos) => el("div", { class: "bk-linha" }, ...filhos);
  return el("section", { class: "card bk-agenda" },
    el("div", { class: "section-title", style: "margin:0 0 12px" }, t("Agendamento")),
    ativo.linha,
    el("div", { class: "bk-grupo" },
      el("h4", {}, t("Quando")),
      linha(el("span", {}, t("Backup")), intervalo, el("span", {}, t("a partir das")), inicio, el("span", {}, t("fuso")), fuso),
      linha(el("span", {}, t("Nos dias")), chipsDias)),
    el("div", { class: "bk-grupo" },
      el("h4", {}, t("Fotos, termos e anexos")),
      arquivos.linha,
      linha(el("span", {}, t("Backup completo dos arquivos a cada")), completoDias, el("span", {}, t("dias")), completoAgora)),
    el("div", { class: "bk-grupo" },
      el("h4", {}, t("Por quanto tempo guardar")),
      linha(el("span", {}, t("Todos os backups dos últimos")), todos, el("span", {}, t("dias"))),
      linha(el("span", {}, t("Depois, um por dia até")), diarios, el("span", {}, t("dias"))),
      linha(el("span", {}, t("Depois, um por semana até")), semanais, el("span", {}, t("dias"))),
      linha(el("span", {}, t("Manuais e os feitos antes de importar, excluir, restaurar ou atualizar: os")), outros, el("span", {}, t("mais recentes"))),
      el("p", { class: "muted", style: "font-size:12.5px;margin:6px 0 0" },
        t("O backup automático mais recente nunca é apagado. Arquivos só saem quando nenhum backup do banco guardado depende deles."))),
    previa,
    el("div", { class: "row", style: "justify-content:flex-end" }, salvar));
}

function linhaBackup(b, dados, root, backupBloqueado) {
  const [rotulo, tom] = MOTIVO[b.motivo] || [b.motivo || t("Manual"), "neutro"];
  return el("div", { class: "list-row" },
    el("div", { class: "list-main" },
      el("div", { class: "list-title row", style: "gap:8px;flex-wrap:wrap;align-items:center" },
        el("span", {}, fmtDate(b.criado_em, true)), selo(rotulo, tom), b.arquivos ? selo(t("+ arquivos"), "info") : null,
        b.existe ? null : selo(t("arquivo ausente"), "erro")),
      el("div", { class: "list-sub" }, `${b.arquivo || "—"} · ${bytes(b.tamanho_bytes)}`),
      b.resumo ? el("div", { class: "list-sub" }, resumoTexto(b.resumo)) : null,
    ),
    el("div", { class: "row" },
      el("button", { class: "btn text small", onclick: async () => {
        let v;
        try { v = await validar(b); } catch (e) { mostrarErro(e); return; }
        dialog({
          title: t("Validação do backup"),
          body: el("div", {},
            el("p", { style: `font-weight:600;color:${v.ok ? "var(--cor-ok)" : "var(--md-sys-color-error)"}` }, tServidor(v.mensagem) || ""),
            v.resumo ? el("p", { class: "muted" }, resumoTexto(v.resumo)) : null,
            ...(v.avisos || []).map((a) => el("p", { style: "color:var(--cor-aviso);font-size:13px" }, `⚠ ${a}`)),
            blocoDiferencas(v.diferencas),
          ),
          actions: [{ label: t("Fechar"), variant: "text" }],
        });
      }, html: icon("check", 16) + " " + t("Validar") }),
      el("button", { class: "iconbtn", title: t("Baixar"), onclick: () => baixar(`/api/v1/admin/backups/${encodeURIComponent(b.arquivo)}/download`, b.arquivo), html: icon("download", 20) }),
      el("button", { class: "btn danger small", disabled: backupBloqueado, onclick: () => restaurar(b), html: t("Restaurar") }),
      dados.pode_excluir ? el("button", { type: "button", class: "btn outline small", disabled: backupBloqueado || !b.arquivo,
        "aria-label": t("Excluir backup {arquivo}", { arquivo: b.arquivo }), onclick: () => confirmarExclusao(b, root) },
      el("span", { "aria-hidden": "true", html: icon("trash", 16) }), t("Excluir")) : null,
    ));
}

let filtroAtual = "todos";
let relogio = null;

export async function renderBackups(root) {
  clearTimeout(relogio);
  const dados = await api.get("/admin/backups").catch((e) => { mostrarErro(e); return { status: {}, itens: [] }; });
  const status = dados.status || {};
  const itens = dados.itens || [];
  const arquivos = dados.arquivos || [];
  const backupBloqueado = status.gravavel === false;
  const recarregar = () => { if (root.isConnected) renderBackups(root); };
  if (status.agendamento && itens[0]) status.agendamento.espaco_ultimo = itens.find((b) => b.motivo === "automatico")?.tamanho_bytes || itens[0].tamanho_bytes;

  root.innerHTML = "";
  root.append(cartaoSituacao(status, recarregar));
  if (status.agendamento) root.append(cartaoAgendamento(status.agendamento, recarregar));

  // Banco
  const filtros = { todos: () => true, automatico: (b) => b.motivo === "automatico", manual: (b) => b.motivo === "manual",
    operacoes: (b) => String(b.motivo || "").startsWith("pre-") };
  const visiveis = itens.filter(filtros[filtroAtual] || filtros.todos);
  const contar = (f) => itens.filter(filtros[f]).length;
  const lista = el("section", { class: "card" },
    el("div", { class: "row between", style: "flex-wrap:wrap;gap:10px;margin-bottom:6px" },
      el("div", { class: "section-title", style: "margin:0" }, t("Backups do banco ({n})", { n: itens.length })),
      el("div", { class: "row", style: "gap:6px;flex-wrap:wrap" },
        ...[["todos", t("Todos")], ["automatico", t("Automáticos")], ["manual", t("Manuais")], ["operacoes", t("Antes de operações")]].map(([k, r]) =>
          el("button", { type: "button", class: `chip small ${filtroAtual === k ? "selected" : ""}`,
            onclick: () => { filtroAtual = k; recarregar(); } }, `${r} · ${contar(k)}`)),
        el("button", { class: "btn tonal small", disabled: backupBloqueado, onclick: async (e) => {
          e.currentTarget.disabled = true;
          try { await api.post("/admin/backups", { motivo: "manual" }); toast(t("Backup manual criado")); recarregar(); }
          catch (erro) { mostrarErro(erro); e.currentTarget.disabled = false; }
        }, html: icon("add", 18) + " " + t("Backup manual") }))));
  if (!visiveis.length) {
    lista.append(emptyState("download", t("Nenhum backup aqui"), status.agendamento?.config?.ativo
      ? t("O primeiro backup automático roda {proximo}.", { proximo: quando(status.agendamento.proximo) }) : t("Ligue o backup automático ou crie um backup manual.")));
  }
  visiveis.forEach((b) => lista.append(linhaBackup(b, dados, root, backupBloqueado)));
  if (itens.length || !backupBloqueado) root.append(lista);

  // Arquivos
  if (arquivos.length) {
    root.append(el("section", { class: "card" },
      el("div", { class: "section-title", style: "margin:0 0 6px" }, t("Fotos, termos e anexos ({n})", { n: arquivos.length })),
      el("p", { class: "muted", style: "font-size:13px;margin:0 0 8px" },
        t("Restaurados junto com o backup do banco do mesmo momento. Cada incremental depende do completo anterior.")),
      ...arquivos.map((m) => el("div", { class: "list-row" },
        el("div", { class: "list-main" },
          el("div", { class: "list-title row", style: "gap:8px;align-items:center" },
            el("span", {}, fmtDate(m.criado_em, true)),
            selo(m.tipo === "completo" ? t("Completo") : t("Incremental"), m.tipo === "completo" ? "ok" : "neutro"),
            m.existe ? null : selo(t("arquivo ausente"), "erro")),
          el("div", { class: "list-sub" }, m.tipo === "completo"
            ? t("{incluidos} arquivos · {tamanho_bytes}", { incluidos: m.incluidos, tamanho_bytes: bytes(m.tamanho_bytes) })
            : t("{incluidos} novos ou alterados · {n} apagados · {tamanho_bytes}", { incluidos: m.incluidos, n: m.removidos?.length || 0, tamanho_bytes: bytes(m.tamanho_bytes) }))))),
    ));
  }

  // Enquanto houver backup rodando, a tela se atualiza sozinha.
  if (status.agendamento?.em_execucao) relogio = setTimeout(recarregar, 4000);
}
