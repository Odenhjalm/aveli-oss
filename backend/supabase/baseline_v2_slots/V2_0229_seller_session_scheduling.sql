create table app.seller_session_offer_versions (
    id uuid primary key default gen_random_uuid(),
    session_id uuid not null references app.dpp_practice_sessions(id),
    replaces_version_id uuid unique references app.seller_session_offer_versions(id),
    notice_minutes integer not null check (notice_minutes between 60 and 59999),
    variant_count smallint not null check (variant_count between 1 and 34),
    created_at timestamptz not null default clock_timestamp(),
    creation_transaction xid8 not null default pg_current_xact_id(),
    withdrawn_at timestamptz,
    withdrawal_transaction xid8,
    check (replaces_version_id <> id),
    check ((withdrawn_at is null) = (withdrawal_transaction is null)),
    check (withdrawn_at is null or withdrawn_at >= created_at)
);
create unique index seller_offer_one_root on app.seller_session_offer_versions(session_id)
    where replaces_version_id is null;
create unique index seller_offer_one_current on app.seller_session_offer_versions(session_id)
    where withdrawn_at is null;

create table app.seller_session_variants (
    offer_version_id uuid not null references app.seller_session_offer_versions(id),
    revision_id uuid not null unique references app.dpp_session_revisions(id),
    primary key (offer_version_id, revision_id)
);

create table app.seller_session_availability (
    id uuid primary key default gen_random_uuid(),
    offer_version_id uuid not null references app.seller_session_offer_versions(id),
    starts_at timestamptz not null,
    ends_at timestamptz not null check (ends_at > starts_at),
    start_minutes smallint[] not null default array[]::smallint[],
    withdrawn_at timestamptz,
    check (coalesce(array_ndims(start_minutes),1)=1 and
        array_position(start_minutes,null) is null and
        0<=all(start_minutes) and 1440>all(start_minutes)),
    exclude using gist (offer_version_id with =, tstzrange(starts_at,ends_at,'[)') with &&)
        where (withdrawn_at is null)
);

create table app.seller_session_breaks (
    id uuid primary key default gen_random_uuid(),
    seller_user_id uuid not null references app.auth_subjects(user_id),
    starts_at timestamptz not null,
    ends_at timestamptz not null check (ends_at > starts_at),
    withdrawn_at timestamptz,
    exclude using gist (seller_user_id with =, tstzrange(starts_at,ends_at,'[)') with &&)
        where (withdrawn_at is null)
);

alter table app.dpp_practice_slots add column seller_availability_id uuid
    references app.seller_session_availability(id),
    add constraint seller_slot_one_availability_owner check
        (seller_availability_id is null or company_availability_id is null);
create unique index seller_window_slot_start
    on app.dpp_practice_slots(seller_availability_id,session_revision_id,starts_at)
    where seller_availability_id is not null;

create function app.seller_session_seller_allowed(p_session uuid) returns boolean
language sql stable set search_path=pg_catalog,app as $$
    select exists (
        select from app.dpp_practice_sessions s
        join app.auth_subjects a on a.user_id=s.provider_subject_id
        where s.id=p_session and a.deletion_state='active'
          and ((s.origin='teacher' and a.role='teacher') or
               (s.origin='pro' and exists (
                    select from app.pro_family_rights r
                    join app.credentials c on c.id=r.credential_id
                    where r.user_id=s.provider_subject_id and r.course_family_id=s.family_id
                      and r.ended_at is null and c.status='active')))
    )
$$;

create function app.seller_session_offer_current(p_version uuid) returns boolean
language sql stable set search_path=pg_catalog,app as $$
    select exists(select from app.seller_session_offer_versions v
                  where v.id=p_version and v.withdrawn_at is null)
$$;

create function app.seller_session_start_allowed(p_start timestamptz,p_rule smallint[]) returns boolean
language sql immutable set search_path=pg_catalog,app as $$
    select p_start is not null and p_rule is not null
       and extract(second from p_start)=0
       and case when cardinality(p_rule)=0 then
            extract(minute from p_start at time zone 'Europe/Stockholm')=0
           else
            (extract(hour from p_start at time zone 'Europe/Stockholm')::integer*60
             +extract(minute from p_start at time zone 'Europe/Stockholm')::integer)=any(p_rule)
           end
$$;

create function app.seller_session_guard_offer_version() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare s app.dpp_practice_sessions%rowtype;
        prior app.seller_session_offer_versions%rowtype;
