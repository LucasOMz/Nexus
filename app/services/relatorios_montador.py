"""Montador de relatórios: a pessoa escolhe assunto, campos, filtros, ordem e grupos.

Cada assunto declara de onde vêm as linhas e quais campos existem. O pedido só
cita nomes deste catálogo; a consulta é montada aqui, sempre de leitura, na
planta e com as permissões de quem pede. Senhas, tokens e chaves de licença não
fazem parte do catálogo.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import String, func, or_, select
from sqlalchemy.exc import DataError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.sql.functions import FunctionElement

from app.core.permissoes import (
    eh_admin,
    permissoes_efetivas,
    so_dados_basicos,
)
from app.models.core import Ativo, CampoExtra, Planta, Usuario
from app.services import relatorios_filtros as rf
from app.services.filtros_ia import (
    FUSO_INVENTARIO,
    numero_legivel,
    tem_hora,
    texto_normal,
    versao_atende,
)
from app.services.inventario_ia import FiltroSoftware, _existe_software, _versoes_comparadas
from app.services.linhas import numero_da_busca
from app.services.registros_ia import Contexto
from app.services.relatorios_assuntos import ASSUNTOS, Assunto, Campo, _c, rotulo_opcao
from app.services.relatorios_calculados import MAX_CALCULADOS, Calculado, campos_calculados

# Como o relatório montado aparece entre os salvos, ao lado dos relatórios prontos.
CHAVE = "montador"
TAMANHO_PAGINA, MAX_PAGINA = 100, 500
LIMITE_EXPORTACAO = {"pdf": 10_000, "xlsx": 100_000, "csv": 200_000}
VAZIO = "—"
_UM = {"dias": "dia", "meses": "mês", "anos": "ano"}
MESES = ("Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro")


class mes_de(FunctionElement):
    """Ano e mês da data, no horário de Brasília."""

    type = String()
    inherit_cache = True


@compiles(mes_de)
def _mes_padrao(elemento, compilador, **kw):
    coluna, = elemento.clauses
    # O SQLite guarda o instante em UTC. O Brasil não adota mais horário de verão.
    fuso = ", '-3 hours'" if tem_hora(coluna) else ""
    return f"strftime('%Y-%m', {compilador.process(coluna, **kw)}{fuso})"


@compiles(mes_de, "postgresql")
def _mes_postgres(elemento, compilador, **kw):
    coluna, = elemento.clauses
    valor = compilador.process(coluna, **kw)
    if tem_hora(coluna):
        valor = f"CAST({valor} AS TIMESTAMP WITH TIME ZONE) AT TIME ZONE '{FUSO_INVENTARIO}'"
    return f"to_char({valor}, 'YYYY-MM')"


class Ordem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    campo: str = Field(max_length=60)
    desc: bool = False


class Eixo(BaseModel):
    """O que vira linha ou coluna do resumo. ``por`` só vale para datas."""

    model_config = ConfigDict(extra="forbid")
    campo: str = Field(max_length=60)
    por: Literal["mes", "ano"] = "mes"


class Resumo(BaseModel):
    """O resumo cruzado e o gráfico saem do mesmo pedido."""

    model_config = ConfigDict(extra="forbid")
    linhas: Eixo
    colunas: Eixo | None = None
    calcular: Literal["contar", "soma", "media", "menor", "maior"] = "contar"
    campo: str | None = Field(default=None, max_length=60)
    ordem: Literal["nome", "maior", "menor"] = "nome"
    destacar: bool = True
    grafico: Literal["barras", "colunas", "linha", "rosca"] = "barras"


class Definicao(BaseModel):
    """O relatório montado, como é pedido e como fica salvo."""

    model_config = ConfigDict(extra="forbid")
    assunto: str = Field(max_length=40)
    campos: list[str] = Field(min_length=1, max_length=40)
    filtro: rf.Grupo = Field(default_factory=rf.Grupo)
    ordem: list[Ordem] = Field(default_factory=list, max_length=3)
    agrupar: str | None = Field(default=None, max_length=60)
    calculados: list[Calculado] = Field(default_factory=list, max_length=MAX_CALCULADOS)
    visao: Literal["lista", "resumo", "grafico"] = "lista"
    resumo: Resumo | None = None


# --- O que cada conta enxerga -------------------------------------------------

@dataclass
class Acesso:
    db: Session
    user: Usuario
    planta_id: int | None
    agora: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def __post_init__(self) -> None:
        efetivas = permissoes_efetivas(self.user)
        self.modulos = set(efetivas["modulos"]) | ({"admin"} if eh_admin(self.user) else set())
        self.dominios = tuple(sorted(efetivas["inventarios"]))
        self.propria_planta = not so_dados_basicos(self.user)
        self._extras: list[CampoExtra] | None = None

    def ve_assunto(self, a: Assunto) -> bool:
        return (a.modulo in self.modulos and (a.dominio is None or a.dominio in self.dominios)
                and (self.propria_planta or not a.reservado))

    def ve_campo(self, campo: Campo) -> bool:
        return ((campo.modulo is None or campo.modulo in self.modulos) and (self.propria_planta or not campo.reservado)
                and all(self.ve_campo(origem) for _, origem in campo.origem))

    def extras(self) -> list[CampoExtra]:
        """Campos que a empresa criou na ficha do ativo."""
        if self._extras is None:
            consulta = self.db.query(CampoExtra).filter(CampoExtra.deleted_at.is_(None))
            if self.planta_id is not None:
                consulta = consulta.filter(or_(CampoExtra.planta_id.is_(None), CampoExtra.planta_id == self.planta_id))
            self._extras = consulta.order_by(CampoExtra.ordem, CampoExtra.nome).all()
        return self._extras

    def campos(self, a: Assunto) -> dict[str, Campo]:
        """Todos os campos do assunto, inclusive os que esta conta não pode ver."""
        if not a.extras:
            return a.campos
        proprios = {f"extra_{x.id}": _campo_extra(x) for x in self.extras() if x.dominio is None or x.dominio == a.dominio}
        return {**a.campos, **proprios}

    def contexto(self) -> Contexto:
        return Contexto(self.db, self.planta_id, self.dominios, self.user.id, self.agora)


def _campo_extra(x: CampoExtra) -> Campo:
    bruto = Ativo.campos_extras[str(x.id)]
    grupo = "Campos da empresa"
    if x.tipo == "numero":
        return _c(x.nome, grupo, bruto.as_float(), "numero", reservado=True)
    if x.tipo == "sim_nao":
        return _c(x.nome, grupo, bruto.as_boolean(), "sim_nao", reservado=True)
    if x.tipo == "data":
        # Fica gravada como texto AAAA-MM-DD, que já se compara e ordena como data.
        return _c(x.nome, grupo, bruto.as_string(), "data", reservado=True, data_em_texto=True, agrupavel=False)
    return _c(x.nome, grupo, bruto.as_string(), reservado=True)


def catalogo(acesso: Acesso) -> list[dict]:
    """Assuntos e campos desta conta, na ordem em que aparecem na tela."""
    saida = []
    for chave, a in ASSUNTOS.items():
        if not acesso.ve_assunto(a):
            continue
        campos = {k: v for k, v in acesso.campos(a).items() if acesso.ve_campo(v)}
        saida.append({
            "chave": chave, "rotulo": a.rotulo, "icone": a.icone, "exemplo": a.exemplo, "singular": a.singular, "plural": a.plural,
            "padrao": {"campos": [k for k in a.padrao if k in campos], "ordem": [{"campo": a.ordem, "desc": a.ordem_desc}]},
            "campos": [{
                "chave": k, "rotulo": v.rotulo, "grupo": v.grupo, "tipo": v.tipo, "unidade": v.unidade, "somar": v.somar,
                "agrupavel": v.agrupavel, "so_filtro": v.so_filtro,
                "opcoes": [{"valor": o, "rotulo": rotulo_opcao(o, v)} for o in v.opcoes],
            } for k, v in campos.items()]})
    return saida


# --- Consulta -----------------------------------------------------------------

class Consulta:
    """Um pedido conferido: campos existentes, permitidos e filtros válidos."""

    def __init__(self, acesso: Acesso, assunto: str, filtro: rf.Grupo, *, extras: tuple[str, ...] = (),
                 calculados: Sequence[Calculado] = ()) -> None:
        self.acesso, self.assunto = acesso, ASSUNTOS.get(assunto)
        if self.assunto is None:
            raise HTTPException(404, "Esse assunto não existe.")
        if not acesso.ve_assunto(self.assunto):
            raise HTTPException(403, f"Seu usuário não tem acesso a {self.assunto.rotulo}.")
        proprios = acesso.campos(self.assunto)
        self.campos = {**proprios, **campos_calculados(list(calculados), proprios)} if calculados else proprios
        self.filtro = rf.limpar(filtro)
        self.c = acesso.contexto()
        self._expressoes: dict[str, Any] = {}
        try:
            citadas = rf.condicoes(self.filtro)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        if len(citadas) > rf.MAX_ITENS:
            raise HTTPException(422, f"Use no máximo {rf.MAX_ITENS} filtros.")
        for item in citadas:
            self._exigir(item.campo)
        usados = {i.campo for i in citadas} | set(extras)
        usados |= {origem for n in usados if n in self.campos for origem, _ in self.campos[n].origem}
        self.base = self.assunto.montar(self.c, usados)
        # A coluna que o assunto seleciona é a chave da linha.
        self.chave = self.base.column_descriptions[0]["expr"]
        self.selecao = self.base.filter(self._grupo(self.filtro)) if citadas else self.base

    def _exigir(self, nome: str) -> Campo:
        campo = self.campos.get(nome)
        if campo is None:
            if nome.startswith("calc_"):
                raise HTTPException(422, "Um dos filtros usa um campo calculado, que só existe no relatório em que foi criado. Para guardar os dois juntos, salve o relatório.")
            raise HTTPException(422, "Um dos filtros usa um campo que não existe mais. Tire esse filtro e tente de novo.")
        # Ignorar o filtro mostraria linhas demais sem ninguém perceber.
        if not self.acesso.ve_campo(campo):
            raise HTTPException(403, f"O filtro usa “{campo.rotulo}”, que seu usuário não pode ver.")
        return campo

    def expressao(self, nome: str):
        if nome not in self._expressoes:
            self._expressoes[nome] = self.campos[nome].expressao(self.c)
        return self._expressoes[nome]

    def _grupo(self, grupo: rf.Grupo):
        return rf.juntar(grupo.juntar, [self._grupo(i) if isinstance(i, rf.Grupo) else self._condicao(i) for i in grupo.itens])

    def _condicao(self, item: rf.Condicao):
        campo = self.campos[item.campo]
        try:
            if campo.so_coluna:
                raise ValueError("Este campo não serve para filtrar.")
            if item.op not in {o for o, _ in rf.OPERADORES[campo.tipo]}:
                raise ValueError("Esta comparação não serve para este campo.")
            if campo.tipo == "programa":
                return self._programa(item)
            if campo.tipo == "versao" and item.op in {"anterior", "minima"}:
                return self._versao(item)
            if campo.tipo == "opcao" and item.op in {"um_destes", "nenhum_destes"} and set(rf.ler_lista(item.valor)) - set(campo.opcoes):
                raise ValueError("Escolha um dos valores da lista.")
            coluna, valor = self.expressao(item.campo), item.valor
            if campo.digitos is not None and item.op not in {"vazio", "preenchido"}:
                partes = rf.ler_lista(valor) if isinstance(valor, list) else [rf.ler_texto(valor)]
                numeros = [numero_da_busca(p) for p in partes]
                if all(numeros):
                    coluna, valor = campo.digitos, numeros if isinstance(valor, list) else numeros[0]
            return rf.condicao(coluna, campo.tipo, item.op, valor, self.acesso.agora,
                               com_hora=campo.tipo == "data" and tem_hora(coluna), data_em_texto=campo.data_em_texto)
        except ValueError as e:
            raise HTTPException(422, f"Filtro “{campo.rotulo}”: {e}") from None

    def _programa(self, item: rf.Condicao):
        dados = item.valor if isinstance(item.valor, dict) else {}
        nome = rf.ler_texto(dados.get("nome"))
        if len(nome) < 2:
            raise ValueError("Informe ao menos duas letras do programa.")
        versao = None
        if item.op in {"tem_anterior", "tem_minima"}:
            versao = rf.ler_texto(dados.get("versao"))[:80]
            if not any(letra.isdigit() for letra in versao):
                raise ValueError("Informe o número da versão.")
        pedido = FiltroSoftware(nome=nome[:180], versao=versao, situacao="ausente" if item.op == "nao_tem" else "instalado",
                                comparacao_versao="a_partir_de" if item.op == "tem_minima" else "anterior_a")
        return _existe_software(pedido, _versoes_comparadas(self.acesso.db, [pedido]))

    def _versao(self, item: rf.Condicao):
        """Compara os números da versão: na ordem do texto, 100 viria antes de 99."""
        pedida = rf.ler_texto(item.valor)
        if not any(letra.isdigit() for letra in pedida):
            raise ValueError("Informe o número da versão.")
        coluna = self.expressao(item.campo)
        comparacao = "anterior_a" if item.op == "anterior" else "a_partir_de"
        existentes = self.base.filter(coluna.isnot(None)).with_entities(coluna).distinct()
        return coluna.in_([v for v, in existentes if versao_atende(v, comparacao, pedida)])

    def descrever(self) -> list[str]:
        """Um texto por item do primeiro nível, na mesma ordem do filtro."""
        def texto(item, dentro: bool) -> str:
            if isinstance(item, rf.Condicao):
                campo = self.campos[item.campo]
                return rf.descrever(campo.rotulo, campo.tipo, item.op, item.valor, self.acesso.agora,
                                    opcoes={o: rotulo_opcao(o, campo) for o in campo.opcoes}, sufixo=campo.unidade)
            partes = [texto(i, True) for i in item.itens]
            frase = (" e " if item.juntar == "todas" else " ou ").join(partes)
            if item.juntar == "nenhuma":
                return f"Nenhuma destas: {frase}"
            return f"({frase})" if dentro and len(partes) > 1 else frase
        return [texto(i, False) for i in self.filtro.itens]

    def frase(self) -> str:
        partes = self.descrever()
        if not partes:
            return ""
        frase = {"todas": " · ", "qualquer": " ou ", "nenhuma": " ou "}[self.filtro.juntar].join(partes)
        return f"Nenhuma destas: {frase}" if self.filtro.juntar == "nenhuma" else frase

    def contar(self, consulta=None) -> int:
        return (consulta if consulta is not None else self.selecao).with_entities(func.count()).scalar() or 0


def contar(acesso: Acesso, assunto: str, filtro: rf.Grupo, calculados: Sequence[Calculado] = ()) -> dict:
    q = Consulta(acesso, assunto, filtro, calculados=calculados)
    return {"total": q.contar(), "de": q.contar(q.base), "filtros": q.descrever()}


def valores(acesso: Acesso, assunto: str, campo: str, busca: str = "", limite: int = 40) -> list[str]:
    """Valores que existem de verdade no campo, para escolher em vez de digitar."""
    a = ASSUNTOS.get(assunto)
    dados = acesso.campos(a).get(campo) if a else None
    if dados is not None and dados.tipo == "programa" and acesso.ve_campo(dados):
        # O filtro de programa dos ativos busca no mesmo lugar que o assunto Programas.
        assunto, campo, dados = "programas", "programa", ASSUNTOS["programas"].campos["programa"]
    if dados is None or dados.tipo not in {"texto", "versao"} or not acesso.ve_campo(dados):
        raise HTTPException(422, "Este campo não tem lista de valores.")
    q = Consulta(acesso, assunto, rf.Grupo(), extras=(campo,))
    coluna = q.expressao(campo)
    consulta = q.base.filter(coluna.isnot(None), func.trim(coluna) != "")
    if rf.normalizar_texto(busca):
        consulta = consulta.filter(rf.condicao_texto(coluna, "contém", busca))
    linhas = consulta.with_entities(coluna.label("v")).distinct().subquery()
    return list(acesso.db.scalars(select(linhas.c.v).order_by(texto_normal(linhas.c.v), linhas.c.v).limit(limite)))


# --- Relatório ----------------------------------------------------------------

def exibir(campo: Campo, valor: Any) -> str:
    if valor is None or valor == "":
        return VAZIO
    if campo.tipo == "sim_nao":
        return "Sim" if valor else "Não"
    if campo.tipo == "opcao":
        return rotulo_opcao(valor, campo)
    if campo.tipo == "numero":
        if campo.unidade == "R$":
            reais = f"{abs(float(valor)):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
            return f"{'-' if float(valor) < 0 else ''}R$ {reais}"
        if campo.unidade in _UM:
            # Uma média pode dar 2,5 anos. O tempo de cada registro é sempre inteiro.
            texto = numero_legivel(valor, 1)
            return f"{texto} {_UM[campo.unidade] if texto in {'1', '-1'} else campo.unidade}"
        return numero_legivel(valor) + {"%": "%", "GB": " GB"}.get(campo.unidade, "")
    if campo.tipo == "data":
        valor = _como_data(valor)
        return valor if isinstance(valor, str) else valor.strftime("%d/%m/%Y %H:%M" if isinstance(valor, datetime) else "%d/%m/%Y")
    return str(valor)


def _como_data(valor: Any) -> date | datetime | str:
    if isinstance(valor, datetime):
        return (valor if valor.tzinfo else valor.replace(tzinfo=timezone.utc)).astimezone(rf.FUSO)
    if isinstance(valor, date):
        return valor
    try:
        texto = str(valor)
        return _como_data(datetime.fromisoformat(texto)) if len(texto) > 10 else date.fromisoformat(texto)
    except ValueError:
        return str(valor)


def bruto(campo: Campo, valor: Any) -> Any:
    """Valor para a planilha: número continua número e data continua data."""
    if valor is None or valor == "":
        return None
    if campo.tipo == "numero":
        numero = float(valor) if isinstance(valor, (Decimal, float)) else valor
        return int(numero) if campo.unidade in _UM or float(numero).is_integer() else round(numero, 4)
    if campo.tipo == "data":
        valor = _como_data(valor)
        return valor.replace(tzinfo=None, microsecond=0) if isinstance(valor, datetime) else valor
    return exibir(campo, valor)


def nome_do_grupo(campo: Campo, chave: Any) -> str:
    if chave in (None, ""):
        return f"Sem {campo.rotulo.lower()}" if campo.tipo != "data" else "Sem data"
    if campo.tipo == "data":
        ano, _, mes = str(chave).partition("-")
        return ano if not mes else f"{MESES[int(mes) - 1]} de {ano}"
    if campo.tipo == "sim_nao":
        return f"{campo.rotulo}: {exibir(campo, chave)}"
    return exibir(campo, chave)


def avisos_do_assunto(acesso: Acesso, a: Assunto | None) -> list[str]:
    if a is not None and a.geral and acesso.planta_id is not None:
        return ["Este assunto não é separado por planta. O relatório mostra a empresa toda."]
    return []


def montar(acesso: Acesso, d: Definicao, *, inicio: int = 0, limite: int | None = TAMANHO_PAGINA) -> dict:
    """Executa o relatório: linhas da página, grupos que aparecem nela e totais de tudo."""
    a = ASSUNTOS.get(d.assunto)
    citados = [*d.campos, *(o.campo for o in d.ordem), *([d.agrupar] if d.agrupar else [])]
    q = Consulta(acesso, d.assunto, d.filtro, extras=tuple(citados), calculados=d.calculados)
    todos = q.campos
    avisos = []
    escondidos = [todos[n].rotulo for n in dict.fromkeys(citados) if n in todos and not acesso.ve_campo(todos[n])]
    if escondidos:
        avisos.append(f"Seu usuário não pode ver: {', '.join(escondidos)}.")
    avisos += avisos_do_assunto(acesso, a)
    if any(n not in todos for n in citados):
        avisos.append("Um campo deste relatório foi excluído do sistema e saiu da lista.")
    nomes = [n for n in dict.fromkeys(d.campos) if n in todos and acesso.ve_campo(todos[n]) and not todos[n].so_filtro]
    if not nomes:
        raise HTTPException(422, "Escolha ao menos um campo para o relatório.")
    agrupar = d.agrupar if d.agrupar in todos and acesso.ve_campo(todos[d.agrupar]) and todos[d.agrupar].agrupavel else None
    ordem = [o for o in d.ordem if o.campo in todos and acesso.ve_campo(todos[o.campo]) and not todos[o.campo].so_filtro]

    colunas = [q.expressao(n).label(f"c{i}") for i, n in enumerate(nomes)]
    criterios = []
    grupo = None
    if agrupar:
        campo = todos[agrupar]
        grupo = mes_de(q.expressao(agrupar)) if campo.tipo == "data" else q.expressao(agrupar)
        if campo.tipo in {"texto", "versao"}:
            grupo = func.nullif(grupo, "")
        criterios += [grupo.is_(None), *([texto_normal(grupo)] if campo.tipo == "texto" else []), grupo]
        colunas.append(grupo.label("grupo"))
    for o in ordem:
        coluna = q.expressao(o.campo)
        if todos[o.campo].tipo == "texto":
            vazia, coluna = or_(coluna.is_(None), coluna == ""), texto_normal(coluna)
        else:
            vazia = coluna.is_(None)
        criterios += [vazia, coluna.desc() if o.desc else coluna.asc()]

    # O +1 diz se há mais linhas sem depender da contagem.
    consulta = q.selecao.with_entities(q.chave.label("chave"), *colunas).order_by(*criterios, q.chave)
    consulta = consulta.offset(inicio) if inicio else consulta
    linhas = (consulta.limit(limite) if limite is not None else consulta).all()

    somaveis = [n for n in nomes if todos[n].somar]
    somas = [func.sum(q.expressao(n)) for n in somaveis]
    total, *valores_ = q.selecao.with_entities(func.count(), *somas).one()
    totais = dict(zip(somaveis, valores_, strict=True))
    grupos = {}
    if grupo is not None and linhas:
        chaves = {linha.grupo for linha in linhas}
        presentes = [k for k in chaves if k is not None]
        alvo = or_(grupo.in_(presentes), grupo.is_(None)) if None in chaves else grupo.in_(presentes)
        # Agrupa por fora: o banco não reconhece como iguais duas cópias da mesma expressão com parâmetros.
        dentro = q.selecao.filter(alvo).with_entities(grupo.label("g"), *(q.expressao(n).label(f"s{i}") for i, n in enumerate(somaveis))).subquery()
        for chave, quantos, *somas_ in acesso.db.execute(
                select(dentro.c.g, func.count(), *(func.sum(dentro.c[f"s{i}"]) for i in range(len(somaveis)))).group_by(dentro.c.g)):
            grupos[chave] = {"nome": nome_do_grupo(todos[agrupar], chave), "total": quantos, "somas": dict(zip(somaveis, somas_, strict=True))}
    return {
        "assunto": a, "nomes": nomes, "campos": [todos[n] for n in nomes], "linhas": linhas, "total": total, "totais": totais,
        "grupos": grupos, "agrupado": todos[agrupar].rotulo if agrupar else None, "avisos": avisos, "consulta": q,
        "ordem": [o.model_dump() for o in ordem], "agrupar": agrupar,
    }


def para_tela(acesso: Acesso, d: Definicao, inicio: int, limite: int) -> dict:
    r = montar(acesso, d, inicio=inicio, limite=limite)
    q, campos = r["consulta"], r["campos"]
    ref = rf.hoje(acesso.agora)

    def passou(campo: Campo, valor: Any) -> bool:
        if not campo.prazo or valor in (None, ""):
            return False
        dia = _como_data(valor)
        return isinstance(dia, date) and (dia.date() if isinstance(dia, datetime) else dia) < ref

    ordem_grupos = {chave: i for i, chave in enumerate(r["grupos"])}
    linhas = []
    for linha in r["linhas"]:
        valores_ = linha[1:1 + len(campos)]
        item = {"v": [exibir(c, v) for c, v in zip(campos, valores_, strict=True)]}
        if atrasadas := [i for i, (c, v) in enumerate(zip(campos, valores_, strict=True)) if passou(c, v)]:
            item["passou"] = atrasadas
        if r["agrupar"]:
            item["g"] = ordem_grupos.get(linha.grupo)
        linhas.append(item)

    def somas(valores_: dict) -> dict:
        return {n: exibir(c, valores_[n] or 0) for n, c in zip(r["nomes"], campos, strict=True) if n in valores_}

    a = r["assunto"]
    return {
        "colunas": [{"chave": n, "rotulo": c.rotulo, "tipo": c.tipo, "situacao": n.startswith("status")} for n, c in zip(r["nomes"], campos, strict=True)],
        "linhas": linhas, "total": r["total"], "de": q.contar(q.base) if q.filtro.itens else r["total"],
        "unidade": a.singular if r["total"] == 1 else a.plural, "totais": somas(r["totais"]),
        "grupos": [{"nome": g["nome"], "total": g["total"], "somas": somas(g["somas"])} for g in r["grupos"].values()],
        "agrupar": r["agrupar"], "ordem": r["ordem"], "filtros": q.descrever(), "avisos": r["avisos"],
        "inicio": inicio, "proximo": inicio + len(linhas) if inicio + len(linhas) < r["total"] else None,
    }


def para_arquivo(acesso: Acesso, d: Definicao, formato: str) -> dict:
    """Todas as linhas. Relatório grande demais é recusado: cortar em silêncio daria um arquivo incompleto."""
    r = montar(acesso, d, limite=LIMITE_EXPORTACAO[formato] + 1)
    conferir_tamanho(r["total"], formato)
    return r


def conferir_tamanho(linhas: int, formato: str) -> None:
    limite = LIMITE_EXPORTACAO[formato]
    if linhas > limite:
        maximo = numero_legivel(limite, 0)
        dica = "Use Excel ou CSV, ou filtre mais." if formato == "pdf" else "Use CSV, ou filtre mais." if formato == "xlsx" else "Filtre mais."
        raise HTTPException(422, f"Este relatório tem {numero_legivel(linhas, 0)} linhas e este formato aceita até {maximo}. {dica}")


def executar_seguro(funcao: Callable, *args, **k):
    """Troca o erro de conversão do banco por uma mensagem que a pessoa entende."""
    try:
        return funcao(*args, **k)
    except DataError:
        args[0].db.rollback()
        raise HTTPException(422, "Um campo tem valores que não combinam com o tipo dele. Tire esse campo ou o filtro dele e tente de novo.") from None


def planta_do_relatorio(acesso: Acesso, a: Assunto) -> Planta | None:
    """A planta que vai no cabeçalho. Vazio é a empresa toda."""
    return acesso.db.get(Planta, acesso.planta_id) if acesso.planta_id and not a.geral else None
