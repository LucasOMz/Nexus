/**
 * Administração → Sistema → Agente Nexus.
 *
 * ## O que esta tela faz
 *
 * 1. **Gera códigos de instalação** — e mostra o valor **uma única vez**.
 *    O banco guarda só o hash; se perder, gera outro.
 *
 * 2. **Lista os códigos** com usos restantes, validade e revogação.
 *
 * 3. **Fila de pendências** — máquinas que o agente encontrou e o servidor
 *    não reconheceu. É aqui que alguém escolhe o identificador.
 *
 * 4. **Máquinas registradas** — quando cada uma falou pela última vez.
 *
 * ## Por que o código aparece uma vez só
 *
 * É um segredo. Se pudesse ser relido, uma sessão de administrador
 * comprometida leria todos os códigos ativos. O mesmo tratamento da senha:
 * mostra na criação, guarda o hash, e não há "ver de novo".
 *
 * @module views/admin_agente
 */
import { api } from "../api.js";
import { el, toast, skeleton, emptyState, mostrarErro, dialog, confirmSheet } from "../ui.js";
import { plural, t, tServidor } from "../idioma.js";

const DIAS = [
  { valor: 1, rotulo: t("1 dia") },
  { valor: 3, rotulo: t("3 dias") },
  { valor: 7, rotulo: t("7 dias") },
  { valor: 30, rotulo: t("30 dias") },
];

/** Opções do intervalo de inventário, em minutos (o servidor aceita 15–1440). */
const INTERVALOS_INVENTARIO = [
  { valor: 15, rotulo: t("15 minutos") },
  { valor: 30, rotulo: t("30 minutos") },
  { valor: 60, rotulo: t("1 hora") },
  { valor: 120, rotulo: t("2 horas") },
  { valor: 240, rotulo: t("4 horas") },
  { valor: 360, rotulo: t("6 horas") },
  { valor: 720, rotulo: t("12 horas") },
  { valor: 1440, rotulo: t("24 horas") },
];

function rotuloMinutos(min) {
  const o = INTERVALOS_INVENTARIO.find((x) => x.valor === min);
  return o ? o.rotulo : `${min} min`;
}

/** Data legível — "expira em 3 dias" diz mais que um timestamp. */
function quando(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  const diff = d.getTime() - Date.now();
  const dias = Math.round(diff / 86400000);
  if (diff < 0) return t("expirado");
  if (dias > 1) return t("em {n} dias", { n: dias });
  const horas = Math.round(diff / 3600000);
  return horas > 1 ? t("em {n} h", { n: horas }) : t("em menos de 1 h");
}

/* =========================================================================
 * Tela: fila de aprovação, máquinas e configurações
 * ========================================================================= */

const VISOES = [
  ["fila", t("Fila de aprovação")],
  ["dispositivos", t("Máquinas")],
  ["recusados", t("Recusadas e revogadas")],
  ["config", t("Configurações")],
];

const ROTULO_ESTADO = {
  pendente: t("Aguardando"), aprovado: t("Reportando"), suspenso: t("Suspensa"),
  recusado: t("Recusada"), revogado: t("Revogada"), reconectando: t("Reconectando"),
};
const COR_ESTADO = { pendente: "aviso", aprovado: "ok", suspenso: "aviso", recusado: "erro", revogado: "erro", reconectando: "info" };
const PROTECAO = { tpm: t("Chave no TPM"), windows: t("Chave protegida pelo Windows"), arquivo: t("Chave em arquivo do sistema") };

function haQuanto(iso) {
  if (!iso) return t("nunca");
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 90) return t("agora");
  if (s < 3600) return t("há {n} min", { n: Math.round(s / 60) });
  if (s < 86400) return t("há {n} h", { n: Math.round(s / 3600) });
  return t("há {n} d", { n: Math.round(s / 86400) });
}

function parametros() {
  const q = (location.hash.split("?")[1] || "");
  return new URLSearchParams(q);
}

function selo(texto, cor) {
  return el("span", { class: `ag-selo ${cor || ""}` }, texto);
}

/** Uma linha "rótulo: valor" da ficha técnica do card. */
function dado(rotulo, valor, mono = false) {
  if (!valor && valor !== 0) return null;
  return el("div", { class: "ag-dado" },
    el("span", {}, rotulo), el("b", { class: mono ? "mono" : "" }, String(valor)));
}

