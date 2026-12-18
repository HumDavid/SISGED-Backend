from typing import Optional
from uuid import UUID

from fastapi import HTTPException

from app.core.config import settings
from app.core.repository import BaseRepository


_OFFER_FIELDS = "*,horarios:oferta_horarios(*),fluxo_disciplina:fluxo_disciplinas(*,disciplina:disciplinas(*))"


class EnrollmentRepository(BaseRepository):
    """Persistence layer for enrollment periods, offers and student enrollments."""

    # Flows
    def list_flows_by_course(self, course_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("fluxos").select("id").eq("curso_id", str(course_id)),
            "Erro ao listar fluxos do curso",
        )
        return self._many(response)

    def get_flow(self, flow_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("fluxos").select("*").eq("id", str(flow_id)).limit(1),
            "Erro ao consultar fluxo",
        )
        return self._first(response)

    def get_flow_discipline(self, flow_discipline_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("fluxo_disciplinas").select("*").eq("id", str(flow_discipline_id)).limit(1),
            "Erro ao consultar disciplina do fluxo",
        )
        return self._first(response)

    def list_all_flow_disciplines(self, flow_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("fluxo_disciplinas").select("*").eq("fluxo_id", str(flow_id)),
            "Erro ao listar todas as disciplinas do fluxo",
        )
        return self._many(response)

    # Periods
    def create_period(self, data: dict) -> dict:
        response = self._execute(
            self.db.table("periodos_matricula").insert(data),
            "Erro ao criar período de matrícula",
        )
        return self._first(response)

    def get_period(self, period_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("periodos_matricula").select("*").eq("id", str(period_id)).limit(1),
            "Erro ao consultar período",
        )
        return self._first(response)

    def list_periods(self, flow_id: UUID | None = None) -> list[dict]:
        query = self.db.table("periodos_matricula").select("*").order("data_inicio", desc=True)
        if flow_id:
            query = query.eq("fluxo_id", str(flow_id))
        return self._many(self._execute(query, "Erro ao listar períodos"))

    def has_other_open_period(self, flow_id: UUID, exclude_period_id: UUID) -> bool:
        periods = self.list_periods(flow_id)
        return any(
            str(p["id"]) != str(exclude_period_id)
            and bool(p.get("iniciado"))
            and not p.get("finalizado_em")
            for p in periods
        )

    def _rpc_row(self, name: str, args: dict, message: str) -> dict:
        response = self._execute(self.db.rpc(name, args), message)
        row = self._first(response)
        if not row:
            raise HTTPException(status_code=409, detail="A operação não foi confirmada. Atualize os dados.")
        return row

    def change_period_state(self, period_id: UUID, started: bool) -> dict:
        return self._rpc_row(
            "alterar_estado_periodo_atomico",
            {"p_periodo_id": str(period_id), "p_iniciar": started, "p_fuso": settings.APP_TIMEZONE},
            "Erro ao alterar o estado do período",
        )

    def unschedule_period(self, period_id: UUID) -> dict:
        return self._rpc_row(
            "desagendar_periodo", {"p_periodo_id": str(period_id), "p_fuso": settings.APP_TIMEZONE},
            "Erro ao cancelar o agendamento",
        )

    def update_period(self, period_id: UUID, data: dict) -> Optional[dict]:
        response = self._execute(
            self.db.table("periodos_matricula")
            .update(data)
            .eq("id", str(period_id))
            .eq("iniciado", False)
            .is_("finalizado_em", "null"),
            "Erro ao atualizar período de matrícula",
        )
        return self._first(response)

    # Offers and schedules
    def save_offer(
        self, period_id: UUID, flow_discipline_id: UUID, schedules: list[dict], offer_id: UUID | None = None,
    ) -> dict:
        offer = self._rpc_row(
            "alterar_oferta_atomica",
            {
                "p_periodo_id": str(period_id),
                "p_fluxo_disciplina_id": str(flow_discipline_id),
                "p_oferta_id": str(offer_id) if offer_id else None,
                "p_horarios": schedules,
                "p_excluir": False,
            },
            "Erro ao salvar a oferta e seus horários",
        )
        saved = self.list_offers_by_ids([UUID(str(offer["id"]))])
        if not saved:
            raise HTTPException(status_code=409, detail="A oferta foi removida. Atualize a lista de ofertas.")
        return self.enrich_offers(saved)[0]

    def delete_offer(self, period_id: UUID, offer_id: UUID) -> None:
        self._rpc_row(
            "alterar_oferta_atomica",
            {
                "p_periodo_id": str(period_id), "p_oferta_id": str(offer_id),
                "p_fluxo_disciplina_id": None, "p_horarios": [], "p_excluir": True,
            },
            "Erro ao excluir a oferta",
        )

    def get_offer(self, offer_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("ofertas").select("*").eq("id", str(offer_id)).limit(1),
            "Erro ao consultar oferta",
        )
        return self._first(response)

    def list_offers(self, period_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("ofertas").select(_OFFER_FIELDS).eq("periodo_id", str(period_id)),
            "Erro ao listar ofertas",
        )
        return self._many(response)

    def list_offers_by_ids(self, offer_ids: list[UUID]) -> list[dict]:
        if not offer_ids:
            return []
        response = self._execute(
            self.db.table("ofertas").select(_OFFER_FIELDS).in_("id", [str(item) for item in offer_ids]),
            "Erro ao consultar ofertas em lote",
        )
        return self._many(response)

    # Enrollments
    def get_enrollment(self, student_id: UUID, period_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("matriculas")
            .select("*")
            .eq("aluno_id", str(student_id))
            .eq("periodo_id", str(period_id))
            .limit(1),
            "Erro ao consultar matrícula",
        )
        return self._first(response)

    def save_enrollment(
        self, student_id: UUID, period_id: UUID, action: str, expected: list[UUID], selected: list[UUID],
    ) -> dict:
        return self._rpc_row(
            "salvar_matricula_atomica",
            {
                "p_aluno_id": str(student_id), "p_periodo_id": str(period_id), "p_acao": action,
                "p_esperadas": [str(oid) for oid in expected], "p_ofertas": [str(oid) for oid in selected],
                "p_fuso": settings.APP_TIMEZONE,
            },
            "Erro ao salvar a matrícula",
        )

    def list_enrollment_items(self, enrollment_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("matricula_itens").select("*").eq("matricula_id", str(enrollment_id)),
            "Erro ao consultar itens da matrícula",
        )
        return self._many(response)

    def list_enrollments_by_period(self, period_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("matriculas").select("*").eq("periodo_id", str(period_id)),
            "Erro ao listar matrículas do período",
        )
        return self._many(response)

    def list_enrollment_items_by_enrollments(self, enrollment_ids: list[UUID]) -> list[dict]:
        if not enrollment_ids:
            return []
        response = self._execute(
            self.db.table("matricula_itens")
            .select("*")
            .in_("matricula_id", [str(item) for item in enrollment_ids]),
            "Erro ao listar itens das matrículas em lote",
        )
        return self._many(response)

    # Academic constraints & student preferences (batch-friendly)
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

    def list_areas(self, course_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("areas_interesse").select("*").eq("curso_id", str(course_id)).order("nome"),
            "Erro ao listar áreas de interesse",
        )
        return self._many(response)

    def get_student_progress(self, student_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("progresso_aluno")
            .select("fluxo_disciplina_id,status")
            .eq("aluno_id", str(student_id)),
            "Erro ao consultar progresso do aluno",
        )
        return self._many(response)

    def list_priorities(self, student_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("prioridades_aluno").select("*").eq("aluno_id", str(student_id)),
            "Erro ao listar prioridades do aluno",
        )
        return self._many(response)

    def list_focus_areas(self, student_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("foco_aluno").select("*").eq("aluno_id", str(student_id)),
            "Erro ao listar focos do aluno",
        )
        return self._many(response)

    @staticmethod
    def enrich_offers(offers: list[dict]) -> list[dict]:
        """Normaliza os relacionamentos retornados na própria consulta do PostgREST."""
        result = []
        for offer in offers:
            fd = offer.get("fluxo_disciplina") or {}
            result.append({
                **offer,
                "disciplina": fd.get("disciplina"),
                "semestre": fd.get("semestre"),
                "tipo": fd.get("tipo"),
            })
        return result
