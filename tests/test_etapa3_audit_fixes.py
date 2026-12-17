from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from postgrest.exceptions import APIError

from app.core.auth import get_current_user
from app.core.repository import BaseRepository
from app.main import app
from app.modules.courses.repository import CursoRepository
from app.modules.flows.router import get_flow_service
from app.modules.flows.service import FlowService
from app.modules.perfis.repository import PerfilRepository
from app.modules.perfis.router import get_perfil_service
from app.modules.perfis.service import PerfilService
from app.modules.progresso.repository import ProgressoRepository
from app.modules.progresso.service import ProgressoService
from tests.conftest import make_fake_user


# ---------------------------------------------------------------------------
# 1. Segurança RBAC no Cadastro e Aprovação de Coordenadores
# ---------------------------------------------------------------------------

def test_coordenador_approval_policy_prevents_existing_course_takeover(client):
    curso_id = uuid4()
    founder_id = uuid4()
    joiner_id = uuid4()
    other_coord_id = uuid4()
    student_id = uuid4()

    class InMemoryPerfilRepo:
        def __init__(self):
            self.courses = {
                str(curso_id): {"id": str(curso_id), "nome": "Ciência da Computação", "codigo": "CC-UECE"}
            }
            self.profiles: dict[str, dict] = {
                str(other_coord_id): {
                    "id": str(other_coord_id),
                    "nome": "Coord Outro Curso",
                    "papel": "COORDENADOR",
                    "curso_id": str(uuid4()),
                    "fluxo_id": None,
                    "aprovado": True,
                    "criado_em": datetime.now(timezone.utc).isoformat(),
                    "atualizado_em": datetime.now(timezone.utc).isoformat(),
                },
                str(student_id): {
                    "id": str(student_id),
                    "nome": "Aluno",
                    "papel": "ALUNO",
                    "curso_id": str(curso_id),
                    "fluxo_id": str(uuid4()),
                    "aprovado": True,
                    "criado_em": datetime.now(timezone.utc).isoformat(),
                    "atualizado_em": datetime.now(timezone.utc).isoformat(),
                },
            }
            self._next_ids = [founder_id, joiner_id]

        def buscar_por_id(self, pid: UUID):
            row = self.profiles.get(str(pid))
            return dict(row) if row else None

        def curso_existe(self, cid: UUID):
            return str(cid) in self.courses

        def buscar_curso_por_codigo(self, codigo: str):
            return None

        def curso_tem_coordenador_aprovado(self, cid: UUID):
            return any(
                p["curso_id"] == str(cid) and p["papel"] == "COORDENADOR" and p["aprovado"]
                for p in self.profiles.values()
            )

        def criar_usuario_auth(self, email, senha, nome, papel, curso_id, fluxo_id=None):
            uid = self._next_ids.pop(0)
            now = datetime.now(timezone.utc).isoformat()
            profile = {
                "id": str(uid),
                "email": email,
                "nome": nome,
                "papel": papel,
                "curso_id": str(curso_id),
                "fluxo_id": str(fluxo_id) if fluxo_id else None,
                "aprovado": False,
                "criado_em": now,
                "atualizado_em": now,
            }
            self.profiles[str(uid)] = profile
            return dict(profile)

        def aprovar_perfil(self, pid: UUID):
            row = self.profiles.get(str(pid))
            if not row:
                return None
            row["aprovado"] = True
            return dict(row)

        def definir_aprovacao_perfil(self, pid: UUID, aprovado: bool):
            row = self.profiles.get(str(pid))
            if not row:
                return None
            row["aprovado"] = aprovado
            return dict(row)

        def listar_coordenadores_pendentes(self, cid: UUID):
            return [
                dict(p)
                for p in self.profiles.values()
                if p["curso_id"] == str(cid) and p["papel"] == "COORDENADOR" and not p["aprovado"]
            ]

        def deletar_usuario(self, pid: UUID):
            self.profiles.pop(str(pid), None)

    repo = InMemoryPerfilRepo()
    service = PerfilService(repo)  # type: ignore[arg-type]
    app.dependency_overrides[get_perfil_service] = lambda: service

    # 1º coordenador em curso ainda sem coordenador ativo -> auto-aprovado!
    res1 = client.post(
        "/api/v1/perfis/coordenador",
        json={
            "email": "coord1@uece.br",
            "senha": "password123",
            "nome": "Prof. Fundador",
            "curso_id": str(curso_id),
        },
    )
    assert res1.status_code == 201
    assert res1.json()["aprovado"] is True

    # 2º coordenador tentando entrar no MESMO curso já coordenado -> fica PENDENTE (aprovado=False)!
    res2 = client.post(
        "/api/v1/perfis/coordenador",
        json={
            "email": "invasor@uece.br",
            "senha": "password123",
            "nome": "Solicitante",
            "curso_id": str(curso_id),
        },
    )
    assert res2.status_code == 201
    assert res2.json()["aprovado"] is False

    # Coordenador pendente ou aluno ou coordenador de outro curso NÃO podem aprovar
    app.dependency_overrides[get_current_user] = lambda: make_fake_user(joiner_id)
    assert client.patch(f"/api/v1/perfis/coordenadores/{joiner_id}/aprovar").status_code == 403

    app.dependency_overrides[get_current_user] = lambda: make_fake_user(student_id)
    assert client.get("/api/v1/perfis/coordenadores/pendentes").status_code == 403

    app.dependency_overrides[get_current_user] = lambda: make_fake_user(other_coord_id)
    assert client.patch(f"/api/v1/perfis/coordenadores/{joiner_id}/aprovar").status_code == 403

    # Coordenador aprovado do mesmo curso vê pendentes e aprova com sucesso
    app.dependency_overrides[get_current_user] = lambda: make_fake_user(founder_id)
    pending_res = client.get("/api/v1/perfis/coordenadores/pendentes")
    assert pending_res.status_code == 200
    assert [p["id"] for p in pending_res.json()] == [str(joiner_id)]

    approve_res = client.patch(f"/api/v1/perfis/coordenadores/{joiner_id}/aprovar")
    assert approve_res.status_code == 200
    assert approve_res.json()["aprovado"] is True

    # Coordenador aprovado NÃO pode excluir outro coordenador já aprovado
    assert client.delete(f"/api/v1/perfis/{joiner_id}").status_code == 403


