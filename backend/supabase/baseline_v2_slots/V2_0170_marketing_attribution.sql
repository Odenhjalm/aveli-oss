create table app.marketing_attribution (
  token_hash text primary key check (token_hash ~ '^[0-9a-f]{64}$'),
  campaign_id text,
  adset_id text,
  ad_id text,
  consent_version integer not null check (consent_version = 3),
  arrived_at timestamptz not null default now(),
  expires_at timestamptz not null default now() + interval '30 days',
  user_id uuid unique references app.auth_subjects(user_id) on delete cascade,
  registered_at timestamptz,
  event_id_sha256 text unique,
  meta_received_at timestamptz,
  revoked boolean not null default false,
  constraint marketing_attribution_ids check (
    (revoked and campaign_id is null and adset_id is null and ad_id is null
      and user_id is null and registered_at is null
      and event_id_sha256 is null and meta_received_at is null)
    or (not revoked and campaign_id ~ '^[0-9]{5,25}$'
      and adset_id ~ '^[0-9]{5,25}$' and ad_id ~ '^[0-9]{5,25}$'
      and campaign_id is not null and adset_id is not null and ad_id is not null)
  ),
  constraint marketing_attribution_registration check (
    (user_id is null and registered_at is null and event_id_sha256 is null
      and meta_received_at is null)
    or (user_id is not null and registered_at is not null)
  ),
  constraint marketing_attribution_event_hash check (
    event_id_sha256 is null or event_id_sha256 ~ '^[0-9a-f]{64}$'
  ),
  constraint marketing_attribution_receipt check (
    meta_received_at is null or event_id_sha256 is not null
  ),
  constraint marketing_attribution_retention check (
    expires_at > arrived_at and expires_at <= arrived_at + interval '30 days'
  )
);
create index marketing_attribution_arrival_idx on app.marketing_attribution(arrived_at);
create index marketing_attribution_expiry_idx on app.marketing_attribution(expires_at);
alter table app.marketing_attribution enable row level security;
revoke all on app.marketing_attribution from public, anon, authenticated;
