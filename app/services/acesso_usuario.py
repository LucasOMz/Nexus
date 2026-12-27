"""O acesso de cada pessoa: perfis, plantas e a aplicação em cada requisição."""
from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.permissoes import (
    EDITAR,
    EXCLUIR,
    PERFIS_PADRAO,
    aplicar_mudancas,
    como_efetivas,
    diferencas,
    normalizar,
    permissoes_antigas,
    permissoes_efetivas,
)
from app.models.acesso import AcessoUsuario, PerfilAcesso
from app.models.core import Planta, Usuario

# Prefixo da rota -> módulos que decidem se ela pode gravar e excluir. Vale o
# maior nível entre eles. O primeiro que casar vence: o específico vem antes.
_MODULOS_DA_ROTA: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = tuple(
    (re.compile(padrao), modulos) for padrao, modulos in (
        (r"/ativos/\{ativo_id\}/(emprestimo|devolucao)$", ("ativos", "emprestimos")),
        (r"/(ativos|smartphones|linhas|infraestrutura|qrcode|acoes-agente|admin/agentes)(/|$)", ("ativos",)),
        (r"/(zerados|scanner)(/|$)", ("scanner",)),
        (r"/(print|admin/dispositivos|admin/etiquetas)(/|$)", ("ativos", "scanner", "impressao")),
        (r"/(movimentacoes|transferencias)(/|$)", ("movimentacoes",)),
        (r"/(softwares|licencas|atribuicoes|conformidade|conformidade\.csv|software)(/|$)", ("software",)),
        (r"/(departamentos|localizacoes|fornecedores|categorias|cadastros|campos-extras)(/|$)", ("cadastros",)),
        (r"/mapas(/|$)", ("mapa",)),
        (r"/monitor(/|$)", ("monitor",)),
        *((rf"/{m}(/|$)", (m,)) for m in (
            "produtos", "contagens", "manutencoes", "emprestimos", "kanban", "contratos", "descarte",
            "relatorios", "financeiro", "calendario", "rh", "desligamentos")),
    )
)
_AVISOS_EMAIL = {"emprestimo": "emprestimos", "transferencia": "movimentacoes", "contrato": "contratos",
                 "impressora": "ativos"}

# Rotas da própria conta: funcionam em qualquer planta e com qualquer perfil.
_NEUTRAS = {"/auth/me", "/auth/refresh", "/auth/logout", "/auth/atividade", "/auth/politica-sessao",
            "/auth/preferencias", "/auth/tour-inicial", "/acessos/me", "/plantas/opcoes", "/plantas/minhas"}
# Com "só dados básicos", a pessoa abre a lista, a ficha e o painel do gestor.
# As demais rotas trazem valor, responsável, termos e histórico.
_DADOS_BASICOS = {("GET", "/ativos"), ("GET", "/ativos/{ativo_id}"), ("PUT", "/ativos/{ativo_id}"),
                  ("GET", "/painel-gestor"), ("GET", "/painel-gestor/opcoes"),
                  ("GET", "/painel-gestor/itens/{secao}"), ("GET", "/painel-gestor/exportar/{secao}"),
                  ("GET", "/painel-gestor/visoes"), ("POST", "/painel-gestor/visoes"),
                  ("DELETE", "/painel-gestor/visoes/{visao_id}")}


def modulos_da_rota(rota: str, caminho: str = "") -> tuple[str, ...]:
    if rota.startswith("/avisos-email/{tipo}"):
        tipo = caminho.partition("/avisos-email/")[2].partition("/")[0]
        return (_AVISOS_EMAIL[tipo],) if tipo in _AVISOS_EMAIL else ()
    return next((modulos for padrao, modulos in _MODULOS_DA_ROTA if padrao.match(rota)), ())


def aplicar_fora_da_requisicao(db: Session, user: Usuario, planta_id: int | None) -> bool:
    """As permissões da pessoa numa planta, sem o pedido dela. `False`: ela não tem mais esse acesso."""
    if user.papel == "admin":
        return True
    linhas = carregar(db, user.id)
    if not linhas:
        user._permissoes_acesso = permissoes_antigas(user)
        return not user._permissoes_acesso.get("dados_basicos") and (user.planta_id is None or user.planta_id == planta_id)
    linha = next((x for x in linhas if x.planta_id in (None, planta_id)), None)
    if linha is None:
        return False
    user._permissoes_acesso = efetivas_da_linha(linha)
    user._planta_acesso = planta_id
    return not user._permissoes_acesso["dados_basicos"]


