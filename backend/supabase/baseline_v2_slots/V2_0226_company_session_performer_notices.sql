create table app.company_session_performer_recipients (
    performer_subject_id uuid primary key references app.auth_subjects(user_id),
    email text not null check (email = btrim(email) and length(email) between 3 and 320 and email !~ '[[:cntrl:]]'),
    sms_number text not null check (sms_number ~ '^\+[1-9][0-9]{6,14}$'),
    enabled boolean not null default false,
    revision bigint not null default 1 check (revision > 0),
    authority_ref text not null check (btrim(authority_ref) <> ''),
    registered_at timestamptz not null default clock_timestamp(),
    updated_at timestamptz not null default clock_timestamp()
);

create function app.company_performer_recipient_current(actor uuid, expected_revision bigint)
returns boolean language sql stable set search_path=pg_catalog,app as $$
 select exists (
    select from app.company_session_performer_recipients p
    join auth.users u on u.id=p.performer_subject_id
    where p.performer_subject_id=actor and p.revision=expected_revision and p.enabled
      and u.email_confirmed_at is not null and lower(btrim(u.email))=lower(p.email)
      and app.company_session_performer_allowed(actor)
 )
$$;

create function app.company_performer_recipient_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
    perform app.dpp_lock_subjects(array[new.performer_subject_id]);
    if tg_op='UPDATE' and
       (new.performer_subject_id,new.registered_at) is distinct from
       (old.performer_subject_id,old.registered_at) then
        raise exception 'company_performer_recipient_identity';
    end if;
    if new.enabled and (
       not app.company_session_performer_allowed(new.performer_subject_id)
       or not exists(select from auth.users u where u.id=new.performer_subject_id
          and u.email_confirmed_at is not null and lower(btrim(u.email))=lower(new.email))) then
        raise exception 'company_performer_recipient_unverified';
    end if;
    if tg_op='INSERT' then
        new.revision:=1;
        new.registered_at:=clock_timestamp();
    else
        new.revision:=old.revision+1;
    end if;
    new.updated_at:=clock_timestamp();
    return new;
end $$;
create trigger company_performer_recipient_guard
 before insert or update on app.company_session_performer_recipients
 for each row execute function app.company_performer_recipient_guard();

create table app.company_session_performer_notices (
    id uuid primary key default gen_random_uuid(),
    order_id uuid not null references app.company_session_purchases(order_id),
    performer_subject_id uuid not null references app.auth_subjects(user_id),
    channel text not null check (channel in ('email','sms')),
    occasion text not null,
    due_at timestamptz not null,
    created_at timestamptz not null default clock_timestamp(),
    status text not null default 'pending'
      check (status in ('pending','dispatching','accepted','failed','skipped','uncertain')),
    attempts integer not null default 0,
    attempted_at timestamptz,
    next_attempt_at timestamptz,
    claim_token uuid,
    claim_until timestamptz,
    first_handoff_at timestamptz,
    retry_until timestamptz,
    recipient_revision bigint,
    provider_reference text check (provider_reference is null or
      (length(provider_reference) between 1 and 256 and provider_reference !~ '[[:cntrl:]]')),
    reason_code text check (reason_code is null or reason_code ~ '^[a-z][a-z0-9_]{0,79}$'),
    completed_at timestamptz,
    unique(order_id,performer_subject_id,channel,occasion),
    check ((channel='email' and occasion='booking_confirmed') or
           (channel='sms' and occasion='reminder')),
    check (attempts between 0 and case when channel='sms' then 4 else 5 end),
    check ((attempts=0)=(attempted_at is null)),
    check ((status='dispatching')=(claim_token is not null and claim_until is not null)),
    check ((first_handoff_at is null)=(recipient_revision is null)),
    check ((first_handoff_at is null)=(retry_until is null)),
    check ((status='accepted')=(provider_reference is not null)),
    check ((status in ('accepted','failed','skipped','uncertain'))=(completed_at is not null))
);
create index company_performer_notice_due on app.company_session_performer_notices(due_at,id)
 where status='pending';
create unique index company_performer_notice_provider_reference
 on app.company_session_performer_notices(channel,provider_reference) where provider_reference is not null;

