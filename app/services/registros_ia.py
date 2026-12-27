"""Consultas do chat aos demais registros do Nexus.

Cada assunto declara a tabela, o vínculo com a planta, a permissão exigida e os
campos que podem ser lidos. O modelo só escolhe entre esses nomes: a consulta é
montada aqui, sempre de leitura. Senhas, tokens, chaves e segredos não fazem
parte do catálogo.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import Field, model_validator
from sqlalchemy import (
    JSON,
    Float,
    String,
    and_,
    case,
    cast,
    func,
    literal,
    literal_column,
    or_,
    select,
)
from sqlalchemy.orm import Session, aliased

from app.core.permissoes import INVENTARIOS
from app.models import (
    Ativo,
    AtivoImpressora,
    AtivoTI,
    Categoria,
    Contagem,
    ContagemItem,
    Contrato,
    Departamento,
    DispositivoAgente,
    Emprestimo,
    Fornecedor,
    LeituraContador,
    Localizacao,
    LogAuditoria,
    Manutencao,
    Movimentacao,
    Planta,
    Produto,
    ResultadoItem,
    Software,
    SoftwareInstalado,
    StatusContagem,
    SuprimentoImpressora,
    Termo,
    Usuario,
)
from app.models.aviso import AvisoUsuario
from app.models.core import ReporteErro, Transferencia
from app.models.descarte import ItemDescarte, LoteDescarte
from app.models.emprestimo import SituacaoEmprestimo
from app.models.enums import (
    MetricaLicenca,
    PapelUsuario,
    PlataformaSoftware,
    SituacaoLicenca,
    StatusManut,
    TipoContrato,
    TipoLicenca,
    TipoMov,
    TipoSuprimento,
)
from app.models.impressora import EventoMonitorImpressora
from app.models.kanban import Atividade, AtividadeResponsavel, Bucket
from app.models.smartphone import LinhaMovel
from app.models.software import AtribuicaoLicenca, Licenca
from app.models.termo_entrega import EntregaTermo
from app.models.usuario_ativo import UsuarioDoAtivo
from app.services import donos, linhas
from app.services.conhecimento_ia import link_nexus
from app.services.dados_ia import informacoes
from app.services.filtros_ia import (
    EntradaModelo,
    ajustar_operador,
    condicao_data,
    condicao_numero,
    condicao_texto,
    condicao_vazio,
    dias_entre,
    escolher_opcao,
    ler_data,
    ler_numero,
    ler_sim_nao,
    numero_legivel,
    tem_hora,
    valor_legivel,
)
from app.services.inventario_ia import (
    HOSTNAME,
    Filtro,
    departamentos_no_escopo,
    descrever_filtro,
    plantas_catalogadas,
    resolver_cadastro,
    tipo_do_equipamento,
    vinculo_no_escopo,
)
from app.services.niveis_ia import ROTULOS_CATEGORIA, ler_niveis


@dataclass(frozen=True)
class Contexto:
    db: Session
    planta_id: int | None
    dominios: tuple[str, ...]
    usuario_id: int
    agora: datetime
    fontes: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Campo:
    rotulo: str
    expressao: Callable
    tipo: Literal["texto", "opcao", "numero", "data", "sim_nao"] = "texto"
    opcoes: tuple[str, ...] = ()
    # Saldo de consumível não é separado por planta e depende do módulo de movimentações.
    consolidado: bool = False
    # Telefone: a coluna só com dígitos, para achar o número escrito de qualquer jeito.
    digitos: Any = None


@dataclass(frozen=True)
class Assunto:
    rotulo: str
    descricao: str
    modulo: str
    montar: Callable
    campos: dict[str, Campo]
    exibir: tuple[str, ...]
    ordem: str
    # Conta o que a pessoa espera contar. Vazio conta os registros.
    contar: Callable | None = None
    unidade: str = "registros"
    tela: str | None = None
    # Oculto para quem consulta uma planta que não é a sua, como na tela de Ativos.
    reservado: bool = False
    so_consolidado: bool = False
    # Inventário que a conta precisa ver.
    dominio: str | None = None
    crescente: bool = False


def _t(rotulo, expressao, **opcoes):
    return Campo(rotulo, expressao if callable(expressao) and not hasattr(expressao, "type") else lambda c: expressao, **opcoes)


def _n(rotulo, expressao, **opcoes):
    return _t(rotulo, expressao, tipo="numero", **opcoes)


def _d(rotulo, expressao, **opcoes):
    return _t(rotulo, expressao, tipo="data", **opcoes)


def _s(rotulo, expressao, **opcoes):
    return _t(rotulo, expressao, tipo="sim_nao", **opcoes)


def _o(rotulo, expressao, valores, **opcoes):
    return _t(rotulo, expressao, tipo="opcao", opcoes=tuple(str(getattr(v, "value", v)) for v in valores), **opcoes)


def _nome_vinculado(modelo, chave, coluna="nome"):
    outro = aliased(modelo)
    return select(getattr(outro, coluna)).where(outro.id == chave).correlate_except(outro).scalar_subquery()


_CAMPOS_ATIVO = {
    "patrimonio": _t("Patrimônio", Ativo.patrimonio), "hostname": _t("Hostname", HOSTNAME),
    "numero_serie": _t("Número de série", Ativo.numero_serie),
    "marca": _t("Marca", Ativo.marca), "modelo": _t("Modelo", Ativo.modelo),
    "tipo_equipamento": _t("Tipo", lambda c: tipo_do_equipamento()),
    "categoria": _t("Categoria", Categoria.nome),
    "planta": _t("Planta", Planta.nome), "departamento": _t("Departamento", Departamento.nome),
}


def _com_ativo(c: Contexto, consulta, chave, *, opcional: bool = False):
    """Une o registro ao equipamento, na planta e nos inventários da conta."""
    vinculo = and_(Ativo.id == chave, Ativo.deleted_at.is_(None))
    consulta = consulta.outerjoin(Ativo, vinculo) if opcional else consulta.join(Ativo, vinculo)
    consulta = (consulta.outerjoin(Planta, and_(Planta.id == Ativo.planta_id, Planta.deleted_at.is_(None)))
                .outerjoin(Departamento, vinculo_no_escopo(Departamento, Ativo.departamento_id))
                .outerjoin(Categoria, vinculo_no_escopo(Categoria, Ativo.categoria_id))
                .outerjoin(AtivoTI, AtivoTI.ativo_id == Ativo.id)
                .outerjoin(AtivoImpressora, AtivoImpressora.ativo_id == Ativo.id))
    if not opcional:
        consulta = consulta.filter(Ativo.dominio.in_(c.dominios))
        if c.planta_id is not None:
            consulta = consulta.filter(Ativo.planta_id == c.planta_id)
    return consulta


def _registros(modelo, chave_ativo):
    def montar(c: Contexto):
        consulta = _com_ativo(c, c.db.query(modelo.id).select_from(modelo), chave_ativo)
        return consulta.filter(modelo.deleted_at.is_(None)) if hasattr(modelo, "deleted_at") else consulta
    return montar


def _por_planta(modelo, *, corporativo: bool = False):
    """Cadastros que pertencem direto a uma planta."""
    def montar(c: Contexto):
        consulta = c.db.query(modelo.id).select_from(modelo).outerjoin(
            Planta, and_(Planta.id == modelo.planta_id, Planta.deleted_at.is_(None)))
        if hasattr(modelo, "deleted_at"):
            consulta = consulta.filter(modelo.deleted_at.is_(None))
        if c.planta_id is not None:
            da_planta = modelo.planta_id == c.planta_id
            consulta = consulta.filter(or_(da_planta, modelo.planta_id.is_(None)) if corporativo else da_planta)
        return consulta
    return montar


def _ativos_do_cadastro(chave, id_):
    """Quantidade de equipamentos ligados a um cadastro, no escopo da conta."""
    def expressao(c: Contexto):
        total = select(func.count(Ativo.id)).where(chave == id_, Ativo.deleted_at.is_(None), Ativo.dominio.in_(c.dominios))
        if c.planta_id is not None:
            total = total.where(Ativo.planta_id == c.planta_id)
        return total.correlate_except(Ativo).scalar_subquery()
    return expressao


def _tabela_json(c: Contexto, linhas: list[dict]):
    """Linhas calculadas em Python lidas pelo banco como uma tabela."""
    texto = literal(json.dumps(linhas, ensure_ascii=False), String)
    if c.db.get_bind().dialect.name == "postgresql":
        return func.json_array_elements(cast(texto, JSON)).table_valued("value")
    return func.json_each(texto).table_valued("value")


# --- Montagens que precisam de mais do que um vínculo simples -----------------

def _montar_instalados(c: Contexto):
    consulta = _registros(SoftwareInstalado, SoftwareInstalado.ativo_id)(c)
    return consulta.outerjoin(Software, vinculo_no_escopo(Software, SoftwareInstalado.software_id))


def _montar_niveis(c: Contexto):
    c.fontes["nivel"] = nivel = _tabela_json(c, [
        {**n, "categoria": ROTULOS_CATEGORIA[n["categoria"]].lower()} for n in ler_niveis(c.db, c.planta_id, c.dominios)])
    return _com_ativo(c, c.db.query(nivel.c.value).select_from(nivel), cast(_nivel("ativo_id")(c), Float))


def _nivel(chave: str, tipo=String):
    def expressao(c: Contexto):
        valor = c.fontes["nivel"].c.value.op("->>")(literal_column(f"'{chave}'"))
        return cast(valor, tipo)
    return expressao


def _montar_leituras(c: Contexto):
    anterior = func.lag(LeituraContador.contador).over(
        partition_by=LeituraContador.ativo_id, order_by=(LeituraContador.data_leitura, LeituraContador.id))
    c.fontes["leitura"] = leitura = select(
        LeituraContador.id, LeituraContador.ativo_id, LeituraContador.contador, LeituraContador.data_leitura,
        # Contador menor que o anterior é troca de placa ou de equipamento, não impressão.
        case((LeituraContador.contador >= anterior, LeituraContador.contador - anterior)).label("paginas"),
    ).where(LeituraContador.deleted_at.is_(None)).subquery("leitura")
    return _com_ativo(c, c.db.query(leitura.c.id).select_from(leitura), leitura.c.ativo_id)


def _montar_movimentos(c: Contexto):
    consulta = _com_ativo(c, c.db.query(Movimentacao.id).select_from(Movimentacao), Movimentacao.ativo_id, opcional=True)
    consulta = consulta.outerjoin(Produto, and_(Produto.id == Movimentacao.produto_id, Produto.deleted_at.is_(None))).filter(
        Movimentacao.deleted_at.is_(None), or_(Ativo.dominio.in_(c.dominios), Produto.dominio.in_(c.dominios)))
    # Consumível não tem planta: aparece só na visão de todas as plantas.
    return consulta if c.planta_id is None else consulta.filter(Ativo.planta_id == c.planta_id)


def _montar_transferencias(c: Contexto):
    ativo = and_(Ativo.id == Transferencia.ativo_id, Ativo.deleted_at.is_(None), Ativo.dominio.in_(c.dominios))
    consulta = c.db.query(Transferencia.id).select_from(Transferencia).join(Ativo, ativo).outerjoin(
        AtivoTI, AtivoTI.ativo_id == Ativo.id).outerjoin(AtivoImpressora, AtivoImpressora.ativo_id == Ativo.id).outerjoin(
        Categoria, vinculo_no_escopo(Categoria, Ativo.categoria_id)).filter(Transferencia.deleted_at.is_(None))
    if c.planta_id is not None:
        consulta = consulta.filter(or_(Transferencia.planta_origem_id == c.planta_id, Transferencia.planta_destino_id == c.planta_id))
    return consulta


def _montar_contagens(c: Contexto):
    return _por_planta(Contagem)(c).filter(or_(Contagem.dominio.is_(None), Contagem.dominio.in_(c.dominios)))


def _montar_itens_contagem(c: Contexto):
    consulta = _com_ativo(c, c.db.query(ContagemItem.id).select_from(ContagemItem), ContagemItem.ativo_id, opcional=True).join(
        Contagem, Contagem.id == ContagemItem.contagem_id).filter(
        ContagemItem.deleted_at.is_(None), Contagem.deleted_at.is_(None),
        or_(Contagem.dominio.is_(None), Contagem.dominio.in_(c.dominios)),
        or_(Ativo.id.is_(None), Ativo.dominio.in_(c.dominios)))
    return consulta if c.planta_id is None else consulta.filter(Contagem.planta_id == c.planta_id)


def _montar_licencas(c: Contexto):
    return _por_planta(Licenca, corporativo=True)(c).join(
        Software, and_(Software.id == Licenca.software_id, Software.deleted_at.is_(None)))


def _montar_linhas(c: Contexto):
    """As linhas da tela de Linhas: a que está num aparelho acompanha a planta dele."""
    planta = func.coalesce(Ativo.planta_id, LinhaMovel.planta_id)
    consulta = (c.db.query(LinhaMovel.id).select_from(LinhaMovel).outerjoin(Ativo, linhas.NO_APARELHO)
                .outerjoin(Planta, and_(Planta.id == planta, Planta.deleted_at.is_(None)))
                .outerjoin(Departamento, and_(vinculo_no_escopo(Departamento, Ativo.departamento_id), linhas.EM_USO))
                .filter(LinhaMovel.deleted_at.is_(None)))
    return consulta if c.planta_id is None else consulta.filter(planta == c.planta_id)


def _montar_tarefas(c: Contexto):
    consulta = c.db.query(Atividade.id).select_from(Atividade).join(Bucket, Bucket.id == Atividade.bucket_id).outerjoin(
        Planta, Planta.id == Bucket.planta_id).filter(
        Atividade.deleted_at.is_(None), Atividade.arquivada_em.is_(None), Bucket.deleted_at.is_(None), Bucket.arquivado_em.is_(None))
    return consulta if c.planta_id is None else consulta.filter(Bucket.planta_id == c.planta_id)


def _montar_plantas(c: Contexto):
    consulta = c.db.query(Planta.id).select_from(Planta).filter(Planta.deleted_at.is_(None))
    return consulta if c.planta_id is None else consulta.filter(Planta.id == c.planta_id)


def _montar_produtos(c: Contexto):
    return c.db.query(Produto.id).select_from(Produto).filter(Produto.deleted_at.is_(None), Produto.dominio.in_(c.dominios))


def _montar_auditoria(c: Contexto):
    return c.db.query(LogAuditoria.id).select_from(LogAuditoria)


def _montar_avisos(c: Contexto):
    return c.db.query(AvisoUsuario.id).select_from(AvisoUsuario).filter(AvisoUsuario.usuario_id == c.usuario_id)


_USO_LICENCA = select(func.count(AtribuicaoLicenca.id)).where(
    AtribuicaoLicenca.licenca_id == Licenca.id, AtribuicaoLicenca.deleted_at.is_(None),
).correlate(Licenca).scalar_subquery()
_SALDO = select(func.coalesce(func.sum(case(
    (Movimentacao.tipo == TipoMov.ENTRADA, Movimentacao.quantidade),
    (Movimentacao.tipo == TipoMov.SAIDA, -Movimentacao.quantidade), else_=0)), 0)).where(
    Movimentacao.produto_id == Produto.id, Movimentacao.deleted_at.is_(None),
).correlate(Produto).scalar_subquery()
_RESPONSAVEIS = select(func.aggregate_strings(Usuario.nome, ", ")).join(
    AtividadeResponsavel, AtividadeResponsavel.usuario_id == Usuario.id).where(
    AtividadeResponsavel.atividade_id == Atividade.id, AtividadeResponsavel.deleted_at.is_(None),
).correlate(Atividade).scalar_subquery()
_CONTRATO_ATIVOS = _ativos_do_cadastro(Ativo.contrato_id, Contrato.id)
_NUMERO_DA_LINHA = case(
    (func.length(LinhaMovel.numero).in_((10, 11)), literal("(") + func.substr(LinhaMovel.numero, 1, 2) + ") "
     + func.substr(LinhaMovel.numero, 3, func.length(LinhaMovel.numero) - 6) + "-" + func.substr(LinhaMovel.numero, func.length(LinhaMovel.numero) - 3, 4)),
    else_=literal("+") + LinhaMovel.numero)
_ABERTAS = (StatusManut.ABERTA, StatusManut.EM_ANDAMENTO)
_ITENS_DESCARTE = select(func.count(ItemDescarte.id)).where(
    ItemDescarte.lote_id == LoteDescarte.id, ItemDescarte.deleted_at.is_(None)).correlate(LoteDescarte).scalar_subquery()
_PESO_DESCARTE = select(func.sum(ItemDescarte.peso_kg)).where(
    ItemDescarte.lote_id == LoteDescarte.id, ItemDescarte.deleted_at.is_(None)).correlate(LoteDescarte).scalar_subquery()


ASSUNTOS: dict[str, Assunto] = {
    "softwares_instalados": Assunto(
        "Programas instalados", "programas coletados nos computadores: versões mais usadas, programas proibidos, ranking", "software",
        _montar_instalados, {
            "programa": _t("Programa", SoftwareInstalado.nome), "versao": _t("Versão", SoftwareInstalado.versao),
            "fabricante": _t("Fabricante", SoftwareInstalado.fabricante),
            "coletado_em": _d("Coletado em", SoftwareInstalado.coletado_em),
            "proibido": _s("Proibido", func.coalesce(Software.proibido, False)),
            "obrigatorio": _s("Obrigatório", func.coalesce(Software.obrigatorio, False)), **_CAMPOS_ATIVO,
        }, ("programa", "versao", "hostname", "planta"), "programa",
        contar=lambda c: func.count(func.distinct(SoftwareInstalado.ativo_id)), unidade="equipamentos", tela="software", crescente=True),
    "niveis_toner": Assunto(
        "Níveis de toner e tinta", "nível atual (%) de cada toner, tinta ou peça de cada impressora", "monitor",
        _montar_niveis, {
            "percentual": _n("Nível (%)", _nivel("percentual", Float)), "suprimento": _t("Suprimento", _nivel("nome")),
            "tipo_suprimento": _o("Tipo de suprimento", _nivel("categoria"), (r.lower() for r in ROTULOS_CATEGORIA.values())),
            "cor": _o("Cor", _nivel("cor"), ("preto", "ciano", "magenta", "amarelo")), **_CAMPOS_ATIVO,
        }, ("percentual", "suprimento", "modelo", "planta", "departamento"), "percentual",
        unidade="suprimentos", tela="monitor", crescente=True),
    "leituras_contador": Assunto(
        "Páginas impressas", "leituras do contador. Para páginas impressas em um período, some paginas_impressas filtrando lido_em", "ativos",
        _montar_leituras, {
            "contador": _n("Contador", lambda c: c.fontes["leitura"].c.contador),
            "paginas_impressas": _n("Páginas impressas desde a leitura anterior", lambda c: c.fontes["leitura"].c.paginas),
            "lido_em": _d("Lido em", lambda c: c.fontes["leitura"].c.data_leitura), **_CAMPOS_ATIVO,
        }, ("contador", "paginas_impressas", "lido_em", "planta"), "lido_em", unidade="leituras", tela="monitor"),
    "eventos_impressoras": Assunto(
        "Eventos do monitor", "histórico de alertas e quedas de comunicação das impressoras", "monitor",
        lambda c: _com_ativo(c, c.db.query(EventoMonitorImpressora.id).select_from(EventoMonitorImpressora), EventoMonitorImpressora.ativo_id)
        .filter(EventoMonitorImpressora.tipo != "amostra"), {
            "evento": _o("Evento", EventoMonitorImpressora.tipo, ("comunicacao", "alerta_aberto", "alerta_resolvido", "aumento_detectado")),
            "momento": _d("Momento", EventoMonitorImpressora.momento), **_CAMPOS_ATIVO,
        }, ("evento", "momento", "modelo", "planta"), "momento", unidade="eventos", tela="monitor"),
    "cartuchos_cadastrados": Assunto(
        "Suprimentos cadastrados", "cartuchos e toners guardados em estoque para cada impressora", "ativos",
        _registros(SuprimentoImpressora, SuprimentoImpressora.ativo_id), {
            "tipo_suprimento": _o("Tipo de suprimento", cast(SuprimentoImpressora.tipo, String), TipoSuprimento),
            "suprimento": _t("Suprimento", SuprimentoImpressora.modelo), "cor": _t("Cor", SuprimentoImpressora.cor),
            "estoque": _n("Estoque", SuprimentoImpressora.estoque_atual), "estoque_minimo": _n("Estoque mínimo", SuprimentoImpressora.estoque_minimo),
            "abaixo_do_minimo": _s("Abaixo do mínimo", SuprimentoImpressora.estoque_atual < SuprimentoImpressora.estoque_minimo), **_CAMPOS_ATIVO,
        }, ("suprimento", "cor", "estoque", "estoque_minimo", "planta"), "estoque", unidade="suprimentos", crescente=True),
    "manutencoes": Assunto(
        "Manutenções", "ordens de manutenção, custos, técnicos e prazos", "manutencoes",
        _registros(Manutencao, Manutencao.ativo_id), {
            "ordem": _n("Ordem", Manutencao.id), "status": _o("Status", cast(Manutencao.status, String), StatusManut),
            "em_aberto": _s("Em aberto", Manutencao.status.in_(_ABERTAS)), "descricao": _t("Descrição", Manutencao.descricao),
            "fornecedor": _t("Fornecedor", _nome_vinculado(Fornecedor, Manutencao.fornecedor_id)), "tecnico": _t("Técnico", Manutencao.tecnico),
            "custo": _n("Custo (R$)", Manutencao.custo), "orcamento": _n("Orçamento (R$)", Manutencao.orcamento),
            "orcamento_status": _o("Situação do orçamento", Manutencao.orcamento_status, ("pendente", "aprovado", "recusado")),
            "em_garantia": _s("Em garantia", func.coalesce(Manutencao.em_garantia, False)),
            "aberta_em": _d("Aberta em", Manutencao.data_abertura), "concluida_em": _d("Concluída em", Manutencao.data_conclusao),
            "dias": _n("Dias em manutenção", lambda c: dias_entre(Manutencao.data_abertura, func.coalesce(Manutencao.data_conclusao, c.agora))),
            **_CAMPOS_ATIVO,
        }, ("ordem", "status", "descricao", "fornecedor", "aberta_em", "planta"), "aberta_em", unidade="ordens", tela="manutencoes"),
    "emprestimos": Assunto(
        "Empréstimos", "reservas, retiradas, devoluções e atrasos", "emprestimos",
        lambda c: _registros(Emprestimo, Emprestimo.ativo_id)(c) if c.planta_id is None else
        _registros(Emprestimo, Emprestimo.ativo_id)(c).filter(Emprestimo.planta_id == c.planta_id), {
            "situacao": _o("Situação", cast(Emprestimo.situacao, String), SituacaoEmprestimo),
            "pessoa": _t("Pessoa", func.coalesce(_nome_vinculado(Usuario, Emprestimo.usuario_id), Emprestimo.retirado_por_nome)),
            "finalidade": _t("Finalidade", Emprestimo.finalidade),
            "atrasado": _s("Atrasado", lambda c: and_(Emprestimo.situacao == SituacaoEmprestimo.RETIRADO,
                                                     func.coalesce(Emprestimo.devolucao_prevista < c.agora, False))),
            "tem_avaria": _s("Com avaria", Emprestimo.tem_avaria), "reservado_em": _d("Reservado em", Emprestimo.reservado_em),
            "retirado_em": _d("Retirado em", Emprestimo.retirado_em), "devolucao_prevista": _d("Devolução prevista", Emprestimo.devolucao_prevista),
            "devolvido_em": _d("Devolvido em", Emprestimo.devolvido_em), **_CAMPOS_ATIVO,
        }, ("situacao", "pessoa", "retirado_em", "devolucao_prevista", "planta"), "reservado_em", unidade="empréstimos", tela="emprestimos"),
    "movimentacoes": Assunto(
        "Movimentações", "entradas, saídas, atribuições, devoluções e baixas de equipamentos e consumíveis", "movimentacoes",
        _montar_movimentos, {
            "tipo": _o("Movimento", cast(Movimentacao.tipo, String), TipoMov), "quantidade": _n("Quantidade", Movimentacao.quantidade),
            "data": _d("Data", Movimentacao.data_mov), "consumivel": _t("Consumível", Produto.nome), "sku": _t("SKU", Produto.sku),
            "destinatario": _t("Destinatário", _nome_vinculado(Usuario, Movimentacao.destino_usuario_id)),
            "registrado_por": _t("Registrado por", _nome_vinculado(Usuario, Movimentacao.usuario_id)),
            "origem": _t("Origem", _nome_vinculado(Localizacao, Movimentacao.origem_localizacao_id)),
            "destino": _t("Destino", _nome_vinculado(Localizacao, Movimentacao.destino_localizacao_id)),
            "observacoes": _t("Observações", Movimentacao.observacoes), **_CAMPOS_ATIVO,
        }, ("tipo", "data", "consumivel", "quantidade", "destinatario", "planta"), "data", unidade="movimentações", tela="movimentacoes"),
    "transferencias": Assunto(
        "Transferências entre plantas", "envio de equipamentos de uma planta para outra", "movimentacoes",
        _montar_transferencias, {
            "status": _o("Status", Transferencia.status, ("aguardando_destino", "aguardando_admin", "aprovada", "transferida_direta",
                                                        "em_transito", "recebida", "recusada", "cancelada")),
            "planta_origem": _t("Origem", _nome_vinculado(Planta, Transferencia.planta_origem_id)),
            "planta_destino": _t("Destino", _nome_vinculado(Planta, Transferencia.planta_destino_id)),
            "motivo": _t("Motivo", Transferencia.motivo), "solicitado_por": _t("Solicitado por", _nome_vinculado(Usuario, Transferencia.solicitado_por_id)),
            "solicitada_em": _d("Solicitada em", Transferencia.created_at), "enviada_em": _d("Enviada em", Transferencia.enviado_em),
            "recebida_em": _d("Recebida em", Transferencia.recebido_em),
            "com_avaria": _s("Com avaria", Transferencia.avaria.isnot(None)),
            **{k: v for k, v in _CAMPOS_ATIVO.items() if k not in {"planta", "departamento"}},
        }, ("status", "planta_origem", "planta_destino", "solicitada_em"), "solicitada_em", unidade="transferências", tela="movimentacoes"),
    "contratos": Assunto(
        "Contratos", "contratos de locação, comodato e compra, valores e vencimentos", "contratos",
        _por_planta(Contrato), {
            "numero": _t("Número", Contrato.numero), "tipo": _o("Tipo", cast(Contrato.tipo, String), TipoContrato),
            "fornecedor": _t("Fornecedor", _nome_vinculado(Fornecedor, Contrato.fornecedor_id)), "inicio": _d("Início", Contrato.inicio),
            "fim": _d("Fim", Contrato.fim), "valor_mensal": _n("Valor mensal (R$)", Contrato.valor_mensal),
            "valor_total": _n("Valor total (R$)", Contrato.valor_total), "dia_vencimento": _n("Dia do vencimento", Contrato.dia_vencimento),
            "vigente": _s("Vigente", lambda c: and_(Contrato.inicio <= c.agora.date(), or_(Contrato.fim.is_(None), Contrato.fim >= c.agora.date()))),
            "equipamentos": _n("Equipamentos", _CONTRATO_ATIVOS), "planta": _t("Planta", Planta.nome),
        }, ("numero", "tipo", "fornecedor", "fim", "valor_mensal", "equipamentos"), "fim", unidade="contratos", tela="contratos", crescente=True),
    "licencas": Assunto(
        "Licenças", "licenças compradas, em uso, livres e a vencer", "software", _montar_licencas, {
            "programa": _t("Programa", Software.nome), "fabricante": _t("Fabricante", Software.fabricante),
            "tipo": _o("Tipo", cast(Licenca.tipo, String), TipoLicenca), "situacao": _o("Situação", cast(Licenca.situacao, String), SituacaoLicenca),
            "metrica": _o("Contada por", cast(Licenca.metrica, String), MetricaLicenca), "compradas": _n("Compradas", Licenca.seats),
            "em_uso": _n("Em uso", _USO_LICENCA), "livres": _n("Livres", Licenca.seats - _USO_LICENCA), "validade": _d("Validade", Licenca.validade),
            "valor": _n("Valor (R$)", Licenca.valor), "valor_mensal": _n("Valor mensal (R$)", Licenca.valor_mensal),
            "comprada_em": _d("Comprada em", Licenca.data_compra), "numero_pedido": _t("Pedido", Licenca.numero_pedido),
            "fornecedor": _t("Fornecedor", _nome_vinculado(Fornecedor, Licenca.fornecedor_id)), "planta": _t("Planta", Planta.nome),
        }, ("programa", "tipo", "situacao", "compradas", "em_uso", "livres", "validade"), "programa", unidade="licenças", tela="software", crescente=True),
    "linhas": Assunto(
        "Linhas de celular", "números e chips da empresa, operadora, custo por mês, aparelho e quem usa; sem_uso é paga sem ninguém usando", "ativos",
        _montar_linhas, {
            "numero": _t("Número", _NUMERO_DA_LINHA, digitos=LinhaMovel.numero), "operadora": _t("Operadora", LinhaMovel.operadora),
            "plano": _t("Plano", LinhaMovel.plano), "chip_final": _t("Final do chip", LinhaMovel.chip_final),
            "valor_mensal": _n("Valor por mês (R$)", LinhaMovel.valor_mensal),
            "situacao": _o("Situação", case((linhas.EM_USO, "em_uso"), else_="sem_uso"), ("em_uso", "sem_uso")),
            "desde": _d("Desde", LinhaMovel.desde), "aparelho": _t("Aparelho", func.coalesce(Ativo.patrimonio, Ativo.numero_serie)),
            "modelo": _t("Modelo", Ativo.modelo),
            "com_quem": _t("Com quem está", case((linhas.EM_USO, func.coalesce(_nome_vinculado(Usuario, Ativo.emprestado_para_id), donos.RESPONSAVEL, Ativo.ultimo_usuario)))),
            "departamento": _t("Departamento", Departamento.nome), "planta": _t("Planta", Planta.nome),
        }, ("numero", "operadora", "valor_mensal", "situacao", "aparelho", "com_quem"), "numero", unidade="linhas", tela="linhas",
        reservado=True, dominio="smartphone", crescente=True),
    "catalogo_programas": Assunto(
        "Catálogo de programas", "programas cadastrados pela TI, homologados, obrigatórios e proibidos", "software",
        _por_planta(Software, corporativo=True), {
            "programa": _t("Programa", Software.nome), "fabricante": _t("Fabricante", Software.fabricante), "versao": _t("Versão", Software.versao),
            "categoria": _t("Categoria", Software.categoria), "plataforma": _o("Plataforma", cast(Software.plataforma, String), PlataformaSoftware),
            "obrigatorio": _s("Obrigatório", Software.obrigatorio), "proibido": _s("Proibido", Software.proibido), "planta": _t("Planta", Planta.nome),
        }, ("programa", "fabricante", "categoria", "obrigatorio", "proibido"), "programa", unidade="programas", tela="software", crescente=True),
    "consumiveis": Assunto(
        "Consumíveis em estoque", "itens de consumo do catálogo, preço, saldo e estoque mínimo", "produtos", _montar_produtos, {
            "sku": _t("SKU", Produto.sku), "consumivel": _t("Consumível", Produto.nome),
            "inventario": _o("Inventário", cast(Produto.dominio, String), tuple(INVENTARIOS)),
            "categoria": _t("Categoria", _nome_vinculado(Categoria, Produto.categoria_id)),
            "fornecedor": _t("Fornecedor", _nome_vinculado(Fornecedor, Produto.fornecedor_id)), "saldo": _n("Saldo", _SALDO, consolidado=True),
            "estoque_minimo": _n("Estoque mínimo", Produto.estoque_minimo), "abaixo_do_minimo": _s("Abaixo do mínimo", _SALDO < Produto.estoque_minimo, consolidado=True),
            "preco": _n("Preço unitário (R$)", Produto.preco_unitario), "valor_em_estoque": _n("Valor em estoque (R$)", _SALDO * Produto.preco_unitario, consolidado=True),
        }, ("consumivel", "sku", "saldo", "estoque_minimo", "preco"), "consumivel", unidade="consumíveis", tela="produtos", crescente=True),
    "contagens": Assunto(
        "Contagens de inventário", "sessões de contagem, situação e andamento", "contagens", _montar_contagens, {
            "nome": _t("Contagem", Contagem.nome), "status": _o("Status", cast(Contagem.status, String), StatusContagem),
            "aberta_em": _d("Aberta em", Contagem.aberta_em), "finalizada_em": _d("Finalizada em", Contagem.finalizada_em),
            "agendada_para": _d("Agendada para", Contagem.agendada_para), "esperados": _n("Esperados", Contagem.esperados_final),
            "conferidos": _n("Conferidos", Contagem.conferidos_final), "baixados": _n("Baixados", Contagem.baixados),
            "aberta_por": _t("Aberta por", _nome_vinculado(Usuario, Contagem.aberta_por_id)), "planta": _t("Planta", Planta.nome),
        }, ("nome", "status", "aberta_em", "esperados", "conferidos", "planta"), "aberta_em", unidade="contagens", tela="contagens"),
    "itens_contados": Assunto(
        "Itens lidos nas contagens", "equipamentos lidos em cada contagem e divergências", "contagens", _montar_itens_contagem, {
            "contagem": _t("Contagem", Contagem.nome), "resultado": _o("Resultado", cast(ContagemItem.resultado, String), ResultadoItem),
            "lido_em": _d("Lido em", ContagemItem.lido_em), "lido_por": _t("Lido por", _nome_vinculado(Usuario, ContagemItem.lido_por_id)),
            **_CAMPOS_ATIVO,
        }, ("contagem", "resultado", "lido_em", "lido_por"), "lido_em", unidade="itens", tela="contagens"),
    "descartes": Assunto(
        "Lotes de descarte", "lotes de descarte, destinador, peso e certificado", "descarte", _por_planta(LoteDescarte), {
            "numero": _t("Lote", LoteDescarte.numero), "status": _o("Status", LoteDescarte.status, ("rascunho", "emitido", "cancelado")),
            "motivo": _o("Motivo", LoteDescarte.motivo, ("sucata", "doacao", "venda", "perda", "devolucao")),
            "destinador": _t("Destinador", LoteDescarte.destinador_nome), "equipamentos": _n("Equipamentos", _ITENS_DESCARTE),
            "peso_kg": _n("Peso (kg)", _PESO_DESCARTE), "emitido_em": _d("Emitido em", LoteDescarte.emitido_em),
            "criado_em": _d("Criado em", LoteDescarte.created_at), "planta": _t("Planta", Planta.nome),
        }, ("numero", "status", "motivo", "destinador", "equipamentos", "emitido_em"), "criado_em", unidade="lotes", tela="descarte"),
    "tarefas": Assunto(
        "Atividades da equipe", "tarefas do Kanban, responsáveis, prazos e atrasos", "kanban", _montar_tarefas, {
            "titulo": _t("Tarefa", Atividade.titulo), "coluna": _t("Coluna", Bucket.nome),
            "prioridade": _o("Prioridade", Atividade.prioridade, ("baixa", "normal", "alta", "urgente")),
            "responsaveis": _t("Responsáveis", _RESPONSAVEIS), "prazo": _d("Prazo", Atividade.prazo),
            "concluida": _s("Concluída", Atividade.concluida_em.isnot(None)), "concluida_em": _d("Concluída em", Atividade.concluida_em),
            "atrasada": _s("Atrasada", lambda c: and_(Atividade.concluida_em.is_(None), func.coalesce(Atividade.prazo < c.agora, False))),
            "progresso": _n("Progresso (%)", Atividade.progresso), "etiquetas": _t("Etiquetas", Atividade.etiquetas),
            "aguardando": _t("Aguardando", Atividade.aguardando), "criada_em": _d("Criada em", Atividade.created_at),
            "planta": _t("Planta", Planta.nome),
        }, ("titulo", "coluna", "prioridade", "responsaveis", "prazo", "progresso"), "prazo", unidade="tarefas", tela="kanban", crescente=True),
    "pessoas_dos_equipamentos": Assunto(
        "Quem usa cada equipamento", "pessoas que fizeram login em cada computador", "ativos",
        _registros(UsuarioDoAtivo, UsuarioDoAtivo.ativo_id), {
            "pessoa": _t("Pessoa", UsuarioDoAtivo.nome), "ultimo_login": _d("Último login", UsuarioDoAtivo.ultimo_login),
            "primeira_vez": _d("Primeiro login", UsuarioDoAtivo.primeira_vez), **_CAMPOS_ATIVO,
        }, ("pessoa", "ultimo_login", "hostname", "planta"), "ultimo_login", reservado=True),
    "termos": Assunto(
        "Termos de entrega", "termos de responsabilidade e assinaturas", "ativos",
        lambda c: _registros(Termo, Termo.ativo_id)(c).outerjoin(EntregaTermo, EntregaTermo.id == (
            select(func.max(EntregaTermo.id)).where(EntregaTermo.termo_id == Termo.id).correlate(Termo).scalar_subquery())), {
            "pessoa": _t("Pessoa", _nome_vinculado(Usuario, Termo.usuario_id)), "gerado_em": _d("Gerado em", Termo.data_assinatura),
            "assinatura": _t("Assinatura", EntregaTermo.estado), "assinado_em": _d("Assinado em", EntregaTermo.assinado_em), **_CAMPOS_ATIVO,
        }, ("pessoa", "gerado_em", "assinatura", "assinado_em"), "gerado_em", unidade="termos", reservado=True),
    "departamentos": Assunto(
        "Departamentos", "departamentos cadastrados, gestor e centro de custo", "ativos",
        lambda c: _por_planta(Departamento)(c).filter(Departamento.arquivado_em.is_(None)), {
            "nome": _t("Departamento", Departamento.nome), "sigla": _t("Sigla", Departamento.sigla),
            "centro_custo": _t("Centro de custo", Departamento.centro_custo), "gestor": _t("Gestor", _nome_vinculado(Usuario, Departamento.gestor_id)),
            "equipamentos": _n("Equipamentos", _ativos_do_cadastro(Ativo.departamento_id, Departamento.id)), "planta": _t("Planta", Planta.nome),
        }, ("nome", "sigla", "gestor", "equipamentos", "planta"), "nome", unidade="departamentos", tela="cadastros", crescente=True),
    "localizacoes": Assunto(
        "Localizações", "salas e locais cadastrados", "ativos", _por_planta(Localizacao), {
            "nome": _t("Local", Localizacao.nome), "andar": _t("Andar", Localizacao.andar),
            "setor": _t("Departamento", _nome_vinculado(Departamento, Localizacao.departamento_id)),
            "equipamentos": _n("Equipamentos", _ativos_do_cadastro(Ativo.localizacao_id, Localizacao.id)), "planta": _t("Planta", Planta.nome),
        }, ("nome", "andar", "setor", "equipamentos", "planta"), "nome", unidade="locais", tela="cadastros", crescente=True),
    "categorias": Assunto(
        "Categorias", "categorias de equipamento cadastradas", "ativos", _por_planta(Categoria), {
            "nome": _t("Categoria", Categoria.nome), "equipamentos": _n("Equipamentos", _ativos_do_cadastro(Ativo.categoria_id, Categoria.id)),
            "planta": _t("Planta", Planta.nome),
        }, ("nome", "equipamentos", "planta"), "nome", unidade="categorias", tela="cadastros", crescente=True),
    "fornecedores": Assunto(
        "Fornecedores", "fornecedores e contatos", "ativos", _por_planta(Fornecedor), {
            "nome": _t("Fornecedor", Fornecedor.nome), "cnpj": _t("CNPJ", Fornecedor.cnpj), "contato": _t("Contato", Fornecedor.contato),
            "telefone": _t("Telefone", Fornecedor.telefone), "email": _t("E-mail", Fornecedor.email),
            "equipamentos": _n("Equipamentos", _ativos_do_cadastro(Ativo.fornecedor_id, Fornecedor.id)), "planta": _t("Planta", Planta.nome),
        }, ("nome", "contato", "telefone", "email", "equipamentos"), "nome", unidade="fornecedores", tela="cadastros", crescente=True),
    "plantas": Assunto(
        "Plantas", "unidades da empresa", "ativos", _montar_plantas, {
            "nome": _t("Planta", Planta.nome), "sigla": _t("Sigla", Planta.sigla), "cidade": _t("Cidade", Planta.cidade), "uf": _t("UF", Planta.uf),
            "ativa": _s("Ativa", Planta.ativa), "equipamentos": _n("Equipamentos", _ativos_do_cadastro(Ativo.planta_id, Planta.id)),
        }, ("nome", "sigla", "cidade", "uf", "equipamentos"), "nome", unidade="plantas", crescente=True),
    "usuarios": Assunto(
        "Usuários do Nexus", "contas do sistema, perfil, último acesso e verificação em duas etapas", "admin", _por_planta(Usuario), {
            "nome": _t("Nome", Usuario.nome), "email": _t("E-mail", Usuario.email), "login_rede": _t("Login de rede", Usuario.login_ad),
            "perfil": _o("Perfil", cast(Usuario.papel, String), PapelUsuario), "origem": _t("Origem", Usuario.origem),
            "conta_ativa": _s("Conta ativa", Usuario.ativo), "mfa": _s("Verificação em duas etapas", Usuario.mfa_ativo),
            "ultimo_acesso": _d("Último acesso", Usuario.ultimo_acesso_em), "criado_em": _d("Criado em", Usuario.created_at),
            "setor": _t("Departamento", _nome_vinculado(Departamento, Usuario.departamento_id)), "planta": _t("Planta", Planta.nome),
        }, ("nome", "perfil", "conta_ativa", "mfa", "ultimo_acesso", "planta"), "nome", unidade="usuários", tela="admin_usuarios", crescente=True),
    "agentes": Assunto(
        "Agentes instalados", "computadores com o agente Nexus, versão e última comunicação", "admin", _por_planta(DispositivoAgente), {
            "computador": _t("Computador", DispositivoAgente.hostname),
            "estado": _o("Estado", DispositivoAgente.estado, ("pendente", "aprovado", "recusado", "revogado", "suspenso", "substituido")),
            "versao": _t("Versão do agente", DispositivoAgente.versao_agente), "sistema": _t("Sistema", DispositivoAgente.so),
            "visto_em": _d("Última comunicação", DispositivoAgente.visto_em), "no_dominio": _s("No domínio", DispositivoAgente.no_dominio),
            "planta": _t("Planta", Planta.nome),
        }, ("computador", "estado", "versao", "visto_em", "planta"), "visto_em", unidade="agentes", tela="admin_agente"),
    "auditoria": Assunto(
        "Auditoria", "quem criou, alterou ou excluiu registros e quando", "admin", _montar_auditoria, {
            "acao": _t("Ação", LogAuditoria.acao), "registro": _t("Registro", LogAuditoria.entidade),
            "quem": _t("Quem", _nome_vinculado(Usuario, LogAuditoria.usuario_id)), "quando": _d("Quando", LogAuditoria.created_at),
        }, ("quando", "quem", "acao", "registro"), "quando", unidade="ações", tela="admin_auditoria", so_consolidado=True),
    "erros_reportados": Assunto(
        "Erros reportados", "problemas enviados pelos usuários", "admin", _por_planta(ReporteErro), {
            "titulo": _t("Título", ReporteErro.titulo), "status": _t("Status", ReporteErro.status), "tela": _t("Tela", ReporteErro.tela),
            "quem": _t("Quem", _nome_vinculado(Usuario, ReporteErro.usuario_id)), "enviado_em": _d("Enviado em", ReporteErro.created_at),
            "planta": _t("Planta", Planta.nome),
        }, ("titulo", "status", "tela", "quem", "enviado_em"), "enviado_em", unidade="reportes", tela="reporte"),
    "meus_avisos": Assunto(
        "Meus avisos", "notificações da própria pessoa", "ativos", _montar_avisos, {
            "titulo": _t("Aviso", AvisoUsuario.titulo), "nivel": _t("Nível", AvisoUsuario.nivel), "detalhe": _t("Detalhe", AvisoUsuario.detalhe),
            "lido": _s("Lido", AvisoUsuario.lido_em.isnot(None)), "resolvido": _s("Resolvido", AvisoUsuario.resolvido_em.isnot(None)),
            "criado_em": _d("Criado em", AvisoUsuario.criado_em),
        }, ("titulo", "nivel", "criado_em"), "criado_em", unidade="avisos", tela="avisos"),
}


# --- Pedido do modelo ---------------------------------------------------------

class FiltroRegistro(EntradaModelo):
    campo: str = Field(max_length=40)
    operador: Literal[
        "igual", "diferente", "contém", "começa_com", "vazio", "preenchido",
        "desde", "antes_de", "ate", "depois_de", "no_minimo", "no_maximo", "maior_que", "menor_que",
    ] = "igual"
    valor: str | None = Field(default=None, max_length=120)


class ConsultaRegistros(EntradaModelo):
    assunto: Literal[tuple(ASSUNTOS)]
    operacao: Literal["contar", "listar", "somar", "media", "maior", "menor", "contar_distintos"] = "listar"
    medida: str | None = Field(default=None, max_length=40, description="Campo usado em somar, media, maior, menor ou contar_distintos.")
    filtros: list[FiltroRegistro] = Field(default_factory=list, max_length=8)
    agrupar_por: list[str] = Field(default_factory=list, max_length=2, description="Vale para todas as operações, menos listar.")
    ordenar_por: str | None = Field(default=None, max_length=40)
    ordem: Literal["maior", "menor"] = "maior"
    limite: int = Field(default=20, ge=1, le=30)

    @model_validator(mode="after")
    def validar_campos(self) -> ConsultaRegistros:
        campos = ASSUNTOS[self.assunto].campos
        citados = [f.campo for f in self.filtros] + self.agrupar_por + [c for c in (self.medida, self.ordenar_por) if c]
        errados = [campo for campo in dict.fromkeys(citados) if campo not in campos]
        if errados:
            raise ValueError(f"{', '.join(errados)} não existe em {self.assunto}. Campos: {', '.join(campos)}.")
        if self.operacao == "listar" and self.agrupar_por:
            self.operacao = "contar"
        if self.operacao not in {"contar", "listar"}:
            if not self.medida:
                raise ValueError("Informe em medida o campo do cálculo.")
            if self.operacao != "contar_distintos" and campos[self.medida].tipo != "numero":
                numeros = [nome for nome, campo in campos.items() if campo.tipo == "numero"]
                raise ValueError(f"{self.medida} não é numérico. Use: {', '.join(numeros) or 'contar'}.")
        self.agrupar_por = list(dict.fromkeys(self.agrupar_por))
        for filtro in self.filtros:
            _validar_filtro(filtro, campos[filtro.campo])
        return self


def _validar_filtro(filtro: FiltroRegistro, campo: Campo) -> None:
    filtro.operador = ajustar_operador(filtro.operador, campo.tipo)
    if filtro.operador in {"vazio", "preenchido"}:
        return
    if not filtro.valor:
        raise ValueError(f"Informe um valor para {filtro.campo}.")
    if campo.tipo == "opcao":
        escolher_opcao(filtro.valor, campo.opcoes)
    elif campo.tipo in {"numero", "data", "sim_nao"}:
        {"numero": ler_numero, "data": ler_data, "sim_nao": ler_sim_nao}[campo.tipo](filtro.valor)


def assuntos_permitidos(modulos: frozenset[str], *, reservados: bool = True, dominios: tuple[str, ...] | None = None) -> dict[str, Assunto]:
    return {nome: a for nome, a in ASSUNTOS.items()
            if a.modulo in modulos and (reservados or not a.reservado) and (dominios is None or a.dominio is None or a.dominio in dominios)}


def descrever_catalogo(modulos: frozenset[str], *, reservados: bool = True, dominios: tuple[str, ...] | None = None) -> str:
    """Texto curto com os assuntos e campos que a conta pode consultar."""
    comuns = ", ".join(_CAMPOS_ATIVO)
    linhas = [f"[equipamento] = {comuns}"]
    for nome, assunto in assuntos_permitidos(modulos, reservados=reservados, dominios=dominios).items():
        partes = []
        for campo, dados in assunto.campos.items():
            if campo in _CAMPOS_ATIVO and assunto.campos[campo] is _CAMPOS_ATIVO[campo]:
                continue
            detalhe = "|".join(dados.opcoes) if dados.opcoes else {"numero": "n", "data": "data", "sim_nao": "sim/não"}.get(dados.tipo, "")
            partes.append(f"{campo}({detalhe})" if detalhe else campo)
        if any(assunto.campos.get(c) is v for c, v in _CAMPOS_ATIVO.items()):
            partes.append("[equipamento]" if "planta" in assunto.campos else "[equipamento] sem planta e departamento")
        linhas.append(f"- {nome}: {assunto.descricao}. Campos: {', '.join(partes)}")
    return "\n".join(linhas)


# --- Execução -----------------------------------------------------------------

_TITULO_CALCULO = {"somar": "Soma de", "media": "Média de", "maior": "Maior valor de", "menor": "Menor valor de"}
_AGREGADAS = {"somar": func.sum, "media": func.avg, "maior": func.max, "menor": func.min}


def _condicao(c: Contexto, filtro: FiltroRegistro, campo: Campo, *, aproximar: bool):
    coluna, operador, valor = campo.expressao(c), filtro.operador, filtro.valor
    if operador in {"vazio", "preenchido"}:
        vazio = condicao_vazio(coluna, texto=campo.tipo in {"texto", "opcao"})
        return vazio if operador == "vazio" else ~vazio
    if campo.tipo == "numero":
        return condicao_numero(coluna, operador, valor)
    if campo.tipo == "data":
        return condicao_data(coluna, operador, valor, com_hora=tem_hora(coluna))
    if campo.tipo == "sim_nao":
        esperado = ler_sim_nao(valor) is (operador != "diferente")
        return coluna if esperado else ~coluna
    if campo.tipo == "opcao":
        condicao = coluna.in_(escolher_opcao(valor, campo.opcoes))
        return or_(coluna.is_(None), ~condicao) if operador == "diferente" else condicao
    if filtro.campo == "tipo_equipamento" and operador in {"igual", "contém"}:
        tipo = valor.casefold().rstrip("s")
        if tipo in {"computador", "computadore", "pc", "maquina", "máquina"}:
            return coluna.in_(("computador", "desktop", "notebook", "raspberry"))
        if tipo in {"ativo", "equipamento"}:
            return coluna.isnot(None)
        return condicao_texto(coluna, "contém", tipo)
    if campo.digitos is not None and (numero := linhas.numero_da_busca(valor)):
        coluna, valor = campo.digitos, numero
    return condicao_texto(coluna, "contém" if aproximar and operador == "igual" else operador, valor)


def consultar_registros(db: Session, consulta: ConsultaRegistros, planta_id: int | None, dominios: tuple[str, ...],
                        modulos: frozenset[str], usuario_id: int, *, reservados: bool = True, completo: bool = False) -> dict:
    assunto = ASSUNTOS[consulta.assunto]
    exigidos = {assunto.modulo}
    if not exigidos <= modulos or (assunto.reservado and not reservados) or (assunto.dominio and assunto.dominio not in dominios):
        return informacoes(f"Sua conta não tem acesso a {assunto.rotulo}.")
    links = [link_nexus(assunto.tela)] if assunto.tela else []
    if assunto.so_consolidado and planta_id is not None:
        return informacoes(f"{assunto.rotulo} não é separado por planta. Selecione todas as plantas no topo para consultar.",
                           links=links, modulos=exigidos)
    citados = {f.campo for f in consulta.filtros} | set(consulta.agrupar_por) | {consulta.medida, consulta.ordenar_por}
    ve_saldo = planta_id is None and "movimentacoes" in modulos
    if any(assunto.campos[nome].consolidado for nome in citados - {None}):
        if not ve_saldo:
            return informacoes("O saldo de consumíveis só está disponível na visão de todas as plantas, com acesso a Transferências.",
                               links=links, modulos=exigidos)
        exigidos.add("movimentacoes")
    c = Contexto(db, planta_id, dominios, usuario_id, datetime.now(timezone.utc))
    base = assunto.montar(c)
    filtros = []
    for filtro in consulta.filtros:
        # Planta é resolvida pelo cadastro: aceita nome, cidade, sigla e código de localidade.
        if filtro.campo in {"planta", "planta_origem", "planta_destino"} and filtro.operador in {"igual", "contém", "começa_com", "diferente"}:
            pedida = Filtro(campo="planta", operador="igual" if filtro.operador == "diferente" else filtro.operador, valor=filtro.valor)
            plantas = resolver_cadastro(plantas_catalogadas(db, planta_id if filtro.campo == "planta" else None), pedida)
            if not plantas:
                return informacoes(f"Não encontrei a planta “{filtro.valor}” no escopo atual. Confira a planta selecionada no topo.",
                                   links=links, modulos=exigidos)
            coluna = Planta.id if filtro.campo == "planta" else (
                Transferencia.planta_origem_id if filtro.campo == "planta_origem" else Transferencia.planta_destino_id)
            base = base.filter(coluna.notin_(plantas) if filtro.operador == "diferente" else coluna.in_(plantas))
            continue
        if assunto.campos[filtro.campo] is _CAMPOS_ATIVO["departamento"] and filtro.operador in {"igual", "contém"}:
            escopo = {planta_id} if planta_id is not None else None
            encontrados = resolver_cadastro(departamentos_no_escopo(db, escopo), Filtro(
                campo="departamento", operador=filtro.operador, valor=filtro.valor))
            if encontrados:
                base = base.filter(Departamento.id.in_(encontrados))
                continue
        filtros.append(filtro)

    def filtrar(aproximar: bool):
        return base.filter(*(_condicao(c, f, assunto.campos[f.campo], aproximar=aproximar) for f in filtros))

    criterios = [descrever_filtro(assunto.campos[f.campo].rotulo, f.operador, f.valor, data=assunto.campos[f.campo].tipo == "data")
                 for f in consulta.filtros]
    contagem = assunto.contar(c) if assunto.contar else func.count()
    selecao = filtrar(False)
    total = selecao.with_entities(contagem).scalar() or 0
    notas = []
    if not total and any(f.operador == "igual" and assunto.campos[f.campo].tipo == "texto" for f in filtros):
        aproximada = filtrar(True)
        encontrados = aproximada.with_entities(contagem).scalar() or 0
        if encontrados:
            selecao, total = aproximada, encontrados
            notas.append("Não há correspondência exata. O resultado usa os nomes que contêm o que foi pedido.")
    if consulta.assunto == "niveis_toner":
        sem_nivel = base.filter(assunto.campos["percentual"].expressao(c).is_(None)).with_entities(func.count()).scalar()
        if sem_nivel:
            notas.append(f"Suprimentos sem nível informado pela impressora: {sem_nivel}.")

    blocos = []
    contexto = f" Critérios: {' · '.join(criterios)}." if criterios else ""
    if consulta.operacao == "listar":
        campos = dict.fromkeys(nome for nome in assunto.exibir if ve_saldo or not assunto.campos[nome].consolidado)
        if any(assunto.campos[nome].consolidado for nome in campos):
            exigidos.add("movimentacoes")
        campos.update(dict.fromkeys(f.campo for f in consulta.filtros))
        if consulta.ordenar_por:
            campos[consulta.ordenar_por] = None
        nomes = list(campos)
        ordem_campo = consulta.ordenar_por or assunto.ordem
        coluna = assunto.campos[ordem_campo].expressao(c)
        crescente = consulta.ordem == "menor" if consulta.ordenar_por else assunto.crescente
        if consulta.ordenar_por:
            selecao = selecao.filter(coluna.isnot(None))
        identificacao = [Ativo.patrimonio, HOSTNAME, Ativo.numero_serie] if "patrimonio" in assunto.campos else []
        linhas = selecao.with_entities(*(assunto.campos[n].expressao(c).label(n) for n in nomes),
                                       *(i.label(f"_id{k}") for k, i in enumerate(identificacao))).order_by(
            coluna.is_(None), coluna.asc() if crescente else coluna.desc())
        linhas = linhas.all() if completo else linhas.limit(consulta.limite).all()
        for linha in linhas:
            nome_equipamento = next((v for v in linha[len(nomes):] if v), None)
            dados = [[assunto.campos[n].rotulo, _mostrar(assunto.campos[n], v)] for n, v in zip(nomes, linha) if v not in (None, "")]
            titulo = str(nome_equipamento) if nome_equipamento else str(dados.pop(0)[1]) if dados else assunto.rotulo
            blocos.append({"titulo": titulo, "linhas": dados})
        resumo = _frase_total(total, assunto) + contexto
        if total and len(linhas) < total and not assunto.contar:
            resumo += f" Mostrando {len(linhas)}. O CSV traz todos."
    else:
        medida = assunto.campos[consulta.medida].expressao(c) if consulta.medida else None
        if consulta.operacao == "contar":
            valor = contagem
        elif consulta.operacao == "contar_distintos":
            valor = func.count(func.distinct(medida))
        else:
            valor = _AGREGADAS[consulta.operacao](medida)
        calculado = selecao.with_entities(valor).scalar()
        rotulo = assunto.campos[consulta.medida].rotulo if consulta.medida else ""
        if consulta.operacao == "contar":
            resumo = _frase_total(total, assunto) + contexto
        elif consulta.operacao == "contar_distintos":
            resumo = f"{rotulo}: {numero_legivel(calculado)} valores diferentes.{contexto}"
        else:
            resumo = f"{_TITULO_CALCULO[consulta.operacao]} {rotulo}: {numero_legivel(calculado)}.{contexto}"
        if consulta.agrupar_por:
            grupos = [assunto.campos[nome].expressao(c).label(f"g{i}") for i, nome in enumerate(consulta.agrupar_por)]
            fonte = selecao.with_entities(*grupos, (medida if medida is not None else literal(1)).label("medida"),
                                          *([SoftwareInstalado.ativo_id.label("maquina")] if assunto.contar else [])).subquery()
            chaves = [fonte.c[f"g{i}"] for i in range(len(grupos))]
            if consulta.operacao == "contar":
                por_grupo = func.count(func.distinct(fonte.c.maquina)) if assunto.contar else func.count()
            elif consulta.operacao == "contar_distintos":
                por_grupo = func.count(func.distinct(fonte.c.medida))
            else:
                por_grupo = _AGREGADAS[consulta.operacao](fonte.c.medida)
            agrupada = db.query(*chaves, por_grupo).group_by(*chaves).order_by(
                por_grupo.is_(None), por_grupo.asc() if consulta.ordem == "menor" else por_grupo.desc(), *chaves)
            linhas = agrupada.all() if completo else agrupada.limit(consulta.limite + 1).all()
            exibidas = linhas if completo else linhas[:consulta.limite]
            titulo = " e ".join(assunto.campos[nome].rotulo.lower() for nome in consulta.agrupar_por)
            if exibidas:
                blocos.append({"titulo": f"Por {titulo}", "resumivel": True, "linhas": [
                    [" · ".join(str(_mostrar(assunto.campos[nome], v)) if v not in (None, "") else "Sem cadastro"
                                for nome, v in zip(consulta.agrupar_por, linha)), numero_legivel(linha[-1])] for linha in exibidas]})
            if len(linhas) > len(exibidas):
                notas.append("Mostrando os primeiros grupos. O CSV traz todos.")
    return informacoes(" ".join([resumo, *notas]), blocos=blocos, links=links, modulos=exigidos)


def _frase_total(total: int, assunto: Assunto) -> str:
    quantidade = numero_legivel(total, 0)
    if assunto.contar:
        return f"{assunto.rotulo}: {quantidade} {assunto.unidade if total != 1 else 'equipamento'}."
    return f"{assunto.rotulo}: {quantidade} {assunto.unidade if total != 1 else 'registro'}."


def _mostrar(campo: Campo, valor):
    if campo.tipo == "numero":
        return numero_legivel(valor)
    if campo.tipo == "sim_nao":
        return "Sim" if valor else "Não"
    if campo.tipo == "opcao":
        if campo.rotulo == "Inventário":
            return INVENTARIOS.get(str(valor), str(valor))
        return str(valor).replace("_", " ")
    return valor_legivel(valor)
