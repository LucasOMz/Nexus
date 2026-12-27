"""Blocos montados por quem usa: assunto, condições, conta, divisão e desenho.

Reaproveita o catálogo de consultas de `registros_ia` (só leitura, sem senhas,
chaves nem segredos), mas não depende da IA: aqui quem escolhe é a pessoa, nos
campos da tela. Os nomes de assuntos e campos para a tela ficam no frontend.
"""
from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import Float, String, and_, case, cast, func, literal, or_, select
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.sql.functions import FunctionElement

from app.core.permissoes import INVENTARIOS, eh_admin, permissoes_efetivas, so_dados_basicos
from app.models import (
    Ativo,
    AtivoImpressora,
    AtivoTI,
    Categoria,
    ContagemItem,
    Departamento,
    Fornecedor,
    Localizacao,
    Manutencao,
    Planta,
    Usuario,
)
from app.models.emprestimo import Emprestimo, SituacaoEmprestimo
from app.models.enums import FormaAquisicao, StatusAtivo, StatusManut
from app.services import donos
from app.services.filtros_ia import (
    FUSO_INVENTARIO,
    condicao_texto,
    condicao_vazio,
    dias_entre,
    inicio_do_dia,
    tem_hora,
)
from app.services.inventario_ia import vinculo_no_escopo
from app.services.registros_ia import (
    ASSUNTOS as CATALOGO,
)
from app.services.registros_ia import (
    Assunto,
    Campo,
    Contexto,
    _d,
    _n,
    _nome_vinculado,
    _o,
    _t,
)

FUSO = ZoneInfo(FUSO_INVENTARIO)
MAXIMO_DE_ITENS = 100
MAXIMO_DE_VALORES = 200
Nome = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,40}$")]


# ---------------------------------------------------------------------------
# Funções que mudam de um banco para o outro
# ---------------------------------------------------------------------------
class mes_da_data(FunctionElement):
    """AAAA-MM de uma data sem hora."""

    type = String()
    inherit_cache = True


class mes_do_instante(FunctionElement):
    """AAAA-MM de um instante, no horário de Brasília."""

    type = String()
    inherit_cache = True


class numero_do_inventario(FunctionElement):
    """Um número dentro do inventário do agente: (texto, bloco, chave)."""

    type = Float()
    inherit_cache = True


@compiles(mes_da_data)
def _mes_data(e, c, **kw):
    return f"strftime('%Y-%m', {c.process(e.clauses, **kw)})"


@compiles(mes_da_data, "postgresql")
def _mes_data_pg(e, c, **kw):
    return f"to_char({c.process(e.clauses, **kw)}, 'YYYY-MM')"


@compiles(mes_do_instante)
def _mes_instante(e, c, **kw):
    return f"strftime('%Y-%m', {c.process(e.clauses, **kw)}, '-3 hours')"


@compiles(mes_do_instante, "postgresql")
def _mes_instante_pg(e, c, **kw):
    return f"to_char(timezone('{FUSO_INVENTARIO}', {c.process(e.clauses, **kw)}), 'YYYY-MM')"


def _partes_do_inventario(e, c, **kw):
    coluna, caminho = e.clauses
    return c.process(coluna, **kw), *caminho.value.split(".")


@compiles(numero_do_inventario)
def _inventario(e, c, **kw):
    coluna, bloco, chave = _partes_do_inventario(e, c, **kw)
    return f"(CASE WHEN json_valid({coluna}) THEN json_extract({coluna}, '$.{bloco}.{chave}') END)"


@compiles(numero_do_inventario, "postgresql")
def _inventario_pg(e, c, **kw):
    # O texto pode ter sido cortado: lê só o número, sem interpretar o JSON todo.
    coluna, bloco, chave = _partes_do_inventario(e, c, **kw)
    return f"CAST(substring({coluna} from '\"{bloco}\": *[{{][^}}]*\"{chave}\": *([0-9]+[.]?[0-9]*)') AS FLOAT)"


# ---------------------------------------------------------------------------
# Assuntos
# ---------------------------------------------------------------------------
def _montar_equipamentos(c: Contexto):
    consulta = (c.db.query(Ativo.id).select_from(Ativo)
                .outerjoin(Planta, and_(Planta.id == Ativo.planta_id, Planta.deleted_at.is_(None)))
                .outerjoin(Departamento, vinculo_no_escopo(Departamento, Ativo.departamento_id))
                .outerjoin(Categoria, vinculo_no_escopo(Categoria, Ativo.categoria_id))
                .outerjoin(Localizacao, vinculo_no_escopo(Localizacao, Ativo.localizacao_id))
                .outerjoin(AtivoTI, AtivoTI.ativo_id == Ativo.id)
                .outerjoin(AtivoImpressora, AtivoImpressora.ativo_id == Ativo.id)
                .filter(Ativo.deleted_at.is_(None), Ativo.status != StatusAtivo.DESCARTADO, Ativo.dominio.in_(c.dominios)))
    return consulta if c.planta_id is None else consulta.filter(Ativo.planta_id == c.planta_id)


