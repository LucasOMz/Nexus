"""Consultas de inventário aceitas pelo chat, executadas pelo Nexus."""
from __future__ import annotations

import re
from difflib import get_close_matches
from typing import Literal

from pydantic import Field, model_validator
from sqlalchemy import Integer, String, and_, case, cast, extract, func, or_, select, true
from sqlalchemy.orm import Session

from app.core.permissoes import INVENTARIOS
from app.core.planta import aplicar_filtro
from app.models.contrato import Contrato
from app.models.core import (
    Ativo,
    Categoria,
    Departamento,
    Fornecedor,
    Localizacao,
    Planta,
    PlantaLocalidade,
    Usuario,
)
from app.models.enums import Conectividade, Dominio, FormaAquisicao, StatusAtivo, TipoImpressao
from app.models.impressora import AtivoImpressora, EstadoMonitorImpressora
from app.models.infraestrutura import AtivoInfra
from app.models.smartphone import AtivoSmartphone
from app.models.software import Software, SoftwareInstalado
from app.models.ti import AtivoTI
from app.services.filtros_ia import (
    EntradaModelo,
    ajustar_operador,
    condicao_data,
    condicao_numero,
    condicao_texto,
    condicao_vazio,
    escolher_opcao,
    ler_data,
    ler_numero,
    ler_sim_nao,
    limpar_versao,
    numero_legivel,
    tem_hora,
    texto_normal,
    valor_legivel,
    versao_atende,
)
from app.services.filtros_ia import normalizar_texto as _normalizar_texto
from app.services.niveis_ia import ROTULOS_CATEGORIA, ler_niveis

Campo = Literal[
    "planta", "departamento", "localizacao", "categoria", "tipo_equipamento", "dominio", "status",
    "patrimonio", "numero_serie", "hostname", "marca", "modelo", "inventario_em", "data_aquisicao", "data_garantia",
    "ram_gb", "armazenamento_gb", "so", "cpu",
    "fornecedor", "contrato", "forma_aquisicao", "nota_fiscal", "numero_chamado", "valor", "cadastrado_em",
    "ultimo_usuario", "ultimo_usuario_em", "emprestado_para", "devolucao_prevista", "observacoes",
    "ip", "mac_address", "dominio_ad", "detalhes_hardware",
    "contador_paginas", "tipo_impressao", "conectividade", "colorida", "driver", "comunicacao",
]
Grupo = Literal[
    "planta", "departamento", "localizacao", "categoria", "tipo_equipamento", "dominio", "status", "marca", "modelo",
    "so", "cpu", "ram_gb", "fornecedor", "contrato", "forma_aquisicao", "ano_aquisicao", "dominio_ad",
    "tipo_impressao", "conectividade", "colorida", "comunicacao",
]
Atributo = Literal[
    "ram_gb", "armazenamento_gb", "cpu", "so", "inventario_em", "data_aquisicao", "data_garantia",
    "fornecedor", "contrato", "forma_aquisicao", "nota_fiscal", "numero_chamado", "valor", "cadastrado_em",
    "ultimo_usuario", "ultimo_usuario_em", "emprestado_para", "devolucao_prevista", "observacoes",
    "ip", "mac_address", "dominio_ad", "contador_paginas", "tipo_impressao", "conectividade", "colorida",
    "driver", "comunicacao",
]
Medida = Literal["ram_gb", "armazenamento_gb", "valor", "contador_paginas"]
ATRIBUTOS_TI = {
    "ram_gb": (AtivoTI.ram_gb, "Memória RAM", " GB"),
    "armazenamento_gb": (AtivoTI.armazenamento_gb, "Armazenamento", " GB"),
    "cpu": (AtivoTI.cpu, "Processador", ""),
    "so": (AtivoTI.so, "Sistema operacional", ""),
}
ATRIBUTOS = {
    **ATRIBUTOS_TI,
    "inventario_em": (AtivoTI.inventario_em, "Última coleta do agente", ""),
    "data_aquisicao": (Ativo.data_aquisicao, "Aquisição", ""),
    "data_garantia": (Ativo.data_garantia, "Garantia", ""),
    "fornecedor": (Fornecedor.nome, "Fornecedor", ""),
    "contrato": (Contrato.numero, "Contrato", ""),
    "forma_aquisicao": (cast(Ativo.forma_aquisicao, String), "Forma de aquisição", ""),
    "nota_fiscal": (Ativo.nota_fiscal, "Nota fiscal", ""),
    "numero_chamado": (Ativo.numero_chamado, "Chamado", ""),
    "valor": (Ativo.valor, "Valor de aquisição (R$)", ""),
    "cadastrado_em": (Ativo.created_at, "Cadastrado em", ""),
    "ultimo_usuario": (Ativo.ultimo_usuario, "Último usuário", ""),
    "ultimo_usuario_em": (Ativo.ultimo_usuario_em, "Último usuário visto em", ""),
    "emprestado_para": (Usuario.nome, "Emprestado para", ""),
    "devolucao_prevista": (Ativo.devolucao_prevista, "Devolução prevista", ""),
    "observacoes": (Ativo.observacoes, "Observações", ""),
    "ip": (func.coalesce(AtivoTI.ip, AtivoImpressora.ip), "IP", ""),
    "mac_address": (AtivoTI.mac_address, "Endereço MAC", ""),
    "dominio_ad": (AtivoTI.dominio_ad, "Domínio de rede", ""),
    "contador_paginas": (AtivoImpressora.contador_paginas, "Contador de páginas", ""),
    "tipo_impressao": (cast(AtivoImpressora.tipo_impressao, String), "Tipo de impressão", ""),
    "conectividade": (cast(AtivoImpressora.conectividade, String), "Conectividade", ""),
    "colorida": (AtivoImpressora.colorida, "Colorida", ""),
    "driver": (AtivoImpressora.driver, "Driver", ""),
    "comunicacao": (EstadoMonitorImpressora.comunicacao, "Comunicação", ""),
}
ROTULOS = {
    "planta": "Planta", "departamento": "Departamento", "localizacao": "Localização", "categoria": "Categoria",
    "tipo_equipamento": "Tipo", "dominio": "Inventário", "status": "Status", "patrimonio": "Patrimônio",
    "numero_serie": "Número de série", "hostname": "Hostname", "marca": "Marca", "modelo": "Modelo",
    "detalhes_hardware": "Detalhe de hardware", "ano_aquisicao": "Ano de aquisição",
    **{campo: rotulo for campo, (_, rotulo, _) in ATRIBUTOS.items()},
}
OPCOES = {
    "status": tuple(StatusAtivo), "dominio": tuple(Dominio), "forma_aquisicao": tuple(FormaAquisicao),
    "tipo_impressao": tuple(TipoImpressao), "conectividade": tuple(Conectividade),
    "comunicacao": ("online", "sem_resposta", "sem_endereco", "indisponivel", "falha_na_consulta", "aguardando"),
}
DATAS = {"inventario_em", "data_aquisicao", "data_garantia", "cadastrado_em", "ultimo_usuario_em", "devolucao_prevista"}
NUMERICOS = {"ram_gb", "armazenamento_gb", "valor", "contador_paginas"}
MODULO_DO_CAMPO = {"valor": "financeiro", "comunicacao": "monitor", "contrato": "contratos"}
# Ocultos na tela de Ativos para quem consulta uma planta que não é a sua.
CAMPOS_RESERVADOS = {"valor", "nota_fiscal", "contrato", "ultimo_usuario", "ultimo_usuario_em", "emprestado_para", "numero_chamado"}
# Nome incompleto é comum nestes campos. Identificadores continuam exatos.
_APROXIMAVEIS = {
    "localizacao", "categoria", "marca", "modelo", "so", "cpu", "fornecedor", "contrato", "driver",
    "ultimo_usuario", "emprestado_para", "dominio_ad", "observacoes",
}
_COMPUTADORES = ("computador", "desktop", "notebook", "raspberry")
_TIPOS_EQUIPAMENTO = {
    "computador": _COMPUTADORES, "computadore": _COMPUTADORES, "pc": _COMPUTADORES, "maquina": _COMPUTADORES,
    "estacao": _COMPUTADORES, "notebook": ("notebook",), "laptop": ("notebook",), "desktop": ("desktop",),
    "raspberry": ("raspberry",), "impressora": ("impressora",), "outro": ("outro",),
}
# O aparelho pode estar em Smartphones ou, por categoria, ainda em Computadores.
_MOVEIS = {**dict.fromkeys(("celular", "celulare", "smartphone"), ("smartphone", "celular")), "tablet": ("tablet", "tablet")}
# O equipamento de rede pode estar em Infraestrutura ou, por categoria, ainda em Computadores.
_DE_INFRA = {
    "switch": "switch", "switche": "switch", "roteador": "roteador", "roteadore": "roteador", "firewall": "firewall",
    "access point": "access_point", "access_point": "access_point", "servidor": "servidor", "servidore": "servidor",
    "storage": "storage", "nobreak": "nobreak", "camera": "camera", "gravador": "gravador", "gravadore": "gravador",
    "patch panel": "patch_panel", "patch_panel": "patch_panel", "rack": "rack", "regua de energia": "pdu", "pdu": "pdu",
}
_TODOS_OS_TIPOS = {"ativo", "equipamento", "todo", "todos os ativo", "todos os equipamento", "todo os ativo"}
_PREFIXO_CADASTRO = re.compile(r"^(?:(?:departamento|setor|planta|unidade)\s+)?(?:d(?:e|a|o|as|os)\s+)?")
_CONTAGEM_DEPARTAMENTO = re.compile(
    r"(?:quantos|quantas) (?P<tipo>computadores|pcs|ativos|equipamentos|notebooks|desktops|impressoras|celulares|smartphones|tablets)"
    r"(?: (?:eu |nos )?(?:tenho|temos|tem|ha|existem))?(?: hoje)?"
    r" (?:no|na) (?:departamento|setor) (?:d(?:e|a|o|as|os) )?(?P<nome>.+)"
)
_CONTAGEM_SIMPLES = re.compile(
    r"(?:quantos|quantas) (?P<tipo>computadores|pcs|ativos|equipamentos|notebooks|desktops|impressoras|celulares|smartphones|tablets)"
    r"(?P<verbo> (?:eu |nos )?(?:tenho|temos|tem|ha|existem))?(?: (?:cadastrados|cadastradas))?(?: (?:hoje|atualmente|agora|ao todo|no total))?"
    r"(?P<geral> (?:no|na|em) (?:meu |minha |nosso |nossa )?(?:parque|ambiente|empresa|inventario|sistema|nexus))?"
    r"(?: (?:em|no|na) (?P<planta>.+?))?(?: (?:hoje|atualmente|agora|ao todo|no total))?"
)
_TIPOS_CONTAGEM = {
    "computadores": "computador", "pcs": "computador", "notebooks": "notebook",
    "desktops": "desktop", "impressoras": "impressora",
    "celulares": "smartphone", "smartphones": "smartphone", "tablets": "tablet",
}
_REFERENCIA_ESCOPO = re.compile(
    r"\b(?:(?P<departamento>departamento|setor)(?: d(?:e|a|o|as|os))?"
    r"|(?P<planta>planta|unidade)(?: d(?:e|a|o|as|os))?"
    r"|(?P<ligacao>de|do|da|dos|das|em|no|na|e|ou)) "
)
_ESCOPO_AMBIGUO = re.compile(r"\b(?:ou|versus|vs|contra|compare|comparar|comparacao|exceto|fora de|sem contar)\b")
_TIPO_PERGUNTADO = re.compile(r"\b(?:quantos|quantas|quais) (?:os |as |sao os |sao as )?(computadores|pcs|notebooks|desktops|impressoras|celulares|smartphones|tablets)\b")


