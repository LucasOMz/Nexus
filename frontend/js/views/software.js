/**
 * Inventário de software e licenças.
 *
 * ## Quatro áreas, e a ordem não é arbitrária
 *
 * A tela **abre por Conformidade**, e não pela lista de licenças. Quem entra
 * aqui quer saber se a empresa está em risco numa auditoria — não quantos
 * títulos existem. Abrir pela lista enterraria o problema na quinta página.
 *
 * ## A chave da licença é tratada como senha
 *
 * A listagem mostra `••••-••••-••••-4F2A`. O valor só sai pelo botão
 * **Revelar**, que exige permissão própria e **fica registrado na auditoria**
 * a cada clique — quem leu a chave é uma pergunta que precisa ter resposta.
 *
 * @module views/software
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, skeleton, mostrarErro } from "../ui.js";
import { LOCALE, LOCALE_NUMEROS, plural, t, tServidor } from "../idioma.js";

const ABAS = [
  ["conformidade", t("Conformidade"), "shield", null],
  ["software", t("Softwares"), "produtos", "softwares"],
  ["licencas", t("Licenças"), "certificado", "licencas"],
  ["atribuicoes", t("Atribuições"), "user", "atribuicoes"],
  // Programas que os computadores reportam. Fica por último porque é
  // consulta, não cadastro — as outras abas é que alimentam o sistema.
  ["instalados", t("Instalados"), "grade", "instalados"],
];

// Estado do módulo. Mantido entre trocas de aba para não recarregar tudo.
const estado = { aba: "conformidade", softwareId: null };
// A barra e a área de conteúdo da tela aberta — para uma ação (Resolver,
// Ver todas) poder trocar de aba sem recarregar a página.
const tela = { barra: null, conteudo: null, contagens: {} };

const SITUACAO = {
  excedente: { rotulo: t("Excedente"), tom: "danger", dica: t("Instalado acima do licenciado — risco em auditoria") },
  proibido: { rotulo: t("Proibido"), tom: "danger", dica: t("Programa vetado pela empresa e encontrado instalado") },
  sem_licenca: { rotulo: t("Sem licença"), tom: "danger", dica: t("Instalado e nenhuma licença cadastrada") },
  ocioso: { rotulo: t("Ocioso"), tom: "aviso", dica: t("Licença comprada sem uso — dinheiro parado") },
  conforme: { rotulo: t("Conforme"), tom: "ok", dica: t("Instalado dentro do licenciado") },
  nao_instalado: { rotulo: t("Não instalado"), tom: "", dica: t("Cadastrado, sem uso e sem licença") },
};
const TIPO = { perpetua: t("Perpétua"), assinatura: t("Assinatura"), oem: "OEM", volume: t("Volume"),
  open_source: t("Open source"), trial: t("Trial") };
const CORES_GASTO = ["#2F6FDB", "var(--md-sys-color-primary)", "#E3A23A", "#9AA3A0"];

const dinheiro = (v) => Number(v || 0).toLocaleString(LOCALE_NUMEROS, {
  style: "currency", currency: "BRL", maximumFractionDigits: 0,
});

const reais = (v) => Number(v || 0).toLocaleString(LOCALE_NUMEROS, {
  style: "currency", currency: "BRL", minimumFractionDigits: 2,
});
const numero = (n) => Number(n || 0).toLocaleString(LOCALE_NUMEROS);
const dataBR = (iso) => (iso ? new Date(`${iso}T12:00:00`).toLocaleDateString(LOCALE) : "");

export async function renderSoftware(root) {
  ctx.setTitle(t("Software e licenças"));
  ctx.setFab(null);
  root.innerHTML = "";

  const conteudo = el("div", { class: "conteudo-software" }, skeleton(5));
  const barra = el("div", { class: "fa-abas sw-abas", role: "tablist", "aria-label": t("Áreas de software") });
  tela.barra = barra;
  tela.conteudo = conteudo;
  const podeEscrever = state.podeEditar("software");
  root.append(
    el("div", { class: "sw-cab" },
      el("div", {},
        el("h1", { class: "page-title" }, t("Software e licenças")),
        el("p", { class: "page-sub" }, t("Conformidade, licenças e o que está instalado em cada máquina"))),
      el("div", { class: "sw-acoes" },
        podeEscrever && state.podeModulo("contratos")
          ? el("button", { type: "button", class: "btn outline", html: icon("contract", 18) + " " + t("Importar contrato"),
            onclick: importarContrato }) : null,
        podeEscrever
          ? el("button", { type: "button", class: "btn filled", html: icon("add", 18) + " " + t("Nova licença"),
            onclick: () => novaLicenca() }) : null)),
    barra,
    conteudo,
  );
  desenharAbas();
  await abrir(estado.aba, conteudo);
}

function desenharAbas() {
  if (!tela.barra) return;
  tela.barra.replaceChildren(...ABAS.map(([chave, rotulo, icone, cont]) => {
    const n = cont ? tela.contagens[cont] : null;
    return el("button", {
      type: "button", role: "tab", class: estado.aba === chave ? "on" : null,
      "aria-selected": String(estado.aba === chave),
      onclick: () => irPara(chave),
      html: `${icon(icone, 17)} ${rotulo}${n != null ? ` <em>${numero(n)}</em>` : ""}`,
    });
  }));
}

async function irPara(aba) {
  estado.aba = aba;
  desenharAbas();
  await abrir(aba, tela.conteudo);
}

async function novaLicenca(pre = {}) {
  const softwares = await api.get("/softwares").catch(() => []);
  formLicenca(tela.conteudo, softwares, pre);
}

async function abrir(aba, conteudo) {
  if (!conteudo) return;
  conteudo.className = "conteudo-software";
  conteudo.innerHTML = "";
  conteudo.append(skeleton(4));

  const telas = {
    conformidade: abaConformidade,
    software: abaSoftware,
    licencas: abaLicencas,
    atribuicoes: abaAtribuicoes,
    instalados: abaInstalados,
  };
  try {
    await telas[aba](conteudo);
  } catch (e) {
    conteudo.innerHTML = "";
    conteudo.append(el("div", { class: "card" },
      el("p", { class: "text-error", style: "margin:0 0 12px" }, e.message),
      el("button", {
        class: "btn tonal small", type: "button",
        onclick: () => abrir(aba, conteudo),
      }, t("Tentar novamente"))));
  }
}

// ---------------------------------------------------------------------------
// Conformidade — a área de abertura
// ---------------------------------------------------------------------------
async function abaConformidade(caixa) {
  const [p, d] = await Promise.all([api.get("/software/painel"), api.get("/conformidade")]);
  tela.contagens = p.contagens;
  desenharAbas();
  caixa.innerHTML = "";

  caixa.append(el("div", { class: "sw-layout" },
    el("div", { class: "sw-esq" }, cartaoIndice(p.indice), cartaoGasto(p.gasto)),
    el("div", { class: "sw-dir" }, cartaoRiscos(p.riscos), cartaoTabela(p))));

  if (d.linhas?.length) caixa.append(detalheTitulos(d));
}

function cartaoIndice(ind) {
  const pct = ind.pct;
  const tom = pct == null ? "" : pct >= 85 ? "ok" : pct >= 60 ? "aviso" : "erro";
  const r = 46;
  const volta = 2 * Math.PI * r;
  return el("section", { class: `card sw-indice ${tom}` },
    el("h2", {}, t("Índice de conformidade")),
    el("div", { class: "sw-rosca", role: "img",
      "aria-label": pct == null ? t("Sem títulos para avaliar") : t("{pct}% dos títulos em dia", { pct }) },
    el("span", { html: `<svg viewBox="0 0 120 120" aria-hidden="true"><circle cx="60" cy="60" r="${r}" class="trilho"/>`
      + `<circle cx="60" cy="60" r="${r}" class="arco" stroke-dasharray="${(volta * (pct || 0)) / 100} ${volta}"`
      + ' transform="rotate(-90 60 60)"/></svg>' }),
    el("div", {}, el("b", {}, pct == null ? "—" : `${pct}%`), el("span", {}, t("em dia")))),
    el("p", { class: "muted" }, ind.total
      ? plural(ind.total, "{em_dia} de {n} título sem excesso de uso e com licença vigente", "{em_dia} de {n} títulos sem excesso de uso e com licença vigente", { em_dia: ind.em_dia })
      : t("Cadastre softwares e licenças para medir a conformidade.")));
}

function cartaoGasto(g) {
  const fatias = g.fabricantes || [];
  return el("section", { class: "card sw-gasto" },
    el("h2", {}, t("Gasto anual")),
    el("b", { class: "sw-gasto-valor" }, dinheiro(g.anual)),
    el("p", { class: "sw-gasto-ocioso" }, ...(Number(g.ocioso) > 0
      ? [el("b", {}, dinheiro(g.ocioso)), " " + t("em licenças ociosas")]
      : [t("Nenhuma licença paga parada")])),
    fatias.length ? el("div", { class: "sw-pilha", role: "img",
      "aria-label": fatias.map((f) => `${f.nome} ${f.pct}%`).join(", ") },
    ...fatias.map((f, i) => el("span", { style: `flex:${Math.max(f.pct, 2)};background:${CORES_GASTO[i]}`,
      title: `${f.nome}: ${dinheiro(f.valor)}` }))) : null,
    fatias.length ? el("ul", { class: "sw-legenda" }, ...fatias.map((f, i) => el("li", {},
      el("i", { style: `background:${CORES_GASTO[i]}` }), f.nome))) : null,
    el("p", { class: "muted sw-nota" }, t("Assinaturas vigentes × 12, mais compras dos últimos 12 meses.")));
}

const BOTAO_RISCO = { resolver: [t("Resolver"), "filled"], renovar: [t("Renovar"), "outline"],
  maquinas: [t("Ver máquinas"), "outline"], revisar: [t("Revisar"), "outline"] };

function cartaoRiscos(riscos) {
  const exportar = el("button", { type: "button", class: "fa-link", onclick: async () => {
    try {
      const url = await api.blob("/conformidade.csv");
      const a = el("a", { href: url, download: "conformidade.csv" });
      document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1500);
    } catch (e) { mostrarErro(e, t("exportar o relatório")); }
  } }, t("Exportar relatório"));
  const mostrar = riscos.slice(0, 5);
  return el("section", { class: "card sw-riscos" },
    el("div", { class: "fa-linha" }, el("h2", {}, t("Riscos numa auditoria")), exportar),
    riscos.length
      ? el("ul", {}, ...mostrar.map((r) => {
        const [rotulo, estilo] = BOTAO_RISCO[r.acao] || [t("Ver"), "outline"];
        const podeAgir = r.acao === "maquinas" || state.podeEditar("software");
        return el("li", { class: r.nivel },
          el("span", { class: "sw-risco-ic", html: icon(r.icone, 20) }),
          el("div", {}, el("b", {}, tServidor(r.titulo)), el("span", {}, tServidor(r.detalhe))),
          podeAgir ? el("button", { type: "button", class: `btn ${estilo} small`, onclick: () => agirNoRisco(r) }, rotulo) : null);
      }))
      : el("p", { class: "muted sw-vazio" }, t("Nada que uma auditoria apontaria hoje.")),
    riscos.length > mostrar.length
      ? el("p", { class: "muted sw-mais" }, plural(riscos.length - mostrar.length, "+{n} outro no relatório exportado", "+{n} outros no relatório exportado"))
      : null);
}

function agirNoRisco(r) {
  if (r.acao === "renovar" || r.acao === "revisar") return renovarLicenca(r.licenca_id, r.acao === "revisar");
  if (r.acao === "maquinas") {
    return dialog({
      title: tServidor(r.titulo),
      body: el("div", { class: "sw-proibidos" },
        el("p", { class: "muted", style: "margin:0 0 10px" }, t("Escolha o programa para ver em quais máquinas ele está.")),
        ...r.itens.map((it) => el("div", { class: "list-row" },
          el("div", { class: "list-main" }, el("strong", {}, it.software),
            el("div", { class: "list-sub" }, plural(it.instalado, "{n} máquina", "{n} máquinas"))),
          ...it.origens.slice(0, 3).map((nome) => el("button", { type: "button", class: "btn text small",
            onclick: () => abrirDetalheSoftware(nome) }, it.origens.length > 1 ? nome : t("Ver máquinas")))))),
      actions: [{ label: t("Fechar"), variant: "text" }],
    });
  }
  return dialog({
    title: tServidor(r.titulo),
    body: el("div", {},
      r.explicacao ? el("p", { style: "margin:0 0 10px" }, tServidor(r.explicacao).replaceAll("**", "")) : null,
      r.acao_texto ? el("p", { class: "recado info", style: "margin:0" }, tServidor(r.acao_texto).replaceAll("**", "")) : null,
      r.origens?.length ? el("div", { style: "margin-top:12px" },
        el("span", { class: "muted" }, t("Instalado como") + ": "),
        ...r.origens.slice(0, 4).map((nome) => el("button", { type: "button", class: "btn text small",
          onclick: () => abrirDetalheSoftware(nome) }, nome))) : null),
    actions: [
      { label: t("Fechar"), variant: "text" },
      { label: t("Cadastrar licença"), variant: "filled", onClick: (fechar) => { fechar(); novaLicenca({ software_id: r.software_id }); } },
    ],
  });
}

async function renovarLicenca(id, revisar) {
  let lic;
  try { lic = await api.get(`/licencas/${id}`); } catch (e) { mostrarErro(e); return; }
  const base = lic.validade && new Date(`${lic.validade}T12:00:00`) > new Date() ? new Date(`${lic.validade}T12:00:00`) : new Date();
  base.setFullYear(base.getFullYear() + 1);
  const validade = el("input", { type: "date", value: base.toISOString().slice(0, 10) });
  const seats = el("input", { type: "number", min: "1", value: String(lic.seats) });
  const mensal = el("input", { type: "text", inputmode: "decimal", value: lic.valor_mensal ?? "" });
  dialog({
    title: revisar ? t("Revisar renovação") : t("Renovar licença"),
    body: el("div", {},
      el("p", { class: "muted", style: "margin:0 0 12px" }, lic.validade
        ? t("Vigência atual até {validade} · {seats_usados} de {seats} seats atribuídos.", { validade: dataBR(lic.validade), seats_usados: lic.seats_usados, seats: lic.seats })
        : t("{seats_usados} de {seats} seats atribuídos.", { seats_usados: lic.seats_usados, seats: lic.seats })),
      el("div", { class: "field" }, el("label", {}, t("Nova validade")), validade),
      el("div", { class: "field" }, el("label", {}, t("Seats")), seats,
        revisar && lic.seats_livres ? el("span", { class: "dica" }, t("{seats_livres} sem uso hoje — dá para renovar menos.", { seats_livres: lic.seats_livres })) : null),
      el("div", { class: "field" }, el("label", {}, t("Valor mensal")), mensal)),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      {
        label: t("Salvar"), variant: "filled",
        onClick: async (fechar) => {
          const corpo = { ...lic, situacao: "ativa", validade: validade.value || null, seats: Number(seats.value) || lic.seats,
            valor_mensal: valorDigitado(mensal.value) };
          for (const k of ["id", "created_at", "chave_mascarada", "tem_chave", "vencida", "dias_para_vencer", "seats_usados", "seats_livres"]) delete corpo[k];
          try {
            await api.put(`/licencas/${id}`, corpo);
            toast(t("Licença atualizada"));
            fechar();
            await abrir(estado.aba, tela.conteudo);
          } catch (e) { mostrarErro(e); return false; }
        },
      },
    ],
  });
}

/** "1.250,50" (digitado) e "1250.50" (vindo da API) viram "1250.50". */
function valorDigitado(texto) {
  const v = String(texto ?? "").trim();
  if (!v) return null;
  return v.includes(",") ? v.replace(/\./g, "").replace(",", ".") : v;
}

