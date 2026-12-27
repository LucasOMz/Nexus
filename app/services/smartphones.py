"""Smartphones: conferência do IMEI, celulares vindos de Computadores e acesso ao inventário."""
from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException
from sqlalchemy import event, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core import segredos
from app.models.acesso import AcessoUsuario, PerfilAcesso
from app.models.core import Ativo, CampoExtra, Categoria, Usuario
from app.models.enums import Dominio, StatusAtivo
from app.models.smartphone import AtivoSmartphone
from app.models.ti import AtivoTI
from app.services.audit_service import audit
from app.services.config_service import obter_config
from app.services.tipo_equipamento import tipo_movel

ACAO_MUDANCA = "mudar_inventario"
ACAO_VER_SENHA = "ver_senha_email"
SEM_CHAVE = "A chave mestra não está configurada (NEXUS_CHAVE_LICENCAS). Sem ela a senha não pode ser guardada com segurança."


def limpar_imei(valor: str | None) -> str | None:
    """Os 15 dígitos do IMEI, com o último (verificador) conferido. Vazio vira nulo."""
    digitos = re.sub(r"[\s./-]", "", valor or "")
    if not digitos:
        return None
    if not (digitos.isascii() and digitos.isdigit() and len(digitos) == 15):
        raise ValueError("O IMEI tem 15 números. Para ver, digite *#06# no aparelho.")
    soma = sum(sum(divmod(int(d) * 2, 10)) if i % 2 else int(d) for i, d in enumerate(digitos))
    if soma % 10:
        raise ValueError("IMEI digitado errado. Confira os números no aparelho (*#06#).")
    return digitos


def conferir_imei(db: Session, ficha: Any, ativo_id: int | None = None) -> None:
    """Dois aparelhos não têm o mesmo IMEI."""
    for imei in filter(None, (ficha.imei1, ficha.imei2)):
        repetido = db.execute(
            select(Ativo.patrimonio, Ativo.numero_serie).join(AtivoSmartphone, AtivoSmartphone.ativo_id == Ativo.id)
            .where(Ativo.deleted_at.is_(None), Ativo.id != (ativo_id or 0),
                   or_(AtivoSmartphone.imei1 == imei, AtivoSmartphone.imei2 == imei)).limit(1)).first()
        if repetido:
            raise HTTPException(409, f"IMEI {imei} já cadastrado no aparelho {repetido[0] or repetido[1]}.")


def guardar_senha_email(ficha: AtivoSmartphone, senha: str | None) -> None:
    """Cifra e guarda. Vazia, apaga a que existe."""
    try:
        segredo = segredos.cifrar(senha)
    except segredos.ChaveMestraAusente:
        raise HTTPException(400, SEM_CHAVE) from None
    ficha.senha_email_cifrada = segredo.cifrado if segredo else None
    ficha.senha_email_versao = segredo.versao if segredo else None


def ler_senha_email(ficha: AtivoSmartphone) -> str:
    try:
        return segredos.decifrar(ficha.senha_email_cifrada, ficha.senha_email_versao) or ""
    except (segredos.ChaveMestraAusente, segredos.SegredoIlegivel):
        raise HTTPException(409, "Não foi possível abrir a senha: a chave de segurança do servidor mudou. Cadastre a senha de novo.") from None


def apagar_conta(ativo: Ativo) -> None:
    """O e-mail e a senha são da pessoa, não do aparelho: não passam para a próxima."""
    if ativo.smartphone is not None:
        ativo.smartphone.email_dono = None
        guardar_senha_email(ativo.smartphone, None)


@event.listens_for(Ativo.status, "set", active_history=True)
def _ao_devolver(ativo: Ativo, novo: Any, antigo: Any, _evento: Any) -> None:
    """Vale para todo caminho de volta: ficha, lote, empréstimo, desligamento e descarte."""
    if novo in (StatusAtivo.ESTOQUE, StatusAtivo.DESCARTADO) and isinstance(antigo, StatusAtivo) and antigo != novo:
        apagar_conta(ativo)


