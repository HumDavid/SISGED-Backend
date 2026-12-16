from typing import Optional
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, status

from app.core.database import supabase
from app.modules.courses.repository import CursoRepository
from app.modules.courses.schemas import CursoCreate, CursoOut
from app.modules.courses.service import CursoService
from app.modules.perfis.repository import PerfilRepository
from app.modules.perfis.router import get_current_user
from app.modules.flows.repository import FlowRepository
from app.modules.flows.schemas import FlowSummaryOut
from app.modules.flows.service import FlowService

router = APIRouter(prefix="/cursos", tags=["Cursos"])


def get_curso_service() -> CursoService:
    repository = CursoRepository(supabase)
    return CursoService(repository)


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
):
    """Retorna o curso vinculado ao perfil do usuário autenticado."""
    perfil_repo = PerfilRepository(supabase)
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
    """Lista os fluxos publicados de um curso, sem exigir autenticação (cadastro do aluno)."""
    # Validar o curso evita retornar uma lista vazia para um identificador inexistente.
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
    service: CursoService = Depends(get_curso_service),
):
    """Cadastra um novo curso no sistema."""
    return service.cadastrar_curso(nome=payload.nome, codigo=payload.codigo)


@router.delete("/{id}", status_code=status.HTTP_204_NO_CONTENT)
def deletar_curso(
    id: UUID,
    service: CursoService = Depends(get_curso_service),
):
    """Remove um curso pelo seu UUID (caso não possua vínculos ativos)."""
    service.deletar_curso(id=id)