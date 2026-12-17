from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

from app.core.config import settings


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


class EnrollmentPeriodUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    semestre_letivo: str | None = Field(default=None, min_length=1, max_length=20)
    data_inicio: date | None = None
    data_fim: date | None = None

    @model_validator(mode="after")
    def validate_non_empty_and_dates(self):
        if not self.model_fields_set:
            raise ValueError("Informe ao menos um campo para atualizar o período.")
        if self.data_inicio is not None and self.data_fim is not None and self.data_inicio > self.data_fim:
            raise ValueError("A data inicial deve ser anterior ou igual à data final.")
        return self


PeriodState = Literal["NAO_INICIADO", "AGENDADO", "ABERTO", "FORA_DO_PRAZO", "FINALIZADO"]


def period_state(iniciado: bool, finalizado_em: object, data_inicio: str | date, data_fim: str | date) -> PeriodState:
    if finalizado_em:
        return "FINALIZADO"
    if not iniciado:
        return "NAO_INICIADO"
    today = settings.today().isoformat()
    if today < str(data_inicio):
        return "AGENDADO"
    return "ABERTO" if today <= str(data_fim) else "FORA_DO_PRAZO"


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

    @computed_field
    @property
    def estado(self) -> PeriodState:
        return period_state(self.iniciado, self.finalizado_em, self.data_inicio, self.data_fim)


class OfferCreate(BaseModel):
    fluxo_disciplina_id: UUID
    horarios: list[ScheduleInput] = Field(..., min_length=1, description="Pelo menos um dia/horário obrigatório (US13).")


class OfferUpdate(BaseModel):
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
    semestre: int | None = None
    tipo: Literal["OBRIGATORIA", "OPTATIVA"] | None = None
    ja_concluida: bool = False
    ja_cursando: bool = False
    bloqueada_por_pre_requisitos: bool = False
    pre_requisitos_pendentes: list[str] = Field(default_factory=list)


class EnrollmentSnapshot(BaseModel):
    """IDs exibidos ao aluno antes do envio ou da substituição da grade."""
    ofertas_esperadas: list[UUID]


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


class EnrollmentModeStatusOut(BaseModel):
    ativo: bool
    periodo: EnrollmentPeriodOut | None = None
    matricula_status: Literal["NAO_INICIADA", "RASCUNHO", "ENVIADA"] | None = None
    max_creditos_semestre: int | None = None


class EnrollmentRecommendationOut(BaseModel):
    ofertas_recomendadas: list[OfferOut] = Field(default_factory=list)
    total_creditos: int = 0
    max_creditos_semestre: int = 24
    semestres_estimados_fluxo_ideal: int = 0
    semestres_restantes_ajustados: int = 0
    disciplinas_ideais_nao_ofertadas: list[str] = Field(default_factory=list)
    disciplinas_ideais_com_conflito: list[str] = Field(default_factory=list)
    avisos: list[str] = Field(default_factory=list)


class OfferDemandOut(BaseModel):
    oferta_id: UUID
    fluxo_disciplina_id: UUID
    disciplina_nome: str
    disciplina_codigo: str | None = None
    enviadas: int = 0
    rascunhos: int = 0


class PeriodEnrollmentSummaryOut(BaseModel):
    periodo_id: UUID
    total_matriculas_enviadas: int = 0
    total_matriculas_rascunho: int = 0
    demanda_por_oferta: list[OfferDemandOut] = Field(default_factory=list)
