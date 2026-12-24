"""A mensagem padrão: o que todo e-mail do sistema tem em comum.

O administrador escreve uma vez o começo do assunto, a saudação e a
assinatura. Cada tela só entrega o miolo, e aqui ele é vestido.
"""
from __future__ import annotations

import re
from html import escape

from app.models.notificacao import ConfiguracaoSMTP
from app.services import email_assinatura

SAUDACAO = "Olá, {nome}."
ASSINATURA = "Mensagem automática do Nexus."
_LINK = re.compile(r"https?://[^\s<]+")


def saudacao(cfg: ConfiguracaoSMTP | None, nome: str | None) -> str:
    """Sem saber o nome de quem recebe, "Olá, {nome}." vira "Olá."."""
    texto = cfg.saudacao if cfg is not None and cfg.saudacao is not None else SAUDACAO
    primeiro = (nome or "").split()
    if primeiro:
        return texto.replace("{nome}", primeiro[0]).strip()
    return re.sub(r"[,\s]*\{nome\}", "", texto).strip()


def assinatura(cfg: ConfiguracaoSMTP | None) -> str:
    return (cfg.assinatura if cfg is not None and cfg.assinatura is not None else ASSINATURA).strip()


def paragrafos(texto: str) -> str:
    """Texto puro em parágrafos, com os links clicáveis."""
    seguro = _LINK.sub(lambda m: f'<a href="{m[0]}" style="color:#0b7a4b">{m[0]}</a>', escape(texto.strip()))
    return "".join(f'<p style="margin:0 0 12px">{p}</p>' for p in seguro.replace("\n\n", "\0").replace("\n", "<br>").split("\0") if p.strip())


def tabela(linhas: list[tuple[str, str]]) -> str:
    return ('<table style="border-collapse:collapse;width:100%;margin:4px 0 16px;background:#f4f7f6">'
            + "".join(f'<tr><td style="padding:7px 12px;color:#55615d;width:38%;vertical-align:top">{escape(r)}</td>'
                      f'<td style="padding:7px 12px">{escape(v)}</td></tr>' for r, v in linhas) + "</table>")


def vestir(cfg: ConfiguracaoSMTP | None, nome: str | None, texto: str, html: str | None = None) -> tuple[str, str]:
    """Põe a saudação antes e a assinatura depois. Devolve o e-mail em texto e em HTML."""
    ola, fim = saudacao(cfg, nome), assinatura(cfg)
    if email_assinatura.ativa(cfg):
        # O texto de fábrica repetiria o rodapé da assinatura.
        fim = email_assinatura.DESPEDIDA if fim == ASSINATURA else fim
        rodape = (paragrafos(fim) if fim else "") + email_assinatura.em_html(cfg)
        fim = "\n\n".join(p for p in (fim, email_assinatura.em_texto(cfg)) if p)
    else:
        rodape = f'<div style="border-top:1px solid #e3e8e6;margin-top:16px;padding-top:12px;color:#55615d;font-size:12px">{paragrafos(fim)}</div>' if fim else ""
    corpo_texto = "\n\n".join(p for p in (ola, texto.strip(), fim) if p) + "\n"
    corpo_html = (
        '<div style="font-family:Arial,sans-serif;font-size:14px;line-height:1.5;color:#1c2422;border-top:4px solid #0b7a4b;padding:20px">'
        + (paragrafos(ola) if ola else "") + (html or paragrafos(texto))
        + rodape + "</div>")
    return corpo_texto, corpo_html
