alter table app.connect_operator_admissions
  alter column authority_event_id drop not null,
  add column read_basis text generated always as
    (case when authority_event_id is null then 'admin_read' else 'decision_grant' end) stored;

create function app.dpp_connect_operator_read_guard() returns trigger
language plpgsql set search_path = pg_catalog, app as $$
declare
  subject_id uuid;
begin
  select b.user_id into strict subject_id from app.connect_account_bindings b where b.id = new.binding_id;
  perform app.dpp_lock_subjects(array[new.operator_id, subject_id]);
  if not app.dpp_subject_active(new.operator_id) then
    raise exception 'pc_read_authority_required';
  end if;
  if new.authority_event_id is null then
    if not exists (select from app.auth_subjects where user_id = new.operator_id and role::text = 'admin') then
      raise exception 'pc_read_authority_required';
    end if;
  elsif not exists (
    select from app.connect_authority_events g
     where g.id = new.authority_event_id and g.recipient_id = new.operator_id and g.action = 'grant'
       and not exists (select from app.connect_authority_events n where n.previous_event_id = g.id)
  ) then
    raise exception 'pc_read_authority_required';
  end if;
  return new;
end;
$$;
revoke all on function app.dpp_connect_operator_read_guard() from public, anon, authenticated, service_role;
create or replace trigger connect_operator_admission_guard before insert on app.connect_operator_admissions
  for each row execute function app.dpp_connect_operator_read_guard();

do $connect_decision$
declare
  definition text := pg_get_functiondef('app.dpp_pc_decision_guard()'::regprocedure);
  prior constant text := 'if not app.dpp_subject_active(new.operator_id) or not exists(select from app.auth_subjects where user_id=new.operator_id and role::text=''admin'') then';
  revised constant text := 'if not app.dpp_subject_active(new.operator_id) then';
begin
  if length(definition) - length(replace(definition, prior, '')) <> length(prior) then
    raise exception 'unexpected Connect decision guard predecessor';
  end if;
  execute replace(definition, prior, revised);
end;
$connect_decision$;

do $connect_registrar$
declare
  definition text := pg_get_functiondef('app.dpp_pc_authority_chain_guard()'::regprocedure);
  prior constant text := 'if not app.dpp_subject_active(new.registered_by) then';
  revised constant text := 'if not app.dpp_subject_active(new.registered_by) or (tg_table_name=''connect_authority_events'' and not exists(select from app.auth_subjects where user_id=new.registered_by and role::text=''admin'')) then';
begin
  if length(definition) - length(replace(definition, prior, '')) <> length(prior) then
    raise exception 'unexpected Connect registration guard predecessor';
  end if;
  execute replace(definition, prior, revised);
end;
$connect_registrar$;
