"""Descoberta automática da rede: um extra do inventário de Infraestrutura.

Nasce **desligada** e o cadastro na mão não depende dela. Ligada, começa pelo
switch informado, lê as portas por SNMP e segue os vizinhos (LLDP e CDP). O que
acha vira uma lista para aprovar, e o que lê das portas fica em colunas próprias:
nunca apaga o que alguém digitou. Só lê; nada é alterado nos equipamentos.

Só endereços internos são consultados: a comunidade SNMP não sai da rede da
empresa nem que um vizinho anuncie um endereço da internet.
"""
from __future__ import annotations

import ipaddress
import logging
import re
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.core import segredos
from app.database import SessionLocal
from app.models.core import Ativo
from app.models.infraestrutura import AchadoInfra, AtivoInfra, DescobertaInfra, PortaInfra
from app.services import infraestrutura as infra
from app.services import snmp_service

log = logging.getLogger("nexus.infra")

MAX_EQUIPAMENTOS = 200
MAX_LINHAS = 20_000
PRAZO_POR_EQUIPAMENTO = 90
# Uma leitura parada há mais tempo que isto morreu com o servidor.
LEITURA_PERDIDA = timedelta(hours=1)
# Acima disso, atrás da porta há outro switch ou um roteador sem fio.
MACS_DE_UM_APARELHO = 3

SISTEMA = {"descricao": "1.3.6.1.2.1.1.1.0", "nome": "1.3.6.1.2.1.1.5.0"}
TABELAS = {
    "if_descr": "1.3.6.1.2.1.2.2.1.2", "if_tipo": "1.3.6.1.2.1.2.2.1.3", "if_mac": "1.3.6.1.2.1.2.2.1.6",
    "if_situacao": "1.3.6.1.2.1.2.2.1.8", "if_nome": "1.3.6.1.2.1.31.1.1.1.1", "if_mbps": "1.3.6.1.2.1.31.1.1.1.15",
    "ponte_if": "1.3.6.1.2.1.17.1.4.1.2", "mac_porta": "1.3.6.1.2.1.17.4.3.1.2", "mac_porta_vlan": "1.3.6.1.2.1.17.7.1.2.2.1.2",
    "vlan_porta": "1.3.6.1.2.1.17.7.1.4.5.1.1", "vlan_cisco": "1.3.6.1.4.1.9.9.68.1.2.2.1.2",
    "serie": "1.3.6.1.2.1.47.1.1.1.1.11",
    "lldp_chassi": "1.0.8802.1.1.2.1.4.1.1.5", "lldp_nome": "1.0.8802.1.1.2.1.4.1.1.9", "lldp_descr": "1.0.8802.1.1.2.1.4.1.1.10",
    "lldp_faz": "1.0.8802.1.1.2.1.4.1.1.12", "lldp_ip": "1.0.8802.1.1.2.1.4.2.1.3", "lldp_porta_local": "1.0.8802.1.1.2.1.3.7.1.3",
    "cdp_ip": "1.3.6.1.4.1.9.9.23.1.2.1.1.4", "cdp_nome": "1.3.6.1.4.1.9.9.23.1.2.1.1.6", "cdp_modelo": "1.3.6.1.4.1.9.9.23.1.2.1.1.8",
    "cdp_faz": "1.3.6.1.4.1.9.9.23.1.2.1.1.9",
}
_VLANS_CISCO = "1.3.6.1.4.1.9.9.46.1.3.1.1.2"
# Interfaces que não são uma porta do painel.
_NAO_E_PORTA = re.compile(r"vlan|mgmt|management|loopback|null|cpu|port-channel|^po\d|^lo\d*$|^bvi|^(fa|fastethernet|gi|gigabitethernet)0$", re.I)


@dataclass
class Vizinho:
    nome: str | None = None
    ip: str | None = None
    mac: str | None = None
    descricao: str | None = None
    # rede | access_point | outro
    papel: str = "outro"


@dataclass
class Porta:
    numero: int
    nome: str
    em_uso: bool
    velocidade: int | None = None
    vlan: int | None = None
    macs: list[str] = field(default_factory=list)
    vizinho: Vizinho | None = None


