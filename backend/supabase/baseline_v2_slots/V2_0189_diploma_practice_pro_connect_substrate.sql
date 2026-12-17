-- The two permitted reflection references identify synthetic fixtures.

create extension if not exists btree_gist;

create function app.dpp_subject_active(p_subject uuid) returns boolean
language sql stable set search_path=pg_catalog,app as $$
 select exists(select 1 from app.auth_subjects where user_id=p_subject and deletion_state::text='active')
$$;
create function app.dpp_lock_subjects(p_subjects uuid[]) returns void
language plpgsql set search_path=pg_catalog,app as $$
declare n integer; expected integer;
begin
 if p_subjects is null or array_position(p_subjects,null) is not null then raise exception 'dpp_subject_scope_invalid'; end if;
 perform app.course_achievement_lock_protocol();
 select count(distinct x) into expected from unnest(p_subjects) x;
 perform user_id from app.auth_subjects where user_id=any(p_subjects) order by user_id for update;
 get diagnostics n=row_count;
 if n<>expected then raise exception 'dpp_subject_missing'; end if;
end $$;
create function app.dpp_lock_families(p_families uuid[]) returns void
language plpgsql set search_path=pg_catalog,app as $$
begin
 perform id from app.course_families where id=any(p_families) order by id for update;
end $$;
create function app.dpp_immutable() returns trigger language plpgsql as $$
begin raise exception 'dpp_immutable_evidence'; end $$;
create function app.dpp_no_delete() returns trigger language plpgsql as $$
begin raise exception 'dpp_retained_dependency'; end $$;

create table app.dpp_data_policies (
 policy_ref text primary key check(length(policy_ref) between 1 and 160),
 category text not null check(length(category) between 1 and 80),
 authority_ref text not null check(length(authority_ref) between 1 and 200),
 authority_sha256 text not null check(authority_sha256 ~ '^[0-9a-f]{64}$'),
 retention_months integer check(retention_months>0),
 anchor_code text check(anchor_code ~ '^[a-z][a-z0-9_]{0,79}$'),
 approved_at timestamptz not null,
 actor_subject_id uuid not null references app.auth_subjects(user_id) on delete restrict,
 check((retention_months is null)=(anchor_code is null))
);
create function app.dpp_canonical_json(p jsonb) returns text language plpgsql immutable
set search_path=pg_catalog,app as $$ declare result text;begin
 case jsonb_typeof(p)
 when 'object' then select '{'||coalesce(string_agg(to_jsonb(key)::text||':'||app.dpp_canonical_json(value),',' order by key collate "C"),'')||'}' into result from jsonb_each(p);
 when 'array' then select '['||coalesce(string_agg(app.dpp_canonical_json(value),',' order by ord),'')||']' into result from jsonb_array_elements(p) with ordinality x(value,ord);
 else result:=p::text;
 end case;return result;end $$;
create table app.dpp_reflection_templates (
 id uuid primary key default gen_random_uuid(),
 family_id uuid not null references app.course_families(id) on delete restrict,
 definition_ref text not null unique,
 definition_sha256 text not null check(definition_sha256 ~ '^[0-9a-f]{64}$'),
 definition_json jsonb not null check(jsonb_typeof(definition_json)='object'),
 policy_ref text not null references app.dpp_data_policies(policy_ref),
 label text not null check(btrim(label)<>''),
 authority_ref text not null check(btrim(authority_ref)<>''),
 registered_at timestamptz not null default clock_timestamp(),
 unique(id,family_id),
 check(definition_sha256=encode(sha256(convert_to(app.dpp_canonical_json(definition_json),'UTF8')),'hex')),
 check(definition_ref not like 'c3-reflection:%' or definition_ref='c3-reflection:'||family_id::text||':sha256:'||definition_sha256)
);
create table app.dpp_commands (
 actor_subject_id uuid not null references app.auth_subjects(user_id),
 command_id uuid not null,
 domain text not null check(domain in ('requirements','practice','material','response','reflection','purge')),
 operation text not null check(operation ~ '^[a-z][a-z0-9_]{0,79}$'),
 family_id uuid references app.course_families(id),
 target_ref uuid not null,
 binding_kind text not null check(binding_kind in ('keyed_hmac_sha256','immutable_revision')),
 protected_binding bytea,
 bound_revision_ref uuid,
 outcome_code text not null check(outcome_code ~ '^[a-z][a-z0-9_]{0,79}$'),
 result_ref uuid,
 recorded_at timestamptz not null default clock_timestamp(),
 primary key(actor_subject_id,command_id),
 check((binding_kind='keyed_hmac_sha256' and protected_binding is not null and octet_length(protected_binding)=32 and bound_revision_ref is null)
    or (binding_kind='immutable_revision' and protected_binding is null and bound_revision_ref is not null))
);
create table app.dpp_requirement_drafts (
 id uuid primary key default gen_random_uuid(),
 family_id uuid not null references app.course_families(id),
 revision integer not null check(revision>0),
 requirement_kinds text[] not null default array['subtests','final_exam','practice']::text[]
   check(requirement_kinds=array['subtests','final_exam','practice']::text[]),
 policy_kind text not null check(policy_kind in ('legacy_unique_recipients','three_diploma_peers_or_one_teacher')),
 minimum_unique_recipients integer,
 required_duration_minutes integer not null check(required_duration_minutes between 15 and 180 and required_duration_minutes%5=0),
 method_text text not null check(length(method_text)>0),
 reflection_template_id uuid not null,
 authored_by_subject_id uuid not null references app.auth_subjects(user_id),
 saved_at timestamptz not null default clock_timestamp(),
 draft_transaction xid8 not null default pg_current_xact_id(),
 unique(family_id,revision), unique(id,family_id),
 foreign key(reflection_template_id,family_id) references app.dpp_reflection_templates(id,family_id),
 check((policy_kind='legacy_unique_recipients' and minimum_unique_recipients is not null and minimum_unique_recipients>0)
    or (policy_kind='three_diploma_peers_or_one_teacher' and minimum_unique_recipients is null))
);
create table app.dpp_requirement_versions (
 id uuid primary key default gen_random_uuid(),
 family_id uuid not null references app.course_families(id),
 version integer not null check(version>0),
 draft_id uuid not null,
 requirement_kinds text[] not null default array['subtests','final_exam','practice']::text[]
   check(requirement_kinds=array['subtests','final_exam','practice']::text[]),
 policy_kind text not null check(policy_kind in ('legacy_unique_recipients','three_diploma_peers_or_one_teacher')),
 policy_ref text not null check(length(policy_ref) between 1 and 160),
 minimum_unique_recipients integer,
 required_duration_minutes integer not null check(required_duration_minutes between 15 and 180 and required_duration_minutes%5=0),
 method_text text not null check(length(method_text)>0),
 reflection_template_id uuid not null,
 published_by_subject_id uuid not null references app.auth_subjects(user_id),
 published_at timestamptz not null default clock_timestamp(),
 published_transaction xid8 not null default pg_current_xact_id(),
 unique(family_id,version),unique(id,family_id),
 foreign key(draft_id,family_id) references app.dpp_requirement_drafts(id,family_id),
 foreign key(reflection_template_id,family_id) references app.dpp_reflection_templates(id,family_id),
 check((policy_kind='legacy_unique_recipients' and minimum_unique_recipients is not null and minimum_unique_recipients>0)
    or (policy_kind='three_diploma_peers_or_one_teacher' and minimum_unique_recipients is null))
);
create table app.dpp_material_registrations (
 family_id uuid not null references app.course_families(id),
 media_asset_id uuid not null references app.media_assets(id) on delete restrict,
 label text not null check(length(label) between 1 and 200),
 content_sha256 text not null check(content_sha256 ~ '^[0-9a-f]{64}$'),
 mime_type text not null check(mime_type='application/pdf'),
 source_kind text not null check(source_kind in ('practice_material','lesson_media')),
 source_lesson_media_id uuid, -- historical source placement, not an asset ownership FK
 registered_by_subject_id uuid not null references app.auth_subjects(user_id),
 registered_at timestamptz not null default clock_timestamp(),
 primary key(family_id,media_asset_id),
 check((source_kind='lesson_media')=(source_lesson_media_id is not null))
);
create table app.dpp_draft_materials (
 draft_id uuid not null,
 family_id uuid not null,
 media_asset_id uuid not null,
 position integer not null check(position>=0),
 primary key(draft_id,media_asset_id), unique(draft_id,position),
 foreign key(draft_id,family_id) references app.dpp_requirement_drafts(id,family_id),
 foreign key(family_id,media_asset_id) references app.dpp_material_registrations(family_id,media_asset_id)
);
create table app.dpp_requirement_materials (
 version_id uuid not null,
 family_id uuid not null,
 media_asset_id uuid not null,
 position integer not null check(position>=0),
 primary key(version_id,media_asset_id), unique(version_id,position),
 foreign key(version_id,family_id) references app.dpp_requirement_versions(id,family_id),
 foreign key(family_id,media_asset_id) references app.dpp_material_registrations(family_id,media_asset_id)
);
create table app.dpp_material_commands (
 actor_subject_id uuid not null,
 command_id uuid not null,
 family_id uuid not null references app.course_families(id),
 media_asset_id uuid not null references app.media_assets(id),
 upload_session_ref uuid,
 operation text not null check(operation in ('init','register')),
 recorded_at timestamptz not null default clock_timestamp(),
 primary key(actor_subject_id,command_id),
 foreign key(actor_subject_id,command_id) references app.dpp_commands(actor_subject_id,command_id)
);
create table app.dpp_qualification_rounds (
 id uuid primary key default gen_random_uuid(),
 subject_id uuid not null references app.auth_subjects(user_id),
 family_id uuid not null references app.course_families(id),
 ordinal integer not null check(ordinal>0),
 opening_kind text not null check(opening_kind in ('new_start','restart','adopted_accepted_start')),
 first_attempt_id uuid not null unique references app.assessment_attempts(id),
 previous_round_id uuid references app.dpp_qualification_rounds(id),
 revoked_credential_id uuid references app.credentials(id),
 asmt_start_command_id uuid,
 transition_ref uuid,
 opened_at timestamptz not null default clock_timestamp(),
 unique(subject_id,family_id,ordinal), unique(id,subject_id,family_id),
 check((opening_kind='adopted_accepted_start' and transition_ref is not null)
  or (opening_kind in ('new_start','restart') and asmt_start_command_id is not null and transition_ref is null)),
 check((opening_kind='restart')=(revoked_credential_id is not null))
);
create table app.dpp_subtest_admissions (
 round_id uuid primary key references app.dpp_qualification_rounds(id),
 admission_kind text not null check(admission_kind in ('captured_start_set','adopted_accepted_start')),
 attempt_id uuid not null references app.assessment_attempts(id),
 conduct_attempt_id uuid not null references app.assessment_conduct_acceptances(attempt_id),
 accepted_start_at timestamptz not null,
 registration_ref text not null check(btrim(registration_ref)<>''),
 source_start_command_id uuid,
 captured_at timestamptz not null default clock_timestamp(),
 check(attempt_id=conduct_attempt_id)
);
create table app.dpp_subtest_admission_sources (
 round_id uuid not null references app.dpp_subtest_admissions(round_id),
 assessment_id uuid not null references app.assessments(id),
 version_id uuid not null references app.assessment_versions(id),
 passed_attempt_id uuid not null references app.assessment_attempts(id),
 primary key(round_id,assessment_id)
);
create table app.dpp_requirement_pins (
 id uuid primary key default gen_random_uuid(),
 round_id uuid not null unique references app.dpp_qualification_rounds(id),
 subject_id uuid not null references app.auth_subjects(user_id),
 family_id uuid not null references app.course_families(id),
 version_id uuid not null,
 passed_attempt_id uuid not null unique references app.assessment_attempts(id),
 bound_at timestamptz not null default clock_timestamp(),
 unique(id,round_id,subject_id,family_id),
 foreign key(round_id,subject_id,family_id) references app.dpp_qualification_rounds(id,subject_id,family_id),
 foreign key(version_id,family_id) references app.dpp_requirement_versions(id,family_id)
);
create table app.dpp_family_requirement_heads (
 family_id uuid primary key references app.course_families(id),
 version_id uuid not null,
 changed_at timestamptz not null default clock_timestamp(),
 foreign key(version_id,family_id) references app.dpp_requirement_versions(id,family_id)
);
create table app.dpp_subject_round_heads (
 subject_id uuid not null references app.auth_subjects(user_id),
 family_id uuid not null references app.course_families(id),
 round_id uuid not null unique,
 primary key(subject_id,family_id),
 foreign key(round_id,subject_id,family_id) references app.dpp_qualification_rounds(id,subject_id,family_id)
);
create table app.dpp_pass_bindings (
 id uuid primary key default gen_random_uuid(),
 pin_id uuid not null unique references app.dpp_requirement_pins(id),
 attempt_id uuid not null unique references app.assessment_attempts(id),
 conduct_attempt_id uuid not null references app.assessment_conduct_acceptances(attempt_id),
 assessment_version_id uuid not null references app.assessment_versions(id),
 passed_at timestamptz not null,
 enrollment_source_provenance text not null check(btrim(enrollment_source_provenance)<>''),
 definition_family_id uuid not null references app.credential_definitions(course_family_id),
 definition_active_at_pass boolean not null check(definition_active_at_pass),
 title text not null check(btrim(title)<>''),
 examiner_subject_id uuid not null references app.auth_subjects(user_id),
 examiner_signature_name text not null check(btrim(examiner_signature_name)<>''),
 title_approved_by_subject_id uuid not null references app.auth_subjects(user_id),
 title_approved_at timestamptz not null,
 qa_confirmed_by_subject_id uuid not null references app.auth_subjects(user_id),
 qa_confirmed_at timestamptz not null,
 operator_approved_by_subject_id uuid not null references app.auth_subjects(user_id),
 operator_approved_at timestamptz not null,
 captured_at timestamptz not null default clock_timestamp(),
 check(attempt_id=conduct_attempt_id)
);
create table app.dpp_practice_sessions (
 id uuid primary key default gen_random_uuid(),
 provider_subject_id uuid not null references app.auth_subjects(user_id),
 family_id uuid not null references app.course_families(id),
 round_id uuid not null,
 pin_id uuid not null,
 opened_at timestamptz not null default clock_timestamp(),
 foreign key(pin_id,round_id,provider_subject_id,family_id) references app.dpp_requirement_pins(id,round_id,subject_id,family_id),
 unique(id,provider_subject_id,family_id,round_id,pin_id)
);
create table app.dpp_session_revisions (
 id uuid primary key default gen_random_uuid(),
 session_id uuid not null references app.dpp_practice_sessions(id),
 revision integer not null check(revision>0),
 mode text not null check(mode in ('practice','pro')),
 title text not null check(btrim(title)<>''),
 method_version_id uuid not null references app.dpp_requirement_versions(id),
 duration_minutes integer not null check(duration_minutes between 15 and 180 and duration_minutes%5=0),
 practice_price_minor integer check(practice_price_minor=0),
 commerce_authority_ref text,
 created_at timestamptz not null default clock_timestamp(),
 unique(session_id,revision),unique(id,session_id),
 check((mode='practice' and practice_price_minor is not null and practice_price_minor=0 and commerce_authority_ref is null)
    or (mode='pro' and practice_price_minor is null and commerce_authority_ref is not null))
);
create table app.dpp_practice_slots (
 id uuid primary key default gen_random_uuid(),
 session_revision_id uuid not null references app.dpp_session_revisions(id),
 starts_at timestamptz not null,
 ends_at timestamptz not null,
 local_start timestamp not null,
 timezone_name text not null check(timezone_name='Europe/Stockholm'),
 utc_offset_minutes integer not null check(utc_offset_minutes in (60,120)),
 published_at timestamptz not null default clock_timestamp(),
 withdrawn_at timestamptz,
 check(ends_at>starts_at),check(local_start=starts_at at time zone 'Europe/Stockholm'),
 check(extract(epoch from ((starts_at at time zone 'Europe/Stockholm')-(starts_at at time zone 'UTC')))/60=utc_offset_minutes)
);
create table app.dpp_practice_links (
 id uuid primary key default gen_random_uuid(),
 provider_subject_id uuid not null references app.auth_subjects(user_id),
 family_id uuid not null references app.course_families(id),
 round_id uuid not null,
 token_digest bytea not null check(octet_length(token_digest)=32),
 issued_at timestamptz not null default clock_timestamp(),
 expires_at timestamptz not null,
 revoked_at timestamptz,
 predecessor_id uuid references app.dpp_practice_links(id),
 foreign key(round_id,provider_subject_id,family_id) references app.dpp_qualification_rounds(id,subject_id,family_id),
 check(expires_at>issued_at),check(revoked_at is null or revoked_at>=issued_at)
);
create unique index dpp_practice_link_live on app.dpp_practice_links(provider_subject_id,family_id) where revoked_at is null;
create table app.dpp_practice_bookings (
 id uuid primary key default gen_random_uuid(),
 provider_subject_id uuid not null references app.auth_subjects(user_id),
 recipient_subject_id uuid not null references app.auth_subjects(user_id),
 family_id uuid not null references app.course_families(id),
 round_id uuid not null,
 pin_id uuid not null,
 session_revision_id uuid not null references app.dpp_session_revisions(id),
 slot_id uuid not null references app.dpp_practice_slots(id),
 link_id uuid references app.dpp_practice_links(id),
 starts_at timestamptz not null,
 ends_at timestamptz not null,
 accepted_at timestamptz not null default clock_timestamp(),
 status text not null default 'accepted' check(status in ('accepted','cancelled')),
 cancelled_at timestamptz,
 cancelled_by_subject_id uuid references app.auth_subjects(user_id),
 previous_booking_id uuid references app.dpp_practice_bookings(id),
 foreign key(pin_id,round_id,provider_subject_id,family_id) references app.dpp_requirement_pins(id,round_id,subject_id,family_id),
 unique(id,round_id,pin_id,provider_subject_id,recipient_subject_id,family_id),
 check(provider_subject_id<>recipient_subject_id),check(ends_at>starts_at),check(accepted_at<starts_at),
 check((status='accepted' and cancelled_at is null and cancelled_by_subject_id is null)
   or (status='cancelled' and cancelled_at is not null and cancelled_by_subject_id in (provider_subject_id,recipient_subject_id) and cancelled_at<starts_at))
);
create unique index dpp_booking_one_active_slot on app.dpp_practice_bookings(slot_id) where status='accepted';
create table app.dpp_booking_events (
 id uuid primary key default gen_random_uuid(),
 booking_id uuid not null references app.dpp_practice_bookings(id),
 event_kind text not null check(event_kind in ('accepted','cancelled','rescheduled')),
 actor_subject_id uuid not null references app.auth_subjects(user_id),
 related_booking_id uuid references app.dpp_practice_bookings(id),
 occurred_at timestamptz not null default clock_timestamp(),
 unique(booking_id,event_kind)
);
create table app.dpp_reservations (
 id uuid primary key default gen_random_uuid(),
 slot_id uuid not null references app.dpp_practice_slots(id),
 provider_subject_id uuid not null references app.auth_subjects(user_id),
 recipient_subject_id uuid not null references app.auth_subjects(user_id),
 starts_at timestamptz not null,
 ends_at timestamptz not null,
 reserved_at timestamptz not null default clock_timestamp(),
 expires_at timestamptz not null,
 state text not null default 'active' check(state in ('active','expired','released','converted')),
 terminal_at timestamptz,
 converted_booking_id uuid references app.dpp_practice_bookings(id) deferrable initially deferred,
 check(provider_subject_id<>recipient_subject_id),check(ends_at>starts_at),
 check(expires_at=reserved_at+interval '30 minutes'),
 check((state='active')=(terminal_at is null)),
 check((state='converted')=(converted_booking_id is not null))
);
create table app.dpp_reservation_events (
 id uuid primary key default gen_random_uuid(),
 reservation_id uuid not null references app.dpp_reservations(id),
 event_kind text not null check(event_kind in ('active','expired','released','converted')),
 occurred_at timestamptz not null default clock_timestamp(),
 unique(reservation_id,event_kind)
);
create table app.dpp_participant_time_claims (
 id uuid primary key default gen_random_uuid(),
 subject_id uuid not null references app.auth_subjects(user_id),
 booking_id uuid references app.dpp_practice_bookings(id),
 reservation_id uuid references app.dpp_reservations(id),
 starts_at timestamptz not null,
 ends_at timestamptz not null,
 active boolean not null default true,
 check((booking_id is null)<>(reservation_id is null)),check(ends_at>starts_at),
 unique(subject_id,booking_id),unique(subject_id,reservation_id),
 exclude using gist(subject_id with =,tstzrange(starts_at,ends_at,'[)') with &&) where(active)
);
create table app.dpp_contact_revisions (
 id uuid primary key default gen_random_uuid(),
 provider_subject_id uuid not null references app.auth_subjects(user_id),
 revision integer not null check(revision>0),
 policy_ref text not null references app.dpp_data_policies(policy_ref),
 saved_at timestamptz not null default clock_timestamp(),
 unique(provider_subject_id,revision)
);
create table app.dpp_contact_bodies (
 revision_id uuid primary key references app.dpp_contact_revisions(id),
 phone text not null check(length(phone) between 3 and 50),
 provider_given_name text not null check(length(provider_given_name) between 1 and 120)
);
create table app.dpp_contact_heads (
 provider_subject_id uuid primary key references app.auth_subjects(user_id),
 revision_id uuid not null unique references app.dpp_contact_revisions(id)
);
create table app.dpp_booking_presentations (
 booking_id uuid primary key references app.dpp_practice_bookings(id),
 contact_revision_id uuid not null references app.dpp_contact_revisions(id),
 policy_ref text not null references app.dpp_data_policies(policy_ref),
 captured_at timestamptz not null default clock_timestamp()
);
create table app.dpp_booking_presentation_bodies (
 booking_id uuid primary key references app.dpp_booking_presentations(booking_id),
 revision_id uuid not null references app.dpp_contact_revisions(id),
 provider_given_name text not null check(length(provider_given_name) between 1 and 120)
);
create table app.dpp_recipient_admissions (
 id uuid primary key default gen_random_uuid(),
 booking_id uuid not null references app.dpp_practice_bookings(id),
 recipient_subject_id uuid not null references app.auth_subjects(user_id),
 checkpoint text not null check(checkpoint in ('accept','response')),
 checked_at timestamptz not null default clock_timestamp(),
 account_active boolean not null check(account_active),
 membership_source_ref uuid not null,
 membership_source_kind text not null check(membership_source_kind in ('free','membership','canonical_entitlement')),
 source_authority_ref text not null check(btrim(source_authority_ref)<>''),
 check_order bigint generated always as identity,
 unique(id,booking_id,recipient_subject_id),unique(booking_id,checkpoint,check_order)
);
create table app.dpp_recipient_qualifications (
 id uuid primary key default gen_random_uuid(),
 admission_id uuid not null references app.dpp_recipient_admissions(id),
 policy_ref text not null,
 branch text not null check(branch in ('diploma_peers','teacher')),
 credential_id uuid references app.credentials(id),
 credential_event_id uuid references app.credential_events(id),
 teacher_subject_id uuid references app.auth_subjects(user_id),
 role_observed text check(role_observed='teacher'),
 source_checked_at timestamptz not null,
 unique(admission_id,branch),
 check((branch='diploma_peers' and credential_id is not null and credential_event_id is not null and teacher_subject_id is null and role_observed is null)
    or (branch='teacher' and teacher_subject_id is not null and role_observed is not null and role_observed='teacher' and credential_id is null and credential_event_id is null))
);
create table app.dpp_response_events (
 id uuid primary key default gen_random_uuid(),
 booking_id uuid not null references app.dpp_practice_bookings(id),
 recipient_subject_id uuid not null references app.auth_subjects(user_id),
 round_id uuid not null references app.dpp_qualification_rounds(id),
 admission_id uuid not null,
 accept_admission_id uuid not null references app.dpp_recipient_admissions(id),
 event_kind text not null check(event_kind in ('answer','replace','withdraw')),
 prior_event_id uuid references app.dpp_response_events(id),
 session_received boolean,
 session_satisfied boolean,
 not_family_member boolean,
 attestation_text_version text,
 received_at timestamptz not null default clock_timestamp(),
 event_order bigint generated always as identity unique,
 foreign key(admission_id,booking_id,recipient_subject_id) references app.dpp_recipient_admissions(id,booking_id,recipient_subject_id),
 check((event_kind='withdraw' and session_received is null and session_satisfied is null and not_family_member is null)
   or (event_kind in ('answer','replace') and session_received is not null and session_satisfied is not null and not_family_member is not null and attestation_text_version is not null)),
 check((event_kind='answer')=(prior_event_id is null))
);
create table app.dpp_response_receipts (
 id uuid primary key default gen_random_uuid(),
 actor_subject_id uuid not null,
 command_id uuid not null,
 response_event_id uuid not null unique references app.dpp_response_events(id),
 booking_id uuid not null references app.dpp_practice_bookings(id),
 received_at timestamptz not null,
 processing_state text not null check(processing_state in ('received_not_counted','retry_pending','counted','not_counted','correction_recorded','recovery_required','recovery_recorded')),
 qualification_event_ref uuid,
 recorded_at timestamptz not null default clock_timestamp(),
 unique(actor_subject_id,command_id),
 foreign key(actor_subject_id,command_id) references app.dpp_commands(actor_subject_id,command_id)
);
create table app.dpp_response_processing_events (
 id uuid primary key default gen_random_uuid(),
 receipt_id uuid not null references app.dpp_response_receipts(id),
 event_kind text not null check(event_kind in ('received','retry','qualified','not_counted','recovery_required','recovery_recorded','technical_escalation')),
 recovery_ref uuid,
 occurred_at timestamptz not null default clock_timestamp()
);
create table app.dpp_qualified_practice_evidence (
 id uuid primary key default gen_random_uuid(),
 booking_id uuid not null references app.dpp_practice_bookings(id),
 pin_id uuid not null references app.dpp_requirement_pins(id),
 round_id uuid not null references app.dpp_qualification_rounds(id),
 recipient_subject_id uuid not null references app.auth_subjects(user_id),
 response_event_id uuid not null references app.dpp_response_events(id),
 accept_admission_id uuid not null references app.dpp_recipient_admissions(id),
 response_admission_id uuid not null references app.dpp_recipient_admissions(id),
 branch text not null check(branch in ('legacy','diploma_peers','teacher')),
 accept_qualification_id uuid references app.dpp_recipient_qualifications(id),
 response_qualification_id uuid references app.dpp_recipient_qualifications(id),
 qualified_at timestamptz not null default clock_timestamp(),
 unique(response_event_id,branch),
 check((branch='legacy' and accept_qualification_id is null and response_qualification_id is null)
   or (branch<>'legacy' and accept_qualification_id is not null and response_qualification_id is not null))
);
create table app.dpp_issuance_bindings (
 credential_id uuid primary key references app.credentials(id),
 round_id uuid not null unique references app.dpp_qualification_rounds(id),
 pass_binding_id uuid not null references app.dpp_pass_bindings(id),
 issued_event_id uuid not null unique references app.credential_events(id),
 frozen_at timestamptz not null default clock_timestamp(),
 frozen_transaction xid8 not null default pg_current_xact_id()
);
create table app.dpp_issuance_branch_evidence (
 credential_id uuid not null references app.dpp_issuance_bindings(credential_id),
 branch text not null check(branch in ('legacy','diploma_peers','teacher')),
 recipient_subject_id uuid not null references app.auth_subjects(user_id),
 evidence_id uuid not null references app.dpp_qualified_practice_evidence(id),
 primary key(credential_id,branch,recipient_subject_id),unique(credential_id,evidence_id)
);
create table app.dpp_evidence_repairs (
 id uuid primary key default gen_random_uuid(),
 subject_id uuid not null references app.auth_subjects(user_id),
 family_id uuid not null references app.course_families(id),
 round_id uuid not null references app.dpp_qualification_rounds(id),
 pin_id uuid not null references app.dpp_requirement_pins(id),
 pass_binding_id uuid references app.dpp_pass_bindings(id),
 receipt_id uuid references app.dpp_response_receipts(id),
 error_code text not null check(error_code ~ '^[a-z][a-z0-9_]{0,79}$'),
 source_evidence_ref text not null check(length(source_evidence_ref) between 1 and 200),
 prior_state_ref uuid not null,
 restored_state_ref uuid,
 outcome text not null check(outcome in ('blocked','restored')),
 opened_at timestamptz not null default clock_timestamp(),
 repaired_at timestamptz,
 check((outcome='restored')=(restored_state_ref is not null and repaired_at is not null))
);
create table app.dpp_response_note_revisions (
 id uuid primary key default gen_random_uuid(),
 response_event_id uuid not null references app.dpp_response_events(id),
 author_subject_id uuid not null references app.auth_subjects(user_id),
 revision integer not null check(revision>0),
 policy_ref text not null references app.dpp_data_policies(policy_ref),
 saved_at timestamptz not null default clock_timestamp(),
 unique(response_event_id,revision)
);
create table app.dpp_response_note_bodies (
 revision_id uuid primary key references app.dpp_response_note_revisions(id),
 body text not null check(length(body)<=500)
);
create table app.dpp_body_purge_events (
 id uuid primary key default gen_random_uuid(),
 category text not null check(category in ('A12','A13','contact','document')),
 target_ref uuid not null,
 revision_ref uuid,
 field_key text,
 policy_ref text not null references app.dpp_data_policies(policy_ref),
 operation_id uuid not null unique,
 occurred_at timestamptz not null default clock_timestamp(),
 reason_code text not null check(reason_code ~ '^[a-z][a-z0-9_]{0,79}$'),
 outcome text not null check(outcome in ('purged','already_absent'))
);
create table app.dpp_practice_warnings (
 id uuid primary key default gen_random_uuid(),
 credential_id uuid not null references app.credentials(id),
 booking_id uuid not null references app.dpp_practice_bookings(id),
 correction_event_id uuid not null unique references app.dpp_response_events(id),
 relation_code text not null check(relation_code in ('none','own_teacher','reciprocal','both')),
 warning_code text not null check(warning_code in ('post_issue_correction','post_issue_withdrawal')),
 recorded_at timestamptz not null default clock_timestamp()
);
create table app.dpp_warning_actions (
 id uuid primary key default gen_random_uuid(),
 warning_id uuid not null references app.dpp_practice_warnings(id),
 actor_subject_id uuid not null references app.auth_subjects(user_id),
 action_code text not null check(action_code in ('reviewed','acknowledged','escalated')),
 occurred_at timestamptz not null default clock_timestamp()
);
create table app.dpp_continuations (
 id uuid primary key default gen_random_uuid(),
 operation text not null check(operation in ('qualify','link_projection','warning_projection','reservation_expiry','purge')),
 receipt_id uuid references app.dpp_response_receipts(id),
 reservation_id uuid references app.dpp_reservations(id),
 purge_event_id uuid references app.dpp_body_purge_events(id),
 warning_id uuid references app.dpp_practice_warnings(id),
 link_id uuid references app.dpp_practice_links(id),
 state text not null check(state in ('ready','leased','retry','completed')),
 next_attempt_at timestamptz not null default clock_timestamp(),
 lease_token uuid,
 lease_until timestamptz,
 attempt_count integer not null default 0 check(attempt_count>=0),
 check((state='leased' and lease_token is not null and lease_until is not null) or (state<>'leased' and lease_token is null and lease_until is null)),
 check(num_nonnulls(receipt_id,reservation_id,purge_event_id,warning_id,link_id)=1),
 check((operation='qualify' and receipt_id is not null) or (operation='link_projection' and link_id is not null) or (operation='warning_projection' and warning_id is not null) or (operation='reservation_expiry' and reservation_id is not null) or (operation='purge' and purge_event_id is not null))
);
create unique index dpp_qualify_continuation on app.dpp_continuations(receipt_id) where operation='qualify';
create table app.dpp_quality_grant_events (
 id uuid primary key default gen_random_uuid(),
 grant_ref uuid not null,
 recipient_subject_id uuid not null references app.auth_subjects(user_id),
 actor_subject_id uuid not null references app.auth_subjects(user_id),
 event_kind text not null check(event_kind in ('grant','revoke')),
 scope text not null check(scope='practice_quality_read'),
 signed_decision_ref text not null check(length(signed_decision_ref) between 1 and 200),
 signer_authority_ref text not null check(signer_authority_ref='person:owner'),
 previous_event_id uuid references app.dpp_quality_grant_events(id),
 decided_at timestamptz not null,
 recorded_at timestamptz not null default clock_timestamp(),
 unique(grant_ref,event_kind),
 check((event_kind='revoke')=(previous_event_id is not null))
);

