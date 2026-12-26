"""Regras da conferência (contagem) que valem para mais de uma tela.

* **esperados** — o que deveria estar no escopo. Na sala de um departamento
  (ver ``salas_departamento``), os ativos do departamento estão nela, como
  no Mapa 3D.
* **situacao** — lido × esperado de uma conferência: conferidos, fora do
  lugar, sem cadastro e não encontrados.
* **quadro** — a tela de Conferências: indicadores, a lista, as divergências
  à espera de aprovação e as salas que estão há muito sem conferir.
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session, selectinload

from app.core.permissoes import INVENTARIOS
from app.models.contagem import Contagem, ContagemItem, StatusContagem
from app.models.core import Ativo, Localizacao, Planta
from app.models.enums import Dominio, StatusAtivo

ABERTAS = (StatusContagem.ABERTA, StatusContagem.EM_CONTAGEM)
ENCERRADAS = (StatusContagem.APROVADA, StatusContagem.CANCELADA)
DIAS_ATRASO = 90
# Sala cujos ativos somam isto ou mais é "de alto valor" no indicador.
ALTO_VALOR = 50_000
ROTULO_DOMINIO = INVENTARIOS


def _deps_com_sala(db: Session, planta_id: int | None) -> set[int]:
    q = db.query(Localizacao.departamento_id).filter(
        Localizacao.departamento_id.isnot(None), Localizacao.deleted_at.is_(None))
    if planta_id is not None:
        q = q.filter(Localizacao.planta_id == planta_id)
    return {d for (d,) in q}


def _salas_avulsas(db: Session, planta_id: int | None) -> set[int]:
    q = db.query(Localizacao.id).filter(Localizacao.departamento_id.is_(None), Localizacao.deleted_at.is_(None))
    if planta_id is not None:
        q = q.filter(Localizacao.planta_id == planta_id)
    return {i for (i,) in q}


def sala_do_ativo(localizacao_id: int | None, departamento_id: int | None,
                  sala_do_dep: dict[int, int], avulsas: set[int]) -> int | None:
    """Onde o ativo está, para o mapa e para a conferência.

    A sala avulsa (cadastrada à mão: Almoxarifado, Rack) é um lugar físico
    escolhido de propósito — vale ela. Fora disso, o departamento manda: o
    ativo do Financeiro está na sala do Financeiro.
    """
    if localizacao_id in avulsas:
        return localizacao_id
    return sala_do_dep.get(departamento_id) or localizacao_id


def filtro_da_sala(db: Session, sala: Localizacao):
    """Condição SQL de "o ativo está nesta sala" — a mesma regra de ``sala_do_ativo``."""
    if sala.departamento_id is None:
        return Ativo.localizacao_id == sala.id
    deps = _deps_com_sala(db, sala.planta_id)
    avulsas = _salas_avulsas(db, sala.planta_id)
    fora_de_avulsa = or_(Ativo.localizacao_id.is_(None), Ativo.localizacao_id.notin_(avulsas or {0}))
    sem_sala_propria = or_(Ativo.departamento_id.is_(None), Ativo.departamento_id.notin_(deps or {0}))
    return or_(and_(Ativo.departamento_id == sala.departamento_id, fora_de_avulsa),
               and_(Ativo.localizacao_id == sala.id, sem_sala_propria))


def esperados(db: Session, contagem: Contagem, planta_id: int | None) -> list[Ativo]:
    """Ativos que DEVERIAM estar no escopo desta contagem."""
    from app.core.planta import aplicar_filtro

    q = db.query(Ativo).filter(Ativo.deleted_at.is_(None))
    # A contagem manda na planta; sem planta definida, usa a de quem consulta.
    q = aplicar_filtro(q, Ativo, contagem.planta_id or planta_id)
    if contagem.dominio:
        q = q.filter(Ativo.dominio == Dominio(contagem.dominio))
    if contagem.categoria_id:
        q = q.filter(Ativo.categoria_id == contagem.categoria_id)
    if contagem.localizacao_id:
        sala = contagem.localizacao or db.get(Localizacao, contagem.localizacao_id)
        q = q.filter(filtro_da_sala(db, sala)) if sala else q.filter(Ativo.localizacao_id == contagem.localizacao_id)
    return q.all()


def extraviados(contagem: Contagem) -> set[int]:
    try:
        return {int(x) for x in json.loads(contagem.extraviados or "[]")}
    except (TypeError, ValueError):
        return set()


def situacao(db: Session, contagem: Contagem, planta_id: int | None) -> dict:
    """Lido × esperado, com cada equipamento contado uma vez."""
    lista = esperados(db, contagem, planta_id)
    ids = {a.id for a in lista}
    itens = [i for i in contagem.itens if i.deleted_at is None]
    vistos: set = set()
    fora, sem_cadastro, lidos_ids = [], [], set()
    for i in sorted(itens, key=lambda i: (i.lido_em or datetime.min.replace(tzinfo=timezone.utc)), reverse=True):
        chave = i.ativo_id if i.ativo_id is not None else "c:" + i.codigo_lido.strip().upper()
        if chave in vistos:
            continue
        vistos.add(chave)
        if i.ativo_id is None:
            sem_cadastro.append(i)
        elif i.ativo_id in ids:
            lidos_ids.add(i.ativo_id)
        else:
            fora.append(i)
    nao_encontrados = [a for a in lista if a.id not in lidos_ids]
    inicio = min((i.lido_em for i in itens if i.lido_em), default=None)
    finalizada = contagem.status not in ABERTAS
    return {
        "esperados": len(lista),
        "conferidos": len(lidos_ids),
        "fora": fora,
        "sem_cadastro": sem_cadastro,
        # Durante a leitura, o que falta ainda não é divergência: só passa a
        # ser quando a leitura termina.
        "nao_encontrados": nao_encontrados if finalizada else [],
        "faltando": len(nao_encontrados),
        "divergencias": len(fora) + len(sem_cadastro) + (len(nao_encontrados) if finalizada else 0),
        "inicio": inicio,
    }


# ---------------------------------------------------------------------------
# Quadro
# ---------------------------------------------------------------------------
def _iso(valor: datetime | None) -> str | None:
    """Data com fuso: o SQLite devolve sem, e o navegador leria como hora local."""
    if valor is None:
        return None
    if valor.tzinfo is None:
        valor = valor.replace(tzinfo=timezone.utc)
    return valor.isoformat()


def _titulo(c: Contagem) -> str:
    if c.localizacao is not None:
        return " · ".join(x for x in (c.localizacao.nome, c.localizacao.andar or (c.planta.nome if c.planta else None)) if x)
    return c.nome


def _linha(db: Session, c: Contagem, planta_id: int | None) -> dict:
    s = situacao(db, c, planta_id)
    sub = [ROTULO_DOMINIO.get(c.dominio or "", "Todos os inventários")]
    if c.localizacao is not None and c.nome and not c.nome.lower().startswith("conferência"):
        sub.append(c.nome)
    elif c.localizacao is None and c.planta is not None:
        sub.append(c.planta.nome)
    if c.aberta_por is not None:
        sub.append(f"aberta por {c.aberta_por.nome}")
    return {
        "id": c.id,
        "nome": c.nome,
        "titulo": _titulo(c),
        "sub": " · ".join(sub[:2]),
        "status": c.status.value,
        "planta_id": c.planta_id,
        "planta": c.planta.nome if c.planta else None,
        "localizacao_id": c.localizacao_id,
        # Encerrada mostra a fotografia do fim da leitura; a que espera
        # aprovação acompanha as decisões (mover, cadastrar) tomadas nela.
        "esperados": c.esperados_final if c.esperados_final is not None and c.status in ENCERRADAS else s["esperados"],
        "conferidos": c.conferidos_final if c.conferidos_final is not None and c.status in ENCERRADAS else s["conferidos"],
        "divergencias": s["divergencias"],
        "aberta_em": _iso(c.aberta_em),
        "inicio": _iso(s["inicio"]),
        "finalizada_em": _iso(c.finalizada_em),
        "aprovada_em": _iso(c.aprovada_em),
        "agendada_para": c.agendada_para,
        "baixados": c.baixados,
        "extraviados": len(extraviados(c)),
    }


def _nome_do_lugar(a: Ativo, sala_por_dep: dict[int, str]) -> str:
    if a.localizacao is not None and a.localizacao.departamento_id is None:
        return a.localizacao.nome
    return sala_por_dep.get(a.departamento_id) or (a.localizacao.nome if a.localizacao else None) or "sem sala"


def _divergencias(db: Session, finalizadas: list[Contagem], planta_id: int | None) -> list[dict]:
    sala_por_dep = {d: n for d, n in db.query(Localizacao.departamento_id, Localizacao.nome)
                    .filter(Localizacao.departamento_id.isnot(None), Localizacao.deleted_at.is_(None))}
    saida = []
    for c in finalizadas:
        s = situacao(db, c, planta_id)
        onde = c.localizacao.nome if c.localizacao else c.nome
        marcados = extraviados(c)
        for i in s["fora"]:
            a = i.ativo
            dominio = getattr(a.dominio, "value", a.dominio)
            outro_inventario = bool(c.dominio) and dominio != c.dominio
            outra_planta = c.planta_id is not None and a.planta_id != c.planta_id
            # Mover só resolve quando o problema é a sala. Outro inventário ou
            # outra planta continuam fora do escopo mesmo depois de mover.
            cadastro = (f"inventário de {ROTULO_DOMINIO.get(dominio, dominio).lower()}" if outro_inventario
                        else f"outra planta ({a.planta.nome})" if outra_planta and a.planta else _nome_do_lugar(a, sala_por_dep))
            saida.append({"tipo": "fora", "contagem_id": c.id, "ativo_id": a.id, "patrimonio": a.patrimonio or a.numero_serie,
                          "cadastro": cadastro, "lido": onde,
                          "pode_mover": c.localizacao_id is not None and not outro_inventario and not outra_planta})
        for a in s["nao_encontrados"]:
            saida.append({"tipo": "ausente", "contagem_id": c.id, "ativo_id": a.id, "patrimonio": a.patrimonio or a.numero_serie,
                          "esperado": onde, "extraviado": a.id in marcados})
        if s["sem_cadastro"]:
            saida.append({"tipo": "sem_cadastro", "contagem_id": c.id, "quantidade": len(s["sem_cadastro"]),
                          "codigos": [i.codigo_lido for i in s["sem_cadastro"]][:20], "lido": onde})
    return saida


def _salas_atrasadas(db: Session, planta_id: int | None, hoje: date) -> list[dict]:
    salas_q = db.query(Localizacao).filter(Localizacao.deleted_at.is_(None), Localizacao.planta_id.isnot(None))
    if planta_id is not None:
        salas_q = salas_q.filter(Localizacao.planta_id == planta_id)
    salas = salas_q.all()
    if not salas:
        return []
    sala_do_dep = {(s.planta_id, s.departamento_id): s.id for s in salas if s.departamento_id is not None}
    avulsas = {s.id for s in salas if s.departamento_id is None}

    ativos_q = db.query(Ativo.planta_id, Ativo.localizacao_id, Ativo.departamento_id, Ativo.valor).filter(
        Ativo.deleted_at.is_(None), Ativo.status != StatusAtivo.DESCARTADO)
    if planta_id is not None:
        ativos_q = ativos_q.filter(Ativo.planta_id == planta_id)
    qtd: dict[int, int] = defaultdict(int)
    valor: dict[int, float] = defaultdict(float)
    for p, loc, dep, v in ativos_q:
        sala = loc if loc in avulsas else (sala_do_dep.get((p, dep)) or loc)
        if sala:
            qtd[sala] += 1
            valor[sala] += float(v or 0)

    ids = [s.id for s in salas]
    ultima = dict(db.query(Contagem.localizacao_id, func.max(func.coalesce(Contagem.finalizada_em, Contagem.aberta_em)))
                  .filter(Contagem.localizacao_id.in_(ids), Contagem.deleted_at.is_(None),
                          Contagem.status.in_((StatusContagem.FINALIZADA, StatusContagem.APROVADA)))
                  .group_by(Contagem.localizacao_id))
    em_aberto = {i for (i,) in db.query(Contagem.localizacao_id).filter(
        Contagem.localizacao_id.in_(ids), Contagem.deleted_at.is_(None), Contagem.status.in_(ABERTAS))}
    plantas = {p.id: p.nome for p in db.query(Planta)}

    saida = []
    for s in salas:
        if not qtd.get(s.id) or s.id in em_aberto:
            continue
        quando = ultima.get(s.id)
        if isinstance(quando, str):  # SQLite devolve texto no max()
            quando = datetime.fromisoformat(quando)
        dias = (hoje - quando.date()).days if quando else None
        if dias is not None and dias <= DIAS_ATRASO:
            continue
        saida.append({"id": s.id, "nome": s.nome, "andar": s.andar, "planta_id": s.planta_id,
                      "planta": plantas.get(s.planta_id), "dias": dias, "ativos": qtd[s.id],
                      "valor": round(valor[s.id], 2), "alto_valor": valor[s.id] >= ALTO_VALOR})
    # Nunca conferida primeiro; depois a mais antiga; empate, a mais valiosa.
    saida.sort(key=lambda x: (x["dias"] is not None, -(x["dias"] or 0), -x["valor"]))
    return saida


def _acuracidade(db: Session, base, planta_id: int | None, agora: datetime) -> dict:
    def janela(inicio: datetime, fim: datetime) -> tuple[int, int, int]:
        lista = (base().filter(Contagem.status == StatusContagem.APROVADA,
                               Contagem.aprovada_em >= inicio, Contagem.aprovada_em < fim)
                 .options(selectinload(Contagem.itens)).all())
        esperado = conferido = 0
        for c in lista:
            if c.esperados_final is None:
                s = situacao(db, c, planta_id)
                e, f = s["esperados"], s["conferidos"]
            else:
                e, f = c.esperados_final, c.conferidos_final or 0
            esperado += e
            conferido += f
        return esperado, conferido, len(lista)

    e, f, n = janela(agora - timedelta(days=90), agora + timedelta(minutes=1))
    e0, f0, _ = janela(agora - timedelta(days=180), agora - timedelta(days=90))
    pct = round(f / e * 100, 1) if e else None
    antes = round(f0 / e0 * 100, 1) if e0 else None
    return {"pct": pct, "delta": round(pct - antes, 1) if pct is not None and antes is not None else None,
            "conferencias": n}


def quadro(db: Session, planta_id: int | None, aba: str, eh_admin: bool, dominio: str | None = None) -> dict:
    from app.core.planta import aplicar_filtro

    agora = datetime.now(timezone.utc)

    def base():
        q = db.query(Contagem).filter(Contagem.deleted_at.is_(None))
        if dominio:  # sem inventário definido, a contagem vale para todos
            q = q.filter(or_(Contagem.dominio.is_(None), Contagem.dominio == dominio))
        return aplicar_filtro(q, Contagem, planta_id)

    carregar = (selectinload(Contagem.itens).selectinload(ContagemItem.ativo).selectinload(Ativo.localizacao),
                selectinload(Contagem.localizacao), selectinload(Contagem.planta), selectinload(Contagem.aberta_por))
    abertas = base().filter(Contagem.status.in_(ABERTAS)).options(*carregar).all()
    finalizadas = (base().filter(Contagem.status == StatusContagem.FINALIZADA).options(*carregar)
                   .order_by(Contagem.finalizada_em.desc()).all())
    contagens = {
        "abertas": len(abertas) + len(finalizadas),
        "aprovadas": base().filter(Contagem.status == StatusContagem.APROVADA).count(),
        "canceladas": base().filter(Contagem.status == StatusContagem.CANCELADA).count(),
    }

    if aba == "aprovadas":
        linhas = [_linha(db, c, planta_id) for c in base().filter(Contagem.status == StatusContagem.APROVADA)
                  .options(*carregar).order_by(Contagem.aprovada_em.desc()).limit(50)]
    elif aba == "canceladas":
        linhas = [_linha(db, c, planta_id) for c in base().filter(Contagem.status == StatusContagem.CANCELADA)
                  .options(*carregar).order_by(Contagem.aberta_em.desc()).limit(50)]
    else:
        ordem = {StatusContagem.FINALIZADA: 0, StatusContagem.EM_CONTAGEM: 1, StatusContagem.ABERTA: 2}
        todas = sorted(finalizadas + abertas, key=lambda c: (
            ordem[c.status], c.agendada_para or date.min, -(c.aberta_em.timestamp() if c.aberta_em else 0)))
        linhas = [_linha(db, c, planta_id) for c in todas]

    por_planta: dict[str, int] = defaultdict(int)
    for c in abertas:
        por_planta[c.planta.nome if c.planta else ""] += 1
    primeira = None
    if finalizadas:
        c = finalizadas[0]
        primeira = {"id": c.id, "titulo": c.localizacao.nome if c.localizacao else c.nome,
                    "divergencias": situacao(db, c, planta_id)["divergencias"]}

    atrasadas = _salas_atrasadas(db, planta_id, agora.date())
    return {
        "kpis": {
            "acuracidade": _acuracidade(db, base, planta_id, agora),
            "andamento": {"total": len(abertas),
                          "por_planta": [{"nome": n, "quantidade": q} for n, q in sorted(por_planta.items())]},
            "aprovacao": {"total": len(finalizadas), "primeira": primeira},
            "atrasadas": {"total": len(atrasadas), "alto_valor": sum(1 for s in atrasadas if s["alto_valor"])},
        },
        "contagens": contagens,
        "linhas": linhas,
        "divergencias": _divergencias(db, finalizadas, planta_id),
        "salas_atrasadas": atrasadas[:8],
        "pode_aprovar": eh_admin,
    }
