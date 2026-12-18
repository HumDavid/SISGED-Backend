from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.database import set_supabase_client
from app.main import app


@pytest.fixture(autouse=True)
def reset_overrides():
    """Garante isolamento entre testes limpando overrides e cliente injetado."""
    yield
    app.dependency_overrides.clear()
    set_supabase_client(None)


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def make_fake_user(user_id: UUID | None = None, email: str = "usuario@uece.br") -> SimpleNamespace:
    return SimpleNamespace(id=str(user_id or uuid4()), email=email)
