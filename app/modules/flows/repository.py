from typing import Optional
from uuid import UUID

from app.core.repository import BaseRepository


class FlowRepository(BaseRepository):
    """Persistence operations for flows and their related curriculum records."""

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
            .eq("eh_modelo_base", False)
            .order("nome"),
            "Erro ao listar fluxos publicados do curso",
        )
        return self._many(response)

    def list_base_flows(self) -> list[dict]:
        response = self._execute(
            self.db.table("fluxos")
            .select("*")
            .eq("eh_modelo_base", True)
            .order("nome"),
            "Erro ao listar modelos base de fluxo",
        )
        return self._many(response)

    def list_courses_by_ids(self, course_ids: list[UUID]) -> list[dict]:
        if not course_ids:
            return []
        response = self._execute(
            self.db.table("cursos")
            .select("id, nome, codigo")
            .in_("id", [str(item) for item in course_ids]),
            "Erro ao consultar cursos dos modelos base",
        )
        return self._many(response)

    def get_flow(self, flow_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("fluxos").select("*").eq("id", str(flow_id)).limit(1),
            "Erro ao consultar fluxo curricular",
        )
        return self._first(response)

    def has_linked_students_or_periods(self, flow_id: UUID) -> bool:
        students = self._execute(
            self.db.table("perfis").select("id").eq("fluxo_id", str(flow_id)).limit(1),
            "Erro ao verificar alunos vinculados ao fluxo",
        )
        if self._first(students):
            return True
        periods = self._execute(
            self.db.table("periodos_matricula").select("id").eq("fluxo_id", str(flow_id)).limit(1),
            "Erro ao verificar períodos vinculados ao fluxo",
        )
        return bool(self._first(periods))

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

    # Course catalog
    def list_course_disciplines(self, course_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("disciplinas").select("*").eq("curso_id", str(course_id)).order("nome"),
            "Erro ao listar disciplinas do curso",
        )
        return self._many(response)

    def list_disciplines_by_ids(self, discipline_ids: list[UUID]) -> list[dict]:
        if not discipline_ids:
            return []
        response = self._execute(
            self.db.table("disciplinas").select("*").in_("id", [str(item) for item in discipline_ids]),
            "Erro ao consultar disciplinas do catálogo em lote",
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
        links = self._many(
            self._execute(
                self.db.table("fluxo_disciplinas").select("fluxo_id").eq("disciplina_id", str(discipline_id)),
                "Erro ao consultar uso da disciplina",
            )
        )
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

    def list_flow_disciplines_by_flows(self, flow_ids: list[UUID]) -> list[dict]:
        if not flow_ids:
            return []
        response = self._execute(
            self.db.table("fluxo_disciplinas")
            .select("*")
            .in_("fluxo_id", [str(item) for item in flow_ids])
            .order("semestre"),
            "Erro ao listar disciplinas dos fluxos em lote",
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

    def add_flow_disciplines_batch(self, rows: list[dict]) -> list[dict]:
        if not rows:
            return []
        response = self._execute(
            self.db.table("fluxo_disciplinas").insert(rows).select("*"),
            "Erro ao copiar disciplinas para o novo fluxo",
        )
        return self._many(response)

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

    # Prerequisites
    def list_prerequisites(self, flow_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("pre_requisitos").select("*").eq("fluxo_id", str(flow_id)),
            "Erro ao listar pré-requisitos do fluxo",
        )
        return self._many(response)

    def list_prerequisites_by_flows(self, flow_ids: list[UUID]) -> list[dict]:
        if not flow_ids:
            return []
        response = self._execute(
            self.db.table("pre_requisitos").select("*").in_("fluxo_id", [str(item) for item in flow_ids]),
            "Erro ao listar pré-requisitos em lote",
        )
        return self._many(response)

    def add_prerequisite(self, flow_id: UUID, flow_discipline_id: UUID, prerequisite_id: UUID) -> dict:
        response = self._execute(
            self.db.table("pre_requisitos")
            .insert(
                {
                    "fluxo_id": str(flow_id),
                    "fluxo_disciplina_id": str(flow_discipline_id),
                    "requisito_id": str(prerequisite_id),
                }
            )
            .select("*"),
            "Erro ao adicionar pré-requisito",
        )
        return self._first(response)

    def add_prerequisites_batch(self, rows: list[dict]) -> list[dict]:
        if not rows:
            return []
        response = self._execute(
            self.db.table("pre_requisitos").insert(rows).select("*"),
            "Erro ao copiar pré-requisitos em lote",
        )
        return self._many(response)

    def delete_prerequisite(self, flow_id: UUID, flow_discipline_id: UUID, prerequisite_id: UUID) -> None:
        self._execute(
            self.db.table("pre_requisitos")
            .delete()
            .eq("fluxo_id", str(flow_id))
            .eq("fluxo_disciplina_id", str(flow_discipline_id))
            .eq("requisito_id", str(prerequisite_id)),
            "Erro ao remover pré-requisito",
        )

    # Interest areas
    def list_course_areas(self, course_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("areas_interesse").select("*").eq("curso_id", str(course_id)).order("nome"),
            "Erro ao listar áreas de interesse do curso",
        )
        return self._many(response)

    def create_area(self, course_id: UUID, name: str) -> dict:
        response = self._execute(
            self.db.table("areas_interesse")
            .insert({"curso_id": str(course_id), "nome": name.strip()})
            .select("*"),
            "Erro ao criar área de interesse",
            unique_detail="Já existe uma área de interesse com esse nome neste curso.",
        )
        return self._first(response)  # type: ignore[return-value]

    def update_area(self, area_id: UUID, name: str) -> Optional[dict]:
        response = self._execute(
            self.db.table("areas_interesse")
            .update({"nome": name.strip()})
            .eq("id", str(area_id))
            .select("*"),
            "Erro ao atualizar área de interesse",
            unique_detail="Já existe uma área de interesse com esse nome neste curso.",
        )
        return self._first(response)

    def delete_area(self, area_id: UUID) -> None:
        self._execute(
            self.db.table("areas_interesse").delete().eq("id", str(area_id)),
            "Erro ao excluir área de interesse",
        )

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

    def list_discipline_area_links(self, flow_discipline_ids: list[UUID]) -> list[dict]:
        if not flow_discipline_ids:
            return []
        response = self._execute(
            self.db.table("fluxo_disciplina_areas")
            .select("fluxo_disciplina_id, area_id")
            .in_("fluxo_disciplina_id", [str(item) for item in flow_discipline_ids]),
            "Erro ao consultar vínculos de áreas das disciplinas em lote",
        )
        return self._many(response)

    def list_discipline_areas(self, flow_discipline_id: UUID) -> list[dict]:
        links = self.list_discipline_area_links([flow_discipline_id])
        area_ids = [UUID(str(link["area_id"])) for link in links]
        return self.list_areas_by_ids(area_ids)

    def add_discipline_area(self, flow_discipline_id: UUID, area_id: UUID) -> dict:
        response = self._execute(
            self.db.table("fluxo_disciplina_areas")
            .insert(
                {
                    "fluxo_disciplina_id": str(flow_discipline_id),
                    "area_id": str(area_id),
                }
            )
            .select("*"),
            "Erro ao associar área à disciplina do fluxo",
        )
        return self._first(response)

    def add_discipline_areas_batch(self, rows: list[dict]) -> list[dict]:
        if not rows:
            return []
        response = self._execute(
            self.db.table("fluxo_disciplina_areas").insert(rows).select("*"),
            "Erro ao copiar áreas das disciplinas em lote",
        )
        return self._many(response)

    def delete_discipline_area(self, flow_discipline_id: UUID, area_id: UUID) -> None:
        self._execute(
            self.db.table("fluxo_disciplina_areas")
            .delete()
            .eq("fluxo_disciplina_id", str(flow_discipline_id))
            .eq("area_id", str(area_id)),
            "Erro ao remover área da disciplina do fluxo",
        )
