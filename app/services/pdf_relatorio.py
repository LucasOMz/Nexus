"""Layout dos relatórios em PDF, com a identidade do Nexus.

Um só desenho para todos: topo com marca e empresa, título, resumo (quando o
relatório tem total e gráficos), avisos, tabela e rodapé com "Página 1 de N".

A tabela é desenhada direto na página, sem o ``Table`` do ReportLab: ele mede
célula por célula com ``Paragraph`` e leva minutos numa lista de movimentações
com dezenas de milhares de linhas.
"""
from __future__ import annotations

import io
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.lib.colors import Color, HexColor, white
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
)

VERDE = HexColor("#087443")
VERDE_CLARO = HexColor("#cfe9dc")
TITULO = HexColor("#10291f")
TINTA = HexColor("#17211c")
FRACA = HexColor("#5c6a63")
LINHA = HexColor("#dfe6e2")
FUNDO = HexColor("#f4f7f5")
VERDE_FAIXA = HexColor("#e9f4ee")
NEGATIVO = HexColor("#b42525")

CORES = {"azul": "#1f66c9", "verde": "#12965a", "laranja": "#e39a1f", "roxo": "#8a4fc0",
         "vermelho": "#cf3a3a", "amarelo": "#cfa81a", "cinza": "#9aa5a0"}
# Ordem fixa para as fatias sem cor própria: vizinhas distinguíveis também por daltônicos.
PALETA = ("#0f8a55", "#1f66c9", "#e39a1f", "#8a4fc0", "#1c9fa8", "#cf3a3a")
# tom do aviso -> (ícone, fundo)
TONS = {"erro": ("#cf3a3a", "#fdf1f0"), "aviso": ("#c77f0a", "#fdf6e9"), "info": ("#1f66c9", "#eff5fd")}

NORMAL, NEGRITO = "Helvetica", "Helvetica-Bold"
MARGEM = 16 * mm
VAO = 4 * mm
PASSO = 5.6 * mm  # altura de cada linha dos gráficos
MAX_LINHAS_CELULA = 14
MARCA = ((0, 100), (0, 19), (24, 0), (73, 51), (73, 0), (100, 18), (100, 82), (74, 100), (27, 49), (27, 83))
FUSO = ZoneInfo("America/Sao_Paulo")

ROTULOS = {
    "em_uso": "Em uso", "estoque": "Estoque", "manutencao": "Manutenção", "emprestado": "Emprestado",
    "reservado": "Reservado", "descartado": "Descartado",
    "aberta": "Aberta", "em_andamento": "Em andamento", "concluida": "Concluída", "cancelada": "Cancelada",
    "entrada": "Entrada", "saida": "Saída", "transferencia": "Transferência", "atribuicao": "Atribuição",
    "devolucao": "Devolução", "baixa": "Baixa", "ti": "Computadores", "impressora": "Impressoras", "smartphone": "Smartphones", "infra": "Infraestrutura",
    "access_point": "Access point", "pdu": "Régua de energia", "camera": "Câmera", "patch_panel": "Patch panel",
}
CORES_SITUACAO = {
    "Em uso": "azul", "Estoque": "verde", "Manutenção": "laranja", "Emprestado": "roxo", "Reservado": "cinza",
    "Descartado": "vermelho", "Aberta": "laranja", "Em andamento": "azul", "Concluída": "verde",
    "Cancelada": "cinza", "Atrasada": "vermelho",
    "Aguardando destino": "laranja", "Aguardando administrador": "laranja", "Aprovada": "verde", "Em trânsito": "azul",
    "Recebida": "verde", "Transferida sem aprovação": "verde", "Recusada": "vermelho",
    "Retirado": "azul", "Devolvido": "laranja", "Vistoriado": "verde", "Cancelado": "cinza",
    "Zerado": "vermelho", "Abaixo do mínimo": "vermelho", "Atenção": "laranja", "Em dia": "verde",
    "Em contagem": "azul", "Finalizada": "laranja", "Rascunho": "laranja", "Emitido": "verde", "Não iniciada": "cinza",
    "Não enviado": "cinza", "Enviando": "azul", "Enviado": "azul", "Assinando": "azul", "Aguardando o computador": "laranja",
    "Código vencido": "vermelho", "Link vencido": "vermelho", "Falha no envio": "vermelho", "Assinado": "verde", "Substituído": "cinza",
    "Pendente": "laranja", "Aprovado": "verde", "Suspenso": "laranja", "Revogado": "vermelho", "Recusado": "vermelho",
}


@dataclass(frozen=True)
class Coluna:
    rotulo: str
    direita: bool = False
    forte: bool = False
    situacao: bool = False  # mostra a bolinha colorida do status


@dataclass(frozen=True)
class Faixa:
    """Linha que atravessa a tabela: começo de um grupo ou o total do relatório."""

    rotulo: str
    # Um texto por coluna; vazio onde não há soma.
    valores: tuple[str, ...]
    total: bool = False


# ---------------------------------------------------------------- texto
def numero(v: float) -> str:
    casas = 0 if float(v).is_integer() else 2 if isinstance(v, Decimal) else 1
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def moeda(v: float) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def texto(v: Any) -> str:
    """Valor bruto do banco como se lê: data brasileira, número com ponto, sem ``em_uso``."""
    if v is None or v == "":
        return "—"
    if isinstance(v, datetime):
        return v.strftime("%d/%m/%Y %H:%M")
    if isinstance(v, date):
        return v.strftime("%d/%m/%Y")
    if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool):
        return numero(v)
    return str(v)


def _caber(t: str, fonte: str, tam: float, largura: float) -> str:
    if stringWidth(t, fonte, tam) <= largura:
        return t
    while t and stringWidth(t + "…", fonte, tam) > largura:
        t = t[:-1]
    return t.rstrip() + "…"


