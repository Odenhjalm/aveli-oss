from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from functools import wraps
from typing import Any
from uuid import UUID

from psycopg import errors
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..config import settings
from ..db import pool
from . import membership_support, storage_objects
from .dpp_substrate_inventory import (
    DPP_SUBSTRATE_DEPENDENCIES,
    PRACTICE_THRESHOLD_DEPENDENCIES,
    PRACTICE_TERMS_ERASURE_DEPENDENCIES,
    SELLER_LISTING_LIFECYCLE_DEPENDENCIES,
)


@dataclass(frozen=True)
class _CountSpec:
    surface: str
    classification: str
    query: str
    blocking_when_present: bool = False
    note: str | None = None


_DIPLOMA_RETENTION_QUERIES: dict[str, str] = {
    "app.assessment_attempt_protocol_control": (
        'select count(*) from app.assessment_attempt_protocol_control where activated_by=%s'
    ),
    "app.assessment_diploma_attempt_states": (
        'select count(*) from app.assessment_diploma_attempt_states where user_id=%s'
    ),
    "app.assessment_attempt_closures": (
        'select count(*) from app.assessment_attempt_closures x join app.assessment_attempts a on a.id=x.attempt_id '
        'where a.user_id=%s or x.actor_user_id=%s'
    ),
    "app.assessment_attempt_commands": "select count(*) from app.assessment_attempt_commands where user_id=%s",
    "app.assessment_conduct_acceptances": (
        'select count(*) from app.assessment_conduct_acceptances x join app.assessment_attempts a on a.id=x.attempt_id '
        'where a.user_id=%s'
    ),
    "app.aveli_conduct_bank_versions": "select count(*) from app.aveli_conduct_bank_versions where published_by=%s",
    "app.assessment_review_submissions": "select count(*) from app.assessment_review_submissions where submitted_by=%s",
    "app.assessment_review_events": (
        'select count(*) from app.assessment_review_events x join app.assessment_review_submissions s on '
        's.id=x.submission_id where x.actor_user_id=%s or s.submitted_by=%s'
    ),
    "app.course_achievement_protocol_control": (
        'select count(*) from app.course_achievement_protocol_control where activated_by=%s'
    ),
    "app.course_achievement_input_events": (
        'select count(*) from app.course_achievement_input_events where subject_ids@>array[%s::uuid]'
    ),
    "app.course_achievement_requirement_snapshots": (
        'select count(*) from app.course_achievement_requirement_snapshots s where exists(select 1 from '
        'app.course_achievement_input_events e where e.subject_ids@>array[%s::uuid] and '
        'e.family_ids@>array[s.course_family_id])'
    ),
    "app.course_achievements": "select count(*) from app.course_achievements where subject_user_id=%s",
    "app.course_achievement_review_approvals": (
        'select count(*) from app.course_achievement_review_approvals x join app.course_achievements a on '
        'a.id=x.target_achievement_id where a.subject_user_id=%s or x.approved_by=%s'
    ),
    "app.course_achievement_correction_events": (
        'select count(*) from app.course_achievement_correction_events x join app.course_achievements a on '
        'a.id=x.target_achievement_id where a.subject_user_id=%s or x.executed_by=%s'
    ),
    "app.credential_conduct_acceptance_bindings": (
        'select count(*) from app.credential_conduct_acceptance_bindings x join app.credentials c on '
        'c.id=x.credential_id where c.user_id=%s'
    ),
    "app.notification_email_dispatch_events": (
        'select count(*) from app.notification_email_dispatch_events x join app.notification_deliveries d on '
        'd.id=x.delivery_id join app.notifications n on n.id=d.notification_id where n.user_id=%s'
    ),
}
_DIPLOMA_MUTABLE_CONTROLS = frozenset({
    "app.assessment_attempt_protocol_control", "app.assessment_diploma_attempt_states",
    "app.aveli_conduct_bank_versions", "app.course_achievement_protocol_control",
})
DIPLOMA_RETENTION_SURFACES = frozenset(_DIPLOMA_RETENTION_QUERIES)

EDUCATION_RETENTION_SURFACES = frozenset('app.'+name for name in (
    'education_package_order_terms','education_membership_credits','education_membership_paid_periods',
    'membership_billing_registry','education_membership_billing_operations','external_purchase_attributions',
    'external_purchase_reports','enrollment_repair_identities'))


PRACTICE_LIVE_BOOKING_SURFACE = "app.dpp_practice_bookings.live"
_PRACTICE_LIVE_BOOKING_COUNT = """select count(*) as count_value from app.dpp_practice_bookings
    where %s::uuid in (provider_subject_id,recipient_subject_id)
      and status='accepted' and ends_at>clock_timestamp()"""


class PracticeBookingNotFinished(RuntimeError):
    def __init__(self):
        super().__init__("practice_booking_not_finished")


GRANTED_MEMBERSHIP_SOURCES = frozenset(
    {"invitation", "coupon", "referral", "teacher_manual_grant"}
)
ACCOUNT_DELETION_MEMBERSHIP_AUDIT_STEP = "account_deletion_membership_retired"


class MembershipClosureUnresolved(RuntimeError):
    """The locked membership row cannot be closed by the deletion as planned.

    Raised before any write of the deletion transaction, so the caller can
    refuse with an unchanged account. `code` names the reason.
    """

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


async def count_live_practice_bookings(user_id, *, conn=None):
    if conn is None:
        return await _optional_count(_PRACTICE_LIVE_BOOKING_COUNT, (user_id,))
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(_PRACTICE_LIVE_BOOKING_COUNT, (user_id,))
        return int((await cur.fetchone())["count_value"])


async def require_practice_bookings_finished(conn, user_id):
    if await count_live_practice_bookings(user_id, conn=conn):
        raise PracticeBookingNotFinished()


