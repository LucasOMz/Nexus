/**
 * Os nomes que o montador de blocos mostra: assuntos, campos, valores e
 * comparações. O servidor manda só as chaves; aqui elas viram texto no idioma da conta.
 *
 * @module montador_nomes
 */
import { t } from "./idioma.js";
import { ROTULO_INVENTARIO } from "./state.js";
import { STATUS_LABEL } from "./ui.js";

export const ASSUNTOS = {
  equipamentos: [t("Equipamentos"), "ativos"], manutencoes: [t("Manutenções"), "manutencoes"], emprestimos: [t("Empréstimos"), "loan"],
  movimentacoes: [t("Movimentações"), "alternar"], transferencias: [t("Transferências entre plantas"), "transferir"],
  niveis_toner: [t("Toner das impressoras"), "printerMonitor"], leituras_contador: [t("Páginas impressas"), "print"],
  consumiveis: [t("Consumíveis"), "produtos"], linhas: [t("Linhas de celular"), "chip"], licencas: [t("Licenças de software"), "certificado"],
  softwares_instalados: [t("Programas instalados"), "software"], contratos: [t("Contratos"), "contract"],
  contagens: [t("Contagens"), "contagens"], descartes: [t("Descartes"), "trash"],
};

const CAMPOS = {
  patrimonio: t("Patrimônio"), numero_serie: t("Número de série"), hostname: t("Nome na rede"), inventario: t("Inventário"), categoria: t("Categoria"),
  tipo_equipamento: t("Tipo de equipamento"), marca: t("Marca"), modelo: t("Modelo"), situacao: t("Situação"), status: t("Situação"), planta: t("Planta"),
  departamento: t("Departamento"), local: t("Local"), com_quem: t("Com quem está"), fornecedor: t("Fornecedor"), forma_aquisicao: t("Comprado ou locado"),
  aquisicao: t("Data da compra"), garantia: t("Fim da garantia"), idade_anos: t("Idade em anos"), valor: t("Valor"), cadastrado_em: t("Data do cadastro"),
  conferido_em: t("Última conferência"), manutencoes: t("Quantas manutenções teve"), sistema: t("Sistema"), memoria_gb: t("Memória (GB)"),
  armazenamento_gb: t("Tamanho do disco (GB)"), disco_uso: t("Disco usado (%)"), bateria: t("Saúde da bateria (%)"), comunicou_em: t("Última comunicação"),
  ordem: t("Ordem de serviço"), em_aberto: t("Está em aberto"), descricao: t("Defeito"), tecnico: t("Técnico"), custo: t("Custo"), orcamento: t("Orçamento"),
  orcamento_status: t("Situação do orçamento"), em_garantia: t("Em garantia"), aberta_em: t("Data da abertura"), concluida_em: t("Data da conclusão"),
  dias: t("Dias parado"), pessoa: t("Pessoa"), finalidade: t("Finalidade"), atrasado: t("Está atrasado"), tem_avaria: t("Voltou com avaria"),
  reservado_em: t("Data da reserva"), retirado_em: t("Data da retirada"), devolucao_prevista: t("Devolução prevista"), devolvido_em: t("Data da devolução"),
  tipo: t("Tipo"), quantidade: t("Quantidade"), data: t("Data"), consumivel: t("Consumível"), sku: t("Código"), destinatario: t("Para quem foi"),
  registrado_por: t("Registrado por"), origem: t("Origem"), destino: t("Destino"), observacoes: t("Observações"), planta_origem: t("Planta de origem"),
  planta_destino: t("Planta de destino"), motivo: t("Motivo"), solicitado_por: t("Pedido por"), solicitada_em: t("Data do pedido"), enviada_em: t("Data do envio"),
  recebida_em: t("Data do recebimento"), com_avaria: t("Chegou com avaria"), percentual: t("Quanto resta (%)"), suprimento: t("Suprimento"),
  tipo_suprimento: t("Tipo de suprimento"), cor: t("Cor"), contador: t("Contador"), paginas_impressas: t("Páginas impressas"), lido_em: t("Data da leitura"),
  saldo: t("Em estoque"), estoque_minimo: t("Estoque mínimo"), abaixo_do_minimo: t("Abaixo do mínimo"), preco: t("Preço"), valor_em_estoque: t("Valor em estoque"),
  numero: t("Número"), operadora: t("Operadora"), plano: t("Plano"), chip_final: t("Final do chip"), valor_mensal: t("Valor por mês"), desde: t("No aparelho desde"),
  aparelho: t("Aparelho"), programa: t("Programa"), fabricante: t("Fabricante"), metrica: t("Contada por"), compradas: t("Licenças compradas"), em_uso: t("Em uso"),
  livres: t("Livres"), validade: t("Validade"), comprada_em: t("Data da compra"), numero_pedido: t("Número do pedido"), versao: t("Versão"),
  coletado_em: t("Última coleta"), proibido: t("Programa proibido"), obrigatorio: t("Programa obrigatório"), inicio: t("Início"), fim: t("Fim"),
  valor_total: t("Valor total"), dia_vencimento: t("Dia do vencimento"), vigente: t("Está valendo"), equipamentos: t("Equipamentos"), nome: t("Nome"),
  finalizada_em: t("Data da finalização"), agendada_para: t("Agendada para"), esperados: t("Esperados"), conferidos: t("Conferidos"), baixados: t("Baixados"),
  aberta_por: t("Aberta por"), destinador: t("Para onde foi"), peso_kg: t("Peso (kg)"), emitido_em: t("Data da emissão"), criado_em: t("Data do cadastro"),
};

