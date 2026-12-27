"""Assuntos do montador de relatórios: de onde vêm as linhas e quais campos existem.

Só o que está declarado aqui pode sair num relatório. Senhas, códigos de acesso
e chaves de licença não entram. Contas por linha usam tabelas já agrupadas: uma
busca por linha ficaria lenta em plantas com muitos equipamentos.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import Float, String, and_, case, cast, func, literal, or_, select, union_all
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import aliased
from sqlalchemy.sql.functions import FunctionElement

from app.core.permissoes import INVENTARIOS
from app.models import DispositivoAgente, LogAuditoria, Movimentacao, Produto
from app.models.contagem import Contagem, ContagemItem
from app.models.contrato import Contrato
from app.models.core import (
    Ativo,
    Categoria,
    Departamento,
    Fornecedor,
    Localizacao,
    Manutencao,
    Planta,
    Termo,
    Transferencia,
    Usuario,
)
from app.models.descarte import ItemDescarte, LoteDescarte
from app.models.emprestimo import Emprestimo, SituacaoEmprestimo
from app.models.enums import (
    Conectividade,
    FormaAquisicao,
    PapelUsuario,
    StatusAtivo,
    TipoImpressao,
    TipoMov,
)
from app.models.impressora import AtivoImpressora, EstadoMonitorImpressora
from app.models.infraestrutura import AtivoInfra
from app.models.integracao import ChamadoIntegracao
from app.models.kanban import Atividade, AtividadeItem
from app.models.smartphone import AtivoSmartphone, LinhaMovel
from app.models.software import AtribuicaoLicenca, Licenca, Software
from app.models.termo_entrega import EntregaTermo, ModeloTermoEntrega
from app.models.ti import AtivoTI
from app.models.usuario_ativo import UsuarioDoAtivo
from app.services import donos
from app.services.filtros_ia import dias_entre
from app.services.infraestrutura import ROTULO_TIPO
from app.services.inventario_ia import HOSTNAME, tipo_do_equipamento, vinculo_no_escopo
from app.services.niveis_ia import ler_niveis
from app.services.pdf_relatorio import ROTULOS as ROTULOS_OPCAO
from app.services.registros_ia import (
    _NUMERO_DA_LINHA,
    Contexto,
    _com_ativo,
    _montar_contagens,
    _nome_vinculado,
    _por_planta,
    _tabela_json,
)
from app.services.registros_ia import ASSUNTOS as CATALOGO_IA

_ROTULO_PROPRIO = {
    "sem_resposta": "Sem resposta", "sem_endereco": "Sem endereço", "indisponivel": "Indisponível", "falha_na_consulta": "Falha na consulta",
    "perpetua": "Perpétua", "oem": "OEM", "open_source": "Código aberto", "trial": "Teste", "dispositivo": "Computador", "usuario": "Pessoa",
    "admin": "Administrador", "ti": "TI", "usb": "USB", "wifi": "Wi-Fi", "termica": "Térmica", "jato": "Jato de tinta", "locacao": "Locação",
    "emprestimo": "Empréstimo entre plantas", "instalacao": "Instalação", "transferida_direta": "Transferida sem aprovação", "em_transito": "Em trânsito",
    "aguardando_admin": "Aguardando administrador", "abaixo": "Abaixo do mínimo", "atencao": "Atenção", "ok": "Em dia", "em_contagem": "Em contagem",
    "sucata": "Sucata ou reciclagem", "doacao": "Doação", "venda": "Venda ou leilão", "perda": "Perda, roubo ou furto", "destruicao": "Disco destruído",
    "apagamento": "Dados apagados", "nao_aplica": "Não se aplica", "nao_iniciada": "Não iniciada", "nao_enviado": "Não enviado",
    "aguardando_agente": "Aguardando o computador", "codigo_expirado": "Código vencido", "expirado": "Link vencido", "falha_envio": "Falha no envio",
    "substituido": "Substituído",
}


class conta_de(FunctionElement):
    """A conta em minúsculas: o agente informa "DOMINIO\\usuario" ou só "usuario"."""

    type = String()
    inherit_cache = True


@compiles(conta_de)
def _conta_padrao(elemento, compilador, **kw):
    nome = compilador.process(elemento.clauses, **kw)
    return f"lower(substr({nome}, instr({nome}, '\\') + 1))"


@compiles(conta_de, "postgresql")
def _conta_postgres(elemento, compilador, **kw):
    nome = compilador.process(elemento.clauses, **kw)
    return f"lower(substr({nome}, strpos({nome}, '\\') + 1))"


@dataclass(frozen=True)
class Campo:
    rotulo: str
    grupo: str
    expressao: Callable[[Contexto], Any]
    tipo: str = "texto"
    opcoes: tuple[str, ...] = ()
    # R$, GB, %, dias, meses, anos
    unidade: str = ""
    somar: bool = False
    # Módulo exigido além do módulo do assunto.
    modulo: str | None = None
    # Oculto para quem consulta uma planta que não é a sua, como na tela de Ativos.
    reservado: bool = False
    # Data que fica vermelha depois de passar.
    prazo: bool = False
    # Muitos valores diferentes: agrupar daria uma linha por grupo.
    agrupavel: bool = True
    # Só serve para filtrar, não vira coluna.
    so_filtro: bool = False
    data_em_texto: bool = False
    # Só vira coluna, não serve para filtrar.
    so_coluna: bool = False
    # Telefone: a coluna só com dígitos, para achar o número escrito de qualquer jeito.
    digitos: Any = None
    # Campos de onde sai um campo calculado: (nome, campo).
    origem: tuple[tuple[str, Campo], ...] = ()


@dataclass(frozen=True)
class Assunto:
    rotulo: str
    icone: str
    exemplo: str
    modulo: str
    singular: str
    plural: str
    montar: Callable[[Contexto, set[str]], Any]
    campos: dict[str, Campo]
    padrao: tuple[str, ...]
    ordem: str
    dominio: str | None = None
    reservado: bool = False
    extras: bool = False
    # Registros que não pertencem a uma planta: o relatório é sempre o da empresa toda.
    geral: bool = False
    # Datas começam pela mais nova, menos quando o que interessa é o próximo prazo.
    crescente: bool = False

    @property
    def ordem_desc(self) -> bool:
        campo = self.campos[self.ordem]
        return campo.tipo == "data" and not campo.prazo and not self.crescente


# --- Declaração dos campos ----------------------------------------------------

def _c(rotulo, grupo, expressao, tipo="texto", **k) -> Campo:
    if callable(expressao) and not hasattr(expressao, "type"):
        return Campo(rotulo, grupo, expressao, tipo, **k)
    return Campo(rotulo, grupo, lambda c: expressao, tipo, **k)


def _op(rotulo, grupo, expressao, valores, **k) -> Campo:
    return _c(rotulo, grupo, expressao, "opcao", opcoes=tuple(str(getattr(v, "value", v)) for v in valores), **k)


def rotulo_opcao(valor: Any, campo: Campo) -> str:
    texto = str(valor)
    # "ti" também é um perfil de acesso; só no inventário ele é Computadores.
    if campo.rotulo == "Inventário" and texto in INVENTARIOS:
        return INVENTARIOS[texto]
    return _ROTULO_PROPRIO.get(texto) or ROTULOS_OPCAO.get(texto) or texto[:1].upper() + texto[1:].replace("_", " ")


def _da_ia(assunto: str, campo: str, grupo: str, rotulo: str | None = None, **k) -> Campo:
    """Reaproveita a expressão que o assistente já usa para o mesmo dado."""
    origem = CATALOGO_IA[assunto].campos[campo]
    return Campo(rotulo or origem.rotulo.replace(" (R$)", "").replace(" (%)", ""), grupo, origem.expressao,
                 k.pop("tipo", origem.tipo), origem.opcoes, digitos=origem.digitos, **k)


_IDENT, _LOCAL, _HARD, _COMPRA, _OUTROS = "Identificação", "Uso e local", "Hardware", "Compra e garantia", "Outros"
_EQUIP = "Equipamento"
_TIPOS_EQUIPAMENTO = ("notebook", "desktop", "raspberry", "computador", "outro")
_COMUNICACAO = ("online", "sem_resposta", "sem_endereco", "indisponivel", "falha_na_consulta", "aguardando")
_LINHA = "Linha de celular"
_REDE, _SUPORTE = "Rede e rack", "Suporte"
_COM_QUEM = func.coalesce(Usuario.nome, donos.RESPONSAVEL, Ativo.ultimo_usuario)

_IDENTIFICACAO = {
    "patrimonio": _c("Patrimônio", _IDENT, Ativo.patrimonio, agrupavel=False),
    "hostname": _c("Nome na rede", _IDENT, HOSTNAME, agrupavel=False),
    "modelo": _c("Modelo", _IDENT, Ativo.modelo), "marca": _c("Marca", _IDENT, Ativo.marca),
    "numero_serie": _c("Nº de série", _IDENT, Ativo.numero_serie, agrupavel=False),
    "categoria": _c("Categoria", _IDENT, Categoria.nome),
}
_USO = {
    "status": _op("Status", _LOCAL, cast(Ativo.status, String), StatusAtivo),
    "departamento": _c("Departamento", _LOCAL, Departamento.nome),
    "com_quem": _c("Com quem está", _LOCAL, _COM_QUEM, reservado=True),
    "sala": _c("Sala", _LOCAL, Localizacao.nome), "andar": _c("Andar", _LOCAL, Localizacao.andar),
    "planta": _c("Planta", _LOCAL, Planta.nome),
    "emprestado_para": _c("Emprestado para", _LOCAL, Usuario.nome, reservado=True),
    "devolucao_prevista": _c("Devolução prevista", _LOCAL, Ativo.devolucao_prevista, "data", reservado=True, prazo=True),
}
_AQUISICAO = {
    "data_garantia": _c("Garantia", _COMPRA, Ativo.data_garantia, "data", prazo=True),
    "data_aquisicao": _c("Data da compra", _COMPRA, Ativo.data_aquisicao, "data"),
    "valor": _c("Valor", _COMPRA, Ativo.valor, "numero", unidade="R$", somar=True, modulo="financeiro", reservado=True, agrupavel=False),
    "forma_aquisicao": _op("Forma de aquisição", _COMPRA, cast(Ativo.forma_aquisicao, String), FormaAquisicao),
    "fornecedor": _c("Fornecedor", _COMPRA, Fornecedor.nome),
    "nota_fiscal": _c("Nota fiscal", _COMPRA, Ativo.nota_fiscal, reservado=True),
    "contrato": _c("Contrato", _COMPRA, Contrato.numero, modulo="contratos", reservado=True),
}
_DIVERSOS = {
    "numero_chamado": _c("Nº do chamado", _OUTROS, Ativo.numero_chamado, reservado=True),
    "observacoes": _c("Observações", _OUTROS, Ativo.observacoes, agrupavel=False),
    "cadastrado_em": _c("Cadastrado em", _OUTROS, Ativo.created_at, "data"),
}


def _nivel_toner(chave: str):
    return lambda c: cast(c.fontes["toner"].c.value.op("->>")(chave), Float)


_TONER = {
    f"toner_{chave}": _c(rotulo, "Toner", _nivel_toner(chave), "numero", unidade="%", modulo="monitor", agrupavel=False)
    for chave, rotulo in (("menor", "Menor nível de toner"), ("preto", "Toner preto"), ("ciano", "Toner ciano"),
                          ("magenta", "Toner magenta"), ("amarelo", "Toner amarelo"))
}


def _equipamento(*, menos: tuple[str, ...] = ()) -> dict[str, Campo]:
    """O equipamento de cada registro, em assuntos que não são o próprio inventário."""
    campos = {
        "patrimonio": _c("Patrimônio", _EQUIP, Ativo.patrimonio), "hostname": _c("Nome na rede", _EQUIP, HOSTNAME),
        "modelo": _c("Modelo", _EQUIP, Ativo.modelo), "marca": _c("Marca", _EQUIP, Ativo.marca),
        "numero_serie": _c("Nº de série", _EQUIP, Ativo.numero_serie), "categoria": _c("Categoria", _EQUIP, Categoria.nome),
        "status_ativo": _op("Status do ativo", _EQUIP, cast(Ativo.status, String), StatusAtivo),
        "departamento": _c("Departamento", _EQUIP, Departamento.nome), "planta": _c("Planta", _EQUIP, Planta.nome),
        "com_quem": _c("Último usuário", _EQUIP, Ativo.ultimo_usuario, reservado=True),
    }
    return {k: v for k, v in campos.items() if k not in menos}


# --- De onde vêm as linhas ----------------------------------------------------

_RACK = aliased(Ativo)


def _montar_ativos(c: Contexto, usados: set[str], dominio: str):
    consulta = (
        c.db.query(Ativo.id).select_from(Ativo)
        .outerjoin(Planta, and_(Planta.id == Ativo.planta_id, Planta.deleted_at.is_(None)))
        .outerjoin(Departamento, vinculo_no_escopo(Departamento, Ativo.departamento_id))
        .outerjoin(Categoria, vinculo_no_escopo(Categoria, Ativo.categoria_id))
        .outerjoin(Localizacao, vinculo_no_escopo(Localizacao, Ativo.localizacao_id))
        .outerjoin(AtivoTI, AtivoTI.ativo_id == Ativo.id)
        .outerjoin(AtivoImpressora, AtivoImpressora.ativo_id == Ativo.id)
        .outerjoin(AtivoSmartphone, AtivoSmartphone.ativo_id == Ativo.id)
        .outerjoin(AtivoInfra, AtivoInfra.ativo_id == Ativo.id)
        .outerjoin(_RACK, _RACK.id == AtivoInfra.rack_id)
        .outerjoin(EstadoMonitorImpressora, EstadoMonitorImpressora.ativo_id == Ativo.id)
        .outerjoin(Fornecedor, vinculo_no_escopo(Fornecedor, Ativo.fornecedor_id))
        .outerjoin(Contrato, vinculo_no_escopo(Contrato, Ativo.contrato_id))
        .outerjoin(Usuario, and_(Usuario.id == Ativo.emprestado_para_id, Usuario.deleted_at.is_(None)))
        .filter(Ativo.deleted_at.is_(None), Ativo.dominio == dominio)
    )
    if any(campo.startswith("toner_") for campo in usados):
        c.fontes["toner"] = tabela = _tabela_json(c, _toner_por_impressora(c))
        consulta = consulta.outerjoin(tabela, cast(tabela.c.value.op("->>")("ativo_id"), Float) == Ativo.id)
    return consulta if c.planta_id is None else consulta.filter(Ativo.planta_id == c.planta_id)


def _toner_por_impressora(c: Contexto) -> list[dict]:
    impressoras: dict[int, dict] = {}
    for nivel in ler_niveis(c.db, c.planta_id, c.dominios):
        percentual = nivel["percentual"]
        if percentual is None or nivel["categoria"] not in {"toner", "tinta"}:
            continue
        linha = impressoras.setdefault(nivel["ativo_id"], {"ativo_id": nivel["ativo_id"], "menor": percentual})
        linha["menor"] = min(linha["menor"], percentual)
        if cor := nivel["cor"]:
            linha[cor] = min(linha.get(cor, percentual), percentual)
    return list(impressoras.values())


def _montar_pessoas(c: Contexto, usados: set[str]):
    consulta = _por_planta(Usuario)(c).outerjoin(Departamento, and_(
        Departamento.id == Usuario.departamento_id, Departamento.deleted_at.is_(None))).filter(Usuario.ativo.is_(True))

    def por_pessoa(nome: str, chave, *colunas, origem=None):
        """Contas por pessoa numa tabela só: uma busca por linha ficaria lenta com muitos equipamentos."""
        parte = select(chave.label("chave"), *colunas)
        parte = parte.join(Ativo, Ativo.id == origem.ativo_id).where(origem.deleted_at.is_(None)) if origem else parte
        parte = parte.where(Ativo.deleted_at.is_(None), Ativo.dominio.in_(c.dominios), chave.isnot(None))
        if c.planta_id is not None:
            parte = parte.where(Ativo.planta_id == c.planta_id)
        c.fontes[nome] = parte = parte.group_by(chave).subquery(nome)
        return parte

    if usados & {"computadores", "ultimo_login"}:
        logins = por_pessoa("logins", conta_de(UsuarioDoAtivo.nome), func.count(func.distinct(Ativo.id)).label("computadores"),
                            func.max(UsuarioDoAtivo.ultimo_login).label("ultimo"), origem=UsuarioDoAtivo)
        consulta = consulta.outerjoin(logins, and_(logins.c.chave == func.lower(Usuario.login_ad), logins.c.chave != ""))
    if usados & {"emprestados", "devolucao"}:
        emprestados = por_pessoa("emprestados", Ativo.emprestado_para_id, func.count(Ativo.id).label("quantos"),
                                 func.min(Ativo.devolucao_prevista).label("devolucao"))
        consulta = consulta.outerjoin(emprestados, emprestados.c.chave == Usuario.id)
    return consulta


# Quem fez a movimentação: por busca em cada linha, agrupar um histórico grande ficaria lento.
_QUEM_FEZ = aliased(Usuario)


def _montar_movimentacoes(c: Contexto, _usados: set[str]):
    return CATALOGO_IA["movimentacoes"].montar(c).outerjoin(_QUEM_FEZ, _QUEM_FEZ.id == Movimentacao.usuario_id)


def _montar_emprestimos(c: Contexto, _usados: set[str]):
    # Vale a planta do empréstimo: o equipamento pode ter mudado de planta depois.
    consulta = _com_ativo(c, c.db.query(Emprestimo.id).select_from(Emprestimo), Emprestimo.ativo_id, opcional=True).filter(
        Emprestimo.deleted_at.is_(None), Ativo.dominio.in_(c.dominios))
    return consulta if c.planta_id is None else consulta.filter(Emprestimo.planta_id == c.planta_id)


def _sala_por_ativo(nome: str):
    """A sala de cada equipamento, na mesma regra do mapa e da contagem.

    A sala avulsa escolhida no cadastro vale sempre. Fora dela, o equipamento
    está na sala do próprio departamento.
    """
    avulsa = aliased(Localizacao)
    do_departamento = select(Localizacao.planta_id, Localizacao.departamento_id, func.min(Localizacao.id).label("id")).where(
        Localizacao.departamento_id.isnot(None), Localizacao.deleted_at.is_(None)).group_by(
        Localizacao.planta_id, Localizacao.departamento_id).subquery()
    return select(
        Ativo.id, Ativo.planta_id, Ativo.departamento_id, Ativo.categoria_id, cast(Ativo.dominio, String).label("dominio"),
        cast(Ativo.status, String).label("status"), Ativo.valor,
        func.coalesce(avulsa.id, do_departamento.c.id, Ativo.localizacao_id).label("sala_id"),
    ).select_from(Ativo).outerjoin(avulsa, and_(
        avulsa.id == Ativo.localizacao_id, avulsa.departamento_id.is_(None), avulsa.deleted_at.is_(None))).outerjoin(
        do_departamento, and_(do_departamento.c.departamento_id == Ativo.departamento_id, do_departamento.c.planta_id == Ativo.planta_id),
    ).where(Ativo.deleted_at.is_(None)).cte(nome)


def _montar_locais(c: Contexto, _usados: set[str]):
    """Uma linha por departamento e sala: cada equipamento entra uma vez só, e os totais fecham."""
    a = _sala_por_ativo("parque")

    def quantos(condicao):
        return func.sum(case((condicao, 1), else_=0))

    ocupados = select(
        a.c.planta_id, a.c.departamento_id, a.c.sala_id, func.count(a.c.id).label("equipamentos"),
        quantos(a.c.dominio == "ti").label("computadores"), quantos(a.c.dominio == "impressora").label("impressoras"),
        quantos(a.c.dominio == "smartphone").label("smartphones"), quantos(a.c.dominio == "infra").label("infraestrutura"),
        quantos(a.c.status == "em_uso").label("em_uso"), quantos(a.c.status == "estoque").label("estoque"),
        quantos(a.c.status == "manutencao").label("manutencao"), func.sum(a.c.valor).label("valor"),
    ).where(a.c.dominio.in_(c.dominios)).group_by(a.c.planta_id, a.c.departamento_id, a.c.sala_id).cte("ocupados")
    zeros = [literal(0)] * 8
    # Salas e departamentos sem nenhum equipamento também aparecem.
    salas = select(Localizacao.planta_id, Localizacao.departamento_id, Localizacao.id, *zeros, cast(None, Ativo.valor.type)).where(
        Localizacao.deleted_at.is_(None), ~select(ocupados.c.sala_id).where(ocupados.c.sala_id == Localizacao.id).exists())
    departamentos = select(Departamento.planta_id, Departamento.id, cast(None, Localizacao.id.type), *zeros, cast(None, Ativo.valor.type)).where(
        Departamento.deleted_at.is_(None), Departamento.arquivado_em.is_(None),
        ~select(ocupados.c.sala_id).where(ocupados.c.departamento_id == Departamento.id).exists(),
        ~select(Localizacao.id).where(Localizacao.departamento_id == Departamento.id, Localizacao.deleted_at.is_(None)).exists())
    todos = union_all(select(ocupados), salas, departamentos).subquery("todos_locais")
    c.fontes["local"] = local = select(func.row_number().over(
        order_by=(todos.c.planta_id, todos.c.departamento_id, todos.c.sala_id)).label("linha"), todos).subquery("locais")
    consulta = c.db.query(local.c.linha).select_from(local).outerjoin(
        Planta, and_(Planta.id == local.c.planta_id, Planta.deleted_at.is_(None))).outerjoin(
        Departamento, and_(Departamento.id == local.c.departamento_id, Departamento.deleted_at.is_(None))).outerjoin(
        Localizacao, and_(Localizacao.id == local.c.sala_id, Localizacao.deleted_at.is_(None)))
    return consulta if c.planta_id is None else consulta.filter(local.c.planta_id == c.planta_id)


def _montar_sessoes_de_contagem(c: Contexto, usados: set[str]):
    consulta = _montar_contagens(c)
    if usados & {"esperados", "conferidos", "faltam", "percentual", "lidos", "fora_do_lugar", "sem_cadastro"}:
        a = _sala_por_ativo("parque")
        no_escopo = and_(or_(Contagem.planta_id.is_(None), a.c.planta_id == Contagem.planta_id),
                         or_(Contagem.dominio.is_(None), a.c.dominio == Contagem.dominio),
                         or_(Contagem.categoria_id.is_(None), a.c.categoria_id == Contagem.categoria_id),
                         or_(Contagem.localizacao_id.is_(None), a.c.sala_id == Contagem.localizacao_id))
        # O mesmo equipamento lido duas vezes conta uma vez.
        lido, codigo = ContagemItem.ativo_id, func.upper(func.trim(ContagemItem.codigo_lido))

        def distintos(condicao, coluna=lido):
            return func.count(func.distinct(case((condicao, coluna))))

        c.fontes["leituras"] = leituras = select(
            ContagemItem.contagem_id, distintos(and_(a.c.id.isnot(None), no_escopo)).label("achados"),
            distintos(or_(a.c.id.is_(None), ~no_escopo)).label("fora"), distintos(lido.is_(None), codigo).label("sem_cadastro"),
        ).join(Contagem, Contagem.id == ContagemItem.contagem_id).outerjoin(a, a.c.id == lido).where(
            ContagemItem.deleted_at.is_(None)).group_by(ContagemItem.contagem_id).subquery("leituras")
        # Depois de encerrada, vale o número guardado no encerramento.
        c.fontes["previstos"] = previstos = select(Contagem.id.label("contagem_id"), func.count(a.c.id).label("total")).join(
            a, no_escopo).where(Contagem.esperados_final.is_(None)).group_by(Contagem.id).subquery("previstos")
        consulta = consulta.outerjoin(leituras, leituras.c.contagem_id == Contagem.id).outerjoin(previstos, previstos.c.contagem_id == Contagem.id)
    return consulta


def _da_leitura(coluna: str):
    return lambda c: func.coalesce(c.fontes["leituras"].c[coluna], 0)


def _esperados(c: Contexto):
    return func.coalesce(Contagem.esperados_final, c.fontes["previstos"].c.total, 0)


def _conferidos(c: Contexto):
    return func.coalesce(Contagem.conferidos_final, c.fontes["leituras"].c.achados, 0)


def _montar_consumiveis(c: Contexto, _usados: set[str]):
    from app.routers.produtos import JANELA_DE_CONSUMO

    desde = c.agora - timedelta(days=JANELA_DE_CONSUMO)
    entrou, saiu = Movimentacao.tipo == TipoMov.ENTRADA, Movimentacao.tipo == TipoMov.SAIDA
    c.fontes["estoque"] = estoque = select(
        Movimentacao.produto_id, func.sum(case((entrou, Movimentacao.quantidade), (saiu, -Movimentacao.quantidade), else_=0)).label("saldo"),
        func.sum(case((and_(saiu, Movimentacao.data_mov >= desde), Movimentacao.quantidade), else_=0)).label("consumo"),
        func.max(case((entrou, Movimentacao.data_mov))).label("entrada"), func.max(case((saiu, Movimentacao.data_mov))).label("saida"),
    ).where(Movimentacao.deleted_at.is_(None), Movimentacao.produto_id.isnot(None)).group_by(Movimentacao.produto_id).subquery("estoque")
    return CATALOGO_IA["consumiveis"].montar(c).outerjoin(estoque, estoque.c.produto_id == Produto.id)


def _saldo(c: Contexto):
    return func.coalesce(c.fontes["estoque"].c.saldo, 0)


def _consumo(c: Contexto):
    """Saídas da janela usada na tela de Consumíveis."""
    return func.coalesce(c.fontes["estoque"].c.consumo, 0)


def _dura(c: Contexto):
    from app.routers.produtos import JANELA_DE_CONSUMO

    return case((_consumo(c) > 0, case((_saldo(c) > 0, _saldo(c)), else_=0) * float(JANELA_DE_CONSUMO) / _consumo(c)))


def _situacao_do_estoque(c: Contexto):
    saldo, minimo = _saldo(c), func.coalesce(Produto.estoque_minimo, 0)
    return case((saldo <= 0, "zerado"), (saldo < minimo, "abaixo"),
                (or_(and_(minimo > 0, saldo <= minimo * 1.2), func.coalesce(_dura(c) <= 30, False)), "atencao"), else_="ok")


def _comprar(c: Contexto):
    from app.routers.produtos import DIAS_DE_COBERTURA, JANELA_DE_CONSUMO

    # Divisão inteira arredondada para cima.
    alvo = func.coalesce(Produto.estoque_minimo, 0) + (_consumo(c) * DIAS_DE_COBERTURA + JANELA_DE_CONSUMO - 1) // JANELA_DE_CONSUMO
    return case((_situacao_do_estoque(c) == "ok", 0), (alvo > _saldo(c), alvo - _saldo(c)), else_=0)


def _montar_descarte(c: Contexto, _usados: set[str]):
    consulta = _com_ativo(c, c.db.query(ItemDescarte.id).select_from(ItemDescarte).join(LoteDescarte, LoteDescarte.id == ItemDescarte.lote_id),
                          ItemDescarte.ativo_id, opcional=True).filter(
        ItemDescarte.deleted_at.is_(None), LoteDescarte.deleted_at.is_(None), LoteDescarte.status != "cancelado", Ativo.dominio.in_(c.dominios))
    return consulta if c.planta_id is None else consulta.filter(LoteDescarte.planta_id == c.planta_id)


def _montar_atividades(c: Contexto, usados: set[str]):
    consulta = CATALOGO_IA["tarefas"].montar(c)
    if usados & {"itens", "itens_feitos"}:
        c.fontes["checklist"] = checklist = select(
            AtividadeItem.atividade_id, func.count(AtividadeItem.id).label("itens"),
            func.sum(case((AtividadeItem.feito.is_(True), 1), else_=0)).label("feitos"),
        ).where(AtividadeItem.deleted_at.is_(None)).group_by(AtividadeItem.atividade_id).subquery("checklist")
        consulta = consulta.outerjoin(checklist, checklist.c.atividade_id == Atividade.id)
    return consulta


def _montar_termos(c: Contexto, _usados: set[str]):
    """O termo, o último envio dele e o termo mais novo do mesmo equipamento."""
    envios = select(EntregaTermo.termo_id, func.max(EntregaTermo.id).label("id")).group_by(EntregaTermo.termo_id).subquery("envios")
    c.fontes["atual"] = atual = select(Termo.ativo_id, func.max(Termo.id).label("id")).where(
        Termo.deleted_at.is_(None)).group_by(Termo.ativo_id).subquery("termo_atual")
    return _com_ativo(c, c.db.query(Termo.id).select_from(Termo).join(atual, atual.c.ativo_id == Termo.ativo_id).outerjoin(
        envios, envios.c.termo_id == Termo.id).outerjoin(EntregaTermo, EntregaTermo.id == envios.c.id), Termo.ativo_id).filter(
        Termo.deleted_at.is_(None))


def _situacao_do_termo(c: Contexto):
    """A mesma leitura da ficha do equipamento: link vencido e atribuição trocada não ficam como enviados."""
    return case(
        (EntregaTermo.estado.in_(("assinado", "falha_envio")), EntregaTermo.estado), (Termo.id != c.fontes["atual"].c.id, "substituido"),
        (EntregaTermo.id.is_(None), "nao_enviado"), (EntregaTermo.expira_em <= c.agora, "expirado"),
        (and_(EntregaTermo.estado == "aguardando_agente", EntregaTermo.desafio_expira_em <= c.agora), "codigo_expirado"), else_=EntregaTermo.estado)


def _montar_auditoria(c: Contexto, _usados: set[str]):
    return c.db.query(LogAuditoria.id).select_from(LogAuditoria).outerjoin(Usuario, Usuario.id == LogAuditoria.usuario_id)


def _legivel(coluna, rotulos: Callable[[], dict[str, str]]):
    """O texto da tela de Auditoria no lugar do código gravado."""
    solto = func.replace(coluna, "_", " ")
    return lambda c: case(rotulos(), value=coluna, else_=func.upper(func.substr(solto, 1, 1)).concat(func.substr(solto, 2)))


def _acoes() -> dict[str, str]:
    from app.routers.auditoria import ROTULO_ACAO

    # Na tela, "Redefiniu o MFA de" é seguido do nome. Aqui o texto fica sozinho.
    return {k: re.sub(r" (de|ao)$", "", v) for k, v in ROTULO_ACAO.items()}


def _entidades() -> dict[str, str]:
    from app.routers.auditoria import ROTULO_ENTIDADE

    return ROTULO_ENTIDADE


def _dias_de_atraso(prazo, em_aberto):
    return lambda c: case((and_(em_aberto, prazo < c.agora), dias_entre(prazo, c.agora)))


def _pessoa(rotulo: str, grupo: str, chave, **k) -> Campo:
    return _c(rotulo, grupo, _nome_vinculado(Usuario, chave), **k)


def _da_linha(coluna):
    """Um dado da linha que está no aparelho."""
    return select(coluna).where(LinhaMovel.ativo_id == Ativo.id, LinhaMovel.deleted_at.is_(None)).correlate(Ativo).scalar_subquery()


def _do_local(rotulo: str, coluna: str, **k) -> Campo:
    return _c(rotulo, "Equipamentos", lambda c: c.fontes["local"].c[coluna], "numero", somar=True, agrupavel=False, **k)


def _do_checklist(rotulo: str, coluna: str) -> Campo:
    return _c(rotulo, "Atividade", lambda c: func.coalesce(c.fontes["checklist"].c[coluna], 0), "numero", somar=True, agrupavel=False)


def _consumo_mensal(c: Contexto):
    from app.routers.produtos import JANELA_DE_CONSUMO

    return _consumo(c) * 30.0 / JANELA_DE_CONSUMO


_MOV, _TRANSF, _EMP = "Movimentação", "Transferência", "Empréstimo"

ASSUNTOS: dict[str, Assunto] = {
    "ativos_ti": Assunto(
        "Computadores", "ativos", "status, garantia, memória, com quem está", "ativos", "ativo", "ativos",
        lambda c, usados: _montar_ativos(c, usados, "ti"), {
            **_IDENTIFICACAO, "tipo_equipamento": _op("Tipo de equipamento", _IDENT, lambda c: tipo_do_equipamento(), _TIPOS_EQUIPAMENTO),
            **_USO,
            "ultimo_usuario": _c("Último usuário", _LOCAL, Ativo.ultimo_usuario, reservado=True),
            "ultimo_usuario_em": _c("Último usuário visto em", _LOCAL, Ativo.ultimo_usuario_em, "data", reservado=True),
            "ram_gb": _c("Memória", _HARD, AtivoTI.ram_gb, "numero", unidade="GB"),
            "cpu": _c("Processador", _HARD, AtivoTI.cpu),
            "armazenamento_gb": _c("Disco", _HARD, AtivoTI.armazenamento_gb, "numero", unidade="GB"),
            "so": _c("Sistema", _HARD, AtivoTI.so), "ip": _c("IP", _HARD, AtivoTI.ip, agrupavel=False),
            "mac_address": _c("Endereço MAC", _HARD, AtivoTI.mac_address, agrupavel=False),
            "dominio_ad": _c("Domínio de rede", _HARD, AtivoTI.dominio_ad),
            "inventario_em": _c("Último contato do agente", _HARD, AtivoTI.inventario_em, "data"),
            "programa": _c("Programa instalado", _HARD, Ativo.id, "programa", modulo="software", so_filtro=True, agrupavel=False),
            **_AQUISICAO, **_DIVERSOS,
        }, ("patrimonio", "modelo", "com_quem", "status", "departamento", "data_garantia"), "patrimonio", dominio="ti", extras=True),
    "impressoras": Assunto(
        "Impressoras", "printerMonitor", "toner, contador, IP, local", "ativos", "impressora", "impressoras",
        lambda c, usados: _montar_ativos(c, usados, "impressora"), {
            **_IDENTIFICACAO, **_USO,
            "contador_paginas": _c("Contador de páginas", "Impressão", AtivoImpressora.contador_paginas, "numero", somar=True, agrupavel=False),
            "colorida": _c("Colorida", "Impressão", func.coalesce(AtivoImpressora.colorida, False), "sim_nao"),
            "tipo_impressao": _op("Tipo de impressão", "Impressão", cast(AtivoImpressora.tipo_impressao, String), TipoImpressao),
            "conectividade": _op("Conexão", "Impressão", cast(AtivoImpressora.conectividade, String), Conectividade),
            "ip": _c("IP", "Impressão", AtivoImpressora.ip, agrupavel=False), "driver": _c("Driver", "Impressão", AtivoImpressora.driver),
            "comunicacao": _op("Comunicação", "Impressão", EstadoMonitorImpressora.comunicacao, _COMUNICACAO, modulo="monitor"),
            "lida_em": _c("Última leitura", "Impressão", EstadoMonitorImpressora.sucesso_em, "data", modulo="monitor"),
            **_TONER, **_AQUISICAO, **_DIVERSOS,
        }, ("patrimonio", "modelo", "status", "departamento", "sala", "ip", "contador_paginas"), "patrimonio", dominio="impressora", extras=True),
    "smartphones": Assunto(
        "Smartphones", "celular", "IMEI, com quem está, garantia", "ativos", "aparelho", "aparelhos",
        lambda c, usados: _montar_ativos(c, usados, "smartphone"), {
            **{k: v for k, v in _IDENTIFICACAO.items() if k != "hostname"},
            "tipo": _op("Tipo de aparelho", _IDENT, AtivoSmartphone.tipo, ("smartphone", "tablet")),
            "imei1": _c("IMEI 1", _IDENT, AtivoSmartphone.imei1, agrupavel=False, reservado=True),
            "imei2": _c("IMEI 2", _IDENT, AtivoSmartphone.imei2, agrupavel=False, reservado=True),
            "email_dono": _c("E-mail do dono", _IDENT, AtivoSmartphone.email_dono, agrupavel=False, reservado=True),
            "linha": _c("Número da linha", _LINHA, _da_linha(_NUMERO_DA_LINHA), agrupavel=False, reservado=True, digitos=_da_linha(LinhaMovel.numero)),
            "operadora": _c("Operadora", _LINHA, _da_linha(LinhaMovel.operadora), reservado=True),
            **_USO,
            "armazenamento_gb": _c("Armazenamento", _HARD, AtivoSmartphone.armazenamento_gb, "numero", unidade="GB"),
            "cor": _c("Cor", _HARD, AtivoSmartphone.cor), "so": _c("Sistema", _HARD, AtivoSmartphone.so),
            **_AQUISICAO, **_DIVERSOS,
        }, ("patrimonio", "modelo", "imei1", "com_quem", "status", "departamento", "data_garantia"), "patrimonio", dominio="smartphone", extras=True),
    "infraestrutura": Assunto(
        "Infraestrutura", "server", "tipo, IP, rack, suporte", "ativos", "equipamento", "equipamentos",
        lambda c, usados: _montar_ativos(c, usados, "infra"), {
            **{k: v for k, v in _IDENTIFICACAO.items() if k != "hostname"},
            "tipo": _op("Tipo", _IDENT, AtivoInfra.tipo, tuple(ROTULO_TIPO)), "nome": _c("Nome", _IDENT, AtivoInfra.nome, agrupavel=False),
            **_USO,
            "ip": _c("IP", _REDE, AtivoInfra.ip, agrupavel=False), "mac": _c("MAC", _REDE, AtivoInfra.mac, agrupavel=False),
            "firmware": _c("Versão do sistema", _REDE, AtivoInfra.firmware),
            "rack": _c("Rack", _REDE, _RACK.patrimonio), "rack_u": _c("Posição no rack", _REDE, AtivoInfra.rack_u, "numero", agrupavel=False),
            "suporte_empresa": _c("Empresa do suporte", _SUPORTE, AtivoInfra.suporte_empresa),
            "suporte_ate": _c("Suporte até", _SUPORTE, AtivoInfra.suporte_ate, "data"),
            **_AQUISICAO, **_DIVERSOS,
        }, ("patrimonio", "tipo", "nome", "ip", "rack", "sala", "data_garantia"), "patrimonio", dominio="infra", extras=True),
    "linhas": Assunto(
        "Linhas de celular", "chip", "número, operadora, custo por mês", "ativos", "linha", "linhas",
        lambda c, _u: CATALOGO_IA["linhas"].montar(c), {
            "numero": _da_ia("linhas", "numero", _LINHA, agrupavel=False), "operadora": _da_ia("linhas", "operadora", _LINHA),
            "plano": _da_ia("linhas", "plano", _LINHA), "chip_final": _da_ia("linhas", "chip_final", _LINHA, agrupavel=False),
            "valor_mensal": _da_ia("linhas", "valor_mensal", _LINHA, unidade="R$", somar=True, agrupavel=False),
            "situacao": _da_ia("linhas", "situacao", _LINHA), "desde": _da_ia("linhas", "desde", _LINHA, rotulo="No aparelho ou guardada desde"),
            "observacoes": _c("Observações", _LINHA, LinhaMovel.observacoes, agrupavel=False),
            "patrimonio": _da_ia("linhas", "aparelho", "Aparelho", rotulo="Patrimônio"), "marca": _c("Marca", "Aparelho", Ativo.marca),
            "modelo": _da_ia("linhas", "modelo", "Aparelho"), "status": _op("Status do aparelho", "Aparelho", cast(Ativo.status, String), StatusAtivo),
            "com_quem": _da_ia("linhas", "com_quem", "Aparelho"), "departamento": _da_ia("linhas", "departamento", "Aparelho"),
            "planta": _da_ia("linhas", "planta", "Aparelho"),
        }, ("numero", "operadora", "plano", "valor_mensal", "situacao", "patrimonio", "com_quem", "departamento"), "numero",
        dominio="smartphone", reservado=True),
    "programas": Assunto(
        "Programas instalados", "software", "nome, versão, onde está", "software", "instalação", "instalações",
        lambda c, _u: CATALOGO_IA["softwares_instalados"].montar(c), {
            "programa": _da_ia("softwares_instalados", "programa", "Programa"),
            "versao": _da_ia("softwares_instalados", "versao", "Programa", tipo="versao"),
            "fabricante": _da_ia("softwares_instalados", "fabricante", "Programa"),
            "coletado_em": _da_ia("softwares_instalados", "coletado_em", "Programa"),
            "no_catalogo": _c("Está no catálogo", "Programa", Software.id.isnot(None), "sim_nao"),
            "proibido": _da_ia("softwares_instalados", "proibido", "Programa"),
            "obrigatorio": _da_ia("softwares_instalados", "obrigatorio", "Programa"),
            **_equipamento(),
        }, ("programa", "versao", "hostname", "departamento", "coletado_em"), "programa"),
    "licencas": Assunto(
        "Licenças", "certificado", "compradas, em uso, vencimento", "software", "licença", "licenças",
        lambda c, _u: CATALOGO_IA["licencas"].montar(c), {
            "programa": _da_ia("licencas", "programa", "Licença"), "fabricante": _da_ia("licencas", "fabricante", "Licença"),
            "tipo": _da_ia("licencas", "tipo", "Licença"), "situacao": _da_ia("licencas", "situacao", "Licença"),
            "metrica": _da_ia("licencas", "metrica", "Licença"),
            "compradas": _da_ia("licencas", "compradas", "Quantidade", somar=True, agrupavel=False),
            "em_uso": _da_ia("licencas", "em_uso", "Quantidade", somar=True, agrupavel=False),
            "livres": _da_ia("licencas", "livres", "Quantidade", somar=True, agrupavel=False),
            "validade": _da_ia("licencas", "validade", "Compra e vencimento", prazo=True),
            "comprada_em": _da_ia("licencas", "comprada_em", "Compra e vencimento"),
            "valor": _da_ia("licencas", "valor", "Compra e vencimento", unidade="R$", somar=True, modulo="financeiro", agrupavel=False),
            "valor_mensal": _da_ia("licencas", "valor_mensal", "Compra e vencimento", unidade="R$", somar=True, modulo="financeiro", agrupavel=False),
            "fornecedor": _da_ia("licencas", "fornecedor", "Compra e vencimento"),
            "numero_pedido": _da_ia("licencas", "numero_pedido", "Compra e vencimento", rotulo="Nº do pedido"),
            "contrato": _c("Contrato", "Compra e vencimento", _nome_vinculado(Contrato, Licenca.contrato_id, "numero"), modulo="contratos"),
            "observacoes": _c("Observações", "Outros", Licenca.observacoes, agrupavel=False), "planta": _da_ia("licencas", "planta", "Outros"),
        }, ("programa", "tipo", "situacao", "compradas", "em_uso", "livres", "validade"), "programa"),
    "pessoas": Assunto(
        "Pessoas", "user", "setor, equipamentos, logins", "relatorios", "pessoa", "pessoas", _montar_pessoas, {
            "nome": _c("Nome", "Pessoa", Usuario.nome, agrupavel=False), "email": _c("E-mail", "Pessoa", Usuario.email, agrupavel=False),
            "departamento": _c("Departamento", "Pessoa", Departamento.nome), "planta": _c("Planta", "Pessoa", Planta.nome),
            "emprestados": _c("Equipamentos emprestados", "Equipamentos", lambda c: func.coalesce(c.fontes["emprestados"].c.quantos, 0),
                              "numero", somar=True, modulo="ativos"),
            "devolucao": _c("Próxima devolução", "Equipamentos", lambda c: c.fontes["emprestados"].c.devolucao,
                            "data", prazo=True, modulo="ativos"),
            "computadores": _c("Computadores em que entrou", "Equipamentos", lambda c: func.coalesce(c.fontes["logins"].c.computadores, 0),
                               "numero", somar=True, modulo="ativos"),
            "ultimo_login": _c("Último login em computador", "Equipamentos", lambda c: c.fontes["logins"].c.ultimo,
                               "data", modulo="ativos"),
            "licencas": _c("Licenças atribuídas", "Equipamentos", select(func.count(AtribuicaoLicenca.id)).join(
                Licenca, and_(Licenca.id == AtribuicaoLicenca.licenca_id, Licenca.deleted_at.is_(None))).where(
                AtribuicaoLicenca.usuario_id == Usuario.id, AtribuicaoLicenca.deleted_at.is_(None)).correlate(Usuario).scalar_subquery(),
                "numero", somar=True, modulo="software"),
            "perfil": _op("Perfil", "Conta no Nexus", cast(Usuario.papel, String), PapelUsuario, modulo="admin"),
            "login_rede": _c("Login de rede", "Conta no Nexus", Usuario.login_ad, modulo="admin", agrupavel=False),
            "mfa": _c("Verificação em duas etapas", "Conta no Nexus", Usuario.mfa_ativo, "sim_nao", modulo="admin"),
            "ultimo_acesso": _c("Último acesso ao Nexus", "Conta no Nexus", Usuario.ultimo_acesso_em, "data", modulo="admin"),
            "criado_em": _c("Conta criada em", "Conta no Nexus", Usuario.created_at, "data", modulo="admin"),
        }, ("nome", "departamento", "planta", "emprestados", "computadores", "ultimo_login"), "nome", reservado=True),
    "departamentos": Assunto(
        "Departamentos e salas", "building", "quantidade, valor, ocupação", "ativos", "local", "locais", _montar_locais, {
            "departamento": _c("Departamento", "Local", Departamento.nome), "sala": _c("Sala", "Local", Localizacao.nome),
            "andar": _c("Andar", "Local", Localizacao.andar), "planta": _c("Planta", "Local", Planta.nome),
            "sigla": _c("Sigla", "Local", Departamento.sigla), "centro_custo": _c("Centro de custo", "Local", Departamento.centro_custo),
            "gestor": _pessoa("Gestor", "Local", Departamento.gestor_id), "descricao": _c("Descrição da sala", "Local", Localizacao.descricao, agrupavel=False),
            **{k: _do_local(rotulo, k) for k, rotulo in (
                ("equipamentos", "Equipamentos"), ("computadores", "Computadores"), ("impressoras", "Impressoras"), ("smartphones", "Smartphones"), ("infraestrutura", "Infraestrutura"),
                ("em_uso", "Em uso"), ("estoque", "Em estoque"), ("manutencao", "Em manutenção"))},
            "ocupacao": _c("Ocupação", "Equipamentos", lambda c: case((c.fontes["local"].c.equipamentos > 0, func.round(
                c.fontes["local"].c.em_uso * 100.0 / c.fontes["local"].c.equipamentos))), "numero", unidade="%", agrupavel=False),
            "valor": _do_local("Valor", "valor", unidade="R$", modulo="financeiro", reservado=True),
        }, ("departamento", "sala", "planta", "equipamentos", "em_uso", "ocupacao", "valor"), "departamento"),
    "movimentacoes": Assunto(
        "Movimentações", "movimentacoes", "entrada, saída, quem fez", "movimentacoes", "movimentação", "movimentações",
        _montar_movimentacoes, {
            "data": _da_ia("movimentacoes", "data", _MOV), "tipo": _da_ia("movimentacoes", "tipo", _MOV),
            "item": _c("Item", _MOV, func.coalesce(Produto.nome, Ativo.modelo, Ativo.patrimonio)),
            "quantidade": _da_ia("movimentacoes", "quantidade", _MOV, somar=True, agrupavel=False),
            "finalidade": _op("Finalidade", _MOV, Movimentacao.finalidade, ("instalacao", "descarte")),
            "registrado_por": _c("Quem fez", _MOV, _QUEM_FEZ.nome),
            "destinatario": _da_ia("movimentacoes", "destinatario", _MOV, rotulo="Entregue para", reservado=True),
            "de_quem": _pessoa("Estava com", _MOV, Movimentacao.origem_usuario_id, reservado=True),
            "origem": _da_ia("movimentacoes", "origem", _MOV, rotulo="Sala de origem"),
            "destino": _da_ia("movimentacoes", "destino", _MOV, rotulo="Sala de destino"),
            "observacoes": _da_ia("movimentacoes", "observacoes", _MOV, agrupavel=False),
            "consumivel": _da_ia("movimentacoes", "consumivel", "Consumível"), "sku": _da_ia("movimentacoes", "sku", "Consumível"),
            "instalado_em": _c("Instalado em", "Consumível", _nome_vinculado(Ativo, Movimentacao.ativo_instalado_id, "patrimonio")),
            **_equipamento(),
        }, ("data", "tipo", "item", "patrimonio", "quantidade", "destinatario", "registrado_por"), "data"),
    "transferencias": Assunto(
        "Transferências", "transferir", "origem, destino, situação", "movimentacoes", "transferência", "transferências",
        lambda c, _u: CATALOGO_IA["transferencias"].montar(c), {
            "status": _da_ia("transferencias", "status", _TRANSF, rotulo="Situação"),
            "planta_origem": _da_ia("transferencias", "planta_origem", _TRANSF), "planta_destino": _da_ia("transferencias", "planta_destino", _TRANSF),
            "motivo": _op("Motivo", _TRANSF, Transferencia.motivo, ("emprestimo", "transferencia", "outro")),
            "motivo_detalhe": _c("Detalhe do motivo", _TRANSF, Transferencia.motivo_detalhe, agrupavel=False),
            "observacoes": _c("Observações", _TRANSF, Transferencia.observacoes, agrupavel=False),
            "solicitado_por": _da_ia("transferencias", "solicitado_por", "Etapas"), "solicitada_em": _da_ia("transferencias", "solicitada_em", "Etapas"),
            "aprovado_por": _pessoa("Aprovada por (destino)", "Etapas", Transferencia.aprovado_destino_por_id),
            "aprovada_em": _c("Aprovada em (destino)", "Etapas", Transferencia.aprovado_destino_em, "data"),
            "aprovado_admin_por": _pessoa("Aprovada por (administrador)", "Etapas", Transferencia.aprovado_admin_por_id),
            "recusado_por": _pessoa("Recusada por", "Etapas", Transferencia.recusado_por_id),
            "motivo_recusa": _c("Motivo da recusa", "Etapas", Transferencia.motivo_recusa, agrupavel=False),
            "enviado_por": _pessoa("Enviada por", "Envio", Transferencia.enviado_por_id), "enviada_em": _da_ia("transferencias", "enviada_em", "Envio"),
            "recebido_por": _pessoa("Recebida por", "Envio", Transferencia.recebido_por_id), "recebida_em": _da_ia("transferencias", "recebida_em", "Envio"),
            "dias": _c("Dias em trânsito", "Envio", lambda c: dias_entre(Transferencia.enviado_em, func.coalesce(Transferencia.recebido_em, c.agora)),
                       "numero", unidade="dias", agrupavel=False),
            "lote": _c("Lote", "Envio", Transferencia.lote), "transporte": _c("Transporte", "Envio", Transferencia.transporte),
            "nota": _c("Nota fiscal", "Envio", Transferencia.nota),
            "com_avaria": _da_ia("transferencias", "com_avaria", "Envio"), "avaria": _c("Avaria", "Envio", Transferencia.avaria, agrupavel=False),
            **_equipamento(menos=("departamento", "planta")),
        }, ("patrimonio", "modelo", "planta_origem", "planta_destino", "status", "solicitado_por", "solicitada_em"), "solicitada_em"),
    "emprestimos": Assunto(
        "Empréstimos", "loan", "retirada, devolução, atraso", "emprestimos", "empréstimo", "empréstimos", _montar_emprestimos, {
            "status": _da_ia("emprestimos", "situacao", _EMP), "pessoa": _da_ia("emprestimos", "pessoa", _EMP, reservado=True),
            "setor": _c("Departamento de quem pegou", _EMP, _nome_vinculado(Departamento, Emprestimo.departamento_id)),
            "finalidade": _da_ia("emprestimos", "finalidade", _EMP), "observacoes": _c("Observações", _EMP, Emprestimo.observacoes, agrupavel=False),
            "reservado_por": _pessoa("Reservado por", _EMP, Emprestimo.reservado_por_id),
            "entregue_por": _pessoa("Entregue por", _EMP, Emprestimo.retirada_registrada_por_id),
            "recebido_por": _pessoa("Recebido por", _EMP, Emprestimo.devolucao_registrada_por_id),
            "tem_avaria": _da_ia("emprestimos", "tem_avaria", _EMP), "reservado_em": _da_ia("emprestimos", "reservado_em", "Prazo"),
            "retirada_prevista": _c("Retirada prevista", "Prazo", Emprestimo.retirada_prevista, "data"),
            "retirado_em": _da_ia("emprestimos", "retirado_em", "Prazo"),
            "devolucao_prevista": _da_ia("emprestimos", "devolucao_prevista", "Prazo"), "devolvido_em": _da_ia("emprestimos", "devolvido_em", "Prazo"),
            "vistoriado_em": _c("Vistoriado em", "Prazo", Emprestimo.vistoriado_em, "data"),
            "cancelado_em": _c("Cancelado em", "Prazo", Emprestimo.cancelado_em, "data"),
            "ultima_cobranca": _c("Última cobrança", "Prazo", Emprestimo.ultima_cobranca_em, "data"),
            "atrasado": _da_ia("emprestimos", "atrasado", "Prazo"),
            "dias_atraso": _c("Dias de atraso", "Prazo", _dias_de_atraso(Emprestimo.devolucao_prevista, Emprestimo.situacao == SituacaoEmprestimo.RETIRADO),
                              "numero", unidade="dias", agrupavel=False),
            "dias": _c("Dias com a pessoa", "Prazo", lambda c: dias_entre(Emprestimo.retirado_em, func.coalesce(Emprestimo.devolvido_em, c.agora)),
                       "numero", unidade="dias", agrupavel=False),
            **_equipamento(menos=("com_quem",)),
        }, ("patrimonio", "modelo", "pessoa", "status", "retirado_em", "devolucao_prevista", "dias_atraso"), "reservado_em"),
    "manutencoes": Assunto(
        "Manutenções", "manutencoes", "custo, prazo, fornecedor", "manutencoes", "manutenção", "manutenções",
        lambda c, _u: CATALOGO_IA["manutencoes"].montar(c), {
            "ordem": _da_ia("manutencoes", "ordem", "Ordem", rotulo="Nº da ordem", agrupavel=False), "status": _da_ia("manutencoes", "status", "Ordem"),
            "em_aberto": _da_ia("manutencoes", "em_aberto", "Ordem"),
            "descricao": _da_ia("manutencoes", "descricao", "Ordem", agrupavel=False),
            "tecnico": _da_ia("manutencoes", "tecnico", "Ordem"), "fornecedor": _da_ia("manutencoes", "fornecedor", "Ordem"),
            "observacoes": _c("Observações", "Ordem", Manutencao.observacoes, agrupavel=False),
            "aberta_em": _da_ia("manutencoes", "aberta_em", "Prazo"), "concluida_em": _da_ia("manutencoes", "concluida_em", "Prazo"),
            "dias": _da_ia("manutencoes", "dias", "Prazo", unidade="dias", agrupavel=False),
            "prazo_dias": _c("Prazo combinado", "Prazo", Manutencao.prazo_dias, "numero", unidade="dias"),
            "custo": _da_ia("manutencoes", "custo", "Custo", unidade="R$", somar=True, agrupavel=False),
            "orcamento": _da_ia("manutencoes", "orcamento", "Custo", unidade="R$", somar=True, agrupavel=False),
            "orcamento_status": _da_ia("manutencoes", "orcamento_status", "Custo"),
            "em_garantia": _da_ia("manutencoes", "em_garantia", "Custo"), **_equipamento(),
        }, ("ordem", "patrimonio", "modelo", "status", "fornecedor", "aberta_em", "dias", "custo"), "aberta_em"),
    "contratos": Assunto(
        "Contratos", "contract", "mensalidade, fim, itens", "contratos", "contrato", "contratos",
        lambda c, _u: CATALOGO_IA["contratos"].montar(c), {
            "numero": _da_ia("contratos", "numero", "Contrato", agrupavel=False), "tipo": _da_ia("contratos", "tipo", "Contrato"),
            "fornecedor": _da_ia("contratos", "fornecedor", "Contrato"), "planta": _da_ia("contratos", "planta", "Contrato"),
            "vigente": _da_ia("contratos", "vigente", "Contrato"),
            "equipamentos": _da_ia("contratos", "equipamentos", "Contrato", somar=True, agrupavel=False),
            "observacoes": _c("Observações", "Contrato", Contrato.observacoes, agrupavel=False),
            "inicio": _da_ia("contratos", "inicio", "Prazo"), "fim": _da_ia("contratos", "fim", "Prazo", prazo=True),
            "dias_para_fim": _c("Dias para o fim", "Prazo", lambda c: case((Contrato.fim >= c.agora.date(), dias_entre(c.agora.date(), Contrato.fim))),
                                "numero", unidade="dias", agrupavel=False),
            "dia_vencimento": _da_ia("contratos", "dia_vencimento", "Valores", rotulo="Dia do pagamento"),
            "valor_mensal": _da_ia("contratos", "valor_mensal", "Valores", rotulo="Mensalidade", unidade="R$", somar=True, modulo="financeiro", agrupavel=False),
            "valor_total": _da_ia("contratos", "valor_total", "Valores", unidade="R$", somar=True, modulo="financeiro", agrupavel=False),
        }, ("numero", "tipo", "fornecedor", "valor_mensal", "fim", "equipamentos", "vigente"), "fim"),
    "consumiveis": Assunto(
        "Consumíveis", "produtos", "saldo, mínimo, consumo", "produtos", "consumível", "consumíveis", _montar_consumiveis, {
            "nome": _da_ia("consumiveis", "consumivel", "Item", agrupavel=False), "sku": _da_ia("consumiveis", "sku", "Item", agrupavel=False),
            "categoria": _da_ia("consumiveis", "categoria", "Item"), "inventario": _da_ia("consumiveis", "inventario", "Item"),
            "fornecedor": _da_ia("consumiveis", "fornecedor", "Item"), "descricao": _c("Descrição", "Item", Produto.descricao, agrupavel=False),
            "medida": _c("Unidade", "Item", func.coalesce(Produto.unidade, "un")),
            "status": _op("Situação", "Estoque", _situacao_do_estoque, ("zerado", "abaixo", "atencao", "ok")),
            "saldo": _c("Saldo", "Estoque", _saldo, "numero", somar=True, agrupavel=False),
            "estoque_minimo": _da_ia("consumiveis", "estoque_minimo", "Estoque", agrupavel=False),
            "ultima_entrada": _c("Última entrada", "Estoque", lambda c: c.fontes["estoque"].c.entrada, "data"),
            "ultima_saida": _c("Última saída", "Estoque", lambda c: c.fontes["estoque"].c.saida, "data"),
            "consumo": _c("Consumo por mês", "Consumo e compra", _consumo_mensal, "numero", agrupavel=False),
            "dura": _c("Dura até acabar", "Consumo e compra", _dura, "numero", unidade="dias", agrupavel=False),
            "comprar": _c("Comprar", "Consumo e compra", _comprar, "numero", somar=True, agrupavel=False),
            "preco": _da_ia("consumiveis", "preco", "Consumo e compra", unidade="R$", agrupavel=False),
            "valor_estoque": _c("Valor em estoque", "Consumo e compra", lambda c: case((_saldo(c) > 0, _saldo(c) * Produto.preco_unitario)),
                                "numero", unidade="R$", somar=True, agrupavel=False),
            "valor_compra": _c("Valor da compra", "Consumo e compra", lambda c: _comprar(c) * Produto.preco_unitario,
                               "numero", unidade="R$", somar=True, agrupavel=False),
        }, ("nome", "categoria", "saldo", "estoque_minimo", "status", "consumo", "comprar"), "nome", geral=True),
    "paginas": Assunto(
        "Páginas impressas", "historico", "por impressora e período", "ativos", "leitura", "leituras",
        lambda c, _u: CATALOGO_IA["leituras_contador"].montar(c), {
            "lido_em": _da_ia("leituras_contador", "lido_em", "Leitura"),
            "paginas": _da_ia("leituras_contador", "paginas_impressas", "Leitura", rotulo="Páginas impressas", somar=True, agrupavel=False),
            "contador": _da_ia("leituras_contador", "contador", "Leitura", agrupavel=False),
            "colorida": _c("Colorida", "Leitura", func.coalesce(AtivoImpressora.colorida, False), "sim_nao"),
            **_equipamento(menos=("com_quem",)),
        }, ("lido_em", "patrimonio", "modelo", "departamento", "contador", "paginas"), "lido_em", dominio="impressora"),
    "contagens": Assunto(
        "Contagens", "contagens", "lidos, fora do lugar", "contagens", "contagem", "contagens", _montar_sessoes_de_contagem, {
            "nome": _da_ia("contagens", "nome", "Contagem", agrupavel=False), "status": _da_ia("contagens", "status", "Contagem", rotulo="Situação"),
            "sala": _c("Sala", "Contagem", _nome_vinculado(Localizacao, Contagem.localizacao_id)),
            "categoria": _c("Categoria", "Contagem", _nome_vinculado(Categoria, Contagem.categoria_id)),
            "inventario": _op("Inventário", "Contagem", Contagem.dominio, tuple(INVENTARIOS)), "planta": _da_ia("contagens", "planta", "Contagem"),
            "observacoes": _c("Observações", "Contagem", Contagem.observacoes, agrupavel=False),
            "esperados": _c("Esperados", "Resultado", _esperados, "numero", somar=True, agrupavel=False),
            "conferidos": _c("Encontrados", "Resultado", _conferidos, "numero", somar=True, agrupavel=False),
            "faltam": _c("Faltaram", "Resultado", lambda c: case((_esperados(c) > _conferidos(c), _esperados(c) - _conferidos(c)), else_=0),
                         "numero", somar=True, agrupavel=False),
            "percentual": _c("Encontrados (%)", "Resultado", lambda c: case((_esperados(c) > 0, func.round(_conferidos(c) * 100.0 / _esperados(c)))),
                             "numero", unidade="%", agrupavel=False),
            "fora_do_lugar": _c("Fora do lugar", "Resultado", _da_leitura("fora"), "numero", somar=True, agrupavel=False),
            "sem_cadastro": _c("Sem cadastro", "Resultado", _da_leitura("sem_cadastro"), "numero", somar=True, agrupavel=False),
            "baixados": _da_ia("contagens", "baixados", "Resultado", somar=True, agrupavel=False),
            "aberta_por": _da_ia("contagens", "aberta_por", "Datas"), "aberta_em": _da_ia("contagens", "aberta_em", "Datas"),
            "agendada_para": _da_ia("contagens", "agendada_para", "Datas"), "finalizada_em": _da_ia("contagens", "finalizada_em", "Datas"),
            "aprovada_por": _pessoa("Aprovada por", "Datas", Contagem.aprovada_por_id), "aprovada_em": _c("Aprovada em", "Datas", Contagem.aprovada_em, "data"),
        }, ("nome", "status", "aberta_em", "esperados", "conferidos", "faltam", "fora_do_lugar", "sem_cadastro"), "aberta_em"),
    "descarte": Assunto(
        "Descarte", "trash", "lotes, motivo, valor", "descarte", "equipamento", "equipamentos", _montar_descarte, {
            "lote": _c("Lote", "Descarte", LoteDescarte.numero),
            "status": _op("Situação", "Descarte", LoteDescarte.status, ("rascunho", "emitido")),
            "motivo": _da_ia("descartes", "motivo", "Descarte"), "destinador": _da_ia("descartes", "destinador", "Descarte", rotulo="Destino"),
            "destinador_cnpj": _c("CNPJ do destino", "Descarte", LoteDescarte.destinador_cnpj),
            "documento_fiscal": _c("Nota fiscal", "Descarte", LoteDescarte.documento_fiscal),
            "numero_ocorrencia": _c("Nº da ocorrência", "Descarte", LoteDescarte.numero_ocorrencia),
            "tratamento": _op("Dados do disco", "Descarte", ItemDescarte.tratamento, ("apagamento", "destruicao", "nao_aplica")),
            "tratado_em": _c("Dados tratados em", "Descarte", ItemDescarte.tratado_em, "data"),
            "peso": _c("Peso (kg)", "Descarte", ItemDescarte.peso_kg, "numero", somar=True, agrupavel=False),
            "valor_contabil": _c("Valor contábil", "Descarte", ItemDescarte.valor_contabil, "numero", unidade="R$", somar=True,
                                 modulo="financeiro", agrupavel=False),
            "criado_por": _pessoa("Lote criado por", "Datas", LoteDescarte.criado_por_id), "criado_em": _da_ia("descartes", "criado_em", "Datas", rotulo="Lote criado em"),
            "emitido_por": _pessoa("Emitido por", "Datas", LoteDescarte.emitido_por_id), "emitido_em": _da_ia("descartes", "emitido_em", "Datas"),
            **_equipamento(),
        }, ("lote", "patrimonio", "modelo", "motivo", "status", "emitido_em", "valor_contabil"), "criado_em"),
    "atividades": Assunto(
        "Atividades da equipe", "kanban", "prazo, responsável, situação", "kanban", "atividade", "atividades", _montar_atividades, {
            "titulo": _da_ia("tarefas", "titulo", "Atividade", rotulo="Atividade", agrupavel=False),
            "status": _op("Situação", "Atividade", lambda c: case(
                (Atividade.concluida_em.isnot(None), "concluida"), (Atividade.prazo < c.agora, "atrasada"),
                (Atividade.progresso > 0, "em_andamento"), else_="nao_iniciada"), ("nao_iniciada", "em_andamento", "atrasada", "concluida")),
            "coluna": _da_ia("tarefas", "coluna", "Atividade"), "prioridade": _da_ia("tarefas", "prioridade", "Atividade"),
            "responsaveis": _da_ia("tarefas", "responsaveis", "Atividade"), "progresso": _da_ia("tarefas", "progresso", "Atividade", unidade="%"),
            "etiquetas": _da_ia("tarefas", "etiquetas", "Atividade"), "aguardando": _da_ia("tarefas", "aguardando", "Atividade"),
            "descricao": _c("Descrição", "Atividade", Atividade.descricao, agrupavel=False),
            "itens": _do_checklist("Itens da lista", "itens"), "itens_feitos": _do_checklist("Itens feitos", "feitos"),
            "planta": _da_ia("tarefas", "planta", "Atividade"),
            "inicio": _c("Início", "Prazo", Atividade.data_inicio, "data"), "prazo": _da_ia("tarefas", "prazo", "Prazo"),
            "concluida_em": _da_ia("tarefas", "concluida_em", "Prazo"),
            "dias_atraso": _c("Dias de atraso", "Prazo", _dias_de_atraso(Atividade.prazo, Atividade.concluida_em.is_(None)),
                              "numero", unidade="dias", agrupavel=False),
            "criada_em": _da_ia("tarefas", "criada_em", "Prazo"), "criada_por": _pessoa("Criada por", "Prazo", Atividade.criado_por_id),
        }, ("titulo", "coluna", "responsaveis", "prioridade", "prazo", "status"), "prazo", crescente=True),
    "termos": Assunto(
        "Termos de entrega", "doc", "assinados e pendentes", "ativos", "termo", "termos", _montar_termos, {
            "pessoa": _da_ia("termos", "pessoa", "Termo"),
            "status": _op("Situação", "Termo", _situacao_do_termo, (
                "nao_enviado", "enviando", "enviado", "assinando", "aguardando_agente", "codigo_expirado", "expirado", "falha_envio", "assinado", "substituido")),
            "gerado_em": _da_ia("termos", "gerado_em", "Termo"),
            "enviado_em": _c("Enviado em", "Termo", EntregaTermo.created_at, "data"), "enviado_para": _c("Enviado para", "Termo", EntregaTermo.destinatario),
            "enviado_por": _pessoa("Enviado por", "Termo", EntregaTermo.criado_por), "expira_em": _c("Link vale até", "Termo", EntregaTermo.expira_em, "data"),
            "assinado_em": _da_ia("termos", "assinado_em", "Termo"),
            "modelo_termo": _c("Modelo do termo", "Termo", _nome_vinculado(ModeloTermoEntrega, EntregaTermo.modelo_id)),
            **_equipamento(menos=("com_quem",)),
        }, ("pessoa", "patrimonio", "modelo", "gerado_em", "status", "assinado_em"), "gerado_em", reservado=True),
    "agentes": Assunto(
        "Agentes instalados", "wifi", "versão, último contato", "admin", "agente", "agentes",
        lambda c, _u: _por_planta(DispositivoAgente, corporativo=True)(c), {
            "computador": _da_ia("agentes", "computador", "Agente", agrupavel=False), "status": _da_ia("agentes", "estado", "Agente", rotulo="Situação"),
            "versao": _da_ia("agentes", "versao", "Agente", tipo="versao"), "visto_em": _da_ia("agentes", "visto_em", "Agente", rotulo="Último contato"),
            "dias_sem_contato": _c("Dias sem contato", "Agente", lambda c: dias_entre(DispositivoAgente.visto_em, c.agora),
                                   "numero", unidade="dias", agrupavel=False),
            "motivo": _c("Motivo da situação", "Agente", DispositivoAgente.motivo_estado, agrupavel=False),
            "instalado_em": _c("Primeiro contato", "Agente", DispositivoAgente.created_at, "data"),
            "aprovado_em": _c("Aprovado em", "Agente", DispositivoAgente.aprovado_em, "data"),
            "aprovado_por": _pessoa("Aprovado por", "Agente", DispositivoAgente.aprovado_por_id),
            "planta": _da_ia("agentes", "planta", "Agente"),
            "patrimonio": _c("Patrimônio", "Computador", _nome_vinculado(Ativo, DispositivoAgente.ativo_id, "patrimonio"), agrupavel=False),
            "sistema": _da_ia("agentes", "sistema", "Computador"), "fabricante": _c("Marca", "Computador", DispositivoAgente.fabricante),
            "modelo": _c("Modelo", "Computador", DispositivoAgente.modelo),
            "serial": _c("Nº de série", "Computador", DispositivoAgente.serial, agrupavel=False),
            "usuario": _c("Usuário", "Computador", DispositivoAgente.usuario), "ip": _c("IP", "Computador", DispositivoAgente.ip, agrupavel=False),
            "mac": _c("Endereço MAC", "Computador", DispositivoAgente.mac, agrupavel=False),
            "dominio": _c("Domínio de rede", "Computador", DispositivoAgente.dominio), "no_dominio": _da_ia("agentes", "no_dominio", "Computador"),
        }, ("computador", "patrimonio", "status", "versao", "visto_em", "planta"), "visto_em"),
    "chamados": Assunto(
        "Chamados", "chat", "abertos por equipamento", "ativos", "chamado", "chamados",
        lambda c, _u: _com_ativo(c, c.db.query(ChamadoIntegracao.id).select_from(ChamadoIntegracao), ChamadoIntegracao.ativo_id), {
            "referencia": _c("Chamado", "Chamado", ChamadoIntegracao.referencia, agrupavel=False),
            "titulo": _c("Assunto", "Chamado", ChamadoIntegracao.titulo, agrupavel=False),
            "situacao": _c("Situação", "Chamado", ChamadoIntegracao.situacao),
            "registrado_em": _c("Registrado em", "Chamado", ChamadoIntegracao.created_at, "data"),
            "atualizado_em": _c("Atualizado em", "Chamado", ChamadoIntegracao.updated_at, "data"),
            "url": _c("Endereço", "Chamado", ChamadoIntegracao.url, agrupavel=False), **_equipamento(),
        }, ("referencia", "titulo", "situacao", "patrimonio", "modelo", "registrado_em"), "registrado_em", reservado=True),
    "auditoria": Assunto(
        "Auditoria", "shield", "só administradores", "admin", "ação", "ações", _montar_auditoria, {
            "quando": _da_ia("auditoria", "quando", "Ação"), "quem": _c("Quem", "Ação", func.coalesce(Usuario.nome, "Sistema")),
            "acao": _c("Ação", "Ação", _legivel(LogAuditoria.acao, _acoes)), "registro": _c("Registro", "Ação", _legivel(LogAuditoria.entidade, _entidades)),
            "registro_id": _c("Nº do registro", "Ação", LogAuditoria.entidade_id, "numero", agrupavel=False), "ip": _c("IP", "Ação", LogAuditoria.ip),
        }, ("quando", "quem", "acao", "registro", "ip"), "quando", geral=True),
}
