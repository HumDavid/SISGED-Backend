from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.modules.courses.router import router as cursos_router
from app.modules.perfis.router import router as perfis_router
from app.modules.matricula.router import router as matriculas_router
from app.modules.simulations.router import router as flows_router
from app.modules.flows.router import router as simulations_router


app = FastAPI(title="Sisgedi API")

# Configuração CORS
origins = [
    "http://localhost",
    "http://localhost:3000",
    "http://localhost:5173",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:5173",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(cursos_router, prefix="/api/v1")
app.include_router(perfis_router, prefix="/api/v1")
app.include_router(matriculas_router, prefix="/api/v1")
app.include_router(flows_router, prefix="/api/v1")
app.include_router(simulations_router, prefix="/api/v1")
