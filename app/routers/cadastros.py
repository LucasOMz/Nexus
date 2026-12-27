"""CRUD das entidades de cadastro (lookups) e de usuários.

Estas tabelas alimentam os formulários de ativos/produtos em ambos os domínios.
Leitura: qualquer autenticado. Escrita: admin|ti (usuários: apenas admin).
"""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from app.core.deps import get_current_user, require_admin, require_escrita, require_exclusao
from app.core.permissoes import eh_admin, eh_conta_root, email_da_conta_root, pode_acao
from app.core.planta import aplicar_filtro, planta_ativa, planta_ativa_obrigatoria
from app.core.primeiro_acesso import limpar_mfa
from app.core.security import hash_password
from app.database import get_db
from app.models.core import Ativo, Categoria, Departamento, Fornecedor, Localizacao, Planta, Usuario
from app.models.enums import Dominio, PapelUsuario
from app.schemas.common import (
    CategoriaCreate,
    CategoriaOut,
    DepartamentoCreate,
    DepartamentoOut,
    FornecedorCreate,
    FornecedorOut,
    LocalizacaoCreate,
    LocalizacaoOut,
    UsuarioCreate,
    UsuarioOut,
    UsuarioResumo,
    UsuarioUpdate,
)
from app.services import acesso_usuario, sessoes, unicidade
from app.services.audit_service import audit
from app.services.conversao_acessos import converter_conta

router = APIRouter(tags=["cadastros"])

# Escrita/exclusão de cadastros exigem o módulo "cadastros" + a permissão.
cad_write = require_escrita("cadastros")
cad_delete = require_exclusao("cadastros")


def _no_escopo(db: Session, modelo, obj_id: int, planta_id: int | None):
    """Cadastro pelo id, só se for da planta ativa (None = visão consolidada).

    Editar ou excluir pelo id sem este filtro deixava um usuário da planta A
    alterar o departamento da planta B. Fora do escopo responde como
    inexistente, para não confirmar que o id existe em outra unidade.
    """
    consulta = db.query(modelo).filter(modelo.id == obj_id, modelo.deleted_at.is_(None))
    return aplicar_filtro(consulta, modelo, planta_id).first()


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _conferir_gestor(db: Session, gestor_id: int | None) -> None:
    if gestor_id is None:
        return
    gestor = db.get(Usuario, gestor_id)
    if gestor is None or gestor.deleted_at is not None or not gestor.ativo:
        raise HTTPException(400, "Gestor não encontrado entre os usuários ativos.")


# ---------------------------------------------------------------------------
# Departamento
# ---------------------------------------------------------------------------
@router.get("/departamentos", response_model=list[DepartamentoOut])
def list_departamentos(
    incluir_arquivados: bool = Query(default=False),
    db: Session = Depends(get_db),
    _: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa),
):
    consulta = db.query(Departamento).filter(Departamento.deleted_at.is_(None))
    if not incluir_arquivados:
        # Arquivado não aparece nos formulários: ninguém escolhe um
        # departamento que deixou de existir.
        consulta = consulta.filter(Departamento.arquivado_em.is_(None))
    if planta_id is not None:
        # **Só** a planta pedida. Cadastro sem planta (`NULL`) não entra:
        # ele existe porque foi criado antes do escopo, e mostrá-lo em
        # todas as plantas é justamente o que fazia um cadastro da planta
        # A aparecer na B. Os órfãos aparecem só na visão "Todas", que é
        # onde o administrador os atribui.
        consulta = consulta.filter(Departamento.planta_id == planta_id)
    return consulta.order_by(Departamento.nome).all()


@router.post("/departamentos", response_model=DepartamentoOut, status_code=201)
def create_departamento(
    body: DepartamentoCreate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(cad_write),
    planta_id: int | None = Depends(planta_ativa),
):
    # Carimba a planta ativa: o cadastro criado aqui não aparece nas
    # outras. O administrador sem planta escolhida grava nulo.
    _conferir_gestor(db, body.gestor_id)
    # O departamento excluído com este nome não prende o nome.
    unicidade.liberar(db, Departamento, "nome", body.nome, limite=120)
    obj = Departamento(**body.model_dump(), planta_id=planta_id)
    db.add(obj)
    db.flush()
    audit(db, user, "create", "departamento", obj.id, ip=_ip(request), diff=body.model_dump())
    db.commit()
    db.refresh(obj)
    return obj


