"""O conteúdo dos blocos da tela inicial.

Cada bloco reaproveita a conta da tela de origem, para o número daqui ser sempre
o mesmo de lá. Quem não pode ver o módulo não recebe o bloco.
"""
from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from functools import cached_property
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.inventarios import so_os_da_conta
from app.core.permissoes import pode_inventario, pode_modulo, so_dados_basicos
from app.core.planta import aplicar_filtro
from app.models.contrato import Contrato
from app.models.core import (
    Ativo,
    Categoria,
    Departamento,
    Fornecedor,
    Manutencao,
    Planta,
    Transferencia,
    Usuario,
)
from app.models.enums import Dominio, FormaAquisicao, StatusAtivo, StatusManut
from app.models.smartphone import LinhaMovel
from app.services import linhas, montador
from app.services.blocos_reservados import sem_pessoas

log = logging.getLogger("app")

LIMITE_DA_LISTA = 30
_USO = (StatusAtivo.EM_USO, StatusAtivo.EMPRESTADO)


class Contexto:
    """O que os blocos de um mesmo pedido têm em comum, calculado uma vez só."""

    def __init__(self, db: Session, user: Usuario, planta_id: int | None, departamento: str | None = None, periodo: str | None = None) -> None:
        self.db, self.user, self.planta_id = db, user, planta_id
        self.departamento, self.periodo = departamento, periodo
        self.hoje = date.today()

    def dominios(self, op: Any) -> list[Dominio]:
        return [d for d in Dominio if pode_inventario(self.user, d.value) and op.inventario in (None, d)]

    def do_departamento(self) -> list:
        """A condição do filtro geral da tela, para consultas que têm o equipamento."""
        return [montador.do_departamento(self.departamento)] if self.departamento else []

    def ativos(self, op: Any):
        return aplicar_filtro(self.db.query(Ativo).filter(
            Ativo.deleted_at.is_(None), Ativo.status != StatusAtivo.DESCARTADO, Ativo.dominio.in_(self.dominios(op)), *self.do_departamento()),
            Ativo, self.planta_id)

    @cached_property
    def geral(self) -> dict:
        from app.routers.inicio import geral
        return geral(self.db, self.user, self.planta_id)

    @cached_property
    def painel_impressoras(self) -> dict:
        from app.routers.monitor_impressoras import painel
        return painel(self.db, self.user, self.planta_id)

    @cached_property
    def leituras(self) -> dict:
        from fastapi import Response

        from app.routers.monitor_impressoras import leituras_monitor
        return leituras_monitor(Response(), self.db, self.user, self.planta_id)


# ---------------------------------------------------------------------------
# O que já existe na tela inicial
# ---------------------------------------------------------------------------
def _inventario(c: Contexto, op: Any) -> dict:
    alvo = op.inventario.value if op.inventario else None
    achado = next((i for i in c.geral["inventarios"] if alvo in (None, i["dominio"])), None)
    return achado or {"sem_acesso": True}


def _atencao(c: Contexto, op: Any) -> dict:
    alvo = op.inventario.value if op.inventario else None
    return {"atencao": [i for i in c.geral["atencao"] if alvo is None or i["dominio"] in (None, alvo)]}


def _gestao(c: Contexto, op: Any) -> dict:
    return {"linhas": c.geral["gestao"]}


def _atividade(c: Contexto, op: Any) -> dict:
    from app.routers.inicio import _atividade as recentes
    return {"itens": recentes(c.db, c.user, c.ativos(op), 12)}


# ---------------------------------------------------------------------------
# Quantidades e valores
# ---------------------------------------------------------------------------
def _separado(c: Contexto, op: Any, q, medida) -> list[dict]:
    por = op.separar or "inventario"
    if por in ("inventario", "status"):
        coluna = Ativo.dominio if por == "inventario" else Ativo.status
        linhas_ = [(v.value, None, n) for v, n in q.with_entities(coluna, medida).group_by(coluna)]
        ordem = [x.value for x in (Dominio if por == "inventario" else StatusAtivo)]
        linhas_.sort(key=lambda x: ordem.index(x[0]))
    else:
        tabela, chave = {"departamento": (Departamento, Ativo.departamento_id), "planta": (Planta, Ativo.planta_id),
                         "categoria": (Categoria, Ativo.categoria_id)}[por]
        # Agrupa pelo nome: o mesmo departamento pode existir em várias plantas.
        q = q.outerjoin(tabela, tabela.id == chave).with_entities(tabela.nome, medida).group_by(tabela.nome)
        linhas_ = sorted(((None, nome, n) for nome, n in q), key=lambda x: (x[1] is None, -x[2], x[1] or ""))
    return [{"chave": chave, "nome": nome, "valor": float(n) if n % 1 else int(n)} for chave, nome, n in linhas_]


