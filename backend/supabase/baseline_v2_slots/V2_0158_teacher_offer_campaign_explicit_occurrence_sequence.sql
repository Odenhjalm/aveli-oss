alter table app.teacher_offer_campaigns
  alter column letter_title drop not null,
  alter column letter_subject drop not null,
  alter column letter_heading drop not null,
  alter column letter_body drop not null,
  alter column letter_paragraph_secondary drop not null,
  alter column letter_cta_label drop not null,
  add column content_source_kind text not null default 'legacy_campaign',
  add column occurrence_schedule_revision bigint not null default 0,
  add column occurrence_schedule_hash text,
  add column legacy_content_promoted_at timestamptz,
  add column legacy_seed_occurrence_id uuid,
  add column legacy_seed_content_hash text,
  add column occurrence_content_freeze_hash text,
  add column recurrence_completed_at timestamptz,
  add column cancellation_source_status text,
  add column preview_composition_version integer;

alter table app.teacher_offer_campaigns
  add constraint teacher_offer_campaigns_content_source_kind_check
    check (content_source_kind in ('legacy_campaign', 'occurrence')),
  add constraint teacher_offer_campaigns_schedule_revision_check
    check (occurrence_schedule_revision >= 0),
  add constraint teacher_offer_campaigns_schedule_hash_check
    check (
      occurrence_schedule_hash is null
      or occurrence_schedule_hash ~ '^[0-9a-f]{64}$'
    ),
  add constraint teacher_offer_campaigns_legacy_seed_hash_check
    check (
      legacy_seed_content_hash is null
      or legacy_seed_content_hash ~ '^[0-9a-f]{64}$'
    ),
  add constraint teacher_offer_campaigns_legacy_promotion_group_check
    check (
      (
        legacy_content_promoted_at is null
        and legacy_seed_occurrence_id is null
        and legacy_seed_content_hash is null
      )
      or (
        legacy_content_promoted_at is not null
        and legacy_seed_occurrence_id is not null
        and legacy_seed_content_hash is not null
        and content_source_kind = 'occurrence'
      )
    ),
  add constraint teacher_offer_campaigns_content_freeze_hash_check
    check (
      occurrence_content_freeze_hash is null
      or occurrence_content_freeze_hash ~ '^[0-9a-f]{64}$'
    ),
  add constraint teacher_offer_campaigns_cancellation_source_check
    check (
      cancellation_source_status is null
      or cancellation_source_status in ('draft', 'sending')
    ),
  add constraint teacher_offer_campaigns_preview_composition_version_check
    check (
      preview_composition_version is null
      or preview_composition_version > 0
    ),
  add constraint teacher_offer_campaigns_occurrence_start_freeze_group_check
    check (
      content_source_kind <> 'occurrence'
      or (
        (lifecycle_status = 'draft'
          and dispatched_at is null
          and occurrence_content_freeze_hash is null)
        or (lifecycle_status in ('sending', 'sent')
          and dispatched_at is not null
          and occurrence_content_freeze_hash is not null)
        or (lifecycle_status = 'cancelled' and (
          (cancellation_source_status = 'draft'
            and dispatched_at is null
            and occurrence_content_freeze_hash is null)
          or (cancellation_source_status = 'sending'
            and dispatched_at is not null
            and occurrence_content_freeze_hash is not null)
        ))
        or (lifecycle_status = 'elapsed' and (
          (dispatched_at is null and occurrence_content_freeze_hash is null)
          or (dispatched_at is not null and occurrence_content_freeze_hash is not null)
        ))
      )
    );

alter table app.teacher_offer_campaigns
  drop constraint teacher_offer_campaigns_teacher_discard_audit_check;

alter table app.teacher_offer_campaigns
  add constraint teacher_offer_campaigns_teacher_cancellation_audit_check
    check (
      (
        cancelled_by is null
        and cancellation_reason is null
        and cancellation_source_status is null
      )
      or (
        lifecycle_status = 'cancelled'
        and cancelled_by is not null
        and (
          (
            cancellation_source_status = 'draft'
            and cancellation_reason = 'teacher_discarded_draft'
          )
          or (
            cancellation_source_status = 'sending'
            and cancellation_reason = 'teacher_cancelled_campaign'
          )
        )
      )
    );

create or replace function app.touch_teacher_offer_campaign_updated_at()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  new.updated_at := clock_timestamp();

  if row(
       new.letter_subject,
       new.letter_heading,
       new.letter_body,
       new.letter_paragraph_secondary,
       new.letter_cta_label
     ) is distinct from row(
       old.letter_subject,
       old.letter_heading,
       old.letter_body,
       old.letter_paragraph_secondary,
       old.letter_cta_label
     ) then
    new.content_updated_at := clock_timestamp();
  else
    new.content_updated_at := old.content_updated_at;
  end if;

  return new;
end;
$$;

