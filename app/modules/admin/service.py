from app.modules.admin.schemas import AdminCursoCreate, AdminCursoOut
from app.modules.courses.service import CursoService
from app.modules.perfis.schemas import NovoCursoInput
from app.modules.perfis.service import PerfilService


class AdminService:
    def __init__(self, cursos: CursoService, perfis: PerfilService):
        self.cursos = cursos
        self.perfis = perfis

    def criar_curso(self, payload: AdminCursoCreate) -> AdminCursoOut:
        if payload.coordenador is None:
            return AdminCursoOut(curso=self.cursos.cadastrar_curso(nome=payload.nome, codigo=payload.codigo))

        # Curso e coordenador são criados juntos; se a conta falhar, o curso é desfeito.
        coord = payload.coordenador
        perfil = self.perfis.criar_perfil_coordenador(
            email=coord.email,
            senha=coord.senha,
            nome=coord.nome,
            novo_curso=NovoCursoInput(nome=payload.nome, codigo=payload.codigo),
        )
        curso = self.cursos.listar_cursos(id=perfil.curso_id)
        return AdminCursoOut(curso=curso, coordenador=perfil)
