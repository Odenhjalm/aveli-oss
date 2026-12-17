"""Private reflection, recipient evidence and committed C3 receipt boundaries.

R is the durable recipient command. Q consumes it in a *later* transaction.
The final Q evidence may only commit with M05 issuance; until its explicit
integration is available, the durable continuation remains retry_pending.
"""

from __future__ import annotations
import hmac
from datetime import timedelta
from uuid import uuid4
from psycopg.errors import UniqueViolation
from psycopg.pq import TransactionStatus
from .practice_booking_service import (
    PracticeService,
    PracticeError,
    t,
    action,
    presentation,
)
from . import (
    practice_policy,
    practice_access,
    text_catalog_service as texts,
    swedish_time,
)
from .practice_reflection_registry import (
    CURRENT_HI_REFS,
    project_template,
    canonical_hash,
)
from ..repositories import (
    practice_reports as repo,
    practice_bookings as bookings,
    diploma_requirements as requirements,
)


PRACTICE_TEXT_COLLECTION_OPEN = False


class ReportError(PracticeError):
    def __init__(self, suffix):
        statuses = {
            "response_not_open": 409,
            "response_closed": 409,
            "late_positive_correction": 409,
            "field_closed": 409,
            "text_collection_closed": 409,
            "note_too_long": 422,
            "report_read_unavailable": 503,
            "approval_requires_session": 409,
            "approval_unavailable": 409,
        }
        if suffix not in statuses:
            super().__init__(suffix)
        else:
            self.code = "practice_" + suffix
            self.status_code = statuses[suffix]
            Exception.__init__(self, self.code)


class IssuancePending(Exception):
    """Rollback the last-evidence savepoint, never the already committed R."""


from .credential_service import IssuanceEvidenceBlockedError  # noqa: E402  (CRED owns the issuer and its blocked class)


def ref(value):
    return None if value is None else str(value)


