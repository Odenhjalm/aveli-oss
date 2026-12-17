-- Select a review order by the content digest of the synthetic Pro policy.

create function app.dpp_pro_terms_review_order(p_document_sha256 text)
returns text language sql immutable set search_path = pg_catalog as $$
  select case p_document_sha256
    when '9b219dbf55faef9726a0ca0f2cea042deb58b39abb8b5312fa20cdbc07925747' then 'terms_v1_special_grant_only'
    when '55bba90ff0b749565d8b44205f92e2aab2e98b5ac7f362d8a71d63f80726f6e2' then 'terms_v2_three_bases'
  end
$$;
revoke all on function app.dpp_pro_terms_review_order(text) from public, anon, authenticated, service_role;

create function app.dpp_pro_application_review_basis(p_reviewer uuid, p_application uuid, p_authority uuid)
returns text language plpgsql stable set search_path = pg_catalog, app as $$
declare
  v_subject uuid;
  v_order text;
  v_basis text;
  v_teacher boolean;
begin
  if p_reviewer is null or p_application is null then
    return null;
  end if;
  select a.user_id into v_subject from app.pro_applications a where a.id = p_application;
  if v_subject is null or v_subject = p_reviewer then
    return null;
  end if;
  select app.dpp_pro_terms_review_order(t.document_sha256) into v_order
    from app.pro_terms_acceptances t
   where t.application_id = p_application
   order by t.accepted_at desc, t.id desc
   limit 1;
  if v_order is null then
    return null;
  end if;
  v_basis := app.dpp_pro_review_basis(p_reviewer, v_subject, p_authority);
  if v_order = 'terms_v2_three_bases' then
    return v_basis;
  end if;
  if v_basis is distinct from 'special_grant' then
    return null;
  end if;
  begin
    v_teacher := app.dpp_pro_has_teacher_conflict(p_reviewer, v_subject);
  exception when raise_exception then
    if sqlerrm <> 'pro_conflict_source_unknown' then
      raise;
    end if;
    return null;
  end;
  if v_teacher then
    return null;
  end if;
  return 'special_grant';
end;
$$;
revoke all on function app.dpp_pro_application_review_basis(uuid, uuid, uuid) from public, anon, authenticated, service_role;

create or replace function app.dpp_pro_review_admission_guard() returns trigger
language plpgsql set search_path = pg_catalog, app as $$
begin
  perform app.dpp_lock_subjects(array[new.reviewer_id, new.subject_id]);
  if new.projection_kind in ('application_summary', 'application_detail') and new.application_id is null then
    raise exception 'pc_read_authority_required';
  end if;
  if not app.dpp_subject_active(new.reviewer_id)
     or new.review_basis is distinct from (case when new.application_id is null
          then app.dpp_pro_review_basis(new.reviewer_id, new.subject_id, new.authority_event_id)
          else app.dpp_pro_application_review_basis(new.reviewer_id, new.application_id, new.authority_event_id) end)
     or (new.review_basis = 'credential_holder'
         and new.basis_credential_id is distinct from app.dpp_pro_shared_family_credential(new.reviewer_id, new.subject_id)) then
    raise exception 'pc_read_authority_required';
  end if;
  return new;
end;
$$;

do $pro_review_terms_version$
declare
  definition text := pg_get_functiondef('app.dpp_pc_decision_guard()'::regprocedure);
  prior constant text := $prior$  if new.review_basis is distinct from app.dpp_pro_review_basis(new.reviewer_id,new.user_id,new.authority_event_id) then raise exception 'pro_review_not_authorized'; end if;$prior$;
  revised constant text := $revised$  if new.outcome in ('approve','reject') and new.application_id is null then raise exception 'pro_review_not_authorized'; end if;
  if new.review_basis is distinct from (case when new.application_id is null then app.dpp_pro_review_basis(new.reviewer_id,new.user_id,new.authority_event_id) else app.dpp_pro_application_review_basis(new.reviewer_id,new.application_id,new.authority_event_id) end) then raise exception 'pro_review_not_authorized'; end if;$revised$;
begin
  if length(definition) - length(replace(definition, prior, '')) <> length(prior) then
    raise exception 'unexpected Pro decision guard predecessor';
  end if;
  execute replace(definition, prior, revised);
end;
$pro_review_terms_version$;
