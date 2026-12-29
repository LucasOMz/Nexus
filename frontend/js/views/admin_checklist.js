/**
 * Administração → Empréstimos → Checklist.
 *
 * Configura o que se confere na entrega e na devolução do equipamento. Os
 * itens podem valer para tudo ou só para uma categoria — um notebook e um
 * switch não se conferem igual.
 *
 * @module views/admin_checklist
 */
import { api } from "../api.js";
import { el, icon, toast, dialog, confirmSheet, emptyState, skeleton, mostrarErro } from "../ui.js";
import { ROTULO_INVENTARIO } from "../state.js";
import { loadLookups } from "../lookups.js";
import { plural, t } from "../idioma.js";

let cache = null;

export async function renderChecklist(root) {
  root.innerHTML = "";
  root.append(
    el("div", { class: "row between wrap", style: "gap:10px" },
      el("div", {},
        el("h2", { style: "margin:0" }, t("Checklist de empréstimo")),
        el("p", { class: "muted", style: "margin:4px 0 0" },
          t("O que se confere na entrega e na devolução. É a comparação entre os dois que revela avaria."))),
      el("button", { class: "btn tonal", onclick: () => semear(root),
        html: icon("download", 18) + " " + t("Criar itens padrão") }),
    ),
  );

  const lista = el("div", { style: "margin-top:18px" }, skeleton(3));
  root.append(lista);
  await carregar(lista, root);
}

async function carregar(lista, root) {
  if (!cache) cache = await loadLookups(["categorias"]);
  let itens;
  try {
    itens = await api.get("/checklist");
  } catch (e) {
    lista.innerHTML = "";
    lista.append(el("p", { class: "text-error" }, e.message));
    return;
  }

  lista.innerHTML = "";
  if (!itens?.length) {
    lista.append(emptyState(
      t("Nenhum item cadastrado"),
      t("Sem itens, a retirada não pode ser registrada — não há o que conferir. Use “Criar itens padrão” para começar e depois edite.")));
    return;
  }

  lista.append(el("div", { class: "cartoes" }, ...itens.map((i) => linha(i, root))));
  lista.append(el("button", { class: "btn filled", style: "margin-top:14px",
    onclick: () => abrirForm(null, root), html: icon("plus", 18) + " " + t("Novo item") }));
}

function linha(i, root) {
  const momentos = [i.na_entrega ? t("entrega") : null, i.na_devolucao ? t("devolução") : null]
    .filter(Boolean).join(` ${t("e")} `) || t("nenhum momento");

  return el("div", { class: "cartao-contagem" },
    el("div", { class: "row between wrap", style: "gap:10px" },
      el("b", { style: "font-size:15px" }, i.rotulo),
      el("div", { class: "row", style: "gap:6px" },
        i.ativo ? null : el("span", { class: "chip neutro" }, t("desativado")),
        i.abre_manutencao ? el("span", { class: "chip aviso" }, t("abre manutenção")) : null,
        i.categoria_id ? el("span", { class: "chip info" }, t("por categoria")) : null,
      ),
    ),
    el("div", { class: "muted", style: "font-size:12.5px;margin-top:4px" },
      t("Conferido na {momentos}", { momentos })),
    i.ajuda ? el("div", { class: "muted", style: "font-size:12.5px;margin-top:4px" }, i.ajuda) : null,
    el("div", { class: "row", style: "gap:8px;margin-top:10px" },
      el("button", { class: "btn tonal small", onclick: () => abrirForm(i, root),
        html: icon("edit", 16) + " " + t("Editar") }),
      el("button", { class: "btn text small", onclick: () => excluir(i, root) }, t("Remover")),
    ),
  );
}