function iconeSoftware(t) {
  const texto = `${t.software} ${t.categoria || ""}`.toLowerCase();
  if (/pdf|acrobat|reader/.test(texto)) return "arquivo";
  if (/cad|design|photoshop|illustrator|desenho/.test(texto)) return "edit";
  if (/office|365|windows|microsoft/.test(texto)) return "cartoes";
  if (/antiv|seguran|defender/.test(texto)) return "shield";
  return "software";
}

function cartaoTabela(p) {
  if (!p.tabela.length) {
    return el("section", { class: "card sw-tabela" }, el("p", { class: "muted sw-vazio" },
      t("Nenhuma licença cadastrada ainda. Use \"Nova licença\" ou importe de um contrato.")));
  }
  const linhas = p.tabela.map((linha) => {
    const pct = linha.licencas ? Math.min(100, Math.round((linha.em_uso / linha.licencas) * 100)) : (linha.em_uso ? 100 : 0);
    const acima = linha.em_uso > linha.licencas;
    const tom = acima ? "erro" : linha.vencida ? "aviso" : "ok";
    return el("tr", {},
      el("td", {}, el("div", { class: "sw-nome" },
        el("span", { class: "sw-nome-ic", html: icon(iconeSoftware(linha), 18) }),
        el("div", {}, el("b", {}, linha.software),
          el("span", {}, `${TIPO[linha.tipo] || linha.tipo} · ${linha.metrica === "usuario" ? t("por usuário") : t("por máquina")}`)))),
      el("td", { class: "num" }, numero(linha.licencas)),
      el("td", { class: `num${acima ? " sw-acima" : ""}` }, numero(linha.em_uso)),
      el("td", {}, el("div", { class: `fa-barra ${tom}`, role: "progressbar", "aria-label": t("Uso de {software}", { software: linha.software }),
        "aria-valuenow": String(pct), "aria-valuemin": "0", "aria-valuemax": "100" }, el("span", { style: `width:${pct}%` }))),
      el("td", {}, botaoChave({ id: linha.licenca_chave_id, tem_chave: !!linha.licenca_chave_id, chave_mascarada: linha.chave_mascarada })),
      el("td", { class: linha.vencida ? "sw-vencida" : null },
        !linha.validade ? el("span", { class: "muted" }, t("não vence"))
          : linha.vencida ? t("venceu {validade}", { validade: dataBR(linha.validade).slice(0, 5) }) : t("até {validade}", { validade: dataBR(linha.validade) })));
  });
  return el("section", { class: "card sw-tabela" },
    el("div", { class: "table-wrap" }, el("table", { class: "data ativos-tabela" },
      el("thead", {}, el("tr", {}, el("th", {}, t("Software")), el("th", { class: "num" }, t("Licenças")),
        el("th", { class: "num" }, t("Em uso")), el("th", { class: "sw-col-uso" }, t("Uso")), el("th", {}, t("Chave")), el("th", {}, t("Vigência")))),
      el("tbody", {}, ...linhas))),
    el("div", { class: "sw-rodape" },
      el("span", {}, t("A chave só aparece em \"Revelar\" · cada consulta fica na auditoria")),
      el("button", { type: "button", class: "fa-link", onclick: () => irPara("licencas") },
        plural(p.contagens.licencas, "Ver a {n} licença", "Ver todas as {n} licenças", { n: numero(p.contagens.licencas) }))));
}

