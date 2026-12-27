"""Converte as contas da versão anterior para perfis e linhas por planta.

Regra única: **ninguém ganha acesso** na atualização. O que a conta tinha de
diferente do perfil vira `mudancas`, e aparece como "Personalizado" na tela.

`avaliar` é o cálculo da versão anterior (papel + grupos + ajustes), mantido
como era: é com ele que se sabe o que cada conta podia fazer de verdade.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissoes import (
    EDITAR,
    EXCLUIR,
    INVENTARIOS,
    MODULOS,
    NIVEL_MAXIMO,
    PERFIL_DO_PAPEL,
    VER,
    VER_CHAVE,
    VER_SENHA_EMAIL,
    diferencas,
    normalizar,
    permissoes_antigas,
)
from app.models.acesso import AjusteAcessoUsuario, GrupoAcesso, PerfilAcesso, UsuarioGrupoAcesso
from app.models.core import Planta, Usuario
from app.services import acesso_usuario

log = logging.getLogger("app")

ACOES_CONTA = {"editar": "pode_escrever", "excluir": "pode_excluir", "agente": "pode_acoes_agente", "assistente": "chat_ia_ativo"}
_DELEGAVEIS = {"ativos": ("ler", "editar"), "painel_gestor": ("ler",)}
CAPACIDADES = {**dict.fromkeys(MODULOS, ("ler",)), "ativos": ("ler", "editar"),
               "inventarios": tuple(INVENTARIOS), "acoes": tuple(ACOES_CONTA)}


def avaliar(usuario: Usuario, grupos, ajustes, plantas, base=None):
    base = base or permissoes_antigas(usuario)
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
        capacidades_planta = CAPACIDADES if principal else _DELEGAVEIS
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



def _das_antigas(efetivas: dict[str, Any], assistente: bool) -> dict[str, Any]:
    return normalizar({
        "niveis": efetivas["niveis"], "inventarios": efetivas["inventarios"],
        "especiais": {
            "acoes_agente": efetivas["pode_acoes_agente"], "assistente": assistente,
            "ver_chave": VER_CHAVE in (efetivas.get("permissoes_extra") or []),
            "ver_senha_email": VER_SENHA_EMAIL in (efetivas.get("permissoes_extra") or []),
            "so_departamento": efetivas["so_departamento"],
        },
    })


def _da_planta_principal(user: Usuario, base: dict[str, Any], acoes: list[dict]) -> dict[str, Any]:
    """O acesso na planta do cadastro, com grupos e ajustes já aplicados."""
    regras = permissoes_na_planta(base, acoes, principal=True)
    livres = {(a["modulo"], a["acao"]) for a in acoes if a["permitido"]}
    escreve, exclui = regras["pode_escrever"], regras["pode_excluir"]
    nivel = (EXCLUIR if exclui else EDITAR) if escreve else VER
    niveis = {m: min(nivel, NIVEL_MAXIMO[m]) if m in regras["modulos"] else 0 for m in MODULOS}
    if niveis["kanban"]:
        niveis["kanban"] = EDITAR
    if user.papel != "ti":
        niveis["mapa"] = min(niveis["mapa"], VER)
    if ("ativos", "editar") not in livres:
        niveis["ativos"] = min(niveis["ativos"], VER)
    return _das_antigas({**base, "niveis": niveis, "inventarios": regras["inventarios"],
                         "pode_acoes_agente": regras["pode_acoes_agente"]}, bool(regras["chat_ia_ativo"]))


def _de_outra_planta(base: dict[str, Any], acoes: list[dict]) -> dict[str, Any] | None:
    livres = {(a["modulo"], a["acao"]) for a in acoes if a["permitido"]}
    ativos = (EDITAR if ("ativos", "editar") in livres else VER) if ("ativos", "ler") in livres else 0
    painel = VER if ("painel_gestor", "ler") in livres else 0
    if not ativos and not painel:
        return None
    return normalizar({"niveis": {"ativos": ativos, "painel_gestor": painel}, "inventarios": base["inventarios"],
                       "especiais": {"dados_basicos": True}})


def _perfil_para(db: Session, permissoes: dict[str, Any], nome: str, criados: list[PerfilAcesso]) -> PerfilAcesso:
    """O perfil que nasce de um grupo. Quem tinha o mesmo acesso fica no mesmo perfil."""
    for perfil in criados:
        if normalizar(perfil.permissoes) == permissoes:
            return perfil
    perfil = PerfilAcesso(nome=nome[:120], descricao="Veio dos grupos de acesso da versão anterior.",
                          permissoes=permissoes)
    db.add(perfil)
    db.flush()
    criados.append(perfil)
    return perfil


def converter(db: Session, user: Usuario, perfis: dict[str, PerfilAcesso], criados: list[PerfilAcesso],
              *, com_grupos: bool = True) -> bool:
    """Cria as linhas de acesso de uma conta. Não mexe em quem já tem."""
    papel = getattr(user.papel, "value", user.papel)
    if papel == "admin" or user.acessos:
        return False
    base = permissoes_antigas(user)
    # Os grupos só valem na primeira conversão: depois dela, o que manda é a tela nova.
    grupos = [] if not com_grupos else list(db.scalars(
        select(GrupoAcesso).join(UsuarioGrupoAcesso, UsuarioGrupoAcesso.grupo_id == GrupoAcesso.id)
        .where(UsuarioGrupoAcesso.usuario_id == user.id, GrupoAcesso.deleted_at.is_(None))
        .order_by(GrupoAcesso.nome, GrupoAcesso.id)))
    registro = db.get(AjusteAcessoUsuario, user.id) if com_grupos else None
    ajustes = registro.ajustes if registro else []
    ativa = user.chat_ia_ativo

    principal = _das_antigas(base, ativa)
    outras: list[tuple[int, dict[str, Any], str]] = []
    # Conta de todas as plantas já via tudo na visão consolidada, com ou sem grupo.
    if user.planta_id is not None and (grupos or ajustes):
        for p in avaliar(user, grupos, ajustes, plantas_avaliadas(db, user, grupos, ajustes), base):
            if p["planta_id"] == user.planta_id:
                principal = _da_planta_principal(user, base, p["acoes"])
                continue
            permissoes = _de_outra_planta(base, p["acoes"])
            if permissoes is not None:
                nomes = [g.nome for g in grupos if any(r["planta_id"] == p["planta_id"] for r in g.regras)]
                outras.append((p["planta_id"], permissoes, " + ".join(nomes) or "Acesso a outra planta"))

    perfil = perfis[PERFIL_DO_PAPEL[papel]]
    itens = [{"planta_id": user.planta_id, "perfil": perfil, "mudancas": diferencas(perfil.permissoes, principal)}]
    for planta_id, permissoes, nome in outras:
        itens.append({"planta_id": planta_id, "perfil": _perfil_para(db, permissoes, nome, criados), "mudancas": {}})
    acesso_usuario.gravar(db, user, itens)
    # `gravar` acompanha o perfil; a conversão preserva o que estava no cadastro.
    user.chat_ia_ativo = ativa
    user.papel = papel
    if base["pode_excluir"] and not base["pode_escrever"]:
        log.info("Acesso de usuário %s: tinha exclusão sem edição; ficou só com consulta.", user.id)
    return True


def converter_todos(db: Session) -> int:
    perfis = acesso_usuario.garantir_perfis(db)
    criados: list[PerfilAcesso] = []
    contas = db.scalars(select(Usuario).where(Usuario.papel != "admin", ~Usuario.acessos.any(),
                                              Usuario.deleted_at.is_(None)).order_by(Usuario.id)).all()
    return sum(converter(db, user, perfis, criados) for user in contas)


def converter_conta(db: Session, user: Usuario) -> None:
    """Conta criada ou alterada no formato antigo (importação, integração)."""
    if getattr(user.papel, "value", user.papel) != "admin" and not user.acessos:
        converter(db, user, acesso_usuario.garantir_perfis(db), [], com_grupos=False)

