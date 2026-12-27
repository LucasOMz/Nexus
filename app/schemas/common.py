"""Schemas comuns: envelope de paginação e entidades de cadastro (lookups)."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.core.permissoes import ESPECIAIS, NIVEL_MAXIMO
from app.models.enums import Dominio, PapelUsuario
from app.schemas.datas import DatasComFuso

T = TypeVar("T")


class SemVazios(BaseModel):
    """Converte strings vazias em `None` antes da validação.

    Formulários HTML enviam `""` para campos não preenchidos. Sem isso, um campo
    opcional tipado (e-mail, número, enum, data) falha na validação com um erro
    confuso — foi a causa do "email" vazio nos fornecedores.
    """

    @model_validator(mode="before")
    @classmethod
    def _strings_vazias_para_none(cls, dados: object) -> object:
        if isinstance(dados, dict):
            return {chave: (None if valor == "" else valor) for chave, valor in dados.items()}
        return dados


class Page(BaseModel, Generic[T]):
    """Envelope de paginação padronizado."""

    items: list[T]
    total: int
    page: int
    size: int
    pages: int


# ---------------------------------------------------------------------------
# Lookups (departamentos, localizações, fornecedores, categorias)
# ---------------------------------------------------------------------------
class DepartamentoBase(SemVazios):
    model_config = ConfigDict(extra="forbid")

    nome: str = Field(min_length=1, max_length=120)
    sigla: str | None = Field(default=None, max_length=20)
    gestor_id: int | None = None
    centro_custo: str | None = Field(default=None, max_length=30)


class DepartamentoCreate(DepartamentoBase):
    pass


class DepartamentoOut(DepartamentoBase, DatasComFuso):
    model_config = ConfigDict(from_attributes=True)

    id: int
    # Nulo = cadastro legado, anterior ao escopo por planta. A tela mostra
    # "todas" nesse caso, em vez de deixar em branco.
    planta_id: int | None = None
    arquivado_em: datetime | None = None
    created_at: datetime
    updated_at: datetime


class LocalizacaoBase(SemVazios):
    model_config = ConfigDict(extra="forbid")

    nome: str = Field(min_length=1, max_length=120)
    descricao: str | None = None
    # Sem andar, a sala não aparece no Mapa 3D por salas.
    andar: str | None = Field(default=None, max_length=40)


class LocalizacaoCreate(LocalizacaoBase):
    pass


class LocalizacaoOut(LocalizacaoBase, DatasComFuso):
    model_config = ConfigDict(from_attributes=True)

    id: int
    planta_id: int | None = None


class FornecedorBase(SemVazios):
    model_config = ConfigDict(extra="forbid")

    nome: str = Field(min_length=1, max_length=160)
    cnpj: str | None = Field(default=None, max_length=18)
    contato: str | None = Field(default=None, max_length=120)
    telefone: str | None = Field(default=None, max_length=30)
    email: EmailStr | None = None


class FornecedorCreate(FornecedorBase):
    pass


class FornecedorOut(FornecedorBase, DatasComFuso):
    model_config = ConfigDict(from_attributes=True)

    id: int
    planta_id: int | None = None


class CategoriaBase(SemVazios):
    model_config = ConfigDict(extra="forbid")

    nome: str = Field(min_length=1, max_length=120)
    dominio: Dominio | None = None
    descricao: str | None = None


class CategoriaCreate(CategoriaBase):
    pass


class CategoriaOut(CategoriaBase, DatasComFuso):
    model_config = ConfigDict(from_attributes=True)

    id: int
    planta_id: int | None = None


# ---------------------------------------------------------------------------
# Usuários (colaboradores do sistema) e permissões
# ---------------------------------------------------------------------------
class Permissoes(BaseModel):
    """Permissões granulares de um usuário."""

    model_config = ConfigDict(extra="forbid")

    inventarios: list[str] = []
    modulos: list[str] = []
    pode_escrever: bool = False
    pode_excluir: bool = False
    pode_acoes_agente: bool | None = None

    # Permissões que não são por módulo nem booleanas — hoje só
    # `licencas.ver_chave`.
    #
    # Revelar a chave de uma licença é diferente de ver a licença: a maioria
    # das pessoas precisa da primeira. Sem este campo o administrador não
    # tinha COMO conceder o acesso — `extra="forbid"` recusava o envio, e o
    # backend consultava algo que ninguém escrevia.
    permissoes_extra: list[str] = []


class MudancasAcesso(BaseModel):
    """O que a pessoa tem de diferente do perfil."""

    model_config = ConfigDict(extra="forbid")

    niveis: dict[str, int] | None = None
    especiais: dict[str, bool] | None = None
    inventarios: list[Literal["ti", "impressora", "smartphone", "infra"]] | None = Field(default=None, min_length=1, max_length=4)

    @field_validator("niveis")
    @classmethod
    def _niveis(cls, valor: dict[str, int] | None) -> dict[str, int] | None:
        for modulo, nivel in (valor or {}).items():
            if not 0 <= nivel <= NIVEL_MAXIMO.get(modulo, -1):
                raise ValueError("Permissão desconhecida ou acima do que o módulo oferece.")
        return valor

    @field_validator("especiais")
    @classmethod
    def _especiais(cls, valor: dict[str, bool] | None) -> dict[str, bool] | None:
        if set(valor or {}) - set(ESPECIAIS):
            raise ValueError("Permissão desconhecida.")
        return valor


class AcessoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    planta_id: int | None = Field(gt=0)  # None = todas as plantas
    perfil_id: int = Field(gt=0)
    mudancas: MudancasAcesso = Field(default_factory=MudancasAcesso)


class UsuarioBase(SemVazios):
    model_config = ConfigDict(extra="forbid")

    nome: str = Field(min_length=1, max_length=160)
    email: EmailStr
    papel: PapelUsuario = PapelUsuario.LEITOR
    departamento_id: int | None = None
    # Planta do usuário: tudo o que ele cadastrar fica nela.
    # None = acesso a TODAS as plantas (uso típico do administrador).
    planta_id: int | None = None
    ativo: bool = True
    chat_ia_ativo: bool = True
    permissoes: Permissoes | None = None
    # Uma linha por planta; a primeira é a principal. Com ela, `papel`,
    # `planta_id` e `permissoes` são ignorados (formato anterior).
    acessos: list[AcessoIn] | None = Field(default=None, max_length=200)
    # Usuário de logon no AD (`sAMAccountName`), quando a conta é de rede.
    # É por ele que a pessoa entra — o e-mail costuma ser diferente.
    login_ad: str | None = Field(default=None, max_length=120)


class UsuarioCreate(UsuarioBase):
    # Opcional quando a conta é do AD: a senha de rede é validada no diretório,
    # não aqui. Para contas locais continua obrigatória.
    senha: str | None = Field(default=None, min_length=6, max_length=128)

    # Exigir o cadastro da verificação em duas etapas no primeiro acesso.
    #
    # Ligado por padrão nas contas novas. Quem entra com senha de rede tem a
    # identidade confirmada, mas não a **posse do aparelho** — é isso que a
    # segunda etapa cobre. Desligue em equipamento compartilhado, onde ninguém
    # tem celular próprio.
    exigir_mfa: bool = True


class UsuarioUpdate(SemVazios):
    model_config = ConfigDict(extra="forbid")

    nome: str | None = Field(default=None, min_length=1, max_length=160)
    email: EmailStr | None = None
    papel: PapelUsuario | None = None
    departamento_id: int | None = None
    planta_id: int | None = None
    ativo: bool | None = None
    chat_ia_ativo: bool = True
    senha: str | None = Field(default=None, min_length=6, max_length=128)
    permissoes: Permissoes | None = None
    acessos: list[AcessoIn] | None = Field(default=None, max_length=200)
    login_ad: str | None = Field(default=None, max_length=120)


class UsuarioOut(DatasComFuso):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nome: str
    email: EmailStr
    papel: PapelUsuario
    departamento_id: int | None
    planta_id: int | None = None
    planta_sigla: str | None = None
    ativo: bool
    chat_ia_ativo: bool = True
    tour_inicial_pendente: bool = False
    # 'local' (senha no sistema, inclui o root) ou 'ad' (autentica no AD).
    origem: str = "local"
    # Usuario de logon no AD (sAMAccountName). Separado do e-mail porque
    # costuma ser diferente dele.
    login_ad: str | None = None
    # Módulos favoritos na barra lateral — vêm como LISTA, não como o JSON
    # cru que fica guardado no banco.
    barra_favoritos: list[str] = []
    barra_personalizada: bool = False
    # Ordem da lista INTEIRA da gaveta (também como lista). Separada dos
    # favoritos porque quem reordena mexe em todas as linhas, não só nas
    # marcadas.
    barra_ordem: list[str] = []
    # Tema de interface escolhido pela pessoa. Vai no login para a tela já
    # abrir no tema certo, sem piscar no padrão e trocar depois.
    tema: str | None = None
    # Cor de destaque, independente do claro/escuro.
    paleta: str | None = None
    fundo: str | None = None
    estilo: str | None = None
    # Idioma da interface. Vazio = português.
    idioma: str | None = None
    permissoes: dict | None = None
    # Calculado pelo backend (papel + customizações) — usado pelo frontend.
    permissoes_efetivas: dict = {}

    @field_validator("barra_favoritos", "barra_ordem", mode="before")
    @classmethod
    def _ler_lista_json(cls, valor):
        """O banco guarda um texto JSON; a API entrega uma lista.

        Aceita também `None` (usuário que nunca escolheu nada) e um JSON
        inválido — nesses casos devolve lista vazia em vez de estourar.
        """
        if valor is None or valor == "":
            return []
        if isinstance(valor, list):
            return [str(v) for v in valor if isinstance(v, str)]
        try:
            dados = json.loads(valor)
        except (ValueError, TypeError):
            return []
        return [str(v) for v in dados if isinstance(v, str)] if isinstance(dados, list) else []


class UsuarioResumo(BaseModel):
    """O que os formulários precisam para escolher uma pessoa.

    É o que recebe quem não administra contas: sem perfil, permissões,
    planta nem usuário de rede. `conta_ad` só diz se a pessoa entra pelo AD.
    """

    id: int
    nome: str
    # Só para quem cadastra (diferencia homônimos no empréstimo).
    email: str | None = None
    ativo: bool
    conta_ad: bool = False


class CampoExtraBase(SemVazios):
    model_config = ConfigDict(extra="forbid")

    nome: str = Field(min_length=1, max_length=80)
    tipo: Literal["texto", "numero", "data", "lista", "sim_nao"] = "texto"
    opcoes: list[str] | None = None
    dominio: Dominio | None = None
    categoria_id: int | None = None
    obrigatorio: bool = False
    ordem: int = 0


class CampoExtraCreate(CampoExtraBase):
    pass


class CampoExtraOut(CampoExtraBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    planta_id: int | None = None