@router.put("/departamentos/{dep_id}", response_model=DepartamentoOut)
def update_departamento(
    dep_id: int, body: DepartamentoCreate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(cad_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    obj = _no_escopo(db, Departamento, dep_id, planta_id)
    if obj is None:
        raise HTTPException(404, "Departamento não encontrado")
    # Só o que veio: quem edita só nome e sigla (o Mapa 3D) não apaga o
    # gestor nem o centro de custo.
    dados = body.model_dump(exclude_unset=True)
    _conferir_gestor(db, dados.get("gestor_id"))
    if dados.get("nome") not in (None, obj.nome):
        unicidade.liberar(db, Departamento, "nome", dados["nome"], limite=120)
    for k, v in dados.items():
        setattr(obj, k, v)
    audit(db, user, "update", "departamento", obj.id, ip=_ip(request), diff=dados)
    db.commit()
    db.refresh(obj)
    return obj


@router.delete("/departamentos/{dep_id}", status_code=204)
def delete_departamento(
    dep_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(cad_delete),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    obj = _no_escopo(db, Departamento, dep_id, planta_id)
    if obj is None:
        raise HTTPException(404, "Departamento não encontrado")
    ativos = db.query(func.count(Ativo.id)).filter(Ativo.departamento_id == obj.id, Ativo.deleted_at.is_(None)).scalar()
    if ativos:
        raise HTTPException(409, f"O departamento tem {ativos} ativo(s): arquive em vez de excluir, "
                                 "para os ativos e o histórico continuarem apontando para ele.")
    obj.deleted_at = datetime.now(timezone.utc)
    audit(db, user, "delete", "departamento", obj.id, ip=_ip(request))
    db.commit()


class _Arquivar(BaseModel):
    arquivado: bool = True


@router.post("/departamentos/{dep_id}/arquivar", response_model=DepartamentoOut)
def arquivar_departamento(
    dep_id: int, body: _Arquivar, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(cad_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    """Arquiva (ou traz de volta) um departamento.

    Arquivado some dos formulários e deixa de ser sala no Mapa 3D, mas os
    ativos continuam apontando para ele: o histórico não muda.
    """
    obj = _no_escopo(db, Departamento, dep_id, planta_id)
    if obj is None:
        raise HTTPException(404, "Departamento não encontrado")
    obj.arquivado_em = datetime.now(timezone.utc) if body.arquivado else None
    audit(db, user, "arquivar" if body.arquivado else "desarquivar", "departamento", obj.id, ip=_ip(request))
    db.commit()
    db.refresh(obj)
    return obj


# ---------------------------------------------------------------------------
# Localização
# ---------------------------------------------------------------------------
@router.get("/localizacoes", response_model=list[LocalizacaoOut])
def list_localizacoes(
    db: Session = Depends(get_db),
    _: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa),
):
    consulta = db.query(Localizacao).filter(Localizacao.deleted_at.is_(None))
    if planta_id is not None:
        # **Só** a planta pedida. Cadastro sem planta (`NULL`) não entra:
        # ele existe porque foi criado antes do escopo, e mostrá-lo em
        # todas as plantas é justamente o que fazia um cadastro da planta
        # A aparecer na B. Os órfãos aparecem só na visão "Todas", que é
        # onde o administrador os atribui.
        consulta = consulta.filter(Localizacao.planta_id == planta_id)
    return consulta.order_by(Localizacao.nome).all()


@router.post("/localizacoes", response_model=LocalizacaoOut, status_code=201)
def create_localizacao(
    body: LocalizacaoCreate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(cad_write),
    planta_id: int | None = Depends(planta_ativa),
):
    # Carimba a planta ativa: o cadastro criado aqui não aparece nas
    # outras. O administrador sem planta escolhida grava nulo.
    obj = Localizacao(**body.model_dump(), planta_id=planta_id)
    db.add(obj)
    db.flush()
    audit(db, user, "create", "localizacao", obj.id, ip=_ip(request), diff=body.model_dump())
    db.commit()
    db.refresh(obj)
    return obj


@router.put("/localizacoes/{loc_id}", response_model=LocalizacaoOut)
def update_localizacao(
    loc_id: int, body: LocalizacaoCreate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(cad_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    obj = _no_escopo(db, Localizacao, loc_id, planta_id)
    if obj is None:
        raise HTTPException(404, "Localização não encontrada")
    # Só o que veio: editar o nome não apaga o andar marcado no Mapa 3D.
    dados = body.model_dump(exclude_unset=True)
    for k, v in dados.items():
        setattr(obj, k, v)
    audit(db, user, "update", "localizacao", obj.id, ip=_ip(request), diff=dados)
    db.commit()
    db.refresh(obj)
    return obj


@router.delete("/localizacoes/{loc_id}", status_code=204)
def delete_localizacao(
    loc_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(cad_delete),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    obj = _no_escopo(db, Localizacao, loc_id, planta_id)
    if obj is None:
        raise HTTPException(404, "Localização não encontrada")
    obj.deleted_at = datetime.now(timezone.utc)
    audit(db, user, "delete", "localizacao", obj.id, ip=_ip(request))
    db.commit()


# ---------------------------------------------------------------------------
# Fornecedor
# ---------------------------------------------------------------------------
@router.get("/fornecedores", response_model=list[FornecedorOut])
def list_fornecedores(
    db: Session = Depends(get_db),
    _: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa),
):
    consulta = db.query(Fornecedor).filter(Fornecedor.deleted_at.is_(None))
    if planta_id is not None:
        # **Só** a planta pedida. Cadastro sem planta (`NULL`) não entra:
        # ele existe porque foi criado antes do escopo, e mostrá-lo em
        # todas as plantas é justamente o que fazia um cadastro da planta
        # A aparecer na B. Os órfãos aparecem só na visão "Todas", que é
        # onde o administrador os atribui.
        consulta = consulta.filter(Fornecedor.planta_id == planta_id)
    return consulta.order_by(Fornecedor.nome).all()


@router.post("/fornecedores", response_model=FornecedorOut, status_code=201)
def create_fornecedor(
    body: FornecedorCreate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(cad_write),
    planta_id: int | None = Depends(planta_ativa),
):
    # Carimba a planta ativa: o cadastro criado aqui não aparece nas
    # outras. O administrador sem planta escolhida grava nulo.
    obj = Fornecedor(**body.model_dump(), planta_id=planta_id)
    db.add(obj)
    db.flush()
    audit(db, user, "create", "fornecedor", obj.id, ip=_ip(request), diff=body.model_dump())
    db.commit()
    db.refresh(obj)
    return obj


@router.put("/fornecedores/{for_id}", response_model=FornecedorOut)
def update_fornecedor(
    for_id: int, body: FornecedorCreate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(cad_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    obj = _no_escopo(db, Fornecedor, for_id, planta_id)
    if obj is None:
        raise HTTPException(404, "Fornecedor não encontrado")
    for k, v in body.model_dump().items():
        setattr(obj, k, v)
    audit(db, user, "update", "fornecedor", obj.id, ip=_ip(request), diff=body.model_dump())
    db.commit()
    db.refresh(obj)
    return obj


@router.delete("/fornecedores/{for_id}", status_code=204)
def delete_fornecedor(
    for_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(cad_delete),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    obj = _no_escopo(db, Fornecedor, for_id, planta_id)
    if obj is None:
        raise HTTPException(404, "Fornecedor não encontrado")
    obj.deleted_at = datetime.now(timezone.utc)
    audit(db, user, "delete", "fornecedor", obj.id, ip=_ip(request))
    db.commit()


# ---------------------------------------------------------------------------
# Categoria
# ---------------------------------------------------------------------------
@router.get("/categorias", response_model=list[CategoriaOut])
def list_categorias(
    dominio: Dominio | None = Query(default=None),
    db: Session = Depends(get_db),
    _: Usuario = Depends(get_current_user),
    planta_id: int | None = Depends(planta_ativa),
):
    q = db.query(Categoria).filter(Categoria.deleted_at.is_(None))
    if dominio is not None:
        # NULL (comum) OU do domínio solicitado.
        q = q.filter((Categoria.dominio.is_(None)) | (Categoria.dominio == dominio))
    if planta_id is not None:
        # Só a planta pedida — ver o comentário das outras listagens.
        q = q.filter(Categoria.planta_id == planta_id)
    return q.order_by(Categoria.nome).all()


@router.post("/categorias", response_model=CategoriaOut, status_code=201)
def create_categoria(
    body: CategoriaCreate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(cad_write),
    planta_id: int | None = Depends(planta_ativa),
):
    # Carimba a planta ativa: o cadastro criado aqui não aparece nas
    # outras. O administrador sem planta escolhida grava nulo.
    obj = Categoria(**body.model_dump(), planta_id=planta_id)
    db.add(obj)
    db.flush()
    audit(db, user, "create", "categoria", obj.id, ip=_ip(request), diff=body.model_dump())
    db.commit()
    db.refresh(obj)
    return obj


@router.put("/categorias/{cat_id}", response_model=CategoriaOut)
def update_categoria(
    cat_id: int, body: CategoriaCreate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(cad_write),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    obj = _no_escopo(db, Categoria, cat_id, planta_id)
    if obj is None:
        raise HTTPException(404, "Categoria não encontrada")
    for k, v in body.model_dump().items():
        setattr(obj, k, v)
    audit(db, user, "update", "categoria", obj.id, ip=_ip(request), diff=body.model_dump())
    db.commit()
    db.refresh(obj)
    return obj


@router.delete("/categorias/{cat_id}", status_code=204)
def delete_categoria(
    cat_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(cad_delete),
    planta_id: int | None = Depends(planta_ativa_obrigatoria),
):
    obj = _no_escopo(db, Categoria, cat_id, planta_id)
    if obj is None:
        raise HTTPException(404, "Categoria não encontrada")
    obj.deleted_at = datetime.now(timezone.utc)
    audit(db, user, "delete", "categoria", obj.id, ip=_ip(request))
    db.commit()


# ---------------------------------------------------------------------------
# Usuários
# ---------------------------------------------------------------------------
def _liberar_email_usuario(db: Session, email: str) -> None:
    if db.query(Usuario.id).filter(Usuario.email == email, Usuario.deleted_at.is_(None)).first():
        raise HTTPException(409, "E-mail já cadastrado")
    unicidade.liberar(db, Usuario, "email", email, limite=160)


@router.get("/usuarios", response_model=list[UsuarioOut] | list[UsuarioResumo])
def list_usuarios(db: Session = Depends(get_db), user: Usuario = Depends(get_current_user)):
    """Contas do sistema. A lista completa é só do administrador.

    As outras telas usam a lista para escolher uma pessoa (empréstimo,
    atribuição, quadro de atividades) e recebem só o resumo.
    """
    contas = db.query(Usuario).filter(Usuario.deleted_at.is_(None)).order_by(Usuario.nome)
    if eh_admin(user):
        # As permissões efetivas saem das linhas de acesso: uma consulta para todas as contas.
        contas = contas.options(selectinload(Usuario.acessos))
        return [UsuarioOut.model_validate(u) for u in contas]
    escreve = pode_acao(user, "pode_escrever")
    return [
        UsuarioResumo(id=u.id, nome=u.nome, email=u.email if escreve else None,
                      ativo=u.ativo, conta_ad=bool(u.login_ad))
        for u in contas
    ]


@router.post("/usuarios", response_model=UsuarioOut, status_code=201)
def create_usuario(
    body: UsuarioCreate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)
):
    """Cadastra um usuário. **É o administrador quem libera o acesso.**

    Duas formas de conta:

    * **Rede (AD)** — informe o `login_ad`. A senha não é gravada: quem valida
      é o diretório. É o caso do técnico que entra com usuário e senha de rede.
    * **Local** — informe a `senha`; ela é validada pelo próprio sistema.

    Em nenhuma delas o acesso é automático: sem este cadastro, alguém com senha
    de rede válida não entra.
    """
    if email_da_conta_root(body.email):
        raise HTTPException(403, "O e-mail da conta root é reservado pelo sistema.")

    login_ad = (body.login_ad or "").strip() or None
    if login_ad:
        repetido = (
            db.query(Usuario)
            .filter(func.lower(Usuario.login_ad) == login_ad.lower(), Usuario.deleted_at.is_(None))
            .first()
        )
        if repetido is not None:
            raise HTTPException(409, f"O usuário de rede '{login_ad}' já está cadastrado para {repetido.nome}.")

    if not login_ad and not body.senha:
        raise HTTPException(400, "Informe uma senha (conta local) ou o usuário de rede (conta do AD).")

    # `exigir_mfa` e instrucao de CADASTRO, nao coluna: sai do dump e vira a
    # flag `mfa_obrigatorio` abaixo.
    data = body.model_dump(exclude={"senha", "login_ad", "exigir_mfa", "acessos"})
    acessos = acesso_usuario.validar(db, body.acessos) if body.acessos is not None else None
    # Conta do AD: a senha local é SEMPRE aleatória e inútil — quem autentica é
    # o diretório. Mesmo que venha uma senha no cadastro, ela não é gravada:
    # guardá-la deixaria uma credencial utilizável que ninguém deveria ter.
    senha_hash = hash_password(secrets.token_urlsafe(32)) if login_ad else hash_password(body.senha)

    obj = Usuario(
        **data,
        login_ad=login_ad,
        origem="ad" if login_ad else "local",
        senha_hash=senha_hash,
        # --- Primeiro acesso ---------------------------------------------
        # Senha local é definida pelo ADMINISTRADOR e entregue à pessoa: ela é
        # conhecida por outra pessoa, então o sistema exige a troca antes de
        # liberar qualquer coisa. Numa conta de AD não há o que trocar aqui; a
        # senha é da rede.
        senha_temporaria=not login_ad,
        # Conta nova (local ou de rede) precisa registrar a segunda etapa no
        # primeiro acesso. Quem já entra com senha de rede tem a identidade
        # confirmada, mas não a posse do aparelho — MFA cobre justamente isso.
        mfa_obrigatorio=bool(body.exigir_mfa),
    )
    _liberar_email_usuario(db, body.email)
    db.add(obj)
    db.flush()
    if acessos is not None:
        acesso_usuario.gravar(db, obj, acessos)
    else:
        converter_conta(db, obj)
    db.flush()
    audit(db, user, "create", "usuario", obj.id, ip=_ip(request),
          diff={**data, "papel": str(getattr(obj.papel, "value", obj.papel)), "planta_id": obj.planta_id,
                "acessos": acesso_usuario.resumo(obj), "login_ad": login_ad, "senha": "***"})
    db.commit()
    db.refresh(obj)
    return obj


@router.put("/usuarios/{usr_id}", response_model=UsuarioOut)
def update_usuario(
    usr_id: int, body: UsuarioUpdate, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)
):
    obj = db.get(Usuario, usr_id)
    if obj is None or obj.deleted_at is not None:
        raise HTTPException(404, "Usuário não encontrado")
    data = body.model_dump(exclude_unset=True, exclude={"acessos"})
    if body.acessos is not None:
        # O papel, a planta e as permissões antigas passam a sair das linhas.
        for chave in ("papel", "planta_id", "permissoes"):
            data.pop(chave, None)
        if email_da_conta_root(obj.email):
            raise HTTPException(403, "A conta root é sempre administradora.")
    if not eh_conta_root(user):
        if email_da_conta_root(data.get("email")) and not email_da_conta_root(obj.email):
            raise HTTPException(403, "O e-mail da conta root é reservado pelo sistema.")
        if email_da_conta_root(obj.email) and (
            "senha" in data or any(chave in data and data[chave] != getattr(obj, chave)
                                   for chave in ("email", "login_ad", "papel", "ativo"))
        ):
            raise HTTPException(403, "Apenas a conta root pode alterar suas credenciais e acesso.")
    if "senha" in data:
        data["senha_hash"] = hash_password(data.pop("senha"))
    if data.get("email") is not None and data["email"] != obj.email:
        _liberar_email_usuario(db, data["email"])
    if "senha_hash" in data or data.get("ativo") is False or data.get("email", obj.email) != obj.email:
        sessoes.revogar_do_usuario(db, obj)
    acessos_antes = acesso_usuario.resumo(obj)
    planta_antes = obj.planta_id
    if "login_ad" in data and data["login_ad"] != obj.login_ad:
        # Pode ser outra pessoa: a próxima sincronização liga de novo.
        obj.funcionario_id = None
    for k, v in data.items():
        setattr(obj, k, v)
    if body.acessos is not None:
        acesso_usuario.gravar(db, obj, acesso_usuario.validar(db, body.acessos, obj))
    elif obj.papel == PapelUsuario.ADMIN:
        obj.acessos = []
    elif data.keys() & {"papel", "permissoes"}:
        obj.acessos = []
        db.flush()
        converter_conta(db, obj)
    elif obj.planta_id != planta_antes:
        obj.acessos = [x for x in obj.acessos if x.planta_id != obj.planta_id]
        for linha in obj.acessos:
            if linha.planta_id == planta_antes:
                linha.planta_id = obj.planta_id
    db.flush()
    diff = {k: ("***" if k == "senha_hash" else v) for k, v in data.items()}
    acessos_depois = acesso_usuario.resumo(obj)
    if acessos_depois != acessos_antes:
        diff["acessos"] = {"antes": acessos_antes, "depois": acessos_depois}
    audit(db, user, "update", "usuario", obj.id, ip=_ip(request), diff=diff)
    db.commit()
    db.refresh(obj)
    return obj


@router.post("/usuarios/{usr_id}/mfa/redefinir", status_code=204)
def redefinir_mfa_usuario(
    usr_id: int, request: Request, db: Session = Depends(get_db), admin: Usuario = Depends(require_admin),
) -> None:
    if usr_id == admin.id:
        raise HTTPException(400, "Peça a outro administrador para redefinir o MFA da sua conta.")
    usuario = db.query(Usuario).filter(
        Usuario.id == usr_id, Usuario.deleted_at.is_(None),
    ).with_for_update(of=Usuario).first()
    if usuario is None:
        raise HTTPException(404, "Usuário não encontrado")

    mfa_estava_ativo = usuario.mfa_ativo
    limpar_mfa(usuario)
    usuario.mfa_recadastro_pendente = True
    sessoes.revogar_do_usuario(db, usuario)
    audit(db, admin, "redefinir_mfa", "usuario", usuario.id, ip=_ip(request),
          diff={"mfa_estava_ativo": mfa_estava_ativo, "mfa_recadastro_pendente": True})
    db.commit()


@router.delete("/usuarios/{usr_id}", status_code=204)
def delete_usuario(
    usr_id: int, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin)
):
    obj = db.get(Usuario, usr_id)
    if obj is None or obj.deleted_at is not None:
        raise HTTPException(404, "Usuário não encontrado")
    if obj.id == user.id:
        raise HTTPException(400, "Você não pode excluir a si mesmo")
    if email_da_conta_root(obj.email):
        raise HTTPException(403, "A conta root é reservada pelo sistema.")
    obj.deleted_at = datetime.now(timezone.utc)
    sessoes.revogar_do_usuario(db, obj)
    audit(db, user, "delete", "usuario", obj.id, ip=_ip(request))
    db.commit()

# ---------------------------------------------------------------------------
# Cadastros legados
# ---------------------------------------------------------------------------
@router.get("/cadastros/legado")
def contar_legado(
    db: Session = Depends(get_db),
    _: Usuario = Depends(get_current_user),
) -> dict:
    """Quantos cadastros ainda estão sem planta.

    A tela usa esse número para oferecer a atribuição — sem ele, os registros
    antigos ficam aparecendo em todas as plantas e ninguém sabe por quê.
    """
    return {
        modelo.__tablename__: db.query(modelo)
        .filter(modelo.deleted_at.is_(None), modelo.planta_id.is_(None))
        .count()
        for modelo in (Departamento, Localizacao, Fornecedor, Categoria)
    }


@router.post("/cadastros/atribuir-legado")
def atribuir_legado(
    planta_id: int = Query(..., description="Planta que recebe os cadastros sem dono"),
    request: Request = None,
    db: Session = Depends(get_db),
    user: Usuario = Depends(require_admin),
) -> dict:
    """Move os cadastros sem planta para a planta informada.

    **Só os nulos.** Cadastro já atribuído nunca é tocado — rodar duas vezes
    não move nada na segunda.

    O admin decide qual planta recebe; o sistema não tem como saber.
    """
    if db.get(Planta, planta_id) is None:
        raise HTTPException(404, "Planta não encontrada.")

    movidos = {}
    for modelo in (Departamento, Localizacao, Fornecedor, Categoria):
        n = (
            db.query(modelo)
            .filter(modelo.deleted_at.is_(None), modelo.planta_id.is_(None))
            .update({modelo.planta_id: planta_id}, synchronize_session=False)
        )
        movidos[modelo.__tablename__] = n

    audit(
        db, user, "update", "cadastro", 0,
        ip=_ip(request) if request else None,
        diff={"legado_para_planta": planta_id, **movidos},
    )
    db.commit()
    return {"ok": True, "planta_id": planta_id, "movidos": movidos}

