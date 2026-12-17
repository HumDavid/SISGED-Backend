from functools import cache
from itertools import combinations
from random import Random
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.core.auth import get_current_user
from app.core.config import settings
from app.main import app
from app.modules.flows.service import FlowService
from app.modules.matricula.service import EnrollmentService
from app.modules.progresso.service import ProgressoService
from app.modules.simulations.planner import CurriculumContext, CurriculumPlanner, PlannerNode
from app.modules.simulations.router import get_simulation_service
from app.modules.simulations.schemas import SimulationItemCreate
from app.modules.simulations.service import SimulationService
from tests.conftest import make_fake_user
from tests.test_etapa4_recomendacoes import InMemoryPlannerSimRepo


def planner_for(credits, *, limit=10, electives=(), minimum=0, prerequisites=None):
    nodes = {}
    dependents = {}
    for key, value in credits.items():
        reqs = (prerequisites or {}).get(key, [])
        nodes[key] = PlannerNode(
            fd_id=key, disciplina_id=key, codigo=key, nome=key, creditos=value, semestre_sugerido=1,
            tipo="OPTATIVA" if key in electives else "OBRIGATORIA", disciplina_raw={}, prereq_ids=reqs,
        )
        for req in reqs:
            dependents.setdefault(req, []).append(key)
    return CurriculumPlanner(CurriculumContext("matriz", limit, minimum, nodes, dependents, {}, set()))


@pytest.mark.parametrize("pairs", [2, 8])
def test_complementary_credit_loads(pairs):
    credits = {f"{size}-{i}": size for size in (4, 6) for i in range(pairs)}
    plan = planner_for(credits).plan_graduation()
    assert plan["semestres_restantes"] == pairs
    assert {n.fd_id for _, group in plan["schedule"] for n in group} == set(credits)
    assert all(sum(n.creditos for n in group) == 10 for _, group in plan["schedule"])


def test_small_plans_against_exhaustive_search():
    rng = Random(82)
    for _ in range(40):
        credits = {key: rng.randint(1, 9) for key in "ABCDEFG"}
        reqs = {key: [i for i in credits if i < key and rng.random() < 0.2] for key in credits}
        planner = planner_for(credits, prerequisites=reqs, electives="EFG", minimum=credits["F"])

        @cache
        def minimum(done):
            if set("ABCD") <= done and sum(credits[i] for i in done & set("EFG")) >= credits["F"]:
                return 0
            ready = [i for i in credits if i not in done and set(reqs[i]) <= done]
            return 1 + min(
                minimum(done.union(group))
                for size in range(1, len(ready) + 1)
                for group in combinations(ready, size)
                if sum(credits[i] for i in group) <= 10
            )

        plan = planner.plan_graduation()
        assert plan["semestres_restantes"] == minimum(frozenset()), (credits, reqs)
        passed = set()
        for _, group in plan["schedule"]:
            assert sum(item.creditos for item in group) <= 10
            assert all(set(item.prereq_ids) <= passed and item.fd_id not in passed for item in group)
            passed.update(item.fd_id for item in group)
        assert planner.remaining_requirements(passed) == (set(), 0)


def test_in_progress_and_simulated_credits_are_only_projections():
    planner = planner_for({"A": 4, "B": 4}, electives="B", minimum=4)
    planner.ctx.nodes["A"].status_progresso = "CONCLUIDA"
    projected = planner.plan_graduation(extra_satisfied={"B"})
    assert projected["semestres_restantes"] == 0
    assert not projected["ja_concluido"] and not projected["conclui_no_semestre_atual"]
    planner.ctx.nodes["B"].status_progresso = "CURSANDO"
    current = planner.plan_graduation()
    assert current["conclui_no_semestre_atual"] and not current["ja_concluido"]
    assert planner.plan_graduation(considerar_cursando=False)["semestres_restantes"] == 1
    planner.ctx.nodes["B"].status_progresso = "CONCLUIDA"
    assert planner.plan_graduation()["ja_concluido"]


@pytest.mark.parametrize("planner", [
    planner_for({}),
    planner_for({"A": 11, "B": 4}),
    planner_for({"A": 4, "B": 4}, prerequisites={"B": ["X"]}),
    planner_for({"A": 4, "B": 4, "C": 1}, prerequisites={"B": ["A"], "A": ["B"]}),
    planner_for({"A": 4, "B": 4}, electives="B", minimum=8),
])
def test_impossible_plans_have_no_partial_schedule_or_false_success(planner):
    plan = planner.plan_graduation()
    assert plan["avisos"] and plan["semestres_restantes"] is None
    assert not plan["schedule"] and not plan["critical_ids"]
    assert not plan["ja_concluido"] and not plan["conclui_no_semestre_atual"]


