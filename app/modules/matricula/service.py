from collections import defaultdict
from datetime import date, datetime, timezone
from uuid import UUID

from fastapi import HTTPException

from app.core.config import settings
from app.modules.matricula.repository import EnrollmentRepository
from app.modules.matricula.schemas import EnrollmentOut, EnrollmentPeriodOut, OfferOut

_DIAS = ("Seg", "Ter", "Qua", "Qui", "Sex")
_SLOTS = ("A", "B", "C", "D", "E", "F")
_TURNOS = {"MANHA": "Manhã", "TARDE": "Tarde", "NOITE": "Noite"}


def _format_schedule(schedule: dict) -> str:
    dia = _DIAS[int(schedule["dia_semana"])]
    turno = _TURNOS.get(str(schedule["turno"]), str(schedule["turno"]))
    s_ini, s_fim = int(schedule["slot_inicio"]), int(schedule["slot_fim"])
    slots = _SLOTS[s_ini] if s_ini == s_fim else f"{_SLOTS[s_ini]}–{_SLOTS[s_fim]}"
    return f"{dia} · {turno} · {slots}"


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
        if not period.get("iniciado") or period.get("finalizado_em"):
            return False
        today_iso = settings.today().isoformat()
        return str(period["data_inicio"]) <= today_iso <= str(period["data_fim"])

    @staticmethod
    def _require_period_editable(period: dict, action: str) -> None:
        if period.get("finalizado_em"):
            raise HTTPException(
                status_code=409,
                detail=f"Não é possível {action} em um período já finalizado.",
            )
        if period.get("iniciado"):
            raise HTTPException(
                status_code=409,
                detail=f"Não é possível {action} após iniciar o período de matrícula.",
            )

    def create_period(self, user_id: UUID, flow_id: UUID, semester: str, start_date: date, end_date: date) -> EnrollmentPeriodOut:
        _, flow = self._require_coordinator_flow(user_id, flow_id)
        if start_date > end_date:
            raise HTTPException(status_code=422, detail="A data inicial deve ser anterior ou igual à data final.")
        if flow.get("status") != "PUBLICADO":
            raise HTTPException(status_code=409, detail="Só é possível abrir matrícula para um fluxo publicado.")
        created = self.repository.create_period(
            {
                "fluxo_id": str(flow_id),
                "criado_por_id": str(user_id),
                "semestre_letivo": semester,
                "data_inicio": start_date.isoformat(),
                "data_fim": end_date.isoformat(),
                "iniciado": False,
            }
        )
        return EnrollmentPeriodOut(**created)

    def list_periods(self, user_id: UUID) -> list[EnrollmentPeriodOut]:
        profile = self._require_profile(user_id)
        periods = self.repository.list_periods(UUID(str(profile["fluxo_id"])) if profile["papel"] == "ALUNO" else None)
        if profile["papel"] == "COORDENADOR":
            allowed_flows = {str(flow["id"]) for flow in self.repository.list_flows_by_course(UUID(str(profile["curso_id"])))}
            periods = [item for item in periods if str(item["fluxo_id"]) in allowed_flows]
        return [EnrollmentPeriodOut(**item) for item in periods]

    def set_period_started(self, user_id: UUID, period_id: UUID, started: bool) -> EnrollmentPeriodOut:
        period = self._require_period(period_id)
        self._require_coordinator_flow(user_id, UUID(str(period["fluxo_id"])))

        if period.get("finalizado_em"):
            raise HTTPException(
                status_code=409,
                detail="Este período de matrícula já foi finalizado e não pode ser reaberto.",
            )

        if started:
            if period.get("iniciado"):
                raise HTTPException(status_code=409, detail="Este período de matrícula já está iniciado.")
            if date.fromisoformat(str(period["data_fim"])) < settings.today():
                raise HTTPException(status_code=409, detail="Não é possível iniciar um período cuja data final já passou.")
            if not self.repository.list_offers(period_id):
                raise HTTPException(status_code=409, detail="Cadastre ao menos uma oferta antes de iniciar o período de matrícula.")
            if self.repository.has_other_open_period(UUID(str(period["fluxo_id"])), period_id):
                raise HTTPException(status_code=409, detail="Já existe outro período de matrícula ativo para este fluxo.")
            updated = self.repository.set_period_started(period_id, True) or {**period, "iniciado": True}
            return EnrollmentPeriodOut(**updated)

        # Finalização definitiva do período
        if not period.get("iniciado"):
            raise HTTPException(status_code=409, detail="Somente um período iniciado pode ser finalizado.")
        finished_at = datetime.now(timezone.utc).isoformat()
        updated = self.repository.finish_period(period_id, finished_at) or {
            **period,
            "iniciado": False,
            "finalizado_em": finished_at,
        }
        return EnrollmentPeriodOut(**updated)

    def create_offer(self, user_id: UUID, period_id: UUID, flow_discipline_id: UUID, schedules: list[dict]) -> OfferOut:
        period = self._require_period(period_id)
        self._require_coordinator_flow(user_id, UUID(str(period["fluxo_id"])))
        self._require_period_editable(period, "alterar ofertas")

        if not schedules:
            raise HTTPException(status_code=422, detail="Informe pelo menos um dia e horário para a oferta.")

        flow_discipline = self.repository.get_flow_discipline(flow_discipline_id)
        if not flow_discipline or str(flow_discipline["fluxo_id"]) != str(period["fluxo_id"]):
            raise HTTPException(status_code=400, detail="A disciplina não pertence ao fluxo deste período.")

        self._validate_schedule_set(schedules)

        offer = self.repository.create_offer(period_id, flow_discipline_id)
        offer_id = UUID(str(offer["id"]))
        try:
            created_schedules = self.repository.create_schedules(offer_id, schedules)
        except Exception:
            try:
                self.repository.delete_offer(offer_id)
            except Exception:
                pass
            raise

        discipline = self.repository.get_discipline(UUID(str(flow_discipline["disciplina_id"])))
        return OfferOut(
            **offer,
            disciplina=discipline,
            horarios=created_schedules,
        )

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
            self._require_coordinator_flow(user_id, UUID(str(period["fluxo_id"])))
        offers = self.repository.list_offers(period_id)
        return [OfferOut(**details) for details in self.repository.enrich_offers(offers)]

    def delete_offer(self, user_id: UUID, offer_id: UUID) -> None:
        offer = self.repository.get_offer(offer_id)
        if not offer:
            raise HTTPException(status_code=404, detail="Oferta não encontrada.")
        period = self._require_period(UUID(str(offer["periodo_id"])))
        self._require_coordinator_flow(user_id, UUID(str(period["fluxo_id"])))
        self._require_period_editable(period, "remover ofertas")
        self.repository.delete_offer(offer_id)

    def _get_or_create_raw_enrollment(self, user_id: UUID, period_id: UUID) -> tuple[dict, dict]:
        profile = self._require_profile(user_id, "ALUNO")
        period = self._require_period(period_id)
        if str(period["fluxo_id"]) != str(profile["fluxo_id"]):
            raise HTTPException(status_code=403, detail="O período não pertence ao fluxo do aluno.")
        if not self._period_is_open(period):
            raise HTTPException(status_code=409, detail="O período de matrícula não está aberto.")
        enrollment = self.repository.get_enrollment(user_id, period_id)
        if not enrollment:
            enrollment = self.repository.create_enrollment(user_id, period_id)
        return period, enrollment

    def get_or_create_draft(self, user_id: UUID, period_id: UUID) -> EnrollmentOut:
        _, enrollment = self._get_or_create_raw_enrollment(user_id, period_id)
        return self._build_enrollment(enrollment)

    def add_offer(self, user_id: UUID, period_id: UUID, offer_id: UUID) -> EnrollmentOut:
        _, enrollment = self._get_or_create_raw_enrollment(user_id, period_id)
        if enrollment["status"] != "RASCUNHO":
            raise HTTPException(status_code=409, detail="Uma matrícula enviada não pode ser alterada.")
        offer = self.repository.get_offer(offer_id)
        if not offer or str(offer["periodo_id"]) != str(period_id):
            raise HTTPException(status_code=400, detail="A oferta não pertence ao período informado.")

        existing_items = self.repository.list_enrollment_items(UUID(str(enrollment["id"])))
        if any(str(item["oferta_id"]) == str(offer_id) for item in existing_items):
            raise HTTPException(status_code=409, detail="Esta oferta já foi adicionada à matrícula.")

        if existing_items:
            existing_offers = self.repository.list_offers_by_ids([UUID(str(item["oferta_id"])) for item in existing_items])
            if any(str(o["fluxo_disciplina_id"]) == str(offer["fluxo_disciplina_id"]) for o in existing_offers):
                raise HTTPException(status_code=409, detail="Esta disciplina já foi selecionada em outra oferta desta matrícula.")

        self.repository.add_enrollment_item(UUID(str(enrollment["id"])), offer_id)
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
        self.repository.remove_enrollment_item(UUID(str(enrollment["id"])), offer_id)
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
        items = self.repository.list_enrollment_items(UUID(str(enrollment["id"])))
        if not items:
            raise HTTPException(status_code=422, detail="Adicione ao menos uma oferta antes de enviar a matrícula.")
        self._validate_selected_offers(user_id, UUID(str(period["fluxo_id"])), items)
        submitted_at = datetime.now(timezone.utc).isoformat()
        updated = self.repository.submit_enrollment(UUID(str(enrollment["id"])), submitted_at)
        if not updated:
            updated = {**enrollment, "status": "ENVIADA", "enviada_em": submitted_at}
        return self._build_enrollment(updated)

    def _validate_selected_offers(self, student_id: UUID, flow_id: UUID, items: list[dict]) -> None:
        progress = self.repository.get_student_progress(student_id)
        completed = {str(row["fluxo_disciplina_id"]) for row in progress if row["status"] == "CONCLUIDA"}

        offer_ids = [UUID(str(item["oferta_id"])) for item in items]
        raw_offers = self.repository.list_offers_by_ids(offer_ids)
        enriched_offers = {str(o["id"]): o for o in self.repository.enrich_offers(raw_offers)}

        all_prereqs = self.repository.list_prerequisites_by_flow(flow_id)
        prereqs_by_fd: dict[str, list[str]] = defaultdict(list)
        for rel in all_prereqs:
            prereqs_by_fd[str(rel["fluxo_disciplina_id"])].append(str(rel["requisito_id"]))

        # Mapa de nomes para mensagens claras ao aluno (US14 / US15)
        all_flow_discs = self.repository.list_all_flow_disciplines(flow_id)
        disc_ids = list({UUID(str(fd["disciplina_id"])) for fd in all_flow_discs})
        discs_by_id = {str(d["id"]): d for d in self.repository.list_disciplines_by_ids(disc_ids)}
        name_by_fd = {
            str(fd["id"]): discs_by_id.get(str(fd["disciplina_id"]), {}).get("nome", str(fd["id"]))
            for fd in all_flow_discs
        }

        seen_fd_ids: set[str] = set()
        selected_schedules: list[tuple[str, dict]] = []
        total_credits = 0

        for item in items:
            offer = enriched_offers.get(str(item["oferta_id"]))
            if not offer:
                raise HTTPException(status_code=400, detail="Uma das ofertas selecionadas não existe mais.")
            flow_discipline = offer.get("fluxo_disciplina") or {}
            if not flow_discipline or str(flow_discipline.get("fluxo_id")) != str(flow_id):
                raise HTTPException(status_code=400, detail="Uma das ofertas não pertence ao fluxo do aluno.")

            fd_id = str(offer["fluxo_disciplina_id"])
            discipline = offer.get("disciplina") or {}
            disc_name = discipline.get("nome", name_by_fd.get(fd_id, fd_id))

            if fd_id in seen_fd_ids:
                raise HTTPException(status_code=409, detail=f"A disciplina '{disc_name}' foi selecionada mais de uma vez.")
            seen_fd_ids.add(fd_id)

            if fd_id in completed:
                raise HTTPException(status_code=409, detail=f"A disciplina '{disc_name}' já foi concluída.")

            total_credits += int(discipline.get("creditos", 0))

            for schedule in offer.get("horarios", []):
                for prev_name, previous in selected_schedules:
                    same_period = schedule["dia_semana"] == previous["dia_semana"] and schedule["turno"] == previous["turno"]
                    overlaps = schedule["slot_inicio"] <= previous["slot_fim"] and previous["slot_inicio"] <= schedule["slot_fim"]
                    if same_period and overlaps:
                        raise HTTPException(
                            status_code=409,
                            detail=f"Conflito de horário detectado entre {prev_name} e {disc_name} no horário {_format_schedule(schedule)}.",
                        )
                selected_schedules.append((disc_name, schedule))

            missing_prereqs = [
                name_by_fd.get(req_id, req_id)
                for req_id in prereqs_by_fd.get(fd_id, [])
                if req_id not in completed
            ]
            if missing_prereqs:
                raise HTTPException(
                    status_code=409,
                    detail=f"Não é possível matricular em {disc_name}. Pré-requisito pendente: {', '.join(missing_prereqs)}.",
                )

        flow = self.repository.get_flow(flow_id)
        if flow and total_credits > int(flow.get("max_creditos_semestre", 24)):
            raise HTTPException(
                status_code=409,
                detail=f"A seleção ultrapassa o limite de {flow['max_creditos_semestre']} créditos do fluxo ({total_credits} selecionados).",
            )

    def get_my_enrollment(self, user_id: UUID, period_id: UUID) -> EnrollmentOut:
        self._require_profile(user_id, "ALUNO")
        enrollment = self.repository.get_enrollment(user_id, period_id)
        if not enrollment:
            raise HTTPException(status_code=404, detail="Nenhuma matrícula encontrada para este período.")
        return self._build_enrollment(enrollment)

    def _build_enrollment(self, enrollment: dict) -> EnrollmentOut:
        raw_items = self.repository.list_enrollment_items(UUID(str(enrollment["id"])))
        offer_ids = [UUID(str(item["oferta_id"])) for item in raw_items]
        enriched = {
            str(o["id"]): o
            for o in self.repository.enrich_offers(self.repository.list_offers_by_ids(offer_ids))
        }
        items_out = []
        for item in raw_items:
            details = enriched.get(str(item["oferta_id"]))
            if details:
                items_out.append(
                    {
                        "oferta_id": item["oferta_id"],
                        "disciplina": details.get("disciplina"),
                        "horarios": details.get("horarios", []),
                    }
                )
        return EnrollmentOut(**{**enrollment, "itens": items_out})