begin
    select * into strict s from app.dpp_practice_sessions where id=new.session_id;
    perform app.dpp_lock_subjects(array[s.provider_subject_id]);
    if s.family_id is not null then perform app.dpp_lock_families(array[s.family_id]); end if;
    if s.origin not in ('teacher','pro') then raise exception 'seller_offer_basis_invalid'; end if;
    if tg_op='UPDATE' then
        if old.withdrawn_at is not null or new.withdrawn_at is null
           or (to_jsonb(new)-array['withdrawn_at','withdrawal_transaction'])
              is distinct from (to_jsonb(old)-array['withdrawn_at','withdrawal_transaction']) then
            raise exception 'seller_offer_version_immutable';
        end if;
        new.withdrawal_transaction:=pg_current_xact_id();
        return new;
    end if;
    if not app.seller_session_seller_allowed(new.session_id)
       or new.withdrawn_at is not null or new.withdrawal_transaction is not null
       or new.creation_transaction<>pg_current_xact_id() then
        raise exception 'seller_offer_ineligible';
    end if;
    if new.replaces_version_id is null then
        if exists(select from app.dpp_session_revisions where session_id=new.session_id) then
            raise exception 'seller_offer_requires_fresh_session';
        end if;
    else
        select * into strict prior from app.seller_session_offer_versions
            where id=new.replaces_version_id;
        if prior.session_id<>new.session_id or prior.withdrawn_at is null
           or prior.withdrawal_transaction<>pg_current_xact_id() then
            raise exception 'seller_offer_replacement_invalid';
        end if;
    end if;
    return new;
end $$;
create trigger seller_offer_version_guard before insert or update on app.seller_session_offer_versions
    for each row execute function app.seller_session_guard_offer_version();
create trigger seller_offer_version_retain before delete on app.seller_session_offer_versions
    for each row execute function app.dpp_immutable();

create function app.seller_session_guard_variant() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare v app.seller_session_offer_versions%rowtype;
        r app.dpp_session_revisions%rowtype; seller uuid;
begin
    select * into strict v from app.seller_session_offer_versions where id=new.offer_version_id;
    select provider_subject_id into strict seller from app.dpp_practice_sessions where id=v.session_id;
    perform app.dpp_lock_subjects(array[seller]);
    select * into strict r from app.dpp_session_revisions where id=new.revision_id;
    if v.creation_transaction<>pg_current_xact_id() or v.withdrawn_at is not null
       or r.session_id<>v.session_id or r.mode<>'pro' or r.price_ore is null
       or not app.seller_session_seller_allowed(v.session_id) then
        raise exception 'seller_variant_identity_invalid';
    end if;
    if exists (
        select from app.seller_session_variants m join app.dpp_session_revisions other on other.id=m.revision_id
        where m.offer_version_id=v.id and
              (other.duration_minutes=r.duration_minutes or other.title<>r.title)
    ) then raise exception 'seller_variant_group_invalid'; end if;
    return new;
end $$;
create trigger seller_variant_guard before insert on app.seller_session_variants
    for each row execute function app.seller_session_guard_variant();
create trigger seller_variant_retain before update or delete on app.seller_session_variants
    for each row execute function app.dpp_immutable();

create function app.seller_session_offer_complete() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
    if (select count(*) from app.seller_session_variants where offer_version_id=new.id)<>new.variant_count then
        raise exception 'seller_offer_variants_incomplete';
    end if;
    return new;
end $$;
create constraint trigger seller_offer_complete after insert on app.seller_session_offer_versions
    deferrable initially deferred for each row execute function app.seller_session_offer_complete();

create function app.seller_session_guard_availability() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare v app.seller_session_offer_versions%rowtype; seller uuid; minutes integer; normalized smallint[];
begin
    select * into strict v from app.seller_session_offer_versions where id=new.offer_version_id;
    select provider_subject_id into strict seller from app.dpp_practice_sessions where id=v.session_id;
    perform app.dpp_lock_subjects(array[seller]);
    if tg_op='UPDATE' then
        if old.withdrawn_at is not null or new.withdrawn_at is null or
           (to_jsonb(old)-'withdrawn_at') is distinct from (to_jsonb(new)-'withdrawn_at') then
            raise exception 'seller_availability_immutable';
        end if;
        return new;
    end if;
    select coalesce(array_agg(distinct x order by x),array[]::smallint[]) into normalized from unnest(new.start_minutes) x;
    if new.withdrawn_at is not null or not app.seller_session_offer_current(v.id)
       or not app.seller_session_seller_allowed(v.session_id)
       or new.start_minutes is distinct from normalized then
        raise exception 'seller_availability_invalid';
    end if;
    select min(r.duration_minutes) into minutes from app.seller_session_variants m
        join app.dpp_session_revisions r on r.id=m.revision_id where m.offer_version_id=v.id;
    if minutes is null or new.ends_at-new.starts_at<make_interval(mins=>minutes) then
        raise exception 'seller_availability_too_short';
    end if;
    return new;
