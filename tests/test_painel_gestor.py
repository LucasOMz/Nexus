from datetime import date, datetime, timedelta, timezone

from app.core.security import create_access_token
from app.models.agente import TokenAgente
from app.models.contrato import Contrato
from app.models.core import Ativo, Categoria, Departamento, Movimentacao, Planta, Termo, Usuario
from app.models.impressora import AtivoImpressora, EstadoMonitorImpressora
from app.models.termo_entrega import EntregaTermo, ModeloTermoEntrega
from app.models.ti import AtivoTI
from tests.conftest import TestingSession

ROTA = "/api/v1/painel-gestor"


def cadastrar(db, planta, nome, **campos):
    ativo = Ativo(planta_id=planta, dominio="ti", status="em_uso", patrimonio=nome, numero_serie=nome, **campos)
    db.add(ativo)
    db.flush()
    return ativo


def token_usuario(db, planta, nome, modulos):
    tecnico = Usuario(nome=nome, email=f"{nome}@teste.com", senha_hash="x", papel="ti", ativo=True,
                      planta_id=planta, permissoes={"modulos": modulos, "inventarios": ["ti"]})
    db.add(tecnico)
    db.flush()
    return {"Authorization": "Bearer " + create_access_token(tecnico.id, "ti")}, tecnico.id


def test_admin_consolidado_e_gestor_da_planta_usam_os_mesmos_filtros_para_lista_e_csv(client, auth_headers):
    agora = datetime.now(timezone.utc)
    with TestingSession.begin() as db:
        outra = Planta(nome="Bonito", sigla="BON", ativa=True)
        engenharia = Departamento(nome="Engenharia", planta_id=1)
        categoria = Categoria(nome="Notebook", planta_id=1)
        db.add_all([outra, engenharia, categoria])
        db.flush()
        depto_id, planta2 = engenharia.id, outra.id
        gestor, gestor_id = token_usuario(db, 1, "gestor", ["painel_gestor", "ativos", "contratos"])
        sem_acesso, _ = token_usuario(db, 1, "tecnico", ["ativos"])
        a = cadastrar(db, 1, "NF-01", departamento_id=depto_id, categoria_id=categoria.id)
        b = cadastrar(db, 1, "NF-02", departamento_id=depto_id, categoria_id=categoria.id)
        c = cadastrar(db, 1, "=NOTA", departamento_id=depto_id, categoria_id=categoria.id)
        d = cadastrar(db, outra.id, "EXTERNO", departamento_id=depto_id, categoria_id=categoria.id)
        cadastrar(db, 1, "MONITOR-AVULSO")
        for ativo, coleta in [(a, agora), (b, agora - timedelta(days=8)), (c, None)]:
            db.add(AtivoTI(ativo_id=ativo.id, hostname=ativo.patrimonio, inventario_em=coleta))
        for i, ativo in enumerate([a, b]):
            db.add(TokenAgente(ativo_id=ativo.id, token_hash=f"teste-{i}", prefixo="teste"))
        db.add(Movimentacao(ativo_id=a.id, tipo="atribuicao", destino_usuario_id=gestor_id))
        contrato = Contrato(planta_id=1, numero="CT-01", tipo="locacao", inicio=date.today(),
                            fim=date.today() + timedelta(days=4), valor_mensal=120)
        db.add(contrato)
        db.flush()
        b.contrato_id = contrato.id
        b.data_garantia = date.today() + timedelta(days=4)
        b.valor = 321
        externo_id = d.id

    filtro = {"departamento_id": depto_id, "dominio": "ti"}
    assert client.get(ROTA, headers=sem_acesso).status_code == 403
    assert client.get(ROTA + "/exportar/coleta", headers=sem_acesso).status_code == 403
    assert client.get(ROTA, headers=auth_headers, params=filtro).json()["indicadores"]["coleta"]["total"] == 4
    cab = {**gestor, "X-Planta-Id": str(planta2)}
    resposta = client.get(ROTA, headers=cab, params=filtro)
    assert resposta.status_code == 200, resposta.text
    indicadores = resposta.json()["indicadores"]
    assert indicadores["coleta"] == {"total": 3, "recentes": 1, "pendentes": 2,
                                     "situacoes": {"recente": 1, "atrasada": 1, "sem_agente": 1}}
    assert indicadores["responsavel"]["total"] == 2
    assert "valor_compra_conhecido" not in indicadores["garantias"]
    lista = client.get(ROTA + "/itens/coleta", headers=cab, params={**filtro, "por_pagina": 1}).json()
    assert lista["total"] == 2 and len(lista["itens"]) == 1
    assert lista["itens"][0]["ativo_id"] != externo_id
    csv = client.get(ROTA + "/exportar/coleta", headers=cab, params=filtro).text
    assert "NF-02" in csv and "'=NOTA" in csv and "EXTERNO" not in csv and "NF-01" not in csv
    csv = client.get(ROTA + "/exportar/coleta", headers=cab, params={**filtro, "estado": "atrasada"}).text
    assert "NF-02" in csv and "=NOTA" not in csv
    assert "valor_mensal" not in client.get(ROTA + "/itens/contratos", headers=cab, params=filtro).json()["itens"][0]
    assert "Valor de compra" not in client.get(ROTA + "/exportar/garantias", headers=cab).text
    assert client.get(ROTA + "/itens/alertas", headers=cab).status_code == 403

    visao = client.post(ROTA + "/visoes", headers=gestor, json={"nome": "Engenharia", "filtros": filtro})
    assert visao.status_code == 200, visao.text
    assert "planta_id" not in visao.json()["filtros"]
    assert client.get(ROTA + "/visoes", headers=auth_headers).json() == []
    assert client.delete(ROTA + f"/visoes/{visao.json()['id']}", headers=auth_headers).status_code == 404


