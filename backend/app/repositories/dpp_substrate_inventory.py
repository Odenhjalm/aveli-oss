
DPP_SUBSTRATE_DEPENDENCIES = ({'surface': 'app.connect_account_bindings',
  'query': 'select count(*) from app.connect_account_bindings where %s::uuid in (user_id)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_account_decisions',
  'query': 'select count(*) from app.connect_account_decisions x join app.connect_account_bindings b on '
           'b.id=x.binding_id where %s::uuid in (x.operator_id,b.user_id)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_account_events',
  'query': 'select count(*) from app.connect_account_events x join app.connect_account_bindings b on '
           'b.provider_account_id=x.provider_account_id and b.mode=x.mode where b.user_id=%s',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_authority_events',
  'query': 'select count(*) from app.connect_authority_events where %s::uuid in (recipient_id,registered_by)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_closure_cases',
  'query': 'select count(*) from app.connect_closure_cases x join app.connect_account_bindings b on '
           'b.id=x.binding_id where b.user_id=%s',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_closure_causes',
  'query': 'select count(*) from app.connect_closure_causes x join app.connect_closure_cases c on '
           'c.id=x.case_id join app.connect_account_bindings b on b.id=c.binding_id where b.user_id=%s',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_commands',
  'query': 'select count(*) from app.connect_commands where %s::uuid in (actor_id)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_consumer_positions',
  'query': 'with target as (select %s::uuid as uid) select count(*) from app.connect_consumer_positions x '
           "where (x.source='pro_choice' and exists(select from app.pro_choice_events e,target where "
           "e.id::text=x.event_ref and e.user_id=target.uid)) or (x.source='pro_status' and exists(select "
           'from app.pro_status_events e,target where e.id::text=x.event_ref and e.user_id=target.uid)) or '
           "(x.source='credential_issued' and exists(select from app.credential_events e join "
           'app.credentials c on c.id=e.credential_id,target where e.id::text=x.event_ref and '
           "c.user_id=target.uid)) or (x.source='account_event' and exists(select from "
           'app.connect_account_events e join app.connect_account_bindings b on '
           'b.provider_account_id=e.provider_account_id and b.mode=e.mode,target where '
           'e.event_id=x.event_ref and b.user_id=target.uid))',
  'classification': 'DPP_TECHNICAL_REFERENCE',
  'retention_mode': 'owner_controlled_checkpoint_or_outbox',
  'note': 'No account-deletion blocker. Technical references contain no name/PDF/answer/provider body. '
          'Document jobs cancelled immediately on stop.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_creation_attempts',
  'query': 'select count(*) from app.connect_creation_attempts x join app.connect_creations c on '
           'c.id=x.creation_id where c.user_id=%s',
  'classification': 'DPP_CONDITIONAL_HARD_DELETE_SAFE',
  'retention_mode': 'bound_policy_and_ADA_dependency_proof_required',
  'note': 'No account-deletion blocker. Referenced/status-affecting proof retained; only dependency-proven '
          'disposable rows may be deleted by later policy-owned worker. No guessed period.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_creations',
  'query': 'select count(*) from app.connect_creations where %s::uuid in (user_id)',
  'classification': 'DPP_CONDITIONAL_HARD_DELETE_SAFE',
  'retention_mode': 'bound_policy_and_ADA_dependency_proof_required',
  'note': 'No account-deletion blocker. Referenced/status-affecting proof retained; only dependency-proven '
          'disposable rows may be deleted by later policy-owned worker. No guessed period.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_decision_causes',
  'query': 'select count(*) from app.connect_decision_causes x join app.connect_account_decisions d on '
           'd.id=x.decision_id join app.connect_account_bindings b on b.id=d.binding_id where b.user_id=%s',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_dormancy_events',
  'query': 'select count(*) from app.connect_dormancy_events x join app.connect_account_bindings b on '
           'b.id=x.binding_id where b.user_id=%s',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_last_activity',
  'query': 'select count(*) from app.connect_last_activity where %s::uuid in (user_id)',
  'classification': 'DPP_HARD_DELETE_SAFE',
  'retention_mode': 'ADA_dependency_proof_then_delete_on_account_close',
  'note': 'Latest timestamp only; activity is never appended after deactivation. Preserved dormancy/review '
          'facts permit deletion after ADA §16 proof.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_link_commands',
  'query': 'select count(*) from app.connect_link_commands where %s::uuid in (user_id)',
  'classification': 'DPP_CONDITIONAL_HARD_DELETE_SAFE',
  'retention_mode': 'bound_policy_and_ADA_dependency_proof_required',
  'note': 'No account-deletion blocker. Referenced/status-affecting proof retained; only dependency-proven '
          'disposable rows may be deleted by later policy-owned worker. No guessed period.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_operator_admissions',
  'query': 'select count(*) from app.connect_operator_admissions x join app.connect_account_bindings b on '
           'b.id=x.binding_id where %s::uuid in (x.operator_id,b.user_id)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_readiness_current',
  'query': 'select count(*) from app.connect_readiness_current x join app.connect_account_bindings b on '
           'b.id=x.binding_id where b.user_id=%s',
  'classification': 'DPP_TECHNICAL_REFERENCE',
  'retention_mode': 'owner_controlled_checkpoint_or_outbox',
  'note': 'No account-deletion blocker. Technical references contain no name/PDF/answer/provider body. '
          'Document jobs cancelled immediately on stop.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_readiness_observations',
  'query': 'select count(*) from app.connect_readiness_observations x join app.connect_account_bindings b on '
           'b.id=x.binding_id where b.user_id=%s',
  'classification': 'DPP_CONDITIONAL_HARD_DELETE_SAFE',
  'retention_mode': 'bound_policy_and_ADA_dependency_proof_required',
  'note': 'No account-deletion blocker. Referenced/status-affecting proof retained; only dependency-proven '
          'disposable rows may be deleted by later policy-owned worker. No guessed period.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_reviews',
  'query': 'select count(*) from app.connect_reviews x join app.connect_account_bindings b on '
           'b.id=x.binding_id where %s::uuid in (x.operator_id,b.user_id)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.connect_tax_observations',
  'query': 'select count(*) from app.connect_tax_observations x join app.connect_account_bindings b on '
           'b.id=x.binding_id where b.user_id=%s',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.credential_document_barriers',
  'query': 'select count(*) from app.credential_document_barriers x join app.credential_document_revisions r '
           'on r.id=x.revision_id join app.credentials c on c.id=r.credential_id where c.user_id=%s',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; only pseudonymized structural evidence retained. Personal '
          'snapshots/files are separately purgeable; no practice 12-month policy reused.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.credential_document_correction_names',
  'query': 'select count(*) from app.credential_document_correction_names x join '
           'app.credential_document_corrections c on c.id=x.correction_id where c.requester_id=%s',
  'classification': 'DPP_HARD_DELETE_SAFE',
  'retention_mode': 'immediate_access_stop_purge_within_24_hours',
  'note': 'Names/place, personal PDF hash/ref removed after stop. Correction name expires on decision or '
          'after 30 days. Media usage retained only until canonical media owner confirms deletion; queued '
          'purge is not proof of removed bytes.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.credential_document_corrections',
  'query': 'select count(*) from app.credential_document_corrections where %s::uuid in '
           '(requester_id,decided_by)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; only pseudonymized structural evidence retained. Personal '
          'snapshots/files are separately purgeable; no practice 12-month policy reused.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.credential_document_events',
  'query': 'select count(*) from app.credential_document_events x left join '
           'app.credential_document_revisions r on r.id=x.revision_id left join app.credentials c on '
           'c.id=r.credential_id left join app.credential_document_corrections q on q.id=x.correction_id '
           'where %s::uuid in (x.actor_id,c.user_id,q.requester_id)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; only pseudonymized structural evidence retained. Personal '
          'snapshots/files are separately purgeable; no practice 12-month policy reused.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.credential_document_media_purge_jobs',
  'query': 'select count(*) from app.credential_document_media_purge_jobs x join '
           'app.credential_document_revisions r on r.id=x.revision_id join app.credentials c on '
           'c.id=r.credential_id where c.user_id=%s',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; only pseudonymized structural evidence retained. Personal '
          'snapshots/files are separately purgeable; no practice 12-month policy reused.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.credential_document_media_usage',
  'query': 'select count(*) from app.credential_document_media_usage x join '
           'app.credential_document_revisions r on r.id=x.revision_id join app.credentials c on '
           'c.id=r.credential_id where c.user_id=%s',
  'classification': 'DPP_HARD_DELETE_SAFE',
  'retention_mode': 'immediate_access_stop_purge_within_24_hours',
  'note': 'Names/place, personal PDF hash/ref removed after stop. Correction name expires on decision or '
          'after 30 days. Media usage retained only until canonical media owner confirms deletion; queued '
          'purge is not proof of removed bytes.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.credential_document_operator_bindings',
  'query': 'select count(*) from app.credential_document_operator_bindings where %s::uuid in '
           '(user_id,registered_by)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; only pseudonymized structural evidence retained. Personal '
          'snapshots/files are separately purgeable; no practice 12-month policy reused.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.credential_document_operator_cases',
  'query': 'select count(*) from app.credential_document_operator_cases x join '
           'app.credential_document_operator_bindings b on b.id=x.binding_id join '
           'app.credential_document_corrections c on c.id=x.correction_id where %s::uuid in '
           '(b.user_id,c.requester_id)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; only pseudonymized structural evidence retained. Personal '
          'snapshots/files are separately purgeable; no practice 12-month policy reused.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.credential_document_render_jobs',
  'query': 'select count(*) from app.credential_document_render_jobs x join '
           'app.credential_document_revisions r on r.id=x.revision_id join app.credentials c on '
           'c.id=r.credential_id where c.user_id=%s',
  'classification': 'DPP_TECHNICAL_REFERENCE',
  'retention_mode': 'owner_controlled_checkpoint_or_outbox',
  'note': 'No account-deletion blocker. Technical references contain no name/PDF/answer/provider body. '
          'Document jobs cancelled immediately on stop.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.credential_document_revisions',
  'query': 'select count(*) from app.credential_document_revisions x join app.credentials c on '
           'c.id=x.credential_id where %s::uuid in (x.confirmed_by,c.user_id)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; only pseudonymized structural evidence retained. Personal '
          'snapshots/files are separately purgeable; no practice 12-month policy reused.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.credential_document_snapshots',
  'query': 'select count(*) from app.credential_document_snapshots x join app.credential_document_revisions '
           'r on r.id=x.revision_id join app.credentials c on c.id=r.credential_id where c.user_id=%s',
  'classification': 'DPP_HARD_DELETE_SAFE',
  'retention_mode': 'immediate_access_stop_purge_within_24_hours',
  'note': 'Names/place, personal PDF hash/ref removed after stop. Correction name expires on decision or '
          'after 30 days. Media usage retained only until canonical media owner confirms deletion; queued '
          'purge is not proof of removed bytes.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.credential_document_templates',
  'query': 'select count(distinct t.id) from app.credential_document_templates t join app.credentials c on '
           'c.course_family_id=t.course_family_id where c.user_id=%s',
  'classification': 'DPP_NONPERSONAL_AUTHORITY',
  'retention_mode': 'retain_global_versioned_authority',
  'note': 'Global immutable authority, counted only through association. Do not delete shared '
          'template/terms/activation snapshot when one account closes.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.dpp_body_purge_events',
  'query': 'with subject as(select %s::uuid sid) select count(*)::int from app.dpp_body_purge_events t cross '
           "join subject s where (t.category='contact' and t.target_ref=s.sid) or (t.category='A13' and "
           'exists(select 1 from app.dpp_response_events e where e.id=t.target_ref and '
           "e.recipient_subject_id=s.sid)) or (t.category='A12' and exists(select 1 from "
           'app.dpp_practice_reports r where r.id=t.target_ref and r.learner_subject_id=s.sid))',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': 'named_live_dependency',
  'note': 'Authoritative combined count: contact provider, A13 response recipient, A12 report owner; each '
          'event counted at most once. DOC has separate credential_document_events and does not use this '
          'table. No body values.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_booking_events',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_booking_events t '
           'cross join subject s where (t.actor_subject_id=s.sid) or (exists(select 1 from '
           'app.dpp_practice_bookings b where b.id=t.booking_id and s.sid in '
           '(b.provider_subject_id,b.recipient_subject_id)))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_booking_presentation_bodies',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from '
           'app.dpp_booking_presentation_bodies t cross join subject s where (exists(select 1 from '
           'app.dpp_practice_bookings b where b.id=t.booking_id and s.sid in '
           '(b.provider_subject_id,b.recipient_subject_id)))',
  'classification': 'DPP_PRIVATE_SEPARABLE_BODY',
  'retention_mode': 'policy_purge_preserve_header',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_booking_presentations',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_booking_presentations '
           't cross join subject s where (exists(select 1 from app.dpp_practice_bookings b where '
           'b.id=t.booking_id and s.sid in (b.provider_subject_id,b.recipient_subject_id))) or '
           '(exists(select 1 from app.dpp_practice_bookings b where b.id=t.booking_id and s.sid in '
           '(b.provider_subject_id,b.recipient_subject_id)))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_commands',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_commands t cross join '
           'subject s where (t.actor_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_contact_bodies',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_contact_bodies t '
           'cross join subject s where (exists(select 1 from app.dpp_contact_revisions x where '
           'x.id=t.revision_id and x.provider_subject_id=s.sid))',
  'classification': 'DPP_PRIVATE_SEPARABLE_BODY',
  'retention_mode': 'policy_purge_preserve_header',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_contact_heads',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_contact_heads t cross '
           'join subject s where (t.provider_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_contact_revisions',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_contact_revisions t '
           'cross join subject s where (t.provider_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_continuations',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_continuations t cross '
           'join subject s where (exists(select 1 from app.dpp_response_receipts r where r.id=t.receipt_id '
           'and r.actor_subject_id=s.sid) or exists(select 1 from app.dpp_reservations x where '
           'x.id=t.reservation_id and s.sid in (x.provider_subject_id,x.recipient_subject_id)) or '
           'exists(select 1 from app.dpp_practice_links l where l.id=t.link_id and '
           'l.provider_subject_id=s.sid))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_data_policies',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_data_policies t cross '
           'join subject s where (t.actor_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_draft_materials',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_draft_materials t '
           'cross join subject s where (exists(select 1 from app.dpp_requirement_drafts d where '
           'd.id=t.draft_id and d.authored_by_subject_id=s.sid))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_evidence_repairs',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_evidence_repairs t '
           'cross join subject s where (t.subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_family_requirement_heads',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from '
           'app.dpp_family_requirement_heads t cross join subject s where (exists(select 1 from '
           'app.course_families f where f.id=t.family_id and f.teacher_id=s.sid))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_issuance_bindings',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_issuance_bindings t '
           'cross join subject s where (exists(select 1 from app.credentials c where c.id=t.credential_id '
           'and c.user_id=s.sid))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_issuance_branch_evidence',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from '
           'app.dpp_issuance_branch_evidence t cross join subject s where (t.recipient_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_material_commands',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_material_commands t '
           'cross join subject s where (t.actor_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_material_registrations',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from '
           'app.dpp_material_registrations t cross join subject s where (t.registered_by_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_participant_time_claims',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from '
           'app.dpp_participant_time_claims t cross join subject s where (t.subject_id=s.sid) or '
           '(exists(select 1 from app.dpp_practice_bookings b where b.id=t.booking_id and s.sid in '
           '(b.provider_subject_id,b.recipient_subject_id)))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_pass_bindings',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_pass_bindings t cross '
           'join subject s where (t.examiner_subject_id=s.sid) or (t.operator_approved_by_subject_id=s.sid) '
           'or (t.qa_confirmed_by_subject_id=s.sid) or (t.title_approved_by_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_practice_bookings',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_practice_bookings t '
           'cross join subject s where (t.cancelled_by_subject_id=s.sid) or (t.provider_subject_id=s.sid) or '
           '(t.recipient_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_practice_links',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_practice_links t '
           'cross join subject s where (t.provider_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_practice_reports',
  'query': 'select count(*) from app.dpp_practice_reports where learner_subject_id=%s::uuid',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': 'named_live_dependency',
  'note': 'Stable booking/report identity, original anchor and pin retained only while explicit '
          'booking/idempotency/integrity dependency exists; no body access after closure.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_practice_sessions',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_practice_sessions t '
           'cross join subject s where (t.provider_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_practice_slots',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_practice_slots t '
           'cross join subject s where (exists(select 1 from app.dpp_session_revisions v join '
           'app.dpp_practice_sessions x on x.id=v.session_id where v.id=t.session_revision_id and '
           'x.provider_subject_id=s.sid))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_practice_warnings',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_practice_warnings t '
           'cross join subject s where (exists(select 1 from app.dpp_practice_bookings b where '
           'b.id=t.booking_id and s.sid in (b.provider_subject_id,b.recipient_subject_id))) or '
           '(exists(select 1 from app.dpp_practice_bookings b where b.id=t.booking_id and s.sid in '
           '(b.provider_subject_id,b.recipient_subject_id)))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_qualification_rounds',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_qualification_rounds '
           't cross join subject s where (t.subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_qualified_practice_evidence',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from '
           'app.dpp_qualified_practice_evidence t cross join subject s where (t.recipient_subject_id=s.sid) '
           'or (exists(select 1 from app.dpp_practice_bookings b where b.id=t.booking_id and s.sid in '
           '(b.provider_subject_id,b.recipient_subject_id)))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_quality_grant_events',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_quality_grant_events '
           't cross join subject s where (t.actor_subject_id=s.sid) or (t.recipient_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_recipient_admissions',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_recipient_admissions '
           't cross join subject s where (t.recipient_subject_id=s.sid) or (exists(select 1 from '
           'app.dpp_practice_bookings b where b.id=t.booking_id and s.sid in '
           '(b.provider_subject_id,b.recipient_subject_id)))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_recipient_qualifications',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from '
           'app.dpp_recipient_qualifications t cross join subject s where (t.teacher_subject_id=s.sid) or '
           '(exists(select 1 from app.dpp_recipient_admissions a join app.dpp_practice_bookings b on '
           'b.id=a.booking_id where a.id=t.admission_id and s.sid in '
           '(b.provider_subject_id,b.recipient_subject_id)))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_reflection_templates',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_reflection_templates '
           't cross join subject s where (exists(select 1 from app.course_families f where f.id=t.family_id '
           'and f.teacher_id=s.sid))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_account_cutoffs',
  'query': 'select count(*) from app.dpp_report_account_cutoffs where subject_id=%s::uuid',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': 'canonical_cutoff_guard',
  'note': 'Immutable first committed canonical closure cutoff prevents grant/report revival; review with '
          'dependent report/binding lifecycle.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_binding_revocations',
  'query': 'select count(*) from app.dpp_report_binding_revocations v join '
           'app.dpp_report_responsible_bindings b on b.id=v.binding_id where %s::uuid in '
           '(v.registrar_subject_id,b.subject_id,b.registrar_subject_id)',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': 'active_then_unexpired_a25_a26',
  'note': 'Minimal terminal binding evidence; no report text.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_case_closures',
  'query': 'with who as(select %s::uuid u) select count(*) from app.dpp_report_case_closures e join '
           'app.dpp_report_read_cases c on c.id=e.case_id join app.dpp_report_responsible_bindings b on '
           'b.id=c.binding_id,who where who.u '
           'in(e.actor_subject_id,c.registrar_subject_id,b.subject_id,b.registrar_subject_id) or '
           'exists(select 1 from app.dpp_report_case_targets t join app.dpp_practice_reports r on '
           'r.id=t.report_id where t.case_id=c.id and r.learner_subject_id=who.u)',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': 'active_then_unexpired_a25_a26',
  'note': 'Terminal case proof, never an independent indefinite retention purpose.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_case_targets',
  'query': 'select count(*) from app.dpp_report_case_targets t join app.dpp_practice_reports r on '
           'r.id=t.report_id join app.dpp_report_read_cases c on c.id=t.case_id join '
           'app.dpp_report_responsible_bindings b on b.id=c.binding_id where %s::uuid '
           'in(r.learner_subject_id,b.subject_id,c.registrar_subject_id,b.registrar_subject_id)',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': 'active_then_unexpired_a25_a26',
  'note': 'Exact already-saved revision and field IDs only; no private variant/value. Targets cannot be '
          'expanded after original transaction.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_erasure_orders',
  'query': 'select count(*) from app.dpp_report_erasure_orders e join app.dpp_practice_reports r on '
           'r.id=e.report_id where %s::uuid in (e.actor_subject_id,r.learner_subject_id)',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': 'named_live_dependency',
  'note': 'Minimal exact report/revision/field order; preserves deletion and no-resurrection barrier, no '
          'body.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_field_bodies',
  'query': 'select count(*) from app.dpp_report_field_bodies b join app.dpp_report_revisions v on '
           'v.id=b.revision_id join app.dpp_practice_reports r on r.id=v.report_id where '
           'r.learner_subject_id=%s::uuid',
  'classification': 'DPP_ERASE',
  'retention_mode': 'cutoff_plus_24h',
  'note': 'Private variant/field bodies; deny immediately at earliest expiry, accepted full/scoped erasure '
          'or owner closure. Actual operational purge within24h. No retained-content exception.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_grant_revocations',
  'query': 'with who as(select %s::uuid u) select count(*) from app.dpp_report_grant_revocations e join '
           'app.dpp_report_read_grants g on g.id=e.grant_id join app.dpp_report_responsible_bindings b on '
           'b.id=g.binding_id,who where who.u '
           'in(e.actor_subject_id,g.reviewer_subject_id,g.registrar_subject_id,b.subject_id) or '
           'exists(select 1 from app.dpp_report_grant_targets t join app.dpp_practice_reports r on '
           'r.id=t.report_id where t.grant_id=g.id and r.learner_subject_id=who.u)',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': '12_utc_months_from_actual_earliest_end',
  'note': 'Minimal signer/revoke record, no answer body.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_grant_targets',
  'query': 'select count(*) from app.dpp_report_grant_targets t join app.dpp_report_read_grants g on '
           'g.id=t.grant_id join app.dpp_report_responsible_bindings b on b.id=g.binding_id join '
           'app.dpp_practice_reports r on r.id=t.report_id where %s::uuid '
           'in(g.reviewer_subject_id,g.registrar_subject_id,r.learner_subject_id,b.subject_id,b.registrar_subject_id)',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': '12_utc_months_from_actual_earliest_end',
  'note': 'Subset of exact case targets; expire with grant evidence and cannot expand read authority.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_read_cases',
  'query': 'with who as(select %s::uuid u) select count(*) from app.dpp_report_read_cases c join '
           'app.dpp_report_responsible_bindings b on b.id=c.binding_id,who where who.u '
           'in(c.registrar_subject_id,b.subject_id,b.registrar_subject_id) or exists(select 1 from '
           'app.dpp_report_case_targets t join app.dpp_practice_reports r on r.id=t.report_id where '
           't.case_id=c.id and r.learner_subject_id=who.u)',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': 'active_then_unexpired_a25_a26',
  'note': 'Immutable finite scope and purpose. End at earliest explicit closure/binding loss/all original '
          'targets terminal; never extend privacy clocks.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_read_grants',
  'query': 'with who as(select %s::uuid u) select count(*) from app.dpp_report_read_grants g join '
           'app.dpp_report_responsible_bindings b on b.id=g.binding_id,who where who.u '
           'in(g.reviewer_subject_id,g.registrar_subject_id,b.subject_id,b.registrar_subject_id) or '
           'exists(select 1 from app.dpp_report_grant_targets t join app.dpp_practice_reports r on '
           'r.id=t.report_id where t.grant_id=g.id and r.learner_subject_id=who.u)',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': '12_utc_months_from_actual_earliest_end',
  'note': 'Min explicit end/revoke/case close/binding loss/closure of owner reviewer or Owner; no implicit '
          'renewal. Raw bodies are not part of grant evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_read_receipts',
  'query': 'select count(*) from app.dpp_report_read_receipts e join app.dpp_practice_reports r on '
           'r.id=e.report_id where %s::uuid in (e.actor_subject_id,r.learner_subject_id)',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': '12_utc_months_from_event',
  'note': 'Only opaque subjects, scope, receipt and policy; private variant, answer values, names and '
          'unkeyed hashes forbidden. Not a claim the person actually read the content.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_receipt_fields',
  'query': 'select count(*) from app.dpp_report_receipt_fields f join app.dpp_report_read_receipts e on '
           'e.id=f.receipt_id join app.dpp_practice_reports r on r.id=e.report_id where %s::uuid in '
           '(e.actor_subject_id,r.learner_subject_id)',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': '12_utc_months_from_event',
  'note': 'Exact authorized field identifiers retained only with their minimal parent receipt.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_responsible_bindings',
  'query': 'select count(*) from app.dpp_report_responsible_bindings where %s::uuid in '
           '(subject_id,registrar_subject_id)',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': 'active_then_unexpired_a25_a26',
  'note': 'Personal operational binding; closure makes it unusable. After end only named unexpired '
          'grant/read-proof references; review<=30d, erase/anonymize<=24h after last dependency.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_restore_suppressions',
  'query': 'select count(*) from app.dpp_report_restore_suppressions s join app.dpp_practice_reports r on '
           'r.id=s.report_id where r.learner_subject_id=%s::uuid',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': '90_days_after_operational_purge_with_prerequisites',
  'note': 'Exact scope marker; removal additionally requires proven <=35day backup horizon and no restore '
          'dependency. If blocked daily-reviewed bounded incident; no body retention/read permission.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_revision_bodies',
  'query': 'select count(*) from app.dpp_report_revision_bodies b join app.dpp_report_revisions v on '
           'v.id=b.revision_id join app.dpp_practice_reports r on r.id=v.report_id where '
           'r.learner_subject_id=%s::uuid',
  'classification': 'DPP_ERASE',
  'retention_mode': 'cutoff_plus_24h',
  'note': 'Private variant/field bodies; deny immediately at earliest expiry, accepted full/scoped erasure '
          'or owner closure. Actual operational purge within24h. No retained-content exception.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_revisions',
  'query': 'select count(*) from app.dpp_report_revisions where writer_subject_id=%s::uuid',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': 'named_live_dependency',
  'note': 'Bodyless revision/command identity; no private variant or answer hash. Do not cascade '
          'qualification or repeat a command after closure.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_report_skeleton_dependencies',
  'query': 'select count(*) from app.dpp_report_skeleton_dependencies d join app.dpp_practice_reports r on '
           'r.id=d.report_id where r.learner_subject_id=%s::uuid',
  'classification': 'DPP_RETAIN_TOMBSTONE',
  'retention_mode': 'named_live_dependency_review_30d',
  'note': 'Named current FK/softref/guard/idempotency dependency with owner and <=30day review; release '
          'triggers cleanup<=24h. Future usefulness is not dependency.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_requirement_drafts',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_requirement_drafts t '
           'cross join subject s where (t.authored_by_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_requirement_materials',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_requirement_materials '
           't cross join subject s where (exists(select 1 from app.dpp_requirement_versions v where '
           'v.id=t.version_id and v.published_by_subject_id=s.sid))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_requirement_pins',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_requirement_pins t '
           'cross join subject s where (t.subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_requirement_versions',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_requirement_versions '
           't cross join subject s where (t.published_by_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_reservation_events',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_reservation_events t '
           'cross join subject s where (exists(select 1 from app.dpp_reservations x where '
           'x.id=t.reservation_id and s.sid in (x.provider_subject_id,x.recipient_subject_id)))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_reservations',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_reservations t cross '
           'join subject s where (t.provider_subject_id=s.sid) or (t.recipient_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_response_events',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_response_events t '
           'cross join subject s where (t.recipient_subject_id=s.sid) or (exists(select 1 from '
           'app.dpp_practice_bookings b where b.id=t.booking_id and s.sid in '
           '(b.provider_subject_id,b.recipient_subject_id)))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_response_note_bodies',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_response_note_bodies '
           't cross join subject s where (exists(select 1 from app.dpp_response_note_revisions r where '
           'r.id=t.revision_id and r.author_subject_id=s.sid))',
  'classification': 'DPP_PRIVATE_SEPARABLE_BODY',
  'retention_mode': 'policy_purge_preserve_header',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_response_note_revisions',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from '
           'app.dpp_response_note_revisions t cross join subject s where (t.author_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_response_processing_events',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from '
           'app.dpp_response_processing_events t cross join subject s where (exists(select 1 from '
           'app.dpp_response_receipts r join app.dpp_practice_bookings b on b.id=r.booking_id where '
           'r.id=t.receipt_id and s.sid in (b.provider_subject_id,b.recipient_subject_id)))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_response_receipts',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_response_receipts t '
           'cross join subject s where (t.actor_subject_id=s.sid) or (exists(select 1 from '
           'app.dpp_practice_bookings b where b.id=t.booking_id and s.sid in '
           '(b.provider_subject_id,b.recipient_subject_id)))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_session_revisions',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_session_revisions t '
           'cross join subject s where (exists(select 1 from app.dpp_practice_sessions x where '
           'x.id=t.session_id and x.provider_subject_id=s.sid))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_subject_round_heads',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_subject_round_heads t '
           'cross join subject s where (t.subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_subtest_admission_sources',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from '
           'app.dpp_subtest_admission_sources t cross join subject s where (exists(select 1 from '
           'app.dpp_qualification_rounds r where r.id=t.round_id and r.subject_id=s.sid))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_subtest_admissions',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_subtest_admissions t '
           'cross join subject s where (exists(select 1 from app.dpp_qualification_rounds r where '
           'r.id=t.round_id and r.subject_id=s.sid))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_warning_actions',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from app.dpp_warning_actions t '
           'cross join subject s where (t.actor_subject_id=s.sid)',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; independent body removal never cascades to booking, qualification or issuance '
          'evidence.',
  'blocking_when_present': False},
 {'surface': 'app.pro_activation_attempts',
  'query': 'select count(*) from app.pro_activation_attempts where %s::uuid in (user_id)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.pro_activation_attempts_log',
  'query': 'select count(*) from app.pro_activation_attempts_log where %s::uuid in (user_id)',
  'classification': 'DPP_CONDITIONAL_HARD_DELETE_SAFE',
  'retention_mode': 'bound_policy_and_ADA_dependency_proof_required',
  'note': 'No account-deletion blocker. Referenced/status-affecting proof retained; only dependency-proven '
          'disposable rows may be deleted by later policy-owned worker. No guessed period.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.pro_activation_snapshots',
  'query': 'select count(distinct s.id) from app.pro_activation_snapshots s join app.pro_activation_attempts '
           'a on a.activation_id=s.id where a.user_id=%s',
  'classification': 'DPP_NONPERSONAL_AUTHORITY',
  'retention_mode': 'retain_global_versioned_authority',
  'note': 'Global immutable authority, counted only through association. Do not delete shared '
          'template/terms/activation snapshot when one account closes.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.pro_applications',
  'query': 'select count(*) from app.pro_applications where %s::uuid in (user_id)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.pro_choice_events',
  'query': 'select count(*) from app.pro_choice_events where %s::uuid in (user_id)',
  'classification': 'DPP_CONDITIONAL_HARD_DELETE_SAFE',
  'retention_mode': 'bound_policy_and_ADA_dependency_proof_required',
  'note': 'No account-deletion blocker. Referenced/status-affecting proof retained; only dependency-proven '
          'disposable rows may be deleted by later policy-owned worker. No guessed period.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.pro_commands',
  'query': 'select count(*) from app.pro_commands where %s::uuid in (actor_id)',
  'classification': 'DPP_CONDITIONAL_HARD_DELETE_SAFE',
  'retention_mode': 'bound_policy_and_ADA_dependency_proof_required',
  'note': 'No account-deletion blocker. Referenced/status-affecting proof retained; only dependency-proven '
          'disposable rows may be deleted by later policy-owned worker. No guessed period.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.pro_consumer_positions',
  'query': 'select count(*) from app.pro_consumer_positions x join app.credentials c on c.id=x.credential_id '
           'where c.user_id=%s',
  'classification': 'DPP_TECHNICAL_REFERENCE',
  'retention_mode': 'owner_controlled_checkpoint_or_outbox',
  'note': 'No account-deletion blocker. Technical references contain no name/PDF/answer/provider body. '
          'Document jobs cancelled immediately on stop.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.pro_family_rights',
  'query': 'select count(*) from app.pro_family_rights where %s::uuid in (user_id)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.pro_presentations',
  'query': 'select count(*) from app.pro_presentations where %s::uuid in (user_id)',
  'classification': 'DPP_CONDITIONAL_HARD_DELETE_SAFE',
  'retention_mode': 'bound_policy_and_ADA_dependency_proof_required',
  'note': 'No account-deletion blocker. Referenced/status-affecting proof retained; only dependency-proven '
          'disposable rows may be deleted by later policy-owned worker. No guessed period.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.pro_review_admissions',
  'query': 'select count(*) from app.pro_review_admissions where %s::uuid in (reviewer_id,subject_id)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.pro_review_authority_events',
  'query': 'select count(*) from app.pro_review_authority_events where %s::uuid in '
           '(recipient_id,registered_by)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.pro_review_conflict_sources',
  'query': 'select count(*) from app.pro_review_conflict_sources x join app.pro_review_decisions d on '
           'd.id=x.decision_id where %s::uuid in (x.teacher_id,d.user_id,d.reviewer_id)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.pro_review_decisions',
  'query': 'select count(*) from app.pro_review_decisions where %s::uuid in (user_id,reviewer_id)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.pro_status_events',
  'query': 'select count(*) from app.pro_status_events where %s::uuid in (user_id)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.pro_terms_acceptances',
  'query': 'select count(*) from app.pro_terms_acceptances where %s::uuid in (user_id)',
  'classification': 'DPP_RETAIN',
  'retention_mode': 'tombstoned_subject_reference',
  'note': 'No account-deletion blocker; retain minimal evidence. Numeric Pro/Connect retention remains a '
          'separately bound policy input, not an inferred duration.',
  'blocks_account_deletion': False,
  'blocking_when_present': False},
 {'surface': 'app.pro_terms_versions',
  'query': 'select count(distinct v.id) from app.pro_terms_versions v join app.pro_terms_acceptances a on '
           'a.terms_id=v.id where a.user_id=%s',
  'classification': 'DPP_NONPERSONAL_AUTHORITY',
  'retention_mode': 'retain_global_versioned_authority',
  'note': 'Global immutable authority, counted only through association. Do not delete shared '
          'template/terms/activation snapshot when one account closes.',
  'blocks_account_deletion': False,
  'blocking_when_present': False})