function detalheTitulos(d) {
  const linhas = d.linhas.map((x) => {
    const s = SITUACAO[x.situacao] || SITUACAO.conforme;
    return el("tr", {},
      el("td", { class: "col-nome" },
        x.software,
        x.fabricante ? el("div", { class: "muted", style: "font-size:11.5px" }, x.fabricante) : null),
      el("td", { class: "num" }, String(x.licenciado)),
      el("td", { class: "num" }, String(x.instalado)),
      // A diferença com sinal: `+13` e `-19` dizem direções opostas — e a
      // ação é diferente em cada uma.
      el("td", { class: "num" }, x.diferenca > 0 ? `+${x.diferenca}` : String(x.diferenca)),
      el("td", {}, el("span", { class: `chip ${s.tom}`, title: s.dica }, s.rotulo)),
    );
  });

  return el("details", { class: "card sw-titulos" },
    el("summary", {}, t("Instalado × licenciado, título a título ({n})", { n: d.linhas.length })),
    el("p", { class: "chart-sub" }, t("Ordenado pelo que preocupa primeiro.")),
    el("div", { class: "table-wrap" },
      el("table", { class: "tabela-numeros" },
        el("thead", {}, el("tr", {},
          el("th", {}, t("Software")),
          el("th", { class: "num" }, t("Licenciado")),
          el("th", { class: "num" }, t("Instalado")),
          el("th", { class: "num" }, t("Diferença")),
          el("th", {}, t("Situação")))),
        el("tbody", {}, ...linhas))),
    el("p", { class: "muted", style: "font-size:12px;margin:12px 0 0" },
      t("O \"instalado\" vem da coleta do agente do Nexus. Se a taxa de reconhecimento estiver baixa, ajuste os padrões do software antes de concluir que há uso irregular.")));
}

