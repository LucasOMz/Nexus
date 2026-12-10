from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.permissoes import MODULOS
from app.core.security import create_access_token
from app.models.core import (
    Ativo,
    ConfiguracaoSistema,
    LogAuditoria,
    Planta,
    Produto,
    Termo,
    Usuario,
)
from app.models.termo_entrega import EntregaTermo, ModeloTermoEntrega
from tests.conftest import TestingSession

API = "/api/v1"
GRUPOS = API + "/acessos/grupos"


def test_grupos_isolam_acoes_por_planta_e_auditam_excecao(client, auth_headers):
    with TestingSession.begin() as db:
        tat = db.get(Planta, 1)
        tat.nome = "Tatuí"
        bon = Planta(nome="Bonito", sigla="BON", ativa=True)
        terceira = Planta(nome="Terceira planta", sigla="OUT", ativa=True)
        db.add_all([bon, terceira])
        db.flush()
        ana = Usuario(nome="Ana", email="ana@example.test", senha_hash="x", papel="ti", ativo=True,
                      planta_id=tat.id, permissoes={"modulos": ["ativos"], "inventarios": ["ti"], "pode_escrever": False})
        db.add(ana)
        legado = Usuario(nome="Técnico anterior", email="legado@example.test", senha_hash="x", papel="ti", ativo=True,
                         planta_id=tat.id, permissoes={"modulos": ["ativos"], "inventarios": ["ti"], "pode_escrever": True})
        db.add(legado)
        db.flush()
        titular = {"Authorization": "Bearer " + create_access_token(ana.id, "ti")}
        cab_legado = {"Authorization": "Bearer " + create_access_token(legado.id, "ti"), "X-Planta-Id": str(bon.id)}
        rota_usuario = f"{API}/acessos/usuarios/{ana.id}"
        tat_id, bon_id, terceira_id = tat.id, bon.id, terceira.id
        ativos = [Ativo(planta_id=p.id, patrimonio=k, numero_serie=k, dominio="ti", status="em_uso", valor=5000)
                  for p, k in [(tat, "TAT-G01"), (bon, "BON-G01"), (terceira, "OUT-G01")]]
        db.add_all(ativos)
        db.flush()
        ficha_tat, ficha_bon, ficha_out = [f"{API}/ativos/{a.id}" for a in ativos]
        modelo = ModeloTermoEntrega(nome="Modelo", url_publica="https://example.test", prazo_horas=24,
                                    exigir_agente=False, campos=[], paginas=[], pdf=b"")
        termo = Termo(ativo_id=ativos[1].id, usuario_id=legado.id, hash_sha256="termo-g01")
        db.add_all([modelo, termo])
        db.flush()
        db.add(EntregaTermo(termo_id=termo.id, modelo_id=modelo.id, criado_por=1, destinatario="pessoa@example.test",
                           login_ad="pessoa", colaborador="Pessoa de Bonito", estado="enviado",
                           convite_hash="convite-g01", expira_em=datetime.now(timezone.utc) + timedelta(days=1)))

    matriz = {**titular, "X-Planta-Id": str(tat_id)}
    bonito = {**titular, "X-Planta-Id": str(bon_id)}
    externa = {**titular, "X-Planta-Id": str(terceira_id)}
    assert client.get(ficha_tat, headers=bonito).status_code == 200
    assert client.get(ficha_bon, headers=bonito).status_code == 404
    assert client.put(ficha_tat, headers=matriz, json={"modelo": "Teste"}).status_code == 403
    assert client.get(GRUPOS, headers=titular).status_code == 403

    tecnico = {"nome": "Técnicos de Campo", "regras": [{"planta_id": tat_id, "modulo": "ativos", "acoes": ["ler", "editar"]}]}
    consulta = {"nome": "Gestão Regional", "regras": [
        {"planta_id": bon_id, "modulo": "ativos", "acoes": ["ler"]},
        {"planta_id": bon_id, "modulo": "painel_gestor", "acoes": ["ler"]},
    ]}
    codigos = []
    for grupo in [tecnico, consulta]:
        resposta = client.post(GRUPOS, headers=auth_headers, json=grupo)
        assert resposta.status_code == 201, resposta.text
        codigos.append(resposta.json()["id"])
    dados = {"grupos": codigos, "ajustes": []}
    previa = client.post(rota_usuario + "/previa", headers=auth_headers, json=dados)
    assert previa.status_code == 200, previa.text
    assert len(previa.json()["alteracoes"]) == 3
    assert client.get(ficha_bon, headers=bonito).status_code == 404
    assert client.put(rota_usuario, headers=auth_headers, json=dados).status_code == 200

    editado = client.put(ficha_tat, headers=matriz, json={"modelo": "Editado em Tatuí"})
    assert editado.status_code == 200, editado.text
    assert editado.json()["modelo"] == "Editado em Tatuí"
    assert client.put(ficha_tat, headers=matriz, json={"valor": 42}).status_code == 403
    consultado = client.get(ficha_bon, headers=bonito)
    assert consultado.status_code == 200, consultado.text
    assert consultado.json()["valor"] is None
    assert client.put(ficha_bon, headers=bonito, json={"modelo": "Bloqueado"}).status_code == 403
    assert client.get(ficha_out, headers=bonito).status_code in (403, 404)
    assert client.get(ficha_out, headers=externa).status_code == 403
    assert client.get(ficha_bon + "/termos", headers=bonito).status_code == 403
    assert client.get(API + "/manutencoes/1/anexos/1/download", headers=bonito).status_code == 403
    assert client.get(API + "/ia/disponibilidade", headers=bonito).status_code == 403
    assert client.get(API + "/ativos", headers=bonito, params={"contrato_id": 1}).status_code == 403
    lista = client.get(API + "/ativos", headers=bonito, params={"search": "G01"})
    assert lista.status_code == 200, lista.text
    assert [a["patrimonio"] for a in lista.json()["items"]] == ["BON-G01"]
    csv = client.get(API + "/painel-gestor/exportar/responsavel", headers=bonito, params={"dominio": "ti"})
    assert csv.status_code == 200, csv.text
    assert "BON-G01" in csv.text and "TAT-G01" not in csv.text and "OUT-G01" not in csv.text
    termos = client.get(API + "/painel-gestor/itens/termos", headers=bonito)
    assert termos.status_code == 200, termos.text
    assert termos.json()["itens"][0]["colaborador"] is None

    excecao = {"planta_id": bon_id, "modulo": "ativos", "acao": "editar", "efeito": "permitir"}
    dados["ajustes"] = [excecao]
    resposta = client.put(rota_usuario, headers=auth_headers, json=dados)
    assert resposta.status_code == 200, resposta.text
    assert client.put(ficha_bon, headers=bonito, json={"modelo": "Exceção"}).status_code == 200
    with TestingSession() as db:
        evento = db.scalar(select(LogAuditoria).where(LogAuditoria.acao == "ajustar_acesso_usuario")
                           .order_by(LogAuditoria.id.desc()))
        assert evento.usuario_id == 1
        assert evento.diff["antes"]["ajustes"] == []
        assert evento.diff["depois"]["ajustes"] == [excecao]
    auditoria = client.get(API + "/admin/auditoria", headers=auth_headers, params={"acao": "ajustar_acesso_usuario"})
    assert auditoria.status_code == 200, auditoria.text
    assert auditoria.json()["itens"][0]["referencia"] == "Ana"

    dados["ajustes"] = [{**excecao, "planta_id": tat_id, "efeito": "bloquear"}]
    assert client.put(rota_usuario, headers=auth_headers, json=dados).status_code == 200
    assert client.put(ficha_tat, headers=matriz, json={"modelo": "Bloqueado"}).status_code == 403
    assert client.put(ficha_bon, headers=bonito, json={"modelo": "Bloqueado"}).status_code == 403
    dados["ajustes"][0]["efeito"] = "herdar"
    assert client.put(rota_usuario, headers=auth_headers, json=dados).json()["ajustes"] == []
    assert client.put(ficha_tat, headers=matriz, json={"modelo": "Restaurado"}).status_code == 200
    dados["ajustes"] = [{**excecao, "planta_id": tat_id, "acao": "ler", "efeito": "bloquear"}]
    assert client.put(rota_usuario, headers=auth_headers, json=dados).status_code == 200
    assert client.get(ficha_tat, headers=matriz).status_code == 403
    assert client.get(API + "/busca", headers=matriz, params={"q": "TAT-G01"}).status_code == 403
    assert client.put(rota_usuario, headers=auth_headers, json={**dados, "ajustes": []}).status_code == 200
    impacto = client.post(f"{GRUPOS}/{codigos[1]}/previa", headers=auth_headers, json={**consulta, "regras": []})
    assert impacto.json()["usuarios"][0]["nome"] == "Ana"
    assert len(impacto.json()["usuarios"][0]["alteracoes"]) == 2
    assert client.delete(f"{GRUPOS}/{codigos[1]}", headers=auth_headers).status_code == 204
    assert client.get(ficha_bon, headers=bonito).status_code == 403
    assert {p["id"] for p in client.get(API + "/acessos/me", headers=titular).json()["plantas"]} == {tat_id}
    assert client.get(ficha_bon, headers=cab_legado).status_code == 404
    assert client.put(ficha_tat, headers=cab_legado, json={"valor": 2200}).status_code == 200


