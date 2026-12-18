from datetime import date, datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest

from app.core.auth import get_current_user
from app.core.config import settings
from app.main import app
from app.modules.flows.router import get_flow_service
from app.modules.flows.service import FlowService
from app.modules.matricula.router import get_enrollment_service
from app.modules.matricula.service import EnrollmentService
from app.modules.simulations.router import get_simulation_service
from app.modules.simulations.service import SimulationService
from tests.conftest import make_fake_user
from tests.test_etapa4_recomendacoes import InMemoryPlannerSimRepo


# ---------------------------------------------------------------------------
# 1. Simulações automáticas: fim do falso "1 semestre" + projeção + auto-organizar
# ---------------------------------------------------------------------------


def test_simulation_invalid_never_returns_one_semester_and_auto_organizes(client):
    repo = InMemoryPlannerSimRepo(max_credits=8, min_opt_credits=4)
    # Adiciona métodos de leitura/limpeza usados em auto-organizar e create_simulation
    repo.get_simulation = lambda sim_id: repo.simulations.get(str(sim_id))  # type: ignore[attr-defined]
    repo.list_simulation_items = lambda sim_id: list(repo.sim_items.get(str(sim_id), []))  # type: ignore[attr-defined]
    repo.clear_simulation_items = lambda sim_id: repo.sim_items.__setitem__(str(sim_id), [])  # type: ignore[attr-defined]
    repo.touch_simulation = lambda sim_id: repo.simulations.get(str(sim_id))  # type: ignore[attr-defined]

    service = SimulationService(repo)  # type: ignore[arg-type]
    app.dependency_overrides[get_current_user] = lambda: make_fake_user(repo.student_id)
    app.dependency_overrides[get_simulation_service] = lambda: service

    # Cenário inválido (jogar ED sem Algoritmos no semestre 1): semestres_restantes_estimados deve ser None (nunca 1!)
    res_invalid = client.post(
        "/api/v1/simulacoes/simular-cenario",
        json={"itens": [{"fluxo_disciplina_id": str(repo.fd_ed), "semestre_simulado": 1}]},
    )
    assert res_invalid.status_code == 200
    inv = res_invalid.json()
    assert inv["valida"] is False
    assert inv["semestres_restantes_estimados"] is None
    assert inv["semestres_minimos_viaveis"] == 3

    # Cenário parcial válido (apenas Algoritmos no sem. 1): projeta automaticamente os próximos semestres (2, 3, 4)
    res_partial = client.post(
        "/api/v1/simulacoes/simular-cenario",
        json={"itens": [{"fluxo_disciplina_id": str(repo.fd_alg), "semestre_simulado": 1}]},
    )
    assert res_partial.status_code == 200
    part = res_partial.json()
    assert part["valida"] is True
    assert part["semestres_restantes_estimados"] == 4
    assert len(part["proximos_semestres_projetados"]) == 3
    assert part["proximos_semestres_projetados"][0]["semestre_recomendado"] == 2

    # Auto-organizar cenário inválido corrige os semestres e puxa pré-requisitos pendentes automaticamente
    res_auto = client.post(
        "/api/v1/simulacoes/auto-organizar-cenario",
        json={"itens": [{"fluxo_disciplina_id": str(repo.fd_ed), "semestre_simulado": 1}]},
    )
    assert res_auto.status_code == 200
    organized = res_auto.json()
    sem_by_fd = {
        item["fluxo_disciplina_id"]: sem["semestre_recomendado"]
        for sem in organized
        for item in sem["disciplinas"]
    }
    assert sem_by_fd[str(repo.fd_alg)] == 1
    assert sem_by_fd[str(repo.fd_ed)] == 2

    # Criar simulação com preencher_melhor_caminho=True já nasce completa e válida até a formatura
    res_create = client.post(
        "/api/v1/simulacoes",
        json={"nome": "Rota Automática", "preencher_melhor_caminho": True},
    )
    assert res_create.status_code == 201
    created = res_create.json()
    assert len(created["itens"]) == 6


