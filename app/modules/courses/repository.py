from typing import Optional
from uuid import UUID
from fastapi import HTTPException, status
from postgrest.exceptions import APIError
from supabase import Client


class CursoRepository:
    def __init__(self, db: Client):
        self.db = db
        self.table = db.table("cursos")

    def listar_todos(self) -> list[dict]:
        try:
            response = self.table.select("*").order("nome").execute()
            return response.data if response and response.data else []
        except APIError as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Erro ao listar cursos: {exc.message}",
            )

    def buscar_por_id(self, curso_id: UUID) -> Optional[dict]:
        try:
            response = (
                self.table.select("*")
                .eq("id", str(curso_id))
                .limit(1)
                .execute()
            )
            return response.data[0] if response and response.data else None
        except APIError as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Erro ao buscar curso: {exc.message}",
            )

    def buscar_por_codigo(self, codigo: str) -> Optional[dict]:
        try:
            response = (
                self.table.select("*")
                .ilike("codigo", codigo)
                .limit(1)
                .execute()
            )
            return response.data[0] if response and response.data else None
        except APIError as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Erro ao verificar código do curso: {exc.message}",
            )

    def buscar_por_nome(self, nome: str) -> list[dict]:
        try:
            response = (
                self.table.select("*")
                .ilike("nome", f"%{nome}%")
                .order("nome")
                .execute()
            )
            return response.data if response and response.data else []
        except APIError as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Erro ao buscar cursos por nome: {exc.message}",
            )

    def criar(self, nome: str, codigo: str) -> dict:
        try:
            response = (
                self.table.insert({"nome": nome, "codigo": codigo.upper()})
                .execute()
            )
            return response.data[0]
        except APIError as exc:
            # Código 23505 = violação de unique constraint (cursos_codigo_key)
            if exc.code == "23505":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Já existe um curso cadastrado com esse código.",
                )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Erro ao cadastrar curso: {exc.message}",
            )

    def deletar(self, curso_id: UUID) -> None:
        try:
            self.table.delete().eq("id", str(curso_id)).execute()
        except APIError as exc:
            # Código 23503 = foreign key violation (on delete restrict)
            if exc.code == "23503":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Não é possível deletar este curso pois existem fluxos, disciplinas ou usuários vinculados a ele.",
                )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Erro ao deletar curso: {exc.message}",
            )