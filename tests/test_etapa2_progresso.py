from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

from app.core.auth import get_current_user
from app.main import app
from app.modules.progresso.router import get_progresso_service
from app.modules.progresso.schemas import ProgressoLoteItemIn
from app.modules.progresso.service import ProgressoService
from tests.conftest import make_fake_user


class InMemoryProgressoRepo:
    def __init__(self, student_id: UUID, flow_id: UUID, min_opt_credits: int = 4, role: str = "ALUNO"):
        self.student_id = student_id
        self.flow_id = flow_id
        self.role = role
        self.min_opt_credits = min_opt_credits

        self.d_alg, self.d_ed, self.d_bd, self.d_opt = uuid4(), uuid4(), uuid4(), uuid4()
        self.fd_alg, self.fd_ed, self.fd_bd, self.fd_opt = uuid4(), uuid4(), uuid4(), uuid4()

        self.flow_discs = [
            {"id": str(self.fd_alg), "fluxo_id": str(flow_id), "disciplina_id": str(self.d_alg), "semestre": 1, "tipo": "OBRIGATORIA"},
            {"id": str(self.fd_ed), "fluxo_id": str(flow_id), "disciplina_id": str(self.d_ed), "semestre": 2, "tipo": "OBRIGATORIA"},
            {"id": str(self.fd_bd), "fluxo_id": str(flow_id), "disciplina_id": str(self.d_bd), "semestre": 3, "tipo": "OBRIGATORIA"},
            {"id": str(self.fd_opt), "fluxo_id": str(flow_id), "disciplina_id": str(self.d_opt), "semestre": 4, "tipo": "OPTATIVA"},
        ]
        self.discs = {
            str(self.d_alg): {"id": str(self.d_alg), "codigo": "CC1", "nome": "Algoritmos", "creditos": 4},
            str(self.d_ed): {"id": str(self.d_ed), "codigo": "CC2", "nome": "Estruturas de Dados", "creditos": 4},
            str(self.d_bd): {"id": str(self.d_bd), "codigo": "CC3", "nome": "Banco de Dados", "creditos": 4},
            str(self.d_opt): {"id": str(self.d_opt), "codigo": "CC4", "nome": "Machine Learning", "creditos": 4},
        }
        # Cadeia transitiva: Algoritmos -> ED -> BD; e ED -> Machine Learning
        self.prereqs = [
            {"fluxo_disciplina_id": str(self.fd_ed), "requisito_id": str(self.fd_alg)},
            {"fluxo_disciplina_id": str(self.fd_bd), "requisito_id": str(self.fd_ed)},
            {"fluxo_disciplina_id": str(self.fd_opt), "requisito_id": str(self.fd_ed)},
        ]
        self.progress: dict[str, dict] = {}

    def get_profile(self, uid: UUID):
        return {
            "id": str(uid),
            "papel": self.role,
            "curso_id": str(uuid4()),
            "fluxo_id": str(self.flow_id) if self.role == "ALUNO" else None,
            "aprovado": True,
        }

    def get_flow(self, fid: UUID):
        return {
            "id": str(self.flow_id),
            "max_creditos_semestre": 20,
            "creditos_optativas_minimos": self.min_opt_credits,
        }

    def list_flow_disciplines(self, fid: UUID):
        return list(self.flow_discs)

    def list_disciplines_by_ids(self, dids: list[UUID]):
        return [self.discs[str(d)] for d in dids if str(d) in self.discs]

    def list_prerequisites_by_flow(self, fid: UUID):
        return list(self.prereqs)

    def list_student_progress(self, sid: UUID):
        return list(self.progress.values())

    def upsert_progress_rows(self, sid: UUID, rows: list[tuple[UUID, str]]):
        now = datetime.now(timezone.utc).isoformat()
        out = []
        for fd_id, st in rows:
            row = {
                "aluno_id": str(sid),
                "fluxo_disciplina_id": str(fd_id),
                "status": st,
                "atualizado_em": now,
            }
            self.progress[str(fd_id)] = row
            out.append(row)
        return out

    def delete_progress_rows(self, sid: UUID, fd_ids: list[UUID]):
        for fd_id in fd_ids:
            self.progress.pop(str(fd_id), None)


