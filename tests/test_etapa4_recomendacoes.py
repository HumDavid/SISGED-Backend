from datetime import datetime, timezone
from uuid import UUID, uuid4

from app.core.auth import get_current_user
from app.main import app
from app.modules.simulations.router import get_simulation_service
from app.modules.simulations.schemas import SimulationItemCreate
from app.modules.simulations.service import SimulationService
from tests.conftest import make_fake_user


class InMemoryPlannerSimRepo:
    """Repositório realista em memória com cadeia crítica, matérias avulsas e optativas por área."""

    def __init__(self, max_credits: int = 8, min_opt_credits: int = 4):
        self.curso_id = uuid4()
        self.flow_id = uuid4()
        self.student_id = uuid4()
        self.max_credits = max_credits
        self.min_opt_credits = min_opt_credits

        self.area_ia = {"id": str(uuid4()), "curso_id": str(self.curso_id), "nome": "Inteligência Artificial"}
        self.area_redes = {"id": str(uuid4()), "curso_id": str(self.curso_id), "nome": "Redes e Segurança"}

        # Cadeia crítica de 3 níveis: Alg (sem 1) -> ED (sem 2) -> IA (sem 3)
        # Avulsas obrigatórias: ICC (sem 1), Lógica (sem 1)
        # Optativas: ML (área IA, depende de IA), Redes Avançadas (área Redes, sem pré-req)
        self.fd_alg = uuid4()
        self.fd_ed = uuid4()
        self.fd_ia = uuid4()
        self.fd_icc = uuid4()
        self.fd_log = uuid4()
        self.fd_opt_ml = uuid4()
        self.fd_opt_redes = uuid4()

        self._catalog = [
            (self.fd_alg, "CC101", "Algoritmos", 4, 1, "OBRIGATORIA", [], []),
            (self.fd_icc, "CC102", "Introdução à Computação", 4, 1, "OBRIGATORIA", [], []),
            (self.fd_log, "CC103", "Lógica Matemática", 4, 1, "OBRIGATORIA", [], []),
            (self.fd_ed, "CC201", "Estruturas de Dados", 4, 2, "OBRIGATORIA", [self.fd_alg], []),
            (self.fd_ia, "CC301", "Inteligência Artificial", 4, 3, "OBRIGATORIA", [self.fd_ed], [self.area_ia["id"]]),
            (self.fd_opt_ml, "CC401", "Machine Learning", 4, 4, "OPTATIVA", [self.fd_ia], [self.area_ia["id"]]),
            (self.fd_opt_redes, "CC402", "Redes Avançadas", 4, 4, "OPTATIVA", [], [self.area_redes["id"]]),
        ]

        self.flow_discs = []
        self.discs = {}
        self.prereqs = []
        self.area_links = []
        for fd_id, code, name, cred, sem, tipo, reqs, areas in self._catalog:
            d_id = uuid4()
            self.flow_discs.append(
                {
                    "id": str(fd_id),
                    "fluxo_id": str(self.flow_id),
                    "disciplina_id": str(d_id),
                    "semestre": sem,
                    "tipo": tipo,
                }
            )
            self.discs[str(d_id)] = {
                "id": str(d_id),
                "curso_id": str(self.curso_id),
                "codigo": code,
                "nome": name,
                "creditos": cred,
            }
            for r in reqs:
                self.prereqs.append({"fluxo_id": str(self.flow_id), "fluxo_disciplina_id": str(fd_id), "requisito_id": str(r)})
            for aid in areas:
                self.area_links.append({"fluxo_disciplina_id": str(fd_id), "area_id": aid})

        self.progress: dict[str, str] = {}
        self.priorities: dict[str, int] = {}
        self.focus_areas: set[str] = set()
        self.simulations: dict[str, dict] = {}
        self.sim_items: dict[str, list[dict]] = {}
        self.batch_inserts = 0

    def get_profile(self, uid: UUID):
        return {
            "id": str(uid),
            "papel": "ALUNO",
            "curso_id": str(self.curso_id),
            "fluxo_id": str(self.flow_id),
            "aprovado": True,
        }

    def get_flow(self, fid: UUID):
        return {
            "id": str(self.flow_id),
            "curso_id": str(self.curso_id),
            "max_creditos_semestre": self.max_credits,
            "creditos_optativas_minimos": self.min_opt_credits,
        }

    def list_flow_disciplines(self, fid: UUID):
        return list(self.flow_discs)

    def list_flow_disciplines_by_ids(self, fd_ids: list[UUID]):
        wanted = {str(i) for i in fd_ids}
        return [fd for fd in self.flow_discs if fd["id"] in wanted]

    def list_disciplines_by_ids(self, dids: list[UUID]):
        return [self.discs[str(d)] for d in dids if str(d) in self.discs]

    def list_prerequisites_by_flow(self, fid: UUID):
        return list(self.prereqs)

    def list_discipline_area_links(self, fd_ids: list[UUID]):
        wanted = {str(i) for i in fd_ids}
        return [link for link in self.area_links if link["fluxo_disciplina_id"] in wanted]

    def list_areas(self, cid: UUID):
        return [self.area_ia, self.area_redes]

    def list_areas_by_ids(self, area_ids: list[UUID]):
        wanted = {str(i) for i in area_ids}
        return [a for a in (self.area_ia, self.area_redes) if a["id"] in wanted]

    def list_student_progress(self, sid: UUID):
        return [{"fluxo_disciplina_id": k, "status": v} for k, v in self.progress.items()]

    def list_priorities(self, sid: UUID):
        return [{"fluxo_disciplina_id": k, "peso": v} for k, v in self.priorities.items()]

    def list_focus_areas(self, sid: UUID):
        return [{"area_id": aid} for aid in self.focus_areas]

    def create_simulation(self, sid: UUID, name: str):
        sim_id = str(uuid4())
        now = datetime.now(timezone.utc).isoformat()
        row = {
            "id": sim_id,
            "aluno_id": str(sid),
            "nome": name,
            "criada_em": now,
            "atualizada_em": now,
        }
        self.simulations[sim_id] = row
        self.sim_items[sim_id] = []
        return row

    def add_simulation_items_batch(self, sim_id: UUID, items: list[tuple[UUID, int]]):
        self.batch_inserts += 1
        rows = [
            {"simulacao_id": str(sim_id), "fluxo_disciplina_id": str(fd_id), "semestre_simulado": sem}
            for fd_id, sem in items
        ]
        self.sim_items[str(sim_id)].extend(rows)
        return rows

    def list_simulation_items_by_simulations(self, sim_ids: list[UUID]):
        out = []
        for sid in sim_ids:
            out.extend(self.sim_items.get(str(sid), []))
        return out


