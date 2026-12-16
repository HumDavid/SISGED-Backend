from typing import Optional
from uuid import UUID

from fastapi import HTTPException, status
from postgrest.exceptions import APIError
from supabase import Client


class EnrollmentRepository:
    """Persistence layer for enrollment periods, offers and student enrollments."""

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

    # Profiles and flows
    def get_profile(self, user_id: UUID) -> Optional[dict]:
        response = self._execute(self.db.table("perfis").select("*").eq("id", str(user_id)).limit(1), "Erro ao consultar perfil")
        return self._first(response)

    def list_flows_by_course(self, course_id: UUID) -> list[dict]:
        response = self._execute(self.db.table("fluxos").select("id").eq("curso_id", str(course_id)), "Erro ao listar fluxos do curso")
        return self._many(response)

    def get_flow(self, flow_id: UUID) -> Optional[dict]:
        response = self._execute(self.db.table("fluxos").select("*").eq("id", str(flow_id)).limit(1), "Erro ao consultar fluxo")
        return self._first(response)

    def get_flow_discipline(self, flow_discipline_id: UUID) -> Optional[dict]:
        response = self._execute(self.db.table("fluxo_disciplinas").select("*").eq("id", str(flow_discipline_id)).limit(1), "Erro ao consultar disciplina do fluxo")
        return self._first(response)

    # Periods
    def create_period(self, data: dict) -> dict:
        response = self._execute(self.db.table("periodos_matricula").insert(data), "Erro ao criar período de matrícula")
        return self._first(response)

    def get_period(self, period_id: UUID) -> Optional[dict]:
        response = self._execute(self.db.table("periodos_matricula").select("*").eq("id", str(period_id)).limit(1), "Erro ao consultar período")
        return self._first(response)

    def list_periods(self, flow_id: UUID | None = None) -> list[dict]:
        query = self.db.table("periodos_matricula").select("*").order("data_inicio", desc=True)
        if flow_id:
            query = query.eq("fluxo_id", str(flow_id))
        return self._many(self._execute(query, "Erro ao listar períodos"))

    def set_period_started(self, period_id: UUID, started: bool) -> Optional[dict]:
        response = self._execute(self.db.table("periodos_matricula").update({"iniciado": started}).eq("id", str(period_id)), "Erro ao atualizar período")
        return self._first(response)

    # Offers and schedules
    def create_offer(self, period_id: UUID, flow_discipline_id: UUID) -> dict:
        response = self._execute(self.db.table("ofertas").insert({"periodo_id": str(period_id), "fluxo_disciplina_id": str(flow_discipline_id)}), "Erro ao criar oferta")
        return self._first(response)

    def get_offer(self, offer_id: UUID) -> Optional[dict]:
        response = self._execute(self.db.table("ofertas").select("*").eq("id", str(offer_id)).limit(1), "Erro ao consultar oferta")
        return self._first(response)

    def list_offers(self, period_id: UUID) -> list[dict]:
        response = self._execute(self.db.table("ofertas").select("*").eq("periodo_id", str(period_id)), "Erro ao listar ofertas")
        return self._many(response)

    def create_schedules(self, offer_id: UUID, schedules: list[dict]) -> list[dict]:
        if not schedules:
            return []
        rows = [{**item, "oferta_id": str(offer_id)} for item in schedules]
        response = self._execute(self.db.table("oferta_horarios").insert(rows), "Erro ao cadastrar horários da oferta")
        return self._many(response)

    def list_schedules(self, offer_id: UUID) -> list[dict]:
        response = self._execute(self.db.table("oferta_horarios").select("*").eq("oferta_id", str(offer_id)).order("dia_semana"), "Erro ao listar horários")
        return self._many(response)

    def delete_offer(self, offer_id: UUID) -> None:
        self._execute(self.db.table("ofertas").delete().eq("id", str(offer_id)), "Erro ao remover oferta")

    # Enrollments
    def get_enrollment(self, student_id: UUID, period_id: UUID) -> Optional[dict]:
        response = self._execute(self.db.table("matriculas").select("*").eq("aluno_id", str(student_id)).eq("periodo_id", str(period_id)).limit(1), "Erro ao consultar matrícula")
        return self._first(response)

    def get_enrollment_by_id(self, enrollment_id: UUID) -> Optional[dict]:
        response = self._execute(self.db.table("matriculas").select("*").eq("id", str(enrollment_id)).limit(1), "Erro ao consultar matrícula")
        return self._first(response)

    def create_enrollment(self, student_id: UUID, period_id: UUID) -> dict:
        response = self._execute(self.db.table("matriculas").insert({"aluno_id": str(student_id), "periodo_id": str(period_id), "status": "RASCUNHO"}), "Erro ao criar matrícula")
        return self._first(response)

    def list_enrollment_items(self, enrollment_id: UUID) -> list[dict]:
        response = self._execute(self.db.table("matricula_itens").select("*").eq("matricula_id", str(enrollment_id)), "Erro ao consultar itens da matrícula")
        return self._many(response)

    def add_enrollment_item(self, enrollment_id: UUID, offer_id: UUID) -> dict:
        response = self._execute(self.db.table("matricula_itens").insert({"matricula_id": str(enrollment_id), "oferta_id": str(offer_id)}), "Erro ao adicionar oferta à matrícula")
        return self._first(response)

    def remove_enrollment_item(self, enrollment_id: UUID, offer_id: UUID) -> None:
        self._execute(self.db.table("matricula_itens").delete().eq("matricula_id", str(enrollment_id)).eq("oferta_id", str(offer_id)), "Erro ao remover oferta da matrícula")

    def submit_enrollment(self, enrollment_id: UUID, submitted_at: str) -> Optional[dict]:
        response = self._execute(self.db.table("matriculas").update({"status": "ENVIADA", "enviada_em": submitted_at}).eq("id", str(enrollment_id)).eq("status", "RASCUNHO").select("*"), "Erro ao enviar matrícula")
        return self._first(response)

    # Data used to validate academic constraints
    def get_discipline(self, discipline_id: UUID) -> Optional[dict]:
        response = self._execute(self.db.table("disciplinas").select("*").eq("id", str(discipline_id)).limit(1), "Erro ao consultar disciplina")
        return self._first(response)

    def get_prerequisites(self, flow_id: UUID, flow_discipline_id: UUID) -> list[dict]:
        response = self._execute(self.db.table("pre_requisitos").select("requisito_id").eq("fluxo_id", str(flow_id)).eq("fluxo_disciplina_id", str(flow_discipline_id)), "Erro ao consultar pré-requisitos")
        return self._many(response)

    def get_student_progress(self, student_id: UUID) -> list[dict]:
        response = self._execute(self.db.table("progresso_aluno").select("fluxo_disciplina_id,status").eq("aluno_id", str(student_id)), "Erro ao consultar progresso do aluno")
        return self._many(response)


    def list_students_for_automatic_enrollment(
        self, flow_id: UUID, period_id: UUID, first_semester_ids: set[str]
    ) -> list[dict]:
        profiles = self._many(self._execute(
            self.db.table("perfis").select("id,fluxo_id,papel").eq("fluxo_id", str(flow_id)).eq("papel", "ALUNO"),
            "Erro ao listar alunos do fluxo",
        ))
        eligible = []
        for profile in profiles:
            student_id = UUID(profile["id"])
            progress = self.get_student_progress(student_id)
            if not progress:
                eligible.append(profile)
                continue
            # Permite retomar uma finalização interrompida antes de enviar a matrícula,
            # sem incluir alunos que já possuem histórico de outros semestres.
            enrollment = self.get_enrollment(student_id, period_id)
            progress_ids = {str(row["fluxo_disciplina_id"]) for row in progress}
            if (
                enrollment
                and enrollment.get("status") == "RASCUNHO"
                and progress_ids.issubset(first_semester_ids)
            ):
                eligible.append(profile)
        return eligible

    def list_flow_disciplines(self, flow_id: UUID, semester: int) -> list[dict]:
        response = self._execute(
            self.db.table("fluxo_disciplinas").select("*").eq("fluxo_id", str(flow_id)).eq("semestre", semester),
            "Erro ao listar disciplinas do semestre",
        )
        return self._many(response)

    def list_student_enrollments(self, student_id: UUID, period_id: UUID) -> Optional[dict]:
        return self.get_enrollment(student_id, period_id)

    def create_student_progress(self, student_id: UUID, flow_discipline_id: UUID) -> None:
        existing = self._execute(
            self.db.table("progresso_aluno").select("aluno_id").eq("aluno_id", str(student_id)).eq("fluxo_disciplina_id", str(flow_discipline_id)).limit(1),
            "Erro ao verificar progresso do aluno",
        )
        if self._first(existing):
            return
        self._execute(
            self.db.table("progresso_aluno").insert({
                "aluno_id": str(student_id),
                "fluxo_disciplina_id": str(flow_discipline_id),
                "status": "CURSANDO",
            }),
            "Erro ao registrar progresso acadêmico",
        )

    def get_offer_details(self, offer_id: UUID) -> Optional[dict]:
        offer = self.get_offer(offer_id)
        if not offer:
            return None
        flow_discipline = self.get_flow_discipline(UUID(offer["fluxo_disciplina_id"]))
        if flow_discipline:
            offer["disciplina"] = self.get_discipline(UUID(flow_discipline["disciplina_id"]))
            offer["fluxo_disciplina"] = flow_discipline
        offer["horarios"] = self.list_schedules(offer_id)
        return offer