do $$ declare t text; begin
 foreach t in array array['data_policies','reflection_templates','commands','requirement_drafts','requirement_versions','material_registrations','draft_materials','requirement_materials','material_commands','qualification_rounds','subtest_admissions','subtest_admission_sources','requirement_pins','pass_bindings','practice_sessions','session_revisions','booking_events','reservation_events','contact_revisions','booking_presentations','recipient_admissions','recipient_qualifications','response_events','response_receipts','response_processing_events','qualified_practice_evidence','issuance_bindings','issuance_branch_evidence','evidence_repairs','response_note_revisions','body_purge_events','practice_warnings','warning_actions','quality_grant_events'] loop
  execute format('create trigger dpp_frozen before update or delete on app.dpp_%I for each row execute function app.dpp_immutable()',t);
 end loop;
 foreach t in array array['practice_slots','practice_links','practice_bookings','reservations','participant_time_claims','contact_heads','family_requirement_heads','subject_round_heads','continuations'] loop
  execute format('create trigger dpp_retained before delete on app.dpp_%I for each row execute function app.dpp_no_delete()',t);
 end loop;
end $$;

create function app.dpp_validate_core_chain() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare a app.assessment_attempts%rowtype; fam uuid; r app.dpp_qualification_rounds%rowtype;
 p app.dpp_requirement_pins%rowtype; d app.dpp_requirement_drafts%rowtype;
 v app.dpp_requirement_versions%rowtype; s app.dpp_practice_sessions%rowtype;
 def app.credential_definitions%rowtype; av app.assessment_versions%rowtype;
begin
 if tg_table_name='dpp_requirement_versions' then
  select * into d from app.dpp_requirement_drafts where id=new.draft_id;
  if (new.family_id,new.policy_kind,new.minimum_unique_recipients,new.required_duration_minutes,new.method_text,new.reflection_template_id)
   is distinct from (d.family_id,d.policy_kind,d.minimum_unique_recipients,d.required_duration_minutes,d.method_text,d.reflection_template_id) then raise exception 'dpp_publication_draft_mismatch';end if;
 elsif tg_table_name='dpp_qualification_rounds' then
  perform app.dpp_lock_subjects(array[new.subject_id]);perform app.dpp_lock_families(array[new.family_id]);
  select * into a from app.assessment_attempts where id=new.first_attempt_id;
  select x.course_family_id into fam from app.assessment_versions z join app.assessments x on x.id=z.assessment_id where z.id=a.version_id;
  if (a.user_id,fam) is distinct from (new.subject_id,new.family_id) then raise exception 'dpp_round_attempt_mismatch';end if;
  if new.opening_kind in ('new_start','restart') and not exists(select 1 from app.assessment_attempt_commands cmd where cmd.user_id=new.subject_id and cmd.command_id=new.asmt_start_command_id and cmd.attempt_id=new.first_attempt_id and cmd.action='start' and cmd.resolution='started') then raise exception 'dpp_round_start_command_missing';end if;
  if new.previous_round_id is not null and not exists(select 1 from app.dpp_qualification_rounds x where x.id=new.previous_round_id and x.subject_id=new.subject_id and x.family_id=new.family_id and x.ordinal=new.ordinal-1) then raise exception 'dpp_round_predecessor_mismatch';end if;
  if new.revoked_credential_id is not null and not exists(select 1 from app.credentials c where c.id=new.revoked_credential_id and c.user_id=new.subject_id and c.course_family_id=new.family_id and c.status::text='revoked') then raise exception 'dpp_restart_revocation_missing';end if;
 elsif tg_table_name='dpp_requirement_pins' then
  perform app.dpp_lock_subjects(array[new.subject_id]);perform app.dpp_lock_families(array[new.family_id]);
  select * into a from app.assessment_attempts where id=new.passed_attempt_id;
  select x.course_family_id into fam from app.assessment_versions z join app.assessments x on x.id=z.assessment_id where z.id=a.version_id;
  if (a.user_id,fam,a.passed) is distinct from (new.subject_id,new.family_id,true) then raise exception 'dpp_pin_pass_mismatch';end if;
 elsif tg_table_name='dpp_subtest_admissions' then
  select * into r from app.dpp_qualification_rounds where id=new.round_id;
  if r.first_attempt_id is distinct from new.attempt_id then raise exception 'dpp_subtest_start_mismatch';end if;
 elsif tg_table_name='dpp_subtest_admission_sources' then
  select * into a from app.assessment_attempts where id=new.passed_attempt_id;
  select * into r from app.dpp_qualification_rounds where id=new.round_id;
  select x.course_family_id into fam from app.assessment_versions z join app.assessments x on x.id=z.assessment_id where z.id=new.version_id and x.id=new.assessment_id and x.scope::text<>'family';
  if (a.user_id,a.version_id,a.passed,fam) is distinct from (r.subject_id,new.version_id,true,r.family_id) then raise exception 'dpp_subtest_source_mismatch';end if;
 elsif tg_table_name='dpp_pass_bindings' then
  select * into p from app.dpp_requirement_pins where id=new.pin_id;
  perform app.dpp_lock_subjects(array[p.subject_id]);perform app.dpp_lock_families(array[p.family_id]);
  select * into a from app.assessment_attempts where id=new.attempt_id;
  select * into av from app.assessment_versions where id=a.version_id;
  select * into def from app.credential_definitions where course_family_id=p.family_id;
  if (p.passed_attempt_id,a.version_id,a.submitted_at,p.family_id) is distinct from (new.attempt_id,new.assessment_version_id,new.passed_at,new.definition_family_id) then raise exception 'dpp_pass_chain_mismatch';end if;
  if (new.title,new.examiner_subject_id,new.examiner_signature_name,new.title_approved_by_subject_id,new.title_approved_at,new.qa_confirmed_by_subject_id,new.qa_confirmed_at,new.operator_approved_by_subject_id,new.operator_approved_at)
   is distinct from (def.title,def.examiner_user_id,def.examiner_signature_name,def.title_approved_by,def.title_approved_at,def.quality_assurance_confirmed_by,def.quality_assurance_confirmed_at,av.operator_approved_by,av.operator_approved_at)
   or not def.active or def.title_status::text<>'approved' then raise exception 'dpp_pass_definition_mismatch';end if;
 elsif tg_table_name='dpp_session_revisions' then
  select * into s from app.dpp_practice_sessions where id=new.session_id;
  select * into p from app.dpp_requirement_pins where id=s.pin_id;
  select * into v from app.dpp_requirement_versions where id=p.version_id;
  if new.method_version_id is distinct from p.version_id or new.duration_minutes is distinct from v.required_duration_minutes then raise exception 'dpp_session_pinned_method_mismatch';end if;
 end if;
 return new;
end $$;
do $$ declare t text; begin
 foreach t in array array['requirement_versions','qualification_rounds','requirement_pins','subtest_admissions','subtest_admission_sources','pass_bindings','session_revisions'] loop
  execute format('create trigger dpp_chain before insert on app.dpp_%I for each row execute function app.dpp_validate_core_chain()',t);
 end loop;
end $$;

create function app.dpp_guard_slot() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare minutes integer;begin
 if tg_op='UPDATE' then
  if (to_jsonb(new)-'withdrawn_at') is distinct from (to_jsonb(old)-'withdrawn_at') or old.withdrawn_at is not null then raise exception 'dpp_slot_immutable';end if;
  if exists(select 1 from app.dpp_practice_bookings where slot_id=old.id and status='accepted') then raise exception 'dpp_slot_accepted';end if;
 else
  select duration_minutes into minutes from app.dpp_session_revisions where id=new.session_revision_id;
  if new.ends_at-new.starts_at is distinct from make_interval(mins=>minutes) then raise exception 'dpp_slot_duration_mismatch';end if;
 end if;return new;
end $$;
create trigger dpp_slot_guard before insert or update on app.dpp_practice_slots for each row execute function app.dpp_guard_slot();

create function app.dpp_guard_booking() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare slot app.dpp_practice_slots%rowtype; s app.dpp_practice_sessions%rowtype; sr app.dpp_session_revisions%rowtype;
begin
 perform app.dpp_lock_subjects(array[new.provider_subject_id,new.recipient_subject_id]);
 perform app.dpp_lock_families(array[new.family_id]);
 if tg_op='UPDATE' then
  if (to_jsonb(new)-array['status','cancelled_at','cancelled_by_subject_id']) is distinct from (to_jsonb(old)-array['status','cancelled_at','cancelled_by_subject_id'])
   or old.status<>'accepted' or new.status<>'cancelled' or clock_timestamp()>=old.starts_at then raise exception 'dpp_booking_transition_invalid';end if;
 else
  if new.status<>'accepted' or not app.dpp_subject_active(new.provider_subject_id) or not app.dpp_subject_active(new.recipient_subject_id) then raise exception 'dpp_booking_inactive_subject';end if;
  if new.link_id is not null then perform id from app.dpp_practice_links where id=new.link_id for update;end if;
  select * into slot from app.dpp_practice_slots where id=new.slot_id for update;
  select * into sr from app.dpp_session_revisions where id=slot.session_revision_id;
  select * into s from app.dpp_practice_sessions where id=sr.session_id;
  if slot.withdrawn_at is not null or (slot.session_revision_id,slot.starts_at,slot.ends_at,s.provider_subject_id,s.family_id,s.round_id,s.pin_id)
   is distinct from (new.session_revision_id,new.starts_at,new.ends_at,new.provider_subject_id,new.family_id,new.round_id,new.pin_id) then raise exception 'dpp_booking_chain_mismatch';end if;
  if new.starts_at<=clock_timestamp() then raise exception 'dpp_booking_not_future';end if;
  if new.link_id is not null and not exists(select 1 from app.dpp_practice_links l where l.id=new.link_id and l.provider_subject_id=new.provider_subject_id and l.family_id=new.family_id and l.round_id=new.round_id and l.revoked_at is null and l.expires_at>new.accepted_at and l.expires_at>clock_timestamp()) then raise exception 'dpp_booking_link_invalid';end if;
 end if;return new;
end $$;
create trigger dpp_booking_guard before insert or update on app.dpp_practice_bookings for each row execute function app.dpp_guard_booking();
create function app.dpp_project_booking_claims() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if tg_op='INSERT' then
  insert into app.dpp_participant_time_claims(subject_id,booking_id,starts_at,ends_at,active)
   values(new.provider_subject_id,new.id,new.starts_at,new.ends_at,true),(new.recipient_subject_id,new.id,new.starts_at,new.ends_at,true);
  insert into app.dpp_booking_events(booking_id,event_kind,actor_subject_id,occurred_at) values(new.id,'accepted',new.recipient_subject_id,new.accepted_at);
 else
  update app.dpp_participant_time_claims set active=false where booking_id=new.id and active;
  insert into app.dpp_booking_events(booking_id,event_kind,actor_subject_id,occurred_at) values(new.id,'cancelled',new.cancelled_by_subject_id,new.cancelled_at);
 end if;return new;
end $$;
create trigger dpp_booking_claims after insert or update on app.dpp_practice_bookings for each row execute function app.dpp_project_booking_claims();
create function app.dpp_guard_claim() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if tg_op='UPDATE' then
  if (to_jsonb(new)-'active') is distinct from (to_jsonb(old)-'active') or not old.active or new.active then raise exception 'dpp_time_claim_immutable';end if;
  if old.booking_id is not null and exists(select 1 from app.dpp_practice_bookings b where b.id=old.booking_id and b.status='accepted') then raise exception 'dpp_time_claim_still_required';end if;
  if old.reservation_id is not null and exists(select 1 from app.dpp_reservations r where r.id=old.reservation_id and r.state='active') then raise exception 'dpp_time_claim_still_required';end if;
 elsif new.booking_id is not null then
  if not exists(select 1 from app.dpp_practice_bookings b where b.id=new.booking_id and new.subject_id in (b.provider_subject_id,b.recipient_subject_id) and (new.starts_at,new.ends_at,new.active)=(b.starts_at,b.ends_at,b.status='accepted')) then raise exception 'dpp_time_claim_booking_mismatch';end if;
 else
  if not exists(select 1 from app.dpp_reservations r where r.id=new.reservation_id and new.subject_id in (r.provider_subject_id,r.recipient_subject_id) and (new.starts_at,new.ends_at,new.active)=(r.starts_at,r.ends_at,r.state='active')) then raise exception 'dpp_time_claim_reservation_mismatch';end if;
 end if;return new;
end $$;
create trigger dpp_claim_guard before insert or update on app.dpp_participant_time_claims for each row execute function app.dpp_guard_claim();
create function app.dpp_guard_account_closure() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if old.deletion_state::text='active' and new.deletion_state::text<>'active' then
  if exists(select 1 from app.dpp_practice_bookings b where new.user_id in (b.provider_subject_id,b.recipient_subject_id) and b.status='accepted' and b.ends_at>clock_timestamp()) then raise exception 'dpp_active_booking_prevents_account_closure';end if;
 end if;return new;
end $$;
create trigger dpp_live_booking_closure before update of deletion_state on app.auth_subjects for each row execute function app.dpp_guard_account_closure();

create function app.dpp_guard_reservation() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare slot app.dpp_practice_slots%rowtype; provider uuid;begin
 perform app.dpp_lock_subjects(array[new.provider_subject_id,new.recipient_subject_id]);
 if tg_op='INSERT' then
  if new.state<>'active' or new.expires_at<=clock_timestamp() or not app.dpp_subject_active(new.provider_subject_id) or not app.dpp_subject_active(new.recipient_subject_id) then raise exception 'dpp_reservation_inactive';end if;
  select * into slot from app.dpp_practice_slots where id=new.slot_id for update;
  select s.provider_subject_id into provider from app.dpp_session_revisions v join app.dpp_practice_sessions s on s.id=v.session_id where v.id=slot.session_revision_id;
  if (slot.starts_at,slot.ends_at,provider) is distinct from (new.starts_at,new.ends_at,new.provider_subject_id) or slot.withdrawn_at is not null or new.starts_at<=clock_timestamp() then raise exception 'dpp_reservation_slot_mismatch';end if;
 else
  if (to_jsonb(new)-array['state','terminal_at','converted_booking_id']) is distinct from (to_jsonb(old)-array['state','terminal_at','converted_booking_id']) or old.state<>'active' or new.state='active' then raise exception 'dpp_reservation_terminal';end if;
  if new.state='expired' and new.terminal_at<old.expires_at then raise exception 'dpp_reservation_not_expired';end if;
  if new.state='converted' and (new.terminal_at>=old.expires_at or clock_timestamp()>=old.expires_at) then raise exception 'dpp_reservation_conversion_expired';end if;
 end if;return new;
end $$;
create trigger dpp_reservation_guard before insert or update on app.dpp_reservations for each row execute function app.dpp_guard_reservation();
create function app.dpp_project_reservation_claims() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if tg_op='INSERT' then
  insert into app.dpp_participant_time_claims(subject_id,reservation_id,starts_at,ends_at,active) values(new.provider_subject_id,new.id,new.starts_at,new.ends_at,true),(new.recipient_subject_id,new.id,new.starts_at,new.ends_at,true);
 else update app.dpp_participant_time_claims set active=false where reservation_id=new.id and active;end if;
 insert into app.dpp_reservation_events(reservation_id,event_kind,occurred_at) values(new.id,new.state,coalesce(new.terminal_at,new.reserved_at));return new;
end $$;
create trigger dpp_reservation_claims after insert or update on app.dpp_reservations for each row execute function app.dpp_project_reservation_claims();
create function app.dpp_guard_link() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if (to_jsonb(new)-'revoked_at') is distinct from (to_jsonb(old)-'revoked_at') or old.revoked_at is not null or new.revoked_at is null then raise exception 'dpp_link_identity_immutable';end if;return new;
end $$;
create trigger dpp_link_guard before update on app.dpp_practice_links for each row execute function app.dpp_guard_link();

create function app.dpp_guard_response_sources() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare b app.dpp_practice_bookings%rowtype; a app.dpp_recipient_admissions%rowtype;
 prior app.dpp_response_events%rowtype; e app.dpp_response_events%rowtype;
 q1 app.dpp_recipient_qualifications%rowtype;q2 app.dpp_recipient_qualifications%rowtype;
 p app.dpp_requirement_pins%rowtype; v app.dpp_requirement_versions%rowtype;
begin
 if tg_table_name='dpp_recipient_admissions' then
  select * into b from app.dpp_practice_bookings where id=new.booking_id;
  perform app.dpp_lock_subjects(array[b.provider_subject_id,b.recipient_subject_id]);
  if new.recipient_subject_id is distinct from b.recipient_subject_id or not app.dpp_subject_active(b.recipient_subject_id) then raise exception 'dpp_recipient_admission_subject';end if;
 elsif tg_table_name='dpp_recipient_qualifications' then
  select * into a from app.dpp_recipient_admissions where id=new.admission_id;
  select * into b from app.dpp_practice_bookings where id=a.booking_id;
  perform app.dpp_lock_subjects(array[b.provider_subject_id,b.recipient_subject_id]);
  if new.branch='teacher' then
   if new.teacher_subject_id is distinct from b.recipient_subject_id or not exists(select 1 from app.auth_subjects s where s.user_id=new.teacher_subject_id and s.role::text='teacher' and s.deletion_state::text='active') then raise exception 'dpp_teacher_source_invalid';end if;
  else
   if not exists(select 1 from app.credentials c join app.credential_events ev on ev.credential_id=c.id where c.id=new.credential_id and ev.id=new.credential_event_id and ev.event::text='issued' and c.status::text='active' and c.user_id=b.recipient_subject_id and c.course_family_id=b.family_id) then raise exception 'dpp_peer_source_invalid';end if;
  end if;
 elsif tg_table_name='dpp_response_events' then
  select * into b from app.dpp_practice_bookings where id=new.booking_id;
  perform app.dpp_lock_subjects(array[b.provider_subject_id,b.recipient_subject_id]);
  if (new.recipient_subject_id,new.round_id) is distinct from (b.recipient_subject_id,b.round_id) or b.status<>'accepted' or b.ends_at>new.received_at then raise exception 'dpp_response_booking_invalid';end if;
  if not exists(select 1 from app.dpp_recipient_admissions x where x.id=new.admission_id and x.booking_id=b.id and x.checkpoint='response') or not exists(select 1 from app.dpp_recipient_admissions x where x.id=new.accept_admission_id and x.booking_id=b.id and x.checkpoint='accept') then raise exception 'dpp_response_admission_invalid';end if;
  if new.prior_event_id is not null then
   select * into prior from app.dpp_response_events where id=new.prior_event_id;
   if (prior.booking_id,prior.recipient_subject_id,prior.round_id) is distinct from (new.booking_id,new.recipient_subject_id,new.round_id) then raise exception 'dpp_response_predecessor_mismatch';end if;
  end if;
 elsif tg_table_name='dpp_qualified_practice_evidence' then
  select * into b from app.dpp_practice_bookings where id=new.booking_id;
  select * into e from app.dpp_response_events where id=new.response_event_id;
  select * into p from app.dpp_requirement_pins where id=b.pin_id;
  select * into v from app.dpp_requirement_versions where id=p.version_id;
  if (new.pin_id,new.round_id,new.recipient_subject_id,new.accept_admission_id,new.response_admission_id) is distinct from (b.pin_id,b.round_id,b.recipient_subject_id,e.accept_admission_id,e.admission_id) or e.booking_id is distinct from b.id or e.event_kind='withdraw' or not(e.session_received and e.session_satisfied and e.not_family_member) then raise exception 'dpp_qualification_evidence_mismatch';end if;
  if new.branch='legacy' then
   if v.policy_kind<>'legacy_unique_recipients' then raise exception 'dpp_qualification_policy_mismatch';end if;
  else
   if v.policy_kind<>'three_diploma_peers_or_one_teacher' then raise exception 'dpp_qualification_policy_mismatch';end if;
   select * into q1 from app.dpp_recipient_qualifications where id=new.accept_qualification_id;
   select * into q2 from app.dpp_recipient_qualifications where id=new.response_qualification_id;
   if (q1.admission_id,q2.admission_id,q1.branch,q2.branch) is distinct from (e.accept_admission_id,e.admission_id,new.branch,new.branch) then raise exception 'dpp_qualification_branch_intersection_missing';end if;
  end if;
 end if;return new;