export async function renderAgente(root) {
  root.innerHTML = "";
  const visao = { atual: parametros().get("ver") || "fila" };
  if (!VISOES.some(([k]) => k === visao.atual)) visao.atual = "fila";

  const metricas = el("div", { class: "ag-metricas" });
  const abas = el("div", { class: "segmented ag-abas", role: "tablist" });
  const corpo = el("div", { class: "ag-corpo" });
  root.append(
    el("p", { class: "muted ag-sub" },
      t("Cada máquina se identifica por uma chave própria, guardada no TPM quando existe. Máquinas novas entram na fila; as do domínio podem ser aprovadas sozinhas.")),
    metricas, abas, corpo,
  );

  async function pintarMetricas() {
    let r;
    try { r = await api.get("/admin/agente/resumo"); } catch { return; }
    const fila = r.pendentes + r.pendentes_agente_antigo;
    const cartao = (valor, rotulo, cor, alvo) => el("button", {
      type: "button", class: `ag-metrica ${cor || ""}`,
      onclick: () => trocar(alvo),
    }, el("b", {}, String(valor)), el("span", {}, rotulo));
    metricas.replaceChildren(
      cartao(fila, t("aguardando aprovação"), fila ? "aviso" : "", "fila"),
      cartao(r.aprovados, t("aprovadas · {reportando_24h} reportaram em 24 h", { reportando_24h: r.reportando_24h }), "ok", "dispositivos"),
      cartao(r.suspensos, t("suspensas"), r.suspensos ? "aviso" : "", "dispositivos"),
      cartao(r.legados, t("com agente 1.1 (token fixo)"), r.legados ? "info" : "", "dispositivos"),
    );
    const aba = abas.querySelector('[data-visao="fila"]');
    if (aba) aba.textContent = fila ? t("Fila de aprovação ({fila})", { fila }) : t("Fila de aprovação");
  }

  function trocar(chave) {
    visao.atual = chave;
    for (const b of abas.children) b.classList.toggle("active", b.dataset.visao === chave);
    desenhar();
  }

  for (const [chave, rotulo] of VISOES) {
    abas.append(el("button", {
      type: "button", "data-visao": chave, class: chave === visao.atual ? "active" : "",
      onclick: () => trocar(chave),
    }, rotulo));
  }

  async function desenhar() {
    corpo.replaceChildren(skeleton(4));
    pintarMetricas();
    try {
      if (visao.atual === "fila") await desenharFila(corpo, desenhar);
      else if (visao.atual === "dispositivos") await desenharMaquinas(corpo, desenhar, "ativos");
      else if (visao.atual === "recusados") await desenharMaquinas(corpo, desenhar, "recusados");
      else await desenharConfiguracoes(corpo);
    } catch (e) {
      corpo.replaceChildren(emptyState("settings", t("Não foi possível carregar"), e.message));
    }
  }

  await desenhar();
}

/* ------------------------------------------------------------------ fila */
async function desenharFila(corpo, recarregar) {
  const [r, antigos] = await Promise.all([
    api.get("/admin/agente/dispositivos", { situacao: "fila" }),
    api.get("/admin/agentes/pendentes").catch(() => []),
  ]);
  corpo.replaceChildren();
  if (!r.itens.length && !antigos.length) {
    corpo.append(emptyState("ativos", t("Nenhuma máquina aguardando"),
      t("Quando um agente se instalar numa máquina que não pode ser aprovada sozinha, ela aparece aqui.")));
    return;
  }
  for (const d of r.itens) corpo.append(cartaoFila(d, recarregar));
  if (antigos.length) {
    corpo.append(el("h3", { class: "ag-secao" }, t("Agente 1.1 — aguardando cadastro")));
    corpo.append(listaPendentesAntigos(antigos, recarregar));
  }
}

function sugestao(d) {
  const m = new Set(d.motivos.map((x) => x.codigo));
  if (m.has("serial_duplicado")) return t("Serial já pertence a outra máquina que reporta. Confira antes de aprovar: vincular aqui substitui a outra.");
  if (m.has("hostname_fora_do_padrao") || m.has("localidade_nao_cadastrada"))
    return t("Nome do computador fora do padrão das plantas. Informe a planta ao aprovar, ou recuse pedindo para renomear.");
  if (m.has("revogado_antes")) return t("Esta placa já teve o vínculo revogado. Aprove só se a máquina voltou a ser confiável.");
  if (m.has("ativo_existente") || m.has("reinstalacao")) return t("Ativo encontrado pelo serial. Aprovar vincula a ele e atualiza a ficha.");
  if (m.has("fora_do_dominio")) return t("Máquina fora do domínio. Confira o código de conferência na tela do agente antes de aprovar.");
  return t("Máquina nova. Aprovar cria o ativo com o inventário recebido.");
}

function cartaoFila(d, recarregar) {
  const graves = new Set(["serial_duplicado", "revogado_antes", "conta_ad_desativada"]);
  const avisos = new Set(["hostname_fora_do_padrao", "localidade_nao_cadastrada", "localidade_inativa",
    "localidade_conflitante", "sem_planta", "fora_do_dominio", "dominio_nao_permitido", "conta_ad_inexistente",
    "serial_invalido", "codigo_invalido", "ad_indisponivel", "ad_nao_configurado"]);
  return el("div", { class: "card ag-cartao" },
    el("div", { class: "ag-cartao-topo" },
      el("div", { class: "ag-icone" }, d.sistema === "linux" ? "🐧" : "🖥️"),
      el("div", { class: "ag-cartao-nome" },
        el("strong", {}, d.hostname || t("(sem nome)")),
        el("span", { class: "muted" }, [d.dominio || t("fora do domínio"), t("visto {quando}", { quando: haQuanto(d.visto_em) })].join(" · "))),
      el("div", { class: "ag-conferencia", title: t("Confira com o código mostrado na tela do agente") },
        el("span", {}, t("Conferência")), el("b", { class: "mono" }, d.codigo_conferencia)),
    ),
    el("div", { class: "ag-selos" },
      ...d.motivos.map((m) => selo(tServidor(m.rotulo), graves.has(m.codigo) ? "erro" : avisos.has(m.codigo) ? "aviso" : "info")),
      d.protecao ? selo(PROTECAO[d.protecao] || d.protecao, "neutro") : null),
    el("div", { class: "ag-dados" },
      dado("IP", d.ip, true), dado("MAC", d.mac, true), dado(t("Serial"), d.serial, true),
      dado(t("Modelo"), [d.fabricante, d.modelo].filter(Boolean).join(" ")), dado(t("Sistema"), d.so),
      dado(t("Usuário"), d.usuario), dado(t("Campanha"), d.campanha),
      dado(t("Ativo encontrado"), d.ativo ? (d.ativo.patrimonio || d.ativo.numero_serie) : null),
      dado(t("Planta sugerida"), d.planta ? d.planta.nome : null),
      d.conflito ? dado(t("Conflito com"), `${d.conflito.hostname || t("outra máquina")} · ${haQuanto(d.conflito.visto_em)}`) : null),
    el("p", { class: "ag-sugestao" }, sugestao(d)),
    el("div", { class: "ag-acoes" },
      el("button", { class: "btn text", onclick: () => recusar(d, recarregar) }, t("Recusar")),
      el("button", { class: "btn filled", onclick: () => aprovar(d, recarregar) }, t("Aprovar…"))),
  );
}

