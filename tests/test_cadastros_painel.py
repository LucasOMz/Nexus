"""Tela de Cadastros: uso de cada cadastro, arquivar, campos extras e marcas."""
from __future__ import annotations

from app.models.core import Ativo, Departamento, Localizacao, Usuario
from app.models.enums import Dominio, StatusAtivo, TipoItem
from tests.conftest import TestingSession


def _h(auth_headers):
    return {**auth_headers, "X-Planta-Id": "1"}


def _ativo(db, patrimonio, **extra):
    a = Ativo(planta_id=1, dominio=Dominio.TI, tipo_item=TipoItem.ATIVO, status=extra.pop("status", StatusAtivo.EM_USO),
              patrimonio=patrimonio, numero_serie=f"SN-{patrimonio}", **extra)
    db.add(a)
    db.flush()
    return a


def test_departamentos_trazem_gestor_pessoas_ativos_e_valor(client, auth_headers):
    h = _h(auth_headers)
    with TestingSession() as db:
        gestor = db.query(Usuario).first()
        ti = Departamento(planta_id=1, nome="TI", gestor_id=gestor.id, centro_custo="4100")
        vazio = Departamento(planta_id=1, nome="Vazio")
        db.add_all([ti, vazio])
        db.flush()
        gestor.departamento_id = ti.id
        _ativo(db, "P-1", departamento_id=ti.id, valor=1000)
        _ativo(db, "P-2", departamento_id=ti.id, valor=500)
        _ativo(db, "P-3", departamento_id=ti.id, valor=900, status=StatusAtivo.DESCARTADO)  # não conta
        _ativo(db, "P-4")                                                                    # sem departamento
        db.add(Localizacao(planta_id=1, nome="Sala sem andar"))
        db.commit()
        nome_gestor = gestor.nome

    linhas = client.get("/api/v1/cadastros/painel/departamentos", headers=h).json()["linhas"]
    ti = next(x for x in linhas if x["nome"] == "TI")
    assert (ti["gestor"], ti["pessoas"], ti["ativos"], ti["valor"]) == (nome_gestor, 1, 2, 1500)

    painel = client.get("/api/v1/cadastros/painel", headers=h).json()
    assert painel["contagens"]["departamentos"] == 2
    assert painel["contagens"]["centros_custo"] == 1
    tipos = {a["tipo"]: a for a in painel["atencao"]}
    assert tipos["sem_departamento"]["titulo"].startswith("1 ativo")
    assert tipos["sem_andar"]["titulo"].startswith("1 sala")
    assert tipos["sem_gestor"]["titulo"].startswith("1 departamento")

    centros = client.get("/api/v1/cadastros/painel/centros_custo", headers=h).json()
    assert centros["linhas"] == [{"codigo": "4100", "departamentos": ["TI"], "ativos": 2, "valor": 1500}]

    # "Sem departamento" na lista de ativos: o que o botão Distribuir abre.
    sem = client.get("/api/v1/ativos", params={"dominio": "ti", "departamento_id": 0}, headers=h).json()
    itens = sem["items"] if isinstance(sem, dict) else sem
    assert [a["patrimonio"] for a in itens] == ["P-4"]


def test_departamento_com_ativos_so_arquiva(client, auth_headers):
    h = _h(auth_headers)
    with TestingSession() as db:
        dep = Departamento(planta_id=1, nome="Compras")
        db.add(dep)
        db.flush()
        _ativo(db, "P-1", departamento_id=dep.id)
        db.commit()
        dep_id = dep.id

    r = client.delete(f"/api/v1/departamentos/{dep_id}", headers=h)
    assert r.status_code == 409 and "arquive" in r.json()["detail"]

    r = client.post(f"/api/v1/departamentos/{dep_id}/arquivar", json={"arquivado": True}, headers=h)
    assert r.status_code == 200 and r.json()["arquivado_em"]
    assert all(d["id"] != dep_id for d in client.get("/api/v1/departamentos", headers=h).json()), "arquivado sai dos formulários"
    todos = client.get("/api/v1/departamentos", params={"incluir_arquivados": True}, headers=h).json()
    assert any(d["id"] == dep_id for d in todos)
    painel = client.get("/api/v1/cadastros/painel/departamentos", headers=h).json()
    assert painel["arquivados"] == 1

    client.post(f"/api/v1/departamentos/{dep_id}/arquivar", json={"arquivado": False}, headers=h)
    assert any(d["id"] == dep_id for d in client.get("/api/v1/departamentos", headers=h).json())


