"""Infraestrutura: os tipos, o rack, as portas, o mapa e a vinda de Computadores."""
from __future__ import annotations

import ipaddress
import re
from collections import defaultdict
from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import event, or_, select, update
from sqlalchemy.orm import Session, object_session, selectinload

from app.core.permissoes import pode_inventario
from app.models.core import Ativo, Localizacao, Usuario
from app.models.enums import Dominio, StatusAtivo
from app.models.impressora import AtivoImpressora
from app.models.infraestrutura import AtivoInfra, PortaInfra
from app.models.ti import AtivoTI
from app.services.audit_service import audit
from app.services.smartphones import ACAO_MUDANCA, levar_cadastros
from app.services.tipo_equipamento import tipo_por_texto

# Os campos próprios de cada tipo e o que cada um aceita. Os nomes que a pessoa
# lê ficam na tela (`views/infraestrutura.js`).
TIPOS: dict[str, dict[str, str]] = {
    "switch": {"portas": "inteiro", "portas_fibra": "inteiro", "velocidade": "texto", "poe": "sim_nao", "poe_w": "inteiro"},
    "roteador": {"portas": "inteiro", "velocidade": "texto"},
    "firewall": {"portas": "inteiro", "licenca": "texto", "licenca_ate": "data"},
    "access_point": {"redes": "texto", "padrao": "texto"},
    "servidor": {"processador": "texto", "ram_gb": "inteiro", "discos": "texto", "sistema": "texto", "funcao": "texto",
                 "importancia": "importancia", "backup": "texto"},
    "storage": {"capacidade_tb": "numero", "discos": "texto", "raid": "texto"},
    "nobreak": {"potencia_va": "inteiro", "autonomia_min": "inteiro", "baterias": "inteiro", "bateria_troca": "data",
                "bateria_ate": "data"},
    "pdu": {"tomadas": "inteiro", "corrente_a": "inteiro"},
    "camera": {"aponta": "texto", "resolucao": "texto", "gravador": "texto"},
    "gravador": {"canais": "inteiro", "capacidade_tb": "numero", "dias_gravacao": "inteiro"},
    "patch_panel": {"portas": "inteiro"},
    "rack": {"peso_max_kg": "inteiro"},
    "outro": {"descricao": "texto"},
}
# O nome escrito em relatório, planilha e mensagem.
ROTULO_TIPO = {
    "switch": "Switch", "roteador": "Roteador", "firewall": "Firewall", "access_point": "Access point", "servidor": "Servidor",
    "storage": "Storage", "nobreak": "Nobreak", "pdu": "Régua de energia", "camera": "Câmera", "gravador": "Gravador",
    "patch_panel": "Patch panel", "rack": "Rack", "outro": "Outro",
}
COM_PORTAS = frozenset({"switch", "roteador", "firewall", "patch_panel"})
FONTES_DE_ENERGIA = frozenset({"nobreak", "pdu"})
FORA_DO_RACK = frozenset({"rack", "access_point", "camera"})
GRUPOS = {"rede": ("switch", "roteador", "firewall", "access_point", "patch_panel"), "servidores": ("servidor", "storage"),
          "energia": ("nobreak", "pdu"), "cameras": ("camera", "gravador")}
MAX_PORTAS = 576
DIAS_DE_AVISO = 60
ALTURA_PADRAO_RACK = 42
# O que `tipo_equipamento` reconhece no texto do cadastro e o tipo daqui.
_DO_TEXTO = {"ap": "access_point", "antenna": "access_point", "camera": "camera", "firewall": "firewall", "switch": "switch",
             "router": "roteador", "rack": "rack", "nobreak": "nobreak", "server": "servidor"}


def limpar_mac(valor: str | None) -> str | None:
    """"AA:BB:CC:DD:EE:FF", venha como vier. Vazio vira nulo."""
    if not (valor or "").strip():
        return None
    digitos = re.sub(r"[\s:.\-]", "", valor or "").upper()
    if not re.fullmatch(r"[0-9A-F]{12}", digitos):
        raise ValueError("O endereço MAC tem 12 letras e números. Ex.: 02:00:5E:10:00:01")
    return ":".join(digitos[i:i + 2] for i in range(0, 12, 2))


