from typing import Optional
from uuid import UUID
from fastapi import HTTPException, status
from postgrest.exceptions import APIError
from supabase import Client


class PerfilRepository:
    def __init__(self, db: Client):
        self.db = db
        self.table = db.table("perfis")

    def buscar_por_id(self, perfil_id: UUID) -> Optional[dict]:
        try:
            response = (
                self.table.select("*")
                .eq("id", str(perfil_id))
                .limit(1)
                .execute()
            )
            return response.data[0] if response and response.data else None
        except APIError as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Erro ao consultar perfil no banco: {exc.message}",
            )

    def curso_existe(self, curso_id: UUID) -> bool:
        try:
            response = (
                self.db.table("cursos")
                .select("id")
                .eq("id", str(curso_id))
                .limit(1)
                .execute()
            )
            return bool(response and response.data)
        except APIError as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Erro ao consultar curso no banco: {exc.message}",
            )

    def buscar_fluxo(self, fluxo_id: UUID) -> Optional[dict]:
        try:
            response = (
                self.db.table("fluxos")
                .select("id, curso_id, status, eh_modelo_base")
                .eq("id", str(fluxo_id))
                .limit(1)
                .execute()
            )
            return response.data[0] if response and response.data else None
        except APIError as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Erro ao consultar fluxo no banco: {exc.message}",
            )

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
        if perfil_criado:
            perfil_criado["email"] = auth_response.user.email
        return perfil_criado