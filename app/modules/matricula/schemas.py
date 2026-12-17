from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ScheduleInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    dia_semana: int = Field(..., ge=0, le=4, description="0=segunda-feira, 4=sexta-feira")
    turno: Literal["MANHA", "TARDE", "NOITE"]
    slot_inicio: int = Field(..., ge=0, le=5, description="0=A, 5=F")
    slot_fim: int = Field(..., ge=0, le=5, description="0=A, 5=F")

    @model_validator(mode="after")
    def validate_slots(self):
        if self.slot_inicio > self.slot_fim:
            raise ValueError("O slot inicial não pode ser posterior ao slot final.")
        return self


class EnrollmentPeriodCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    semestre_letivo: str = Field(..., min_length=1, max_length=20, examples=["2027.1"])
    data_inicio: date
    data_fim: date

    @model_validator(mode="after")
    def validate_dates(self):
        if self.data_inicio > self.data_fim:
            raise ValueError("A data inicial deve ser anterior ou igual à data final.")
        return self


class EnrollmentPeriodOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    fluxo_id: UUID
    criado_por_id: UUID | None = None
    semestre_letivo: str
    data_inicio: date
    data_fim: date
    iniciado: bool
    finalizado_em: datetime | None = None
    criado_em: datetime


class OfferCreate(BaseModel):
    fluxo_disciplina_id: UUID
    horarios: list[ScheduleInput] = Field(..., min_length=1, description="Pelo menos um dia/horário obrigatório (US13).")


class ScheduleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    oferta_id: UUID
    dia_semana: int
    turno: str
    slot_inicio: int
    slot_fim: int


class OfferOut(BaseModel):
    id: UUID
    periodo_id: UUID
    fluxo_disciplina_id: UUID
    disciplina: dict | None = None
    horarios: list[ScheduleOut] = Field(default_factory=list)


class EnrollmentItemCreate(BaseModel):
    oferta_id: UUID


class EnrollmentItemOut(BaseModel):
    oferta_id: UUID
    disciplina: dict | None = None
    horarios: list[ScheduleOut] = Field(default_factory=list)


class EnrollmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    aluno_id: UUID
    periodo_id: UUID
    status: Literal["RASCUNHO", "ENVIADA"]
    enviada_em: datetime | None = None
    itens: list[EnrollmentItemOut] = Field(default_factory=list)