def limpar_ip(valor: str | None) -> str | None:
    if not (valor or "").strip():
        return None
    try:
        return str(ipaddress.ip_address((valor or "").strip()))
    except ValueError:
        raise ValueError("Endereço IP inválido. Ex.: 192.0.2.10") from None


def limpar_dados(tipo: str, dados: dict[str, Any] | None) -> dict[str, Any] | None:
    """Só os campos daquele tipo, cada um no formato certo."""
    saida: dict[str, Any] = {}
    for campo, formato in TIPOS[tipo].items():
        valor = (dados or {}).get(campo)
        if isinstance(valor, str):
            valor = valor.strip()
        if valor in (None, ""):
            continue
        try:
            if formato in ("inteiro", "numero"):
                numero = float(str(valor).replace(",", "."))
                if not 0 <= numero <= 10_000_000:
                    raise ValueError
                saida[campo] = int(numero) if formato == "inteiro" else numero
            elif formato == "data":
                saida[campo] = date.fromisoformat(str(valor)[:10]).isoformat()
            elif formato == "sim_nao":
                saida[campo] = valor is True or str(valor).lower() in ("true", "sim", "1")
            elif formato == "importancia":
                if valor not in ("alta", "media", "baixa"):
                    raise ValueError
                saida[campo] = valor
            else:
                saida[campo] = str(valor)[:300]
        except (ValueError, OverflowError):
            raise HTTPException(400, f"Valor inválido no campo {campo.replace('_', ' ')}.") from None
    if saida.get("portas", 0) > MAX_PORTAS:
        raise HTTPException(400, f"O número de portas vai até {MAX_PORTAS}.")
    return saida or None


# ---------------------------------------------------------------------------
# Cadastro
# ---------------------------------------------------------------------------
def aplicar_ficha(db: Session, ativo: Ativo, ficha: Any) -> None:
    dados = ficha.model_dump()
    try:
        dados["ip"], dados["mac"] = limpar_ip(ficha.ip), limpar_mac(ficha.mac)
    except ValueError as erro:
        raise HTTPException(400, str(erro)) from None
    dados["dados"] = limpar_dados(ficha.tipo, ficha.dados)
    if ficha.tipo == "rack":
        dados.update(rack_id=None, rack_u=None, energia_id=None, altura_u=ficha.altura_u or ALTURA_PADRAO_RACK)
    elif ficha.tipo in FORA_DO_RACK:
        dados.update(rack_id=None, rack_u=None)
    if not dados["rack_id"]:
        dados["rack_u"] = None
    antes = ativo.infra
    if antes is not None and antes.tipo == "rack" and (ficha.tipo != "rack" or dados["altura_u"] < (antes.altura_u or 0)):
        _conferir_rack_reduzido(db, ativo.id, dados["altura_u"] if ficha.tipo == "rack" else 0)
    if antes is not None and antes.tipo in FONTES_DE_ENERGIA and ficha.tipo not in FONTES_DE_ENERGIA and _alimenta(db, ativo.id):
        raise HTTPException(409, "Há equipamentos ligados nele. Troque a energia deles antes de mudar o tipo.")
    if dados["rack_id"]:
        conferir_vaga(db, ativo, dados["rack_id"], dados["rack_u"], dados["altura_u"])
    if dados["energia_id"]:
        _conferir_energia(db, ativo, dados["energia_id"])
    if ativo.infra is None:
        ativo.infra = AtivoInfra()
    for campo, valor in dados.items():
        setattr(ativo.infra, campo, valor)


def _da_planta(db: Session, ativo_id: int, planta_id: int | None) -> Ativo | None:
    return db.scalar(select(Ativo).where(Ativo.id == ativo_id, Ativo.planta_id == planta_id, Ativo.deleted_at.is_(None),
                                         Ativo.dominio == Dominio.INFRA).options(selectinload(Ativo.infra)))


def _no_rack(rack_id: int):
    return (select(Ativo).join(AtivoInfra, AtivoInfra.ativo_id == Ativo.id)
            .where(AtivoInfra.rack_id == rack_id, Ativo.deleted_at.is_(None), Ativo.status != StatusAtivo.DESCARTADO)
            .options(selectinload(Ativo.infra)))


def nome_de(ativo: Ativo) -> str:
    return (ativo.infra.nome if ativo.infra else None) or " ".join(filter(None, [ativo.marca, ativo.modelo])) or codigo_de(ativo)


