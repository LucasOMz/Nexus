"""Links de convidado do modo TV: criar e cancelar (com login) e assistir (só com o link)."""
from __future__ import annotations

from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, require_admin
from app.core.planta import planta_ativa_obrigatoria
from app.core.rate_limit import SlidingWindowLimiter, redis_contadores
from app.database import get_db
from app.models.core import Planta, Usuario
from app.models.link_tv import LinkTV
from app.routers.paginas_tv import _nexus
from app.routers.tela_inicial import TV, Bloco, Chave, TelaDaTV, _ler, _texto
from app.services import blocos_inicio, links_tv, manutencao, paginas_tv
from app.services.audit_service import audit
from app.services.blocos_reservados import bloco_do_convidado, para_convidado

router = APIRouter(prefix="/tv", tags=["tv"])

_PRIVADO = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex, nofollow"}
# Código errado, por endereço. E a TV aberta, que pede uma vez por minuto.
_ERROS = SlidingWindowLimiter(20, 60, redis=redis_contadores, grupo="link_tv_erro")
_PEDIDOS = SlidingWindowLimiter(60, 60, redis=redis_contadores, grupo="link_tv")
_EVENTOS = Bloco(id="tveventos", tipo="atividade", largura=6, altura=4)


class LinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nome: _texto(60, 1)
    telas: list[Chave] | None = Field(default=None, min_length=1, max_length=16)
    dias: Literal[1, 7, 30, 90, 365] | None = 30
    pessoas: bool = False
    valores: bool = False


class Permitir(BaseModel):
    permitir: bool


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _iso(d) -> str | None:
    return links_tv.utc(d).isoformat() if d else None


def _linha(link: LinkTV) -> dict:
    return {"id": link.id, "nome": link.nome, "telas": link.telas, "pessoas": link.pessoas, "valores": link.valores,
            "criado_em": _iso(link.criado_em), "expira_em": _iso(link.expira_em), "vencido": links_tv.vencido(link),
            "visto_em": _iso(link.visto_em), "visto_ip": link.visto_ip}


# ---------------------------------------------------------------------------
# O dono
# ---------------------------------------------------------------------------
def _meus(db: Session, user: Usuario) -> dict:
    links = db.scalars(select(LinkTV).where(LinkTV.usuario_id == user.id).order_by(LinkTV.id))
    return {"permitido": links_tv.permitidos(db), "maximo": links_tv.MAXIMO_POR_CONTA,
            "links": [{**_linha(x), "codigo": links_tv.codigo_de(x)} for x in links]}


def _meu(db: Session, user: Usuario, link_id: int) -> LinkTV:
    link = db.scalar(select(LinkTV).where(LinkTV.id == link_id, LinkTV.usuario_id == user.id))
    if link is None:
        raise HTTPException(404, "Este link não existe mais.")
    return link


