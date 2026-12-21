from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.database import get_supabase
from app.modules.admin.router import router as admin_router
from app.modules.courses.router import router as cursos_router
from app.modules.flows.router import base_flows_router, router as flows_router
from app.modules.matricula.router import router as matriculas_router
from app.modules.perfis.router import router as perfis_router
from app.modules.progresso.router import router as progresso_router
from app.modules.simulations.router import router as simulations_router


app = FastAPI(title="Sisgedi API")

# Configuração CORS via variável de ambiente CORS_ORIGINS
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://sisged-app-front.vercel.app", *settings.cors_origins_list,
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def protect_private_responses(request: Request, call_next):
    response = await call_next(request)
    if (
        "authorization" in request.headers
        or "x-admin-key" in request.headers
        or request.url.path.startswith(("/api/v1/perfis/", "/api/v1/admin/"))
    ):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # Em falhas de validação do modelo, "input" pode conter o cadastro inteiro, inclusive a senha.
    detail = [
        {key: error[key] for key in ("type", "loc", "msg") if key in error}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": detail})


@app.get("/health", tags=["Operação"])
def health_check():
    """Sinal de vida do processo, independente dos serviços externos."""
    return {"status": "ok", "service": "sisgedi-api"}


@app.get("/ready", tags=["Operação"])
def readiness():
    """Testa a Data API usando a conexão e as permissões reais do backend."""
    try:
        pronto = get_supabase().rpc("verificar_api_sisgedi", {}).execute().data is True
    except Exception:
        # Não devolver URLs, segredos ou detalhes do banco em uma rota pública.
        pronto = False
    return JSONResponse(
        status_code=200 if pronto else 503,
        content={"status": "ok" if pronto else "indisponivel"},
        headers={"Cache-Control": "no-store"},
    )


app.include_router(cursos_router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")
app.include_router(perfis_router, prefix="/api/v1")
app.include_router(matriculas_router, prefix="/api/v1")
app.include_router(flows_router, prefix="/api/v1")
app.include_router(base_flows_router, prefix="/api/v1")
app.include_router(progresso_router, prefix="/api/v1")
app.include_router(simulations_router, prefix="/api/v1")
