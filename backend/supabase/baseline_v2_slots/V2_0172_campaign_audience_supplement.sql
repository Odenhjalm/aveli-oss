create table app.teacher_offer_campaign_supplements (
  id uuid primary key,
  campaign_id uuid not null unique references app.teacher_offer_campaigns(id),
  teacher_id uuid not null references app.auth_subjects(user_id),
  intro_occurrence_id uuid not null unique,
  plan_hash text not null check (plan_hash ~ '^[0-9a-f]{64}$'),
  intro_letter jsonb not null check (jsonb_typeof(intro_letter) = 'object'),
  intro_content_hash text not null check (intro_content_hash ~ '^[0-9a-f]{64}$'),
  original_schedule_hash text not null,
  original_content_hash text not null,
  minimum_gap_hours integer not null default 24 check (minimum_gap_hours = 24),
  authorized_at timestamptz not null default now(),
  cohort_materialized_at timestamptz,
  unique (campaign_id, id),
  foreign key (campaign_id, intro_occurrence_id)
    references app.teacher_offer_campaign_occurrences(campaign_id, id)
    deferrable initially deferred
);

create table app.teacher_offer_campaign_supplement_followups (
  campaign_id uuid not null,
  supplement_id uuid not null,
  occurrence_id uuid not null,
  primary key (supplement_id, occurrence_id),
  foreign key (campaign_id, supplement_id)
    references app.teacher_offer_campaign_supplements(campaign_id, id),
  foreign key (campaign_id, occurrence_id)
    references app.teacher_offer_campaign_occurrences(campaign_id, id)
);

create table app.teacher_offer_campaign_supplement_recipients (
  id uuid primary key default gen_random_uuid(),
  campaign_id uuid not null,
  supplement_id uuid not null,
  user_id uuid not null references app.auth_subjects(user_id),
  selected_at timestamptz not null,
  unique (campaign_id, user_id),
  unique (campaign_id, id, user_id),
  foreign key (campaign_id, supplement_id)
    references app.teacher_offer_campaign_supplements(campaign_id, id)
);

alter table app.teacher_offer_campaign_occurrences
  add column supplement_id uuid,
  add constraint campaign_occurrence_supplement_fkey
    foreign key (campaign_id, supplement_id)
    references app.teacher_offer_campaign_supplements(campaign_id, id);

alter table app.teacher_offer_campaign_occurrence_recipients
  alter column base_recipient_id drop not null,
  add column supplement_recipient_id uuid,
  add constraint campaign_recipient_exactly_one_origin
    check (num_nonnulls(base_recipient_id, supplement_recipient_id) = 1),
  add constraint campaign_recipient_supplement_fkey
    foreign key (campaign_id, supplement_recipient_id, user_id)
    references app.teacher_offer_campaign_supplement_recipients(campaign_id, id, user_id),
  add constraint campaign_occurrence_unique_user unique (occurrence_id, user_id);

create function app.guard_campaign_supplement_journal()
returns trigger language plpgsql set search_path = pg_catalog, app as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'campaign supplement journal is retained';
  end if;
  if tg_op = 'UPDATE' then
    if tg_table_name <> 'teacher_offer_campaign_supplements' then
      raise exception 'campaign supplement journal is immutable';
    end if;
    if (to_jsonb(new) - 'cohort_materialized_at') is distinct from
          (to_jsonb(old) - 'cohort_materialized_at')
       or old.cohort_materialized_at is not null
       or new.cohort_materialized_at is null then
      raise exception 'campaign supplement journal is immutable';
    end if;
  end if;
  return new;
end;
$$;

create trigger campaign_supplements_journal_guard
before update or delete on app.teacher_offer_campaign_supplements
for each row execute function app.guard_campaign_supplement_journal();
create trigger campaign_supplement_recipients_journal_guard
before update or delete on app.teacher_offer_campaign_supplement_recipients
for each row execute function app.guard_campaign_supplement_journal();
create trigger campaign_supplement_followups_journal_guard
before update or delete on app.teacher_offer_campaign_supplement_followups
for each row execute function app.guard_campaign_supplement_journal();

