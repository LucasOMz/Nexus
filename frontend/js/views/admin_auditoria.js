/**
 * Administração → Auditoria → Logs.
 * Histórico imutável: quem fez, o que, quando e de qual IP.
 * @module views/admin_auditoria
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, emptyState, fmtDate, mostrarErro } from "../ui.js";
import { plural, t, tServidor } from "../idioma.js";

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

let pagina = 1;
const filtros = { usuario_id: "", acao: "", entidade: "", busca: "", inicio: "", fim: "" };

/** Mostra o diff (o que mudou) numa janela. */
function verDiff(log) {
  const diff = log.diff || {};
  const linhas = Object.entries(diff);
  dialog({
    title: `${tServidor(log.acao_rotulo)} — ${tServidor(log.entidade_rotulo)}`,
    wide: true,
    body: el("div", {},
      el("div", { class: "row between", style: "border-bottom:1px solid var(--md-sys-color-outline-variant);padding:8px 0" },
        el("span", { class: "muted" }, t("Quando")), el("span", {}, fmtDate(log.criado_em, true))),
      el("div", { class: "row between", style: "border-bottom:1px solid var(--md-sys-color-outline-variant);padding:8px 0" },
        el("span", { class: "muted" }, t("Quem")), el("span", {}, `${log.usuario_nome || "—"}${log.usuario_email ? ` (${log.usuario_email})` : ""}`)),
      el("div", { class: "row between", style: "border-bottom:1px solid var(--md-sys-color-outline-variant);padding:8px 0" },
        el("span", { class: "muted" }, t("Alvo")),
        el("span", {}, `${tServidor(log.entidade_rotulo)}${log.referencia ? ` — ${log.referencia}` : ""}${log.entidade_id ? ` (#${log.entidade_id})` : ""}`)),
      el("div", { class: "row between", style: "border-bottom:1px solid var(--md-sys-color-outline-variant);padding:8px 0" },
        el("span", { class: "muted" }, t("Origem (IP)")), el("span", { class: "mono" }, log.ip || "—")),
      linhas.length
        ? el("div", { style: "margin-top:14px" },
            el("div", { class: "muted", style: "font-size:13px;margin-bottom:6px" }, t("O que mudou:")),
            ...linhas.map(([k, v]) => el("div", { class: "row between", style: "padding:4px 0;gap:16px" },
              el("span", { class: "muted", style: "font-size:13px" }, k),
              el("span", { style: "font-size:13px;word-break:break-word;text-align:right" }, v === null ? "—" : JSON.stringify(v)))))
        : el("p", { class: "muted", style: "margin-top:14px" }, t("Este registro não guarda detalhes da alteração.")),
    ),
    actions: [{ label: t("Fechar"), variant: "text" }],
  });
}

/**
 * Painel de integridade da cadeia.
 *
 * O log diz quem fez o quê. Mas um log que pode ser **editado** não serve
 * para auditar — quem tem acesso ao banco apaga a linha que o incrimina.
 *
 * Cada entrada guarda o hash da anterior, e este painel confere a cadeia.
 * O botão é explícito (e não automático) porque a verificação percorre o log
 * inteiro: numa base grande, não é algo para rodar a cada abertura de tela.
 */
function painelIntegridade() {
  const caixa = el("div", { style: "margin-top:16px" });
  const botao = el("button", {
    class: "btn tonal", type: "button",
    onclick: async () => {
      botao.disabled = true;
      botao.textContent = t("Conferindo…");
      caixa.innerHTML = "";
      try {
        const d = await api.get("/admin/auditoria/integridade");
        caixa.append(resultadoIntegridade(d));
      } catch (e) {
        caixa.append(el("div", { class: "recado erro" }, e.message));
      }
      botao.disabled = false;
      botao.textContent = t("Conferir integridade");
    },
  }, t("Conferir integridade"));

  caixa.append(
    el("p", { class: "muted", style: "font-size:12.5px;margin:0 0 10px" },
      t("Confere a sequência e o conteúdo dos registros assinados e indica o primeiro ponto de falha.")),
    botao,
  );
  return caixa;
}

function resultadoIntegridade(d) {
  if (d.integra) {
    return el("div", { class: d.verificados ? "recado ok" : "recado" },
      el("b", {}, tServidor(d.mensagem)),
      d.sem_assinatura ? " " + plural(d.sem_assinatura, "{n} entrada sem assinatura.", "{n} entradas sem assinatura.") : "");
  }

  const e = d.entrada;
  return el("div", { class: "recado erro" },
    el("b", {}, t("A cadeia foi rompida.")),
    el("div", { style: "margin-top:6px" }, tServidor(d.mensagem)),
    e
      ? el("div", { style: "margin-top:8px;font-size:13px" },
          t("Entrada {id}: {acao} — {entidade}{v}{v2}", { id: e.id, acao: e.acao, entidade: e.entidade, v: e.entidade_id ? ` #${e.entidade_id}` : "", v2: e.created_at ? ` · ${fmtDate(e.created_at, true)}` : "" }))
      : null,
    el("div", { style: "margin-top:8px;font-size:12.5px" },
      plural(d.confirmados ?? 0, "{n} entrada anterior verificada.", "{n} entradas anteriores verificadas.")),
  );
}

async function renderLista(root, opcoes) {
  const alvo = root.querySelector("#auditoria-lista") || root;
  alvo.innerHTML = "";
  try {
    const query = { pagina, por_pagina: 50 };
    for (const [k, v] of Object.entries(filtros)) if (v) query[k] = v;

    const dados = await api.get("/admin/auditoria", query);
    if (!dados.itens.length) {
      alvo.append(emptyState("check", t("Nenhum registro"), t("Nada encontrado com esses filtros.")));
      return;
    }

    const lista = el("div", {});
    for (const log of dados.itens) {
      const linha = el("div", { class: "list-row", style: "cursor:pointer" },
        el("div", { class: "list-main" },
          el("div", { class: "list-title" }, `${tServidor(log.acao_rotulo)} ${tServidor(log.entidade_rotulo)}${log.referencia ? ` — ${log.referencia}` : ""}`),
          el("div", { class: "list-sub" },
            `${log.usuario_nome || "—"} · ${fmtDate(log.criado_em, true)}${log.ip ? ` · ${log.ip}` : ""}`),
        ),
        el("div", { class: "row" }, el("span", { class: "muted", style: "font-size:12px" }, t("ver detalhes"))),
      );
      linha.addEventListener("click", () => verDiff(log));
      lista.append(linha);
    }
    alvo.append(lista);

    const totalPaginas = Math.max(1, Math.ceil(dados.total / dados.por_pagina));
    alvo.append(el("div", { class: "pagination" },
      el("span", {}, plural(dados.total, "{n} registro — página {pagina} de {totalPaginas}", "{n} registros — página {pagina} de {totalPaginas}", { pagina: dados.pagina, totalPaginas })),
      el("button", { class: "iconbtn", disabled: pagina <= 1, onclick: () => { pagina--; renderLista(root, opcoes); }, html: icon("chevL") }),
      el("button", { class: "iconbtn", disabled: pagina >= totalPaginas, onclick: () => { pagina++; renderLista(root, opcoes); }, html: icon("chevR") }),
    ));
  } catch (e) {
    mostrarErro(e, t("carregar a auditoria"));
  }
}

/** A mesma consulta, como tela própria, para quem não é administrador. */
export async function renderHistorico(root) {
  ctx.setTitle(t("Histórico de alterações"));
  ctx.setFab(null);
  const alvo = el("div");
  root.replaceChildren(el("h1", { class: "page-title" }, t("Histórico de alterações")), alvo);
  await renderAuditoria(alvo);
}

export async function renderAuditoria(root) {
  pagina = 1;
  root.innerHTML = "";

  const [resumo, opcoes] = await Promise.all([
    api.get("/admin/auditoria/resumo").catch(() => ({})),
    api.get("/admin/auditoria/filtros").catch(() => ({ acoes: [], entidades: [], usuarios: [] })),
  ]);

  const selUsuario = el("select", {}, el("option", { value: "" }, t("Todos os usuários")),
    ...(opcoes.usuarios || []).map((u) => el("option", { value: u.id }, u.nome)));
  const selAcao = el("select", {}, el("option", { value: "" }, t("Todas as ações")),
    ...(opcoes.acoes || []).map((a) => el("option", { value: a.valor }, tServidor(a.rotulo))));
  const selEntidade = el("select", {}, el("option", { value: "" }, t("Todos os tipos")),
    ...(opcoes.entidades || []).map((e) => el("option", { value: e.valor }, tServidor(e.rotulo))));
  const campoBusca = el("input", { class: "search-input", placeholder: t("Buscar por IP, usuário ou conteúdo…") });
  const campoInicio = el("input", { type: "date" });
  const campoFim = el("input", { type: "date" });

  const aplicar = () => {
    filtros.usuario_id = selUsuario.value;
    filtros.acao = selAcao.value;
    filtros.entidade = selEntidade.value;
    filtros.busca = campoBusca.value.trim();
    filtros.inicio = campoInicio.value ? `${campoInicio.value}T00:00:00` : "";
    filtros.fim = campoFim.value ? `${campoFim.value}T23:59:59` : "";
    pagina = 1;
    renderLista(root, opcoes);
  };
  [selUsuario, selAcao, selEntidade, campoInicio, campoFim].forEach((c) => c.addEventListener("change", aplicar));
  let timer = null;
  campoBusca.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(aplicar, 350); });

  root.append(
    el("div", { class: "card" },
      el("div", { class: "section-title", style: "margin:0" }, t("Histórico de auditoria")),
      el("p", { class: "muted", style: "font-size:13px;margin:6px 0 0" },
        t("Registro imutável: o sistema só acrescenta linhas, nunca altera nem apaga. Mostra quem criou, alterou, excluiu, imprimiu ou gerou etiquetas — nos dois inventários.")),
      el("p", { style: "margin:14px 0 0;font-weight:600" },
        plural(resumo.total ?? 0, "{n} registro", "{n} registros") + " · " + t("{n} nos últimos 7 dias", { n: resumo.ultimos_7_dias ?? 0 })
        + (resumo.ultimo_em ? " · " + t("último em {data}", { data: fmtDate(resumo.ultimo_em, true) }) : "")),
      state.isAdmin ? painelIntegridade() : null,
    ),
    el("div", { class: "card" },
      el("div", { class: "form-grid" },
        el("div", { class: "field" }, el("label", {}, t("Usuário")), selUsuario),
        el("div", { class: "field" }, el("label", {}, t("Ação")), selAcao),
        el("div", { class: "field" }, el("label", {}, t("Tipo")), selEntidade),
        el("div", { class: "field" }, el("label", {}, t("Buscar")), campoBusca),
        el("div", { class: "field" }, el("label", {}, t("De")), campoInicio),
        el("div", { class: "field" }, el("label", {}, t("Até")), campoFim),
      ),
    ),
    el("div", { class: "card", id: "auditoria-lista" }),
  );

  await renderLista(root, opcoes);
}