def _quebrar(t: str, fonte: str, tam: float, largura: float) -> list[str]:
    """Quebra por palavra; palavra maior que a coluna (nº de série, URL) quebra por letra."""
    if "\n" not in t and stringWidth(t, fonte, tam) <= largura:
        return [t]
    linhas: list[str] = []
    for trecho in t.splitlines() or [""]:
        atual = ""
        for palavra in trecho.split():
            candidata = f"{atual} {palavra}" if atual else palavra
            if stringWidth(candidata, fonte, tam) <= largura:
                atual = candidata
                continue
            if atual:
                linhas.append(atual)
            while len(palavra) > 1 and stringWidth(palavra, fonte, tam) > largura:
                n = len(palavra) - 1
                while n > 1 and stringWidth(palavra[:n], fonte, tam) > largura:
                    n -= 1
                linhas.append(palavra[:n])
                palavra = palavra[n:]
            atual = palavra
            if len(linhas) > MAX_LINHAS_CELULA:
                break
        linhas.append(atual)
        if len(linhas) > MAX_LINHAS_CELULA:
            break
    if len(linhas) > MAX_LINHAS_CELULA:
        linhas = linhas[:MAX_LINHAS_CELULA]
        linhas[-1] = _caber(linhas[-1] + " …", fonte, tam, largura)
    return linhas


# ---------------------------------------------------------------- blocos
def _marca(c: Canvas, x: float, y: float, lado: float) -> None:
    p = c.beginPath()
    for i, (px, py) in enumerate(MARCA):
        (p.lineTo if i else p.moveTo)(x + px * lado / 100, y + (100 - py) * lado / 100)
    p.close()
    c.setFillColor(VERDE)
    c.drawPath(p, stroke=0, fill=1)


class Resumo(Flowable):
    """Total em destaque e, ao lado, a composição e o ranking do relatório."""

    LARGURA_TOTAL = 36 * mm

    def __init__(self, largura: float, dados: dict) -> None:
        super().__init__()
        self.width, self.dados = largura, dados
        comp, rank = dados.get("composicao"), dados.get("ranking")
        self.comp = comp if comp and comp["itens"] else None
        self.rank = rank if rank and rank["itens"] else None
        itens = list(self.comp["itens"]) if self.comp else []
        if len(itens) > len(PALETA):
            resto = sum(i["valor"] for i in itens[len(PALETA) - 1:])
            itens = [*itens[:len(PALETA) - 1], {"rotulo": "Outros", "valor": resto, "cor": "cinza"}]
        self.itens = itens
        self.cores = [HexColor(CORES.get(i.get("cor")) or PALETA[n]) for n, i in enumerate(itens)]
        linhas = max(len(itens) + 1.7 if itens else 0, len(self.rank["itens"]) if self.rank else 0, 3)
        self.height = 15 * mm + linhas * PASSO

    def draw(self) -> None:
        self._total()
        blocos = [b for b in (self.comp and self._composicao, self.rank and self._ranking) if b]
        if not blocos:
            return
        resto = self.width - self.LARGURA_TOTAL - VAO * len(blocos)
        larguras = [resto * .43, resto * .57] if len(blocos) == 2 else [resto]
        x = self.LARGURA_TOTAL + VAO
        for bloco, largura in zip(blocos, larguras, strict=True):
            bloco(x, largura)
            x += largura + VAO

    def _total(self) -> None:
        c, h, util = self.canv, self.height, self.LARGURA_TOTAL - 10 * mm
        c.setFillColor(VERDE)
        c.roundRect(0, 0, self.LARGURA_TOTAL, h, 7, stroke=0, fill=1)
        valor, tam = numero(self.dados["total"]), 34
        while tam > 8 and stringWidth(valor, NEGRITO, tam) > util:
            tam -= 1
        c.setFillColor(VERDE_CLARO)
        c.setFont(NORMAL, 8.5)
        c.drawString(5 * mm, h - 7.5 * mm, "Total")
        c.setFillColor(white)
        c.setFont(NEGRITO, tam)
        c.drawString(5 * mm, h - 21 * mm, valor)
        c.setFont(NORMAL, 10)
        c.drawString(5 * mm, h - 27 * mm, _caber(self.dados["unidade"], NORMAL, 10, util))

    def _caixa(self, x: float, largura: float, titulo: str) -> None:
        c = self.canv
        c.setFillColor(white)
        c.setStrokeColor(LINHA)
        c.setLineWidth(.8)
        c.roundRect(x, 0, largura, self.height, 7, stroke=1, fill=1)
        c.setFillColor(TINTA)
        c.setFont(NEGRITO, 9)
        c.drawString(x + 5 * mm, self.height - 7.5 * mm, _caber(titulo, NEGRITO, 9, largura - 10 * mm))

    def _composicao(self, x: float, largura: float) -> None:
        c = self.canv
        self._caixa(x, largura, self.comp["titulo"])
        soma = sum(i["valor"] for i in self.itens) or 1
        livre = largura - 10 * mm - 2 * (len(self.itens) - 1)
        # Fatia mínima visível; o excesso sai das demais para a barra não vazar da caixa.
        fatias = [max(livre * i["valor"] / soma, 1.5) for i in self.itens]
        ajuste = livre / sum(fatias)
        px, y = x + 5 * mm, self.height - 16 * mm
        for fatia, cor in zip(fatias, self.cores, strict=True):
            c.setFillColor(cor)
            c.rect(px, y, fatia * ajuste, 4.2 * mm, stroke=0, fill=1)
            px += fatia * ajuste + 2
        for n, (i, cor) in enumerate(zip(self.itens, self.cores, strict=True)):
            yy = y - 6.5 * mm - n * PASSO
            c.setFillColor(cor)
            c.circle(x + 6 * mm, yy + 1 * mm, 1.1 * mm, stroke=0, fill=1)
            c.setFillColor(TINTA)
            c.setFont(NORMAL, 8.5)
            c.drawString(x + 9 * mm, yy, _caber(i["rotulo"], NORMAL, 8.5, largura - 34 * mm))
            c.setFont(NEGRITO, 8.5)
            c.drawRightString(x + largura - 15 * mm, yy, numero(i["valor"]))
            c.setFont(NORMAL, 8.5)
            c.setFillColor(FRACA)
            c.drawRightString(x + largura - 5 * mm, yy, f"{i['valor'] / soma * 100:.0f}%")

    def _ranking(self, x: float, largura: float) -> None:
        c = self.canv
        self._caixa(x, largura, self.rank["titulo"])
        itens, util = self.rank["itens"], largura - 10 * mm
        maior = max(i["valor"] for i in itens) or 1
        valores = [f"R$ {numero(round(i['valor']))}" if self.rank.get("moeda") else numero(i["valor"]) for i in itens]
        w_valor = max(stringWidth(v, NEGRITO, 8.5) for v in valores) + 2 * mm
        w_nome = min(max(stringWidth(i["rotulo"], NORMAL, 8.5) for i in itens) + 1, util * .56)
        bx = x + 5 * mm + w_nome + 2 * mm
        w_barra = max(x + largura - 5 * mm - w_valor - bx, 4)
        for n, (i, valor) in enumerate(zip(itens, valores, strict=True)):
            y = self.height - 15 * mm - n * PASSO
            c.setFillColor(TINTA)
            c.setFont(NORMAL, 8.5)
            c.drawString(x + 5 * mm, y, _caber(i["rotulo"], NORMAL, 8.5, w_nome))
            barra = max(w_barra * i["valor"] / maior, 2) if i["valor"] > 0 else 0
            if barra:
                raio = min(2, barra / 2)
                c.setFillColor(VERDE)
                c.roundRect(bx, y - .4 * mm, barra, 3.2 * mm, raio, stroke=0, fill=1)
                c.rect(bx, y - .4 * mm, raio, 3.2 * mm, stroke=0, fill=1)  # base reta, ponta redonda
            c.setFillColor(TINTA)
            c.setFont(NEGRITO, 8.5)
            c.drawString(bx + barra + 1.6 * mm, y, valor)


