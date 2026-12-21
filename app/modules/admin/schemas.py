from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.modules.courses.schemas import CursoOut
from app.modules.perfis.schemas import PerfilResponse


class CoordenadorInicial(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nome: str = Field(..., min_length=2, max_length=150, examples=["Maria Silva"])
    email: EmailStr = Field(..., examples=["maria.silva@uece.br"])
    senha: str = Field(..., min_length=8, description="Senha inicial (mínimo 8 caracteres).")


class AdminCursoCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    nome: str = Field(..., min_length=3, max_length=150, examples=["Ciência da Computação"])
    codigo: str = Field(..., min_length=2, max_length=30, examples=["CC-UECE"])
    coordenador: CoordenadorInicial | None = Field(
        default=None,
        description=(
            "Recomendado. Cria junto a conta do primeiro coordenador, já aprovada, de forma atômica. "
            "Sem isto, o primeiro coordenador que se cadastrar no curso será aprovado automaticamente."
        ),
    )


class AdminCursoOut(BaseModel):
    curso: CursoOut
    coordenador: PerfilResponse | None = None
