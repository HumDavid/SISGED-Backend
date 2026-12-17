-- ============================================================================
-- SISGEDI — Migration 0001: Schema Inicial Completo (PostgreSQL / Supabase)
-- Reconstruído fielmente a partir do código em produção (SISGED-Backend) + DER.
-- ============================================================================

create extension if not exists "pgcrypto";

-- ----------------------------------------------------------------------------
-- 1. Tabelas principais
-- ----------------------------------------------------------------------------

create table if not exists public.cursos (
    id uuid primary key default gen_random_uuid(),
    nome text not null check (char_length(trim(nome)) >= 3),
    codigo text not null unique check (char_length(trim(codigo)) >= 2),
    criado_em timestamptz not null default now()
);

create table if not exists public.perfis (
    id uuid primary key references auth.users(id) on delete cascade,
    nome text not null check (char_length(trim(nome)) >= 2),
    papel text not null check (papel in ('ALUNO', 'COORDENADOR')),
    curso_id uuid not null references public.cursos(id) on delete restrict,
    fluxo_id uuid null,
    aprovado boolean not null default false,
    criado_em timestamptz not null default now(),
    atualizado_em timestamptz not null default now(),
    constraint perfis_papel_fluxo_check check (
        (papel = 'ALUNO' and fluxo_id is not null)
        or (papel = 'COORDENADOR' and fluxo_id is null)
    )
);

create table if not exists public.fluxos (
    id uuid primary key default gen_random_uuid(),
    curso_id uuid not null references public.cursos(id) on delete restrict,
    criado_por_id uuid null references public.perfis(id) on delete set null,
    fluxo_origem_id uuid null references public.fluxos(id) on delete set null,
    nome text not null check (char_length(trim(nome)) >= 3),
    ingresso text not null check (ingresso ~ '^\d{4}\.[12]$'),
    status text not null default 'RASCUNHO' check (status in ('RASCUNHO', 'PUBLICADO', 'ARQUIVADO')),
    eh_modelo_base boolean not null default false,
    max_creditos_semestre integer not null default 24 check (max_creditos_semestre between 1 and 100),
    criado_em timestamptz not null default now(),
    atualizado_em timestamptz not null default now(),
    constraint fluxos_curso_nome_ingresso_key unique (curso_id, nome, ingresso)
);

-- FK circular perfis.fluxo_id -> fluxos.id
do $$
begin
    if not exists (
        select 1 from pg_constraint where conname = 'perfis_fluxo_id_fkey'
    ) then
        alter table public.perfis
            add constraint perfis_fluxo_id_fkey
            foreign key (fluxo_id) references public.fluxos(id) on delete restrict;
    end if;
end $$;

create table if not exists public.disciplinas (
    id uuid primary key default gen_random_uuid(),
    curso_id uuid not null references public.cursos(id) on delete restrict,
    codigo text not null check (char_length(trim(codigo)) >= 2),
    nome text not null check (char_length(trim(nome)) >= 3),
    creditos integer not null default 4 check (creditos between 1 and 40),
    criado_em timestamptz not null default now(),
    constraint disciplinas_curso_codigo_key unique (curso_id, codigo)
);

create table if not exists public.fluxo_disciplinas (
    id uuid primary key default gen_random_uuid(),
    fluxo_id uuid not null references public.fluxos(id) on delete cascade,
    disciplina_id uuid not null references public.disciplinas(id) on delete restrict,
    semestre integer not null check (semestre between 1 and 30),
    tipo text not null default 'OBRIGATORIA' check (tipo in ('OBRIGATORIA', 'OPTATIVA')),
    constraint fluxo_disciplinas_fluxo_disciplina_key unique (fluxo_id, disciplina_id)
);

create table if not exists public.pre_requisitos (
    fluxo_id uuid not null references public.fluxos(id) on delete cascade,
    fluxo_disciplina_id uuid not null references public.fluxo_disciplinas(id) on delete cascade,
    requisito_id uuid not null references public.fluxo_disciplinas(id) on delete cascade,
    primary key (fluxo_id, fluxo_disciplina_id, requisito_id),
    constraint pre_requisitos_sem_autolaco check (fluxo_disciplina_id <> requisito_id)
);

create table if not exists public.areas_interesse (
    id uuid primary key default gen_random_uuid(),
    curso_id uuid not null references public.cursos(id) on delete cascade,
    nome text not null check (char_length(trim(nome)) >= 2),
    constraint areas_interesse_curso_nome_key unique (curso_id, nome)
);

create table if not exists public.fluxo_disciplina_areas (
    fluxo_disciplina_id uuid not null references public.fluxo_disciplinas(id) on delete cascade,
    area_id uuid not null references public.areas_interesse(id) on delete cascade,
    primary key (fluxo_disciplina_id, area_id)
);

