from collections import defaultdict
from uuid import UUID

from fastapi import HTTPException

from app.modules.simulations.repository import SimulationRepository
from app.modules.simulations.schemas import (
    AreaOut,
    DisciplineCatalogItem,
    FocusOut,
    PriorityOut,
    SimulationOut,
    SimulationValidationOut,
    StudentProgressOut,
)


class SimulationService:
    def __init__(self, repository: SimulationRepository):
        self.repository = repository

    def _require_student(self, student_id: UUID) -> dict:
        profile = self.repository.get_profile(student_id)
        if not profile:
            raise HTTPException(status_code=404, detail="Perfil não encontrado.")
        if profile.get("papel") != "ALUNO":
            raise HTTPException(status_code=403, detail="Este recurso está disponível apenas para alunos.")
        if not profile.get("fluxo_id") or not profile.get("curso_id"):
            raise HTTPException(status_code=409, detail="O aluno não possui curso e fluxo curricular vinculados.")
        return profile

    def _require_owned_simulation(self, student_id: UUID, simulation_id: UUID) -> tuple[dict, dict]:
        profile = self._require_student(student_id)
        simulation = self.repository.get_simulation(simulation_id)
        if not simulation:
            raise HTTPException(status_code=404, detail="Simulação não encontrada.")
        if str(simulation["aluno_id"]) != str(student_id):
            raise HTTPException(status_code=403, detail="Você não tem acesso a esta simulação.")
        return profile, simulation

    def list_simulations(self, student_id: UUID) -> list[SimulationOut]:
        profile = self._require_student(student_id)
        rows = self.repository.list_simulations(student_id)
        return self._build_simulations(rows, UUID(str(profile["fluxo_id"])))

    def create_simulation(self, student_id: UUID, name: str) -> SimulationOut:
        profile = self._require_student(student_id)
        simulation = self.repository.create_simulation(student_id, name)
        return self._build_simulations([simulation], UUID(str(profile["fluxo_id"])))[0]

    def get_simulation(self, student_id: UUID, simulation_id: UUID) -> SimulationOut:
        profile, simulation = self._require_owned_simulation(student_id, simulation_id)
        return self._build_simulations([simulation], UUID(str(profile["fluxo_id"])))[0]

    def update_simulation(self, student_id: UUID, simulation_id: UUID, name: str) -> SimulationOut:
        profile, _ = self._require_owned_simulation(student_id, simulation_id)
        updated = self.repository.update_simulation(simulation_id, name)
        if not updated:
            raise HTTPException(status_code=404, detail="Simulação não encontrada.")
        return self._build_simulations([updated], UUID(str(profile["fluxo_id"])))[0]

    def delete_simulation(self, student_id: UUID, simulation_id: UUID) -> None:
        self._require_owned_simulation(student_id, simulation_id)
        self.repository.delete_simulation(simulation_id)

    def add_item(self, student_id: UUID, simulation_id: UUID, flow_discipline_id: UUID, semester: int) -> SimulationOut:
        profile, simulation = self._require_owned_simulation(student_id, simulation_id)
        flow_discipline = self.repository.get_flow_discipline(flow_discipline_id)
        if not flow_discipline or str(flow_discipline["fluxo_id"]) != str(profile["fluxo_id"]):
            raise HTTPException(status_code=400, detail="A disciplina não pertence ao fluxo curricular do aluno.")

        progress = self.repository.list_student_progress(student_id)
        if any(
            str(row["fluxo_disciplina_id"]) == str(flow_discipline_id) and row.get("status") == "CONCLUIDA"
            for row in progress
        ):
            raise HTTPException(status_code=409, detail="Esta disciplina já foi concluída e não pode ser adicionada à simulação.")

        if any(str(item["fluxo_disciplina_id"]) == str(flow_discipline_id) for item in self.repository.list_simulation_items(simulation_id)):
            raise HTTPException(status_code=409, detail="Esta disciplina já está na simulação.")

        self.repository.add_simulation_item(simulation_id, flow_discipline_id, semester)
        updated_sim = self.repository.touch_simulation(simulation_id) or simulation
        return self._build_simulations([updated_sim], UUID(str(profile["fluxo_id"])))[0]

    def update_item(self, student_id: UUID, simulation_id: UUID, flow_discipline_id: UUID, semester: int) -> SimulationOut:
        profile, simulation = self._require_owned_simulation(student_id, simulation_id)
        updated = self.repository.update_simulation_item(simulation_id, flow_discipline_id, semester)
        if not updated:
            raise HTTPException(status_code=404, detail="Disciplina não encontrada nesta simulação.")
        updated_sim = self.repository.touch_simulation(simulation_id) or simulation
        return self._build_simulations([updated_sim], UUID(str(profile["fluxo_id"])))[0]

    def delete_item(self, student_id: UUID, simulation_id: UUID, flow_discipline_id: UUID) -> SimulationOut:
        profile, simulation = self._require_owned_simulation(student_id, simulation_id)
        items = self.repository.list_simulation_items(simulation_id)
        if not any(str(item["fluxo_disciplina_id"]) == str(flow_discipline_id) for item in items):
            raise HTTPException(status_code=404, detail="Disciplina não encontrada nesta simulação.")
        self.repository.delete_simulation_item(simulation_id, flow_discipline_id)
        updated_sim = self.repository.touch_simulation(simulation_id) or simulation
        return self._build_simulations([updated_sim], UUID(str(profile["fluxo_id"])))[0]

    def validate_simulation(self, student_id: UUID, simulation_id: UUID) -> SimulationValidationOut:
        profile, _ = self._require_owned_simulation(student_id, simulation_id)
        flow_id = UUID(str(profile["fluxo_id"]))
        flow = self.repository.get_flow(flow_id)
        limit = int(flow.get("max_creditos_semestre", 24)) if flow else None
        items = self.repository.list_simulation_items(simulation_id)

        if not items:
            return SimulationValidationOut(
                valida=False,
                erros=["Adicione ao menos uma disciplina para validar a simulação."],
                creditos_por_semestre={},
                limite_creditos_semestre=limit,
                semestres_restantes_estimados=None,
            )

        errors: list[str] = []
        credits_by_semester: dict[int, int] = {}
        selected_semesters = {str(item["fluxo_disciplina_id"]): int(item["semestre_simulado"]) for item in items}

        progress_rows = self.repository.list_student_progress(student_id)
        completed = {str(row["fluxo_disciplina_id"]) for row in progress_rows if row["status"] == "CONCLUIDA"}
        # Disciplinas atualmente CURSANDO serão finalizadas antes do 1º semestre futuro simulado.
        satisfied_before_sim = {
            str(row["fluxo_disciplina_id"])
            for row in progress_rows
            if row["status"] in ("CONCLUIDA", "CURSANDO")
        }

        all_flow_discs = self.repository.list_flow_disciplines(flow_id)
        fd_by_id = {str(fd["id"]): fd for fd in all_flow_discs}
        disc_ids = list({UUID(str(fd["disciplina_id"])) for fd in all_flow_discs})
        discs_by_id = {str(d["id"]): d for d in self.repository.list_disciplines_by_ids(disc_ids)}
        name_by_fd = {
            str(fd["id"]): discs_by_id.get(str(fd["disciplina_id"]), {}).get("nome", str(fd["id"]))
            for fd in all_flow_discs
        }

        prereqs_by_fd: dict[str, list[str]] = defaultdict(list)
        for rel in self.repository.list_prerequisites_by_flow(flow_id):
            prereqs_by_fd[str(rel["fluxo_disciplina_id"])].append(str(rel["requisito_id"]))

        for item in items:
            fd_id = str(item["fluxo_disciplina_id"])
            flow_discipline = fd_by_id.get(fd_id)
            if not flow_discipline:
                errors.append(f"A disciplina {fd_id} não pertence ao fluxo do aluno.")
                continue

            discipline = discs_by_id.get(str(flow_discipline["disciplina_id"])) or {}
            disc_name = discipline.get("nome", fd_id)
            semester = int(item["semestre_simulado"])

            if fd_id in completed:
                errors.append(f"A disciplina '{disc_name}' já foi concluída e não deve estar na simulação.")

            credits_by_semester[semester] = credits_by_semester.get(semester, 0) + int(discipline.get("creditos", 0))

            for req_id in prereqs_by_fd.get(fd_id, []):
                req_semester = selected_semesters.get(req_id)
                if req_id not in satisfied_before_sim and (req_semester is None or req_semester >= semester):
                    req_name = name_by_fd.get(req_id, req_id)
                    errors.append(
                        f"A disciplina '{disc_name}' ({semester}º semestre simulado) exige o pré-requisito "
                        f"'{req_name}' concluído em semestre anterior."
                    )

        if limit is not None:
            for semester, credits in sorted(credits_by_semester.items()):
                if credits > limit:
                    errors.append(f"O {semester}º semestre possui {credits} créditos, acima do limite de {limit}.")

        return SimulationValidationOut(
            valida=not errors,
            erros=errors,
            creditos_por_semestre=credits_by_semester,
            limite_creditos_semestre=limit,
            semestres_restantes_estimados=max(credits_by_semester.keys()) if credits_by_semester else None,
        )

    def list_catalog(self, student_id: UUID) -> list[DisciplineCatalogItem]:
        profile = self._require_student(student_id)
        flow_id = UUID(str(profile["fluxo_id"]))

        flow_disciplines = self.repository.list_flow_disciplines(flow_id)
        if not flow_disciplines:
            return []

        progress = {str(row["fluxo_disciplina_id"]): row for row in self.repository.list_student_progress(student_id)}
        priorities = {str(row["fluxo_disciplina_id"]): row["peso"] for row in self.repository.list_priorities(student_id)}

        disc_ids = list({UUID(str(fd["disciplina_id"])) for fd in flow_disciplines})
        disciplines_by_id = {str(d["id"]): d for d in self.repository.list_disciplines_by_ids(disc_ids)}

        prereqs_by_fd: dict[str, list[UUID]] = defaultdict(list)
        for rel in self.repository.list_prerequisites_by_flow(flow_id):
            prereqs_by_fd[str(rel["fluxo_disciplina_id"])].append(UUID(str(rel["requisito_id"])))

        fd_ids = [UUID(str(fd["id"])) for fd in flow_disciplines]
        area_links = self.repository.list_discipline_area_links(fd_ids)
        area_ids = list({UUID(str(link["area_id"])) for link in area_links})
        areas_by_id = {str(a["id"]): a for a in self.repository.list_areas_by_ids(area_ids)}

        areas_by_fd: dict[str, list[dict]] = defaultdict(list)
        for link in area_links:
            area = areas_by_id.get(str(link["area_id"]))
            if area:
                areas_by_fd[str(link["fluxo_disciplina_id"])].append(area)

        result = []
        for fd in flow_disciplines:
            fd_id_str = str(fd["id"])
            discipline = disciplines_by_id.get(str(fd["disciplina_id"]))
            if not discipline:
                continue
            result.append(
                DisciplineCatalogItem(
                    fluxo_disciplina_id=UUID(fd_id_str),
                    fluxo_id=flow_id,
                    disciplina_id=UUID(str(fd["disciplina_id"])),
                    semestre=fd["semestre"],
                    tipo=fd["tipo"],
                    disciplina=discipline,
                    pre_requisitos=prereqs_by_fd.get(fd_id_str, []),
                    areas=areas_by_fd.get(fd_id_str, []),
                    progresso=progress.get(fd_id_str, {}).get("status"),
                    prioridade=priorities.get(fd_id_str),
                )
            )
        return result

    def list_progress(self, student_id: UUID) -> list[StudentProgressOut]:
        self._require_student(student_id)
        rows = self.repository.list_student_progress(student_id)
        if not rows:
            return []
        fd_ids = [UUID(str(r["fluxo_disciplina_id"])) for r in rows]
        fds_by_id = {str(fd["id"]): fd for fd in self.repository.list_flow_disciplines_by_ids(fd_ids)}
        disc_ids = list({UUID(str(fd["disciplina_id"])) for fd in fds_by_id.values()})
        discs_by_id = {str(d["id"]): d for d in self.repository.list_disciplines_by_ids(disc_ids)}

        result = []
        for row in rows:
            fd = fds_by_id.get(str(row["fluxo_disciplina_id"]))
            discipline = discs_by_id.get(str(fd["disciplina_id"])) if fd else None
            result.append(StudentProgressOut(**{**row, "disciplina": discipline}))
        return result

    def list_areas(self, student_id: UUID) -> list[AreaOut]:
        profile = self._require_student(student_id)
        return [AreaOut(**row) for row in self.repository.list_areas(UUID(str(profile["curso_id"])))]

    def list_priorities(self, student_id: UUID) -> list[PriorityOut]:
        profile = self._require_student(student_id)
        rows = self.repository.list_priorities(student_id)
        if not rows:
            return []
        fd_ids = [UUID(str(r["fluxo_disciplina_id"])) for r in rows]
        fds_by_id = {str(fd["id"]): fd for fd in self.repository.list_flow_disciplines_by_ids(fd_ids)}
        disc_ids = list({UUID(str(fd["disciplina_id"])) for fd in fds_by_id.values()})
        discs_by_id = {str(d["id"]): d for d in self.repository.list_disciplines_by_ids(disc_ids)}

        result = []
        for row in rows:
            fd = fds_by_id.get(str(row["fluxo_disciplina_id"]))
            if not fd or str(fd["fluxo_id"]) != str(profile["fluxo_id"]):
                continue
            discipline = discs_by_id.get(str(fd["disciplina_id"]))
            result.append(PriorityOut(**{**row, "disciplina": discipline}))
        return result

    def set_priority(self, student_id: UUID, flow_discipline_id: UUID, weight: int) -> PriorityOut:
        profile = self._require_student(student_id)
        flow_discipline = self.repository.get_flow_discipline(flow_discipline_id)
        if not flow_discipline or str(flow_discipline["fluxo_id"]) != str(profile["fluxo_id"]):
            raise HTTPException(status_code=400, detail="A disciplina não pertence ao fluxo curricular do aluno.")
        row = self.repository.set_priority(student_id, flow_discipline_id, weight)
        discipline = self.repository.get_discipline(UUID(str(flow_discipline["disciplina_id"])))
        return PriorityOut(**{**row, "disciplina": discipline})

    def delete_priority(self, student_id: UUID, flow_discipline_id: UUID) -> None:
        profile = self._require_student(student_id)
        flow_discipline = self.repository.get_flow_discipline(flow_discipline_id)
        if not flow_discipline or str(flow_discipline["fluxo_id"]) != str(profile["fluxo_id"]):
            raise HTTPException(status_code=404, detail="Prioridade não encontrada.")
        self.repository.delete_priority(student_id, flow_discipline_id)

    def list_focus_areas(self, student_id: UUID) -> list[FocusOut]:
        self._require_student(student_id)
        rows = self.repository.list_focus_areas(student_id)
        if not rows:
            return []
        area_ids = list({UUID(str(r["area_id"])) for r in rows})
        areas_by_id = {str(a["id"]): a for a in self.repository.list_areas_by_ids(area_ids)}
        return [FocusOut(**{**row, "area": areas_by_id.get(str(row["area_id"]))}) for row in rows]

    def add_focus_area(self, student_id: UUID, area_id: UUID) -> FocusOut:
        profile = self._require_student(student_id)
        area = self.repository.get_area(area_id)
        if not area or str(area["curso_id"]) != str(profile["curso_id"]):
            raise HTTPException(status_code=400, detail="A área de interesse não pertence ao curso do aluno.")
        row = self.repository.add_focus_area(student_id, area_id)
        return FocusOut(**{**row, "area": area})

    def delete_focus_area(self, student_id: UUID, area_id: UUID) -> None:
        profile = self._require_student(student_id)
        area = self.repository.get_area(area_id)
        if not area or str(area["curso_id"]) != str(profile["curso_id"]):
            raise HTTPException(status_code=404, detail="Área de interesse não encontrada.")
        self.repository.delete_focus_area(student_id, area_id)

    def _build_simulations(self, simulations: list[dict], flow_id: UUID) -> list[SimulationOut]:
        """Monta uma ou mais simulações em lote (elimina N+1 queries)."""
        if not simulations:
            return []

        sim_ids = [UUID(str(s["id"])) for s in simulations]
        all_items = self.repository.list_simulation_items_by_simulations(sim_ids)

        if not all_items:
            return [SimulationOut(**{**s, "itens": []}) for s in simulations]

        fd_ids = list({UUID(str(i["fluxo_disciplina_id"])) for i in all_items})
        fds_by_id = {str(fd["id"]): fd for fd in self.repository.list_flow_disciplines_by_ids(fd_ids)}
        disc_ids = list({UUID(str(fd["disciplina_id"])) for fd in fds_by_id.values()})
        discs_by_id = {str(d["id"]): d for d in self.repository.list_disciplines_by_ids(disc_ids)}

        prereqs_by_fd: dict[str, list[str]] = defaultdict(list)
        for rel in self.repository.list_prerequisites_by_flow(flow_id):
            prereqs_by_fd[str(rel["fluxo_disciplina_id"])].append(str(rel["requisito_id"]))

        area_links = self.repository.list_discipline_area_links(fd_ids)
        area_ids = list({UUID(str(l["area_id"])) for l in area_links})
        areas_by_id = {str(a["id"]): a for a in self.repository.list_areas_by_ids(area_ids)}
        areas_by_fd: dict[str, list[dict]] = defaultdict(list)
        for link in area_links:
            area = areas_by_id.get(str(link["area_id"]))
            if area:
                areas_by_fd[str(link["fluxo_disciplina_id"])].append(area)

        items_by_sim: dict[str, list[dict]] = defaultdict(list)
        for item in all_items:
            fd_id_str = str(item["fluxo_disciplina_id"])
            fd = fds_by_id.get(fd_id_str)
            discipline = discs_by_id.get(str(fd["disciplina_id"])) if fd else None
            items_by_sim[str(item["simulacao_id"])].append(
                {
                    **item,
                    "disciplina": discipline,
                    "pre_requisitos": prereqs_by_fd.get(fd_id_str, []),
                    "areas": areas_by_fd.get(fd_id_str, []),
                }
            )

        return [
            SimulationOut(**{**sim, "itens": items_by_sim.get(str(sim["id"]), [])})
            for sim in simulations
        ]
