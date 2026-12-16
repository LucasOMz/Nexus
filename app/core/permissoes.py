"""Modelo de permissões por usuário.

Cada usuário tem um conjunto de permissões:
  - inventarios : quais inventários pode abrir ("ti", "impressora")
  - modulos     : quais telas/módulos pode acessar
  - pode_escrever : criar/editar registros
  - pode_excluir  : excluir (soft delete) registros

Se `Usuario.permissoes` for NULL, as permissões são derivadas do `papel`
(compatibilidade). O papel `admin` sempre tem acesso total.
"""
from __future__ import annotations

from typing import Any

from app.config import settings

# Módulos disponíveis no sistema (chave -> rótulo exibido no admin).
# O antigo "dashboard" foi incorporado a "relatorios".
MODULOS: dict[str, str] = {
    "ativos": "Ativos",
    "mapa": "Mapa 3D",
    "produtos": "Consumíveis",
    "movimentacoes": "Movimentações",
    "manutencoes": "Manutenções",
    "scanner": "Leitura (Scanner)",
    "financeiro": "Painel financeiro",
    "contratos": "Contratos de locação",
    "descarte": "Certificado de descarte",
    "software": "Licencas de software",
    "emprestimos": "Empréstimos e devoluções",
    "monitor": "Monitor de impressoras",
    "seguranca": "Segurança da conta",
    "contagens": "Inventário cíclico (contagem)",
    "relatorios": "Relatórios",
    "painel_gestor": "Painel do gestor",
    "cadastros": "Cadastros",
    # Canal de reporte de erro (temporario, para todos os perfis).
    "reporte": "Reporte de Erro",
    # Gestão da impressora da própria planta (perfil TI e administrador).
    "impressao": "Impressão (minha planta)",
    # Agenda de empréstimos e devoluções.
    "calendario": "Calendário de empréstimos",
    # Quadro de tarefas em colunas. Liberado por usuário, como as demais
    # telas — quem não tem o módulo não vê o ícone nem acessa a rota.
    "kanban": "Kanban de atividades",
}

INVENTARIOS: dict[str, str] = {"ti": "Inventário de TI", "impressora": "Inventário de Impressoras"}

ACOES: tuple[str, ...] = ("pode_escrever", "pode_excluir")


def _papel(usuario: Any) -> str:
    papel = getattr(usuario, "papel", None)
    return getattr(papel, "value", papel) or "leitor"


def permissoes_padrao(papel: str) -> dict[str, Any]:
    """Permissões padrão por papel (usadas quando não há customização)."""
    todos_inv = list(INVENTARIOS)
    if papel == "admin":
        return {"inventarios": todos_inv, "modulos": list(MODULOS), "pode_escrever": True, "pode_excluir": True}
    if papel == "ti":
        return {
            "inventarios": todos_inv,
            "modulos": ["ativos", "mapa", "produtos", "movimentacoes", "manutencoes", "scanner", "contagens", "contratos", "descarte", "software", "financeiro", "emprestimos", "monitor", "seguranca", "relatorios", "impressao", "calendario", "reporte"],
            "pode_escrever": True,
            "pode_excluir": False,
        }
    if papel == "auditor":
        return {
            "inventarios": todos_inv,
            "modulos": ["ativos", "mapa", "produtos", "movimentacoes", "manutencoes", "contagens", "contratos", "descarte", "software", "financeiro", "emprestimos", "monitor", "seguranca", "relatorios", "calendario", "reporte"],
            "pode_escrever": False,
            "pode_excluir": False,
        }
    # leitor — o calendário é visível para TODOS (cada um vê a sua planta).
    return {
        "inventarios": todos_inv,
        "modulos": ["ativos", "mapa", "produtos", "movimentacoes", "manutencoes", "scanner", "contagens", "contratos", "descarte", "software", "financeiro", "emprestimos", "monitor", "seguranca", "calendario", "reporte"],
        "pode_escrever": False,
        "pode_excluir": False,
    }


def permissoes_efetivas(usuario: Any) -> dict[str, Any]:
    """Combina o padrão do papel com as customizações do usuário."""
    escopo = getattr(usuario, "_permissoes_acesso", None)
    if escopo is not None:
        return escopo
    papel = _papel(usuario)
    base = permissoes_padrao(papel)
    custom = getattr(usuario, "permissoes", None) or {}
    efetivas = dict(base)
    for chave in ("inventarios", "modulos"):
        if custom.get(chave) is not None:
            efetivas[chave] = list(custom[chave])
    for chave in ACOES:
        if custom.get(chave) is not None:
            efetivas[chave] = bool(custom[chave])

    # Extras não são booleanas nem por módulo: passam como lista, e o padrão
    # do papel não concede nenhuma. Sem esta linha, o valor gravado no
    # usuário ficaria invisível para quem consulta `permissoes_efetivas`.
    efetivas["permissoes_extra"] = list(custom.get("permissoes_extra") or [])
    acesso_agente = custom.get("pode_acoes_agente")
    efetivas["pode_acoes_agente"] = papel == "admin" if acesso_agente is None else acesso_agente is True

    # Admin nunca perde acesso.
    if papel == "admin":
        efetivas.update(
            inventarios=list(INVENTARIOS), modulos=list(MODULOS), pode_escrever=True, pode_excluir=True
        )
    return efetivas


def pode_modulo(usuario: Any, modulo: str) -> bool:
    return modulo in (permissoes_efetivas(usuario).get("modulos") or [])


def pode_acao(usuario: Any, acao: str) -> bool:
    if acao not in ACOES:
        return False
    if _papel(usuario) == "admin":
        return True
    return bool(permissoes_efetivas(usuario).get(acao))


def pode_inventario(usuario: Any, dominio: str) -> bool:
    if _papel(usuario) == "admin":
        return True
    return dominio in (permissoes_efetivas(usuario).get("inventarios") or [])


def eh_admin(usuario: Any) -> bool:
    return _papel(usuario) == "admin"


def acessa_todas_as_plantas(usuario: Any) -> bool:
    """Administrador, ou conta cadastrada com "Acesso a TODAS as plantas".

    No cadastro, a planta vazia significa acesso a todas, para qualquer
    perfil. A conta escolhe a planta pelo seletor do topo (ou a visão
    consolidada) e continua limitada às permissões do próprio perfil.
    """
    return eh_admin(usuario) or getattr(usuario, "planta_id", None) is None


def email_da_conta_root(email: str | None) -> bool:
    return bool(email and email.strip().casefold() == settings.seed_admin_email.strip().casefold())


def eh_conta_root(usuario: Any) -> bool:
    return eh_admin(usuario) and getattr(usuario, "origem", None) == "local" and email_da_conta_root(usuario.email)
