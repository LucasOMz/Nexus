"""Ficha do ativo: o que a página do equipamento mostra além do cadastro.

Junta numa resposta só o que hoje estava espalhado em janelas: com quem está
e desde quando, a última vez que foi lido numa conferência, a garantia, o
termo, o que o agente coletou e os alertas que saem disso tudo.

Os alertas são calculados aqui, e não na tela, para que o critério ("disco
acima de 75 %", "definições com mais de 3 dias") seja um só.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.permissoes import pode_modulo
from app.models.contagem import Contagem, ContagemItem
from app.models.core import Anexo, Ativo, Localizacao, LogAuditoria, Manutencao, Usuario
from app.models.enums import StatusAtivo
from app.models.kanban import Atividade
from app.models.software import SoftwareInstalado
from app.models.termo_entrega import EntregaTermo
from app.services import campos_extras, donos, financeiro
from app.services import termo_entrega as termos

DIAS_COLETA = 7
DIAS_ONLINE = timedelta(hours=2)
DISCO_AVISO, DISCO_ERRO = 75, 90
ASSINATURA_DIAS = 3
BATERIA_AVISO = 60
GARANTIA_AVISO_DIAS = 60
TERMO_ESTADOS = {
    "assinado": "Assinado", "enviado": "Aguardando aceite", "assinando": "Finalizando",
    "aguardando_agente": "Aguardando confirmação", "codigo_expirado": "Código vencido",
    "expirado": "Link expirado", "substituido": "Substituído", "enviando": "Enviando",
    "falha_envio": "Falha no envio",
}


def utc(valor: datetime | None) -> datetime | None:
    if valor is not None and valor.tzinfo is None:
        return valor.replace(tzinfo=timezone.utc)
    return valor


def titulo_lembrete(ativo: Ativo) -> str:
    return f"Renovar garantia · {ativo.patrimonio or ativo.numero_serie}"


def detalhes_agente(ativo: Ativo) -> dict:
    ficha = ativo.ti
    if ficha is None or not ficha.inventario_json:
        return {}
    try:
        dados = json.loads(ficha.inventario_json)
    except (TypeError, ValueError):
        return {}
    return dados if isinstance(dados, dict) else {}


def _numero(valor) -> float | None:
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def hardware(ativo: Ativo, agora: datetime) -> dict | None:
    """O resumo de hardware para os cartões da aba Hardware (só TI)."""
    ficha = ativo.ti
    if ficha is None:
        return None
    det = detalhes_agente(ativo)
    disco = det.get("disco_sistema") if isinstance(det.get("disco_sistema"), dict) else None
    bateria = det.get("bateria") if isinstance(det.get("bateria"), dict) else None
    discos = det.get("discos") if isinstance(det.get("discos"), list) else []
    tipo_disco = next((d.get("tipo") for d in discos if isinstance(d, dict) and d.get("tipo")), None)
    coletado = utc(ficha.inventario_em)
    return {
        "coletado_em": coletado,
        "online": bool(coletado and agora - coletado <= DIAS_ONLINE),
        "atrasado": bool(coletado is None or agora - coletado > timedelta(days=DIAS_COLETA)),
        "processador": ficha.cpu,
        "memoria_gb": ficha.ram_gb,
        "disco_gb": ficha.armazenamento_gb,
        "disco_tipo": tipo_disco,
        "sistema": ficha.so,
        "hostname": ficha.hostname,
        "ip": ficha.ip,
        "mac": ficha.mac_address,
        "bios": det.get("bios_versao"),
        "usuario_logado": det.get("usuario_logado") or ativo.ultimo_usuario,
        "dominio_ad": ficha.dominio_ad,
        "gpu": det.get("gpu"),
        "uptime_horas": det.get("uptime_horas"),
        "disco_uso_pct": _numero((disco or {}).get("uso_pct")),
        "disco_livre_gb": _numero((disco or {}).get("livre_gb")),
        "bateria_saude_pct": _numero((bateria or {}).get("saude_pct")),
        "bateria_carga_pct": _numero((bateria or {}).get("carga_pct")),
        "discos": [d for d in discos if isinstance(d, dict)],
        "monitores": [m for m in (det.get("monitores") or []) if isinstance(m, dict)],
        "rede": [r for r in (det.get("rede") or []) if isinstance(r, dict)],
    }


def _dias(n: int) -> str:
    return "1 dia" if n == 1 else f"{n} dias"


def alertas(ativo: Ativo, hw: dict | None, garantia: dict | None, termo: dict | None, agora: datetime) -> list[dict]:
    """Problemas (e boas notícias que valem conferir) deste equipamento."""
    saida: list[dict] = []
    det = detalhes_agente(ativo)

    if ativo.status == StatusAtivo.EMPRESTADO and ativo.devolucao_prevista and ativo.devolucao_prevista < agora.date():
        atraso = (agora.date() - ativo.devolucao_prevista).days
        saida.append({"nivel": "erro", "icone": "loan", "titulo": "Empréstimo atrasado",
                      "detalhe": f"devolução prevista há {_dias(atraso)}"})

    if hw is not None and ativo.status != StatusAtivo.ESTOQUE and hw["atrasado"]:
        if hw["coletado_em"] is None:
            saida.append({"nivel": "aviso", "icone": "ativos", "titulo": "Agente nunca reportou",
                          "detalhe": "instale ou verifique o Agente Nexus nesta máquina"})
        else:
            dias = (agora - hw["coletado_em"]).days
            saida.append({"nivel": "aviso", "icone": "ativos", "titulo": f"Sem reportar há {_dias(dias)}",
                          "detalhe": "o agente pode estar parado ou a máquina sem rede"})

    for av in det.get("antivirus") or []:
        if not isinstance(av, dict):
            continue
        nome = av.get("nome") or "Antivírus"
        idade = _numero(av.get("assinatura_dias"))
        if av.get("ativo") is False:
            saida.append({"nivel": "erro", "icone": "shield", "titulo": "Antivírus desligado", "detalhe": nome})
        elif av.get("atualizado") is False or (idade is not None and idade > ASSINATURA_DIAS):
            detalhe = f"definições de {_dias(int(idade))} atrás" if idade is not None else f"{nome} · definições antigas"
            saida.append({"nivel": "aviso", "icone": "shield", "titulo": "Antivírus desatualizado", "detalhe": detalhe})

    if hw is not None and hw["disco_uso_pct"] is not None and hw["disco_uso_pct"] >= DISCO_AVISO:
        uso = round(hw["disco_uso_pct"])
        livre = hw["disco_livre_gb"]
        saida.append({"nivel": "erro" if uso >= DISCO_ERRO else "aviso", "icone": "server",
                      "titulo": f"Disco com {uso}% de uso",
                      "detalhe": f"sobram {round(livre)} GB" if livre is not None else "pouco espaço livre"})

    if hw is not None and hw["bateria_saude_pct"] is not None and hw["bateria_saude_pct"] < BATERIA_AVISO:
        saida.append({"nivel": "aviso", "icone": "manutencoes", "titulo": "Bateria desgastada",
                      "detalhe": f"{round(hw['bateria_saude_pct'])}% da capacidade original"})

    if garantia and garantia["dias_restantes"] is not None and ativo.status != StatusAtivo.DESCARTADO:
        dias = garantia["dias_restantes"]
        if dias < 0:
            saida.append({"nivel": "aviso", "icone": "certificado", "titulo": "Garantia vencida",
                          "detalhe": f"venceu há {_dias(-dias)}"})
        elif dias <= GARANTIA_AVISO_DIAS:
            saida.append({"nivel": "aviso", "icone": "certificado", "titulo": f"Garantia vence em {_dias(dias)}",
                          "detalhe": "programe a renovação ou a troca"})

    if ativo.status == StatusAtivo.EM_USO and termo is not None and termo["estado"] != "assinado":
        saida.append({"nivel": "aviso", "icone": "doc", "titulo": "Termo de responsabilidade pendente",
                      "detalhe": TERMO_ESTADOS.get(termo["estado"], "ainda não enviado")})

    bitlocker = det.get("bitlocker")
    if isinstance(bitlocker, dict) and "protegido" in bitlocker:
        unidade = bitlocker.get("unidade") or "C:"
        if bitlocker["protegido"]:
            saida.append({"nivel": "ok", "icone": "shield", "titulo": "BitLocker ativo",
                          "detalhe": f"unidade {unidade} criptografada"})
        else:
            saida.append({"nivel": "aviso", "icone": "shield", "titulo": "BitLocker desligado",
                          "detalhe": f"unidade {unidade} sem criptografia"})

    ordem = {"erro": 0, "aviso": 1, "ok": 2}
    return sorted(saida, key=lambda a: ordem[a["nivel"]])


def garantia(ativo: Ativo, db: Session, agora: datetime) -> dict | None:
    fim = ativo.data_garantia
    if fim is None:
        return None
    hoje = agora.date()
    inicio = ativo.data_aquisicao
    pct = None
    anos = None
    if inicio and fim > inicio:
        total = (fim - inicio).days
        pct = max(0.0, min(100.0, (hoje - inicio).days / total * 100))
        anos = round(total / 365.25, 1)
    lembrete = db.scalar(
        select(Atividade.id).where(Atividade.titulo == titulo_lembrete(ativo), Atividade.deleted_at.is_(None),
                                   Atividade.concluida_em.is_(None), Atividade.arquivada_em.is_(None)).limit(1)
    )
    return {"fim": fim, "dias_restantes": (fim - hoje).days, "pct_decorrido": round(pct, 1) if pct is not None else None,
            "anos": anos, "lembrete_id": lembrete}


def termo(db: Session, ativo: Ativo) -> dict | None:
    atual = termos.ultimo_termo(db, ativo.id)
    if atual is None:
        return None
    entrega = db.scalar(select(EntregaTermo).where(EntregaTermo.termo_id == atual.id)
                        .order_by(EntregaTermo.id.desc()).limit(1))
    if entrega is None:
        return {"estado": "nao_enviado", "rotulo": "Não enviado", "colaborador": getattr(atual.usuario, "nome", None),
                "em": None, "entrega_id": None}
    estado = termos.situacao(db, entrega)
    return {"estado": estado, "rotulo": TERMO_ESTADOS.get(estado, estado), "colaborador": entrega.colaborador,
            "em": utc(entrega.assinado_em) or utc(entrega.created_at), "entrega_id": entrega.id}


def ultima_leitura(db: Session, ativo: Ativo) -> dict | None:
    linha = db.execute(
        select(ContagemItem.lido_em, Contagem.nome, Contagem.localizacao_id, Usuario.nome)
        .join(Contagem, Contagem.id == ContagemItem.contagem_id)
        .outerjoin(Usuario, Usuario.id == ContagemItem.lido_por_id)
        .where(ContagemItem.ativo_id == ativo.id, ContagemItem.deleted_at.is_(None))
        .order_by(ContagemItem.lido_em.desc()).limit(1)
    ).first()
    if linha is None:
        return None
    lido_em, contagem, localizacao_id, por = linha
    local = db.get(Localizacao, localizacao_id) if localizacao_id else ativo.localizacao
    return {"em": utc(lido_em), "contagem": contagem, "local": getattr(local, "nome", None), "por": por}


def responsavel(db: Session, ativo: Ativo) -> dict | None:
    dono = donos.atual(db, ativo.id)
    if dono is not None and dono.nome:
        return {"nome": dono.nome, "departamento": getattr(ativo.departamento, "nome", None), "desde": dono.de}
    nome = ativo.emprestado_para_nome or ativo.ultimo_usuario
    if not nome:
        return None
    desde = db.scalar(
        select(func.max(LogAuditoria.created_at)).where(
            LogAuditoria.entidade == "ativo", LogAuditoria.entidade_id == ativo.id,
            LogAuditoria.acao.in_(("atribuir", "emprestimo")))
    )
    return {"nome": nome, "departamento": getattr(ativo.departamento, "nome", None),
            "desde": utc(desde) or (ativo.emprestado_em and datetime.combine(ativo.emprestado_em, datetime.min.time(), timezone.utc))}


def contagens(db: Session, ativo: Ativo) -> dict:
    manutencoes = select(Manutencao.id).where(Manutencao.ativo_id == ativo.id)
    return {
        "software": db.scalar(select(func.count()).select_from(SoftwareInstalado)
                              .where(SoftwareInstalado.ativo_id == ativo.id,
                                     SoftwareInstalado.deleted_at.is_(None))) or 0,
        "manutencoes": db.scalar(select(func.count()).select_from(Manutencao)
                                 .where(Manutencao.ativo_id == ativo.id, Manutencao.deleted_at.is_(None))) or 0,
        "historico": db.scalar(select(func.count()).select_from(LogAuditoria).where(or_(
            (LogAuditoria.entidade == "ativo") & (LogAuditoria.entidade_id == ativo.id),
            (LogAuditoria.entidade == "manutencao") & LogAuditoria.entidade_id.in_(manutencoes),
        ))) or 0,
        "anexos": db.scalar(select(func.count()).select_from(Anexo).where(
            Anexo.entidade == "ativo", Anexo.entidade_id == ativo.id, Anexo.deleted_at.is_(None))) or 0,
    }


def extras(db: Session, ativo: Ativo) -> list[dict]:
    """Os campos extras preenchidos, na ordem da ficha: [{nome, valor}]."""
    valores = ativo.campos_extras or {}
    if not valores:
        return []
    saida = []
    for campo in campos_extras.aplicaveis(db, dominio=ativo.dominio.value, categoria_id=ativo.categoria_id,
                                          planta_id=ativo.planta_id):
        valor = valores.get(str(campo.id))
        if valor is None or valor == "":
            continue
        if campo.tipo == "sim_nao":
            valor = "Sim" if valor else "Não"
        elif campo.tipo == "data":
            valor = "/".join(reversed(str(valor).split("-")))
        saida.append({"nome": campo.nome, "valor": str(valor)})
    return saida


def montar(db: Session, ativo: Ativo, user: Usuario, restrito: bool, agora: datetime | None = None) -> dict[str, Any]:
    agora = agora or datetime.now(timezone.utc)
    hw = None if restrito else hardware(ativo, agora)
    gar = garantia(ativo, db, agora)
    trm = None if restrito else termo(db, ativo)
    valor_contabil = None
    if not restrito and pode_modulo(user, "financeiro") and ativo.valor:
        dep = financeiro.depreciacao(float(ativo.valor), ativo.data_aquisicao, dominio=ativo.dominio.value)
        if dep.get("aplicavel"):
            valor_contabil = dep["valor_atual"]
    return {
        "restrito": restrito,
        "responsavel": None if restrito else responsavel(db, ativo),
        "local": " · ".join(x for x in (getattr(ativo.planta, "sigla", None) or getattr(ativo.planta, "nome", None),
                                       getattr(ativo.localizacao, "nome", None)) if x) or None,
        "categoria": getattr(ativo.categoria, "nome", None),
        "departamento": getattr(ativo.departamento, "nome", None),
        "fornecedor": getattr(ativo.fornecedor, "nome", None),
        "campos_extras": [] if restrito else extras(db, ativo),
        "valor_contabil": valor_contabil,
        "ultima_leitura": ultima_leitura(db, ativo),
        "garantia": gar,
        "termo": trm,
        "hardware": hw,
        "alertas": alertas(ativo, hw, gar, trm, agora),
        "contagens": contagens(db, ativo),
        "pode_lembrete": pode_modulo(user, "kanban") and gar is not None,
    }

