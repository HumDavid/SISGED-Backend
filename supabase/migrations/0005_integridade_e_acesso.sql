-- Requer 0001 a 0004. A migração inteira é revertida se encontrar dados conflitantes.
begin;

-- Algumas instalações anteriores usam "optativos". A 0002 criou a coluna da API com zero.
-- Mantém a coluna original para conferência. Aplique esta importação uma única vez.
do $$
begin
    if exists (select from information_schema.columns where table_schema = 'public'
               and table_name = 'fluxos' and column_name = 'creditos_optativos_minimos') then
        if exists (select from public.fluxos where creditos_optativas_minimos <> 0
                   and creditos_optativos_minimos <> 0
                   and creditos_optativas_minimos <> creditos_optativos_minimos) then
            raise exception 'Confira os dois mínimos de créditos optativos por fluxo antes de migrar.';
        end if;
        update public.fluxos set creditos_optativas_minimos = creditos_optativos_minimos
        where creditos_optativas_minimos = 0 and creditos_optativos_minimos <> 0;
    end if;
end;
$$;

-- Registros históricos sem data continuam com data desconhecida.
alter table public.matriculas add column if not exists criada_em timestamptz;
alter table public.matriculas alter column criada_em set default now();

-- A 0001 usa CREATE TABLE IF NOT EXISTS. Confere também as garantias em tabelas preexistentes.
do $$
declare
    fk record;
begin
    if not exists (
        select from pg_index where indrelid = 'public.matriculas'::regclass
          and indisunique and indisvalid and indpred is null and indnkeyatts = 2
          and pg_get_indexdef(indexrelid, 1, true) in ('aluno_id', 'periodo_id')
          and pg_get_indexdef(indexrelid, 2, true) in ('aluno_id', 'periodo_id')
          and indkey[0] <> indkey[1]
    ) then
        alter table public.matriculas add constraint matriculas_aluno_periodo_key unique (aluno_id, periodo_id);
    end if;

    select conname, confdeltype into fk from pg_constraint
    where conrelid = 'public.perfis'::regclass and confrelid = 'auth.users'::regclass
      and contype = 'f' and conkey = array[(select attnum from pg_attribute
          where attrelid = 'public.perfis'::regclass and attname = 'id')];
    if fk.confdeltype is distinct from 'c' then
        if fk.conname is not null then
            execute format('alter table public.perfis drop constraint %I', fk.conname);
        end if;
        alter table public.perfis add constraint perfis_id_fkey
            foreign key (id) references auth.users(id) on delete cascade;
    end if;
end;
$$;

-- Valida inclusive cadastros recebidos pelo trigger de auth.users.
create or replace function public.validar_vinculo_perfil()
returns trigger language plpgsql security invoker set search_path = pg_catalog, pg_temp as $$
begin
    if tg_op = 'UPDATE' and (old.papel, old.curso_id, old.fluxo_id)
            is not distinct from (new.papel, new.curso_id, new.fluxo_id) then
        return new;
    end if;
    if new.papel = 'ALUNO' then
        perform 1 from public.fluxos where id = new.fluxo_id and curso_id = new.curso_id
            and status = 'PUBLICADO' and not eh_modelo_base for share;
        if not found then
            raise exception 'Selecione um fluxo publicado do curso do aluno.' using errcode = '23514';
        end if;
    elsif new.fluxo_id is not null then
        raise exception 'Coordenador não pode ter fluxo de aluno.' using errcode = '23514';
    end if;
    return new;
end;
$$;

drop trigger if exists trg_validar_vinculo_perfil on public.perfis;
create trigger trg_validar_vinculo_perfil before insert or update of papel, curso_id, fluxo_id
    on public.perfis for each row execute function public.validar_vinculo_perfil();

-- Serializa a decisão por curso. Cadastros concorrentes adicionais ficam pendentes.
create or replace function public.aprovar_primeiro_coordenador(p_perfil_id uuid)
returns setof public.perfis language plpgsql security invoker set search_path = pg_catalog, pg_temp as $$
declare
    v_curso uuid;
begin
    select c.id into v_curso from public.cursos c join public.perfis p on p.curso_id = c.id
    where p.id = p_perfil_id and p.papel = 'COORDENADOR' for no key update of c;
    if not found then
        return;
    end if;
    update public.perfis set aprovado = true
    where id = p_perfil_id and curso_id = v_curso and papel = 'COORDENADOR'
      and not exists (select from public.perfis where curso_id = v_curso and papel = 'COORDENADOR' and aprovado);
    return query select * from public.perfis
        where id = p_perfil_id and curso_id = v_curso and papel = 'COORDENADOR';
end;
$$;

-- A API faz as operações de negócio com service_role. O navegador só pode consultar o próprio perfil.
revoke all on function public.aprovar_primeiro_coordenador(uuid), public.validar_vinculo_perfil(),
    public.handle_new_user(), public.set_atualizado_em() from public, anon, authenticated;
grant execute on function public.aprovar_primeiro_coordenador(uuid) to service_role;
alter function public.handle_new_user() set search_path = pg_catalog, pg_temp;
revoke all on table public.cursos, public.perfis, public.fluxos, public.disciplinas,
    public.fluxo_disciplinas, public.pre_requisitos, public.areas_interesse, public.fluxo_disciplina_areas,
    public.progresso_aluno, public.prioridades_aluno, public.foco_aluno, public.simulacoes,
    public.simulacao_itens, public.periodos_matricula, public.ofertas, public.oferta_horarios,
    public.matriculas, public.matricula_itens from public, anon, authenticated;
grant select on public.perfis to authenticated;
drop policy if exists perfis_limitar_leitura on public.perfis;
create policy perfis_limitar_leitura on public.perfis as restrictive for select to authenticated
    using (id = (select auth.uid()));

create index if not exists idx_perfis_coordenacao on public.perfis (curso_id, aprovado)
    where papel = 'COORDENADOR';
create index if not exists idx_matricula_itens_oferta on public.matricula_itens (oferta_id);
commit;
