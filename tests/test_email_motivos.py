"""Cada falha de envio diz o seu motivo, e não "não respondeu" para todas."""
from __future__ import annotations

import smtplib
import socket
import ssl

import pytest

from app.models.notificacao import ConfiguracaoSMTP
from app.services import email_service
from tests.conftest import TestingSession


@pytest.mark.parametrize("erro, trecho", [
    (ssl.SSLCertVerificationError(1, "certificate verify failed"), "não confia no certificado"),
    (ssl.SSLError(1, "wrong version number"), "não com a segurança escolhida"),
    (smtplib.SMTPNotSupportedError("STARTTLS extension not supported by server."), "não aceita a segurança"),
    (smtplib.SMTPServerDisconnected("fechou"), "encerrou a conexão"),
    (smtplib.SMTPDataError(554, b"conte\xc3\xbado recusado"), "554 conteúdo recusado"),
    (smtplib.SMTPAuthenticationError(535, b"nao"), "usuário ou a senha"),
    (smtplib.SMTPRecipientsRefused({}), "recusou o destinatário"),
    (smtplib.SMTPSenderRefused(550, b"nao", "x"), "recusou o remetente"),
    (socket.gaierror(-2, "Name or service not known"), "não foi encontrado"),
    (TimeoutError("timed out"), "não respondeu em"),
    (ConnectionRefusedError(111, "recusada"), "recusou a conexão"),
    (OSError(113, "sem rota"), "Não foi possível conectar"),
    (UnicodeEncodeError("ascii", "ç", 0, 1, "fora"), "acentos ou símbolos"),
])
def test_o_motivo_certo(client, monkeypatch, erro, trecho):
    def falhar(*_, **__):
        raise erro

    if isinstance(erro, ssl.SSLCertVerificationError):
        erro.verify_message = "self-signed certificate"
    monkeypatch.setattr(email_service.smtplib, "SMTP", falhar)
    with TestingSession() as db:
        db.merge(ConfiguracaoSMTP(id=1, ativo=True, host="smtp.teste", porta=587, seguranca="tls", remetente_email="nexus@empresa.example"))
        db.commit()
        with pytest.raises(email_service.FalhaEnvio, match=trecho):
            email_service.testar(db, "maria@empresa.example")