# ---------------------------------------------------------------------------
# 2. Modelos Base entre cursos (US03) e CRUD de Áreas de Interesse (RF02)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("global_template", [False, True])
def test_base_templates_cross_course_import_and_interest_area_crud(client, global_template):
    coord_id = uuid4()
    source_course_id = uuid4()
    target_course_id = uuid4()
    template_id = uuid4()

    src_disc1, src_disc2 = uuid4(), uuid4()
    src_fd1, src_fd2 = uuid4(), uuid4()
    src_area = uuid4()

    class InMemoryTemplateFlowRepo:
        def __init__(self):
            self.courses = {
                str(source_course_id): {"id": str(source_course_id), "nome": "Computação SBC", "codigo": "SBC"},
                str(target_course_id): {"id": str(target_course_id), "nome": "Engenharia de Software", "codigo": "ES"},
            }
            self.flows = {
                str(template_id): {
                    "id": str(template_id),
                    "curso_id": None if global_template else str(source_course_id),
                    "criado_por_id": None,
                    "nome": "Modelo Base SBC",
                    "ingresso": "2025.1",
                    "status": "PUBLICADO",
                    "eh_modelo_base": True,
                    "max_creditos_semestre": 20,
                    "creditos_optativas_minimos": 4,
                }
            }
            self.disciplines = {
                str(src_disc1): {"id": str(src_disc1), "curso_id": str(source_course_id), "codigo": "CC01", "nome": "Algoritmos", "creditos": 4},
                str(src_disc2): {"id": str(src_disc2), "curso_id": str(source_course_id), "codigo": "CC02", "nome": "IA", "creditos": 4},
            }
            self.areas = {
                str(src_area): {"id": str(src_area), "curso_id": str(source_course_id), "nome": "Inteligência Artificial"},
            }
            self.flow_discs = [
                {"id": str(src_fd1), "fluxo_id": str(template_id), "disciplina_id": str(src_disc1), "semestre": 1, "tipo": "OBRIGATORIA"},
                {"id": str(src_fd2), "fluxo_id": str(template_id), "disciplina_id": str(src_disc2), "semestre": 2, "tipo": "OPTATIVA"},
            ]
            self.prereqs = [
                {"fluxo_id": str(template_id), "fluxo_disciplina_id": str(src_fd2), "requisito_id": str(src_fd1)},
            ]
            self.area_links = [
                {"fluxo_disciplina_id": str(src_fd2), "area_id": str(src_area)},
            ]

        def get_profile(self, uid: UUID):
            return {"id": str(uid), "papel": "COORDENADOR", "aprovado": True, "curso_id": str(target_course_id)}

        def list_base_flows(self):
            return [f for f in self.flows.values() if f["eh_modelo_base"] and f["status"] == "PUBLICADO"]

        def list_courses_by_ids(self, cids: list[UUID]):
            return [self.courses[str(c)] for c in cids if str(c) in self.courses]

        def get_flow(self, fid: UUID):
            return self.flows.get(str(fid))

        def create_flow(self, data: dict):
            row = {**data, "id": str(uuid4())}
            self.flows[row["id"]] = row
            return row

        def delete_flow(self, fid: UUID):
            self.flows.pop(str(fid), None)

        def list_flow_disciplines(self, fid: UUID):
            return [fd for fd in self.flow_discs if fd["fluxo_id"] == str(fid)]

        def list_flow_disciplines_by_flows(self, fids: list[UUID]):
            wanted = {str(f) for f in fids}
            return [fd for fd in self.flow_discs if fd["fluxo_id"] in wanted]

        def list_course_disciplines(self, cid: UUID):
            return [d for d in self.disciplines.values() if d["curso_id"] == str(cid)]

        def list_disciplines_by_ids(self, dids: list[UUID]):
            return [self.disciplines[str(d)] for d in dids if str(d) in self.disciplines]

        def create_discipline(self, data: dict):
            row = {**data, "id": str(uuid4())}
            self.disciplines[row["id"]] = row
            return row

        def list_prerequisites(self, fid: UUID):
            return [p for p in self.prereqs if p["fluxo_id"] == str(fid)]

        def list_prerequisites_by_flows(self, fids: list[UUID]):
            wanted = {str(f) for f in fids}
            return [p for p in self.prereqs if p["fluxo_id"] in wanted]

        def list_discipline_area_links(self, fd_ids: list[UUID]):
            wanted = {str(i) for i in fd_ids}
            return [l for l in self.area_links if l["fluxo_disciplina_id"] in wanted]

        def list_course_areas(self, cid: UUID):
            return [a for a in self.areas.values() if a["curso_id"] == str(cid)]

        def list_areas_by_ids(self, aids: list[UUID]):
            return [self.areas[str(a)] for a in aids if str(a) in self.areas]

        def get_area(self, aid: UUID):
            return self.areas.get(str(aid))

        def create_area(self, cid: UUID, nome: str):
            row = {"id": str(uuid4()), "curso_id": str(cid), "nome": nome}
            self.areas[row["id"]] = row
            return row

        def update_area(self, aid: UUID, nome: str):
            if str(aid) not in self.areas:
                return None
            self.areas[str(aid)]["nome"] = nome
            return self.areas[str(aid)]

        def delete_area(self, aid: UUID):
            self.areas.pop(str(aid), None)

        def add_flow_disciplines_batch(self, rows: list[dict]):
            created = [{**r, "id": str(uuid4())} for r in rows]
            self.flow_discs.extend(created)
            return created

        def add_discipline_areas_batch(self, rows: list[dict]):
            self.area_links.extend(rows)
            return rows

        def add_prerequisites_batch(self, rows: list[dict]):
            self.prereqs.extend(rows)
            return rows

    repo = InMemoryTemplateFlowRepo()
    service = FlowService(repo)  # type: ignore[arg-type]
    app.dependency_overrides[get_current_user] = lambda: make_fake_user(coord_id)
    app.dependency_overrides[get_flow_service] = lambda: service

    # 1. Lista modelos base disponíveis
    res_list = client.get("/api/v1/fluxos-base")
    assert res_list.status_code == 200
    templates = res_list.json()
    assert len(templates) == 1
    assert templates[0]["curso_nome"] == (None if global_template else "Computação SBC")
    assert templates[0]["curso_codigo"] == (None if global_template else "SBC")
    detail = client.get(f"/api/v1/fluxos-base/{template_id}")
    assert detail.status_code == 200
    assert detail.json()["curso_id"] == (None if global_template else str(source_course_id))
    assert templates[0]["total_disciplinas"] == 2

    # 2. Importa modelo base de outro curso criando automaticamente disciplinas/áreas equivalentes no curso destino
    res_import = client.post(
        f"/api/v1/fluxos/a-partir-de-modelo/{template_id}",
        json={"nome": "Matriz ES 2027.1", "ingresso": "2027.1"},
    )
    assert res_import.status_code == 201
    imported = res_import.json()
    assert imported["curso_id"] == str(target_course_id)
    assert imported["status"] == "RASCUNHO"
    assert imported["eh_modelo_base"] is False
    assert len(imported["disciplinas"]) == 2
    disc_ia = next(d for d in imported["disciplinas"] if d["semestre"] == 2)
    disc_alg = next(d for d in imported["disciplinas"] if d["semestre"] == 1)
    assert disc_ia["pre_requisitos"] == [disc_alg["id"]]
    assert [a["nome"] for a in disc_ia["areas"]] == ["Inteligência Artificial"]

    # 3. CRUD completo de Áreas de Interesse no curso do coordenador
    res_area_create = client.post("/api/v1/fluxos/catalogo/areas", json={"nome": "DevOps e Cloud"})
    assert res_area_create.status_code == 201
    area_id = res_area_create.json()["id"]

    res_area_patch = client.patch(f"/api/v1/fluxos/catalogo/areas/{area_id}", json={"nome": "Cloud Computing"})
    assert res_area_patch.status_code == 200
    assert res_area_patch.json()["nome"] == "Cloud Computing"

    res_area_del = client.delete(f"/api/v1/fluxos/catalogo/areas/{area_id}")
    assert res_area_del.status_code == 204


