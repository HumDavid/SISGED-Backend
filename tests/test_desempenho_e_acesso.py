from itertools import product
from random import Random
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

from app.core.config import settings
from app.core.database import set_supabase_client
from app.modules.matricula.repository import EnrollmentRepository
from app.modules.matricula.schemas import OfferOut
from app.modules.matricula.selection import Candidate, schedule_mask, select_offers


def offer(fd, *slots):
    oid = uuid4()
    return OfferOut(
        id=oid, periodo_id=uuid4(), fluxo_disciplina_id=fd,
        horarios=[
            dict(id=uuid4(), oferta_id=oid, dia_semana=day, turno=shift, slot_inicio=start, slot_fim=end)
            for day, shift, start, end in slots
        ],
    )


def test_schedule_mask_covers_multiple_days_and_inclusive_limits():
    mask = schedule_mask(offer(uuid4(), (0, "MANHA", 1, 3), (4, "NOITE", 5, 5)))
    assert mask.bit_count() == 4
    assert mask & schedule_mask(offer(uuid4(), (0, "MANHA", 3, 4)))
    assert mask & schedule_mask(offer(uuid4(), (4, "NOITE", 0, 5)))
    assert not mask & schedule_mask(offer(uuid4(), (0, "TARDE", 1, 3), (4, "NOITE", 0, 4)))


def test_selection_matches_full_enumeration():
    rng = Random(20261217)
    for _ in range(60):
        limit = rng.randint(4, 16)
        quota = rng.choice([None, 3, 6])
        groups = []
        for _ in range(6):
            fd = uuid4()
            sections = {}
            for start in rng.sample(range(5), rng.randint(1, 2)):
                section = offer(fd, (rng.randint(0, 1), "MANHA", start, start + 1))
                sections[schedule_mask(section)] = section
            groups.append(Candidate(rng.randint(1, 6), rng.randint(1, 5), rng.choice([True, False]), sections))

        # Enumeração independente, sem poda. A última optativa pode completar ou ultrapassar a meta.
        def evaluate(choices):
            score = credits = electives = used = 0
            for group, mask in zip(groups, choices):
                if not mask:
                    continue
                if used & mask or credits + group.credits > limit:
                    return (-1, -1)
                if group.elective:
                    if quota is not None and electives >= quota:
                        return (-1, -1)
                    electives += group.credits
                score += group.score
                credits += group.credits
                used |= mask
            return score, credits

        best = max(evaluate(choice) for choice in product(*[[0, *g.sections] for g in groups]))
        selected, limited = select_offers(groups, limit, quota)
        assert not limited
        ids = {section.id for section in selected}
        chosen = [next((k for k, v in g.sections.items() if v.id in ids), 0) for g in groups]
        assert len(selected) == sum(bool(k) for k in chosen)
        assert evaluate(chosen) == best


def test_selection_budget_keeps_a_feasible_partial_solution():
    a = offer(uuid4(), (0, "MANHA", 0, 2))
    b = offer(uuid4(), (1, "MANHA", 0, 2))
    groups = [Candidate(4, 1, False, {schedule_mask(o): o}) for o in [a, b]]
    assert select_offers(groups, 8, None, max_steps=2) == ([a], True)
    assert select_offers(groups, 8, None) == ([a, b], False)


def test_offer_list_includes_discipline_and_schedule_in_one_request():
    item = offer(uuid4(), (0, "TARDE", 0, 2))
    db = Mock()
    query = db.table.return_value
    row = item.model_dump(mode="json", exclude={"disciplina", "semestre", "tipo"})
    row["fluxo_disciplina"] = {"semestre": 2, "tipo": "OBRIGATORIA", "disciplina": {"nome": "Cálculo"}}
    query.select.return_value.eq.return_value.execute.return_value = SimpleNamespace(data=[row])
    repository = EnrollmentRepository(db)
    result, = repository.enrich_offers(repository.list_offers(item.periodo_id))
    db.table.assert_called_once_with("ofertas")
    fields = query.select.call_args.args[0]
    assert "horarios:oferta_horarios" in fields and "disciplina:disciplinas" in fields
    assert result["disciplina"]["nome"] == "Cálculo" and result["semestre"] == 2
    assert OfferOut(**result).horarios == item.horarios


def test_invalid_registration_does_not_echo_password_or_request_body(client):
    set_supabase_client(Mock())
    payload = {"email": "contato@example.org", "nome": "Estudante", "senha": "senha-ficticia"}
    response = client.post("/api/v1/perfis/coordenador", json=payload)
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert payload["senha"] not in response.text and payload["email"] not in response.text
    assert all(set(error) == {"type", "loc", "msg"} for error in response.json()["detail"])


def test_api_requires_bearer_and_disallows_unexpected_cors_headers(client):
    response = client.get("/api/v1/me", headers={"Authorization": "Basic test"})
    assert response.status_code == 401 and response.headers["cache-control"] == "no-store"
    headers = {
        "Origin": settings.cors_origins_list[0],
        "Access-Control-Request-Method": "PUT",
        "Access-Control-Request-Headers": "authorization,content-type",
    }
    response = client.options("/api/v1/progresso/lote", headers=headers)
    assert response.status_code == 200
    assert "access-control-allow-credentials" not in response.headers
    headers["Access-Control-Request-Headers"] = "x-client-override"
    assert client.options("/api/v1/progresso/lote", headers=headers).status_code == 400
