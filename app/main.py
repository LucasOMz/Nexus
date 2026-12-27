"""Ponto de entrada da API FastAPI.

Responsabilidades:
- Criar a aplicação, configurar CORS restrito e headers de segurança.
- Registrar todos os routers sob o prefixo /api/v1.
- Servir o frontend (PWA) como arquivos estáticos.
- Health check e inicialização do banco (tabelas + usuário admin).
"""
from __future__ import annotations

import logging
import re
from base64 import b64encode
from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeout
from starlette.concurrency import run_in_threadpool

from app import __version__
from app.config import settings
from app.core.deps import require_module
from app.core.inventarios import limitar_inventarios
from app.core.rate_limit import api_limiter, chave_do_cliente, redis_contadores
from app.core.uploads import LimiteDeUpload
from app.database import SessionLocal, init_db
from app.routers import (
    acessos,
    acoes_agente,
    admin,
    admin_painel,
    agente,
    ativo_ficha,
    ativos,
    auditoria,
    auth,
    auth_senha,
    avisos,
    avisos_email,
    backups,
    banco,
    busca,
    cadastros,
    cadastros_painel,
    calendario,
    checklist,
    config_sistema,
    contagens,
    contratos,
    dashboard,
    descarte,
    descarte_lotes,
    desligamentos,
    dispositivos_agente,
    emprestimos,
    etiquetas,
    financeiro,
    funcionarios,
    graficos,
    ia,
    importacao_ativos,
    inicio,
    integracao,
    kanban,
    lgpd,
    linhas,
    links_tv,
    manutencao_admin,
    manutencoes,
    mapa,
    mapa_salas,
    mfa,
    monitor_impressoras,
    movimentacoes,
    notificacoes,
    notificacoes_admin,
    paginas_tv,
    painel_gestor,
    plantas,
    produtos,
    qrcode,
    relatorios,
    relatorios_catalogo,
    relatorios_envios,
    relatorios_montador,
    reportes,
    scanner,
    infraestrutura,
    smartphones,
    software,
    software_instalado,
    tela_inicial,
    termo_entrega,
    transferencias,
    zerados,
)
from app.routers import (
    print as print_router,
)
from app.services import backup_agendamento, infra_descoberta, notificacoes_agendador
from app.services.audit_service import AuditoriaIndisponivel

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
TOUR_URL = "/tour-novidades.html"
QUADRO_URL = "/api/v1/tv/paginas/quadro"
TOUR_ARQUIVO = FRONTEND_DIR.parent / "Apresentação" / "index.html"

# ---------------------------------------------------------------------------
# Logging JSON (observabilidade — seção 7 da especificação).
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format='{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}',
)

log = logging.getLogger("app")