create function app.company_performer_notice_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare source record; moment timestamptz;
begin
    if tg_op='DELETE' then raise exception 'company_performer_notice_retained'; end if;
    select p.*,o.provider_environment,o.status::text as order_status,
           r.provider_subject_id,r.recipient_subject_id,r.starts_at,r.state
      into strict source
      from app.company_session_purchases p join app.orders o on o.id=p.order_id
      join app.dpp_reservations r on r.id=p.reservation_id where p.order_id=new.order_id;
    if tg_op='INSERT' then
        perform app.dpp_lock_subjects(array[source.provider_subject_id,source.recipient_subject_id]);
        if new.performer_subject_id<>source.provider_subject_id
           or source.confirmed_at is null or source.confirmed_payment_id is null
           or source.provider_environment<>'live' or source.order_status not in ('paid','refunded')
           or source.cancelled_at is not null or source.fulfilled_at is not null
           or source.review_reason is not null or source.state<>'active'
           or source.starts_at<=clock_timestamp()
           or not app.company_session_performer_allowed(source.provider_subject_id)
           or new.status<>'pending' or new.attempts<>0
           or new.due_at is distinct from (case when new.channel='email'
                then source.confirmed_at else source.starts_at-interval '1 hour' end)
           or new.first_handoff_at is not null or new.recipient_revision is not null
           or new.claim_token is not null or new.provider_reference is not null
        then raise exception 'company_performer_notice_source'; end if;
        new.created_at:=clock_timestamp();
        return new;
    end if;
    if (new.id,new.order_id,new.performer_subject_id,new.channel,new.occasion,new.due_at,new.created_at)
        is distinct from
       (old.id,old.order_id,old.performer_subject_id,old.channel,old.occasion,old.due_at,old.created_at)
       or old.status in ('accepted','failed','skipped','uncertain')
       or (old.first_handoff_at is not null and
           (new.first_handoff_at,new.retry_until,new.recipient_revision) is distinct from
           (old.first_handoff_at,old.retry_until,old.recipient_revision))
    then raise exception 'company_performer_notice_immutable'; end if;
    moment:=clock_timestamp();
    if new.status='dispatching' then
        if old.status<>'pending' or new.claim_token is null or new.due_at>moment
           or (old.next_attempt_at is not null and old.next_attempt_at>moment)
           or source.starts_at<=moment or source.cancelled_at is not null
           or source.fulfilled_at is not null or source.review_reason is not null
           or source.state<>'active'
           or not app.dpp_subject_active(source.recipient_subject_id)
           or not app.company_performer_recipient_current(new.performer_subject_id,new.recipient_revision)
        then raise exception 'company_performer_notice_handoff'; end if;
        new.attempts:=old.attempts+1;
        new.attempted_at:=moment;
        new.claim_until:=moment+interval '45 seconds';
        new.first_handoff_at:=coalesce(old.first_handoff_at,moment);
        new.retry_until:=coalesce(old.retry_until,least(source.starts_at,moment+interval '23 hours'));
        new.next_attempt_at:=null;
    else
        if new.status not in ('pending','accepted','failed','skipped','uncertain')
           or (new.status='accepted' and old.status<>'dispatching')
           or (new.status='pending' and old.status<>'dispatching') then
            raise exception 'company_performer_notice_transition';
        end if;
        new.attempts:=old.attempts;
        new.attempted_at:=old.attempted_at;
        new.claim_token:=null;
        new.claim_until:=null;
    end if;
    if new.status in ('accepted','failed','skipped','uncertain') then
        new.completed_at:=moment;
        new.next_attempt_at:=null;
    else
        new.completed_at:=null;
    end if;
    return new;
end $$;
create trigger company_performer_notice_guard before insert or update or delete
 on app.company_session_performer_notices for each row execute function app.company_performer_notice_guard();

create table app.company_session_performer_notice_envelopes (
    notice_id uuid primary key references app.company_session_performer_notices(id),
    envelope text not null,
    created_at timestamptz not null default clock_timestamp(),
    purge_at timestamptz not null,
    check (jsonb_typeof(envelope::jsonb)='object'),
    check (purge_at>created_at)
);
create index company_performer_envelope_expiry on app.company_session_performer_notice_envelopes(purge_at);

create function app.company_performer_envelope_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare notice app.company_session_performer_notices%rowtype;
        recipient app.company_session_performer_recipients%rowtype;
        body jsonb;
