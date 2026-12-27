/**
 * A TV do convidado: abre com o link, sem login, e só mostra.
 *
 * É uma página separada do sistema. Não usa a conta de quem estiver com o Nexus
 * aberto neste navegador, e o servidor devolve tudo pronto num pedido só.
 *
 * @module tv_convidado
 */
import { t } from "./idioma.js";
import { state } from "./state.js";
import { SW_VERSION } from "./version.js";
import { abrirTV } from "./views/tv.js";

const codigo = location.hash.slice(1);
// Só nesta página, sem mexer no que está guardado no navegador.
Object.assign(state, { access: null, refresh: null, user: null, geral: true });

async function pedir(rota = "", method = "GET") {
  const r = await fetch(`/api/v1/tv/convidado${rota}`, { method, headers: { "X-Nexus-Link": codigo }, cache: "no-store", credentials: "omit", signal: AbortSignal.timeout(30000) });
  const corpo = await r.json().catch(() => ({}));
  if (r.ok) return corpo;
  throw Object.assign(new Error(typeof corpo.detail === "string" ? corpo.detail : t("Não foi possível carregar agora.")), { status: r.status, fechado: r.status === 404 && !rota });
}

// Uma TV fica meses ligada: quando o Nexus é atualizado, a página abre de novo sozinha.
const VER_VERSAO_MS = 10 * 60_000;
setInterval(async () => {
  const texto = await fetch("/js/version.js", { cache: "no-store" }).then(r => (r.ok ? r.text() : ""), () => "");
  const nova = texto.match(/SW_VERSION = "(v\d+)"/)?.[1];
  if (nova && nova !== SW_VERSION) location.reload();
}, VER_VERSAO_MS);

let agora = null;
abrirTV({
  async telas() {
    agora = await pedir();
    document.title = `${agora.nome} — Nexus`;
    // Com uma planta só, os blocos não repetem o nome dela em cada linha.
    state.user = { papel: "convidado", planta_id: agora.planta ? 1 : null, permissoes_efetivas: { modulos: [], inventarios: [] } };
    if (!agora.tv.telas.length) throw Object.assign(new Error(t("As telas deste link não existem mais. Peça outro a quem enviou.")), { fechado: true });
    // Os números mudam a cada minuto; a montagem, não.
    return { telas: agora.telas.map(({ id, nome, blocos }) => ({ id, nome, blocos })), tv: agora.tv };
  },
  blocos: (tela) => tela.blocos,
  dados: (tela) => ({ planta: agora.planta, blocos: agora.telas.find(x => x.id === tela.id).dados }),
  eventos: () => agora.eventos,
  pagina: ({ id }) => pedir(`/pagina/${id}`, "POST"),
});
