from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.core.auth import get_current_user
from app.core.database import supabase
from app.modules.flows.repository import FlowRepository
from app.modules.flows.schemas import (
    BaseFlowSummaryOut,
    DisciplineCatalogOut,
    DisciplineCreate,
    DisciplineUpdate,
    FlowCreate,
    FlowDisciplineAreaCreate,
    FlowDisciplineCreate,
    FlowDisciplineUpdate,
    FlowDuplicate,
    FlowFromTemplateCreate,
    FlowOut,
    FlowUpdate,
    InterestAreaCreate,
    InterestAreaOut,
    InterestAreaUpdate,
    PrerequisiteCreate,
)
from app.modules.flows.service import FlowService

router = APIRouter(prefix="/fluxos", tags=["Fluxos curriculares"])
base_flows_router = APIRouter(prefix="/fluxos-base", tags=["Modelos Base"])


def get_flow_service() -> FlowService:
    return FlowService(FlowRepository(supabase))


@router.get("", response_model=list[FlowOut])
def list_flows(current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.list_flows(UUID(current_user.id))


@router.post("", response_model=FlowOut, status_code=status.HTTP_201_CREATED)
def create_flow(payload: FlowCreate, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.create_flow(
        UUID(current_user.id),
        payload.nome,
        payload.ingresso,
        payload.max_creditos_semestre,
        payload.eh_modelo_base,
        payload.creditos_optativas_minimos,
    )


@router.get("/meu-fluxo", response_model=FlowOut)
def get_my_flow(current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.get_my_flow(UUID(current_user.id))


@router.get("/catalogo/disciplinas", response_model=list[DisciplineCatalogOut])
def list_discipline_catalog(current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.list_discipline_catalog(UUID(current_user.id))


@router.post("/catalogo/disciplinas", response_model=DisciplineCatalogOut, status_code=status.HTTP_201_CREATED)
def create_catalog_discipline(payload: DisciplineCreate, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.create_catalog_discipline(UUID(current_user.id), payload.model_dump())


@router.patch("/catalogo/disciplinas/{discipline_id}", response_model=DisciplineCatalogOut)
def update_catalog_discipline(discipline_id: UUID, payload: DisciplineUpdate, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.update_catalog_discipline(UUID(current_user.id), discipline_id, payload.model_dump(exclude_none=True))


@router.delete("/catalogo/disciplinas/{discipline_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_catalog_discipline(discipline_id: UUID, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    service.delete_catalog_discipline(UUID(current_user.id), discipline_id)


@router.get("/catalogo/areas", response_model=list[InterestAreaOut])
def list_interest_areas(current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.list_interest_areas(UUID(current_user.id))


@router.post("/catalogo/areas", response_model=InterestAreaOut, status_code=status.HTTP_201_CREATED)
def create_interest_area(
    payload: InterestAreaCreate,
    current_user=Depends(get_current_user),
    service: FlowService = Depends(get_flow_service),
):
    return service.create_interest_area(UUID(current_user.id), payload.nome)


@router.patch("/catalogo/areas/{area_id}", response_model=InterestAreaOut)
def update_interest_area(
    area_id: UUID,
    payload: InterestAreaUpdate,
    current_user=Depends(get_current_user),
    service: FlowService = Depends(get_flow_service),
):
    return service.update_interest_area(UUID(current_user.id), area_id, payload.nome)


@router.delete("/catalogo/areas/{area_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_interest_area(
    area_id: UUID,
    current_user=Depends(get_current_user),
    service: FlowService = Depends(get_flow_service),
):
    service.delete_interest_area(UUID(current_user.id), area_id)


@router.post("/a-partir-de-modelo/{template_id}", response_model=FlowOut, status_code=status.HTTP_201_CREATED)
def create_flow_from_template(
    template_id: UUID,
    payload: FlowFromTemplateCreate,
    current_user=Depends(get_current_user),
    service: FlowService = Depends(get_flow_service),
):
    return service.create_flow_from_template(UUID(current_user.id), template_id, payload)


@router.post("/{flow_id}/duplicar", response_model=FlowOut, status_code=status.HTTP_201_CREATED)
def duplicate_flow(flow_id: UUID, payload: FlowDuplicate, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.duplicate_flow(UUID(current_user.id), flow_id, payload.nome, payload.ingresso)


@router.delete("/{flow_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_flow(flow_id: UUID, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    service.delete_flow(UUID(current_user.id), flow_id)


@router.get("/{flow_id}", response_model=FlowOut)
def get_flow(flow_id: UUID, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.get_flow(UUID(current_user.id), flow_id)


@router.patch("/{flow_id}", response_model=FlowOut)
def update_flow(flow_id: UUID, payload: FlowUpdate, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.update_flow(UUID(current_user.id), flow_id, payload.model_dump(exclude_none=True))


@router.post("/{flow_id}/disciplinas", response_model=FlowOut, status_code=status.HTTP_201_CREATED)
def add_discipline(flow_id: UUID, payload: FlowDisciplineCreate, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.add_discipline(UUID(current_user.id), flow_id, payload.disciplina_id, payload.semestre, payload.tipo)


@router.patch("/{flow_id}/disciplinas/{flow_discipline_id}", response_model=FlowOut)
def update_discipline(flow_id: UUID, flow_discipline_id: UUID, payload: FlowDisciplineUpdate, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.update_discipline(UUID(current_user.id), flow_id, flow_discipline_id, payload.model_dump(exclude_none=True))


@router.delete("/{flow_id}/disciplinas/{flow_discipline_id}", response_model=FlowOut)
def delete_discipline(flow_id: UUID, flow_discipline_id: UUID, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.delete_discipline(UUID(current_user.id), flow_id, flow_discipline_id)


@router.post("/{flow_id}/disciplinas/{flow_discipline_id}/pre-requisitos", response_model=FlowOut, status_code=status.HTTP_201_CREATED)
def add_prerequisite(flow_id: UUID, flow_discipline_id: UUID, payload: PrerequisiteCreate, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.add_prerequisite(UUID(current_user.id), flow_id, flow_discipline_id, payload.requisito_id)


@router.delete("/{flow_id}/disciplinas/{flow_discipline_id}/pre-requisitos/{prerequisite_id}", response_model=FlowOut)
def delete_prerequisite(flow_id: UUID, flow_discipline_id: UUID, prerequisite_id: UUID, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.delete_prerequisite(UUID(current_user.id), flow_id, flow_discipline_id, prerequisite_id)


@router.post("/{flow_id}/disciplinas/{flow_discipline_id}/areas", response_model=FlowOut, status_code=status.HTTP_201_CREATED)
def add_discipline_area(flow_id: UUID, flow_discipline_id: UUID, payload: FlowDisciplineAreaCreate, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.add_discipline_area(UUID(current_user.id), flow_id, flow_discipline_id, payload.area_id)


@router.delete("/{flow_id}/disciplinas/{flow_discipline_id}/areas/{area_id}", response_model=FlowOut)
def delete_discipline_area(flow_id: UUID, flow_discipline_id: UUID, area_id: UUID, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.delete_discipline_area(UUID(current_user.id), flow_id, flow_discipline_id, area_id)


@router.post("/{flow_id}/publicar", response_model=FlowOut)
def publish_flow(flow_id: UUID, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.publish_flow(UUID(current_user.id), flow_id)


@router.post("/{flow_id}/arquivar", response_model=FlowOut)
def archive_flow(flow_id: UUID, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.archive_flow(UUID(current_user.id), flow_id)


@router.post("/{flow_id}/desarquivar", response_model=FlowOut)
def unarchive_flow(flow_id: UUID, current_user=Depends(get_current_user), service: FlowService = Depends(get_flow_service)):
    return service.unarchive_flow(UUID(current_user.id), flow_id)


@base_flows_router.get("", response_model=list[BaseFlowSummaryOut])
def list_base_flows(
    current_user=Depends(get_current_user),
    service: FlowService = Depends(get_flow_service),
):
    """Lista os modelos base disponíveis para iniciar um novo fluxo curricular (RF02 / US03)."""
    return service.list_base_flows(UUID(current_user.id))


@base_flows_router.get("/{template_id}", response_model=FlowOut)
def get_base_flow(
    template_id: UUID,
    current_user=Depends(get_current_user),
    service: FlowService = Depends(get_flow_service),
):
    """Retorna a estrutura completa (disciplinas, semestres e pré-requisitos) de um modelo base."""
    return service.get_base_flow(UUID(current_user.id), template_id)
