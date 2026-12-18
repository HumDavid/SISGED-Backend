from datetime import date, datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from supabase_auth.errors import AuthApiError

from app.core.auth import get_current_user
from app.core.config import settings
from app.main import app
from app.modules.courses.router import get_curso_service, get_perfil_repo
from app.modules.courses.schemas import CursoOut
from app.modules.flows.schemas import FlowUpdate
from app.modules.flows.service import FlowService
from app.modules.matricula.schemas import OfferCreate
from app.modules.matricula.service import EnrollmentService
from app.modules.perfis.schemas import CriarPerfilCoordenadorRequest, NovoCursoInput
from app.modules.perfis.service import PerfilService
from app.modules.simulations.service import SimulationService
from tests.conftest import make_fake_user


# ---------------------------------------------------------------------------
# 1. Health, Auth Bearer, OpenAPI response_model e RBAC em /cursos
# ---------------------------------------------------------------------------

def test_health_endpoint_returns_ok(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "service": "sisgedi-api"}


def test_openapi_has_bearer_security_and_response_models():
    schema = app.openapi()
    assert "HTTPBearer" in schema["components"]["securitySchemes"]

    sim_catalog = schema["paths"]["/api/v1/simulacoes/catalogo/disciplinas"]["get"]
    assert "$ref" in str(sim_catalog["responses"]["200"])

    flow_catalog = schema["paths"]["/api/v1/fluxos/catalogo/disciplinas"]["get"]
    assert "$ref" in str(flow_catalog["responses"]["200"])


def test_cursos_post_and_delete_require_auth_and_coordinator_rbac(client):
    # Sem token -> 401
    res_unauth = client.post("/api/v1/cursos", json={"nome": "Computação", "codigo": "CC"})
    assert res_unauth.status_code == 401
    assert "Bearer" in res_unauth.headers.get("www-authenticate", "")

    course_id = uuid4()
    other_course_id = uuid4()
    student_id = uuid4()
    coord_id = uuid4()

    class FakeCursoService:
        def __init__(self):
            self.deleted = []

        def cadastrar_curso(self, nome: str, codigo: str):
            return CursoOut(id=course_id, nome=nome, codigo=codigo.upper(), criado_em=datetime.now(timezone.utc))

        def deletar_curso(self, id: UUID):
            self.deleted.append(id)

    class FakePerfilRepo:
        def __init__(self, profiles):
            self.profiles = profiles

        def buscar_por_id(self, pid: UUID):
            return self.profiles.get(str(pid))

    fake_service = FakeCursoService()
    fake_repo = FakePerfilRepo({
        str(student_id): {"id": str(student_id), "papel": "ALUNO", "aprovado": True, "curso_id": str(course_id)},
        str(coord_id): {"id": str(coord_id), "papel": "COORDENADOR", "aprovado": True, "curso_id": str(course_id)},
    })

    app.dependency_overrides[get_curso_service] = lambda: fake_service
    app.dependency_overrides[get_perfil_repo] = lambda: fake_repo

    # Aluno tentando criar curso -> 403
    app.dependency_overrides[get_current_user] = lambda: make_fake_user(student_id)
    assert client.post("/api/v1/cursos", json={"nome": "Física", "codigo": "FIS"}).status_code == 403

    # Coordenador aprovado criando curso -> 201
    app.dependency_overrides[get_current_user] = lambda: make_fake_user(coord_id)
    res_ok = client.post("/api/v1/cursos", json={"nome": "Física", "codigo": "fis"})
    assert res_ok.status_code == 201
    assert res_ok.json()["codigo"] == "FIS"

    # Coordenador tentando excluir curso de OUTRO curso -> 403
    assert client.delete(f"/api/v1/cursos/{other_course_id}").status_code == 403

    # Coordenador excluindo o PRÓPRIO curso -> 204
    assert client.delete(f"/api/v1/cursos/{course_id}").status_code == 204
    assert fake_service.deleted == [course_id]


# ---------------------------------------------------------------------------
# 2. Cadastro transacional Coordenador + Novo Curso e validação de Modelo Base
# ---------------------------------------------------------------------------