def _backup_antes_da_atualizacao() -> None:
    """Backup do banco antes de uma versão nova mudar a estrutura dele.

    Só quando há o que mudar (tabela ou coluna nova num banco que já tem dados).
    Se o backup falhar, a subida segue: travar o sistema inteiro por causa da
    pasta de backups seria pior, e a falha fica no log.
    """
    try:
        from app.database import mudancas_de_estrutura

        mudancas = mudancas_de_estrutura()
        if not (mudancas["tabelas"] or mudancas["colunas"]):
            return
        from app.services import backup_service

        meta = backup_service.criar_backup(motivo="pre-atualizacao")
        log.info("Backup antes da atualização: %s (%s tabela(s), %s coluna(s) novas)",
                 meta["arquivo"], len(mudancas["tabelas"]), len(mudancas["colunas"]))
    except Exception as exc:  # noqa: BLE001
        log.warning("Backup antes da atualização não foi feito: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Em modo setup NÃO se toca no banco: o assistente trabalha com uma
    # conexão própria e temporária, e a troca vale no próximo início.
    if settings.auto_create_tables:
        _backup_antes_da_atualizacao()
        init_db()

        try:
            backup_agendamento.iniciar()
        except Exception as exc:  # noqa: BLE001 — recurso acessório não derruba o sistema
            log.exception("Backup: o agendador não pôde ser iniciado (%s).", type(exc).__name__)

        # Proteção de recurso acessório: algo que
        # não sobe não pode virar indisponibilidade total. Sem SMTP
        # configurado, o ciclo simplesmente não envia nada — e é o estado
        # normal numa instalação que ainda não ligou o e-mail.
        try:
            notificacoes_agendador.iniciar()
        except Exception as exc:  # noqa: BLE001
            log.exception(
                "E-mail: o agendador de notificações não pôde ser iniciado (%s). "
                "A aplicação segue normalmente; o envio continua disponível em "
                "Administração → Notificações.",
                type(exc).__name__,
            )

        # A descoberta de rede nasce desligada: sem ela ligada, o ciclo não faz nada.
        try:
            infra_descoberta.iniciar()
        except Exception as exc:  # noqa: BLE001
            log.exception("Infraestrutura: o agendador da descoberta não pôde ser iniciado (%s).", type(exc).__name__)

    yield
    infra_descoberta.parar()
    notificacoes_agendador.parar()
    backup_agendamento.parar()
    if redis_contadores is not None:
        redis_contadores.fechar()


# Em produção, as páginas técnicas ficam fora do ar: listam todas as rotas
# para quem nem fez login, e a tela do sistema não usa nenhuma delas.
_DOCS = {"docs_url": None, "redoc_url": None, "openapi_url": None} if settings.em_producao else {}

app = FastAPI(
    title="Nexus",
    version="1.0.0",
    description="Inventário de TI + Impressoras com QR Code assinado e impressão térmica.",
    lifespan=lifespan,
    **_DOCS,
)

# ---------------------------------------------------------------------------
# CORS restrito (origens configuráveis via .env).
# ---------------------------------------------------------------------------
app.add_middleware(LimiteDeUpload)
# Compressão: o PWA baixa ~1,7 MB de JS/CSS a cada abertura e as listas da
# API são JSON repetitivo. Com gzip isso cai para cerca de um quarto, o que
# pesa mais que a CPU gasta em links lentos entre plantas. Respostas pequenas
# (abaixo de 1 KB) seguem sem compressão.
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Headers de segurança (CSP/X-Frame/etc.).
# ---------------------------------------------------------------------------
@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    caminho = request.url.path
    em_quadro = caminho in (TOUR_URL, QUADRO_URL) and "Content-Security-Policy" in response.headers
    response.headers["X-Frame-Options"] = "SAMEORIGIN" if em_quadro else "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    # CSP: sem scripts inline e sem recursos de terceiros (PWA offline-first).
    if not em_quadro:
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; connect-src 'self'; font-src 'self'; "
            "worker-src 'self'; manifest-src 'self'"
        )
    # Frontend sempre revalidado: evita o navegador ficar preso em uma versão
    # antiga do app.js/styles.css (o service worker versionado cuida do offline).
    if caminho == "/" or caminho.endswith((".html", ".js", ".css", ".json")):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


# ---------------------------------------------------------------------------
# Limite de requisições da API.
#
# O login já tinha o seu (10/min, contra força bruta). Todo o resto da API
# ficava aberto: um cliente com token válido podia varrer `/ativos` à vontade
# e extrair o inventário inteiro em minutos.
#
# Este teto é FOLGADO (600/min) de propósito — existe para travar varredura,
# não uso. Ver `api_limiter` em core/rate_limit.py.
# ---------------------------------------------------------------------------
# Rotas que NÃO entram na conta. O login tem limitador próprio e bem mais
# apertado; contar duas vezes faria o teto geral disparar antes do específico
# e mascarar a mensagem certa.
FORA_DO_LIMITE = ("/api/v1/auth/login", "/api/v1/auth/refresh")


@app.middleware("http")
async def limite_de_requisicoes(request: Request, call_next):
    caminho = request.url.path

    # Só a API. Os arquivos do PWA são muitos por tela e não são o alvo de
    # uma varredura de dados.
    if not caminho.startswith("/api/") or caminho.startswith(FORA_DO_LIMITE):
        return await call_next(request)

    chave = chave_do_cliente(request)
    if not await run_in_threadpool(api_limiter.is_allowed, chave):
        from fastapi.responses import JSONResponse as _JSON

        return _JSON(
            status_code=429,
            content={
                "detail": (
                    "Muitas requisições em pouco tempo. Aguarde um instante e "
                    "tente de novo."
                )
            },
            headers={"Retry-After": str(api_limiter.window_seconds)},
        )

    return await call_next(request)


# ---------------------------------------------------------------------------
# Erros tratados de forma clara (em vez de "Internal Server Error").
# ---------------------------------------------------------------------------
@app.exception_handler(AuditoriaIndisponivel)
async def tratar_falha_na_auditoria(_request: Request, _exc: AuditoriaIndisponivel) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={"detail": "Não foi possível registrar a operação na auditoria. Tente novamente."},
    )


