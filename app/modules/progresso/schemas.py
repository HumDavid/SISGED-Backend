from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

ProgressStoredStatus = Literal["CURSANDO", "CONCLUIDA"]
ProgressTargetStatus = Literal["PENDENTE", "CURSANDO", "CONCLUIDA"]


class ProgressoUpdateIn(BaseModel):
    status: ProgressStoredStatus
    cascata: bool = False


class ProgressoLoteItemIn(BaseModel):
    fluxo_disciplina_id: UUID
    status: ProgressTargetStatus


class ProgressoLoteIn(BaseModel):
    itens: list[ProgressoLoteItemIn] = Field(..., min_length=1, max_length=100)
    cascata: bool = False


class DisciplinaAfetadaOut(BaseModel):
    fluxo_disciplina_id: UUID
    nome: str
    status_anterior: ProgressStoredStatus


class ProgressoItemOut(BaseModel):
    fluxo_disciplina_id: UUID
    status: ProgressStoredStatus
    atualizado_em: datetime
    disciplina: dict | None = None


class ProgressoMutationOut(BaseModel):
    fluxo_disciplina_id: UUID
    status: ProgressTargetStatus
    atualizado_em: datetime | None = None
    revertidos_em_cascata: list[DisciplinaAfetadaOut] = Field(default_factory=list)


class ProgressoLoteOut(BaseModel):
    atualizados: list[ProgressoLoteItemIn] = Field(default_factory=list)
    revertidos_em_cascata: list[DisciplinaAfetadaOut] = Field(default_factory=list)


class ProgressoResumoOut(BaseModel):
    total_disciplinas: int
    disciplinas_exigidas_total: int = 0
    disciplinas_efetivas_concluidas: int = 0
    concluidas: int
    cursando: int
    pendentes: int
    obrigatorias_total: int
    obrigatorias_concluidas: int
    optativas_concluidas: int
    creditos_concluidos: int
    creditos_cursando: int
    creditos_obrigatorias_total: int
    creditos_obrigatorias_concluidos: int
    creditos_optativas_concluidos: int
    creditos_optativas_minimos: int
    creditos_exigidos_total: int
    max_creditos_semestre: int = 24
    percentual_disciplinas: float
    percentual_creditos: float
