"""API isolada do Playwright. Exercita os serviços reais sem acessar o Supabase."""
from types import SimpleNamespace
from uuid import UUID, uuid4

from app.core.database import set_supabase_client
from app.main import app
from app.modules.courses.router import CursoService, get_curso_service, get_perfil_repo
from app.modules.flows.router import FlowService, get_flow_service
from app.modules.matricula.router import EnrollmentService, get_enrollment_service
from app.modules.perfis.router import PerfilService, get_perfil_service
from app.modules.progresso.router import ProgressoService, get_progresso_service
from app.modules.simulations.router import SimulationService, get_simulation_service
from tests.test_etapa4_recomendacoes import InMemoryPlannerSimRepo

COORD = "00000000-0000-4000-8000-000000000003"
USERS = {
    "local-coord": (COORD, "coord@example.org"),
    "local-student-1": ("00000000-0000-4000-8000-000000000001", "aluno@example.org"),
    "local-student-2": ("00000000-0000-4000-8000-000000000002", "outro@example.org"),
}
DATE = "2026-01-01T00:00:00Z"


class StudentRepository(InMemoryPlannerSimRepo):
    def get_profile(self, uid):
        profile = super().get_profile(uid)
        if str(uid) == COORD:
            profile.update(papel="COORDENADOR", fluxo_id=None)
        return profile

    def listar_coordenadores_pendentes(self, cid):
        return []

    def buscar_por_id(self, uid):
        if uid == self.curso_id:
            return {"id": str(uid), "nome": "Computação", "codigo": "CC", "criado_em": DATE}
        return dict(self.get_profile(uid), nome="Ana Ribeiro" if str(uid) == COORD else "Lucas Silva", criado_em=DATE, atualizado_em=DATE)

    def list_student_progress(self, sid):
        if sid != self.student_id:
            return [{"fluxo_disciplina_id": str(self.fd_alg), "status": "CONCLUIDA"}]
        return super().list_student_progress(sid)

    def list_periods(self, flow_id):
        return []

    def delete_progress_rows(self, student_id, flow_discipline_ids):
        for fd in flow_discipline_ids:
            self.progress.pop(str(fd), None)

    def upsert_progress_rows(self, student_id, rows):
        self.progress.update({str(fd): status for fd, status in rows})
        return self.list_student_progress(student_id)


class CoordinatorRepository:
    """Curso de teste sem fluxos ou áreas, com o catálogo de disciplinas da turma."""
    def __init__(self, students):
        self.get_profile = students.get_profile
        self.list_disciplines_by_ids = students.list_disciplines_by_ids
        self.catalog = students.discs
        self.areas = {}
        self.flows = {}
        self.items = {}
        self.links = []

    def list_flows(self, cid):
        return [f for f in self.flows.values() if f["curso_id"] == str(cid)]

    def list_base_flows(self):
        return [f for f in self.flows.values() if f["eh_modelo_base"]]

    def list_courses_by_ids(self, ids):
        return [{"id": str(cid), "nome": "Computação", "codigo": "CC"} for cid in ids]

    def get_flow(self, fid):
        return self.flows.get(str(fid))

    def create_flow(self, data):
        fid = str(uuid4())
        self.flows[fid] = dict(data, id=fid)
        return self.flows[fid]

    def update_flow_status(self, fid, status):
        self.flows[str(fid)]["status"] = status
        return self.get_flow(fid)

    def list_course_disciplines(self, cid):
        return list(self.catalog.values())

    def get_discipline(self, did):
        return self.catalog.get(str(did))

    def list_flow_disciplines_by_flows(self, ids):
        wanted = set(map(str, ids))
        return [d for d in self.items.values() if d["fluxo_id"] in wanted]

    def list_flow_disciplines(self, fid):
        return self.list_flow_disciplines_by_flows([fid])

    def get_flow_discipline(self, item_id):
        return self.items.get(str(item_id))

    def add_flow_discipline(self, data):
        key = str(uuid4())
        self.items[key] = dict(data, id=key)
        return self.items[key]

    def add_flow_disciplines_batch(self, rows):
        return [self.add_flow_discipline(row) for row in rows]

    def list_prerequisites_by_flows(self, ids):
        return []

    def list_prerequisites(self, fid):
        return []

    def list_course_areas(self, cid):
        return [a for a in self.areas.values() if a["curso_id"] == str(cid)]

    def list_areas_by_ids(self, ids):
        return [self.areas[str(i)] for i in ids]

    def create_area(self, cid, name):
        aid = str(uuid4())
        self.areas[aid] = {"id": aid, "curso_id": str(cid), "nome": name}
        return self.areas[aid]

    def get_area(self, aid):
        return self.areas.get(str(aid))

    def update_area(self, aid, name):
        self.areas[str(aid)]["nome"] = name
        return self.get_area(aid)

    def delete_area(self, aid):
        del self.areas[str(aid)]
        self.links = [link for link in self.links if link["area_id"] != str(aid)]

    def add_discipline_area(self, item_id, aid):
        self.links.append({"fluxo_disciplina_id": str(item_id), "area_id": str(aid)})

    def add_discipline_areas_batch(self, rows):
        self.links.extend(rows)

    def list_discipline_area_links(self, ids):
        wanted = set(map(str, ids))
        return [link for link in self.links if link["fluxo_disciplina_id"] in wanted]


def create_app():
    repository = StudentRepository()
    coordinator = CoordinatorRepository(repository)
    repository.student_id = UUID(USERS['local-student-1'][0])

    def get_user(token):
        if token not in USERS:
            return None
        uid, email = USERS[token]
        return SimpleNamespace(user=SimpleNamespace(id=uid, email=email))

    set_supabase_client(SimpleNamespace(auth=SimpleNamespace(get_user=get_user)))
    app.dependency_overrides.update({
        get_flow_service: lambda: FlowService(coordinator),
        get_perfil_repo: lambda: repository,
        get_perfil_service: lambda: PerfilService(repository),
        get_curso_service: lambda: CursoService(repository),
        get_progresso_service: lambda: ProgressoService(repository),
        get_simulation_service: lambda: SimulationService(repository),
        get_enrollment_service: lambda: EnrollmentService(repository),
    })
    return app
