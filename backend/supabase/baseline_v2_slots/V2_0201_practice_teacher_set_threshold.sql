alter table app.dpp_requirement_drafts
  drop constraint dpp_requirement_drafts_policy_kind_check,
  drop constraint dpp_requirement_drafts_check,
  add constraint dpp_requirement_drafts_policy_kind_check
    check (policy_kind in ('legacy_unique_recipients','three_diploma_peers_or_one_teacher','teacher_set_recipients')),
  add constraint dpp_requirement_drafts_check check (
    (policy_kind='legacy_unique_recipients' and minimum_unique_recipients is not null and minimum_unique_recipients>0)
    or (policy_kind='three_diploma_peers_or_one_teacher' and minimum_unique_recipients is null)
    or (policy_kind='teacher_set_recipients' and minimum_unique_recipients is not null
        and minimum_unique_recipients between 1 and 10));
alter table app.dpp_requirement_versions
  drop constraint dpp_requirement_versions_policy_kind_check,
  drop constraint dpp_requirement_versions_check,
  add constraint dpp_requirement_versions_policy_kind_check
    check (policy_kind in ('legacy_unique_recipients','three_diploma_peers_or_one_teacher','teacher_set_recipients')),
  add constraint dpp_requirement_versions_check check (
    (policy_kind='legacy_unique_recipients' and minimum_unique_recipients is not null and minimum_unique_recipients>0)
    or (policy_kind='three_diploma_peers_or_one_teacher' and minimum_unique_recipients is null)
    or (policy_kind='teacher_set_recipients' and minimum_unique_recipients is not null
        and minimum_unique_recipients between 1 and 10));

create table app.dpp_practice_teacher_approvals (
  id uuid primary key default gen_random_uuid(),
  round_id uuid not null unique references app.dpp_qualification_rounds(id),
  pin_id uuid not null references app.dpp_requirement_pins(id),
  teacher_subject_id uuid not null references app.auth_subjects(user_id),
  evidence_id uuid not null references app.dpp_qualified_practice_evidence(id),
  command_id uuid not null unique,
  approved_at timestamptz not null default clock_timestamp()
);
create index dpp_practice_teacher_approvals_pin_idx on app.dpp_practice_teacher_approvals(pin_id);
create index dpp_practice_teacher_approvals_teacher_idx on app.dpp_practice_teacher_approvals(teacher_subject_id);
create index dpp_practice_teacher_approvals_evidence_idx on app.dpp_practice_teacher_approvals(evidence_id);

create function app.dpp_guard_practice_teacher_approval() returns trigger
language plpgsql set search_path = pg_catalog, app as $$
declare
  p app.dpp_requirement_pins%rowtype;
  v app.dpp_requirement_versions%rowtype;
  e app.dpp_qualified_practice_evidence%rowtype;
begin
  select * into p from app.dpp_requirement_pins where id = new.pin_id;
  select * into v from app.dpp_requirement_versions where id = p.version_id;
  select * into e from app.dpp_qualified_practice_evidence where id = new.evidence_id;
  perform app.dpp_lock_subjects(array[p.subject_id, new.teacher_subject_id]);
  if p.round_id is distinct from new.round_id or v.policy_kind is distinct from 'teacher_set_recipients' then
    raise exception 'dpp_teacher_approval_policy_mismatch';
  end if;
  if new.teacher_subject_id = p.subject_id or not exists (
      select 1 from app.course_families f join app.auth_subjects s on s.user_id = f.teacher_id
       where f.id = p.family_id and f.teacher_id = new.teacher_subject_id
         and s.role::text = 'teacher' and s.deletion_state::text = 'active') then
    raise exception 'dpp_teacher_approval_not_family_teacher';
  end if;
  if (e.round_id, e.pin_id) is distinct from (new.round_id, new.pin_id) or e.branch not in ('diploma_peers','teacher') then
    raise exception 'dpp_teacher_approval_evidence_missing';
  end if;
  return new;
end;
$$;
create trigger dpp_teacher_approval_source before insert on app.dpp_practice_teacher_approvals
  for each row execute function app.dpp_guard_practice_teacher_approval();
create trigger dpp_frozen before delete or update on app.dpp_practice_teacher_approvals
  for each row execute function app.dpp_immutable();
alter table app.dpp_practice_teacher_approvals enable row level security;
revoke all on app.dpp_practice_teacher_approvals from public, anon, authenticated;
grant select, insert, update, delete on app.dpp_practice_teacher_approvals to service_role;

create function app.dpp_teacher_set_practice_fulfilled(p_credential uuid, p_round uuid, p_family uuid, p_minimum integer)
returns boolean language sql stable set search_path = pg_catalog, app as $$
  select (select count(distinct e.recipient_subject_id) from app.dpp_issuance_branch_evidence e
           where e.credential_id = p_credential and e.branch in ('diploma_peers','teacher')) >= p_minimum
      or exists (select 1 from app.dpp_issuance_branch_evidence e join app.course_families f on f.id = p_family
                  where e.credential_id = p_credential and e.branch = 'teacher' and e.recipient_subject_id = f.teacher_id)
      or (exists (select 1 from app.dpp_practice_teacher_approvals a where a.round_id = p_round)
          and exists (select 1 from app.dpp_issuance_branch_evidence e
                       where e.credential_id = p_credential and e.branch in ('diploma_peers','teacher')))
$$;
revoke all on function app.dpp_teacher_set_practice_fulfilled(uuid, uuid, uuid, integer), app.dpp_guard_practice_teacher_approval()
  from public, anon, authenticated;
grant execute on function app.dpp_teacher_set_practice_fulfilled(uuid, uuid, uuid, integer), app.dpp_guard_practice_teacher_approval()
  to service_role;

do $practice_evidence_policy$
declare
  definition text := pg_get_functiondef('app.dpp_guard_response_sources()'::regprocedure);
  prior constant text := $prior$if v.policy_kind<>'three_diploma_peers_or_one_teacher' then raise exception 'dpp_qualification_policy_mismatch';end if;$prior$;
  revised constant text := $revised$if v.policy_kind not in ('three_diploma_peers_or_one_teacher','teacher_set_recipients') then raise exception 'dpp_qualification_policy_mismatch';end if;$revised$;
begin
  if length(definition) - length(replace(definition, prior, '')) <> length(prior) then
    raise exception 'unexpected practice evidence guard predecessor';
  end if;
  execute replace(definition, prior, revised);
end;
$practice_evidence_policy$;

do $practice_issuance_threshold$
declare
  definition text := pg_get_functiondef('app.dpp_check_issued_branch_threshold()'::regprocedure);
  prior constant text := $prior$or (v.policy_kind='three_diploma_peers_or_one_teacher' and peer_count<3 and teacher_count<1) then$prior$;
  revised constant text := $revised$or (v.policy_kind='three_diploma_peers_or_one_teacher' and peer_count<3 and teacher_count<1) or (v.policy_kind='teacher_set_recipients' and not app.dpp_teacher_set_practice_fulfilled(new.credential_id,new.round_id,v.family_id,v.minimum_unique_recipients)) then$revised$;
begin
  if length(definition) - length(replace(definition, prior, '')) <> length(prior) then
    raise exception 'unexpected practice issuance threshold predecessor';
  end if;
  execute replace(definition, prior, revised);
end;
$practice_issuance_threshold$;
