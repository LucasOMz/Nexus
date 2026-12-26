"""Tira os nomes de pessoas dos blocos, para a tela que fica na parede.

Quem tem acesso continua vendo tudo na própria tela. Aqui o nome nem sai do
servidor, porque parte dos textos já vem pronta com ele no meio.
"""
from __future__ import annotations

from typing import Any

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
