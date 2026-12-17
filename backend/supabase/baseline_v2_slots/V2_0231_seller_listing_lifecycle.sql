create table app.marketplace_listing_lifecycle_state (
  seller_user_id uuid primary key references app.auth_subjects(user_id) on delete restrict,
  highest_sequence bigint not null check(highest_sequence>=0),
  account_closed_at timestamptz
);
create table app.marketplace_listing_lifecycle_facts (
  choice_id uuid primary key,
  seller_user_id uuid not null references app.auth_subjects(user_id) on delete restrict,
  sequence bigint not null check(sequence>0),
  superseded_at timestamptz,
  purged_at timestamptz,
  unique(seller_user_id,sequence),
  unique(seller_user_id,choice_id)
);
create table app.marketplace_listing_legal_holds (
  id uuid primary key,
  seller_user_id uuid not null,
  choice_id uuid not null,
  decision_ref text not null check(length(decision_ref) between 1 and 500 and decision_ref=btrim(decision_ref)),
  decision_sha256 text not null check(decision_sha256 ~ '^[0-9a-f]{64}$'),
  recorded_by text not null check(length(recorded_by) between 1 and 160 and recorded_by=btrim(recorded_by)),
  placed_at timestamptz not null,
  review_at timestamptz not null check(review_at>placed_at),
  released_at timestamptz,
  release_decision_ref text,
  release_decision_sha256 text,
  released_by text,
  foreign key(seller_user_id,choice_id)
    references app.marketplace_listing_lifecycle_facts(seller_user_id,choice_id) on delete restrict,
  check((released_at is null and release_decision_ref is null
         and release_decision_sha256 is null and released_by is null)
     or (released_at is not null and released_at>=placed_at
         and release_decision_ref is not null and release_decision_sha256 is not null
         and released_by is not null and length(release_decision_ref) between 1 and 500
         and release_decision_ref=btrim(release_decision_ref)
         and release_decision_sha256 ~ '^[0-9a-f]{64}$'
         and length(released_by) between 1 and 160 and released_by=btrim(released_by)))
);
create table app.marketplace_listing_restore_admission (
  singleton boolean primary key default true check(singleton),
  attempt_id uuid not null,
  checkpoint_sha256 text not null check(checkpoint_sha256 ~ '^[0-9a-f]{64}$'),
  captured_at timestamptz not null,
  reconciled_at timestamptz not null check(reconciled_at>=captured_at)
);
alter table app.marketplace_listing_lifecycle_state enable row level security;
alter table app.marketplace_listing_lifecycle_facts enable row level security;
alter table app.marketplace_listing_legal_holds enable row level security;
alter table app.marketplace_listing_restore_admission enable row level security;

create function app.marketplace_listing_lock() returns void
language sql set search_path=pg_catalog,app as $$
  select pg_advisory_xact_lock_shared(hashtextextended('aveli.marketplace_listing.lifecycle.v1',0))
$$;

create function app.marketplace_listing_subject_open(p_seller uuid) returns boolean
language sql stable set search_path=pg_catalog,app as $$
  select app.dpp_subject_active(p_seller)
    and not exists(select 1 from app.marketplace_listing_lifecycle_state
                   where seller_user_id=p_seller and account_closed_at is not null)
$$;

create function app.marketplace_listing_lifecycle_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare owner uuid;
begin
  if coalesce(current_setting('app.marketplace_listing_restore',true),'')='on' then
    if tg_op='DELETE' then return old; else return new; end if;
  end if;
  owner:=case when tg_op='DELETE' then old.seller_user_id else new.seller_user_id end;
  if current_setting('app.marketplace_listing_lifecycle_owner',true) is distinct from owner::text then
    raise exception 'marketplace_listing_lifecycle_context_required';
  end if;
  if tg_table_name='marketplace_listing_lifecycle_state' then
    if tg_op='DELETE' then raise exception 'dpp_immutable_evidence'; end if;
    if new.account_closed_at is not null and not exists(
      select 1 from app.auth_subjects s where s.user_id=owner
      and s.deletion_state::text in ('tombstoned','anonymized')
      and coalesce(s.tombstoned_at,s.anonymized_at)=new.account_closed_at
      and new.account_closed_at<=clock_timestamp()
    ) and not exists(
      select 1 from app.marketplace_listing_lifecycle_state known
      where known.seller_user_id=owner and known.account_closed_at=new.account_closed_at
    ) then raise exception 'marketplace_listing_closure_invalid'; end if;
    if tg_op='UPDATE' and (
      new.seller_user_id is distinct from old.seller_user_id
      or new.highest_sequence<old.highest_sequence
      or (old.account_closed_at is not null
          and new.account_closed_at is distinct from old.account_closed_at)
    ) then raise exception 'dpp_immutable_evidence'; end if;
  elsif tg_table_name='marketplace_listing_lifecycle_facts' then
    if tg_op='UPDATE' and (
      new.choice_id is distinct from old.choice_id
      or new.seller_user_id is distinct from old.seller_user_id
      or new.sequence is distinct from old.sequence
      or (old.superseded_at is not null and new.superseded_at is distinct from old.superseded_at)
      or (old.purged_at is not null and new.purged_at is distinct from old.purged_at)
    ) then raise exception 'dpp_immutable_evidence'; end if;
    if tg_op='DELETE' and (
      not exists(select 1 from app.marketplace_listing_lifecycle_state s
                 where s.seller_user_id=owner and s.account_closed_at is not null
                   and s.account_closed_at+interval '720 hours'<=clock_timestamp())
      or exists(select 1 from app.marketplace_listing_choices c where c.id=old.choice_id)
      or exists(select 1 from app.dpp_commands c where c.actor_subject_id=owner
                and c.domain='marketplace_listing' and c.result_ref=old.choice_id)
      or exists(select 1 from app.marketplace_listing_legal_holds h where h.choice_id=old.choice_id)
    ) then raise exception 'marketplace_listing_suppression_required'; end if;
  elsif tg_table_name='marketplace_listing_legal_holds' then
    if tg_op='INSERT' and not exists(
      select 1 from app.marketplace_listing_choices c
      join app.marketplace_listing_lifecycle_facts f on f.choice_id=c.id
      where c.id=new.choice_id and c.seller_user_id=owner and f.purged_at is null
    ) then raise exception 'marketplace_listing_hold_target_missing'; end if;
    if tg_op='UPDATE' and (
      (to_jsonb(new)-array['released_at','release_decision_ref','release_decision_sha256','released_by'])
        is distinct from
      (to_jsonb(old)-array['released_at','release_decision_ref','release_decision_sha256','released_by'])
      or old.released_at is not null or new.released_at is null
    ) then raise exception 'dpp_immutable_evidence'; end if;
    if tg_op='DELETE' and (
      old.released_at is null
      or not exists(select 1 from app.marketplace_listing_lifecycle_facts f
                    where f.choice_id=old.choice_id and f.purged_at is not null)
    ) then raise exception 'marketplace_listing_hold_required'; end if;
  else
    raise exception 'marketplace_listing_lifecycle_scope_invalid';
  end if;
  if tg_op='DELETE' then return old; else return new; end if;
