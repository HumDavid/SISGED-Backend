from fastapi import FastAPI
from app.modules.courses.router import router as courses_router

app = FastAPI(title="Sisgedi API")
app.include_router(courses_router, prefix="/api/v1")