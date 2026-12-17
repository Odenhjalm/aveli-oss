alter type app.membership_source add value if not exists 'free';

do $$
begin
  if not exists (
    select 1
    from pg_constraint c
    join pg_class rel on rel.oid = c.conrelid
    join pg_namespace n on n.oid = rel.relnamespace
    where n.nspname = 'app'
      and rel.relname = 'memberships'
      and c.conname = 'memberships_free_expires_at_null_check'
  ) then
    alter table app.memberships
      add constraint memberships_free_expires_at_null_check
      check (
        source::text <> 'free'
        or expires_at is null
      );
  end if;
end $$;

do $$
begin
  if not exists (
    select 1
    from pg_constraint c
    join pg_class rel on rel.oid = c.conrelid
    join pg_namespace n on n.oid = rel.relnamespace
    where n.nspname = 'app'
      and rel.relname = 'memberships'
      and c.conname = 'memberships_free_provider_identity_null_check'
  ) then
    alter table app.memberships
      add constraint memberships_free_provider_identity_null_check
      check (
        source::text <> 'free'
        or (
          provider_customer_id is null
          and provider_subscription_id is null
        )
      );
  end if;
end $$;

do $$
begin
  if not exists (
    select 1
    from pg_constraint c
    join pg_class rel on rel.oid = c.conrelid
    join pg_namespace n on n.oid = rel.relnamespace
    where n.nspname = 'app'
      and rel.relname = 'memberships'
      and c.conname = 'memberships_free_provider_null_check'
  ) then
    alter table app.memberships
      add constraint memberships_free_provider_null_check
      check (
        source::text <> 'free'
        or provider is null
      );
  end if;
end $$;

create type app.membership_tier_election as enum (
  'free',
  'paid'
);

create table if not exists app.membership_tier_elections (
  user_id uuid not null,
  elected_tier app.membership_tier_election not null,
  elected_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint membership_tier_elections_pkey primary key (user_id),
  constraint membership_tier_elections_user_id_fkey
    foreign key (user_id) references app.auth_subjects (user_id)
);
