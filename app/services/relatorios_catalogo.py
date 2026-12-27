"""Catálogo de relatórios: cada um devolve o mesmo formato.

A tela de Relatórios mostra qualquer relatório com as mesmas peças —
composição (barra empilhada), ranking (barras), destaques e tabela — e a
exportação (PDF, Excel, CSV) e o envio agendado usam só a tabela. Por isso
cada relatório é uma função ``(db, user, planta_id, params) -> dict`` e não
uma rota: a rota, a exportação e o agendador chamam a mesma função.

Os parâmetros aceitos (todos opcionais):

* ``dominio`` — inventário (ti, impressora...), validado contra o acesso;
* ``agrupar`` — chave de agrupamento, entre as que o relatório oferece;
* ``categorias`` / ``departamentos`` — listas de ids;
* ``inicio`` / ``fim`` — período, em ISO (data);
* ``dias`` — janela dos relatórios de vencimento.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import Row, func
from sqlalchemy.orm import Session, lazyload, selectinload

from app.core.permissoes import eh_admin, permissoes_efetivas, pode_inventario, pode_modulo
from app.core.planta import aplicar_filtro
from app.models.contagem import Contagem, ContagemItem, StatusContagem
from app.models.contrato import Contrato
from app.models.core import (
    Ativo,
    Categoria,
    Departamento,
    Fornecedor,
    Localizacao,
    Manutencao,
    Movimentacao,
    Planta,
    Produto,
    Transferencia,
    Usuario,
)
from app.models.emprestimo import Emprestimo, SituacaoEmprestimo
from app.models.enums import Dominio, StatusAtivo, StatusManut, TipoMov
from app.services import donos

LIMITE_LINHAS = 2000

STATUS_ROTULO = {
    "em_uso": "Em uso", "estoque": "Estoque", "manutencao": "Manutenção", "emprestado": "Emprestado",
    "reservado": "Reservado", "descartado": "Descartado",
}
STATUS_COR = {"em_uso": "azul", "estoque": "verde", "manutencao": "laranja", "emprestado": "roxo",
              "reservado": "cinza", "descartado": "vermelho"}

SEM_GRUPO = {"departamento": "Sem departamento", "categoria": "Sem categoria", "localizacao": "Sem sala", "planta": "Sem planta"}


@dataclass(frozen=True)
class Relatorio:
    chave: str
    titulo: str
    grupo: str
    icone: str
    modulo: str
    filtros: tuple[str, ...]
    agrupamentos: tuple[tuple[str, str], ...]
    gerar: Callable[..., dict]


def _v(x):
    return getattr(x, "value", x)


def _ids(valor) -> list[int]:
    if not valor:
        return []
    if isinstance(valor, str):
        valor = valor.split(",")
    try:
        return [int(v) for v in valor if str(v).strip()]
    except (TypeError, ValueError):
        raise HTTPException(422, "Filtro inválido.") from None


def _data(valor) -> date | None:
    if not valor:
        return None
    try:
        return valor if isinstance(valor, date) else date.fromisoformat(str(valor)[:10])
    except ValueError:
        raise HTTPException(422, "Data inválida no período.") from None


def _periodo(params: dict, padrao_dias: int = 90) -> tuple[datetime, datetime]:
    fim = _data(params.get("fim")) or date.today()
    inicio = _data(params.get("inicio")) or fim - timedelta(days=padrao_dias)
    if inicio > fim:
        raise HTTPException(422, "O início do período é depois do fim.")
    return (datetime.combine(inicio, time.min, tzinfo=timezone.utc),
            datetime.combine(fim + timedelta(days=1), time.min, tzinfo=timezone.utc))


def _dominio(user: Usuario, params: dict) -> Dominio | None:
    """O inventário pedido; ``None`` são todos os que a conta pode ver."""
    if params.get("dominio") == "todos":
        return None
    try:
        dominio = Dominio(params.get("dominio") or "ti")
    except ValueError:
        raise HTTPException(422, "Inventário inválido.") from None
    if not pode_inventario(user, dominio.value):
        raise HTTPException(403, "Sem acesso a este inventário.")
    return dominio


def _agrupar(rel: Relatorio, params: dict) -> str:
    valor = params.get("agrupar") or rel.agrupamentos[0][0]
    if valor not in dict(rel.agrupamentos):
        raise HTTPException(422, "Agrupamento inválido.")
    return valor


def _ativos(db: Session, user: Usuario, planta_id: int | None, params: dict, *, dominio: Dominio | None = None):
    q = db.query(Ativo).filter(Ativo.deleted_at.is_(None), Ativo.status != StatusAtivo.DESCARTADO)
    q = q.filter(Ativo.dominio == dominio) if dominio else q.filter(Ativo.dominio.in_(permissoes_efetivas(user)["inventarios"]))
    if cats := _ids(params.get("categorias")):
        q = q.filter(Ativo.categoria_id.in_(cats))
    if deps := _ids(params.get("departamentos")):
        q = q.filter(Ativo.departamento_id.in_(deps))
    return aplicar_filtro(q, Ativo, planta_id)


def _fichas(q) -> list:
    """Só as colunas que os relatórios somam, com os nomes ligados ao ativo.

    Montar a ficha inteira de cada equipamento era quase todo o tempo do relatório.
    """
    return (q.outerjoin(Ativo.departamento).outerjoin(Ativo.categoria).outerjoin(Ativo.localizacao).outerjoin(Ativo.planta)
            .outerjoin(Ativo.emprestado_para)
            .with_entities(
                Ativo.id, Ativo.patrimonio, Ativo.numero_serie, Ativo.marca, Ativo.modelo, Ativo.status, Ativo.valor,
                Ativo.data_aquisicao, Ativo.data_garantia, Ativo.created_at, Ativo.forma_aquisicao,
                func.coalesce(Usuario.nome, donos.RESPONSAVEL, Ativo.ultimo_usuario).label("com_quem"), Departamento.nome.label("departamento"),
                Categoria.nome.label("categoria"), Localizacao.nome.label("localizacao"), Planta.nome.label("planta"))
            .order_by(Ativo.id).all())


def _grupo_ativo(a: Row, agrupar: str) -> str:
    return getattr(a, agrupar) or SEM_GRUPO[agrupar]


def _ranking(titulo: str, contagem: dict[str, float], *, moeda: bool = False, limite: int = 6) -> dict:
    itens = sorted(contagem.items(), key=lambda kv: (-kv[1], kv[0]))[:limite]
    return {"titulo": titulo, "moeda": moeda, "itens": [{"rotulo": k, "valor": round(v, 2)} for k, v in itens]}


def _composicao(titulo: str, contagem: dict[str, int], cores: dict[str, str] | None = None, rotulos: dict | None = None) -> dict:
    return {"titulo": titulo, "itens": [
        {"chave": k, "rotulo": (rotulos or {}).get(k, k), "valor": v, "cor": (cores or {}).get(k)}
        for k, v in sorted(contagem.items(), key=lambda kv: -kv[1]) if v]}


def _col(chave: str, rotulo: str, tipo: str = "texto", forte: bool = False) -> dict:
    return {"chave": chave, "rotulo": rotulo, "tipo": tipo, "forte": forte}


def _plural(nome: str) -> str:
    return nome + ("es" if nome.endswith("r") else "s")


def _moeda(v: float) -> str:
    return "R$ " + f"{v:,.0f}".replace(",", ".")


def _base(titulo: str, total: int, unidade: str, fonte: str, **resto) -> dict:
    return {"titulo": titulo, "total": total, "unidade": unidade, "fonte": fonte,
            "composicao": None, "ranking": None, "destaques": [], **resto}


def _fonte_inventario(dominio: Dominio | None) -> str:
    if dominio is None:
        return "todos os inventários"
    return {"ti": "inventário de computadores", "impressora": "inventário de impressoras",
            "smartphone": "inventário de smartphones", "infra": "inventário de infraestrutura"}.get(dominio.value, f"inventário {dominio.value}")


# ---------------------------------------------------------------------------
# Inventário
# ---------------------------------------------------------------------------
def _ultimo_movimento(db: Session, ids: list[int]) -> dict[int, datetime]:
    if not ids:
        return {}
    return dict(db.query(Movimentacao.ativo_id, func.max(Movimentacao.data_mov))
                .filter(Movimentacao.ativo_id.in_(ids), Movimentacao.deleted_at.is_(None))
                .group_by(Movimentacao.ativo_id).all())


def _utc(d: datetime | date | None) -> datetime | None:
    if d is None:
        return None
    if not isinstance(d, datetime):
        return datetime.combine(d, time.min, tzinfo=timezone.utc)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def ativos_por_status(db, user, planta_id, params, rel) -> dict:
    dominio = _dominio(user, params)
    agrupar = _agrupar(rel, params)
    q = _ativos(db, user, planta_id, params, dominio=dominio)
    if params.get("inicio") or params.get("fim"):
        ini, fim = _periodo(params)
        q = q.filter(Ativo.data_aquisicao >= ini.date(), Ativo.data_aquisicao < fim.date())
    ativos = _fichas(q)

    status = Counter(_v(a.status) for a in ativos)
    grupos: dict[str, Counter] = defaultdict(Counter)
    valores: dict[str, float] = defaultdict(float)
    for a in ativos:
        g = _grupo_ativo(a, agrupar)
        grupos[g][_v(a.status)] += 1
        valores[g] += float(a.valor or 0)

    # Destaques: o que está parado e o que está em uso sem garantia.
    limite = datetime.now(timezone.utc) - timedelta(days=180)
    estoque = [a for a in ativos if a.status == StatusAtivo.ESTOQUE]
    ultimo = _ultimo_movimento(db, [a.id for a in estoque])
    parados = [a for a in estoque if (_utc(ultimo.get(a.id)) or _utc(a.data_aquisicao) or _utc(a.created_at)) < limite]
    destaques = []
    if parados:
        top = Counter(a.categoria.lower() if a.categoria else "itens" for a in parados).most_common(1)[0]
        destaques.append({"icone": "parado", "tom": "aviso", "titulo": f"{len(parados)} em estoque há mais de 6 meses",
                          "texto": f"{_moeda(sum(float(a.valor or 0) for a in parados))} parados · {top[1]} {top[0]}"})
    hoje = date.today()
    sem_garantia = [a for a in ativos if a.status == StatusAtivo.EM_USO and a.data_garantia and a.data_garantia < hoje]
    if sem_garantia:
        destaques.append({"icone": "garantia", "tom": "erro", "titulo": f"{len(sem_garantia)} em uso com garantia vencida",
                          "texto": "um defeito vira custo de manutenção"})
    em_uso = status.get("em_uso", 0)
    if ativos:
        destaques.append({"icone": "tendencia", "tom": "info", "titulo": f"{round(em_uso / len(ativos) * 100)}% do parque em uso",
                          "texto": f"{em_uso} de {len(ativos)} ativos estão com alguém"})

    colunas = [_col("grupo", dict(rel.agrupamentos)[agrupar], forte=True), _col("em_uso", "Em uso", "numero"),
               _col("estoque", "Estoque", "numero"), _col("manutencao", "Manutenção", "numero"),
               _col("emprestado", "Emprestado", "numero"), _col("total", "Total", "numero", True), _col("valor", "Valor", "moeda")]
    linhas = [{"grupo": g, **{k: c.get(k, 0) for k in ("em_uso", "estoque", "manutencao", "emprestado")},
               "total": sum(c.values()), "valor": round(valores[g], 2)}
              for g, c in sorted(grupos.items(), key=lambda kv: -sum(kv[1].values()))]
    rotulo_grupo = dict(rel.agrupamentos)[agrupar].lower()
    return _base(rel.titulo, len(ativos), "ativos", _fonte_inventario(dominio),
                 composicao=_composicao("Por status", status, STATUS_COR, STATUS_ROTULO),
                 ranking=_ranking(f"Por {rotulo_grupo}", {g: sum(c.values()) for g, c in grupos.items()}),
                 destaques=destaques,
                 tabela={"colunas": colunas, "linhas": linhas, "rodape": f"{len(linhas)} {_plural(rotulo_grupo)}"})


def ativos_por_departamento(db, user, planta_id, params, rel) -> dict:
    dominio = _dominio(user, params)
    ativos = _fichas(_ativos(db, user, planta_id, params, dominio=dominio))
    por_dep: dict[str, list[Row]] = defaultdict(list)
    for a in ativos:
        por_dep[_grupo_ativo(a, "departamento")].append(a)
    hoje = date.today()
    linhas = []
    for dep, lista in sorted(por_dep.items(), key=lambda kv: -len(kv[1])):
        pessoas = {a.com_quem for a in lista} - {None}
        valor = sum(float(a.valor or 0) for a in lista)
        linhas.append({"grupo": dep, "ativos": len(lista), "pessoas": len(pessoas),
                       "por_pessoa": round(len(lista) / len(pessoas), 1) if pessoas else None,
                       "locados": sum(1 for a in lista if _v(a.forma_aquisicao) == "locado"),
                       "vencida": sum(1 for a in lista if a.data_garantia and a.data_garantia < hoje),
                       "valor": round(valor, 2)})
    sem = por_dep.get("Sem departamento", [])
    destaques = [{"icone": "alerta", "tom": "aviso", "titulo": f"{len(sem)} ativos sem departamento",
                  "texto": "ninguém responde por eles no rateio"}] if sem else []
    if linhas:
        maior = max(linhas, key=lambda r: r["valor"])
        destaques.append({"icone": "tendencia", "tom": "info", "titulo": f"{maior['grupo']} concentra o maior valor",
                          "texto": f"{_moeda(maior['valor'])} em {maior['ativos']} ativos"})
    colunas = [_col("grupo", "Departamento", forte=True), _col("ativos", "Ativos", "numero", True), _col("pessoas", "Pessoas", "numero"),
               _col("por_pessoa", "Ativos por pessoa", "numero"), _col("locados", "Locados", "numero"),
               _col("vencida", "Garantia vencida", "numero"), _col("valor", "Valor", "moeda")]
    return _base(rel.titulo, len(ativos), "ativos", _fonte_inventario(dominio),
                 composicao=_composicao("Por categoria", Counter(_grupo_ativo(a, "categoria") for a in ativos)),
                 ranking=_ranking("Valor por departamento", {r["grupo"]: r["valor"] for r in linhas}, moeda=True),
                 destaques=destaques, tabela={"colunas": colunas, "linhas": linhas, "rodape": f"{len(linhas)} departamentos"})


def garantias(db, user, planta_id, params, rel) -> dict:
    dominio = _dominio(user, params)
    try:
        dias = max(1, min(int(params.get("dias") or 90), 730))
    except (TypeError, ValueError):
        raise HTTPException(422, "Janela de dias inválida.") from None
    hoje = date.today()
    ativos = _fichas(_ativos(db, user, planta_id, params, dominio=dominio)
                     .filter(Ativo.data_garantia.isnot(None), Ativo.data_garantia <= hoje + timedelta(days=dias))
                     .order_by(Ativo.data_garantia))
    faixas = Counter()
    linhas = []
    for a in ativos:
        resta = (a.data_garantia - hoje).days
        faixa = "Vencida" if resta < 0 else "Até 30 dias" if resta <= 30 else "31 a 60 dias" if resta <= 60 else "Mais de 60 dias"
        faixas[faixa] += 1
        linhas.append({"patrimonio": a.patrimonio or a.numero_serie, "modelo": " ".join(filter(None, [a.marca, a.modelo])),
                       "departamento": a.departamento or "—", "status": STATUS_ROTULO.get(_v(a.status), _v(a.status)),
                       "garantia": a.data_garantia.isoformat(), "dias": resta})
    vencidas_uso = sum(1 for a in ativos if a.data_garantia < hoje and a.status == StatusAtivo.EM_USO)
    destaques = []
    if vencidas_uso:
        destaques.append({"icone": "garantia", "tom": "erro", "titulo": f"{vencidas_uso} em uso já sem garantia",
                          "texto": "renove ou planeje a troca"})
    proximas = [a for a in ativos if 0 <= (a.data_garantia - hoje).days <= 30]
    if proximas:
        destaques.append({"icone": "relogio", "tom": "aviso", "titulo": f"{len(proximas)} vencem nos próximos 30 dias",
                          "texto": f"{_moeda(sum(float(a.valor or 0) for a in proximas))} em equipamentos"})
    cores = {"Vencida": "vermelho", "Até 30 dias": "laranja", "31 a 60 dias": "amarelo", "Mais de 60 dias": "verde"}
    colunas = [_col("patrimonio", "Patrimônio", forte=True), _col("modelo", "Modelo"), _col("departamento", "Departamento"),
               _col("status", "Status"), _col("garantia", "Garantia", "data"), _col("dias", "Dias restantes", "numero")]
    return _base(rel.titulo, len(ativos), "ativos", f"{_fonte_inventario(dominio)} · próximos {dias} dias",
                 composicao=_composicao("Por prazo", faixas, cores),
                 ranking=_ranking("Por categoria", Counter(_grupo_ativo(a, "categoria") for a in ativos)),
                 destaques=destaques, tabela={"colunas": colunas, "linhas": linhas[:LIMITE_LINHAS], "rodape": f"{len(linhas)} ativos"})


def conferencias(db, user, planta_id, params, rel) -> dict:
    ini, fim = _periodo(params, 180)
    q = (db.query(Contagem).filter(Contagem.deleted_at.is_(None), Contagem.localizacao_id.isnot(None),
                                   Contagem.aberta_em >= ini, Contagem.aberta_em < fim)
         .options(selectinload(Contagem.localizacao)).order_by(Contagem.aberta_em.desc()))
    contagens = aplicar_filtro(q, Contagem, planta_id).all()
    lidos = dict(db.query(ContagemItem.contagem_id, func.count(func.distinct(ContagemItem.codigo_lido)))
                 .filter(ContagemItem.contagem_id.in_([c.id for c in contagens] or [0]), ContagemItem.deleted_at.is_(None))
                 .group_by(ContagemItem.contagem_id).all())
    fora_local = dict(
        db.query(ContagemItem.contagem_id, func.count(func.distinct(Ativo.id)))
        .join(Contagem, Contagem.id == ContagemItem.contagem_id).join(Ativo, Ativo.id == ContagemItem.ativo_id)
        .filter(Contagem.id.in_([c.id for c in contagens] or [0]), ContagemItem.deleted_at.is_(None),
                (Ativo.localizacao_id != Contagem.localizacao_id) | Ativo.localizacao_id.is_(None))
        .group_by(ContagemItem.contagem_id).all())
    situacao_rotulo = {"aberta": "Aberta", "em_contagem": "Em contagem", "finalizada": "Finalizada",
                       "aprovada": "Aprovada", "cancelada": "Cancelada"}
    linhas = [{"sala": c.localizacao.nome if c.localizacao else "—", "data": c.aberta_em.date().isoformat(),
               "situacao": situacao_rotulo.get(_v(c.status), _v(c.status)), "lidos": lidos.get(c.id, 0),
               "fora": fora_local.get(c.id, 0)} for c in contagens]
    salas = aplicar_filtro(db.query(Localizacao).filter(Localizacao.deleted_at.is_(None)), Localizacao, planta_id).all()
    conferidas = {c.localizacao_id for c in contagens if c.status != StatusContagem.CANCELADA}
    nunca = [s for s in salas if s.id not in conferidas]
    destaques = []
    if nunca:
        destaques.append({"icone": "alerta", "tom": "aviso", "titulo": f"{len(nunca)} salas sem contagem no período",
                          "texto": ", ".join(s.nome for s in nunca[:3]) + ("…" if len(nunca) > 3 else "")})
    divergentes = sum(1 for linha in linhas if linha["fora"])
    if divergentes:
        destaques.append({"icone": "local", "tom": "erro", "titulo": f"{divergentes} contagens acharam ativo fora do lugar",
                          "texto": "corrija pelo Mapa 3D ou pela Leitura"})
    colunas = [_col("sala", "Sala", forte=True), _col("data", "Data", "data"), _col("situacao", "Situação"),
               _col("lidos", "Lidos", "numero"), _col("fora", "Fora do lugar", "numero")]
    return _base(rel.titulo, len(contagens), "contagens", "contagens de sala",
                 composicao=_composicao("Por situação", Counter(linha["situacao"] for linha in linhas)),
                 ranking=_ranking("Leituras por sala", {s: sum(linha["lidos"] for linha in linhas if linha["sala"] == s) for s in {linha["sala"] for linha in linhas}}),
                 destaques=destaques, tabela={"colunas": colunas, "linhas": linhas, "rodape": f"{len(salas)} salas · {len(conferidas)} conferidas"})


# ---------------------------------------------------------------------------
# Movimentação
# ---------------------------------------------------------------------------
TRANSF_ROTULO = {
    "aguardando_destino": "Aguardando destino", "aguardando_admin": "Aguardando administrador", "aprovada": "Aprovada",
    "em_transito": "Em trânsito", "recebida": "Recebida", "transferida_direta": "Direta", "recusada": "Recusada", "cancelada": "Cancelada",
}
MOTIVOS_TRANSF = {"emprestimo": "Empréstimo entre plantas", "transferencia": "Transferência definitiva do ativo", "outro": "Outro motivo"}


def transferencias(db, user, planta_id, params, rel) -> dict:
    ini, fim = _periodo(params)
    q = (db.query(Transferencia).join(Ativo, Ativo.id == Transferencia.ativo_id)
         .filter(Transferencia.created_at >= ini, Transferencia.created_at < fim,
                 Ativo.dominio.in_(permissoes_efetivas(user)["inventarios"]))
         .options(selectinload(Transferencia.ativo), selectinload(Transferencia.planta_origem), selectinload(Transferencia.planta_destino))
         .order_by(Transferencia.created_at.desc()))
    if planta_id is not None:
        q = q.filter((Transferencia.planta_origem_id == planta_id) | (Transferencia.planta_destino_id == planta_id))
    itens = q.limit(LIMITE_LINHAS).all()
    agora = datetime.now(timezone.utc)
    linhas = [{"data": t.created_at.date().isoformat(), "patrimonio": t.ativo.patrimonio or t.ativo.numero_serie,
               "origem": t.planta_origem.nome if t.planta_origem else "—", "destino": t.planta_destino.nome if t.planta_destino else "—",
               "motivo": MOTIVOS_TRANSF.get(t.motivo, t.motivo), "situacao": TRANSF_ROTULO.get(t.status, t.status)} for t in itens]
    demoradas = [t for t in itens if t.status == "em_transito" and t.enviado_em and agora - _utc(t.enviado_em) > timedelta(days=7)]
    destaques = []
    if demoradas:
        destaques.append({"icone": "relogio", "tom": "aviso", "titulo": f"{len(demoradas)} em trânsito há mais de 7 dias",
                          "texto": "confira com a transportadora"})
    avarias = sum(1 for t in itens if t.avaria and not t.avaria_resolvida_em)
    if avarias:
        destaques.append({"icone": "alerta", "tom": "erro", "titulo": f"{avarias} chegaram com avaria", "texto": "aguardando solução"})
    colunas = [_col("data", "Data", "data"), _col("patrimonio", "Patrimônio", forte=True), _col("origem", "Origem"),
               _col("destino", "Destino"), _col("motivo", "Motivo"), _col("situacao", "Situação")]
    return _base(rel.titulo, len(itens), "transferências", "transferências entre plantas",
                 composicao=_composicao("Por situação", Counter(linha["situacao"] for linha in linhas)),
                 ranking=_ranking("Por destino", Counter(linha["destino"] for linha in linhas)),
                 destaques=destaques, tabela={"colunas": colunas, "linhas": linhas, "rodape": f"{len(linhas)} transferências"})


EMP_ROTULO = {"reservado": "Reservado", "retirado": "Com a pessoa", "devolvido": "Devolvido", "vistoriado": "Vistoriado", "cancelado": "Cancelado"}


def emprestimos(db, user, planta_id, params, rel) -> dict:
    ini, fim = _periodo(params)
    q = (db.query(Emprestimo).join(Ativo, Ativo.id == Emprestimo.ativo_id)
         .filter(Emprestimo.reservado_em >= ini, Emprestimo.reservado_em < fim,
                 Ativo.dominio.in_(permissoes_efetivas(user)["inventarios"]))
         .options(selectinload(Emprestimo.ativo), selectinload(Emprestimo.usuario))
         .order_by(Emprestimo.reservado_em.desc()))
    itens = aplicar_filtro(q, Emprestimo, planta_id).limit(LIMITE_LINHAS).all()
    agora = datetime.now(timezone.utc)
    linhas = []
    for e in itens:
        quem = e.retirado_por_nome or (e.usuario.nome if e.usuario else "—")
        atraso = None
        if e.situacao == SituacaoEmprestimo.RETIRADO and e.devolucao_prevista and _utc(e.devolucao_prevista) < agora:
            atraso = (agora - _utc(e.devolucao_prevista)).days
        linhas.append({"pessoa": quem, "patrimonio": e.ativo.patrimonio or e.ativo.numero_serie,
                       "retirada": (e.retirado_em or e.retirada_prevista or e.reservado_em).date().isoformat(),
                       "devolucao": (e.devolvido_em or e.devolucao_prevista).date().isoformat() if (e.devolvido_em or e.devolucao_prevista) else None,
                       "situacao": EMP_ROTULO.get(_v(e.situacao), _v(e.situacao)), "atraso": atraso})
    atrasados = [linha for linha in linhas if linha["atraso"]]
    destaques = []
    if atrasados:
        destaques.append({"icone": "relogio", "tom": "erro", "titulo": f"{len(atrasados)} devoluções atrasadas",
                          "texto": ", ".join(linha["pessoa"] for linha in atrasados[:3])})
    avarias = sum(1 for e in itens if e.tem_avaria)
    if avarias:
        destaques.append({"icone": "alerta", "tom": "aviso", "titulo": f"{avarias} voltaram com avaria", "texto": "viraram manutenção"})
    colunas = [_col("pessoa", "Pessoa", forte=True), _col("patrimonio", "Patrimônio"), _col("retirada", "Retirada", "data"),
               _col("devolucao", "Devolução", "data"), _col("situacao", "Situação"), _col("atraso", "Dias de atraso", "numero")]
    return _base(rel.titulo, len(itens), "empréstimos", "empréstimos e reservas",
                 composicao=_composicao("Por situação", Counter(linha["situacao"] for linha in linhas)),
                 ranking=_ranking("Quem mais pegou", Counter(linha["pessoa"] for linha in linhas)),
                 destaques=destaques, tabela={"colunas": colunas, "linhas": linhas, "rodape": f"{len(linhas)} empréstimos"})


def consumo(db, user, planta_id, params, rel) -> dict:
    ini, fim = _periodo(params)
    inventarios = permissoes_efetivas(user)["inventarios"]
    q = (db.query(Produto, Movimentacao.tipo, func.sum(Movimentacao.quantidade))
         .join(Movimentacao, Movimentacao.produto_id == Produto.id)
         .filter(Produto.deleted_at.is_(None), Produto.dominio.in_(inventarios), Movimentacao.deleted_at.is_(None),
                 Movimentacao.tipo.in_([TipoMov.ENTRADA, TipoMov.SAIDA]),
                 Movimentacao.data_mov >= ini, Movimentacao.data_mov < fim))
    fonte = "consumíveis · todas as plantas"
    if planta_id is not None:
        # Consumível não tem planta: conta só o que foi instalado em ativo desta planta.
        q = q.join(Ativo, Ativo.id == Movimentacao.ativo_instalado_id).filter(Ativo.planta_id == planta_id, Movimentacao.tipo == TipoMov.SAIDA)
        fonte = "consumíveis instalados em ativos desta planta"
    por_produto: dict[int, dict] = {}
    for produto, tipo, qtd in q.group_by(Produto.id, Movimentacao.tipo).all():
        linha = por_produto.setdefault(produto.id, {"produto": produto.nome, "sku": produto.sku, "saidas": 0, "entradas": 0})
        linha["saidas" if tipo == TipoMov.SAIDA else "entradas"] += int(qtd or 0)
    linhas = sorted(por_produto.values(), key=lambda r: -r["saidas"])
    dias = max((fim - ini).days, 1)
    for linha in linhas:
        linha["por_mes"] = round(linha["saidas"] / dias * 30, 1)
    destaques = []
    if linhas:
        top = linhas[0]
        destaques.append({"icone": "tendencia", "tom": "info", "titulo": f"{top['produto']} é o mais consumido",
                          "texto": f"{top['saidas']} saídas · {top['por_mes']} por mês"})
    colunas = [_col("produto", "Consumível", forte=True), _col("sku", "SKU"), _col("saidas", "Saídas", "numero", True),
               _col("entradas", "Entradas", "numero"), _col("por_mes", "Média por mês", "numero")]
    total = sum(linha["saidas"] for linha in linhas)
    return _base(rel.titulo, total, "unidades consumidas", fonte,
                 ranking=_ranking("Mais consumidos", {linha["produto"]: linha["saidas"] for linha in linhas}),
                 destaques=destaques, tabela={"colunas": colunas, "linhas": linhas, "rodape": f"{len(linhas)} consumíveis"})


# ---------------------------------------------------------------------------
# Gestão
# ---------------------------------------------------------------------------
MANUT_ROTULO = {"aberta": "Aberta", "em_andamento": "Em andamento", "concluida": "Concluída", "cancelada": "Cancelada"}
MANUT_COR = {"aberta": "laranja", "em_andamento": "azul", "concluida": "verde", "cancelada": "cinza"}


def manutencoes(db, user, planta_id, params, rel) -> dict:
    ini, fim = _periodo(params, 180)
    agrupar = _agrupar(rel, params)
    q = (db.query(Manutencao).join(Ativo, Ativo.id == Manutencao.ativo_id)
         .filter(Manutencao.deleted_at.is_(None), Manutencao.data_abertura >= ini, Manutencao.data_abertura < fim,
                 Ativo.dominio.in_(permissoes_efetivas(user)["inventarios"])))
    if cats := _ids(params.get("categorias")):
        q = q.filter(Ativo.categoria_id.in_(cats))
    itens = (aplicar_filtro(q, Ativo, planta_id).outerjoin(Ativo.categoria).outerjoin(Manutencao.fornecedor)
             .with_entities(Manutencao.status, Manutencao.custo, Manutencao.em_garantia, Manutencao.data_abertura, Manutencao.tecnico,
                            Ativo.patrimonio, Ativo.numero_serie, Categoria.nome.label("categoria"), Fornecedor.nome.label("fornecedor"))
             .order_by(Manutencao.id).all())

    def grupo(m: Row) -> str:
        if agrupar == "fornecedor":
            return m.fornecedor or m.tecnico or "Equipe interna"
        if agrupar == "categoria":
            return m.categoria or "Sem categoria"
        return m.patrimonio or m.numero_serie

    grupos: dict[str, list[Row]] = defaultdict(list)
    for m in itens:
        grupos[grupo(m)].append(m)
    linhas = []
    for g, lista in grupos.items():
        custo = sum(float(m.custo or 0) for m in lista)
        linhas.append({"grupo": g, "ordens": len(lista),
                       "concluidas": sum(1 for m in lista if m.status == StatusManut.CONCLUIDA),
                       "garantia": sum(1 for m in lista if m.em_garantia),
                       "custo": round(custo, 2), "medio": round(custo / len(lista), 2)})
    linhas.sort(key=lambda r: (-r["custo"], -r["ordens"]))
    agora = datetime.now(timezone.utc)
    paradas = [m for m in itens if m.status in (StatusManut.ABERTA, StatusManut.EM_ANDAMENTO) and agora - _utc(m.data_abertura) > timedelta(days=30)]
    custo_total = sum(linha["custo"] for linha in linhas)
    destaques = [{"icone": "dinheiro", "tom": "info", "titulo": f"{_moeda(custo_total)} gastos no período",
                  "texto": f"{len(itens)} ordens · {sum(1 for m in itens if m.em_garantia)} cobertas pela garantia"}]
    if paradas:
        destaques.append({"icone": "relogio", "tom": "aviso", "titulo": f"{len(paradas)} ordens abertas há mais de 30 dias",
                          "texto": "equipamento parado custa mais que o conserto"})
    rotulo = dict(rel.agrupamentos)[agrupar]
    colunas = [_col("grupo", rotulo, forte=True), _col("ordens", "Ordens", "numero"), _col("concluidas", "Concluídas", "numero"),
               _col("garantia", "Na garantia", "numero"), _col("custo", "Custo", "moeda", True), _col("medio", "Custo médio", "moeda")]
    return _base(rel.titulo, len(itens), "ordens", "manutenções abertas no período",
                 composicao=_composicao("Por situação", Counter(_v(m.status) for m in itens), MANUT_COR, MANUT_ROTULO),
                 ranking=_ranking(f"Custo por {rotulo.lower()}", {linha["grupo"]: linha["custo"] for linha in linhas}, moeda=True),
                 destaques=destaques, tabela={"colunas": colunas, "linhas": linhas, "rodape": f"{len(linhas)} {_plural(rotulo.lower())}"})


def paginas(db, user, planta_id, params, rel) -> dict:
    if not pode_inventario(user, Dominio.IMPRESSORA.value):
        raise HTTPException(403, "Sem acesso ao inventário de impressoras.")
    from app.routers.monitor_impressoras import _paginas, _series_de_contador

    ini, fim = _periodo(params, 30)
    impressoras = _fichas(aplicar_filtro(db.query(Ativo).filter(Ativo.deleted_at.is_(None), Ativo.dominio == Dominio.IMPRESSORA), Ativo, planta_id))
    series = _series_de_contador(db, [a.id for a in impressoras], ini)
    dias = max((fim - ini).days, 1)
    linhas = []
    for a in impressoras:
        total = _paginas(series.get(a.id, []), ini, fim)
        linhas.append({"impressora": a.patrimonio or a.numero_serie, "modelo": " ".join(filter(None, [a.marca, a.modelo])),
                       "local": a.localizacao or a.departamento or "—",
                       "paginas": total, "por_dia": round(total / dias) if total is not None else None})
    linhas.sort(key=lambda r: -(r["paginas"] or 0))
    sem_leitura = [linha for linha in linhas if linha["paginas"] is None]
    destaques = []
    if sem_leitura:
        destaques.append({"icone": "alerta", "tom": "aviso", "titulo": f"{len(sem_leitura)} impressoras sem leitura no período",
                          "texto": "o contador não foi coletado"})
    if linhas and linhas[0]["paginas"]:
        soma = sum(linha["paginas"] or 0 for linha in linhas)
        destaques.append({"icone": "tendencia", "tom": "info", "titulo": f"{linhas[0]['impressora']} imprimiu {round(linhas[0]['paginas'] / soma * 100)}% das páginas",
                          "texto": f"{linhas[0]['paginas']:,} de {soma:,}".replace(",", ".")})
    colunas = [_col("impressora", "Impressora", forte=True), _col("modelo", "Modelo"), _col("local", "Local"),
               _col("paginas", "Páginas", "numero", True), _col("por_dia", "Por dia", "numero")]
    return _base(rel.titulo, sum(linha["paginas"] or 0 for linha in linhas), "páginas", "leituras de contador",
                 ranking=_ranking("Mais páginas", {linha["impressora"]: linha["paginas"] or 0 for linha in linhas}),
                 destaques=destaques, tabela={"colunas": colunas, "linhas": linhas, "rodape": f"{len(linhas)} impressoras"})


def contratos(db, user, planta_id, params, rel) -> dict:
    try:
        dias = max(1, min(int(params.get("dias") or 365), 1825))
    except (TypeError, ValueError):
        raise HTTPException(422, "Janela de dias inválida.") from None
    hoje = date.today()
    q = (db.query(Contrato).filter(Contrato.deleted_at.is_(None))
         .options(lazyload(Contrato.ativos)).order_by(Contrato.fim.is_(None), Contrato.fim))
    itens = [c for c in aplicar_filtro(q, Contrato, planta_id).all() if c.fim is None or c.fim <= hoje + timedelta(days=dias)]
    cobertos = dict(db.query(Ativo.contrato_id, func.count(Ativo.id))
                    .filter(Ativo.contrato_id.in_([c.id for c in itens] or [0]), Ativo.deleted_at.is_(None))
                    .group_by(Ativo.contrato_id).all())
    linhas = [{"numero": c.numero, "fornecedor": c.fornecedor.nome if c.fornecedor else "—", "tipo": _v(c.tipo),
               "mensal": float(c.valor_mensal or 0), "fim": c.fim.isoformat() if c.fim else None,
               "dias": (c.fim - hoje).days if c.fim else None, "ativos": cobertos.get(c.id, 0)}
              for c in itens]
    vencendo = [linha for linha in linhas if linha["dias"] is not None and 0 <= linha["dias"] <= 60]
    vencidos = [linha for linha in linhas if linha["dias"] is not None and linha["dias"] < 0]
    destaques = [{"icone": "dinheiro", "tom": "info", "titulo": f"{_moeda(sum(linha['mensal'] for linha in linhas))} por mês",
                  "texto": f"{len(linhas)} contratos"}]
    if vencendo:
        destaques.append({"icone": "relogio", "tom": "aviso", "titulo": f"{len(vencendo)} vencem em 60 dias",
                          "texto": ", ".join(linha["numero"] for linha in vencendo[:3])})
    if vencidos:
        destaques.append({"icone": "alerta", "tom": "erro", "titulo": f"{len(vencidos)} já venceram", "texto": "renove ou devolva os equipamentos"})
    colunas = [_col("numero", "Contrato", forte=True), _col("fornecedor", "Fornecedor"), _col("tipo", "Tipo"),
               _col("mensal", "Mensal", "moeda", True), _col("fim", "Fim", "data"), _col("dias", "Dias restantes", "numero"),
               _col("ativos", "Ativos", "numero")]
    return _base(rel.titulo, len(linhas), "contratos", f"contratos · vencendo em até {dias} dias",
                 composicao=_composicao("Por tipo", Counter(linha["tipo"] for linha in linhas)),
                 ranking=_ranking("Mensal por fornecedor", {f: sum(linha["mensal"] for linha in linhas if linha["fornecedor"] == f)
                                                            for f in {linha["fornecedor"] for linha in linhas}}, moeda=True),
                 destaques=destaques, tabela={"colunas": colunas, "linhas": linhas, "rodape": f"{len(linhas)} contratos"})


GRUPOS_ATIVO = (("departamento", "Departamento"), ("categoria", "Categoria"), ("localizacao", "Sala"), ("planta", "Planta"))

CATALOGO: dict[str, Relatorio] = {r.chave: r for r in [
    Relatorio("ativos_status", "Ativos por status", "Inventário", "status", "ativos",
              ("categoria", "departamento", "periodo"), GRUPOS_ATIVO, ativos_por_status),
    Relatorio("ativos_departamento", "Ativos por departamento", "Inventário", "departamento", "ativos",
              ("categoria", "departamento"), (), ativos_por_departamento),
    Relatorio("garantias", "Garantias a vencer", "Inventário", "garantia", "ativos",
              ("categoria", "departamento", "dias"), (), garantias),
    Relatorio("conferencias", "Contagem de salas", "Inventário", "conferencia", "contagens", ("periodo",), (), conferencias),
    Relatorio("transferencias", "Transferências", "Movimentação", "transferencia", "movimentacoes", ("periodo",), (), transferencias),
    Relatorio("emprestimos", "Empréstimos", "Movimentação", "emprestimo", "emprestimos", ("periodo",), (), emprestimos),
    Relatorio("consumo", "Consumo de consumíveis", "Movimentação", "consumivel", "produtos", ("periodo",), (), consumo),
    Relatorio("manutencoes", "Manutenções e custo", "Gestão", "manutencao", "manutencoes", ("categoria", "periodo"),
              (("fornecedor", "Fornecedor"), ("categoria", "Categoria"), ("ativo", "Ativo")), manutencoes),
    Relatorio("paginas", "Páginas por impressora", "Gestão", "impressora", "monitor", ("periodo",), (), paginas),
    Relatorio("contratos", "Contratos e vencimentos", "Gestão", "contrato", "contratos", ("dias",), (), contratos),
]}


def pode(user: Usuario, rel: Relatorio) -> bool:
    return eh_admin(user) or pode_modulo(user, rel.modulo)


def gerar(db: Session, user: Usuario, planta_id: int | None, chave: str, params: dict) -> dict:
    rel = CATALOGO.get(chave)
    if rel is None:
        raise HTTPException(404, "Relatório não encontrado.")
    if not pode(user, rel):
        raise HTTPException(403, "Seu usuário não tem acesso aos dados deste relatório.")
    dados = rel.gerar(db, user, planta_id, params, rel)
    planta = db.get(Planta, planta_id) if planta_id else None
    dados.update({
        "chave": rel.chave, "filtros": list(rel.filtros),
        "agrupamentos": [list(a) for a in rel.agrupamentos],
        "agrupar": params.get("agrupar") or (rel.agrupamentos[0][0] if rel.agrupamentos else None),
        "planta": planta.nome if planta else "todas",
        "gerado_em": datetime.now(timezone.utc).isoformat(),
    })
    return dados


def opcoes_de_filtro(db: Session, planta_id: int | None) -> dict:
    cats = db.query(Categoria).filter(Categoria.deleted_at.is_(None)).order_by(Categoria.nome).all()
    deps = aplicar_filtro(db.query(Departamento).filter(Departamento.deleted_at.is_(None)), Departamento, planta_id).order_by(Departamento.nome).all()
    return {"categorias": [{"id": c.id, "nome": c.nome} for c in cats],
            "departamentos": [{"id": d.id, "nome": d.nome} for d in deps]}


def valor_texto(coluna: dict, valor: Any) -> str:
    if valor is None or valor == "":
        return "—"
    if coluna["tipo"] == "moeda":
        return _moeda(float(valor))
    if coluna["tipo"] == "data":
        try:
            return date.fromisoformat(str(valor)[:10]).strftime("%d/%m/%Y")
        except ValueError:
            return str(valor)
    if coluna["tipo"] == "numero" and isinstance(valor, (int, float)):
        return f"{valor:,}".replace(",", "X").replace(".", ",").replace("X", ".")
    return str(valor)
