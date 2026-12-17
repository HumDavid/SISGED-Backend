from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.auth import get_current_user
from app.core.database import supabase
from app.modules.courses.repository import CursoRepository
from app.modules.courses.schemas import CursoCreate, CursoOut
from app.modules.courses.service import CursoService
from app.modules.flows.repository import FlowRepository
from app.modules.flows.schemas import FlowSummaryOut
from app.modules.flows.service import FlowService
from app.modules.perfis.repository import PerfilRepository

router = APIRouter(prefix="/cursos", tags=["Cursos"])


def get_curso_service() -> CursoService:
    repository = CursoRepository(supabase)
    return CursoService(repository)


def get_perfil_repo() -> PerfilRepository:
    return PerfilRepository(supabase)


def _require_approved_coordinator(current_user, perfil_repo: PerfilRepository) -> dict:
    perfil = perfil_repo.buscar_por_id(UUID(current_user.id))
    if not perfil:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Usuário autenticado não possui perfil.",
        )
    if perfil.get("papel") != "COORDENADOR":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Apenas coordenadores podem gerenciar cursos.",
        )
    if not perfil.get("aprovado"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="O cadastro do coordenador ainda não foi aprovado.",
        )
    return perfil


@router.get("", response_model=list[CursoOut])
def listar_cursos(
    nome: Optional[str] = None,
    service: CursoService = Depends(get_curso_service),
):
    """Lista todos os cursos ou filtra por nome (?nome=Computação)."""
    return service.listar_cursos(nome=nome)


@router.get("/meu-curso", response_model=CursoOut)
def obter_meu_curso(
    current_user=Depends(get_current_user),
    service: CursoService = Depends(get_curso_service),
    perfil_repo: PerfilRepository = Depends(get_perfil_repo),
):
    """Retorna o curso vinculado ao perfil do usuário autenticado."""
    perfil = perfil_repo.buscar_por_id(UUID(current_user.id))

    if not perfil or not perfil.get("curso_id"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Perfil ou curso vinculado não encontrado para este usuário.",
        )

    return service.listar_cursos(id=UUID(perfil["curso_id"]))


@router.get("/{id}/fluxos", response_model=list[FlowSummaryOut])
def listar_fluxos_publicados_do_curso(
    id: UUID,
    service: CursoService = Depends(get_curso_service),
):
    """Lista os fluxos publicados (não modelos base) de um curso para o cadastro do aluno."""
    service.listar_cursos(id=id)
    flow_service = FlowService(FlowRepository(supabase))
    return flow_service.list_published_flows(id)


@router.get("/{id}", response_model=CursoOut)
def buscar_curso_por_id(
    id: UUID,
    service: CursoService = Depends(get_curso_service),
):
    """Busca um curso específico pelo seu UUID."""
    return service.listar_cursos(id=id)


@router.post("", response_model=CursoOut, status_code=status.HTTP_201_CREATED)
def cadastrar_curso(
    payload: CursoCreate,
    current_user=Depends(get_current_user),
    service: CursoService = Depends(get_curso_service),
    perfil_repo: PerfilRepository = Depends(get_perfil_repo),
):
    """Cadastra um novo curso no sistema (restrito a coordenadores autenticados)."""
    _require_approved_coordinator(current_user, perfil_repo)
    return service.cadastrar_curso(nome=payload.nome, codigo=payload.codigo)


@router.delete("/{id}", status_code=status.HTTP_204_NO_CONTENT)
def deletar_curso(
    id: UUID,
    current_user=Depends(get_current_user),
    service: CursoService = Depends(get_curso_service),
    perfil_repo: PerfilRepository = Depends(get_perfil_repo),
):
    """Remove o curso gerenciado pelo coordenador autenticado (se não possuir vínculos ativos)."""
    perfil = _require_approved_coordinator(current_user, perfil_repo)
    if str(perfil.get("curso_id")) != str(id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Você só pode remover o curso vinculado à sua coordenação.",
        )
    service.deletar_curso(id=id)
