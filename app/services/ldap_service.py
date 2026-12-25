"""Autenticação via LDAP / Active Directory.

Fluxo (o recomendado para AD):

1. Bind com a **conta de serviço** (somente leitura).
2. Busca o usuário na Base DN usando `ldap_filtro_usuario`.
3. Valida a senha com um bind no DN do usuário, reutilizando a conexão.
4. A consulta de grupos fica disponível para diagnóstico na Administração.

A senha do usuário nunca é armazenada em lugar nenhum.
"""
from __future__ import annotations

import logging
import re
import ssl
import uuid
from dataclasses import dataclass, field
from time import monotonic

from ldap3 import NONE, SUBTREE, Connection, Server, Tls
from ldap3.core.exceptions import LDAPException
from ldap3.utils.conv import escape_filter_chars
from ldap3.utils.dn import parse_dn

from app.config import settings
from app.core.cripto import decifrar
from app.models.core import ConfiguracaoSistema

# Regra de correspondência do AD para grupos aninhados (LDAP_MATCHING_RULE_IN_CHAIN).
_MATCHING_RULE_CHAIN = "1.2.840.113556.1.4.1941"
log = logging.getLogger(__name__)


@dataclass
class ResultadoLDAP:
    """Resultado de uma tentativa de autenticação LDAP."""

    ok: bool
    mensagem: str
    dn: str | None = None
    email: str | None = None
    nome: str | None = None
    login: str | None = None
    grupos: list[str] = field(default_factory=list)
    no_grupo_acesso: bool = False
    admin: bool = False
    # Por que falhou. "senha" e "nao_encontrado" são respostas do diretório;
    # "indisponivel" é problema de comunicação (servidor, rede, conta de
    # serviço) e NÃO pode virar "senha inválida" para quem está entrando.
    motivo: str = ""


# Códigos que o AD devolve junto do erro 49 (invalidCredentials), no texto
# "data 52e". Só 52e é senha errada; os demais são o estado da conta.
_SUBCODIGOS_AD = {
    "52e": "senha",
    "525": "nao_encontrado",
    "775": "bloqueada",
    "533": "desativada",
    "701": "expirada",
    "532": "senha_expirada",
    "773": "trocar_senha",
    "530": "horario",
    "531": "estacao",
}
# Tentativas quando o problema é de comunicação: o domínio costuma ter mais
# de um controlador, e a próxima conexão pode cair em outro.
TENTATIVAS = 2


def _motivo_do_bind(conn: Connection) -> str:
    """Traduz a recusa do bind do usuário no motivo real."""
    resultado = getattr(conn, "result", None) or {}
    if resultado.get("result") != 49:
        # Ocupado, indisponível, referral, timeout... não é a senha.
        return "indisponivel"
    m = re.search(r"data ([0-9a-f]{3})", str(resultado.get("message") or ""), re.I)
    return _SUBCODIGOS_AD.get(m.group(1).lower(), "senha") if m else "senha"


def _normalizar(valor: str | None) -> str:
    return (valor or "").strip().lower()


def validar_transporte_ldap(
    servidor: str | None, tls: bool, permitir_sem_tls: bool, ignorar_certificado: bool,
) -> None:
    if ignorar_certificado:
        raise LDAPException("O LDAPS exige a validação do certificado.")
    if not tls and not permitir_sem_tls:
        raise LDAPException("Selecione e salve a opção LDAP sem TLS para usar uma conexão sem criptografia.")
    if servidor and "://" in servidor:
        esquema = "ldaps" if tls else "ldap"
        if not servidor.strip().lower().startswith(f"{esquema}://"):
            raise LDAPException(f"Informe o nome DNS do servidor ou use {esquema}:// para o modo selecionado.")


def _server(cfg: ConfiguracaoSistema) -> Server:
    validar_transporte_ldap(
        cfg.ldap_servidor, cfg.ldap_tls, cfg.ldap_permitir_sem_tls, cfg.ldap_ignorar_certificado,
    )
    tls = Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=settings.ldap_ca_file or None) if cfg.ldap_tls else None
    return Server(
        cfg.ldap_servidor,
        port=cfg.ldap_porta,
        use_ssl=cfg.ldap_tls,
        tls=tls,
        get_info=NONE,
        connect_timeout=8,
    )


