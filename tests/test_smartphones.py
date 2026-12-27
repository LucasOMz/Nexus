"""Inventário de smartphones: IMEI, cadastro, permissão e celulares vindos de Computadores."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.security import create_access_token, hash_password
from app.models.acesso import AcessoUsuario, PerfilAcesso
from app.models.core import Ativo, CampoExtra, Categoria, LogAuditoria, Usuario
from app.models.ti import AtivoTI
from app.services import acesso_usuario, importar_ativos, smartphones
from tests.conftest import TestingSession

API = "/api/v1"
IMEI, IMEI2, IMEI3 = "350000000000006", "350000000000014", "350000000000022"


def _corpo(serie="S1", **ficha):
    return {"dominio": "smartphone", "numero_serie": serie, "patrimonio": f"SM-{serie}", "marca": "Samsung", "modelo": "Galaxy A55",
            "smartphone": {"imei1": IMEI, **ficha}}


def _conta(inventarios) -> dict[str, str]:
    with TestingSession.begin() as db:
        db.add(Usuario(id=50, nome="Técnico", email="t50@teste.com", senha_hash=hash_password("x" * 12), ativo=True, papel="ti",
                       planta_id=1, permissoes={"inventarios": inventarios}))
    return {"Authorization": f"Bearer {create_access_token(50, 'ti')}"}


@pytest.mark.parametrize(("valor", "saida"), [
    ("35 000000 000000 6", IMEI), ("35-000000-000000-6", IMEI), ("", None), (None, None),
    ("350000000000007", "errado"), ("35000000000000", "15 números"), ("35000000000000A", "15 números"),
])
def test_imei_confere_o_digito(valor, saida):
    if saida in ("errado", "15 números"):
        with pytest.raises(ValueError, match=saida):
            smartphones.limpar_imei(valor)
    else:
        assert smartphones.limpar_imei(valor) == saida


def test_cadastra_edita_e_acha_pelo_imei(client, auth_headers):
    r = client.post(f"{API}/ativos", headers=auth_headers, json=_corpo(
        imei1="35 000000 000000 6", imei2=IMEI2, armazenamento_gb=128, cor="Azul", acessorios=["Carregador", "Capa"]))
    assert r.status_code == 201, r.text
    aparelho = r.json()
    assert aparelho["smartphone"]["imei1"] == IMEI and aparelho["smartphone"]["acessorios"] == ["Carregador", "Capa"]
    assert aparelho["ti"] is None and aparelho["impressora"] is None

    for busca in (IMEI, "35 000000 000001 4"):
        achados = client.get(f"{API}/ativos", params={"dominio": "smartphone", "search": busca}, headers=auth_headers).json()
        assert [a["id"] for a in achados["items"]] == [aparelho["id"]]
    assert client.get(f"{API}/ativos", params={"dominio": "ti"}, headers=auth_headers).json()["total"] == 0

    # Reenviar o próprio IMEI na edição não é repetição.
    novo = {"smartphone": {"tipo": "smartphone", "imei1": IMEI, "cor": "Preto"}}
    r = client.put(f"{API}/ativos/{aparelho['id']}", json=novo, headers=auth_headers)
    assert r.status_code == 200 and r.json()["smartphone"]["cor"] == "Preto" and r.json()["smartphone"]["imei2"] is None
    ficha = client.get(f"{API}/ativos/{aparelho['id']}/ficha", headers=auth_headers)
    assert ficha.status_code == 200 and ficha.json()["alertas"] == []
    planilha = client.get(f"{API}/ativos/exportar", params={"dominio": "smartphone"}, headers=auth_headers).content.decode("utf-8-sig")
    assert "IMEI" in planilha and IMEI in planilha and "Hostname" not in planilha


def test_recusa_imei_errado_repetido_ou_faltando(client, auth_headers):
    def criar(serie, **ficha):
        r = client.post(f"{API}/ativos", headers=auth_headers, json=_corpo(serie, **ficha))
        return r.status_code, r.json().get("detail", "")

    assert criar("S1", imei2=IMEI2)[0] == 201
    assert criar("S2", imei1=IMEI2) == (409, f"IMEI {IMEI2} já cadastrado no aparelho SM-S1.")
    assert criar("S2", imei1="350000000000007")[0] == 400
    assert criar("S2", imei1=IMEI3, imei2=IMEI3)[0] == 400
    assert criar("S2", imei1=None)[0] == 400 and "Informe o IMEI" in criar("S2", imei1=None)[1]
    assert criar("S2", imei1=None, tipo="tablet")[0] == 201, "tablet sem chip não tem IMEI"
    # O IMEI de um aparelho excluído fica livre.
    with TestingSession() as db:
        id_ = db.scalar(select(Ativo.id).where(Ativo.patrimonio == "SM-S1"))
    assert client.delete(f"{API}/ativos/{id_}", headers=auth_headers).status_code == 204
    assert criar("S1")[0] == 201


def test_quem_nao_tem_o_inventario_nao_ve(client, auth_headers):
    id_ = client.post(f"{API}/ativos", headers=auth_headers, json=_corpo()).json()["id"]
    h = _conta(["ti", "impressora"])
    assert client.get(f"{API}/ativos/{id_}", headers=h).status_code == 404
    assert client.get(f"{API}/ativos", params={"dominio": "smartphone"}, headers=h).status_code == 403
    assert client.get(f"{API}/ativos", headers=h).json()["total"] == 0
    assert client.get(f"{API}/smartphones/em-computadores", headers=h).status_code == 403
    assert client.post(f"{API}/smartphones/trazer", json={"ids": [id_]}, headers=h).status_code == 403


def test_toda_tela_aceita_o_inventario(client, auth_headers):
    """Nenhuma rota pode ter ficado só com computadores e impressoras."""
    client.post(f"{API}/ativos", headers=auth_headers, json=_corpo())
    rotas = [caminho for caminho, metodos in client.get("/openapi.json").json()["paths"].items() if "{" not in caminho
             and any(p["name"] == "dominio" for p in metodos.get("get", {}).get("parameters", []))]
    assert len(rotas) > 10
    for rota in rotas:
        r = client.get(rota, params={"dominio": "smartphone"}, headers=auth_headers)
        assert r.status_code == 200 or "dominio" not in r.text, (rota, r.status_code, r.text[:200])
        assert r.status_code < 500, rota
    cartao = next(i for i in client.get(f"{API}/inicio/geral", headers=auth_headers).json()["inventarios"]
                  if i["dominio"] == "smartphone")
    assert cartao["numeros"][0] == {"valor": 1, "rotulo": "aparelhos"}


def _parque_antigo():
    with TestingSession.begin() as db:
        db.add_all([Categoria(id=1, nome="Celular", dominio="ti"), Categoria(id=2, nome="Notebook", dominio="ti"),
                    Categoria(id=3, nome="Coletor", dominio="ti"), CampoExtra(id=1, nome="Película", dominio="ti", categoria_id=1)])
        db.flush()
        for id_, categoria, modelo, quem in ((1, 1, "Galaxy A34", "Paulo"), (2, None, "Galaxy Tab A8", None), (3, 2, "Latitude", "Rita"),
                                             (4, 3, "TC21", None), (5, 1, "Moto G54", None)):
            db.add(Ativo(id=id_, planta_id=1, dominio="ti", patrimonio=f"P-{id_}", numero_serie=f"N{id_}", modelo=modelo, status="em_uso",
                         categoria_id=categoria, ultimo_usuario=quem, qr_payload=f"q{id_}", campos_extras={"1": "sim"} if id_ == 1 else None))
        db.flush()
        db.add(AtivoTI(ativo_id=1, so="Android 15", armazenamento_gb=128, hostname="CEL1"))


def test_traz_de_computadores_sem_perder_nada(client, auth_headers):
    _parque_antigo()
    lista = client.get(f"{API}/smartphones/em-computadores", headers=auth_headers).json()
    assert [(a["codigo"], a["tipo"], a["com_quem"]) for a in lista] == [
        ("P-1", "smartphone", "Paulo"), ("P-2", "tablet", None), ("P-5", "smartphone", None)]
    # Notebook não entra, mesmo pedindo pelo número.
    assert client.post(f"{API}/smartphones/trazer", json={"ids": [1, 3]}, headers=auth_headers).status_code == 409
    r = client.post(f"{API}/smartphones/trazer", json={"ids": [1, 2]}, headers=auth_headers)
    assert r.status_code == 200 and r.json() == {"quantidade": 2}

    a = client.get(f"{API}/ativos/1", headers=auth_headers).json()
    assert (a["dominio"], a["patrimonio"], a["ultimo_usuario"], a["status"], a["ti"]) == ("smartphone", "P-1", "Paulo", "em_uso", None)
    assert a["smartphone"]["so"] == "Android 15" and a["smartphone"]["armazenamento_gb"] == 128 and a["smartphone"]["imei1"] is None
    assert a["campos_extras"] == {"1": "sim"} and a["qr_payload"] == "q1"
    assert client.get(f"{API}/ativos/1/ficha", headers=auth_headers).json()["campos_extras"] == [{"nome": "Película", "valor": "sim"}]
    assert client.get(f"{API}/ativos/1/historico", headers=auth_headers).json()[0]["descricao"] == "Veio do inventário de computadores"
    with TestingSession() as db:
        assert db.scalar(select(AtivoTI)) is None
        log = db.scalar(select(LogAuditoria).where(LogAuditoria.acao == "mudar_inventario", LogAuditoria.entidade_id == 1))
        assert log.diff["ficha"]["hostname"] == "CEL1", "o que não tem campo no aparelho fica no histórico"
        assert db.get(Categoria, 1).dominio is None, "ainda há celular em Computadores"
        assert db.get(Ativo, 3).dominio == "ti"
    assert client.post(f"{API}/smartphones/trazer", json={"ids": [5]}, headers=auth_headers).status_code == 200
    assert client.get(f"{API}/smartphones/em-computadores", headers=auth_headers).json() == []


def test_atualizacao_libera_uma_vez_para_quem_abria_computadores(client):
    with TestingSession.begin() as db:
        perfis = acesso_usuario.garantir_perfis(db)
        for perfil in perfis.values():
            perfil.permissoes = {**perfil.permissoes, "inventarios": ["ti", "impressora"]}
        so_impressora = PerfilAcesso(nome="Toner", permissoes={"niveis": {}, "inventarios": ["impressora"], "especiais": {}})
        db.add(so_impressora)
        db.add(Usuario(id=60, nome="Só TI", email="s60@teste.com", senha_hash="x", ativo=True, papel="ti", planta_id=1))
        db.flush()
        db.add(AcessoUsuario(usuario_id=60, planta_id=1, perfil=perfis["ti"], mudancas={"inventarios": ["ti"]}))
    with TestingSession() as db:
        assert smartphones.liberar_acesso(db) > 1
        db.commit()
    with TestingSession.begin() as db:
        ti = db.scalar(select(PerfilAcesso).where(PerfilAcesso.chave == "ti"))
        assert ti.permissoes["inventarios"] == ["ti", "impressora", "smartphone"]
        assert db.scalar(select(AcessoUsuario)).mudancas == {"inventarios": ["ti", "smartphone"]}
        assert db.scalar(select(PerfilAcesso).where(PerfilAcesso.nome == "Toner")).permissoes["inventarios"] == ["impressora"]
        # O administrador tirou depois: reiniciar não devolve.
        ti.permissoes = {**ti.permissoes, "inventarios": ["ti"]}
    with TestingSession() as db:
        assert smartphones.liberar_acesso(db) == 0
        assert db.scalar(select(PerfilAcesso).where(PerfilAcesso.chave == "ti")).permissoes["inventarios"] == ["ti"]


def test_importa_smartphones_pela_planilha(client, monkeypatch):
    monkeypatch.setattr("app.services.backup_service.criar_backup", lambda **k: {"arquivo": "x"})
    cabecalho = "patrimonio;dominio;numero_serie;modelo;marca;status;imei1;armazenamento_gb;cor"
    linhas = [f"SM-1;Smartphones;A1;Galaxy A55;Samsung;estoque;{IMEI};128;Azul", "SM-2;celular;A2;iPad 10;Apple;estoque;;64;",
              "SM-3;smartphones;A3;Moto G;Motorola;estoque;350000000000007;128;"]
    with TestingSession() as db:
        r = importar_ativos.importar("\r\n".join([cabecalho, *linhas]).encode(), db, 1)
        assert r["criados"] == 2, r
        fichas = {a.patrimonio: a.smartphone for a in db.scalars(select(Ativo))}
        assert fichas["SM-1"].imei1 == IMEI and fichas["SM-1"].cor == "Azul" and fichas["SM-2"].tipo == "tablet"



def test_planilha_acusa_imei_repetido_na_previa(client, auth_headers):
    assert client.post(f"{API}/ativos", headers=auth_headers, json=_corpo("S1")).status_code == 201
    csv = "\r\n".join(["patrimonio;dominio;modelo;imei1;imei2", f"A;smartphones;X;{IMEI};", f"B;smartphones;X;{IMEI2};{IMEI2}", f"C;smartphones;X;{IMEI3};{IMEI2}"])
    with TestingSession() as db:
        erros = [linha.erros for linha in importar_ativos.analisar(csv.encode(), db, 1).linhas]
    assert erros == [[f"IMEI {IMEI} já cadastrado no aparelho SM-S1."], [], [f"IMEI {IMEI2} já cadastrado no aparelho B."]]


def test_conversas_antigas_do_chat_continuam_visiveis():
    from app.routers.ia import _recortes

    agora = _recortes(("impressora", "smartphone", "ti"))
    assert {"impressora,ti", "ti", "impressora,smartphone,ti"} <= set(agora)
    # Quem perdeu Computadores não vê a conversa que usou Computadores.
    assert "impressora,ti" not in _recortes(("impressora", "smartphone"))
