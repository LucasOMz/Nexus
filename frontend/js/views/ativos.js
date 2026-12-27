/**
 * Ativos patrimoniais: tabela, filtros, CRUD (com foto do banco de fotos),
 * QR Code, impressão em dispositivo cadastrado, status, atribuição e detalhe.
 * @module views/ativos
 */
import { api } from "../api.js";
import { fotoProtegida } from "../fotos.js";
import { ROTULO_INVENTARIO, state } from "../state.js";
import { ctx } from "../context.js";
import { abrirTermoEntrega } from "../termos_entrega_ativo.js";
import { atribuir } from "../donos.js";
import { el, icon, toast, dialog, confirmSheet, emptyState, skeleton, fmtMoney, fmtDate, statusBadge, mostrarErro, STATUS_LABEL } from "../ui.js";
import { renderFichaAtivo } from "./ativo_ficha.js";
import { abrirColetaAgenteLote } from "./coleta_agente_lote.js";
import { loadLookups, optionsOf } from "../lookups.js";
import { renderLabelSVG, renderAvisos } from "../label.js";
import { escolherInventario } from "../filtro_inventario.js";
import { importarAtivos } from "./importar_ativos.js";
import { abrirCadastroInfra, botaoTrazerInfra, GRUPOS_INFRA, iconeDoTipo, lugarNoRack, nomeDoTipo, renderCadastroInfra, TIPO_INFRA } from "./infraestrutura.js";
import { abrirCadastro, botaoTrazer, fmtGb, fmtImei, renderCadastro, resumoDoAparelho, TIPO_APARELHO } from "./smartphones.js";
import { fmtNumero } from "./linhas.js";
import { precisaListaDelegada, renderAtivosDelegados } from "./ativos_delegados.js";
import { openForm as abrirManutencao } from "./manutencoes.js";
import { blocoAvisos, carregarAvisos } from "./avisos_email.js";
import { LOCALE, LOCALE_NUMEROS, plural, t, tServidor } from "../idioma.js";

// Itens por página. 25 é o padrão; 50 ajuda quando a lista é longa.
const TAMANHOS_PAGINA = [25, 50];
let pageSize = 25;
/**
 * Ativo a DESTACAR na lista, quando se chega aqui por um link de outra tela
 * (ex.: clicar num item dentro do filtro dos Relatórios).
 */
let destaqueId = null;

/**
 * Lê `?busca=` e `?destaque=` da URL e limpa a barra de endereço.
 *
 * A limpeza evita que o destaque se repita ao navegar entre páginas, e mantém
 * o botão "voltar" do navegador previsível.
 */
function aplicarDestaqueDaUrl() {
  const alvo = /[?&]destaque=(\d+)/.exec(location.hash);
  const busca = /[?&]busca=([^&]+)/.exec(location.hash);
  // Vindo do mapa: a sala (e a categoria) já filtradas.
  const local = /[?&]local=(\d+)/.exec(location.hash);
  const categoria = /[?&]categoria=(\d+)/.exec(location.hash);
  if (!alvo && !busca && !local && !categoria) return;
  if (local || categoria) {
    filtroLocalizacao = local ? local[1] : "";
    filtroCategoria = categoria ? categoria[1] : "";
    filtroSearch = "";
    filtroStatus = filtroGarantia = filtroForma = filtroDepartamento = filtroOperadora = filtroGrupo = "";
    page = 1;
  }
  if (busca) filtroSearch = decodeURIComponent(busca[1]);
  if (alvo) destaqueId = Number(alvo[1]);
  history.replaceState(null, "", "#/ativos");
}
let page = 1;
let filtroStatus = "";
// Filtro por natureza patrimonial. A lista provoca a pergunta "quais são
// locados?" — o chip mostra, mas sem o filtro não dá para isolar.
let filtroForma = "";
// A operadora da linha que está no aparelho; "-" é sem linha. Só em Smartphones.
let filtroOperadora = "";
let filtroGrupo = "";
// Infraestrutura: o código de cada rack, para dizer onde o equipamento está.
let racksDaLista = new Map();
const noRack = (a) => (a.infra?.rack_id ? [racksDaLista.get(a.infra.rack_id), lugarNoRack(a.infra.rack_u, a.infra.altura_u || 1)].filter(Boolean).join(" · ") : null);
let filtroSearch = "";
let filtroDepartamento = "";
let filtroCategoria = "";
let filtroLocalizacao = "";
// "vencendo": a aba Garantia vencendo, que filtra pela data e não pelo status.
let filtroGarantia = "";

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function extFields(dominio, ativo) {
  const ti = ativo?.ti || {};
  const imp = ativo?.impressora || {};
  if (dominio === "ti") {
    return `
      <div class="form-section">
        <h4>${t("Especificações do equipamento")}</h4>
        <div class="form-grid">
          <div class="field"><label>${t("Hostname")}</label><input name="hostname" value="${esc(ti.hostname)}"></div>
          <div class="field"><label>${t("MAC Address")}</label><input name="mac_address" value="${esc(ti.mac_address)}" placeholder="AA:BB:CC:DD:EE:FF"></div>
          <div class="field"><label>${t("IP")}</label><input name="ip" value="${esc(ti.ip)}"></div>
          <div class="field"><label>${t("Sistema Operacional")}</label><input name="so" value="${esc(ti.so)}"></div>
          <div class="field"><label>${t("CPU")}</label><input name="cpu" value="${esc(ti.cpu)}"></div>
          <div class="field"><label>${t("Domínio AD")}</label><input name="dominio_ad" value="${esc(ti.dominio_ad)}"></div>
          <div class="field"><label>${t("RAM (GB)")}</label><input type="number" name="ram_gb" value="${ti.ram_gb ?? ""}"></div>
          <div class="field"><label>${t("Armazenamento (GB)")}</label><input type="number" name="armazenamento_gb" value="${ti.armazenamento_gb ?? ""}"></div>
        </div>
      </div>`;
  }
  return `
    <div class="form-section">
      <h4>${t("Especificações da Impressora")}</h4>
      <div class="form-grid">
        <div class="field"><label>${t("IP")}</label><input name="ip" value="${esc(imp.ip)}"></div>
        <div class="field"><label>${t("Hostname")}</label><input name="hostname" value="${esc(imp.hostname)}"></div>
        <div class="field"><label>${t("Driver")}</label><input name="driver" value="${esc(imp.driver)}"></div>
        <div class="field"><label>${t("Tipo de impressão")}</label>
          <select name="tipo_impressao">${["laser","jato","termica","matricial","plotter"].map((v) => `<option value="${v}" ${imp.tipo_impressao === v ? "selected" : ""}>${TIPO_IMPRESSAO[v]}</option>`).join("")}</select></div>
        <div class="field"><label>${t("Conectividade")}</label>
          <select name="conectividade">${["usb","rede","wifi","paralela","serial"].map((v) => `<option value="${v}" ${imp.conectividade === v ? "selected" : ""}>${CONEXAO[v]}</option>`).join("")}</select></div>
        <div class="field"><label>${t("Colorida")}</label>
          <select name="colorida"><option value="false">${t("Não")}</option><option value="true" ${imp.colorida ? "selected" : ""}>${t("Sim")}</option></select></div>
        <div class="field"><label>${t("Contador de páginas")}</label><input type="number" name="contador_paginas" value="${imp.contador_paginas ?? 0}"></div>
      </div>
    </div>`;
}

function commonFields(ativo, lookups, fotos) {
  const a = ativo || {};
  const opcoesFoto = [`<option value="">${t("Sem foto")}</option>`]
    .concat((fotos || []).map((f) => `<option value="${f.id}" ${a.foto_id === f.id ? "selected" : ""}>${esc(f.nome)}</option>`))
    .join("");
  return `
    <div class="form-grid">
      <div class="field"><label>${t("Nº de Série *")}</label><input name="numero_serie" required value="${esc(a.numero_serie)}"></div>
      <div class="field"><label>${t("Patrimônio")}</label><input name="patrimonio" value="${esc(a.patrimonio)}"></div>
      <div class="field"><label>${t("Modelo")}</label><input name="modelo" value="${esc(a.modelo)}"></div>
      <div class="field"><label>${t("Marca")}</label><input name="marca" value="${esc(a.marca)}"></div>
      <div class="field"><label>${t("Categoria")}</label><select name="categoria_id">${optionsOf(lookups.categorias)}</select></div>
      <div class="field"><label>${t("Localização")}</label><select name="localizacao_id">${optionsOf(lookups.localizacoes)}</select></div>
      <div class="field"><label>${t("Departamento")}</label><select name="departamento_id">${optionsOf(lookups.departamentos)}</select></div>
      <div class="field"><label>${t("Status")}</label>
        <!--
          Sem "emprestado" na lista, de propósito.

          Empréstimo não é um status que se digita: é um registro com
          responsável, data prevista e checklist de retirada. Escolhê-lo aqui
          mudava só o campo status do ativo — sem criar empréstimo — e o
          equipamento ficava "emprestado" para ninguém, fora da agenda, sem
          termo e sem prazo.

          O caminho correto é a tela de Empréstimos (ou a troca rápida de
          status, que já redireciona para lá).
        -->
        <select name="status">${["estoque","reservado","em_uso","manutencao","descartado"].map((s) => `<option value="${s}" ${a.status === s ? "selected" : ""}>${STATUS_LABEL[s]}</option>`).join("")}</select></div>
      <div class="field"><label>${t("Aquisição")}</label>
        <select name="forma_aquisicao">
          <!-- Vazio é o padrão. "Não informado" e "comprado" são coisas
               diferentes: preencher por conta própria faz o financeiro
               contar como patrimônio próprio algo sem origem conhecida. -->
          <option value="" ${!a.forma_aquisicao ? "selected" : ""}>${t("— Não informado —")}</option>
          <option value="comprado" ${a.forma_aquisicao === "comprado" ? "selected" : ""}>${t("Comprado")}</option>
          <option value="locado" ${a.forma_aquisicao === "locado" ? "selected" : ""}>${t("Locado")}</option>
        </select>
        <span class="hint">${t("Locado não deprecia: o custo é a mensalidade do contrato.")}</span>
      </div>
      <div class="field"><label>${t("Data de aquisição")}</label>
        <input type="date" name="data_aquisicao" value="${esc(a.data_aquisicao)}">
        <span class="hint">${t("É a partir daqui que a depreciação conta.")}</span>
      </div>
      <div class="field"><label>${t("Garantia")}</label><input type="date" name="data_garantia" value="${esc(a.data_garantia)}"></div>
      <div class="field"><label>${t("Nota fiscal")}</label><input name="nota_fiscal" maxlength="60" placeholder="${t("Ex.: 55.120")}" value="${esc(a.nota_fiscal)}">
        <span class="hint">${t("O PDF ou XML da nota vai em Anexos, na ficha do ativo.")}</span>
      </div>
      <div class="field"><label>${t("Valor (R$)")}</label><input type="number" step="0.01" name="valor" value="${a.valor ?? ""}">
        <span class="hint">${t("Preço de compra. Em locado, deixe vazio.")}</span>
      </div>
      <div class="field"><label>${t("Opção de compra (R$)")}</label>
        <input type="number" step="0.01" name="valor_residual" value="${a.valor_residual ?? ""}">
        <span class="hint">${t("Preço do buyout ao fim da locação.")}</span>
      </div>
      <div class="field span-2"><label>${t("Foto do ativo (Banco de Fotos)")}</label>
        <select name="foto_id">${opcoesFoto}</select>
        <span class="hint">${t("As fotos são cadastradas em Administração → Banco de Fotos.")}</span>
      </div>
      <div class="field span-2"><label>${t("Observações")}</label><textarea name="observacoes">${esc(a.observacoes)}</textarea></div>
    </div>`;
}

const TIPOS_DE_CAMPO = [["texto", t("Texto")], ["numero", t("Número")], ["data", t("Data")], ["sim_nao", t("Sim ou não")], ["lista", t("Lista de opções")]];

/** Cria um campo da empresa sem sair do cadastro. O que já foi preenchido continua lá. */
function novoCampo(dominio, campos, aoCriar) {
  const nome = el("input", { id: "nc-nome", maxlength: 80, autocomplete: "off", placeholder: t("Ex.: Número do lacre") });
  const tipo = el("select", { id: "nc-tipo" }, ...TIPOS_DE_CAMPO.map(([v, r]) => el("option", { value: v }, r)));
  const opcoes = el("textarea", { id: "nc-opcoes", rows: "3", placeholder: t("Uma opção por linha") });
  const onde = el("select", { id: "nc-onde" }, el("option", { value: dominio }, t("Só em {inventario}", { inventario: ROTULO_INVENTARIO[dominio] })),
    el("option", { value: "" }, t("Todos os inventários")));
  const obrigatorio = el("input", { type: "checkbox" });
  const linha = (rotulo, entrada) => el("div", { class: "field" }, el("label", { for: entrada.id }, rotulo), entrada);
  const linhaOpcoes = linha(t("Opções da lista"), opcoes);
  linhaOpcoes.hidden = true;
  tipo.addEventListener("change", () => { linhaOpcoes.hidden = tipo.value !== "lista"; });
  const criar = el("button", { type: "button", class: "btn filled" }, t("Criar campo"));
  const cancelar = el("button", { type: "button", class: "btn text" }, t("Cancelar"));
  const modal = dialog({ title: t("Novo campo"), fixa: true, actions: [{ elemento: cancelar }, { elemento: criar }],
    body: el("div", { class: "nc-form" }, linha(t("Nome do campo"), nome), linha(t("Tipo"), tipo), linhaOpcoes, linha(t("Aparece em"), onde),
      el("label", { class: "nc-marca" }, obrigatorio, t("Obrigatório no cadastro")),
      el("p", { class: "muted" }, t("O campo passa a aparecer no cadastro, na ficha, nas colunas da lista e nos relatórios. Para mudar ou excluir, vá em Cadastros."))) });
  cancelar.onclick = modal.close;
  criar.onclick = async () => {
    const titulo = nome.value.trim();
    const itens = opcoes.value.split("\n").map((o) => o.trim()).filter(Boolean);
    if (!titulo) { toast(t("Informe o nome do campo")); nome.focus(); return; }
    if (campos.some((c) => c.nome.trim().toLowerCase() === titulo.toLowerCase())) { toast(t("Já existe um campo com esse nome")); nome.focus(); return; }
    if (tipo.value === "lista" && !itens.length) { toast(t("Escreva as opções da lista")); opcoes.focus(); return; }
    criar.disabled = true;
    try {
      const campo = await api.request("POST", "/campos-extras", { enfileirar: false, body: { nome: titulo, tipo: tipo.value,
        opcoes: tipo.value === "lista" ? itens : null, dominio: onde.value || null, obrigatorio: obrigatorio.checked } });
      modal.close();
      toast(t("Campo criado"));
      aoCriar(campo);
    } catch (e) { mostrarErro(e, t("criar o campo")); criar.disabled = false; }
  };
  nome.focus();
}