def codigo_de(ativo: Ativo) -> str:
    return ativo.patrimonio or ativo.numero_serie or f"#{ativo.id}"


def conferir_vaga(db: Session, ativo: Ativo, rack_id: int, posicao: int | None, altura: int | None) -> None:
    """Dois equipamentos não ocupam o mesmo lugar no rack."""
    # A trava evita que duas pessoas ocupem a mesma posição ao mesmo tempo.
    db.scalar(select(Ativo.id).where(Ativo.id == rack_id).with_for_update())
    rack = _da_planta(db, rack_id, ativo.planta_id)
    if rack is None or rack.infra is None or rack.infra.tipo != "rack" or rack.id == ativo.id:
        raise HTTPException(400, "Escolha um rack desta planta.")
    if posicao is None:
        return
    total, topo = rack.infra.altura_u or ALTURA_PADRAO_RACK, posicao + (altura or 1) - 1
    if topo > total:
        raise HTTPException(409, f"Não cabe: o {codigo_de(rack)} vai até U{total}.")
    for outro in db.scalars(_no_rack(rack_id).where(Ativo.id != (ativo.id or 0), AtivoInfra.rack_u.is_not(None))):
        fim = outro.infra.rack_u + (outro.infra.altura_u or 1) - 1
        if posicao <= fim and topo >= outro.infra.rack_u:
            lugar = f"U{fim}" if fim == outro.infra.rack_u else f"U{outro.infra.rack_u} a U{fim}"
            raise HTTPException(409, f"Posição ocupada: {nome_de(outro)} está em {lugar}.")


def _conferir_rack_reduzido(db: Session, rack_id: int, altura: int) -> None:
    for outro in db.scalars(_no_rack(rack_id)):
        if not altura or (outro.infra.rack_u and outro.infra.rack_u + (outro.infra.altura_u or 1) - 1 > altura):
            raise HTTPException(409, f"Tire antes {nome_de(outro)} do rack.")


def _alimenta(db: Session, ativo_id: int) -> bool:
    return db.scalar(select(AtivoInfra.ativo_id).join(Ativo, Ativo.id == AtivoInfra.ativo_id)
                     .where(AtivoInfra.energia_id == ativo_id, Ativo.deleted_at.is_(None)).limit(1)) is not None


def _conferir_energia(db: Session, ativo: Ativo, energia_id: int) -> None:
    fonte = _da_planta(db, energia_id, ativo.planta_id)
    if fonte is None or fonte.infra is None or fonte.infra.tipo not in FONTES_DE_ENERGIA:
        raise HTTPException(400, "Escolha um nobreak ou uma régua desta planta.")
    # Régua ligada em nobreak é normal; em círculo, não.
    vistos = {ativo.id}
    while fonte is not None:
        if fonte.id in vistos:
            raise HTTPException(400, "A energia deu a volta: um equipamento não pode alimentar a si mesmo.")
        vistos.add(fonte.id)
        fonte = _da_planta(db, fonte.infra.energia_id, ativo.planta_id) if fonte.infra.energia_id else None


def soltar(db: Session, ativo: Ativo) -> None:
    """Saiu do lugar (transferido, descartado ou excluído): sai do rack, da tomada e das portas."""
    if ativo.infra is not None:
        ativo.infra.rack_id = ativo.infra.rack_u = ativo.infra.energia_id = None
    with db.no_autoflush:
        db.execute(update(AtivoInfra).where(AtivoInfra.rack_id == ativo.id).values(rack_id=None, rack_u=None))
        db.execute(update(AtivoInfra).where(AtivoInfra.energia_id == ativo.id).values(energia_id=None))
        db.execute(update(PortaInfra).where(or_(PortaInfra.ligado_em_id == ativo.id, PortaInfra.ativo_id == ativo.id))
                   .values(ligado_em_id=None))
        db.execute(update(PortaInfra).where(or_(PortaInfra.lida_ligado_em_id == ativo.id, PortaInfra.ativo_id == ativo.id))
                   .values(lida_ligado_em_id=None, lida_vizinho=None, lida_em_uso=None, lida_macs=None, lida_em=None))


