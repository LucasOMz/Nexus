"""Importação de ativos por CSV.

## As três etapas, e por que separadas

```
1. MODELO      a tela mostra as colunas e um exemplo preenchido
2. ANÁLISE     o arquivo é lido e validado — SEM gravar nada
3. IMPORTAÇÃO  backup, e só então a gravação
```

A etapa 2 existe porque **importação é a operação mais destrutiva do
sistema**. Um arquivo com 500 linhas erradas cria 500 ativos errados, e
desfazer isso à mão é pior que não ter importado.

Por isso a análise **não grava**: ela devolve exatamente o que aconteceria —
quantas linhas entram, quais falham e por quê — para a decisão ser tomada
olhando o resultado, e não imaginando.

## O backup antes de gravar

A etapa 3 cria um backup **automaticamente**, antes de tocar no banco. É a
única forma de desfazer uma importação errada — e o único momento em que
ainda dá para fazê-lo.

## As colunas de ligação vêm por NOME

`categoria`, `fornecedor`, `localizacao` e `departamento` são preenchidos com
o **nome**, não com o id. Quem monta a planilha no Excel conhece "Notebook",
não "categoria_id = 7".

O que não existir é **criado** na importação — e a análise avisa quais serão.
Sem isso, quem importa 500 linhas teria antes de cadastrar 30 categorias à
mão, e desistiria.
"""
from __future__ import annotations

import csv
import io
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.enums import (
    Conectividade,
    Dominio,
    FormaAquisicao,
    StatusAtivo,
    TipoImpressao,
    TipoItem,
)
from app.services.smartphones import limpar_imei
from app.services.tipo_equipamento import tipo_movel

log = logging.getLogger("app")

# ---------------------------------------------------------------------------
# As colunas
# ---------------------------------------------------------------------------
# Ordem em que aparecem no modelo. `obrigatoria` define o que a análise cobra.
# A descrição é o que a tela mostra antes de a pessoa abrir o Excel.
COLUNAS: list[tuple[str, bool, str]] = [
    ("patrimonio", True, "Identificação única do bem. É o que vai na etiqueta. Não pode repetir."),
    ("dominio", True, "`computadores`, `impressoras`, `smartphones` ou `infraestrutura`. Define qual ficha técnica a linha usa."),
    ("tipo_item", False, "`ativo` ou `consumivel`. Vazio assume `ativo`."),
    ("numero_serie", False, "Número de série do fabricante."),
    ("modelo", False, "Ex.: Latitude 3420, LaserJet M404."),
    ("marca", False, "Ex.: Dell, HP, Lenovo."),
    ("status", False, "estoque, em_uso, manutencao, reservado, descartado. Vazio assume estoque."),
    ("categoria", False, "NOME da categoria. Se não existir, é criada."),
    ("fornecedor", False, "NOME do fornecedor. Se não existir, é criado."),
    ("localizacao", False, "NOME do local. Se não existir, é criado."),
    ("departamento", False, "NOME do departamento. Se não existir, é criado."),
    ("data_aquisicao", False, "Data da compra, no formato AAAA-MM-DD."),
    ("data_garantia", False, "Fim da garantia, AAAA-MM-DD."),
    ("valor", False, "Valor de compra. Use ponto como decimal: 3499.90"),
    ("forma_aquisicao", False, "comprado ou locado."),
    ("observacoes", False, "Texto livre."),
    ("foto", False, "NÚMERO da foto, como aparece no sistema. Use o id da imagem já enviada. Vazio deixa o ativo sem foto."),
    # --- ficha de TI (só quando dominio = ti) ---
    ("hostname", False, "[TI] Nome da máquina na rede."),
    ("mac_address", False, "[TI] Endereço MAC."),
    ("ip", False, "[TI] Endereço IP."),
    ("so", False, "[TI] Sistema operacional."),
    ("cpu", False, "[TI] Processador."),
    ("ram_gb", False, "[TI] Memória em GB."),
    ("armazenamento_gb", False, "[TI] Disco em GB."),
    # --- ficha de impressora (só quando dominio = impressora) ---
    ("tipo_impressao", False, "[Impressora] laser, jato, termica, matricial, plotter."),
    ("colorida", False, "[Impressora] sim ou nao."),
    ("contador_paginas", False, "[Impressora] Contador atual."),
    ("conectividade", False, "[Impressora] rede, usb, wifi, paralela, serial."),
    ("driver", False, "[Impressora] Nome do driver."),
    # --- ficha de smartphone ---
    ("imei1", False, "[Smartphone] IMEI do aparelho, 15 números. Digite *#06# para ver."),
    ("imei2", False, "[Smartphone] Segundo IMEI, se houver."),
    ("cor", False, "[Smartphone] Cor do aparelho."),
    # --- ficha de infraestrutura ---
    ("tipo", False, "[Infra] switch, roteador, firewall, access point, servidor, storage, nobreak, pdu, camera, gravador, patch panel, rack ou outro."),
    ("nome", False, "[Infra] Como a equipe chama. Ex.: Switch da expedição."),
    ("firmware", False, "[Infra] Versão do sistema do equipamento."),
    ("rack", False, "[Infra] Patrimônio do rack onde está. Cadastre o rack antes ou no mesmo arquivo, acima."),
    ("rack_u", False, "[Infra] Posição no rack, contando de baixo. Ex.: 12"),
    ("altura_u", False, "[Infra] Quantas posições ocupa. No rack, a altura dele. Ex.: 42"),
    ("portas", False, "[Infra] Quantas portas tem."),
    ("suporte_empresa", False, "[Infra] Quem dá suporte."),
    ("suporte_telefone", False, "[Infra] Telefone do suporte."),
    ("suporte_ate", False, "[Infra] Fim do suporte, AAAA-MM-DD."),
]

