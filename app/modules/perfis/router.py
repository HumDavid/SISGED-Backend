from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.core.auth import get_current_user
from app.core.database import supabase
from app.modules.perfis.repository import PerfilRepository
from app.modules.perfis.schemas import (
    CriarPerfilAlunoRequest,
    CriarPerfilCoordenadorRequest,
    PerfilResponse,
)
from app.modules.perfis.service import PerfilService

router = APIRouter(tags=["Perfis"])


def get_perfil_service() -> PerfilService:
    repository = PerfilRepository(supabase)
    return PerfilService(repository)


@router.get("/me", response_model=PerfilResponse)
def obter_meu_perfil(
    current_user=Depends(get_current_user),
    service: PerfilService = Depends(get_perfil_service),
):
    """Retorna os dados do perfil do usuário autenticado."""
    return service.visualizar_perfil(
        id=UUID(current_user.id),
        email=current_user.email,
    )


@router.post(
    "/perfis/aluno",
    response_model=PerfilResponse,
    status_code=status.HTTP_201_CREATED,
)
def cadastrar_aluno(
    payload: CriarPerfilAlunoRequest,
    service: PerfilService = Depends(get_perfil_service),
):
    """Cadastra um novo Aluno no Auth e cria seu perfil vinculado ao curso e fluxo."""
    return service.criar_perfil_aluno(
        email=payload.email,
        senha=payload.senha,
        nome=payload.nome,
        curso_id=payload.curso_id,
        fluxo_id=payload.fluxo_id,
    )


@router.post(
    "/perfis/coordenador",
    response_model=PerfilResponse,
    status_code=status.HTTP_201_CREATED,
)
def cadastrar_coordenador(
    payload: CriarPerfilCoordenadorRequest,
    service: PerfilService = Depends(get_perfil_service),
):
    """
    Cadastra um novo Coordenador em um curso existente.
    Fica aprovado automaticamente só se o curso ainda não tiver coordenador aprovado; caso contrário
    fica pendente até um coordenador do curso aprová-lo. Cursos novos são criados em `POST /admin/cursos`.
    """
    return service.criar_perfil_coordenador(
        email=payload.email,
        senha=payload.senha,
        nome=payload.nome,
        curso_id=payload.curso_id,
    )


@router.get(
    "/perfis/coordenadores/pendentes",
    response_model=list[PerfilResponse],
)
def listar_coordenadores_pendentes(
    current_user=Depends(get_current_user),
    service: PerfilService = Depends(get_perfil_service),
):
    """Lista cadastros de coordenadores aguardando aprovação no curso do coordenador autenticado."""
    return service.listar_coordenadores_pendentes(UUID(current_user.id))


@router.patch(
    "/perfis/coordenadores/{perfil_id}/aprovar",
    response_model=PerfilResponse,
)
def aprovar_coordenador_pendente(
    perfil_id: UUID,
    current_user=Depends(get_current_user),
    service: PerfilService = Depends(get_perfil_service),
):
    """Aprova um cadastro pendente de coordenador vinculado ao mesmo curso."""
    return service.aprovar_coordenador(
        solicitante_id=UUID(current_user.id),
        perfil_id=perfil_id,
    )


@router.delete("/perfis/{perfil_id}", status_code=status.HTTP_204_NO_CONTENT)
def deletar_perfil(
    perfil_id: UUID,
    current_user=Depends(get_current_user),
    service: PerfilService = Depends(get_perfil_service),
):
    """Exclui o próprio perfil ou, se for coordenador aprovado, um aluno ou solicitação pendente do seu curso."""
    service.deletar_perfil(
        solicitante_id=UUID(current_user.id),
        perfil_id=perfil_id,
    )
