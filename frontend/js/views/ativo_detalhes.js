/**
 * "Detalhes Completos" de um ativo — o que o agente coletou.
 *
 * ## Por que uma tela separada do formulário
 *
 * A janelinha do ativo é **editável**: hostname, MAC, SO, CPU, RAM. Quem
 * digita ali está corrigindo o cadastro.
 *
 * Aqui é **somente leitura**, e por um motivo: este dado veio da máquina, não
 * de uma pessoa. Se fosse editável, o próximo agente sobrescreveria a
 * edição sem aviso — e o técnico não entenderia por que o dado "voltou".
 *
 * ## O que a tela responde, em ordem
 *
 * 1. **Quando foi a última coleta** — é o que diz se o agente está vivo.
 * 2. **O que mudou, e quando** — o histórico com diff.
 * 3. **O hardware completo** — o que não cabe num formulário.
 *
 * @module views/ativo_detalhes
 */
import { api } from "../api.js";
import { el, dialog, skeleton, emptyState, toast } from "../ui.js";
import { LOCALE, plural, t, tServidor } from "../idioma.js";

/** Formata uma data como "há 3 dias", que é o que importa aqui. */
function desde(iso) {
  if (!iso) return t("nunca");
  const d = new Date(iso);
  const min = Math.round((Date.now() - d.getTime()) / 60000);
  if (min < 1) return t("agora");
  if (min < 60) return t("há {n} min", { n: min });
  const h = Math.round(min / 60);
  if (h < 24) return t("há {n} h", { n: h });
  const dias = Math.round(h / 24);
  return plural(dias, "há {n} dia", "há {n} dias");
}

function dataHora(iso) {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString(LOCALE);
  } catch {
    return String(iso);
  }
}

/** Um par rótulo/valor, ignorando vazios. */
function linha(rotulo, valor) {
  if (valor === null || valor === undefined || valor === "") return null;
  return el("div", { class: "list-row" },
    el("div", { class: "list-main" },
      el("div", { class: "list-sub" }, rotulo),
      el("div", { class: "list-title" }, String(valor))));
}

function secao(titulo, ...filhos) {
  const uteis = filhos.filter(Boolean);
  if (!uteis.length) return null;
  return el("div", { style: "margin-bottom:18px" },
    el("h3", { class: "secao-titulo", style: "margin:0 0 8px" }, titulo),
    ...uteis);
}

/**
 * Abre o painel de detalhes de um ativo.
 *
 * @param {object} ativo — o registro da lista (precisa de `id` e `dominio`)
 */

/**
 * Janela com os programas instalados nesta máquina.
 *
 * ## Por que janela própria
 *
 * A lista tem ~150 linhas. Dentro de "Detalhes" ela empurrava o hardware, os
 * usuários e o histórico para baixo — informação que se consulta sempre ficava
 * escondida atrás de informação que se consulta às vezes.
 *
 * Aqui ela aparece sozinha, e quem abre já sabe o que veio ver.
 */
export function abrirSoftwares(ativo) {
  const corpo = el("div", {});
  corpo.append(skeleton(4));

  const janela = dialog({
    title: t("Softwares — {patrimonio}", { patrimonio: ativo.patrimonio || ativo.numero_serie || t("ativo") }),
    body: corpo,
    wide: true,
    actions: [{ label: t("Fechar"), variant: "tonal", onClick: (fechar) => fechar() }],
  });

  janela.dlg.classList.add("dialog-software");

  api.get(`/ativos/${ativo.id}/software`).then((dados) => {
    corpo.innerHTML = "";

    const linhas = dados?.softwares || [];

    if (!linhas.length) {
      corpo.append(el("div", { class: "card" },
        el("p", { style: "margin:0 0 6px;font-weight:500" }, t("Nenhum programa reportado")),
        el("p", { class: "muted", style: "margin:0;font-size:13px" },
          t("O agente envia a lista junto com o inventário — use \"Atualizar agora\" no agente para não esperar o ciclo diário."))));
      return;
    }

    const quando = dados.coletado_em
      ? new Date(dados.coletado_em).toLocaleString(LOCALE)
      : null;

    const campoBusca = el("input", {
      class: "field",
      type: "search",
      placeholder: t("Filtrar programa…"),
      style: "width:100%;margin-bottom:10px;box-sizing:border-box",
    });

    const contagem = el("p", {
      class: "muted",
      style: "margin:0 0 10px;font-size:12.5px",
    }, plural(linhas.length, "{n} programa", "{n} programas") + (quando ? ` · ${t("última coleta em {quando}", { quando })}` : ""));

    // Lista em duas linhas por programa. Sem tabela: nao existe coluna para
    // cortar, e o nome longo quebra sozinho.
    const lista = el("div", { style: "display:flex;flex-direction:column;gap:0" });

    const desenhar = (filtro) => {
      lista.innerHTML = "";
      const alvo = (filtro || "").trim().toLowerCase();

      const visiveis = alvo
        ? linhas.filter((s) =>
            s.nome.toLowerCase().includes(alvo)
            || (s.fabricante || "").toLowerCase().includes(alvo)
            || (s.versao || "").toLowerCase().includes(alvo))
        : linhas;

      if (!visiveis.length) {
        lista.append(el("p", { class: "muted", style: "margin:12px 0;font-size:13px" },
          t("Nenhum programa corresponde ao filtro.")));
        return;
      }

      for (const s of visiveis) {
        const detalhe = [s.versao, s.fabricante].filter(Boolean).join("  ·  ");

        lista.append(el("div", {
          style: "padding:9px 2px;border-bottom:1px solid "
            + "var(--md-sys-color-outline-variant)",
        },
          // `min-width:0` + `overflow-wrap` garantem que o texto quebre em
          // vez de empurrar a caixa.
          el("div", {
            style: "font-size:13.5px;font-weight:500;min-width:0;"
              + "overflow-wrap:anywhere;word-break:break-word",
          }, s.nome),
          detalhe
            ? el("div", {
                class: "muted",
                style: "font-size:12px;margin-top:2px;min-width:0;"
                  + "overflow-wrap:anywhere;word-break:break-word",
              }, detalhe)
            : el("span", {})));
      }
    };

    campoBusca.addEventListener("input", () => desenhar(campoBusca.value));

    corpo.append(campoBusca, contagem, lista);
    desenhar("");
  }).catch((e) => {
    corpo.innerHTML = "";
    corpo.append(el("div", { class: "card" },
      el("p", { class: "text-error", style: "margin:0" }, e.message)));
  });
}