# Slot 0201 (DPP-PRACTICE-TEACHER-THRESHOLD-AMENDMENT-v1). Kept apart from the list above,
# which the slot 0189 proof replays against a database that ends at 0189.
PRACTICE_THRESHOLD_DEPENDENCIES = [
 {'surface': 'app.dpp_practice_teacher_approvals',
  'query': 'with subject as (select %s::uuid as sid) select count(*)::int from '
           'app.dpp_practice_teacher_approvals t cross join subject s where (t.teacher_subject_id=s.sid or '
           'exists(select 1 from app.dpp_requirement_pins p where p.id=t.pin_id and p.subject_id=s.sid))',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Count only; the family teacher\'s approval is issuance provenance and survives through the '
          'subject tombstone (slot 0201).',
  'blocking_when_present': False},
]

PRACTICE_TERMS_ERASURE_DEPENDENCIES = [
 {'surface': 'app.dpp_commands',
  'query': "select count(*) from app.dpp_commands where actor_subject_id=%s "
           "and not (domain='practice' and operation='booking_accept')",
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Retain non-receipt commands. Practice booking_accept has its own erasure disposition.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_commands.practice_terms_receipts',
  'query': "select count(*) from app.dpp_commands where actor_subject_id=%s "
           "and domain='practice' and operation='booking_accept'",
  'classification': 'HARD_DELETE_SAFE',
  'retention_mode': 'erase_with_committed_account_tombstone',
  'note': 'Exact receipt rows are deleted atomically by the admitted closure trigger; no anonymous receipt surrogate.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_practice_terms_erasures',
  'query': 'select count(*) from app.dpp_practice_terms_erasures where receipt_owner_user_id=%s',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'canonical_account_erasure_and_restore_evidence',
  'note': 'Account anchor and closure time only. No receipt, booking, terms version or acceptance time; prevents restored receipts.',
  'blocking_when_present': False},
]


