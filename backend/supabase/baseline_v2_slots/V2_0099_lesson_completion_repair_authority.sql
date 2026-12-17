alter table app.lesson_completions
  drop constraint if exists lesson_completions_completion_source_check;

alter table app.lesson_completions
  add constraint lesson_completions_completion_source_check
  check (
    completion_source = any (
      array[
        'manual'::text,
        'auto_final_lesson'::text,
        'historical_auto_final_repair'::text
      ]
    )
  );

comment on column app.lesson_completions.completion_source is
  'Canonical completion source. Allowed values are manual, auto_final_lesson, and historical_auto_final_repair. historical_auto_final_repair is reserved for an explicitly approved one-time historical auto-final drift repair only.';

create table if not exists app.lesson_completion_repair_events (
  id uuid not null default gen_random_uuid(),
  repair_batch_id uuid not null,
  actor_subject_id uuid,
  operator_identifier text not null,
  reason text not null,
  cutoff_at timestamptz not null,
  preview_hash text not null,
  affected_enrollment_count integer not null,
  proposed_completion_count integer not null,
  inserted_completion_count integer not null,
  affected_enrollment_ids uuid[] not null default '{}'::uuid[],
  inserted_completion_ids uuid[] not null default '{}'::uuid[],
  payload jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),

  constraint lesson_completion_repair_events_pkey
    primary key (id),

  constraint lcre_repair_batch_id_key
    unique (repair_batch_id),

  constraint lcre_actor_subject_fkey
    foreign key (actor_subject_id)
    references app.auth_subjects (user_id)
    on delete restrict,

  constraint lcre_operator_identifier_not_blank_check
    check (btrim(operator_identifier) <> ''),

  constraint lcre_reason_not_blank_check
    check (btrim(reason) <> ''),

  constraint lcre_preview_hash_check
    check (preview_hash ~ '^[0-9a-f]{64}$'),

  constraint lcre_counts_nonnegative_check
    check (
      affected_enrollment_count >= 0
      and proposed_completion_count >= 0
      and inserted_completion_count >= 0
      and proposed_completion_count >= inserted_completion_count
    ),

  constraint lcre_affected_enrollment_ids_check
    check (
      array_position(affected_enrollment_ids, null::uuid) is null
      and affected_enrollment_count = coalesce(
        array_length(affected_enrollment_ids, 1),
        0
      )
    ),

  constraint lcre_inserted_completion_ids_check
    check (
      array_position(inserted_completion_ids, null::uuid) is null
      and inserted_completion_count = coalesce(
        array_length(inserted_completion_ids, 1),
        0
      )
    ),

  constraint lcre_payload_object_check
    check (jsonb_typeof(payload) = 'object')
);

create index if not exists lcre_created_at_idx
  on app.lesson_completion_repair_events (created_at desc, id);

create index if not exists lcre_actor_idx
  on app.lesson_completion_repair_events (actor_subject_id, created_at desc)
  where actor_subject_id is not null;

create index if not exists lcre_preview_hash_idx
  on app.lesson_completion_repair_events (preview_hash);

create or replace function app.prevent_lesson_completion_repair_event_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception
    'lesson_completion_repair_events rows are append-only';
end;
$$;

drop trigger if exists lesson_completion_repair_events_append_only
  on app.lesson_completion_repair_events;

create trigger lesson_completion_repair_events_append_only
before update or delete
on app.lesson_completion_repair_events
for each row
execute function app.prevent_lesson_completion_repair_event_mutation();

alter table app.lesson_completion_repair_events
  enable row level security;

revoke all on table app.lesson_completion_repair_events
  from public, anon, authenticated;

grant select, insert
  on table app.lesson_completion_repair_events
  to service_role;

revoke all on function app.prevent_lesson_completion_repair_event_mutation()
  from public;

comment on table app.lesson_completion_repair_events is
  'Append-only audit evidence for approved one-time historical auto-final lesson completion repair batches. This table does not repair lessons, grant access, complete courses, alter enrollment, alter drip, alter Intro Selection, alter Continue Learning, alter Home, alter StoreKit, or change runtime authority.';

comment on column app.lesson_completion_repair_events.repair_batch_id is
  'Operator-supplied stable idempotency identity for one approved historical repair batch.';

comment on column app.lesson_completion_repair_events.actor_subject_id is
  'Optional app auth subject for the operator when the repair approval maps to an app user.';

comment on column app.lesson_completion_repair_events.operator_identifier is
  'Required operator or approval identifier recorded with the repair evidence.';

comment on column app.lesson_completion_repair_events.reason is
  'Human-readable approved repair reason. This is audit evidence only and is not lesson completion authority.';

comment on column app.lesson_completion_repair_events.cutoff_at is
  'UTC cutoff timestamp used by the approved historical drift cohort query.';

comment on column app.lesson_completion_repair_events.preview_hash is
  'SHA-256 hash of the reviewed preview payload that authorized the repair batch.';

comment on column app.lesson_completion_repair_events.affected_enrollment_count is
  'Count of affected intro enrollments in the reviewed repair batch.';

comment on column app.lesson_completion_repair_events.proposed_completion_count is
  'Count of missing canonical lesson completion rows proposed by the reviewed preview.';

comment on column app.lesson_completion_repair_events.inserted_completion_count is
  'Count of lesson completion rows actually inserted by the approved repair batch.';

comment on column app.lesson_completion_repair_events.affected_enrollment_ids is
  'Affected intro enrollment ids from the reviewed preview. The count must match affected_enrollment_count.';

comment on column app.lesson_completion_repair_events.inserted_completion_ids is
  'Inserted app.lesson_completions ids from the approved repair batch. The count must match inserted_completion_count.';

comment on column app.lesson_completion_repair_events.payload is
  'JSON object snapshot of preview inputs, guardrails, inserted rows, and verification evidence. Evidence only; app.lesson_completions remains completion authority.';