@router.get("/links")
def listar(response: Response, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    response.headers.update(_PRIVADO)
    return _meus(db, user)


@router.post("/links", status_code=201)
def criar(body: LinkIn, request: Request, response: Response, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
          planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict:
    response.headers.update(_PRIVADO)
    if not links_tv.permitidos(db):
        raise HTTPException(403, "O administrador desligou os links de convidado.")
    # Presa até gravar, para dois cliques juntos não passarem do limite.
    db.refresh(user, attribute_names=["id"], with_for_update=True)
    if db.scalar(select(func.count(LinkTV.id)).where(LinkTV.usuario_id == user.id)) >= links_tv.MAXIMO_POR_CONTA:
        raise HTTPException(409, f"O limite é de {links_tv.MAXIMO_POR_CONTA} links. Cancele um para criar outro.")
    link = LinkTV(usuario_id=user.id, nome=body.nome, telas=body.telas, planta_id=planta_id, pessoas=body.pessoas, valores=body.valores,
                  expira_em=links_tv.agora() + timedelta(days=body.dias) if body.dias else None)
    links_tv.novo_codigo(link)
    db.add(link)
    db.flush()
    audit(db, user, "create", "link_tv", link.id, ip=_ip(request),
          diff={"nome": link.nome, "dias": body.dias, "pessoas": link.pessoas, "valores": link.valores})
    db.commit()
    return _meus(db, user)


@router.post("/links/{link_id}/trocar")
def trocar(link_id: int, request: Request, response: Response, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    """Um código novo para o mesmo link. O antigo para na hora."""
    response.headers.update(_PRIVADO)
    link = _meu(db, user, link_id)
    links_tv.novo_codigo(link)
    link.visto_em = link.visto_ip = None
    audit(db, user, "update", "link_tv", link.id, ip=_ip(request), diff={"nome": link.nome, "codigo": "trocado"})
    db.commit()
    return _meus(db, user)


def _cancelar(db: Session, user: Usuario, request: Request, link: LinkTV) -> None:
    audit(db, user, "delete", "link_tv", link.id, ip=_ip(request), diff={"nome": link.nome, "dono_id": link.usuario_id})
    db.delete(link)
    db.commit()


@router.delete("/links/{link_id}")
def cancelar(link_id: int, request: Request, response: Response, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)) -> dict:
    response.headers.update(_PRIVADO)
    _cancelar(db, user, request, _meu(db, user, link_id))
    return _meus(db, user)


# ---------------------------------------------------------------------------
# O administrador
# ---------------------------------------------------------------------------
def _todos(db: Session) -> dict:
    q = db.execute(select(LinkTV, Usuario.nome, Planta.nome).join(Usuario, Usuario.id == LinkTV.usuario_id)
                   .outerjoin(Planta, Planta.id == LinkTV.planta_id).order_by(Usuario.nome, LinkTV.id))
    return {"permitido": links_tv.permitidos(db), "links": [{**_linha(x), "dono": dono, "planta": planta} for x, dono, planta in q]}


@router.get("/admin/links")
def ver_todos(db: Session = Depends(get_db), _: Usuario = Depends(require_admin)) -> dict:
    """Todos os links, sem os códigos: nem o administrador abre o link de outra pessoa por aqui."""
    return _todos(db)


@router.put("/admin/links")
def permitir(body: Permitir, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> dict:
    cfg = manutencao.configuracao(db)
    if (cfg.tv_links is not False) != body.permitir:
        cfg.tv_links = body.permitir
        audit(db, user, "update", "configuracao", cfg.id, ip=_ip(request), diff={"tv_links": body.permitir})
        db.commit()
    return _todos(db)


@router.delete("/admin/links/{link_id}")
def cancelar_de_alguem(link_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)) -> dict:
    link = db.get(LinkTV, link_id)
    if link is None:
        raise HTTPException(404, "Este link não existe mais.")
    _cancelar(db, user, request, link)
    return _todos(db)


# ---------------------------------------------------------------------------
# O convidado
# ---------------------------------------------------------------------------
def convidado(request: Request, response: Response, db: Session = Depends(get_db)) -> tuple[LinkTV, Usuario]:
    """O código vem no cabeçalho, para não ficar no registro de acessos do servidor."""
    response.headers.update(_PRIVADO)
    ip = _ip(request) or "?"
    try:
        link, dono = links_tv.abrir(db, request.headers.get("X-Nexus-Link") or "")
    except links_tv.Fechado:
        if not _ERROS.is_allowed(ip):
            raise HTTPException(429, "Muitas tentativas. Aguarde um instante.", headers=_PRIVADO) from None
        raise HTTPException(404, "Este link não funciona mais. Peça outro a quem enviou.", headers=_PRIVADO) from None
    if not _PEDIDOS.is_allowed(f"{link.id}|{ip}"):
        raise HTTPException(429, "Muitas tentativas. Aguarde um instante.", headers=_PRIVADO)
    if manutencao.esta_ativa(db):
        raise HTTPException(503, manutencao.mensagem(db), headers={**_PRIVADO, "Retry-After": "60"})
    return link, dono


def _tv_do_link(link: LinkTV, dono: Usuario) -> tuple[TV, dict[str, dict]]:
    """A sequência do dono, só com as telas deste link."""
    lido = _ler(dono.tela_inicial)
    telas = {t["id"]: t for t in lido["telas"]}
    tv = TV.model_validate(lido["tv"]) if lido["tv"] else TV(telas=[TelaDaTV(id=i) for i in telas])
    tv.telas = [i for i in tv.telas if (i.pagina or i.id in telas) and (link.telas is None or i.id in link.telas)]
    return tv, telas


@router.get("/convidado")
def assistir(request: Request, quem: tuple[LinkTV, Usuario] = Depends(convidado), db: Session = Depends(get_db)) -> dict:
    """Tudo o que a TV do convidado mostra, num pedido só. Não existe parâmetro: ele não escolhe o que ver."""
    link, dono = quem
    links_tv.registrar_visita(db, link, _ip(request))
    ver = {"pessoas": link.pessoas, "valores": link.valores}
    tv, telas = _tv_do_link(link, dono)
    pode = set(blocos_inicio.disponiveis(dono)) - links_tv.SEM_CONVIDADO

    def dados(blocos: list[Bloco]) -> dict:
        d = blocos_inicio.montar(db, dono, link.planta_id, blocos)
        return {b.id: para_convidado(b, d["blocos"][b.id], **ver) for b in blocos}

    prontas = []
    for item in tv.telas:
        if item.pagina:
            continue
        gravados = telas[item.id]["blocos"]
        blocos = [Bloco.model_validate(b) for b in (links_tv.tela_padrao(dono) if gravados is None else gravados)]
        blocos = [b for b in blocos if b.tipo in pode]
        prontas.append({"id": item.id, "nome": telas[item.id].get("nome"), "blocos": [bloco_do_convidado(b, valores=link.valores) for b in blocos],
                        "dados": dados(blocos)})
    planta = db.get(Planta, link.planta_id) if link.planta_id else None
    return {"nome": link.nome, "planta": planta.nome if planta else None, "tv": {**tv.model_dump(mode="json", exclude_none=True), **ver},
            "telas": prontas, "eventos": dados([_EVENTOS])[_EVENTOS.id].get("itens", []) if tv.rodape and "atividade" in pode else []}


@router.post("/convidado/pagina/{tela_id}")
def pagina(tela_id: Chave, request: Request, quem: tuple[LinkTV, Usuario] = Depends(convidado), db: Session = Depends(get_db)) -> dict:
    """O quadro de uma página de outro sistema. Só das que estão neste link e em endereço liberado."""
    tv, _ = _tv_do_link(*quem)
    url = next((i.pagina.url for i in tv.telas if i.pagina and i.id == tela_id), None)
    if url is None:
        raise HTTPException(404, "Esta página não está mais neste link.", headers=_PRIVADO)
    permitidos = paginas_tv.liberados(db)
    if paginas_tv.origem(url) not in permitidos:
        raise HTTPException(403, "Este endereço não está liberado. Peça a um administrador.", headers=_PRIVADO)
    db.rollback()  # A consulta pode demorar: a conexão do banco não fica presa.
    return {"quadro": f"/api/v1/tv/paginas/quadro?passe={paginas_tv.passe(url)}",
            "situacao": paginas_tv.conferir(url, _nexus(request), permitidos)["situacao"]}