def _equipamentos(c: Contexto, op: Any) -> dict:
    grupos = _separado(c, op, c.ativos(op), func.count(Ativo.id))
    return {"total": sum(g["valor"] for g in grupos), "grupos": grupos}


def _valor(c: Contexto, op: Any) -> dict:
    # Locado não é patrimônio da empresa: a mesma regra do cartão Gestão.
    q = c.ativos(op).filter(or_(Ativo.forma_aquisicao.is_(None), Ativo.forma_aquisicao != FormaAquisicao.LOCADO))
    grupos = _separado(c, op, q, func.coalesce(func.sum(Ativo.valor), 0))
    return {"total": round(sum(g["valor"] for g in grupos), 2), "grupos": grupos, "quantidade": q.count()}


def _taxa_uso(c: Contexto, op: Any) -> dict:
    por: dict[str, list[int]] = {d.value: [0, 0] for d in c.dominios(op)}
    for dominio, status, n in c.ativos(op).with_entities(Ativo.dominio, Ativo.status, func.count(Ativo.id)).group_by(Ativo.dominio, Ativo.status):
        por[dominio.value][1] += n
        por[dominio.value][0] += n if status in _USO else 0
    grupos = [{"chave": d, "uso": uso, "total": total} for d, (uso, total) in por.items() if total]
    return {"uso": sum(g["uso"] for g in grupos), "total": sum(g["total"] for g in grupos), "grupos": grupos}


def _garantias(c: Contexto, op: Any) -> dict:
    q = c.ativos(op).filter(Ativo.data_garantia.between(c.hoje, c.hoje + timedelta(days=op.dias or 30)))
    qtd = func.count(Ativo.id)
    maior = q.with_entities(Ativo.marca, Ativo.modelo, qtd).group_by(Ativo.marca, Ativo.modelo).order_by(qtd.desc(), Ativo.marca, Ativo.modelo).first()
    return {
        "total": q.count(),
        "maior": {"nome": " ".join(filter(None, maior[:2])), "quantidade": maior[2]} if maior else None,
        "itens": [{"ativo_id": i, "codigo": pat or serie, "nome": " ".join(filter(None, [marca, modelo])), "data": quando.isoformat()}
                  for i, pat, serie, marca, modelo, quando in
                  q.with_entities(Ativo.id, Ativo.patrimonio, Ativo.numero_serie, Ativo.marca, Ativo.modelo, Ativo.data_garantia)
                  .order_by(Ativo.data_garantia, Ativo.id).limit(LIMITE_DA_LISTA)],
    }


# ---------------------------------------------------------------------------
# Dia a dia
# ---------------------------------------------------------------------------
def _desligamentos(c: Contexto, op: Any) -> dict:
    from app.routers.desligamentos import fila
    f = fila("abertos", LIMITE_DA_LISTA, 0, c.db, c.user, c.planta_id)
    itens = [{"nome": p["nome"], "faltam": len(p["faltam"]), "data": p["saida_em"] or p["desligado_em"]} for p in f["itens"]]
    itens += [{"nome": p["nome"], "faltam": len(p["faltam"]), "data": p["desligado_em"]} for p in f["sem_pedido"]]
    return {"total": f["abertos"], "itens": itens[:LIMITE_DA_LISTA]}