end $$;

create function app.marketplace_listing_admission_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  if coalesce(current_setting('app.marketplace_listing_restore',true),'')<>'on'
     or tg_op='DELETE'
     or current_setting('app.marketplace_listing_restore_attempt',true)
          is distinct from new.attempt_id::text then
    raise exception 'marketplace_listing_restore_context_required';
  end if;
  return new;
end $$;

create trigger marketplace_listing_state_guard before insert or update or delete
on app.marketplace_listing_lifecycle_state
for each row execute function app.marketplace_listing_lifecycle_guard();
create trigger marketplace_listing_fact_guard before insert or update or delete
on app.marketplace_listing_lifecycle_facts
for each row execute function app.marketplace_listing_lifecycle_guard();
create trigger marketplace_listing_hold_guard before insert or update or delete
on app.marketplace_listing_legal_holds
for each row execute function app.marketplace_listing_lifecycle_guard();
create trigger marketplace_listing_admission_guard before insert or update or delete
on app.marketplace_listing_restore_admission
for each row execute function app.marketplace_listing_admission_guard();

create function app.marketplace_listing_sync(p_seller uuid) returns void
language plpgsql security definer set search_path=pg_catalog,app as $$
declare
  previous_context text:=coalesce(current_setting('app.marketplace_listing_lifecycle_owner',true),'');
  closed_at timestamptz;
  prior_closed timestamptz;
  high bigint;
begin
  perform app.marketplace_listing_lock();
  perform app.dpp_lock_subjects(array[p_seller]);
  select case when deletion_state::text in ('tombstoned','anonymized')
              then coalesce(tombstoned_at,anonymized_at) end into closed_at
    from app.auth_subjects where user_id=p_seller;
  if closed_at>clock_timestamp() then raise exception 'marketplace_listing_closure_invalid'; end if;
  select account_closed_at into prior_closed from app.marketplace_listing_lifecycle_state
    where seller_user_id=p_seller;
  if prior_closed is not null and closed_at is not null and prior_closed<>closed_at then
    raise exception 'marketplace_listing_closure_mismatch';
  end if;
  select coalesce(max(sequence),0) into high from app.marketplace_listing_choices
    where seller_user_id=p_seller;
  perform set_config('app.marketplace_listing_lifecycle_owner',p_seller::text,true);
  insert into app.marketplace_listing_lifecycle_state(seller_user_id,highest_sequence,account_closed_at)
    values(p_seller,high,coalesce(prior_closed,closed_at))
    on conflict(seller_user_id) do update
      set highest_sequence=greatest(app.marketplace_listing_lifecycle_state.highest_sequence,excluded.highest_sequence),
          account_closed_at=coalesce(app.marketplace_listing_lifecycle_state.account_closed_at,excluded.account_closed_at)
      where app.marketplace_listing_lifecycle_state.highest_sequence<excluded.highest_sequence
         or (app.marketplace_listing_lifecycle_state.account_closed_at is null and excluded.account_closed_at is not null);
  insert into app.marketplace_listing_lifecycle_facts(choice_id,seller_user_id,sequence,superseded_at)
    select id,seller_user_id,sequence,lead(decided_at) over(order by sequence)
    from app.marketplace_listing_choices where seller_user_id=p_seller
    on conflict(choice_id) do nothing;
  with following as (
    select id,lead(decided_at) over(order by sequence) as superseded_at
    from app.marketplace_listing_choices where seller_user_id=p_seller
  )
  update app.marketplace_listing_lifecycle_facts f set superseded_at=n.superseded_at
    from following n where f.choice_id=n.id and f.superseded_at is null
      and n.superseded_at is not null and f.purged_at is null;
  if exists(
    select 1 from app.marketplace_listing_choices c
    join app.marketplace_listing_lifecycle_facts f on f.choice_id=c.id
    where c.seller_user_id=p_seller and
      (f.seller_user_id<>p_seller or f.sequence<>c.sequence or f.purged_at is not null)
  ) then raise exception 'marketplace_listing_lifecycle_binding_invalid'; end if;
  perform set_config('app.marketplace_listing_lifecycle_owner',previous_context,true);
exception when others then
  perform set_config('app.marketplace_listing_lifecycle_owner',previous_context,true);
  raise;
end $$;

create or replace function app.marketplace_listing_choice_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare previous_id uuid; previous_sequence bigint; high bigint;
begin
  perform app.marketplace_listing_lock();
  perform app.dpp_lock_subjects(array[new.seller_user_id]);
  if coalesce(current_setting('app.marketplace_listing_restore',true),'')='on' then
    if not exists(
      select 1 from app.marketplace_listing_lifecycle_facts f
      where f.choice_id=new.id and f.seller_user_id=new.seller_user_id
        and f.sequence=new.sequence and f.purged_at is null
    ) then raise exception 'marketplace_listing_restore_choice_invalid'; end if;
    return new;
  end if;
  if not app.marketplace_listing_subject_open(new.seller_user_id) then
    raise exception 'marketplace_listing_subject_inactive';
  end if;
  perform app.marketplace_listing_sync(new.seller_user_id);
  select id,sequence into previous_id,previous_sequence
    from app.marketplace_listing_choices where seller_user_id=new.seller_user_id
    order by sequence desc limit 1;
  select highest_sequence into high from app.marketplace_listing_lifecycle_state
    where seller_user_id=new.seller_user_id;
  if new.previous_choice_id is distinct from previous_id
     or coalesce(previous_sequence,0)<>high then
    raise exception 'marketplace_listing_stale_revision';
  end if;
  if exists(select 1 from app.marketplace_listing_lifecycle_facts where choice_id=new.id) then
    raise exception 'marketplace_listing_revision_used';
  end if;
  new.sequence:=high+1;
  new.decided_at:=clock_timestamp();
  return new;