def test_recommendation_routes_not_shadowed_and_critical_path_minimizes_semesters(client):
    repo = InMemoryPlannerSimRepo(max_credits=8, min_opt_credits=4)
    service = SimulationService(repo)  # type: ignore[arg-type]
    app.dependency_overrides[get_current_user] = lambda: make_fake_user(repo.student_id)
    app.dependency_overrides[get_simulation_service] = lambda: service

    # Com teto de 8 créditos/semestre (2 disciplinas/sem.), há 5 obrigatórias + 1 optativa = 6 disciplinas -> mínimo teórico = 3 semestres!
    # Isso SÓ é possível se Algoritmos (raiz da cadeia Alg -> ED -> IA) entrar já no 1º semestre recomendado,
    # e a optativa escolhida for Redes Avançadas (sem pré-req longo) em vez de ML (que exigiria 4º semestre após IA).
    res = client.get("/api/v1/simulacoes/melhor-caminho")
    assert res.status_code == 200
    body = res.json()
    assert body["modo"] == "MELHOR_CAMINHO"
    assert body["semestres_restantes"] == 3

    sem1_ids = {d["fluxo_disciplina_id"] for d in body["proximo_semestre"]}
    assert str(repo.fd_alg) in sem1_ids
    assert str(repo.fd_alg) in set(body["caminho_critico_ids"])

    all_planned_ids = {
        d["fluxo_disciplina_id"]
        for sem in body["semestres"]
        for d in sem["disciplinas"]
    }
    assert str(repo.fd_opt_redes) in all_planned_ids
    assert str(repo.fd_opt_ml) not in all_planned_ids