end $$;
do $$ declare t text;begin
 foreach t in array array['recipient_admissions','recipient_qualifications','response_events','qualified_practice_evidence'] loop
  execute format('create trigger dpp_response_source before insert on app.dpp_%I for each row execute function app.dpp_guard_response_sources()',t);
 end loop;
end $$;
create function app.dpp_guard_issuance_binding() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare c app.credentials%rowtype;p app.dpp_pass_bindings%rowtype;pin app.dpp_requirement_pins%rowtype;
begin
 select * into c from app.credentials where id=new.credential_id;
 select * into p from app.dpp_pass_bindings where id=new.pass_binding_id;
 select * into pin from app.dpp_requirement_pins where id=p.pin_id;
 if (c.user_id,c.course_family_id,c.assessment_attempt_id,c.assessment_version_id,c.title,c.examiner_signature_name,pin.round_id)
  is distinct from (pin.subject_id,pin.family_id,p.attempt_id,p.assessment_version_id,p.title,p.examiner_signature_name,new.round_id)
  or not exists(select 1 from app.credential_events e where e.id=new.issued_event_id and e.credential_id=c.id and e.event::text='issued') then raise exception 'dpp_issuance_binding_mismatch';end if;
 return new;
end $$;
create trigger dpp_issuance_chain before insert on app.dpp_issuance_bindings for each row execute function app.dpp_guard_issuance_binding();
create function app.dpp_guard_issuance_branch() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare e app.dpp_qualified_practice_evidence%rowtype;r uuid;begin
 select * into e from app.dpp_qualified_practice_evidence where id=new.evidence_id;
 select round_id into r from app.dpp_issuance_bindings where credential_id=new.credential_id and frozen_transaction=pg_current_xact_id();
 if r is null then raise exception 'dpp_issued_evidence_already_frozen';end if;
 if (e.round_id,e.recipient_subject_id,e.branch) is distinct from (r,new.recipient_subject_id,new.branch) then raise exception 'dpp_issued_branch_mismatch';end if;return new;
end $$;
create trigger dpp_issued_branch before insert on app.dpp_issuance_branch_evidence for each row execute function app.dpp_guard_issuance_branch();

alter type app.media_purpose add value if not exists 'practice_material';
create function app.dpp_guard_material_registration() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare a app.media_assets%rowtype;begin
 select * into a from app.media_assets where id=new.media_asset_id for update;
 if a.state::text<>'ready' or a.media_type::text<>'document' or a.playback_format<>'pdf' or a.playback_object_path is null or a.content_hash_algorithm is distinct from 'sha256' or a.content_hash is distinct from new.content_sha256 then raise exception 'dpp_material_not_ready_pdf';end if;
 if new.source_kind='practice_material' then
  if a.purpose::text<>'practice_material' then raise exception 'dpp_material_purpose_mismatch';end if;
 else
  if not exists(select 1 from app.lesson_media lm join app.lessons l on l.id=lm.lesson_id join app.courses c on c.id=l.course_id where lm.id=new.source_lesson_media_id and lm.media_asset_id=new.media_asset_id and c.course_group_id=new.family_id) then raise exception 'dpp_material_provenance_mismatch';end if;
 end if;return new;
end $$;
create trigger dpp_material_guard before insert on app.dpp_material_registrations for each row execute function app.dpp_guard_material_registration();
create function app.dpp_guard_retained_material() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if exists(select 1 from app.dpp_material_registrations where media_asset_id=old.id) then
  if tg_op='DELETE' then raise exception 'dpp_material_retained';end if;
  if (new.state,new.original_object_path,new.playback_object_path,new.playback_format,new.content_hash,new.content_hash_algorithm,new.file_size) is distinct from (old.state,old.original_object_path,old.playback_object_path,old.playback_format,old.content_hash,old.content_hash_algorithm,old.file_size) then raise exception 'dpp_material_retained';end if;
 end if;return case when tg_op='DELETE' then old else new end;
end $$;
create trigger dpp_material_retained before update or delete on app.media_assets for each row execute function app.dpp_guard_retained_material();

create trigger dpp_note_no_update before update on app.dpp_response_note_bodies for each row execute function app.dpp_immutable();
create trigger dpp_contact_no_update before update on app.dpp_contact_bodies for each row execute function app.dpp_immutable();
create trigger dpp_booking_name_no_update before update on app.dpp_booking_presentation_bodies for each row execute function app.dpp_immutable();
create function app.dpp_guard_body_delete() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if tg_table_name='dpp_response_note_bodies' then
  if not exists(select 1 from app.dpp_body_purge_events p join app.dpp_response_note_revisions r on r.id=old.revision_id where p.category='A13' and p.target_ref=r.response_event_id and p.revision_ref=old.revision_id and p.policy_ref=r.policy_ref) then raise exception 'dpp_body_purge_evidence_missing';end if;
 elsif tg_table_name='dpp_booking_presentation_bodies' then
  if not exists(select 1 from app.dpp_body_purge_events p join app.dpp_booking_presentations b on b.booking_id=old.booking_id where p.category='contact' and p.target_ref=old.booking_id and p.revision_ref=old.revision_id and p.policy_ref=b.policy_ref) then raise exception 'dpp_body_purge_evidence_missing';end if;
 else
  if not exists(select 1 from app.dpp_body_purge_events p join app.dpp_contact_revisions r on r.id=old.revision_id where p.category='contact' and p.target_ref=r.provider_subject_id and p.revision_ref=old.revision_id and p.policy_ref=r.policy_ref) then raise exception 'dpp_body_purge_evidence_missing';end if;
 end if;return old;
end $$;
create trigger dpp_note_delete_evidence before delete on app.dpp_response_note_bodies for each row execute function app.dpp_guard_body_delete();
create trigger dpp_contact_delete_evidence before delete on app.dpp_contact_bodies for each row execute function app.dpp_guard_body_delete();
create trigger dpp_booking_name_delete_evidence before delete on app.dpp_booking_presentation_bodies for each row execute function app.dpp_guard_body_delete();

do $$ declare t record; f record; col record; idx text;begin
 for t in select tablename from pg_tables where schemaname='app' and tablename like 'dpp_%' loop
  execute format('alter table app.%I enable row level security',t.tablename);
  execute format('revoke all on app.%I from public, anon, authenticated',t.tablename);
  execute format('grant select,insert,update,delete on app.%I to service_role',t.tablename);
 end loop;
 for f in select p.oid::regprocedure as sig from pg_proc p join pg_namespace n on n.oid=p.pronamespace where n.nspname='app' and p.proname like 'dpp_%' loop
  execute format('revoke all on function %s from public,anon,authenticated',f.sig);
  execute format('grant execute on function %s to service_role',f.sig);
 end loop;
 for col in select c.conrelid::regclass as tbl,a.attname from pg_constraint c join pg_attribute a on a.attrelid=c.conrelid and a.attnum=c.conkey[1] join pg_class cls on cls.oid=c.conrelid join pg_namespace n on n.oid=cls.relnamespace where c.contype='f' and n.nspname='app' and cls.relname like 'dpp_%' loop
  idx:='dpp_fk_'||substr(md5(col.tbl::text||':'||col.attname),1,20);
  execute format('create index if not exists %I on %s(%I)',idx,col.tbl,col.attname);
 end loop;
end $$;
grant usage,select on app.dpp_recipient_admissions_check_order_seq, app.dpp_response_events_event_order_seq to service_role;
create index dpp_continuation_due on app.dpp_continuations(state,next_attempt_at,lease_until,id) where state<>'completed';
create index dpp_response_latest on app.dpp_response_events(booking_id,event_order desc);
create index dpp_live_provider_booking on app.dpp_practice_bookings(provider_subject_id,ends_at) where status='accepted';
create index dpp_live_recipient_booking on app.dpp_practice_bookings(recipient_subject_id,ends_at) where status='accepted';

create function app.dpp_check_issued_branch_threshold() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
declare v app.dpp_requirement_versions%rowtype; legacy_count int; peer_count int;teacher_count int;
begin
 select rv.* into v from app.dpp_pass_bindings pb join app.dpp_requirement_pins p on p.id=pb.pin_id join app.dpp_requirement_versions rv on rv.id=p.version_id where pb.id=new.pass_binding_id;
 select count(*) filter(where branch='legacy'),count(*) filter(where branch='diploma_peers'),count(*) filter(where branch='teacher') into legacy_count,peer_count,teacher_count from app.dpp_issuance_branch_evidence where credential_id=new.credential_id;
 if (v.policy_kind='legacy_unique_recipients' and legacy_count<v.minimum_unique_recipients) or (v.policy_kind='three_diploma_peers_or_one_teacher' and peer_count<3 and teacher_count<1) then raise exception 'dpp_issuance_branch_threshold_missing';end if;
 return null;
end $$;
create constraint trigger dpp_issuance_branch_threshold after insert on app.dpp_issuance_bindings deferrable initially deferred for each row execute function app.dpp_check_issued_branch_threshold();
create function app.dpp_check_reservation_conversion() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if new.state='converted' and not exists(select 1 from app.dpp_practice_bookings b where b.id=new.converted_booking_id and (b.slot_id,b.provider_subject_id,b.recipient_subject_id,b.starts_at,b.ends_at)=(new.slot_id,new.provider_subject_id,new.recipient_subject_id,new.starts_at,new.ends_at)) then raise exception 'dpp_reservation_conversion_mismatch';end if;return null;
end $$;
create constraint trigger dpp_reservation_conversion after update on app.dpp_reservations deferrable initially deferred for each row execute function app.dpp_check_reservation_conversion();
revoke all on function app.dpp_check_issued_branch_threshold(),app.dpp_check_reservation_conversion() from public,anon,authenticated;
grant execute on function app.dpp_check_issued_branch_threshold(),app.dpp_check_reservation_conversion() to service_role;
create function app.dpp_guard_core_body_restore() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if tg_table_name='dpp_booking_presentation_bodies' then
  if not exists(select 1 from app.dpp_booking_presentations b where b.booking_id=new.booking_id and b.contact_revision_id=new.revision_id) then raise exception 'dpp_booking_name_revision_mismatch';end if;
  if exists(select 1 from app.dpp_body_purge_events p where p.category='contact' and p.target_ref=new.booking_id and p.revision_ref=new.revision_id) then raise exception 'dpp_body_already_purged';end if;
 elsif exists(select 1 from app.dpp_body_purge_events p where p.revision_ref=new.revision_id and p.category=case when tg_table_name='dpp_contact_bodies' then 'contact' else 'A13' end) then raise exception 'dpp_body_already_purged';end if;return new;
end $$;
create trigger dpp_note_restore before insert on app.dpp_response_note_bodies for each row execute function app.dpp_guard_core_body_restore();
create trigger dpp_contact_restore before insert on app.dpp_contact_bodies for each row execute function app.dpp_guard_core_body_restore();
create trigger dpp_booking_name_restore before insert on app.dpp_booking_presentation_bodies for each row execute function app.dpp_guard_core_body_restore();
revoke all on function app.dpp_guard_core_body_restore() from public,anon,authenticated;
grant execute on function app.dpp_guard_core_body_restore() to service_role;
create function app.dpp_guard_material_revision() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if tg_table_name='dpp_draft_materials' then
  if not exists(select 1 from app.dpp_requirement_drafts d where d.id=new.draft_id and d.draft_transaction=pg_current_xact_id()) then raise exception 'dpp_draft_materials_already_frozen';end if;
 else
  if not exists(select 1 from app.dpp_requirement_versions v where v.id=new.version_id and v.published_transaction=pg_current_xact_id()) then raise exception 'dpp_published_materials_already_frozen';end if;
 end if;return new;
end $$;
create trigger dpp_draft_material_revision before insert on app.dpp_draft_materials for each row execute function app.dpp_guard_material_revision();
create trigger dpp_published_material_revision before insert on app.dpp_requirement_materials for each row execute function app.dpp_guard_material_revision();
create function app.dpp_check_published_materials() returns trigger language plpgsql
set search_path=pg_catalog,app as $$
begin
 if exists((select media_asset_id,position from app.dpp_draft_materials where draft_id=new.draft_id except select media_asset_id,position from app.dpp_requirement_materials where version_id=new.id)
 union all (select media_asset_id,position from app.dpp_requirement_materials where version_id=new.id except select media_asset_id,position from app.dpp_draft_materials where draft_id=new.draft_id)) then raise exception 'dpp_published_materials_draft_mismatch';end if;return null;
end $$;
create constraint trigger dpp_published_materials_exact after insert on app.dpp_requirement_versions deferrable initially deferred for each row execute function app.dpp_check_published_materials();
revoke all on function app.dpp_guard_material_revision(),app.dpp_check_published_materials() from public,anon,authenticated;
grant execute on function app.dpp_guard_material_revision(),app.dpp_check_published_materials() to service_role;

create function app.dpp_add_utc_months(p_at timestamptz,p_months integer)
returns timestamptz language sql immutable set search_path=pg_catalog,app as $$
 select ((p_at at time zone 'UTC') + make_interval(months=>p_months)) at time zone 'UTC'
$$;
create function app.dpp_hi_template_ref(p_ref text) returns boolean language sql immutable
set search_path=pg_catalog,app as $$ select p_ref in (
'c3-reflection:00000000-0000-4000-8000-000000000201:sha256:0859808be27d5fb497e505f3d8f8d08b4c5dca359a405345b52a6ea00627905d',
'c3-reflection:00000000-0000-4000-8000-000000000202:sha256:789e80a01e62f94e1d9e9058225004e57abe683357e4c402dcdc986533aeac27') $$;
create table app.dpp_report_account_cutoffs (
 subject_id uuid primary key references app.auth_subjects(user_id),
 cutoff_at timestamptz not null default clock_timestamp(),
 source_state text not null check(source_state in ('deletion_requested','tombstoned','anonymized'))
);
create table app.dpp_report_field_policies (
 template_id uuid not null references app.dpp_reflection_templates(id),
 field_id text not null check(btrim(field_id)<>''),
 policy_ref text not null references app.dpp_data_policies(policy_ref),
 readable boolean not null default false,writable boolean not null default false,
 authority_ref text not null check(btrim(authority_ref)<>''),
 primary key(template_id,field_id,policy_ref)
);
create table app.dpp_report_access_control (
 id smallint primary key check(id=1),
 enforced_at timestamptz, release_ref text, policy_ref text references app.dpp_data_policies(policy_ref),
 authority_sha256 text check(authority_sha256 ~ '^[0-9a-f]{64}$'),
 check((enforced_at is null and release_ref is null and policy_ref is null and authority_sha256 is null)
  or (enforced_at is not null and btrim(release_ref)<>'' and policy_ref is not null and authority_sha256 is not null))
);
insert into app.dpp_report_access_control(id) values(1);
create table app.dpp_practice_reports (
 id uuid primary key default gen_random_uuid(),
 booking_id uuid not null unique references app.dpp_practice_bookings(id),
 learner_subject_id uuid not null references app.auth_subjects(user_id),
 family_id uuid not null references app.course_families(id),
 round_id uuid not null references app.dpp_qualification_rounds(id),
 pin_id uuid not null references app.dpp_requirement_pins(id),
 template_id uuid not null references app.dpp_reflection_templates(id),
 policy_ref text not null references app.dpp_data_policies(policy_ref),
 first_saved_at timestamptz not null default clock_timestamp(),
 expires_at timestamptz,
 check(expires_at is null or expires_at>first_saved_at)
);
create index dpp_report_learner on app.dpp_practice_reports(learner_subject_id,family_id);
create index dpp_report_round on app.dpp_practice_reports(round_id);
create index dpp_report_pin on app.dpp_practice_reports(pin_id);
create index dpp_report_template on app.dpp_practice_reports(template_id);
create index dpp_report_policy on app.dpp_practice_reports(policy_ref);
create index dpp_report_expiry on app.dpp_practice_reports(expires_at) where expires_at is not null;
create table app.dpp_report_revisions (
 id uuid primary key default gen_random_uuid(),
 report_id uuid not null references app.dpp_practice_reports(id),
 ordinal integer not null check(ordinal>0), saved_at timestamptz not null default clock_timestamp(),
 command_id uuid not null, writer_subject_id uuid not null references app.auth_subjects(user_id),
 request_binding text not null check(request_binding ~ '^hmac-sha256:[0-9a-f]{64}$'),
 unique(report_id,ordinal), unique(writer_subject_id,command_id),unique(report_id,id)
);
create index dpp_report_revision_writer on app.dpp_report_revisions(writer_subject_id);
create table app.dpp_report_revision_bodies (
 revision_id uuid primary key references app.dpp_report_revisions(id),
 variant_id text check(variant_id is null or btrim(variant_id)<>'')
);
create table app.dpp_report_field_bodies (
 revision_id uuid not null references app.dpp_report_revision_bodies(revision_id),
 field_id text not null check(btrim(field_id)<>''),
 field_ordinal integer not null check(field_ordinal>0),
 value text,
 primary key(revision_id,field_id),unique(revision_id,field_ordinal)
);
create table app.dpp_report_erasure_orders (
 id uuid primary key default gen_random_uuid(), report_id uuid not null references app.dpp_practice_reports(id),
 revision_id uuid, field_id text,
 actor_subject_id uuid not null references app.auth_subjects(user_id),
 decision_ref text not null check(btrim(decision_ref)<>''), command_id uuid not null unique,
 effective_at timestamptz not null default clock_timestamp(),
 foreign key(report_id,revision_id) references app.dpp_report_revisions(report_id,id),
 check(field_id is null or (revision_id is not null and btrim(field_id)<>''))
);
create index dpp_report_erasure_scope on app.dpp_report_erasure_orders(report_id,revision_id,field_id);
create index dpp_report_erasure_actor on app.dpp_report_erasure_orders(actor_subject_id);
create table app.dpp_report_responsible_bindings (
 id uuid primary key default gen_random_uuid(), subject_id uuid not null references app.auth_subjects(user_id),
 owner_identity text not null check(owner_identity='person:owner'),
 authority_ref text not null check(btrim(authority_ref)<>''),
 decision_sha256 text not null check(decision_sha256 ~ '^[0-9a-f]{64}$'),
 identity_verification_ref text not null check(btrim(identity_verification_ref)<>''),
 registrar_subject_id uuid not null references app.auth_subjects(user_id),
 registration_authority_ref text not null check(btrim(registration_authority_ref)<>''),
 command_id uuid not null unique,registered_at timestamptz not null default clock_timestamp()
);
create index dpp_report_binding_subject on app.dpp_report_responsible_bindings(subject_id);
create index dpp_report_binding_registrar on app.dpp_report_responsible_bindings(registrar_subject_id);
create table app.dpp_report_binding_revocations (
 binding_id uuid primary key references app.dpp_report_responsible_bindings(id),
 revoked_at timestamptz not null default clock_timestamp(),
 decision_ref text not null check(btrim(decision_ref)<>''),
 registrar_subject_id uuid not null references app.auth_subjects(user_id), command_id uuid not null unique
);
create index dpp_report_binding_revoke_actor on app.dpp_report_binding_revocations(registrar_subject_id);
create table app.dpp_report_read_cases (
 id uuid primary key default gen_random_uuid(),binding_id uuid not null references app.dpp_report_responsible_bindings(id),
 purpose text not null check(purpose in ('report_handling','report_review')),
 policy_ref text not null references app.dpp_data_policies(policy_ref),
 decision_ref text not null check(btrim(decision_ref)<>''),
 registrar_subject_id uuid not null references app.auth_subjects(user_id),
 command_id uuid not null unique,opened_at timestamptz not null default clock_timestamp(),
 opening_xid bigint not null default txid_current()
);
create index dpp_report_case_binding on app.dpp_report_read_cases(binding_id);
create index dpp_report_case_policy on app.dpp_report_read_cases(policy_ref);
create index dpp_report_case_registrar on app.dpp_report_read_cases(registrar_subject_id);
create table app.dpp_report_case_targets (
 case_id uuid not null references app.dpp_report_read_cases(id),
 report_id uuid not null references app.dpp_practice_reports(id),
 revision_id uuid not null, field_id text not null check(btrim(field_id)<>''),
 primary key(case_id,report_id,revision_id,field_id),
 foreign key(report_id,revision_id) references app.dpp_report_revisions(report_id,id)
);
create index dpp_report_case_target_report on app.dpp_report_case_targets(report_id,revision_id);
create table app.dpp_report_case_closures (
 case_id uuid primary key references app.dpp_report_read_cases(id),closed_at timestamptz not null default clock_timestamp(),
 reason_code text not null check(reason_code in ('owner_closed','targets_terminal','binding_ended','account_closed')),
 decision_ref text, actor_subject_id uuid references app.auth_subjects(user_id),
 check((reason_code='owner_closed' and actor_subject_id is not null and btrim(decision_ref)<>'') or reason_code<>'owner_closed')
);
create index dpp_report_case_close_actor on app.dpp_report_case_closures(actor_subject_id);
create table app.dpp_report_read_grants (
 id uuid primary key default gen_random_uuid(),case_id uuid not null references app.dpp_report_read_cases(id),
 binding_id uuid not null references app.dpp_report_responsible_bindings(id),
 reviewer_subject_id uuid not null references app.auth_subjects(user_id),
 starts_at timestamptz not null,ends_at timestamptz not null,
 decision_ref text not null check(btrim(decision_ref)<>''),
 registrar_subject_id uuid not null references app.auth_subjects(user_id),
 command_id uuid not null unique,registered_at timestamptz not null default clock_timestamp(),
 registration_xid bigint not null default txid_current(),
 check(registered_at<=starts_at and starts_at<ends_at)
);
create index dpp_report_grant_case on app.dpp_report_read_grants(case_id,reviewer_subject_id,starts_at,ends_at);
create index dpp_report_grant_binding on app.dpp_report_read_grants(binding_id);
create index dpp_report_grant_reviewer on app.dpp_report_read_grants(reviewer_subject_id);
create index dpp_report_grant_registrar on app.dpp_report_read_grants(registrar_subject_id);
create table app.dpp_report_grant_targets (
 grant_id uuid not null references app.dpp_report_read_grants(id),case_id uuid not null,
 report_id uuid not null,revision_id uuid not null,field_id text not null,
 primary key(grant_id,report_id,revision_id,field_id),
 foreign key(case_id,report_id,revision_id,field_id) references app.dpp_report_case_targets(case_id,report_id,revision_id,field_id)
);
create index dpp_report_grant_target_case on app.dpp_report_grant_targets(case_id,report_id,revision_id,field_id);
create table app.dpp_report_grant_revocations (
 grant_id uuid primary key references app.dpp_report_read_grants(id),revoked_at timestamptz not null default clock_timestamp(),
 decision_ref text not null check(btrim(decision_ref)<>''),
 actor_subject_id uuid not null references app.auth_subjects(user_id),command_id uuid not null unique
);
create index dpp_report_grant_revoke_actor on app.dpp_report_grant_revocations(actor_subject_id);
create table app.dpp_report_read_receipts (
 id uuid primary key default gen_random_uuid(),actor_subject_id uuid not null references app.auth_subjects(user_id),
 reader_kind text not null check(reader_kind in ('learner','family_teacher','owner','reviewer')),
 authority_ref text not null default 'DPP-C3-HEALING-INTUITION-ACCESS-v1' check(authority_ref='DPP-C3-HEALING-INTUITION-ACCESS-v1'),
 binding_id uuid references app.dpp_report_responsible_bindings(id),case_id uuid references app.dpp_report_read_cases(id),
 grant_id uuid references app.dpp_report_read_grants(id),
 report_id uuid not null references app.dpp_practice_reports(id),revision_id uuid not null,
 policy_ref text not null references app.dpp_data_policies(policy_ref),
 event_at timestamptz not null default clock_timestamp(), expires_at timestamptz not null,
 outcome text not null check(outcome='authorized_for_delivery'),
 foreign key(report_id,revision_id) references app.dpp_report_revisions(report_id,id),
 check(expires_at=app.dpp_add_utc_months(event_at,12)),
 check((reader_kind in ('owner','reviewer') and binding_id is not null and case_id is not null) or
       (reader_kind in ('learner','family_teacher') and binding_id is null and case_id is null and grant_id is null)),
 check((reader_kind='reviewer')=(grant_id is not null))
);
create index dpp_report_receipt_actor on app.dpp_report_read_receipts(actor_subject_id);
create index dpp_report_receipt_scope on app.dpp_report_read_receipts(report_id,revision_id);
create index dpp_report_receipt_case on app.dpp_report_read_receipts(case_id);
create index dpp_report_receipt_grant on app.dpp_report_read_receipts(grant_id);
create index dpp_report_receipt_binding on app.dpp_report_read_receipts(binding_id);
create index dpp_report_receipt_expiry on app.dpp_report_read_receipts(expires_at);
create index dpp_report_receipt_policy on app.dpp_report_read_receipts(policy_ref);
create table app.dpp_report_receipt_fields (
 receipt_id uuid not null references app.dpp_report_read_receipts(id),field_id text not null,
 primary key(receipt_id,field_id)
);
create table app.dpp_report_restore_suppressions (
 id uuid primary key default gen_random_uuid(),report_id uuid not null references app.dpp_practice_reports(id),
 revision_id uuid,field_id text,purge_event_id uuid not null references app.dpp_body_purge_events(id),
 policy_ref text not null references app.dpp_data_policies(policy_ref),purged_at timestamptz not null,
 expires_at timestamptz not null,backup_horizon_verified_at timestamptz,pending_restore boolean not null default true,
 incident_ref text,next_review_at timestamptz,
 foreign key(report_id,revision_id) references app.dpp_report_revisions(report_id,id),
 check(expires_at=purged_at+interval '90 days'),
 check(field_id is null or revision_id is not null),
 unique nulls not distinct(purge_event_id,revision_id,field_id)
);
create index dpp_report_suppression_scope on app.dpp_report_restore_suppressions(report_id,revision_id,field_id);
create index dpp_report_suppression_policy on app.dpp_report_restore_suppressions(policy_ref);
create table app.dpp_report_skeleton_dependencies (
 report_id uuid not null references app.dpp_practice_reports(id),dependency_kind text not null check(dependency_kind in ('booking','idempotency','qualification','restore','case','read_audit')),
 dependency_ref uuid not null,owner_ref text not null check(btrim(owner_ref)<>''),
 checked_at timestamptz not null,review_due_at timestamptz not null,released_at timestamptz,
 check(review_due_at>checked_at and review_due_at<=checked_at+interval '30 days'),
 primary key(report_id,dependency_kind,dependency_ref)
);

