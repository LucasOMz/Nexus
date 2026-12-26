/**
 * Importação de ativos e de linhas de celular por CSV — as três etapas.
 *
 * ## Por que três, e não um botão de "enviar"
 *
 * Importação é a operação mais destrutiva do sistema: um arquivo com 500
 * linhas erradas cria 500 ativos errados de uma vez, e desfazer à mão é pior
 * que não ter feito.
 *
 * ```
 * 1. MODELO      as colunas, o que é obrigatório, e o arquivo para baixar
 * 2. PRÉVIA      o que será importado — com foto, e o que será criado
 * 3. CONFIRMAÇÃO o número final, e a lembrança de que haverá backup
 * ```
 *
 * A etapa 2 é a que importa: ela deixa a decisão ser tomada **olhando o
 * resultado**, e não imaginando. Quem vê "348 válidas, 4 inválidas, 3
 * categorias serão criadas" decide diferente de quem só vê um botão.
 *
 * ## A prévia não grava
 *
 * O backend lê e valida sem tocar no banco. Só a etapa 3 grava — e grava com
 * backup automático antes.
 *
 * @module views/importar_ativos
 */
import { api } from "../api.js";
import { fotoProtegida } from "../fotos.js";
import { ROTULO_INVENTARIO, state } from "../state.js";
import { el, icon, toast, dialog, mostrarErro } from "../ui.js";
import { plural, t, tServidor } from "../idioma.js";
import { fmtNumero, porMes } from "./linhas.js";

const ATIVOS = () => ({
  titulo: t("Importar ativos por CSV"), rota: "/ativos/importar", modelo: "modelo-ativos.csv",
  // O inventário vai junto: cada um tem a sua ficha técnica, com colunas próprias.
  filtro: { dominio: state.dominio },
  cartao: cartaoPrevia,
  concluido: (n) => plural(n, "{n} ativo importado", "{n} ativos importados"),
  pergunta: (n) => plural(n, "Importar {n} ativo?", "Importar {n} ativos?"),
  botao: (n) => plural(n, "Importar {n} ativo", "Importar {n} ativos"),
});

const LINHAS = () => ({
  titulo: t("Importar linhas por planilha"), rota: "/linhas/importar", modelo: "modelo-linhas.csv", filtro: {},
  cartao: cartaoDeLinha,
  concluido: (n) => plural(n, "{n} linha importada", "{n} linhas importadas"),
  pergunta: (n) => plural(n, "Importar {n} linha?", "Importar {n} linhas?"),
  botao: (n) => plural(n, "Importar {n} linha", "Importar {n} linhas"),
});

/** Os botões das telas, visíveis apenas para administrador. */
export const importarAtivos = (aoTerminar) => abrirImportacao(ATIVOS(), aoTerminar);
export const importarLinhas = (aoTerminar) => abrirImportacao(LINHAS(), aoTerminar);

function abrirImportacao(tipo, aoTerminar) {
  const caixa = el("div", {});
  const estado = { arquivo: null, analise: null };

  const dlg = dialog({
    title: tipo.titulo,
    wide: true,
    body: caixa,
    actions: [{ label: t("Fechar"), variant: "text" }],
  });

  const desenhar = () => {
    caixa.innerHTML = "";
    if (estado.analise) {
      caixa.append(previa(tipo, estado.analise, estado.arquivo, voltar, confirmar));
    } else {
      caixa.append(etapaModelo(tipo, escolher));
    }
  };

  const voltar = () => { estado.analise = null; desenhar(); };

  function escolher(arquivo) {
    estado.arquivo = arquivo;
    analisar(arquivo).then((a) => { estado.analise = a; desenhar(); }).catch((e) => mostrarErro(e));
  }

  async function analisar(arquivo) {
    const corpo = new FormData();
    corpo.append("arquivo", arquivo);
    return api.postForm(`${tipo.rota}/analisar`, corpo);
  }

  async function confirmar() {
    const corpo = new FormData();
    corpo.append("arquivo", estado.arquivo);
    try {
      const r = await api.postForm(`${tipo.rota}/confirmar`, corpo);
      toast(tServidor(r.mensagem) || tipo.concluido(r.criados));
      if (dlg?.close) dlg.close();
      if (aoTerminar) aoTerminar();
    } catch (e) {
      // 409 traz a razão em `detail` — geralmente "nada válido" ou "sem
      // backup". Mostrar isso é melhor que um "erro" genérico.
      mostrarErro(e);
    }
  }

  desenhar();
}

// ---------------------------------------------------------------------------
// Etapa 1 — as colunas e o modelo
// ---------------------------------------------------------------------------
// O servidor marca nomes e exemplos com crase; na tela ela só atrapalha.
const semCrase = (texto) => tServidor(texto).replaceAll("`", "");

