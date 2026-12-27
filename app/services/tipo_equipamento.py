"""Qual modelo 3D representa cada ativo no mapa.

O mapa mostra o equipamento pela forma: um switch é uma caixa baixa e larga,
um access point é um disco no teto, uma antena é um mastro. Para isso cada
ativo precisa de um **tipo de equipamento**, deduzido do que o cadastro já
tem — categoria, modelo, marca e hostname. Não há campo novo a preencher: a TI
controla o resultado pelo nome das categorias.

A ordem das regras importa: "Access point" é testado antes de "rede", e
"firewall" antes de "roteador", porque os nomes se sobrepõem.
"""
from __future__ import annotations

import re
import unicodedata

from app.models.core import Ativo
from app.models.enums import Dominio

# (tipo, expressão) — testados na ordem, contra categoria + modelo + marca + hostname.
_REGRAS: tuple[tuple[str, str], ...] = (
    ("ap", r"access ?point|\bap\b|unifi|aironet|wi-?fi|wireless|ponto de acesso|\bwap\b"),
    ("antenna", r"antena|setorial|airmax|litebeam|nanobeam|powerbeam|radio enlace|enlace"),
    ("camera", r"camera|cftv|\bdvr\b|\bnvr\b|hikvision|intelbras vip|dome|bullet"),
    ("firewall", r"firewall|fortigate|sophos|pfsense|sonicwall|utm"),
    ("switch", r"switch|comutador|catalyst|aruba \d|procurve|\bsg\d|\bsf\d"),
    ("router", r"roteador|router|mikrotik|routerboard|\bmodem\b|\bonu\b|\bont\b"),
    ("rack", r"\brack\b|patch ?panel|armario de rede|bastidor"),
    ("nobreak", r"nobreak|no-break|\bups\b|estabilizador"),
    ("server", r"servidor|server|poweredge|proliant|\bnas\b|storage"),
    ("phone", r"telefone|voip|ramal|\bip phone\b|grandstream|yealink"),
    ("projector", r"projetor|projector|datashow|data show|epson power"),
    ("monitor", r"monitor|\btela\b|display|\btv\b|televis"),
    ("smartphone", r"celular|smartphone|iphone|galaxy|moto g|redmi|xiaomi"),
    ("tablet", r"tablet|ipad|galaxy tab"),
    ("scanner", r"coletor|leitor de codigo|scanner|zebra tc|honeywell"),
    ("notebook", r"notebook|laptop|thinkpad|latitude|vivobook|macbook|elitebook|ideapad|probook|inspiron \d{2}"),
)
_COMPILADAS = tuple((tipo, re.compile(expr)) for tipo, expr in _REGRAS)

# Equipamentos de infraestrutura: entram na camada "Rede e infraestrutura" do
# mapa e aparecem um a um, em vez de somados por categoria.
INFRAESTRUTURA = frozenset({"ap", "antenna", "camera", "firewall", "switch", "router", "rack", "nobreak", "server"})

# O tipo da ficha de Infraestrutura e a forma que o representa.
_DA_INFRA = {"switch": "switch", "roteador": "router", "firewall": "firewall", "access_point": "ap", "servidor": "server",
             "storage": "server", "nobreak": "nobreak", "pdu": "nobreak", "camera": "camera", "gravador": "server",
             "patch_panel": "switch", "rack": "rack"}

ROTULOS = {
    "ap": "Access point", "antenna": "Antena", "camera": "Câmera", "firewall": "Firewall",
    "switch": "Switch", "router": "Roteador", "rack": "Rack", "nobreak": "Nobreak", "server": "Servidor",
    "phone": "Telefone IP", "projector": "Projetor", "monitor": "Monitor", "smartphone": "Celular",
    "tablet": "Tablet", "scanner": "Coletor", "notebook": "Notebook", "desktop": "Computador",
    "printer": "Impressora",
}


def _texto(*partes: str | None) -> str:
    bruto = " ".join(p for p in partes if p).lower()
    return unicodedata.normalize("NFKD", bruto).encode("ascii", "ignore").decode()


def tipo_por_texto(categoria: str | None, modelo: str | None = None, marca: str | None = None,
                   hostname: str | None = None) -> str:
    """O tipo a partir dos textos do cadastro. Sem pista, é um computador."""
    # A categoria decide primeiro: "Switch" com modelo "Dell 1234" é switch.
    for parte in (_texto(categoria), _texto(modelo, marca, hostname)):
        if not parte:
            continue
        for tipo, expr in _COMPILADAS:
            if expr.search(parte):
                return tipo
    return "desktop"


def tipo_movel(categoria: str | None, modelo: str | None, marca: str | None) -> str | None:
    """"smartphone", "tablet" ou nada. O "Galaxy Tab" é tablet, embora se chame Galaxy."""
    tipo = tipo_por_texto(categoria, modelo, marca)
    if tipo not in ("smartphone", "tablet"):
        return None
    return "tablet" if re.search(r"tablet|ipad|galaxy tab|\btab\b", _texto(categoria, modelo, marca)) else tipo


def tipo_do_ativo(ativo: Ativo) -> str:
    if ativo.dominio == Dominio.IMPRESSORA:
        return "printer"
    if ativo.dominio == Dominio.SMARTPHONE:
        return ativo.smartphone.tipo if ativo.smartphone else "smartphone"
    if ativo.dominio == Dominio.INFRA:
        return _DA_INFRA.get(ativo.infra.tipo if ativo.infra else "", "server")
    hostname = ativo.ti.hostname if getattr(ativo, "ti", None) else None
    categoria = ativo.categoria.nome if ativo.categoria else None
    return tipo_por_texto(categoria, ativo.modelo, ativo.marca, hostname)