def test_priority_weights_win_slot_dispute_in_earliest_semester():
    repo = InMemoryPlannerSimRepo(max_credits=8, min_opt_credits=0)
    service = SimulationService(repo)  # type: ignore[arg-type]

    # Sem pesos: no 1º semestre (2 vagas de 4 créd.), Algoritmos (profundidade 3) ocupa 1 vaga,
    # e ICC ("Introdução à Computação") vence Lógica por ordem alfabética na 2ª vaga.
    base_plan = service.calcular_melhor_caminho(repo.student_id)
    base_sem1 = {str(d.fluxo_disciplina_id) for d in base_plan.proximo_semestre}
    assert str(repo.fd_alg) in base_sem1
    assert str(repo.fd_log) not in base_sem1

    # US11: Ao atribuir peso maior (5) para Lógica Matemática vs peso menor (2) para ICC,
    # Lógica Matemática vence a disputa de vaga e entra no 1º semestre recomendado!
    repo.priorities[str(repo.fd_log)] = 5
    repo.priorities[str(repo.fd_icc)] = 2

    weighted_plan = service.calcular_melhor_caminho(repo.student_id)
    weighted_sem1 = {str(d.fluxo_disciplina_id) for d in weighted_plan.proximo_semestre}
    assert str(repo.fd_log) in weighted_sem1
    assert str(repo.fd_icc) not in weighted_sem1


def test_area_preference_selects_focus_electives_and_query_override(client):
    repo = InMemoryPlannerSimRepo(max_credits=12, min_opt_credits=4)
    repo.focus_areas.add(repo.area_ia["id"])
    service = SimulationService(repo)  # type: ignore[arg-type]
    app.dependency_overrides[get_current_user] = lambda: make_fake_user(repo.student_id)
    app.dependency_overrides[get_simulation_service] = lambda: service

    # Usando foco salvo do aluno (IA) -> seleciona Machine Learning (optativa de IA) em vez de Redes Avançadas
    res_ia = client.get("/api/v1/simulacoes/preferencia-area")
    assert res_ia.status_code == 200
    body_ia = res_ia.json()
    planned_ia = {d["fluxo_disciplina_id"] for s in body_ia["semestres"] for d in s["disciplinas"]}
    assert str(repo.fd_opt_ml) in planned_ia
    assert str(repo.fd_opt_redes) not in planned_ia

    # Sobrescrevendo área via query param (?area_ids=Redes) -> seleciona Redes Avançadas
    res_redes = client.get(f"/api/v1/simulacoes/preferencia-area?area_ids={repo.area_redes['id']}")
    assert res_redes.status_code == 200
    planned_redes = {d["fluxo_disciplina_id"] for s in res_redes.json()["semestres"] for d in s["disciplinas"]}
    assert str(repo.fd_opt_redes) in planned_redes
    assert str(repo.fd_opt_ml) not in planned_redes


def test_discipline_conclusion_simulation_and_ephemeral_scenario(client):
    repo = InMemoryPlannerSimRepo(max_credits=8, min_opt_credits=4)
    service = SimulationService(repo)  # type: ignore[arg-type]
    app.dependency_overrides[get_current_user] = lambda: make_fake_user(repo.student_id)
    app.dependency_overrides[get_simulation_service] = lambda: service

    # Simular conclusão de ED: precisa de Algoritmos (sem 1) -> ED (sem 2) = 2 semestres; libera IA e ML (optativa)!
    res_conc = client.get(f"/api/v1/simulacoes/conclusao-disciplina/{repo.fd_ed}")
    assert res_conc.status_code == 200
    conc = res_conc.json()
    assert conc["semestre_conclusao_alvo"] == 2
    assert conc["eh_caminho_critico"] is True
    assert [d["nome"] for d in conc["dependentes_diretos"]] == ["Inteligência Artificial"]
    assert [d["nome"] for d in conc["optativas_desbloqueadas"]] == ["Machine Learning"]
    assert conc["reducao_semestres_formatura"] >= 1

    # Cenário descartável (US12): simular apenas 1 matéria de 4 créd. no 1º semestre aumenta estimativa total de 3 para 4 semestres
    res_ephem = client.post(
        "/api/v1/simulacoes/simular-cenario",
        json={"itens": [{"fluxo_disciplina_id": str(repo.fd_icc), "semestre_simulado": 1}]},
    )
    assert res_ephem.status_code == 200
    ephem = res_ephem.json()
    assert ephem["valida"] is True
    assert ephem["semestres_simulados"] == 1
    assert ephem["semestres_restantes_estimados"] == 4
    assert ephem["conclui_graduacao"] is False

    # Salvar recomendação como simulação em 1 única chamada batch
    plan = service.calcular_melhor_caminho(repo.student_id)
    batch_items = [
        SimulationItemCreate(fluxo_disciplina_id=d.fluxo_disciplina_id, semestre_simulado=sem.semestre_recomendado)
        for sem in plan.semestres
        for d in sem.disciplinas
    ]
    created_sim = service.create_simulation(repo.student_id, "Recomendação Salva", initial_items=batch_items)
    assert len(created_sim.itens) == len(batch_items)
    assert repo.batch_inserts == 1
