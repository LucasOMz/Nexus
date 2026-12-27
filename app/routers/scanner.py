"""Scanner / leitura de ativos.

Feito para LEITOR FÍSICO de QR Code (que digita o código como teclado) e para
digitação manual do identificador. NÃO usa câmera.

Fluxo:
  1. O leitor digita o payload assinado (`TIATIVO:...`) + Enter, OU o usuário
     digita o patrimônio / nº de série / id.
  2. `POST /scanner/buscar` resolve o ativo e devolve um resumo com as ações.

Existe ainda o caso das **etiquetas em branco** (`TIZERADO:...`): geradas sem
ativo, para colar no equipamento e cadastrar depois. Ao ler uma delas, a
resposta vem com `tipo="zerado"` e a tela abre o cadastro já vinculado.
"""
from __future__ import annotations

from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from app.core.deps import get_current_user, require_module
from app.core.permissoes import pode_acao
from app.core.planta import aplicar_filtro, planta_ativa_obrigatoria
from app.core.rate_limit import scan_limiter
from app.database import get_db
from app.models.core import Ativo, LogAuditoria, Usuario
from app.models.ti import AtivoTI
from app.services import donos, zerado_service
from app.services.audit_service import audit
from app.services.qr_service import (
    extrair_codigo_zerado,
    resolver_codigo,
    validar_assinatura_zerado,
)

router = APIRouter(prefix="/scanner", tags=["scanner"], dependencies=[Depends(require_module("scanner"))])


class BuscarRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    codigo: str = Field(min_length=1, max_length=500)


class AtivoResumo(BaseModel):
    id: int
    patrimonio: str
    modelo: str | None = None
    marca: str | None = None
    dominio: str
    status: str
    numero_serie: str | None = None
    foto_id: int | None = None
    contador_paginas: int | None = None
    origem: str  # qr | qr_sem_assinatura | qr_zerado | id | patrimonio | serie
    # None = não veio de payload QR. True/False = assinatura conferida ou não.
    assinatura_valida: bool | None = None
    pode_escrever: bool = False
    # O que a tela de leitura mostra de cara, sem abrir a ficha.
    planta_id: int | None = None
    planta: str | None = None
    localizacao_id: int | None = None
    localizacao: str | None = None
    com_quem: str | None = None
    hostname: str | None = None
    data_garantia: date | None = None
    # Leitura anterior a esta (a última vez que alguém bipou o equipamento).
    ultima_leitura_em: datetime | None = None


class ZeradoResumo(BaseModel):
    """Etiqueta em branco AINDA sem ativo — a tela abre o cadastro."""

    id: int
    codigo: str
    payload: str
    lote: str
    dominio: str | None = None  # inventário para o qual a etiqueta foi gerada
    assinatura_valida: bool = True
    pode_escrever: bool = False


class LeituraOut(BaseModel):
    """`tipo="ativo"` → achou um ativo. `tipo="zerado"` → etiqueta em branco livre."""

    tipo: str
    ativo: AtivoResumo | None = None
    zerado: ZeradoResumo | None = None


def _leitura_anterior(db: Session, ativo_id: int) -> datetime | None:
    """Quando o equipamento foi lido pela última vez — antes desta leitura."""
    return (
        db.query(LogAuditoria.created_at)
        .filter(LogAuditoria.acao == "scan", LogAuditoria.entidade == "ativo",
                LogAuditoria.entidade_id == ativo_id)
        .order_by(LogAuditoria.created_at.desc())
        .limit(1)
        .scalar()
    )


def _resumo_ativo(db: Session, ativo: Ativo, origem: str, assinatura: bool | None, user: Usuario,
                  ultima_leitura: datetime | None = None) -> AtivoResumo:
    planta = getattr(ativo, "planta", None)
    local = getattr(ativo, "localizacao", None)
    return AtivoResumo(
        planta_id=ativo.planta_id,
        planta=planta.nome if planta is not None else None,
        localizacao_id=ativo.localizacao_id,
        localizacao=local.nome if local is not None else None,
        com_quem=donos.nomes(db, [ativo])[ativo.id],
        hostname=ativo.hostname,
        data_garantia=ativo.data_garantia,
        ultima_leitura_em=ultima_leitura,
        id=ativo.id,
        patrimonio=ativo.patrimonio,
        modelo=ativo.modelo,
        marca=ativo.marca,
        dominio=ativo.dominio.value,
        status=ativo.status.value,
        numero_serie=ativo.numero_serie,
        foto_id=ativo.foto_id,
        contador_paginas=ativo.impressora.contador_paginas if ativo.impressora else None,
        origem=origem,
        assinatura_valida=assinatura,
        pode_escrever=pode_acao(user, "pode_escrever"),
    )


