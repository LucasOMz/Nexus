"""Painel do gestor: os números da semana e o que pede uma decisão.

Monta, sobre o mesmo recorte do painel (planta, departamento, categoria e
inventário), quatro blocos:

* **indicadores** — valor do parque, cobertura da coleta, custo de
  manutenção no período (contra o período anterior) e termos pendentes;
* **decisões** — o que só anda com um "sim" de alguém: transferências,
  conferências finalizadas, orçamentos de manutenção, compra de consumíveis e
  ativos que já podem ir para descarte;
* **riscos** — o que vira custo se ninguém olhar: garantia vencida em uso,
  software acima do contratado, ativo em uso sem responsável e contratos
  vencendo;
* **cobertura** — a coleta do agente no total e por departamento.

Cada item só aparece para quem tem o módulo correspondente, e valores em
dinheiro só para quem tem o Financeiro.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.permissoes import eh_admin, pode_modulo
from app.models.contagem import Contagem, ResultadoItem, StatusContagem
from app.models.contrato import Contrato
from app.models.core import Ativo, Manutencao, Transferencia
from app.models.enums import StatusAtivo
from app.services import financeiro
from app.services.painel_gestor import DIAS_COLETA, DIAS_VENCIMENTO, PainelGestor

DIAS_TERMO_PARADO = 15
PERIODOS = (7, 30, 90)


def _plural(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def _reais(valor: float | Decimal | None) -> str:
    v = float(valor or 0)
    if abs(v) >= 1_000_000:
        return f"R$ {v / 1_000_000:.2f} mi".replace(".", ",")
    if abs(v) >= 10_000:
        return f"R$ {v / 1000:.1f} mil".replace(".", ",").replace(",0 mil", " mil")
    return "R$ " + f"{v:,.0f}".replace(",", ".")


class VisaoGestor:
    def __init__(self, painel: PainelGestor, dias: int):
        self.p = painel
        self.db: Session = painel.db
        self.user = painel.usuario
        self.dias = dias
        self.ids_ativos = painel.ativos.with_only_columns(Ativo.id, maintain_column_froms=True)

    def _pode(self, modulo: str) -> bool:
        return pode_modulo(self.user, modulo)

    # ------------------------------------------------------------------ KPIs
    def _valor_parque(self) -> dict | None:
        if not self.p.financeiro:
            return None
        from app.routers.financeiro import CAMPOS_DO_PARQUE, _montar

        ativos = self.db.execute(select(*CAMPOS_DO_PARQUE).where(Ativo.id.in_(self.ids_ativos))).all()
        r = financeiro.resumo_do_parque(_montar(self.db, ativos))
        comprado, locado = r["comprado"], r["locado"]
        return {"valor_aquisicao": comprado["valor_aquisicao"], "valor_atual": comprado["valor_atual"],
                "locado_mensal": locado["custo_mensal"], "locados": locado["ativos"], "comprados": comprado["ativos"]}

    def _custo_manutencao(self) -> dict | None:
        if not (self.p.financeiro and self._pode("manutencoes")):
            return None
        fim = self.p.agora
        inicio = fim - timedelta(days=self.dias)
        anterior = inicio - timedelta(days=self.dias)

        def soma(de, ate):
            # Custo de manutenção é o que foi concluído no período: a data da
            # conclusão é quando a despesa existe.
            return float(self.db.scalar(
                select(func.coalesce(func.sum(Manutencao.custo), 0))
                .where(Manutencao.deleted_at.is_(None), Manutencao.ativo_id.in_(self.ids_ativos),
                       Manutencao.data_conclusao >= de, Manutencao.data_conclusao < ate)) or 0)

        atual, antes = soma(inicio, fim), soma(anterior, inicio)
        delta = round((atual - antes) / antes * 100) if antes else None
        return {"valor": round(atual, 2), "anterior": round(antes, 2), "delta_pct": delta}

    def _termos(self) -> dict | None:
        if "termos" not in self.p.secoes():
            return None
        base = self.p.consulta("termos").subquery()
        limite = self.p.agora - timedelta(days=DIAS_TERMO_PARADO)
        total, parados = self.db.execute(select(
            func.count(), func.count().filter(base.c.enviado_em < limite)).select_from(base)).one()
        return {"total": total, "parados": parados, "dias": DIAS_TERMO_PARADO}

    def _coleta(self) -> dict | None:
        if "coleta" not in self.p.secoes():
            return None
        resumo = self.p.resumo("coleta")
        total = resumo["total"]
        base = self.p._linhas_ativos("coleta").subquery()
        por_dep = defaultdict(lambda: [0, 0])
        for departamento, codigo, n in self.db.execute(
                select(base.c.departamento, base.c.codigo, func.count()).group_by(base.c.departamento, base.c.codigo)):
            chave = departamento or "Sem departamento"
            por_dep[chave][1] += n
            if codigo == "recente":
                por_dep[chave][0] += n
        departamentos = sorted(
            ({"nome": nome, "recentes": r, "total": t, "pct": round(r * 100 / t)} for nome, (r, t) in por_dep.items() if t),
            key=lambda d: (-d["total"], d["nome"]))[:6]
        departamentos.sort(key=lambda d: (-d["pct"], d["nome"]))
        s = resumo["situacoes"]
        return {"total": total, "recentes": resumo["recentes"], "pct": round(resumo["recentes"] * 100 / total) if total else None,
                "atrasada": s.get("atrasada", 0), "nunca": s.get("nunca", 0), "sem_agente": s.get("sem_agente", 0),
                "dias": DIAS_COLETA, "departamentos": departamentos}

    # -------------------------------------------------------------- Decisões
    def _decisoes(self) -> list[dict]:
        itens: list[dict] = []
        db, user = self.db, self.user

        if self._pode("movimentacoes"):
            # As mesmas regras da tela de transferências: quem recebe aprova
            # primeiro, o administrador depois. O ativo pode já ter mudado de
            # planta, então o recorte é pela rota, não pela planta do ativo.
            q = (select(Transferencia).options(selectinload(Transferencia.planta_origem), selectinload(Transferencia.planta_destino))
                 .join(Ativo, Ativo.id == Transferencia.ativo_id).where(Ativo.deleted_at.is_(None)))
            if self.p.filtros.dominio is not None:
                q = q.where(Ativo.dominio == self.p.filtros.dominio)
            if eh_admin(user):
                q = q.where(Transferencia.status.in_(("aguardando_destino", "aguardando_admin")))
                if self.p.planta_id is not None:
                    q = q.where((Transferencia.planta_destino_id == self.p.planta_id)
                                | (Transferencia.planta_origem_id == self.p.planta_id))
            else:
                q = q.where(Transferencia.status == "aguardando_destino")
                if self.p.planta_id is not None:
                    q = q.where(Transferencia.planta_destino_id == self.p.planta_id)
            pendentes = db.scalars(q.order_by(Transferencia.created_at)).all()
            if pendentes:
                rotas = Counter(" → ".join(p.nome if p else "?" for p in (t.planta_origem, t.planta_destino)) for t in pendentes)
                rota, n = rotas.most_common(1)[0]
                detalhe = f"{rota} · {_plural(n, 'item', 'itens')}" if len(rotas) == 1 else f"{rota} e mais {len(rotas) - 1} rota(s)"
                itens.append({"tipo": "transferencia", "icone": "transferir", "tom": "info", "primaria": True,
                              "titulo": _plural(len(pendentes), "transferência para aprovar", "transferências para aprovar"),
                              "detalhe": detalhe, "acao": "Revisar", "destino": "movimentacoes"})

        if self._pode("contagens"):
            from app.services import conferencias

            q = select(Contagem).where(Contagem.deleted_at.is_(None), Contagem.status == StatusContagem.FINALIZADA)
            if self.p.planta_id is not None:
                q = q.where(Contagem.planta_id == self.p.planta_id)
            for contagem in db.scalars(q.order_by(Contagem.finalizada_em)).all()[:2]:
                esperados = conferencias.esperados(db, contagem, self.p.planta_id)
                lidos = {i.ativo_id for i in contagem.itens if i.ativo_id is not None}
                faltando = [a for a in esperados if a.id not in lidos]
                ids_esperados = {a.id for a in esperados}
                fora = sum(1 for i in contagem.itens if i.resultado == ResultadoItem.NAO_CADASTRADO
                           or (i.ativo_id is not None and i.ativo_id not in ids_esperados))
                n = len(faltando) + fora
                partes = [_plural(n, "divergência", "divergências") if n else "sem divergências"]
                valor = sum(float(a.valor or 0) for a in faltando)
                if self.p.financeiro and valor:
                    partes.append(_reais(valor))
                itens.append({"tipo": "conferencia", "icone": "contagens", "tom": "aviso",
                              "titulo": contagem.nome if contagem.nome.lower().startswith(("conferência", "contagem")) else f"Contagem {contagem.nome}", "detalhe": " · ".join(partes),
                              "acao": "Aprovar" if eh_admin(user) else "Abrir", "destino": "contagens"})

        if self._pode("manutencoes"):
            orcamentos = db.scalars(select(Manutencao).where(
                Manutencao.deleted_at.is_(None), Manutencao.orcamento_status == "pendente",
                Manutencao.ativo_id.in_(self.ids_ativos))).all()
            if orcamentos:
                partes = [_plural(len(orcamentos), "ativo", "ativos")]
                if self.p.financeiro:
                    partes.insert(0, _reais(sum(float(m.orcamento or 0) for m in orcamentos)))
                itens.append({"tipo": "orcamento", "icone": "manutencoes", "tom": "aviso",
                              "titulo": _plural(len(orcamentos), "orçamento de manutenção", "orçamentos de manutenção"),
                              "detalhe": " · ".join(partes), "acao": "Aprovar", "destino": "manutencoes"})

        if self._pode("produtos"):
            from app.routers.produtos import painel_produtos

            try:
                consumo = painel_produtos(dominio=self.p.filtros.dominio, db=db, user=user)
            except HTTPException:
                consumo = None
            if consumo and consumo["compra"]:
                abaixo = consumo["resumo"]["abaixo_minimo"]
                nomes = ", ".join(i["nome"] for i in consumo["compra"][:1])
                partes = []
                if self.p.financeiro and consumo["resumo"]["compra_total"]:
                    partes.append(_reais(consumo["resumo"]["compra_total"]))
                partes.append(_plural(abaixo, "item abaixo do mínimo", "itens abaixo do mínimo") if abaixo
                              else _plural(len(consumo["compra"]), "item acabando", "itens acabando"))
                itens.append({"tipo": "compra", "icone": "produtos", "tom": "aviso",
                              "titulo": f"Compra de {nomes}" if len(consumo["compra"]) == 1
                              else f"Compra de consumíveis ({len(consumo['compra'])})",
                              "detalhe": " · ".join(partes), "acao": "Ver", "destino": "produtos"})

        if self._pode("descarte") and self._pode("ativos"):
            parados = db.execute(select(Ativo.valor, Ativo.data_aquisicao, Ativo.dominio, Ativo.status).where(
                Ativo.id.in_(self.ids_ativos), Ativo.status.in_((StatusAtivo.ESTOQUE, StatusAtivo.MANUTENCAO)),
                Ativo.forma_aquisicao.is_distinct_from("locado"))).all()
            candidatos = [a for a in parados if financeiro.depreciacao(
                float(a.valor or 0), a.data_aquisicao, dominio=a.dominio.value).get("totalmente_depreciado")]
            if candidatos:
                em_manut = sum(1 for a in candidatos if a.status == StatusAtivo.MANUTENCAO)
                itens.append({"tipo": "descarte", "icone": "trash", "tom": "info",
                              "titulo": _plural(len(candidatos), "ativo para descarte", "ativos para descarte"),
                              "detalhe": "totalmente depreciados" + (f" · {em_manut} em manutenção" if em_manut else " · parados no estoque"),
                              "acao": "Ver", "destino": "descarte"})
        return itens

    # ---------------------------------------------------------------- Riscos
    def _riscos(self) -> list[dict]:
        itens: list[dict] = []
        db = self.db

        if self._pode("ativos"):
            vencidas = db.scalar(select(func.count()).select_from(Ativo).where(
                Ativo.id.in_(self.ids_ativos), Ativo.status == StatusAtivo.EM_USO,
                Ativo.data_garantia.is_not(None), Ativo.data_garantia < self.p.hoje))
            if vencidas:
                itens.append({"tipo": "garantia", "icone": "shield", "tom": "erro",
                              "titulo": f"{vencidas} em uso com garantia vencida",
                              "detalhe": "um defeito vira custo de manutenção", "destino": "ativos",
                              "filtro": {"garantia": "vencida_em_uso"}})

        if self._pode("software"):
            from app.routers.software import _linhas_conformidade
            from app.services import painel_software

            try:
                sw = painel_software.montar(db, self.p.planta_id, _linhas_conformidade(db, self.p.planta_id))
            except Exception:  # noqa: BLE001 — o painel não cai por causa da conformidade
                sw = None
            if sw:
                acima = [r for r in sw["riscos"] if r.get("acao") == "resolver" and "acima do contratado" in r["titulo"]]
                if acima:
                    r = acima[0]
                    nome = r["titulo"].split(" · ")[0]
                    detalhe = r["detalhe"] if self.p.financeiro else " · ".join(r["detalhe"].split(" · ")[:2])
                    itens.append({"tipo": "software", "icone": "software", "tom": "erro",
                                  "titulo": f"{nome} acima do contratado" + (f" (+{len(acima) - 1})" if len(acima) > 1 else ""),
                                  "detalhe": detalhe, "destino": "software"})

        if "responsavel" in self.p.secoes():
            base = self.p.consulta("responsavel").subquery()
            total = self.db.scalar(select(func.count()).select_from(base)) or 0
            if total:
                # UMA subquery só: chamar `.subquery()` duas vezes cria dois
                # aliases, e o SELECT de um com o WHERE do outro vira produto
                # cartesiano (20 mil ativos → 480 s neste painel).
                parque = self.p.ativos.subquery()
                categorias = Counter(self.db.scalars(
                    select(parque.c.categoria).where(
                        parque.c.ativo_id.in_(select(base.c.ativo_id)))).all())
                principal = next(((c, n) for c, n in categorias.most_common() if c), None)
                if principal:
                    from app.routers.inicio import plural_categoria

                    nome = plural_categoria(principal[0], principal[1])
                    detalhe = f"{principal[1]} deles {nome}" if principal[1] < total else f"todos {nome}"
                else:
                    detalhe = "em uso, sem ninguém registrado"
                itens.append({"tipo": "responsavel", "icone": "user", "tom": "aviso",
                              "titulo": _plural(total, "ativo sem responsável", "ativos sem responsável"),
                              "detalhe": detalhe, "secao": "responsavel"})

        if "contratos" in self.p.secoes():
            contratos = [dict(x) for x in db.execute(self.p.consulta("contratos")).mappings()]
            if contratos:
                tipos = Counter()
                mensal = 0.0
                tipo_de = dict(db.execute(select(Contrato.id, Contrato.tipo).where(
                    Contrato.id.in_([c["contrato_id"] for c in contratos]))).all())
                for c in contratos:
                    tipo = tipo_de.get(c["contrato_id"])
                    tipos[{"locacao": "locação", "comodato": "comodato", "compra": "compra"}.get(
                        getattr(tipo, "value", tipo), "contrato")] += 1
                    mensal += float(c.get("valor_mensal") or 0)
                partes = [tipos.most_common(1)[0][0]]
                if self.p.financeiro and mensal:
                    partes.append(f"{_reais(mensal)}/mês")
                itens.append({"tipo": "contratos", "icone": "contract", "tom": "aviso",
                              "titulo": f"{_plural(len(contratos), 'contrato vence', 'contratos vencem')} em {DIAS_VENCIMENTO} dias",
                              "detalhe": " · ".join(partes), "secao": "contratos"})
        return itens

    def montar(self) -> dict:
        return {
            "periodo": self.dias,
            "indicadores": {
                "valor": self._valor_parque(),
                "coleta": self._coleta(),
                "manutencao": self._custo_manutencao(),
                "termos": self._termos(),
            },
            "decisoes": self._decisoes(),
            "riscos": self._riscos(),
            "atualizado_em": self.p.agora,
        }


def texto_do_resumo(dados: dict, planta: str) -> tuple[str, str]:
    """Assunto e corpo (texto simples) do resumo enviado por e-mail."""
    k = dados["indicadores"]
    linhas = [f"Painel do gestor · {planta} · últimos {dados['periodo']} dias", ""]
    if k["valor"]:
        linhas.append(f"Valor do parque: {_reais(k['valor']['valor_aquisicao'])} (locado {_reais(k['valor']['locado_mensal'])}/mês)")
    if k["coleta"] and k["coleta"]["pct"] is not None:
        c = k["coleta"]
        linhas.append(f"Cobertura da coleta: {c['pct']}% ({c['recentes']} de {c['total']})")
    if k["manutencao"]:
        m = k["manutencao"]
        variacao = f" ({m['delta_pct']:+d}% vs. período anterior)" if m["delta_pct"] is not None else ""
        linhas.append(f"Custo de manutenção: {_reais(m['valor'])}{variacao}")
    if k["termos"]:
        linhas.append(f"Termos pendentes: {k['termos']['total']} ({k['termos']['parados']} há mais de {k['termos']['dias']} dias)")
    for titulo, itens in (("Decisões pendentes", dados["decisoes"]), ("Riscos", dados["riscos"])):
        linhas += ["", titulo + ":"]
        linhas += [f"- {i['titulo']} — {i['detalhe']}" for i in itens] or ["- nada no momento"]
    n = len(dados["decisoes"])
    assunto = f"Resumo do inventário · {n} decis{'ão' if n == 1 else 'ões'} pendente{'' if n == 1 else 's'}"
    return assunto, "\n".join(linhas)