/** Cria a licença a partir de um contrato que já existe (assinatura, locação de software). */
async function importarContrato() {
  let contratos;
  try { contratos = await api.get("/contratos", { apenas_abertos: true }); } catch (e) { mostrarErro(e); return; }
  if (!contratos.length) { toast(t("Nenhum contrato em aberto para importar")); return; }
  const busca = el("input", { type: "search", placeholder: t("Buscar por número ou fornecedor"), "aria-label": t("Buscar contrato") });
  const lista = el("div", { class: "sw-contratos" });
  let fechar = () => {};
  const desenhar = () => {
    const termo = busca.value.trim().toLowerCase();
    const itens = contratos.filter((c) => !termo || `${c.numero} ${c.fornecedor_nome || ""}`.toLowerCase().includes(termo));
    lista.replaceChildren(...(itens.length ? itens.slice(0, 30).map((c) => el("button", { type: "button", class: "list-row sw-contrato",
      onclick: () => {
        fechar();
        novaLicenca({ tipo: c.valor_mensal ? "assinatura" : "perpetua", contrato_id: c.id, fornecedor_id: c.fornecedor_id,
          numero_pedido: c.numero, validade: c.valor_mensal ? c.fim : null, valor_mensal: c.valor_mensal,
          valor: c.valor_mensal ? null : c.valor_total, data_compra: c.inicio, observacoes: c.observacoes });
      } },
    el("div", { class: "list-main" }, el("strong", {}, c.numero),
      el("div", { class: "list-sub" }, [c.fornecedor_nome, c.valor_mensal ? t("{valor}/mês", { valor: reais(c.valor_mensal) }) : c.valor_total ? reais(c.valor_total) : null,
        c.fim ? t("até {fim}", { fim: dataBR(c.fim) }) : null].filter(Boolean).join(" · ")))))
      : [el("p", { class: "muted" }, t("Nenhum contrato encontrado."))]));
  };
  busca.addEventListener("input", desenhar);
  desenhar();
  const d = dialog({
    title: t("Importar de um contrato"),
    body: el("div", {},
      el("p", { class: "muted", style: "margin:0 0 10px" },
        t("A licença nasce com fornecedor, vigência e valor do contrato. Você só escolhe o software, os seats e a métrica.")),
      busca, lista),
    actions: [{ label: t("Cancelar"), variant: "text" }],
  });
  fechar = d.close;
}

// ---------------------------------------------------------------------------
// Software
// ---------------------------------------------------------------------------

/**
 * Programas instalados nos computadores, agrupados por nome.
 *
 * ## Por que agrupado
 *
 * A coleta traz uma linha por programa por maquina. Com 3.000 maquinas, o
 * mesmo Chrome apareceria 2.000 vezes. A lista agrupa por nome e mostra
 * quantas versoes existem e em quantos PCs.
 *
 * ## O detalhe
 *
 * Cada versao lista as maquinas que a tem. E como se responde "quem esta na
 * 119 e precisa atualizar" sem exportar planilha.
 */
async function abaInstalados(caixa) {
  const campoBusca = el("input", {
    type: "search",
    placeholder: t("Buscar programa..."),
    "aria-label": t("Buscar programa"),
  });

  let debounce = null;
  campoBusca.addEventListener("input", () => {
    clearTimeout(debounce);
    debounce = setTimeout(() => desenhar(), 250);
  });

  const lista = el("div", {});

  // Windows e Linux têm catálogos de programas sem nada em comum; misturados,
  // a lista do Windows some no meio de centenas de pacotes do Linux.
  let sistema = "";
  const opcoesSistema = [["", t("Todos")], ["windows", t("Windows")], ["linux", t("Linux")]];
  const segmento = el("div", { class: "segmento", role: "group", "aria-label": t("Sistema operacional") },
    ...opcoesSistema.map(([valor, rotulo]) => el("button", {
      type: "button",
      class: valor === sistema ? "on" : "",
      "aria-pressed": String(valor === sistema),
      "data-sistema": valor,
      onclick: () => escolherSistema(valor),
    }, rotulo)));

  function escolherSistema(valor) {
    if (valor === sistema) return;
    sistema = valor;
    for (const b of segmento.querySelectorAll("button")) {
      const ligado = b.dataset.sistema === valor;
      b.classList.toggle("on", ligado);
      b.setAttribute("aria-pressed", String(ligado));
    }
    desenhar();
  }

  let pedido = 0;

  async function desenhar() {
    // Respostas fora de ordem (trocar o filtro durante a busca) não podem
    // sobrescrever a lista do filtro escolhido por último.
    const meu = ++pedido;
    lista.innerHTML = "";
    lista.append(skeleton(4));

    let itens;
    try {
      const busca = campoBusca.value.trim();
      const params = new URLSearchParams();
      if (busca) params.set("busca", busca);
      if (sistema) params.set("sistema", sistema);
      const q = params.toString() ? "?" + params : "";
      itens = await api.get("/softwares/instalados" + q);
      if (meu !== pedido) return;
    } catch (e) {
      if (meu !== pedido) return;
      lista.innerHTML = "";
      lista.append(el("div", { class: "card" },
        el("p", { class: "text-error", style: "margin:0" }, e.message)));
      return;
    }

    lista.innerHTML = "";

    if (!itens.length && (sistema || campoBusca.value.trim())) {
      lista.append(vazio(
        t("Nenhum programa encontrado"),
        sistema
          ? t("Nenhuma máquina {sistema} enviou um programa com esse filtro.", { sistema: sistema === "linux" ? t("Linux") : t("Windows") })
          : t("Nenhum programa com esse nome.")
      ));
      return;
    }

    if (!itens.length) {
      lista.append(vazio(
        t("Nenhum programa coletado"),
        t("O agente envia a lista junto com o inventário. Se acabou de instalar, use \"Atualizar agora\" no agente.")
      ));
      return;
    }

    const corpo = el("tbody", {});

    for (const item of itens) {
      corpo.append(el("tr", {
        style: "cursor:pointer",
        onclick: () => abrirDetalheSoftware(item.nome, sistema),
      },
        el("td", {},
          el("span", { style: "margin-right:6px;opacity:.6" }, "\u25b8"),
          el("span", {}, item.nome)),
        el("td", {}, String(item.versoes)),
        el("td", {}, String(item.pcs))));
    }

    lista.append(el("table", { class: "data" },
      el("thead", {}, el("tr", {},
        el("th", {}, t("Programa")),
        el("th", { style: "width:90px" }, t("Versões")),
        el("th", { style: "width:90px" }, t("PCs")))),
      corpo));
  }

  // Limpa o skeleton que `abrir()` colocou em `caixa`.
  caixa.innerHTML = "";

  caixa.append(
    el("div", { class: "row between wrap", style: "gap:10px;margin-bottom:14px" },
      el("div", { class: "row wrap", style: "gap:10px;align-items:center;flex:1" },
        el("label", { class: "ativos-busca" }, el("span", { html: icon("search", 18) }), campoBusca),
        segmento),
      el("span", { class: "muted", style: "font-size:12.5px" },
        t("Coleta feita pelo agente Nexus"))),
    lista
  );

  desenhar();
}