_CONFERIDO = select(func.max(ContagemItem.lido_em)).where(
    ContagemItem.ativo_id == Ativo.id, ContagemItem.deleted_at.is_(None)).correlate(Ativo).scalar_subquery()
_EMPRESTADO_A = select(func.max(Emprestimo.retirado_por_nome)).where(
    Emprestimo.ativo_id == Ativo.id, Emprestimo.deleted_at.is_(None), Emprestimo.situacao == "retirado").correlate(Ativo).scalar_subquery()
_MANUTENCOES = select(func.count(Manutencao.id)).where(
    Manutencao.ativo_id == Ativo.id, Manutencao.deleted_at.is_(None)).correlate(Ativo).scalar_subquery()

_EQUIPAMENTOS = Assunto(
    "Equipamentos", "", "ativos", _montar_equipamentos, {
        "patrimonio": _t("Patrimônio", Ativo.patrimonio), "numero_serie": _t("Número de série", Ativo.numero_serie),
        "inventario": _o("Inventário", cast(Ativo.dominio, String), tuple(INVENTARIOS)),
        "categoria": _t("Categoria", Categoria.nome), "marca": _t("Marca", Ativo.marca), "modelo": _t("Modelo", Ativo.modelo),
        "situacao": _o("Situação", cast(Ativo.status, String), [s for s in StatusAtivo if s != StatusAtivo.DESCARTADO]),
        "planta": _t("Planta", Planta.nome), "departamento": _t("Departamento", Departamento.nome), "local": _t("Local", Localizacao.nome),
        "com_quem": _t("Com quem está", case((Ativo.status.in_(donos.COM_PESSOA), func.coalesce(
            _EMPRESTADO_A, _nome_vinculado(Usuario, Ativo.emprestado_para_id), donos.RESPONSAVEL, Ativo.ultimo_usuario)))),
        "fornecedor": _t("Fornecedor", _nome_vinculado(Fornecedor, Ativo.fornecedor_id)),
        "forma_aquisicao": _o("Forma de aquisição", cast(Ativo.forma_aquisicao, String), FormaAquisicao),
        "aquisicao": _d("Aquisição", Ativo.data_aquisicao), "garantia": _d("Garantia", Ativo.data_garantia),
        "idade_anos": _n("Idade em anos", lambda c: dias_entre(Ativo.data_aquisicao, c.agora) / 365.25),
        "valor": _n("Valor", Ativo.valor), "cadastrado_em": _d("Cadastrado em", Ativo.created_at),
        "conferido_em": _d("Última conferência", _CONFERIDO), "manutencoes": _n("Manutenções", _MANUTENCOES),
        "sistema": _t("Sistema", AtivoTI.so), "memoria_gb": _n("Memória", AtivoTI.ram_gb), "armazenamento_gb": _n("Armazenamento", AtivoTI.armazenamento_gb),
        "disco_uso": _n("Disco usado", numero_do_inventario(AtivoTI.inventario_json, literal("disco_sistema.uso_pct"))),
        "bateria": _n("Saúde da bateria", numero_do_inventario(AtivoTI.inventario_json, literal("bateria.saude_pct"))),
        "comunicou_em": _d("Última comunicação", AtivoTI.inventario_em),
    }, ("categoria", "modelo", "situacao", "com_quem"), "patrimonio", unidade="equipamentos", tela="ativos")

_DO_CATALOGO = ("manutencoes", "emprestimos", "movimentacoes", "transferencias", "niveis_toner", "leituras_contador", "consumiveis",
                "linhas", "licencas", "softwares_instalados", "contratos", "contagens", "descartes")
ASSUNTOS: dict[str, Assunto] = {"equipamentos": _EQUIPAMENTOS, **{nome: CATALOGO[nome] for nome in _DO_CATALOGO}}

# Campos que pedem mais do que o módulo do assunto.
EXIGE = {("equipamentos", "valor"): "financeiro", ("contratos", "valor_mensal"): "financeiro", ("contratos", "valor_total"): "financeiro"}
# Quem só vê os dados básicos não vê pessoas nem valores.
RESERVADOS = {"com_quem", "valor", "pessoa", "destinatario", "observacoes", "custo", "orcamento", "preco", "valor_em_estoque", "valor_mensal"}
# Datas que olham para a frente: o gráfico por mês começa no mês atual.
FUTURAS = {"garantia", "devolucao_prevista", "fim", "validade", "agendada_para"}


