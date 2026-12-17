-- Install independently in a private backend database; never expose through the Data API.
create schema ku90;
revoke all on schema ku90 from public;
create table ku90.mandate (
    actor uuid not null, period integer not null, duty text not null
        check (duty in ('reporter','finance','seller')),
    subject uuid not null, evidence uuid not null,
    primary key (actor, period, duty, subject)
);
-- Let the read service lock a matching mandate until its read and audit commit,
-- without giving it any UPDATE privilege on the underlying mandate.
create view ku90.current_mandate as
    select actor, period, duty, subject from ku90.mandate for share;
-- subject is an opaque seller reference; for period-wide duties it is the acting account.
create table ku90.record (
    id uuid primary key, period integer not null, subject uuid not null,
    kind text not null, saved_at timestamptz not null, delete_on date not null,
    body bytea not null, seq bigint generated always as identity unique
);
create index on ku90.record(period, subject, kind, seq);
-- Ordered pagination without scanning unrelated encrypted tax records.
create index on ku90.record(period, subject, seq) where kind in ('trade_sale','trade_purchase');
create index on ku90.record(period, seq) where kind='trade_sale';
create table ku90.audit (
    actor uuid not null, period integer not null, ref uuid not null,
    operation text not null, at timestamptz not null
);
-- Control data stays outside payload backups. Tombstones outlive eligible backups.
create table ku90.erasure (id uuid primary key, at timestamptz not null, category text not null, outcome text not null);
create table ku90.backup (id uuid primary key, at timestamptz not null, body bytea not null);
create table ku90.hold (id uuid primary key references ku90.record on delete cascade, reason_ref uuid not null,
    owner uuid not null, review_on date not null);
revoke all on all tables in schema ku90 from public;

-- One successful scheduler checkpoint, committed atomically with erasures.
create table ku90.last_sweep (
    singleton boolean primary key check (singleton),
    local_day date not null, completed_at timestamptz not null, erased integer not null
);
revoke all on ku90.last_sweep from public;
