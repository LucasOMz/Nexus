"""A assinatura que vai no fim de todo e-mail, como as do Outlook.

É uma só para o sistema. O logo segue dentro da mensagem (`cid:`): o Outlook e o
Gmail bloqueiam imagem embutida no HTML (`data:`) e pedem permissão para baixar
imagem de fora.
"""
from __future__ import annotations

from base64 import b64decode, b64encode
from binascii import Error as Base64Invalido
from html import escape
from io import BytesIO
from pathlib import Path

from fastapi import HTTPException
from PIL import Image, ImageOps

from app.core.uploads import MIB, validar_imagem
from app.models.notificacao import ConfiguracaoSMTP

CID = "assinatura-nexus"
MAX_LOGO = MIB
DESPEDIDA = "Atenciosamente,"
CAMPOS = ("nome", "setor", "telefone", "email", "site", "rodape")
PADRAO = {
    "ativa": False, "nome": "Equipe de TI", "setor": "Suporte e inventário de equipamentos",
    "telefone": "", "email": "", "site": "",
    "rodape": "Mensagem automática do Nexus. Em caso de dúvida, fale com a equipe de TI.",
}
_LOGO_NEXUS = Path(__file__).resolve().parents[2] / "frontend" / "icons" / "assinatura-email.png"
# Espaço do logo no e-mail. A imagem é guardada com o triplo, para telas nítidas.
_LARGURA, _ALTURA, _NITIDEZ = 116, 80, 3
_FONTE = "font-family:'Segoe UI',Arial,sans-serif;"


def dados(cfg: ConfiguracaoSMTP | None) -> dict:
    return {**PADRAO, **((cfg.assinatura_email if cfg is not None else None) or {})}


def ativa(cfg: ConfiguracaoSMTP | None) -> bool:
    return bool(dados(cfg)["ativa"])


def logo(cfg: ConfiguracaoSMTP | None) -> bytes:
    return (cfg.assinatura_logo if cfg is not None else None) or _LOGO_NEXUS.read_bytes()


def ler_logo(texto: str) -> bytes:
    """A imagem escolhida na tela (base64, com ou sem `data:`), reduzida para PNG."""
    try:
        conteudo = b64decode(texto.partition(",")[2] if texto.startswith("data:") else texto, validate=True)
    except (Base64Invalido, ValueError) as exc:
        raise HTTPException(400, "Envie uma imagem válida em PNG, JPG.") from exc
    if len(conteudo) > MAX_LOGO:
        raise HTTPException(413, "A imagem passa de 1 MB.")
    validar_imagem(conteudo, formatos=("PNG", "JPEG"))
    with Image.open(BytesIO(conteudo)) as original:
        imagem = ImageOps.exif_transpose(original).convert("RGBA")
    imagem.thumbnail((_LARGURA * _NITIDEZ, _ALTURA * _NITIDEZ), Image.Resampling.LANCZOS)
    saida = BytesIO()
    imagem.save(saida, "PNG", optimize=True)
    return saida.getvalue()


def _tamanho(conteudo: bytes) -> tuple[int, int]:
    with Image.open(BytesIO(conteudo)) as imagem:
        largura, altura = imagem.size
    escala = min(_LARGURA / largura, _ALTURA / altura, 1)
    return max(1, round(largura * escala)), max(1, round(altura * escala))


def em_texto(cfg: ConfiguracaoSMTP | None) -> str:
    d = dados(cfg)
    linhas = "\n".join(d[c] for c in CAMPOS[:-1] if d[c])
    # "-- " é a marca de assinatura que os programas de e-mail reconhecem.
    return "\n\n".join(p for p in ("-- \n" + linhas if linhas else "", d["rodape"]) if p)


def em_html(cfg: ConfiguracaoSMTP | None) -> str:
    """Tabela com estilo em cada célula: é o que o Outlook para Windows entende."""
    d = {c: escape(v) if isinstance(v, str) else v for c, v in dados(cfg).items()}
    site = d["site"] if d["site"].startswith(("http://", "https://")) else f"https://{d['site']}"
    link = '<a href="{}" style="color:#0b7a4b;text-decoration:none">{}</a>'
    contatos = [c for c in (
        d["telefone"],
        d["email"] and link.format(f"mailto:{d['email']}", d["email"]),
        d["site"] and link.format(site, d["site"].removeprefix("https://").removeprefix("http://").rstrip("/")),
    ) if c]
    linhas = [f'<div style="font-size:17px;line-height:22px;font-weight:700;color:#0f261d">{d["nome"]}</div>'] if d["nome"] else []
    if d["setor"]:
        linhas.append(f'<div style="font-size:13px;line-height:19px;color:#55615d">{d["setor"]}</div>')
    if contatos:
        linhas.append('<div style="font-size:13px;line-height:19px;padding-top:7px;color:#33433b">' + "<br>".join(contatos) + "</div>")
    largura, altura = _tamanho(logo(cfg))
    html = (
        f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="border-collapse:collapse;margin-top:20px;{_FONTE}"><tr>'
        f'<td style="padding:4px 20px 4px 0;vertical-align:middle"><img src="cid:{CID}" width="{largura}" height="{altura}" alt="" style="display:block;border:0"></td>'
        f'<td style="border-left:3px solid #0b7a4b;padding:4px 0 4px 20px;vertical-align:middle;{_FONTE}">{"".join(linhas)}</td></tr></table>'
    )
    if d["rodape"]:
        html += (f'<div style="{_FONTE}font-size:11px;line-height:16px;color:#6b7873;margin-top:16px;padding-top:10px;'
                 f'border-top:1px solid #e3e8e6">{d["rodape"]}</div>')
    return html


def para_a_tela(html: str, cfg: ConfiguracaoSMTP | None) -> str:
    """O navegador não abre `cid:`; na prévia, a imagem vai embutida."""
    return html.replace(f"cid:{CID}", "data:image/png;base64," + b64encode(logo(cfg)).decode())
