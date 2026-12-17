"""C3 quality reads after issuance. Observation has no effect on practice or credentials."""
from collections import defaultdict
from psycopg import errors

from ..repositories import practice_quality as repo
from ..schemas.practice_quality import QualityList, QualityRead
from . import swedish_time
from .practice_booking_service import PracticeError, PracticeService, presentation, uid


class QualityService(PracticeService):
    # The pagination context is specific to this operator and this ordered collection.
    cursor_context = ["practice-quality", "issued_at_credential_asc"]

    async def admit(self, actor):
        try:
            allowed = await repo.reader_admitted(self.conn, actor)
        except (errors.UndefinedTable, errors.UndefinedColumn):
            raise PracticeError("access_denied") from None
        if not allowed:
            raise PracticeError("access_denied")

    async def detail(self, value):
        credential = uid(value)
        if not await repo.issued(self.conn, credential):
            raise PracticeError("not_found")
        return (await self.project([credential]))[0]

    async def listing(self, actor, cursor):
        after = self.decode_cursor(cursor, actor, self.cursor_context)
        selected, next_cursor, list_text = self.page(
            actor, self.cursor_context, await repo.list_ids(self.conn, after)
        )
        return QualityList(
            items=await self.project([row["id"] for row in selected]), next_cursor=next_cursor,
            list_presentation=list_text, presentation=presentation("quality.body", "quality.title"),
        )

    async def project(self, credential_ids):
        if not credential_ids:
            return []
        bookings = await repo.evidence_bookings(self.conn, credential_ids)
        directions = await repo.current_directions(self.conn, bookings)
        by_credential = defaultdict(list)
        corrections = defaultdict(list)
        for row in bookings:
            by_credential[str(row["credential_id"])].append(row)
        for row in await repo.correction_refs(self.conn, credential_ids):
            corrections[str(row["credential_id"])].append(row["correction_event_id"])
        return [self.item(ref, by_credential[str(ref)], corrections[str(ref)], directions)
                for ref in credential_ids]

    @staticmethod
    def item(ref, bookings, corrections, directions):
        own_teacher = any(b["own_teacher"] for b in bookings)
        mutual = any((b["family_id"], b["provider_subject_id"], b["recipient_subject_id"]) in directions
                     and (b["family_id"], b["recipient_subject_id"], b["provider_subject_id"]) in directions
                     for b in bookings)
        actors = {}
        times = []
        for b in bookings:
            if b["provider_active"]:
                actors[b["provider_subject_id"]] = None
            if b["recipient_active"]:
                actors[b["recipient_subject_id"]] = None
            times.append({"starts_at": b["starts_at"], "ends_at": b["ends_at"],
                          "schedule_display": swedish_time.format_booking_schedule(b["starts_at"], b["ends_at"])})
        flags = (("own_teacher", own_teacher), ("mutual", mutual))
        return QualityRead(
            quality_ref=ref, credential_ref=ref, booking_refs=[b["id"] for b in bookings],
            actor_refs=list(actors), session_times=times, own_teacher_recipient=own_teacher,
            mutual_confirmation=mutual,
            relationship_presentations=[presentation("relationship." + key) for key, present in flags if present],
            correction_refs=corrections, warning_state="correction_after_issue" if corrections else "none",
            presentation=presentation("quality.warning" if corrections else "quality.body", "quality.title"),
            actions=[],
        )
