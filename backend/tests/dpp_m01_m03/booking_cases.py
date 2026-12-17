"""Real PostgreSQL C3 proofs. Disposable subjects only; no secret-bearing output."""

import asyncio
import hashlib
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from psycopg.types.json import Jsonb
from tests.dpp_m01_m03.terms_fixture import accepted_practice_terms
from app.repositories import practice_bookings as repo
from app.services.practice_booking_service import PracticeService, PracticeError
from app.services.swedish_time import to_swedish
from app.schemas.practice_bookings import (
    ContactWrite,
    LinkWrite,
    SlotWrite,
    BookingAccept,
    CommandWrite,
)

KEY = "synthetic-c3-test-signing-key-00000000000000"
BASE = "https://synthetic.example.test"


def require(value, message="C3 invariant failed"):
    if not value:
        raise AssertionError(message)


async def seed_pending(conn, *, include_pass_binding=True, reflection_entry=None, teacher_set=None):
    """``teacher_set``: the course teacher's own number for the teacher_set_recipients policy."""
    d = {
        k: uuid4()
        for k in "teacher admin provider recipient other family course lesson assessment version attempt template draft requirement_version round pin start_command pass_binding".split()
    }
    if reflection_entry is not None:
        d["family"] = reflection_entry["family_id"]
    now = datetime.now(timezone.utc)
    async with conn.transaction():
        for who, role in [
            ("teacher", "teacher"),
            ("admin", "admin"),
            ("provider", "learner"),
            ("recipient", "learner"),
            ("other", "learner"),
        ]:
            await conn.execute(
                "insert into app.auth_subjects(user_id,email,role,onboarding_state) values(%s,%s,%s,'completed')",
                (d[who], f"{d[who]}@example.test", role),
            )
        for who in ("provider", "recipient", "other", "teacher"):
            await conn.execute(
                "insert into app.memberships(user_id,status,source) values(%s,'active','free')",
                (d[who],),
            )
        await conn.execute(
            "insert into app.course_families(id,name,teacher_id) values(%s,'Synthetic M03 Family',%s)",
            (d["family"], d["teacher"]),
        )
        await conn.execute(
            "insert into app.assessment_family_protocols(family_id) values(%s)",
            (d["family"],),
        )
        await conn.execute(
            "insert into app.courses(id,teacher_id,title,slug,course_group_id,group_position) values(%s,%s,'Synthetic Course',%s,%s,0)",
            (d["course"], d["teacher"], str(d["course"]), d["family"]),
        )
        await conn.execute(
            "insert into app.lessons(id,course_id,lesson_title,position) values(%s,%s,'Synthetic Lesson',1)",
            (d["lesson"], d["course"]),
        )
        await conn.execute(
            "insert into app.assessments(id,course_family_id,scope,title,served_question_count,author_user_id) values(%s,%s,'family','Synthetic Exam',20,%s)",
            (d["assessment"], d["family"], d["teacher"]),
        )
        await conn.execute(
            "insert into app.assessment_versions(id,assessment_id,version,published_at,published_by,question_bank_hash,lesson_ids,operator_approved_by,operator_approved_at) values(%s,%s,1,%s,%s,%s,%s,%s,%s)",
            (
                d["version"],
                d["assessment"],
                now,
                d["teacher"],
                "a" * 64,
                [d["lesson"]],
                d["admin"],
                now,
            ),
        )
        await conn.execute(
            "insert into app.assessment_attempts(id,user_id,version_id,served_question_ids,question_count,started_at,submitted_at,correct_count,passed,conduct_accepted_at) values(%s,%s,%s,%s,20,%s,%s,20,true,%s)",
            (
                d["attempt"],
                d["provider"],
                d["version"],
                [uuid4() for _ in range(20)],
                now - timedelta(minutes=1),
                now,
                now,
            ),
        )
        await conn.execute(
            "insert into app.assessment_conduct_acceptances(attempt_id,text_version,bundle_id,locale,bundle_hash,ratification_id,accepted_at,evidence_kind) values(%s,1,'synthetic-m03','sv-SE',%s,'synthetic-proof',%s,'direct')",
            (d["attempt"], "b" * 64, now),
        )
        await conn.execute(
            "insert into app.assessment_diploma_attempt_states(attempt_id,user_id,course_family_id,is_open,registration_kind,registration_ref) values(%s,%s,%s,false,'new','synthetic:m03')",
            (d["attempt"], d["provider"], d["family"]),
        )
        await conn.execute(
            "insert into app.assessment_attempt_commands(user_id,command_id,action,request_hash,attempt_id,resolution,original_http_status) values(%s,%s,'start',%s,%s,'started',201)",
            (d["provider"], d["start_command"], "e" * 64, d["attempt"]),
        )
        await conn.execute(
            "insert into app.credential_definitions(course_family_id,title,title_status,title_approved_by,title_approved_at,examiner_user_id,examiner_signature_name,family_assessment_id,quality_assurance_confirmed_by,quality_assurance_confirmed_at,active) values(%s,'Synthetic Diploma','approved',%s,%s,%s,'Synthetic Teacher',%s,%s,%s,true)",
            (
                d["family"],
                d["admin"],
                now,
                d["teacher"],
                d["assessment"],
                d["admin"],
                now,
            ),
        )
        policy = "synthetic-m03-contact-" + str(d["family"])
        await conn.execute(
            "insert into app.dpp_data_policies(policy_ref,category,authority_ref,authority_sha256,approved_at,actor_subject_id) values(%s,'contact','synthetic:test-policy',%s,%s,%s)",
            (policy, "c" * 64, now, d["admin"]),
        )
        definition = {
            "variants": [
                {
                    "variant_id": "synthetic",
                    "fields": [
                        {
                            "field_id": "reflection",
                            "type": "text",
                            "required": True,
                            "max_length": 1000,
                        }
                    ],
                }
            ]
        }
        definition_ref = "synthetic:" + str(d["template"])
        if reflection_entry is not None:
            definition = reflection_entry["definition_json"]
            definition_ref = reflection_entry["definition_ref"]
            policy = "DPP-A12-RETENTION-2026-10-29-v1"
            await conn.execute(
                """insert into app.dpp_data_policies
                   (policy_ref,category,authority_ref,authority_sha256,retention_months,
                    anchor_code,approved_at,actor_subject_id)
                   values(%s,'A12','synthetic:adopted-report-policy',%s,12,'first_saved_at',%s,%s)
                   on conflict(policy_ref) do nothing""",
                (policy, "c" * 64, now, d["admin"]),
            )
        await conn.execute(
            "insert into app.dpp_reflection_templates(id,family_id,definition_ref,definition_sha256,definition_json,policy_ref,label,authority_ref) values(%s,%s,%s,%s,%s,%s,'Synthetic Template','synthetic:test')",
            (
                d["template"],
                d["family"],
                definition_ref,
                hashlib.sha256(
                    json.dumps(
                        definition, ensure_ascii=False, sort_keys=True, separators=(",", ":")
                    ).encode()
                ).hexdigest(),
                Jsonb(definition),
                policy,
            ),
        )
        await conn.execute(
            "insert into app.dpp_requirement_drafts(id,family_id,revision,policy_kind,minimum_unique_recipients,required_duration_minutes,method_text,reflection_template_id,authored_by_subject_id) values(%s,%s,1,%s,%s,30,'Synthetic method',%s,%s)",
            (d["draft"], d["family"], "teacher_set_recipients" if teacher_set else "three_diploma_peers_or_one_teacher", teacher_set, d["template"], d["teacher"]),
        )
        await conn.execute(
            "insert into app.dpp_requirement_versions(id,family_id,version,draft_id,policy_kind,minimum_unique_recipients,policy_ref,required_duration_minutes,method_text,reflection_template_id,published_by_subject_id) values(%s,%s,1,%s,%s,%s,'synthetic:policy',30,'Synthetic method',%s,%s)",
            (
                d["requirement_version"],
                d["family"],
                d["draft"],
                "teacher_set_recipients" if teacher_set else "three_diploma_peers_or_one_teacher",
                teacher_set,
                d["template"],
                d["teacher"],
            ),
        )
        await conn.execute(
            "insert into app.dpp_family_requirement_heads(family_id,version_id) values(%s,%s)",
            (d["family"], d["requirement_version"]),
        )
        await conn.execute(
            "insert into app.dpp_qualification_rounds(id,subject_id,family_id,ordinal,opening_kind,first_attempt_id,asmt_start_command_id) values(%s,%s,%s,1,'new_start',%s,%s)",
            (d["round"], d["provider"], d["family"], d["attempt"], d["start_command"]),
        )
        await conn.execute(
            "insert into app.dpp_subtest_admissions(round_id,admission_kind,attempt_id,conduct_attempt_id,accepted_start_at,registration_ref,source_start_command_id) select %s,'captured_start_set',id,id,started_at,'synthetic:m03',%s from app.assessment_attempts where id=%s",
            (d["round"], d["start_command"], d["attempt"]),
        )
        await conn.execute(
            "insert into app.dpp_subject_round_heads(subject_id,family_id,round_id) values(%s,%s,%s)",
            (d["provider"], d["family"], d["round"]),
        )
        await conn.execute(
            "insert into app.dpp_requirement_pins(id,round_id,subject_id,family_id,version_id,passed_attempt_id) values(%s,%s,%s,%s,%s,%s)",
            (
                d["pin"],
                d["round"],
                d["provider"],
                d["family"],
                d["requirement_version"],
                d["attempt"],
            ),
        )
        if include_pass_binding:
            await conn.execute(
                """insert into app.dpp_pass_bindings(id,pin_id,attempt_id,conduct_attempt_id,assessment_version_id,passed_at,enrollment_source_provenance,definition_family_id,definition_active_at_pass,title,examiner_subject_id,examiner_signature_name,title_approved_by_subject_id,title_approved_at,qa_confirmed_by_subject_id,qa_confirmed_at,operator_approved_by_subject_id,operator_approved_at)
              select %s,%s,a.id,a.id,a.version_id,a.submitted_at,'purchase',df.course_family_id,true,df.title,df.examiner_user_id,df.examiner_signature_name,df.title_approved_by,df.title_approved_at,df.quality_assurance_confirmed_by,df.quality_assurance_confirmed_at,v.operator_approved_by,v.operator_approved_at
              from app.assessment_attempts a join app.assessment_versions v on v.id=a.version_id join app.credential_definitions df on df.course_family_id=%s where a.id=%s""",
                (d["pass_binding"], d["pin"], d["family"], d["attempt"]),
            )
    return d


