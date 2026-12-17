do $connect_decision_guard_errata$
declare
  v_source text;
  v_before constant text := $before$  if tg_table_name='connect_reviews' and not exists(select from app.connect_dormancy_events where id=new.dormancy_event_id and binding_id=new.binding_id and action='start') then raise exception 'connect_dormancy_mismatch'; end if;
  if tg_table_name='connect_account_decisions' and not exists(select from app.connect_closure_cases where id=new.case_id and binding_id=new.binding_id and closed_at is null) then raise exception 'connect_case_mismatch'; end if;$before$;
  v_after constant text := $after$  if tg_table_name='connect_reviews' then
   if not exists(select from app.connect_dormancy_events where id=new.dormancy_event_id and binding_id=new.binding_id and action='start') then raise exception 'connect_dormancy_mismatch'; end if;
  end if;
  if tg_table_name='connect_account_decisions' then
   if not exists(select from app.connect_closure_cases where id=new.case_id and binding_id=new.binding_id and closed_at is null) then raise exception 'connect_case_mismatch'; end if;
  end if;$after$;
begin
  select pg_get_functiondef('app.dpp_pc_decision_guard()'::regprocedure) into v_source;

  if (length(v_source) - length(replace(v_source, v_before, ''))) <> length(v_before)
     or position(v_after in v_source) <> 0 then
    raise exception 'connect decision guard errata requires the exact unmodified predecessor branch';
  end if;

  execute replace(v_source, v_before, v_after);
end $connect_decision_guard_errata$;
