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

Veja as instruções em [`supabase/README.md`](supabase/README.md) para executar `supabase/migrations/0001_initial_schema.sql`, `0002_etapa0_evolucoes.sql` e (opcionalmente) `supabase/seed.sql`.

### 4. Subir a API em desenvolvimento

```bash
uv run fastapi dev app/main.py
```

### 5. Rodar testes automatizados

```bash
uv run pytest
```
