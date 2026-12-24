"""A assinatura com logo que vai no fim de todo e-mail."""
from __future__ import annotations

from base64 import b64encode
from io import BytesIO

import pytest
from PIL import Image

from app.models.notificacao import ConfiguracaoSMTP
from app.services import email_assinatura, email_service
from tests.conftest import TestingSession

URL = "/api/v1/notificacoes-email/assinatura"
DADOS = {"ativa": True, "nome": "Equipe <TI>", "setor": "Suporte", "telefone": "(11) 5555-0100",
         "email": "ti@empresa.example", "site": "nexus.empresa.example", "rodape": "Mensagem automática."}


@pytest.fixture
def enviados(client, monkeypatch):
    mensagens = []

    class Servidor:
        def __init__(self, *a, **k): ...
        def __enter__(self): return self
        def __exit__(self, *a): ...
        def ehlo(self): ...
        def send_message(self, msg): mensagens.append(msg)

    monkeypatch.setattr(email_service.smtplib, "SMTP", Servidor)
    with TestingSession() as db:
        db.merge(ConfiguracaoSMTP(id=1, ativo=True, host="smtp.teste", porta=25, seguranca="nenhuma", remetente_email="nexus@empresa.example"))
        db.commit()
    return mensagens


def _imagem(formato="PNG", tamanho=(900, 300)) -> str:
    saida = BytesIO()
    Image.new("RGB", tamanho, "#0b7a4b").save(saida, formato)
    return f"data:image/{formato.lower()};base64," + b64encode(saida.getvalue()).decode()


def _enviar(anexo=None):
    with TestingSession() as db:
        email_service.enviar(db, "maria@empresa.example", "Aviso", "Texto do aviso.", anexo=anexo, nome="Maria")


def test_comeca_desligada_e_o_email_nao_muda(client, auth_headers, enviados):
    assert client.get(URL, headers=auth_headers).json()["ativa"] is False
    _enviar()
    html = enviados[0].get_body(("html",)).get_content()
    assert "cid:" not in html and "Mensagem automática do Nexus." in html
    assert not [p for p in enviados[0].walk() if p.get_content_maintype() == "image"]


def test_ligada_vai_com_o_logo_dentro_da_mensagem(client, auth_headers, enviados):
    assert client.put(URL, headers=auth_headers, json=DADOS).status_code == 200
    _enviar(email_service.Anexo("r.pdf", b"%PDF-1.4", "application/pdf"))
    msg = enviados[0]
    html, texto = msg.get_body(("html",)).get_content(), msg.get_body(("plain",)).get_content()
    assert "Atenciosamente," in html and "Equipe &lt;TI&gt;" in html and "<TI>" not in html
    assert 'href="mailto:ti@empresa.example"' in html and 'href="https://nexus.empresa.example"' in html
    # O texto de fábrica não aparece duas vezes.
    assert html.count("Mensagem automática") == texto.count("Mensagem automática") == 1
    assert "-- \nEquipe <TI>\nSuporte\n(11) 5555-0100" in texto
    logo = next(p for p in msg.walk() if p.get_content_type() == "image/png")
    assert logo["Content-ID"] == f"<{email_assinatura.CID}>" and f"cid:{email_assinatura.CID}" in html
    # O logo acompanha o HTML e não entra na lista de anexos.
    assert [a.get_filename() for a in msg.iter_attachments()] == ["r.pdf"]


def test_campo_vazio_some_e_a_despedida_salva_fica(client, auth_headers, enviados):
    client.put("/api/v1/notificacoes-email/mensagem", headers=auth_headers, json={"assinatura": "Até logo,"})
    client.put(URL, headers=auth_headers, json={**DADOS, "telefone": "", "email": "", "site": ""})
    _enviar()
    html = enviados[0].get_body(("html",)).get_content()
    assert "Até logo," in html and "Atenciosamente" not in html and "href=" not in html


def test_logo_da_empresa_e_reduzido_mantido_e_removido(client, auth_headers):
    assert client.put(URL, headers=auth_headers, json={**DADOS, "logo": _imagem("JPEG", (2000, 500))}).json()["tem_logo"] is True
    with TestingSession() as db:
        cfg = email_service.configuracao(db)
        assert Image.open(BytesIO(cfg.assinatura_logo)).size == (348, 87)
        assert 'width="116" height="29"' in email_assinatura.em_html(cfg)
    # Salvar de novo sem mandar o logo mantém o que está guardado.
    assert client.put(URL, headers=auth_headers, json=DADOS).json()["tem_logo"] is True
    assert client.put(URL, headers=auth_headers, json={**DADOS, "logo": ""}).json()["tem_logo"] is False


@pytest.mark.parametrize("ruim", [
    {"nome": ""}, {"email": "sem-arroba"}, {"site": "javascript:alert(1)"}, {"logo": "data:image/png;base64,AAAA"},
    {"logo": "não é base64"}, {"logo": "data:image/gif;base64," + _imagem("GIF").partition(",")[2]},
])
def test_recusa_dados_invalidos(client, auth_headers, ruim):
    assert client.put(URL, headers=auth_headers, json={**DADOS, **ruim}).status_code == 400


def test_recusa_logo_grande(client, auth_headers):
    grande = b64encode(b"\0" * (1024 * 1024 + 1)).decode()
    assert client.put(URL, headers=auth_headers, json={**DADOS, "logo": grande}).status_code == 413


def test_previas_nao_salvam_e_so_o_administrador_acessa(client, auth_headers):
    html = client.post(f"{URL}/previa", headers=auth_headers, json=DADOS).json()["html"]
    assert "data:image/png;base64," in html and "cid:" not in html
    assert client.get(URL, headers=auth_headers).json()["ativa"] is False
    client.put(URL, headers=auth_headers, json=DADOS)
    mensagem = client.post("/api/v1/notificacoes-email/mensagem/previa", headers=auth_headers, json={}).json()["html"]
    assert "Equipe &lt;TI&gt;" in mensagem and "data:image/png;base64," in mensagem
    for metodo, rota in (("GET", URL), ("PUT", URL), ("POST", f"{URL}/previa")):
        assert client.request(metodo, rota, json=DADOS).status_code == 401
