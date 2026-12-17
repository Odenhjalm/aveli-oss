alter table app.credentials
  add column family_name_at_issuance text,
  add constraint credentials_family_name_at_issuance_not_blank_check
    check (family_name_at_issuance is null or btrim(family_name_at_issuance) <> '');

create function app.credentials_capture_family_name()
returns trigger
language plpgsql
as $$
declare
  v_name text;
begin
  select name into v_name from app.course_families where id = new.course_family_id;
  if not found then
    raise exception using errcode = '23503',
      message = 'credential family name source is missing',
      constraint = 'credentials_course_family_id_fkey';
  end if;
  if new.family_name_at_issuance is not null
     and new.family_name_at_issuance is distinct from v_name then
    raise exception using errcode = '23514',
      message = 'credential family name must match its issuance source',
      constraint = 'credentials_family_name_issuance_source_check';
  end if;
  new.family_name_at_issuance := v_name;
  return new;
end;
$$;

revoke all on function app.canonical_create_course_enrollment(
  uuid, uuid, uuid, app.course_enrollment_source, timestamptz,
  app.course_enrollment_origin
) from public, anon, authenticated;

create trigger credentials_capture_family_name_before_insert
  before insert on app.credentials
  for each row execute function app.credentials_capture_family_name();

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
     or new.issued_by_authority is distinct from old.issued_by_authority
     or new.family_name_at_issuance is distinct from old.family_name_at_issuance then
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