/**
 * Os campos extras que a empresa cadastrou (Cadastros → Campos extras).
 * Cada um vale para um inventário e, se marcado, para uma categoria só: o
 * campo aparece e some conforme a categoria escolhida no formulário.
 */
export function camposExtras(form, campos, valores, dominio = state.dominio) {
  const podeCriar = state.podeEditar("cadastros");
  if (!campos.length && !podeCriar) return null;
  const montar = (c) => {
    const valor = valores?.[String(c.id)];
    const nome = `extra__${c.id}`;
    let entrada;
    if (c.tipo === "lista") {
      entrada = el("select", { name: nome }, el("option", { value: "" }, "—"),
        ...(c.opcoes || []).map((o) => el("option", { value: o, selected: o === valor || null }, o)));
    } else if (c.tipo === "sim_nao") {
      entrada = el("select", { name: nome }, el("option", { value: "" }, "—"),
        el("option", { value: "true", selected: valor === true || null }, t("Sim")),
        el("option", { value: "false", selected: valor === false || null }, t("Não")));
    } else {
      entrada = el("input", { name: nome, type: c.tipo === "numero" ? "number" : c.tipo === "data" ? "date" : "text",
        step: c.tipo === "numero" ? "any" : null, maxlength: c.tipo === "texto" ? 500 : null, value: valor ?? "" });
    }
    return el("div", { class: "field", "data-categoria": c.categoria_id ?? "" },
      el("label", {}, c.nome + (c.obrigatorio ? " *" : "")), entrada);
  };
  const linhas = campos.map(montar);
  const novo = podeCriar ? el("div", { class: "span-2" }, el("button", { type: "button", class: "btn outline", html: icon("add", 18) + " " + t("Novo campo"),
    "aria-haspopup": "dialog", onclick: () => novoCampo(dominio, campos, (campo) => {
      campos.push(campo);
      const linha = montar(campo);
      linhas.push(linha);
      novo.before(linha);
      filtrar();
      linha.querySelector("input, select").focus();
    }) })) : null;
  const vazio = el("p", { class: "span-2 muted ativo-extras-vazio" }, t("Falta alguma informação? Crie o campo aqui."));
  const bloco = el("div", { class: "form-grid ativo-extras" }, el("div", { class: "span-2 ativo-extras-titulo" }, t("Campos da empresa")), vazio, ...linhas, novo);
  const categoria = form.querySelector('[name="categoria_id"]');
  const filtrar = () => {
    let visiveis = 0;
    for (const linha of linhas) {
      const alvo = linha.dataset.categoria;
      linha.hidden = Boolean(alvo) && alvo !== categoria.value;
      if (!linha.hidden) visiveis++;
    }
    vazio.hidden = visiveis > 0;
    bloco.hidden = !visiveis && !podeCriar;
  };
  categoria?.addEventListener("change", filtrar);
  filtrar();
  return bloco;
}

/** `{"<id>": valor}` dos campos extras visíveis; `null` se faltar um obrigatório. */
export function lerCamposExtras(form, campos) {
  const saida = {};
  for (const c of campos) {
    const entrada = form.querySelector(`[name="extra__${c.id}"]`);
    if (!entrada || entrada.closest(".field").hidden) continue;
    const v = entrada.value.trim();
    if (!v) {
      if (c.obrigatorio) { toast(t("Preencha o campo \"{nome}\"", { nome: c.nome })); entrada.focus(); return null; }
      continue;
    }
    saida[c.id] = c.tipo === "sim_nao" ? v === "true" : c.tipo === "numero" ? Number(v) : v;
  }
  return saida;
}

function collectForm(form) {
  const data = Object.fromEntries(new FormData(form).entries());
  for (const k of ["valor", "ram_gb", "armazenamento_gb", "contador_paginas", "categoria_id", "localizacao_id", "departamento_id", "foto_id"]) {
    data[k] = (data[k] === "" || data[k] === undefined) ? null : Number(data[k]);
  }
  data.colorida = data.colorida === "true";
  return data;
}

function buildPayload(data) {
  const payload = {
    // `numero_serie` é o IDENTIFICADOR e o único campo obrigatório do ativo.
    //
    // Vai **sem `|| null`**: o `null` que a versão anterior mandava quando o
    // campo estava vazio fazia a API recusar com "Input should be a valid
    // string" — erro que não diz ao usuário qual campo faltou.
    //
    // `patrimonio` faz o contrário: vazio vira `null`. Gravar `""` deixaria
    // dois ativos "iguais" pela string vazia em qualquer comparação futura.
    numero_serie: data.numero_serie,
    patrimonio: data.patrimonio || null,
    modelo: data.modelo || null, marca: data.marca || null,
    categoria_id: data.categoria_id,
    localizacao_id: data.localizacao_id, departamento_id: data.departamento_id,
    status: data.status, data_garantia: data.data_garantia || null,
    valor: data.valor, observacoes: data.observacoes || null, foto_id: data.foto_id,
    data_aquisicao: data.data_aquisicao || null,
    dominio: state.dominio, tipo_item: "ativo",
    // Locado não tem valor de compra nem data de aquisição — mandar os dois
    // inflaria o patrimônio com um bem que não é da empresa.
    // Sem default: não informado é um estado válido, e o formulário
    // manda null quando o usuário não escolhe.
    forma_aquisicao: data.forma_aquisicao || null,
    valor_residual: data.forma_aquisicao === "locado" ? (data.valor_residual || null) : null,
    nota_fiscal: data.nota_fiscal || null,
  };
  if (state.dominio === "ti") {
    payload.ti = { hostname: data.hostname || null, mac_address: data.mac_address || null, ip: data.ip || null, so: data.so || null, dominio_ad: data.dominio_ad || null, cpu: data.cpu || null, ram_gb: data.ram_gb, armazenamento_gb: data.armazenamento_gb };
  } else {
    payload.impressora = { ip: data.ip || null, hostname: data.hostname || null, driver: data.driver || null, tipo_impressao: data.tipo_impressao || "laser", colorida: data.colorida, contador_paginas: data.contador_paginas || 0, conectividade: data.conectividade || "rede" };
  }
  return payload;
}

export async function openForm(ativo, lookups, opcoes = {}) {
  if ((ativo?.dominio || state.dominio) === "smartphone") return abrirCadastro(ativo, opcoes);
  if ((ativo?.dominio || state.dominio) === "infra") return abrirCadastroInfra(ativo, opcoes);
  const isEdit = Boolean(ativo);
  const qrPayload = opcoes.qrPayload || null;
  let fotos = [];
  try { fotos = await api.get("/admin/fotos", { dominio: state.dominio }); } catch { fotos = []; }

  const form = el("form", { html: commonFields(ativo, lookups, fotos) + extFields(state.dominio, ativo) });
  const extras = await api.get("/campos-extras", { dominio: state.dominio, todos: true }).catch(() => []);
  // Vindo da leitura: o que já se sabe do equipamento entra preenchido.
  for (const [campo, valor] of Object.entries(opcoes.preencher || {})) {
    const entrada = form.querySelector(`[name="${campo}"]`);
    if (entrada && valor != null) entrada.value = valor;
  }
  if (isEdit) {
    form.querySelector('[name="categoria_id"]').value = ativo.categoria_id || "";
    form.querySelector('[name="localizacao_id"]').value = ativo.localizacao_id || "";
    form.querySelector('[name="departamento_id"]').value = ativo.departamento_id || "";
    form.querySelector('[name="foto_id"]').value = ativo.foto_id || "";
  }
  const blocoExtras = camposExtras(form, extras, ativo?.campos_extras, ativo?.dominio || state.dominio);
  if (blocoExtras) form.querySelector(".form-grid").after(blocoExtras);

  // Veio de uma etiqueta em branco lida: avisa de forma destacada.
  const aviso = qrPayload ? el("div", {
    class: "card",
    style: "margin:0 0 16px;background:var(--md-sys-color-secondary-container);color:var(--md-sys-color-on-secondary-container)",
  }, el("div", { style: "font-weight:700;margin-bottom:4px" }, t("Etiqueta em branco: {codigo}", { codigo: opcoes.codigo })),
     el("div", { style: "font-size:13px" }, t("Ao salvar, esta etiqueta fica vinculada ao equipamento. Depois disso a leitura abre o ativo normalmente."))) : null;

  dialog({
    title: isEdit ? t("Editar ativo") : (qrPayload ? t("Cadastrar equipamento") : state.itens.novo),
    body: el("div", {}, aviso, form),
    wide: true,
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Salvar"), variant: "filled", onClick: async (close) => {
        const dados = collectForm(form);

        // A validação é feita AQUI, e não pelo `required` do HTML.
        //
        // O diálogo não é um `<form>` que se envia — é um botão com `onClick`.
        // O navegador só aplica `required` num envio de formulário de verdade,
        // então o atributo no input era decorativo: com o campo vazio, o
        // pedido ia com `numero_serie: ""` e voltava um 422 dizendo "Input
        // should be a valid string" — mensagem que não aponta o campo.
        if (!dados.numero_serie || !String(dados.numero_serie).trim()) {
          toast(t("Informe o número de série — é ele que identifica o ativo"));
          return false;
        }

        const payload = buildPayload(dados);
        if (qrPayload) payload.qr_payload = qrPayload;
        if (extras.length) {
          const valores = lerCamposExtras(form, extras);
          if (valores === null) return false;
          payload.campos_extras = valores;
        }
        try {
          const salvo = isEdit ? await api.put(`/ativos/${ativo.id}`, payload) : await api.post("/ativos", payload);
          close();
          toast(isEdit ? t("Ativo atualizado") : (qrPayload ? t("Equipamento cadastrado") : t("Ativo criado")));
          opcoes.onSaved?.(salvo);
          if (!opcoes.semAtualizar) refreshView();
        } catch (e) { mostrarErro(e, isEdit ? t("salvar as alterações do ativo") : t("cadastrar o ativo")); }
      } },
    ],
  });
}

function refreshView() {
  const root = document.getElementById("view");
  if (root) renderAtivos(root);
}

/**
 * Abre o cadastro de ativo já vinculado a uma ETIQUETA EM BRANCO lida.
 *
 * Usado pela tela de Leitura: ao ler um QR sem dono, o operador cai direto no
 * formulário e a etiqueta é vinculada ao salvar.
 * @param {string} qrPayload - payload lido (TIZERADO:...)
 * @param {string} codigo - código curto, só para exibir
 * @param {(ativo: object) => void} [onSaved]
 */
/**
 * Cadastro de ativo com campos já preenchidos (ex.: o nº de série lido numa
 * conferência de sala que não estava no inventário).
 * @param {Record<string, string|number>} preencher - nome do campo → valor
 * @param {(ativo: object) => void} [onSaved]
 */
export async function abrirNovoAtivo(preencher, onSaved) {
  if (!(await escolherInventario())) return;
  const lookups = await loadLookups();
  openForm(null, lookups, { preencher, onSaved, semAtualizar: true });
}

export async function abrirNovoAtivoComQR(qrPayload, codigo, onSaved, dominio = null) {
  if (!(await escolherInventario(dominio))) return;
  const lookups = await loadLookups();
  openForm(null, lookups, { qrPayload, codigo, onSaved, semAtualizar: true });
}

/**
 * Mostra o QR Code do ativo — e a ETIQUETA PADRÃO montada, quando existe.
 *
 * A geometria vem do mesmo motor usado na impressão (`/print/preview`), então
 * o que aparece aqui é exatamente o que sai na impressora. Sem template padrão
 * cadastrado, mostra apenas o QR Code.
 */
export async function acaoQR(ativo) {
  try {
    const qr = await api.post(`/qrcode/generate/${ativo.id}`);

    let layout = null;
    try {
      const preview = await api.post("/print/preview", { ativo_id: ativo.id, formato: "zpl" });
      layout = preview.layout;
    } catch {
      layout = null; // sem template cadastrado (ou sem dispositivo) → só o QR
    }

    const corpo = layout
      ? el("div", {},
          el("p", { class: "muted", style: "margin:0 0 10px;font-size:13px" },
            t("Etiqueta padrão — {largura_mm} × {altura_mm} mm a {dpi} dpi:", { largura_mm: layout.largura_mm, altura_mm: layout.altura_mm, dpi: layout.dpi })),
          el("div", { class: "label-preview", html: renderLabelSVG(layout) }),
          renderAvisos(layout) ? el("div", { html: renderAvisos(layout) }) : null,
          el("details", { style: "margin-top:12px" },
            el("summary", { class: "muted", style: "font-size:12.5px" }, t("Ver só o QR Code")),
            el("div", { class: "qr-preview", style: "margin-top:10px" },
              el("img", { src: qr.qr_data_url, alt: t("QR") }),
              el("p", { class: "mono", style: "text-align:center;font-size:12px;word-break:break-all" }, qr.qr_payload),
            ),
          ),
        )
      : el("div", {},
          el("div", { class: "qr-preview" },
            el("img", { src: qr.qr_data_url, alt: t("QR") }),
            el("p", { class: "mono", style: "text-align:center;word-break:break-all" }, qr.qr_payload),
          ),
          el("p", { class: "muted", style: "font-size:12.5px;margin:12px 0 0" },
            t("Nenhuma etiqueta padrão cadastrada — mostrando apenas o QR Code. Crie um template em Administração → Etiquetas para ver a etiqueta montada aqui.")),
        );

    dialog({
      title: t("QR Code — {patrimonio}", { patrimonio: ativo.patrimonio || ativo.numero_serie }),
      body: corpo,
      wide: Boolean(layout),
      actions: [
        { label: t("Fechar"), variant: "text" },
        { label: t("Baixar PDF"), variant: "outlined", onClick: async (close) => {
          try { await baixarEtiquetasPdf([ativo]); close(); toast(t("PDF gerado")); }
          catch (e) { mostrarErro(e, t("gerar o PDF da etiqueta")); }
        } },
        { label: t("Imprimir"), variant: "filled", onClick: (close) => { close(); escolherDispositivo([ativo]); } },
      ],
    });
  } catch (e) { mostrarErro(e, t("gerar o QR Code")); }
}