/**
 * Janela com as versões de um programa e as máquinas de cada uma.
 *
 * ## Por que janela e não expansão na lista
 *
 * Expandir exigia redesenhar a lista, e redesenhar zera a rolagem. Numa lista
 * de 150 programas, abrir o último obrigava a descer tudo outra vez.
 *
 * Aqui a lista fica intacta atrás: fechar a janela devolve a pessoa ao mesmo
 * ponto.
 */
async function abrirDetalheSoftware(nome, sistema = "") {
  const corpo = el("div", {}, skeleton(3));

  const janela = dialog({
    title: nome + (sistema ? (sistema === "linux" ? " · " + t("Linux") : " · " + t("Windows")) : ""),
    body: corpo,
    wide: true,
    actions: [{ label: t("Fechar"), variant: "tonal", onClick: (fechar) => fechar() }],
  });

  janela.dlg.classList.add("dialog-software");

  let dados;
  try {
    dados = await api.get("/softwares/instalados/" + encodeURIComponent(nome)
      + (sistema ? "?sistema=" + sistema : ""));
  } catch (e) {
    corpo.innerHTML = "";
    corpo.append(el("p", { class: "text-error", style: "margin:0" }, e.message));
    return;
  }

  corpo.innerHTML = "";

  if (!dados.versoes.length) {
    corpo.append(el("p", { class: "muted", style: "margin:0" },
      t("Sem versões registradas.")));
    return;
  }

  for (const v of dados.versoes) {
    const bloco = el("div", { style: "margin-bottom:16px" },
      el("div", { style: "font-weight:600;font-size:13.5px;margin-bottom:6px" },
        `${v.versao || t("sem versão")} — ${plural(v.pcs.length, "{n} PC", "{n} PCs")}`));

    // No máximo 40 por versão: uma versão do Windows pode estar em centenas
    // de máquinas, e despejar todas trava a janela.
    for (const pc of v.pcs.slice(0, 40)) {
      bloco.append(el("div", {
        class: "muted",
        style: "font-size:12.5px;padding:3px 0 3px 10px;"
          + "border-left:2px solid var(--md-sys-color-outline-variant)",
      }, (pc.hostname || "—") + "  \u00b7  "
        + (pc.patrimonio || pc.numero_serie || "—")));
    }

    if (v.pcs.length > 40) {
      bloco.append(el("div", {
        class: "muted",
        style: "font-size:12px;padding-left:10px;margin-top:4px",
      }, plural(v.pcs.length - 40, "+{n} outra", "+{n} outras")));
    }

    corpo.append(bloco);
  }
}

async function abaSoftware(caixa) {
  const lista = await api.get("/softwares");
  caixa.innerHTML = "";

  caixa.append(el("div", { class: "row between wrap", style: "gap:10px;align-items:center" },
    el("p", { class: "muted", style: "margin:0" }, plural(lista.length, "{n} software cadastrado.", "{n} softwares cadastrados.")),
    el("button", { class: "btn filled small", type: "button", onclick: () => formSoftware(caixa) },
      t("Novo software"))));

  if (!lista.length) {
    caixa.append(vazio(t("Nenhum software cadastrado"),
      t("Cadastre o software e os padrões de reconhecimento — é por eles que o agente vai casar o que está instalado.")));
    return;
  }

  caixa.append(el("div", { class: "card", style: "margin-top:14px" },
    el("div", { class: "table-wrap" },
      el("table", { class: "tabela-numeros" },
        el("thead", {}, el("tr", {},
          el("th", {}, t("Nome")), el("th", {}, t("Fabricante")),
          el("th", {}, t("Plataforma")), el("th", {}, t("Padrões")))),
        el("tbody", {}, ...lista.map((s) => el("tr", {},
          el("td", { class: "col-nome" }, s.nome,
            s.proibido ? el("span", { class: "chip danger", style: "margin-left:8px" }, t("Proibido")) : null,
            s.obrigatorio ? el("span", { class: "chip", style: "margin-left:8px" }, t("Obrigatório")) : null),
          el("td", {}, s.fabricante || "—"),
          el("td", {}, s.plataforma || "—"),
          // Sem padrão, o software nunca casa com o inventário — e apareceria como
          // "sem licença" para sempre. O aviso é aqui, não no relatório.
          el("td", {}, s.padroes
            ? el("code", { style: "font-size:11.5px" }, s.padroes)
            : el("span", { class: "chip erro" }, t("sem padrão"))),
        )))))));
}

