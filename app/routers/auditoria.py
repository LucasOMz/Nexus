"""Auditoria — consulta do histórico (administrador e quem tem o módulo).

A tabela `logs_auditoria` é **append-only**: o sistema só grava, nunca altera
nem apaga. Esta tela apenas lê. Cada registro guarda quem fez, o que fez,
quando, de qual IP e o que mudou (diff).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import ConfigDict
from sqlalchemy import String, cast, func, or_, select, true
from sqlalchemy.orm import Session, aliased

from app.core.deps import require_admin, require_module
from app.core.permissoes import acessa_todas_as_plantas, planta_em_uso
from app.database import get_db
from app.models.core import Ativo, LogAuditoria, Usuario
from app.schemas.datas import DatasComFuso

router = APIRouter(prefix="/admin/auditoria", tags=["auditoria"])

_ler = require_module("auditoria")


def _no_alcance(consulta, user: Usuario):
    """O registro não guarda a planta. Quem não vê todas recebe o que foi feito
    pelas pessoas da planta em uso."""
    if acessa_todas_as_plantas(user):
        return consulta
    pessoas = select(Usuario.id).where(Usuario.planta_id == planta_em_uso(user))
    return consulta.filter(LogAuditoria.usuario_id.in_(pessoas))


# Nome amigável de cada ação registrada.
ROTULO_ACAO = {
    "create": "Criou",
    "update": "Alterou",
    "delete": "Excluiu",
    "delete_lote": "Excluiu em lote",
    "agente_pendente_ignorado": "Ignorou máquina na fila",
    "login": "Entrou no sistema",
    "scan": "Leu código",
    "qrcode": "Gerou QR Code",
    "qrcode_batch": "Gerou QR Codes (lote)",
    "gerar_zerados": "Gerou etiquetas em branco",
    "imprimir_zerados": "Imprimiu etiquetas em branco",
    "print": "Imprimiu etiqueta",
    "print_batch": "Imprimiu etiquetas (lote)",
    "print_teste": "Imprimiu teste",
    "status": "Mudou status",
    "atribuir": "Atribuiu ativo",
    "leitura_contador": "Lançou contador",
    "backup": "Gerou backup",
    "excluir_backup": "Excluiu backup",
    "enviar_termo_entrega": "Preparou o envio de termo de entrega",
    "assinar_termo_entrega": "Assinou termo de entrega",
    "restaurar_backup": "Restaurou backup",
    "agendamento_backup": "Alterou o backup automático",
    "backup_agora": "Pediu backup agora",
    "redefinir_mfa": "Redefiniu o MFA de",
    "redefinir_mfa_servidor": "Redefiniu pelo servidor o MFA de",
    "redefinir_senha_servidor": "Redefiniu pelo servidor a senha de",
    "redefinir_acesso_servidor": "Redefiniu pelo servidor a senha e o MFA de",
    "importar_csv": "Importou CSV",
    "provisionar": "Criou usuário (AD)",
    "testar_ldap": "Testou LDAP",
    "testar_login_ldap": "Testou login LDAP",
    "criar_grupo_acesso": "Criou",
    "alterar_grupo_acesso": "Alterou",
    "arquivar_grupo_acesso": "Arquivou",
    "ajustar_acesso_usuario": "Ajustou o acesso de",
    "criar_perfil_acesso": "Criou",
    "alterar_perfil_acesso": "Alterou",
    "excluir_perfil_acesso": "Excluiu",
    "gerar_credencial_integracao": "Criou credencial de integração",
    "revogar_credencial_integracao": "Revogou credencial de integração",
    "vincular_chamado_integracao": "Vinculou chamado ao",
    "agendar_relatorio": "Agendou o envio de relatório",
    "anexo": "Anexou arquivo",
    "aprovar": "Aprovou",
    "aviso_email": "Enviou aviso por e-mail:",
    "aviso_email_falhou": "Não conseguiu avisar por e-mail:",
    "avisos_email": "Alterou os avisos por e-mail:",
    "mensagem_padrao": "Alterou a mensagem padrão dos e-mails:",
    "assinatura_email": "Alterou a assinatura dos e-mails:",
    "ativar_mfa": "Ativou o MFA",
    "desativar_mfa": "Desativou o MFA",
    "cancelar": "Cancelou",
    "certificado_descarte": "Gerou certificado de descarte",
    "cobrar": "Cobrou a devolução",
    "coletar_snmp": "Leu a impressora",
    "coletar_snmp_lote": "Leu as impressoras (lote)",
    "corrigir_local": "Corrigiu o local", "mudar_inventario": "Mudou de inventário",
    "ver_senha_email": "Viu a senha do e-mail do aparelho",
    "colocar_linha": "Colocou linha no aparelho", "tirar_linha": "Tirou a linha do aparelho",
    "criar": "Criou",
    "criar_padrao": "Criou o padrão",
    "desvincular": "Desvinculou",
    "devolucao": "Registrou devolução",
    "devolver": "Registrou devolução",
    "emitir": "Emitiu",
    "emprestimo": "Registrou empréstimo",
    "enviar_resumo": "Enviou resumo",
    "excluir": "Excluiu",
    "excluir_andar": "Excluiu andar",
    "excluir_anexo": "Excluiu anexo",
    "excluir_visao": "Excluiu visão",
    "exercer_compra": "Comprou o item locado",
    "exportar_relatorio": "Exportou relatório",
    "extraviado": "Marcou como extraviado",
    "forcar_reconexao": "Pediu reconexão do agente",
    "impressoras_alertas_configurados": "Alterou os alertas de impressoras",
    "impressoras_politica_coleta": "Alterou a coleta de impressoras",
    "incluir_itens": "Incluiu itens",
    "lembrete_garantia": "Enviou lembrete de garantia",
    "limpar_repetidos": "Limpou repetidos",
    "manutencao_ativar": "Ativou o modo manutenção",
    "manutencao_derrubar": "Encerrou sessões para manutenção",
    "manutencao_desativar": "Desativou o modo manutenção",
    "mapa_salas": "Alterou as salas do mapa",
    "padronizar": "Padronizou o cadastro",
    "politica_agente": "Alterou a política do agente",
    "regra_ad": "Alterou regra do AD",
    "renomear_andar": "Renomeou andar",
    "renovar": "Renovou",
    "reporte_erro": "Reportou erro",
    "reservar": "Reservou",
    "retirar": "Registrou retirada",
    "retirar_item": "Retirou item",
    "salvar_visao": "Salvou visão",
    "sincronizar_ad": "Sincronizou com o AD",
    "solicitar_acao_agente": "Pediu ação ao agente",
    "solicitar_coleta_agente_lote": "Pediu coleta aos agentes (lote)",
    "solicitar_coleta_monitor": "Pediu leitura das impressoras",
    "transferencia_solicitada": "Pediu transferência",
    "transferencia_aprovada": "Aprovou transferência",
    "transferencia_aprovada_destino": "Aprovou transferência (destino)",
    "transferencia_cancelada": "Cancelou transferência",
    "transferencia_direta": "Transferiu sem aprovação",
    "transferencia_enviada": "Enviou transferência",
    "transferencia_recebida": "Recebeu transferência",
    "transferencia_recusada": "Recusou transferência",
    "transferir": "Transferiu",
    "tratar_item": "Tratou os dados do item",
    "trocar_senha": "Trocou a senha",
    "upload": "Enviou arquivo",
    "vincular": "Vinculou",
    "vistoriar": "Vistoriou",
    "solicitar_devolucao": "Pediu a devolução",
    "remarcar_devolucao": "Mudou a data da devolução",
    "cancelar_devolucao": "Cancelou a devolução",
    "conferir_devolucao": "Conferiu a devolução",
    "concluir_devolucao": "Concluiu a devolução",
    "baixar_comprovante": "Baixou o comprovante",
}

ROTULO_ENTIDADE = {
    "ativo": "Ativo",
    "ativos": "Ativos",
    "usuario": "Usuário",
    "qr_zerado": "Etiqueta em branco",
    "equipamento_pendente": "Máquina na fila do agente",
    "dispositivo_impressao": "Dispositivo de impressão",
    "template_etiqueta": "Template de etiqueta",
    "configuracao": "Configuração",
    "sistema": "Sistema",
    "modelo_termo_entrega": "Modelo de termo de entrega",
    "suprimento": "Suprimento",
    "produto": "Produto",
    "movimentacao": "Movimentação",
    "licenca": "Licença",
    "linha": "Linha",
    "manutencao": "Manutenção",
    "grupo_acesso": "Grupo de acesso",
    "perfil_acesso": "Perfil de acesso",
    "integracao": "Integração",
    "cadastro": "Cadastro",
    "campo_extra": "Campo da empresa",
    "categoria": "Categoria",
    "checklist_item": "Item de checklist",
    "coleta_agente_lote": "Coleta dos agentes",
    "configuracao_sistema": "Configuração do sistema",
    "contagem": "Contagem",
    "contrato": "Contrato",
    "departamento": "Departamento",
    "dispositivo_agente": "Dispositivo do agente",
    "emprestimo": "Empréstimo",
    "filtro": "Filtro salvo",
    "fornecedor": "Fornecedor",
    "imagem": "Imagem",
    "localizacao": "Sala",
    "lote_descarte": "Lote de descarte",
    "marca": "Marca",
    "painel_gestor": "Painel do gestor",
    "planta": "Planta",
    "relatorio": "Relatório",
    "reporte": "Erro reportado",
    "token_agente": "Acesso do agente",
    "transferencia": "Transferência",
    "desligamento": "Desligamento",
    "link_tv": "Link de convidado da TV",
}


class LogOut(DatasComFuso):
    model_config = ConfigDict(from_attributes=True)

    id: int
    criado_em: datetime
    usuario_id: int | None = None
    usuario_nome: str | None = None
    usuario_email: str | None = None
    acao: str
    acao_rotulo: str
    entidade: str
    entidade_rotulo: str
    entidade_id: int | None = None
    referencia: str | None = None
    ip: str | None = None
    diff: dict[str, Any] | None = None


def _referencia(db: Session, entidade: str, entidade_id: int | None) -> str | None:
    """Patrimônio/nome legível do alvo, para a lista não mostrar só o id."""
    if entidade_id is None:
        return None
    if entidade in ("ativo", "ativos"):
        ativo = db.get(Ativo, entidade_id)
        return ativo.patrimonio if ativo is not None else None
    return None


@router.get("")
def listar(
    usuario_id: int | None = None,
    acao: str | None = None,
    entidade: str | None = None,
    entidade_id: int | None = None,
    busca: str | None = Query(default=None, description="Procura no IP, no diff e no nome do usuário"),
    inicio: datetime | None = None,
    fim: datetime | None = None,
    pagina: int = Query(default=1, ge=1),
    por_pagina: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: Usuario = Depends(_ler),
) -> dict:
    """Lista o histórico de auditoria, do mais recente para o mais antigo."""
    consulta = _no_alcance(
        db.query(LogAuditoria).outerjoin(Usuario, Usuario.id == LogAuditoria.usuario_id), user)

    if usuario_id is not None:
        consulta = consulta.filter(LogAuditoria.usuario_id == usuario_id)
    if acao:
        consulta = consulta.filter(LogAuditoria.acao == acao)
    if entidade:
        consulta = consulta.filter(LogAuditoria.entidade == entidade)
    if entidade_id is not None:
        consulta = consulta.filter(LogAuditoria.entidade_id == entidade_id)
    if inicio is not None:
        consulta = consulta.filter(LogAuditoria.created_at >= inicio)
    if fim is not None:
        consulta = consulta.filter(LogAuditoria.created_at <= fim)
    if busca:
        alvo = f"%{busca.strip()}%"
        consulta = consulta.filter(
            or_(
                LogAuditoria.ip.ilike(alvo),
                cast(LogAuditoria.diff, String).ilike(alvo),
                Usuario.nome.ilike(alvo),
                Usuario.email.ilike(alvo),
            )
        )

    total = consulta.count()
    linhas = (
        consulta.order_by(LogAuditoria.id.desc())
        .offset((pagina - 1) * por_pagina)
        .limit(por_pagina)
        .all()
    )

    usuarios = {u.id: u for u in db.query(Usuario).all()}
    itens = []
    for log in linhas:
        dono = usuarios.get(log.usuario_id) if log.usuario_id else None
        alvo = usuarios.get(log.entidade_id) if log.acao == "ajustar_acesso_usuario" else None
        itens.append(
            LogOut(
                id=log.id,
                criado_em=log.created_at,
                usuario_id=log.usuario_id,
                usuario_nome=dono.nome if dono else ("(servidor)" if log.usuario_id is None and log.acao.endswith("_servidor") else "(sistema)" if log.usuario_id is None else "(usuário removido)"),
                usuario_email=dono.email if dono else None,
                acao=log.acao,
                acao_rotulo=ROTULO_ACAO.get(log.acao, log.acao),
                entidade=log.entidade,
                entidade_rotulo=ROTULO_ENTIDADE.get(log.entidade, log.entidade),
                entidade_id=log.entidade_id,
                referencia=alvo.nome if alvo else _referencia(db, log.entidade, log.entidade_id),
                ip=log.ip,
                diff=log.diff,
            )
        )

    return {"total": total, "pagina": pagina, "por_pagina": por_pagina, "itens": itens}


@router.get("/filtros")
def opcoes_de_filtro(db: Session = Depends(get_db), user: Usuario = Depends(_ler)) -> dict:
    """Ações e usuários que aparecem no histórico, para montar os filtros."""
    acoes = [a for (a,) in _no_alcance(db.query(LogAuditoria.acao), user).distinct().order_by(LogAuditoria.acao).all()]
    entidades = [e for (e,) in _no_alcance(db.query(LogAuditoria.entidade), user).distinct().order_by(LogAuditoria.entidade).all()]
    contas = db.query(Usuario)
    if not acessa_todas_as_plantas(user):
        contas = contas.filter(Usuario.planta_id == planta_em_uso(user))
    usuarios = [
        {"id": u.id, "nome": u.nome, "email": u.email}
        for u in contas.order_by(Usuario.nome).all()
    ]
    return {
        "acoes": [{"valor": a, "rotulo": ROTULO_ACAO.get(a, a)} for a in acoes],
        "entidades": [{"valor": e, "rotulo": ROTULO_ENTIDADE.get(e, e)} for e in entidades],
        "usuarios": usuarios,
    }


@router.get("/resumo")
def resumo(db: Session = Depends(get_db), user: Usuario = Depends(_ler)) -> dict:
    """Números do topo da tela: total de registros e atividade recente."""
    base = _no_alcance(db.query(LogAuditoria), user)
    total = base.count()
    ultimos = base.order_by(LogAuditoria.id.desc()).first()
    desde = datetime.now(timezone.utc) - timedelta(days=7)
    recentes = base.filter(LogAuditoria.created_at >= desde).count()
    return {
        "total": total,
        "ultimos_7_dias": recentes,
        "ultimo_em": ultimos.created_at.isoformat() if ultimos else None,
    }


# ===========================================================================
# Integridade da cadeia
# ===========================================================================
@router.get("/integridade")
def integridade(
    db: Session = Depends(get_db),
    _: Usuario = Depends(require_admin),
    limite: int = Query(default=0, ge=0, le=100000,
                        description="0 = verifica a cadeia inteira"),
) -> dict:
    """Confere se o log foi adulterado.

    ## O que isto responde

    O log de auditoria diz quem fez o quê. Mas um log que pode ser editado
    não serve para auditar — quem tem acesso ao banco apaga a linha que o
    incrimina.

    Cada entrada guarda o hash da anterior. Alterar uma linha quebra a
    cadeia a partir dela, e esta rota aponta **onde**.

    Verifica a cadeia INTEIRA por padrão: a auditoria é a trilha de
    responsabilidade, e uma janela parcial poderia esconder a adulteração
    que importa.
    """
    from app.services import auditoria_cadeia as cadeia

    consulta = (
        select(LogAuditoria)
        .where(LogAuditoria.hash.is_not(None))
        .order_by(LogAuditoria.id)
    )
    if limite:
        consulta = consulta.limit(limite)
    amostra = aliased(LogAuditoria, consulta.subquery())
    contagem = select(func.count(LogAuditoria.id).label("total"),
                      func.count(LogAuditoria.hash).label("assinados")).subquery()
    # A amostra e as contagens usam a mesma leitura, inclusive com gravações simultâneas.
    linhas = db.execute(
        select(amostra, contagem.c.total, contagem.c.assinados)
        .select_from(contagem)
        .outerjoin(amostra, true())
        .order_by(amostra.id)
    ).all()
    logs = [linha[0] for linha in linhas if linha[0] is not None]
    _, total, assinados = linhas[0]
    cobertura = {"total": total, "sem_assinatura": total - assinados, "parcial": len(logs) < assinados}

    registros = [
        {**cadeia.registro_do_log(x), "hash": x.hash, "hash_anterior": x.hash_anterior}
        for x in logs
    ]
    r = cadeia.verificar(registros)

    if r.get("integra"):
        mensagem = (
            f"Cadeia íntegra no trecho verificado: {len(logs)} entrada(s) conferida(s)."
            if logs else "Nenhuma entrada com assinatura para verificar."
        )
        return {
            **r,
            **cobertura,
            "mensagem": mensagem,
        }

    # Quando rompe, diz QUAL entrada — e o que ela continha, para a
    # investigação começar pelo lugar certo.
    i = r.get("indice") or 0
    quebrada = logs[i] if i < len(logs) else None
    return {
        **r,
        **cobertura,
        "confirmados": i,
        "entrada": (
            {
                "id": quebrada.id,
                "acao": quebrada.acao,
                "entidade": quebrada.entidade,
                "entidade_id": quebrada.entidade_id,
                "usuario_id": quebrada.usuario_id,
                "created_at": quebrada.created_at,
            }
            if quebrada else None
        ),
        "mensagem": (
            f"A CADEIA FOI ROMPIDA na entrada {r.get('registro_id') or quebrada.id if quebrada else '?'}. "
            f"{r.get('detalhe') or ''} "
            f"Entradas anteriores verificadas: {i}."
        ),
    }
