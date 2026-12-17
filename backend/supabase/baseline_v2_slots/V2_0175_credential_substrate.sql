create type app.credential_title_status as enum ('proposed', 'approved');
create type app.credential_status as enum ('active', 'revoked');
create type app.credential_event_kind as enum ('issued', 'revoked', 'anonymized');
create type app.credential_visibility_decision as enum ('shown', 'hidden');

create table app.credential_definitions (
  course_family_id uuid not null references app.course_families (id),
  title text not null,
  title_status app.credential_title_status not null default 'proposed',
  title_approved_by uuid references app.auth_subjects (user_id),
  title_approved_at timestamptz,
  examiner_user_id uuid not null references app.auth_subjects (user_id),
  examiner_signature_name text not null,
  family_assessment_id uuid references app.assessments (id),
  quality_assurance_confirmed_by uuid references app.auth_subjects (user_id),
  quality_assurance_confirmed_at timestamptz,
  active boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint credential_definitions_pkey primary key (course_family_id),
  constraint credential_definitions_title_not_blank_check check (btrim(title) <> ''),
  constraint credential_definitions_signature_not_blank_check check (
    btrim(examiner_signature_name) <> ''
  ),
  constraint credential_definitions_title_approval_pair_check check (
    (title_approved_by is null) = (title_approved_at is null)
  ),
  constraint credential_definitions_title_status_check check (
    (title_status = 'approved') = (title_approved_at is not null)
  ),
  constraint credential_definitions_qa_pair_check check (
    (quality_assurance_confirmed_by is null) = (quality_assurance_confirmed_at is null)
  ),
  constraint credential_definitions_active_is_ready_check check (
    not active
    or (
      title_status = 'approved'
      and quality_assurance_confirmed_at is not null
      and family_assessment_id is not null
    )
  )
);

alter table app.credential_definitions enable row level security;

create or replace function app.credential_definitions_family_assessment_guard()
returns trigger
language plpgsql
as $$
declare
  v_scope app.assessment_scope;
  v_family uuid;
begin
  if new.family_assessment_id is null then
    return new;
  end if;
  select a.scope, a.course_family_id into v_scope, v_family
    from app.assessments a
   where a.id = new.family_assessment_id;
  if v_scope is distinct from 'family' or v_family is distinct from new.course_family_id then
    raise exception
      'app.credential_definitions: family_assessment_id must be the family''s own diploma test';
  end if;
  return new;
end;
$$;

create trigger credential_definitions_family_assessment_guard
  before insert or update on app.credential_definitions
  for each row execute function app.credential_definitions_family_assessment_guard();

create sequence app.credential_number_seq as bigint start with 1 increment by 1;

create table app.credentials (
  id uuid not null default gen_random_uuid(),
  user_id uuid not null references app.auth_subjects (user_id),
  course_family_id uuid not null references app.course_families (id),
  title text not null,
  examiner_signature_name text not null,
  assessment_attempt_id uuid not null references app.assessment_attempts (id),
  assessment_version_id uuid not null references app.assessment_versions (id),
  conduct_accepted_at timestamptz not null,
  enrollment_source_provenance text not null,
  credential_number text not null,
  issued_at timestamptz not null default now(),
  issued_by_authority text not null default 'aveli',
  status app.credential_status not null default 'active',
  revoked_at timestamptz,
  revocation_reason text,
  revocation_actor uuid references app.auth_subjects (user_id),
  constraint credentials_pkey primary key (id),
  constraint credentials_attempt_key unique (assessment_attempt_id),
  constraint credentials_number_key unique (credential_number),
  constraint credentials_number_format_check check (credential_number ~ '^AV-[0-9]{4}-[0-9]{6}$'),
  constraint credentials_title_not_blank_check check (btrim(title) <> ''),
  constraint credentials_signature_not_blank_check check (btrim(examiner_signature_name) <> ''),
  constraint credentials_issued_by_not_blank_check check (btrim(issued_by_authority) <> ''),
  constraint credentials_revocation_shape_check check (
    (status = 'active' and revoked_at is null and revocation_reason is null and revocation_actor is null)
    or (status = 'revoked' and revoked_at is not null and revocation_reason is not null and revocation_actor is not null)
  )
);

create unique index credentials_one_active_per_family_idx
  on app.credentials (user_id, course_family_id) where status = 'active';
create index credentials_user_idx on app.credentials (user_id, issued_at desc);
create index credentials_family_idx on app.credentials (course_family_id);

alter table app.credentials enable row level security;