def test_perfil_coordenador_schema_requires_exactly_one_course_source():
    with pytest.raises(ValidationError):
        CriarPerfilCoordenadorRequest(email="a@uece.br", senha="password123", nome="Ana")

    with pytest.raises(ValidationError):
        CriarPerfilCoordenadorRequest(
            email="a@uece.br",
            senha="password123",
            nome="Ana",
            curso_id=uuid4(),
            novo_curso=NovoCursoInput(nome="Computação", codigo="CC"),
        )

    with pytest.raises(ValidationError):
        CriarPerfilCoordenadorRequest(
            email="a@uece.br",
            senha="short",
            nome="Ana",
            curso_id=uuid4(),
        )


def test_criar_perfil_coordenador_rolls_back_new_course_on_auth_failure():
    created_course_id = uuid4()

    class FakePerfilRepo:
        def __init__(self):
            self.created_courses = []
            self.deleted_courses = []

        def buscar_curso_por_codigo(self, codigo: str):
            return None

        def criar_curso(self, nome: str, codigo: str):
            self.created_courses.append((nome, codigo))
            return {"id": str(created_course_id), "nome": nome, "codigo": codigo.upper()}

        def deletar_curso(self, curso_id: UUID):
            self.deleted_courses.append(curso_id)

        def criar_usuario_auth(self, **kwargs):
            raise AuthApiError("User already registered", status=400, code="user_already_exists")

    repo = FakePerfilRepo()
    service = PerfilService(repo)

    with pytest.raises(HTTPException) as exc:
        service.criar_perfil_coordenador(
            email="coord@uece.br",
            senha="password123",
            nome="Prof. Silva",
            novo_curso=NovoCursoInput(nome="Ciência da Computação", codigo="CC-UECE"),
        )

    assert exc.value.status_code == 400
    assert repo.deleted_courses == [created_course_id]


def test_criar_perfil_aluno_rejects_base_template_flow():
    curso_id = uuid4()
    fluxo_id = uuid4()

    class FakePerfilRepo:
        def curso_existe(self, cid):
            return True

        def buscar_fluxo(self, fid):
            return {"id": str(fluxo_id), "curso_id": str(curso_id), "status": "PUBLICADO", "eh_modelo_base": True}

    service = PerfilService(FakePerfilRepo())
    with pytest.raises(HTTPException) as exc:
        service.criar_perfil_aluno("a@aluno.uece.br", "password123", "Maria", curso_id, fluxo_id)

    assert exc.value.status_code == 409
    assert "modelo base" in exc.value.detail.lower()


# ---------------------------------------------------------------------------
# 3. Fluxos: ordem de semestre, unarchive seguro e batching sem N+1
# ---------------------------------------------------------------------------

