/**
 * Avisos — tudo o que o Nexus precisou contar, com lido, silenciar e histórico.
 *
 * Cada aviso é guardado por usuário (`/avisos`): por isso a tela sabe quando
 * ele apareceu, se já foi lido e se está silenciado. Fato que se resolveu
 * (a impressora voltou, o notebook foi devolvido) continua no histórico,
 * apagado, até sumir depois de 90 dias.
 *
 * A coluna da direita mostra como os avisos chegam: no sistema, por e-mail
 * (pelas preferências de cada um) e no resumo semanal.
 *
 * @module views/avisos
 */
import { api } from "../api.js";
import { ctx } from "../context.js";
import { el, icon, skeleton, emptyState, dialog, mostrarErro, toast } from "../ui.js";
import { LOCALE } from "../idioma.js";

const ABAS = [["todos", "Todos"], ["nao_lidos", "Não lidos"], ["acao", "Pedem ação"]];

const ic = (nome, tamanho = 20) => el("span", { class: "av-ic-svg", html: icon(nome, tamanho) });

export async function renderAvisos(root) {
  ctx.setTitle("Avisos");
  ctx.setFab(null);
  root.innerHTML = "";

  const estado = { aba: "todos", tipo: null, limite: 30 };
  let dados = null;

  const sub = el("p", { class: "muted av-sub" }, "Tudo o que o Nexus precisou te contar");
  const btnTodos = el("button", { class: "btn filled", type: "button" }, ic("check", 18), "Marcar todos como lidos");
  btnTodos.addEventListener("click", () => marcarTodos());

  const abas = el("div", { class: "av-abas", role: "tablist" });
  const tipo = el("div", { class: "av-tipo" });
  const lista = el("div", { class: "card av-lista" }, skeleton(5));
  const lateral = el("div", { class: "av-lateral" });

  root.append(
    el("div", { class: "av-topo" },
      el("div", {}, el("h1", { class: "page-title" }, "Avisos"), sub),
      el("div", { class: "av-acoes" }, btnTodos)),
    el("div", { class: "av-grade" },
      el("div", { class: "av-principal" }, el("div", { class: "av-barra" }, abas, tipo), lista),
      lateral));

  async function carregar() {
    try {
      dados = await api.get("/avisos", { filtro: estado.aba, tipo: estado.tipo || undefined, limite: estado.limite });
    } catch (e) {
      lista.replaceChildren(emptyState("bell", "Não foi possível carregar", e.message));
      return;
    }
    pintar();
  }

  function pintar() {
    btnTodos.disabled = !dados.contagens.nao_lidos;

    abas.replaceChildren(...ABAS.map(([valor, rotulo]) => {
      const b = el("button", { type: "button", role: "tab", class: "av-aba" + (estado.aba === valor ? " on" : ""),
        "aria-selected": String(estado.aba === valor) },
      rotulo, el("span", { class: "av-qtd" }, String(dados.contagens[valor])));
      b.addEventListener("click", () => { estado.aba = valor; estado.limite = 30; carregar(); });
      return b;
    }));
    pintarTipo();
    pintarLista();
    pintarLateral();
  }

  function pintarTipo() {
    const rotulo = dados.tipos.find((t) => t.tipo === estado.tipo)?.rotulo;
    const b = el("button", { type: "button", class: "av-tipo-btn" + (estado.tipo ? " on" : "") },
      estado.tipo ? ic("close", 14) : ic("plus", 14), estado.tipo ? rotulo || "Tipo" : "Tipo");
    b.addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (estado.tipo) { estado.tipo = null; carregar(); return; }
      menuTipo(b);
    });
    tipo.replaceChildren(b);
  }

  function menuTipo(ancora) {
    document.querySelector(".av-menu")?.remove();
    const menu = el("div", { class: "av-menu", role: "menu" },
      ...(dados.tipos.length ? dados.tipos.map((t) => {
        const item = el("button", { type: "button", role: "menuitem" }, t.rotulo, el("span", { class: "muted" }, String(t.quantidade)));
        item.addEventListener("click", () => { menu.remove(); estado.tipo = t.tipo; carregar(); });
        return item;
      }) : [el("span", { class: "muted", style: "padding:8px 12px" }, "Nenhum tipo nesta aba")]));
    tipo.append(menu);
    const fora = (ev) => { if (!menu.contains(ev.target) && ev.target !== ancora) { menu.remove(); document.removeEventListener("click", fora); } };
    setTimeout(() => document.addEventListener("click", fora), 0);
  }

  function pintarLista() {
    if (!dados.itens.length) {
      const msg = estado.aba === "nao_lidos" ? ["Tudo lido", "Nenhum aviso novo por enquanto."]
        : estado.aba === "acao" ? ["Nada pedindo ação", "Quando algo depender de você, aparece aqui."]
          : ["Nenhum aviso", "Devoluções, impressoras, transferências e contratos aparecem aqui quando precisarem de você."];
      lista.replaceChildren(emptyState("bell", ...msg));
      return;
    }
    const grupos = new Map();
    for (const a of dados.itens) {
      const g = grupoDoDia(a.criado_em);
      if (!grupos.has(g)) grupos.set(g, []);
      grupos.get(g).push(a);
    }
    const partes = [];
    for (const [nome, itens] of grupos) {
      partes.push(el("div", { class: "av-grupo" }, nome));
      for (const a of itens) partes.push(linha(a));
    }
    const mais = el("button", { type: "button", class: "av-mais" }, "Carregar mais");
    mais.hidden = !dados.tem_mais;
    mais.addEventListener("click", () => { estado.limite += 30; carregar(); });
    partes.push(el("div", { class: "av-rodape" },
      el("span", { class: "muted" }, `Avisos lidos somem depois de ${dados.retencao_dias} dias`), mais));
    lista.replaceChildren(...partes);
  }

  function linha(a) {
    const classe = ["av-item", `tom-${a.nivel}`, a.lido ? "" : "novo", a.resolvido ? "resolvido" : ""].filter(Boolean).join(" ");
    const acoes = el("div", { class: "av-item-acoes" });
    if (a.rota && a.acao && !a.resolvido) {
      const ir = el("button", { type: "button", class: "btn " + (a.pede_acao && a.nivel === "erro" ? "filled" : "outline") + " small" }, a.acao);
      ir.addEventListener("click", (ev) => { ev.stopPropagation(); abrir(a); });
      acoes.append(ir);
    }
    if (!a.resolvido && (a.pede_acao || !a.lido)) {
      const sil = el("button", { type: "button", class: "btn outline small" }, "Silenciar 24 h");
      sil.addEventListener("click", async (ev) => {
        ev.stopPropagation();
        try { await api.post(`/avisos/${a.id}/silenciar`, { horas: 24 }); avisarSino(); await carregar(); toast("Aviso silenciado por 24 horas"); } catch (e) { mostrarErro(e); }
      });
      acoes.append(sil);
    }
    const item = el("div", { class: classe, role: "button", tabindex: "0" },
      el("span", { class: "av-item-ic" }, ic(a.icone || "bell")),
      el("div", { class: "av-item-texto" },
        el("b", {}, a.lido ? null : el("i", { class: "av-ponto", "aria-label": "não lido" }), a.titulo),
        el("span", { class: "av-item-detalhe" }, a.detalhe || ""),
        a.resolvido ? el("span", { class: "av-resolvido" }, "resolvido") : null,
        acoes.childElementCount ? acoes : null),
      el("span", { class: "av-hora" }, hora(a.criado_em)));
    const abrirEste = () => (a.rota ? abrir(a) : marcarLido(a));
    item.addEventListener("click", abrirEste);
    item.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); abrirEste(); } });
    return item;
  }

  async function marcarLido(a) {
    if (a.lido) return;
    try { await api.post(`/avisos/${a.id}/lido`, {}); avisarSino(); await carregar(); } catch (e) { mostrarErro(e); }
  }

  async function abrir(a) {
    if (!a.lido) { try { await api.post(`/avisos/${a.id}/lido`, {}); avisarSino(); } catch { /* abre mesmo assim */ } }
    location.hash = a.rota;
  }

  async function marcarTodos() {
    try {
      const r = await api.post("/avisos/lidos", {});
      avisarSino();
      toast(r.marcados === 1 ? "1 aviso marcado como lido" : `${r.marcados} avisos marcados como lidos`);
      await carregar();
    } catch (e) { mostrarErro(e); }
  }

  function pintarLateral() {
    const canal = (nome, titulo, texto, tom = "") => el("div", { class: "av-canal" },
      el("span", { class: `av-canal-ic ${tom}` }, ic(nome)),
      el("div", {}, el("b", {}, titulo), el("span", { class: "muted" }, texto)));

    const silenciados = el("div", { class: "card av-silenciados" }, el("h2", {}, "Silenciados"));
    if (!dados.silenciados.length) silenciados.append(el("p", { class: "muted" }, "Nenhum aviso silenciado."));
    for (const s of dados.silenciados) {
      const volta = el("button", { type: "button", class: "av-link", title: "Voltar a mostrar" }, "Reativar");
      volta.addEventListener("click", async () => {
        try { await api.del(`/avisos/${s.id}/silenciar`); avisarSino(); await carregar(); } catch (e) { mostrarErro(e); }
      });
      silenciados.append(el("div", { class: "av-sil" },
        el("span", {}, `${s.titulo} · até ${ateQuando(s.silenciado_ate)}`), volta));
    }

    lateral.replaceChildren(
      el("div", { class: "card av-recebe" },
        el("div", { class: "av-recebe-cab" }, el("h2", {}, "Como você recebe")),
        canal("bell", "No sistema", "todos os avisos"),
        canal("email", "Por e-mail", "escolhido em cada empréstimo, transferência, contrato e impressora")),
      silenciados);
  }

  await carregar();
}

function avisarSino() {
  window.dispatchEvent(new Event("nexus:avisos-lidos"));
}

function grupoDoDia(iso) {
  const d = new Date(iso);
  const hoje = new Date();
  const inicio = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const dias = Math.round((inicio(hoje) - inicio(d)) / 86400000);
  if (dias <= 0) return "Hoje";
  if (dias === 1) return "Ontem";
  if (dias < 7) return "Esta semana";
  return d.toLocaleDateString(LOCALE, { month: "long", year: "numeric" }).replace(/^./, (c) => c.toUpperCase());
}

function hora(iso) {
  const d = new Date(iso);
  const dias = Math.round((Date.now() - d.getTime()) / 86400000);
  return dias >= 2 ? d.toLocaleDateString(LOCALE, { day: "2-digit", month: "2-digit" })
    : d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
}

function ateQuando(iso) {
  const d = new Date(iso);
  const amanha = new Date();
  amanha.setDate(amanha.getDate() + 1);
  const hh = d.toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === new Date().toDateString()) return `hoje ${hh}`;
  if (d.toDateString() === amanha.toDateString()) return `amanhã ${hh}`;
  return `${d.toLocaleDateString(LOCALE, { day: "2-digit", month: "2-digit" })} ${hh}`;
}