def _conectar(cfg: ConfiguracaoSistema) -> Connection:
    """Abre conexão e faz bind com a conta de serviço."""
    conn = Connection(
        _server(cfg),
        user=cfg.ldap_bind_dn,
        password=decifrar(cfg.ldap_bind_senha),
        auto_bind=False,
        auto_referrals=False,
        receive_timeout=15,
    )
    return conn


def _descricao_erro(conn: Connection) -> str:
    resultado = getattr(conn, "result", None) or {}
    return resultado.get("message") or resultado.get("description") or "falha na conexão LDAP"


def testar_conexao(cfg: ConfiguracaoSistema) -> tuple[bool, str]:
    """Testa servidor + conta de serviço. Não valida senha de usuário."""
    if not cfg.ldap_servidor or not cfg.ldap_bind_dn:
        return False, "Informe o servidor e a conta de serviço."
    conn = None
    try:
        conn = _conectar(cfg)
        if not conn.bind():
            return False, f"Falha ao autenticar a conta de serviço: {_descricao_erro(conn)}"

        detalhe = ""
        if cfg.ldap_base_dn:
            if conn.search(cfg.ldap_base_dn, "(objectClass=*)", search_scope=SUBTREE, size_limit=1, attributes=[]):
                detalhe = " Base DN acessível."
            else:
                return False, f"Base DN inacessível: {_descricao_erro(conn)}"

        if cfg.ldap_grupo_acesso:
            dn_grupo = _resolver_dn_grupo(conn, cfg, cfg.ldap_grupo_acesso)
            if dn_grupo:
                detalhe += f" Grupo '{cfg.ldap_grupo_acesso}' encontrado."
            else:
                return False, f"Grupo de acesso '{cfg.ldap_grupo_acesso}' não encontrado na Base DN."

        return True, f"Conectado em {cfg.ldap_servidor}:{cfg.ldap_porta}.{detalhe}"
    except LDAPException as exc:
        return False, f"Erro de LDAP: {exc}"
    except OSError as exc:
        return False, f"Não foi possível conectar em {cfg.ldap_servidor}:{cfg.ldap_porta} ({exc})"
    finally:
        if conn is not None:
            try:
                conn.unbind()
            except Exception:  # noqa: BLE001 - encerramento best-effort
                pass


def _atributo(entrada, nome: str):
    try:
        valor = entrada[nome].value
    except (KeyError, LDAPException):
        return None
    if isinstance(valor, list):
        return valor[0] if valor else None
    return valor


def _atributo_lista(entrada, nome: str) -> list[str]:
    try:
        valor = entrada[nome].value
    except (KeyError, LDAPException):
        return []
    if valor is None:
        return []
    if isinstance(valor, list):
        return [str(v) for v in valor]
    return [str(valor)]


def _resolver_dn_grupo(conn: Connection, cfg: ConfiguracaoSistema, grupo: str) -> str | None:
    """Aceita tanto o DN completo quanto só o nome (CN) do grupo."""
    if "=" in grupo and "," in grupo:
        return grupo  # já parece um DN
    filtro = f"(&(objectClass=group)(cn={grupo}))"
    base = cfg.ldap_base_dn or ""
    if conn.search(base, filtro, search_scope=SUBTREE, attributes=["distinguishedName"], size_limit=1):
        if conn.entries:
            return str(conn.entries[0].entry_dn)
    return None


def _grupos_do_usuario(conn: Connection, cfg: ConfiguracaoSistema, entrada, dn_usuario: str) -> list[str]:
    """Grupos do usuário: `memberOf` (direto) + grupos aninhados, se habilitado."""
    grupos = set(_atributo_lista(entrada, "memberOf"))

    if cfg.ldap_grupos_aninhados and cfg.ldap_base_dn:
        # Busca todos os grupos que contêm o usuário, inclusive por herança.
        filtro = f"(&(objectClass=group)(member:{_MATCHING_RULE_CHAIN}:={dn_usuario}))"
        try:
            if conn.search(cfg.ldap_base_dn, filtro, search_scope=SUBTREE, attributes=["distinguishedName"]):
                grupos.update(str(e.entry_dn) for e in conn.entries)
        except LDAPException:
            # Servidor sem suporte à regra do AD (ex.: OpenLDAP) — segue com memberOf.
            pass
    return sorted(grupos)


