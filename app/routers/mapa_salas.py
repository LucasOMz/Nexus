"""Mapa 3D por salas: cada andar da planta, sala por sala.

O mapa detalhado (paredes e posição de cada equipamento, em ``mapa.py``) pede
que alguém desenhe a planta. Este não: cada **departamento** da planta é uma
sala (``services/salas_departamento.py``), e o mapa parte delas e do
que já se sabe delas — quantos ativos, quem usa, como estão as impressoras e o
que a última conferência achou fora do lugar. Sem desenho, o mapa encaixa as
salas sozinho; a TI pode depois arrastá-las para a posição real.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, selectinload

from app.core.permissoes import permissoes_efetivas
from app.core.planta import planta_ativa_obrigatoria
from app.database import get_db
from app.models.contagem import Contagem, ContagemItem, StatusContagem
from app.models.core import Ativo, Departamento, Localizacao, Usuario
from app.models.enums import Dominio, StatusAtivo, TipoItem
from app.models.impressora import EstadoMonitorImpressora
from app.routers.mapa import (
    _ativos_autorizados,
    _exigir_edicao,
    _pode_editar,
    _usuario_mapa,
    _verificar_planta,
    departamentos_visiveis,
)
from app.services import conferencias, salas_departamento
from app.services import monitor_impressoras as monitor
from app.services.audit_service import audit
from app.services.tipo_equipamento import INFRAESTRUTURA, ROTULOS, tipo_do_ativo

router = APIRouter(prefix="/mapas", tags=["mapa 3d"])

_FORA = (StatusAtivo.DESCARTADO,)


def _valor(v):
    return getattr(v, "value", v)


def _quem(ativo: Ativo) -> str | None:
    return ativo.emprestado_para_nome or ativo.ultimo_usuario


def _situacao_impressora(estado: EstadoMonitorImpressora | None, politica) -> dict:
    """O que o monitor já sabe da impressora, sem consultar a rede."""
    leitura = monitor.leitura(estado, estado.endereco if estado else None, politica)
    comunicacao = leitura["comunicacao"]
    alerta = leitura["alertas"][0] if leitura["alertas"] else None
    if comunicacao in ("sem_resposta", "falha_na_consulta"):
        situacao = "sem_resposta"
    elif alerta and alerta["categoria"] in ("toner", "tinta"):
        situacao = "toner"
    else:
        situacao = "ok"
    menor = min((s for s in leitura["suprimentos"] if s.get("percentual") is not None and s.get("categoria") in ("toner", "tinta")),
                key=lambda s: s["percentual"], default=None)
    return {
        "comunicacao": comunicacao,
        "situacao": situacao,
        "desde": leitura["ultimo_sucesso_em"] if situacao == "sem_resposta" else None,
        "verificado_em": leitura["verificado_em"],
        "suprimento": {"descricao": menor.get("descricao"), "percentual": menor["percentual"]} if menor else None,
        "alerta": alerta["mensagem"] if alerta else None,
    }


def _ultima_conferencia(db: Session, sala_ids: list[int]) -> dict[int, Contagem]:
    if not sala_ids:
        return {}
    contagens = (
        db.query(Contagem)
        .filter(Contagem.localizacao_id.in_(sala_ids), Contagem.deleted_at.is_(None),
                Contagem.status != StatusContagem.CANCELADA)
        .order_by(Contagem.aberta_em.desc(), Contagem.id.desc())
        .all()
    )
    ultima: dict[int, Contagem] = {}
    for c in contagens:
        ultima.setdefault(c.localizacao_id, c)
    return ultima


def _sala_do_ativo(ativo: Ativo, sala_do_departamento: dict[int, int], avulsas: set[int]) -> int | None:
    """Sala avulsa escolhida vale; fora isso, a do departamento (ver ``conferencias.sala_do_ativo``)."""
    return conferencias.sala_do_ativo(ativo.localizacao_id, ativo.departamento_id, sala_do_departamento, avulsas)


def _salas_por_departamento(locais: list[Localizacao]) -> dict[int, int]:
    return {s.departamento_id: s.id for s in locais if s.departamento_id is not None}


def _avulsas(locais: list[Localizacao]) -> set[int]:
    return {s.id for s in locais if s.departamento_id is None}


def _fora_do_lugar(db: Session, contagem: Contagem, planta_id: int) -> list[Ativo]:
    """Lidos na sala pela conferência e ainda cadastrados em outro lugar da mesma planta."""
    ids = {i.ativo_id for i in db.query(ContagemItem.ativo_id)
           .filter(ContagemItem.contagem_id == contagem.id, ContagemItem.ativo_id.isnot(None),
                   ContagemItem.deleted_at.is_(None))}
    if not ids:
        return []
    lidos = (
        db.query(Ativo)
        .filter(Ativo.id.in_(ids), Ativo.deleted_at.is_(None), Ativo.planta_id == planta_id)
        .all()
    )
    locais = db.query(Localizacao).filter(Localizacao.planta_id == planta_id, Localizacao.deleted_at.is_(None)).all()
    salas, avulsas = _salas_por_departamento(locais), _avulsas(locais)
    return [a for a in lidos if _sala_do_ativo(a, salas, avulsas) != contagem.localizacao_id]


@router.get("/{planta_id}/salas")
def salas(
    planta_id: int,
    dominio: Dominio | None = None,
    db: Session = Depends(get_db),
    user: Usuario = Depends(_usuario_mapa),
    planta: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """As salas da planta com os ativos, as impressoras e as divergências de cada uma."""
    _verificar_planta(db, planta_id, planta)
    # Perfil de consulta (gestor da área): só os departamentos dele, sem editar.
    visiveis = departamentos_visiveis(db, user, planta_id)
    if salas_departamento.sincronizar(db, planta_id):
        db.commit()

    consulta = (
        _ativos_autorizados(db, user, planta_id)
        .filter(Ativo.status.notin_(_FORA))
        .options(selectinload(Ativo.categoria), selectinload(Ativo.emprestado_para), selectinload(Ativo.ti),
                 selectinload(Ativo.departamento))
    )
    if dominio is not None and visiveis is None:
        consulta = consulta.filter(Ativo.dominio == dominio)
    if visiveis is not None:
        consulta = consulta.filter(Ativo.departamento_id.in_([d.id for d in visiveis]),
                                   Ativo.dominio == Dominio.TI, Ativo.tipo_item == TipoItem.ATIVO)
    ativos = consulta.all()
    locais = _salas_da_planta(db, planta_id, {a.localizacao_id for a in ativos if a.localizacao_id})
    if visiveis is not None:
        ids_visiveis = {d.id for d in visiveis}
        locais = [s for s in locais if s.departamento_id in ids_visiveis]
    gestores = {d.id: d.gestor.nome for d in db.query(Departamento)
                .options(selectinload(Departamento.gestor))
                .filter(Departamento.id.in_([s.departamento_id for s in locais if s.departamento_id] or [0]))
                if d.gestor}
    sala_do_departamento = _salas_por_departamento(locais)
    avulsas = _avulsas(locais)
    por_sala: dict[int | None, list[Ativo]] = defaultdict(list)
    for a in ativos:
        por_sala[_sala_do_ativo(a, sala_do_departamento, avulsas)].append(a)
    if sala_do_departamento:
        # Com departamentos, eles são as salas. Uma localização avulsa só
        # aparece se ainda guarda algum ativo — senão o mapa fica com salas
        # fantasmas ao lado das de verdade.
        locais = [s for s in locais if s.departamento_id is not None or por_sala.get(s.id)]

    impressoras = [a for a in ativos if a.dominio == Dominio.IMPRESSORA]
    estados = {e.ativo_id: e for e in db.query(EstadoMonitorImpressora)
               .filter(EstadoMonitorImpressora.ativo_id.in_([a.id for a in impressoras]))} if impressoras else {}
    geral, por_planta = monitor.politicas(db)
    politica = por_planta.get(planta_id, geral)
    conferencias = _ultima_conferencia(db, [s.id for s in locais])

    saida = []
    alertas = []
    for sala in locais:
        itens = por_sala.get(sala.id, [])
        pontos = []
        grupos: dict[tuple[int | None, str], list[Ativo]] = defaultdict(list)
        lista = []
        for a in itens:
            tipo = tipo_do_ativo(a)
            lista.append({
                "id": a.id, "patrimonio": a.patrimonio, "tipo": tipo, "tipo_rotulo": ROTULOS.get(tipo, "Equipamento"),
                "marca": a.marca, "modelo": a.modelo, "categoria": a.categoria.nome if a.categoria else None,
                "quem": _quem(a), "status": _valor(a.status),
                "hostname": a.ti.hostname if a.ti else None,
                "numero_serie": a.numero_serie if visiveis is None else None,
            })
            if a.dominio == Dominio.IMPRESSORA:
                s = _situacao_impressora(estados.get(a.id), politica)
                pontos.append({"tipo": "impressora", "modelo3d": "printer", "ativo_id": a.id, "patrimonio": a.patrimonio,
                               "marca": a.marca, "modelo": a.modelo, **s})
                if s["situacao"] != "ok":
                    alertas.append({"ativo_id": a.id, "patrimonio": a.patrimonio, "sala_id": sala.id,
                                    "sala": sala.nome, "andar": sala.andar, "tipo": s["situacao"],
                                    "desde": s["desde"], "texto": s["alerta"]})
            elif tipo in INFRAESTRUTURA:
                pontos.append({"tipo": "rede", "modelo3d": tipo, "rotulo": ROTULOS[tipo], "ativo_id": a.id,
                               "patrimonio": a.patrimonio, "marca": a.marca, "modelo": a.modelo, "situacao": "rede"})
            else:
                nome = a.categoria.nome if a.categoria else "Outros equipamentos"
                grupos[(a.categoria_id, nome)].append(a)

        conferencia = conferencias.get(sala.id)
        fora = _fora_do_lugar(db, conferencia, planta_id) if conferencia else []
        sit_impressoras = [p["situacao"] for p in pontos if p["tipo"] == "impressora"]
        saida.append({
            "id": sala.id,
            "nome": sala.nome,
            "departamento_id": sala.departamento_id,
            "gestor": gestores.get(sala.departamento_id),
            "andar": sala.andar,
            "x": sala.mapa_x, "y": sala.mapa_y, "largura": sala.mapa_largura, "altura": sala.mapa_altura,
            "ativos": len(itens),
            "impressoras": len(sit_impressoras),
            "pessoas": len({q for q in map(_quem, itens) if q}),
            "alerta": "sem_resposta" if "sem_resposta" in sit_impressoras else ("toner" if "toner" in sit_impressoras else None),
            "pontos": pontos,
            "itens": sorted(lista, key=lambda i: (i["tipo"], i["patrimonio"] or "")),
            "grupos": sorted((
                {"categoria_id": cid, "nome": nome, "quantidade": len(lista),
                 "modelos": [m for m, _ in Counter(
                     " ".join(filter(None, [a.marca, a.modelo])) for a in lista if a.modelo or a.marca).most_common(3)]}
                for (cid, nome), lista in grupos.items()), key=lambda g: (-g["quantidade"], g["nome"])),
            "conferencia": {
                "id": conferencia.id, "status": _valor(conferencia.status),
                "em": conferencia.finalizada_em or conferencia.aberta_em,
                "fora_do_lugar": [{"id": a.id, "patrimonio": a.patrimonio} for a in fora],
            } if conferencia else None,
        })

    andares = sorted({s.andar for s in locais if s.andar}, key=_ordem_andar)
    return {
        "andares": andares,
        "salas": saida,
        "sem_sala": len(por_sala.get(None, [])),
        "alertas": alertas,
        "editar": _pode_editar(user),
        # Perfil de consulta: o mapa mostra só os departamentos da pessoa.
        "escopo": [d.nome for d in visiveis] if visiveis is not None else None,
    }


def _salas_da_planta(db: Session, planta_id: int, em_uso: set[int]) -> list[Localizacao]:
    """As salas da planta, mais as compartilhadas (legado, sem planta) que têm ativos dela."""
    return (
        db.query(Localizacao)
        .filter(Localizacao.deleted_at.is_(None),
                (Localizacao.planta_id == planta_id)
                | (Localizacao.planta_id.is_(None) & Localizacao.id.in_(em_uso or {0})))
        .order_by(Localizacao.nome)
        .all()
    )


def _ordem_andar(nome: str) -> tuple[int, str]:
    """Subsolo, térreo, 1º, 2º... e depois o que não tiver número."""
    texto = nome.lower()
    if "subsolo" in texto:
        return (-1, texto)
    if "térreo" in texto or "terreo" in texto:
        return (0, texto)
    numero = "".join(c for c in texto if c.isdigit())
    return (int(numero) if numero else 999, texto)


class SalaLayout(BaseModel):
    id: int
    andar: str | None = Field(default=None, max_length=40)
    x: float | None = Field(default=None, ge=-1000, le=1000)
    y: float | None = Field(default=None, ge=-1000, le=1000)
    largura: float | None = Field(default=None, gt=0, le=1000)
    altura: float | None = Field(default=None, gt=0, le=1000)


class LayoutEntrada(BaseModel):
    salas: list[SalaLayout] = Field(max_length=2000)


@router.put("/{planta_id}/salas")
def salvar_salas(
    planta_id: int,
    dados: LayoutEntrada,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(_exigir_edicao),
    planta: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Grava o andar e o retângulo de cada sala, numa transação."""
    _verificar_planta(db, planta_id, planta, bloquear=True)
    ids = [s.id for s in dados.salas]
    locais = {s.id: s for s in db.query(Localizacao)
              .filter(Localizacao.id.in_(ids), Localizacao.deleted_at.is_(None),
                      (Localizacao.planta_id == planta_id) | Localizacao.planta_id.is_(None))}
    if len(locais) != len(set(ids)):
        raise HTTPException(404, "Uma das salas não pertence a esta planta.")
    for s in dados.salas:
        sala = locais[s.id]
        sala.andar = (s.andar or "").strip() or None
        geometria = (s.x, s.y, s.largura, s.altura)
        if any(v is None for v in geometria):
            geometria = (None, None, None, None)
        sala.mapa_x, sala.mapa_y, sala.mapa_largura, sala.mapa_altura = geometria
    audit(db, user, "mapa_salas", "planta", planta_id,
          ip=request.client.host if request.client else None, diff={"salas": len(ids)})
    db.commit()
    return {"ok": True, "salas": len(ids)}