@event.listens_for(Ativo.status, "set", active_history=True)
def _ao_descartar(ativo: Ativo, novo: Any, antigo: Any, _evento: Any) -> None:
    """Vale para todo caminho de descarte: ficha, lote e termo."""
    if novo == StatusAtivo.DESCARTADO and isinstance(antigo, StatusAtivo) and antigo != novo and (db := object_session(ativo)):
        soltar(db, ativo)


# ---------------------------------------------------------------------------
# Leitura para as telas
# ---------------------------------------------------------------------------
def da_planta(db: Session, planta_id: int | None, *, descartados: bool = False) -> list[Ativo]:
    consulta = (select(Ativo).where(Ativo.deleted_at.is_(None), Ativo.dominio == Dominio.INFRA)
                .options(selectinload(Ativo.infra)).order_by(Ativo.patrimonio, Ativo.id))
    if not descartados:
        consulta = consulta.where(Ativo.status != StatusAtivo.DESCARTADO)
    if planta_id is not None:
        consulta = consulta.where(Ativo.planta_id == planta_id)
    return list(db.scalars(consulta))


def resumo_de(ativo: Ativo) -> dict[str, Any]:
    f = ativo.infra
    return {"id": ativo.id, "codigo": codigo_de(ativo), "nome": nome_de(ativo), "tipo": f.tipo if f else "outro",
            "modelo": " ".join(filter(None, [ativo.marca, ativo.modelo])) or None, "status": ativo.status.value,
            "ip": f.ip if f else None, "rack_u": f.rack_u if f else None, "altura_u": (f.altura_u if f else None) or 1,
            "rack_id": f.rack_id if f else None, "energia_id": f.energia_id if f else None,
            "peso_kg": f.peso_kg if f else None, "consumo_w": f.consumo_w if f else None,
            "portas": (f.dados or {}).get("portas") if f else None}


def prazos(ativo: Ativo, dias: int = DIAS_DE_AVISO) -> list[dict[str, Any]]:
    """O que venceu ou vence logo: bateria, licença e suporte."""
    if ativo.infra is None or ativo.status == StatusAtivo.DESCARTADO:
        return []
    dados, saida = ativo.infra.dados or {}, []
    for chave, ate in (("bateria", dados.get("bateria_ate")), ("licenca", dados.get("licenca_ate")), ("suporte", ativo.infra.suporte_ate)):
        if ate:
            quando = ate if isinstance(ate, date) else date.fromisoformat(ate)
            faltam = (quando - date.today()).days
            if faltam <= dias:
                saida.append({"qual": chave, "ate": quando, "dias": faltam})
    return saida


_PENDENCIAS = {"bateria": "Baterias de nobreak para trocar", "licenca": "Licenças de firewall vencendo", "suporte": "Suporte de equipamento vencendo"}


def pendencias(db: Session, planta_id: int | None) -> list[dict[str, Any]]:
    """O que pede ação, no formato da tela inicial."""
    por: dict[str, list[tuple[Ativo, int]]] = defaultdict(list)
    for a in da_planta(db, planta_id):
        for p in prazos(a):
            por[p["qual"]].append((a, p["dias"]))
    return [{"tipo": "infra", "titulo": _PENDENCIAS[qual], "quantidade": len(itens), "acao": "Ver", "destino": "inventario",
             "detalhe": ", ".join(codigo_de(a) for a, _ in sorted(itens, key=lambda i: i[1])[:3]) + (f" e mais {len(itens) - 3}" if len(itens) > 3 else ""),
             "tom": "erro" if any(d < 0 for _, d in itens) else "aviso"} for qual, itens in por.items()]


def locais(db: Session, ativos: list[Ativo]) -> dict[int, str]:
    ids = {a.localizacao_id for a in ativos if a.localizacao_id}
    return dict(db.execute(select(Localizacao.id, Localizacao.nome).where(Localizacao.id.in_(ids))).all()) if ids else {}


