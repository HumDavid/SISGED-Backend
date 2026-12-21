# SISGED-Backend (FastAPI + Supabase)

API REST do **Sisgedi — Sistema de Gerenciamento de Disciplinas (UECE)**.

## Setup local

### 1. Instalar `uv` e dependências

```bash
pip install uv
uv sync
```

### 2. Configurar variáveis de ambiente

Copie `.env.example` para `.env` e preencha `SUPABASE_URL` e `SUPABASE_KEY` (**service_role**):

```bash
cp .env.example .env
```

### 3. Aplicar migrations no Supabase

A API requer as migrações de `0001` a `0005`. Consulte a [ordem das migrações e a verificação de bases existentes](supabase/README.md). Se a base já recebeu a `0004`, aplique a [migração 0005](supabase/migrations/0005_integridade_e_acesso.sql) antes de atualizar a API. O cadastro de coordenador usa a nova função de aprovação.

### 4. Subir a API em desenvolvimento

```bash
uv run fastapi dev app/main.py
```

### 5. Rodar testes automatizados

```bash
uv run pytest
```

## Cadastro de cursos (administração)

Cursos novos **não** são mais criados no cadastro público nem por coordenadores. Só a administração cria, pelo `/docs`:

1. Defina `ADMIN_API_KEY` no `.env` do servidor (mínimo 32 caracteres; gere com `python -c "import secrets; print(secrets.token_urlsafe(32))"`). Sem a chave, as rotas respondem 503.
2. Abra `/docs`, clique em **Authorize**, cole a chave no campo **AdminKey** (cabeçalho `X-Admin-Key`).
3. Use `POST /api/v1/admin/cursos`. Informe também `coordenador` para criar, de forma atômica, a conta do primeiro coordenador já aprovada. Sem `coordenador`, o primeiro coordenador que se cadastrar no curso é aprovado automaticamente.
4. `DELETE /api/v1/admin/cursos/{id}` remove um curso sem vínculos criado por engano.

Depois, alunos e coordenadores escolhem o curso na tela de cadastro. Os demais coordenadores do curso ficam pendentes até a aprovação por um coordenador do curso.
