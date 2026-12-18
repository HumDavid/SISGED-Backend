-- ============================================================================
-- SISGEDI — Migration 0002: Evoluções Estruturais (Etapa 0 / Etapas 1–5)
-- Compatível retroativamente com bases já existentes no Supabase.
-- ============================================================================

-- 1. Critério de conclusão de optativas por fluxo (para o motor de recomendação
--    e estimativa de semestres restantes — RF10/RF11/US10/US12).
alter table public.fluxos
    add column if not exists creditos_optativas_minimos integer not null default 0
    check (creditos_optativas_minimos >= 0 and creditos_optativas_minimos <= 300);

-- 2. Estado explícito de finalização em períodos de matrícula (corrige o bug B2
--    onde finalizar apenas revertia iniciado=false e destravava edição de ofertas).
alter table public.periodos_matricula
    add column if not exists finalizado_em timestamptz null;

-- 3. Índice parcial garantindo no máximo um período aberto (iniciado=true e não
--    finalizado) por fluxo curricular simultaneamente.
create unique index if not exists idx_periodos_um_aberto_por_fluxo
    on public.periodos_matricula (fluxo_id)
    where iniciado = true and finalizado_em is null;

-- 4. Índice auxiliar para busca de modelos base por curso / global.
create index if not exists idx_fluxos_modelo_base
    on public.fluxos (eh_modelo_base, status)
    where eh_modelo_base = true;
