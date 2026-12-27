"""Infraestrutura: racks, portas, mapa, descoberta e a vinda de Computadores.

Cadastro, lista e ficha são os de sempre (`/ativos`, com `dominio=infra`).
"""
from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core import segredos
from app.core.deps import get_current_user, require_admin, require_module, require_write
from app.core.permissoes import EDITAR, pode_inventario, pode_nivel, so_dados_basicos
from app.core.planta import exigir_planta, planta_ativa_obrigatoria
from app.database import get_db
from app.models.core import Ativo, Categoria, Usuario
from app.models.enums import Dominio, StatusAtivo, TipoItem
from app.models.infraestrutura import AchadoInfra, AtivoInfra, DescobertaInfra
from app.schemas.common import SemVazios
from app.services import infra_descoberta as descoberta
from app.services import infraestrutura as infra
from app.services import snmp_service
from app.services.audit_service import audit


def _ve_infra(user: Usuario = Depends(get_current_user)) -> None:
    if not pode_inventario(user, Dominio.INFRA.value):
        raise HTTPException(403, "Seu usuário não tem acesso a Infraestrutura.")
    if so_dados_basicos(user):
        raise HTTPException(403, "Seu acesso mostra só os dados básicos dos equipamentos.")


def _edita(user: Usuario = Depends(require_write)) -> Usuario:
    if not pode_nivel(user, "ativos", EDITAR):
        raise HTTPException(403, "Seu acesso permite só ver os equipamentos.")
    return user


router = APIRouter(prefix="/infraestrutura", tags=["infraestrutura"],
                   dependencies=[Depends(require_module("ativos")), Depends(_ve_infra)])

Texto = Annotated[str, StringConstraints(strip_whitespace=True)]


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _obter(db: Session, ativo_id: int, planta_id: int | None) -> Ativo:
    q = select(Ativo).where(Ativo.id == ativo_id, Ativo.deleted_at.is_(None), Ativo.dominio == Dominio.INFRA).options(selectinload(Ativo.infra))
    if planta_id is not None:
        q = q.where(Ativo.planta_id == planta_id)
    ativo = db.scalar(q)
    if ativo is None:
        raise HTTPException(404, "Equipamento não encontrado")
    return ativo


