from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from fastapi import HTTPException
from postgrest.exceptions import APIError
from supabase import Client


class SimulationRepository:
    """Data access for student simulations and simulation preferences."""

    def __init__(self, db: Client):
        self.db = db

    @staticmethod
    def _first(response) -> Optional[dict]:
        return response.data[0] if response and response.data else None

    @staticmethod
    def _many(response) -> list[dict]:
        return response.data if response and response.data else []

    def _execute(self, operation, message: str):
        try:
            return operation.execute()
        except APIError as exc:
            if exc.code == "23505":
                raise HTTPException(status_code=409, detail="Já existe um registro com esses dados.")
            if exc.code == "23503":
                raise HTTPException(status_code=409, detail="A operação viola um vínculo existente no banco de dados.")
            if exc.code == "23514":
                raise HTTPException(status_code=400, detail="Os dados violam uma restrição do banco de dados.")
            raise HTTPException(status_code=500, detail=f"{message}: {exc.message}")

    # User and curriculum
    def get_profile(self, student_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("perfis").select("*").eq("id", str(student_id)).limit(1),
            "Erro ao consultar perfil",
        )
        return self._first(response)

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

    def get_prerequisites(self, flow_id: UUID, flow_discipline_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("pre_requisitos").select("requisito_id")
            .eq("fluxo_id", str(flow_id)).eq("fluxo_disciplina_id", str(flow_discipline_id)),
            "Erro ao consultar pré-requisitos",
        )
        return self._many(response)

    def list_areas_for_flow_discipline(self, flow_discipline_id: UUID) -> list[dict]:
        links = self._execute(
            self.db.table("fluxo_disciplina_areas").select("area_id")
            .eq("fluxo_disciplina_id", str(flow_discipline_id)),
            "Erro ao consultar áreas da disciplina",
        )
        result = []
        for link in self._many(links):
            area = self.get_area(UUID(link["area_id"]))
            if area:
                result.append(area)
        return result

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
            self.db.table("simulacoes").update({"nome": name, "atualizada_em": datetime.now(timezone.utc).isoformat()})
            .eq("id", str(simulation_id)).select("*"),
            "Erro ao atualizar simulação",
        )
        return self._first(response)

    def delete_simulation(self, simulation_id: UUID) -> None:
        self._execute(
            self.db.table("simulacoes").delete().eq("id", str(simulation_id)),
            "Erro ao excluir simulação",
        )

    def list_simulation_items(self, simulation_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("simulacao_itens").select("*").eq("simulacao_id", str(simulation_id)).order("semestre_simulado"),
            "Erro ao listar disciplinas da simulação",
        )
        return self._many(response)

    def add_simulation_item(self, simulation_id: UUID, flow_discipline_id: UUID, semester: int) -> dict:
        response = self._execute(
            self.db.table("simulacao_itens").insert({
                "simulacao_id": str(simulation_id),
                "fluxo_disciplina_id": str(flow_discipline_id),
                "semestre_simulado": semester,
            }),
            "Erro ao adicionar disciplina à simulação",
        )
        return self._first(response)

    def update_simulation_item(self, simulation_id: UUID, flow_discipline_id: UUID, semester: int) -> Optional[dict]:
        response = self._execute(
            self.db.table("simulacao_itens").update({"semestre_simulado": semester})
            .eq("simulacao_id", str(simulation_id))
            .eq("fluxo_disciplina_id", str(flow_discipline_id)).select("*"),
            "Erro ao atualizar disciplina na simulação",
        )
        return self._first(response)

    def delete_simulation_item(self, simulation_id: UUID, flow_discipline_id: UUID) -> None:
        self._execute(
            self.db.table("simulacao_itens").delete()
            .eq("simulacao_id", str(simulation_id))
            .eq("fluxo_disciplina_id", str(flow_discipline_id)),
            "Erro ao remover disciplina da simulação",
        )

    # Student's current progress
    def list_student_progress(self, student_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("progresso_aluno").select("*").eq("aluno_id", str(student_id)),
            "Erro ao consultar progresso do aluno",
        )
        return self._many(response)

    # Preferences used by a future path-planning algorithm
    def list_priorities(self, student_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("prioridades_aluno").select("*").eq("aluno_id", str(student_id)),
            "Erro ao listar prioridades do aluno",
        )
        return self._many(response)

    def set_priority(self, student_id: UUID, flow_discipline_id: UUID, weight: int) -> dict:
        response = self._execute(
            self.db.table("prioridades_aluno").upsert({
                "aluno_id": str(student_id),
                "fluxo_disciplina_id": str(flow_discipline_id),
                "peso": weight,
            }, on_conflict="aluno_id,fluxo_disciplina_id").select("*"),
            "Erro ao salvar prioridade",
        )
        return self._first(response)

    def delete_priority(self, student_id: UUID, flow_discipline_id: UUID) -> None:
        self._execute(
            self.db.table("prioridades_aluno").delete()
            .eq("aluno_id", str(student_id)).eq("fluxo_disciplina_id", str(flow_discipline_id)),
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
            self.db.table("foco_aluno").upsert({"aluno_id": str(student_id), "area_id": str(area_id)}, on_conflict="aluno_id,area_id"),
            "Erro ao adicionar área de foco",
        )
        return self._first(response)

    def delete_focus_area(self, student_id: UUID, area_id: UUID) -> None:
        self._execute(
            self.db.table("foco_aluno").delete()
            .eq("aluno_id", str(student_id)).eq("area_id", str(area_id)),
            "Erro ao remover área de foco",
        )
