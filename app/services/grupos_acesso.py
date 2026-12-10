"""Avaliação explícita de módulos, ações e plantas para o piloto de grupos."""
from __future__ import annotations

from collections import defaultdict

from fastapi import HTTPException, Request
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.core.permissoes import permissoes_efetivas
from app.models.acesso import AjusteAcessoUsuario, GrupoAcesso, UsuarioGrupoAcesso
from app.models.core import Planta, Usuario

CAPACIDADES = {"ativos": ("ler", "editar"), "painel_gestor": ("ler",)}
_ROTAS = {
    "ativos": {
        ("GET", "/ativos"): "ler",
        ("GET", "/ativos/{ativo_id}"): "ler",
        ("PUT", "/ativos/{ativo_id}"): "editar",
    },
    "painel_gestor": {
        ("GET", "/painel-gestor"): "ler",
        ("GET", "/painel-gestor/opcoes"): "ler",
        ("GET", "/painel-gestor/itens/{secao}"): "ler",
        ("GET", "/painel-gestor/exportar/{secao}"): "ler",
        ("GET", "/painel-gestor/visoes"): "ler",
        ("POST", "/painel-gestor/visoes"): "ler",
        ("DELETE", "/painel-gestor/visoes/{visao_id}"): "ler",
    },
}
_NEUTRAS = {"/auth/me", "/auth/refresh", "/auth/logout", "/auth/atividade",
            "/auth/politica-sessao", "/auth/preferencias", "/auth/tour-inicial", "/acessos/me", "/plantas/opcoes"}
_ACOES_ATIVO = {"POST": "editar", "PUT": "editar", "PATCH": "editar", "DELETE": "excluir"}


def carregar_usuarios(db: Session, ids: list[int]):
    dados = {id_: ([], [], False) for id_ in ids}
    if not dados:
        return dados
    linhas = db.execute(
        select(Usuario.id, GrupoAcesso, AjusteAcessoUsuario).select_from(Usuario.__table__)
        .outerjoin(UsuarioGrupoAcesso, UsuarioGrupoAcesso.usuario_id == Usuario.id)
        .outerjoin(GrupoAcesso, and_(GrupoAcesso.id == UsuarioGrupoAcesso.grupo_id, GrupoAcesso.deleted_at.is_(None)))
        .outerjoin(AjusteAcessoUsuario, AjusteAcessoUsuario.usuario_id == Usuario.id)
        .where(Usuario.id.in_(ids))
        .order_by(Usuario.id, GrupoAcesso.nome, GrupoAcesso.id)
    )
    for id_, grupo, ajuste in linhas:
        grupos, _, _ = dados[id_]
        if grupo is not None:
            grupos.append(grupo)
        dados[id_] = grupos, ajuste.ajustes if ajuste else [], ajuste is not None
    return dados


def carregar(db: Session, usuario_id: int):
    return carregar_usuarios(db, [usuario_id])[usuario_id]


def avaliar(usuario: Usuario, grupos, ajustes, plantas, base=None):
    base = base or permissoes_efetivas(usuario)
    concessoes = defaultdict(list)
    for grupo in grupos:
        for regra in grupo.regras:
            for acao in regra["acoes"]:
                concessoes[regra["planta_id"], regra["modulo"], acao].append(grupo.nome)
    efeitos = {(r["planta_id"], r["modulo"], r["acao"]): r["efeito"] for r in ajustes}
    saida = []
    for planta in plantas:
        acoes = []
        for modulo, capacidades in CAPACIDADES.items():
            por_acao = {}
            for acao in capacidades:
                legado = planta.id == usuario.planta_id and modulo in base["modulos"] and (
                    acao == "ler" or base["pode_escrever"]
                )
                origens = ["Permissões atuais"] if legado else []
                chave = planta.id, modulo, acao
                origens.extend(concessoes.get(chave, ()))
                efeito = efeitos.get(chave, "herdar")
                permitido = efeito == "permitir" or (efeito == "herdar" and bool(origens))
                if efeito != "herdar":
                    origens.append("Ajuste individual")
                if permitido or origens:
                    por_acao[acao] = {"acao": acao, "permitido": permitido, "origens": origens, "efeito": efeito}
            # Uma alteração exige que o ativo possa ser consultado.
            if "editar" in por_acao and not por_acao.get("ler", {}).get("permitido"):
                por_acao["editar"]["permitido"] = False
            acoes.extend({"modulo": modulo, **a} for a in por_acao.values())
        if acoes or planta.id == usuario.planta_id:
            saida.append({"planta_id": planta.id, "nome": planta.nome, "acoes": acoes})
    return saida