def service(conn):
    return PracticeService(conn, signing_key=KEY, frontend_url=BASE)


async def write(conn, actor, operation, payload, **context):
    async with conn.transaction():
        return await service(conn).mutate(
            str(actor),
            operation,
            payload,
            **{k: str(v) if v is not None else None for k, v in context.items()},
        )


async def setup_offer(conn, d, *, hours=4):
    contact, _ = await write(
        conn,
        d["provider"],
        "contact_write",
        ContactWrite(
            command_id=uuid4(),
            expected_revision=None,
            provider_given_name="Testnamn",
            phone_number="+46701740607",
        ),
    )
    link, _ = await write(
        conn,
        d["provider"],
        "link_issue",
        LinkWrite(command_id=uuid4(), expected_link_ref=None, mode="issue_new"),
        family=d["family"],
        round_ref=d["round"],
    )
    token = link["link"]["invitation_url"].rsplit("/", 1)[1]
    start = (datetime.now(timezone.utc) + timedelta(hours=hours)).replace(
        second=0, microsecond=0
    )
    slot, _ = await write(
        conn,
        d["provider"],
        "slot_create",
        SlotWrite(
            command_id=uuid4(),
            starts_at=to_swedish(start).isoformat(),
            duration_minutes=30,
        ),
        family=d["family"],
        round_ref=d["round"],
    )
    return contact, link, token, slot