def chat_permitido(user: Usuario) -> bool:
    return user.chat_ia_ativo and (user.papel == "admin" or permissoes_efetivas(user)["assistente"])


def carregar(db: Session, usuario_id: int) -> list[AcessoUsuario]:
    return list(db.scalars(select(AcessoUsuario).where(AcessoUsuario.usuario_id == usuario_id)
                           .order_by(AcessoUsuario.id)))


def efetivas_da_linha(linha: AcessoUsuario) -> dict[str, Any]:
    return como_efetivas(aplicar_mudancas(linha.perfil.permissoes, linha.mudancas))


def _escolher_linha(linhas: list[AcessoUsuario], user: Usuario, request: Request) -> AcessoUsuario:
    if len(linhas) == 1:
        return linhas[0]
    bruto = (request.headers.get("X-Planta-Id") or "").strip()
    if bruto.isascii() and bruto.isdigit() and len(bruto) <= 10:
        linha = next((x for x in linhas if x.planta_id == int(bruto)), None)
        if linha is None:
            raise HTTPException(403, "Você não tem acesso a esta planta.")
        return linha
    return next((x for x in linhas if x.planta_id == user.planta_id), linhas[0])


def aplicar_requisicao(db: Session, user: Usuario, request: Request) -> None:
    """Define a planta e as permissões que valem nesta requisição."""
    if user.papel == "admin":
        return
    caminho = request.url.path.removeprefix("/api/v1")
    rota = getattr(request.scope.get("route"), "path", request.url.path).removeprefix("/api/v1")
    linhas = carregar(db, user.id)
    if not linhas:
        user._permissoes_acesso = permissoes_antigas(user)
        return

    linha = _escolher_linha(linhas, user, request)
    if linha.planta_id is not None:
        user._planta_acesso = linha.planta_id
    efetivas = efetivas_da_linha(linha)
    user._permissoes_acesso = efetivas
    if rota in _NEUTRAS:
        return
    if efetivas["dados_basicos"] and (request.method, rota) not in _DADOS_BASICOS:
        raise HTTPException(403, "Seu acesso nesta planta mostra só os dados básicos dos ativos.")

    # "Editar" e "Excluir" são por módulo: o que vale aqui é o nível do módulo
    # desta rota, e não o de outro que a pessoa também acesse.
    modulos = modulos_da_rota(rota, caminho)
    if modulos:
        nivel = max(efetivas["niveis"][m] for m in modulos)
        efetivas.update(pode_escrever=nivel >= EDITAR, pode_excluir=nivel >= EXCLUIR)
        # O quadro não exige escrita rota a rota, porque era tudo ou nada.
        if modulos == ("kanban",) and request.method != "GET" and nivel < EDITAR:
            raise HTTPException(403, "Seu usuário não tem permissão para criar/editar")


# ---------------------------------------------------------------------------
# Perfis
# ---------------------------------------------------------------------------
def garantir_perfis(db: Session) -> dict[str, PerfilAcesso]:
    """Cria os perfis que nascem com o sistema. Os que existem não são tocados.

    A exceção é o módulo que ainda não existia quando o perfil foi gravado:
    ele entra com o nível de fábrica.
    """
    atuais = {p.chave: p for p in db.scalars(select(PerfilAcesso).where(PerfilAcesso.chave.is_not(None)))}
    for chave, (nome, descricao, _, permissoes) in PERFIS_PADRAO.items():
        if chave in atuais:
            guardadas = atuais[chave].permissoes or {}
            niveis = guardadas.get("niveis") or {}
            novos = {m: n for m, n in permissoes["niveis"].items() if m not in niveis}
            if novos:
                atuais[chave].permissoes = {**guardadas, "niveis": {**niveis, **novos}}
            continue
        perfil = PerfilAcesso(chave=chave, nome=nome, descricao=descricao, permissoes=permissoes)
        try:
            with db.begin_nested():
                db.add(perfil)
        except IntegrityError:  # outro processo criou no mesmo instante
            perfil = db.scalars(select(PerfilAcesso).where(PerfilAcesso.chave == chave)).one()
        atuais[chave] = perfil
    return atuais