SELLER_LISTING_LIFECYCLE_DEPENDENCIES = [
 {'surface': 'app.dpp_commands',
  'query': "select count(*) from app.dpp_commands where actor_subject_id=%s "
           "and not (domain='practice' and operation='booking_accept') "
           "and domain<>'marketplace_listing'",
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'retain_with_subject_tombstone',
  'note': 'Unrelated command evidence retains its existing authority; practice and listing receipts have exact separate dispositions.',
  'blocking_when_present': False},
 {'surface': 'app.dpp_commands.marketplace_listing_receipts',
  'query': "select count(*) from app.dpp_commands where actor_subject_id=%s and domain='marketplace_listing'",
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'listing_replay_identity_until_closure_plus_30_days_or_specific_hold',
  'note': 'Text-free active-account retry protection; closed accounts cannot replay or export. Only the native listing path erases eligible receipts.',
  'blocking_when_present': False},
 {'surface': 'app.marketplace_listing_choices',
  'query': 'select count(*) from app.marketplace_listing_choices where seller_user_id=%s',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'listing_content_30_days_from_first_supersession_or_earlier_closure_except_exact_hold',
  'note': 'Closure immediately prevents public/private access. A specific preservation decision alone postpones the exact due content erasure.',
  'blocking_when_present': False},
 {'surface': 'app.marketplace_listing_lifecycle_state',
  'query': 'select count(*) from app.marketplace_listing_lifecycle_state where seller_user_id=%s',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'canonical_closure_restore_anchor_and_monotonic_sequence',
  'note': 'No choice or notice copy. Canonical closure remains after lawful compaction to prevent restored publication.',
  'blocking_when_present': False},
 {'surface': 'app.marketplace_listing_lifecycle_facts',
  'query': 'select count(*) from app.marketplace_listing_lifecycle_facts where seller_user_id=%s',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'exact_deadline_and_purge_suppression_until_closed_account_compaction',
  'note': 'Text-free exact revision markers preserve original deadlines around held holes and prevent erased content replay/restore.',
  'blocking_when_present': False},
 {'surface': 'app.marketplace_listing_legal_holds',
  'query': 'select count(*) from app.marketplace_listing_legal_holds where seller_user_id=%s',
  'classification': 'DPP_RETAINED_SUBSTRATE_OR_PROVENANCE',
  'retention_mode': 'specific_documented_preservation_until_release_and_exact_evidence_purge',
  'note': 'A review deadline is not implicit release. Operational reference/digest records are removed with eligible exact evidence; original decisions retain separate custody.',
  'blocking_when_present': False},
]
