"""Defeitos de tela que passaram despercebidos: lista vazia e campo fora da tela.

`optionsOf` devolve HTML em texto. Espalhada com `...`, vira uma letra por item:
a lista aparece vazia e a contagem de uma sala cobre a planta inteira.
"""

import re
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "frontend" / "js"


def test_optionsof_nunca_e_espalhada():
    erradas = [
        str(arquivo.relative_to(JS))
        for arquivo in JS.rglob("*.js")
        if re.search(r"\.\.\.\s*optionsOf\(", arquivo.read_text(encoding="utf-8"))
    ]
    assert erradas == []


def test_campo_de_codigo_esta_na_tela_de_leitura():
    fonte = (JS / "views" / "contagem_leitura.js").read_text(encoding="utf-8")
    assert re.search(r'class: "leitura-data" \}, entrada\)', fonte)