create table if not exists app.teacher_offer_campaign_occurrences (
  id uuid not null default gen_random_uuid(),
  campaign_id uuid not null,
  ordinal smallint not null,
  stockholm_local_date date not null,
  stockholm_local_time time without time zone not null,
  timezone text not null default 'Europe/Stockholm',
  due_at timestamptz not null,
  send_until_at timestamptz not null,
  lifecycle_status text not null default 'planned',
  materialized_at timestamptz,
  completed_at timestamptz,
  missed_at timestamptz,
  cancelled_at timestamptz,
  draft_removed_at timestamptz,
  draft_removed_by uuid,
  draft_removal_reason text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint teacher_offer_campaign_occurrences_pkey primary key (id),
  constraint teacher_offer_campaign_occurrences_campaign_fkey
    foreign key (campaign_id)
    references app.teacher_offer_campaigns (id),
  constraint teacher_offer_campaign_occurrences_removed_by_fkey
    foreign key (draft_removed_by)
    references app.auth_subjects (user_id),
  constraint teacher_offer_campaign_occurrences_campaign_id_id_key
    unique (campaign_id, id),
  constraint teacher_offer_campaign_occurrences_ordinal_check
    check (ordinal between 1 and 365),
  constraint teacher_offer_campaign_occurrences_timezone_check
    check (timezone = 'Europe/Stockholm'),
  constraint teacher_offer_campaign_occurrences_window_check
    check (
      send_until_at > due_at
      and send_until_at <= due_at + interval '2 hours'
    ),
  constraint teacher_offer_campaign_occurrences_lifecycle_check
    check (
      lifecycle_status in (
        'planned',
        'materialized',
        'completed',
        'missed',
        'cancelled'
      )
    ),
  constraint teacher_offer_campaign_occurrences_lifecycle_times_check
    check (
      (
        lifecycle_status = 'planned'
        and materialized_at is null
        and completed_at is null
        and missed_at is null
        and cancelled_at is null
      )
      or (
        lifecycle_status = 'materialized'
        and materialized_at is not null
        and completed_at is null
        and missed_at is null
        and cancelled_at is null
      )
      or (
        lifecycle_status = 'completed'
        and completed_at is not null
        and missed_at is null
        and cancelled_at is null
      )
      or (
        lifecycle_status = 'missed'
        and materialized_at is null
        and completed_at is null
        and missed_at is not null
        and cancelled_at is null
      )
      or (
        lifecycle_status = 'cancelled'
        and completed_at is null
        and missed_at is null
        and cancelled_at is not null
      )
    ),
  constraint teacher_offer_campaign_occurrences_draft_removal_group_check
    check (
      (
        draft_removed_at is null
        and draft_removed_by is null
        and draft_removal_reason is null
      )
      or (
        draft_removed_at is not null
        and draft_removed_by is not null
        and draft_removal_reason = 'teacher_removed_draft_occurrence'
        and lifecycle_status = 'planned'
      )
    )
);

create unique index teacher_offer_campaign_occurrences_active_ordinal_key
  on app.teacher_offer_campaign_occurrences (campaign_id, ordinal)
  where draft_removed_at is null;

create unique index teacher_offer_campaign_occurrences_active_local_date_key
  on app.teacher_offer_campaign_occurrences (campaign_id, stockholm_local_date)
  where draft_removed_at is null;

create index teacher_offer_campaign_occurrences_campaign_order_idx
  on app.teacher_offer_campaign_occurrences (campaign_id, ordinal, id)
  where draft_removed_at is null;

create index teacher_offer_campaign_occurrences_due_work_idx
  on app.teacher_offer_campaign_occurrences (due_at, send_until_at, id)
  where lifecycle_status = 'planned' and draft_removed_at is null;

alter table app.teacher_offer_campaigns
  add constraint teacher_offer_campaigns_legacy_seed_occurrence_fkey
    foreign key (id, legacy_seed_occurrence_id)
    references app.teacher_offer_campaign_occurrences (campaign_id, id);

create or replace function app.guard_teacher_offer_campaign_occurrence_write()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  campaign_status text;
begin
  if tg_op = 'DELETE' then
    raise exception 'teacher offer campaign occurrences are retained';
  end if;

  select lifecycle_status
    into campaign_status
    from app.teacher_offer_campaigns
   where id = new.campaign_id;

  if tg_op = 'INSERT' and campaign_status is distinct from 'draft' then
    raise exception 'teacher offer campaign occurrence requires draft campaign';
  end if;

  if tg_op = 'UPDATE' then
    if new.campaign_id is distinct from old.campaign_id then
      raise exception 'teacher offer campaign occurrence campaign is immutable';
    end if;
    if row(
         new.ordinal,
         new.stockholm_local_date,
         new.stockholm_local_time,
         new.timezone,
         new.due_at,
         new.send_until_at,
         new.draft_removed_at,
         new.draft_removed_by,
         new.draft_removal_reason
       ) is distinct from row(
         old.ordinal,
         old.stockholm_local_date,
         old.stockholm_local_time,
         old.timezone,
         old.due_at,
         old.send_until_at,
         old.draft_removed_at,
         old.draft_removed_by,
         old.draft_removal_reason
       )
       and campaign_status is distinct from 'draft' then
      raise exception 'started teacher offer campaign schedule is immutable';
    end if;
    new.updated_at := clock_timestamp();
  end if;

  return new;
end;
$$;