class Filtro(EntradaModelo):
    campo: Campo
    operador: Literal[
        "igual", "diferente", "contém", "começa_com", "vazio", "preenchido",
        "desde", "antes_de", "ate", "depois_de", "no_minimo", "no_maximo", "maior_que", "menor_que",
    ]
    valor: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def validar_valor(self) -> Filtro:
        campo = self.campo
        self.operador = ajustar_operador(self.operador, "data" if campo in DATAS else "numero" if campo in NUMERICOS
                                         else "opcao" if campo in OPCOES or campo in {"colorida", "tipo_equipamento"} else "texto")
        if self.operador in {"vazio", "preenchido"}:
            return self
        if not self.valor:
            raise ValueError("Informe um valor para o filtro.")
        if campo in DATAS:
            ler_data(self.valor)
        elif campo in NUMERICOS:
            if ler_numero(self.valor) < 0:
                raise ValueError("Informe uma quantidade a partir de zero.")
        elif campo in OPCOES:
            escolher_opcao(self.valor, OPCOES[campo])
        elif campo == "colorida":
            ler_sim_nao(self.valor)
        return self


class FiltroSoftware(EntradaModelo):
    nome: str = Field(min_length=2, max_length=180, description="Só o nome do programa, sem a versão.")
    comparacao_nome: Literal["igual", "contém"] = "contém"
    versao: str | None = Field(default=None, min_length=1, max_length=80)
    comparacao_versao: Literal["prefixo", "igual", "anterior_a", "ate", "a_partir_de", "acima_de"] = Field(
        default="prefixo", description="prefixo aceita a versão pedida e as mais específicas (120 inclui 120.0.1).")
    situacao: Literal["instalado", "ausente"] = "instalado"

    @model_validator(mode="after")
    def validar_versao(self) -> FiltroSoftware:
        if self.versao and self.comparacao_versao not in {"prefixo", "igual"} and not re.search(r"\d", self.versao):
            raise ValueError("Para comparar versões, informe um número.")
        return self