NOMES = [c[0] for c in COLUNAS]

# Linhas de exemplo do modelo — uma de cada domínio, para o arquivo baixado
# já mostrar os dois formatos sem precisar de explicação à parte.
EXEMPLOS = [
    {
        "patrimonio": "TI-0001", "dominio": "computadores", "tipo_item": "ativo",
        "numero_serie": "SN-ABC123", "modelo": "Latitude 3420", "marca": "Dell",
        "status": "estoque", "categoria": "Notebook", "fornecedor": "Dell Brasil",
        "localizacao": "Escritório Central", "departamento": "TI",
        "data_aquisicao": "2024-03-15", "data_garantia": "2027-03-15",
        "valor": "5499.00", "forma_aquisicao": "comprado",
        "observacoes": "Comprado no lote de renovação",
        "foto": "https://exemplo.com/fotos/notebook.jpg",
        "hostname": "DESK-TI-001", "mac_address": "00:1A:2B:3C:4D:5E",
        "ip": "10.0.0.10", "so": "Windows 11 Pro", "cpu": "i5-1235U",
        "ram_gb": "16", "armazenamento_gb": "512",
    },
    {
        "patrimonio": "IMP-0001", "dominio": "impressoras", "tipo_item": "ativo",
        "numero_serie": "SN-PRN456", "modelo": "LaserJet M404dn", "marca": "HP",
        "status": "em_uso", "categoria": "Impressora", "fornecedor": "HP Brasil",
        "localizacao": "Escritório Central", "departamento": "Administrativo",
        "data_aquisicao": "2023-08-01", "valor": "2199.90",
        "forma_aquisicao": "comprado", "foto": "",
        "ip": "10.0.0.42", "tipo_impressao": "laser", "colorida": "nao",
        "contador_paginas": "48210", "conectividade": "rede",
    },
    {
        "patrimonio": "SM-0001", "dominio": "smartphones", "tipo_item": "ativo",
        "numero_serie": "SN-CEL789", "modelo": "Galaxy A55", "marca": "Samsung",
        "status": "estoque", "categoria": "Celular", "localizacao": "Escritório Central", "departamento": "TI",
        "data_aquisicao": "2026-01-12", "data_garantia": "2027-01-12", "valor": "1899.00",
        "forma_aquisicao": "comprado", "armazenamento_gb": "128", "imei1": "350000000000006", "cor": "Azul",
    },
    {
        "patrimonio": "SW-0001", "dominio": "infraestrutura", "tipo_item": "ativo",
        "numero_serie": "SN-SWT321", "modelo": "Catalyst 9200", "marca": "Cisco", "status": "em_uso", "categoria": "Switch",
        "localizacao": "CPD", "departamento": "TI", "data_garantia": "2028-10-19", "ip": "192.0.2.2",
        "tipo": "switch", "nome": "Switch principal", "altura_u": "1", "portas": "48",
    },
]