def test_progresso_routes_registered_and_lote_not_shadowed(client):
    paths = set(app.openapi()["paths"].keys())
    assert "/api/v1/progresso" in paths
    assert "/api/v1/progresso/resumo" in paths
    assert "/api/v1/progresso/lote" in paths
    assert "/api/v1/progresso/{fluxo_disciplina_id}" in paths

    student_id = uuid4()
    repo = InMemoryProgressoRepo(student_id, uuid4())
    app.dependency_overrides[get_current_user] = lambda: make_fake_user(student_id)
    app.dependency_overrides[get_progresso_service] = lambda: ProgressoService(repo)

    # PUT /api/v1/progresso/lote funciona via HTTP sem tentar parsear "lote" como UUID
    res = client.put(
        "/api/v1/progresso/lote",
        json={"itens": [{"fluxo_disciplina_id": str(repo.fd_alg), "status": "CONCLUIDA"}]},
    )
    assert res.status_code == 200
    assert len(res.json()["atualizados"]) == 1


def test_progresso_blocks_coordinator_with_403():
    coord_id = uuid4()
    repo = InMemoryProgressoRepo(coord_id, uuid4(), role="COORDENADOR")
    service = ProgressoService(repo)

    with pytest.raises(HTTPException) as exc:
        service.set_status(coord_id, repo.fd_alg, "CONCLUIDA")
    assert exc.value.status_code == 403


def test_progresso_enforces_prerequisites_with_us09_message():
    student_id = uuid4()
    repo = InMemoryProgressoRepo(student_id, uuid4())
    service = ProgressoService(repo)

    # 1. Tentar marcar ED estando Algoritmos PENDENTE -> 409 com texto exato da US09
    with pytest.raises(HTTPException) as exc:
        service.set_status(student_id, repo.fd_ed, "CURSANDO")
    assert exc.value.status_code == 409
    detail = exc.value.detail
    assert detail["codigo"] == "PRE_REQUISITO_PENDENTE"
    assert detail["mensagem"] == "Não é possível selecionar Estruturas de Dados. Pré-requisito pendente: Algoritmos"
    assert detail["pre_requisitos_pendentes"][0]["nome"] == "Algoritmos"

    # 2. Marcar Algoritmos como CURSANDO ainda NÃO libera ED
    service.set_status(student_id, repo.fd_alg, "CURSANDO")
    with pytest.raises(HTTPException) as exc:
        service.set_status(student_id, repo.fd_ed, "CURSANDO")
    assert exc.value.status_code == 409
    assert exc.value.detail["pre_requisitos_pendentes"][0]["status"] == "CURSANDO"

    # 3. Marcar Algoritmos como CONCLUIDA libera ED
    service.set_status(student_id, repo.fd_alg, "CONCLUIDA")
    res = service.set_status(student_id, repo.fd_ed, "CONCLUIDA")
    assert res.status == "CONCLUIDA"