def test_flow_semester_validation_unarchive_and_batch_queries():
    coord_id = uuid4()
    curso_id = uuid4()
    flow_id = uuid4()
    d1, d2 = uuid4(), uuid4()
    fd1, fd2 = uuid4(), uuid4()

    class FakeFlowRepo:
        def __init__(self, has_links=False):
            self.has_links = has_links
            self.calls = []
            self.flow = {
                "id": str(flow_id),
                "curso_id": str(curso_id),
                "criado_por_id": str(coord_id),
                "nome": "Fluxo 2027.1",
                "ingresso": "2027.1",
                "status": "RASCUNHO",
                "eh_modelo_base": False,
                "max_creditos_semestre": 24,
                "creditos_optativas_minimos": 8,
            }
            self.items = [
                {"id": str(fd1), "fluxo_id": str(flow_id), "disciplina_id": str(d1), "semestre": 1, "tipo": "OBRIGATORIA"},
                {"id": str(fd2), "fluxo_id": str(flow_id), "disciplina_id": str(d2), "semestre": 2, "tipo": "OBRIGATORIA"},
            ]
            self.prereqs = [{"fluxo_id": str(flow_id), "fluxo_disciplina_id": str(fd2), "requisito_id": str(fd1)}]

        def get_profile(self, uid):
            return {"id": str(coord_id), "papel": "COORDENADOR", "aprovado": True, "curso_id": str(curso_id)}

        def get_flow(self, fid):
            return self.flow

        def list_flows(self, cid):
            return [self.flow]

        def list_flow_disciplines(self, fid):
            return self.items

        def list_flow_disciplines_by_flows(self, fids):
            self.calls.append("list_flow_disciplines_by_flows")
            return self.items

        def list_disciplines_by_ids(self, dids):
            self.calls.append("list_disciplines_by_ids")
            return [
                {"id": str(d1), "curso_id": str(curso_id), "codigo": "CC1", "nome": "Algoritmos", "creditos": 4},
                {"id": str(d2), "curso_id": str(curso_id), "codigo": "CC2", "nome": "ED", "creditos": 4},
            ]

        def list_prerequisites(self, fid):
            return self.prereqs

        def list_prerequisites_by_flows(self, fids):
            self.calls.append("list_prerequisites_by_flows")
            return self.prereqs

        def list_discipline_area_links(self, fd_ids):
            self.calls.append("list_discipline_area_links")
            return []

        def list_areas_by_ids(self, area_ids):
            self.calls.append("list_areas_by_ids")
            return []

        def get_flow_discipline(self, fdid):
            return next((i for i in self.items if i["id"] == str(fdid)), None)

        def has_linked_students_or_periods(self, fid):
            return self.has_links

        def update_flow_status(self, fid, st):
            self.flow["status"] = st
            return self.flow

    repo = FakeFlowRepo(has_links=True)
    service = FlowService(repo)

    # Batch builder não chama N+1 (1 chamada de cada método batch)
    listed = service.list_flows(coord_id)
    assert len(listed) == 1
    assert len(listed[0].disciplinas) == 2
    assert repo.calls.count("list_disciplines_by_ids") == 1
    assert repo.calls.count("list_prerequisites_by_flows") == 1

    # Pré-requisito em semestre posterior -> 422
    with pytest.raises(HTTPException) as exc:
        service.add_prerequisite(coord_id, flow_id, fd1, fd2)
    assert exc.value.status_code == 422
    assert "semestre anterior" in exc.value.detail.lower()

    # Mover disciplina dependente para semestre <= pré-requisito -> 422
    with pytest.raises(HTTPException) as exc:
        service.update_discipline(coord_id, flow_id, fd2, {"semestre": 1})
    assert exc.value.status_code == 422

    # Mover pré-requisito para semestre >= dependente -> 422
    with pytest.raises(HTTPException) as exc:
        service.update_discipline(coord_id, flow_id, fd1, {"semestre": 2})
    assert exc.value.status_code == 422

    # Desarquivar fluxo com alunos/períodos vinculados volta para PUBLICADO (nunca RASCUNHO)
    repo.flow["status"] = "ARQUIVADO"
    with pytest.raises(HTTPException) as exc:
        service.unarchive_flow(coord_id, flow_id)
    assert exc.value.status_code == 422
    assert "optativas" in exc.value.detail
    assert repo.flow["status"] == "ARQUIVADO"

    repo.flow["creditos_optativas_minimos"] = 0
    restored = service.unarchive_flow(coord_id, flow_id)
    assert restored.status == "PUBLICADO"

    # Sem vínculos, volta para RASCUNHO
    repo.has_links = False
    repo.flow["status"] = "ARQUIVADO"
    restored_draft = service.unarchive_flow(coord_id, flow_id)
    assert restored_draft.status == "RASCUNHO"

    # FlowUpdate aceita ingresso e creditos_optativas_minimos
    upd = FlowUpdate(ingresso="2028.1", creditos_optativas_minimos=12)
    assert upd.ingresso == "2028.1"
    assert upd.creditos_optativas_minimos == 12


# ---------------------------------------------------------------------------
# 4. Matrícula: oferta >= 1 horário, rollback, ciclo FINALIZADO e conflitos detalhados
# ---------------------------------------------------------------------------

def test_offer_create_requires_at_least_one_schedule():
    with pytest.raises(ValidationError):
        OfferCreate(fluxo_disciplina_id=uuid4(), horarios=[])