/** Baixa o PDF das etiquetas dos ativos indicados (impressão manual). */
async function baixarEtiquetasPdf(ativos) {
  const ids = ativos.map((a) => a.id).join(",");
  const a = document.createElement("a");
  a.href = await api.blob(`/print/etiquetas.pdf?ids=${encodeURIComponent(ids)}`);
  a.download = ativos.length === 1 ? `etiqueta_${ativos[0].patrimonio || ativos[0].numero_serie}.pdf` : "etiquetas.pdf";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

/** Deixa o operador escolher o dispositivo cadastrado antes de imprimir. */
export async function escolherDispositivo(ativos) {
  let dispositivos = [];
  try { dispositivos = await api.get("/print/dispositivos", { dominio: state.dominio }); }
  catch (e) { mostrarErro(e); return; }

  // Sem dispositivo cadastrado ainda dá para gerar o PDF (imprimir em outra
  // impressora, inclusive de escritório).
  if (!dispositivos.length) {
    dialog({
      title: t("Nenhum dispositivo de impressão"),
      body: el("p", { class: "muted" },
        t("Cadastre o destino em Administração → Impressão (fila compartilhada \\\\servidor\\impressora, agente ou CUPS). Enquanto isso, você pode baixar o PDF da etiqueta para imprimir em qualquer impressora.")),
      actions: [
        { label: t("Fechar"), variant: "text" },
        { label: t("Baixar PDF"), variant: "filled", onClick: async (close) => {
          try { await baixarEtiquetasPdf(ativos); close(); toast(t("PDF gerado")); }
          catch (e) { mostrarErro(e, t("gerar o PDF das etiquetas")); }
        } },
      ],
    });
    return;
  }

  const padrao = dispositivos.find((d) => d.padrao);
  const sel = el("select", {}, ...dispositivos.map((d) => el("option", { value: d.id, ...(padrao && d.id === padrao.id ? { selected: "" } : {}) }, `${d.nome}${d.padrao ? " " + t("(padrão)") : ""}`)));
  const partes = el("input", { type: "number", min: 1, max: 10, value: 1 });
  // Só ZPL/TSPL aqui: PDF não é comando de impressora — para isso existe o
  // botão "Baixar PDF".
  const formato = el("select", {}, ...["zpl", "tspl"].map((f) => el("option", { value: f }, f.toUpperCase())));

  dialog({
    title: plural(ativos.length, "Imprimir {n} etiqueta", "Imprimir {n} etiquetas"),
    body: el("div", {},
      el("div", { class: "field" }, el("label", {}, t("Dispositivo de impressão")), sel),
      el("div", { class: "form-grid" },
        el("div", { class: "field" }, el("label", {}, t("Formato")), formato),
        el("div", { class: "field" }, el("label", {}, t("Cópias")), partes),
      ),
      el("p", { class: "muted", style: "font-size:12.5px;margin:4px 0 0" },
        t("Para imprimir em uma impressora comum, use “Baixar PDF” — o arquivo sai no tamanho exato da etiqueta.")),
    ),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Baixar PDF"), variant: "outlined", onClick: async (close) => {
        try { await baixarEtiquetasPdf(ativos); close(); toast(t("PDF gerado")); }
        catch (e) { mostrarErro(e, t("gerar o PDF das etiquetas")); }
      } },
      { label: t("Imprimir"), variant: "filled", onClick: async (close) => {
        close();
        try {
          const res = await api.post("/print/batch", {
            ativo_ids: ativos.map((a) => a.id),
            formato: formato.value,
            copies: Number(partes.value) || 1,
            dispositivo_id: Number(sel.value),
          });
          const erros = res.jobs.filter((j) => j.status === "error");
          if (erros.length) toast(plural(erros.length, "{n} etiqueta falhou: {motivo}", "{n} etiquetas falharam: {motivo}", { motivo: tServidor(erros[0].detail) || "" }), t("Tentar novamente"), () => escolherDispositivo(ativos));
          else toast(plural(res.jobs.length, "{n} etiqueta enviada", "{n} etiquetas enviadas"));
        } catch (e) { mostrarErro(e, t("imprimir as etiquetas")); }
      } },
    ],
  });
}

export async function alterarStatus(ativo) {
  const sel = el("select", {}, ...["estoque", "reservado", "em_uso", "manutencao", "descartado", "emprestado"].map((s) => el("option", { value: s, ...(ativo.status === s ? { selected: "" } : {}) }, s)));
  dialog({
    title: t("Alterar status"),
    body: el("div", { class: "field" }, el("label", {}, t("Novo status")), sel),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Salvar"), variant: "filled", onClick: async (close) => {
        // Emprestar tem fluxo próprio: precisa de chamado e data de devolução.
        if (sel.value === "emprestado") { close(); abrirEmprestimo(ativo); return; }
        try { await api.patch(`/ativos/${ativo.id}/status`, { status: sel.value }); close(); toast(t("Status atualizado")); refreshView(); }
        catch (e) { mostrarErro(e); }
      } },
    ],
  });
}

/**
 * Registra a saída por empréstimo.
 *
 * O número do chamado é obrigatório — é o registro de quem autorizou a saída —
 * e a devolução prevista alimenta o Calendário.
 */
async function abrirEmprestimo(ativo) {
  const hoje = new Date();
  const daqui = new Date(hoje.getTime() + 7 * 86400000);
  const comoData = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

  let usuarios = [];
  try { usuarios = (await api.get("/usuarios")).filter((u) => u.ativo !== false); } catch { usuarios = []; }

  const chamado = el("input", { placeholder: t("Ex.: CH-2026-0042"), autocomplete: "off" });
  const devolucao = el("input", { type: "date", value: comoData(daqui), min: comoData(hoje) });
  const paraSel = el("select", {},
    el("option", { value: "" }, t("Não informado")),
    ...usuarios.map((u) => el("option", { value: u.id }, u.email ? `${u.nome} — ${u.email}` : u.nome)),
  );
  const obs = el("textarea", { placeholder: t("Observações (opcional)"), rows: "2" });

  const botao = el("button", {
    class: "btn filled",
    disabled: true,
    onclick: async () => {
      const texto = chamado.value.trim();
      if (!texto) { toast(t("Informe o número do chamado")); return; }
      if (!devolucao.value) { toast(t("Informe a data de devolução prevista")); return; }
      try {
        await api.post(`/ativos/${ativo.id}/emprestimo`, {
          numero_chamado: texto,
          devolucao_prevista: devolucao.value,
          usuario_id: paraSel.value ? Number(paraSel.value) : null,
          observacoes: obs.value || null,
        });
        fechar();
        toast(t("Emprestado — chamado {texto}", { texto }), t("Ver calendário"), () => { location.hash = "#/calendario"; });
        refreshView();
      } catch (e) { mostrarErro(e, t("registrar o empréstimo")); }
    },
  }, t("Registrar empréstimo"));

  chamado.addEventListener("input", () => {
    botao.disabled = chamado.value.trim().length === 0 || !devolucao.value;
  });
  devolucao.addEventListener("change", () => {
    botao.disabled = chamado.value.trim().length === 0 || !devolucao.value;
  });

  const { close: fechar } = dialog({
    title: t("Emprestar {patrimonio}", { patrimonio: ativo.patrimonio }),
    body: el("div", {},
      el("div", { class: "field" }, el("label", {}, t("Número do chamado *")), chamado),
      el("div", { class: "field" }, el("label", {}, t("Devolução prevista *")), devolucao),
      el("div", { class: "field" }, el("label", {}, t("Emprestado para")), paraSel),
      el("div", { class: "field" }, el("label", {}, t("Observações")), obs),
      el("p", { class: "muted", style: "font-size:12.5px;margin:6px 0 0" },
        t("O empréstimo aparece no Calendário, com a data prevista de devolução.")),
    ),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { elemento: botao },
    ],
  });

  setTimeout(() => chamado.focus(), 50);
}

/** Abre a página da ficha do ativo (`#/ativos?id=`). */
function openDetail(ativo) {
  location.hash = `#/ativos?id=${ativo.id}`;
}

/**
 * Exclui o ativo (exclusão lógica: sai das listas e dos relatórios).
 *
 * Exige permissão de exclusão — que o administrador libera por usuário em
 * Administração → Usuários & Permissões. A ação fica registrada na auditoria.
 */
export async function excluirAtivo(ativo) {
  const confirmado = await confirmSheet(
    t("Excluir ativo"),
    t("Excluir o patrimônio {patrimonio}? Ele sai das listas e relatórios. O histórico permanece na auditoria.",
      { patrimonio: `${ativo.patrimonio}${ativo.modelo ? ` (${ativo.modelo})` : ""}` }),
  );
  if (!confirmado) return;
  try {
    await api.del(`/ativos/${ativo.id}`);
    toast(t("Ativo {patrimonio} excluído", { patrimonio: ativo.patrimonio }));
    // Excluído da própria ficha: volta para a lista.
    if (/[?&]id=/.test(location.hash)) { location.hash = "#/ativos"; return; }
    refreshView();
  } catch (e) {
    mostrarErro(e, t("excluir o ativo"));
  }
}

// ---------------------------------------------------------------------------
// Seleção em lote
// ---------------------------------------------------------------------------
// Quem pode editar marca vários ativos para transferir, mudar o status ou
// imprimir as etiquetas de uma vez; o administrador também pode excluir. A
// seleção sobrevive à troca de página, para pegar itens de páginas diferentes.
let selecionados = new Set();
/** Os ativos marcados, para agir sobre eles sem buscar de novo. */
let ativosSelecionados = new Map();
/** Quando true, a exclusão atinge TODOS os itens do filtro atual, não só os marcados. */
let selecionarTudoDoFiltro = false;

function limparSelecao() {
  selecionados = new Set();
  ativosSelecionados = new Map();
  selecionarTudoDoFiltro = false;
}

function marcar(ativo, marcado) {
  if (marcado) { selecionados.add(ativo.id); ativosSelecionados.set(ativo.id, ativo); }
  else { selecionados.delete(ativo.id); ativosSelecionados.delete(ativo.id); }
}

/** Primeira confirmação: sim ou não. */
function confirmarExclusao(quantidade) {
  return confirmSheet(
    t("Excluir ativos"),
    plural(quantidade, "Excluir {n} ativo? Ele sai das listas e dos relatórios; o histórico permanece na auditoria.",
      "Excluir {n} ativos? Eles saem das listas e dos relatórios; o histórico permanece na auditoria."),
  );
}

/**
 * Segunda confirmação: exige digitar SIM (em maiúsculas).
 *
 * Segunda trava de propósito: exclusão em lote é irreversível pela tela, então
 * um clique errado não pode bastar.
 */
function confirmarDigitando(quantidade) {
  return new Promise((resolve) => {
    const campo = el("input", { placeholder: "SIM", autocomplete: "off" });
    dialog({
      title: t("Confirmação final"),
      body: el("div", {},
        el("p", { style: "margin-top:0;font-weight:600" },
          t("Você realmente deseja deletar {quantidade} itens?", { quantidade })),
        el("p", { class: "muted", style: "font-size:13px" },
          t("Esta exclusão não pode ser desfeita pela tela. Digite SIM em letras maiúsculas para confirmar.")),
        el("div", { class: "field" }, campo),
        quantidade > 20
          ? el("p", { class: "muted", style: "font-size:12.5px" },
              t("Como são mais de 20 itens, um backup do banco será gerado automaticamente antes da exclusão."))
          : null,
      ),
      actions: [
        { label: t("Cancelar"), variant: "text", onClick: (close) => { close(); resolve(false); } },
        { label: t("Deletar"), variant: "danger", onClick: (close) => {
          if (campo.value.trim() !== "SIM") {
            toast(t("Digite SIM em maiúsculas para confirmar"));
            campo.focus();
            return; // mantém a janela aberta
          }
          close();
          resolve(true);
        } },
      ],
    });
    setTimeout(() => campo.focus(), 50);
  });
}

/** Executa a exclusão em lote, com as duas confirmações. */
async function excluirSelecionados(quantidade, refresh) {
  const corpo = selecionarTudoDoFiltro
    ? { todos_do_filtro: true, dominio: state.dominio, ...filtrosAtivos() }
    : { ids: [...selecionados] };

  if (!await confirmarExclusao(quantidade)) return;
  if (!await confirmarDigitando(quantidade)) return;

  try {
    const res = await api.post("/ativos/excluir-lote", corpo);
    limparSelecao();
    page = 1;
    toast(
      plural(res.excluidos, "{n} ativo excluído", "{n} ativos excluídos")
      + (res.backup_gerado ? " — " + t("backup de segurança gerado") : ""),
    );
    refresh();
  } catch (e) {
    mostrarErro(e, t("excluir os ativos selecionados"));
  }
}

function filtrosAtivos() {
  return {
    status: filtroStatus || null,
    garantia: filtroGarantia || null,
    forma_aquisicao: filtroForma || null,
    operadora: filtroOperadora || null,
    grupo: filtroGrupo || null,
    search: filtroSearch || null,
    departamento_id: filtroDepartamento === "" ? null : Number(filtroDepartamento),
    categoria_id: Number(filtroCategoria) || null,
    localizacao_id: Number(filtroLocalizacao) || null,
  };
}

/** Só os filtros em uso, prontos para a query. */
const filtrosEmUso = () => Object.fromEntries(Object.entries(filtrosAtivos()).filter(([, valor]) => valor !== null));

/** Os filtros sem a aba escolhida (status ou garantia): é o que as abas contam. */
function filtrosSemAba() {
  const { status: _status, garantia: _garantia, ...resto } = filtrosEmUso();
  return resto;
}

/** Status que podem ser escolhidos à mão. Emprestado tem fluxo próprio. */
const STATUS_ESCOLHIVEIS = [
  ["em_uso", t("Em uso")], ["estoque", t("Em estoque")], ["manutencao", t("Em manutenção")],
  ["reservado", t("Reservado")], ["descartado", t("Descartado")],
];

/** Muda o status de todos os marcados de uma vez. */
function alterarStatusEmLote(ativos, aoConcluir) {
  const sel = el("select", {}, ...STATUS_ESCOLHIVEIS.map(([valor, rotulo]) => el("option", { value: valor }, rotulo)));
  dialog({
    title: plural(ativos.length, "Alterar status de {n} ativo", "Alterar status de {n} ativos"),
    body: el("div", {},
      el("div", { class: "field" }, el("label", {}, t("Novo status")), sel),
      el("p", { class: "muted", style: "font-size:12.5px;margin:4px 0 0" },
        t("Empréstimo não aparece aqui: cada um pede chamado, responsável e data de devolução. Quem estava emprestado e mudar de status tem o empréstimo encerrado.")),
    ),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Alterar status"), variant: "filled", onClick: async (close) => {
        try {
          const res = await api.post("/ativos/lote/status", { ids: ativos.map(a => a.id), status: sel.value });
          close();
          toast(res.sem_mudanca
            ? plural(res.alterados, "{n} alterado", "{n} alterados") + " — " + plural(res.sem_mudanca, "{n} já estava nesse status", "{n} já estavam nesse status")
            : plural(res.alterados, "Status de {n} ativo alterado", "Status de {n} ativos alterado"));
          aoConcluir();
        } catch (e) { mostrarErro(e, t("alterar o status")); }
      } },
    ],
  });
}

/**
 * Transfere um ou vários ativos.
 *
 * Dentro da planta é imediato: muda departamento e/ou local. Para outra planta
 * segue o fluxo de transferência com aprovação da planta de destino e do
 * administrador — o mesmo da tela de Movimentações.
 */