def test_grupo_reutiliza_configuracao_completa_da_planta_principal(client, auth_headers):
    with TestingSession.begin() as db:
        outra = Planta(nome="Bonito", sigla="BON", ativa=True)
        pessoa = Usuario(nome="Técnica", email="tecnica@example.test", senha_hash="x", papel="ti", ativo=True,
                         planta_id=1, chat_ia_ativo=False, permissoes={"modulos": ["ativos", "produtos"],
                         "inventarios": ["ti", "impressora"], "pode_escrever": False, "pode_excluir": False})
        ativo = Ativo(planta_id=1, dominio="ti", patrimonio="TI-REGRA", numero_serie="TI-REGRA", status="em_uso")
        toner = Produto(nome="Toner de teste", sku="TONER-REGRA", dominio="impressora")
        db.add_all([outra, pessoa, ativo, toner, Ativo(planta_id=1, dominio="impressora", patrimonio="IMP-REGRA",
                                       numero_serie="IMP-REGRA", status="em_uso")])
        if db.get(ConfiguracaoSistema, 1) is None:
            db.add(ConfiguracaoSistema(id=1, ollama_chat_ativo=True))
        else:
            db.get(ConfiguracaoSistema, 1).ollama_chat_ativo = True
        db.flush()
        titular = {"Authorization": "Bearer " + create_access_token(pessoa.id, "ti")}
        fora = {**titular, "X-Planta-Id": str(outra.id)}
        rota_usuario = f"{API}/acessos/usuarios/{pessoa.id}"
        ficha = f"{API}/ativos/{ativo.id}"
        consumivel = f"{API}/produtos/{toner.id}"
        grupo = {"nome": "Operação local", "regras": [
            {"planta_id": None, "modulo": "kanban", "acoes": ["ler"]},
            {"planta_id": None, "modulo": "acoes", "acoes": ["editar", "excluir", "agente", "assistente"]},
            {"planta_id": None, "modulo": "inventarios", "acoes": ["impressora"], "efeito": "bloquear"},
            {"planta_id": 1, "modulo": "produtos", "acoes": ["ler"], "efeito": "bloquear"},
            {"planta_id": outra.id, "modulo": "kanban", "acoes": ["ler"]},
        ]}

    catalogo = client.get(API + "/acessos/catalogo", headers=auth_headers).json()
    modulos = {m["chave"] for m in catalogo["regras"]}
    assert modulos == set(MODULOS) | {"acoes", "inventarios"}
    assert client.get(API + "/kanban", headers=titular).status_code == 403
    assert client.get(API + "/acoes-agente/lotes", headers=titular).status_code == 403
    criado = client.post(GRUPOS, headers=auth_headers, json=grupo)
    assert criado.status_code == 201, criado.text
    dados = {"grupos": [criado.json()["id"]]}
    alteracoes = client.post(rota_usuario + "/previa", headers=auth_headers, json=dados).json()["alteracoes"]
    assert any(a["acao"] == "impressora" and not a["permitido"] for a in alteracoes)
    assert client.put(rota_usuario, headers=auth_headers, json=dados).status_code == 200

    local, = client.get(API + "/acessos/me", headers=titular).json()["plantas"]
    assert local["inventarios"] == ["ti"]
    assert local["pode_escrever"] and local["pode_excluir"] and local["pode_acoes_agente"]
    assert client.get(API + "/acoes-agente/lotes", headers=titular).status_code == 200
    assert client.get(API + "/kanban", headers=titular).status_code == 200
    editado = client.put(ficha, headers=titular, json={"modelo": "Suporte"})
    assert editado.status_code == 200, editado.text
    assert client.get(API + "/kanban", headers=fora).status_code == 403
    assert client.get(API + "/produtos", headers=titular).status_code == 403
    assert client.get(API + "/ativos", headers=titular, params={"dominio": "impressora"}).status_code == 403
    assert client.get(API + "/busca", headers=titular, params={"q": "IMP-REGRA"}).json()["total"] == 0
    assert client.get(API + "/ia/disponibilidade", headers=titular).json() == {"disponivel": True}

    liberar_produtos = {"planta_id": 1, "modulo": "produtos", "acao": "ler", "efeito": "permitir"}
    assert client.put(rota_usuario, headers=auth_headers, json={**dados, "ajustes": [liberar_produtos]}).status_code == 200
    assert client.get(consumivel, headers=titular).status_code == 404
    excecoes = [
        liberar_produtos,
        {"planta_id": None, "modulo": "acoes", "acao": "assistente", "efeito": "bloquear"},
        {"planta_id": None, "modulo": "inventarios", "acao": "impressora", "efeito": "permitir"},
        {"planta_id": None, "modulo": "acoes", "acao": "editar", "efeito": "bloquear"},
    ]
    assert client.put(rota_usuario, headers=auth_headers, json={**dados, "ajustes": excecoes}).status_code == 200
    assert client.get(API + "/ia/disponibilidade", headers=titular).json() == {"disponivel": False}
    assert client.get(API + "/ia/conversas", headers=titular).status_code == 403
    assert client.get(API + "/ativos", headers=titular, params={"dominio": "impressora"}).json()["total"] == 1
    assert client.get(consumivel, headers=titular).status_code == 200
    assert client.put(ficha, headers=titular, json={"modelo": "Negado"}).status_code == 403
    assert client.delete(consumivel, headers=titular).status_code == 204
    assert client.delete(ficha, headers=titular).status_code == 204