def plantas_avaliadas(db, user, grupos, ajustes):
    ids = {r["planta_id"] for grupo in grupos for r in grupo.regras}
    ids.update(r["planta_id"] for r in ajustes)
    if user.planta_id is not None:
        ids.add(user.planta_id)
    return list(db.scalars(select(Planta).where(Planta.id.in_(ids), Planta.ativa.is_(True),
                                             Planta.deleted_at.is_(None)).order_by(Planta.nome)))


def aplicar_requisicao(db: Session, user: Usuario, request: Request) -> None:
    if user.papel == "admin":
        return
    rota = getattr(request.scope.get("route"), "path", request.url.path).removeprefix("/api/v1")
    if rota in _NEUTRAS:
        return
    grupos, ajustes, gerenciado = carregar(db, user.id)
    bruto = (request.headers.get("X-Planta-Id") or "").strip()
    planta_id = int(bruto) if bruto.isascii() and bruto.isdigit() and len(bruto) <= 10 else user.planta_id
    outra_planta = planta_id != user.planta_id
    if not grupos and not ajustes:
        if outra_planta and gerenciado:
            raise HTTPException(403, "Sem acesso delegado nesta planta.")
        return
    operacao = (request.method, rota)
    modulo, acao = next(((m, rotas[operacao]) for m, rotas in _ROTAS.items() if operacao in rotas), (None, None))
    if not modulo and outra_planta:
        raise HTTPException(403, "Este recurso não está disponível pelo acesso delegado nesta planta.")
    if not modulo and (rota.startswith("/ativos") or rota == "/busca"):
        # As operações legadas mantêm o perfil-base, com os bloqueios de
        # leitura/escrita aplicados. Concessões do grupo valem para a ficha e
        # as rotas verificadas acima, sem habilitar exclusão ou ações remotas.
        delta_ativos = [r for r in ajustes if r["planta_id"] == planta_id and r["modulo"] == "ativos"]
        proibidas = {r["acao"] for r in delta_ativos if r["efeito"] == "bloquear"}
        if "ler" in proibidas or (_ACOES_ATIVO.get(request.method) in {"editar", "excluir"} and "editar" in proibidas):
            raise HTTPException(403, "Ajuste individual bloqueia esta operação.")
    if not modulo:
        base = permissoes_efetivas(user)
        bloqueados = {r["modulo"] for r in ajustes if r["planta_id"] == planta_id
                      and r["acao"] == "ler" and r["efeito"] == "bloquear"}
        if bloqueados:
            user._permissoes_acesso = {**base, "modulos": [m for m in base["modulos"] if m not in bloqueados]}
        return

    base = permissoes_efetivas(user)
    planta = db.get(Planta, planta_id) if planta_id is not None and planta_id <= 2147483647 else None
    plantas = [planta] if planta and planta.ativa and planta.deleted_at is None else []
    efetivo = avaliar(user, grupos, ajustes, plantas, base)
    liberadas = {(r["modulo"], r["acao"]) for p in efetivo for r in p["acoes"] if r["permitido"]}
    if (modulo, acao) not in liberadas:
        raise HTTPException(403, "Sem permissão para esta ação na planta selecionada.")
    # As permissões de módulos adicionais só podem ser herdadas na planta-base.
    modulos = set() if outra_planta else set(base["modulos"]) - CAPACIDADES.keys()
    modulos.update(m for m, a in liberadas if a == "ler")
    user._planta_acesso = planta_id
    user._edicao_acesso_limitada = outra_planta or not (base["pode_escrever"] and "ativos" in base["modulos"])
    user._permissoes_acesso = {**base, "modulos": sorted(modulos),
                              "pode_escrever": (modulo, "editar") in liberadas,
                              "pode_excluir": False, "pode_acoes_agente": False}