@dataclass
class Leitura:
    ip: str
    nome: str | None
    descricao: str | None
    serie: str | None
    mac: str | None
    portas: list[Porta]


def interno(endereco: str | None) -> str | None:
    """O endereço, se for da rede interna."""
    try:
        ip = ipaddress.ip_address((endereco or "").strip())
    except ValueError:
        return None
    return str(ip) if ip.is_private and not (ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified) else None


# ---------------------------------------------------------------------------
# Tradução: função pura, testável sem rede
# ---------------------------------------------------------------------------
def _texto(valor: Any) -> str | None:
    if isinstance(valor, bytes):
        valor = valor.decode("utf-8", "ignore")
    limpo = "".join(c for c in str(valor if valor is not None else "") if c.isprintable() or c in "\r\n").strip()
    return re.sub(r"\s+", " ", limpo) or None


def _mac(valor: Any) -> str | None:
    if not isinstance(valor, bytes) or len(valor) != 6 or not any(valor):
        return None
    return ":".join(f"{b:02X}" for b in valor)


def _mac_do_indice(indice: str) -> str | None:
    partes = indice.split(".")[-6:]
    # O segundo bit do primeiro byte ligado é grupo (multicast), não aparelho.
    if len(partes) != 6 or int(partes[0]) & 1:
        return None
    return ":".join(f"{int(p):02X}" for p in partes)


def _inteiros(pares: list[tuple[str, Any]]) -> dict[str, int]:
    return {i: int(v) for i, v in pares if isinstance(v, int)}


def _papel_lldp(valor: Any) -> str:
    """Bits do LLDP: 2 ponte, 3 access point, 4 roteador, 5 telefone."""
    bits = valor[0] if isinstance(valor, bytes) and valor else 0
    if bits & 0x04:
        return "outro"  # telefone IP também se diz "ponte"
    return "access_point" if bits & 0x10 else "rede" if bits & 0x28 else "outro"


def _papel_cdp(valor: Any) -> str:
    """Bits do CDP: 0x01 roteador, 0x02 access point, 0x08 switch, 0x10 aparelho final, 0x80 telefone."""
    bits = int.from_bytes(valor[-4:], "big") if isinstance(valor, bytes) else 0
    return "outro" if bits & 0x90 else "rede" if bits & 0x09 else "access_point" if bits & 0x02 else "outro"


def interpretar(ip: str, sistema: dict[str, Any], tabelas: dict[str, list[tuple[str, Any]]]) -> Leitura:
    t = defaultdict(list, tabelas)
    tipos, nomes = _inteiros(t["if_tipo"]), {i: _texto(v) for i, v in t["if_nome"]}
    descricoes = {i: _texto(v) for i, v in t["if_descr"]}
    fisicas = sorted((i for i, tipo in tipos.items() if tipo in (6, 117) and not any(
        _NAO_E_PORTA.search(n) for n in (nomes.get(i), descricoes.get(i)) if n)), key=int)
    situacao, mbps = _inteiros(t["if_situacao"]), _inteiros(t["if_mbps"])
    portas = {i: Porta(numero=n, nome=nomes.get(i) or descricoes.get(i) or str(n), em_uso=situacao.get(i) == 1,
                       velocidade=mbps.get(i) or None if situacao.get(i) == 1 else None) for n, i in enumerate(fisicas, 1)}
    # A tabela de endereços fala em "porta da ponte"; aqui vira o índice da interface.
    ponte = {i: str(v) for i, v in _inteiros(t["ponte_if"]).items()}
    for i, vlan in _inteiros(t["vlan_porta"]).items():
        if (p := portas.get(ponte.get(i, i))) is not None:
            p.vlan = vlan
    for i, vlan in _inteiros(t["vlan_cisco"]).items():
        if (p := portas.get(i)) is not None:
            p.vlan = vlan
    for indice, porta in [*_inteiros(t["mac_porta"]).items(), *_inteiros(t["mac_porta_vlan"]).items()]:
        p, mac = portas.get(ponte.get(str(porta), str(porta))), _mac_do_indice(indice)
        if p is not None and mac and mac not in p.macs:
            p.macs.append(mac)
    _vizinhos_lldp(t, portas, ponte, nomes, descricoes)
    _vizinhos_cdp(t, portas)
    return Leitura(
        ip=ip, nome=_texto(sistema.get("nome")), descricao=_texto(sistema.get("descricao")),
        serie=next((s for _, v in sorted(t["serie"], key=lambda x: [int(n) for n in x[0].split(".")]) if (s := _texto(v))), None),
        mac=next((m for _, v in t["if_mac"] if (m := _mac(v))), None), portas=list(portas.values()))


