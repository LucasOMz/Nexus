"""Links de convidado do modo TV.

Quem tem o link vê as telas que o dono escolheu, e mais nada: o servidor lê o
que está gravado na conta dele e não aceita nenhum pedido de fora. O link vale
enquanto o dono tiver acesso, e só com o que ele mesmo pode ver.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import cripto
from app.core.permissoes import INVENTARIOS, pode_inventario
from app.models.core import Planta, Usuario
from app.models.link_tv import LinkTV
from app.services import manutencao
from app.services.acesso_usuario import aplicar_fora_da_requisicao

MAXIMO_POR_CONTA = 10
VISTO_A_CADA = timedelta(minutes=1)
_CODIGO = re.compile(r"^[A-Za-z0-9_-]{43}$")
# Só levam a outros lugares do sistema: não servem para quem está de fora.
SEM_CONVIDADO = {"atalhos", "botoes"}


class Fechado(Exception):
    """O link existe, mas agora não abre."""


def agora() -> datetime:
    return datetime.now(timezone.utc)


def utc(d: datetime | None) -> datetime | None:
    return d if d is None or d.tzinfo else d.replace(tzinfo=timezone.utc)


def _hash(codigo: str) -> str:
    return hashlib.sha256(codigo.encode()).hexdigest()


def permitidos(db: Session) -> bool:
    return manutencao.configuracao(db).tv_links is not False


def novo_codigo(link: LinkTV) -> None:
    codigo = token_urlsafe(32)
    link.codigo_hash, link.codigo_cifrado = _hash(codigo), cripto.cifrar(codigo)


def codigo_de(link: LinkTV) -> str | None:
    """`None` quando a chave do servidor mudou: o link continua valendo, mas é preciso gerar outro para copiar."""
    return cripto.decifrar(link.codigo_cifrado)


def vencido(link: LinkTV) -> bool:
    return link.expira_em is not None and utc(link.expira_em) <= agora()


def abrir(db: Session, codigo: str) -> tuple[LinkTV, Usuario]:
    """O link e o dono, já com as permissões dele. Inexistente, vencido ou sem dono: a mesma resposta."""
    link = db.scalar(select(LinkTV).where(LinkTV.codigo_hash == _hash(codigo))) if _CODIGO.match(codigo) else None
    if link is None or vencido(link) or not permitidos(db):
        raise Fechado
    dono = db.get(Usuario, link.usuario_id)
    if dono is None or not dono.ativo or dono.deleted_at is not None or not aplicar_fora_da_requisicao(db, dono, link.planta_id):
        raise Fechado
    if link.planta_id is not None:
        planta = db.get(Planta, link.planta_id)
        if planta is None or planta.deleted_at is not None:
            raise Fechado
    return link, dono


def registrar_visita(db: Session, link: LinkTV, ip: str | None) -> None:
    if link.visto_em is None or agora() - utc(link.visto_em) > VISTO_A_CADA or link.visto_ip != ip:
        link.visto_em, link.visto_ip = agora(), ip
        db.commit()


def tela_padrao(user: Usuario) -> list[dict]:
    """A tela de quem nunca personalizou. A mesma de `MODELOS.padrao`, em `views/telas.js`."""
    inventarios = [i for i in INVENTARIOS if pode_inventario(user, i)]
    return [
        *({"id": f"inv{i}", "tipo": "inventario", "largura": 12 // len(inventarios), "altura": 3, "opcoes": {"inventario": nome}} for i, nome in enumerate(inventarios)),
        {"id": "atencao", "tipo": "atencao", "largura": 7, "altura": 7}, {"id": "gestao", "tipo": "gestao", "largura": 5, "altura": 5}]