end $$;

create function app.marketplace_listing_choice_lifecycle() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  if coalesce(current_setting('app.marketplace_listing_restore',true),'')<>'on' then
    perform app.marketplace_listing_sync(new.seller_user_id);
  end if;
  return new;
end $$;
create trigger marketplace_listing_choice_lifecycle after insert on app.marketplace_listing_choices
for each row execute function app.marketplace_listing_choice_lifecycle();

create or replace function app.marketplace_listing_command_scope_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  if new.domain<>'marketplace_listing' then return new; end if;
  perform app.marketplace_listing_lock();
  perform app.dpp_lock_subjects(array[new.actor_subject_id]);
  if coalesce(current_setting('app.marketplace_listing_restore',true),'')<>'on'
     and not app.marketplace_listing_subject_open(new.actor_subject_id) then
    raise exception 'marketplace_listing_subject_inactive';
  end if;
  if new.target_ref is distinct from new.actor_subject_id or new.family_id is not null
     or new.operation not in ('listing_choice_save','listing_choice_withdraw')
     or new.binding_kind is distinct from 'keyed_hmac_sha256'
     or new.protected_binding is null or octet_length(new.protected_binding)<>32
     or new.bound_revision_ref is not null or new.result_ref is null
     or (new.operation='listing_choice_save' and new.outcome_code<>'saved')
     or (new.operation='listing_choice_withdraw' and new.outcome_code<>'withdrawn') then
    raise exception 'marketplace_listing_command_scope_invalid';
  end if;
  if coalesce(current_setting('app.marketplace_listing_restore',true),'')<>'on' then
    if exists(select 1 from app.marketplace_listing_lifecycle_facts
              where choice_id=new.result_ref and purged_at is not null) then
      raise exception 'marketplace_listing_revision_purged';
    end if;
    new.recorded_at:=clock_timestamp();
  end if;
  return new;
end $$;

create or replace function app.marketplace_listing_assert_binding(p_seller uuid,p_command uuid)
returns void language plpgsql set search_path=pg_catalog,app as $$
declare selected app.marketplace_listing_choices%rowtype; receipt app.dpp_commands%rowtype;
begin
  select * into receipt from app.dpp_commands
    where actor_subject_id=p_seller and command_id=p_command;
  if not found then raise exception 'marketplace_listing_command_required'; end if;
  if receipt.domain is distinct from 'marketplace_listing'
     or receipt.target_ref is distinct from p_seller or receipt.family_id is not null
     or receipt.binding_kind is distinct from 'keyed_hmac_sha256'
     or receipt.protected_binding is null or octet_length(receipt.protected_binding)<>32
     or receipt.bound_revision_ref is not null or receipt.result_ref is null
     or receipt.operation not in ('listing_choice_save','listing_choice_withdraw')
     or (receipt.operation='listing_choice_save' and receipt.outcome_code<>'saved')
     or (receipt.operation='listing_choice_withdraw' and receipt.outcome_code<>'withdrawn') then
    raise exception 'marketplace_listing_binding_invalid';
  end if;
  select * into selected from app.marketplace_listing_choices
    where seller_user_id=p_seller and command_id=p_command;
  if not found then
    if exists(select 1 from app.marketplace_listing_lifecycle_facts f
              where f.choice_id=receipt.result_ref and f.seller_user_id=p_seller
                and f.purged_at is not null) then return; end if;
    raise exception 'marketplace_listing_choice_required';
  end if;
  if receipt.result_ref is distinct from selected.id
     or (receipt.operation='listing_choice_withdraw' and selected.choice) then
    raise exception 'marketplace_listing_binding_invalid';
  end if;
end $$;

create function app.marketplace_listing_choice_frozen_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  if tg_op='DELETE' and coalesce(current_setting('app.marketplace_listing_restore',true),'')='on' then
    return old;
  end if;
  if tg_op='DELETE'
     and current_setting('app.marketplace_listing_lifecycle_owner',true)=old.seller_user_id::text
     and exists(
       select 1 from app.marketplace_listing_lifecycle_facts f
       join app.marketplace_listing_lifecycle_state s using(seller_user_id)
       where f.choice_id=old.id and f.purged_at is not null
         and least(f.superseded_at,s.account_closed_at)+interval '720 hours'<=clock_timestamp()
     )
     and not exists(select 1 from app.marketplace_listing_legal_holds h
                    where h.choice_id=old.id and h.released_at is null) then return old; end if;
  raise exception 'dpp_immutable_evidence';
end $$;
drop trigger marketplace_listing_choices_frozen on app.marketplace_listing_choices;
create trigger marketplace_listing_choices_frozen before update or delete
on app.marketplace_listing_choices
for each row execute function app.marketplace_listing_choice_frozen_guard();

create function app.marketplace_listing_command_delete_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  if coalesce(current_setting('app.marketplace_listing_restore',true),'')='on' then return old; end if;
  if old.domain='marketplace_listing'
     and old.operation in ('listing_choice_save','listing_choice_withdraw')
     and current_setting('app.marketplace_listing_lifecycle_owner',true)=old.actor_subject_id::text
     and exists(select 1 from app.marketplace_listing_lifecycle_state s
                where s.seller_user_id=old.actor_subject_id and s.account_closed_at is not null
                  and s.account_closed_at+interval '720 hours'<=clock_timestamp())
     and exists(select 1 from app.marketplace_listing_lifecycle_facts f
                where f.choice_id=old.result_ref and f.seller_user_id=old.actor_subject_id
                  and f.purged_at is not null)
     and not exists(select 1 from app.marketplace_listing_choices c
                    where c.seller_user_id=old.actor_subject_id and c.command_id=old.command_id)
     and not exists(select 1 from app.marketplace_listing_legal_holds h
                    where h.choice_id=old.result_ref and h.released_at is null) then return old; end if;
  raise exception 'dpp_immutable_evidence';