# --- Andares ------------------------------------------------------------------
#
# O andar não é um cadastro à parte: é o texto gravado em cada sala. Existe
# enquanto alguma sala estiver nele. Renomear troca o texto em todas as salas
# do andar; excluir manda as salas para "Sem andar", onde se encaixam sozinhas.

class RenomearAndar(BaseModel):
    de: str = Field(min_length=1, max_length=40)
    para: str = Field(min_length=1, max_length=40)


class ExcluirAndar(BaseModel):
    nome: str = Field(min_length=1, max_length=40)


def _salas_no_andar(db: Session, planta_id: int, nome: str) -> list[Localizacao]:
    return (db.query(Localizacao)
            .filter(Localizacao.deleted_at.is_(None), Localizacao.andar == nome,
                    (Localizacao.planta_id == planta_id) | Localizacao.planta_id.is_(None))
            .all())


@router.post("/{planta_id}/andares/renomear")
def renomear_andar(
    planta_id: int,
    dados: RenomearAndar,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(_exigir_edicao),
    planta: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Troca o nome do andar em todas as salas dele. Se o nome novo já for de
    outro andar, as salas passam para lá (os dois andares viram um)."""
    _verificar_planta(db, planta_id, planta, bloquear=True)
    de, para = dados.de.strip(), dados.para.strip()
    if not para:
        raise HTTPException(422, "Dê um nome ao andar.")
    salas = _salas_no_andar(db, planta_id, de)
    if not salas:
        raise HTTPException(404, "Nenhuma sala está neste andar.")
    juntou = de != para and bool(_salas_no_andar(db, planta_id, para))
    for sala in salas:
        sala.andar = para
        if juntou:
            # No andar de destino a sala se encaixa ao lado das que já estão lá.
            sala.mapa_x = sala.mapa_y = sala.mapa_largura = sala.mapa_altura = None
    audit(db, user, "renomear_andar", "planta", planta_id,
          ip=request.client.host if request.client else None, diff={"andar": [de, para], "salas": len(salas)})
    db.commit()
    return {"ok": True, "salas": len(salas), "juntou": juntou}


@router.post("/{planta_id}/andares/excluir")
def excluir_andar(
    planta_id: int,
    dados: ExcluirAndar,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(_exigir_edicao),
    planta: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Tira o andar: as salas dele vão para "Sem andar". Nada é apagado além do nome."""
    _verificar_planta(db, planta_id, planta, bloquear=True)
    nome = dados.nome.strip()
    salas = _salas_no_andar(db, planta_id, nome)
    if not salas:
        raise HTTPException(404, "Nenhuma sala está neste andar.")
    for sala in salas:
        sala.andar = None
        sala.mapa_x = sala.mapa_y = sala.mapa_largura = sala.mapa_altura = None
    audit(db, user, "excluir_andar", "planta", planta_id,
          ip=request.client.host if request.client else None, diff={"andar": nome, "salas": len(salas)})
    db.commit()
    return {"ok": True, "salas": len(salas)}


@router.post("/{planta_id}/salas/{sala_id}/corrigir")
def corrigir_sala(
    planta_id: int,
    sala_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(_exigir_edicao),
    planta: int | None = Depends(planta_ativa_obrigatoria),
) -> dict:
    """Passa para esta sala o que a última conferência leu aqui e consta em outro lugar."""
    _verificar_planta(db, planta_id, planta)
    sala = db.get(Localizacao, sala_id)
    if sala is None or sala.deleted_at is not None or sala.planta_id not in (None, planta_id):
        raise HTTPException(404, "Sala não encontrada.")
    conferencia = _ultima_conferencia(db, [sala.id]).get(sala.id)
    if conferencia is None:
        raise HTTPException(400, "Esta sala ainda não foi conferida.")
    # Só move ativos desta planta: os de outra unidade pedem transferência.
    fora = [a for a in _fora_do_lugar(db, conferencia, planta_id)
            if a.dominio.value in _dominios(user)]
    for a in fora:
        diff = {"localizacao_id": [a.localizacao_id, sala.id], "contagem_id": conferencia.id}
        if sala.departamento_id is not None:
            # A sala é o departamento: estar nela é ser dele.
            diff["departamento_id"] = [a.departamento_id, sala.departamento_id]
            a.departamento_id = sala.departamento_id
        audit(db, user, "corrigir_local", "ativo", a.id, ip=request.client.host if request.client else None, diff=diff)
        a.localizacao_id = sala.id
    db.commit()
    return {"corrigidos": len(fora), "sala": sala.nome}


def _dominios(user: Usuario) -> set[str]:
    return set(permissoes_efetivas(user)["inventarios"])