async function aprovar(d, recarregar) {
  const plantas = await api.get("/plantas/opcoes").catch(() => []);
  const temAtivo = !!d.ativo;
  const modo = el("div", { class: "segmented", style: "margin-bottom:14px" });
  const areaVincular = el("div", { class: "stack" });
  const areaCriar = el("div", { class: "stack" });
  let escolhido = d.ativo ? d.ativo.id : null;

  const busca = el("input", { class: "field", placeholder: t("Buscar patrimônio, serial ou modelo") });
  const resultados = el("div", { class: "ag-busca" });
  const resumoAtivo = el("p", { class: "muted", style: "margin:0" },
    d.ativo ? t("Selecionado: {patrimonio}", { patrimonio: d.ativo.patrimonio || d.ativo.numero_serie }) : t("Nenhum ativo selecionado."));
  let espera;
  busca.addEventListener("input", () => {
    clearTimeout(espera);
    espera = setTimeout(async () => {
      if (busca.value.trim().length < 2) { resultados.replaceChildren(); return; }
      const r = await api.get("/ativos", { dominio: "ti", search: busca.value.trim(), size: 8 }).catch(() => ({ items: [] }));
      resultados.replaceChildren(...(r.items || []).map((a) => el("button", {
        type: "button", class: "ag-busca-item",
        onclick: () => {
          escolhido = a.id;
          resumoAtivo.textContent = t("Selecionado: {patrimonio} · {modelo}", { patrimonio: a.patrimonio || a.numero_serie, modelo: a.modelo || "" });
          resultados.replaceChildren();
        },
      }, el("b", {}, a.patrimonio || a.numero_serie || `#${a.id}`), el("span", { class: "muted" }, ` ${a.modelo || ""}`))));
    }, 250);
  });
  areaVincular.append(busca, resultados, resumoAtivo);

  const selPlanta = el("select", { class: "field" },
    el("option", { value: "" }, t("Escolha a planta")),
    ...plantas.map((p) => el("option", { value: String(p.id) }, `${p.nome}${p.sigla ? ` (${p.sigla})` : ""}`)));
  if (d.planta) selPlanta.value = String(d.planta.id);
  const patrimonio = el("input", { class: "field", placeholder: t("Patrimônio (opcional)"), maxlength: "60" });
  areaCriar.append(
    el("label", { class: "ag-campo" }, el("span", {}, t("Planta")), selPlanta),
    el("label", { class: "ag-campo" }, el("span", {}, t("Patrimônio")), patrimonio),
    el("p", { class: "muted", style: "margin:0;font-size:12.5px" },
      t("O ativo nasce com o hardware que o agente já enviou.")),
  );

  let atual = temAtivo ? "vincular" : "criar";
  const pintar = () => {
    for (const b of modo.children) b.classList.toggle("active", b.dataset.m === atual);
    areaVincular.style.display = atual === "vincular" ? "" : "none";
    areaCriar.style.display = atual === "criar" ? "" : "none";
  };
  modo.append(
    el("button", { type: "button", "data-m": "vincular", onclick: () => { atual = "vincular"; pintar(); } }, t("Vincular a ativo existente")),
    el("button", { type: "button", "data-m": "criar", onclick: () => { atual = "criar"; pintar(); } }, t("Criar ativo novo")),
  );
  pintar();

  dialog({
    title: t("Aprovar {hostname}", { hostname: d.hostname || t("máquina") }),
    body: el("div", {},
      el("p", { class: "muted", style: "margin-top:0" },
        t("Confira se a tela do agente mostra o código {codigo_conferencia}.", { codigo_conferencia: d.codigo_conferencia })),
      modo, areaVincular, areaCriar),
    actions: [
      { label: t("Cancelar") },
      {
        label: t("Aprovar"), variant: "filled",
        onClick: async (fechar) => {
          const corpo = atual === "vincular"
            ? { acao: "vincular", ativo_id: escolhido }
            : { acao: "criar", planta_id: Number(selPlanta.value) || null, patrimonio: patrimonio.value.trim() || null };
          if (atual === "vincular" && !escolhido) { toast(t("Escolha o ativo.")); return; }
          if (atual === "criar" && !corpo.planta_id) { toast(t("Escolha a planta.")); return; }
          try {
            await api.post(`/admin/agente/dispositivos/${d.id}/aprovar`, corpo);
            fechar();
            toast(t("{hostname} aprovada. O agente começa a reportar no próximo contato.", { hostname: d.hostname || t("Máquina") }));
            recarregar();
          } catch (e) { mostrarErro(e); }
        },
      },
    ],
  });
}