async def run(conn, connect=None):
    results = []

    async def case(name, fn):
        try:
            await fn()
            results.append(
                {
                    "id": "m03." + name,
                    "status": "PASS",
                    "detail": "Disposable PostgreSQL invariant verified",
                }
            )
        except Exception as exc:
            # No raw exception string: psycopg diagnostics can include tuple data.
            results.append(
                {"id": "m03." + name, "status": "FAIL", "detail": type(exc).__name__}
            )

    async def refused(fn, code):
        try:
            await fn()
        except PracticeError as exc:
            require(exc.code == code, "Wrong sanitized refusal")
            return
        raise AssertionError("Operation unexpectedly accepted")

    try:
        d = await seed_pending(conn)
        contact, link, token, slot = await setup_offer(conn, d)
    except Exception as exc:
        return [{"id": "m03.fixture", "status": "FAIL", "detail": type(exc).__name__}]
    command = uuid4()
    payload = BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=command, slot_ref=slot["slot_ref"])
    booking = None

    async def free_member():
        nonlocal booking
        booking, replay = await write(
            conn, d["recipient"], "booking_accept", payload, token=token
        )
        require(not replay)
        require(booking["viewer"] == "recipient")
        require(booking["phone"] is not None)
        count = await repo.one(
            conn,
            "select count(*) as n from app.dpp_recipient_qualifications q join app.dpp_recipient_admissions a on a.id=q.admission_id where a.booking_id=%s",
            (booking["booking_ref"],),
        )
        require(count["n"] == 0, "Ordinary training fabricated a qualification")
        row = await repo.one(
            conn,
            "select count(*) as n from app.dpp_participant_time_claims where booking_id=%s and active",
            (booking["booking_ref"],),
        )
        require(row["n"] == 2)

    await case("free_member_separate_qualification", free_member)
    if booking is None:
        return results

    async def replay():
        result, replayed = await write(
            conn, d["recipient"], "booking_accept", payload, token=token
        )
        require(replayed)
        require(result["booking_ref"] == booking["booking_ref"])
        count = await repo.one(
            conn,
            "select count(*) as n from app.dpp_recipient_admissions where booking_id=%s",
            (booking["booking_ref"],),
        )
        require(count["n"] == 1)

    await case("durable_command_replay", replay)

    async def conflict():
        await refused(
            lambda: write(
                conn,
                d["recipient"],
                "booking_accept",
                BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=command, slot_ref=uuid4()),
                token=token,
            ),
            "practice_command_conflict",
        )
        await refused(
            lambda: write(
                conn,
                d["recipient"],
                "booking_cancel",
                CommandWrite(command_id=command),
                ref=booking["booking_ref"],
            ),
            "practice_command_conflict",
        )

    await case("command_binds_target_and_operation", conflict)

    async def private():
        own = await service(conn).booking_read(
            str(d["provider"]), booking["booking_ref"]
        )
        require("phone" not in own)
        require("response_receipt" not in own)
        await refused(
            lambda: service(conn).booking_read(str(d["other"]), booking["booking_ref"]),
            "practice_not_found",
        )
        invitation = await service(conn).invitation(str(d["other"]), token)
        require("phone" not in invitation)
        require("qualification_progress" not in invitation)
        require("qualification_round_ref" not in invitation)

    await case("privacy_direction_and_nonparty_denial", private)

    async def ada_blocks_live_both_parties():
        from app.repositories import account_deletion as ada_repo
        from app.services import account_deletion_service as ada

        for actor in (d["provider"], d["recipient"]):
            count = await ada_repo.count_live_practice_bookings(actor, conn=conn)
            require(count == 1)
            try:
                await ada_repo.require_practice_bookings_finished(conn, actor)
            except ada_repo.PracticeBookingNotFinished:
                pass
            else:
                raise AssertionError("Live booking allowed account closure")
            projected = ada._self_service_taxonomy_from_dry_run(
                {
                    "dependencies": [
                        {
                            "surface": ada_repo.PRACTICE_LIVE_BOOKING_SURFACE,
                            "row_count": count,
                            "blocking": True,
                            "classification": "LEGALLY_AUDIT_PRESERVED",
                        }
                    ]
                }
            )
            blockers = [
                b
                for b in projected["hard_blockers"]
                if b["code"] == "practice_booking_not_finished"
            ]
            require(len(blockers) == 1)
            require(bool(blockers[0]["message"]))

    await case(
        "ada_preflight_and_locked_execution_block_live_participants",
        ada_blocks_live_both_parties,
    )

    async def contact_revision():
        saved, _ = await write(
            conn,
            d["provider"],
            "contact_write",
            ContactWrite(
                command_id=uuid4(),
                expected_revision=contact["revision_ref"],
                provider_given_name="Nytt testnamn",
                phone_number="+46701740607",
            ),
        )
        read = await service(conn).booking_read(
            str(d["recipient"]), booking["booking_ref"]
        )
        require(
            read["provider_display_name"] == "Testnamn", "Booking name was not frozen"
        )
        require(
            read["phone"]["number"].endswith("002"),
            "Current phone revision was not used",
        )
        await refused(
            lambda: write(
                conn,
                d["provider"],
                "contact_write",
                ContactWrite(
                    command_id=uuid4(),
                    expected_revision=contact["revision_ref"],
                    provider_given_name="Stale",
                    phone_number="+46701740607",
                ),
            ),
            "practice_revision_conflict",
        )

    await case("current_phone_frozen_name_and_cas", contact_revision)

    async def rotate():
        rotated, _ = await write(
            conn,
            d["provider"],
            "link_rotate",
            LinkWrite(
                command_id=uuid4(),
                expected_link_ref=link["link"]["link_ref"],
                mode="rotate_current",
            ),
            family=d["family"],
            round_ref=d["round"],
        )
        require(rotated["link"]["created_at"] == link["link"]["created_at"])
        require(rotated["link"]["expires_at"] == link["link"]["expires_at"])
        await refused(
            lambda: service(conn).invitation(str(d["other"]), token),
            "practice_link_unavailable",
        )
        result, replayed = await write(
            conn, d["recipient"], "booking_accept", payload, token=token
        )
        require(replayed)
        require(result["booking_ref"] == booking["booking_ref"])

    await case("rotation_preserves_deadline_and_original_replay", rotate)

    async def cancellation():
        cancelled, _ = await write(
            conn,
            d["recipient"],
            "booking_cancel",
            CommandWrite(command_id=uuid4()),
            ref=booking["booking_ref"],
        )
        require(cancelled["state"] == "cancelled")
        require(cancelled["phone"] is None)
        require(
            not any(a["kind"] == "open_rebooking" for a in cancelled["actions"]),
            "Rotated context supplied new bearer",
        )
        count = await repo.one(
            conn,
            "select count(*) as n from app.dpp_participant_time_claims where booking_id=%s and active",
            (booking["booking_ref"],),
        )
        require(count["n"] == 0)
        await refused(
            lambda: write(
                conn,
                d["recipient"],
                "booking_accept",
                BookingAccept(
                    terms_acceptance=accepted_practice_terms(),
                    command_id=uuid4(),
                    slot_ref=slot["slot_ref"],
                    rebooks_booking_ref=booking["booking_ref"],
                ),
                token=token,
            ),
            "practice_link_unavailable",
        )
        old = await service(conn).booking_read(
            str(d["recipient"]), booking["booking_ref"]
        )
        require(old["state"] == "cancelled")
        from app.repositories import account_deletion as ada_repo

        await ada_repo.require_practice_bookings_finished(conn, d["recipient"])

    await case("cancellation_then_failed_rebooking_stays_cancelled", cancellation)

    async def member_proof():
        await conn.execute(
            "update app.memberships set status='inactive' where user_id=%s",
            (d["other"],),
        )
        await conn.commit()
        current = await service(conn).link_read(
            str(d["provider"]), str(d["family"]), str(d["round"])
        )
        current_token = current["link"]["invitation_url"].rsplit("/", 1)[1]
        await refused(
            lambda: service(conn).invitation(str(d["other"]), current_token),
            "practice_recipient_ineligible",
        )

    await case("app_entry_is_not_membership_proof", member_proof)

    async def cursor_binding():
        svc = service(conn)
        c = svc.cursor(
            str(d["recipient"]),
            ["bookings", "both", "start_id_asc"],
            (slot["starts_at"], slot["slot_ref"]),
        )
        require(
            svc.decode_cursor(
                c, str(d["recipient"]), ["bookings", "both", "start_id_asc"]
            )
            is not None
        )
        await refused(
            lambda: svc.booking_list(str(d["provider"]), c), "practice_request_invalid"
        )
        try:
            svc.decode_cursor(c, str(d["recipient"]), ["slots"])
        except PracticeError as exc:
            require(exc.code == "practice_request_invalid")
        else:
            raise AssertionError("Cursor accepted wrong route")

    await case("cursor_actor_route_order_bound", cursor_binding)

    async def teacher_accept():
        current = await service(conn).link_read(
            str(d["provider"]), str(d["family"]), str(d["round"])
        )
        current_token = current["link"]["invitation_url"].rsplit("/", 1)[1]
        accepted, _ = await write(
            conn,
            d["teacher"],
            "booking_accept",
            BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=uuid4(), slot_ref=slot["slot_ref"]),
            token=current_token,
        )
        row = await repo.one(
            conn,
            "select count(*) as n from app.dpp_recipient_qualifications q join app.dpp_recipient_admissions a on a.id=q.admission_id where a.booking_id=%s and q.branch='teacher'",
            (accepted["booking_ref"],),
        )
        require(row["n"] == 1)

    await case("canonical_teacher_snapshot", teacher_accept)

    async def no_commerce():
        row = await repo.one(
            conn,
            "select count(*) as n from app.dpp_session_revisions v join app.dpp_practice_sessions s on s.id=v.session_id where s.round_id=%s and (v.mode<>'practice' or v.practice_price_minor<>0 or v.commerce_authority_ref is not null)",
            (d["round"],),
        )
        require(row["n"] == 0)
        row = await repo.one(
            conn,
            "select count(*) as n from app.dpp_reservations where provider_subject_id=%s",
            (d["provider"],),
        )
        require(row["n"] == 0)

    await case("zero_price_without_reservation_or_payment", no_commerce)

    async def cross_role_overlap_and_adjacency():
        from psycopg.errors import ExclusionViolation

        f = await seed_pending(conn)
        _, _, other_token, other_slot = await setup_offer(conn, f, hours=12)
        same_start = other_slot["starts_at"]
        own_slot, _ = await write(
            conn,
            d["provider"],
            "slot_create",
            SlotWrite(
                command_id=uuid4(),
                starts_at=to_swedish(same_start).isoformat(),
                duration_minutes=30,
            ),
            family=d["family"],
            round_ref=d["round"],
        )
        current = await service(conn).link_read(
            str(d["provider"]), str(d["family"]), str(d["round"])
        )
        own_token = current["link"]["invitation_url"].rsplit("/", 1)[1]
        accepted, _ = await write(
            conn,
            f["provider"],
            "booking_accept",
            BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=uuid4(), slot_ref=own_slot["slot_ref"]),
            token=own_token,
        )
        try:
            await write(
                conn,
                d["provider"],
                "booking_accept",
                BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=uuid4(), slot_ref=other_slot["slot_ref"]),
                token=other_token,
            )
        except ExclusionViolation:
            pass
        else:
            raise AssertionError("Cross-role overlapping claims admitted")
        count = await repo.one(
            conn,
            "select count(*) as n from app.dpp_practice_bookings where slot_id=%s",
            (other_slot["slot_ref"],),
        )
        require(count["n"] == 0)
        adjacent, _ = await write(
            conn,
            f["provider"],
            "slot_create",
            SlotWrite(
                command_id=uuid4(),
                starts_at=to_swedish(other_slot["ends_at"]).isoformat(),
                duration_minutes=30,
            ),
            family=f["family"],
            round_ref=f["round"],
        )
        booked, _ = await write(
            conn,
            d["provider"],
            "booking_accept",
            BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=uuid4(), slot_ref=adjacent["slot_ref"]),
            token=other_token,
        )
        require(booked["state"] == "booked")

    await case(
        "cross_role_family_overlap_and_adjacent_interval",
        cross_role_overlap_and_adjacency,
    )

    async def frozen_pin_after_publication():
        draft = uuid4()
        version = uuid4()
        async with conn.transaction():
            await conn.execute(
                "insert into app.dpp_requirement_drafts(id,family_id,revision,policy_kind,required_duration_minutes,method_text,reflection_template_id,authored_by_subject_id) values(%s,%s,2,'three_diploma_peers_or_one_teacher',45,'Later synthetic method',%s,%s)",
                (draft, d["family"], d["template"], d["teacher"]),
            )
            await conn.execute(
                "insert into app.dpp_requirement_versions(id,family_id,version,draft_id,policy_kind,policy_ref,required_duration_minutes,method_text,reflection_template_id,published_by_subject_id) values(%s,%s,2,%s,'three_diploma_peers_or_one_teacher','synthetic:policy',45,'Later synthetic method',%s,%s)",
                (version, d["family"], draft, d["template"], d["teacher"]),
            )
            await conn.execute(
                "update app.dpp_family_requirement_heads set version_id=%s where family_id=%s",
                (version, d["family"]),
            )
        workspace = await service(conn).workspace(
            str(d["provider"]), str(d["family"]), str(d["round"])
        )
        require(workspace["requirements_version_ref"] == str(d["requirement_version"]))
        require(workspace["required_duration_minutes"] == 30)
        future = to_swedish(
            (datetime.now(timezone.utc) + timedelta(hours=24)).replace(
                second=0, microsecond=0
            )
        ).isoformat()
        await refused(
            lambda: write(
                conn,
                d["provider"],
                "slot_create",
                SlotWrite(command_id=uuid4(), starts_at=future, duration_minutes=45),
                family=d["family"],
                round_ref=d["round"],
            ),
            "practice_time_invalid",
        )
        pin = await repo.one(
            conn,
            "select version_id from app.dpp_requirement_pins where id=%s",
            (d["pin"],),
        )
        require(pin["version_id"] == d["requirement_version"])

    await case(
        "new_publication_does_not_repin_or_change_duration",
        frozen_pin_after_publication,
    )

    async def expiry_and_horizon():
        f = await seed_pending(conn)
        await setup_offer(conn, f, hours=20)
        future = (datetime.now(timezone.utc) + timedelta(hours=2161)).replace(
            second=0, microsecond=0
        )
        await refused(
            lambda: write(
                conn,
                f["provider"],
                "slot_create",
                SlotWrite(
                    command_id=uuid4(),
                    starts_at=to_swedish(future).isoformat(),
                    duration_minutes=30,
                ),
                family=f["family"],
                round_ref=f["round"],
            ),
            "practice_time_invalid",
        )
        current = await repo.current_link(conn, f["provider"], f["family"], f["round"])
        expired = uuid4()
        expired_token = service(conn).token(expired)
        async with conn.transaction():
            await repo.save_link(
                conn,
                expired,
                f["provider"],
                f["family"],
                f["round"],
                hashlib.sha256(expired_token.encode()).digest(),
                datetime.now(timezone.utc) - timedelta(hours=2161),
                datetime.now(timezone.utc) - timedelta(hours=1),
                current["id"],
            )
        await refused(
            lambda: service(conn).invitation(str(f["recipient"]), expired_token),
            "practice_link_unavailable",
        )

    await case("elapsed_horizon_and_expired_link", expiry_and_horizon)

    async def normalized_slot_command():
        command = uuid4()
        start = to_swedish(
            (datetime.now(timezone.utc) + timedelta(hours=28)).replace(
                second=0, microsecond=0
            )
        )
        created, _ = await write(
            conn,
            d["provider"],
            "slot_create",
            SlotWrite(
                command_id=command,
                starts_at=start.isoformat(timespec="minutes"),
                duration_minutes=30,
            ),
            family=d["family"],
            round_ref=d["round"],
        )
        replay, replayed = await write(
            conn,
            d["provider"],
            "slot_create",
            SlotWrite(
                command_id=command,
                starts_at=start.isoformat(timespec="seconds"),
                duration_minutes=30,
            ),
            family=d["family"],
            round_ref=d["round"],
        )
        require(replayed)
        require(created["slot_ref"] == replay["slot_ref"])

    await case("command_binds_normalized_instant", normalized_slot_command)

    async def integrity_recovery_has_exact_c2_shape():
        from app.services.practice_booking_service import WorkspaceRecovery
        from app.routes.practice_bookings import error_response

        f = await seed_pending(conn, include_pass_binding=False)
        try:
            await service(conn).workspace(
                str(f["provider"]), str(f["family"]), str(f["round"])
            )
        except WorkspaceRecovery as exc:
            response = error_response(exc)
            body = json.loads(response.body)
            require(response.status_code == 409)
            require(set(body) == {"detail"})
            require(body["detail"]["read_state"] == "recovery")
            require(body["detail"]["code"] == "qualification_evidence_unavailable")
            require(body["detail"]["recovery"]["state"] == "required")
            require("data" not in body and "text_bundles" not in body)
        else:
            raise AssertionError("Broken original pass produced success workspace")

    await case(
        "broken_pass_preserves_exact_c2_recovery_refusal",
        integrity_recovery_has_exact_c2_shape,
    )

    async def paid_revision_cannot_enter_free_accept():
        from app.services.swedish_time import booking_local_components

        f = await seed_pending(conn)
        _, _, offer_token, offer_slot = await setup_offer(conn, f, hours=44)
        revision = uuid4()
        pro_slot = uuid4()
        start = datetime.now(timezone.utc) + timedelta(hours=48)
        async with conn.transaction():
            await conn.execute(
                "insert into app.dpp_session_revisions(id,session_id,revision,mode,title,method_version_id,duration_minutes,commerce_authority_ref) select %s,v.session_id,2,'pro','Synthetic future mode',v.method_version_id,30,'synthetic:test-only' from app.dpp_session_revisions v join app.dpp_practice_slots s on s.session_revision_id=v.id where s.id=%s",
                (revision, offer_slot["slot_ref"]),
            )
            await repo.create_slot(
                conn,
                pro_slot,
                revision,
                start,
                start + timedelta(minutes=30),
                *booking_local_components(start),
            )
        invitation = await service(conn).invitation(str(f["recipient"]), offer_token)
        require(all(item["slot_ref"] != str(pro_slot) for item in invitation["slots"]))
        await refused(
            lambda: write(
                conn,
                f["recipient"],
                "booking_accept",
                BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=uuid4(), slot_ref=pro_slot),
                token=offer_token,
            ),
            "practice_slot_unavailable",
        )

    await case(
        "future_paid_revision_cannot_bypass_commerce_via_free_booking",
        paid_revision_cannot_enter_free_accept,
    )

    async def elapsed_reservation_demand_expiry():
        f = await seed_pending(conn)
        _, _, offer_token, offer_slot = await setup_offer(conn, f, hours=30)
        reserve = uuid4()
        expires = datetime.now(timezone.utc) + timedelta(seconds=1.2)
        async with conn.transaction():
            await repo.lock(conn, [f["provider"], f["other"]], [f["family"]])
            await conn.execute(
                "insert into app.dpp_reservations(id,slot_id,provider_subject_id,recipient_subject_id,starts_at,ends_at,reserved_at,expires_at) values(%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    reserve,
                    offer_slot["slot_ref"],
                    f["provider"],
                    f["other"],
                    offer_slot["starts_at"],
                    offer_slot["ends_at"],
                    expires - timedelta(minutes=30),
                    expires,
                ),
            )
        await asyncio.sleep(1.3)
        accepted, _ = await write(
            conn,
            f["recipient"],
            "booking_accept",
            BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=uuid4(), slot_ref=offer_slot["slot_ref"]),
            token=offer_token,
        )
        require(accepted["state"] == "booked")
        row = await repo.one(
            conn, "select state from app.dpp_reservations where id=%s", (reserve,)
        )
        require(row["state"] == "expired")
        row = await repo.one(
            conn,
            "select count(*) as n from app.dpp_participant_time_claims where reservation_id=%s and active",
            (reserve,),
        )
        require(row["n"] == 0)
        row = await repo.one(
            conn,
            "select count(*) as n from app.dpp_reservation_events where reservation_id=%s and event_kind='expired'",
            (reserve,),
        )
        require(row["n"] == 1)

    await case(
        "late_reservation_released_on_demand_after_thirty_minutes",
        elapsed_reservation_demand_expiry,
    )

    async def paid_session_keeps_its_time_against_a_practice_booking():
        """A lapsed reservation with a paid booking that is not refunded is not ended on demand:
        its two time claims are all that holds the paid hour against a practice booking."""
        from psycopg.errors import ExclusionViolation

        from app.services import seller_money_gate as gate
        from app.services import teacher_session_service as sessions

        f = await seed_pending(conn)
        _, _, offer_token, offer_slot = await setup_offer(conn, f, hours=36)
        buyer = str(f["recipient"])  # buys a teacher's session, then is invited to practice the same hour
        teacher = str(uuid4())
        await conn.execute(
            "insert into app.auth_subjects(user_id,email,role,onboarding_state) values(%s,%s,'teacher','completed')",
            (teacher, teacher + "@example.test"),
        )

        async def allow(conn_, subject, family, at, operation, **_):
            return {"result": "allowed"}

        async def terms(conn_, seller):
            return ("terms-synthetic", "status-synthetic")

        async def standing(reservation_id):
            return await repo.one(
                conn,
                "select r.state, (select count(*) from app.dpp_participant_time_claims c where c.reservation_id=r.id and c.active) as claims "
                "from app.dpp_reservations r where r.id=%s",
                (reservation_id,),
            )

        async def practice_bookings():
            row = await repo.one(conn, "select count(*) as n from app.dpp_practice_bookings where slot_id=%s", (offer_slot["slot_ref"],))
            return row["n"]

        def accept():
            return write(conn, buyer, "booking_accept", BookingAccept(command_id=uuid4(), slot_ref=offer_slot["slot_ref"]), token=offer_token)

        old = (gate.seller_money_gate, sessions.TERMS_REFS_READER, sessions.adapter.server_mode)
        gate.seller_money_gate, sessions.TERMS_REFS_READER, sessions.adapter.server_mode = allow, terms, lambda: "test"
        try:
            async with conn.transaction():
                sold = await sessions.create_offer(conn, teacher, title="Synthetic paid session", duration_minutes=60,
                                                   price_ore=60000, starts=[offer_slot["starts_at"]])
            paid_slot = sold["slots"][0]["slot_id"]
            async with conn.transaction():
                reservation = (await sessions.reserve(conn, buyer, paid_slot))["reservation_id"]
        finally:
            gate.seller_money_gate, sessions.TERMS_REFS_READER, sessions.adapter.server_mode = old
        payment, evidence, charge, paid = uuid4(), uuid4(), "ch_" + uuid4().hex, uuid4()
        async with conn.transaction():
            await conn.execute(
                "insert into app.dpp_session_payment(id,reservation_id,checkout_ref,intent_ref,transfer_group,idempotency_ref,mode) values(%s,%s,%s,%s,%s,%s,'test')",
                (payment, reservation, "cs_" + uuid4().hex, "pi_" + uuid4().hex, "tg_" + uuid4().hex, uuid4()),
            )
            await conn.execute(
                "insert into app.dpp_verified_charge(payment_id,reservation_id,mode,evidence_ref,provider_event,charge_ref,gross_ore,currency,verified_at) values(%s,%s,'test',%s,%s,%s,60000,'SEK',clock_timestamp())",
                (payment, reservation, evidence, "evt_" + uuid4().hex, charge),
            )
            await conn.execute("insert into app.dpp_paid_booking(id,reservation_id,slot_id) values(%s,%s,%s)", (paid, reservation, paid_slot))
        async with conn.transaction():  # the passing of the 30 minutes: stored times move, the state stays
            await conn.execute("set local session_replication_role = replica")
            await conn.execute("update app.dpp_reservations set reserved_at=reserved_at-interval '31 minutes', expires_at=expires_at-interval '31 minutes' where id=%s", (reservation,))
            await conn.execute("update app.dpp_price_snapshot set frozen_at=frozen_at-interval '31 minutes', expires_at=expires_at-interval '31 minutes' where reservation_id=%s", (reservation,))
        try:
            await accept()
        except ExclusionViolation:
            pass
        else:
            raise AssertionError("A practice booking was admitted on a paid session's hour")
        row = await standing(reservation)
        require((row["state"], row["claims"]) == ("active", 2) and await practice_bookings() == 0)
        # A refund frees the hour: the lapsed reservation is then ended on demand like any other.
        day = (await repo.one(conn, "select (clock_timestamp() at time zone 'Europe/Stockholm')::date as day"))["day"]
        async with conn.transaction():
            await conn.execute(
                "insert into app.dpp_booking_adjustment(evidence_ref,booking_id,reservation_id,mode,charge_ref,payment_evidence_ref,source_ref,event_kind,parent_ref,booked_on,amount_ore) values(%s,%s,%s,'test',%s,%s,%s,'refund',%s,%s,60000)",
                (uuid4(), paid, reservation, charge, evidence, "re_" + uuid4().hex, evidence, day),
            )
        accepted, _ = await accept()
        row = await standing(reservation)
        require(accepted["state"] == "booked" and (row["state"], row["claims"]) == ("expired", 0) and await practice_bookings() == 1)

    await case(
        "paid_session_keeps_its_hour_against_a_practice_booking_until_refunded",
        paid_session_keeps_its_time_against_a_practice_booking,
    )

    async def cancellation_closes_at_actual_start():
        f = await seed_pending(conn)
        _, _, offer_token, _ = await setup_offer(conn, f, hours=32)
        start = datetime.now(timezone.utc) + timedelta(seconds=1.2)
        near, _ = await write(
            conn,
            f["provider"],
            "slot_create",
            SlotWrite(
                command_id=uuid4(),
                starts_at=to_swedish(start).isoformat(),
                duration_minutes=30,
            ),
            family=f["family"],
            round_ref=f["round"],
        )
        accepted, _ = await write(
            conn,
            f["recipient"],
            "booking_accept",
            BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=uuid4(), slot_ref=near["slot_ref"]),
            token=offer_token,
        )
        await asyncio.sleep(1.3)
        await refused(
            lambda: write(
                conn,
                f["recipient"],
                "booking_cancel",
                CommandWrite(command_id=uuid4()),
                ref=accepted["booking_ref"],
            ),
            "practice_cancellation_closed",
        )
        await refused(
            lambda: write(
                conn,
                f["other"],
                "booking_accept",
                BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=uuid4(), slot_ref=near["slot_ref"]),
                token=offer_token,
            ),
            "practice_slot_unavailable",
        )

    await case(
        "server_start_boundary_cancellation_and_late_accept",
        cancellation_closes_at_actual_start,
    )

    if connect is not None:

        async def competing():
            f = await seed_pending(conn)
            _, _, race_token, race_slot = await setup_offer(conn, f, hours=8)
            await conn.commit()

            async def accept(who):
                async with await connect() as other_conn:
                    try:
                        await write(
                            other_conn,
                            f[who],
                            "booking_accept",
                            BookingAccept(
                                terms_acceptance=accepted_practice_terms(),
                                command_id=uuid4(), slot_ref=race_slot["slot_ref"]
                            ),
                            token=race_token,
                        )
                        return "accepted"
                    except PracticeError as exc:
                        return exc.code

            outcomes = await asyncio.gather(accept("recipient"), accept("other"))
            require(outcomes.count("accepted") == 1)
            require(outcomes.count("practice_slot_unavailable") == 1)
            row = await repo.one(
                conn,
                "select count(*) as n from app.dpp_practice_bookings where slot_id=%s and status='accepted'",
                (race_slot["slot_ref"],),
            )
            require(row["n"] == 1)

        await case("real_concurrent_same_slot_at_most_one", competing)
    return results