export async function abrirTransferencia(ativos, lookups, plantas, aoConcluir) {
  const opcoes = (itens, vazio) => [el("option", { value: "" }, vazio),
    ...(itens || []).map(item => el("option", { value: item.id }, item.nome))];
  const departamento = el("select", {}, ...opcoes(lookups.departamentos, t("Manter o atual")));
  const local = el("select", {}, ...opcoes(lookups.localizacoes, t("Manter o atual")));

  const origens = new Set(ativos.map(a => a.planta_id));
  const destinos = (plantas || []).filter(p => !(origens.size === 1 && origens.has(p.id)));
  const podeOutraPlanta = state.podeEditar("movimentacoes") && destinos.length > 0;
  const destino = el("select", {}, ...destinos.map(p => el("option", { value: p.id }, `${p.sigla} — ${p.nome}`)));
  const motivo = el("select", {},
    el("option", { value: "transferencia" }, t("Transferência definitiva do ativo")),
    el("option", { value: "emprestimo" }, t("Empréstimo entre plantas")),
    el("option", { value: "outro" }, t("Outro motivo")));
  const detalhe = el("input", { placeholder: t("Descreva o motivo") });
  const campoDetalhe = el("div", { class: "field", hidden: true }, el("label", {}, t("Motivo")), detalhe);
  motivo.addEventListener("change", () => { campoDetalhe.hidden = motivo.value !== "outro"; });
  const semAprovacao = state.isAdmin ? el("input", { type: "checkbox" }) : null;

  let avisos = null;
  if (podeOutraPlanta && state.podeModulo("movimentacoes")) {
    try { avisos = blocoAvisos("transferencia", await carregarAvisos("transferencia")); } catch (e) { mostrarErro(e, t("abrir a transferência")); return; }
  }

  let modo = "planta";
  const blocoPlanta = el("div", {},
    el("div", { class: "form-grid" },
      el("div", { class: "field" }, el("label", {}, t("Departamento")), departamento),
      el("div", { class: "field" }, el("label", {}, t("Localização")), local)));
  const blocoOutra = el("div", { hidden: true },
    el("div", { class: "field" }, el("label", {}, t("Planta de destino")), destino),
    el("div", { class: "field" }, el("label", {}, t("Motivo")), motivo),
    campoDetalhe,
    semAprovacao ? el("label", { class: "row", style: "gap:8px;font-size:13.5px" }, semAprovacao, t("Transferir agora, sem aprovação")) : null,
    el("p", { class: "muted", style: "font-size:12.5px;margin:6px 0 0" },
      t("Depois da aprovação de quem recebe e do administrador, a origem envia; cada equipamento muda de planta quando o destino confere a chegada.")),
    avisos?.elemento);
  const escolherModo = (novo) => {
    modo = novo;
    blocoPlanta.hidden = modo !== "planta";
    blocoOutra.hidden = modo !== "outra";
    abas.forEach(([valor, botao]) => botao.classList.toggle("selected", valor === modo));
  };
  const abas = [["planta", t("Dentro da planta")], ["outra", t("Para outra planta")]].map(([valor, rotulo]) =>
    [valor, el("button", { type: "button", class: "chip", onclick: () => escolherModo(valor) }, rotulo)]);

  dialog({
    title: ativos.length === 1 ? t("Transferir {patrimonio}", { patrimonio: ativos[0].patrimonio || ativos[0].numero_serie }) : t("Transferir {n} ativos", { n: ativos.length }),
    body: el("div", {},
      podeOutraPlanta ? el("div", { class: "row", style: "gap:6px;margin-bottom:12px" }, ...abas.map(([, b]) => b)) : null,
      blocoPlanta, blocoOutra),
    actions: [
      { label: t("Cancelar"), variant: "text" },
      { label: t("Transferir"), variant: "filled", onClick: async (close) => {
        if (modo === "planta") {
          if (!departamento.value && !local.value) { toast(t("Escolha o departamento ou a localização de destino")); return; }
          try {
            const res = await api.post("/ativos/lote/transferir", {
              ids: ativos.map(a => a.id),
              departamento_id: Number(departamento.value) || null,
              localizacao_id: Number(local.value) || null,
            });
            close();
            toast(plural(res.transferidos, "{n} ativo transferido", "{n} ativos transferidos"));
            aoConcluir();
          } catch (e) { mostrarErro(e, t("transferir os ativos")); }
          return;
        }
        if (motivo.value === "outro" && detalhe.value.trim().length < 3) { toast(t("Descreva o motivo da transferência")); return; }
        const avisar = avisos ? await avisos.ler() : undefined;
        if (avisar === null) return;
        close();
        let ok = 0;
        const falhas = [];
        // Pedidos feitos juntos viajam juntos: o lote agrupa no quadro de transferências.
        const lote = ativos.length > 1 ? `L-${Date.now().toString(36)}` : "";
        for (const ativo of ativos) {
          const dados = new FormData();
          dados.append("ativo_id", ativo.id);
          dados.append("planta_destino_id", destino.value);
          dados.append("motivo", motivo.value);
          if (detalhe.value.trim()) dados.append("motivo_detalhe", detalhe.value.trim());
          if (semAprovacao) dados.append("exigir_aprovacao", String(!semAprovacao.checked));
          if (lote) dados.append("lote", lote);
          if (avisar) dados.append("avisos", JSON.stringify(avisar));
          try { await api.postForm("/transferencias", dados); ok++; }
          catch (e) { falhas.push(`${ativo.patrimonio || ativo.numero_serie}: ${tServidor(e.message)}`); }
        }
        const feito = semAprovacao?.checked
        ? plural(ok, "{n} ativo transferido", "{n} ativos transferidos")
        : plural(ok, "Transferência de {n} ativo solicitada", "Transferência de {n} ativos solicitada");
        if (falhas.length) {
          dialog({
            title: `${feito} · ${plural(falhas.length, "{n} falhou", "{n} falharam")}`,
            body: el("ul", { style: "margin:0;padding-left:18px" }, ...falhas.map(f => el("li", {}, f))),
            actions: [{ label: t("Fechar"), variant: "filled" }],
          });
        } else {
          toast(feito);
        }
        aoConcluir();
      } },
    ],
  });
  escolherModo("planta");
}

// ---------------------------------------------------------------------------
// Menu suspenso (filtros, colunas, ações da linha)
// ---------------------------------------------------------------------------
let fecharMenuAberto = null;

/** Abre `conteudo` logo abaixo de `ancora`. Fecha ao clicar fora ou com Esc. */
function abrirMenu(ancora, conteudo, { largura = 240 } = {}) {
  fecharMenuAberto?.();
  const menu = el("div", { class: "ativos-menu", role: "menu", style: `min-width:${largura}px` }, conteudo);
  document.body.append(menu);
  const caixa = ancora.getBoundingClientRect();
  const larguraMenu = menu.offsetWidth;
  const esquerda = Math.min(caixa.left, document.documentElement.clientWidth - larguraMenu - 8);
  const abaixo = caixa.bottom + 6;
  const topo = abaixo + menu.offsetHeight > window.innerHeight - 8
    ? Math.max(8, caixa.top - menu.offsetHeight - 6) : abaixo;
  menu.style.left = `${Math.max(8, esquerda)}px`;
  menu.style.top = `${topo}px`;
  ancora.setAttribute("aria-expanded", "true");

  const fora = (ev) => { if (!menu.contains(ev.target) && !ancora.contains(ev.target)) fechar(); };
  const tecla = (ev) => { if (ev.key === "Escape") { fechar(); ancora.focus(); } };
  // Rolar a página solta o menu da âncora; rolar dentro dele (lista longa) não.
  const rolagem = (ev) => { if (!menu.contains(ev.target)) fechar(); };
  function fechar() {
    menu.remove();
    ancora.setAttribute("aria-expanded", "false");
    document.removeEventListener("mousedown", fora, true);
    document.removeEventListener("keydown", tecla, true);
    window.removeEventListener("resize", fechar);
    window.removeEventListener("scroll", rolagem, true);
    if (fecharMenuAberto === fechar) fecharMenuAberto = null;
  }
  setTimeout(() => {
    document.addEventListener("mousedown", fora, true);
    document.addEventListener("keydown", tecla, true);
    window.addEventListener("resize", fechar);
    window.addEventListener("scroll", rolagem, true);
  });
  fecharMenuAberto = fechar;
  menu.querySelector("input, button")?.focus();
  return fechar;
}

/** Lista de ações para o menu ⋮ da linha. */
export function menuDeAcoes(ancora, acoes) {
  let fechar = null;
  const itens = acoes.filter(Boolean).map(([rotulo, nomeIcone, acao, perigo]) => el("button", {
    type: "button", role: "menuitem", class: "ativos-menu-item" + (perigo ? " perigo" : ""),
    onclick: () => { fechar(); acao(); }, html: icon(nomeIcone, 17) + `<span>${esc(rotulo)}</span>`,
  }));
  fechar = abrirMenu(ancora, el("div", { class: "ativos-menu-lista" }, ...itens), { largura: 210 });
}

/** Opções de um filtro, com busca quando a lista é longa. */
function menuDeOpcoes(ancora, opcoes, atual, escolher) {
  let fechar = null;
  const lista = el("div", { class: "ativos-menu-lista" });
  const desenhar = (termo = "") => {
    const alvo = termo.trim().toLowerCase();
    const visiveis = opcoes.filter(([, rotulo]) => !alvo || rotulo.toLowerCase().includes(alvo));
    lista.replaceChildren(...(visiveis.length ? visiveis.map(([valor, rotulo]) => el("button", {
      type: "button", role: "menuitemradio", "aria-checked": String(String(valor) === String(atual)),
      class: "ativos-menu-item" + (String(valor) === String(atual) ? " marcado" : ""),
      onclick: () => { fechar(); escolher(String(valor)); },
      html: `<span>${esc(rotulo)}</span>` + (String(valor) === String(atual) ? icon("check", 16) : ""),
    })) : [el("p", { class: "muted ativos-menu-vazio" }, t("Nada encontrado"))]));
  };
  desenhar();
  const busca = opcoes.length > 8
    ? el("input", { type: "search", class: "ativos-menu-busca", placeholder: t("Buscar…"), oninput: (e) => desenhar(e.target.value) })
    : null;
  fechar = abrirMenu(ancora, el("div", {}, busca, lista));
}

// ---------------------------------------------------------------------------
// Células da lista
// ---------------------------------------------------------------------------

/** Data só de dia ("2027-01-12"), sem passar por fuso — `new Date()` a leria como UTC. */
export function diaMesAno(iso) {
  const [ano, mes, dia] = String(iso).slice(0, 10).split("-");
  return dia && mes && ano ? `${dia}/${mes}/${ano}` : "—";
}

/** Dias de hoje até a data (negativo: já passou). */
function diasAte(iso) {
  const [ano, mes, dia] = String(iso).slice(0, 10).split("-").map(Number);
  if (!ano || !mes || !dia) return null;
  const hoje = new Date();
  const alvo = Date.UTC(ano, mes - 1, dia);
  const base = Date.UTC(hoje.getFullYear(), hoje.getMonth(), hoje.getDate());
  return Math.round((alvo - base) / 86400000);
}

const emDias = (n) => plural(n, "{n} dia", "{n} dias");

/**
 * Situação da garantia: a data e a cor dizem se é preciso agir.
 *
 * Vencida fica em vermelho; a vencer em até 90 dias, em âmbar — é o prazo para
 * renovar ou planejar a troca (o mesmo da aba "Garantia vencendo").
 */
function garantia(ativo) {
  if (!ativo.data_garantia) return { texto: "—", classe: "muted", dica: t("Sem garantia cadastrada"), resumo: "—" };
  const dias = diasAte(ativo.data_garantia);
  const texto = diaMesAno(ativo.data_garantia);
  if (dias === null) return { texto, classe: "", dica: "", resumo: texto };
  if (dias < 0) return { texto, classe: "ativos-erro", dica: t("Venceu há {prazo}", { prazo: emDias(-dias) }), resumo: t("venceu em {texto}", { texto }) };
  if (dias === 0) return { texto, classe: "ativos-aviso", dica: t("Vence hoje"), resumo: t("até {texto} · vence hoje", { texto }) };
  if (dias <= 90) return { texto, classe: "ativos-aviso", dica: t("Vence em {dias}", { dias: emDias(dias) }), resumo: t("até {texto} · {dias}", { texto, dias: emDias(dias) }) };
  return { texto, classe: "", dica: t("Vence em {dias}", { dias: emDias(dias) }), resumo: t("até {texto}", { texto }) };
}

/**
 * O que a coluna de prazo mostra. Empréstimo atrasado vem antes da garantia:
 * o equipamento que precisava ter voltado é o que pede ação agora.
 */
function prazo(ativo) {
  if (ativo.status === "emprestado" && ativo.emprestimo_atrasado && ativo.devolucao_prevista) {
    const dias = -diasAte(ativo.devolucao_prevista);
    return { texto: t("Atrasado {dias}", { dias: emDias(Math.max(dias, 1)) }), classe: "ativos-erro",
      dica: t("Devolução prevista para {devolucao_prevista}", { devolucao_prevista: diaMesAno(ativo.devolucao_prevista) }) };
  }
  return garantia(ativo);
}

/**
 * O responsável pelo equipamento, o mesmo da ficha. Sem ninguém no registro,
 * vale quem o agente viu usando a máquina. Quem decide é o servidor.
 *
 * Vazio é o normal em equipamento parado — não é dado faltando.
 */
const comQuemEsta = (ativo) => ativo.com_quem || "";

function iniciais(nome) {
  const partes = String(nome).replace(/[\\/].*$/, "").trim().split(/[\s._-]+/).filter(Boolean);
  return ((partes[0]?.[0] || "") + (partes.length > 1 ? partes[partes.length - 1][0] : "")).toUpperCase() || "?";
}

function celulaPessoa(ativo, departamento) {
  const nome = comQuemEsta(ativo);
  // Sem pessoa, o ícone diz onde o equipamento está parado.
  const avatar = nome
    ? el("span", { class: "ativos-avatar", "aria-hidden": "true" }, iniciais(nome))
    : el("span", { class: "ativos-avatar vazio", "aria-hidden": "true",
      html: icon(ativo.status === "manutencao" ? "manutencoes" : "loja", 14) });
  return el("div", { class: "ativos-pessoa" }, avatar,
    el("div", { class: "ativos-duas-linhas" },
      el("span", { class: nome ? "ativos-pessoa-nome" : "muted" }, nome || "—"),
      departamento ? el("small", { class: "muted" }, departamento) : null));
}

export const nomeEquipamento = (ativo) => ativo.infra?.nome || [ativo.marca, ativo.modelo].filter(Boolean).join(" ") || ativo.numero_serie || t("Ativo");