def test_avoids_blocked_electives_and_counts_elective_prerequisite_once():
    planner = planner_for(
        {"A": 4, "B": 4, "C": 11, "D": 4, "E": 4}, minimum=8,
        electives="BCDE", prerequisites={"A": ["B"], "D": ["C"]},
    )
    planner.ctx.nodes["D"].prioridade = 5
    plan = planner.plan_graduation()
    assert {n.fd_id for _, group in plan["schedule"] for n in group} == set("ABE")


def test_focus_does_not_reopen_completed_course():
    planner = planner_for({"A": 4, "B": 4}, electives="B")
    planner.ctx.nodes["B"].area_ids = {"area"}
    planner.ctx.nodes["A"].status_progresso = "CONCLUIDA"
    plan = planner.plan_graduation(mode="PREFERENCIA_AREA", focus_areas={"area"})
    assert plan["ja_concluido"] and plan["semestres_restantes"] == 0


def test_impossible_recommendation_and_empty_simulation(client):
    repo = InMemoryPlannerSimRepo(min_opt_credits=12)
    repo.progress = {item["id"]: "CONCLUIDA" for item in repo.flow_discs}
    service = SimulationService(repo)
    app.dependency_overrides[get_current_user] = lambda: make_fake_user(repo.student_id)
    app.dependency_overrides[get_simulation_service] = lambda: service

    response = client.get("/api/v1/simulacoes/melhor-caminho")
    assert response.status_code == 200
    body = response.json()
    assert not body["ja_concluido"] and not body["conclui_no_semestre_atual"]
    assert body["semestres_restantes"] is None and "4 créditos" in body["avisos"][0]
    result = service.simulate_ephemeral_scenario(repo.student_id, [])
    assert not result.valida and not result.conclui_graduacao
    assert result.creditos_optativas_faltantes == 4 and result.erros
    assert result.semestres_restantes_estimados is None and result.semestres_minimos_viaveis is None
    assert result.semestres_adicionais_pos_simulacao is None
    with pytest.raises(HTTPException) as error:
        service.create_simulation(repo.student_id, "Rota", fill_best_path=True)
    assert error.value.status_code == 409 and not repo.simulations
    with pytest.raises(HTTPException) as error:
        service.simular_conclusao_disciplina(repo.student_id, repo.fd_alg)
    assert error.value.status_code == 409


def test_selected_elective_can_replace_the_recommended_one():
    repo = InMemoryPlannerSimRepo(max_credits=4)
    repo.progress = {item["id"]: "CONCLUIDA" for item in repo.flow_discs if item["tipo"] == "OBRIGATORIA"}
    repo.priorities[str(repo.fd_opt_redes)] = 5
    service = SimulationService(repo)
    choice = SimulationItemCreate(fluxo_disciplina_id=repo.fd_opt_ml, semestre_simulado=1)
    result = service.simulate_ephemeral_scenario(repo.student_id, [choice])
    assert result.valida and result.conclui_graduacao
    assert result.semestres_minimos_viaveis == result.semestres_restantes_estimados == 1


def test_reorganization_counts_missing_elective_prerequisite_before_choosing_extras():
    repo = InMemoryPlannerSimRepo(max_credits=4)
    repo.progress = {item["id"]: "CONCLUIDA" for item in repo.flow_discs if item["tipo"] == "OBRIGATORIA"}
    del repo.progress[str(repo.fd_icc)]
    repo.prereqs.append({"fluxo_disciplina_id": repo.fd_icc, "requisito_id": repo.fd_opt_ml})
    repo.priorities[str(repo.fd_opt_redes)] = 5
    service = SimulationService(repo)
    item = SimulationItemCreate(fluxo_disciplina_id=repo.fd_icc, semestre_simulado=1)
    result = service.simulate_ephemeral_scenario(repo.student_id, [item])
    assert not result.valida and result.semestres_restantes_estimados is None
    assert result.semestres_minimos_viaveis == 2
    organized = service.auto_organize_ephemeral(repo.student_id, [item])
    assert [sem.disciplinas[0].fluxo_disciplina_id for sem in organized] == [repo.fd_opt_ml, repo.fd_icc]


