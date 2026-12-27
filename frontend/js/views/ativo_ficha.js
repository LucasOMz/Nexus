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
import { atribuir, quadroDeDonos } from "../donos.js";
import { el, icon, toast, confirmSheet, emptyState, skeleton, fmtMoney, mostrarErro, STATUS_LABEL } from "../ui.js";
import { loadLookups } from "../lookups.js";
import { abrirDetalhes } from "./ativo_detalhes.js";
import { botaoAcoesAgente } from "./ativo_acoes_agente.js";
import { openForm as abrirManutencao } from "./manutencoes.js";
import { cartaoAvisosImpressora } from "./avisos_email.js";
import {
  openForm, acaoQR, escolherDispositivo, alterarStatus, excluirAtivo, abrirTransferencia,
  menuDeAcoes, diaMesAno, nomeEquipamento,
  CONEXAO, iconeDoAtivo, TIPO_IMPRESSAO,
} from "./ativos.js";
import { trocarLinha } from "./linhas.js";
import { cartoesLateraisInfra, painelDados, painelPortas, resumoDaFicha } from "./infraestrutura.js";
import { cartaoComQuemEsta, cartoesDoAparelho, devolver } from "./smartphones.js";
import { LOCALE, LOCALE_NUMEROS, plural, t, tServidor } from "../idioma.js";

const MANUT = { aberta: t("Aberta"), em_andamento: "Em andamento", concluida: t("Concluída"), cancelada: t("Cancelada") };

function tempoAtras(iso) {
  if (!iso) return t("nunca");
  const min = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));
  if (min < 1) return t("agora");
  if (min < 60) return t("há {n} min", { n: min });
  const h = Math.round(min / 60);
  if (h < 24) return t("há {n} h", { n: h });
  const d = Math.round(h / 24);
  return d === 1 ? t("ontem") : t("há {n} dias", { n: d });
}
const dataCurta = (iso) => (iso ? new Date(iso).toLocaleDateString(LOCALE) : "—");
const diaMes = (iso) => (iso ? new Date(iso).toLocaleDateString(LOCALE, { day: "2-digit", month: "2-digit" }) : "");
const emDias = (n) => plural(n, "{n} dia", "{n} dias");
const tamanho = (b) => (b == null ? "" : b < 1024 ? `${b} B` : b < 1048576 ? `${Math.round(b / 1024)} KB` : `${(b / 1048576).toFixed(1)} MB`);

async function baixar(caminho, nome) {
  try {
    const url = await api.blob(caminho);
    const a = el("a", { href: url, download: nome });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  } catch (e) { mostrarErro(e, t("baixar o arquivo")); }
}