_DEPENDENCY_COUNT_SPECS: tuple[_CountSpec, ...] = (
    _CountSpec(PRACTICE_LIVE_BOOKING_SURFACE, "LEGALLY_AUDIT_PRESERVED",
        _PRACTICE_LIVE_BOOKING_COUNT, True,
        "C3 live accepted booking blocks closure only until its scheduled end."),
    *(_CountSpec(item["surface"], item["classification"], item["query"], False,
        item["retention_mode"] + ": " + item["note"])
      for item in (
          *(item for item in DPP_SUBSTRATE_DEPENDENCIES if item["surface"] != "app.dpp_commands"),
          *PRACTICE_THRESHOLD_DEPENDENCIES,
          *(item for item in PRACTICE_TERMS_ERASURE_DEPENDENCIES if item["surface"] != "app.dpp_commands"),
          *SELLER_LISTING_LIFECYCLE_DEPENDENCIES,
      )),
    *(_CountSpec(surface,'LEGALLY_AUDIT_PRESERVED',
        ('select count(*) from app.external_purchase_reports r join app.external_purchase_attributions a on a.id=r.attribution_id where a.user_id=%s'
         if surface=='app.external_purchase_reports' else 'select count(*) from '+surface+' where user_id=%s'),
        note='Education purchase evidence survives through the subject tombstone; unresolved work is checked by billing authority.')
        for surface in sorted(EDUCATION_RETENTION_SURFACES)),
    _CountSpec(
        "app.living_course_prospective_access",
        "HARD_DELETE_SAFE",
        "select count(*) from app.living_course_prospective_access p "
        "join app.course_enrollments ce on ce.id=p.enrollment_id where ce.user_id=%s",
        note="Operational prospective access pairs are erased by canonical ADA; enrollment history is retained.",
    ),
    *(
        _CountSpec(
            surface,
            "LEGALLY_AUDIT_PRESERVED" if surface in _DIPLOMA_MUTABLE_CONTROLS else "APPEND_ONLY_IMMUTABLE",
            query,
            note="SL03 §6: private evidence retained; identity follows the subject tombstone",
        )
        for surface, query in _DIPLOMA_RETENTION_QUERIES.items()
    ),
    _CountSpec(
        "app.course_achievement_work",
        "HARD_DELETE_SAFE",
        "select count(*) from app.course_achievement_work where subject_ids@>array[%s::uuid]",
        note=(
            'Rebuildable work; deletion never drains or erases this queue. Cleanup requires preserved journal and '
            'proved outcome.'
        ),
    ),
    _CountSpec(
        "app.assessment_review_heads",
        "LEGALLY_AUDIT_PRESERVED",
        (
            'select count(*) from app.assessment_review_heads h join app.assessment_review_submissions s on '
            's.id=h.submission_id where s.submitted_by=%s'
        ),
        note="Rebuildable pointer retained during account deletion; canonical review history survives.",
    ),
    _CountSpec(
        "app.teacher_offer_campaign_supplement_recipients",
        "APPEND_ONLY_IMMUTABLE",
        "select count(*) from app.teacher_offer_campaign_supplement_recipients where user_id = %s",
        note="Supplement deduplication evidence survives subject tombstoning; contains no copied email address",
    ),
    _CountSpec(
        "app.teacher_offer_campaign_supplements.teacher_id",
        "APPEND_ONLY_IMMUTABLE",
        "select count(*) from app.teacher_offer_campaign_supplements where teacher_id = %s",
        note="Campaign supplement authorization history survives subject tombstoning",
    ),
    _CountSpec(
        "app.memberships",
        "LEGALLY_AUDIT_PRESERVED",
        """
        select count(*)
        from app.memberships
        where user_id = %s
          and status = 'active'
          and source::text <> 'free'
          and (expires_at is null or expires_at > now())
        """,
        True,
        "active paid membership authority blocks execution",
    ),
    _CountSpec(
        "app.membership_tier_elections",
        "HARD_DELETE_SAFE",
        "select count(*) from app.membership_tier_elections where user_id = %s",
        note="GM5: erase the product choice during governed subject deletion",
    ),
    _CountSpec(
        "app.marketing_consent_decisions",
        "HARD_DELETE_SAFE",
        "select count(*) from app.marketing_consent_decisions where user_id = %s",
        note=(
            "MKT-02: the consent ledger proves consent for processing this "
            "subject's data; once the subject is erased there is no processing "
            "left to prove, so art. 17 outranks the record"
        ),
    ),
    _CountSpec(
        "app.assessment_attempts",
        "APPEND_ONLY_IMMUTABLE",
        "select count(*) from app.assessment_attempts where user_id = %s",
        note="retain: educational history and grading evidence (ASMT01 Law 10); never rendered after deletion",
    ),
    _CountSpec(
        "app.credentials",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.credentials where user_id = %s",
        note=(
            'retain: the diploma row keeps its number, title, family, date, version and status (CRED01 Law 13, '
            'D-DIPL-13); an anonymized event is written at deletion'
        ),
    ),
    _CountSpec(
        "app.credential_events",
        "APPEND_ONLY_IMMUTABLE",
        (
            'select count(*) from app.credential_events e join app.credentials c on c.id = e.credential_id where '
            'c.user_id = %s'
        ),
        note="retain: issued, revoked and anonymized events of the subject's credentials (CRED01 Law 7)",
    ),
    _CountSpec(
        "app.credential_visibility_consents",
        "APPEND_ONLY_IMMUTABLE",
        "select count(*) from app.credential_visibility_consents where user_id = %s",
        note=(
            'retain: consent evidence for the badge choice (CRED01 Law 9); unlike the marketing ledger, the amendment '
            'classifies it retain'
        ),
    ),
    _CountSpec(
        "app.credential_visibility",
        "HARD_DELETE_SAFE",
        "select count(*) from app.credential_visibility where user_id = %s",
        note="the current flag is deleted during execution: no badge of the subject is shown from that moment",
    ),
    _CountSpec(
        "app.credential_definitions.examiner_user_id",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.credential_definitions where examiner_user_id = %s",
        note="retain: a course-family record; the examiner reference is anonymized through the teacher's tombstone",
    ),
    _CountSpec(
        "app.marketing_attribution",
        "HARD_DELETE_SAFE",
        "select count(*) from app.marketing_attribution where user_id = %s",
        note="A5: erase the campaign-to-account linkage in the governed transaction",
    ),
    _CountSpec(
        "app.acquisition_intents",
        "GOVERNED_HANDLING_REQUIRED",
        "select count(*) from app.acquisition_intents where user_id = %s or referrer_user_id = %s",
        True,
        "Attribution references require a retention/erasure decision before account deletion",
    ),
    _CountSpec(
        "app.invitations.issuing_teacher",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.invitations where issuing_teacher_id = %s",
        True,
        "teacher-issued invitation history must be retained",
    ),
    _CountSpec(
        "app.invitations.redeemed_by",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.invitations where redeemed_by_user_id = %s",
        False,
        "redeemed invitation history must be retained",
    ),
    _CountSpec(
        "app.refresh_tokens",
        "HARD_DELETE_SAFE",
        "select count(*) from app.refresh_tokens where user_id = %s",
        False,
        "future execution must revoke or remove session substrate",
    ),
    _CountSpec(
        "app.refresh_tokens.active",
        "HARD_DELETE_SAFE",
        """
        select count(*)
        from app.refresh_tokens
        where user_id = %s
          and revoked_at is null
          and rotated_at is null
          and expires_at > now()
        """,
        False,
        "active refresh tokens require future revocation before provider deletion",
    ),
    _CountSpec(
        "app.auth_events.subject",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.auth_events where subject_user_id = %s",
        False,
        "auth audit rows must survive through subject tombstoning",
    ),
    _CountSpec(
        "app.auth_events.actor",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.auth_events where actor_user_id = %s",
        False,
        "actor audit rows may set actor to null only through governed execution",
    ),
    _CountSpec(
        "app.profile_media_placements",
        "HARD_DELETE_SAFE",
        "select count(*) from app.profile_media_placements where subject_user_id = %s",
        False,
        "profile media placements can be detached before media lifecycle evaluation",
    ),
    _CountSpec(
        "app.media_assets.owner_user_id",
        "STORAGE_CLEANUP_REQUIRED",
        """
        select count(*)
        from app.media_assets
        where owner_user_id = %s
          and purpose <> 'profile_media'::app.media_purpose
        """,
        True,
        "non-profile user-scoped media requires governed ownership review",
    ),
    _CountSpec(
        "app.media_upload_sessions.owner_user_id",
        "AUTHORITY_ORPHAN_RISK",
        """
        select count(*)
        from app.media_upload_sessions s
        left join app.media_assets ma on ma.id = s.media_asset_id
        where s.owner_user_id = %s
          and (
            ma.id is null
            or ma.purpose <> 'profile_media'::app.media_purpose
            or (
              ma.owner_user_id is not null
              and ma.owner_user_id <> s.owner_user_id
            )
          )
        """,
        True,
        "non-profile or ambiguous upload sessions require operator review",
    ),
    _CountSpec(
        "app.media_pipeline_events",
        "APPEND_ONLY_IMMUTABLE",
        """
        with target_media as (
          select id from app.media_assets where owner_user_id = %s
          union
          select media_asset_id
          from app.profile_media_placements
          where subject_user_id = %s
        )
        select count(*)
        from app.media_pipeline_events mpe
        join target_media tm on tm.id = mpe.media_asset_id
        """,
        False,
        "media pipeline evidence is append-only and must intentionally survive",
    ),
    _CountSpec(
        "app.course_enrollments",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.course_enrollments where user_id = %s",
        False,
        "course access history is retained and must not grant app entry after tombstone",
    ),
    _CountSpec(
        "app.lesson_completions",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.lesson_completions where user_id = %s",
        False,
        "progress history is retained legal/product evidence",
    ),
    _CountSpec(
        "app.orders",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.orders where user_id = %s",
        False,
        "purchase identity and payment trail must be preserved",
    ),
    _CountSpec(
        "app.payments",
        "LEGALLY_AUDIT_PRESERVED",
        """
        select count(*)
        from app.payments p
        join app.orders o on o.id = p.order_id
        where o.user_id = %s
        """,
        False,
        "payment settlement records must be retained through order authority",
    ),
    _CountSpec(
        "app.billing_logs.user_id",
        "APPEND_ONLY_IMMUTABLE",
        "select count(*) from app.billing_logs where user_id = %s",
        False,
        "billing observability requires explicit retention handling",
    ),
    _CountSpec(
        "app.billing_logs.related_order_id",
        "APPEND_ONLY_IMMUTABLE",
        """
        select count(*)
        from app.billing_logs bl
        join app.orders o on o.id = bl.related_order_id
        where o.user_id = %s
        """,
        False,
        "order-linked billing observability requires explicit retention handling",
    ),
    _CountSpec(
        "app.stripe_customers",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.stripe_customers where user_id = %s",
        False,
        "provider customer relation requires commerce retention handling",
    ),
    _CountSpec(
        "app.courses.teacher_id",
        "AUTHORITY_ORPHAN_RISK",
        "select count(*) from app.courses where teacher_id = %s",
        True,
        "teacher-owned courses block account deletion execution",
    ),
    _CountSpec(
        "app.course_bundles.teacher_id",
        "AUTHORITY_ORPHAN_RISK",
        "select count(*) from app.course_bundles where teacher_id = %s",
        True,
        "teacher-owned bundles block account deletion execution",
    ),
    _CountSpec(
        "app.course_families.teacher_id",
        "AUTHORITY_ORPHAN_RISK",
        "select count(*) from app.course_families where teacher_id = %s",
        True,
        "teacher-owned course families block account deletion execution",
    ),
    _CountSpec(
        "app.home_player_uploads.teacher_id",
        "AUTHORITY_ORPHAN_RISK",
        "select count(*) from app.home_player_uploads where teacher_id = %s",
        True,
        "teacher-owned home-player uploads need media/ownership handling",
    ),
    _CountSpec(
        "app.special_offers.teacher_id",
        "AUTHORITY_ORPHAN_RISK",
        "select count(*) from app.special_offers where teacher_id = %s",
        True,
        "teacher-owned special offers require archive or transfer authority",
    ),
    _CountSpec(
        "app.special_offer_lifecycle_events.actor_subject_id",
        "APPEND_ONLY_IMMUTABLE",
        "select count(*) from app.special_offer_lifecycle_events where actor_subject_id = %s",
        False,
        "special-offer lifecycle events are append-only history",
    ),
    _CountSpec(
        "app.special_offer_key_art_moderation_events.actor_subject_id",
        "APPEND_ONLY_IMMUTABLE",
        "select count(*) from app.special_offer_key_art_moderation_events where actor_subject_id = %s",
        False,
        "special-offer moderation events are append-only history",
    ),
    _CountSpec(
        "app.special_offer_key_art_binding_events.actor_subject_id",
        "APPEND_ONLY_IMMUTABLE",
        "select count(*) from app.special_offer_key_art_binding_events where actor_subject_id = %s",
        False,
        "special-offer key-art binding events are append-only history",
    ),
    _CountSpec(
        "app.classrooms.owner_subject_id",
        "AUTHORITY_ORPHAN_RISK",
        "select count(*) from app.classrooms where owner_subject_id = %s",
        True,
        "classroom ownership needs transfer/archive authority",
    ),
    _CountSpec(
        "app.classrooms.created_by_subject_id",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.classrooms where created_by_subject_id = %s",
        False,
        "classroom author provenance needs retention handling",
    ),
    _CountSpec(
        "app.classroom_participants.subject_id",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.classroom_participants where subject_id = %s",
        False,
        "classroom participation history is retained and must not grant app entry",
    ),
    _CountSpec(
        "app.classroom_participants.created_by_subject_id",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.classroom_participants where created_by_subject_id = %s",
        False,
        "classroom participant creation provenance needs retention handling",
    ),
    _CountSpec(
        "app.classroom_participants.updated_by_subject_id",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.classroom_participants where updated_by_subject_id = %s",
        False,
        "classroom participant update provenance needs retention handling",
    ),
    _CountSpec(
        "app.classroom_session_events.actor_subject_id",
        "APPEND_ONLY_IMMUTABLE",
        "select count(*) from app.classroom_session_events where actor_subject_id = %s",
        False,
        "classroom lifecycle events are append-only history",
    ),
    _CountSpec(
        "app.notifications",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.notifications where user_id = %s",
        False,
        "notification records are retained/tombstoned history and must not be erased silently",
    ),
    _CountSpec(
        "app.notification_deliveries",
        "LEGALLY_AUDIT_PRESERVED",
        """
        select count(*)
        from app.notification_deliveries nd
        join app.notifications n on n.id = nd.notification_id
        where n.user_id = %s
        """,
        False,
        "delivery history is retained evidence; pending continuation is counted separately",
    ),
    _CountSpec(
        "app.notification_deliveries.pending",
        "HARD_DELETE_SAFE",
        """
        select count(*)
        from app.notification_deliveries nd
        join app.notifications n on n.id = nd.notification_id
        where n.user_id = %s
          and nd.status = 'pending'
        """,
        False,
        "pending delivery work must be suppressed before deletion completion",
    ),
    _CountSpec(
        "app.notification_push_device_deliveries",
        "HARD_DELETE_SAFE",
        """
        select count(*)
        from app.notification_push_device_deliveries pdd
        join app.notification_deliveries nd on nd.id = pdd.delivery_id
        join app.notifications n on n.id = nd.notification_id
        where n.user_id = %s
        """,
        False,
        "per-device push delivery continuation must be suppressed during execution",
    ),
    _CountSpec(
        "app.notification_push_device_deliveries.pending",
        "HARD_DELETE_SAFE",
        """
        select count(*)
        from app.notification_push_device_deliveries pdd
        join app.notification_deliveries nd on nd.id = pdd.delivery_id
        join app.notifications n on n.id = nd.notification_id
        where n.user_id = %s
          and pdd.status = 'pending'
        """,
        False,
        "pending per-device push deliveries must be suppressed before completion",
    ),
    _CountSpec(
        "app.notification_preferences",
        "HARD_DELETE_SAFE",
        "select count(*) from app.notification_preferences where user_id = %s",
        False,
        "notification preferences are disabled during account deletion execution",
    ),
    _CountSpec(
        "app.user_devices",
        "HARD_DELETE_SAFE",
        "select count(*) from app.user_devices where user_id = %s",
        False,
        "device continuation must be deactivated before completion",
    ),
    _CountSpec(
        "app.user_devices.active",
        "HARD_DELETE_SAFE",
        "select count(*) from app.user_devices where user_id = %s and active = true",
        False,
        "active push devices must be deactivated during execution",
    ),
    _CountSpec(
        "app.referral_codes.teacher_id",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.referral_codes where teacher_id = %s",
        True,
        "teacher-issued referral codes need retention handling",
    ),
    _CountSpec(
        "app.referral_codes.redeemed_by_user_id",
        "LEGALLY_AUDIT_PRESERVED",
        "select count(*) from app.referral_codes where redeemed_by_user_id = %s",
        False,
        "redeemed referral history must be retained",
    ),
    _CountSpec(
        "app.e2e_trace_operator_authorities.user_id",
        "AUTHORITY_ORPHAN_RISK",
        "select count(*) from app.e2e_trace_operator_authorities where user_id = %s",
        True,
        "temporary operator authority must be revoked through its authority",
    ),
    _CountSpec(
        "app.e2e_trace_operator_authorities.granted_by_user_id",
        "LEGALLY_AUDIT_PRESERVED",
        """
        select count(*)
        from app.e2e_trace_operator_authorities
        where granted_by_user_id = %s
        """,
        False,
        "temporary operator authority grant provenance must be retained",
    ),
)

_SOFT_REFERENCE_SPECS: tuple[tuple[str, str, str], ...] = (
    (
        "app.media_upload_sessions",
        "owner_user_id",
        """
        select count(*)
        from app.media_upload_sessions s
        left join app.media_assets ma on ma.id = s.media_asset_id
        where s.owner_user_id = %s
          and (
            ma.id is null
            or ma.purpose <> 'profile_media'::app.media_purpose
            or (
              ma.owner_user_id is not null
              and ma.owner_user_id <> s.owner_user_id
            )
          )
        """,
    ),
    (
        "app.e2e_trace_runs",
        "requested_by_user_id",
        "select count(*) from app.e2e_trace_runs where requested_by_user_id = %s",
    ),
    (
        "app.e2e_trace_runs",
        "synthetic_user_id",
        "select count(*) from app.e2e_trace_runs where synthetic_user_id = %s",
    ),
    (
        "app.course_content_removal_audit",
        "actor_user_id",
        "select count(*) from app.course_content_removal_audit where actor_user_id = %s",
    ),
    (
        "app.lessons",
        "retired_by",
        "select count(*) from app.lessons where retired_by = %s",
    ),
    (
        "app.lesson_exercises",
        "retired_by",
        "select count(*) from app.lesson_exercises where retired_by = %s",
    ),
)


_PREMIUM_ACCESS_RELINQUISH_ACKNOWLEDGEMENT_SCOPE = (
    "purchase_backed_memberships",
    "grants",
    "coupon_memberships",
    "gifted_or_manual_premium_access",
)


def _premium_access_relinquish_acknowledgement_metadata(
    acknowledged: bool,
) -> dict[str, Any]:
    return {
        "acknowledged": bool(acknowledged),
        "scope": list(_PREMIUM_ACCESS_RELINQUISH_ACKNOWLEDGEMENT_SCOPE),
    }


def dependency_blocker_class_surfaces() -> tuple[str, ...]:
    return tuple(
        spec.surface
        for spec in _DEPENDENCY_COUNT_SPECS
        if spec.blocking_when_present
    )


def soft_reference_surfaces() -> tuple[str, ...]:
    return tuple(
        f"{relation_name}.{reference_name}"
        for relation_name, reference_name, _query in _SOFT_REFERENCE_SPECS
    )