@router.post("/buscar", response_model=LeituraOut)
def buscar(
    body: BuscarRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
) -> LeituraOut:
    """Resolve o que foi lido: ativo (QR, id, patrimônio, série) ou etiqueta em branco.

    O ID dentro do payload resolve o ativo no escopo do usuário.
    A assinatura é conferida em separado e, quando
    `QR_EXIGIR_ASSINATURA=false`, não bloqueia a leitura — mas fica auditada.
    """
    if not scan_limiter.is_allowed(str(user.id)):
        raise HTTPException(429, "Muitas leituras. Aguarde um instante.",
                            headers={"Retry-After": str(scan_limiter.window_seconds)})

    codigo = body.codigo.strip()
    ip = request.client.host if request.client else None
    ativos = aplicar_filtro(
        db.query(Ativo).options(selectinload(Ativo.impressora), selectinload(Ativo.ti),
                                selectinload(Ativo.localizacao), selectinload(Ativo.emprestado_para))
        .filter(Ativo.deleted_at.is_(None)),
        Ativo,
        planta_id,
    )

    # ------------------------------------------------------------------
    # 0) Etiqueta EM BRANCO (gerada sem ativo).
    #
    # Aceita as DUAS formas, porque a etiqueta imprime o QR e também o código
    # em letras grandes (para digitação quando o leitor falha):
    #   * payload completo → TIZERADO:8S7CW9F2XM:1700:assinatura
    #   * só o código      → 8S7CW9F2XM
    # ------------------------------------------------------------------
    codigo_zerado = extrair_codigo_zerado(codigo)
    etiqueta = None
    if codigo_zerado:
        etiqueta = zerado_service.localizar(db, codigo_zerado, planta_id)
        if etiqueta is None:
            raise HTTPException(
                404,
                "Etiqueta em branco não reconhecida por este sistema. "
                "Confira se ela foi gerada aqui (e se o QR_HMAC_SECRET não mudou).",
            )
    elif ":" not in codigo:
        # Não parece um payload nosso: pode ser o código curto da etiqueta.
        etiqueta = zerado_service.localizar(db, codigo, planta_id)

    if etiqueta is not None:
        # Sem payload não há assinatura a conferir — o código curto só existe
        # se a etiqueta foi gerada aqui (a tabela é a fonte da verdade).
        assinatura_ok = validar_assinatura_zerado(codigo) if codigo_zerado else True
        if codigo_zerado and not assinatura_ok:
            from app.config import settings

            if settings.qr_exigir_assinatura:
                raise HTTPException(400, "A assinatura desta etiqueta em branco não confere.")
            audit(db, user, "scan", "qr_zerado", etiqueta.id, ip=ip,
                  diff={"origem": "zerado_sem_assinatura", "codigo": etiqueta.codigo})

        # Já vinculada: comporta-se como qualquer etiqueta de ativo.
        if etiqueta.ativo_id:
            ativo = ativos.filter(Ativo.id == etiqueta.ativo_id).first()
            if ativo is None:
                raise HTTPException(
                    404,
                    "Nenhum ativo encontrado para a etiqueta lida.",
                )
            anterior = _leitura_anterior(db, ativo.id)
            audit(db, user, "scan", "ativo", ativo.id, ip=ip,
                  diff={"origem": "qr_zerado", "assinatura_valida": assinatura_ok})
            db.commit()
            return LeituraOut(tipo="ativo", ativo=_resumo_ativo(db, ativo, "qr_zerado", assinatura_ok, user, anterior))

        # Livre: devolve os dados para a tela abrir o cadastro.
        return LeituraOut(
            tipo="zerado",
            zerado=ZeradoResumo(
                id=etiqueta.id,
                codigo=etiqueta.codigo,
                payload=etiqueta.payload,
                lote=etiqueta.lote,
                dominio=etiqueta.dominio,
                assinatura_valida=assinatura_ok,
                pode_escrever=pode_acao(user, "pode_escrever"),
            ),
        )

    # ------------------------------------------------------------------
    # Fluxo normal (ativo já existente).
    # ------------------------------------------------------------------
    ativo = None
    origem = ""
    assinatura_valida: bool | None = None

    # 1) Payload QR (ID extraído do próprio código).
    ativo_id, assinatura_ok = resolver_codigo(codigo)
    if ativo_id is not None:
        ativo = ativos.filter(Ativo.id == ativo_id).first()
        assinatura_valida = assinatura_ok
        origem = "qr" if assinatura_ok else "qr_sem_assinatura"
    # 2) Id numérico.
    elif codigo.isdigit():
        ativo = ativos.filter(Ativo.id == int(codigo)).first()
        origem = "id"
    # 3) Patrimônio / nº de série.
    else:
        ativo = (
            ativos
            .outerjoin(AtivoTI, AtivoTI.ativo_id == Ativo.id)
            .filter(
                or_(
                    Ativo.patrimonio.ilike(codigo),
                    Ativo.numero_serie.ilike(codigo),
                    # O hostname é como a máquina é conhecida na rede: o técnico
                    # digita "DTAT0001" na tela de leitura em vez de procurar a
                    # etiqueta. Sem esta junção, o código não achava nada.
                    AtivoTI.hostname.ilike(codigo),
                ),
            )
            .first()
        )
        origem = "patrimonio"

    if ativo is None:
        raise HTTPException(404, f"Nenhum ativo encontrado para o código lido: {codigo[:60]}")

    anterior = _leitura_anterior(db, ativo.id)
    audit(db, user, "scan", "ativo", ativo.id, ip=ip,
          diff={"origem": origem, "assinatura_valida": assinatura_valida})
    db.commit()

    return LeituraOut(tipo="ativo", ativo=_resumo_ativo(db, ativo, origem, assinatura_valida, user, anterior))
