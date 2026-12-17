-- 0004 — Matrícula, ofertas e períodos. Cada chamada RPC corresponde a uma transação.
-- As funções usam os privilégios do backend. O perfil vem da sessão validada pela API.
begin;

create or replace function public.alterar_oferta_atomica(
    p_periodo_id uuid, p_fluxo_disciplina_id uuid, p_oferta_id uuid,
    p_horarios jsonb, p_excluir boolean
) returns setof public.ofertas
language plpgsql security invoker set search_path = public, pg_temp as $$
declare
    v_periodo public.periodos_matricula;
    v_oferta public.ofertas;
begin
    -- Compartilha a ordem de bloqueio com a abertura e a finalização.
    select * into v_periodo from public.periodos_matricula where id = p_periodo_id for update;
    if not found or v_periodo.iniciado or v_periodo.finalizado_em is not null then
        raise exception 'O período não permite alterações nas ofertas.' using errcode = 'PT409';
    end if;

    if p_excluir then
        delete from public.ofertas where id = p_oferta_id and periodo_id = p_periodo_id
        returning * into v_oferta;
        if not found then
            raise exception 'Oferta não encontrada neste período.' using errcode = 'PT404';
        end if;
        return next v_oferta;
        return;
    end if;

    if jsonb_typeof(p_horarios) is distinct from 'array' or jsonb_array_length(p_horarios) = 0 then
        raise exception 'Informe ao menos um horário.' using errcode = 'PT422';
    end if;
    if not exists (
        select 1 from public.fluxo_disciplinas
        where id = p_fluxo_disciplina_id and fluxo_id = v_periodo.fluxo_id
    ) then
        raise exception 'A disciplina não pertence ao fluxo do período.' using errcode = 'PT409';
    end if;

    if p_oferta_id is null then
        insert into public.ofertas(periodo_id, fluxo_disciplina_id)
        values (p_periodo_id, p_fluxo_disciplina_id) returning * into v_oferta;
    else
        select * into v_oferta from public.ofertas
        where id = p_oferta_id and periodo_id = p_periodo_id and fluxo_disciplina_id = p_fluxo_disciplina_id
        for update;
        if not found then
            raise exception 'Oferta não encontrada neste período.' using errcode = 'PT404';
        end if;
        delete from public.oferta_horarios where oferta_id = v_oferta.id;
    end if;

    insert into public.oferta_horarios(oferta_id, dia_semana, turno, slot_inicio, slot_fim)
    select v_oferta.id, h.dia_semana, h.turno, h.slot_inicio, h.slot_fim
    from jsonb_to_recordset(p_horarios) h(dia_semana smallint, turno text, slot_inicio smallint, slot_fim smallint);
    return next v_oferta;
end;
$$;

create or replace function public.salvar_matricula_atomica(
    p_aluno_id uuid, p_periodo_id uuid, p_acao text,
    p_esperadas uuid[], p_ofertas uuid[], p_fuso text
) returns setof public.matriculas
language plpgsql security invoker set search_path = public, pg_temp as $$
declare
    v_periodo public.periodos_matricula;
    v_matricula public.matriculas;
    v_atuais uuid[];
    v_fds uuid[];
    v_creditos integer;
    v_limite integer;
