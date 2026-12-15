from uuid import UUID
from fastapi import HTTPException, status
from postgrest.exceptions import APIError
from supabase_auth.errors import AuthApiError, AuthError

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
        if fluxo.get("status") != "PUBLICADO":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="O aluno só pode ser vinculado a um fluxo publicado.",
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

        # 2. Cria no Auth (o trigger cria o perfil em public.perfis)
        try:
            perfil = self.repository.criar_usuario_auth(
                email=email,
                senha=senha,
                nome=nome,
                papel="COORDENADOR",
                curso_id=curso_id,
                fluxo_id=None,
            )
        except AuthApiError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Erro ao criar usuário de autenticação: {exc.message}",
            )

        # 3. Coordenador é sempre aprovado. Se falhar, desfaz o cadastro.
        user_id = UUID(perfil["id"])
        try:
            aprovado = self.repository.aprovar_perfil(user_id)
        except APIError:
            aprovado = None
        if not aprovado:
            self.repository.deletar_usuario(user_id)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Não foi possível aprovar o coordenador. O cadastro foi desfeito.",
            )
        return PerfilResponse(**{**aprovado, "email": perfil["email"]})

    def deletar_perfil(self, solicitante_id: UUID, perfil_id: UUID) -> None:
        solicitante = self.repository.buscar_por_id(solicitante_id)
        if not solicitante:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Usuário autenticado não possui perfil.",
            )

        alvo = self.repository.buscar_por_id(perfil_id)
        if not alvo:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Perfil não encontrado.",
            )

        # Cada um pode excluir a si mesmo; coordenador exclui alunos do próprio curso.
        eh_o_proprio = solicitante_id == perfil_id
        eh_coordenador_do_aluno = (
            solicitante["papel"] == "COORDENADOR"
            and solicitante["aprovado"]
            and alvo["papel"] == "ALUNO"
            and alvo["curso_id"] == solicitante["curso_id"]
        )
        if not (eh_o_proprio or eh_coordenador_do_aluno):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Você não possui permissão para excluir este perfil.",
            )

        try:
            self.repository.deletar_usuario(perfil_id)
        except (AuthError, APIError):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Não foi possível excluir o perfil. Verifique se há registros vinculados a ele.",
            )