def test_termos_e_alertas_do_painel_abrem_os_registros_correspondentes(client, auth_headers):
    agora = datetime.now(timezone.utc)
    with TestingSession.begin() as db:
        a = cadastrar(db, 1, "TERMO-X")
        termo = Termo(ativo_id=a.id, usuario_id=1, hash_sha256="x", entrega_elegivel=True)
        modelo = ModeloTermoEntrega(nome="Modelo", url_publica="https://example.test", prazo_horas=48,
                                   exigir_agente=False, campos=[], paginas=[], pdf=b"")
        db.add_all([termo, modelo])
        db.flush()
        db.add(EntregaTermo(termo_id=termo.id, modelo_id=modelo.id, criado_por=1, destinatario="pessoa@teste.com",
                           login_ad="pessoa", colaborador="Colaborador teste", estado="enviado",
                           convite_hash="convite", expira_em=agora - timedelta(days=1)))
        imp = Ativo(planta_id=1, dominio="impressora", status="em_uso", patrimonio="IMP-X", numero_serie="IMP-X")
        db.add(imp)
        db.flush()
        db.add_all([AtivoImpressora(ativo_id=imp.id, hostname="imp-x"),
                    EstadoMonitorImpressora(ativo_id=imp.id, endereco="imp-x", comunicacao="online", sucesso_em=agora,
                                            suprimentos=[{"tipo": 21, "descricao": "Toner preto", "percentual": 8}])])
    resposta = client.get(ROTA, headers=auth_headers)
    assert resposta.status_code == 200, resposta.text
    assert resposta.json()["indicadores"]["termos"]["total"] == 1
    assert resposta.json()["indicadores"]["alertas"]["total"] == 1
    assert client.get(ROTA + "/itens/termos", headers=auth_headers).json()["itens"][0]["situacao"] == "Link vencido"
    assert client.get(ROTA + "/itens/alertas", headers=auth_headers).json()["itens"][0]["motivo"] == "Toner preto"