function formSoftware(caixa) {
  const campos = {};
  const campo = (chave, rotulo, dica, tipo = "text") => {
    const entrada = el("input", { type: tipo });
    entrada.addEventListener("input", () => { campos[chave] = entrada.value; });
    return el("div", { class: "field" },
      el("label", {}, rotulo), entrada,
      dica ? el("span", { class: "dica" }, dica) : null);
  };

  const marcar = (chave, rotulo, dica) => {
    const caixaMarcar = el("input", { type: "checkbox" });
    caixaMarcar.addEventListener("change", () => { campos[chave] = caixaMarcar.checked; });
    return el("label", { class: "sw-marcar" }, caixaMarcar,
      el("span", {}, el("b", {}, rotulo), el("span", { class: "dica" }, dica)));
  };

  dialog({
    title: t("Novo software"),
    body: el("div", {},
      campo("nome", t("Nome *"), t("Como você quer chamá-lo: Office 2021.")),
      campo("fabricante", t("Fabricante"), null),
      campo("padroes", t("Padrões de reconhecimento"),
        t("Separados por ponto e vírgula. Use * para curinga. Ex.: microsoft office*2021; office ltsc*")),
      el("p", { class: "recado info", style: "margin:10px 0 0" },
        t("Os padrões são o que faz o reconhecimento do que o agente coleta funcionar. Sem eles, o software aparece como \"sem licença\" mesmo estando instalado.")),
      marcar("obrigatorio", t("Obrigatório em toda máquina"), t("A ausência vira pendência na conformidade.")),
      marcar("proibido", t("Proibido pela empresa"), t("Encontrado em qualquer máquina, vira risco de auditoria (ex.: uTorrent)."))),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      {
        label: t("Salvar"), variant: "filled",
        onClick: async (fechar) => {
          if (!campos.nome) { toast(t("Informe o nome")); return false; }
          if (campos.obrigatorio && campos.proibido) { toast(t("Um software não pode ser obrigatório e proibido")); return false; }
          try {
            await api.post("/softwares", campos);
            toast(t("Software cadastrado"));
            fechar();
            await abrir("software", caixa);
          } catch (e) { mostrarErro(e); return false; }
        },
      },
    ],
  });
}

// ---------------------------------------------------------------------------
// Licenças
// ---------------------------------------------------------------------------
async function abaLicencas(caixa) {
  const [lista, softwares] = await Promise.all([
    api.get("/licencas"),
    api.get("/softwares").catch(() => []),
  ]);
  const nome = Object.fromEntries((softwares || []).map((s) => [s.id, s.nome]));
  caixa.innerHTML = "";

  caixa.append(el("div", { class: "row between wrap", style: "gap:10px;align-items:center" },
    el("p", { class: "muted", style: "margin:0" },
      plural(lista.length, "{n} licença. A chave aparece mascarada; revelar exige permissão e fica registrado.", "{n} licenças. A chave aparece mascarada; revelar exige permissão e fica registrado.")),
    el("button", { class: "btn filled small", type: "button", onclick: () => formLicenca(caixa, softwares) },
      t("Nova licença"))));

  if (!lista.length) {
    caixa.append(vazio(t("Nenhuma licença cadastrada"), t("Cadastre as licenças compradas.")));
    return;
  }

  caixa.append(el("div", { class: "card", style: "margin-top:14px" },
    el("div", { class: "table-wrap" },
      el("table", { class: "tabela-numeros" },
        el("thead", {}, el("tr", {},
          el("th", {}, t("Software")), el("th", {}, t("Tipo")),
          el("th", { class: "num" }, t("Seats")), el("th", { class: "num" }, t("Em uso")),
          el("th", {}, t("Chave")), el("th", {}, t("Validade")))),
        el("tbody", {}, ...lista.map((l) => el("tr", {},
          el("td", { class: "col-nome" }, nome[l.software_id] || `#${l.software_id}`),
          el("td", {}, TIPO[l.tipo] || l.tipo),
          el("td", { class: "num" }, String(l.seats)),
          el("td", { class: "num" }, String(l.seats_usados)),
          el("td", {}, botaoChave(l)),
          el("td", {}, validade(l)),
        )))))));
}

function botaoChave(l) {
  if (!l.tem_chave) return el("span", { class: "muted" }, "—");

  const mascara = el("code", { style: "font-size:11.5px" }, l.chave_mascarada);

  // Sem a permissão, mostra a máscara e uma explicação — nunca um botão que
  // só falha depois do clique.
  if (!state.podeExtra("licencas.ver_chave")) {
    return el("span", { class: "row", style: "gap:6px;align-items:center" },
      mascara,
      el("span", {
        class: "muted", style: "font-size:11.5px",
        title: t("Peça a permissão licencas.ver_chave em Administração → Usuários"),
      }, t("sem permissão")));
  }

  return el("span", { class: "row", style: "gap:6px;align-items:center" },
    mascara,
    el("button", {
      class: "btn text small", type: "button", title: t("A consulta fica na auditoria"),
      onclick: async (ev) => {
        const b = ev.currentTarget;
        b.disabled = true;
        try {
          const r = await api.get(`/licencas/${l.id}/revelar`);
          dialog({
            title: t("Chave da licença"),
            body: el("div", {},
              el("p", { class: "recado aviso", style: "margin:0 0 12px" }, r.aviso),
              el("code", { style: "display:block;padding:14px;font-size:15px;word-break:break-all;"
                + "background:var(--md-sys-color-surface-container-high);border-radius:8px" },
                r.chave)),
            actions: [{ label: t("Fechar"), variant: "text" }],
          });
        } catch (e) { mostrarErro(e); } finally { b.disabled = false; }
      },
    }, t("Revelar")));
}

function validade(l) {
  if (!l.validade) return el("span", { class: "muted" }, t("não vence"));
  const dias = l.dias_para_vencer;
  const tom = l.vencida ? "erro" : (dias !== null && dias <= 60 ? "aviso" : "");
  const texto = l.vencida ? t("vencida") : (dias !== null && dias <= 60 ? plural(dias, "{n} dia", "{n} dias") : dataBR(l.validade));
  return el("span", { class: `chip ${tom}` }, texto);
}