function pedirMotivo(titulo, texto, rotulo, exemplo) {
  return new Promise((resolve) => {
    const campo = el("textarea", { class: "field", rows: "3", maxlength: "400", placeholder: exemplo });
    dialog({
      title: titulo,
      body: el("div", { class: "stack" }, el("p", { class: "muted", style: "margin:0" }, texto), campo),
      actions: [
        { label: t("Cancelar"), onClick: (f) => { f(); resolve(null); } },
        { label: rotulo, variant: "danger", onClick: (f) => { f(); resolve(campo.value.trim()); } },
      ],
    });
  });
}

async function recusar(d, recarregar) {
  const motivo = await pedirMotivo(t("Recusar {hostname}", { hostname: d.hostname || t("máquina") }),
    t("O motivo aparece na tela do agente, para quem estiver na máquina saber o que fazer."),
    t("Recusar"), t("Ex.: renomear para o padrão da planta (SMAT0001) e reinstalar"));
  if (motivo === null) return;
  try {
    await api.post(`/admin/agente/dispositivos/${d.id}/recusar`, { motivo: motivo || null });
    toast(t("Máquina recusada."));
    recarregar();
  } catch (e) { mostrarErro(e); }
}

/* -------------------------------------------------------------- máquinas */
async function desenharMaquinas(corpo, recarregar, situacao) {
  const busca = el("input", { class: "field", placeholder: t("Buscar hostname, serial, IP, MAC ou conferência"), style: "max-width:380px" });
  const lista = el("div", { class: "ag-lista" });
  const legadosArea = el("div", {});
  corpo.replaceChildren(busca, lista, legadosArea);

  async function carregar() {
    const r = await api.get("/admin/agente/dispositivos", { situacao, busca: busca.value.trim() || undefined });
    if (!r.itens.length) {
      lista.replaceChildren(el("p", { class: "muted" },
        situacao === "ativos" ? t("Nenhuma máquina com agente 1.2 aprovada ainda.") : t("Nenhuma máquina recusada ou revogada.")));
    } else {
      lista.replaceChildren(...r.itens.map((d) => linhaMaquina(d, recarregar)));
    }
  }
  let espera;
  busca.addEventListener("input", () => { clearTimeout(espera); espera = setTimeout(carregar, 250); });
  await carregar();

  if (situacao === "ativos") {
    const r = await api.get("/admin/agente/vinculos-antigos").catch(() => ({ itens: [], repetidos: 0 }));
    if (r.itens.length) {
      const titulo = el("div", { class: "ag-secao-topo" },
        el("h3", { class: "ag-secao" }, plural(r.itens.length, "Agente 1.1 · token fixo ({n} máquina)", "Agente 1.1 · token fixo ({n} máquinas)")));
      if (r.repetidos) {
        titulo.append(el("button", {
          class: "btn tonal small",
          onclick: async () => {
            if (!await confirmSheet(t("Limpar vínculos repetidos"),
              t("{repetidos}Cada máquina fica só com o vínculo que usou por último e continua reportando normalmente.", { repetidos: plural(r.repetidos, "{n} vínculo antigo de uma reinstalação anterior sai do histórico. ", "{n} vínculos antigos de reinstalações anteriores saem do histórico. ") }),
              { confirmLabel: t("Limpar"), danger: false })) return;
            try {
              const x = await api.post("/admin/agente/vinculos-antigos/limpar-repetidos", {});
              toast(plural(x.removidos, "{n} vínculo repetido removido.", "{n} vínculos repetidos removidos."));
              recarregar();
            } catch (e) { mostrarErro(e); }
          },
        }, plural(r.repetidos, "Limpar {n} repetido", "Limpar {n} repetidos")));
      }
      legadosArea.append(titulo,
        el("p", { class: "muted", style: "font-size:12.5px;margin:-4px 0 10px" },
          t("Ao atualizar para o 1.2, cada uma migra sozinha para a chave do dispositivo, sem passar pela fila.")),
        el("div", { class: "ag-lista" }, ...r.itens.map((maq) => linhaAntiga(maq, recarregar))));
    }
  }
}

function linhaAntiga(maq, recarregar) {
  const nome = maq.hostname || maq.patrimonio || `ativo ${maq.ativo_id}`;
  return el("div", { class: "ag-linha" },
    el("div", { class: "ag-linha-nome" },
      el("a", { href: `#/ativos?id=${maq.ativo_id}`, class: "ag-link" }, el("strong", {}, nome)),
      el("span", { class: "muted" }, [maq.patrimonio, maq.serial, maq.ultimo_ip].filter(Boolean).join(" · "))),
    selo(t("Agente 1.1"), "info"),
    maq.repetidos ? selo(plural(maq.repetidos, "+{n} vínculo antigo", "+{n} vínculos antigos"), "aviso") : null,
    el("span", { class: "muted ag-visto" }, haQuanto(maq.ultimo_uso_em)),
    el("div", { class: "ag-linha-acoes" },
      el("button", {
        class: "btn text small",
        onclick: async () => {
          if (!await confirmSheet(t("Forçar reconexão de {nome}", { nome }),
            t("Todos os vínculos desta máquina saem do histórico. Com o agente 1.2 ela se inscreve de novo sozinha (a mesma máquina volta como reinstalação); com o agente 1.1, só volta com um novo código de instalação."),
            { confirmLabel: t("Forçar reconexão"), danger: false })) return;
          try { await api.post(`/admin/agente/vinculos-antigos/${maq.token_id}/reconectar`, {}); toast(t("Vínculos removidos. A máquina vai se conectar de novo.")); recarregar(); }
          catch (e) { mostrarErro(e); }
        },
      }, t("Forçar reconexão"))));
}

