"""Quem está saindo: o RH pede, a TI confere e o equipamento volta."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pypdfium2 as pdfium
import pytest
from sqlalchemy import select

from app.core.permissoes import EDITAR, MODULOS, PERFIS_PADRAO
from app.core.security import create_access_token
from app.main import app
from app.models.acesso import PerfilAcesso
from app.models.core import Ativo, LogAuditoria, Manutencao, Movimentacao, Usuario
from app.models.desligamento import Desligamento, DesligamentoItem
from app.models.emprestimo import ChecklistItem, Emprestimo
from app.services import acesso_usuario, avisos, desligamentos, notificacoes_email
from app.services.funcionarios_ad import FUSO
from app.services.qr_service import build_payload
from tests.conftest import TestingSession
from tests.test_ad_acesso import ad_ligado  # noqa: F401
from tests.test_donos import atribuir, novo  # noqa: F401
from tests.test_funcionarios import TRASH, ad, pessoa, pronto, sincronizar  # noqa: F401

API = "/api/v1"
RH, TI = f"{API}/rh", f"{API}/desligamentos"


def em(dias=3, hora=17):
    d = datetime.now(FUSO).replace(hour=hora, minute=0, second=0, microsecond=0) + timedelta(days=dias)
    return d.isoformat()


def conta(p, perfil, planta_id=1, mudancas=None, email=None):
    """Conta criada pela tela, com o perfil de fábrica."""
    perfis = {x["chave"]: x["id"] for x in p.client.get(f"{API}/acessos/perfis", headers=p.h).json()["perfis"]}
    r = p.client.post(f"{API}/usuarios", headers=p.h, json={
        "nome": f"Conta {perfil}", "email": email or f"{perfil}{planta_id}@empresa.com", "senha": "senha123", "exigir_mfa": False,
        "acessos": [{"planta_id": planta_id, "perfil_id": perfis[perfil], "mudancas": mudancas or {}}]})
    if r.status_code != 201:
        return r
    with TestingSession.begin() as db:
        db.get(Usuario, r.json()["id"]).senha_temporaria = False
    return {"Authorization": f"Bearer {create_access_token(r.json()['id'], 'leitor')}"}


@pytest.fixture
def cena(pronto, novo):  # noqa: F811
    """Bruno com notebook e monitor; RH e TI da planta dele."""
    pronto.nb, pronto.mn = novo("NB-1"), novo("MN-1")
    for a in (pronto.nb, pronto.mn):
        atribuir(pronto, a, "bruno")
    pronto.rh, pronto.ti = conta(pronto, "rh"), conta(pronto, "ti")
    return pronto


def pedir(p, busca="bruno", status=201, **corpo):
    corpo = {"funcionario_id": pessoa(p, busca)["id"], "saida_em": em(), **corpo}
    r = p.client.post(f"{RH}/pedidos", json=corpo, headers=p.rh)
    assert r.status_code == status, r.text
    return r.json()


def ver(p, pedido_id, cab=None, base=TI):
    r = p.client.get(f"{base}/{pedido_id}" if base == TI else f"{base}/pedidos/{pedido_id}", headers=cab or p.ti)
    assert r.status_code == 200, r.text
    return r.json()


def conferir(p, pedido, status=200, cab=None, **respostas):
    """`NB_1="devolvido"` ou `NB_1=("dano", "tela quebrada")`."""
    itens = []
    for pat, r in respostas.items():
        r = (r, "") if isinstance(r, str) else r
        item = next(i for i in ver(p, pedido["id"])["lista"] if (i["patrimonio"] or i["nome"]) == pat.replace("_", "-"))
        itens.append({"id": item["id"], "situacao": r[0], "observacao": r[1]})
    resposta = p.client.post(f"{TI}/{pedido['id']}/conferir", json={"itens": itens}, headers=cab or p.ti)
    assert resposta.status_code == status, resposta.text
    return resposta.json()


def ativo(ativo_id):
    with TestingSession() as db:
        return db.get(Ativo, ativo_id)


def atrasar(pedido_id, dias=2):
    with TestingSession.begin() as db:
        db.get(Desligamento, pedido_id).saida_em = datetime.now(timezone.utc) - timedelta(days=dias)


# ---------------------------------------------------------------------------
# Quem acessa
# ---------------------------------------------------------------------------
def test_perfil_do_rh_exige_planta(pronto):  # noqa: F811
    assert conta(pronto, "rh", planta_id=None).status_code == 422
    assert conta(pronto, "consulta", planta_id=None, mudancas={"niveis": {"rh": 2}}).status_code == 422
    assert "Authorization" in conta(pronto, "ti", planta_id=None)


def test_rh_nao_alcanca_nada_alem_da_propria_tela(cena, novo):  # noqa: F811
    """Todas as rotas de leitura do sistema, uma por uma."""
    pedir(cena)
    # Um empréstimo que vence hoje: assunto da TI, até no sino.
    r = cena.client.post(f"{API}/ativos/{novo('NB-10')}/emprestimo", headers=cena.h, json={
        "numero_chamado": "55", "devolucao_prevista": str(date.today()), "usuario_id": 1})
    assert r.status_code == 200, r.text
    assert "NB-10" in cena.client.get(f"{API}/notificacoes", headers=cena.ti).text
    livres = {"/rh/pessoas", "/rh/pedidos"}
    segredos = ("NB-1", "MN-1", "bruno", "admin@teste.com", "Boreal")
    vazou = []
    for rota in app.routes:
        caminho = getattr(rota, "path", "")
        if "GET" not in (getattr(rota, "methods", None) or ()) or not caminho.startswith(API) or caminho[len(API):] in livres:
            continue
        for troca in ("1", "ti"):
            url = caminho
            while "{" in url:
                a, _, resto = url.partition("{")
                url = a + troca + resto.partition("}")[2]
            if url.startswith(f"{RH}/"):
                break
            r = cena.client.get(url, params={"q": "NB", "busca": "bruno"}, headers=cena.rh)
            if r.status_code == 200 and any(s.lower() in r.text.lower() for s in segredos):
                vazou.append((url, r.text[:150]))
    assert vazou == []


def test_cada_perfil_ve_so_o_seu(cena):
    pedido = pedir(cena)
    ver_rh = lambda cab: cena.client.get(f"{RH}/pedidos", headers=cab).status_code  # noqa: E731
    ver_ti = lambda cab: cena.client.get(TI, headers=cab).status_code  # noqa: E731
    assert (ver_rh(cena.rh), ver_ti(cena.rh)) == (200, 403)
    assert (ver_rh(cena.ti), ver_ti(cena.ti)) == (403, 200)
    assert (ver_rh(cena.h), ver_ti(cena.h)) == (200, 200)
    for perfil in ("consulta", "auditor", "gestor"):
        cab = conta(cena, perfil)
        assert (ver_rh(cab), ver_ti(cab)) == (403, 403)
    so_ver = conta(cena, "ti", mudancas={"niveis": {"desligamentos": 1}}, email="ver@empresa.com")
    assert ver_ti(so_ver) == 200
    conferir(cena, pedido, status=403, cab=so_ver, NB_1="devolvido")


def test_rh_so_ve_gente_da_propria_planta(cena):
    de_la = conta(cena, "rh", planta_id=2)
    pedido = pedir(cena)
    buscar = lambda cab, b: [i["nome"] for i in cena.client.get(f"{RH}/pessoas", params={"busca": b}, headers=cab).json()["itens"]]  # noqa: E731
    assert buscar(cena.rh, "bruno") == ["Bruno Costa"] and buscar(de_la, "bruno") == []
    assert buscar(cena.rh, "301122") == [] and buscar(de_la, "301122") == ["Diego Rocha"]
    bruno, diego = pessoa(cena, "bruno")["id"], pessoa(cena, "diego")["id"]
    assert cena.client.get(f"{RH}/pessoas/{bruno}", headers=de_la).status_code == 404
    # O cabeçalho da planta não abre outra planta.
    assert cena.client.get(f"{RH}/pessoas/{diego}", headers={**cena.rh, "X-Planta-Id": "2"}).status_code in (403, 404)
    assert cena.client.get(f"{RH}/pedidos/{pedido['id']}", headers=de_la).status_code == 404
    assert cena.client.get(f"{RH}/pedidos", headers=de_la).json()["itens"] == []
    pedir(cena, "diego", status=404)
    outra_ti = conta(cena, "ti", planta_id=2)
    assert cena.client.get(f"{TI}/{pedido['id']}", headers=outra_ti).status_code == 404


def test_perfil_ja_gravado_ganha_so_o_modulo_novo(client, auth_headers):
    client.get(f"{API}/acessos/perfis", headers=auth_headers)
    with TestingSession.begin() as db:
        for perfil in db.scalars(select(PerfilAcesso)):
            niveis = {k: v for k, v in perfil.permissoes["niveis"].items() if k not in ("rh", "desligamentos")}
            if perfil.chave == "ti":
                niveis["contratos"] = 0  # mudança feita pela empresa
            perfil.permissoes = {**perfil.permissoes, "niveis": niveis}
    with TestingSession.begin() as db:
        acesso_usuario.garantir_perfis(db)
    with TestingSession() as db:
        niveis = {p.chave: p.permissoes["niveis"] for p in db.scalars(select(PerfilAcesso))}
    assert niveis["ti"]["desligamentos"] == EDITAR and niveis["ti"]["contratos"] == 0
    assert niveis["auditor"]["desligamentos"] == 0 and set(niveis["ti"]) == set(MODULOS)
    assert set(niveis) == set(PERFIS_PADRAO)


# ---------------------------------------------------------------------------
# Pedido do RH
# ---------------------------------------------------------------------------
def test_procurar_e_solicitar(cena):
    achado, = cena.client.get(f"{RH}/pessoas", params={"busca": "204655"}, headers=cena.rh).json()["itens"]
    assert (achado["nome"], achado["equipamentos"], achado["pedido"], achado["desligado"]) == ("Bruno Costa", 2, None, False)
    ficha = cena.client.get(f"{RH}/pessoas/{achado['id']}", headers=cena.rh).json()
    assert {(i["patrimonio"], i["origem"]) for i in ficha["lista"]} == {("NB-1", "sem_assinatura"), ("MN-1", "sem_assinatura")}
    pedido = pedir(cena, extras=["Headset"], recado="Entrega na portaria", quem_entrega="gestor")
    assert (pedido["situacao"], pedido["itens"], pedido["aberto_por"], pedido["recado"]) == (
        "pendente", 3, "Conta rh", "Entrega na portaria")
    achado, = cena.client.get(f"{RH}/pessoas", params={"busca": "bruno"}, headers=cena.rh).json()["itens"]
    assert achado["pedido"] == pedido["id"]
    pedir(cena, status=409)
    # Ninguém perdeu o equipamento por causa do pedido.
    assert ativo(cena.nb).status.value == "em_uso"


@pytest.mark.parametrize("corpo", [
    {"saida_em": "2020-01-10T17:00:00-03:00"}, {"saida_em": "2026-12-30T17:00:00"}, {"saida_em": None},
    {"quem_entrega": "vizinho"}, {"extras": [" "]}, {"motivo": "x"}, {"recado": "x" * 501},
])
def test_recusa_pedido_incompleto(cena, corpo):
    pedir(cena, status=422, **corpo)


def test_mudar_a_data_e_cancelar(cena):
    pedido = pedir(cena)
    corpo = {"saida_em": em(5), "quem_entrega": "rh", "recado": ""}
    r = cena.client.put(f"{RH}/pedidos/{pedido['id']}", json=corpo, headers=cena.rh).json()
    assert datetime.fromisoformat(r["saida_em"]) == datetime.fromisoformat(em(5)) and r["quem_entrega"] == "rh"
    # Atrasado, dá para mudar só o recado sem mexer na data que já passou.
    atrasar(pedido["id"])
    antiga = ver(cena, pedido["id"])["saida_em"]
    r = cena.client.put(f"{RH}/pedidos/{pedido['id']}", json={"saida_em": antiga, "quem_entrega": "rh", "recado": "oi"}, headers=cena.rh)
    assert r.status_code == 200 and r.json()["situacao"] == "atrasado"
    assert cena.client.post(f"{RH}/pedidos/{pedido['id']}/cancelar", headers=cena.rh).json()["situacao"] == "cancelado"
    assert cena.client.put(f"{RH}/pedidos/{pedido['id']}", json=corpo, headers=cena.rh).status_code == 409
    assert pedir(cena)["id"] != pedido["id"]


def test_nao_cancela_depois_que_a_ti_recebeu(cena):
    pedido = pedir(cena)
    conferir(cena, pedido, NB_1="devolvido")
    assert cena.client.post(f"{RH}/pedidos/{pedido['id']}/cancelar", headers=cena.rh).status_code == 409


def test_pedido_acompanha_o_que_esta_com_a_pessoa(cena, novo):  # noqa: F811
    pedido = pedir(cena)
    extra = novo("CL-1")
    atribuir(cena, extra, "bruno")
    r = cena.client.patch(f"{API}/ativos/{cena.mn}/status", json={"status": "estoque"}, headers=cena.h)
    assert r.status_code == 200, r.text
    assert {i["patrimonio"]: i["situacao"] for i in ver(cena, pedido["id"])["lista"]} == {
        "NB-1": "pendente", "MN-1": "fora", "CL-1": "pendente"}
    # Abrir de novo não repete item; voltou para a pessoa, volta a ficar pendente.
    atribuir(cena, cena.mn, "bruno")
    with TestingSession.begin() as db:  # o SQLite marca só os segundos
        db.scalars(select(Movimentacao).order_by(Movimentacao.id.desc())).first().data_mov = datetime.now(timezone.utc) + timedelta(seconds=5)
    itens = ver(cena, pedido["id"])["lista"]
    assert len(itens) == 3 and {i["situacao"] for i in itens} == {"pendente"}


# ---------------------------------------------------------------------------
# Conferência da TI
# ---------------------------------------------------------------------------
def test_conferencia_completa_conclui(cena):
    pedido = pedir(cena, extras=["Headset"])
    r = conferir(cena, pedido, NB_1="devolvido", MN_1=("dano", "Risco na tela"))
    assert (r["situacao"], r["recebidos"]) == ("conferencia", 2)
    r = conferir(cena, pedido, Headset="devolvido")
    assert r["situacao"] == "concluido" and r["encerrado_por"] == "Conta ti"
    nb, mn = ativo(cena.nb), ativo(cena.mn)
    assert (nb.status.value, mn.status.value) == ("estoque", "manutencao")
    assert pessoa(cena, "bruno")["equipamentos"] == []
    with TestingSession() as db:
        ordem = db.scalars(select(Manutencao)).one()
        assert (ordem.ativo_id, ordem.observacoes) == (cena.mn, "Risco na tela") and "Bruno" not in ordem.descricao
        assert db.query(Movimentacao).filter_by(tipo="devolucao").count() == 2
    # O conserto terminou: volta ao estoque, e não para quem saiu.
    r = cena.client.patch(f"{API}/manutencoes/{ordem.id}", headers=cena.h, json={"status": "concluida", "comentario_conclusao": "Tela trocada"})
    assert r.status_code == 200, r.text
    assert ativo(cena.mn).status.value == "estoque"


def test_dano_exige_dizer_qual(cena):
    pedido = pedir(cena)
    conferir(cena, pedido, status=422, NB_1="dano")
    assert ativo(cena.nb).status.value == "em_uso"


def test_item_conferido_nao_muda_e_erro_nao_grava_metade(cena):
    pedido = pedir(cena)
    conferir(cena, pedido, NB_1="devolvido")
    conferir(cena, pedido, status=409, MN_1="devolvido", NB_1="faltando")
    assert ativo(cena.mn).status.value == "em_uso"
    outro = {"itens": [{"id": 9999, "situacao": "devolvido"}]}
    assert cena.client.post(f"{TI}/{pedido['id']}/conferir", json=outro, headers=cena.ti).status_code == 404


def test_faltando_mantem_aberto_e_depois_chega(cena):
    pedido = pedir(cena)
    r = conferir(cena, pedido, NB_1="devolvido", MN_1="faltando")
    assert r["situacao"] == "conferencia" and r["faltam"][0]["patrimonio"] == "MN-1"
    assert ativo(cena.mn).status.value == "em_uso"
    assert conferir(cena, pedido, MN_1="devolvido")["situacao"] == "concluido"


def test_encerrar_com_pendencia(cena):
    pedido = pedir(cena)
    conferir(cena, pedido, NB_1="devolvido")
    fechar = lambda j: cena.client.post(f"{TI}/{pedido['id']}/encerrar", json={"justificativa": j}, headers=cena.ti)  # noqa: E731
    assert fechar("   ").status_code == 422
    r = fechar("Monitor extraviado, BO registrado")
    assert (r.json()["situacao"], r.json()["justificativa"]) == ("concluido", "Monitor extraviado, BO registrado")
    assert fechar("de novo aqui").status_code == 409
    # Continua no nome da pessoa, mas não volta para a fila.
    assert ativo(cena.mn).status.value == "em_uso"
    cena.ad.por("bruno.costa", TRASH)
    sincronizar(cena.client, cena.h)
    assert cena.client.get(TI, headers=cena.ti).json()["abertos"] == 0


def test_emprestimo_volta_encerrado(cena, novo):  # noqa: F811
    cel = novo("CL-1", status="emprestado")
    with TestingSession.begin() as db:
        dono = db.scalar(select(Usuario).where(Usuario.nome == "Bruno Costa"))
        db.add(Emprestimo(ativo_id=cel, planta_id=1, usuario_id=dono.id, situacao="retirado", retirado_em=datetime.now(timezone.utc)))
        db.get(Ativo, cel).emprestado_para_id = dono.id
        db.add(Emprestimo(ativo_id=cel, planta_id=1, usuario_id=1, situacao="reservado",
                          retirada_prevista=datetime.now(timezone.utc) + timedelta(days=20)))
    pedido = pedir(cena)
    assert {i["patrimonio"]: i["origem"] for i in pedido["lista"]}["CL-1"] == "emprestimo"
    conferir(cena, pedido, CL_1="devolvido")
    with TestingSession() as db:
        emp, reserva = db.scalars(select(Emprestimo).order_by(Emprestimo.id))
        assert (emp.situacao.value, emp.tem_avaria, reserva.situacao.value) == ("vistoriado", False, "reservado")
    # Já tinha a próxima reserva: fica separado para ela.
    assert (ativo(cel).status.value, ativo(cel).emprestado_para_id) == ("reservado", 1)


def test_emprestimo_rapido_da_ficha(cena, novo):  # noqa: F811
    cel = novo("CL-1")
    with TestingSession() as db:
        dono = db.scalar(select(Usuario.id).where(Usuario.nome == "Bruno Costa"))
    r = cena.client.post(f"{API}/ativos/{cel}/emprestimo", headers=cena.h, json={
        "numero_chamado": "55", "devolucao_prevista": str(date.today() + timedelta(days=9)), "usuario_id": dono})
    assert r.status_code == 200, r.text
    conferir(cena, pedir(cena), CL_1=("dano", "Não liga"))
    a = ativo(cel)
    assert (a.status.value, a.numero_chamado, a.emprestado_para_id, a.devolucao_prevista) == ("manutencao", None, None, None)


def test_equipamento_que_ja_estava_no_conserto(cena):
    r = cena.client.post(f"{API}/manutencoes", json={"ativo_id": cena.nb, "descricao": "Troca de teclado"}, headers=cena.h)
    assert r.status_code == 201, r.text
    pedido = pedir(cena)
    assert next(i for i in ver(cena, pedido["id"])["lista"] if i["patrimonio"] == "NB-1")["no_conserto"]
    conferir(cena, pedido, NB_1=("dano", "Tampa solta"))
    assert ativo(cena.nb).status.value == "manutencao"
    with TestingSession() as db:
        assert db.query(Manutencao).count() == 1  # usa a ordem que já existe
    assert "NB-1" not in [e["patrimonio"] for e in pessoa(cena, "bruno")["equipamentos"]]


def test_ti_de_um_inventario_nao_confere_o_outro(cena, novo):  # noqa: F811
    imp = novo("IMP-1", dominio="impressora")
    atribuir(cena, imp, "bruno")
    pedido = pedir(cena)
    so_ti = conta(cena, "ti", mudancas={"inventarios": ["ti"]}, email="so@empresa.com")
    assert {i["patrimonio"]: i["liberado"] for i in ver(cena, pedido["id"], so_ti)["lista"]} == {"NB-1": True, "MN-1": True, "IMP-1": False}
    conferir(cena, pedido, status=403, cab=so_ti, IMP_1="devolvido")
    conferir(cena, pedido, cab=so_ti, NB_1="devolvido", MN_1="devolvido")
    r = cena.client.post(f"{TI}/{pedido['id']}/encerrar", json={"justificativa": "não achei"}, headers=so_ti)
    assert r.status_code == 403


def test_checklist_etiqueta_e_acessorios(cena):
    with TestingSession.begin() as db:
        db.add_all([ChecklistItem(rotulo="Carregador", na_devolucao=True), ChecklistItem(rotulo="Só na entrega", na_devolucao=False)])
    pedido = pedir(cena)
    item = next(i for i in ver(cena, pedido["id"])["lista"] if i["patrimonio"] == "NB-1")
    assert item["conferir"] == ["Carregador"]
    ler = lambda c: cena.client.post(f"{TI}/{pedido['id']}/codigo", json={"codigo": c}, headers=cena.ti)  # noqa: E731
    assert [ler(c).json()["item_id"] for c in ("nb-1", build_payload(cena.nb))] == [item["id"]] * 2
    assert ler("XX-9").status_code == 404
    r = cena.client.post(f"{TI}/{pedido['id']}/conferir", headers=cena.ti, json={"itens": [
        {"id": item["id"], "situacao": "devolvido", "lido": True, "acessorios": [{"rotulo": "Carregador", "ok": False}]}]}).json()
    salvo = next(i for i in r["lista"] if i["id"] == item["id"])
    assert salvo["lido_em"] and salvo["acessorios"] == [{"rotulo": "Carregador", "ok": False}]


def test_pessoa_sem_equipamento(cena):
    pedido = pedir(cena, "julia")
    assert pedido["itens"] == 0
    assert conferir(cena, pedido)["situacao"] == "concluido"


# ---------------------------------------------------------------------------
# RH não pediu
# ---------------------------------------------------------------------------
def test_desligado_no_ad_sem_pedido(cena):
    cena.ad.por("bruno.costa", TRASH)
    sincronizar(cena.client, cena.h)
    fila = cena.client.get(TI, headers=cena.ti).json()
    assert fila["abertos"] == 1 and fila["itens"] == [] and fila["sem_pedido"][0]["nome"] == "Bruno Costa"
    assert cena.client.get(f"{TI}/quantos", headers=cena.ti).json() == {"abertos": 1}
    url = f"{TI}/sem-pedido/{fila['sem_pedido'][0]['funcionario_id']}"
    r = cena.client.post(url, headers=cena.ti)
    assert r.status_code == 201 and r.json()["saida_em"] is None and not r.json()["pedido_do_rh"]
    assert cena.client.post(url, headers=cena.ti).status_code == 404
    fila = cena.client.get(TI, headers=cena.ti).json()
    assert fila["abertos"] == 1 and fila["sem_pedido"] == [] and len(fila["itens"]) == 1
    # O RH enxerga e pode pôr a data; a TI conclui normalmente.
    assert ver(cena, r.json()["id"], cena.rh, RH)["situacao"] == "pendente"
    assert conferir(cena, r.json(), NB_1="devolvido", MN_1="devolvido")["situacao"] == "concluido"


# ---------------------------------------------------------------------------
# Comprovante, avisos e e-mails
# ---------------------------------------------------------------------------
def test_comprovante(cena):
    pedido = pedir(cena)
    baixar = lambda: cena.client.get(f"{RH}/pedidos/{pedido['id']}/comprovante", headers=cena.rh)  # noqa: E731
    assert baixar().status_code == 409
    conferir(cena, pedido, NB_1="devolvido", MN_1=("dano", "Risco <b>na tela"))
    r = baixar()
    texto = " ".join(p.get_textpage().get_text_range() for p in pdfium.PdfDocument(r.content)).replace("\r\n", " ")
    assert r.headers["content-type"] == "application/pdf"
    for t in ("Bruno Costa", "204655", "NB-1", "Em ordem", "Risco <b>na tela", "Conta rh", "Conta ti", "Nenhum equipamento pendente"):
        assert t in texto, t
    assert cena.client.get(f"{TI}/{pedido['id']}/comprovante", headers=cena.ti).status_code == 200


def fatos(nome):
    with TestingSession() as db:
        user = db.scalar(select(Usuario).where(Usuario.nome == nome))
        return [(f["titulo"], f["nivel"], f["rota"]) for f in avisos.atuais(db, user) if f["tipo"] in ("desligamento", "funcionario")]


def test_avisos_no_sino(cena):
    pedido = pedir(cena)
    i = pedido["id"]
    assert fatos("Conta ti") == [("Desligamento: recolher 2 equipamentos", "aviso", f"#/desligamentos/{i}")]
    assert fatos("Conta rh") == []
    atrasar(i)
    assert fatos("Conta ti")[0][:2] == ("Devolução atrasada: falta recolher 2 equipamentos", "erro")
    conferir(cena, pedido, NB_1="devolvido", MN_1="faltando")
    assert fatos("Conta rh") == [("Ainda falta devolver equipamento", "aviso", f"#/rh/{i}")]
    conferir(cena, pedido, MN_1="devolvido")
    assert fatos("Conta ti") == [] and fatos("Conta rh") == [("Devolução concluída", "info", f"#/rh/{i}")]
    r = cena.client.get(f"{API}/notificacoes", headers=cena.rh)
    assert r.status_code == 200 and "Devolução concluída" in r.text


def test_com_pedido_aberto_nao_repete_o_aviso_de_funcionarios(cena):
    cena.ad.por("bruno.costa", TRASH)
    sincronizar(cena.client, cena.h)
    assert fatos("Conta ti") == [("Falta recolher o equipamento de Bruno Costa", "urgente", "#/desligamentos")]
    pedir(cena)
    assert [f[0] for f in fatos("Conta ti")] == ["Desligamento: recolher 2 equipamentos"]


def emails():
    with TestingSession() as db:
        return [(e.chave, sorted(e.emails)) for e in notificacoes_email.coletar(db) if e.chave.startswith("devolucao")]


def test_emails_de_cada_etapa(cena):
    conta(cena, "consulta")
    conta(cena, "ti", planta_id=2)
    pedido = pedir(cena, saida_em=em(1))
    ti = ["ti1@empresa.com"]
    assert emails() == [("devolucao_pedida", ti)]
    with TestingSession.begin() as db:  # pedido feito há dias: a véspera lembra
        db.get(Desligamento, pedido["id"]).created_at = datetime.now(timezone.utc) - timedelta(days=4)
    assert emails() == [("devolucao_pedida", ti), ("devolucao_lembrete", ti)]
    atrasar(pedido["id"])
    assert emails() == [("devolucao_atrasada", ti)]
    conferir(cena, pedido, NB_1="devolvido", MN_1="faltando")
    assert emails() == [("devolucao_atrasada", ti), ("devolucao_faltando", ["rh1@empresa.com"])]
    conferir(cena, pedido, MN_1="devolvido")
    assert emails() == [("devolucao_concluida", ["rh1@empresa.com"])]


def test_email_cancelado_e_sem_ti_na_planta(cena):
    pedido = pedir(cena)
    cena.client.post(f"{RH}/pedidos/{pedido['id']}/cancelar", headers=cena.rh)
    assert emails() == [("devolucao_cancelada", ["ti1@empresa.com"])]
    with TestingSession() as db:
        assert desligamentos.equipe(db, 2) == ["admin@teste.com"]


def test_auditoria_sem_nome_de_quem_sai(cena):
    pedido = pedir(cena)
    conferir(cena, pedido, NB_1="devolvido", MN_1="devolvido")
    with TestingSession() as db:
        logs = db.scalars(select(LogAuditoria).where(LogAuditoria.entidade == "desligamento")).all()
        assert [x.acao for x in logs] == ["solicitar_devolucao", "conferir_devolucao", "concluir_devolucao"]
        assert not any("Bruno" in str(x.diff) for x in logs)
        assert db.query(DesligamentoItem).count() == 2


def test_planta_com_pedido_nao_e_excluida(cena):
    pedir(cena)
    with TestingSession.begin() as db:
        db.query(Ativo).update({"planta_id": 2})
    assert cena.client.delete(f"{API}/admin/plantas/1", headers=cena.h).status_code == 409


# ---------------------------------------------------------------------------
# Celular: conta, aparelho apagado e chip
# ---------------------------------------------------------------------------
@pytest.fixture
def celular(cena):
    """Bruno também tem um celular com linha, carregador e capa."""
    r = cena.client.post(f"{API}/ativos", headers=cena.h, json={
        "dominio": "smartphone", "numero_serie": "S-CEL", "patrimonio": "SM-1", "marca": "Samsung", "modelo": "Galaxy A55",
        "smartphone": {"imei1": "350000000000006", "acessorios": ["Carregador", "Capa"]}})
    assert r.status_code == 201, r.text
    cena.sm = r.json()["id"]
    linha = cena.client.post(f"{API}/linhas", headers=cena.h, json={"numero": "11900000012", "operadora": "Operadora A"})
    assert linha.status_code == 201, linha.text
    cena.linha = linha.json()["id"]
    assert cena.client.put(f"{API}/linhas/aparelho/{cena.sm}", headers=cena.h, json={"linha_id": cena.linha}).status_code == 204
    atribuir(cena, cena.sm, "bruno")
    cena.pedido = pedir(cena)
    conferir(cena, cena.pedido, NB_1="devolvido", MN_1="devolvido")
    return cena


def do_celular(p):
    return next(i for i in ver(p, p.pedido["id"])["lista"] if i["patrimonio"] == "SM-1")


def marcar(p, situacao="devolvido", observacao="", acessorios=(), **aparelho):
    r = p.client.post(f"{TI}/{p.pedido['id']}/conferir", headers=p.ti, json={"itens": [
        {"id": do_celular(p)["id"], "situacao": situacao, "observacao": observacao, "acessorios": list(acessorios), "aparelho": aparelho}]})
    assert r.status_code == 200, r.text
    return r.json()


def aparelho_da_linha(p):
    return next(x for x in p.client.get(f"{API}/linhas", headers=p.h).json()["items"] if x["id"] == p.linha)["aparelho"]


def test_celular_completo_conclui_e_guarda_a_linha(celular):
    item = do_celular(celular)
    assert [v["chave"] for v in item["aparelho"]] == ["conta", "apagado", "chip"] and item["conferir"] == ["Carregador", "Capa"]
    assert item["imei"] == "350000000000006" and item["tipo"] == "Smartphone"
    r = marcar(celular, conta=True, apagado=True, chip=True, acessorios=[{"rotulo": "Capa", "ok": False}])
    assert r["situacao"] == "concluido" and aparelho_da_linha(celular) is None
    assert ativo(celular.sm).status.value == "estoque"


def test_celular_incompleto_mantem_aberto_ate_completar(celular):
    r = marcar(celular, conta=True)
    assert r["situacao"] == "conferencia" and aparelho_da_linha(celular)["codigo"] == "SM-1"
    assert ativo(celular.sm).status.value == "estoque", "o aparelho já voltou"
    fila = celular.client.get(TI, headers=celular.ti).json()["itens"][0]
    assert not fila["faltam"] and [v["chave"] for v in fila["incompletos"][0]["falta"] if not v["ok"]] == ["apagado", "chip"]
    # O que já foi marcado não se desfaz.
    r = marcar(celular, conta=False, chip=True)
    assert [v["ok"] for v in do_celular(celular)["aparelho"]] == [True, False, True] and r["situacao"] == "conferencia"
    assert aparelho_da_linha(celular) is None
    assert marcar(celular, apagado=True)["situacao"] == "concluido"


def test_celular_com_dano_encerra_com_justificativa(celular):
    marcar(celular, "dano", "não liga", chip=True)
    assert aparelho_da_linha(celular) is None and ativo(celular.sm).status.value == "manutencao"
    r = celular.client.post(f"{TI}/{celular.pedido['id']}/encerrar", headers=celular.ti, json={"justificativa": "Não liga, sem como apagar"})
    assert r.json()["situacao"] == "concluido"
    pdf = celular.client.get(f"{TI}/{celular.pedido['id']}/comprovante", headers=celular.ti).content
    texto = " ".join(" ".join(p.get_textpage().get_text_range() for p in pdfium.PdfDocument(pdf)).split())
    assert "apagar o aparelho" in texto and "Não liga, sem como apagar" in texto and "chip (11)" not in texto


def test_celular_ja_entregue_a_outra_pessoa_nao_perde_a_linha(celular):
    marcar(celular, conta=True, apagado=True)
    atribuir(celular, celular.sm, "julia")
    assert marcar(celular, chip=True)["situacao"] == "concluido"
    assert aparelho_da_linha(celular)["codigo"] == "SM-1"
