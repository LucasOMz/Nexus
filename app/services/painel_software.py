"""O painel de abertura de Software e licenças.

Junta, numa resposta, o que a tela mostra antes de qualquer clique: o índice
de conformidade, o gasto anual (e quanto dele está parado), os riscos que uma
auditoria encontraria e as licenças que mais pesam.

Recebe as linhas de conformidade já calculadas — as mesmas da tela, do CSV e
do resumo por fabricante — para os quatro números nunca divergirem.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.planta import aplicar_filtro
from app.models.core import Ativo
from app.models.enums import SituacaoConformidade, SituacaoLicenca, TipoLicenca
from app.models.software import AtribuicaoLicenca, Licenca, Software, SoftwareInstalado

ZERO = Decimal("0")
RENOVACAO_DIAS = 60
VALIDAS = (SituacaoLicenca.ATIVA, SituacaoLicenca.SUSPENSA)
VENCEM = (TipoLicenca.ASSINATURA, TipoLicenca.TRIAL)


def _valor(v) -> Decimal:
    return Decimal(str(v)) if v is not None else ZERO


def custo_anual(lic: Licenca, hoje: date) -> Decimal:
    """Quanto a licença custa por ano.

    Assinatura: a mensalidade × 12, enquanto não venceu. Compra (perpétua,
    volume, OEM): o valor pago, se a compra caiu nos últimos 12 meses — uma
    perpétua de cinco anos atrás não é gasto deste ano.
    """
    if lic.vencida:
        return ZERO
    if lic.valor_mensal:
        return _valor(lic.valor_mensal) * 12
    if lic.valor and lic.data_compra and lic.data_compra >= hoje - timedelta(days=365):
        return _valor(lic.valor)
    return ZERO


def contagens(db: Session, planta: int | None) -> dict:
    """Os números das abas."""
    softwares = aplicar_filtro(db.query(func.count(Software.id)).filter(Software.deleted_at.is_(None)),
                               Software, planta).scalar() or 0
    licencas = aplicar_filtro(db.query(func.count(Licenca.id)).filter(Licenca.deleted_at.is_(None)),
                              Licenca, planta).scalar() or 0
    q = (db.query(func.count(AtribuicaoLicenca.id))
         .join(Licenca, Licenca.id == AtribuicaoLicenca.licenca_id)
         .filter(AtribuicaoLicenca.deleted_at.is_(None), Licenca.deleted_at.is_(None)))
    if planta is not None:
        q = q.filter((Licenca.planta_id.is_(None)) | (Licenca.planta_id == planta))
    atribuicoes = q.scalar() or 0
    qi = (db.query(func.count(func.distinct(func.lower(SoftwareInstalado.nome))))
          .join(Ativo, Ativo.id == SoftwareInstalado.ativo_id)
          .filter(SoftwareInstalado.deleted_at.is_(None), Ativo.deleted_at.is_(None)))
    if planta is not None:
        qi = qi.filter(Ativo.planta_id == planta)
    instalados = qi.scalar() or 0
    return {"softwares": softwares, "licencas": licencas, "atribuicoes": atribuicoes, "instalados": instalados}


def _em_dia(linha: dict) -> bool:
    """Sem excesso de uso e com licença vigente."""
    if linha.get("obrigatorio") and linha.get("instalado", 0) == 0:
        return False
    return linha["situacao"] in (SituacaoConformidade.CONFORME, SituacaoConformidade.OCIOSO)


def _unidade(linha: dict | None, n: int) -> str:
    pessoa = linha is not None and linha.get("metrica") == "usuario"
    if pessoa:
        return "pessoa" if n == 1 else "pessoas"
    return "máquina" if n == 1 else "máquinas"


def montar(db: Session, planta: int | None, linhas: list[dict]) -> dict:
    hoje = date.today()
    por_software = {x["software_id"]: x for x in linhas}

    q = db.query(Licenca).filter(Licenca.deleted_at.is_(None))
    licencas = aplicar_filtro(q, Licenca, planta).all()
    ids = {lic.software_id for lic in licencas}
    softwares = {s.id: s for s in db.query(Software).filter(Software.id.in_(ids)).all()} if ids else {}

    # --- Gasto ---------------------------------------------------------------
    gasto_sw: dict[int, Decimal] = {}
    for lic in licencas:
        if lic.situacao in VALIDAS:
            gasto_sw[lic.software_id] = gasto_sw.get(lic.software_id, ZERO) + custo_anual(lic, hoje)
    anual = sum(gasto_sw.values(), ZERO)

    def unitario(sid: int) -> Decimal | None:
        linha = por_software.get(sid)
        seats = linha["licenciado"] if linha else 0
        return (gasto_sw.get(sid, ZERO) / seats) if seats and gasto_sw.get(sid) else None

    ocioso = ZERO
    for x in linhas:
        livres = x["licenciado"] - x["instalado"]
        u = unitario(x["software_id"])
        if livres > 0 and u:
            ocioso += u * livres

    fabricantes: dict[str, Decimal] = {}
    for sid, v in gasto_sw.items():
        if v <= 0:
            continue
        s = softwares.get(sid)
        nome = ((s.fabricante or s.nome) if s else "Outros").strip() or "Outros"
        fabricantes[nome] = fabricantes.get(nome, ZERO) + v
    ordem = sorted(fabricantes.items(), key=lambda kv: kv[1], reverse=True)
    fatias = [{"nome": n, "valor": v} for n, v in ordem[:3]]
    resto = sum((v for _, v in ordem[3:]), ZERO)
    if resto > 0:
        fatias.append({"nome": "Outros", "valor": resto})
    for f in fatias:
        f["pct"] = round(float(f["valor"] / anual) * 100, 1) if anual else 0

    # --- Riscos --------------------------------------------------------------
    riscos: list[dict] = []
    vencidas_sw: set[int] = set()
    for lic in licencas:
        if lic.situacao not in VALIDAS or not lic.vencida or lic.tipo not in VENCEM:
            continue
        linha = por_software.get(lic.software_id)
        usando = linha["instalado"] if linha else 0
        if not usando or lic.software_id in vencidas_sw:
            continue
        vencidas_sw.add(lic.software_id)
        s = softwares.get(lic.software_id)
        dias = (hoje - lic.validade).days
        riscos.append({
            "nivel": "erro", "icone": "calendarioX", "acao": "renovar",
            "licenca_id": lic.id, "software_id": lic.software_id,
            "titulo": f"{s.nome if s else 'Licença'} · assinatura vencida há {dias} dia{'s' if dias != 1 else ''}",
            "detalhe": f"{usando} {_unidade(linha, usando)} continuam usando",
        })

    for x in linhas:
        sid = x["software_id"]
        u = unitario(sid)
        if x["situacao"] == SituacaoConformidade.EXCEDENTE:
            excesso = x["instalado"] - x["licenciado"]
            partes = [f"{x['licenciado']} licença{'s' if x['licenciado'] != 1 else ''}",
                      f"{x['instalado']} {_unidade(x, x['instalado'])}"]
            titulo = f"{excesso} {_palavra_uso(x, excesso)} acima do contratado"
            if excesso <= 0:
                # Há licença para todos; falta dizer quem usa. Não há o que comprar.
                falta = x["instalado"] - x["atribuido"]
                titulo = f"{falta} {_unidade(x, falta)} sem licença atribuída"
            elif u:
                partes.append(f"regularizar ≈ R$ {_reais(u * excesso)}/ano")
            riscos.append({
                "nivel": "erro" if excesso > 0 else "aviso", "icone": "alerta", "acao": "resolver", "software_id": sid,
                "titulo": f"{x['software']} · {titulo}",
                "detalhe": " · ".join(partes), "explicacao": x.get("explicacao"), "acao_texto": x.get("acao"), "origens": x.get("origens", []),
            })
        elif x["situacao"] == SituacaoConformidade.SEM_LICENCA and sid not in vencidas_sw:
            ausente = x["instalado"] == 0
            riscos.append({
                "nivel": "aviso" if ausente else "erro", "icone": "alerta", "acao": "resolver", "software_id": sid,
                "titulo": f"{x['software']} · {'obrigatório e não instalado' if ausente else 'instalado sem licença'}",
                "detalhe": "em nenhuma máquina" if ausente else f"em {x['instalado']} {_unidade(x, x['instalado'])}",
                "explicacao": x.get("explicacao"), "acao_texto": x.get("acao"), "origens": x.get("origens", []),
            })

    proibidos = [x for x in linhas if x["situacao"] == SituacaoConformidade.PROIBIDO]
    if proibidos:
        n = len(proibidos)
        riscos.append({
            "nivel": "aviso", "icone": "bloqueado", "acao": "maquinas",
            "titulo": f"{n} programa{'s' if n != 1 else ''} proibido{'s' if n != 1 else ''} encontrado{'s' if n != 1 else ''}",
            "detalhe": " · ".join(f"{x['software']} em {x['instalado']} {_unidade(x, x['instalado'])}" for x in proibidos[:3]),
            "itens": [{"software": x["software"], "instalado": x["instalado"], "origens": x.get("origens", [])}
                      for x in proibidos],
        })

    renovar = sorted((lic for lic in licencas if lic.situacao in VALIDAS and lic.tipo in VENCEM and lic.validade
                      and 0 <= (lic.validade - hoje).days <= RENOVACAO_DIAS),
                     key=lambda lic: lic.validade)
    for lic in renovar:
        s = softwares.get(lic.software_id)
        linha = por_software.get(lic.software_id)
        dias = (lic.validade - hoje).days
        livres = max(0, lic.seats - (linha["instalado"] if linha else 0))
        riscos.append({
            "nivel": "aviso", "icone": "ampulheta", "acao": "revisar",
            "licenca_id": lic.id, "software_id": lic.software_id,
            "titulo": f"{s.nome if s else 'Licença'} · renovação "
                      f"{'hoje' if dias == 0 else f'em {dias} dia' + ('s' if dias != 1 else '')}",
            "detalhe": f"{lic.seats} licença{'s' if lic.seats != 1 else ''} · "
                       + (f"{livres} sem uso — dá para renovar menos" if livres else "todas em uso"),
        })
    riscos.sort(key=lambda r: 0 if r["nivel"] == "erro" else 1)

    # --- Tabela: as licenças que mais pesam ----------------------------------
    grupos: dict[int, list[Licenca]] = {}
    for lic in licencas:
        if lic.situacao != SituacaoLicenca.CANCELADA:
            grupos.setdefault(lic.software_id, []).append(lic)
    tabela = []
    for sid, lics in grupos.items():
        s = softwares.get(sid)
        linha = por_software.get(sid)
        vigentes = [lic for lic in lics if not lic.vencida and lic.situacao in VALIDAS]
        base = vigentes or lics
        principal = max(base, key=lambda lic: lic.seats)
        com_data = [lic for lic in base if lic.validade]
        vigencia = (min(com_data, key=lambda lic: lic.validade) if vigentes
                    else max(com_data, key=lambda lic: lic.validade)) if com_data else None
        com_chave = next((lic for lic in base if lic.chave_cifrada), None)
        seats = sum(lic.seats for lic in base)
        tabela.append({
            "software_id": sid, "software": s.nome if s else f"#{sid}",
            "fabricante": s.fabricante if s else None, "categoria": s.categoria if s else None,
            "tipo": getattr(principal.tipo, "value", principal.tipo),
            "metrica": getattr(principal.metrica, "value", principal.metrica),
            "licencas": seats, "em_uso": linha["instalado"] if linha else 0,
            "chave_mascarada": com_chave.chave_mascarada if com_chave else None,
            "licenca_chave_id": com_chave.id if com_chave else None,
            "validade": vigencia.validade if vigencia else None,
            "vencida": not vigentes and bool(com_data),
            "gasto_anual": gasto_sw.get(sid, ZERO),
        })
    tabela.sort(key=lambda t: (not (t["vencida"] or t["em_uso"] > t["licencas"]), -t["gasto_anual"], t["software"]))

    total = len(linhas)
    em_dia = sum(1 for x in linhas if _em_dia(x))
    return {
        "contagens": contagens(db, planta),
        "indice": {"total": total, "em_dia": em_dia, "pct": round(em_dia * 100 / total) if total else None},
        "gasto": {"anual": anual, "ocioso": ocioso, "fabricantes": fatias},
        "riscos": riscos,
        "tabela": tabela[:6],
        "total_tabela": len(tabela),
    }


def _palavra_uso(linha: dict, n: int) -> str:
    if linha.get("metrica") == "usuario":
        return "uso" if n == 1 else "usos"
    return "instalação" if n == 1 else "instalações"


def _reais(v: Decimal) -> str:
    return f"{v:,.0f}".replace(",", ".")