# ---------------------------------------------------------------------------
# O que a pessoa montou
# ---------------------------------------------------------------------------
class Condicao(BaseModel):
    model_config = ConfigDict(extra="forbid")

    campo: Nome
    operador: Literal["igual", "diferente", "contem", "maior_que", "menor_que", "proximos", "ultimos", "ha_mais_de", "passou",
                      "este_mes", "este_ano", "sim", "nao", "vazio", "preenchido"]
    valores: list[Annotated[str, StringConstraints(max_length=160)]] = Field(default_factory=list, max_length=20)
    numero: float | None = Field(default=None, ge=-1e12, le=1e12)
    # Junta com a condição de cima: basta uma das duas valer.
    ou: bool = False


class Conta(BaseModel):
    """Minha conta: o campo escolhido com outro campo ou com um número."""

    model_config = ConfigDict(extra="forbid")

    operador: Literal["mais", "menos", "vezes", "dividido"]
    campo: Nome | None = None
    numero: float | None = Field(default=None, ge=-1e12, le=1e12)


class Montagem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assunto: Literal[tuple(ASSUNTOS)]
    condicoes: list[Condicao] = Field(default_factory=list, max_length=8)
    calculo: Literal["contar", "somar", "media", "maior", "menor", "porcentagem"] = "contar"
    medida: Nome | None = None
    conta: Conta | None = None
    separar: list[Nome] = Field(default_factory=list, max_length=2)
    limite: Literal[3, 5, 10, 20, 30] = 10
    ordem: Literal["maior", "menor", "nome"] = "maior"
    # O período é de uma data só; comparar repete a conta no período anterior.
    data: Nome | None = None
    periodo: Literal["mes", "ano", "30_dias", "12_meses"] | None = None
    comparar: Literal["anterior", "ano_passado"] | None = None
    colunas: list[Nome] = Field(default_factory=list, max_length=8)
    # Calendário: o mês à vista (vazio = o atual).
    mes: Annotated[str, StringConstraints(pattern=r"^20\d\d-(0[1-9]|1[0-2])$")] | None = None
    meta: float | None = Field(default=None, gt=0, le=1e12)
    aviso: float | None = Field(default=None, ge=0, le=1e12)
    perigo: float | None = Field(default=None, ge=0, le=1e12)
    sentido: Literal["acima", "abaixo"] = "acima"
    clicar: Literal["ver", "abrir", "nada"] = "ver"

    @model_validator(mode="after")
    def conferir(self) -> Montagem:
        campos = ASSUNTOS[self.assunto].campos
        for nome in self.campos_usados():
            if nome not in campos:
                raise ValueError(f"{nome} não existe em {self.assunto}.")
        if self.calculo in _AGREGADAS and (not self.medida or campos[self.medida].tipo != "numero"):
            raise ValueError("Escolha um campo de número para esta conta.")
        if self.conta and self.conta.campo is None and self.conta.numero is None:
            raise ValueError("Complete a conta com um campo ou um número.")
        if self.conta and self.conta.campo and campos[self.conta.campo].tipo != "numero":
            raise ValueError("A conta só usa campos de número.")
        if self.data and campos[self.data].tipo != "data":
            raise ValueError("O período precisa de um campo de data.")
        if len(set(self.separar)) != len(self.separar):
            raise ValueError("Escolha divisões diferentes.")
        for c in self.condicoes:
            if c.operador not in OPERADORES[campos[c.campo].tipo]:
                raise ValueError(f"{c.operador} não vale para {c.campo}.")
            if c.operador in {"igual", "diferente", "contem"} and campos[c.campo].tipo != "numero" and not c.valores:
                raise ValueError(f"Escolha um valor para {c.campo}.")
            if (c.operador in _COM_NUMERO or campos[c.campo].tipo == "numero" and c.operador in {"igual", "diferente"}) and c.numero is None:
                raise ValueError(f"Informe um número para {c.campo}.")
        return self

    def campos_usados(self) -> set[str]:
        return ({c.campo for c in self.condicoes} | set(self.separar) | set(self.colunas)
                | {n for n in (self.medida, self.data, self.conta and self.conta.campo) if n})


_AGREGADAS = {"somar": func.sum, "media": func.avg, "maior": func.max, "menor": func.min}
_COM_NUMERO = {"maior_que", "menor_que", "proximos", "ultimos", "ha_mais_de"}
OPERADORES = {
    "opcao": ("igual", "diferente", "vazio", "preenchido"),
    "texto": ("igual", "diferente", "contem", "vazio", "preenchido"),
    "numero": ("maior_que", "menor_que", "igual", "diferente", "vazio", "preenchido"),
    "data": ("proximos", "ultimos", "ha_mais_de", "passou", "este_mes", "este_ano", "vazio", "preenchido"),
    "sim_nao": ("sim", "nao"),
}