def perfis_ativos(db: Session) -> list[PerfilAcesso]:
    garantir_perfis(db)
    ordem = list(PERFIS_PADRAO)
    perfis = db.scalars(select(PerfilAcesso).where(PerfilAcesso.deleted_at.is_(None))).all()
    return sorted(perfis, key=lambda p: (ordem.index(p.chave) if p.chave in ordem else len(ordem), p.nome.casefold(), p.id))


def papel_equivalente(perfil: PerfilAcesso) -> str:
    """O `papel` antigo mais próximo, para relatórios e integrações que ainda o leem."""
    if perfil.chave in PERFIS_PADRAO:
        return PERFIS_PADRAO[perfil.chave][2]
    return "ti" if max(normalizar(perfil.permissoes)["niveis"].values()) >= EDITAR else "leitor"


# ---------------------------------------------------------------------------
# Acesso da pessoa
# ---------------------------------------------------------------------------
def gravar(db: Session, user: Usuario, itens: list[dict[str, Any]]) -> None:
    """Troca as linhas de acesso da pessoa. A primeira é a planta principal.

    Cada item: ``{"planta_id": int | None, "perfil": PerfilAcesso, "mudancas": dict}``.
    """
    atuais = {x.planta_id: x for x in user.acessos}
    novas = []
    for item in itens:
        linha = atuais.get(item["planta_id"]) or AcessoUsuario(planta_id=item["planta_id"])
        linha.perfil = item["perfil"]
        linha.mudancas = diferencas(item["perfil"].permissoes,
                                    aplicar_mudancas(item["perfil"].permissoes, item["mudancas"]))
        novas.append(linha)
    user.acessos = novas
    if not itens:
        return
    principal = itens[0]
    user.planta_id = principal["planta_id"]
    user.papel = papel_equivalente(principal["perfil"])
    user.permissoes = None
    user.chat_ia_ativo = any(
        aplicar_mudancas(i["perfil"].permissoes, i["mudancas"])["especiais"]["assistente"] for i in itens)


def validar(db: Session, acessos: list[Any], user: Usuario | None = None) -> list[dict[str, Any]]:
    """Confere plantas e perfis pedidos na tela e devolve no formato de `gravar`."""
    plantas = [a.planta_id for a in acessos]
    if not plantas:
        raise HTTPException(422, "Escolha pelo menos uma planta e um perfil.")
    if len(set(plantas)) != len(plantas):
        raise HTTPException(422, "A mesma planta aparece mais de uma vez.")
    if None in plantas and len(plantas) > 1:
        raise HTTPException(422, "Quem acessa todas as plantas não precisa de outra linha.")
    pedidas = {p for p in plantas if p is not None}
    # Planta desativada depois continua na conta: recusar impediria salvar o resto.
    ja_tinha = {x.planta_id for x in user.acessos} if user is not None else set()
    ativas = set(db.scalars(select(Planta.id).where(Planta.id.in_(pedidas), Planta.ativa.is_(True),
                                                   Planta.deleted_at.is_(None))))
    if pedidas - ativas - ja_tinha:
        raise HTTPException(422, "Escolha uma planta ativa.")
    ids = {a.perfil_id for a in acessos}
    perfis = {p.id: p for p in db.scalars(select(PerfilAcesso).where(PerfilAcesso.id.in_(ids),
                                                                     PerfilAcesso.deleted_at.is_(None)))}
    if ids - perfis.keys():
        raise HTTPException(422, "Escolha um perfil de acesso ativo.")
    itens = [{"planta_id": a.planta_id, "perfil": perfis[a.perfil_id],
              "mudancas": a.mudancas.model_dump(exclude_none=True)} for a in acessos]
    if any(i["planta_id"] is None and aplicar_mudancas(i["perfil"].permissoes, i["mudancas"])["niveis"]["rh"] for i in itens):
        raise HTTPException(422, "Recursos Humanos precisa de uma planta: a pessoa só vê quem é da planta dela.")
    return itens


def resumo(user: Usuario) -> list[dict[str, Any]]:
    """As linhas da pessoa, a principal primeiro."""
    linhas = sorted(user.acessos, key=lambda x: (x.planta_id != user.planta_id, x.id or 0))
    return [{"planta_id": x.planta_id, "perfil_id": x.perfil_id, "perfil": x.perfil.nome,
             "mudancas": x.mudancas or {}} for x in linhas]

