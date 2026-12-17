-- ============================================================================
-- SISGEDI — Seed de Desenvolvimento (Curso Ciência da Computação — UECE)
-- Idempotente: pode ser executado com segurança em banco recém-migrado.
-- ============================================================================

do $$
declare
    v_curso_id uuid;
    v_fluxo_id uuid;
    v_modelo_id uuid;
    v_area_ia uuid;
    v_area_eng uuid;
    v_area_redes uuid;

    -- Disciplinas
    d_alg uuid;
    d_calc1 uuid;
    d_log uuid;
    d_icc uuid;
    d_ed uuid;
    d_calc2 uuid;
    d_poo uuid;
    d_bd uuid;
    d_es uuid;
    d_ia uuid;
    d_ml uuid;
    d_devops uuid;
    d_seg uuid;

    -- Fluxo Disciplinas
    fd_alg uuid;
    fd_calc1 uuid;
    fd_log uuid;
    fd_icc uuid;
    fd_ed uuid;
    fd_calc2 uuid;
    fd_poo uuid;
    fd_bd uuid;
    fd_es uuid;
    fd_ia uuid;
    fd_ml uuid;
    fd_devops uuid;
    fd_seg uuid;
begin
    -- 1. Curso
    insert into public.cursos (nome, codigo)
    values ('Ciência da Computação', 'CC-UECE')
    on conflict (codigo) do update set nome = excluded.nome
    returning id into v_curso_id;

    -- 2. Áreas de interesse
    insert into public.areas_interesse (curso_id, nome)
    values (v_curso_id, 'Inteligência Artificial')
    on conflict (curso_id, nome) do update set nome = excluded.nome
    returning id into v_area_ia;

    insert into public.areas_interesse (curso_id, nome)
    values (v_curso_id, 'Engenharia de Software')
    on conflict (curso_id, nome) do update set nome = excluded.nome
    returning id into v_area_eng;

    insert into public.areas_interesse (curso_id, nome)
    values (v_curso_id, 'Redes e Segurança')
    on conflict (curso_id, nome) do update set nome = excluded.nome
    returning id into v_area_redes;

    -- 3. Fluxo curricular publicado (e um modelo base)
    insert into public.fluxos (
        curso_id, nome, ingresso, status, eh_modelo_base,
        max_creditos_semestre, creditos_optativas_minimos
    )
    values (
        v_curso_id, 'Fluxo 2023.1', '2023.1', 'PUBLICADO', false, 20, 8
    )
    on conflict (curso_id, nome, ingresso) do update
        set max_creditos_semestre = excluded.max_creditos_semestre,
            creditos_optativas_minimos = excluded.creditos_optativas_minimos
    returning id into v_fluxo_id;

    -- 4. Catálogo de disciplinas
    insert into public.disciplinas (curso_id, codigo, nome, creditos)
    values (v_curso_id, 'CC0101', 'Algoritmos e Programação', 4)
    on conflict (curso_id, codigo) do update set nome = excluded.nome returning id into d_alg;

    insert into public.disciplinas (curso_id, codigo, nome, creditos)
    values (v_curso_id, 'CC0102', 'Cálculo I', 4)
    on conflict (curso_id, codigo) do update set nome = excluded.nome returning id into d_calc1;

    insert into public.disciplinas (curso_id, codigo, nome, creditos)
    values (v_curso_id, 'CC0103', 'Lógica Matemática', 4)
    on conflict (curso_id, codigo) do update set nome = excluded.nome returning id into d_log;

    insert into public.disciplinas (curso_id, codigo, nome, creditos)
    values (v_curso_id, 'CC0104', 'Introdução à Computação', 4)
    on conflict (curso_id, codigo) do update set nome = excluded.nome returning id into d_icc;

    insert into public.disciplinas (curso_id, codigo, nome, creditos)
    values (v_curso_id, 'CC0201', 'Estruturas de Dados', 4)
    on conflict (curso_id, codigo) do update set nome = excluded.nome returning id into d_ed;

    insert into public.disciplinas (curso_id, codigo, nome, creditos)
    values (v_curso_id, 'CC0202', 'Cálculo II', 4)
    on conflict (curso_id, codigo) do update set nome = excluded.nome returning id into d_calc2;

    insert into public.disciplinas (curso_id, codigo, nome, creditos)
    values (v_curso_id, 'CC0203', 'Programação Orientada a Objetos', 4)
    on conflict (curso_id, codigo) do update set nome = excluded.nome returning id into d_poo;

    insert into public.disciplinas (curso_id, codigo, nome, creditos)
    values (v_curso_id, 'CC0301', 'Banco de Dados', 4)
    on conflict (curso_id, codigo) do update set nome = excluded.nome returning id into d_bd;

    insert into public.disciplinas (curso_id, codigo, nome, creditos)
    values (v_curso_id, 'CC0302', 'Engenharia de Software', 4)
    on conflict (curso_id, codigo) do update set nome = excluded.nome returning id into d_es;

    insert into public.disciplinas (curso_id, codigo, nome, creditos)
    values (v_curso_id, 'CC0401', 'Inteligência Artificial', 4)
    on conflict (curso_id, codigo) do update set nome = excluded.nome returning id into d_ia;

    insert into public.disciplinas (curso_id, codigo, nome, creditos)
    values (v_curso_id, 'CC0501', 'Aprendizado de Máquina', 4)
    on conflict (curso_id, codigo) do update set nome = excluded.nome returning id into d_ml;

    insert into public.disciplinas (curso_id, codigo, nome, creditos)
    values (v_curso_id, 'CC0502', 'DevOps e Entrega Contínua', 4)
    on conflict (curso_id, codigo) do update set nome = excluded.nome returning id into d_devops;

    insert into public.disciplinas (curso_id, codigo, nome, creditos)
    values (v_curso_id, 'CC0503', 'Segurança da Informação', 4)
    on conflict (curso_id, codigo) do update set nome = excluded.nome returning id into d_seg;

    -- 5. Vínculo no fluxo (obrigatórias e optativas)
    insert into public.fluxo_disciplinas (fluxo_id, disciplina_id, semestre, tipo)
    values (v_fluxo_id, d_alg, 1, 'OBRIGATORIA') on conflict (fluxo_id, disciplina_id) do update set semestre = excluded.semestre returning id into fd_alg;

    insert into public.fluxo_disciplinas (fluxo_id, disciplina_id, semestre, tipo)
    values (v_fluxo_id, d_calc1, 1, 'OBRIGATORIA') on conflict (fluxo_id, disciplina_id) do update set semestre = excluded.semestre returning id into fd_calc1;

    insert into public.fluxo_disciplinas (fluxo_id, disciplina_id, semestre, tipo)
    values (v_fluxo_id, d_log, 1, 'OBRIGATORIA') on conflict (fluxo_id, disciplina_id) do update set semestre = excluded.semestre returning id into fd_log;

    insert into public.fluxo_disciplinas (fluxo_id, disciplina_id, semestre, tipo)
    values (v_fluxo_id, d_icc, 1, 'OBRIGATORIA') on conflict (fluxo_id, disciplina_id) do update set semestre = excluded.semestre returning id into fd_icc;

    insert into public.fluxo_disciplinas (fluxo_id, disciplina_id, semestre, tipo)
    values (v_fluxo_id, d_ed, 2, 'OBRIGATORIA') on conflict (fluxo_id, disciplina_id) do update set semestre = excluded.semestre returning id into fd_ed;

    insert into public.fluxo_disciplinas (fluxo_id, disciplina_id, semestre, tipo)
    values (v_fluxo_id, d_calc2, 2, 'OBRIGATORIA') on conflict (fluxo_id, disciplina_id) do update set semestre = excluded.semestre returning id into fd_calc2;

    insert into public.fluxo_disciplinas (fluxo_id, disciplina_id, semestre, tipo)
    values (v_fluxo_id, d_poo, 2, 'OBRIGATORIA') on conflict (fluxo_id, disciplina_id) do update set semestre = excluded.semestre returning id into fd_poo;

    insert into public.fluxo_disciplinas (fluxo_id, disciplina_id, semestre, tipo)
    values (v_fluxo_id, d_bd, 3, 'OBRIGATORIA') on conflict (fluxo_id, disciplina_id) do update set semestre = excluded.semestre returning id into fd_bd;

    insert into public.fluxo_disciplinas (fluxo_id, disciplina_id, semestre, tipo)
    values (v_fluxo_id, d_es, 3, 'OBRIGATORIA') on conflict (fluxo_id, disciplina_id) do update set semestre = excluded.semestre returning id into fd_es;

    insert into public.fluxo_disciplinas (fluxo_id, disciplina_id, semestre, tipo)
    values (v_fluxo_id, d_ia, 4, 'OBRIGATORIA') on conflict (fluxo_id, disciplina_id) do update set semestre = excluded.semestre returning id into fd_ia;

    insert into public.fluxo_disciplinas (fluxo_id, disciplina_id, semestre, tipo)
    values (v_fluxo_id, d_ml, 5, 'OPTATIVA') on conflict (fluxo_id, disciplina_id) do update set semestre = excluded.semestre returning id into fd_ml;

    insert into public.fluxo_disciplinas (fluxo_id, disciplina_id, semestre, tipo)
    values (v_fluxo_id, d_devops, 5, 'OPTATIVA') on conflict (fluxo_id, disciplina_id) do update set semestre = excluded.semestre returning id into fd_devops;

    insert into public.fluxo_disciplinas (fluxo_id, disciplina_id, semestre, tipo)
    values (v_fluxo_id, d_seg, 5, 'OPTATIVA') on conflict (fluxo_id, disciplina_id) do update set semestre = excluded.semestre returning id into fd_seg;

    -- 6. Pré-requisitos
    insert into public.pre_requisitos (fluxo_id, fluxo_disciplina_id, requisito_id) values
        (v_fluxo_id, fd_ed, fd_alg),
        (v_fluxo_id, fd_calc2, fd_calc1),
        (v_fluxo_id, fd_poo, fd_alg),
        (v_fluxo_id, fd_bd, fd_ed),
        (v_fluxo_id, fd_es, fd_poo),
        (v_fluxo_id, fd_ia, fd_ed),
        (v_fluxo_id, fd_ia, fd_log),
        (v_fluxo_id, fd_ml, fd_ia),
        (v_fluxo_id, fd_ml, fd_calc2),
        (v_fluxo_id, fd_devops, fd_es),
        (v_fluxo_id, fd_seg, fd_icc)
    on conflict do nothing;

    -- 7. Áreas por disciplina
    insert into public.fluxo_disciplina_areas (fluxo_disciplina_id, area_id) values
        (fd_ia, v_area_ia),
        (fd_ml, v_area_ia),
        (fd_es, v_area_eng),
        (fd_devops, v_area_eng),
        (fd_seg, v_area_redes)
    on conflict do nothing;

    -- 8. Modelo Base publicado da área de Computação (para opção "Carregar Modelo Base" — US03)
    insert into public.fluxos (
        curso_id, nome, ingresso, status, eh_modelo_base,
        max_creditos_semestre, creditos_optativas_minimos
    )
    values (
        v_curso_id, 'Modelo Base SBC — Computação', '2023.1', 'PUBLICADO', true, 20, 4
    )
    on conflict (curso_id, nome, ingresso) do update
        set eh_modelo_base = true,
            status = 'PUBLICADO'
    returning id into v_modelo_id;

    insert into public.fluxo_disciplinas (fluxo_id, disciplina_id, semestre, tipo) values
        (v_modelo_id, d_alg, 1, 'OBRIGATORIA'),
        (v_modelo_id, d_calc1, 1, 'OBRIGATORIA'),
        (v_modelo_id, d_log, 1, 'OBRIGATORIA'),
        (v_modelo_id, d_ed, 2, 'OBRIGATORIA'),
        (v_modelo_id, d_poo, 2, 'OBRIGATORIA'),
        (v_modelo_id, d_bd, 3, 'OBRIGATORIA'),
        (v_modelo_id, d_ia, 4, 'OBRIGATORIA'),
        (v_modelo_id, d_ml, 5, 'OPTATIVA')
    on conflict (fluxo_id, disciplina_id) do nothing;
end $$;
