"""Páginas de outros sistemas no modo TV (Zabbix, Grafana e parecidos).

A página abre dentro de um quadro só dela, com permissão apenas para o endereço
liberado por um administrador. O resto do sistema continua fechado para fora.
"""
from __future__ import annotations

import ipaddress
import json
import re
import ssl
from datetime import datetime, timedelta, timezone
from html import escape
from typing import Annotated
from urllib.parse import urljoin, urlsplit

import httpx
import jwt
from pydantic import AfterValidator, StringConstraints
from sqlalchemy.orm import Session

from app.config import settings
from app.services.manutencao import configuracao

MAXIMO_DE_ENDERECOS = 30
TIPO_DO_PASSE = "pagina_tv"
VALIDADE_DO_PASSE = timedelta(minutes=2)
_PORTAS = {"http": 80, "https": 443}
_NOME = re.compile(r"^[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)*$")


def origem(url: str) -> str:
    """`https://zabbix.empresa.com/x?y` → `https://zabbix.empresa.com`. Recusa o que não serve de endereço."""
    try:
        partes = urlsplit(url.strip())
        porta, host = partes.port, (partes.hostname or "").lower()
    except ValueError as exc:
        raise ValueError("Este endereço não é válido.") from exc
    if partes.scheme not in _PORTAS or not host:
        raise ValueError("O endereço precisa começar com http:// ou https://.")
    if partes.username is not None or partes.password is not None:
        raise ValueError("O endereço não pode ter usuário nem senha.")
    if ":" in host:
        try:
            host = f"[{ipaddress.IPv6Address(host)}]"
        except ValueError as exc:
            raise ValueError("Este endereço não é válido.") from exc
    elif not _NOME.match(host):
        raise ValueError("Este endereço não é válido.")
    return f"{partes.scheme}://{host}" + (f":{porta}" if porta and porta != _PORTAS[partes.scheme] else "")


def _valido(url: str) -> str:
    origem(url)
    return url


Endereco = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000, pattern=r"^https?://[^\s\"'<>\\]+$"), AfterValidator(_valido)]


# ---------------------------------------------------------------------------
# Endereços liberados
# ---------------------------------------------------------------------------
def liberados(db: Session) -> list[str]:
    return json.loads(configuracao(db).tv_enderecos or "[]")


def mudar_liberados(db: Session, endereco: str, liberar: bool) -> list[str]:
    cfg = configuracao(db)
    db.refresh(cfg, attribute_names=["tv_enderecos"], with_for_update=True)
    lista = [e for e in json.loads(cfg.tv_enderecos or "[]") if e != endereco] + ([endereco] if liberar else [])
    if len(lista) > MAXIMO_DE_ENDERECOS:
        db.rollback()
        raise ValueError(f"O limite é de {MAXIMO_DE_ENDERECOS} endereços liberados.")
    cfg.tv_enderecos = json.dumps(sorted(lista))
    return sorted(lista)


# ---------------------------------------------------------------------------
# O quadro
# ---------------------------------------------------------------------------
def passe(url: str) -> str:
    """O quadro abre sem o login no cabeçalho: vale o passe, por dois minutos e só para esta página."""
    return jwt.encode({"type": TIPO_DO_PASSE, "url": url, "exp": datetime.now(timezone.utc) + VALIDADE_DO_PASSE},
                      settings.jwt_secret, algorithm=settings.jwt_algorithm)