# ---------------------------------------------------------------------------
# Quem pode montar o quê
# ---------------------------------------------------------------------------
def _modulos(user: Usuario) -> set[str]:
    return set(permissoes_efetivas(user)["modulos"]) | ({"admin"} if eh_admin(user) else set())


def _dominios(user: Usuario) -> tuple[str, ...]:
    return tuple(i for i in INVENTARIOS if eh_admin(user) or i in (permissoes_efetivas(user).get("inventarios") or []))


def _pode_assunto(user: Usuario, nome: str) -> bool:
    a = ASSUNTOS[nome]
    modulos, inventarios = _modulos(user), _dominios(user)
    if a.modulo not in modulos or (a.reservado and so_dados_basicos(user)) or (a.dominio and a.dominio not in inventarios):
        return False
    # Páginas e toner são do monitor de impressoras; programas, dos computadores.
    if nome in ("niveis_toner", "leituras_contador"):
        return "monitor" in modulos and "impressora" in inventarios
    return nome not in ("licencas", "softwares_instalados") or "ti" in inventarios


def _pode_campo(user: Usuario, assunto: str, campo: str) -> bool:
    exige = "movimentacoes" if ASSUNTOS[assunto].campos[campo].consolidado else EXIGE.get((assunto, campo))
    return (exige is None or exige in _modulos(user)) and not (campo in RESERVADOS and so_dados_basicos(user))


def pode_montar(user: Usuario) -> bool:
    return any(_pode_assunto(user, nome) for nome in ASSUNTOS)


def pode(user: Usuario, m: Montagem) -> bool:
    return _pode_assunto(user, m.assunto) and all(_pode_campo(user, m.assunto, c) for c in m.campos_usados())


def catalogo(user: Usuario) -> list[dict]:
    """Os assuntos e campos que a conta pode usar para montar um bloco."""
    return [{
        "assunto": nome, "tela": a.tela, "tem_inventario": nome == "consumiveis" or "patrimonio" in a.campos,
        "colunas": [c for c in a.exibir if _pode_campo(user, nome, c)],
        "campos": [{"campo": c, "tipo": dados.tipo, **({"opcoes": list(dados.opcoes)} if dados.opcoes else {}), **({"futura": True} if c in FUTURAS else {})}
                   for c, dados in a.campos.items() if _pode_campo(user, nome, c)],
    } for nome, a in ASSUNTOS.items() if _pode_assunto(user, nome)]


# ---------------------------------------------------------------------------
# A consulta
# ---------------------------------------------------------------------------
def _contexto(db: Session, user: Usuario, planta_id: int | None, inventario: str | None) -> Contexto:
    dominios = tuple(d for d in _dominios(user) if inventario in (None, d))
    return Contexto(db, planta_id, dominios, user.id, datetime.now(timezone.utc))


# O período geral da tela vale pela data que diz quando a coisa aconteceu.
DATA_DO_ASSUNTO = {"manutencoes": "aberta_em", "emprestimos": "retirado_em", "movimentacoes": "data", "transferencias": "solicitada_em",
                   "leituras_contador": "lido_em", "contagens": "aberta_em", "descartes": "criado_em"}


def do_departamento(nome: str):
    """Equipamentos do departamento. Pelo nome: o mesmo pode existir em várias plantas."""
    return Ativo.departamento_id.in_(select(Departamento.id).where(Departamento.nome == nome, Departamento.deleted_at.is_(None)))


def _tem_departamento(m: Montagem) -> bool:
    # Todo assunto com um destes campos traz o equipamento junto.
    return bool({"departamento", "patrimonio"} & ASSUNTOS[m.assunto].campos.keys())


def aceita(m: Montagem, formato: str | None) -> list[str]:
    """Os filtros gerais da tela que mudam este bloco."""
    com_periodo = formato != "calendario" and (m.periodo and m.data or m.assunto in DATA_DO_ASSUNTO)
    return ["departamento"] * _tem_departamento(m) + ["periodo"] * bool(com_periodo)


def no_periodo(m: Montagem, formato: str | None, periodo: str | None) -> Montagem:
    """A montagem com o período geral no lugar do seu."""
    if not periodo or "periodo" not in aceita(m, formato):
        return m
    proprio = bool(m.periodo and m.data)
    return m.model_copy(update={"periodo": periodo, "data": m.data if proprio else DATA_DO_ASSUNTO[m.assunto], "comparar": m.comparar if proprio else None})


def _hoje(c: Contexto) -> date:
    return c.agora.astimezone(FUSO).date()


def _entre(coluna, de: date | None, ate: date | None):
    """`de` incluído, `ate` não. Coluna com hora vira o começo do dia em Brasília."""
    limite = inicio_do_dia if tem_hora(coluna) else (lambda d: d)
    partes = [coluna >= limite(de)] if de else []
    return and_(coluna.isnot(None), *partes, *([coluna < limite(ate)] if ate else []))


