create table app.dpp_practice_terms_erasures (
  receipt_owner_user_id uuid primary key references app.auth_subjects(user_id),
  account_closed_at timestamptz not null
);
alter table app.dpp_practice_terms_erasures enable row level security;

create function app.dpp_practice_terms_marker_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  if current_setting('app.dpp_practice_terms_erasure_owner',true)
       is distinct from new.receipt_owner_user_id::text then
    raise exception 'dpp_practice_terms_erasure_context_required';
  end if;
  if new.account_closed_at>clock_timestamp() then
    raise exception 'dpp_practice_terms_closure_invalid';
  end if;
  if coalesce(current_setting('app.dpp_practice_terms_restore',true),'')<>'on'
     and not exists(
       select 1 from app.auth_subjects s
       where s.user_id=new.receipt_owner_user_id
         and s.deletion_state::text in ('tombstoned','anonymized')
         and coalesce(s.tombstoned_at,s.anonymized_at)=new.account_closed_at
     ) then
    raise exception 'dpp_practice_terms_account_not_closed';
  end if;
  return new;
end $$;

create trigger dpp_practice_terms_marker_insert
before insert on app.dpp_practice_terms_erasures
for each row execute function app.dpp_practice_terms_marker_guard();
create trigger dpp_practice_terms_marker_frozen
before update or delete on app.dpp_practice_terms_erasures
for each row execute function app.dpp_immutable();

create function app.dpp_practice_terms_command_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  if tg_op='INSERT' then
    if new.domain='practice' and new.operation='booking_accept'
       and (
         exists(select 1 from app.dpp_practice_terms_erasures e
                where e.receipt_owner_user_id=new.actor_subject_id)
         or not exists(select 1 from app.auth_subjects s
                       where s.user_id=new.actor_subject_id
                         and s.deletion_state::text='active')
       ) then
      raise exception 'dpp_practice_terms_receipt_closed';
    end if;
    return new;
  end if;
  if tg_op='DELETE' and old.domain='practice'
     and old.operation='booking_accept'
     and current_setting('app.dpp_practice_terms_erasure_owner',true)
           =old.actor_subject_id::text
     and exists(select 1 from app.dpp_practice_terms_erasures e
                where e.receipt_owner_user_id=old.actor_subject_id) then
    return old;
  end if;
  raise exception 'dpp_immutable_evidence';
end $$;

drop trigger dpp_frozen on app.dpp_commands;
create trigger dpp_frozen before insert or update or delete on app.dpp_commands
for each row execute function app.dpp_practice_terms_command_guard();

create function app.dpp_erase_practice_terms_receipts(
  p_owner uuid,p_account_closed_at timestamptz default null
) returns bigint language plpgsql security definer
set search_path=pg_catalog,app as $$
declare
  s record;
  v_closed_at timestamptz;
  v_existing_at timestamptz;
  v_previous_context text;
  v_removed bigint;
  v_restore boolean;
begin
  select deletion_state::text,tombstoned_at,anonymized_at into s
  from app.auth_subjects where user_id=p_owner for update;
  if not found then raise exception 'dpp_practice_terms_subject_missing'; end if;
  v_restore:=coalesce(current_setting('app.dpp_practice_terms_restore',true),'')='on';
  if not v_restore and s.deletion_state not in ('tombstoned','anonymized') then
    raise exception 'dpp_practice_terms_account_not_closed';
  end if;
  v_closed_at:=case when v_restore then p_account_closed_at
                    else coalesce(s.tombstoned_at,s.anonymized_at) end;
  if v_closed_at is null or v_closed_at>clock_timestamp() then
    raise exception 'dpp_practice_terms_closure_invalid';
  end if;
  if not v_restore and p_account_closed_at is not null
     and p_account_closed_at<>v_closed_at then
    raise exception 'dpp_practice_terms_closure_mismatch';
  end if;
  select account_closed_at into v_existing_at
  from app.dpp_practice_terms_erasures where receipt_owner_user_id=p_owner;
  if found and v_existing_at<>v_closed_at then
    raise exception 'dpp_practice_terms_closure_mismatch';
  end if;
  v_previous_context:=coalesce(current_setting('app.dpp_practice_terms_erasure_owner',true),'');
  perform set_config('app.dpp_practice_terms_erasure_owner',p_owner::text,true);
  insert into app.dpp_practice_terms_erasures(receipt_owner_user_id,account_closed_at)
    values(p_owner,v_closed_at) on conflict(receipt_owner_user_id) do nothing;
  delete from app.dpp_commands
    where actor_subject_id=p_owner and domain='practice' and operation='booking_accept';
  get diagnostics v_removed=row_count;
  perform set_config('app.dpp_practice_terms_erasure_owner',v_previous_context,true);
  return v_removed;
exception when others then
  perform set_config('app.dpp_practice_terms_erasure_owner',coalesce(v_previous_context,''),true);
  raise;
end $$;

create function app.dpp_capture_practice_terms_account_erasure() returns trigger
language plpgsql security definer set search_path=pg_catalog,app as $$
begin
  if exists(select 1 from app.dpp_commands c
            where c.actor_subject_id=new.user_id and c.domain='practice'
              and c.operation='booking_accept')
     or exists(select 1 from app.dpp_practice_terms_erasures e
               where e.receipt_owner_user_id=new.user_id) then
    perform app.dpp_erase_practice_terms_receipts(new.user_id);
  end if;
  return new;
end $$;

create trigger dpp_practice_terms_account_erasure
after update of deletion_state on app.auth_subjects
for each row when (new.deletion_state::text in ('tombstoned','anonymized'))
execute function app.dpp_capture_practice_terms_account_erasure();

revoke all on app.dpp_practice_terms_erasures from public,anon,authenticated,service_role;
revoke all on function app.dpp_practice_terms_marker_guard() from public,anon,authenticated,service_role;
revoke all on function app.dpp_practice_terms_command_guard() from public,anon,authenticated,service_role;
revoke all on function app.dpp_erase_practice_terms_receipts(uuid,timestamptz) from public,anon,authenticated,service_role;
revoke all on function app.dpp_capture_practice_terms_account_erasure() from public,anon,authenticated,service_role;