class FiltroSuprimento(EntradaModelo):
    tipo: Literal["toner", "tinta", "residuos", "peca", "qualquer"] = "toner"
    cor: Literal["preto", "ciano", "magenta", "amarelo"] | None = None
    operador: Literal["menor_que", "no_maximo", "maior_que", "no_minimo", "igual"] = "menor_que"
    percentual: float | None = Field(default=None, ge=0, le=100, description="Nível restante. Vazio aceita qualquer nível lido.")

    @model_validator(mode="before")
    @classmethod
    def ler_percentual(cls, dados):
        if isinstance(dados, dict) and isinstance(dados.get("percentual"), str):
            return {**dados, "percentual": ler_numero(dados["percentual"])}
        return dados

    def atende(self, nivel: dict) -> bool:
        if (self.tipo != "qualquer" and nivel["categoria"] != self.tipo) or (self.cor and nivel["cor"] != self.cor):
            return False
        atual = nivel["percentual"]
        if atual is None or self.percentual is None:
            return atual is not None
        return {"menor_que": atual < self.percentual, "no_maximo": atual <= self.percentual,
                "maior_que": atual > self.percentual, "no_minimo": atual >= self.percentual,
                "igual": atual == self.percentual}[self.operador]


_AGREGADAS = {"somar": func.sum, "media": func.avg, "maior": func.max, "menor": func.min}


class ConsultaInventario(EntradaModelo):
    operacao: Literal["contar", "listar", "percentual", "somar", "media", "maior", "menor"]
    medida: Medida | None = Field(default=None, description="Campo numérico de somar, media, maior ou menor.")
    filtros: list[Filtro] = Field(default_factory=list, max_length=10)
    filtros_numerador: list[Filtro] = Field(default_factory=list, max_length=10)
    softwares: list[FiltroSoftware] = Field(default_factory=list, max_length=4)
    softwares_numerador: list[FiltroSoftware] = Field(default_factory=list, max_length=4)
    suprimentos: list[FiltroSuprimento] = Field(default_factory=list, max_length=4)
    suprimentos_numerador: list[FiltroSuprimento] = Field(default_factory=list, max_length=4)
    agrupar_por: list[Grupo] = Field(default_factory=list, max_length=2)
    atributos: list[Atributo] = Field(default_factory=list, max_length=len(ATRIBUTOS))
    ordenar_por: Literal[Medida, "data_aquisicao", "data_garantia", "inventario_em", "cadastrado_em", "ultimo_usuario_em"] | None = None
    ordem: Literal["maior", "menor"] = "maior"
    limite: int = Field(default=15, ge=1, le=30)

    @model_validator(mode="after")
    def validar_operacao(self) -> ConsultaInventario:
        if len(set(self.agrupar_por)) != len(self.agrupar_por) or (self.operacao == "listar" and self.agrupar_por):
            raise ValueError("Use agrupamentos distintos apenas em contagens, percentuais ou cálculos.")
        if bool(self.filtros_numerador or self.softwares_numerador or self.suprimentos_numerador) != (self.operacao == "percentual"):
            raise ValueError("Informe os critérios do numerador apenas ao calcular um percentual.")
        if self.operacao in _AGREGADAS and not self.medida:
            raise ValueError("Informe em medida o campo numérico do cálculo.")
        self.atributos = list(dict.fromkeys(self.atributos)) if self.operacao == "listar" else []
        return self

    def campos_usados(self) -> set[str]:
        return {f.campo for f in self.filtros + self.filtros_numerador} | set(self.agrupar_por) | set(self.atributos) | (
            {self.medida, self.ordenar_por} - {None})

    def usa_software(self) -> bool:
        return bool(self.softwares or self.softwares_numerador)

    def modulos(self) -> set[str]:
        """Módulos que a conta precisa ter, além de Ativos."""
        exigidos = {MODULO_DO_CAMPO[campo] for campo in self.campos_usados() if campo in MODULO_DO_CAMPO}
        if self.usa_software():
            exigidos.add("software")
        if self.suprimentos or self.suprimentos_numerador:
            exigidos.add("monitor")
        return exigidos


HOSTNAME = func.coalesce(func.nullif(func.trim(AtivoTI.hostname), ""), AtivoImpressora.hostname)
_SISTEMAS_DE_COMPUTADOR = (
    "windows", "linux", "macos", "mac os", "os x", "ubuntu", "debian", "raspbian", "fedora", "centos", "red hat", "suse",
)


def tipo_do_equipamento():
    cat = func.lower(Categoria.nome)
    so = func.lower(func.trim(AtivoTI.so))
    return case(
        (Ativo.dominio == Dominio.IMPRESSORA, "impressora"),
        (select(AtivoSmartphone.ativo_id).where(AtivoSmartphone.ativo_id == Ativo.id, AtivoSmartphone.tipo == "tablet")
         .correlate(Ativo).exists(), "tablet"),
        (Ativo.dominio == Dominio.SMARTPHONE, "smartphone"),
        (Ativo.dominio == Dominio.INFRA, select(AtivoInfra.tipo).where(AtivoInfra.ativo_id == Ativo.id).correlate(Ativo).scalar_subquery()),
        (or_(func.upper(HOSTNAME).regexp_match(r"^N[A-Z]{3}[0-9]{4}([.]|$)"), cat.contains("notebook"), cat.contains("laptop")), "notebook"),
        (or_(func.upper(HOSTNAME).regexp_match(r"^D[A-Z]{3}[0-9]{4}([.]|$)"), cat.contains("desktop")), "desktop"),
        (or_(func.upper(HOSTNAME).regexp_match(r"^R[A-Z]{3}[0-9]{4}([.]|$)"), cat.contains("raspberry")), "raspberry"),
        (or_(cat.contains("computador"), cat.in_(("pc", "pcs"))), "computador"),
        # O Windows se identifica como "Microsoft Windows 11 Pro". O agente só coleta computadores.
        (and_(Ativo.dominio == Dominio.TI, or_(
            AtivoTI.inventario_em.isnot(None), *(so.contains(sistema) for sistema in _SISTEMAS_DE_COMPUTADOR))), "computador"),
        else_="outro",
    )


def vinculo_no_escopo(modelo, chave):
    return and_(modelo.id == chave, modelo.deleted_at.is_(None),
                or_(modelo.planta_id.is_(None), modelo.planta_id == Ativo.planta_id))


def _sigla_departamento(nome: str) -> str:
    palavras = [p for p in re.findall(r"[a-z0-9]+", nome) if p not in {"da", "das", "de", "do", "dos", "e"}]
    return "".join(p[0] for p in palavras) if len(palavras) > 1 else ""


def departamentos_no_escopo(db: Session, plantas: set[int] | None):
    catalogo = db.query(Departamento.id, Departamento.nome, Departamento.sigla).filter(Departamento.deleted_at.is_(None))
    if plantas is not None:
        catalogo = catalogo.filter(or_(Departamento.planta_id.is_(None), Departamento.planta_id.in_(plantas)))
    return catalogo.all()


def plantas_catalogadas(db: Session, planta_id: int | None = None):
    catalogo = db.query(Planta.id, Planta.nome, Planta.sigla, Planta.cidade, PlantaLocalidade.codigo).outerjoin(
        PlantaLocalidade, PlantaLocalidade.planta_id == Planta.id,
    ).filter(Planta.deleted_at.is_(None))
    if planta_id is not None:
        catalogo = catalogo.filter(Planta.id == planta_id)
    return catalogo.all()


