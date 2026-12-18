from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cache
from itertools import combinations
from typing import Literal


NEUTRAL_PRIORITY = 3
# Limites para a busca combinatória por requisição.
EXACT_SCHEDULE_LIMIT = 12
ELECTIVE_SEARCH_LIMIT = 10


class InfeasiblePlan(ValueError):
    """Não há uma trilha válida para calcular o impacto na formatura."""



def _effective_priority(raw_priority: int) -> int:
    """Escala 1..5 onde ausência de peso manual (0) equivale à prioridade neutra (3)."""
    return raw_priority if raw_priority > 0 else NEUTRAL_PRIORITY


@dataclass(slots=True)
class PlannerNode:
    fd_id: str
    disciplina_id: str
    codigo: str
    nome: str
    creditos: int
    semestre_sugerido: int
    tipo: Literal["OBRIGATORIA", "OPTATIVA"]
    disciplina_raw: dict
    prereq_ids: list[str] = field(default_factory=list)
    area_ids: set[str] = field(default_factory=set)
    areas_raw: list[dict] = field(default_factory=list)
    status_progresso: str | None = None
    prioridade: int = 0


@dataclass(slots=True)
class CurriculumContext:
    flow_id: str
    max_creditos_semestre: int
    creditos_optativas_minimos: int
    nodes: dict[str, PlannerNode]
    dependents: dict[str, list[str]]
    areas_by_id: dict[str, dict]
    focus_area_ids: set[str]


def _maximal_groups(ready: list[PlannerNode], limit: int) -> Iterator[list[PlannerNode]]:
    """Enumera grupos que não deixam espaço para mais uma disciplina elegível."""
    def visit(index: int, free: int, group: list[PlannerNode], smallest_skipped: int):
        if index == len(ready):
            if free < smallest_skipped:
                yield group
            return
        node = ready[index]
        if node.creditos <= free:
            yield from visit(index + 1, free - node.creditos, [*group, node], smallest_skipped)
        yield from visit(index + 1, free, group, min(smallest_skipped, node.creditos))

    yield from visit(0, limit, [], limit + 1)