def _vizinhos_lldp(t: dict, portas: dict[str, Porta], ponte: dict[str, str], nomes: dict, descricoes: dict) -> None:
    # O índice é tempo.porta_local.número; a porta local costuma ser a da ponte ou a da interface.
    por_nome = {n: i for tabela in (descricoes, nomes) for i, n in tabela.items() if n}
    locais = {i: _texto(v) for i, v in t["lldp_porta_local"]}
    achados: dict[str, Vizinho] = defaultdict(Vizinho)
    chave = lambda i: ".".join(i.split(".")[:3])  # noqa: E731
    for i, v in t["lldp_nome"]:
        achados[chave(i)].nome = _texto(v)
    for i, v in t["lldp_descr"]:
        achados[chave(i)].descricao = _texto(v)
    for i, v in t["lldp_chassi"]:
        achados[chave(i)].mac = _mac(v)
    for i, v in t["lldp_faz"]:
        achados[chave(i)].papel = _papel_lldp(v)
    for i, _ in t["lldp_ip"]:
        # tempo.porta.número.tipo(1 = IPv4).tamanho.a.b.c.d
        partes = i.split(".")
        if len(partes) == 9 and partes[3] == "1":
            achados[chave(i)].ip = interno(".".join(partes[5:]))
    for i, vizinho in achados.items():
        local = i.split(".")[1]
        p = portas.get(por_nome.get(locais.get(local) or "", "")) or portas.get(ponte.get(local, "")) or portas.get(local)
        # Na mesma porta, o equipamento de rede interessa mais do que um telefone.
        if p is not None and (p.vizinho is None or p.vizinho.papel == "outro"):
            p.vizinho = vizinho


def _vizinhos_cdp(t: dict, portas: dict[str, Porta]) -> None:
    achados: dict[str, Vizinho] = defaultdict(Vizinho)
    for i, v in t["cdp_nome"]:
        achados[i].nome = _texto(v)
    for i, v in t["cdp_modelo"]:
        achados[i].descricao = _texto(v)
    for i, v in t["cdp_ip"]:
        achados[i].ip = interno(".".join(map(str, v))) if isinstance(v, bytes) and len(v) == 4 else None
    for i, v in t["cdp_faz"]:
        achados[i].papel = _papel_cdp(v)
    for i, vizinho in achados.items():
        p = portas.get(i.split(".")[0])
        if p is None:
            continue
        if p.vizinho is None:
            p.vizinho = vizinho
        else:
            for campo in ("nome", "ip", "descricao"):
                setattr(p.vizinho, campo, getattr(p.vizinho, campo) or getattr(vizinho, campo))
            p.vizinho.papel = vizinho.papel if p.vizinho.papel == "outro" else p.vizinho.papel