def _grupo_confere(grupos: list[str], alvo: str) -> bool:
    """Compara por DN ou pelo CN/nome curto."""
    alvo_norm = _normalizar(alvo)
    for dn in grupos:
        if _normalizar(dn) == alvo_norm:
            return True
        # Compara também o CN (primeiro componente do DN).
        primeiro = dn.split(",")[0]
        if "=" in primeiro and _normalizar(primeiro.split("=", 1)[1]) == alvo_norm:
            return True
    return False


def autenticar(
    cfg: ConfiguracaoSistema, usuario: str, senha: str, *,
    email_alternativo: str | None = None, consultar_grupos: bool = False,
) -> ResultadoLDAP:
    """Autentica um usuário no AD e, quando solicitado, lista seus grupos.

    Uma falha de comunicação é repetida antes de desistir: com mais de um
    controlador de domínio, a primeira conexão pode cair num que não responde
    e a seguinte, num que responde. Antes, essa falha virava "senha inválida"
    e a pessoa entrava "do nada" na terceira tentativa, com a mesma senha.
    """
    resultado = ResultadoLDAP(False, "")
    for tentativa in range(1, TENTATIVAS + 1):
        resultado = _autenticar_uma_vez(
            cfg, usuario, senha, email_alternativo=email_alternativo, consultar_grupos=consultar_grupos,
        )
        if resultado.ok or resultado.motivo != "indisponivel":
            break
        log.warning("AD sem resposta válida (tentativa %d de %d): %s", tentativa, TENTATIVAS, resultado.mensagem)
    return resultado


def _autenticar_uma_vez(
    cfg: ConfiguracaoSistema, usuario: str, senha: str, *,
    email_alternativo: str | None = None, consultar_grupos: bool = False,
) -> ResultadoLDAP:
    if not cfg.ldap_ativo:
        return ResultadoLDAP(False, "Autenticação LDAP está desativada.")
    if not cfg.ldap_servidor or not cfg.ldap_base_dn:
        return ResultadoLDAP(False, "Servidor/Base DN do LDAP não configurados.")
    if not usuario or not senha:
        return ResultadoLDAP(False, "Informe usuário e senha.")

    conn = None
    inicio = monotonic()
    conta_de_servico = busca = None
    try:
        conn = _conectar(cfg)
        if not conn.bind():
            return ResultadoLDAP(False, f"Falha na conta de serviço: {_descricao_erro(conn)}", motivo="indisponivel")
        conta_de_servico = monotonic()

        # 1) Localiza o usuário.
        atributos = ["distinguishedName", "sAMAccountName", "userPrincipalName", "mail", "displayName", "cn"]
        if consultar_grupos:
            atributos.append("memberOf")

        def buscar(identificador: str) -> list:
            filtro = cfg.ldap_filtro_usuario.replace("{usuario}", escape_filter_chars(identificador))
            ok = conn.search(cfg.ldap_base_dn, filtro, search_scope=SUBTREE, attributes=atributos, size_limit=2)
            codigo = conn.result.get("result") if isinstance(conn.result, dict) else None
            if not ok and isinstance(codigo, int) and codigo not in (0, 4, 32):
                # 32 = nada encontrado, 4 = mais de um. Qualquer outro código é o servidor
                # falhando na busca — não "usuário inexistente".
                raise LDAPException(f"busca recusada: {_descricao_erro(conn)}")
            return conn.entries if ok else []

        entradas = buscar(usuario)
        if not entradas and email_alternativo and _normalizar(email_alternativo) != _normalizar(usuario):
            # Filtros de UPN podem localizar a conta pelo e-mail. Confirme o
            # vínculo antes de usar o DN do resultado para validar a senha.
            entradas = [
                e for e in buscar(email_alternativo)
                if _normalizar(usuario) in {
                    _normalizar(_atributo(e, "sAMAccountName")),
                    _normalizar(_atributo(e, "userPrincipalName")),
                }
            ]
        if len(entradas) != 1:
            return ResultadoLDAP(False, "Usuário não encontrado no diretório.", motivo="nao_encontrado")

        entrada = entradas[0]
        dn_usuario = str(entrada.entry_dn)
        login = _atributo(entrada, "sAMAccountName") or usuario
        nome = _atributo(entrada, "displayName") or _atributo(entrada, "cn") or login
        email = _atributo(entrada, "mail") or _atributo(entrada, "userPrincipalName") or f"{login}@local"

        # Se o administrador pediu o diagnóstico, consulta os grupos com a conta de leitura.
        grupos = _grupos_do_usuario(conn, cfg, entrada, dn_usuario) if consultar_grupos else []
        busca = monotonic()
        if not conn.rebind(user=dn_usuario, password=senha, read_server_info=False):
            motivo = _motivo_do_bind(conn)
            return ResultadoLDAP(False, f"Bind do usuário recusado ({motivo}): {_descricao_erro(conn)}", motivo=motivo)

        # 4) O AD só confirma QUEM é a pessoa. Quem pode entrar, e com qual
        #    perfil, é decidido no cadastro do sistema — não por grupo do AD.
        return ResultadoLDAP(
            True, "Autenticado.", dn=dn_usuario, email=email, nome=nome, login=login,
            grupos=grupos, no_grupo_acesso=True, admin=False,
        )
    except LDAPException as exc:
        return ResultadoLDAP(False, f"Erro de LDAP: {exc}", motivo="indisponivel")
    except OSError as exc:
        return ResultadoLDAP(False, f"Não foi possível conectar ao servidor LDAP ({exc})", motivo="indisponivel")
    finally:
        fim = monotonic()
        if fim - inicio >= 2:
            log.warning(
                "Autenticação LDAP lenta. Conexão e bind da conta de serviço: %.2fs, "
                "busca no diretório: %.2fs, bind do usuário: %.2fs.",
                (conta_de_servico or fim) - inicio,
                (busca or fim) - conta_de_servico if conta_de_servico is not None else 0,
                fim - busca if busca is not None else 0,
            )
        if conn is not None:
            try:
                conn.unbind()
            except Exception:  # noqa: BLE001
                pass


