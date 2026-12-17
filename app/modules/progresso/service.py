from collections import defaultdict, deque
from datetime import datetime, timezone
import math
from uuid import UUID

from fastapi import HTTPException, status

from app.modules.progresso.repository import ProgressoRepository
from app.modules.progresso.schemas import (
    DisciplinaAfetadaOut,
    ProgressoItemOut,
    ProgressoLoteItemIn,
    ProgressoLoteOut,
    ProgressoMutationOut,
    ProgressoResumoOut,
)


class ProgressoService:
    def __init__(self, repository: ProgressoRepository):
        self.repository = repository

    def _require_student(self, student_id: UUID) -> dict:
        profile = self.repository.get_profile(student_id)
        if not profile:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Perfil não encontrado.")
        if profile.get("papel") != "ALUNO":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Este recurso está disponível apenas para alunos.",
            )
        if not profile.get("fluxo_id"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="O aluno não possui fluxo curricular vinculado.",
            )
        return profile

    def _load_flow_context(self, student_id: UUID, flow_id: UUID) -> dict:
        flow_discs = self.repository.list_flow_disciplines(flow_id)
        fd_by_id = {str(fd["id"]): fd for fd in flow_discs}
        disc_ids = list({UUID(str(fd["disciplina_id"])) for fd in flow_discs})
        discs_by_id = {str(d["id"]): d for d in self.repository.list_disciplines_by_ids(disc_ids)}

        name_by_fd = {
            fd_id: discs_by_id.get(str(fd["disciplina_id"]), {}).get("nome", fd_id)
            for fd_id, fd in fd_by_id.items()
        }

        prereqs_by_fd: dict[str, list[str]] = defaultdict(list)
        dependents_by_fd: dict[str, list[str]] = defaultdict(list)
        for rel in self.repository.list_prerequisites_by_flow(flow_id):
            target = str(rel["fluxo_disciplina_id"])
            req = str(rel["requisito_id"])
            if target in fd_by_id and req in fd_by_id:
                prereqs_by_fd[target].append(req)
                dependents_by_fd[req].append(target)

        progress_rows = self.repository.list_student_progress(student_id)
        progress_by_fd = {
            str(row["fluxo_disciplina_id"]): row["status"]
            for row in progress_rows
            if str(row["fluxo_disciplina_id"]) in fd_by_id
        }

        return {
            "flow_discs": flow_discs,
            "fd_by_id": fd_by_id,
            "discs_by_id": discs_by_id,
            "name_by_fd": name_by_fd,
            "prereqs_by_fd": prereqs_by_fd,
            "dependents_by_fd": dependents_by_fd,
            "progress_rows": progress_rows,
            "progress_by_fd": progress_by_fd,
        }

    @staticmethod
    def _find_transitive_marked_dependents(
        start_ids: set[str],
        dependents_by_fd: dict[str, list[str]],
        current_progress: dict[str, str],
        exclude_ids: set[str] | None = None,
    ) -> list[str]:
        """Retorna todas as disciplinas dependentes (diretas e indiretas) marcadas como CURSANDO ou CONCLUIDA."""
        excluded = exclude_ids or set()
        queue = deque(start_ids)
        visited: set[str] = set(start_ids)
        affected: list[str] = []

        while queue:
            current = queue.popleft()
            for dep in dependents_by_fd.get(current, []):
                if dep in visited:
                    continue
                visited.add(dep)
                if dep in current_progress and dep not in excluded:
                    affected.append(dep)
                    queue.append(dep)
        return affected

    def list_progress(self, student_id: UUID) -> list[ProgressoItemOut]:
        profile = self._require_student(student_id)
        ctx = self._load_flow_context(student_id, UUID(str(profile["fluxo_id"])))
        result = []
        for row in ctx["progress_rows"]:
            fd_id = str(row["fluxo_disciplina_id"])
            fd = ctx["fd_by_id"].get(fd_id)
            discipline = ctx["discs_by_id"].get(str(fd["disciplina_id"])) if fd else None
            result.append(ProgressoItemOut(**{**row, "disciplina": discipline}))
        return result

    def get_summary(self, student_id: UUID) -> ProgressoResumoOut:
        profile = self._require_student(student_id)
        flow_id = UUID(str(profile["fluxo_id"]))
        flow = self.repository.get_flow(flow_id) or {}
        ctx = self._load_flow_context(student_id, flow_id)

        total_disciplinas = len(ctx["flow_discs"])
        concluidas = 0
        cursando = 0
        obrigatorias_total = 0
        obrigatorias_concluidas = 0
        optativas_concluidas = 0
        creditos_concluidos = 0
        creditos_cursando = 0
        creditos_obrigatorias_total = 0
        creditos_obrigatorias_concluidos = 0
        creditos_optativas_concluidos = 0
        creditos_totais_fluxo = 0

        for fd in ctx["flow_discs"]:
            fd_id = str(fd["id"])
            disc = ctx["discs_by_id"].get(str(fd["disciplina_id"])) or {}
            creds = int(disc.get("creditos", 0))
            creditos_totais_fluxo += creds
            is_obrig = fd.get("tipo") == "OBRIGATORIA"
            if is_obrig:
                obrigatorias_total += 1
                creditos_obrigatorias_total += creds

            st = ctx["progress_by_fd"].get(fd_id)
            if st == "CONCLUIDA":
                concluidas += 1
                creditos_concluidos += creds
                if is_obrig:
                    obrigatorias_concluidas += 1
                    creditos_obrigatorias_concluidos += creds
                else:
                    optativas_concluidas += 1
                    creditos_optativas_concluidos += creds
            elif st == "CURSANDO":
                cursando += 1
                creditos_cursando += creds

        pendentes = max(0, total_disciplinas - concluidas - cursando)
        min_opt_credits = int(flow.get("creditos_optativas_minimos") or 0)
        max_credits_sem = int(flow.get("max_creditos_semestre") or 24)
        optativas_total = max(0, total_disciplinas - obrigatorias_total)
        creditos_optativas_catalogo = max(0, creditos_totais_fluxo - creditos_obrigatorias_total)

        if optativas_total > 0 and min_opt_credits > 0 and creditos_optativas_catalogo > 0:
            media_cred_opt = creditos_optativas_catalogo / optativas_total
            optativas_exigidas = min(optativas_total, max(1, math.ceil(min_opt_credits / media_cred_opt)))
        elif min_opt_credits > 0:
            # A ausência de oferta não elimina o requisito de optativas.
            optativas_exigidas = 1
        elif obrigatorias_total == 0:
            optativas_exigidas = optativas_total
        else:
            optativas_exigidas = 0

        if min_opt_credits > 0:
            if creditos_optativas_concluidos >= min_opt_credits:
                optativas_efetivas = optativas_exigidas
            else:
                optativas_efetivas = min(optativas_concluidas, max(0, optativas_exigidas - 1))
        elif obrigatorias_total == 0:
            optativas_efetivas = min(optativas_concluidas, optativas_exigidas)
        else:
            optativas_efetivas = 0

        if creditos_obrigatorias_total > 0:
            creditos_exigidos = creditos_obrigatorias_total + min_opt_credits
            creditos_efetivos = creditos_obrigatorias_concluidos + (
                min(creditos_optativas_concluidos, min_opt_credits) if min_opt_credits > 0 else 0
            )
            disciplinas_exigidas = obrigatorias_total + optativas_exigidas
            disciplinas_efetivas = obrigatorias_concluidas + optativas_efetivas
        else:
            creditos_exigidos = min_opt_credits if min_opt_credits > 0 else creditos_totais_fluxo
            creditos_efetivos = min(creditos_optativas_concluidos, creditos_exigidos) if creditos_exigidos > 0 else 0
            disciplinas_exigidas = optativas_exigidas
            disciplinas_efetivas = optativas_efetivas

        pct_disciplinas = (
            round(min(100.0, (disciplinas_efetivas / disciplinas_exigidas) * 100), 1)
            if disciplinas_exigidas > 0
            else 0.0
        )
        pct_creditos = (
            round(min(100.0, (creditos_efetivos / creditos_exigidos) * 100), 1)
            if creditos_exigidos > 0
            else 0.0
        )

        return ProgressoResumoOut(
            total_disciplinas=total_disciplinas,
            disciplinas_exigidas_total=disciplinas_exigidas,
            disciplinas_efetivas_concluidas=disciplinas_efetivas,
            concluidas=concluidas,
            cursando=cursando,
            pendentes=pendentes,
            obrigatorias_total=obrigatorias_total,
            obrigatorias_concluidas=obrigatorias_concluidas,
            optativas_concluidas=optativas_concluidas,
            creditos_concluidos=creditos_concluidos,
            creditos_cursando=creditos_cursando,
            creditos_obrigatorias_total=creditos_obrigatorias_total,
            creditos_obrigatorias_concluidos=creditos_obrigatorias_concluidos,
            creditos_optativas_concluidos=creditos_optativas_concluidos,
            creditos_optativas_minimos=min_opt_credits,
            creditos_exigidos_total=creditos_exigidos,
            max_creditos_semestre=max_credits_sem,
            percentual_disciplinas=pct_disciplinas,
            percentual_creditos=pct_creditos,
        )

    def set_status(
        self,
        student_id: UUID,
        flow_discipline_id: UUID,
        target_status: str,
        cascata: bool = False,
    ) -> ProgressoMutationOut:
        profile = self._require_student(student_id)
        ctx = self._load_flow_context(student_id, UUID(str(profile["fluxo_id"])))
        fd_id_str = str(flow_discipline_id)

        if fd_id_str not in ctx["fd_by_id"]:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Disciplina não encontrada no fluxo curricular do aluno.",
            )

        disc_name = ctx["name_by_fd"][fd_id_str]
        current_status = ctx["progress_by_fd"].get(fd_id_str)

        # 1. Validar pré-requisitos cumpridos (CONCLUIDA)
        missing = [
            {
                "id": req_id,
                "nome": ctx["name_by_fd"][req_id],
                "status": ctx["progress_by_fd"].get(req_id, "PENDENTE"),
            }
            for req_id in ctx["prereqs_by_fd"].get(fd_id_str, [])
            if ctx["progress_by_fd"].get(req_id) != "CONCLUIDA"
        ]
        if missing:
            missing_names = ", ".join(item["nome"] for item in missing)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "codigo": "PRE_REQUISITO_PENDENTE",
                    "mensagem": f"Não é possível selecionar {disc_name}. Pré-requisito pendente: {missing_names}",
                    "disciplina": {"id": fd_id_str, "nome": disc_name},
                    "pre_requisitos_pendentes": missing,
                },
            )

        # 2. Se rebaixar CONCLUIDA -> CURSANDO, checar dependentes já marcados
        reverted_out: list[DisciplinaAfetadaOut] = []
        to_delete: list[UUID] = []
        if current_status == "CONCLUIDA" and target_status == "CURSANDO":
            affected_ids = self._find_transitive_marked_dependents(
                {fd_id_str}, ctx["dependents_by_fd"], ctx["progress_by_fd"]
            )
            if affected_ids:
                affected_payload = [
                    {
                        "id": dep_id,
                        "nome": ctx["name_by_fd"][dep_id],
                        "status": ctx["progress_by_fd"][dep_id],
                    }
                    for dep_id in affected_ids
                ]
                if not cascata:
                    dep_names = ", ".join(item["nome"] for item in affected_payload)
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={
                            "codigo": "DEPENDENTES_VINCULADOS",
                            "mensagem": (
                                f"Não é possível alterar {disc_name} para Cursando porque há disciplinas "
                                f"dependentes já marcadas: {dep_names}."
                            ),
                            "disciplina": {"id": fd_id_str, "nome": disc_name},
                            "dependentes_afetados": affected_payload,
                        },
                    )
                to_delete = [UUID(dep_id) for dep_id in affected_ids]
                reverted_out = [
                    DisciplinaAfetadaOut(
                        fluxo_disciplina_id=UUID(dep_id),
                        nome=ctx["name_by_fd"][dep_id],
                        status_anterior=ctx["progress_by_fd"][dep_id],
                    )
                    for dep_id in affected_ids
                ]

        if hasattr(self.repository, "apply_progress_changes"):
            saved = self.repository.apply_progress_changes(
                student_id,
                to_upsert=[(flow_discipline_id, target_status)],
                to_delete=to_delete,
                previous_rows=ctx["progress_rows"],
            )
            target_row = next((r for r in saved if str(r.get("fluxo_disciplina_id")) == fd_id_str), None)
            updated_at = (
                target_row["atualizado_em"]
                if target_row and target_row.get("atualizado_em")
                else datetime.now(timezone.utc)
            )
        else:
            if to_delete:
                self.repository.delete_progress_rows(student_id, to_delete)
            saved = self.repository.upsert_progress_rows(student_id, [(flow_discipline_id, target_status)])
            updated_at = (
                saved[0]["atualizado_em"]
                if saved and saved[0].get("atualizado_em")
                else datetime.now(timezone.utc)
            )

        return ProgressoMutationOut(
            fluxo_disciplina_id=flow_discipline_id,
            status=target_status,
            atualizado_em=updated_at,
            revertidos_em_cascata=reverted_out,
        )

    def clear_status(
        self,
        student_id: UUID,
        flow_discipline_id: UUID,
        cascata: bool = False,
    ) -> ProgressoMutationOut:
        profile = self._require_student(student_id)
        ctx = self._load_flow_context(student_id, UUID(str(profile["fluxo_id"])))
        fd_id_str = str(flow_discipline_id)

        if fd_id_str not in ctx["fd_by_id"]:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Disciplina não encontrada no fluxo curricular do aluno.",
            )

        disc_name = ctx["name_by_fd"][fd_id_str]
        if fd_id_str not in ctx["progress_by_fd"]:
            return ProgressoMutationOut(
                fluxo_disciplina_id=flow_discipline_id,
                status="PENDENTE",
                revertidos_em_cascata=[],
            )

        affected_ids = self._find_transitive_marked_dependents(
            {fd_id_str}, ctx["dependents_by_fd"], ctx["progress_by_fd"]
        )
        if affected_ids and not cascata:
            affected_payload = [
                {
                    "id": dep_id,
                    "nome": ctx["name_by_fd"][dep_id],
                    "status": ctx["progress_by_fd"][dep_id],
                }
                for dep_id in affected_ids
            ]
            dep_names = ", ".join(item["nome"] for item in affected_payload)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "codigo": "DEPENDENTES_VINCULADOS",
                    "mensagem": (
                        f"Não é possível desmarcar {disc_name} porque há disciplinas dependentes "
                        f"já marcadas: {dep_names}."
                    ),
                    "disciplina": {"id": fd_id_str, "nome": disc_name},
                    "dependentes_afetados": affected_payload,
                },
            )

        to_delete = [flow_discipline_id, *[UUID(dep_id) for dep_id in affected_ids]]
        self.repository.delete_progress_rows(student_id, to_delete)

        reverted_out = [
            DisciplinaAfetadaOut(
                fluxo_disciplina_id=UUID(dep_id),
                nome=ctx["name_by_fd"][dep_id],
                status_anterior=ctx["progress_by_fd"][dep_id],
            )
            for dep_id in affected_ids
        ]

        return ProgressoMutationOut(
            fluxo_disciplina_id=flow_discipline_id,
            status="PENDENTE",
            revertidos_em_cascata=reverted_out,
        )

    def update_batch(
        self,
        student_id: UUID,
        items: list[ProgressoLoteItemIn],
        cascata: bool = False,
    ) -> ProgressoLoteOut:
        profile = self._require_student(student_id)
        ctx = self._load_flow_context(student_id, UUID(str(profile["fluxo_id"])))

        # Deduplica mantendo a última instrução para cada disciplina
        requested: dict[str, str] = {}
        for item in items:
            fd_id_str = str(item.fluxo_disciplina_id)
            if fd_id_str not in ctx["fd_by_id"]:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Disciplina {fd_id_str} não encontrada no fluxo curricular do aluno.",
                )
            requested[fd_id_str] = item.status

        # Estado projetado após aplicar o lote
        projected = dict(ctx["progress_by_fd"])
        for fd_id_str, target_status in requested.items():
            if target_status == "PENDENTE":
                projected.pop(fd_id_str, None)
            else:
                projected[fd_id_str] = target_status

        # 1. Identifica disciplinas fora do lote cujos pré-requisitos deixam de ser CONCLUIDA
        demoted_ids = {
            fd_id_str
            for fd_id_str, target_status in requested.items()
            if ctx["progress_by_fd"].get(fd_id_str) in ("CONCLUIDA", "CURSANDO") and target_status != "CONCLUIDA"
        }
        affected_ids = self._find_transitive_marked_dependents(
            demoted_ids,
            ctx["dependents_by_fd"],
            projected,
            exclude_ids=set(requested.keys()),
        )

        # 2. Se cascata=True, remove as afetadas do estado projetado ANTES de validar o invariante final
        if cascata:
            for dep_id in affected_ids:
                projected.pop(dep_id, None)

        # 3. Valida invariante de pré-requisitos para TODAS as disciplinas marcadas no lote (contra o estado pós-cascata)
        for fd_id_str, target_status in requested.items():
            if target_status in ("CURSANDO", "CONCLUIDA"):
                missing = [
                    {
                        "id": req_id,
                        "nome": ctx["name_by_fd"][req_id],
                        "status": projected.get(req_id, "PENDENTE"),
                    }
                    for req_id in ctx["prereqs_by_fd"].get(fd_id_str, [])
                    if projected.get(req_id) != "CONCLUIDA"
                ]
                if missing:
                    disc_name = ctx["name_by_fd"][fd_id_str]
                    missing_names = ", ".join(m["nome"] for m in missing)
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={
                            "codigo": "PRE_REQUISITO_PENDENTE",
                            "mensagem": f"Não é possível selecionar {disc_name}. Pré-requisito pendente: {missing_names}",
                            "disciplina": {"id": fd_id_str, "nome": disc_name},
                            "pre_requisitos_pendentes": missing,
                        },
                    )

        # 4. Se cascata=False e há dependentes afetadas fora do lote, bloqueia com lista exata
        if affected_ids and not cascata:
            affected_payload = [
                {
                    "id": dep_id,
                    "nome": ctx["name_by_fd"][dep_id],
                    "status": ctx["progress_by_fd"][dep_id],
                }
                for dep_id in affected_ids
            ]
            dep_names = ", ".join(item["nome"] for item in affected_payload)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "codigo": "DEPENDENTES_VINCULADOS",
                    "mensagem": (
                        f"A alteração afeta disciplinas dependentes já marcadas: {dep_names}."
                    ),
                    "dependentes_afetados": affected_payload,
                },
            )

        to_upsert: list[tuple[UUID, str]] = []
        to_delete: list[UUID] = []
        for fd_id_str, target_status in requested.items():
            if target_status == "PENDENTE":
                if fd_id_str in ctx["progress_by_fd"]:
                    to_delete.append(UUID(fd_id_str))
            else:
                to_upsert.append((UUID(fd_id_str), target_status))

        for dep_id in affected_ids:
            to_delete.append(UUID(dep_id))

        if hasattr(self.repository, "apply_progress_changes"):
            self.repository.apply_progress_changes(
                student_id,
                to_upsert=to_upsert,
                to_delete=to_delete,
                previous_rows=ctx["progress_rows"],
            )
        else:
            if to_delete:
                self.repository.delete_progress_rows(student_id, to_delete)
            if to_upsert:
                self.repository.upsert_progress_rows(student_id, to_upsert)

        reverted_out = [
            DisciplinaAfetadaOut(
                fluxo_disciplina_id=UUID(dep_id),
                nome=ctx["name_by_fd"][dep_id],
                status_anterior=ctx["progress_by_fd"][dep_id],
            )
            for dep_id in affected_ids
        ]

        return ProgressoLoteOut(
            atualizados=[
                ProgressoLoteItemIn(fluxo_disciplina_id=UUID(fd_id_str), status=st)
                for fd_id_str, st in requested.items()
            ],
            revertidos_em_cascata=reverted_out,
        )
