"""Lotes de descarte: etapas, sugestões e o certificado do lote.

Reaproveita a política de `descarte_service` (motivos, o que cada um exige,
selo por hash) e acrescenta o que um descarte em lote precisa: o tratamento
dos dados de cada equipamento e o peso enviado para reciclagem.
"""
from __future__ import annotations

import unicodedata
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.core import Ativo
from app.models.descarte import ItemDescarte, LoteDescarte
from app.models.enums import Dominio, StatusAtivo
from app.services import descarte_service, financeiro

METODOS_APAGAMENTO = ("DoD 5220.22-M", "NIST 800-88 Purge", "Criptográfico (troca de chave)", "Formatação segura (ATA Secure Erase)")
ROTULO_TRATAMENTO = {"apagamento": "Apagamento", "destruicao": "Destruição física", "nao_aplica": "Não se aplica"}

# Peso típico por tipo de equipamento, em kg. Só uma sugestão: o campo é
# editável, e o total do ano é a soma do que foi registrado.
_PESOS = (
    (("notebook", "laptop", "ultrabook"), 2.2), (("desktop", "computador", "pc", "workstation", "all-in-one"), 7.5),
    (("monitor",), 4.5), (("impressora", "multifuncional"), 9.0), (("servidor",), 18.0),
    (("celular", "smartphone"), 0.2), (("tablet",), 0.6), (("switch", "roteador", "firewall"), 2.5),
    (("nobreak",), 8.0), (("storage",), 15.0), (("rack",), 60.0), (("access point", "access_point", "câmera", "camera"), 0.5), (("teclado", "mouse", "headset", "webcam", "periferico", "periférico"), 0.5),
)
# Categorias sem disco: o tratamento padrão é "não se aplica". Multifuncional
# fica de fora de propósito: muitas guardam os documentos num disco interno.
_SEM_DADOS = ("impressora", "monitor", "teclado", "mouse", "headset", "webcam", "periferico", "nobreak", "cabo")


def _sem_acento(texto: str | None) -> str:
    limpo = unicodedata.normalize("NFKD", (texto or "").lower())
    return "".join(c for c in limpo if not unicodedata.combining(c))


def peso_estimado(ativo: Ativo) -> float:
    nome = _sem_acento(getattr(ativo.categoria, "nome", None))
    if ativo.dominio == Dominio.IMPRESSORA and not nome:
        return 9.0
    if ativo.dominio == Dominio.SMARTPHONE and not nome:
        return 0.2
    for chaves, kg in _PESOS:
        if any(_sem_acento(c) in nome for c in chaves):
            return kg
    return 3.0


def guarda_dados(ativo: Ativo) -> bool:
    """O equipamento tem onde guardar dados? Impressora e monitor, em geral, não."""
    nome = _sem_acento(getattr(ativo.categoria, "nome", None))
    if any(c in nome for c in _SEM_DADOS):
        return False
    return ativo.dominio != Dominio.IMPRESSORA


def valor_contabil(ativo: Ativo) -> float | None:
    if ativo.forma_aquisicao == "locado" or not ativo.valor:
        return None
    dep = financeiro.depreciacao(float(ativo.valor), ativo.data_aquisicao, dominio=ativo.dominio.value)
    return dep["valor_atual"] if dep.get("aplicavel") else float(ativo.valor)


def proximo_numero(db: Session, agora: datetime | None = None) -> str:
    ano = (agora or datetime.now(timezone.utc)).year
    prefixo = f"DSC-{ano}-"
    ultimo = db.scalar(select(func.max(LoteDescarte.numero)).where(LoteDescarte.numero.like(prefixo + "%")))
    n = int(ultimo.rsplit("-", 1)[1]) + 1 if ultimo else 1
    return f"{prefixo}{n:03d}"


def candidatos(db: Session, base_ids, limite: int = 50) -> list[Ativo]:
    """Ativos que já podem sair: totalmente depreciados e parados (estoque ou manutenção)."""
    parados = db.scalars(select(Ativo).where(
        Ativo.id.in_(base_ids), Ativo.status.in_((StatusAtivo.ESTOQUE, StatusAtivo.MANUTENCAO)),
        Ativo.forma_aquisicao.is_distinct_from("locado"))).all()
    saida = [a for a in parados if financeiro.depreciacao(
        float(a.valor or 0), a.data_aquisicao, dominio=a.dominio.value).get("totalmente_depreciado")]
    return saida[:limite]


