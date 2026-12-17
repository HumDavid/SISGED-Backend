from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class SimulationCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nome: str = Field(..., min_length=1, max_length=150, examples=["Minha simulação"])


class SimulationUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nome: str = Field(..., min_length=1, max_length=150)


class SimulationItemCreate(BaseModel):
    fluxo_disciplina_id: UUID
    semestre_simulado: int = Field(..., ge=1, le=30)


class SimulationItemUpdate(BaseModel):
    semestre_simulado: int = Field(..., ge=1, le=30)


class SimulationItemOut(BaseModel):
    simulacao_id: UUID
    fluxo_disciplina_id: UUID
    semestre_simulado: int
    disciplina: dict | None = None
    pre_requisitos: list[UUID] = Field(default_factory=list)
    areas: list[dict] = Field(default_factory=list)


class SimulationOut(BaseModel):
    id: UUID
    aluno_id: UUID
    nome: str
    criada_em: datetime
    atualizada_em: datetime
    itens: list[SimulationItemOut] = Field(default_factory=list)


class DisciplineCatalogItem(BaseModel):
    fluxo_disciplina_id: UUID
    fluxo_id: UUID
    disciplina_id: UUID
    semestre: int
    tipo: Literal["OBRIGATORIA", "OPTATIVA"]
    disciplina: dict
    pre_requisitos: list[UUID] = Field(default_factory=list)
    areas: list[dict] = Field(default_factory=list)
    progresso: Literal["CURSANDO", "CONCLUIDA"] | None = None
    prioridade: int | None = None


class StudentProgressOut(BaseModel):
    fluxo_disciplina_id: UUID
    status: Literal["CURSANDO", "CONCLUIDA"]
    atualizado_em: datetime
    disciplina: dict | None = None


class PriorityInput(BaseModel):
    peso: int = Field(..., ge=1, le=5, description="Peso de prioridade entre 1 e 5")


class PriorityOut(BaseModel):
    aluno_id: UUID
    fluxo_disciplina_id: UUID
    peso: int
    disciplina: dict | None = None


class FocusOut(BaseModel):
    aluno_id: UUID
    area_id: UUID
    area: dict | None = None


class AreaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    curso_id: UUID
    nome: str


class SimulationValidationOut(BaseModel):
    valida: bool
    erros: list[str] = Field(default_factory=list)
    creditos_por_semestre: dict[int, int] = Field(default_factory=dict)
    limite_creditos_semestre: int | None = None
    semestres_restantes_estimados: int | None = None