def test_matricula_lifecycle_rollback_and_detailed_conflict():
    coord_id = uuid4()
    student_id = uuid4()
    curso_id = uuid4()
    flow_id = uuid4()
    period_id = uuid4()
    fd1, fd2 = uuid4(), uuid4()
    d1, d2 = uuid4(), uuid4()
    o1, o2 = uuid4(), uuid4()
    today = settings.today()

    class FakeEnrollmentRepo:
        def __init__(self):
            self.period = {
                "id": str(period_id),
                "fluxo_id": str(flow_id),
                "criado_por_id": str(coord_id),
                "semestre_letivo": "2027.1",
                "data_inicio": (today - timedelta(days=1)).isoformat(),
                "data_fim": (today + timedelta(days=5)).isoformat(),
                "iniciado": False,
                "finalizado_em": None,
                "criado_em": datetime.now(timezone.utc).isoformat(),
            }
            self.offers = []
            self.save_attempts = 0

        def get_profile(self, uid):
            if uid == coord_id:
                return {"id": str(coord_id), "papel": "COORDENADOR", "aprovado": True, "curso_id": str(curso_id)}
            return {"id": str(student_id), "papel": "ALUNO", "aprovado": True, "curso_id": str(curso_id), "fluxo_id": str(flow_id)}

        def get_flow(self, fid):
            return {"id": str(flow_id), "curso_id": str(curso_id), "status": "PUBLICADO", "max_creditos_semestre": 20}

        def get_period(self, pid):
            return self.period

        def list_offers(self, pid):
            return self.offers

        def has_other_open_period(self, fid, exclude_pid):
            return False

        def change_period_state(self, pid, started):
            self.period["iniciado"] = started
            if not started:
                self.period["finalizado_em"] = datetime.now(timezone.utc).isoformat()
            return self.period

        def get_flow_discipline(self, fdid):
            return {"id": str(fdid), "fluxo_id": str(flow_id), "disciplina_id": str(d1)}

        def save_offer(self, pid, fdid, schedules):
            self.save_attempts += 1
            raise RuntimeError("falha simulada no banco")

        def get_student_progress(self, sid):
            return []

        def list_offers_by_ids(self, oids):
            return [
                {"id": str(o1), "periodo_id": str(period_id), "fluxo_disciplina_id": str(fd1)},
                {"id": str(o2), "periodo_id": str(period_id), "fluxo_disciplina_id": str(fd2)},
            ]

        def enrich_offers(self, offers):
            return [
                {
                    "id": str(o1),
                    "periodo_id": str(period_id),
                    "fluxo_disciplina_id": str(fd1),
                    "fluxo_disciplina": {"id": str(fd1), "fluxo_id": str(flow_id), "disciplina_id": str(d1)},
                    "disciplina": {"id": str(d1), "nome": "Cálculo I", "creditos": 4},
                    "horarios": [{"id": str(uuid4()), "oferta_id": str(o1), "dia_semana": 0, "turno": "MANHA", "slot_inicio": 0, "slot_fim": 1}],
                },
                {
                    "id": str(o2),
                    "periodo_id": str(period_id),
                    "fluxo_disciplina_id": str(fd2),
                    "fluxo_disciplina": {"id": str(fd2), "fluxo_id": str(flow_id), "disciplina_id": str(d2)},
                    "disciplina": {"id": str(d2), "nome": "Álgebra Linear", "creditos": 4},
                    "horarios": [{"id": str(uuid4()), "oferta_id": str(o2), "dia_semana": 0, "turno": "MANHA", "slot_inicio": 1, "slot_fim": 1}],
                },
            ]

        def list_prerequisites_by_flow(self, fid):
            return []

        def list_all_flow_disciplines(self, fid):
            return [
                {"id": str(fd1), "fluxo_id": str(flow_id), "disciplina_id": str(d1)},
                {"id": str(fd2), "fluxo_id": str(flow_id), "disciplina_id": str(d2)},
            ]

        def list_disciplines_by_ids(self, dids):
            return [
                {"id": str(d1), "nome": "Cálculo I", "creditos": 4},
                {"id": str(d2), "nome": "Álgebra Linear", "creditos": 4},
            ]

    repo = FakeEnrollmentRepo()
    service = EnrollmentService(repo)

    # Não permite iniciar período com 0 ofertas
    with pytest.raises(HTTPException) as exc:
        service.set_period_started(coord_id, period_id, True)
    assert exc.value.status_code == 409
    assert "oferta" in exc.value.detail.lower()

    # Uma falha da RPC atômica é propagada sem tentar novas gravações.
    with pytest.raises(RuntimeError):
        service.create_offer(coord_id, period_id, fd1, [{"dia_semana": 0, "turno": "MANHA", "slot_inicio": 0, "slot_fim": 1}])
    assert repo.save_attempts == 1 and not repo.offers

    # Iniciar e finalizar período grava finalizado_em e bloqueia reabertura / edição
    repo.offers = [{"id": str(o1)}]
    started = service.set_period_started(coord_id, period_id, True)
    assert started.iniciado is True
    finished = service.set_period_started(coord_id, period_id, False)
    assert finished.iniciado is False
    assert finished.finalizado_em is not None

    with pytest.raises(HTTPException) as exc:
        service.set_period_started(coord_id, period_id, True)
    assert exc.value.status_code == 409
    assert "finalizado" in exc.value.detail.lower()

    # Conflito de horário detalha os 2 nomes e o dia/turno/slot (US15)
    with pytest.raises(HTTPException) as exc:
        service._validate_selected_offers(student_id, flow_id, [{"oferta_id": str(o1)}, {"oferta_id": str(o2)}], period_id)
    assert exc.value.status_code == 409
    assert "Cálculo I" in exc.value.detail
    assert "Álgebra Linear" in exc.value.detail
    assert "Seg · Manhã" in exc.value.detail