def test_cannot_overwrite_saved_items_or_recommend_enrollment_if_over_limit():
    repo = InMemoryPlannerSimRepo(max_credits=3)
    repo.get_simulation = Mock(return_value={"aluno_id": repo.student_id})
    repo.list_simulation_items = Mock(return_value=[{"fluxo_disciplina_id": repo.fd_alg}])
    repo.clear_simulation_items = Mock()
    with pytest.raises(HTTPException) as error:
        SimulationService(repo).auto_organize_simulation(repo.student_id, uuid4())
    assert error.value.status_code == 409
    repo.clear_simulation_items.assert_not_called()
    repo.list_all_flow_disciplines = repo.list_flow_disciplines
    repo.get_student_progress = repo.list_student_progress
    repo.get_period = Mock(return_value={
        "fluxo_id": repo.flow_id, "iniciado": True, "data_inicio": settings.today(), "data_fim": settings.today(),
    })
    repo.list_offers = Mock(return_value=[])
    repo.enrich_offers = Mock(return_value=[])
    service = EnrollmentService(repo)
    with pytest.raises(HTTPException) as error:
        service.recommend_enrollment(repo.student_id, uuid4())
    assert error.value.status_code == 409


def test_progress_does_not_reach_100_without_elective_catalog():
    repo = InMemoryPlannerSimRepo()
    repo.flow_discs = [i for i in repo.flow_discs if i["tipo"] == "OBRIGATORIA"]
    repo.progress = {i["id"]: "CONCLUIDA" for i in repo.flow_discs}
    summary = ProgressoService(repo).get_summary(repo.student_id)
    assert summary.percentual_disciplinas < 100 and summary.percentual_creditos < 100


@pytest.fixture
def draft():
    repo = InMemoryPlannerSimRepo(max_credits=8, min_opt_credits=8)
    flow = {
        **repo.get_flow(repo.flow_id), "status": "RASCUNHO", "nome": "Computação",
        "ingresso": "2027.1", "eh_modelo_base": False,
    }
    repo.get_profile = Mock(return_value={"papel": "COORDENADOR", "aprovado": True, "curso_id": repo.curso_id})
    repo.get_flow = Mock(return_value=flow)
    repo.list_prerequisites = repo.list_prerequisites_by_flow
    repo.list_prerequisites_by_flows = Mock(return_value=repo.prereqs)
    repo.list_flow_disciplines_by_flows = Mock(return_value=repo.flow_discs)
    repo.update_flow_status = Mock(return_value={**flow, "status": "PUBLICADO"})
    return repo, flow


def test_publication_accepts_exact_elective_minimum_and_flexible_semesters(draft):
    repo, _ = draft
    result = FlowService(repo).publish_flow(uuid4(), repo.flow_id)
    assert result.status == "PUBLICADO" and len(result.disciplinas) == 7
    repo.update_flow_status.assert_called_once_with(repo.flow_id, "PUBLICADO")


@pytest.mark.parametrize(("issue", "message"), [
    ("empty", "ao menos uma"),
    ("insufficient", "oferece 8 créditos de optativas e exige 9"),
    ("oversized", "Algoritmos"),
    ("oversized_elective", "Machine Learning"),
    ("foreign", "catálogo"),
    ("missing", "catálogo"),
    ("duplicate", "duplicadas"),
    ("dangling", "pré-requisito externo"),
    ("cycle", "ciclo"),
    ("same_semester", "semestre anterior"),
])
def test_invalid_publication_does_not_change_status(draft, issue, message):
    repo, flow = draft
    alg = repo.flow_discs[0]
    if issue == "empty":
        repo.flow_discs.clear()
        repo.prereqs.clear()
    elif issue == "insufficient":
        flow["creditos_optativas_minimos"] = 9
    elif issue == "oversized":
        repo.discs[alg["disciplina_id"]]["creditos"] = 9
    elif issue == "oversized_elective":
        repo.discs[repo.flow_discs[-2]["disciplina_id"]]["creditos"] = 9
    elif issue == "foreign":
        repo.discs[alg["disciplina_id"]]["curso_id"] = str(uuid4())
    elif issue == "missing":
        del repo.discs[alg["disciplina_id"]]
    elif issue == "duplicate":
        repo.flow_discs[1]["disciplina_id"] = alg["disciplina_id"]
    elif issue == "dangling":
        repo.prereqs[0]["requisito_id"] = str(uuid4())
    elif issue == "cycle":
        repo.prereqs.append({"fluxo_disciplina_id": repo.fd_alg, "requisito_id": repo.fd_ed})
    elif issue == "same_semester":
        alg["semestre"] = 2
    with pytest.raises(HTTPException) as exc:
        FlowService(repo).publish_flow(uuid4(), repo.flow_id)
    assert exc.value.status_code == 422 and message in exc.value.detail
    repo.update_flow_status.assert_not_called()