end $$;
drop trigger dpp_frozen on app.dpp_commands;
create trigger dpp_frozen before insert or update on app.dpp_commands
for each row execute function app.dpp_practice_terms_command_guard();
create trigger dpp_frozen_delete before delete on app.dpp_commands
for each row when(old.domain<>'marketplace_listing')
execute function app.dpp_practice_terms_command_guard();
create trigger marketplace_listing_command_delete before delete on app.dpp_commands
for each row when(old.domain='marketplace_listing')
execute function app.marketplace_listing_command_delete_guard();

create function app.marketplace_listing_capture_closure() returns trigger
language plpgsql security definer set search_path=pg_catalog,app as $$
begin
  if exists(select 1 from app.marketplace_listing_choices where seller_user_id=new.user_id)
     or exists(select 1 from app.marketplace_listing_lifecycle_state where seller_user_id=new.user_id)
     or exists(select 1 from app.dpp_commands where actor_subject_id=new.user_id and domain='marketplace_listing') then
    perform app.marketplace_listing_sync(new.user_id);
  end if;
  return new;
end $$;
create trigger marketplace_listing_account_closure
after update of deletion_state on app.auth_subjects
for each row when(new.deletion_state::text in ('tombstoned','anonymized'))
execute function app.marketplace_listing_capture_closure();

create function app.marketplace_listing_purge(p_seller uuid)
returns table(removed_choices integer,removed_commands integer,held integer)
language plpgsql security definer set search_path=pg_catalog,app as $$
declare
  previous_context text:=coalesce(current_setting('app.marketplace_listing_lifecycle_owner',true),'');
  point_in_time timestamptz:=clock_timestamp();
  row_choice record;
begin
  perform app.marketplace_listing_lock();
  perform app.dpp_lock_subjects(array[p_seller]);
  perform app.marketplace_listing_sync(p_seller);
  perform set_config('app.marketplace_listing_lifecycle_owner',p_seller::text,true);
  removed_choices:=0; removed_commands:=0; held:=0;
  for row_choice in
    select c.id from app.marketplace_listing_choices c
    join app.marketplace_listing_lifecycle_facts f on f.choice_id=c.id
    join app.marketplace_listing_lifecycle_state s on s.seller_user_id=c.seller_user_id
    where c.seller_user_id=p_seller
      and least(f.superseded_at,s.account_closed_at)+interval '720 hours'<=point_in_time
    order by c.sequence
  loop
    if exists(select 1 from app.marketplace_listing_legal_holds h
              where h.choice_id=row_choice.id and h.released_at is null) then
      held:=held+1; continue;
    end if;
    update app.marketplace_listing_lifecycle_facts set purged_at=point_in_time
      where choice_id=row_choice.id and purged_at is null;
    delete from app.marketplace_listing_legal_holds
      where choice_id=row_choice.id and released_at is not null;
    delete from app.marketplace_listing_choices where id=row_choice.id;
    removed_choices:=removed_choices+1;
  end loop;
  if exists(select 1 from app.marketplace_listing_lifecycle_state s
            where s.seller_user_id=p_seller and s.account_closed_at is not null
              and s.account_closed_at+interval '720 hours'<=point_in_time) then
    delete from app.dpp_commands c
      where c.actor_subject_id=p_seller and c.domain='marketplace_listing'
        and exists(select 1 from app.marketplace_listing_lifecycle_facts f
                   where f.choice_id=c.result_ref and f.purged_at is not null)
        and not exists(select 1 from app.marketplace_listing_choices x
                       where x.seller_user_id=p_seller and x.command_id=c.command_id)
        and not exists(select 1 from app.marketplace_listing_legal_holds h
                       where h.choice_id=c.result_ref and h.released_at is null);
    get diagnostics removed_commands=row_count;
    if not exists(select 1 from app.marketplace_listing_choices where seller_user_id=p_seller)
       and not exists(select 1 from app.dpp_commands where actor_subject_id=p_seller and domain='marketplace_listing')
       and not exists(select 1 from app.marketplace_listing_legal_holds where seller_user_id=p_seller) then
      delete from app.marketplace_listing_lifecycle_facts where seller_user_id=p_seller;
    end if;
  end if;
  perform set_config('app.marketplace_listing_lifecycle_owner',previous_context,true);
  return next;
exception when others then
  perform set_config('app.marketplace_listing_lifecycle_owner',previous_context,true);
  raise;
end $$;

create function app.marketplace_listing_place_hold(
  p_seller uuid,p_choice uuid,p_hold uuid,p_decision_ref text,p_decision_sha256 text,
  p_recorded_by text,p_review_at timestamptz
) returns uuid language plpgsql security definer set search_path=pg_catalog,app as $$
declare
  previous_context text:=coalesce(current_setting('app.marketplace_listing_lifecycle_owner',true),'');
  existing app.marketplace_listing_legal_holds%rowtype;
begin
  perform app.marketplace_listing_lock();
  perform app.dpp_lock_subjects(array[p_seller]);
  perform app.marketplace_listing_sync(p_seller);
  select * into existing from app.marketplace_listing_legal_holds where id=p_hold;
  if found then
    if existing.seller_user_id=p_seller and existing.choice_id=p_choice
       and existing.decision_ref=p_decision_ref and existing.decision_sha256=p_decision_sha256
       and existing.recorded_by=p_recorded_by and existing.review_at=p_review_at then return p_hold; end if;
    raise exception 'marketplace_listing_hold_conflict';
  end if;
  if p_review_at is null or p_review_at<=clock_timestamp() then
    raise exception 'marketplace_listing_hold_review_invalid';
  end if;
  perform set_config('app.marketplace_listing_lifecycle_owner',p_seller::text,true);
  insert into app.marketplace_listing_legal_holds
    (id,seller_user_id,choice_id,decision_ref,decision_sha256,recorded_by,placed_at,review_at)
    values(p_hold,p_seller,p_choice,p_decision_ref,p_decision_sha256,p_recorded_by,clock_timestamp(),p_review_at);
  perform set_config('app.marketplace_listing_lifecycle_owner',previous_context,true);
  return p_hold;