def candidatos(db: Session, planta_id: int | None) -> list[tuple[Ativo, str]]:
    """Celulares e tablets que ainda estão em Computadores, com o tipo de cada um."""
    consulta = (select(Ativo).outerjoin(AtivoTI, AtivoTI.ativo_id == Ativo.id)
                .where(Ativo.deleted_at.is_(None), Ativo.dominio == Dominio.TI, Ativo.status != StatusAtivo.DESCARTADO,
                       # O agente só roda em computador.
                       AtivoTI.inventario_em.is_(None))
                .options(selectinload(Ativo.categoria), selectinload(Ativo.ti)).order_by(Ativo.patrimonio, Ativo.id))
    if planta_id is not None:
        consulta = consulta.where(Ativo.planta_id == planta_id)
    saida = []
    for ativo in db.scalars(consulta):
        tipo = tipo_movel(ativo.categoria.nome if ativo.categoria else None, ativo.modelo, ativo.marca)
        if tipo:
            saida.append((ativo, tipo))
    return saida


def trazer(db: Session, ids: list[int], planta_id: int | None, user: Usuario, ip: str | None) -> int:
    """Muda os aparelhos de inventário. O registro é o mesmo: dono, termos e histórico continuam."""
    escolhidos = [(a, tipo) for a, tipo in candidatos(db, planta_id) if a.id in set(ids)]
    if len(escolhidos) != len(set(ids)):
        raise HTTPException(409, "A lista mudou. Abra de novo e confira os aparelhos.")
    categorias = {a.categoria for a, _ in escolhidos if a.categoria is not None}
    for ativo, tipo in escolhidos:
        ficha = ativo.ti
        antes = {k: v for k in ("hostname", "mac_address", "ip", "so", "cpu", "ram_gb", "armazenamento_gb")
                 if (v := getattr(ficha, k, None)) not in (None, "")}
        if ativo.campos_extras:
            antes["campos_extras"] = ativo.campos_extras
        ativo.smartphone = AtivoSmartphone(tipo=tipo, so=antes.get("so"), armazenamento_gb=antes.get("armazenamento_gb"))
        ativo.ti = None
        ativo.dominio = Dominio.SMARTPHONE
        audit(db, user, ACAO_MUDANCA, "ativo", ativo.id, ip=ip, diff={"de": "ti", "para": "smartphone", "ficha": antes})
    db.flush()
    levar_cadastros(db, categorias, Dominio.SMARTPHONE)
    return len(escolhidos)


def levar_cadastros(db: Session, categorias: set[Categoria], destino: Dominio) -> None:
    """A categoria e os campos extras dela acompanham os aparelhos.

    Se ainda houver equipamento da mesma categoria em Computadores, ela passa
    a valer para todos os inventários.
    """
    for categoria in categorias:
        if categoria.dominio != Dominio.TI:
            continue
        ficou = db.scalar(select(Ativo.id).where(Ativo.categoria_id == categoria.id, Ativo.dominio == Dominio.TI,
                                                 Ativo.deleted_at.is_(None)).limit(1))
        categoria.dominio = None if ficou else destino
    for campo in db.scalars(select(CampoExtra).where(CampoExtra.dominio == Dominio.TI,
                                                     CampoExtra.categoria_id.in_([c.id for c in categorias]))):
        campo.dominio = None


def liberar_acesso(db: Session) -> int:
    """Uma vez, na atualização: quem já abria Computadores também abre Smartphones.

    Os celulares ficavam em Computadores. Sem isto, sumiriam para quem já os
    via. Depois, o que vale é o que o administrador marcar em Usuários.
    """
    config = obter_config(db)
    if config.smartphones_liberados:
        return 0
    mudou = 0
    for perfil in db.scalars(select(PerfilAcesso)):
        novo = _com_smartphone((perfil.permissoes or {}).get("inventarios"))
        if novo:
            perfil.permissoes = {**perfil.permissoes, "inventarios": novo}
            mudou += 1
    for linha in db.scalars(select(AcessoUsuario)):
        novo = _com_smartphone((linha.mudancas or {}).get("inventarios"))
        if novo:
            linha.mudancas = {**linha.mudancas, "inventarios": novo}
            mudou += 1
    config.smartphones_liberados = True
    return mudou


def _com_smartphone(inventarios: list[str] | None) -> list[str] | None:
    if not inventarios or "ti" not in inventarios or "smartphone" in inventarios:
        return None
    return [*inventarios, "smartphone"]
