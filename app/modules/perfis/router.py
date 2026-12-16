from uuid import UUID
from fastapi import APIRouter, Depends, Header, HTTPException, status
from supabase import Client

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


def get_current_user(authorization: str = Header(..., description="Bearer <access_token>")):
    """Valida o token JWT do Supabase enviado no header Authorization."""
    if not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Formato de token inválido. Use 'Bearer <token>'.",
        )
    token = authorization.split(" ", 1)[1]
    try:
        user_response = supabase.auth.get_user(token)
        if not user_response or not user_response.user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token inválido ou expirado.",
            )
        return user_response.user
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Não foi possível validar as credenciais.",
        )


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
    """Cadastra um novo Coordenador no Auth e cria seu perfil já aprovado."""
    return service.criar_perfil_coordenador(
        email=payload.email,
        senha=payload.senha,
        nome=payload.nome,
        curso_id=payload.curso_id,
    )


@router.delete("/perfis/{perfil_id}", status_code=status.HTTP_204_NO_CONTENT)
def deletar_perfil(
    perfil_id: UUID,
    current_user=Depends(get_current_user),
    service: PerfilService = Depends(get_perfil_service),
):
    """Exclui o próprio perfil ou, se for coordenador, o de um aluno do seu curso."""
    service.deletar_perfil(
        solicitante_id=UUID(current_user.id),
        perfil_id=perfil_id,
    )
