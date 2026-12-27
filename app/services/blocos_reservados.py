"""Tira os nomes de pessoas dos blocos, para a tela que fica na parede.

Quem tem acesso continua vendo tudo na própria tela. Aqui o nome nem sai do
servidor, porque parte dos textos já vem pronta com ele no meio.
"""
from __future__ import annotations

import re
from typing import Any

from app.services.montador import DINHEIRO

OCULTO = "•••"
# Campos do "Monte o seu bloco" que guardam nome de gente, ou texto livre em que ele costuma aparecer.
PESSOAS = {"com_quem", "pessoa", "destinatario", "registrado_por", "observacoes", "solicitado_por", "tecnico", "aberta_por", "finalidade"}
# Nos blocos prontos.
_CAMPOS = {
    "desligamentos": ("nome",), "emprestimos": ("pessoa", "finalidade"), "linhas": ("com_quem",),
    "transferencias": ("pedido_por",),
}


def _trocar(item: dict, campos: Any) -> dict:
    return {k: OCULTO if k in campos and v else v for k, v in item.items()}


def _montado(m: Any, d: dict) -> dict:
    def limpar(i: dict) -> dict:
        return {**i, "valores": _trocar(i["valores"], PESSOAS), **({"pessoa": OCULTO} if i.get("pessoa") else {})}

    if "itens" in d:
        d = {**d, "itens": [limpar(i) for i in d["itens"]]}
    if "dias" in d:
        d = {**d, "dias": [{**x, "itens": [limpar(i) for i in x["itens"]]} for x in d["dias"]]}
    # O gráfico separado por pessoa mostra as barras sem dizer de quem são.
    def esconder(chaves: list) -> list:
        return [c if c is None else OCULTO for c in chaves]

    por_pessoa = [campo in PESSOAS for campo in m.separar]
    if por_pessoa[:1] == [True]:
        if "grupos" in d:
            d = {**d, "grupos": [{**g, "chave": c} for g, c in zip(d["grupos"], esconder([g["chave"] for g in d["grupos"]]))]}
        if "linhas" in d:
            d = {**d, "linhas": esconder(d["linhas"])}
    if por_pessoa[1:] == [True] and "colunas" in d and "linhas" in d:
        d = {**d, "colunas": esconder(d["colunas"])}
    return d


def sem_pessoas(b: Any, d: dict) -> dict:
    if b.tipo == "montado" and b.opcoes.montagem:
        return _montado(b.opcoes.montagem, d)
    if b.tipo == "equipamento" and d.get("responsavel"):
        return {**d, "responsavel": OCULTO}
    if b.tipo == "atividade" and "itens" in d:
        # "entregou NB-0001 para Fulano" vira "entregou NB-0001".
        return {**d, "itens": [{**i, "quem": None, "frase": i["frase"].split(" para ")[0] if i["acao"] == "atribuir" else i["frase"]} for i in d["itens"]]}
    if b.tipo == "atencao" and "atencao" in d:
        return {**d, "atencao": [{**i, "detalhe": i["detalhe"].replace(i["pessoa"], OCULTO), "pessoa": None} if i.get("pessoa") else i for i in d["atencao"]]}
    if b.tipo in _CAMPOS and "itens" in d:
        # `pedido` é a transferência inteira, só para os botões de decidir.
        return {**d, "itens": [_trocar({k: v for k, v in i.items() if k != "pedido"}, _CAMPOS[b.tipo]) for i in d["itens"]]}
    return d


# ---------------------------------------------------------------------------
# Para o convidado, que abre a TV por um link e sem login
# ---------------------------------------------------------------------------
# "valor" fica de fora: nos gráficos de contagem ele é a quantidade.
_DINHEIRO = (DINHEIRO - {"valor"}) | {"custo_sem_uso", "custo_mes", "evitado_garantia_mes", "valor_compra", "gasto", "ocioso"}
# O número da linha leva a uma pessoa.
_TELEFONE = {"numero", "chip_final"}
_REAIS = re.compile(r"R\$\s?[\d.,]*\d")


def _proporcao(numeros: list) -> list:
    """O desenho do gráfico continua, sem dizer os valores: o maior vira 100."""
    maior = max((abs(n) for n in numeros if n), default=0)
    return [n if not n else round(100 * n / maior) for n in numeros]