# ---------------------------------------------------------------------------
# Resumo, racks e portas
# ---------------------------------------------------------------------------
@router.get("/resumo")
def resumo(db: Session = Depends(get_db), planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict[str, Any]:
    """Quantos há de cada tipo, os racks, as portas livres e os prazos."""
    todos = infra.da_planta(db, planta_id)
    onde = infra.locais(db, todos)
    tipos: dict[str, int] = {}
    por_local: dict[str | None, dict[str, Any]] = {}
    prazos = []
    for a in todos:
        tipo = a.infra.tipo if a.infra else "outro"
        tipos[tipo] = tipos.get(tipo, 0) + 1
        local = por_local.setdefault(onde.get(a.localizacao_id), {"id": a.localizacao_id, "tipos": {}, "prazos": 0, "manutencao": 0})
        local["tipos"][tipo] = local["tipos"].get(tipo, 0) + 1
        local["manutencao"] += a.status == StatusAtivo.MANUTENCAO
        for p in infra.prazos(a):
            local["prazos"] += 1
            prazos.append({**p, "ativo_id": a.id, "codigo": infra.codigo_de(a), "nome": infra.nome_de(a)})
    racks = infra.racks(db, planta_id)
    return {
        "total": len(todos), "tipos": tipos, "manutencao": sum(a.status == StatusAtivo.MANUTENCAO for a in todos),
        "prazos": sorted(prazos, key=lambda p: p["dias"]),
        "racks": [{k: r[k] for k in ("id", "codigo", "nome", "local", "total_u", "usadas_u", "livres_u")} for r in racks],
        "locais": [{"nome": nome, **dados} for nome, dados in sorted(por_local.items(), key=lambda i: (i[0] is None, i[0] or ""))],
    }


@router.get("/racks")
def listar_racks(db: Session = Depends(get_db), planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict[str, Any]:
    """Os racks com o que há dentro, e as opções de energia do cadastro."""
    todos = infra.da_planta(db, planta_id)
    return {"racks": infra.racks(db, planta_id),
            "energia": [infra.resumo_de(a) for a in todos if a.infra and a.infra.tipo in infra.FONTES_DE_ENERGIA],
            "sem_rack": [infra.resumo_de(a) for a in todos if a.infra and a.infra.tipo not in infra.FORA_DO_RACK and not a.infra.rack_id]}


class Posicao(SemVazios):
    model_config = ConfigDict(extra="forbid")

    # Sem rack, sai do rack em que está.
    rack_id: int | None = None
    rack_u: int | None = Field(default=None, ge=1, le=60)
    altura_u: int | None = Field(default=None, ge=1, le=60)


@router.put("/{ativo_id}/posicao")
def mudar_posicao(ativo_id: int, body: Posicao, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(_edita),
                  planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict[str, Any]:
    ativo = _obter(db, ativo_id, planta_id)
    if ativo.infra is None or ativo.infra.tipo in infra.FORA_DO_RACK:
        raise HTTPException(400, "Este equipamento não vai em rack.")
    altura = body.altura_u or ativo.infra.altura_u
    if body.rack_id:
        infra.conferir_vaga(db, ativo, body.rack_id, body.rack_u, altura)
    ativo.infra.rack_id, ativo.infra.rack_u, ativo.infra.altura_u = body.rack_id, body.rack_u if body.rack_id else None, altura
    audit(db, user, "update", "ativo", ativo.id, ip=_ip(request), diff=body.model_dump())
    db.commit()
    return infra.resumo_de(ativo)


@router.get("/{ativo_id}/ligacoes")
def ligacoes(ativo_id: int, db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
             planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict[str, Any]:
    """O que a ficha mostra além do cadastro: rack, energia, portas e o que depende dele."""
    ativo = _obter(db, ativo_id, planta_id)
    vizinhos = {i for i in (ativo.infra.rack_id, ativo.infra.energia_id) if i} if ativo.infra else set()
    nomes = infra.resumos_visiveis(db, vizinhos, user)
    dependem = db.scalars(select(Ativo).join(AtivoInfra, AtivoInfra.ativo_id == Ativo.id).where(
        AtivoInfra.energia_id == ativo.id, Ativo.deleted_at.is_(None)).options(selectinload(Ativo.infra)).order_by(Ativo.patrimonio))
    return {"rack": nomes.get(ativo.infra.rack_id) if ativo.infra else None, "energia": nomes.get(ativo.infra.energia_id) if ativo.infra else None,
            "alimenta": [infra.resumo_de(a) for a in dependem], "portas": infra.portas_de(db, ativo, user),
            "tem_portas": bool(ativo.infra and ativo.infra.tipo in infra.COM_PORTAS), "prazos": infra.prazos(ativo),
            "conectado_em": [] if ativo.infra and ativo.infra.tipo in infra.COM_PORTAS else infra.onde_esta_ligado(db, ativo, user)}


class PortaIn(SemVazios):
    model_config = ConfigDict(extra="forbid")

    ligado_em_id: int | None = None
    ligado_em_texto: Texto | None = Field(default=None, max_length=120)
    ponto: Texto | None = Field(default=None, max_length=60)
    vlan: int | None = Field(default=None, ge=1, le=4094)
    observacao: Texto | None = Field(default=None, max_length=200)
    desativada: bool = False


@router.put("/{ativo_id}/portas/{numero}")
def gravar_porta(ativo_id: int, numero: int, body: PortaIn, request: Request, db: Session = Depends(get_db),
                 user: Usuario = Depends(_edita), planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> list[dict]:
    ativo = _obter(db, ativo_id, planta_id)
    if not 1 <= numero <= infra.MAX_PORTAS:
        raise HTTPException(404, "Esta porta não existe.")
    infra.gravar_porta(db, ativo, numero, body.model_dump(), user)
    audit(db, user, "update", "ativo", ativo.id, ip=_ip(request), diff={"porta": numero, **body.model_dump(exclude_none=True)})
    db.commit()
    return infra.portas_de(db, ativo, user)


@router.get("/equipamentos")
def equipamentos(busca: str = Query(min_length=2, max_length=80), db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
                 planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> list[dict]:
    """O que pode estar na outra ponta do cabo, de qualquer inventário que a conta abre."""
    return infra.procurar(db, busca, planta_id, user)


@router.get("/mapa")
def mapa(ver: Literal["rede", "energia"] = "rede", db: Session = Depends(get_db), user: Usuario = Depends(get_current_user),
         planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict[str, Any]:
    return infra.mapa_da_rede(db, planta_id, user) if ver == "rede" else infra.mapa_da_energia(db, planta_id)


# ---------------------------------------------------------------------------
# Trazer de Computadores
# ---------------------------------------------------------------------------
def _dois_inventarios(user: Usuario = Depends(_edita)) -> Usuario:
    if not pode_inventario(user, "ti"):
        raise HTTPException(403, "Seu usuário precisa ter acesso a Computadores e a Infraestrutura.")
    return user


class Trazer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[int] = Field(min_length=1, max_length=2000)
    # O tipo dos que a pessoa escolheu na mão; os demais seguem o reconhecido.
    tipos: dict[int, Literal[tuple(infra.TIPOS)]] = {}


@router.get("/em-computadores")
def em_computadores(db: Session = Depends(get_db), _: Usuario = Depends(_dois_inventarios),
                    busca: str = Query(default="", max_length=80), planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> list[dict]:
    achados = infra.procurar_em_computadores(db, planta_id, busca.strip()) if busca.strip() else infra.candidatos(db, planta_id)
    return [{"id": a.id, "tipo": tipo, "codigo": a.patrimonio or a.numero_serie, "aparelho": " ".join(filter(None, [a.marca, a.modelo])) or None,
             "nome": a.ti.hostname if a.ti else None} for a, tipo in achados]


@router.post("/trazer")
def trazer(body: Trazer, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(_dois_inventarios),
           planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict:
    quantidade = infra.trazer(db, body.ids, planta_id, user, _ip(request), body.tipos)
    db.commit()
    return {"quantidade": quantidade}


# ---------------------------------------------------------------------------
# Descoberta automática
# ---------------------------------------------------------------------------
def _config(db: Session, planta_id: int | None) -> DescobertaInfra | None:
    return db.get(DescobertaInfra, planta_id) if planta_id is not None else None


def _saida(cfg: DescobertaInfra | None, planta_id: int | None) -> dict[str, Any]:
    return {"ligada": bool(cfg and cfg.ligada), "endereco": cfg.endereco if cfg else None, "tem_senha": bool(cfg and cfg.comunidade_cifrada),
            "intervalo_horas": cfg.intervalo_horas if cfg else None, "lendo": bool(cfg and descoberta.lendo(cfg)),
            "ultima_em": cfg.ultima_em if cfg else None, "ultimo_erro": cfg.ultimo_erro if cfg else None,
            "disponivel": snmp_service.disponivel(), "precisa_planta": planta_id is None}


def _so_com_ela_ligada(db: Session, planta_id: int | None) -> DescobertaInfra:
    cfg = _config(db, planta_id)
    if cfg is None or not cfg.ligada:
        raise HTTPException(409, "A descoberta automática está desligada nesta planta.")
    return cfg


@router.get("/descoberta")
def ver_descoberta(db: Session = Depends(get_db), planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict[str, Any]:
    return _saida(_config(db, planta_id), planta_id)


class DescobertaIn(SemVazios):
    model_config = ConfigDict(extra="forbid")

    ligada: bool
    endereco: Texto | None = Field(default=None, max_length=45)
    # Ausente: a senha guardada continua.
    senha: SecretStr | None = Field(default=None, max_length=120)
    intervalo_horas: Literal[1, 6, 12, 24, 168] | None = None


@router.put("/descoberta")
def salvar_descoberta(body: DescobertaIn, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin),
                      planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict[str, Any]:
    if planta_id is None:
        raise HTTPException(400, "Escolha uma planta no alto da tela. A descoberta é de cada planta.")
    cfg = _config(db, planta_id)
    if cfg is None:
        cfg = DescobertaInfra(planta_id=planta_id)
        db.add(cfg)
    endereco = descoberta.interno(body.endereco)
    if body.endereco and endereco is None:
        raise HTTPException(400, "Use o IP interno do switch. Ex.: 192.168.0.2")
    if body.senha is not None and body.senha.get_secret_value():
        try:
            segredo = segredos.cifrar(body.senha.get_secret_value())
        except segredos.ChaveMestraAusente:
            raise HTTPException(400, "A chave mestra não está configurada (NEXUS_CHAVE_LICENCAS). Sem ela a senha não pode ser guardada com segurança.") from None
        cfg.comunidade_cifrada, cfg.comunidade_versao = segredo.cifrado, segredo.versao
    if body.ligada and not (endereco and cfg.comunidade_cifrada):
        raise HTTPException(400, "Para ligar, informe o IP do switch principal e a senha de leitura.")
    cfg.ligada, cfg.endereco, cfg.intervalo_horas = body.ligada, endereco, body.intervalo_horas
    cfg.ultimo_erro = None
    audit(db, user, "config", "infra_descoberta", planta_id, ip=_ip(request),
          diff={"ligada": body.ligada, "endereco": endereco, "intervalo_horas": body.intervalo_horas, "senha": "alterada" if body.senha else "mantida"})
    db.commit()
    return _saida(cfg, planta_id)


@router.delete("/descoberta/senha", status_code=204)
def apagar_senha(request: Request, db: Session = Depends(get_db), user: Usuario = Depends(require_admin),
                 planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> None:
    """Apaga a senha guardada. Sem ela a descoberta não funciona, então desliga."""
    cfg = _config(db, planta_id)
    if cfg is not None:
        cfg.comunidade_cifrada = cfg.comunidade_versao = None
        cfg.ligada = False
        audit(db, user, "config", "infra_descoberta", planta_id, ip=_ip(request), diff={"ligada": False, "senha": "apagada"})
        db.commit()


@router.post("/descoberta/ler", status_code=202)
def ler_agora(db: Session = Depends(get_db), _: Usuario = Depends(_edita),
              planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict[str, bool]:
    _so_com_ela_ligada(db, planta_id)
    if descoberta.reservar(db, planta_id):
        descoberta.iniciar_leitura(planta_id)
    return {"lendo": True}


@router.get("/descoberta/achados")
def achados(db: Session = Depends(get_db), planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> list[dict]:
    """O que a descoberta viu e ainda não está cadastrado."""
    cfg = _config(db, planta_id)
    if cfg is None or not cfg.ligada:
        return []
    vivos = select(Ativo.id).where(Ativo.deleted_at.is_(None))
    linhas = db.scalars(select(AchadoInfra).where(AchadoInfra.planta_id == planta_id, (AchadoInfra.ativo_id.is_(None)) | (AchadoInfra.ativo_id.not_in(vivos)))
                        .order_by(AchadoInfra.ignorado, AchadoInfra.nome, AchadoInfra.ip))
    return [{k: getattr(a, k) for k in ("id", "ip", "tipo", "nome", "descricao", "numero_serie", "portas", "respondeu", "ignorado", "visto_em")} for a in linhas]


class Escolhidos(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[int] = Field(min_length=1, max_length=descoberta.MAX_EQUIPAMENTOS)


def _achados(db: Session, ids: list[int], planta_id: int | None) -> list[AchadoInfra]:
    lista = list(db.scalars(select(AchadoInfra).where(AchadoInfra.id.in_(ids), AchadoInfra.planta_id == planta_id)))
    if len(lista) != len(set(ids)):
        raise HTTPException(409, "A lista mudou. Abra de novo e confira.")
    return lista


@router.post("/descoberta/adicionar")
def adicionar(body: Escolhidos, request: Request, db: Session = Depends(get_db), user: Usuario = Depends(_edita),
              planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict[str, int]:
    """Cadastra os escolhidos e lê as portas deles em seguida."""
    _so_com_ela_ligada(db, planta_id)
    planta = exigir_planta(db, planta_id, "cadastrar o equipamento")
    criados = 0
    for achado in _achados(db, body.ids, planta_id):
        if achado.ativo_id and (vivo := db.get(Ativo, achado.ativo_id)) and vivo.deleted_at is None:
            continue
        # O número de série é obrigatório; sem ele, o que há de único é o MAC ou o IP.
        serie = achado.numero_serie or (achado.mac or "").replace(":", "") or f"REDE-{achado.ip}"
        if db.scalar(select(func.count(Ativo.id)).where(Ativo.numero_serie == serie)):
            raise HTTPException(409, f"O número de série {serie} já está em outro equipamento. Confira o cadastro dele.")
        rotulo = infra.ROTULO_TIPO.get(achado.tipo, "Outro")
        categoria = db.scalar(select(Categoria.id).where(func.lower(Categoria.nome) == rotulo.lower(), Categoria.deleted_at.is_(None)).limit(1))
        ativo = Ativo(dominio=Dominio.INFRA, tipo_item=TipoItem.ATIVO, status=StatusAtivo.EM_USO, planta_id=planta, numero_serie=serie,
                      modelo=(achado.descricao or rotulo)[:160], categoria_id=categoria)
        db.add(ativo)
        db.flush()
        dados = {"portas": min(achado.portas, infra.MAX_PORTAS)} if achado.portas and achado.tipo in infra.COM_PORTAS else None
        ativo.infra = AtivoInfra(tipo=achado.tipo, nome=(achado.nome or "")[:120] or None, ip=achado.ip, mac=achado.mac, dados=dados)
        achado.ativo_id, achado.ignorado = ativo.id, False
        audit(db, user, "create", "ativo", ativo.id, ip=_ip(request), diff={"origem": "descoberta", "ip": achado.ip, "numero_serie": serie})
        criados += 1
    db.commit()
    if criados and descoberta.reservar(db, planta):
        descoberta.iniciar_leitura(planta)
    return {"quantidade": criados}


@router.post("/descoberta/ignorar")
def ignorar(body: Escolhidos, voltar: bool = False, db: Session = Depends(get_db), _: Usuario = Depends(_edita),
            planta_id: int | None = Depends(planta_ativa_obrigatoria)) -> dict[str, int]:
    lista = _achados(db, body.ids, planta_id)
    for achado in lista:
        achado.ignorado = not voltar
    db.commit()
    return {"quantidade": len(lista)}