create trigger teacher_offer_campaign_occurrences_write_guard
before insert or update or delete
on app.teacher_offer_campaign_occurrences
for each row
execute function app.guard_teacher_offer_campaign_occurrence_write();

create table if not exists app.teacher_offer_campaign_occurrence_contents (
  occurrence_id uuid not null,
  campaign_id uuid not null,
  letter_subject text,
  letter_heading text,
  letter_body text,
  letter_paragraph_secondary text,
  letter_cta_label text,
  content_revision bigint not null default 0,
  content_hash text,
  content_updated_at timestamptz,
  preview_sent_at timestamptz,
  preview_content_revision bigint,
  preview_composition_version integer,
  provenance text,
  current_generation_item_id uuid,
  seeded_from_legacy_content_hash text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint teacher_offer_campaign_occurrence_contents_pkey
    primary key (occurrence_id),
  constraint teacher_offer_campaign_occurrence_contents_occurrence_fkey
    foreign key (campaign_id, occurrence_id)
    references app.teacher_offer_campaign_occurrences (campaign_id, id),
  constraint teacher_offer_campaign_occurrence_contents_revision_check
    check (content_revision >= 0),
  constraint teacher_offer_campaign_occurrence_contents_complete_check
    check (
      (
        num_nonnulls(
          letter_subject,
          letter_heading,
          letter_body,
          letter_paragraph_secondary,
          letter_cta_label
        ) = 0
        and
        letter_subject is null
        and letter_heading is null
        and letter_body is null
        and letter_paragraph_secondary is null
        and letter_cta_label is null
        and content_revision = 0
        and content_hash is null
        and content_updated_at is null
        and provenance is null
        and current_generation_item_id is null
      )
      or (
        num_nonnulls(
          letter_subject,
          letter_heading,
          letter_body,
          letter_paragraph_secondary,
          letter_cta_label
        ) = 5
        and
        char_length(btrim(letter_subject)) between 1 and 160
        and char_length(btrim(letter_heading)) between 1 and 120
        and char_length(btrim(letter_body)) between 1 and 4000
        and char_length(btrim(letter_paragraph_secondary)) between 1 and 400
        and char_length(btrim(letter_cta_label)) between 1 and 40
        and content_revision > 0
        and content_hash ~ '^[0-9a-f]{64}$'
        and content_updated_at is not null
        and provenance in ('manual', 'generated', 'generated_then_edited')
      )
    ),
  constraint teacher_offer_campaign_occurrence_contents_preview_group_check
    check (
      (
        preview_sent_at is null
        and preview_content_revision is null
        and preview_composition_version is null
      )
      or (
        preview_sent_at is not null
        and preview_content_revision is not null
        and preview_content_revision > 0
        and preview_composition_version is not null
        and preview_composition_version > 0
      )
    ),
  constraint teacher_offer_campaign_occurrence_contents_provenance_binding_check
    check (
      (provenance = 'generated' and current_generation_item_id is not null)
      or provenance is distinct from 'generated'
    ),
  constraint teacher_offer_campaign_occurrence_contents_seed_hash_check
    check (
      seeded_from_legacy_content_hash is null
      or seeded_from_legacy_content_hash ~ '^[0-9a-f]{64}$'
    )
);

create index teacher_offer_campaign_occurrence_contents_campaign_idx
  on app.teacher_offer_campaign_occurrence_contents (campaign_id, occurrence_id);

create or replace function app.guard_teacher_offer_campaign_occurrence_content_write()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
declare
  campaign_status text;
begin
  if tg_op = 'DELETE' then
    raise exception 'teacher offer campaign occurrence content is retained';
  end if;

  select lifecycle_status
    into campaign_status
    from app.teacher_offer_campaigns
   where id = new.campaign_id;

  if campaign_status is distinct from 'draft' then
    raise exception 'teacher offer campaign occurrence content requires draft campaign';
  end if;
  if tg_op = 'UPDATE' and (
    new.campaign_id is distinct from old.campaign_id
    or new.occurrence_id is distinct from old.occurrence_id
  ) then
    raise exception 'teacher offer campaign occurrence content identity is immutable';
  end if;
  if tg_op = 'UPDATE' then
    new.updated_at := clock_timestamp();
  end if;
  return new;
end;
$$;

create trigger teacher_offer_campaign_occurrence_contents_write_guard
before insert or update or delete
on app.teacher_offer_campaign_occurrence_contents
for each row
execute function app.guard_teacher_offer_campaign_occurrence_content_write();

alter table app.teacher_offer_campaign_recipients
  add constraint teacher_offer_campaign_recipients_campaign_id_id_key
    unique (campaign_id, id);