function formLicenca(caixa, softwares, pre = {}) {
  if (!softwares?.length) {
    toast(t("Cadastre um software primeiro"));
    return;
  }
  // `pre` traz o que já se sabe — de um contrato importado ou do software
  // do risco que a pessoa está resolvendo. Nulos ficam de fora.
  const campos = { tipo: "perpetua", ...Object.fromEntries(Object.entries(pre).filter(([, v]) => v != null && v !== "")) };
  const selSoftware = el("select", {},
    ...softwares.map((s) => el("option", { value: s.id }, s.nome)));
  selSoftware.addEventListener("change", () => { campos.software_id = Number(selSoftware.value); });
  if (!softwares.some((s) => s.id === campos.software_id)) campos.software_id = softwares[0].id;
  selSoftware.value = String(campos.software_id);

  const selTipo = el("select", {},
    el("option", { value: "perpetua" }, t("Perpétua")),
    el("option", { value: "assinatura" }, t("Assinatura")),
    el("option", { value: "volume" }, t("Volume")),
    el("option", { value: "oem" }, t("OEM")),
    el("option", { value: "open_source" }, t("Open source")),
    el("option", { value: "trial" }, t("Trial")));
  selTipo.addEventListener("change", () => { campos.tipo = selTipo.value; });
  selTipo.value = campos.tipo;

  // Sem opção marcada por padrão — ver o comentário no formulário.
  const selMetrica = el("select", {},
    el("option", { value: "" }, t("Escolha…")),
    el("option", { value: "dispositivo" }, t("Por máquina — o direito acompanha o computador")),
    el("option", { value: "usuario" }, t("Por pessoa — o direito acompanha o colaborador")));
  selMetrica.addEventListener("change", () => { campos.metrica = selMetrica.value; });

  const entrada = (chave, rotulo, tipo = "text", dica = null) => {
    const i = el("input", { type: tipo, value: campos[chave] ?? "" });
    i.addEventListener("input", () => { campos[chave] = i.value; });
    return el("div", { class: "field" }, el("label", {}, rotulo), i,
      dica ? el("span", { class: "dica" }, dica) : null);
  };

  dialog({
    title: t("Nova licença"),
    body: el("div", {},
      campos.contrato_id ? el("p", { class: "recado info", style: "margin:0 0 12px" },
        t("Importada do contrato {numero_pedido}: fornecedor, vigência e valor já vêm preenchidos.", { numero_pedido: campos.numero_pedido || "" })) : null,
      el("div", { class: "field" }, el("label", {}, t("Software *")), selSoftware),
      el("div", { class: "field" }, el("label", {}, t("Tipo *")), selTipo),
      entrada("seats", t("Seats *"), "number"),

      // --- Métrica: PERGUNTADA, não assumida ---------------------------
      //
      // Nenhuma opção vem marcada, e o salvar fica bloqueado até a escolha.
      // Um valor padrão faria o operador passar reto — e o cálculo seguiria
      // errado sem ninguém perceber, que é justamente o que a métrica existe
      // para evitar.
      el("div", { class: "field" },
        el("label", {}, t("Como esta licença é contada? *")),
        selMetrica,
        el("span", { class: "dica" },
          t("Office LTSC, AutoCAD e OEM são por máquina. Microsoft 365 e Adobe CC são por pessoa."))),
      el("p", { class: "recado info", style: "margin:0" },
        t("Isto muda a conta. Uma pessoa pode usar dois computadores — se a licença for por pessoa, contar máquinas acusa excesso que não existe, e alguém compra licença que não falta.")),

      entrada("chave", t("Chave"), "text",
        t("Cifrada ao salvar. Não é devolvida em nenhuma listagem.")),
      entrada("validade", t("Validade"), "date", t("Deixe vazio em perpétua.")),
      entrada("valor_mensal", t("Valor mensal"), "text", t("Obrigatório em assinatura.")),
      entrada("valor", t("Valor pago"), "text", t("Em perpétua, volume e OEM: entra no gasto do ano da compra."))),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      {
        label: t("Salvar"), variant: "filled",
        onClick: async (fechar) => {
          if (!campos.seats) { toast(t("Informe os seats")); return false; }
          // A métrica é obrigatória: sem ela a API recusa, e a mensagem
          // genérica de validação não diria qual campo faltou.
          if (!campos.metrica) { toast(t("Escolha como a licença é contada")); return false; }
          try {
            await api.post("/licencas", campos);
            toast(t("Licença cadastrada"));
            fechar();
            await abrir("licencas", caixa);
          } catch (e) { mostrarErro(e); return false; }
        },
      },
    ],
  });
}

// ---------------------------------------------------------------------------
// Atribuições
// ---------------------------------------------------------------------------
async function abaAtribuicoes(caixa) {
  const [licencas, softwares, atribuicoes] = await Promise.all([
    api.get("/licencas"),
    api.get("/softwares").catch(() => []),
    api.get("/atribuicoes").catch(() => []),
  ]);
  const nome = Object.fromEntries((softwares || []).map((s) => [s.id, s.nome]));
  caixa.innerHTML = "";

  const comUso = licencas.filter((l) => l.seats_usados > 0 || l.seats_livres > 0);

  caixa.append(el("div", { class: "row between wrap", style: "gap:10px;align-items:center" },
    el("p", { class: "muted", style: "margin:0" },
      plural(atribuicoes.length, "{n} atribuição. Cada uma liga uma licença a uma máquina ou a uma pessoa.", "{n} atribuições. Cada uma liga uma licença a uma máquina ou a uma pessoa.")),
    el("button", {
      class: "btn filled small", type: "button",
      onclick: () => formAtribuir(caixa, licencas, softwares),
    }, t("Atribuir"))));

  if (!comUso.length) {
    caixa.append(vazio(t("Nenhuma licença cadastrada"),
      t("Cadastre uma licença primeiro — é ela que tem os seats a distribuir.")));
    return;
  }

  // Uma lista por licença, com as atribuições e a ação de liberar.
  for (const l of comUso) {
    const minhas = atribuicoes.filter((a) => a.licenca_id === l.id);
    const cheia = l.seats_livres === 0;

    caixa.append(el("div", { class: "card", style: "margin-top:14px" },
      el("div", { class: "row between wrap", style: "gap:8px;align-items:center" },
        el("div", {},
          el("b", {}, nome[l.software_id] || t("Licença #{id}", { id: l.id })),
          el("div", { class: "muted", style: "font-size:12px" },
            `${TIPO[l.tipo] || l.tipo} · ${l.metrica === "usuario"
              ? t("contada por pessoa")
              : t("contada por máquina")}`)),
        el("span", { class: `chip ${cheia ? "danger" : "ok"}` },
          t("{usados}/{seats} em uso", { usados: l.seats_usados, seats: l.seats }))),

      minhas.length
        ? el("div", { class: "table-wrap", style: "margin-top:10px" },
            el("table", { class: "tabela-numeros" },
              el("thead", {}, el("tr", {},
                el("th", {}, t("Atribuída a")),
                el("th", {}, t("Versão")),
                el("th", {}, t("Origem")),
                el("th", { class: "num" }, t("Ações")))),
              el("tbody", {}, ...minhas.map((a) => el("tr", {},
                el("td", { class: "col-nome" },
                  a.ativo_patrimonio || a.usuario_nome || "—",
                  el("div", { class: "muted", style: "font-size:11.5px" },
                    a.ativo_patrimonio ? t("máquina") : t("pessoa"))),
                el("td", {}, a.versao_instalada || "—"),
                el("td", {}, a.origem ? tServidor(a.origem) : "—"),
                el("td", { class: "num" },
                  el("button", {
                    class: "btn text small", type: "button",
                    onclick: () => liberar(caixa, l.id, a),
                  }, t("Liberar"))))))))
        : el("p", { class: "muted", style: "font-size:12.5px;margin:10px 0 0" },
            cheia
              ? t("Todos os seats em uso, mas nenhuma atribuição registrada — o número vem de outro caminho.")
              : t("Nenhum seat atribuído ainda.")),

      cheia
        ? el("p", { class: "recado aviso", style: "margin:10px 0 0" },
            t("Todos os seats em uso. Atribuir outro seria uso acima do comprado — libere um ou adquira mais."))
        : null));
  }
}

