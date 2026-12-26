/**
 * Contexto de UI injetado pelo shell (app.js) e consumido pelas views.
 * Evita import circular entre app.js e os módulos de view.
 * @module context
 */
export const ctx = {
  /** Define o título da página. */
  setTitle: () => {},
  /** Mostra/oculta o FAB estendido ({label, icon, onClick} ou null). */
  setFab: () => {},
  /** Navega para uma rota (#/rota). */
  navigate: () => {},
  /** Liga/desliga o shell (topbar + rail + bottom nav). */
  setChrome: () => {},
  /** Abre o sistema depois do login, sem recarregar a página. */
  entrar: async () => {},
  /** Entra num inventário, já na tela pedida: `(dominio, rota)`. */
  abrirNoInventario: () => {},
  /** Abre um módulo; o que é de inventário pergunta em qual. */
  abrirModulo: () => {},
  /** O nome e o ícone de cada módulo: `{chave: {rotulo, icone}}`. */
  modulos: {},
  /** Volta à tela inicial. */
  goHome: () => {},
  /** Re-renderiza a rota atual. */
  rerender: () => {},
  /** Atualiza a disponibilidade do assistente após salvar uma permissão. */
  atualizarChat: () => {},
  /** Libera recursos da tela antes de navegar ou atualizar o escopo. */
  limpar: () => {},
};