def _condicao(c: Contexto, f: Condicao, campo: Campo):
    coluna, op = campo.expressao(c), f.operador
    if op in ("vazio", "preenchido"):
        vazio = condicao_vazio(coluna, texto=campo.tipo in ("texto", "opcao"))
        return vazio if op == "vazio" else ~vazio
    if op in ("sim", "nao"):
        return coluna if op == "sim" else ~coluna
    if campo.tipo == "data":
        hoje = _hoje(c)
        dias = timedelta(days=min(int(abs(f.numero or 0)), 36500))
        if op == "este_mes":
            return _entre(coluna, hoje.replace(day=1), _soma_meses(hoje.replace(day=1), 1))
        if op == "este_ano":
            return _entre(coluna, date(hoje.year, 1, 1), date(hoje.year + 1, 1, 1))
        return {"proximos": lambda: _entre(coluna, hoje, hoje + dias + timedelta(days=1)),
                "ultimos": lambda: _entre(coluna, hoje - dias, hoje + timedelta(days=1)),
                # Quem nunca teve a data também está "há mais de N dias" sem ela.
                "ha_mais_de": lambda: or_(coluna.is_(None), _entre(coluna, None, hoje - dias)),
                "passou": lambda: _entre(coluna, None, hoje)}[op]()
    if campo.tipo == "numero":
        n = f.numero
        return {"igual": lambda: coluna == n, "diferente": lambda: or_(coluna.is_(None), coluna != n),
                "maior_que": lambda: coluna > n, "menor_que": lambda: coluna < n}[op]()
    if campo.tipo == "opcao":
        dentro = coluna.in_(f.valores)
        return or_(coluna.is_(None), ~dentro) if op == "diferente" else dentro
    if op == "diferente":
        return and_(*(condicao_texto(coluna, "diferente", v) for v in f.valores))
    return or_(*(condicao_texto(coluna, "contém" if op == "contem" else "igual", v) for v in f.valores))


def _filtro(c: Contexto, m: Montagem):
    """Condições ligadas por "ou" formam um grupo com a de cima; os grupos somam-se com "e"."""
    grupos: list[list] = []
    for f in m.condicoes:
        parte = _condicao(c, f, ASSUNTOS[m.assunto].campos[f.campo])
        if f.ou and grupos:
            grupos[-1].append(parte)
        else:
            grupos.append([parte])
    return and_(literal(True), *(or_(*g) for g in grupos))


def _soma_meses(d: date, n: int) -> date:
    total = d.year * 12 + d.month - 1 + n
    ano, mes = divmod(total, 12)
    return date(ano, mes + 1, min(d.day, monthrange(ano, mes + 1)[1]))


def _periodo(m: Montagem, hoje: date, *, antes: bool = False) -> tuple[date, date]:
    """Começo e fim (não incluído). `antes`: o mesmo trecho do período anterior, para a comparação ser justa."""
    fim = hoje + timedelta(days=1)
    de = {"mes": hoje.replace(day=1), "ano": date(hoje.year, 1, 1), "30_dias": hoje - timedelta(days=29),
          "12_meses": _soma_meses(hoje.replace(day=1), -11)}[m.periodo]
    if not antes:
        return de, fim
    if m.comparar == "ano_passado" or m.periodo in ("ano", "12_meses"):
        return _soma_meses(de, -12), _soma_meses(hoje, -12) + timedelta(days=1)
    if m.periodo == "mes":
        return _soma_meses(de, -1), _soma_meses(hoje, -1) + timedelta(days=1)
    return de - timedelta(days=30), de


def _medida(c: Contexto, m: Montagem):
    campos = ASSUNTOS[m.assunto].campos
    valor = campos[m.medida].expressao(c)
    if not m.conta:
        return valor
    outro = campos[m.conta.campo].expressao(c) if m.conta.campo else literal(m.conta.numero, Float)
    a, b = cast(valor, Float), cast(outro, Float)
    return {"mais": lambda: a + b, "menos": lambda: a - b, "vezes": lambda: a * b, "dividido": lambda: a / func.nullif(b, 0)}[m.conta.operador]()


def _chave(c: Contexto, campo: Campo):
    coluna = campo.expressao(c)
    if campo.tipo == "data":
        return (mes_do_instante if tem_hora(coluna) else mes_da_data)(coluna)
    if campo.tipo == "sim_nao":
        return case((coluna, "sim"), else_="nao")
    return func.nullif(func.trim(coluna), "") if campo.tipo == "texto" else coluna


def _numero(v) -> float | int | None:
    if v is None:
        return None
    n = round(float(v), 2)
    return int(n) if n == int(n) else n