# ---------------------------------------------------------------------------
# 3. Matrícula Inteligente (RF14–RF16 / US13–US16): proatividade, recomendação,
#    sincronização pós-envio para CURSANDO, ingressantes e resumo do coordenador
# ---------------------------------------------------------------------------


def test_intelligent_enrollment_proactive_validation_recommendation_and_coordinator_ops(client):
    coord_id = uuid4()
    student_id = uuid4()
    freshman_id = uuid4()
    curso_id = uuid4()
    flow_id = uuid4()
    period_id = uuid4()
    today = settings.today()

    # Matriz:
    # Sem 1: Algoritmos (CONCLUIDA pelo veterano), Cálculo I (PENDENTE)
    # Sem 2: ED (depende de Algoritmos -> elegível! Cadeia crítica ED -> BD), POO (depende de Algoritmos -> elegível!), Cálculo II (depende de Cálculo I -> BLOQUEADA!)
    # Sem 3: BD (depende de ED)
    fd_alg, fd_calc1, fd_ed, fd_poo, fd_calc2, fd_bd = (uuid4() for _ in range(6))
    d_alg, d_calc1, d_ed, d_poo, d_calc2, d_bd = (uuid4() for _ in range(6))

    class InMemoryEnrollmentRepo:
        def __init__(self):
            self.profiles = {
                str(coord_id): {"id": str(coord_id), "papel": "COORDENADOR", "aprovado": True, "curso_id": str(curso_id)},
                str(student_id): {"id": str(student_id), "papel": "ALUNO", "aprovado": True, "curso_id": str(curso_id), "fluxo_id": str(flow_id)},
                str(freshman_id): {"id": str(freshman_id), "papel": "ALUNO", "aprovado": True, "curso_id": str(curso_id), "fluxo_id": str(flow_id)},
            }
            self.flow = {
                "id": str(flow_id),
                "curso_id": str(curso_id),
                "status": "PUBLICADO",
                "eh_modelo_base": False,
                "max_creditos_semestre": 8,
                "creditos_optativas_minimos": 0,
            }
            self.period = {
                "id": str(period_id),
                "fluxo_id": str(flow_id),
                "criado_por_id": str(coord_id),
                "semestre_letivo": "2027.1",
                "data_inicio": (today - timedelta(days=1)).isoformat(),
                "data_fim": (today + timedelta(days=7)).isoformat(),
                "iniciado": False,
                "finalizado_em": None,
                "criado_em": datetime.now(timezone.utc).isoformat(),
            }
            self.flow_discs = [
                {"id": str(fd_alg), "fluxo_id": str(flow_id), "disciplina_id": str(d_alg), "semestre": 1, "tipo": "OBRIGATORIA"},
                {"id": str(fd_calc1), "fluxo_id": str(flow_id), "disciplina_id": str(d_calc1), "semestre": 1, "tipo": "OBRIGATORIA"},
                {"id": str(fd_ed), "fluxo_id": str(flow_id), "disciplina_id": str(d_ed), "semestre": 2, "tipo": "OBRIGATORIA"},
                {"id": str(fd_poo), "fluxo_id": str(flow_id), "disciplina_id": str(d_poo), "semestre": 2, "tipo": "OBRIGATORIA"},
                {"id": str(fd_calc2), "fluxo_id": str(flow_id), "disciplina_id": str(d_calc2), "semestre": 2, "tipo": "OBRIGATORIA"},
                {"id": str(fd_bd), "fluxo_id": str(flow_id), "disciplina_id": str(d_bd), "semestre": 3, "tipo": "OBRIGATORIA"},
            ]
            self.discs = {
                str(d_alg): {"id": str(d_alg), "codigo": "CC1", "nome": "Algoritmos", "creditos": 4},
                str(d_calc1): {"id": str(d_calc1), "codigo": "MA1", "nome": "Cálculo I", "creditos": 4},
                str(d_ed): {"id": str(d_ed), "codigo": "CC2", "nome": "Estruturas de Dados", "creditos": 4},
                str(d_poo): {"id": str(d_poo), "codigo": "CC3", "nome": "Programação OO", "creditos": 4},
                str(d_calc2): {"id": str(d_calc2), "codigo": "MA2", "nome": "Cálculo II", "creditos": 4},
                str(d_bd): {"id": str(d_bd), "codigo": "CC4", "nome": "Banco de Dados", "creditos": 4},
            }
            self.prereqs = [
                {"fluxo_disciplina_id": str(fd_ed), "requisito_id": str(fd_alg)},
                {"fluxo_disciplina_id": str(fd_poo), "requisito_id": str(fd_alg)},
                {"fluxo_disciplina_id": str(fd_calc2), "requisito_id": str(fd_calc1)},
                {"fluxo_disciplina_id": str(fd_bd), "requisito_id": str(fd_ed)},
            ]
            self.offers: dict[str, dict] = {}
            self.schedules: dict[str, list[dict]] = {}
            self.enrollments: dict[str, dict] = {}
            self.enrollment_items: dict[str, list[dict]] = {}
            self.progress: dict[str, dict[str, str]] = {
                str(student_id): {str(fd_alg): "CONCLUIDA"},
                str(freshman_id): {},
            }

        def get_profile(self, uid: UUID):
            return self.profiles.get(str(uid))

        def list_flows_by_course(self, cid: UUID):
            return [self.flow]

        def get_flow(self, fid: UUID):
            return self.flow

        def get_flow_discipline(self, fdid: UUID):
            return next((fd for fd in self.flow_discs if fd["id"] == str(fdid)), None)

        def list_flow_disciplines_by_ids(self, fd_ids: list[UUID]):
            wanted = {str(i) for i in fd_ids}
            return [fd for fd in self.flow_discs if fd["id"] in wanted]

        def list_all_flow_disciplines(self, fid: UUID):
            return list(self.flow_discs)

        def get_discipline(self, did: UUID):
            return self.discs.get(str(did))

        def list_disciplines_by_ids(self, dids: list[UUID]):
            return [self.discs[str(d)] for d in dids if str(d) in self.discs]

        def list_prerequisites_by_flow(self, fid: UUID):
            return list(self.prereqs)

        def get_period(self, pid: UUID):
            return self.period if str(pid) == self.period["id"] else None

        def list_periods(self, fid: UUID | None = None):
            return [self.period]

        def update_period(self, pid: UUID, data: dict):
            self.period.update(data)
            return dict(self.period)

        def has_other_open_period(self, fid: UUID, exclude_pid: UUID):
            return False

        def change_period_state(self, pid: UUID, started: bool):
            self.period["iniciado"] = started
            if not started:
                self.period["finalizado_em"] = datetime.now(timezone.utc).isoformat()
                # A seleção e o rollback da RPC são exercitados em supabase/tests.
                for student in self.list_students_by_flow(flow_id):
                    sid = UUID(student["id"])
                    if self.get_enrollment(sid, pid) or self.get_student_progress(sid):
                        continue
                    ids = [
                        UUID(o["id"]) for o in self.enrich_offers(self.list_offers(pid))
                        if o["semestre"] == 1 and o["tipo"] == "OBRIGATORIA"
                    ]
                    if ids:
                        self.save_enrollment(sid, pid, "SALVAR", [], ids)
                        self.save_enrollment(sid, pid, "ENVIAR", ids, ids)
            return dict(self.period)

        def save_offer(self, pid, fdid, schedules, oid=None):
            if oid is None:
                oid = UUID(self.create_offer(pid, fdid)["id"])
            self.create_schedules(oid, schedules)
            return self.get_offer_details(oid)

        def create_offer(self, pid: UUID, fdid: UUID):
            oid = str(uuid4())
            row = {"id": oid, "periodo_id": str(pid), "fluxo_disciplina_id": str(fdid)}
            self.offers[oid] = row
            return row

        def get_offer(self, oid: UUID):
            return self.offers.get(str(oid))

        def list_offers(self, pid: UUID):
            return list(self.offers.values())

        def list_offers_by_ids(self, oids: list[UUID]):
            return [self.offers[str(o)] for o in oids if str(o) in self.offers]

        def create_schedules(self, oid: UUID, schedules: list[dict]):
            rows = [{**s, "id": str(uuid4()), "oferta_id": str(oid)} for s in schedules]
            self.schedules[str(oid)] = rows
            return rows

        def list_schedules(self, oid: UUID):
            return list(self.schedules.get(str(oid), []))

        def replace_offer_schedules(self, oid: UUID, schedules: list[dict]):
            return self.create_schedules(oid, schedules)

        def enrich_offers(self, offers: list[dict]):
            out = []
            for o in offers:
                fd = self.get_flow_discipline(UUID(o["fluxo_disciplina_id"]))
                disc = self.discs.get(fd["disciplina_id"]) if fd else None
                out.append(
                    {
                        **o,
                        "fluxo_disciplina": fd,
                        "disciplina": disc,
                        "horarios": self.list_schedules(UUID(o["id"])),
                        "semestre": fd["semestre"] if fd else None,
                        "tipo": fd["tipo"] if fd else None,
                    }
                )
            return out

        def get_offer_details(self, oid: UUID):
            offer = self.get_offer(oid)
            return self.enrich_offers([offer])[0] if offer else None

        def get_enrollment(self, sid: UUID, pid: UUID):
            return next(
                (e for e in self.enrollments.values() if e["aluno_id"] == str(sid) and e["periodo_id"] == str(pid)),
                None,
            )

        def create_enrollment(self, sid: UUID, pid: UUID):
            eid = str(uuid4())
            row = {"id": eid, "aluno_id": str(sid), "periodo_id": str(pid), "status": "RASCUNHO", "enviada_em": None}
            self.enrollments[eid] = row
            self.enrollment_items[eid] = []
            return row

        def list_enrollments_by_period(self, pid: UUID):
            return [e for e in self.enrollments.values() if e["periodo_id"] == str(pid)]

        def list_enrollment_items(self, eid: UUID):
            return list(self.enrollment_items.get(str(eid), []))

        def list_enrollment_items_by_enrollments(self, eids: list[UUID]):
            out = []
            for eid in eids:
                out.extend(self.enrollment_items.get(str(eid), []))
            return out

        def save_enrollment(self, sid, pid, action, expected, selected):
            enr = self.get_enrollment(sid, pid) or self.create_enrollment(sid, pid)
            assert sorted(str(oid) for oid in expected) == sorted(
                i["oferta_id"] for i in self.enrollment_items[enr["id"]]
            )
            if action == "ENVIAR":
                enr["status"] = "ENVIADA"
                enr["enviada_em"] = datetime.now(timezone.utc).isoformat()
                self.upsert_student_cursando_batch(sid, [o["fluxo_disciplina_id"] for o in self.list_offers_by_ids(selected)])
            elif action != "INICIAR":
                self.enrollment_items[enr["id"]] = [
                    {"matricula_id": enr["id"], "oferta_id": str(oid)} for oid in selected
                ]
            return dict(enr)

        def get_student_progress(self, sid: UUID):
            return [{"fluxo_disciplina_id": k, "status": v} for k, v in self.progress.get(str(sid), {}).items()]

        def upsert_student_cursando_batch(self, sid: UUID, fd_ids: list[UUID]):
            prog = self.progress.setdefault(str(sid), {})
            for fd_id in fd_ids:
                if prog.get(str(fd_id)) != "CONCLUIDA":
                    prog[str(fd_id)] = "CURSANDO"

        def list_students_by_flow(self, fid: UUID):
            return [p for p in self.profiles.values() if p["papel"] == "ALUNO"]

        def list_progress_by_students(self, sids: list[UUID]):
            out = []
            for sid in sids:
                for fd_id, st in self.progress.get(str(sid), {}).items():
                    out.append({"aluno_id": str(sid), "fluxo_disciplina_id": fd_id, "status": st})
            return out

    repo = InMemoryEnrollmentRepo()
    service = EnrollmentService(repo)  # type: ignore[arg-type]
    app.dependency_overrides[get_enrollment_service] = lambda: service

    # --- Coordenador: edita período antes de iniciar e cadastra ofertas ---
    app.dependency_overrides[get_current_user] = lambda: make_fake_user(coord_id)
    res_upd_period = client.patch(
        f"/api/v1/matriculas/periodos/{period_id}",
        json={"semestre_letivo": "2027.2"},
    )
    assert res_upd_period.status_code == 200
    assert res_upd_period.json()["semestre_letivo"] == "2027.2"

    # Cadastra ofertas:
    # - Algoritmos (1º sem, Seg Manhã A-B)
    # - ED (2º sem, cadeia crítica ED -> BD, Seg Manhã A-B)
    # - POO (2º sem, CONFLITA com ED em Seg Manhã B-C inicialmente, depois coordenador ou recomendador trata!)
    # - Cálculo II (2º sem, bloqueada por Cálculo I não concluída)
    # Nota: Cálculo I (1º sem) NÃO é ofertada propositalmente para testar US16 (disciplina ideal não ofertada / recálculo)!
    o_alg = client.post(
        f"/api/v1/matriculas/periodos/{period_id}/ofertas",
        json={"fluxo_disciplina_id": str(fd_alg), "horarios": [{"dia_semana": 0, "turno": "MANHA", "slot_inicio": 0, "slot_fim": 1}]},
    ).json()["id"]
    o_ed = client.post(
        f"/api/v1/matriculas/periodos/{period_id}/ofertas",
        json={"fluxo_disciplina_id": str(fd_ed), "horarios": [{"dia_semana": 1, "turno": "MANHA", "slot_inicio": 0, "slot_fim": 1}]},
    ).json()["id"]
    o_poo = client.post(
        f"/api/v1/matriculas/periodos/{period_id}/ofertas",
        json={"fluxo_disciplina_id": str(fd_poo), "horarios": [{"dia_semana": 4, "turno": "NOITE", "slot_inicio": 0, "slot_fim": 1}]},
    ).json()["id"]
    o_calc2 = client.post(
        f"/api/v1/matriculas/periodos/{period_id}/ofertas",
        json={"fluxo_disciplina_id": str(fd_calc2), "horarios": [{"dia_semana": 2, "turno": "TARDE", "slot_inicio": 0, "slot_fim": 1}]},
    ).json()["id"]

    # Coordenador edita horário de POO para CONFLITAR com ED (Ter Manhã B-C vs Ter Manhã A-B) antes de iniciar
    res_upd_offer = client.patch(
        f"/api/v1/matriculas/ofertas/{o_poo}",
        json={"horarios": [{"dia_semana": 1, "turno": "MANHA", "slot_inicio": 1, "slot_fim": 2}]},
    )
    assert res_upd_offer.status_code == 200

    # Inicia o período
    assert client.patch(f"/api/v1/matriculas/periodos/{period_id}/iniciar").status_code == 200
    # Após iniciar, coordenador não pode mais editar período ou oferta (409)
    assert client.patch(f"/api/v1/matriculas/periodos/{period_id}", json={"semestre_letivo": "2028.1"}).status_code == 409

    # --- Aluno: modo matrícula, elegibilidade, bloqueio proativo e recomendação inteligente ---
    app.dependency_overrides[get_current_user] = lambda: make_fake_user(student_id)
    modo = client.get("/api/v1/matriculas/verificar-modo-matricula").json()
    assert modo["ativo"] is True
    assert modo["matricula_status"] == "NAO_INICIADA"

    # Listagem de ofertas traz elegibilidade detalhada (Algoritmos concluída; Cálculo II bloqueada por Cálculo I)
    ofertas_aluno = {o["id"]: o for o in client.get(f"/api/v1/matriculas/periodos/{period_id}/ofertas").json()}
    assert ofertas_aluno[o_alg]["ja_concluida"] is True
    assert ofertas_aluno[o_calc2]["bloqueada_por_pre_requisitos"] is True
    assert ofertas_aluno[o_calc2]["pre_requisitos_pendentes"] == ["Cálculo I"]

    # Validação proativa em POST /itens:
    # 1) Disciplina já concluída -> 409
    assert client.post(f"/api/v1/matriculas/periodos/{period_id}/itens", json={"oferta_id": o_alg}).status_code == 409
    # 2) Pré-requisito pendente (US14) -> 409 citando Cálculo I
    res_prereq = client.post(f"/api/v1/matriculas/periodos/{period_id}/itens", json={"oferta_id": o_calc2})
    assert res_prereq.status_code == 409
    assert "Cálculo I" in res_prereq.json()["detail"]
    # 3) Adiciona ED com sucesso -> tentar adicionar POO (que conflita em Ter · Manhã) bloqueia na hora (US15)!
    assert client.post(f"/api/v1/matriculas/periodos/{period_id}/itens", json={"oferta_id": o_ed}).status_code == 200
    res_conflict = client.post(f"/api/v1/matriculas/periodos/{period_id}/itens", json={"oferta_id": o_poo})
    assert res_conflict.status_code == 409
    assert "Estruturas de Dados" in res_conflict.json()["detail"]
    assert "Programação OO" in res_conflict.json()["detail"]
    assert "Ter · Manhã" in res_conflict.json()["detail"]

    # Recomendação inteligente (RF16 / US16):
    # - Fluxo ideal (teto 8 créd.): precisa de {Cálculo I, Cálculo II, ED, BD, POO} = 5 matérias -> 3 semestres ideais
    #   (Sem 1 ideal: Cálculo I + ED).
    # - Como Cálculo I NÃO foi ofertada e POO conflita com ED (que é caminho crítico ED -> BD),
    #   o recomendador prioriza ED (caminho crítico), informa "Cálculo I" em disciplinas_ideais_nao_ofertadas,
    #   e recalcula semestres_restantes_ajustados!
    rec = client.get(f"/api/v1/matriculas/periodos/{period_id}/recomendacao").json()
    assert [o["id"] for o in rec["ofertas_recomendadas"]] == [o_ed]
    assert "Cálculo I" in rec["disciplinas_ideais_nao_ofertadas"]
    assert rec["semestres_restantes_ajustados"] >= rec["semestres_estimados_fluxo_ideal"]

    # Aplicar recomendação substitui o rascunho em 1 clique e enviar matrícula marca ED como CURSANDO!
    applied = client.post(f"/api/v1/matriculas/periodos/{period_id}/aplicar-recomendacao")
    assert applied.status_code == 200
    assert [i["oferta_id"] for i in applied.json()["itens"]] == [o_ed]

    submitted = client.post(f"/api/v1/matriculas/periodos/{period_id}/enviar")
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "ENVIADA"
    # ED passou para CURSANDO e Algoritmos permaneceu CONCLUIDA!
    assert repo.progress[str(student_id)][str(fd_ed)] == "CURSANDO"
    assert repo.progress[str(student_id)][str(fd_alg)] == "CONCLUIDA"

    # --- Coordenador: resumo de demanda + finalização com matrícula automática de ingressante ---
    app.dependency_overrides[get_current_user] = lambda: make_fake_user(coord_id)
    summary = client.get(f"/api/v1/matriculas/periodos/{period_id}/resumo").json()
    assert summary["total_matriculas_enviadas"] == 1
    ed_demand = next(d for d in summary["demanda_por_oferta"] if d["oferta_id"] == o_ed)
    assert ed_demand["enviadas"] == 1

    # Ao finalizar o período, o calouro sem histórico (freshman_id) é matriculado automaticamente em Algoritmos (1º sem.)!
    assert client.patch(f"/api/v1/matriculas/periodos/{period_id}/finalizar").status_code == 200
    freshman_enr = repo.get_enrollment(freshman_id, period_id)
    assert freshman_enr is not None
    assert freshman_enr["status"] == "ENVIADA"
    assert repo.progress[str(freshman_id)][str(fd_alg)] == "CURSANDO"
