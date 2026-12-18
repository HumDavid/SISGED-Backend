-- Banco local descartável. Requer as cinco migrações e o esquema de Auth.
begin;
set local plpgsql.check_asserts = on;

do $$
declare
    curso uuid := gen_random_uuid();
    outro uuid := gen_random_uuid();
    fluxo uuid := gen_random_uuid();
    modelo uuid := gen_random_uuid();
    rascunho uuid := gen_random_uuid();
    aluno uuid := gen_random_uuid();
    coordenador uuid := gen_random_uuid();
    segundo uuid := gen_random_uuid();
    tentativa record;
begin
    insert into public.cursos(id,nome,codigo)
    values (curso,'Curso de teste',curso::text), (outro,'Outro curso',outro::text);
    insert into public.fluxos(id,curso_id,nome,ingresso,status,eh_modelo_base)
    values (fluxo,curso,'Publicado','2026.2','PUBLICADO',false),
           (modelo,curso,'Modelo','2026.2','PUBLICADO',true),
           (rascunho,curso,'Rascunho','2026.2','RASCUNHO',false);
    for tentativa in select * from (values (outro,fluxo), (curso,modelo), (curso,rascunho)) v(cid,fid) loop
        begin
            insert into auth.users(id,email,raw_user_meta_data)
            values (aluno,'teste@example.invalid',jsonb_build_object('curso_id',tentativa.cid,'fluxo_id',tentativa.fid));
            raise exception 'Vínculo inválido aceito';
        exception when check_violation then
            assert not exists (select from auth.users where id = aluno);
        end;
    end loop;

    insert into auth.users(id,email,raw_user_meta_data)
    values (aluno,'teste@example.invalid',jsonb_build_object('curso_id',curso,'fluxo_id',fluxo));
    insert into auth.users(id,email,raw_user_meta_data)
    select uid, uid::text || '@example.invalid',
           jsonb_build_object('papel','COORDENADOR','curso_id',curso,'aprovado',true)
    from unnest(array[coordenador,segundo]) u(uid);
    assert not exists (select from public.perfis where curso_id = curso and papel = 'COORDENADOR' and aprovado);

    perform set_config('request.jwt.claim.sub', aluno::text, true);
    perform set_config('teste.primeiro', coordenador::text, true);
    perform set_config('teste.segundo', segundo::text, true);
    assert not has_table_privilege('anon','public.perfis','SELECT');
    assert not has_table_privilege('authenticated','public.perfis','UPDATE');
    assert not has_table_privilege('authenticated','public.progresso_aluno','SELECT');
    assert not has_function_privilege('authenticated','public.aprovar_primeiro_coordenador(uuid)','EXECUTE');
end;
$$;

set local role authenticated;
do $$
begin
    assert (select count(*) = 1 and bool_and(id = auth.uid()) from public.perfis);
end;
$$;
reset role;

set local role service_role;
do $$
begin
    assert (select aprovado from public.aprovar_primeiro_coordenador(current_setting('teste.primeiro')::uuid));
    assert not (select aprovado from public.aprovar_primeiro_coordenador(current_setting('teste.segundo')::uuid));
    assert not exists (select from public.aprovar_primeiro_coordenador(current_setting('request.jwt.claim.sub')::uuid));
end;
$$;
reset role;

delete from auth.users where id = current_setting('teste.segundo')::uuid;
do $$
begin
    assert not exists (select from public.perfis where id = current_setting('teste.segundo')::uuid);
end;
$$;
rollback;