exception when others then
  perform set_config('app.marketplace_listing_lifecycle_owner',previous_context,true);
  raise;
end $$;

create function app.marketplace_listing_release_hold(
  p_hold uuid,p_decision_ref text,p_decision_sha256 text,p_recorded_by text
) returns boolean language plpgsql security definer set search_path=pg_catalog,app as $$
declare
  previous_context text:=coalesce(current_setting('app.marketplace_listing_lifecycle_owner',true),'');
  existing app.marketplace_listing_legal_holds%rowtype;
begin
  perform app.marketplace_listing_lock();
  select * into existing from app.marketplace_listing_legal_holds where id=p_hold;
  if not found then raise exception 'marketplace_listing_hold_target_missing'; end if;
  perform app.dpp_lock_subjects(array[existing.seller_user_id]);
  select * into existing from app.marketplace_listing_legal_holds where id=p_hold for update;
  if not found then raise exception 'marketplace_listing_hold_target_missing'; end if;
  if existing.released_at is not null then
    if existing.release_decision_ref=p_decision_ref and existing.release_decision_sha256=p_decision_sha256
       and existing.released_by=p_recorded_by then return false; end if;
    raise exception 'marketplace_listing_hold_conflict';
  end if;
  perform set_config('app.marketplace_listing_lifecycle_owner',existing.seller_user_id::text,true);
  update app.marketplace_listing_legal_holds
    set released_at=clock_timestamp(),release_decision_ref=p_decision_ref,
        release_decision_sha256=p_decision_sha256,released_by=p_recorded_by where id=p_hold;
  perform set_config('app.marketplace_listing_lifecycle_owner',previous_context,true);
  return true;
exception when others then
  perform set_config('app.marketplace_listing_lifecycle_owner',previous_context,true);
  raise;
end $$;

create function app.marketplace_listing_lifecycle_valid() returns boolean
language sql set search_path=pg_catalog,app as $$
  select
    not exists(
      select 1 from app.marketplace_listing_choices c
      left join app.marketplace_listing_lifecycle_facts f on f.choice_id=c.id
      left join app.marketplace_listing_lifecycle_state s on s.seller_user_id=c.seller_user_id
      where f.choice_id is null or s.seller_user_id is null
        or f.seller_user_id<>c.seller_user_id or f.sequence<>c.sequence
        or f.purged_at is not null or s.highest_sequence<c.sequence
    )
    and not exists(
      select 1 from app.marketplace_listing_lifecycle_facts f
      left join app.marketplace_listing_lifecycle_state s using(seller_user_id)
      where s.seller_user_id is null or f.sequence>s.highest_sequence
        or (f.purged_at is null and not exists(
          select 1 from app.marketplace_listing_choices c where c.id=f.choice_id))
    )
    and not exists(
      select 1 from app.marketplace_listing_lifecycle_state s
      where s.account_closed_at is null and s.highest_sequence>0 and not exists(
        select 1 from app.marketplace_listing_choices c
        where c.seller_user_id=s.seller_user_id and c.sequence=s.highest_sequence)
    )
    and not exists(
      select 1 from app.marketplace_listing_lifecycle_state s
      join app.auth_subjects a on a.user_id=s.seller_user_id
      where a.deletion_state::text in ('tombstoned','anonymized')
        and s.account_closed_at is distinct from coalesce(a.tombstoned_at,a.anonymized_at)
    )
    and not exists(
      select 1 from app.marketplace_listing_legal_holds h
      join app.marketplace_listing_lifecycle_facts f on f.choice_id=h.choice_id
      where h.released_at is null and f.purged_at is not null
    )
    and not exists(
      select 1 from app.marketplace_listing_lifecycle_facts f
      join app.marketplace_listing_lifecycle_state s using(seller_user_id)
      where (f.sequence=s.highest_sequence and f.superseded_at is not null)
         or (f.sequence<s.highest_sequence and f.superseded_at is null)
    )
    and not exists(
      select 1 from app.marketplace_listing_choices c
      join app.marketplace_listing_lifecycle_facts f on f.choice_id=c.id
      left join app.marketplace_listing_lifecycle_facts previous
        on previous.seller_user_id=c.seller_user_id and previous.sequence=c.sequence-1
      left join app.marketplace_listing_choices following
        on following.seller_user_id=c.seller_user_id and following.sequence=c.sequence+1
      where (c.sequence>1 and c.previous_choice_id is distinct from previous.choice_id)
         or (following.id is not null and f.superseded_at is distinct from following.decided_at)
    )
    and not exists(
      select 1 from app.marketplace_listing_lifecycle_state s
      where s.account_closed_at is null and s.highest_sequence<>
        (select count(*) from app.marketplace_listing_lifecycle_facts f where f.seller_user_id=s.seller_user_id)
    )
    and not exists(
      select 1 from app.dpp_commands c
      left join app.marketplace_listing_lifecycle_facts f on f.choice_id=c.result_ref
      where c.domain='marketplace_listing'
        and (f.choice_id is null or f.seller_user_id<>c.actor_subject_id)
    )
$$;

create function app.marketplace_listing_restore_ready(p_attempt uuid,p_sha text) returns boolean
language plpgsql set search_path=pg_catalog,app as $$
begin
  perform app.marketplace_listing_lock();
  return p_attempt is not null and p_sha is not null
    and exists(select 1 from app.marketplace_listing_restore_admission
               where attempt_id=p_attempt and checkpoint_sha256=p_sha)
    and app.marketplace_listing_lifecycle_valid();
end $$;