def _manutencoes(c: Contexto, op: Any) -> dict:
    from app.routers.manutencoes import SLA_DIAS_UTEIS, _data, _dias_uteis, painel
    q = (aplicar_filtro(c.db.query(Manutencao).join(Ativo, Ativo.id == Manutencao.ativo_id).outerjoin(Fornecedor, Fornecedor.id == Manutencao.fornecedor_id).filter(
        Manutencao.deleted_at.is_(None), Ativo.deleted_at.is_(None), Ativo.dominio.in_(c.dominios(op)), *c.do_departamento(),
        Manutencao.status.in_((StatusManut.ABERTA, StatusManut.EM_ANDAMENTO))), Ativo, c.planta_id)
        .with_entities(Manutencao.id, Manutencao.descricao, Manutencao.data_abertura, Manutencao.prazo_dias, Manutencao.custo,
                       Manutencao.orcamento, Manutencao.orcamento_status, Fornecedor.nome.label("fornecedor"), Ativo.id.label("ativo_id"),
                       Ativo.dominio, Ativo.patrimonio, Ativo.numero_serie, Ativo.marca, Ativo.modelo)
        .order_by(Manutencao.data_abertura, Manutencao.id))
    itens = []
    for m in q:
        dias = _dias_uteis(_data(m.data_abertura), c.hoje)
        pendente = m.orcamento_status == "pendente"
        custo = m.orcamento if pendente else m.custo
        itens.append({"id": m.id, "os": f"OS-{m.id:04d}", **_do_ativo(m), "nome": m.descricao, "dias": dias, "fora_prazo": dias > (m.prazo_dias or SLA_DIAS_UTEIS),
                      "fornecedor": m.fornecedor, "custo": float(custo) if custo is not None else None, "orcamento_pendente": pendente})
    saida = {"total": len(itens), "fora_prazo": sum(i["fora_prazo"] for i in itens)}
    if op.formato == "barras":
        por = Counter(i["fornecedor"] for i in itens)
        saida["grupos"] = [{"nome": nome, "valor": n} for nome, n in sorted(por.items(), key=lambda x: (-x[1], x[0] or ""))]
    if op.formato == "resumo":
        with so_os_da_conta(c.db, c.user):
            saida["resumo"] = json.loads(painel(op.inventario.value if op.inventario else None, c.db, c.user, c.planta_id).body)["resumo"]
    visiveis = [i for i in itens if op.quais != "alerta" or i["fora_prazo"]]
    return {**saida, "itens": visiveis[:LIMITE_DA_LISTA]}


def _do_ativo(a: Any) -> dict:
    """O que a tela precisa para dizer qual é o equipamento e abrir a ficha dele."""
    return {"ativo_id": a.ativo_id, "dominio": a.dominio.value, "codigo": a.patrimonio or a.numero_serie,
            "modelo": " ".join(filter(None, [a.marca, a.modelo])) or None}


def _emprestimos(c: Contexto, op: Any) -> dict:
    from app.models.emprestimo import Emprestimo, SituacaoEmprestimo
    from app.routers.emprestimos import _item_painel
    q = aplicar_filtro(c.db.query(Emprestimo).join(Ativo, Ativo.id == Emprestimo.ativo_id).filter(
        Emprestimo.deleted_at.is_(None), Emprestimo.situacao == SituacaoEmprestimo.RETIRADO,
        Ativo.deleted_at.is_(None), Ativo.dominio.in_(c.dominios(op)), *c.do_departamento()), Emprestimo, c.planta_id)
    itens = [_item_painel(e, c.hoje) for e in q]
    itens.sort(key=lambda i: (-i["dias_atraso"], i["fim"]))
    visiveis = [i for i in itens if op.quais != "alerta" or i["atrasado"]]
    return {"total": len(itens), "atrasados": sum(i["atrasado"] for i in itens), "hoje": c.hoje.isoformat(), "itens": [
        {"id": i["id"], "ativo_id": i["ativo_id"], "dominio": i["dominio"], "codigo": i["patrimonio"], "modelo": i["modelo"], "pessoa": i["pessoa"],
         "finalidade": i["finalidade"], "desde": i["inicio"], "atraso": i["dias_atraso"],
         "volta": i["devolucao_prevista"].date().isoformat() if i["devolucao_prevista"] else None} for i in visiveis[:LIMITE_DA_LISTA]]}


def _consumiveis(c: Contexto, op: Any) -> dict:
    from app.routers.produtos import painel_produtos
    painel = painel_produtos(op.inventario, c.db, c.user)
    ordem = {"zerado": 0, "abaixo": 1, "atencao": 2}
    itens = [{"id": i["id"], "nome": i["nome"], "saldo": i["saldo"], "minimo": i["estoque_minimo"], "baixo": i["situacao"] in ("zerado", "abaixo"),
              "dias": i["dias_restantes"], "consumo": i["consumo_mensal"], "comprar": i["comprar"], "valor_compra": i["valor_compra"]}
             for i in sorted(painel["itens"], key=lambda i: (ordem.get(i["situacao"], 3), i["nome"]))]
    quais = op.quais or ("alerta" if op.formato == "lista" else "todas")
    if quais == "alerta":
        itens = [i for i in itens if i["baixo"]]
    elif quais == "escolhidas":
        itens = [i for i in itens if i["id"] in set(op.ids or [])]
    return {"abaixo": painel["resumo"]["abaixo_minimo"], "total": len(painel["itens"]), "itens": itens[:200]}


