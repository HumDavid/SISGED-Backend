from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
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
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", tags=["Operação"])
def health_check():
    """Verifica se a API está ativa e pronta para receber requisições."""
    return {"status": "ok", "service": "sisgedi-api"}


app.include_router(cursos_router, prefix="/api/v1")
app.include_router(perfis_router, prefix="/api/v1")
app.include_router(matriculas_router, prefix="/api/v1")
app.include_router(flows_router, prefix="/api/v1")
app.include_router(base_flows_router, prefix="/api/v1")
app.include_router(progresso_router, prefix="/api/v1")
app.include_router(simulations_router, prefix="/api/v1")