create table if not exists app.teacher_offer_campaign_occurrence_recipients (
  id uuid not null default gen_random_uuid(),
  campaign_id uuid not null,
  occurrence_id uuid not null,
  base_recipient_id uuid not null,
  user_id uuid not null,
  eligibility_outcome text not null,
  eligibility_reason text,
  eligibility_evaluated_at timestamptz not null,
  notification_id uuid,
  cancelled_at timestamptz,
  cancellation_reason text,
  created_at timestamptz not null default now(),

  constraint teacher_offer_campaign_occurrence_recipients_pkey primary key (id),
  constraint teacher_offer_campaign_occurrence_recipients_occurrence_fkey
    foreign key (campaign_id, occurrence_id)
    references app.teacher_offer_campaign_occurrences (campaign_id, id),
  constraint teacher_offer_campaign_occurrence_recipients_base_fkey
    foreign key (campaign_id, base_recipient_id)
    references app.teacher_offer_campaign_recipients (campaign_id, id),
  constraint teacher_offer_campaign_occurrence_recipients_user_fkey
    foreign key (user_id) references app.auth_subjects (user_id),
  constraint teacher_offer_campaign_occurrence_recipients_notification_fkey
    foreign key (notification_id) references app.notifications (id),
  constraint teacher_offer_campaign_occurrence_recipients_unique_base
    unique (occurrence_id, base_recipient_id),
  constraint teacher_offer_campaign_occurrence_recipients_id_scope_key
    unique (campaign_id, occurrence_id, id),
  constraint teacher_offer_campaign_occurrence_recipients_outcome_check
    check (
      eligibility_outcome in (
        'eligible',
        'suppressed_ownership',
        'suppressed_consent',
        'no_email'
      )
    ),
  constraint teacher_offer_campaign_occurrence_recipients_notification_check
    check (
      (eligibility_outcome = 'eligible' and notification_id is not null)
      or (eligibility_outcome <> 'eligible' and notification_id is null)
    ),
  constraint teacher_offer_campaign_occurrence_recipients_cancellation_check
    check (
      (cancelled_at is null and cancellation_reason is null)
      or (
        cancelled_at is not null
        and cancellation_reason = 'teacher_cancelled_campaign'
      )
    )
);

create index teacher_offer_campaign_occurrence_recipients_reconcile_idx
  on app.teacher_offer_campaign_occurrence_recipients
  (campaign_id, occurrence_id, eligibility_outcome, id);

create index teacher_offer_campaign_occurrence_recipients_member_idx
  on app.teacher_offer_campaign_occurrence_recipients
  (user_id, eligibility_evaluated_at desc, occurrence_id);

create index teacher_offer_campaign_occurrence_recipients_notification_idx
  on app.teacher_offer_campaign_occurrence_recipients (notification_id)
  where notification_id is not null;

create table if not exists app.teacher_offer_campaign_content_generations (
  id uuid not null default gen_random_uuid(),
  campaign_id uuid not null,
  request_id text not null,
  actor_subject_id uuid not null,
  request_origin text not null default 'teacher_action',
  generation_profile text not null default 'teacher_offer_campaign_occurrence_sequence_v1',
  input_schema_version text not null default 'teacher_offer_campaign_occurrence_sequence_input_v1',
  input_payload jsonb not null,
  input_hash text not null,
  schedule_revision bigint not null,
  schedule_hash text not null,
  package_description_generation_id uuid not null,
  package_description_input_hash text not null,
  package_description_text_hash text not null,
  request_status text not null default 'accepted',
  accepted_at timestamptz not null default now(),
  started_at timestamptz,
  completed_at timestamptz,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint teacher_offer_campaign_content_generations_pkey primary key (id),
  constraint teacher_offer_campaign_content_generations_campaign_fkey
    foreign key (campaign_id) references app.teacher_offer_campaigns (id),
  constraint teacher_offer_campaign_content_generations_actor_fkey
    foreign key (actor_subject_id) references app.auth_subjects (user_id),
  constraint teacher_offer_campaign_content_generations_package_fkey
    foreign key (package_description_generation_id)
    references app.special_offer_package_description_generations (id),
  constraint teacher_offer_campaign_content_generations_request_key
    unique (campaign_id, request_id),
  constraint teacher_offer_campaign_content_generations_id_scope_key
    unique (campaign_id, id),
  constraint teacher_offer_campaign_content_generations_request_id_check
    check (btrim(request_id) <> ''),
  constraint teacher_offer_campaign_content_generations_origin_check
    check (request_origin = 'teacher_action'),
  constraint teacher_offer_campaign_content_generations_profile_check
    check (generation_profile = 'teacher_offer_campaign_occurrence_sequence_v1'),
  constraint teacher_offer_campaign_content_generations_input_schema_check
    check (input_schema_version = 'teacher_offer_campaign_occurrence_sequence_input_v1'),
  constraint teacher_offer_campaign_content_generations_input_check
    check (
      jsonb_typeof(input_payload) = 'object'
      and input_hash ~ '^[0-9a-f]{64}$'
    ),
  constraint teacher_offer_campaign_content_generations_schedule_check
    check (
      schedule_revision >= 0
      and schedule_hash ~ '^[0-9a-f]{64}$'
    ),
  constraint teacher_offer_campaign_content_generations_package_hashes_check
    check (
      package_description_input_hash ~ '^[0-9a-f]{64}$'
      and package_description_text_hash ~ '^[0-9a-f]{64}$'
    ),
  constraint teacher_offer_campaign_content_generations_status_check
    check (
      request_status in (
        'accepted', 'running', 'completed', 'partial', 'failed', 'stale'
      )
    ),
  constraint teacher_offer_campaign_content_generations_times_check
    check (
      (started_at is null or started_at >= accepted_at)
      and (completed_at is null or completed_at >= accepted_at)
      and (
        request_status in ('accepted', 'running')
        or completed_at is not null
      )
    ),
  constraint teacher_offer_campaign_content_generations_metadata_check
    check (jsonb_typeof(metadata) = 'object')
);