# ---------------------------------------------------------------------------
# Rede
# ---------------------------------------------------------------------------
def ler_equipamento(ip: str, comunidade: str, *, porta: int = 161, timeout_s: int = 2) -> Leitura | None:
    """Lê um equipamento. `None` se ele não responder."""
    import asyncio

    from pysnmp.hlapi.v3arch.asyncio import (  # type: ignore
        CommunityData,
        ContextData,
        ObjectIdentity,
        ObjectType,
        SnmpEngine,
        UdpTransportTarget,
        bulk_walk_cmd,
        get_cmd,
    )

    def simples(valor: Any) -> Any:
        if hasattr(valor, "asOctets"):
            return bytes(valor.asOctets())
        try:
            return int(valor)
        except (TypeError, ValueError):
            return str(valor)

    async def tudo() -> Leitura | None:
        engine = SnmpEngine()
        try:
            alvo = await UdpTransportTarget.create((ip, porta), timeout=timeout_s, retries=1)

            async def varrer(prefixo: str, senha: str = comunidade) -> list[tuple[str, Any]]:
                linhas: list[tuple[str, Any]] = []
                passo = bulk_walk_cmd(engine, CommunityData(senha, mpModel=1), alvo, ContextData(), 0, 25,
                                      ObjectType(ObjectIdentity(prefixo)), lexicographicMode=False)
                try:
                    async for erro, erro_mib, _, var in passo:
                        if erro or erro_mib:
                            break
                        linhas += [(str(nome)[len(prefixo) + 1:], simples(v)) for nome, v in var if str(nome).startswith(prefixo + ".")]
                        if len(linhas) >= MAX_LINHAS:
                            break
                finally:
                    await passo.aclose()
                return linhas

            erro, erro_mib, _, var = await get_cmd(engine, CommunityData(comunidade, mpModel=1), alvo, ContextData(),
                                                   *(ObjectType(ObjectIdentity(o)) for o in SISTEMA.values()))
            if erro or erro_mib:
                return None
            sistema = {nome: simples(v[1]) for nome, v in zip(SISTEMA, var, strict=False)}
            tabelas: dict[str, list[tuple[str, Any]]] = {}
            try:
                async with asyncio.timeout(PRAZO_POR_EQUIPAMENTO):
                    for nome, prefixo in TABELAS.items():
                        tabelas[nome] = await varrer(prefixo)
                    if not tabelas["mac_porta"] and not tabelas["mac_porta_vlan"]:
                        # Cisco mais antigo guarda uma tabela de endereços por VLAN.
                        for indice, _ in (await varrer(_VLANS_CISCO))[:60]:
                            vlan = int(indice.split(".")[-1])
                            if vlan < 1002:
                                senha = f"{comunidade}@{vlan}"
                                tabelas["mac_porta"] += await varrer(TABELAS["mac_porta"], senha)
                                tabelas["ponte_if"] += await varrer(TABELAS["ponte_if"], senha)
            except TimeoutError:
                log.warning("Descoberta: %s demorou demais; ficou o que já tinha sido lido", ip)
            return interpretar(ip, sistema, tabelas)
        finally:
            engine.close_dispatcher()

    return asyncio.run(tudo())


# ---------------------------------------------------------------------------
# A volta completa
# ---------------------------------------------------------------------------
def agora() -> datetime:
    return datetime.now(timezone.utc)


def _utc(quando: datetime | None) -> datetime | None:
    return quando.replace(tzinfo=timezone.utc) if quando is not None and quando.tzinfo is None else quando


def lendo(cfg: DescobertaInfra) -> bool:
    return cfg.lendo_desde is not None and _utc(cfg.lendo_desde) > agora() - LEITURA_PERDIDA


def reservar(db: Session, planta_id: int) -> bool:
    """Marca a leitura como em andamento. Só um processo consegue."""
    momento = agora()
    feito = db.execute(update(DescobertaInfra).where(
        DescobertaInfra.planta_id == planta_id, DescobertaInfra.ligada.is_(True),
        or_(DescobertaInfra.lendo_desde.is_(None), DescobertaInfra.lendo_desde < momento - LEITURA_PERDIDA),
    ).values(lendo_desde=momento).execution_options(synchronize_session=False)).rowcount
    db.commit()
    return bool(feito)


def percorrer(inicio: str, comunidade: str, ler=ler_equipamento) -> tuple[dict[str, Leitura | None], dict[str, Vizinho]]:
    """A partir de um switch, os outros que ele enxerga."""
    lidos: dict[str, Leitura | None] = {}
    anunciados: dict[str, Vizinho] = {}
    fila = [inicio]
    while fila and len(lidos) < MAX_EQUIPAMENTOS:
        ip = fila.pop(0)
        if ip in lidos:
            continue
        try:
            lidos[ip] = ler(ip, comunidade)
        except snmp_service.SNMPIndisponivel:
            raise
        except Exception:  # noqa: BLE001 — um equipamento com defeito não para os outros
            log.warning("Descoberta: não foi possível ler %s", ip, exc_info=True)
            lidos[ip] = None
        for porta in lidos[ip].portas if lidos[ip] else []:
            v = porta.vizinho
            if v and v.ip and v.papel != "outro":
                anunciados.setdefault(v.ip, v)
                if v.papel == "rede" and v.ip not in lidos:
                    fila.append(v.ip)
    return lidos, anunciados


