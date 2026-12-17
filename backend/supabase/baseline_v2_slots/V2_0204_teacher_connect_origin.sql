alter table app.connect_creations drop constraint connect_creations_origin_check;
alter table app.connect_creations add constraint connect_creations_origin_check check(origin in ('ja_fact','probe','teacher_request'));
alter table app.connect_creations drop constraint connect_creations_check;
alter table app.connect_creations add constraint connect_creations_check check(
 (origin='ja_fact' and yes_event_id is not null and probe_operation_ref is null)
 or (origin='probe' and yes_event_id is null and probe_operation_ref is not null)
 or (origin='teacher_request' and yes_event_id is null and probe_operation_ref is null));
alter table app.connect_account_bindings drop constraint connect_account_bindings_origin_check;
alter table app.connect_account_bindings add constraint connect_account_bindings_origin_check check(origin in ('ja_fact','probe','teacher_request'));
alter table app.connect_account_bindings drop constraint connect_account_bindings_check;
alter table app.connect_account_bindings add constraint connect_account_bindings_check check(
 (origin='ja_fact' and yes_event_id is not null and yes_occurred_at is not null)
 or (origin in ('probe','teacher_request') and yes_event_id is null and yes_occurred_at is null));
alter table app.connect_link_commands drop constraint connect_link_commands_context_check;
alter table app.connect_link_commands add constraint connect_link_commands_context_check check(context in ('result','requirements','diploma_view','teacher_settings'));

do $teacher_origin$
declare
 definition text := pg_get_functiondef('app.dpp_connect_source_guard()'::regprocedure);
 prior constant text := $prior$ if tg_table_name='connect_creations' then$prior$;
 revised constant text := $revised$ if tg_table_name='connect_creations' then
  if tg_op='INSERT' and new.origin='teacher_request' then
   perform app.dpp_lock_subjects(array[new.user_id]);
   if not exists(select from app.auth_subjects where user_id=new.user_id and role='teacher' and deletion_state='active') then
    raise exception 'connect_teacher_required';
   end if;
  end if;$revised$;
begin
 if length(definition)-length(replace(definition,prior,''))<>length(prior) then
  raise exception 'unexpected Connect source guard predecessor';
 end if;
 execute replace(definition,prior,revised);
end;
$teacher_origin$;