create index teacher_offer_campaign_content_generations_campaign_idx
  on app.teacher_offer_campaign_content_generations
  (campaign_id, accepted_at desc, id);

create table if not exists app.teacher_offer_campaign_content_generation_calls (
  id uuid not null default gen_random_uuid(),
  generation_id uuid not null,
  call_ordinal integer not null,
  assigned_occurrence_set_hash text not null,
  prompt_template_version text not null,
  prompt_template_hash text not null,
  output_schema_version text not null default 'teacher_offer_campaign_occurrence_sequence_output_v1',
  provider_name text not null,
  provider_model text not null,
  provider_model_version text,
  provider_generation_id text,
  call_status text not null default 'accepted',
  failure_reason text,
  generated_at timestamptz,
  completed_at timestamptz,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint teacher_offer_campaign_content_generation_calls_pkey primary key (id),
  constraint teacher_offer_campaign_content_generation_calls_generation_fkey
    foreign key (generation_id)
    references app.teacher_offer_campaign_content_generations (id),
  constraint teacher_offer_campaign_content_generation_calls_ordinal_key
    unique (generation_id, call_ordinal),
  constraint teacher_offer_campaign_content_generation_calls_id_scope_key
    unique (generation_id, id),
  constraint teacher_offer_campaign_content_generation_calls_ordinal_check
    check (call_ordinal > 0),
  constraint teacher_offer_campaign_content_generation_calls_assignment_check
    check (assigned_occurrence_set_hash ~ '^[0-9a-f]{64}$'),
  constraint teacher_offer_campaign_content_generation_calls_prompt_check
    check (
      btrim(prompt_template_version) <> ''
      and prompt_template_hash ~ '^[0-9a-f]{64}$'
    ),
  constraint teacher_offer_campaign_content_generation_calls_schema_check
    check (output_schema_version = 'teacher_offer_campaign_occurrence_sequence_output_v1'),
  constraint teacher_offer_campaign_content_generation_calls_provider_check
    check (
      btrim(provider_name) <> ''
      and btrim(provider_model) <> ''
      and (provider_model_version is null or btrim(provider_model_version) <> '')
      and (provider_generation_id is null or btrim(provider_generation_id) <> '')
    ),
  constraint teacher_offer_campaign_content_generation_calls_status_check
    check (call_status in ('accepted', 'running', 'completed', 'failed')),
  constraint teacher_offer_campaign_content_generation_calls_failure_check
    check (
      (call_status = 'failed' and coalesce(btrim(failure_reason), '') <> '')
      or (call_status <> 'failed' and failure_reason is null)
    ),
  constraint teacher_offer_campaign_content_generation_calls_metadata_check
    check (jsonb_typeof(metadata) = 'object')
);

create unique index teacher_offer_campaign_content_generation_calls_provider_key
  on app.teacher_offer_campaign_content_generation_calls
  (provider_name, provider_generation_id)
  where provider_generation_id is not null
    and provider_name <> 'fake_aveli_teacher_offer_campaign_provider';