def buscar_usuario(cfg: ConfiguracaoSistema, login: str) -> tuple[bool, str, dict]:
    """Consulta os dados de uma pessoa no AD, **sem validar senha**.

    Usado na tela de cadastro: o administrador digita o usuário de rede e o
    sistema preenche nome e e-mail. Não autentica ninguém — apenas lê o
    diretório com a conta de serviço.

    Devolve `(ok, mensagem, dados)`.
    """
    if not cfg.ldap_servidor:
        return False, "O servidor do AD não está configurado.", {}
    if not cfg.ldap_base_dn:
        return False, "A Base DN não está configurada.", {}
    if not login or not login.strip():
        return False, "Informe o usuário de rede.", {}

    termo = login.strip()
    conn = None
    try:
        conn = _conectar(cfg)
        if conn is None or not conn.bind():
            return False, f"Falha na conta de serviço: {_descricao_erro(conn)}", {}

        filtro = cfg.ldap_filtro_usuario.replace("{usuario}", escape_filter_chars(termo))
        atributos = [
            "distinguishedName", "sAMAccountName", "userPrincipalName", "mail",
            "displayName", "cn", "department", "title", "physicalDeliveryOfficeName",
        ]
        if not conn.search(cfg.ldap_base_dn, filtro, search_scope=SUBTREE,
                           attributes=atributos, size_limit=2):
            return False, f"'{termo}' não foi encontrado no diretório.", {}
        if not conn.entries:
            return False, f"'{termo}' não foi encontrado no diretório.", {}
        if len(conn.entries) != 1:
            return False, "O diretório retornou mais de uma conta. Informe o login exato.", {}

        entrada = conn.entries[0]
        nome_login = _atributo(entrada, "sAMAccountName") or termo
        return True, "Encontrado.", {
            "login": nome_login,
            "nome": _atributo(entrada, "displayName") or _atributo(entrada, "cn") or nome_login,
            "email": _atributo(entrada, "mail") or _atributo(entrada, "userPrincipalName"),
            "departamento": _atributo(entrada, "department"),
            "cargo": _atributo(entrada, "title"),
            "local": _atributo(entrada, "physicalDeliveryOfficeName"),
            "dn": str(entrada.entry_dn),
        }
    except LDAPException as exc:
        return False, f"Erro de LDAP: {exc}", {}
    except OSError as exc:
        return False, f"Não foi possível conectar ao servidor LDAP ({exc})", {}
    finally:
        if conn is not None:
            try:
                conn.unbind()
            except Exception:  # noqa: BLE001
                pass