def _zerar(d: Any, campos: set = _DINHEIRO) -> Any:
    if isinstance(d, dict):
        # Continua sendo número, para a tela mostrar "R$ •••" no lugar certo.
        return {k: 0 if k in campos and isinstance(v, (int, float)) and not isinstance(v, bool)
                else _zerar(v, DINHEIRO if k == "valores" else campos) for k, v in d.items()}
    if isinstance(d, list):
        return [_zerar(v, campos) for v in d]
    return _REAIS.sub("R$ •••", d) if isinstance(d, str) else d


def _grupos_sem_valor(d: dict) -> dict:
    if "grupos" in d:
        d = {**d, "grupos": [{k: v for k, v in g.items() if k != "antes"} | {"valor": v} for g, v in zip(d["grupos"], _proporcao([g["valor"] for g in d["grupos"]]), strict=True)]}
    if isinstance(d.get("valores"), list):
        largura = [len(linha) for linha in d["valores"]]
        todos = iter(_proporcao([n for linha in d["valores"] for n in linha]))
        d = {**d, "valores": [[next(todos) for _ in range(n)] for n in largura]}
    return {k: 0 if k in ("total", "resto") and v is not None else v for k, v in d.items() if k not in ("outros", "antes")}


def _em_dinheiro(m: Any) -> bool:
    return bool(m) and m.calculo not in ("contar", "porcentagem") and (m.medida in DINHEIRO or bool(m.conta and m.conta.campo in DINHEIRO))


def sem_valores(b: Any, d: dict) -> dict:
    """Tira os valores em dinheiro antes de sair do servidor."""
    op = b.opcoes
    if b.tipo == "montado" and op.montagem and DINHEIRO & set(op.montagem.separar):
        return {"sem_acesso": True}  # O próprio nome de cada barra seria um valor.
    if b.tipo == "gestao" and "linhas" in d:
        return {**d, "linhas": [{**i, "valor": 0} if i["tipo"] == "moeda" else i for i in d["linhas"]]}
    if b.tipo == "numeros" and "numeros" in d:
        return {**d, "numeros": [_grupos_sem_valor(n) if _em_dinheiro(o.montagem) else n for o, n in zip(op.numeros or [], d["numeros"], strict=True)]}
    if b.tipo == "valor" or (b.tipo == "montado" and _em_dinheiro(op.montagem) and "total" in d):
        return _grupos_sem_valor(d)
    if b.tipo == "linhas":
        d = {**(_grupos_sem_valor(d) if "grupos" in d else d), "total": d["total"], "itens": [{**i, "valor": i["valor"] and 0} for i in d["itens"]]}
    return _zerar(d)


def bloco_do_convidado(b: Any, *, valores: bool) -> dict:
    """A montagem do bloco, sem os filtros: eles podem ter o nome de alguém."""
    saida = b.model_dump(mode="json", exclude_none=True)
    numeros = saida["opcoes"].get("numeros", [])
    for onde, m in [(saida["opcoes"], b.opcoes.montagem), *zip(numeros, [n.montagem for n in b.opcoes.numeros or []], strict=True)]:
        if m:
            fora = {"condicoes", *(("meta", "aviso", "perigo", "comparar") if not valores and _em_dinheiro(m) else ())}
            onde["montagem"] = {**{k: v for k, v in onde["montagem"].items() if k not in fora}, "condicoes": []}
    return saida


def para_convidado(b: Any, d: dict, *, pessoas: bool, valores: bool) -> dict:
    """O que o convidado recebe: nada além do que aparece na TV."""
    if d.get("sem_acesso") or d.get("erro"):
        return d
    if "itens" in d:
        # `pedido` é a transferência inteira, `endereco` é o IP da impressora.
        d = {**d, "itens": [{k: v for k, v in i.items() if k not in ("pedido", "endereco")} for i in d["itens"]]}
        if b.tipo == "linhas" and not pessoas:
            d["itens"] = [{**i, "numero": f"{OCULTO} {i['numero'][-4:]}"} for i in d["itens"]]
    if not pessoas:
        m = b.opcoes.montagem if b.tipo == "montado" else None
        if m and m.assunto == "linhas":
            if _TELEFONE & set(m.separar):
                return {"sem_acesso": True}
            d = {**d, "itens": [{**i, "valores": _trocar(i["valores"], _TELEFONE)} for i in d["itens"]]} if "itens" in d else d
        d = sem_pessoas(b, d)
    return d if valores else sem_valores(b, d)