async function liberar(caixa, licencaId, a) {
  const quem = a.ativo_patrimonio || a.usuario_nome || t("este registro");
  if (!window.confirm(t("Liberar o seat de {quem}?", { quem }))) return;
  try {
    await api.del(`/licencas/${licencaId}/atribuicoes/${a.id}`);
    toast(t("Seat liberado"));
    await abrir("atribuicoes", caixa);
  } catch (e) { mostrarErro(e); }
}

function formAtribuir(caixa, licencas, softwares) {
  const porNome = Object.fromEntries((softwares || []).map((s) => [s.id, s.nome]));
  const disponiveis = licencas.filter((l) => l.seats_livres > 0);

  if (!disponiveis.length) {
    toast(t("Nenhuma licença com seat livre"));
    return;
  }

  const campos = { licenca_id: disponiveis[0].id, tipoDono: "ativo" };
  const selLicenca = el("select", {}, ...disponiveis.map((l) => el("option", {
    value: l.id,
  }, plural(l.seats_livres, "{nome} — {n} livre", "{nome} — {n} livres", { nome: porNome[l.software_id] || `#${l.id}` }))));
  selLicenca.addEventListener("change", () => {
    campos.licenca_id = Number(selLicenca.value);
  });

  // ## Escolher em vez de digitar
  //
  // O campo era um `input type="number"` pedindo o id do ativo. O patrimônio
  // é "TP98000011212" — ninguém sabe o id de cabeça, e digitar número errado
  // atribuía a licença à máquina de outra pessoa.
  //
  // `datalist` resolve sem componente novo: o valor continua sendo o id, mas
  // a lista mostra patrimônio e nome para escolher.
  const listaAtivos = el("datalist", { id: "dl-ativos" });
  const listaUsuarios = el("datalist", { id: "dl-usuarios" });

  const entradaAtivo = el("input", {
    type: "text",
    list: "dl-ativos",
    placeholder: t("Buscar por patrimônio ou modelo…"),
    autocomplete: "off",
  });
  entradaAtivo.addEventListener("input", () => {
    campos.ativo_id = Number(entradaAtivo.value) || undefined;
  });

  const entradaUsuario = el("input", {
    type: "text",
    list: "dl-usuarios",
    placeholder: t("Buscar por nome ou e-mail…"),
    autocomplete: "off",
  });
  entradaUsuario.addEventListener("input", () => {
    campos.usuario_id = Number(entradaUsuario.value) || undefined;
  });

  // As opções chegam em segundo plano: o formulário abre na hora.
  api.get("/ativos?limite=500").then((r) => {
    const itens = Array.isArray(r) ? r : (r && (r.items || r.ativos)) || [];
    for (const a of itens) {
      // Licença de software é para computador. Impressora não instala
      // programa — e aparecer aqui só confundia na hora de escolher.
      if (a.dominio === "impressora") continue;

      const rotulo = [a.patrimonio, a.numero_serie].filter(Boolean).join(" · ");
      const extra = a.modelo || a.descricao || "";
      listaAtivos.append(el("option", { value: a.id },
        rotulo + (extra ? ` — ${extra}` : "")));
    }
  }).catch(() => { /* digitar o id continua funcionando */ });

  api.get("/usuarios").then((r) => {
    const itens = Array.isArray(r) ? r : (r && r.items) || [];
    for (const u of itens) {
      listaUsuarios.append(el("option", { value: u.id },
        `${u.nome}${u.email ? ` — ${u.email}` : ""}`));
    }
  }).catch(() => { /* idem */ });

  const selDono = el("select", {},
    el("option", { value: "ativo" }, t("Máquina (ativo)")),
    el("option", { value: "usuario" }, t("Pessoa (usuário)")));
  selDono.addEventListener("change", () => { campos.tipoDono = selDono.value; });

  const campoDono = el("div", { class: "field" },
    el("label", {}, t("Atribuir a *")), entradaAtivo);
  selDono.addEventListener("change", () => {
    campoDono.innerHTML = "";
    campoDono.append(
      el("label", {}, campos.tipoDono === "ativo" ? t("Atribuir a — máquina *") : t("Atribuir a — pessoa *")),
      campos.tipoDono === "ativo" ? entradaAtivo : entradaUsuario);
  });

  dialog({
    title: t("Atribuir seat"),
    body: el("div", {},
      // Os `datalist` vão no corpo, escondidos: é deles que sai a lista de
      // patrimônios e de pessoas para escolher no campo de atribuição.
      listaAtivos,
      listaUsuarios,
      el("div", { class: "field" }, el("label", {}, t("Licença *")), selLicenca),
      el("div", { class: "field" }, el("label", {}, t("Tipo *")), selDono),
      campoDono,
      el("p", { class: "recado info", style: "margin:0" },
        t("Para licença contada **por pessoa**, atribua a um usuário — é assim que a contagem de seats por pessoa é feita. Para licença por máquina, atribua ao ativo."))),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      {
        label: t("Atribuir"), variant: "filled",
        onClick: async (fechar) => {
          const corpo = { licenca_id: campos.licenca_id };
          if (campos.tipoDono === "ativo") {
            if (!campos.ativo_id) { toast(t("Informe o ID do ativo")); return false; }
            corpo.ativo_id = campos.ativo_id;
          } else {
            if (!campos.usuario_id) { toast(t("Informe o ID do usuário")); return false; }
            corpo.usuario_id = campos.usuario_id;
          }
          try {
            await api.post(`/licencas/${corpo.licenca_id}/atribuicoes`, corpo);
            toast(t("Seat atribuído"));
            fechar();
            await abrir("atribuicoes", caixa);
          } catch (e) { mostrarErro(e); return false; }
        },
      },
    ],
  });
}

// ---------------------------------------------------------------------------
function vazio(titulo, texto) {
  return el("div", { class: "card", style: "margin-top:14px;text-align:center;padding:32px" },
    el("b", { style: "display:block;margin-bottom:6px" }, titulo),
    el("p", { class: "muted", style: "margin:0" }, texto));
}