def buscar_varios(cfg: ConfiguracaoSistema, logins: list[str]) -> tuple[bool, str, dict[str, dict | None]]:
    """Lê várias contas do AD numa conexão só, **sem validar senha**.

    Usado na sincronização da Administração. Devolve `(ok, mensagem, achados)`,
    com `achados[login] = {"nome", "email", "desativada"}` ou `None` quando a
    conta não existe mais no diretório.
    """
    if not cfg.ldap_servidor or not cfg.ldap_base_dn:
        return False, "O AD não está configurado.", {}
    achados: dict[str, dict | None] = {}
    conn = None
    try:
        conn = _conectar(cfg)
        if conn is None or not conn.bind():
            return False, f"Falha na conta de serviço: {_descricao_erro(conn)}", {}
        for login in logins:
            filtro = cfg.ldap_filtro_usuario.replace("{usuario}", escape_filter_chars(login))
            ok = conn.search(cfg.ldap_base_dn, filtro, search_scope=SUBTREE, size_limit=2,
                             attributes=["sAMAccountName", "displayName", "cn", "mail",
                                         "userPrincipalName", "userAccountControl"])
            if not ok or len(conn.entries) != 1:
                achados[login] = None
                continue
            entrada = conn.entries[0]
            try:
                controle = int(_atributo(entrada, "userAccountControl") or 0)
            except (TypeError, ValueError):
                controle = 0
            achados[login] = {
                "nome": _atributo(entrada, "displayName") or _atributo(entrada, "cn"),
                "email": _atributo(entrada, "mail") or _atributo(entrada, "userPrincipalName"),
                # Bit 2 (ACCOUNTDISABLE) do userAccountControl.
                "desativada": bool(controle & 2),
            }
        return True, f"{len(logins)} conta(s) consultada(s).", achados
    except LDAPException as exc:
        return False, f"Erro de LDAP: {exc}", {}
    except OSError as exc:
        return False, f"Não foi possível conectar ao servidor LDAP ({exc})", {}
    finally:
        if conn is not None:
            try:
                conn.unbind()
            except Exception:  # noqa: BLE001
                pass


def buscar_computador(cfg: ConfiguracaoSistema, nome: str) -> str | None:
    """Situação da conta de computador no AD: `ativa`, `desativada` ou `inexistente`.

    Usado pelo vínculo dos agentes: aprovação automática de máquina do
    domínio e suspensão quando a TI desativa o computador no AD. Lê só o
    `userAccountControl` com a conta de serviço; não autentica ninguém.

    Devolve `None` quando não dá para saber (AD desligado, sem Base DN, fora
    do ar) — quem chama trata como "não verificado", nunca como inexistente.
    """
    if not cfg.ldap_ativo or not cfg.ldap_servidor or not cfg.ldap_base_dn:
        return None
    conta = (nome or "").strip().partition(".")[0]
    if not conta or len(conta) > 64:
        return None
    conn = None
    try:
        conn = _conectar(cfg)
        if conn is None or not conn.bind():
            return None
        filtro = f"(&(objectCategory=computer)(sAMAccountName={escape_filter_chars(conta.upper())}$))"
        if not conn.search(cfg.ldap_base_dn, filtro, search_scope=SUBTREE, size_limit=2,
                           attributes=["userAccountControl"]):
            return "inexistente" if conn.result.get("result") in (0, 32) else None
        if len(conn.entries) != 1:
            return "inexistente" if not conn.entries else None
        try:
            controle = int(_atributo(conn.entries[0], "userAccountControl") or 0)
        except (TypeError, ValueError):
            controle = 0
        return "desativada" if controle & 2 else "ativa"
    except (LDAPException, OSError):
        return None
    finally:
        if conn is not None:
            try:
                conn.unbind()
            except Exception:  # noqa: BLE001
                pass


# ---------------------------------------------------------------------------
# Leitura de OUs (espelho de funcionários)
# ---------------------------------------------------------------------------
_PAGINA = 500
_CONTROLE_PAGINA = "1.2.840.113556.1.4.319"
_FILTRO_PESSOAS = "(&(objectCategory=person)(objectClass=user))"
_ATRIBUTOS_PESSOA = ["objectGUID", "sAMAccountName", "displayName", "cn", "employeeID", "mail", "department"]