class Numeros(Flowable):
    """Os totais do relatório em destaque, lado a lado."""

    def __init__(self, largura: float, itens: Sequence[tuple[str, str]]) -> None:
        super().__init__()
        self.width, self.height, self.itens = largura, 17 * mm, itens[:4]

    def draw(self) -> None:
        c = self.canv
        w = min((self.width - VAO * (len(self.itens) - 1)) / len(self.itens), 62 * mm)
        for n, (valor, rotulo) in enumerate(self.itens):
            x = n * (w + VAO)
            c.setFillColor(FUNDO)
            c.roundRect(x, 0, w, self.height, 6, stroke=0, fill=1)
            c.setFillColor(VERDE)
            c.rect(x, 3 * mm, .9 * mm, self.height - 6 * mm, stroke=0, fill=1)
            tam = 16.0
            while tam > 9 and stringWidth(valor, NEGRITO, tam) > w - 9 * mm:
                tam -= .5
            c.setFillColor(TITULO)
            c.setFont(NEGRITO, tam)
            c.drawString(x + 5 * mm, 8.4 * mm, valor)
            c.setFillColor(FRACA)
            c.setFont(NORMAL, 8.5)
            c.drawString(x + 5 * mm, 3.7 * mm, _caber(rotulo, NORMAL, 8.5, w - 9 * mm))