def zero_blocking_dependency_evidence_failures(
    dependencies: list[dict[str, Any]],
    soft_references: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    dependency_by_surface = {
        str(dependency.get("surface") or ""): dependency
        for dependency in dependencies
    }
    failures: list[dict[str, Any]] = []

    for surface in dependency_blocker_class_surfaces():
        dependency = dependency_by_surface.get(surface)
        if dependency is None:
            failures.append({"surface": surface, "reason": "missing_dependency"})
            continue
        row_count = dependency.get("row_count")
        if row_count is None:
            failures.append({"surface": surface, "reason": "unknown_row_count"})
            continue
        if int(row_count) != 0:
            failures.append(
                {
                    "surface": surface,
                    "reason": "row_count_nonzero",
                    "row_count": int(row_count),
                }
            )

    soft_reference_by_surface = {
        (
            f"{str(reference.get('relation_name') or 'unknown')}."
            f"{str(reference.get('reference_name') or 'unknown')}"
        ): reference
        for reference in soft_references
    }
    for surface in soft_reference_surfaces():
        reference = soft_reference_by_surface.get(surface)
        if reference is None:
            failures.append(
                {"surface": surface, "reason": "missing_soft_reference_evidence"}
            )
            continue
        relation_name = str(reference.get("relation_name") or "unknown")
        reference_name = str(reference.get("reference_name") or "unknown")
        surface = f"{relation_name}.{reference_name}"
        row_count = reference.get("row_count")
        if row_count is None:
            failures.append({"surface": surface, "reason": "unknown_soft_reference"})
            continue
        if int(row_count) != 0:
            failures.append(
                {
                    "surface": surface,
                    "reason": "soft_reference_nonzero",
                    "row_count": int(row_count),
                }
            )

    return failures


def _coerce_count(value: Any) -> int:
    return int(value or 0)


def _jsonb(value: dict[str, Any]) -> Jsonb:
    return Jsonb(dict(value or {}))


async def _optional_count(query: str, params: tuple[Any, ...]) -> int | None:
    try:
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor() as cur:  # type: ignore[attr-defined]
                await cur.execute(query, params)
                row = await cur.fetchone()
                return _coerce_count(row[0]) if row else 0
    except (errors.UndefinedTable, errors.UndefinedColumn):
        return None


async def read_target_identity(user_id: str | UUID) -> dict[str, Any]:
    query = """
        WITH target(user_id) AS (VALUES (%s::uuid))
        SELECT
          target.user_id::text AS user_id,
          u.id IS NOT NULL AS auth_user_exists,
          a.user_id IS NOT NULL AS auth_subject_exists,
          p.user_id IS NOT NULL AS profile_exists,
          u.email AS auth_email,
          a.email AS subject_email,
          p.display_name AS display_name,
          a.role::text AS role,
          a.onboarding_state::text AS onboarding_state,
          (to_jsonb(u) ->> 'deleted_at')::timestamptz AS auth_deleted_at,
          (to_jsonb(u) ->> 'banned_until')::timestamptz AS auth_banned_until,
          coalesce(to_jsonb(a) ->> 'deletion_state', 'active')
            AS subject_deletion_state,
          (to_jsonb(a) ->> 'tombstoned_at')::timestamptz
            AS subject_tombstoned_at,
          coalesce(to_jsonb(p) ->> 'deletion_state', 'active')
            AS profile_deletion_state,
          (to_jsonb(p) ->> 'anonymized_at')::timestamptz
            AS profile_anonymized_at
        FROM target
        LEFT JOIN auth.users u ON u.id = target.user_id
        LEFT JOIN app.auth_subjects a ON a.user_id = target.user_id
        LEFT JOIN app.profiles p ON p.user_id = target.user_id
        LIMIT 1
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query, (user_id,))
            row = await cur.fetchone()
    return dict(row) if row else {"user_id": str(user_id)}


async def inspect_dependency_graph(user_id: str | UUID) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for spec in _DEPENDENCY_COUNT_SPECS:
        params = (user_id,) * spec.query.count("%s")
        row_count = await _optional_count(spec.query, params)
        rows.append(
            {
                "surface": spec.surface,
                "classification": spec.classification,
                "row_count": row_count,
                "blocking": bool(
                    spec.blocking_when_present
                    and row_count is not None
                    and row_count > 0
                ),
                "note": spec.note,
            }
        )
    return rows


async def count_refresh_tokens(user_id: str | UUID) -> dict[str, int | None]:
    total = await _optional_count(
        "select count(*) from app.refresh_tokens where user_id = %s",
        (user_id,),
    )
    active = await _optional_count(
        """
        select count(*)
        from app.refresh_tokens
        where user_id = %s
          and revoked_at is null
          and rotated_at is null
          and expires_at > now()
        """,
        (user_id,),
    )
    return {"total": total, "active": active}


async def count_profile_media_placements(user_id: str | UUID) -> int | None:
    return await _optional_count(
        "select count(*) from app.profile_media_placements where subject_user_id = %s",
        (user_id,),
    )


def _source_bucket_for_asset(asset: dict[str, Any]) -> str:
    if str(asset.get("purpose") or "").strip().lower() == "profile_media":
        return settings.media_profile_bucket
    return settings.media_source_bucket


def _storage_pairs_for_asset(asset: dict[str, Any]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    original_path = str(asset.get("original_object_path") or "").strip().lstrip("/")
    if original_path:
        pairs.append((_source_bucket_for_asset(asset), original_path))
    playback_path = str(asset.get("playback_object_path") or "").strip().lstrip("/")
    if playback_path:
        pairs.append((settings.media_public_bucket, playback_path))
    return pairs


async def inspect_media_asset_storage_references(
    user_id: str | UUID,
) -> dict[str, Any]:
    query = """
        WITH target_media AS (
          SELECT DISTINCT ma.*
          FROM app.media_assets ma
          WHERE ma.owner_user_id = %s
             OR EXISTS (
               SELECT 1
               FROM app.profile_media_placements pmp
               WHERE pmp.media_asset_id = ma.id
                 AND pmp.subject_user_id = %s
             )
        )
        SELECT
          id::text AS media_asset_id,
          media_type::text AS media_type,
          purpose::text AS purpose,
          state::text AS state,
          owner_user_id::text AS owner_user_id,
          original_object_path,
          playback_object_path,
          playback_format
        FROM target_media
        ORDER BY created_at, id
        LIMIT 200
    """
    try:
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(query, (user_id, user_id))
                assets = [dict(row) for row in await cur.fetchall()]
    except (errors.UndefinedTable, errors.UndefinedColumn):
        return {
            "media_assets": [],
            "storage_references": [],
            "storage_catalog_available": False,
        }

    pairs: list[tuple[str, str]] = []
    for asset in assets:
        pairs.extend(_storage_pairs_for_asset(asset))

    storage_details, storage_catalog_available = (
        await storage_objects.fetch_storage_object_details(pairs)
    )
    storage_references: list[dict[str, Any]] = []
    for bucket, storage_path in sorted(set(pairs)):
        details = storage_details.get((bucket, storage_path))
        if details is None:
            storage_references.append(
                {
                    "bucket": bucket,
                    "storage_path": storage_path,
                    "exists": False if storage_catalog_available else None,
                    "content_type": None,
                    "size_bytes": None,
                    "public": None,
                }
            )
            continue
        storage_references.append(
            {
                "bucket": bucket,
                "storage_path": storage_path,
                "exists": bool(details.get("exists")),
                "content_type": details.get("content_type"),
                "size_bytes": details.get("size_bytes"),
                "public": details.get("public"),
            }
        )

    return {
        "media_assets": assets,
        "storage_references": storage_references,
        "storage_catalog_available": storage_catalog_available,
    }


async def summarize_foreign_key_evidence() -> list[dict[str, Any]]:
    query = """
        SELECT
          confrelid::regclass::text AS parent_relation,
          conrelid::regclass::text AS child_relation,
          conname AS constraint_name,
          CASE confdeltype
            WHEN 'a' THEN 'no_action'
            WHEN 'r' THEN 'restrict'
            WHEN 'c' THEN 'cascade'
            WHEN 'n' THEN 'set_null'
            WHEN 'd' THEN 'set_default'
            ELSE confdeltype::text
          END AS on_delete,
          ARRAY(
            SELECT att.attname
            FROM unnest(conkey) AS key(attnum)
            JOIN pg_attribute att
              ON att.attrelid = conrelid
             AND att.attnum = key.attnum
          ) AS child_columns
        FROM pg_constraint
        WHERE contype = 'f'
          AND confrelid IN ('app.auth_subjects'::regclass, 'app.media_assets'::regclass)
        ORDER BY parent_relation, child_relation, constraint_name
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(query)
            return [dict(row) for row in await cur.fetchall()]


async def summarize_soft_reference_evidence(
    user_id: str | UUID,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for relation_name, reference_name, query in _SOFT_REFERENCE_SPECS:
        rows.append(
            {
                "relation_name": relation_name,
                "reference_name": reference_name,
                "row_count": await _optional_count(query, (user_id,)),
            }
        )
    return rows


async def _append_account_deletion_event_with_cursor(
    cur: Any,
    *,
    request_id: str | UUID,
    subject_user_id: str | UUID,
    actor_user_id: str | UUID | None,
    event_type: str,
    event_metadata: dict[str, Any] | None = None,
) -> str:
    await cur.execute(
        """
        insert into app.account_deletion_events (
            request_id,
            subject_user_id,
            actor_user_id,
            event_type,
            event_metadata
        )
        values (%s, %s, %s, %s::app.account_deletion_event_type, %s)
        returning id::text
        """,
        (
            request_id,
            subject_user_id,
            actor_user_id,
            event_type,
            _jsonb(event_metadata or {}),
        ),
    )
    row = await cur.fetchone()
    return str(row["id"] if isinstance(row, dict) else row[0])


async def append_account_deletion_event(
    *,
    request_id: str | UUID,
    subject_user_id: str | UUID,
    actor_user_id: str | UUID | None,
    event_type: str,
    event_metadata: dict[str, Any] | None = None,
) -> str:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            event_id = await _append_account_deletion_event_with_cursor(
                cur,
                request_id=request_id,
                subject_user_id=subject_user_id,
                actor_user_id=actor_user_id,
                event_type=event_type,
                event_metadata=event_metadata,
            )
            await conn.commit()
            return event_id


async def synchronize_account_deletion_request_status(
    *,
    request_id: str | UUID,
    subject_user_id: str | UUID,
    actor_user_id: str | UUID | None,
    request_status: str,
    reason: str,
) -> None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await _append_account_deletion_event_with_cursor(
                cur,
                request_id=request_id,
                subject_user_id=subject_user_id,
                actor_user_id=actor_user_id,
                event_type="request_status_synchronized",
                event_metadata={
                    "request_status": request_status,
                    "reason": reason,
                },
            )
            await conn.commit()


async def fetch_account_deletion_request(
    request_id: str | UUID,
) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select id::text as request_id,
                       subject_user_id::text as subject_user_id,
                       requested_by_user_id::text as requested_by_user_id,
                       request_status::text as request_status,
                       request_reason,
                       requested_at,
                       metadata
                  from app.account_deletion_requests
                 where id = %s
                 limit 1
                """,
                (request_id,),
            )
            row = await cur.fetchone()
            return dict(row) if row else None


async def fetch_latest_account_deletion_request_for_subject(
    user_id: str | UUID,
) -> dict[str, Any] | None:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select id::text as request_id,
                       subject_user_id::text as subject_user_id,
                       requested_by_user_id::text as requested_by_user_id,
                       request_status::text as request_status,
                       request_reason,
                       requested_at,
                       metadata
                  from app.account_deletion_requests
                 where subject_user_id = %s
                 order by requested_at desc, id desc
                 limit 1
                """,
                (user_id,),
            )
            row = await cur.fetchone()
            return dict(row) if row else None


async def fetch_account_deletion_events(
    request_id: str | UUID,
) -> list[dict[str, Any]]:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select id::text as event_id,
                       request_id::text as request_id,
                       subject_user_id::text as subject_user_id,
                       actor_user_id::text as actor_user_id,
                       event_type::text as event_type,
                       event_metadata,
                       created_at
                  from app.account_deletion_events
                 where request_id = %s
                 order by created_at asc, id asc
                """,
                (request_id,),
            )
            return [dict(row) for row in await cur.fetchall()]


async def count_pending_notification_work(
    user_id: str | UUID,
) -> dict[str, int]:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            return await _count_pending_notification_work_with_cursor(cur, user_id)


async def _count_pending_notification_work_with_cursor(
    cur: Any,
    user_id: str | UUID,
) -> dict[str, int]:
    await cur.execute(
        """
        select
          (
            select count(*)
            from app.notification_deliveries nd
            join app.notifications n on n.id = nd.notification_id
            where n.user_id = %s
              and nd.status = 'pending'
          ) as pending_notification_deliveries,
          (
            select count(*)
            from app.notification_push_device_deliveries pdd
            join app.notification_deliveries nd on nd.id = pdd.delivery_id
            join app.notifications n on n.id = nd.notification_id
            where n.user_id = %s
              and pdd.status = 'pending'
          ) as pending_push_device_deliveries
        """,
        (user_id, user_id),
    )
    row = dict(await cur.fetchone() or {})
    return {
        "pending_notification_deliveries": _coerce_count(
            row.get("pending_notification_deliveries")
        ),
        "pending_push_device_deliveries": _coerce_count(
            row.get("pending_push_device_deliveries")
        ),
    }


async def _suppress_account_deletion_notifications_with_cursor(
    cur: Any,
    user_id: str | UUID,
) -> dict[str, int]:
    # The caller holds the protocol barrier and subject lock. Adopted email
    # work has an immutable handoff journal and must use its canonical writer.
    # A late provider receipt can then remain true without reopening delivery.
    await cur.execute(
        """
        select nd.id::text as id
          from app.notification_deliveries nd
          join app.notifications n on n.id = nd.notification_id
         where n.user_id = %s
           and nd.status = 'pending'
           and nd.email_protocol_version = 1
         order by nd.id
        """,
        (user_id,),
    )
    adopted_rows = await cur.fetchall()
    suppressed_adopted = 0
    for row in adopted_rows:
        await cur.execute(
            "select app.notification_email_suppress(%s::uuid,'account_deletion'::text) as result",
            (row["id"],),
        )
        result_row = await cur.fetchone()
        if result_row and result_row["result"]["status"] == "suppressed":
            suppressed_adopted += 1

    await cur.execute(
        """
        update app.notification_push_device_deliveries pdd
           set status = 'suppressed',
               last_attempt_at = coalesce(pdd.last_attempt_at, clock_timestamp()),
               error_text = coalesce(pdd.error_text, 'account deletion locked')
          from app.notification_deliveries nd
          join app.notifications n on n.id = nd.notification_id
         where pdd.delivery_id = nd.id
           and n.user_id = %s
           and pdd.status = 'pending'
        """,
        (user_id,),
    )
    suppressed_push_device_deliveries = int(cur.rowcount or 0)

    await cur.execute(
        """
        update app.notification_deliveries nd
           set status = 'suppressed',
               last_attempt_at = coalesce(nd.last_attempt_at, clock_timestamp()),
               error_text = coalesce(nd.error_text, 'account deletion locked')
          from app.notifications n
         where n.id = nd.notification_id
           and n.user_id = %s
           and nd.status = 'pending'
           and nd.email_protocol_version is null
        """,
        (user_id,),
    )
    suppressed_notification_deliveries = suppressed_adopted + int(cur.rowcount or 0)

    return {
        "suppressed_notification_deliveries": suppressed_notification_deliveries,
        "suppressed_push_device_deliveries": suppressed_push_device_deliveries,
    }


async def suppress_account_deletion_notifications(
    user_id: str | UUID,
) -> dict[str, int]:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute("select app.assessment_lock_protocol()")
            await cur.execute(
                "select user_id from app.auth_subjects where user_id=%s for update",
                (user_id,),
            )
            await cur.fetchone()
            result = await _suppress_account_deletion_notifications_with_cursor(
                cur,
                user_id,
            )
            await conn.commit()
            return result


async def read_billing_projection_inputs(user_id: str | UUID) -> dict[str, Any]:
    query = """
        with latest_subscription_order as (
          select
            o.id,
            o.status::text,
            o.stripe_subscription_id,
            o.stripe_customer_id,
            o.created_at
          from app.orders o
          where o.user_id = %s
            and o.order_type::text = 'subscription'
          order by o.created_at desc, o.id desc
          limit 1
        ),
        latest_billing_resolution as (
          select
            b.id,
            b.request_id,
            b.provider::text as provider,
            b.resolution_status::text as resolution_status,
            b.provider_customer_id,
            b.provider_subscription_id,
            b.retained_billing_evidence_confirmed,
            b.future_billing_blocked,
            b.storekit_guidance_required,
            b.retry_count,
            b.next_retry_at,
            b.last_error_code,
            b.recovery_required_at,
            b.resolved_at,
            b.created_at
          from app.account_deletion_billing_resolutions b
          where b.subject_user_id = %s
          order by b.created_at desc, b.id desc
          limit 1
        ),
        evidence_counts as (
          select
            (select count(*) from app.orders o where o.user_id = %s) as order_count,
            (
              select count(*)
              from app.payments p
              join app.orders o on o.id = p.order_id
              where o.user_id = %s
            ) as payment_count,
            (select count(*) from app.billing_logs bl where bl.user_id = %s)
              as billing_log_count,
            exists (
              select 1
              from app.billing_logs bl
              where bl.user_id = %s
                and bl.step in (
                  'membership_subscription_trial_started',
                  'subscription_trial_started'
                )
            ) as has_trial_evidence,
            exists (
              select 1
              from app.billing_logs bl
              where bl.user_id = %s
                and bl.step in (
                  'membership_subscription_cancel_requested',
                  'membership_subscription_cancel_confirmed',
                  'membership_subscription_deleted',
                  'stripe_subscription_deleted',
                  'stripe_subscription_updated'
                )
            ) as has_cancellation_evidence
        )
        select
          m.membership_id::text,
          m.status::text as membership_status,
          m.source::text as membership_source,
          m.effective_at as membership_effective_at,
          m.expires_at as membership_expires_at,
          m.canceled_at as membership_canceled_at,
          m.ended_at as membership_ended_at,
          m.provider as membership_provider,
          m.provider_customer_id as membership_provider_customer_id,
          m.provider_subscription_id as membership_provider_subscription_id,
          lo.id::text as latest_subscription_order_id,
          lo.status as latest_subscription_order_status,
          lo.stripe_subscription_id as latest_order_stripe_subscription_id,
          lo.stripe_customer_id as latest_order_stripe_customer_id,
          sc.customer_id as stripe_customer_id,
          ec.order_count::int,
          ec.payment_count::int,
          ec.billing_log_count::int,
          ec.has_trial_evidence,
          ec.has_cancellation_evidence,
          lbr.id::text as billing_resolution_id,
          lbr.request_id::text as billing_resolution_request_id,
          lbr.provider as billing_resolution_provider,
          lbr.resolution_status as billing_resolution_status,
          lbr.provider_customer_id as billing_resolution_provider_customer_id,
          lbr.provider_subscription_id as billing_resolution_provider_subscription_id,
          lbr.retained_billing_evidence_confirmed,
          lbr.future_billing_blocked,
          lbr.storekit_guidance_required,
          lbr.retry_count as billing_resolution_retry_count,
          lbr.next_retry_at as billing_resolution_next_retry_at,
          lbr.last_error_code as billing_resolution_last_error_code,
          lbr.recovery_required_at as billing_resolution_recovery_required_at,
          lbr.resolved_at as billing_resolution_resolved_at,
          exists(select 1 from app.education_membership_credits c where c.user_id=target.subject_user_id) as education_credit_recorded,
          exists(select 1 from app.orders o where o.user_id=target.subject_user_id and o.status='pending'
            and o.metadata ? 'education_package_terms') as education_pending_order,
          exists(select 1 from app.education_membership_billing_operations w where w.user_id=target.subject_user_id
            and w.state not in ('confirmed','superseded')) OR exists(select 1 from app.orders o where o.user_id=target.subject_user_id
            and o.status in ('paid','refunded') and o.metadata ? 'education_billing_followup'
            and coalesce(o.metadata #>> '{education_billing_followup,state}','unknown')<>'complete') as education_billing_pending,
          er.state as education_relation_state,er.cancel_intent as education_relation_canceled,
          er.provider as education_relation_provider,er.provider_subscription_id as education_relation_subscription_id,
          er.provider_customer_id as education_relation_customer_id,
          (coalesce(m.provider_subscription_id,lo.stripe_subscription_id) is not null and not exists(
            select 1 from app.membership_billing_registry r where r.user_id=target.subject_user_id
              and r.provider_subscription_id=coalesce(m.provider_subscription_id,lo.stripe_subscription_id)
              and r.state='closed')) as education_subscription_unresolved
        from (select %s::uuid as subject_user_id) target
        left join app.memberships m on m.user_id = target.subject_user_id
        left join latest_subscription_order lo on true
        left join app.stripe_customers sc on sc.user_id = target.subject_user_id
        cross join evidence_counts ec
        left join latest_billing_resolution lbr on true
        left join app.membership_billing_registry er on er.user_id=target.subject_user_id and er.state<>'closed'
        limit 1
    """
    try:
        async with pool.connection() as conn:  # type: ignore[attr-defined]
            async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
                await cur.execute(
                    query,
                    (
                        user_id,
                        user_id,
                        user_id,
                        user_id,
                        user_id,
                        user_id,
                        user_id,
                        user_id,
                    ),
                )
                row = await cur.fetchone()
    except (errors.UndefinedTable, errors.UndefinedColumn):
        return {"subject_user_id": str(user_id), "billing_projection_available": False}
    result = dict(row) if row else {}
    result["subject_user_id"] = str(user_id)
    result["billing_projection_available"] = True
    return result


async def acquire_stripe_billing_resolution_lease(
    *,
    billing_resolution_id: str | UUID,
    lease_token_hash: str,
    lease_expires_at: Any,
) -> dict[str, Any] | None:
    query = """
        update app.account_deletion_billing_resolutions
           set execution_lease_token_hash = %s,
               execution_lease_expires_at = %s,
               updated_at = now()
         where id = %s
           and provider = 'stripe'::app.account_deletion_billing_provider
           and (
             execution_lease_expires_at is null
             or execution_lease_expires_at <= now()
           )
        returning
          id::text,
          request_id::text,
          subject_user_id::text,
          provider::text,
          resolution_status::text,
          provider_customer_id,
          provider_subscription_id,
          provider_idempotency_key_hash,
          provider_verification_snapshot,
          execution_lease_token_hash,
          execution_lease_expires_at,
          retry_count,
          next_retry_at,
          last_error_code,
          recovery_reason,
          metadata
    """
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                query,
                (lease_token_hash, lease_expires_at, billing_resolution_id),
            )
            row = await cur.fetchone()
        await conn.commit()
    return dict(row) if row else None


async def fetch_account_deletion_lifecycle_snapshot(
    *,
    user_id: str | UUID | None = None,
    request_id: str | UUID | None = None,
) -> dict[str, Any] | None:
    if user_id is None and request_id is None:
        raise ValueError("user_id or request_id is required")

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            if request_id is not None:
                await cur.execute(
                    """
                    select r.id::text as request_id,
                           r.subject_user_id::text as subject_user_id,
                           r.requested_by_user_id::text as requested_by_user_id,
                           r.request_status::text as request_status,
                           r.requested_at,
                           r.metadata,
                           coalesce(to_jsonb(a) ->> 'deletion_state', 'active')
                             as subject_state
                      from app.account_deletion_requests r
                      join app.auth_subjects a on a.user_id = r.subject_user_id
                     where r.id = %s
                     limit 1
                    """,
                    (request_id,),
                )
            else:
                await cur.execute(
                    """
                    with latest_request as (
                      select *
                        from app.account_deletion_requests
                       where subject_user_id = %s
                       order by requested_at desc, id desc
                       limit 1
                    )
                    select lr.id::text as request_id,
                           coalesce(lr.subject_user_id, a.user_id)::text
                             as subject_user_id,
                           lr.requested_by_user_id::text as requested_by_user_id,
                           lr.request_status::text as request_status,
                           lr.requested_at,
                           lr.metadata,
                           coalesce(to_jsonb(a) ->> 'deletion_state', 'active')
                             as subject_state
                      from app.auth_subjects a
                      left join latest_request lr on lr.subject_user_id = a.user_id
                     where a.user_id = %s
                     limit 1
                    """,
                    (user_id, user_id),
                )
            row = dict(await cur.fetchone() or {})
            if not row:
                return None
            subject_user_id = row.get("subject_user_id") or user_id
            notification_counts = await _count_pending_notification_work_with_cursor(
                cur,
                subject_user_id,
            )
            await cur.execute(
                """
                select
                  (
                    select count(*)
                    from app.refresh_tokens rt
                    where rt.user_id = %s
                      and rt.revoked_at is null
                      and rt.rotated_at is null
                      and rt.expires_at > now()
                  ) as active_refresh_tokens,
                  (
                    select count(*)
                    from app.user_devices ud
                    where ud.user_id = %s
                      and ud.active = true
                  ) as active_user_devices
                """,
                (subject_user_id, subject_user_id),
            )
            count_row = dict(await cur.fetchone() or {})
            events: list[dict[str, Any]] = []
            if row.get("request_id"):
                await cur.execute(
                    """
                    select event_type::text as event_type,
                           event_metadata,
                           created_at
                      from app.account_deletion_events
                     where request_id = %s
                     order by created_at asc, id asc
                    """,
                    (row["request_id"],),
                )
                events = [dict(event) for event in await cur.fetchall()]
            row["events"] = events
            row["event_count"] = len(events)
            row["active_refresh_tokens"] = _coerce_count(
                count_row.get("active_refresh_tokens")
            )
            row["active_user_devices"] = _coerce_count(
                count_row.get("active_user_devices")
            )
            row.update(notification_counts)
            return row


async def list_stuck_account_deletion_requests(
    *,
    min_age_seconds: int,
    limit: int = 50,
) -> list[dict[str, Any]]:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select r.id::text as request_id,
                       r.subject_user_id::text as subject_user_id,
                       r.request_status::text as request_status,
                       r.requested_at,
                       max(e.created_at) as last_event_at,
                       extract(epoch from (now() - coalesce(max(e.created_at), r.requested_at)))::int
                         as stuck_seconds
                  from app.account_deletion_requests r
                  left join app.account_deletion_events e on e.request_id = r.id
                 where r.request_status = 'executing'::app.account_deletion_request_status
                   and not exists (
                     select 1
                       from app.account_deletion_events terminal
                      where terminal.request_id = r.id
                        and terminal.event_type in (
                          'execution_blocked'::app.account_deletion_event_type,
                          'execution_failed'::app.account_deletion_event_type,
                          'post_execution_verification_failed'::app.account_deletion_event_type,
                          'provider_auth_verification_failed'::app.account_deletion_event_type,
                          'execution_completed'::app.account_deletion_event_type,
                          'operator_recovery_completed'::app.account_deletion_event_type
                        )
                   )
                 group by r.id, r.subject_user_id, r.request_status, r.requested_at
                having now() - coalesce(max(e.created_at), r.requested_at)
                    >= (%s * interval '1 second')
                 order by coalesce(max(e.created_at), r.requested_at) asc
                 limit %s
                """,
                (max(1, int(min_age_seconds)), max(1, int(limit))),
            )
            return [dict(row) for row in await cur.fetchall()]


async def _count_media_assets_by_ids(cur: Any, media_asset_ids: list[str]) -> int:
    if not media_asset_ids:
        return 0
    await cur.execute(
        """
        select count(*)
        from app.media_assets
        where id = any(%s::uuid[])
        """,
        (media_asset_ids,),
    )
    row = await cur.fetchone()
    return _coerce_count(row["count"] if isinstance(row, dict) else row[0])


async def _count_media_pipeline_events_by_asset_ids(
    cur: Any,
    media_asset_ids: list[str],
) -> int:
    if not media_asset_ids:
        return 0
    await cur.execute(
        """
        select count(*)
        from app.media_pipeline_events
        where media_asset_id = any(%s::uuid[])
        """,
        (media_asset_ids,),
    )
    row = await cur.fetchone()
    return _coerce_count(row["count"] if isinstance(row, dict) else row[0])


async def _count_auth_events(cur: Any, user_id: str | UUID) -> dict[str, int]:
    await cur.execute(
        """
        select
          (select count(*) from app.auth_events where subject_user_id = %s)
            as subject_count,
          (select count(*) from app.auth_events where actor_user_id = %s)
            as actor_count
        """,
        (user_id, user_id),
    )
    row = dict(await cur.fetchone() or {})
    return {
        "subject": _coerce_count(row.get("subject_count")),
        "actor": _coerce_count(row.get("actor_count")),
    }


async def _count_commerce_retention_evidence(
    cur: Any,
    user_id: str | UUID,
) -> dict[str, int]:
    await cur.execute(
        """
        select
          (select count(*) from app.orders where user_id = %s) as orders,
          (
            select count(*)
            from app.payments p
            join app.orders o on o.id = p.order_id
            where o.user_id = %s
          ) as payments,
          (
            select count(*)
            from app.billing_logs
            where user_id = %s
          ) as billing_logs_by_user,
          (
            select count(*)
            from app.billing_logs bl
            join app.orders o on o.id = bl.related_order_id
            where o.user_id = %s
          ) as billing_logs_by_order,
          (
            select count(*)
            from app.stripe_customers
            where user_id = %s
          ) as stripe_customers
        """,
        (user_id, user_id, user_id, user_id, user_id),
    )
    row = dict(await cur.fetchone() or {})
    return {
        "orders": _coerce_count(row.get("orders")),
        "payments": _coerce_count(row.get("payments")),
        "billing_logs_by_user": _coerce_count(row.get("billing_logs_by_user")),
        "billing_logs_by_order": _coerce_count(row.get("billing_logs_by_order")),
        "stripe_customers": _coerce_count(row.get("stripe_customers")),
    }


async def _count_active_user_devices(cur: Any, user_id: str | UUID) -> int:
    await cur.execute(
        """
        select count(*) as active_user_devices
        from app.user_devices
        where user_id = %s
          and active = true
        """,
        (user_id,),
    )
    row = dict(await cur.fetchone() or {})
    return _coerce_count(row.get("active_user_devices"))


async def _count_active_notification_preferences(
    cur: Any,
    user_id: str | UUID,
) -> int:
    await cur.execute(
        """
        select count(*) as active_notification_preferences
        from app.notification_preferences
        where user_id = %s
          and (
            coalesce(push_enabled, false) = true
            or coalesce(in_app_enabled, false) = true
            or coalesce(email_enabled, false) = true
          )
        """,
        (user_id,),
    )
    row = dict(await cur.fetchone() or {})
    return _coerce_count(row.get("active_notification_preferences"))


async def _count_diploma_retention_evidence(cur: Any, user_id: str | UUID) -> dict[str, int]:
    counts: dict[str, int] = {}
    for surface, query in _DIPLOMA_RETENTION_QUERIES.items():
        await cur.execute(
            query.replace("select count(*)", "select count(*) as count_value", 1),
            (user_id,) * query.count("%s"),
        )
        row = await cur.fetchone()
        counts[surface] = int(row["count_value"])
    return counts


async def _account_deletion_course_families(conn: Any, user_id: str | UUID) -> list[str]:
    rows = await (await conn.execute(
        "select distinct family_id from ("
        "select c.course_group_id as family_id from app.course_enrollments e "
        "join app.courses c on c.id=e.course_id where e.user_id=%s "
        "union select unnest(family_ids) from app.course_achievement_input_events "
        "where subject_ids@>array[%s::uuid]) source order by family_id",
        (user_id, user_id),
    )).fetchall()
    return [str(row[0]) for row in rows]


async def _account_deletion_course_ids(conn: Any, user_id: str | UUID) -> list[str]:
    rows = await (await conn.execute(
        "select distinct course_id from app.course_enrollments where user_id=%s order by course_id",
        (user_id,),
    )).fetchall()
    return [str(row[0]) for row in rows]


class _AccountDeletionScopeChanged(Exception):
    """Discovery changed before any deletion write; release the whole transaction."""


def _retry_account_deletion_scope(execute):
    @wraps(execute)
    async def retry(*args, **kwargs):
        for attempt in range(3):
            try:
                return await execute(*args, **kwargs)
            except _AccountDeletionScopeChanged:
                # The pool context has rolled back and released every lock.
                # Only local discovery restarts; no provider action lives here.
                if attempt == 2:
                    raise errors.SerializationFailure(
                        "account deletion scope changed; retry transaction"
                    ) from None
    return retry


@_retry_account_deletion_scope
async def _open_connect_closure_cases_for_deletion(conn, user_id) -> int:
    from ..services import connect_account_service as connect

    opened = 0
    async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
        await cur.execute(
            "select id from app.connect_account_bindings where user_id=%s and closed_at is null order by bound_at, id",
            (user_id,),
        )
        bindings = [dict(row) for row in await cur.fetchall()]
    for binding in bindings:
        await connect.open_or_complement_case(
            conn, binding["id"], cause="account_closure", source_ref=str(user_id)
        )
        opened += 1
    return opened


async def execute_account_deletion_app_mutations(
    *,
    user_id: str | UUID,
    actor_user_id: str | UUID,
    request_reason: str,
    dry_run_digest: str,
    target_snapshot: dict[str, Any],
    anonymized_display_name: str,
    premium_access_relinquish_acknowledged: bool = False,
    membership_closure_mode: str | None = None,
    stripe_future_billing_blocked_subscription_id: str | None = None,
) -> dict[str, Any]:
    lifecycle_events: list[str] = []
    mutations_performed: list[str] = []
    premium_access_relinquish_acknowledgement = (
        _premium_access_relinquish_acknowledgement_metadata(
            premium_access_relinquish_acknowledged
        )
    )

    async with pool.connection() as conn:  # type: ignore[attr-defined]
        from . import course_achievements

        # Listing capture/restore takes the exclusive side before any identity
        # locks. Closure joins its shared side even while listing is dark.
        await conn.execute("select app.marketplace_listing_lock()")

        course_achievement_closure_required = await course_achievements.lock_protocol(conn=conn)
        subjects = sorted({str(user_id), str(actor_user_id)})
        await conn.execute(
            "select user_id from app.auth_subjects where user_id=any(%s::uuid[]) order by user_id for update",
            (subjects,),
        )
        await require_practice_bookings_finished(conn, user_id)
        families = await _account_deletion_course_families(conn, user_id)
        course_ids = await _account_deletion_course_ids(conn, user_id)
        # ADA keeps enrollments, so FK cascades cannot erase their operational
        # LC pairs. Serialize with lesson writers before reading active status
        # or deleting pairs, also while CRED is passive. Subject -> courses ->
        # families matches the canonical writers and never adds a late lock.
        await (await conn.execute(
            "select id from app.courses where id=any(%s::uuid[]) order by id for update",
            (course_ids,),
        )).fetchall()
        await course_achievements.prepare_mutation(
            conn=conn, subject_ids=subjects, family_ids=families,
        )
        if families != await _account_deletion_course_families(
            conn, user_id
        ) or course_ids != await _account_deletion_course_ids(conn, user_id):
            # If discovery became stale, release all locks and retry before
            # any ADA writes. Course family changes are not a product path.
            raise _AccountDeletionScopeChanged
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute("select app.assessment_lock_protocol()")
            await cur.execute(
                """
                select user_id::text, deletion_state::text
                from app.auth_subjects
                where user_id = %s
                for update
                """,
                (user_id,),
            )
            subject = await cur.fetchone()
            if subject is None:
                raise RuntimeError("account_deletion_subject_missing")
            if str(subject.get("deletion_state") or "") != "active":
                raise RuntimeError("account_deletion_subject_not_active")

            connect_cases = await _open_connect_closure_cases_for_deletion(conn, user_id)
            if connect_cases:
                mutations_performed.append("connect_closure_cases_opened_or_complemented")

            # Recheck after the subject lock: a checkout or provider operation
            # may have appeared since the user reviewed the deletion preview.
            await cur.execute("""SELECT exists(select 1 from app.orders where user_id=%s and status='pending'
                and metadata ? 'education_package_terms') OR exists(select 1 from app.education_membership_billing_operations
                where user_id=%s and state not in ('confirmed','superseded')) OR exists(
                select 1 from app.membership_billing_registry where user_id=%s and state<>'closed'
                and (cancel_intent=false or state in ('pending','unknown','manual_review'))) OR exists(
                select 1 from app.orders where user_id=%s and status in ('paid','refunded')
                and metadata ? 'education_billing_followup'
                and coalesce(metadata #>> '{education_billing_followup,state}','unknown')<>'complete') AS unresolved""",(user_id,user_id,user_id,user_id))
            if (await cur.fetchone())['unresolved']:
                raise RuntimeError('account_deletion_education_billing_unresolved')

            await cur.execute(
                """
                with personal_profile_media as (
                  select
                    media_asset_id,
                    'profile_media_placement'::text as proof_source
                  from app.profile_media_placements
                  where subject_user_id = %s
                  union
                  select
                    avatar_media_id,
                    'profile_avatar'::text as proof_source
                  from app.profiles
                  where user_id = %s
                    and avatar_media_id is not null
                  union
                  select
                    id,
                    'owner_user_id'::text as proof_source
                  from app.media_assets
                  where owner_user_id = %s
                    and purpose = 'profile_media'::app.media_purpose
                  union
                  select
                    s.media_asset_id,
                    'upload_session'::text as proof_source
                  from app.media_upload_sessions s
                  join app.media_assets ma on ma.id = s.media_asset_id
                  where s.owner_user_id = %s
                    and ma.purpose = 'profile_media'::app.media_purpose
                    and (
                      ma.owner_user_id is null
                      or ma.owner_user_id = s.owner_user_id
                    )
                )
                select
                  media_asset_id::text,
                  array_agg(distinct proof_source order by proof_source) as proof_sources
                from personal_profile_media
                where media_asset_id is not null
                group by media_asset_id
                order by media_asset_id
                """,
                (user_id, user_id, user_id, user_id),
            )
            target_media_rows = [dict(row) for row in await cur.fetchall()]
            target_media_asset_ids = [
                str(row["media_asset_id"]) for row in target_media_rows
            ]
            target_media_asset_proofs = {
                str(row["media_asset_id"]): [
                    str(source)
                    for source in list(row.get("proof_sources") or [])
                    if str(source or "").strip()
                ]
                for row in target_media_rows
            }
            target_media_asset_count_before = await _count_media_assets_by_ids(
                cur,
                target_media_asset_ids,
            )
            media_pipeline_event_count_before = (
                await _count_media_pipeline_events_by_asset_ids(
                    cur,
                    target_media_asset_ids,
                )
            )
            auth_event_counts_before = await _count_auth_events(cur, user_id)
            commerce_retention_counts_before = (
                await _count_commerce_retention_evidence(cur, user_id)
            )
            diploma_retention_counts_before = await _count_diploma_retention_evidence(cur, user_id)

            await cur.execute(
                """
                select count(*) as active_refresh_tokens
                from app.refresh_tokens
                where user_id = %s
                  and revoked_at is null
                  and rotated_at is null
                  and expires_at > now()
                """,
                (user_id,),
            )
            active_refresh_before_row = dict(await cur.fetchone() or {})
            active_refresh_tokens_before = _coerce_count(
                active_refresh_before_row.get("active_refresh_tokens")
            )

            await cur.execute(
                """
                insert into app.account_deletion_requests (
                    subject_user_id,
                    requested_by_user_id,
                    request_status,
                    request_reason,
                    target_auth_user_exists,
                    target_auth_subject_exists,
                    target_profile_exists,
                    metadata
                )
                values (
                    %s,
                    %s,
                    'executing'::app.account_deletion_request_status,
                    %s,
                    %s,
                    %s,
                    %s,
                    %s
                )
                returning id::text
                """,
                (
                    user_id,
                    actor_user_id,
                    request_reason,
                    bool(target_snapshot.get("auth_user_exists")),
                    bool(target_snapshot.get("auth_subject_exists")),
                    bool(target_snapshot.get("profile_exists")),
                    _jsonb(
                        {
                            "dry_run_digest": dry_run_digest,
                            "executor_mode": "disabled_by_default_substrate",
                            "premium_access_relinquish_acknowledgement": (
                                premium_access_relinquish_acknowledgement
                            ),
                        }
                    ),
                ),
            )
            request_row = await cur.fetchone()
            request_id = str(request_row["id"])

            await _append_account_deletion_event_with_cursor(
                cur,
                request_id=request_id,
                subject_user_id=user_id,
                actor_user_id=actor_user_id,
                event_type="execution_started",
                event_metadata={
                    "dry_run_digest": dry_run_digest,
                    "request_reason": request_reason,
                    "premium_access_relinquish_acknowledgement": (
                        premium_access_relinquish_acknowledgement
                    ),
                },
            )
            lifecycle_events.append("execution_started")

            relinquished_memberships: list[dict[str, Any]] = []
            if premium_access_relinquish_acknowledged:
                await cur.execute(
                    """
                    update app.memberships
                       set status = 'expired'::app.membership_status,
                           expires_at = now(),
                           ended_at = coalesce(ended_at, now()),
                           canceled_at = coalesce(canceled_at, now()),
                           updated_at = now()
                     where user_id = %s
                       and (status = 'canceled'::app.membership_status OR (
                           status='active' AND (provider_subscription_id IS NULL OR EXISTS(
                               select 1 from app.membership_billing_registry closed where closed.user_id=app.memberships.user_id
                               and closed.provider_subscription_id=app.memberships.provider_subscription_id and closed.state='closed'))
                           AND EXISTS(select 1 from app.education_membership_credits c where c.user_id=app.memberships.user_id)
                           AND NOT EXISTS(select 1 from app.membership_billing_registry r where r.user_id=app.memberships.user_id and r.state<>'closed')))
                       and expires_at is not null
                       and expires_at > now()
                    returning
                      membership_id::text,
                      source::text,
                      provider,
                      provider_customer_id is not null as has_provider_customer_id,
                      provider_subscription_id is not null as has_provider_subscription_id
                    """,
                    (user_id,),
                )
                relinquished_memberships = [
                    dict(row) for row in await cur.fetchall()
                ]
                if relinquished_memberships:
                    await _append_account_deletion_event_with_cursor(
                        cur,
                        request_id=request_id,
                        subject_user_id=user_id,
                        actor_user_id=actor_user_id,
                        event_type="billing_resolution_completed",
                        event_metadata={
                            "dry_run_digest": dry_run_digest,
                            "premium_access_relinquished": True,
                            "relinquish_reason": "canceled_active_until_expiry",
                            "remaining_access_revoked": True,
                            "membership_count": len(relinquished_memberships),
                            "memberships": relinquished_memberships,
                            "scope": list(
                                _PREMIUM_ACCESS_RELINQUISH_ACKNOWLEDGEMENT_SCOPE
                            ),
                        },
                    )
                    lifecycle_events.append("billing_resolution_completed")
                    mutations_performed.append("membership_access_expired")

            retired_for_deletion: list[dict[str, Any]] = []
            membership_retirement_audit_rows = 0
            await cur.execute(
                """
                select
                  membership_id::text,
                  status::text,
                  source::text,
                  provider,
                  provider_subscription_id,
                  provider_customer_id is not null as has_provider_customer_id,
                  effective_at,
                  expires_at,
                  canceled_at,
                  ended_at
                from app.memberships
                where user_id = %s
                  and status = 'active'::app.membership_status
                  and (expires_at is null or expires_at > now())
                for update
                """,
                (user_id,),
            )
            open_membership = dict(await cur.fetchone() or {})
            if open_membership and str(open_membership.get("source") or "") != "free":
                open_source = str(open_membership.get("source") or "").strip().lower()
                open_provider = str(open_membership.get("provider") or "").strip().lower()
                open_subscription_id = str(
                    open_membership.get("provider_subscription_id") or ""
                ).strip() or None
                confirmed_subscription_id = str(
                    stripe_future_billing_blocked_subscription_id or ""
                ).strip() or None
                if open_source in GRANTED_MEMBERSHIP_SOURCES and open_subscription_id is None:
                    closure_reason = "granted_membership_retired_for_deletion"
                elif (
                    open_source == "purchase"
                    and confirmed_subscription_id is not None
                    and open_provider in {"", "stripe"}
                    and open_subscription_id in {None, confirmed_subscription_id}
                ):
                    closure_reason = "stripe_renewal_stopped_access_relinquished"
                else:
                    raise MembershipClosureUnresolved(
                        f"membership_closure_unresolved:{open_source or 'unknown'}"
                    )
                if not premium_access_relinquish_acknowledged:
                    raise MembershipClosureUnresolved(
                        "premium_access_relinquish_acknowledgement_required"
                    )
                retired_at = datetime.now(timezone.utc)
                await cur.execute(
                    """
                    update app.memberships
                       set status = 'expired'::app.membership_status,
                           expires_at = %s,
                           ended_at = coalesce(ended_at, %s),
                           canceled_at = coalesce(canceled_at, %s),
                           updated_at = now()
                     where user_id = %s
                       and membership_id = %s::uuid
                       and status = 'active'::app.membership_status
                    returning
                      membership_id::text,
                      source::text,
                      provider,
                      provider_customer_id is not null as has_provider_customer_id,
                      provider_subscription_id is not null as has_provider_subscription_id
                    """,
                    (
                        retired_at,
                        retired_at,
                        retired_at,
                        user_id,
                        open_membership["membership_id"],
                    ),
                )
                retired_for_deletion = [dict(row) for row in await cur.fetchall()]
                if not retired_for_deletion:
                    raise RuntimeError("account_deletion_membership_retirement_failed")
                from ..services.operator_membership_repair_service import (
                    membership_retirement_audit_info,
                )

                await membership_support.insert_billing_log(
                    user_id=str(user_id),
                    step=ACCOUNT_DELETION_MEMBERSHIP_AUDIT_STEP,
                    info=membership_retirement_audit_info(
                        membership=open_membership,
                        repair_reason=request_reason,
                        expected_source=open_source,
                        retired_at=retired_at,
                        operator_path="account_deletion_executor",
                        closure_reason=closure_reason,
                        stripe_renewal_stopped=(
                            closure_reason == "stripe_renewal_stopped_access_relinquished"
                        ),
                        planned_closure_mode=membership_closure_mode,
                    ),
                    conn=conn,
                )
                membership_retirement_audit_rows = 1
                # The audit row is new retained evidence, not lost evidence:
                # the verifier compares exact commerce counts, so the
                # before-image moves with it.
                commerce_retention_counts_before["billing_logs_by_user"] += 1
                await _append_account_deletion_event_with_cursor(
                    cur,
                    request_id=request_id,
                    subject_user_id=user_id,
                    actor_user_id=actor_user_id,
                    event_type="billing_resolution_completed",
                    event_metadata={
                        "dry_run_digest": dry_run_digest,
                        "premium_access_relinquished": True,
                        "relinquish_reason": closure_reason,
                        "remaining_access_revoked": True,
                        "membership_count": len(retired_for_deletion),
                        "memberships": retired_for_deletion,
                        "scope": list(_PREMIUM_ACCESS_RELINQUISH_ACKNOWLEDGEMENT_SCOPE),
                        "stripe_renewal_stopped": (
                            closure_reason == "stripe_renewal_stopped_access_relinquished"
                        ),
                        "membership_retirement_audit_step": (
                            ACCOUNT_DELETION_MEMBERSHIP_AUDIT_STEP
                        ),
                        "planned_closure_mode": membership_closure_mode,
                    },
                )
                lifecycle_events.append("billing_resolution_completed")
                if "membership_access_expired" not in mutations_performed:
                    mutations_performed.append("membership_access_expired")
                mutations_performed.append("membership_retirement_audit_logged")
                relinquished_memberships = [*relinquished_memberships, *retired_for_deletion]

            await cur.execute(
                """
                update app.memberships
                   set status = 'expired'::app.membership_status,
                       expires_at = now(),
                       ended_at = coalesce(ended_at, now()),
                       updated_at = now()
                 where user_id = %s
                   and status = 'past_due'::app.membership_status
                returning
                  membership_id::text,
                  source::text,
                  provider,
                  provider_customer_id is not null as has_provider_customer_id,
                  provider_subscription_id is not null as has_provider_subscription_id,
                  'past_due'::text as previous_status
                """,
                (user_id,),
            )
            past_due_memberships_closed = [
                dict(row) for row in await cur.fetchall()
            ]
            if past_due_memberships_closed:
                await _append_account_deletion_event_with_cursor(
                    cur,
                    request_id=request_id,
                    subject_user_id=user_id,
                    actor_user_id=actor_user_id,
                    event_type="billing_resolution_completed",
                    event_metadata={
                        "dry_run_digest": dry_run_digest,
                        "membership_access_closed_for_deletion": True,
                        "membership_count": len(past_due_memberships_closed),
                        "memberships": past_due_memberships_closed,
                        "reason": "past_due_inactive_access_account_deletion",
                        "access_already_inactive": True,
                    },
                )
                lifecycle_events.append("billing_resolution_completed")
                mutations_performed.append("membership_past_due_access_closed")

            await cur.execute(
                """
                update app.auth_subjects
                   set deletion_state = 'deletion_requested'::app.auth_subject_deletion_state,
                       deletion_requested_at = coalesce(deletion_requested_at, now()),
                       deletion_reason = %s,
                       deletion_review_required = false,
                       updated_at = now()
                 where user_id = %s
                   and deletion_state = 'active'::app.auth_subject_deletion_state
                returning user_id::text
                """,
                (request_reason, user_id),
            )
            deletion_requested_rows = await cur.fetchall()
            if not deletion_requested_rows:
                raise RuntimeError("account_deletion_request_state_failed")
            mutations_performed.append("auth_subject_deletion_requested")

            await cur.execute(
                """
                update app.refresh_tokens
                   set revoked_at = coalesce(revoked_at, now())
                 where user_id = %s
                   and revoked_at is null
                returning jti
                """,
                (user_id,),
            )
            revoked_tokens = await cur.fetchall()
            revoked_count = len(revoked_tokens)
            active_user_devices_before = await _count_active_user_devices(cur, user_id)
            await cur.execute(
                """
                update app.user_devices
                   set active = false
                 where user_id = %s
                   and active = true
                returning id::text
                """,
                (user_id,),
            )
            deactivated_devices = await cur.fetchall()
            deactivated_device_count = len(deactivated_devices)
            await _append_account_deletion_event_with_cursor(
                cur,
                request_id=request_id,
                subject_user_id=user_id,
                actor_user_id=actor_user_id,
                event_type="refresh_tokens_revoked",
                event_metadata={
                    "dry_run_digest": dry_run_digest,
                    "revoked_count": revoked_count,
                    "active_before": active_refresh_tokens_before,
                    "device_invalidation": {
                        "active_before": active_user_devices_before,
                        "deactivated_count": deactivated_device_count,
                    },
                },
            )
            lifecycle_events.append("refresh_tokens_revoked")
            mutations_performed.append("refresh_tokens_revoked")
            if deactivated_device_count:
                mutations_performed.append("user_devices_deactivated")

            await _append_account_deletion_event_with_cursor(
                cur,
                request_id=request_id,
                subject_user_id=user_id,
                actor_user_id=actor_user_id,
                event_type="device_invalidation_completed",
                event_metadata={
                    "dry_run_digest": dry_run_digest,
                    "active_before": active_user_devices_before,
                    "deactivated_count": deactivated_device_count,
                },
            )
            lifecycle_events.append("device_invalidation_completed")

            notification_suppression = (
                await _suppress_account_deletion_notifications_with_cursor(cur, user_id)
            )
            await _append_account_deletion_event_with_cursor(
                cur,
                request_id=request_id,
                subject_user_id=user_id,
                actor_user_id=actor_user_id,
                event_type="notification_delivery_suppressed",
                event_metadata={
                    "dry_run_digest": dry_run_digest,
                    **notification_suppression,
                },
            )
            lifecycle_events.append("notification_delivery_suppressed")
            if (
                notification_suppression["suppressed_notification_deliveries"]
                or notification_suppression["suppressed_push_device_deliveries"]
            ):
                mutations_performed.append("notification_deliveries_suppressed")

            await cur.execute(
                """
                update app.notification_preferences
                   set push_enabled = false,
                       in_app_enabled = false,
                       email_enabled = false,
                       updated_at = now()
                 where user_id = %s
                   and (
                     coalesce(push_enabled, false) = true
                     or coalesce(in_app_enabled, false) = true
                     or coalesce(email_enabled, false) = true
                   )
                returning user_id::text
                """,
                (user_id,),
            )
            disabled_notification_preferences = await cur.fetchall()
            disabled_notification_preference_count = len(
                disabled_notification_preferences
            )
            await _append_account_deletion_event_with_cursor(
                cur,
                request_id=request_id,
                subject_user_id=user_id,
                actor_user_id=actor_user_id,
                event_type="notifications_suppressed",
                event_metadata={
                    "dry_run_digest": dry_run_digest,
                    "notification_preferences_disabled": True,
                    "suppression_surface": "notification_preferences",
                    "disabled_count": disabled_notification_preference_count,
                },
            )
            lifecycle_events.append("notifications_suppressed")
            if disabled_notification_preference_count:
                mutations_performed.append("notification_preferences_disabled")

            await cur.execute(
                """
                delete from app.profile_media_placements
                where subject_user_id = %s
                returning media_asset_id::text
                """,
                (user_id,),
            )
            detached_media_asset_ids = sorted(
                {str(row["media_asset_id"]) for row in await cur.fetchall()}
            )
            await _append_account_deletion_event_with_cursor(
                cur,
                request_id=request_id,
                subject_user_id=user_id,
                actor_user_id=actor_user_id,
                event_type="profile_media_detached",
                event_metadata={
                    "dry_run_digest": dry_run_digest,
                    "detached_count": len(detached_media_asset_ids),
                },
            )
            lifecycle_events.append("profile_media_detached")
            mutations_performed.append("profile_media_placements_detached")

            await cur.execute(
                """
                delete from app.credential_visibility
                where user_id = %s
                returning user_id::text
                """,
                (user_id,),
            )
            credential_visibility_deleted_count = len(await cur.fetchall())
            await cur.execute(
                """
                insert into app.credential_events (credential_id, event, actor, reason)
                select c.id, 'anonymized'::app.credential_event_kind, %s::uuid, %s
                  from app.credentials c
                 where c.user_id = %s
                returning credential_id::text
                """,
                (actor_user_id, request_reason, user_id),
            )
            anonymized_credential_ids = sorted(
                {str(row["credential_id"]) for row in await cur.fetchall()}
            )
            lifecycle_events.append("credentials_anonymized")
            if credential_visibility_deleted_count:
                mutations_performed.append("credential_visibility_deleted")
            if anonymized_credential_ids:
                mutations_performed.append("credential_events_anonymized")

            # The public teacher projection is personal data too: unpublished
            # and its short bio cleared in the same act as the profile
            # (deactivation contract §14, Teacher Identity row). Blocks stay
            # invisible behind `published = false`; media is governed by the
            # media dependency gate.
            await cur.execute(
                """
                update app.teacher_identities
                   set published = false,
                       short_bio = '',
                       updated_at = clock_timestamp()
                 where teacher_id = %s
                   and (published or short_bio <> '')
                returning teacher_id::text
                """,
                (user_id,),
            )
            teacher_identity_unpublished_count = len(await cur.fetchall())
            if teacher_identity_unpublished_count:
                mutations_performed.append("teacher_identity_unpublished")

            await cur.execute(
                """
                update app.profiles
                   set display_name = %s,
                       bio = null,
                       avatar_media_id = null,
                       deletion_state = 'anonymized'::app.profile_deletion_state,
                       anonymized_at = coalesce(anonymized_at, now()),
                       anonymization_reason = %s,
                       anonymized_display_name = %s,
                       updated_at = now()
                 where user_id = %s
                returning user_id::text
                """,
                (
                    anonymized_display_name,
                    request_reason,
                    anonymized_display_name,
                    user_id,
                ),
            )
            profile_rows = await cur.fetchall()
            profile_anonymized = bool(profile_rows)
            await _append_account_deletion_event_with_cursor(
                cur,
                request_id=request_id,
                subject_user_id=user_id,
                actor_user_id=actor_user_id,
                event_type="profile_anonymized",
                event_metadata={
                    "dry_run_digest": dry_run_digest,
                    "profile_anonymized": profile_anonymized,
                    "credential_visibility_deleted_count": credential_visibility_deleted_count,
                    "credentials_anonymized_count": len(anonymized_credential_ids),
                    "credentials_retained": True,
                },
            )
            lifecycle_events.append("profile_anonymized")
            if profile_anonymized:
                mutations_performed.append("profile_anonymized")

            # Remove the address from login, email joins and exports after account deletion.
            await cur.execute(
                """
                update app.auth_subjects
                   set deletion_state = 'tombstoned'::app.auth_subject_deletion_state,
                       deletion_requested_at = coalesce(deletion_requested_at, now()),
                       tombstoned_at = coalesce(tombstoned_at, now()),
                       email = null,
                       deletion_reason = %s,
                       deletion_review_required = false,
                       updated_at = now()
                 where user_id = %s
                   and deletion_state = 'deletion_requested'::app.auth_subject_deletion_state
                returning user_id::text
                """,
                (request_reason, user_id),
            )
            subject_rows = await cur.fetchall()
            if not subject_rows:
                raise RuntimeError("account_deletion_subject_tombstone_failed")
            mutations_performed.append("auth_subject_email_cleared")
            await cur.execute(
                "delete from app.living_course_prospective_access p "
                "using app.course_enrollments ce "
                "where ce.id=p.enrollment_id and ce.user_id=%s "
                "returning p.enrollment_id,p.lesson_id",
                (user_id,),
            )
            prospective_access_deleted_count = len(await cur.fetchall())
            if prospective_access_deleted_count:
                mutations_performed.append("living_course_prospective_access_deleted")
            await cur.execute(
                """
                delete from app.membership_tier_elections
                where user_id = %s
                returning user_id
                """,
                (user_id,),
            )
            tier_elections_deleted_count = len(await cur.fetchall())
            if tier_elections_deleted_count:
                mutations_performed.append("membership_tier_elections_deleted")
            await cur.execute(
                "delete from app.marketing_attribution where user_id = %s",
                (user_id,),
            )
            mutations_performed.append("marketing_attribution_deleted")
            await cur.execute("set local app.account_deletion_context = 'on'")
            await cur.execute(
                """
                delete from app.marketing_consent_decisions
                where user_id = %s
                returning id
                """,
                (user_id,),
            )
            consent_decisions_deleted_count = len(await cur.fetchall())
            await cur.execute("set local app.account_deletion_context = 'off'")
            if consent_decisions_deleted_count:
                mutations_performed.append("marketing_consent_decisions_deleted")
            await _append_account_deletion_event_with_cursor(
                cur,
                request_id=request_id,
                subject_user_id=user_id,
                actor_user_id=actor_user_id,
                event_type="app_subject_tombstoned",
                event_metadata={
                    "dry_run_digest": dry_run_digest,
                    # The operator's later retry must compare against these
                    # original facts, not manufacture a new before-image after
                    # the account has already closed. This receipt commits with
                    # the tombstone and the deferred CRED closure event.
                    "diploma_verification_v1": {
                        "retention_counts_before": diploma_retention_counts_before,
                        "course_achievement_closure_required": course_achievement_closure_required,
                    },
                    "living_course_prospective_access_deleted_count": prospective_access_deleted_count,
                    "living_course_prospective_access_disposition": "hard-delete-safe",
                    "membership_tier_elections_deleted_count": tier_elections_deleted_count,
                    "membership_tier_elections_disposition": "hard-delete-safe",
                    "membership_tier_elections_authority": "ADA-TIER-ELECTION-ERASURE-2026-09-09-v1",
                    "marketing_consent_decisions_deleted_count": (
                        consent_decisions_deleted_count
                    ),
                    "marketing_consent_decisions_disposition": "hard-delete-safe",
                    "marketing_consent_decisions_authority": (
                        "MKT-02-CONSENT-LEDGER-2026-09-14-v1"
                    ),
                    "auth_subject_email_cleared": True,
                    "teacher_identity_unpublished_count": teacher_identity_unpublished_count,
                    "membership_retired_for_deletion_count": len(retired_for_deletion),
                    "membership_retirement_audit_rows": membership_retirement_audit_rows,
                    "membership_closure_authority": "ADA-MEMBERSHIP-CLOSURE-2026-11-03-v1",
                },
            )
            lifecycle_events.append("app_subject_tombstoned")
            mutations_performed.append("auth_subject_tombstoned")

            await conn.commit()

    # Only a committed cutoff can wake M11. Its durable sweep also recovers a
    # process crash between this commit and the in-process wakeup.
    from ..services import practice_report_purge_worker, seller_listing_lifecycle_worker
    practice_report_purge_worker.wakeup()
    seller_listing_lifecycle_worker.wakeup()

    return {
        "request_id": request_id,
        "lifecycle_events": lifecycle_events,
        "mutations_performed": mutations_performed,
        "living_course_prospective_access_deleted_count": prospective_access_deleted_count,
        "membership_tier_elections_deleted_count": tier_elections_deleted_count,
        "marketing_consent_decisions_deleted_count": consent_decisions_deleted_count,
        "credential_visibility_deleted_count": credential_visibility_deleted_count,
        "credential_events_anonymized_count": len(anonymized_credential_ids),
        "deletes_performed": bool(
            tier_elections_deleted_count
            or consent_decisions_deleted_count
            or credential_visibility_deleted_count
            or prospective_access_deleted_count
        ),
        "target_media_asset_ids": target_media_asset_ids,
        "target_media_asset_proofs": target_media_asset_proofs,
        "detached_media_asset_ids": detached_media_asset_ids,
        "target_media_asset_count_before": target_media_asset_count_before,
        "media_pipeline_event_count_before": media_pipeline_event_count_before,
        "auth_events_subject_count_before": auth_event_counts_before["subject"],
        "auth_events_actor_count_before": auth_event_counts_before["actor"],
        "commerce_retention_counts_before": commerce_retention_counts_before,
        "diploma_retention_counts_before": diploma_retention_counts_before,
        "course_achievement_closure_required": course_achievement_closure_required,
        "premium_access_relinquished_memberships": relinquished_memberships,
        "membership_retired_for_deletion": retired_for_deletion,
        "membership_retirement_audit_rows": membership_retirement_audit_rows,
        "teacher_identity_unpublished_count": teacher_identity_unpublished_count,
        "auth_subject_email_cleared": True,
        "past_due_memberships_closed_for_deletion": past_due_memberships_closed,
        "membership_access_closed_memberships": [
            *relinquished_memberships,
            *past_due_memberships_closed,
        ],
        "refresh_tokens_revoked": revoked_count,
        "active_refresh_tokens_before": active_refresh_tokens_before,
        "active_user_devices_before": active_user_devices_before,
        "user_devices_deactivated": deactivated_device_count,
        "notification_preferences_disabled": disabled_notification_preference_count,
        "notification_suppression": notification_suppression,
        "profile_anonymized": profile_anonymized,
        "subject_tombstoned": True,
    }


async def _storage_references_preserved(
    storage_reference_pairs: list[tuple[str, str]],
) -> bool:
    if not storage_reference_pairs:
        return True
    details, available = await storage_objects.fetch_storage_object_details(
        storage_reference_pairs
    )
    if not available:
        return False
    return all(bool((details.get(pair) or {}).get("exists")) for pair in storage_reference_pairs)


async def verify_account_deletion_diploma_recovery(*, request_id: str | UUID) -> dict[str, Any]:
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("""select subject_user_id from app.account_deletion_requests
                where id=%s""", (request_id,))
            request = await cur.fetchone()
            if request is None:
                raise RuntimeError("account_deletion_request_missing")
            user_id = request["subject_user_id"]
            await cur.execute("""select event_metadata->'diploma_verification_v1' as receipt
                from app.account_deletion_events where request_id=%s and subject_user_id=%s
                  and event_type='app_subject_tombstoned'""", (request_id, user_id))
            rows = await cur.fetchall()
            receipt = rows[0]["receipt"] if len(rows) == 1 else None
            expected = receipt.get("retention_counts_before") if isinstance(receipt, dict) else None
            required = receipt.get("course_achievement_closure_required") if isinstance(receipt, dict) else None
            receipt_valid = (isinstance(expected, dict) and set(expected) == DIPLOMA_RETENTION_SURFACES
                             and all(type(value) is int and value >= 0 for value in expected.values())
                             and type(required) is bool)
            actual = await _count_diploma_retention_evidence(cur, user_id)
            await cur.execute("""
                select
                  (select count(*) from app.course_achievement_input_events e
                   cross join lateral jsonb_array_elements(e.source_changes) fact
                   where fact->>'kind'='subject_closed' and fact->>'user_id'=%s) as closure_count,
                  (select count(*) from app.notification_deliveries d
                   join app.notifications n on n.id=d.notification_id
                   where n.user_id=%s and d.email_protocol_version=1
                     and d.email_envelope is not null) as email_envelopes_remaining,
                  (select count(*) from app.living_course_prospective_access p
                   join app.course_enrollments ce on ce.id=p.enrollment_id
                   where ce.user_id=%s) as living_course_prospective_access_remaining
            """, (str(user_id), user_id, user_id))
            boundary = dict(await cur.fetchone() or {})
    preserved = receipt_valid and all(actual.get(key, -1) >= value for key, value in expected.items())
    count = boundary.get("closure_count")
    closure_proven = receipt_valid and count is not None and (int(count) == 1 if required else int(count) <= 1)
    envelopes = boundary.get("email_envelopes_remaining")
    envelope_erased = envelopes is not None and int(envelopes) == 0
    prospective_remaining = boundary.get("living_course_prospective_access_remaining")
    prospective_erased = prospective_remaining is not None and int(prospective_remaining) == 0
    failures = []
    if not preserved:
        failures.append("diploma_evidence_not_preserved")
    if not closure_proven:
        failures.append("course_achievement_closure_not_proven")
    if not envelope_erased:
        failures.append("notification_email_envelope_erasure_not_proven")
    if not prospective_erased:
        failures.append("living_course_prospective_access_erasure_not_proven")
    return {"verified": not failures, "failures": failures, "original_receipt_valid": receipt_valid,
            "review_required": None if receipt_valid else "original_diploma_verification_receipt_missing_or_invalid",
            "diploma_evidence_preserved": preserved, "course_achievement_closure_proven": closure_proven,
            "notification_email_envelope_erased": envelope_erased,
            "living_course_prospective_access_remaining": prospective_remaining}


async def verify_account_deletion_execution(
    *,
    user_id: str | UUID,
    target_media_asset_ids: list[str],
    expected_media_asset_count: int,
    expected_auth_events_subject_count: int,
    expected_auth_events_actor_count: int,
    expected_media_pipeline_event_count: int,
    expected_profile_exists: bool,
    storage_reference_pairs: list[tuple[str, str]],
    provider_auth_disabled: bool | None,
    provider_auth_verified: bool | None = None,
    expected_commerce_retention_counts: dict[str, int] | None = None,
    expected_diploma_retention_counts: dict[str, int] | None = None,
    expected_course_achievement_closure: bool | None = None,
    expected_premium_relinquished_membership_count: int = 0,
    expected_membership_access_closed_count: int = 0,
    expected_subject_email_cleared: bool = False,
) -> dict[str, Any]:
    async with pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                select
                  a.deletion_state::text as subject_deletion_state,
                  a.tombstoned_at as subject_tombstoned_at,
                  a.email is null as subject_email_cleared,
                  (
                    select count(*) from app.teacher_identities ti
                    where ti.teacher_id = a.user_id
                      and (ti.published or ti.short_bio <> '')
                  ) as teacher_identity_personal_remaining,
                  p.user_id is not null as profile_exists,
                  p.deletion_state::text as profile_deletion_state,
                  p.anonymized_at as profile_anonymized_at,
                  p.display_name as profile_display_name,
                  p.avatar_media_id as profile_avatar_media_id,
                  (
                    select count(*)
                    from app.refresh_tokens rt
                    where rt.user_id = %s
                      and rt.revoked_at is null
                      and rt.rotated_at is null
                      and rt.expires_at > now()
                  ) as active_refresh_tokens,
                  (
                    select count(*)
                    from app.profile_media_placements pmp
                    where pmp.subject_user_id = %s
                  ) as profile_media_placements,
                  (
                    select count(*)
                    from app.user_devices ud
                    where ud.user_id = %s
                      and ud.active = true
                  ) as active_user_devices,
                  (
                    select count(*)
                    from app.membership_tier_elections e
                    where e.user_id = %s
                  ) as membership_tier_elections_remaining,
                  (
                    select count(*)
                    from app.marketing_consent_decisions mcd
                    where mcd.user_id = %s
                  ) as marketing_consent_decisions_remaining,
                  (
                    select count(*) from app.marketing_attribution ma
                    where ma.user_id = %s
                  ) as marketing_attribution_remaining,
                  (
                    select count(*) from app.credential_visibility cv
                    where cv.user_id = %s
                  ) as credential_visibility_remaining
                from app.auth_subjects a
                left join app.profiles p on p.user_id = a.user_id
                where a.user_id = %s
                limit 1
                """,
                (user_id, user_id, user_id, user_id, user_id, user_id, user_id, user_id),
            )
            row = dict(await cur.fetchone() or {})
            notification_counts = await _count_pending_notification_work_with_cursor(
                cur,
                user_id,
            )
            media_asset_count = await _count_media_assets_by_ids(
                cur,
                [str(media_asset_id) for media_asset_id in target_media_asset_ids],
            )
            media_pipeline_event_count = (
                await _count_media_pipeline_events_by_asset_ids(
                    cur,
                    [str(media_asset_id) for media_asset_id in target_media_asset_ids],
                )
            )
            auth_event_counts = await _count_auth_events(cur, user_id)
            commerce_retention_counts = await _count_commerce_retention_evidence(
                cur,
                user_id,
            )
            active_notification_preferences = (
                await _count_active_notification_preferences(cur, user_id)
            )
            diploma_retention_counts = await _count_diploma_retention_evidence(cur, user_id)
            await cur.execute("""
                select
                  (select enforced_at from app.course_achievement_protocol_control where id=1) as enforced_at,
                  (select count(*) from app.course_achievement_input_events e
                   cross join lateral jsonb_array_elements(e.source_changes) f
                   where f->>'kind'='subject_closed' and f->>'user_id'=%s) as closure_count,
                  (select count(*) from app.notification_deliveries d
                   join app.notifications n on n.id=d.notification_id
                   where n.user_id=%s and d.email_protocol_version=1
                     and d.email_envelope is not null) as email_envelopes_remaining,
                  (select count(*) from app.living_course_prospective_access p
                   join app.course_enrollments ce on ce.id=p.enrollment_id
                   where ce.user_id=%s) as living_course_prospective_access_remaining
            """, (str(user_id), user_id, user_id))
            diploma_boundary = dict(await cur.fetchone() or {})

            await cur.execute(
                """
                select count(*) as relinquished_memberships
                from app.memberships
                where user_id = %s
                  and status = 'expired'::app.membership_status
                  and ended_at is not null
                """,
                (user_id,),
            )
            relinquished_row = dict(await cur.fetchone() or {})
            relinquished_memberships = _coerce_count(
                relinquished_row.get("relinquished_memberships")
            )

    storage_references_preserved = await _storage_references_preserved(
        storage_reference_pairs
    )
    subject_tombstoned = (
        row.get("subject_deletion_state") == "tombstoned"
        and row.get("subject_tombstoned_at") is not None
    )
    if expected_profile_exists:
        profile_anonymized = (
            row.get("profile_deletion_state") == "anonymized"
            and row.get("profile_anonymized_at") is not None
            and not row.get("profile_avatar_media_id")
        )
    else:
        profile_anonymized = True
    active_refresh_tokens = _coerce_count(row.get("active_refresh_tokens"))
    tier_elections_remaining = row.get("membership_tier_elections_remaining")
    consent_decisions_remaining = row.get(
        "marketing_consent_decisions_remaining"
    )
    attribution_remaining = row.get("marketing_attribution_remaining")
    credential_visibility_remaining = row.get("credential_visibility_remaining")
    profile_media_placements = _coerce_count(row.get("profile_media_placements"))
    active_user_devices = _coerce_count(row.get("active_user_devices"))
    pending_notification_deliveries = notification_counts[
        "pending_notification_deliveries"
    ]
    pending_push_device_deliveries = notification_counts[
        "pending_push_device_deliveries"
    ]
    media_assets_preserved = media_asset_count == expected_media_asset_count
    auth_events_preserved = (
        auth_event_counts["subject"] == expected_auth_events_subject_count
        and auth_event_counts["actor"] == expected_auth_events_actor_count
    )
    expected_commerce = dict(expected_commerce_retention_counts or {})
    commerce_evidence_preserved = all(
        commerce_retention_counts.get(key) == int(expected)
        for key, expected in expected_commerce.items()
    )
    premium_access_relinquished = (
        expected_premium_relinquished_membership_count <= 0
        or relinquished_memberships >= expected_premium_relinquished_membership_count
    )
    membership_access_closed = (
        expected_membership_access_closed_count <= 0
        or relinquished_memberships >= expected_membership_access_closed_count
    )
    media_pipeline_events_preserved = (
        media_pipeline_event_count == expected_media_pipeline_event_count
    )

    expected_diploma = dict(expected_diploma_retention_counts or {})
    # New immutable closure, delayed achievement or provider-receipt rows may
    # legitimately append after the before-image. No retained row may vanish.
    diploma_evidence_preserved = all(
        diploma_retention_counts.get(key, -1) >= int(expected)
        for key, expected in expected_diploma.items()
    )
    enforced_at = diploma_boundary.get("enforced_at")
    closed_at = row.get("subject_tombstoned_at")
    closure_count = int(diploma_boundary.get("closure_count") or 0)
    # Old tombstones from before activation have no invented closure event.
    closure_required = (
        expected_course_achievement_closure
        if expected_course_achievement_closure is not None
        else enforced_at is not None and closed_at is not None and closed_at >= enforced_at
    )
    closure_proven = closure_count == 1 if closure_required else closure_count <= 1
    email_envelopes_remaining = diploma_boundary.get("email_envelopes_remaining")
    prospective_remaining = diploma_boundary.get("living_course_prospective_access_remaining")
    failures: list[str] = []
    if not diploma_evidence_preserved:
        failures.append("diploma_evidence_not_preserved")
    if not closure_proven:
        failures.append("course_achievement_closure_not_proven")
    if email_envelopes_remaining is None or int(email_envelopes_remaining) != 0:
        failures.append("notification_email_envelope_erasure_not_proven")
    if prospective_remaining is None or int(prospective_remaining) != 0:
        failures.append("living_course_prospective_access_erasure_not_proven")
    if not subject_tombstoned:
        failures.append("subject_tombstone_not_proven")
    if not profile_anonymized:
        failures.append("profile_anonymization_not_proven")
    if active_refresh_tokens != 0:
        failures.append("active_refresh_tokens_remain")
    if tier_elections_remaining is None:
        failures.append("membership_tier_election_erasure_not_proven")
    elif int(tier_elections_remaining) != 0:
        failures.append("membership_tier_elections_remain")
    if consent_decisions_remaining is None:
        failures.append("marketing_consent_decision_erasure_not_proven")
    elif int(consent_decisions_remaining) != 0:
        failures.append("marketing_consent_decisions_remain")
    if credential_visibility_remaining is None:
        failures.append("credential_visibility_erasure_not_proven")
    elif int(credential_visibility_remaining) != 0:
        failures.append("credential_visibility_remains")
    if attribution_remaining is None or attribution_remaining != 0:
        failures.append("marketing_attribution_erasure_not_proven")
    teacher_identity_personal_remaining = row.get("teacher_identity_personal_remaining")
    if teacher_identity_personal_remaining is None:
        failures.append("teacher_identity_anonymization_not_proven")
    elif int(teacher_identity_personal_remaining) != 0:
        failures.append("teacher_identity_personal_projection_remains")
    subject_email_cleared = row.get("subject_email_cleared")
    if expected_subject_email_cleared and subject_email_cleared is not True:
        failures.append("subject_email_not_cleared")
    if profile_media_placements != 0:
        failures.append("profile_media_placements_remain")
    if active_user_devices != 0:
        failures.append("active_user_devices_remain")
    if pending_notification_deliveries != 0:
        failures.append("pending_notification_deliveries_remain")
    if pending_push_device_deliveries != 0:
        failures.append("pending_push_device_deliveries_remain")
    if active_notification_preferences != 0:
        failures.append("active_notification_preferences_remain")
    if not media_assets_preserved:
        failures.append("media_assets_not_preserved")
    if not storage_references_preserved:
        failures.append("storage_references_not_preserved")
    if not auth_events_preserved:
        failures.append("auth_events_not_preserved")
    if not commerce_evidence_preserved:
        failures.append("commerce_evidence_not_preserved")
    if not premium_access_relinquished:
        failures.append("premium_access_relinquish_not_proven")
    if not membership_access_closed:
        failures.append("membership_access_closure_not_proven")
    if not media_pipeline_events_preserved:
        failures.append("media_pipeline_events_not_preserved")
    if provider_auth_disabled is False:
        failures.append("provider_auth_disable_not_proven")
    if provider_auth_verified is False:
        failures.append("provider_auth_verification_not_proven")

    return {
        "subject_tombstoned": subject_tombstoned,
        "subject_email_cleared": subject_email_cleared,
        "teacher_identity_personal_remaining": teacher_identity_personal_remaining,
        "membership_tier_elections_remaining": tier_elections_remaining,
        "marketing_consent_decisions_remaining": consent_decisions_remaining,
        "marketing_attribution_remaining": attribution_remaining,
        "profile_anonymized": profile_anonymized,
        "active_refresh_tokens": active_refresh_tokens,
        "active_user_devices": active_user_devices,
        "pending_notification_deliveries": pending_notification_deliveries,
        "pending_push_device_deliveries": pending_push_device_deliveries,
        "active_notification_preferences": active_notification_preferences,
        "profile_media_placements": profile_media_placements,
        "media_assets_preserved": media_assets_preserved,
        "storage_references_preserved": storage_references_preserved,
        "auth_events_preserved": auth_events_preserved,
        "commerce_evidence_preserved": commerce_evidence_preserved,
        "diploma_evidence_preserved": diploma_evidence_preserved,
        "course_achievement_closure_proven": closure_proven,
        "course_achievement_closure_count": closure_count,
        "notification_email_envelopes_remaining": email_envelopes_remaining,
        "living_course_prospective_access_remaining": prospective_remaining,
        "premium_access_relinquished": premium_access_relinquished,
        "membership_access_closed": membership_access_closed,
        "media_pipeline_events_preserved": media_pipeline_events_preserved,
        "provider_auth_disabled": provider_auth_disabled,
        "provider_auth_verified": provider_auth_verified,
        "verified": not failures,
        "failures": failures,
    }
