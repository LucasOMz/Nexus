/**
 * Leitura de ativos — câmera, leitor USB ou digitação.
 *
 * Três modos:
 * - **Consultar**: lê a etiqueta e mostra na hora com quem está, a sala, a
 *   garantia e a última leitura, com as ações mais usadas à mão.
 * - **Inventariar sala**: confere uma sala contra o cadastro (uma contagem
 *   com a localização como escopo): o que foi achado, o que está cadastrado
 *   em outro lugar (corrige ali mesmo) e o que falta.
 * - **Gerar etiquetas**: QR em branco para colar e cadastrar depois.
 *
 * A câmera lê o QR pelo `BarcodeDetector` do navegador (Android, ChromeOS,
 * macOS). Onde ele não existe, a câmera não decodifica e a tela diz isso —
 * o leitor USB (que digita o código e aperta Enter) funciona em qualquer um.
 *
 * @module views/scanner
 */
import { api } from "../api.js";
import { state } from "../state.js";
import { ctx } from "../context.js";
import { el, icon, toast, dialog, confirmSheet, statusBadge, fmtDate, mostrarErro } from "../ui.js";
import { openForm as openFormManutencao } from "./manutencoes.js";
import { loadLookups, optionsOf } from "../lookups.js";
import { mensagemErro } from "../erros.js";
import { abrirNovoAtivo, abrirNovoAtivoComQR, abrirTransferencia } from "./ativos.js";

// O estado fica no módulo: sobrevive a redesenhos e à troca de modo.
let modo = "consultar";
let historico = [];             // leituras do modo Consultar nesta sessão
let ultimo = null;              // { ativo?, codigo, lidoEm, situacao?, cadastradoEm? }
let conferencia = null;         // painel da contagem de sala em andamento
let raiz = null;
let caixaCamera = null;          // o quadro da câmera sobrevive aos redesenhos

const chaveConferencia = () => `nexus.leitura.conferencia.${state.plantaId ?? "todas"}`;
const podeContar = () => state.podeModulo("contagens");
const podeEscrever = () => state.canWrite;

// ===========================================================================
// Câmera
// ===========================================================================
const camera = { stream: null, timer: null, frente: false, lanterna: false, ultimoCodigo: "", ultimoEm: 0 };

/** Desliga a câmera. O roteador chama ao sair da tela. */
export function stopScanner() {
  clearInterval(camera.timer);
  camera.timer = null;
  camera.stream?.getTracks().forEach((t) => t.stop());
  camera.stream = null;
  camera.lanterna = false;
}

async function ligarCamera(caixa, aoLer) {
  if (!navigator.mediaDevices?.getUserMedia) {
    toast("Este navegador não dá acesso à câmera. Use o leitor USB ou digite o código.");
    return;
  }
  stopScanner();
  try {
    camera.stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: camera.frente ? "user" : "environment", width: { ideal: 1280 } }, audio: false,
    });
  } catch (e) {
    toast(e.name === "NotAllowedError" ? "A câmera foi bloqueada. Libere o acesso nas permissões do navegador." : "Não foi possível abrir a câmera.");
    return;
  }
  desenharCamera(caixa, aoLer);
}

function desenharCamera(caixa, aoLer) {
  const ligada = !!camera.stream;
  const video = el("video", { class: "lt-video", autoplay: true, muted: true, playsinline: true });
  const decodifica = "BarcodeDetector" in window;
  const trilha = camera.stream?.getVideoTracks()[0];
  const temLanterna = !!trilha?.getCapabilities?.().torch;

  const botoes = el("div", { class: "lt-cam-botoes" },
    ligada && temLanterna ? el("button", { type: "button", class: "lt-cam-btn" + (camera.lanterna ? " ativo" : ""), html: icon("lanterna", 16) + " Lanterna",
      onclick: async () => {
        camera.lanterna = !camera.lanterna;
        try { await trilha.applyConstraints({ advanced: [{ torch: camera.lanterna }] }); } catch { toast("A lanterna não respondeu"); }
        desenharCamera(caixa, aoLer);
      } }) : null,
    ligada ? el("button", { type: "button", class: "lt-cam-btn", html: icon("camera", 16) + " Trocar",
      onclick: () => { camera.frente = !camera.frente; ligarCamera(caixa, aoLer); } }) : null,
    ligada ? el("button", { type: "button", class: "lt-cam-btn", "aria-label": "Desligar câmera", html: icon("close", 16),
      onclick: () => { stopScanner(); desenharCamera(caixa, aoLer); } }) : null);

  const mira = el("div", { class: "lt-mira" + (ligada ? " ligada" : "") },
    el("span", { class: "c1" }), el("span", { class: "c2" }), el("span", { class: "c3" }), el("span", { class: "c4" }),
    ligada ? el("span", { class: "lt-linha" }) : el("span", { class: "lt-mira-qr", html: icon("qr", 64) }));

  let rodape;
  if (!ligada) {
    rodape = el("div", { class: "lt-cam-rodape" },
      el("button", { type: "button", class: "btn filled", html: icon("camera", 18) + " Ligar câmera", onclick: () => ligarCamera(caixa, aoLer) }),
      el("span", {}, "Ou use o leitor USB: ele digita o código no campo abaixo"));
  } else if (!decodifica) {
    rodape = el("div", { class: "lt-cam-rodape aviso" }, "Este navegador não lê QR pela câmera. Use o leitor USB ou digite o código.");
  } else {
    rodape = el("div", { class: "lt-cam-rodape" }, "Centralize a etiqueta · leitura automática");
  }

  caixa.classList.toggle("desligada", !ligada);
  caixa.replaceChildren(...[ligada ? video : null, mira, botoes, rodape].filter(Boolean));
  if (!ligada) return;
  video.srcObject = camera.stream;
  if (!decodifica) return;

  const detector = new window.BarcodeDetector({ formats: ["qr_code", "code_128", "code_39", "data_matrix"] });
  clearInterval(camera.timer);
  camera.timer = setInterval(async () => {
    if (video.readyState < 2) return;
    try {
      const [achado] = await detector.detect(video);
      if (!achado?.rawValue) return;
      // A mesma etiqueta parada na frente da câmera não conta de novo.
      const agora = Date.now();
      if (achado.rawValue === camera.ultimoCodigo && agora - camera.ultimoEm < 3000) return;
      camera.ultimoCodigo = achado.rawValue;
      camera.ultimoEm = agora;
      navigator.vibrate?.(60);
      aoLer(achado.rawValue);
    } catch { /* quadro ilegível: tenta no próximo */ }
  }, 350);
}

