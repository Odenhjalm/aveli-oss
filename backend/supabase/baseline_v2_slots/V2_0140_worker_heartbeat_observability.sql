create table if not exists app.worker_heartbeats (
  worker_name text not null,
  last_run_started_at timestamptz not null,
  last_run_completed_at timestamptz not null,
  run_duration_ms integer not null,
  advanced_enrollments integer,
  unlock_debt_enrollments integer,
  unlock_debt_lessons integer,
  last_error_at timestamptz,
  updated_at timestamptz not null default now(),

  constraint worker_heartbeats_pkey
    primary key (worker_name),

  constraint worker_heartbeats_worker_name_not_blank_check
    check (btrim(worker_name) <> ''),

  constraint worker_heartbeats_run_window_check
    check (last_run_completed_at >= last_run_started_at),

  constraint worker_heartbeats_run_duration_nonnegative_check
    check (run_duration_ms >= 0),

  constraint worker_heartbeats_counts_nonnegative_check
    check (
      (advanced_enrollments is null or advanced_enrollments >= 0)
      and (unlock_debt_enrollments is null or unlock_debt_enrollments >= 0)
      and (unlock_debt_lessons is null or unlock_debt_lessons >= 0)
    )
);

create index if not exists worker_heartbeats_completed_at_idx
  on app.worker_heartbeats (last_run_completed_at desc, worker_name);

alter table app.worker_heartbeats enable row level security;

revoke all on table app.worker_heartbeats from public, anon, authenticated;

grant select, insert, update on table app.worker_heartbeats to service_role;

create or replace function app.worker_heartbeat_age_seconds(
  p_worker_name text,
  p_evaluated_at timestamptz default now()
)
returns double precision
language sql
stable
security definer
set search_path = pg_catalog, app
as $$
  select extract(epoch from (p_evaluated_at - hb.last_run_completed_at))
  from app.worker_heartbeats as hb
  where hb.worker_name = p_worker_name
$$;

revoke all on function app.worker_heartbeat_age_seconds(text, timestamptz) from public;

grant execute on function app.worker_heartbeat_age_seconds(text, timestamptz)
  to service_role;