@app.exception_handler(IntegrityError)
async def tratar_integridade(request: Request, exc: IntegrityError) -> JSONResponse:
    """Violação de unicidade/chave estrangeira vira 409 com mensagem legível."""
    texto_erro = str(getattr(exc, "orig", exc))
    if "unique" in texto_erro.lower() or "duplicate" in texto_erro.lower():
        detalhe = "Já existe um registro com esse valor. Verifique se o nome, o patrimônio, o SKU ou o e-mail não estão repetidos."
    elif "foreign key" in texto_erro.lower() or "not null" in texto_erro.lower():
        detalhe = "Não foi possível salvar: há um campo obrigatório vazio ou uma referência inválida."
    else:
        detalhe = "Não foi possível salvar o registro por uma restrição do banco de dados."
    return JSONResponse(status_code=409, content={"detail": detalhe})


@app.exception_handler(DataError)
async def tratar_valor_invalido(request: Request, exc: DataError) -> JSONResponse:
    """O banco recusou o valor (número grande demais, caractere nulo, texto
    longo demais): é o que foi enviado que está errado, não o servidor."""
    logging.getLogger("app").warning("Valor recusado pelo banco em %s %s (%s)",
                                    request.method, request.url.path, type(exc.orig).__name__)
    return JSONResponse(status_code=400, content={"detail": "Um dos valores enviados não é válido. Confira e tente de novo."})


@app.exception_handler(SQLAlchemyTimeout)
async def tratar_timeout_do_banco(request: Request, exc: SQLAlchemyTimeout) -> JSONResponse:
    logging.getLogger("app").warning("Espera por conexão do banco excedida em %s %s (%s)",
                                    request.method, request.url.path, exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "Banco de dados temporariamente ocupado. Tente novamente em instantes."},
    )


@app.exception_handler(Exception)
async def tratar_erro_interno(request: Request, exc: Exception) -> JSONResponse:
    """Registra o erro no log e devolve uma mensagem útil (sem detalhes internos)."""
    logging.getLogger("app").exception("Erro não tratado em %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "Erro interno ao processar a solicitação. O detalhe foi registrado no log do servidor."},
    )


# ---------------------------------------------------------------------------
# Health check.
# ---------------------------------------------------------------------------
@app.get(TOUR_URL, include_in_schema=False)
def apresentar_tour() -> Response:
    if not TOUR_ARQUIVO.is_file():
        raise HTTPException(404, "Apresentação indisponível.")
    html = TOUR_ARQUIVO.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    scripts = re.findall(rb"<script>(.*?)</script>", html, re.DOTALL)
    hashes = " ".join(f"'sha256-{b64encode(sha256(s).digest()).decode()}'" for s in scripts) or "'none'"
    politica = (
        f"default-src 'none'; script-src {hashes}; "
        "style-src 'unsafe-inline'; img-src data: blob:; "
        "frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
    )
    return Response(html, media_type="text/html", headers={"Content-Security-Policy": politica})


@app.get("/health")
def health() -> JSONResponse:
    db_ok = True
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
    except Exception:  # pragma: no cover
        db_ok = False
    # `version` permite ao frontend perceber que está falando com um processo
    # antigo (servidor iniciado antes de uma atualização) — era a causa de
    # "método não permitido" em recursos recém-criados.
    return JSONResponse({
        "status": "ok" if db_ok else "degraded",
        "database": db_ok,
        "version": __version__,
    })


