"""Avisos por e-mail: quem recebe e quando, por objeto, e a mensagem padrão."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core.security import create_access_token
from app.models.contrato import Contrato
from app.models.core import Ativo, LogAuditoria, Usuario
from app.models.emprestimo import Emprestimo, SituacaoEmprestimo
from app.models.impressora import AtivoImpressora, EstadoMonitorImpressora, SuprimentoImpressora
from app.models.notificacao import AvisoEmail, ConfiguracaoSMTP, EmailEnviado
from app.services import email_service
from app.services import notificacoes_email as ne
from tests.conftest import TestingSession
from tests.test_transferencias import _ativo as _ativo_ti
from tests.test_transferencias import _planta, _solicitar, _usuario

API = "/api/v1/avisos-email"
TI = "ti@empresa.example"
MEIO_DIA = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)


@pytest.fixture
def caixa(client, monkeypatch):
    """SMTP pronto, e uma lista no lugar do servidor."""
    with TestingSession.begin() as db:
        db.add(ConfiguracaoSMTP(id=1, ativo=True, host="smtp.empresa.example", porta=587, seguranca="tls",
                                remetente_email="nexus@empresa.example", remetente_nome="Nexus", hora_inicio=7, hora_fim=19))
    saida: list[tuple[str, str, str]] = []
    monkeypatch.setattr(email_service, "enviar", lambda db, para, assunto, texto, html=None: saida.append((para, assunto, texto)))
    return saida


def _ciclo(quando=MEIO_DIA):
    with TestingSession() as db:
        return ne.despachar(db, quando)


def _emprestimo(dias: int, **config) -> int:
    """Um equipamento já retirado, com a devolução a tantos dias de hoje."""
    with TestingSession.begin() as db:
        ativo = Ativo(planta_id=1, dominio="ti", tipo_item="ativo", status="em_uso", patrimonio="NB-0001", numero_serie="S1")
        db.add(ativo)
        db.flush()
        prazo = datetime.combine(date.today() + timedelta(days=dias), datetime.min.time().replace(hour=15))
        emp = Emprestimo(ativo_id=ativo.id, planta_id=1, retirado_por_nome="Maria Silva", situacao=SituacaoEmprestimo.RETIRADO,
                         devolucao_prevista=prazo)
        db.add(emp)
        db.flush()
        _avisos(db, "emprestimo", emp.id, {"pessoa": True, "pessoa_email": "maria@empresa.example", "ti": True, "antes": 3,
                                           "no_dia": True, "atraso": 2, **config})
        return emp.id


def _avisos(db, tipo, id_, config):
    db.add(AvisoEmail(tipo=tipo, referencia_id=id_, config={"ativo": True, "emails": [TI], **config}, estado={}))


# --- empréstimo ------------------------------------------------------------
@pytest.mark.parametrize(("dias", "assunto"), [(5, None), (3, "Devolução próxima"), (0, "Devolução é hoje"), (-1, "Devolução atrasada")])
def test_emprestimo_avisa_a_pessoa_e_a_ti_no_momento_certo(caixa, dias, assunto):
    _emprestimo(dias)
    _ciclo()
    _ciclo(MEIO_DIA + timedelta(minutes=10))
    assert [(p, a) for p, a, _ in caixa] == ([] if assunto is None else [(TI, f"{assunto}: NB-0001"), ("maria@empresa.example", f"{assunto}: NB-0001")])


def test_atraso_repete_no_intervalo_e_para_quando_devolve(caixa):
    id_ = _emprestimo(-1, pessoa=False)
    for depois in (0, 1, 2, 3):
        _ciclo(MEIO_DIA + timedelta(days=depois))
    assert len(caixa) == 2
    with TestingSession.begin() as db:
        db.get(Emprestimo, id_).situacao = SituacaoEmprestimo.DEVOLVIDO
    _ciclo(MEIO_DIA + timedelta(days=6))
    assert len(caixa) == 2


def test_prazo_estendido_avisa_de_novo(caixa):
    id_ = _emprestimo(0, pessoa=False)
    _ciclo()
    with TestingSession.begin() as db:
        db.get(Emprestimo, id_).devolucao_prevista += timedelta(days=2)
    _ciclo()
    assert [a for _, a, _ in caixa] == ["Devolução é hoje: NB-0001", "Devolução próxima: NB-0001"]


def test_desligado_ou_sem_avisos_nao_sai_nada(caixa):
    id_ = _emprestimo(-1, ativo=False)
    _ciclo()
    with TestingSession.begin() as db:
        db.query(AvisoEmail).filter_by(referencia_id=id_).delete()
    _ciclo()
    assert caixa == []


# --- envio -----------------------------------------------------------------
def test_horario_de_envio_e_registro_na_auditoria(caixa):
    _emprestimo(0, pessoa=False)
    assert _ciclo(MEIO_DIA.replace(hour=3)).enviados == 0 and caixa == []
    assert _ciclo().enviados == 1
    with TestingSession() as db:
        log = db.query(LogAuditoria).filter_by(acao="aviso_email").one()
        assert log.entidade == "emprestimo" and log.diff["para"] == TI


def test_endereco_recusado_nao_segura_os_outros_e_tenta_uma_hora_depois(caixa, monkeypatch):
    _emprestimo(0)

    def enviar(db, para, assunto, texto, html=None):
        if para == TI:
            raise email_service.DestinatarioRecusado("recusado")
        caixa.append((para, assunto, texto))

    monkeypatch.setattr(email_service, "enviar", enviar)
    r = _ciclo()
    assert (r.enviados, r.falhas) == (1, 1)
    assert _ciclo(MEIO_DIA + timedelta(minutes=30)).falhas == 0
    assert _ciclo(MEIO_DIA + timedelta(minutes=61)).falhas == 1


def test_servidor_fora_do_ar_para_o_ciclo(caixa, monkeypatch):
    _emprestimo(0)

    def fora(*a, **k):
        raise email_service.FalhaEnvio("sem conexão")

    monkeypatch.setattr(email_service, "enviar", fora)
    assert _ciclo().falhas == 1
    with TestingSession() as db:
        assert db.query(EmailEnviado).count() == 1


# --- transferência -----------------------------------------------------------
def test_transferencia_avisa_cada_etapa_e_junta_o_lote(client, auth_headers, caixa):
    a, b = _planta(client, auth_headers, "Bonito", "BON"), _planta(client, auth_headers, "Tatuí", "TAT")
    ha, hb = _usuario(client, auth_headers, "origem@teste.com", a), _usuario(client, auth_headers, "destino@teste.com", b)
    avisos = json.dumps({"emails": [TI]})
    ids = [_solicitar(client, ha, a, _ativo_ti(client, ha, a, p)["id"], b, lote="L-1", avisos=avisos).json()["id"] for p in ("TR-1", "TR-2")]
    _ciclo()
    assert [x[1] for x in caixa] == ["Transferência aguardando aprovação: 2 equipamentos"]
    assert "TR-1" in caixa[0][2] and "TR-2" in caixa[0][2] and "De: Bonito" in caixa[0][2] and "Para: Tatuí" in caixa[0][2]
    for id_ in ids:
        client.post(f"/api/v1/transferencias/{id_}/aprovar", headers=hb)
    _ciclo()
    for id_ in ids:
        client.post(f"/api/v1/transferencias/{id_}/aprovar", headers=auth_headers)
    client.post(f"/api/v1/transferencias/{ids[0]}/enviar", data={"transporte": "Correios"}, headers=ha)
    _ciclo()
    client.post(f"/api/v1/transferencias/{ids[0]}/receber", headers=hb)
    _ciclo()
    _ciclo()
    assert [x[1] for x in caixa[1:]] == [
        "Transferência aguardando aprovação: 2 equipamentos", "Transferência aprovada: 2 equipamentos",
        "Transferência saiu para entrega: TR-1", "Transferência recebida: TR-1"]


def test_transferencia_sem_email_e_recusada_antes_de_gravar(client, auth_headers):
    b = _planta(client, auth_headers, "Tatuí", "TAT")
    ativo = _ativo_ti(client, auth_headers, 1, "TR-3")
    r = _solicitar(client, auth_headers, 1, ativo["id"], b, avisos=json.dumps({"emails": []}))
    assert r.status_code == 422 and "e-mail" in r.json()["detail"]
    assert _solicitar(client, auth_headers, 1, ativo["id"], b).status_code == 201


# --- contrato ----------------------------------------------------------------
def test_contrato_avisa_so_no_marco_mais_proximo(caixa):
    hoje = MEIO_DIA.date()
    with TestingSession.begin() as db:
        c = Contrato(numero="LOC-001", tipo="locacao", inicio=hoje - timedelta(days=300), fim=hoje + timedelta(days=30))
        db.add(c)
        db.flush()
        _avisos(db, "contrato", c.id, {"antes": 30, "lembrete": 7, "ultimo_dia": True})
    for depois in (0, 1, 23, 24, 30, 31):
        _ciclo(MEIO_DIA + timedelta(days=depois))
    assert [t.splitlines()[0] for _, _, t in caixa] == ["O contrato termina em 30 dias.", "O contrato termina em 7 dias.", "Hoje é o último dia do contrato."]


# --- impressora ----------------------------------------------------------------
def _impressora(patrimonio="IMP-1", planta_id=1) -> int:
    with TestingSession.begin() as db:
        ativo = Ativo(planta_id=planta_id, dominio="impressora", tipo_item="ativo", status="em_uso", patrimonio=patrimonio, numero_serie=patrimonio)
        db.add(ativo)
        db.flush()
        db.add(AtivoImpressora(ativo_id=ativo.id, hostname=patrimonio.lower()))
        return ativo.id


def _nivel(id_: int, percentual: float, comunicacao: str = "online"):
    agora = datetime.now(timezone.utc)
    with TestingSession.begin() as db:
        e = db.get(EstadoMonitorImpressora, id_)
        if e is None:
            e = EstadoMonitorImpressora(ativo_id=id_)
            db.add(e)
        e.endereco = "imp-1"
        e.suprimentos = [{"indice": "1", "tipo": 21, "descricao": "Toner preto", "percentual": percentual}]
        e.comunicacao, e.tentativa_em, e.sucesso_em = comunicacao, agora, agora


def test_impressora_avisa_uma_vez_por_queda(client, caixa):
    id_ = _impressora()
    with TestingSession.begin() as db:
        db.add(SuprimentoImpressora(ativo_id=id_, tipo="toner", modelo="T1", estoque_atual=1, estoque_minimo=1))
        db.add(SuprimentoImpressora(ativo_id=id_, tipo="cilindro", modelo="C1", estoque_atual=0, estoque_minimo=0))
        _avisos(db, "impressora", id_, {"toner": 15, "estoque": True, "pecas": True})
    _nivel(id_, 12)
    _ciclo()
    assert len(caixa) == 1 and "Toner preto: 12%" in caixa[0][2] and "T1: 1 em estoque" in caixa[0][2] and "C1" not in caixa[0][2]
    # Oscilar perto do limite, ou ficar sem resposta, não abre outro aviso.
    for nivel, com in ((17, "online"), (11, "online"), (11, "sem_resposta"), (10, "online")):
        _nivel(id_, nivel, com)
        _ciclo()
    assert len(caixa) == 1
    _nivel(id_, 98)
    _ciclo()
    _nivel(id_, 9)
    _ciclo()
    assert len(caixa) == 2 and "T1" not in caixa[1][2]


def test_usar_em_todas_as_impressoras_da_planta(client, auth_headers):
    outra = _planta(client, auth_headers, "Tatuí", "TAT")
    a, b, fora = _impressora("IMP-1"), _impressora("IMP-2"), _impressora("IMP-3", outra)
    r = client.put(f"{API}/impressora/{a}?planta_toda=true", headers=auth_headers, json={"emails": [TI], "toner": 20})
    assert r.json()["quantidade"] == 2, r.text
    assert client.get(f"{API}/impressora/{b}", headers=auth_headers).json()["avisos"]["toner"] == 20
    assert client.get(f"{API}/impressora/{fora}", headers=auth_headers).json()["configurado"] is False


# --- telas ---------------------------------------------------------------------
def test_cadastro_abre_tudo_ligado_e_lembra_o_ultimo(client, auth_headers):
    novo = client.get(f"{API}/contrato", headers=auth_headers).json()
    assert novo["avisos"] == {"ativo": True, "emails": ["admin@teste.com"], "antes": 30, "lembrete": 7, "ultimo_dia": True} and novo["email_pronto"] is False
    corpo = {"numero": "LOC-9", "tipo": "locacao", "inicio": "2026-01-01", "fim": "2027-01-01", "valor_mensal": 100}
    assert client.post("/api/v1/contratos", headers=auth_headers, json={**corpo, "avisos": {"emails": []}}).status_code == 422
    r = client.post("/api/v1/contratos", headers=auth_headers, json={**corpo, "avisos": {"emails": [TI], "antes": 60}})
    assert r.status_code == 201, r.text
    assert client.get(f"{API}/contrato", headers=auth_headers).json()["avisos"]["antes"] == 60
    # Editar sem mandar os avisos não os apaga.
    assert client.put(f"/api/v1/contratos/{r.json()['id']}", headers=auth_headers, json=corpo).status_code == 200
    assert client.get(f"{API}/contrato/{r.json()['id']}", headers=auth_headers).json()["avisos"]["emails"] == [TI]


def test_emprestimo_pede_email_de_quem_nao_tem(client, auth_headers):
    ativo = _ativo_ti(client, auth_headers, 1, "EMP-1")
    corpo = {"ativo_id": ativo["id"], "retirado_por_nome": "Maria"}
    so_pessoa = {"pessoa": True, "ti": False}
    r = client.post("/api/v1/emprestimos", headers=auth_headers, json={**corpo, "avisos": so_pessoa})
    assert r.status_code == 422 and "e-mail dela" in r.json()["detail"]
    r = client.post("/api/v1/emprestimos", headers=auth_headers, json={**corpo, "avisos": {**so_pessoa, "pessoa_email": "maria@empresa.example"}})
    assert r.status_code == 201, r.text
    visto = client.get(f"{API}/emprestimo/{r.json()['id']}", headers=auth_headers).json()
    assert visto["pessoa"] == {"nome": "Maria", "email": None} and visto["avisos"]["pessoa_email"] == "maria@empresa.example"
    # O próximo empréstimo não herda o e-mail desta pessoa.
    assert client.get(f"{API}/emprestimo", headers=auth_headers).json()["avisos"]["pessoa_email"] is None


def test_acesso_segue_o_do_objeto(client, auth_headers):
    outra = _planta(client, auth_headers, "Tatuí", "TAT")
    imp = _impressora("IMP-9", outra)
    da_matriz = _usuario(client, auth_headers, "matriz@teste.com", 1)
    assert client.get(f"{API}/impressora/{imp}", headers=da_matriz).status_code == 404
    assert client.put(f"{API}/impressora/{imp}", headers=da_matriz, json={"emails": [TI]}).status_code == 404
    with TestingSession.begin() as db:
        leitor = Usuario(nome="Leitor", email="leitor@teste.com", senha_hash="s", papel="leitor", ativo=True, planta_id=1)
        db.add(leitor)
        db.flush()
        h = {"Authorization": f"Bearer {create_access_token(leitor.id, 'leitor')}"}
    meu = _impressora("IMP-8")
    assert client.put(f"{API}/impressora/{meu}", headers=h, json={"emails": [TI]}).status_code == 403


# --- mensagem padrão ---------------------------------------------------------------
def test_mensagem_padrao_veste_os_emails(client, auth_headers, monkeypatch):
    url = "/api/v1/notificacoes-email/mensagem"
    texto = {"assunto_prefixo": "[TI]", "saudacao": "Oi, {nome}!", "assinatura": "Equipe <TI>"}
    assert client.put(url, headers=auth_headers, json=texto).status_code == 200
    assert client.get(url, headers=auth_headers).json()["saudacao"] == "Oi, {nome}!"
    p = client.post(f"{url}/previa", headers=auth_headers, json={**texto, "aviso": "contrato_vencendo"}).json()
    assert p["assunto"].startswith("[TI] Contrato perto do fim") and "Oi, Maria!" in p["html"] and "Equipe &lt;TI&gt;" in p["html"]
    tecnico = _usuario(client, auth_headers, "tecnico@teste.com", 1)
    assert client.get(url, headers=tecnico).status_code == 403
    # Salvar o servidor não mexe no texto.
    smtp = client.get("/api/v1/notificacoes-email/smtp", headers=auth_headers)
    assert "assunto_prefixo" not in smtp.json()