-- ----------------------------------------------------------------------------
-- 2. Progresso, preferências e simulações do aluno
-- ----------------------------------------------------------------------------

-- Ausência de linha = PENDENTE (conforme DER)
create table if not exists public.progresso_aluno (
    aluno_id uuid not null references public.perfis(id) on delete cascade,
    fluxo_disciplina_id uuid not null references public.fluxo_disciplinas(id) on delete cascade,
    status text not null check (status in ('CURSANDO', 'CONCLUIDA')),
    atualizado_em timestamptz not null default now(),
    primary key (aluno_id, fluxo_disciplina_id)
);

create table if not exists public.prioridades_aluno (
    aluno_id uuid not null references public.perfis(id) on delete cascade,
    fluxo_disciplina_id uuid not null references public.fluxo_disciplinas(id) on delete cascade,
    peso integer not null check (peso between 1 and 5),
    primary key (aluno_id, fluxo_disciplina_id)
);

create table if not exists public.foco_aluno (
    aluno_id uuid not null references public.perfis(id) on delete cascade,
    area_id uuid not null references public.areas_interesse(id) on delete cascade,
    primary key (aluno_id, area_id)
);

create table if not exists public.simulacoes (
    id uuid primary key default gen_random_uuid(),
    aluno_id uuid not null references public.perfis(id) on delete cascade,
    nome text not null check (char_length(trim(nome)) >= 1),
    criada_em timestamptz not null default now(),
    atualizada_em timestamptz not null default now()
);

create table if not exists public.simulacao_itens (
    simulacao_id uuid not null references public.simulacoes(id) on delete cascade,
    fluxo_disciplina_id uuid not null references public.fluxo_disciplinas(id) on delete cascade,
    semestre_simulado integer not null check (semestre_simulado between 1 and 30),
    primary key (simulacao_id, fluxo_disciplina_id)
);

-- ----------------------------------------------------------------------------
-- 3. Período de matrícula, ofertas e horários
-- ----------------------------------------------------------------------------

create table if not exists public.periodos_matricula (
    id uuid primary key default gen_random_uuid(),
    fluxo_id uuid not null references public.fluxos(id) on delete restrict,
    criado_por_id uuid null references public.perfis(id) on delete set null,
    semestre_letivo text not null check (char_length(trim(semestre_letivo)) >= 1),
    data_inicio date not null,
    data_fim date not null,
    iniciado boolean not null default false,
    criado_em timestamptz not null default now(),
    constraint periodos_matricula_datas_check check (data_inicio <= data_fim)
);

create table if not exists public.ofertas (
    id uuid primary key default gen_random_uuid(),
    periodo_id uuid not null references public.periodos_matricula(id) on delete cascade,
    fluxo_disciplina_id uuid not null references public.fluxo_disciplinas(id) on delete restrict
);

-- dia_semana: 0=Seg .. 4=Sex | slot_inicio/slot_fim: 0=A .. 5=F
create table if not exists public.oferta_horarios (
    id uuid primary key default gen_random_uuid(),
    oferta_id uuid not null references public.ofertas(id) on delete cascade,
    dia_semana smallint not null check (dia_semana between 0 and 4),
    turno text not null check (turno in ('MANHA', 'TARDE', 'NOITE')),
    slot_inicio smallint not null check (slot_inicio between 0 and 5),
    slot_fim smallint not null check (slot_fim between 0 and 5),
    constraint oferta_horarios_slots_check check (slot_inicio <= slot_fim),
    constraint oferta_horarios_unico_dia_turno unique (oferta_id, dia_semana, turno)
);

create table if not exists public.matriculas (
    id uuid primary key default gen_random_uuid(),
    aluno_id uuid not null references public.perfis(id) on delete cascade,
    periodo_id uuid not null references public.periodos_matricula(id) on delete cascade,
    status text not null default 'RASCUNHO' check (status in ('RASCUNHO', 'ENVIADA')),
    enviada_em timestamptz null,
    criada_em timestamptz not null default now(),
    constraint matriculas_aluno_periodo_key unique (aluno_id, periodo_id)
);

create table if not exists public.matricula_itens (
    matricula_id uuid not null references public.matriculas(id) on delete cascade,
    oferta_id uuid not null references public.ofertas(id) on delete restrict,
    primary key (matricula_id, oferta_id)
);

-- ----------------------------------------------------------------------------
-- 4. Índices de performance (RNF03)
-- ----------------------------------------------------------------------------

