"""Permissões da planta principal e escopos delegados por módulo."""
from __future__ import annotations

from collections import defaultdict

from fastapi import HTTPException, Request
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.core.permissoes import INVENTARIOS, MODULOS, permissoes_efetivas
from app.models.acesso import AjusteAcessoUsuario, GrupoAcesso, UsuarioGrupoAcesso
from app.models.core import Planta, Usuario

ACOES_CONTA = {"editar": "pode_escrever", "excluir": "pode_excluir", "agente": "pode_acoes_agente", "assistente": "chat_ia_ativo"}
ROTULOS_ACOES = {"ler": "Consultar", "editar": "Criar / editar", "excluir": "Excluir",
                 "agente": "Ações remotas do agente", "assistente": "Assistente e histórico", **INVENTARIOS}
ROTULOS_REGRAS = {**MODULOS, "inventarios": "Inventários", "acoes": "Ações da conta"}
CAPACIDADES = {**dict.fromkeys(MODULOS, ("ler",)), "ativos": ("ler", "editar"),
               "inventarios": tuple(INVENTARIOS), "acoes": tuple(ACOES_CONTA)}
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
# Algumas rotas são compartilhadas com telas que têm permissão própria. Os
# atalhos de consulta abaixo permitem aplicar bloqueios explícitos na origem.
_PREFIXOS = {"financeiro": ("/financeiro",), "mapa": ("/mapas",), "produtos": ("/produtos",),
             "movimentacoes": ("/movimentacoes", "/transferencias"), "manutencoes": ("/manutencoes",),
             "contratos": ("/contratos",), "descarte": ("/descarte",), "emprestimos": ("/emprestimos", "/checklist"),
             "monitor": ("/monitor/impressoras",), "calendario": ("/calendario",), "reporte": ("/reportes",),
             "relatorios": ("/relatorios", "/dashboard"), "impressao": ("/print",)}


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
    bloqueios_grupo = defaultdict(list)
    for grupo in grupos:
        for regra in grupo.regras:
            for acao in regra["acoes"]:
                planta_id = regra["planta_id"] if regra["planta_id"] is not None else usuario.planta_id
                destino = bloqueios_grupo if regra.get("efeito") == "bloquear" else concessoes
                destino[planta_id, regra["modulo"], acao].append(grupo.nome)
    # Um ajuste específico da planta prevalece sobre o ajuste reutilizável.
    efeitos = {(r["planta_id"] if r["planta_id"] is not None else usuario.planta_id, r["modulo"], r["acao"]): r["efeito"]
               for r in sorted(ajustes, key=lambda r: r["planta_id"] is not None)}
    saida = []
    for planta in plantas:
        principal = planta.id == usuario.planta_id
        acoes = []
        capacidades_planta = CAPACIDADES if principal else {k: CAPACIDADES[k] for k in _ROTAS}
        for modulo, capacidades in capacidades_planta.items():
            por_acao = {}
            for acao in capacidades:
                if modulo == "inventarios":
                    legado = acao in base["inventarios"]
                elif modulo == "acoes":
                    chave_base = ACOES_CONTA[acao]
                    legado = usuario.chat_ia_ativo if acao == "assistente" else base[chave_base]
                else:
                    legado = principal and modulo in base["modulos"] and (acao == "ler" or base["pode_escrever"])
                origens = ["Permissões atuais"] if legado else []
                chave = planta.id, modulo, acao
                origens.extend(concessoes.get(chave, ()))
                bloqueios = bloqueios_grupo.get(chave, ())
                efeito_individual = efeitos.get(chave)
                efeito = efeito_individual or ("bloquear" if bloqueios else "herdar")
                permitido = efeito == "permitir" or (efeito == "herdar" and bool(origens))
                origens.extend(f"{nome} (bloqueia)" for nome in bloqueios)
                if efeito_individual:
                    origens.append("Ajuste individual")
                if permitido or origens:
                    por_acao[acao] = {"acao": acao, "permitido": permitido, "origens": origens, "efeito": efeito,
                                      "individual": efeito_individual is not None,
                                      "concessao_explicita": efeito_individual == "permitir" or chave in concessoes}
            # Uma alteração exige que o ativo possa ser consultado.
            if modulo == "ativos" and "editar" in por_acao and not por_acao.get("ler", {}).get("permitido"):
                por_acao["editar"]["permitido"] = False
            acoes.extend({"modulo": modulo, **a} for a in por_acao.values())
        if principal:
            escrita = next((a for a in acoes if a["modulo"] == "acoes" and a["acao"] == "editar"), None)
            ler_ativo = any(a["modulo"] == "ativos" and a["acao"] == "ler" and a["permitido"] for a in acoes)
            edicao = next((a for a in acoes if a["modulo"] == "ativos" and a["acao"] == "editar"), None)
            if (ler_ativo and escrita and escrita["permitido"] and edicao is None
                    and escrita["concessao_explicita"]):
                acoes.append({**escrita, "modulo": "ativos"})
            elif edicao and escrita and escrita["efeito"] == "bloquear" and not edicao["individual"]:
                edicao.update(permitido=False, origens=list(dict.fromkeys(edicao["origens"] + escrita["origens"])))
        if acoes or planta.id == usuario.planta_id:
            saida.append({"planta_id": planta.id, "nome": planta.nome, "acoes": acoes})
    return saida