def _linhas(c: Contexto, op: Any) -> dict:
    q = linhas.consulta(c.planta_id).where(*c.do_departamento())
    r = linhas.resumir(c.db, q)
    saida = {"total": r.total, "sem_uso": r.sem_uso, "custo": r.custo, "custo_sem_uso": r.custo_sem_uso}
    if op.formato == "barras":
        soma = func.coalesce(func.sum(LinhaMovel.valor_mensal), 0)
        por = c.db.execute(q.with_only_columns(LinhaMovel.operadora, soma, func.count(LinhaMovel.id), maintain_column_froms=True).group_by(LinhaMovel.operadora))
        saida["grupos"] = sorted(({"nome": nome, "valor": float(v), "linhas": n} for nome, v, n in por), key=lambda g: (-g["valor"], g["nome"] or ""))
    # As paradas vêm primeiro na lista.
    todas = linhas.listar(c.db, q, limite=LIMITE_DA_LISTA)
    quais = op.quais or ("todas" if op.formato == "tabela" else "alerta")
    return {**saida, "itens": [
        {"numero": linhas.fmt_numero(i["numero"]), "operadora": i["operadora"], "plano": i["plano"], "valor": i["valor_mensal"], "em_uso": i["em_uso"],
         "com_quem": i["com_quem"], "departamento": i["departamento"], "aparelho": (i["aparelho"] or {}).get("codigo")}
        for i in todas if quais != "alerta" or not i["em_uso"]]}


def _equipamento(c: Contexto, op: Any) -> dict:
    """Um equipamento só, com o que a ficha dele mostra."""
    from app.routers.ativo_ficha import _ativo
    from app.services import ficha_ativo
    if not op.ids:
        return {"escolher": True}
    try:
        ativo = _ativo(c.db, op.ids[0], c.planta_id, c.user)
    except HTTPException:
        return {"fora": True}
    f = ficha_ativo.montar(c.db, ativo, c.user, restrito=so_dados_basicos(c.user))
    hw = f["hardware"] or {}
    return {
        "ativo_id": ativo.id, "dominio": ativo.dominio.value, "codigo": ativo.patrimonio or ativo.numero_serie,
        "modelo": " ".join(filter(None, [ativo.marca, ativo.modelo])) or None, "categoria": f["categoria"], "status": ativo.status.value,
        "responsavel": (f["responsavel"] or {}).get("nome"), "departamento": f["departamento"], "local": f["local"],
        "garantia": f["garantia"] and {"fim": f["garantia"]["fim"].isoformat(), "dias": f["garantia"]["dias_restantes"]},
        "agente": {k: hw[k] for k in ("coletado_em", "online", "sistema", "memoria_gb", "disco_gb", "disco_uso_pct", "bateria_saude_pct")} if hw.get("coletado_em") else None,
        "alertas": [{k: a[k] for k in ("nivel", "titulo", "detalhe")} for a in f["alertas"] if a["nivel"] != "ok"],
    }


def _software(c: Contexto, op: Any) -> dict:
    """Só nomes, quantidades, datas e valores: chave de licença nunca vem para cá."""
    from app.routers.software import _linhas_conformidade
    from app.services import painel_software
    with so_os_da_conta(c.db, c.user):
        p = painel_software.montar(c.db, c.planta_id, _linhas_conformidade(c.db, c.planta_id))
    return {
        "indice": p["indice"], "gasto": float(p["gasto"]["anual"]), "ocioso": float(p["gasto"]["ocioso"]), "licencas": p["contagens"]["licencas"],
        "riscos": [{k: r[k] for k in ("nivel", "titulo", "detalhe")} for r in p["riscos"]],
        "itens": [{"nome": i["software"], "fabricante": i["fabricante"], "licencas": i["licencas"], "em_uso": i["em_uso"], "vencida": i["vencida"],
                   "validade": i["validade"].isoformat() if i["validade"] else None, "gasto": float(i["gasto_anual"])} for i in p["tabela"]],
    }


