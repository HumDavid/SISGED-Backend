-- As instalações que desativam a exposição automática da Data API não
-- concedem CRUD a service_role ao criar as tabelas. Não alterar os defaults
-- do projeto nem conceder acesso a tabelas de outras aplicações.
begin;
grant usage on schema public to service_role, authenticated;
grant select, insert, update, delete on table
    public.cursos, public.perfis, public.fluxos, public.disciplinas,
    public.fluxo_disciplinas, public.pre_requisitos, public.areas_interesse,
    public.fluxo_disciplina_areas, public.progresso_aluno, public.prioridades_aluno,
    public.foco_aluno, public.simulacoes, public.simulacao_itens,
    public.periodos_matricula, public.ofertas, public.oferta_horarios,
    public.matriculas, public.matricula_itens
to service_role;

-- Usada pelo /ready. Falha se faltar a leitura das colunas das migrações
-- anteriores ou a permissão de execução de uma das RPCs de negócio.
create or replace function public.verificar_api_sisgedi()
returns boolean language sql stable security invoker
set search_path = pg_catalog, pg_temp as $$
    select not exists (
        select from (values
            ('public.atualizar_progresso_lote_atomico(uuid,jsonb,uuid[])'),
            ('public.duplicar_fluxo_atomico(uuid,uuid,text,text)'),
            ('public.alterar_oferta_atomica(uuid,uuid,uuid,jsonb,boolean)'),
            ('public.desagendar_periodo(uuid,text)'),
            ('public.salvar_matricula_atomica(uuid,uuid,text,uuid[],uuid[],text)'),
            ('public.alterar_estado_periodo_atomico(uuid,boolean,text)'),
            ('public.aprovar_primeiro_coordenador(uuid)')
        ) rpc(assinatura)
        where has_function_privilege(to_regprocedure(assinatura), 'EXECUTE') is not true
    ) and not exists (
        select from (values
            ('public.fluxos', 'creditos_optativas_minimos'),
            ('public.periodos_matricula', 'finalizado_em'),
            ('public.matriculas', 'criada_em')
        ) col(tabela, coluna)
        where has_column_privilege(to_regclass(tabela), coluna, 'SELECT') is not true
    );
$$;
revoke all on function public.verificar_api_sisgedi() from public, anon, authenticated;
grant execute on function public.verificar_api_sisgedi() to service_role;
notify pgrst, 'reload schema';
commit;