async function abrirForm(item, root) {
  if (!cache) cache = await loadLookups(["categorias"]);
  const e = item || {};

  const rotulo = el("input", { value: e.rotulo || "", placeholder: t("Ex.: Tela sem trinca") });
  const ajuda = el("input", { value: e.ajuda || "", placeholder: t("Texto de apoio (opcional)") });
  const ordem = el("input", { type: "number", value: e.ordem ?? 0 });
  const categoria = el("select", {}, el("option", { value: "" }, t("Vale para todos")),
    ...cache.categorias.map((x) => el("option", { value: x.id }, x.nome)));
  categoria.value = e.categoria_id ?? "";
  const dominio = el("select", {},
    el("option", { value: "" }, t("Todos os inventários")),
    ...Object.entries(ROTULO_INVENTARIO).map(([v, r]) => el("option", { value: v }, r)));
  dominio.value = e.dominio || "";

  const cbEntrega = el("input", { type: "checkbox" });
  cbEntrega.checked = e.na_entrega !== false;
  const cbDevolucao = el("input", { type: "checkbox" });
  cbDevolucao.checked = e.na_devolucao !== false;
  const cbManutencao = el("input", { type: "checkbox" });
  cbManutencao.checked = e.abre_manutencao !== false;
  const cbAtivo = el("input", { type: "checkbox" });
  cbAtivo.checked = e.ativo !== false;

  dialog({
    title: item ? t("Editar item do checklist") : t("Novo item do checklist"),
    wide: true,
    body: el("div", {},
      el("div", { class: "field" }, el("label", {}, t("O que conferir")), rotulo),
      el("div", { class: "field" }, el("label", {}, t("Ajuda")), ajuda),
      el("div", { class: "grade" },
        el("div", { class: "field" }, el("label", {}, t("Ordem")), ordem),
        el("div", { class: "field" }, el("label", {}, t("Categoria")), categoria),
      ),
      el("div", { class: "field" }, el("label", {}, t("Inventário")), dominio),

      el("label", { class: "opcao" }, cbEntrega,
        el("span", { class: "opcao-texto" },
          el("span", { class: "opcao-titulo" }, t("Conferir na entrega")),
          el("span", { class: "opcao-dica" }, t("Registra como o equipamento saiu.")))),
      el("label", { class: "opcao" }, cbDevolucao,
        el("span", { class: "opcao-texto" },
          el("span", { class: "opcao-titulo" }, t("Conferir na devolução")),
          el("span", { class: "opcao-dica" },
            t("Sem os dois lados não há como afirmar que voltou pior.")))),
      el("label", { class: "opcao" }, cbManutencao,
        el("span", { class: "opcao-texto" },
          el("span", { class: "opcao-titulo" }, t("Avaria aqui abre manutenção")),
          el("span", { class: "opcao-dica" },
            t("Desmarque para itens que não são avaria do equipamento, como um cabo faltando.")))),
      el("label", { class: "opcao" }, cbAtivo,
        el("span", { class: "opcao-texto" },
          el("span", { class: "opcao-titulo" }, t("Ativo")),
          el("span", { class: "opcao-dica" }, t("Desmarque para esconder sem apagar.")))),
    ),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: item ? t("Salvar") : t("Criar"), variant: "filled", onClick: async (close) => {
        if (!rotulo.value.trim()) { mostrarErro(new Error(t("Dê um nome ao item."))); return; }
        const corpo = {
          rotulo: rotulo.value.trim(),
          ajuda: ajuda.value.trim() || null,
          ordem: Number(ordem.value) || 0,
          categoria_id: categoria.value ? Number(categoria.value) : null,
          dominio: dominio.value || null,
          na_entrega: cbEntrega.checked,
          na_devolucao: cbDevolucao.checked,
          abre_manutencao: cbManutencao.checked,
          ativo: cbAtivo.checked,
        };
        try {
          if (item) await api.put(`/checklist/${item.id}`, corpo);
          else await api.post("/checklist", corpo);
          close();
          toast(item ? t("Item atualizado") : t("Item criado"));
          renderChecklist(root);
        } catch (e) { mostrarErro(e); }
      } },
    ],
  });
}

async function excluir(item, root) {
  if (!(await confirmSheet(t("Remover item"),
      t("Remover \"{rotulo}\" do checklist? O que já foi conferido não é afetado.", { rotulo: item.rotulo })))) return;
  try {
    await api.del(`/checklist/${item.id}`);
    toast(t("Item removido"));
    renderChecklist(root);
  } catch (e) { mostrarErro(e); }
}

async function semear(root) {
  if (!(await confirmSheet(t("Criar itens padrão"),
      t("Criar os 7 itens padrão de conferência? Você pode editar depois.")))) return;
  try {
    const criados = await api.post("/checklist/semente", {});
    toast(criados?.length ? plural(criados.length, "{n} item criado", "{n} itens criados") : t("Já estavam todos lá"));
    renderChecklist(root);
  } catch (e) { mostrarErro(e); }
}