def _sigla_chave(valor: str | None) -> str:
    termo = _normalizar_texto(valor)
    if re.fullmatch(r"[a-z0-9](?:[. ]+[a-z0-9])+\.?", termo):
        return re.sub(r"[^a-z0-9]", "", termo)
    return termo


def resolver_cadastro(cadastros, filtro: Filtro, *, exato: bool = False) -> dict[int, str]:
    termo = _normalizar_texto(filtro.valor)
    if not termo:
        return {}
    nomes = [(id_, nome, tuple(filter(None, map(_normalizar_texto, (nome, *aliases)))))
             for id_, nome, *aliases in cadastros]
    if filtro.operador == "igual":
        limpo = _PREFIXO_CADASTRO.sub("", termo)
        for candidato in dict.fromkeys(filter(None, (termo, limpo))):
            exatos = {id_: nome for id_, nome, aliases in nomes if candidato in aliases}
            if exatos:
                return exatos
        chave = _sigla_chave(limpo)
        siglas = {id_: nome for id_, nome, aliases in nomes if chave and any(_sigla_chave(a) == chave for a in aliases)}
        if siglas:
            return siglas
        if filtro.campo == "departamento" and re.fullmatch(r"[a-z]{2,6}", chave):
            siglas = {id_: nome for id_, nome, aliases in nomes if _sigla_departamento(aliases[0]) == chave}
            if siglas:
                return siglas
        if exato:
            return {}
        # Um nome curto pode se referir ao cadastro “Unidade Tatuí” ou “Engenharia Industrial”.
        if not limpo:
            return {}
        return {id_: nome for id_, nome, aliases in nomes
                if aliases and re.search(rf"(?<!\w){re.escape(limpo)}(?!\w)", aliases[0])}
    if filtro.operador == "começa_com":
        return {id_: nome for id_, nome, aliases in nomes if any(s.startswith(termo) for s in aliases)}
    return {id_: nome for id_, nome, aliases in nomes if any(termo in s for s in aliases)}


def contagem_explicita_departamento(db: Session, pergunta: str, planta_id: int | None) -> ConsultaInventario | None:
    # Só resolve pedidos completos e simples. Qualificadores livres seguem para o modelo.
    pedido = _CONTAGEM_DEPARTAMENTO.fullmatch(_normalizar_texto(pergunta).rstrip("?!. "))
    if not pedido:
        return None
    nome = pedido["nome"]
    if len(nome) > 120:
        return None
    departamento = Filtro(campo="departamento", operador="igual", valor=nome)
    catalogo = departamentos_no_escopo(db, {planta_id} if planta_id is not None else None)
    if not resolver_cadastro(catalogo, departamento, exato=True):
        return None
    tipo = _TIPOS_CONTAGEM.get(pedido["tipo"])
    filtros = [departamento]
    if tipo:
        filtros.append(Filtro(campo="tipo_equipamento", operador="igual", valor=tipo))
    return ConsultaInventario(operacao="contar", filtros=filtros)


def contagem_simples(db: Session, pergunta: str, planta_id: int | None) -> ConsultaInventario | None:
    """Perguntas como "quantos computadores tenho hoje?" não precisam esperar o modelo."""
    direta = contagem_explicita_departamento(db, pergunta, planta_id)
    if direta:
        return direta
    pedido = _CONTAGEM_SIMPLES.fullmatch(_normalizar_texto(pergunta).rstrip("?!. "))
    if not pedido or not (pedido["verbo"] or pedido["geral"]):
        return None
    filtros = []
    if pedido["planta"]:
        if len(pedido["planta"]) > 120:
            return None
        planta = Filtro(campo="planta", operador="igual", valor=pedido["planta"])
        # Só o nome exato de uma planta. O resto da frase pode trazer outros filtros.
        if len(resolver_cadastro(plantas_catalogadas(db, planta_id), planta, exato=True)) != 1:
            return None
        filtros.append(planta)
    tipo = _TIPOS_CONTAGEM.get(pedido["tipo"])
    if tipo:
        filtros.append(Filtro(campo="tipo_equipamento", operador="igual", valor=tipo))
    return ConsultaInventario(operacao="contar", filtros=filtros)


def referencias_de_escopo(db: Session, pergunta: str) -> dict[str, list[str]]:
    texto = _normalizar_texto(pergunta)
    marcadores = list(_REFERENCIA_ESCOPO.finditer(texto))
    if not marcadores:
        return {}
    departamentos = {chave for _, nome, sigla in departamentos_no_escopo(db, None)
                     for chave in (_sigla_chave(sigla), _sigla_departamento(_normalizar_texto(nome)))}
    plantas = set()
    for _, nome, sigla, cidade, localidade in plantas_catalogadas(db):
        nomes = {_normalizar_texto(nome), _PREFIXO_CADASTRO.sub("", _normalizar_texto(nome)), _normalizar_texto(cidade)}
        plantas.update(_sigla_chave(codigo) for codigo in (sigla, localidade))
        plantas.update(_sigla_chave(n) for n in nomes if len(n) > 3)
    chaves = {"departamento": departamentos - {""}, "planta": plantas - {""}}
    referencias: dict[str, dict[str, str]] = {}
    for trecho in marcadores:
        if trecho["ligacao"] and re.search(
            r"\b(?:inventario|dominio|patrimonio|hostname|serie|versao|software) $", texto[:trecho.start()],
        ):
            continue
        depois = re.match(r"[\w.-]+(?: [\w.-]+)*", texto[trecho.end():].lstrip('"“‘\''))
        if not depois:
            continue
        # Compare a maior expressão primeiro para também reconhecer nomes
        # compostos e siglas com pontos e espaços.
        candidatos = []
        prefixo = ""
        for palavra in depois[0].split():
            prefixo = f"{prefixo} {palavra}".strip()
            if len(prefixo) > 40:
                break
            candidatos.append(prefixo.rstrip("."))
        for valor in reversed(candidatos):
            chave = _sigla_chave(valor)
            if trecho.lastgroup == "ligacao" and len(chave) < 2:
                continue
            tipos = [campo for campo, siglas in chaves.items() if chave in siglas]
            if not tipos:
                continue
            campo = trecho.lastgroup
            if campo == "ligacao":
                preferido = {"do": "departamento", "da": "departamento", "dos": "departamento",
                             "das": "departamento", "em": "planta"}.get(trecho["ligacao"])
                campo = tipos[0] if len(tipos) == 1 else preferido
            if campo in tipos and (trecho["ligacao"] not in {"e", "ou"} or campo in referencias):
                referencias.setdefault(campo, {})[chave] = valor
            break
    return {campo: list(valores.values()) for campo, valores in referencias.items()}