def racks(db: Session, planta_id: int | None) -> list[dict[str, Any]]:
    todos = da_planta(db, planta_id)
    onde = locais(db, todos)
    dentro: dict[int, list[Ativo]] = defaultdict(list)
    for a in todos:
        if a.infra and a.infra.rack_id:
            dentro[a.infra.rack_id].append(a)
    por_id = {a.id: a for a in todos}
    saida = []
    for rack in (a for a in todos if a.infra and a.infra.tipo == "rack"):
        itens = dentro[rack.id]
        total = rack.infra.altura_u or ALTURA_PADRAO_RACK
        usadas = sum(a.infra.altura_u or 1 for a in itens if a.infra.rack_u)
        fontes = {a.infra.energia_id for a in itens if a.infra.energia_id}
        saida.append({
            **resumo_de(rack), "local": onde.get(rack.localizacao_id), "total_u": total, "usadas_u": usadas, "livres_u": total - usadas,
            "peso_total": round(sum(a.infra.peso_kg or 0 for a in itens), 1), "peso_max": (rack.infra.dados or {}).get("peso_max_kg"),
            "consumo_total": sum(a.infra.consumo_w or 0 for a in itens),
            "energia": sorted(codigo_de(por_id[i]) for i in fontes if i in por_id),
            "itens": sorted((resumo_de(a) for a in itens), key=lambda i: (-(i["rack_u"] or 0), i["codigo"])),
        })
    return saida


# ---------------------------------------------------------------------------
# Portas
# ---------------------------------------------------------------------------
def alvo_da_porta(porta: PortaInfra) -> int | None:
    """O que a pessoa preencheu vale mais do que a leitura."""
    if porta.ligado_em_id or porta.ligado_em_texto:
        return porta.ligado_em_id
    return porta.lida_ligado_em_id


def resumos_visiveis(db: Session, ids: set[int], user: Usuario) -> dict[int, dict[str, Any]]:
    """Código e nome dos equipamentos ligados, só dos inventários que a conta abre."""
    if not ids:
        return {}
    saida = {}
    consulta = (select(Ativo).where(Ativo.id.in_(ids), Ativo.deleted_at.is_(None))
                .options(selectinload(Ativo.infra), selectinload(Ativo.ti), selectinload(Ativo.impressora)))
    for a in db.scalars(consulta):
        if pode_inventario(user, a.dominio.value):
            nome = nome_de(a) if a.dominio == Dominio.INFRA else a.hostname or " ".join(filter(None, [a.marca, a.modelo]))
            saida[a.id] = {"id": a.id, "codigo": codigo_de(a), "nome": nome or codigo_de(a), "dominio": a.dominio.value,
                           "tipo": a.infra.tipo if a.infra else None}
    return saida


def portas_de(db: Session, ativo: Ativo, user: Usuario) -> list[dict[str, Any]]:
    """Todas as portas, na ordem, com as que nunca foram preenchidas."""
    if ativo.infra is None or ativo.infra.tipo not in COM_PORTAS:
        return []
    gravadas = {p.numero: p for p in db.scalars(select(PortaInfra).where(PortaInfra.ativo_id == ativo.id))}
    # Quem aponta para cá também ocupa um cabo: aparece como "chega de".
    chegam: list[PortaInfra] = [p for p in db.scalars(select(PortaInfra).where(PortaInfra.ativo_id != ativo.id, or_(
        PortaInfra.ligado_em_id == ativo.id, PortaInfra.lida_ligado_em_id == ativo.id))) if alvo_da_porta(p) == ativo.id]
    ids = {i for p in gravadas.values() for i in (p.ligado_em_id, p.lida_ligado_em_id) if i} | {p.ativo_id for p in chegam}
    nomes = resumos_visiveis(db, ids, user)
    total = max([(ativo.infra.dados or {}).get("portas") or 0, *gravadas], default=0)
    saida = []
    for numero in range(1, min(total, MAX_PORTAS) + 1):
        p = gravadas.get(numero)
        if p is None:
            saida.append({"numero": numero, "situacao": "livre"})
            continue
        manual = bool(p.ligado_em_id or p.ligado_em_texto)
        alvo = alvo_da_porta(p)
        # Ligada a algo de um inventário que a conta não abre: só dizemos que está em uso.
        texto = p.ligado_em_texto or (None if manual else p.lida_vizinho)
        situacao = "desativada" if p.desativada else "em_uso" if alvo or texto or p.lida_em_uso else "livre"
        saida.append({
            "numero": numero, "situacao": situacao, "ligado_em": nomes.get(alvo) if alvo else None, "texto": texto,
            "oculto": bool(alvo and alvo not in nomes), "manual": manual, "ponto": p.ponto, "vlan": p.vlan or p.lida_vlan, "vlan_manual": p.vlan,
            "observacao": p.observacao, "desativada": p.desativada, "nome": p.lida_nome, "velocidade": p.lida_velocidade,
            "macs": p.lida_macs or [], "lida_em": p.lida_em, "lida_em_uso": p.lida_em_uso,
        })
    for p in chegam:
        if p.ativo_id in nomes:
            saida.append({"numero": None, "situacao": "chega", "ligado_em": nomes[p.ativo_id], "porta": p.numero})
    return saida


