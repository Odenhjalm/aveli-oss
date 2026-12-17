alter table app.pro_review_decisions
  alter column authority_event_id drop not null,
  add column review_basis text not null default 'special_grant'
    constraint pro_review_decisions_review_basis_check
    check (review_basis in ('special_grant','course_teacher','credential_holder')),
  add column basis_credential_id uuid references app.credentials(id),
  add constraint pro_review_decisions_basis_shape_check check (
    (review_basis='special_grant' and authority_event_id is not null and basis_credential_id is null) or
    (review_basis='course_teacher' and authority_event_id is null and basis_credential_id is null) or
    (review_basis='credential_holder' and authority_event_id is null and basis_credential_id is not null)),
  add constraint pro_review_decisions_automatic_scope_check
    check (review_basis='special_grant' or outcome in ('approve','reject'));
create index pro_review_decisions_basis_credential_id_idx on app.pro_review_decisions(basis_credential_id);

alter table app.pro_review_admissions
  alter column authority_event_id drop not null,
  add column review_basis text not null default 'special_grant'
    constraint pro_review_admissions_review_basis_check
    check (review_basis in ('special_grant','course_teacher','credential_holder')),
  add column basis_credential_id uuid references app.credentials(id),
  add constraint pro_review_admissions_basis_shape_check check (
    (review_basis='special_grant' and authority_event_id is not null and basis_credential_id is null) or
    (review_basis='course_teacher' and authority_event_id is null and basis_credential_id is null) or
    (review_basis='credential_holder' and authority_event_id is null and basis_credential_id is not null)),
  add constraint pro_review_admissions_automatic_scope_check
    check (review_basis='special_grant' or projection_kind in ('application_summary','application_detail'));
create index pro_review_admissions_basis_credential_id_idx on app.pro_review_admissions(basis_credential_id);

create function app.dpp_pro_shared_family_credential(p_reviewer uuid, p_subject uuid)
returns uuid language sql stable set search_path = pg_catalog, app as $$
  select c.id from app.credentials c
   where c.user_id = p_reviewer and p_reviewer <> p_subject
     and c.status = 'active'::app.credential_status
     and (exists (select 1 from app.course_enrollments e join app.courses k on k.id = e.course_id
                   where e.user_id = p_subject and e.enrollment_origin::text <> 'reach_only'
                     and k.course_group_id = c.course_family_id)
       or exists (select 1 from app.assessment_attempts a join app.assessment_versions v on v.id = a.version_id
                    join app.assessments x on x.id = v.assessment_id
                   where a.user_id = p_subject and x.scope::text = 'family'
                     and x.course_family_id = c.course_family_id)
       or exists (select 1 from app.credentials s
                   where s.user_id = p_subject and s.course_family_id = c.course_family_id))
   order by c.issued_at, c.id limit 1
$$;
revoke all on function app.dpp_pro_shared_family_credential(uuid, uuid) from public, anon, authenticated, service_role;

create function app.dpp_pro_review_basis(p_reviewer uuid, p_subject uuid, p_authority uuid)
returns text language plpgsql stable set search_path = pg_catalog, app as $$
declare
  v_teacher boolean := false;
begin
  if p_reviewer is null or p_subject is null or p_reviewer = p_subject then
    return null;
  end if;
  if p_authority is not null then
    if exists (select from app.auth_subjects where user_id = p_reviewer and role::text = 'admin')
       and exists (select from app.pro_review_authority_events g
                    where g.id = p_authority and g.recipient_id = p_reviewer and g.action = 'grant'
                      and not exists (select from app.pro_review_authority_events n where n.previous_event_id = g.id)) then
      return 'special_grant';
    end if;
    return null;
  end if;
  begin
    v_teacher := app.dpp_pro_has_teacher_conflict(p_reviewer, p_subject);
  exception when raise_exception then
    if sqlerrm <> 'pro_conflict_source_unknown' then
      raise;
    end if;
  end;
  if v_teacher then
    return 'course_teacher';
  end if;
  if app.dpp_pro_shared_family_credential(p_reviewer, p_subject) is not null then
    return 'credential_holder';
  end if;
  return null;
end;
$$;
revoke all on function app.dpp_pro_review_basis(uuid, uuid, uuid) from public, anon, authenticated, service_role;

create function app.dpp_pro_review_admission_guard() returns trigger
language plpgsql set search_path = pg_catalog, app as $$
begin
  perform app.dpp_lock_subjects(array[new.reviewer_id, new.subject_id]);
  if not app.dpp_subject_active(new.reviewer_id)
     or new.review_basis is distinct from app.dpp_pro_review_basis(new.reviewer_id, new.subject_id, new.authority_event_id)
     or (new.review_basis = 'credential_holder'
         and new.basis_credential_id is distinct from app.dpp_pro_shared_family_credential(new.reviewer_id, new.subject_id)) then
    raise exception 'pc_read_authority_required';
  end if;
  return new;
end;
$$;
revoke all on function app.dpp_pro_review_admission_guard() from public, anon, authenticated, service_role;
create or replace trigger pro_review_admission_guard before insert on app.pro_review_admissions
  for each row execute function app.dpp_pro_review_admission_guard();

do $pro_review_bases$
declare
  definition text := pg_get_functiondef('app.dpp_pc_decision_guard()'::regprocedure);
  prior constant text := $prior$  if not app.dpp_subject_active(new.user_id) or not app.dpp_subject_active(new.reviewer_id) or not exists(select from app.auth_subjects where user_id=new.reviewer_id and role::text='admin') then raise exception 'pro_review_not_authorized'; end if;
  select e.id into v_last from app.pro_review_authority_events e where e.recipient_id=new.reviewer_id and e.action='grant' and not exists(select from app.pro_review_authority_events s where s.previous_event_id=e.id);
  if v_last is distinct from new.authority_event_id then raise exception 'pro_review_not_authorized'; end if;
  if app.dpp_pro_has_teacher_conflict(new.reviewer_id,new.user_id) then raise exception 'pro_reviewer_conflict'; end if;$prior$;
  revised constant text := $revised$  if not app.dpp_subject_active(new.user_id) or not app.dpp_subject_active(new.reviewer_id) then raise exception 'pro_review_not_authorized'; end if;
  if new.review_basis is distinct from app.dpp_pro_review_basis(new.reviewer_id,new.user_id,new.authority_event_id) then raise exception 'pro_review_not_authorized'; end if;
  if new.review_basis='credential_holder' and new.basis_credential_id is distinct from app.dpp_pro_shared_family_credential(new.reviewer_id,new.user_id) then raise exception 'pro_review_not_authorized'; end if;$revised$;
begin
  if length(definition) - length(replace(definition, prior, '')) <> length(prior) then
    raise exception 'unexpected Pro decision guard predecessor';
  end if;
  execute replace(definition, prior, revised);
end;
$pro_review_bases$;