export async function renderFichaAtivo(root, id) {
  ctx.setTitle(t("Ativo"));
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
      el("a", { class: "fa-voltar", href: "#/ativos", html: icon("back", 16) + " " + state.itens.lista }),
      emptyState("ativos", t("Ativo não encontrado"), e.status === 404
        ? t("Ele pode ter sido excluído, ou pertence a uma planta que você não acessa.")
        : e.message));
    return;
  }
  if (!root.isConnected) return;
  // Link vindo de uma tela geral: a ficha abre dentro do inventário do equipamento.
  if (ativo.dominio !== state.dominio && state.podeInventario(ativo.dominio)) {
    state.setDominio(ativo.dominio);
    location.reload();
    return;
  }

  const codigo = ativo.patrimonio || ativo.numero_serie;
  ctx.setTitle(codigo);
  const recarregar = () => renderFichaAtivo(root, id);
  const ehTI = ativo.dominio === "ti";
  const deCelular = ativo.dominio === "smartphone";
  const deInfra = ativo.dominio === "infra";
  // Sem as ligações (acesso delegado ou falha), a ficha abre com o resto.
  const ligacoes = deInfra && !ficha.restrito ? await api.get(`/infraestrutura/${id}/ligacoes`).catch(() => null) : null;
  if (!root.isConnected) return;
  const nomeDaLista = state.itens.lista;
  const podeEditar = state.podeEditar("ativos");
  const c = ficha.contagens;

  // --- Cabeçalho ----------------------------------------------------------
  const maisAcoes = el("button", { type: "button", class: "btn outline icone", title: t("Mais ações"),
    "aria-label": t("Mais ações"), "aria-haspopup": "menu", html: icon("dotsV", 18),
    onclick: (e) => menuDeAcoes(e.currentTarget, [
      podeEditar && [t("Atribuir a alguém"), "user", () => atribuir(ativo, recarregar)],
      podeEditar && [t("Alterar status"), "alternar", () => alterarStatus(ativo)],
      podeEditar && state.podeModulo("manutencoes") && [t("Abrir manutenção"), "manutencoes", () => abrirManutencao(lookups, ativo)],
      podeEditar && deCelular && [t("Transferir"), "transferir", () => abrirTransferencia([ativo], lookups, plantas, recarregar)],
      podeEditar && [t("QR Code e etiqueta"), "qr", () => acaoQR(ativo)],
      [t("Termo de entrega"), "contract", () => abrirTermoEntrega(ativo.id)],
      ehTI && !ficha.restrito && [t("Coleta completa do agente"), "doc", () => abrirDetalhes(ativo)],
      state.podeApagar("ativos") && [t("Excluir ativo"), "trash", () => excluirAtivo(ativo), true],
    ]) });
  const cabecalho = el("div", { class: "fa-cab" },
    el("div", {},
      el("nav", { class: "fa-trilha", "aria-label": t("Caminho") },
        el("a", { href: "#/ativos", html: icon("back", 16) + " " + nomeDaLista }), el("span", { "aria-hidden": "true" }, "/"),
        el("span", {}, codigo)),
      el("h1", { class: "page-title" }, nomeEquipamento(ativo)),
      el("p", { class: "page-sub" }, [ativo.patrimonio, ativo.numero_serie && `NS ${ativo.numero_serie}`, ativo.infra?.nome ? [ativo.marca, ativo.modelo].filter(Boolean).join(" ") : ficha.categoria,
        ativo.planta_sigla].filter(Boolean).join(" · "))),
    deCelular ? el("div", { class: "fa-acoes" },
      podeEditar && ativo.smartphone?.linha && ativo.status !== "descartado" ? el("button", { type: "button", class: "btn outline",
        html: icon("chip", 18) + " " + t("Trocar linha"), onclick: () => trocarLinha(ativo, recarregar) }) : null,
      podeEditar && state.podeModulo("manutencoes") ? el("button", { type: "button", class: "btn outline", html: icon("manutencoes", 18) + " " + t("Manutenção"),
        onclick: () => abrirManutencao(lookups, ativo) }) : null,
      podeEditar ? el("button", { type: "button", class: "btn outline", html: icon("edit", 18) + " " + t("Editar"), onclick: () => openForm(ativo, lookups) }) : null,
      podeEditar && ["em_uso", "emprestado"].includes(ativo.status) ? el("button", { type: "button", class: "btn filled",
        onclick: () => devolver(ativo, ficha.responsavel?.nome, recarregar) }, t("Devolver")) : null,
      maisAcoes)
    : el("div", { class: "fa-acoes" },
      podeEditar ? el("button", { type: "button", class: "btn outline", html: icon("qr", 18) + " " + t("Imprimir etiqueta"),
        onclick: () => escolherDispositivo([ativo]) }) : null,
      podeEditar ? el("button", { type: "button", class: "btn outline", html: icon("transferir", 18) + " " + t("Transferir"),
        onclick: () => abrirTransferencia([ativo], lookups, plantas, recarregar) }) : null,
      podeEditar ? el("button", { type: "button", class: "btn filled", html: icon("edit", 18) + " " + t("Editar"),
        onclick: () => openForm(ativo, lookups) }) : null,
      maisAcoes));

  // --- Coluna da esquerda -------------------------------------------------
  const r = ficha.responsavel;
  const statusTxt = STATUS_LABEL[ativo.status] || ativo.status;
  const situacao = r
    ? r.desde ? t("com {nome} desde {data}", { nome: r.nome, data: dataCurta(r.desde) }) : t("com {nome}", { nome: r.nome })
    : ativo.status === "emprestado" && ativo.devolucao_prevista
      ? t("devolução em {devolucao_prevista}", { devolucao_prevista: diaMesAno(ativo.devolucao_prevista) })
      : ativo.status === "estoque" ? t("disponível para entrega") : "";
  const leitura = ficha.ultima_leitura;
  const local = ficha.local || "—";
  const aquisicao = ativo.forma_aquisicao === "locado" ? t("Locado")
    : ativo.forma_aquisicao === "comprado"
      ? [t("Comprado"), ativo.data_aquisicao ? diaMesAno(ativo.data_aquisicao) : ""].filter(Boolean).join(" · ")
      : ativo.data_aquisicao ? diaMesAno(ativo.data_aquisicao) : t("Não informado");
  const valor = ativo.valor
    ? `${fmtMoney(ativo.valor)}${ficha.valor_contabil != null ? ` · ${t("contábil {valor}", { valor: fmtMoney(ficha.valor_contabil) })}` : ""}`
    : null;
  const abrirAnexos = () => selecionarAba("anexos");
  const nota = ativo.nota_fiscal
    ? el("span", {}, t("NF {numero}", { numero: ativo.nota_fiscal }) + " ", c.anexos
      ? el("button", { type: "button", class: "fa-link-ic", title: t("Ver anexos"), "aria-label": t("Ver anexos da nota"),
        html: icon("arquivo", 15), onclick: abrirAnexos }) : null)
    : null;
  const par = (rotulo, valor) => (valor ? [el("dt", {}, rotulo), el("dd", {}, valor)] : []);

  const cartaoIdentidade = el("section", { class: "card fa-id" },
    el("div", { class: "fa-status" },
      el("span", { class: `fa-status-ic ${ativo.status}`, html: icon(iconeDoAtivo(ativo), 30) }),
      el("div", {}, el("b", {}, statusTxt), situacao ? el("span", {}, situacao) : null)),
    el("div", { class: "fa-qr" },
      qr ? el("button", { type: "button", class: "fa-qr-img", title: t("Abrir QR Code e etiqueta"), "aria-label": t("Abrir QR Code e etiqueta"),
        onclick: () => acaoQR(ativo) }, el("img", { src: qr.qr_data_url, alt: "" })) : null,
      el("div", {}, ...(leitura
        ? [el("span", { class: "muted" }, t("Lido pela última vez")), el("b", {}, leitura.local || local),
          el("span", { class: "muted" }, `${leitura.contagem} · ${dataCurta(leitura.em)}`)]
        : [el("span", { class: "muted" }, t("Nunca lido numa conferência")),
          el("span", { class: "muted" }, t("Ao ser lido numa conferência, o local e a data aparecem aqui."))]))),
    el("dl", { class: "fa-dados" },
      ...par(t("Responsável"), r ? [r.nome, r.departamento].filter(Boolean).join(" · ") : "—"),
      ...par(t("Local"), ativo.dominio
        ? el("span", {}, `${local} `, state.podeModulo("mapa") && local !== "—" && ativo.status !== "descartado"
          ? el("a", { class: "fa-link-ic", href: `#/mapa?ativo=${id}`, title: t("Ver no mapa 3D"),
            "aria-label": t("Ver onde fica no mapa 3D"), html: icon("cube3d", 15) }) : null)
        : local),
      ...par(t("Categoria"), ficha.categoria || "—"),
      ...par(t("Aquisição"), aquisicao),
      ...par(t("Valor"), valor),
      ...par(t("Fornecedor"), ficha.fornecedor),
      ...par(t("Nota fiscal"), nota),
      ...(ficha.campos_extras || []).flatMap((c) => par(c.nome, c.valor)),
      ...par(t("Devolução"), ativo.status === "emprestado" && ativo.devolucao_prevista ? diaMesAno(ativo.devolucao_prevista) : null),
    ));

  const g = ficha.garantia;
  let cartaoGarantia = null;
  if (g) {
    const tom = g.dias_restantes < 0 ? "erro" : g.dias_restantes <= 90 ? "aviso" : "ok";
    const prazo = g.dias_restantes < 0 ? t("venceu há {prazo}", { prazo: emDias(-g.dias_restantes) })
      : g.dias_restantes === 0 ? t("vence hoje") : t("vence em {dias_restantes}", { dias_restantes: emDias(g.dias_restantes) });
    const lembrar = g.lembrete_id
      ? el("a", { class: "btn outline fa-bloco", href: "#/kanban", html: icon("check", 18) + " " + t("Lembrete criado · ver atividade") })
      : ficha.pode_lembrete && podeEditar
        ? el("button", { type: "button", class: "btn outline fa-bloco", html: icon("calendario", 18) + " " + t("Lembrar de renovar"),
          onclick: async (e) => {
            e.currentTarget.disabled = true;
            try {
              const res = await api.post(`/ativos/${id}/lembrete-garantia`, {});
              toast(t("Atividade criada para {data}", { data: new Date(res.prazo).toLocaleDateString(LOCALE) }));
              recarregar();
            } catch (erro) { mostrarErro(erro, t("criar o lembrete")); e.currentTarget.disabled = false; }
          } })
        : null;
    cartaoGarantia = el("section", { class: `card fa-garantia ${tom}` },
      el("div", { class: "fa-linha" }, el("h2", {}, t("Garantia")), el("span", { class: "fa-prazo" }, prazo)),
      g.pct_decorrido != null ? el("div", { class: "fa-barra", role: "progressbar", "aria-label": t("Tempo de garantia já usado"),
        "aria-valuenow": String(Math.round(g.pct_decorrido)), "aria-valuemin": "0", "aria-valuemax": "100" },
      el("span", { style: `width:${g.pct_decorrido}%` })) : null,
      el("p", { class: "muted" }, [t("até {data}", { data: diaMesAno(g.fim) }), g.anos ? plural(g.anos, "{n} ano", "{n} anos") : ""].filter(Boolean).join(" · ")),
      lembrar);
  } else if (podeEditar) {
    cartaoGarantia = el("section", { class: "card fa-garantia neutro" },
      el("div", { class: "fa-linha" }, el("h2", {}, t("Garantia")), el("span", { class: "muted" }, t("não informada"))),
      el("button", { type: "button", class: "btn outline fa-bloco", html: icon("edit", 18) + " " + t("Informar a garantia"),
        onclick: () => openForm(ativo, lookups) }));
  }

  const entregaTermo = ficha.termo;
  let cartaoTermo = null;
  if (entregaTermo || (!ficha.restrito && ["em_uso", "emprestado"].includes(ativo.status))) {
    const assinado = entregaTermo?.estado === "assinado";
    cartaoTermo = el("section", { class: "card fa-termo" },
      el("div", { class: "fa-linha" }, el("h2", {}, t("Termo de responsabilidade")),
        el("span", { class: `bd ${assinado ? "b-verde" : "b-amarelo"}` }, entregaTermo ? tServidor(entregaTermo.rotulo) : t("Pendente"))),
      el("p", { class: "muted" },
        assinado ? t("Assinado por {colaborador} em {em}", { colaborador: entregaTermo.colaborador, em: dataCurta(entregaTermo.em) }) : entregaTermo?.colaborador ? t("Para {colaborador}", { colaborador: entregaTermo.colaborador }) : t("Atribua o equipamento para gerar o termo"), " · ",
        assinado && entregaTermo.entrega_id
          ? el("button", { type: "button", class: "fa-link", onclick: () => baixar(`/ativos/${id}/termo-entrega/${entregaTermo.entrega_id}/pdf`, `termo-${codigo}.pdf`) }, t("ver PDF"))
          : el("button", { type: "button", class: "fa-link", onclick: () => abrirTermoEntrega(ativo.id) }, t("abrir termo"))));
  }

  // --- Resumo acima das abas ---------------------------------------------
  const garantiaTxt = g ? `${diaMesAno(g.fim)}${g.dias_restantes < 0 ? " · vencida" : ""}` : null;
  const resumo = el("div", { class: "fa-resumo" },
    ...(deInfra ? resumoDaFicha(ativo, ligacoes) : [[t("Categoria"), ficha.categoria, t("Não informada")], [t("Departamento"), ficha.departamento, t("Não informado")],
      [t("Garantia até"), garantiaTxt, t("Não informada")]])
      .map(([rotulo, valor, vazio]) => el("div", { class: "fa-resumo-item" },
        el("span", {}, rotulo), el("b", { class: valor ? null : "muted" }, valor || vazio))));

  // --- Abas ---------------------------------------------------------------
  const ABAS = [
    ligacoes?.tem_portas ? ["portas", t("Portas"), "switchRede", ligacoes.portas.filter((p) => p.numero).length] : null,
    deInfra ? ["dados", t("Dados"), "doc", null] : null,
    deCelular || deInfra ? null : ["hardware", ehTI ? t("Hardware") : t("Impressora"), ehTI ? "server" : "printerMonitor", null],
    ehTI && state.podeModulo("software") ? ["software", t("Software"), "software", c.software] : null,
    deCelular ? ["historico", t("Histórico"), "historico", c.historico] : null,
    ["manutencoes", t("Manutenções"), "manutencoes", c.manutencoes],
    deCelular ? null : ["historico", t("Histórico"), "historico", c.historico],
    ["anexos", t("Anexos"), "arquivo", c.anexos],
  ].filter(Boolean);
  // A porta salva muda o número lá em cima sem recarregar a ficha.
  function mudouPorta(portas) {
    ligacoes.portas = portas;
    resumo.lastElementChild.querySelector("b").textContent = resumoDaFicha(ativo, ligacoes)[2][1];
  }
  const abaPedida = new URLSearchParams(location.hash.split("?")[1] || "").get("aba");
  let abaAtual = ABAS.some((a) => a[0] === abaPedida) ? abaPedida : ABAS[0][0];
  const barra = el("div", { class: "fa-abas", role: "tablist", "aria-label": t("Detalhes do ativo") });
  const painel = el("div", { class: "fa-painel", role: "tabpanel" });

  function selecionarAba(chave) {
    abaAtual = chave;
    history.replaceState(null, "", `#/ativos?id=${id}${chave === ABAS[0][0] ? "" : `&aba=${chave}`}`);
    barra.replaceChildren(...ABAS.map(([k, rotulo, ic, n]) => el("button", {
      type: "button", role: "tab", class: k === abaAtual ? "on" : null, "aria-selected": String(k === abaAtual),
      onclick: () => selecionarAba(k), html: `${icon(ic, 17)} ${rotulo}${n != null ? ` <em>${n}</em>` : ""}`,
    })));
    painel.replaceChildren(skeleton(4));
    const render = { portas: () => painelPortas(painel, ativo, ligacoes, mudouPorta), dados: () => painelDados(painel, ativo, ligacoes), hardware: abaHardware, software: abaSoftware, manutencoes: abaManutencoes, historico: abaHistorico, anexos: abaAnexos }[chave];
    Promise.resolve(render()).catch((e) => painel.replaceChildren(emptyState("ativos", t("Não foi possível carregar"), e.message)));
  }

  // Hardware --------------------------------------------------------------
  async function abaHardware() {
    const hw = ficha.hardware;
    const blocos = [];
    if (ehTI) {
      if (ficha.restrito) {
        blocos.push(el("section", { class: "card fa-agente" }, emptyState("shield", t("Dados da máquina ocultos"),
          t("No acesso delegado a outra planta, o que o agente coletou não é exibido."))));
      } else if (!hw || !hw.coletado_em) {
        blocos.push(el("section", { class: "card fa-agente" }, emptyState("ativos", t("Sem coleta do agente"), hw
          ? t("O agente ainda não reportou. Confira se o serviço está rodando nesta máquina.")
          : t("Em computadores, o Agente Nexus traz processador, memória, disco e alertas de segurança."))));
      } else {
        const tile = (rotulo, valor) => (valor ? el("div", { class: "fa-tile" }, el("span", {}, rotulo), el("b", { title: String(valor) }, String(valor))) : null);
        const barraUso = (rotulo, pct, texto, tom) => (pct == null ? null : el("div", { class: "fa-uso" },
          el("span", {}, rotulo),
          el("div", { class: `fa-barra ${tom}`, role: "progressbar", "aria-label": rotulo, "aria-valuenow": String(Math.round(pct)),
            "aria-valuemin": "0", "aria-valuemax": "100" }, el("span", { style: `width:${pct}%` })),
          el("b", {}, texto)));
        const disco = [hw.disco_gb ? `${hw.disco_gb} GB` : null, hw.disco_tipo].filter(Boolean).join(" ");
        blocos.push(el("section", { class: "card fa-agente" },
          el("div", { class: "fa-linha" }, el("h2", {}, t("Coletado pelo agente")),
            el("span", { class: `fa-online ${hw.online ? "on" : hw.atrasado ? "atrasado" : ""}` },
              hw.online ? t("Online · reportou {coletado_em}", { coletado_em: tempoAtras(hw.coletado_em) }) : t("Última coleta {coletado_em}", { coletado_em: tempoAtras(hw.coletado_em) }))),
          el("div", { class: "fa-tiles" },
            tile(t("Processador"), hw.processador), tile(t("Memória"), hw.memoria_gb ? `${hw.memoria_gb} GB` : null),
            tile(t("Disco"), disco), tile(t("Sistema"), hw.sistema), tile(t("Hostname"), hw.hostname),
            tile("IP / MAC", hw.ip || hw.mac), tile(t("Usuário logado"), hw.usuario_logado)),
          (hw.disco_uso_pct != null || hw.bateria_saude_pct != null) ? el("div", { class: "fa-usos" },
            barraUso(t("Disco"), hw.disco_uso_pct, `${Math.round(hw.disco_uso_pct)}%`, hw.disco_uso_pct >= 90 ? "erro" : hw.disco_uso_pct >= 75 ? "aviso" : "ok"),
            barraUso(t("Bateria"), hw.bateria_saude_pct, t("{bateria_saude_pct}% saúde", { bateria_saude_pct: Math.round(hw.bateria_saude_pct) }), hw.bateria_saude_pct < 60 ? "aviso" : "ok")) : null,
          el("div", { class: "fa-rodape-agente" },
            el("button", { type: "button", class: "fa-link", onclick: () => abrirDetalhes(ativo) }, t("Ver coleta completa e mudanças de hardware")),
            state.perms?.pode_acoes_agente ? botaoAcoesAgente(ativo.id, codigo) : null)));
      }
    } else {
      const imp = ativo.impressora || {};
      const tile = (rotulo, valor) => (valor || valor === 0 ? el("div", { class: "fa-tile" }, el("span", {}, rotulo), el("b", {}, String(valor))) : null);
      blocos.push(el("section", { class: "card fa-agente" },
        el("div", { class: "fa-linha" }, el("h2", {}, t("Impressora")),
          state.podeModulo("monitor") ? el("a", { class: "fa-link", href: "#/monitor" }, t("Abrir no monitor")) : null),
        el("div", { class: "fa-tiles" },
          tile("IP", imp.ip), tile(t("Hostname"), imp.hostname), tile(t("Tipo"), TIPO_IMPRESSAO[imp.tipo_impressao]),
          tile(t("Cor"), imp.colorida ? t("Colorida") : t("Monocromática")), tile(t("Conexão"), CONEXAO[imp.conectividade]),
          tile(t("Contador"), imp.contador_paginas != null ? Number(imp.contador_paginas).toLocaleString(LOCALE_NUMEROS) : null),
          tile(t("Driver"), imp.driver))));
      // Um erro aqui não pode esconder a ficha.
      blocos.push(await cartaoAvisosImpressora(id).catch(() => null));
    }

    const alertas = ficha.alertas;
    const cartaoAlertas = el("section", { class: "card fa-alertas" }, el("h2", {}, t("Alertas deste ativo")),
      alertas.length
        ? el("ul", {}, ...alertas.map((a) => el("li", { class: a.nivel },
          el("span", { class: "fa-alerta-ic", html: icon(a.icone, 18) }),
          el("div", {}, el("b", {}, tServidor(a.titulo)), el("span", {}, tServidor(a.detalhe))))))
        : el("p", { class: "muted fa-vazio" }, t("Nada pedindo atenção neste equipamento.")));

    const eventos = el("ul", { class: "fa-eventos" }, el("li", { class: "muted" }, t("Carregando…")));
    const cartaoEventos = el("section", { class: "card fa-eventos-card" },
      el("div", { class: "fa-linha" }, el("h2", {}, t("Últimos eventos")),
        el("button", { type: "button", class: "fa-link", onclick: () => selecionarAba("historico") }, t("Ver tudo"))),
      eventos);
    painel.replaceChildren(...blocos.filter(Boolean), el("div", { class: "fa-duas" }, cartaoAlertas, cartaoEventos));
    const lista = await api.get(`/ativos/${id}/historico`, { limite: 4 }).catch(() => []);
    eventos.replaceChildren(...(lista.length ? lista.map(linhaEvento) : [el("li", { class: "muted" }, t("Nada registrado ainda."))]));
  }

  function linhaEvento(ev) {
    return el("li", {}, el("b", {}, tServidor(ev.descricao)),
      el("span", {}, [dataCurta(ev.em), ev.por].filter(Boolean).join(" · ")));
  }

  // Software ----------------------------------------------------------------
  async function abaSoftware() {
    const dados = await api.get(`/ativos/${id}/software`);
    const busca = el("input", { type: "search", placeholder: t("Buscar programa"), "aria-label": t("Buscar programa") });
    const corpo = el("tbody");
    const desenhar = () => {
      const termo = busca.value.trim().toLowerCase();
      const linhas = dados.softwares.filter((s) => !termo || `${s.nome} ${s.fabricante || ""}`.toLowerCase().includes(termo));
      corpo.replaceChildren(...(linhas.length ? linhas.map((s) => el("tr", {},
        el("td", {}, s.nome), el("td", {}, s.versao || "—"), el("td", {}, s.fabricante || "—")))
        : [el("tr", {}, el("td", { colspan: "3", class: "muted" }, t("Nenhum programa encontrado.")))]));
    };
    busca.addEventListener("input", desenhar);
    painel.replaceChildren(el("section", { class: "card fa-lista" },
      el("div", { class: "fa-linha" },
        el("h2", {}, plural(dados.total, "{n} programa", "{n} programas")),
        el("span", { class: "muted" }, dados.coletado_em ? t("coletado {coletado_em}", { coletado_em: tempoAtras(dados.coletado_em) }) : t("sem coleta"))),
      dados.total ? el("label", { class: "ativos-busca fa-busca" }, el("span", { html: icon("search", 18) }), busca) : null,
      dados.total ? el("div", { class: "table-wrap" }, el("table", { class: "data ativos-tabela fa-tabela" },
        el("thead", {}, el("tr", {}, el("th", {}, t("Programa")), el("th", {}, t("Versão")), el("th", {}, t("Fabricante")))), corpo))
        : emptyState("software", t("Nenhum programa coletado"), t("O agente envia a lista de programas junto com a coleta."))));
    desenhar();
  }

  // Manutenções ------------------------------------------------------------
  async function abaManutencoes() {
    const pagina = await api.get("/manutencoes", { ativo_id: id, size: 100 });
    const itens = pagina.items || [];
    painel.replaceChildren(el("section", { class: "card fa-lista" },
      el("div", { class: "fa-linha" }, el("h2", {}, t("Manutenções")),
        podeEditar && state.podeModulo("manutencoes")
          ? el("button", { type: "button", class: "btn outline small", html: icon("add", 16) + " " + t("Abrir manutenção"),
            onclick: () => abrirManutencao(lookups, ativo) }) : null),
      itens.length ? el("ul", { class: "fa-itens" }, ...itens.map((m) => el("li", {},
        el("div", {}, el("b", {}, m.descricao || t("Manutenção")),
          el("span", { class: "muted" }, [dataCurta(m.data_abertura), m.tecnico, m.custo ? fmtMoney(m.custo) : null,
            m.em_garantia ? t("na garantia") : null].filter(Boolean).join(" · "))),
        el("span", { class: `bd ${m.status === "concluida" ? "b-verde" : m.status === "cancelada" ? "b-cinza" : "b-amarelo"}` }, MANUT[m.status] || m.status))))
        : emptyState("manutencoes", t("Nenhuma manutenção"), t("Quando este equipamento for para o conserto, o registro aparece aqui."))),
    chamadosVinculados());
  }

  function chamadosVinculados() {
    const lista = el("div");
    const secao = el("details", { class: "card fa-chamados" }, el("summary", {}, t("Chamados vinculados")), lista);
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
          : [el("p", { class: "muted" }, t("Nenhum chamado vinculado."))]));
      } catch (e) { lista.replaceChildren(el("p", { role: "alert" }, e.message)); }
    });
    return secao;
  }

  // Histórico ----------------------------------------------------------------
  async function abaHistorico() {
    const [lista, donos] = await Promise.all([api.get(`/ativos/${id}/historico`, { limite: 50 }), api.get(`/ativos/${id}/donos`)]);
    painel.replaceChildren(...(donos.length ? [quadroDeDonos(ativo, donos)] : []), el("section", { class: "card fa-lista" },
      el("div", { class: "fa-linha" }, el("h2", {}, donos.length ? t("Tudo o que aconteceu") : t("Histórico")),
        c.historico > lista.length ? el("span", { class: "muted" }, t("últimos {n} de {historico}", { n: lista.length, historico: c.historico })) : null),
      lista.length ? el("ul", { class: "fa-eventos" }, ...lista.map(linhaEvento))
        : emptyState("historico", t("Nada registrado ainda"), t("Cadastro, entregas, transferências e manutenções aparecem aqui."))));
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
        toast(t("Anexo enviado"));
        ficha.contagens.anexos += 1;
        selecionarAba("anexos");
      } catch (e) { mostrarErro(e, t("enviar o anexo")); }
    });
    painel.replaceChildren(el("section", { class: "card fa-lista" },
      el("div", { class: "fa-linha" }, el("h2", {}, t("Anexos")),
        podeEditar ? el("button", { type: "button", class: "btn outline small", html: icon("upload", 16) + " " + t("Enviar arquivo"),
          onclick: () => arquivo.click() }) : null, arquivo),
      anexos.length ? el("ul", { class: "fa-itens" }, ...anexos.map((a) => el("li", {},
        el("div", {}, el("button", { type: "button", class: "fa-link", onclick: () => baixar(`/ativos/${id}/anexos/${a.id}/download`, a.nome_arquivo) }, a.nome_arquivo),
          el("span", { class: "muted" }, [tamanho(a.tamanho), dataCurta(a.enviado_em), a.enviado_por].filter(Boolean).join(" · "))),
        state.podeApagar("ativos") ? el("button", { type: "button", class: "iconbtn", title: t("Excluir anexo"), "aria-label": t("Excluir {nome_arquivo}", { nome_arquivo: a.nome_arquivo }),
          html: icon("trash", 18), onclick: async () => {
            if (!await confirmSheet(t("Excluir anexo"), t("Excluir {nome_arquivo}?", { nome_arquivo: a.nome_arquivo }))) return;
            try { await api.del(`/ativos/${id}/anexos/${a.id}`); ficha.contagens.anexos -= 1; selecionarAba("anexos"); }
            catch (e) { mostrarErro(e, t("excluir o anexo")); }
          } }) : null)))
        : emptyState("arquivo", t("Nenhum anexo"), t("Guarde aqui a nota fiscal, laudos e fotos do equipamento (PDF ou imagem)."))));
  }

  if (deCelular) {
    // As abas ficam abaixo do aparelho; ao lado, com quem está e o prazo da garantia.
    if (cartaoTermo) cartaoTermo.classList.replace("card", "sm-termo");
    root.replaceChildren(cabecalho, el("div", { class: "sm-duo sm-ficha" },
      el("div", { class: "sm-col" }, ...cartoesDoAparelho(ativo, ficha, recarregar), el("div", { class: "fa-dir" }, barra, painel)),
      el("div", { class: "sm-col fa-esq" }, cartaoComQuemEsta(ativo, ficha, cartaoTermo, recarregar), cartaoGarantia)));
    selecionarAba(abaAtual);
    return;
  }
  root.replaceChildren(
    cabecalho,
    el("div", { class: "fa-layout" },
      el("div", { class: "fa-esq" }, cartaoIdentidade, ...(deInfra ? cartoesLateraisInfra(ativo, ligacoes) : []), cartaoGarantia, deInfra ? null : cartaoTermo),
      el("div", { class: "fa-dir" }, resumo, barra, painel)));
  selecionarAba(abaAtual);
}