def aplicar_referencias_de_escopo(consulta: ConsultaInventario, pergunta: str,
                                 referencias: dict[str, list[str]]) -> ConsultaInventario:
    texto = _normalizar_texto(pergunta)
    if not referencias or consulta.operacao == "percentual" or _ESCOPO_AMBIGUO.search(texto):
        return consulta
    filtros = consulta.filtros.copy()
    for campo, valores in referencias.items():
        anteriores = [f for f in filtros if f.campo == campo]
        if len(valores) != 1 or len(anteriores) > 1 or (not anteriores and len(filtros) >= 10):
            continue
        chave = _sigla_chave(valores[0])
        filtros = [f for f in filtros if f.campo != campo and not (
            f.campo in {"dominio", "tipo_equipamento"} and f.operador == "igual" and _sigla_chave(f.valor) == chave
            and "inventario" not in texto
        )]
        filtros.append(Filtro(campo=campo, operador="igual", valor=valores[0]))
    tipo = _TIPO_PERGUNTADO.search(texto)
    if tipo and len(filtros) < 10 and all(f.campo != "tipo_equipamento" for f in filtros):
        filtros.append(Filtro(campo="tipo_equipamento", operador="igual", valor=_TIPOS_CONTAGEM[tipo[1]]))
    return consulta.model_copy(update={"filtros": filtros})


def planta_citada(pergunta: str, referencias: dict[str, list[str]]) -> str | None:
    """A única planta citada na pergunta, quando não há comparação entre plantas."""
    plantas = referencias.get("planta") or []
    return plantas[0] if len(plantas) == 1 and not _ESCOPO_AMBIGUO.search(_normalizar_texto(pergunta)) else None


_PALAVRAS_SEM_NOME = {"o", "a", "de", "do", "da", "versao", "version", "programa", "software", "aplicativo"}


def _palavra_no_nome(texto, palavra: str):
    # "Java 8" não é "Java 18", então número precisa aparecer inteiro.
    if re.fullmatch(r"\d+(?:\.\d+)*", palavra):
        return texto.regexp_match(rf"(^|[^0-9]){re.escape(palavra)}([^0-9]|$)")
    return texto.contains(palavra, autoescape=True)


def _versao_na_familia(coluna, pedida: str):
    versao = func.lower(func.trim(coluna))
    return or_(versao == pedida, *(versao.startswith(pedida + fim, autoescape=True) for fim in (".", " ", "-", "+", "_", "(")))


def _condicao_software(filtro: FiltroSoftware, versoes: dict | None = None):
    informado, catalogado = texto_normal(SoftwareInstalado.nome), texto_normal(Software.nome)
    nome = _normalizar_texto(filtro.nome)
    condicao = SoftwareInstalado.deleted_at.is_(None)
    if filtro.comparacao_nome == "igual":
        condicao = and_(condicao, or_(informado == nome, catalogado == nome))
    else:
        palavras = [p for p in nome.split() if p not in _PALAVRAS_SEM_NOME] or nome.split()
        for palavra in palavras:
            opcoes = [_palavra_no_nome(informado, palavra), _palavra_no_nome(catalogado, palavra)]
            # "Chrome 120" traz a versão junto do nome.
            if len(palavras) > 1 and re.fullmatch(r"v?\d+(?:\.\d+)*(?:\.x)?", palavra):
                opcoes.append(_versao_na_familia(SoftwareInstalado.versao, limpar_versao(palavra)))
            condicao = and_(condicao, or_(*opcoes))
    if filtro.versao is None:
        return condicao
    if filtro.comparacao_versao == "igual":
        return and_(condicao, func.lower(func.trim(SoftwareInstalado.versao)) == filtro.versao.lower())
    if filtro.comparacao_versao == "prefixo":
        return and_(condicao, _versao_na_familia(SoftwareInstalado.versao, limpar_versao(filtro.versao)))
    return and_(condicao, SoftwareInstalado.versao.in_((versoes or {}).get(_chave_software(filtro), [])))


def _chave_software(filtro: FiltroSoftware) -> tuple:
    return filtro.nome, filtro.comparacao_nome, filtro.versao, filtro.comparacao_versao


def _versoes_comparadas(db: Session, filtros: list[FiltroSoftware]) -> dict:
    """Resolve "anterior a 120" comparando os números, e não a ordem do texto."""
    achadas = {}
    for filtro in filtros:
        if filtro.versao is None or filtro.comparacao_versao in {"igual", "prefixo"}:
            continue
        instaladas = _consulta_software(db.query(SoftwareInstalado.versao).join(Ativo, Ativo.id == SoftwareInstalado.ativo_id)).filter(
            _condicao_software(filtro.model_copy(update={"versao": None})), SoftwareInstalado.versao.isnot(None)).distinct()
        achadas[_chave_software(filtro)] = [v for v, in instaladas if versao_atende(v, filtro.comparacao_versao, filtro.versao)]
    return achadas


def _consulta_software(consulta):
    return consulta.outerjoin(Software, vinculo_no_escopo(Software, SoftwareInstalado.software_id))


def _instalacoes_do_ativo(filtro: FiltroSoftware, versoes: dict):
    return _consulta_software(select(SoftwareInstalado.id).select_from(SoftwareInstalado)).where(
        SoftwareInstalado.ativo_id == Ativo.id, _condicao_software(filtro, versoes),
    ).correlate(Ativo)


def _existe_software(filtro: FiltroSoftware, versoes: dict):
    instalacoes = _instalacoes_do_ativo(filtro, versoes).exists()
    if filtro.situacao == "instalado":
        return instalacoes
    # Sem qualquer software coletado, não há evidência suficiente para afirmar ausência.
    inventariado = select(SoftwareInstalado.id).where(
        SoftwareInstalado.ativo_id == Ativo.id, SoftwareInstalado.deleted_at.is_(None),
    ).correlate(Ativo).exists()
    if filtro.versao is None:
        return and_(inventariado, ~instalacoes)
    sem_versao = _instalacoes_do_ativo(filtro.model_copy(update={"versao": None}), versoes).where(
        or_(SoftwareInstalado.versao.is_(None), func.trim(SoftwareInstalado.versao) == ""),
    ).exists()
    return and_(inventariado, ~instalacoes, ~sem_versao)


def detalhar_consulta(consulta: ConsultaInventario) -> ConsultaInventario:
    """Lista dos equipamentos por trás de uma contagem, percentual ou cálculo."""
    filtros = consulta.filtros + consulta.filtros_numerador
    usados = [*consulta.atributos, *(f.campo for f in filtros), consulta.medida, consulta.ordenar_por]
    ordem = {}
    if consulta.operacao in {"maior", "menor"}:
        ordem = {"ordenar_por": consulta.medida, "ordem": consulta.operacao}
    return consulta.model_copy(update={
        "operacao": "listar", "medida": None, "agrupar_por": [], "filtros": filtros,
        "atributos": list(dict.fromkeys(campo for campo in usados if campo in ATRIBUTOS)),
        "softwares": consulta.softwares + consulta.softwares_numerador,
        "suprimentos": consulta.suprimentos + consulta.suprimentos_numerador,
        "filtros_numerador": [], "softwares_numerador": [], "suprimentos_numerador": [], **ordem,
    })


