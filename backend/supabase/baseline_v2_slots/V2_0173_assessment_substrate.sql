create type app.assessment_scope as enum ('lesson', 'course', 'family');
create type app.assessment_status as enum ('draft', 'published', 'retired');
create type app.assessment_question_kind as enum ('single', 'multi', 'boolean');
create type app.assessment_authoring_authority as enum ('teacher', 'aveli');
create type app.assessment_generation_run_status as enum (
  'requested', 'running', 'completed', 'failed'
);
create type app.aveli_conduct_status as enum ('draft', 'published');

create table app.assessments (
  id uuid not null default gen_random_uuid(),
  course_family_id uuid not null references app.course_families (id),
  scope app.assessment_scope not null,
  course_id uuid references app.courses (id),
  lesson_id uuid references app.lessons (id) on delete restrict,
  title text not null,
  served_question_count integer not null,
  status app.assessment_status not null default 'draft',
  created_by uuid not null references app.auth_subjects (user_id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint assessments_pkey primary key (id),
  constraint assessments_title_not_blank_check check (btrim(title) <> ''),
  constraint assessments_scope_placement_check check (
    (scope = 'lesson' and lesson_id is not null and course_id is not null)
    or (scope = 'course' and course_id is not null and lesson_id is null)
    or (scope = 'family' and course_id is null and lesson_id is null)
  ),
  constraint assessments_draw_size_in_law_check check (
    (scope in ('lesson', 'course') and served_question_count = 5)
    or (scope = 'family' and served_question_count between 20 and 25)
  )
);

create unique index assessments_one_per_lesson_idx
  on app.assessments (lesson_id) where scope = 'lesson';
create unique index assessments_one_per_course_idx
  on app.assessments (course_id) where scope = 'course';
create unique index assessments_one_per_family_idx
  on app.assessments (course_family_id) where scope = 'family';
create index assessments_family_idx on app.assessments (course_family_id);

alter table app.assessments enable row level security;

create table app.assessment_versions (
  id uuid not null default gen_random_uuid(),
  assessment_id uuid not null references app.assessments (id),
  version integer not null,
  published_at timestamptz,
  published_by uuid references app.auth_subjects (user_id),
  question_bank_hash text,
  lesson_ids uuid[] not null default '{}'::uuid[],
  operator_approved_by uuid references app.auth_subjects (user_id),
  operator_approved_at timestamptz,
  created_at timestamptz not null default now(),
  constraint assessment_versions_pkey primary key (id),
  constraint assessment_versions_assessment_version_key unique (assessment_id, version),
  constraint assessment_versions_version_positive_check check (version >= 1),
  constraint assessment_versions_published_pair_check check (
    (published_at is null) = (published_by is null)
  ),
  constraint assessment_versions_operator_pair_check check (
    (operator_approved_by is null) = (operator_approved_at is null)
  ),
  constraint assessment_versions_bank_hash_check check (
    question_bank_hash is null or question_bank_hash ~ '^[0-9a-f]{64}$'
  ),
  constraint assessment_versions_published_is_complete_check check (
    published_at is null
    or (question_bank_hash is not null and cardinality(lesson_ids) >= 1)
  )
);

create index assessment_versions_assessment_idx
  on app.assessment_versions (assessment_id, version desc);

alter table app.assessment_versions enable row level security;

create or replace function app.assessment_versions_frozen_when_published()
returns trigger
language plpgsql
as $$
begin
  if old.published_at is not null then
    raise exception
      'app.assessment_versions: a published version is immutable: %',
      tg_op;
  end if;
  if tg_op = 'DELETE' then
    return old;
  end if;
  return new;
end;
$$;

create trigger assessment_versions_no_update_when_published
  before update on app.assessment_versions
  for each row execute function app.assessment_versions_frozen_when_published();

create trigger assessment_versions_no_delete_when_published
  before delete on app.assessment_versions
  for each row execute function app.assessment_versions_frozen_when_published();

create or replace function app.assessment_versions_family_requires_operator()
returns trigger
language plpgsql
as $$
declare
  v_scope app.assessment_scope;
begin
  if new.published_at is not null and new.operator_approved_at is null then
    select scope into v_scope from app.assessments where id = new.assessment_id;
    if v_scope = 'family' then
      raise exception
        'app.assessment_versions: a family version is published only with operator approval';
    end if;
  end if;
  return new;
end;
$$;

create trigger assessment_versions_family_operator_approval
  before insert or update on app.assessment_versions
  for each row execute function app.assessment_versions_family_requires_operator();

create table app.assessment_version_retirements (
  id uuid not null default gen_random_uuid(),
  version_id uuid not null references app.assessment_versions (id),
  retired_lesson_id uuid not null,
  retired_at timestamptz not null default now(),
  constraint assessment_version_retirements_pkey primary key (id),
  constraint assessment_version_retirements_version_key unique (version_id)
);

alter table app.assessment_version_retirements enable row level security;

create or replace function app.assessment_version_retirements_append_only()
returns trigger
language plpgsql
as $$
begin
  raise exception
    'app.assessment_version_retirements is append-only: %',
    tg_op;
end;
$$;

create trigger assessment_version_retirements_no_update
  before update on app.assessment_version_retirements
  for each row execute function app.assessment_version_retirements_append_only();

create trigger assessment_version_retirements_no_delete
  before delete on app.assessment_version_retirements
  for each row execute function app.assessment_version_retirements_append_only();

create table app.assessment_questions (
  id uuid not null default gen_random_uuid(),
  version_id uuid not null references app.assessment_versions (id),
  position integer not null,
  kind app.assessment_question_kind not null,
  prompt text not null,
  options jsonb not null,
  explanation text not null,
  source_block_ref jsonb not null,
  authored_by_authority app.assessment_authoring_authority not null,
  source jsonb not null,
  approved_by uuid references app.auth_subjects (user_id),
  approved_at timestamptz,
  created_at timestamptz not null default now(),
  constraint assessment_questions_pkey primary key (id),
  constraint assessment_questions_version_position_key unique (version_id, position),
  constraint assessment_questions_position_positive_check check (position >= 1),
  constraint assessment_questions_prompt_not_blank_check check (btrim(prompt) <> ''),
  constraint assessment_questions_options_check check (
    jsonb_typeof(options) = 'array'
    and (
      (kind = 'boolean' and jsonb_array_length(options) = 2)
      or (kind <> 'boolean' and jsonb_array_length(options) >= 4)
    )
  ),
  constraint assessment_questions_source_block_ref_check check (
    jsonb_typeof(source_block_ref) = 'object'
  ),
  constraint assessment_questions_source_check check (jsonb_typeof(source) = 'object'),
  constraint assessment_questions_approved_pair_check check (
    (approved_by is null) = (approved_at is null)
  )
);

alter table app.assessment_questions enable row level security;

create table app.assessment_answer_keys (
  question_id uuid not null references app.assessment_questions (id),
  correct jsonb not null,
  constraint assessment_answer_keys_pkey primary key (question_id),
  constraint assessment_answer_keys_correct_check check (jsonb_typeof(correct) = 'array')
);

alter table app.assessment_answer_keys enable row level security;

create or replace function app.assessment_questions_frozen_when_published()
returns trigger
language plpgsql
as $$
declare
  v_version_id uuid;
  v_published timestamptz;
begin
  if tg_table_name = 'assessment_questions' then
    v_version_id := coalesce(old.version_id, new.version_id);
  else
    select q.version_id into v_version_id
      from app.assessment_questions q
     where q.id = coalesce(old.question_id, new.question_id);
  end if;
  select v.published_at into v_published
    from app.assessment_versions v
   where v.id = v_version_id;
  if v_published is not null then
    raise exception
      'app.%: the version is published and its questions and keys are immutable: %',
      tg_table_name, tg_op;
  end if;
  if tg_op = 'DELETE' then
    return old;
  end if;
  return new;
end;
$$;

create trigger assessment_questions_frozen
  before insert or update or delete on app.assessment_questions
  for each row execute function app.assessment_questions_frozen_when_published();

create trigger assessment_answer_keys_frozen
  before insert or update or delete on app.assessment_answer_keys
  for each row execute function app.assessment_questions_frozen_when_published();

create table app.assessment_attempts (
  id uuid not null default gen_random_uuid(),
  user_id uuid not null references app.auth_subjects (user_id),
  version_id uuid not null references app.assessment_versions (id),
  started_at timestamptz not null default now(),
  submitted_at timestamptz,
  served_question_ids uuid[] not null,
  answers jsonb not null default '{}'::jsonb,
  correct_count integer,
  question_count integer not null,
  passed boolean,
  conduct_accepted_at timestamptz,
  grading_source text,
  constraint assessment_attempts_pkey primary key (id),
  constraint assessment_attempts_served_count_check check (
    cardinality(served_question_ids) >= 1
    and question_count = cardinality(served_question_ids)
  ),
  constraint assessment_attempts_answers_check check (jsonb_typeof(answers) = 'object'),
  constraint assessment_attempts_grading_pair_check check (
    (submitted_at is null and correct_count is null and passed is null)
    or (submitted_at is not null and correct_count is not null and passed is not null)
  ),
  constraint assessment_attempts_correct_bound_check check (
    correct_count is null or (correct_count between 0 and question_count)
  ),
  constraint assessment_attempts_submitted_after_start_check check (
    submitted_at is null or submitted_at >= started_at
  )
);

create index assessment_attempts_user_version_idx
  on app.assessment_attempts (user_id, version_id, started_at desc);

alter table app.assessment_attempts enable row level security;

create or replace function app.assessment_attempts_evidence()
returns trigger
language plpgsql
as $$
begin
  if tg_op = 'DELETE' then
    raise exception
      'app.assessment_attempts is historical evidence and is never deleted';
  end if;
  if old.submitted_at is not null then
    raise exception
      'app.assessment_attempts: a submitted attempt is immutable';
  end if;
  return new;
end;
$$;

create trigger assessment_attempts_no_update_after_submit
  before update on app.assessment_attempts
  for each row execute function app.assessment_attempts_evidence();

create trigger assessment_attempts_no_delete
  before delete on app.assessment_attempts
  for each row execute function app.assessment_attempts_evidence();

create table app.assessment_generation_runs (
  id uuid not null default gen_random_uuid(),
  course_id uuid not null references app.courses (id),
  requested_by uuid not null references app.auth_subjects (user_id),
  model text not null,
  register_row integer not null,
  status app.assessment_generation_run_status not null default 'requested',
  input_lesson_count integer not null default 0,
  output_question_count integer not null default 0,
  error_code text,
  requested_at timestamptz not null default now(),
  started_at timestamptz,
  completed_at timestamptz,
  constraint assessment_generation_runs_pkey primary key (id),
  constraint assessment_generation_runs_model_not_blank_check check (btrim(model) <> ''),
  constraint assessment_generation_runs_register_row_check check (register_row >= 1),
  constraint assessment_generation_runs_counts_check check (
    input_lesson_count >= 0 and output_question_count >= 0
  ),
  constraint assessment_generation_runs_terminal_state_check check (
    (status = 'completed' and completed_at is not null)
    or (status = 'failed' and completed_at is not null and error_code is not null)
    or (status in ('requested', 'running') and completed_at is null)
  )
);

create index assessment_generation_runs_course_idx
  on app.assessment_generation_runs (course_id, requested_at desc);

alter table app.assessment_generation_runs enable row level security;

create table app.aveli_conduct_questions (
  id uuid not null default gen_random_uuid(),
  version integer not null,
  position integer not null,
  kind app.assessment_question_kind not null,
  prompt text not null,
  options jsonb not null,
  explanation text not null,
  status app.aveli_conduct_status not null default 'draft',
  approved_by uuid references app.auth_subjects (user_id),
  approved_at timestamptz,
  created_at timestamptz not null default now(),
  constraint aveli_conduct_questions_pkey primary key (id),
  constraint aveli_conduct_questions_version_position_key unique (version, position),
  constraint aveli_conduct_questions_version_positive_check check (version >= 1),
  constraint aveli_conduct_questions_position_positive_check check (position >= 1),
  constraint aveli_conduct_questions_prompt_not_blank_check check (btrim(prompt) <> ''),
  constraint aveli_conduct_questions_kind_check check (kind <> 'boolean'),
  constraint aveli_conduct_questions_options_check check (
    jsonb_typeof(options) = 'array' and jsonb_array_length(options) >= 4
  ),
  constraint aveli_conduct_questions_approved_pair_check check (
    (approved_by is null) = (approved_at is null)
  ),
  constraint aveli_conduct_questions_published_is_approved_check check (
    status = 'draft' or approved_at is not null
  )
);

alter table app.aveli_conduct_questions enable row level security;

create table app.aveli_conduct_answer_keys (
  question_id uuid not null references app.aveli_conduct_questions (id),
  correct jsonb not null,
  constraint aveli_conduct_answer_keys_pkey primary key (question_id),
  constraint aveli_conduct_answer_keys_correct_check check (jsonb_typeof(correct) = 'array')
);

alter table app.aveli_conduct_answer_keys enable row level security;

create or replace function app.aveli_conduct_questions_frozen_when_published()
returns trigger
language plpgsql
as $$
declare
  v_status app.aveli_conduct_status;
begin
  if tg_table_name = 'aveli_conduct_questions' then
    v_status := old.status;
  else
    select q.status into v_status
      from app.aveli_conduct_questions q
     where q.id = coalesce(old.question_id, new.question_id);
  end if;
  if v_status = 'published' then
    raise exception
      'app.%: a published Aveli question and its key are immutable: %',
      tg_table_name, tg_op;
  end if;
  if tg_op = 'DELETE' then
    return old;
  end if;
  return new;
end;
$$;

create trigger aveli_conduct_questions_frozen
  before update or delete on app.aveli_conduct_questions
  for each row execute function app.aveli_conduct_questions_frozen_when_published();

create trigger aveli_conduct_answer_keys_frozen
  before insert or update or delete on app.aveli_conduct_answer_keys
  for each row execute function app.aveli_conduct_questions_frozen_when_published();