function etapaModelo(tipo, aoEscolher) {
  const lista = el("div", { class: "imp-colunas" },
    el("p", { class: "muted" }, t("Carregando as colunas…")));

  api.get(`${tipo.rota}/colunas`, tipo.filtro).then((d) => {
    lista.innerHTML = "";
    lista.append(
      el("p", { class: "muted", style: "margin:0 0 10px" },
        t("A planilha precisa ter uma linha de cabeçalho com estes nomes. A ordem não importa; colunas a mais são ignoradas.")),
      el("div", { class: "imp-tabela" },
        el("div", { class: "imp-linha imp-cabecalho" },
          el("span", {}, t("Coluna")),
          el("span", {}, t("Obrigatória")),
          el("span", {}, t("O que preencher"))),
        ...d.colunas.map((c) => el("div", { class: "imp-linha" },
          el("code", {}, c.nome),
          el("span", { class: c.obrigatoria ? "chip erro" : "chip" },
            c.obrigatoria ? t("sim") : t("opcional")),
          el("span", { class: "muted" }, semCrase(c.descricao))))),
    );
  }).catch((e) => {
    lista.innerHTML = "";
    lista.append(el("p", { class: "text-error" }, tServidor(e.message)));
  });

  // --- anexo ------------------------------------------------------------
  const entrada = el("input", { type: "file", accept: ".csv,text/csv", style: "display:none" });
  entrada.addEventListener("change", () => {
    const f = entrada.files?.[0];
    if (f) aoEscolher(f);
  });

  const soltar = el("div", { class: "imp-soltar" },
    el("div", { html: icon("download", 30) }),
    el("b", {}, t("Arraste o CSV aqui")),
    el("div", { class: "muted", style: "font-size:12.5px" },
      t("ou clique para escolher o arquivo")),
    el("div", { class: "muted", style: "font-size:12px;margin-top:6px" },
      t("No Excel: Salvar como → CSV UTF-8 (delimitado por vírgulas).")));
  soltar.addEventListener("click", () => entrada.click());
  soltar.addEventListener("dragover", (e) => { e.preventDefault(); soltar.classList.add("sobre"); });
  soltar.addEventListener("dragleave", () => soltar.classList.remove("sobre"));
  soltar.addEventListener("drop", (e) => {
    e.preventDefault();
    soltar.classList.remove("sobre");
    const f = e.dataTransfer?.files?.[0];
    if (f) aoEscolher(f);
  });

  return el("div", {},
    el("div", { class: "row between wrap", style: "gap:10px;align-items:center" },
      el("b", {}, t("1. Como preencher a planilha")),
      el("button", { class: "btn tonal small", onclick: () => baixarModelo(tipo),
        html: icon("download", 15) + " " + t("Baixar modelo") })),
    el("div", { style: "margin-top:10px" }, lista),
    el("div", { style: "margin-top:18px" },
      el("b", {}, t("2. Anexe o arquivo")),
      el("div", { style: "margin-top:8px" }, soltar, entrada)),
  );
}