/** "há 12 min", "há 3 h", "ontem", "há 5 dias" ou a data. */
function tempoAtras(iso) {
  const segundos = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (segundos < 60) return t("agora");
  if (segundos < 3600) return t("há {n} min", { n: Math.floor(segundos / 60) });
  if (segundos < 86400) return t("há {n} h", { n: Math.floor(segundos / 3600) });
  const dias = Math.floor(segundos / 86400);
  if (dias === 1) return t("ontem");
  if (dias < 30) return t("há {n} dias", { n: dias });
  return new Date(iso).toLocaleDateString(LOCALE);
}

// ---------------------------------------------------------------------------
// Colunas opcionais
// ---------------------------------------------------------------------------
// Patrimônio é fixo. As demais a pessoa liga e desliga em "Colunas", e a
// escolha fica guardada neste navegador. A ordem daqui é a ordem na tela.
const nomeEm = (lista, id) => (id ? lista?.find((x) => x.id === id)?.nome : null);
const soDia = (iso) => (iso ? diaMesAno(iso) : null);
const comUnidade = (n, unidade) => (n ? `${n} ${unidade}` : null);
export const TIPO_IMPRESSAO = { laser: t("Laser"), jato: t("Jato de tinta"), termica: t("Térmica"), matricial: t("Matricial"), plotter: t("Plotter") };
export const CONEXAO = { usb: "USB", rede: t("Rede"), wifi: "Wi-Fi", paralela: t("Paralela"), serial: t("Serial") };
const FORMA = { comprado: t("Comprado"), locado: t("Locado") };

export const ICONE_DOMINIO = { ti: "ativos", impressora: "printerMonitor", smartphone: "celular", infra: "server" };
export const iconeDoAtivo = (a) => (a.infra ? iconeDoTipo(a.infra.tipo) : ICONE_DOMINIO[a.dominio]);

// `texto(ativo, lookups)` monta a célula; sem ele, a célula é desenhada na lista.
const COLUNAS = [
  { chave: "equipamento", rotulo: t("Equipamento"), grupo: t("Principais") },
  { chave: "sm_linha", rotulo: t("Linha"), grupo: t("Principais"), dominio: "smartphone" },
  { chave: "if_ip", rotulo: t("IP"), grupo: t("Principais"), dominio: "infra", texto: (a) => a.infra?.ip },
  { chave: "if_onde", rotulo: t("Onde está"), grupo: t("Principais"), dominio: "infra" },
  { chave: "status", rotulo: t("Status"), grupo: t("Principais") },
  { chave: "pessoa", rotulo: t("Com quem está"), grupo: t("Principais"), fora: "infra" },
  { chave: "local", rotulo: t("Local"), grupo: t("Principais"), classe: "col-secundaria", fora: "infra" },
  { chave: "garantia", rotulo: t("Garantia"), grupo: t("Principais") },
  { chave: "categoria", rotulo: t("Categoria"), grupo: t("Identificação"), texto: (a, l) => nomeEm(l.categorias, a.categoria_id) },
  { chave: "marca", rotulo: t("Marca"), grupo: t("Identificação"), texto: (a) => a.marca },
  { chave: "modelo", rotulo: t("Modelo"), grupo: t("Identificação"), texto: (a) => a.modelo },
  { chave: "serie", rotulo: t("Nº de série"), grupo: t("Identificação"), texto: (a) => a.numero_serie },
  { chave: "hostname", rotulo: t("Hostname"), grupo: t("Identificação"), fora: ["smartphone", "infra"], texto: (a) => a.hostname },
  { chave: "departamento", rotulo: t("Departamento"), grupo: t("Uso"), texto: (a, l) => nomeEm(l.departamentos, a.departamento_id) },
  { chave: "planta", rotulo: t("Planta"), grupo: t("Uso"), texto: (a) => a.planta_sigla },
  { chave: "ultimo_uso", rotulo: t("Último uso"), grupo: t("Uso"), dominio: "ti", texto: (a) => (a.ultimo_usuario_em ? fmtDate(a.ultimo_usuario_em, true) : null) },
  { chave: "devolucao", rotulo: t("Devolução prevista"), grupo: t("Uso"), texto: (a) => soDia(a.devolucao_prevista) },
  { chave: "chamado", rotulo: t("Chamado"), grupo: t("Uso"), texto: (a) => a.numero_chamado },
  { chave: "aquisicao", rotulo: t("Aquisição"), grupo: t("Compra e contrato"), texto: (a) => FORMA[a.forma_aquisicao] },
  { chave: "data_compra", rotulo: t("Data da compra"), grupo: t("Compra e contrato"), texto: (a) => soDia(a.data_aquisicao) },
  { chave: "valor", rotulo: t("Valor"), grupo: t("Compra e contrato"), classe: "num", texto: (a) => (a.valor == null ? null : fmtMoney(a.valor)) },
  { chave: "fornecedor", rotulo: t("Fornecedor"), grupo: t("Compra e contrato"), texto: (a, l) => nomeEm(l.fornecedores, a.fornecedor_id) },
  { chave: "nota", rotulo: t("Nota fiscal"), grupo: t("Compra e contrato"), texto: (a) => a.nota_fiscal },
  { chave: "contrato", rotulo: t("Contrato"), grupo: t("Compra e contrato"), texto: (a) => a.contrato_numero },
  { chave: "ip", rotulo: t("IP"), grupo: t("Rede e hardware"), fora: ["smartphone", "infra"], texto: (a) => a.ti?.ip || a.impressora?.ip },
  { chave: "mac", rotulo: t("MAC"), grupo: t("Rede e hardware"), dominio: "ti", texto: (a) => a.ti?.mac_address },
  { chave: "so", rotulo: t("Sistema"), grupo: t("Rede e hardware"), dominio: "ti", texto: (a) => a.ti?.so },
  { chave: "cpu", rotulo: t("Processador"), grupo: t("Rede e hardware"), dominio: "ti", texto: (a) => a.ti?.cpu },
  { chave: "ram", rotulo: t("Memória"), grupo: t("Rede e hardware"), dominio: "ti", classe: "num", texto: (a) => comUnidade(a.ti?.ram_gb, "GB") },
  { chave: "disco", rotulo: t("Armazenamento"), grupo: t("Rede e hardware"), dominio: "ti", classe: "num", texto: (a) => comUnidade(a.ti?.armazenamento_gb, "GB") },
  { chave: "dominio_ad", rotulo: t("Domínio"), grupo: t("Rede e hardware"), dominio: "ti", texto: (a) => a.ti?.dominio_ad },
  { chave: "coleta", rotulo: t("Última coleta do agente"), grupo: t("Rede e hardware"), dominio: "ti", texto: (a) => (a.ti?.inventario_em ? fmtDate(a.ti.inventario_em, true) : null) },
  { chave: "tipo_impressao", rotulo: t("Tipo de impressão"), grupo: t("Rede e hardware"), dominio: "impressora", texto: (a) => TIPO_IMPRESSAO[a.impressora?.tipo_impressao] },
  { chave: "cor", rotulo: t("Cor"), grupo: t("Rede e hardware"), dominio: "impressora", texto: (a) => (a.impressora ? (a.impressora.colorida ? t("Colorida") : t("Monocromática")) : null) },
  { chave: "conexao", rotulo: t("Conexão"), grupo: t("Rede e hardware"), dominio: "impressora", texto: (a) => CONEXAO[a.impressora?.conectividade] },
  { chave: "contador", rotulo: t("Contador de páginas"), grupo: t("Rede e hardware"), dominio: "impressora", classe: "num", texto: (a) => a.impressora?.contador_paginas?.toLocaleString(LOCALE_NUMEROS) },
  { chave: "driver", rotulo: t("Driver"), grupo: t("Rede e hardware"), dominio: "impressora", texto: (a) => a.impressora?.driver },
  { chave: "sm_tipo", rotulo: t("Tipo"), grupo: t("Aparelho"), dominio: "smartphone", texto: (a) => TIPO_APARELHO[a.smartphone?.tipo] },
  { chave: "sm_imei2", rotulo: t("IMEI 2"), grupo: t("Aparelho"), dominio: "smartphone", texto: (a) => fmtImei(a.smartphone?.imei2) },
  { chave: "sm_disco", rotulo: t("Armazenamento"), grupo: t("Aparelho"), dominio: "smartphone", classe: "num", texto: (a) => fmtGb(a.smartphone?.armazenamento_gb) },
  { chave: "sm_cor", rotulo: t("Cor"), grupo: t("Aparelho"), dominio: "smartphone", texto: (a) => a.smartphone?.cor },
  { chave: "sm_so", rotulo: t("Sistema"), grupo: t("Aparelho"), dominio: "smartphone", texto: (a) => a.smartphone?.so },
  { chave: "if_tipo", rotulo: t("Tipo"), grupo: t("Rede e hardware"), dominio: "infra", texto: (a) => (a.infra ? nomeDoTipo(a.infra.tipo) : null) },
  { chave: "if_mac", rotulo: t("MAC"), grupo: t("Rede e hardware"), dominio: "infra", texto: (a) => a.infra?.mac },
  { chave: "if_versao", rotulo: t("Versão do sistema"), grupo: t("Rede e hardware"), dominio: "infra", texto: (a) => a.infra?.firmware },
  { chave: "if_suporte", rotulo: t("Suporte até"), grupo: t("Compra e contrato"), dominio: "infra", texto: (a) => soDia(a.infra?.suporte_ate) },
  { chave: "cadastrado", rotulo: t("Cadastrado em"), grupo: t("Cadastro"), texto: (a) => fmtDate(a.created_at) },
  { chave: "atualizado", rotulo: t("Atualizado em"), grupo: t("Cadastro"), texto: (a) => fmtDate(a.updated_at, true) },
  { chave: "observacoes", rotulo: t("Observações"), grupo: t("Cadastro"), texto: (a) => a.observacoes },
];
const COLUNAS_PADRAO = ["equipamento", "sm_linha", "if_ip", "if_onde", "status", "pessoa", "garantia"];
// Infraestrutura guarda a própria escolha: as colunas dela não existem nos outros inventários.
const CHAVE_COLUNAS = state.dominio === "infra" ? "nexus.ativos.colunas.infra" : "nexus.ativos.colunas";

// Campos que a empresa criou em Cadastros → Campos extras, deste inventário.
let colunasExtras = [];
const valorExtra = (campo, valor) => {
  if (valor == null || valor === "") return null;
  if (campo.tipo === "sim_nao") return valor ? t("Sim") : t("Não");
  return campo.tipo === "data" ? diaMesAno(valor) : String(valor);
};
const colunasDoInventario = () => [...COLUNAS.filter((c) => (!c.dominio || c.dominio === state.dominio) && ![].concat(c.fora || []).includes(state.dominio))
  .map((c) => (c.chave === "equipamento" && state.dominio === "smartphone" ? { ...c, rotulo: t("Aparelho") } : c)), ...colunasExtras];

async function carregarColunasExtras() {
  const campos = await api.get("/campos-extras", { dominio: state.dominio, todos: true }).catch(() => []);
  colunasExtras = campos.map((c) => ({ chave: `extra_${c.id}`, rotulo: c.nome, grupo: t("Campos da empresa"), texto: (a) => valorExtra(c, a.campos_extras?.[String(c.id)]) }));
}

function colunasVisiveis() {
  try {
    const salvas = JSON.parse(localStorage.getItem(CHAVE_COLUNAS) || "null");
    if (Array.isArray(salvas)) return new Set(salvas);
    // Até a v413 guardavam-se as escondidas, e só havia as cinco principais.
    const ocultas = JSON.parse(localStorage.getItem(`${CHAVE_COLUNAS}.ocultas`) || "null");
    if (Array.isArray(ocultas)) return new Set([...COLUNAS_PADRAO, "local"].filter((c) => !ocultas.includes(c)));
  } catch { /* valor corrompido: volta ao padrão */ }
  return new Set(COLUNAS_PADRAO);
}

const guardarColunas = (visiveis) => localStorage.setItem(CHAVE_COLUNAS, JSON.stringify([...visiveis]));

/** O menu "Colunas": busca, grupos e volta ao padrão. A lista muda a cada clique. */
function menuDeColunas(ancora, aoMudar) {
  const visiveis = colunasVisiveis();
  const todas = colunasDoInventario();
  const conta = el("span", { class: "muted" });
  const vazio = el("p", { class: "muted ativos-menu-vazio" }, t("Nada encontrado"));
  const contar = () => { conta.textContent = t("{n} de {total}", { n: todas.filter((c) => visiveis.has(c.chave)).length + 1, total: todas.length + 1 }); };
  const mudou = () => { guardarColunas(visiveis); contar(); aoMudar(); };
  const itens = todas.map((c) => {
    const caixa = el("input", { type: "checkbox" });
    caixa.checked = visiveis.has(c.chave);
    caixa.addEventListener("change", () => { if (caixa.checked) visiveis.add(c.chave); else visiveis.delete(c.chave); mudou(); });
    return { ...c, caixa, linha: el("label", { class: "ativos-menu-item" }, caixa, el("span", {}, c.rotulo)) };
  });
  const fixa = el("label", { class: "ativos-menu-item desativado" }, el("input", { type: "checkbox", checked: true, disabled: true }), el("span", {}, t("Patrimônio")));
  const grupos = [...new Set(todas.map((c) => c.grupo))].map((g) => el("div", { class: "ativos-colunas-grupo", role: "group", "aria-label": g },
    el("p", { class: "muted ativos-menu-titulo" }, g), g === t("Principais") ? fixa : null, ...itens.filter((i) => i.grupo === g).map((i) => i.linha)));
  const semAcento = (texto) => texto.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const filtrar = (termo) => {
    const alvo = semAcento(termo.trim());
    for (const i of itens) i.linha.hidden = !semAcento(i.rotulo).includes(alvo);
    fixa.hidden = !semAcento(t("Patrimônio")).includes(alvo);
    for (const g of grupos) g.hidden = !g.querySelector("label:not([hidden])");
    vazio.hidden = grupos.some((g) => !g.hidden);
  };
  filtrar("");
  contar();
  abrirMenu(ancora, el("div", { class: "ativos-colunas-menu" },
    el("input", { type: "search", class: "ativos-menu-busca", placeholder: t("Buscar coluna…"), "aria-label": t("Buscar coluna"), oninput: (e) => filtrar(e.target.value) }),
    el("div", { class: "ativos-colunas-grupos" }, el("div", {}, ...grupos), vazio),
    el("div", { class: "ativos-colunas-rodape" }, conta, el("button", { type: "button", class: "btn text", onclick: () => {
      visiveis.clear();
      COLUNAS_PADRAO.forEach((c) => visiveis.add(c));
      for (const i of itens) i.caixa.checked = visiveis.has(i.chave);
      mudou();
    } }, t("Voltar ao padrão")))), { largura: Math.min(560, window.innerWidth - 24) });
}

