"""R/Q, qualification checkpoints, note privacy and immutable correction proofs."""

from uuid import UUID, uuid4
from tests.dpp_m01_m03.terms_fixture import accepted_practice_terms
from app.schemas.practice_reports import (
    ConfirmationWrite,
    Replace,
    Withdraw,
    NoteRevision,
)
from app.repositories import (
    practice_reports as repo,
    diploma_requirements as requirements,
)
from tests.dpp_m02_m04.fixtures import (
    svc,
    require,
    refused,
    check,
    tx,
    response_fixture,
    sync,
    core_tests,
    additional_booking,
    revoke_peer,
)


async def run(conn, connect=None):
    require(conn.info.host == "127.0.0.1" and conn.info.port == 55496)
    results = []
    service = svc(conn)

    async def answer(d, **changes):
        payload = ConfirmationWrite(
            command_id=uuid4(),
            held_as_booked=True,
            recommends_provider=True,
            not_family_attestation=True,
            note=None,
        ).model_copy(update=changes)
        value, _ = await tx(
            conn,
            lambda: service.response_write(
                str(d["recipient_actor"]), d["booking"], payload
            ),
        )
        return payload, value

    async def training():
        d = await response_fixture(conn)
        payload, value = await answer(d, note="Synthetic secret recipient note")
        require(
            value["state"] == "not_counted"
            and "träning" in value["presentation"]["body"]
        )
        require(
            not await repo.one(
                conn,
                "select 1 from app.dpp_continuations where receipt_id=%s",
                (value["receipt_ref"],),
            )
        )
        replay, yes = await tx(
            conn,
            lambda: service.response_write(
                str(d["recipient_actor"]), d["booking"], payload
            ),
        )
        require(yes and replay == value)
        view = await tx(
            conn, lambda: service.response_read(str(d["recipient_actor"]), d["booking"])
        )
        require(
            view["family_attestation"]["default_checked"] is False
            and view["latest_response"]["note"] == "Synthetic secret recipient note"
        )
        await refused(
            lambda: tx(
                conn, lambda: service.response_read(str(d["provider"]), d["booking"])
            ),
            "practice_not_found",
        )
        await refused(
            lambda: tx(
                conn,
                lambda: service.response_receipt(
                    str(d["teacher"]), value["receipt_ref"]
                ),
            ),
            "practice_not_found",
        )
        # Membership is not required for a pure own-note edit, and A22 cannot be
        # retroactively improved by gaining teacher role after the response.
        await conn.execute(
            "update app.memberships set status='expired' where user_id=%s",
            (d["recipient_actor"],),
        )
        before = (
            await repo.one(
                conn,
                "select count(*) as n from app.dpp_recipient_admissions where booking_id=%s",
                (d["booking"],),
            )
        )["n"]
        current = view["latest_response"]
        note = NoteRevision(
            command_id=uuid4(),
            expected_response_ref=current["response_ref"],
            kind="note_revision",
            expected_note_revision_ref=current["note_revision_ref"],
            note="🦉" * 500,
        )
        saved, _ = await tx(
            conn,
            lambda: service.response_write(
                str(d["recipient_actor"]),
                current["response_ref"],
                note,
                correction=True,
            ),
        )
        require(saved["state"] == "note_saved")
        require(
            (
                await repo.one(
                    conn,
                    "select count(*) as n from app.dpp_recipient_admissions where booking_id=%s",
                    (d["booking"],),
                )
            )["n"]
            == before
        )
        oversized = note.model_copy(
            update={
                "command_id": uuid4(),
                "expected_note_revision_ref": UUID(saved["note_revision_ref"]),
                "note": "🦉" * 501,
            }
        )
        await refused(
            lambda: tx(
                conn,
                lambda: service.response_write(
                    str(d["recipient_actor"]),
                    current["response_ref"],
                    oversized,
                    correction=True,
                ),
            ),
            "practice_note_too_long",
        )
        withdrawal = Withdraw(
            command_id=uuid4(),
            expected_response_ref=current["response_ref"],
            kind="withdraw",
        )
        await refused(
            lambda: tx(
                conn,
                lambda: service.response_write(
                    str(d["recipient_actor"]),
                    current["response_ref"],
                    withdrawal,
                    correction=True,
                ),
            ),
            "practice_recipient_ineligible",
        )
        await conn.execute(
            "update app.auth_subjects set role='teacher' where user_id=%s",
            (d["recipient_actor"],),
        )
        await tx(conn, lambda: service.process_receipt(value["receipt_ref"]))
        require(
            (
                await service.response_receipt(
                    str(d["recipient_actor"]), value["receipt_ref"]
                )
            )["state"]
            == "not_counted"
        )

    await check(
        results,
        "response.training_terminal_private_note_unicode_membership_separation",
        training,
    )

    async def teacher_pending():
        d = await response_fixture(conn, recipient="teacher")
        payload, value = await answer(d)
        require(value["state"] == "received_not_counted")
        # R survives before Q; losing the teacher role later is not a third gate.
        await conn.execute(
            "update app.auth_subjects set role='learner' where user_id=%s",
            (d["teacher"],),
        )
        await tx(conn, lambda: service.process_receipt(value["receipt_ref"]))
        require(
            (await service.response_receipt(str(d["teacher"]), value["receipt_ref"]))[
                "processing"
            ]
            == "retry_pending"
        )
        require(
            (
                await repo.one(
                    conn,
                    "select count(*) as n from app.dpp_qualified_practice_evidence where round_id=%s",
                    (d["round"],),
                )
            )["n"]
            == 0
        )
        require(
            (
                await repo.one(
                    conn,
                    "select state from app.dpp_continuations where receipt_id=%s",
                    (value["receipt_ref"],),
                )
            )["state"]
            == "retry"
        )
        require(
            not await repo.one(
                conn,
                "select 1 from app.dpp_issuance_bindings where round_id=%s",
                (d["round"],),
            )
        )
        # A no-op replacement does not renew the response clock/checkpoint/head.
        view = await tx(
            conn, lambda: service.response_read(str(d["teacher"]), d["booking"])
        )
        current = view["latest_response"]
        replace = Replace(
            command_id=uuid4(),
            expected_response_ref=current["response_ref"],
            expected_note_revision_ref=None,
            kind="replace",
            held_as_booked=True,
            recommends_provider=True,
            not_family_attestation=True,
            note=None,
        )
        same, _ = await tx(
            conn,
            lambda: service.response_write(
                str(d["teacher"]), current["response_ref"], replace, correction=True
            ),
        )
        require(same["received_at"] == value["received_at"])
        require(
            (
                await repo.one(
                    conn,
                    "select count(*) as n from app.dpp_response_events where booking_id=%s",
                    (d["booking"],),
                )
            )["n"]
            == 1
        )
        withdrawal = Withdraw(
            command_id=uuid4(),
            expected_response_ref=current["response_ref"],
            kind="withdraw",
        )
        withdrawn, _ = await tx(
            conn,
            lambda: service.response_write(
                str(d["teacher"]), current["response_ref"], withdrawal, correction=True
            ),
        )
        require(withdrawn["state"] == "correction_recorded")
        await tx(conn, lambda: service.process_receipt(value["receipt_ref"]))
        require(
            (await service.response_receipt(str(d["teacher"]), value["receipt_ref"]))[
                "state"
            ]
            == "not_counted"
        )
        require(
            (
                await repo.one(
                    conn,
                    "select count(*) as n from app.dpp_qualified_practice_evidence where round_id=%s",
                    (d["round"],),
                )
            )["n"]
            == 0
        )

    await check(
        results,
        "response.atomic_last_evidence_deferred_to_m05_and_negative_barrier",
        teacher_pending,
    )

    async def nonfinal_peer():
        # A genuine credential is captured at both accept and response checkpoints.
        from tests.dpp_m01_m03 import booking_cases

        d = await booking_cases.seed_pending(conn)
        peer = await sync(
            conn, lambda c: core_tests._peer_credential(c, d, d["recipient"])
        )
        contact, link, token, slot = await booking_cases.setup_offer(conn, d)
        from app.schemas.practice_bookings import BookingAccept

        b, _ = await booking_cases.write(
            conn,
            d["recipient"],
            "booking_accept",
            BookingAccept(terms_acceptance=accepted_practice_terms(), command_id=uuid4(), slot_ref=slot["slot_ref"]),
            token=token,
        )
        d["booking"] = b["booking_ref"]
        d["recipient_actor"] = d["recipient"]
        from datetime import datetime, timezone, timedelta

        async with conn.transaction():
            await conn.execute("set local session_replication_role=replica")
            ended = datetime.now(timezone.utc) - timedelta(hours=1)
            start = ended - timedelta(minutes=30)
            await conn.execute(
                "update app.dpp_practice_bookings set starts_at=%s,ends_at=%s,accepted_at=%s where id=%s",
                (start, ended, start - timedelta(hours=1), d["booking"]),
            )
            await conn.execute(
                """update app.dpp_practice_slots set starts_at=%s,ends_at=%s,local_start=%s at time zone 'Europe/Stockholm',
              utc_offset_minutes=extract(epoch from ((%s at time zone 'Europe/Stockholm')-(%s at time zone 'UTC')))/60 where id=%s""",
                (start, ended, start, start, start, slot["slot_ref"]),
            )
            await conn.execute(
                "update app.dpp_participant_time_claims set starts_at=%s,ends_at=%s where booking_id=%s",
                (start, ended, d["booking"]),
            )
        payload, value = await answer(d)
        await tx(conn, lambda: service.process_receipt(value["receipt_ref"]))
        result = await service.response_receipt(
            str(d["recipient"]), value["receipt_ref"]
        )
        require(result["state"] == "counted")
        counts = await requirements.qualification_counts(
            conn, round_id=str(d["round"]), pin_id=str(d["pin"])
        )
        require(counts == {"legacy": 0, "diploma_peers": 1, "teacher": 0})
        await revoke_peer(conn, peer[0], d["admin"])
        await tx(conn, lambda: service.process_receipt(value["receipt_ref"]))
        require(
            (await service.response_receipt(str(d["recipient"]), value["receipt_ref"]))
            == result
        )
        read = await tx(
            conn, lambda: service.response_read(str(d["recipient"]), d["booking"])
        )
        latest = read["latest_response"]
        replace = Replace(
            command_id=uuid4(),
            expected_response_ref=latest["response_ref"],
            expected_note_revision_ref=None,
            kind="replace",
            held_as_booked=False,
            recommends_provider=True,
            not_family_attestation=True,
            note=None,
        )
        correction, _ = await tx(
            conn,
            lambda: service.response_write(
                str(d["recipient"]), latest["response_ref"], replace, correction=True
            ),
        )
        require(correction["state"] == "correction_recorded")
        require(
            (
                await requirements.qualification_counts(
                    conn, round_id=str(d["round"]), pin_id=str(d["pin"])
                )
            )["diploma_peers"]
            == 0
        )
        require(
            (await service.response_receipt(str(d["recipient"]), value["receipt_ref"]))[
                "state"
            ]
            == "counted"
        )

    await check(
        results,
        "response.real_peer_nonfinal_count_and_historical_receipt",
        nonfinal_peer,
    )

    async def boundaries():
        early = await response_fixture(conn, past_hours=-2)
        await refused(lambda: answer(early), "practice_response_not_open")
        late = await response_fixture(conn, past_hours=169)
        await refused(lambda: answer(late), "practice_response_closed")
        d = await response_fixture(conn)
        await refused(
            lambda: tx(
                conn,
                lambda: service.response_write(
                    str(d["provider"]),
                    d["booking"],
                    ConfirmationWrite(
                        command_id=uuid4(),
                        held_as_booked=True,
                        recommends_provider=True,
                        not_family_attestation=True,
                        note=None,
                    ),
                ),
            ),
            "practice_not_found",
        )
        for changed in (
            {"held_as_booked": False},
            {"recommends_provider": False},
            {"not_family_attestation": False},
        ):
            target = await response_fixture(conn)
            payload, value = await answer(target, **changed)
            require(
                value["state"] == "not_counted"
                and not await repo.one(
                    conn,
                    "select 1 from app.dpp_qualified_practice_evidence where booking_id=%s",
                    (target["booking"],),
                )
            )

    await check(results, "response.time_self_and_three_negative_predicates", boundaries)

    async def checkpoint_intersection():
        async def make_peer(d):
            d["peer"] = await sync(
                conn, lambda c: core_tests._peer_credential(c, d, d["recipient"])
            )

        # Teacher at accept, only same-family diploma at response: no common branch.
        teacher = await response_fixture(conn, recipient="teacher")
        await conn.execute(
            "update app.auth_subjects set role='learner' where user_id=%s",
            (teacher["teacher"],),
        )
        await sync(
            conn, lambda c: core_tests._peer_credential(c, teacher, teacher["teacher"])
        )
        _, response = await answer(teacher)
        require(
            response["state"] == "not_counted"
            and "träning" in response["presentation"]["body"]
        )
        # Peer at accept, only teacher at response is the reverse non-intersection.
        peer = await response_fixture(conn, before_accept=make_peer)
        await revoke_peer(conn, peer["peer"][0], peer["admin"])
        await conn.execute(
            "update app.auth_subjects set role='teacher' where user_id=%s",
            (peer["recipient"],),
        )
        _, response = await answer(peer)
        require(
            response["state"] == "not_counted"
            and "träning" in response["presentation"]["body"]
        )

        # Both at accept, just peer at response: precisely one peer support.
        async def both(d):
            await make_peer(d)
            await conn.execute(
                "update app.auth_subjects set role='teacher' where user_id=%s",
                (d["recipient"],),
            )

        common = await response_fixture(conn, before_accept=both)
        await conn.execute(
            "update app.auth_subjects set role='learner' where user_id=%s",
            (common["recipient"],),
        )
        _, response = await answer(common)
        await tx(conn, lambda: service.process_receipt(response["receipt_ref"]))
        require(
            (
                await service.response_receipt(
                    str(common["recipient"]), response["receipt_ref"]
                )
            )["state"]
            == "counted"
        )
        require(
            (
                await requirements.qualification_counts(
                    conn, round_id=str(common["round"]), pin_id=str(common["pin"])
                )
            )
            == {"legacy": 0, "diploma_peers": 1, "teacher": 0}
        )
        # A second, training-only Yes must not displace independent qualified
        # support; withdrawing that separate response is a shared negative barrier.
        await revoke_peer(conn, common["peer"][0], common["admin"])
        second = await additional_booking(conn, common, common["recipient"])
        _, training_response = await answer({**common, "booking": second})
        require(training_response["state"] == "not_counted")
        require(
            (
                await requirements.qualification_counts(
                    conn, round_id=str(common["round"]), pin_id=str(common["pin"])
                )
            )["diploma_peers"]
            == 1
        )
        current = await tx(
            conn, lambda: service.response_read(str(common["recipient"]), second)
        )
        head = current["latest_response"]["response_ref"]
        withdrawal = Withdraw(
            command_id=uuid4(), expected_response_ref=head, kind="withdraw"
        )
        await tx(
            conn,
            lambda: service.response_write(
                str(common["recipient"]), head, withdrawal, correction=True
            ),
        )
        require(
            (
                await requirements.qualification_counts(
                    conn, round_id=str(common["round"]), pin_id=str(common["pin"])
                )
            )["diploma_peers"]
            == 0
        )
        require(
            (
                await service.response_receipt(
                    str(common["recipient"]), response["receipt_ref"]
                )
            )["state"]
            == "counted"
        )

    await check(
        results,
        "response.genuine_checkpoint_intersections_and_cross_booking_barrier",
        checkpoint_intersection,
    )

    async def late_corrections():
        d = await response_fixture(conn)
        _, receipt = await answer(d)
        read = await tx(
            conn, lambda: service.response_read(str(d["recipient"]), d["booking"])
        )
        head = read["latest_response"]["response_ref"]
        async with conn.transaction():
            await conn.execute("set local session_replication_role=replica")
            await conn.execute(
                "update app.dpp_practice_bookings set starts_at=starts_at-interval '8 days',ends_at=ends_at-interval '8 days',accepted_at=accepted_at-interval '8 days' where id=%s",
                (d["booking"],),
            )
        negative = Replace(
            command_id=uuid4(),
            expected_response_ref=head,
            expected_note_revision_ref=None,
            kind="replace",
            held_as_booked=False,
            recommends_provider=True,
            not_family_attestation=True,
            note=None,
        )
        recorded, _ = await tx(
            conn,
            lambda: service.response_write(
                str(d["recipient"]), head, negative, correction=True
            ),
        )
        require(recorded["state"] == "correction_recorded")
        latest = (
            await tx(
                conn, lambda: service.response_read(str(d["recipient"]), d["booking"])
            )
        )["latest_response"]["response_ref"]
        positive = Replace(
            command_id=uuid4(),
            expected_response_ref=latest,
            expected_note_revision_ref=None,
            kind="replace",
            held_as_booked=True,
            recommends_provider=True,
            not_family_attestation=True,
            note=None,
        )
        await refused(
            lambda: tx(
                conn,
                lambda: service.response_write(
                    str(d["recipient"]), latest, positive, correction=True
                ),
            ),
            "practice_late_positive_correction",
        )
        withdrawal = Withdraw(
            command_id=uuid4(), expected_response_ref=latest, kind="withdraw"
        )
        value, _ = await tx(
            conn,
            lambda: service.response_write(
                str(d["recipient"]), latest, withdrawal, correction=True
            ),
        )
        require(value["state"] == "correction_recorded")
        withdrawn = (
            await tx(
                conn, lambda: service.response_read(str(d["recipient"]), d["booking"])
            )
        )["latest_response"]
        require(withdrawn["withdrawn"] and withdrawn["note"] is None)
        repeat = Withdraw(
            command_id=uuid4(),
            expected_response_ref=withdrawn["response_ref"],
            kind="withdraw",
        )
        await refused(
            lambda: tx(
                conn,
                lambda: service.response_write(
                    str(d["recipient"]),
                    withdrawn["response_ref"],
                    repeat,
                    correction=True,
                ),
            ),
            "practice_revision_conflict",
        )

    await check(
        results,
        "response.late_negative_and_withdraw_allowed_late_positive_refused",
        late_corrections,
    )

    async def legacy_latest():
        async def historical_policy(d):
            async with conn.transaction():
                await conn.execute("set local session_replication_role=replica")
                await conn.execute(
                    "update app.dpp_requirement_drafts set policy_kind='legacy_unique_recipients',minimum_unique_recipients=3 where id=%s",
                    (d["draft"],),
                )
                await conn.execute(
                    "update app.dpp_requirement_versions set policy_kind='legacy_unique_recipients',minimum_unique_recipients=3 where id=%s",
                    (d["requirement_version"],),
                )

        d = await response_fixture(conn, before_accept=historical_policy)
        _, first = await answer(d)
        await tx(conn, lambda: service.process_receipt(first["receipt_ref"]))
        require(
            (await service.response_receipt(str(d["recipient"]), first["receipt_ref"]))[
                "state"
            ]
            == "counted"
        )
        second = await additional_booking(
            conn, d, d["recipient"], past_hours=3, hours=8
        )
        _, pending = await answer({**d, "booking": second})
        require(
            (
                await requirements.qualification_counts(
                    conn, round_id=str(d["round"]), pin_id=str(d["pin"])
                )
            )["legacy"]
            == 0
        )
        await tx(conn, lambda: service.process_receipt(first["receipt_ref"]))
        require(
            (await service.response_receipt(str(d["recipient"]), first["receipt_ref"]))[
                "state"
            ]
            == "counted"
        )
        third = await additional_booking(
            conn, d, d["recipient"], past_hours=5, hours=10
        )
        _, newest = await answer({**d, "booking": third})
        await tx(conn, lambda: service.process_receipt(pending["receipt_ref"]))
        require(
            (
                await service.response_receipt(
                    str(d["recipient"]), pending["receipt_ref"]
                )
            )["state"]
            == "not_counted"
        )
        await tx(conn, lambda: service.process_receipt(newest["receipt_ref"]))
        require(
            (
                await requirements.qualification_counts(
                    conn, round_id=str(d["round"]), pin_id=str(d["pin"])
                )
            )
            == {"legacy": 1, "diploma_peers": 0, "teacher": 0}
        )

    await check(
        results,
        "response.legacy_latest_across_bookings_no_old_continuation_revival",
        legacy_latest,
    )

    async def wrong_family_credential():
        from tests.dpp_m01_m03 import booking_cases

        async def other_family_credential(d):
            other = await booking_cases.seed_pending(conn)
            credential = await sync(
                conn,
                lambda c: core_tests._peer_credential(c, other, d["recipient"]),
            )
            d["wrong_family_credential"] = credential[0]

        d = await response_fixture(conn, before_accept=other_family_credential)
        _, receipt = await answer(d)
        require(
            receipt["state"] == "not_counted"
            and "träning" in receipt["presentation"]["body"]
        )
        credential = await repo.one(
            conn,
            "select course_family_id,status::text from app.credentials where id=%s",
            (d["wrong_family_credential"],),
        )
        require(
            credential["status"] == "active"
            and credential["course_family_id"] != d["family"]
        )
        require(
            not await repo.one(
                conn,
                """select 1 from app.dpp_recipient_qualifications q
                  join app.dpp_recipient_admissions a on a.id=q.admission_id
                  where a.booking_id=%s""",
                (d["booking"],),
            )
        )
        require(
            not await repo.one(
                conn,
                "select 1 from app.dpp_continuations where receipt_id=%s",
                (receipt["receipt_ref"],),
            )
        )

    await check(
        results,
        "response.active_credential_in_other_family_never_becomes_peer_support",
        wrong_family_credential,
    )

    async def administrator_is_not_teacher():
        async def administrative_role(d):
            await conn.execute(
                "update app.auth_subjects set role='admin' where user_id=%s",
                (d["recipient"],),
            )

        d = await response_fixture(conn, before_accept=administrative_role)
        _, receipt = await answer(d)
        require(
            receipt["state"] == "not_counted"
            and "träning" in receipt["presentation"]["body"]
        )
        admissions = await repo.many(
            conn,
            "select checkpoint from app.dpp_recipient_admissions where booking_id=%s order by check_order",
            (d["booking"],),
        )
        require([a["checkpoint"] for a in admissions] == ["accept", "response"])
        require(
            not await repo.one(
                conn,
                """select 1 from app.dpp_recipient_qualifications q
                  join app.dpp_recipient_admissions a on a.id=q.admission_id
                  where a.booking_id=%s""",
                (d["booking"],),
            )
        )
        require(
            not await repo.one(
                conn,
                "select 1 from app.dpp_continuations where receipt_id=%s",
                (receipt["receipt_ref"],),
            )
        )

    await check(
        results,
        "response.admin_without_canonical_teacher_role_is_training_only",
        administrator_is_not_teacher,
    )
    return results