def test_progresso_transitive_cascade_on_clear_and_downgrade():
    student_id = uuid4()
    repo = InMemoryProgressoRepo(student_id, uuid4())
    service = ProgressoService(repo)

    # Marca toda a cadeia: Algoritmos (CONCLUIDA) -> ED (CONCLUIDA) -> BD (CURSANDO) e ML (CONCLUIDA)
    service.set_status(student_id, repo.fd_alg, "CONCLUIDA")
    service.set_status(student_id, repo.fd_ed, "CONCLUIDA")
    service.set_status(student_id, repo.fd_bd, "CURSANDO")
    service.set_status(student_id, repo.fd_opt, "CONCLUIDA")

    # Tentar rebaixar Algoritmos CONCLUIDA -> CURSANDO sem cascata -> 409 listando ED, BD e ML
    with pytest.raises(HTTPException) as exc:
        service.set_status(student_id, repo.fd_alg, "CURSANDO", cascata=False)
    assert exc.value.status_code == 409
    assert exc.value.detail["codigo"] == "DEPENDENTES_VINCULADOS"
    affected_names = {d["nome"] for d in exc.value.detail["dependentes_afetados"]}
    assert affected_names == {"Estruturas de Dados", "Banco de Dados", "Machine Learning"}

    # Rebaixar com cascata=True mantém Algoritmos CURSANDO e limpa todos os dependentes
    res_down = service.set_status(student_id, repo.fd_alg, "CURSANDO", cascata=True)
    assert res_down.status == "CURSANDO"
    assert len(res_down.revertidos_em_cascata) == 3
    assert set(repo.progress.keys()) == {str(repo.fd_alg)}

    # Refaz cadeia e testa DELETE com cascata=False e cascata=True
    service.set_status(student_id, repo.fd_alg, "CONCLUIDA")
    service.set_status(student_id, repo.fd_ed, "CONCLUIDA")
    service.set_status(student_id, repo.fd_bd, "CONCLUIDA")

    with pytest.raises(HTTPException) as exc:
        service.clear_status(student_id, repo.fd_alg, cascata=False)
    assert exc.value.status_code == 409
    assert exc.value.detail["codigo"] == "DEPENDENTES_VINCULADOS"

    res_del = service.clear_status(student_id, repo.fd_alg, cascata=True)
    assert res_del.status == "PENDENTE"
    assert {d.nome for d in res_del.revertidos_em_cascata} == {"Estruturas de Dados", "Banco de Dados"}
    assert repo.progress == {}


def test_progresso_batch_and_summary_percentages():
    student_id = uuid4()
    repo = InMemoryProgressoRepo(student_id, uuid4(), min_opt_credits=4)
    service = ProgressoService(repo)

    # Lote com dependência interna (Algoritmos + ED juntos) é válido!
    res = service.update_batch(
        student_id,
        [
            ProgressoLoteItemIn(fluxo_disciplina_id=repo.fd_alg, status="CONCLUIDA"),
            ProgressoLoteItemIn(fluxo_disciplina_id=repo.fd_ed, status="CONCLUIDA"),
        ],
    )
    assert len(res.atualizados) == 2

    # Resumo: 3 obrigatórias (12 créd.) + 4 créd. optativas mín. = 16 créd. exigidos; 8 concluídos = 50%
    summary = service.get_summary(student_id)
    assert summary.concluidas == 2
    assert summary.total_disciplinas == 4
    assert summary.percentual_disciplinas == 50.0
    assert summary.creditos_exigidos_total == 16
    assert summary.percentual_creditos == 50.0

    # Se min_opt_credits == 0, concluir optativa NÃO infla percentual acima das obrigatórias concluídas
    repo.min_opt_credits = 0
    service.set_status(student_id, repo.fd_opt, "CONCLUIDA")
    summary_no_opt = service.get_summary(student_id)
    # Obrigatórias: 8 de 12 concluídas = 66.7% (não 100%!)
    assert summary_no_opt.creditos_exigidos_total == 12
    assert summary_no_opt.percentual_creditos == 66.7


def test_progresso_batch_rejects_contradictory_cascade():
    """Regressão da varredura: não pode desmarcar A e manter C CONCLUIDA se B depende de A."""
    student_id = uuid4()
    repo = InMemoryProgressoRepo(student_id, uuid4())
    service = ProgressoService(repo)

    service.set_status(student_id, repo.fd_alg, "CONCLUIDA")
    service.set_status(student_id, repo.fd_ed, "CONCLUIDA")
    service.set_status(student_id, repo.fd_bd, "CONCLUIDA")
    snapshot_before = dict(repo.progress)

    with pytest.raises(HTTPException) as exc:
        service.update_batch(
            student_id,
            [
                ProgressoLoteItemIn(fluxo_disciplina_id=repo.fd_alg, status="PENDENTE"),
                ProgressoLoteItemIn(fluxo_disciplina_id=repo.fd_bd, status="CONCLUIDA"),
            ],
            cascata=True,
        )

    assert exc.value.status_code == 409
    assert exc.value.detail["codigo"] == "PRE_REQUISITO_PENDENTE"
    assert "Estruturas de Dados" in exc.value.detail["mensagem"]
    # Garante que nenhuma escrita parcial ocorreu no banco
    assert repo.progress == snapshot_before
