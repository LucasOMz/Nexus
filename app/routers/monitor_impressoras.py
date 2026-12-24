"""Monitoramento de impressoras por SNMP.

O agente do Nexus roda em computador; impressora não instala agente. Aqui a coleta é direta, pelo
protocolo que a impressora já fala — e o **contador de páginas deixa de ser
manual**.

Só lê da impressora e grava a leitura do contador. Não altera o cadastro: se o
modelo ou a série vierem diferentes, isso é divergência para a pessoa decidir,
não motivo para sobrescrever dado que alguém digitou.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import NamedTuple

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.deps import require_admin, require_module, require_write
from app.core.permissoes import pode_inventario, pode_modulo
from app.core.planta import aplicar_filtro, planta_ativa_obrigatoria
from app.database import get_db
from app.models.contrato import Contrato
from app.models.core import Ativo, Planta, Usuario
from app.models.enums import Dominio, FormaAquisicao
from app.models.impressora import (
    AtivoImpressora,
    EstadoMonitorImpressora,
    EventoMonitorImpressora,
    LeituraContador,
    PoliticaMonitorImpressoras,
)
from app.services import monitor_impressoras as monitor
from app.services import snmp_service
from app.services.audit_service import audit
from app.services.config_service import obter_config

log = logging.getLogger("app.monitor.impressoras")

router = APIRouter(prefix="/monitor/impressoras", tags=["impressoras"])


class PoliticaAlertas(BaseModel):
    percentual: int = Field(ge=0, le=100, strict=True)
    alertar_pecas: bool


_exigir_modulo = require_module("monitor")


def usuario_do_monitor(user: Usuario = Depends(_exigir_modulo)) -> Usuario:
    """Acesso ao módulo Monitor E ao inventário de impressoras."""
    if not pode_inventario(user, Dominio.IMPRESSORA.value):
        raise HTTPException(403, "Sem acesso a este inventário")
    return user


def _politica_da_planta(db: Session, planta_id: int) -> monitor.PoliticaMonitor:
    geral, plantas = monitor.politicas(db)
    return plantas.get(planta_id, geral)


@router.get("/configuracao-alertas")
def ler_configuracao_alertas(
    db: Session = Depends(get_db), _: Usuario = Depends(require_admin),
) -> PoliticaAlertas:
    geral, _ = monitor.politicas(db)
    return PoliticaAlertas(percentual=geral.percentual, alertar_pecas=geral.alertar_pecas)


@router.put("/configuracao-alertas")
def salvar_configuracao_alertas(
    body: PoliticaAlertas, request: Request,
    db: Session = Depends(get_db), user: Usuario = Depends(require_admin),
) -> PoliticaAlertas:
    cfg = obter_config(db)
    db.refresh(cfg, with_for_update=True)
    antes = ler_configuracao_alertas(db, user)
    if antes != body:
        cfg.impressoras_alerta_percentual = body.percentual
        cfg.impressoras_alertar_pecas = body.alertar_pecas
        politica = db.get(PoliticaMonitorImpressoras, 0)
        if politica:
            politica.valores = {**politica.valores, **body.model_dump()}
        audit(db, user, "impressoras_alertas_configurados", "configuracao", cfg.id,
              ip=request.client.host if request.client else None,
              diff={"antes": antes.model_dump(), "depois": body.model_dump()})
        db.commit()
    return body


class AjusteMonitor(BaseModel):
    herdar: bool = False
    politica: monitor.PoliticaGeral


@router.get("/configuracao-coleta")
def ler_configuracao_coleta(
    escopo: int = Query(default=0, ge=0), db: Session = Depends(get_db),
    _: Usuario = Depends(require_admin),
):
    if escopo and not db.get(Planta, escopo):
        raise HTTPException(404, "Planta não encontrada.")
    geral, plantas = monitor.politicas(db)
    politica = plantas.get(escopo, geral).model_dump()
    return {"herdar": bool(escopo and escopo not in plantas),
            "politica": {**politica, "maximo_servidor": geral.maximo_servidor}}


@router.put("/configuracao-coleta")
def salvar_configuracao_coleta(
    body: AjusteMonitor, request: Request, escopo: int = Query(default=0, ge=0),
    db: Session = Depends(get_db), user: Usuario = Depends(require_admin),
):
    if escopo and not db.get(Planta, escopo):
        raise HTTPException(404, "Planta não encontrada.")
    if body.herdar and not escopo:
        raise HTTPException(422, "Somente plantas podem herdar a configuração geral.")
    cfg = obter_config(db)
    db.refresh(cfg, with_for_update=True)
    linha = db.get(PoliticaMonitorImpressoras, escopo)
    antes = linha.valores if linha else None
    depois = None if body.herdar else body.politica.model_dump(
        exclude={"maximo_servidor"} if escopo else None,
    )
    if antes != depois:
        if depois is None:
            db.delete(linha)
        elif linha is None:
            db.add(PoliticaMonitorImpressoras(escopo_id=escopo, valores=depois))
        else:
            linha.valores = depois
        audit(db, user, "impressoras_politica_coleta", "configuracao", escopo,
              ip=request.client.host if request.client else None,
              diff={"antes": antes, "depois": depois})
        db.commit()
    return ler_configuracao_coleta(escopo, db, user)


def _impressoras(
    db: Session, planta_id: int | None, ids: list[int] | None = None,
) -> list[tuple[Ativo, AtivoImpressora | None]]:
    q = (
        db.query(Ativo, AtivoImpressora)
        .outerjoin(AtivoImpressora, AtivoImpressora.ativo_id == Ativo.id)
        .options(joinedload(Ativo.departamento), joinedload(Ativo.localizacao))
        .filter(Ativo.deleted_at.is_(None), Ativo.dominio == Dominio.IMPRESSORA)
    )
    q = aplicar_filtro(q, Ativo, planta_id)
    if ids is not None:
        q = q.filter(Ativo.id.in_(ids))
    return q.all()


class _Leitura(NamedTuple):
    data_leitura: datetime
    contador: int


def _duas_ultimas(
    db: Session, ids: list[int], series: dict[int, list[tuple[datetime, int]]], desde: datetime,
) -> dict[int, tuple[_Leitura | None, _Leitura | None]]:
    """Última leitura e a anterior de cada impressora, sem uma consulta por impressora.

    As séries já trazem tudo desde `desde` e a última antes dele. Só falta a
    penúltima de quem não teve leitura nenhuma no período.
    """
    saida: dict[int, tuple[_Leitura | None, _Leitura | None]] = {}
    paradas = []
    for i in ids:
        serie = series.get(i, [])
        ultima = _Leitura(*serie[-1]) if serie else None
        anterior = _Leitura(*serie[-2]) if len(serie) > 1 else None
        saida[i] = (ultima, anterior)
        if ultima and not anterior and ultima.data_leitura < monitor.utc(desde):
            paradas.append(i)
    if paradas:
        ordem = func.row_number().over(
            partition_by=LeituraContador.ativo_id,
            order_by=(LeituraContador.data_leitura.desc(), LeituraContador.id.desc()))
        q = (select(LeituraContador.ativo_id, LeituraContador.data_leitura, LeituraContador.contador, ordem.label("n"))
             .where(LeituraContador.ativo_id.in_(paradas), LeituraContador.deleted_at.is_(None)).subquery())
        for i, em, contador in db.execute(select(q.c.ativo_id, q.c.data_leitura, q.c.contador).where(q.c.n == 2)):
            saida[i] = (saida[i][0], _Leitura(monitor.utc(em), contador))
    return saida


def _leituras_recentes(db: Session, ativo_id: int) -> tuple[LeituraContador | None, LeituraContador | None]:
    leituras = (
        db.query(LeituraContador)
        .filter(LeituraContador.ativo_id == ativo_id,
                LeituraContador.deleted_at.is_(None))
        .order_by(LeituraContador.data_leitura.desc(), LeituraContador.id.desc())
        .limit(2).all()
    )
    return (leituras[0] if leituras else None, leituras[1] if len(leituras) == 2 else None)


def _endereco(ficha: AtivoImpressora | None, ativo: Ativo) -> str | None:
    """Onde a impressora responde.

    O IP do cadastro vem primeiro; sem ele, o hostname serve — muitas redes
    resolvem o nome da impressora por DNS.
    """
    return monitor.endereco(ficha)


def _linha(
    ativo: Ativo, ficha: AtivoImpressora | None,
    leituras: tuple[LeituraContador | _Leitura | None, LeituraContador | _Leitura | None],
) -> dict:
    """Situação conhecida da impressora, sem tocar na rede."""
    ultima, anterior = leituras

    dias = None
    if ultima and anterior and ultima.data_leitura and anterior.data_leitura:
        dias = (ultima.data_leitura - anterior.data_leitura).days

    return {
        "ativo_id": ativo.id,
        "patrimonio": ativo.patrimonio,
        "modelo": ativo.modelo,
        "marca": ativo.marca,
        "endereco": _endereco(ficha, ativo),
        "com_snmp": bool(_endereco(ficha, ativo)),
        "contador_cadastro": ficha.contador_paginas if ficha else None,
        # A foto vem JUNTO com a lista, não numa segunda chamada por
        # impressora.
        #
        # O cartão do monitor mostra a imagem ao lado esquerdo. Buscá-la
        # depois faria a tela piscar: cada cartão apareceria sem foto e
        # ganharia a sua uma a uma, na ordem em que as requisições voltassem.
        "foto_id": ativo.foto_id,
        "tipo_impressao": (
            getattr(ficha.tipo_impressao, "value", ficha.tipo_impressao)
            if ficha and ficha.tipo_impressao else None
        ),
        "ultima_leitura": ultima.contador if ultima else None,
        "ultima_leitura_em": ultima.data_leitura if ultima else None,
        "consumo_desde_a_anterior": (
            (ultima.contador - anterior.contador)
            if ultima and anterior else None
        ),
        "dias_entre_leituras": dias,
    }


def _series_de_contador(db: Session, ids: list[int], desde: datetime) -> dict[int, list[tuple[datetime, int]]]:
    """Leituras de cada impressora a partir de `desde`, com a última anterior a ele.

    A leitura anterior é a base: sem ela, a primeira página do período não
    teria de onde ser contada.
    """
    if not ids:
        return {}
    base = (select(LeituraContador.ativo_id, func.max(LeituraContador.data_leitura).label("em"))
            .where(LeituraContador.ativo_id.in_(ids), LeituraContador.deleted_at.is_(None),
                   LeituraContador.data_leitura < desde)
            .group_by(LeituraContador.ativo_id).subquery())
    consulta = (select(LeituraContador.ativo_id, LeituraContador.data_leitura, LeituraContador.contador)
                .outerjoin(base, (base.c.ativo_id == LeituraContador.ativo_id) & (base.c.em == LeituraContador.data_leitura))
                .where(LeituraContador.ativo_id.in_(ids), LeituraContador.deleted_at.is_(None),
                       (LeituraContador.data_leitura >= desde) | base.c.em.isnot(None))
                .order_by(LeituraContador.ativo_id, LeituraContador.data_leitura, LeituraContador.id))
    series: dict[int, list[tuple[datetime, int]]] = {}
    for ativo_id, em, contador in db.execute(consulta):
        series.setdefault(ativo_id, []).append((monitor.utc(em), contador))
    return series


def _paginas(serie: list[tuple[datetime, int]], inicio: datetime, fim: datetime) -> int | None:
    """Páginas impressas entre `inicio` e `fim`; None quando não há como saber.

    Soma só os saltos positivos: contador zerado por troca de placa não pode
    virar consumo negativo nem apagar o que foi impresso antes da troca.
    """
    antes = [c for em, c in serie if em < inicio]
    dentro = [c for em, c in serie if inicio <= em < fim]
    pontos = antes[-1:] + dentro
    if len(pontos) < 2:
        return None
    return sum(max(0, b - a) for a, b in zip(pontos, pontos[1:]))


def _rateio_locacao(db: Session, ativos: list[Ativo]) -> dict[int, float]:
    """Mensalidade de cada impressora locada: o contrato dividido pelos ativos que cobre."""
    contratos = {a.contrato_id for a in ativos
                 if a.contrato_id and a.forma_aquisicao == FormaAquisicao.LOCADO}
    if not contratos:
        return {}
    valores = dict(db.execute(select(Contrato.id, Contrato.valor_mensal)
                              .where(Contrato.id.in_(contratos), Contrato.deleted_at.is_(None))).all())
    cobertos = dict(db.execute(select(Ativo.contrato_id, func.count(Ativo.id))
                               .where(Ativo.contrato_id.in_(contratos), Ativo.deleted_at.is_(None))
                               .group_by(Ativo.contrato_id)).all())
    return {a.id: float(valores[a.contrato_id]) / cobertos[a.contrato_id]
            for a in ativos
            if a.forma_aquisicao == FormaAquisicao.LOCADO and valores.get(a.contrato_id) and cobertos.get(a.contrato_id)}


# ---------------------------------------------------------------------------
@router.get("", response_model=dict)
def painel(
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(usuario_do_monitor),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    """Situação de todas as impressoras, com o que já se sabe do contador."""
    impressoras = _impressoras(db, planta_id)

    agora = datetime.now().astimezone()
    inicio_mes = agora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    inicio_anterior = (inicio_mes - timedelta(days=1)).replace(day=1)
    # O mês corrente ainda não acabou: compará-lo com o mês anterior INTEIRO
    # mostraria queda todo começo de mês. Compara com o mesmo trecho dele.
    mesmo_ponto_anterior = min(inicio_anterior + (agora - inicio_mes), inicio_mes)
    ha_30_dias = agora - timedelta(days=30)
    ids = [a.id for a, _ in impressoras]
    desde = min(inicio_anterior, ha_30_dias)
    series = _series_de_contador(db, ids, desde)
    recentes = _duas_ultimas(db, ids, series, desde)

    itens = []
    paginas_mes = paginas_anterior = 0
    comparaveis = 0
    for ativo, ficha in impressoras:
        item = _linha(ativo, ficha, recentes[ativo.id])
        serie = series.get(ativo.id, [])
        item["planta"] = ativo.planta.nome if ativo.planta else None
        item["paginas_30_dias"] = _paginas(serie, ha_30_dias, agora)
        item["departamento"] = ativo.departamento.nome if ativo.departamento else None
        item["local"] = ativo.localizacao.nome if ativo.localizacao else None
        mes = _paginas(serie, inicio_mes, agora)
        anterior = _paginas(serie, inicio_anterior, mesmo_ponto_anterior)
        paginas_mes += mes or 0
        if mes is not None and anterior is not None:
            paginas_anterior += anterior
            comparaveis += mes
        itens.append(item)
    itens.sort(key=lambda x: x["patrimonio"] or "")

    custo = None
    if pode_modulo(usuario, "financeiro"):
        # Mensalidade de 30 dias dividida pelas páginas dos mesmos 30 dias, só
        # das locadas que imprimiram: uma parada não tem custo por página.
        rateio = _rateio_locacao(db, [a for a, _ in impressoras])
        paginas = {i["ativo_id"]: i["paginas_30_dias"] for i in itens}
        com_paginas = [aid for aid in rateio if paginas.get(aid)]
        if com_paginas:
            custo = {
                "valor": round(sum(rateio[aid] for aid in com_paginas)
                               / sum(paginas[aid] for aid in com_paginas), 4),
                "impressoras": len(com_paginas),
            }

    geral, plantas = monitor.politicas(db)
    politicas = [plantas.get(a.planta_id, geral) for a, _ in impressoras] or [plantas.get(planta_id, geral) if planta_id else geral]
    return {
        "itens": itens,
        "total": len(itens),
        "com_snmp": len([i for i in itens if i["com_snmp"]]),
        "snmp_disponivel": snmp_service.disponivel(),
        "paginas_mes": paginas_mes,
        # Variação só entre impressoras que têm os dois períodos lidos.
        "variacao_mes": round((comparaveis - paginas_anterior) / paginas_anterior * 100, 1) if paginas_anterior else None,
        "custo_pagina_locadas": custo,
        "coleta": {
            "ativa": any(p.coleta_ativa for p in politicas),
            "intervalos": sorted({p.intervalo_minutos for p in politicas if p.coleta_ativa}),
        },
    }


@router.get("/leituras")
def leituras_monitor(
    resposta: Response, db: Session = Depends(get_db), usuario: Usuario = Depends(usuario_do_monitor),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    if not pode_inventario(usuario, Dominio.IMPRESSORA.value):
        raise HTTPException(403, "Seu usuário não tem acesso ao inventário de impressoras.")
    resposta.headers["Cache-Control"] = "no-store"
    geral, plantas = monitor.politicas(db)
    ultima = (select(LeituraContador.data_leitura)
              .where(LeituraContador.ativo_id == Ativo.id, LeituraContador.deleted_at.is_(None))
              .order_by(LeituraContador.data_leitura.desc(), LeituraContador.id.desc()).limit(1)
              .correlate(Ativo).scalar_subquery())
    consulta = aplicar_filtro(monitor.buscar_impressoras().add_columns(ultima), Ativo, planta_id)
    saida = {}
    for i, planta, ip, host, estado, contador_em in db.execute(consulta):
        politica = plantas.get(planta, geral)
        saida[i] = {**monitor.leitura(estado, (ip or "").strip() or (host or "").strip() or None, politica),
                    "ultima_leitura_em": monitor.utc(contador_em) if contador_em else None,
                    "limite_alerta": politica.percentual}
        if saida[i]["alertas"]:
            # "8%" não diz quando acaba; o ritmo de impressão diz. Só para as
            # que têm alerta: as demais não precisam da conta a cada 15 s.
            ultima_leitura, anterior = _leituras_recentes(db, i)
            dias = ((ultima_leitura.data_leitura - anterior.data_leitura).days
                    if ultima_leitura and anterior else None)
            for alerta in saida[i]["alertas"]:
                alerta["estimativa"] = snmp_service.estimar_duracao(
                    alerta.get("percentual"), ultima_leitura.contador if ultima_leitura else None,
                    anterior.contador if anterior else None, dias)
    return saida


class PedidoColeta(BaseModel):
    ativo_id: int | None = Field(default=None, ge=1)
    contador: bool = False


@router.post("/fila", status_code=202)
def solicitar_coleta_monitor(
    body: PedidoColeta, request: Request, db: Session = Depends(get_db),
    user: Usuario = Depends(require_write), _: Usuario = Depends(usuario_do_monitor),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    consulta = aplicar_filtro(monitor.buscar_impressoras(), Ativo, planta_id)
    if body.ativo_id:
        consulta = consulta.where(Ativo.id == body.ativo_id)
    linhas = list(db.execute(consulta))
    if body.ativo_id and not linhas:
        raise HTTPException(404, "Impressora não encontrada.")
    ids = [i for i, _, ip, host, _ in linhas if (ip or "").strip() or (host or "").strip()]
    if body.ativo_id and not ids:
        raise HTTPException(400, "A impressora precisa de IP ou hostname.")
    total = monitor.enfileirar(db, ids, contador=body.contador)
    if total:
        audit(db, user, "solicitar_coleta_monitor", "ativo" if body.ativo_id else "impressoras", body.ativo_id,
              ip=request.client.host if request.client else None, diff={"total": total, "contador": body.contador})
    db.commit()
    return {"solicitadas": total, "sem_endereco": len(linhas) - total}


@router.post("/{ativo_id}/coletar", response_model=dict)
def coletar_uma(
    ativo_id: int,
    request: Request,
    comunidade: str = Query(default="public"),
    db: Session = Depends(get_db),
    user: Usuario = Depends(require_write),
    _: Usuario = Depends(usuario_do_monitor),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    """Consulta a impressora agora e grava a leitura do contador.

    Se o contador não vier, **nada é gravado** — gravar zero poluiria o
    histórico e faria o custo por página despencar.
    """
    q = db.query(Ativo).filter(
        Ativo.id == ativo_id, Ativo.deleted_at.is_(None), Ativo.dominio == Dominio.IMPRESSORA,
    )
    ativo = aplicar_filtro(q, Ativo, planta_id).first()
    if ativo is None:
        raise HTTPException(404, "Ativo não encontrado")
    ficha = db.get(AtivoImpressora, ativo_id)
    endereco = _endereco(ficha, ativo)
    if not endereco:
        raise HTTPException(
            400, "Esta impressora não tem IP nem hostname cadastrado — sem isso não há como consultá-la."
        )
    if not snmp_service.disponivel():
        raise HTTPException(
            400, "O suporte a SNMP precisa da biblioteca pysnmp (pip install pysnmp)."
        )

    # Só o endereço validado é necessário durante a espera pela impressora.
    db.rollback()
    try:
        dados = snmp_service.coletar(endereco, comunidade=comunidade)
    except snmp_service.SNMPIndisponivel as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001 — a impressora pode estar desligada
        log.warning("Falha SNMP em %s: %s", endereco, e)
        raise HTTPException(
            502, f"A impressora {endereco} não respondeu por SNMP ({type(e).__name__})."
        ) from e

    if not dados.get("respondeu"):
        raise HTTPException(502, f"A impressora {endereco} respondeu, mas sem nenhum dado conhecido.")

    ativo = q.populate_existing().first()
    if ativo is None:
        raise HTTPException(404, "Ativo não encontrado")
    ficha = db.get(AtivoImpressora, ativo_id, populate_existing=True)
    if _endereco(ficha, ativo) != endereco:
        raise HTTPException(409, "O endereço da impressora mudou durante a coleta. Atualize a leitura.")

    gravado = False
    if dados.get("contador") is not None:
        db.add(LeituraContador(
            ativo_id=ativo.id,
            contador=dados["contador"],
            observacoes=f"Coleta SNMP automática ({endereco})",
        ))
        if ficha is not None:
            ficha.contador_paginas = dados["contador"]
        gravado = True

    audit(db, user, "coletar_snmp", "ativo", ativo.id,
          ip=request.client.host if request.client else None,
          diff={"endereco": endereco, "contador": dados.get("contador")})
    db.commit()

    return {
        "ativo_id": ativo.id,
        "endereco": endereco,
        "coletado": dados,
        "contador_gravado": gravado,
        "mensagem": (
            "Contador atualizado." if gravado
            else "A impressora respondeu, mas não informou o contador."
        ),
    }


@router.post("/coletar-todas", response_model=dict)
def coletar_todas(
    request: Request,
    comunidade: str = Query(default="public"),
    db: Session = Depends(get_db),
    user: Usuario = Depends(require_write),
    _: Usuario = Depends(usuario_do_monitor),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    """Percorre todas as impressoras com endereço.

    Uma falha **não interrompe as outras**: impressora desligada numa sala não
    pode impedir a coleta das 200 restantes.
    """
    if not snmp_service.disponivel():
        raise HTTPException(400, "O suporte a SNMP precisa da biblioteca pysnmp.")

    alvos = [(ativo.id, ativo.patrimonio, _endereco(ficha, ativo))
             for ativo, ficha in _impressoras(db, planta_id)]
    db.rollback()

    ok, falhas, sem_endereco, sem_contador = 0, [], 0, 0
    leituras = {}
    for ativo_id, patrimonio, endereco in alvos:
        if not endereco:
            sem_endereco += 1
            continue
        try:
            dados = snmp_service.coletar(endereco, comunidade=comunidade)
        except Exception as e:  # noqa: BLE001
            falhas.append({"patrimonio": patrimonio, "endereco": endereco,
                           "motivo": type(e).__name__})
            continue

        if dados.get("contador") is None:
            sem_contador += 1
            continue
        leituras[ativo_id] = (patrimonio, endereco, dados["contador"])

    atuais = {ativo.id: (ativo, ficha) for ativo, ficha in _impressoras(db, planta_id, list(leituras))} if leituras else {}
    for ativo_id, (patrimonio, endereco, contador) in leituras.items():
        atual = atuais.get(ativo_id)
        if atual is None or _endereco(atual[1], atual[0]) != endereco:
            falhas.append({"patrimonio": patrimonio, "endereco": endereco,
                           "motivo": "Cadastro alterado durante a coleta"})
            continue
        _, ficha = atual
        db.add(LeituraContador(
            ativo_id=ativo_id, contador=contador,
            observacoes=f"Coleta SNMP automática ({endereco})",
        ))
        if ficha is not None:
            ficha.contador_paginas = contador
        ok += 1

    audit(db, user, "coletar_snmp_lote", "ativo", None,
          ip=request.client.host if request.client else None,
          diff={"ok": ok, "falhas": len(falhas)})
    db.commit()

    return {
        "atualizadas": ok,
        "falharam": falhas,
        "sem_endereco": sem_endereco,
        "sem_contador": sem_contador,
        "mensagem": f"{ok} impressora(s) com contador atualizado.",
    }


@router.get("/{ativo_id}/alertas", response_model=dict)
def alertas_de_suprimento(
    ativo_id: int,
    comunidade: str = Query(default="public"),
    db: Session = Depends(get_db),
    _: Usuario = Depends(usuario_do_monitor),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    """Nível de tonner e estimativa de quanto ainda dura.

    Traz os **suprimentos todos** (uma colorida tem um por cor) e a projeção
    pelo ritmo real de impressão — porque 20% não diz quando acaba, e 20% a
    5.000 páginas por dia dura horas.
    """
    q = db.query(Ativo).filter(
        Ativo.id == ativo_id, Ativo.deleted_at.is_(None), Ativo.dominio == Dominio.IMPRESSORA,
    )
    ativo = aplicar_filtro(q, Ativo, planta_id).first()
    if ativo is None:
        raise HTTPException(404, "Ativo não encontrado")
    ficha = db.get(AtivoImpressora, ativo_id)
    endereco = _endereco(ficha, ativo)
    if not endereco:
        raise HTTPException(400, "Sem IP ou hostname cadastrado para esta impressora.")

    linha = _linha(ativo, ficha, _leituras_recentes(db, ativo.id))
    politica = _politica_da_planta(db, ativo.planta_id)
    db.rollback()
    # Varredura completa: sem isso só o primeiro cartucho seria lido.
    suprimentos = _varrer_suprimentos(endereco, comunidade)
    _estimar_suprimentos(suprimentos, linha)
    return {"ativo_id": ativo_id, "endereco": endereco, "suprimentos": suprimentos,
            "alertas": snmp_service.alertas_de_suprimento(suprimentos, politica.percentual, politica.alertar_pecas)}


def _estimar_suprimentos(suprimentos: list[dict], linha: dict) -> None:
    ultima = linha["ultima_leitura"]
    consumo = linha["consumo_desde_a_anterior"]
    anterior = ultima - consumo if ultima is not None and consumo is not None else None
    for s in suprimentos:
        s["estimativa"] = snmp_service.estimar_duracao(
            s.get("percentual"), ultima, anterior, linha["dias_entre_leituras"],
        )


@router.get("/{ativo_id}/situacao", response_model=dict)
def situacao_da_impressora(
    ativo_id: int,
    armazenada: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: Usuario = Depends(usuario_do_monitor),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    """Consulta a comunicação e os suprimentos sem gravar contador."""
    if not pode_inventario(user, Dominio.IMPRESSORA.value):
        raise HTTPException(403, "Seu usuário não tem acesso ao inventário de impressoras.")
    consulta = db.query(Ativo).filter(
        Ativo.id == ativo_id, Ativo.deleted_at.is_(None), Ativo.dominio == Dominio.IMPRESSORA,
    )
    ativo = aplicar_filtro(consulta, Ativo, planta_id).first()
    if ativo is None:
        raise HTTPException(404, "Ativo não encontrado")
    ficha = db.get(AtivoImpressora, ativo_id)
    linha = _linha(ativo, ficha, _leituras_recentes(db, ativo.id))
    endereco = linha["endereco"]
    politica = _politica_da_planta(db, ativo.planta_id)
    if armazenada:
        estado = db.get(EstadoMonitorImpressora, ativo_id)
        situacao = monitor.leitura(estado, endereco, politica)
        _estimar_suprimentos(situacao["suprimentos"], linha)
        eventos = db.scalars(
            db.query(EventoMonitorImpressora)
            .filter_by(ativo_id=ativo_id, planta_id=ativo.planta_id)
            .order_by(EventoMonitorImpressora.momento.desc(), EventoMonitorImpressora.id.desc()).limit(50).statement
        )
        return {**linha, **situacao, "politica_origem": "geral" if isinstance(politica, monitor.PoliticaGeral) else "planta",
                "intervalo_minutos": politica.intervalo_minutos, "historico": [
            {"momento": monitor.utc(e.momento), "tipo": e.tipo, "dados": e.dados} for e in eventos
        ]}
    db.rollback()
    suprimentos = []
    comunicacao = "sem_endereco"
    if endereco:
        try:
            suprimentos, respondeu = snmp_service.monitorar_suprimentos(endereco)
        except snmp_service.SNMPIndisponivel:
            comunicacao = "indisponivel"
        except Exception as e:  # noqa: BLE001 — mantém o cadastro disponível se a consulta falhar
            log.warning("Falha ao verificar comunicação SNMP de %s (%s)", ativo_id, type(e).__name__)
            comunicacao = "falha_na_consulta"
        else:
            comunicacao = "online" if respondeu else "sem_resposta"
    _estimar_suprimentos(suprimentos, linha)
    return {**linha, "comunicacao": comunicacao, "verificado_em": snmp_service.carimbo(),
            "suprimentos": suprimentos,
            "alertas": snmp_service.alertas_de_suprimento(suprimentos, politica.percentual, politica.alertar_pecas)}


def _varrer_suprimentos(endereco: str, comunidade: str) -> list[dict]:
    """Percorre a tabela de suprimentos da impressora."""
    if not snmp_service.disponivel():
        raise HTTPException(400, "O suporte a SNMP precisa da biblioteca pysnmp.")
    try:
        pares = snmp_service.varrer_suprimentos(endereco, comunidade=comunidade)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            502, f"A impressora {endereco} não respondeu ({type(e).__name__})."
        ) from e
    return snmp_service.extrair_suprimentos(pares)
