from uuid import UUID
from fastapi import HTTPException, status
from supabase_auth.errors import AuthApiError

from app.modules.perfis.repository import PerfilRepository
from app.modules.perfis.schemas import PerfilResponse


class PerfilService:
    def __init__(self, repository: PerfilRepository):
        self.repository = repository

    def visualizar_perfil(self, id: UUID, email: str | None = None) -> PerfilResponse:
        perfil = self.repository.buscar_por_id(id)
        if not perfil:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Perfil não encontrado.",
            )
        if email:
            perfil["email"] = email
        return PerfilResponse(**perfil)

    def criar_perfil_aluno(
        self,
        email: str,
        senha: str,
        nome: str,
        curso_id: UUID,
        fluxo_id: UUID,
    ) -> PerfilResponse:
        # 1. Valida se o curso existe
        if not self.repository.curso_existe(curso_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Curso informado não encontrado.",
            )

        # 2. Valida se o fluxo existe e pertence ao curso selecionado
        fluxo = self.repository.buscar_fluxo(fluxo_id)
        if not fluxo:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Fluxo curricular informado não encontrado.",
            )
        if fluxo["curso_id"] != str(curso_id):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="O fluxo selecionado não pertence ao curso informado.",
            )

        # 3. Cria no Auth (e via trigger em public.perfis)
        try:
            perfil = self.repository.criar_usuario_auth(
                email=email,
                senha=senha,
                nome=nome,
                papel="ALUNO",
                curso_id=curso_id,
                fluxo_id=fluxo_id,
            )
            return PerfilResponse(**perfil)
        except AuthApiError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Erro ao criar usuário de autenticação: {exc.message}",
            )

    def criar_perfil_coordenador(
        self,
        email: str,
        senha: str,
        nome: str,
        curso_id: UUID,
    ) -> PerfilResponse:
        # 1. Valida se o curso existe
        if not self.repository.curso_existe(curso_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Curso informado não encontrado.",
            )

        # 2. Cria no Auth (fluxo_id=None; trigger define aprovado=False)
        try:
            perfil = self.repository.criar_usuario_auth(
                email=email,
                senha=senha,
                nome=nome,
                papel="COORDENADOR",
                curso_id=curso_id,
                fluxo_id=None,
            )
            return PerfilResponse(**perfil)
        except AuthApiError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Erro ao criar usuário de autenticação: {exc.message}",
            )