def onde_esta_ligado(db: Session, ativo: Ativo, user: Usuario) -> list[dict[str, Any]]:
    """As portas que apontam para este equipamento."""
    portas = [p for p in db.scalars(select(PortaInfra).where(or_(PortaInfra.ligado_em_id == ativo.id, PortaInfra.lida_ligado_em_id == ativo.id))
                                    .order_by(PortaInfra.ativo_id, PortaInfra.numero)) if alvo_da_porta(p) == ativo.id]
    nomes = resumos_visiveis(db, {p.ativo_id for p in portas}, user)
    return [{"equipamento": nomes[p.ativo_id], "porta": p.numero} for p in portas if p.ativo_id in nomes]


def procurar(db: Session, busca: str, planta_id: int | None, user: Usuario) -> list[dict[str, Any]]:
    termo = f"%{busca.strip()}%"
    consulta = (select(Ativo.id).outerjoin(AtivoTI, AtivoTI.ativo_id == Ativo.id).outerjoin(AtivoImpressora, AtivoImpressora.ativo_id == Ativo.id)
                .outerjoin(AtivoInfra, AtivoInfra.ativo_id == Ativo.id)
                .where(Ativo.deleted_at.is_(None), Ativo.status != StatusAtivo.DESCARTADO,
                       Ativo.dominio.in_([d for d in Dominio if pode_inventario(user, d.value)]),
                       or_(*(c.ilike(termo) for c in (Ativo.patrimonio, Ativo.numero_serie, Ativo.modelo, AtivoTI.hostname, AtivoTI.ip,
                                                      AtivoImpressora.hostname, AtivoImpressora.ip, AtivoInfra.nome, AtivoInfra.ip))))
                .order_by(Ativo.patrimonio, Ativo.id).limit(12))
    if planta_id is not None:
        consulta = consulta.where(Ativo.planta_id == planta_id)
    ids = list(db.scalars(consulta))
    nomes = resumos_visiveis(db, set(ids), user)
    return [nomes[i] for i in ids if i in nomes]


def gravar_porta(db: Session, ativo: Ativo, numero: int, dados: dict[str, Any], user: Usuario) -> PortaInfra:
    if ativo.infra is None or ativo.infra.tipo not in COM_PORTAS:
        raise HTTPException(400, "Este equipamento não tem portas.")
    porta = db.scalar(select(PortaInfra).where(PortaInfra.ativo_id == ativo.id, PortaInfra.numero == numero))
    if porta is None and numero > ((ativo.infra.dados or {}).get("portas") or 0):
        raise HTTPException(404, "Esta porta não existe. Confira quantas portas estão na ficha.")
    alvo = dados.get("ligado_em_id")
    if alvo:
        outro = db.scalar(select(Ativo).where(Ativo.id == alvo, Ativo.deleted_at.is_(None), Ativo.planta_id == ativo.planta_id))
        if outro is None or outro.id == ativo.id or not pode_inventario(user, outro.dominio.value):
            raise HTTPException(400, "Escolha um equipamento desta planta.")
        dados["ligado_em_texto"] = None
    if porta is None:
        porta = PortaInfra(ativo_id=ativo.id, numero=numero)
        db.add(porta)
    for campo, valor in dados.items():
        setattr(porta, campo, valor)
    db.flush()
    return porta