def test_editar_so_nome_nao_apaga_gestor_nem_andar(client, auth_headers):
    h = _h(auth_headers)
    with TestingSession() as db:
        gestor_id = db.query(Usuario).first().id
        dep = Departamento(planta_id=1, nome="RH", gestor_id=gestor_id, centro_custo="4200")
        sala = Localizacao(planta_id=1, nome="Sala 1", andar="2º andar")
        db.add_all([dep, sala])
        db.commit()
        dep_id, sala_id = dep.id, sala.id

    assert client.put(f"/api/v1/departamentos/{dep_id}", json={"nome": "Pessoas"}, headers=h).status_code == 200
    assert client.put(f"/api/v1/localizacoes/{sala_id}", json={"nome": "Sala A"}, headers=h).status_code == 200
    with TestingSession() as db:
        dep = db.get(Departamento, dep_id)
        assert (dep.nome, dep.gestor_id, dep.centro_custo) == ("Pessoas", gestor_id, "4200")
        assert db.get(Localizacao, sala_id).andar == "2º andar"

    r = client.put(f"/api/v1/departamentos/{dep_id}", json={"nome": "Pessoas", "gestor_id": 99999}, headers=h)
    assert r.status_code == 400


def test_campos_extras_validam_e_aparecem_na_ficha(client, auth_headers):
    h = _h(auth_headers)
    ramal = client.post("/api/v1/campos-extras", json={"nome": "Ramal", "tipo": "numero", "dominio": "ti"}, headers=h)
    assert ramal.status_code == 201, ramal.text
    lacre = client.post("/api/v1/campos-extras", json={"nome": "Lacre", "tipo": "lista", "opcoes": ["Azul", "Verde"],
                                                        "obrigatorio": True}, headers=h).json()
    assert client.post("/api/v1/campos-extras", json={"nome": "Vazio", "tipo": "lista"}, headers=h).status_code == 400
    rid, lid = str(ramal.json()["id"]), str(lacre["id"])

    base = {"numero_serie": "SN-X", "dominio": "ti", "tipo_item": "ativo", "status": "estoque"}
    r = client.post("/api/v1/ativos", json={**base, "campos_extras": {rid: "12"}}, headers=h)
    assert r.status_code == 400 and "Lacre" in r.json()["detail"], "obrigatório vazio é recusado"
    r = client.post("/api/v1/ativos", json={**base, "campos_extras": {rid: "12", lid: "Roxo"}}, headers=h)
    assert r.status_code == 400, "opção fora da lista é recusada"
    r = client.post("/api/v1/ativos", json={**base, "campos_extras": {rid: "12", lid: "Azul", "999": "x"}}, headers=h)
    assert r.status_code == 201, r.text
    ativo = r.json()
    assert ativo["campos_extras"] == {rid: 12, lid: "Azul"}, "campo desconhecido é descartado e o número convertido"

    # Sem campos_extras no corpo (importação, agente): nada é exigido.
    assert client.post("/api/v1/ativos", json={**base, "numero_serie": "SN-Y"}, headers=h).status_code == 201

    ficha = client.get(f"/api/v1/ativos/{ativo['id']}/ficha", headers=h).json()
    # Mesma ordem da ficha: pela ordem e depois pelo nome.
    assert ficha["campos_extras"] == [{"nome": "Lacre", "valor": "Azul"}, {"nome": "Ramal", "valor": "12"}]

    lista = client.get("/api/v1/cadastros/painel/campos_extras", headers=h).json()["linhas"]
    assert {c["nome"]: c["preenchidos"] for c in lista} == {"Ramal": 1, "Lacre": 1}


def test_padronizar_marca_e_modelo(client, auth_headers):
    h = _h(auth_headers)
    with TestingSession() as db:
        _ativo(db, "P-1", marca="DELL", modelo="latitude 5440")
        _ativo(db, "P-2", marca="Dell", modelo="Latitude 5440")
        db.commit()

    marcas = client.get("/api/v1/cadastros/painel/marcas", headers=h).json()["linhas"]
    assert all(m["parecidos"] for m in marcas), "as duas grafias se apontam"

    r = client.post("/api/v1/cadastros/marcas/padronizar", headers=h,
                    json={"de_marca": "DELL", "de_modelo": "latitude 5440", "para_marca": "Dell", "para_modelo": "Latitude 5440"})
    assert r.status_code == 200 and r.json() == {"ativos": 1}
    marcas = client.get("/api/v1/cadastros/painel/marcas", headers=h).json()["linhas"]
    assert [(m["marca"], m["modelo"], m["ativos"]) for m in marcas] == [("Dell", "Latitude 5440", 2)]

    alteracoes = client.get("/api/v1/cadastros/painel", headers=h).json()["alteracoes"]
    assert alteracoes[0]["titulo"].startswith('Modelo "DELL latitude 5440" padronizado')