class PracticeReportService(PracticeService):
    def __init__(self, conn, *, issuer=None, **kwargs):
        super().__init__(conn, **kwargs)
        self.issuer = issuer

    async def actor_booking(
        self, actor, booking_id, *, recipient=False, teacher_family=None, locked=True
    ):
        b = await repo.booking(self.conn, booking_id)
        if not b:
            raise ReportError("not_found")
        owner = b["recipient_subject_id"] if recipient else b["provider_subject_id"]
        if teacher_family is not None:
            if ref(b["family_id"]) != ref(teacher_family):
                raise ReportError("not_found")
            await self.teacher(actor, teacher_family)
        elif ref(owner) != ref(actor):
            raise ReportError("not_found")
        if locked:
            b = await repo.lock_booking(self.conn, actor, b)
        await self.active(actor)
        return b

    async def teacher(self, actor, family):
        row = await repo.one(
            self.conn,
            """select f.id from app.course_families f
          join app.auth_subjects s on s.user_id=f.teacher_id where f.id=%s and f.teacher_id=%s
          and s.role::text='teacher' and s.deletion_state::text='active'""",
            (family, actor),
        )
        if not row:
            raise ReportError("not_found")

    async def capture_response_admission(self, b, actor, membership, tier, at):
        from ..utils.membership_status import is_membership_row_active

        source = membership["membership_id"]
        source_kind = "free" if tier == "free" else "membership"
        if membership.get("education_credit_recorded") and not is_membership_row_active(
            membership, now=at
        ):
            credit = await repo.one(
                self.conn,
                "select id from app.education_membership_credits where user_id=%s order by user_sequence limit 1",
                (actor,),
            )
            if not credit:
                raise ReportError("processing_unavailable")
            source, source_kind = credit["id"], "canonical_entitlement"
        admission = await repo.one(
            self.conn,
            """insert into app.dpp_recipient_admissions
          (booking_id,recipient_subject_id,checkpoint,checked_at,account_active,membership_source_ref,membership_source_kind,source_authority_ref)
          values(%s,%s,'response',%s,true,%s,%s,'membership_access.membership_tier_from_row') returning id""",
            (b["id"], actor, at, source, source_kind),
        )
        who = await repo.subject(self.conn, actor)
        if who["role"] == "teacher":
            await self.conn.execute(
                """insert into app.dpp_recipient_qualifications
              (admission_id,policy_ref,branch,teacher_subject_id,role_observed,source_checked_at)
              values(%s,%s,'teacher',%s,'teacher',%s)""",
                (admission["id"], b["qualification_policy_ref"], actor, at),
            )
        credential = await bookings.active_family_credential(
            self.conn, actor, b["family_id"]
        )
        if credential:
            await self.conn.execute(
                """insert into app.dpp_recipient_qualifications
              (admission_id,policy_ref,branch,credential_id,credential_event_id,source_checked_at)
              values(%s,%s,'diploma_peers',%s,%s,%s)""",
                (
                    admission["id"],
                    b["qualification_policy_ref"],
                    credential["id"],
                    credential["event_id"],
                    at,
                ),
            )
        return admission["id"]

    async def branches(self, b, accept, response):
        if b["policy_kind"] == "legacy_unique_recipients":
            return [{"branch": "legacy", "accept_id": None, "response_id": None}]
        return await repo.many(
            self.conn,
            """select a.branch,a.id as accept_id,r.id as response_id
          from app.dpp_recipient_qualifications a join app.dpp_recipient_qualifications r
          on r.branch=a.branch and r.policy_ref=a.policy_ref where a.admission_id=%s and r.admission_id=%s
          and a.policy_ref=%s order by a.branch""",
            (accept, response, b["qualification_policy_ref"]),
        )

    async def note_write(self, actor, event_id, note, expected=None, *, check=False):
        if not PRACTICE_TEXT_COLLECTION_OPEN:
            raise ReportError("text_collection_closed")
        current = await repo.latest_note(self.conn, event_id)
        if check and ref(current["id"] if current else None) != ref(expected):
            raise ReportError("revision_conflict")
        if note is not None and len(note) > 500:
            raise ReportError("note_too_long")
        # A separate A13 policy is mandatory even for an explicit empty revision.
        policy = await repo.one(
            self.conn,
            """select * from app.dpp_data_policies where category='A13'
          order by approved_at desc,policy_ref desc limit 1""",
        )
        if not policy or (
            policy["retention_months"] is not None
            and policy["anchor_code"] != "first_saved_at"
        ):
            raise ReportError("processing_unavailable")
        cutoff = await repo.one(
            self.conn,
            "select 1 from app.dpp_report_account_cutoffs where subject_id=%s",
            (actor,),
        )
        if cutoff:
            raise ReportError("not_found")
        if await repo.one(
            self.conn,
            "select 1 from app.dpp_body_purge_events where category='A13' and target_ref=%s and revision_ref is null",
            (event_id,),
        ):
            raise ReportError("field_closed")
        if current:
            alive = await repo.one(
                self.conn,
                """select not exists(select 1 from app.dpp_body_purge_events
              where category='A13' and target_ref=%s and revision_ref is null)
              and (%s::integer is null or clock_timestamp()<app.dpp_add_utc_months(
              (select min(saved_at) from app.dpp_response_note_revisions where response_event_id=%s),%s)) as live""",
                (
                    event_id,
                    policy["retention_months"],
                    event_id,
                    policy["retention_months"],
                ),
            )
            if not alive["live"]:
                raise ReportError("field_closed")
        row = await repo.one(
            self.conn,
            """insert into app.dpp_response_note_revisions
          (response_event_id,author_subject_id,revision,policy_ref) values(%s,%s,%s,%s) returning *""",
            (
                event_id,
                actor,
                1 if not current else current["revision"] + 1,
                policy["policy_ref"],
            ),
        )
        if note is not None:
            await self.conn.execute(
                "insert into app.dpp_response_note_bodies(revision_id,body) values(%s,%s)",
                (row["id"], note),
            )
        return row

    def note_receipt(self, row):
        return {
            "state": "note_saved",
            "response_ref": ref(row["response_event_id"]),
            "note_revision_ref": ref(row["id"]),
            "received_at": row["saved_at"],
            "presentation": presentation("note.saved"),
        }

    async def response_write(
        self, actor, booking_or_response, payload, *, correction=False
    ):
        """R only: caller must commit before calling process_receipt in Q."""
        data = payload.model_dump(mode="json")
        target = booking_or_response
        if correction:
            event = await repo.one(
                self.conn,
                "select * from app.dpp_response_events where id=%s and recipient_subject_id=%s",
                (target, actor),
            )
            if not event:
                raise ReportError("not_found")
            booking_id = event["booking_id"]
        else:
            booking_id = target
        b = await self.actor_booking(actor, booking_id, recipient=True)
        operation = "response_correction" if correction else "response"
        digest = self.mac(operation, {"target": ref(target), "body": data})
        existing = await repo.command(self.conn, actor, data["command_id"])
        if existing:
            if existing["operation"] not in (
                operation,
                "note_revision",
            ) or not hmac.compare_digest(bytes(existing["protected_binding"]), digest):
                raise ReportError("command_conflict")
            return await self.command_result(actor, existing), True
        if not PRACTICE_TEXT_COLLECTION_OPEN and (
            data.get("note") is not None
            or (correction and payload.kind == "note_revision")
        ):
            raise ReportError("text_collection_closed")
        latest = await repo.latest_response(self.conn, b["id"])
        if correction and (
            not latest
            or ref(latest["id"]) != ref(target)
            or ref(payload.expected_response_ref) != ref(target)
        ):
            raise ReportError("revision_conflict")
        if not correction and latest:
            raise ReportError("revision_conflict")
        if correction and latest["event_kind"] == "withdraw":
            raise ReportError("revision_conflict")
        kind = payload.kind if correction else "answer"
        booleans = (
            data.get("held_as_booked"),
            data.get("recommends_provider"),
            data.get("not_family_attestation"),
        )
        if data.get("note") is not None and len(data["note"]) > 500:
            raise ReportError("note_too_long")
        same = (
            correction
            and kind == "replace"
            and booleans
            == (
                latest["session_received"],
                latest["session_satisfied"],
                latest["not_family_member"],
            )
        )
        if kind == "note_revision" or same:
            current = await repo.latest_note(self.conn, latest["id"])
            if ref(current["id"] if current else None) != ref(
                payload.expected_note_revision_ref
            ):
                raise ReportError("revision_conflict")
            if same and (
                not PRACTICE_TEXT_COLLECTION_OPEN
                or data["note"] == (current["body"] if current else None)
            ):
                old = await repo.one(
                    self.conn,
                    "select id from app.dpp_response_receipts where response_event_id=%s",
                    (latest["id"],),
                )
                await repo.record_command(
                    self.conn,
                    actor,
                    data["command_id"],
                    operation,
                    b["family_id"],
                    target,
                    digest,
                    "unchanged",
                    old["id"],
                )
                return await self.response_receipt(actor, old["id"]), False
            note = await self.note_write(
                actor,
                latest["id"],
                data["note"],
                payload.expected_note_revision_ref,
                check=True,
            )
            await repo.record_command(
                self.conn,
                actor,
                data["command_id"],
                "note_revision",
                b["family_id"],
                target,
                digest,
                "note_saved",
                note["id"],
            )
            return self.note_receipt(note), False
        if correction and kind == "replace":
            oldnote = await repo.latest_note(self.conn, latest["id"])
            if ref(oldnote["id"] if oldnote else None) != ref(
                payload.expected_note_revision_ref
            ):
                raise ReportError("revision_conflict")
        membership, tier = await self.member(actor)
        provider = await repo.subject(self.conn, b["provider_subject_id"])
        if not provider or provider["deletion_state"] != "active":
            raise ReportError("response_closed")
        at = await repo.now(self.conn)
        if b["mode"] != "practice" or b["status"] != "accepted":
            raise ReportError("response_closed")
        if at < b["ends_at"]:
            raise ReportError("response_not_open")
        if not correction and at > b["ends_at"] + timedelta(hours=168):
            raise ReportError("response_closed")
        # A late correction may remove support, never newly establish any Yes.
        if (
            correction
            and kind == "replace"
            and at > b["ends_at"] + timedelta(hours=168)
            and any(
                new and not old
                for new, old in zip(
                    booleans,
                    (
                        latest["session_received"],
                        latest["session_satisfied"],
                        latest["not_family_member"],
                    ),
                )
            )
        ):
            raise ReportError("late_positive_correction")
        accept = await repo.one(
            self.conn,
            """select id from app.dpp_recipient_admissions where booking_id=%s
          and recipient_subject_id=%s and checkpoint='accept' order by check_order limit 1""",
            (b["id"], actor),
        )
        if not accept:
            raise ReportError("processing_unavailable")
        admission = await self.capture_response_admission(
            b, actor, membership, tier, at
        )
        event_id, receipt_id = uuid4(), uuid4()
        await self.conn.execute(
            """insert into app.dpp_response_events
          (id,booking_id,recipient_subject_id,round_id,admission_id,accept_admission_id,event_kind,prior_event_id,
          session_received,session_satisfied,not_family_member,attestation_text_version,received_at)
          values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                event_id,
                b["id"],
                actor,
                b["round_id"],
                admission,
                accept["id"],
                kind,
                latest["id"] if correction else None,
                *(booleans if kind != "withdraw" else (None, None, None)),
                None
                if kind == "withdraw"
                else "practice.recipient.v1:2026-10-30.dpp-m01-m03",
                at,
            ),
        )
        if kind != "withdraw" and data.get("note") is not None:
            await self.note_write(actor, event_id, data["note"])
        qualified = (
            kind != "withdraw"
            and all(booleans)
            and b["duration_minutes"] == b["required_duration_minutes"]
        )
        branches = await self.branches(b, accept["id"], admission) if qualified else []
        training = (
            qualified
            and practice_policy.uses_qualified_branches(b["policy_kind"])
            and not branches
        )
        issued = await bookings.issued_round(self.conn, b["round_id"])
        pending = bool(branches) and not issued
        state = (
            "correction_recorded"
            if correction
            else ("retry_pending" if pending else "not_counted")
        )
        outcome = "training_recorded" if training and not correction else state
        await repo.record_command(
            self.conn,
            actor,
            data["command_id"],
            operation,
            b["family_id"],
            target,
            digest,
            outcome,
            receipt_id,
        )
        await self.conn.execute(
            """insert into app.dpp_response_receipts
          (id,actor_subject_id,command_id,response_event_id,booking_id,received_at,processing_state)
          values(%s,%s,%s,%s,%s,%s,%s)""",
            (receipt_id, actor, data["command_id"], event_id, b["id"], at, state),
        )
        if pending:
            await self.conn.execute(
                "insert into app.dpp_continuations(operation,receipt_id,state) values('qualify',%s,'ready')",
                (receipt_id,),
            )
            await self.conn.execute(
                "insert into app.dpp_response_processing_events(receipt_id,event_kind) values(%s,'received')",
                (receipt_id,),
            )
        if correction and issued:
            relation = await repo.relationships(self.conn, b)
            relation_code = (
                "both"
                if all(relation.values())
                else (
                    "own_teacher"
                    if relation["own_teacher"]
                    else ("reciprocal" if relation["mutual"] else "none")
                )
            )
            await self.conn.execute(
                """insert into app.dpp_practice_warnings
              (credential_id,booking_id,correction_event_id,relation_code,warning_code) values(%s,%s,%s,%s,%s)""",
                (
                    issued["id"],
                    b["id"],
                    event_id,
                    relation_code,
                    "post_issue_withdrawal"
                    if kind == "withdraw"
                    else "post_issue_correction",
                ),
            )
        return await self.response_receipt(actor, receipt_id), False

    async def response_receipt(self, actor, receipt_id):
        await self.active(actor)
        row = await repo.one(
            self.conn,
            """select r.*,e.round_id,c.outcome_code,
          (select p.event_kind from app.dpp_response_processing_events p where p.receipt_id=r.id
           order by p.occurred_at desc,p.id desc limit 1) as latest_processing
          from app.dpp_response_receipts r join app.dpp_response_events e on e.id=r.response_event_id
          join app.dpp_commands c on c.actor_subject_id=r.actor_subject_id and c.command_id=r.command_id
          where r.id=%s and r.actor_subject_id=%s""",
            (receipt_id, actor),
        )
        if not row:
            raise ReportError("not_found")
        state = row["processing_state"]
        if state in ("retry_pending", "received_not_counted"):
            state = {
                "qualified": "counted",
                "not_counted": "not_counted",
                "recovery_required": "recovery_required",
                "recovery_recorded": "recovery_recorded",
            }.get(row["latest_processing"], "retry_pending")
        dto = {
            "receipt_ref": ref(row["id"]),
            "received_at": row["received_at"],
            "qualification_round_ref": ref(row["round_id"]),
        }
        if state in ("retry_pending", "recovery_required", "recovery_recorded"):
            dto.update(
                state="received_not_counted",
                processing=state,
                presentation=presentation("confirmation.received_not_counted"),
            )
            if state == "retry_pending":
                dto["processing_presentation"] = presentation(
                    "confirmation.retry_pending"
                )
            else:
                recovery = state.removeprefix("recovery_")
                dto["recovery"] = {
                    "state": recovery,
                    "presentation": presentation("confirmation.recovery." + recovery),
                }
        else:
            dto.update(
                state=state,
                presentation=presentation(
                    "confirmation."
                    + (
                        "training_recorded"
                        if row["outcome_code"] == "training_recorded"
                        else state
                    )
                ),
            )
        return dto

    async def process_receipt(self, receipt_id, *, lease_token=None):
        receipt = await repo.one(
            self.conn,
            "select * from app.dpp_response_receipts where id=%s",
            (receipt_id,),
        )
        if not receipt:
            raise ReportError("not_found")
        b = await repo.booking(self.conn, receipt["booking_id"])
        b = await repo.lock_booking(self.conn, receipt["actor_subject_id"], b)
        job = await repo.one(
            self.conn,
            "select * from app.dpp_continuations where operation='qualify' and receipt_id=%s for update",
            (receipt_id,),
        )
        if not job or job["state"] == "completed":
            return
        if lease_token is not None and (
            job["state"] != "leased"
            or ref(job["lease_token"]) != ref(lease_token)
            or job["lease_until"] <= await repo.now(self.conn)
        ):
            return
        e = await repo.one(
            self.conn,
            "select * from app.dpp_response_events where id=%s",
            (receipt["response_event_id"],),
        )
        head = await repo.latest_response(self.conn, b["id"])
        if b["policy_kind"] == "legacy_unique_recipients":
            # Legacy pins retain their latest-applicable-response rule across
            # bookings. E1 independent branch support belongs only to new policy.
            head = await repo.one(
                self.conn,
                """select * from app.dpp_response_events
              where round_id=%s and recipient_subject_id=%s order by event_order desc limit 1""",
                (b["round_id"], b["recipient_subject_id"]),
            )
        barrier = await repo.one(
            self.conn,
            """select 1 from app.dpp_response_events where round_id=%s and recipient_subject_id=%s
          and event_order>%s and (event_kind='withdraw' or not session_received or not session_satisfied or not not_family_member) limit 1""",
            (b["round_id"], b["recipient_subject_id"], e["event_order"]),
        )
        event = "not_counted"
        if (
            head["id"] == e["id"]
            and not barrier
            and b["status"] == "accepted"
            and b["mode"] == "practice"
            and b["duration_minutes"] == b["required_duration_minutes"]
            and e["event_kind"] != "withdraw"
            and e["session_received"]
            and e["session_satisfied"]
            and e["not_family_member"]
            and e["received_at"] <= b["ends_at"] + timedelta(hours=168)
            and not await bookings.issued_round(self.conn, b["round_id"])
            and (
                await repo.one(
                    self.conn,
                    "select app.dpp_subject_active(%s) as active",
                    (b["provider_subject_id"],),
                )
            )["active"]
        ):
            try:
                await self.round(
                    ref(b["provider_subject_id"]),
                    ref(b["family_id"]),
                    ref(b["round_id"]),
                )
            except PracticeError:
                # No fabricated repair journal: preserve a real continuation.
                await self.retry(receipt_id)
                return
            try:
                async with self.conn.transaction():
                    for branch in await self.branches(
                        b, e["accept_admission_id"], e["admission_id"]
                    ):
                        await self.conn.execute(
                            """insert into app.dpp_qualified_practice_evidence
                          (booking_id,pin_id,round_id,recipient_subject_id,response_event_id,accept_admission_id,response_admission_id,
                           branch,accept_qualification_id,response_qualification_id) values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                          on conflict(response_event_id,branch) do nothing""",
                            (
                                b["id"],
                                b["pin_id"],
                                b["round_id"],
                                b["recipient_subject_id"],
                                e["id"],
                                e["accept_admission_id"],
                                e["admission_id"],
                                branch["branch"],
                                branch["accept_id"],
                                branch["response_id"],
                            ),
                        )
                    counts = await requirements.practice_facts(
                        self.conn, round_id=ref(b["round_id"]), pin_id=ref(b["pin_id"])
                    )
                    full = practice_policy.fulfilled(b, counts)
                    if full:
                        if self.issuer is None:
                            raise IssuancePending()
                        # M05 must create its binding and all branch snapshots in
                        # this very transaction; merely returning true is not enough.
                        await self.issuer(self.conn, b, receipt_id)
                        if not await bookings.issued_round(self.conn, b["round_id"]):
                            raise IssuancePending()
                    event = "qualified"
            except IssuancePending:
                await self.retry(receipt_id)
                return
            except IssuanceEvidenceBlockedError as exc:
                await self.recovery_required(receipt_id, b, exc, job["id"])
                return
        await self.conn.execute(
            "insert into app.dpp_response_processing_events(receipt_id,event_kind) values(%s,%s)",
            (receipt_id, event),
        )
        await self.conn.execute(
            "update app.dpp_continuations set state='completed',lease_token=null,lease_until=null where id=%s",
            (job["id"],),
        )

    async def recovery_required(self, receipt_id, b, blocked, job_id):
        """Journal a blocked chain (E06) and stop M04's replay until M05 restores it."""
        binding = await repo.one(
            self.conn,
            "select id from app.dpp_pass_bindings where pin_id=%s",
            (b["pin_id"],),
        )
        row = await requirements.insert_evidence_repair(
            self.conn,
            subject_id=ref(b["provider_subject_id"]),
            family_id=ref(b["family_id"]),
            round_id=ref(b["round_id"]),
            pin_id=ref(b["pin_id"]),
            pass_binding_id=ref(binding["id"]) if binding else None,
            receipt_id=ref(receipt_id),
            error_code=blocked.error_code,
            source_evidence_ref=blocked.source_evidence_ref,
            prior_state_ref=blocked.prior_state_ref,
        )
        await self.conn.execute(
            "insert into app.dpp_response_processing_events(receipt_id,event_kind,recovery_ref) values(%s,'recovery_required',%s)",
            (receipt_id, row["id"]),
        )
        from . import credential_service

        credential_service.log_issuance_blocked(blocked.error_code, ref(row["id"]))
        await self.conn.execute(
            "update app.dpp_continuations set state='completed',lease_token=null,lease_until=null where id=%s",
            (job_id,),
        )

    async def retry(self, receipt_id):
        await self.conn.execute(
            "insert into app.dpp_response_processing_events(receipt_id,event_kind) values(%s,'retry')",
            (receipt_id,),
        )
        await self.conn.execute(
            """update app.dpp_continuations set state='retry',lease_token=null,lease_until=null,
          attempt_count=attempt_count+1,next_attempt_at=clock_timestamp()+make_interval(secs=>least(3600,30*power(2,least(attempt_count,7)))::integer)
          where operation='qualify' and receipt_id=%s""",
            (receipt_id,),
        )

    async def response_read(self, actor, booking_id):
        b = await self.actor_booking(actor, booking_id, recipient=True)
        latest = await repo.latest_response(self.conn, b["id"])
        current = None
        actions = []
        at = await repo.now(self.conn)
        if latest:
            if latest["event_kind"] == "withdraw":
                current = {
                    "withdrawn": True,
                    "response_ref": ref(latest["id"]),
                    "withdrawn_response_ref": ref(latest["prior_event_id"]),
                    "note": None,
                    "note_revision_ref": None,
                }
            else:
                note = await repo.latest_note(self.conn, latest["id"])
                current = {
                    "withdrawn": False,
                    "response_ref": ref(latest["id"]),
                    "held_as_booked": latest["session_received"],
                    "recommends_provider": latest["session_satisfied"],
                    "not_family_attestation": latest["not_family_member"],
                    "note": note["body"] if note else None,
                    "note_revision_ref": ref(note["id"]) if note else None,
                }
                policy = await repo.one(
                    self.conn,
                    "select * from app.dpp_data_policies where category='A13' order by approved_at desc,policy_ref desc limit 1",
                )
                writable = bool(
                    PRACTICE_TEXT_COLLECTION_OPEN
                    and policy
                    and (
                        policy["retention_months"] is None
                        or policy["anchor_code"] == "first_saved_at"
                    )
                )
                if writable:
                    state = await repo.one(
                        self.conn,
                        """select
                      not exists(select 1 from app.dpp_report_account_cutoffs where subject_id=%s)
                      and not exists(select 1 from app.dpp_body_purge_events where category='A13' and target_ref=%s and revision_ref is null)
                      and (%s::integer is null or not exists(select 1 from app.dpp_response_note_revisions where response_event_id=%s)
                       or clock_timestamp()<app.dpp_add_utc_months((select min(saved_at) from app.dpp_response_note_revisions where response_event_id=%s),%s)) as writable""",
                        (
                            actor,
                            latest["id"],
                            policy["retention_months"],
                            latest["id"],
                            latest["id"],
                            policy["retention_months"],
                        ),
                    )
                    writable = state["writable"]
                if writable:
                    actions.append(action("edit_note", response_ref=ref(latest["id"])))
        try:
            await self.member(actor)
            member = True
        except PracticeError:
            member = False
        provider = await repo.subject(self.conn, b["provider_subject_id"])
        if (
            member
            and provider
            and provider["deletion_state"] == "active"
            and b["status"] == "accepted"
            and at >= b["ends_at"]
        ):
            if not latest and at <= b["ends_at"] + timedelta(hours=168):
                actions.append(action("respond", booking_ref=ref(b["id"])))
            elif latest and latest["event_kind"] != "withdraw":
                actions.extend(
                    [
                        action("correct_response", response_ref=ref(latest["id"])),
                        action("withdraw_response", response_ref=ref(latest["id"])),
                    ]
                )
        receipt = await repo.one(
            self.conn,
            "select id from app.dpp_response_receipts where booking_id=%s order by recorded_at desc,id desc limit 1",
            (b["id"],),
        )
        if receipt:
            actions.append(action("view_receipt", receipt_ref=ref(receipt["id"])))
        return {
            "booking_ref": ref(b["id"]),
            "qualification_round_ref": ref(b["round_id"]),
            "qualification_rule_presentation": presentation(
                "response.qualification_rule."
                + {
                    practice_policy.LEGACY: "legacy",
                    practice_policy.TEACHER_SET: "teacher_set",
                }.get(b["policy_kind"], "qualified")
            ),
            "questions": {
                "held_as_booked": t("question.held"),
                "recommends_provider": t(
                    "question.recommend",
                    provider_given_name=b["provider_given_name"]
                    or t("identity.unavailable"),
                ),
                "note_label": t("note.label"),
                "note_help": t(
                    "note.help" if PRACTICE_TEXT_COLLECTION_OPEN else "note.collection_closed"
                ),
                "answer_options": {"yes": t("answer.yes"), "no": t("answer.no")},
            },
            "family_attestation": {
                "control": "checkbox",
                "default_checked": False,
                "label": t("question.not_family"),
                "help": t("question.family_help"),
                "limitation": t("question.family_limitation"),
            },
            "note_collection_open": PRACTICE_TEXT_COLLECTION_OPEN,
            "latest_response": current,
            "latest_receipt": await self.response_receipt(actor, receipt["id"])
            if receipt
            else None,
            "presentation": presentation("response.body", "response.title"),
            "actions": actions,
        }

    async def command_result(self, actor, row):
        if row["operation"] == "note_revision":
            note = await repo.one(
                self.conn,
                "select * from app.dpp_response_note_revisions where id=%s and author_subject_id=%s",
                (row["result_ref"], actor),
            )
            if not note:
                raise ReportError("command_not_found")
            return self.note_receipt(note)
        return await self.response_receipt(actor, row["result_ref"])

    async def command_read(self, actor, command_id):
        await self.active(actor)
        row = await repo.command(self.conn, actor, command_id)
        if not row or row["operation"] not in (
            "response",
            "response_correction",
            "note_revision",
            "reflection",
        ):
            raise ReportError("command_not_found")
        if row["operation"] == "reflection":
            result = {
                "kind": "resource",
                "resource_kind": "reflection",
                "resource_ref": ref(row["result_ref"]),
            }
        else:
            result = {
                "kind": "note_revision"
                if row["operation"] == "note_revision"
                else "response_receipt",
                "receipt": await self.command_result(actor, row),
            }
        return {
            "command_id": ref(command_id),
            "state": "recorded",
            "result": result,
            "presentation": presentation("command.recorded"),
            "actions": [action("read_command", command_id=ref(command_id))],
        }

    def reflection_presentation(self, template, *, staff=False, saved=False):
        definition = template["definition_json"]
        if definition.get("schema") != "C3_FAMILY_REFLECTION_DEFINITION_V2":
            output = presentation("reflection.body", "reflection.title")
        else:
            binding = definition["presentation_binding"]
            bundle = texts.get_bundle(binding["bundle_id"], binding["locale"])
            if any(bundle[k] != binding[k] for k in ("version", "hash")):
                raise ReportError("report_read_unavailable")
            keys = (
                ("title", "body", "optional", "privacy", "readers", "storage")
                if staff
                else (
                    "title",
                    "body",
                    "optional",
                    "privacy",
                    "readers",
                    "placeholder",
                    "storage",
                )
            )
            output = {
                key: bundle["texts"][binding["text_ids"][key]]
                for key in keys
                if key in binding["text_ids"]
            }
            if not staff:
                variant = binding["variant_text_ids"]
                output.update(
                    variant_label=bundle["texts"][variant["label"]],
                    variant_help=bundle["texts"][variant["help"]],
                    change_variant={
                        key: bundle["texts"][variant["change_" + key]]
                        for key in ("title", "body", "confirm", "cancel")
                    },
                )
        if saved:
            output["status"] = t("reflection.saved")
        if not PRACTICE_TEXT_COLLECTION_OPEN:
            output["status"] = t("reflection.collection_closed")
        return output

    async def report_context(self, actor, booking_id, *, teacher_family=None):
        b = await self.actor_booking(actor, booking_id, teacher_family=teacher_family)
        if teacher_family is not None:
            await self.teacher(actor, teacher_family)
        if b["mode"] != "practice":
            raise ReportError("not_found")
        provider = await repo.subject(self.conn, b["provider_subject_id"])
        if (
            not provider
            or provider["deletion_state"] != "active"
            or await repo.one(
                self.conn,
                "select 1 from app.dpp_report_account_cutoffs where subject_id=%s",
                (b["provider_subject_id"],),
            )
        ):
            raise ReportError("not_found")
        # Exact C2 pass/pin validation; reports cannot manufacture practice access.
        await self.round(
            ref(b["provider_subject_id"]), ref(b["family_id"]), ref(b["round_id"])
        )
        template = await repo.template(self.conn, b)
        if (
            not template
            or canonical_hash(template["definition_json"])
            != template["definition_sha256"]
        ):
            raise ReportError("report_read_unavailable")
        policy = await repo.one(
            self.conn,
            "select * from app.dpp_data_policies where policy_ref=%s and category='A12'",
            (template["policy_ref"],),
        )
        if not policy:
            raise ReportError("report_read_unavailable")
        # No arbitrary legacy lifespan/anchor is inferred. Legacy policies without
        # a clock are expressly retained as such, with closure and erasure cutoffs.
        if (
            policy["retention_months"] is not None
            and policy["anchor_code"] != "first_saved_at"
        ):
            raise ReportError("report_read_unavailable")
        policies = await repo.field_policies(self.conn, template)
        report = await repo.report(self.conn, b["id"])
        if report:
            await self.conn.execute(
                "select id from app.dpp_practice_reports where id=%s for update",
                (report["id"],),
            )
            if not await repo.live_report(self.conn, report):
                raise ReportError("not_found")
        return b, template, policies, report, policy

    async def reflection_read(
        self, actor, booking_id, *, teacher_family=None, revision_id=None, saved=False
    ):
        b, template, policies, report, policy = await self.report_context(
            actor, booking_id, teacher_family=teacher_family
        )
        revision = (
            await repo.revision(self.conn, report["id"], revision_id)
            if report
            else None
        )
        if revision_id and not revision:
            raise ReportError("not_found")
        allowed = {p["field_id"] for p in policies if p["readable"]}
        projection = {"variant_id": None, "fields": []}
        if revision:
            if not await repo.live_report(self.conn, report, revision["id"]):
                raise ReportError("not_found")
            if template["definition_ref"] in CURRENT_HI_REFS:
                projection = await repo.report_projection(
                    self.conn, actor, report, revision
                )
            else:
                projection = await repo.legacy_projection(self.conn, report, revision)
            # Erased fields and physically missing bodies must not be relabelled
            # as empty visible fields; their current cutoff wins before purge.
            live = await repo.many(
                self.conn,
                """select p.field_id from app.dpp_report_field_policies p
              where p.template_id=%s and p.policy_ref=%s and p.readable
              and (app.dpp_report_field_stop(%s,%s,p.field_id) is null or clock_timestamp()<app.dpp_report_field_stop(%s,%s,p.field_id))""",
                (
                    template["id"],
                    template["policy_ref"],
                    report["id"],
                    revision["id"],
                    report["id"],
                    revision["id"],
                ),
            )
            allowed = {p["field_id"] for p in live}
        meta = project_template(template, allowed_field_ids=allowed)
        values = {item["field_id"]: item["value"] for item in projection["fields"]}
        dto = {
            "booking_ref": ref(b["id"]),
            "qualification_round_ref": ref(b["round_id"]),
            "template_ref": template["definition_ref"],
            "revision_ref": ref(revision["id"]) if revision else None,
            "saved_at": revision["saved_at"] if revision else None,
            "fields": [],
            "fields_restricted": meta["fields_restricted"],
            "presentation": self.reflection_presentation(template, saved=saved),
            "actions": [],
        }
        definition = template["definition_json"]
        if definition.get("schema") == "C3_FAMILY_REFLECTION_DEFINITION_V2":
            selected = next(
                (
                    v
                    for v in meta["variants"]
                    if v["variant_id"] == projection["variant_id"]
                ),
                None,
            )
            dto.update(
                schema="C3_FAMILY_REFLECTION_VIEW_V2",
                variant_id=selected["variant_id"] if selected else None,
                variant_label=selected["label"] if selected else None,
            )
            if selected:
                dto["fields_restricted"] = selected["fields_restricted"]
                dto["fields"] = [
                    {
                        **field,
                        "value": values.get(field["field_id"]),
                        "value_presentation": None,
                    }
                    for field in selected["fields"]
                ]
        else:
            for field in meta["fields"]:
                value = values.get(field["field_id"])
                value_presentation = None
                if field["access"] == "read_only":
                    if field["field_id"] == "recipient":
                        profile = await self.profile(b["recipient_subject_id"])
                        value = profile
                        value_presentation = (
                            None if profile else presentation("identity.unavailable")
                        )
                    elif field["field_id"] == "session_date":
                        value = swedish_time.format_swedish_date_with_year(
                            b["starts_at"]
                        )
                    elif field["field_id"] == "provider_name":
                        value = b["provider_given_name"]
                        value_presentation = (
                            None if value else presentation("identity.unavailable")
                        )
                    elif field["field_id"] in ("location", "participant_count"):
                        source = next(
                            f
                            for f in definition["fields"]
                            if f["field_id"] == field["field_id"]
                        )
                        value = source["candidate_presentation"]["value"]
                    else:
                        raise ReportError("report_read_unavailable")
                dto["fields"].append(
                    {**field, "value": value, "value_presentation": value_presentation}
                )
        if dto["fields_restricted"]:
            dto["restricted_presentation"] = presentation(
                "reflection.fields_restricted"
            )
        if (
            PRACTICE_TEXT_COLLECTION_OPEN
            and teacher_family is None
            and b["status"] == "accepted"
            and any(p["writable"] for p in policies)
        ):
            dto["actions"] = [action("save_reflection", booking_ref=ref(b["id"]))]
        if teacher_family is not None:
            name = await self.profile(b["provider_subject_id"])
            dto.update(
                student_display_name=name,
                student_name_presentation=None
                if name
                else presentation("identity.unavailable"),
            )
        return dto

    async def reflection_write(self, actor, booking_id, payload):
        b, template, policies, report, policy = await self.report_context(
            actor, booking_id
        )
        if not PRACTICE_TEXT_COLLECTION_OPEN:
            raise ReportError("text_collection_closed")
        if b["status"] != "accepted":
            raise ReportError("response_closed")
        if payload.template_ref != template["definition_ref"]:
            raise ReportError("revision_conflict")
        definition = template["definition_json"]
        v2 = definition.get("schema") == "C3_FAMILY_REFLECTION_DEFINITION_V2"
        if v2 != hasattr(payload, "variant_id"):
            raise ReportError("request_invalid")
        selected = None
        if v2:
            if payload.variant_id is not None:
                selected = next(
                    (
                        v
                        for v in definition["variants"]
                        if v["variant_id"] == payload.variant_id
                    ),
                    None,
                )
                if not selected:
                    raise ReportError("request_invalid")
            elif payload.answers:
                raise ReportError("request_invalid")
            fields = selected["fields"] if selected else []
        else:
            fields = definition["fields"]
        definitions = {f["field_id"]: f for f in fields}
        writable = {p["field_id"] for p in policies if p["writable"]}
        for field in payload.answers:
            if field in definitions and (
                field not in writable
                or definitions[field].get("access") != "editable"
                or definitions[field].get("policy") == "P10A_REQUIRED"
            ):
                raise ReportError("field_closed")
        if any(field not in definitions for field in payload.answers) or any(
            value is not None and type(value) is not str
            for value in payload.answers.values()
        ):
            raise ReportError("request_invalid")
        data = payload.model_dump(mode="json")
        digest = self.mac("reflection", {"target": ref(booking_id), "body": data})
        existing = await repo.command(self.conn, actor, payload.command_id)
        if existing:
            if existing["operation"] != "reflection" or not hmac.compare_digest(
                bytes(existing["protected_binding"]), digest
            ):
                raise ReportError("command_conflict")
            # Replay performs the same current closure/policy/erasure projection.
            return await self.reflection_read(
                actor, booking_id, revision_id=existing["result_ref"], saved=True
            ), True
        if v2 and template["definition_ref"] in CURRENT_HI_REFS:
            revision_id = await repo.save_v2(self.conn, actor, b, payload, digest)
        else:
            previous = await repo.revision(self.conn, report["id"]) if report else None
            if ref(previous["id"] if previous else None) != ref(
                payload.expected_revision
            ):
                raise ReportError("revision_conflict")
            if not report:
                report = await repo.one(
                    self.conn,
                    """insert into app.dpp_practice_reports
                  (booking_id,learner_subject_id,family_id,round_id,pin_id,template_id,policy_ref,first_saved_at,expires_at)
                  select %s,%s,%s,%s,%s,%s,%s,instant,
                   case when %s::integer is null then null else app.dpp_add_utc_months(instant,%s) end
                  from (select clock_timestamp() as instant) now returning *""",
                    (
                        b["id"],
                        actor,
                        b["family_id"],
                        b["round_id"],
                        b["pin_id"],
                        template["id"],
                        template["policy_ref"],
                        policy["retention_months"],
                        policy["retention_months"],
                    ),
                )
            revision = await repo.one(
                self.conn,
                """insert into app.dpp_report_revisions
              (report_id,ordinal,command_id,writer_subject_id,request_binding) values(%s,%s,%s,%s,%s) returning id""",
                (
                    report["id"],
                    previous["ordinal"] + 1 if previous else 1,
                    payload.command_id,
                    actor,
                    "hmac-sha256:" + digest.hex(),
                ),
            )
            revision_id = revision["id"]
            await self.conn.execute(
                "insert into app.dpp_report_revision_bodies(revision_id,variant_id) values(%s,%s)",
                (revision_id, payload.variant_id if v2 else None),
            )
            for ordinal, field in enumerate(fields, 1):
                if (
                    field["field_id"] in writable
                    and field.get("access") == "editable"
                    and field.get("policy") != "P10A_REQUIRED"
                ):
                    await self.conn.execute(
                        "insert into app.dpp_report_field_bodies(revision_id,field_id,field_ordinal,value) values(%s,%s,%s,%s)",
                        (
                            revision_id,
                            field["field_id"],
                            ordinal,
                            payload.answers.get(field["field_id"]),
                        ),
                    )
            await self.conn.execute(
                """insert into app.dpp_report_skeleton_dependencies
              (report_id,dependency_kind,dependency_ref,owner_ref,checked_at,review_due_at)
              values(%s,'booking',%s,'DPP-M11/C3 booking reference',statement_timestamp(),statement_timestamp()+interval '30 days') on conflict do nothing""",
                (report["id"], b["id"]),
            )
        await repo.record_command(
            self.conn,
            actor,
            payload.command_id,
            "reflection",
            b["family_id"],
            b["id"],
            digest,
            "saved",
            revision_id,
        )
        return await self.reflection_read(
            actor, booking_id, revision_id=revision_id, saved=True
        ), False

    async def staff_read(self, actor, case_id, report_id, revision_id):
        """Internal transaction-owned composer; only the after_commit adapter delivers."""
        await self.active(actor)
        report = await repo.one(
            self.conn,
            "select * from app.dpp_practice_reports where id=%s",
            (report_id,),
        )
        if not report:
            raise ReportError("not_found")
        revision = await repo.revision(self.conn, report_id, revision_id)
        template = await repo.one(
            self.conn,
            "select * from app.dpp_reflection_templates where id=%s",
            (report["template_id"],),
        )
        if (
            not revision
            or not template
            or template["definition_ref"] not in CURRENT_HI_REFS
        ):
            raise ReportError("not_found")
        projection = await repo.report_projection(
            self.conn, actor, report, revision, case=case_id
        )
        # Use the persisted receipt's already-authorized exact grant, never a
        # guessed role. The requested field universe is the assigned selection.
        assigned = await repo.many(
            self.conn,
            """select target.field_id from app.dpp_report_case_targets target
          join app.dpp_report_read_receipts receipt on receipt.id=%s
          where target.case_id=receipt.case_id and target.report_id=receipt.report_id and target.revision_id=receipt.revision_id
          and (receipt.grant_id is null or exists(select 1 from app.dpp_report_grant_targets g
            where g.grant_id=receipt.grant_id and g.report_id=target.report_id and g.revision_id=target.revision_id and g.field_id=target.field_id))""",
            (projection["read_receipt_ref"],),
        )
        selected = next(
            (
                v
                for v in template["definition_json"]["variants"]
                if v["variant_id"] == projection["variant_id"]
            ),
            None,
        )
        if not selected or not projection["fields"]:
            raise ReportError("not_found")
        metadata = {f["field_id"]: f for f in selected["fields"]}
        fields = []
        for body in projection["fields"]:
            field = metadata.get(body["field_id"])
            if (
                not field
                or field.get("access") != "editable"
                or field.get("policy") == "P10A_REQUIRED"
            ):
                raise ReportError("report_read_unavailable")
            fields.append(
                {
                    "field_id": field["field_id"],
                    "label": field["label"],
                    "help": field["help"],
                    "value": body["value"],
                }
            )
        restricted = {r["field_id"] for r in assigned} != {
            f["field_id"] for f in fields
        }
        dto = {
            "schema": "C3_STAFF_REFLECTION_READ_V1",
            "case_ref": ref(case_id),
            "report_ref": ref(report_id),
            "revision_ref": ref(revision_id),
            "template_ref": template["definition_ref"],
            "saved_at": revision["saved_at"],
            "variant_id": selected["variant_id"],
            "variant_label": selected["label"],
            "fields": fields,
            "fields_restricted": restricted,
            "presentation": self.reflection_presentation(template, staff=True),
            "actions": [],
        }
        if restricted:
            dto["restricted_presentation"] = presentation(
                "reflection.fields_restricted"
            )
        return dto

    async def staff_read_after_commit(self, actor, case_id, report_id, revision_id):
        if self.conn.info.transaction_status != TransactionStatus.IDLE:
            raise ReportError("report_read_unavailable")
        async with self.conn.transaction():
            result = await self.staff_read(actor, case_id, report_id, revision_id)
        return result

    async def profile(self, actor):
        row = await repo.one(
            self.conn,
            """select p.display_name from app.profiles p join app.auth_subjects s on s.user_id=p.user_id
          where p.user_id=%s and s.deletion_state::text='active'""",
            (actor,),
        )
        return row["display_name"] if row else None

    # --- DPP-PRACTICE-TEACHER-THRESHOLD-AMENDMENT-v1 ------------------------------------------

    async def session_outcome(self, b):
        """Approved or failed, with the closed reason codes (U4), from the latest response.

        The recipient's private note is never read here (U5). ``recipient_qualified`` says
        whether the response can count for the diploma or was given for training.
        """
        practice_access.require_open()
        e = await repo.latest_response(self.conn, b["id"])
        reasons = []
        if e is None:
            result = "awaiting_response"
        elif e["event_kind"] == "withdraw":
            result = "withdrawn"
        else:
            if not e["session_received"]:
                reasons.append("session_not_held")
            if not e["session_satisfied"]:
                reasons.append("not_recommended")
            if not e["not_family_member"]:
                reasons.append("family_attestation_missing")
            if b["duration_minutes"] != b["required_duration_minutes"]:
                reasons.append("duration_mismatch")
            result = "failed" if reasons else "approved"
        qualified = (
            bool(e)
            and e["event_kind"] != "withdraw"
            and (
                not practice_policy.uses_qualified_branches(b["policy_kind"])
                or bool(
                    await self.branches(b, e["accept_admission_id"], e["admission_id"])
                )
            )
        )
        return {
            "result": result,
            "reason_codes": reasons,
            "recipient_qualified": qualified,
            "presentation": {
                "label": t("teacher.outcome." + result),
                "reasons": [t("teacher.outcome.reason." + code) for code in reasons],
                "counting": t(
                    "teacher.outcome.counts"
                    if qualified
                    else "teacher.outcome.training"
                )
                if result in ("approved", "failed")
                else None,
            },
        }

    def approval_action(self, family, b, qualification):
        """Offered to the family teacher once one qualified session is approved and nothing
        has fulfilled the requirement yet; None otherwise."""
        practice_access.require_open()
        progress = qualification.get("qualification_progress") or {}
        if (
            qualification.get("state") != "pending_practice"
            or progress.get("qualification_policy_kind")
            != "teacher_set_recipient_count_v1"
            or progress.get("fulfilled")
            or progress.get("approved_recipient_count", 0) < 1
        ):
            return None
        return {
            "kind": "approve_practice",
            "target": {
                "course_family_id": ref(family),
                "qualification_round_ref": ref(b["round_id"]),
            },
            "presentation": {
                "label": t("teacher.approval.action"),
                "confirm": t("teacher.approval.confirm"),
            },
        }

    def approval_view(self, approval, *, issued):
        return {
            "approval_ref": ref(approval["id"]),
            "qualification_round_ref": ref(approval["round_id"]),
            "approved_at": approval["approved_at"].isoformat(),
            "diploma_issued": issued,
            "presentation": presentation(
                "teacher.approval.issued" if issued else "teacher.approval.recorded"
            ),
        }

    async def approve_practice(self, actor, family, round_ref, command_id):
        """The family teacher approves one learner's practice after at least one approved
        session with a qualified recipient. Append-only and not reversible (U3); when every
        other requirement holds the diploma is issued in this same transaction."""
        practice_access.require_open()
        await self.teacher(actor, family)
        row = await repo.one(
            self.conn,
            """select r.id as round_id,p.id as pin_id,p.subject_id,rv.policy_kind,rv.minimum_unique_recipients
          from app.dpp_qualification_rounds r join app.dpp_requirement_pins p on p.round_id=r.id
          join app.dpp_requirement_versions rv on rv.id=p.version_id where r.id=%s and r.family_id=%s""",
            (round_ref, family),
        )
        if not row:
            raise ReportError("not_found")
        if row["policy_kind"] != practice_policy.TEACHER_SET:
            raise ReportError("approval_unavailable")
        # Discover every participant before the family/round lock. A response or
        # booking that adds a participant during discovery makes this command
        # retry, never acquire another subject lock below the family lock.
        candidates = await repo.many(
            self.conn,
            "select provider_subject_id,recipient_subject_id from app.dpp_practice_bookings where round_id=%s",
            (row["round_id"],),
        )
        captured = {ref(actor), ref(row["subject_id"])} | {
            ref(value) for booking in candidates for value in booking.values()
        }
        await repo.lock(self.conn, captured, [family])
        current = await repo.many(
            self.conn,
            "select provider_subject_id,recipient_subject_id from app.dpp_practice_bookings where round_id=%s",
            (row["round_id"],),
        )
        if any(
            ref(value) not in captured
            for booking in current
            for value in booking.values()
        ):
            raise ReportError("processing_unavailable")
        await self.conn.execute(
            "select id from app.dpp_qualification_rounds where id=%s for update",
            (row["round_id"],),
        )
        await self.conn.execute(
            "select id from app.dpp_requirement_pins where id=%s for update",
            (row["pin_id"],),
        )
        await self.teacher(actor, family)
        existing = await requirements.practice_teacher_approval(
            self.conn, ref(row["round_id"])
        )
        if existing:
            if ref(existing["command_id"]) != ref(command_id):
                raise ReportError("command_conflict")
            return self.approval_view(
                existing,
                issued=bool(await bookings.issued_round(self.conn, row["round_id"])),
            ), True
        if await bookings.issued_round(self.conn, row["round_id"]):
            raise ReportError("approval_unavailable")
        evidence = [
            r
            for r in await requirements.qualified_evidence_rows(
                self.conn, round_id=ref(row["round_id"]), pin_id=ref(row["pin_id"])
            )
            if r["branch"] in practice_policy.QUALIFIED_BRANCHES
        ]
        if not evidence:
            raise ReportError("approval_requires_session")
        chosen = evidence[-1]
        if self.issuer is None:
            raise ReportError("processing_unavailable")
        try:
            async with self.conn.transaction():
                approval = await repo.one(
                    self.conn,
                    """insert into app.dpp_practice_teacher_approvals(round_id,pin_id,teacher_subject_id,evidence_id,command_id)
                  values(%s,%s,%s,%s,%s) returning *""",
                    (row["round_id"], row["pin_id"], actor, chosen["id"], command_id),
                )
        except UniqueViolation:
            # Round retries are serialized above. The remaining unique command
            # binding cannot be reused for another learner, family or round.
            raise ReportError("command_conflict") from None
        b = await repo.lock_booking(
            self.conn, actor, await repo.booking(self.conn, chosen["booking_id"])
        )
        counts = await requirements.practice_facts(
            self.conn, round_id=ref(row["round_id"]), pin_id=ref(row["pin_id"])
        )
        if practice_policy.fulfilled(b, counts) and self.issuer is not None:
            receipt = await repo.one(
                self.conn,
                "select id from app.dpp_response_receipts where response_event_id=%s",
                (chosen["response_event_id"],),
            )
            try:
                await self.issuer(self.conn, b, ref(receipt["id"]) if receipt else None)
            except IssuanceEvidenceBlockedError:
                # The approval rolls back with the transaction; the teacher can try again
                # once the named chain fault is repaired.
                raise ReportError("processing_unavailable") from None
        return self.approval_view(
            approval,
            issued=bool(await bookings.issued_round(self.conn, row["round_id"])),
        ), False

    async def failed_sessions(self, actor, limit=100):
        """Aveli's read of failed sessions across every family, newest first (rule 6)."""
        practice_access.require_open()
        subject = await repo.subject(self.conn, actor)
        if (
            not subject
            or subject["role"] != "admin"
            or subject["deletion_state"] != "active"
        ):
            raise ReportError("access_denied")
        rows = await repo.many(
            self.conn,
            """select b.id from app.dpp_practice_bookings b
          join lateral (select * from app.dpp_response_events e where e.booking_id=b.id
                        order by e.event_order desc limit 1) e on true
          join app.dpp_session_revisions v on v.id=b.session_revision_id
          join app.dpp_requirement_pins pin on pin.id=b.pin_id
          join app.dpp_requirement_versions rv on rv.id=pin.version_id
          where e.event_kind<>'withdraw' and (not e.session_received or not e.session_satisfied
                or not e.not_family_member or v.duration_minutes<>rv.required_duration_minutes)
          order by b.starts_at desc,b.id limit %s""",
            (limit,),
        )
        items = []
        for row in rows:
            b = await repo.booking(self.conn, row["id"])
            outcome = await self.session_outcome(b)
            # READ COMMITTED may observe a correction after the ID selection.
            # The failed-session surface must never deliver an approved or
            # withdrawn result from that newer observation.
            if outcome["result"] != "failed":
                continue
            items.append(
                {
                    "booking_ref": ref(b["id"]),
                    "course_family_id": ref(b["family_id"]),
                    "qualification_round_ref": ref(b["round_id"]),
                    "student_display_name": await self.profile(
                        b["provider_subject_id"]
                    ),
                    "recipient_display_name": await self.profile(
                        b["recipient_subject_id"]
                    ),
                    "schedule_display": swedish_time.format_booking_schedule(
                        b["starts_at"], b["ends_at"]
                    ),
                    "session_outcome": outcome,
                }
            )
        return {
            "items": items,
            "presentation": presentation("teacher.outcome.failed_list"),
        }

    async def teacher_list(self, actor, family, cursor=None):
        await self.teacher(actor, family)
        # Account locks precede family/round locks even when a list spans learners.
        candidates = await repo.many(
            self.conn,
            "select id,provider_subject_id,recipient_subject_id from app.dpp_practice_bookings where family_id=%s",
            (family,),
        )
        await repo.lock(
            self.conn,
            [actor] + [v for b in candidates for k, v in b.items() if k != "id"],
            [family],
        )
        await self.teacher(actor, family)
        captured = {ref(v) for b in candidates for k, v in b.items() if k != "id"} | {
            ref(actor)
        }
        current = await repo.many(
            self.conn,
            "select provider_subject_id,recipient_subject_id from app.dpp_practice_bookings where family_id=%s",
            (family,),
        )
        if any(ref(v) not in captured for b in current for v in b.values()):
            # Retry from account discovery. Never acquire a new account under
            # the family lock, including through a nested C2 workspace read.
            raise ReportError("processing_unavailable")
        context = ["teacher-practice", ref(family), "start_id_asc"]
        after = self.decode_cursor(cursor, actor, context)
        sql = "select id,starts_at from app.dpp_practice_bookings where family_id=%s"
        params = [family]
        if after:
            sql += " and (starts_at,id)>(%s::timestamptz,%s::uuid)"
            params.extend(after)
        rows = await repo.many(
            self.conn, sql + " order by starts_at,id limit 51", params
        )
        rows, next_cursor, list_presentation = self.page(actor, context, rows)
        items = []
        for row in rows:
            b = await repo.booking(self.conn, row["id"])
            student, recipient = (
                await self.profile(b["provider_subject_id"]),
                await self.profile(b["recipient_subject_id"]),
            )
            try:
                if b["policy_kind"] == practice_policy.TEACHER_SET:
                    # This teacher projection adds approval/count facts. Until
                    # P10A opens it, retain the unavailable qualification view;
                    # the learner's own workspace is a separate existing read.
                    practice_access.require_open()
                workspace = await self.workspace(
                    ref(b["provider_subject_id"]), ref(family), ref(b["round_id"])
                )
                qualification = {
                    k: workspace[k]
                    for k in ("state", "qualification_progress", "presentation")
                }
            except PracticeError:
                qualification = {
                    "state": "unavailable",
                    "presentation": presentation("qualification.unavailable"),
                }
            relation = await repo.relationships(self.conn, b)
            items.append(
                {
                    "booking_ref": ref(b["id"]),
                    "qualification_round_ref": ref(b["round_id"]),
                    "student_display_name": student,
                    "student_name_presentation": None
                    if student
                    else presentation("identity.unavailable"),
                    "recipient_display_name": recipient,
                    "recipient_name_presentation": None
                    if recipient
                    else presentation("identity.unavailable"),
                    "schedule_display": swedish_time.format_booking_schedule(
                        b["starts_at"], b["ends_at"]
                    ),
                    "qualification": qualification,
                    "own_teacher_recipient": relation["own_teacher"],
                    "mutual_confirmation": relation["mutual"],
                    "relationship_presentations": [
                        presentation("relationship." + key)
                        for key, enabled in relation.items()
                        if enabled
                    ],
                    "actions": [
                        action(
                            "view_teacher_reflection",
                            course_family_id=ref(family),
                            booking_ref=ref(b["id"]),
                        )
                    ],
                }
            )
            if practice_access.is_open():
                items[-1].update(
                    session_outcome=await self.session_outcome(b),
                    practice_approval=self.approval_action(family, b, qualification),
                )
        return {
            "items": items,
            "next_cursor": next_cursor,
            "list_presentation": list_presentation,
            "presentation": presentation("teacher.body", "teacher.title"),
        }