# ---------------------------------------------------------------------------
# 5. Simulações: CURSANDO destrava 1º sem. simulado, barra CONCLUIDA e cita nomes
# ---------------------------------------------------------------------------

def test_simulation_validation_respects_cursando_and_names_missing_prereq():
    student_id = uuid4()
    curso_id = uuid4()
    flow_id = uuid4()
    sim_id = uuid4()
    fd_calc1, fd_calc2, fd_ed = uuid4(), uuid4(), uuid4()
    d_calc1, d_calc2, d_ed = uuid4(), uuid4(), uuid4()

    class FakeSimRepo:
        def __init__(self, progress, items):
            self.progress = progress
            self.items = items

        def get_profile(self, sid):
            return {"id": str(student_id), "papel": "ALUNO", "curso_id": str(curso_id), "fluxo_id": str(flow_id)}

        def get_simulation(self, simid):
            return {"id": str(sim_id), "aluno_id": str(student_id), "nome": "Plano A"}

        def get_flow(self, fid):
            return {"id": str(flow_id), "max_creditos_semestre": 20}

        def list_simulation_items(self, simid):
            return self.items

        def list_student_progress(self, sid):
            return self.progress

        def list_flow_disciplines(self, fid):
            return [
                {"id": str(fd_calc1), "fluxo_id": str(flow_id), "disciplina_id": str(d_calc1), "semestre": 1, "tipo": "OBRIGATORIA"},
                {"id": str(fd_calc2), "fluxo_id": str(flow_id), "disciplina_id": str(d_calc2), "semestre": 2, "tipo": "OBRIGATORIA"},
                {"id": str(fd_ed), "fluxo_id": str(flow_id), "disciplina_id": str(d_ed), "semestre": 2, "tipo": "OBRIGATORIA"},
            ]

        def list_disciplines_by_ids(self, dids):
            return [
                {"id": str(d_calc1), "nome": "Cálculo I", "creditos": 4},
                {"id": str(d_calc2), "nome": "Cálculo II", "creditos": 4},
                {"id": str(d_ed), "nome": "Estruturas de Dados", "creditos": 4},
            ]

        def list_prerequisites_by_flow(self, fid):
            return [{"fluxo_disciplina_id": str(fd_calc2), "requisito_id": str(fd_calc1)}]

    # Caso 1: Cálculo I está CURSANDO -> simular Cálculo II no 1º semestre futuro é VÁLIDO!
    service_ok = SimulationService(
        FakeSimRepo(
            progress=[{"fluxo_disciplina_id": str(fd_calc1), "status": "CURSANDO"}],
            items=[{"simulacao_id": str(sim_id), "fluxo_disciplina_id": str(fd_calc2), "semestre_simulado": 1}],
        )
    )
    res_ok = service_ok.validate_simulation(student_id, sim_id)
    assert res_ok.valida is True
    assert res_ok.semestres_simulados == 1
    assert res_ok.semestres_adicionais_pos_simulacao == 1
    assert res_ok.semestres_restantes_estimados == 2
    assert res_ok.conclui_graduacao is False

    # Caso 2: Cálculo I está PENDENTE -> erro cita o nome exato 'Cálculo I'
    service_err = SimulationService(
        FakeSimRepo(
            progress=[],
            items=[{"simulacao_id": str(sim_id), "fluxo_disciplina_id": str(fd_calc2), "semestre_simulado": 1}],
        )
    )
    res_err = service_err.validate_simulation(student_id, sim_id)
    assert res_err.valida is False
    assert any("Cálculo I" in err and "Cálculo II" in err for err in res_err.erros)

    # Caso 3: Simulação vazia retorna valida=False
    service_empty = SimulationService(FakeSimRepo(progress=[], items=[]))
    res_empty = service_empty.validate_simulation(student_id, sim_id)
    assert res_empty.valida is False
