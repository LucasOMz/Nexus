"""Schemas de ativos e suas extensões (TI / Impressora)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, SecretStr, StringConstraints, model_validator

from app.models.enums import (
    Conectividade,
    Dominio,
    FormaAquisicao,
    StatusAtivo,
    TipoImpressao,
    TipoItem,
    TipoSuprimento,
)
from app.schemas.common import SemVazios
from app.schemas.datas import DatasComFuso


class AtivoTIBase(SemVazios):
    model_config = ConfigDict(extra="forbid")

    hostname: str | None = Field(default=None, max_length=120)
    mac_address: str | None = Field(default=None, max_length=17)
    ip: str | None = Field(default=None, max_length=45)
    so: str | None = Field(default=None, max_length=120)
    dominio_ad: str | None = Field(default=None, max_length=120)
    cpu: str | None = Field(default=None, max_length=120)
    ram_gb: int | None = Field(default=None, ge=0)
    armazenamento_gb: int | None = Field(default=None, ge=0)


class AtivoTIOut(AtivoTIBase):
    model_config = ConfigDict(from_attributes=True)

    ativo_id: int

    # Somente leitura: vem do agente, não de formulário. Sem estes campos a
    # tela de "Detalhes Completos" receberia a ficha sem o inventário e sem
    # a data da coleta — e mostraria tudo vazio.
    inventario_json: str | None = None
    inventario_em: datetime | None = None


class AtivoImpressoraBase(SemVazios):
    model_config = ConfigDict(extra="forbid")

    ip: str | None = Field(default=None, max_length=45)
    hostname: str | None = Field(default=None, max_length=120)
    driver: str | None = Field(default=None, max_length=200)
    tipo_impressao: TipoImpressao = TipoImpressao.LASER
    colorida: bool = False
    contador_paginas: int = Field(default=0, ge=0)
    conectividade: Conectividade = Conectividade.REDE


class AtivoImpressoraOut(AtivoImpressoraBase):
    model_config = ConfigDict(from_attributes=True)

    ativo_id: int


EmailDoDono = Annotated[str, StringConstraints(strip_whitespace=True, max_length=160, pattern=r"^[^@\s]+@[^@\s]+$")]


class AtivoSmartphoneBase(SemVazios):
    model_config = ConfigDict(extra="forbid")

    tipo: Literal["smartphone", "tablet"] = "smartphone"
    imei1: str | None = Field(default=None, max_length=30)
    imei2: str | None = Field(default=None, max_length=30)
    armazenamento_gb: int | None = Field(default=None, ge=1, le=100_000)
    cor: str | None = Field(default=None, max_length=40)
    so: str | None = Field(default=None, max_length=120)
    acessorios: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]] | None = Field(
        default=None, max_length=20)
    email_dono: EmailDoDono | None = None


class AtivoSmartphoneIn(AtivoSmartphoneBase):
    # Ausente: a senha guardada continua. Vazia: é apagada.
    senha_email: SecretStr | None = Field(default=None, max_length=200)


class SenhaEmailPedido(SemVazios):
    model_config = ConfigDict(extra="forbid")

    para: Literal["mostrar", "copiar"] = "mostrar"


class LinhaDoAparelho(SemVazios):
    model_config = ConfigDict(from_attributes=True)

    id: int
    numero: str
    operadora: str
    plano: str | None = None
    valor_mensal: float | None = None
    desde: date | None = None


class AtivoSmartphoneOut(AtivoSmartphoneBase):
    model_config = ConfigDict(from_attributes=True)

    ativo_id: int
    linha: LinhaDoAparelho | None = None
    # Só diz se existe: a senha nunca sai por aqui.
    tem_senha_email: bool = False


class AtivoInfraBase(SemVazios):
    model_config = ConfigDict(extra="forbid")

    tipo: Literal["switch", "roteador", "firewall", "access_point", "servidor", "storage", "nobreak", "pdu", "camera", "gravador",
                  "patch_panel", "rack", "outro"] = "outro"
    nome: str | None = Field(default=None, max_length=120)
    ip: str | None = Field(default=None, max_length=45)
    mac: str | None = Field(default=None, max_length=30)
    firmware: str | None = Field(default=None, max_length=120)
    rack_id: int | None = None
    rack_u: int | None = Field(default=None, ge=1, le=60)
    altura_u: int | None = Field(default=None, ge=1, le=60)
    energia_id: int | None = None
    peso_kg: float | None = Field(default=None, ge=0, le=5000)
    consumo_w: int | None = Field(default=None, ge=0, le=100_000)
    suporte_empresa: str | None = Field(default=None, max_length=120)
    suporte_telefone: str | None = Field(default=None, max_length=40)
    suporte_contrato: str | None = Field(default=None, max_length=60)
    suporte_ate: date | None = None
    # Conferidos por tipo em `services/infraestrutura.limpar_dados`.
    dados: dict[str, Any] | None = None


class AtivoInfraOut(AtivoInfraBase):
    model_config = ConfigDict(from_attributes=True)

    ativo_id: int


class AtivoBase(SemVazios):
    model_config = ConfigDict(extra="forbid")

    # --- IDENTIFICADOR PRINCIPAL -----------------------------------------
    #
    # `numero_serie` obrigatório: é ele que identifica o ativo.
    # `patrimonio` opcional: numeração interna, que nem toda empresa usa.
    #
    # Modelo e schema PRECISAM concordar. Divergir aqui foi o que quebrou a
    # edição de ativo antes — o formulário mandava, o schema recusava.
    numero_serie: str = Field(min_length=1, max_length=160)
    patrimonio: str | None = Field(default=None, max_length=80)
    modelo: str | None = Field(default=None, max_length=160)
    marca: str | None = Field(default=None, max_length=120)
    categoria_id: int | None = None
    fornecedor_id: int | None = None
    localizacao_id: int | None = None
    departamento_id: int | None = None
    data_aquisicao: date | None = None
    data_garantia: date | None = None
    valor: float | None = Field(default=None, ge=0)
    observacoes: str | None = None
    foto_id: int | None = None

    # --- Como o equipamento chegou ao parque ------------------------------
    # O padrão COMPRADO preserva o comportamento anterior: todo ativo
    # cadastrado por um cliente que não conhece o campo continua comprado,
    # que é o que ele sempre foi.
    forma_aquisicao: FormaAquisicao | None = None
    # Contrato do qual o ativo faz parte (locação/comodato/compra em lote).
    contrato_id: int | None = None
    # Preço de compra ao fim da locação, quando o contrato já o define.
    valor_residual: float | None = Field(default=None, ge=0)
    nota_fiscal: str | None = Field(default=None, max_length=60)
    # Campos extras cadastrados pela empresa: {"<id do campo>": valor}.
    campos_extras: dict[str, Any] | None = None


class AtivoCreate(AtivoBase):
    dominio: Dominio
    tipo_item: TipoItem = TipoItem.ATIVO
    status: StatusAtivo = StatusAtivo.ESTOQUE
    # Payload da etiqueta EM BRANCO que foi lida (TIZERADO:...). Serve para
    # vincular a etiqueta já impressa ao equipamento que está sendo cadastrado.
    # Payload TIATIVO vindo do cliente é ignorado (o sistema gera o seu).
    qr_payload: str | None = None
    ti: AtivoTIBase | None = None
    impressora: AtivoImpressoraBase | None = None
    smartphone: AtivoSmartphoneIn | None = None
    infra: AtivoInfraBase | None = None


class AtivoUpdate(SemVazios):
    """Atualização de ativo.

    `dominio` e `tipo_item` são aceitos **apenas por compatibilidade**: o
    formulário envia os dois no mesmo corpo do cadastro e da edição. Eles NÃO
    alteram o ativo (o inventário é definido na criação, porque determina qual
    extensão 1:1 existe). Se vierem diferentes, a API responde com erro claro.
    """

    model_config = ConfigDict(extra="forbid")

    patrimonio: str | None = Field(default=None, min_length=1, max_length=80)
    numero_serie: str | None = Field(default=None, max_length=160)
    modelo: str | None = Field(default=None, max_length=160)
    marca: str | None = Field(default=None, max_length=120)
    status: StatusAtivo | None = None
    dominio: Dominio | None = None
    tipo_item: TipoItem | None = None
    categoria_id: int | None = None
    fornecedor_id: int | None = None
    localizacao_id: int | None = None
    departamento_id: int | None = None
    data_aquisicao: date | None = None
    data_garantia: date | None = None
    valor: float | None = Field(default=None, ge=0)
    # --- Locação ---------------------------------------------------------
    #
    # **Faltavam aqui, e a edição do ativo quebrava com 422.**
    #
    # `AtivoUpdate` herda de `SemVazios`, e não de `AtivoBase` — então os
    # campos que a locação acrescentou entraram na criação e no retorno, mas
    # não na edição. O formulário os envia sempre; com `extra="forbid"`, o
    # salvamento era recusado com "campo não reconhecido".
    #
    # A mensagem ainda mandava "repassar ao suporte" — o pior desfecho
    # possível para um problema interno.
    forma_aquisicao: FormaAquisicao | None = None
    contrato_id: int | None = None
    valor_residual: float | None = Field(default=None, ge=0)
    nota_fiscal: str | None = Field(default=None, max_length=60)
    observacoes: str | None = None
    foto_id: int | None = None
    campos_extras: dict[str, Any] | None = None
    ti: AtivoTIBase | None = None
    impressora: AtivoImpressoraBase | None = None
    smartphone: AtivoSmartphoneIn | None = None
    infra: AtivoInfraBase | None = None


class AtivoOut(AtivoBase, DatasComFuso):
    model_config = ConfigDict(from_attributes=True)

    id: int
    # Sigla da planta — aparece na coluna "Planta" da tela de Ativos.
    planta_id: int | None = None
    planta_sigla: str | None = None
    contrato_numero: str | None = None
    # Nome de rede, venha de TI ou de impressora. Vem da propriedade
    # `Ativo.hostname`, que resolve qual das duas fichas está preenchida.
    #
    # Existe para a busca por hostname MOSTRAR o que casou: quem digita
    # "NTAT" precisa ver que o resultado é aquela máquina, e não desconfiar
    # de um item cujo texto não contém o que foi digitado.
    hostname: str | None = None
    # --- Empréstimo (preenchido enquanto o ativo está emprestado) ---------
    numero_chamado: str | None = None
    emprestado_em: date | None = None
    devolucao_prevista: date | None = None
    emprestado_para_id: int | None = None
    emprestado_para_nome: str | None = None

    # --- quem usa, segundo o agente -------------------------------------
    #
    # Preenchido pelas coletas. Não substitui `emprestado_para_id`: aquele é
    # a empresa entregando o equipamento, este é quem fez login na máquina.
    ultimo_usuario: str | None = None
    ultimo_usuario_em: datetime | None = None
    # O responsável pelo equipamento ou, sem ele, quem o agente viu usando.
    com_quem: str | None = None
    termo_entrega_assinado: bool = False
    emprestimo_atrasado: bool = False
    dominio: Dominio
    tipo_item: TipoItem
    status: StatusAtivo
    qr_payload: str | None = None
    ti: AtivoTIOut | None = None
    impressora: AtivoImpressoraOut | None = None
    smartphone: AtivoSmartphoneOut | None = None
    infra: AtivoInfraOut | None = None
    created_at: datetime
    updated_at: datetime


class StatusChange(SemVazios):
    model_config = ConfigDict(extra="forbid")

    status: StatusAtivo


LoginAD = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class BuscarColaboradorAD(SemVazios):
    model_config = ConfigDict(extra="forbid")

    login_ad: LoginAD


class AtribuirRequest(SemVazios):
    model_config = ConfigDict(extra="forbid")

    usuario_id: int | None = None
    login_ad: LoginAD | None = None
    funcionario_id: int | None = None
    localizacao_id: int | None = None
    observacoes: str | None = None

    @model_validator(mode="after")
    def validar_colaborador(self) -> AtribuirRequest:
        if [self.usuario_id, self.login_ad, self.funcionario_id].count(None) != 2:
            raise ValueError("Escolha uma pessoa da lista ou informe um login de rede.")
        return self


class SuprimentoBase(SemVazios):
    model_config = ConfigDict(extra="forbid")

    tipo: TipoSuprimento
    modelo: str | None = Field(default=None, max_length=160)
    cor: str | None = Field(default=None, max_length=60)
    rendimento_paginas: int | None = Field(default=None, ge=0)
    estoque_atual: int = Field(default=0, ge=0)
    estoque_minimo: int = Field(default=0, ge=0)


class SuprimentoCreate(SuprimentoBase):
    pass


class SuprimentoOut(SuprimentoBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ativo_id: int


class LeituraContadorCreate(SemVazios):
    model_config = ConfigDict(extra="forbid")

    contador: int = Field(ge=0)
    observacoes: str | None = None


class LeituraContadorOut(DatasComFuso):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ativo_id: int
    contador: int
    data_leitura: datetime
    observacoes: str | None = None