# ---------------------------------------------------------------------------
# 2. BaseRepository: mapeamento SQLSTATE e ausência de vazamento SQL em 500
# ---------------------------------------------------------------------------

def test_base_repository_maps_sqlstates_and_hides_raw_sql_on_500():
    repo = BaseRepository(db=SimpleNamespace())  # type: ignore[arg-type]

    def failing_op(code: str, msg: str):
        class _Op:
            def execute(self):
                raise APIError({"code": code, "message": msg, "details": None, "hint": None})

        return _Op()

    with pytest.raises(HTTPException) as exc_unique:
        repo._execute(failing_op("23505", "duplicate key value violates unique constraint"), "Falha")
    assert exc_unique.value.status_code == 409

    with pytest.raises(HTTPException) as exc_notnull:
        repo._execute(failing_op("23502", 'null value in column "nome" violates not-null constraint'), "Falha")
    assert exc_notnull.value.status_code == 400

    with pytest.raises(HTTPException) as exc_500:
        repo._execute(failing_op("42P01", 'relation "public.tabela_secreta" does not exist'), "Erro ao consultar dados")
    assert exc_500.value.status_code == 500
    assert "tabela_secreta" not in exc_500.value.detail
    assert exc_500.value.detail == "Erro ao consultar dados."


# ---------------------------------------------------------------------------
# 3. PATCH de fluxos com campos explícitos `null` e duplicação em lote (sem N+1)
# ---------------------------------------------------------------------------