begin
    if tg_op='UPDATE' then raise exception 'company_performer_envelope_immutable'; end if;
    select * into strict notice from app.company_session_performer_notices where id=new.notice_id;
    select * into strict recipient from app.company_session_performer_recipients
      where performer_subject_id=notice.performer_subject_id;
    body:=new.envelope::jsonb;
    if notice.status<>'dispatching' or notice.recipient_revision<>recipient.revision
       or not app.company_performer_recipient_current(recipient.performer_subject_id,recipient.revision)
       or jsonb_typeof(body) is distinct from 'object' then
        raise exception 'company_performer_envelope_scope';
    end if;
    if notice.channel='email' then
        if body->'to' is distinct from jsonb_build_array(recipient.email)
           or body-array['from','to','subject','text'] is distinct from '{}'::jsonb
           or jsonb_typeof(body->'from') is distinct from 'string'
           or jsonb_typeof(body->'subject') is distinct from 'string'
           or jsonb_typeof(body->'text') is distinct from 'string'
           or btrim(body->>'from')='' or btrim(body->>'subject')='' or btrim(body->>'text')=''
        then raise exception 'company_performer_envelope_recipient'; end if;
    elsif body->>'number' is distinct from recipient.sms_number
       or body->>'reference' is distinct from notice.id::text
       or body-array['number','message','reference'] is distinct from '{}'::jsonb
       or jsonb_typeof(body->'message') is distinct from 'string'
       or btrim(body->>'message')='' then
        raise exception 'company_performer_envelope_recipient';
    end if;
    new.created_at:=clock_timestamp();
    new.purge_at:=notice.retry_until;
    return new;
end $$;
create trigger company_performer_envelope_guard before insert or update
 on app.company_session_performer_notice_envelopes for each row execute function app.company_performer_envelope_guard();

create function app.company_performer_handoff_guard() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
    if not exists(select from app.company_session_performer_notice_envelopes e
                  where e.notice_id=new.id and e.purge_at>clock_timestamp()) then
        raise exception 'company_performer_handoff_envelope_missing';
    end if;
    return new;
end $$;
create constraint trigger company_performer_handoff_guard after update on app.company_session_performer_notices
 deferrable initially deferred for each row when (new.status='dispatching')
 execute function app.company_performer_handoff_guard();

create function app.company_performer_notice_terminal() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
    delete from app.company_session_performer_notice_envelopes where notice_id=new.id;
    return new;
end $$;
create trigger company_performer_notice_terminal after update of status on app.company_session_performer_notices
 for each row when (new.status in ('accepted','failed','skipped','uncertain'))
 execute function app.company_performer_notice_terminal();

create function app.company_performer_private_order_end() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare target uuid;
begin
    if tg_op='DELETE' then target:=old.order_id; else target:=new.order_id; end if;
    delete from app.company_session_performer_notice_envelopes e
      using app.company_session_performer_notices n where e.notice_id=n.id and n.order_id=target;
    if tg_op='DELETE' then return old; else return new; end if;
end $$;
create trigger company_performer_private_contact_end after delete on app.company_session_contacts
 for each row execute function app.company_performer_private_order_end();
create trigger company_performer_private_purchase_end after update of cancelled_at,fulfilled_at on app.company_session_purchases
 for each row when (new.cancelled_at is not null or new.fulfilled_at is not null)
 execute function app.company_performer_private_order_end();

create function app.company_performer_private_subject_end() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
    delete from app.company_session_performer_recipients where performer_subject_id=new.user_id;
    delete from app.company_session_performer_notice_envelopes e
      using app.company_session_performer_notices n,app.company_session_purchases p,app.dpp_reservations r
      where e.notice_id=n.id and p.order_id=n.order_id and r.id=p.reservation_id
        and new.user_id in (r.provider_subject_id,r.recipient_subject_id);
    return new;
end $$;
create trigger company_performer_private_subject_end after update of deletion_state on app.auth_subjects
 for each row when (new.deletion_state<>'active')
 execute function app.company_performer_private_subject_end();

alter table app.company_session_performer_recipients enable row level security;
alter table app.company_session_performer_notices enable row level security;
alter table app.company_session_performer_notice_envelopes enable row level security;
revoke all on app.company_session_performer_recipients,app.company_session_performer_notices,
 app.company_session_performer_notice_envelopes from public,anon,authenticated,service_role;
revoke all on function app.company_performer_recipient_current(uuid,bigint),
 app.company_performer_recipient_guard(),app.company_performer_notice_guard(),
 app.company_performer_envelope_guard(),app.company_performer_handoff_guard(),
 app.company_performer_notice_terminal(),app.company_performer_private_order_end(),
 app.company_performer_private_subject_end() from public,anon,authenticated,service_role;