alter table app.teacher_offer_campaign_supplements enable row level security;
alter table app.teacher_offer_campaign_supplement_followups enable row level security;
alter table app.teacher_offer_campaign_supplement_recipients enable row level security;
revoke all on app.teacher_offer_campaign_supplements,
  app.teacher_offer_campaign_supplement_followups,
  app.teacher_offer_campaign_supplement_recipients from public, anon, authenticated;
grant select, insert, update on app.teacher_offer_campaign_supplements,
  app.teacher_offer_campaign_supplement_followups,
  app.teacher_offer_campaign_supplement_recipients to service_role;

create or replace function app.guard_teacher_offer_campaign_occurrence_write()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  campaign_status text;
begin
  if tg_op = 'DELETE' then
    raise exception 'teacher offer campaign occurrences are retained';
  end if;

  select lifecycle_status
    into campaign_status
    from app.teacher_offer_campaigns
   where id = new.campaign_id;

  if tg_op = 'INSERT' and campaign_status is distinct from 'draft'
     and not (campaign_status = 'sending' and exists (
       select 1 from app.teacher_offer_campaign_supplements s
       where s.id = new.supplement_id and s.campaign_id = new.campaign_id
         and s.intro_occurrence_id = new.id and s.cohort_materialized_at is null
     )) then
    raise exception 'teacher offer campaign occurrence requires draft campaign';
  end if;

  if tg_op = 'UPDATE' then
    if new.campaign_id is distinct from old.campaign_id
       or new.supplement_id is distinct from old.supplement_id then
      raise exception 'teacher offer campaign occurrence campaign is immutable';
    end if;
    if row(
         new.ordinal,
         new.stockholm_local_date,
         new.stockholm_local_time,
         new.timezone,
         new.due_at,
         new.send_until_at,
         new.draft_removed_at,
         new.draft_removed_by,
         new.draft_removal_reason
       ) is distinct from row(
         old.ordinal,
         old.stockholm_local_date,
         old.stockholm_local_time,
         old.timezone,
         old.due_at,
         old.send_until_at,
         old.draft_removed_at,
         old.draft_removed_by,
         old.draft_removal_reason
       )
       and campaign_status is distinct from 'draft' then
      raise exception 'started teacher offer campaign schedule is immutable';
    end if;
    new.updated_at := clock_timestamp();
  end if;

  return new;
end;
$$;

create or replace function app.guard_teacher_offer_campaign_occurrence_content_write()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  campaign_status text;
begin
  if tg_op = 'DELETE' then
    raise exception 'teacher offer campaign occurrence content is retained';
  end if;

  select lifecycle_status
    into campaign_status
    from app.teacher_offer_campaigns
   where id = new.campaign_id;

  if campaign_status is distinct from 'draft' and not (
    tg_op = 'INSERT' and campaign_status = 'sending' and exists (
      select 1 from app.teacher_offer_campaign_supplements s
      where s.campaign_id = new.campaign_id and s.intro_occurrence_id = new.occurrence_id
        and s.cohort_materialized_at is null
        and s.intro_content_hash = new.content_hash
        and s.intro_letter = jsonb_build_object(
          'subject', new.letter_subject, 'heading', new.letter_heading,
          'body', new.letter_body, 'paragraph_secondary', new.letter_paragraph_secondary,
          'cta_label', new.letter_cta_label)
    )
  ) then
    raise exception 'teacher offer campaign occurrence content requires draft campaign';
  end if;
  if tg_op = 'UPDATE' and (
    new.campaign_id is distinct from old.campaign_id
    or new.occurrence_id is distinct from old.occurrence_id
  ) then
    raise exception 'teacher offer campaign occurrence content identity is immutable';
  end if;
  if tg_op = 'UPDATE' then
    new.updated_at := clock_timestamp();
  end if;
  return new;
end;
$$;

alter table app.teacher_offer_campaign_occurrence_recipients
  drop constraint teacher_offer_campaign_occurrence_recipients_outcome_check,
  add constraint teacher_offer_campaign_occurrence_recipients_outcome_check
  check (eligibility_outcome in ('eligible','suppressed_ownership','suppressed_consent','no_email','suppressed_sequence'));
