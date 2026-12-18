from collections import defaultdict
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import HTTPException

from app.core.config import settings
from app.modules.matricula.repository import EnrollmentRepository
from app.modules.matricula.schemas import (
    EnrollmentModeStatusOut,
    EnrollmentOut,
    EnrollmentPeriodOut,
    EnrollmentRecommendationOut,
    OfferDemandOut,
    OfferOut,
    PeriodEnrollmentSummaryOut,
    period_state,
)
from app.modules.matricula.selection import Candidate, schedule_mask, select_offers
from app.modules.simulations.planner import CurriculumContext, CurriculumPlanner, PlannerNode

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
        return period_state(
            period["iniciado"], period.get("finalizado_em"), period["data_inicio"], period["data_fim"],
        ) == "ABERTO"

    def _student_period(
        self, student_id: UUID, period_id: UUID, *, history: bool = False, profile: dict | None = None,
    ) -> dict:
        profile = profile or self._require_profile(student_id, "ALUNO")
        period = self._require_period(period_id)
        if str(period["fluxo_id"]) != str(profile.get("fluxo_id")):
            raise HTTPException(status_code=403, detail="Este período não pertence ao fluxo do aluno.")
        state = period_state(period["iniciado"], period.get("finalizado_em"), period["data_inicio"], period["data_fim"])
        if state != "ABERTO" and not (history and state in ("FINALIZADO", "FORA_DO_PRAZO")):
            raise HTTPException(status_code=409, detail="O período de matrícula não está aberto.")
        return period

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

    def verify_enrollment_mode(self, user_id: UUID) -> EnrollmentModeStatusOut:
        profile = self._require_profile(user_id)
        if profile["papel"] == "ALUNO":
            flow_id = UUID(str(profile["fluxo_id"]))
            flow = self.repository.get_flow(flow_id) or {}
            max_credits = int(flow.get("max_creditos_semestre") or 24)
            periods = self.repository.list_periods(flow_id)
            open_period = next((p for p in periods if self._period_is_open(p)), None)
            if not open_period:
                return EnrollmentModeStatusOut(
                    ativo=False,
                    periodo=None,
                    matricula_status=None,
                    max_creditos_semestre=max_credits,
                )
            enrollment = self.repository.get_enrollment(user_id, UUID(str(open_period["id"])))
            mat_status: Literal["NAO_INICIADA", "RASCUNHO", "ENVIADA"] = (
                enrollment["status"] if enrollment and enrollment.get("status") in ("RASCUNHO", "ENVIADA") else "NAO_INICIADA"
            )
            return EnrollmentModeStatusOut(
                ativo=True,
                periodo=EnrollmentPeriodOut(**open_period),
                matricula_status=mat_status,
                max_creditos_semestre=max_credits,
            )

        periods = self.list_periods(user_id)
        open_period_out = next((p for p in periods if p.estado == "ABERTO"), None)
        return EnrollmentModeStatusOut(
            ativo=open_period_out is not None,
            periodo=open_period_out,
        )

    def create_period(self, user_id: UUID, flow_id: UUID, semester: str, start_date: date, end_date: date) -> EnrollmentPeriodOut:
        _, flow = self._require_coordinator_flow(user_id, flow_id)
        if start_date > end_date:
            raise HTTPException(status_code=422, detail="A data inicial deve ser anterior ou igual à data final.")
        if flow.get("eh_modelo_base"):
            raise HTTPException(status_code=409, detail="Não é possível abrir período de matrícula para um modelo base.")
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

    def update_period(self, user_id: UUID, period_id: UUID, data: dict) -> EnrollmentPeriodOut:
        period = self._require_period(period_id)
        self._require_coordinator_flow(user_id, UUID(str(period["fluxo_id"])))
        self._require_period_editable(period, "editar o período")

        clean: dict = {}
        if data.get("semestre_letivo") is not None:
            clean["semestre_letivo"] = str(data["semestre_letivo"]).strip()
        start_val = data.get("data_inicio")
        end_val = data.get("data_fim")
        eff_start = start_val if isinstance(start_val, date) else date.fromisoformat(str(start_val or period["data_inicio"]))
        eff_end = end_val if isinstance(end_val, date) else date.fromisoformat(str(end_val or period["data_fim"]))
        if eff_start > eff_end:
            raise HTTPException(status_code=422, detail="A data inicial deve ser anterior ou igual à data final.")
        if start_val is not None:
            clean["data_inicio"] = eff_start.isoformat()
        if end_val is not None:
            clean["data_fim"] = eff_end.isoformat()

        if not clean:
            return EnrollmentPeriodOut(**period)
        updated = self.repository.update_period(period_id, clean)
        if not updated:
            raise HTTPException(status_code=409, detail="O período foi alterado. Atualize a página e tente novamente.")
        return EnrollmentPeriodOut(**updated)

    def list_periods(self, user_id: UUID) -> list[EnrollmentPeriodOut]:
        profile = self._require_profile(user_id)
        periods = self.repository.list_periods(UUID(str(profile["fluxo_id"])) if profile["papel"] == "ALUNO" else None)
        if profile["papel"] == "COORDENADOR":
            allowed_flows = {str(flow["id"]) for flow in self.repository.list_flows_by_course(UUID(str(profile["curso_id"])))}
            periods = [item for item in periods if str(item["fluxo_id"]) in allowed_flows]
        elif profile["papel"] == "ALUNO":
            periods = [p for p in periods if p.get("iniciado") or p.get("finalizado_em")]
        else:
            raise HTTPException(status_code=403, detail="Perfil sem acesso aos períodos de matrícula.")
        return [EnrollmentPeriodOut(**item) for item in periods]

    def unschedule_period(self, user_id: UUID, period_id: UUID) -> EnrollmentPeriodOut:
        period = self._require_period(period_id)
        self._require_coordinator_flow(user_id, UUID(str(period["fluxo_id"])))
        if EnrollmentPeriodOut(**period).estado != "AGENDADO":
            raise HTTPException(status_code=409, detail="Somente uma abertura futura pode ser desagendada.")
        return EnrollmentPeriodOut(**self.repository.unschedule_period(period_id))

    def set_period_started(self, user_id: UUID, period_id: UUID, started: bool) -> EnrollmentPeriodOut:
        period = self._require_period(period_id)
        flow_id = UUID(str(period["fluxo_id"]))
        _, flow = self._require_coordinator_flow(user_id, flow_id)

        if period.get("finalizado_em"):
            raise HTTPException(
                status_code=409,
                detail="Este período de matrícula já foi finalizado e não pode ser reaberto.",
            )

        if started:
            if flow.get("status") != "PUBLICADO" or flow.get("eh_modelo_base"):
                raise HTTPException(status_code=409, detail="A matrícula exige um fluxo publicado que não seja modelo base.")
            if period.get("iniciado"):
                raise HTTPException(status_code=409, detail="Este período de matrícula já está iniciado.")
            if date.fromisoformat(str(period["data_fim"])) < settings.today():
                raise HTTPException(status_code=409, detail="Não é possível iniciar um período cuja data final já passou.")
            if not self.repository.list_offers(period_id):
                raise HTTPException(status_code=409, detail="Cadastre ao menos uma oferta antes de iniciar o período de matrícula.")
            if self.repository.has_other_open_period(flow_id, period_id):
                raise HTTPException(status_code=409, detail="Já existe outro período de matrícula ativo para este fluxo.")
        elif not period.get("iniciado"):
            raise HTTPException(status_code=409, detail="Somente um período iniciado pode ser finalizado.")
        elif date.fromisoformat(str(period["data_inicio"])) > settings.today():
            raise HTTPException(status_code=409, detail="Não é possível finalizar antes da abertura da matrícula.")

        updated = self.repository.change_period_state(period_id, started)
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

        created = self.repository.save_offer(period_id, flow_discipline_id, schedules)
        return OfferOut(**created)

    def update_offer(self, user_id: UUID, offer_id: UUID, schedules: list[dict]) -> OfferOut:
        offer = self.repository.get_offer(offer_id)
        if not offer:
            raise HTTPException(status_code=404, detail="Oferta não encontrada.")
        period = self._require_period(UUID(str(offer["periodo_id"])))
        self._require_coordinator_flow(user_id, UUID(str(period["fluxo_id"])))
        self._require_period_editable(period, "alterar ofertas")

        if not schedules:
            raise HTTPException(status_code=422, detail="Informe pelo menos um dia e horário para a oferta.")
        self._validate_schedule_set(schedules)

        updated = self.repository.save_offer(
            UUID(str(offer["periodo_id"])), UUID(str(offer["fluxo_disciplina_id"])), schedules, offer_id,
        )
        return OfferOut(**updated)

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
        if profile["papel"] == "ALUNO":
            period = self._student_period(user_id, period_id, profile=profile)
        else:
            period = self._require_period(period_id)
            self._require_coordinator_flow(user_id, UUID(str(period["fluxo_id"])))
        return self._list_offers(user_id, period_id, profile, period)

    def _list_offers(
        self, user_id: UUID, period_id: UUID, profile: dict, period: dict, ctx: CurriculumContext | None = None,
    ) -> list[OfferOut]:
        flow_id = UUID(str(period["fluxo_id"]))
        enriched = self.repository.enrich_offers(self.repository.list_offers(period_id))
        if not enriched:
            return []

        if profile["papel"] == "ALUNO":
            if ctx is not None:
                prereqs_by_fd = {key: node.prereq_ids for key, node in ctx.nodes.items()}
                name_by_fd = {key: node.nome for key, node in ctx.nodes.items()}
                progress_by_fd = {key: node.status_progresso for key, node in ctx.nodes.items()}
            else:
                progress_by_fd = {
                    str(r["fluxo_disciplina_id"]): r["status"] for r in self.repository.get_student_progress(user_id)
                }
                prereqs_by_fd = defaultdict(list)
                for rel in self.repository.list_prerequisites_by_flow(flow_id):
                    prereqs_by_fd[str(rel["fluxo_disciplina_id"])].append(str(rel["requisito_id"]))
                name_by_fd = {
                    str(item["fluxo_disciplina_id"]): (item.get("disciplina") or {}).get("nome")
                    for item in enriched
                }
                # Só completa o catálogo quando há pré-requisitos pendentes sem oferta.
                unknown = {
                    req for key in name_by_fd for req in prereqs_by_fd.get(key, [])
                    if req not in name_by_fd and progress_by_fd.get(req) != "CONCLUIDA"
                }
                if unknown:
                    missing = [fd for fd in self.repository.list_all_flow_disciplines(flow_id) if str(fd["id"]) in unknown]
                    discs = self.repository.list_disciplines_by_ids([UUID(str(fd["disciplina_id"])) for fd in missing])
                    names = {str(d["id"]): d["nome"] for d in discs}
                    name_by_fd.update({str(fd["id"]): names.get(str(fd["disciplina_id"])) for fd in missing})

            for item in enriched:
                fd_id = str(item["fluxo_disciplina_id"])
                missing_names = [
                    name_by_fd.get(req) or req for req in prereqs_by_fd.get(fd_id, [])
                    if progress_by_fd.get(req) != "CONCLUIDA"
                ]
                item["ja_concluida"] = progress_by_fd.get(fd_id) == "CONCLUIDA"
                item["ja_cursando"] = progress_by_fd.get(fd_id) == "CURSANDO"
                item["pre_requisitos_pendentes"] = missing_names
                item["bloqueada_por_pre_requisitos"] = bool(missing_names)

        for item in enriched:
            fd = item.get("fluxo_disciplina") or {}
            if str(fd.get("fluxo_id")) != str(flow_id) or str(item["periodo_id"]) != str(period_id):
                raise HTTPException(status_code=409, detail="Há uma oferta incompatível com o fluxo do período.")
            for slot in item.get("horarios") or []:
                if not (0 <= slot["slot_inicio"] <= slot["slot_fim"] <= 5):
                    raise HTTPException(status_code=409, detail="Há uma oferta com horário inválido no período.")
            item["semestre"] = fd.get("semestre")
            item["tipo"] = fd.get("tipo")

        enriched.sort(
            key=lambda o: (
                o.get("semestre") if o.get("semestre") is not None else 99,
                ((o.get("disciplina") or {}).get("nome") or "").lower(),
            )
        )
        return [OfferOut(**details) for details in enriched]

    def get_period_summary(self, user_id: UUID, period_id: UUID) -> PeriodEnrollmentSummaryOut:
        period = self._require_period(period_id)
        self._require_coordinator_flow(user_id, UUID(str(period["fluxo_id"])))

        enriched_offers = self.repository.enrich_offers(self.repository.list_offers(period_id))
        enrollments = self.repository.list_enrollments_by_period(period_id)
        status_by_enrollment = {str(e["id"]): str(e.get("status") or "RASCUNHO") for e in enrollments}
        total_enviadas = sum(1 for st in status_by_enrollment.values() if st == "ENVIADA")
        total_rascunho = sum(1 for st in status_by_enrollment.values() if st == "RASCUNHO")

        enrollment_ids = [UUID(eid) for eid in status_by_enrollment]
        items = self.repository.list_enrollment_items_by_enrollments(enrollment_ids) if enrollment_ids else []
        enviadas_by_offer: dict[str, int] = defaultdict(int)
        rascunhos_by_offer: dict[str, int] = defaultdict(int)
        for item in items:
            oid_str = str(item["oferta_id"])
            st = status_by_enrollment.get(str(item["matricula_id"]))
            if st == "ENVIADA":
                enviadas_by_offer[oid_str] += 1
            elif st == "RASCUNHO":
                rascunhos_by_offer[oid_str] += 1

        enriched_offers.sort(
            key=lambda o: (
                o.get("semestre") if o.get("semestre") is not None else 99,
                ((o.get("disciplina") or {}).get("nome") or "").lower(),
            )
        )
        demand = [
            OfferDemandOut(
                oferta_id=UUID(str(o["id"])),
                fluxo_disciplina_id=UUID(str(o["fluxo_disciplina_id"])),
                disciplina_nome=str((o.get("disciplina") or {}).get("nome") or o["fluxo_disciplina_id"]),
                disciplina_codigo=(o.get("disciplina") or {}).get("codigo"),
                enviadas=enviadas_by_offer.get(str(o["id"]), 0),
                rascunhos=rascunhos_by_offer.get(str(o["id"]), 0),
            )
            for o in enriched_offers
        ]
        return PeriodEnrollmentSummaryOut(
            periodo_id=period_id,
            total_matriculas_enviadas=total_enviadas,
            total_matriculas_rascunho=total_rascunho,
            demanda_por_oferta=demand,
        )

    def delete_offer(self, user_id: UUID, offer_id: UUID) -> None:
        offer = self.repository.get_offer(offer_id)
        if not offer:
            raise HTTPException(status_code=404, detail="Oferta não encontrada.")
        period = self._require_period(UUID(str(offer["periodo_id"])))
        self._require_coordinator_flow(user_id, UUID(str(period["fluxo_id"])))
        self._require_period_editable(period, "remover ofertas")
        self.repository.delete_offer(UUID(str(offer["periodo_id"])), offer_id)

    def _draft_items(
        self, user_id: UUID, period_id: UUID, *, required: bool = False, expected: list[UUID] | None = None,
    ) -> list[UUID]:
        enrollment = self.repository.get_enrollment(user_id, period_id)
        if not enrollment and required:
            raise HTTPException(status_code=404, detail="Matrícula ainda não iniciada.")
        if enrollment and enrollment["status"] != "RASCUNHO":
            raise HTTPException(status_code=409, detail="Uma matrícula enviada não pode ser alterada.")
        items = self.repository.list_enrollment_items(UUID(str(enrollment["id"]))) if enrollment else []
        offer_ids = [UUID(str(item["oferta_id"])) for item in items]
        if expected is not None and sorted(expected) != sorted(offer_ids):
            raise HTTPException(status_code=409, detail="A grade mudou. Confira a seleção atual antes de continuar.")
        return offer_ids

    def get_or_create_draft(self, user_id: UUID, period_id: UUID) -> EnrollmentOut:
        self._student_period(user_id, period_id)
        enrollment = self.repository.save_enrollment(user_id, period_id, "INICIAR", [], [])
        return self._build_enrollment(enrollment)

    def _save_selection(
        self, user_id: UUID, period: dict, previous: list[UUID], selected: list[UUID], *, submit: bool = False,
    ) -> EnrollmentOut:
        period_id = UUID(str(period["id"]))
        self._validate_selected_offers(
            user_id, UUID(str(period["fluxo_id"])), [{"oferta_id": oid} for oid in selected], period_id,
        )
        saved = self.repository.save_enrollment(
            user_id, period_id, "ENVIAR" if submit else "SALVAR", previous, selected,
        )
        return self._build_enrollment(saved)

    def add_offer(self, user_id: UUID, period_id: UUID, offer_id: UUID) -> EnrollmentOut:
        period = self._student_period(user_id, period_id)
        previous = self._draft_items(user_id, period_id)
        if offer_id in previous:
            raise HTTPException(status_code=409, detail="Esta oferta já foi adicionada à matrícula.")
        return self._save_selection(user_id, period, previous, [*previous, offer_id])

    def remove_offer(self, user_id: UUID, period_id: UUID, offer_id: UUID) -> EnrollmentOut:
        self._student_period(user_id, period_id)
        previous = self._draft_items(user_id, period_id, required=True)
        if offer_id not in previous:
            raise HTTPException(status_code=404, detail="A oferta não está na matrícula.")
        # Permite corrigir uma grade mesmo se outra disciplina agora tiver pendências.
        saved = self.repository.save_enrollment(
            user_id, period_id, "REMOVER", previous, [oid for oid in previous if oid != offer_id],
        )
        return self._build_enrollment(saved)

    def submit_enrollment(
        self, user_id: UUID, period_id: UUID, expected: list[UUID] | None = None,
    ) -> EnrollmentOut:
        period = self._student_period(user_id, period_id)
        previous = self._draft_items(user_id, period_id, required=True, expected=expected)
        if not previous:
            raise HTTPException(status_code=422, detail="Adicione ao menos uma oferta antes de enviar a matrícula.")
        return self._save_selection(user_id, period, previous, previous, submit=True)

    def _load_planner_context(self, student_id: UUID, profile: dict, flow_id: UUID) -> CurriculumContext:
        flow = self.repository.get_flow(flow_id)
        if not flow:
            raise HTTPException(status_code=409, detail="O fluxo curricular do aluno não foi encontrado.")
        max_credits = int(flow.get("max_creditos_semestre", 24) or 0)
        min_opt_credits = int(flow.get("creditos_optativas_minimos") or 0)

        flow_discs = self.repository.list_all_flow_disciplines(flow_id)
        if not flow_discs:
            return CurriculumContext(
                flow_id=str(flow_id),
                max_creditos_semestre=max_credits,
                creditos_optativas_minimos=min_opt_credits,
                nodes={},
                dependents={},
                areas_by_id={},
                focus_area_ids=set(),
            )

        disc_ids = list({UUID(str(fd["disciplina_id"])) for fd in flow_discs})
        discs_by_id = {str(d["id"]): d for d in self.repository.list_disciplines_by_ids(disc_ids)}

        fd_ids_set = {str(fd["id"]) for fd in flow_discs}
        prereqs_by_fd: dict[str, list[str]] = defaultdict(list)
        dependents_by_fd: dict[str, list[str]] = defaultdict(list)
        for rel in self.repository.list_prerequisites_by_flow(flow_id):
            target = str(rel["fluxo_disciplina_id"])
            req = str(rel["requisito_id"])
            if target not in fd_ids_set or req not in fd_ids_set:
                raise HTTPException(status_code=409, detail="O fluxo contém um pré-requisito externo ou inexistente.")
            prereqs_by_fd[target].append(req)
            dependents_by_fd[req].append(target)

        fd_uuids = [UUID(fd_id) for fd_id in fd_ids_set]
        area_links = getattr(self.repository, "list_discipline_area_links", lambda _ids: [])(fd_uuids)
        list_areas_fn = getattr(self.repository, "list_areas", None)
        areas_by_id = (
            {str(a["id"]): a for a in list_areas_fn(UUID(str(profile["curso_id"])))}
            if list_areas_fn is not None and profile.get("curso_id")
            else {}
        )

        areas_raw_by_fd: dict[str, list[dict]] = defaultdict(list)
        area_ids_by_fd: dict[str, set[str]] = defaultdict(set)
        for link in area_links:
            fd_id_str = str(link["fluxo_disciplina_id"])
            area_id_str = str(link["area_id"])
            area = areas_by_id.get(area_id_str)
            if area:
                areas_raw_by_fd[fd_id_str].append(area)
                area_ids_by_fd[fd_id_str].add(area_id_str)

        progress_by_fd = {
            str(row["fluxo_disciplina_id"]): row["status"]
            for row in self.repository.get_student_progress(student_id)
        }
        priorities_by_fd = {
            str(row["fluxo_disciplina_id"]): int(row["peso"])
            for row in getattr(self.repository, "list_priorities", lambda _sid: [])(student_id)
        }
        focus_area_ids = {
            str(row["area_id"])
            for row in getattr(self.repository, "list_focus_areas", lambda _sid: [])(student_id)
            if str(row["area_id"]) in areas_by_id
        }

        nodes: dict[str, PlannerNode] = {}
        for fd in flow_discs:
            fd_id_str = str(fd["id"])
            disc = discs_by_id.get(str(fd["disciplina_id"]))
            if not disc or int(disc.get("creditos") or 0) <= 0:
                raise HTTPException(status_code=409, detail="O fluxo contém uma disciplina ausente ou sem créditos válidos.")
            nodes[fd_id_str] = PlannerNode(
                fd_id=fd_id_str,
                disciplina_id=str(fd["disciplina_id"]),
                codigo=str(disc.get("codigo") or ""),
                nome=str(disc.get("nome") or fd_id_str),
                creditos=int(disc.get("creditos") or 0),
                semestre_sugerido=int(fd.get("semestre") or 1),
                tipo="OPTATIVA" if fd.get("tipo") == "OPTATIVA" else "OBRIGATORIA",
                disciplina_raw=disc,
                prereq_ids=prereqs_by_fd.get(fd_id_str, []),
                area_ids=area_ids_by_fd.get(fd_id_str, set()),
                areas_raw=areas_raw_by_fd.get(fd_id_str, []),
                status_progresso=progress_by_fd.get(fd_id_str),
                prioridade=priorities_by_fd.get(fd_id_str, 0),
            )

        return CurriculumContext(
            flow_id=str(flow_id),
            max_creditos_semestre=max_credits,
            creditos_optativas_minimos=min_opt_credits,
            nodes=nodes,
            dependents=dict(dependents_by_fd),
            areas_by_id=areas_by_id,
            focus_area_ids=focus_area_ids,
        )

    def recommend_enrollment(self, user_id: UUID, period_id: UUID) -> EnrollmentRecommendationOut:
        """
        Recomenda combinação ótima de ofertas do período sem conflito de horário (RF16 / US16):
        - Cruza o planejador curricular (Caminho Crítico + Pesos 1..5 + Áreas de Foco) com as ofertas reais;
        - Descarta concluídas, bloqueadas por pré-requisito e choques de horário;
        - Recalcula a estimativa ajustada de semestres restantes para formatura frente a ofertas ausentes ou conflitos.
        """
        profile = self._require_profile(user_id, "ALUNO")
        period = self._student_period(user_id, period_id, profile=profile)
        return self._recommend_enrollment(user_id, period_id, profile, period)

    def _recommend_enrollment(
        self, user_id: UUID, period_id: UUID, profile: dict, period: dict,
    ) -> EnrollmentRecommendationOut:
        flow_id = UUID(str(period["fluxo_id"]))
        ctx = self._load_planner_context(user_id, profile, flow_id)
        if not 1 <= ctx.max_creditos_semestre <= 100:
            raise HTTPException(status_code=409, detail="O limite de créditos semestrais do fluxo é inválido.")
        offers = self._list_offers(user_id, period_id, profile, period, ctx)
        planner = CurriculumPlanner(ctx)
        mode: Literal["MELHOR_CAMINHO", "PREFERENCIA_AREA"] = (
            "PREFERENCIA_AREA" if ctx.focus_area_ids else "MELHOR_CAMINHO"
        )

        # Linha de base ideal (sem restrição de ofertas do período; pré-requisitos estritamente CONCLUIDA)
        ideal_plan = planner.plan_graduation(mode=mode, considerar_cursando=False)
        ideal_semesters = ideal_plan["semestres_restantes"]
        if ideal_semesters is None:
            raise HTTPException(status_code=409, detail=" ".join(ideal_plan["avisos"]))
        if ideal_plan["ja_concluido"]:
            return EnrollmentRecommendationOut(
                ofertas_recomendadas=[],
                total_creditos=0,
                max_creditos_semestre=ctx.max_creditos_semestre,
                semestres_estimados_fluxo_ideal=0,
                semestres_restantes_ajustados=0,
                avisos=["Você já cumpriu todos os requisitos curriculares para conclusão do curso."],
            )

        ideal_next_nodes = ideal_plan["schedule"][0][1] if ideal_plan["schedule"] else []
        ideal_next_ids = {n.fd_id for n in ideal_next_nodes}

        satisfied = planner.satisfied_ids(considerar_cursando=False)
        grad_targets = {node.fd_id for _, group in ideal_plan["schedule"] for node in group}
        depths, critical_ids = planner.compute_critical_depths(grad_targets)
        _, needed_opt_credits = planner.remaining_requirements(satisfied)
        allow_focus_electives = ctx.creditos_optativas_minimos == 0 and bool(ctx.focus_area_ids)

        offered_fd_ids = {str(o.fluxo_disciplina_id) for o in offers}
        nao_ofertadas = [n.nome for n in ideal_next_nodes if n.fd_id not in offered_fd_ids]

        # Agrupa ofertas elegíveis por disciplina do fluxo (suporta múltiplas turmas por disciplina)
        eligible_by_fd: dict[str, list[OfferOut]] = defaultdict(list)
        for offer in offers:
            fd_id = str(offer.fluxo_disciplina_id)
            if not offer.horarios or offer.ja_concluida or offer.bloqueada_por_pre_requisitos or fd_id not in ctx.nodes:
                continue
            node = ctx.nodes[fd_id]
            useful_elective = (
                fd_id in grad_targets
                or needed_opt_credits > 0
                or (allow_focus_electives and bool(node.area_ids & ctx.focus_area_ids))
            )
            if node.tipo == "OBRIGATORIA" or useful_elective:
                eligible_by_fd[fd_id].append(offer)

        def score_fd(fd_id: str) -> int:
            node = ctx.nodes[fd_id]
            in_grad = 1 if fd_id in grad_targets else 0
            is_crit = 1 if fd_id in critical_ids else 0
            depth = depths.get(fd_id, 1)
            prio = node.prioridade if node.prioridade > 0 else 3
            focus = 1 if (node.area_ids & ctx.focus_area_ids) else 0
            in_ideal = 1 if fd_id in ideal_next_ids else 0
            trans_deps = len(planner.transitive_dependents(fd_id) & grad_targets)
            pref_bonus = (
                focus * 8_000 + prio * 2_500
                if mode == "PREFERENCIA_AREA"
                else prio * 3_500 + focus * 2_000
            )
            return (
                in_grad * 100_000
                + is_crit * 45_000
                + depth * 9_000
                + pref_bonus
                + in_ideal * 2_000
                + trans_deps * 300
                + max(0, 20 - node.semestre_sugerido) * 20
                + node.creditos * 10
            )

        scores = {fid: score_fd(fid) for fid in eligible_by_fd}
        order = sorted(scores, key=lambda fid: (-scores[fid], ctx.nodes[fid].nome.lower(), fid))
        masks = {o.id: schedule_mask(o) for group in eligible_by_fd.values() for o in group}
        candidates = []
        for fid in order:
            node = ctx.nodes[fid]
            sections = {}
            for offer in sorted(eligible_by_fd[fid], key=lambda o: o.id):
                sections.setdefault(masks[offer.id], offer)
            candidates.append(Candidate(node.creditos, scores[fid], node.tipo == "OPTATIVA", sections))

        # Com mínimo zero já filtramos as optativas pelos pré-requisitos ou áreas de foco.
        quota = None if allow_focus_electives or needed_opt_credits == 0 else needed_opt_credits
        best_selection, limited = select_offers(candidates, ctx.max_creditos_semestre, quota)
        best_selection.sort(
            key=lambda o: (
                o.semestre if o.semestre is not None else 99,
                ((o.disciplina or {}).get("nome") or "").lower(),
            )
        )
        chosen_fd_ids = {str(o.fluxo_disciplina_id) for o in best_selection}
        occupied = 0
        for offer in best_selection:
            occupied |= masks[offer.id]

        com_conflito: list[str] = []
        for ideal_node in ideal_next_nodes:
            if ideal_node.fd_id in chosen_fd_ids or ideal_node.fd_id not in eligible_by_fd:
                continue
            node_offers = eligible_by_fd[ideal_node.fd_id]
            if all(masks[offer.id] & occupied for offer in node_offers):
                com_conflito.append(ideal_node.nome)

        avisos = list(ideal_plan["avisos"])
        if limited:
            avisos.append("O limite de busca foi atingido. A grade é viável, mas pode haver uma combinação melhor.")
        if best_selection:
            after_plan = planner.plan_graduation(
                mode=mode,
                considerar_cursando=False,
                extra_satisfied=chosen_fd_ids,
            )
            if after_plan["semestres_restantes"] is None:
                raise HTTPException(status_code=409, detail=" ".join(after_plan["avisos"]))
            adjusted_semesters = 1 + after_plan["semestres_restantes"]
        else:
            adjusted_semesters = ideal_semesters + (1 if ideal_semesters > 0 else 0)
            if ideal_semesters > 0:
                avisos.append(
                    "Nenhuma disciplina pendente elegível foi ofertada neste período; a conclusão atrasará em 1 semestre."
                )

        if nao_ofertadas:
            avisos.append(
                f"Disciplinas recomendadas não ofertadas neste período: {', '.join(nao_ofertadas)}."
            )
        if com_conflito:
            avisos.append(
                f"Disciplinas substituídas por choque de horário com ofertas mais prioritárias: {', '.join(com_conflito)}."
            )
        if adjusted_semesters > ideal_semesters and best_selection:
            avisos.append(
                f"Devido às restrições de ofertas/horários deste período, a estimativa de conclusão passou de "
                f"{ideal_semesters} para {adjusted_semesters} semestre(s)."
            )

        total_credits = sum(int((o.disciplina or {}).get("creditos") or 0) for o in best_selection)
        return EnrollmentRecommendationOut(
            ofertas_recomendadas=best_selection,
            total_creditos=total_credits,
            max_creditos_semestre=ctx.max_creditos_semestre,
            semestres_estimados_fluxo_ideal=ideal_semesters,
            semestres_restantes_ajustados=adjusted_semesters,
            disciplinas_ideais_nao_ofertadas=nao_ofertadas,
            disciplinas_ideais_com_conflito=com_conflito,
            avisos=avisos,
        )

    def apply_recommendation(
        self, user_id: UUID, period_id: UUID, expected: list[UUID] | None = None,
    ) -> EnrollmentOut:
        profile = self._require_profile(user_id, "ALUNO")
        period = self._student_period(user_id, period_id, profile=profile)
        previous = self._draft_items(user_id, period_id, expected=expected)
        rec = self._recommend_enrollment(user_id, period_id, profile, period)
        if not rec.ofertas_recomendadas:
            raise HTTPException(
                status_code=409,
                detail="Não há ofertas elegíveis disponíveis neste período para preencher a matrícula automaticamente.",
            )

        return self._save_selection(user_id, period, previous, [o.id for o in rec.ofertas_recomendadas])

    def _validate_selected_offers(
        self, student_id: UUID, flow_id: UUID, items: list[dict], period_id: UUID,
    ) -> None:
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
            if str(offer["periodo_id"]) != str(period_id):
                raise HTTPException(status_code=400, detail="A oferta não pertence ao período informado.")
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

            if not offer.get("horarios") or int(discipline.get("creditos") or 0) <= 0:
                raise HTTPException(status_code=409, detail=f"A oferta de '{disc_name}' está incompleta.")
            total_credits += int(discipline["creditos"])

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
        if not flow:
            raise HTTPException(status_code=409, detail="Fluxo curricular indisponível.")
        if total_credits > int(flow["max_creditos_semestre"]):
            raise HTTPException(
                status_code=409,
                detail=f"A seleção ultrapassa o limite de {flow['max_creditos_semestre']} créditos do fluxo ({total_credits} selecionados).",
            )

    def get_my_enrollment(self, user_id: UUID, period_id: UUID) -> EnrollmentOut:
        period = self._student_period(user_id, period_id, history=True)
        enrollment = self.repository.get_enrollment(user_id, period_id)
        if not enrollment or (not self._period_is_open(period) and enrollment["status"] != "ENVIADA"):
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
