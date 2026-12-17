create table app.dpp_issued_checkout (
    reservation_id uuid primary key,
    mode text not null check(mode in ('test','live')),
    checkout_ref text not null unique check (checkout_ref like 'cs\_%' escape '\'),
    transfer_group text not null unique check (btrim(transfer_group)<>''),
    command_id uuid not null unique,
    foreign key(reservation_id,mode) references app.dpp_price_snapshot(reservation_id,mode)
);
create trigger dpp_issued_checkout_immutable before update or delete or truncate on app.dpp_issued_checkout
for each statement execute function app.dpp_reject_mutation();

create table app.dpp_money_event_receipt (
    event_id text primary key,
    event_type text not null,
    api_version text not null,
    received_at timestamptz not null default clock_timestamp(),
    mode text not null check(mode in ('test','live')),
    payload_sha256 text not null check(payload_sha256 ~ '^[a-f0-9]{64}$'),
    reservation_id uuid references app.dpp_issued_checkout,
    object_ref text,
    outcome text not null check(outcome in ('accepted','ignored_unknown_type','ignored_mode_mismatch','ignored_uncorrelated')),
    work_status text not null check(work_status in ('pending','done','review','ignored')),
    attempts integer not null default 0,
    next_attempt_at timestamptz not null default clock_timestamp(),
    result text,
    check ((outcome='accepted' and reservation_id is not null and object_ref is not null and work_status<>'ignored')
           or (outcome<>'accepted' and work_status='ignored'))
);
create index dpp_money_receipt_pending on app.dpp_money_event_receipt(next_attempt_at) where work_status='pending';
alter table app.dpp_issued_checkout enable row level security;
alter table app.dpp_money_event_receipt enable row level security;
revoke all on app.dpp_issued_checkout,app.dpp_money_event_receipt from public,anon,authenticated,service_role;