create table if not exists app.teacher_offer_campaign_content_generation_items (
  id uuid not null default gen_random_uuid(),
  generation_id uuid not null,
  call_id uuid not null,
  campaign_id uuid not null,
  occurrence_id uuid not null,
  captured_content_revision bigint not null,
  captured_content_hash text,
  result_status text not null,
  result_reason text,
  normalized_content_hash text,
  subject_hash text,
  heading_hash text,
  body_hash text,
  closing_hash text,
  cta_label_hash text,
  validation_status text not null,
  validation_reason text,
  moderation_status text not null,
  moderation_reason text,
  persisted_content_revision bigint,
  parent_generation_item_id uuid,
  created_at timestamptz not null default now(),

  constraint teacher_offer_campaign_content_generation_items_pkey primary key (id),
  constraint teacher_offer_campaign_content_generation_items_call_fkey
    foreign key (generation_id, call_id)
    references app.teacher_offer_campaign_content_generation_calls (generation_id, id),
  constraint teacher_offer_campaign_content_generation_items_generation_scope_fkey
    foreign key (campaign_id, generation_id)
    references app.teacher_offer_campaign_content_generations (campaign_id, id),
  constraint teacher_offer_campaign_content_generation_items_occurrence_fkey
    foreign key (campaign_id, occurrence_id)
    references app.teacher_offer_campaign_occurrences (campaign_id, id),
  constraint teacher_offer_campaign_content_generation_items_parent_fkey
    foreign key (parent_generation_item_id)
    references app.teacher_offer_campaign_content_generation_items (id),
  constraint teacher_offer_campaign_content_generation_items_generation_occurrence_key
    unique (generation_id, occurrence_id),
  constraint teacher_offer_campaign_content_generation_items_binding_key
    unique (id, campaign_id, occurrence_id),
  constraint teacher_offer_campaign_content_generation_items_captured_revision_check
    check (captured_content_revision >= 0),
  constraint teacher_offer_campaign_content_generation_items_captured_hash_check
    check (
      captured_content_hash is null
      or captured_content_hash ~ '^[0-9a-f]{64}$'
    ),
  constraint teacher_offer_campaign_content_generation_items_status_check
    check (
      result_status in (
        'persisted',
        'protected',
        'invalid',
        'moderation_rejected',
        'conflict',
        'provider_failed'
      )
    ),
  constraint teacher_offer_campaign_content_generation_items_hashes_check
    check (
      (
        num_nonnulls(
          normalized_content_hash,
          subject_hash,
          heading_hash,
          body_hash,
          closing_hash,
          cta_label_hash
        ) = 0
        and
        normalized_content_hash is null
        and subject_hash is null
        and heading_hash is null
        and body_hash is null
        and closing_hash is null
        and cta_label_hash is null
      )
      or (
        num_nonnulls(
          normalized_content_hash,
          subject_hash,
          heading_hash,
          body_hash,
          closing_hash,
          cta_label_hash
        ) = 6
        and
        normalized_content_hash ~ '^[0-9a-f]{64}$'
        and subject_hash ~ '^[0-9a-f]{64}$'
        and heading_hash ~ '^[0-9a-f]{64}$'
        and body_hash ~ '^[0-9a-f]{64}$'
        and closing_hash ~ '^[0-9a-f]{64}$'
        and cta_label_hash ~ '^[0-9a-f]{64}$'
      )
    ),
  constraint teacher_offer_campaign_content_generation_items_validation_check
    check (validation_status in ('passed', 'failed', 'unknown')),
  constraint teacher_offer_campaign_content_generation_items_moderation_check
    check (moderation_status in ('passed', 'rejected', 'unknown', 'not_required')),
  constraint teacher_offer_campaign_content_generation_items_persisted_revision_check
    check (
      (result_status = 'persisted' and persisted_content_revision is not null and persisted_content_revision > 0)
      or (result_status <> 'persisted' and persisted_content_revision is null)
    ),
  constraint teacher_offer_campaign_content_generation_items_no_self_parent_check
    check (parent_generation_item_id is null or parent_generation_item_id <> id)
);

create index teacher_offer_campaign_content_generation_items_occurrence_idx
  on app.teacher_offer_campaign_content_generation_items
  (campaign_id, occurrence_id, created_at desc);

alter table app.teacher_offer_campaign_occurrence_contents
  add constraint teacher_offer_campaign_occurrence_contents_generation_item_fkey
    foreign key (current_generation_item_id, campaign_id, occurrence_id)
    references app.teacher_offer_campaign_content_generation_items
      (id, campaign_id, occurrence_id);

create or replace function app.guard_teacher_offer_campaign_generation_write()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'teacher offer campaign generation evidence is retained';
  end if;
  if row(
       new.id,
       new.campaign_id,
       new.request_id,
       new.actor_subject_id,
       new.request_origin,
       new.generation_profile,
       new.input_schema_version,
       new.input_payload,
       new.input_hash,
       new.schedule_revision,
       new.schedule_hash,
       new.package_description_generation_id,
       new.package_description_input_hash,
       new.package_description_text_hash,
       new.accepted_at,
       new.created_at
     ) is distinct from row(
       old.id,
       old.campaign_id,
       old.request_id,
       old.actor_subject_id,
       old.request_origin,
       old.generation_profile,
       old.input_schema_version,
       old.input_payload,
       old.input_hash,
       old.schedule_revision,
       old.schedule_hash,
       old.package_description_generation_id,
       old.package_description_input_hash,
       old.package_description_text_hash,
       old.accepted_at,
       old.created_at
     ) then
    raise exception 'teacher offer campaign generation input is immutable';
  end if;
  if old.request_status in ('completed', 'partial', 'failed', 'stale')
     and new.request_status is distinct from old.request_status then
    raise exception 'teacher offer campaign generation is terminal';
  end if;
  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create trigger teacher_offer_campaign_content_generations_write_guard
before update or delete
on app.teacher_offer_campaign_content_generations
for each row
execute function app.guard_teacher_offer_campaign_generation_write();

create or replace function app.guard_teacher_offer_campaign_generation_call_write()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'teacher offer campaign generation call evidence is retained';
  end if;
  if row(
       new.id,
       new.generation_id,
       new.call_ordinal,
       new.assigned_occurrence_set_hash,
       new.prompt_template_version,
       new.prompt_template_hash,
       new.output_schema_version,
       new.provider_name,
       new.provider_model,
       new.provider_model_version,
       new.created_at
     ) is distinct from row(
       old.id,
       old.generation_id,
       old.call_ordinal,
       old.assigned_occurrence_set_hash,
       old.prompt_template_version,
       old.prompt_template_hash,
       old.output_schema_version,
       old.provider_name,
       old.provider_model,
       old.provider_model_version,
       old.created_at
     ) then
    raise exception 'teacher offer campaign generation call identity is immutable';
  end if;
  if old.call_status in ('completed', 'failed')
     and new.call_status is distinct from old.call_status then
    raise exception 'teacher offer campaign generation call is terminal';
  end if;
  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create trigger teacher_offer_campaign_content_generation_calls_write_guard