def modelo_csv() -> str:
    """O arquivo de exemplo, pronto para abrir no Excel.

    Separador `;` e BOM — o mesmo cuidado dos outros relatórios do sistema:
    com vírgula, o Excel em português junta tudo numa coluna só, e quem
    recebe conclui que o modelo está errado.

    A **segunda linha** é o exemplo preenchido, e não um comentário: quem
    abre o arquivo vê o formato certo sem precisar ler instrução.
    """
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=NOMES, delimiter=";",
                       extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for linha in EXEMPLOS:
        w.writerow(linha)
    return "\ufeff" + buf.getvalue()


def modelo_texto() -> str:
    """O modelo em texto, para a tela mostrar sem precisar baixar."""
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=NOMES, delimiter=";",
                       extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    w.writerow(EXEMPLOS[0])
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Leitura e validação
# ---------------------------------------------------------------------------
@dataclass
class LinhaAnalisada:
    numero: int                       # linha do arquivo (1 = primeira após o cabeçalho)
    dados: dict[str, Any] = field(default_factory=dict)
    erros: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    # O que será criado por não existir — mostrado ANTES de gravar.
    criar: list[str] = field(default_factory=list)
    foto_url: str | None = None

    @property
    def ok(self) -> bool:
        return not self.erros


@dataclass
class Analise:
    linhas: list[LinhaAnalisada] = field(default_factory=list)
    erro_geral: str | None = None
    colunas_faltando: list[str] = field(default_factory=list)
    colunas_desconhecidas: list[str] = field(default_factory=list)

    @property
    def validas(self) -> list[LinhaAnalisada]:
        return [linha for linha in self.linhas if linha.ok]

    @property
    def invalidas(self) -> list[LinhaAnalisada]:
        return [linha for linha in self.linhas if not linha.ok]


def _achar_colunas(cabecalho: list[str]) -> tuple[dict[str, int], list[str], list[str]]:
    """Mapeia o cabeçalho do arquivo para as colunas conhecidas.

    Tolerante a acento, caixa e espaço — quem monta a planilha escreve
    `Número de Série` ou `numero_serie`, e as duas formas devem valer.
    """
    from app.services.conformidade import normalizar

    mapa: dict[str, int] = {}
    for i, bruto in enumerate(cabecalho):
        chave = normalizar(bruto).replace(" ", "_")
        if chave in NOMES:
            mapa[chave] = i

    faltando = [n for n, obrig, _ in COLUNAS if obrig and n not in mapa]
    desconhecidas = [
        h for i, h in enumerate(cabecalho)
        if h.strip() and normalizar(h).replace(" ", "_") not in NOMES
    ]
    return mapa, faltando, desconhecidas


def _texto(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    return v or None


def _data(v: str | None) -> date | None:
    v = _texto(v)
    if not v:
        return None
    # Aceita o que o Excel costuma produzir, além do ISO que pedimos.
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"data inválida: {v!r} (use AAAA-MM-DD)")


def _decimal(v: str | None) -> Decimal | None:
    v = _texto(v)
    if not v:
        return None
    # `1.234,56` é o que sai do Excel em português; `1234.56` é o que pedimos.
    # Aceitar os dois evita que o valor entre errado por causa de separador.
    if "," in v and "." in v:
        v = v.replace(".", "").replace(",", ".")
    elif "," in v:
        v = v.replace(",", ".")
    try:
        return Decimal(v)
    except InvalidOperation as exc:
        raise ValueError(f"valor inválido: {v!r}") from exc


def _inteiro(v: str | None) -> int | None:
    d = _decimal(v)
    return int(d) if d is not None else None


def _booleano(v: str | None) -> bool | None:
    v = _texto(v)
    if v is None:
        return None
    return v.lower() in ("sim", "s", "true", "1", "yes", "y")


_NOMES_DO_INVENTARIO = {"computadores": "ti", "computador": "ti", "impressoras": "impressora", "smartphones": "smartphone",
                         "celular": "smartphone", "celulares": "smartphone", "tablet": "smartphone", "tablets": "smartphone",
                         "infraestrutura": "infra"}


def _enum_seguro(enum_cls: Any, valor: str | None, padrao: Any = None) -> Any:
    if valor is None:
        return padrao
    from app.services.conformidade import normalizar

    alvo = normalizar(valor).replace(" ", "_").replace("-", "_")
    for membro in enum_cls:
        if normalizar(membro.value) == alvo:
            return membro
    raise ValueError(f"valor não reconhecido: {valor!r}")


