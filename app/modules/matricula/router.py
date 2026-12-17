from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.core.auth import get_current_user
from app.core.database import supabase
from app.modules.matricula.repository import EnrollmentRepository
from app.modules.matricula.schemas import (
    EnrollmentItemCreate,
    EnrollmentModeStatusOut,
    EnrollmentOut,
    EnrollmentPeriodCreate,
    EnrollmentPeriodOut,
    EnrollmentPeriodUpdate,
    EnrollmentRecommendationOut,
    EnrollmentSnapshot,
    OfferCreate,
    OfferOut,
    OfferUpdate,
    PeriodEnrollmentSummaryOut,
)
from app.modules.matricula.service import EnrollmentService

router = APIRouter(prefix="/matriculas", tags=["Matrículas"])


def get_enrollment_service() -> EnrollmentService:
    repository = EnrollmentRepository(supabase)
    return EnrollmentService(repository)


@router.get("/verificar-modo-matricula", response_model=EnrollmentModeStatusOut)
def verify_enrollment_mode(
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    return service.verify_enrollment_mode(UUID(current_user.id))


@router.post("/periodos/{flow_id}", response_model=EnrollmentPeriodOut, status_code=status.HTTP_201_CREATED)
def create_period(
    flow_id: UUID,
    payload: EnrollmentPeriodCreate,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    return service.create_period(UUID(current_user.id), flow_id, payload.semestre_letivo, payload.data_inicio, payload.data_fim)


@router.get("/periodos", response_model=list[EnrollmentPeriodOut])
def list_periods(
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    return service.list_periods(UUID(current_user.id))


@router.patch("/periodos/{period_id}", response_model=EnrollmentPeriodOut)
def update_period(
    period_id: UUID,
    payload: EnrollmentPeriodUpdate,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    return service.update_period(UUID(current_user.id), period_id, payload.model_dump(exclude_unset=True))


@router.get("/periodos/{period_id}/resumo", response_model=PeriodEnrollmentSummaryOut)
def get_period_summary(
    period_id: UUID,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    return service.get_period_summary(UUID(current_user.id), period_id)


@router.patch("/periodos/{period_id}/iniciar", response_model=EnrollmentPeriodOut)
def start_period(
    period_id: UUID,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    return service.set_period_started(UUID(current_user.id), period_id, True)


@router.patch("/periodos/{period_id}/desagendar", response_model=EnrollmentPeriodOut)
def unschedule_period(
    period_id: UUID,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    return service.unschedule_period(UUID(current_user.id), period_id)


@router.patch("/periodos/{period_id}/finalizar", response_model=EnrollmentPeriodOut)
def finish_period(
    period_id: UUID,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    return service.set_period_started(UUID(current_user.id), period_id, False)


@router.post("/periodos/{period_id}/ofertas", response_model=OfferOut, status_code=status.HTTP_201_CREATED)
def create_offer(
    period_id: UUID,
    payload: OfferCreate,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    schedules = [item.model_dump() for item in payload.horarios]
    return service.create_offer(UUID(current_user.id), period_id, payload.fluxo_disciplina_id, schedules)


@router.get("/periodos/{period_id}/ofertas", response_model=list[OfferOut])
def list_offers(
    period_id: UUID,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    return service.list_offers(UUID(current_user.id), period_id)


@router.patch("/ofertas/{offer_id}", response_model=OfferOut)
def update_offer(
    offer_id: UUID,
    payload: OfferUpdate,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    schedules = [item.model_dump() for item in payload.horarios]
    return service.update_offer(UUID(current_user.id), offer_id, schedules)


@router.delete("/ofertas/{offer_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_offer(
    offer_id: UUID,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    service.delete_offer(UUID(current_user.id), offer_id)


@router.get("/periodos/{period_id}/recomendacao", response_model=EnrollmentRecommendationOut)
def recommend_enrollment(
    period_id: UUID,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    return service.recommend_enrollment(UUID(current_user.id), period_id)


@router.post("/periodos/{period_id}/aplicar-recomendacao", response_model=EnrollmentOut)
def apply_recommendation(
    period_id: UUID,
    payload: EnrollmentSnapshot | None = None,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    return service.apply_recommendation(UUID(current_user.id), period_id, payload.ofertas_esperadas if payload else None)


@router.post("/periodos/{period_id}/iniciar-matricula", response_model=EnrollmentOut)
def start_student_enrollment(
    period_id: UUID,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    return service.get_or_create_draft(UUID(current_user.id), period_id)


@router.get("/periodos/{period_id}/minha-matricula", response_model=EnrollmentOut)
def get_my_enrollment(
    period_id: UUID,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    return service.get_my_enrollment(UUID(current_user.id), period_id)


@router.post("/periodos/{period_id}/itens", response_model=EnrollmentOut)
def add_offer_to_enrollment(
    period_id: UUID,
    payload: EnrollmentItemCreate,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    return service.add_offer(UUID(current_user.id), period_id, payload.oferta_id)


@router.delete("/periodos/{period_id}/itens/{offer_id}", response_model=EnrollmentOut)
def remove_offer_from_enrollment(
    period_id: UUID,
    offer_id: UUID,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    return service.remove_offer(UUID(current_user.id), period_id, offer_id)


@router.post("/periodos/{period_id}/enviar", response_model=EnrollmentOut)
def submit_enrollment(
    period_id: UUID,
    payload: EnrollmentSnapshot | None = None,
    current_user=Depends(get_current_user),
    service: EnrollmentService = Depends(get_enrollment_service),
):
    return service.submit_enrollment(UUID(current_user.id), period_id, payload.ofertas_esperadas if payload else None)