def _contagens(c: Contexto, op: Any) -> dict:
    from app.services.conferencias import quadro
    with so_os_da_conta(c.db, c.user):
        q = quadro(c.db, c.planta_id, "abertas", False, op.inventario.value if op.inventario else None)
    k = q["kpis"]
    return {
        "acuracidade": k["acuracidade"]["pct"], "delta": k["acuracidade"]["delta"], "andamento": k["andamento"]["total"], "aprovacao": k["aprovacao"]["total"],
        "itens": [{"nome": i["titulo"], "detalhe": i["sub"], "status": i["status"], "esperados": i["esperados"], "conferidos": i["conferidos"],
                   "divergencias": i["divergencias"], "agendada_para": i["agendada_para"].isoformat() if i["agendada_para"] else None}
                  for i in q["linhas"][:LIMITE_DA_LISTA]],
        "atrasadas": k["atrasadas"]["total"],
        "salas": [{"nome": s["nome"], "planta": s["planta"], "dias": s["dias"], "ativos": s["ativos"]} for s in q["salas_atrasadas"]],
    }


def _transferencias(c: Contexto, op: Any) -> dict:
    from app.routers.transferencias import _em_andamento, _serializar, pendentes_para_mim
    q = c.db.query(Transferencia).join(Ativo, Ativo.id == Transferencia.ativo_id).filter(
        Ativo.dominio.in_(c.dominios(op)), *c.do_departamento(), Transferencia.status.in_(("aguardando_destino", "aguardando_admin", "aprovada", "em_transito")))
    if c.planta_id is not None:
        q = q.filter(or_(Transferencia.planta_origem_id == c.planta_id, Transferencia.planta_destino_id == c.planta_id))
    abertas = [t for t in q.order_by(Transferencia.id) if _em_andamento(t)]
    minhas = {t["id"] for t in pendentes_para_mim(c.db, c.user)["itens"]}
    etapas = Counter(t.status for t in abertas)
    itens = []
    for t in abertas:
        if op.quais == "alerta" and t.id not in minhas:
            continue
        d = _serializar(t)
        itens.append({"ativo_id": t.ativo_id, "dominio": t.ativo.dominio.value, "codigo": t.ativo.patrimonio or t.ativo.numero_serie,
                      "modelo": " ".join(filter(None, [t.ativo.marca, t.ativo.modelo])) or None, "origem": d["planta_origem"], "destino": d["planta_destino"],
                      "etapa": t.status, "pedido_por": d["solicitado_por"], "quando": d["criado_em"], "decidir": t.id in minhas, "pedido": d})
    return {"total": len(abertas), "decidir": sum(t.id in minhas for t in abertas),
            "etapas": [{"chave": e, "valor": etapas[e]} for e in ("aguardando_destino", "aguardando_admin", "aprovada", "em_transito") if etapas[e]],
            "itens": itens[:LIMITE_DA_LISTA]}


def _contratos(c: Contexto, op: Any) -> dict:
    limite = c.hoje + timedelta(days=op.dias or 60)
    abertos = (aplicar_filtro(c.db.query(Contrato).filter(
        Contrato.deleted_at.is_(None), or_(Contrato.fim.is_(None), Contrato.fim >= c.hoje)), Contrato, c.planta_id)
        .order_by(Contrato.fim, Contrato.id).all())
    vencendo = [k for k in abertos if k.fim and k.fim <= limite]
    return {"total": len(abertos), "vencendo": len(vencendo),
            "custo": float(sum(k.valor_mensal or 0 for k in abertos)) if pode_modulo(c.user, "financeiro") else None,
            "itens": [{"numero": k.numero, "nome": k.fornecedor.nome if k.fornecedor else None, "data": k.fim.isoformat()}
                      for k in vencendo[:LIMITE_DA_LISTA]]}


# ---------------------------------------------------------------------------
# Impressão
# ---------------------------------------------------------------------------
def _paginas(c: Contexto, op: Any) -> dict:
    from app.routers.monitor_impressoras import _paginas as contar
    from app.routers.monitor_impressoras import _series_de_contador
    agora = datetime.now().astimezone()
    inicio = agora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    marcos = [inicio]
    for _ in range((op.meses or 6) - 1):
        # O dia 1 do mês anterior, no fuso daquele dia.
        anterior = marcos[0].date() - timedelta(days=1)
        marcos.insert(0, datetime(anterior.year, anterior.month, 1).astimezone())
    series = _series_de_contador(c.db, [i["ativo_id"] for i in c.painel_impressoras["itens"]], marcos[0])
    fins = [*marcos[1:], agora]
    meses = []
    for de, ate in zip(marcos, fins, strict=True):
        lidas = [n for s in series.values() if (n := contar(s, de, ate)) is not None]
        # Mês sem nenhuma leitura não é mês sem impressão.
        meses.append({"mes": f"{de:%Y-%m}", "paginas": sum(lidas) if lidas else None})
    return {"meses": meses, "mes": c.painel_impressoras["paginas_mes"], "variacao": c.painel_impressoras["variacao_mes"]}


