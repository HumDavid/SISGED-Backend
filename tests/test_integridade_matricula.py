"""Regressão das janelas de matrícula, visibilidade e gravações transacionais."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from postgrest.exceptions import APIError

from app.core.auth import get_current_user
from app.core.config import settings
from app.main import app
from app.modules.matricula.repository import EnrollmentRepository
from app.modules.matricula.router import get_enrollment_service
from app.modules.matricula.service import EnrollmentService
from tests.conftest import make_fake_user


@pytest.fixture
def enrollment():
    student, course, flow, pid, eid, oid = (uuid4() for _ in range(6))
    now = datetime.now(timezone.utc).isoformat()
    today = settings.today().isoformat()
    period = dict(id=pid, fluxo_id=flow, data_inicio=today, data_fim=today, criado_em=now,
                  semestre_letivo="2027.1", iniciado=True, finalizado_em=None)
    profile = dict(id=student, papel="ALUNO", curso_id=course, fluxo_id=flow)
    repo = Mock(spec=EnrollmentRepository)
    repo.get_profile.return_value = profile
    repo.get_period.return_value = period
    repo.get_flow.return_value = dict(curso_id=course, status="PUBLICADO", max_creditos_semestre=8)
    repo.list_periods.return_value = [period]
    repo.get_enrollment.return_value = dict(id=eid, aluno_id=student, periodo_id=pid, status="RASCUNHO")
    repo.list_enrollment_items.return_value = [{"oferta_id": oid}]
    repo.list_offers.return_value = []
    repo.enrich_offers.return_value = []
    repo.list_prerequisites_by_flow.return_value = []
    repo.list_all_flow_disciplines.return_value = []
    repo.list_disciplines_by_ids.return_value = []
    repo.get_student_progress.return_value = []
    service = EnrollmentService(repo)
    app.dependency_overrides[get_current_user] = lambda: make_fake_user(student)
    app.dependency_overrides[get_enrollment_service] = lambda: service
    return SimpleNamespace(student=student, profile=profile, period=period, repo=repo, service=service,
                           pid=pid, oid=oid, url=f"/api/v1/matriculas/periodos/{pid}")


@pytest.mark.parametrize("state", ["NAO_INICIADO", "AGENDADO", "FORA_DO_PRAZO", "FINALIZADO"])
def test_period_window_applies_to_all_student_operations(client, enrollment, state):
    case = enrollment
    today = settings.today()
    if state == "AGENDADO":
        case.period.update(data_inicio=today + timedelta(days=1), data_fim=today + timedelta(days=3))
    elif state == "NAO_INICIADO":
        case.period.update(iniciado=False)
    elif state == "FORA_DO_PRAZO":
        case.period.update(data_inicio=today - timedelta(days=5), data_fim=today - timedelta(days=1))
    else:
        case.period.update(iniciado=False, finalizado_em=datetime.now(timezone.utc))

    assert not case.service.verify_enrollment_mode(case.student).ativo
    periods = client.get("/api/v1/matriculas/periodos").json()
    assert [p["estado"] for p in periods] == ([] if state == "NAO_INICIADO" else [state])
    for method, path, data in [
        ("GET", "/ofertas", None),
        ("GET", "/recomendacao", None),
        ("POST", "/iniciar-matricula", None),
        ("POST", "/aplicar-recomendacao", None),
        ("POST", "/itens", {"oferta_id": str(case.oid)}),
        ("DELETE", f"/itens/{case.oid}", None),
        ("POST", "/enviar", None),
    ]:
        response = client.request(method, case.url + path, json=data)
        assert response.status_code == 409, (path, response.text)
    case.repo.list_offers.assert_not_called()
    case.repo.get_enrollment.assert_not_called()
    case.repo.save_enrollment.assert_not_called()


def test_both_dates_inclusive_and_coordinator_can_view_scheduled_offers(client, enrollment):
    case = enrollment
    assert client.get("/api/v1/matriculas/periodos").json()[0]["estado"] == "ABERTO"
    assert case.service.verify_enrollment_mode(case.student).ativo
    assert client.get(case.url + "/ofertas").status_code == 200
    case.period.update(data_inicio=settings.today() + timedelta(days=1), data_fim=settings.today() + timedelta(days=2))
    case.profile.update(papel="COORDENADOR", aprovado=True)
    assert client.get(case.url + "/ofertas").status_code == 200
    assert client.patch(case.url + "/finalizar").status_code == 409
    case.repo.change_period_state.assert_not_called()


def test_only_coordinator_can_unschedule_a_future_opening(client, enrollment):
    case = enrollment
    url = case.url + "/desagendar"
    assert client.patch(url).status_code == 403
    case.profile.update(papel="COORDENADOR", aprovado=True)
    assert client.patch(url).status_code == 409
    case.repo.unschedule_period.assert_not_called()
    case.period.update(data_inicio=settings.today() + timedelta(days=1), data_fim=settings.today() + timedelta(days=2))
    case.repo.unschedule_period.return_value = {**case.period, "iniciado": False}
    result = client.patch(url)
    assert result.status_code == 200 and result.json()["estado"] == "NAO_INICIADO"
    case.repo.unschedule_period.assert_called_once_with(case.pid)
    case.repo.change_period_state.assert_not_called()


def test_history_exposes_only_own_sent_enrollment(client, enrollment):
    case = enrollment
    case.period.update(iniciado=False, finalizado_em=datetime.now(timezone.utc))
    assert client.get(case.url + "/minha-matricula").status_code == 404
    case.repo.get_enrollment.return_value["status"] = "ENVIADA"
    case.repo.list_enrollment_items.return_value = []
    assert client.get(case.url + "/minha-matricula").json()["status"] == "ENVIADA"
    case.profile["fluxo_id"] = uuid4()
    assert client.get(case.url + "/minha-matricula").status_code == 403
    assert client.get(case.url + "/ofertas").status_code == 403


@pytest.mark.parametrize("path", ["/enviar", "/aplicar-recomendacao"])
def test_stale_browser_does_not_overwrite_or_submit_a_new_selection(client, enrollment, path):
    case = enrollment
    response = client.post(case.url + path, json={"ofertas_esperadas": [str(uuid4())]})
    assert response.status_code == 409
    assert "grade mudou" in response.json()["detail"]
    case.repo.save_enrollment.assert_not_called()


def test_foreign_period_offer_rejected_before_draft_creation(client, enrollment):
    case = enrollment
    case.repo.get_enrollment.return_value = None
    case.repo.enrich_offers.return_value = [dict(id=case.oid, periodo_id=uuid4())]
    result = client.post(case.url + "/itens", json={"oferta_id": str(case.oid)})
    assert result.status_code == 400
    case.repo.save_enrollment.assert_not_called()


def test_period_edit_does_not_report_success_if_start_won_the_race(client, enrollment):
    case = enrollment
    case.period.update(iniciado=False)
    case.profile.update(papel="COORDENADOR", aprovado=True)
    case.repo.update_period.return_value = None
    assert client.patch(case.url, json={"semestre_letivo": "2028.1"}).status_code == 409


@pytest.mark.parametrize("status", ["RASCUNHO", "ARQUIVADO"])
def test_start_rechecks_flow_status(client, enrollment, status):
    case = enrollment
    case.period.update(iniciado=False)
    case.profile.update(papel="COORDENADOR", aprovado=True)
    case.repo.get_flow.return_value["status"] = status
    assert client.patch(case.url + "/iniciar").status_code == 409
    case.repo.change_period_state.assert_not_called()


def test_repository_translates_race_and_never_retries_with_separate_writes():
    db = Mock()
    sid, pid, oid = uuid4(), uuid4(), uuid4()
    db.rpc.return_value.execute.side_effect = APIError({
        "code": "PT409", "message": "A grade foi alterada.", "details": None, "hint": None,
    })
    with pytest.raises(HTTPException) as exc:
        EnrollmentRepository(db).save_enrollment(sid, pid, "ENVIAR", [oid], [oid])
    assert exc.value.status_code == 409 and "alterada" in exc.value.detail
    db.rpc.assert_called_once_with("salvar_matricula_atomica", {
        "p_aluno_id": str(sid), "p_periodo_id": str(pid), "p_acao": "ENVIAR",
        "p_esperadas": [str(oid)], "p_ofertas": [str(oid)], "p_fuso": settings.APP_TIMEZONE,
    })
    db.table.assert_not_called()