before update or delete
on app.teacher_offer_campaign_content_generation_calls
for each row
execute function app.guard_teacher_offer_campaign_generation_call_write();

create or replace function app.reject_teacher_offer_campaign_generation_item_mutation()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  raise exception 'teacher offer campaign generation items are append-only';
end;
$$;

create trigger teacher_offer_campaign_content_generation_items_append_only
before update or delete
on app.teacher_offer_campaign_content_generation_items
for each row
execute function app.reject_teacher_offer_campaign_generation_item_mutation();

create table if not exists app.teacher_offer_campaign_delivery_attempts (
  id uuid not null default gen_random_uuid(),
  campaign_id uuid not null,
  occurrence_id uuid not null,
  occurrence_recipient_id uuid not null,
  notification_delivery_id uuid not null,
  attempt_number integer not null,
  provider_name text not null,
  provider_idempotency_key text not null,
  attempt_status text not null default 'claimed',
  claimed_at timestamptz not null default now(),
  provider_handoff_started_at timestamptz,
  provider_message_id text,
  provider_accepted_at timestamptz,
  failed_at timestamptz,
  cancel_suppressed_at timestamptz,
  resolved_at timestamptz,
  failure_reason text,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),

  constraint teacher_offer_campaign_delivery_attempts_pkey primary key (id),
  constraint teacher_offer_campaign_delivery_attempts_occurrence_fkey
    foreign key (campaign_id, occurrence_id)
    references app.teacher_offer_campaign_occurrences (campaign_id, id),
  constraint teacher_offer_campaign_delivery_attempts_recipient_fkey
    foreign key (campaign_id, occurrence_id, occurrence_recipient_id)
    references app.teacher_offer_campaign_occurrence_recipients
      (campaign_id, occurrence_id, id),
  constraint teacher_offer_campaign_delivery_attempts_delivery_fkey
    foreign key (notification_delivery_id)
    references app.notification_deliveries (id),
  constraint teacher_offer_campaign_delivery_attempts_number_key
    unique (notification_delivery_id, attempt_number),
  constraint teacher_offer_campaign_delivery_attempts_idempotency_key
    unique (provider_name, provider_idempotency_key),
  constraint teacher_offer_campaign_delivery_attempts_number_check
    check (attempt_number > 0),
  constraint teacher_offer_campaign_delivery_attempts_provider_check
    check (
      btrim(provider_name) <> ''
      and btrim(provider_idempotency_key) <> ''
      and (provider_message_id is null or btrim(provider_message_id) <> '')
    ),
  constraint teacher_offer_campaign_delivery_attempts_status_check
    check (
      attempt_status in (
        'claimed',
        'provider_handoff',
        'provider_accepted',
        'failed',
        'cancel_suppressed',
        'indeterminate'
      )
    ),
  constraint teacher_offer_campaign_delivery_attempts_terminal_evidence_check
    check (
      (
        attempt_status = 'provider_accepted'
        and provider_message_id is not null
        and provider_accepted_at is not null
        and resolved_at is not null
      )
      or (
        attempt_status = 'failed'
        and failed_at is not null
        and coalesce(btrim(failure_reason), '') <> ''
        and resolved_at is not null
      )
      or (
        attempt_status = 'cancel_suppressed'
        and cancel_suppressed_at is not null
        and resolved_at is not null
      )
      or attempt_status in ('claimed', 'provider_handoff', 'indeterminate')
    ),
  constraint teacher_offer_campaign_delivery_attempts_metadata_check
    check (jsonb_typeof(metadata) = 'object')
);

create unique index teacher_offer_campaign_delivery_attempts_one_open_idx
  on app.teacher_offer_campaign_delivery_attempts (notification_delivery_id)
  where attempt_status in ('claimed', 'provider_handoff', 'indeterminate');

create index teacher_offer_campaign_delivery_attempts_campaign_open_idx
  on app.teacher_offer_campaign_delivery_attempts
  (campaign_id, attempt_status, claimed_at, id)
  where attempt_status in ('claimed', 'provider_handoff', 'indeterminate');

create index teacher_offer_campaign_delivery_attempts_occurrence_idx
  on app.teacher_offer_campaign_delivery_attempts
  (occurrence_id, attempt_status, id);

create or replace function app.guard_teacher_offer_campaign_delivery_attempt_write()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if tg_op = 'DELETE' then
    raise exception 'teacher offer campaign delivery attempts are retained';
  end if;
  if row(
       new.id,
       new.campaign_id,
       new.occurrence_id,
       new.occurrence_recipient_id,
       new.notification_delivery_id,
       new.attempt_number,
       new.provider_name,
       new.provider_idempotency_key,
       new.claimed_at,
       new.created_at
     ) is distinct from row(
       old.id,
       old.campaign_id,
       old.occurrence_id,
       old.occurrence_recipient_id,
       old.notification_delivery_id,
       old.attempt_number,
       old.provider_name,
       old.provider_idempotency_key,
       old.claimed_at,
       old.created_at
     ) then
    raise exception 'teacher offer campaign delivery attempt identity is immutable';
  end if;
  if old.attempt_status in ('provider_accepted', 'failed', 'cancel_suppressed')
     and new.attempt_status is distinct from old.attempt_status then
    raise exception 'teacher offer campaign delivery attempt is terminal';
  end if;
  new.updated_at := clock_timestamp();
  return new;
