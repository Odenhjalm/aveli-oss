
from __future__ import annotations
import base64
import hashlib
import hmac
import json
import re
from datetime import datetime, timedelta
from uuid import UUID, uuid4
from urllib.parse import urlsplit

from ..repositories import practice_bookings as repo, memberships
from .membership_access import membership_tier_from_row
from . import (
    practice_booking_terms as terms,
    swedish_time,
    text_catalog_service as texts,
)


_STATUS = {
    "not_found": 404,
    "access_denied": 403,
    "recipient_ineligible": 403,
    "round_unavailable": 409,
    "link_unavailable": 410,
    "slot_unavailable": 409,
    "overlap": 409,
    "time_invalid": 422,
    "contact_required": 409,
    "cancellation_closed": 409,
    "self_confirmation": 409,
    "command_conflict": 409,
    "revision_conflict": 409,
    "request_invalid": 422,
    "command_not_found": 404,
    "processing_unavailable": 503,
    "rebooking_target_invalid": 409,
    "terms_required": 422,
    "terms_changed": 409,
}


class PracticeError(Exception):
    def __init__(self, suffix):
        self.code = "practice_" + suffix
        self.status_code = _STATUS[suffix]
        super().__init__(self.code)


class WorkspaceRecovery(PracticeError):
    def __init__(self, detail):
        self.code = "qualification_evidence_unavailable"
        self.status_code = 409
        self.detail = detail
        Exception.__init__(self, self.code)


def t(key, **params):
    return texts.practice_text("practice." + key, **params)


def presentation(key, title=None):
    value = {"body": t(key)}
    if title:
        value["title"] = t(title)
    return value


def action(kind, **target):
    return {
        "kind": kind,
        "target": target,
        "presentation": {"label": t("action." + kind)},
    }


def uid(value, *, token=False):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise PracticeError("link_unavailable" if token else "not_found") from None


def _json(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
    ).encode()


def current_booking_terms():
    try:
        return terms.current_document()
    except terms.TermsUnavailable:
        raise PracticeError("processing_unavailable") from None


def booking_accept_outcome(acceptance):
    document = current_booking_terms()
    if not acceptance or not acceptance["accepted"]:
        raise PracticeError("terms_required")
    if (
        acceptance["version_id"] != document["version_id"]
        or acceptance["sha256"] != document["sha256"]
    ):
        raise PracticeError("terms_changed")
    return terms.ARCHIVE[document["version_id"]].outcome