begin
    if p_acao is null or p_acao not in ('INICIAR', 'SALVAR', 'REMOVER', 'ENVIAR')
       or p_esperadas is null or p_ofertas is null or p_fuso is null then
        raise exception 'Parâmetros de matrícula inválidos.' using errcode = 'PT422';
    end if;

    -- Alunos diferentes podem gravar simultaneamente. O encerramento aguarda essas gravações.
    select * into v_periodo from public.periodos_matricula where id = p_periodo_id for share;
    if not found or not v_periodo.iniciado or v_periodo.finalizado_em is not null then
        raise exception 'O período de matrícula não está aberto.' using errcode = 'PT409';
    end if;
    -- Serializa inclusive duas primeiras gravações, quando ainda não há um rascunho.
    perform 1 from public.perfis
    where id = p_aluno_id and papel = 'ALUNO' and fluxo_id = v_periodo.fluxo_id for update;
    if not found then
        raise exception 'O período não pertence ao fluxo do aluno.' using errcode = 'PT403';
    end if;
    select * into v_matricula from public.matriculas
    where aluno_id = p_aluno_id and periodo_id = p_periodo_id for update;
    if (clock_timestamp() at time zone p_fuso)::date not between v_periodo.data_inicio and v_periodo.data_fim then
        raise exception 'O período de matrícula não está aberto.' using errcode = 'PT409';
    end if;
    if v_matricula.id is null then
        if p_acao in ('REMOVER', 'ENVIAR') then
            raise exception 'Matrícula ainda não iniciada.' using errcode = 'PT404';
        end if;
        insert into public.matriculas(aluno_id, periodo_id) values (p_aluno_id, p_periodo_id)
        returning * into v_matricula;
    end if;
    if p_acao = 'INICIAR' then
        return next v_matricula;
        return;
    end if;
    if v_matricula.status <> 'RASCUNHO' then
        raise exception 'Uma matrícula enviada não pode ser alterada.' using errcode = 'PT409';
    end if;

    v_atuais := array(select oferta_id from public.matricula_itens where matricula_id = v_matricula.id order by 1);
    if v_atuais <> array(select unnest(p_esperadas) order by 1) then
        raise exception 'A grade foi alterada em outra operação. Confira a seleção atual.' using errcode = 'PT409';
    end if;

    if p_acao = 'REMOVER' then
        if not (p_ofertas <@ v_atuais) or cardinality(v_atuais) <> cardinality(p_ofertas) + 1
           or cardinality(p_ofertas) <> (select count(distinct id) from unnest(p_ofertas) as ids(id)) then
            raise exception 'Seleção inválida para remoção.' using errcode = 'PT409';
        end if;
        delete from public.matricula_itens where matricula_id = v_matricula.id and not (oferta_id = any(p_ofertas));
        return next v_matricula;
        return;
    end if;
    if cardinality(p_ofertas) = 0 then
        raise exception 'Adicione ao menos uma oferta à matrícula.' using errcode = 'PT422';
    end if;
    if p_acao = 'ENVIAR' and v_atuais <> array(select unnest(p_ofertas) order by 1) then
        raise exception 'A seleção enviada difere do rascunho salvo.' using errcode = 'PT409';
    end if;

    -- Revalida a seleção completa sob os bloqueios. Um ID duplicado ou de outro período
    -- reduz a quantidade de disciplinas distintas e invalida a transação inteira.
    select max_creditos_semestre into strict v_limite from public.fluxos
    where id = v_periodo.fluxo_id for share;
    select array_agg(distinct fd.id), sum(d.creditos) into v_fds, v_creditos
    from public.ofertas o
    join public.fluxo_disciplinas fd on fd.id = o.fluxo_disciplina_id
    join public.disciplinas d on d.id = fd.disciplina_id
    where o.id = any(p_ofertas) and o.periodo_id = p_periodo_id and fd.fluxo_id = v_periodo.fluxo_id
      and d.creditos > 0 and exists (select 1 from public.oferta_horarios h where h.oferta_id = o.id);
    if cardinality(v_fds) is distinct from cardinality(p_ofertas) then
        raise exception 'Há ofertas inválidas ou disciplinas repetidas na matrícula.' using errcode = 'PT409';
    end if;
    if v_creditos > v_limite then
        raise exception 'O limite de créditos do fluxo foi ultrapassado.' using errcode = 'PT409';
    end if;
    perform 1 from public.progresso_aluno where aluno_id = p_aluno_id order by fluxo_disciplina_id for share;
    if exists (
        select 1 from public.progresso_aluno
        where aluno_id = p_aluno_id and fluxo_disciplina_id = any(v_fds) and status = 'CONCLUIDA'
    ) then
        raise exception 'A grade contém uma disciplina já concluída.' using errcode = 'PT409';
    end if;
    if exists (
        select 1 from public.pre_requisitos r
        where r.fluxo_id = v_periodo.fluxo_id and r.fluxo_disciplina_id = any(v_fds)
        and not exists (
            select 1 from public.progresso_aluno p
            where p.aluno_id = p_aluno_id and p.fluxo_disciplina_id = r.requisito_id and p.status = 'CONCLUIDA'
        )
    ) then
        raise exception 'Há pré-requisitos pendentes na matrícula.' using errcode = 'PT409';
    end if;
    if exists (
        select 1 from public.oferta_horarios a join public.oferta_horarios b
          on a.oferta_id < b.oferta_id and a.dia_semana = b.dia_semana and a.turno = b.turno
          and a.slot_inicio <= b.slot_fim and b.slot_inicio <= a.slot_fim
        where a.oferta_id = any(p_ofertas) and b.oferta_id = any(p_ofertas)
    ) then
        raise exception 'Há conflito de horários na matrícula.' using errcode = 'PT409';
    end if;

    if p_acao = 'ENVIAR' then
        update public.matriculas set status = 'ENVIADA', enviada_em = clock_timestamp()
        where id = v_matricula.id returning * into v_matricula;
        insert into public.progresso_aluno(aluno_id, fluxo_disciplina_id, status)
        select p_aluno_id, fd, 'CURSANDO' from unnest(v_fds) as ids(fd)
        on conflict (aluno_id, fluxo_disciplina_id) do nothing;
    else
        delete from public.matricula_itens where matricula_id = v_matricula.id and not (oferta_id = any(p_ofertas));
        insert into public.matricula_itens(matricula_id, oferta_id)
        select v_matricula.id, id from unnest(p_ofertas) as ids(id) where not (id = any(v_atuais));
    end if;
    return next v_matricula;