def test_flow_patch_ignores_explicit_nulls_without_500_and_duplicates_in_batch(client):
    coord_id = uuid4()
    curso_id = uuid4()
    flow_id = uuid4()
    new_flow_id = uuid4()
    d1, d2 = uuid4(), uuid4()
    fd1, fd2 = uuid4(), uuid4()
    new_fd1, new_fd2 = uuid4(), uuid4()
    area_id = uuid4()

    class BatchFlowRepo:
        def __init__(self):
            self.updated_flow_payloads = []
            self.updated_disc_payloads = []
            self.batch_calls = []
            self.flow = {
                "id": str(flow_id),
                "curso_id": str(curso_id),
                "criado_por_id": str(coord_id),
                "nome": "Fluxo Base",
                "ingresso": "2026.1",
                "status": "RASCUNHO",
                "eh_modelo_base": False,
                "max_creditos_semestre": 24,
                "creditos_optativas_minimos": 8,
            }
            self.items = [
                {"id": str(fd1), "fluxo_id": str(flow_id), "disciplina_id": str(d1), "semestre": 1, "tipo": "OBRIGATORIA"},
                {"id": str(fd2), "fluxo_id": str(flow_id), "disciplina_id": str(d2), "semestre": 2, "tipo": "OBRIGATORIA"},
            ]

        def get_profile(self, uid):
            return {"id": str(coord_id), "papel": "COORDENADOR", "aprovado": True, "curso_id": str(curso_id)}

        def get_flow(self, fid):
            return dict(self.flow)

        def update_flow(self, fid, data):
            self.updated_flow_payloads.append(data)
            self.flow.update(data)
            return dict(self.flow)

        def get_flow_discipline(self, fdid):
            return next((dict(i) for i in self.items if i["id"] == str(fdid)), None)

        def update_flow_discipline(self, fdid, data):
            self.updated_disc_payloads.append(data)
            return {**self.items[0], **data}

        def create_flow(self, data):
            return {**data, "id": str(new_flow_id)}

        def list_flow_disciplines(self, fid):
            return list(self.items)

        def list_flow_disciplines_by_flows(self, fids):
            return []

        def list_disciplines_by_ids(self, dids):
            return []

        def list_prerequisites(self, fid):
            return [{"fluxo_id": str(flow_id), "fluxo_disciplina_id": str(fd2), "requisito_id": str(fd1)}]

        def list_prerequisites_by_flows(self, fids):
            return []

        def list_discipline_area_links(self, fd_ids):
            if not fd_ids:
                return []
            return [{"fluxo_disciplina_id": str(fd1), "area_id": str(area_id)}]

        def list_areas_by_ids(self, area_ids):
            return []

        def add_flow_disciplines_batch(self, rows):
            self.batch_calls.append(("fd_batch", len(rows)))
            return [
                {**rows[0], "id": str(new_fd1)},
                {**rows[1], "id": str(new_fd2)},
            ]

        def add_discipline_areas_batch(self, rows):
            self.batch_calls.append(("areas_batch", rows))
            return rows

        def add_prerequisites_batch(self, rows):
            self.batch_calls.append(("prereq_batch", rows))
            return rows

    repo = BatchFlowRepo()
    service = FlowService(repo)  # type: ignore[arg-type]
    app.dependency_overrides[get_current_user] = lambda: make_fake_user(coord_id)
    app.dependency_overrides[get_flow_service] = lambda: service

    # PATCH /fluxos/{id} com "nome": null e "max_creditos_semestre": 20 não envia None para o banco
    res_flow = client.patch(
        f"/api/v1/fluxos/{flow_id}",
        json={"nome": None, "max_creditos_semestre": 20},
    )
    assert res_flow.status_code == 200
    assert repo.updated_flow_payloads == [{"max_creditos_semestre": 20}]

    # PATCH /fluxos/{id}/disciplinas/{fd_id} com "semestre": null e "tipo": "OPTATIVA" não gera TypeError 500
    res_disc = client.patch(
        f"/api/v1/fluxos/{flow_id}/disciplinas/{fd1}",
        json={"semestre": None, "tipo": "OPTATIVA"},
    )
    assert res_disc.status_code == 200
    assert repo.updated_disc_payloads == [{"tipo": "OPTATIVA"}]

    # Duplicação usa exatamente 1 batch insert por tabela filha, mapeando IDs novos corretamente
    dup = service.duplicate_flow(coord_id, flow_id, "Fluxo Cópia", "2027.1")
    assert dup.id == new_flow_id
    assert repo.batch_calls[0] == ("fd_batch", 2)
    assert repo.batch_calls[1] == ("areas_batch", [{"fluxo_disciplina_id": str(new_fd1), "area_id": str(area_id)}])
    assert repo.batch_calls[2] == (
        "prereq_batch",
        [{"fluxo_id": str(new_flow_id), "fluxo_disciplina_id": str(new_fd2), "requisito_id": str(new_fd1)}],
    )


