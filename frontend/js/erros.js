/**
 * Formatação de mensagens de erro da API.
 *
 * O FastAPI devolve dois formatos bem diferentes em `detail`:
 *
 *  * `HTTPException`  → **string**  ("Usuário ou senha inválidos")
 *  * validação (422)  → **lista de objetos**
 *      [{"loc":["body","nome"],"msg":"Field required","type":"missing"}]
 *
 * Jogar a lista direto na tela aparecia como `[object Object],[object Object]`.
 * Aqui ela vira uma mensagem legível, em português, com o campo culpado.
 * @module erros
 */

import { t, tServidor } from "./idioma.js";

/**
 * Nome amigável de um campo (aceita caminhos como `impressora.contador_paginas`).
 * @param {string} nome
 * @returns {string}
 */
export function rotuloCampo(nome) {
  if (!nome) return t("Requisição");
  return String(nome)
    .split(".")
    .map((parte) => {
      const indice = parte.match(/^(.+)\[(\d+)\]$/);
      if (indice) return `${NOMES_CAMPOS[indice[1]] || indice[1]}[${indice[2]}]`;
      return NOMES_CAMPOS[parte] || parte;
    })
    .join(" › ");
}

/**
 * Dica adicional para os erros que NÃO são culpa de quem preencheu.
 * @param {string} mensagem - como o servidor mandou, sem traduzir
 * @returns {string}
 */
export function dicaParaErro(mensagem) {
  const texto = String(mensagem || "").toLowerCase();
  if (texto.includes("extra inputs are not permitted")) {
    return t("Este campo é enviado automaticamente pelo sistema — não é algo que você digitou. Isso indica uma inconsistência interna: repasse esta mensagem ao suporte.");
  }
  if (texto.includes("já existe") || texto.includes("já cadastrado")) {
    return t("Já existe um registro com esse valor. Use outro nome/código ou edite o registro existente.");
  }
  if (texto.includes("não tem permissão") || texto.includes("permissão insuficiente")) {
    return t("Peça ao administrador para liberar este módulo ou a permissão de escrita no seu usuário.");
  }
  if (texto.includes("field required") || texto.includes("obrigatório")) {
    return t("Preencha os campos indicados acima — eles são de preenchimento obrigatório.");
  }
  return "";
}

/** Nomes amigáveis para os campos mais usados nos formulários. */
const NOMES_CAMPOS = {
  nome: t("Nome"), email: t("E-mail"), senha: t("Senha"), papel: t("Perfil"),
  patrimonio: t("Patrimônio"), numero_serie: t("Nº de série"), modelo: t("Modelo"), marca: t("Marca"),
  categoria_id: t("Categoria"), fornecedor_id: t("Fornecedor"), localizacao_id: t("Localização"),
  departamento_id: t("Departamento"), data_garantia: t("Garantia"), data_aquisicao: t("Data de aquisição"),
  valor: t("Valor"), foto_id: t("Foto"), observacoes: t("Observações"), status: t("Status"), dominio: t("Inventário"),
  sku: "SKU", unidade: t("Unidade"), estoque_minimo: t("Estoque mínimo"), preco_unitario: t("Preço unitário"),
  tipo_item: t("Tipo de item"), tipo: t("Tipo"), tipo_impressao: t("Tipo de impressão"), conectividade: t("Conectividade"),
  hostname: "Hostname", ip: "IP", mac_address: "MAC", so: t("Sistema operacional"), ram_gb: "RAM",
  armazenamento_gb: t("Armazenamento"), contador_paginas: t("Contador de páginas"), driver: "Driver",
  ativo_id: t("Ativo"), produto_id: t("Produto"), quantidade: t("Quantidade"), custo: t("Custo"), tecnico: t("Técnico"),
  descricao: t("Descrição"), fornecedor: t("Fornecedor"), largura_mm: t("Largura"), altura_mm: t("Altura"),
  dpi: "DPI", formato: t("Formato"), printer: t("Impressora"), copies: t("Cópias"),
  compartilhamento: t("Compartilhamento"), agente_url: t("URL do agente"), fila_cups: t("Fila do CUPS"),
  ldap_servidor: t("Servidor do AD"), ldap_porta: t("Porta"), ldap_base_dn: "Base DN",
  ldap_bind_dn: t("Conta de serviço"), ldap_filtro_usuario: t("Filtro de usuário"),
  ldap_grupo_acesso: t("Grupo de acesso"), ldap_grupo_admin: t("Grupo de administradores"),
  permissoes: t("Permissões"), codigo: t("Código"), payload: "Payload", ativo_ids: t("Ativos selecionados"),
  confirmacao: t("Confirmação"), arquivo: t("Arquivo"), titulo: t("Título"), rodape: t("Rodapé"),
  qr_tamanho_mm: t("Tamanho do QR"), qr_ecc: t("Correção de erro"), alinhamento: t("Alinhamento"),
  fonte_mm: t("Tamanho da fonte"), margem_mm: t("Margem"), campos: t("Campos exibidos"),
  impressora: t("Impressora"), smartphone: t("Smartphone"), infra: t("Infraestrutura"), imei1: t("IMEI 1"), imei2: t("IMEI 2"), ti: "TI", suprimentos: t("Suprimentos"), usuario: t("Usuário"),
};