def executar(planta_id: int, ler=ler_equipamento) -> None:
    """A leitura, em segundo plano. A rede é consultada fora da transação do banco."""
    erro = None
    try:
        with SessionLocal() as db:
            cfg = db.get(DescobertaInfra, planta_id)
            if cfg is None or not cfg.ligada or not cfg.endereco:
                return
            inicio, comunidade = cfg.endereco, segredos.decifrar(cfg.comunidade_cifrada, cfg.comunidade_versao)
        if ler is ler_equipamento and not snmp_service.disponivel():
            erro = "A leitura por SNMP não está instalada neste servidor."
        elif not comunidade:
            erro = "Informe a senha de leitura (comunidade SNMP)."
        else:
            lidos, anunciados = percorrer(inicio, comunidade, ler)
            if lidos.get(inicio) is None:
                erro = f"O switch {inicio} não respondeu. Confira o IP, a senha de leitura e se o SNMP está ligado nele."
            else:
                with SessionLocal() as db:
                    # Desligada enquanto lia: nada é gravado.
                    if (atual := db.get(DescobertaInfra, planta_id)) and atual.ligada:
                        gravar(db, planta_id, lidos, anunciados)
                        db.commit()
    except (segredos.ChaveMestraAusente, segredos.SegredoIlegivel):
        erro = "Não foi possível abrir a senha de leitura: a chave de segurança do servidor mudou. Digite a senha de novo."
    except Exception:  # noqa: BLE001
        log.exception("Descoberta: a leitura da planta %s falhou", planta_id)
        erro = "A leitura falhou. O motivo está no registro do servidor."
    finally:
        with SessionLocal() as db:
            db.execute(update(DescobertaInfra).where(DescobertaInfra.planta_id == planta_id)
                       .values(lendo_desde=None, ultima_em=agora(), ultimo_erro=erro))
            db.commit()


def gravar(db: Session, planta_id: int, lidos: dict[str, Leitura | None], anunciados: dict[str, Vizinho]) -> None:
    momento = agora()
    achados = {a.ip: a for a in db.scalars(select(AchadoInfra).where(AchadoInfra.planta_id == planta_id))}
    for ip in dict.fromkeys([*lidos, *anunciados]):
        lido, anunciado = lidos.get(ip), anunciados.get(ip) or Vizinho()
        achado = achados.get(ip)
        if achado is None:
            achado = achados[ip] = AchadoInfra(planta_id=planta_id, ip=ip)
            db.add(achado)
        achado.respondeu, achado.visto_em = lido is not None, momento
        nome, descricao = (lido.nome, lido.descricao) if lido else (anunciado.nome, anunciado.descricao)
        achado.nome, achado.descricao = (nome or achado.nome or "")[:160] or None, (descricao or achado.descricao or "")[:300] or None
        if lido:
            achado.numero_serie, achado.portas = (lido.serie or achado.numero_serie or "")[:120] or None, len(lido.portas)
        achado.mac = (lido.mac if lido else anunciado.mac) or achado.mac
        achado.tipo = ("access_point" if anunciado.papel == "access_point" else
                       infra.tipo_infra(None, achado.descricao, achado.nome) or "switch")
        achado.ativo_id = _cadastrado(db, achado)
    db.flush()
    por_ip = {ip: a.ativo_id for ip, a in achados.items() if a.ativo_id}
    macs = infra.por_mac(db, {m for lido in lidos.values() if lido for p in lido.portas
                             for m in (*p.macs, p.vizinho.mac if p.vizinho else None) if m}, planta_id)
    for ip, lido in lidos.items():
        if lido and (ativo_id := por_ip.get(ip)):
            _gravar_portas(db, db.get(Ativo, ativo_id), lido, por_ip, macs, momento)


