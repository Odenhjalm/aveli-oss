alter table app.special_offer_package_description_generations
  add column if not exists request_id text;

do $$
begin
  if not exists (
    select 1
      from pg_constraint
     where connamespace = 'app'::regnamespace
       and conrelid = 'app.special_offer_package_description_generations'::regclass
       and conname = 'special_offer_package_description_generations_request_id_check'
  ) then
    alter table app.special_offer_package_description_generations
      add constraint special_offer_package_description_generations_request_id_check
      check (
        request_id is null
        or (
          btrim(request_id) <> ''
          and char_length(request_id) <= 128
          and request_id !~ '[[:cntrl:]]'
        )
      );
  end if;
end;
$$;

create unique index if not exists special_offer_package_description_generations_request_key
  on app.special_offer_package_description_generations (special_offer_id, request_id)
  where request_id is not null;

comment on column app.special_offer_package_description_generations.request_id is
  'Optional generation-level idempotency key scoped to a Special Offer package-description generation request.';
