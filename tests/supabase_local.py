"""Suíte explícita de integração. A instância é criada por supabase/homologar.py."""
import os
import secrets

import httpx
import pytest

from app.core.config import settings

URL = "http://127.0.0.1:55321"


@pytest.fixture
def gateway():
    if settings.SUPABASE_URL != URL or not os.environ.get("SISGEDI_TEST_PUBLIC"):
        pytest.fail("Use supabase/homologar.py para criar uma instância local descartável.")
    with httpx.Client(base_url=URL, headers={"apikey": os.environ["SISGEDI_TEST_PUBLIC"]},
                      trust_env=False) as session:
        yield session


def test_conexao(client, gateway):
    assert client.get("/ready").status_code == 200
    resposta = client.get("/api/v1/cursos")
    assert resposta.status_code == 200
    assert any(c["codigo"] == "CC-UECE" for c in resposta.json())
    assert gateway.get("/rest/v1/perfis?select=id").status_code in (401, 403, 404)