create function app.dpp_report_capture_account_cutoff() returns trigger language plpgsql
set search_path=pg_catalog,app as $$ begin
 if old.deletion_state::text='active' and new.deletion_state::text<>'active' then
  insert into app.dpp_report_account_cutoffs(subject_id,cutoff_at,source_state)
   values(new.user_id,clock_timestamp(),new.deletion_state::text) on conflict(subject_id) do nothing;
 end if;return new;end $$;
create trigger dpp_report_account_cutoff after update of deletion_state on app.auth_subjects
 for each row execute function app.dpp_report_capture_account_cutoff();
create function app.dpp_report_whole_stop(p_report uuid) returns timestamptz language sql stable
set search_path=pg_catalog,app as $$
 select least(r.expires_at,c.cutoff_at,(select min(e.effective_at) from app.dpp_report_erasure_orders e
  where e.report_id=r.id and e.revision_id is null)) from app.dpp_practice_reports r
 left join app.dpp_report_account_cutoffs c on c.subject_id=r.learner_subject_id where r.id=p_report
$$;
create function app.dpp_report_field_stop(p_report uuid,p_revision uuid,p_field text) returns timestamptz language sql stable
set search_path=pg_catalog,app as $$
 select least(app.dpp_report_whole_stop(p_report),(select min(e.effective_at)
 from app.dpp_report_erasure_orders e where e.report_id=p_report and e.revision_id=p_revision
 and (e.field_id is null or e.field_id=p_field)))
$$;
create function app.dpp_report_binding_end(p_binding uuid) returns timestamptz language sql stable
set search_path=pg_catalog,app as $$ select least(v.revoked_at,c.cutoff_at)
 from app.dpp_report_responsible_bindings b left join app.dpp_report_binding_revocations v on v.binding_id=b.id
 left join app.dpp_report_account_cutoffs c on c.subject_id=b.subject_id where b.id=p_binding $$;
create function app.dpp_report_case_end(p_case uuid) returns timestamptz language sql stable
set search_path=pg_catalog,app as $$
 select least(c.closed_at,app.dpp_report_binding_end(k.binding_id),
  (select case when bool_and(app.dpp_report_field_stop(t.report_id,t.revision_id,t.field_id) is not null)
    then max(app.dpp_report_field_stop(t.report_id,t.revision_id,t.field_id)) end
   from app.dpp_report_case_targets t where t.case_id=k.id))
 from app.dpp_report_read_cases k left join app.dpp_report_case_closures c on c.case_id=k.id where k.id=p_case
$$;
create function app.dpp_report_grant_end(p_grant uuid) returns timestamptz language sql stable
set search_path=pg_catalog,app as $$
 select least(g.ends_at,v.revoked_at,app.dpp_report_case_end(g.case_id),app.dpp_report_binding_end(g.binding_id),
  c.cutoff_at,(select min(c2.cutoff_at) from app.dpp_report_grant_targets t join app.dpp_practice_reports r on r.id=t.report_id
    join app.dpp_report_account_cutoffs c2 on c2.subject_id=r.learner_subject_id where t.grant_id=g.id))
 from app.dpp_report_read_grants g left join app.dpp_report_grant_revocations v on v.grant_id=g.id
 left join app.dpp_report_account_cutoffs c on c.subject_id=g.reviewer_subject_id where g.id=p_grant
$$;
create function app.dpp_report_lock(p_report uuid,p_actor uuid,p_case uuid default null)
returns void language plpgsql security definer set search_path=pg_catalog,app as $$
declare r app.dpp_practice_reports%rowtype; actors uuid[]; b uuid; begin
 select * into r from app.dpp_practice_reports where id=p_report;if not found then raise exception 'practice_not_found';end if;
 select array_agg(distinct x order by x) into actors from (
 select r.learner_subject_id x union select p_actor union
 select k.subject_id from app.dpp_report_read_cases c join app.dpp_report_responsible_bindings k on k.id=c.binding_id where c.id=p_case union
 select targets.learner_subject_id from app.dpp_report_case_targets ct join app.dpp_practice_reports targets on targets.id=ct.report_id where ct.case_id=p_case) q where x is not null;
 perform app.dpp_lock_subjects(actors);
 perform app.dpp_lock_families(array[r.family_id]);
 perform 1 from app.dpp_qualification_rounds where id=r.round_id for update;
 perform 1 from app.dpp_requirement_pins where id=r.pin_id for update;
 perform 1 from app.dpp_practice_bookings where id=r.booking_id for update;
 if p_case is not null then perform 1 from app.dpp_report_read_cases where id=p_case for update;end if;
 perform 1 from app.dpp_practice_reports where id=p_report for update;
end $$;
create function app.dpp_report_validate_identity() returns trigger language plpgsql
set search_path=pg_catalog,app as $$ declare b app.dpp_practice_bookings%rowtype; tid uuid;begin
 select * into b from app.dpp_practice_bookings where id=new.booking_id;
 select v.reflection_template_id into tid from app.dpp_requirement_pins p join app.dpp_requirement_versions v on v.id=p.version_id where p.id=b.pin_id;
 if (new.learner_subject_id,new.family_id,new.round_id,new.pin_id,new.template_id) is distinct from
    (b.provider_subject_id,b.family_id,b.round_id,b.pin_id,tid) then raise exception 'dpp_report_identity_mismatch';end if;
 if new.policy_ref='DPP-A12-RETENTION-2026-10-29-v1' then
  if not exists(select 1 from app.dpp_reflection_templates t where t.id=new.template_id and app.dpp_hi_template_ref(t.definition_ref) and split_part(t.definition_ref,':',2)::uuid=new.family_id)
   or new.expires_at is distinct from app.dpp_add_utc_months(new.first_saved_at,12) then raise exception 'dpp_report_policy_mismatch';end if;
 end if;return new;end $$;
create trigger dpp_report_identity before insert on app.dpp_practice_reports for each row execute function app.dpp_report_validate_identity();
create function app.dpp_report_immutable() returns trigger language plpgsql set search_path=pg_catalog,app as $$ begin
 if tg_op='DELETE' and current_setting('app.dpp_report_evidence_cleanup',true)='on' then return old;end if;
 raise exception 'dpp_report_evidence_immutable';end $$;
do $$ declare n text;begin foreach n in array array['dpp_report_account_cutoffs','dpp_practice_reports','dpp_report_revisions','dpp_report_erasure_orders',
'dpp_report_responsible_bindings','dpp_report_binding_revocations','dpp_report_read_cases','dpp_report_case_targets','dpp_report_case_closures',
'dpp_report_read_grants','dpp_report_grant_targets','dpp_report_grant_revocations','dpp_report_read_receipts','dpp_report_receipt_fields'] loop
 execute format('create trigger %I before update or delete on app.%I for each row execute function app.dpp_report_immutable()',n||'_immutable',n);
end loop;end $$;
create function app.dpp_report_validate_binding() returns trigger language plpgsql set search_path=pg_catalog,app as $$begin
 perform app.dpp_lock_subjects(array[new.subject_id,new.registrar_subject_id]);
 perform pg_advisory_xact_lock(hashtextextended('dpp:report-responsible-binding',0));
 if not app.dpp_subject_active(new.subject_id) or not app.dpp_subject_active(new.registrar_subject_id) then raise exception 'dpp_report_binding_inactive';end if;
 if exists(select 1 from app.dpp_report_responsible_bindings b where app.dpp_report_binding_end(b.id) is null) then raise exception 'dpp_report_binding_conflict';end if;
 return new;end $$;
create trigger dpp_report_binding_validate before insert on app.dpp_report_responsible_bindings for each row execute function app.dpp_report_validate_binding();
create function app.dpp_report_lock_binding_revoke() returns trigger language plpgsql set search_path=pg_catalog,app as $$declare subject uuid;begin
 select subject_id into subject from app.dpp_report_responsible_bindings where id=new.binding_id;
 perform app.dpp_lock_subjects(array[subject,new.registrar_subject_id]);
 perform pg_advisory_xact_lock(hashtextextended('dpp:report-responsible-binding',0));
 return new;end $$;
create trigger dpp_report_binding_revoke_lock before insert on app.dpp_report_binding_revocations for each row execute function app.dpp_report_lock_binding_revoke();
create function app.dpp_report_validate_target() returns trigger language plpgsql set search_path=pg_catalog,app as $$
declare r app.dpp_practice_reports%rowtype; v text; d jsonb;begin
 if not exists(select 1 from app.dpp_report_read_cases c where c.id=new.case_id and c.opening_xid=txid_current()) then raise exception 'dpp_report_case_scope_immutable';end if;
 select * into r from app.dpp_practice_reports where id=new.report_id;
 select t.definition_json into d from app.dpp_reflection_templates t where t.id=r.template_id and app.dpp_hi_template_ref(t.definition_ref);
 select b.variant_id into v from app.dpp_report_revision_bodies b join app.dpp_report_revisions s on s.id=b.revision_id where s.id=new.revision_id and s.report_id=r.id;
 if d is null or v is null or not exists(select 1 from jsonb_array_elements(d->'variants') a,
 jsonb_array_elements(a->'fields') f where a->>'variant_id'=v and f->>'field_id'=new.field_id) then raise exception 'dpp_report_invalid_target';end if;
 return new;end $$;
create trigger dpp_report_target_validate before insert on app.dpp_report_case_targets for each row execute function app.dpp_report_validate_target();
create function app.dpp_report_validate_grant() returns trigger language plpgsql set search_path=pg_catalog,app as $$declare o uuid;ids uuid[];begin
 select b.subject_id into o from app.dpp_report_responsible_bindings b join app.dpp_report_read_cases c on c.binding_id=b.id where c.id=new.case_id and b.id=new.binding_id;
 select array_agg(distinct x order by x) into ids from (
 select o x union select new.reviewer_subject_id union select new.registrar_subject_id union
 select r.learner_subject_id from app.dpp_report_case_targets t join app.dpp_practice_reports r on r.id=t.report_id where t.case_id=new.case_id) q where x is not null;
 perform app.dpp_lock_subjects(ids);
 perform 1 from app.dpp_report_read_cases where id=new.case_id for update;
 if o is null or o=new.reviewer_subject_id or not app.dpp_subject_active(o) or not app.dpp_subject_active(new.reviewer_subject_id)
 or not app.dpp_subject_active(new.registrar_subject_id)
 or app.dpp_report_case_end(new.case_id)<=clock_timestamp() then raise exception 'dpp_report_grant_invalid';end if;
 if exists(select 1 from app.dpp_report_read_grants g where g.case_id=new.case_id and g.reviewer_subject_id=new.reviewer_subject_id
 and (case when app.dpp_report_grant_end(g.id)>g.starts_at then tstzrange(g.starts_at,app.dpp_report_grant_end(g.id),'[)') else 'empty'::tstzrange end) && tstzrange(new.starts_at,new.ends_at,'[)')) then raise exception 'dpp_report_grant_overlap';end if;
 return new;end $$;
create trigger dpp_report_grant_validate before insert on app.dpp_report_read_grants for each row execute function app.dpp_report_validate_grant();
create function app.dpp_report_validate_grant_target() returns trigger language plpgsql set search_path=pg_catalog,app as $$begin
 if not exists(select 1 from app.dpp_report_read_grants g where g.id=new.grant_id and g.case_id=new.case_id and g.registration_xid=txid_current()) then raise exception 'dpp_report_grant_scope_immutable';end if;return new;end $$;
create trigger dpp_report_grant_target_validate before insert on app.dpp_report_grant_targets for each row execute function app.dpp_report_validate_grant_target();
create function app.dpp_report_finite_targets() returns trigger language plpgsql set search_path=pg_catalog,app as $$begin
 if tg_table_name='dpp_report_read_cases' and not exists(select 1 from app.dpp_report_case_targets where case_id=new.id) then raise exception 'dpp_report_case_targets_required';end if;
 if tg_table_name='dpp_report_read_grants' and not exists(select 1 from app.dpp_report_grant_targets where grant_id=new.id) then raise exception 'dpp_report_grant_targets_required';end if;return null;end $$;
create constraint trigger dpp_report_case_finite after insert on app.dpp_report_read_cases deferrable initially deferred for each row execute function app.dpp_report_finite_targets();
create constraint trigger dpp_report_grant_finite after insert on app.dpp_report_read_grants deferrable initially deferred for each row execute function app.dpp_report_finite_targets();

create function app.dpp_save_report(p_actor uuid,p_booking uuid,p_command uuid,p_request_binding text,p_expected_revision uuid,p_variant text,p_answers jsonb)
returns uuid language plpgsql security definer set search_path=pg_catalog,app as $$
declare b app.dpp_practice_bookings%rowtype;r app.dpp_practice_reports%rowtype;t app.dpp_reflection_templates%rowtype;v jsonb;f jsonb;rid uuid;prior app.dpp_report_revisions%rowtype;now_at timestamptz;ord integer:=0;val jsonb;begin
 select * into b from app.dpp_practice_bookings where id=p_booking;
 if p_actor is null or not found or p_actor<>b.provider_subject_id then raise exception 'practice_not_found';end if;
 perform app.dpp_lock_subjects(array[p_actor]);
 perform app.dpp_lock_families(array[b.family_id]);
 perform 1 from app.dpp_qualification_rounds where id=b.round_id for update;
 perform 1 from app.dpp_requirement_pins where id=b.pin_id for update;
 perform 1 from app.dpp_practice_bookings where id=b.id for update;
 select * into r from app.dpp_practice_reports where booking_id=b.id for update;
 now_at:=clock_timestamp();
 if not app.dpp_subject_active(p_actor) or exists(select 1 from app.dpp_report_account_cutoffs where subject_id=p_actor) then raise exception 'practice_not_found';end if;
 if r.id is not null and app.dpp_report_whole_stop(r.id)<=now_at then raise exception 'dpp_report_terminal';end if;
 select * into prior from app.dpp_report_revisions where writer_subject_id=p_actor and command_id=p_command;
 if found then
  if prior.report_id is distinct from r.id or prior.request_binding<>p_request_binding then raise exception 'dpp_report_command_conflict';end if;
  return prior.id;
 end if;
 select tt.* into t from app.dpp_requirement_pins p join app.dpp_requirement_versions rv on rv.id=p.version_id
 join app.dpp_reflection_templates tt on tt.id=rv.reflection_template_id where p.id=b.pin_id;
 if not found or t.policy_ref is null then raise exception 'dpp_report_policy_unavailable';end if;
 perform 1 from app.dpp_report_field_policies where template_id=t.id and policy_ref=t.policy_ref order by field_id for share;
 now_at:=clock_timestamp();
 if r.id is not null and app.dpp_report_whole_stop(r.id)<=now_at then raise exception 'dpp_report_terminal';end if;
 if jsonb_typeof(p_answers) is distinct from 'object' then raise exception 'dpp_report_answers_invalid';end if;
 if p_variant is null then
  if p_answers<>'{}'::jsonb then raise exception 'dpp_report_answers_invalid';end if;
 else
  select x into v from jsonb_array_elements(t.definition_json->'variants') x where x->>'variant_id'=p_variant;
  if v is null then raise exception 'dpp_report_variant_invalid';end if;
  if exists(select 1 from jsonb_object_keys(p_answers) key where not exists(select 1 from jsonb_array_elements(v->'fields') x where x->>'field_id'=key)) then raise exception 'dpp_report_field_invalid';end if;
 end if;
 if r.id is null then
  if p_expected_revision is not null then raise exception 'dpp_report_revision_conflict';end if;
  insert into app.dpp_practice_reports(booking_id,learner_subject_id,family_id,round_id,pin_id,template_id,policy_ref,first_saved_at,expires_at)
  values(b.id,p_actor,b.family_id,b.round_id,b.pin_id,t.id,t.policy_ref,now_at,
  case when t.policy_ref='DPP-A12-RETENTION-2026-10-29-v1' then app.dpp_add_utc_months(now_at,12) else null end) returning * into r;
 else
  select * into prior from app.dpp_report_revisions where report_id=r.id order by ordinal desc limit 1;
  if prior.id is distinct from p_expected_revision then raise exception 'dpp_report_revision_conflict';end if;
 end if;
 if p_variant is not null then
  for f in select x from jsonb_array_elements(v->'fields') x loop
   if p_answers ? (f->>'field_id') then
    val:=p_answers->(f->>'field_id');
    if jsonb_typeof(val) not in ('string','null') then raise exception 'dpp_report_value_invalid';end if;
    if not exists(select 1 from app.dpp_report_field_policies z where z.template_id=t.id and z.field_id=f->>'field_id' and z.policy_ref=t.policy_ref and z.writable) then raise exception 'dpp_report_field_closed';end if;
   end if;
  end loop;
 end if;
 insert into app.dpp_report_revisions(report_id,ordinal,saved_at,command_id,writer_subject_id,request_binding)
 values(r.id,coalesce(prior.ordinal,0)+1,now_at,p_command,p_actor,p_request_binding) returning id into rid;
 insert into app.dpp_report_revision_bodies(revision_id,variant_id) values(rid,p_variant);
 if p_variant is not null then
  for f in select x from jsonb_array_elements(v->'fields') x loop
   ord:=ord+1;
   if exists(select 1 from app.dpp_report_field_policies z where z.template_id=t.id and z.field_id=f->>'field_id' and z.policy_ref=t.policy_ref and z.writable) then
    insert into app.dpp_report_field_bodies(revision_id,field_id,field_ordinal,value)
      values(rid,f->>'field_id',ord,p_answers->>(f->>'field_id'));
   end if;
  end loop;
 end if;
 insert into app.dpp_report_skeleton_dependencies(report_id,dependency_kind,dependency_ref,owner_ref,checked_at,review_due_at)
 values(r.id,'booking',b.id,'DPP-M11/C3 booking reference',now_at,now_at+interval '30 days') on conflict do nothing;
 return rid;end $$;

create function app.dpp_read_report_projection(p_actor uuid,p_report uuid,p_revision uuid,p_case uuid default null)
returns jsonb language plpgsql security definer set search_path=pg_catalog,app as $$
declare r app.dpp_practice_reports%rowtype;t app.dpp_reflection_templates%rowtype;k app.dpp_report_read_cases%rowtype;
b app.dpp_report_responsible_bindings%rowtype;g uuid;role_kind text;v text;items jsonb;receipt uuid;n integer;now_at timestamptz;begin
 perform app.dpp_report_lock(p_report,p_actor,p_case);
 perform 1 from app.dpp_report_access_control where id=1 for share;
 perform 1 from app.dpp_report_field_policies f join app.dpp_practice_reports z on z.template_id=f.template_id and z.policy_ref=f.policy_ref where z.id=p_report order by f.field_id for share of f;
 now_at:=clock_timestamp();
 select * into r from app.dpp_practice_reports where id=p_report;
 select * into t from app.dpp_reflection_templates where id=r.template_id;
 if not app.dpp_hi_template_ref(t.definition_ref) or r.policy_ref<>'DPP-A12-RETENTION-2026-10-29-v1' then raise exception 'practice_report_read_unavailable';end if;
 if not app.dpp_subject_active(p_actor) or not app.dpp_subject_active(r.learner_subject_id) or app.dpp_report_whole_stop(r.id)<=now_at
 or not exists(select 1 from app.dpp_report_revisions where id=p_revision and report_id=r.id)
 or exists(select 1 from app.dpp_report_erasure_orders e where e.report_id=r.id and e.revision_id=p_revision and e.field_id is null and e.effective_at<=now_at)
 then raise exception 'practice_not_found';end if;
 if p_case is null then
  if p_actor=r.learner_subject_id then role_kind:='learner';
  elsif exists(select 1 from app.course_families f join app.auth_subjects a on a.user_id=f.teacher_id where f.id=r.family_id and f.teacher_id=p_actor and a.role::text='teacher') then role_kind:='family_teacher';
  else raise exception 'practice_not_found';end if;
 else
  if not app.dpp_hi_template_ref(t.definition_ref) then raise exception 'practice_not_found';end if;
  if not exists(select 1 from app.dpp_report_access_control where id=1 and enforced_at is not null and policy_ref=r.policy_ref) then raise exception 'practice_report_read_unavailable';end if;
  select * into k from app.dpp_report_read_cases where id=p_case;
  select * into b from app.dpp_report_responsible_bindings where id=k.binding_id;
  if b.id is null or k.policy_ref<>r.policy_ref or not app.dpp_subject_active(b.subject_id)
   or app.dpp_report_binding_end(b.id)<=now_at or app.dpp_report_case_end(k.id)<=now_at then raise exception 'practice_not_found';end if;
  select count(*) into n from app.dpp_report_responsible_bindings z where app.dpp_report_binding_end(z.id) is null;
  if n<>1 then raise exception 'practice_report_read_unavailable';end if;
  if p_actor=b.subject_id then role_kind:='owner';
  else
   select count(*),min(id::text)::uuid into n,g from app.dpp_report_read_grants z where z.case_id=k.id and z.binding_id=b.id
    and z.reviewer_subject_id=p_actor and z.starts_at<=now_at and now_at<app.dpp_report_grant_end(z.id);
   if n<>1 then raise exception 'practice_not_found';end if;
   perform 1 from app.dpp_report_read_grants where id=g for update;
   now_at:=clock_timestamp();
   if not exists(select 1 from app.dpp_report_read_grants z where z.id=g and z.starts_at<=now_at and now_at<app.dpp_report_grant_end(z.id)) then raise exception 'practice_not_found';end if;
   role_kind:='reviewer';
  end if;
 end if;
 select variant_id into v from app.dpp_report_revision_bodies where revision_id=p_revision;
 select jsonb_agg(jsonb_build_object('field_id',f.field_id,'value',f.value) order by f.field_ordinal) into items
 from app.dpp_report_field_bodies f join app.dpp_report_field_policies z on z.template_id=r.template_id and z.field_id=f.field_id and z.policy_ref=r.policy_ref and z.readable
 where f.revision_id=p_revision and (app.dpp_report_field_stop(r.id,p_revision,f.field_id) is null or now_at<app.dpp_report_field_stop(r.id,p_revision,f.field_id))
 and (p_case is null or exists(select 1 from app.dpp_report_case_targets x where x.case_id=k.id and x.report_id=r.id and x.revision_id=p_revision and x.field_id=f.field_id))
 and (g is null or exists(select 1 from app.dpp_report_grant_targets x where x.grant_id=g and x.report_id=r.id and x.revision_id=p_revision and x.field_id=f.field_id));
 if items is null and p_case is not null then raise exception 'practice_not_found';end if;
 items:=coalesce(items,'[]'::jsonb);
 insert into app.dpp_report_read_receipts(actor_subject_id,reader_kind,binding_id,case_id,grant_id,report_id,revision_id,policy_ref,event_at,expires_at,outcome)
 values(p_actor,role_kind,b.id,k.id,g,r.id,p_revision,r.policy_ref,now_at,app.dpp_add_utc_months(now_at,12),'authorized_for_delivery') returning id into receipt;
 insert into app.dpp_report_receipt_fields(receipt_id,field_id) select receipt,x->>'field_id' from jsonb_array_elements(items)x;
 return jsonb_build_object('report_ref',r.id,'revision_ref',p_revision,'variant_id',v,'fields',items,'read_receipt_ref',receipt);
end $$;
create function app.dpp_erase_report(p_actor uuid,p_report uuid,p_revision uuid,p_field text,p_decision text,p_command uuid)
returns uuid language plpgsql security definer set search_path=pg_catalog,app as $$declare r app.dpp_practice_reports%rowtype;e app.dpp_report_erasure_orders%rowtype;id_out uuid;begin
 perform app.dpp_report_lock(p_report,p_actor);select * into r from app.dpp_practice_reports where id=p_report;
 if p_actor<>r.learner_subject_id or not app.dpp_subject_active(p_actor) then raise exception 'practice_not_found';end if;
 select * into e from app.dpp_report_erasure_orders where command_id=p_command;
 if found then if (e.actor_subject_id,e.report_id,e.revision_id,e.field_id,e.decision_ref) is distinct from (p_actor,p_report,p_revision,p_field,p_decision) then raise exception 'dpp_report_command_conflict';end if;return e.id;end if;
 if p_revision is not null and not exists(select 1 from app.dpp_report_revisions where id=p_revision and report_id=p_report) then raise exception 'practice_not_found';end if;
 if p_field is not null and not exists(select 1 from app.dpp_report_field_bodies where revision_id=p_revision and field_id=p_field) then raise exception 'practice_not_found';end if;
 insert into app.dpp_report_erasure_orders(report_id,revision_id,field_id,actor_subject_id,decision_ref,command_id)
 values(p_report,p_revision,p_field,p_actor,p_decision,p_command) returning id into id_out;return id_out;end $$;
