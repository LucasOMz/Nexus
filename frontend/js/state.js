/**
 * Estado global da aplicação, persistido em localStorage.
 * O inventário selecionado é refletido em `data-dominio` (cores) e na URL.
 * @module state
 */
import { t } from "./idioma.js";

const LS = {
  access: "gp_access",
  refresh: "gp_refresh",
  user: "gp_user",
  atividade: "gp_atividade",
  dominio: "gp_dominio",
  theme: "gp_theme",
  paleta: "gp_paleta",
  fundo: "gp_fundo",
  estilo: "gp_estilo",
  opaco: "gp_vidro_opaco",
};
// Por aba do navegador: uma aba pode estar em Impressoras e outra na tela inicial.
const CHAVE_GERAL = "nexus.nivel";

function readJSON(key) {
  try { return JSON.parse(localStorage.getItem(key) || "null"); } catch { return null; }
}

function identificarSessao(token) {
  if (!token) return null;
  try {
    const payload = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    return JSON.parse(atob(payload)).sid || null;
  } catch {
    return null;
  }
}

export const ROTULO_INVENTARIO = {
  ti: t("Computadores"),
  impressora: t("Impressoras"),
  smartphone: t("Smartphones"),
  infra: t("Infraestrutura"),
};
export const ICONE_INVENTARIO = { ti: "ativos", impressora: "print", smartphone: "celular", infra: "server" };
const INVENTARIO_NA_FRASE = {
  ti: t("inventário de computadores"),
  impressora: t("inventário de impressoras"),
  smartphone: t("inventário de smartphones"),
  infra: t("inventário de infraestrutura"),
};
/** Como cada inventário chama os seus itens, no menu, nos títulos e nos botões. */
const ITENS = {
  ti: { lista: t("Equipamentos"), novo: t("Novo equipamento"), icone: "ativos" },
  impressora: { lista: t("Impressoras"), novo: t("Nova impressora"), icone: "print" },
  smartphone: { lista: t("Aparelhos"), novo: t("Novo smartphone"), icone: "celular" },
  infra: { lista: t("Equipamentos"), novo: t("Novo equipamento"), icone: "server" },
};

