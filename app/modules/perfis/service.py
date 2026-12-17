from uuid import UUID

from fastapi import HTTPException, status
from postgrest.exceptions import APIError
from supabase_auth.errors import AuthApiError, AuthError

from app.modules.perfis.repository import PerfilRepository
from app.modules.perfis.schemas import NovoCursoInput, PerfilResponse


class PerfilService:
    def __init__(self, repository: PerfilRepository):
        self.repository = repository

    def _require_approved_coordinator(self, user_id: UUID) -> dict:
        perfil = self.repository.buscar_por_id(user_id)
        if not perfil:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Usuário autenticado não possui perfil.",
            )
        if perfil.get("papel") != "COORDENADOR":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Apenas coordenadores podem realizar esta operação.",
            )
        if not perfil.get("aprovado"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="O cadastro do coordenador ainda não foi aprovado.",
            )
        return perfil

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
        if not self.repository.curso_existe(curso_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Curso informado não encontrado.",
            )

        fluxo = self.repository.buscar_fluxo(fluxo_id)
        if not fluxo:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Fluxo curricular informado não encontrado.",
            )
        if str(fluxo["curso_id"]) != str(curso_id):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="O fluxo selecionado não pertence ao curso informado.",
            )
        if fluxo.get("eh_modelo_base"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="O aluno não pode ser vinculado a um fluxo marcado como modelo base.",
            )
        if fluxo.get("status") != "PUBLICADO":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="O aluno só pode ser vinculado a um fluxo publicado.",
            )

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
        curso_id: UUID | None = None,
        novo_curso: NovoCursoInput | None = None,
    ) -> PerfilResponse:
        curso_criado_id: UUID | None = None
        deve_auto_aprovar = False

        if novo_curso is not None:
            if self.repository.buscar_curso_por_codigo(novo_curso.codigo):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Já existe um curso cadastrado com o código '{novo_curso.codigo.upper()}'.",
                )
            curso_criado = self.repository.criar_curso(
                nome=novo_curso.nome,
                codigo=novo_curso.codigo,
            )
            curso_criado_id = UUID(str(curso_criado["id"]))
            target_curso_id = curso_criado_id
            deve_auto_aprovar = True
        else:
            if curso_id is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Informe um curso existente ou os dados do novo curso.",
                )
            if not self.repository.curso_existe(curso_id):
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Curso informado não encontrado.",
                )
            target_curso_id = curso_id
            # Só auto-aprova em curso existente quando ainda não há nenhum coordenador aprovado no curso.
            deve_auto_aprovar = not self.repository.curso_tem_coordenador_aprovado(target_curso_id)

        def _rollback_curso() -> None:
            if curso_criado_id is not None:
                try:
                    self.repository.deletar_curso(curso_criado_id)
                except Exception:
                    pass

        try:
            perfil = self.repository.criar_usuario_auth(
                email=email,
                senha=senha,
                nome=nome,
                papel="COORDENADOR",
                curso_id=target_curso_id,
                fluxo_id=None,
            )
        except AuthApiError as exc:
            _rollback_curso()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Erro ao criar usuário de autenticação: {exc.message}",
            )
        except Exception:
            _rollback_curso()
            raise

        user_id = UUID(str(perfil["id"]))

        if not deve_auto_aprovar:
            # Garante que o novo coordenador permaneça pendente até aprovação pelo coordenador atual.
            if perfil.get("aprovado"):
                atualizado = self.repository.definir_aprovacao_perfil(user_id, False)
                if atualizado:
                    perfil = {**atualizado, "email": perfil.get("email")}
                else:
                    perfil["aprovado"] = False
            return PerfilResponse(**perfil)

        try:
            aprovado = self.repository.aprovar_perfil(user_id)
        except (APIError, HTTPException):
            aprovado = None

        if not aprovado:
            try:
                self.repository.deletar_usuario(user_id)
            except Exception:
                pass
            _rollback_curso()
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Não foi possível aprovar o coordenador. O cadastro foi desfeito.",
            )

        return PerfilResponse(**{**aprovado, "email": perfil.get("email")})

    def listar_coordenadores_pendentes(self, solicitante_id: UUID) -> list[PerfilResponse]:
        solicitante = self._require_approved_coordinator(solicitante_id)
        pendentes = self.repository.listar_coordenadores_pendentes(UUID(str(solicitante["curso_id"])))
        return [PerfilResponse(**row) for row in pendentes]

    def aprovar_coordenador(self, solicitante_id: UUID, perfil_id: UUID) -> PerfilResponse:
        solicitante = self._require_approved_coordinator(solicitante_id)
        alvo = self.repository.buscar_por_id(perfil_id)
        if not alvo:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Perfil não encontrado.",
            )
        if alvo.get("papel") != "COORDENADOR":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Somente perfis de coordenador podem ser aprovados neste endpoint.",
            )
        if str(alvo.get("curso_id")) != str(solicitante.get("curso_id")):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Você só pode aprovar coordenadores vinculados ao seu próprio curso.",
            )
        if alvo.get("aprovado"):
            return PerfilResponse(**alvo)

        aprovado = self.repository.aprovar_perfil(perfil_id)
        if not aprovado:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Perfil não encontrado.",
            )
        return PerfilResponse(**aprovado)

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

        eh_o_proprio = solicitante_id == perfil_id
        mesmo_curso_coord_aprovado = (
            solicitante["papel"] == "COORDENADOR"
            and bool(solicitante["aprovado"])
            and str(alvo["curso_id"]) == str(solicitante["curso_id"])
        )
        pode_gerenciar_alvo = mesmo_curso_coord_aprovado and (
            alvo["papel"] == "ALUNO"
            or (alvo["papel"] == "COORDENADOR" and not alvo.get("aprovado"))
        )

        if not (eh_o_proprio or pode_gerenciar_alvo):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Você não possui permissão para excluir este perfil.",
            )

        try:
            self.repository.deletar_usuario(perfil_id)
        except HTTPException:
            raise
        except (AuthError, APIError):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Não foi possível excluir o perfil. Verifique se há registros vinculados a ele.",
            )
