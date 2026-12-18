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
    creditos_optativas_minimos: int = Field(default=0, ge=0, le=300)
    eh_modelo_base: bool = False


class FlowDuplicate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nome: str = Field(..., min_length=3, max_length=150)
    ingresso: str = Field(..., pattern=r"^\d{4}\.[12]$")


class FlowFromTemplateCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nome: str = Field(..., min_length=3, max_length=150)
    ingresso: str = Field(..., pattern=r"^\d{4}\.[12]$")
    max_creditos_semestre: int | None = Field(default=None, ge=1, le=100)
    creditos_optativas_minimos: int | None = Field(default=None, ge=0, le=300)


class FlowUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nome: str | None = Field(default=None, min_length=3, max_length=150)
    ingresso: str | None = Field(default=None, pattern=r"^\d{4}\.[12]$")
    max_creditos_semestre: int | None = Field(default=None, ge=1, le=100)
    creditos_optativas_minimos: int | None = Field(default=None, ge=0, le=300)
    eh_modelo_base: bool | None = None

    @model_validator(mode="after")
    def validate_not_empty(self):
        if (
            self.nome is None
            and self.ingresso is None
            and self.max_creditos_semestre is None
            and self.creditos_optativas_minimos is None
            and self.eh_modelo_base is None
        ):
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


class BaseFlowSummaryOut(BaseModel):
    id: UUID
    curso_id: UUID | None
    curso_codigo: str | None = None
    curso_nome: str | None = None
    nome: str
    ingresso: str
    status: FlowStatus
    max_creditos_semestre: int
    creditos_optativas_minimos: int = 0
    total_disciplinas: int = 0


class FlowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    # Modelos globais de bases anteriores podem não ter curso de origem.
    curso_id: UUID | None
    coordenador_id: UUID | None = None
    criado_por_id: UUID | None = None
    nome: str
    ingresso: str
    status: FlowStatus
    eh_modelo_base: bool
    max_creditos_semestre: int
    creditos_optativas_minimos: int = 0
    disciplinas: list[FlowDisciplineOut] = Field(default_factory=list)

    @field_validator("creditos_optativas_minimos", mode="before")
    @classmethod
    def default_min_optatives(cls, value: int | None) -> int:
        return 0 if value is None else value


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


class InterestAreaCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nome: str = Field(..., min_length=2, max_length=100, examples=["Inteligência Artificial"])


class InterestAreaUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nome: str = Field(..., min_length=2, max_length=100)


class InterestAreaOut(BaseModel):
    id: UUID
    curso_id: UUID
    nome: str
