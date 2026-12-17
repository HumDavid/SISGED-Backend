# Banco de Dados & Migrations (Supabase / PostgreSQL)

Este diretório versiona o schema completo do **Sisgedi**, incluindo tabelas, constraints, índices, trigger `handle_new_user`, políticas RLS e dados iniciais de desenvolvimento.

## Ordem de aplicação

1. `migrations/0001_initial_schema.sql` — Schema base com as 18 tabelas, FKs, índices, trigger `on_auth_user_created` (`handle_new_user`) e RLS.
2. `migrations/0002_etapa0_evolucoes.sql` — Evoluções estruturais (compatíveis com bases já existentes):
   - `fluxos.creditos_optativas_minimos` (critério de conclusão de optativas para o motor de recomendação).
   - `periodos_matricula.finalizado_em` (distingue período encerrado de período ainda não iniciado).
   - Índice parcial garantindo no máximo 1 período aberto por fluxo.
3. `migrations/0003_transactional_rpcs.sql` — Funções RPC transacionais (`atualizar_progresso_lote_atomico` e `duplicar_fluxo_atomico`) para mutações multi-tabela atômicas (ACID) via `service_role`.
4. `seed.sql` *(opcional, apenas desenvolvimento)* — Popula o curso `Ciência da Computação (CC-UECE)`, áreas de interesse, fluxo `2023.1` publicado, 13 disciplinas (obrigatórias + optativas) e pré-requisitos.

## Como aplicar no Supabase

- **Via Painel do Supabase:** abra *SQL Editor* e execute `0001_initial_schema.sql`, `0002_etapa0_evolucoes.sql` e `0003_transactional_rpcs.sql` (e opcionalmente `seed.sql`).
- **Via Supabase CLI:** `supabase db push` (para bases linkadas) ou `supabase db reset` (em ambiente local).
