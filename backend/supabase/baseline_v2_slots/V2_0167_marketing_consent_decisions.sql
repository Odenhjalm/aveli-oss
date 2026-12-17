create table if not exists app.marketing_consent_decisions (
  id bigint generated always as identity primary key,
  user_id uuid not null references app.auth_subjects (user_id) on delete cascade,
  choice text not null,
  consent_version integer not null,
  decided_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  constraint marketing_consent_decisions_choice_check
    check (choice in ('granted', 'declined')),
  constraint marketing_consent_decisions_version_check
    check (consent_version >= 1),
  constraint marketing_consent_decisions_not_future_check
    check (decided_at <= created_at + interval '1 minute')
);

create index if not exists marketing_consent_decisions_subject_latest_idx
  on app.marketing_consent_decisions (user_id, decided_at desc, id desc);

create index if not exists marketing_consent_decisions_decided_at_idx
  on app.marketing_consent_decisions (decided_at);

create or replace function app.marketing_consent_decisions_append_only()
returns trigger
language plpgsql
as $$
begin
  if tg_op = 'DELETE'
     and coalesce(
       pg_catalog.current_setting('app.account_deletion_context', true), ''
     ) = 'on' then
    return old;
  end if;
  raise exception
    'app.marketing_consent_decisions is append-only: %',
    tg_op;
end;
$$;

drop trigger if exists marketing_consent_decisions_no_update
  on app.marketing_consent_decisions;
create trigger marketing_consent_decisions_no_update
  before update on app.marketing_consent_decisions
  for each row execute function app.marketing_consent_decisions_append_only();

drop trigger if exists marketing_consent_decisions_no_delete
  on app.marketing_consent_decisions;
create trigger marketing_consent_decisions_no_delete
  before delete on app.marketing_consent_decisions
  for each row execute function app.marketing_consent_decisions_append_only();