class PracticeService:
    def __init__(self, conn, *, signing_key=None, frontend_url=None):
        self.conn = conn
        cloud_runtime = False
        if signing_key is None or frontend_url is None:
            from ..config import settings, _is_cloud_runtime

            cloud_runtime = _is_cloud_runtime()
            signing_key = settings.jwt_secret if signing_key is None else signing_key
            frontend_url = (
                settings.frontend_base_url if frontend_url is None else frontend_url
            )
        if (
            not isinstance(signing_key, str)
            or len(signing_key.encode()) < 32
            or signing_key == "change-me"
        ):
            raise PracticeError("processing_unavailable")
        self._key = signing_key.encode()
        self.frontend_url = str(frontend_url).rstrip("/")
        parsed = urlsplit(self.frontend_url)
        if (
            parsed.scheme not in ("https", "http")
            or not parsed.netloc
            or parsed.username
            or parsed.query
            or parsed.fragment
        ):
            raise PracticeError("processing_unavailable")
        if cloud_runtime and parsed.hostname in ("127.0.0.1", "localhost", "::1"):
            raise PracticeError("processing_unavailable")
        if parsed.scheme == "http" and parsed.hostname not in (
            "127.0.0.1",
            "localhost",
            "::1",
        ):
            raise PracticeError("processing_unavailable")

    def mac(self, domain, value):
        return hmac.new(
            self._key,
            b"dpp-c3-v1\0" + domain.encode() + b"\0" + _json(value),
            hashlib.sha256,
        ).digest()

    def token(self, ref):
        ref = uid(ref)
        return (
            UUID(ref).hex
            + "."
            + base64.urlsafe_b64encode(self.mac("link", ref)).decode().rstrip("=")
        )

    def token_ref(self, token):
        if not isinstance(token, str) or not re.fullmatch(
            r"[0-9a-f]{32}\.[A-Za-z0-9_-]{43}", token
        ):
            raise PracticeError("link_unavailable")
        return uid(token[:32], token=True)

    def token_matches(self, row, token):
        return hmac.compare_digest(
            hashlib.sha256(token.encode()).digest(), bytes(row["token_digest"])
        )

    def invitation_url(self, row):
        token = self.token(row["id"])
        return (
            self.frontend_url + "/practice/invite/" + token
            if self.token_matches(row, token)
            else None
        )

    def cursor(self, actor, context, after):
        body = (
            base64.urlsafe_b64encode(
                _json({"a": str(actor), "c": context, "o": list(map(str, after))})
            )
            .decode()
            .rstrip("=")
        )
        sig = base64.urlsafe_b64encode(self.mac("cursor", body)).decode().rstrip("=")
        return body + "." + sig

    def decode_cursor(self, value, actor, context):
        if value is None:
            return None
        try:
            if len(value) > 2048:
                raise ValueError()
            body, sig = value.split(".")
            expected = (
                base64.urlsafe_b64encode(self.mac("cursor", body)).decode().rstrip("=")
            )
            if not hmac.compare_digest(sig, expected):
                raise ValueError()
            obj = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
            if obj["a"] != str(actor) or obj["c"] != context or len(obj["o"]) != 2:
                raise ValueError()
            at = datetime.fromisoformat(obj["o"][0])
            if at.tzinfo is None:
                raise ValueError()
            return at, str(UUID(obj["o"][1]))
        except (ValueError, TypeError, KeyError, UnicodeError):
            raise PracticeError("request_invalid") from None

    async def active(self, actor):
        row = await repo.subject(self.conn, actor)
        if not row or row["deletion_state"] != "active":
            raise PracticeError("access_denied")
        return row

    async def member(self, actor):
        await self.active(actor)
        membership = await memberships.get_membership(actor, conn=self.conn)
        tier = membership_tier_from_row(membership)
        if tier is None:
            raise PracticeError("recipient_ineligible")
        return membership, tier

    async def round(
        self, actor, family, round_ref, *, writable=False, preserve_recovery=False
    ):
        from .diploma_requirements import resolve_round, DiplomaRequirementsError

        try:
            result = await resolve_round(
                self.conn,
                subject_id=str(actor),
                family_id=str(family),
                round_ref=str(round_ref),
            )
        except DiplomaRequirementsError as exc:
            if (
                preserve_recovery
                and exc.code == "qualification_evidence_unavailable"
                and exc.recovery_attempt_id
            ):
                raise WorkspaceRecovery(exc.detail()) from None
            raise PracticeError(
                "not_found"
                if exc.status_code == 404 and not getattr(exc, "prepass", False)
                else "round_unavailable"
            ) from None
        if writable and (
            not result.get("pass_binding")
            or result.get("credential")
            or result.get("active_family_credential")
        ):
            raise PracticeError("round_unavailable")
        return result

    async def usable_contact(self, actor):
        row = await repo.contact(self.conn, actor)
        if not row or not row.get("phone") or not row.get("provider_given_name"):
            raise PracticeError("contact_required")
        return row

    async def link_state(self, row, at):
        if await repo.issued_round(self.conn, row["round_id"]):
            return "issued"
        if row["revoked_at"] is not None:
            return "revoked"
        if at >= row["expires_at"]:
            return "expired"
        return "active"

    async def valid_link(self, token, *, row=None):
        row = row or await repo.link(self.conn, self.token_ref(token))
        if (
            not row
            or not self.token_matches(row, token)
            or await self.link_state(row, await repo.now(self.conn)) != "active"
            or await repo.active_family_credential(
                self.conn, row["provider_subject_id"], row["family_id"]
            )
        ):
            raise PracticeError("link_unavailable")
        try:
            await self.active(row["provider_subject_id"])
            await self.round(
                row["provider_subject_id"],
                row["family_id"],
                row["round_id"],
                writable=True,
            )
        except PracticeError:
            raise PracticeError("link_unavailable") from None
        return row

    async def workspace(self, actor, family, round_ref):
        await self.active(actor)
        d = await self.round(actor, family, round_ref, preserve_recovery=True)
        cred = d.get("credential")
        v = d["version"]
        p = d["practice_progress"]
        state = (
            "revoked"
            if cred and cred["status"] == "revoked"
            else ("issued" if cred else "pending_practice")
        )
        if v["policy_kind"] == "legacy_unique_recipients":
            count = p["counted_recipient_count"]
            required = v["minimum_unique_recipients"]
            progress = {
                "qualification_policy_kind": "legacy_recipient_count_v1",
                "counted_recipient_count": count,
                "required_count": required,
                "fulfilled": p["fulfilled"],
                "presentation": {
                    "body": t(
                        "workspace.progress",
                        counted_recipient_count=count,
                        required_count=required,
                    )
                },
            }
        elif v["policy_kind"] == "teacher_set_recipients":
            progress = {
                "qualification_policy_kind": "teacher_set_recipient_count_v1",
                "approved_recipient_count": p["approved_recipient_count"],
                "required_count": p["required_count"],
                "teacher_approved": p["teacher_approved"],
                "fulfilled": p["fulfilled"],
                "progress_presentation": {
                    "body": t(
                        "workspace.progress.teacher_set",
                        approved_recipient_count=p["approved_recipient_count"],
                        required_count=p["required_count"],
                    )
                },
                "presentation": {
                    "body": t("workspace.progress.teacher_set_rule", required_count=p["required_count"])
                },
            }
        else:
            progress = {
                "qualification_policy_kind": "qualified_recipients_or_teacher_v1",
                "fulfilled": p["fulfilled"],
                "diploma_peers": {
                    "qualified_count": p["diploma_peers"]["qualified_count"],
                    "required_count": 3,
                    "presentation": {
                        "body": t(
                            "workspace.progress.diploma_peers",
                            qualified_count=p["diploma_peers"]["qualified_count"],
                        )
                    },
                },
                "teacher": {
                    "qualified_count": p["teacher"]["qualified_count"],
                    "required_count": 1,
                    "presentation": {
                        "body": t(
                            "workspace.progress.teacher",
                            qualified_count=p["teacher"]["qualified_count"],
                        )
                    },
                },
                "presentation": presentation("workspace.progress.qualified_rule"),
            }
        target = {
            "course_family_id": str(family),
            "qualification_round_ref": str(round_ref),
        }
        actions = [action("view_slots", **target)]
        if state == "pending_practice" and not d.get("active_family_credential"):
            actions += [
                action("edit_contact"),
                action("create_link", **target),
                action("create_slot", **target),
            ]
        return {
            "course_family_id": str(family),
            "qualification_round_ref": str(round_ref),
            "requirements_version_ref": str(v["id"]),
            "required_duration_minutes": v["required_duration_minutes"],
            "qualification_progress": progress,
            "state": state,
            "presentation": presentation(
                "workspace." + ("pending" if state == "pending_practice" else state),
                "workspace.title",
            ),
            "actions": actions,
        }

    async def contact_read(self, actor, revision=None, saved=False):
        await self.active(actor)
        row = await repo.contact(self.conn, actor, revision)
        p = presentation("contact.body", "contact.title")
        if saved:
            p["status"] = t("contact.saved")
        return {
            "revision_ref": str(row["id"]) if row else None,
            "provider_given_name": row.get("provider_given_name") if row else None,
            "phone_number": row.get("phone") if row else None,
            "presentation": p,
            "field_presentation": {
                "provider_given_name": {"label": t("contact.given_name")},
                "phone_number": {"label": t("contact.phone")},
            },
            "actions": [action("edit_contact"), action("save_contact")],
        }

    async def link_read(self, actor, family, round_ref, *, ref=None, saved=None):
        d = await self.round(actor, family, round_ref)
        row = (
            await repo.link(self.conn, ref)
            if ref
            else await repo.current_link(self.conn, actor, family, round_ref)
        )
        if row and (
            str(row["provider_subject_id"]) != str(actor)
            or str(row["round_id"]) != str(round_ref)
        ):
            raise PracticeError("not_found")
        target = {
            "course_family_id": str(family),
            "qualification_round_ref": str(round_ref),
        }
        can_create = (
            not d.get("credential")
            and not d.get("active_family_credential")
            and bool(d.get("pass_binding"))
        )
        state = await self.link_state(row, await repo.now(self.conn)) if row else None
        url = self.invitation_url(row) if state == "active" and can_create else None
        actions = [action("create_link", **target)] if can_create else []
        if row and state == "active" and can_create:
            actions += [
                action("rotate_link", **target),
                action("revoke_link", link_ref=str(row["id"])),
            ]
            if url:
                actions.append(action("copy_link", invitation_url=url))
        p = presentation(
            "link.empty"
            if not row
            else ("link.active" if state == "active" else "link.closed"),
            "link.title",
        )
        if saved:
            p["status"] = t("link." + saved)
        return {
            "qualification_round_ref": str(round_ref),
            "link": None
            if not row
            else {
                "link_ref": str(row["id"]),
                "created_at": row["issued_at"],
                "expires_at": row["expires_at"],
                "state": state,
                "invitation_url": url,
            },
            "presentation": p,
            "actions": actions,
        }

    async def slot_read(self, actor, row, *, token=None, previous=None):
        state = (
            "booked"
            if row["booked"]
            else (
                "withdrawn"
                if row["withdrawn_at"]
                else (
                    "round_closed"
                    if await repo.issued_round(self.conn, row["round_id"])
                    else (
                        "expired"
                        if await repo.now(self.conn) >= row["starts_at"]
                        else "available"
                    )
                )
            )
        )
        actions = []
        if state == "available":
            if token:
                target = {"invitation_token": token, "slot_ref": str(row["id"])}
                if previous:
                    target["rebooks_booking_ref"] = str(previous)
                actions = [action("book", **target)]
            elif str(row["provider_subject_id"]) == str(actor):
                actions = [action("withdraw_slot", slot_ref=str(row["id"]))]
        return {
            "slot_ref": str(row["id"]),
            "qualification_round_ref": str(row["round_id"]),
            "starts_at": row["starts_at"],
            "ends_at": row["ends_at"],
            "duration_minutes": row["duration_minutes"],
            "schedule_display": swedish_time.format_booking_schedule(
                row["starts_at"], row["ends_at"]
            ),
            "state": state,
            "presentation": presentation("slot." + state),
            "actions": actions,
        }

    def page(self, actor, context, rows):
        more = len(rows) > 50
        rows = rows[:50]
        cursor = (
            self.cursor(actor, context, (rows[-1]["starts_at"], rows[-1]["id"]))
            if more
            else None
        )
        return rows, cursor, {"more_label": t("action.more")} if more else None

    async def slot_list(self, actor, family, round_ref, cursor=None):
        await self.active(actor)
        await self.round(actor, family, round_ref)
        context = ["slots", str(family), str(round_ref), "start_id_asc"]
        rows = await repo.slots(
            self.conn,
            actor,
            family,
            round_ref,
            self.decode_cursor(cursor, actor, context),
        )
        rows, next_cursor, lp = self.page(actor, context, rows)
        return {
            "items": [await self.slot_read(actor, r) for r in rows],
            "next_cursor": next_cursor,
            "list_presentation": lp,
            "presentation": presentation("slots.body"),
            "field_presentation": {
                "starts_at": {"label": t("slot.starts_at")},
                "duration_minutes": {"label": t("slot.duration")},
            },
        }

    async def rebooking(self, actor, previous, link):
        if not previous:
            return
        old = await repo.booking(self.conn, actor, previous)
        if (
            not old
            or str(old["recipient_subject_id"]) != str(actor)
            or old["status"] != "cancelled"
            or old["mode"] != "practice"
            or (old["provider_subject_id"], old["family_id"], old["round_id"])
            != (link["provider_subject_id"], link["family_id"], link["round_id"])
        ):
            raise PracticeError("rebooking_target_invalid")

    async def invitation(self, actor, token, cursor=None, previous=None):
        await self.member(actor)
        row = await self.valid_link(token)
        if str(row["provider_subject_id"]) == str(actor):
            raise PracticeError("self_confirmation")
        await self.rebooking(actor, previous, row)
        contact = await self.usable_contact(row["provider_subject_id"])
        context = [
            "invitation",
            str(row["id"]),
            str(previous) if previous else None,
            "start_id_asc",
        ]
        slots = await repo.slots(
            self.conn,
            row["provider_subject_id"],
            row["family_id"],
            row["round_id"],
            self.decode_cursor(cursor, actor, context),
            True,
        )
        slots, next_cursor, lp = self.page(actor, context, slots)
        projected = []
        for sl in slots:
            dto = await self.slot_read(actor, sl, token=token, previous=previous)
            dto.pop("qualification_round_ref")
            dto.pop("state")
            projected.append(dto)
        result = {
            "link_ref": str(row["id"]),
            "provider_display_name": contact["provider_given_name"],
            "provider_name_presentation": None,
            "course_family_label": await repo.family_name(self.conn, row["family_id"]),
            "slots": projected,
            "next_cursor": next_cursor,
            "list_presentation": lp,
            "presentation": presentation("invitation.body", "invitation.title"),
            "actions": [],
        }
        result["booking_terms"] = terms.invitation_document(current_booking_terms())
        return result

    async def booking_read(self, actor, ref, *, row=None, include_terms=True):
        await self.active(actor)
        row = row or await repo.booking(self.conn, actor, ref)
        if not row:
            raise PracticeError("not_found")
        at = await repo.now(self.conn)
        state = (
            "cancelled"
            if row["status"] == "cancelled"
            else (
                "response_received"
                if row["has_response"]
                else (
                    "booked"
                    if at < row["ends_at"]
                    else (
                        "awaiting_response"
                        if at <= row["ends_at"] + timedelta(hours=168)
                        else "response_closed"
                    )
                )
            )
        )
        actions = [action("view_booking", booking_ref=str(row["id"]))]
        if row["status"] == "accepted" and at < row["starts_at"]:
            actions.append(action("cancel_booking", booking_ref=str(row["id"])))
        dto = {
            "booking_ref": str(row["id"]),
            "qualification_round_ref": str(row["round_id"]),
            "starts_at": row["starts_at"],
            "ends_at": row["ends_at"],
            "schedule_display": swedish_time.format_booking_schedule(
                row["starts_at"], row["ends_at"]
            ),
            "state": state,
            "rebooks_booking_ref": str(row["previous_booking_id"])
            if row["previous_booking_id"]
            else None,
            "presentation": presentation("booking." + state),
            "actions": actions,
        }
        if str(row["provider_subject_id"]) == str(actor):
            dto.update(
                viewer="provider",
                recipient_display_name=row["recipient_display_name"],
                recipient_name_presentation=None
                if row["recipient_display_name"]
                else presentation("identity.unavailable"),
            )
        else:
            contact = await repo.contact(self.conn, row["provider_subject_id"])
            active = await repo.subject(self.conn, row["provider_subject_id"])
            visible = (
                row["status"] == "accepted"
                and at <= row["ends_at"] + timedelta(hours=24)
                and active
                and active["deletion_state"] == "active"
                and contact
                and contact.get("phone")
            )
            dto.update(
                viewer="recipient",
                provider_display_name=row["provider_given_name"],
                provider_name_presentation=None
                if row["provider_given_name"]
                else presentation("identity.unavailable"),
                phone={
                    "number": contact["phone"],
                    "visible_until": row["ends_at"] + timedelta(hours=24),
                    "label": t("contact.phone"),
                }
                if visible
                else None,
                phone_presentation=presentation(
                    "phone.visible" if visible else "phone.hidden"
                ),
                response_receipt={"receipt_ref": str(row["receipt_id"])}
                if row["receipt_id"]
                else None,
            )
            if include_terms:
                receipt = await repo.booking_terms_receipt(self.conn, ref, actor)
                if receipt is not None:
                    try:
                        dto["terms_receipt"] = terms.recipient_receipt(receipt)
                    except terms.TermsUnavailable:
                        raise PracticeError("processing_unavailable") from None
            if state == "cancelled" and row["link_id"]:
                link = await repo.link(self.conn, row["link_id"])
                if (
                    link
                    and await self.link_state(link, at) == "active"
                    and not await repo.active_family_credential(
                        self.conn, link["provider_subject_id"], link["family_id"]
                    )
                ):
                    url = self.invitation_url(link)
                    if url:
                        actions.append(
                            action(
                                "open_rebooking",
                                invitation_url=url,
                                rebooks_booking_ref=str(row["id"]),
                            )
                        )
        return dto

    async def booking_list(self, actor, cursor=None):
        await self.active(actor)
        context = ["bookings", "both", "start_id_asc"]
        rows = await repo.bookings(
            self.conn, actor, self.decode_cursor(cursor, actor, context)
        )
        rows, next_cursor, lp = self.page(actor, context, rows)
        return {
            "items": [
                await self.booking_read(actor, r["id"], row=r, include_terms=False)
                for r in rows
            ],
            "next_cursor": next_cursor,
            "list_presentation": lp,
            "presentation": presentation("bookings.body"),
        }

    async def command_read(self, actor, ref):
        await self.active(actor)
        row = await repo.command(self.conn, actor, ref)
        if not row:
            raise PracticeError("command_not_found")
        if row["operation"] in {"response", "response_correction", "note_revision", "reflection"}:
            from .practice_report_service import PracticeReportService

            return await PracticeReportService(self.conn).command_read(actor, ref)
        kinds = {
            "contact_write": "contact",
            "link_issue": "link",
            "link_rotate": "link",
            "link_revoke": "link",
            "slot_create": "slot",
            "slot_withdraw": "slot",
            "booking_accept": "booking",
            "booking_cancel": "booking",
        }
        kind = kinds.get(row["operation"])
        if not kind:
            raise PracticeError("command_not_found")
        return {
            "command_id": str(ref),
            "state": "recorded",
            "result": {
                "kind": "resource",
                "resource_kind": kind,
                "resource_ref": str(row["result_ref"]) if row["result_ref"] else None,
            },
            "presentation": presentation("command.recorded"),
            "actions": [action("read_command", command_id=str(ref))],
        }

    async def command_recipient_bundle(self, actor, ref):
        row = await repo.command(self.conn, actor, ref)
        if row and row["operation"] in {"response", "response_correction", "note_revision"}:
            return True
        if not row or row["operation"] not in ("booking_accept", "booking_cancel"):
            return False
        booking = await repo.booking(self.conn, actor, row["result_ref"])
        return bool(booking and str(booking["recipient_subject_id"]) == str(actor))

    async def mutate(
        self,
        actor,
        operation,
        payload,
        *,
        family=None,
        round_ref=None,
        ref=None,
        token=None,
    ):
        """Called inside one transaction; snapshot+command+domain rows commit together."""
        actor = uid(actor)
        data = payload.model_dump(mode="json")
        if operation == "booking_accept" and data.get("terms_acceptance") is None:
            # Preserve bindings made by clients before the optional field existed.
            data.pop("terms_acceptance", None)
        command_id = data["command_id"]
        parsed_start = None
        if operation == "slot_create":
            try:
                parsed_start = swedish_time.parse_booking_start(data["starts_at"])
            except swedish_time.BookingTimeError:
                raise PracticeError("time_invalid") from None
            data["starts_at"] = parsed_start.isoformat()
        # Discovery is not authority. Every discovered target is checked again
        # after the shared sorted account locks and before any state mutation.
        link = None
        sl = None
        booking = None
        subjects = {actor}
        if token:
            ref = self.token_ref(token)
            link = await repo.link(self.conn, ref)
            if link:
                subjects.add(str(link["provider_subject_id"]))
                family = str(link["family_id"])
                round_ref = str(link["round_id"])
        elif operation in ("link_revoke", "slot_withdraw", "booking_cancel"):
            if operation == "link_revoke":
                link = await repo.link(self.conn, ref)
                if link and str(link["provider_subject_id"]) == actor:
                    family = str(link["family_id"])
                    round_ref = str(link["round_id"])
                else:
                    raise PracticeError("not_found")
            elif operation == "slot_withdraw":
                sl = await repo.slot(self.conn, ref)
                if (
                    sl
                    and sl["mode"] == "practice"
                    and str(sl["provider_subject_id"]) == actor
                ):
                    family = str(sl["family_id"])
                    round_ref = str(sl["round_id"])
                else:
                    raise PracticeError("not_found")
            else:
                booking = await repo.booking(self.conn, actor, ref)
                if not booking:
                    raise PracticeError("not_found")
                subjects.update(
                    map(
                        str,
                        (
                            booking["provider_subject_id"],
                            booking["recipient_subject_id"],
                        ),
                    )
                )
                family = str(booking["family_id"])
                round_ref = str(booking["round_id"])
        if operation == "booking_accept":
            subjects.update(await repo.reservation_subjects(self.conn, list(subjects)))
        await repo.lock(self.conn, subjects)
        await self.active(actor)
        if operation == "booking_accept" and not (
            await repo.reservation_subjects(self.conn, list(subjects))
        ).issubset(subjects):
            # Discovery changed before the account locks. Never take a late
            # participant lock; caller may retry the same command safely.
            raise PracticeError("processing_unavailable")
        locked_membership = (
            await memberships.get_membership_for_update(actor, conn=self.conn)
            if operation == "booking_accept"
            else None
        )
        if family:
            await self.conn.execute(
                "select app.dpp_lock_families(%s::uuid[])", ([str(family)],)
            )
        # Bind all explicit path context as well as normalized request, including
        # the invitation revision. The token itself only enters a keyed digest.
        binding = self.mac(
            "command",
            {
                "operation": operation,
                "family": family,
                "round": round_ref,
                "ref": ref,
                "token": token,
                "body": data,
            },
        )
        prior = await repo.command(self.conn, actor, command_id)
        if prior:
            if prior["operation"] != operation or not hmac.compare_digest(
                bytes(prior["protected_binding"] or b""), binding
            ):
                raise PracticeError("command_conflict")
            return await self._result(
                actor, operation, prior["result_ref"], family, round_ref
            ), True
        at = await repo.now(self.conn)
        result = None
        outcome = "recorded"
        if operation == "contact_write":
            current = await repo.contact(self.conn, actor)
            if (str(current["id"]) if current else None) != data["expected_revision"]:
                raise PracticeError("revision_conflict")
            policy = await repo.contact_policy(self.conn)
            if not policy:
                raise PracticeError("processing_unavailable")
            result = uuid4()
            await repo.save_contact(
                self.conn,
                actor,
                result,
                policy["policy_ref"],
                data["provider_given_name"],
                data["phone_number"],
            )
        elif operation in ("link_issue", "link_rotate", "slot_create"):
            await repo.lock_round(self.conn, actor, family, round_ref)
            d = await self.round(actor, family, round_ref, writable=True)
            await self.usable_contact(actor)
            if operation == "slot_create":
                start = parsed_start
                duration = data["duration_minutes"]
                if (
                    duration != d["version"]["required_duration_minutes"]
                    or duration < 15
                    or duration > 180
                    or duration % 5
                    or not at < start <= at + timedelta(hours=2160)
                ):
                    raise PracticeError("time_invalid")
                rev = await repo.session_revision(
                    self.conn,
                    actor,
                    family,
                    round_ref,
                    d["pin"]["id"],
                    d["version"]["id"],
                    duration,
                )
                result = uuid4()
                await repo.create_slot(
                    self.conn,
                    result,
                    rev,
                    start,
                    start + timedelta(minutes=duration),
                    *swedish_time.booking_local_components(start),
                )
            else:
                current = await repo.current_link(self.conn, actor, family, round_ref)
                if (str(current["id"]) if current else None) != data[
                    "expected_link_ref"
                ]:
                    raise PracticeError("revision_conflict")
                if operation == "link_rotate" and (
                    not current or await self.link_state(current, at) != "active"
                ):
                    raise PracticeError("link_unavailable")
                result = uuid4()
                issued = current["issued_at"] if operation == "link_rotate" else at
                expiry = (
                    current["expires_at"]
                    if operation == "link_rotate"
                    else at + timedelta(hours=2160)
                )
                digest = hashlib.sha256(self.token(result).encode()).digest()
                await repo.save_link(
                    self.conn,
                    result,
                    actor,
                    family,
                    round_ref,
                    digest,
                    issued,
                    expiry,
                    current["id"] if current else None,
                )
        elif operation == "link_revoke":
            await repo.revoke_link(self.conn, ref)
            result = ref
        elif operation == "slot_withdraw":
            sl = await repo.slot(self.conn, ref, True)
            if sl["booked"]:
                raise PracticeError("slot_unavailable")
            await repo.withdraw_slot(self.conn, ref)
            result = ref
        elif operation == "booking_accept":
            membership = locked_membership
            tier = membership_tier_from_row(membership)
            if tier is None:
                raise PracticeError("recipient_ineligible")
            link = await self.valid_link(token)
            if str(link["provider_subject_id"]) == actor:
                raise PracticeError("self_confirmation")
            await repo.lock_round(
                self.conn, link["provider_subject_id"], family, round_ref
            )
            d = await self.round(
                link["provider_subject_id"], family, round_ref, writable=True
            )
            await self.rebooking(actor, data["rebooks_booking_ref"], link)
            await repo.expire_reservations(self.conn, list(subjects))
            sl = await repo.slot(self.conn, data["slot_ref"], True)
            at = await repo.now(self.conn)
            tier = membership_tier_from_row(membership)
            if tier is None:
                raise PracticeError("recipient_ineligible")
            if (
                not sl
                or sl["mode"] != "practice"
                or (sl["provider_subject_id"], sl["family_id"], sl["round_id"])
                != (link["provider_subject_id"], link["family_id"], link["round_id"])
                or sl["booked"]
                or sl["withdrawn_at"]
                or at >= sl["starts_at"]
            ):
                raise PracticeError("slot_unavailable")
            outcome = booking_accept_outcome(data.get("terms_acceptance"))
            contact = await self.usable_contact(link["provider_subject_id"])
            result = uuid4()
            await repo.create_booking(
                self.conn,
                result,
                actor,
                sl,
                link["id"],
                data["rebooks_booking_ref"],
                at,
            )
            await repo.capture_contact(self.conn, result, contact)
            try:
                await repo.capture_admission(
                    self.conn,
                    result,
                    actor,
                    membership,
                    tier,
                    family,
                    d["version"]["policy_ref"],
                    at,
                )
            except repo.PracticeSourceUnavailable:
                raise PracticeError("processing_unavailable") from None
        elif operation == "booking_cancel":
            booking = await repo.booking(self.conn, actor, ref, True)
            if booking["status"] == "accepted":
                if await repo.now(self.conn) >= booking["starts_at"]:
                    raise PracticeError("cancellation_closed")
                await repo.cancel(self.conn, ref, actor)
            result = ref
        else:
            raise PracticeError("request_invalid")
        await repo.record_command(
            self.conn,
            actor,
            command_id,
            operation,
            family,
            ref or round_ref or actor,
            binding,
            outcome,
            result,
        )
        return await self._result(actor, operation, result, family, round_ref), False

    async def _result(self, actor, op, ref, family, round_ref):
        if op == "contact_write":
            return await self.contact_read(actor, ref, True)
        if op.startswith("link_"):
            return await self.link_read(
                actor,
                family,
                round_ref,
                ref=ref,
                saved="created"
                if op == "link_issue"
                else ("rotated" if op == "link_rotate" else None),
            )
        if op.startswith("slot_"):
            row = await repo.slot(self.conn, ref)
            if not row or str(row["provider_subject_id"]) != str(actor):
                raise PracticeError("not_found")
            return await self.slot_read(actor, row)
        return await self.booking_read(actor, ref)
