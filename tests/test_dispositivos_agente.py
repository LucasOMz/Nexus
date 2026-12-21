"""Vínculo por chave do dispositivo (agente 1.2).

## O que estes testes travam

1. **Uma máquina não derruba outra.** Outro equipamento com o mesmo serial
   cai na fila como conflito; o vínculo de quem já reportava continua.
   Era a causa do "token expirado" que aparecia do nada.
2. **Sem chave, sem sessão.** O desafio só é entregue a dispositivo
   aprovado, é de uso único e a assinatura precisa bater com a chave.
3. **Aprovação automática segue a política**: domínio permitido e conta de
   computador ativa no AD. Fora disso, fila.
4. **Hostname fora do padrão / localidade sem cadastro vai para a fila**,
   com IP, MAC, modelo e serial para a TI decidir a planta ou recusar.
5. **Suspensão pelo AD** vale por máquina e pode ser desligada na ficha.
6. **Agente 1.1 migra sozinho**: apresenta o token antigo uma vez e passa a
   usar a chave; o token fixo deixa de valer.
7. **Ao aprovar, o inventário guardado na fila vai para o ativo.**
"""
from __future__ import annotations

import base64

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from app.models.agente import DispositivoAgente, TokenAgente
from app.models.core import Ativo, ConfiguracaoSistema, Planta, PlantaLocalidade
from app.models.ti import AtivoTI
from app.services import agente_service
from app.services import dispositivos_agente as svc
from tests.conftest import TestingSession

API = "/api/v1"


def _b64(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).rstrip(b"=").decode()


class Maquina:
    """Faz o papel do agente: chave própria, inscrição, desafio e sessão."""

    def __init__(self, client, *, hostname="SMAT0001", serial="PF3XK2LM", uuid="4C4C4544-0042-3510-8051-B7C04F4A3232",
                 dominio="empresa.local", no_dominio=True, rs=False):
        self.client = client
        self.chave = ec.generate_private_key(ec.SECP256R1())
        numeros = self.chave.public_key().public_numbers()
        self.publica = f"P256:{_b64(numeros.x.to_bytes(32, 'big'))}.{_b64(numeros.y.to_bytes(32, 'big'))}"
        self.hostname, self.serial, self.uuid = hostname, serial, uuid
        self.dominio, self.no_dominio, self.rs = dominio, no_dominio, rs
        self.id = None

    def assinar(self, texto: str) -> str:
        der = self.chave.sign(texto.encode(), ec.ECDSA(hashes.SHA256()))
        if not self.rs:
            return _b64(der)
        r, s = decode_dss_signature(der)
        return _b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))

    def inscrever(self, headers=None, **extra):
        corpo = {
            "chave": self.publica, "protecao": "tpm", "sistema": "windows", "versao": "1.2.0",
            "hostname": self.hostname, "dominio": self.dominio, "no_dominio": self.no_dominio,
            "serial": self.serial, "uuid": self.uuid, "sid": "S-1-5-21-1",
            "assinatura": self.assinar(f"nexus.inscricao.v1\n{self.publica}\n{self.hostname}\n{self.serial}"),
            "basico": {"hostname": self.hostname, "so": "Windows 11 Pro", "fabricante": "Dell Inc.",
                       "modelo": "OptiPlex 7090", "cpu": "i7", "ram_gb": 16, "dominio": self.dominio},
            "detalhes": {"rede": [{"mac": "A4:BB:6D:12:34:56", "ips": ["10.0.1.42"]}]},
            **extra,
        }
        r = self.client.post(f"{API}/agente/dispositivos", json=corpo, headers=headers or {})
        if r.status_code == 200:
            self.id = r.json()["dispositivo_id"]
        return r

    def desafio(self):
        return self.client.post(f"{API}/agente/dispositivos/desafio", json={"dispositivo_id": self.id})

    def sessao(self):
        d = self.desafio().json()
        assert "desafio" in d, d
        r = self.client.post(f"{API}/agente/dispositivos/sessao", json={
            "dispositivo_id": self.id, "desafio": d["desafio"],
            "assinatura": self.assinar(f"nexus.sessao.v1\n{self.id}\n{d['desafio']}")})
        return r

    def bearer(self):
        r = self.sessao()
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(autouse=True)
def _limites():
    from app.core.rate_limit import SlidingWindowLimiter
    from app.routers import dispositivos_agente as rota

    rota._INSCRICAO = SlidingWindowLimiter(10_000, 60)
    rota._DESAFIO = SlidingWindowLimiter(10_000, 60)


