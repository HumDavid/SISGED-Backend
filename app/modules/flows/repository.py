from typing import Optional
from uuid import UUID

from fastapi import HTTPException, status
from postgrest.exceptions import APIError
from supabase import Client


class FlowRepository:
    """Persistence operations for flows and their related curriculum records."""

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
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Já existe um registro com esses dados.")
            if exc.code == "23503":
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A operação viola um vínculo existente no banco de dados.")
            if exc.code == "23514":
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Os dados violam uma restrição do banco de dados.")
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"{message}: {exc.message}")

    # Profiles and course scope
    def get_profile(self, user_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("perfis").select("*").eq("id", str(user_id)).limit(1),
            "Erro ao consultar perfil",
        )
        return self._first(response)

    # Root entity: one curricular version/plan belonging to one course
    def list_flows(self, course_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("fluxos").select("*").eq("curso_id", str(course_id)).order("nome"),
            "Erro ao listar fluxos curriculares",
        )
        return self._many(response)

    def list_published_flows(self, course_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("fluxos")
            .select("id, nome")
            .eq("curso_id", str(course_id))
            .eq("status", "PUBLICADO")
            .order("nome"),
            "Erro ao listar fluxos publicados do curso",
        )
        return self._many(response)

    def get_flow(self, flow_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("fluxos").select("*").eq("id", str(flow_id)).limit(1),
            "Erro ao consultar fluxo curricular",
        )
        return self._first(response)

    def create_flow(self, data: dict) -> dict:
        response = self._execute(
            self.db.table("fluxos").insert(data).select("*"),
            "Erro ao criar fluxo curricular",
        )
        return self._first(response)

    def delete_flow(self, flow_id: UUID) -> None:
        self._execute(
            self.db.table("fluxos").delete().eq("id", str(flow_id)),
            "Erro ao excluir fluxo curricular",
        )

    def update_flow(self, flow_id: UUID, data: dict) -> Optional[dict]:
        response = self._execute(
            self.db.table("fluxos").update(data).eq("id", str(flow_id)).select("*"),
            "Erro ao atualizar fluxo curricular",
        )
        return self._first(response)

    def update_flow_status(self, flow_id: UUID, flow_status: str) -> Optional[dict]:
        response = self._execute(
            self.db.table("fluxos").update({"status": flow_status}).eq("id", str(flow_id)).select("*"),
            "Erro ao alterar status do fluxo curricular",
        )
        return self._first(response)

    # Course catalog: disciplines are not themselves part of a flow
    def list_course_disciplines(self, course_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("disciplinas").select("*").eq("curso_id", str(course_id)).order("nome"),
            "Erro ao listar disciplinas do curso",
        )
        return self._many(response)

    def get_discipline(self, discipline_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("disciplinas").select("*").eq("id", str(discipline_id)).limit(1),
            "Erro ao consultar disciplina do catálogo",
        )
        return self._first(response)

    def create_discipline(self, data: dict) -> dict:
        response = self._execute(
            self.db.table("disciplinas").insert(data),
            "Erro ao criar disciplina",
        )
        return self._first(response)

    def update_discipline(self, discipline_id: UUID, data: dict) -> Optional[dict]:
        response = self._execute(
            self.db.table("disciplinas").update(data).eq("id", str(discipline_id)),
            "Erro ao atualizar disciplina",
        )
        return self._first(response)

    def delete_discipline(self, discipline_id: UUID) -> None:
        self._execute(
            self.db.table("disciplinas").delete().eq("id", str(discipline_id)),
            "Erro ao excluir disciplina",
        )

    def list_flows_using_discipline(self, discipline_id: UUID) -> list[dict]:
        links = self._many(self._execute(
            self.db.table("fluxo_disciplinas").select("fluxo_id").eq("disciplina_id", str(discipline_id)),
            "Erro ao consultar uso da disciplina",
        ))
        if not links:
            return []
        response = self._execute(
            self.db.table("fluxos").select("nome,status").in_("id", [link["fluxo_id"] for link in links]),
            "Erro ao consultar uso da disciplina",
        )
        return self._many(response)

    # Association between a flow and a discipline
    def list_flow_disciplines(self, flow_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("fluxo_disciplinas").select("*").eq("fluxo_id", str(flow_id)).order("semestre"),
            "Erro ao listar disciplinas do fluxo",
        )
        return self._many(response)

    def get_flow_discipline(self, flow_discipline_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("fluxo_disciplinas").select("*").eq("id", str(flow_discipline_id)).limit(1),
            "Erro ao consultar disciplina vinculada ao fluxo",
        )
        return self._first(response)

    def add_flow_discipline(self, data: dict) -> dict:
        response = self._execute(
            self.db.table("fluxo_disciplinas").insert(data).select("*"),
            "Erro ao adicionar disciplina ao fluxo",
        )
        return self._first(response)

    def update_flow_discipline(self, flow_discipline_id: UUID, data: dict) -> Optional[dict]:
        response = self._execute(
            self.db.table("fluxo_disciplinas").update(data).eq("id", str(flow_discipline_id)).select("*"),
            "Erro ao atualizar disciplina do fluxo",
        )
        return self._first(response)

    def delete_flow_discipline(self, flow_discipline_id: UUID) -> None:
        self._execute(
            self.db.table("fluxo_disciplinas").delete().eq("id", str(flow_discipline_id)),
            "Erro ao remover disciplina do fluxo",
        )

    # Prerequisites: requirement IDs point to other fluxo_disciplinas rows
    def list_prerequisites(self, flow_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("pre_requisitos").select("*").eq("fluxo_id", str(flow_id)),
            "Erro ao listar pré-requisitos do fluxo",
        )
        return self._many(response)

    def add_prerequisite(self, flow_id: UUID, flow_discipline_id: UUID, prerequisite_id: UUID) -> dict:
        response = self._execute(
            self.db.table("pre_requisitos").insert({
                "fluxo_id": str(flow_id),
                "fluxo_disciplina_id": str(flow_discipline_id),
                "requisito_id": str(prerequisite_id),
            }).select("*"),
            "Erro ao adicionar pré-requisito",
        )
        return self._first(response)

    def delete_prerequisite(self, flow_id: UUID, flow_discipline_id: UUID, prerequisite_id: UUID) -> None:
        self._execute(
            self.db.table("pre_requisitos").delete()
            .eq("fluxo_id", str(flow_id))
            .eq("fluxo_disciplina_id", str(flow_discipline_id))
            .eq("requisito_id", str(prerequisite_id)),
            "Erro ao remover pré-requisito",
        )

    # Areas are course-level entities; this table only associates them with a flow discipline
    def list_course_areas(self, course_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("areas_interesse").select("*").eq("curso_id", str(course_id)).order("nome"),
            "Erro ao listar áreas de interesse do curso",
        )
        return self._many(response)

    def get_area(self, area_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("areas_interesse").select("*").eq("id", str(area_id)).limit(1),
            "Erro ao consultar área de interesse",
        )
        return self._first(response)

    def list_discipline_areas(self, flow_discipline_id: UUID) -> list[dict]:
        links = self._execute(
            self.db.table("fluxo_disciplina_areas").select("area_id")
            .eq("fluxo_disciplina_id", str(flow_discipline_id)),
            "Erro ao consultar áreas vinculadas à disciplina",
        )
        result = []
        for link in self._many(links):
            area = self.get_area(UUID(link["area_id"]))
            if area:
                result.append(area)
        return result

    def add_discipline_area(self, flow_discipline_id: UUID, area_id: UUID) -> dict:
        response = self._execute(
            self.db.table("fluxo_disciplina_areas").insert({
                "fluxo_disciplina_id": str(flow_discipline_id),
                "area_id": str(area_id),
            }).select("*"),
            "Erro ao associar área à disciplina do fluxo",
        )
        return self._first(response)

    def delete_discipline_area(self, flow_discipline_id: UUID, area_id: UUID) -> None:
        self._execute(
            self.db.table("fluxo_disciplina_areas").delete()
            .eq("fluxo_disciplina_id", str(flow_discipline_id))
            .eq("area_id", str(area_id)),
            "Erro ao remover área da disciplina do fluxo",
        )
