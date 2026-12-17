create table app.company_session_sms (
    order_id uuid not null references app.company_session_contacts(order_id) on delete cascade,
    occasion text not null check (occasion in ('confirmation','reminder')),
    due_at timestamptz not null,
    status text not null default 'pending'
        check (status in ('pending','dispatching','accepted','failed','skipped','uncertain')),
    attempts integer not null default 0 check (attempts between 0 and 4),
    attempted_at timestamptz,
    provider_reference text,
    primary key (order_id, occasion)
);
create index company_session_sms_due on app.company_session_sms(due_at, order_id)
    where status='pending';
alter table app.company_session_sms enable row level security;
revoke all on app.company_session_sms from public, anon, authenticated, service_role;