def abrir_csv(conteudo: bytes) -> tuple[list[str], Any, str | None]:
    """O cabeçalho, o leitor das linhas e, se não deu para ler, o motivo."""
    try:
        texto = conteudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = conteudo.decode("latin-1")

    # Detecta o separador: `;` no Excel em português, `,` no resto.
    primeira = texto.split("\n", 1)[0]
    sep = ";" if primeira.count(";") >= primeira.count(",") else ","
    leitor = csv.reader(io.StringIO(texto), delimiter=sep)
    try:
        return next(leitor), leitor, None
    except StopIteration:
        return [], leitor, "O arquivo está vazio."


def falta_coluna(faltando: list[str]) -> str:
    return f"Faltam colunas obrigatórias: {', '.join(faltando)}. Baixe o modelo para ver o formato esperado."


def analisar(conteudo: bytes, db: Session, planta_id: int | None) -> Analise:
    """Lê e valida o arquivo **sem gravar nada**.

    É a etapa que torna a importação reversível na decisão: quem importa vê
    quantas linhas entram, quais falham e o que será criado — e desiste ainda
    a tempo.
    """
    a = Analise()
    cabecalho, leitor, a.erro_geral = abrir_csv(conteudo)
    if a.erro_geral:
        return a

    mapa, faltando, desconhecidas = _achar_colunas(cabecalho)
    a.colunas_faltando = faltando
    a.colunas_desconhecidas = desconhecidas
    if faltando:
        a.erro_geral = falta_coluna(faltando)
        return a

    # Patrimônios já existentes no banco — para acusar repetição ANTES de
    # tentar gravar e receber o erro do banco linha a linha.
    from app.models.core import Ativo

    existentes = {
        p for (p,) in db.query(Ativo.patrimonio)
        .filter(Ativo.deleted_at.is_(None)).all() if p
    }

    # Séries em uso por linha viva. As de linha excluída ficam de fora: o
    # importar libera o valor antes de gravar.
    series_existentes = {
        s for (s,) in db.query(Ativo.numero_serie)
        .filter(Ativo.deleted_at.is_(None)).all() if s
    }

    vistos: set[str] = set()
    imeis = _imeis_em_uso(db)

    # Ids de imagem que existem — para acusar foto inexistente na PRÉVIA, e
    # não no meio da importação, quando metade já entrou.
    from app.models.core import Imagem

    imagens_existentes = {
        i for (i,) in db.query(Imagem.id).filter(Imagem.deleted_at.is_(None)).all()
    }

    for numero, bruto in enumerate(leitor, start=1):
        # Linha em branco no fim do arquivo é comum e não é erro.
        if not any(c.strip() for c in bruto):
            continue

        linha = LinhaAnalisada(numero=numero)
        def col(nome, padrao=None):
            """Valor da coluna, ou o padrão quando ela não veio."""
            i = mapa.get(nome)
            return bruto[i] if i is not None and i < len(bruto) else padrao

        try:
            patrimonio = _texto(col("patrimonio"))
            if not patrimonio:
                linha.erros.append("`patrimonio` vazio")
            elif patrimonio in vistos:
                linha.erros.append(f"`{patrimonio}` repetido no próprio arquivo")
            elif patrimonio in existentes:
                linha.erros.append(f"`{patrimonio}` já existe no sistema")
            vistos.add(patrimonio or "")

            # --- número de série -------------------------------------------
            #
            # É **o identificador** do ativo desde que a regra mudou, e a
            # prévia não o conferia. Resultado: a tela dizia "5.000 serão
            # importadas" e o INSERT estourava no primeiro duplicado:
            #
            #     UniqueViolation: Key (numero_serie)=(...) already exists
            #
            # A conferência aqui é do série **de linha viva**. A que está em
            # linha excluída não bloqueia: `importar` libera o valor
            # renomeando o detentor (`... (excluído #N)`).
            numero_serie_lido = _texto(col("numero_serie"))
            if numero_serie_lido and numero_serie_lido in series_existentes:
                linha.erros.append(f"série `{numero_serie_lido}` já existe no sistema")

            # O nome da tela e o código antigo (`ti`) valem os dois.
            inventario = _texto(col("dominio"))
            dominio = _enum_seguro(Dominio, _NOMES_DO_INVENTARIO.get((inventario or "").lower(), inventario))
            if dominio is None:
                linha.erros.append("`dominio` vazio (use `computadores`, `impressoras`, `smartphones` ou `infraestrutura`)")

            linha.dados = {
                "patrimonio": patrimonio,
                "dominio": dominio,
                "tipo_item": _enum_seguro(
                    TipoItem,
                    _texto(col("tipo_item")),
                ),
                "status": _enum_seguro(
                    StatusAtivo,
                    _texto(col("status")),
                ),
                "numero_serie": _texto(col("numero_serie")),
                "modelo": _texto(col("modelo")),
                "marca": _texto(col("marca")),
                "data_aquisicao": _data(col("data_aquisicao")),
                "data_garantia": _data(col("data_garantia")),
                "valor": _decimal(col("valor")),
                "forma_aquisicao": _enum_seguro(
                    FormaAquisicao,
                    _texto(col("forma_aquisicao")),
                ),
                "observacoes": _texto(col("observacoes")),
            }
        except ValueError as e:
            linha.erros.append(str(e))

        # --- vínculos por nome -------------------------------------------
        if not linha.erros:
            linha.criar = _resolver_vinculos(linha, col, db, planta_id)

        # --- ficha técnica ------------------------------------------------
        if not linha.erros:
            try:
                linha.dados["ficha"] = _ficha(linha.dados.get("dominio"), col)
            except ValueError as e:
                linha.erros.append(str(e))
        _conferir_imeis(linha, imeis)

        # --- foto ----------------------------------------------------------
        #
        # `foto` é o **id de uma imagem que já está no banco** — o mesmo
        # número que o sistema mostra. Não é URL.
        #
        # A versão anterior tratava como endereço e a baixaria na importação.
        # Isso traria risco de SSRF (alguém apontaria para um serviço interno
        # da rede) e trabalho que não é necessário: as fotos já foram enviadas
        # pelo sistema antes de montar a planilha.
        foto = _texto(col("foto"))
        if foto:
            try:
                foto_id = int(str(foto).strip())
            except ValueError:
                linha.erros.append(
                    f"`foto` deve ser o NÚMERO da imagem ({foto!r} não é número)"
                )
            else:
                if foto_id not in imagens_existentes:
                    linha.erros.append(
                        f"foto {foto_id} não existe — envie a imagem no sistema antes"
                    )
                else:
                    linha.dados["foto_id"] = foto_id

        a.linhas.append(linha)

    return a