create function app.marketplace_listing_capture_journal(p_attempt uuid) returns jsonb
language plpgsql security definer set search_path=pg_catalog,app as $$
declare seller uuid;
begin
  if p_attempt is null then raise exception 'marketplace_listing_restore_attempt_required'; end if;
  perform pg_advisory_xact_lock(hashtextextended('aveli.marketplace_listing.lifecycle.v1',0));
  for seller in
    select seller_user_id from app.marketplace_listing_lifecycle_state
    union select seller_user_id from app.marketplace_listing_choices
    union select seller_user_id from app.marketplace_listing_lifecycle_facts
    union select actor_subject_id from app.dpp_commands where domain='marketplace_listing'
    order by 1
  loop
    perform app.marketplace_listing_sync(seller);
  end loop;
  if not app.marketplace_listing_lifecycle_valid() then
    raise exception 'marketplace_listing_lifecycle_not_ready';
  end if;
  return jsonb_build_object(
    'format','aveli.marketplace-listing.lifecycle.v1','attempt_id',p_attempt,
    'captured_at',clock_timestamp(),
    'states',coalesce((select jsonb_agg(to_jsonb(s) order by seller_user_id)
                      from app.marketplace_listing_lifecycle_state s),'[]'::jsonb),
    'facts',coalesce((select jsonb_agg(to_jsonb(f) order by seller_user_id,sequence)
                     from app.marketplace_listing_lifecycle_facts f),'[]'::jsonb),
    'holds',coalesce((select jsonb_agg(to_jsonb(h) order by seller_user_id,id)
                     from app.marketplace_listing_legal_holds h),'[]'::jsonb),
    'choices',coalesce((select jsonb_agg(to_jsonb(c) order by seller_user_id,sequence)
                       from app.marketplace_listing_choices c),'[]'::jsonb),
    'commands',coalesce((select jsonb_agg(to_jsonb(c) order by actor_subject_id,command_id)
                        from app.dpp_commands c where domain='marketplace_listing'),'[]'::jsonb)
  );
end $$;

create function app.marketplace_listing_apply_restore(
  p_journal text,p_attempt uuid,p_sha text
) returns integer language plpgsql security definer set search_path=pg_catalog,app as $$
declare
  j jsonb;
  captured timestamptz;
  prior_restore text:=coalesce(current_setting('app.marketplace_listing_restore',true),'');
  prior_attempt text:=coalesce(current_setting('app.marketplace_listing_restore_attempt',true),'');
  item jsonb; bucket text; keys text[]; expected text[];
  receipt record;
  restored integer;