function baixarModelo(tipo) {
  // O download precisa do token, então não dá para usar um `<a href>` direto:
  // a rota exige administrador. Busca e entrega ao navegador.
  //
  // `api.blob` **já devolve a URL** do objeto criado — e não o `Blob`. Chamar
  // `URL.createObjectURL` de novo em cima dela falha com
  // "Overload resolution failed", porque uma string não é `Blob`.
  //
  // Os outros quatro lugares que usam `api.blob` já tratavam como URL
  // (`const url = await api.blob(...)`). Era só aqui que não.
  api.blob(`${tipo.rota}/modelo`).then((url) => {
    const a = el("a", { href: url, download: tipo.modelo });
    document.body.append(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }).catch(mostrarErro);
}

// ---------------------------------------------------------------------------
// Etapa 2 — a prévia
// ---------------------------------------------------------------------------
function previa(tipo, a, arquivo, aoVoltar, aoConfirmar) {
  if (a.erro_geral) {
    return el("div", {},
      el("div", { class: "recado erro" },
        el("b", {}, t("O arquivo não pôde ser lido")),
        el("div", { style: "margin-top:6px" }, tServidor(a.erro_geral))),
      el("div", { class: "row", style: "gap:8px;margin-top:16px" },
        el("button", { class: "btn tonal", onclick: aoVoltar }, t("Escolher outro arquivo"))));
  }

  const validas = a.linhas.filter((l) => l.ok);
  const invalidas = a.linhas.filter((l) => !l.ok);
  const bloqueado = validas.length === 0;

  return el("div", {},
    el("div", { class: "row between wrap", style: "gap:10px;align-items:center" },
      el("div", {},
        el("b", {}, t("Prévia do que será importado")),
        el("div", { class: "muted", style: "font-size:12.5px" }, arquivo?.name || "")),
      el("button", { class: "btn text small", onclick: aoVoltar }, t("Trocar arquivo"))),

    // --- números ---------------------------------------------------------
    el("div", { class: "resumo-numeros", style: "margin:14px 0" },
      numero(a.validas, t("Serão importadas"), a.validas > 0 ? "ok" : ""),
      numero(a.invalidas, t("Com erro"), a.invalidas > 0 ? "erro" : ""),
      numero(a.total, t("Linhas no arquivo"))),

    // --- o que será CRIADO -----------------------------------------------
    //
    // O aviso mais importante da tela: sem ele, quem importa descobre depois
    // que "Notbook" e "Notebook" viraram duas categorias.
    a.a_criar?.length
      ? el("div", { class: "recado info", style: "margin-bottom:14px" },
          el("b", {}, plural(a.a_criar.length, "{n} cadastro que ainda não existe será criado:", "{n} cadastros que ainda não existem serão criados:")),
          el("div", { style: "margin-top:6px" }, a.a_criar.map(tServidor).join(" · ")),
          el("div", { class: "muted", style: "font-size:12px;margin-top:6px" },
            t("Confira se não é erro de digitação — \"Notbook\" e \"Notebook\" virariam dois cadastros diferentes.")))
      : null,

    a.colunas_desconhecidas?.length
      ? el("p", { class: "muted", style: "font-size:12.5px;margin:0 0 10px" },
          t("Colunas ignoradas por não serem reconhecidas: {colunas_desconhecidas}", { colunas_desconhecidas: a.colunas_desconhecidas.join(", ") }))
      : null,

    // --- linhas ----------------------------------------------------------
    el("div", { class: "imp-previas" },
      ...validas.slice(0, 100).map(tipo.cartao),
      validas.length > 100
        ? el("p", { class: "muted", style: "margin:8px 0" },
            plural(validas.length - 100, "… e mais {n} linha válida não mostrada.", "… e mais {n} linhas válidas não mostradas."))
        : null),

    invalidas.length
      ? el("div", { style: "margin-top:14px" },
          el("b", { class: "text-error" }, plural(invalidas.length, "{n} linha NÃO será importada", "{n} linhas NÃO serão importadas")),
          el("div", { class: "imp-previas", style: "margin-top:8px" },
            ...invalidas.slice(0, 50).map((l) => el("div", { class: "imp-previa imp-erro" },
              el("b", {}, t("Linha {numero}", { numero: l.numero })),
              el("div", { class: "muted", style: "font-size:12.5px" },
                l.erros.map(semCrase).join(" · "))))))
      : null,

    // --- confirmação -----------------------------------------------------
    el("div", { class: "recado aviso", style: "margin-top:18px" },
      el("b", {}, t("3. Confirmar")),
      el("div", { style: "margin-top:6px" },
        t("Um backup do banco é criado automaticamente antes de gravar. Se algo sair errado, é por ele que se volta atrás."))),

    el("div", { class: "row", style: "gap:8px;margin-top:12px" },
      el("button", {
        class: "btn filled", disabled: bloqueado,
        onclick: () => {
          if (!window.confirm(
            `${tipo.pergunta(a.validas)}\n\n${t("Um backup será criado antes. As linhas com erro serão ignoradas.")}`
          )) return;
          aoConfirmar();
        },
      }, bloqueado ? t("Nada válido para importar") : tipo.botao(a.validas)),
      el("button", { class: "btn text", onclick: aoVoltar }, t("Voltar"))),
  );
}

function cartaoPrevia(l) {
  const foto = l.foto_id
    ? fotoProtegida(l.foto_id, { class: "imp-foto", loading: "lazy",
        alt: t("Foto {foto_id}", { foto_id: l.foto_id }) })
    : el("div", { class: "imp-foto imp-sem-foto", html: icon("image", 18) });

  return el("div", { class: "imp-previa" },
    el("div", { class: "imp-previa-linha1" },
      el("span", { class: "chip" }, ROTULO_INVENTARIO[l.dominio] || "—"),
      el("b", {}, l.patrimonio || "—"),
      el("span", { class: "muted", style: "font-size:12px" }, t("linha {numero}", { numero: l.numero }))),
    el("div", { class: "imp-previa-corpo" },
      foto,
      el("div", { class: "muted", style: "font-size:12.5px;min-width:0" },
        [l.marca, l.modelo].filter(Boolean).join(" ") || t("sem marca/modelo"),
        l.valor ? el("div", {}, `R$ ${l.valor}`) : null,
        l.criar?.length
          ? el("div", { class: "text-aviso" }, t("cria: {itens}", { itens: l.criar.map(tServidor).join(", ") }))
          : null,
        l.avisos?.length
          ? el("div", { class: "muted" }, l.avisos.map(tServidor).join(" · "))
          : null)),
  );
}

function cartaoDeLinha(l) {
  return el("div", { class: "imp-previa" },
    el("div", { class: "imp-previa-linha1" },
      el("b", {}, fmtNumero(l.telefone)),
      el("span", { class: "muted", style: "font-size:12px" }, t("linha {numero}", { numero: l.numero }))),
    el("div", { class: "muted", style: "font-size:12.5px" },
      [l.operadora, l.plano, l.valor_mensal == null ? null : porMes(l.valor_mensal)].filter(Boolean).join(" · "),
      el("div", {}, l.aparelho ? t("No aparelho {codigo}", { codigo: l.aparelho }) : t("Sem aparelho"))));
}

function numero(valor, rotulo, tom = "") {
  return el("div", { class: `numero ${tom}` },
    el("span", { class: "numero-valor" }, String(valor ?? 0)),
    el("span", { class: "numero-rotulo" }, rotulo));
}