def _simples(v):
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=timezone.utc)).isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, Enum):
        return v.value
    return _numero(v) if isinstance(v, (Decimal, float)) else v


class _Consulta:
    def __init__(self, c: Contexto, m: Montagem, departamento: str | None = None) -> None:
        self.c, self.m, self.assunto = c, m, ASSUNTOS[m.assunto]
        self.campos = self.assunto.campos
        self.base = self.assunto.montar(c)
        if departamento and _tem_departamento(m):
            self.base = self.base.filter(do_departamento(departamento))
        self.condicao = _filtro(c, m)

    def _no_periodo(self, consulta, antes: bool = False):
        m = self.m
        if not (m.periodo and m.data):
            return consulta
        return consulta.filter(_entre(self.campos[m.data].expressao(self.c), *_periodo(m, _hoje(self.c), antes=antes)))

    def selecao(self, antes: bool = False):
        return self._no_periodo(self.base.filter(self.condicao), antes)

    def calcular(self, separar: list[str], antes: bool = False) -> list[tuple]:
        """Uma linha por grupo: as chaves e o valor. Sem divisão, uma linha só."""
        m, c = self.m, self.c
        porcentagem = m.calculo == "porcentagem"
        origem = self._no_periodo(self.base, antes) if porcentagem else self.selecao(antes)
        colunas = [_chave(c, self.campos[n]).label(f"g{i}") for i, n in enumerate(separar)]
        medida = (case((self.condicao, 1.0), else_=0.0) if porcentagem
                  else _medida(c, m) if m.calculo in _AGREGADAS else literal(1))
        colunas.append(medida.label("medida"))
        # Programas instalados contam computadores, não instalações.
        por_maquina = self.assunto.contar is not None and m.calculo == "contar"
        if por_maquina:
            colunas.append(Ativo.id.label("maquina"))
        fonte = origem.with_entities(*colunas).subquery()
        if por_maquina:
            valor = func.count(func.distinct(fonte.c.maquina))
        elif porcentagem:
            valor = 100 * func.sum(fonte.c.medida) / func.nullif(func.count(), 0)
        elif m.calculo == "contar":
            valor = func.count()
        else:
            valor = _AGREGADAS[m.calculo](fonte.c.medida)
        chaves = [fonte.c[f"g{i}"] for i in range(len(separar))]
        consulta = c.db.query(*chaves, valor).select_from(fonte)
        return [(*linha[:-1], _numero(linha[-1])) for linha in (consulta.group_by(*chaves) if chaves else consulta).all()]

    def total(self, antes: bool = False) -> float | int | None:
        valor = self.calcular([], antes)[0][0]
        return 0 if valor is None and self.m.calculo in ("contar", "somar") else valor


def _meses(campo: str, m: Montagem, hoje: date, tem: set[str]) -> list[str]:
    """Os meses do eixo, sem pular os que não têm nada."""
    n = {3: 3, 5: 6, 10: 12, 20: 24, 30: 36}[m.limite]
    if m.periodo in ("mes", "30_dias") and campo == m.data:
        return sorted(tem)
    if m.periodo == "ano" and campo == m.data:
        return [f"{hoje.year}-{x:02d}" for x in range(1, hoje.month + 1)]
    inicio = hoje.replace(day=1) if campo in FUTURAS else _soma_meses(hoje.replace(day=1), 1 - n)
    return [f"{_soma_meses(inicio, i):%Y-%m}" for i in range(n)]


def _grupos(q: _Consulta) -> dict:
    m, hoje = q.m, _hoje(q.c)
    soma = m.calculo in ("contar", "somar") and q.assunto.contar is None
    linhas = q.calcular(m.separar)
    antes = {linha[:-1]: linha[-1] for linha in q.calcular(m.separar, True)} if m.comparar and m.periodo and m.data else {}

    def eixo(i: int) -> list:
        campo = m.separar[i]
        totais: dict = {}
        for linha in linhas:
            if linha[-1] is not None:
                totais[linha[i]] = totais.get(linha[i], 0) + linha[-1]
        if q.campos[campo].tipo == "data":
            return _meses(campo, m, hoje, {k for k in totais if k})
        if m.ordem == "nome":
            return sorted(totais, key=lambda k: (k is None, str(k).casefold()))
        return sorted(totais, key=lambda k: (totais[k] if m.ordem == "menor" else -totais[k], k is None, str(k).casefold()))

    eixos = [eixo(i) for i in range(len(m.separar))]
    # A segunda divisão vira cores e colunas: poucas, para dar para distinguir.
    limites = [m.limite, 6]
    visiveis = [e if q.campos[m.separar[i]].tipo == "data" else e[:limites[i]] for i, e in enumerate(eixos)]
    valores = {linha[:-1]: linha[-1] for linha in linhas}
    # O mesmo mês, um ano ou um período antes, não tem a mesma chave: mês não se compara grupo a grupo.
    com_antes = bool(antes) and not any(q.campos[n].tipo == "data" for n in m.separar)
    if len(m.separar) == 2:
        fora = [k for k in valores if k[0] in visiveis[0] and k[1] not in visiveis[1]]
        saida = {"linhas": visiveis[0], "colunas": visiveis[1],
                 "valores": [[valores.get((a, b), 0 if soma else None) for b in visiveis[1]] for a in visiveis[0]]}
        if fora and soma:
            saida["outros"] = [sum(valores[k] or 0 for k in fora if k[0] == a) for a in visiveis[0]]
        return {**saida, "escondidos": len(eixos[0]) - len(visiveis[0])}
    grupos = [{"chave": k, "valor": valores.get((k,), 0 if soma else None), **({"antes": antes.get((k,), 0 if soma else None)} if com_antes else {})} for k in visiveis[0]]
    resto = eixos[0][len(visiveis[0]):] if q.campos[m.separar[0]].tipo != "data" else []
    return {"grupos": grupos, "escondidos": len(resto), "resto": sum(valores[(k,)] or 0 for k in resto) if soma else None}


