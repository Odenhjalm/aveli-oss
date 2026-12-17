alter table app.memberships
  add column if not exists provider text;

do $$
begin
  if not exists (
    select 1
    from pg_constraint c
    join pg_class rel on rel.oid = c.conrelid
    join pg_namespace n on n.oid = rel.relnamespace
    where n.nspname = 'app'
      and rel.relname = 'memberships'
      and c.conname = 'memberships_provider_supported_check'
  ) then
    alter table app.memberships
      add constraint memberships_provider_supported_check
      check (
        provider is null
        or provider in ('stripe', 'apple_iap', 'google_play_billing')
      );
  end if;
end $$;

create index if not exists memberships_provider_idx
  on app.memberships (provider)
  where provider is not null;

comment on column app.memberships.provider is
  'Canonical payment provider identity for purchase-backed memberships. Accepted values: stripe, apple_iap, google_play_billing. Null means unknown or non-provider-backed.';
