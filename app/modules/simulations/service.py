from uuid import UUID

from fastapi import HTTPException, status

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

    def _require_owned_simulation(self, student_id: UUID, simulation_id: UUID) -> dict:
        self._require_student(student_id)
        simulation = self.repository.get_simulation(simulation_id)
        if not simulation:
            raise HTTPException(status_code=404, detail="Simulação não encontrada.")
        if str(simulation["aluno_id"]) != str(student_id):
            raise HTTPException(status_code=403, detail="Você não tem acesso a esta simulação.")
        return simulation

    def list_simulations(self, student_id: UUID) -> list[SimulationOut]:
        self._require_student(student_id)
        return [self._build_simulation(row) for row in self.repository.list_simulations(student_id)]

    def create_simulation(self, student_id: UUID, name: str) -> SimulationOut:
        self._require_student(student_id)
        simulation = self.repository.create_simulation(student_id, name)
        return self._build_simulation(simulation)

    def get_simulation(self, student_id: UUID, simulation_id: UUID) -> SimulationOut:
        simulation = self._require_owned_simulation(student_id, simulation_id)
        return self._build_simulation(simulation)

    def update_simulation(self, student_id: UUID, simulation_id: UUID, name: str) -> SimulationOut:
        self._require_owned_simulation(student_id, simulation_id)
        updated = self.repository.update_simulation(simulation_id, name)
        if not updated:
            raise HTTPException(status_code=404, detail="Simulação não encontrada.")
        return self._build_simulation(updated)

    def delete_simulation(self, student_id: UUID, simulation_id: UUID) -> None:
        self._require_owned_simulation(student_id, simulation_id)
        self.repository.delete_simulation(simulation_id)

    def add_item(self, student_id: UUID, simulation_id: UUID, flow_discipline_id: UUID, semester: int) -> SimulationOut:
        simulation = self._require_owned_simulation(student_id, simulation_id)
        profile = self.repository.get_profile(student_id)
        flow_discipline = self.repository.get_flow_discipline(flow_discipline_id)
        if not flow_discipline or str(flow_discipline["fluxo_id"]) != str(profile["fluxo_id"]):
            raise HTTPException(status_code=400, detail="A disciplina não pertence ao fluxo curricular do aluno.")
        if any(str(item["fluxo_disciplina_id"]) == str(flow_discipline_id) for item in self.repository.list_simulation_items(simulation_id)):
            raise HTTPException(status_code=409, detail="Esta disciplina já está na simulação.")
        self.repository.add_simulation_item(simulation_id, flow_discipline_id, semester)
        return self._build_simulation(simulation)

    def update_item(self, student_id: UUID, simulation_id: UUID, flow_discipline_id: UUID, semester: int) -> SimulationOut:
        simulation = self._require_owned_simulation(student_id, simulation_id)
        updated = self.repository.update_simulation_item(simulation_id, flow_discipline_id, semester)
        if not updated:
            raise HTTPException(status_code=404, detail="Disciplina não encontrada nesta simulação.")
        return self._build_simulation(simulation)

    def delete_item(self, student_id: UUID, simulation_id: UUID, flow_discipline_id: UUID) -> SimulationOut:
        simulation = self._require_owned_simulation(student_id, simulation_id)
        items = self.repository.list_simulation_items(simulation_id)
        if not any(str(item["fluxo_disciplina_id"]) == str(flow_discipline_id) for item in items):
            raise HTTPException(status_code=404, detail="Disciplina não encontrada nesta simulação.")
        self.repository.delete_simulation_item(simulation_id, flow_discipline_id)
        return self._build_simulation(simulation)

    def validate_simulation(self, student_id: UUID, simulation_id: UUID) -> SimulationValidationOut:
        simulation = self._require_owned_simulation(student_id, simulation_id)
        profile = self.repository.get_profile(student_id)
        flow_id = UUID(profile["fluxo_id"])
        flow = self.repository.get_flow(flow_id)
        limit = int(flow.get("max_creditos_semestre", 24)) if flow else None
        items = self.repository.list_simulation_items(simulation_id)
        errors: list[str] = []
        credits_by_semester: dict[int, int] = {}
        selected_semesters = {str(item["fluxo_disciplina_id"]): int(item["semestre_simulado"]) for item in items}
        completed = {
            str(row["fluxo_disciplina_id"])
            for row in self.repository.list_student_progress(student_id)
            if row["status"] == "CONCLUIDA"
        }

        for item in items:
            flow_discipline_id = UUID(item["fluxo_disciplina_id"])
            flow_discipline = self.repository.get_flow_discipline(flow_discipline_id)
            if not flow_discipline or str(flow_discipline["fluxo_id"]) != str(flow_id):
                errors.append(f"A disciplina {flow_discipline_id} não pertence ao fluxo do aluno.")
                continue
            discipline = self.repository.get_discipline(UUID(flow_discipline["disciplina_id"]))
            semester = int(item["semestre_simulado"])
            credits_by_semester[semester] = credits_by_semester.get(semester, 0) + int((discipline or {}).get("creditos", 0))

            for prerequisite in self.repository.get_prerequisites(flow_id, flow_discipline_id):
                prerequisite_id = str(prerequisite["requisito_id"])
                prerequisite_semester = selected_semesters.get(prerequisite_id)
                if prerequisite_id not in completed and (prerequisite_semester is None or prerequisite_semester >= semester):
                    errors.append(
                        f"A disciplina {discipline.get('nome', flow_discipline_id) if discipline else flow_discipline_id} "
                        f"exige um pré-requisito concluído antes do {semester}º semestre simulado."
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
        )

    def list_catalog(self, student_id: UUID) -> list[DisciplineCatalogItem]:
        profile = self._require_student(student_id)
        flow_id = UUID(profile["fluxo_id"])
        progress = {str(row["fluxo_disciplina_id"]): row for row in self.repository.list_student_progress(student_id)}
        priorities = {str(row["fluxo_disciplina_id"]): row["peso"] for row in self.repository.list_priorities(student_id)}
        result = []
        for flow_discipline in self.repository.list_flow_disciplines(flow_id):
            flow_discipline_id = UUID(flow_discipline["id"])
            discipline = self.repository.get_discipline(UUID(flow_discipline["disciplina_id"]))
            if not discipline:
                continue
            prerequisites = self.repository.get_prerequisites(flow_id, flow_discipline_id)
            result.append(DisciplineCatalogItem(
                fluxo_disciplina_id=flow_discipline_id,
                fluxo_id=flow_id,
                disciplina_id=UUID(flow_discipline["disciplina_id"]),
                semestre=flow_discipline["semestre"],
                tipo=flow_discipline["tipo"],
                disciplina=discipline,
                pre_requisitos=[UUID(row["requisito_id"]) for row in prerequisites],
                areas=self.repository.list_areas_for_flow_discipline(flow_discipline_id),
                progresso=progress.get(str(flow_discipline_id), {}).get("status"),
                prioridade=priorities.get(str(flow_discipline_id)),
            ))
        return result

    def list_progress(self, student_id: UUID) -> list[StudentProgressOut]:
        self._require_student(student_id)
        result = []
        for row in self.repository.list_student_progress(student_id):
            flow_discipline = self.repository.get_flow_discipline(UUID(row["fluxo_disciplina_id"]))
            discipline = self.repository.get_discipline(UUID(flow_discipline["disciplina_id"])) if flow_discipline else None
            result.append(StudentProgressOut(**{**row, "disciplina": discipline}))
        return result

    def list_areas(self, student_id: UUID) -> list[AreaOut]:
        profile = self._require_student(student_id)
        return [AreaOut(**row) for row in self.repository.list_areas(UUID(profile["curso_id"]))]

    def list_priorities(self, student_id: UUID) -> list[PriorityOut]:
        profile = self._require_student(student_id)
        result = []
        for row in self.repository.list_priorities(student_id):
            flow_discipline = self.repository.get_flow_discipline(UUID(row["fluxo_disciplina_id"]))
            if not flow_discipline or str(flow_discipline["fluxo_id"]) != str(profile["fluxo_id"]):
                continue
            discipline = self.repository.get_discipline(UUID(flow_discipline["disciplina_id"]))
            result.append(PriorityOut(**{**row, "disciplina": discipline}))
        return result

    def set_priority(self, student_id: UUID, flow_discipline_id: UUID, weight: int) -> PriorityOut:
        profile = self._require_student(student_id)
        flow_discipline = self.repository.get_flow_discipline(flow_discipline_id)
        if not flow_discipline or str(flow_discipline["fluxo_id"]) != str(profile["fluxo_id"]):
            raise HTTPException(status_code=400, detail="A disciplina não pertence ao fluxo curricular do aluno.")
        row = self.repository.set_priority(student_id, flow_discipline_id, weight)
        discipline = self.repository.get_discipline(UUID(flow_discipline["disciplina_id"]))
        return PriorityOut(**{**row, "disciplina": discipline})

    def delete_priority(self, student_id: UUID, flow_discipline_id: UUID) -> None:
        profile = self._require_student(student_id)
        flow_discipline = self.repository.get_flow_discipline(flow_discipline_id)
        if not flow_discipline or str(flow_discipline["fluxo_id"]) != str(profile["fluxo_id"]):
            raise HTTPException(status_code=404, detail="Prioridade não encontrada.")
        self.repository.delete_priority(student_id, flow_discipline_id)

    def list_focus_areas(self, student_id: UUID) -> list[FocusOut]:
        self._require_student(student_id)
        result = []
        for row in self.repository.list_focus_areas(student_id):
            area = self.repository.get_area(UUID(row["area_id"]))
            result.append(FocusOut(**{**row, "area": area}))
        return result

    def add_focus_area(self, student_id: UUID, area_id: UUID) -> FocusOut:
        profile = self._require_student(student_id)
        area = self.repository.get_area(area_id)
        if not area or str(area["curso_id"]) != str(profile["curso_id"]):
            raise HTTPException(status_code=400, detail="A área de interesse não pertence ao curso do aluno.")
        row = self.repository.add_focus_area(student_id, area_id)
        return FocusOut(**{**row, "area": area})

    def delete_focus_area(self, student_id: UUID, area_id: UUID) -> None:
        self._require_student(student_id)
        if not self.repository.get_area(area_id):
            raise HTTPException(status_code=404, detail="Área de interesse não encontrada.")
        self.repository.delete_focus_area(student_id, area_id)

    def _build_simulation(self, simulation: dict) -> SimulationOut:
        items_out = []
        for item in self.repository.list_simulation_items(UUID(simulation["id"])):
            flow_discipline = self.repository.get_flow_discipline(UUID(item["fluxo_disciplina_id"]))
            discipline = self.repository.get_discipline(UUID(flow_discipline["disciplina_id"])) if flow_discipline else None
            flow_id = UUID(flow_discipline["fluxo_id"]) if flow_discipline else None
            prerequisites = self.repository.get_prerequisites(flow_id, UUID(item["fluxo_disciplina_id"])) if flow_id else []
            areas = self.repository.list_areas_for_flow_discipline(UUID(item["fluxo_disciplina_id"]))
            items_out.append({
                **item,
                "disciplina": discipline,
                "pre_requisitos": [row["requisito_id"] for row in prerequisites],
                "areas": areas,
            })
        return SimulationOut(**{**simulation, "itens": items_out})