def plantas_avaliadas(db, user, grupos, ajustes):
    ids = {r["planta_id"] for grupo in grupos for r in grupo.regras}
    ids.update(r["planta_id"] for r in ajustes)
    ids.discard(None)
    if user.planta_id is not None:
        ids.add(user.planta_id)
    return list(db.scalars(select(Planta).where(Planta.id.in_(ids), Planta.ativa.is_(True),
                                             Planta.deleted_at.is_(None)).order_by(Planta.nome)))


def permissoes_na_planta(base, acoes, *, principal):
    livres = {(a["modulo"], a["acao"]) for a in acoes if a["permitido"]}
    efetivas = {**base, "modulos": sorted(m for m in MODULOS if (m, "ler") in livres)}
    efetivas.update({chave: principal and ("acoes", acao) in livres for acao, chave in ACOES_CONTA.items()})
    if principal:
        efetivas["inventarios"] = [i for i in INVENTARIOS if ("inventarios", i) in livres]
    else:
        efetivas["permissoes_extra"] = []
    return efetivas


def chat_permitido(user: Usuario) -> bool:
    return permissoes_efetivas(user).get("chat_ia_ativo", user.chat_ia_ativo)


def aplicar_requisicao(db: Session, user: Usuario, request: Request) -> None:
    if user.papel == "admin":
        return
    rota = getattr(request.scope.get("route"), "path", request.url.path).removeprefix("/api/v1")
    if rota in _NEUTRAS:
        return
    grupos, ajustes, gerenciado = carregar(db, user.id)
    bruto = (request.headers.get("X-Planta-Id") or "").strip()
    planta_id = int(bruto) if bruto.isascii() and bruto.isdigit() and len(bruto) <= 10 else user.planta_id
    # Conta com acesso a todas as plantas (planta vazia) não está "fora da
    # sua planta" em nenhuma: o cabeçalho é só a planta escolhida no seletor.
    outra_planta = user.planta_id is not None and planta_id != user.planta_id
    if not grupos and not ajustes:
        if outra_planta and gerenciado:
            raise HTTPException(403, "Sem acesso delegado nesta planta.")
        return
    operacao = (request.method, rota)
    modulo, acao = next(((m, rotas[operacao]) for m, rotas in _ROTAS.items() if operacao in rotas), (None, None))
    if not modulo and outra_planta:
        raise HTTPException(403, "Este recurso não está disponível pelo acesso delegado nesta planta.")
    base = permissoes_efetivas(user)
    planta = db.get(Planta, planta_id) if planta_id is not None and planta_id <= 2147483647 else None
    if planta is None or not planta.ativa or planta.deleted_at is not None:
        if outra_planta:
            raise HTTPException(403, "Sem acesso delegado nesta planta.")
        return
    acoes = next((p["acoes"] for p in avaliar(user, grupos, ajustes, [planta], base)), [])
    liberadas = {(r["modulo"], r["acao"]) for r in acoes if r["permitido"]}
    if modulo and (modulo, acao) not in liberadas:
        raise HTTPException(403, "Sem permissão para esta ação na planta selecionada.")

    bloqueios = {(r["modulo"], r["acao"]) for r in acoes if r["efeito"] == "bloquear"}
    if not modulo and (rota.startswith("/ativos") or rota == "/busca"):
        if ("ativos", "ler") in bloqueios or (rota.startswith("/ativos") and
                request.method in {"POST", "PUT", "PATCH", "DELETE"} and ("ativos", "editar") in bloqueios):
            raise HTTPException(403, "Ajuste individual bloqueia esta operação.")
    if any((m, "ler") in bloqueios and any(rota == p or rota.startswith(p + "/") for p in prefixos)
           for m, prefixos in _PREFIXOS.items()):
        raise HTTPException(403, "Ajuste individual bloqueia este módulo.")

    efetivas = permissoes_na_planta(base, acoes, principal=not outra_planta)
    escrita_global = next((a for a in acoes if a["modulo"] == "acoes" and a["acao"] == "editar"), None)
    escrita_nativa = efetivas["pode_escrever"] and ("ativos" in base["modulos"] or escrita_global["concessao_explicita"])
    user._edicao_acesso_limitada = outra_planta or not escrita_nativa
    if rota == "/ativos" or rota.startswith("/ativos/"):
        efetivas["pode_escrever"] = ("ativos", "editar") in liberadas
        if modulo is None:
            efetivas["pode_escrever"] = escrita_nativa and efetivas["pode_escrever"]
    if modulo:
        user._planta_acesso = planta_id
    user._permissoes_acesso = efetivas
