"""Envio dos relatórios agendados, chamado pelo agendador de e-mail.

Cada relatório salvo pode ter uma agenda: dias da semana, hora e os e-mails.
O relatório é gerado **com as permissões de quem o salvou**, na hora do envio:
se a pessoa perdeu o acesso ou foi desativada, o envio para.

Sem SMTP configurado, o envio vencido fica na fila e sai, uma vez só, assim que
ele for configurado.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from html import escape
from typing import Annotated

from fastapi import HTTPException
from pydantic import AfterValidator
from sqlalchemy.orm import Session

from app.models.core import FiltroSalvo, Usuario
from app.services import email_service
from app.services import relatorios_arquivo as arquivo
from app.services import relatorios_catalogo as catalogo
from app.services import relatorios_montador as montador

log = logging.getLogger(__name__)
LINHAS_NO_EMAIL = 100
TIPO_EMAILS = "relatorio_emails"
TIPO_FILA = "relatorio_envio"
MAX_EMAILS = 50
MAX_TENTATIVAS = 3
# Aceita domínio interno (empresa.local); recusa espaço, vírgula e quebra de linha.
EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
def _email(valor: str) -> str:
    valor = valor.strip()
    if not EMAIL.fullmatch(valor) or len(valor) > 160:
        raise ValueError(f"“{valor[:80]}” não é um e-mail válido.")
    return valor


def _sem_repetir(valores: list[str]) -> list[str]:
    unicos: dict[str, str] = {}
    for v in valores:
        unicos.setdefault(v.lower(), v)
    return list(unicos.values())


Email = Annotated[str, AfterValidator(_email)]
Emails = Annotated[list[Email], AfterValidator(_sem_repetir)]
# Muitos servidores de e-mail recusam mensagens de 10 MB, e o anexo cresce um terço ao ser enviado.
MAX_ANEXO = 7 * 1024 * 1024


def vencido(agenda: dict, agora: datetime) -> bool:
    """Está na fila, ou hoje é dia de envio, a hora já passou e ainda não foi enviado hoje."""
    if agenda.get("pendente"):
        return True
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


def _anexo(db: Session, dono: Usuario, planta_id: int | None, f: FiltroSalvo, dados: dict, agenda: dict) -> tuple[email_service.Anexo | None, str]:
    """O arquivo do relatório, ou o motivo de o e-mail ir sem ele."""
    from app.routers.relatorios_catalogo import _nome_arquivo

    formato = agenda["anexo"]
    try:
        if f.filtros.get("relatorio") == montador.CHAVE:
            conteudo = arquivo.gerar(_acesso(db, dono, planta_id), _definicao(f), formato, f.nome,
                                      arquivo.Opcoes(**(agenda.get("opcoes") or {}))).conteudo
        else:
            conteudo = arquivo.gerar_pronto(db, dados, formato, dono.nome)
    except HTTPException as e:
        # Grande demais para o formato: o e-mail ainda leva o começo do relatório.
        return None, f"O arquivo não foi anexado. {e.detail}"
    if len(conteudo) > MAX_ANEXO:
        return None, "O arquivo ficou grande demais para o e-mail. Baixe o relatório pelo Nexus."
    return email_service.Anexo(_nome_arquivo(f.nome, formato), conteudo, arquivo.TIPOS[formato]), ""


def emails_da_agenda(db: Session, agenda: dict) -> list[str]:
    """Os endereços da agenda. A que foi criada antes guardava as contas, e não os e-mails."""
    if "emails" in agenda:
        return agenda["emails"]
    usuarios = db.query(Usuario.email).filter(Usuario.id.in_(agenda.get("destinatarios") or [0]), Usuario.ativo.is_(True),
                                              Usuario.deleted_at.is_(None), Usuario.email.isnot(None))
    return [email for email, in usuarios]


def lista_de_emails(db: Session, user: Usuario) -> FiltroSalvo | None:
    return db.query(FiltroSalvo).filter(FiltroSalvo.usuario_id == user.id, FiltroSalvo.tipo == TIPO_EMAILS,
                                        FiltroSalvo.deleted_at.is_(None)).order_by(FiltroSalvo.id).first()


def fila(db: Session, user: Usuario) -> list[FiltroSalvo]:
    return db.query(FiltroSalvo).filter(FiltroSalvo.usuario_id == user.id, FiltroSalvo.tipo == TIPO_FILA,
                                        FiltroSalvo.deleted_at.is_(None)).order_by(FiltroSalvo.id).all()


def do_usuario(db: Session, user: Usuario) -> dict:
    """Os endereços guardados e os envios que esperam o SMTP, só da própria pessoa."""
    guardados = lista_de_emails(db, user)
    # Quem nunca mexeu na lista começa com o próprio e-mail.
    emails = guardados.filtros.get("emails", []) if guardados else [user.email] if user.email and EMAIL.fullmatch(user.email) else []
    return {"emails": emails, "fila": [{"id": f.id, "nome": f.nome, "emails": f.filtros["envio"]["emails"], "erro": f.filtros["envio"].get("erro")}
                                       for f in fila(db, user)]}


@dataclass
class Resultado:
    enviados: int = 0
    # Endereço e o motivo de não ter chegado.
    falhas: dict[str, str] = field(default_factory=dict)


def mandar(db: Session, dono: Usuario, planta_id: int | None, f: FiltroSalvo, envio: dict) -> Resultado:
    """Gera o relatório e envia a cada endereço. Um endereço recusado não impede os outros."""
    r = Resultado()
    dados = gerar(db, dono, planta_id, f)
    if envio.get("so_com_resultado") and not dados["total"]:
        return r
    anexo, aviso = _anexo(db, dono, planta_id, f, dados, envio) if envio.get("anexo") else (None, "")
    texto, html = corpo_texto(dados), corpo_html(dados)
    if aviso:
        texto, html = f"{texto}\n\n{aviso}", f"{html}<p>{escape(aviso)}</p>"
    for email in emails_da_agenda(db, envio):
        try:
            email_service.enviar(db, email, f"Relatório: {f.nome}", texto, html, **({"anexo": anexo} if anexo else {}))
            r.enviados += 1
        except (email_service.SMTPNaoConfigurado, email_service.FalhaEnvio) as e:
            r.falhas[email] = str(e)
    return r


def _tentar(db: Session, f: FiltroSalvo, envio: dict) -> tuple[Resultado, str | None]:
    """O envio feito pelo agendador: um relatório ruim não para os outros."""
    from app.routers.relatorios_catalogo import planta_do_agendamento

    try:
        dono = db.get(Usuario, f.usuario_id)
        if dono is None or not dono.ativo or dono.deleted_at is not None:
            raise HTTPException(403, "Quem agendou não está mais ativo.")
        r = mandar(db, dono, planta_do_agendamento(dono, f), f, envio)
        return r, "; ".join(f"{email}: {motivo}" for email, motivo in r.falhas.items()) or None
    except HTTPException as e:
        return Resultado(), str(e.detail)
    except Exception as e:  # noqa: BLE001
        log.exception("Relatórios: falha ao enviar %s", f.id)
        # Um erro do banco deixaria a gravação do resultado presa junto.
        db.rollback()
        return Resultado(), type(e).__name__


def _despachar_fila(db: Session) -> int:
    """Os envios pedidos enquanto não havia SMTP."""
    enviados = 0
    for f in db.query(FiltroSalvo).filter(FiltroSalvo.tipo == TIPO_FILA, FiltroSalvo.deleted_at.is_(None)).order_by(FiltroSalvo.id).all():
        envio = f.filtros["envio"]
        if envio.get("tentativas", 0) >= MAX_TENTATIVAS:
            continue
        r, erro = _tentar(db, f, envio)
        enviados += r.enviados
        if erro:
            # Quem já recebeu não recebe de novo na próxima tentativa.
            f.filtros = {**f.filtros, "envio": {**envio, "emails": list(r.falhas) or envio["emails"], "erro": erro, "tentativas": envio.get("tentativas", 0) + 1}}
        else:
            db.delete(f)
        db.commit()
    return enviados


def despachar(db: Session, agora: datetime | None = None) -> int:
    from app.routers.relatorios_catalogo import TIPO

    agora = agora or datetime.now().astimezone()
    email_pronto = email_service.pronto(db)[0]
    enviados = _despachar_fila(db) if email_pronto else 0
    for f in db.query(FiltroSalvo).filter(FiltroSalvo.tipo == TIPO, FiltroSalvo.deleted_at.is_(None)).all():
        agenda = (f.filtros or {}).get("agenda")
        if not agenda or not vencido(agenda, agora):
            continue
        if email_pronto:
            r, erro = _tentar(db, f, agenda)
            enviados += r.enviados
            # Também quando não havia resultado: hoje já foi conferido.
            nova = {**agenda, "ultimo_envio": agora.isoformat(), "ultimo_erro": erro, "pendente": None}
        elif agenda.get("pendente"):
            continue
        else:
            nova = {**agenda, "pendente": agora.isoformat()}
        f.filtros = {**f.filtros, "agenda": nova}
        db.commit()
    return enviados
