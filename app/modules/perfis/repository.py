from typing import Optional
from uuid import UUID

from fastapi import HTTPException, status
from supabase import Client

from app.core.repository import BaseRepository
from app.modules.courses.repository import CursoRepository


class PerfilRepository(BaseRepository):
    def __init__(self, db: Client):
        super().__init__(db)
        self.table = db.table("perfis")
        self.cursos = CursoRepository(db)

    def buscar_por_id(self, perfil_id: UUID) -> Optional[dict]:
        return self.get_profile(perfil_id)

    def curso_existe(self, curso_id: UUID) -> bool:
        return self.cursos.buscar_por_id(curso_id) is not None

    def buscar_curso_por_codigo(self, codigo: str) -> Optional[dict]:
        return self.cursos.buscar_por_codigo(codigo)

    def criar_curso(self, nome: str, codigo: str) -> dict:
        return self.cursos.criar(nome=nome, codigo=codigo)

    def deletar_curso(self, curso_id: UUID) -> None:
        self.cursos.deletar(curso_id)

    def buscar_fluxo(self, fluxo_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("fluxos")
            .select("id, curso_id, status, eh_modelo_base")
            .eq("id", str(fluxo_id))
            .limit(1),
            "Erro ao consultar fluxo no banco",
        )
        return self._first(response)

    def aprovar_primeiro_coordenador(self, perfil_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.rpc("aprovar_primeiro_coordenador", {"p_perfil_id": str(perfil_id)}),
            "Erro ao verificar a coordenação do curso",
        )
        return self._first(response)

    def listar_coordenadores_pendentes(self, curso_id: UUID) -> list[dict]:
        response = self._execute(
            self.table.select("*")
            .eq("curso_id", str(curso_id))
            .eq("papel", "COORDENADOR")
            .eq("aprovado", False)
            .order("criado_em"),
            "Erro ao listar solicitações de coordenação pendentes",
        )
        return self._many(response)

    def aprovar_perfil(self, perfil_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.table.update({"aprovado": True}).eq("id", str(perfil_id)).select("*"),
            "Erro ao aprovar perfil",
        )
        return self._first(response)

    def deletar_usuario(self, perfil_id: UUID) -> None:
        # A FK perfis.id -> auth.users usa ON DELETE CASCADE. Uma falha no Auth
        # não deve apagar primeiro o progresso e as matrículas do usuário.
        self.db.auth.admin.delete_user(str(perfil_id))

    def criar_usuario_auth(
        self,
        email: str,
        senha: str,
        nome: str,
        papel: str,
        curso_id: UUID,
        fluxo_id: Optional[UUID] = None,
    ) -> dict:
        metadata = {
            "nome": nome,
            "papel": papel,
            "curso_id": str(curso_id),
            "fluxo_id": str(fluxo_id) if fluxo_id else "",
        }

        auth_response = self.db.auth.admin.create_user(
            {
                "email": email,
                "password": senha,
                "email_confirm": True,
                "user_metadata": metadata,
            }
        )

        user_id = auth_response.user.id
        perfil_criado = self.buscar_por_id(UUID(user_id))
        if not perfil_criado:
            self.db.auth.admin.delete_user(str(user_id))
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="A conta foi criada no Auth, mas o perfil não foi gerado. Verifique o trigger handle_new_user no Supabase.",
            )

        perfil_criado["email"] = auth_response.user.email
        return perfil_criado