_FRASES = {
    "igual": "", "diferente": "diferente de ", "contém": "", "começa_com": "começa com ", "desde": "desde ",
    "antes_de": "antes de ", "ate": "até ", "depois_de": "depois de ", "no_minimo": "no mínimo ",
    "no_maximo": "no máximo ", "maior_que": "acima de ", "menor_que": "abaixo de ",
    "anterior_a": "anterior a ", "a_partir_de": "a partir de ", "acima_de": "acima de ", "prefixo": "",
}


def descrever_filtro(rotulo: str, operador: str, valor: str | None, *, data: bool = False) -> str:
    if operador in {"vazio", "preenchido"}:
        return f"{rotulo}: {'sem cadastro' if operador == 'vazio' else 'preenchido'}"
    return f"{rotulo}: {_FRASES[operador]}{valor_legivel(ler_data(valor)) if data else str(valor).replace('_', ' ')}"


def descrever_consulta(consulta: ConsultaInventario) -> list[str]:
    """Os critérios aplicados, para a pessoa conferir se a pergunta foi entendida."""
    def parte(filtros, softwares, suprimentos):
        textos = [descrever_filtro(ROTULOS[f.campo], f.operador, f.valor, data=f.campo in DATAS) for f in filtros]
        for s in softwares:
            versao = f" versão {_FRASES[s.comparacao_versao]}{s.versao}" if s.versao else ""
            textos.append(f"{'Sem ' if s.situacao == 'ausente' else 'Com '}{s.nome}{versao}")
        for s in suprimentos:
            nome = " ".join(filter(None, (ROTULOS_CATEGORIA.get(s.tipo, "Suprimento"), s.cor)))
            textos.append(f"{nome} {_FRASES[s.operador] or 'em '}{numero_legivel(s.percentual)}%" if s.percentual is not None
                          else f"{nome} com nível lido")
        return textos
    return [*parte(consulta.filtros, consulta.softwares, consulta.suprimentos),
            *parte(consulta.filtros_numerador, consulta.softwares_numerador, consulta.suprimentos_numerador)]


def _aproximar(consulta: ConsultaInventario) -> ConsultaInventario:
    """Troca comparações exatas por nomes e versões que contêm o que foi pedido."""
    def filtros(itens):
        return [f.model_copy(update={"operador": "contém"}) if f.operador == "igual" and f.campo in _APROXIMAVEIS else f for f in itens]

    def softwares(itens):
        return [s.model_copy(update={
            "comparacao_nome": "contém",
            "comparacao_versao": "prefixo" if s.comparacao_versao == "igual" else s.comparacao_versao,
        }) if s.situacao == "instalado" else s for s in itens]
    return consulta.model_copy(update={
        "filtros": filtros(consulta.filtros), "filtros_numerador": filtros(consulta.filtros_numerador),
        "softwares": softwares(consulta.softwares), "softwares_numerador": softwares(consulta.softwares_numerador)})


def _dicas_software(db: Session, consulta: ConsultaInventario, planta_id: int | None, dominios: tuple[str, ...]) -> list[str]:
    """Explica um resultado zerado com o que existe de verdade no inventário coletado."""
    base = _consulta_software(db.query(SoftwareInstalado).join(Ativo, Ativo.id == SoftwareInstalado.ativo_id)).filter(
        SoftwareInstalado.deleted_at.is_(None), Ativo.deleted_at.is_(None), Ativo.dominio.in_(dominios))
    base = aplicar_filtro(base, Ativo, planta_id)
    dicas = []
    for filtro in consulta.softwares + consulta.softwares_numerador:
        if filtro.situacao == "ausente":
            continue
        maquinas = func.count(func.distinct(SoftwareInstalado.ativo_id))
        achados = base.filter(_condicao_software(filtro.model_copy(update={"versao": None, "comparacao_nome": "contém"}))).with_entities(
            SoftwareInstalado.nome, SoftwareInstalado.versao, maquinas,
        ).group_by(SoftwareInstalado.nome, SoftwareInstalado.versao).order_by(maquinas.desc(), SoftwareInstalado.nome).limit(6).all()
        if achados:
            lista = "; ".join(f"{nome} {versao or 'sem versão'} ({n})" for nome, versao, n in achados)
            dicas.append(f"No escopo atual, “{filtro.nome}” aparece assim (equipamentos): {lista}.")
            continue
        nomes = {_normalizar_texto(nome): nome for nome, in base.with_entities(SoftwareInstalado.nome).distinct().limit(5000)}
        if not nomes:
            dicas.append("O agente ainda não coletou programas instalados no escopo atual.")
            continue
        termo = _normalizar_texto(filtro.nome)
        junto = re.sub(r"[^a-z0-9]", "", termo)
        parecidos = [n for n in nomes if junto and junto in re.sub(r"[^a-z0-9]", "", n)]
        por_palavra: dict[str, str] = {}
        for nome in nomes:
            for palavra in nome.split():
                por_palavra.setdefault(palavra, nome)
        for palavra in termo.split():
            parecidos.extend(por_palavra[p] for p in get_close_matches(palavra, por_palavra, n=3, cutoff=0.75))
        parecidos = [nomes[n] for n in dict.fromkeys(parecidos)][:5]
        dicas.append(f"Nenhum programa com “{filtro.nome}” no nome foi coletado no escopo atual."
                     + (f" Parecidos: {', '.join(parecidos)}." if parecidos else ""))
    return dicas


def executar_consulta(db: Session, consulta: ConsultaInventario, planta_id: int | None, dominios: tuple[str, ...],
                      *, inicio: int = 0, tamanho: int | None = None, completo: bool = False) -> dict:
    opcoes = {"inicio": inicio, "tamanho": tamanho, "completo": completo}
    resultado = _executar(db, consulta, planta_id, dominios, **opcoes)
    if "aviso" in resultado:
        return resultado
    observacoes = resultado["observacoes"]
    if not resultado.get("correspondentes", resultado["total"]):
        aproximada = _aproximar(consulta)
        if aproximada != consulta:
            outro = _executar(db, aproximada, planta_id, dominios, **opcoes)
            if outro.get("correspondentes", outro.get("total")):
                outro["observacoes"].insert(0, "Não há correspondência exata. O resultado usa os nomes e versões que contêm o que foi pedido.")
                return {**outro, "criterios": descrever_consulta(aproximada)}
        observacoes.extend(_dicas_software(db, consulta, planta_id, dominios))
    return {**resultado, "criterios": descrever_consulta(consulta)}


