-- Diagnóstico somente de leitura. Não retorna nomes, IDs ou dados pessoais.
-- Espera as 18 tabelas do SISGEDI. Uma pendência exige conferir as migrações aplicadas.
with tabelas(nome) as (
    values ('cursos'), ('perfis'), ('fluxos'), ('disciplinas'), ('fluxo_disciplinas'),
           ('pre_requisitos'), ('areas_interesse'), ('fluxo_disciplina_areas'), ('progresso_aluno'),
           ('prioridades_aluno'), ('foco_aluno'), ('simulacoes'), ('simulacao_itens'),
           ('periodos_matricula'), ('ofertas'), ('oferta_horarios'), ('matriculas'), ('matricula_itens')
), funcoes(assinatura) as (
    values ('atualizar_progresso_lote_atomico(uuid,jsonb,uuid[])'),
           ('duplicar_fluxo_atomico(uuid,uuid,text,text)'),
           ('alterar_oferta_atomica(uuid,uuid,uuid,jsonb,boolean)'),
           ('desagendar_periodo(uuid,text)'),
           ('salvar_matricula_atomica(uuid,uuid,text,uuid[],uuid[],text)'),
           ('alterar_estado_periodo_atomico(uuid,boolean,text)'),
           ('aprovar_primeiro_coordenador(uuid)'),
           ('verificar_api_sisgedi()')
), colunas(tabela, coluna) as (
    values ('fluxos','creditos_optativas_minimos'), ('periodos_matricula','finalizado_em'),
           ('matriculas','criada_em')
), verificacoes(item, ok) as (
    select 'Tabela com RLS · ' || nome, relrowsecurity
    from tabelas left join pg_class on oid = to_regclass('public.' || nome)
    union all
    select 'Permissões da API · ' || nome,
        has_table_privilege('service_role', id, 'SELECT')
        and has_table_privilege('service_role', id, 'INSERT')
        and has_table_privilege('service_role', id, 'UPDATE')
        and has_table_privilege('service_role', id, 'DELETE')
        and not has_table_privilege('anon', id, 'SELECT,INSERT,UPDATE,DELETE')
        and not has_table_privilege('authenticated', id, 'INSERT,UPDATE,DELETE')
        and has_table_privilege('authenticated', id, 'SELECT') = (nome = 'perfis')
    from tabelas cross join lateral (select to_regclass('public.' || nome) as id) as rel
    union all
    select 'Coluna · ' || tabela || '.' || coluna, exists (
        select from information_schema.columns
        where table_schema = 'public' and table_name = tabela and column_name = coluna
    ) from colunas
    union all
    select 'RPC restrita · ' || assinatura,
        has_function_privilege('service_role', id, 'EXECUTE')
        and not has_function_privilege('anon', id, 'EXECUTE')
        and not has_function_privilege('authenticated', id, 'EXECUTE')
    from funcoes cross join lateral (select to_regprocedure('public.' || assinatura) as id) rpc
    union all
    select 'Gatilho ativo · ' || nome, exists (
        select from pg_trigger where tgrelid = to_regclass(tabela)
        and tgname = nome and tgenabled in ('O','A')
    ) from (values ('auth.users','on_auth_user_created'),('public.perfis','trg_validar_vinculo_perfil')) t(tabela,nome)
)
select item, case when ok then 'OK' else 'CONFERIR' end as resultado
from verificacoes order by ok is true, item;
