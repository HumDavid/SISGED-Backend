# Banco de Dados & Migrations (Supabase / PostgreSQL)

Este diretório versiona o schema completo do **Sisgedi**, incluindo tabelas, constraints, índices, trigger `handle_new_user`, políticas RLS e dados iniciais de desenvolvimento.

## Ordem de aplicação

1. `migrations/0001_initial_schema.sql` — Schema base com as 18 tabelas, FKs, índices, trigger `on_auth_user_created` (`handle_new_user`) e RLS.
2. `migrations/0002_etapa0_evolucoes.sql` — Evoluções estruturais (compatíveis com bases já existentes):
   - `fluxos.creditos_optativas_minimos` (critério de conclusão de optativas para o motor de recomendação).
   - `periodos_matricula.finalizado_em` (distingue período encerrado de período ainda não iniciado).
   - Índice parcial garantindo no máximo 1 período aberto por fluxo.
3. `migrations/0003_transactional_rpcs.sql` — Funções RPC transacionais (`atualizar_progresso_lote_atomico` e `duplicar_fluxo_atomico`) para mutações multi-tabela atômicas (ACID) via `service_role`.
4. [`migrations/0004_matriculas_atomicas.sql`](migrations/0004_matriculas_atomicas.sql) — A API de matrícula depende das funções desta migração. Aplique o arquivo inteiro antes de atualizar o backend.
5. `seed.sql` *(opcional, apenas desenvolvimento)* — Popula o curso `Ciência da Computação (CC-UECE)`, áreas de interesse, fluxo `2023.1` publicado, 13 disciplinas (obrigatórias + optativas) e pré-requisitos.

## Como aplicar no Supabase

- **Via Painel do Supabase:** abra *SQL Editor* e execute `0001_initial_schema.sql`, `0002_etapa0_evolucoes.sql`, `0003_transactional_rpcs.sql` e `0004_matriculas_atomicas.sql` (e opcionalmente `seed.sql`).
- **Via Supabase CLI:** `supabase db push` (para bases linkadas) ou `supabase db reset` (em ambiente local).

## Matrículas e períodos

As funções da migração 0004 são chamadas pelo backend com a chave de serviço. A API valida o papel e o curso do usuário. O banco volta a verificar o estado do período sob bloqueio. A configuração `APP_TIMEZONE` da API também define o fuso usado pelas funções, com padrão `America/Fortaleza`. As datas inicial e final estão incluídas.

- Uma abertura futura fica agendada e reserva o único período ativo do fluxo. A coordenação pode cancelar o agendamento antes da data inicial se ainda não houver matrículas. A operação preserva as ofertas.
- O fim do prazo bloqueia a seleção de ofertas. A finalização pela coordenação sincroniza o progresso e matricula automaticamente os ingressantes sem progresso e sem matrícula. O encerramento é definitivo.
- Os endpoints de envio e aplicação da recomendação aceitam o corpo opcional `{"ofertas_esperadas": [...]}` com os IDs das ofertas do rascunho exibido. Uma seleção divergente recebe HTTP 409. A interface recarrega a grade para nova conferência.
- Todas as alterações de uma mesma operação são confirmadas juntas. Não há gravação alternativa se uma função estiver ausente. A migração não reprocessa períodos já finalizados.

### Verificação local

Em uma base descartável com as migrações aplicadas e o esquema de autenticação, execute [`tests/0004_matriculas.sql`](tests/0004_matriculas.sql) com um usuário de teste que possa criar gatilhos. O roteiro injeta falhas de gravação e verifica horários, rascunhos, envio, encerramento e cancelamento de agendamento. Ele encerra a transação com `rollback`.