class Grafico(Flowable):
    """O gráfico do relatório: barras, colunas, linha ou rosca.

    Recebe os pontos já escritos (``nome``, ``valor``, ``texto``), os mesmos que a tela mostra.
    """

    TITULO_ALTURA = 13 * mm

    def __init__(self, largura: float, dados: dict) -> None:
        super().__init__()
        self.width, self.dados, self.tipo, self.pontos = largura, dados, dados["tipo"], dados["pontos"]
        if self.tipo == "rosca":
            self.pontos = dados["fatias"]
        corpo = {"barras": len(self.pontos) * 6.4 * mm, "rosca": max(42 * mm, len(self.pontos) * 6.4 * mm)}.get(self.tipo, 52 * mm)
        self.nota = dados.get("nota") or ""
        self.height = self.TITULO_ALTURA + corpo + 5 * mm + (5 * mm if self.nota else 0)

    def draw(self) -> None:
        c = self.canv
        c.setFillColor(white)
        c.setStrokeColor(LINHA)
        c.setLineWidth(.8)
        c.roundRect(0, 0, self.width, self.height, 7, stroke=1, fill=1)
        c.setFillColor(TINTA)
        c.setFont(NEGRITO, 9.5)
        c.drawString(5 * mm, self.height - 8 * mm, _caber(self.dados["titulo"], NEGRITO, 9.5, self.width - 10 * mm))
        if self.nota:
            c.setFillColor(FRACA)
            c.setFont(NORMAL, 7.5)
            c.drawString(5 * mm, 4 * mm, _caber(self.nota, NORMAL, 7.5, self.width - 10 * mm))
        {"barras": self._barras, "colunas": self._colunas, "linha": self._linha, "rosca": self._rosca}[self.tipo]()

    def _cor(self, ponto: dict) -> Color:
        """Situação tem cor própria; o resto usa a cor do relatório."""
        propria = CORES_SITUACAO.get(ponto["nome"]) if self.dados.get("situacao") else None
        return HexColor(CORES[propria]) if propria else VERDE

    def _limites(self) -> tuple[float, float]:
        """Do menor ao maior valor, sempre com o zero dentro."""
        valores = [p["valor"] for p in self.pontos] or [0]
        menor, maior = min(0, *valores), max(0, *valores)
        return menor, maior if maior > menor else menor + 1

    def _barras(self) -> None:
        c, util, passo = self.canv, self.width - 10 * mm, 6.4 * mm
        w_nome = min(max((stringWidth(p["nome"], NORMAL, 8.5) for p in self.pontos), default=0) + 1, util * .38)
        w_valor = max((stringWidth(p["texto"], NEGRITO, 8.5) for p in self.pontos), default=0) + 2.5 * mm
        menor, maior = self._limites()
        # Com valores negativos, o texto deles fica à esquerda da barra.
        antes = w_valor if menor < 0 else 0
        bx, w = 5 * mm + w_nome + 3 * mm + antes, max(util - w_nome - 3 * mm - w_valor - antes, 10)
        zero = bx + w * -menor / (maior - menor)
        for n, p in enumerate(self.pontos):
            y = self.height - self.TITULO_ALTURA - 3.6 * mm - n * passo
            c.setFillColor(TINTA)
            c.setFont(NORMAL, 8.5)
            c.drawString(5 * mm, y, _caber(p["nome"], NORMAL, 8.5, w_nome))
            barra = w * abs(p["valor"]) / (maior - menor)
            if barra:
                barra = max(barra, 1.5)
                raio, x = min(2, barra / 2), zero if p["valor"] > 0 else zero - barra
                c.setFillColor(self._cor(p))
                c.roundRect(x, y - .5 * mm, barra, 3.6 * mm, raio, stroke=0, fill=1)
                c.rect(zero if p["valor"] > 0 else zero - raio, y - .5 * mm, raio, 3.6 * mm, stroke=0, fill=1)
            c.setFillColor(TINTA)
            c.setFont(NEGRITO, 8.5)
            if p["valor"] < 0:
                c.drawRightString(zero - barra - 1.6 * mm, y, p["texto"])
            else:
                c.drawString(zero + barra + 1.6 * mm, y, p["texto"])

    def _area(self) -> tuple[float, float, float, float]:
        """Esquerda, base, largura e altura de onde colunas e linha são desenhadas."""
        base = (5 if self.nota else 0) * mm + 11 * mm
        return 7 * mm, base, self.width - 14 * mm, self.height - self.TITULO_ALTURA - base - 3 * mm

    def _nomes(self, x: float, base: float, passo: float) -> None:
        """Nomes embaixo. Sem espaço para todos, pula alguns em vez de encavalar."""
        c = self.canv
        # "Setembro de 2026" vira "set/2026", como na tela.
        nomes = [re.sub(r"^(\w{3})\w* de (\d+)$", lambda m: f"{m[1].lower()}/{m[2]}", p["nome"]) for p in self.pontos]
        maior = max(stringWidth(nome, NORMAL, 7.5) for nome in nomes)
        pular = max(1, -int(-min(maior + 3 * mm, 26 * mm) // passo)) if self.dados["tipo"] == "linha" or len(self.pontos) > 16 else 1
        c.setFont(NORMAL, 7.5)
        c.setFillColor(FRACA)
        for n, nome in enumerate(nomes):
            # O último sempre aparece, e o intervalo é contado a partir dele.
            if (len(self.pontos) - 1 - n) % pular == 0:
                linhas = _quebrar(nome, NORMAL, 7.5, passo * pular - 1.5 * mm)[:2]
                for i, parte in enumerate(linhas):
                    meio = stringWidth(parte, NORMAL, 7.5) / 2
                    centro = min(max(x + passo * (n + .5), x + meio), x + passo * len(self.pontos) - meio)
                    c.drawCentredString(centro, base - 4 * mm - i * 3.2 * mm, parte)

    def _colunas(self) -> None:
        c, (x, base, w, h) = self.canv, self._area()
        if not self.pontos:
            return
        passo = w / len(self.pontos)
        menor, maior = self._limites()
        zero = base + h * -menor / (maior - menor)
        largura = min(passo * .62, 16 * mm)
        cabem = max(stringWidth(p["texto"], NEGRITO, 7.5) for p in self.pontos) < passo - 1
        for n, p in enumerate(self.pontos):
            altura, cx = h * abs(p["valor"]) / (maior - menor), x + passo * (n + .5)
            if altura:
                altura = max(altura, 1.5)
                raio, y = min(2.5, altura / 2, largura / 2), zero if p["valor"] > 0 else zero - altura
                c.setFillColor(self._cor(p))
                c.roundRect(cx - largura / 2, y, largura, altura, raio, stroke=0, fill=1)
                c.rect(cx - largura / 2, zero if p["valor"] > 0 else zero - raio, largura, raio, stroke=0, fill=1)
            if cabem:
                c.setFillColor(TINTA)
                c.setFont(NEGRITO, 7.5)
                c.drawCentredString(cx, zero + altura + 1.2 * mm if p["valor"] >= 0 else zero - altura - 3 * mm, p["texto"])
        c.setStrokeColor(LINHA)
        c.line(x, zero, x + w, zero)
        self._nomes(x, base, passo)

    def _linha(self) -> None:
        c, (x, base, w, h) = self.canv, self._area()
        passo = w / len(self.pontos)
        menor, maior = self._limites()

        def y(valor: float) -> float:
            return base + h * (valor - menor) / (maior - menor)

        c.setStrokeColor(LINHA)
        c.setLineWidth(.6)
        for parte in range(3):
            c.line(x, base + h * parte / 2, x + w, base + h * parte / 2)
        pontos = [(x + passo * (n + .5), y(p["valor"])) for n, p in enumerate(self.pontos)]
        c.setStrokeColor(VERDE)
        c.setLineWidth(1.6)
        c.setLineJoin(1)
        caminho = c.beginPath()
        caminho.moveTo(*pontos[0])
        for px, py in pontos[1:]:
            caminho.lineTo(px, py)
        c.drawPath(caminho, stroke=1, fill=0)
        # Só o maior e o último têm o número: um em cada ponto não se lê.
        maiores = max(range(len(pontos)), key=lambda n: self.pontos[n]["valor"])
        c.setLineWidth(1.2)
        for n in {maiores, len(pontos) - 1}:
            px, py = pontos[n]
            texto_ = self.pontos[n]["texto"]
            c.setFillColor(VERDE)
            c.setStrokeColor(white)
            c.circle(px, py, 2.6, stroke=1, fill=1)
            meio = stringWidth(texto_, NEGRITO, 8) / 2
            centro = min(max(px, x + meio), x + w - meio)
            # O fundo branco evita que a linha passe por dentro do número.
            c.setFillColor(white)
            c.rect(centro - meio - 1, py + 1.6 * mm, 2 * meio + 2, 3 * mm, stroke=0, fill=1)
            c.setFillColor(TINTA)
            c.setFont(NEGRITO, 8)
            c.drawCentredString(centro, py + 2 * mm, texto_)
        self._nomes(x, base, passo)

    def _rosca(self) -> None:
        c, soma = self.canv, sum(p["valor"] for p in self.pontos) or 1
        raio, base = 20 * mm, (5 if self.nota else 0) * mm + 3 * mm
        cx, cy = 5 * mm + raio, base + (self.height - self.TITULO_ALTURA - base) / 2
        inicio, cores = 90.0, []
        c.setStrokeColor(white)
        c.setLineWidth(1.5)
        for n, p in enumerate(self.pontos):
            propria = CORES_SITUACAO.get(p["nome"]) if self.dados.get("situacao") else None
            cor = HexColor(CORES["cinza"] if p["nome"] == "Outros" else CORES[propria] if propria else PALETA[n % len(PALETA)])
            cores.append(cor)
            angulo = 360 * p["valor"] / soma
            c.setFillColor(cor)
            if angulo >= 359.99:
                c.circle(cx, cy, raio, stroke=0, fill=1)
            elif angulo > 0:
                c.wedge(cx - raio, cy - raio, cx + raio, cy + raio, inicio, -angulo, stroke=1, fill=1)
            inicio -= angulo
        c.setFillColor(white)
        c.circle(cx, cy, raio * .62, stroke=0, fill=1)
        total, tam = self.dados["total"], 13.0
        while tam > 6 and stringWidth(total, NEGRITO, tam) > raio * 1.1:
            tam -= .5
        c.setFillColor(TITULO)
        c.setFont(NEGRITO, tam)
        c.drawCentredString(cx, cy - tam * .35, total)
        x, passo = cx + raio + 9 * mm, 6.4 * mm
        largura = min(self.width - x - 5 * mm, 100 * mm)
        topo = cy + (len(self.pontos) - 1) * passo / 2
        for n, (p, cor) in enumerate(zip(self.pontos, cores, strict=True)):
            y = topo - n * passo - 1 * mm
            c.setFillColor(cor)
            c.circle(x + 1.2 * mm, y + 1 * mm, 1.2 * mm, stroke=0, fill=1)
            c.setFillColor(TINTA)
            c.setFont(NORMAL, 8.5)
            c.drawString(x + 4.5 * mm, y, _caber(p["nome"], NORMAL, 8.5, largura - 45 * mm))
            c.setFont(NEGRITO, 8.5)
            c.drawRightString(x + largura - 12 * mm, y, p["texto"])
            c.setFont(NORMAL, 8.5)
            c.setFillColor(FRACA)
            c.drawRightString(x + largura, y, f"{p['valor'] / soma * 100:.0f}%")


class Assinatura(Flowable):
    """Duas linhas para assinar no fim do relatório."""

    def __init__(self, largura: float) -> None:
        super().__init__()
        self.width, self.height = largura, 30 * mm

    def draw(self) -> None:
        c, w = self.canv, (self.width - 16 * mm) / 2
        c.setStrokeColor(FRACA)
        c.setLineWidth(.6)
        c.setFillColor(FRACA)
        c.setFont(NORMAL, 8.5)
        for n, rotulo in enumerate(("Responsável", "Data e visto")):
            x = n * (w + 16 * mm)
            c.line(x, 8 * mm, x + w, 8 * mm)
            c.drawString(x, 4 * mm, rotulo)


class Avisos(Flowable):
    """Destaques do relatório lado a lado; o texto quebra linha, não é cortado."""

    def __init__(self, largura: float, itens: list[dict]) -> None:
        super().__init__()
        self.width, self.itens = largura, itens[:3]
        self.w = (largura - VAO * (len(self.itens) - 1)) / len(self.itens)
        estilo = ParagraphStyle("aviso", fontName=NORMAL, fontSize=8.5, leading=11, textColor=TINTA)
        self.textos = []
        for d in self.itens:
            p = Paragraph(f'<font name="{NEGRITO}">{escape(d["titulo"])}</font><br/>'
                          f'<font size="7.8" color="#5c6a63">{escape(d.get("texto") or "")}</font>', estilo)
            self.textos.append((p, p.wrap(self.w - 16 * mm, 400)[1]))
        self.height = max(h for _, h in self.textos) + 6 * mm

    def draw(self) -> None:
        c, meio = self.canv, self.height / 2
        for n, (d, (p, h)) in enumerate(zip(self.itens, self.textos, strict=True)):
            x = n * (self.w + VAO)
            forte, claro = TONS.get(d.get("tom"), TONS["info"])
            c.setFillColor(HexColor(claro))
            c.roundRect(x, 0, self.w, self.height, 6, stroke=0, fill=1)
            c.setFillColor(HexColor(forte))
            c.circle(x + 7 * mm, meio, 2.6 * mm, stroke=0, fill=1)
            c.setFillColor(white)
            c.setFont(NEGRITO, 9)
            c.drawCentredString(x + 7 * mm, meio - 3.1, "!" if d.get("tom") in ("erro", "aviso") else "i")
            p.drawOn(c, x + 12.5 * mm, meio - h / 2)


class Tabela(Flowable):
    """Tabela com cabeçalho repetido em cada página."""

    FOLGA = 6  # respiro lateral da célula
    RESPIRO = 9  # soma do respiro de cima e de baixo

    def __init__(self, largura: float, colunas: Sequence[Coluna], linhas: Sequence[Sequence[str] | Faixa]) -> None:
        super().__init__()
        self.width, self.colunas, self.inicio = largura, colunas, 0
        n = len(colunas)
        self.tam = 8.5 if n <= 8 else 7.5 if n <= 10 else 6.5
        self.entrelinha = self.tam * 1.25
        self.cores = {k: HexColor(CORES[v]) for k, v in CORES_SITUACAO.items()}
        # As somas também precisam caber na coluna.
        self.larguras = self._distribuir([linha.valores if isinstance(linha, Faixa) else linha for linha in linhas])
        self.cabecalho = [_quebrar(c.rotulo, NEGRITO, self.tam - .5, w - 2 * self.FOLGA)
                          for c, w in zip(colunas, self.larguras, strict=True)]
        self.h_cab = self._altura(self.cabecalho)
        self.linhas = [linha if isinstance(linha, Faixa) else
                       [_quebrar(str(v), self._fonte(c), self.tam, w - 2 * self.FOLGA - self._bolinha(c))
                        for c, w, v in zip(colunas, self.larguras, linha, strict=True)] for linha in linhas]
        self.alturas = [self.entrelinha + self.RESPIRO if isinstance(linha, Faixa) else self._altura(linha) for linha in self.linhas]
        self.fim = len(self.linhas)

    def _fonte(self, c: Coluna) -> str:
        return NEGRITO if c.forte else NORMAL

    def _bolinha(self, c: Coluna) -> float:
        return self.tam * .9 if c.situacao else 0

    def _altura(self, celulas: list[list[str]]) -> float:
        return max(len(c) for c in celulas) * self.entrelinha + self.RESPIRO

    def _distribuir(self, linhas: Sequence[Sequence[str]]) -> list[float]:
        """Colunas curtas ficam inteiras; o que faltar de espaço sai das compridas."""
        ideais = []
        for i, c in enumerate(self.colunas):
            maior = max((stringWidth(v, self._fonte(c), self.tam) for v in {str(linha[i]) for linha in linhas}), default=0)
            cab = max(stringWidth(p, NEGRITO, self.tam - .5) for p in c.rotulo.split() or [""])
            if len(self.colunas) <= 8:
                cab = stringWidth(c.rotulo, NEGRITO, self.tam - .5)
            ideais.append(max(maior + self._bolinha(c), cab) + 2 * self.FOLGA + 1)
        if sum(ideais) <= self.width:
            sobra = self.width / sum(ideais)
            return [w * sobra for w in ideais]
        larguras, resta, faltam = [0.0] * len(ideais), self.width, len(ideais)
        for i in sorted(range(len(ideais)), key=ideais.__getitem__):
            larguras[i] = min(ideais[i], resta / faltam)
            resta -= larguras[i]
            faltam -= 1
        return larguras

    def wrap(self, _largura: float, _altura: float) -> tuple[float, float]:
        self.height = self.h_cab + sum(self.alturas[self.inicio:self.fim])
        return self.width, self.height

    def split(self, _largura: float, altura: float) -> list[Flowable]:
        usado, corte = self.h_cab, self.inicio
        while corte < self.fim and usado + self.alturas[corte] <= altura:
            usado += self.alturas[corte]
            corte += 1
        # O nome do grupo não fica sozinho no fim da página.
        if self.inicio + 1 < corte < self.fim and isinstance(self.linhas[corte - 1], Faixa):
            corte -= 1
        if corte == self.inicio:
            return []
        if corte == self.fim:
            return [self]
        return [self._parte(self.inicio, corte), self._parte(corte, self.fim)]

    def por_grupo(self) -> list[Tabela]:
        """Uma parte para cada grupo, para começar cada um em outra página."""
        cortes = [i for i, linha in enumerate(self.linhas) if isinstance(linha, Faixa) and not linha.total]
        return [self._parte(a, b) for a, b in zip([0, *cortes[1:]], [*cortes[1:], self.fim], strict=True)]

    def _parte(self, inicio: int, fim: int) -> Tabela:
        # As partes dividem as mesmas listas: só muda o intervalo.
        nova = Tabela.__new__(Tabela)
        nova.__dict__.update(self.__dict__)
        nova.inicio, nova.fim = inicio, fim
        # O ReportLab marca quem já foi adiado uma vez; herdar a marca faria a
        # parte seguinte ser recusada como "grande demais" ao fim da página.
        nova.__dict__.pop("_postponed", None)
        nova.wrap(self.width, 0)
        return nova

    def _celulas(self, celulas: list[list[str]], topo: float, altura: float, cabecalho: bool = False) -> None:
        c, x = self.canv, 0.0
        tam = self.tam - .5 if cabecalho else self.tam
        # Um bloco de texto por linha, que só troca de fonte e de cor quando precisa:
        # abrir um por célula era metade do tempo de um relatório grande.
        bloco, fonte_atual, cor_atual = c.beginText(), None, None
        for col, largura, partes in zip(self.colunas, self.larguras, celulas, strict=True):
            y = topo - (altura - len(partes) * self.entrelinha) / 2 - self.entrelinha + (self.entrelinha - tam) / 2 + tam * .14
            recuo = 0.0
            cor: Color = FRACA if cabecalho else TINTA
            if not cabecalho:
                if col.situacao:
                    if bolinha := self.cores.get(partes[0]):
                        c.setFillColor(bolinha)
                        c.circle(x + self.FOLGA + self.tam * .26, y + tam * .34, self.tam * .26, stroke=0, fill=1)
                        recuo = self._bolinha(col)
                elif col.direita and partes[0].startswith("-"):
                    cor = NEGATIVO
            fonte = NEGRITO if cabecalho else self._fonte(col)
            if cor is not cor_atual:
                bloco.setFillColor(cor)
                cor_atual = cor
            if fonte != fonte_atual:
                bloco.setFont(fonte, tam)
                fonte_atual = fonte
            for parte in partes:
                esquerda = x + largura - self.FOLGA - stringWidth(parte, fonte, tam) if col.direita else x + self.FOLGA + recuo
                bloco.setTextOrigin(esquerda, y)
                bloco.textOut(parte)
                y -= self.entrelinha
            x += largura
        c.drawText(bloco)

    def _faixa(self, faixa: Faixa, topo: float, altura: float) -> None:
        c = self.canv
        c.setFillColor(white if faixa.total else VERDE_FAIXA)
        c.rect(0, topo - altura, self.width, altura, stroke=0, fill=1)
        if faixa.total:
            c.setStrokeColor(VERDE)
            c.setLineWidth(1.2)
            c.line(0, topo, self.width, topo)
            c.setStrokeColor(LINHA)
            c.setLineWidth(.5)
        y = topo - altura / 2 - self.tam * .36
        c.setFillColor(TITULO)
        c.setFont(NEGRITO, self.tam)
        x, livre = 0.0, self.width
        for valor, largura in zip(faixa.valores, self.larguras, strict=True):
            if valor:
                livre = min(livre, x + largura - self.FOLGA - stringWidth(valor, NEGRITO, self.tam))
                c.drawRightString(x + largura - self.FOLGA, y, valor)
            x += largura
        if livre > 3 * self.FOLGA:
            c.drawString(self.FOLGA, y, _caber(faixa.rotulo, NEGRITO, self.tam, livre - 2 * self.FOLGA))

    def draw(self) -> None:
        c, topo = self.canv, self.height
        c.setFillColor(FUNDO)
        c.rect(0, topo - self.h_cab, self.width, self.h_cab, stroke=0, fill=1)
        self._celulas(self.cabecalho, topo, self.h_cab, cabecalho=True)
        topo -= self.h_cab
        c.setStrokeColor(VERDE)
        c.setLineWidth(1)
        c.line(0, topo, self.width, topo)
        c.setStrokeColor(LINHA)
        c.setLineWidth(.5)
        for i in range(self.inicio, self.fim):
            if isinstance(self.linhas[i], Faixa):
                self._faixa(self.linhas[i], topo, self.alturas[i])
            else:
                self._celulas(self.linhas[i], topo, self.alturas[i])
            topo -= self.alturas[i]
            c.line(0, topo, self.width, topo)


# ---------------------------------------------------------------- documento
def _canvas_com_rodape(rodape: str, cortado: bool = False) -> type[Canvas]:
    class Numerado(Canvas):
        """Só depois da última página se sabe o total de "Página 1 de N"."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self._guardadas: list[dict] = []

        def showPage(self) -> None:
            self._guardadas.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            guardadas = self._guardadas
            for estado in guardadas:
                self.__dict__.update(estado)
                direita = self._pagesize[0] - MARGEM
                self.setStrokeColor(LINHA)
                self.setLineWidth(.6)
                self.line(MARGEM, 13 * mm, direita, 13 * mm)
                self.setFillColor(FRACA)
                self.setFont(NORMAL, 7.5)
                self.drawString(MARGEM, 8.5 * mm, _caber(rodape, NORMAL, 7.5, direita - MARGEM - 35 * mm))
                self.drawRightString(direita, 8.5 * mm, f"Página {self._pageNumber}" + ("" if cortado else f" de {len(guardadas)}"))
                super().showPage()
            super().save()

    return Numerado


def gerar(
    titulo: str,
    subtitulo: str,
    colunas: Sequence[Coluna],
    linhas: Sequence[Sequence[str] | Faixa],
    *,
    resumo: dict | None = None,
    empresa: str | None = None,
    autor: str | None = None,
    numeros: Sequence[tuple[str, str]] = (),
    filtros: str = "",
    deitada: bool | None = None,
    quebrar_grupos: bool = False,
    assinatura: bool = False,
    grafico: dict | None = None,
    sem_tabela: bool = False,
    cortado: bool = False,
    notas: Sequence[tuple[str, str]] = (),
) -> bytes:
    """Monta o PDF. ``resumo`` é o dicionário do catálogo (total, composição, ranking, destaques).

    ``deitada`` vazia escolhe a folha pela quantidade de colunas. ``cortado`` avisa que faltam
    linhas (prévia): o rodapé não diz um total de páginas que não é o do arquivo. ``notas`` são
    linhas "rótulo: texto" depois da tabela.
    """
    pagina = landscape(A4) if (len(colunas) > 7 if deitada is None else deitada) else A4
    largura, altura = pagina
    util = largura - 2 * MARGEM
    empresa = empresa or ""
    gerado = "Gerado em " + datetime.now(FUSO).strftime("%d/%m/%Y às %H:%M") + (f" por {autor}" if autor else "")

    def primeira(c: Canvas, _doc: BaseDocTemplate) -> None:
        c.setFillColor(VERDE)
        c.rect(0, altura - 2.2 * mm, largura, 2.2 * mm, stroke=0, fill=1)
        _marca(c, MARGEM, altura - 20 * mm, 7 * mm)
        c.setFillColor(TITULO)
        c.setFont(NEGRITO, 14)
        c.drawString(MARGEM + 9.5 * mm, altura - 18.4 * mm, "Nexus")
        c.setFillColor(TINTA)
        c.setFont(NEGRITO, 9)
        c.drawRightString(largura - MARGEM, altura - 15.6 * mm, _caber(empresa, NEGRITO, 9, util * .7))
        c.setFillColor(FRACA)
        c.setFont(NORMAL, 8)
        c.drawRightString(largura - MARGEM, altura - (19.6 if empresa else 17.6) * mm, _caber(gerado, NORMAL, 8, util * .7))

    def demais(c: Canvas, _doc: BaseDocTemplate) -> None:
        c.setFillColor(VERDE)
        c.rect(0, altura - 1.4 * mm, largura, 1.4 * mm, stroke=0, fill=1)
        _marca(c, MARGEM, altura - 14 * mm, 4 * mm)
        c.setFillColor(TINTA)
        c.setFont(NEGRITO, 9)
        c.drawString(MARGEM + 6 * mm, altura - 13.1 * mm, _caber(titulo, NEGRITO, 9, util * .55))
        c.setFillColor(FRACA)
        c.setFont(NORMAL, 8)
        c.drawRightString(largura - MARGEM, altura - 13.1 * mm, _caber(empresa, NORMAL, 8, util * .35))

    def quadro(topo: float) -> list[Frame]:
        return [Frame(MARGEM, 17 * mm, util, altura - 17 * mm - topo, 0, 0, 0, 0)]

    def estilo(tam: float, cor: Color, fonte: str = NORMAL) -> ParagraphStyle:
        return ParagraphStyle("p", fontName=fonte, fontSize=tam, leading=tam * 1.25, textColor=cor)

    historia: list[Flowable] = [
        NextPageTemplate("demais"),
        Paragraph(escape(titulo), estilo(22, TITULO, NEGRITO)),
        Spacer(1, 1 * mm),
        Paragraph(escape(subtitulo), estilo(9.5, FRACA)),
    ]
    if filtros:
        historia += [Spacer(1, 1 * mm), Paragraph(f'<font name="{NEGRITO}">Filtros:</font> {escape(filtros)}', estilo(9.5, FRACA))]
    historia.append(Spacer(1, 6 * mm))
    if numeros:
        historia += [Numeros(util, numeros), Spacer(1, 6 * mm)]
    if resumo is not None:
        historia += [Resumo(util, resumo), Spacer(1, 4 * mm)]
        if resumo.get("destaques"):
            historia += [Avisos(util, resumo["destaques"]), Spacer(1, 4 * mm)]
        historia.append(Spacer(1, 3 * mm))
        if linhas:
            historia += [Paragraph("Detalhamento", estilo(11, TINTA, NEGRITO)), Spacer(1, 2.5 * mm)]
    if grafico and grafico["pontos"]:
        historia += [Grafico(util, grafico), Spacer(1, 6 * mm)]
    if linhas:
        tabela = Tabela(util, colunas, linhas)
        for n, parte in enumerate(tabela.por_grupo() if quebrar_grupos else [tabela]):
            historia += [PageBreak(), parte] if n else [parte]
    elif not sem_tabela:
        historia.append(Paragraph("Nenhum registro encontrado com esses filtros.", estilo(10, FRACA)))

    if notas:
        historia.append(Spacer(1, 6 * mm))
        for rotulo, valor in notas:
            historia += [Paragraph(f'<font name="{NEGRITO}">{escape(rotulo)}:</font> {escape(valor)}', estilo(10, TINTA)), Spacer(1, 1.5 * mm)]
    if assinatura:
        historia.append(Assinatura(util))

    buf = io.BytesIO()
    doc = BaseDocTemplate(buf, pagesize=pagina, title=titulo, author="Nexus")
    doc.addPageTemplates([
        PageTemplate("primeira", quadro(27 * mm), onPage=primeira),
        PageTemplate("demais", quadro(19 * mm), onPage=demais),
    ])
    rodape = "  ·  ".join(p for p in ("Nexus", titulo, empresa) if p)
    doc.build(historia, canvasmaker=_canvas_com_rodape(rodape, cortado))
    return buf.getvalue()


# ---------------------------------------------------------------- entradas
_MOEDA = {"Valor", "Custo"}
_SITUACAO = {"Status", "Situação"}
_CODIGOS = _SITUACAO | {"Tipo", "Aquisição", "Domínio"}


def de_lista(titulo: str, headers: Sequence[str], rows: Sequence[Sequence[Any]], subtitulo: str = "",
             *, empresa: str | None = None, autor: str | None = None) -> bytes:
    """Lista simples: recebe os valores brutos e descobre o tipo de cada coluna."""
    rows = [list(r) for r in rows]
    colunas, prontas = [], []
    for i, h in enumerate(headers):
        valores = [r[i] for r in rows]
        numericos = [isinstance(v, (int, float, Decimal)) for v in valores if v not in (None, "")]
        eh_numero = bool(numericos) and all(numericos)
        colunas.append(Coluna(h, direita=eh_numero, forte=i == 0, situacao=h in _SITUACAO))
        if h in _MOEDA and eh_numero:
            prontas.append([moeda(v) if v not in (None, "") else "—" for v in valores])
        elif h in _CODIGOS:
            prontas.append([ROTULOS.get(str(v), str(v)[:1].upper() + str(v)[1:].replace("_", " ")) if v else "—"
                            for v in valores])
        else:
            prontas.append([texto(v) for v in valores])
    linhas = list(zip(*prontas, strict=True)) if rows else []
    return gerar(titulo, subtitulo, colunas, linhas, empresa=empresa, autor=autor)


def do_catalogo(dados: dict, linhas: Sequence[Sequence[str]], *, empresa: str | None = None,
                autor: str | None = None) -> bytes:
    """Relatório da tela nova: resumo, gráficos, avisos e a tabela já em texto."""
    colunas = [Coluna(c["rotulo"], direita=c["tipo"] in ("numero", "moeda"), forte=bool(c.get("forte")) or i == 0,
                      situacao=c["rotulo"] in _SITUACAO)
               for i, c in enumerate(dados["tabela"]["colunas"])]
    planta = "Todas as plantas" if dados["planta"] == "todas" else f"Planta {dados['planta']}"
    fonte = dados["fonte"][:1].upper() + dados["fonte"][1:]
    return gerar(dados["titulo"], f"{planta}  ·  {fonte}", colunas, linhas, resumo=dados, empresa=empresa, autor=autor)
