from datetime import date, datetime, timezone
from uuid import UUID

from fastapi import HTTPException, status

from app.modules.matricula.repository import EnrollmentRepository
from app.modules.matricula.schemas import EnrollmentOut, EnrollmentPeriodOut, OfferOut


class EnrollmentService:
    def __init__(self, repository: EnrollmentRepository):
        self.repository = repository

    def _require_profile(self, user_id: UUID, role: str | None = None) -> dict:
        profile = self.repository.get_profile(user_id)
        if not profile:
            raise HTTPException(status_code=404, detail="Perfil do usuário não encontrado.")
        if role and profile.get("papel") != role:
            raise HTTPException(status_code=403, detail="Você não possui permissão para esta operação.")
        if profile.get("papel") == "COORDENADOR" and not profile.get("aprovado"):
            raise HTTPException(status_code=403, detail="O cadastro do coordenador ainda não foi aprovado.")
        return profile

    def _require_coordinator_flow(self, user_id: UUID, flow_id: UUID) -> tuple[dict, dict]:
        profile = self._require_profile(user_id, "COORDENADOR")
        flow = self.repository.get_flow(flow_id)
        if not flow:
            raise HTTPException(status_code=404, detail="Fluxo não encontrado.")
        if str(flow.get("curso_id")) != str(profile.get("curso_id")):
            raise HTTPException(status_code=403, detail="O fluxo não pertence ao curso do coordenador.")
        return profile, flow

    def _require_period(self, period_id: UUID) -> dict:
        period = self.repository.get_period(period_id)
        if not period:
            raise HTTPException(status_code=404, detail="Período de matrícula não encontrado.")
        return period

    @staticmethod
    def _period_is_open(period: dict) -> bool:
        today = date.today()
        return bool(period.get("iniciado")) and period["data_inicio"] <= today.isoformat() <= period["data_fim"]

    def create_period(self, user_id: UUID, flow_id: UUID, semester: str, start_date: date, end_date: date) -> EnrollmentPeriodOut:
        profile, flow = self._require_coordinator_flow(user_id, flow_id)
        if start_date > end_date:
            raise HTTPException(status_code=422, detail="A data inicial deve ser anterior ou igual à data final.")
        if flow.get("status") != "PUBLICADO":
            raise HTTPException(status_code=409, detail="Só é possível abrir matrícula para um fluxo publicado.")
        created = self.repository.create_period({"fluxo_id": str(flow_id), "criado_por_id": str(user_id), "semestre_letivo": semester, "data_inicio": start_date.isoformat(), "data_fim": end_date.isoformat(), "iniciado": False})
        return EnrollmentPeriodOut(**created)

    def list_periods(self, user_id: UUID) -> list[EnrollmentPeriodOut]:
        profile = self._require_profile(user_id)
        periods = self.repository.list_periods(UUID(profile["fluxo_id"]) if profile["papel"] == "ALUNO" else None)
        if profile["papel"] == "COORDENADOR":
            allowed_flows = {str(flow["id"]) for flow in self.repository.list_flows_by_course(UUID(profile["curso_id"]))}
            periods = [item for item in periods if str(item["fluxo_id"]) in allowed_flows]
        return [EnrollmentPeriodOut(**item) for item in periods]

    def set_period_started(self, user_id: UUID, period_id: UUID, started: bool) -> EnrollmentPeriodOut:
        profile = self._require_profile(user_id, "COORDENADOR")
        period = self._require_period(period_id)
        self._require_coordinator_flow(user_id, UUID(period["fluxo_id"]))
        if started and date.fromisoformat(period["data_fim"]) < date.today():
            raise HTTPException(status_code=409, detail="Não é possível iniciar um período cuja data final já passou.")
        updated = self.repository.set_period_started(period_id, started)
        if not updated:
            updated = {**period, "iniciado": started}
        return EnrollmentPeriodOut(**updated)

    def create_offer(self, user_id: UUID, period_id: UUID, flow_discipline_id: UUID, schedules: list[dict]) -> OfferOut:
        period = self._require_period(period_id)
        self._require_coordinator_flow(user_id, UUID(period["fluxo_id"]))
        if period.get("iniciado"):
            raise HTTPException(status_code=409, detail="Não é possível alterar ofertas após iniciar o período de matrícula.")
        flow_discipline = self.repository.get_flow_discipline(flow_discipline_id)
        if not flow_discipline or str(flow_discipline["fluxo_id"]) != str(period["fluxo_id"]):
            raise HTTPException(status_code=400, detail="A disciplina não pertence ao fluxo deste período.")
        self._validate_schedule_set(schedules)
        offer = self.repository.create_offer(period_id, flow_discipline_id)
        created_schedules = self.repository.create_schedules(UUID(offer["id"]), schedules)
        details = self.repository.get_offer_details(UUID(offer["id"])) or offer
        details["horarios"] = created_schedules
        details["disciplina"] = self.repository.get_discipline(UUID(flow_discipline["disciplina_id"]))
        return OfferOut(**details)

    @staticmethod
    def _validate_schedule_set(schedules: list[dict]) -> None:
        seen = set()
        for item in schedules:
            key = (item["dia_semana"], item["turno"])
            if key in seen:
                raise HTTPException(status_code=422, detail="Uma oferta não pode possuir dois horários no mesmo dia e turno.")
            seen.add(key)
            if item["slot_inicio"] > item["slot_fim"]:
                raise HTTPException(status_code=422, detail="O slot inicial não pode ser posterior ao slot final.")

    def list_offers(self, user_id: UUID, period_id: UUID) -> list[OfferOut]:
        profile = self._require_profile(user_id)
        period = self._require_period(period_id)
        if profile["papel"] == "ALUNO" and str(period["fluxo_id"]) != str(profile["fluxo_id"]):
            raise HTTPException(status_code=403, detail="Este período não pertence ao fluxo do aluno.")
        if profile["papel"] == "COORDENADOR":
            self._require_coordinator_flow(user_id, UUID(period["fluxo_id"]))
        offers = self.repository.list_offers(period_id)
        result = []
        for offer in offers:
            details = self.repository.get_offer_details(UUID(offer["id"]))
            if details:
                result.append(OfferOut(**details))
        return result

    def delete_offer(self, user_id: UUID, offer_id: UUID) -> None:
        offer = self.repository.get_offer(offer_id)
        if not offer:
            raise HTTPException(status_code=404, detail="Oferta não encontrada.")
        period = self._require_period(UUID(offer["periodo_id"]))
        self._require_coordinator_flow(user_id, UUID(period["fluxo_id"]))
        if period.get("iniciado"):
            raise HTTPException(status_code=409, detail="Não é possível remover ofertas após iniciar o período.")
        self.repository.delete_offer(offer_id)

    def get_or_create_draft(self, user_id: UUID, period_id: UUID) -> EnrollmentOut:
        profile = self._require_profile(user_id, "ALUNO")
        period = self._require_period(period_id)
        if str(period["fluxo_id"]) != str(profile["fluxo_id"]):
            raise HTTPException(status_code=403, detail="O período não pertence ao fluxo do aluno.")
        if not self._period_is_open(period):
            raise HTTPException(status_code=409, detail="O período de matrícula não está aberto.")
        enrollment = self.repository.get_enrollment(user_id, period_id)
        if not enrollment:
            enrollment = self.repository.create_enrollment(user_id, period_id)
        return self._build_enrollment(enrollment)

    def add_offer(self, user_id: UUID, period_id: UUID, offer_id: UUID) -> EnrollmentOut:
        enrollment_out = self.get_or_create_draft(user_id, period_id)
        enrollment = self.repository.get_enrollment_by_id(enrollment_out.id)
        if enrollment["status"] != "RASCUNHO":
            raise HTTPException(status_code=409, detail="Uma matrícula enviada não pode ser alterada.")
        offer = self.repository.get_offer(offer_id)
        if not offer or str(offer["periodo_id"]) != str(period_id):
            raise HTTPException(status_code=400, detail="A oferta não pertence ao período informado.")
        existing = self.repository.list_enrollment_items(UUID(enrollment["id"]))
        if any(str(item["oferta_id"]) == str(offer_id) for item in existing):
            raise HTTPException(status_code=409, detail="Esta oferta já foi adicionada à matrícula.")
        self.repository.add_enrollment_item(UUID(enrollment["id"]), offer_id)
        return self._build_enrollment(enrollment)

    def remove_offer(self, user_id: UUID, period_id: UUID, offer_id: UUID) -> EnrollmentOut:
        profile = self._require_profile(user_id, "ALUNO")
        period = self._require_period(period_id)
        if str(period["fluxo_id"]) != str(profile["fluxo_id"]) or not self._period_is_open(period):
            raise HTTPException(status_code=403, detail="O período não está disponível para este aluno.")
        enrollment = self.repository.get_enrollment(user_id, period_id)
        if not enrollment:
            raise HTTPException(status_code=404, detail="Matrícula ainda não iniciada.")
        if enrollment["status"] != "RASCUNHO":
            raise HTTPException(status_code=409, detail="Uma matrícula enviada não pode ser alterada.")
        self.repository.remove_enrollment_item(UUID(enrollment["id"]), offer_id)
        return self._build_enrollment(enrollment)

    def submit_enrollment(self, user_id: UUID, period_id: UUID) -> EnrollmentOut:
        profile = self._require_profile(user_id, "ALUNO")
        period = self._require_period(period_id)
        if str(period["fluxo_id"]) != str(profile["fluxo_id"]) or not self._period_is_open(period):
            raise HTTPException(status_code=403, detail="O período não está disponível para este aluno.")
        enrollment = self.repository.get_enrollment(user_id, period_id)
        if not enrollment:
            raise HTTPException(status_code=404, detail="Matrícula ainda não iniciada.")
        if enrollment["status"] != "RASCUNHO":
            raise HTTPException(status_code=409, detail="Esta matrícula já foi enviada.")
        items = self.repository.list_enrollment_items(UUID(enrollment["id"]))
        if not items:
            raise HTTPException(status_code=422, detail="Adicione ao menos uma oferta antes de enviar a matrícula.")
        self._validate_selected_offers(user_id, UUID(period["fluxo_id"]), items)
        submitted_at = datetime.now(timezone.utc).isoformat()
        updated = self.repository.submit_enrollment(UUID(enrollment["id"]), submitted_at)
        if not updated:
            updated = {**enrollment, "status": "ENVIADA", "enviada_em": submitted_at}
        return self._build_enrollment(updated)

    def _validate_selected_offers(self, student_id: UUID, flow_id: UUID, items: list[dict]) -> None:
        progress = self.repository.get_student_progress(student_id)
        completed = {str(row["fluxo_disciplina_id"]) for row in progress if row["status"] == "CONCLUIDA"}
        selected_schedules = []
        total_credits = 0
        for item in items:
            offer = self.repository.get_offer_details(UUID(item["oferta_id"]))
            if not offer:
                raise HTTPException(status_code=400, detail="Uma das ofertas selecionadas não existe mais.")
            flow_discipline = offer.get("fluxo_disciplina") or {}
            if not flow_discipline or str(flow_discipline.get("fluxo_id")) != str(flow_id):
                raise HTTPException(status_code=400, detail="Uma das ofertas não pertence ao fluxo do aluno.")
            flow_discipline_id = str(offer["fluxo_disciplina_id"])
            discipline = offer.get("disciplina") or {}
            total_credits += int(discipline.get("creditos", 0))
            for schedule in offer.get("horarios", []):
                for previous in selected_schedules:
                    same_period = schedule["dia_semana"] == previous["dia_semana"] and schedule["turno"] == previous["turno"]
                    overlaps = schedule["slot_inicio"] <= previous["slot_fim"] and previous["slot_inicio"] <= schedule["slot_fim"]
                    if same_period and overlaps:
                        raise HTTPException(status_code=409, detail="Existem conflitos de horário entre as ofertas selecionadas.")
                selected_schedules.append(schedule)
            for prerequisite in self.repository.get_prerequisites(flow_id, UUID(flow_discipline_id)):
                prerequisite_id = str(prerequisite["requisito_id"])
                if prerequisite_id not in completed:
                    raise HTTPException(status_code=409, detail="Há disciplina selecionada cujo pré-requisito ainda não foi concluído.")
        flow = self.repository.get_flow(flow_id)
        if flow and total_credits > int(flow.get("max_creditos_semestre", 24)):
            raise HTTPException(status_code=409, detail=f"A seleção ultrapassa o limite de {flow['max_creditos_semestre']} créditos do fluxo.")

    def get_my_enrollment(self, user_id: UUID, period_id: UUID) -> EnrollmentOut:
        self._require_profile(user_id, "ALUNO")
        enrollment = self.repository.get_enrollment(user_id, period_id)
        if not enrollment:
            raise HTTPException(status_code=404, detail="Nenhuma matrícula encontrada para este período.")
        return self._build_enrollment(enrollment)

    def _build_enrollment(self, enrollment: dict) -> EnrollmentOut:
        items_out = []
        for item in self.repository.list_enrollment_items(UUID(enrollment["id"])):
            details = self.repository.get_offer_details(UUID(item["oferta_id"]))
            if details:
                items_out.append({"oferta_id": item["oferta_id"], "disciplina": details.get("disciplina"), "horarios": details.get("horarios", [])})
        return EnrollmentOut(**{**enrollment, "itens": items_out})