def _impressoras(c: Contexto, op: Any) -> dict:
    limite = op.limite or 25
    quais = op.quais or "todas"
    escolhidas = set(op.ids or [])
    itens, online, vigiadas = [], 0, 0
    for p in c.painel_impressoras["itens"]:
        if (quais == "escolhidas" and p["ativo_id"] not in escolhidas) or (c.departamento and p["departamento"] != c.departamento):
            continue
        leitura = c.leituras.get(p["ativo_id"]) or {}
        dias = {a["indice"]: a["estimativa"]["dias_restantes"] for a in leitura.get("alertas", [])
                if (a.get("estimativa") or {}).get("aplicavel")}
        toner = [{"nome": s.get("descricao"), "percentual": s.get("percentual"), "dias": dias.get(s.get("indice"))}
                 for s in leitura.get("suprimentos", []) if s.get("categoria") not in ("peca", "residuos")]
        comunicacao = leitura.get("comunicacao") or "aguardando"
        vigiadas += bool(p["com_snmp"])
        online += comunicacao == "online"
        baixo = any(s["percentual"] is not None and s["percentual"] <= limite for s in toner)
        if quais == "alerta" and not (baixo or comunicacao in ("sem_resposta", "falha_na_consulta")):
            continue
        itens.append({
            "ativo_id": p["ativo_id"], "nome": p["patrimonio"], "modelo": " ".join(filter(None, [p["marca"], p["modelo"]])),
            "local": p["local"] or p["departamento"], "planta": p["planta"], "endereco": p["endereco"],
            "contador": p["ultima_leitura"] if p["ultima_leitura"] is not None else p["contador_cadastro"],
            "paginas": p["paginas_30_dias"], "comunicacao": comunicacao if p["com_snmp"] else "sem_endereco",
            "lido_em": leitura.get("ultimo_sucesso_em"), "toner": toner,
        })
    return {"itens": itens, "online": online, "vigiadas": vigiadas, "total": len(c.painel_impressoras["itens"])}


# ---------------------------------------------------------------------------
# Montado pela pessoa
# ---------------------------------------------------------------------------
def _montado(c: Contexto, op: Any) -> dict:
    if op.montagem is None:
        return {"montar": True}
    return montador.montar(c.db, c.user, c.planta_id, op.montagem, op.formato, op.inventario.value if op.inventario else None, c.departamento, c.periodo)


def _numeros(c: Contexto, op: Any) -> dict:
    """Vários números num bloco só. O que a conta não pode ver não derruba os outros."""
    saida = []
    for n in op.numeros or []:
        if n.inventario and not pode_inventario(c.user, n.inventario.value):
            saida.append({"sem_acesso": True})
            continue
        saida.append({**montador.montar(c.db, c.user, c.planta_id, n.montagem, "numero", n.inventario.value if n.inventario else None, c.departamento, c.periodo),
                      "aceita": montador.aceita(n.montagem, "numero")})
    return {"numeros": saida}


def _livre(c: Contexto, op: Any) -> dict:
    """O que a pessoa escreveu já está no próprio bloco."""
    return {}


def _todos(u: Usuario) -> bool:
    return True


# ---------------------------------------------------------------------------
# Quem pode ver o quê
# ---------------------------------------------------------------------------
def _ve_equipamentos(u: Usuario) -> bool:
    return pode_modulo(u, "ativos") or pode_modulo(u, "relatorios")


def _ve_linhas(u: Usuario) -> bool:
    return pode_modulo(u, "ativos") and pode_inventario(u, Dominio.SMARTPHONE.value) and not so_dados_basicos(u)


def _ve_impressoras(u: Usuario) -> bool:
    return pode_modulo(u, "monitor") and pode_inventario(u, Dominio.IMPRESSORA.value)


def _modulo(*nomes: str):
    return lambda u: any(pode_modulo(u, n) for n in nomes)


