/**
 * Onde cada módulo fica: dentro dos inventários ou na parte geral.
 *
 * O menu tem dois níveis. Na tela inicial ele mostra os inventários e o que é
 * da empresa toda (Relatórios, Financeiro, Desligamentos…). Dentro de um
 * inventário, mostra só o que pertence a ele, e as telas vêm filtradas.
 *
 * @module niveis
 */
import { state } from "./state.js";
import { t } from "./idioma.js";

/** O menu de cada inventário, na ordem em que aparece. */
const COMUNS = ["produtos", "manutencoes", "emprestimos", "movimentacoes", "contagens", "mapa"];
const MENU = {
  ti: ["ativos", "software", ...COMUNS],
  impressora: ["ativos", "monitor", ...COMUNS],
  smartphone: ["ativos", "linhas", ...COMUNS],
  infra: ["ativos", "racks", "rede", ...COMUNS],
};
/** Módulos de um inventário só. */
const FIXOS = { software: "ti", monitor: "impressora", linhas: "smartphone", racks: "infra", rede: "infra" };
/** Abrem dos dois jeitos: com tudo junto ou só com um inventário. */
const NOS_DOIS = ["manutencoes", "emprestimos", "scanner"];
const DE_INVENTARIO = ["ativos", ...COMUNS, ...Object.keys(FIXOS)].filter(m => !NOS_DOIS.includes(m));

export const ehDeInventario = (modulo) => modulo === "inventario" || DE_INVENTARIO.includes(modulo);
export const ficaNosDois = (modulo) => NOS_DOIS.includes(modulo);

/** Os inventários da conta que têm este módulo. */
export function inventariosDoModulo(modulo) {
  const permitidos = state.inventariosPermitidos();
  // Quem tem o módulo liberado, mas não o inventário dele, continua conseguindo abri-lo.
  return FIXOS[modulo] && permitidos.includes(FIXOS[modulo]) ? [FIXOS[modulo]] : permitidos;
}

export function modulosDoInventario(dominio = state.dominio) {
  const soltos = Object.keys(FIXOS).filter(m => !MENU[dominio]?.includes(m) && inventariosDoModulo(m).includes(dominio));
  return [...(MENU[dominio] || COMUNS), ...soltos].filter(m => state.podeModulo(m));
}

/** Os grupos da parte geral, no menu e no painel "Todos os módulos". */
export const GRUPOS_GERAIS = [
  [t("Dia a dia"), ["desligamentos", "manutencoes", "emprestimos", "scanner", "calendario", "kanban", "descarte", "rh"]],
  [t("Gestão"), ["relatorios", "financeiro", "contratos", "auditoria"]],
  [t("Sistema e conta"), ["admin", "cadastros", "impressao", "avisos", "seguranca", "reporte"]],
];

export const modulosDeInventario = () => DE_INVENTARIO.filter(m => state.podeModulo(m));

/** A tela que abre depois do login: quem só tem um inventário entra direto nele. */
export function telaDeEntrada() {
  const permitidos = state.inventariosPermitidos();
  return permitidos.length === 1 && modulosDeInventario().length ? "inventario" : "home";
}
