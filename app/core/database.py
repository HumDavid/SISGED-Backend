from typing import Any

from supabase import Client, create_client

from app.core.config import settings

_client: Client | None = None


def get_supabase() -> Client:
    """Retorna o cliente Supabase sob demanda, permitindo testes sem .env real."""
    global _client
    if _client is None:
        if not settings.SUPABASE_URL or not settings.SUPABASE_KEY:
            raise RuntimeError(
                "Credenciais do Supabase ausentes. Configure SUPABASE_URL e SUPABASE_KEY no arquivo .env."
            )
        _client = create_client(settings.SUPABASE_URL, settings.SUPABASE_KEY)
    return _client


def set_supabase_client(client: Client | None) -> None:
    """Injeta (ou reseta) o cliente Supabase; útil em testes automatizados."""
    global _client
    _client = client


class _LazySupabaseProxy:
    """Proxy compatível com `from app.core.database import supabase` sem inicializar no import."""

    def __getattr__(self, name: str) -> Any:
        return getattr(get_supabase(), name)


supabase: Client = _LazySupabaseProxy()  # type: ignore[assignment]
