from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.core.auth import get_current_user
from app.core.database import supabase
from app.modules.simulations.repository import SimulationRepository
from app.modules.simulations.schemas import (
    AreaOut,
    DisciplineCatalogItem,
    DisciplineConclusionSimulationOut,
    FocusOut,
    PathRecommendationOut,
    PriorityInput,
    PriorityOut,
    RecommendedSemesterOut,
    ScenarioSimulationIn,
    SimulationCreate,
    SimulationItemCreate,
    SimulationItemUpdate,
    SimulationOut,
    SimulationUpdate,
    SimulationValidationOut,
    StudentProgressOut,
)
from app.modules.simulations.service import SimulationService

router = APIRouter(prefix="/simulacoes", tags=["Simulações"])


def get_simulation_service() -> SimulationService:
    return SimulationService(SimulationRepository(supabase))


# ---------------------------------------------------------------------------
# Rotas algorítmicas e catálogos estáticos (declarados ANTES de /{simulation_id})
# ---------------------------------------------------------------------------

@router.get("/melhor-caminho", response_model=PathRecommendationOut)
def get_best_path(
    considerar_cursando: bool = Query(
        default=True,
        description="Se true, considera disciplinas atualmente CURSANDO como concluídas para o 1º semestre futuro.",
    ),
    current_user=Depends(get_current_user),
    service: SimulationService = Depends(get_simulation_service),
):
    """Estima uma rota de conclusão respeitando pré-requisitos, créditos e pesos (RF10–RF12)."""
    return service.calcular_melhor_caminho(UUID(current_user.id), considerar_cursando=considerar_cursando)


@router.get("/preferencia-area", response_model=PathRecommendationOut)
def get_area_preference_path(
    area_ids: list[UUID] | None = Query(
        default=None,
        description="Lista opcional de áreas para filtrar/priorizar. Se omitida, usa as áreas salvas em foco_aluno.",
    ),
    considerar_cursando: bool = Query(default=True),
    current_user=Depends(get_current_user),
    service: SimulationService = Depends(get_simulation_service),
):
    """Recomenda o caminho otimizado priorizando optativas e disciplinas ligadas às áreas de interesse (RF10)."""
    return service.melhor_caminho_preferencia(
        UUID(current_user.id),
        area_ids=area_ids,
        considerar_cursando=considerar_cursando,
    )


@router.get("/conclusao-disciplina/{fluxo_disciplina_id}", response_model=DisciplineConclusionSimulationOut)
def get_discipline_conclusion_simulation(
    fluxo_disciplina_id: UUID,
    considerar_cursando: bool = Query(default=True),
    current_user=Depends(get_current_user),
    service: SimulationService = Depends(get_simulation_service),
):
    """Estima a trilha até concluir uma disciplina específica e o impacto de desbloqueio/tempo."""
    return service.simular_conclusao_disciplina(
        UUID(current_user.id),
        fluxo_disciplina_id,
        considerar_cursando=considerar_cursando,
    )


@router.post("/simular-cenario", response_model=SimulationValidationOut)
def simulate_ephemeral_scenario(
    payload: ScenarioSimulationIn,
    current_user=Depends(get_current_user),
    service: SimulationService = Depends(get_simulation_service),
):
    """Valida e estima semestres restantes para um cenário hipotético em tempo real sem salvar no banco (US12)."""
    return service.simulate_ephemeral_scenario(UUID(current_user.id), payload.itens)


@router.post("/auto-organizar-cenario", response_model=list[RecommendedSemesterOut])
def auto_organize_ephemeral_scenario(
    payload: ScenarioSimulationIn,
    current_user=Depends(get_current_user),
    service: SimulationService = Depends(get_simulation_service),
):
    """Distribui automaticamente as disciplinas informadas em semestres válidos respeitando pré-requisitos e créditos."""
    return service.auto_organize_ephemeral(UUID(current_user.id), payload.itens)