begin
  if current_setting('app.marketplace_listing_restore_isolated',true) is distinct from 'on'
     or current_setting('app.marketplace_listing_restore_app',true) is distinct from 'off'
     or current_setting('app.marketplace_listing_restore_jobs',true) is distinct from 'off' then
    raise exception 'marketplace_listing_restore_isolation_required';
  end if;
  if p_journal is null or p_attempt is null or p_sha is null
     or p_sha !~ '^[0-9a-f]{64}$'
     or encode(sha256(convert_to(p_journal,'UTF8')),'hex')<>p_sha then
    raise exception 'marketplace_listing_restore_digest_mismatch';
  end if;
  j:=p_journal::jsonb;
  select array_agg(k order by k) into keys from jsonb_object_keys(j) as t(k);
  if keys is distinct from array['attempt_id','captured_at','choices','commands','facts','format','holds','states']
     or j->>'format' is distinct from 'aveli.marketplace-listing.lifecycle.v1'
     or (j->>'attempt_id')::uuid is distinct from p_attempt then
    raise exception 'marketplace_listing_restore_scope_invalid';
  end if;
  captured:=(j->>'captured_at')::timestamptz;
  if captured is null or captured>clock_timestamp() then
    raise exception 'marketplace_listing_restore_time_invalid';
  end if;
  foreach bucket in array array['states','facts','holds','choices','commands'] loop
    if jsonb_typeof(j->bucket) is distinct from 'array' then
      raise exception 'marketplace_listing_restore_scope_invalid';
    end if;
    expected:=case bucket
      when 'states' then array['account_closed_at','highest_sequence','seller_user_id']
      when 'facts' then array['choice_id','purged_at','seller_user_id','sequence','superseded_at']
      when 'holds' then array['choice_id','decision_ref','decision_sha256','id','placed_at','recorded_by',
        'release_decision_ref','release_decision_sha256','released_at','released_by','review_at','seller_user_id']
      when 'choices' then array['choice','command_id','decided_at','id','notice_version','previous_choice_id','seller_user_id','sequence']
      else array['actor_subject_id','binding_kind','bound_revision_ref','command_id','domain','family_id',
        'operation','outcome_code','protected_binding','recorded_at','result_ref','target_ref'] end;
    for item in select value from jsonb_array_elements(j->bucket) loop
      if jsonb_typeof(item)<>'object' then raise exception 'marketplace_listing_restore_scope_invalid'; end if;
      select array_agg(k order by k) into keys from jsonb_object_keys(item) as t(k);
      if keys is distinct from expected then raise exception 'marketplace_listing_restore_scope_invalid'; end if;
    end loop;
  end loop;
  perform pg_advisory_xact_lock(hashtextextended('aveli.marketplace_listing.lifecycle.v1',0));
  if exists(select 1 from app.marketplace_listing_restore_admission where attempt_id=p_attempt) then
    if exists(select 1 from app.marketplace_listing_restore_admission
              where attempt_id=p_attempt and checkpoint_sha256=p_sha)
       and app.marketplace_listing_lifecycle_valid() then return 0; end if;
    raise exception 'marketplace_listing_restore_attempt_conflict';
  end if;
  if exists(select 1 from app.marketplace_listing_restore_admission where captured_at>captured) then
    raise exception 'marketplace_listing_restore_stale';
  end if;
  if exists(
    select 1 from jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_state,j->'states') n
    left join app.auth_subjects a on a.user_id=n.seller_user_id
    where a.user_id is null or n.highest_sequence<0 or n.seller_user_id is null
      or n.highest_sequence is null or n.account_closed_at>captured
      or (a.deletion_state::text in ('tombstoned','anonymized')
          and n.account_closed_at is distinct from coalesce(a.tombstoned_at,a.anonymized_at))
  ) then raise exception 'marketplace_listing_restore_subject_invalid'; end if;
  if exists(
    select 1 from (
      select seller_user_id,highest_sequence,account_closed_at from app.marketplace_listing_lifecycle_state
      union all
      select seller_user_id,max(sequence),null::timestamptz
        from app.marketplace_listing_choices group by seller_user_id
    ) old_state
    left join jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_state,j->'states') n
      on n.seller_user_id=old_state.seller_user_id
    where n.seller_user_id is null or n.highest_sequence<old_state.highest_sequence
      or (old_state.account_closed_at is not null
          and n.account_closed_at is distinct from old_state.account_closed_at)
  ) then raise exception 'marketplace_listing_restore_stale'; end if;
  if exists(
    select 1 from jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_facts,j->'facts') f
    left join jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_state,j->'states') n
      on n.seller_user_id=f.seller_user_id
    where n.seller_user_id is null or f.sequence>n.highest_sequence or f.sequence<1
      or f.choice_id is null or f.sequence is null or f.superseded_at>captured or f.purged_at>captured
      or (f.purged_at is not null and
          (least(f.superseded_at,n.account_closed_at) is null
           or least(f.superseded_at,n.account_closed_at)+interval '720 hours'>f.purged_at))
  ) then raise exception 'marketplace_listing_restore_fact_invalid'; end if;
  if exists(
    select 1 from app.marketplace_listing_lifecycle_facts old_fact
    left join jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_facts,j->'facts') f
      on f.choice_id=old_fact.choice_id
    left join jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_state,j->'states') n
      on n.seller_user_id=old_fact.seller_user_id
    where (f.choice_id is null and (n.account_closed_at is null
                                   or n.account_closed_at+interval '720 hours'>captured))
       or (f.choice_id is not null and (
         f.seller_user_id<>old_fact.seller_user_id or f.sequence<>old_fact.sequence
         or (old_fact.superseded_at is not null and f.superseded_at is distinct from old_fact.superseded_at)
         or (old_fact.purged_at is not null and f.purged_at is distinct from old_fact.purged_at)
       ))
  ) then raise exception 'marketplace_listing_restore_stale'; end if;
  if exists(
    select 1 from jsonb_populate_recordset(null::app.marketplace_listing_choices,j->'choices') c
    left join jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_facts,j->'facts') f
      on f.choice_id=c.id
    left join jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_state,j->'states') n
      on n.seller_user_id=c.seller_user_id
    where c.decided_at>n.account_closed_at or f.choice_id is null or f.seller_user_id<>c.seller_user_id or f.sequence<>c.sequence
      or f.purged_at is not null or c.decided_at is null or c.decided_at>captured
      or f.superseded_at<c.decided_at
  ) then raise exception 'marketplace_listing_restore_choice_invalid'; end if;
  if exists(
    select 1 from app.marketplace_listing_choices old_choice
    join jsonb_populate_recordset(null::app.marketplace_listing_choices,j->'choices') c
      on c.id=old_choice.id where c is distinct from old_choice
  ) then raise exception 'marketplace_listing_restore_immutable_mismatch'; end if;
  if exists(
    select 1 from app.marketplace_listing_choices old_choice
    left join jsonb_populate_recordset(null::app.marketplace_listing_choices,j->'choices') c
      on c.id=old_choice.id
    left join jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_facts,j->'facts') f
      on f.choice_id=old_choice.id
    left join jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_state,j->'states') n
      on n.seller_user_id=old_choice.seller_user_id
    where c.id is null and f.purged_at is null
      and (n.account_closed_at is null or n.account_closed_at+interval '720 hours'>captured)
  ) then raise exception 'marketplace_listing_restore_suppression_missing'; end if;
  if exists(
    select 1 from jsonb_populate_recordset(null::app.dpp_commands,j->'commands') c
    left join jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_facts,j->'facts') f
      on f.choice_id=c.result_ref
    left join jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_state,j->'states') n
      on n.seller_user_id=c.actor_subject_id
    where c.recorded_at>n.account_closed_at or c.domain is distinct from 'marketplace_listing'
      or c.actor_subject_id is distinct from c.target_ref or c.family_id is not null
      or c.operation not in ('listing_choice_save','listing_choice_withdraw')
      or c.binding_kind is distinct from 'keyed_hmac_sha256'
      or c.protected_binding is null or octet_length(c.protected_binding)<>32
      or c.bound_revision_ref is not null or c.recorded_at is null or c.recorded_at>captured
      or (c.operation='listing_choice_save' and c.outcome_code<>'saved')
      or (c.operation='listing_choice_withdraw' and c.outcome_code<>'withdrawn')
      or f.choice_id is null or f.seller_user_id is distinct from c.actor_subject_id
  ) then raise exception 'marketplace_listing_restore_command_invalid'; end if;
  if exists(
    select 1 from app.dpp_commands old_command
    join jsonb_populate_recordset(null::app.dpp_commands,j->'commands') c
      on c.actor_subject_id=old_command.actor_subject_id and c.command_id=old_command.command_id
    where c is distinct from old_command
  ) then raise exception 'marketplace_listing_restore_immutable_mismatch'; end if;
  if exists(
    select 1 from app.dpp_commands old_command
    left join jsonb_populate_recordset(null::app.dpp_commands,j->'commands') c
      on c.actor_subject_id=old_command.actor_subject_id and c.command_id=old_command.command_id
    left join jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_state,j->'states') n
      on n.seller_user_id=old_command.actor_subject_id
    where old_command.domain='marketplace_listing' and c.command_id is null
      and (n.account_closed_at is null or n.account_closed_at+interval '720 hours'>captured)
  ) then raise exception 'marketplace_listing_restore_replay_identity_missing'; end if;
  if exists(
    select 1 from jsonb_populate_recordset(null::app.marketplace_listing_legal_holds,j->'holds') h
    left join jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_facts,j->'facts') f
      on f.choice_id=h.choice_id and f.seller_user_id=h.seller_user_id
    where f.choice_id is null or f.purged_at is not null or h.placed_at>captured
      or h.released_at>captured
  ) then raise exception 'marketplace_listing_restore_hold_invalid'; end if;
  if exists(
    select 1 from app.marketplace_listing_legal_holds old_hold
    where old_hold.placed_at>captured or old_hold.released_at>captured
  ) then raise exception 'marketplace_listing_restore_stale'; end if;
  if exists(
    select 1 from app.marketplace_listing_legal_holds old_hold
    left join jsonb_populate_recordset(null::app.marketplace_listing_legal_holds,j->'holds') h
      on h.id=old_hold.id
    left join jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_facts,j->'facts') f
      on f.choice_id=old_hold.choice_id and f.seller_user_id=old_hold.seller_user_id
    left join jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_state,j->'states') n
      on n.seller_user_id=old_hold.seller_user_id
    where h.id is null and not coalesce((
      (f.purged_at is not null and f.purged_at>=old_hold.placed_at
       and least(f.superseded_at,n.account_closed_at)+interval '720 hours'<=f.purged_at)
      or (n.account_closed_at is not null and n.account_closed_at+interval '720 hours'<=captured
          and not exists(select 1 from jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_facts,j->'facts') x
                         where x.seller_user_id=old_hold.seller_user_id)
          and not exists(select 1 from jsonb_populate_recordset(null::app.marketplace_listing_choices,j->'choices') x
                         where x.seller_user_id=old_hold.seller_user_id)
          and not exists(select 1 from jsonb_populate_recordset(null::app.dpp_commands,j->'commands') x
                         where x.actor_subject_id=old_hold.seller_user_id)
          and not exists(select 1 from jsonb_populate_recordset(null::app.marketplace_listing_legal_holds,j->'holds') x
                         where x.seller_user_id=old_hold.seller_user_id))
    ),false)
  ) then raise exception 'marketplace_listing_restore_hold_missing'; end if;
  if exists(
    select 1 from app.marketplace_listing_legal_holds old_hold
    join jsonb_populate_recordset(null::app.marketplace_listing_legal_holds,j->'holds') h
      on h.id=old_hold.id
    where (to_jsonb(h)-array['released_at','release_decision_ref','release_decision_sha256','released_by'])
        is distinct from
      (to_jsonb(old_hold)-array['released_at','release_decision_ref','release_decision_sha256','released_by'])
      or (old_hold.released_at is not null and h is distinct from old_hold)
  ) then raise exception 'marketplace_listing_restore_immutable_mismatch'; end if;
  perform app.dpp_lock_subjects(array(
    select seller_user_id from jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_state,j->'states')
    order by seller_user_id
  ));
  perform set_config('app.marketplace_listing_restore','on',true);
  perform set_config('app.marketplace_listing_restore_attempt',p_attempt::text,true);
  delete from app.marketplace_listing_legal_holds;
  delete from app.marketplace_listing_choices;
  delete from app.dpp_commands where domain='marketplace_listing';
  delete from app.marketplace_listing_lifecycle_facts;
  delete from app.marketplace_listing_lifecycle_state;
  insert into app.marketplace_listing_lifecycle_state
    select * from jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_state,j->'states');
  insert into app.marketplace_listing_lifecycle_facts
    select * from jsonb_populate_recordset(null::app.marketplace_listing_lifecycle_facts,j->'facts');
  insert into app.marketplace_listing_legal_holds
    select * from jsonb_populate_recordset(null::app.marketplace_listing_legal_holds,j->'holds');
  insert into app.dpp_commands
    select * from jsonb_populate_recordset(null::app.dpp_commands,j->'commands');
  insert into app.marketplace_listing_choices
    select * from jsonb_populate_recordset(null::app.marketplace_listing_choices,j->'choices');
  if not app.marketplace_listing_lifecycle_valid() then
    raise exception 'marketplace_listing_lifecycle_not_ready';
  end if;
  for receipt in select actor_subject_id,command_id from app.dpp_commands where domain='marketplace_listing' loop
    perform app.marketplace_listing_assert_binding(receipt.actor_subject_id,receipt.command_id);
  end loop;
  insert into app.marketplace_listing_restore_admission
    (singleton,attempt_id,checkpoint_sha256,captured_at,reconciled_at)
    values(true,p_attempt,p_sha,captured,clock_timestamp())
    on conflict(singleton) do update set attempt_id=excluded.attempt_id,
      checkpoint_sha256=excluded.checkpoint_sha256,captured_at=excluded.captured_at,
      reconciled_at=excluded.reconciled_at;
  restored:=jsonb_array_length(j->'choices')+jsonb_array_length(j->'commands');
  perform set_config('app.marketplace_listing_restore',prior_restore,true);
  perform set_config('app.marketplace_listing_restore_attempt',prior_attempt,true);
  return restored;