function linhaMaquina(d, recarregar) {
  const acoes = [];
  const botao = (rotulo, fn, classe = "btn text small") => el("button", { class: classe, onclick: fn }, rotulo);
  const transicao = async (acao, corpoReq, msg) => {
    try { await api.post(`/admin/agente/dispositivos/${d.id}/${acao}`, corpoReq || {}); toast(msg); recarregar(); }
    catch (e) { mostrarErro(e); }
  };
  if (d.estado === "aprovado") {
    acoes.push(botao(t("Suspender"), async () => {
      const motivo = await pedirMotivo(t("Suspender {hostname}", { hostname: d.hostname }), t("A máquina para de reportar até ser reativada."), t("Suspender"), t("Ex.: em manutenção"));
      if (motivo !== null) transicao("suspender", { motivo: motivo || null }, t("Máquina suspensa."));
    }));
  }
  if (d.estado === "suspenso") acoes.push(botao(t("Reativar"), () => transicao("reativar", null, t("Máquina reativada."))));
  if (d.estado === "aprovado" || d.estado === "suspenso") {
    acoes.push(botao(d.suspender_por_ad ? t("Não suspender pelo AD") : t("Voltar a seguir o AD"), async () => {
      const excecao = d.suspender_por_ad;
      if (!await confirmSheet(excecao ? t("Exceção do AD para {hostname}", { hostname: d.hostname || t("máquina") }) : t("{hostname} volta a seguir o AD", { hostname: d.hostname || t("Máquina") }),
        excecao ? t("Esta máquina continua reportando mesmo se a conta do computador for desativada no AD.")
          : t("Se a conta do computador for desativada no AD, a máquina para de reportar até ser reativada."),
        { confirmLabel: excecao ? t("Criar exceção") : t("Seguir o AD"), danger: false })) return;
      try {
        await api.put(`/admin/agente/dispositivos/${d.id}/ad`, { suspender_por_ad: !excecao });
        toast(excecao ? t("Exceção criada: esta máquina não é suspensa pelo AD.") : t("A máquina volta a seguir a regra do AD."));
        recarregar();
      } catch (e) { mostrarErro(e); }
    }));
    acoes.push(botao(t("Forçar reconexão"), async () => {
      if (!await confirmSheet(t("Forçar reconexão de {hostname}", { hostname: d.hostname || t("máquina") }),
        t("O agente descarta a chave atual e se inscreve de novo em 1 a 2 minutos. A mesma máquina volta como reinstalação do mesmo ativo e esta linha é substituída pela nova conexão."),
        { confirmLabel: t("Forçar reconexão"), danger: false })) return;
      transicao("reconectar", null, t("Reconexão solicitada. O agente se inscreve de novo em instantes."));
    }));
  }
  if (d.estado === "recusado") acoes.push(botao(t("Voltar para a fila"), () => transicao("reconsiderar", null, t("Máquina de volta à fila."))));
  if (!["aprovado", "suspenso"].includes(d.estado)) {
    acoes.push(botao(t("Excluir do histórico"), async () => {
      if (!await confirmSheet(t("Excluir {hostname} do histórico", { hostname: d.hostname || t("máquina") }),
        t("O registro desta conexão é apagado. Se o agente ainda estiver instalado, ele se inscreve de novo e passa pela avaliação normal."), { confirmLabel: t("Excluir"), danger: true })) return;
      try { await api.del(`/admin/agente/dispositivos/${d.id}`); toast(t("Removida do histórico.")); recarregar(); }
      catch (e) { mostrarErro(e); }
    }));
  }
  if (!["revogado", "reconectando"].includes(d.estado)) {
    acoes.push(botao(t("Revogar"), async () => {
      const motivo = await pedirMotivo(t("Revogar {hostname}", { hostname: d.hostname }),
        t("A chave desta máquina deixa de valer. Uma nova instalação na mesma placa precisará de aprovação manual."),
        t("Revogar"), t("Ex.: equipamento descartado"));
      if (motivo !== null) transicao("revogar", { motivo: motivo || null }, t("Vínculo revogado."));
    }));
  }
  const sub = [d.ip, d.so, d.ativo ? (d.ativo.patrimonio || d.ativo.numero_serie) : null, d.planta?.sigla].filter(Boolean).join(" · ");
  return el("div", { class: "ag-linha" },
    el("div", { class: "ag-linha-nome" },
      d.ativo
        ? el("a", { href: `#/ativos?id=${d.ativo.id}`, class: "ag-link" }, el("strong", {}, d.hostname || t("(sem nome)")))
        : el("strong", {}, d.hostname || t("(sem nome)")),
      el("span", { class: "muted" }, sub)),
    selo(d.suspenso_por_ad ? t("Desativada no AD") : ROTULO_ESTADO[d.estado] || d.estado, COR_ESTADO[d.estado]),
    d.protecao === "tpm" ? selo("TPM", "neutro") : null,
    (d.estado === "aprovado" || d.estado === "suspenso") && !d.suspender_por_ad ? selo(t("Exceção do AD"), "neutro") : null,
    el("span", { class: "muted ag-visto", title: tServidor(d.motivo_estado) || "" }, haQuanto(d.visto_em)),
    el("div", { class: "ag-linha-acoes" }, ...acoes),
  );
}