create function app.dpp_purge_report(p_report uuid,p_operation uuid) returns integer language plpgsql security definer set search_path=pg_catalog,app as $$
declare r app.dpp_practice_reports%rowtype;n integer;variants integer;now_at timestamptz;event_id uuid;scopes jsonb;x jsonb;begin
 select * into r from app.dpp_practice_reports where id=p_report;if not found then raise exception 'practice_not_found';end if;
 perform app.dpp_report_lock(p_report,r.learner_subject_id);now_at:=clock_timestamp();
 if exists(select 1 from app.dpp_body_purge_events where operation_id=p_operation and target_ref=p_report and category='A12') then return 0;end if;
 if exists(select 1 from app.dpp_body_purge_events where operation_id=p_operation) then raise exception 'dpp_report_command_conflict';end if;
 with erased as (delete from app.dpp_report_field_bodies f using app.dpp_report_revisions v where v.id=f.revision_id and v.report_id=p_report
  and app.dpp_report_field_stop(p_report,v.id,f.field_id)<=now_at returning f.revision_id,f.field_id)
 select count(*),jsonb_agg(jsonb_build_object('revision_id',revision_id,'field_id',field_id)) into n,scopes from erased;
 delete from app.dpp_report_revision_bodies rb using app.dpp_report_revisions v where rb.revision_id=v.id and v.report_id=p_report
  and (app.dpp_report_whole_stop(p_report)<=now_at or exists(select 1 from app.dpp_report_erasure_orders e where e.report_id=p_report and e.revision_id=v.id and e.field_id is null and e.effective_at<=now_at));
 get diagnostics variants=row_count;
 if n>0 or variants>0 or app.dpp_report_whole_stop(p_report)<=now_at then
  insert into app.dpp_body_purge_events(category,target_ref,policy_ref,operation_id,reason_code,outcome)
   values('A12',p_report,r.policy_ref,p_operation,'accepted_scope_or_retention',case when n>0 or variants>0 then 'purged' else 'already_absent' end) returning id into event_id;
  if app.dpp_report_whole_stop(p_report)<=now_at then
   insert into app.dpp_report_restore_suppressions(report_id,purge_event_id,policy_ref,purged_at,expires_at)
    values(p_report,event_id,r.policy_ref,now_at,now_at+interval '90 days');
  else
   for x in select z from jsonb_array_elements(coalesce(scopes,'[]'::jsonb)) z loop
    insert into app.dpp_report_restore_suppressions(report_id,revision_id,field_id,purge_event_id,policy_ref,purged_at,expires_at)
     values(p_report,(x->>'revision_id')::uuid,x->>'field_id',event_id,r.policy_ref,now_at,now_at+interval '90 days');
   end loop;
   insert into app.dpp_report_restore_suppressions(report_id,revision_id,purge_event_id,policy_ref,purged_at,expires_at)
    select p_report,e.revision_id,event_id,r.policy_ref,now_at,now_at+interval '90 days'
    from app.dpp_report_erasure_orders e where e.report_id=p_report and e.revision_id is not null and e.field_id is null and e.effective_at<=now_at
    on conflict do nothing;
  end if;
 end if;
 return n;end $$;

create function app.dpp_guard_report_body_restore() returns trigger language plpgsql
set search_path=pg_catalog,app as $$declare rid uuid;field text;now_at timestamptz:=clock_timestamp();begin
 if tg_op='UPDATE' then raise exception 'dpp_report_body_revision_immutable';end if;
 select report_id into rid from app.dpp_report_revisions where id=new.revision_id;
 if tg_table_name='dpp_report_field_bodies' then field:=new.field_id;end if;
 if app.dpp_report_whole_stop(rid)<=now_at
 or exists(select 1 from app.dpp_report_erasure_orders e where e.report_id=rid and e.revision_id=new.revision_id and (e.field_id is null or e.field_id=field) and e.effective_at<=now_at)
 or exists(select 1 from app.dpp_report_restore_suppressions z where z.report_id=rid and (z.revision_id is null or z.revision_id=new.revision_id) and (z.field_id is null or z.field_id=field))
 then raise exception 'dpp_report_body_restore_forbidden';end if;return new;end $$;
create trigger dpp_report_variant_restore before insert or update on app.dpp_report_revision_bodies for each row execute function app.dpp_guard_report_body_restore();
create trigger dpp_report_field_restore before insert or update on app.dpp_report_field_bodies for each row execute function app.dpp_guard_report_body_restore();
revoke all on function app.dpp_guard_report_body_restore() from public,anon,authenticated,service_role;

create function app.dpp_revoke_report_grant(p_actor uuid,p_grant uuid,p_decision text,p_command uuid)
returns void language plpgsql security definer set search_path=pg_catalog,app as $$declare g app.dpp_report_read_grants%rowtype;o uuid;ids uuid[];begin
 select * into g from app.dpp_report_read_grants where id=p_grant;
 select subject_id into o from app.dpp_report_responsible_bindings where id=g.binding_id;
 select array_agg(distinct x order by x) into ids from (select p_actor x union select o union select g.reviewer_subject_id union
 select r.learner_subject_id from app.dpp_report_grant_targets t join app.dpp_practice_reports r on r.id=t.report_id where t.grant_id=g.id) q;
 perform app.dpp_lock_subjects(ids);
 select * into g from app.dpp_report_read_grants where id=p_grant;
 if not found then raise exception 'practice_not_found';end if;
 if p_actor is distinct from o or not app.dpp_subject_active(o) or app.dpp_report_binding_end(g.binding_id)<=clock_timestamp() then raise exception 'practice_not_found';end if;
 perform 1 from app.dpp_report_read_cases where id=g.case_id for update;
 perform 1 from app.dpp_report_read_grants where id=g.id for update;
 if exists(select 1 from app.dpp_report_grant_revocations where grant_id=g.id and (decision_ref,command_id) is distinct from (p_decision,p_command)) then raise exception 'dpp_report_command_conflict';end if;
 insert into app.dpp_report_grant_revocations(grant_id,decision_ref,actor_subject_id,command_id) values(g.id,p_decision,p_actor,p_command) on conflict(grant_id) do nothing;
end $$;
create function app.dpp_close_report_case(p_actor uuid,p_case uuid,p_decision text) returns void language plpgsql security definer set search_path=pg_catalog,app as $$
declare o uuid;ids uuid[];begin
 select b.subject_id into o from app.dpp_report_read_cases c join app.dpp_report_responsible_bindings b on b.id=c.binding_id where c.id=p_case;
 select array_agg(distinct x order by x) into ids from(select p_actor x union select o union select r.learner_subject_id from app.dpp_report_case_targets t join app.dpp_practice_reports r on r.id=t.report_id where t.case_id=p_case)q;
 perform app.dpp_lock_subjects(ids);
 if o is distinct from p_actor or not app.dpp_subject_active(o) then raise exception 'practice_not_found';end if;
 perform 1 from app.dpp_report_read_cases where id=p_case for update;
 insert into app.dpp_report_case_closures(case_id,reason_code,decision_ref,actor_subject_id) values(p_case,'owner_closed',p_decision,p_actor) on conflict(case_id) do nothing;
end $$;
create function app.dpp_prune_report_access_evidence() returns integer language plpgsql security definer set search_path=pg_catalog,app as $$
declare n integer:=0;x record;now_at timestamptz:=clock_timestamp();
 receipts uuid[];grants uuid[];cases uuid[];bindings uuid[];lock_cases uuid[];lock_grants uuid[];lock_bindings uuid[];reports uuid[];actors uuid[];families uuid[];
begin
 select coalesce(array_agg(id order by id),'{}'::uuid[]) into receipts from app.dpp_report_read_receipts where expires_at<=now_at;
 select coalesce(array_agg(id order by id),'{}'::uuid[]) into grants from app.dpp_report_read_grants g where app.dpp_add_utc_months(app.dpp_report_grant_end(g.id),12)<=now_at;
 select coalesce(array_agg(id order by id),'{}'::uuid[]) into cases from app.dpp_report_read_cases c where app.dpp_report_case_end(c.id)<=now_at;
 select coalesce(array_agg(id order by id),'{}'::uuid[]) into bindings from app.dpp_report_responsible_bindings b where app.dpp_report_binding_end(b.id)<=now_at;
 select coalesce(array_agg(distinct id order by id),'{}'::uuid[]) into lock_grants from (
  select unnest(grants) id union select grant_id from app.dpp_report_read_receipts where id=any(receipts))z where id is not null;
 select coalesce(array_agg(distinct id order by id),'{}'::uuid[]) into lock_cases from (
  select unnest(cases) id union select case_id from app.dpp_report_read_grants where id=any(lock_grants)
  union select case_id from app.dpp_report_read_receipts where id=any(receipts))z where id is not null;
 select coalesce(array_agg(distinct id order by id),'{}'::uuid[]) into lock_bindings from (
  select unnest(bindings) id union select binding_id from app.dpp_report_read_cases where id=any(lock_cases)
  union select binding_id from app.dpp_report_read_grants where id=any(lock_grants)
  union select binding_id from app.dpp_report_read_receipts where id=any(receipts))z where id is not null;
 select coalesce(array_agg(distinct id order by id),'{}'::uuid[]) into reports from (
  select report_id id from app.dpp_report_case_targets where case_id=any(lock_cases)
  union select report_id from app.dpp_report_read_receipts where id=any(receipts))z where id is not null;
 select coalesce(array_agg(distinct id order by id),'{}'::uuid[]) into actors from (
  select learner_subject_id id from app.dpp_practice_reports where id=any(reports)
  union select actor_subject_id from app.dpp_report_read_receipts where id=any(receipts)
  union select subject_id from app.dpp_report_responsible_bindings where id=any(lock_bindings)
  union select registrar_subject_id from app.dpp_report_responsible_bindings where id=any(lock_bindings)
  union select registrar_subject_id from app.dpp_report_read_cases where id=any(lock_cases)
  union select reviewer_subject_id from app.dpp_report_read_grants where id=any(lock_grants)
  union select registrar_subject_id from app.dpp_report_read_grants where id=any(lock_grants))z where id is not null;
 perform app.dpp_lock_subjects(actors);
 select coalesce(array_agg(distinct family_id order by family_id),'{}'::uuid[]) into families from app.dpp_practice_reports where id=any(reports);
 perform app.dpp_lock_families(families);
 perform 1 from app.dpp_qualification_rounds where id in(select round_id from app.dpp_practice_reports where id=any(reports)) order by id for update;
 perform 1 from app.dpp_requirement_pins where id in(select pin_id from app.dpp_practice_reports where id=any(reports)) order by id for update;
 perform 1 from app.dpp_practice_bookings where id in(select booking_id from app.dpp_practice_reports where id=any(reports)) order by id for update;
 perform 1 from app.dpp_report_read_cases where id=any(lock_cases) order by id for update;
 perform 1 from app.dpp_practice_reports where id=any(reports) order by id for update;
 perform 1 from app.dpp_report_read_grants where id=any(lock_grants) order by id for update;
 perform 1 from app.dpp_report_read_receipts where id=any(receipts) order by id for update;
 now_at:=clock_timestamp();
 perform set_config('app.dpp_report_evidence_cleanup','on',true);
 for x in select id from app.dpp_report_read_receipts where id=any(receipts) and expires_at<=now_at order by id loop
  delete from app.dpp_report_receipt_fields where receipt_id=x.id;delete from app.dpp_report_read_receipts where id=x.id;n:=n+1;
 end loop;
 for x in select id from app.dpp_report_read_grants g where id=any(grants) and app.dpp_add_utc_months(app.dpp_report_grant_end(g.id),12)<=now_at
 and not exists(select 1 from app.dpp_report_read_receipts r where r.grant_id=g.id) order by id loop
  delete from app.dpp_report_grant_revocations where grant_id=x.id;delete from app.dpp_report_grant_targets where grant_id=x.id;delete from app.dpp_report_read_grants where id=x.id;n:=n+1;
 end loop;
 for x in select id from app.dpp_report_read_cases c where id=any(cases) and app.dpp_report_case_end(c.id)<=now_at
 and not exists(select 1 from app.dpp_report_read_grants g where g.case_id=c.id)
 and not exists(select 1 from app.dpp_report_read_receipts r where r.case_id=c.id) order by id loop
  delete from app.dpp_report_case_closures where case_id=x.id;delete from app.dpp_report_case_targets where case_id=x.id;delete from app.dpp_report_read_cases where id=x.id;n:=n+1;
 end loop;
 for x in select id from app.dpp_report_responsible_bindings b where id=any(bindings) and app.dpp_report_binding_end(b.id)<=now_at
 and not exists(select 1 from app.dpp_report_read_cases c where c.binding_id=b.id)
 and not exists(select 1 from app.dpp_report_read_grants g where g.binding_id=b.id)
 and not exists(select 1 from app.dpp_report_read_receipts r where r.binding_id=b.id) order by id loop
  delete from app.dpp_report_binding_revocations where binding_id=x.id;delete from app.dpp_report_responsible_bindings where id=x.id;n:=n+1;
 end loop;
 perform set_config('app.dpp_report_evidence_cleanup','off',true);return n;end $$;

do $$ declare n text; p record;begin
 foreach n in array array['dpp_report_account_cutoffs','dpp_report_field_policies','dpp_report_access_control','dpp_practice_reports','dpp_report_revisions',
 'dpp_report_revision_bodies','dpp_report_field_bodies','dpp_report_erasure_orders','dpp_report_responsible_bindings','dpp_report_binding_revocations',
 'dpp_report_read_cases','dpp_report_case_targets','dpp_report_case_closures','dpp_report_read_grants','dpp_report_grant_targets','dpp_report_grant_revocations',
 'dpp_report_read_receipts','dpp_report_receipt_fields','dpp_report_restore_suppressions','dpp_report_skeleton_dependencies'] loop
 execute format('alter table app.%I enable row level security',n);
 execute format('revoke all on app.%I from public,anon,authenticated,service_role',n);
 end loop;
 for p in select oid::regprocedure sig from pg_proc where pronamespace='app'::regnamespace and
 (proname like 'dpp_report_%' or proname in ('dpp_add_utc_months','dpp_hi_template_ref','dpp_save_report','dpp_read_report_projection','dpp_erase_report','dpp_purge_report','dpp_revoke_report_grant','dpp_close_report_case','dpp_prune_report_access_evidence')) loop
 execute format('revoke all on function %s from public,anon,authenticated,service_role',p.sig);
 end loop;
end $$;
grant execute on function app.dpp_save_report(uuid,uuid,uuid,text,uuid,text,jsonb),
 app.dpp_read_report_projection(uuid,uuid,uuid,uuid),app.dpp_erase_report(uuid,uuid,uuid,text,text,uuid),
 app.dpp_purge_report(uuid,uuid),app.dpp_revoke_report_grant(uuid,uuid,text,uuid),
 app.dpp_close_report_case(uuid,uuid,text),app.dpp_prune_report_access_evidence() to service_role;

create function app.dpp_pc_immutable() returns trigger language plpgsql as $$
begin raise exception 'dpp_pc_immutable_evidence'; end; $$;

create table app.pro_commands (
 id uuid primary key, actor_id uuid not null references app.auth_subjects(user_id),
 operation text not null check (operation in ('presentation','choice','submit','review','suspend','restore','authority','activate')),
 request_hmac bytea not null check (octet_length(request_hmac)=32), hmac_key_id text not null check (btrim(hmac_key_id)<>''),
 result_ref uuid not null, recorded_at timestamptz not null default statement_timestamp()
);
create table app.pro_terms_versions (
 id text primary key, document_sha256 text not null check (document_sha256 ~ '^[0-9a-f]{64}$'),
 p10a_receipt_ref text not null check (btrim(p10a_receipt_ref)<>''), approved_at timestamptz not null,
 unique(id,document_sha256)
);
create table app.pro_activation_snapshots (
 id uuid primary key, activated_at timestamptz not null, source_revision text not null check (btrim(source_revision)<>''),
 captured_at timestamptz not null default statement_timestamp()
);
create table app.pro_activation_attempts (
 activation_id uuid not null references app.pro_activation_snapshots(id),
 attempt_id uuid not null references app.assessment_attempts(id), user_id uuid not null references app.auth_subjects(user_id),
 submitted_at timestamptz not null, primary key(activation_id,attempt_id)
);
create index pro_activation_attempt_user_idx on app.pro_activation_attempts(user_id,activation_id,submitted_at,attempt_id);
create table app.pro_presentations (
 id uuid primary key default gen_random_uuid(), user_id uuid not null references app.auth_subjects(user_id),
 attempt_id uuid not null references app.assessment_attempts(id),
 activation_id uuid references app.pro_activation_snapshots(id), automatic boolean not null,
 context text not null check(context in ('result','requirements','diploma_view')),
 command_id uuid not null unique references app.pro_commands(id), presented_at timestamptz not null default statement_timestamp(),
 unique(id,user_id)
);
create unique index pro_automatic_presentation_once_idx on app.pro_presentations(user_id) where automatic;
create table app.pro_choice_events (
 id uuid primary key default gen_random_uuid(), user_id uuid not null references app.auth_subjects(user_id),
 choice boolean not null, source text not null check(source in ('result','requirements','diploma_view')),
 presentation_id uuid not null, command_id uuid not null unique references app.pro_commands(id),
 occurred_at timestamptz not null default statement_timestamp(),
 foreign key(presentation_id,user_id) references app.pro_presentations(id,user_id), unique(id,user_id)
);
create table app.pro_applications (
 id uuid primary key default gen_random_uuid(), user_id uuid not null references app.auth_subjects(user_id),
 yes_event_id uuid not null, previous_rejected_id uuid references app.pro_applications(id),
 state text not null check(state in ('started','submitted','approved','rejected','withdrawn')),
 revision bigint not null default 1 check(revision>0), opened_at timestamptz not null default statement_timestamp(),
 submitted_at timestamptz, withdrawn_at timestamptz,
 foreign key(yes_event_id,user_id) references app.pro_choice_events(id,user_id), unique(id,user_id),
 check(submitted_at is null or submitted_at>=opened_at), check(withdrawn_at is null or withdrawn_at>=opened_at),
 check(state not in ('submitted','approved','rejected') or submitted_at is not null),
 check(state<>'withdrawn' or withdrawn_at is not null)
);
create unique index pro_one_pending_application_idx on app.pro_applications(user_id) where state in ('started','submitted');
create table app.pro_terms_acceptances (
 id uuid primary key default gen_random_uuid(), application_id uuid not null, user_id uuid not null references app.auth_subjects(user_id),
 terms_id text not null, document_sha256 text not null,
 command_id uuid not null unique references app.pro_commands(id), accepted_at timestamptz not null default statement_timestamp(),
 foreign key(application_id,user_id) references app.pro_applications(id,user_id),
 foreign key(terms_id,document_sha256) references app.pro_terms_versions(id,document_sha256),
 unique(application_id,terms_id)
);
create table app.pro_review_authority_events (
 id uuid primary key default gen_random_uuid(), recipient_id uuid not null references app.auth_subjects(user_id),
 action text not null check(action in ('grant','revoke')), previous_event_id uuid references app.pro_review_authority_events(id),
 decision_owner text not null check(decision_owner='person:owner'), statement_id uuid not null unique,
 decision_document_ref text not null, decision_document_bytes bytea not null,
 document_sha256 text not null check(document_sha256 ~ '^[0-9a-f]{64}$'),
 statement_sha256 text not null check(statement_sha256 ~ '^[0-9a-f]{64}$'),
 source_commit text not null check(source_commit ~ '^[0-9a-f]{40}$'),
 signed_expected_previous uuid, registration_proof_ref uuid not null,
 registered_by uuid not null references app.auth_subjects(user_id), recorded_at timestamptz not null default statement_timestamp(),
 check(previous_event_id is not distinct from signed_expected_previous), unique(previous_event_id)
);
create unique index pro_review_authority_first_idx on app.pro_review_authority_events(recipient_id) where previous_event_id is null;
create table app.pro_review_decisions (
 id uuid primary key default gen_random_uuid(), user_id uuid not null references app.auth_subjects(user_id),
 application_id uuid, reviewer_id uuid not null references app.auth_subjects(user_id),
 authority_event_id uuid not null references app.pro_review_authority_events(id),
 outcome text not null check(outcome in ('approve','reject','suspend','restore')),
 reason_code text check(reason_code in ('conduct_promises_results','conduct_health_care','conduct_diploma_as_title')),
 expected_revision bigint not null check(expected_revision>0), command_id uuid not null unique references app.pro_commands(id),
 conflict_clear boolean not null check(conflict_clear), conflict_checked_at timestamptz not null,
 decided_at timestamptz not null default statement_timestamp(),
 foreign key(application_id,user_id) references app.pro_applications(id,user_id),
 check(reviewer_id<>user_id), check(outcome not in ('reject','suspend') or reason_code is not null),
 check(outcome not in ('approve','reject') or application_id is not null)
);
create table app.pro_review_conflict_sources (
 decision_id uuid not null references app.pro_review_decisions(id),
 source_kind text not null check(source_kind in ('enrollment','passed_attempt','credential','historical_course_teacher')),
 source_ref uuid not null, teacher_id uuid not null references app.auth_subjects(user_id),
 primary key(decision_id,source_kind,source_ref,teacher_id)
);
create table app.pro_status_events (
 id uuid primary key default gen_random_uuid(), user_id uuid not null references app.auth_subjects(user_id),
 previous_event_id uuid references app.pro_status_events(id),
 from_status text not null check(from_status in ('not_chosen','applied','reviewed','active','rejected','suspended')),
 to_status text not null check(to_status in ('not_chosen','applied','reviewed','active','rejected','suspended')),
 cause_kind text not null check(cause_kind in ('issued','revoked','submission','review','choice','reactivation','teacher_role_end','activation')),
 credential_event_id uuid references app.credential_events(id), choice_event_id uuid references app.pro_choice_events(id),
 application_id uuid references app.pro_applications(id), review_decision_id uuid references app.pro_review_decisions(id),
 other_source_ref uuid, reason_code text check(reason_code in ('conduct_promises_results','conduct_health_care','conduct_diploma_as_title')),
 occurred_at timestamptz not null default statement_timestamp(), unique(previous_event_id),
 check(from_status<>to_status), check(num_nonnulls(credential_event_id,choice_event_id,application_id,review_decision_id,other_source_ref)=1),
 constraint pro_status_cause_shape_check check(
 (cause_kind in ('issued','revoked') and credential_event_id is not null) or
 (cause_kind='choice' and choice_event_id is not null) or
 (cause_kind='submission' and application_id is not null) or
 (cause_kind='review' and review_decision_id is not null) or
 (cause_kind in ('reactivation','teacher_role_end','activation') and other_source_ref is not null))
);
create unique index pro_status_first_idx on app.pro_status_events(user_id) where previous_event_id is null;
create table app.pro_family_rights (
 id uuid primary key default gen_random_uuid(), user_id uuid not null references app.auth_subjects(user_id),
 course_family_id uuid not null references app.course_families(id), credential_id uuid not null unique references app.credentials(id),
 status_event_id uuid not null references app.pro_status_events(id), saved_at timestamptz not null default statement_timestamp(),
 ended_at timestamptz, end_reason text check(end_reason in ('credential_revoked','review_decision')),
 check((ended_at is null)=(end_reason is null)), check(ended_at is null or ended_at>=saved_at)
);
create unique index pro_live_family_right_idx on app.pro_family_rights(user_id,course_family_id) where ended_at is null;
create table app.pro_consumer_positions (
 source text not null check(source in ('credential_issued','credential_revoked')),
 credential_id uuid not null references app.credentials(id), event_id uuid not null references app.credential_events(id),
 processed_at timestamptz not null default statement_timestamp(), primary key(source,event_id)
);
create table app.pro_activation_attempts_log (
 id uuid primary key default gen_random_uuid(), user_id uuid not null references app.auth_subjects(user_id),
 credential_id uuid not null references app.credentials(id), credential_event_id uuid not null references app.credential_events(id),
 attempt_no integer not null check(attempt_no>0), status_class text not null check(status_class in ('pending','succeeded','retry','escalated','not_applicable')),
 escalation_ref uuid, occurred_at timestamptz not null default statement_timestamp(), unique(credential_event_id,attempt_no),
 check(status_class<>'escalated' or escalation_ref is not null)
);

create function app.dpp_pro_source_guard() returns trigger language plpgsql set search_path=pg_catalog,app as $$
declare v_user uuid; v_pass boolean; v_current uuid; v_at timestamptz;
begin
 if tg_table_name in ('pro_activation_attempts','pro_presentations') then
  select user_id,passed,submitted_at into v_user,v_pass,v_at from app.assessment_attempts where id=new.attempt_id;
  if v_user is distinct from new.user_id or v_pass is distinct from true or v_at is null then raise exception 'pro_requires_own_pass'; end if;
  if tg_table_name='pro_activation_attempts' then
   if new.submitted_at is distinct from v_at then raise exception 'pro_snapshot_source_mismatch'; end if;
  elsif new.activation_id is not null then
   select attempt_id into v_current from app.pro_activation_attempts where activation_id=new.activation_id and user_id=new.user_id order by submitted_at,attempt_id limit 1;
   if new.context<>'diploma_view' or new.attempt_id is distinct from v_current then raise exception 'pro_historical_anchor_mismatch'; end if;
  end if;
 elsif tg_table_name='pro_applications' then
  if not exists(select from app.pro_choice_events where id=new.yes_event_id and user_id=new.user_id and choice) then raise exception 'pro_requires_yes_fact'; end if;
  if new.previous_rejected_id is not null and not exists(select from app.pro_applications where id=new.previous_rejected_id and user_id=new.user_id and state='rejected') then raise exception 'pro_previous_application_mismatch'; end if;
  if tg_op='UPDATE' and (new.id,new.user_id,new.yes_event_id,new.previous_rejected_id,new.opened_at) is distinct from (old.id,old.user_id,old.yes_event_id,old.previous_rejected_id,old.opened_at) then raise exception 'pro_application_identity_pinned'; end if;
 elsif tg_table_name='pro_family_rights' then
  if not exists(select from app.credentials where id=new.credential_id and user_id=new.user_id and course_family_id=new.course_family_id) then raise exception 'pro_family_credential_mismatch'; end if;
  if tg_op='UPDATE' and ((new.id,new.user_id,new.course_family_id,new.credential_id,new.status_event_id,new.saved_at) is distinct from (old.id,old.user_id,old.course_family_id,old.credential_id,old.status_event_id,old.saved_at) or old.ended_at is not null) then raise exception 'pro_family_right_pinned'; end if;
 end if;
 return new;
