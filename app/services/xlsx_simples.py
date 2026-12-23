"""Planilha .xlsx mínima, sem dependência externa.

O formato é um zip de XMLs. Para uma tabela — cabeçalho em negrito, textos e
números — bastam seis arquivos. Texto vai como *inline string* (sem a tabela
de strings compartilhadas), o que o Excel e o LibreOffice abrem sem reclamar.
"""
from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from xml.sax.saxutils import escape

_TIPOS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
</Types>"""
_RAIZ = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""
_LIVRO_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""
_ESTILOS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>
<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>
<borders count="1"><border/></borders>
<cellStyleXfs count="1"><xf/></cellStyleXfs>
<cellXfs count="4"><xf fontId="0"/><xf fontId="1" applyFont="1"/><xf numFmtId="14" fontId="0" applyNumberFormat="1"/><xf numFmtId="22" fontId="0" applyNumberFormat="1"/></cellXfs>
</styleSheet>"""


_CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_FIXO = '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'


def _coluna(n: int) -> str:
    letras = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        letras = chr(65 + r) + letras
    return letras


def _celula(ref: str, valor, negrito: bool = False) -> str:
    estilo = ' s="1"' if negrito else ""
    if isinstance(valor, bool) or valor is None:
        valor = "" if valor is None else ("Sim" if valor else "Não")
    if isinstance(valor, date):
        # O Excel conta os dias desde 30/12/1899. Data continua data: ordena e filtra.
        com_hora = isinstance(valor, datetime)
        desde = (valor if com_hora else datetime(valor.year, valor.month, valor.day)) - datetime(1899, 12, 30)
        return f'<c r="{ref}" s="{3 if com_hora else 2}"><v>{round(desde.total_seconds() / 86400, 6)}</v></c>'
    if isinstance(valor, (int, float)):
        return f'<c r="{ref}"{estilo}><v>{valor}</v></c>'
    # O XML não aceita caracteres de controle, e nomes de programas às vezes os trazem.
    texto = escape(_CONTROLE.sub("", str(valor)))
    # Fórmula injetada (=, +, -, @) vira texto inofensivo no Excel.
    if texto[:1] in ("=", "+", "-", "@"):
        texto = "'" + texto
    return f'<c r="{ref}" t="inlineStr"{estilo}><is><t xml:space="preserve">{texto}</t></is></c>'


def gerar(nome_aba: str, cabecalho: Sequence[str], linhas: Iterable[Sequence], *, filtro: bool = False) -> bytes:
    """Com ``filtro``, o cabeçalho fica fixo ao rolar e ganha as setas de filtrar."""
    xml_linhas = ['<row r="1">' + "".join(_celula(f"{_coluna(i)}1", c, True) for i, c in enumerate(cabecalho)) + "</row>"]
    for n, linha in enumerate(linhas, start=2):
        xml_linhas.append(f'<row r="{n}">' + "".join(_celula(f"{_coluna(i)}{n}", v) for i, v in enumerate(linha)) + "</row>")
    larguras = "".join(f'<col min="{i + 1}" max="{i + 1}" width="{max(12, len(c) + 4)}" customWidth="1"/>' for i, c in enumerate(cabecalho))
    planilha = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f'{_FIXO if filtro else ""}<cols>{larguras}</cols><sheetData>{"".join(xml_linhas)}</sheetData>'
                + (f'<autoFilter ref="A1:{_coluna(len(cabecalho) - 1)}{len(xml_linhas)}"/>' if filtro else "") + "</worksheet>")
    aba = escape(nome_aba[:31].replace("/", "-").replace("\\", "-").replace("?", "").replace("*", "").replace("[", "(").replace("]", ")").replace(":", " "))
    livro = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
             'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
             f'<sheets><sheet name="{aba}" sheetId="1" r:id="rId1"/></sheets></workbook>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _TIPOS)
        z.writestr("_rels/.rels", _RAIZ)
        z.writestr("xl/workbook.xml", livro)
        z.writestr("xl/_rels/workbook.xml.rels", _LIVRO_RELS)
        z.writestr("xl/styles.xml", _ESTILOS)
        z.writestr("xl/worksheets/sheet1.xml", planilha)
    return buf.getvalue()