def _motivo(erro: Exception) -> str:
    """O que mostrar a quem importa. O erro técnico completo fica no registro do servidor."""
    if isinstance(erro, HTTPException):
        return f"{erro.detail} Nada foi importado."
    if isinstance(erro, IntegrityError):
        repetido = re.search(r"\(([^()]*)\)=\((.*)\) already exists", str(erro.orig))
        if repetido:
            return f"O valor `{repetido[2]}` já existe no sistema e não pode se repetir. Nada foi importado."
    if isinstance(erro, ValueError):
        return f"{erro}. Nada foi importado."
    return "Não foi possível gravar a planilha. Nada foi importado. O motivo está no registro do servidor."


def _imeis_em_uso(db: Session) -> dict[str, str]:
    """IMEI → aparelho que já o usa. Lido uma vez: perguntar a cada linha deixava a planilha grande lenta."""
    from app.models.core import Ativo
    from app.models.smartphone import AtivoSmartphone

    consulta = (select(AtivoSmartphone.imei1, AtivoSmartphone.imei2, Ativo.patrimonio, Ativo.numero_serie)
                .join(Ativo, Ativo.id == AtivoSmartphone.ativo_id).where(Ativo.deleted_at.is_(None)))
    return {imei: patrimonio or serie or "" for um, dois, patrimonio, serie in db.execute(consulta) for imei in (um, dois) if imei}


def _conferir_imeis(linha: LinhaAnalisada, em_uso: dict[str, str]) -> None:
    ficha = linha.dados.get("ficha")
    if not linha.ok or not ficha:
        return
    # Em conjunto: o mesmo número nos dois campos do aparelho não é outro aparelho.
    meus = {imei for imei in (ficha.get("imei1"), ficha.get("imei2")) if imei}
    linha.erros += [f"IMEI {imei} já cadastrado no aparelho {em_uso[imei]}." for imei in sorted(meus & em_uso.keys())]
    if linha.ok:
        em_uso.update(dict.fromkeys(meus, linha.dados["patrimonio"]))