create index if not exists idx_perfis_curso on public.perfis (curso_id);
create index if not exists idx_perfis_fluxo on public.perfis (fluxo_id);
create index if not exists idx_fluxos_curso_status on public.fluxos (curso_id, status);
create index if not exists idx_disciplinas_curso on public.disciplinas (curso_id);
create index if not exists idx_fluxo_disciplinas_fluxo on public.fluxo_disciplinas (fluxo_id, semestre);
create index if not exists idx_fluxo_disciplinas_disciplina on public.fluxo_disciplinas (disciplina_id);
create index if not exists idx_pre_requisitos_fluxo on public.pre_requisitos (fluxo_id);
create index if not exists idx_pre_requisitos_requisito on public.pre_requisitos (requisito_id);
create index if not exists idx_fluxo_disciplina_areas_area on public.fluxo_disciplina_areas (area_id);
create index if not exists idx_progresso_aluno_aluno on public.progresso_aluno (aluno_id);
create index if not exists idx_prioridades_aluno_aluno on public.prioridades_aluno (aluno_id);
create index if not exists idx_simulacoes_aluno on public.simulacoes (aluno_id, atualizada_em desc);
create index if not exists idx_periodos_fluxo on public.periodos_matricula (fluxo_id, data_inicio desc);
create index if not exists idx_ofertas_periodo on public.ofertas (periodo_id);
create index if not exists idx_oferta_horarios_oferta on public.oferta_horarios (oferta_id);
create index if not exists idx_matriculas_periodo on public.matriculas (periodo_id);

-- ----------------------------------------------------------------------------
-- 5. Triggers: atualização de timestamps e criação automática de perfil no Auth
-- ----------------------------------------------------------------------------

create or replace function public.set_atualizado_em()
returns trigger
language plpgsql
as $$
begin
    new.atualizado_em := now();
    return new;
end;
$$;

drop trigger if exists trg_perfis_atualizado_em on public.perfis;
create trigger trg_perfis_atualizado_em
    before update on public.perfis
    for each row execute function public.set_atualizado_em();

drop trigger if exists trg_fluxos_atualizado_em on public.fluxos;
create trigger trg_fluxos_atualizado_em
    before update on public.fluxos
    for each row execute function public.set_atualizado_em();

drop trigger if exists trg_progresso_atualizado_em on public.progresso_aluno;
create trigger trg_progresso_atualizado_em
    before update on public.progresso_aluno
    for each row execute function public.set_atualizado_em();

create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
    v_papel text := coalesce(new.raw_user_meta_data->>'papel', 'ALUNO');
    v_nome text := coalesce(nullif(trim(new.raw_user_meta_data->>'nome'), ''), split_part(new.email, '@', 1));
    v_curso_id uuid := nullif(new.raw_user_meta_data->>'curso_id', '')::uuid;
    v_fluxo_id uuid := nullif(new.raw_user_meta_data->>'fluxo_id', '')::uuid;
begin
    if v_curso_id is null then
        raise exception 'curso_id é obrigatório nos metadados do usuário';
    end if;

    insert into public.perfis (id, nome, papel, curso_id, fluxo_id, aprovado)
    values (
        new.id,
        v_nome,
        v_papel,
        v_curso_id,
        case when v_papel = 'ALUNO' then v_fluxo_id else null end,
        case when v_papel = 'ALUNO' then true else false end
    );

    return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
    after insert on auth.users
    for each row execute function public.handle_new_user();

-- ----------------------------------------------------------------------------
-- 6. Row Level Security (RLS)
-- Todo acesso da aplicação passa pelo Backend (service_role, que ignora RLS).
-- Habilitar RLS sem políticas permissivas bloqueia leitura/escrita direta
-- indevida pela anon key do frontend, liberando apenas leitura do próprio perfil.
-- ----------------------------------------------------------------------------

alter table public.cursos enable row level security;
alter table public.perfis enable row level security;
alter table public.fluxos enable row level security;
alter table public.disciplinas enable row level security;
alter table public.fluxo_disciplinas enable row level security;
alter table public.pre_requisitos enable row level security;
alter table public.areas_interesse enable row level security;
alter table public.fluxo_disciplina_areas enable row level security;
alter table public.progresso_aluno enable row level security;
alter table public.prioridades_aluno enable row level security;
alter table public.foco_aluno enable row level security;
alter table public.simulacoes enable row level security;
alter table public.simulacao_itens enable row level security;
alter table public.periodos_matricula enable row level security;
alter table public.ofertas enable row level security;
alter table public.oferta_horarios enable row level security;
alter table public.matriculas enable row level security;
alter table public.matricula_itens enable row level security;

drop policy if exists "perfis_select_self" on public.perfis;
create policy "perfis_select_self"
    on public.perfis
    for select
    using (auth.uid() = id);
