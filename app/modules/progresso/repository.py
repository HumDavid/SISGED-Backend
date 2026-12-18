from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from postgrest.exceptions import APIError

from app.core.repository import BaseRepository


class ProgressoRepository(BaseRepository):
    """Persistência do progresso acadêmico do aluno (`progresso_aluno`)."""

    def get_flow(self, flow_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("fluxos").select("*").eq("id", str(flow_id)).limit(1),
            "Erro ao consultar fluxo curricular",
        )
        return self._first(response)

    def list_flow_disciplines(self, flow_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("fluxo_disciplinas")
            .select("*")
            .eq("fluxo_id", str(flow_id))
            .order("semestre"),
            "Erro ao listar disciplinas do fluxo",
        )
        return self._many(response)

    def list_disciplines_by_ids(self, discipline_ids: list[UUID]) -> list[dict]:
        if not discipline_ids:
            return []
        response = self._execute(
            self.db.table("disciplinas")
            .select("*")
            .in_("id", [str(item) for item in discipline_ids]),
            "Erro ao consultar disciplinas em lote",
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

    def list_student_progress(self, student_id: UUID) -> list[dict]:
        response = self._execute(
            self.db.table("progresso_aluno")
            .select("*")
            .eq("aluno_id", str(student_id)),
            "Erro ao consultar progresso do aluno",
        )
        return self._many(response)

    def upsert_progress_rows(self, student_id: UUID, rows: list[tuple[UUID, str]]) -> list[dict]:
        if not rows:
            return []
        now = datetime.now(timezone.utc).isoformat()
        payload = [
            {
                "aluno_id": str(student_id),
                "fluxo_disciplina_id": str(fd_id),
                "status": status_val,
                "atualizado_em": now,
            }
            for fd_id, status_val in rows
        ]
        response = self._execute(
            self.db.table("progresso_aluno")
            .upsert(payload, on_conflict="aluno_id,fluxo_disciplina_id")
            .select("*"),
            "Erro ao salvar progresso do aluno",
        )
        return self._many(response)

    def delete_progress_rows(self, student_id: UUID, flow_discipline_ids: list[UUID]) -> None:
        if not flow_discipline_ids:
            return
        self._execute(
            self.db.table("progresso_aluno")
            .delete()
            .eq("aluno_id", str(student_id))
            .in_("fluxo_disciplina_id", [str(item) for item in flow_discipline_ids]),
            "Erro ao remover progresso do aluno",
        )

    def apply_progress_changes(
        self,
        student_id: UUID,
        to_upsert: list[tuple[UUID, str]],
        to_delete: list[UUID],
        previous_rows: list[dict] | None = None,
    ) -> list[dict]:
        """
        Executa DELETE + UPSERT de progresso de forma atômica via RPC (`atualizar_progresso_lote_atomico`).
        Caso a migration 0003 ainda não tenha sido aplicada no banco (PGRST202), executa via PostgREST
        com rollback compensatório automático do snapshot anterior se a segunda etapa falhar.
        """
        if not to_upsert and not to_delete:
            return []

        # Se for apenas uma operação simples, uma única query HTTP já é atômica no PostgreSQL.
        if to_upsert and not to_delete:
            return self.upsert_progress_rows(student_id, to_upsert)
        if to_delete and not to_upsert:
            self.delete_progress_rows(student_id, to_delete)
            return []

        if hasattr(self.db, "rpc"):
            try:
                rpc_response = self.db.rpc(
                    "atualizar_progresso_lote_atomico",
                    {
                        "p_aluno_id": str(student_id),
                        "p_upserts": [
                            {"fluxo_disciplina_id": str(fd_id), "status": st}
                            for fd_id, st in to_upsert
                        ],
                        "p_deletes": [str(fd_id) for fd_id in to_delete],
                    },
                ).execute()
                return self._many(rpc_response)
            except APIError as exc:
                if exc.code != "PGRST202":
                    # Reutiliza mapeamento seguro do BaseRepository
                    return self._many(
                        self._execute(
                            type("_FailingOp", (), {"execute": staticmethod(lambda: (_ for _ in ()).throw(exc))})(),
                            "Erro ao atualizar progresso do aluno",
                        )
                    )

        deleted_ids_str = {str(fd_id) for fd_id in to_delete}
        deleted_backup = [
            {
                "aluno_id": str(student_id),
                "fluxo_disciplina_id": str(row["fluxo_disciplina_id"]),
                "status": row["status"],
                "atualizado_em": row.get("atualizado_em") or datetime.now(timezone.utc).isoformat(),
            }
            for row in (previous_rows or [])
            if str(row.get("fluxo_disciplina_id")) in deleted_ids_str
        ]

        self.delete_progress_rows(student_id, to_delete)
        try:
            return self.upsert_progress_rows(student_id, to_upsert)
        except Exception:
            if deleted_backup:
                try:
                    self.db.table("progresso_aluno").upsert(
                        deleted_backup,
                        on_conflict="aluno_id,fluxo_disciplina_id",
                    ).execute()
                except Exception:
                    pass
            raise
