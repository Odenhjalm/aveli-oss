create table app.marketplace_listing_choices (
  id uuid primary key default gen_random_uuid(),
  seller_user_id uuid not null references app.auth_subjects(user_id) on delete restrict,
  sequence bigint not null check(sequence>0),
  previous_choice_id uuid,
  choice boolean not null,
  notice_version text not null
    check(length(notice_version) between 1 and 160 and notice_version=btrim(notice_version)),
  decided_at timestamptz not null default clock_timestamp(),
  command_id uuid not null,
  unique(seller_user_id,sequence),
  unique(seller_user_id,command_id),
  foreign key(seller_user_id,command_id)
    references app.dpp_commands(actor_subject_id,command_id)
    deferrable initially deferred,
  check((previous_choice_id is null)=(sequence=1)),
  check(previous_choice_id is distinct from id)
);
alter table app.marketplace_listing_choices enable row level security;

alter table app.dpp_commands drop constraint dpp_commands_domain_check;
alter table app.dpp_commands add constraint dpp_commands_domain_check
  check(domain in ('requirements','practice','material','response','reflection','purge','marketplace_listing'));

create function app.marketplace_listing_choice_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare
  previous_id uuid;
  previous_sequence bigint;
begin
  perform app.dpp_lock_subjects(array[new.seller_user_id]);
  if not app.dpp_subject_active(new.seller_user_id) then
    raise exception 'marketplace_listing_subject_inactive';
  end if;
  select id,sequence into previous_id,previous_sequence
    from app.marketplace_listing_choices
    where seller_user_id=new.seller_user_id
    order by sequence desc limit 1;
  if new.previous_choice_id is distinct from previous_id then
    raise exception 'marketplace_listing_stale_revision';
  end if;
  new.sequence:=coalesce(previous_sequence,0)+1;
  new.decided_at:=clock_timestamp();
  return new;
end $$;

create function app.marketplace_listing_command_scope_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  if new.domain<>'marketplace_listing' then return new; end if;
  perform app.dpp_lock_subjects(array[new.actor_subject_id]);
  if not app.dpp_subject_active(new.actor_subject_id) then
    raise exception 'marketplace_listing_subject_inactive';
  end if;
  if new.target_ref is distinct from new.actor_subject_id
     or new.family_id is not null
     or new.operation not in ('listing_choice_save','listing_choice_withdraw')
     or new.binding_kind is distinct from 'keyed_hmac_sha256'
     or new.protected_binding is null
     or octet_length(new.protected_binding)<>32
     or new.bound_revision_ref is not null
     or new.result_ref is null
     or (new.operation='listing_choice_save' and new.outcome_code<>'saved')
     or (new.operation='listing_choice_withdraw' and new.outcome_code<>'withdrawn') then
    raise exception 'marketplace_listing_command_scope_invalid';
  end if;
  new.recorded_at:=clock_timestamp();
  return new;
end $$;

create function app.marketplace_listing_assert_binding(p_seller uuid,p_command uuid)
returns void language plpgsql set search_path=pg_catalog,app as $$
declare
  selected app.marketplace_listing_choices%rowtype;
  receipt app.dpp_commands%rowtype;
begin
  select * into selected from app.marketplace_listing_choices
    where seller_user_id=p_seller and command_id=p_command;
  if not found then
    raise exception 'marketplace_listing_choice_required';
  end if;
  select * into receipt from app.dpp_commands
    where actor_subject_id=p_seller and command_id=p_command;
  if not found then
    raise exception 'marketplace_listing_command_required';
  end if;
  if receipt.domain is distinct from 'marketplace_listing'
     or receipt.target_ref is distinct from selected.seller_user_id
     or receipt.family_id is not null
     or receipt.binding_kind is distinct from 'keyed_hmac_sha256'
     or receipt.protected_binding is null
     or octet_length(receipt.protected_binding)<>32
     or receipt.bound_revision_ref is not null
     or receipt.result_ref is distinct from selected.id
     or receipt.operation not in ('listing_choice_save','listing_choice_withdraw')
     or (receipt.operation='listing_choice_save' and receipt.outcome_code<>'saved')
     or (receipt.operation='listing_choice_withdraw'
         and (receipt.outcome_code<>'withdrawn' or selected.choice)) then
    raise exception 'marketplace_listing_binding_invalid';
  end if;
end $$;

create function app.marketplace_listing_choice_binding_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  perform app.marketplace_listing_assert_binding(new.seller_user_id,new.command_id);
  return new;
end $$;

create function app.marketplace_listing_receipt_binding_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
  perform app.marketplace_listing_assert_binding(new.actor_subject_id,new.command_id);
  return new;
end $$;

create trigger marketplace_listing_choice_insert
before insert on app.marketplace_listing_choices
for each row execute function app.marketplace_listing_choice_guard();

create trigger marketplace_listing_choices_frozen
before update or delete on app.marketplace_listing_choices
for each row execute function app.dpp_immutable();

create trigger marketplace_listing_command_scope
before insert on app.dpp_commands
for each row when (new.domain='marketplace_listing')
execute function app.marketplace_listing_command_scope_guard();

create constraint trigger marketplace_listing_choice_binding
after insert on app.marketplace_listing_choices
deferrable initially deferred
for each row execute function app.marketplace_listing_choice_binding_guard();

create constraint trigger marketplace_listing_receipt_binding
after insert on app.dpp_commands
deferrable initially deferred
for each row when (new.domain='marketplace_listing')
execute function app.marketplace_listing_receipt_binding_guard();

revoke all on app.marketplace_listing_choices from public,anon,authenticated,service_role;
revoke all on function app.marketplace_listing_choice_guard(),
  app.marketplace_listing_command_scope_guard(),
  app.marketplace_listing_assert_binding(uuid,uuid),
  app.marketplace_listing_choice_binding_guard(),
  app.marketplace_listing_receipt_binding_guard()
from public,anon,authenticated,service_role;
