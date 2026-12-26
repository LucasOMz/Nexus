/**
 * Leitura rápida — a janela do botão "Ler QR code".
 *
 * Lê uma etiqueta sem sair da tela: primeiro a câmera (ou o código digitado),
 * depois o essencial do equipamento, com o caminho para a ficha. Contagem de
 * sala e etiquetas em branco continuam na tela de Leitura.
 *
 * @module views/leitura_rapida
 */
import { api } from "../api.js";
import { ctx } from "../context.js";
import { t, tServidor } from "../idioma.js";
import { ROTULO_INVENTARIO, state } from "../state.js";
import { dialog, el, icon, statusBadge } from "../ui.js";
import { abrirCadastroDeEtiqueta, desenharCamera, garantiaTexto, haQuantoTempo, ligarCamera, stopScanner } from "./scanner.js";

export function abrirLeituraRapida() {
  const corpo = el("div", { class: "lr-corpo" });
  const { overlay, dlg } = dialog({ title: t("Ler QR code"), body: corpo, fixa: true });
  const titulo = dlg.querySelector("h2");
  dlg.classList.add("lr-janela");
  dlg.setAttribute("role", "dialog");
  dlg.setAttribute("aria-modal", "true");
  dlg.setAttribute("aria-label", t("Ler QR code"));

  // Fechar por qualquer caminho desliga a câmera.
  const teclado = (e) => { if (e.key === "Escape" && overlay.isConnected) fechar(); };
  const fechar = () => { stopScanner(); document.removeEventListener("keydown", teclado); overlay.remove(); };
  document.addEventListener("keydown", teclado);
  overlay.addEventListener("click", (e) => { if (e.target === overlay) fechar(); });
  dlg.append(el("button", { type: "button", class: "iconbtn lr-fechar", "aria-label": t("Fechar"), html: icon("close", 20), onclick: fechar }));
  const irPara = (destino) => { fechar(); location.hash = destino; };

  function telaLeitura() {
    let buscando = false;
    titulo.textContent = t("Ler QR code");
    const temCamera = "BarcodeDetector" in window && !!navigator.mediaDevices?.getUserMedia;
    const caixa = temCamera ? el("div", { class: "lt-camera" }) : null;
    const retorno = el("p", { class: "lr-retorno", role: "status" });
    const codigo = el("input", { type: "text", autocomplete: "off", autocapitalize: "off", spellcheck: "false",
      placeholder: t("Patrimônio ou nº de série"), "aria-label": t("Código lido") });

    const ler = async (texto) => {
      const lido = (texto || "").trim();
      if (!lido || buscando) return;
      buscando = true;
      retorno.textContent = t("Procurando…");
      retorno.classList.remove("erro");
      try {
        const achado = await api.request("POST", "/scanner/buscar", { body: { codigo: lido }, enfileirar: false });
        if (!overlay.isConnected) return;
        if (achado.tipo === "zerado") { fechar(); abrirCadastroDeEtiqueta(achado.zerado, (ativo) => { location.hash = `#/ativos?id=${ativo.id}`; }); return; }
        telaEquipamento(achado.ativo);
      } catch (e) {
        retorno.textContent = tServidor(e.message);
        retorno.classList.add("erro");
        codigo.select();
      } finally { buscando = false; }
    };

    corpo.replaceChildren(...[
      caixa || el("p", { class: "lr-sem-camera" }, el("span", { html: icon("info", 18) }), t("Este navegador não lê QR pela câmera. Use o leitor USB ou digite o código.")),
      el("form", { onsubmit: (e) => { e.preventDefault(); ler(codigo.value); } }, codigo,
        el("button", { type: "submit", class: "btn filled" }, t("Buscar"))),
      retorno,
      el("button", { type: "button", class: "btn text lr-completa", onclick: () => { fechar(); ctx.navigate("scanner"); } }, t("Conferir sala ou gerar etiquetas")),
    ]);
    if (caixa) { desenharCamera(caixa, ler); ligarCamera(caixa, ler); }
    // No celular, focar o campo abriria o teclado por cima da câmera.
    if (!matchMedia("(pointer: coarse)").matches) codigo.focus({ preventScroll: true });
  }

  function telaEquipamento(a) {
    stopScanner();
    titulo.textContent = t("Equipamento encontrado");
    const [garantia, tomGarantia] = garantiaTexto(a.data_garantia);
    const ficha = state.podeModulo("ativos")
      ? el("button", { type: "button", class: "btn filled", html: icon("abrir", 18) + " " + t("Abrir ficha"), onclick: () => irPara(`#/ativos?id=${a.id}`) }) : null;
    const outro = el("button", { type: "button", class: "btn outline", html: icon("qr", 18) + " " + t("Ler outro"), onclick: telaLeitura });
    corpo.replaceChildren(
      el("div", { class: "lt-ultimo-topo" },
        el("span", { class: "lt-ultimo-icone ok", html: icon("check", 22) }),
        el("div", { class: "lt-ultimo-titulo" },
          el("span", { class: "muted" }, [ROTULO_INVENTARIO[a.dominio], a.hostname].filter(Boolean).join(" · ")),
          el("h3", {}, a.patrimonio || a.numero_serie),
          el("span", {}, [a.marca, a.modelo].filter(Boolean).join(" "))),
        el("span", { html: statusBadge(a.status) })),
      el("dl", { class: "lt-dados lr-dados" }, ...[
        [t("Com quem está"), a.com_quem || "—"],
        [t("Sala"), a.localizacao || t("sem sala cadastrada")],
        [t("Planta"), a.planta || "—"],
        [t("Nº de série"), a.numero_serie || "—"],
        [t("Garantia"), garantia, tomGarantia],
        [t("Última leitura"), haQuantoTempo(a.ultima_leitura_em)],
      ].flatMap(([rotulo, valor, tom]) => [el("dt", {}, rotulo), el("dd", { class: tom || "" }, valor)])),
      el("div", { class: "lr-acoes" }, outro, ficha || ""));
    (ficha || outro).focus();
  }

  telaLeitura();
}
