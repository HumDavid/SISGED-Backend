from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.core.auth import get_current_user
from app.core.database import supabase
from app.modules.progresso.repository import ProgressoRepository
from app.modules.progresso.schemas import (
    ProgressoItemOut,
    ProgressoLoteIn,
    ProgressoLoteOut,
    ProgressoMutationOut,
    ProgressoResumoOut,
    ProgressoUpdateIn,
)
from app.modules.progresso.service import ProgressoService

router = APIRouter(prefix="/progresso", tags=["Progresso do Aluno"])


def get_progresso_service() -> ProgressoService:
    return ProgressoService(ProgressoRepository(supabase))


@router.get("", response_model=list[ProgressoItemOut])
def list_progress(
    current_user=Depends(get_current_user),
    service: ProgressoService = Depends(get_progresso_service),
):
    """Lista todas as disciplinas marcadas (CURSANDO ou CONCLUIDA) pelo aluno autenticado."""
    return service.list_progress(UUID(current_user.id))


@router.get("/resumo", response_model=ProgressoResumoOut)
def get_progress_summary(
    current_user=Depends(get_current_user),
    service: ProgressoService = Depends(get_progresso_service),
):
    """Retorna contagens e percentuais de conclusão do curso (disciplinas e créditos)."""
    return service.get_summary(UUID(current_user.id))


@router.put("/lote", response_model=ProgressoLoteOut)
def update_progress_batch(
    payload: ProgressoLoteIn,
    current_user=Depends(get_current_user),
    service: ProgressoService = Depends(get_progresso_service),
):
    """Atualiza o status de múltiplas disciplinas de uma vez (ex.: concluir um semestre inteiro)."""
    return service.update_batch(UUID(current_user.id), payload.itens, cascata=payload.cascata)


@router.put("/{fluxo_disciplina_id}", response_model=ProgressoMutationOut)
def set_discipline_progress(
    fluxo_disciplina_id: UUID,
    payload: ProgressoUpdateIn,
    current_user=Depends(get_current_user),
    service: ProgressoService = Depends(get_progresso_service),
):
    """Marca uma disciplina como CURSANDO ou CONCLUIDA, validando pré-requisitos e dependentes."""
    return service.set_status(
        UUID(current_user.id),
        fluxo_disciplina_id,
        payload.status,
        cascata=payload.cascata,
    )


@router.delete("/{fluxo_disciplina_id}", response_model=ProgressoMutationOut)
def clear_discipline_progress(
    fluxo_disciplina_id: UUID,
    cascata: bool = Query(default=False, description="Se true, reverte também disciplinas dependentes marcadas."),
    current_user=Depends(get_current_user),
    service: ProgressoService = Depends(get_progresso_service),
):
    """Retorna uma disciplina para PENDENTE (remove registro em progresso_aluno)."""
    return service.clear_status(UUID(current_user.id), fluxo_disciplina_id, cascata=cascata)