def _identificacao(q: _Consulta) -> list:
    if "patrimonio" not in q.campos or q.m.assunto == "softwares_instalados":
        return []
    return [Ativo.id, Ativo.dominio, func.coalesce(Ativo.patrimonio, Ativo.numero_serie)]


def _acao(q: _Consulta) -> list:
    """O registro que a lista pode resolver ali mesmo (vazio quando já foi) e com quem está."""
    if q.m.assunto == "manutencoes":
        parada = and_(Manutencao.status.in_((StatusManut.ABERTA, StatusManut.EM_ANDAMENTO)), func.coalesce(Manutencao.orcamento_status, "") != "pendente")
        return [case((parada, Manutencao.id)), literal(None, String)]
    if q.m.assunto == "emprestimos":
        return [case((Emprestimo.situacao == SituacaoEmprestimo.RETIRADO, Emprestimo.id)), q.campos["pessoa"].expressao(q.c)]
    return []


def _itens(q: _Consulta, colunas: list[str], consulta=None, limite: int = MAXIMO_DE_ITENS) -> dict:
    consulta = q.selecao() if consulta is None else consulta
    identificacao = [*_identificacao(q), *_acao(q)]
    ordem = q.m.medida or q.m.data or q.assunto.ordem
    if ordem not in q.campos:
        ordem = colunas[0]
    coluna = q.campos[ordem].expressao(q.c)
    # Pela data que vence primeiro ou pelo maior valor; o resto, em ordem de nome.
    crescente = q.m.ordem == "menor" or ordem in FUTURAS or q.campos[ordem].tipo in ("texto", "opcao")
    total = consulta.with_entities(func.count()).scalar() or 0
    linhas = consulta.with_entities(*(i.label(f"i{n}") for n, i in enumerate(identificacao)), *(q.campos[n].expressao(q.c).label(n) for n in colunas)).order_by(
        coluna.is_(None), coluna.asc() if crescente else coluna.desc()).limit(limite)
    itens = []
    for linha in linhas:
        n = len(identificacao)
        item = {"valores": {nome: _simples(v) for nome, v in zip(colunas, linha[n:], strict=True)}}
        if identificacao and linha[0] is not None:
            item |= {"ativo_id": linha[0], "dominio": _simples(linha[1]), "codigo": linha[2]}
            if n > 3 and linha[3] is not None:
                item |= {"registro": linha[3], "pessoa": linha[4]}
        itens.append(item)
    return {"itens": itens, "quantos": total, "colunas": colunas}


def _so_no_geral(m: Montagem, planta_id: int | None) -> bool:
    """O saldo de consumível não é separado por planta."""
    return planta_id is not None and any(ASSUNTOS[m.assunto].campos[n].consolidado for n in m.campos_usados())


def _colunas(user: Usuario, m: Montagem, planta_id: int | None) -> list[str]:
    a = ASSUNTOS[m.assunto]
    # O patrimônio já é o nome da linha.
    return [n for n in (m.colunas or a.exibir) if _pode_campo(user, m.assunto, n) and not (planta_id is not None and a.campos[n].consolidado)
            and (n != "patrimonio" or m.assunto == "softwares_instalados")] or [a.ordem]


