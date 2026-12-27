"""Painel de Software e licenças: índice, gasto anual, riscos de auditoria e tabela."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from app.models.core import Ativo
from app.models.software import AtribuicaoLicenca, Licenca, Software, SoftwareInstalado
from tests.conftest import TestingSession

URL = "/api/v1/software/painel"


def _maquinas(db, prefixo, n):
    ids = []
    for i in range(n):
        a = Ativo(dominio="ti", tipo_item="ativo", patrimonio=f"{prefixo}-{i}", numero_serie=f"NS-{prefixo}-{i}",
                  status="em_uso")
        db.add(a)
        db.flush()
        ids.append(a.id)
    return ids


def _instalar(db, nome, ativos):
    for aid in ativos:
        db.add(SoftwareInstalado(nome=nome, ativo_id=aid, dominio="ti"))


def _cenario():
    hoje = date.today()
    with TestingSession() as db:
        # Excedente: 2 seats, 3 máquinas com o programa, 2 atribuídas.
        cad = Software(nome="AutoCAD LT 2025", fabricante="Autodesk", padroes="autocad lt*")
        # Assinatura vencida há 6 dias e ainda instalada.
        pdf = Software(nome="Adobe Acrobat Pro", fabricante="Adobe", padroes="adobe acrobat*")
        # Proibido, encontrado em 2 máquinas.
        tor = Software(nome="uTorrent", padroes="utorrent*", proibido=True)
        # Assinatura que renova em 38 dias, com seats sobrando.
        m365 = Software(nome="Microsoft 365 E3", fabricante="Microsoft", padroes="microsoft 365*")
        db.add_all([cad, pdf, tor, m365])
        db.flush()
        maq = _maquinas(db, "PNL", 4)
        _instalar(db, "AutoCAD LT 2025", maq[:3])
        _instalar(db, "Adobe Acrobat Pro DC", maq[:2])
        _instalar(db, "uTorrent", maq[2:4])
        _instalar(db, "Microsoft 365 Apps", maq[:2])

        l_cad = Licenca(software_id=cad.id, tipo="assinatura", situacao="ativa", seats=2, metrica="dispositivo",
                        validade=hoje + timedelta(days=200), valor_mensal=Decimal("100"))
        l_pdf = Licenca(software_id=pdf.id, tipo="assinatura", situacao="ativa", seats=25, metrica="dispositivo",
                        validade=hoje - timedelta(days=6), valor_mensal=Decimal("500"))
        l_m365 = Licenca(software_id=m365.id, tipo="assinatura", situacao="ativa", seats=10, metrica="dispositivo",
                         validade=hoje + timedelta(days=38), valor_mensal=Decimal("1000"))
        db.add_all([l_cad, l_pdf, l_m365])
        db.flush()
        for aid in maq[:2]:
            db.add(AtribuicaoLicenca(licenca_id=l_cad.id, ativo_id=aid))
            db.add(AtribuicaoLicenca(licenca_id=l_m365.id, ativo_id=aid))
        db.commit()


def test_licenca_sobrando_sem_atribuicao_nao_mostra_numero_negativo(client, auth_headers):
    """10 licenças, 3 máquinas e só 1 atribuída: falta atribuir, não comprar."""
    with TestingSession() as db:
        s = Software(nome="Editor Pago", padroes="editor pago*")
        db.add(s)
        db.flush()
        maq = _maquinas(db, "ATR", 3)
        _instalar(db, "Editor Pago 5", maq)
        lic = Licenca(software_id=s.id, tipo="assinatura", situacao="ativa", seats=10, metrica="dispositivo",
                      validade=date.today() + timedelta(days=300), valor_mensal=Decimal("100"))
        db.add(lic)
        db.flush()
        db.add(AtribuicaoLicenca(licenca_id=lic.id, ativo_id=maq[0]))
        db.commit()
    risco = next(x for x in client.get(URL, headers=auth_headers).json()["riscos"] if "Editor Pago" in x["titulo"])
    assert risco["titulo"] == "Editor Pago · 2 máquinas sem licença atribuída"
    assert risco["detalhe"] == "10 licenças · 3 máquinas"
    assert risco["nivel"] == "aviso"
    assert risco["explicacao"].startswith("Há licença para todos, mas 2 máquina(s)")


def test_painel_monta_riscos_de_auditoria(client, auth_headers):
    _cenario()
    r = client.get(URL, headers=auth_headers)
    assert r.status_code == 200, r.text
    p = r.json()
    titulos = [x["titulo"] for x in p["riscos"]]
    assert "AutoCAD LT 2025 · 1 instalação acima do contratado" in titulos
    assert "Adobe Acrobat Pro · assinatura vencida há 6 dias" in titulos
    assert "1 programa proibido encontrado" in titulos
    assert "Microsoft 365 E3 · renovação em 38 dias" in titulos
    # A assinatura vencida não aparece de novo como "instalado sem licença".
    assert not any("Acrobat" in t and "sem licença" in t for t in titulos)
    # O que é erro vem antes do que é aviso.
    niveis = [x["nivel"] for x in p["riscos"]]
    assert niveis == sorted(niveis, key=lambda n: 0 if n == "erro" else 1)
    proib = next(x for x in p["riscos"] if x["acao"] == "maquinas")
    assert proib["itens"][0]["origens"] == ["uTorrent"]
    renov = next(x for x in p["riscos"] if x["acao"] == "revisar")
    assert renov["detalhe"].startswith("10 licenças · 8 sem uso")


def test_painel_indice_gasto_e_tabela(client, auth_headers):
    _cenario()
    p = client.get(URL, headers=auth_headers).json()
    # Em dia só o Microsoft 365 (ocioso, mas licenciado); AutoCAD excede,
    # Acrobat ficou sem licença vigente e uTorrent é proibido.
    assert p["indice"] == {"total": 4, "em_dia": 1, "pct": 25}
    # Gasto anual: só as assinaturas vigentes — a vencida não é paga.
    assert Decimal(str(p["gasto"]["anual"])) == Decimal("13200")
    # 8 seats do 365 sem uso, a 1.200/ano cada.
    assert Decimal(str(p["gasto"]["ocioso"])) == Decimal("9600")
    assert [f["nome"] for f in p["gasto"]["fabricantes"]] == ["Microsoft", "Autodesk"]
    linhas = {t["software"]: t for t in p["tabela"]}
    assert linhas["AutoCAD LT 2025"]["em_uso"] == 3 and linhas["AutoCAD LT 2025"]["licencas"] == 2
    assert linhas["Adobe Acrobat Pro"]["vencida"] is True
    assert p["tabela"][0]["software"] in ("AutoCAD LT 2025", "Adobe Acrobat Pro"), "o que tem problema vem primeiro"
    assert p["contagens"]["licencas"] == 3 and p["contagens"]["atribuicoes"] == 4 and p["contagens"]["softwares"] == 4


def test_proibido_aparece_na_conformidade_e_no_cadastro(client, auth_headers):
    r = client.post("/api/v1/softwares", json={"nome": "AnyDesk", "padroes": "anydesk*", "proibido": True},
                    headers=auth_headers)
    assert r.status_code == 201, r.text
    assert r.json()["proibido"] is True
    with TestingSession() as db:
        _instalar(db, "AnyDesk", _maquinas(db, "ANY", 2))
        db.commit()
    c = client.get("/api/v1/conformidade", headers=auth_headers).json()
    linha = next(x for x in c["linhas"] if x["software"] == "AnyDesk")
    assert linha["situacao"] == "proibido" and c["proibido"] == 1
    assert linha["explicacao"].startswith("Programa proibido pela empresa")


def test_painel_exige_modulo_software(client, auth_headers):
    assert client.get(URL).status_code == 401