end;
$$;

create trigger teacher_offer_campaign_delivery_attempts_write_guard
before update or delete
on app.teacher_offer_campaign_delivery_attempts
for each row
execute function app.guard_teacher_offer_campaign_delivery_attempt_write();

create or replace function app.member_campaign_reach(
  p_user_id uuid,
  p_since timestamptz
)
returns table (
  campaign_id uuid,
  teacher_id uuid,
  special_offer_id uuid,
  reached_at timestamptz
)
language sql
stable
as $$
  with legacy_reach as (
    select recipient.campaign_id,
           campaign.teacher_id,
           campaign.special_offer_id,
           recipient.outcome_at as reached_at
      from app.teacher_offer_campaign_recipients as recipient
      join app.teacher_offer_campaigns as campaign
        on campaign.id = recipient.campaign_id
     where recipient.user_id = p_user_id
       and campaign.content_source_kind = 'legacy_campaign'
       and recipient.outcome = 'queued'
       and (p_since is null or recipient.outcome_at >= p_since)
  ),
  occurrence_reach as (
    select recipient.campaign_id,
           campaign.teacher_id,
           campaign.special_offer_id,
           attempt.provider_accepted_at as reached_at
      from app.teacher_offer_campaign_occurrence_recipients as recipient
      join app.teacher_offer_campaigns as campaign
        on campaign.id = recipient.campaign_id
      join app.teacher_offer_campaign_delivery_attempts as attempt
        on attempt.campaign_id = recipient.campaign_id
       and attempt.occurrence_id = recipient.occurrence_id
       and attempt.occurrence_recipient_id = recipient.id
      join app.notification_deliveries as delivery
        on delivery.id = attempt.notification_delivery_id
     where recipient.user_id = p_user_id
       and campaign.content_source_kind = 'occurrence'
       and recipient.eligibility_outcome = 'eligible'
       and attempt.attempt_status = 'provider_accepted'
       and attempt.provider_accepted_at is not null
       and delivery.channel = 'email'
       and delivery.status = 'sent'
       and (
         p_since is null
         or attempt.provider_accepted_at >= p_since
       )
  )
  select reach.campaign_id,
         reach.teacher_id,
         reach.special_offer_id,
         reach.reached_at
    from (
      select * from legacy_reach
      union all
      select * from occurrence_reach
    ) as reach
   order by reach.reached_at desc, reach.campaign_id
$$;

alter table app.teacher_offer_campaign_occurrences
  enable row level security;
alter table app.teacher_offer_campaign_occurrence_contents
  enable row level security;
alter table app.teacher_offer_campaign_occurrence_recipients
  enable row level security;
alter table app.teacher_offer_campaign_content_generations
  enable row level security;
alter table app.teacher_offer_campaign_content_generation_calls
  enable row level security;
alter table app.teacher_offer_campaign_content_generation_items
  enable row level security;
alter table app.teacher_offer_campaign_delivery_attempts
  enable row level security;

revoke all on table app.teacher_offer_campaign_occurrences
  from public, anon, authenticated;
revoke all on table app.teacher_offer_campaign_occurrence_contents
  from public, anon, authenticated;
revoke all on table app.teacher_offer_campaign_occurrence_recipients
  from public, anon, authenticated;
revoke all on table app.teacher_offer_campaign_content_generations
  from public, anon, authenticated;
revoke all on table app.teacher_offer_campaign_content_generation_calls
  from public, anon, authenticated;
revoke all on table app.teacher_offer_campaign_content_generation_items
  from public, anon, authenticated;
revoke all on table app.teacher_offer_campaign_delivery_attempts
  from public, anon, authenticated;

grant select, insert, update
  on table app.teacher_offer_campaign_occurrences to service_role;
grant select, insert, update
  on table app.teacher_offer_campaign_occurrence_contents to service_role;
grant select, insert, update
  on table app.teacher_offer_campaign_occurrence_recipients to service_role;
grant select, insert, update
  on table app.teacher_offer_campaign_content_generations to service_role;
grant select, insert, update
  on table app.teacher_offer_campaign_content_generation_calls to service_role;
grant select, insert
  on table app.teacher_offer_campaign_content_generation_items to service_role;
grant select, insert, update
  on table app.teacher_offer_campaign_delivery_attempts to service_role;

revoke all on function app.guard_teacher_offer_campaign_occurrence_write()
  from public;
revoke all on function app.guard_teacher_offer_campaign_occurrence_content_write()
  from public;
revoke all on function app.guard_teacher_offer_campaign_generation_write()
  from public;
revoke all on function app.guard_teacher_offer_campaign_generation_call_write()
  from public;
revoke all on function app.reject_teacher_offer_campaign_generation_item_mutation()
  from public;
revoke all on function app.guard_teacher_offer_campaign_delivery_attempt_write()
  from public;