# ---------------------------------------------------------------------------
# Routers da API v1.
# ---------------------------------------------------------------------------
API = "/api/v1"
# Quem só acessa um inventário não vê nem altera registros do outro.
INVENTARIOS_DA_CONTA = Depends(limitar_inventarios)
# `require_module` protege o módulo inteiro; o frontend respeita as mesmas chaves.
app.include_router(auth.router, prefix=API)
app.include_router(auth_senha.router, prefix=API)
app.include_router(acessos.router, prefix=API)
app.include_router(integracao.router, prefix=API)
app.include_router(cadastros.router, prefix=API)
app.include_router(cadastros_painel.router, prefix=API)
app.include_router(dashboard.router, prefix=API)
app.include_router(inicio.router, prefix=API)
app.include_router(tela_inicial.router, prefix=API)
app.include_router(paginas_tv.router, prefix=API)
app.include_router(links_tv.router, prefix=API)
app.include_router(painel_gestor.router, prefix=API)
app.include_router(produtos.router, prefix=API, dependencies=[Depends(require_module("produtos"))])
# Importação ANTES do router de ativos: `/ativos/importar/...` precisa
# casar antes de `/ativos/{ativo_id}`, senão o FastAPI tenta ler
# "importar" como número e devolve 422 em vez de chegar na rota certa.
app.include_router(importacao_ativos.router, prefix=API)
app.include_router(ativos.router, prefix=API)  # gate no próprio router
app.include_router(avisos.router, prefix=API, dependencies=[INVENTARIOS_DA_CONTA])
app.include_router(avisos_email.router, prefix=API, dependencies=[INVENTARIOS_DA_CONTA])
app.include_router(smartphones.router, prefix=API)
app.include_router(infraestrutura.router, prefix=API)
app.include_router(linhas.router, prefix=API)
app.include_router(ativo_ficha.router, prefix=API)
app.include_router(termo_entrega.router, prefix=API)
app.include_router(ia.router, prefix=API)
app.include_router(movimentacoes.router, prefix=API, dependencies=[Depends(require_module("movimentacoes")), INVENTARIOS_DA_CONTA])
app.include_router(manutencoes.router, prefix=API, dependencies=[Depends(require_module("manutencoes")), INVENTARIOS_DA_CONTA])
app.include_router(qrcode.router, prefix=API)
app.include_router(zerados.router, prefix=API, dependencies=[INVENTARIOS_DA_CONTA])
app.include_router(print_router.router, prefix=API)
app.include_router(scanner.router, prefix=API, dependencies=[INVENTARIOS_DA_CONTA])
app.include_router(contagens.router, prefix=API, dependencies=[INVENTARIOS_DA_CONTA])
app.include_router(relatorios.router, prefix=API, dependencies=[Depends(require_module("relatorios")), INVENTARIOS_DA_CONTA])
app.include_router(relatorios_catalogo.router, prefix=API)
app.include_router(relatorios_montador.router, prefix=API)
app.include_router(relatorios_envios.router, prefix=API)
app.include_router(graficos.router, prefix=API)
app.include_router(admin.router, prefix=API)
app.include_router(admin_painel.router, prefix=API)
app.include_router(funcionarios.router, prefix=API)
# Pessoas saindo da empresa. Sem o limite de inventário: a solicitação mostra tudo
# o que está com a pessoa, e a conferência barra o que a conta não alcança.
app.include_router(desligamentos.rh, prefix=API)
app.include_router(desligamentos.ti, prefix=API)
app.include_router(emprestimos.router, prefix=API, dependencies=[Depends(require_module("emprestimos")), INVENTARIOS_DA_CONTA])
app.include_router(etiquetas.router, prefix=API)
app.include_router(mfa.router, prefix=API)
app.include_router(monitor_impressoras.router, prefix=API)
app.include_router(checklist.router, prefix=API)
app.include_router(financeiro.router, prefix=API, dependencies=[INVENTARIOS_DA_CONTA])  # gate por rota no próprio router
app.include_router(backups.router, prefix=API)
app.include_router(config_sistema.router, prefix=API)
app.include_router(auditoria.router, prefix=API)
app.include_router(plantas.router, prefix=API)
app.include_router(calendario.router, prefix=API, dependencies=[Depends(require_module("calendario")), INVENTARIOS_DA_CONTA])
app.include_router(notificacoes.router, prefix=API, dependencies=[INVENTARIOS_DA_CONTA])
app.include_router(notificacoes_admin.router, prefix=API)
app.include_router(manutencao_admin.router, prefix=API)
app.include_router(agente.router, prefix=API)
app.include_router(dispositivos_agente.router, prefix=API)
app.include_router(acoes_agente.router, prefix=API)
app.include_router(kanban.router, prefix=API)
app.include_router(mapa.router, prefix=API)
app.include_router(mapa_salas.router, prefix=API)
app.include_router(reportes.router, prefix=API)
app.include_router(banco.router, prefix=API)
app.include_router(busca.router, prefix=API)
app.include_router(contratos.router, prefix=API, dependencies=[Depends(require_module("contratos"))])
app.include_router(lgpd.router, prefix=API)
app.include_router(descarte.router, prefix=API, dependencies=[Depends(require_module("descarte")), INVENTARIOS_DA_CONTA])
app.include_router(descarte_lotes.router, prefix=API, dependencies=[INVENTARIOS_DA_CONTA])
# **Antes** do router de software: /softwares/{software_id} casa com
# qualquer segmento, inclusive com /softwares/instalados. O FastAPI resolve
# na ordem de registro, entao a rota mais especifica precisa vir primeiro.
app.include_router(software_instalado.router, prefix=API)
app.include_router(software.router, prefix=API, dependencies=[INVENTARIOS_DA_CONTA])
# Transferências são a tela de Movimentações no frontend (mesma chave em
# `acesso_usuario._MODULOS_DA_ROTA`).
app.include_router(transferencias.router, prefix=API, dependencies=[Depends(require_module("movimentacoes")), INVENTARIOS_DA_CONTA])


# ---------------------------------------------------------------------------


# Frontend estático.
# ---------------------------------------------------------------------------
if FRONTEND_DIR.exists():
    # Serve o PWA. Mount registrado por último para não sombrear /api e /health.
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
