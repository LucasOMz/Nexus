"""Envio dos relatórios agendados, chamado pelo agendador de e-mail.

Cada relatório salvo pode ter uma agenda: dias da semana, hora e quem recebe.
O relatório é gerado **com as permissões de quem o salvou**, na hora do envio:
se a pessoa perdeu o acesso ou foi desativada, o envio para.
"""
from __future__ import annotations

import logging
from datetime import datetime
from html import escape

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.core import FiltroSalvo, Usuario
from app.services import email_service
from app.services import relatorios_arquivo as arquivo
from app.services import relatorios_catalogo as catalogo
from app.services import relatorios_montador as montador

log = logging.getLogger(__name__)
LINHAS_NO_EMAIL = 100
# Muitos servidores de e-mail recusam mensagens de 10 MB, e o anexo cresce um terço ao ser enviado.
MAX_ANEXO = 7 * 1024 * 1024


def vencido(agenda: dict, agora: datetime) -> bool:
    """Hoje é dia de envio, a hora já passou e ainda não foi enviado hoje."""
    if agora.weekday() not in (agenda.get("dias") or []):
        return False
    if agora.strftime("%H:%M") < agenda.get("hora", "08:00"):
        return False
    return (agenda.get("ultimo_envio") or "")[:10] != agora.date().isoformat()


def corpo_html(dados: dict) -> str:
    colunas = dados["tabela"]["colunas"]
    linhas = dados["tabela"]["linhas"]
    th = "".join(f'<th style="text-align:left;padding:6px 10px;border-bottom:1px solid #ccc">{escape(c["rotulo"])}</th>' for c in colunas)
    trs = "".join(
        "<tr>" + "".join(f'<td style="padding:6px 10px;border-bottom:1px solid #eee">{escape(catalogo.valor_texto(c, linha.get(c["chave"])))}</td>'
                         for c in colunas) + "</tr>"
        for linha in linhas[:LINHAS_NO_EMAIL])
    total = dados["tabela"].get("total", len(linhas))
    resto = f"<p>…e mais {total - LINHAS_NO_EMAIL} linhas. Abra o relatório no Nexus para ver tudo.</p>" if total > LINHAS_NO_EMAIL else ""
    destaques = "".join(f"<li><b>{escape(d['titulo'])}</b> — {escape(d['texto'])}</li>" for d in dados.get("destaques", []))
    return (f"<h2 style=\"margin:0\">{escape(dados['titulo'])}</h2>"
            f"<p style=\"color:#555\">{dados['total']} {escape(dados['unidade'])} · fonte: {escape(dados['fonte'])} · planta: {escape(dados['planta'])}</p>"
            + (f"<ul>{destaques}</ul>" if destaques else "")
            + f'<table style="border-collapse:collapse;font-family:sans-serif;font-size:13px"><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>'
            + resto)


def corpo_texto(dados: dict) -> str:
    colunas = dados["tabela"]["colunas"]
    linhas = [" · ".join(catalogo.valor_texto(c, linha.get(c["chave"])) for c in colunas)
              for linha in dados["tabela"]["linhas"][:LINHAS_NO_EMAIL]]
    return f"{dados['titulo']}\n{dados['total']} {dados['unidade']} · {dados['fonte']}\n\n" + "\n".join(linhas)


def _acesso(db: Session, dono: Usuario, planta_id: int | None) -> montador.Acesso:
    acesso = montador.Acesso(db, dono, planta_id)
    if "relatorios" not in acesso.modulos:
        raise HTTPException(403, "Quem agendou não tem mais acesso a Relatórios.")
    return acesso


def _definicao(f: FiltroSalvo) -> montador.Definicao:
    return montador.Definicao.model_validate(f.filtros["definicao"])


