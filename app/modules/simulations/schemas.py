from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


MAX_SIMULATION_SEMESTERS = 30


class SimulationItemCreate(BaseModel):
    fluxo_disciplina_id: UUID
    semestre_simulado: int = Field(..., ge=1, le=MAX_SIMULATION_SEMESTERS)


class SimulationCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nome: str = Field(..., min_length=1, max_length=150, examples=["Minha simulação"])
    preencher_melhor_caminho: bool = Field(
        default=False,
        description="Se true (e `itens` vazio), inicializa a simulação com a rota completa recomendada.",
    )
    itens: list[SimulationItemCreate] = Field(
        default_factory=list,
        max_length=200,
        description="Itens iniciais opcionais (ex.: ao salvar uma recomendação ou simulação descartável).",
    )


class SimulationUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nome: str = Field(..., min_length=1, max_length=150)


class SimulationItemUpdate(BaseModel):
    semestre_simulado: int = Field(..., ge=1, le=MAX_SIMULATION_SEMESTERS)


class ScenarioSimulationIn(BaseModel):
    itens: list[SimulationItemCreate] = Field(default_factory=list, max_length=200)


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


class RecommendedDisciplineOut(BaseModel):
    fluxo_disciplina_id: UUID
    disciplina_id: UUID
    semestre_recomendado: int
    semestre_matriz: int
    tipo: Literal["OBRIGATORIA", "OPTATIVA"]
    creditos: int
    prioridade: int | None = None
    eh_caminho_critico: bool = False
    corresponde_foco: bool = False
    disciplina: dict
    pre_requisitos: list[UUID] = Field(default_factory=list)
    areas: list[dict] = Field(default_factory=list)


class RecommendedSemesterOut(BaseModel):
    semestre_recomendado: int
    total_creditos: int
    disciplinas: list[RecommendedDisciplineOut] = Field(default_factory=list)


class SimulationValidationOut(BaseModel):
    valida: bool
    erros: list[str] = Field(default_factory=list)
    creditos_por_semestre: dict[int, int] = Field(default_factory=dict)
    limite_creditos_semestre: int | None = None
    semestres_simulados: int = 0
    semestres_restantes_estimados: int | None = None
    semestres_minimos_viaveis: int | None = Field(
        default=None, description="Menor duração encontrada ao reorganizar as disciplinas. Null se não há rota viável.",
    )
    semestres_adicionais_pos_simulacao: int | None = None
    conclui_graduacao: bool = False
    obrigatorias_faltantes: int = 0
    creditos_optativas_faltantes: int = 0
    proximos_semestres_projetados: list[RecommendedSemesterOut] = Field(default_factory=list)


class PathRecommendationOut(BaseModel):
    modo: Literal["MELHOR_CAMINHO", "PREFERENCIA_AREA"]
    semestres_restantes: int | None = Field(
        description="Semestres futuros estimados. Zero se não há pendências futuras e null se a rota é inviável. Consulte avisos.",
    )
    max_creditos_semestre: int
    creditos_optativas_minimos: int
    creditos_pendentes_planejados: int
    ja_concluido: bool
    conclui_no_semestre_atual: bool
    areas_foco_aplicadas: list[AreaOut] = Field(default_factory=list)
    proximo_semestre: list[RecommendedDisciplineOut] = Field(default_factory=list)
    semestres: list[RecommendedSemesterOut] = Field(default_factory=list)
    caminho_critico_ids: list[UUID] = Field(default_factory=list)
    avisos: list[str] = Field(default_factory=list)


class DisciplineImpactItemOut(BaseModel):
    fluxo_disciplina_id: UUID
    nome: str
    codigo: str | None = None
    semestre: int
    tipo: Literal["OBRIGATORIA", "OPTATIVA"]


class DisciplineConclusionSimulationOut(BaseModel):
    disciplina_alvo: DisciplineImpactItemOut
    status_atual: Literal["PENDENTE", "CURSANDO", "CONCLUIDA"]
    semestre_conclusao_alvo: int
    eh_caminho_critico: bool
    semestres_formatura_atuais: int
    semestres_formatura_apos_concluir: int
    reducao_semestres_formatura: int
    trilha_ate_alvo: list[RecommendedSemesterOut] = Field(default_factory=list)
    dependentes_diretos: list[DisciplineImpactItemOut] = Field(default_factory=list)
    dependentes_transitivos: list[DisciplineImpactItemOut] = Field(default_factory=list)
    optativas_desbloqueadas: list[DisciplineImpactItemOut] = Field(default_factory=list)
