import secrets

from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader

from app.core.config import settings

MIN_ADMIN_KEY_LENGTH = 32

# Aparece como botão "Authorize" no /docs (esquema "AdminKey").
admin_key_scheme = APIKeyHeader(
    name="X-Admin-Key",
    scheme_name="AdminKey",
    auto_error=False,
    description="Chave administrativa configurada em ADMIN_API_KEY no servidor.",
)


def require_admin(provided: str | None = Depends(admin_key_scheme)) -> None:
    """Libera a rota somente com a chave administrativa correta."""
    expected = settings.ADMIN_API_KEY
    if len(expected) < MIN_ADMIN_KEY_LENGTH:
        # Falha fechada: sem chave forte configurada, as rotas administrativas não existem na prática.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Rotas administrativas desativadas. Configure ADMIN_API_KEY (mínimo 32 caracteres).",
        )
    if not provided or not secrets.compare_digest(provided.encode(), expected.encode()):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chave administrativa ausente ou inválida.",
        )