def _resolver_vinculos(linha: LinhaAnalisada, col: Any, db: Session,
                       planta_id: int | None) -> list[str]:
    """Liga categoria/fornecedor/local/departamento por NOME.

    O que existir é vinculado; o que não existir entra na lista `criar`, que a
    tela mostra antes de gravar. Criar direto, sem avisar, encheria o cadastro
    de duplicata de digitação — `Notbook` e `Notebook` virariam duas
    categorias.
    """
    from app.models.core import Categoria, Departamento, Fornecedor, Localizacao

    criar: list[str] = []
    pares = [
        ("categoria", Categoria, Categoria.nome, "categoria_id"),
        ("fornecedor", Fornecedor, Fornecedor.nome, "fornecedor_id"),
        ("localizacao", Localizacao, Localizacao.nome, "localizacao_id"),
        ("departamento", Departamento, Departamento.nome, "departamento_id"),
    ]

    from app.services.conformidade import normalizar

    for chave, modelo, campo, destino in pares:
        nome = _texto(col(chave))
        if not nome:
            continue
        # Só o que vale nesta planta: o dela ou o antigo, sem planta.
        vivos = db.query(modelo).filter(modelo.deleted_at.is_(None))
        if planta_id is not None:
            vivos = vivos.filter(or_(modelo.planta_id == planta_id, modelo.planta_id.is_(None))).order_by(modelo.planta_id.is_(None))
        achado = vivos.filter(campo == nome).first()
        if achado:
            linha.dados[destino] = achado.id
            continue
        # Procura sem diferenciar acento/caixa antes de decidir criar.
        for m in vivos.all():
            if normalizar(getattr(m, "nome", "")) == normalizar(nome):
                linha.dados[destino] = m.id
                linha.avisos.append(
                    f"`{nome}` casou com `{m.nome}` já cadastrado (acento/caixa)"
                )
                achado = m
                break
        if not achado:
            linha.dados[f"novo_{chave}"] = (nome, planta_id)
            criar.append(f"{chave}: {nome}")

    return criar


def _ficha(dominio: Any, col: Any) -> dict[str, Any] | None:
    """Os campos da ficha técnica, conforme o domínio da linha."""

    nome = getattr(dominio, "value", dominio)

    if nome == "ti":
        return {
            "hostname": _texto(col("hostname")),
            "mac_address": _texto(col("mac_address")),
            "ip": _texto(col("ip")),
            "so": _texto(col("so")),
            "cpu": _texto(col("cpu")),
            "ram_gb": _inteiro(col("ram_gb")),
            "armazenamento_gb": _inteiro(col("armazenamento_gb")),
        }
    if nome == "impressora":
        return {
            "ip": _texto(col("ip")),
            "hostname": _texto(col("hostname")),
            "driver": _texto(col("driver")),
            "tipo_impressao": _enum_seguro(TipoImpressao, _texto(col("tipo_impressao"))),
            "colorida": _booleano(col("colorida")),
            "contador_paginas": _inteiro(col("contador_paginas")),
            "conectividade": _enum_seguro(Conectividade, _texto(col("conectividade"))),
        }
    if nome == "smartphone":
        return {
            "tipo": tipo_movel(_texto(col("categoria")), _texto(col("modelo")), _texto(col("marca"))) or "smartphone",
            "imei1": limpar_imei(_texto(col("imei1"))), "imei2": limpar_imei(_texto(col("imei2"))), "so": _texto(col("so")),
            "cor": _texto(col("cor")), "armazenamento_gb": _inteiro(col("armazenamento_gb")),
        }
    if nome == "infra":
        return _ficha_infra(col)
    return None


def _ficha_infra(col: Any) -> dict[str, Any]:
    from app.services import infraestrutura as infra

    pedido = (_texto(col("tipo")) or "").lower().replace("â", "a").replace(" ", "_").replace("-", "_")
    tipo = pedido if pedido in infra.TIPOS else infra.tipo_infra(
        " ".join(filter(None, (_texto(col("tipo")), _texto(col("categoria"))))), _texto(col("modelo")), _texto(col("marca"))) or "outro"
    portas = _inteiro(col("portas")) if tipo in infra.COM_PORTAS else None
    return {
        "tipo": tipo, "nome": _texto(col("nome")) or _texto(col("hostname")), "ip": infra.limpar_ip(_texto(col("ip"))),
        "mac": infra.limpar_mac(_texto(col("mac_address"))), "firmware": _texto(col("firmware")),
        # O patrimônio do rack vira o vínculo na gravação.
        "rack": _texto(col("rack")), "rack_u": _inteiro(col("rack_u")),
        "altura_u": _inteiro(col("altura_u")) or (infra.ALTURA_PADRAO_RACK if tipo == "rack" else None),
        "suporte_empresa": _texto(col("suporte_empresa")), "suporte_telefone": _texto(col("suporte_telefone")),
        "suporte_ate": _data(col("suporte_ate")), "dados": infra.limpar_dados(tipo, {"portas": portas}) if portas else None,
    }