@pytest.fixture()
def ad(monkeypatch):
    """AD simulado: hostname → ativa | desativada | inexistente."""
    contas: dict[str, str] = {}
    monkeypatch.setattr(svc, "ad_configurado", lambda db: True)
    from app.services import ldap_service

    monkeypatch.setattr(ldap_service, "buscar_computador", lambda cfg, nome: contas.get(nome.upper(), "inexistente"))
    return contas


def _config(**campos):
    with TestingSession() as db:
        cfg = db.get(ConfiguracaoSistema, 1) or ConfiguracaoSistema(id=1)
        db.add(cfg)
        for k, v in campos.items():
            setattr(cfg, k, v)
        db.commit()


def _disp(disp_id) -> DispositivoAgente:
    with TestingSession() as db:
        return db.get(DispositivoAgente, disp_id)


# ---------------------------------------------------------------------------
def test_dominio_e_ad_ativo_aprova_sozinho_e_cria_o_ativo(client, ad):
    ad["SMAT0001"] = "ativa"
    m = Maquina(client)
    r = m.inscrever()
    assert r.status_code == 200, r.text
    assert r.json()["estado"] == "aprovado"
    assert len(r.json()["codigo_conferencia"]) == 9
    d = _disp(m.id)
    assert d.aprovacao == "automatica_ad"
    with TestingSession() as db:
        ativo = db.get(Ativo, d.ativo_id)
        assert ativo.numero_serie == "PF3XK2LM"
        assert db.get(AtivoTI, ativo.id).hostname == "SMAT0001"

    h = m.bearer()
    r = client.post(f"{API}/agente/inventario", json={"basico": {"hostname": "SMAT0001"}}, headers=h)
    assert r.status_code == 200, r.text


def test_assinatura_r_s_do_windows_tambem_vale(client, ad):
    ad["SMAT0001"] = "ativa"
    m = Maquina(client, rs=True)
    assert m.inscrever().json()["estado"] == "aprovado"
    assert m.sessao().status_code == 200


def test_assinatura_errada_e_recusada(client):
    m = Maquina(client)
    outra = Maquina(client)
    m.assinar = outra.assinar
    assert m.inscrever().status_code == 401


