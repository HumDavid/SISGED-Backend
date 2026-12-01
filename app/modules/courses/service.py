from typing import Optional
from uuid import UUID
from fastapi import HTTPException, status

from app.modules.courses.repository import CursoRepository
from app.modules.courses.schemas import CursoOut


class CursoService:
    def __init__(self, repository: CursoRepository):
        self.repository = repository

    def listar_cursos(
        self, id: Optional[UUID] = None, nome: Optional[str] = None
    ) -> list[CursoOut] | CursoOut:
        if id is not None:
            curso = self.repository.buscar_por_id(id)
            if not curso:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Curso não encontrado.",
                )
            return CursoOut(**curso)

        if nome:
            cursos = self.repository.buscar_por_nome(nome)
            return [CursoOut(**c) for c in cursos]

        cursos = self.repository.listar_todos()
        return [CursoOut(**c) for c in cursos]

    def cadastrar_curso(self, nome: str, codigo: str) -> CursoOut:
        if self.repository.buscar_por_codigo(codigo):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Já existe um curso cadastrado com o código '{codigo.upper()}'.",
            )

        curso_criado = self.repository.criar(nome=nome, codigo=codigo)
        return CursoOut(**curso_criado)

    def deletar_curso(self, id: UUID) -> None:
        curso = self.repository.buscar_por_id(id)
        if not curso:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Curso não encontrado.",
            )
        self.repository.deletar(id)