end;
$$;

create or replace function public.alterar_estado_periodo_atomico(
    p_periodo_id uuid, p_iniciar boolean, p_fuso text
) returns setof public.periodos_matricula
language plpgsql security invoker set search_path = public, pg_temp as $$
declare
    v_periodo public.periodos_matricula;
    v_fluxo public.fluxos;
    v_agora timestamptz;
    v_hoje date;
    v_oferta record;
    v_ofertas uuid[] := '{}';
    v_disciplinas uuid[] := '{}';
    v_creditos integer := 0;
begin
    select * into v_periodo from public.periodos_matricula where id = p_periodo_id for update;
    if not found or v_periodo.finalizado_em is not null or v_periodo.iniciado = p_iniciar then
        raise exception 'O estado do período mudou. Atualize a página.' using errcode = 'PT409';
    end if;
    if p_iniciar is null or p_fuso is null then
        raise exception 'Estado de matrícula inválido.' using errcode = 'PT422';
    end if;
    select * into strict v_fluxo from public.fluxos where id = v_periodo.fluxo_id for share;
    v_agora := clock_timestamp();
    v_hoje := (v_agora at time zone p_fuso)::date;
    if p_iniciar then
        if v_fluxo.status <> 'PUBLICADO' or v_fluxo.eh_modelo_base or v_hoje > v_periodo.data_fim then
            raise exception 'O fluxo ou as datas não permitem iniciar o período.' using errcode = 'PT409';
        end if;
        if not exists (select 1 from public.ofertas where periodo_id = p_periodo_id) or exists (
            select 1 from public.ofertas o join public.fluxo_disciplinas fd on fd.id = o.fluxo_disciplina_id
            where o.periodo_id = p_periodo_id and (
                fd.fluxo_id <> v_fluxo.id or not exists (select 1 from public.oferta_horarios h where h.oferta_id = o.id)
            )
        ) then
            raise exception 'Verifique as ofertas e os horários antes de iniciar o período.' using errcode = 'PT409';
        end if;
        -- O índice parcial da 0002 impede duas aberturas simultâneas no mesmo fluxo.
        update public.periodos_matricula set iniciado = true where id = p_periodo_id returning * into v_periodo;
        return next v_periodo;
        return;
    end if;
    if v_hoje < v_periodo.data_inicio then
        raise exception 'O período ainda não abriu para os alunos.' using errcode = 'PT409';
    end if;

    -- RF14. A grade automática dos ingressantes utiliza somente obrigatórias do primeiro
    -- semestre sem pré-requisitos, no máximo uma turma por disciplina e sem sobreposição.
    for v_oferta in
        select o.id, fd.id as fd_id, d.creditos
        from public.ofertas o
        join public.fluxo_disciplinas fd on fd.id = o.fluxo_disciplina_id
        join public.disciplinas d on d.id = fd.disciplina_id
        where o.periodo_id = p_periodo_id and fd.fluxo_id = v_fluxo.id
          and fd.semestre = 1 and fd.tipo = 'OBRIGATORIA' and d.creditos > 0
          and exists (select 1 from public.oferta_horarios h where h.oferta_id = o.id)
          and not exists (select 1 from public.pre_requisitos r where r.fluxo_disciplina_id = fd.id)
        order by lower(d.nome), o.id
    loop
        continue when v_oferta.fd_id = any(v_disciplinas)
            or v_creditos + v_oferta.creditos > v_fluxo.max_creditos_semestre;
        continue when exists (
            select 1 from public.oferta_horarios a join public.oferta_horarios b
              on a.dia_semana = b.dia_semana and a.turno = b.turno
             and a.slot_inicio <= b.slot_fim and b.slot_inicio <= a.slot_fim
            where a.oferta_id = v_oferta.id and b.oferta_id = any(v_ofertas)
        );
        v_ofertas := array_append(v_ofertas, v_oferta.id);
        v_disciplinas := array_append(v_disciplinas, v_oferta.fd_id);
        v_creditos := v_creditos + v_oferta.creditos;
    end loop;

    if cardinality(v_ofertas) > 0 then
        with novas as (
            insert into public.matriculas(aluno_id, periodo_id, status, enviada_em)
            select p.id, p_periodo_id, 'ENVIADA', v_agora
            from public.perfis p
            where p.papel = 'ALUNO' and p.fluxo_id = v_fluxo.id
              and not exists (select 1 from public.progresso_aluno a where a.aluno_id = p.id)
              and not exists (
                  select 1 from public.matriculas m where m.aluno_id = p.id and m.periodo_id = p_periodo_id
              )
            returning id
        )
        insert into public.matricula_itens(matricula_id, oferta_id)
        select n.id, item from novas n cross join unnest(v_ofertas) as ids(item);
    end if;

    -- Reconciliar também envios anteriores à migração, sem rebaixar disciplinas concluídas.
    insert into public.progresso_aluno(aluno_id, fluxo_disciplina_id, status)
    select m.aluno_id, o.fluxo_disciplina_id, 'CURSANDO'
    from public.matriculas m
    join public.matricula_itens i on i.matricula_id = m.id
    join public.ofertas o on o.id = i.oferta_id and o.periodo_id = m.periodo_id
    join public.fluxo_disciplinas fd on fd.id = o.fluxo_disciplina_id and fd.fluxo_id = v_fluxo.id
    where m.periodo_id = p_periodo_id and m.status = 'ENVIADA'
    on conflict (aluno_id, fluxo_disciplina_id) do nothing;

    update public.periodos_matricula set iniciado = false, finalizado_em = v_agora
    where id = p_periodo_id returning * into v_periodo;
    return next v_periodo;
