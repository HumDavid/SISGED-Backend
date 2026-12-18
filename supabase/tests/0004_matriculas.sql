-- Teste de integração para uma base local descartável com as migrações 0001 a 0004.
-- Os usuários de teste passam pelo trigger de criação de perfis da 0001.
begin;
set local plpgsql.check_asserts = on;

-- As falhas ocorrem depois de outras escritas da mesma operação.
create function pg_temp.falha_matricula() returns trigger language plpgsql as $$
begin
    raise exception 'Falha de teste' using errcode = 'Z0001';
end;
$$;
create trigger falha_progresso before insert on public.progresso_aluno
    for each row when (current_setting('teste.falha', true) = 'progresso')
    execute function pg_temp.falha_matricula();
create trigger falha_item before insert on public.matricula_itens
    for each row when (current_setting('teste.falha', true) = 'item')
    execute function pg_temp.falha_matricula();

do $$
declare
    curso uuid := gen_random_uuid();
    fluxo uuid := gen_random_uuid();
    aluno uuid := gen_random_uuid();
    novo uuid := gen_random_uuid();
    rascunho uuid := gen_random_uuid();
    periodo uuid := gen_random_uuid();
    outro uuid := gen_random_uuid();
    disc uuid;
    fd uuid;
    fds uuid[] := '{}';
    ofertas uuid[] := '{}';
    oferta uuid;
    horario jsonb;
    antigo uuid;
    mat public.matriculas;
    hoje date := (clock_timestamp() at time zone 'America/Fortaleza')::date;
    fuso text := 'America/Fortaleza';