exception when others then
  perform set_config('app.marketplace_listing_restore',prior_restore,true);
  perform set_config('app.marketplace_listing_restore_attempt',prior_attempt,true);
  raise;
end $$;

revoke all on app.marketplace_listing_lifecycle_state,
  app.marketplace_listing_lifecycle_facts,app.marketplace_listing_legal_holds,
  app.marketplace_listing_restore_admission from public,anon,authenticated,service_role;
revoke all on function
  app.marketplace_listing_lock(),app.marketplace_listing_subject_open(uuid),
  app.marketplace_listing_lifecycle_guard(),app.marketplace_listing_admission_guard(),
  app.marketplace_listing_sync(uuid),app.marketplace_listing_choice_lifecycle(),
  app.marketplace_listing_choice_frozen_guard(),app.marketplace_listing_command_delete_guard(),
  app.marketplace_listing_capture_closure(),app.marketplace_listing_purge(uuid),
  app.marketplace_listing_place_hold(uuid,uuid,uuid,text,text,text,timestamptz),
  app.marketplace_listing_release_hold(uuid,text,text,text),
  app.marketplace_listing_lifecycle_valid(),app.marketplace_listing_restore_ready(uuid,text),
  app.marketplace_listing_capture_journal(uuid),app.marketplace_listing_apply_restore(text,uuid,text)
from public,anon,authenticated,service_role;