end;
$$;

-- Uma abertura agendada ocupa o índice de período ativo. A coordenação pode
-- desfazer o agendamento antes da primeira data, sem disparar a matrícula automática.
create or replace function public.desagendar_periodo(p_periodo_id uuid, p_fuso text)
returns setof public.periodos_matricula
language plpgsql security invoker set search_path = public, pg_temp as $$
declare
    v_periodo public.periodos_matricula;
begin
    select * into v_periodo from public.periodos_matricula where id = p_periodo_id for update;
    if not found or not v_periodo.iniciado or v_periodo.finalizado_em is not null
       or p_fuso is null or v_periodo.data_inicio <= (clock_timestamp() at time zone p_fuso)::date
       or exists (select 1 from public.matriculas where periodo_id = p_periodo_id) then
        raise exception 'Somente uma abertura futura sem matrículas pode ser desagendada.' using errcode = 'PT409';
    end if;
    return query update public.periodos_matricula set iniciado = false where id = p_periodo_id returning *;
end;
$$;

revoke all on function public.desagendar_periodo(uuid, text) from public, anon, authenticated;
grant execute on function public.desagendar_periodo(uuid, text) to service_role;
revoke all on function public.alterar_oferta_atomica(uuid, uuid, uuid, jsonb, boolean) from public, anon, authenticated;
revoke all on function public.salvar_matricula_atomica(uuid, uuid, text, uuid[], uuid[], text) from public, anon, authenticated;
revoke all on function public.alterar_estado_periodo_atomico(uuid, boolean, text) from public, anon, authenticated;
grant execute on function public.alterar_oferta_atomica(uuid, uuid, uuid, jsonb, boolean) to service_role;
grant execute on function public.salvar_matricula_atomica(uuid, uuid, text, uuid[], uuid[], text) to service_role;
grant execute on function public.alterar_estado_periodo_atomico(uuid, boolean, text) to service_role;

commit;