def test_fora_do_dominio_vai_para_a_fila_e_recebe_desafio_so_depois_de_aprovado(client, auth_headers):
    m = Maquina(client, no_dominio=False, dominio="WORKGROUP")
    r = m.inscrever()
    assert r.json()["estado"] == "pendente"
    assert "desafio" not in m.desafio().json()
    assert "fora_do_dominio" in _disp(m.id).motivos

    fila = client.get(f"{API}/admin/agente/dispositivos?situacao=fila", headers=auth_headers).json()["itens"]
    item = fila[0]
    assert item["ip"] == "10.0.1.42" and item["mac"] == "A4:BB:6D:12:34:56"
    assert item["modelo"] == "OptiPlex 7090" and item["serial"] == "PF3XK2LM"

    planta = client.get(f"{API}/admin/agente/resumo", headers=auth_headers).json()
    assert planta["pendentes"] == 1
    r = client.post(f"{API}/admin/agente/dispositivos/{m.id}/aprovar",
                    json={"acao": "criar", "planta_id": 1, "patrimonio": "TI-0001"}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["estado"] == "aprovado"
    # O inventário guardado na fila foi aplicado no ativo novo.
    with TestingSession() as db:
        ativo = db.get(Ativo, _disp(m.id).ativo_id)
        assert ativo.patrimonio == "TI-0001"
    assert m.sessao().status_code == 200


def test_dominio_fora_da_lista_nao_aprova_sozinho(client, ad):
    ad["SMAT0001"] = "ativa"
    _config(agente_dominios_permitidos="corp.empresa.com.br")
    m = Maquina(client)
    assert m.inscrever().json()["estado"] == "pendente"
    assert "dominio_nao_permitido" in _disp(m.id).motivos


def test_aprovacao_automatica_desligada_manda_tudo_para_a_fila(client, ad):
    ad["SMAT0001"] = "ativa"
    _config(agente_aprovacao_automatica=False)
    m = Maquina(client)
    assert m.inscrever().json()["estado"] == "pendente"


def test_conta_ad_criada_depois_aprova_na_reavaliacao(client, ad):
    m = Maquina(client)
    assert m.inscrever().json()["estado"] == "pendente"
    assert "conta_ad_inexistente" in _disp(m.id).motivos
    ad["SMAT0001"] = "ativa"
    with TestingSession() as db:
        d = db.get(DispositivoAgente, m.id)
        d.avaliado_em = d.ad_verificado_em = None
        db.commit()
    assert m.desafio().json()["estado"] == "aprovado"


def test_outra_maquina_com_o_mesmo_serial_nao_derruba_a_primeira(client, ad):
    ad["SMAT0001"] = ad["SMAT0002"] = "ativa"
    primeira = Maquina(client)
    primeira.inscrever()
    h = primeira.bearer()

    segunda = Maquina(client, hostname="SMAT0002", uuid="AAAA1111-2222-3333-4444-555566667777")
    r = segunda.inscrever()
    assert r.json()["estado"] == "pendente"
    assert "serial_duplicado" in _disp(segunda.id).motivos
    # A primeira continua reportando.
    assert client.post(f"{API}/agente/inventario", json={"basico": {}}, headers=h).status_code == 200
    assert primeira.sessao().status_code == 200


def test_reinstalacao_na_mesma_placa_aprova_e_substitui(client, ad):
    ad["SMAT0001"] = "ativa"
    antiga = Maquina(client)
    antiga.inscrever()
    _config(agente_aprovacao_automatica=False)
    nova = Maquina(client)  # mesma placa, chave nova (formatou e reinstalou)
    r = nova.inscrever()
    assert r.json()["estado"] == "aprovado"
    assert _disp(nova.id).aprovacao == "reinstalacao"
    assert _disp(antiga.id).estado == "substituido"
    assert antiga.desafio().status_code == 404


def test_hostname_fora_do_padrao_fica_na_fila_e_pode_ser_recusado(client, auth_headers, ad):
    with TestingSession() as db:
        db.add(PlantaLocalidade(codigo="MAT", planta_id=1))
        db.commit()
    ad["DESKTOP-ABC123"] = "ativa"
    m = Maquina(client, hostname="DESKTOP-ABC123")
    assert m.inscrever().json()["estado"] == "pendente"
    assert "hostname_fora_do_padrao" in _disp(m.id).motivos

    r = client.post(f"{API}/admin/agente/dispositivos/{m.id}/recusar",
                    json={"motivo": "Renomear para o padrão da planta"}, headers=auth_headers)
    assert r.status_code == 200
    d = m.desafio().json()
    assert d["estado"] == "recusado" and "Renomear" in d["mensagem"]


def test_localidade_conhecida_vai_para_a_planta_certa(client, ad):
    with TestingSession() as db:
        filial = Planta(nome="Filial", sigla="FIL", ativa=True)
        db.add(filial)
        db.flush()
        db.add(PlantaLocalidade(codigo="FIL", planta_id=filial.id))
        db.commit()
        filial_id = filial.id
    ad["SFIL0007"] = "ativa"
    m = Maquina(client, hostname="SFIL0007")
    assert m.inscrever().json()["estado"] == "aprovado"
    assert _disp(m.id).planta_id == filial_id


def test_desafio_e_de_uso_unico(client, ad):
    ad["SMAT0001"] = "ativa"
    m = Maquina(client)
    m.inscrever()
    d = m.desafio().json()["desafio"]
    corpo = {"dispositivo_id": m.id, "desafio": d, "assinatura": m.assinar(f"nexus.sessao.v1\n{m.id}\n{d}")}
    assert client.post(f"{API}/agente/dispositivos/sessao", json=corpo).status_code == 200
    assert client.post(f"{API}/agente/dispositivos/sessao", json=corpo).status_code == 401


def test_suspende_quando_desativado_no_ad_e_volta_quando_reativado(client, auth_headers, ad):
    ad["SMAT0001"] = "ativa"
    m = Maquina(client)
    m.inscrever()
    h = m.bearer()
    ad["SMAT0001"] = "desativada"
    with TestingSession() as db:
        db.get(DispositivoAgente, m.id).ad_verificado_em = None
        db.commit()
    assert m.desafio().json()["estado"] == "suspenso"
    # A sessão aberta antes deixa de valer na hora.
    assert client.post(f"{API}/agente/inventario", json={"basico": {}}, headers=h).status_code == 401

    # Exceção na administração do agente: não suspender esta máquina.
    lista = client.get(f"{API}/admin/agente/dispositivos?situacao=ativos", headers=auth_headers).json()["itens"]
    assert next(d for d in lista if d["id"] == m.id)["suspenso_por_ad"] is True
    r = client.put(f"{API}/admin/agente/dispositivos/{m.id}/ad", json={"suspender_por_ad": False}, headers=auth_headers)
    assert r.json()["estado"] == "aprovado"
    assert m.sessao().status_code == 200


def test_revogar_corta_a_sessao(client, auth_headers, ad):
    ad["SMAT0001"] = "ativa"
    m = Maquina(client)
    m.inscrever()
    h = m.bearer()
    client.post(f"{API}/admin/agente/dispositivos/{m.id}/revogar", json={"motivo": "Equipamento roubado"},
                headers=auth_headers)
    assert client.post(f"{API}/agente/inventario", json={"basico": {}}, headers=h).status_code == 401
    assert m.desafio().json()["estado"] == "revogado"
    # Nova chave na mesma placa não volta sozinha depois de revogada.
    outra = Maquina(client)
    assert outra.inscrever().json()["estado"] == "pendente"
    assert "revogado_antes" in _disp(outra.id).motivos


def test_agente_1_1_migra_com_o_token_antigo(client):
    with TestingSession() as db:
        ativo = Ativo(planta_id=1, numero_serie="PF3XK2LM", dominio="ti", tipo_item="ativo", status="estoque")
        db.add(ativo)
        db.flush()
        valor = "token-antigo-do-agente-1-1"
        db.add(TokenAgente(token_hash=agente_service.hash_segredo(valor), prefixo="token-an", ativo_id=ativo.id,
                           hostname="SMAT0001"))
        db.commit()
        ativo_id = ativo.id
    antigo = {"Authorization": f"Bearer {valor}"}
    assert client.post(f"{API}/agente/inventario", json={"basico": {}}, headers=antigo).status_code == 200

    m = Maquina(client, no_dominio=False)
    r = m.inscrever(headers=antigo)
    assert r.json()["estado"] == "aprovado"
    assert _disp(m.id).ativo_id == ativo_id and _disp(m.id).aprovacao == "migracao"
    # O token fixo deixou de ser credencial; a chave passou a ser.
    assert client.post(f"{API}/agente/inventario", json={"basico": {}}, headers=antigo).status_code == 401
    assert client.post(f"{API}/agente/inventario", json={"basico": {}}, headers=m.bearer()).status_code == 200


def test_token_1_1_copiado_na_imagem_nao_migra_para_outro_hardware(client):
    with TestingSession() as db:
        ativo = Ativo(planta_id=1, numero_serie="PF3XK2LM", dominio="ti", tipo_item="ativo", status="estoque")
        db.add(ativo)
        db.flush()
        valor = "token-da-imagem-do-wds"
        db.add(TokenAgente(token_hash=agente_service.hash_segredo(valor), prefixo="token-da", ativo_id=ativo.id,
                           hostname="SMAT0001", serial="PF3XK2LM"))
        db.commit()
        ativo_id = ativo.id
    antigo = {"Authorization": f"Bearer {valor}"}

    clone = Maquina(client, hostname="SMAT0002", serial="OUTRO1234", uuid="4C4C4544-0042-3510-8051-B7C04F4A9999",
                    no_dominio=False)
    clone.inscrever(headers=antigo)
    d = _disp(clone.id)
    assert d.aprovacao != "migracao" and d.ativo_id != ativo_id
    # A máquina original continua com o token até migrar ela mesma.
    assert client.post(f"{API}/agente/inventario", json={"basico": {}}, headers=antigo).status_code == 200


def test_politica_desliga_o_token_fixo_antigo(client, auth_headers):
    with TestingSession() as db:
        ativo = Ativo(planta_id=1, numero_serie="ABC12345", dominio="ti", tipo_item="ativo", status="estoque")
        db.add(ativo)
        db.flush()
        db.add(TokenAgente(token_hash=agente_service.hash_segredo("velho"), prefixo="velho", ativo_id=ativo.id))
        db.commit()
    h = {"Authorization": "Bearer velho"}
    assert client.post(f"{API}/agente/inventario", json={"basico": {}}, headers=h).status_code == 200
    pol = client.get(f"{API}/admin/agente/politica", headers=auth_headers).json()
    pol["aceitar_token_legado"] = False
    pol["dominios"] = "empresa.local\ncorp.empresa.com.br"
    r = client.put(f"{API}/admin/agente/politica", json=pol, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["dominios"] == ["empresa.local", "corp.empresa.com.br"]
    assert client.post(f"{API}/agente/inventario", json={"basico": {}}, headers=h).status_code == 401


def test_politica_recusa_dominio_invalido(client, auth_headers):
    pol = client.get(f"{API}/admin/agente/politica", headers=auth_headers).json()
    pol["dominios"] = "empresa..local"
    assert client.put(f"{API}/admin/agente/politica", json=pol, headers=auth_headers).status_code == 422


def test_politica_e_so_do_administrador(client):
    from app.core.security import create_access_token, hash_password
    from app.models.core import Usuario

    with TestingSession() as db:
        db.add(Usuario(nome="TI", email="ti@teste.com", senha_hash=hash_password("x"), papel="ti", ativo=True,
                       planta_id=1))
        db.commit()
        uid = db.query(Usuario).filter_by(email="ti@teste.com").one().id
    h = {"Authorization": f"Bearer {create_access_token(uid, 'ti')}"}
    assert client.get(f"{API}/admin/agente/politica", headers=h).status_code == 403


def test_exigir_codigo_barra_quem_nao_tem(client):
    _config(agente_exigir_codigo=True)
    assert Maquina(client).inscrever().status_code == 403


def test_registro_1_1_de_outra_maquina_nao_revoga_o_token_da_primeira(client, auth_headers):
    """A causa do "token expirado": a segunda máquina revogava a primeira."""
    r = client.post(f"{API}/admin/agentes/codigos", json={"rotulo": "teste", "dias": 7, "usos_max": 10, "planta_id": 1},
                    headers=auth_headers)
    codigo = r.json()["codigo"]
    corpo = {"codigo": codigo, "serial": "PF3XK2LM", "hostname": "SMAT0001", "basico": {}, "detalhes": {}}
    primeiro = client.post(f"{API}/agente/registrar", json=corpo).json()
    h = {"Authorization": f"Bearer {primeiro['token']}"}
    # A primeira máquina está reportando.
    assert client.post(f"{API}/agente/inventario", json={"basico": {}}, headers=h).status_code == 200
    r = client.post(f"{API}/agente/registrar", json={**corpo, "hostname": "SMAT0002"})
    assert r.status_code == 409 and r.json()["detail"] == "serial_conflitante"
    assert client.post(f"{API}/agente/inventario", json={"basico": {}}, headers=h).status_code == 200
    # Reinstalação na mesma máquina continua trocando o token.
    assert client.post(f"{API}/agente/registrar", json=corpo).status_code == 200


def test_sino_lista_o_que_o_numero_conta(client, auth_headers):
    m = Maquina(client, no_dominio=False)
    m.inscrever()
    dados = client.get(f"{API}/notificacoes", headers=auth_headers).json()
    assert dados["nao_lidos"] >= 1
    agente = [i for i in dados["itens"] if i.get("tipo") == "agente"]
    assert agente and agente[0]["rota"].startswith("#/admin?aba=agente")
    assert "aguardando aprovação" in agente[0]["titulo"]
    client.post(f"{API}/avisos/{agente[0]['aviso_id']}/lido", headers=auth_headers)
    assert client.get(f"{API}/notificacoes", headers=auth_headers).json()["nao_lidos"] == dados["nao_lidos"] - 1


def test_sem_ad_configurado_o_dominio_declarado_nao_basta(client):
    """O domínio vem da própria máquina; sem o AD para conferir, vai para a fila."""
    m = Maquina(client)
    assert m.inscrever().json()["estado"] == "pendente"
    assert "ad_nao_configurado" in _disp(m.id).motivos
    _config(agente_verificar_conta_ad=False)
    with TestingSession() as db:
        db.get(DispositivoAgente, m.id).avaliado_em = None
        db.commit()
    assert m.desafio().json()["estado"] == "aprovado"


def test_forcar_reconexao_volta_sozinha_como_reinstalacao(client, auth_headers):
    m = Maquina(client, no_dominio=False, dominio="WORKGROUP")
    m.inscrever()
    client.post(f"{API}/admin/agente/dispositivos/{m.id}/aprovar",
                json={"acao": "criar", "planta_id": 1}, headers=auth_headers)
    h = m.bearer()
    ativo_id = _disp(m.id).ativo_id

    r = client.post(f"{API}/admin/agente/dispositivos/{m.id}/reconectar", headers=auth_headers)
    assert r.status_code == 200 and r.json()["estado"] == "reconectando"
    # A sessão antiga caiu e o agente recebe "dispositivo_desconhecido".
    assert client.post(f"{API}/agente/inventario", json={"basico": {}}, headers=h).status_code == 401
    assert m.desafio().json()["detail"] == "dispositivo_desconhecido"

    # O agente cria outra chave e se inscreve: mesma placa → reinstalação, sem fila.
    nova = Maquina(client, no_dominio=False, dominio="WORKGROUP")
    assert nova.inscrever().json()["estado"] == "aprovado"
    assert _disp(nova.id).ativo_id == ativo_id and _disp(nova.id).aprovacao == "reinstalacao"
    antiga = _disp(m.id)
    assert antiga.estado == "substituido" and antiga.substituido_por_id == nova.id
    lista = client.get(f"{API}/admin/agente/dispositivos?situacao=ativos", headers=auth_headers).json()["itens"]
    assert [d["id"] for d in lista] == [nova.id]


def test_excluir_do_historico(client, auth_headers):
    m = Maquina(client, no_dominio=False, dominio="WORKGROUP")
    m.inscrever()
    client.post(f"{API}/admin/agente/dispositivos/{m.id}/recusar", json={"motivo": "teste"}, headers=auth_headers)
    assert client.delete(f"{API}/admin/agente/dispositivos/{m.id}", headers=auth_headers).status_code == 200
    assert _disp(m.id) is None
    # Se o agente ainda existir, ele se inscreve de novo.
    assert m.desafio().json()["detail"] == "dispositivo_desconhecido"

    viva = Maquina(client, no_dominio=False, dominio="WORKGROUP", serial="VIVA12345")
    viva.inscrever()
    client.post(f"{API}/admin/agente/dispositivos/{viva.id}/aprovar",
                json={"acao": "criar", "planta_id": 1}, headers=auth_headers)
    # Máquina em uso não é apagada.
    assert client.delete(f"{API}/admin/agente/dispositivos/{viva.id}", headers=auth_headers).status_code == 409


def test_vinculos_1_1_uma_linha_por_maquina_e_limpeza_dos_repetidos(client, auth_headers):
    from datetime import datetime, timedelta, timezone

    agora = datetime.now(timezone.utc)
    with TestingSession() as db:
        ativo = Ativo(planta_id=1, numero_serie="REPETIDO1", dominio="ti", tipo_item="ativo", status="estoque")
        db.add(ativo)
        db.flush()
        for i, dias in enumerate((47, 26, 2)):
            db.add(TokenAgente(token_hash=agente_service.hash_segredo(f"rep-{i}"), prefixo=f"rep-{i}",
                               ativo_id=ativo.id, hostname="LUCASMENDES", serial="REPETIDO1",
                               ultimo_uso_em=agora - timedelta(days=dias)))
        db.add(TokenAgente(token_hash=agente_service.hash_segredo("outra"), prefixo="outra", ativo_id=ativo.id,
                           hostname="NLUCAS", serial="OUTRA1", ultimo_uso_em=agora))
        db.commit()

    r = client.get(f"{API}/admin/agente/vinculos-antigos", headers=auth_headers).json()
    assert [i["hostname"] for i in r["itens"]] == ["NLUCAS", "LUCASMENDES"]
    assert r["repetidos"] == 2 and r["itens"][1]["repetidos"] == 2
    assert client.get(f"{API}/admin/agente/resumo", headers=auth_headers).json()["legados"] == 2

    assert client.post(f"{API}/admin/agente/vinculos-antigos/limpar-repetidos",
                       headers=auth_headers).json()["removidos"] == 2
    r = client.get(f"{API}/admin/agente/vinculos-antigos", headers=auth_headers).json()
    assert r["repetidos"] == 0 and len(r["itens"]) == 2
    # O vínculo em uso (o mais recente) continua valendo.
    assert client.post(f"{API}/agente/inventario", json={"basico": {}},
                       headers={"Authorization": "Bearer rep-2"}).status_code == 200
    assert client.post(f"{API}/agente/inventario", json={"basico": {}},
                       headers={"Authorization": "Bearer rep-0"}).status_code == 401

    # Forçar reconexão tira a máquina da lista.
    alvo = next(i for i in r["itens"] if i["hostname"] == "LUCASMENDES")
    assert client.post(f"{API}/admin/agente/vinculos-antigos/{alvo['token_id']}/reconectar",
                       headers=auth_headers).json()["removidos"] == 1
    r = client.get(f"{API}/admin/agente/vinculos-antigos", headers=auth_headers).json()
    assert [i["hostname"] for i in r["itens"]] == ["NLUCAS"]


def test_ativo_excluido_faz_a_maquina_se_inscrever_de_novo(client, auth_headers):
    m = Maquina(client, no_dominio=False, dominio="WORKGROUP")
    m.inscrever()
    client.post(f"{API}/admin/agente/dispositivos/{m.id}/aprovar",
                json={"acao": "criar", "planta_id": 1}, headers=auth_headers)
    h = m.bearer()
    antigo = _disp(m.id).ativo_id
    assert client.delete(f"{API}/ativos/{antigo}", headers=auth_headers).status_code in (200, 204)

    # A sessão aberta deixa de valer e o desafio manda se inscrever de novo.
    assert client.post(f"{API}/agente/inventario", json={"basico": {}}, headers=h).status_code == 401
    assert m.desafio().json()["detail"] == "dispositivo_desconhecido"
    assert _disp(m.id) is None

    # Reinstalado com a mesma chave ou com outra, volta como máquina nova.
    nova = Maquina(client, no_dominio=False, dominio="WORKGROUP")
    assert nova.inscrever().json()["estado"] == "pendente"
    assert "novo" in _disp(nova.id).motivos
    r = client.post(f"{API}/admin/agente/dispositivos/{nova.id}/aprovar",
                    json={"acao": "criar", "planta_id": 1}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert _disp(nova.id).ativo_id != antigo
    assert client.post(f"{API}/agente/inventario", json={"basico": {}}, headers=nova.bearer()).status_code == 200