end; $$;
create trigger pro_activation_attempt_source before insert on app.pro_activation_attempts for each row execute function app.dpp_pro_source_guard();
create trigger pro_presentation_source before insert on app.pro_presentations for each row execute function app.dpp_pro_source_guard();
create trigger pro_application_source before insert or update on app.pro_applications for each row execute function app.dpp_pro_source_guard();
create trigger pro_right_source before insert or update on app.pro_family_rights for each row execute function app.dpp_pro_source_guard();

create table app.connect_commands (
 id uuid primary key, actor_id uuid not null references app.auth_subjects(user_id),
 operation text not null check(operation in ('create','link','refresh','review','decision','authority','restart','closure_request','closure_withdraw')),
 request_hmac bytea not null check(octet_length(request_hmac)=32), hmac_key_id text not null check(btrim(hmac_key_id)<>''),
 result_ref uuid not null, recorded_at timestamptz not null default statement_timestamp()
);
create table app.connect_creations (
 id uuid primary key default gen_random_uuid(), user_id uuid not null references app.auth_subjects(user_id),
 request_ref uuid not null unique, metadata_ref uuid not null unique,
 origin text not null check(origin in ('ja_fact','probe')), yes_event_id uuid, probe_operation_ref uuid,
 configuration_version text not null, mode text not null check(mode in ('test','live')),
 state text not null check(state in ('pending','awaiting_probe_closure','escalated','completed','cancelled')),
 reserved_at timestamptz not null default statement_timestamp(), sent_at timestamptz, completed_at timestamptz, escalation_ref uuid,
 foreign key(yes_event_id,user_id) references app.pro_choice_events(id,user_id),
 check((origin='ja_fact' and yes_event_id is not null and probe_operation_ref is null) or (origin='probe' and yes_event_id is null and probe_operation_ref is not null)),
 check(state not in ('completed','cancelled') or completed_at is not null),
 unique(id,user_id)
);
create unique index connect_one_unresolved_creation_idx on app.connect_creations(user_id,mode) where state in ('pending','awaiting_probe_closure','escalated');
create table app.connect_creation_attempts (
 id uuid primary key default gen_random_uuid(), creation_id uuid not null references app.connect_creations(id),
 attempt_no integer not null check(attempt_no>0), operation text not null check(operation in ('create','reconcile','restart')),
 status_class text not null check(status_class in ('started','found','absent','unknown','completed','failed','escalated')),
 occurred_at timestamptz not null default statement_timestamp(), escalation_ref uuid, unique(creation_id,attempt_no)
);
create table app.connect_account_bindings (
 id uuid primary key default gen_random_uuid(), user_id uuid not null references app.auth_subjects(user_id),
 provider_account_id text not null check(provider_account_id ~ '^acct_[A-Za-z0-9]+$'), mode text not null check(mode in ('test','live')),
 configuration_version text not null, origin text not null check(origin in ('ja_fact','probe')),
 creation_id uuid not null unique, yes_event_id uuid, yes_occurred_at timestamptz,
 bound_at timestamptz not null default statement_timestamp(), closed_at timestamptz,
 close_reason text check(close_reason in ('closure_decision','probe_cleanup')),
 foreign key(creation_id,user_id) references app.connect_creations(id,user_id),
 foreign key(yes_event_id,user_id) references app.pro_choice_events(id,user_id),
 unique(provider_account_id,mode), unique(id,user_id),
 check((origin='ja_fact' and yes_event_id is not null and yes_occurred_at is not null) or (origin='probe' and yes_event_id is null and yes_occurred_at is null)),
 check((closed_at is null)=(close_reason is null)), check(closed_at is null or closed_at>=bound_at)
);
create unique index connect_one_open_binding_idx on app.connect_account_bindings(user_id,mode) where closed_at is null;
create table app.connect_link_commands (
 command_id uuid primary key references app.connect_commands(id), user_id uuid not null references app.auth_subjects(user_id),
 binding_id uuid not null, context text not null check(context in ('result','requirements','diploma_view')),
 issued_at timestamptz not null default statement_timestamp(), foreign key(binding_id,user_id) references app.connect_account_bindings(id,user_id)
);
create table app.connect_account_events (
 event_id text primary key check(event_id ~ '^evt_[A-Za-z0-9]+$'), event_type text not null,
 provider_account_id text not null, mode text not null check(mode in ('test','live')),
 api_version text not null, received_at timestamptz not null default statement_timestamp(),
 outcome_class text not null check(outcome_class in ('recorded','duplicate','ignored','reconciled','failed')),
 content_sha256 text check(content_sha256 ~ '^[0-9a-f]{64}$')
);
create table app.connect_readiness_observations (
 id uuid primary key default gen_random_uuid(), binding_id uuid not null references app.connect_account_bindings(id),
 readiness_class text not null check(readiness_class in ('unknown','pending','ready','restricted')),
 card_payments_status text not null check(card_payments_status in ('unknown','unrequested','pending','active','inactive')),
 transfers_status text not null check(transfers_status in ('unknown','unrequested','pending','active','inactive')),
 requirements_due_count integer not null check(requirements_due_count>=0),
 requirements_class text not null check(requirements_class in ('unknown','none','currently_due','eventually_due','past_due')),
 has_disabled_reason boolean not null, read_started_at timestamptz not null, observed_at timestamptz not null default statement_timestamp(),
 source text not null check(source in ('creation','event','return','member_refresh','gate')),
 source_event_id text references app.connect_account_events(event_id), check(observed_at>=read_started_at), unique(id,binding_id)
);
create table app.connect_readiness_current (
 binding_id uuid primary key references app.connect_account_bindings(id), observation_id uuid not null,
 foreign key(observation_id,binding_id) references app.connect_readiness_observations(id,binding_id)
);
create table app.connect_tax_observations (
 id uuid primary key default gen_random_uuid(), binding_id uuid not null references app.connect_account_bindings(id),
 status text not null check(status in ('verified','unverified','missing','unknown')), source_ref uuid not null, observed_at timestamptz not null default statement_timestamp()
);
create table app.connect_dormancy_events (
 id uuid primary key default gen_random_uuid(), binding_id uuid not null references app.connect_account_bindings(id),
 action text not null check(action in ('start','end')), cause text not null check(cause in ('inactivity','new_activity','new_yes','suspension','population_exit')),
 anchor_at timestamptz not null, occurred_at timestamptz not null default statement_timestamp()
);
create table app.connect_authority_events (
 id uuid primary key default gen_random_uuid(), recipient_id uuid not null references app.auth_subjects(user_id),
 action text not null check(action in ('grant','revoke')), previous_event_id uuid references app.connect_authority_events(id),
 decision_owner text not null check(decision_owner='person:owner'), decision_ref text not null,
 registered_by uuid not null references app.auth_subjects(user_id), recorded_at timestamptz not null default statement_timestamp(),
 unique(previous_event_id)
);
create unique index connect_authority_first_idx on app.connect_authority_events(recipient_id) where previous_event_id is null;
create table app.connect_reviews (
 id uuid primary key default gen_random_uuid(), binding_id uuid not null references app.connect_account_bindings(id),
 dormancy_event_id uuid not null references app.connect_dormancy_events(id),
 operator_id uuid not null references app.auth_subjects(user_id), authority_event_id uuid not null references app.connect_authority_events(id),
 outcome text not null check(outcome in ('retain','close')), command_id uuid not null unique references app.connect_commands(id),
 activity_anchor_at timestamptz not null, decided_at timestamptz not null default statement_timestamp()
);
create table app.connect_closure_cases (
 id uuid primary key default gen_random_uuid(), binding_id uuid not null references app.connect_account_bindings(id),
 opened_at timestamptz not null default statement_timestamp(), closed_at timestamptz,
 outcome text check(outcome in ('closed','causes_lapsed','retained_after_local_closure')),
 check((closed_at is null)=(outcome is null)), check(closed_at is null or closed_at>=opened_at)
);
create unique index connect_one_open_closure_idx on app.connect_closure_cases(binding_id) where closed_at is null;
create table app.connect_closure_causes (
 id uuid primary key default gen_random_uuid(), case_id uuid not null references app.connect_closure_cases(id),
 cause text not null check(cause in ('review','account_closure','member_request','probe')),
 source_ref uuid not null, review_id uuid references app.connect_reviews(id),
 command_id uuid references app.connect_commands(id), opened_at timestamptz not null default statement_timestamp(),
 withdrawn_at timestamptz, withdrawal_command_id uuid references app.connect_commands(id),
 check(withdrawn_at is null or withdrawn_at>=opened_at), check(withdrawal_command_id is null or withdrawn_at is not null),
 unique(case_id,cause,source_ref)
);
create table app.connect_account_decisions (
 id uuid primary key default gen_random_uuid(), binding_id uuid not null references app.connect_account_bindings(id),
 case_id uuid not null references app.connect_closure_cases(id), operator_id uuid not null references app.auth_subjects(user_id),
 authority_event_id uuid not null references app.connect_authority_events(id),
 kind text not null check(kind in ('close','retain_after_local_closure')),
 command_id uuid not null unique references app.connect_commands(id), decided_at timestamptz not null default statement_timestamp(),
 execution_outcome text not null check(execution_outcome in ('not_executed','closed','lapsed','retained','failed','unknown')),
 executed_at timestamptz
);
create table app.connect_decision_causes (
 decision_id uuid not null references app.connect_account_decisions(id), cause_id uuid not null references app.connect_closure_causes(id),
 primary key(decision_id,cause_id)
);
create table app.connect_consumer_positions (
 source text not null check(source in ('pro_choice','pro_status','account_reactivation','teacher_role_end','credential_issued','account_event')),
 event_ref text not null, processed_at timestamptz not null default statement_timestamp(), primary key(source,event_ref)
);
create table app.connect_last_activity (
 user_id uuid primary key references app.auth_subjects(user_id), last_activity_at timestamptz not null
);

create function app.dpp_connect_source_guard() returns trigger language plpgsql set search_path=pg_catalog,app as $$
declare v_time timestamptz; v_creation app.connect_creations%rowtype;
begin
 if tg_table_name='connect_creations' then
  if new.origin='ja_fact' and not exists(select from app.pro_choice_events where id=new.yes_event_id and user_id=new.user_id and choice) then raise exception 'connect_requires_yes_fact'; end if;
  if tg_op='UPDATE' and (new.id,new.user_id,new.request_ref,new.metadata_ref,new.origin,new.yes_event_id,new.probe_operation_ref,new.configuration_version,new.mode,new.reserved_at) is distinct from (old.id,old.user_id,old.request_ref,old.metadata_ref,old.origin,old.yes_event_id,old.probe_operation_ref,old.configuration_version,old.mode,old.reserved_at) then raise exception 'connect_creation_identity_pinned'; end if;
 elsif tg_table_name='connect_account_bindings' then
  select * into v_creation from app.connect_creations where id=new.creation_id;
  if (new.user_id,new.origin,new.mode,new.configuration_version,new.yes_event_id) is distinct from (v_creation.user_id,v_creation.origin,v_creation.mode,v_creation.configuration_version,v_creation.yes_event_id) then raise exception 'connect_creation_binding_mismatch'; end if;
  if new.origin='ja_fact' then
   select occurred_at into v_time from app.pro_choice_events where id=new.yes_event_id and choice;
   if v_time is distinct from new.yes_occurred_at then raise exception 'connect_yes_time_mismatch'; end if;
  end if;
  if tg_op='UPDATE' and ((new.id,new.user_id,new.provider_account_id,new.mode,new.configuration_version,new.origin,new.creation_id,new.yes_event_id,new.yes_occurred_at,new.bound_at) is distinct from (old.id,old.user_id,old.provider_account_id,old.mode,old.configuration_version,old.origin,old.creation_id,old.yes_event_id,old.yes_occurred_at,old.bound_at) or old.closed_at is not null) then raise exception 'connect_binding_pinned'; end if;
 elsif tg_table_name='connect_readiness_current' then
  if tg_op='UPDATE' and exists(select from app.connect_readiness_observations n,app.connect_readiness_observations o where n.id=new.observation_id and o.id=old.observation_id and (n.read_started_at,n.id)<(o.read_started_at,o.id)) then raise exception 'connect_stale_observation'; end if;
 elsif tg_table_name='connect_last_activity' then
  perform app.dpp_lock_subjects(array[new.user_id]);
  if not app.dpp_subject_active(new.user_id) then raise exception 'connect_inactive_subject'; end if;
  if tg_op='UPDATE' and (new.user_id<>old.user_id or new.last_activity_at<old.last_activity_at) then raise exception 'connect_activity_must_advance'; end if;
 end if;
 return new;
end; $$;
create trigger connect_creation_source before insert or update on app.connect_creations for each row execute function app.dpp_connect_source_guard();
create trigger connect_binding_source before insert or update on app.connect_account_bindings for each row execute function app.dpp_connect_source_guard();
create trigger connect_readiness_order before insert or update on app.connect_readiness_current for each row execute function app.dpp_connect_source_guard();
create trigger connect_activity_order before insert or update on app.connect_last_activity for each row execute function app.dpp_connect_source_guard();

create function app.dpp_pc_authority_chain_guard() returns trigger language plpgsql set search_path=pg_catalog,app as $$
declare v_last uuid;
begin
 perform app.dpp_lock_subjects(array[new.recipient_id,new.registered_by]);
 if not app.dpp_subject_active(new.registered_by) then raise exception 'authority_registrar_inactive'; end if;
 if tg_table_name='pro_review_authority_events' then
  select e.id into v_last from app.pro_review_authority_events e where e.recipient_id=new.recipient_id and not exists(select from app.pro_review_authority_events s where s.previous_event_id=e.id);
 else
  select e.id into v_last from app.connect_authority_events e where e.recipient_id=new.recipient_id and not exists(select from app.connect_authority_events s where s.previous_event_id=e.id);
 end if;
 if new.previous_event_id is distinct from v_last then raise exception 'authority_stale_predecessor'; end if;
 return new;
end; $$;
create trigger pro_review_authority_chain before insert on app.pro_review_authority_events for each row execute function app.dpp_pc_authority_chain_guard();
create trigger connect_authority_chain before insert on app.connect_authority_events for each row execute function app.dpp_pc_authority_chain_guard();

create function app.dpp_pc_decision_guard() returns trigger language plpgsql set search_path=pg_catalog,app as $$
declare v_subject uuid; v_last uuid; v_prev app.pro_status_events%rowtype; v_app app.pro_applications%rowtype;
begin
 if tg_table_name='pro_review_decisions' then
  perform app.dpp_lock_subjects(array[new.user_id,new.reviewer_id]);
  if not app.dpp_subject_active(new.user_id) or not app.dpp_subject_active(new.reviewer_id) or not exists(select from app.auth_subjects where user_id=new.reviewer_id and role::text='admin') then raise exception 'pro_review_not_authorized'; end if;
  select e.id into v_last from app.pro_review_authority_events e where e.recipient_id=new.reviewer_id and e.action='grant' and not exists(select from app.pro_review_authority_events s where s.previous_event_id=e.id);
  if v_last is distinct from new.authority_event_id then raise exception 'pro_review_not_authorized'; end if;
  if app.dpp_pro_has_teacher_conflict(new.reviewer_id,new.user_id) then raise exception 'pro_reviewer_conflict'; end if;
  if new.application_id is not null then
   select * into v_app from app.pro_applications where id=new.application_id for update;
   if v_app.user_id is distinct from new.user_id or v_app.revision is distinct from new.expected_revision or (new.outcome in ('approve','reject') and v_app.state<>'submitted') then raise exception 'pro_application_revision_conflict'; end if;
  end if;
 elsif tg_table_name='pro_status_events' then
  perform app.dpp_lock_subjects(array[new.user_id]);
  if new.cause_kind<>'revoked' and not app.dpp_subject_active(new.user_id) then raise exception 'pro_inactive_subject'; end if;
  select * into v_prev from app.pro_status_events e where e.user_id=new.user_id and not exists(select from app.pro_status_events s where s.previous_event_id=e.id);
  if new.previous_event_id is distinct from v_prev.id or new.from_status is distinct from coalesce(v_prev.to_status,'not_chosen') then raise exception 'pro_status_predecessor_conflict'; end if;
  if (new.credential_event_id is not null and not exists(select from app.credential_events e join app.credentials c on c.id=e.credential_id where e.id=new.credential_event_id and c.user_id=new.user_id and e.event::text=new.cause_kind)) or
   (new.choice_event_id is not null and not exists(select from app.pro_choice_events where id=new.choice_event_id and user_id=new.user_id)) or
   (new.application_id is not null and not exists(select from app.pro_applications where id=new.application_id and user_id=new.user_id)) or
   (new.review_decision_id is not null and not exists(select from app.pro_review_decisions where id=new.review_decision_id and user_id=new.user_id)) then raise exception 'pro_status_source_mismatch'; end if;
 elsif tg_table_name in ('connect_reviews','connect_account_decisions') then
  select user_id into v_subject from app.connect_account_bindings where id=new.binding_id;
  perform app.dpp_lock_subjects(array[v_subject,new.operator_id]);
  if not app.dpp_subject_active(new.operator_id) or not exists(select from app.auth_subjects where user_id=new.operator_id and role::text='admin') then raise exception 'connect_operator_not_authorized'; end if;
  select e.id into v_last from app.connect_authority_events e where e.recipient_id=new.operator_id and e.action='grant' and not exists(select from app.connect_authority_events s where s.previous_event_id=e.id);
  if v_last is distinct from new.authority_event_id then raise exception 'connect_operator_not_authorized'; end if;
  if tg_table_name='connect_reviews' and not exists(select from app.connect_dormancy_events where id=new.dormancy_event_id and binding_id=new.binding_id and action='start') then raise exception 'connect_dormancy_mismatch'; end if;
  if tg_table_name='connect_account_decisions' and not exists(select from app.connect_closure_cases where id=new.case_id and binding_id=new.binding_id and closed_at is null) then raise exception 'connect_case_mismatch'; end if;
 end if;
 return new;
end; $$;
create trigger pro_review_decision_guard before insert on app.pro_review_decisions for each row execute function app.dpp_pc_decision_guard();
create trigger pro_status_event_guard before insert on app.pro_status_events for each row execute function app.dpp_pc_decision_guard();
create trigger connect_review_guard before insert on app.connect_reviews for each row execute function app.dpp_pc_decision_guard();
create trigger connect_decision_guard before insert on app.connect_account_decisions for each row execute function app.dpp_pc_decision_guard();

alter type app.media_purpose add value if not exists 'credential_document';
alter table app.media_assets drop constraint media_assets_ready_canonical_format_matrix_check;
alter table app.media_assets add constraint media_assets_ready_canonical_format_matrix_check check (
 state::text<>'ready' or
 (media_type::text='audio' and playback_format='mp3') or
 (media_type::text='image' and purpose::text in ('lesson_media','lesson_exercise_media','teacher_identity_media','teacher_presence_asset') and playback_format in ('jpg','png')) or
 (media_type::text='video' and purpose::text in ('lesson_media','lesson_exercise_media','teacher_identity_media','classroom_recording_artifact') and playback_format='hls' and playback_object_path='media/'||id::text||'/playback/hls/index.m3u8') or
 (media_type::text='document' and purpose::text in ('lesson_media','lesson_exercise_media','teacher_identity_media','credential_document','practice_material') and playback_format='pdf') or
 (media_type::text='image' and purpose::text in ('course_cover','profile_media','special_offer_composite_image','special_offer_key_art_source') and playback_format='jpg')
);
alter table app.media_assets add constraint credential_document_media_shape_check check (
 purpose::text<>'credential_document' or (media_type::text='document' and ingest_format='pdf' and (playback_format is null or playback_format='pdf'))
);
create table app.credential_document_templates (
 id uuid primary key default gen_random_uuid(), course_family_id uuid not null references app.course_families(id),
 template_id text not null, template_version text not null, package_id text not null,
 package_sha256 text not null check(package_sha256 ~ '^[0-9a-f]{64}$'), pdf_member text not null check(pdf_member!~ '(^/|(^|/)\.\.(/|$))'),
 pdf_sha256 text not null check(pdf_sha256 ~ '^[0-9a-f]{64}$'), renderer_version text not null,
 renderer_sha256 text not null check(renderer_sha256 ~ '^[0-9a-f]{64}$'), font_sha256 text not null check(font_sha256 ~ '^[0-9a-f]{64}$'),
 approved_title text, examiner_signature_name text, education_variant_ref text,
 compatibility_approved boolean not null default false, compatibility_evidence_ref text,
 issuance_place text, created_at timestamptz not null default statement_timestamp(),
 unique(course_family_id,template_id,template_version,renderer_version),
 check(not compatibility_approved or (nullif(btrim(approved_title),'') is not null and nullif(btrim(examiner_signature_name),'') is not null and nullif(btrim(education_variant_ref),'') is not null and nullif(btrim(compatibility_evidence_ref),'') is not null))
);
create table app.credential_document_revisions (
 id uuid primary key default gen_random_uuid(), credential_id uuid not null references app.credentials(id),
 revision_no integer not null check(revision_no>0), template_id uuid not null references app.credential_document_templates(id),
 previous_revision_id uuid references app.credential_document_revisions(id), correction_id uuid,
 confirmed_by uuid not null references app.auth_subjects(user_id), created_at timestamptz not null default statement_timestamp(),
 state text not null default 'preparing' check(state in ('preparing','ready','needs_review','failed','revoked','superseded')),
 stopped_at timestamptz, stop_reason text check(stop_reason in ('superseded','credential_revoked','account_closed')),
 unique(credential_id,revision_no), unique(id,credential_id), unique(previous_revision_id),
 check((stopped_at is null)=(stop_reason is null)), check(stopped_at is null or stopped_at>=created_at),
 check(state not in ('revoked','superseded') or stopped_at is not null)
);
create unique index credential_document_one_current_idx on app.credential_document_revisions(credential_id) where stopped_at is null;
create table app.credential_document_snapshots (
 revision_id uuid primary key references app.credential_document_revisions(id),
 student_name_snapshot text not null check(char_length(student_name_snapshot) between 1 and 120 and student_name_snapshot=btrim(student_name_snapshot) and student_name_snapshot !~ '[[:cntrl:]]'),
 issuance_place text, captured_at timestamptz not null default statement_timestamp()
);
create table app.credential_document_media_usage (
 revision_id uuid primary key references app.credential_document_revisions(id),
 media_id uuid not null unique references app.media_assets(id),
 personal_file_sha256 text not null check(personal_file_sha256 ~ '^[0-9a-f]{64}$'), linked_at timestamptz not null default statement_timestamp()
);
create table app.credential_document_render_jobs (
 revision_id uuid primary key references app.credential_document_revisions(id),
 state text not null default 'pending' check(state in ('pending','leased','ready','failed','cancelled')),
 attempts integer not null default 0 check(attempts>=0), lease_token uuid, lease_until timestamptz,
 available_at timestamptz not null default statement_timestamp(), last_error_code text check(last_error_code in ('template_mismatch','unsupported_name','font_unavailable','render_failed','source_unavailable','permission_lost')),
 check((lease_token is null)=(lease_until is null))
);
create table app.credential_document_corrections (
 id uuid primary key default gen_random_uuid(), credential_id uuid not null references app.credentials(id),
 expected_revision integer not null check(expected_revision>0), requester_id uuid not null references app.auth_subjects(user_id),
 command_id uuid not null unique, received_at timestamptz not null default statement_timestamp(),
 state text not null default 'pending' check(state in ('pending','approved','rejected','expired')),
 decision_at timestamptz, decided_by uuid references app.auth_subjects(user_id),
 result_revision_id uuid references app.credential_document_revisions(id),
 check((state='pending')=(decision_at is null)), check(state<>'approved' or result_revision_id is not null)
);
create unique index credential_document_one_pending_correction_idx on app.credential_document_corrections(credential_id) where state='pending';
create table app.credential_document_correction_names (
 correction_id uuid primary key references app.credential_document_corrections(id),
 proposed_name text not null check(char_length(proposed_name) between 1 and 120 and proposed_name=btrim(proposed_name) and proposed_name !~ '[[:cntrl:]]')
);
create table app.credential_document_operator_bindings (
 id uuid primary key default gen_random_uuid(), user_id uuid not null references app.auth_subjects(user_id),
 person_key text not null check(person_key='person:owner'), authenticated_authority_ref text not null check(btrim(authenticated_authority_ref)<>''),
 registered_by uuid not null references app.auth_subjects(user_id), granted_at timestamptz not null default statement_timestamp(),
 revoked_at timestamptz, check(revoked_at is null or revoked_at>=granted_at)
);
create unique index credential_document_one_active_owner_idx on app.credential_document_operator_bindings(person_key) where revoked_at is null;
create table app.credential_document_operator_cases (
 correction_id uuid primary key references app.credential_document_corrections(id),
 binding_id uuid not null references app.credential_document_operator_bindings(id),
 opened_at timestamptz not null default statement_timestamp(), expires_at timestamptz not null, revoked_at timestamptz,
 check(expires_at>opened_at), check(revoked_at is null or revoked_at>=opened_at)
);
create table app.credential_document_events (
 id uuid primary key default gen_random_uuid(), revision_id uuid references app.credential_document_revisions(id),
 correction_id uuid references app.credential_document_corrections(id), actor_id uuid references app.auth_subjects(user_id),
 event_kind text not null check(event_kind in ('confirmed','rendered','render_failed','correction_requested','approved','rejected','expired','stopped','personal_data_purged')),
 occurred_at timestamptz not null default statement_timestamp(), structure_code text not null check(structure_code ~ '^[a-z0-9_]+$'),
 check(num_nonnulls(revision_id,correction_id)>=1)
);
create table app.credential_document_barriers (
 revision_id uuid primary key references app.credential_document_revisions(id),
 stopped_at timestamptz not null, reason text not null check(reason in ('superseded','credential_revoked','account_closed')),
 personal_purge_deadline timestamptz not null,
 check(personal_purge_deadline=stopped_at+interval '24 hours')
);
create table app.credential_document_media_purge_jobs (
 media_id uuid primary key references app.media_assets(id), revision_id uuid not null references app.credential_document_revisions(id),
 due_at timestamptz not null, requested_at timestamptz not null default statement_timestamp(),
 state text not null check(state in ('pending','media_owner_confirmed'))
);