# ---------------------------------------------------------------------------
# 4. Atomicidade / Rollback Compensatório nos Repositórios Reais + Resumo 100%
# ---------------------------------------------------------------------------

def test_progresso_repository_falls_back_with_compensating_rollback_when_rpc_missing():
    student_id = uuid4()
    fd_old = uuid4()
    fd_new = uuid4()
    restored_payloads = []

    class FakeTable:
        def __init__(self):
            self._op = ""
            self._payload = None

        def delete(self):
            self._op = "delete"
            return self

        def upsert(self, payload, on_conflict=None):
            self._op = "upsert"
            self._payload = payload
            return self

        def eq(self, *args):
            return self

        def in_(self, *args):
            return self

        def select(self, *args):
            return self

        def execute(self):
            if self._op == "delete":
                return SimpleNamespace(data=[])
            # Se for o upsert novo (fd_new), simula falha; se for o restore (fd_old), grava!
            if any(r["fluxo_disciplina_id"] == str(fd_new) for r in self._payload):
                raise APIError({"code": "23514", "message": "check failure", "details": None, "hint": None})
            restored_payloads.extend(self._payload)
            return SimpleNamespace(data=self._payload)

    class FakeSupabase:
        def rpc(self, name, params):
            class _Rpc:
                def execute(self_inner):
                    raise APIError({"code": "PGRST202", "message": "function not found", "details": None, "hint": None})

            return _Rpc()

        def table(self, name):
            assert name == "progresso_aluno"
            return FakeTable()

    repo = ProgressoRepository(FakeSupabase())  # type: ignore[arg-type]
    prev = [{"aluno_id": str(student_id), "fluxo_disciplina_id": str(fd_old), "status": "CONCLUIDA"}]

    with pytest.raises(HTTPException) as exc:
        repo.apply_progress_changes(
            student_id,
            to_upsert=[(fd_new, "CONCLUIDA")],
            to_delete=[fd_old],
            previous_rows=prev,
        )
    assert exc.value.status_code == 400
    assert len(restored_payloads) == 1
    assert restored_payloads[0]["fluxo_disciplina_id"] == str(fd_old)