def _calendario(q: _Consulta, colunas: list[str]) -> dict:
    hoje = _hoje(q.c)
    data = q.m.data or next((n for n, campo in q.campos.items() if campo.tipo == "data"), None)
    if data is None:
        return {"sem_data": True}
    inicio = date.fromisoformat(f"{q.m.mes}-01") if q.m.mes else hoje.replace(day=1)
    coluna = q.campos[data].expressao(q.c)
    consulta = q.base.filter(q.condicao, _entre(coluna, inicio, _soma_meses(inicio, 1)))
    lidos = _itens(q, list(dict.fromkeys([data, *colunas])), consulta, 500)
    dias: dict[int, list] = {}
    for item in lidos["itens"]:
        valor = item["valores"][data]
        quando = datetime.fromisoformat(valor).astimezone(FUSO).date() if "T" in valor else date.fromisoformat(valor)
        dias.setdefault(quando.day, []).append(item)
    return {"mes": f"{inicio:%Y-%m}", "hoje": hoje.isoformat(), "data": data, "quantos": lidos["quantos"], "colunas": lidos["colunas"],
            "dias": [{"dia": dia, "itens": itens} for dia, itens in sorted(dias.items())]}


def montar(db: Session, user: Usuario, planta_id: int | None, m: Montagem, formato: str | None, inventario: str | None,
           departamento: str | None = None, periodo: str | None = None) -> dict:
    """O conteúdo do bloco. Permissão conferida por quem chama e de novo aqui."""
    if not pode(user, m):
        return {"sem_acesso": True}
    if _so_no_geral(m, planta_id):
        return {"so_geral": True}
    m = no_periodo(m, formato, periodo)
    q = _Consulta(_contexto(db, user, planta_id, inventario), m, departamento)
    if formato == "calendario":
        return _calendario(q, _colunas(user, m, planta_id))
    if formato in ("lista", "tabela", "cartoes") and not m.separar:
        return _itens(q, _colunas(user, m, planta_id))
    saida: dict[str, Any] = {"total": q.total()}
    if m.comparar and m.periodo and m.data:
        saida["antes"] = q.total(True)
    if m.separar and formato not in ("numero", "medidor"):
        saida |= _grupos(q)
    return saida


DINHEIRO = {"valor", "custo", "orcamento", "preco", "valor_em_estoque", "valor_mensal", "valor_total"}
PORCENTO = {"percentual", "disco_uso", "bateria"}


def limite_passado(m: Montagem, n: float | None) -> tuple[float | None, str]:
    """O limite que o número passou e a gravidade. A mesma regra das cores do bloco."""
    for limite, nivel in ((m.perigo, "erro"), (m.aviso, "aviso")):
        if n is not None and limite is not None and (n <= limite if m.sentido == "abaixo" else n >= limite):
            return limite, nivel
    return None, ""


def por_extenso(m: Montagem, n: float) -> str:
    """O número como aparece no bloco: com R$ ou % quando for o caso."""
    texto = f"{n:,.2f}".rstrip("0").rstrip(".") if n % 1 else f"{n:,.0f}"
    texto = texto.replace(",", "_").replace(".", ",").replace("_", ".")
    if m.calculo == "porcentagem" or (m.calculo != "contar" and m.medida in PORCENTO and not m.conta):
        return f"{texto}%"
    entre_valores = m.conta and m.conta.operador == "dividido" and m.conta.campo in DINHEIRO
    return f"R$ {texto}" if m.calculo != "contar" and m.medida in DINHEIRO and not entre_valores else texto


def detalhar(db: Session, user: Usuario, planta_id: int | None, m: Montagem, inventario: str | None, grupo: list[str | None],
             departamento: str | None = None, periodo: str | None = None) -> dict:
    """Os registros por trás de um número ou de uma fatia do gráfico."""
    if not pode(user, m) or _so_no_geral(m, planta_id):
        return {"sem_acesso": True}
    m = no_periodo(m, None, periodo)
    q = _Consulta(_contexto(db, user, planta_id, inventario), m, departamento)
    consulta = q.selecao()
    for nome, valor in zip(m.separar, grupo, strict=False):
        chave = _chave(q.c, q.campos[nome])
        consulta = consulta.filter(chave.is_(None) if valor is None else chave == (float(valor) if q.campos[nome].tipo == "numero" else valor))
    return _itens(q, _colunas(user, m, planta_id), consulta)


def valores(db: Session, user: Usuario, planta_id: int | None, assunto: str, campo: str) -> list[str]:
    """O que existe cadastrado num campo de texto, para escolher em vez de digitar."""
    if not (_pode_assunto(user, assunto) and campo in ASSUNTOS[assunto].campos and _pode_campo(user, assunto, campo)
            and ASSUNTOS[assunto].campos[campo].tipo == "texto"):
        return []
    c = _contexto(db, user, planta_id, None)
    base = ASSUNTOS[assunto].montar(c)
    fonte = base.with_entities(_chave(c, ASSUNTOS[assunto].campos[campo]).label("v")).subquery()
    return [v for (v,) in db.query(fonte.c.v).filter(fonte.c.v.isnot(None)).distinct().order_by(fonte.c.v).limit(MAXIMO_DE_VALORES)]