export async function abrirDetalhes(ativo) {
  const corpo = el("div", {}, skeleton(4));

  dialog({
    title: t("Detalhes — {patrimonio}", { patrimonio: ativo.patrimonio || ativo.numero_serie || t("ativo") }),
    body: corpo,
    wide: true,
    // `onClick` recebe a função de fechar, não o objeto do diálogo —
    // `f.close()` estourava e o botão não fazia nada.
    actions: [{ label: t("Fechar"), variant: "tonal", onClick: (fechar) => fechar() }],
  });

  // O detalhe completo vem de duas fontes: a ficha do ativo e o histórico.
  // O histórico pode falhar sem derrubar a tela — é acessório.
  let ficha = null;
  let historico = [];
  let usuarios = [];
  let softwares = null;
  try {
    const dados = await api.get(`/ativos/${ativo.id}`);
    ficha = dados.ti || dados.impressora || null;
    historico = await api.get(`/admin/agentes/historico/${ativo.id}`).catch(() => []);
    // Lista corrente de quem já logou nesta máquina. Quem não aparece há 30
    // dias já foi removido pelo servidor.
    usuarios = await api.get(`/admin/agentes/usuarios-do-ativo/${ativo.id}`)
      .catch(() => []);
    // Lista de programas da ultima coleta. `null` = falhou (mostra o aviso);
    // `[]` = coletou e nao achou nada.
    softwares = await api.get(`/ativos/${ativo.id}/software`).catch(() => null);
  } catch (e) {
    corpo.innerHTML = "";
    corpo.append(emptyState("ativos", t("Não foi possível carregar"), e.message));
    return;
  }

  corpo.innerHTML = "";

  if (!ficha) {
    corpo.append(emptyState("ativos", t("Sem detalhes coletados"),
      t("Este ativo ainda não recebeu inventário de um agente.")));
    return;
  }

  // --- 1. quando foi a última coleta ------------------------------------
  const coletado = ficha.inventario_em;
  const velho = coletado
    ? (Date.now() - new Date(coletado).getTime()) > 7 * 86400000
    : true;

  corpo.append(el("div", {
    class: "card",
    style: "margin-bottom:16px" + (velho ? ";border:1px solid var(--md-sys-color-error, #b3261e)" : ""),
  },
    el("div", { class: "row between wrap", style: "gap:10px;align-items:center" },
      el("div", {},
        el("b", {}, t("Última coleta")),
        el("div", { class: "muted", style: "font-size:12.5px;margin-top:2px" },
          coletado
            ? `${desde(coletado)} · ${dataHora(coletado)}`
            : t("Nenhum agente enviou inventário para este ativo."))),
      el("span", { class: `chip${velho ? " danger" : ""}` },
        coletado ? (velho ? t("desatualizado") : t("em dia")) : t("sem coleta"))),
    velho && coletado
      ? el("p", { class: "muted", style: "font-size:12.5px;margin:10px 0 0" },
          t("Se o equipamento está em uso, o agente pode estar parado ou a máquina sem rede. Peça para ligar o computador e verificar o serviço."))
      : null,
  ));

  // --- 2. hardware ------------------------------------------------------
  let detalhes = {};
  try {
    detalhes = JSON.parse(ficha.inventario_json || "{}");
  } catch {
    detalhes = {};
  }

  const hardware = el("div", {},
    linha(t("Hostname"), ficha.hostname),
    linha(t("Sistema operacional"), ficha.so),
    linha(t("Processador"), ficha.cpu),
    linha(t("Memória RAM"), ficha.ram_gb ? `${ficha.ram_gb} GB` : null),
    linha(t("Armazenamento"), ficha.armazenamento_gb ? `${ficha.armazenamento_gb} GB` : null),
    linha(t("Domínio"), ficha.dominio_ad),
    linha("MAC", ficha.mac_address),
    linha("IP", ficha.ip),
    linha("BIOS", detalhes.bios_versao),
    linha(t("Placa-mãe"), [detalhes.placa_mae_fabricante, detalhes.placa_mae]
      .filter(Boolean).join(" ") || null),
    linha("GPU", detalhes.gpu),
    linha(t("Uptime"), detalhes.uptime_horas != null
      ? plural(detalhes.uptime_horas, "{n} hora", "{n} horas") : null),
    linha(t("Usuário logado"), detalhes.usuario_logado),
  );

  // Discos, rede e monitores são listas — viram linhas próprias.
  if (Array.isArray(detalhes.discos) && detalhes.discos.length) {
    hardware.append(el("h3", { class: "secao-titulo", style: "margin:14px 0 6px" },
      t("Discos ({n})", { n: detalhes.discos.length })));
    for (const d of detalhes.discos) {
      hardware.append(linha(
        [d.modelo, d.tipo].filter(Boolean).join(" · ") || t("disco"),
        [d.gb ? `${d.gb} GB` : null, d.serial].filter(Boolean).join(" · ")));
    }
  }

  if (Array.isArray(detalhes.monitores) && detalhes.monitores.length) {
    hardware.append(el("h3", { class: "secao-titulo", style: "margin:14px 0 6px" },
      t("Monitores ({n})", { n: detalhes.monitores.length })));
    for (const m of detalhes.monitores) {
      hardware.append(linha(
        [m.fabricante, m.modelo].filter(Boolean).join(" ") || "monitor",
        m.serial));
    }
  }

  if (Array.isArray(detalhes.rede) && detalhes.rede.length) {
    hardware.append(el("h3", { class: "secao-titulo", style: "margin:14px 0 6px" },
      t("Rede ({n})", { n: detalhes.rede.length })));
    for (const r of detalhes.rede) {
      hardware.append(linha(
        r.adaptador || t("adaptador"),
        [r.mac, (r.ips || []).join(", ")].filter(Boolean).join(" · ")));
    }
  }

  corpo.append(secao(t("Hardware"), hardware) || el("div", {}));

  // --- 2b. quem já usou -------------------------------------------------
  //
  // Máquina compartilhada tem mais de uma pessoa. A lista guarda todo mundo
  // que já se logou, com a data do último acesso — nada expira.
  if (usuarios.length) {
    const lista = el("div", {});
    for (const u of usuarios) {
      lista.append(el("div", { class: "list-row" },
        el("div", { class: "list-main" },
          el("div", { class: "list-title" }, u.nome),
          el("div", { class: "list-sub" },
            t("último acesso em {ultimo_login}", { ultimo_login: dataHora(u.ultimo_login) }))),
        u.nome === (ficha.usuario_logado || "")
          ? el("span", { class: "chip" }, t("atual"))
          : el("span", {}, "")));
    }
    corpo.append(secao(t("Usuários desta máquina"), lista) || el("div", {}));
  }


  // --- 3. histórico -----------------------------------------------------
  if (!historico.length) {
    corpo.append(el("div", { class: "card" },
      el("p", { class: "muted", style: "margin:0" },
        t("Sem histórico ainda. A primeira coleta registra a linha de base; as próximas só geram linha quando o hardware mudar."))));
  } else {
    corpo.append(el("h3", { class: "secao-titulo", style: "margin:18px 0 8px" },
      t("Histórico de alterações")));

    for (const h of historico) {
      if (h.linha_de_base) {
        corpo.append(el("div", { class: "list-row" },
          el("div", { class: "list-main" },
            el("div", { class: "list-title" }, t("Primeira coleta")),
            el("div", { class: "list-sub" }, dataHora(h.quando))),
          el("span", { class: "chip" }, t("base"))));
        continue;
      }
      corpo.append(el("div", { class: "card", style: "margin-bottom:8px" },
        el("div", { class: "muted", style: "font-size:12.5px;margin-bottom:6px" },
          dataHora(h.quando)),
        ...(h.mudancas || []).map((m) => el("div", { class: "list-row" },
          el("div", { class: "list-main" },
            el("div", { class: "list-sub" }, tServidor(m.rotulo || m.campo)),
            el("div", { class: "list-title" },
              `${m.de ?? "—"}  →  ${m.para ?? "—"}`)),
          el("span", { class: "chip" }, t("alterado")))),
      ));
    }
  }
}