def test_perfil_repository_restores_profile_if_auth_delete_fails():
    uid = uuid4()
    curso_id = uuid4()
    restored = []

    class FakePerfisTable:
        def __init__(self):
            self.mode = "select"
            self.payload = None

        def select(self, *args):
            self.mode = "select"
            return self

        def delete(self):
            self.mode = "delete"
            return self

        def upsert(self, payload, on_conflict=None):
            self.mode = "upsert"
            self.payload = payload
            return self

        def eq(self, *args):
            return self

        def limit(self, *args):
            return self

        def execute(self):
            if self.mode == "select":
                return SimpleNamespace(data=[{"id": str(uid), "nome": "Ana", "papel": "ALUNO", "curso_id": str(curso_id)}])
            if self.mode == "upsert":
                restored.append(self.payload)
                return SimpleNamespace(data=[self.payload])
            return SimpleNamespace(data=[])

    class FakeAdmin:
        def delete_user(self, user_id):
            raise RuntimeError("falha de rede no GoTrue")

    fake_db = SimpleNamespace(
        table=lambda name: FakePerfisTable(),
        auth=SimpleNamespace(admin=FakeAdmin()),
    )
    repo = PerfilRepository(fake_db)  # type: ignore[arg-type]
    assert isinstance(repo.cursos, CursoRepository)

    with pytest.raises(RuntimeError):
        repo.deletar_usuario(uid)
    assert len(restored) == 1
    assert restored[0]["id"] == str(uid)


def test_summary_reaches_100_percent_with_optional_elective_pool():
    student_id = uuid4()
    flow_id = uuid4()
    d_ob1, d_ob2, d_opt1, d_opt2, d_opt3 = uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
    fd_ob1, fd_ob2, fd_opt1, fd_opt2, fd_opt3 = uuid4(), uuid4(), uuid4(), uuid4(), uuid4()

    class PoolProgressoRepo:
        def get_profile(self, uid):
            return {"id": str(uid), "papel": "ALUNO", "fluxo_id": str(flow_id)}

        def get_flow(self, fid):
            # Exige apenas 4 créditos de optativas dentre 12 créditos ofertados no catálogo (3 optativas)
            return {"id": str(flow_id), "max_creditos_semestre": 20, "creditos_optativas_minimos": 4}

        def list_flow_disciplines(self, fid):
            return [
                {"id": str(fd_ob1), "fluxo_id": str(flow_id), "disciplina_id": str(d_ob1), "semestre": 1, "tipo": "OBRIGATORIA"},
                {"id": str(fd_ob2), "fluxo_id": str(flow_id), "disciplina_id": str(d_ob2), "semestre": 1, "tipo": "OBRIGATORIA"},
                {"id": str(fd_opt1), "fluxo_id": str(flow_id), "disciplina_id": str(d_opt1), "semestre": 2, "tipo": "OPTATIVA"},
                {"id": str(fd_opt2), "fluxo_id": str(flow_id), "disciplina_id": str(d_opt2), "semestre": 2, "tipo": "OPTATIVA"},
                {"id": str(fd_opt3), "fluxo_id": str(flow_id), "disciplina_id": str(d_opt3), "semestre": 2, "tipo": "OPTATIVA"},
            ]

        def list_disciplines_by_ids(self, dids):
            return [
                {"id": str(d_ob1), "nome": "Obrig 1", "creditos": 4},
                {"id": str(d_ob2), "nome": "Obrig 2", "creditos": 4},
                {"id": str(d_opt1), "nome": "Opt 1", "creditos": 4},
                {"id": str(d_opt2), "nome": "Opt 2", "creditos": 4},
                {"id": str(d_opt3), "nome": "Opt 3", "creditos": 4},
            ]

        def list_prerequisites_by_flow(self, fid):
            return []

        def list_student_progress(self, sid):
            # Concluiu as 2 obrigatórias + 1 optativa (cumprindo 100% dos requisitos de formatura!)
            return [
                {"fluxo_disciplina_id": str(fd_ob1), "status": "CONCLUIDA"},
                {"fluxo_disciplina_id": str(fd_ob2), "status": "CONCLUIDA"},
                {"fluxo_disciplina_id": str(fd_opt1), "status": "CONCLUIDA"},
            ]

    summary = ProgressoService(PoolProgressoRepo()).get_summary(student_id)  # type: ignore[arg-type]
    assert summary.total_disciplinas == 5
    assert summary.disciplinas_exigidas_total == 3
    assert summary.percentual_creditos == 100.0
    assert summary.percentual_disciplinas == 100.0
    assert summary.max_creditos_semestre == 20