TIPOS: dict[str, tuple] = {
    "inventario": (_ve_equipamentos, _inventario),
    "atencao": (lambda u: True, _atencao),
    "gestao": (_modulo("financeiro", "contratos", "manutencoes"), _gestao),
    "equipamentos": (_ve_equipamentos, _equipamentos),
    "taxa_uso": (_ve_equipamentos, _taxa_uso),
    "garantias": (_ve_equipamentos, _garantias),
    "atividade": (_ve_equipamentos, _atividade),
    "desligamentos": (_modulo("desligamentos"), _desligamentos),
    "manutencoes": (_modulo("manutencoes"), _manutencoes),
    "emprestimos": (_modulo("emprestimos"), _emprestimos),
    "consumiveis": (_modulo("produtos"), _consumiveis),
    "impressoras": (_ve_impressoras, _impressoras),
    "paginas": (_ve_impressoras, _paginas),
    "linhas": (_ve_linhas, _linhas),
    "valor": (_modulo("financeiro"), _valor),
    "contratos": (_modulo("contratos"), _contratos),
    "equipamento": (_modulo("ativos"), _equipamento),
    "software": (lambda u: pode_modulo(u, "software") and pode_inventario(u, Dominio.TI.value), _software),
    "contagens": (_modulo("contagens"), _contagens),
    "transferencias": (_modulo("movimentacoes"), _transferencias),
    "atalhos": (lambda u: True, lambda c, op: {}),
    "montado": (montador.pode_montar, _montado),
    "numeros": (montador.pode_montar, _numeros),
    "recado": (_todos, _livre),
    "minha_lista": (_todos, _livre),
    "botoes": (_todos, _livre),
    "contagem_regressiva": (_todos, _livre),
    "titulo": (_todos, _livre),
}


# Os prontos que obedecem ao filtro de departamento. Os outros avisam na tela que não mudam.
_POR_DEPARTAMENTO = {"equipamentos", "valor", "taxa_uso", "garantias", "atividade", "manutencoes", "emprestimos", "transferencias", "linhas", "impressoras"}


def aceita(b: Any) -> list[str]:
    """Quais filtros gerais mudam este bloco."""
    op = b.opcoes
    if b.tipo == "montado":
        return montador.aceita(op.montagem, op.formato) if op.montagem else []
    if b.tipo == "numeros":
        return sorted({f for n in op.numeros or [] for f in montador.aceita(n.montagem, "numero")})
    # O resumo de manutenções traz números do mês inteiro, que não se separam.
    return ["departamento"] if b.tipo in _POR_DEPARTAMENTO and not (b.tipo == "manutencoes" and op.formato == "resumo") else []


def _departamentos(c: Contexto) -> list[str]:
    q = aplicar_filtro(c.db.query(Departamento.nome).filter(Departamento.deleted_at.is_(None)), Departamento, c.planta_id)
    return [nome for (nome,) in q.distinct().order_by(Departamento.nome)]


def disponiveis(user: Usuario) -> list[str]:
    return [tipo for tipo, (pode, _) in TIPOS.items() if pode(user)]


def montar(db: Session, user: Usuario, planta_id: int | None, blocos: list, departamento: str | None = None, periodo: str | None = None,
           esconder_pessoas: bool = False) -> dict:
    c = Contexto(db, user, planta_id, departamento, periodo)
    saida: dict[str, dict] = {}
    for b in blocos:
        pode, conteudo = TIPOS[b.tipo]
        if not pode(user) or (b.opcoes.inventario and not pode_inventario(user, b.opcoes.inventario.value)):
            saida[b.id] = {"sem_acesso": True}
            continue
        try:
            saida[b.id] = conteudo(c, b.opcoes)
            if esconder_pessoas:
                saida[b.id] = sem_pessoas(b, saida[b.id])
        except Exception:  # noqa: BLE001 — um bloco com defeito não apaga a tela inteira
            log.exception("Bloco %s da tela inicial falhou", b.tipo)
            db.rollback()
            saida[b.id] = {"erro": True}
    planta = db.get(Planta, planta_id) if planta_id else None
    filtros = {b.id: aceita(b) for b in blocos}
    return {"planta": planta.nome if planta else None, "gerado_em": datetime.now(timezone.utc).isoformat(), "blocos": saida, "filtros": filtros,
            "departamentos": _departamentos(c) if any("departamento" in f for f in filtros.values()) else []}
