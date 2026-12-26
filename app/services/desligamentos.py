"""Devolução de quem está saindo: o pedido do RH e a conferência da TI.

As regras:

* os itens do pedido aberto acompanham o que está no nome da pessoa. Se algo
  for entregue ou devolvido por outra tela, o pedido se ajusta;
* o equipamento só sai do nome da pessoa quando a TI confere;
* o que não voltou mantém o pedido aberto. Para encerrar assim mesmo, a TI
  escreve uma justificativa e o equipamento continua no nome da pessoa;
* o celular volta para o estoque ao ser recebido, mas o pedido só se conclui
  com a conta removida, o aparelho apagado e o chip devolvido.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.inventarios import TODOS
from app.core.permissoes import EDITAR, INVENTARIOS, eh_admin, pode_inventario
from app.models.acesso import AcessoUsuario
from app.models.core import Ativo, Manutencao, QRZerado, Usuario
from app.models.desligamento import Desligamento, DesligamentoItem
from app.models.emprestimo import Emprestimo, EmprestimoItem, MomentoChecklist, SituacaoEmprestimo
from app.models.enums import Dominio, StatusAtivo, StatusManut
from app.models.funcionario import Funcionario
from app.models.smartphone import LinhaMovel
from app.models.ti import AtivoTI
from app.services import acesso_usuario, donos, emprestimo_volta, linhas
from app.services.audit_service import audit
from app.services.funcionarios_ad import (
    FUSO,
    SEM_EMAIL,
    agora,
    equipamentos_de,
    saiu_com_equipamento,
    utc,
)
from app.services.qr_service import extrair_codigo_zerado, resolver_codigo

RECEBIDO = ("devolvido", "dano")
# Já não há o que fazer com o item.
RESOLVIDO = (*RECEBIDO, "fora")


def nome_do_ativo(a: Ativo) -> str:
    return " ".join(x for x in (a.marca, a.modelo) if x) or (a.categoria.nome if a.categoria else None) or "Equipamento"


def tipo_do_ativo(a: Ativo) -> str | None:
    if a.categoria:
        return a.categoria.nome
    return {"tablet": "Tablet"}.get(a.smartphone.tipo, "Smartphone") if a.smartphone else None


# ---------------------------------------------------------------------------
# O que está com a pessoa
# ---------------------------------------------------------------------------
def itens_da_pessoa(db: Session, funcionario: Funcionario) -> list[dict]:
    """Cada equipamento no nome dela, como o pedido guarda."""
    ids = [i for i, _ in equipamentos_de(db, [funcionario]).get(funcionario.id, [])]
    return [d for d in descrever(db, ids).values()]


def descrever(db: Session, ativo_ids: list[int]) -> dict[int, dict]:
    if not ativo_ids:
        return {}
    periodos = donos.posses(db, ativo_ids)
    saida = {}
    for a in db.scalars(select(Ativo).options(selectinload(Ativo.categoria)).where(Ativo.id.in_(ativo_ids))
                        .order_by(Ativo.patrimonio, Ativo.id).execution_options(**TODOS)):
        posse = periodos[a.id][-1] if periodos[a.id] else None
        origem = "sem_assinatura"
        if posse is not None:
            origem = "emprestimo" if posse.emprestimo else "termo" if (posse.termo or {}).get("assinado") else origem
        saida[a.id] = {"ativo_id": a.id, "nome": nome_do_ativo(a)[:200], "tipo": tipo_do_ativo(a),
                       "patrimonio": a.patrimonio, "numero_serie": a.numero_serie, "origem": origem,
                       "desde": posse.de if posse else None}
    return saida


def _divergencias(pedido: Desligamento, com_ela: set[int]) -> tuple[set[int], list[DesligamentoItem]]:
    """O que falta no pedido e o que nele já não está com a pessoa."""
    vivos = {i.ativo_id for i in pedido.itens if i.ativo_id and i.situacao in ("pendente", "faltando")}
    return com_ela - vivos, [i for i in pedido.itens if i.ativo_id and i.ativo_id not in com_ela
                            and i.situacao in ("pendente", "faltando")]


def acompanhar(db: Session, pedidos: Iterable[Desligamento]) -> None:
    """Ajusta os itens dos pedidos abertos ao que está hoje no nome de cada pessoa."""
    abertos = [p for p in pedidos if p.status == "aberto"]
    if not abertos:
        return
    com = equipamentos_de(db, [p.funcionario for p in abertos])
    mudou = False
    for p in abertos:
        com_ela = {i for i, _ in com.get(p.funcionario_id, [])}
        if not any(_divergencias(p, com_ela)):
            continue
        # Duas telas abertas ao mesmo tempo não podem incluir o mesmo item duas vezes.
        db.refresh(p, with_for_update=True)
        db.refresh(p, ["itens"])
        if p.status != "aberto":
            continue
        novos, sairam = _divergencias(p, com_ela)
        for i in sairam:
            i.situacao = "fora"
        for dados in descrever(db, list(novos)).values():
            antigo = next((i for i in p.itens if i.ativo_id == dados["ativo_id"] and i.situacao == "fora"), None)
            if antigo is not None:
                antigo.situacao = "pendente"
            else:
                p.itens.append(DesligamentoItem(**dados))
        mudou = True
    if mudou:
        db.commit()


def sem_pedido(db: Session, planta_id: int | None = None, dominios: list[str] | None = None,
               ) -> list[tuple[Funcionario, list[tuple[int, str]]]]:
    """Quem já foi desligado no AD, tem equipamento e ninguém pediu a devolução."""
    fora = saiu_com_equipamento(db, planta_id, dominios)
    if not fora:
        return []
    ids = [f.id for f, _ in fora]
    com_pedido = set(db.scalars(select(Desligamento.funcionario_id).where(
        Desligamento.funcionario_id.in_(ids), Desligamento.status == "aberto")))
    # O que a TI encerrou como não devolvido já foi decidido.
    encerrados = {(f, a) for f, a in db.execute(
        select(Desligamento.funcionario_id, DesligamentoItem.ativo_id).join(DesligamentoItem.desligamento)
        .where(Desligamento.funcionario_id.in_(ids), Desligamento.status == "concluido",
               DesligamentoItem.situacao == "faltando").execution_options(**TODOS))}
    saida = []
    for f, itens in fora:
        restam = [i for i in itens if (f.id, i[0]) not in encerrados]
        if f.id not in com_pedido and restam:
            saida.append((f, restam))
    return saida


# ---------------------------------------------------------------------------
# Pedido
# ---------------------------------------------------------------------------
def conferir_saida(saida_em: datetime) -> datetime:
    dias = (saida_em.astimezone(FUSO).date() - agora().astimezone(FUSO).date()).days
    if dias < 0:
        raise HTTPException(422, "A data da saída já passou. Escolha hoje ou um dia à frente.")
    if dias > 366:
        raise HTTPException(422, "Confira o ano da saída.")
    return utc(saida_em)


def abrir(db: Session, user: Usuario, f: Funcionario, *, planta_id: int, saida_em: datetime | None = None,
          quem_entrega: str = "pessoa", recado: str | None = None, extras: list[str] | None = None,
          pedido_do_rh: bool = True) -> Desligamento:
    # A trava na pessoa evita dois pedidos abertos por dois cliques.
    db.refresh(f, with_for_update=True)
    aberto = db.scalar(select(Desligamento.id).where(Desligamento.funcionario_id == f.id, Desligamento.status == "aberto"))
    if aberto is not None:
        raise HTTPException(409, f"Já existe a solicitação nº {aberto} aberta para esta pessoa.")
    pedido = Desligamento(
        funcionario_id=f.id, planta_id=planta_id, nome=f.nome, login=f.login, matricula=f.matricula,
        departamento=f.departamento, saida_em=conferir_saida(saida_em) if saida_em else None,
        quem_entrega=quem_entrega, recado=recado or None, pedido_do_rh=pedido_do_rh, aberto_por_id=user.id)
    pedido.itens = [DesligamentoItem(**d) for d in itens_da_pessoa(db, f)]
    pedido.itens += [DesligamentoItem(nome=n, origem="rh") for n in extras or []]
    db.add(pedido)
    db.flush()
    audit(db, user, "solicitar_devolucao", "desligamento", pedido.id,
          diff={"funcionario_id": f.id, "saida_em": pedido.saida_em, "itens": len(pedido.itens)})
    return pedido


def travar(db: Session, pedido: Desligamento) -> None:
    """Relê o pedido já travado; daqui até o commit ninguém mais o altera."""
    db.refresh(pedido, with_for_update=True)
    db.refresh(pedido, ["itens"])
    if pedido.status != "aberto":
        raise HTTPException(409, "Esta solicitação já foi encerrada.")


def cancelar(db: Session, user: Usuario, pedido: Desligamento) -> None:
    travar(db, pedido)
    if any(i.situacao in RECEBIDO for i in pedido.itens):
        raise HTTPException(409, "A TI já recebeu equipamento desta solicitação. Fale com a TI.")
    pedido.status, pedido.encerrado_em, pedido.encerrado_por_id = "cancelado", agora(), user.id
    audit(db, user, "cancelar_devolucao", "desligamento", pedido.id)


# ---------------------------------------------------------------------------
# Conferência
# ---------------------------------------------------------------------------
def pode_conferir(user: Usuario, item: DesligamentoItem) -> bool:
    return item.ativo is None or eh_admin(user) or pode_inventario(user, item.ativo.dominio.value)


def verificacoes(item: DesligamentoItem) -> list[dict]:
    """O que o celular precisa além de voltar. Vazio para os outros equipamentos."""
    if item.situacao in RECEBIDO:
        return [a for a in item.acessorios if a.get("chave")]
    if item.ativo is None or item.ativo.dominio != Dominio.SMARTPHONE:
        return []
    saida = [{"chave": "conta", "rotulo": "Conta Google ou iCloud removida", "ok": False},
             {"chave": "apagado", "rotulo": "Aparelho apagado", "ok": False}]
    linha = item.ativo.smartphone.linha if item.ativo.smartphone else None
    if linha is not None:
        numero = linhas.fmt_numero(linha.numero)
        saida.append({"chave": "chip", "rotulo": f"Chip {numero} devolvido", "ok": False, "numero": numero, "linha_id": linha.id})
    return saida


def falta_no_aparelho(item: DesligamentoItem) -> list[str]:
    """O que ainda falta num celular já recebido."""
    nomes = {"conta": "remover a conta Google ou iCloud", "apagado": "apagar o aparelho"}
    return [nomes.get(a["chave"]) or f"chip {a['numero']}" for a in verificacoes(item) if not a["ok"]] if item.situacao in RECEBIDO else []


def _terminado(item: DesligamentoItem) -> bool:
    return item.situacao in RESOLVIDO and not falta_no_aparelho(item)


def _verificar(db: Session, user: Usuario, item: DesligamentoItem, feitas: dict[str, bool]) -> None:
    """Marca o que foi feito no celular. O chip devolvido deixa a linha livre."""
    lista = [dict(a) for a in item.acessorios]
    for a in lista:
        if not a.get("chave") or a["ok"] or not feitas.get(a["chave"]):
            continue
        a["ok"] = True
        if a["chave"] == "chip":
            linha = db.scalar(select(LinhaMovel).where(LinhaMovel.id == a["linha_id"]).with_for_update(of=LinhaMovel))
            # Se o aparelho já foi entregue a outra pessoa, a linha está em uso de novo.
            if linha is not None and linha.ativo_id == item.ativo_id and item.ativo.status not in (StatusAtivo.EM_USO, StatusAtivo.EMPRESTADO):
                linhas.soltar(db, linha, item.ativo, user, None)
    item.acessorios = lista


def _receber(db: Session, user: Usuario, item: DesligamentoItem) -> None:
    """Tira o equipamento do nome da pessoa e manda para o estoque ou para o conserto."""
    dano, momento = item.situacao == "dano", agora()
    ativo = db.scalar(select(Ativo).where(Ativo.id == item.ativo_id).with_for_update(of=Ativo).execution_options(populate_existing=True))
    antes = ativo.status.value
    emprestimo = db.scalar(select(Emprestimo).where(
        Emprestimo.ativo_id == ativo.id, Emprestimo.deleted_at.is_(None),
        Emprestimo.situacao == SituacaoEmprestimo.RETIRADO).order_by(Emprestimo.id.desc()).limit(1))
    if emprestimo is not None and ativo.status == StatusAtivo.EMPRESTADO:
        emprestimo.situacao = SituacaoEmprestimo.VISTORIADO
        emprestimo.devolvido_em = emprestimo.vistoriado_em = momento
        emprestimo.devolucao_registrada_por_id = emprestimo.vistoriado_por_id = user.id
        emprestimo.tem_avaria = dano
        db.add_all([EmprestimoItem(emprestimo_id=emprestimo.id, momento=MomentoChecklist.DEVOLUCAO, rotulo=a["rotulo"],
                                   ok=a["ok"], conferido_por_id=user.id) for a in item.acessorios])
        emprestimo_volta.liberar_ativo(db, ativo, emprestimo.id, com_dano=dano)
    else:
        donos.registrar_volta(db, ativo, user)
        ativo.numero_chamado = ativo.emprestado_em = ativo.devolucao_prevista = ativo.emprestado_para_id = None
        # Já estava no conserto: continua lá, agora sem dono.
        if dano or ativo.status != StatusAtivo.MANUTENCAO:
            ativo.status = StatusAtivo.MANUTENCAO if dano else StatusAtivo.ESTOQUE
    if dano:
        ordem = db.scalar(select(Manutencao).where(
            Manutencao.ativo_id == ativo.id, Manutencao.deleted_at.is_(None),
            Manutencao.status.in_((StatusManut.ABERTA, StatusManut.EM_ANDAMENTO))).limit(1))
        if ordem is None:
            ordem = Manutencao(ativo_id=ativo.id, observacoes=item.observacao,
                               descricao=f"Dano visto na devolução nº {item.desligamento_id}")
            db.add(ordem)
            db.flush()
        item.manutencao_id = ordem.id
        if emprestimo is not None:
            emprestimo.manutencao_id = ordem.id
    audit(db, user, "devolucao", "ativo", ativo.id,
          diff={"desligamento_id": item.desligamento_id, "status": {"de": antes, "para": ativo.status.value}})


def conferir(db: Session, user: Usuario, pedido: Desligamento, respostas: dict[int, dict]) -> None:
    """Grava o que a TI viu. Sem nada pendente nem faltando, o pedido se conclui."""
    acompanhar(db, [pedido])
    travar(db, pedido)
    itens = {i.id: i for i in pedido.itens}
    if respostas.keys() - itens.keys():
        raise HTTPException(404, "Um dos itens não é desta solicitação. Abra de novo.")
    for item_id, r in respostas.items():
        item = itens[item_id]
        if falta_no_aparelho(item) and pode_conferir(user, item) and r["situacao"] == item.situacao:
            _verificar(db, user, item, r["aparelho"])
            continue
        if item.situacao in RESOLVIDO:
            raise HTTPException(409, f"{item.patrimonio or item.nome} já foi conferido. Abra a solicitação de novo.")
        if not pode_conferir(user, item):
            raise HTTPException(403, "Seu usuário não tem acesso a este inventário.")
        if r["situacao"] == "dano" and not r["observacao"]:
            raise HTTPException(422, f"Escreva qual é o dano de {item.patrimonio or item.nome}.")
        do_aparelho = verificacoes(item)
        item.situacao, item.observacao = r["situacao"], r["observacao"] or None
        item.acessorios = [*do_aparelho, *r["acessorios"]] if item.situacao in RECEBIDO else []
        item.conferido_em, item.conferido_por_id = agora(), user.id
        if r["lido"] and item.lido_em is None:
            item.lido_em = item.conferido_em
        if item.ativo_id and item.situacao in RECEBIDO:
            _receber(db, user, item)
            _verificar(db, user, item, r["aparelho"])
    audit(db, user, "conferir_devolucao", "desligamento", pedido.id,
          diff={"itens": {str(i): r["situacao"] for i, r in respostas.items()}})
    if all(_terminado(i) for i in pedido.itens):
        _concluir(db, user, pedido)


def encerrar(db: Session, user: Usuario, pedido: Desligamento, justificativa: str) -> None:
    acompanhar(db, [pedido])
    travar(db, pedido)
    for i in pedido.itens:
        if i.situacao not in RESOLVIDO:
            if not pode_conferir(user, i):
                raise HTTPException(403, "Seu usuário não tem acesso a este inventário.")
            i.situacao = "faltando"
            i.conferido_em, i.conferido_por_id = i.conferido_em or agora(), i.conferido_por_id or user.id
    pedido.justificativa = justificativa
    _concluir(db, user, pedido)


def _concluir(db: Session, user: Usuario, pedido: Desligamento) -> None:
    pedido.status, pedido.encerrado_em, pedido.encerrado_por_id = "concluido", agora(), user.id
    audit(db, user, "concluir_devolucao", "desligamento", pedido.id,
          diff={"faltando": sum(i.situacao == "faltando" for i in pedido.itens),
                "aparelhos_incompletos": sum(bool(falta_no_aparelho(i)) for i in pedido.itens)})


def ativo_da_etiqueta(db: Session, codigo: str, ids: list[int]) -> int | None:
    """Qual destes equipamentos tem a etiqueta, o patrimônio, a série ou o hostname lido."""
    zerado = extrair_codigo_zerado(codigo) or (codigo if ":" not in codigo else None)
    if zerado is not None:
        da_etiqueta = db.scalar(select(QRZerado.ativo_id).where(QRZerado.codigo == zerado, QRZerado.ativo_id.in_(ids)))
        if da_etiqueta is not None:
            return da_etiqueta
    lido, _ = resolver_codigo(codigo)
    if lido is not None:
        return lido if lido in ids else None
    alvo = codigo.lower()
    return db.scalar(select(Ativo.id).outerjoin(AtivoTI, AtivoTI.ativo_id == Ativo.id).where(Ativo.id.in_(ids), or_(
        func.lower(Ativo.patrimonio) == alvo, func.lower(Ativo.numero_serie) == alvo,
        func.lower(AtivoTI.hostname) == alvo)).limit(1))


# ---------------------------------------------------------------------------
# Situação e quem avisar
# ---------------------------------------------------------------------------
def situacao(p: Desligamento) -> str:
    """pendente | conferencia | atrasado | concluido | cancelado"""
    if p.status != "aberto":
        return p.status
    if p.saida_em and utc(p.saida_em) < agora():
        return "atrasado"
    return "conferencia" if any(i.situacao in (*RECEBIDO, "faltando") for i in p.itens) else "pendente"


def a_recolher(p: Desligamento) -> list[DesligamentoItem]:
    return [i for i in p.itens if i.situacao in ("pendente", "faltando")]


def equipe(db: Session, planta_id: int) -> list[str]:
    """E-mails de quem confere devolução naquela planta."""
    contas = list(db.scalars(select(Usuario).where(Usuario.ativo.is_(True), Usuario.deleted_at.is_(None))
                             .order_by(Usuario.id)))
    linhas = db.scalars(select(AcessoUsuario).where(
        AcessoUsuario.planta_id.is_(None) | (AcessoUsuario.planta_id == planta_id)))
    da_ti = {x.usuario_id for x in linhas if acesso_usuario.efetivas_da_linha(x)["niveis"]["desligamentos"] >= EDITAR}
    admins = [u for u in contas if eh_admin(u)]
    escolhidos = [u for u in contas if not eh_admin(u) and u.id in da_ti] + [u for u in admins if u.planta_id == planta_id]
    return [u.email for u in escolhidos or admins if u.email and not u.email.endswith(SEM_EMAIL)]


def dominios_da_conta(user: Usuario) -> list[str] | None:
    return None if eh_admin(user) else [d for d in INVENTARIOS if pode_inventario(user, d)]