def url_do_passe(texto: str) -> str | None:
    try:
        lido = jwt.decode(texto, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError:
        return None
    return lido.get("url") if lido.get("type") == TIPO_DO_PASSE else None


def quadro(url: str) -> tuple[str, str]:
    """O HTML do quadro e a política dele. `sandbox`: a página não consegue tirar a TV do Nexus."""
    html = (
        '<!doctype html><html><head><meta charset="utf-8"><title>TV</title>'
        "<style>html,body,iframe{margin:0;width:100%;height:100%;border:0;display:block;overflow:hidden}</style></head><body>"
        f'<iframe src="{escape(url, quote=True)}" sandbox="allow-scripts allow-same-origin allow-forms" '
        'referrerpolicy="origin" allow="autoplay"></iframe></body></html>'
    )
    politica = (f"default-src 'none'; style-src 'unsafe-inline'; frame-src {origem(url)}; "
                "frame-ancestors 'self'; base-uri 'none'; form-action 'none'")
    return html, politica


# ---------------------------------------------------------------------------
# A conferência: a página aceita abrir aqui dentro?
# ---------------------------------------------------------------------------
def _combina(fonte: str, nexus: str) -> bool:
    """Um item de `frame-ancestors` inclui o endereço do Nexus?"""
    fonte, daqui = fonte.strip().lower(), urlsplit(nexus)
    if fonte == "*":
        return True
    if fonte.startswith("'"):
        return False
    if fonte.endswith(":"):
        return fonte[:-1] == daqui.scheme
    esquema, _, resto = fonte.rpartition("://")
    resto = resto.split("/")[0]
    host, _, porta = resto.partition(":") if not resto.startswith("[") else (resto, "", "")
    if esquema and esquema != daqui.scheme and not (esquema == "http" and daqui.scheme == "https"):
        return False
    aqui = (daqui.hostname or "").lower()
    if not (aqui.endswith(host[1:]) if host.startswith("*.") else aqui == host):
        return False
    porta_daqui = daqui.port or _PORTAS.get(daqui.scheme)
    return porta == "*" or (int(porta) == porta_daqui if porta.isdigit() else porta_daqui in _PORTAS.values())


def aceita_quadro(cabecalhos: httpx.Headers, nexus: str) -> bool:
    regras = [r.strip().split()[1:] for politica in cabecalhos.get_list("content-security-policy", split_commas=True)
              for r in politica.split(";") if r.strip().lower().startswith("frame-ancestors")]
    if regras:  # Quando existe, o navegador ignora o X-Frame-Options.
        return all(any(_combina(f, nexus) for f in regra) for regra in regras)
    return not {v.strip().lower() for v in cabecalhos.get("x-frame-options", "").split(",")} & {"deny", "sameorigin"}


def guarda_login(url: str, nexus: str) -> bool:
    """O navegador só guarda o login dentro do quadro quando os dois endereços são da mesma família."""
    a, b = urlsplit(url), urlsplit(nexus)
    if a.scheme != b.scheme:
        return False
    x, y = (a.hostname or "").lower(), (b.hostname or "").lower()
    if x == y:
        return True
    if any(re.fullmatch(r"[\d.]+|.*:.*", h) for h in (x, y)):
        return False
    px, py = x.split("."), y.split(".")
    # "com.br" e parecidos não são uma empresa: a família começa uma parte antes.
    n = 3 if len(px[-1]) == 2 and len(px) > 2 and px[-2] in {"com", "net", "org", "gov", "edu", "ind", "co"} else 2
    return len(px) >= n and px[-n:] == py[-n:]


def conferir(url: str, nexus: str, permitidos: list[str]) -> dict:
    """Abre o endereço daqui do servidor e diz o que o navegador vai encontrar."""
    inicio = origem(url)
    base = {"endereco": inicio, "login": guarda_login(url, nexus)}
    if inicio == nexus:
        return {**base, "situacao": "proprio"}
    if inicio not in permitidos:
        return {**base, "situacao": "nao_liberado"}
    if nexus.startswith("https:") and inicio.startswith("http:"):
        return {**base, "situacao": "sem_https"}
    try:
        with httpx.Client(timeout=5, follow_redirects=False, trust_env=False, headers={"Referer": f"{nexus}/"}) as cliente:
            for _ in range(6):
                with cliente.stream("GET", url) as r:
                    if not r.has_redirect_location:
                        if not aceita_quadro(r.headers, nexus):
                            return {**base, "situacao": "recusa"}
                        # 401 e 403 são a tela de login de muitos sistemas.
                        if r.status_code >= 400 and r.status_code not in (401, 403):
                            return {**base, "situacao": "erro", "codigo": r.status_code}
                        return {**base, "situacao": "abre"}
                    url = urljoin(url, r.headers["location"])
                destino = origem(url)
                if destino not in permitidos:
                    return {**base, "situacao": "outro_endereco", "destino": destino}
    except httpx.ConnectError as exc:
        causa: BaseException | None = exc
        while causa is not None:
            if isinstance(causa, ssl.SSLError) or "CERTIFICATE_VERIFY_FAILED" in str(causa):
                return {**base, "situacao": "certificado"}
            causa = causa.__cause__ or causa.__context__
        return {**base, "situacao": "sem_resposta"}
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        return {**base, "situacao": "sem_resposta"}
    return {**base, "situacao": "sem_resposta"}