end $$;
create trigger seller_availability_guard before insert or update on app.seller_session_availability
    for each row execute function app.seller_session_guard_availability();
create trigger seller_availability_retain before delete on app.seller_session_availability
    for each row execute function app.dpp_immutable();

create function app.seller_session_guard_break() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
    perform app.dpp_lock_subjects(array[new.seller_user_id]);
    if tg_op='UPDATE' then
        if old.withdrawn_at is not null or new.withdrawn_at is null or
           (to_jsonb(old)-'withdrawn_at') is distinct from (to_jsonb(new)-'withdrawn_at') then
            raise exception 'seller_break_immutable';
        end if;
        return new;
    end if;
    if new.withdrawn_at is not null or not exists (
        select from app.auth_subjects a where a.user_id=new.seller_user_id and a.deletion_state='active'
          and (a.role='teacher' or exists (
               select from app.pro_family_rights fr join app.credentials cr on cr.id=fr.credential_id
               where fr.user_id=a.user_id and fr.ended_at is null and cr.status='active'))
    ) then raise exception 'seller_break_ineligible'; end if;
    if exists (
        select from app.dpp_participant_time_claims c
        where c.subject_id=new.seller_user_id and c.active
          and tstzrange(c.starts_at,c.ends_at,'[)') && tstzrange(new.starts_at,new.ends_at,'[)')
          and not exists (
              select from app.dpp_reservations r where r.id=c.reservation_id
                and not app.company_session_holds_time(r.id)
                and r.state='active' and r.expires_at<=clock_timestamp()
                and not exists (
                    select from app.dpp_paid_booking b where b.reservation_id=r.id
                      and not exists(select from app.dpp_booking_adjustment ha where ha.booking_id=b.id and ha.event_kind='refund')
                      and not exists(select from app.dpp_refund_requests hq where hq.booking_id=b.id)
                      and not exists(
                          select from app.dpp_session_disputes hd join app.dpp_dispute_outcomes ho using(dispute_ref)
                          join app.dpp_price_snapshot hs on hs.reservation_id=b.reservation_id
                          where hd.booking_id=b.id and ho.outcome='lost' and ho.credited_ore>=hs.gross_ore)
                )
          )
    ) or exists (
        select from app.dpp_paid_booking b join app.dpp_price_snapshot sn using(reservation_id)
        where new.seller_user_id in (sn.seller,sn.buyer)
          and tstzrange(sn.start_at,sn.end_at,'[)') && tstzrange(new.starts_at,new.ends_at,'[)')
          and not exists(select from app.dpp_booking_adjustment ha where ha.booking_id=b.id and ha.event_kind='refund')
          and not exists(select from app.dpp_refund_requests hq where hq.booking_id=b.id)
          and not exists(
              select from app.dpp_session_disputes hd join app.dpp_dispute_outcomes ho using(dispute_ref)
              join app.dpp_price_snapshot hs on hs.reservation_id=b.reservation_id
              where hd.booking_id=b.id and ho.outcome='lost' and ho.credited_ore>=hs.gross_ore)
    ) or exists (
        select from app.dpp_reservations r where new.seller_user_id in (r.provider_subject_id,r.recipient_subject_id)
          and app.company_session_holds_time(r.id)
          and tstzrange(r.starts_at,r.ends_at,'[)') && tstzrange(new.starts_at,new.ends_at,'[)')
    ) then raise exception using errcode='23P01',message='seller_break_reserved'; end if;
    return new;
end $$;
create trigger seller_break_guard before insert or update on app.seller_session_breaks
    for each row execute function app.seller_session_guard_break();
create trigger seller_break_retain before delete on app.seller_session_breaks
    for each row execute function app.dpp_immutable();