def mapa_da_rede(db: Session, planta_id: int | None, user: Usuario) -> dict[str, Any]:
    """Os equipamentos de rede e os cabos entre eles; o resto vira uma contagem por equipamento."""
    ativos = {a.id: a for a in da_planta(db, planta_id)}
    pontas: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    ligacoes: dict[tuple[int, int], dict[str, Any]] = {}
    consulta = select(PortaInfra).where(PortaInfra.ativo_id.in_(ativos), PortaInfra.desativada.is_(False)) if ativos else None
    portas = list(db.scalars(consulta)) if consulta is not None else []
    dominios = dict(db.execute(select(Ativo.id, Ativo.dominio).where(
        Ativo.id.in_({i for p in portas if (i := alvo_da_porta(p))}), Ativo.deleted_at.is_(None))).all()) if portas else {}
    for p in portas:
        alvo = alvo_da_porta(p)
        if alvo in ativos:
            par = (min(p.ativo_id, alvo), max(p.ativo_id, alvo))
            cabo = ligacoes.setdefault(par, {"de": par[0], "para": par[1], "portas": {}, "manual": False})
            cabo["portas"].setdefault(str(p.ativo_id), []).append(p.numero)
            cabo["manual"] = cabo["manual"] or bool(p.ligado_em_id)
        elif alvo in dominios and pode_inventario(user, dominios[alvo].value):
            pontas[p.ativo_id][dominios[alvo].value] += 1
        elif p.ligado_em_texto or p.lida_vizinho or p.lida_em_uso or alvo:
            pontas[p.ativo_id]["outros"] += 1
    ligados = {i for par in ligacoes for i in par} | set(pontas)
    rede = [a for a in ativos.values() if a.id in ligados or (a.infra and a.infra.tipo in ("switch", "roteador", "firewall"))]
    return {"nos": [{**resumo_de(a), "pontas": dict(pontas.get(a.id, {}))} for a in rede], "ligacoes": list(ligacoes.values()),
            "fora": len([a for a in ativos.values() if a.infra and a.infra.tipo not in ("rack", "nobreak", "pdu", "patch_panel")]) -
            len([a for a in rede if a.infra and a.infra.tipo not in ("rack", "nobreak", "pdu", "patch_panel")])}


def mapa_da_energia(db: Session, planta_id: int | None) -> dict[str, Any]:
    """Quem alimenta quem: o que cai junto se um nobreak falhar."""
    ativos = {a.id: a for a in da_planta(db, planta_id)}
    ligacoes = [{"de": a.infra.energia_id, "para": a.id, "portas": {}, "manual": True}
                for a in ativos.values() if a.infra and a.infra.energia_id in ativos]
    ligados = {i for c in ligacoes for i in (c["de"], c["para"])}
    nos = [a for a in ativos.values() if a.id in ligados or (a.infra and a.infra.tipo in FONTES_DE_ENERGIA)]
    return {"nos": [{**resumo_de(a), "pontas": {}} for a in nos], "ligacoes": ligacoes, "fora": 0}


def por_mac(db: Session, macs: set[str], planta_id: int) -> dict[str, int]:
    """MAC → equipamento já cadastrado na planta, de qualquer inventário."""
    if not macs:
        return {}
    limpo = {re.sub(r"[^0-9A-F]", "", m.upper()): m for m in macs}
    saida: dict[str, int] = {}
    for modelo, coluna in ((AtivoTI, AtivoTI.mac_address), (AtivoInfra, AtivoInfra.mac)):
        linhas = db.execute(select(Ativo.id, coluna).join(modelo, modelo.ativo_id == Ativo.id).where(
            Ativo.deleted_at.is_(None), Ativo.planta_id == planta_id, Ativo.status != StatusAtivo.DESCARTADO, coluna.is_not(None)))
        for ativo_id, mac in linhas:
            chave = re.sub(r"[^0-9A-F]", "", (mac or "").upper())
            if chave in limpo:
                saida[limpo[chave]] = ativo_id
    return saida


def por_ip(db: Session, ip: str | None, planta_id: int) -> int | None:
    if not ip:
        return None
    for modelo in (AtivoInfra, AtivoImpressora):
        achado = db.scalar(select(Ativo.id).join(modelo, modelo.ativo_id == Ativo.id).where(
            modelo.ip == ip, Ativo.deleted_at.is_(None), Ativo.planta_id == planta_id, Ativo.status != StatusAtivo.DESCARTADO).limit(1))
        if achado:
            return achado
    return None