begin
    insert into cursos(id, nome, codigo) values (curso, 'Teste matrícula', curso::text);
    insert into fluxos(id, curso_id, nome, ingresso, status, max_creditos_semestre)
    values (fluxo, curso, 'Matriz de teste', '2027.1', 'PUBLICADO', 8);
    insert into auth.users(id, email, raw_user_meta_data)
    select id, id::text || '@example.invalid', jsonb_build_object('curso_id', curso, 'fluxo_id', fluxo, 'nome', 'Teste')
    from unnest(array[aluno, novo, rascunho]) as usuarios(id);
    insert into periodos_matricula(id, fluxo_id, semestre_letivo, data_inicio, data_fim)
    values (periodo, fluxo, '2027.1', hoje, hoje), (outro, fluxo, '2027.2', hoje+1, hoje+2);

    for i in 1..4 loop
        insert into disciplinas(curso_id, codigo, nome, creditos)
        values (curso, 'CC' || i, 'Disciplina ' || i, 4) returning id into disc;
        insert into fluxo_disciplinas(fluxo_id, disciplina_id, semestre)
        values (fluxo, disc, 1) returning id into fd;
        fds := array_append(fds, fd);
        horario := jsonb_build_array(jsonb_build_object(
            'dia_semana', (array[0,0,1,2])[i], 'turno', 'MANHA', 'slot_inicio', 0, 'slot_fim', 1));
        select id into oferta from alterar_oferta_atomica(periodo, fd, null, horario, false);
        ofertas := array_append(ofertas, oferta);
    end loop;
    select id into antigo from oferta_horarios where oferta_id = oferta;
    begin
        perform alterar_oferta_atomica(periodo, fd, oferta, horario || horario, false);
        raise exception 'Horários duplicados foram aceitos';
    exception when unique_violation then null;
    end;
    assert exists (select 1 from oferta_horarios where id = antigo), 'Perdeu o horário original';
    begin
        perform alterar_oferta_atomica(periodo, fd, null, horario || horario, false);
        raise exception 'Criou oferta sem horários válidos';
    exception when unique_violation then null;
    end;
    assert (select count(*) from public.ofertas o where o.periodo_id = periodo) = 4;

    select id into oferta from alterar_oferta_atomica(outro, fd, null, horario, false);
    perform alterar_estado_periodo_atomico(periodo, true, fuso);
    begin
        perform desagendar_periodo(periodo, fuso);
        raise exception 'Cancelou período já aberto';
    exception when sqlstate 'PT409' then null;
    end;
    begin
        perform alterar_estado_periodo_atomico(outro, true, fuso);
        raise exception 'Iniciou dois períodos do mesmo fluxo';
    exception when unique_violation then null;
    end;
    begin
        perform alterar_oferta_atomica(periodo, fd, ofertas[4], horario, false);
        raise exception 'Editou oferta após a abertura';
    exception when sqlstate 'PT409' then null;
    end;
    begin
        perform salvar_matricula_atomica(aluno, periodo, 'SALVAR', '{}', array[oferta], fuso);
        raise exception 'Aceitou oferta de outro período';
    exception when sqlstate 'PT409' then null;
    end;
    assert not exists (select 1 from matriculas where aluno_id = aluno), 'Criou rascunho após falha';
    begin
        perform salvar_matricula_atomica(aluno, periodo, 'SALVAR', '{}', ofertas[1:2], fuso);
        raise exception 'Aceitou conflito de horários';
    exception when sqlstate 'PT409' then null;
    end;
    begin
        perform salvar_matricula_atomica(aluno, periodo, 'SALVAR', '{}', ofertas[2:4], fuso);
        raise exception 'Aceitou excesso de créditos';
    exception when sqlstate 'PT409' then null;
    end;

    select * into mat from salvar_matricula_atomica(aluno, periodo, 'SALVAR', '{}', ofertas[1:1], fuso);
    perform set_config('teste.falha', 'item', true);
    begin
        perform salvar_matricula_atomica(aluno, periodo, 'SALVAR', ofertas[1:1], ofertas[3:4], fuso);
        raise exception 'Não houve falha ao substituir a seleção';
    exception when sqlstate 'Z0001' then null;
    end;
    assert (select array_agg(oferta_id) from matricula_itens where matricula_id = mat.id) = ofertas[1:1];
    perform set_config('teste.falha', 'progresso', true);
    begin
        perform salvar_matricula_atomica(aluno, periodo, 'ENVIAR', ofertas[1:1], ofertas[1:1], fuso);
        raise exception 'Não houve falha ao gravar o progresso';
    exception when sqlstate 'Z0001' then null;
    end;
    assert (select status = 'RASCUNHO' and enviada_em is null from matriculas where id = mat.id);
    assert not exists (select 1 from progresso_aluno where aluno_id = aluno);

    perform set_config('teste.falha', '', true);
    perform salvar_matricula_atomica(aluno, periodo, 'ENVIAR', ofertas[1:1], ofertas[1:1], fuso);
    assert (select status = 'CURSANDO' from progresso_aluno where aluno_id = aluno and fluxo_disciplina_id = fds[1]);
    begin
        perform salvar_matricula_atomica(aluno, periodo, 'REMOVER', ofertas[1:1], '{}', fuso);
        raise exception 'Alterou matrícula enviada';
    exception when sqlstate 'PT409' then null;
    end;
    update progresso_aluno set status = 'CONCLUIDA' where aluno_id = aluno;
    perform salvar_matricula_atomica(rascunho, periodo, 'INICIAR', '{}', '{}', fuso);
    perform set_config('teste.falha', 'progresso', true);
    begin
        perform alterar_estado_periodo_atomico(periodo, false, fuso);
        raise exception 'Não houve falha durante a finalização';
    exception when sqlstate 'Z0001' then null;
    end;
    assert (select iniciado and finalizado_em is null from periodos_matricula where id = periodo);
    assert not exists (select 1 from matriculas where aluno_id = novo);
    perform set_config('teste.falha', '', true);
    perform alterar_estado_periodo_atomico(periodo, false, fuso);
    assert (select not iniciado and finalizado_em is not null from periodos_matricula where id = periodo);
    assert (select status = 'CONCLUIDA' from progresso_aluno where aluno_id = aluno);
    assert (select status = 'RASCUNHO' from matriculas where aluno_id = rascunho);
    assert not exists (select 1 from progresso_aluno where aluno_id = rascunho);
    assert (select count(*) from progresso_aluno where aluno_id = novo and status = 'CURSANDO') = 2;
    assert (select count(*) from matricula_itens i join matriculas m on m.id = i.matricula_id
            where m.aluno_id = novo and m.status = 'ENVIADA' and i.oferta_id in (ofertas[1], ofertas[3])) = 2;
    begin
        perform alterar_estado_periodo_atomico(periodo, true, fuso);
        raise exception 'Reabriu período finalizado';
    exception when sqlstate 'PT409' then null;
    end;

    perform alterar_estado_periodo_atomico(outro, true, fuso);
    begin
        perform salvar_matricula_atomica(aluno, outro, 'INICIAR', '{}', '{}', fuso);
        raise exception 'Iniciou matrícula antes da data';
    exception when sqlstate 'PT409' then null;
    end;
    perform desagendar_periodo(outro, fuso);
    assert (select not iniciado and finalizado_em is null from periodos_matricula where id = outro);
    assert not exists (select 1 from matriculas where periodo_id = outro);
end;
$$;
rollback;