def _cadastrado(db: Session, achado: AchadoInfra) -> int | None:
    """O equipamento já cadastrado que corresponde ao achado: pela série, pelo MAC ou pelo IP."""
    base = select(Ativo.id).join(AtivoInfra, AtivoInfra.ativo_id == Ativo.id).where(
        Ativo.deleted_at.is_(None), Ativo.planta_id == achado.planta_id, Ativo.status != "descartado")
    for coluna, valor in ((Ativo.numero_serie, achado.numero_serie), (AtivoInfra.mac, achado.mac), (AtivoInfra.ip, achado.ip)):
        if valor and (achou := db.scalar(base.where(coluna == valor).limit(1))):
            return achou
    return None


def _gravar_portas(db: Session, ativo: Ativo, lido: Leitura, por_ip: dict[str, int], macs: dict[str, int], momento: datetime) -> None:
    if ativo.infra is None or ativo.infra.tipo not in infra.COM_PORTAS or not lido.portas:
        return
    dados = dict(ativo.infra.dados or {})
    if (dados.get("portas") or 0) < len(lido.portas):
        ativo.infra.dados = {**dados, "portas": min(len(lido.portas), infra.MAX_PORTAS)}
    gravadas = {p.numero: p for p in db.scalars(select(PortaInfra).where(PortaInfra.ativo_id == ativo.id))}
    for p in lido.portas[:infra.MAX_PORTAS]:
        linha = gravadas.get(p.numero)
        if linha is None:
            linha = PortaInfra(ativo_id=ativo.id, numero=p.numero)
            db.add(linha)
        alvo, texto = _do_outro_lado(p, por_ip, macs)
        linha.lida_nome, linha.lida_em_uso, linha.lida_velocidade = p.nome[:80], p.em_uso, p.velocidade
        linha.lida_vlan, linha.lida_macs, linha.lida_em = p.vlan, p.macs[:20], momento
        linha.lida_ligado_em_id, linha.lida_vizinho = alvo if alvo != ativo.id else None, texto[:160] if texto else None


def _do_outro_lado(p: Porta, por_ip: dict[str, int], macs: dict[str, int]) -> tuple[int | None, str | None]:
    """O equipamento cadastrado do outro lado do cabo ou, sem cadastro, como ele se apresenta."""
    v = p.vizinho
    if v is not None:
        alvo = por_ip.get(v.ip or "") or macs.get(v.mac or "")
        if alvo or v.papel != "outro":
            return alvo, None if alvo else v.nome or v.ip
    if not p.em_uso or not p.macs:
        return None, v.nome if v else None
    if len(p.macs) > MACS_DE_UM_APARELHO:
        return None, (v.nome if v and v.nome else f"{len(p.macs)} aparelhos")
    conhecido = next((macs[m] for m in p.macs if m in macs), None)
    return conhecido, None if conhecido else (v.nome if v and v.nome else f"Desconhecido ({p.macs[0]})")


# ---------------------------------------------------------------------------
# De tempos em tempos
# ---------------------------------------------------------------------------
_parar = threading.Event()
_thread: threading.Thread | None = None


def iniciar_leitura(planta_id: int) -> None:
    threading.Thread(target=executar, args=(planta_id,), name=f"infra-{planta_id}", daemon=True).start()


def vencidas(db: Session) -> list[int]:
    limite = agora()
    return [c.planta_id for c in db.scalars(select(DescobertaInfra).where(
        DescobertaInfra.ligada.is_(True), DescobertaInfra.intervalo_horas.is_not(None), DescobertaInfra.endereco.is_not(None)))
        if not lendo(c) and (c.ultima_em is None or _utc(c.ultima_em) + timedelta(hours=c.intervalo_horas) <= limite)]


def _laco() -> None:
    while not _parar.wait(60):
        try:
            with SessionLocal() as db:
                plantas = [p for p in vencidas(db) if reservar(db, p)]
            for planta_id in plantas:
                executar(planta_id)
        except Exception:  # noqa: BLE001
            log.exception("Descoberta: erro no agendador (segue no próximo ciclo)")


def iniciar() -> None:
    global _thread
    if _thread is None or not _thread.is_alive():
        _parar.clear()
        _thread = threading.Thread(target=_laco, name="infra-agendador", daemon=True)
        _thread.start()


def parar() -> None:
    _parar.set()