// ---------------------------------------------------------------------------
// Etiquetas em branco (QR sem dono, para colar e cadastrar depois)
// ---------------------------------------------------------------------------
let resumoEtiquetasEl = null;

/** Baixa o PDF do lote (tamanho exato, para imprimir em qualquer impressora). */
async function baixarPdfLote(lote, quantidade) {
  const parametros = new URLSearchParams({ lote });
  if (quantidade > 0) parametros.set("quantidade", quantidade);
  const a = document.createElement("a");
  a.href = await api.blob(`/zerados/etiquetas.pdf?${parametros}`);
  a.download = `etiquetas_branco_${lote}.pdf`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

/** Escolhe o destino (impressora cadastrada ou PDF) e a quantidade. */
async function imprimirLote(lote, livres) {
  let dispositivos = [];
  try { dispositivos = await api.get("/print/dispositivos"); } catch { dispositivos = []; }

  const destino = el("select", {},
    el("option", { value: "pdf" }, "Baixar PDF (imprimir em qualquer impressora)"),
    ...dispositivos.map((d) => el("option", { value: `d${d.id}` }, `Imprimir em ${d.nome}${d.padrao ? " (padrão)" : ""}`)),
  );
  const qtd = el("input", { type: "number", min: "1", value: String(Math.max(1, livres || 1)), style: "width:110px" });

  dialog({
    title: `Imprimir lote ${lote}`,
    body: el("div", {},
      el("p", { class: "muted", style: "margin-top:0" }, `${livres} etiqueta(s) ainda livre(s) neste lote.`),
      el("div", { class: "field" }, el("label", {}, "Destino"), destino),
      el("div", { class: "field" }, el("label", {}, "Quantidade"), qtd),
    ),
    actions: [
      { label: "Cancelar", variant: "text" },
      { label: "Continuar", variant: "filled", onClick: async (close) => {
        try {
          const n = Math.max(1, Number(qtd.value) || 1);
          if (destino.value === "pdf") {
            await baixarPdfLote(lote, n);
            toast("PDF gerado");
          } else {
            const r = await api.post("/zerados/imprimir", {
              lote, quantidade: n, dispositivo_id: Number(destino.value.slice(1)),
            });
            toast(r.status === "error" ? (r.detail || "Falha ao imprimir") : `${r.quantidade} etiqueta(s) enviadas`);
          }
          close();
          atualizarResumoEtiquetas();
        } catch (e) { mostrarErro(e, "imprimir as etiquetas em branco"); }
      } },
    ],
  });
}

/** Recarrega o resumo (livres por lote) exibido na tela. */
async function atualizarResumoEtiquetas() {
  if (!resumoEtiquetasEl) return;
  try {
    const livres = await api.get("/zerados", { status: "livre", por_pagina: 1 });
    const lotes = await api.get("/zerados/lotes");

    resumoEtiquetasEl.innerHTML = "";
    resumoEtiquetasEl.append(
      el("p", { style: "margin:0 0 12px;font-weight:600" },
        `${livres.livres} etiqueta(s) livre(s) · ${lotes.length} lote(s)`),
    );
    if (!lotes.length) {
      resumoEtiquetasEl.append(el("p", { class: "muted", style: "margin:0" }, "Nenhum lote gerado ainda."));
      return;
    }

    const lista = el("div", {});
    for (const l of lotes.slice(0, 8)) {
      const btnImprimir = el("button", {
        class: "btn tonal small",
        onclick: () => imprimirLote(l.lote, l.livres),
        html: icon("print", 16) + " Imprimir",
      });
      btnImprimir.disabled = l.livres === 0;
      lista.append(el("div", { class: "list-row" },
        el("div", { class: "list-main" },
          el("div", { class: "list-title" }, l.lote),
          el("div", { class: "list-sub" },
            `${l.total} etiqueta(s) · ${l.livres} livre(s) · ${l.usados} usada(s) · ${fmtDate(l.criado_em, true)}`),
        ),
        el("div", { class: "row" },
          btnImprimir,
          el("button", {
            class: "btn outlined small",
            onclick: () => baixarPdfLote(l.lote, l.livres).catch((e) => mostrarErro(e, "gerar o PDF")),
            html: icon("download", 16) + " PDF",
          }),
        ),
      ));
    }
    resumoEtiquetasEl.append(lista);
  } catch (e) {
    resumoEtiquetasEl.innerHTML = "";
    resumoEtiquetasEl.append(el("p", { class: "text-error", style: "margin:0" }, e.message));
  }
}

/** Card "Etiquetas em branco": quantidade + geração. */
function secaoEtiquetasBrancas() {
  const qtd = el("input", { type: "number", min: "1", max: "1000", value: "10", style: "width:110px" });
  const gerar = el("button", { class: "btn filled small", html: icon("add", 18) + " Gerar etiquetas em branco" });
  const resumo = el("div", { style: "margin-top:16px" });
  resumoEtiquetasEl = resumo;

  gerar.addEventListener("click", async () => {
    const quantidade = Number(qtd.value) || 0;
    if (quantidade < 1) { toast("Informe a quantidade de etiquetas"); return; }
    gerar.disabled = true;
    try {
      const r = await api.post("/zerados", { quantidade, dominio: state.dominio });
      toast(`${r.quantidade} etiqueta(s) em branco geradas — lote ${r.lote}`);
      await atualizarResumoEtiquetas();
      imprimirLote(r.lote, r.quantidade);
    } catch (e) {
      mostrarErro(e, "gerar as etiquetas em branco");
    } finally {
      gerar.disabled = false;
    }
  });

  const card = el("div", { class: "card mt" },
    el("div", { class: "section-title", style: "margin:0" }, "Etiquetas em branco"),
    el("p", { class: "muted", style: "font-size:13px;margin:6px 0 16px" },
      "Gere QR Codes sem dono, imprima e cole nos equipamentos. Ao ler um deles em Consultar, "
      + "o cadastro abre já vinculado à etiqueta — basta preencher os dados."),
    el("div", { class: "row", style: "gap:12px;align-items:flex-end;flex-wrap:wrap" },
      el("div", { class: "field", style: "margin:0" }, el("label", {}, "Quantidade"), qtd),
      gerar,
    ),
    resumo,
  );
  atualizarResumoEtiquetas();
  return card;
}

async function atribuir(ativo) {
  const lookups = await loadLookups();
  const sel = el("select", { html: optionsOf(lookups.usuarios, { label: "nome" }) });
  dialog({
    title: "Atribuir a colaborador",
    body: el("div", { class: "field" }, el("label", {}, "Colaborador"), sel),
    actions: [
      { label: "Cancelar", variant: "text" },
      { label: "Atribuir e gerar Termo", variant: "filled", onClick: async (close) => {
        if (!sel.value) { toast("Selecione um colaborador"); return; }
        try { await api.post(`/ativos/${ativo.id}/atribuir`, { usuario_id: Number(sel.value) }); close(); toast("Atribuído — Termo gerado"); }
        catch (e) { mostrarErro(e); }
      } },
    ],
  });
}

async function imprimir(ativo) {
  try {
    const res = await api.post("/print/batch", { ativo_ids: [ativo.id], formato: "zpl", copies: 1 });
    const erro = res.jobs.find((j) => j.status === "error");
    if (erro) toast(mensagemErro(erro.detail, erro.status) || "Falha ao imprimir");
    else toast("Etiqueta enviada para o dispositivo de impressão");
  } catch (e) { mostrarErro(e); }
}

async function leituraContador(ativo) {
  const contador = el("input", { type: "number", min: 0, value: ativo.contador_paginas || 0 });
  dialog({
    title: "Leitura de contador",
    body: el("div", { class: "field" }, el("label", {}, "Contador atual (páginas)"), contador),
    actions: [
      { label: "Cancelar", variant: "text" },
      { label: "Registrar", variant: "filled", onClick: async (close) => {
        try { await api.post(`/ativos/${ativo.id}/leituras`, { contador: Number(contador.value) || 0 }); close(); toast("Leitura registrada"); }
        catch (e) { mostrarErro(e); }
      } },
    ],
  });
}

// ===========================================================================
// Leitura
// ===========================================================================
function relativo(iso) {
  if (!iso) return "";
  const min = Math.round((Date.now() - new Date(iso)) / 60000);
  if (min < 1) return "agora";
  if (min < 60) return `${min} min`;
  if (min < 24 * 60) return `${Math.round(min / 60)} h`;
  return fmtDate(iso);
}

function haQuantoTempo(iso) {
  if (!iso) return "primeira leitura";
  const dias = Math.floor((Date.now() - new Date(iso)) / 86400000);
  if (dias < 1) return "hoje";
  if (dias === 1) return "ontem";
  return `há ${dias} dias`;
}

function garantiaTexto(data) {
  if (!data) return ["sem garantia cadastrada", "muted"];
  const d = new Date(data + "T12:00");
  return d >= new Date() ? [`até ${d.toLocaleDateString("pt-BR")}`, ""] : [`vencida em ${d.toLocaleDateString("pt-BR")}`, "ativos-aviso"];
}

async function processar(codigo) {
  const texto = (codigo || "").trim();
  if (!texto) return;
  if (modo === "inventario") return lerNaConferencia(texto);
  try {
    const res = await api.post("/scanner/buscar", { codigo: texto });
    // Etiqueta EM BRANCO (gerada sem ativo): abre o cadastro já vinculado.
    if (res.tipo === "zerado") {
      abrirCadastroDeEtiqueta(res.zerado);
      return;
    }
    const ativo = res.ativo;
    ultimo = { ativo, codigo: texto, lidoEm: new Date().toISOString() };
    historico = [ultimo, ...historico.filter((h) => h.ativo?.id !== ativo.id)].slice(0, 30);
    desenhar();
  } catch (e) {
    ultimo = { codigo: texto, lidoEm: new Date().toISOString(), erro: e.message };
    desenhar();
  }
}

async function lerNaConferencia(texto) {
  if (!conferencia) { toast("Escolha a sala que vai conferir"); escolherSala(); return; }
  if (!podeEscrever()) { toast("Seu perfil só consulta: a conferência precisa de permissão de escrita"); return; }
  try {
    const r = await api.post(`/contagens/${conferencia.id}/ler`, { codigo: texto });
    let ativo = null;
    if (r.item.ativo_id) {
      ativo = (await api.post("/scanner/buscar", { codigo: texto }).catch(() => null))?.ativo || null;
    }
    if (r.repetido) toast(`${r.item.ativo_patrimonio} já tinha sido lido`);
    conferencia = await api.get(`/contagens/${conferencia.id}/painel`);
    const linha = conferencia.lidos.find((l) => (r.item.ativo_id ? l.ativo_id === r.item.ativo_id : l.item_id === r.item.id));
    ultimo = { ativo, codigo: texto, lidoEm: new Date().toISOString(), situacao: linha?.situacao, cadastradoEm: linha?.cadastrado_em };
    desenhar();
  } catch (e) { mostrarErro(e, "registrar a leitura"); }
}

/** Etiqueta em branco lida: leva o operador direto para o cadastro do equipamento. */
function abrirCadastroDeEtiqueta(zerado) {
  if (!state.podeModulo("ativos") || !state.canWrite) {
    dialog({
      title: `Etiqueta em branco ${zerado.codigo}`,
      body: el("p", { style: "margin:0" },
        "Esta etiqueta ainda não está vinculada a nenhum equipamento, e você não tem permissão para cadastrar ativos. "
        + "Peça a um usuário com permissão de escrita para fazer o cadastro."),
      actions: [{ label: "Fechar", variant: "text" }],
    });
    return;
  }
  abrirNovoAtivoComQR(zerado.payload, zerado.codigo, (ativo) => {
    toast(`Ativo ${ativo.patrimonio} cadastrado com a etiqueta ${zerado.codigo}`);
    atualizarResumoEtiquetas();
    processar(ativo.numero_serie);
  });
}

// ===========================================================================
// Ações sobre o equipamento lido
// ===========================================================================
async function abrirManutencao(ativo) {
  try {
    const lookups = await loadLookups();
    await openFormManutencao(lookups, ativo);
  } catch (e) { mostrarErro(e, "abrir a manutenção"); }
}

async function transferir(ativo) {
  try {
    const [lookups, plantas] = await Promise.all([loadLookups(), api.get("/plantas/opcoes").catch(() => [])]);
    abrirTransferencia([ativo], lookups, plantas.filter((p) => p.ativa !== false), () => processar(ativo.patrimonio || ativo.numero_serie));
  } catch (e) { mostrarErro(e, "abrir a transferência"); }
}

function abrirFicha(ativo) {
  location.hash = `#/ativos?busca=${encodeURIComponent(ativo.patrimonio || ativo.numero_serie)}&destaque=${ativo.id}`;
}

// ===========================================================================
// Conferência de sala
// ===========================================================================
async function carregarConferencia() {
  const id = localStorage.getItem(chaveConferencia());
  if (!id) { conferencia = null; return; }
  try {
    const p = await api.get(`/contagens/${id}/painel`);
    conferencia = ["aberta", "em_contagem"].includes(p.status) ? p : null;
  } catch { conferencia = null; }
  if (!conferencia) localStorage.removeItem(chaveConferencia());
}

async function escolherSala() {
  if (!podeEscrever()) { toast("Seu perfil só consulta: abrir uma conferência precisa de permissão de escrita"); return; }
  let lookups, abertas;
  try {
    [lookups, abertas] = await Promise.all([loadLookups(), api.get("/contagens", { size: 100 })]);
  } catch (e) { mostrarErro(e); return; }
  const salas = lookups.localizacoes || [];
  if (!salas.length) {
    dialog({ title: "Nenhuma sala cadastrada",
      body: el("p", { style: "margin:0" }, "Cadastre as salas (localizações) em Administração para conferir cada uma contra o cadastro."),
      actions: [{ label: "Fechar", variant: "text" }] });
    return;
  }
  const emAndamento = new Map((abertas.items || [])
    .filter((c) => c.localizacao_id && ["aberta", "em_contagem"].includes(c.status))
    .map((c) => [c.localizacao_id, c]));
  const sel = el("select", {}, ...salas.map((s) => el("option", { value: s.id },
    s.nome + (emAndamento.has(s.id) ? ` — conferência em andamento (${emAndamento.get(s.id).lidos} lidos)` : ""))));
  if (conferencia?.localizacao_id) sel.value = conferencia.localizacao_id;
  dialog({
    title: "Sala em conferência",
    body: el("div", {},
      el("p", { class: "muted", style: "margin-top:0" }, "Escolha a sala e leia tudo o que está nela. O sistema compara com o cadastro e mostra o que está em outro lugar e o que falta."),
      el("div", { class: "field" }, el("label", {}, "Sala"), sel)),
    actions: [
      { label: "Cancelar", variant: "text" },
      { label: "Conferir esta sala", variant: "filled", onClick: async (close) => {
        const salaId = Number(sel.value);
        try {
          let c = emAndamento.get(salaId);
          if (!c) {
            const nome = `${salas.find((s) => s.id === salaId)?.nome || "Sala"} · ${new Date().toLocaleDateString("pt-BR")}`;
            c = await api.post("/contagens", { nome, localizacao_id: salaId, dominio: state.dominio });
          }
          localStorage.setItem(chaveConferencia(), String(c.id));
          await carregarConferencia();
          ultimo = null;
          close();
          desenhar();
        } catch (e) { mostrarErro(e, "abrir a conferência"); }
      } },
    ],
  });
}

async function corrigirLocal(linha) {
  try {
    const r = await api.post(`/contagens/${conferencia.id}/corrigir-local/${linha.ativo_id}`, {});
    toast(`${linha.patrimonio} agora consta em ${r.localizacao}`);
    conferencia = await api.get(`/contagens/${conferencia.id}/painel`);
    if (ultimo?.ativo?.id === linha.ativo_id) { ultimo.situacao = "encontrado"; ultimo.ativo.localizacao = r.localizacao; }
    desenhar();
  } catch (e) { mostrarErro(e, "corrigir o local"); }
}

function cadastrarLido(linha) {
  abrirNovoAtivo({ numero_serie: linha.codigo_lido, localizacao_id: conferencia.localizacao_id }, async (ativo) => {
    toast(`Ativo ${ativo.patrimonio || ativo.numero_serie} cadastrado nesta sala`);
    // Lê de novo: agora o código é de um ativo, e entra como encontrado.
    await lerNaConferencia(ativo.numero_serie);
  });
}

async function concluirConferencia() {
  const c = conferencia;
  const faltam = c.faltam.length;
  const ok = await confirmSheet("Concluir conferência",
    `${c.encontrados} de ${c.esperados} encontrados${faltam ? `, ${faltam} faltando` : ""}`
    + `${c.outro_local ? `, ${c.outro_local} de outro local` : ""}${c.nao_cadastrados ? `, ${c.nao_cadastrados} fora do inventário` : ""}. `
    + "Depois de concluída, a sala não recebe mais leituras; o relatório e a aprovação ficam em Contagens.",
    { confirmLabel: "Concluir", danger: false });
  if (!ok) return;
  try {
    await api.post(`/contagens/${c.id}/finalizar`, {});
    localStorage.removeItem(chaveConferencia());
    conferencia = null;
    ultimo = null;
    toast(`Conferência de ${c.sala} concluída`);
    desenhar();
  } catch (e) { mostrarErro(e, "concluir a conferência"); }
}

function verFaltam() {
  const c = conferencia;
  dialog({
    title: `Faltam ${c.faltam.length} em ${c.sala}`,
    body: c.faltam.length
      ? el("div", { class: "lt-faltam" }, ...c.faltam.map((f) => el("div", { class: "lt-faltam-item" },
        el("b", {}, `${f.patrimonio || f.numero_serie}${f.modelo ? " · " + f.modelo : ""}`),
        el("span", { class: "muted" }, f.com_quem ? `com ${f.com_quem}` : "sem responsável"))))
      : el("p", { style: "margin:0" }, "Tudo o que está cadastrado nesta sala já foi lido."),
    actions: [{ label: "Fechar", variant: "text" }],
  });
}

function exportar() {
  const c = conferencia;
  const rotulo = { encontrado: "Encontrado", outro_local: "De outro local", nao_cadastrado: "Fora do inventário" };
  const linhas = [["Situação", "Patrimônio", "Nº de série / código lido", "Modelo", "Com quem", "Cadastrado em", "Lido em"],
    ...c.lidos.map((l) => [rotulo[l.situacao], l.patrimonio || "", l.numero_serie || l.codigo_lido, l.modelo || "", l.com_quem || "",
      l.cadastrado_em || "", l.lido_em ? new Date(l.lido_em).toLocaleString("pt-BR") : ""]),
    ...c.faltam.map((f) => ["Faltando", f.patrimonio || "", f.numero_serie || "", f.modelo || "", f.com_quem || "", c.sala, ""])];
  const csv = linhas.map((l) => l.map((v) => `"${String(v).replace(/"/g, '""')}"`).join(";")).join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8" }));
  a.download = `conferencia_${c.sala.replace(/[^\w-]+/g, "_")}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

// ===========================================================================
// Tela
// ===========================================================================
export async function renderScanner(root) {
  raiz = root;
  caixaCamera = null;
  ctx.setTitle("Leitura");
  ctx.setFab(null);
  if (modo === "inventario" && !podeContar()) modo = "consultar";
  if (modo === "inventario") await carregarConferencia();
  desenhar();
}

function desenhar() {
  if (!raiz?.isConnected) return;
  const modos = [["consultar", "Consultar"], podeContar() ? ["inventario", "Inventariar sala"] : null, ["etiquetas", "Gerar etiquetas"]].filter(Boolean);
  const topo = el("div", { class: "ativos-topo row between wrap" },
    el("div", {}, el("h1", { class: "page-title" }, "Leitura de ativos"),
      el("p", { class: "page-sub" }, "Aponte a câmera ou use um leitor USB · consulta, inventário de sala e etiquetas")),
    el("div", { class: "lt-modos", role: "tablist", "aria-label": "Modo de leitura" },
      ...modos.map(([chave, rotulo]) => el("button", { type: "button", role: "tab", class: modo === chave ? "ativo" : "",
        "aria-selected": String(modo === chave),
        onclick: async () => {
          if (modo === chave) return;
          modo = chave;
          ultimo = null;
          if (chave === "etiquetas") stopScanner();
          if (chave === "inventario") await carregarConferencia();
          desenhar();
        } }, rotulo))));

  if (modo === "etiquetas") {
    stopScanner();
    caixaCamera = null;
    raiz.replaceChildren(topo, secaoEtiquetasBrancas());
    return;
  }

  // A câmera continua ligada entre redesenhos: o mesmo quadro muda de lugar.
  const novaCamera = !caixaCamera;
  if (novaCamera) caixaCamera = el("div", { class: "lt-camera" });
  const entrada = el("input", { type: "text", autocomplete: "off", autocapitalize: "off", spellcheck: "false",
    placeholder: "Digite ou bipe o patrimônio, série ou hostname", "aria-label": "Código lido" });
  entrada.addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const v = entrada.value;
    entrada.value = "";
    processar(v);
  });

  const esquerda = el("div", { class: "lt-coluna" },
    caixaCamera,
    el("label", { class: "card lt-entrada" }, el("span", { html: icon("teclado", 18) }), entrada, el("kbd", {}, "Enter")),
    modo === "inventario" ? cartaoSala() : null);
  const direita = el("div", { class: "lt-coluna" },
    cartaoUltimo(),
    modo === "inventario" ? (conferencia ? listaConferencia() : null) : listaSessao());

  raiz.replaceChildren(topo, el("div", { class: "lt-layout" }, esquerda, direita));
  if (novaCamera) desenharCamera(caixaCamera, processar);
  // Com leitor USB, o foco já fica no campo: é só bipar.
  if (!matchMedia("(pointer: coarse)").matches) setTimeout(() => entrada.focus({ preventScroll: true }), 50);
}

function cartaoUltimo() {
  if (!ultimo) {
    return el("section", { class: "card lt-ultimo vazio" },
      el("span", { class: "lt-ultimo-icone", html: icon("qr", 22) }),
      el("div", {}, el("b", {}, modo === "inventario" ? "Pronto para conferir" : "Nenhuma leitura ainda"),
        el("p", { class: "muted" }, modo === "inventario" && !conferencia
          ? "Escolha a sala e leia cada equipamento que estiver nela."
          : "Aponte a câmera para a etiqueta, bipe com o leitor ou digite o código.")));
  }
  const a = ultimo.ativo;
  if (!a) {
    const fora = ultimo.situacao === "nao_cadastrado" || !!ultimo.erro;
    return el("section", { class: "card lt-ultimo" },
      el("div", { class: "lt-ultimo-topo" },
        el("span", { class: "lt-ultimo-icone erro", html: fora ? "?" : icon("info", 22) }),
        el("div", { class: "lt-ultimo-titulo" },
          el("span", { class: "muted" }, `Último lido · ${relativo(ultimo.lidoEm)}`),
          el("h2", {}, ultimo.codigo.length > 40 ? ultimo.codigo.slice(0, 40) + "…" : ultimo.codigo))),
      el("p", { class: "lt-ultimo-aviso" }, ultimo.erro || "Não está no inventário."),
      podeEscrever() && state.podeModulo("ativos") && !ultimo.codigo.includes(":")
        ? el("div", { class: "lt-acoes" }, el("button", { type: "button", class: "btn outline", html: icon("add", 16) + " Cadastrar com este nº de série",
          onclick: () => abrirNovoAtivo({ numero_serie: ultimo.codigo, ...(conferencia ? { localizacao_id: conferencia.localizacao_id } : {}) },
            (novo) => processar(novo.numero_serie)) }))
        : null);
  }

  const [garantia, tomGarantia] = garantiaTexto(a.data_garantia);
  let sala = a.localizacao || "sem sala cadastrada";
  let tomSala = "";
  if (modo === "inventario" && ultimo.situacao === "encontrado") { sala += " · confere"; tomSala = "ativos-ok"; }
  if (modo === "inventario" && ultimo.situacao === "outro_local") { sala = `cadastrado em ${ultimo.cadastradoEm}`; tomSala = "ativos-aviso"; }
  const tom = modo === "inventario" && ultimo.situacao === "outro_local" ? "aviso" : "ok";

  const podeAtivos = state.podeModulo("ativos") && podeEscrever();
  const acoes = [
    podeAtivos ? ["Atribuir", "user", () => atribuir(a)] : null,
    podeAtivos && state.podeModulo("movimentacoes") ? ["Transferir", "transferir", () => transferir(a)] : null,
    state.podeModulo("manutencoes") && podeEscrever() ? ["Manutenção", "manutencoes", () => abrirManutencao(a)] : null,
    podeAtivos ? ["Reimprimir etiqueta", "print", () => imprimir(a)] : null,
    podeAtivos && a.dominio === "impressora" ? ["Contador", "counter", () => leituraContador(a)] : null,
    state.podeModulo("ativos") ? ["Abrir ficha", "abrir", () => abrirFicha(a)] : null,
  ].filter(Boolean);

  return el("section", { class: "card lt-ultimo" },
    el("div", { class: "lt-ultimo-topo" },
      el("span", { class: `lt-ultimo-icone ${tom}`, html: icon(tom === "aviso" ? "mapPin" : "check", 22) }),
      el("div", { class: "lt-ultimo-titulo" },
        el("span", { class: "muted" }, `Último lido · ${relativo(ultimo.lidoEm)}`),
        el("h2", {}, `${a.patrimonio || a.numero_serie}${a.modelo ? " · " + [a.marca, a.modelo].filter(Boolean).join(" ") : ""}`)),
      el("span", { html: statusBadge(a.status) })),
    el("dl", { class: "lt-dados" },
      el("dt", {}, "Com quem está"), el("dd", {}, a.com_quem || "—"),
      el("dt", {}, "Sala"), el("dd", { class: tomSala }, sala),
      el("dt", {}, "Garantia"), el("dd", { class: tomGarantia }, garantia),
      el("dt", {}, "Última leitura"), el("dd", {}, haQuantoTempo(a.ultima_leitura_em))),
    acoes.length ? el("div", { class: "lt-acoes" }, ...acoes.map(([rotulo, ic, fn]) =>
      el("button", { type: "button", class: "btn outline", html: icon(ic, 16) + " " + rotulo, onclick: fn }))) : null);
}

function listaSessao() {
  return el("section", { class: "card ct-painel lt-lista" },
    el("div", { class: "lt-lista-topo" },
      el("h2", { class: "ct-painel-titulo" }, `Lidos nesta sessão · ${historico.length}`),
      historico.length ? el("button", { type: "button", class: "btn text small", onclick: () => { historico = []; ultimo = null; desenhar(); } }, "Limpar") : null),
    ...(historico.length ? historico.map((h) => el("button", { type: "button", class: "lt-item",
      onclick: () => { ultimo = h; desenhar(); } },
    el("span", { class: "ct-decidir-icone ok", html: icon("check", 18) }),
    el("span", { class: "lt-item-texto" },
      el("b", {}, `${h.ativo.patrimonio || h.ativo.numero_serie}${h.ativo.modelo ? " · " + h.ativo.modelo : ""}`),
      el("span", { class: "muted" }, h.ativo.com_quem || h.ativo.localizacao || "—")),
    el("span", { class: "muted lt-item-quando" }, relativo(h.lidoEm))))
      : [el("p", { class: "muted lt-vazio" }, "As leituras desta sessão aparecem aqui.")]));
}

function cartaoSala() {
  const c = conferencia;
  if (!c) {
    return el("section", { class: "card ct-painel lt-sala" },
      el("h2", { class: "ct-painel-titulo" }, "Sala em conferência"),
      el("p", { class: "muted", style: "margin:0 0 12px" }, "Nenhuma sala sendo conferida agora."),
      el("button", { type: "button", class: "btn filled", html: icon("porta", 18) + " Escolher sala", onclick: escolherSala }));
  }
  const total = Math.max(c.esperados + c.outro_local, 1);
  const pct = (n) => `${(n / total) * 100}%`;
  const faltam = c.faltam.length;
  return el("section", { class: "card ct-painel lt-sala" },
    el("div", { class: "lt-lista-topo" },
      el("h2", { class: "ct-painel-titulo" }, "Sala em conferência"),
      el("button", { type: "button", class: "btn text small", onclick: escolherSala }, "Trocar sala")),
    el("div", { class: "lt-sala-nome" },
      el("span", { class: "lt-sala-icone", html: icon("porta", 22) }),
      el("div", {}, el("b", {}, c.sala), el("span", { class: "muted" }, `${c.esperados} esperado${c.esperados === 1 ? "" : "s"} pelo cadastro`))),
    el("div", { class: "lt-barra", role: "img", "aria-label": `${c.encontrados} encontrados, ${c.outro_local} de outra sala, ${faltam} faltam` },
      el("span", { class: "ok", style: `width:${pct(c.encontrados)}` }),
      el("span", { class: "aviso", style: `width:${pct(c.outro_local)}` })),
    el("div", { class: "emp-legenda lt-legenda" },
      el("span", { class: "lt-chave ok" }, `Encontrados ${c.encontrados}`),
      el("span", { class: "lt-chave aviso" }, `De outra sala ${c.outro_local}`),
      el("span", { class: "lt-chave" }, `Faltam ${faltam}`),
      c.nao_cadastrados ? el("span", { class: "lt-chave erro" }, `Fora do inventário ${c.nao_cadastrados}`) : null));
}

function listaConferencia() {
  const c = conferencia;
  const itens = c.lidos.map((l) => {
    let icone = ["ok", icon("check", 18)], sub = l.com_quem || "sem responsável", lado;
    if (l.situacao === "outro_local") {
      icone = ["aviso", icon("mapPin", 18)];
      sub = `Cadastrado em ${l.cadastrado_em} · encontrado aqui`;
      lado = podeEscrever() && l.mesma_planta
        ? el("button", { type: "button", class: "btn filled small", onclick: () => corrigirLocal(l) }, "Corrigir local")
        : el("span", { class: "muted lt-item-quando" }, "outra planta");
    } else if (l.situacao === "nao_cadastrado") {
      icone = ["erro", "?"];
      sub = "Não está no inventário";
      lado = podeEscrever() && state.podeModulo("ativos") && !l.codigo_lido.includes(":")
        ? el("button", { type: "button", class: "btn outline small", onclick: () => cadastrarLido(l) }, "Cadastrar") : null;
    }
    return el("div", { class: "lt-item" },
      el("span", { class: `ct-decidir-icone ${icone[0]}`, html: icone[1] }),
      el("span", { class: "lt-item-texto" },
        el("b", {}, l.ativo_id ? `${l.patrimonio || l.numero_serie}${l.modelo ? " · " + l.modelo : ""}` : `SN ${l.codigo_lido.slice(0, 40)}`),
        el("span", { class: "muted" }, sub)),
      lado || el("span", { class: "muted lt-item-quando" }, relativo(l.lido_em)));
  });
  return el("section", { class: "card ct-painel lt-lista" },
    el("div", { class: "lt-lista-topo" },
      el("h2", { class: "ct-painel-titulo" }, `Lidos nesta conferência · ${c.lidos.length}`),
      c.lidos.length || c.faltam.length ? el("button", { type: "button", class: "btn text small", onclick: exportar }, "Exportar") : null),
    ...(itens.length ? itens : [el("p", { class: "muted lt-vazio" }, "Leia o primeiro equipamento da sala.")]),
    el("div", { class: "lt-rodape" },
      podeEscrever() ? el("button", { type: "button", class: "btn filled", onclick: concluirConferencia }, "Concluir conferência") : null,
      el("button", { type: "button", class: "btn outline", disabled: !c.faltam.length, onclick: verFaltam },
        c.faltam.length ? `Ver ${c.faltam.length === 1 ? "o que falta" : `os ${c.faltam.length} que faltam`}` : "Nada faltando")));
}
