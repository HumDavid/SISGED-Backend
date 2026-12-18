from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class NovoCursoInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nome: str = Field(..., min_length=3, max_length=150, examples=["Ciência da Computação"])
    codigo: str = Field(..., min_length=2, max_length=30, examples=["CC-UECE"])


class CriarPerfilAlunoRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    senha: str = Field(..., min_length=8, description="Senha de acesso ao Supabase Auth (mínimo 8 caracteres)")
    nome: str = Field(..., min_length=2, max_length=150)
    curso_id: UUID
    fluxo_id: UUID


class CriarPerfilCoordenadorRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    senha: str = Field(..., min_length=8, description="Senha de acesso ao Supabase Auth (mínimo 8 caracteres)")
    nome: str = Field(..., min_length=2, max_length=150)
    curso_id: Optional[UUID] = None
    novo_curso: Optional[NovoCursoInput] = None

    @model_validator(mode="after")
    def validar_curso_ou_novo_curso(self):
        if bool(self.curso_id) == bool(self.novo_curso):
            raise ValueError("Informe exatamente um entre 'curso_id' (curso existente) ou 'novo_curso'.")
        return self


class PerfilResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: Optional[str] = None
    nome: str
    papel: Literal["ALUNO", "COORDENADOR"]
    curso_id: UUID
    fluxo_id: Optional[UUID] = None
    aprovado: bool
    criado_em: datetime
    atualizado_em: datetime
