from fastapi import FastAPI
from app.modules.courses.router import router as cursos_router
from app.modules.perfis.router import router as perfis_router

app = FastAPI(title="Sisgedi API")
app.include_router(cursos_router, prefix="/api/v1")
app.include_router(perfis_router, prefix="/api/v1")