function listaPendentesAntigos(pendentes, recarregar) {
  const caixa = el("div", { class: "ag-lista" });
  for (const p of pendentes) {
    const campo = el("input", { class: "field", placeholder: t("Patrimônio ou serial correto"), style: "max-width:240px" });
    caixa.append(el("div", { class: "ag-linha" },
      el("div", { class: "ag-linha-nome" },
        el("strong", {}, p.hostname || t("(sem hostname)")),
        el("span", { class: "muted" }, [tServidor(p.motivo), p.serial_bruto, p.mac, p.ip, p.basico?.modelo].filter(Boolean).join(" · "))),
      campo,
      el("div", { class: "ag-linha-acoes" },
        el("button", {
          class: "btn outline small",
          onclick: async () => {
            const valor = campo.value.trim();
            if (!valor) { toast(t("Informe o identificador.")); return; }
            try { await api.post(`/admin/agentes/pendentes/${p.id}`, { patrimonio: valor, numero_serie: valor }); toast(t("Ativo criado.")); recarregar(); }
            catch (e) { mostrarErro(e); }
          },
        }, t("Cadastrar")),
        el("button", {
          class: "btn text small",
          onclick: async () => {
            try { await api.post(`/admin/agentes/pendentes/${p.id}`, { ignorar: true }); toast(t("Pendência ignorada.")); recarregar(); }
            catch (e) { mostrarErro(e); }
          },
        }, t("Ignorar"))),
    ));
  }
  return caixa;
}

/* --------------------------------------------------------- configurações */
function chave(rotulo, descricao, marcado) {
  const caixa = el("input", { type: "checkbox" });
  caixa.checked = !!marcado;
  const linha = el("label", { class: "switch ag-chave" }, caixa,
    el("span", {}, el("b", {}, rotulo), el("small", { class: "muted" }, descricao)));
  return { linha, caixa };
}

async function desenharPolitica(alvo) {
  const pol = await api.get("/admin/agente/politica");
  const auto = chave(t("Aprovação automática"),
    t("Aprova sozinho quem atende às regras abaixo. Desligado, toda máquina nova passa pela fila."), pol.aprovacao_automatica);
  const dominios = el("textarea", {
    class: "field", rows: "3", placeholder: "empresa.local\ncorp.empresa.com.br",
  });
  dominios.value = (pol.dominios || []).join("\n");
  const verificarAd = chave(t("Exigir conta de computador ativa no AD"),
    pol.ad_configurado ? t("Confere no AD se o computador existe e não está desativado.")
      : t("O AD não está configurado: com esta opção ligada, as máquinas do domínio esperam na fila."), pol.verificar_conta_ad);
  const comCodigo = chave(t("Aprovar quem instalou com código de instalação válido"),
    t("Útil para máquinas fora do domínio instaladas pela própria TI."), pol.aprovar_com_codigo);
  const exigirCodigo = chave(t("Exigir código de instalação"),
    t("Sem código, o agente nem entra na fila. Bom para impedir instalações avulsas."), pol.exigir_codigo);
  const reinstalacao = chave(t("Aprovar reinstalação da mesma máquina"),
    t("Mesma placa (UUID e serial) que já estava aprovada: formatou ou reinstalou o agente."), pol.aprovar_reinstalacao);
  const suspender = chave(t("Suspender quando o computador for desativado no AD"),
    t("A máquina para de reportar e volta sozinha se for reativada. Exceções por máquina ficam na aba Máquinas."),
    pol.suspender_ad_desativado);
  const legado = chave(t("Aceitar agentes 1.1 (token fixo)"),
    t("Mantenha ligado até atualizar toda a frota. Ao atualizar, cada máquina migra sozinha para a chave."),
    pol.aceitar_token_legado);

  const pintarDependencias = () => {
    for (const c of [dominios, verificarAd.caixa, comCodigo.caixa]) c.disabled = !auto.caixa.checked;
  };
  auto.caixa.addEventListener("change", pintarDependencias);
  pintarDependencias();

  const salvar = el("button", {
    class: "btn outline",
    onclick: async (ev) => {
      const bt = ev.currentTarget;
      bt.disabled = true;
      try {
        await api.put("/admin/agente/politica", {
          aprovacao_automatica: auto.caixa.checked, dominios: dominios.value,
          verificar_conta_ad: verificarAd.caixa.checked, aprovar_com_codigo: comCodigo.caixa.checked,
          exigir_codigo: exigirCodigo.caixa.checked, aprovar_reinstalacao: reinstalacao.caixa.checked,
          suspender_ad_desativado: suspender.caixa.checked, aceitar_token_legado: legado.caixa.checked,
        });
        toast(t("Regras salvas. A fila é reavaliada no próximo contato de cada máquina."));
      } catch (e) { mostrarErro(e); }
      finally { bt.disabled = false; }
    },
  }, t("Salvar regras"));

  alvo.append(el("div", { class: "card ag-config" },
    el("h3", {}, t("Aprovação de máquinas")),
    el("div", { class: "ag-config-grade" },
      el("div", { class: "stack" },
        auto.linha,
        el("label", { class: "ag-campo" },
          el("span", {}, t("Domínios permitidos na aprovação automática")),
          dominios,
          el("small", { class: "muted" }, t("Um por linha. Vazio aceita qualquer domínio; subdomínios contam."))),
        verificarAd.linha, comCodigo.linha),
      el("div", { class: "stack" },
        reinstalacao.linha, exigirCodigo.linha, suspender.linha, legado.linha)),
    el("div", { class: "ag-config-rodape" },
      el("span", { class: "muted" },
        t("Serial duplicado, placa revogada antes e hostname fora do padrão sempre passam pela fila.")),
      salvar),
  ));
}

async function desenharConfiguracoes(corpo) {
  corpo.replaceChildren();
  await desenharPolitica(corpo);
  const alvo = el("div", {});
  corpo.append(alvo);
  await desenharConfiguracoesAntigas(alvo);
}

