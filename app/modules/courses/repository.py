from typing import Optional
from uuid import UUID

from supabase import Client

from app.core.repository import BaseRepository


class CursoRepository(BaseRepository):
    def __init__(self, db: Client):
        super().__init__(db)
        self.table = db.table("cursos")

    def listar_todos(self) -> list[dict]:
        response = self._execute(
            self.table.select("*").order("nome"),
            "Erro ao listar cursos",
        )
        return self._many(response)

    def buscar_por_id(self, curso_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.table.select("*").eq("id", str(curso_id)).limit(1),
            "Erro ao buscar curso",
        )
        return self._first(response)

    def buscar_por_codigo(self, codigo: str) -> Optional[dict]:
        response = self._execute(
            self.table.select("*").eq("codigo", codigo.strip().upper()).limit(1),
            "Erro ao verificar código do curso",
        )
        return self._first(response)

    def buscar_por_nome(self, nome: str) -> list[dict]:
        response = self._execute(
            self.table.select("*").ilike("nome", f"%{nome}%").order("nome"),
            "Erro ao buscar cursos por nome",
        )
        return self._many(response)

    def criar(self, nome: str, codigo: str) -> dict:
        codigo_norm = codigo.strip().upper()
        response = self._execute(
            self.table.insert({"nome": nome.strip(), "codigo": codigo_norm}),
            "Erro ao cadastrar curso",
            unique_detail=f"Já existe um curso cadastrado com o código '{codigo_norm}'.",
        )
        return self._first(response)  # type: ignore[return-value]

    def deletar(self, curso_id: UUID) -> None:
        self._execute(
            self.table.delete().eq("id", str(curso_id)),
            "Erro ao deletar curso",
            fk_detail="Não é possível deletar este curso pois existem fluxos, disciplinas ou usuários vinculados a ele.",
        )
