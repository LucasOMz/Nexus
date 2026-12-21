/**
 * Ficha do ativo — a página do equipamento (`#/ativos?id=`).
 *
 * À esquerda, o que identifica o equipamento e o que precisa de ação: com quem
 * está, onde foi lido pela última vez, garantia e termo. À direita, abas com
 * o detalhe: o que o agente coletou, programas, manutenções, histórico e
 * anexos. Os alertas saem do servidor (`/ativos/{id}/ficha`), para o critério
 * ser o mesmo em qualquer tela.
 * @module views/ativo_ficha
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { abrirTermoEntrega } from "../termos_entrega_ativo.js";
import { el, icon, toast, confirmSheet, emptyState, skeleton, fmtMoney, mostrarErro, STATUS_LABEL } from "../ui.js";
import { loadLookups } from "../lookups.js";
import { abrirDetalhes } from "./ativo_detalhes.js";
import { botaoAcoesAgente } from "./ativo_acoes_agente.js";
import { openForm as abrirManutencao } from "./manutencoes.js";
import {
  openForm, acaoQR, escolherDispositivo, alterarStatus, atribuir, excluirAtivo, abrirTransferencia,
  menuDeAcoes, diaMesAno, nomeEquipamento,
} from "./ativos.js";

const MANUT = { aberta: "Aberta", em_andamento: "Em andamento", concluida: "Concluída", cancelada: "Cancelada" };
const ICONE_DOMINIO = { ti: "ativos", impressora: "printerMonitor" };

function tempoAtras(iso) {
  if (!iso) return "nunca";
  const min = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));
  if (min < 1) return "agora";
  if (min < 60) return `há ${min} min`;
  const h = Math.round(min / 60);
  if (h < 24) return `há ${h} h`;
  const d = Math.round(h / 24);
  return d === 1 ? "ontem" : `há ${d} dias`;
}
const dataCurta = (iso) => (iso ? new Date(iso).toLocaleDateString("pt-BR") : "—");
const diaMes = (iso) => (iso ? new Date(iso).toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" }) : "");
const emDias = (n) => `${n} dia${n === 1 ? "" : "s"}`;
const tamanho = (b) => (b == null ? "" : b < 1024 ? `${b} B` : b < 1048576 ? `${Math.round(b / 1024)} KB` : `${(b / 1048576).toFixed(1)} MB`);

async function baixar(caminho, nome) {
  try {
    const url = await api.blob(caminho);
    const a = el("a", { href: url, download: nome });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  } catch (e) { mostrarErro(e, "baixar o arquivo"); }
}

export async function renderFichaAtivo(root, id) {
  ctx.setTitle("Ativo");
  ctx.setFab(null);
  root.replaceChildren(skeleton(6));

  let ativo; let ficha; let lookups; let plantas; let qr = null;
  try {
    [ativo, ficha, lookups, plantas] = await Promise.all([
      api.get(`/ativos/${id}`), api.get(`/ativos/${id}/ficha`), loadLookups(),
      api.get("/plantas/opcoes").catch(() => []),
    ]);
    if (!ficha.restrito) qr = await api.get(`/qrcode/${id}`).catch(() => null);
  } catch (e) {
    if (!root.isConnected) return;
    root.replaceChildren(
      el("a", { class: "fa-voltar", href: "#/ativos", html: icon("back", 16) + " Ativos" }),
      emptyState("ativos", "Ativo não encontrado", e.status === 404
        ? "Ele pode ter sido excluído, ou pertence a uma planta que você não acessa."
        : e.message));
    return;
  }
  if (!root.isConnected) return;

  const codigo = ativo.patrimonio || ativo.numero_serie;
  ctx.setTitle(codigo);
  const recarregar = () => renderFichaAtivo(root, id);
  const ehTI = ativo.dominio === "ti";
  const podeEditar = state.canWrite;
  const c = ficha.contagens;

  // --- Cabeçalho ----------------------------------------------------------
  const maisAcoes = el("button", { type: "button", class: "btn outline icone", title: "Mais ações",
    "aria-label": "Mais ações", "aria-haspopup": "menu", html: icon("dotsV", 18),
    onclick: (e) => menuDeAcoes(e.currentTarget, [
      podeEditar && ["Atribuir a alguém", "user", () => atribuir(ativo, lookups, () => {})],
      podeEditar && ["Alterar status", "alternar", () => alterarStatus(ativo)],
      podeEditar && state.podeModulo("manutencoes") && ["Abrir manutenção", "manutencoes", () => abrirManutencao(lookups, ativo)],
      podeEditar && ["QR Code e etiqueta", "qr", () => acaoQR(ativo)],
      ["Termo de entrega", "contract", () => abrirTermoEntrega(ativo.id)],
      ehTI && !ficha.restrito && ["Coleta completa do agente", "doc", () => abrirDetalhes(ativo)],
      state.canDelete && ["Excluir ativo", "trash", () => excluirAtivo(ativo), true],
    ]) });
  const cabecalho = el("div", { class: "fa-cab" },
    el("div", {},
      el("nav", { class: "fa-trilha", "aria-label": "Caminho" },
        el("a", { href: "#/ativos", html: icon("back", 16) + " Ativos" }), el("span", { "aria-hidden": "true" }, "/"),
        el("span", {}, codigo)),
      el("h1", { class: "page-title" }, nomeEquipamento(ativo)),
      el("p", { class: "page-sub" }, [ativo.patrimonio, ativo.numero_serie && `NS ${ativo.numero_serie}`, ficha.categoria,
        ativo.planta_sigla].filter(Boolean).join(" · "))),
    el("div", { class: "fa-acoes" },
      podeEditar ? el("button", { type: "button", class: "btn outline", html: icon("qr", 18) + " Imprimir etiqueta",
        onclick: () => escolherDispositivo([ativo]) }) : null,
      podeEditar ? el("button", { type: "button", class: "btn outline", html: icon("transferir", 18) + " Transferir",
        onclick: () => abrirTransferencia([ativo], lookups, plantas, recarregar) }) : null,
      podeEditar ? el("button", { type: "button", class: "btn filled", html: icon("edit", 18) + " Editar",
        onclick: () => openForm(ativo, lookups) }) : null,
      maisAcoes));

  // --- Coluna da esquerda -------------------------------------------------
  const r = ficha.responsavel;
  const statusTxt = STATUS_LABEL[ativo.status] || ativo.status;
  const situacao = r
    ? `com ${r.nome}${r.desde ? ` desde ${dataCurta(r.desde)}` : ""}`
    : ativo.status === "emprestado" && ativo.devolucao_prevista
      ? `devolução em ${diaMesAno(ativo.devolucao_prevista)}`
      : ativo.status === "estoque" ? "disponível para entrega" : "";
  const leitura = ficha.ultima_leitura;
  const local = ficha.local || "—";
  const aquisicao = ativo.forma_aquisicao === "locado" ? "Locado"
    : ativo.forma_aquisicao === "comprado"
      ? `Comprado${ativo.data_aquisicao ? ` · ${diaMesAno(ativo.data_aquisicao)}` : ""}`
      : ativo.data_aquisicao ? diaMesAno(ativo.data_aquisicao) : "Não informado";
  const valor = ativo.valor
    ? `${fmtMoney(ativo.valor)}${ficha.valor_contabil != null ? ` · contábil ${fmtMoney(ficha.valor_contabil)}` : ""}`
    : null;
  const abrirAnexos = () => selecionarAba("anexos");
  const nota = ativo.nota_fiscal
    ? el("span", {}, `NF ${ativo.nota_fiscal} `, c.anexos
      ? el("button", { type: "button", class: "fa-link-ic", title: "Ver anexos", "aria-label": "Ver anexos da nota",
        html: icon("arquivo", 15), onclick: abrirAnexos }) : null)
    : null;
  const par = (rotulo, valor) => (valor ? [el("dt", {}, rotulo), el("dd", {}, valor)] : []);

  const cartaoIdentidade = el("section", { class: "card fa-id" },
    el("div", { class: "fa-status" },
      el("span", { class: `fa-status-ic ${ativo.status}`, html: icon(ICONE_DOMINIO[ativo.dominio] || "ativos", 30) }),
      el("div", {}, el("b", {}, statusTxt), situacao ? el("span", {}, situacao) : null)),
    el("div", { class: "fa-qr" },
      qr ? el("button", { type: "button", class: "fa-qr-img", title: "Abrir QR Code e etiqueta", "aria-label": "Abrir QR Code e etiqueta",
        onclick: () => acaoQR(ativo) }, el("img", { src: qr.qr_data_url, alt: "" })) : null,
      el("div", {}, ...(leitura
        ? [el("span", { class: "muted" }, "Lido pela última vez"), el("b", {}, leitura.local || local),
          el("span", { class: "muted" }, `${leitura.contagem} · ${dataCurta(leitura.em)}`)]
        : [el("span", { class: "muted" }, "Nunca lido numa conferência"),
          el("span", { class: "muted" }, "Ao ser lido numa conferência, o local e a data aparecem aqui.")]))),
    el("dl", { class: "fa-dados" },
      ...par("Responsável", r ? [r.nome, r.departamento].filter(Boolean).join(" · ") : "—"),
      ...par("Local", ativo.dominio === "ti" || ativo.dominio === "impressora"
        ? el("span", {}, `${local} `, state.podeModulo("mapa") && local !== "—" && ativo.status !== "descartado"
          ? el("a", { class: "fa-link-ic", href: `#/mapa?ativo=${id}`, title: "Ver no mapa 3D",
            "aria-label": "Ver onde fica no mapa 3D", html: icon("cube3d", 15) }) : null)
        : local),
      ...par("Categoria", ficha.categoria || "—"),
      ...par("Aquisição", aquisicao),
      ...par("Valor", valor),
      ...par("Fornecedor", ficha.fornecedor),
      ...par("Nota fiscal", nota),
      ...(ficha.campos_extras || []).flatMap((c) => par(c.nome, c.valor)),
      ...par("Devolução", ativo.status === "emprestado" && ativo.devolucao_prevista ? diaMesAno(ativo.devolucao_prevista) : null),
    ));

  const g = ficha.garantia;
  let cartaoGarantia = null;
  if (g) {
    const tom = g.dias_restantes < 0 ? "erro" : g.dias_restantes <= 90 ? "aviso" : "ok";
    const prazo = g.dias_restantes < 0 ? `venceu há ${emDias(-g.dias_restantes)}`
      : g.dias_restantes === 0 ? "vence hoje" : `vence em ${emDias(g.dias_restantes)}`;
    const lembrar = g.lembrete_id
      ? el("a", { class: "btn outline fa-bloco", href: "#/kanban", html: icon("check", 18) + " Lembrete criado · ver atividade" })
      : ficha.pode_lembrete && podeEditar
        ? el("button", { type: "button", class: "btn outline fa-bloco", html: icon("calendario", 18) + " Lembrar de renovar",
          onclick: async (e) => {
            e.currentTarget.disabled = true;
            try {
              const res = await api.post(`/ativos/${id}/lembrete-garantia`, {});
              toast(`Atividade criada para ${new Date(res.prazo).toLocaleDateString("pt-BR")}`);
              recarregar();
            } catch (erro) { mostrarErro(erro, "criar o lembrete"); e.currentTarget.disabled = false; }
          } })
        : null;
    cartaoGarantia = el("section", { class: `card fa-garantia ${tom}` },
      el("div", { class: "fa-linha" }, el("h2", {}, "Garantia"), el("span", { class: "fa-prazo" }, prazo)),
      g.pct_decorrido != null ? el("div", { class: "fa-barra", role: "progressbar", "aria-label": "Tempo de garantia já usado",
        "aria-valuenow": String(Math.round(g.pct_decorrido)), "aria-valuemin": "0", "aria-valuemax": "100" },
      el("span", { style: `width:${g.pct_decorrido}%` })) : null,
      el("p", { class: "muted" }, `até ${diaMesAno(g.fim)}${g.anos ? ` · ${String(g.anos).replace(".", ",")} ano${g.anos === 1 ? "" : "s"}` : ""}`),
      lembrar);
  } else if (podeEditar) {
    cartaoGarantia = el("section", { class: "card fa-garantia neutro" },
      el("div", { class: "fa-linha" }, el("h2", {}, "Garantia"), el("span", { class: "muted" }, "não informada")),
      el("button", { type: "button", class: "btn outline fa-bloco", html: icon("edit", 18) + " Informar a garantia",
        onclick: () => openForm(ativo, lookups) }));
  }

  const t = ficha.termo;
  let cartaoTermo = null;
  if (t || (!ficha.restrito && ["em_uso", "emprestado"].includes(ativo.status))) {
    const assinado = t?.estado === "assinado";
    cartaoTermo = el("section", { class: "card fa-termo" },
      el("div", { class: "fa-linha" }, el("h2", {}, "Termo de responsabilidade"),
        el("span", { class: `bd ${assinado ? "b-verde" : "b-amarelo"}` }, t ? t.rotulo : "Pendente")),
      el("p", { class: "muted" },
        assinado ? `Assinado por ${t.colaborador} em ${dataCurta(t.em)} · ` : t?.colaborador ? `Para ${t.colaborador} · ` : "Atribua o equipamento para gerar o termo · ",
        assinado && t.entrega_id
          ? el("button", { type: "button", class: "fa-link", onclick: () => baixar(`/ativos/${id}/termo-entrega/${t.entrega_id}/pdf`, `termo-${codigo}.pdf`) }, "ver PDF")
          : el("button", { type: "button", class: "fa-link", onclick: () => abrirTermoEntrega(ativo.id) }, "abrir termo")));
  }

  // --- Abas ---------------------------------------------------------------
  const ABAS = [
    ["hardware", ehTI ? "Hardware" : "Impressora", ehTI ? "server" : "printerMonitor", null],
    ehTI && state.podeModulo("software") ? ["software", "Software", "software", c.software] : null,
    ["manutencoes", "Manutenções", "manutencoes", c.manutencoes],
    ["historico", "Histórico", "historico", c.historico],
    ["anexos", "Anexos", "arquivo", c.anexos],
  ].filter(Boolean);
  const abaPedida = new URLSearchParams(location.hash.split("?")[1] || "").get("aba");
  let abaAtual = ABAS.some((a) => a[0] === abaPedida) ? abaPedida : "hardware";
  const barra = el("div", { class: "fa-abas", role: "tablist", "aria-label": "Detalhes do ativo" });
  const painel = el("div", { class: "fa-painel", role: "tabpanel" });

  function selecionarAba(chave) {
    abaAtual = chave;
    history.replaceState(null, "", `#/ativos?id=${id}${chave === "hardware" ? "" : `&aba=${chave}`}`);
    barra.replaceChildren(...ABAS.map(([k, rotulo, ic, n]) => el("button", {
      type: "button", role: "tab", class: k === abaAtual ? "on" : null, "aria-selected": String(k === abaAtual),
      onclick: () => selecionarAba(k), html: `${icon(ic, 17)} ${rotulo}${n != null ? ` <em>${n}</em>` : ""}`,
    })));
    painel.replaceChildren(skeleton(4));
    const render = { hardware: abaHardware, software: abaSoftware, manutencoes: abaManutencoes, historico: abaHistorico, anexos: abaAnexos }[chave];
    Promise.resolve(render()).catch((e) => painel.replaceChildren(emptyState("ativos", "Não foi possível carregar", e.message)));
  }

  // Hardware --------------------------------------------------------------
  /**
   * Vínculo do agente: situação da máquina, proteção da chave e a regra
   * "suspender quando o computador for desativado no AD" desta máquina.
   */
  function blocoVinculoAgente(ativoId) {
    const caixa = el("div", { class: "fa-vinculo" });
    api.get(`/ativos/${ativoId}/agente-vinculo`).then((v) => {
      const d = v.dispositivo;
      if (!d && !v.legado) { caixa.remove(); return; }
      if (!d) {
        caixa.append(el("div", { class: "fa-vinculo-topo" },
          el("strong", {}, "Vínculo do agente"),
          el("span", { class: "ag-selo info" }, "Agente 1.1 · token fixo")),
        el("p", { class: "muted", style: "margin:0;font-size:12.5px" },
          "Ao atualizar o agente para o 1.2, a máquina migra sozinha para a chave do dispositivo."));
        return;
      }
      const cor = { aprovado: "ok", suspenso: "aviso", revogado: "erro" }[d.estado] || "";
      const rotulo = d.suspenso_por_ad ? "Suspenso · desativado no AD"
        : { aprovado: "Ativo", suspenso: "Suspenso", revogado: "Revogado" }[d.estado] || d.estado;
      const protecao = { tpm: "Chave no TPM", windows: "Chave protegida pelo Windows", arquivo: "Chave em arquivo do sistema" }[d.protecao];
      const ad = { ativa: "conta ativa", desativada: "conta desativada", inexistente: "sem conta" }[d.ad_estado];
      caixa.append(el("div", { class: "fa-vinculo-topo" },
        el("strong", {}, "Vínculo do agente"),
        el("span", { class: `ag-selo ${cor}` }, rotulo),
        protecao ? el("span", { class: "ag-selo neutro" }, protecao) : null),
      el("div", { class: "ag-dados" },
        el("div", { class: "ag-dado" }, el("span", {}, "Aprovação"), el("b", {}, d.aprovacao_rotulo || "—")),
        el("div", { class: "ag-dado" }, el("span", {}, "Domínio"), el("b", {}, d.dominio || "fora do domínio")),
        el("div", { class: "ag-dado" }, el("span", {}, "AD"), el("b", {}, ad ? `${ad}${d.ad_verificado_em ? " · conferido " + tempoAtras(d.ad_verificado_em) : ""}` : "não verificado")),
        el("div", { class: "ag-dado" }, el("span", {}, "Conferência"), el("b", { class: "mono" }, d.codigo_conferencia))));
      if (d.motivo_estado && !d.suspenso_por_ad) {
        caixa.append(el("p", { class: "muted", style: "margin:0;font-size:12.5px" }, `Motivo: ${d.motivo_estado}`));
      }
      if (d.estado !== "revogado") {
        const marcado = el("input", { type: "checkbox" });
        marcado.checked = d.suspender_por_ad;
        marcado.disabled = !v.pode_gerenciar;
        const ajuda = !v.ad_configurado ? "O AD não está configurado: a regra fica sem efeito."
          : !v.regra_global_ad ? "A regra está desligada para todas as máquinas em Administração → Agente."
            : "Se a conta deste computador for desativada no AD, a máquina para de reportar até ser reativada.";
        marcado.addEventListener("change", async () => {
          marcado.disabled = true;
          try {
            await api.put(`/admin/agente/dispositivos/${d.id}/ad`, { suspender_por_ad: marcado.checked });
            toast(marcado.checked ? "Esta máquina será suspensa se for desativada no AD." : "Exceção criada: esta máquina não é suspensa pelo AD.");
            caixa.replaceWith(blocoVinculoAgente(ativoId));
          } catch (e) {
            marcado.checked = !marcado.checked;
            mostrarErro(e);
          } finally { marcado.disabled = false; }
        });
        caixa.append(el("label", { class: "switch ag-chave" }, marcado,
          el("span", {}, el("b", {}, "Suspender quando o computador for desativado no AD"),
            el("small", { class: "muted" }, ajuda))));
      }
    }).catch(() => caixa.remove());
    return caixa;
  }

  async function abaHardware() {
    const hw = ficha.hardware;
    const blocos = [];
    if (ehTI) {
      if (ficha.restrito) {
        blocos.push(el("section", { class: "card fa-agente" }, emptyState("shield", "Dados da máquina ocultos",
          "No acesso delegado a outra planta, o que o agente coletou não é exibido.")));
      } else if (!hw || !hw.coletado_em) {
        blocos.push(el("section", { class: "card fa-agente" }, emptyState("ativos", "Sem coleta do agente", hw
          ? "O agente ainda não reportou. Confira se o serviço está rodando nesta máquina."
          : "Em computadores, o Agente Nexus traz processador, memória, disco e alertas de segurança.")));
      } else {
        const tile = (rotulo, valor) => (valor ? el("div", { class: "fa-tile" }, el("span", {}, rotulo), el("b", { title: String(valor) }, String(valor))) : null);
        const barraUso = (rotulo, pct, texto, tom) => (pct == null ? null : el("div", { class: "fa-uso" },
          el("span", {}, rotulo),
          el("div", { class: `fa-barra ${tom}`, role: "progressbar", "aria-label": rotulo, "aria-valuenow": String(Math.round(pct)),
            "aria-valuemin": "0", "aria-valuemax": "100" }, el("span", { style: `width:${pct}%` })),
          el("b", {}, texto)));
        const disco = [hw.disco_gb ? `${hw.disco_gb} GB` : null, hw.disco_tipo].filter(Boolean).join(" ");
        blocos.push(el("section", { class: "card fa-agente" },
          el("div", { class: "fa-linha" }, el("h2", {}, "Coletado pelo agente"),
            el("span", { class: `fa-online ${hw.online ? "on" : hw.atrasado ? "atrasado" : ""}` },
              hw.online ? `Online · reportou ${tempoAtras(hw.coletado_em)}` : `Última coleta ${tempoAtras(hw.coletado_em)}`)),
          el("div", { class: "fa-tiles" },
            tile("Processador", hw.processador), tile("Memória", hw.memoria_gb ? `${hw.memoria_gb} GB` : null),
            tile("Disco", disco), tile("Sistema", hw.sistema), tile("Hostname", hw.hostname),
            tile("IP / MAC", hw.ip || hw.mac), tile("BIOS", hw.bios), tile("Usuário logado", hw.usuario_logado)),
          (hw.disco_uso_pct != null || hw.bateria_saude_pct != null) ? el("div", { class: "fa-usos" },
            barraUso("Disco", hw.disco_uso_pct, `${Math.round(hw.disco_uso_pct)}%`, hw.disco_uso_pct >= 90 ? "erro" : hw.disco_uso_pct >= 75 ? "aviso" : "ok"),
            barraUso("Bateria", hw.bateria_saude_pct, `${Math.round(hw.bateria_saude_pct)}% saúde`, hw.bateria_saude_pct < 60 ? "aviso" : "ok")) : null,
          el("div", { class: "fa-rodape-agente" },
            el("button", { type: "button", class: "fa-link", onclick: () => abrirDetalhes(ativo) }, "Ver coleta completa e mudanças de hardware"),
            state.perms?.pode_acoes_agente ? botaoAcoesAgente(ativo.id, codigo) : null)));
      }
    } else {
      const imp = ativo.impressora || {};
      const tile = (rotulo, valor) => (valor || valor === 0 ? el("div", { class: "fa-tile" }, el("span", {}, rotulo), el("b", {}, String(valor))) : null);
      blocos.push(el("section", { class: "card fa-agente" },
        el("div", { class: "fa-linha" }, el("h2", {}, "Impressora"),
          state.podeModulo("monitor") ? el("a", { class: "fa-link", href: "#/monitor" }, "Abrir no monitor") : null),
        el("div", { class: "fa-tiles" },
          tile("IP", imp.ip), tile("Hostname", imp.hostname), tile("Tipo", imp.tipo_impressao),
          tile("Cor", imp.colorida ? "Colorida" : "Monocromática"), tile("Conexão", imp.conectividade),
          tile("Contador", imp.contador_paginas != null ? Number(imp.contador_paginas).toLocaleString("pt-BR") : null),
          tile("Driver", imp.driver))));
    }

    if (ehTI && !ficha.restrito && blocos[0]) blocos[0].append(blocoVinculoAgente(ativo.id));

    const alertas = ficha.alertas;
    const cartaoAlertas = el("section", { class: "card fa-alertas" }, el("h2", {}, "Alertas deste ativo"),
      alertas.length
        ? el("ul", {}, ...alertas.map((a) => el("li", { class: a.nivel },
          el("span", { class: "fa-alerta-ic", html: icon(a.icone, 18) }),
          el("div", {}, el("b", {}, a.titulo), el("span", {}, a.detalhe)))))
        : el("p", { class: "muted fa-vazio" }, "Nada pedindo atenção neste equipamento."));

    const eventos = el("ul", { class: "fa-eventos" }, el("li", { class: "muted" }, "Carregando…"));
    const cartaoEventos = el("section", { class: "card fa-eventos-card" },
      el("div", { class: "fa-linha" }, el("h2", {}, "Últimos eventos"),
        el("button", { type: "button", class: "fa-link", onclick: () => selecionarAba("historico") }, "Ver tudo")),
      eventos);
    painel.replaceChildren(...blocos, el("div", { class: "fa-duas" }, cartaoAlertas, cartaoEventos));
    const lista = await api.get(`/ativos/${id}/historico`, { limite: 4 }).catch(() => []);
    eventos.replaceChildren(...(lista.length ? lista.map(linhaEvento) : [el("li", { class: "muted" }, "Nada registrado ainda.")]));
  }

  function linhaEvento(ev) {
    return el("li", {}, el("b", {}, ev.descricao),
      el("span", {}, [dataCurta(ev.em), ev.por].filter(Boolean).join(" · ")));
  }

  // Software ----------------------------------------------------------------
  async function abaSoftware() {
    const dados = await api.get(`/ativos/${id}/software`);
    const busca = el("input", { type: "search", placeholder: "Buscar programa", "aria-label": "Buscar programa" });
    const corpo = el("tbody");
    const desenhar = () => {
      const termo = busca.value.trim().toLowerCase();
      const linhas = dados.softwares.filter((s) => !termo || `${s.nome} ${s.fabricante || ""}`.toLowerCase().includes(termo));
      corpo.replaceChildren(...(linhas.length ? linhas.map((s) => el("tr", {},
        el("td", {}, s.nome), el("td", {}, s.versao || "—"), el("td", {}, s.fabricante || "—")))
        : [el("tr", {}, el("td", { colspan: "3", class: "muted" }, "Nenhum programa encontrado."))]));
    };
    busca.addEventListener("input", desenhar);
    painel.replaceChildren(el("section", { class: "card fa-lista" },
      el("div", { class: "fa-linha" },
        el("h2", {}, `${dados.total} programa${dados.total === 1 ? "" : "s"}`),
        el("span", { class: "muted" }, dados.coletado_em ? `coletado ${tempoAtras(dados.coletado_em)}` : "sem coleta")),
      dados.total ? el("label", { class: "ativos-busca fa-busca" }, el("span", { html: icon("search", 18) }), busca) : null,
      dados.total ? el("div", { class: "table-wrap" }, el("table", { class: "data ativos-tabela fa-tabela" },
        el("thead", {}, el("tr", {}, el("th", {}, "Programa"), el("th", {}, "Versão"), el("th", {}, "Fabricante"))), corpo))
        : emptyState("software", "Nenhum programa coletado", "O agente envia a lista de programas junto com a coleta.")));
    desenhar();
  }

  // Manutenções ------------------------------------------------------------
  async function abaManutencoes() {
    const pagina = await api.get("/manutencoes", { ativo_id: id, size: 100 });
    const itens = pagina.items || [];
    painel.replaceChildren(el("section", { class: "card fa-lista" },
      el("div", { class: "fa-linha" }, el("h2", {}, "Manutenções"),
        podeEditar && state.podeModulo("manutencoes")
          ? el("button", { type: "button", class: "btn outline small", html: icon("add", 16) + " Abrir manutenção",
            onclick: () => abrirManutencao(lookups, ativo) }) : null),
      itens.length ? el("ul", { class: "fa-itens" }, ...itens.map((m) => el("li", {},
        el("div", {}, el("b", {}, m.descricao || "Manutenção"),
          el("span", { class: "muted" }, [dataCurta(m.data_abertura), m.tecnico, m.custo ? fmtMoney(m.custo) : null,
            m.em_garantia ? "na garantia" : null].filter(Boolean).join(" · "))),
        el("span", { class: `bd ${m.status === "concluida" ? "b-verde" : m.status === "cancelada" ? "b-cinza" : "b-amarelo"}` }, MANUT[m.status] || m.status))))
        : emptyState("manutencoes", "Nenhuma manutenção", "Quando este equipamento for para o conserto, o registro aparece aqui.")),
    chamadosVinculados());
  }

  function chamadosVinculados() {
    const lista = el("div");
    const secao = el("details", { class: "card fa-chamados" }, el("summary", {}, "Chamados vinculados"), lista);
    secao.addEventListener("toggle", async () => {
      if (!secao.open || lista.childElementCount) return;
      lista.replaceChildren(skeleton(2));
      try {
        const chamados = await api.get(`/ativos/${id}/chamados-integracao`);
        lista.replaceChildren(...(chamados.length ? chamados.map((ch) => el("div", { class: "list-row" },
          el("div", { class: "list-main" }, ch.url
            ? el("a", { href: ch.url, target: "_blank", rel: "noopener noreferrer" }, ch.referencia)
            : el("strong", {}, ch.referencia),
          el("div", { class: "list-sub" }, [ch.titulo, ch.situacao].filter(Boolean).join(" · ")))))
          : [el("p", { class: "muted" }, "Nenhum chamado vinculado.")]));
      } catch (e) { lista.replaceChildren(el("p", { role: "alert" }, e.message)); }
    });
    return secao;
  }

  // Histórico ----------------------------------------------------------------
  async function abaHistorico() {
    const lista = await api.get(`/ativos/${id}/historico`, { limite: 50 });
    painel.replaceChildren(el("section", { class: "card fa-lista" },
      el("div", { class: "fa-linha" }, el("h2", {}, "Histórico"),
        c.historico > lista.length ? el("span", { class: "muted" }, `últimos ${lista.length} de ${c.historico}`) : null),
      lista.length ? el("ul", { class: "fa-eventos" }, ...lista.map(linhaEvento))
        : emptyState("historico", "Nada registrado ainda", "Cadastro, entregas, transferências e manutenções aparecem aqui.")));
  }

  // Anexos -------------------------------------------------------------------
  async function abaAnexos() {
    const anexos = await api.get(`/ativos/${id}/anexos`);
    const arquivo = el("input", { type: "file", accept: "application/pdf,image/*,.xml", hidden: true });
    arquivo.addEventListener("change", async () => {
      const f = arquivo.files[0];
      if (!f) return;
      const dados = new FormData();
      dados.append("file", f);
      try {
        await api.form("POST", `/ativos/${id}/anexos`, dados);
        toast("Anexo enviado");
        ficha.contagens.anexos += 1;
        selecionarAba("anexos");
      } catch (e) { mostrarErro(e, "enviar o anexo"); }
    });
    painel.replaceChildren(el("section", { class: "card fa-lista" },
      el("div", { class: "fa-linha" }, el("h2", {}, "Anexos"),
        podeEditar ? el("button", { type: "button", class: "btn outline small", html: icon("upload", 16) + " Enviar arquivo",
          onclick: () => arquivo.click() }) : null, arquivo),
      anexos.length ? el("ul", { class: "fa-itens" }, ...anexos.map((a) => el("li", {},
        el("div", {}, el("button", { type: "button", class: "fa-link", onclick: () => baixar(`/ativos/${id}/anexos/${a.id}/download`, a.nome_arquivo) }, a.nome_arquivo),
          el("span", { class: "muted" }, [tamanho(a.tamanho), dataCurta(a.enviado_em), a.enviado_por].filter(Boolean).join(" · "))),
        state.canDelete ? el("button", { type: "button", class: "iconbtn", title: "Excluir anexo", "aria-label": `Excluir ${a.nome_arquivo}`,
          html: icon("trash", 18), onclick: async () => {
            if (!await confirmSheet("Excluir anexo", `Excluir ${a.nome_arquivo}?`)) return;
            try { await api.del(`/ativos/${id}/anexos/${a.id}`); ficha.contagens.anexos -= 1; selecionarAba("anexos"); }
            catch (e) { mostrarErro(e, "excluir o anexo"); }
          } }) : null)))
        : emptyState("arquivo", "Nenhum anexo", "Guarde aqui a nota fiscal, laudos e fotos do equipamento (PDF ou imagem).")));
  }

  root.replaceChildren(
    cabecalho,
    el("div", { class: "fa-layout" },
      el("div", { class: "fa-esq" }, cartaoIdentidade, cartaoGarantia, cartaoTermo),
      el("div", { class: "fa-dir" }, barra, painel)));
  selecionarAba(abaAtual);
}