def em_lote_aberto(db: Session, ativo_ids: list[int]) -> dict[int, str]:
    """{ativo_id: número do lote} dos que já estão num rascunho."""
    linhas = db.execute(select(ItemDescarte.ativo_id, LoteDescarte.numero)
                        .join(LoteDescarte, LoteDescarte.id == ItemDescarte.lote_id)
                        .where(ItemDescarte.ativo_id.in_(ativo_ids), ItemDescarte.deleted_at.is_(None),
                               LoteDescarte.status == "rascunho", LoteDescarte.deleted_at.is_(None))).all()
    return dict(linhas)


def itens_vivos(lote: LoteDescarte) -> list[ItemDescarte]:
    return [i for i in lote.itens if i.deleted_at is None]


def pendencias(lote: LoteDescarte) -> dict[str, list[str]]:
    """O que falta em cada etapa: itens, apagamento e destino."""
    itens = itens_vivos(lote)
    faltas: dict[str, list[str]] = {"itens": [], "apagamento": [], "destino": []}
    if not itens:
        faltas["itens"].append("Inclua pelo menos um equipamento no lote.")
    for i in itens:
        pat = i.ativo.patrimonio or i.ativo.numero_serie
        if not i.tratamento:
            faltas["apagamento"].append(f"{pat}: diga o que foi feito com os dados.")
        elif i.tratamento != "nao_aplica" and not i.tratado_em:
            faltas["apagamento"].append(f"{pat}: informe a data do {ROTULO_TRATAMENTO[i.tratamento].lower()}.")
        elif i.tratamento == "apagamento" and not i.metodo:
            faltas["apagamento"].append(f"{pat}: informe o método de apagamento.")
    checagem = descarte_service.validar({**_dados_destino(lote), "patrimonio": lote.numero, "quantidade": max(len(itens), 1),
                                          "responsavel": "lote"})
    faltas["destino"] = [m for p, m in zip(checagem.get("pendencias", []), checagem.get("mensagens", checagem.get("pendencias", [])))
                         if p not in ("patrimonio", "quantidade", "responsavel")]
    return faltas


def _dados_destino(lote: LoteDescarte) -> dict[str, Any]:
    return {"motivo": lote.motivo, "destinador_nome": lote.destinador_nome, "destinador_cnpj": lote.destinador_cnpj,
            "destinador_documento": lote.destinador_documento, "destinador_licenca": lote.destinador_licenca,
            "documento_fiscal": lote.documento_fiscal, "numero_ocorrencia": lote.numero_ocorrencia}


def _tratamento_texto(item: ItemDescarte) -> str:
    if item.tratamento == "apagamento":
        return f"Apagamento {item.metodo}" if item.metodo else "Apagamento"
    return ROTULO_TRATAMENTO.get(item.tratamento or "", "—")


def serializar_item(item: ItemDescarte, financeiro_ok: bool) -> dict:
    a = item.ativo
    vc = float(item.valor_contabil) if item.valor_contabil is not None else valor_contabil(a)
    return {
        "id": item.id, "ativo_id": a.id, "patrimonio": a.patrimonio, "numero_serie": a.numero_serie,
        "equipamento": " ".join(x for x in (a.marca, a.modelo) if x) or getattr(a.categoria, "nome", None) or "Equipamento",
        "categoria": getattr(a.categoria, "nome", None), "dominio": a.dominio.value,
        "guarda_dados": guarda_dados(a), "tratamento": item.tratamento, "tratamento_texto": _tratamento_texto(item),
        "metodo": item.metodo, "tratado_em": item.tratado_em.isoformat() if item.tratado_em else None,
        "peso_kg": float(item.peso_kg) if item.peso_kg is not None else None,
        "valor_contabil": (round(vc, 2) if vc is not None else None) if financeiro_ok else None,
    }


def serializar(lote: LoteDescarte, financeiro_ok: bool, detalhes: bool = True) -> dict:
    itens = itens_vivos(lote)
    faltas = pendencias(lote) if lote.status == "rascunho" else {"itens": [], "apagamento": [], "destino": []}
    pronto = lote.status == "rascunho" and not any(faltas.values())
    regra = descarte_service.MOTIVOS.get(lote.motivo, {})
    saida = {
        "id": lote.id, "numero": lote.numero, "status": lote.status, "pronto": pronto,
        "motivo": lote.motivo, "motivo_rotulo": regra.get("rotulo"), "fundamento": regra.get("fundamento"),
        "exige": regra.get("exige", []),
        **{k: v for k, v in _dados_destino(lote).items() if k != "motivo"},
        "observacoes": lote.observacoes,
        "quantidade": len(itens), "peso_kg": round(sum(float(i.peso_kg or 0) for i in itens), 2),
        "emitido_em": lote.emitido_em.isoformat() if lote.emitido_em else None,
        "created_at": lote.created_at.isoformat() if lote.created_at else None,
        "etapas": {"itens": not faltas["itens"], "apagamento": bool(itens) and not faltas["apagamento"],
                   "destino": not faltas["destino"], "certificado": lote.status == "emitido"},
        "pendencias": faltas,
    }
    if detalhes:
        saida["itens"] = [serializar_item(i, financeiro_ok) for i in itens]
    return saida


