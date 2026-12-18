-- ============================================================================
-- SISGEDI — Migration 0003: Funções RPC Transacionais (Atomicidade ACID)
-- Garante execução em transação única no PostgreSQL para mutações multi-etapa
-- chamadas via PostgREST (`supabase.rpc(...)`).
-- ============================================================================

-- 1. Atualização atômica de progresso do aluno (DELETE + UPSERT na mesma transação)
create or replace function public.atualizar_progresso_lote_atomico(
    p_aluno_id uuid,
    p_upserts jsonb default '[]'::jsonb,
    p_deletes uuid[] default '{}'::uuid[]
)
returns setof public.progresso_aluno
language plpgsql
security definer
set search_path = public
as $$
begin
    if coalesce(array_length(p_deletes, 1), 0) > 0 then
        delete from public.progresso_aluno
        where aluno_id = p_aluno_id
          and fluxo_disciplina_id = any(p_deletes);
    end if;

    if jsonb_typeof(p_upserts) = 'array' and jsonb_array_length(p_upserts) > 0 then
        insert into public.progresso_aluno (aluno_id, fluxo_disciplina_id, status, atualizado_em)
        select
            p_aluno_id,
            (item->>'fluxo_disciplina_id')::uuid,
            item->>'status',
            now()
        from jsonb_array_elements(p_upserts) as item
        on conflict (aluno_id, fluxo_disciplina_id)
        do update set
            status = excluded.status,
            atualizado_em = now();
    end if;

    return query
        select *
        from public.progresso_aluno
        where aluno_id = p_aluno_id;
end;
$$;

-- 2. Duplicação profunda e atômica de fluxo curricular (fluxo + disciplinas + áreas + pré-requisitos)
create or replace function public.duplicar_fluxo_atomico(
    p_fluxo_origem_id uuid,
    p_criado_por_id uuid,
    p_nome text,
    p_ingresso text
)
returns public.fluxos
language plpgsql
security definer
set search_path = public
as $$
declare
    v_origem public.fluxos;
    v_novo public.fluxos;
begin
    select * into v_origem
    from public.fluxos
    where id = p_fluxo_origem_id;

    if not found then
        raise exception 'Fluxo curricular de origem não encontrado' using errcode = 'P0002';
    end if;

    insert into public.fluxos (
        curso_id,
        criado_por_id,
        fluxo_origem_id,
        nome,
        ingresso,
        status,
        eh_modelo_base,
        max_creditos_semestre,
        creditos_optativas_minimos
    )
    values (
        v_origem.curso_id,
        p_criado_por_id,
        p_fluxo_origem_id,
        p_nome,
        p_ingresso,
        'RASCUNHO',
        false,
        v_origem.max_creditos_semestre,
        coalesce(v_origem.creditos_optativas_minimos, 0)
    )
    returning * into v_novo;

    insert into public.fluxo_disciplinas (fluxo_id, disciplina_id, semestre, tipo)
    select v_novo.id, fd.disciplina_id, fd.semestre, fd.tipo
    from public.fluxo_disciplinas fd
    where fd.fluxo_id = p_fluxo_origem_id;

    insert into public.fluxo_disciplina_areas (fluxo_disciplina_id, area_id)
    select fd_novo.id, fda.area_id
    from public.fluxo_disciplina_areas fda
    join public.fluxo_disciplinas fd_orig on fd_orig.id = fda.fluxo_disciplina_id
    join public.fluxo_disciplinas fd_novo
      on fd_novo.fluxo_id = v_novo.id
     and fd_novo.disciplina_id = fd_orig.disciplina_id
    where fd_orig.fluxo_id = p_fluxo_origem_id;

    insert into public.pre_requisitos (fluxo_id, fluxo_disciplina_id, requisito_id)
    select v_novo.id, fd_alvo_novo.id, fd_req_novo.id
    from public.pre_requisitos pr
    join public.fluxo_disciplinas fd_alvo_orig on fd_alvo_orig.id = pr.fluxo_disciplina_id
    join public.fluxo_disciplinas fd_req_orig on fd_req_orig.id = pr.requisito_id
    join public.fluxo_disciplinas fd_alvo_novo
      on fd_alvo_novo.fluxo_id = v_novo.id
     and fd_alvo_novo.disciplina_id = fd_alvo_orig.disciplina_id
    join public.fluxo_disciplinas fd_req_novo
      on fd_req_novo.fluxo_id = v_novo.id
     and fd_req_novo.disciplina_id = fd_req_orig.disciplina_id
    where pr.fluxo_id = p_fluxo_origem_id;

    return v_novo;
end;
$$;

-- Restringe execução das funções SECURITY DEFINER apenas ao service_role (backend)
revoke all on function public.atualizar_progresso_lote_atomico(uuid, jsonb, uuid[]) from public, anon, authenticated;
grant execute on function public.atualizar_progresso_lote_atomico(uuid, jsonb, uuid[]) to service_role;

revoke all on function public.duplicar_fluxo_atomico(uuid, uuid, text, text) from public, anon, authenticated;
grant execute on function public.duplicar_fluxo_atomico(uuid, uuid, text, text) to service_role;
