
from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from psycopg.errors import ExclusionViolation
from psycopg.types.json import Jsonb

from tests.dpp_m01_m03.terms_fixture import accepted_practice_terms
from app.repositories import practice_bookings as repo
from app.schemas.practice_bookings import (
    BookingAccept,
    CommandWrite,
    ContactWrite,
    LinkWrite,
    SlotWrite,
)
from app.services.practice_booking_service import PracticeError
from app.services import practice_booking_terms as terms, swedish_time


def _fixture():
    if "booking_cases" not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            "booking_cases", Path(__file__).with_name("booking_cases.py")
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules["booking_cases"] = module
        spec.loader.exec_module(module)
    return sys.modules["booking_cases"]


def require(value, message="M03 acceptance invariant failed"):
    if not value:
        raise AssertionError(message)


async def _variant_round(conn, fixture):
    """Append a new subject's coherent pin to a two-variant synthetic template.

    The original fixture's pin/template is immutable and stays untouched. This
    is setup data only, not another runtime path for creating qualification.
    """
    d = await fixture.seed_pending(conn)
    original = dict(d)
    d.update(
        provider=original["recipient"],
        recipient=original["other"],
        template=uuid4(),
        draft=uuid4(),
        requirement_version=uuid4(),
        attempt=uuid4(),
        start_command=uuid4(),
        round=uuid4(),
        pin=uuid4(),
        pass_binding=uuid4(),
    )
    policy = "synthetic-m03-variant-" + str(d["family"])
    definition = {
        "variants": [
            {
                "variant_id": variant,
                "fields": [
                    {
                        "field_id": "reflection",
                        "type": "text",
                        "required": False,
                        "max_length": 1000,
                    }
                ],
            }
            for variant in ("synthetic_first", "synthetic_second")
        ]
    }
    digest = hashlib.sha256(
        json.dumps(definition, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    async with conn.transaction():
        await conn.execute(
            """insert into app.dpp_data_policies
            (policy_ref,category,authority_ref,authority_sha256,approved_at,actor_subject_id)
            values(%s,'A12','synthetic:variant-isolation-test',%s,clock_timestamp(),%s)""",
            (policy, "c" * 64, d["admin"]),
        )
        await conn.execute(
            """insert into app.dpp_reflection_templates
            (id,family_id,definition_ref,definition_sha256,definition_json,policy_ref,label,authority_ref)
            values(%s,%s,%s,%s,%s,%s,'Synthetic two variants','synthetic:test')""",
            (
                d["template"],
                d["family"],
                "synthetic:" + str(d["template"]),
                digest,
                Jsonb(definition),
                policy,
            ),
        )
        await conn.execute(
            """insert into app.dpp_report_field_policies
            (template_id,field_id,policy_ref,readable,writable,authority_ref)
            values(%s,'reflection',%s,true,true,'synthetic:variant-isolation-test')""",
            (d["template"], policy),
        )
        await conn.execute(
            """insert into app.dpp_requirement_drafts
            (id,family_id,revision,policy_kind,required_duration_minutes,method_text,
             reflection_template_id,authored_by_subject_id)
            values(%s,%s,2,'three_diploma_peers_or_one_teacher',30,'Synthetic method',%s,%s)""",
            (d["draft"], d["family"], d["template"], d["teacher"]),
        )
        await conn.execute(
            """insert into app.dpp_requirement_versions
            (id,family_id,version,draft_id,policy_kind,policy_ref,required_duration_minutes,
             method_text,reflection_template_id,published_by_subject_id)
            values(%s,%s,2,%s,'three_diploma_peers_or_one_teacher','synthetic:policy',30,
             'Synthetic method',%s,%s)""",
            (
                d["requirement_version"],
                d["family"],
                d["draft"],
                d["template"],
                d["teacher"],
            ),
        )
        await conn.execute(
            "update app.dpp_family_requirement_heads set version_id=%s where family_id=%s",
            (d["requirement_version"], d["family"]),
        )
        await conn.execute(
            """insert into app.assessment_attempts
            (id,user_id,version_id,served_question_ids,question_count,started_at,submitted_at,
             correct_count,passed,conduct_accepted_at)
            select %s,%s,version_id,served_question_ids,question_count,started_at,submitted_at,
              correct_count,passed,conduct_accepted_at from app.assessment_attempts where id=%s""",
            (d["attempt"], d["provider"], original["attempt"]),
        )
        await conn.execute(
            """insert into app.assessment_conduct_acceptances
            (attempt_id,text_version,bundle_id,locale,bundle_hash,ratification_id,accepted_at,evidence_kind)
            select %s,text_version,bundle_id,locale,bundle_hash,ratification_id,accepted_at,evidence_kind
            from app.assessment_conduct_acceptances where attempt_id=%s""",
            (d["attempt"], original["attempt"]),
        )
        await conn.execute(
            """insert into app.assessment_diploma_attempt_states
            (attempt_id,user_id,course_family_id,is_open,registration_kind,registration_ref)
            values(%s,%s,%s,false,'new','synthetic:m03-variant')""",
            (d["attempt"], d["provider"], d["family"]),
        )
        await conn.execute(
            """insert into app.assessment_attempt_commands
            (user_id,command_id,action,request_hash,attempt_id,resolution,original_http_status)
            values(%s,%s,'start',%s,%s,'started',201)""",
            (d["provider"], d["start_command"], "e" * 64, d["attempt"]),
        )
        await conn.execute(
            """insert into app.dpp_qualification_rounds
            (id,subject_id,family_id,ordinal,opening_kind,first_attempt_id,asmt_start_command_id)
            values(%s,%s,%s,1,'new_start',%s,%s)""",
            (d["round"], d["provider"], d["family"], d["attempt"], d["start_command"]),
        )
        await conn.execute(
            """insert into app.dpp_subtest_admissions
            (round_id,admission_kind,attempt_id,conduct_attempt_id,accepted_start_at,
             registration_ref,source_start_command_id)
            select %s,'captured_start_set',id,id,started_at,'synthetic:m03-variant',%s
            from app.assessment_attempts where id=%s""",
            (d["round"], d["start_command"], d["attempt"]),
        )
        await conn.execute(
            """insert into app.dpp_subject_round_heads
            (subject_id,family_id,round_id) values(%s,%s,%s)""",
            (d["provider"], d["family"], d["round"]),
        )
        await conn.execute(
            """insert into app.dpp_requirement_pins
            (id,round_id,subject_id,family_id,version_id,passed_attempt_id)
            values(%s,%s,%s,%s,%s,%s)""",
            (
                d["pin"],
                d["round"],
                d["provider"],
                d["family"],
                d["requirement_version"],
                d["attempt"],
            ),
        )
        await conn.execute(
            """insert into app.dpp_pass_bindings
            (id,pin_id,attempt_id,conduct_attempt_id,assessment_version_id,passed_at,
             enrollment_source_provenance,definition_family_id,definition_active_at_pass,
             title,examiner_subject_id,examiner_signature_name,title_approved_by_subject_id,
             title_approved_at,qa_confirmed_by_subject_id,qa_confirmed_at,
             operator_approved_by_subject_id,operator_approved_at)
            select %s,%s,%s,%s,assessment_version_id,passed_at,enrollment_source_provenance,
              definition_family_id,definition_active_at_pass,title,examiner_subject_id,
              examiner_signature_name,title_approved_by_subject_id,title_approved_at,
              qa_confirmed_by_subject_id,qa_confirmed_at,operator_approved_by_subject_id,
              operator_approved_at from app.dpp_pass_bindings where id=%s""",
            (
                d["pass_binding"],
                d["pin"],
                d["attempt"],
                d["attempt"],
                original["pass_binding"],
            ),
        )
    return d


async def run(conn, connect=None):
    fixture = _fixture()
    results = []

    async def case(name, fn, scope):
        try:
            await fn()
            results.append(
                {"id": "m03.acceptance." + name, "status": "PASS", "detail": scope}
            )
        except Exception as exc:
            frames = traceback.extract_tb(exc.__traceback__)
            frame = frames[-2] if frames[-1].name == "require" else frames[-1]
            results.append(
                {
                    "id": "m03.acceptance." + name,
                    "status": "FAIL",
                    "detail": type(exc).__name__ + ": line " + str(frame.lineno),
                    "scope": scope,
                }
            )

    async def dst_round_trip():
        d = await fixture.seed_pending(conn)
        fixed = datetime(2027, 10, 1, 12, tzinfo=timezone.utc)

        async def scenario_clock(active_conn):
            row = await repo.one(
                active_conn, "select %s::timestamptz as instant", (fixed,)
            )
            return row["instant"]

        with patch.object(repo, "now", scenario_clock):
            await fixture.write(
                conn,
                d["provider"],
                "contact_write",
                ContactWrite(
                    command_id=uuid4(),
                    expected_revision=None,
                    provider_given_name="DST test",
                    phone_number="+46701740607",
                ),
            )
            link, _ = await fixture.write(
                conn,
                d["provider"],
                "link_issue",
                LinkWrite(command_id=uuid4(), expected_link_ref=None, mode="issue_new"),
                family=d["family"],
                round_ref=d["round"],
            )
            token = link["link"]["invitation_url"].rsplit("/", 1)[1]
            selected = []
            for offset, utc_hour, minutes in (("+02:00", 0, 120), ("+01:00", 1, 60)):
                slot, _ = await fixture.write(
                    conn,
                    d["provider"],
                    "slot_create",
                    SlotWrite(
                        command_id=uuid4(),
                        starts_at="2027-10-31T02:30:00" + offset,
                        duration_minutes=30,
                    ),
                    family=d["family"],
                    round_ref=d["round"],
                )
                accepted, _ = await fixture.write(
                    conn,
                    d["recipient"],
                    "booking_accept",
                    BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=uuid4(), slot_ref=slot["slot_ref"]),
                    token=token,
                )
                row = await repo.one(
                    conn,
                    """select s.starts_at,s.ends_at,s.local_start,
                    s.utc_offset_minutes,b.starts_at as booking_start,b.ends_at as booking_end
                    from app.dpp_practice_slots s join app.dpp_practice_bookings b on b.slot_id=s.id
                    where b.id=%s""",
                    (accepted["booking_ref"],),
                )
                # PG may return its session zone. Normalize explicitly rather
                # than relying on Python's ambiguous-fold cross-zone equality.
                stored_start = row["starts_at"].astimezone(timezone.utc)
                stored_end = row["ends_at"].astimezone(timezone.utc)
                require(
                    stored_start
                    == datetime(2027, 10, 31, utc_hour, 30, tzinfo=timezone.utc)
                )
                require(row["local_start"] == datetime(2027, 10, 31, 2, 30))
                require(row["utc_offset_minutes"] == minutes)
                require(row["booking_start"] == row["starts_at"])
                require(row["booking_end"] == row["ends_at"])
                require((stored_end - stored_start).total_seconds() == 1800)
                selected.append(stored_start)
            require((selected[1] - selected[0]).total_seconds() == 3600)
            for fixed_clock, invalid in (
                (datetime(2027, 10, 1, tzinfo=timezone.utc), "2027-10-31T02:30:00"),
                (
                    datetime(2028, 3, 1, tzinfo=timezone.utc),
                    "2028-03-26T02:30:00+01:00",
                ),
                (
                    datetime(2028, 3, 1, tzinfo=timezone.utc),
                    "2028-03-26T02:30:00+02:00",
                ),
            ):
                fixed = fixed_clock
                try:
                    await fixture.write(
                        conn,
                        d["provider"],
                        "slot_create",
                        SlotWrite(
                            command_id=uuid4(), starts_at=invalid, duration_minutes=30
                        ),
                        family=d["family"],
                        round_ref=d["round"],
                    )
                except PracticeError as exc:
                    require(exc.code == "practice_time_invalid")
                else:
                    raise AssertionError("Gap or unselected fold was admitted")
            count = await repo.one(
                conn,
                """select count(*) as n from app.dpp_practice_slots sl
                join app.dpp_session_revisions v on v.id=sl.session_revision_id
                join app.dpp_practice_sessions s on s.id=v.session_id where s.round_id=%s""",
                (d["round"],),
            )
            require(count["n"] == 2)

    await case(
        "dst_service_and_persisted_utc",
        dst_round_trip,
        "Real service/PG accept and stored UTC; explicit future service clock only for the 90-day horizon",
    )

    async def cross_role_race():
        require(connect is not None, "Real independent PostgreSQL connections required")
        left = await fixture.seed_pending(conn)
        right = await fixture.seed_pending(conn)
        _, _, left_token, left_slot = await fixture.setup_offer(conn, left, hours=72)
        _, _, right_token, right_slot = await fixture.setup_offer(conn, right, hours=72)
        require(left["family"] != right["family"])
        require(
            left_slot["starts_at"] < right_slot["ends_at"]
            and right_slot["starts_at"] < left_slot["ends_at"]
        )
        await conn.commit()
        barrier = asyncio.Event()
        ready = 0
        commands = [uuid4(), uuid4()]

        async def accept(actor, token, slot_ref, command):
            nonlocal ready
            async with await connect() as other_conn:
                ready += 1
                if ready == 2:
                    barrier.set()
                await barrier.wait()
                try:
                    await fixture.write(
                        other_conn,
                        actor,
                        "booking_accept",
                        BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=command, slot_ref=slot_ref),
                        token=token,
                    )
                    return "accepted"
                except ExclusionViolation:
                    return "overlap"
                except PracticeError as exc:
                    return exc.code

        outcomes = await asyncio.gather(
            accept(right["provider"], left_token, left_slot["slot_ref"], commands[0]),
            accept(left["provider"], right_token, right_slot["slot_ref"], commands[1]),
        )
        require(outcomes.count("accepted") == 1 and outcomes.count("overlap") == 1)
        slot_ids = [left_slot["slot_ref"], right_slot["slot_ref"]]
        state = await repo.one(
            conn,
            """select
            (select count(*) from app.dpp_practice_bookings where slot_id=any(%s::uuid[]) and status='accepted') as bookings,
            (select count(*) from app.dpp_participant_time_claims c join app.dpp_practice_bookings b on b.id=c.booking_id where b.slot_id=any(%s::uuid[]) and c.active) as claims,
            (select count(*) from app.dpp_recipient_admissions a join app.dpp_practice_bookings b on b.id=a.booking_id where b.slot_id=any(%s::uuid[])) as admissions,
            (select count(*) from app.dpp_commands where command_id=any(%s::uuid[])) as commands""",
            (slot_ids, slot_ids, slot_ids, commands),
        )
        require(state["bookings"] == 1 and state["claims"] == 2)
        require(state["admissions"] == 1 and state["commands"] == 1)

    await case(
        "concurrent_cross_role_cross_family_overlap",
        cross_role_race,
        "Two independent connections race different slots/families with participant roles reversed; loser leaves no accept facts",
    )

    async def report_variant_isolation():
        d = await _variant_round(conn, fixture)
        _, _, token, slot = await fixture.setup_offer(conn, d, hours=80)
        accepted, _ = await fixture.write(
            conn,
            d["recipient"],
            "booking_accept",
            BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=uuid4(), slot_ref=slot["slot_ref"]),
            token=token,
        )
        booking = accepted["booking_ref"]

        async def booking_snapshot():
            return await repo.one(
                conn,
                """select b.id,b.round_id,b.pin_id,b.session_revision_id,
                b.slot_id,b.starts_at,b.ends_at,b.accepted_at,b.status,p.version_id,
                (select count(*) from app.dpp_recipient_admissions where booking_id=b.id) as admissions,
                (select count(*) from app.dpp_recipient_qualifications q join app.dpp_recipient_admissions a on a.id=q.admission_id where a.booking_id=b.id) as qualifications,
                (select count(*) from app.dpp_qualified_practice_evidence where booking_id=b.id) as evidence,
                (select count(*) from app.dpp_response_events where booking_id=b.id) as responses
                from app.dpp_practice_bookings b join app.dpp_requirement_pins p on p.id=b.pin_id
                where b.id=%s""",
                (booking,),
            )

        before = await booking_snapshot()
        prior = None
        report = None
        for index, variant in enumerate(("synthetic_first", "synthetic_second"), 1):
            command = uuid4()
            binding = (
                "hmac-sha256:"
                + fixture.service(conn)
                .mac("variant-test", {"command": str(command), "variant": variant})
                .hex()
            )
            async with conn.transaction():
                revision = await repo.one(
                    conn,
                    "select app.dpp_save_report(%s,%s,%s,%s,%s,%s,%s) as id",
                    (
                        d["provider"],
                        booking,
                        command,
                        binding,
                        prior,
                        variant,
                        Jsonb({"reflection": "Synthetic report text"}),
                    ),
                )
            saved = await repo.one(
                conn,
                """select r.id,r.booking_id,r.round_id,r.pin_id,r.first_saved_at,
                r.expires_at,b.variant_id from app.dpp_practice_reports r
                join app.dpp_report_revisions v on v.report_id=r.id
                join app.dpp_report_revision_bodies b on b.revision_id=v.id where v.id=%s""",
                (revision["id"],),
            )
            require(saved["variant_id"] == variant)
            require(str(saved["booking_id"]) == booking and saved["pin_id"] == d["pin"])
            if report:
                require(
                    saved["id"] == report["id"]
                    and saved["first_saved_at"] == report["first_saved_at"]
                )
                require(saved["expires_at"] == report["expires_at"])
            report = saved
            prior = revision["id"]
            after = await booking_snapshot()
            require(
                after == before,
                "Variant save changed text-free booking or acceptance evidence",
            )
            count = await repo.one(
                conn,
                "select count(*) as n from app.dpp_report_revisions where report_id=%s",
                (report["id"],),
            )
            require(count["n"] == index)
        require(before["admissions"] == 1 and before["qualifications"] == 0)
        require(before["responses"] == 0 and before["evidence"] == 0)

    await case(
        "report_variant_preserves_booking_pin_and_accept",
        report_variant_isolation,
        "Existing B02 dpp_save_report substrate changes variant and appends revision only; future M04 route/UI is not claimed",
    )

    async def versioned_terms_rebooking():
        d = await fixture.seed_pending(conn)
        _, link, token, first = await fixture.setup_offer(conn, d, hours=72)
        second, _ = await fixture.write(
            conn,
            d["provider"],
            "slot_create",
            SlotWrite(
                command_id=uuid4(),
                duration_minutes=30,
                starts_at=swedish_time.to_swedish(
                    (datetime.now(timezone.utc) + timedelta(hours=74)).replace(
                        second=0, microsecond=0
                    )
                ).isoformat(),
            ),
            family=d["family"],
            round_ref=d["round"],
        )
        recipient = str(d["recipient"])
        service = fixture.service(conn)
        assent = {
            "accepted": True,
            "version_id": terms.VERSION_ID,
            "sha256": terms.SHA256,
        }
        command = uuid4()
        original = BookingAccept(
            command_id=command, slot_ref=first["slot_ref"], terms_acceptance=assent
        )

        async def book(payload):
            return await fixture.write(
                conn, recipient, "booking_accept", payload, token=token
            )

        async def denied(payload, code):
            try:
                await book(payload)
            except PracticeError as exc:
                require(exc.code == "practice_" + code)
            else:
                raise AssertionError("Unexpected booking")

        with patch.dict(terms.OWNER_PUBLICATION, {}, clear=True):
            await denied(original, "processing_unavailable")
            await denied(BookingAccept(command_id=command, slot_ref=first["slot_ref"]), "processing_unavailable")
        approval = {
            terms.VERSION_ID: {"sha256": terms.SHA256, "ratification": "synthetic-test"}
        }
        with patch.dict(terms.COUNSEL_APPROVALS, approval):
            invitation = await service.invitation(recipient, token)
            require(invitation["booking_terms"]["sha256"] == terms.SHA256)
            for invalid, code in [
                (None, "terms_required"),
                ({**assent, "accepted": False}, "terms_required"),
                ({**assent, "sha256": "0" * 64}, "terms_changed"),
            ]:
                await denied(
                    BookingAccept(
                        command_id=command,
                        slot_ref=first["slot_ref"],
                        terms_acceptance=invalid,
                    ),
                    code,
                )
            require(not await repo.command(conn, recipient, command))
            saved, replay = await book(original)
            receipt = saved["terms_receipt"]
            require(
                not replay and receipt["text"] == invitation["booking_terms"]["text"]
            )
            require(
                receipt["copy_text"].endswith(receipt["text"])
                and receipt["booking_ref"] == saved["booking_ref"]
            )
            cancelled, _ = await fixture.write(
                conn,
                recipient,
                "booking_cancel",
                CommandWrite(command_id=uuid4()),
                ref=saved["booking_ref"],
            )
            require(cancelled["terms_receipt"] == receipt)

        replayed, replay = await book(original)
        require(replay and replayed["terms_receipt"] == receipt)
        with TemporaryDirectory() as folder:
            text = "Synthetic future terms\n"
            source = Path(folder) / "test-v2.md"
            source.write_text(text, encoding="utf-8")
            digest = hashlib.sha256(text.encode()).hexdigest()
            v2 = terms.Revision(
                "test-v2",
                "2.0",
                "2027-01-01",
                "1 januari 2027",
                digest,
                source,
                "accepted_mv2_0_" + digest,
            )
            with (
                patch.dict(terms.ARCHIVE, {v2.version_id: v2}),
                patch.dict(
                    terms.COUNSEL_APPROVALS,
                    {
                        v2.version_id: {
                            "sha256": digest,
                            "ratification": "synthetic-test",
                        }
                    },
                ),
                patch.object(terms, "CURRENT_VERSION", v2.version_id),
            ):
                retry, replay = await book(original)
                require(replay and retry["terms_receipt"] == receipt)
                new_assent = {**assent, "version_id": v2.version_id, "sha256": digest}
                await denied(
                    BookingAccept(
                        command_id=command,
                        slot_ref=first["slot_ref"],
                        terms_acceptance=new_assent,
                    ),
                    "command_conflict",
                )
                context = {
                    "command_id": uuid4(),
                    "slot_ref": second["slot_ref"],
                    "rebooks_booking_ref": saved["booking_ref"],
                }
                await denied(BookingAccept(**context), "terms_required")
                await denied(
                    BookingAccept(**context, terms_acceptance=assent), "terms_changed"
                )
                confirmation, replay = await book(
                    BookingAccept(**context, terms_acceptance=new_assent)
                )
                require(not replay and confirmation["terms_receipt"]["text"] == text)
                require(confirmation["booking_ref"] != saved["booking_ref"])
                require(
                    (await service.booking_read(recipient, saved["booking_ref"]))[
                        "terms_receipt"
                    ]
                    == receipt
                )
                await fixture.write(
                    conn,
                    d["provider"],
                    "link_revoke",
                    CommandWrite(command_id=uuid4()),
                    ref=link["link"]["link_ref"],
                )
                await denied(
                    BookingAccept(
                        command_id=uuid4(),
                        slot_ref=first["slot_ref"],
                        terms_acceptance=new_assent,
                    ),
                    "link_unavailable",
                )

    await case(
        "versioned_booking_terms",
        versioned_terms_rebooking,
        "Explicit checked terms, withdrawal and version change, retry, cancellation and fresh rebooking in PostgreSQL",
    )
    return results