const VALORES = {
  aberta: t("Aberta"), em_andamento: t("Em andamento"), concluida: t("Concluída"), cancelada: t("Cancelada"), pendente: t("Pendente"), aprovado: t("Aprovado"),
  recusado: t("Recusado"), retirado: t("Retirado"), devolvido: t("Devolvido"), vistoriado: t("Vistoriado"), cancelado: t("Cancelado"), entrada: t("Entrada"),
  saida: t("Saída"), transferencia: t("Transferência"), atribuicao: t("Entrega"), devolucao: t("Devolução"), baixa: t("Baixa"),
  aguardando_destino: t("Esperando quem recebe"), aguardando_admin: t("Esperando o administrador"), aprovada: t("Aprovada"), transferida_direta: t("Transferida direto"),
  em_transito: t("A caminho"), recebida: t("Recebida"), recusada: t("Recusada"), toner: t("Toner"), tinta: t("Tinta"), "coletor de resíduos": t("Coletor de resíduos"),
  "peça": t("Peça"), preto: t("Preto"), ciano: t("Ciano"), magenta: t("Magenta"), amarelo: t("Amarelo"), sem_uso: t("Sem uso"), perpetua: t("Perpétua"),
  assinatura: t("Assinatura"), oem: "OEM", volume: t("Volume"), open_source: t("Código aberto"), trial: t("Teste"), ativa: t("Ativa"), suspensa: t("Suspensa"),
  expirada: t("Vencida"), dispositivo: t("Equipamento"), usuario: t("Pessoa"), locacao: t("Locação"), comodato: t("Comodato"), compra: t("Compra"),
  em_contagem: t("Em contagem"), finalizada: t("Finalizada"), rascunho: t("Rascunho"), emitido: t("Emitido"), sucata: t("Sucata"), doacao: t("Doação"),
  venda: t("Venda"), perda: t("Perda"), comprado: t("Comprado"), locado: t("Locado"), sim: t("Sim"), nao: t("Não"),
  notebook: t("Notebook"), desktop: t("Desktop"), computador: t("Computador"), raspberry: "Raspberry", celular: t("Celular"), tablet: t("Tablet"), outro: t("Outro"),
  switch: t("Switch"), roteador: t("Roteador"), firewall: t("Firewall"), access_point: t("Access point"), servidor: t("Servidor"), storage: t("Storage"), nobreak: t("Nobreak"),
  pdu: t("Régua de energia"), camera: t("Câmera"), gravador: t("Gravador"), patch_panel: t("Patch panel"), rack: t("Rack"),
  ...STATUS_LABEL, ...ROTULO_INVENTARIO,
};
// A mesma palavra guardada, com outro sentido, conforme o campo.
const POR_CAMPO = { "tipo_equipamento.impressora": t("Impressora"), "tipo_equipamento.smartphone": t("Celular"), "situacao.reservado": t("Reservado") };

export const OPERADORES = {
  igual: t("é"), diferente: t("não é"), contem: t("contém"), maior_que: t("é maior que"), menor_que: t("é menor que"),
  proximos: t("nos próximos (dias)"), ultimos: t("nos últimos (dias)"), ha_mais_de: t("há mais de (dias) ou nunca"), passou: t("já passou"),
  este_mes: t("neste mês"), este_ano: t("neste ano"), sim: t("sim"), nao: t("não"), vazio: t("está vazio"), preenchido: t("está preenchido"),
};
export const COM_NUMERO = new Set(["maior_que", "menor_que", "proximos", "ultimos", "ha_mais_de"]);

export const DINHEIRO = new Set(["valor", "custo", "orcamento", "preco", "valor_em_estoque", "valor_mensal", "valor_total"]);
export const PORCENTO = new Set(["percentual", "disco_uso", "bateria"]);

export const nomeDoAssunto = (assunto) => ASSUNTOS[assunto]?.[0] || assunto;
export const nomeDoCampo = (campo) => CAMPOS[campo] || campo;
/** `tipo`: o do campo. O que a pessoa escreveu no cadastro aparece como está. */
export function nomeDoValor(campo, valor, tipo) {
  if (valor == null || valor === "") return t("Não informado");
  if (tipo === "texto" && campo !== "tipo_equipamento") return String(valor);
  return POR_CAMPO[`${campo}.${valor}`] || VALORES[valor] || String(valor);
}
