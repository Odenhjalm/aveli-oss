create table if not exists app.intro_transition_reconciliation_outcomes (
  id uuid not null default gen_random_uuid(),
  run_started_at timestamptz not null,
  run_completed_at timestamptz not null,
  mode text not null,
  batch_limit integer not null,
  selected_candidate_count integer not null,
  processed_count integer not null,
  skipped_count integer not null,
  terminal_failure_count integer not null,
  outcome_counts jsonb not null default '{}'::jsonb,
  oldest_selected_final_access_granted_at timestamptz,
  created_at timestamptz not null default now(),

  constraint intro_transition_reconciliation_outcomes_pkey
    primary key (id),

  constraint itro_mode_not_blank_check
    check (btrim(mode) <> ''),

  constraint itro_run_window_check
    check (run_completed_at >= run_started_at),

  constraint itro_counts_nonnegative_check
    check (
      batch_limit >= 0
      and selected_candidate_count >= 0
      and processed_count >= 0
      and skipped_count >= 0
      and terminal_failure_count >= 0
    ),

  constraint itro_outcome_counts_object_check
    check (jsonb_typeof(outcome_counts) = 'object')
);

create index if not exists itro_completed_at_idx
  on app.intro_transition_reconciliation_outcomes (run_completed_at desc, id);

create or replace function app.prevent_intro_transition_reconciliation_outcome_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception
    'intro_transition_reconciliation_outcomes rows are append-only';
end;
$$;

drop trigger if exists intro_transition_reconciliation_outcomes_append_only
  on app.intro_transition_reconciliation_outcomes;

create trigger intro_transition_reconciliation_outcomes_append_only
before update or delete
on app.intro_transition_reconciliation_outcomes
for each row
execute function app.prevent_intro_transition_reconciliation_outcome_mutation();

alter table app.intro_transition_reconciliation_outcomes
  enable row level security;

revoke all on table app.intro_transition_reconciliation_outcomes
  from public, anon, authenticated;

grant select, insert
  on table app.intro_transition_reconciliation_outcomes
  to service_role;

revoke all on function app.prevent_intro_transition_reconciliation_outcome_mutation()
  from public;