// ---------------------------------------------------------------------------
// Painel lateral (telas largas)
// ---------------------------------------------------------------------------
// Em tela larga, clicar numa linha mostra o resumo do ativo ao lado, sem
// cobrir a lista. Em tela estreita não cabe: abre a ficha completa, como antes.
const telaLarga = matchMedia("(min-width: 1280px)");
let revisaoPainel = 0;

function montarPainel(painel, ativo, lookups, plantas, aoFechar) {
  const revisao = ++revisaoPainel;
  const local = lookups.localizacoes?.find(l => l.id === ativo.localizacao_id)?.nome;
  const hostname = ativo.hostname || ativo.ti?.hostname || ativo.impressora?.hostname;
  const planta = ativo.planta_sigla || plantas?.find(p => p.id === ativo.planta_id)?.sigla;
  const g = garantia(ativo);
  const aquisicao = ativo.forma_aquisicao === "locado"
    ? t("Locado")
    : ativo.forma_aquisicao === "comprado"
      ? [t("Comprado"), ativo.valor ? fmtMoney(ativo.valor) : ""].filter(Boolean).join(" · ")
      : t("Não informado");
  const pessoa = comQuemEsta(ativo);

  const linha = (rotulo, valor, classe = "") => [el("dt", {}, rotulo), el("dd", { class: classe }, valor || "—")];
  const acao = (rotulo, nomeIcone, onclick, extra = "") => el("button", {
    type: "button", class: `btn outline small ${extra}`, onclick, title: rotulo, "aria-label": rotulo,
    html: icon(nomeIcone, 17) + (extra.includes("so-icone") ? "" : ` ${rotulo}`),
  });
  const podeManutencao = state.podeEditar("manutencoes");
  const historico = el("div", { class: "ativos-historico" }, el("p", { class: "muted" }, t("Carregando…")));

  painel.replaceChildren(
    el("div", { class: "ativos-painel-topo" },
      el("div", { class: "ativos-painel-titulo" },
        el("small", { class: "muted" }, ativo.patrimonio || ativo.numero_serie),
        el("h2", {}, nomeEquipamento(ativo))),
      el("span", { html: statusBadge(ativo.status) }),
      el("button", { type: "button", class: "iconbtn", title: t("Fechar"), "aria-label": t("Fechar resumo"),
        onclick: aoFechar, html: icon("close", 18) })),
    ativo.foto_id
      ? fotoProtegida(ativo.foto_id, { class: "ativos-painel-foto", alt: t("Foto do ativo") })
      : el("div", { class: "ativos-painel-foto vazia",
        html: icon(iconeDoAtivo(ativo), 40) }),
    state.podeEditar("ativos") ? el("div", { class: "ativos-painel-acoes" },
      acao(t("Atribuir"), "user", () => atribuir(ativo, refreshView)),
      podeManutencao ? acao(t("Manutenção"), "manutencoes", () => abrirManutencao(lookups, ativo)) : null,
      acao(t("QR Code"), "qr", () => acaoQR(ativo), "so-icone"),
    ) : null,
    el("button", { type: "button", class: "btn outline ativos-painel-ficha", onclick: () => openDetail(ativo) }, t("Abrir ficha completa")),
    el("dl", { class: "ativos-painel-dados" },
      ...(ativo.infra ? [...linha(t("Tipo"), nomeDoTipo(ativo.infra.tipo)), ...linha(t("Rack"), noRack(ativo))] : linha(t("Com quem está"), pessoa ? pessoa + (ativo.termo_entrega_assinado ? " · " + t("termo assinado") : "") : "")),
      ...(ativo.smartphone ? linha(t("IMEI 1"), fmtImei(ativo.smartphone.imei1)) : ativo.infra ? linha("IP", ativo.infra.ip) : hostname ? linha(t("Hostname"), hostname) : linha(t("Nº de série"), ativo.numero_serie)),
      ...linha(t("Local"), [planta, local].filter(Boolean).join(" · ")),
      ...linha(t("Aquisição"), aquisicao),
      ...linha(t("Garantia"), g.resumo, g.classe === "muted" ? "" : g.classe),
      ...(ativo.status === "emprestado" && ativo.devolucao_prevista
        ? linha(t("Devolução"), diaMesAno(ativo.devolucao_prevista), ativo.emprestimo_atrasado ? "ativos-erro" : "")
        : []),
    ),
    el("div", { class: "ativos-painel-secao" }, t("Histórico")),
    historico,
  );
  painel.hidden = false;

  api.get(`/ativos/${ativo.id}/historico`, { limite: 5 }).then((eventos) => {
    if (revisao !== revisaoPainel) return;
    historico.replaceChildren(...(eventos.length
      ? eventos.map(ev => el("div", { class: "ativos-historico-item" },
        el("span", {}, tServidor(ev.descricao)),
        el("small", { class: "muted" }, [tempoAtras(ev.em), ev.por ? t("por {nome}", { nome: ev.por }) : null].filter(Boolean).join(" · "))))
      : [el("p", { class: "muted" }, t("Nada registrado ainda."))]));
  }).catch(() => {
    if (revisao === revisaoPainel) historico.replaceChildren(el("p", { class: "muted" }, t("Não foi possível carregar o histórico.")));
  });
}

/** Números de página com reticências: 1 … 4 5 6 … 12. */
function paginasVisiveis(atual, total) {
  const paginas = new Set([1, total, atual - 1, atual, atual + 1]);
  const ordem = [...paginas].filter(n => n >= 1 && n <= total).sort((a, b) => a - b);
  const saida = [];
  ordem.forEach((n, i) => {
    if (i && n - ordem[i - 1] > 1) saida.push("…");
    saida.push(n);
  });
  return saida;
}

// ---------------------------------------------------------------------------
// Lista
// ---------------------------------------------------------------------------
let revisaoLista = 0;
// Refaz a lista com o que já foi carregado (trocar colunas não busca de novo).
let redesenhar = null;
async function renderList(root, lookups, contexto) {
  const { painel, plantas, rodape, aoMudar } = contexto;
  const revisao = ++revisaoLista;
  const recarregar = () => renderList(root, lookups, { ...contexto, dados: null });
  root.innerHTML = "";
  // A lista vai mudar (página, filtro ou ação em lote): o resumo aberto pode
  // estar desatualizado ou nem estar mais na lista.
  if (painel) painel.hidden = true;

  let data = contexto.dados;
  if (!data) try {
    data = await api.get("/ativos", { dominio: state.dominio, page, size: pageSize, ...filtrosEmUso() });
  } catch (e) {
    if (revisao === revisaoLista) root.append(emptyState("ativos", t("Erro"), e.message));
    return;
  }
  if (revisao !== revisaoLista) return;
  redesenhar = () => renderList(root, lookups, { ...contexto, dados: data });

  if (!data.items.length) {
    const filtrado = Object.values(filtrosAtivos()).some(Boolean);
    root.append(emptyState("ativos", t("Nenhum ativo"), filtrado ? t("Ajuste os filtros para ver mais equipamentos.") : t("Cadastre o primeiro ativo deste inventário.")));
    return;
  }

  // Marcar serve para agir em lote (quem edita) e excluir (administrador).
  const podeEditar = state.podeEditar("ativos");
  const podeExcluir = state.isAdmin;
  const podeLote = podeEditar || podeExcluir;
  const idsDaPagina = data.items.map((a) => a.id);
  const visiveis = colunasVisiveis();

  // Guardamos cada linha e sua caixa para atualizar a seleção NO LUGAR.
  // Redesenhar a lista inteira a cada clique devolvia a rolagem ao topo,
  // obrigando a pessoa a descer tudo de novo para marcar o próximo item.
  const linhas = [];
  const hostBarra = el("div", { id: "ativos-selecao" });
  let linhaDestacada = null;
  let linhaAberta = null;

  // Depois de uma ação em lote, a lista e as contagens mudam.
  const depoisDoLote = () => { limparSelecao(); aoMudar(); };

  function desenharBarra() {
    hostBarra.innerHTML = "";
    if (!podeLote) return;
    const totalSel = selecionarTudoDoFiltro ? data.total : selecionados.size;
    const paginaInteira = idsDaPagina.length > 0 && idsDaPagina.every((id) => selecionados.has(id));

    if (totalSel > 0) {
      // "Todos do filtro" só vale para excluir: para as outras ações é preciso
      // ter os ativos em mãos, e eles só existem para os itens marcados.
      const soMarcados = selecionarTudoDoFiltro;
      const marcados = () => [...ativosSelecionados.values()];
      const botao = (rotulo, nomeIcone, onclick, extra = "") => el("button", {
        type: "button", class: `ativos-lote-acao ${extra}`, disabled: soMarcados && !extra.includes("perigo"),
        title: soMarcados && !extra.includes("perigo") ? t("Marque os itens para usar esta ação") : "",
        onclick, html: icon(nomeIcone, 16) + ` ${rotulo}`,
      });
      hostBarra.append(el("div", { class: "ativos-lote", role: "region", "aria-label": t("Ações com os selecionados") },
        el("strong", {}, plural(totalSel, "{n} selecionado", "{n} selecionados")),
        selecionarTudoDoFiltro
          ? el("span", { class: "ativos-lote-dica" }, t("todos os {total} do filtro atual", { total: data.total }))
          : null,
        podeEditar ? botao(t("Transferir"), "transferir", () => abrirTransferencia(marcados(), lookups, plantas, depoisDoLote)) : null,
        podeEditar ? botao(t("Alterar status"), "alternar", () => alterarStatusEmLote(marcados(), depoisDoLote)) : null,
        podeEditar ? botao(t("Imprimir etiquetas"), "print", () => escolherDispositivo(marcados())) : null,
        podeExcluir ? botao(t("Excluir"), "trash", () => excluirSelecionados(totalSel, () => { aoMudar(); }), "perigo") : null,
        el("span", { class: "spacer" }),
        el("button", { type: "button", class: "ativos-lote-limpar", onclick: () => { limparSelecao(); atualizarSelecao(); } }, t("Limpar")),
      ));
    }

    if (podeExcluir && !selecionarTudoDoFiltro && paginaInteira && data.total > idsDaPagina.length) {
      hostBarra.append(el("div", { class: "selection-hint" },
        el("span", {}, t("Os {n} itens desta página estão marcados.", { n: idsDaPagina.length })),
        el("button", {
          class: "btn text small",
          onclick: () => { selecionarTudoDoFiltro = true; atualizarSelecao(); },
        }, t("Selecionar todos os {total} do filtro para excluir", { total: data.total })),
      ));
    }
  }

  /** Reflete a seleção na tela sem redesenhar a lista (mantém a rolagem). */
  function atualizarSelecao() {
    const marcados = idsDaPagina.filter((id) => selecionados.has(id)).length;
    if (caixaTodos) {
      caixaTodos.checked = marcados > 0 && marcados === idsDaPagina.length;
      caixaTodos.indeterminate = marcados > 0 && marcados < idsDaPagina.length;
    }
    linhas.forEach(({ tr, cx, id }) => {
      const marcado = selecionados.has(id);
      cx.checked = marcado;
      tr.classList.toggle("row-selected", marcado);
    });
    desenharBarra();
  }

  function abrirResumo(ativo, tr) {
    if (!painel || !telaLarga.matches) { openDetail(ativo); return; }
    linhaAberta?.classList.remove("row-ativa");
    linhaAberta = tr;
    tr.classList.add("row-ativa");
    montarPainel(painel, ativo, lookups, plantas, () => {
      painel.hidden = true;
      linhaAberta?.classList.remove("row-ativa");
      linhaAberta = null;
    });
  }

  function acoesDaLinha(ancora, a) {
    const podeManutencao = podeEditar && state.podeModulo("manutencoes");
    menuDeAcoes(ancora, [
      [t("Abrir ficha completa"), "doc", () => openDetail(a)],
      podeEditar && [t("Atribuir"), "user", () => atribuir(a, refreshView)],
      podeEditar && [t("Alterar status"), "alternar", () => alterarStatus(a)],
      podeEditar && [t("Transferir"), "transferir", () => abrirTransferencia([a], lookups, plantas, aoMudar)],
      podeManutencao && [t("Abrir manutenção"), "manutencoes", () => abrirManutencao(lookups, a)],
      podeEditar && [t("QR Code"), "qr", () => acaoQR(a)],
      podeEditar && [t("Imprimir etiqueta"), "print", () => escolherDispositivo([a])],
      [t("Termo de entrega"), "contract", () => abrirTermoEntrega(a.id)],
      state.podeApagar("ativos") && [t("Excluir"), "trash", () => excluirAtivo(a), true],
    ]);
  }

  // Caixa do cabeçalho: marca/desmarca a página inteira. Fica "indeterminada"
  // quando só parte dos itens está marcada.
  let caixaTodos = null;
  if (podeLote) {
    caixaTodos = el("input", { type: "checkbox", title: t("Selecionar todos desta página"), "aria-label": t("Selecionar todos desta página") });
    caixaTodos.addEventListener("change", () => {
      selecionarTudoDoFiltro = false;
      data.items.forEach((a) => marcar(a, caixaTodos.checked));
      atualizarSelecao();
    });
  }

  // Colunas: o que se procura ao olhar um equipamento — qual é, em que
  // situação está, com quem está e se a garantia (ou a devolução) pede ação.
  // Local fica de fora com o resumo aberto: ele já está no painel.
  const colunas = [{ chave: "patrimonio", rotulo: t("Patrimônio") }, ...colunasDoInventario().filter((c) => visiveis.has(c.chave))];

  const table = el("table", { class: `data ativos-tabela ativos-lista${state.dominio === "smartphone" ? " sm-lista" : state.dominio === "infra" ? " if-lista" : ""}` },
    el("thead", {}, el("tr", {},
      podeLote ? el("th", { style: "width:36px" }, caixaTodos) : null,
      ...colunas.map((c) => el("th", { class: c.classe }, el("span", {}, c.rotulo))),
      el("th", { class: "actions", "aria-label": t("Ações") }))),
    el("tbody", {}, ...data.items.map((a) => {
      const loc = lookups.localizacoes.find((l) => l.id === a.localizacao_id)?.nome;
      const departamento = lookups.departamentos?.find(d => d.id === a.departamento_id)?.nome;
      const categoria = lookups.categorias?.find(c => c.id === a.categoria_id)?.nome;
      const p = prazo(a);

      // A caixa é criada ANTES da linha e ligada a ela só depois. Referenciar
      // `tr` dentro da montagem lançaria "Cannot access 'tr' before
      // initialization" (a variável ainda está sendo atribuída) e a lista
      // inteira deixaria de renderizar.
      const caixaLinha = podeLote
        ? el("input", { type: "checkbox", "aria-label": t("Selecionar {patrimonio}", { patrimonio: a.patrimonio || a.numero_serie }), onclick: (e) => e.stopPropagation() })
        : null;

      // Item vindo de um link de outra tela (relatório): fica marcado.
      const destacado = destaqueId !== null && a.id === destaqueId;

      const botaoMenu = el("button", {
        type: "button", class: "iconbtn ativos-kebab", title: t("Ações"), "aria-label": t("Ações de {patrimonio}", { patrimonio: a.patrimonio || a.numero_serie }),
        "aria-haspopup": "menu", "aria-expanded": "false", html: icon("dotsV", 18),
        onclick: (e) => { e.stopPropagation(); acoesDaLinha(e.currentTarget, a); },
      });

      const celulas = {
        patrimonio: el("td", {}, el("div", { class: "ativos-duas-linhas" },
          el("strong", {}, a.patrimonio || "—",
            // O chip responde a pergunta que o patrimônio sozinho não responde:
            // este equipamento é nosso ou é alugado? Muda o que ele significa
            // no financeiro — locado não entra no patrimônio nem deprecia.
            a.forma_aquisicao === "locado"
              ? el("span", { class: "chip locado", title: t("Locado — não é patrimônio da empresa e não deprecia") }, t("Locado"))
              : null),
          el("small", { class: "muted" }, a.smartphone?.imei1 ? `IMEI ${fmtImei(a.smartphone.imei1)}` : a.numero_serie ? t("SN {numero_serie}", { numero_serie: a.numero_serie }) : (a.hostname || a.ti?.hostname || "")))),
        equipamento: el("td", {}, el("div", { class: "ativos-equipamento" },
          a.foto_id ? fotoProtegida(a.foto_id, { class: "ativos-miniatura", alt: "", loading: "lazy" })
            : el("span", { class: "ativos-miniatura", html: icon(iconeDoAtivo(a), 20) }),
          el("div", { class: "ativos-duas-linhas" },
            el("button", { type: "button", class: "ativos-modelo", title: t("Abrir ficha do ativo"), onclick: (ev) => {
              ev.stopPropagation();
              openDetail(a);
            } }, nomeEquipamento(a)),
            a.infra?.nome ? el("small", { class: "muted" }, [a.marca, a.modelo].filter(Boolean).join(" ") || nomeDoTipo(a.infra.tipo)) : resumoDoAparelho(a.smartphone) || categoria ? el("small", { class: "muted" }, resumoDoAparelho(a.smartphone) || categoria) : null))),
        sm_linha: el("td", {}, a.smartphone?.linha ? el("div", { class: "ativos-duas-linhas" }, el("span", {}, fmtNumero(a.smartphone.linha.numero)),
          el("small", { class: "muted" }, a.smartphone.linha.operadora)) : el("span", { class: "muted" }, t("Sem linha"))),
        if_onde: el("td", {}, el("div", { class: "ativos-duas-linhas" }, el("span", {}, loc || "—"),
          noRack(a) ? el("small", { class: "muted" }, noRack(a)) : null)),
        status: el("td", {}, el("span", { html: statusBadge(a.status) }),
          a.termo_entrega_assinado ? el("div", { class: "ativos-termo" }, el("span", { class: "badge ok" }, t("Termo assinado"))) : null),
        pessoa: el("td", {}, celulaPessoa(a, departamento)),
        local: el("td", { class: "col-secundaria" }, el("div", { class: "ativos-duas-linhas" },
          el("span", {}, loc || "—"),
          a.planta_sigla ? el("small", { class: "muted" }, a.planta_sigla) : null)),
        garantia: el("td", { class: `ativos-prazo ${p.classe}`, title: p.dica }, el("div", {}, p.texto)),
      };

      const tr = el("tr", { class: destacado ? "row-destaque" : "" },
        caixaLinha ? el("td", { style: "padding-right:0" }, caixaLinha) : null,
        ...colunas.map((c) => {
          if (!c.texto) { celulas[c.chave].classList.add(`c-${c.chave}`); return celulas[c.chave]; }
          const texto = c.texto(a, lookups);
          return el("td", { class: `c-outra ${c.classe || ""}` }, el("div", { class: texto ? "ativos-texto" : "muted", title: texto }, texto || "—"));
        }),
        el("td", { class: "actions" }, botaoMenu),
      );
      // Só agora `tr` existe: dá para ligar a caixa e guardar a referência.
      if (caixaLinha) {
        caixaLinha.addEventListener("change", () => {
          selecionarTudoDoFiltro = false;
          marcar(a, caixaLinha.checked);
          atualizarSelecao();
        });
        linhas.push({ tr, cx: caixaLinha, id: a.id });
      }
      tr.addEventListener("click", () => abrirResumo(a, tr));
      if (destacado) linhaDestacada = tr;
      return tr;
    })),
  );

  // Rola até o item destacado, para ele aparecer sem a pessoa procurar.
  if (linhaDestacada) {
    setTimeout(() => {
      linhaDestacada.scrollIntoView({ block: "center", behavior: "smooth" });
      // O destaque some depois de um tempo: é uma pista, não um estado.
      setTimeout(() => linhaDestacada.classList.remove("row-destaque"), 4000);
      destaqueId = null;
      linhaDestacada = null;
    }, 80);
  }

  // A barra reage à seleção sem redesenhar a lista.
  atualizarSelecao();

  const irPara = (n) => { page = n; recarregar(); };
  const inicio = (data.page - 1) * pageSize + 1;
  const fim = inicio + data.items.length - 1;
  const totalPaginas = data.pages || 1;
  // A coluna do ⋮ fica presa à direita; as que passam por baixo dela somem.
  const rolagem = el("div", { class: "ativos-rolagem" }, table);
  // O corte conta a partir do conteúdo, que começa depois do respiro da célula.
  const respiro = 14;
  const cabecalhos = [...table.tHead.rows[0].cells];
  cabecalhos.pop();
  const acoes = table.tBodies[0].rows[0].lastElementChild;
  const cortar = () => {
    const inicio = acoes.getBoundingClientRect().left;
    const cortes = cabecalhos.map((th) => { const r = th.getBoundingClientRect(); return r.right > inicio + 1 ? inicio - r.left - respiro : null; });
    for (const linha of table.rows) cortes.forEach((corte, n) => {
      const celula = linha.cells[n];
      if (corte === null && !celula.classList.contains("sob-acoes")) return;
      celula.classList.toggle("sob-acoes", corte !== null);
      celula.style.setProperty("--corte", `${corte ?? 0}px`);
    });
  };
  rolagem.addEventListener("scroll", cortar, { passive: true });
  const medidor = new ResizeObserver(cortar);
  medidor.observe(rolagem);
  medidor.observe(table);
  root.append(
    hostBarra,
    el("div", { class: "table-wrap" }, rolagem,
      el("div", { class: "ativos-paginacao" },
        el("span", {}, t("Mostrando {inicio}–{fim} de {total}", { inicio, fim, total: data.total })),
        rodape,
        el("span", { class: "spacer" }),
        el("nav", { class: "ativos-paginas", "aria-label": t("Páginas") },
          el("button", { class: "iconbtn", disabled: page <= 1, "aria-label": t("Página anterior"), onclick: () => irPara(page - 1), html: icon("chevL", 18) }),
          ...paginasVisiveis(data.page, totalPaginas).map(n => n === "…"
            ? el("span", { class: "muted" }, "…")
            : el("button", { type: "button", class: "ativos-pagina" + (n === data.page ? " atual" : ""),
              "aria-current": n === data.page ? "page" : null, onclick: () => irPara(n) }, String(n))),
          el("button", { class: "iconbtn", disabled: page >= totalPaginas, "aria-label": t("Próxima página"), onclick: () => irPara(page + 1), html: icon("chevR", 18) }),
        ),
      )),
  );
}

