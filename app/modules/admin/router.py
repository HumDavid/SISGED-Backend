from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.core.admin import require_admin
from app.core.database import supabase
from app.modules.admin.schemas import AdminCursoCreate, AdminCursoOut
from app.modules.admin.service import AdminService
from app.modules.courses.repository import CursoRepository
from app.modules.courses.service import CursoService
from app.modules.perfis.repository import PerfilRepository
from app.modules.perfis.service import PerfilService

router = APIRouter(prefix="/admin", tags=["Administração"], dependencies=[Depends(require_admin)])


def get_cursos_service() -> CursoService:
    return CursoService(CursoRepository(supabase))


def get_admin_service() -> AdminService:
    return AdminService(get_cursos_service(), PerfilService(PerfilRepository(supabase)))


@router.post("/cursos", response_model=AdminCursoOut, status_code=status.HTTP_201_CREATED)
def criar_curso(payload: AdminCursoCreate, service: AdminService = Depends(get_admin_service)):
    """Cadastra um curso novo, opcionalmente já com o primeiro coordenador (aprovado).

    No `/docs`, clique em **Authorize** e informe a chave de `ADMIN_API_KEY`.
    """
    return service.criar_curso(payload)


@router.delete("/cursos/{curso_id}", status_code=status.HTTP_204_NO_CONTENT)
def excluir_curso(curso_id: UUID, service: CursoService = Depends(get_cursos_service)):
    """Remove um curso sem vínculos (cadastrado por engano). Com vínculos, retorna 409."""
    service.deletar_curso(id=curso_id)
