import logging
from typing import Optional
from uuid import UUID

from fastapi import HTTPException, status
from postgrest.exceptions import APIError
from supabase import Client

logger = logging.getLogger(__name__)


class BaseRepository:
    """Helpers compartilhados para consultas Supabase/PostgREST e tratamento seguro de erros SQL."""

    def __init__(self, db: Client):
        self.db = db

    @staticmethod
    def _first(response) -> Optional[dict]:
        return response.data[0] if response and response.data else None

    @staticmethod
    def _many(response) -> list[dict]:
        return response.data if response and response.data else []

    def _execute(
        self,
        operation,
        message: str,
        *,
        unique_detail: str | None = None,
        fk_detail: str | None = None,
    ):
        try:
            return operation.execute()
        except APIError as exc:
            # Mensagens de negócio emitidas explicitamente pelas funções transacionais.
            if exc.code in ("PT403", "PT404", "PT409", "PT422"):
                raise HTTPException(status_code=int(exc.code[2:]), detail=exc.message) from exc
            if exc.code in ("40001", "40P01"):
                raise HTTPException(status_code=409, detail="Alteração simultânea. Atualize os dados e tente novamente.") from exc
            if exc.code == "23505":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=unique_detail or "Já existe um registro com esses dados.",
                )
            if exc.code == "23503":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=fk_detail or "A operação viola um vínculo existente no banco de dados.",
                )
            if exc.code == "23502":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Um campo obrigatório não pode ficar vazio.",
                )
            if exc.code in ("23514", "22P02"):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Os dados violam uma restrição de formato ou integridade do banco de dados.",
                )
            logger.error("%s [SQLSTATE=%s]: %s", message, exc.code, exc.message)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"{message}.",
            )

    def get_profile(self, user_id: UUID) -> Optional[dict]:
        response = self._execute(
            self.db.table("perfis").select("*").eq("id", str(user_id)).limit(1),
            "Erro ao consultar perfil",
        )
        return self._first(response)
