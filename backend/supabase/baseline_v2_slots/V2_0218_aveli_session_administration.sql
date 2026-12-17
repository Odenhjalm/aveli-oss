create table app.teacher_session_categories (
    id uuid primary key default gen_random_uuid(),
    author_user_id uuid not null references app.auth_subjects(user_id),
    name text not null check (length(name) between 1 and 120 and name=btrim(name) and name !~ '[[:cntrl:]]'),
    unique(id, author_user_id)
);
create unique index teacher_session_category_name on app.teacher_session_categories(author_user_id, lower(name));
create trigger teacher_session_category_retain before update or delete on app.teacher_session_categories
    for each row execute function app.dpp_immutable();
alter table app.dpp_practice_sessions add column teacher_category_id uuid,
    add constraint teacher_category_selling_ground check (teacher_category_id is null or origin in ('teacher','aveli_ab')),
    add constraint teacher_category_owner foreign key(teacher_category_id,provider_subject_id)
        references app.teacher_session_categories(id,author_user_id);
create index teacher_category_session on app.dpp_practice_sessions(teacher_category_id) where teacher_category_id is not null;

create table app.company_session_contacts (
    order_id uuid primary key references app.company_session_purchases(order_id),
    callback_number text not null check (callback_number ~ '^\+[1-9][0-9]{6,14}$'),
    purge_at timestamptz not null
);
create index company_session_contact_expiry on app.company_session_contacts(purge_at);

create function app.company_contact_purchase_transition() returns trigger language plpgsql set search_path=pg_catalog,app as $$
begin
    if new.cancelled_at is not null or new.fulfilled_at is not null then
        delete from app.company_session_contacts where order_id=new.order_id;
    elsif old.confirmed_at is null and new.confirmed_at is not null then
        update app.company_session_contacts set purge_at=r.ends_at from app.dpp_reservations r
          where order_id=new.order_id and r.id=new.reservation_id;
    end if;
    return new;
end $$;
create trigger company_contact_purchase after update of cancelled_at,fulfilled_at,confirmed_at on app.company_session_purchases
    for each row execute function app.company_contact_purchase_transition();
create function app.company_contact_reservation_end() returns trigger language plpgsql set search_path=pg_catalog,app as $$
begin
    delete from app.company_session_contacts c using app.company_session_purchases p
      where p.reservation_id=new.id and c.order_id=p.order_id;
    return new;
end $$;
create trigger company_contact_reservation after update of state on app.dpp_reservations
    for each row when (new.state <> 'active') execute function app.company_contact_reservation_end();
create function app.company_contact_close_subject() returns trigger language plpgsql set search_path=pg_catalog,app as $$
begin
    delete from app.company_session_contacts c using app.company_session_purchases p, app.dpp_reservations r
      where p.order_id=c.order_id and r.id=p.reservation_id and new.user_id in (r.recipient_subject_id,r.provider_subject_id);
    return new;
end $$;
create trigger company_contact_close after update of deletion_state on app.auth_subjects
    for each row when (new.deletion_state <> 'active') execute function app.company_contact_close_subject();
alter table app.company_session_contacts enable row level security;
alter table app.teacher_session_categories enable row level security;
revoke all on app.company_session_contacts, app.teacher_session_categories from public,anon,authenticated,service_role;
revoke all on function app.company_contact_purchase_transition(),app.company_contact_reservation_end(),
    app.company_contact_close_subject() from public,anon,authenticated,service_role;