export const state = {
  access: localStorage.getItem(LS.access),
  refresh: localStorage.getItem(LS.refresh),
  user: readJSON(LS.user),
  acaoRequerida: localStorage.getItem("nexus.primeiroAcesso"),
  dominio: localStorage.getItem(LS.dominio) || "ti",
  /** Fora dos inventários (tela inicial, Relatórios, Financeiro…)? */
  geral: sessionStorage.getItem(CHAVE_GERAL) !== "inventario",
  /** O inventário marcado nos filtros das telas gerais; nulo mostra todos. */
  filtroGeral: null,
  paleta: localStorage.getItem(LS.paleta) || "nexus",
  fundo: localStorage.getItem(LS.fundo) || "verde",
  estilo: localStorage.getItem(LS.estilo) || "padrao",
  /** Vidro sem transparência. Vale só neste computador, por causa do desempenho. */
  vidroOpaco: localStorage.getItem(LS.opaco) === "1",
  theme: localStorage.getItem(LS.theme) || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"),

  /** Persiste tokens e usuário após login/refresh. */
  setAuth({ access_token, refresh_token, user, acao_requerida }) {
    const novaSessao = Boolean(refresh_token) && this.sessaoId !== identificarSessao(access_token);
    if (novaSessao || this.user?.id !== user?.id) this.definirPlantasAcesso([]);
    this.access = access_token;
    this.refresh = refresh_token || null;
    this.user = user;
    this.acaoRequerida = acao_requerida || null;

    // Restaura a planta escolhida no topo. Sem isto, cada recarga voltaria
    // para "todas as plantas" e o administrador teria de escolher de novo.
    try {
      const salva = localStorage.getItem("nexus.planta.ativa");
      if (salva !== null) {
        this._plantaAtiva = salva === "" ? null : Number(salva);
      }
    } catch (e) { /* modo privado pode bloquear */ }

    localStorage.setItem(LS.access, access_token);
    if (this.refresh) localStorage.setItem(LS.refresh, this.refresh);
    else localStorage.removeItem(LS.refresh);
    if (this.acaoRequerida) localStorage.setItem("nexus.primeiroAcesso", this.acaoRequerida);
    else localStorage.removeItem("nexus.primeiroAcesso");
    localStorage.setItem(LS.user, JSON.stringify(user));
    if (novaSessao) this.marcarAtividade(Date.now());
    // O tema vem na conta: aplicar aqui faz a tela abrir no tema da pessoa,
    // inclusive num computador onde ela nunca entrou.
    //
    // `salvar=false` porque este tema VEIO do servidor — regravá-lo seria
    // escrita inútil a cada login.
    if (user?.tema) this.setTheme(user.tema, false);
    if (user?.paleta) this.setPaleta(user.paleta, false);
    if (user?.fundo) this.setFundo(user.fundo, false);
    // Sem escolha na conta vale o padrão: num computador dividido, quem entra
    // não herda o vidro de quem saiu.
    if (user) this.setEstilo(user.estilo || "padrao", false);
  },

  /** Atualiza apenas os dados do usuário (permissões recarregadas). */
  setUser(user) {
    this.user = user;
    localStorage.setItem(LS.user, JSON.stringify(user));
  },

  sincronizarSessao() {
    const user = readJSON(LS.user);
    const refresh = localStorage.getItem(LS.refresh);
    const access = localStorage.getItem(LS.access);
    if (!user || user.id !== this.user?.id || !access || !refresh || refresh === this.refresh
        || identificarSessao(access) !== this.sessaoId) return false;
    this.user = user;
    this.access = access;
    this.refresh = refresh;
    return true;
  },

  get sessaoId() { return identificarSessao(this.access); },

  mesmaSessao(access) {
    return Boolean(this.access && access) && (this.access === access
      || Boolean(this.sessaoId && identificarSessao(access) === this.sessaoId));
  },

  get sessaoCompartilhada() {
    return this.mesmaSessao(localStorage.getItem(LS.access));
  },

  get ultimaAtividade() {
    const atividade = readJSON(LS.atividade);
    return atividade?.sid === this.sessaoId && Number.isFinite(atividade?.momento) ? atividade.momento : 0;
  },

  marcarAtividade(momento) {
    if (this.sessaoId) localStorage.setItem(LS.atividade, JSON.stringify({ sid: this.sessaoId, momento }));
  },

  definirNivel(geral) {
    this.geral = geral;
    sessionStorage.setItem(CHAVE_GERAL, geral ? "geral" : "inventario");
    this.applyDominio();
  },

  /** O inventário a pedir ao servidor. Indefinido: todos os que a conta pode ver. */
  get dominioConsulta() { return this.geral ? this.filtroGeral || undefined : this.dominio; },
  itensDe(dominio) { return ITENS[dominio] || ITENS.ti; },
  get itens() { return this.itensDe(this.dominio); },

  /** Define o inventário ativo (sem reload). */
  setDominio(d) {
    this.dominio = d;
    localStorage.setItem(LS.dominio, d);
    this.applyDominio();
  },

  setTheme(tema, salvar = true) {
    this.theme = tema;
    localStorage.setItem(LS.theme, tema);
    document.documentElement.setAttribute("data-theme", tema);
    // A preferência vai para a CONTA, não só para este navegador: trocar de
    // computador não deveria obrigar a reconfigurar a tela.
    //
    // `salvar=false` é usado ao APLICAR o tema que veio do servidor no login —
    // senão cada entrada regravaria o que já estava gravado.
    if (salvar && this.access) {
      import("./api.js")
        .then(({ api }) => api.put("/auth/preferencias", { tema }))
        .catch(() => { /* preferência é conforto: falhar aqui não trava nada */ });
    }
  },

  applyPaleta() {
    // O atributo existe mesmo quando a paleta é a padrão: sem ele, trocar de
    // verde para o padrão não limparia o estilo anterior.
    document.documentElement.setAttribute("data-paleta", this.paleta || "nexus");
  },

  /**
   * Cor de FUNDO — o TERCEIRO eixo.
   *
   * Independente do destaque de propósito: antes a cor de destaque arrastava
   * o fundo junto, e não dava para ter destaque azul sobre fundo verde.
   */
  setFundo(f, salvar = true) {
    this.fundo = f;
    localStorage.setItem(LS.fundo, f);
    this.applyFundo();
    if (salvar && this.access) {
      import("./api.js")
        .then(({ api }) => api.put("/auth/preferencias", { fundo: f }))
        .catch(() => { /* preferência é conforto: falhar aqui não trava nada */ });
    }
  },

  /** Estilo das superfícies: "padrao" (sólidas) ou "vidro" (translúcidas). */
  setEstilo(e, salvar = true) {
    this.estilo = e;
    localStorage.setItem(LS.estilo, e);
    this.applyEstilo();
    if (salvar && this.access) {
      import("./api.js")
        .then(({ api }) => api.put("/auth/preferencias", { estilo: e }))
        .catch(() => { /* preferência é conforto: falhar aqui não trava nada */ });
    }
  },

  setVidroOpaco(ligado) {
    this.vidroOpaco = ligado;
    localStorage.setItem(LS.opaco, ligado ? "1" : "0");
    this.applyEstilo();
  },

  applyEstilo() {
    const raiz = document.documentElement;
    raiz.setAttribute("data-estilo", this.estilo || "padrao");
    raiz.toggleAttribute("data-vidro-opaco", this.vidroOpaco);
  },

  applyFundo() {
    document.documentElement.setAttribute("data-fundo", this.fundo || "verde");
  },

  /**
   * Cor de destaque — o SEGUNDO eixo visual.
   *
   * Separado do claro/escuro de propósito: são decisões independentes, e
   * juntar as duas num só campo obrigaria a repetir cada cor nos dois modos.
   */
  setPaleta(p, salvar = true) {
    this.paleta = p;
    localStorage.setItem(LS.paleta, p);
    this.applyPaleta();
    if (salvar && this.access) {
      import("./api.js")
        .then(({ api }) => api.put("/auth/preferencias", { paleta: p }))
        .catch(() => { /* preferência é conforto: falhar aqui não trava nada */ });
    }
  },

  applyDominio() {
    document.documentElement.setAttribute("data-dominio", this.geral ? "ti" : this.dominio);
  },

  applyTheme() {
    document.documentElement.setAttribute("data-theme", this.theme);
  },

  logout() {
    const limparCompartilhada = this.sessaoCompartilhada;
    this.access = null;
    this.refresh = null;
    this.user = null;
    this.acaoRequerida = null;
    this.definirPlantasAcesso([]);
    if (limparCompartilhada) {
      localStorage.removeItem(LS.atividade);
      localStorage.removeItem(LS.access);
      localStorage.removeItem(LS.refresh);
      localStorage.removeItem(LS.user);
      localStorage.removeItem("nexus.primeiroAcesso");
    }
  },

  // ------------------------------------------------------------------
  // Permissões (vêm do backend em `permissoes_efetivas`)
  // ------------------------------------------------------------------
  get perms() {
    const base = this.user?.permissoes_efetivas || { inventarios: Object.keys(ROTULO_INVENTARIO), modulos: [], pode_escrever: false, pode_excluir: false };
    return { ...base, ...this.escopoAcesso };
  },

  get plantasAcesso() { return this._plantasAcesso || []; },
  get escopoAcesso() { return this.plantasAcesso.find(planta => planta.id === this.plantaAtiva); },
  /** Na planta em uso, a pessoa vê só os dados básicos dos ativos. */
  get soDadosBasicos() { return !this.isAdmin && Boolean(this.perms.dados_basicos); },
  definirPlantasAcesso(plantas) {
    this._plantasAcesso = plantas;
    if (!plantas.some(planta => planta.id === this._plantaEscolhida)) this._plantaEscolhida = null;
  },
  get isAuthed() { return Boolean(this.access); },
  get isAdmin() { return this.user?.papel === "admin"; },
  /**
   * Administrador, ou conta cadastrada com "Acesso a TODAS as plantas"
   * (planta vazia), em qualquer perfil. Escolhe a planta no seletor do topo
   * ou consolida todas, mas continua com as permissões do próprio perfil.
   */
  get acessaTodasPlantas() { return this.isAdmin || (Boolean(this.user) && this.user.planta_id == null); },
  /**
   * Planta que a tela está mostrando agora.
   *
   * Usa a planta do cadastro por padrão. A administração pode escolher uma
   * planta ou consolidar todas. Quem atua em mais de uma planta escolhe entre
   * as suas.
   */
  get plantaAtiva() {
    if (!this.acessaTodasPlantas) return this._plantaEscolhida ?? this.plantaId;
    const escolhida = this._plantaAtiva;
    if (escolhida !== undefined) return escolhida || null;
    return this.user?.planta_id ?? null;
  },

  set plantaAtiva(valor) {
    if (!this.acessaTodasPlantas) {
      this._plantaEscolhida = this.plantasAcesso.some(planta => planta.id === Number(valor)) ? Number(valor) : null;
      return;
    }
    this._plantaAtiva = valor === null || valor === undefined ? null : Number(valor);
    try {
      localStorage.setItem("nexus.planta.ativa", this._plantaAtiva ?? "");
    } catch (e) { /* modo privado pode bloquear */ }
  },

  /** Id da planta do usuário (null = acesso a todas, caso do administrador). */
  get plantaId() { return this.user?.planta_id ?? null; },
  /** Nível no módulo: 0 não acessa, 1 vê, 2 edita, 3 exclui. */
  nivel(modulo) { return this.isAdmin ? 3 : (this.perms.niveis?.[modulo] || 0); },
  podeEditar(modulo) { return this.nivel(modulo) >= 2; },
  podeApagar(modulo) { return this.nivel(modulo) >= 3; },
  get dominioLabel() { return ROTULO_INVENTARIO[this.dominio] || this.dominio; },
  /** Para o meio de uma frase: "64 equipamentos no inventário de computadores". */
  get dominioNaFrase() { return INVENTARIO_NA_FRASE[this.dominio] || this.dominioLabel; },
  /** O mesmo, para as telas que também mostram todos os inventários juntos. */
  get escopoNaFrase() { return this.dominioConsulta ? INVENTARIO_NA_FRASE[this.dominioConsulta] : t("todos os inventários"); },
  get escopoLabel() { return this.dominioConsulta ? ROTULO_INVENTARIO[this.dominioConsulta] : t("Todos os inventários"); },

  /** Módulos que este usuário pode acessar. */
  modulosPermitidos() {
    if (this.isAdmin) return ["ativos", "mapa", "produtos", "movimentacoes", "manutencoes", "scanner", "relatorios", "cadastros", "impressao", "calendario", "reporte", "kanban"];
    return this.perms.modulos || [];
  },

  /** Inventários que este usuário pode abrir. */
  inventariosPermitidos() {
    if (this.isAdmin) return Object.keys(ROTULO_INVENTARIO);
    const inv = this.perms.inventarios || [];
    return inv.length || this.escopoAcesso ? inv : Object.keys(ROTULO_INVENTARIO);
  },

  podeModulo(modulo) {
    // As linhas de celular fazem parte dos aparelhos: quem abre um abre o outro.
    if (modulo === "linhas") return this.podeInventario("smartphone") && !this.soDadosBasicos && this.podeModulo("ativos");
    // As telas de infraestrutura são outra vista dos mesmos equipamentos.
    if (["racks", "rede"].includes(modulo)) return this.podeInventario("infra") && !this.soDadosBasicos && this.podeModulo("ativos");
    // Os avisos são de cada pessoa: não dependem de permissão.
    return this.isAdmin || modulo === "avisos" || this.modulosPermitidos().includes(modulo);
  },

  /** Conta só do RH: abre direto na tela dela, sem inventário, busca nem atalhos. */
  get soRh() {
    return !this.isAdmin && this.nivel("rh") > 0 && this.modulosPermitidos().every((m) => ["rh", "seguranca", "reporte"].includes(m));
  },

  podeInventario(dominio) {
    return this.inventariosPermitidos().includes(dominio);
  },

  /**
   * Permissão que não é por módulo nem booleana — hoje só
   * licencas.ver_chave.
   *
   * ## Por que a tela precisa saber
   *
   * O botão Revelar aparecia para todo mundo e só falhava depois, com 403.
   * Botão que existe e não funciona é pior que botão ausente: a pessoa
   * clica, leva um erro que não explica nada, e conclui que o sistema está
   * quebrado — em vez de entender que não tem o acesso.
   *
   * A checagem aqui é de CONVENIÊNCIA. Quem manda é o backend: esconder o
   * botão não protege nada, só evita o clique inútil.
   */
  podeExtra(permissao) {
    if (this.isAdmin) return true;
    const efetivas = this.perms;
    const extras = efetivas.permissoes_extra || [];
    return Array.isArray(extras) && extras.includes(permissao);
  },
};