alter table app.credential_document_revisions add constraint credential_document_revision_correction_fk foreign key(correction_id) references app.credential_document_corrections(id);

create function app.dpp_document_revision_guard() returns trigger language plpgsql set search_path=pg_catalog,app as $$
declare v_c app.credentials%rowtype; v_t app.credential_document_templates%rowtype; v_prev app.credential_document_revisions%rowtype;
begin
 select * into v_c from app.credentials where id=new.credential_id;
 if tg_op='INSERT' then
  perform app.dpp_lock_subjects(array[v_c.user_id,new.confirmed_by]);
 else
  perform app.dpp_lock_subjects(array[v_c.user_id]);
 end if;
 select * into v_c from app.credentials where id=new.credential_id for update;
 select * into v_t from app.credential_document_templates where id=new.template_id;
 if tg_op='INSERT' then
  if not app.dpp_subject_active(v_c.user_id) or v_c.status::text<>'active' then raise exception 'document_inactive_owner_or_credential'; end if;
  if not v_t.compatibility_approved or (v_t.course_family_id,v_t.approved_title,v_t.examiner_signature_name) is distinct from (v_c.course_family_id,v_c.title,v_c.examiner_signature_name) then raise exception 'document_template_incompatible'; end if;
  select * into v_prev from app.credential_document_revisions where credential_id=new.credential_id order by revision_no desc limit 1;
  if new.revision_no<>coalesce(v_prev.revision_no,0)+1 or new.previous_revision_id is distinct from v_prev.id then raise exception 'document_revision_conflict'; end if;
  if v_prev.id is null then
   if new.confirmed_by is distinct from v_c.user_id or new.correction_id is not null then raise exception 'document_initial_owner_required'; end if;
  elsif v_prev.stop_reason is distinct from 'superseded' or not exists(select from app.credential_document_corrections q join app.credential_document_operator_cases x on x.correction_id=q.id join app.credential_document_operator_bindings b on b.id=x.binding_id where q.id=new.correction_id and q.credential_id=new.credential_id and q.expected_revision=v_prev.revision_no and q.state='pending' and q.received_at+interval '30 days'>clock_timestamp() and b.user_id=new.confirmed_by and b.revoked_at is null and x.revoked_at is null and x.expires_at>clock_timestamp() and app.dpp_subject_active(b.user_id)) then raise exception 'document_correction_authority_required'; end if;
 else
  if (new.id,new.credential_id,new.revision_no,new.template_id,new.previous_revision_id,new.correction_id,new.confirmed_by,new.created_at) is distinct from (old.id,old.credential_id,old.revision_no,old.template_id,old.previous_revision_id,old.correction_id,old.confirmed_by,old.created_at) then raise exception 'document_revision_identity_pinned'; end if;
  if old.stopped_at is not null and (new.stopped_at,new.stop_reason,new.state) is distinct from (old.stopped_at,old.stop_reason,old.state) then raise exception 'document_terminal_revision'; end if;
  if new.state='ready' and not exists(select from app.credential_document_media_usage u join app.media_assets m on m.id=u.media_id where u.revision_id=new.id and m.state::text='ready' and m.purpose::text='credential_document' and m.playback_format='pdf') then raise exception 'document_ready_media_required'; end if;
  if new.state='ready' and (not app.dpp_subject_active(v_c.user_id) or v_c.status::text<>'active' or new.stopped_at is not null) then raise exception 'document_publish_denied'; end if;
 end if;
 return new;
end; $$;
create trigger credential_document_revision_guard before insert or update on app.credential_document_revisions for each row execute function app.dpp_document_revision_guard();
create function app.dpp_document_revision_outbox() returns trigger language plpgsql set search_path=pg_catalog,app as $$
begin
 if tg_op='INSERT' then
  insert into app.credential_document_render_jobs(revision_id) values(new.id);
 elsif old.stopped_at is null and new.stopped_at is not null then
  insert into app.credential_document_barriers(revision_id,stopped_at,reason,personal_purge_deadline) values(new.id,new.stopped_at,new.stop_reason,new.stopped_at+interval '24 hours');
  update app.credential_document_render_jobs set state='cancelled',lease_token=null,lease_until=null where revision_id=new.id;
  insert into app.credential_document_media_purge_jobs(media_id,revision_id,due_at,state) select media_id,new.id,new.stopped_at+interval '24 hours','pending' from app.credential_document_media_usage where revision_id=new.id on conflict do nothing;
 end if;
 return null;
end; $$;
create trigger credential_document_atomic_job after insert or update on app.credential_document_revisions for each row execute function app.dpp_document_revision_outbox();
create function app.dpp_document_body_guard() returns trigger language plpgsql set search_path=pg_catalog,app as $$
declare v_r app.credential_document_revisions%rowtype; v_c app.credentials%rowtype; v_name text;
begin
 select * into v_r from app.credential_document_revisions where id=new.revision_id;
 select * into v_c from app.credentials where id=v_r.credential_id;
 perform app.dpp_lock_subjects(array[v_c.user_id]);
 select * into v_c from app.credentials where id=v_c.id for update;
 select * into v_r from app.credential_document_revisions where id=v_r.id for update;
 if v_r.stopped_at is not null or exists(select from app.credential_document_barriers where revision_id=new.revision_id) or v_c.status::text<>'active' or not app.dpp_subject_active(v_c.user_id) then raise exception 'document_body_stopped'; end if;
 if tg_table_name='credential_document_snapshots' then
  v_name:=new.student_name_snapshot;
  if v_name is distinct from normalize(v_name,NFC) or v_name ~ U&'[\0080-\009F\2028\2029\202A-\202E\2066-\2069]' then raise exception 'document_invalid_name'; end if;
  if new.issuance_place is distinct from (select issuance_place from app.credential_document_templates where id=v_r.template_id) then raise exception 'document_place_source_mismatch'; end if;
  if tg_op='UPDATE' then raise exception 'document_snapshot_is_immutable'; end if;
 else
  if tg_op='UPDATE' then raise exception 'document_media_binding_immutable'; end if;
  if not exists(select from app.media_assets where id=new.media_id and media_type::text='document' and purpose::text='credential_document' and state::text='ready' and playback_format='pdf' and content_hash=new.personal_file_sha256 and content_hash_algorithm='sha256') then raise exception 'document_media_mismatch'; end if;
 end if;
 return new;
end; $$;
create trigger credential_document_snapshot_guard before insert or update on app.credential_document_snapshots for each row execute function app.dpp_document_body_guard();
create trigger credential_document_media_guard before insert or update on app.credential_document_media_usage for each row execute function app.dpp_document_body_guard();

create function app.dpp_document_stop(p_revision uuid,p_reason text) returns void language plpgsql set search_path=pg_catalog,app as $$
declare v_r app.credential_document_revisions%rowtype; v_subject uuid;
begin
 select * into v_r from app.credential_document_revisions where id=p_revision;
 select user_id into v_subject from app.credentials where id=v_r.credential_id;
 perform app.dpp_lock_subjects(array[v_subject]); perform 1 from app.credentials where id=v_r.credential_id for update;
 update app.credential_document_revisions set stopped_at=statement_timestamp(),stop_reason=p_reason,state=case when p_reason='superseded' then 'superseded' else 'revoked' end where id=p_revision and stopped_at is null;
end; $$;
create function app.dpp_document_account_stop() returns trigger language plpgsql set search_path=pg_catalog,app as $$
declare v_id uuid;
begin
 if new.deletion_state is distinct from old.deletion_state and new.deletion_state::text<>'active' then
  for v_id in select r.id from app.credential_document_revisions r join app.credentials c on c.id=r.credential_id where c.user_id=new.user_id and r.stopped_at is null order by c.id,r.id loop perform app.dpp_document_stop(v_id,'account_closed'); end loop;
  update app.credential_document_corrections set state='expired',decision_at=statement_timestamp() where requester_id=new.user_id and state='pending';
 end if;
 return null;
end; $$;
create trigger credential_document_account_stop after update of deletion_state on app.auth_subjects for each row execute function app.dpp_document_account_stop();
create function app.dpp_document_credential_stop() returns trigger language plpgsql set search_path=pg_catalog,app as $$
declare v_id uuid;
begin
 if new.status::text='revoked' and old.status::text<>'revoked' then
  for v_id in select id from app.credential_document_revisions where credential_id=new.id and stopped_at is null order by id loop perform app.dpp_document_stop(v_id,'credential_revoked'); end loop;
  update app.credential_document_corrections set state='expired',decision_at=statement_timestamp() where credential_id=new.id and state='pending';
 end if;
 return null;
end; $$;
create trigger credential_document_credential_stop after update of status on app.credentials for each row execute function app.dpp_document_credential_stop();

create function app.dpp_document_confirm(p_actor uuid,p_credential uuid,p_template uuid,p_name text) returns uuid language plpgsql set search_path=pg_catalog,app as $$
declare v_c app.credentials%rowtype; v_id uuid;
begin
 perform app.dpp_lock_subjects(array[p_actor]); select * into v_c from app.credentials where id=p_credential for update;
 if v_c.user_id is distinct from p_actor or not app.dpp_subject_active(p_actor) or v_c.status::text<>'active' then raise exception 'document_not_owned'; end if;
 if exists(select from app.credential_document_revisions where credential_id=p_credential) then raise exception 'document_name_already_confirmed'; end if;
 insert into app.credential_document_revisions(credential_id,revision_no,template_id,confirmed_by) values(p_credential,1,p_template,p_actor) returning id into v_id;
 insert into app.credential_document_snapshots(revision_id,student_name_snapshot,issuance_place) select v_id,p_name,issuance_place from app.credential_document_templates where id=p_template;
 insert into app.credential_document_events(revision_id,actor_id,event_kind,structure_code) values(v_id,p_actor,'confirmed','name_confirmed');
 return v_id;
end; $$;
create function app.dpp_document_read_snapshot(p_actor uuid,p_revision uuid) returns table(student_name text,issuance_place text) language plpgsql set search_path=pg_catalog,app as $$
declare v_c app.credentials%rowtype; v_r app.credential_document_revisions%rowtype;
begin
 perform app.dpp_lock_subjects(array[p_actor]);
 select c.* into v_c from app.credentials c join app.credential_document_revisions r on r.credential_id=c.id where r.id=p_revision for update of c;
 select * into v_r from app.credential_document_revisions where id=p_revision for update;
 if v_c.user_id is distinct from p_actor or not app.dpp_subject_active(p_actor) or v_c.status::text<>'active' or v_r.stopped_at is not null or exists(select from app.credential_document_barriers where revision_id=p_revision) then raise exception 'document_not_accessible'; end if;
 return query select s.student_name_snapshot,s.issuance_place from app.credential_document_snapshots s where s.revision_id=p_revision;
end; $$;
create function app.dpp_document_request_correction(p_actor uuid,p_credential uuid,p_expected integer,p_name text,p_command uuid) returns uuid language plpgsql set search_path=pg_catalog,app as $$
declare v_c app.credentials%rowtype; v_id uuid; v_existing app.credential_document_corrections%rowtype;
begin
 perform app.dpp_lock_subjects(array[p_actor]); select * into v_c from app.credentials where id=p_credential for update;
 if v_c.user_id is distinct from p_actor or not app.dpp_subject_active(p_actor) or v_c.status::text<>'active' then raise exception 'document_not_owned'; end if;
 select * into v_existing from app.credential_document_corrections where command_id=p_command;
 if found then
  if v_existing.requester_id<>p_actor or v_existing.credential_id<>p_credential or v_existing.expected_revision<>p_expected or not exists(select from app.credential_document_correction_names where correction_id=v_existing.id and proposed_name=p_name) then raise exception 'document_command_conflict'; end if;
  return v_existing.id;
 end if;
 if not exists(select from app.credential_document_revisions where credential_id=p_credential and revision_no=p_expected and stopped_at is null) then raise exception 'document_revision_conflict'; end if;
 if p_name is distinct from normalize(p_name,NFC) or p_name ~ U&'[\0080-\009F\2028\2029\202A-\202E\2066-\2069]' then raise exception 'document_invalid_name'; end if;
 insert into app.credential_document_corrections(credential_id,expected_revision,requester_id,command_id) values(p_credential,p_expected,p_actor,p_command) returning id into v_id;
 insert into app.credential_document_correction_names(correction_id,proposed_name) values(v_id,p_name);
 insert into app.credential_document_events(correction_id,actor_id,event_kind,structure_code) values(v_id,p_actor,'correction_requested','name_correction'); return v_id;
end; $$;
create function app.dpp_document_decide_correction(p_actor uuid,p_case uuid,p_approve boolean) returns uuid language plpgsql set search_path=pg_catalog,app as $$
declare v_case app.credential_document_corrections%rowtype; v_old app.credential_document_revisions%rowtype; v_new uuid; v_name text; v_owner uuid;
begin
 select requester_id into v_owner from app.credential_document_corrections where id=p_case;
 perform app.dpp_lock_subjects(array[p_actor,v_owner]);
 select * into v_case from app.credential_document_corrections where id=p_case;
 perform 1 from app.credentials where id=v_case.credential_id for update;
 select * into v_case from app.credential_document_corrections where id=p_case for update;
 if not app.dpp_subject_active(p_actor) or not app.dpp_subject_active(v_owner) or not exists(select from app.credential_document_operator_cases s join app.credential_document_operator_bindings b on b.id=s.binding_id where s.correction_id=p_case and b.user_id=p_actor and b.person_key='person:owner' and b.revoked_at is null and s.revoked_at is null and s.expires_at>clock_timestamp()) then raise exception 'document_case_authority_required'; end if;
 if v_case.state<>'pending' or v_case.received_at+interval '30 days'<=clock_timestamp() or not exists(select from app.credentials where id=v_case.credential_id and status::text='active') then raise exception 'document_case_closed'; end if;
 select * into v_old from app.credential_document_revisions where credential_id=v_case.credential_id and stopped_at is null for update;
 if v_old.revision_no is distinct from v_case.expected_revision then raise exception 'document_revision_conflict'; end if;
 if p_approve then
  select proposed_name into v_name from app.credential_document_correction_names where correction_id=p_case;
  if v_name is null then raise exception 'document_correction_name_unavailable'; end if;
  perform app.dpp_document_stop(v_old.id,'superseded');
  insert into app.credential_document_revisions(credential_id,revision_no,template_id,previous_revision_id,correction_id,confirmed_by) values(v_old.credential_id,v_old.revision_no+1,v_old.template_id,v_old.id,p_case,p_actor) returning id into v_new;
  insert into app.credential_document_snapshots(revision_id,student_name_snapshot,issuance_place) select v_new,v_name,issuance_place from app.credential_document_templates where id=v_old.template_id;
 end if;
 update app.credential_document_corrections set state=case when p_approve then 'approved' else 'rejected' end,decision_at=statement_timestamp(),decided_by=p_actor,result_revision_id=v_new where id=p_case;
 insert into app.credential_document_events(correction_id,revision_id,actor_id,event_kind,structure_code) values(p_case,v_new,p_actor,case when p_approve then 'approved' else 'rejected' end,'correction_decided');
 return v_new;
end; $$;
create function app.dpp_document_purge_due() returns integer language plpgsql set search_path=pg_catalog,app as $$
declare v_r record; v_n integer:=0;
begin
 for v_r in select r.id,c.user_id,r.credential_id from app.credential_document_revisions r join app.credentials c on c.id=r.credential_id where r.stopped_at is not null and exists(select from app.credential_document_snapshots s where s.revision_id=r.id) order by c.user_id,r.credential_id,r.id loop
  perform app.dpp_lock_subjects(array[v_r.user_id]); perform 1 from app.credentials where id=v_r.credential_id for update; perform 1 from app.credential_document_revisions where id=v_r.id for update;
  delete from app.credential_document_snapshots where revision_id=v_r.id;
  insert into app.credential_document_events(revision_id,event_kind,structure_code) values(v_r.id,'personal_data_purged','snapshot_purged'); v_n:=v_n+1;
 end loop;
 update app.credential_document_corrections set state='expired',decision_at=statement_timestamp() where state='pending' and received_at+interval '30 days'<=clock_timestamp();
 delete from app.credential_document_correction_names n using app.credential_document_corrections c where c.id=n.correction_id and (c.decision_at is not null or c.received_at+interval '30 days'<=clock_timestamp());
 return v_n;
end; $$;