def partes_dn(caminho: str) -> tuple[tuple[str, str], ...]:
    """O DN em partes comparáveis: maiúsculas e espaços não importam."""
    return tuple((tipo.strip().lower(), valor.strip().lower()) for tipo, valor, _ in parse_dn(caminho, strip=True))


def _ler_paginas(conn: Connection, base: str, filtro: str, atributos: list[str]) -> list[dict]:
    """Busca completa em blocos. Leitura cortada no meio é erro, nunca lista menor."""
    saida, cookie = [], None
    while True:
        conn.search(base, filtro, search_scope=SUBTREE, attributes=atributos,
                    paged_size=_PAGINA, paged_cookie=cookie)
        resultado = conn.result or {}
        if resultado.get("result") != 0:
            if resultado.get("result") == 32:
                raise LDAPException("a OU não existe ou a conta de serviço não tem acesso a ela")
            raise LDAPException(_descricao_erro(conn))
        saida += [r for r in conn.response or [] if r.get("type") == "searchResEntry"]
        cookie = (resultado.get("controls") or {}).get(_CONTROLE_PAGINA, {}).get("value", {}).get("cookie")
        if not cookie:
            return saida


def _pessoa(entrada: dict) -> dict | None:
    brutos = {k.lower(): v for k, v in (entrada.get("raw_attributes") or {}).items()}

    def texto(nome: str) -> str | None:
        valor = (brutos.get(nome.lower()) or [b""])[0]
        return valor.decode("utf-8", "replace").replace("\x00", "").strip() or None

    guid, login = (brutos.get("objectguid") or [b""])[0], texto("sAMAccountName")
    if len(guid) != 16 or not login:
        return None
    return {"guid": str(uuid.UUID(bytes_le=guid)), "login": login, "nome": texto("displayName"), "cn": texto("cn"),
            "matricula": texto("employeeID"), "email": texto("mail"), "departamento": texto("department"),
            "dn": entrada.get("dn") or ""}


def _com_conexao(cfg: ConfiguracaoSistema, tarefa):
    """`(ok, mensagem, resultado)` de uma tarefa feita com a conta de serviço."""
    conn = None
    try:
        conn = _conectar(cfg)
        if not conn.bind():
            return False, f"Falha na conta de serviço: {_descricao_erro(conn)}", None
        return True, "", tarefa(conn)
    except LDAPException as exc:
        return False, f"Erro de LDAP: {exc}", None
    except OSError as exc:
        return False, f"Não foi possível conectar ao servidor LDAP ({exc})", None
    finally:
        if conn is not None:
            try:
                conn.unbind()
            except Exception:  # noqa: BLE001
                pass


def ler_ous(cfg: ConfiguracaoSistema, caminhos: list[str]) -> tuple[bool, str, dict[str, list[dict] | str]]:
    """Lê as pessoas de cada OU numa conexão só. Não altera nada no AD.

    `achados[caminho]` é a lista de pessoas ou, se só aquela OU falhou, o texto do erro.
    """
    def tarefa(conn: Connection) -> dict:
        achados: dict[str, list[dict] | str] = {}
        for caminho in caminhos:
            try:
                linhas = _ler_paginas(conn, caminho, _FILTRO_PESSOAS, _ATRIBUTOS_PESSOA)
                achados[caminho] = [p for p in map(_pessoa, linhas) if p]
            except LDAPException as exc:
                achados[caminho] = str(exc)
        return achados

    ok, mensagem, achados = _com_conexao(cfg, tarefa)
    return ok, mensagem, achados or {}


def listar_ous(cfg: ConfiguracaoSistema) -> tuple[bool, str, list[str]]:
    """Os caminhos de todas as OUs abaixo da Base DN, para escolher numa lista."""
    ok, mensagem, linhas = _com_conexao(
        cfg, lambda conn: _ler_paginas(conn, cfg.ldap_base_dn, "(objectClass=organizationalUnit)", ["ou"]))
    return ok, mensagem, sorted((r["dn"] for r in linhas or []), key=lambda dn: [v for _, v in reversed(partes_dn(dn))])
