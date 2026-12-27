"""Busca global — acha ativo, produto, usuário e planta num só lugar.

## Por que um serviço separado

A busca é a mesma para qualquer origem; o que muda é **quais campos** de cada
tabela valem a pena pesquisar. Manter isso aqui permite testar a regra sem
subir a API, e deixa o router só com o transporte.

## Por que não usar um `LIKE` gigante

Cada entidade tem campos que fazem sentido (patrimônio, número de série) e
outros que não (o texto de uma observação). Buscar em tudo devolveria ruído —
o objetivo é achar em poucos resultados, não listar meia tabela.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.models.core import Ativo, Localizacao, Planta, Produto, Transferencia, Usuario
from app.models.impressora import AtivoImpressora
from app.models.infraestrutura import AtivoInfra
from app.models.smartphone import AtivoSmartphone, LinhaMovel
from app.models.software import Software
from app.models.ti import AtivoTI
from app.services import campos_extras, donos, linhas

# Quantos resultados por grupo. A busca mostra os primeiros de cada tipo; quem
# quer a lista completa vai para a tela do módulo.
POR_GRUPO = 5

# Abaixo disto a busca não roda: uma letra sozinha casaria com quase tudo e
# devolveria uma lista inútil, além de varrer a tabela à toa.
MINIMO = 2


@dataclass
class Achado:
    """Um resultado. `rota` é o endereço para onde clicar leva."""

    grupo: str
    titulo: str
    detalhe: str
    rota: str
    icone: str = ""


@dataclass
class Resultado:
    termo: str
    grupos: dict[str, list[Achado]] = field(default_factory=dict)
    # Quantos existem de fato em cada grupo (a lista mostra só os primeiros).
    totais: dict[str, int] = field(default_factory=dict)
    # Quantos ativos em cada inventário, para "ver todos" abrir a lista certa.
    por_inventario: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(len(v) for v in self.grupos.values())

    def para_dict(self) -> dict[str, Any]:
        return {
            "termo": self.termo,
            "por_inventario": self.por_inventario,
            "total": self.total,
            "grupos": [
                {
                    "nome": nome,
                    "total": self.totais.get(nome, len(itens)),
                    "itens": [
                        {"titulo": a.titulo, "detalhe": a.detalhe, "rota": a.rota, "icone": a.icone}
                        for a in itens
                    ],
                }
                for nome, itens in self.grupos.items()
                if itens
            ],
        }


def _contem(coluna, termo: str):
    """`LIKE %termo%` que funciona em texto e em número.

    Alguns campos são numéricos (o patrimônio pode virar int em alguns
    bancos). `cast` para texto evita erro de tipo — sem ele, buscar "123"
    estoura no Postgres.
    """
    return cast(coluna, String).ilike(f"%{termo}%")


def _detalhe_do_ativo(a, termo: str) -> str:
    """Linha de apoio do resultado, com o hostname em primeiro quando casou.

    A ordem responde à pergunta que a pessoa faz ao olhar a lista: "por que
    este apareceu?". Se ela digitou o hostname, ele tem que estar à vista —
    caso contrário o resultado parece aleatório, mesmo estando certo.
    """
    host = (getattr(a, "hostname", None) or "").strip()
    alvo = (termo or "").strip().lower()
    casou_no_host = bool(alvo and host and alvo in host.lower())

    campos = [host, a.modelo, a.numero_serie, a.marca] if casou_no_host else [
        a.modelo, a.numero_serie, a.marca, host,
    ]
    return " · ".join(x for x in campos if x)


STATUS_ROTULO = {
    "estoque": "Estoque", "reservado": "Reservado", "em_uso": "Em uso",
    "manutencao": "Em manutenção", "descartado": "Descartado", "emprestado": "Emprestado",
}
_EM_ANDAMENTO = ("aguardando_destino", "aguardando_admin", "em_transito")


def _palavras(termo: str) -> list[str]:
    """As palavras do termo, sem repetir; uma palavra solta de 1 letra não filtra."""
    vistas: list[str] = []
    for p in termo.split():
        if p.lower() not in (v.lower() for v in vistas) and (len(p) >= 2 or len(termo.split()) == 1):
            vistas.append(p)
    return vistas or [termo]


def _titulo_do_ativo(a) -> str:
    base = a.patrimonio or getattr(a, "hostname", None) or f"Ativo {a.id}"
    nome = " ".join(x for x in (a.marca, a.modelo) if x)
    return f"{base} · {nome}" if nome and nome != base else base


def _em_transito(db: Session, ids: list[int]) -> dict[int, str]:
    """Origem → destino dos ativos que estão sendo transferidos."""
    if not ids:
        return {}
    saida: dict[int, str] = {}
    pendentes = (
        db.query(Transferencia)
        .filter(Transferencia.ativo_id.in_(ids), or_(
            Transferencia.status.in_(_EM_ANDAMENTO),
            and_(Transferencia.status == "aprovada", Transferencia.requer_envio.is_(True)),
        ))
        .order_by(Transferencia.id.desc())
        .all()
    )
    for t in pendentes:
        if t.ativo_id in saida:
            continue
        origem = t.planta_origem.nome if t.planta_origem else "?"
        destino = t.planta_destino.nome if t.planta_destino else "?"
        saida[t.ativo_id] = f"{origem} → {destino}"
    return saida


def _linha_do_ativo(a, termo: str, transito: str | None = None, pessoa: str | None = None, *, completo: bool = True) -> str:
    """Situação · com quem · onde — o que se pergunta ao procurar um ativo.

    Se o termo casou num campo técnico (hostname, IP, série), ele vem antes:
    sem isso, a pessoa não entende por que aquele resultado apareceu.
    """
    alvo = (termo or "").strip().lower()
    ti = getattr(a, "ti", None)
    imp = getattr(a, "impressora", None)
    infra = getattr(a, "infra", None)
    host = (getattr(ti, "hostname", None) or getattr(imp, "hostname", None) or getattr(infra, "nome", None) or "").strip()
    email = getattr(getattr(a, "smartphone", None), "email_dono", None) if completo else None
    ip = (getattr(ti, "ip", None) or getattr(imp, "ip", None) or getattr(infra, "ip", None) or "").strip()
    tecnico = next((v for v in (host, ip, a.numero_serie, email) if alvo and v and alvo in v.lower()), None)
    if completo and not tecnico:
        tecnico = campos_extras.achado(a, alvo)
    if transito:
        partes = [tecnico, "Em trânsito", transito]
    else:
        status = str(getattr(a.status, "value", a.status) or "")
        local = a.localizacao.nome if getattr(a, "localizacao", None) else None
        partes = [tecnico, STATUS_ROTULO.get(status, status), pessoa, local]
        if not tecnico and not pessoa and not local:
            # Nada além da situação: completa com o que ajuda a distinguir.
            partes.append(_detalhe_do_ativo_sem_modelo(a, host))
    return " · ".join(dict.fromkeys(x for x in partes if x))


def _detalhe_do_ativo_sem_modelo(a, host: str) -> str:
    return " · ".join(x for x in (host, a.numero_serie) if x)


def buscar(
    db: Session, termo: str, planta_id: int | None = None, *, permissoes: dict | None = None,
    ver_usuarios: bool = True, ver_plantas: bool | None = None,
) -> Resultado:
    """Procura o termo nas entidades visíveis.

    `planta_id` restringe aos ativos da planta do usuário. `None` = todas
    (administrador). Sem este filtro, alguém de uma planta veria o patrimônio
    de outra pela busca — que é justamente o que o multi-tenant evita.
    """
    limpo = (termo or "").strip()
    r = Resultado(termo=limpo)
    if len(limpo) < MINIMO:
        return r

    # --- Ativos -----------------------------------------------------------
    # Cada palavra precisa casar em algum campo: "dell 5440" acha o "Dell
    # Latitude 5440", e "latitude ana" acha o Latitude que está com a Ana.
    pessoa = aliased(Usuario)
    q = (
        db.query(Ativo)
        .filter(Ativo.deleted_at.is_(None))
        .outerjoin(AtivoTI, AtivoTI.ativo_id == Ativo.id)
        .outerjoin(AtivoImpressora, AtivoImpressora.ativo_id == Ativo.id)
        .outerjoin(AtivoSmartphone, AtivoSmartphone.ativo_id == Ativo.id)
        .outerjoin(AtivoInfra, AtivoInfra.ativo_id == Ativo.id)
        .outerjoin(pessoa, pessoa.id == Ativo.emprestado_para_id)
        .outerjoin(Localizacao, Localizacao.id == Ativo.localizacao_id)
    )
    if planta_id is not None:
        q = q.filter(Ativo.planta_id == planta_id)
    if permissoes is not None:
        inventarios = permissoes["inventarios"]
        q = q.filter(Ativo.dominio.in_(inventarios if "ativos" in permissoes["modulos"] else []))
    # No acesso só a dados básicos, estes campos não aparecem na ficha nem aqui.
    restrito = bool(permissoes and permissoes.get("dados_basicos"))
    extras = [] if restrito else campos_extras.condicoes_de_busca(db)
    por_palavra = []
    for palavra in _palavras(limpo):
        por_palavra.append(or_(
            _contem(Ativo.patrimonio, palavra),
            _contem(Ativo.numero_serie, palavra),
            _contem(Ativo.modelo, palavra),
            _contem(Ativo.marca, palavra),
            # O HOSTNAME não está no ativo: vive na ficha técnica, em TI
            # ou em impressora. Sem as duas junções, buscar "NTAT" não
            # achava nada — e é por esse nome que a máquina é conhecida
            # na rede, mais do que pelo patrimônio.
            _contem(AtivoTI.hostname, palavra),
            _contem(AtivoImpressora.hostname, palavra),
            _contem(AtivoTI.ip, palavra),
            _contem(AtivoImpressora.ip, palavra),
            _contem(AtivoInfra.nome, palavra),
            _contem(AtivoInfra.ip, palavra),
            _contem(AtivoInfra.mac, palavra),
            # Pessoa e sala: "o notebook da Ana", "o que tem na sala 204".
            _contem(Ativo.ultimo_usuario, palavra),
            _contem(pessoa.nome, palavra),
            _contem(donos.RESPONSAVEL, palavra),
            _contem(Localizacao.nome, palavra),
            *([] if restrito else [_contem(AtivoSmartphone.email_dono, palavra), *(_contem(c, palavra) for c in extras)]),
        ))
    casa = [and_(*por_palavra)]
    # Número de telefone ou IMEI: costuma vir com espaço, traço e parênteses.
    numero = linhas.numero_da_busca(limpo)
    numero = numero if numero and len(numero) >= 4 else None
    if numero:
        casa.append(Ativo.id.in_(select(LinhaMovel.ativo_id).where(
            LinhaMovel.deleted_at.is_(None), LinhaMovel.ativo_id.is_not(None), LinhaMovel.numero.contains(numero))))
        casa.append(Ativo.id.in_(select(AtivoSmartphone.ativo_id).where(
            or_(AtivoSmartphone.imei1.contains(numero), AtivoSmartphone.imei2.contains(numero)))))
    q = q.filter(or_(*casa))
    por_inventario = {d.value: n for d, n in q.with_entities(Ativo.dominio, func.count(func.distinct(Ativo.id))).group_by(Ativo.dominio)}
    # Patrimônio idêntico ao digitado vem primeiro: quem digita "PAT-1047"
    # quer aquele, não o PAT-10470.
    exato = func.lower(func.coalesce(Ativo.patrimonio, "")) == limpo.lower()
    ativos = q.order_by(exato.desc(), Ativo.patrimonio).limit(POR_GRUPO).all()
    transito = _em_transito(db, [a.id for a in ativos])
    quem = donos.nomes(db, ativos)
    r.totais["Ativos"] = sum(por_inventario.values())
    r.por_inventario = por_inventario
    r.grupos["Ativos"] = [
        Achado(
            grupo="Ativos",
            titulo=_titulo_do_ativo(a),
            detalhe=_linha_do_ativo(a, limpo, transito.get(a.id), quem[a.id], completo=not restrito),
            rota=f"#/ativos?id={a.id}",
            icone={"impressora": "print", "smartphone": "celular", "infra": "server"}.get(a.dominio.value, "ativos"),
        )
        for a in ativos
    ]

    # --- Linhas de celular ------------------------------------------------
    if permissoes is None or (
            "ativos" in permissoes["modulos"] and "smartphone" in permissoes["inventarios"] and not restrito):
        casou = (or_(LinhaMovel.numero.contains(numero), LinhaMovel.chip_final.contains(numero)) if numero
                 else _contem(LinhaMovel.operadora, limpo))
        q_linhas = linhas.consulta(planta_id).where(casou)
        r.totais["Linhas"] = db.scalar(
            q_linhas.with_only_columns(func.count(LinhaMovel.id), maintain_column_froms=True)) or 0
        achadas = linhas.listar(db, q_linhas, limite=POR_GRUPO)
        r.grupos["Linhas"] = [
            Achado(grupo="Linhas", titulo=linhas.fmt_numero(i["numero"]),
                   detalhe=" · ".join(filter(None, [i["operadora"], i["chip_final"] and f"Chip final {i['chip_final']}",
                                                      i["aparelho"]["codigo"] if i["aparelho"] else "Sem aparelho", i["com_quem"]])),
                   rota=f"#/linhas?busca={i['numero']}", icone="chip")
            for i in achadas]

    # --- Produtos ---------------------------------------------------------
    # `sku` é o código do produto; `nome` é o que se digita no dia a dia.
    estoque = db.query(Produto)
    if permissoes is not None:
        estoque = estoque.filter(Produto.dominio.in_(inventarios if "produtos" in permissoes["modulos"] else []))
    produtos = (
        estoque.filter(
            Produto.deleted_at.is_(None),
            or_(_contem(Produto.nome, limpo), _contem(Produto.sku, limpo)),
        )
        .order_by(Produto.nome)
        .limit(POR_GRUPO)
        .all()
    )
    r.grupos["Produtos"] = [
        Achado(
            grupo="Produtos",
            titulo=p.nome,
            detalhe=f"SKU {p.sku}" if p.sku else "",
            rota=f"#/produtos?busca={quote(p.nome or '')}&inventario={p.dominio.value}",
            icone="produtos",
        )
        for p in produtos
    ]

    # --- Software e licenças ---------------------------------------------
    # ## O que NÃO é pesquisado
    #
    # A chave da licença **não entra**. Indexá-la transformaria a busca num
    # vazamento: bastaria digitar quatro caracteres para descobrir a chave de
    # qualquer licença, sem passar pelo endpoint de revelação, sem exigir a
    # permissão e **sem deixar rastro na auditoria**.
    #
    # Busca-se o nome do produto e o fabricante — que é o que a pessoa sabe.
    catalogo = db.query(Software)
    if permissoes is not None and "software" not in permissoes["modulos"]:
        catalogo = catalogo.filter(False)
    softwares = (
        catalogo.filter(
            Software.deleted_at.is_(None),
            or_(
                _contem(Software.nome, limpo),
                _contem(Software.fabricante, limpo),
                _contem(Software.categoria, limpo),
            ),
        )
        .order_by(Software.nome)
        .limit(POR_GRUPO)
        .all()
    )
    r.grupos["Software"] = [
        Achado(
            grupo="Software",
            titulo=s.nome,
            detalhe=s.fabricante or "",
            rota="#/software",
            icone="software",
        )
        for s in softwares
    ]

    # --- Usuários ---------------------------------------------------------
    # Lista de contas é da administração: para os demais, a busca não vira um
    # catálogo de nomes e e-mails da empresa.
    usuarios = [] if not ver_usuarios else (
        db.query(Usuario)
        .filter(
            Usuario.deleted_at.is_(None),
            or_(_contem(Usuario.nome, limpo), _contem(Usuario.email, limpo)),
        )
        .order_by(Usuario.nome)
        .limit(POR_GRUPO)
        .all()
    )
    r.grupos["Usuários"] = [
        Achado(
            grupo="Usuários",
            titulo=u.nome,
            detalhe=u.email or "",
            rota="#/admin?aba=usuarios",
            icone="user",
        )
        for u in usuarios
    ]

    # --- Plantas (só para quem vê todas) ---------------------------------
    # Quem está preso a uma planta não ganha resultado de planta: não teria o
    # que fazer com ele.
    if (planta_id is None) if ver_plantas is None else ver_plantas:
        plantas = (
            db.query(Planta)
            .filter(
                Planta.deleted_at.is_(None),
                or_(_contem(Planta.nome, limpo), _contem(Planta.sigla, limpo)),
            )
            .order_by(Planta.sigla)
            .limit(POR_GRUPO)
            .all()
        )
        r.grupos["Plantas"] = [
            Achado(
                grupo="Plantas",
                titulo=f"{p.sigla} — {p.nome}",
                detalhe="",
                rota="#/admin?aba=plantas",
                icone="plantas",
            )
            for p in plantas
        ]

    return r
