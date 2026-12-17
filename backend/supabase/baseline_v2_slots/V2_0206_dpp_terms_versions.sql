-- Illustrative fixtures only. Replace both before real use. Never reuse a test acceptance.

create table app.dpp_seller_terms_versions (
 version_ref text primary key check (version_ref ~ '^DPP-SV-[0-9]+\.[0-9]+$'),
 full_text bytea not null check (octet_length(full_text) > 0),
 document_sha256 text not null check (document_sha256 = encode(sha256(full_text),'hex')),
 receipt_ref text not null check (btrim(receipt_ref) <> ''),
 valid_from timestamptz not null,
 recorded_at timestamptz not null default statement_timestamp(),
 unique (version_ref, document_sha256)
);
create table app.dpp_seller_terms_acceptances (
 id uuid primary key default gen_random_uuid(),
 mode text not null check (mode in ('test','live')),
 seller uuid not null references app.auth_subjects(user_id),
 version_ref text not null,
 document_sha256 text not null,
 status_declaration text not null check (status_declaration in ('private_person','trader')),
 trader_identity jsonb,
 accepted_at timestamptz not null default statement_timestamp(),
 command_id uuid not null unique,
 foreign key (version_ref, document_sha256) references app.dpp_seller_terms_versions(version_ref, document_sha256),
 check ((status_declaration = 'trader') = (trader_identity is not null)),
 check (trader_identity is null or jsonb_typeof(trader_identity) = 'object')
);
create index dpp_seller_terms_acceptances_seller_idx on app.dpp_seller_terms_acceptances(seller, mode, accepted_at desc);
create index dpp_seller_terms_acceptances_version_idx on app.dpp_seller_terms_acceptances(version_ref, document_sha256);
create table app.dpp_buyer_terms_versions (
 version_ref text primary key check (version_ref ~ '^DPP-KV-[0-9]+\.[0-9]+$'),
 full_text bytea not null check (octet_length(full_text) > 0),
 document_sha256 text not null check (document_sha256 = encode(sha256(full_text),'hex')),
 receipt_ref text not null check (btrim(receipt_ref) <> ''),
 valid_from timestamptz not null,
 recorded_at timestamptz not null default statement_timestamp(),
 unique (version_ref, document_sha256)
);
create table app.dpp_buyer_terms_acceptances (
 reservation_id uuid primary key references app.dpp_reservations(id),
 buyer uuid not null references app.auth_subjects(user_id),
 version_ref text not null,
 document_sha256 text not null,
 accepted_at timestamptz not null default statement_timestamp(),
 command_id uuid not null unique,
 foreign key (version_ref, document_sha256) references app.dpp_buyer_terms_versions(version_ref, document_sha256)
);
create index dpp_buyer_terms_acceptances_buyer_idx on app.dpp_buyer_terms_acceptances(buyer);
create index dpp_buyer_terms_acceptances_version_idx on app.dpp_buyer_terms_acceptances(version_ref, document_sha256);

create function app.dpp_guard_buyer_terms_acceptance() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if not exists(select from app.dpp_reservations where id=new.reservation_id and recipient_subject_id=new.buyer) then
  raise exception 'dpp_buyer_terms_acceptance_not_the_buyer';
 end if;
 return new;
end $$;
create trigger dpp_buyer_terms_acceptance_guard before insert on app.dpp_buyer_terms_acceptances
 for each row execute function app.dpp_guard_buyer_terms_acceptance();

create trigger dpp_seller_terms_versions_immutable before update or delete on app.dpp_seller_terms_versions for each row execute function app.dpp_pc_immutable();
create trigger dpp_seller_terms_acceptances_immutable before update or delete on app.dpp_seller_terms_acceptances for each row execute function app.dpp_pc_immutable();
create trigger dpp_buyer_terms_versions_immutable before update or delete on app.dpp_buyer_terms_versions for each row execute function app.dpp_pc_immutable();
create trigger dpp_buyer_terms_acceptances_immutable before update or delete on app.dpp_buyer_terms_acceptances for each row execute function app.dpp_pc_immutable();
alter table app.dpp_seller_terms_versions enable row level security;
alter table app.dpp_seller_terms_acceptances enable row level security;
alter table app.dpp_buyer_terms_versions enable row level security;
alter table app.dpp_buyer_terms_acceptances enable row level security;
revoke all on app.dpp_seller_terms_versions, app.dpp_seller_terms_acceptances, app.dpp_buyer_terms_versions, app.dpp_buyer_terms_acceptances
 from public, anon, authenticated, service_role;
revoke all on function app.dpp_guard_buyer_terms_acceptance() from public, anon, authenticated, service_role;

insert into app.dpp_seller_terms_versions
  (version_ref, full_text, document_sha256, receipt_ref, valid_from)
values (
  'DPP-SV-0.1',
  convert_to($fixture$Synthetic seller terms fixture. For testing only. No legal effect.
$fixture$, 'UTF8'),
  'c7e6163ebbcb083474abdd3eb9f7b4fd8e399e414cab898177a4009a70651374',
  'fixture:seller:0.1',
  '2000-01-01T00:00:00+00:00'
);

insert into app.dpp_buyer_terms_versions
  (version_ref, full_text, document_sha256, receipt_ref, valid_from)
values (
  'DPP-KV-0.1',
  convert_to($fixture$Synthetic buyer terms fixture. For testing only. No legal effect.
$fixture$, 'UTF8'),
  '68ab4eb1c3b31876b08773758775e1d73d0a25b1e9da593cecfa8d961b9d2d1c',
  'fixture:buyer:0.1',
  '2000-01-01T00:00:00+00:00'
);
