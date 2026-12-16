from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field


class CursoCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nome: str = Field(..., min_length=3, max_length=150, examples=["Ciência da Computação"])
    codigo: str = Field(..., min_length=2, max_length=30, examples=["CC-UECE"])


class CursoOut(BaseModel):
    id: UUID
    nome: str
    codigo: str
    criado_em: datetime

    model_config = ConfigDict(from_attributes=True)