class CurriculumPlanner:
    """
    Motor algorítmico de planejamento curricular sobre DAG (RF10–RF13, US10–US12):
    - Ordenação topológica com List Scheduling guiado por Caminho Crítico + Pesos do Aluno (1–5) + Áreas de Foco;
    - Seleção automática de optativas para atingir `creditos_optativas_minimos`;
    - Estimativa da trilha e do impacto de conclusão de uma disciplina-alvo;
    - Estimativa real de semestres restantes para formatura (no estado atual e após cenários simulados).
    """

    def __init__(self, ctx: CurriculumContext):
        self.ctx = ctx

    def satisfied_ids(self, considerar_cursando: bool = True) -> set[str]:
        accepted = ("CONCLUIDA", "CURSANDO") if considerar_cursando else ("CONCLUIDA",)
        return {
            fd_id
            for fd_id, node in self.ctx.nodes.items()
            if node.status_progresso in accepted
        }

    def pending_ancestors(self, target_id: str, satisfied: set[str]) -> set[str]:
        """Retorna todos os pré-requisitos diretos e indiretos ainda não satisfeitos de `target_id`."""
        ancestors: set[str] = set()
        queue = deque([target_id])
        visited = {target_id}
        while queue:
            current = queue.popleft()
            node = self.ctx.nodes.get(current)
            if not node:
                continue
            for req_id in node.prereq_ids:
                if req_id not in self.ctx.nodes or req_id in visited:
                    continue
                visited.add(req_id)
                if req_id not in satisfied:
                    ancestors.add(req_id)
                    queue.append(req_id)
        return ancestors

    def close_under_pending_ancestors(self, target_ids: set[str], satisfied: set[str]) -> set[str]:
        closed = set(target_ids) - satisfied
        for tid in list(closed):
            closed |= self.pending_ancestors(tid, satisfied)
        return closed

    def transitive_dependents(self, source_id: str) -> set[str]:
        """Retorna todas as disciplinas dependentes (diretas e indiretas) de `source_id`."""
        descendants: set[str] = set()
        queue = deque([source_id])
        visited = {source_id}
        while queue:
            current = queue.popleft()
            for dep_id in self.ctx.dependents.get(current, []):
                if dep_id not in self.ctx.nodes or dep_id in visited:
                    continue
                visited.add(dep_id)
                descendants.add(dep_id)
                queue.append(dep_id)
        return descendants

    def _chain_heights_from_satisfied(self, satisfied: set[str]) -> dict[str, int]:
        """Calcula quantos níveis de pré-requisitos pendentes existem antes de cada disciplina."""
        memo: dict[str, int] = {}
        visiting: set[str] = set()

        def height(fd_id: str) -> int:
            if fd_id in satisfied or fd_id not in self.ctx.nodes:
                return 0
            if fd_id in memo:
                return memo[fd_id]
            if fd_id in visiting:
                return 0
            visiting.add(fd_id)
            pending_reqs = [
                req_id
                for req_id in self.ctx.nodes[fd_id].prereq_ids
                if req_id in self.ctx.nodes and req_id not in satisfied
            ]
            val = 1 + max((height(r) for r in pending_reqs), default=0) if pending_reqs else 0
            visiting.remove(fd_id)
            memo[fd_id] = val
            return val

        for fd_id in self.ctx.nodes:
            height(fd_id)
        return memo

    def remaining_requirements(self, satisfied: set[str]) -> tuple[set[str], int]:
        """Requisitos acadêmicos, independentes das preferências de recomendação."""
        mandatory = {key for key, node in self.ctx.nodes.items() if node.tipo == "OBRIGATORIA"}
        electives = [node for node in self.ctx.nodes.values() if node.tipo == "OPTATIVA"]
        minimum = self.ctx.creditos_optativas_minimos
        if not mandatory and minimum == 0:
            # Mesma convenção do resumo de progresso para fluxos só de optativas.
            minimum = sum(node.creditos for node in electives)
        earned = sum(node.creditos for node in electives if node.fd_id in satisfied)
        return mandatory - satisfied, max(0, minimum - earned)

    def _reachable_ids(self, satisfied: set[str]) -> set[str]:
        """Descarta optativas inacessíveis, inclusive por bloqueio de um ancestral."""
        reachable = set(satisfied)
        while True:
            ready = {
                key for key, node in self.ctx.nodes.items()
                if key not in reachable and 0 < node.creditos <= self.ctx.max_creditos_semestre
                and all(req in reachable for req in node.prereq_ids)
            }
            if not ready:
                return reachable
            reachable.update(ready)

    def select_graduation_targets(
        self,
        satisfied: set[str],
        mode: Literal["MELHOR_CAMINHO", "PREFERENCIA_AREA"],
        focus_areas: set[str],
    ) -> tuple[set[str], list[str]]:
        """
        Seleciona uma rota inicial para concluir o curso, incluindo
        todas as obrigatórias pendentes + optativas selecionadas para cumprir `creditos_optativas_minimos`
        (ou optativas das áreas de foco quando `mode == PREFERENCIA_AREA` e o mínimo de optativas do fluxo é 0).
        """
        avisos: list[str] = []
        mandatory_pending, missing = self.remaining_requirements(satisfied)
        if not mandatory_pending and not missing:
            return set(), []
        target_ids = self.close_under_pending_ancestors(mandatory_pending, satisfied)
        _, needed_opt_credits = self.remaining_requirements(satisfied | target_ids)

        # Caso especial RF10: se o fluxo tem mínimo 0 de optativas, mas o aluno pediu explicitamente
        # recomendação por área de foco, inclui as optativas pendentes das áreas escolhidas.
        if (
            mode == "PREFERENCIA_AREA"
            and self.ctx.creditos_optativas_minimos == 0
            and focus_areas
            and mandatory_pending
        ):
            focus_opts = {
                key for key in self._reachable_ids(satisfied) - satisfied
                if self.ctx.nodes[key].tipo == "OPTATIVA" and self.ctx.nodes[key].area_ids & focus_areas
            }
            if focus_opts:
                target_ids |= self.close_under_pending_ancestors(focus_opts, satisfied)
            return target_ids, avisos

        if not needed_opt_credits:
            return target_ids, avisos
        heights = self._chain_heights_from_satisfied(satisfied)
        reachable = self._reachable_ids(satisfied)
        while needed_opt_credits > 0:
            candidates = [
                self.ctx.nodes[key] for key in reachable - satisfied - target_ids
                if self.ctx.nodes[key].tipo == "OPTATIVA"
            ]
            if not candidates:
                avisos.append(
                    f"Faltam {needed_opt_credits} créditos de optativas. O fluxo não possui optativas "
                    "suficientes que respeitem os pré-requisitos e o limite semestral."
                )
                break

            def candidate_sort_key(node: PlannerNode) -> tuple:
                extra_ancestors = [
                    anc
                    for anc in self.pending_ancestors(node.fd_id, satisfied)
                    if anc not in target_ids
                ]
                matches_focus = 1 if (node.area_ids & focus_areas) else 0
                eff_prio = _effective_priority(node.prioridade)
                h = heights.get(node.fd_id, 0)
                rank = (-eff_prio, len(extra_ancestors), h, -min(needed_opt_credits, node.creditos))
                if mode == "PREFERENCIA_AREA":
                    rank = (-matches_focus, *rank)
                else:
                    rank = (*rank, -matches_focus)
                return (*rank, node.semestre_sugerido, node.nome.lower(), node.fd_id)

            best = min(candidates, key=candidate_sort_key)
            added_group = ({best.fd_id} | self.pending_ancestors(best.fd_id, satisfied)) - target_ids - satisfied
            for added_id in added_group:
                target_ids.add(added_id)
                if self.ctx.nodes[added_id].tipo == "OPTATIVA":
                    needed_opt_credits = max(0, needed_opt_credits - self.ctx.nodes[added_id].creditos)

        return target_ids, avisos

    def compute_critical_depths(self, target_ids: set[str]) -> tuple[dict[str, int], set[str]]:
        """
        Calcula a profundidade crítica restante de cada nó no subgrafo `target_ids`
        e identifica todos os nós pertencentes às cadeias de comprimento máximo (folga zero).
        """
        depths: dict[str, int] = {}
        visiting: set[str] = set()

        def dfs_depth(fd_id: str) -> int:
            if fd_id in depths:
                return depths[fd_id]
            if fd_id in visiting:
                return 1
            visiting.add(fd_id)
            child_depths = [
                dfs_depth(dep_id)
                for dep_id in self.ctx.dependents.get(fd_id, [])
                if dep_id in target_ids
            ]
            val = 1 + max(child_depths, default=0)
            visiting.remove(fd_id)
            depths[fd_id] = val
            return val

        for fd_id in target_ids:
            dfs_depth(fd_id)

        max_depth = max(depths.values(), default=0)
        if max_depth == 0:
            return depths, set()

        critical_ids: set[str] = set()
        roots = [fd_id for fd_id, d in depths.items() if d == max_depth]
        queue = deque(roots)
        while queue:
            curr = queue.popleft()
            if curr in critical_ids:
                continue
            critical_ids.add(curr)
            curr_d = depths[curr]
            for dep_id in self.ctx.dependents.get(curr, []):
                if dep_id in target_ids and depths.get(dep_id) == curr_d - 1:
                    queue.append(dep_id)

        return depths, critical_ids

    def schedule_targets(
        self,
        target_ids: set[str],
        initial_satisfied: set[str],
        mode: Literal["MELHOR_CAMINHO", "PREFERENCIA_AREA", "CONCLUSAO_ALVO"],
        focus_areas: set[str],
    ) -> tuple[list[tuple[int, list[PlannerNode]]], set[str], list[str]]:
        """
        Aloca `target_ids` semestre a semestre respeitando pré-requisitos e `max_creditos_semestre`,
        priorizando pesos do aluno (US11), áreas de foco (RF10) e profundidade crítica (US10).
        """
        closed_targets = self.close_under_pending_ancestors(target_ids, initial_satisfied)
        if not closed_targets:
            return [], set(), []

        if closed_targets - self.ctx.nodes.keys():
            return [], set(), ["Há disciplinas que não pertencem ao fluxo."]
        depths, critical_ids = self.compute_critical_depths(closed_targets)

        # Pré-computa desbloqueios transitivos dentro do plano e optativas liberadas (RF08)
        trans_unlocks_count: dict[str, int] = {}
        opt_unlocks_count: dict[str, int] = {}
        for fd_id in closed_targets:
            desc = self.transitive_dependents(fd_id)
            trans_unlocks_count[fd_id] = len(desc & closed_targets)
            opt_unlocks_count[fd_id] = sum(
                1 for d_id in self.ctx.dependents.get(fd_id, [])
                if d_id in self.ctx.nodes and self.ctx.nodes[d_id].tipo == "OPTATIVA"
            )

        def sort_key(node: PlannerNode) -> tuple:
            area = int(bool(node.area_ids & focus_areas))
            priority = _effective_priority(node.prioridade)
            depth = depths[node.fd_id]
            rank = (-area, -priority, -depth) if mode == "PREFERENCIA_AREA" else (-priority, -depth, -area)
            return (
                *rank, -trans_unlocks_count[node.fd_id], -opt_unlocks_count[node.fd_id],
                node.semestre_sugerido, node.nome.lower(), node.fd_id,
            )

        ranked = sorted((self.ctx.nodes[key] for key in closed_targets), key=sort_key)
        limit = self.ctx.max_creditos_semestre
        for node in ranked:
            if not 0 < node.creditos <= limit:
                return [], set(), [
                    f"A disciplina '{node.nome}' tem {node.creditos} créditos. "
                    f"A carga deve ser positiva e respeitar o limite de {limit} créditos por semestre."
                ]
            if set(node.prereq_ids) - initial_satisfied - closed_targets:
                return [], set(), [f"A disciplina '{node.nome}' tem pré-requisito fora do fluxo."]

        # Uma disciplina só desbloqueia as seguintes a partir do próximo semestre.
        requirements = {node.fd_id: set(node.prereq_ids) - initial_satisfied for node in ranked}

        def greedy(order: list[PlannerNode]) -> list[list[PlannerNode]]:
            pending = set(closed_targets)
            result = []
            while pending:
                group = []
                free = limit
                for node in order:
                    if node.fd_id in pending and node.creditos <= free and requirements[node.fd_id].isdisjoint(pending):
                        group.append(node)
                        free -= node.creditos
                if not group:
                    return []
                result.append(group)
                pending.difference_update(node.fd_id for node in group)
            return result

        best = greedy(ranked)
        if not best:
            return [], set(), ["Não é possível concluir o plano devido a um ciclo de pré-requisitos."]

        def lower_bound(pending: frozenset[str]) -> int:
            credits = [self.ctx.nodes[key].creditos for key in pending]
            return max(
                (sum(credits) + limit - 1) // limit,
                sum(2 * value > limit for value in credits),
                max((depths[key] for key in pending), default=0),
            )

        remaining = frozenset(closed_targets)
        bound = lower_bound(remaining)
        if len(best) > bound and len(ranked) <= EXACT_SCHEDULE_LIMIT:
            # Adiantar uma disciplina elegível que ainda cabe nunca atrasa a conclusão.
            # Basta testar semestres maximais, preservando a ordem de preferência nos empates.
            @cache
            def solve(pending: frozenset[str]) -> list[list[PlannerNode]]:
                if not pending:
                    return []
                ready = [n for n in ranked if n.fd_id in pending and requirements[n.fd_id].isdisjoint(pending)]
                optimum = None
                minimum = lower_bound(pending)
                for group in _maximal_groups(ready, limit):
                    rest = pending.difference(node.fd_id for node in group)
                    if optimum is not None and 1 + lower_bound(rest) >= len(optimum):
                        continue
                    candidate = [group, *solve(rest)]
                    if optimum is None or len(candidate) < len(optimum):
                        optimum = candidate
                        if len(optimum) == minimum:
                            break
                # O plano guloso já garantiu que o grafo é acíclico e cada disciplina cabe.
                assert optimum is not None
                return optimum

            best = solve(remaining)
        elif len(best) > bound:
            # Em matrizes grandes, compare ordens de alocação com custo limitado.
            for order in (
                sorted(ranked, key=lambda n: (-depths[n.fd_id], -n.creditos)),
                sorted(ranked, key=lambda n: -n.creditos),
            ):
                alternative = greedy(order)
                if len(alternative) < len(best):
                    best = alternative
                if len(best) == bound:
                    break

        return list(enumerate(best, start=1)), critical_ids, []

    def _alternative_targets(
        self, satisfied: set[str], preferred: set[str], required_ids: set[str],
    ) -> Iterator[set[str]]:
        """Outras combinações de optativas, sem repetir conjuntos nem testar seus superconjuntos."""
        pending = self.ctx.nodes.keys() - satisfied
        if len(pending) > ELECTIVE_SEARCH_LIMIT:
            return
        required, _ = self.remaining_requirements(satisfied)
        base = self.close_under_pending_ancestors(required | required_ids, satisfied)
        _, missing = self.remaining_requirements(satisfied | base)
        if not missing:
            return
        choices = sorted(self._reachable_ids(satisfied) - satisfied - base)
        sufficient = [preferred]
        for size in range(1, len(choices) + 1):
            for option in combinations(choices, size):
                ids = self.close_under_pending_ancestors(base | set(option), satisfied)
                if any(prev <= ids for prev in sufficient):
                    continue
                if not self.remaining_requirements(satisfied | ids)[1]:
                    sufficient.append(ids)
                    yield ids

    def plan_graduation(
        self,
        mode: Literal["MELHOR_CAMINHO", "PREFERENCIA_AREA"] = "MELHOR_CAMINHO",
        focus_areas: set[str] | None = None,
        considerar_cursando: bool = True,
        extra_satisfied: set[str] | None = None,
        required_ids: set[str] | None = None,
    ) -> dict:
        """Projeta a formatura após aprovações simuladas ou incluindo disciplinas a reorganizar."""
        effective_focus = focus_areas if focus_areas is not None else self.ctx.focus_area_ids
        completed = self.satisfied_ids(considerar_cursando=False)
        current = self.satisfied_ids(considerar_cursando)
        satisfied = current | (extra_satisfied or set())
        required = self.close_under_pending_ancestors(required_ids or set(), satisfied)
        schedule = []
        critical_ids = set()
        if not self.ctx.nodes:
            warnings = ["O fluxo não possui disciplinas cadastradas."]
        elif self.ctx.max_creditos_semestre <= 0 or self.ctx.creditos_optativas_minimos < 0:
            warnings = ["Os limites de créditos do fluxo são inválidos."]
        else:
            # Ao reorganizar, também contabilize os créditos das optativas que são
            # pré-requisitos dos itens solicitados antes de escolher optativas adicionais.
            targets, warnings = self.select_graduation_targets(satisfied | required, mode, effective_focus)
            targets.update(required)
            if not warnings:
                schedule, critical_ids, warnings = self.schedule_targets(targets, satisfied, mode, effective_focus)
            if mode == "MELHOR_CAMINHO" and len(schedule) > 1:
                for ids in self._alternative_targets(satisfied, targets, required):
                    credits = sum(self.ctx.nodes[key].creditos for key in ids)
                    if credits > (len(schedule) - 1) * self.ctx.max_creditos_semestre:
                        continue
                    alternative, critical, errors = self.schedule_targets(ids, satisfied, mode, effective_focus)
                    if not errors and len(alternative) < len(schedule):
                        schedule, critical_ids = alternative, critical

        # As disciplinas simuladas influenciam só a projeção, nunca o histórico real.
        graduated = not warnings and self.remaining_requirements(completed) == (set(), 0)
        finishes_now = not warnings and not graduated and self.remaining_requirements(current) == (set(), 0)
        return {
            "modo": mode,
            "semestres_restantes": None if warnings else len(schedule),
            "ja_concluido": graduated,
            "conclui_no_semestre_atual": finishes_now,
            "schedule": schedule,
            "critical_ids": critical_ids,
            "focus_areas": effective_focus,
            "avisos": warnings,
        }

    def plan_discipline_conclusion(
        self,
        target_fd_id: str,
        considerar_cursando: bool = True,
    ) -> dict:
        node = self.ctx.nodes[target_fd_id]
        status_atual = node.status_progresso or "PENDENTE"
        satisfied = self.satisfied_ids(considerar_cursando=considerar_cursando)

        baseline = self.plan_graduation(
            mode="MELHOR_CAMINHO",
            considerar_cursando=considerar_cursando,
        )
        eh_critica = target_fd_id in baseline["critical_ids"]
        semestres_atuais = baseline["semestres_restantes"]

        if semestres_atuais is None:
            raise InfeasiblePlan(" ".join(baseline["avisos"]))

        if target_fd_id in satisfied:
            trilha_schedule: list[tuple[int, list[PlannerNode]]] = []
            semestre_alvo = 0
        else:
            subgraph = self.close_under_pending_ancestors({target_fd_id}, satisfied)
            trilha_schedule, _, errors = self.schedule_targets(
                subgraph,
                satisfied,
                "CONCLUSAO_ALVO",
                self.ctx.focus_area_ids,
            )
            if errors:
                raise InfeasiblePlan(" ".join(errors))
            semestre_alvo = next(
                (
                    sem_num
                    for sem_num, disc_list in trilha_schedule
                    if any(d.fd_id == target_fd_id for d in disc_list)
                ),
                len(trilha_schedule),
            )

        after_target_satisfied = {target_fd_id} | self.pending_ancestors(target_fd_id, satisfied)
        after_plan = self.plan_graduation(
            mode="MELHOR_CAMINHO",
            considerar_cursando=considerar_cursando,
            extra_satisfied=after_target_satisfied,
        )
        semestres_apos = after_plan["semestres_restantes"]
        if semestres_apos is None:
            raise InfeasiblePlan(" ".join(after_plan["avisos"]))

        direct_deps = sorted(
            [self.ctx.nodes[d_id] for d_id in self.ctx.dependents.get(target_fd_id, []) if d_id in self.ctx.nodes],
            key=lambda n: (n.semestre_sugerido, n.nome.lower()),
        )
        trans_dep_ids = self.transitive_dependents(target_fd_id)
        trans_deps = sorted(
            [self.ctx.nodes[d_id] for d_id in trans_dep_ids if d_id in self.ctx.nodes],
            key=lambda n: (n.semestre_sugerido, n.nome.lower()),
        )
        optativas_deps = [n for n in trans_deps if n.tipo == "OPTATIVA"]

        return {
            "node": node,
            "status_atual": status_atual,
            "semestre_conclusao_alvo": semestre_alvo,
            "eh_caminho_critico": eh_critica,
            "semestres_formatura_atuais": semestres_atuais,
            "semestres_formatura_apos_concluir": semestres_apos,
            "reducao_semestres_formatura": max(0, semestres_atuais - semestres_apos),
            "trilha_schedule": trilha_schedule,
            "dependentes_diretos": direct_deps,
            "dependentes_transitivos": trans_deps,
            "optativas_desbloqueadas": optativas_deps,
        }
