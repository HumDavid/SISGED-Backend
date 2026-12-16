from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


FlowStatus = Literal["RASCUNHO", "PUBLICADO", "ARQUIVADO"]
DisciplineType = Literal["OBRIGATORIA", "OPTATIVA"]


class FlowCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nome: str = Field(..., min_length=3, max_length=150)
    ingresso: str = Field(..., pattern=r"^\d{4}\.[12]$")
    max_creditos_semestre: int = Field(default=24, ge=1, le=100)
    eh_modelo_base: bool = False


class FlowDuplicate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nome: str = Field(..., min_length=3, max_length=150)
    ingresso: str = Field(..., pattern=r"^\d{4}\.[12]$")


class FlowUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nome: str | None = Field(default=None, min_length=3, max_length=150)
    max_creditos_semestre: int | None = Field(default=None, ge=1, le=100)

    @model_validator(mode="after")
    def validate_not_empty(self):
        if self.nome is None and self.max_creditos_semestre is None:
            raise ValueError("Informe ao menos um campo para atualização.")
        return self


class FlowDisciplineCreate(BaseModel):
    disciplina_id: UUID
    semestre: int = Field(..., ge=1, le=30)
    tipo: DisciplineType = "OBRIGATORIA"


class FlowDisciplineUpdate(BaseModel):
    semestre: int | None = Field(default=None, ge=1, le=30)
    tipo: DisciplineType | None = None

    @model_validator(mode="after")
    def validate_not_empty(self):
        if self.semestre is None and self.tipo is None:
            raise ValueError("Informe semestre ou tipo para atualizar.")
        return self


class PrerequisiteCreate(BaseModel):
    requisito_id: UUID = Field(..., description="ID de outra entrada da tabela fluxo_disciplinas no mesmo fluxo.")


class FlowDisciplineAreaCreate(BaseModel):
    area_id: UUID


class FlowDisciplineOut(BaseModel):
    id: UUID
    fluxo_id: UUID
    disciplina_id: UUID
    semestre: int
    tipo: DisciplineType
    disciplina: dict | None = None
    pre_requisitos: list[UUID] = Field(default_factory=list)
    areas: list[dict] = Field(default_factory=list)


class FlowSummaryOut(BaseModel):
    id: UUID
    nome: str


class FlowOut(BaseModel):
    id: UUID
    curso_id: UUID
    coordenador_id: UUID | None = None
    nome: str
    status: FlowStatus
    eh_modelo_base: bool
    max_creditos_semestre: int
    disciplinas: list[FlowDisciplineOut] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)
    
    ingresso: str
    criado_por_id: UUID | None = None


class DisciplineCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    codigo: str = Field(..., min_length=2, max_length=20)
    nome: str = Field(..., min_length=3, max_length=150)
    creditos: int = Field(default=4, ge=1, le=40)

    @field_validator("codigo")
    @classmethod
    def uppercase_code(cls, value: str) -> str:
        return value.upper()


class DisciplineUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    codigo: str | None = Field(default=None, min_length=2, max_length=20)
    nome: str | None = Field(default=None, min_length=3, max_length=150)
    creditos: int | None = Field(default=None, ge=1, le=40)

    @field_validator("codigo")
    @classmethod
    def uppercase_code(cls, value: str | None) -> str | None:
        return value.upper() if value else value


class DisciplineCatalogOut(BaseModel):
    id: UUID
    curso_id: UUID
    codigo: str
    nome: str
    creditos: int


class InterestAreaOut(BaseModel):
    id: UUID
    curso_id: UUID
    nome: str
