from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from app.core.repository import BaseRepository


class SimulationRepository(BaseRepository):
    """Data access for student simulations and simulation preferences."""

    # Curriculum
    def get_flow(self, flow_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("fluxos").select("*").eq("id", str(flow_id)).limit(1),
            "Erro ao consultar fluxo curricular",
        )
        return self._first(response)

    def list_flow_disciplines(self, flow_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("fluxo_disciplinas").select("*").eq("fluxo_id", str(flow_id)).order("semestre"),
            "Erro ao listar disciplinas do fluxo",
        )
        return self._many(response)

    def list_flow_disciplines_by_ids(self, flow_discipline_ids: list[UUID]) -> list[dict]:
        if not flow_discipline_ids:
            return []
        response = self._execute(
            self.db.table("fluxo_disciplinas")
            .select("*")
            .in_("id", [str(item) for item in flow_discipline_ids]),
            "Erro ao consultar disciplinas do fluxo em lote",
        )
        return self._many(response)

    def get_flow_discipline(self, flow_discipline_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("fluxo_disciplinas").select("*").eq("id", str(flow_discipline_id)).limit(1),
            "Erro ao consultar disciplina do fluxo",
        )
        return self._first(response)

    def get_discipline(self, discipline_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("disciplinas").select("*").eq("id", str(discipline_id)).limit(1),
            "Erro ao consultar disciplina",
        )
        return self._first(response)

    def list_disciplines_by_ids(self, discipline_ids: list[UUID]) -> list[dict]:
        if not discipline_ids:
            return []
        response = self._execute(
            self.db.table("disciplinas").select("*").in_("id", [str(item) for item in discipline_ids]),
            "Erro ao consultar disciplinas em lote",
        )
        return self._many(response)

    def get_prerequisites(self, flow_id: UUID, flow_discipline_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("pre_requisitos")
            .select("requisito_id")
            .eq("fluxo_id", str(flow_id))
            .eq("fluxo_disciplina_id", str(flow_discipline_id)),
            "Erro ao consultar pré-requisitos",
        )
        return self._many(response)

    def list_prerequisites_by_flow(self, flow_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("pre_requisitos")
            .select("fluxo_disciplina_id, requisito_id")
            .eq("fluxo_id", str(flow_id)),
            "Erro ao listar pré-requisitos do fluxo",
        )
        return self._many(response)

    def list_discipline_area_links(self, flow_discipline_ids: list[UUID]) -> list[dict]:
        if not flow_discipline_ids:
            return []
        response = self._execute(
            self.db.table("fluxo_disciplina_areas")
            .select("fluxo_disciplina_id, area_id")
            .in_("fluxo_disciplina_id", [str(item) for item in flow_discipline_ids]),
            "Erro ao consultar áreas das disciplinas em lote",
        )
        return self._many(response)

    def list_areas_by_ids(self, area_ids: list[UUID]) -> list[dict]:
        if not area_ids:
            return []
        response = self._execute(
            self.db.table("areas_interesse").select("*").in_("id", [str(item) for item in area_ids]),
            "Erro ao consultar áreas de interesse em lote",
        )
        return self._many(response)

    def get_area(self, area_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("areas_interesse").select("*").eq("id", str(area_id)).limit(1),
            "Erro ao consultar área de interesse",
        )
        return self._first(response)

    def list_areas(self, course_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("areas_interesse").select("*").eq("curso_id", str(course_id)).order("nome"),
            "Erro ao listar áreas de interesse",
        )
        return self._many(response)

    # Simulations
    def list_simulations(self, student_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("simulacoes").select("*").eq("aluno_id", str(student_id)).order("atualizada_em", desc=True),
            "Erro ao listar simulações",
        )
        return self._many(response)

    def get_simulation(self, simulation_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("simulacoes").select("*").eq("id", str(simulation_id)).limit(1),
            "Erro ao consultar simulação",
        )
        return self._first(response)

    def create_simulation(self, student_id: UUID, name: str) -> dict:
        response = self._execute(
            self.db.table("simulacoes").insert({"aluno_id": str(student_id), "nome": name}),
            "Erro ao criar simulação",
        )
        return self._first(response)

    def update_simulation(self, simulation_id: UUID, name: str) -> Optional[dict]:
        response = self._execute(
            self.db.table("simulacoes")
            .update({"nome": name, "atualizada_em": datetime.now(timezone.utc).isoformat()})
            .eq("id", str(simulation_id))
            .select("*"),
            "Erro ao atualizar simulação",
        )
        return self._first(response)

    def touch_simulation(self, simulation_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("simulacoes")
            .update({"atualizada_em": datetime.now(timezone.utc).isoformat()})
            .eq("id", str(simulation_id))
            .select("*"),
            "Erro ao atualizar data da simulação",
        )
        return self._first(response)

    def delete_simulation(self, simulation_id: UUID) -> None:
        self._execute(
            self.db.table("simulacoes").delete().eq("id", str(simulation_id)),
            "Erro ao excluir simulação",
        )

    def list_simulation_items(self, simulation_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("simulacao_itens")
            .select("*")
            .eq("simulacao_id", str(simulation_id))
            .order("semestre_simulado"),
            "Erro ao listar disciplinas da simulação",
        )
        return self._many(response)

    def list_simulation_items_by_simulations(self, simulation_ids: list[UUID]) -> list[dict]:
        if not simulation_ids:
            return []
        response = self._execute(
            self.db.table("simulacao_itens")
            .select("*")
            .in_("simulacao_id", [str(item) for item in simulation_ids])
            .order("semestre_simulado"),
            "Erro ao listar disciplinas das simulações em lote",
        )
        return self._many(response)

    def add_simulation_item(self, simulation_id: UUID, flow_discipline_id: UUID, semester: int) -> dict:
        response = self._execute(
            self.db.table("simulacao_itens").insert(
                {
                    "simulacao_id": str(simulation_id),
                    "fluxo_disciplina_id": str(flow_discipline_id),
                    "semestre_simulado": semester,
                }
            ),
            "Erro ao adicionar disciplina à simulação",
        )
        return self._first(response)

    def add_simulation_items_batch(self, simulation_id: UUID, items: list[tuple[UUID, int]]) -> list[dict]:
        if not items:
            return []
        payload = [
            {
                "simulacao_id": str(simulation_id),
                "fluxo_disciplina_id": str(fd_id),
                "semestre_simulado": sem,
            }
            for fd_id, sem in items
        ]
        response = self._execute(
            self.db.table("simulacao_itens").insert(payload).select("*"),
            "Erro ao salvar disciplinas da simulação em lote",
        )
        return self._many(response)

    def update_simulation_item(self, simulation_id: UUID, flow_discipline_id: UUID, semester: int) -> Optional[dict]:
        response = self._execute(
            self.db.table("simulacao_itens")
            .update({"semestre_simulado": semester})
            .eq("simulacao_id", str(simulation_id))
            .eq("fluxo_disciplina_id", str(flow_discipline_id))
            .select("*"),
            "Erro ao atualizar disciplina na simulação",
        )
        return self._first(response)

    def delete_simulation_item(self, simulation_id: UUID, flow_discipline_id: UUID) -> None:
        self._execute(
            self.db.table("simulacao_itens")
            .delete()
            .eq("simulacao_id", str(simulation_id))
            .eq("fluxo_disciplina_id", str(flow_discipline_id)),
            "Erro ao remover disciplina da simulação",
        )

    def clear_simulation_items(self, simulation_id: UUID) -> None:
        self._execute(
            self.db.table("simulacao_itens")
            .delete()
            .eq("simulacao_id", str(simulation_id)),
            "Erro ao limpar disciplinas da simulação",
        )

    # Student's current progress
    def list_student_progress(self, student_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("progresso_aluno").select("*").eq("aluno_id", str(student_id)),
            "Erro ao consultar progresso do aluno",
        )
        return self._many(response)

    # Preferences
    def list_priorities(self, student_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("prioridades_aluno").select("*").eq("aluno_id", str(student_id)),
            "Erro ao listar prioridades do aluno",
        )
        return self._many(response)

    def set_priority(self, student_id: UUID, flow_discipline_id: UUID, weight: int) -> dict:
        response = self._execute(
            self.db.table("prioridades_aluno")
            .upsert(
                {
                    "aluno_id": str(student_id),
                    "fluxo_disciplina_id": str(flow_discipline_id),
                    "peso": weight,
                },
                on_conflict="aluno_id,fluxo_disciplina_id",
            )
            .select("*"),
            "Erro ao salvar prioridade",
        )
        return self._first(response)

    def delete_priority(self, student_id: UUID, flow_discipline_id: UUID) -> None:
        self._execute(
            self.db.table("prioridades_aluno")
            .delete()
            .eq("aluno_id", str(student_id))
            .eq("fluxo_disciplina_id", str(flow_discipline_id)),
            "Erro ao remover prioridade",
        )

    def list_focus_areas(self, student_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("foco_aluno").select("*").eq("aluno_id", str(student_id)),
            "Erro ao listar focos do aluno",
        )
        return self._many(response)

    def add_focus_area(self, student_id: UUID, area_id: UUID) -> dict:
        response = self._execute(
            self.db.table("foco_aluno").upsert(
                {"aluno_id": str(student_id), "area_id": str(area_id)},
                on_conflict="aluno_id,area_id",
            ),
            "Erro ao adicionar área de foco",
        )
        return self._first(response)

    def delete_focus_area(self, student_id: UUID, area_id: UUID) -> None:
        self._execute(
            self.db.table("foco_aluno")
            .delete()
            .eq("aluno_id", str(student_id))
            .eq("area_id", str(area_id)),
            "Erro ao remover área de foco",
        )