// ---------------------------------------------------------------------------
// Tela
// ---------------------------------------------------------------------------
// Abas fixas, na ordem do dia a dia. Reservado e Descartado aparecem só quando
// há algum — são raros e ocupariam espaço vazio.
const ABAS_FIXAS = [
  ["status:em_uso", t("Em uso")], ["status:estoque", t("Em estoque")], ["status:manutencao", t("Em manutenção")],
  ["status:emprestado", t("Emprestados")], ["garantia:vencendo", t("Garantia vencendo")],
];
const ABAS_EVENTUAIS = [["status:reservado", t("Reservados")], ["status:descartado", t("Descartados")],
  // Só aparece quando se chega pelo cartão "Garantias em 30 dias" do Início.
  ["garantia:30_dias", t("Garantia em 30 dias")],
  ["garantia:vencida_em_uso", t("Em uso, garantia vencida")]];

export async function renderAtivos(root) {
  const fichaId = Number(new URLSearchParams(location.hash.split("?")[1] || "").get("id"));
  if (fichaId > 0) return renderFichaAtivo(root, fichaId);
  if (precisaListaDelegada()) return renderAtivosDelegados(root);
  const deCelular = state.dominio === "smartphone";
  const deInfra = state.dominio === "infra";
  const consulta = new URLSearchParams(location.hash.split("?")[1] || "");
  const editar = Number(consulta.get("editar"));
  if (state.podeEditar("ativos") && (editar > 0 || ((deCelular || deInfra) && consulta.get("cadastro")))) return (deInfra ? renderCadastroInfra : renderCadastro)(root, editar);
  // Vindo do panorama: a lista abre só com aquele grupo, local ou situação.
  if (deInfra && ["grupo", "local", "status"].some((k) => consulta.get(k))) {
    filtroGrupo = consulta.get("grupo") || "";
    filtroLocalizacao = consulta.get("local") || "";
    filtroStatus = consulta.get("status") || "";
    filtroCategoria = filtroDepartamento = filtroForma = filtroGarantia = filtroSearch = "";
    page = 1;
    history.replaceState(null, "", "#/ativos");
  }
  const novoRotulo = state.itens.novo;
  ctx.setTitle(state.itens.lista);
  ctx.setFab(null);
  limparSelecao();

  // Vindo de um link (ex.: clique num item do relatório), aplica o filtro e o
  // destaque ANTES de montar a tela.
  aplicarDestaqueDaUrl();

  let lookups = null;
  let plantas = [];
  let operadoras = [];
  racksDaLista = new Map();
  let listRoot = null;
  let contagem = null;
  let visoes = [];
  let visaoAtiva = null;
  let revisaoContagem = 0;
  let esperaBusca = 0;

  const statusFiltro = sessionStorage.getItem("filtro_status");
  if (statusFiltro) { filtroStatus = statusFiltro; filtroGarantia = ""; sessionStorage.removeItem("filtro_status"); }
  const departamentoFiltro = sessionStorage.getItem("filtro_departamento");
  if (departamentoFiltro !== null) { filtroDepartamento = departamentoFiltro; sessionStorage.removeItem("filtro_departamento"); }
  const garantiaFiltro = sessionStorage.getItem("filtro_garantia");
  if (garantiaFiltro) { filtroGarantia = garantiaFiltro; filtroStatus = ""; sessionStorage.removeItem("filtro_garantia"); }

  const subtitulo = el("p", { class: "page-sub" }, state.dominioLabel);
  const abas = el("div", { class: "ativos-abas", role: "tablist", "aria-label": t("Visões da lista de ativos") });
  const painel = el("aside", { class: "card ativos-painel", hidden: true, "aria-label": t("Resumo do ativo") });
  const chips = el("div", { class: "ativos-chips" });

  const abaAtual = () => (filtroGarantia ? `garantia:${filtroGarantia}` : filtroStatus ? `status:${filtroStatus}` : "");

  function refresh({ contar = true } = {}) {
    if (!listRoot || !lookups) return;
    renderList(listRoot, lookups, { painel, plantas, rodape: seletorTamanho, aoMudar: () => refresh() });
    if (contar) carregarContagem();
    atualizarToolbar();
  }

  /** Qualquer mudança feita à mão nos filtros deixa de ser a visão salva. */
  function mudouFiltro({ contar = true } = {}) {
    visaoAtiva = null;
    limparSelecao();
    page = 1;
    desenharAbas();
    refresh({ contar });
  }

  function quantidadeDaAba(chave) {
    if (!contagem) return undefined;
    if (chave === "") return contagem.total;
    const [tipo, valor] = chave.split(":");
    if (tipo === "garantia") {
      return { "30_dias": contagem.garantia_30_dias, vencida_em_uso: contagem.garantia_vencida_em_uso }[valor] ?? contagem.garantia_vencendo;
    }
    return contagem.por_status?.[valor];
  }

  function desenharAbas() {
    const atual = visaoAtiva ? null : abaAtual();
    const eventuais = ABAS_EVENTUAIS.filter(([chave]) => atual === chave || (chave.startsWith("status:") && quantidadeDaAba(chave) > 0));
    const botaoAba = ([chave, rotulo]) => {
      const quantidade = quantidadeDaAba(chave);
      return el("button", {
        type: "button", role: "tab", class: "ativos-aba" + (atual === chave ? " ativa" : ""),
        "aria-selected": String(atual === chave),
        onclick: () => {
          if (atual === chave) return;
          const [tipo, valor = ""] = chave.split(":");
          filtroStatus = tipo === "status" ? valor : "";
          filtroGarantia = tipo === "garantia" ? valor : "";
          mudouFiltro({ contar: false });
        },
      }, rotulo, quantidade === undefined ? null : el("span", { class: "ativos-aba-qtd" }, String(quantidade)));
    };
    const abasVisao = visoes.map(v => el("span", { class: "ativos-aba-visao" + (visaoAtiva === v.id ? " ativa" : "") },
      el("button", {
        type: "button", role: "tab", class: "ativos-aba" + (visaoAtiva === v.id ? " ativa" : ""),
        "aria-selected": String(visaoAtiva === v.id), onclick: () => aplicarVisao(v),
      }, v.nome),
      el("button", { type: "button", class: "ativos-aba-remover", title: t("Excluir a visão \"{nome}\"", { nome: v.nome }),
        "aria-label": t("Excluir a visão {nome}", { nome: v.nome }), onclick: () => excluirVisao(v), html: icon("close", 13) })));
    abas.replaceChildren(
      ...[["", t("Todos")], ...ABAS_FIXAS, ...eventuais].map(botaoAba),
      ...abasVisao,
      el("button", { type: "button", class: "ativos-salvar-visao", onclick: salvarVisao, html: icon("add", 17) + " " + t("Salvar visão") }),
    );
  }

  async function carregarContagem() {
    const revisao = ++revisaoContagem;
    try {
      const resposta = await api.get("/ativos/contagem", { dominio: state.dominio, ...filtrosSemAba() });
      if (revisao !== revisaoContagem || !abas.isConnected) return;
      contagem = resposta;
      const filtrado = Object.keys(filtrosSemAba()).length > 0;
      const planta = state.plantaAtiva == null
        ? t("todas as plantas")
        : (plantas.find(p => p.id === state.plantaAtiva)?.sigla || t("planta selecionada"));
      const inventario = state.dominioNaFrase;
      subtitulo.textContent = [deCelular ? plural(resposta.total, "{n} aparelho", "{n} aparelhos")
        : plural(resposta.total, "{n} equipamento no {inventario}", "{n} equipamentos no {inventario}", { inventario }), planta,
        filtrado ? t("com filtros") : ""].filter(Boolean).join(" · ");
    } catch {
      // Sem a contagem, as abas continuam funcionando — só sem os números.
      if (revisao !== revisaoContagem) return;
      contagem = null;
    }
    desenharAbas();
  }

  // --- Visões salvas ------------------------------------------------------
  async function carregarVisoes() {
    try { visoes = await api.get("/ativos/visoes", { dominio: state.dominio }); }
    catch { visoes = []; }
    desenharAbas();
  }

  function aplicarVisao(visao) {
    const f = visao.filtros || {};
    filtroStatus = f.status || "";
    filtroGarantia = f.garantia || "";
    filtroCategoria = f.categoria_id ? String(f.categoria_id) : "";
    filtroDepartamento = f.departamento_id != null ? String(f.departamento_id) : "";
    filtroLocalizacao = f.localizacao_id ? String(f.localizacao_id) : "";
    filtroForma = f.forma_aquisicao || "";
    filtroOperadora = f.operadora || "";
    filtroGrupo = f.grupo || "";
    filtroSearch = f.search || "";
    campoBusca.value = filtroSearch;
    limparSelecao();
    page = 1;
    visaoAtiva = visao.id;
    desenharAbas();
    refresh();
  }

  /** Nome sugerido a partir do que está filtrado ("Em uso · Notebook"). */
  function nomeSugerido() {
    const partes = [];
    const aba = [...ABAS_FIXAS, ...ABAS_EVENTUAIS].find(([chave]) => chave === abaAtual());
    if (aba) partes.push(aba[1]);
    for (const filtro of FILTROS) {
      const valor = filtro.obter();
      if (valor) partes.push(filtro.opcoes().find(([v]) => String(v) === String(valor))?.[1] || valor);
    }
    if (filtroSearch) partes.push(`“${filtroSearch}”`);
    return partes.join(" · ").slice(0, 60);
  }

  function salvarVisao() {
    if (!Object.keys(filtrosEmUso()).length) {
      toast(t("Escolha uma aba ou aplique um filtro antes de salvar a visão"));
      return;
    }
    const nome = el("input", { value: nomeSugerido(), maxlength: 60 });
    dialog({
      title: t("Salvar visão"),
      body: el("div", {},
        el("p", { class: "muted", style: "margin-top:0;font-size:13px" },
          t("A combinação atual de aba, filtros e busca vira uma aba própria, guardada na sua conta.")),
        el("div", { class: "field" }, el("label", {}, t("Nome da visão")), nome)),
      actions: [
        { label: t("Cancelar"), variant: "text" },
        { label: t("Salvar"), variant: "filled", onClick: async (close) => {
          if (!nome.value.trim()) { toast(t("Dê um nome para a visão")); nome.focus(); return; }
          try {
            const criada = await api.post("/ativos/visoes", { nome: nome.value.trim(), dominio: state.dominio, filtros: filtrosEmUso() });
            close();
            visoes = [...visoes, criada];
            visaoAtiva = criada.id;
            desenharAbas();
            toast(t("Visão \"{nome}\" salva", { nome: criada.nome }));
          } catch (e) { mostrarErro(e, t("salvar a visão")); }
        } },
      ],
    });
    setTimeout(() => nome.select(), 50);
  }

  async function excluirVisao(visao) {
    if (!await confirmSheet(t("Excluir visão"), t("Excluir a visão \"{nome}\"? Os ativos não mudam.", { nome: visao.nome }))) return;
    try {
      await api.del(`/ativos/visoes/${visao.id}`);
      visoes = visoes.filter(v => v.id !== visao.id);
      if (visaoAtiva === visao.id) visaoAtiva = null;
      desenharAbas();
    } catch (e) { mostrarErro(e, t("excluir a visão")); }
  }

  // --- Itens por página ------------------------------------------------------
  const botoesTamanho = [];
  // Ao trocar, volta para a primeira página para não cair num número de página
  // que não existe mais.
  const seletorTamanho = el("div", { class: "page-size ativos-tamanho", title: t("Itens por página") },
    el("span", { class: "muted" }, t("Itens por página")),
    ...TAMANHOS_PAGINA.map((n) => {
      const botao = el("button", {
        class: "chip small" + (pageSize === n ? " selected" : ""),
        onclick: () => {
          if (pageSize === n) return;
          pageSize = n;
          page = 1;
          atualizarToolbar();
          refresh({ contar: false });
        },
      }, String(n));
      botoesTamanho.push([n, botao]);
      return botao;
    }),
  );

  // --- Busca e filtros -------------------------------------------------------
  const campoBusca = el("input", {
    type: "search",
    placeholder: deCelular ? t("Patrimônio, IMEI, linha ou pessoa") : deInfra ? t("Patrimônio, série, nome ou IP") : t("Patrimônio, série, hostname ou pessoa"),
    "aria-label": t("Buscar ativos"),
    value: filtroSearch,
    oninput: (e) => {
      filtroSearch = e.target.value;
      // Espera a pessoa parar de digitar: sem isso, cada letra disparava a
      // lista e a contagem.
      clearTimeout(esperaBusca);
      esperaBusca = setTimeout(() => mudouFiltro(), 250);
    },
  });

  const opcoesDe = (itens) => (itens || []).map(item => [item.id, item.nome]);
  const FILTROS = [
    ...(deInfra ? [{ rotulo: t("Tipo"), icone: "server", opcoes: () => [...GRUPOS_INFRA, ...Object.entries(TIPO_INFRA).map(([k, [nome]]) => [k, nome])],
      obter: () => filtroGrupo, definir: (v) => { filtroGrupo = v; } }] : []),
    { rotulo: t("Categoria"), icone: "tag", opcoes: () => opcoesDe(lookups?.categorias),
      obter: () => filtroCategoria, definir: (v) => { filtroCategoria = v; } },
    { rotulo: t("Departamento"), icone: "building", opcoes: () => [...opcoesDe(lookups?.departamentos), ["0", t("Sem departamento")]],
      obter: () => filtroDepartamento, definir: (v) => { filtroDepartamento = v; } },
    { rotulo: t("Localização"), icone: "mapPin", opcoes: () => opcoesDe(lookups?.localizacoes),
      obter: () => filtroLocalizacao, definir: (v) => { filtroLocalizacao = v; } },
    { rotulo: t("Aquisição"), icone: "wallet", opcoes: () => [["comprado", t("Comprados")], ["locado", t("Locados")]],
      obter: () => filtroForma, definir: (v) => { filtroForma = v; } },
    ...(deCelular ? [{ rotulo: t("Operadora"), icone: "chip", opcoes: () => [...operadoras.map((o) => [o, o]), ["-", t("Sem linha")]],
      obter: () => filtroOperadora, definir: (v) => { filtroOperadora = v; } }] : []),
  ];

  // Trocar um filtro atualiza a lista E as contagens, e limpa a seleção em lote.
  const trocarFiltro = filtro => valor => {
    filtro.definir(valor);
    visaoAtiva = null;
    limparSelecao();
    page = 1;
    refresh();
  };

  /**
   * Filtro em chip: tracejado com "+" quando livre; preenchido com o valor e
   * um "×" para tirar quando em uso.
   */
  function desenharChips() {
    if (!lookups) return;
    chips.replaceChildren(...FILTROS.map((filtro) => {
      const valor = filtro.obter();
      const escolher = trocarFiltro(filtro);
      const abrir = (ev) => menuDeOpcoes(ev.currentTarget.closest(".ativos-chip"), filtro.opcoes(), valor, (novo) => { escolher(novo); desenharAbas(); });
      if (!valor) {
        return el("button", { type: "button", class: "ativos-chip", "aria-haspopup": "menu", onclick: abrir,
          html: icon("add", 16) + ` ${filtro.rotulo}` });
      }
      const rotuloValor = filtro.opcoes().find(([v]) => String(v) === String(valor))?.[1] || valor;
      return el("span", { class: "ativos-chip em-uso" },
        el("button", { type: "button", class: "ativos-chip-valor", "aria-haspopup": "menu", onclick: abrir,
          html: icon(filtro.icone, 16) + ` ${esc(filtro.rotulo)}: ${esc(rotuloValor)}` }),
        el("button", { type: "button", class: "ativos-chip-tirar", title: t("Tirar o filtro de {rotulo}", { rotulo: filtro.rotulo.toLowerCase() }),
          "aria-label": t("Tirar o filtro de {rotulo}", { rotulo: filtro.rotulo.toLowerCase() }),
          onclick: () => { escolher(""); desenharAbas(); }, html: icon("close", 14) }));
    }));
  }

  const limpar = el("button", {
    type: "button", class: "btn text small", hidden: true,
    onclick: () => {
      filtroSearch = ""; filtroDepartamento = ""; filtroCategoria = ""; filtroForma = ""; filtroLocalizacao = ""; filtroOperadora = ""; filtroGrupo = "";
      campoBusca.value = "";
      mudouFiltro();
    },
  }, t("Limpar filtros"));

  /**
   * Sincroniza a marcação visual com os filtros: o refresh redesenha só a
   * lista, então sem isto o botão de tamanho e os chips ficavam na opção
   * anterior.
   */
  function atualizarToolbar() {
    botoesTamanho.forEach(([valor, botao]) => botao.classList.toggle("selected", pageSize === valor));
    desenharChips();
    limpar.hidden = !(filtroSearch || filtroDepartamento || filtroCategoria || filtroForma || filtroLocalizacao || filtroOperadora || filtroGrupo);
  }

  const botaoColunas = el("button", {
    type: "button", class: "ativos-chip ativos-colunas", "aria-haspopup": "menu",
    html: icon("colunas", 16) + " " + t("Colunas"),
    onclick: (ev) => menuDeColunas(ev.currentTarget, () => redesenhar?.()),
  });

  const filtros = el("div", { class: "ativos-filtros" },
    el("label", { class: "ativos-busca" }, el("span", { html: icon("search", 18), "aria-hidden": "true" }), campoBusca),
    el("div", { class: "ativos-chips-grupo" }, chips, limpar),
    botaoColunas,
  );

  // --- Exportar -------------------------------------------------------------
  async function exportar(formato) {
    const query = new URLSearchParams({ dominio: state.dominio, formato, ...filtrosEmUso() });
    try {
      const a = document.createElement("a");
      a.href = await api.blob(`/ativos/exportar?${query}`);
      a.download = `ativos.${formato}`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    } catch (e) { mostrarErro(e, t("exportar os ativos")); }
  }
  const botaoExportar = el("button", {
    class: "btn outline", type: "button", "aria-haspopup": "menu", html: icon("download", 18) + " " + t("Exportar"),
    onclick: (ev) => menuDeAcoes(ev.currentTarget, [
      [t("Planilha (CSV)"), "grade", () => exportar("csv")],
      ["PDF", "doc", () => exportar("pdf")],
    ]),
  });

  const lugarTrazer = el("span", { hidden: true });
  const mostrarTrazer = async () => {
    if (deInfra && lugarTrazer.childElementCount) return;
    const botao = await (deInfra ? botaoTrazerInfra : botaoTrazer)(() => { mostrarTrazer(); refresh(); });
    lugarTrazer.replaceChildren(...(botao ? [botao] : []));
    lugarTrazer.hidden = !botao;
  };
  if (deCelular || deInfra) mostrarTrazer();

  root.innerHTML = "";
  root.append(
    el("div", { class: "ativos-topo row between wrap" },
      el("div", {}, el("h1", { class: "page-title" }, state.itens.lista), subtitulo),
      el("div", { class: "row wrap ativos-topo-acoes" },
        lugarTrazer,
        state.dominio === "ti" && state.perms.pode_acoes_agente
          ? el("button", { class: "btn outline", type: "button", "aria-haspopup": "dialog",
            onclick: ev => abrirColetaAgenteLote(ev.currentTarget), html: icon("refresh", 18) + " " + t("Coleta em lote") }) : null,
        state.isAdmin ? el("button", { class: "btn outline", id: "ativos-importar",
          onclick: () => importarAtivos(refresh), html: icon("upload", 18) + " " + t("Importar") }) : null,
        botaoExportar,
        state.podeEditar("ativos") ? el("button", { class: "btn filled ativos-novo", type: "button", disabled: true,
          onclick: () => openForm(null, lookups), html: icon("add", 18) + " " + novoRotulo }) : null)),
    abas,
    filtros,
    el("div", { class: "ativos-corpo" },
      el("div", { id: "ativos-list" }, skeleton(6)),
      painel),
  );
  desenharAbas();

  // Ao estreitar a janela, o painel deixa de caber: some, e o clique volta a
  // abrir a ficha completa.
  telaLarga.addEventListener("change", function fecharPainel(ev) {
    if (!painel.isConnected) { telaLarga.removeEventListener("change", fecharPainel); return; }
    if (!ev.matches) painel.hidden = true;
  });

  listRoot = root.querySelector("#ativos-list");
  [lookups, plantas, operadoras] = await Promise.all([loadLookups(), api.get("/plantas/opcoes").catch(() => []),
    deCelular ? api.get("/linhas/operadoras").catch(() => []) : [], carregarColunasExtras(),
    deInfra ? api.get("/infraestrutura/racks").then((r) => { racksDaLista = new Map(r.racks.map((x) => [x.id, x.codigo])); }).catch(() => {}) : null]);
  if (!listRoot.isConnected) return;
  // Um filtro guardado que não existe mais nesta planta é descartado.
  const existe = (itens, valor) => (itens || []).some(item => String(item.id) === String(valor));
  if (filtroDepartamento !== "0" && !existe(lookups.departamentos, filtroDepartamento)) filtroDepartamento = "";
  if (!existe(lookups.categorias, filtroCategoria)) filtroCategoria = "";
  if (!existe(lookups.localizacoes, filtroLocalizacao)) filtroLocalizacao = "";
  if (!deCelular || (filtroOperadora !== "-" && !operadoras.includes(filtroOperadora))) filtroOperadora = "";
  const novo = root.querySelector(".ativos-novo");
  if (novo) novo.disabled = false;
  ctx.setFab(state.podeEditar("ativos") ? { label: novoRotulo, icon: "add", onClick: () => openForm(null, lookups) } : null);
  // Vindo da busca (Ctrl+K → "Novo ativo"): abre o cadastro uma vez e limpa o endereço.
  if (/[?&]novo=1/.test(location.hash)) {
    history.replaceState(null, "", "#/ativos");
    if (state.podeEditar("ativos")) openForm(null, lookups);
  }
  carregarVisoes();
  refresh();
}