# ---------------------------------------------------------------------------
# A gravação
# ---------------------------------------------------------------------------
def importar(conteudo: bytes, db: Session, planta_id: int | None,
             usuario: Any = None) -> dict[str, Any]:
    """Grava o arquivo, **criando um backup antes**.

    ## Por que o backup não é opcional

    Importação é a operação mais destrutiva do sistema: um arquivo com 500
    linhas erradas cria 500 ativos errados de uma vez, e desfazer à mão é pior
    que não ter importado.

    O backup é a única forma de voltar atrás — e este é o último instante em
    que dá para fazê-lo. Por isso ele acontece **antes** da primeira gravação,
    e não depois: se falhar, nada foi tocado.

    ## Por que reanalisa em vez de receber o resultado da análise

    Entre a prévia e a confirmação o mundo muda: alguém pode ter cadastrado o
    mesmo patrimônio noutra aba. Reanalisar garante que o que entra é o que
    foi validado **agora** — e não uma decisão tomada minutos antes.

    ## Uma transação só

    Tudo entra junto ou nada entra. Importação parcial é pior que importação
    nenhuma: quem importa não sabe onde parou, e reimportar duplicaria o que
    já passou.
    """
    from app.services import backup_service

    analise = analisar(conteudo, db, planta_id)
    if analise.erro_geral:
        return {"ok": False, "mensagem": analise.erro_geral, "criados": 0}

    validas = analise.validas
    if not validas:
        return {
            "ok": False, "criados": 0,
            "mensagem": "Nenhuma linha válida para importar.",
            "invalidas": len(analise.invalidas),
        }

    # --- backup ---------------------------------------------------------
    try:
        backup = backup_service.criar_backup(motivo="pre-importacao")
    except Exception as e:  # noqa: BLE001
        return {
            "ok": False, "criados": 0,
            "mensagem": (
                f"Não foi possível criar o backup antes de importar "
                f"({type(e).__name__}). A importação foi cancelada — sem "
                "backup não há como desfazer."
            ),
        }

    from app.core.planta import exigir_planta
    from app.models.core import Ativo, Categoria, Departamento, Fornecedor, Localizacao
    from app.models.enums import StatusAtivo, TipoItem
    from app.models.impressora import AtivoImpressora
    from app.models.infraestrutura import AtivoInfra
    from app.models.smartphone import AtivoSmartphone
    from app.models.ti import AtivoTI
    from app.services import unicidade
    from app.services.infraestrutura import conferir_vaga

    MODELO_POR_CHAVE = {
        "categoria": Categoria, "fornecedor": Fornecedor,
        "localizacao": Localizacao, "departamento": Departamento,
    }

    planta = exigir_planta(db, planta_id, "importar ativos")
    criados: list[str] = []
    novos_vinculos: dict[tuple[str, str], int] = {}

    try:
        for linha in validas:
            d = dict(linha.dados)
            ficha = d.pop("ficha", None)
            d.pop("novo_categoria", None)
            d.pop("novo_fornecedor", None)
            d.pop("novo_localizacao", None)
            d.pop("novo_departamento", None)

            # --- cria o que não existia, uma vez só ----------------------
            for chave, modelo in MODELO_POR_CHAVE.items():
                novo = linha.dados.get(f"novo_{chave}")
                if not novo:
                    continue
                nome = novo[0]

                # ## A chave inclui o TIPO, não só o nome
                #
                # Antes o mapa era `dict[str, int]` com o nome como chave, e
                # **os quatro cadastros dividiam o mesmo mapa**. Como existem
                # nomes repetidos entre tabelas diferentes — "Financeiro" e
                # "Diretoria" são localização E departamento — o segundo
                # reaproveitava o id do primeiro:
                #
                #     localizacao "Financeiro"   -> id 5
                #     departamento "Financeiro"  -> achou no mapa -> usou id 5
                #     INSERT em ativos -> departamento_id=5 (é uma LOCALIZAÇÃO)
                #
                #     ForeignKeyViolation: Key (departamento_id)=(5) is not
                #     present in table "departamentos"
                #
                # Com a chave composta, cada tabela tem o seu mapa.
                vinculo = (chave, nome)

                # Reaproveita o que outra LINHA do mesmo arquivo já criou —
                # sem isto, 40 ativos com "Notebook" criariam 40 categorias.
                if vinculo in novos_vinculos:
                    d[f"{chave}_id"] = novos_vinculos[vinculo]
                    continue

                # O cadastro nasce na planta dos ativos: sem planta, não
                # apareceria na lista dela. A categoria leva também o
                # inventário, senão a de impressora apareceria em Computadores.
                argumentos: dict = {"nome": nome, "planta_id": planta}
                if "dominio" in modelo.__table__.columns and d.get("dominio") is not None:
                    argumentos["dominio"] = d["dominio"]

                # Um cadastro excluído com o mesmo nome não prende o nome.
                unicidade.liberar(db, modelo, "nome", nome, limite=modelo.nome.type.length)
                obj = modelo(**argumentos)
                db.add(obj)
                db.flush()
                novos_vinculos[vinculo] = obj.id
                d[f"{chave}_id"] = obj.id

            d.setdefault("tipo_item", TipoItem.ATIVO)
            d.setdefault("status", StatusAtivo.ESTOQUE)
            d["planta_id"] = planta

            # --- libera os valores únicos presos em linhas excluídas --------
            #
            # ## O erro que isto resolve
            #
            #     UniqueViolation: duplicate key value violates unique
            #     constraint "ix_ativos_numero_serie"
            #     Key (numero_serie)=(UW9KYKEML) already exists
            #
            # A validação (`analisar`) ignora linhas com `deleted_at`, porque
            # um ativo excluído não deveria contar como "já existe". Mas o
            # **índice único não ignora**: ele cobre todas as linhas, inclusive
            # as excluídas.
            #
            # Resultado: a prévia dizia que estava livre, e o INSERT estourava.
            # Foi o que aconteceu depois de excluir em lote e reimportar o
            # mesmo arquivo.
            #
            # `liberar` renomeia o detentor excluído para `VALOR (excluído #id)`
            # — o histórico continua legível, e o valor volta a estar livre.
            for campo in ("numero_serie", "patrimonio"):
                valor = d.get(campo)
                if valor:
                    unicidade.liberar(db, Ativo, campo, valor)

            ativo = Ativo(**{k: v for k, v in d.items() if hasattr(Ativo, k)})
            db.add(ativo)
            db.flush()

            if ficha:
                limpa = {k: v for k, v in ficha.items() if v is not None}
                if limpa:
                    if getattr(ativo.dominio, "value", ativo.dominio) == "ti":
                        db.add(AtivoTI(ativo_id=ativo.id, **limpa))
                    elif ativo.dominio == Dominio.INFRA:
                        rack = limpa.pop("rack", None)
                        aparelho = AtivoInfra(ativo_id=ativo.id, **limpa)
                        if rack:
                            onde = db.scalar(select(Ativo.id).where(Ativo.patrimonio == rack, Ativo.deleted_at.is_(None)))
                            if onde is None:
                                raise ValueError(f"rack {rack} não encontrado, na linha do {ativo.patrimonio}")
                            conferir_vaga(db, ativo, onde, aparelho.rack_u, aparelho.altura_u)
                            aparelho.rack_id = onde
                        else:
                            aparelho.rack_u = None
                        db.add(aparelho)
                        db.flush()
                    elif ativo.dominio == Dominio.SMARTPHONE:
                        db.add(AtivoSmartphone(ativo_id=ativo.id, **limpa))
                    else:
                        db.add(AtivoImpressora(ativo_id=ativo.id, **limpa))

            criados.append(ativo.patrimonio)

        db.commit()
    except Exception as e:  # noqa: BLE001
        db.rollback()
        log.exception("importação de ativos falhou")
        return {
            "ok": False, "criados": 0, "mensagem": _motivo(e),
            "backup": backup.get("arquivo") or backup.get("nome"),
        }

    return {
        "ok": True,
        "criados": len(criados),
        "patrimonios": criados[:50],
        "ignoradas": len(analise.invalidas),
        "vinculos_criados": len(novos_vinculos),
        "backup": backup.get("arquivo") or backup.get("nome"),
        "mensagem": (
            f"{len(criados)} ativo(s) importado(s). "
            f"{len(analise.invalidas)} linha(s) inválida(s) foram ignoradas."
        ),
    }