def montar_certificado(lote: LoteDescarte, *, empresa: str | None, planta: str | None, responsavel: str,
                       agora: datetime) -> dict[str, Any]:
    regra = descarte_service.MOTIVOS[lote.motivo]
    itens = itens_vivos(lote)
    conteudo = {
        "tipo": "lote",
        "emitido_em": agora.isoformat(),
        "motivo": lote.motivo, "motivo_rotulo": regra["rotulo"], "fundamento_legal": regra["fundamento"],
        "logistica_reversa": any(descarte_service.precisa_logistica_reversa(getattr(i.ativo.categoria, "nome", None))
                                 for i in itens) or lote.motivo == "sucata",
        "empresa": {"nome": empresa, "planta": planta},
        "itens": [{"patrimonio": i.ativo.patrimonio, "equipamento": " ".join(x for x in (i.ativo.marca, i.ativo.modelo) if x),
                   "numero_serie": i.ativo.numero_serie, "tratamento": _tratamento_texto(i),
                   "tratado_em": i.tratado_em.isoformat() if i.tratado_em else None,
                   "peso_kg": float(i.peso_kg) if i.peso_kg is not None else None} for i in itens],
        "destinacao": {k: v for k, v in _dados_destino(lote).items() if k != "motivo"},
        "responsavel": responsavel,
        "observacoes": lote.observacoes,
    }
    conteudo["hash"] = descarte_service._hash(conteudo)
    conteudo["numero"] = lote.numero
    return conteudo


def texto_certificado(c: dict[str, Any]) -> str:
    """Versão em texto, para arquivar: abre em qualquer lugar daqui a dez anos."""
    d = c.get("destinacao", {})
    linhas = ["=" * 72, "CERTIFICADO DE DESCARTE DE EQUIPAMENTOS", f"Nº {c.get('numero')}", "=" * 72, "",
              f"Emitido em: {c.get('emitido_em', '')[:19].replace('T', ' ')}",
              f"Empresa: {c['empresa'].get('nome') or '—'} · Planta: {c['empresa'].get('planta') or '—'}", "",
              f"Motivo: {c.get('motivo_rotulo')} ({c.get('fundamento_legal')})",
              f"Destinador: {d.get('destinador_nome') or '—'} · CNPJ/Doc: {d.get('destinador_cnpj') or d.get('destinador_documento') or '—'}"
              f" · Licença: {d.get('destinador_licenca') or '—'}", "", "EQUIPAMENTOS"]
    for i in c.get("itens", []):
        linhas.append(f"  {i['patrimonio'] or '—':<14} {i['equipamento'] or '—':<28} {i['numero_serie'] or '—':<16} {i['tratamento']}")
    linhas += ["", f"Responsável: {c.get('responsavel')}", "-" * 72, f"Autenticidade: {c.get('hash')}", "=" * 72]
    return "\n".join(linhas)


def resumo_do_ano(db: Session, planta_id: int | None, ano: int | None = None) -> dict:
    ano = ano or date.today().year
    q = (select(func.count(ItemDescarte.id), func.coalesce(func.sum(ItemDescarte.peso_kg), 0))
         .join(LoteDescarte, LoteDescarte.id == ItemDescarte.lote_id)
         .where(ItemDescarte.deleted_at.is_(None), LoteDescarte.status == "emitido",
                LoteDescarte.emitido_em >= datetime(ano, 1, 1, tzinfo=timezone.utc),
                LoteDescarte.emitido_em < datetime(ano + 1, 1, 1, tzinfo=timezone.utc)))
    if planta_id is not None:
        q = q.where(LoteDescarte.planta_id == planta_id)
    n, kg = db.execute(q).one()
    return {"ano": ano, "equipamentos": n, "peso_kg": float(kg or 0)}


def decimal_ou_none(v) -> Decimal | None:
    return None if v is None else Decimal(str(v))
