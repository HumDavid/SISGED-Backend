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
5. [`migrations/0005_integridade_e_acesso.sql`](migrations/0005_integridade_e_acesso.sql) valida novos vínculos de alunos, controla a aprovação do primeiro coordenador por curso, restringe acessos e trata diferenças de bases anteriores.
6. `seed.sql` pode popular o curso de demonstração em desenvolvimento.

## Como atualizar uma base existente

O arquivo `sql do projeto.txt` é uma exportação para consulta. A ordem de criação das tabelas e os nomes repetidos de restrições em `pre_requisitos` impedem seu uso como migração. O arquivo também omite informações sobre os índices, as políticas de acesso e as funções instaladas.

1. Execute [`verificar_estrutura.sql`](verificar_estrutura.sql) no SQL Editor para conferir as tabelas, a segurança por linha (RLS), as colunas relevantes, as funções e os gatilhos. A consulta é somente de leitura. Compare os itens marcados como `CONFERIR` com o histórico de migrações do ambiente.
2. Em uma cópia de teste, confira o histórico dos períodos encerrados, os mínimos de créditos e possíveis matrículas duplicadas. Salve um backup antes de atualizar a base em uso.
3. Aplique as migrações pendentes em ordem numérica, uma vez cada. O SQL Editor aceita os arquivos completos. Se usar o Supabase CLI, confira o histórico vinculado antes de executar `supabase db push`.
4. Repita o diagnóstico. Em uma instalação completa, as 30 verificações retornam `OK`. Elas cobrem os itens acima e não substituem os testes de negócio.

| Diferença na exportação | Tratamento |
|---|---|
| `fluxos.creditos_optativos_minimos` | A 0002 cria `creditos_optativas_minimos`, usado na API. A 0005 copia o valor original quando o destino está zerado. Se os dois valores forem diferentes e ambos forem maiores que zero, a migração é interrompida. A coluna antiga permanece para conferência e deixa de ser atualizada pela aplicação. |
| `fluxo_disciplinas.ordem` | A coluna adicional é preservada. A aplicação organiza o grafo por semestre, tipo e nome. |
| Falta de `periodos_matricula.finalizado_em` | A 0002 adiciona a coluna. Períodos encerrados antes dessa versão precisam de conferência, pois a exportação não informa a data de encerramento. |
| Falta de `matriculas.criada_em` | A 0005 adiciona a coluna e usa o horário do banco para novas matrículas. Datas históricas desconhecidas permanecem nulas. |

A 0005 garante uma matrícula por aluno e período. Duplicidades existentes interrompem a operação sem remover registros. A exclusão de uma conta no Auth remove o perfil vinculado na mesma transação. A conta `authenticated` pode consultar o próprio perfil. Os demais acessos da aplicação passam pela API com a chave de serviço, exclusiva do servidor. Integrações antigas com acesso direto às tabelas devem ser revisadas antes da atualização.

## Matrículas e períodos## Matrículas e períodos

As funções da migração 0004 são chamadas pelo backend com a chave de serviço. A API valida o papel e o curso do usuário. O banco volta a verificar o estado do período sob bloqueio. A configuração `APP_TIMEZONE` da API também define o fuso usado pelas funções, com padrão `America/Fortaleza`. As datas inicial e final estão incluídas.

- Uma abertura futura fica agendada e reserva o único período ativo do fluxo. A coordenação pode cancelar o agendamento antes da data inicial se ainda não houver matrículas. A operação preserva as ofertas.
- O fim do prazo bloqueia a seleção de ofertas. A finalização pela coordenação sincroniza o progresso e matricula automaticamente os ingressantes sem progresso e sem matrícula. O encerramento é definitivo.
- Os endpoints de envio e aplicação da recomendação aceitam o corpo opcional `{"ofertas_esperadas": [...]}` com os IDs das ofertas do rascunho exibido. Uma seleção divergente recebe HTTP 409. A interface recarrega a grade para nova conferência.
- Todas as alterações de uma mesma operação são confirmadas juntas. Não há gravação alternativa se uma função estiver ausente. A migração não reprocessa períodos já finalizados.

### Verificação local

Em uma base descartável com as migrações aplicadas e o esquema de autenticação, execute [`tests/0004_matriculas.sql`](tests/0004_matriculas.sql) com um usuário de teste que possa criar gatilhos. O roteiro injeta falhas de gravação e verifica horários, rascunhos, envio, encerramento e cancelamento de agendamento. Ele encerra a transação com `rollback`.

Execute também [`tests/0005_integridade_e_acesso.sql`](tests/0005_integridade_e_acesso.sql) na base local descartável. Ele verifica os vínculos de curso e fluxo, as permissões de consulta, a aprovação da coordenação e a exclusão vinculada ao Auth. Os registros do teste são revertidos ao final.
