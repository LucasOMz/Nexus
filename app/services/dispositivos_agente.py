"""Vínculo dos agentes por chave do dispositivo, fila de aprovação e sessões.

## O fluxo

    agente  →  gera um par de chaves ECDSA P-256 (TPM quando existe)
    agente  →  POST /agente/dispositivos  { chave pública, impressão, inventário }
    Nexus   →  decide: aprova sozinho (AD, reinstalação, código) ou põe na fila
    agente  →  POST /agente/dispositivos/desafio   (a cada poucos minutos)
    Nexus   →  { estado, desafio }   — desafio só quando aprovado
    agente  →  assina o desafio com a chave privada
    agente  →  POST /agente/dispositivos/sessao  →  credencial de 1 hora

A credencial curta substitui o token fixo do agente 1.1: vazou, vale no
máximo uma hora, e a próxima exige a chave que não sai da máquina.

## Por que um dispositivo nunca derruba outro

A identidade é a chave. O serial só serve para achar o ativo. Dois
equipamentos com o mesmo serial viram dois dispositivos, e o segundo
espera na fila com o aviso de serial duplicado — o primeiro continua
reportando. Era exatamente o que acontecia antes: o registro da segunda
máquina revogava, em silêncio, o token da primeira.

## Imagens (WDS, sysprep)

O agente compara SID da máquina, UUID da placa e serial com o que guardou
junto da chave. Mudou, descarta a identidade herdada da imagem e se
inscreve de novo. Do lado do Nexus, a mesma placa com chave nova é
reconhecida como reinstalação.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.models.agente import (
    CodigoInstalacao,
    DesafioAgente,
    DispositivoAgente,
    SessaoAgente,
    TokenAgente,
)
from app.models.core import Ativo, Planta, PlantaLocalidade
from app.services import agente_service as legado
from app.services.agente_service import fabricante_valido, hash_segredo, serial_valido

SESSAO = timedelta(hours=1)
DESAFIO = timedelta(minutes=2)
# Pendente: o AD pode demorar alguns minutos para mostrar a conta de um
# computador recém-ingressado no domínio. Reavalia com frequência.
REAVALIAR_PENDENTE = timedelta(minutes=3)
VERIFICAR_AD_APROVADO = timedelta(hours=1)
VERIFICAR_AD_PENDENTE = timedelta(minutes=3)

ESTADOS_ATIVOS = ("aprovado", "suspenso")
# Reconexão forçada pela TI: o agente recebe "dispositivo_desconhecido", cria
# uma chave nova e se inscreve de novo. A identidade antiga fica neste estado
# até a nova ser aprovada, para que a mesma placa volte como reinstalação.
RECONECTANDO = "reconectando"
ALFABETO_CONFERENCIA = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

MOTIVOS = {
    "novo": "Máquina nova",
    "reinstalacao": "Reinstalação",
    "ativo_existente": "Ativo já cadastrado",
    "serial_duplicado": "Serial duplicado",
    "serial_invalido": "Serial genérico",
    "revogado_antes": "Revogada antes",
    "fora_do_dominio": "Fora do domínio",
    "dominio_nao_permitido": "Domínio não permitido",
    "conta_ad_inexistente": "Sem conta no AD",
    "conta_ad_desativada": "Desativada no AD",
    "ad_indisponivel": "AD não respondeu",
    "ad_nao_configurado": "AD não configurado",
    "sem_planta": "Sem planta",
    "localidade_nao_cadastrada": "Localidade não cadastrada",
    "localidade_inativa": "Planta inativa",
    "localidade_conflitante": "Localidade diferente do código",
    "hostname_fora_do_padrao": "Hostname fora do padrão",
    "aprovacao_manual": "Aprovação manual",
    "codigo_invalido": "Código inválido",
}
# Exigem decisão de alguém: nenhuma regra automática passa por cima.
BLOQUEIAM = frozenset({
    "serial_duplicado", "serial_invalido", "revogado_antes", "sem_planta", "localidade_nao_cadastrada",
    "localidade_inativa", "localidade_conflitante", "hostname_fora_do_padrao",
})
APROVACOES = {
    "automatica_ad": "Automática (domínio e AD)",
    "automatica_codigo": "Automática (código de instalação)",
    "reinstalacao": "Reinstalação da mesma máquina",
    "migracao": "Migrada do agente 1.1",
    "manual": "Aprovada pela TI",
}


class ErroDispositivo(Exception):
    def __init__(self, status: int, motivo: str) -> None:
        super().__init__(motivo)
        self.status = status
        self.motivo = motivo


def agora() -> datetime:
    return datetime.now(timezone.utc)


def _utc(valor: datetime | None) -> datetime | None:
    if valor is None:
        return None
    return valor if valor.tzinfo else valor.replace(tzinfo=timezone.utc)


def _texto(valor, limite: int) -> str | None:
    if valor is None:
        return None
    s = str(valor).strip()
    return s[:limite] if s else None


# ---------------------------------------------------------------------------
# Chaves e assinaturas
# ---------------------------------------------------------------------------
def _b64(valor: str) -> bytes:
    valor = (valor or "").strip()
    try:
        return base64.urlsafe_b64decode(valor.replace("+", "-").replace("/", "_") + "=" * (-len(valor) % 4))
    except (binascii.Error, ValueError) as exc:
        raise ErroDispositivo(400, "chave_invalida") from exc


def _b64url(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).rstrip(b"=").decode()


def ler_chave(texto: str) -> bytes:
    """`P256:<x>.<y>` → os 64 bytes x||y, conferindo que o ponto está na curva."""
    prefixo, _, resto = (texto or "").partition(":")
    x64, _, y64 = resto.partition(".")
    if prefixo != "P256" or not x64 or not y64 or len(texto) > 200:
        raise ErroDispositivo(400, "chave_invalida")
    x, y = _b64(x64), _b64(y64)
    if len(x) != 32 or len(y) != 32:
        raise ErroDispositivo(400, "chave_invalida")
    try:
        ec.EllipticCurvePublicNumbers(int.from_bytes(x, "big"), int.from_bytes(y, "big"), ec.SECP256R1()).public_key()
    except ValueError as exc:
        raise ErroDispositivo(400, "chave_invalida") from exc
    return x + y


def normalizar_chave(xy: bytes) -> str:
    return f"P256:{_b64url(xy[:32])}.{_b64url(xy[32:])}"


def assinatura_confere(xy: bytes, mensagem: str, assinatura: str) -> bool:
    """Confere uma assinatura ECDSA P-256/SHA-256.

    Aceita os dois formatos: r||s com 64 bytes (o que o CNG do Windows
    devolve) e DER (o padrão do OpenSSL).
    """
    try:
        bruto = _b64(assinatura)
    except ErroDispositivo:
        return False
    if len(bruto) == 64:
        bruto = encode_dss_signature(int.from_bytes(bruto[:32], "big"), int.from_bytes(bruto[32:], "big"))
    try:
        chave = ec.EllipticCurvePublicNumbers(
            int.from_bytes(xy[:32], "big"), int.from_bytes(xy[32:], "big"), ec.SECP256R1()).public_key()
        chave.verify(bruto, mensagem.encode("utf-8"), ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError):
        return False


def codigo_conferencia(xy: bytes) -> str:
    """Oito caracteres que a máquina e a fila mostram iguais ("7F3K-92QD")."""
    numero = int.from_bytes(hashlib.sha256(xy).digest()[:5], "big")
    letras = "".join(ALFABETO_CONFERENCIA[(numero >> (5 * i)) & 31] for i in range(8))
    return f"{letras[:4]}-{letras[4:]}"


# ---------------------------------------------------------------------------
# Política
# ---------------------------------------------------------------------------
@dataclass
class Politica:
    aprovacao_automatica: bool = True
    dominios: tuple[str, ...] = ()
    verificar_conta_ad: bool = True
    aprovar_com_codigo: bool = False
    exigir_codigo: bool = False
    aprovar_reinstalacao: bool = True
    suspender_ad_desativado: bool = True
    aceitar_token_legado: bool = True


def dominios_da_lista(texto: str | None) -> tuple[str, ...]:
    itens = re.split(r"[\s,;]+", (texto or "").strip().lower())
    return tuple(dict.fromkeys(i.strip(".") for i in itens if i.strip(".")))


def politica(db: Session) -> Politica:
    from app.services import config_service

    cfg = config_service.obter_config(db)

    def flag(nome: str, padrao: bool) -> bool:
        valor = getattr(cfg, nome, None)
        return padrao if valor is None else bool(valor)

    return Politica(
        aprovacao_automatica=flag("agente_aprovacao_automatica", True),
        dominios=dominios_da_lista(getattr(cfg, "agente_dominios_permitidos", None)),
        verificar_conta_ad=flag("agente_verificar_conta_ad", True),
        aprovar_com_codigo=flag("agente_aprovar_com_codigo", False),
        exigir_codigo=flag("agente_exigir_codigo", False),
        aprovar_reinstalacao=flag("agente_aprovar_reinstalacao", True),
        suspender_ad_desativado=flag("agente_suspender_ad_desativado", True),
        aceitar_token_legado=flag("agente_aceitar_token_legado", True),
    )


def dominio_permitido(pol: Politica, dominio: str | None) -> bool:
    nome = (dominio or "").strip().lower().strip(".")
    if not nome:
        return False
    if not pol.dominios:
        return True
    return any(nome == d or nome.endswith("." + d) for d in pol.dominios)


def ad_configurado(db: Session) -> bool:
    from app.services import config_service

    cfg = config_service.obter_config(db)
    return bool(cfg.ldap_ativo and cfg.ldap_servidor and cfg.ldap_base_dn)


def verificar_ad(db: Session, disp: DispositivoAgente, intervalo: timedelta, forcar: bool = False) -> str | None:
    """Situação da conta de computador, com cache no próprio dispositivo."""
    if not disp.no_dominio or not disp.hostname or not ad_configurado(db):
        return None
    verificado = _utc(disp.ad_verificado_em)
    if not forcar and verificado and agora() - verificado < intervalo:
        return disp.ad_estado
    from app.services import config_service, ldap_service

    estado = ldap_service.buscar_computador(config_service.obter_config(db), disp.hostname)
    if estado is not None:
        disp.ad_estado = estado
        disp.ad_verificado_em = agora()
    return estado


# ---------------------------------------------------------------------------
# Leitura do inventário enviado
# ---------------------------------------------------------------------------
def _redes(payload: dict) -> list[dict]:
    try:
        return [r for r in ((payload.get("detalhes") or {}).get("rede") or []) if isinstance(r, dict)]
    except AttributeError:
        return []


def mac_do_payload(payload: dict) -> str | None:
    for r in _redes(payload):
        if r.get("mac"):
            return str(r["mac"]).strip().upper()[:64]
    return None


def ip_do_payload(payload: dict) -> str | None:
    for r in _redes(payload):
        for ip in r.get("ips") or []:
            if ip:
                return str(ip)[:64]
        if r.get("ip"):
            # Agente Linux: "192.168.0.10, 10.0.0.4".
            return str(r["ip"]).split(",")[0].strip()[:64] or None
    return None


def uuid_valido(valor: str | None) -> bool:
    limpo = re.sub(r"[^0-9a-f]", "", (valor or "").lower())
    return len(limpo) >= 16 and len(set(limpo)) > 1


def _mesma_maquina(a: DispositivoAgente, b: DispositivoAgente) -> bool:
    """Mesma placa: UUID do SMBIOS válido e igual, e o mesmo serial."""
    return (uuid_valido(a.uuid_placa) and (a.uuid_placa or "").lower() == (b.uuid_placa or "").lower()
            and (a.serial or "").strip().lower() == (b.serial or "").strip().lower())


def _atualizar_dados(disp: DispositivoAgente, dados: dict, payload: dict, ip: str | None) -> None:
    basico = payload.get("basico") or {}
    detalhes = payload.get("detalhes") or {}
    disp.hostname = _texto(dados.get("hostname") or payload.get("hostname"), 120)
    disp.dominio = _texto(dados.get("dominio") or basico.get("dominio"), 160)
    disp.no_dominio = bool(dados.get("no_dominio"))
    disp.serial = _texto(dados.get("serial") or payload.get("serial"), 120)
    disp.uuid_placa = _texto(dados.get("uuid"), 64)
    disp.sid_maquina = _texto(dados.get("sid"), 64)
    disp.mac = mac_do_payload(payload)
    disp.ip = ip_do_payload(payload) or ip
    disp.so = _texto(basico.get("so"), 160)
    disp.fabricante = fabricante_valido(basico.get("fabricante"))
    disp.modelo = _texto(basico.get("modelo"), 160)
    disp.usuario = _texto(detalhes.get("usuario_logado") or payload.get("usuario"), 160)
    disp.inventario_json = json.dumps(payload, ensure_ascii=False)[:400_000]


# ---------------------------------------------------------------------------
# Planta de uma máquina nova
# ---------------------------------------------------------------------------
def planta_para(db: Session, hostname: str | None, codigo: CodigoInstalacao | None,
                planta_sigla: str | None = None) -> tuple[Planta | None, str | None]:
    """Planta pelo hostname, pela sigla gravada no registro ou pelo código.

    Diferente do agente 1.1, uma máquina cujo hostname foge do padrão das
    localidades (quando elas existem) **não** cai na primeira planta: vai
    para a fila, e a TI informa a planta na aprovação.
    """
    nome = (hostname or "").strip().partition(".")[0]
    padrao = re.fullmatch(r"[A-Za-z]([A-Za-z]{3})[0-9]{4}", nome)
    tem_localidades = db.query(PlantaLocalidade.codigo).first() is not None
    if padrao:
        localidade = db.get(PlantaLocalidade, padrao[1].upper())
        if localidade is not None:
            planta = localidade.planta
            if not planta.ativa or planta.deleted_at is not None:
                return None, "localidade_inativa"
            if codigo is not None and codigo.planta_id is not None and codigo.planta_id != planta.id:
                return None, "localidade_conflitante"
            return planta, None
    if planta_sigla:
        planta = (db.query(Planta).filter(func.upper(Planta.sigla) == str(planta_sigla).strip().upper(),
                                          Planta.deleted_at.is_(None)).first())
        if planta is not None:
            return planta, None
    if codigo is not None and codigo.planta_id is not None:
        planta = db.get(Planta, codigo.planta_id)
        if planta is not None and planta.deleted_at is None:
            return planta, None
    if tem_localidades:
        return None, "localidade_nao_cadastrada" if padrao else "hostname_fora_do_padrao"
    plantas = db.query(Planta).filter(Planta.deleted_at.is_(None)).order_by(Planta.id)
    planta = plantas.filter(Planta.ativa.is_(True)).first() or plantas.first()
    return planta, None if planta is not None else "sem_planta"


# ---------------------------------------------------------------------------
# Decisão
# ---------------------------------------------------------------------------
@dataclass
class Avaliacao:
    motivos: list[str]
    ativo: Ativo | None
    planta: Planta | None
    criterio: str | None


def _codigo_valido(db: Session, disp: DispositivoAgente) -> CodigoInstalacao | None:
    if not disp.codigo_id:
        return None
    codigo = db.get(CodigoInstalacao, disp.codigo_id)
    if codigo is None or codigo.revogado_em is not None:
        return None
    expira = _utc(codigo.expira_em)
    return codigo if expira is None or expira > agora() else None


def avaliar(db: Session, disp: DispositivoAgente, pol: Politica, *, planta_sigla: str | None = None) -> Avaliacao:
    motivos: list[str] = []
    codigo = _codigo_valido(db, disp)

    serial_ok = serial_valido(disp.serial)
    if not serial_ok:
        motivos.append("serial_invalido")

    condicoes = [DispositivoAgente.uuid_placa == disp.uuid_placa] if uuid_valido(disp.uuid_placa) else []
    if serial_ok:
        condicoes.append(func.lower(DispositivoAgente.serial) == (disp.serial or "").strip().lower())
    if condicoes and db.scalar(select(DispositivoAgente.id).where(
            DispositivoAgente.estado == "revogado", DispositivoAgente.id != disp.id, or_(*condicoes)).limit(1)):
        motivos.append("revogado_antes")

    ativo = legado._achar_ativo_por_serial(db, disp.serial) if serial_ok else None
    reinstalacao_forte = False
    planta: Planta | None = None
    if ativo is not None:
        planta = db.get(Planta, ativo.planta_id) if ativo.planta_id else None
        conflito = reinstalacao = False
        outros = db.scalars(select(DispositivoAgente).where(
            DispositivoAgente.ativo_id == ativo.id, DispositivoAgente.id != disp.id,
            DispositivoAgente.estado.in_((*ESTADOS_ATIVOS, RECONECTANDO)))).all()
        for outro in outros:
            if _mesma_maquina(outro, disp):
                reinstalacao = reinstalacao_forte = True
            else:
                conflito = True
        vinculados = {o.token_agente_id for o in outros}
        tokens_1_1 = db.scalars(select(TokenAgente).where(
            TokenAgente.ativo_id == ativo.id, TokenAgente.revogado_em.is_(None),
            TokenAgente.deleted_at.is_(None), TokenAgente.aceita_token_fixo.is_(True))).all()
        for token in tokens_1_1:
            if token.id in vinculados:
                continue
            if (token.hostname or "").strip().lower() == (disp.hostname or "").strip().lower():
                reinstalacao = True
            else:
                conflito = True
        motivos.append("serial_duplicado" if conflito else "reinstalacao" if reinstalacao else "ativo_existente")
    else:
        motivos.append("novo")
        planta, motivo_planta = planta_para(db, disp.hostname, codigo, planta_sigla)
        if motivo_planta:
            motivos.append(motivo_planta)
    if disp.codigo_id and codigo is None:
        motivos.append("codigo_invalido")

    dominio_ok = ad_ok = False
    if not disp.no_dominio:
        motivos.append("fora_do_dominio")
    elif not dominio_permitido(pol, disp.dominio):
        motivos.append("dominio_nao_permitido")
    else:
        dominio_ok = True
        if not pol.verificar_conta_ad:
            ad_ok = True
        elif not ad_configurado(db):
            # O domínio é o que a própria máquina declara: sem o AD para
            # conferir, não basta para aprovar sozinho.
            motivos.append("ad_nao_configurado")
        else:
            estado_ad = verificar_ad(db, disp, VERIFICAR_AD_PENDENTE)
            if estado_ad == "ativa":
                ad_ok = True
            else:
                motivos.append({"inexistente": "conta_ad_inexistente", "desativada": "conta_ad_desativada"}
                               .get(estado_ad or "", "ad_indisponivel"))

    bloqueio = any(m in BLOQUEIAM for m in motivos)
    criterio = None
    if not bloqueio:
        if reinstalacao_forte and pol.aprovar_reinstalacao:
            criterio = "reinstalacao"
        elif pol.aprovacao_automatica and dominio_ok and ad_ok:
            criterio = "automatica_ad"
        elif pol.aprovacao_automatica and codigo is not None and pol.aprovar_com_codigo:
            criterio = "automatica_codigo"
        elif not pol.aprovacao_automatica:
            motivos.append("aprovacao_manual")
    return Avaliacao(motivos=motivos, ativo=ativo, planta=planta, criterio=criterio)


def aplicar_avaliacao(db: Session, disp: DispositivoAgente, pol: Politica, *, planta_sigla: str | None = None) -> None:
    resultado = avaliar(db, disp, pol, planta_sigla=planta_sigla)
    disp.avaliado_em = agora()
    disp.motivos = ",".join(dict.fromkeys(resultado.motivos))[:400]
    disp.ativo_id = resultado.ativo.id if resultado.ativo is not None else None
    disp.planta_id = resultado.planta.id if resultado.planta is not None else None
    if resultado.criterio:
        aprovar(db, disp, ativo=resultado.ativo, planta=resultado.planta, tipo=resultado.criterio)


# ---------------------------------------------------------------------------
# Ações
# ---------------------------------------------------------------------------
def _encerrar_sessoes(db: Session, disp_id: int) -> None:
    db.execute(delete(SessaoAgente).where(SessaoAgente.dispositivo_id == disp_id))
    db.execute(delete(DesafioAgente).where(DesafioAgente.dispositivo_id == disp_id))


def _criar_ativo(db: Session, disp: DispositivoAgente, planta: Planta, patrimonio: str | None) -> Ativo:
    try:
        payload = json.loads(disp.inventario_json) if disp.inventario_json else {}
    except (TypeError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    payload.setdefault("basico", {"modelo": disp.modelo, "fabricante": disp.fabricante, "so": disp.so})
    serial = disp.serial if serial_valido(disp.serial) else None
    if serial and legado._achar_ativo_por_serial(db, serial) is not None:
        # Serial duplicado e a TI mandou criar outro ativo: o serial fica só
        # no dispositivo, para não violar a unicidade do cadastro.
        serial = None
    ativo = legado._criar_ativo_do_payload(db, serial, payload, disp.hostname, planta)
    if patrimonio:
        ativo.patrimonio = patrimonio
    db.flush()
    return ativo


def aprovar(db: Session, disp: DispositivoAgente, *, ativo: Ativo | None = None, planta: Planta | None = None,
            criar_novo: bool = False, patrimonio: str | None = None, usuario=None, tipo: str = "manual") -> None:
    """Aprova o dispositivo: liga ao ativo (existente ou novo) e cria o vínculo.

    Ligar a um ativo que já tinha agente **substitui** o anterior: o
    dispositivo antigo fica como "substituído" e o token do agente 1.1, se
    houver, é revogado. É a decisão explícita da TI (ou a reinstalação da
    mesma placa) — nunca um efeito colateral de outra máquina se registrar.
    """
    momento = agora()
    if ativo is None and not criar_novo and disp.ativo_id:
        existente = db.get(Ativo, disp.ativo_id)
        ativo = existente if existente is not None and existente.deleted_at is None else None
    if ativo is None:
        if planta is None:
            raise ErroDispositivo(422, "Informe a planta do novo ativo.")
        ativo = _criar_ativo(db, disp, planta, patrimonio)
    elif patrimonio and not ativo.patrimonio:
        ativo.patrimonio = patrimonio

    for outro in db.scalars(select(DispositivoAgente).where(
            DispositivoAgente.ativo_id == ativo.id, DispositivoAgente.id != disp.id,
            DispositivoAgente.estado.in_((*ESTADOS_ATIVOS, RECONECTANDO)))).all():
        outro.estado = "substituido"
        outro.substituido_por_id = disp.id
        outro.decidido_em = momento
        _encerrar_sessoes(db, outro.id)
    for token in db.scalars(select(TokenAgente).where(
            TokenAgente.ativo_id == ativo.id, TokenAgente.revogado_em.is_(None))).all():
        token.revogado_em = momento

    valor = secrets.token_urlsafe(32)
    vinculo = TokenAgente(token_hash=hash_segredo(valor), prefixo=valor[:8], ativo_id=ativo.id,
                          hostname=disp.hostname, serial=disp.serial, aceita_token_fixo=False)
    db.add(vinculo)
    db.flush()

    disp.estado = "aprovado"
    disp.ativo_id = ativo.id
    disp.planta_id = ativo.planta_id
    disp.token_agente_id = vinculo.id
    disp.aprovacao = tipo
    disp.aprovado_em = disp.decidido_em = momento
    disp.aprovado_por_id = disp.decidido_por_id = getattr(usuario, "id", None)
    disp.motivo_estado = None

    if disp.inventario_json:
        try:
            payload = json.loads(disp.inventario_json)
        except (TypeError, ValueError):
            payload = None
        if isinstance(payload, dict):
            disp.inventario_json = None
            legado.aplicar_inventario(db, vinculo, payload)


def recusar(db: Session, disp: DispositivoAgente, motivo: str | None, usuario) -> None:
    disp.estado = "recusado"
    disp.motivo_estado = _texto(motivo, 400)
    disp.decidido_em, disp.decidido_por_id = agora(), getattr(usuario, "id", None)
    _encerrar_sessoes(db, disp.id)


def revogar(db: Session, disp: DispositivoAgente, motivo: str | None, usuario) -> None:
    disp.estado = "revogado"
    disp.motivo_estado = _texto(motivo, 400)
    disp.decidido_em, disp.decidido_por_id = agora(), getattr(usuario, "id", None)
    if disp.token_agente_id:
        token = db.get(TokenAgente, disp.token_agente_id)
        if token is not None and token.revogado_em is None:
            token.revogado_em = agora()
    _encerrar_sessoes(db, disp.id)


def forcar_reconexao(db: Session, disp: DispositivoAgente, usuario=None) -> None:
    """O agente descarta a chave e se inscreve de novo na próxima consulta."""
    disp.estado = RECONECTANDO
    disp.motivo_estado = "Reconexão forçada pela TI."
    disp.decidido_em, disp.decidido_por_id = agora(), getattr(usuario, "id", None)
    _encerrar_sessoes(db, disp.id)


def excluir(db: Session, disp: DispositivoAgente) -> None:
    """Apaga a identidade do histórico. Se o agente ainda existir, ele se inscreve de novo."""
    _encerrar_sessoes(db, disp.id)
    db.execute(update(DispositivoAgente).where(DispositivoAgente.substituido_por_id == disp.id)
               .values(substituido_por_id=None))
    db.delete(disp)


def suspender(db: Session, disp: DispositivoAgente, motivo: str, usuario=None) -> None:
    disp.estado = "suspenso"
    disp.motivo_estado = motivo
    disp.decidido_em, disp.decidido_por_id = agora(), getattr(usuario, "id", None)
    _encerrar_sessoes(db, disp.id)


def reativar(disp: DispositivoAgente, usuario=None) -> None:
    disp.estado = "aprovado"
    disp.motivo_estado = None
    disp.decidido_em, disp.decidido_por_id = agora(), getattr(usuario, "id", None)


def conferir_suspensao_ad(db: Session, disp: DispositivoAgente, pol: Politica, forcar: bool = False) -> None:
    """Suspende quem foi desativado no AD e devolve quem voltou a ficar ativo."""
    regra = pol.suspender_ad_desativado and not disp.ignorar_ad
    estado_ad = verificar_ad(db, disp, VERIFICAR_AD_APROVADO, forcar) if regra else None
    if disp.estado == "aprovado" and regra and estado_ad == "desativada":
        suspender(db, disp, "ad_desativado")
    elif disp.estado == "suspenso" and disp.motivo_estado == "ad_desativado" and (not regra or estado_ad == "ativa"):
        reativar(disp)


# ---------------------------------------------------------------------------
# O que o agente chama
# ---------------------------------------------------------------------------
def mensagem(disp: DispositivoAgente) -> str:
    if disp.estado == "aprovado":
        return "Máquina aprovada no Nexus."
    if disp.estado == "pendente":
        detalhe = {
            "serial_duplicado": " O serial desta máquina já pertence a outro equipamento.",
            "hostname_fora_do_padrao": " O nome do computador não segue o padrão das plantas.",
            "localidade_nao_cadastrada": " A localidade do nome do computador não está cadastrada.",
            "fora_do_dominio": " Esta máquina não está no domínio.",
            "conta_ad_inexistente": " A conta deste computador ainda não aparece no AD.",
        }
        extra = next((t for m, t in detalhe.items() if m in (disp.motivos or "").split(",")), "")
        return "A TI precisa aprovar esta máquina no Nexus." + extra + " Assim que aprovar, a coleta começa sozinha."
    if disp.estado == "recusado":
        return "A TI recusou esta máquina no Nexus." + (f" Motivo: {disp.motivo_estado}" if disp.motivo_estado else "")
    if disp.estado == "suspenso":
        if disp.motivo_estado == "ad_desativado":
            return "Vínculo suspenso: a conta deste computador está desativada no AD."
        return "Vínculo suspenso pela TI no Nexus." + (f" Motivo: {disp.motivo_estado}" if disp.motivo_estado else "")
    if disp.estado == "revogado":
        return "O vínculo desta máquina foi revogado no Nexus." + (f" Motivo: {disp.motivo_estado}" if disp.motivo_estado else "")
    return "Esta identidade foi substituída por outra no Nexus."


def resposta_agente(disp: DispositivoAgente) -> dict:
    return {"dispositivo_id": disp.id, "estado": disp.estado, "mensagem": mensagem(disp),
            "codigo_conferencia": disp.codigo_conferencia, "ativo_id": disp.ativo_id if disp.estado in ESTADOS_ATIVOS else None}


def _token_legado(db: Session, valor: str | None) -> TokenAgente | None:
    if not valor:
        return None
    return db.scalar(select(TokenAgente).where(
        TokenAgente.token_hash == hash_segredo(valor), TokenAgente.revogado_em.is_(None),
        TokenAgente.deleted_at.is_(None), TokenAgente.aceita_token_fixo.is_(True)))


def _token_da_mesma_maquina(db: Session, vinculo: TokenAgente, serial) -> bool:
    """O token 1.1 só migra para a máquina cujo serial é o do vínculo."""
    serial = str(serial or "").strip().lower()
    esperados = {str(vinculo.serial or "").strip().lower()}
    ativo = db.get(Ativo, vinculo.ativo_id) if vinculo.ativo_id else None
    if ativo is not None:
        esperados.add(str(ativo.numero_serie or "").strip().lower())
    esperados.discard("")
    if not esperados:
        return True  # vínculo antigo sem serial registrado: não há com o que comparar
    return serial in esperados


def inscrever(db: Session, dados: dict, *, ip: str | None, token_legado: str | None) -> dict:
    """Primeiro contato de uma chave. Idempotente: a mesma chave devolve o mesmo dispositivo."""
    xy = ler_chave(str(dados.get("chave") or ""))
    payload = {"serial": dados.get("serial"), "hostname": dados.get("hostname"),
               "basico": dados.get("basico") or {}, "detalhes": dados.get("detalhes") or {}}
    prova = f"nexus.inscricao.v1\n{normalizar_chave(xy)}\n{dados.get('hostname') or ''}\n{dados.get('serial') or ''}"
    if not assinatura_confere(xy, prova, str(dados.get("assinatura") or "")):
        raise ErroDispositivo(401, "assinatura_invalida")

    chave_hash = hashlib.sha256(xy).hexdigest()
    disp = db.scalar(select(DispositivoAgente).where(DispositivoAgente.chave_hash == chave_hash))
    if disp is not None:
        disp.visto_em = agora()
        if disp.estado == "pendente":
            _atualizar_dados(disp, dados, payload, ip)
        db.commit()
        return resposta_agente(disp)

    pol = politica(db)
    vinculo = _token_legado(db, token_legado)
    if vinculo is not None and not _token_da_mesma_maquina(db, vinculo, dados.get("serial")):
        # Token copiado junto com uma imagem (WDS/sysprep) para outro hardware:
        # não herda o vínculo da máquina original; segue a avaliação normal.
        vinculo = None
    codigo = None
    texto_codigo = _texto(dados.get("codigo"), 64)
    if texto_codigo:
        candidato = legado.buscar_codigo(db, texto_codigo)
        if candidato is not None and candidato.util:
            codigo = candidato
    if pol.exigir_codigo and codigo is None and vinculo is None:
        raise ErroDispositivo(403, "codigo_obrigatorio")

    disp = DispositivoAgente(
        chave_publica=normalizar_chave(xy), chave_hash=chave_hash, codigo_conferencia=codigo_conferencia(xy),
        protecao=_texto(dados.get("protecao"), 20), sistema=_texto(dados.get("sistema"), 20),
        versao_agente=_texto(dados.get("versao"), 40), estado="pendente", visto_em=agora(),
        codigo_id=codigo.id if codigo is not None else None,
    )
    _atualizar_dados(disp, dados, payload, ip)
    db.add(disp)
    db.flush()
    if codigo is not None:
        codigo.usos_feitos = (codigo.usos_feitos or 0) + 1

    if vinculo is not None:
        # Agente 1.1 atualizado para 1.2: a máquina prova que tinha um vínculo
        # válido. O token fixo deixa de valer e a chave passa a ser a credencial.
        disp.estado, disp.aprovacao = "aprovado", "migracao"
        disp.ativo_id, disp.token_agente_id = vinculo.ativo_id, vinculo.id
        ativo = db.get(Ativo, vinculo.ativo_id)
        disp.planta_id = ativo.planta_id if ativo is not None else None
        disp.aprovado_em = disp.decidido_em = agora()
        disp.motivos = "migracao"
        disp.inventario_json = None
        vinculo.aceita_token_fixo = False
    else:
        aplicar_avaliacao(db, disp, pol, planta_sigla=_texto(dados.get("planta_sigla"), 20))
    db.commit()
    return resposta_agente(disp)


def _dispositivo(db: Session, dispositivo_id: int) -> DispositivoAgente:
    disp = db.get(DispositivoAgente, dispositivo_id) if dispositivo_id and dispositivo_id > 0 else None
    if disp is None or disp.estado in ("substituido", RECONECTANDO):
        raise ErroDispositivo(404, "dispositivo_desconhecido")
    if _ativo_excluido(db, disp):
        # O ativo saiu do inventário: a identidade não serve mais. O agente
        # recebe "dispositivo_desconhecido", cria outra chave e se inscreve
        # como máquina nova (ou volta para um ativo com o mesmo serial).
        excluir(db, disp)
        db.commit()
        raise ErroDispositivo(404, "dispositivo_desconhecido")
    return disp


def _ativo_excluido(db: Session, disp: DispositivoAgente) -> bool:
    if not disp.ativo_id or disp.estado not in ESTADOS_ATIVOS:
        return False
    ativo = db.get(Ativo, disp.ativo_id)
    return ativo is None or ativo.deleted_at is not None


def desafio(db: Session, dispositivo_id: int, ip: str | None) -> dict:
    """Situação do dispositivo e, se aprovado, um desafio para abrir sessão."""
    disp = _dispositivo(db, dispositivo_id)
    disp.visto_em = agora()
    if ip:
        disp.ip = disp.ip or ip
    pol = politica(db)
    avaliado = _utc(disp.avaliado_em)
    if disp.estado == "pendente" and (avaliado is None or agora() - avaliado >= REAVALIAR_PENDENTE):
        aplicar_avaliacao(db, disp, pol)
    if disp.estado in ESTADOS_ATIVOS:
        conferir_suspensao_ad(db, disp, pol)
    resposta = resposta_agente(disp)
    if disp.estado == "aprovado":
        valor = secrets.token_urlsafe(24)
        db.add(DesafioAgente(dispositivo_id=disp.id, valor_hash=hash_segredo(valor), expira_em=agora() + DESAFIO))
        resposta["desafio"] = valor
    db.execute(delete(DesafioAgente).where(DesafioAgente.expira_em < agora() - timedelta(minutes=10)))
    db.commit()
    return resposta


def abrir_sessao(db: Session, dispositivo_id: int, valor_desafio: str, assinatura: str) -> dict:
    disp = _dispositivo(db, dispositivo_id)
    if disp.estado != "aprovado":
        raise ErroDispositivo(403, f"dispositivo_{disp.estado}")
    registro = db.scalar(select(DesafioAgente).where(
        DesafioAgente.valor_hash == hash_segredo(valor_desafio or ""), DesafioAgente.dispositivo_id == disp.id))
    if registro is None or _utc(registro.expira_em) < agora():
        raise ErroDispositivo(401, "desafio_invalido")
    db.delete(registro)
    mensagem_assinada = f"nexus.sessao.v1\n{disp.id}\n{valor_desafio}"
    if not assinatura_confere(ler_chave(disp.chave_publica), mensagem_assinada, assinatura or ""):
        db.commit()
        raise ErroDispositivo(401, "assinatura_invalida")
    vinculo = db.get(TokenAgente, disp.token_agente_id) if disp.token_agente_id else None
    if vinculo is None or vinculo.revogado_em is not None or vinculo.deleted_at is not None:
        revogar(db, disp, "Vínculo revogado na lista de máquinas.", None)
        db.commit()
        raise ErroDispositivo(403, "dispositivo_revogado")
    momento = agora()
    valor = secrets.token_urlsafe(32)
    db.add(SessaoAgente(dispositivo_id=disp.id, token_agente_id=vinculo.id, token_hash=hash_segredo(valor),
                        criada_em=momento, expira_em=momento + SESSAO))
    db.execute(delete(SessaoAgente).where(SessaoAgente.dispositivo_id == disp.id,
                                          SessaoAgente.expira_em < momento))
    vinculo.ultimo_uso_em = momento
    db.commit()
    return {"token": valor, "validade_segundos": int(SESSAO.total_seconds()), "ativo_id": disp.ativo_id,
            "estado": disp.estado}


def vinculo_por_sessao(db: Session, valor: str) -> TokenAgente | None:
    """O vínculo de uma credencial curta válida, ou None."""
    sessao = db.scalar(select(SessaoAgente).where(SessaoAgente.token_hash == hash_segredo(valor)))
    if sessao is None or _utc(sessao.expira_em) <= agora():
        return None
    disp = db.get(DispositivoAgente, sessao.dispositivo_id)
    if disp is None or disp.estado != "aprovado" or _ativo_excluido(db, disp):
        # Sessão negada: o agente pede outro desafio, e é lá que descobre
        # que precisa se inscrever de novo.
        return None
    vinculo = db.get(TokenAgente, sessao.token_agente_id)
    if vinculo is None or vinculo.revogado_em is not None or vinculo.deleted_at is not None:
        return None
    return vinculo


# ---------------------------------------------------------------------------
# Tela
# ---------------------------------------------------------------------------
def serializar(db: Session, disp: DispositivoAgente, *, completo: bool = True) -> dict:
    motivos = [m for m in (disp.motivos or "").split(",") if m]
    ativo = db.get(Ativo, disp.ativo_id) if disp.ativo_id else None
    planta = db.get(Planta, disp.planta_id) if disp.planta_id else None
    codigo = db.get(CodigoInstalacao, disp.codigo_id) if disp.codigo_id else None
    conflito = None
    if "serial_duplicado" in motivos and ativo is not None and disp.estado == "pendente":
        outro = db.scalar(select(DispositivoAgente).where(
            DispositivoAgente.ativo_id == ativo.id, DispositivoAgente.id != disp.id,
            DispositivoAgente.estado.in_(ESTADOS_ATIVOS)).order_by(DispositivoAgente.id.desc()).limit(1))
        token = None if outro else db.scalar(select(TokenAgente).where(
            TokenAgente.ativo_id == ativo.id, TokenAgente.revogado_em.is_(None)).order_by(TokenAgente.id.desc()).limit(1))
        conflito = {"hostname": outro.hostname if outro else getattr(token, "hostname", None),
                    "visto_em": _utc(outro.visto_em) if outro else _utc(getattr(token, "ultimo_uso_em", None))}
    saida = {
        "id": disp.id, "estado": disp.estado, "motivos": [{"codigo": m, "rotulo": MOTIVOS.get(m, m)} for m in motivos],
        "motivo_estado": "Conta desativada no AD" if disp.motivo_estado == "ad_desativado" else disp.motivo_estado,
        "suspenso_por_ad": disp.motivo_estado == "ad_desativado",
        "codigo_conferencia": disp.codigo_conferencia, "protecao": disp.protecao, "sistema": disp.sistema,
        "versao_agente": disp.versao_agente, "hostname": disp.hostname, "dominio": disp.dominio,
        "no_dominio": disp.no_dominio, "serial": disp.serial, "uuid_placa": disp.uuid_placa, "mac": disp.mac,
        "ip": disp.ip, "so": disp.so, "fabricante": disp.fabricante, "modelo": disp.modelo, "usuario": disp.usuario,
        "ativo": {"id": ativo.id, "patrimonio": ativo.patrimonio, "numero_serie": ativo.numero_serie} if ativo else None,
        "planta": {"id": planta.id, "nome": planta.nome, "sigla": planta.sigla} if planta else None,
        "campanha": (codigo.rotulo or codigo.prefixo) if codigo else None,
        "visto_em": _utc(disp.visto_em), "criado_em": _utc(getattr(disp, "created_at", None)),
        "aprovacao": disp.aprovacao, "aprovacao_rotulo": APROVACOES.get(disp.aprovacao or ""),
        "aprovado_em": _utc(disp.aprovado_em), "decidido_em": _utc(disp.decidido_em),
        "ad_estado": disp.ad_estado, "ad_verificado_em": _utc(disp.ad_verificado_em),
        "suspender_por_ad": not disp.ignorar_ad, "conflito": conflito,
    }
    if completo and disp.inventario_json:
        try:
            basico = (json.loads(disp.inventario_json).get("basico") or {})
        except (TypeError, ValueError, AttributeError):
            basico = {}
        saida["cpu"] = basico.get("cpu")
        saida["ram_gb"] = basico.get("ram_gb")
    return saida
