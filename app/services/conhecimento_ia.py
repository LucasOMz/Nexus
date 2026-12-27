"""Catálogo de navegação usado pelo assistente do Nexus."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TelaNexus = Literal[
    "ativos", "linhas", "produtos", "movimentacoes", "manutencoes", "scanner", "contagens",
    "financeiro", "contratos", "descarte", "software", "emprestimos", "monitor",
    "seguranca", "relatorios", "calendario", "kanban", "mapa", "impressao",
    "cadastros", "reporte", "avisos", "admin", "admin_usuarios", "admin_funcionarios", "admin_plantas", "rh", "desligamentos",
    "admin_ollama", "admin_agente", "admin_backups", "admin_auditoria",
]


class ConsultaTelas(BaseModel):
    model_config = ConfigDict(extra="forbid")
    telas: list[TelaNexus] = Field(min_length=1, max_length=4)


# Rótulo, instrução e aba administrativa quando necessária.
TELAS = {
    "ativos": ("Ativos", "Escolha o inventário: Computadores, Impressoras, Smartphones ou Infraestrutura. Busque por patrimônio, hostname ou número de série. Abra Detalhes para ver a ficha e o inventário coletado."),
    "linhas": ("Linhas", "Em Smartphones, abra Linhas para ver os números e chips da empresa, em que aparelho estão, o custo por mês e as que ninguém está usando. A linha é colocada na ficha do aparelho, em Trocar linha."),
    "produtos": ("Consumíveis", "Busque o consumível pelo nome ou SKU. Use as ações do item para ver o histórico, cadastrar entradas e saídas ou registrar a instalação em um ativo."),
    "movimentacoes": ("Transferências", "Consulte transferências e movimentações. Use os filtros da tela para localizar o registro do equipamento."),
    "manutencoes": ("Manutenções", "Registre e acompanhe ordens de manutenção, do chamado à conclusão com laudo."),
    "scanner": ("Leitura", "Use a câmera ou um leitor para identificar um ativo pela etiqueta QR e abrir suas ações."),
    "contagens": ("Contagens", "Crie uma sessão de inventário, leia as etiquetas dos equipamentos e confira as divergências."),
    "financeiro": ("Financeiro", "Consulte custos, depreciação, garantias e o rateio de ativos por departamento."),
    "contratos": ("Contratos", "Cadastre contratos e vincule os equipamentos cobertos. Acompanhe vigência, locação e valores do contrato."),
    "descarte": ("Descarte de equipamentos", "Cadastre e acompanhe o descarte de equipamentos e emita o certificado."),
    "software": ("Software e licenças", "Consulte os programas coletados no inventário, licenças, atribuições e conformidade."),
    "emprestimos": ("Empréstimos", "Reserve equipamentos, faça a entrega com checklist ou termo e registre a devolução."),
    "rh": ("Recursos Humanos", "Procure a pessoa que vai sair, veja o que está no nome dela, informe a data e solicite a devolução. A TI confere e o comprovante aparece na própria solicitação."),
    "desligamentos": ("Desligamentos", "Veja quem está saindo e o que recolher. Em Conferir, marque o que voltou, o que veio com dano e o que faltou; o equipamento só sai do nome da pessoa depois disso."),
    "monitor": ("Monitor de impressoras", "Selecione a planta e abra a impressora para consultar o contador e os suprimentos. A comunicação e os níveis dependem do SNMP."),
    "seguranca": ("Segurança da conta", "Gerencie a sua verificação em duas etapas e os códigos de recuperação."),
    "relatorios": ("Relatórios", "Abra os indicadores e escolha os filtros. Use os relatórios de parque para conferir os equipamentos e exportar dados."),
    "calendario": ("Calendário", "Acompanhe reservas, entregas e devoluções de empréstimos no calendário."),
    "kanban": ("Atividades da equipe", "Organize as atividades do Kanban em colunas e acompanhe responsáveis e prazos."),
    "mapa": ("Mapa 3D", "Escolha a planta e abra a planta baixa ou a vista 3D para localizar equipamentos. Clique em um equipamento para ver seus detalhes."),
    "impressao": ("Impressão", "Gerencie os dispositivos de impressão da sua planta e faça o teste de impressão de etiquetas."),
    "cadastros": ("Cadastros", "Gerencie departamentos, categorias, localizações e fornecedores usados nos formulários do Nexus."),
    "reporte": ("Reporte de Erro", "Registre um problema com os passos para reproduzi-lo e as evidências disponíveis."),
    "avisos": ("Avisos", "Consulte as notificações recebidas pela sua conta."),
    "admin": ("Administração", "Use os grupos e a busca para abrir a área administrativa que deseja configurar."),
    "admin_usuarios": ("Usuários e permissões", "Em Administração, abra Usuários e permissões. No cadastro da pessoa, escolha a planta e o perfil de cada linha: a lista de acessos se preenche sozinha e pode ser ajustada só para ela. Para atender mais de uma planta, use Adicionar planta. Os modelos ficam na aba Perfis de acesso. Para redefinir o MFA, abra a pessoa e use Redefinir MFA no fim da página.", "usuarios"),
    "admin_funcionarios": ("Funcionários", "Em Administração, abra Funcionários para procurar uma pessoa por nome, login, matrícula ou e-mail e clique no nome para ver os equipamentos que estão com ela, os que já devolveu e os termos. A lista é copiada do AD e não dá acesso ao Nexus. As OUs de cada planta e o horário ficam na aba Sincronização com o AD.", "funcionarios"),
    "admin_plantas": ("Plantas e localidades", "Em Administração, abra Plantas. Edite a unidade para associar os códigos de localidade usados nos hostnames do agente.", "plantas"),
    "admin_ollama": ("Configuração do Ollama", "Informe o endereço do servidor Ollama, teste a conexão, selecione um modelo e salve.", "ollama"),
    "admin_agente": ("Agente Nexus", "Gerencie a instalação do agente, os registros pendentes e as opções de coleta.", "agente"),
    "admin_backups": ("Backups", "Consulte os backups e as opções administrativas de criação ou restauração.", "backups"),
    "admin_auditoria": ("Logs de auditoria", "Use os filtros para conferir as alterações registradas e os responsáveis.", "auditoria"),
}


def link_nexus(tela: str, *, rotulo: str | None = None, consulta: str = "", dominio: str | None = None) -> dict:
    entrada = TELAS[tela]
    modulo = "admin" if tela.startswith("admin") else tela
    sufixo = f"?aba={entrada[2]}" if len(entrada) == 3 else consulta
    if tela == "linhas":
        # Quem abre os aparelhos abre as linhas; a tela só existe em Smartphones.
        return {"rotulo": rotulo or entrada[0], "rota": "#/linhas", "modulo": "ativos", "dominio": "smartphone"}
    return {"rotulo": rotulo or entrada[0], "rota": f"#/{modulo}{sufixo}", "modulo": modulo, "dominio": dominio}


def orientar(consulta: ConsultaTelas, modulos: frozenset[str]) -> dict:
    telas = [(TELAS[tela], link_nexus(tela)) for tela in dict.fromkeys(consulta.telas)]
    disponiveis = [(entrada, link) for entrada, link in telas if link["modulo"] in modulos]
    if not disponiveis:
        return {"tipo": "informacoes", "resumo": "Sua conta não tem acesso às telas pedidas.", "blocos": [], "links": []}
    return {
        "tipo": "informacoes",
        "resumo": f"Abra {disponiveis[0][0][0]} para começar." if len(disponiveis) == 1 else "Encontrei estas telas no Nexus.",
        "blocos": [{"titulo": entrada[0], "linhas": [["Como usar", entrada[1]]]} for entrada, _ in disponiveis],
        "links": [link for _, link in disponiveis],
        "modulos_dados": sorted({link["modulo"] for _, link in disponiveis}),
    }
