from collections import defaultdict
from typing import Literal
from uuid import UUID

from fastapi import HTTPException

from app.modules.simulations.planner import CurriculumContext, CurriculumPlanner, InfeasiblePlan, PlannerNode
from app.modules.simulations.repository import SimulationRepository
from app.modules.simulations.schemas import (
    MAX_SIMULATION_SEMESTERS,
    AreaOut,
    DisciplineCatalogItem,
    DisciplineConclusionSimulationOut,
    DisciplineImpactItemOut,
    FocusOut,
    PathRecommendationOut,
    PriorityOut,
    RecommendedDisciplineOut,
    RecommendedSemesterOut,
    SimulationItemCreate,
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

    def _require_owned_simulation(self, student_id: UUID, simulation_id: UUID) -> tuple[dict, dict]:
        profile = self._require_student(student_id)
        simulation = self.repository.get_simulation(simulation_id)
        if not simulation:
            raise HTTPException(status_code=404, detail="Simulação não encontrada.")
        if str(simulation["aluno_id"]) != str(student_id):
            raise HTTPException(status_code=403, detail="Você não tem acesso a esta simulação.")
        return profile, simulation

    def _load_planner_context(self, student_id: UUID, profile: dict) -> CurriculumContext:
        flow_id = UUID(str(profile["fluxo_id"]))
        flow = self.repository.get_flow(flow_id)
        if not flow:
            raise HTTPException(status_code=409, detail="O fluxo curricular do aluno não foi encontrado.")
        max_credits = int(flow.get("max_creditos_semestre", 24) or 0)
        min_opt_credits = int(flow.get("creditos_optativas_minimos") or 0)

        flow_discs = self.repository.list_flow_disciplines(flow_id)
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
        list_area_links_fn = getattr(self.repository, "list_discipline_area_links", lambda _ids: [])
        area_links = list_area_links_fn(fd_uuids)

        list_course_areas_fn = getattr(self.repository, "list_areas", None)
        if list_course_areas_fn is not None and profile.get("curso_id"):
            areas_by_id = {
                str(a["id"]): a for a in list_course_areas_fn(UUID(str(profile["curso_id"])))
            }
        else:
            list_areas_by_ids_fn = getattr(self.repository, "list_areas_by_ids", lambda _ids: [])
            area_ids_list = list({UUID(str(link["area_id"])) for link in area_links})
            areas_by_id = {str(a["id"]): a for a in list_areas_by_ids_fn(area_ids_list)}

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
            for row in self.repository.list_student_progress(student_id)
        }
        list_priorities_fn = getattr(self.repository, "list_priorities", lambda _sid: [])
        priorities_by_fd = {
            str(row["fluxo_disciplina_id"]): int(row["peso"])
            for row in list_priorities_fn(student_id)
        }
        list_focus_fn = getattr(self.repository, "list_focus_areas", lambda _sid: [])
        focus_area_ids = {
            str(row["area_id"])
            for row in list_focus_fn(student_id)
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

    @staticmethod
    def _serialize_schedule(
        schedule: list[tuple[int, list[PlannerNode]]],
        critical_ids: set[str],
        focus_areas: set[str],
        semester_offset: int = 0,
    ) -> list[RecommendedSemesterOut]:
        semesters_out: list[RecommendedSemesterOut] = []
        for sem_num, disc_nodes in schedule:
            shifted_sem = sem_num + semester_offset
            items_out = [
                RecommendedDisciplineOut(
                    fluxo_disciplina_id=UUID(n.fd_id),
                    disciplina_id=UUID(n.disciplina_id),
                    semestre_recomendado=shifted_sem,
                    semestre_matriz=n.semestre_sugerido,
                    tipo=n.tipo,
                    creditos=n.creditos,
                    prioridade=n.prioridade if n.prioridade > 0 else None,
                    eh_caminho_critico=n.fd_id in critical_ids,
                    corresponde_foco=bool(n.area_ids & focus_areas),
                    disciplina=n.disciplina_raw,
                    pre_requisitos=[UUID(req_id) for req_id in n.prereq_ids],
                    areas=n.areas_raw,
                )
                for n in disc_nodes
            ]
            semesters_out.append(
                RecommendedSemesterOut(
                    semestre_recomendado=shifted_sem,
                    total_creditos=sum(n.creditos for n in disc_nodes),
                    disciplinas=items_out,
                )
            )
        return semesters_out

    def _run_recommendation(
        self,
        student_id: UUID,
        mode: Literal["MELHOR_CAMINHO", "PREFERENCIA_AREA"],
        area_ids: list[UUID] | None = None,
        considerar_cursando: bool = True,
    ) -> PathRecommendationOut:
        profile = self._require_student(student_id)
        ctx = self._load_planner_context(student_id, profile)
        planner = CurriculumPlanner(ctx)

        focus_override: set[str] | None = None
        if area_ids is not None:
            focus_override = set()
            for aid in area_ids:
                aid_str = str(aid)
                if aid_str not in ctx.areas_by_id:
                    raise HTTPException(
                        status_code=400,
                        detail="Uma das áreas de interesse informadas não pertence ao curso do aluno.",
                    )
                focus_override.add(aid_str)

        applied_focus = focus_override if focus_override is not None else ctx.focus_area_ids
        plan = planner.plan_graduation(
            mode=mode if applied_focus else "MELHOR_CAMINHO",
            focus_areas=applied_focus,
            considerar_cursando=considerar_cursando,
        )
        semesters_out = self._serialize_schedule(plan["schedule"], plan["critical_ids"], applied_focus)
        next_semester = semesters_out[0].disciplinas if semesters_out else []
        total_planned_credits = sum(sem.total_creditos for sem in semesters_out)

        applied_areas_out = [
            AreaOut(**ctx.areas_by_id[aid])
            for aid in sorted(applied_focus, key=lambda k: ctx.areas_by_id[k]["nome"].lower())
            if aid in ctx.areas_by_id
        ]
        avisos = list(plan["avisos"])
        if mode == "PREFERENCIA_AREA" and not applied_focus:
            avisos.append(
                "Nenhuma área de interesse foi selecionada; a recomendação usou o melhor caminho geral."
            )

        return PathRecommendationOut(
            modo=mode,
            semestres_restantes=plan["semestres_restantes"],
            max_creditos_semestre=ctx.max_creditos_semestre,
            creditos_optativas_minimos=ctx.creditos_optativas_minimos,
            creditos_pendentes_planejados=total_planned_credits,
            ja_concluido=plan["ja_concluido"],
            conclui_no_semestre_atual=plan["conclui_no_semestre_atual"],
            areas_foco_aplicadas=applied_areas_out,
            proximo_semestre=next_semester,
            semestres=semesters_out,
            caminho_critico_ids=[UUID(cid) for cid in sorted(plan["critical_ids"])],
            avisos=avisos,
        )

    def calcular_melhor_caminho(
        self,
        student_id: UUID,
        considerar_cursando: bool = True,
    ) -> PathRecommendationOut:
        return self._run_recommendation(
            student_id,
            mode="MELHOR_CAMINHO",
            considerar_cursando=considerar_cursando,
        )

    def melhor_caminho_preferencia(
        self,
        student_id: UUID,
        area_ids: list[UUID] | None = None,
        considerar_cursando: bool = True,
    ) -> PathRecommendationOut:
        return self._run_recommendation(
            student_id,
            mode="PREFERENCIA_AREA",
            area_ids=area_ids,
            considerar_cursando=considerar_cursando,
        )

    def simular_conclusao_disciplina(
        self,
        student_id: UUID,
        flow_discipline_id: UUID,
        considerar_cursando: bool = True,
    ) -> DisciplineConclusionSimulationOut:
        profile = self._require_student(student_id)
        ctx = self._load_planner_context(student_id, profile)
        target_str = str(flow_discipline_id)
        if target_str not in ctx.nodes:
            raise HTTPException(
                status_code=404,
                detail="Disciplina não encontrada no fluxo curricular do aluno.",
            )

        planner = CurriculumPlanner(ctx)
        try:
            res = planner.plan_discipline_conclusion(target_str, considerar_cursando=considerar_cursando)
        except InfeasiblePlan as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        trilha_out = self._serialize_schedule(res["trilha_schedule"], set(), ctx.focus_area_ids)

        def to_impact_item(n: PlannerNode) -> DisciplineImpactItemOut:
            return DisciplineImpactItemOut(
                fluxo_disciplina_id=UUID(n.fd_id),
                nome=n.nome,
                codigo=n.codigo or None,
                semestre=n.semestre_sugerido,
                tipo=n.tipo,
            )

        return DisciplineConclusionSimulationOut(
            disciplina_alvo=to_impact_item(res["node"]),
            status_atual=res["status_atual"],
            semestre_conclusao_alvo=res["semestre_conclusao_alvo"],
            eh_caminho_critico=res["eh_caminho_critico"],
            semestres_formatura_atuais=res["semestres_formatura_atuais"],
            semestres_formatura_apos_concluir=res["semestres_formatura_apos_concluir"],
            reducao_semestres_formatura=res["reducao_semestres_formatura"],
            trilha_ate_alvo=trilha_out,
            dependentes_diretos=[to_impact_item(n) for n in res["dependentes_diretos"]],
            dependentes_transitivos=[to_impact_item(n) for n in res["dependentes_transitivos"]],
            optativas_desbloqueadas=[to_impact_item(n) for n in res["optativas_desbloqueadas"]],
        )

    def _evaluate_scenario_items(
        self,
        ctx: CurriculumContext,
        raw_items: list[dict],
        *,
        require_non_empty: bool,
    ) -> SimulationValidationOut:
        limit = ctx.max_creditos_semestre
        planner = CurriculumPlanner(ctx)
        satisfied_before_sim = planner.satisfied_ids(considerar_cursando=True)
        completed = planner.satisfied_ids(considerar_cursando=False)

        errors: list[str] = []
        if not raw_items and require_non_empty:
            errors.append("Adicione ao menos uma disciplina para validar a simulação.")
        credits_by_semester: dict[int, int] = {}
        selected_semesters: dict[str, int] = {}

        for item in raw_items:
            fd_id = str(item["fluxo_disciplina_id"])
            semester = int(item["semestre_simulado"])
            if fd_id in selected_semesters:
                dup_name = ctx.nodes[fd_id].nome if fd_id in ctx.nodes else fd_id
                errors.append(f"A disciplina '{dup_name}' aparece duplicada na simulação.")
                continue
            selected_semesters[fd_id] = semester

        for item in raw_items:
            fd_id = str(item["fluxo_disciplina_id"])
            node = ctx.nodes.get(fd_id)
            if not node:
                errors.append(f"A disciplina {fd_id} não pertence ao fluxo do aluno.")
                continue

            semester = int(item["semestre_simulado"])
            if fd_id in completed:
                errors.append(f"A disciplina '{node.nome}' já foi concluída e não deve estar na simulação.")

            credits_by_semester[semester] = credits_by_semester.get(semester, 0) + node.creditos

            for req_id in node.prereq_ids:
                req_semester = selected_semesters.get(req_id)
                if req_id not in satisfied_before_sim and (req_semester is None or req_semester >= semester):
                    req_name = ctx.nodes[req_id].nome if req_id in ctx.nodes else req_id
                    errors.append(
                        f"A disciplina '{node.nome}' ({semester}º semestre simulado) exige o pré-requisito "
                        f"'{req_name}' concluído em semestre anterior."
                    )

        for semester, credits in sorted(credits_by_semester.items()):
            if credits > limit:
                errors.append(f"O {semester}º semestre possui {credits} créditos, acima do limite de {limit}.")

        max_sim_semester = max(credits_by_semester.keys()) if credits_by_semester else 0
        valid_sim_ids = {fd_id for fd_id in selected_semesters if fd_id in ctx.nodes}
        projected_satisfied = satisfied_before_sim | valid_sim_ids

        remaining_mandatory, remaining_opt_credits = planner.remaining_requirements(projected_satisfied)
        post_plan = planner.plan_graduation(extra_satisfied=valid_sim_ids)
        extra_semesters = post_plan["semestres_restantes"]
        errors.extend(post_plan["avisos"])
        min_feasible = extra_semesters
        if valid_sim_ids and extra_semesters is not None:
            reorganized = planner.plan_graduation(required_ids=valid_sim_ids)
            errors.extend(reorganized["avisos"])
            min_feasible = reorganized["semestres_restantes"]
        is_valid = not errors
        total_estimated = max_sim_semester + extra_semesters if is_valid and extra_semesters is not None else None
        if total_estimated is not None and min_feasible is not None:
            min_feasible = min(min_feasible, total_estimated)

        projected_continuation = (
            self._serialize_schedule(
                post_plan["schedule"],
                post_plan["critical_ids"],
                post_plan["focus_areas"],
                semester_offset=max_sim_semester,
            )
            if is_valid
            else []
        )

        return SimulationValidationOut(
            valida=is_valid,
            erros=errors,
            creditos_por_semestre=credits_by_semester,
            limite_creditos_semestre=limit,
            semestres_simulados=max_sim_semester,
            semestres_restantes_estimados=total_estimated,
            semestres_minimos_viaveis=min_feasible,
            semestres_adicionais_pos_simulacao=extra_semesters if min_feasible is not None else None,
            conclui_graduacao=is_valid and not remaining_mandatory and not remaining_opt_credits,
            obrigatorias_faltantes=len(remaining_mandatory),
            creditos_optativas_faltantes=remaining_opt_credits,
            proximos_semestres_projetados=projected_continuation,
        )

    def simulate_ephemeral_scenario(
        self,
        student_id: UUID,
        items: list[SimulationItemCreate],
    ) -> SimulationValidationOut:
        """Valida e estima o tempo de conclusão de um cenário descartável sem persistir no banco (US12)."""
        profile = self._require_student(student_id)
        ctx = self._load_planner_context(student_id, profile)
        raw_items = [
            {
                "fluxo_disciplina_id": str(i.fluxo_disciplina_id),
                "semestre_simulado": i.semestre_simulado,
            }
            for i in items
        ]
        return self._evaluate_scenario_items(ctx, raw_items, require_non_empty=False)

    @staticmethod
    def _automatic_schedule(
        ctx: CurriculumContext, requested_ids: set[str],
    ) -> tuple[list[tuple[int, list[PlannerNode]]], set[str]]:
        planner = CurriculumPlanner(ctx)
        satisfied = planner.satisfied_ids()
        if requested_ids:
            schedule, critical_ids, errors = planner.schedule_targets(
                requested_ids, satisfied, "MELHOR_CAMINHO", ctx.focus_area_ids,
            )
            if not schedule and not errors:
                errors = ["As disciplinas selecionadas já foram concluídas ou estão em curso."]
        else:
            plan = planner.plan_graduation()
            schedule, critical_ids, errors = plan["schedule"], plan["critical_ids"], plan["avisos"]
        if errors:
            raise HTTPException(status_code=409, detail=" ".join(errors))
        if len(schedule) > MAX_SIMULATION_SEMESTERS:
            raise HTTPException(
                status_code=409, detail=f"A rota ultrapassa o limite de {MAX_SIMULATION_SEMESTERS} semestres da simulação.",
            )
        return schedule, critical_ids

    def auto_organize_ephemeral(
        self,
        student_id: UUID,
        items: list[SimulationItemCreate],
    ) -> list[RecommendedSemesterOut]:
        """Organiza automaticamente as disciplinas informadas (ou toda a rota restante se vazio) em semestres válidos."""
        profile = self._require_student(student_id)
        ctx = self._load_planner_context(student_id, profile)
        schedule, critical_ids = self._automatic_schedule(ctx, {str(i.fluxo_disciplina_id) for i in items})
        return self._serialize_schedule(schedule, critical_ids, ctx.focus_area_ids)

    def auto_organize_simulation(self, student_id: UUID, simulation_id: UUID) -> SimulationOut:
        """Reorganiza os itens de uma simulação salva em semestres válidos (ou preenche com melhor caminho se vazia)."""
        profile, simulation = self._require_owned_simulation(student_id, simulation_id)
        flow_id = UUID(str(profile["fluxo_id"]))
        ctx = self._load_planner_context(student_id, profile)
        existing = self.repository.list_simulation_items(simulation_id)
        schedule, _ = self._automatic_schedule(ctx, {str(i["fluxo_disciplina_id"]) for i in existing})
        new_pairs = [
            (UUID(node.fd_id), sem_num)
            for sem_num, disc_nodes in schedule
            for node in disc_nodes
        ]

        if hasattr(self.repository, "clear_simulation_items"):
            self.repository.clear_simulation_items(simulation_id)
        else:
            for old in existing:
                self.repository.delete_simulation_item(simulation_id, UUID(str(old["fluxo_disciplina_id"])))

        if new_pairs:
            if hasattr(self.repository, "add_simulation_items_batch"):
                self.repository.add_simulation_items_batch(simulation_id, new_pairs)
            else:
                for fd_id, sem in new_pairs:
                    self.repository.add_simulation_item(simulation_id, fd_id, sem)

        updated_sim = self.repository.touch_simulation(simulation_id) or simulation
        return self._build_simulations([updated_sim], flow_id)[0]

    def list_simulations(self, student_id: UUID) -> list[SimulationOut]:
        profile = self._require_student(student_id)
        rows = self.repository.list_simulations(student_id)
        return self._build_simulations(rows, UUID(str(profile["fluxo_id"])))

    def create_simulation(
        self,
        student_id: UUID,
        name: str,
        initial_items: list[SimulationItemCreate] | None = None,
        fill_best_path: bool = False,
    ) -> SimulationOut:
        profile = self._require_student(student_id)
        flow_id = UUID(str(profile["fluxo_id"]))

        if not initial_items and fill_best_path:
            ctx = self._load_planner_context(student_id, profile)
            schedule, _ = self._automatic_schedule(ctx, set())
            initial_items = [
                SimulationItemCreate(fluxo_disciplina_id=UUID(node.fd_id), semestre_simulado=sem_num)
                for sem_num, disc_nodes in schedule
                for node in disc_nodes
            ]

        batch_pairs: list[tuple[UUID, int]] = []
        if initial_items:
            flow_discs = {str(fd["id"]): fd for fd in self.repository.list_flow_disciplines(flow_id)}
            completed_ids = {
                str(r["fluxo_disciplina_id"])
                for r in self.repository.list_student_progress(student_id)
                if r.get("status") == "CONCLUIDA"
            }
            seen: set[str] = set()
            for item in initial_items:
                fd_str = str(item.fluxo_disciplina_id)
                if fd_str in seen:
                    raise HTTPException(status_code=409, detail="Há disciplinas duplicadas nos itens da simulação.")
                seen.add(fd_str)
                if fd_str not in flow_discs:
                    raise HTTPException(status_code=400, detail="Uma das disciplinas não pertence ao fluxo curricular do aluno.")
                if fd_str in completed_ids:
                    raise HTTPException(status_code=409, detail="Uma disciplina já concluída não pode ser adicionada à simulação.")
                batch_pairs.append((item.fluxo_disciplina_id, item.semestre_simulado))

        simulation = self.repository.create_simulation(student_id, name)
        sim_id = UUID(str(simulation["id"]))
        if batch_pairs:
            try:
                if hasattr(self.repository, "add_simulation_items_batch"):
                    self.repository.add_simulation_items_batch(sim_id, batch_pairs)
                else:
                    for fd_id, sem in batch_pairs:
                        self.repository.add_simulation_item(sim_id, fd_id, sem)
            except Exception:
                try:
                    self.repository.delete_simulation(sim_id)
                except Exception:
                    pass
                raise
        return self._build_simulations([simulation], flow_id)[0]

    def get_simulation(self, student_id: UUID, simulation_id: UUID) -> SimulationOut:
        profile, simulation = self._require_owned_simulation(student_id, simulation_id)
        return self._build_simulations([simulation], UUID(str(profile["fluxo_id"])))[0]

    def update_simulation(self, student_id: UUID, simulation_id: UUID, name: str) -> SimulationOut:
        profile, _ = self._require_owned_simulation(student_id, simulation_id)
        updated = self.repository.update_simulation(simulation_id, name)
        if not updated:
            raise HTTPException(status_code=404, detail="Simulação não encontrada.")
        return self._build_simulations([updated], UUID(str(profile["fluxo_id"])))[0]

    def delete_simulation(self, student_id: UUID, simulation_id: UUID) -> None:
        self._require_owned_simulation(student_id, simulation_id)
        self.repository.delete_simulation(simulation_id)

    def add_item(self, student_id: UUID, simulation_id: UUID, flow_discipline_id: UUID, semester: int) -> SimulationOut:
        profile, simulation = self._require_owned_simulation(student_id, simulation_id)
        flow_discipline = self.repository.get_flow_discipline(flow_discipline_id)
        if not flow_discipline or str(flow_discipline["fluxo_id"]) != str(profile["fluxo_id"]):
            raise HTTPException(status_code=400, detail="A disciplina não pertence ao fluxo curricular do aluno.")

        progress = self.repository.list_student_progress(student_id)
        if any(
            str(row["fluxo_disciplina_id"]) == str(flow_discipline_id) and row.get("status") == "CONCLUIDA"
            for row in progress
        ):
            raise HTTPException(status_code=409, detail="Esta disciplina já foi concluída e não pode ser adicionada à simulação.")

        if any(str(item["fluxo_disciplina_id"]) == str(flow_discipline_id) for item in self.repository.list_simulation_items(simulation_id)):
            raise HTTPException(status_code=409, detail="Esta disciplina já está na simulação.")

        self.repository.add_simulation_item(simulation_id, flow_discipline_id, semester)
        updated_sim = self.repository.touch_simulation(simulation_id) or simulation
        return self._build_simulations([updated_sim], UUID(str(profile["fluxo_id"])))[0]

    def update_item(self, student_id: UUID, simulation_id: UUID, flow_discipline_id: UUID, semester: int) -> SimulationOut:
        profile, simulation = self._require_owned_simulation(student_id, simulation_id)
        updated = self.repository.update_simulation_item(simulation_id, flow_discipline_id, semester)
        if not updated:
            raise HTTPException(status_code=404, detail="Disciplina não encontrada nesta simulação.")
        updated_sim = self.repository.touch_simulation(simulation_id) or simulation
        return self._build_simulations([updated_sim], UUID(str(profile["fluxo_id"])))[0]

    def delete_item(self, student_id: UUID, simulation_id: UUID, flow_discipline_id: UUID) -> SimulationOut:
        profile, simulation = self._require_owned_simulation(student_id, simulation_id)
        items = self.repository.list_simulation_items(simulation_id)
        if not any(str(item["fluxo_disciplina_id"]) == str(flow_discipline_id) for item in items):
            raise HTTPException(status_code=404, detail="Disciplina não encontrada nesta simulação.")
        self.repository.delete_simulation_item(simulation_id, flow_discipline_id)
        updated_sim = self.repository.touch_simulation(simulation_id) or simulation
        return self._build_simulations([updated_sim], UUID(str(profile["fluxo_id"])))[0]

    def validate_simulation(self, student_id: UUID, simulation_id: UUID) -> SimulationValidationOut:
        profile, _ = self._require_owned_simulation(student_id, simulation_id)
        ctx = self._load_planner_context(student_id, profile)
        items = self.repository.list_simulation_items(simulation_id)
        return self._evaluate_scenario_items(ctx, items, require_non_empty=True)

    def list_catalog(self, student_id: UUID) -> list[DisciplineCatalogItem]:
        profile = self._require_student(student_id)
        flow_id = UUID(str(profile["fluxo_id"]))

        flow_disciplines = self.repository.list_flow_disciplines(flow_id)
        if not flow_disciplines:
            return []

        progress = {str(row["fluxo_disciplina_id"]): row for row in self.repository.list_student_progress(student_id)}
        priorities = {str(row["fluxo_disciplina_id"]): row["peso"] for row in self.repository.list_priorities(student_id)}

        disc_ids = list({UUID(str(fd["disciplina_id"])) for fd in flow_disciplines})
        disciplines_by_id = {str(d["id"]): d for d in self.repository.list_disciplines_by_ids(disc_ids)}

        prereqs_by_fd: dict[str, list[UUID]] = defaultdict(list)
        for rel in self.repository.list_prerequisites_by_flow(flow_id):
            prereqs_by_fd[str(rel["fluxo_disciplina_id"])].append(UUID(str(rel["requisito_id"])))

        fd_ids = [UUID(str(fd["id"])) for fd in flow_disciplines]
        area_links = self.repository.list_discipline_area_links(fd_ids)
        area_ids = list({UUID(str(link["area_id"])) for link in area_links})
        areas_by_id = {str(a["id"]): a for a in self.repository.list_areas_by_ids(area_ids)}

        areas_by_fd: dict[str, list[dict]] = defaultdict(list)
        for link in area_links:
            area = areas_by_id.get(str(link["area_id"]))
            if area:
                areas_by_fd[str(link["fluxo_disciplina_id"])].append(area)

        result = []
        for fd in flow_disciplines:
            fd_id_str = str(fd["id"])
            discipline = disciplines_by_id.get(str(fd["disciplina_id"]))
            if not discipline:
                continue
            result.append(
                DisciplineCatalogItem(
                    fluxo_disciplina_id=UUID(fd_id_str),
                    fluxo_id=flow_id,
                    disciplina_id=UUID(str(fd["disciplina_id"])),
                    semestre=fd["semestre"],
                    tipo=fd["tipo"],
                    disciplina=discipline,
                    pre_requisitos=prereqs_by_fd.get(fd_id_str, []),
                    areas=areas_by_fd.get(fd_id_str, []),
                    progresso=progress.get(fd_id_str, {}).get("status"),
                    prioridade=priorities.get(fd_id_str),
                )
            )
        return result

    def list_progress(self, student_id: UUID) -> list[StudentProgressOut]:
        self._require_student(student_id)
        rows = self.repository.list_student_progress(student_id)
        if not rows:
            return []
        fd_ids = [UUID(str(r["fluxo_disciplina_id"])) for r in rows]
        fds_by_id = {str(fd["id"]): fd for fd in self.repository.list_flow_disciplines_by_ids(fd_ids)}
        disc_ids = list({UUID(str(fd["disciplina_id"])) for fd in fds_by_id.values()})
        discs_by_id = {str(d["id"]): d for d in self.repository.list_disciplines_by_ids(disc_ids)}

        result = []
        for row in rows:
            fd = fds_by_id.get(str(row["fluxo_disciplina_id"]))
            discipline = discs_by_id.get(str(fd["disciplina_id"])) if fd else None
            result.append(StudentProgressOut(**{**row, "disciplina": discipline}))
        return result

    def list_areas(self, student_id: UUID) -> list[AreaOut]:
        profile = self._require_student(student_id)
        return [AreaOut(**row) for row in self.repository.list_areas(UUID(str(profile["curso_id"])))]

    def list_priorities(self, student_id: UUID) -> list[PriorityOut]:
        profile = self._require_student(student_id)
        rows = self.repository.list_priorities(student_id)
        if not rows:
            return []
        fd_ids = [UUID(str(r["fluxo_disciplina_id"])) for r in rows]
        fds_by_id = {str(fd["id"]): fd for fd in self.repository.list_flow_disciplines_by_ids(fd_ids)}
        disc_ids = list({UUID(str(fd["disciplina_id"])) for fd in fds_by_id.values()})
        discs_by_id = {str(d["id"]): d for d in self.repository.list_disciplines_by_ids(disc_ids)}

        result = []
        for row in rows:
            fd = fds_by_id.get(str(row["fluxo_disciplina_id"]))
            if not fd or str(fd["fluxo_id"]) != str(profile["fluxo_id"]):
                continue
            discipline = discs_by_id.get(str(fd["disciplina_id"]))
            result.append(PriorityOut(**{**row, "disciplina": discipline}))
        return result

    def set_priority(self, student_id: UUID, flow_discipline_id: UUID, weight: int) -> PriorityOut:
        profile = self._require_student(student_id)
        flow_discipline = self.repository.get_flow_discipline(flow_discipline_id)
        if not flow_discipline or str(flow_discipline["fluxo_id"]) != str(profile["fluxo_id"]):
            raise HTTPException(status_code=400, detail="A disciplina não pertence ao fluxo curricular do aluno.")
        row = self.repository.set_priority(student_id, flow_discipline_id, weight)
        discipline = self.repository.get_discipline(UUID(str(flow_discipline["disciplina_id"])))
        return PriorityOut(**{**row, "disciplina": discipline})

    def delete_priority(self, student_id: UUID, flow_discipline_id: UUID) -> None:
        profile = self._require_student(student_id)
        flow_discipline = self.repository.get_flow_discipline(flow_discipline_id)
        if not flow_discipline or str(flow_discipline["fluxo_id"]) != str(profile["fluxo_id"]):
            raise HTTPException(status_code=404, detail="Prioridade não encontrada.")
        self.repository.delete_priority(student_id, flow_discipline_id)

    def list_focus_areas(self, student_id: UUID) -> list[FocusOut]:
        self._require_student(student_id)
        rows = self.repository.list_focus_areas(student_id)
        if not rows:
            return []
        area_ids = list({UUID(str(r["area_id"])) for r in rows})
        areas_by_id = {str(a["id"]): a for a in self.repository.list_areas_by_ids(area_ids)}
        return [FocusOut(**{**row, "area": areas_by_id.get(str(row["area_id"]))}) for row in rows]

    def add_focus_area(self, student_id: UUID, area_id: UUID) -> FocusOut:
        profile = self._require_student(student_id)
        area = self.repository.get_area(area_id)
        if not area or str(area["curso_id"]) != str(profile["curso_id"]):
            raise HTTPException(status_code=400, detail="A área de interesse não pertence ao curso do aluno.")
        row = self.repository.add_focus_area(student_id, area_id)
        return FocusOut(**{**row, "area": area})

    def delete_focus_area(self, student_id: UUID, area_id: UUID) -> None:
        profile = self._require_student(student_id)
        area = self.repository.get_area(area_id)
        if not area or str(area["curso_id"]) != str(profile["curso_id"]):
            raise HTTPException(status_code=404, detail="Área de interesse não encontrada.")
        self.repository.delete_focus_area(student_id, area_id)

    def _build_simulations(self, simulations: list[dict], flow_id: UUID) -> list[SimulationOut]:
        """Monta uma ou mais simulações em lote (elimina N+1 queries)."""
        if not simulations:
            return []

        sim_ids = [UUID(str(s["id"])) for s in simulations]
        all_items = self.repository.list_simulation_items_by_simulations(sim_ids)

        if not all_items:
            return [SimulationOut(**{**s, "itens": []}) for s in simulations]

        fd_ids = list({UUID(str(i["fluxo_disciplina_id"])) for i in all_items})
        fds_by_id = {str(fd["id"]): fd for fd in self.repository.list_flow_disciplines_by_ids(fd_ids)}
        disc_ids = list({UUID(str(fd["disciplina_id"])) for fd in fds_by_id.values()})
        discs_by_id = {str(d["id"]): d for d in self.repository.list_disciplines_by_ids(disc_ids)}

        prereqs_by_fd: dict[str, list[str]] = defaultdict(list)
        for rel in self.repository.list_prerequisites_by_flow(flow_id):
            prereqs_by_fd[str(rel["fluxo_disciplina_id"])].append(str(rel["requisito_id"]))

        area_links = self.repository.list_discipline_area_links(fd_ids)
        area_ids = list({UUID(str(l["area_id"])) for l in area_links})
        areas_by_id = {str(a["id"]): a for a in self.repository.list_areas_by_ids(area_ids)}
        areas_by_fd: dict[str, list[dict]] = defaultdict(list)
        for link in area_links:
            area = areas_by_id.get(str(link["area_id"]))
            if area:
                areas_by_fd[str(link["fluxo_disciplina_id"])].append(area)

        items_by_sim: dict[str, list[dict]] = defaultdict(list)
        for item in all_items:
            fd_id_str = str(item["fluxo_disciplina_id"])
            fd = fds_by_id.get(fd_id_str)
            discipline = discs_by_id.get(str(fd["disciplina_id"])) if fd else None
            items_by_sim[str(item["simulacao_id"])].append(
                {
                    **item,
                    "disciplina": discipline,
                    "pre_requisitos": prereqs_by_fd.get(fd_id_str, []),
                    "areas": areas_by_fd.get(fd_id_str, []),
                }
            )

        return [
            SimulationOut(**{**sim, "itens": items_by_sim.get(str(sim["id"]), [])})
            for sim in simulations
        ]