/** Traduções das mensagens do Pydantic/FastAPI. */
const TRADUCOES = [
  [/^field required$/i, t("campo obrigatório")],
  [/^input should be a valid string$/i, t("deve ser um texto")],
  [/^input should be a valid integer[,.]?.*/i, t("deve ser um número inteiro")],
  [/^input should be a valid number[,.]?.*/i, t("deve ser um número")],
  [/^input should be a valid boolean[,.]?.*/i, t("deve ser sim ou não")],
  [/^input should be a valid date$/i, t("deve ser uma data válida")],
  [/^input should be a valid datetime[,.]?.*/i, t("deve ser uma data e hora válidas")],
  [/^input should be a valid email address.*/i, t("deve ser um e-mail válido")],
  [/^extra inputs are not permitted$/i, t("campo não reconhecido")],
  [/^input should be '(.+)'$/i, (m) => t("deve ser um destes valores: {valores}", { valores: m[1].replace(/'/g, "") })],
  [/^string should have at least (\d+) character/i, (m) => t("precisa ter pelo menos {valor} caractere(s)", { valor: m[1] })],
  [/^string should have at most (\d+) character/i, (m) => t("pode ter no máximo {valor} caractere(s)", { valor: m[1] })],
  [/^input should be greater than or equal to (\d+)/i, (m) => t("deve ser maior ou igual a {valor}", { valor: m[1] })],
  [/^input should be less than or equal to (\d+)/i, (m) => t("deve ser menor ou igual a {valor}", { valor: m[1] })],
  [/^input should be greater than (\d+)/i, (m) => t("deve ser maior que {valor}", { valor: m[1] })],
  [/^input should be less than (\d+)/i, (m) => t("deve ser menor que {valor}", { valor: m[1] })],
  [/^list should have at least (\d+) item/i, (m) => t("selecione pelo menos {valor} item(ns)", { valor: m[1] })],
  [/^list should have at most (\d+) item/i, (m) => t("selecione no máximo {valor} item(ns)", { valor: m[1] })],
  [/^value error, (.+)$/i, (m) => tServidor(m[1])],
  [/^assertion failed, (.+)$/i, (m) => tServidor(m[1])],
  [/^input is not a valid (.*)$/i, (m) => t("não é um valor válido de {valor}", { valor: m[1] })],
];

/** Aplica a tradução; se não houver padrão conhecido, devolve o texto original. */
function traduzir(mensagem) {
  const texto = String(mensagem || "").trim();
  for (const [padrao, destino] of TRADUCOES) {
    const casado = texto.match(padrao);
    if (casado) return typeof destino === "function" ? destino(casado) : destino;
  }
  return texto;
}

/** Converte `["body","impressora","ip"]` em `Impressora › IP`. */
function nomeDoCampo(loc) {
  if (!Array.isArray(loc) || !loc.length) return "";
  const partes = loc.filter((p) => !["body", "query", "path", "header"].includes(String(p)));
  if (!partes.length) return t("Requisição");
  return partes
    .map((p) => (typeof p === "number" ? `[${p}]` : (NOMES_CAMPOS[String(p)] || String(p))))
    .join(" › ")
    .replace(/ › \[/g, "[");
}

/**
 * Transforma o `detail` da API numa mensagem legível.
 * @param {unknown} detail - valor de `detail` devolvido pela API
 * @param {number} [status] - código HTTP (usado no fallback)
 * @returns {string}
 */
export function mensagemErro(detail, status) {
  // 1) String simples (HTTPException).
  if (typeof detail === "string" && detail.trim()) return tServidor(detail.trim());

  // 2) Lista de erros de validação (422).
  if (Array.isArray(detail)) {
    const partes = detail.map((item) => {
      if (typeof item === "string") return tServidor(item);
      if (item && typeof item === "object") {
        const campo = nomeDoCampo(item.loc);
        const msg = traduzir(String(item.msg ?? item.message ?? ""));
        return campo ? `${campo}: ${msg}` : msg;
      }
      return String(item);
    }).filter(Boolean);
    if (partes.length) return partes.join(" · ");
  }

  // 3) Objeto com msg/detail.
  if (detail && typeof detail === "object") {
    if (typeof detail.msg === "string") return traduzir(detail.msg);
    if (typeof detail.detail === "string") return tServidor(detail.detail);
    try {
      const texto = JSON.stringify(detail);
      if (texto && texto !== "{}") return texto;
    } catch { /* segue para o fallback */ }
  }

  // 4) Fallback por código HTTP.
  const porStatus = {
    400: t("Requisição inválida."),
    401: t("Sessão expirada. Entre novamente."),
    403: t("Seu usuário não tem permissão para esta ação."),
    404: t("Registro não encontrado."),
    409: t("Já existe um registro com esses dados."),
    422: t("Verifique os campos destacados — há informação inválida ou faltando."),
    429: t("Muitas tentativas. Aguarde um instante."),
    500: t("Erro interno no servidor. Confira o log do servidor."),
    503: t("Serviço indisponível no momento."),
  };
  return porStatus[status ?? 0] || (status ? t("Não foi possível concluir a operação (HTTP {status}).", { status }) : t("Não foi possível concluir a operação."));
}

/**
 * Monta um Error legível a partir de uma resposta crua (uploads com FormData,
 * que não passam pelo `api.js`).
 * @param {number} status
 * @param {unknown} corpo - corpo já convertido (objeto) ou null
 * @returns {Error & {status?: number, detail?: unknown, campos?: Array}}
 */
export function erroDeResposta(status, corpo) {
  const detalhe = corpo && typeof corpo === "object" && "detail" in corpo ? corpo.detail : corpo;
  const erro = new Error(mensagemErro(detalhe, status));
  erro.status = status;
  erro.detail = detalhe;
  erro.campos = camposComErro(detalhe);
  return erro;
}

/**
 * Extrai a lista de campos com problema (para destacar no formulário).
 * @param {unknown} detail
 * @returns {Array<{campo: string, mensagem: string, original: string}>}
 */
export function camposComErro(detail) {
  if (!Array.isArray(detail)) return [];
  return detail
    .filter((i) => i && typeof i === "object" && Array.isArray(i.loc))
    .map((i) => {
      const partes = i.loc.filter((p) => !["body", "query", "path"].includes(String(p)));
      return { campo: partes.map(String).join("."), mensagem: traduzir(String(i.msg ?? "")), original: String(i.msg ?? "") };
    });
}
