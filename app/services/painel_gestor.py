"""Indicadores do painel e linhas que explicam cada total."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import case, func, null, or_, select
from sqlalchemy.orm import Session

from app.core.permissoes import eh_admin, pode_inventario, pode_modulo
from app.models.agente import TokenAgente
from app.models.contrato import Contrato
from app.models.core import Ativo, Categoria, Departamento, Movimentacao, Planta, Termo, Usuario
from app.models.enums import Dominio, StatusAtivo, TipoItem, TipoMov
from app.models.impressora import AtivoImpressora, EstadoMonitorImpressora
from app.models.termo_entrega import EntregaTermo
from app.models.ti import AtivoTI
from app.services import monitor_impressoras as monitor

DIAS_COLETA = 7
DIAS_VENCIMENTO = 30
COLETA = {
    "atrasada": "Coleta atrasada",
    "nunca": "Nunca coletou",
    "sem_agente": "Sem agente vinculado",
}


def agora_utc():
    return datetime.now(timezone.utc)


class PainelGestor:
    def __init__(self, db: Session, usuario: Usuario, planta_id: int | None, filtros, agora=None):
        self.db = db
        self.usuario = usuario
        self.planta_id = planta_id
        self.filtros = filtros
        self.agora = agora or agora_utc()
        self.hoje = self.agora.astimezone(ZoneInfo("America/Sao_Paulo")).date()
        self.financeiro = pode_modulo(usuario, "financeiro")
        self.planta_delegada = not eh_admin(usuario) and planta_id != usuario.planta_id
        dominios = [d for d in Dominio if pode_inventario(usuario, d.value)]
        self.ativos = (
            select(Ativo.id.label("ativo_id"), Ativo.planta_id, Ativo.dominio, Ativo.status,
                   Ativo.patrimonio, Ativo.numero_serie, Ativo.modelo, Ativo.categoria_id,
                   Ativo.departamento_id, Ativo.contrato_id, Ativo.data_garantia,
                   (Ativo.valor if self.financeiro else null()).label("valor_compra"),
                   Planta.nome.label("planta"), Categoria.nome.label("categoria"),
                   Departamento.nome.label("departamento"))
            .outerjoin(Planta, Planta.id == Ativo.planta_id)
            .outerjoin(Categoria, Categoria.id == Ativo.categoria_id)
            .outerjoin(Departamento, Departamento.id == Ativo.departamento_id)
            .where(Ativo.deleted_at.is_(None), Ativo.tipo_item == TipoItem.ATIVO,
                   Ativo.status != StatusAtivo.DESCARTADO, Ativo.dominio.in_(dominios))
        )
        if planta_id is not None:
            self.ativos = self.ativos.where(Ativo.planta_id == planta_id)
        for campo in ("departamento_id", "categoria_id"):
            id_ = getattr(filtros, campo)
            if id_ is not None:
                self.ativos = self.ativos.where(getattr(Ativo, campo) == id_)
        if filtros.dominio is not None:
            self.ativos = self.ativos.where(Ativo.dominio == filtros.dominio)

    def secoes(self):
        secoes = []
        if pode_modulo(self.usuario, "ativos"):
            if pode_inventario(self.usuario, "ti") and self.filtros.dominio != Dominio.IMPRESSORA:
                secoes.append("coleta")
            secoes.extend(("responsavel", "termos", "garantias"))
        if pode_modulo(self.usuario, "monitor") and pode_inventario(self.usuario, "impressora") and self.filtros.dominio != Dominio.TI:
            secoes.append("alertas")
        if pode_modulo(self.usuario, "contratos"):
            secoes.append("contratos")
        return secoes

    def opcoes(self):
        # As opções derivam do universo acessível, antes dos filtros de detalhe.
        base = self.ativos.selected_columns
        return {
            rotulo: [{"id": chave, "nome": nome} for chave, nome in self.db.execute(
                self.ativos.with_only_columns(id_, nome, maintain_column_froms=True)
                .where(id_.is_not(None), nome.is_not(None)).distinct().order_by(nome)
            )]
            for rotulo, id_, nome in (
                ("departamentos", base.departamento_id, base.departamento),
                ("categorias", base.categoria_id, base.categoria),
            )
        }

    def _linhas_ativos(self, secao):
        base = self.ativos.subquery()
        colunas = (base.c.ativo_id, base.c.dominio, base.c.planta, base.c.departamento,
                   base.c.patrimonio, base.c.numero_serie, base.c.modelo)
        consulta = select(*colunas).select_from(base).order_by(base.c.patrimonio, base.c.ativo_id)
        if secao == "coleta":
            vinculado = select(TokenAgente.id).where(
                TokenAgente.ativo_id == base.c.ativo_id, TokenAgente.revogado_em.is_(None),
            ).exists()
            categoria = func.lower(func.coalesce(base.c.categoria, ""))
            hostname = func.upper(func.coalesce(AtivoTI.hostname, ""))
            so = func.lower(func.trim(func.coalesce(AtivoTI.so, "")))
            consulta = consulta.outerjoin(AtivoTI, AtivoTI.ativo_id == base.c.ativo_id).where(
                base.c.dominio == Dominio.TI,
                or_(vinculado, AtivoTI.inventario_em.is_not(None),
                    categoria.contains("computador"), categoria.contains("notebook"), categoria.contains("desktop"),
                    categoria.contains("laptop"), categoria.contains("raspberry"), categoria.in_(("pc", "pcs")),
                    hostname.regexp_match(r"^[DNR][A-Z]{3}[0-9]{4}([.]|$)"),
                    so.startswith("windows"), so.startswith("linux"), so.startswith("ubuntu"),
                    so.startswith("macos"), so.startswith("debian"), so.startswith("raspbian")),
            ).add_columns(
                AtivoTI.hostname, AtivoTI.inventario_em.label("ultima_coleta"),
                case((~vinculado, "sem_agente"), (AtivoTI.inventario_em.is_(None), "nunca"),
                     (AtivoTI.inventario_em < self.agora - timedelta(days=DIAS_COLETA), "atrasada"),
                     else_="recente").label("codigo"),
            )
        elif secao == "responsavel":
            custodia = (select(Movimentacao.destino_usuario_id)
                        .where(Movimentacao.ativo_id == base.c.ativo_id, Movimentacao.deleted_at.is_(None),
                               Movimentacao.tipo.in_((TipoMov.ATRIBUICAO, TipoMov.DEVOLUCAO)))
                        .order_by(Movimentacao.data_mov.desc(), Movimentacao.id.desc())
                        .correlate(base).limit(1).scalar_subquery())
            existe = select(Usuario.id).where(Usuario.id == custodia, Usuario.deleted_at.is_(None)).exists()
            consulta = consulta.where(base.c.status == StatusAtivo.EM_USO, ~existe)
        elif secao == "termos":
            # O termo e o convite mais recentes representam a entrega atual.
            termo_id = (select(func.max(Termo.id)).where(Termo.ativo_id == base.c.ativo_id,
                       Termo.deleted_at.is_(None)).correlate(base).scalar_subquery())
            entrega_id = (select(func.max(EntregaTermo.id)).where(EntregaTermo.termo_id == Termo.id)
                          .correlate(Termo).scalar_subquery())
            consulta = (consulta.join(Termo, Termo.id == termo_id)
                        .join(EntregaTermo, EntregaTermo.id == entrega_id)
                        .where(EntregaTermo.estado.in_(("enviado", "aguardando_agente")))
                        .add_columns((null() if self.planta_delegada else EntregaTermo.colaborador).label("colaborador"),
                                     EntregaTermo.created_at.label("enviado_em"),
                                     EntregaTermo.expira_em.label("vencimento"), EntregaTermo.estado))
        elif secao == "garantias":
            consulta = consulta.where(
                base.c.data_garantia.between(self.hoje, self.hoje + timedelta(days=DIAS_VENCIMENTO)),
            ).order_by(None).order_by(base.c.data_garantia, base.c.ativo_id).add_columns(
                base.c.data_garantia.label("vencimento"), base.c.valor_compra,
            )
        elif secao == "alertas":
            consulta = (consulta.join(EstadoMonitorImpressora, EstadoMonitorImpressora.ativo_id == base.c.ativo_id)
                        .join(AtivoImpressora, AtivoImpressora.ativo_id == base.c.ativo_id)
                        .where(base.c.dominio == Dominio.IMPRESSORA)
                        .add_columns(base.c.planta_id, EstadoMonitorImpressora, AtivoImpressora))
        return consulta

    def consulta(self, secao, estado=None):
        if secao == "contratos":
            return self._contratos()
        consulta = self._linhas_ativos(secao)
        if secao == "coleta":
            codigo = consulta.selected_columns.codigo
            return consulta.where(codigo == estado if estado else codigo != "recente")
        return consulta

    def resumo(self, secao):
        if secao == "alertas":
            return {"total": len(self.linhas(secao))}
        if secao == "coleta":
            base = self._linhas_ativos(secao).subquery()
            situacoes = {
                codigo: total for codigo, total in
                self.db.execute(select(base.c.codigo, func.count()).group_by(base.c.codigo))
            }
            total = sum(situacoes.values())
            recentes = situacoes.get("recente", 0)
            return {"total": total, "recentes": recentes, "pendentes": total - recentes, "situacoes": situacoes}
        consulta = self.consulta(secao)
        if self.financeiro and secao == "garantias":
            base = consulta.order_by(None).subquery()
            total, conhecidos, valor = self.db.execute(
                select(func.count(), func.count(base.c.valor_compra), func.sum(base.c.valor_compra)).select_from(base)
            ).one()
            return {"total": total, "valor_compra_conhecido": str(valor or 0), "sem_valor": total - conhecidos}
        return {"total": self.contar(consulta)}

    def contar(self, consulta):
        return self.db.scalar(select(func.count()).select_from(consulta.order_by(None).subquery()))

    def linhas(self, secao, consulta=None):
        if consulta is None:
            consulta = self.consulta(secao)
        if secao == "contratos":
            return [dict(linha) for linha in self.db.execute(consulta).mappings()]
        linhas = []
        geral, plantas = monitor.politicas(self.db) if secao == "alertas" else (None, {})
        for registro in self.db.execute(consulta).mappings():
            item = dict(registro)
            if secao == "coleta":
                if item["ultima_coleta"]:
                    item["ultima_coleta"] = monitor.utc(item["ultima_coleta"])
                item["situacao"] = COLETA.get(item["codigo"], "Em dia")
            elif secao == "responsavel":
                item["situacao"] = "Sem responsável"
            elif secao == "termos":
                item["vencimento"] = monitor.utc(item["vencimento"])
                item["enviado_em"] = monitor.utc(item["enviado_em"])
                estado = item.pop("estado")
                item["situacao"] = ("Link vencido" if item["vencimento"] <= self.agora else
                                    "Aguardando confirmação no PC" if estado == "aguardando_agente" else
                                    "Aguardando assinatura")
            elif secao == "alertas":
                estado = item.pop("EstadoMonitorImpressora")
                ficha = item.pop("AtivoImpressora")
                leitura = monitor.leitura(estado, monitor.endereco(ficha), plantas.get(item.pop("planta_id"), geral))
                if not leitura["alertas"]:
                    continue
                tipos = {a["categoria"] == "peca" for a in leitura["alertas"]}
                item["situacao"] = ("Suprimentos e peças" if len(tipos) == 2 else
                                    "Peças" if True in tipos else "Suprimentos")
                item["motivo"] = " · ".join(a["descricao"] for a in leitura["alertas"])
                item["ultima_coleta"] = leitura["ultimo_sucesso_em"]
            if not self.financeiro:
                item.pop("valor_compra", None)
            linhas.append(item)
        return linhas

    def _contratos(self):
        consulta = (select(Contrato.id.label("contrato_id"), Contrato.numero, Contrato.fim.label("vencimento"),
                           Planta.nome.label("planta"))
                    .outerjoin(Planta, Planta.id == Contrato.planta_id)
                    .where(Contrato.deleted_at.is_(None),
                           Contrato.fim.between(self.hoje, self.hoje + timedelta(days=DIAS_VENCIMENTO)))
                    .order_by(Contrato.fim, Contrato.id))
        if self.financeiro:
            consulta = consulta.add_columns(Contrato.valor_mensal, Contrato.valor_total)
        if self.planta_id is not None:
            consulta = consulta.where(Contrato.planta_id == self.planta_id)
        if self.filtros.departamento_id or self.filtros.categoria_id or self.filtros.dominio:
            consulta = consulta.where(Contrato.id.in_(self.ativos.with_only_columns(
                Ativo.contrato_id, maintain_column_froms=True,
            )))
        return consulta
