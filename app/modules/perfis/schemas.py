from datetime import datetime
from typing import Literal, Optional
from uuid import UUID
from pydantic import BaseModel, EmailStr, Field


class CriarPerfilAlunoRequest(BaseModel):
    email: EmailStr
    senha: str = Field(..., min_length=6, description="Senha de acesso ao Supabase Auth")
    nome: str = Field(..., min_length=2, max_length=150)
    curso_id: UUID
    fluxo_id: UUID


class CriarPerfilCoordenadorRequest(BaseModel):
    email: EmailStr
    senha: str = Field(..., min_length=6, description="Senha de acesso ao Supabase Auth")
    nome: str = Field(..., min_length=2, max_length=150)
    curso_id: UUID


class PerfilResponse(BaseModel):
    id: UUID
    email: Optional[str] = None
    nome: str
    papel: Literal["ALUNO", "COORDENADOR"]
    curso_id: UUID
    fluxo_id: Optional[UUID] = None
    aprovado: bool
    criado_em: datetime
    atualizado_em: datetime

    class Config:
        from_attributes = True