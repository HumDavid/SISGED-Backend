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

Siga a [ordem das migrações](supabase/README.md). A versão atual da API requer as migrações de `0001` a `0004`. Em uma base já atualizada até `0003`, aplique somente [0004_matriculas_atomicas.sql](supabase/migrations/0004_matriculas_atomicas.sql) antes de publicar esta versão do backend.

### 4. Subir a API em desenvolvimento

```bash
uv run fastapi dev app/main.py
```

### 5. Rodar testes automatizados

```bash
uv run pytest
```