create function app.seller_session_validate_start(
    p_revision uuid,p_window uuid,p_start timestamptz,p_end timestamptz
) returns void language plpgsql set search_path=pg_catalog,app as $$
declare w app.seller_session_availability%rowtype;
        v app.seller_session_offer_versions%rowtype;
        r app.dpp_session_revisions%rowtype; seller uuid;
begin
    select * into strict r from app.dpp_session_revisions where id=p_revision;
    if p_window is null then
        if exists(select from app.seller_session_offer_versions where session_id=r.session_id) then
            raise exception 'seller_availability_required';
        end if;
        return;
    end if;
    select * into strict w from app.seller_session_availability where id=p_window;
    select * into strict v from app.seller_session_offer_versions where id=w.offer_version_id;
    select provider_subject_id into strict seller from app.dpp_practice_sessions where id=v.session_id;
    perform app.dpp_lock_subjects(array[seller]);
    select * into strict w from app.seller_session_availability where id=p_window;
    select * into strict v from app.seller_session_offer_versions where id=w.offer_version_id;
    if not app.seller_session_offer_current(v.id) or w.withdrawn_at is not null
       or not app.seller_session_seller_allowed(v.session_id)
       or not exists(select from app.seller_session_variants where offer_version_id=v.id and revision_id=r.id)
       or p_start<w.starts_at or p_end>w.ends_at
       or p_end-p_start<>make_interval(mins=>r.duration_minutes)
       or not app.seller_session_start_allowed(p_start,w.start_minutes)
       or p_start<=clock_timestamp()+make_interval(mins=>v.notice_minutes)
       or p_start>clock_timestamp()+interval '1080 hours' then
        raise exception 'seller_selected_time_unavailable';
    end if;
end $$;

create function app.seller_session_guard_slot() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
begin
    perform app.seller_session_validate_start(
        new.session_revision_id,new.seller_availability_id,new.starts_at,new.ends_at);
    return new;
end $$;
create trigger seller_slot_guard before insert on app.dpp_practice_slots
    for each row execute function app.seller_session_guard_slot();

create function app.seller_session_guard_reservation() returns trigger
language plpgsql set search_path=pg_catalog,app as $$
declare sl app.dpp_practice_slots%rowtype; s app.dpp_practice_sessions%rowtype;
begin
    select * into strict sl from app.dpp_practice_slots where id=new.slot_id;
    select ps.* into strict s from app.dpp_session_revisions r
        join app.dpp_practice_sessions ps on ps.id=r.session_id where r.id=sl.session_revision_id;
    if s.origin not in ('teacher','pro') then return new; end if;
    perform app.dpp_lock_subjects(array[new.provider_subject_id,new.recipient_subject_id]);
    if not app.seller_session_seller_allowed(s.id) then raise exception 'seller_reservation_ineligible'; end if;
    perform app.seller_session_validate_start(
        sl.session_revision_id,sl.seller_availability_id,new.starts_at,new.ends_at);
    if exists (
        select from app.seller_session_breaks b where b.seller_user_id=new.provider_subject_id
          and b.withdrawn_at is null
          and tstzrange(b.starts_at,b.ends_at,'[)') && tstzrange(new.starts_at,new.ends_at,'[)')
    ) then raise exception using errcode='23P01',message='seller_reservation_during_break'; end if;
    return new;
end $$;
create trigger seller_reservation_guard before insert on app.dpp_reservations
    for each row execute function app.seller_session_guard_reservation();

do $seller_permissions$
declare relation text;
begin
    foreach relation in array array['seller_session_offer_versions','seller_session_variants',
                                   'seller_session_availability','seller_session_breaks'] loop
        execute format('alter table app.%I enable row level security',relation);
        execute format('revoke all on app.%I from public,anon,authenticated,service_role',relation);
    end loop;
end $seller_permissions$;
revoke all on function app.seller_session_seller_allowed(uuid),
    app.seller_session_offer_current(uuid),app.seller_session_start_allowed(timestamptz,smallint[]),
    app.seller_session_guard_offer_version(),app.seller_session_guard_variant(),
    app.seller_session_offer_complete(),app.seller_session_guard_availability(),
    app.seller_session_guard_break(),app.seller_session_validate_start(uuid,uuid,timestamptz,timestamptz),
    app.seller_session_guard_slot(),app.seller_session_guard_reservation()
    from public,anon,authenticated,service_role;
