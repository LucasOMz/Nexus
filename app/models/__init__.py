"""Exporta todos os modelos e a Base para o SQLAlchemy."""
from app.models.acesso import (
    AcessoUsuario,
    AjusteAcessoUsuario,
    GrupoAcesso,
    PerfilAcesso,
    UsuarioGrupoAcesso,
)
from app.models.agente import (
    CodigoInstalacao,
    DesafioAgente,
    DispositivoAgente,
    EquipamentoPendente,
    SessaoAgente,
    TokenAgente,
)
from app.models.aviso import AvisoUsuario
from app.models.base import Base, BaseModel, CreatedAtModel, sa_enum
from app.models.chat_ia import ChatInventarioMensagem
from app.models.contagem import Contagem, ContagemItem, ResultadoItem, StatusContagem
from app.models.contrato import Contrato
from app.models.core import (
    Anexo,
    Ativo,
    CampoExtra,
    Categoria,
    ConfiguracaoSistema,
    Departamento,
    DispositivoImpressao,
    FiltroSalvo,
    Fornecedor,
    Imagem,
    Localizacao,
    LogAuditoria,
    Manutencao,
    Movimentacao,
    Planta,
    PlantaLocalidade,
    Produto,
    QRZerado,
    ReporteErro,
    TemplateEtiqueta,
    Termo,
    Transferencia,
    Usuario,
)
from app.models.descarte import ItemDescarte, LoteDescarte
from app.models.desligamento import Desligamento, DesligamentoItem
from app.models.emprestimo import (
    ChecklistItem,
    Emprestimo,
    EmprestimoItem,
    MomentoChecklist,
)
from app.models.emprestimo import SituacaoEmprestimo as SituacaoEmprestimoCiclo
from app.models.enums import (
    Conectividade,
    Dominio,
    PapelUsuario,
    StatusAtivo,
    StatusManut,
    TipoImpressao,
    TipoItem,
    TipoMov,
    TipoSuprimento,
)
from app.models.funcionario import Funcionario, OuFuncionarios, SincronizacaoFuncionarios
from app.models.historico_inventario import HistoricoInventario
from app.models.impressora import AtivoImpressora, LeituraContador, SuprimentoImpressora
from app.models.integracao import ChamadoIntegracao, CredencialIntegracao
from app.models.kanban import (
    Atividade,
    AtividadeItem,
    AtividadeResponsavel,
    Bucket,
)
from app.models.link_tv import LinkTV
from app.models.mapa import MapaProjeto
from app.models.notificacao import (
    AvisoEmail,
    ConfiguracaoSMTP,
    EmailEnviado,
    PreferenciaNotificacao,
    TemplateNotificacao,
)
from app.models.sessao import SessaoUsuario
from app.models.infraestrutura import AchadoInfra, AtivoInfra, DescobertaInfra, PortaInfra
from app.models.smartphone import AtivoSmartphone, LinhaMovel
from app.models.software import (
    AtribuicaoLicenca,
    Licenca,
    Software,
    SoftwareInstalado,
)
from app.models.termo_entrega import EntregaTermo, ModeloTermoEntrega
from app.models.ti import AtivoTI
from app.models.usuario_ativo import UsuarioDoAtivo

__all__ = [
    "AchadoInfra",
    "AtivoInfra",
    "AtivoSmartphone",
    "DescobertaInfra",
    "PortaInfra",
    "LinhaMovel",
    "ChamadoIntegracao",
    "CredencialIntegracao",
    "AcessoUsuario",
    "AjusteAcessoUsuario",
    "GrupoAcesso",
    "PerfilAcesso",
    "UsuarioGrupoAcesso",
    "Anexo",
    "Ativo",
    "AtivoImpressora",
    "AtivoTI",
    "AtribuicaoLicenca",
    "Base",
    "BaseModel",
    "Categoria",
    "ChatInventarioMensagem",
    "CodigoInstalacao",
    "EquipamentoPendente",
    "TokenAgente",
    "DispositivoAgente",
    "DesafioAgente",
    "SessaoAgente",
    "Conectividade",
    "ConfiguracaoSistema",
    "ConfiguracaoSMTP",
    "AvisoEmail",
    "EmailEnviado",
    "PreferenciaNotificacao",
    "TemplateNotificacao",
    "AvisoUsuario",
    "ChecklistItem",
    "ItemDescarte",
    "LoteDescarte",
    "Emprestimo",
    "EmprestimoItem",
    "MomentoChecklist",
    "SituacaoEmprestimoCiclo",
    "Contagem",
    "ContagemItem",
    "Contrato",
    "CreatedAtModel",
    "CampoExtra",
    "Departamento",
    "DispositivoImpressao",
    "Dominio",
    "FiltroSalvo",
    "Fornecedor",
    "Desligamento",
    "DesligamentoItem",
    "Funcionario",
    "OuFuncionarios",
    "SincronizacaoFuncionarios",
    "HistoricoInventario",
    "Imagem",
    "LeituraContador",
    "MapaProjeto",
    "Licenca",
    "Localizacao",
    "LogAuditoria",
    "Manutencao",
    "Movimentacao",
    "PapelUsuario",
    "Planta",
    "PlantaLocalidade",
    "Produto",
    "ReporteErro",
    "LinkTV",
    "SessaoUsuario",
    "ResultadoItem",
    "StatusContagem",
    "Transferencia",
    "QRZerado",
    "StatusAtivo",
    "StatusManut",
    "Software",
    "SoftwareInstalado",
    "SuprimentoImpressora",
    "TemplateEtiqueta",
    "Termo",
    "EntregaTermo",
    "ModeloTermoEntrega",
    "TipoImpressao",
    "TipoItem",
    "TipoMov",
    "TipoSuprimento",
    "Usuario",
    "UsuarioDoAtivo",
    "Atividade",
    "AtividadeItem",
    "AtividadeResponsavel",
    "Bucket",
    "sa_enum",
]