alter table app.pro_commands enable row level security;
revoke all on app.pro_commands from public, anon, authenticated, service_role;
create trigger pro_commands_immutable before update or delete on app.pro_commands for each row execute function app.dpp_pc_immutable();
alter table app.pro_terms_versions enable row level security;
revoke all on app.pro_terms_versions from public, anon, authenticated, service_role;
create trigger pro_terms_versions_immutable before update or delete on app.pro_terms_versions for each row execute function app.dpp_pc_immutable();
alter table app.pro_activation_snapshots enable row level security;
revoke all on app.pro_activation_snapshots from public, anon, authenticated, service_role;
create trigger pro_activation_snapshots_immutable before update or delete on app.pro_activation_snapshots for each row execute function app.dpp_pc_immutable();
alter table app.pro_activation_attempts enable row level security;
revoke all on app.pro_activation_attempts from public, anon, authenticated, service_role;
create trigger pro_activation_attempts_immutable before update or delete on app.pro_activation_attempts for each row execute function app.dpp_pc_immutable();
alter table app.pro_presentations enable row level security;
revoke all on app.pro_presentations from public, anon, authenticated, service_role;
create trigger pro_presentations_immutable before update or delete on app.pro_presentations for each row execute function app.dpp_pc_immutable();
alter table app.pro_choice_events enable row level security;
revoke all on app.pro_choice_events from public, anon, authenticated, service_role;
create trigger pro_choice_events_immutable before update or delete on app.pro_choice_events for each row execute function app.dpp_pc_immutable();
alter table app.pro_applications enable row level security;
revoke all on app.pro_applications from public, anon, authenticated, service_role;
create trigger pro_applications_retain before delete on app.pro_applications for each row execute function app.dpp_pc_immutable();
alter table app.pro_terms_acceptances enable row level security;
revoke all on app.pro_terms_acceptances from public, anon, authenticated, service_role;
create trigger pro_terms_acceptances_immutable before update or delete on app.pro_terms_acceptances for each row execute function app.dpp_pc_immutable();
alter table app.pro_review_authority_events enable row level security;
revoke all on app.pro_review_authority_events from public, anon, authenticated, service_role;
create trigger pro_review_authority_events_immutable before update or delete on app.pro_review_authority_events for each row execute function app.dpp_pc_immutable();
alter table app.pro_review_decisions enable row level security;
revoke all on app.pro_review_decisions from public, anon, authenticated, service_role;
create trigger pro_review_decisions_immutable before update or delete on app.pro_review_decisions for each row execute function app.dpp_pc_immutable();
alter table app.pro_review_conflict_sources enable row level security;
revoke all on app.pro_review_conflict_sources from public, anon, authenticated, service_role;
create trigger pro_review_conflict_sources_immutable before update or delete on app.pro_review_conflict_sources for each row execute function app.dpp_pc_immutable();
alter table app.pro_status_events enable row level security;
revoke all on app.pro_status_events from public, anon, authenticated, service_role;
create trigger pro_status_events_immutable before update or delete on app.pro_status_events for each row execute function app.dpp_pc_immutable();
alter table app.pro_family_rights enable row level security;
revoke all on app.pro_family_rights from public, anon, authenticated, service_role;
create trigger pro_family_rights_retain before delete on app.pro_family_rights for each row execute function app.dpp_pc_immutable();
alter table app.pro_consumer_positions enable row level security;
revoke all on app.pro_consumer_positions from public, anon, authenticated, service_role;
alter table app.pro_activation_attempts_log enable row level security;
revoke all on app.pro_activation_attempts_log from public, anon, authenticated, service_role;
create trigger pro_activation_attempts_log_immutable before update or delete on app.pro_activation_attempts_log for each row execute function app.dpp_pc_immutable();
alter table app.connect_commands enable row level security;
revoke all on app.connect_commands from public, anon, authenticated, service_role;
create trigger connect_commands_immutable before update or delete on app.connect_commands for each row execute function app.dpp_pc_immutable();
alter table app.connect_creations enable row level security;
revoke all on app.connect_creations from public, anon, authenticated, service_role;
create trigger connect_creations_retain before delete on app.connect_creations for each row execute function app.dpp_pc_immutable();
alter table app.connect_creation_attempts enable row level security;
revoke all on app.connect_creation_attempts from public, anon, authenticated, service_role;
create trigger connect_creation_attempts_immutable before update or delete on app.connect_creation_attempts for each row execute function app.dpp_pc_immutable();
alter table app.connect_account_bindings enable row level security;
revoke all on app.connect_account_bindings from public, anon, authenticated, service_role;
create trigger connect_account_bindings_retain before delete on app.connect_account_bindings for each row execute function app.dpp_pc_immutable();
alter table app.connect_link_commands enable row level security;
revoke all on app.connect_link_commands from public, anon, authenticated, service_role;
create trigger connect_link_commands_immutable before update or delete on app.connect_link_commands for each row execute function app.dpp_pc_immutable();
alter table app.connect_account_events enable row level security;
revoke all on app.connect_account_events from public, anon, authenticated, service_role;
create trigger connect_account_events_immutable before update or delete on app.connect_account_events for each row execute function app.dpp_pc_immutable();
alter table app.connect_readiness_observations enable row level security;
revoke all on app.connect_readiness_observations from public, anon, authenticated, service_role;
create trigger connect_readiness_observations_immutable before update or delete on app.connect_readiness_observations for each row execute function app.dpp_pc_immutable();
alter table app.connect_readiness_current enable row level security;
revoke all on app.connect_readiness_current from public, anon, authenticated, service_role;
create trigger connect_readiness_current_retain before delete on app.connect_readiness_current for each row execute function app.dpp_pc_immutable();
alter table app.connect_tax_observations enable row level security;
revoke all on app.connect_tax_observations from public, anon, authenticated, service_role;
create trigger connect_tax_observations_immutable before update or delete on app.connect_tax_observations for each row execute function app.dpp_pc_immutable();
alter table app.connect_dormancy_events enable row level security;
revoke all on app.connect_dormancy_events from public, anon, authenticated, service_role;
create trigger connect_dormancy_events_immutable before update or delete on app.connect_dormancy_events for each row execute function app.dpp_pc_immutable();
alter table app.connect_authority_events enable row level security;
revoke all on app.connect_authority_events from public, anon, authenticated, service_role;
create trigger connect_authority_events_immutable before update or delete on app.connect_authority_events for each row execute function app.dpp_pc_immutable();
alter table app.connect_reviews enable row level security;
revoke all on app.connect_reviews from public, anon, authenticated, service_role;
create trigger connect_reviews_immutable before update or delete on app.connect_reviews for each row execute function app.dpp_pc_immutable();
alter table app.connect_closure_cases enable row level security;
revoke all on app.connect_closure_cases from public, anon, authenticated, service_role;
create trigger connect_closure_cases_retain before delete on app.connect_closure_cases for each row execute function app.dpp_pc_immutable();
alter table app.connect_closure_causes enable row level security;
revoke all on app.connect_closure_causes from public, anon, authenticated, service_role;
create trigger connect_closure_causes_retain before delete on app.connect_closure_causes for each row execute function app.dpp_pc_immutable();
alter table app.connect_account_decisions enable row level security;
revoke all on app.connect_account_decisions from public, anon, authenticated, service_role;
create trigger connect_account_decisions_retain before delete on app.connect_account_decisions for each row execute function app.dpp_pc_immutable();
alter table app.connect_decision_causes enable row level security;
revoke all on app.connect_decision_causes from public, anon, authenticated, service_role;
create trigger connect_decision_causes_immutable before update or delete on app.connect_decision_causes for each row execute function app.dpp_pc_immutable();
alter table app.connect_consumer_positions enable row level security;
revoke all on app.connect_consumer_positions from public, anon, authenticated, service_role;
alter table app.connect_last_activity enable row level security;
revoke all on app.connect_last_activity from public, anon, authenticated, service_role;
alter table app.credential_document_templates enable row level security;
revoke all on app.credential_document_templates from public, anon, authenticated, service_role;
create trigger credential_document_templates_immutable before update or delete on app.credential_document_templates for each row execute function app.dpp_pc_immutable();
alter table app.credential_document_revisions enable row level security;
revoke all on app.credential_document_revisions from public, anon, authenticated, service_role;
create trigger credential_document_revisions_retain before delete on app.credential_document_revisions for each row execute function app.dpp_pc_immutable();
alter table app.credential_document_snapshots enable row level security;
revoke all on app.credential_document_snapshots from public, anon, authenticated, service_role;
alter table app.credential_document_media_usage enable row level security;
revoke all on app.credential_document_media_usage from public, anon, authenticated, service_role;
alter table app.credential_document_render_jobs enable row level security;
revoke all on app.credential_document_render_jobs from public, anon, authenticated, service_role;
create trigger credential_document_render_jobs_retain before delete on app.credential_document_render_jobs for each row execute function app.dpp_pc_immutable();
alter table app.credential_document_corrections enable row level security;
revoke all on app.credential_document_corrections from public, anon, authenticated, service_role;
create trigger credential_document_corrections_retain before delete on app.credential_document_corrections for each row execute function app.dpp_pc_immutable();
alter table app.credential_document_correction_names enable row level security;
revoke all on app.credential_document_correction_names from public, anon, authenticated, service_role;
alter table app.credential_document_operator_bindings enable row level security;
revoke all on app.credential_document_operator_bindings from public, anon, authenticated, service_role;
create trigger credential_document_operator_bindings_retain before delete on app.credential_document_operator_bindings for each row execute function app.dpp_pc_immutable();
alter table app.credential_document_operator_cases enable row level security;
revoke all on app.credential_document_operator_cases from public, anon, authenticated, service_role;
create trigger credential_document_operator_cases_retain before delete on app.credential_document_operator_cases for each row execute function app.dpp_pc_immutable();
alter table app.credential_document_events enable row level security;
revoke all on app.credential_document_events from public, anon, authenticated, service_role;
create trigger credential_document_events_immutable before update or delete on app.credential_document_events for each row execute function app.dpp_pc_immutable();
alter table app.credential_document_barriers enable row level security;
revoke all on app.credential_document_barriers from public, anon, authenticated, service_role;
create trigger credential_document_barriers_immutable before update or delete on app.credential_document_barriers for each row execute function app.dpp_pc_immutable();
alter table app.credential_document_media_purge_jobs enable row level security;
revoke all on app.credential_document_media_purge_jobs from public, anon, authenticated, service_role;
create index pro_commands_actor_id_idx on app.pro_commands(actor_id);
create index pro_activation_attempts_activation_id_idx on app.pro_activation_attempts(activation_id);
create index pro_activation_attempts_attempt_id_idx on app.pro_activation_attempts(attempt_id);
create index pro_activation_attempts_user_id_idx on app.pro_activation_attempts(user_id);
create index pro_presentations_user_id_idx on app.pro_presentations(user_id);
create index pro_presentations_attempt_id_idx on app.pro_presentations(attempt_id);
create index pro_presentations_activation_id_idx on app.pro_presentations(activation_id);
create index pro_presentations_command_id_idx on app.pro_presentations(command_id);
create index pro_choice_events_user_id_idx on app.pro_choice_events(user_id);
create index pro_choice_events_command_id_idx on app.pro_choice_events(command_id);
create index pro_applications_user_id_idx on app.pro_applications(user_id);
create index pro_applications_previous_rejected_id_idx on app.pro_applications(previous_rejected_id);
create index pro_terms_acceptances_user_id_idx on app.pro_terms_acceptances(user_id);
create index pro_terms_acceptances_command_id_idx on app.pro_terms_acceptances(command_id);
create index pro_review_authority_events_recipient_id_idx on app.pro_review_authority_events(recipient_id);
create index pro_review_authority_events_previous_event_id_idx on app.pro_review_authority_events(previous_event_id);
create index pro_review_authority_events_registered_by_idx on app.pro_review_authority_events(registered_by);
create index pro_review_decisions_user_id_idx on app.pro_review_decisions(user_id);
create index pro_review_decisions_reviewer_id_idx on app.pro_review_decisions(reviewer_id);
create index pro_review_decisions_authority_event_id_idx on app.pro_review_decisions(authority_event_id);
create index pro_review_decisions_command_id_idx on app.pro_review_decisions(command_id);
create index pro_review_conflict_sources_decision_id_idx on app.pro_review_conflict_sources(decision_id);
create index pro_review_conflict_sources_teacher_id_idx on app.pro_review_conflict_sources(teacher_id);
create index pro_status_events_user_id_idx on app.pro_status_events(user_id);
create index pro_status_events_previous_event_id_idx on app.pro_status_events(previous_event_id);
create index pro_status_events_credential_event_id_idx on app.pro_status_events(credential_event_id);
create index pro_status_events_choice_event_id_idx on app.pro_status_events(choice_event_id);
create index pro_status_events_application_id_idx on app.pro_status_events(application_id);
create index pro_status_events_review_decision_id_idx on app.pro_status_events(review_decision_id);
create index pro_family_rights_user_id_idx on app.pro_family_rights(user_id);
create index pro_family_rights_course_family_id_idx on app.pro_family_rights(course_family_id);
create index pro_family_rights_credential_id_idx on app.pro_family_rights(credential_id);
create index pro_family_rights_status_event_id_idx on app.pro_family_rights(status_event_id);
create index pro_consumer_positions_credential_id_idx on app.pro_consumer_positions(credential_id);
create index pro_consumer_positions_event_id_idx on app.pro_consumer_positions(event_id);
create index pro_activation_attempts_log_user_id_idx on app.pro_activation_attempts_log(user_id);
create index pro_activation_attempts_log_credential_id_idx on app.pro_activation_attempts_log(credential_id);
create index pro_activation_attempts_log_credential_event_id_idx on app.pro_activation_attempts_log(credential_event_id);
create index connect_commands_actor_id_idx on app.connect_commands(actor_id);
create index connect_creations_user_id_idx on app.connect_creations(user_id);
create index connect_creation_attempts_creation_id_idx on app.connect_creation_attempts(creation_id);
create index connect_account_bindings_user_id_idx on app.connect_account_bindings(user_id);
create index connect_link_commands_user_id_idx on app.connect_link_commands(user_id);
create index connect_readiness_observations_binding_id_idx on app.connect_readiness_observations(binding_id);
create index connect_readiness_observations_source_event_id_idx on app.connect_readiness_observations(source_event_id);
create index connect_tax_observations_binding_id_idx on app.connect_tax_observations(binding_id);
create index connect_dormancy_events_binding_id_idx on app.connect_dormancy_events(binding_id);
create index connect_authority_events_recipient_id_idx on app.connect_authority_events(recipient_id);
create index connect_authority_events_previous_event_id_idx on app.connect_authority_events(previous_event_id);
create index connect_authority_events_registered_by_idx on app.connect_authority_events(registered_by);
create index connect_reviews_binding_id_idx on app.connect_reviews(binding_id);
create index connect_reviews_dormancy_event_id_idx on app.connect_reviews(dormancy_event_id);
create index connect_reviews_operator_id_idx on app.connect_reviews(operator_id);
create index connect_reviews_authority_event_id_idx on app.connect_reviews(authority_event_id);
create index connect_reviews_command_id_idx on app.connect_reviews(command_id);
create index connect_closure_cases_binding_id_idx on app.connect_closure_cases(binding_id);
create index connect_closure_causes_case_id_idx on app.connect_closure_causes(case_id);
create index connect_closure_causes_review_id_idx on app.connect_closure_causes(review_id);
create index connect_closure_causes_command_id_idx on app.connect_closure_causes(command_id);
create index connect_closure_causes_withdrawal_command_i_idx on app.connect_closure_causes(withdrawal_command_id);
create index connect_account_decisions_binding_id_idx on app.connect_account_decisions(binding_id);
create index connect_account_decisions_case_id_idx on app.connect_account_decisions(case_id);
create index connect_account_decisions_operator_id_idx on app.connect_account_decisions(operator_id);
create index connect_account_decisions_authority_event_id_idx on app.connect_account_decisions(authority_event_id);
create index connect_account_decisions_command_id_idx on app.connect_account_decisions(command_id);
create index connect_decision_causes_decision_id_idx on app.connect_decision_causes(decision_id);
create index connect_decision_causes_cause_id_idx on app.connect_decision_causes(cause_id);
create index credential_document_templates_course_family_id_idx on app.credential_document_templates(course_family_id);
create index credential_document_revisions_credential_id_idx on app.credential_document_revisions(credential_id);
create index credential_document_revisions_template_id_idx on app.credential_document_revisions(template_id);
create index credential_document_revisions_previous_revision_id_idx on app.credential_document_revisions(previous_revision_id);
create index credential_document_revisions_confirmed_by_idx on app.credential_document_revisions(confirmed_by);
create index credential_document_media_usage_media_id_idx on app.credential_document_media_usage(media_id);
create index credential_document_corrections_credential_id_idx on app.credential_document_corrections(credential_id);
create index credential_document_corrections_requester_id_idx on app.credential_document_corrections(requester_id);
create index credential_document_corrections_decided_by_idx on app.credential_document_corrections(decided_by);
create index credential_document_corrections_result_revision_id_idx on app.credential_document_corrections(result_revision_id);
create index credential_document_operator_bin_user_id_idx on app.credential_document_operator_bindings(user_id);
create index credential_document_operator_bin_registered_by_idx on app.credential_document_operator_bindings(registered_by);
create index credential_document_operator_cas_binding_id_idx on app.credential_document_operator_cases(binding_id);
create index credential_document_events_revision_id_idx on app.credential_document_events(revision_id);
create index credential_document_events_correction_id_idx on app.credential_document_events(correction_id);
create index credential_document_events_actor_id_idx on app.credential_document_events(actor_id);
create index credential_document_media_purge__revision_id_idx on app.credential_document_media_purge_jobs(revision_id);
revoke all on function app.dpp_pc_immutable() from public, anon, authenticated, service_role;
revoke all on function app.dpp_pro_source_guard() from public, anon, authenticated, service_role;
revoke all on function app.dpp_connect_source_guard() from public, anon, authenticated, service_role;
revoke all on function app.dpp_pc_authority_chain_guard() from public, anon, authenticated, service_role;
revoke all on function app.dpp_pc_decision_guard() from public, anon, authenticated, service_role;
revoke all on function app.dpp_document_revision_guard() from public, anon, authenticated, service_role;
revoke all on function app.dpp_document_revision_outbox() from public, anon, authenticated, service_role;
revoke all on function app.dpp_document_body_guard() from public, anon, authenticated, service_role;
revoke all on function app.dpp_document_stop(uuid, text) from public, anon, authenticated, service_role;
revoke all on function app.dpp_document_account_stop() from public, anon, authenticated, service_role;
revoke all on function app.dpp_document_credential_stop() from public, anon, authenticated, service_role;
revoke all on function app.dpp_document_confirm(uuid, uuid, uuid, text) from public, anon, authenticated, service_role;
revoke all on function app.dpp_document_read_snapshot(uuid, uuid) from public, anon, authenticated, service_role;
revoke all on function app.dpp_document_request_correction(uuid, uuid, integer, text, uuid) from public, anon, authenticated, service_role;
revoke all on function app.dpp_document_decide_correction(uuid, uuid, boolean) from public, anon, authenticated, service_role;
revoke all on function app.dpp_document_purge_due() from public, anon, authenticated, service_role;

create function app.dpp_document_auxiliary_guard() returns trigger language plpgsql set search_path=pg_catalog,app as $$
declare v_q app.credential_document_corrections%rowtype; v_subject uuid;
begin
 if tg_table_name='credential_document_correction_names' then
  select * into v_q from app.credential_document_corrections where id=new.correction_id;
  perform app.dpp_lock_subjects(array[v_q.requester_id]);
  select * into v_q from app.credential_document_corrections where id=new.correction_id for update;
  if v_q.state is distinct from 'pending' or v_q.received_at+interval '30 days'<=clock_timestamp() or not app.dpp_subject_active(v_q.requester_id) then raise exception 'document_correction_body_stopped'; end if;
  if new.proposed_name is distinct from normalize(new.proposed_name,NFC) or new.proposed_name ~ U&'[\0080-\009F\2028\2029\202A-\202E\2066-\2069]' then raise exception 'document_invalid_name'; end if;
  if tg_op='UPDATE' then raise exception 'document_correction_name_pinned'; end if;
 elsif tg_table_name='credential_document_corrections' then
  perform app.dpp_lock_subjects(array[new.requester_id]);
  if tg_op='INSERT' then
   if not app.dpp_subject_active(new.requester_id) or not exists(select from app.credentials where id=new.credential_id and user_id=new.requester_id and status::text='active') then raise exception 'document_not_owned'; end if;
  elsif (new.id,new.credential_id,new.expected_revision,new.requester_id,new.command_id,new.received_at) is distinct from (old.id,old.credential_id,old.expected_revision,old.requester_id,old.command_id,old.received_at) or old.state<>'pending' then raise exception 'document_correction_identity_pinned'; end if;
 elsif tg_table_name='credential_document_operator_bindings' then
  perform app.dpp_lock_subjects(array[new.user_id,new.registered_by]);
  if tg_op='UPDATE' and ((new.id,new.user_id,new.person_key,new.authenticated_authority_ref,new.registered_by,new.granted_at) is distinct from (old.id,old.user_id,old.person_key,old.authenticated_authority_ref,old.registered_by,old.granted_at) or old.revoked_at is not null or new.revoked_at is null) then raise exception 'document_operator_binding_pinned'; end if;
 elsif tg_table_name='credential_document_operator_cases' then
  select user_id into v_subject from app.credential_document_operator_bindings where id=new.binding_id;
  perform app.dpp_lock_subjects(array[v_subject]);
  if not app.dpp_subject_active(v_subject) or not exists(select from app.credential_document_operator_bindings where id=new.binding_id and revoked_at is null) then raise exception 'document_case_authority_required'; end if;
  if tg_op='UPDATE' and ((new.correction_id,new.binding_id,new.opened_at,new.expires_at) is distinct from (old.correction_id,old.binding_id,old.opened_at,old.expires_at) or old.revoked_at is not null or new.revoked_at is null) then raise exception 'document_case_scope_pinned'; end if;
 elsif tg_table_name='credential_document_media_usage' and tg_op='DELETE' then
  if not exists(select from app.credential_document_barriers b join app.credential_document_media_purge_jobs j on j.revision_id=b.revision_id where b.revision_id=old.revision_id and j.media_id=old.media_id and j.state='media_owner_confirmed') then raise exception 'document_media_owner_purge_required'; end if;
  return old;
 end if;
 return new;
end; $$;
create trigger credential_document_correction_name_guard before insert or update on app.credential_document_correction_names for each row execute function app.dpp_document_auxiliary_guard();
create trigger credential_document_correction_guard before insert or update on app.credential_document_corrections for each row execute function app.dpp_document_auxiliary_guard();
create trigger credential_document_operator_binding_guard before insert or update on app.credential_document_operator_bindings for each row execute function app.dpp_document_auxiliary_guard();
create trigger credential_document_operator_case_guard before insert or update on app.credential_document_operator_cases for each row execute function app.dpp_document_auxiliary_guard();
create trigger credential_document_media_purge_guard before delete on app.credential_document_media_usage for each row execute function app.dpp_document_auxiliary_guard();
revoke all on function app.dpp_document_auxiliary_guard() from public,anon,authenticated,service_role;

alter table app.credential_document_snapshots add constraint credential_document_name_unicode_trim_check check(student_name_snapshot=btrim(student_name_snapshot,U&'\0009\000A\000B\000C\000D\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000'));
alter table app.credential_document_correction_names add constraint credential_document_proposed_name_unicode_trim_check check(proposed_name=btrim(proposed_name,U&'\0009\000A\000B\000C\000D\0020\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000'));
create function app.dpp_document_job_guard() returns trigger language plpgsql set search_path=pg_catalog,app as $$
declare v_owner uuid; v_r app.credential_document_revisions%rowtype;
begin
 select c.user_id into v_owner from app.credentials c join app.credential_document_revisions r on r.credential_id=c.id where r.id=new.revision_id;
 perform app.dpp_lock_subjects(array[v_owner]);
 select * into v_r from app.credential_document_revisions where id=new.revision_id for update;
 if tg_op='UPDATE' and new.revision_id<>old.revision_id then raise exception 'document_job_identity_pinned'; end if;
 if new.state not in ('cancelled','failed') and (not app.dpp_subject_active(v_owner) or v_r.stopped_at is not null or exists(select from app.credential_document_barriers where revision_id=new.revision_id)) then raise exception 'document_job_stopped'; end if;
 if new.state='ready' and v_r.state<>'ready' then raise exception 'document_job_requires_ready_revision'; end if;
 return new;
end; $$;
create trigger credential_document_job_guard before insert or update on app.credential_document_render_jobs for each row execute function app.dpp_document_job_guard();
revoke all on function app.dpp_document_job_guard() from public,anon,authenticated,service_role;

create function app.dpp_pc_user_fact_guard() returns trigger language plpgsql set search_path=pg_catalog,app as $$
declare v_subject uuid; v_actor uuid;
begin
 if tg_table_name in ('pro_commands','connect_commands') then
  v_subject:=new.actor_id;
 else v_subject:=new.user_id; end if;
 perform app.dpp_lock_subjects(array[v_subject]);
 if not app.dpp_subject_active(v_subject) then raise exception 'dpp_user_fact_inactive'; end if;
 if tg_table_name in ('pro_presentations','pro_choice_events','pro_terms_acceptances') then
  select actor_id into v_actor from app.pro_commands where id=new.command_id;
  if v_actor is distinct from v_subject then raise exception 'pro_command_actor_mismatch'; end if;
 elsif tg_table_name='connect_link_commands' then
  select actor_id into v_actor from app.connect_commands where id=new.command_id;
  if v_actor is distinct from v_subject then raise exception 'connect_command_actor_mismatch'; end if;
 end if;
 return new;
end; $$;
create trigger pro_commands_subject_guard before insert on app.pro_commands for each row execute function app.dpp_pc_user_fact_guard();
create trigger connect_commands_subject_guard before insert on app.connect_commands for each row execute function app.dpp_pc_user_fact_guard();
create trigger pro_presentations_subject_guard before insert on app.pro_presentations for each row execute function app.dpp_pc_user_fact_guard();
create trigger pro_choices_subject_guard before insert on app.pro_choice_events for each row execute function app.dpp_pc_user_fact_guard();
create trigger pro_terms_subject_guard before insert on app.pro_terms_acceptances for each row execute function app.dpp_pc_user_fact_guard();
create trigger pro_applications_subject_guard before insert on app.pro_applications for each row execute function app.dpp_pc_user_fact_guard();
create trigger connect_links_subject_guard before insert on app.connect_link_commands for each row execute function app.dpp_pc_user_fact_guard();
revoke all on function app.dpp_pc_user_fact_guard() from public,anon,authenticated,service_role;

create table app.pro_review_admissions (
 id uuid primary key default gen_random_uuid(), reviewer_id uuid not null references app.auth_subjects(user_id),
 subject_id uuid not null references app.auth_subjects(user_id), authority_event_id uuid not null references app.pro_review_authority_events(id),
 application_id uuid, projection_kind text not null check(projection_kind in ('application_summary','application_detail','status_summary')),
 admitted_at timestamptz not null default statement_timestamp(),
 foreign key(application_id,subject_id) references app.pro_applications(id,user_id), check(reviewer_id<>subject_id)
);
create table app.connect_operator_admissions (
 id uuid primary key default gen_random_uuid(), operator_id uuid not null references app.auth_subjects(user_id),
 binding_id uuid not null references app.connect_account_bindings(id), authority_event_id uuid not null references app.connect_authority_events(id),
 projection_kind text not null check(projection_kind in ('binding_summary','dormancy_review','closure_case')),
 admitted_at timestamptz not null default statement_timestamp()
);
create function app.dpp_pc_read_admission_guard() returns trigger language plpgsql set search_path=pg_catalog,app as $$
declare v_actor uuid; v_subject uuid; v_authority uuid;
begin
 if tg_table_name='pro_review_admissions' then v_actor:=new.reviewer_id; v_subject:=new.subject_id;
 else v_actor:=new.operator_id; select user_id into v_subject from app.connect_account_bindings where id=new.binding_id; end if;
 perform app.dpp_lock_subjects(array[v_actor,v_subject]);
 if not app.dpp_subject_active(v_actor) or not exists(select from app.auth_subjects where user_id=v_actor and role::text='admin') then raise exception 'pc_read_authority_required'; end if;
 if tg_table_name='pro_review_admissions' then
  select e.id into v_authority from app.pro_review_authority_events e where e.recipient_id=v_actor and e.action='grant' and not exists(select from app.pro_review_authority_events n where n.previous_event_id=e.id);
  if app.dpp_pro_has_teacher_conflict(v_actor,v_subject) then raise exception 'pro_reviewer_conflict'; end if;
 else
  select e.id into v_authority from app.connect_authority_events e where e.recipient_id=v_actor and e.action='grant' and not exists(select from app.connect_authority_events n where n.previous_event_id=e.id);
 end if;
 if v_authority is distinct from new.authority_event_id then raise exception 'pc_read_authority_required'; end if;
 return new;
end; $$;
create trigger pro_review_admission_guard before insert on app.pro_review_admissions for each row execute function app.dpp_pc_read_admission_guard();
create trigger connect_operator_admission_guard before insert on app.connect_operator_admissions for each row execute function app.dpp_pc_read_admission_guard();
create trigger pro_review_admissions_immutable before update or delete on app.pro_review_admissions for each row execute function app.dpp_pc_immutable();
create trigger connect_operator_admissions_immutable before update or delete on app.connect_operator_admissions for each row execute function app.dpp_pc_immutable();
alter table app.pro_review_admissions enable row level security;
alter table app.connect_operator_admissions enable row level security;
revoke all on app.pro_review_admissions,app.connect_operator_admissions from public,anon,authenticated,service_role;
revoke all on function app.dpp_pc_read_admission_guard() from public,anon,authenticated,service_role;
create index pro_review_admissions_reviewer_idx on app.pro_review_admissions(reviewer_id);
create index pro_review_admissions_subject_idx on app.pro_review_admissions(subject_id);
create index pro_review_admissions_authority_idx on app.pro_review_admissions(authority_event_id);
create index pro_review_admissions_application_idx on app.pro_review_admissions(application_id);
create index connect_operator_admissions_actor_idx on app.connect_operator_admissions(operator_id);
create index connect_operator_admissions_binding_idx on app.connect_operator_admissions(binding_id);
create index connect_operator_admissions_authority_idx on app.connect_operator_admissions(authority_event_id);

create function app.dpp_document_ack_media_deleted(p_media uuid) returns void language plpgsql set search_path=pg_catalog,app as $$
declare v_job app.credential_document_media_purge_jobs%rowtype; v_owner uuid;
begin
 select * into v_job from app.credential_document_media_purge_jobs where media_id=p_media;
 if not found then return; end if;
 select c.user_id into v_owner from app.credentials c join app.credential_document_revisions r on r.credential_id=c.id where r.id=v_job.revision_id;
 perform app.dpp_lock_subjects(array[v_owner]);
 perform 1 from app.credential_document_revisions where id=v_job.revision_id for update;
 select * into v_job from app.credential_document_media_purge_jobs where media_id=p_media for update;
 if not found then return; end if;
 if not exists(select from app.credential_document_barriers where revision_id=v_job.revision_id) then raise exception 'document_purge_barrier_required'; end if;
 update app.credential_document_media_purge_jobs set state='media_owner_confirmed' where media_id=p_media;
 delete from app.credential_document_media_usage where media_id=p_media;
 delete from app.credential_document_media_purge_jobs where media_id=p_media;
 insert into app.credential_document_events(revision_id,event_kind,structure_code) values(v_job.revision_id,'personal_data_purged','media_reference_purged');
end; $$;
create function app.dpp_document_media_purge_job_guard() returns trigger language plpgsql set search_path=pg_catalog,app as $$
begin
 if tg_op='DELETE' then
  if old.state<>'media_owner_confirmed' or exists(select from app.credential_document_media_usage where media_id=old.media_id) then raise exception 'document_media_owner_purge_required'; end if;
  return old;
 end if;
 if not exists(select from app.credential_document_barriers b where b.revision_id=new.revision_id and b.personal_purge_deadline=new.due_at) then raise exception 'document_purge_barrier_required'; end if;
 if tg_op='UPDATE' and ((new.media_id,new.revision_id,new.due_at,new.requested_at) is distinct from (old.media_id,old.revision_id,old.due_at,old.requested_at) or old.state='media_owner_confirmed' or new.state<>'media_owner_confirmed') then raise exception 'document_purge_identity_pinned'; end if;
 return new;
end; $$;
create trigger credential_document_media_purge_job_guard before insert or update or delete on app.credential_document_media_purge_jobs for each row execute function app.dpp_document_media_purge_job_guard();
revoke all on function app.dpp_document_ack_media_deleted(uuid),app.dpp_document_media_purge_job_guard() from public,anon,authenticated,service_role;

create function app.dpp_pro_has_teacher_conflict(p_reviewer uuid,p_subject uuid)
returns boolean language plpgsql stable set search_path=pg_catalog,app as $$
declare conflict boolean;begin
 select p_reviewer=p_subject
 or exists(select 1 from app.course_enrollments e join app.courses c on c.id=e.course_id
           where e.user_id=p_subject and e.enrollment_origin::text<>'reach_only' and c.teacher_id=p_reviewer)
 or exists(select 1 from app.assessment_attempts a join app.assessment_versions v on v.id=a.version_id
           join app.assessments x on x.id=v.assessment_id join app.course_families f on f.id=x.course_family_id
           where a.user_id=p_subject and x.scope::text='family' and f.teacher_id=p_reviewer)
 or exists(select 1 from app.credentials c join app.course_families f on f.id=c.course_family_id
           where c.user_id=p_subject and f.teacher_id=p_reviewer)
 or exists(select 1 from app.dpp_pass_bindings b join app.dpp_requirement_pins p on p.id=b.pin_id
           where p.subject_id=p_subject and b.examiner_subject_id=p_reviewer)
 or exists(select 1 from app.assessment_attempts a join app.assessment_review_submissions s on s.original_version_id=a.version_id
           join app.assessment_versions v on v.id=a.version_id join app.assessments x on x.id=v.assessment_id
           where a.user_id=p_subject and x.scope::text='family' and s.snapshot->>'teacher_id'=p_reviewer::text)
 or exists(select 1 from app.pro_review_conflict_sources s join app.pro_review_decisions d on d.id=s.decision_id
           where d.user_id=p_subject and s.teacher_id=p_reviewer) into conflict;
 if conflict then return true;end if;
 if exists(select 1 from app.enrollment_repair_identities h
           left join app.course_enrollments e on e.id=h.enrollment_id
           where h.user_id=p_subject and e.id is null) then
  raise exception 'pro_conflict_source_unknown';
 end if;
 return false;
end $$;
revoke all on function app.dpp_pro_has_teacher_conflict(uuid,uuid) from public,anon,authenticated,service_role;