# ---------------------------------------------------------------------------
# Trazer de Computadores
# ---------------------------------------------------------------------------
def tipo_infra(categoria: str | None, modelo: str | None, marca: str | None) -> str | None:
    achado = tipo_por_texto(categoria, modelo, marca)
    texto = f"{categoria or ''} {modelo or ''}".lower()
    if achado == "rack" and "patch" in texto:
        return "patch_panel"
    if achado == "camera" and re.search(r"\b[dn]vr\b|gravador", texto):
        return "gravador"
    if achado == "server" and re.search(r"storage|\bnas\b", texto):
        return "storage"
    return _DO_TEXTO.get(achado)


def _em_computadores(planta_id: int | None) -> Any:
    consulta = (select(Ativo).outerjoin(AtivoTI, AtivoTI.ativo_id == Ativo.id)
                .where(Ativo.deleted_at.is_(None), Ativo.dominio == Dominio.TI, Ativo.status != StatusAtivo.DESCARTADO,
                       # Com o Agente instalado, a ficha é atualizada por ele em Computadores.
                       AtivoTI.inventario_em.is_(None))
                .options(selectinload(Ativo.categoria), selectinload(Ativo.ti)).order_by(Ativo.patrimonio, Ativo.id))
    return consulta if planta_id is None else consulta.where(Ativo.planta_id == planta_id)


def _tipo_reconhecido(ativo: Ativo) -> str | None:
    return tipo_infra(ativo.categoria.nome if ativo.categoria else None, ativo.modelo, ativo.marca)


def candidatos(db: Session, planta_id: int | None) -> list[tuple[Ativo, str]]:
    """O que é de infraestrutura e ainda está em Computadores, com o tipo de cada um."""
    return [(a, tipo) for a in db.scalars(_em_computadores(planta_id)) if (tipo := _tipo_reconhecido(a))]


def procurar_em_computadores(db: Session, planta_id: int | None, busca: str) -> list[tuple[Ativo, str | None]]:
    """Qualquer equipamento de Computadores, para quem não foi reconhecido pelo nome."""
    campos = (Ativo.patrimonio, Ativo.numero_serie, Ativo.modelo, Ativo.marca, AtivoTI.hostname)
    consulta = _em_computadores(planta_id).where(or_(*(c.icontains(busca, autoescape=True) for c in campos))).limit(20)
    return [(a, _tipo_reconhecido(a)) for a in db.scalars(consulta)]


def trazer(db: Session, ids: list[int], planta_id: int | None, user: Usuario, ip: str | None, tipos: dict[int, str] | None = None) -> int:
    """Muda de inventário. O registro é o mesmo: histórico, manutenções e anexos continuam."""
    na_mao = tipos or {}
    escolhidos = [(a, tipo) for a in db.scalars(_em_computadores(planta_id).where(Ativo.id.in_(ids)))
                  if (tipo := na_mao.get(a.id) or _tipo_reconhecido(a))]
    if len(escolhidos) != len(set(ids)):
        raise HTTPException(409, "A lista mudou. Abra de novo e confira os equipamentos.")
    categorias = {a.categoria for a, _ in escolhidos if a.categoria is not None}
    for ativo, tipo in escolhidos:
        ficha = ativo.ti
        antes = {k: v for k in ("hostname", "mac_address", "ip", "so", "cpu", "ram_gb", "armazenamento_gb")
                 if (v := getattr(ficha, k, None)) not in (None, "")}
        nova = AtivoInfra(tipo=tipo, nome=antes.get("hostname"), altura_u=ALTURA_PADRAO_RACK if tipo == "rack" else None)
        for destino, limpar, valor in (("ip", limpar_ip, antes.get("ip")), ("mac", limpar_mac, antes.get("mac_address"))):
            try:
                setattr(nova, destino, limpar(valor))
            except ValueError:
                pass  # fica no histórico, em `ficha`
        if tipo == "servidor":
            disco = antes.get("armazenamento_gb")
            nova.dados = limpar_dados(tipo, {"processador": antes.get("cpu"), "ram_gb": antes.get("ram_gb"), "sistema": antes.get("so"),
                                             "discos": f"{disco} GB" if disco else None})
        ativo.infra = nova
        ativo.ti = None
        ativo.dominio = Dominio.INFRA
        audit(db, user, ACAO_MUDANCA, "ativo", ativo.id, ip=ip, diff={"de": "ti", "para": "infra", "ficha": antes})
    db.flush()
    levar_cadastros(db, categorias, Dominio.INFRA)
    return len(escolhidos)
