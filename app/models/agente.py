"""Agentes — códigos de instalação, tokens de máquina e fila de cadastro.

## O modelo em três peças

1. **`CodigoInstalacao`** — o portão. Gerado no painel, com validade e limite
   de usos. Serve **só para registrar**: não lê inventário, não altera ativo.

2. **`TokenAgente`** — a credencial de operação. Nasce na troca do código e
   vale para **uma** máquina. É o que o agente usa em toda coleta.

3. **`EquipamentoPendente`** — a fila. Máquina que apareceu sem serial válido
   (ou sem ativo cadastrado) fica aqui até alguém decidir o identificador.

## Duas decisões de segurança que valem explicar

### Segredos são guardados com hash

Nem o código de instalação nem o token ficam em texto no banco. Se o dump
vazar, ninguém consegue usá-los.

**O custo**: o código só pode ser **mostrado uma vez**, na criação. Perdeu,
gera outro. É o comportamento certo para um segredo — e é o mesmo que o
sistema já faz com a senha.

### O token pertence a um ativo

`TokenAgente.ativo_id` não é decoração: o endpoint de inventário usa esse
vínculo para decidir **em qual ativo escrever**. Um token vazado escreve
inventário de **uma** máquina, e nada mais.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, BaseModel


class CodigoInstalacao(BaseModel, Base):
    id: Mapped[int] = mapped_column(primary_key=True)
    """Código que autoriza o registro de máquinas.

    ## Por que não um código fixo de frota

    Um código permanente significa que uma cópia vazada permite registrar
    máquinas para sempre. Com validade e limite de usos, a janela de
    exposição é **a implantação** — não a vida do parque.

    Para 3.000 máquinas, usa-se **um** código com `usos_max = 3500` e
    validade de alguns dias, revogado ao fim da distribuição.
    """

    __tablename__ = "codigos_instalacao"

    # Guarda o SHA-256, não o código. Mostrado uma única vez, na criação.
    # Planta dona das máquinas registradas com este código.
    #
    # O agente não tem sessão: sem isto, toda máquina da frota nasce na
    # primeira planta ativa. Quem monta o pacote de implantação é que sabe
    # para qual filial ele vai.
    #
    # Nulo nos códigos criados antes desta coluna: eles continuam válidos e
    # caem na primeira planta ativa, como antes.
    planta_id: Mapped[int | None] = mapped_column(ForeignKey("plantas.id"), index=True)

    codigo_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    # Valor em claro, para poder ser mostrado de novo na lista.
    # Nullable porque códigos criados antes desta coluna não o têm —
    # para eles a tela mostra só o prefixo.
    codigo_valor: Mapped[str | None] = mapped_column(String(32))
    # Prefixo legível ("A7K2-…") para o administrador identificar qual é qual
    # na lista sem precisar do valor completo.
    prefixo: Mapped[str] = mapped_column(String(16))

    rotulo: Mapped[str | None] = mapped_column(String(120))
    usos_max: Mapped[int] = mapped_column(Integer, default=1)
    usos_feitos: Mapped[int] = mapped_column(Integer, default=0)

    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revogado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    criado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    criado_por: Mapped[object | None] = relationship("Usuario", foreign_keys=[criado_por_id])

    @property
    def esgotado(self) -> bool:
        # None antes do primeiro flush: default=0 vale no INSERT, não na
        # construção do objeto. Sem o or 0, comparar com >= estoura
        # TypeError e a tela quebra ao montar um código novo.
        return (self.usos_feitos or 0) >= (self.usos_max or 1)

    @property
    def util(self) -> bool:
        """Pode ser usado agora?

        Três condições: não revogado, não esgotado, não expirado. Ficam juntas
        aqui para que a regra exista num lugar só — o endpoint de registro e a
        tela precisam da mesma resposta.
        """
        if self.revogado_em is not None:
            return False
        if self.esgotado:
            return False
        if self.expira_em is None:
            return True
        # SQLite devolve datetime sem fuso; comparar com um com fuso estoura
        # TypeError. Normalizar para UTC cobre os dois bancos.
        expira = self.expira_em
        if expira.tzinfo is None:
            expira = expira.replace(tzinfo=timezone.utc)
        return expira > datetime.now(timezone.utc)


class TokenAgente(BaseModel, Base):
    id: Mapped[int] = mapped_column(primary_key=True)
    """Credencial de uma máquina registrada.

    O token em claro só existe duas vezes: na resposta do registro e no DPAPI
    da máquina. Aqui fica o hash.
    """

    __tablename__ = "tokens_agente"

    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    prefixo: Mapped[str] = mapped_column(String(16))

    ativo_id: Mapped[int] = mapped_column(ForeignKey("ativos.id"), index=True)
    ativo: Mapped[object | None] = relationship("Ativo", foreign_keys=[ativo_id])

    hostname: Mapped[str | None] = mapped_column(String(120))
    serial: Mapped[str | None] = mapped_column(String(120))

    ultimo_uso_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ultimo_contato_acoes_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ultimo_ip: Mapped[str | None] = mapped_column(String(64))
    revogado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # O valor do token serve, ele mesmo, como credencial ("Bearer <token>")?
    #
    # Verdadeiro nos tokens do agente 1.1, que guardam esse segredo fixo na
    # máquina. Falso nos vínculos do agente 1.2: neles o token é só o elo
    # entre o dispositivo aprovado e o ativo, e a credencial de cada envio é
    # uma sessão curta obtida com a chave do próprio dispositivo.
    aceita_token_fixo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class DispositivoAgente(BaseModel, Base):
    """Máquina identificada pela própria chave (agente 1.2 em diante).

    ## A identidade é a chave, não o serial

    O agente gera um par de chaves ECDSA P-256 na instalação. A privada não
    sai da máquina (TPM quando existe; senão, o repositório de chaves do
    Windows ou um arquivo legível só pelo root no Linux). O Nexus guarda só
    a pública. Serial, UUID da placa e hostname ficam como atributos, para
    achar o ativo e avisar de conflitos — nunca para decidir quem é quem.

    Por isso uma máquina não derruba outra: dois equipamentos com o mesmo
    serial viram dois dispositivos distintos, e o segundo cai na fila com o
    aviso de serial duplicado.

    ## Estados

    pendente → aprovado → (suspenso ↔ aprovado) → revogado/substituido
    pendente → recusado (→ pendente, se a TI reconsiderar)
    """

    __tablename__ = "dispositivos_agente"
    __table_args__ = (
        Index("ix_dispositivos_agente_estado", "estado", "id"),
        Index("ix_dispositivos_agente_ativo", "ativo_id", "estado"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # "P256:<x em base64url>.<y em base64url>" e o SHA-256 dos 64 bytes x||y.
    chave_publica: Mapped[str] = mapped_column(String(200))
    chave_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    # tpm | windows | arquivo — onde a chave privada está guardada.
    protecao: Mapped[str | None] = mapped_column(String(20))
    sistema: Mapped[str | None] = mapped_column(String(20))
    versao_agente: Mapped[str | None] = mapped_column(String(40))

    estado: Mapped[str] = mapped_column(String(20), default="pendente")
    # Por que está na fila: lista separada por vírgula (novo, reinstalacao,
    # serial_duplicado, fora_do_dominio, sem_planta...).
    motivos: Mapped[str | None] = mapped_column(String(400))
    # Texto livre da TI (motivo da recusa/revogação) ou o motivo da suspensão.
    motivo_estado: Mapped[str | None] = mapped_column(String(400))
    codigo_conferencia: Mapped[str] = mapped_column(String(12))

    # O que a máquina disse ser, no último contato.
    hostname: Mapped[str | None] = mapped_column(String(120), index=True)
    dominio: Mapped[str | None] = mapped_column(String(160))
    no_dominio: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    serial: Mapped[str | None] = mapped_column(String(120), index=True)
    uuid_placa: Mapped[str | None] = mapped_column(String(64), index=True)
    sid_maquina: Mapped[str | None] = mapped_column(String(64))
    mac: Mapped[str | None] = mapped_column(String(64))
    ip: Mapped[str | None] = mapped_column(String(64))
    so: Mapped[str | None] = mapped_column(String(160))
    fabricante: Mapped[str | None] = mapped_column(String(120))
    modelo: Mapped[str | None] = mapped_column(String(160))
    usuario: Mapped[str | None] = mapped_column(String(160))
    # Último inventário recebido enquanto pendente. Aplicado no ativo no
    # momento da aprovação, para a ficha nascer preenchida.
    inventario_json: Mapped[str | None] = mapped_column(Text)

    codigo_id: Mapped[int | None] = mapped_column(ForeignKey("codigos_instalacao.id"))
    planta_id: Mapped[int | None] = mapped_column(ForeignKey("plantas.id"))
    ativo_id: Mapped[int | None] = mapped_column(ForeignKey("ativos.id"))
    token_agente_id: Mapped[int | None] = mapped_column(ForeignKey("tokens_agente.id"))
    substituido_por_id: Mapped[int | None] = mapped_column(ForeignKey("dispositivos_agente.id"))

    visto_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    avaliado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # automatica_ad | automatica_codigo | reinstalacao | migracao | manual
    aprovacao: Mapped[str | None] = mapped_column(String(30))
    aprovado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    aprovado_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    decidido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decidido_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))

    # Conta de computador no AD: ativa | desativada | inexistente.
    ad_estado: Mapped[str | None] = mapped_column(String(20))
    ad_verificado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Exceção por máquina à regra "suspender quando desativado no AD".
    ignorar_ad: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class DesafioAgente(Base):
    """Número de uso único que o dispositivo assina para abrir uma sessão."""

    __tablename__ = "desafios_agente"

    id: Mapped[int] = mapped_column(primary_key=True)
    dispositivo_id: Mapped[int] = mapped_column(ForeignKey("dispositivos_agente.id", ondelete="CASCADE"), index=True)
    valor_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SessaoAgente(Base):
    """Credencial curta (1 hora) de um dispositivo aprovado.

    Só o hash fica no banco. Vazou? Vale até expirar, e a próxima exige a
    chave da máquina de novo.
    """

    __tablename__ = "sessoes_agente"

    id: Mapped[int] = mapped_column(primary_key=True)
    dispositivo_id: Mapped[int] = mapped_column(ForeignKey("dispositivos_agente.id", ondelete="CASCADE"), index=True)
    token_agente_id: Mapped[int] = mapped_column(ForeignKey("tokens_agente.id"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ColetaAgenteLote(Base):
    __tablename__ = "coletas_agente_lote"

    id: Mapped[int] = mapped_column(primary_key=True)
    planta_id: Mapped[int | None] = mapped_column(ForeignKey("plantas.id"), index=True)
    solicitante_nome: Mapped[str] = mapped_column(String(160))
    solicitada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    total: Mapped[int] = mapped_column(Integer)
    sem_agente: Mapped[int] = mapped_column(Integer)
    ja_solicitados: Mapped[int] = mapped_column(Integer)


class AcaoAgente(Base):
    __tablename__ = "acoes_agente"
    __table_args__ = (
        Index("ix_acoes_agente_fila", "token_id", "estado", "id"),
        Index("ix_acoes_agente_historico", "ativo_id", "planta_id", "id"),
        Index("ix_acoes_agente_lote_entrega", "lote_entregue_em"),
        Index("ix_acoes_agente_lote_itens", "lote_id", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    token_id: Mapped[int] = mapped_column(ForeignKey("tokens_agente.id"))
    ativo_id: Mapped[int] = mapped_column(ForeignKey("ativos.id"))
    planta_id: Mapped[int | None] = mapped_column(ForeignKey("plantas.id"))
    solicitante_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id", ondelete="SET NULL"))
    solicitante_nome: Mapped[str] = mapped_column(String(160))
    tipo: Mapped[str] = mapped_column(String(32))
    estado: Mapped[str] = mapped_column(String(20))
    solicitada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    encerrada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resultado: Mapped[str | None] = mapped_column(String(32))
    lote_id: Mapped[int | None] = mapped_column(ForeignKey("coletas_agente_lote.id"))
    lote_alvo: Mapped[str | None] = mapped_column(String(160))
    lote_entregue_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EquipamentoPendente(BaseModel, Base):
    id: Mapped[int] = mapped_column(primary_key=True)
    """Máquina que o agente encontrou e o servidor não reconheceu.

    ## Por que não criar direto

    Sem serial confiável — placa branca devolve `To be filled by O.E.M.` —,
    criar automaticamente faria quarenta máquinas distintas casarem com o
    mesmo identificador e virarem uma só.

    Aqui elas esperam decisão humana: qual MAC, hostname ou patrimônio é o
    identificador desta máquina.
    """

    __tablename__ = "equipamentos_pendentes"

    serial_bruto: Mapped[str | None] = mapped_column(String(120), index=True)
    hostname: Mapped[str | None] = mapped_column(String(120), index=True)
    mac: Mapped[str | None] = mapped_column(String(64), index=True)
    ip: Mapped[str | None] = mapped_column(String(64))

    # O payload inteiro, para o administrador ver o que é a máquina antes de
    # decidir. É dado de origem não confiável: guardado, nunca interpretado
    # sem validação.
    payload_json: Mapped[str] = mapped_column(Text, default="{}")

    # Por que entrou na fila — "sem_serial", "serial_nao_cadastrado",
    # "serial_invalido". A tela agrupa por isto.
    motivo: Mapped[str] = mapped_column(String(40), default="sem_serial", index=True)

    visto_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Última vez que a mesma máquina se apresentou sem ser resolvida. Serve
    # para ordenar por atividade e para não criar linha nova a cada coleta.
    ultima_vez_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    resolvido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolvido_por_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    ativo_criado_id: Mapped[int | None] = mapped_column(ForeignKey("ativos.id"))