def gerar(db: Session, dono: Usuario, planta_id: int | None, f: FiltroSalvo) -> dict:
    """Gera um relatório salvo, pronto ou montado, com o acesso de quem o salvou."""
    if f.filtros.get("relatorio") != montador.CHAVE:
        return catalogo.gerar(db, dono, planta_id, f.filtros["relatorio"], f.filtros.get("params") or {})
    return arquivo.para_email(_acesso(db, dono, planta_id), f.nome, _definicao(f), LINHAS_NO_EMAIL)


def _anexo(db: Session, dono: Usuario, planta_id: int | None, f: FiltroSalvo, dados: dict, formato: str) -> tuple[email_service.Anexo | None, str]:
    """O arquivo do relatório, ou o motivo de o e-mail ir sem ele."""
    from app.routers.relatorios_catalogo import _nome_arquivo

    try:
        if f.filtros.get("relatorio") == montador.CHAVE:
            conteudo = arquivo.gerar(_acesso(db, dono, planta_id), _definicao(f), formato, f.nome).conteudo
        else:
            conteudo = arquivo.gerar_pronto(db, dados, formato, dono.nome)
    except HTTPException as e:
        # Grande demais para o formato: o e-mail ainda leva o começo do relatório.
        return None, f"O arquivo não foi anexado. {e.detail}"
    if len(conteudo) > MAX_ANEXO:
        return None, "O arquivo ficou grande demais para o e-mail. Baixe o relatório pelo Nexus."
    return email_service.Anexo(_nome_arquivo(f.nome, formato), conteudo, arquivo.TIPOS[formato]), ""


def despachar(db: Session, agora: datetime | None = None) -> int:
    from app.routers.relatorios_catalogo import TIPO, planta_do_agendamento

    agora = agora or datetime.now().astimezone()
    enviados = 0
    salvos = db.query(FiltroSalvo).filter(FiltroSalvo.tipo == TIPO, FiltroSalvo.deleted_at.is_(None)).all()
    for f in salvos:
        agenda = (f.filtros or {}).get("agenda")
        if not agenda or not vencido(agenda, agora):
            continue
        dono = db.get(Usuario, f.usuario_id)
        filtros = dict(f.filtros)
        nova = dict(agenda, ultimo_envio=agora.isoformat(), ultimo_erro=None)
        try:
            if dono is None or not dono.ativo or dono.deleted_at is not None:
                raise HTTPException(403, "Quem agendou não está mais ativo.")
            planta_id = planta_do_agendamento(dono, f)
            dados = gerar(db, dono, planta_id, f)
            if agenda.get("so_com_resultado") and not dados["total"]:
                continue
            anexo, aviso = _anexo(db, dono, planta_id, f, dados, agenda["anexo"]) if agenda.get("anexo") else (None, "")
            texto, html = corpo_texto(dados), corpo_html(dados)
            if aviso:
                texto, html = f"{texto}\n\n{aviso}", f"{html}<p>{escape(aviso)}</p>"
            destinos = db.query(Usuario).filter(Usuario.id.in_(agenda.get("destinatarios") or [0]), Usuario.ativo.is_(True),
                                                Usuario.deleted_at.is_(None), Usuario.email.isnot(None)).all()
            for u in destinos:
                email_service.enviar(db, u.email, f"Relatório: {f.nome}", texto, html, **({"anexo": anexo} if anexo else {}))
                enviados += 1
        except HTTPException as e:
            nova["ultimo_erro"] = str(e.detail)
        except (email_service.SMTPNaoConfigurado, email_service.FalhaEnvio) as e:
            nova["ultimo_erro"] = str(e)
        except Exception as e:  # noqa: BLE001 — um relatório ruim não para os outros
            log.exception("Relatórios: falha ao enviar o agendado %s", f.id)
            # Um erro do banco deixaria a gravação da agenda presa junto.
            db.rollback()
            nova["ultimo_erro"] = type(e).__name__
        finally:
            # Também quando não havia resultado: hoje já foi conferido.
            filtros["agenda"] = nova
            f.filtros = filtros
            db.commit()
    return enviados