async function desenharConfiguracoesAntigas(alvo) {
  const desenhar = async () => {
    let codigos = [];
    let senhaDefinida = false;
    let config = null;
    try {
      const [c, s] = await Promise.all([
        api.get("/admin/agentes/codigos").catch(() => []),
        api.get("/admin/agentes/senha").catch(() => ({ definida: false })),
      ]);
      config = await api.get("/admin/config").catch(() => null);
      codigos = c;
      senhaDefinida = !!(s && s.definida);
    } catch (e) {
      alvo.innerHTML = "";
      alvo.append(emptyState("settings", t("Não foi possível carregar"), e.message));
      return;
    }

    alvo.innerHTML = "";

    // ---------------------------------------------------- intervalos de coleta
    //
    // Os dois números vão na resposta de cada envio do agente: mudar aqui vale
    // para toda a frota no ciclo seguinte, sem reinstalar nada.
    const atualMin = Number(config && config.intervalo_inventario_minutos) || 60;
    const opcoesInv = INTERVALOS_INVENTARIO.some((o) => o.valor === atualMin)
      ? INTERVALOS_INVENTARIO
      : [...INTERVALOS_INVENTARIO, { valor: atualMin, rotulo: t("{atualMin} min", { atualMin }) }]
          .sort((a, b) => a.valor - b.valor);
    const selectInventario = el("select", { class: "field", style: "max-width:180px" },
      ...opcoesInv.map((o) => el("option", { value: String(o.valor) }, o.rotulo)));
    selectInventario.value = String(atualMin);

    const campoHoras = el("input", {
      class: "field",
      type: "number",
      min: "1",
      max: "168",
      value: String((config && config.intervalo_software_horas) || 1),
      style: "max-width:120px",
    });

    const salvarIntervalos = el("button", {
      class: "btn tonal",
      onclick: async (ev) => {
        const bt = ev.currentTarget;
        const horas = Math.round(Number(campoHoras.value));
        if (!(horas >= 1 && horas <= 168)) {
          toast(t("Softwares: informe de 1 a 168 horas."));
          return;
        }
        bt.disabled = true;
        try {
          const minutos = Number(selectInventario.value);
          await api.put("/admin/config", {
            intervalo_inventario_minutos: minutos,
            intervalo_software_horas: horas,
          });
          toast(t("Coleta a cada {minutos} · softwares a cada {horas} h", { minutos: rotuloMinutos(minutos), horas }));
          await desenhar();
        } catch (e) {
          mostrarErro(e);
        } finally {
          bt.disabled = false;
        }
      },
    }, t("Salvar"));

    alvo.append(el("div", { class: "card", style: "margin-bottom:16px" },
      el("h3", { style: "margin:0 0 6px;font-size:15px" }, t("Coleta do agente")),
      el("p", { class: "muted", style: "margin:0 0 12px;font-size:13px" },
        t("De quanto em quanto tempo cada máquina envia o inventário de hardware e a lista de programas. Vale para toda a frota a partir do próximo envio de cada máquina — sem reinstalar. A coleta imediata pela ficha do ativo continua disponível a qualquer momento.")),
      el("div", { class: "row wrap", style: "gap:8px 24px;align-items:flex-end" },
        el("label", { style: "display:grid;gap:4px;font-size:13px" },
          el("span", { class: "muted" }, t("Inventário de hardware")),
          selectInventario),
        el("label", { style: "display:grid;gap:4px;font-size:13px" },
          el("span", { class: "muted" }, t("Softwares instalados (horas)")),
          campoHoras),
        salvarIntervalos)));

    // ------------------------------------------------------------ gerar
    const campoRotulo = el("input", {
      class: "field", placeholder: t("Ex.: lote-novembro"),
      style: "margin-bottom:8px",
    });
    const selectDias = el("select", { class: "field", style: "margin-bottom:8px" },
      ...DIAS.map((d) => el("option", { value: String(d.valor) }, d.rotulo)));
    selectDias.value = "7";
    const campoUsos = el("input", {
      class: "field", type: "number", min: "1", value: "1",
      style: "margin-bottom:8px",
    });

    // Onde o código gerado aparece — uma vez só.
    const areaCodigo = el("div", {});

    const botaoGerar = el("button", {
      class: "btn outline",
      onclick: async (ev) => {
        const bt = ev.currentTarget;
        bt.disabled = true;
        bt.textContent = t("Gerando…");
        try {
          const r = await api.post("/admin/agentes/codigos", {
            rotulo: campoRotulo.value.trim() || null,
            dias: Number(selectDias.value),
            usos_max: Number(campoUsos.value) || 1,
          });
          areaCodigo.innerHTML = "";
          areaCodigo.append(
            el("div", {
              class: "card",
              style: "margin-top:12px;border:1px solid var(--md-sys-color-primary, #6750a4)",
            },
              el("p", { class: "muted", style: "margin:0 0 6px;font-size:12.5px" },
                t("Este código aparece uma única vez. Copie agora.")),
              el("div", {
                style: "font-family:monospace;font-size:22px;letter-spacing:1px;"
                  + "margin:6px 0 10px;user-select:all",
              }, r.codigo),
              el("div", { class: "row", style: "gap:8px;flex-wrap:wrap" },
                el("button", {
                  class: "btn tonal small",
                  onclick: async () => {
                    try {
                      await navigator.clipboard.writeText(r.codigo);
                      toast(t("Código copiado."));
                    } catch {
                      toast(t("Selecione e copie manualmente."));
                    }
                  },
                }, t("Copiar código")),
                el("button", {
                  class: "btn text small",
                  onclick: () => {
                    const cmd = `msiexec /i nexus-agente.msi /qn`
                      + ` SERVER=${location.origin} CODIGO=${r.codigo}`;
                    navigator.clipboard?.writeText(cmd);
                    toast(t("Comando de instalação copiado."));
                  },
                }, t("Copiar comando"))),
            ),
          );
          await desenhar();
        } catch (e) {
          mostrarErro(e);
        } finally {
          bt.disabled = false;
          bt.textContent = t("Gerar código");
        }
      },
    }, t("Gerar código"));

    alvo.append(el("div", { class: "card", style: "margin-bottom:16px" },
      el("b", {}, t("Novo código de instalação")),
      el("p", { class: "muted", style: "font-size:12.5px;margin:4px 0 12px" },
        t("Opcional no agente 1.2: identifica a campanha na fila e, se as regras permitirem, aprova sozinho quem instalou com ele. Obrigatório para o agente 1.1.")),
      campoRotulo, selectDias, campoUsos, botaoGerar,
      areaCodigo,
    ));

    // ------------------------------------------------------------ senha
    //
    // Senha do agente: autoriza trocar, pela bandeja, o servidor/vínculo de
    // uma máquina já vinculada. Validada no servidor A CADA tentativa, sem
    // cache na máquina — trocar aqui invalida a antiga na hora, em toda a
    // frota. Sem senha definida, a troca pela bandeja fica bloqueada.
    const campoSenha = el("input", {
      class: "field", type: "password",
      placeholder: senhaDefinida ? t("Nova senha (deixe vazio para manter)") : t("Definir senha"),
      style: "margin-bottom:8px",
    });

    const cartaoSenha = el("div", { class: "card", style: "margin-bottom:16px" },
      el("div", { class: "row between wrap", style: "gap:10px;align-items:center" },
        el("b", {}, t("Senha do agente")),
        el("span", { class: "chip" + (senhaDefinida ? "" : " aviso") },
          senhaDefinida ? t("definida") : t("não definida"))),
      el("p", { class: "muted", style: "font-size:12.5px;margin:4px 0 12px" },
        t("Exigida para trocar o servidor de uma máquina já vinculada pela janela do agente. Sem senha, essa troca fica bloqueada na estação — um administrador da máquina ainda pode usar \"agente.exe registrar\". Fechar o ícone não para a coleta e não pede senha. O agente consulta o servidor a cada tentativa — trocar aqui invalida a anterior imediatamente.")),
      campoSenha,
      el("div", { class: "row", style: "gap:8px;flex-wrap:wrap" },
        el("button", {
          class: "btn outline",
          onclick: async (ev) => {
            const bt = ev.currentTarget;
            const valor = campoSenha.value.trim();
            if (!valor) { toast(t("Digite a senha.")); return; }
            bt.disabled = true;
            try {
              await api.post("/admin/agentes/senha", { senha: valor });
              toast(t("Senha definida."));
              await desenhar();
            } catch (e) { mostrarErro(e); }
            finally { bt.disabled = false; }
          },
        }, t("Salvar senha")),
        senhaDefinida
          ? el("button", {
              class: "btn text small",
              onclick: async () => {
                if (!confirm(t("Remover a senha? A troca de vínculo pela bandeja fica bloqueada."))) return;
                try {
                  await api.post("/admin/agentes/senha", { senha: "" });
                  toast(t("Senha removida."));
                  await desenhar();
                } catch (e) { mostrarErro(e); }
              },
            }, t("Remover senha"))
          : null),
    );
    alvo.append(cartaoSenha);

    // ------------------------------------------------------------ codigos
    const cartaoCodigos = el("div", { class: "card", style: "margin-bottom:16px" },
      el("b", {}, t("Códigos gerados")));

    if (!codigos.length) {
      cartaoCodigos.append(el("p", { class: "muted", style: "margin:8px 0 0" },
        t("Nenhum código gerado ainda.")));
    } else {
      for (const c of codigos) {
        const restantes = Math.max(0, (c.usos_max || 0) - (c.usos_feitos || 0));
        cartaoCodigos.append(el("div", { class: "list-row" },
          el("div", { class: "list-main" },
            el("div", { class: "list-title", style: "font-family:monospace" },
              // O código completo, quando conhecido. Códigos criados antes da
              // coluna `codigo_valor` só têm o prefixo — e aí a tela pede
              // para gerar outro, em vez de mostrar um valor incompleto que
              // não serve para instalar nada.
              (c.codigo || (t("{prefixo}… (antigo, gere outro)", { prefixo: c.prefixo })))
              + (c.rotulo ? " · " + c.rotulo : "")),
            el("div", { class: "list-sub" },
              `${c.usos_feitos}/${c.usos_max} usados · ${restantes} restantes · `
              + `expira ${quando(c.expira_em)}`)),
          c.util
            ? el("button", {
                class: "btn text small",
                onclick: async () => {
                  if (!confirm(t("Revogar o código {prefixo}?", { prefixo: c.prefixo }))) return;
                  try {
                    await api.del(`/admin/agentes/codigos/${c.id}`);
                    toast(t("Código revogado."));
                    await desenhar();
                  } catch (e) { mostrarErro(e); }
                },
              }, t("Revogar"))
            : el("span", { class: "chip" }, c.revogado ? t("revogado") : t("inativo")),
        ));
      }
    }
    alvo.append(cartaoCodigos);

  };

  await desenhar();
}
