from uuid import UUID

from fastapi import HTTPException, status

from app.modules.flows.repository import FlowRepository
from app.modules.flows.schemas import FlowDisciplineOut, FlowOut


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

    def _build_flow_discipline(self, row: dict) -> FlowDisciplineOut:
        discipline = self.repository.get_discipline(UUID(row["disciplina_id"]))
        prerequisites = [
            UUID(item["requisito_id"])
            for item in self.repository.list_prerequisites(UUID(row["fluxo_id"]))
            if str(item["fluxo_disciplina_id"]) == str(row["id"])
        ]
        areas = self.repository.list_discipline_areas(UUID(row["id"]))
        return FlowDisciplineOut(
            **row,
            disciplina=discipline,
            pre_requisitos=prerequisites,
            areas=areas,
        )

    def _build_flow(self, row: dict) -> FlowOut:
        items = self.repository.list_flow_disciplines(UUID(row["id"]))
        return FlowOut(
            **row,
            disciplinas=[self._build_flow_discipline(item).model_dump() for item in items],
        )

    def list_published_flows(self, course_id: UUID) -> list[dict]:
        """Lista somente os fluxos publicados de um curso; usado antes do login/cadastro."""
        return self.repository.list_published_flows(course_id)

    def list_flows(self, user_id: UUID) -> list[FlowOut]:
        profile = self._require_profile(user_id)
        if profile.get("papel") == "COORDENADOR":
            if not profile.get("aprovado"):
                raise HTTPException(status_code=403, detail="O cadastro do coordenador ainda não foi aprovado.")
            rows = self.repository.list_flows(UUID(profile["curso_id"]))
        elif profile.get("papel") == "ALUNO":
            if not profile.get("fluxo_id"):
                raise HTTPException(status_code=409, detail="O aluno não possui fluxo curricular vinculado.")
            flow = self.repository.get_flow(UUID(profile["fluxo_id"]))
            rows = [flow] if flow else []
        else:
            raise HTTPException(status_code=403, detail="Papel de usuário sem permissão para acessar fluxos.")
        return [self._build_flow(row) for row in rows]

    def get_flow(self, user_id: UUID, flow_id: UUID) -> FlowOut:
        _, flow = self._require_flow_access(user_id, flow_id)
        return self._build_flow(flow)

    def get_my_flow(self, user_id: UUID) -> FlowOut:
        profile = self._require_profile(user_id, "ALUNO")
        if not profile.get("fluxo_id"):
            raise HTTPException(status_code=404, detail="Não há fluxo curricular vinculado ao aluno.")
        return self.get_flow(user_id, UUID(profile["fluxo_id"]))

    def create_flow(self, user_id: UUID, name: str, ingresso: str, max_credits: int, is_base: bool) -> FlowOut:
        profile = self._require_coordinator(user_id)
        created = self.repository.create_flow({
            "curso_id": str(profile["curso_id"]),
            "criado_por_id": str(user_id),
            "nome": name,
            "ingresso": ingresso,
            "status": "RASCUNHO",
            "eh_modelo_base": False,
            "max_creditos_semestre": max_credits,
        })
        return self._build_flow(created)

    def duplicate_flow(self, user_id: UUID, flow_id: UUID, name: str, ingresso: str) -> FlowOut:
        """Cria uma nova versão em rascunho copiando disciplinas, pré-requisitos e áreas."""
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
        })
        new_flow_id = UUID(new_flow["id"])
        id_map: dict[str, str] = {}
        try:
            for item in self.repository.list_flow_disciplines(flow_id):
                created = self.repository.add_flow_discipline({
                    "fluxo_id": str(new_flow_id),
                    "disciplina_id": item["disciplina_id"],
                    "semestre": item["semestre"],
                    "tipo": item["tipo"],
                })
                id_map[str(item["id"])] = str(created["id"])

            for item in self.repository.list_flow_disciplines(flow_id):
                new_item_id = id_map[str(item["id"])]
                for area in self.repository.list_discipline_areas(UUID(item["id"])):
                    self.repository.add_discipline_area(UUID(new_item_id), UUID(area["id"]))

            for relation in self.repository.list_prerequisites(flow_id):
                target = id_map.get(str(relation["fluxo_disciplina_id"]))
                prerequisite = id_map.get(str(relation["requisito_id"]))
                if target and prerequisite:
                    self.repository.add_prerequisite(new_flow_id, UUID(target), UUID(prerequisite))
        except Exception:
            # Evita deixar cópias incompletas se alguma relação falhar.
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
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        self._require_draft(flow)
        updated = self.repository.update_flow(flow_id, data)
        if not updated:
            raise HTTPException(status_code=404, detail="Fluxo curricular não encontrado.")
        return self._build_flow(updated)

    def list_discipline_catalog(self, user_id: UUID):
        profile = self._require_coordinator(user_id)
        return self.repository.list_course_disciplines(UUID(profile["curso_id"]))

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

        # Publicados e arquivados são imutáveis: só o nome (correção de texto) pode mudar.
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
        return self.repository.list_course_areas(UUID(profile["curso_id"]))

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
        return self.get_flow(user_id, flow_id)

    def update_discipline(self, user_id: UUID, flow_id: UUID, flow_discipline_id: UUID, data: dict) -> FlowOut:
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        self._require_draft(flow)
        item = self.repository.get_flow_discipline(flow_discipline_id)
        if not item or str(item.get("fluxo_id")) != str(flow_id):
            raise HTTPException(status_code=404, detail="Disciplina não encontrada neste fluxo.")
        self.repository.update_flow_discipline(flow_discipline_id, data)
        return self.get_flow(user_id, flow_id)

    def delete_discipline(self, user_id: UUID, flow_id: UUID, flow_discipline_id: UUID) -> FlowOut:
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        self._require_draft(flow)
        item = self.repository.get_flow_discipline(flow_discipline_id)
        if not item or str(item.get("fluxo_id")) != str(flow_id):
            raise HTTPException(status_code=404, detail="Disciplina não encontrada neste fluxo.")
        self.repository.delete_flow_discipline(flow_discipline_id)
        return self.get_flow(user_id, flow_id)

    def _flow_graph(self, flow_id: UUID) -> tuple[set[str], dict[str, set[str]]]:
        items = self.repository.list_flow_disciplines(flow_id)
        item_ids = {str(item["id"]) for item in items}
        graph = {item_id: set() for item_id in item_ids}
        for relation in self.repository.list_prerequisites(flow_id):
            target = str(relation["fluxo_disciplina_id"])
            prerequisite = str(relation["requisito_id"])
            if target in graph and prerequisite in item_ids:
                graph[target].add(prerequisite)
        return item_ids, graph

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
        items, graph = self._flow_graph(flow_id)
        target, prerequisite = str(flow_discipline_id), str(prerequisite_id)
        if target not in items or prerequisite not in items:
            raise HTTPException(status_code=404, detail="A disciplina e o pré-requisito precisam pertencer ao mesmo fluxo.")
        if target == prerequisite:
            raise HTTPException(status_code=422, detail="Uma disciplina não pode ser pré-requisito dela mesma.")
        if self._has_path(graph, prerequisite, target):
            raise HTTPException(status_code=422, detail="Esse pré-requisito criaria um ciclo na cadeia de dependências.")
        self.repository.add_prerequisite(flow_id, flow_discipline_id, prerequisite_id)
        return self.get_flow(user_id, flow_id)

    def delete_prerequisite(self, user_id: UUID, flow_id: UUID, flow_discipline_id: UUID, prerequisite_id: UUID) -> FlowOut:
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        self._require_draft(flow)
        self.repository.delete_prerequisite(flow_id, flow_discipline_id, prerequisite_id)
        return self.get_flow(user_id, flow_id)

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
        return self.get_flow(user_id, flow_id)

    def delete_discipline_area(self, user_id: UUID, flow_id: UUID, flow_discipline_id: UUID, area_id: UUID) -> FlowOut:
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        self._require_draft(flow)
        item = self.repository.get_flow_discipline(flow_discipline_id)
        if not item or str(item.get("fluxo_id")) != str(flow_id):
            raise HTTPException(status_code=404, detail="Disciplina não encontrada neste fluxo.")
        self.repository.delete_discipline_area(flow_discipline_id, area_id)
        return self.get_flow(user_id, flow_id)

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

    def publish_flow(self, user_id: UUID, flow_id: UUID) -> FlowOut:
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        self._require_draft(flow)
        items, graph = self._flow_graph(flow_id)
        if not items:
            raise HTTPException(status_code=422, detail="Adicione ao menos uma disciplina antes de publicar o fluxo.")
        # Defensive cycle validation also protects data inserted outside this API.
        if self._contains_cycle(graph):
            raise HTTPException(status_code=422, detail="O fluxo contém um ciclo de pré-requisitos e não pode ser publicado.")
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
        """Restaura um fluxo arquivado como rascunho, permitindo sua edição novamente."""
        _, flow = self._require_flow_access(user_id, flow_id, coordinator_only=True)
        if flow.get("status") != "ARQUIVADO":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Somente fluxos arquivados podem ser desarquivados.",
            )
        updated = self.repository.update_flow_status(flow_id, "RASCUNHO")
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fluxo curricular não encontrado.")
        return self._build_flow(updated)