@router.get("", response_model=list[SimulationOut])
def list_simulations(current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.list_simulations(UUID(current_user.id))


@router.post("", response_model=SimulationOut, status_code=status.HTTP_201_CREATED)
def create_simulation(payload: SimulationCreate, current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.create_simulation(
        UUID(current_user.id),
        payload.nome,
        initial_items=payload.itens,
        fill_best_path=payload.preencher_melhor_caminho,
    )


@router.get("/catalogo/disciplinas", response_model=list[DisciplineCatalogItem])
def list_discipline_catalog(current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.list_catalog(UUID(current_user.id))


@router.get("/progresso", response_model=list[StudentProgressOut])
def list_student_progress(current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.list_progress(UUID(current_user.id))


@router.get("/areas", response_model=list[AreaOut])
def list_interest_areas(current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.list_areas(UUID(current_user.id))


@router.get("/prioridades", response_model=list[PriorityOut])
def list_priorities(current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.list_priorities(UUID(current_user.id))


@router.put("/prioridades/{flow_discipline_id}", response_model=PriorityOut)
def set_priority(flow_discipline_id: UUID, payload: PriorityInput, current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.set_priority(UUID(current_user.id), flow_discipline_id, payload.peso)


@router.delete("/prioridades/{flow_discipline_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_priority(flow_discipline_id: UUID, current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    service.delete_priority(UUID(current_user.id), flow_discipline_id)


@router.get("/focos", response_model=list[FocusOut])
def list_focus_areas(current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.list_focus_areas(UUID(current_user.id))


@router.put("/focos/{area_id}", response_model=FocusOut)
def add_focus_area(area_id: UUID, current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.add_focus_area(UUID(current_user.id), area_id)


@router.delete("/focos/{area_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_focus_area(area_id: UUID, current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    service.delete_focus_area(UUID(current_user.id), area_id)


# ---------------------------------------------------------------------------
# Rotas parametrizadas por {simulation_id}
# ---------------------------------------------------------------------------

@router.post("/{simulation_id}/validar", response_model=SimulationValidationOut)
def validate_simulation(simulation_id: UUID, current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.validate_simulation(UUID(current_user.id), simulation_id)


@router.post("/{simulation_id}/auto-organizar", response_model=SimulationOut)
def auto_organize_simulation(simulation_id: UUID, current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    """Reorganiza automaticamente os itens de uma simulação salva em semestres válidos sem conflitos."""
    return service.auto_organize_simulation(UUID(current_user.id), simulation_id)


@router.get("/{simulation_id}", response_model=SimulationOut)
def get_simulation(simulation_id: UUID, current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.get_simulation(UUID(current_user.id), simulation_id)


@router.patch("/{simulation_id}", response_model=SimulationOut)
def update_simulation(simulation_id: UUID, payload: SimulationUpdate, current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.update_simulation(UUID(current_user.id), simulation_id, payload.nome)


@router.delete("/{simulation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_simulation(simulation_id: UUID, current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    service.delete_simulation(UUID(current_user.id), simulation_id)


@router.post("/{simulation_id}/itens", response_model=SimulationOut, status_code=status.HTTP_201_CREATED)
def add_simulation_item(simulation_id: UUID, payload: SimulationItemCreate, current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.add_item(UUID(current_user.id), simulation_id, payload.fluxo_disciplina_id, payload.semestre_simulado)


@router.patch("/{simulation_id}/itens/{flow_discipline_id}", response_model=SimulationOut)
def update_simulation_item(simulation_id: UUID, flow_discipline_id: UUID, payload: SimulationItemUpdate, current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.update_item(UUID(current_user.id), simulation_id, flow_discipline_id, payload.semestre_simulado)


@router.delete("/{simulation_id}/itens/{flow_discipline_id}", response_model=SimulationOut)
def delete_simulation_item(simulation_id: UUID, flow_discipline_id: UUID, current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.delete_item(UUID(current_user.id), simulation_id, flow_discipline_id)
