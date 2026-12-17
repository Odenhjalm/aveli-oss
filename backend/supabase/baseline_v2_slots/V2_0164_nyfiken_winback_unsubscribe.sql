create table app.nyfiken_winback_unsubscribe_links (
  token_digest text not null,
  address_digest text not null,
  purpose text not null default 'nyfiken_winback',
  issued_at timestamptz not null default clock_timestamp(),
  constraint nyfiken_winback_unsubscribe_links_pkey primary key (token_digest),
  constraint nyfiken_winback_unsubscribe_links_token_digest_check
    check (token_digest ~ '^[0-9a-f]{64}$'),
  constraint nyfiken_winback_unsubscribe_links_address_digest_check
    check (address_digest ~ '^[0-9a-f]{64}$'),
  constraint nyfiken_winback_unsubscribe_links_purpose_check
    check (purpose = 'nyfiken_winback'),
  constraint nyfiken_winback_unsubscribe_links_binding_key
    unique (token_digest, address_digest, purpose)
);

create table app.nyfiken_winback_suppressions (
  address_digest text not null,
  purpose text not null default 'nyfiken_winback',
  opted_out_at timestamptz not null default clock_timestamp(),
  source_token_digest text not null,
  constraint nyfiken_winback_suppressions_pkey primary key (address_digest, purpose),
  constraint nyfiken_winback_suppressions_address_digest_check
    check (address_digest ~ '^[0-9a-f]{64}$'),
  constraint nyfiken_winback_suppressions_purpose_check
    check (purpose = 'nyfiken_winback'),
  constraint nyfiken_winback_suppressions_source_binding_fkey
    foreign key (source_token_digest, address_digest, purpose)
    references app.nyfiken_winback_unsubscribe_links
      (token_digest, address_digest, purpose)
);

create function app.prevent_nyfiken_winback_preference_mutation()
returns trigger language plpgsql set search_path = pg_catalog as $$
begin
  raise exception using
    errcode = 'P0001', message = 'NYFIKEN_UNSUBSCRIBE_IMMUTABLE';
end;
$$;

create trigger nyfiken_winback_unsubscribe_links_append_only
before update or delete on app.nyfiken_winback_unsubscribe_links
for each row execute function app.prevent_nyfiken_winback_preference_mutation();

create trigger nyfiken_winback_suppressions_append_only
before update or delete on app.nyfiken_winback_suppressions
for each row execute function app.prevent_nyfiken_winback_preference_mutation();

alter table app.nyfiken_winback_unsubscribe_links enable row level security;
alter table app.nyfiken_winback_suppressions enable row level security;
revoke all on app.nyfiken_winback_unsubscribe_links
  from public, anon, authenticated, service_role;
revoke all on app.nyfiken_winback_suppressions
  from public, anon, authenticated, service_role;
revoke all on function app.prevent_nyfiken_winback_preference_mutation()
  from public, anon, authenticated, service_role;
