from collections import defaultdict
from uuid import UUID

from fastapi import HTTPException, status

from app.modules.flows.repository import FlowRepository
from app.modules.flows.schemas import (
    BaseFlowSummaryOut,
    FlowDisciplineOut,
    FlowFromTemplateCreate,
    FlowOut,
    InterestAreaOut,
)


class FlowService:
    def __init__(self, repository: FlowRepository):
        self.repository = repository

    def _require_profile(self, user_id: UUID, expected_role: str | None = None) -> dict:
        profile = self.repository.get_profile(user_id)
        if not profile:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Perfil não encontrado.")
        if expected_role and profile.get("papel") != expected_role:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Você não possui permissão para esta operação.")
        if profile.get("papel") == "COORDENADOR" and not profile.get("aprovado"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="O cadastro do coordenador ainda não foi aprovado.")
        return profile

    def _require_coordinator(self, user_id: UUID) -> dict:
        profile = self._require_profile(user_id, "COORDENADOR")
        if not profile.get("curso_id"):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="O coordenador não possui curso vinculado.")
        return profile

    def _require_flow_access(self, user_id: UUID, flow_id: UUID, coordinator_only: bool = False) -> tuple[dict, dict]:
        profile = self._require_profile(user_id)
        flow = self.repository.get_flow(flow_id)
        if not flow:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fluxo curricular não encontrado.")

        if profile.get("papel") == "COORDENADOR":
            if not profile.get("aprovado"):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="O cadastro do coordenador ainda não foi aprovado.")
            if str(flow.get("curso_id")) != str(profile.get("curso_id")):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Este fluxo não pertence ao curso do coordenador.")
        elif profile.get("papel") == "ALUNO":
            if coordinator_only:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Esta operação é exclusiva da coordenação.")
            if str(profile.get("fluxo_id")) != str(flow_id):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Este não é o fluxo curricular vinculado ao seu perfil.")
        else:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Papel de usuário sem permissão para acessar fluxos.")
        return profile, flow

    def _require_draft(self, flow: dict) -> None:
        if flow.get("status") != "RASCUNHO":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Somente fluxos em rascunho podem ser alterados.")

    def _build_flows(self, rows: list[dict]) -> list[FlowOut]:
        """Monta um ou mais fluxos usando consultas em lote (elimina N+1 queries)."""
        if not rows:
            return []

        flow_ids = [UUID(str(row["id"])) for row in rows]
        all_items = self.repository.list_flow_disciplines_by_flows(flow_ids)

        discipline_ids = list({UUID(str(item["disciplina_id"])) for item in all_items})
        disciplines_by_id = {
            str(d["id"]): d for d in self.repository.list_disciplines_by_ids(discipline_ids)
        }

        prereqs_by_fd: dict[str, list[UUID]] = defaultdict(list)
        for relation in self.repository.list_prerequisites_by_flows(flow_ids):
            prereqs_by_fd[str(relation["fluxo_disciplina_id"])].append(UUID(str(relation["requisito_id"])))

        fd_ids = [UUID(str(item["id"])) for item in all_items]
        area_links = self.repository.list_discipline_area_links(fd_ids)
        area_ids = list({UUID(str(link["area_id"])) for link in area_links})
        areas_by_id = {str(a["id"]): a for a in self.repository.list_areas_by_ids(area_ids)}

        areas_by_fd: dict[str, list[dict]] = defaultdict(list)
        for link in area_links:
            area = areas_by_id.get(str(link["area_id"]))
            if area:
                areas_by_fd[str(link["fluxo_disciplina_id"])].append(area)

        items_by_flow: dict[str, list[dict]] = defaultdict(list)
        for item in all_items:
            fd_id = str(item["id"])
            built = FlowDisciplineOut(
                **item,
                disciplina=disciplines_by_id.get(str(item["disciplina_id"])),
                pre_requisitos=prereqs_by_fd.get(fd_id, []),
                areas=areas_by_fd.get(fd_id, []),
            )
            items_by_flow[str(item["fluxo_id"])].append(built.model_dump())

        return [
            FlowOut(**row, disciplinas=items_by_flow.get(str(row["id"]), []))
            for row in rows
        ]

    def _build_flow(self, row: dict) -> FlowOut:
        return self._build_flows([row])[0]

    def list_base_flows(self, user_id: UUID) -> list[BaseFlowSummaryOut]:
        """Lista modelos base disponíveis para o coordenador (do próprio curso ou publicados de outros cursos)."""
        profile = self._require_coordinator(user_id)
        own_course = str(profile["curso_id"])
        rows = [
            row
            for row in self.repository.list_base_flows()
            if str(row.get("curso_id")) == own_course or row.get("status") == "PUBLICADO"
        ]
        if not rows:
            return []

        flow_ids = [UUID(str(r["id"])) for r in rows]
        all_fds = self.repository.list_flow_disciplines_by_flows(flow_ids)
        count_by_flow: dict[str, int] = defaultdict(int)
        for fd in all_fds:
            count_by_flow[str(fd["fluxo_id"])] += 1

        course_ids = list({UUID(str(r["curso_id"])) for r in rows if r.get("curso_id")})
        courses_fn = getattr(self.repository, "list_courses_by_ids", lambda _ids: [])
        courses = {str(c["id"]): c for c in courses_fn(course_ids)}

        return [
            BaseFlowSummaryOut(
                id=UUID(str(r["id"])),
                curso_id=UUID(str(r["curso_id"])) if r.get("curso_id") else None,
                curso_nome=courses.get(str(r.get("curso_id")), {}).get("nome"),
                curso_codigo=courses.get(str(r.get("curso_id")), {}).get("codigo"),
                nome=r["nome"],
                ingresso=r["ingresso"],
                status=r["status"],
                max_creditos_semestre=int(r.get("max_creditos_semestre") or 24),
                creditos_optativas_minimos=int(r.get("creditos_optativas_minimos") or 0),
                total_disciplinas=count_by_flow.get(str(r["id"]), 0),
            )
            for r in rows
        ]

    def get_base_flow(self, user_id: UUID, template_id: UUID) -> FlowOut:
        profile = self._require_coordinator(user_id)
        flow = self.repository.get_flow(template_id)
        if not flow or not flow.get("eh_modelo_base"):
            raise HTTPException(status_code=404, detail="Modelo base de fluxo não encontrado.")
        if str(flow.get("curso_id")) != str(profile["curso_id"]) and flow.get("status") != "PUBLICADO":
            raise HTTPException(status_code=403, detail="Este modelo base ainda não está publicado para outros cursos.")
        return self._build_flow(flow)

    def create_flow_from_template(
        self,
        user_id: UUID,
        template_id: UUID,
        payload: FlowFromTemplateCreate,
    ) -> FlowOut:
        """Cria um novo fluxo em rascunho clonando a estrutura de um modelo base (mesmo curso ou curso da mesma área — US03)."""
        profile = self._require_coordinator(user_id)
        target_course_id = UUID(str(profile["curso_id"]))
        template = self.repository.get_flow(template_id)
        if not template or not template.get("eh_modelo_base"):
            raise HTTPException(status_code=404, detail="Modelo base de fluxo não encontrado.")
        if str(template.get("curso_id")) != str(target_course_id) and template.get("status") != "PUBLICADO":
            raise HTTPException(status_code=403, detail="Este modelo base não está disponível para clonagem.")

        max_creds = (
            payload.max_creditos_semestre
            if payload.max_creditos_semestre is not None
            else int(template.get("max_creditos_semestre") or 24)
        )
        min_opts = (
            payload.creditos_optativas_minimos
            if payload.creditos_optativas_minimos is not None
            else int(template.get("creditos_optativas_minimos") or 0)
        )

        new_flow = self.repository.create_flow(
            {
                "curso_id": str(target_course_id),
                "criado_por_id": str(user_id),
                "nome": payload.nome,
                "ingresso": payload.ingresso,
                "status": "RASCUNHO",
                "eh_modelo_base": False,
                "fluxo_origem_id": str(template_id),
                "max_creditos_semestre": max_creds,
                "creditos_optativas_minimos": min_opts,
            }
        )
        new_flow_id = UUID(str(new_flow["id"]))
        same_course = str(template.get("curso_id")) == str(target_course_id)

        try:
            source_items = self.repository.list_flow_disciplines(template_id)
            if source_items:
                disc_map: dict[str, str] = {}
                if same_course:
                    disc_map = {str(item["disciplina_id"]): str(item["disciplina_id"]) for item in source_items}
                else:
                    src_disc_ids = list({UUID(str(item["disciplina_id"])) for item in source_items})
                    src_discs = {str(d["id"]): d for d in self.repository.list_disciplines_by_ids(src_disc_ids)}
                    existing_course_discs = {
                        str(d["codigo"]).upper(): str(d["id"])
                        for d in self.repository.list_course_disciplines(target_course_id)
                    }
                    for src_did, src_disc in src_discs.items():
                        code_upper = str(src_disc["codigo"]).upper()
                        if code_upper in existing_course_discs:
                            disc_map[src_did] = existing_course_discs[code_upper]
                        else:
                            created_disc = self.repository.create_discipline(
                                {
                                    "curso_id": str(target_course_id),
                                    "codigo": code_upper,
                                    "nome": src_disc["nome"],
                                    "creditos": int(src_disc.get("creditos") or 4),
                                }
                            )
                            disc_map[src_did] = str(created_disc["id"])
                            existing_course_discs[code_upper] = str(created_disc["id"])

                batch_fd_rows = [
                    {
                        "fluxo_id": str(new_flow_id),
                        "disciplina_id": disc_map[str(item["disciplina_id"])],
                        "semestre": item["semestre"],
                        "tipo": item["tipo"],
                    }
                    for item in source_items
                    if str(item["disciplina_id"]) in disc_map
                ]
                created_fds = self.repository.add_flow_disciplines_batch(batch_fd_rows)
                new_fd_by_disc = {str(row["disciplina_id"]): str(row["id"]) for row in created_fds}
                id_map = {
                    str(item["id"]): new_fd_by_disc[disc_map[str(item["disciplina_id"])]]
                    for item in source_items
                    if str(item["disciplina_id"]) in disc_map
                    and disc_map[str(item["disciplina_id"])] in new_fd_by_disc
                }

                source_fd_ids = [UUID(str(item["id"])) for item in source_items]
                raw_area_links = self.repository.list_discipline_area_links(source_fd_ids)
                if raw_area_links:
                    area_map: dict[str, str] = {}
                    if same_course:
                        area_map = {str(link["area_id"]): str(link["area_id"]) for link in raw_area_links}
                    else:
                        src_area_ids = list({UUID(str(link["area_id"])) for link in raw_area_links})
                        src_areas = {str(a["id"]): a for a in self.repository.list_areas_by_ids(src_area_ids)}
                        target_areas_by_name = {
                            str(a["nome"]).strip().lower(): str(a["id"])
                            for a in self.repository.list_course_areas(target_course_id)
                        }
                        for src_aid, src_area in src_areas.items():
                            norm_name = str(src_area["nome"]).strip().lower()
                            if norm_name in target_areas_by_name:
                                area_map[src_aid] = target_areas_by_name[norm_name]
                            else:
                                created_area = self.repository.create_area(target_course_id, src_area["nome"])
                                area_map[src_aid] = str(created_area["id"])
                                target_areas_by_name[norm_name] = str(created_area["id"])

                    area_rows = [
                        {
                            "fluxo_disciplina_id": id_map[str(link["fluxo_disciplina_id"])],
                            "area_id": area_map[str(link["area_id"])],
                        }
                        for link in raw_area_links
                        if str(link["fluxo_disciplina_id"]) in id_map and str(link["area_id"]) in area_map
                    ]
                    if area_rows:
                        self.repository.add_discipline_areas_batch(area_rows)

                prereq_rows = [
                    {
                        "fluxo_id": str(new_flow_id),
                        "fluxo_disciplina_id": id_map[str(rel["fluxo_disciplina_id"])],
                        "requisito_id": id_map[str(rel["requisito_id"])],
                    }
                    for rel in self.repository.list_prerequisites(template_id)
                    if str(rel["fluxo_disciplina_id"]) in id_map and str(rel["requisito_id"]) in id_map
                ]
                if prereq_rows:
                    self.repository.add_prerequisites_batch(prereq_rows)
        except Exception:
            try:
                self.repository.delete_flow(new_flow_id)
            except Exception:
                pass
            raise

        return self._build_flow(new_flow)
    def list_published_flows(self, course_id: UUID) -> list[dict]:
        """Lista somente os fluxos publicados (não modelos base) de um curso."""
        return self.repository.list_published_flows(course_id)

    def list_flows(self, user_id: UUID) -> list[FlowOut]:
        profile = self._require_profile(user_id)
        if profile.get("papel") == "COORDENADOR":
            if not profile.get("aprovado"):
                raise HTTPException(status_code=403, detail="O cadastro do coordenador ainda não foi aprovado.")
            rows = self.repository.list_flows(UUID(str(profile["curso_id"])))
        elif profile.get("papel") == "ALUNO":
            if not profile.get("fluxo_id"):
                raise HTTPException(status_code=409, detail="O aluno não possui fluxo curricular vinculado.")
            flow = self.repository.get_flow(UUID(str(profile["fluxo_id"])))
            rows = [flow] if flow else []
        else:
            raise HTTPException(status_code=403, detail="Papel de usuário sem permissão para acessar fluxos.")
        return self._build_flows(rows)

    def get_flow(self, user_id: UUID, flow_id: UUID) -> FlowOut:
        _, flow = self._require_flow_access(user_id, flow_id)
        return self._build_flow(flow)

    def get_my_flow(self, user_id: UUID) -> FlowOut:
        profile = self._require_profile(user_id, "ALUNO")
        if not profile.get("fluxo_id"):
            raise HTTPException(status_code=404, detail="Não há fluxo curricular vinculado ao aluno.")
        return self.get_flow(user_id, UUID(str(profile["fluxo_id"])))

    def create_flow(
        self,
        user_id: UUID,
        name: str,
        ingresso: str,
        max_credits: int,
        is_base: bool,
        min_optative_credits: int = 0,
    ) -> FlowOut:
        profile = self._require_coordinator(user_id)
        created = self.repository.create_flow({
            "curso_id": str(profile["curso_id"]),
            "criado_por_id": str(user_id),
            "nome": name,
            "ingresso": ingresso,
            "status": "RASCUNHO",
            "eh_modelo_base": bool(is_base),
            "max_creditos_semestre": max_credits,
            "creditos_optativas_minimos": min_optative_credits,
        })
        return self._build_flow(created)

    def duplicate_flow(self, user_id: UUID, flow_id: UUID, name: str, ingresso: str) -> FlowOut:
        """Cria uma nova versão em rascunho copiando disciplinas, pré-requisitos e áreas em lote."""
        profile, source = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        new_flow = self.repository.create_flow({
            "curso_id": str(profile["curso_id"]),
            "criado_por_id": str(user_id),
            "nome": name,
            "ingresso": ingresso,
            "status": "RASCUNHO",
            "eh_modelo_base": False,
            "fluxo_origem_id": str(flow_id),
            "max_creditos_semestre": source["max_creditos_semestre"],
            "creditos_optativas_minimos": source.get("creditos_optativas_minimos", 0),
        })
        new_flow_id = UUID(str(new_flow["id"]))
        id_map: dict[str, str] = {}
        try:
            source_items = self.repository.list_flow_disciplines(flow_id)
            if source_items:
                batch_fd_rows = [
                    {
                        "fluxo_id": str(new_flow_id),
                        "disciplina_id": str(item["disciplina_id"]),
                        "semestre": item["semestre"],
                        "tipo": item["tipo"],
                    }
                    for item in source_items
                ]
                created_items = self.repository.add_flow_disciplines_batch(batch_fd_rows)
                new_fd_by_disc = {str(row["disciplina_id"]): str(row["id"]) for row in created_items}
                for item in source_items:
                    mapped = new_fd_by_disc.get(str(item["disciplina_id"]))
                    if mapped:
                        id_map[str(item["id"])] = mapped

                source_fd_ids = [UUID(str(item["id"])) for item in source_items]
                area_rows = [
                    {
                        "fluxo_disciplina_id": id_map[str(link["fluxo_disciplina_id"])],
                        "area_id": str(link["area_id"]),
                    }
                    for link in self.repository.list_discipline_area_links(source_fd_ids)
                    if str(link["fluxo_disciplina_id"]) in id_map
                ]
                if area_rows:
                    self.repository.add_discipline_areas_batch(area_rows)

                prereq_rows = [
                    {
                        "fluxo_id": str(new_flow_id),
                        "fluxo_disciplina_id": id_map[str(rel["fluxo_disciplina_id"])],
                        "requisito_id": id_map[str(rel["requisito_id"])],
                    }
                    for rel in self.repository.list_prerequisites(flow_id)
                    if str(rel["fluxo_disciplina_id"]) in id_map and str(rel["requisito_id"]) in id_map
                ]
                if prereq_rows:
                    self.repository.add_prerequisites_batch(prereq_rows)
        except Exception:
            try:
                self.repository.delete_flow(new_flow_id)
            except Exception:
                pass
            raise
        return self._build_flow(new_flow)

    def delete_flow(self, user_id: UUID, flow_id: UUID) -> None:
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        self._require_draft(flow)
        self.repository.delete_flow(flow_id)

    def update_flow(self, user_id: UUID, flow_id: UUID, data: dict) -> FlowOut:
        clean_data = {k: v for k, v in data.items() if v is not None}
        if not clean_data:
            raise HTTPException(status_code=422, detail="Informe ao menos um campo válido para atualização.")
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        self._require_draft(flow)
        if clean_data.get("eh_modelo_base") is True and self.repository.has_linked_students_or_periods(flow_id):
            raise HTTPException(
                status_code=409,
                detail="Não é possível marcar como modelo base um fluxo que já possui alunos ou períodos vinculados.",
            )
        updated = self.repository.update_flow(flow_id, clean_data)
        if not updated:
            raise HTTPException(status_code=404, detail="Fluxo curricular não encontrado.")
        return self._build_flow(updated)

    def list_discipline_catalog(self, user_id: UUID):
        profile = self._require_coordinator(user_id)
        return self.repository.list_course_disciplines(UUID(str(profile["curso_id"])))

    def _require_course_discipline(self, user_id: UUID, discipline_id: UUID) -> dict:
        profile = self._require_coordinator(user_id)
        discipline = self.repository.get_discipline(discipline_id)
        if not discipline or str(discipline.get("curso_id")) != str(profile["curso_id"]):
            raise HTTPException(status_code=404, detail="Disciplina não encontrada no catálogo do curso.")
        return discipline

    def create_catalog_discipline(self, user_id: UUID, data: dict) -> dict:
        profile = self._require_coordinator(user_id)
        return self.repository.create_discipline({**data, "curso_id": str(profile["curso_id"])})

    def update_catalog_discipline(self, user_id: UUID, discipline_id: UUID, data: dict) -> dict:
        discipline = self._require_course_discipline(user_id, discipline_id)
        changes = {key: value for key, value in data.items() if value != discipline.get(key)}
        if changes.get("codigo", "").upper() == discipline["codigo"].upper():
            changes.pop("codigo", None)
        if not changes:
            return discipline

        if changes.keys() & {"codigo", "creditos"}:
            locked = [f["nome"] for f in self.repository.list_flows_using_discipline(discipline_id) if f["status"] != "RASCUNHO"]
            if locked:
                raise HTTPException(
                    status_code=409,
                    detail=f"Código e créditos não podem mudar: a disciplina está em fluxo publicado ou arquivado ({', '.join(locked)}).",
                )
        return self.repository.update_discipline(discipline_id, changes)

    def delete_catalog_discipline(self, user_id: UUID, discipline_id: UUID) -> None:
        self._require_course_discipline(user_id, discipline_id)
        flows = self.repository.list_flows_using_discipline(discipline_id)
        if flows:
            names = ", ".join(f["nome"] for f in flows)
            raise HTTPException(status_code=409, detail=f"A disciplina está em uso nos fluxos: {names}.")
        self.repository.delete_discipline(discipline_id)

    def list_interest_areas(self, user_id: UUID):
        profile = self._require_coordinator(user_id)
        return self.repository.list_course_areas(UUID(str(profile["curso_id"])))

    def create_interest_area(self, user_id: UUID, name: str) -> InterestAreaOut:
        profile = self._require_coordinator(user_id)
        created = self.repository.create_area(UUID(str(profile["curso_id"])), name)
        return InterestAreaOut(**created)

    def update_interest_area(self, user_id: UUID, area_id: UUID, name: str) -> InterestAreaOut:
        profile = self._require_coordinator(user_id)
        area = self.repository.get_area(area_id)
        if not area or str(area.get("curso_id")) != str(profile["curso_id"]):
            raise HTTPException(status_code=404, detail="Área de interesse não encontrada neste curso.")
        updated = self.repository.update_area(area_id, name)
        if not updated:
            raise HTTPException(status_code=404, detail="Área de interesse não encontrada.")
        return InterestAreaOut(**updated)

    def delete_interest_area(self, user_id: UUID, area_id: UUID) -> None:
        profile = self._require_coordinator(user_id)
        area = self.repository.get_area(area_id)
        if not area or str(area.get("curso_id")) != str(profile["curso_id"]):
            raise HTTPException(status_code=404, detail="Área de interesse não encontrada neste curso.")
        self.repository.delete_area(area_id)

    def add_discipline(self, user_id: UUID, flow_id: UUID, discipline_id: UUID, semester: int, discipline_type: str) -> FlowOut:
        profile, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        self._require_draft(flow)
        discipline = self.repository.get_discipline(discipline_id)
        if not discipline:
            raise HTTPException(status_code=404, detail="Disciplina não encontrada no catálogo do curso.")
        if str(discipline.get("curso_id")) != str(profile.get("curso_id")):
            raise HTTPException(status_code=400, detail="A disciplina pertence a outro curso.")
        self.repository.add_flow_discipline({
            "fluxo_id": str(flow_id),
            "disciplina_id": str(discipline_id),
            "semestre": semester,
            "tipo": discipline_type,
        })
        return self._build_flow(flow)

    def update_discipline(self, user_id: UUID, flow_id: UUID, flow_discipline_id: UUID, data: dict) -> FlowOut:
        clean_data = {k: v for k, v in data.items() if v is not None}
        if not clean_data:
            raise HTTPException(status_code=422, detail="Informe semestre ou tipo válido para atualizar.")
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        self._require_draft(flow)
        item = self.repository.get_flow_discipline(flow_discipline_id)
        if not item or str(item.get("fluxo_id")) != str(flow_id):
            raise HTTPException(status_code=404, detail="Disciplina não encontrada neste fluxo.")

        if "semestre" in clean_data and int(clean_data["semestre"]) != int(item["semestre"]):
            new_semester = int(clean_data["semestre"])
            items = self.repository.list_flow_disciplines(flow_id)
            semester_by_id = {str(row["id"]): int(row["semestre"]) for row in items}
            target_id = str(flow_discipline_id)
            for relation in self.repository.list_prerequisites(flow_id):
                rel_target = str(relation["fluxo_disciplina_id"])
                rel_prereq = str(relation["requisito_id"])
                if rel_target == target_id and semester_by_id.get(rel_prereq, 0) >= new_semester:
                    raise HTTPException(
                        status_code=422,
                        detail=f"Não é possível mover para o {new_semester}º semestre: há pré-requisito em semestre igual ou posterior.",
                    )
                if rel_prereq == target_id and new_semester >= semester_by_id.get(rel_target, 999):
                    raise HTTPException(
                        status_code=422,
                        detail=f"Não é possível mover para o {new_semester}º semestre: há disciplina dependente em semestre igual ou anterior.",
                    )

        self.repository.update_flow_discipline(flow_discipline_id, clean_data)
        return self._build_flow(flow)

    def delete_discipline(self, user_id: UUID, flow_id: UUID, flow_discipline_id: UUID) -> FlowOut:
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        self._require_draft(flow)
        item = self.repository.get_flow_discipline(flow_discipline_id)
        if not item or str(item.get("fluxo_id")) != str(flow_id):
            raise HTTPException(status_code=404, detail="Disciplina não encontrada neste fluxo.")
        self.repository.delete_flow_discipline(flow_discipline_id)
        return self._build_flow(flow)

    def _flow_graph(self, flow_id: UUID) -> tuple[dict[str, dict], dict[str, set[str]]]:
        items = self.repository.list_flow_disciplines(flow_id)
        items_by_id = {str(item["id"]): item for item in items}
        graph = {item_id: set() for item_id in items_by_id}
        for relation in self.repository.list_prerequisites(flow_id):
            target = str(relation["fluxo_disciplina_id"])
            prerequisite = str(relation["requisito_id"])
            if target not in graph or prerequisite not in graph:
                raise HTTPException(status_code=422, detail="O fluxo contém um pré-requisito externo ou inexistente.")
            graph[target].add(prerequisite)
        return items_by_id, graph

    @staticmethod
    def _has_path(graph: dict[str, set[str]], start: str, target: str) -> bool:
        pending = [start]
        visited = set()
        while pending:
            current = pending.pop()
            if current == target:
                return True
            if current in visited:
                continue
            visited.add(current)
            pending.extend(graph.get(current, set()))
        return False

    def add_prerequisite(self, user_id: UUID, flow_id: UUID, flow_discipline_id: UUID, prerequisite_id: UUID) -> FlowOut:
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        self._require_draft(flow)
        items_by_id, graph = self._flow_graph(flow_id)
        target, prerequisite = str(flow_discipline_id), str(prerequisite_id)
        if target not in items_by_id or prerequisite not in items_by_id:
            raise HTTPException(status_code=404, detail="A disciplina e o pré-requisito precisam pertencer ao mesmo fluxo.")
        if target == prerequisite:
            raise HTTPException(status_code=422, detail="Uma disciplina não pode ser pré-requisito dela mesma.")
        if int(items_by_id[prerequisite]["semestre"]) >= int(items_by_id[target]["semestre"]):
            raise HTTPException(
                status_code=422,
                detail="O pré-requisito deve estar em um semestre anterior ao da disciplina.",
            )
        if self._has_path(graph, prerequisite, target):
            raise HTTPException(status_code=422, detail="Esse pré-requisito criaria um ciclo na cadeia de dependências.")
        self.repository.add_prerequisite(flow_id, flow_discipline_id, prerequisite_id)
        return self._build_flow(flow)

    def delete_prerequisite(self, user_id: UUID, flow_id: UUID, flow_discipline_id: UUID, prerequisite_id: UUID) -> FlowOut:
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        self._require_draft(flow)
        item = self.repository.get_flow_discipline(flow_discipline_id)
        if not item or str(item.get("fluxo_id")) != str(flow_id):
            raise HTTPException(status_code=404, detail="Disciplina não encontrada neste fluxo.")
        self.repository.delete_prerequisite(flow_id, flow_discipline_id, prerequisite_id)
        return self._build_flow(flow)

    def add_discipline_area(self, user_id: UUID, flow_id: UUID, flow_discipline_id: UUID, area_id: UUID) -> FlowOut:
        profile, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        self._require_draft(flow)
        item = self.repository.get_flow_discipline(flow_discipline_id)
        if not item or str(item.get("fluxo_id")) != str(flow_id):
            raise HTTPException(status_code=404, detail="Disciplina não encontrada neste fluxo.")
        area = self.repository.get_area(area_id)
        if not area or str(area.get("curso_id")) != str(profile.get("curso_id")):
            raise HTTPException(status_code=404, detail="Área de interesse não encontrada para este curso.")
        self.repository.add_discipline_area(flow_discipline_id, area_id)
        return self._build_flow(flow)

    def delete_discipline_area(self, user_id: UUID, flow_id: UUID, flow_discipline_id: UUID, area_id: UUID) -> FlowOut:
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        self._require_draft(flow)
        item = self.repository.get_flow_discipline(flow_discipline_id)
        if not item or str(item.get("fluxo_id")) != str(flow_id):
            raise HTTPException(status_code=404, detail="Disciplina não encontrada neste fluxo.")
        self.repository.delete_discipline_area(flow_discipline_id, area_id)
        return self._build_flow(flow)

    @staticmethod
    def _contains_cycle(graph: dict[str, set[str]]) -> bool:
        visited: set[str] = set()
        active: set[str] = set()

        def visit(node: str) -> bool:
            if node in active:
                return True
            if node in visited:
                return False
            active.add(node)
            for dependency in graph.get(node, set()):
                if visit(dependency):
                    return True
            active.remove(node)
            visited.add(node)
            return False

        return any(visit(node) for node in graph)

    def _validate_for_publication(self, flow_id: UUID, flow: dict) -> None:
        items_by_id, graph = self._flow_graph(flow_id)
        if not items_by_id:
            raise HTTPException(status_code=422, detail="Adicione ao menos uma disciplina antes de publicar o fluxo.")
        if self._contains_cycle(graph):
            raise HTTPException(status_code=422, detail="O fluxo contém um ciclo de pré-requisitos e não pode ser publicado.")

        limit = int(flow.get("max_creditos_semestre") or 0)
        minimum = int(flow.get("creditos_optativas_minimos") or 0)
        if limit <= 0 or minimum < 0:
            raise HTTPException(status_code=422, detail="Os limites de créditos do fluxo são inválidos.")

        discipline_ids = [UUID(str(item["disciplina_id"])) for item in items_by_id.values()]
        if len(set(discipline_ids)) != len(discipline_ids):
            raise HTTPException(status_code=422, detail="O fluxo contém disciplinas duplicadas.")
        catalog = {str(d["id"]): d for d in self.repository.list_disciplines_by_ids(discipline_ids)}
        elective_credits = 0
        for key, item in items_by_id.items():
            discipline = catalog.get(str(item["disciplina_id"]))
            if not discipline or str(discipline.get("curso_id")) != str(flow["curso_id"]):
                raise HTTPException(status_code=422, detail="Há uma disciplina ausente do catálogo do curso.")
            name = discipline["nome"]
            credits = int(discipline.get("creditos") or 0)
            if not 0 < credits <= limit:
                raise HTTPException(
                    status_code=422,
                    detail=f"'{name}' tem {credits} créditos. Cada disciplina precisa ter de 1 a {limit} créditos.",
                )
            if item.get("tipo") == "OPTATIVA":
                elective_credits += credits
            elif item.get("tipo") != "OBRIGATORIA":
                raise HTTPException(status_code=422, detail=f"Classifique '{name}' como obrigatória ou optativa.")

            semester = int(item.get("semestre") or 0)
            if not 1 <= semester <= 30:
                raise HTTPException(status_code=422, detail=f"Semestre inválido para '{name}'.")
            if any(int(items_by_id[req].get("semestre") or 0) >= semester for req in graph[key]):
                raise HTTPException(
                    status_code=422, detail=f"Cada pré-requisito de '{name}' deve estar em um semestre anterior.",
                )

        if elective_credits < minimum:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"O fluxo oferece {elective_credits} créditos de optativas e exige {minimum}. "
                    f"Adicione {minimum - elective_credits} créditos de optativas ou ajuste o mínimo exigido."
                ),
            )

    def publish_flow(self, user_id: UUID, flow_id: UUID) -> FlowOut:
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        self._require_draft(flow)
        self._validate_for_publication(flow_id, flow)
        updated = self.repository.update_flow_status(flow_id, "PUBLICADO")
        if not updated:
            raise HTTPException(status_code=404, detail="Fluxo curricular não encontrado.")
        return self._build_flow(updated)

    def archive_flow(self, user_id: UUID, flow_id: UUID) -> FlowOut:
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        if flow.get("status") == "ARQUIVADO":
            raise HTTPException(status_code=409, detail="Este fluxo já está arquivado.")
        updated = self.repository.update_flow_status(flow_id, "ARQUIVADO")
        if not updated:
            raise HTTPException(status_code=404, detail="Fluxo curricular não encontrado.")
        return self._build_flow(updated)

    def unarchive_flow(self, user_id: UUID, flow_id: UUID) -> FlowOut:
        """
        Restaura um fluxo arquivado preservando a integridade do histórico:
        - Se já existem alunos ou períodos vinculados, restaura como PUBLICADO (imutável).
        - Caso contrário (nunca usado), devolve para RASCUNHO para edição.
        """
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        if flow.get("status") != "ARQUIVADO":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Somente fluxos arquivados podem ser desarquivados.",
            )
        next_status = "PUBLICADO" if self.repository.has_linked_students_or_periods(flow_id) else "RASCUNHO"
        if next_status == "PUBLICADO":
            self._validate_for_publication(flow_id, flow)
        updated = self.repository.update_flow_status(flow_id, next_status)
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fluxo curricular não encontrado.")
        return self._build_flow(updated)
