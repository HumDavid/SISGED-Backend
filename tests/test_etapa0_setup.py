from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.main import app
from app.modules.flows.schemas import FlowCreate, FlowUpdate
from app.modules.matricula.schemas import EnrollmentPeriodCreate, ScheduleInput


def test_app_boots_and_mounts_all_module_routers():
    paths = set(app.openapi()["paths"].keys())
    assert "/api/v1/cursos" in paths
    assert "/api/v1/me" in paths
    assert "/api/v1/fluxos" in paths
    assert "/api/v1/matriculas/periodos" in paths
    assert "/api/v1/simulacoes" in paths


def test_settings_timezone_and_cors_parsing():
    custom = Settings(
        SUPABASE_URL="https://example.supabase.co",
        SUPABASE_KEY="service-key",
        CORS_ORIGINS="http://localhost:5173, https://sisgedi.uece.br , ",
        APP_TIMEZONE="America/Fortaleza",
    )
    assert custom.cors_origins_list == ["http://localhost:5173", "https://sisgedi.uece.br"]
    assert custom.timezone == ZoneInfo("America/Fortaleza")
    assert isinstance(custom.today(), date)
    assert settings.timezone == ZoneInfo(settings.APP_TIMEZONE)


def test_core_schema_validations():
    with pytest.raises(ValidationError):
        FlowCreate(nome="Fluxo 2027", ingresso="2027.3")

    with pytest.raises(ValidationError):
        FlowUpdate()

    with pytest.raises(ValidationError):
        ScheduleInput(dia_semana=0, turno="MANHA", slot_inicio=3, slot_fim=1)

    with pytest.raises(ValidationError):
        EnrollmentPeriodCreate(
            semestre_letivo="2027.1",
            data_inicio=date(2027, 2, 20),
            data_fim=date(2027, 2, 10),
        )


def test_migrations_and_seed_files_exist_and_cover_core_tables():
    supabase_dir = Path(__file__).resolve().parent.parent / "supabase"
    m1 = (supabase_dir / "migrations" / "0001_initial_schema.sql").read_text(encoding="utf-8")
    m2 = (supabase_dir / "migrations" / "0002_etapa0_evolucoes.sql").read_text(encoding="utf-8")
    m3 = (supabase_dir / "migrations" / "0003_transactional_rpcs.sql").read_text(encoding="utf-8")
    seed = (supabase_dir / "seed.sql").read_text(encoding="utf-8")

    expected_tables = [
        "cursos",
        "perfis",
        "fluxos",
        "disciplinas",
        "fluxo_disciplinas",
        "pre_requisitos",
        "areas_interesse",
        "fluxo_disciplina_areas",
        "progresso_aluno",
        "prioridades_aluno",
        "foco_aluno",
        "simulacoes",
        "simulacao_itens",
        "periodos_matricula",
        "ofertas",
        "oferta_horarios",
        "matriculas",
        "matricula_itens",
    ]
    for table in expected_tables:
        assert f"create table if not exists public.{table}" in m1

    assert "handle_new_user" in m1
    assert "creditos_optativas_minimos" in m2
    assert "finalizado_em" in m2
    assert "atualizar_progresso_lote_atomico" in m3
    assert "duplicar_fluxo_atomico" in m3
    assert "CC-UECE" in seed