create or replace function app.credentials_pinned()
returns trigger
language plpgsql
as $$
begin
  if tg_op = 'DELETE' then
    raise exception
      'app.credentials is never deleted';
  end if;
  if new.id is distinct from old.id
     or new.user_id is distinct from old.user_id
     or new.course_family_id is distinct from old.course_family_id
     or new.title is distinct from old.title
     or new.examiner_signature_name is distinct from old.examiner_signature_name
     or new.assessment_attempt_id is distinct from old.assessment_attempt_id
     or new.assessment_version_id is distinct from old.assessment_version_id
     or new.conduct_accepted_at is distinct from old.conduct_accepted_at
     or new.enrollment_source_provenance is distinct from old.enrollment_source_provenance
     or new.credential_number is distinct from old.credential_number
     or new.issued_at is distinct from old.issued_at
     or new.issued_by_authority is distinct from old.issued_by_authority then
    raise exception
      'app.credentials: a credential is pinned for life';
  end if;
  if old.status = 'revoked' then
    raise exception
      'app.credentials: a revoked credential does not change';
  end if;
  if new.status = 'active' then
    raise exception
      'app.credentials: the only permitted change is active to revoked';
  end if;
  return new;
end;
$$;

create trigger credentials_no_delete
  before delete on app.credentials
  for each row execute function app.credentials_pinned();

create trigger credentials_pinned_on_update
  before update on app.credentials
  for each row execute function app.credentials_pinned();

create table app.credential_events (
  id uuid not null default gen_random_uuid(),
  credential_id uuid not null references app.credentials (id),
  event app.credential_event_kind not null,
  actor uuid references app.auth_subjects (user_id),
  reason text,
  created_at timestamptz not null default now(),
  constraint credential_events_pkey primary key (id),
  constraint credential_events_revocation_audited_check check (
    event <> 'revoked' or (actor is not null and reason is not null and btrim(reason) <> '')
  )
);

create index credential_events_credential_idx
  on app.credential_events (credential_id, created_at);

alter table app.credential_events enable row level security;

create or replace function app.credential_events_append_only()
returns trigger
language plpgsql
as $$
begin
  raise exception
    'app.credential_events is append-only: %', tg_op;
end;
$$;

create trigger credential_events_no_update
  before update on app.credential_events
  for each row execute function app.credential_events_append_only();

create trigger credential_events_no_delete
  before delete on app.credential_events
  for each row execute function app.credential_events_append_only();

create or replace function app.credentials_require_event()
returns trigger
language plpgsql
as $$
declare
  v_kind app.credential_event_kind;
begin
  if tg_op = 'INSERT' then
    v_kind := 'issued';
  elsif new.status = 'revoked' and old.status = 'active' then
    v_kind := 'revoked';
  else
    return null;
  end if;
  if not exists (
    select 1 from app.credential_events e
     where e.credential_id = new.id and e.event = v_kind
  ) then
    raise exception
      'app.credentials: % without a % event',
      case when v_kind = 'issued' then 'issuance' else 'revocation' end, v_kind;
  end if;
  return null;
end;
$$;

create constraint trigger credentials_issuance_has_event
  after insert on app.credentials
  deferrable initially deferred
  for each row execute function app.credentials_require_event();

create constraint trigger credentials_revocation_has_event
  after update on app.credentials
  deferrable initially deferred
  for each row execute function app.credentials_require_event();

create table app.credential_visibility (
  user_id uuid not null references app.auth_subjects (user_id),
  show_badges boolean not null default false,
  updated_at timestamptz not null default now(),
  constraint credential_visibility_pkey primary key (user_id)
);

alter table app.credential_visibility enable row level security;

create table app.credential_visibility_consents (
  id bigint generated always as identity primary key,
  user_id uuid not null references app.auth_subjects (user_id),
  decision app.credential_visibility_decision not null,
  consent_text_version integer not null,
  decided_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  constraint credential_visibility_consents_version_check check (consent_text_version >= 1),
  constraint credential_visibility_consents_not_future_check check (
    decided_at <= created_at + interval '1 minute'
  )
);

create index credential_visibility_consents_subject_latest_idx
  on app.credential_visibility_consents (user_id, decided_at desc, id desc);

alter table app.credential_visibility_consents enable row level security;

create or replace function app.credential_visibility_consents_append_only()
returns trigger
language plpgsql
as $$
begin
  raise exception
    'app.credential_visibility_consents is append-only: %', tg_op;
end;
$$;

create trigger credential_visibility_consents_no_update
  before update on app.credential_visibility_consents
  for each row execute function app.credential_visibility_consents_append_only();

create trigger credential_visibility_consents_no_delete
  before delete on app.credential_visibility_consents
  for each row execute function app.credential_visibility_consents_append_only();

create or replace function app.credential_visibility_requires_consent()
returns trigger
language plpgsql
as $$
declare
  v_latest app.credential_visibility_decision;
begin
  if new.show_badges then
    select c.decision into v_latest
      from app.credential_visibility_consents c
     where c.user_id = new.user_id
     order by c.decided_at desc, c.id desc
     limit 1;
    if v_latest is distinct from 'shown' then
      raise exception
        'app.credential_visibility: show_badges requires a recorded shown consent';
    end if;
  end if;
  return new;
end;
$$;

create trigger credential_visibility_requires_consent
  before insert or update on app.credential_visibility
  for each row execute function app.credential_visibility_requires_consent();
