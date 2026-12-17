create table app.email_opt_outs (
  address_digest text primary key check (address_digest ~ '^[0-9a-f]{64}$'),
  opted_out_at timestamptz not null default clock_timestamp()
);
alter table app.email_opt_outs enable row level security;
revoke all on app.email_opt_outs from public, anon, authenticated, service_role;
