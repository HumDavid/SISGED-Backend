from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.core.config import settings
from app.modules.admin.router import get_admin_service, get_cursos_service
from app.modules.admin.service import AdminService
from app.main import app
from app.modules.courses.schemas import CursoOut
from app.modules.perfis.schemas import PerfilResponse

KEY = "k" * 40
URL = "/api/v1/admin/cursos"
BODY = {"nome": "Física", "codigo": "fis"}


@pytest.fixture
def chave(monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_API_KEY", KEY)


def _curso(codigo="FIS"):
    return CursoOut(id=uuid4(), nome="Física", codigo=codigo, criado_em=datetime.now(timezone.utc))


class FakeCursos:
    def __init__(self):
        self.criados, self.removidos = [], []
        self.curso = _curso()

    def cadastrar_curso(self, nome, codigo):
        self.criados.append((nome, codigo))
        return self.curso

    def listar_cursos(self, id=None, nome=None):
        return self.curso

    def deletar_curso(self, id):
        self.removidos.append(id)


class FakePerfis:
    def __init__(self, cursos):
        self.cursos, self.chamadas = cursos, []

    def criar_perfil_coordenador(self, email, senha, nome, curso_id=None, novo_curso=None):
        self.chamadas.append((email, nome, novo_curso))
        now = datetime.now(timezone.utc)
        return PerfilResponse(
            id=uuid4(), email=email, nome=nome, papel="COORDENADOR", curso_id=self.cursos.curso.id,
            aprovado=True, criado_em=now, atualizado_em=now,
        )


def _instalar_fakes():
    cursos = FakeCursos()
    perfis = FakePerfis(cursos)
    app.dependency_overrides[get_cursos_service] = lambda: cursos
    app.dependency_overrides[get_admin_service] = lambda: AdminService(cursos, perfis)
    return cursos, perfis


def test_admin_desativado_sem_chave_configurada(client, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_API_KEY", "")
    assert client.post(URL, json=BODY, headers={"X-Admin-Key": KEY}).status_code == 503


def test_admin_rejeita_chave_fraca_configurada(client, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_API_KEY", "curta")
    assert client.post(URL, json=BODY, headers={"X-Admin-Key": "curta"}).status_code == 503


@pytest.mark.usefixtures("chave")
def test_admin_exige_chave_correta(client):
    _instalar_fakes()
    assert client.post(URL, json=BODY).status_code == 403
    assert client.post(URL, json=BODY, headers={"X-Admin-Key": "errada"}).status_code == 403
    # Um JWT de usuário comum não abre as rotas administrativas.
    assert client.post(URL, json=BODY, headers={"Authorization": "Bearer qualquer"}).status_code == 403


@pytest.mark.usefixtures("chave")
def test_admin_cria_curso_sem_coordenador(client):
    cursos, perfis = _instalar_fakes()
    res = client.post(URL, json=BODY, headers={"X-Admin-Key": KEY})
    assert res.status_code == 201
    assert res.json()["coordenador"] is None
    assert cursos.criados == [("Física", "fis")]
    assert perfis.chamadas == []
    assert res.headers["cache-control"] == "no-store"


@pytest.mark.usefixtures("chave")
def test_admin_cria_curso_com_primeiro_coordenador(client):
    cursos, perfis = _instalar_fakes()
    body = {**BODY, "coordenador": {"nome": "Maria Silva", "email": "maria@uece.br", "senha": "senha-forte-1"}}
    res = client.post(URL, json=body, headers={"X-Admin-Key": KEY})
    assert res.status_code == 201
    assert res.json()["coordenador"]["aprovado"] is True
    assert cursos.criados == []  # quem cria o curso é o cadastro atômico do coordenador
    email, nome, novo = perfis.chamadas[0]
    assert (email, nome, novo.nome, novo.codigo) == ("maria@uece.br", "Maria Silva", "Física", "fis")


@pytest.mark.usefixtures("chave")
def test_admin_valida_corpo_e_nao_ecoa_senha(client):
    _instalar_fakes()
    res = client.post(URL, json={"nome": "Fí", "codigo": "x", "coordenador": {"nome": "M", "email": "x", "senha": "123"}},
                      headers={"X-Admin-Key": KEY})
    assert res.status_code == 422
    assert "123" not in res.text


@pytest.mark.usefixtures("chave")
def test_admin_exclui_curso(client):
    cursos, _ = _instalar_fakes()
    cid = uuid4()
    assert client.delete(f"{URL}/{cid}").status_code == 403
    assert client.delete(f"{URL}/{cid}", headers={"X-Admin-Key": KEY}).status_code == 204
    assert cursos.removidos == [cid]


def test_docs_expoem_esquema_admin_key_e_rota_publica_de_curso_foi_removida():
    schema = app.openapi()
    assert schema["components"]["securitySchemes"]["AdminKey"]["name"] == "X-Admin-Key"
    assert "post" in schema["paths"]["/api/v1/admin/cursos"]
    assert "post" not in schema["paths"]["/api/v1/cursos"]
    props = schema["components"]["schemas"]["CriarPerfilCoordenadorRequest"]["properties"]
    assert "novo_curso" not in props
