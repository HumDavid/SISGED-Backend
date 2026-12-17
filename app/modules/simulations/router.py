from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.core.auth import get_current_user
from app.core.database import supabase
from app.modules.simulations.repository import SimulationRepository
from app.modules.simulations.schemas import (
    AreaOut,
    DisciplineCatalogItem,
    FocusOut,
    PriorityInput,
    PriorityOut,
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


@router.get("", response_model=list[SimulationOut])
def list_simulations(current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.list_simulations(UUID(current_user.id))


@router.post("", response_model=SimulationOut, status_code=status.HTTP_201_CREATED)
def create_simulation(payload: SimulationCreate, current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.create_simulation(UUID(current_user.id), payload.nome)


@router.post("/{simulation_id}/validar", response_model=SimulationValidationOut)
def validate_simulation(simulation_id: UUID, current_user=Depends(get_current_user), service: SimulationService = Depends(get_simulation_service)):
    return service.validate_simulation(UUID(current_user.id), simulation_id)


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
