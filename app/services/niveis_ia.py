"""Últimos níveis de toner, tinta e peças lidos pelo monitor, no formato usado pelo chat."""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.core.planta import aplicar_filtro
from app.models.core import Ativo
from app.models.enums import Dominio
from app.models.impressora import EstadoMonitorImpressora
from app.services.filtros_ia import normalizar_texto
from app.services.snmp_service import categoria_suprimento

ROTULOS_CATEGORIA = {"toner": "Toner", "tinta": "Tinta", "residuos": "Coletor de resíduos", "peca": "Peça"}
_CORES = (
    ("preto", r"\b(?:black|preto|preta|negro|bk)\b"), ("ciano", r"\b(?:cyan|ciano|azul)\b"),
    ("magenta", r"\bmagenta\b"), ("amarelo", r"\b(?:yellow|amarelo|amarela)\b"),
)


def cor_do_suprimento(descricao: str | None) -> str | None:
    texto = normalizar_texto(descricao)
    return next((cor for cor, padrao in _CORES if re.search(padrao, texto)), None)


def ler_niveis(db: Session, planta_id: int | None, dominios: tuple[str, ...]) -> list[dict]:
    """Uma linha por suprimento conhecido. Sem percentual, o nível não foi informado pela impressora."""
    if Dominio.IMPRESSORA not in dominios:
        return []
    consulta = db.query(EstadoMonitorImpressora.ativo_id, EstadoMonitorImpressora.suprimentos,
                        EstadoMonitorImpressora.sucesso_em).join(
        Ativo, Ativo.id == EstadoMonitorImpressora.ativo_id,
    ).filter(Ativo.deleted_at.is_(None), Ativo.dominio == Dominio.IMPRESSORA)
    linhas = []
    for ativo_id, suprimentos, sucesso_em in aplicar_filtro(consulta, Ativo, planta_id).order_by(Ativo.id):
        for item in suprimentos if isinstance(suprimentos, list) else []:
            if not isinstance(item, dict):
                continue
            percentual = item.get("percentual")
            linhas.append({
                "ativo_id": ativo_id, "nome": item.get("descricao") or f"Suprimento {item.get('indice') or ''}".strip(),
                "categoria": categoria_suprimento(item), "cor": cor_do_suprimento(item.get("descricao")),
                "percentual": percentual if isinstance(percentual, (int, float)) else None,
                "lido_em": item.get("observado_em") or (sucesso_em.isoformat() if sucesso_em else None),
            })
    return linhas