def _executar(db: Session, consulta: ConsultaInventario, planta_id: int | None, dominios: tuple[str, ...],
              *, inicio: int, tamanho: int | None, completo: bool) -> dict:
    resultado: dict = {"operacao": consulta.operacao, "agrupar_por": consulta.agrupar_por, "observacoes": []}
    filtros_nomeados = [f for f in consulta.filtros + consulta.filtros_numerador
                        if f.campo in {"planta", "departamento"} and f.operador not in {"vazio", "preenchido"}]
    filtros_planta = [f for f in filtros_nomeados if f.campo == "planta"]
    filtros_departamento = [f for f in filtros_nomeados if f.campo == "departamento"]
    cadastros = {}
    plantas_consultadas = None if planta_id is None else {planta_id}
    if filtros_planta:
        plantas = plantas_catalogadas(db, planta_id)
        for filtro in filtros_planta:
            ids = resolver_cadastro(plantas, filtro)
            if not ids:
                aviso = (f'A planta “{filtro.valor}” não corresponde ao escopo atual. Confira a planta selecionada no topo.'
                         if planta_id is not None else
                         f'Não encontrei a planta “{filtro.valor}”. Confira o nome, a cidade ou a sigla.')
                return {**resultado, "aviso": aviso}
            cadastros[(filtro.campo, filtro.operador, filtro.valor)] = ids
            if filtro in consulta.filtros:
                plantas_consultadas = plantas_consultadas & ids.keys() if plantas_consultadas is not None else set(ids)
    if filtros_departamento:
        departamentos = departamentos_no_escopo(db, plantas_consultadas)
        for filtro in filtros_departamento:
            ids = resolver_cadastro(departamentos, filtro)
            if not ids:
                return {**resultado, "aviso": f'Não encontrei o departamento “{filtro.valor}” nas plantas consultadas. Confira o nome ou a sigla.'}
            cadastros[(filtro.campo, filtro.operador, filtro.valor)] = ids

    if cadastros:
        resultado["cadastros_consultados"] = {campo: sorted({
            nome for (tipo, _, _), ids in cadastros.items() if tipo == campo for nome in ids.values()
        }) for campo in ("planta", "departamento")}

    hostname, classe = HOSTNAME, tipo_do_equipamento()
    campos = {
        "planta": Planta.nome, "departamento": Departamento.nome, "localizacao": Localizacao.nome,
        "categoria": Categoria.nome, "tipo_equipamento": classe, "dominio": cast(Ativo.dominio, String),
        "status": cast(Ativo.status, String), "patrimonio": Ativo.patrimonio, "numero_serie": Ativo.numero_serie,
        "hostname": hostname, "marca": Ativo.marca, "modelo": Ativo.modelo, "inventario_em": AtivoTI.inventario_em,
        "data_aquisicao": Ativo.data_aquisicao, "data_garantia": Ativo.data_garantia,
        **{campo: config[0] for campo, config in ATRIBUTOS.items()},
        "detalhes_hardware": AtivoTI.inventario_json,
        "ano_aquisicao": cast(extract("year", Ativo.data_aquisicao), Integer),
    }
    versoes = _versoes_comparadas(db, consulta.softwares + consulta.softwares_numerador)
    niveis = ler_niveis(db, planta_id, dominios) if consulta.suprimentos or consulta.suprimentos_numerador else []

    def com_suprimento(filtro: FiltroSuprimento):
        return Ativo.id.in_({nivel["ativo_id"] for nivel in niveis if filtro.atende(nivel)})

    def expressao(filtro: Filtro):
        coluna = campos[filtro.campo]
        operador, valor = filtro.operador, filtro.valor
        if operador in {"vazio", "preenchido"}:
            vazio = condicao_vazio(coluna, texto=filtro.campo not in DATAS | NUMERICOS | {"colorida"})
            return vazio if operador == "vazio" else ~vazio
        if filtro.campo in NUMERICOS:
            return condicao_numero(coluna, operador, valor)
        if filtro.campo in DATAS:
            return condicao_data(coluna, operador, valor, com_hora=tem_hora(coluna))
        if filtro.campo in {"planta", "departamento"}:
            chave = Planta.id if filtro.campo == "planta" else Departamento.id
            condicao = chave.in_(cadastros[(filtro.campo, operador, valor)].keys())
        elif filtro.campo == "colorida":
            condicao = coluna.is_(ler_sim_nao(valor))
        elif filtro.campo in OPCOES:
            condicao = coluna.in_([str(getattr(o, "value", o)) for o in escolher_opcao(valor, OPCOES[filtro.campo])])
        elif filtro.campo == "tipo_equipamento":
            tipo = re.sub(r"s$", "", _normalizar_texto(valor))
            if tipo in _TODOS_OS_TIPOS:
                return true()
            if tipo in _MOVEIS:
                classe_movel, categoria = _MOVEIS[tipo]
                return or_(coluna == classe_movel, condicao_texto(Categoria.nome, "contém", categoria))
            if tipo in _DE_INFRA:
                condicao = or_(coluna == _DE_INFRA[tipo], and_(Ativo.dominio != Dominio.INFRA, condicao_texto(Categoria.nome, "contém", re.sub(r"(?<=[rh])e$", "", tipo))))
                return or_(coluna.is_(None), ~condicao) if operador == "diferente" else condicao
            tipos = _TIPOS_EQUIPAMENTO.get(tipo)
            # Servidor, monitor, tablet e outros tipos são categorias do cadastro.
            condicao = coluna.in_(tipos) if tipos else condicao_texto(Categoria.nome, "contém", re.sub(r"(?<=r)e$", "", tipo))
        else:
            return condicao_texto(coluna, operador, valor)
        return or_(coluna.is_(None), ~condicao) if operador == "diferente" else condicao

    base = (
        db.query(Ativo.id).select_from(Ativo)
        .outerjoin(Planta, and_(Planta.id == Ativo.planta_id, Planta.deleted_at.is_(None)))
        .outerjoin(Departamento, vinculo_no_escopo(Departamento, Ativo.departamento_id))
        .outerjoin(Categoria, vinculo_no_escopo(Categoria, Ativo.categoria_id))
        .outerjoin(Localizacao, vinculo_no_escopo(Localizacao, Ativo.localizacao_id))
        .outerjoin(AtivoTI, AtivoTI.ativo_id == Ativo.id)
        .outerjoin(AtivoImpressora, AtivoImpressora.ativo_id == Ativo.id)
        .outerjoin(EstadoMonitorImpressora, EstadoMonitorImpressora.ativo_id == Ativo.id)
        .outerjoin(Fornecedor, vinculo_no_escopo(Fornecedor, Ativo.fornecedor_id))
        .outerjoin(Contrato, vinculo_no_escopo(Contrato, Ativo.contrato_id))
        .outerjoin(Usuario, and_(Usuario.id == Ativo.emprestado_para_id, Usuario.deleted_at.is_(None)))
        .filter(Ativo.deleted_at.is_(None), Ativo.dominio.in_(dominios))
        .filter(*(expressao(filtro) for filtro in consulta.filtros))
        .filter(*(_existe_software(filtro, versoes) for filtro in consulta.softwares))
    )
    base = aplicar_filtro(base, Ativo, planta_id)
    if niveis or consulta.suprimentos or consulta.suprimentos_numerador:
        pedidos = consulta.suprimentos + consulta.suprimentos_numerador
        lidas = {n["ativo_id"] for n in niveis if any(p.model_copy(update={"percentual": None}).atende(n) for p in pedidos)}
        sem_leitura = base.filter(Ativo.dominio == Dominio.IMPRESSORA, Ativo.id.notin_(lidas)).with_entities(func.count(Ativo.id)).scalar()
        if sem_leitura:
            resultado["observacoes"].append(
                f"{sem_leitura} {'impressora está' if sem_leitura == 1 else 'impressoras estão'} sem esse nível lido pelo monitor e não {'aparece' if sem_leitura == 1 else 'aparecem'} no resultado.")
        base = base.filter(*(com_suprimento(filtro) for filtro in consulta.suprimentos))
    total = func.count(Ativo.id)
    if consulta.operacao == "contar" and all(f.campo != "status" for f in consulta.filtros):
        descartados = base.filter(Ativo.status == StatusAtivo.DESCARTADO).with_entities(total).scalar()
        if descartados:
            resultado["observacoes"].append(f"O total inclui {descartados} com status descartado.")
    if consulta.operacao == "listar":
        colunas = ("patrimonio", "hostname", "modelo", "planta", "departamento", "status",
                   "numero_serie", "marca", "categoria", "localizacao", "tipo_equipamento", "dominio")
        selecao = [campos[c].label(c) for c in colunas]
        selecao.extend(ATRIBUTOS[c][0].label(c) for c in consulta.atributos)
        if consulta.ordenar_por:
            coluna_ordem = campos[consulta.ordenar_por]
            base = base.filter(coluna_ordem.isnot(None))
            ordenada = base.order_by(coluna_ordem.asc() if consulta.ordem == "menor" else coluna_ordem.desc(), Ativo.id)
        else:
            ordenada = base.order_by(Ativo.id)
        pagina = ordenada.offset(inicio)
        if not completo:
            pagina = pagina.limit(tamanho or consulta.limite)
        linhas = [dict(linha._mapping) for linha in pagina.with_entities(Ativo.id, *selecao)]
        for linha in linhas:
            for campo in consulta.atributos:
                if campo not in ATRIBUTOS_TI:
                    valor = linha[campo]
                    if campo in OPCOES and valor:
                        valor = str(valor).replace("_", " ")
                    linha[campo] = numero_legivel(valor) if campo in NUMERICOS and valor is not None else valor_legivel(valor)
        instalados = [f for f in consulta.softwares if f.situacao == "instalado"]
        if linhas and instalados:
            evidencias = _consulta_software(db.query(
                SoftwareInstalado.ativo_id, SoftwareInstalado.nome, SoftwareInstalado.versao,
            ).join(Ativo, Ativo.id == SoftwareInstalado.ativo_id)).filter(
                SoftwareInstalado.ativo_id.in_(pagina.with_entities(Ativo.id).statement.correlate(None)),
                or_(*(_condicao_software(f, versoes) for f in instalados)),
            ).distinct().order_by(SoftwareInstalado.ativo_id, SoftwareInstalado.nome, SoftwareInstalado.versao)
            por_ativo = {}
            for id_, nome, versao in evidencias:
                por_ativo.setdefault(id_, []).append({"nome": nome, "versao": versao})
            for linha in linhas:
                linha["softwares"] = por_ativo.get(linha["id"], [])
        if consulta.suprimentos:
            for linha in linhas:
                linha["suprimentos"] = [
                    {"nome": n["nome"], "percentual": n["percentual"], "lido_em": n["lido_em"]} for n in niveis
                    if n["ativo_id"] == linha["id"] and any(f.atende(n) for f in consulta.suprimentos)
                ]
        if consulta.atributos:
            resultado["atributos"] = consulta.atributos
            resultado["rotulos"] = {c: [ATRIBUTOS[c][1], ATRIBUTOS[c][2]] for c in consulta.atributos}
        quantidade = base.with_entities(total).scalar()
        proximo = inicio + len(linhas)
        return {**resultado, "total": quantidade, "equipamentos": linhas,
                "inicio": inicio, "proximo": proximo if linhas and proximo < quantidade else None}

    condicoes = [expressao(f) for f in consulta.filtros_numerador]
    condicoes.extend(_existe_software(f, versoes) for f in consulta.softwares_numerador)
    condicoes.extend(com_suprimento(f) for f in consulta.suprimentos_numerador)
    numerador = func.count(case((and_(*condicoes), 1))) if condicoes else None
    agregada = None
    if consulta.operacao in _AGREGADAS:
        coluna_medida = campos[consulta.medida]
        base = base.filter(coluna_medida.isnot(None))
        agregada = _AGREGADAS[consulta.operacao](coluna_medida)
        resultado["medida"] = ROTULOS[consulta.medida]
        resultado["unidade"] = ATRIBUTOS[consulta.medida][2]
    medidas = (total, numerador) if numerador is not None else (total, agregada) if agregada is not None else (total,)

    def metricas(valores) -> dict:
        n = valores[0]
        if agregada is not None:
            return {"total": n, "valor": round(float(valores[1]), 2) if valores[1] is not None else None}
        if numerador is None:
            return {"total": n}
        return {"total": n, "correspondentes": valores[1], "percentual": round(100 * valores[1] / n, 2) if n else None}

    resultado.update(metricas(base.with_entities(*medidas).one()))
    if consulta.agrupar_por:
        grupos = [campos[c] for c in consulta.agrupar_por]
        ranking = numerador * 1.0 / total if numerador is not None else agregada if agregada is not None else total
        agrupada = base.with_entities(*grupos, *medidas).group_by(*grupos)
        ordenada = agrupada.order_by(ranking.asc() if consulta.ordem == "menor" else ranking.desc(), *grupos)
        linhas = ordenada.all() if completo else ordenada.limit(consulta.limite + 1).all()
        k = len(grupos)
        resultado["grupos"] = [{"valores": [_valor_do_grupo(c, v) for c, v in zip(consulta.agrupar_por, linha[:k], strict=True)], **metricas(linha[k:])}
                               for linha in (linhas if completo else linhas[:consulta.limite])]
        resultado["truncado"] = not completo and len(linhas) > consulta.limite
    return resultado


def _valor_do_grupo(campo: str, valor):
    if campo == "dominio":
        return INVENTARIOS.get(str(valor), valor)
    return valor_legivel(valor) if isinstance(valor, bool) else valor


def resposta_ficha(dados: dict) -> str:
    if not dados["equipamentos"]:
        return "Nenhum equipamento encontrado com esses filtros no escopo atual."
    if dados["total"] > 1 or len(dados["equipamentos"]) > 1:
        return f"Encontrei {dados['total']} equipamentos. Veja as informações disponíveis na lista."
    ativo = dados["equipamentos"][0]
    identificacao = ativo["patrimonio"] or ativo["hostname"] or f"#{ativo['id']}"
    if dados["atributos"] == ["ram_gb"] and ativo["ram_gb"] is not None:
        return f"O ativo {identificacao} tem {ativo['ram_gb']} GB de RAM cadastrados."
    ficha = []
    for campo in dados["atributos"]:
        _, rotulo, unidade = ATRIBUTOS[campo]
        valor = ativo[campo]
        ficha.append(f"{rotulo} · {valor}{unidade}" if valor is not None and valor != "" else f"{rotulo} · sem informação cadastrada")
    return f"Ativo {identificacao}. " + ". ".join(ficha) + "."
