"""Modelo de permissões.

Cada pessoa tem uma linha de acesso por planta (`AcessoUsuario`), e cada linha
aponta para um **perfil** (`PerfilAcesso`), que é um modelo pronto e editável:

  - niveis      : módulo -> 0 (sem acesso), 1 (ver), 2 (editar), 3 (excluir)
  - inventarios : quais inventários pode abrir ("ti", "impressora", "smartphone", "infra")
  - especiais   : o que não é por módulo (ações do agente, chaves de licença...)

A linha guarda só o que é diferente do perfil (`mudancas`). O nível maior
inclui os menores. O papel `admin` sempre tem acesso total.

Conta sem linha de acesso (criada por importação ou por versão anterior) usa
as permissões antigas: `papel` + `Usuario.permissoes`.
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
    "descarte": "Descarte de equipamentos",
    "software": "Licenças de software",
    "emprestimos": "Empréstimos e devoluções",
    "monitor": "Monitor de impressoras",
    "seguranca": "Segurança da conta",
    "contagens": "Contagens",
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
    "kanban": "Atividades da equipe",
    "auditoria": "Histórico de alterações",
    # O RH pede a devolução; a TI confere. Só estes dois veem quem está saindo.
    "rh": "Recursos Humanos",
    "desligamentos": "Desligamentos",
}

INVENTARIOS: dict[str, str] = {"ti": "Computadores", "impressora": "Impressoras", "smartphone": "Smartphones",
                               "infra": "Infraestrutura"}
# Estes só abrem para quem o administrador marcar em Usuários.
_SO_MARCADOS = {"infra"}
INVENTARIOS_PADRAO = tuple(i for i in INVENTARIOS if i not in _SO_MARCADOS)

ACOES: tuple[str, ...] = ("pode_escrever", "pode_excluir")

VER, EDITAR, EXCLUIR = 1, 2, 3

# O nível mais alto que cada módulo oferece. Só existe "Excluir" onde o
# sistema tem exclusão separada da edição; oferecer mais seria prometer uma
# permissão que não faz nada.
NIVEL_MAXIMO: dict[str, int] = {
    **dict.fromkeys(MODULOS, VER),
    **dict.fromkeys(("mapa", "movimentacoes", "scanner", "contagens", "emprestimos", "monitor", "impressao",
                     "contratos", "descarte", "kanban", "rh", "desligamentos"), EDITAR),
    **dict.fromkeys(("ativos", "produtos", "manutencoes", "software", "cadastros"), EXCLUIR),
}

# A ordem em que a tela de permissões mostra os módulos.
AREAS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Inventário", ("ativos", "produtos", "movimentacoes", "contagens", "scanner", "mapa")),
    ("Operação", ("manutencoes", "emprestimos", "desligamentos", "calendario", "descarte", "kanban")),
    ("Gestão", ("relatorios", "financeiro", "painel_gestor", "contratos", "software", "cadastros", "auditoria")),
    ("Impressoras", ("monitor", "impressao")),
    ("Geral", ("rh", "seguranca", "reporte")),
)

VER_CHAVE = "licencas.ver_chave"
VER_SENHA_EMAIL = "smartphones.ver_senha_email"
# A opção do perfil e o nome que o resto do sistema consulta.
_EXTRAS = {"ver_chave": VER_CHAVE, "ver_senha_email": VER_SENHA_EMAIL}
ESPECIAIS: dict[str, str] = {
    "acoes_agente": "Ações remotas do agente",
    "assistente": "Assistente do Nexus",
    "ver_chave": "Ver chaves de licença",
    "ver_senha_email": "Ver senhas de e-mail dos celulares",
    "so_departamento": "Só o próprio departamento",
    "dados_basicos": "Só dados básicos dos ativos",
}


def _padrao(niveis: dict[str, int], **especiais: bool) -> dict[str, Any]:
    return {"niveis": {m: min(niveis.get(m, 0), NIVEL_MAXIMO[m]) for m in MODULOS},
            "inventarios": list(INVENTARIOS_PADRAO),
            "especiais": {e: bool(especiais.get(e, e == "assistente")) for e in ESPECIAIS}}


_GERAL = {"seguranca": VER, "reporte": VER, "calendario": VER}
_TI = {**dict.fromkeys(MODULOS, EDITAR), "painel_gestor": 0, "cadastros": 0, "kanban": 0, "auditoria": 0, "rh": 0}
_OLHAR = ("ativos", "produtos", "movimentacoes", "contagens", "scanner", "mapa", "manutencoes", "emprestimos", "monitor")

# chave -> (nome, para que serve, papel equivalente, permissões)
PERFIS_PADRAO: dict[str, tuple[str, str, str, dict[str, Any]]] = {
    "ti": ("TI", "Técnico que trabalha na planta.", "ti", _padrao(_TI)),
    "ti_remoto": ("TI remoto", "Atende uma planta satélite à distância.", "ti",
                  _padrao({**_TI, "contagens": VER, "descarte": VER}, acoes_agente=True)),
    "consulta": ("Consulta", "Só precisa olhar.", "leitor",
                 _padrao({**_GERAL, **dict.fromkeys(_OLHAR, VER)}, so_departamento=True)),
    "auditor": ("Auditor", "Confere se está tudo certo.", "auditor",
                _padrao({**dict.fromkeys(MODULOS, VER), "painel_gestor": 0, "cadastros": 0, "kanban": 0, "impressao": 0,
                          "rh": 0, "desligamentos": 0})),
    "gestor": ("Gestor de área", "Responsável por um departamento.", "leitor",
               _padrao({"seguranca": VER, "reporte": VER, "painel_gestor": VER}, so_departamento=True)),
    "rh": ("Recursos Humanos", "Cuida de quem está saindo da empresa.", "leitor",
           _padrao({"rh": EDITAR, "seguranca": VER}, assistente=False)),
}
PERFIL_DO_PAPEL = {"ti": "ti", "leitor": "consulta", "auditor": "auditor"}


def normalizar(permissoes: dict[str, Any] | None) -> dict[str, Any]:
    """Permissões completas e dentro do que cada módulo oferece."""
    dados = permissoes or {}
    niveis, especiais = dados.get("niveis") or {}, dados.get("especiais") or {}
    return {
        "niveis": {m: max(0, min(int(niveis.get(m) or 0), NIVEL_MAXIMO[m])) for m in MODULOS},
        "inventarios": [i for i in INVENTARIOS if i in (dados.get("inventarios") or [])],
        "especiais": {e: bool(especiais.get(e)) for e in ESPECIAIS},
    }


def aplicar_mudancas(perfil: dict[str, Any], mudancas: dict[str, Any] | None) -> dict[str, Any]:
    base, extra = normalizar(perfil), mudancas or {}
    return normalizar({
        "niveis": {**base["niveis"], **(extra.get("niveis") or {})},
        "inventarios": extra["inventarios"] if extra.get("inventarios") is not None else base["inventarios"],
        "especiais": {**base["especiais"], **(extra.get("especiais") or {})},
    })


def diferencas(perfil: dict[str, Any], desejado: dict[str, Any]) -> dict[str, Any]:
    """Só o que `desejado` tem de diferente do perfil. Vazio = padrão do perfil."""
    base, alvo = normalizar(perfil), normalizar(desejado)
    saida: dict[str, Any] = {}
    for grupo in ("niveis", "especiais"):
        mudou = {k: v for k, v in alvo[grupo].items() if v != base[grupo][k]}
        if mudou:
            saida[grupo] = mudou
    if alvo["inventarios"] != base["inventarios"]:
        saida["inventarios"] = alvo["inventarios"]
    return saida


def como_efetivas(permissoes: dict[str, Any]) -> dict[str, Any]:
    """O formato que o restante do sistema (e a interface) consulta."""
    p = normalizar(permissoes)
    if p["especiais"]["dados_basicos"]:
        # Só estas duas telas sabem esconder valor e responsável.
        p["niveis"] = {m: n if m in ("ativos", "painel_gestor") else 0 for m, n in p["niveis"].items()}
        p["especiais"]["assistente"] = False
    maior = max(p["niveis"].values(), default=0)
    return {
        "niveis": p["niveis"], "inventarios": p["inventarios"],
        "modulos": [m for m in MODULOS if p["niveis"][m]],
        "pode_escrever": maior >= EDITAR, "pode_excluir": maior >= EXCLUIR,
        "pode_acoes_agente": p["especiais"]["acoes_agente"],
        "permissoes_extra": [nome for e, nome in _EXTRAS.items() if p["especiais"][e]],
        "so_departamento": p["especiais"]["so_departamento"],
        "dados_basicos": p["especiais"]["dados_basicos"],
        "assistente": p["especiais"]["assistente"],
    }


def _papel(usuario: Any) -> str:
    papel = getattr(usuario, "papel", None)
    return getattr(papel, "value", papel) or "leitor"


def permissoes_padrao(papel: str) -> dict[str, Any]:
    """Permissões antigas por papel, para conta sem linha de acesso nem customização."""
    todos_inv = list(INVENTARIOS_PADRAO)
    if papel == "admin":
        return {"inventarios": list(INVENTARIOS), "modulos": list(MODULOS), "pode_escrever": True, "pode_excluir": True}
    if papel == "ti":
        return {
            "inventarios": todos_inv,
            "modulos": ["ativos", "mapa", "produtos", "movimentacoes", "manutencoes", "scanner", "contagens", "contratos", "descarte", "software", "financeiro", "emprestimos", "monitor", "seguranca", "relatorios", "impressao", "calendario", "reporte", "desligamentos"],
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


def permissoes_antigas(usuario: Any) -> dict[str, Any]:
    """Permissões da conta que ainda não tem linha de acesso (papel + `permissoes`)."""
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
    nivel = VER
    if efetivas["pode_escrever"]:
        nivel = EXCLUIR if efetivas["pode_excluir"] else EDITAR
    efetivas["niveis"] = {m: min(nivel, NIVEL_MAXIMO[m]) if m in efetivas["modulos"] else 0 for m in MODULOS}
    # O quadro sempre foi de quem tem o módulo; o mapa, só da equipe de TI.
    if efetivas["niveis"]["kanban"]:
        efetivas["niveis"]["kanban"] = EDITAR
    if papel not in ("admin", "ti"):
        efetivas["niveis"]["mapa"] = min(efetivas["niveis"]["mapa"], VER)
    efetivas["so_departamento"] = papel == "leitor"
    efetivas["dados_basicos"] = False
    efetivas["assistente"] = getattr(usuario, "chat_ia_ativo", True) is not False
    return efetivas


def permissoes_efetivas(usuario: Any) -> dict[str, Any]:
    """O que a conta pode fazer na planta em uso (ou na principal, fora de uma requisição)."""
    escopo = getattr(usuario, "_permissoes_acesso", None)
    if escopo is not None:
        return escopo
    if _papel(usuario) != "admin":
        linhas = getattr(usuario, "acessos", None) or []
        if linhas:
            principal = getattr(usuario, "planta_id", None)
            linha = next((x for x in linhas if x.planta_id == principal), linhas[0])
            return como_efetivas(aplicar_mudancas(linha.perfil.permissoes, linha.mudancas))
    return permissoes_antigas(usuario)


def pode_modulo(usuario: Any, modulo: str) -> bool:
    return modulo in (permissoes_efetivas(usuario).get("modulos") or [])


def pode_nivel(usuario: Any, modulo: str, nivel: int) -> bool:
    """Para conferir um módulo diferente do da rota em uso."""
    return _papel(usuario) == "admin" or permissoes_efetivas(usuario)["niveis"].get(modulo, 0) >= nivel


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


def pode_ver_senha_email(usuario: Any) -> bool:
    return eh_admin(usuario) or (
        VER_SENHA_EMAIL in permissoes_efetivas(usuario)["permissoes_extra"] and not so_dados_basicos(usuario))


def eh_admin(usuario: Any) -> bool:
    return _papel(usuario) == "admin"


def acessa_todas_as_plantas(usuario: Any) -> bool:
    """Administrador, ou conta cadastrada com "Acesso a TODAS as plantas".

    No cadastro, a planta vazia significa acesso a todas, para qualquer
    perfil. A conta escolhe a planta pelo seletor do topo (ou a visão
    consolidada) e continua limitada às permissões do próprio perfil.
    """
    return eh_admin(usuario) or getattr(usuario, "planta_id", None) is None


def planta_em_uso(usuario: Any) -> int | None:
    """A planta da requisição. Quem atende mais de uma escolhe no topo da tela.

    Fora de uma requisição, é a planta principal do cadastro.
    """
    return getattr(usuario, "_planta_acesso", getattr(usuario, "planta_id", None))


def so_dados_basicos(usuario: Any) -> bool:
    return not eh_admin(usuario) and bool(permissoes_efetivas(usuario).get("dados_basicos"))


def email_da_conta_root(email: str | None) -> bool:
    return bool(email and email.strip().casefold() == settings.seed_admin_email.strip().casefold())


def eh_conta_root(usuario: Any) -> bool:
    return eh_admin(usuario) and getattr(usuario, "origem", None) == "local" and email_da_conta_root(usuario.email)
