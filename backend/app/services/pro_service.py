
import base64
import hmac
import json
import unicodedata
from datetime import datetime
from uuid import UUID, uuid4

from psycopg import errors

from ..repositories import pro as repo
from .. import pro_terms_documents
from . import pro_command_binding as binding_keys
from . import pro_review_authority_service as authority
from . import pro_activation_consumer as activation
from . import pro_text_catalog as catalog
from . import swedish_time
from . import text_catalog_service as texts

_STATUS = {
    "request_invalid": 422, "not_found": 404, "command_conflict": 409, "command_not_found": 404,
    "revision_conflict": 409, "processing_unavailable": 503, "not_eligible_yet": 409,
    "teacher_excluded": 409, "account_inactive": 409, "state_conflict": 409,
    "presentation_consumed": 409, "terms_unavailable": 409, "terms_version_stale": 409,
    "terms_not_accepted": 422, "reviewer_not_authorized": 403, "application_not_pending": 409,
    "review_conflict_of_interest": 409, "review_relation_unavailable": 503,
    "decision_unavailable": 409, "reason_required": 422,
}
# The stored context of every presentation and answer (Pro order rule 2).
DIPLOMA_VIEW = "diploma_view"
STATUS_CODE = {"not_chosen": "not_chosen", "applied": "applied", "reviewed": "approved", "active": "active",
               "rejected": "rejected", "suspended": "suspended"}
APPLICATION_STATE = {"started": "open", "submitted": "submitted", "approved": "approved",
                     "rejected": "rejected", "withdrawn": "withdrawn"}
REASON_CODES = catalog.REASON_CODES
REJECTION_AND_SUSPENSION_OPEN = False
SELLING_OPEN = False
PAGE = 50


class ProError(Exception):
    def __init__(self, suffix):
        self.code = "pro_" + suffix
        self.status_code = _STATUS[suffix]
        super().__init__(self.code)


def t(text_id):
    return texts.pro_text(text_id)


def uid(value):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ProError("not_found") from None


def display(instant):
    return f"{swedish_time.format_swedish_date_with_year(instant)} {swedish_time.format_swedish_clock(instant)}"


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()


def status_code(stored, open_application):
    if stored == "not_chosen" and open_application is not None:
        return "chosen"
    return STATUS_CODE[stored]


def classify_decisions(rows):
    out, persists = [], False
    for d in rows:
        if d["outcome"] in ("approve", "reject"):
            out.append((d, "review", "pro.operator.receipt." + ("approved" if d["outcome"] == "approve" else "rejected")))
        elif d["outcome"] == "suspend":
            out.append((d, "reinstatement" if persists else "suspension",
                        "pro.operator.receipt." + ("kept_suspended" if persists else "suspended")))
            persists = True
        else:
            out.append((d, "reinstatement", "pro.operator.receipt.reinstated"))
            persists = False
    return out, persists


def persisting_suspension(rows):
    current = None
    for d in rows:
        if d["outcome"] == "suspend" and current is None:
            current = d
        elif d["outcome"] == "restore":
            current = None
    return current


class ProService:
    def __init__(self, conn, *, signing_key=None):
        self.conn = conn
        if signing_key is None:
            from ..config import settings

            signing_key = settings.jwt_secret
        try:
            self._key = binding_keys.derive_key(signing_key)
        except binding_keys.BindingUnavailable:
            raise ProError("processing_unavailable") from None
        self._key_id = binding_keys.key_id(self._key)

    # --- shared ----------------------------------------------------------------

    def mac(self, domain, value):
        return binding_keys.bind(self._key, domain, value)

    async def active_subject(self, user_id, *, inactive="account_inactive"):
        row = await repo.subject(self.conn, user_id)
        if not row:
            raise ProError("not_found")
        if row["deletion_state"] != "active":
            raise ProError(inactive)
        return row

    async def replay(self, actor, command_id, operation, content):
        prior = await repo.command(self.conn, actor, command_id)
        if not prior:
            return None
        if prior["operation"] != operation or not binding_keys.matches(
                prior["hmac_key_id"], prior["request_hmac"], self._key, "command", content):
            raise ProError("command_conflict")
        return prior

    async def journal(self, actor, command_id, operation, binding, result_ref):
        try:
            async with self.conn.transaction():
                await repo.record_command(self.conn, command_id, actor, operation, binding, self._key_id, result_ref)
        except errors.UniqueViolation:
            # The id is already another actor's registered command: a conflict, never a retry loop.
            raise ProError("command_conflict") from None

    def cursor(self, actor, context, after):
        body = base64.urlsafe_b64encode(_json({"a": str(actor), "c": context, "o": list(map(str, after))})).decode().rstrip("=")
        return body + "." + base64.urlsafe_b64encode(self.mac("cursor", body)).decode().rstrip("=")

    def decode_cursor(self, value, actor, context, width):
        if value is None:
            return None
        try:
            if len(value) > 4096:
                raise ValueError()
            body, sig = value.split(".")
            if not hmac.compare_digest(sig, base64.urlsafe_b64encode(self.mac("cursor", body)).decode().rstrip("=")):
                raise ValueError()
            obj = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
            if obj["a"] != str(actor) or obj["c"] != context or len(obj["o"]) != width:
                raise ValueError()
            return obj["o"]
        except (ValueError, TypeError, KeyError, UnicodeError):
            raise ProError("request_invalid") from None

    # --- facts ------------------------------------------------------------------

    async def facts(self, user_id):
        f = {"user_id": str(user_id)}
        f["subject"] = await repo.subject(self.conn, user_id)
        if not f["subject"]:
            raise ProError("not_found")
        f["active"] = f["subject"]["deletion_state"] == "active"
        f["teacher"] = f["subject"]["role"] == "teacher"
        f["stored"] = await repo.stored_status(self.conn, user_id)
        f["applications"] = await repo.applications(self.conn, user_id)
        f["open"] = next((a for a in f["applications"] if a["state"] == "started"), None)
        f["submitted"] = next((a for a in f["applications"] if a["state"] == "submitted"), None)
        f["latest_application"] = f["applications"][-1] if f["applications"] else None
        f["status"] = status_code(f["stored"], f["open"])
        f["decisions"] = await repo.decisions(self.conn, user_id)
        f["suspension"] = persisting_suspension(f["decisions"])
        f["suspension_persists"] = f["suspension"] is not None
        f["latest_choice"] = await repo.latest_choice(self.conn, user_id)
        f["latest_answer"] = None if f["latest_choice"] is None else ("yes" if f["latest_choice"]["choice"] else "no")
        f["auto_presentation"] = await repo.automatic_presentation(self.conn, user_id)
        f["credentials"] = await repo.active_credentials(self.conn, user_id)
        f["eligible"] = bool(f["credentials"])  # Pro order rule 1: a valid diploma, never the exam alone
        f["rights"] = await repo.rights(self.conn, user_id)
        f["terms"] = await repo.current_terms(self.conn)
        membership = await repo.membership(self.conn, user_id)
        from ..utils.membership_status import is_membership_row_active

        f["membership_active"] = is_membership_row_active(membership)
        f["revision"] = await repo.account_revision(self.conn, user_id)
        f["latest_attempt_log"] = await repo.latest_activation_attempt(self.conn, user_id)
        f["rejection"] = next((d for d in reversed(f["decisions"]) if d["outcome"] == "reject"), None)
        return f


    def question_anchor(self, f):
        """The account's first valid diploma, or None: the question hangs on nothing else (Pro order rule 1)."""
        if not f["credentials"]:
            return None
        return {"kind": "diploma", "attempt_id": str(f["credentials"][0]["assessment_attempt_id"])}

    def question_deliverable(self, f, *, writable, lit):
        """Until it is answered: an acknowledged question without an answer is delivered again."""
        return (f["latest_choice"] is None and not f["teacher"] and f["active"] and writable and lit and f["eligible"])

    def info_rows(self, f, *, change):
        rows = []
        for key in ("family", "share", "rules", "review", "identity", "reporting", "education_unaffected"):
            if change and key == "review" and f["latest_application"] and f["latest_application"]["state"] == "approved" \
                    and not f["suspension_persists"]:
                continue
            rows.append({"body": t("pro.offer.info." + key)})
        if not SELLING_OPEN:
            rows.append({"body": t("pro.notice.selling_not_open")})
        return rows

    def right_rows(self, f, *, operator=False):
        out = []
        for r in f["rights"]:
            ended = r["ended_at"] is not None or r["credential_status"] == "revoked"
            if ended:
                effect, text = "ended_credential_revoked", "pro.right.ended_revoked"
            elif f["teacher"]:
                effect, text = "teacher_excluded", "pro.right.teacher_excluded"
            elif f["stored"] != "active":
                effect, text = "paused_status", "pro.right.paused_status"
            elif not f["membership_active"]:
                effect, text = "paused_membership", "pro.right.paused_membership"
            else:
                effect, text = "effective", "pro.right.saved"
            row = {"course_family_id": str(r["course_family_id"]), "family_title": r["family_title"],
                   "state": "ended" if ended else "saved"}
            if operator:
                row["presentation"] = {"body": t("pro.right.ended_revoked" if ended else "pro.right.saved")}
            else:
                row["effect"] = effect
                row["presentation"] = {"body": t(text)}
            out.append(row)
        return out

    def activation_notice(self, f):
        if f["credentials"]:
            log = f["latest_attempt_log"]
            if log and log["status_class"] == "escalated":
                return "pro.notice.activation_failed"
            return "pro.notice.activation_pending"
        return "pro.notice.awaiting_diploma"

    def reason_notices(self, f):
        rows = []
        if f["suspension_persists"]:
            rows.append({"body": t("pro.notice.suspension." + f["suspension"]["reason_code"])})
            rows.append({"body": t("pro.notice.suspension_contact")})
        elif f["status"] == "rejected" and f["rejection"] is not None:
            rows.append({"body": t("pro.notice.rejection." + f["rejection"]["reason_code"])})
        return rows

    def answer_action(self, kind, consequence):
        return {"kind": kind, "target": {"source": DIPLOMA_VIEW},
                "presentation": {"label": t("pro.offer.answer." + ("yes" if kind == "answer_yes" else "no")),
                                 "consequence": t(consequence)}}

    async def projection(self, user_id, *, writable=True, lit=True, f=None, context_ref=None):
        f = f or await self.facts(user_id)
        out = await self._projection(f, writable=writable, lit=lit)
        from . import connect_account_service as connect

        context_ref = context_ref or next((str(c["course_family_id"]) for c in f["credentials"]), None)
        if context_ref is not None:
            out["account"] = await connect.ConnectService(self.conn).step_for_pro(
                f["user_id"], DIPLOMA_VIEW, context_ref, writable=writable)
        return out

    async def _projection(self, f, *, writable=True, lit=True):
        status, effective = f["status"], f["status"]
        if status == "active" and not f["credentials"]:
            effective = "approved"
        out = {"status": status, "application_ref": None, "question": None,
               "presentation": {"title": t("pro.status.title"), "body": None}, "notices": [],
               "change_info": None, "family_rights": self.right_rows(f), "actions": [], "account": None}
        current = f["open"] or f["submitted"]
        if current is not None:
            out["application_ref"] = str(current["id"])
        notices = self.reason_notices(f)
        anchor = self.question_anchor(f)
        if not writable:
            out["presentation"]["body"] = t("pro.status.read_only.body")
            out["notices"] = notices
            return out
        if f["teacher"] and not f["suspension_persists"]:
            out["presentation"]["body"] = t("pro.status.teacher_excluded.body")
            out["notices"] = notices
            if f["latest_answer"] == "yes":
                out["actions"].append(self.answer_action("answer_no", self.no_consequence(effective)))
            return out
        if anchor is not None and self.question_deliverable(f, writable=writable, lit=lit):
            shown = f["auto_presentation"]
            out["question"] = {"presentation_ref": str(shown["id"]) if shown else None, "acknowledgement_required": shown is None,
                               "anchor": anchor, "question": {"body": t("pro.offer.question")},
                               "info": self.info_rows(f, change=False)}
            out["presentation"]["body"] = t("pro.status.not_chosen.body")
            out["actions"] = [self.answer_action("answer_yes", "pro.change.yes.start"),
                              self.answer_action("answer_no", "pro.change.no.decline")]
            out["notices"] = notices
            return out
        body, actions, change = self.state_row(f, effective)
        out["presentation"]["body"] = t(body)
        out["actions"] = actions
        if effective == "approved":
            notices.append({"body": t(self.activation_notice(f))})
        if effective == "active":
            if not f["membership_active"]:
                notices.append({"body": t("pro.notice.membership_paused")})
            if not SELLING_OPEN:
                notices.append({"body": t("pro.notice.selling_not_open")})
        out["notices"] = notices
        if change:
            out["change_info"] = self.info_rows(f, change=True)
        if f["teacher"]:
            out["actions"] = [a for a in out["actions"] if a["kind"] == "answer_no" and f["latest_answer"] == "yes"]
            out["change_info"] = None
        return out

    async def anchor_attempt(self, f):
        """The own attempt a presentation row binds: the valid diploma's, else the one the account
        answered at before its diploma was revoked (a No stays open then)."""
        if f["credentials"]:
            return f["credentials"][0]["assessment_attempt_id"]
        if f["latest_choice"] is not None:
            row = await repo.presentation(self.conn, f["user_id"], f["latest_choice"]["presentation_id"])
            return row["attempt_id"]
        raise ProError("not_eligible_yet")

    def no_consequence(self, status):
        return {"chosen": "pro.change.no.application", "applied": "pro.change.no.application",
                "approved": "pro.change.no.approved", "active": "pro.change.no.active",
                "rejected": "pro.change.no.rejected", "suspended": "pro.change.no.suspended",
                "not_chosen": "pro.change.no.decline"}[status]

    def state_row(self, f, status):
        yes = lambda c: self.answer_action("answer_yes", c)  # noqa: E731
        no = lambda: self.answer_action("answer_no", self.no_consequence(status))  # noqa: E731
        if status == "not_chosen" and f["suspension_persists"]:
            return "pro.status.suspended_declined.body", [yes("pro.change.yes.suspended")] if f["eligible"] else [], False
        if status in ("not_chosen", "chosen", "rejected") and not f["eligible"]:
            # No step is promised without a valid diploma; what the account has answered can still be taken back.
            return "pro.status.not_yet_eligible.body", [] if status == "not_chosen" else [no()], False
        if status == "not_chosen":
            reuse = f["latest_application"] is not None and f["latest_application"]["state"] == "approved"
            return "pro.status.not_chosen.body", [yes("pro.change.yes.reuse_approval" if reuse else "pro.change.yes.start")], True
        if status == "chosen":
            if f["terms"] is None:
                return "pro.status.chosen_terms_pending.body", [no()], False
            submit = {"kind": "submit_application",
                      "target": {"source": DIPLOMA_VIEW, "application_ref": str(f["open"]["id"]),
                                 "terms_version_ref": f["terms"]["id"], "document_sha256": f["terms"]["document_sha256"]},
                      "acceptance": {"control": "checkbox", "default_checked": False, "label": t("pro.terms.acceptance")},
                      "presentation": {"label": t("pro.action.submit"), "consequence": None}}
            view = {"kind": "view_application_terms", "target": {},
                    "presentation": {"label": t("pro.action.view_terms"), "consequence": None}}
            return "pro.status.chosen.body", [no(), view, submit], False
        if status == "applied":
            return "pro.status.applied.body", [no()], False
        if status == "approved":
            return "pro.status.approved.body", [no()], False
        if status == "active":
            return "pro.status.active.body", [no()], False
        if status == "rejected":
            return "pro.status.rejected.body", [yes("pro.change.yes.new_application"), no()], True
        return "pro.status.suspended.body", [no()], False

    # --- C4-S03b acknowledgement -------------------------------------------------------

    async def acknowledge(self, actor, write, *, writable=True, lit=True):
        actor = str(actor)
        anchor = write.anchor.model_dump(mode="json")
        content = {"operation": "presentation", "body": write.model_dump(mode="json")}
        binding = self.mac("command", content)
        await repo.lock(self.conn, [actor])
        prior = await self.replay(actor, str(write.command_id), "presentation", content)
        if prior:
            return await self.projection(actor, writable=writable, lit=lit), False
        f = await self.facts(actor)
        if not f["active"]:
            raise ProError("account_inactive")
        if f["teacher"]:
            raise ProError("teacher_excluded")
        if await repo.own_attempt(self.conn, actor, anchor["attempt_id"]) is None:
            raise ProError("not_found")
        server = self.question_anchor(f)
        if server is None:
            raise ProError("not_eligible_yet")
        if f["latest_choice"] is not None:
            raise ProError("presentation_consumed")
        if server != anchor:
            raise ProError("state_conflict")
        if f["auto_presentation"] is not None:
            # The question stands until it is answered; showing it again books nothing new.
            return await self.projection(actor, writable=writable, lit=lit, f=f), False
        if not self.question_deliverable(f, writable=writable, lit=lit):
            raise ProError("state_conflict")
        presentation_id = uuid4()
        await self.journal(actor, str(write.command_id), "presentation", binding, presentation_id)
        await repo.insert_presentation(
            self.conn, actor, anchor["attempt_id"], automatic=True, context=DIPLOMA_VIEW,
            command_id=str(write.command_id), presentation_id=presentation_id)
        return await self.projection(actor, writable=writable, lit=lit), True

    # --- C4-S03c answer -------------------------------------------------------------------

    async def answer(self, actor, write, *, writable=True, lit=True):
        actor = str(actor)
        content = {"operation": "choice", "body": write.model_dump(mode="json")}
        binding = self.mac("command", content)
        await repo.lock(self.conn, [actor])
        prior = await self.replay(actor, str(write.command_id), "choice", content)
        if prior:
            return await self.projection(actor, writable=writable, lit=lit)
        presentation = None
        if write.presentation_ref is not None:
            presentation = await repo.presentation(self.conn, actor, uid(write.presentation_ref))
            if presentation is None:
                raise ProError("not_found")
        f = await self.facts(actor)
        if not f["active"]:
            raise ProError("account_inactive")
        yes = write.answer == "yes"
        if yes and f["teacher"]:
            raise ProError("teacher_excluded")
        # A Yes needs a valid diploma; a No is always accepted from an account that has answered.
        if not f["eligible"] and (yes or f["latest_choice"] is None):
            raise ProError("not_eligible_yet")
        if f["latest_answer"] == write.answer and not (yes and f["status"] == "rejected"):
            raise ProError("state_conflict")
        if presentation is None and f["latest_choice"] is None:
            presentation = f["auto_presentation"]  # an acknowledged, unanswered question
        choice_id = uuid4()
        await self.journal(actor, str(write.command_id), "choice", binding, choice_id)
        if presentation is None:
            presentation = await repo.insert_presentation(
                self.conn, actor, await self.anchor_attempt(f), automatic=f["latest_choice"] is None, context=DIPLOMA_VIEW,
                command_id=str(write.command_id))
        await self.conn.execute(
            """insert into app.pro_choice_events(id,user_id,choice,source,presentation_id,command_id)
               values(%s,%s,%s,%s,%s,%s)""",
            (choice_id, actor, yes, DIPLOMA_VIEW, presentation["id"], str(write.command_id)))
        await self.apply_answer(f, yes, choice_id)
        return await self.projection(actor, writable=writable, lit=lit)

    async def apply_answer(self, f, yes, choice_id):
        user, status = f["user_id"], f["status"]
        if not yes:
            if status == "chosen":
                await repo.set_application_state(self.conn, f["open"]["id"], "withdrawn", withdrawn_at=await repo.now(self.conn))
            elif status == "applied":
                await repo.set_application_state(self.conn, f["submitted"]["id"], "withdrawn", withdrawn_at=await repo.now(self.conn))
                await repo.insert_status_event(self.conn, user, "not_chosen", "choice", choice_event_id=choice_id)
            elif status in ("approved", "active", "rejected", "suspended"):
                await repo.insert_status_event(self.conn, user, "not_chosen", "choice", choice_event_id=choice_id)
            return
        if status == "suspended":
            raise ProError("state_conflict")
        if status == "not_chosen" and f["suspension_persists"]:
            await repo.insert_status_event(self.conn, user, "suspended", "choice", choice_event_id=choice_id)
            return
        if status == "rejected":
            await repo.insert_status_event(self.conn, user, "not_chosen", "choice", choice_event_id=choice_id)
            await repo.insert_application(self.conn, user, choice_id, previous_rejected_id=f["latest_application"]["id"])
            return
        if status != "not_chosen":
            raise ProError("state_conflict")
        latest = f["latest_application"]
        if latest is None:
            await repo.insert_application(self.conn, user, choice_id)
        elif latest["state"] == "approved":
            await repo.insert_status_event(self.conn, user, "reviewed", "choice", choice_event_id=choice_id)
            await activation.try_activate(self.conn, user, cause="activation", other_source_ref=choice_id)
        elif latest["state"] == "withdrawn":
            await repo.set_application_state(self.conn, latest["id"], "started")
        elif latest["state"] == "rejected":
            await repo.insert_application(self.conn, user, choice_id, previous_rejected_id=latest["id"])
        else:
            raise ProError("state_conflict")

    # --- C4-S03d terms and C4-S03e submission ----------------------------------------------

    async def terms_current(self):
        terms = await repo.current_terms(self.conn)
        if terms is None:
            raise ProError("terms_unavailable")
        body = pro_terms_documents.verified_text(terms["document_sha256"])
        if body is None:
            raise ProError("terms_unavailable")
        return {"terms_version_ref": terms["id"], "document_sha256": terms["document_sha256"],
                "presentation": {"body": body}}

    async def submit(self, actor, application_ref, write, *, writable=True, lit=True):
        actor = str(actor)
        content = {"operation": "submit", "ref": str(application_ref), "body": write.model_dump(mode="json")}
        binding = self.mac("command", content)
        await repo.lock(self.conn, [actor])
        prior = await self.replay(actor, str(write.command_id), "submit", content)
        if prior:
            return await self.projection(actor, writable=writable, lit=lit)
        application_ref = uid(application_ref)
        f = await self.facts(actor)
        if not f["active"]:
            raise ProError("account_inactive")
        application = await repo.application(self.conn, application_ref, user_id=actor, for_update=True)
        if application is None:
            raise ProError("not_found")
        if f["teacher"]:
            raise ProError("teacher_excluded")
        if not f["eligible"]:
            raise ProError("not_eligible_yet")
        if f["terms"] is None:
            raise ProError("terms_unavailable")
        if write.terms_version_ref != f["terms"]["id"] or write.document_sha256 != f["terms"]["document_sha256"]:
            raise ProError("terms_version_stale")
        if not write.terms_accepted:
            raise ProError("terms_not_accepted")
        if f["status"] != "chosen" or str(f["open"]["id"]) != application_ref:
            raise ProError("state_conflict")
        presentation_id = uuid4()
        await self.journal(actor, str(write.command_id), "submit", binding, presentation_id)
        await self.conn.execute(
            "insert into app.pro_presentations(id,user_id,attempt_id,automatic,context,command_id) values(%s,%s,%s,false,%s,%s)",
            (presentation_id, actor, await self.anchor_attempt(f), DIPLOMA_VIEW, str(write.command_id)))
        if await repo.terms_acceptance(self.conn, application_ref, f["terms"]["id"]) is None:
            await repo.insert_terms_acceptance(self.conn, application_ref, actor, f["terms"]["id"], f["terms"]["document_sha256"], str(write.command_id))
        await repo.set_application_state(self.conn, application_ref, "submitted", submitted_at=await repo.now(self.conn))
        await repo.insert_status_event(self.conn, actor, "applied", "submission", application_id=application_ref)
        return await self.projection(actor, writable=writable, lit=lit)

    # --- C4-S03f / S03n command read --------------------------------------------------------

    async def command_read(self, actor, command_id, *, operator=False, writable=True, lit=True):
        actor = str(actor)
        command_id = uid(command_id)
        prior = await repo.command(self.conn, actor, command_id)
        if prior is None:
            raise ProError("command_not_found")
        out = {"command_id": command_id, "state": "recorded", "presentation": {"body": t("pro.command.recorded")}}
        if prior["operation"] in ("review", "suspend", "restore"):
            if not operator:
                raise ProError("command_not_found")
            decision = await repo.decision(self.conn, prior["result_ref"])
            out["result"] = {"kind": "decision_receipt", "receipt": await self.receipt(decision)}
            return out
        if operator or prior["operation"] not in ("presentation", "choice", "submit"):
            raise ProError("command_not_found")
        projection = await self.projection(actor, writable=writable, lit=lit)
        out["result"] = {"kind": "member_projection", "projection": projection}
        return out

    # --- reviewer surfaces (C4-S03h–o) ---------------------------------------------------------

    async def special_grant(self, reviewer_id):
        row = await repo.subject(self.conn, str(reviewer_id))
        if not row or row["deletion_state"] != "active":
            raise ProError("reviewer_not_authorized")
        if row["role"] != "admin":
            return None
        return await authority.current_grant(self.conn, str(reviewer_id))

    async def reviewer(self, reviewer_id):
        grant = await self.special_grant(reviewer_id)
        if grant is None:
            raise ProError("reviewer_not_authorized")
        return grant

    async def application_reviewer(self, reviewer_id):
        """A special grant, or someone who can hold an automatic basis: a course teacher or a
        holder of a valid diploma (DPP-C4-PRO-REVIEW-AUTHORITY-AMENDMENT-v1). Returns the grant or None."""
        grant = await self.special_grant(reviewer_id)
        if grant is None and not await repo.may_review_without_grant(self.conn, str(reviewer_id)):
            raise ProError("reviewer_not_authorized")
        return grant

    @staticmethod
    def special_basis(grant):
        return {"basis": "special_grant", "credential_id": None, "authority_event_id": grant["id"]}

    async def basis(self, reviewer_id, grant, subject_id, application_id=None):
        """The basis this reviewer holds for this applicant right now, or None. Nobody reviews themselves.
        For an application the order of its accepted terms version decides (slot 0202)."""
        if str(reviewer_id) == str(subject_id):
            return None
        row = await repo.review_basis(self.conn, reviewer_id, subject_id, grant["id"] if grant else None,
                                      application_id=application_id)
        if row is None:
            return None
        return {"basis": row["basis"], "credential_id": row["credential_id"], "authority_event_id": grant["id"] if grant else None}

    async def admit(self, reviewer_id, basis, subject_id, kind, application_id=None):
        """Durable body-free read admission; the substrate re-tests the recorded basis."""
        try:
            async with self.conn.transaction():
                await repo.insert_admission(self.conn, reviewer_id=reviewer_id, subject_id=subject_id,
                                            authority_event_id=basis["authority_event_id"], projection_kind=kind,
                                            application_id=application_id, review_basis=basis["basis"],
                                            basis_credential_id=basis["credential_id"])
        except Exception as exc:  # psycopg errors only; message is a closed constant
            primary = getattr(getattr(exc, "diag", None), "message_primary", "") or ""
            if primary == "pc_read_authority_required":
                raise ProError("reviewer_not_authorized") from None
            raise

    async def k1(self, reviewer_id, subject_id, *, detail):
        """KD1: display_name/photo_url/bio from the same projection as PPW01; nothing else."""
        from .profile_window_service import compose_window

        window = await compose_window(subject_user_id=str(subject_id), viewer_user_id=str(reviewer_id))
        if window is None:
            if detail:
                raise ProError("processing_unavailable")
            return {"display_name": None, "photo_url": None, "bio": None}
        return {"display_name": window.get("display_name"), "photo_url": window.get("photo_url"), "bio": window.get("bio")}

    def block_for(self, f, decision_kind):
        if not f["active"]:
            return "account_inactive"
        if decision_kind == "review" and f["teacher"]:
            return "teacher_role"
        return "none"

    def block_presentation(self, block):
        return None if block == "none" else {"body": t("pro.operator.block." + block)}

    async def queue_item(self, reviewer_id, grant, a):
        """One queue row, or None when an automatic reviewer holds no basis for this applicant."""
        subject = str(a["user_id"])
        row = await repo.subject(self.conn, subject)
        inactive = row is None or row["deletion_state"] != "active"
        basis = None if inactive else await self.basis(reviewer_id, grant, subject, str(a["id"]))
        if basis is None and (grant is None or (not inactive and subject != str(reviewer_id))):
            return None
        display_name = None
        if inactive:
            block = "account_inactive"
        elif basis is None:
            block = "conflict"  # a specially granted reviewer's own application
        else:
            await self.admit(reviewer_id, basis, subject, "application_summary", str(a["id"]))
            block = "teacher_role" if row["role"] == "teacher" else "none"
            display_name = (await self.k1(reviewer_id, subject, detail=False))["display_name"]
        return {"application_ref": str(a["id"]), "subject_ref": subject,
                "submitted_at": a["submitted_at"].isoformat(), "submitted_display": display(a["submitted_at"]),
                "subject_display": display_name, "decision_block": block,
                "decision_block_presentation": self.block_presentation(block)}

    async def queue(self, reviewer_id, cursor=None):
        reviewer_id = str(reviewer_id)
        grant = await self.application_reviewer(reviewer_id)
        after = self.decode_cursor(cursor, reviewer_id, "queue", 2)
        if after:
            try:
                after = (datetime.fromisoformat(after[0]), uid(after[1]))
            except (ValueError, TypeError):
                raise ProError("request_invalid") from None
        # An automatic reviewer sees only applicants they hold a basis for, so scan until the page fills.
        items, exhausted = [], False
        while len(items) < PAGE and not exhausted:
            rows = await repo.pending_submissions(self.conn, after=after, limit=PAGE)
            exhausted = len(rows) < PAGE
            for a in rows:
                after = (a["submitted_at"], a["id"])
                item = await self.queue_item(reviewer_id, grant, a)
                if item:
                    items.append(item)
                if len(items) == PAGE:
                    exhausted = False
                    break
        more = not exhausted and bool(await repo.pending_submissions(self.conn, after=after, limit=1))
        return {"presentation": {"title": t("pro.operator.queue.title"), "body": t("pro.operator.queue.pending" if items else "pro.operator.queue.empty")},
                # The label of the way in for a course teacher or diploma holder (review amendment).
                "entry_presentation": {"label": t("pro.operator.entry.label")},
                "items": items,
                "next_cursor": self.cursor(reviewer_id, "queue", (after[0].isoformat(), str(after[1]))) if more else None,
                "list_presentation": {"more_label": t("pro.action.more")} if more else None}

    async def pending_application(self, application_ref):
        application = await repo.application(self.conn, uid(application_ref))
        if application is None:
            raise ProError("not_found")
        f = await self.facts(str(application["user_id"]))
        if application["state"] != "submitted" or f["status"] != "applied":
            raise ProError("application_not_pending")
        return application, f

    def review_underlag(self, f):
        classified, _ = classify_decisions(f["decisions"])
        return {
            "status": f["status"], "suspension_persists": f["suspension_persists"],
            "applications": [{"application_ref": str(a["id"]), "state": APPLICATION_STATE[a["state"]],
                              "state_label": t("pro.operator.application." + APPLICATION_STATE[a["state"]])}
                             for a in f["applications"]],
            "decisions": [{"decision_ref": str(d["id"]), "kind": kind, "decided_at": d["decided_at"].isoformat(),
                           "decided_display": display(d["decided_at"]), "presentation": {"body": t(receipt)}}
                          for d, kind, receipt in classified],
            "family_rights": self.right_rows(f, operator=True),
            "valid_diplomas": [{"course_family_id": str(c["course_family_id"]), "family_title": c["family_title"], "exists": True}
                               for c in f["credentials"]],
        }

    def reason_options(self):
        return [{"reason_code": code, "presentation": {"label": t("pro.operator.reason.label." + code)}} for code in REASON_CODES]

    async def review_read(self, reviewer_id, application_ref):
        reviewer_id = str(reviewer_id)
        grant = await self.application_reviewer(reviewer_id)
        basis = await self.application_basis(reviewer_id, grant, application_ref)
        application, f = await self.pending_application(application_ref)
        await self.admit(reviewer_id, basis, f["user_id"], "application_detail", str(application["id"]))
        block = self.block_for(f, "review")
        actions = []
        if block == "none":
            actions.append({"kind": "approve", "presentation": {"label": t("pro.operator.action.approve")}})
            if REJECTION_AND_SUSPENSION_OPEN:
                actions.append({"kind": "reject", "presentation": {"label": t("pro.operator.action.reject")},
                                "reason_options": self.reason_options(), "reason_selector_label": t("pro.operator.reason.label")})
        acceptance = await repo.one(self.conn, "select terms_id from app.pro_terms_acceptances where application_id=%s order by accepted_at desc limit 1", (application["id"],))
        return {"application_ref": str(application["id"]), "subject_ref": f["user_id"], "state": "submitted", "status": "applied",
                "presentation": {"title": t("pro.operator.review.title"), "body": t("pro.operator.status.applied")},
                "submitted_at": application["submitted_at"].isoformat(), "submitted_display": display(application["submitted_at"]),
                "terms_version_ref": acceptance["terms_id"] if acceptance else self._missing_acceptance(),
                "review_basis": self.review_underlag(f), "k1_profile": await self.k1(reviewer_id, f["user_id"], detail=True),
                "decision_block": block, "decision_block_presentation": self.block_presentation(block),
                "revision": str(application["revision"]), "actions": actions}

    @staticmethod
    def _missing_acceptance():
        raise ProError("processing_unavailable")  # a submitted application always binds its terms version

    async def application_basis(self, reviewer_id, grant, application_ref):
        """The reviewer's basis for the applicant behind this ref. Without a special grant an
        unknown ref and a foreign applicant answer alike, so the ref reveals nothing."""
        application = await repo.application(self.conn, uid(application_ref))
        if application is None:
            raise ProError("not_found" if grant else "reviewer_not_authorized")
        subject = str(application["user_id"])
        if str(reviewer_id) == subject:
            raise ProError("review_conflict_of_interest")
        basis = await self.basis(reviewer_id, grant, subject, str(application["id"]))
        if basis is None:
            # Version 1 refuses a specially granted reviewer in the applicant's course-teacher circle.
            if grant is not None and await repo.application_review_order(self.conn, application["id"]) == "terms_v1_special_grant_only":
                raise ProError("review_conflict_of_interest")
            raise ProError("reviewer_not_authorized")
        return basis

    async def notify_decision(self, decision, outcome, reason_code=None):
        if not REJECTION_AND_SUSPENSION_OPEN:
            return
        from . import notification_service

        payload = {"decision_id": str(decision["id"]), "outcome": outcome}
        if reason_code is not None:
            payload["reason_code"] = reason_code
        await notification_service.create_notification(
            str(decision["user_id"]), "pro_decision", payload, f"pro-decision:{decision['id']}", conn=self.conn)

    async def receipt(self, decision):
        f = await self.facts(str(decision["user_id"]))
        classified, _ = classify_decisions(f["decisions"])
        receipt = next(r for d, _, r in classified if str(d["id"]) == str(decision["id"]))
        return {"decision_ref": str(decision["id"]), "subject_ref": f["user_id"], "status_after": f["status"],
                "status_after_label": t("pro.operator.status." + f["status"]),
                "decided_at": decision["decided_at"].isoformat(), "decided_display": display(decision["decided_at"]),
                "presentation": {"body": t(receipt)}}

    async def decide(self, reviewer_id, application_ref, write):
        reviewer_id = str(reviewer_id)
        grant = await self.application_reviewer(reviewer_id)
        content = {"operation": "review", "ref": str(application_ref), "body": write.model_dump(mode="json")}
        binding = self.mac("command", content)
        prior = await self.replay(reviewer_id, str(write.command_id), "review", content)
        if prior:
            return await self.receipt(await repo.decision(self.conn, prior["result_ref"])), False
        application_ref = uid(application_ref)
        await self.application_basis(reviewer_id, grant, application_ref)
        application = await repo.application(self.conn, application_ref)
        subject = str(application["user_id"])
        await repo.lock(self.conn, [subject, reviewer_id])
        basis = await self.application_basis(reviewer_id, grant, application_ref)  # re-read under the lock
        application, f = await self.pending_application(application_ref)
        if not f["active"]:
            raise ProError("account_inactive")
        if f["teacher"]:
            raise ProError("teacher_excluded")
        if write.outcome == "reject":
            if not REJECTION_AND_SUSPENSION_OPEN:
                raise ProError("decision_unavailable")
            if write.reason_code is None:
                raise ProError("reason_required")
        if int(write.expected_revision) != int(application["revision"]):
            raise ProError("revision_conflict")
        decision_id = uuid4()
        await self.journal(reviewer_id, str(write.command_id), "review", binding, decision_id)
        decision = await repo.insert_decision(
            self.conn, decision_id=decision_id, user_id=subject, application_id=application_ref, reviewer_id=reviewer_id,
            authority_event_id=basis["authority_event_id"], outcome=write.outcome, reason_code=write.reason_code if write.outcome == "reject" else None,
            expected_revision=int(write.expected_revision), command_id=str(write.command_id), conflict_checked_at=await repo.now(self.conn),
            review_basis=basis["basis"], basis_credential_id=basis["credential_id"])
        await repo.insert_conflict_sources(self.conn, decision["id"], subject)
        await repo.set_application_state(self.conn, application_ref, "approved" if write.outcome == "approve" else "rejected")
        await repo.insert_status_event(self.conn, subject, "reviewed" if write.outcome == "approve" else "rejected", "review",
                                       review_decision_id=decision["id"])
        if write.outcome == "approve":
            await activation.try_activate(self.conn, subject, cause="activation", other_source_ref=decision["id"])
        else:
            await self.notify_decision(decision, "rejected", write.reason_code)
        return await self.receipt(decision), True

    async def account_read(self, reviewer_id, subject_ref):
        reviewer_id = str(reviewer_id)
        grant = await self.reviewer(reviewer_id)
        subject = uid(subject_ref)
        if await repo.subject(self.conn, subject) is None:
            raise ProError("not_found")
        if reviewer_id == str(subject):
            raise ProError("review_conflict_of_interest")
        await self.admit(reviewer_id, self.special_basis(grant), subject, "status_summary")
        f = await self.facts(subject)
        block = self.block_for(f, "account")
        basis = self.review_underlag(f)
        actions = []
        if block == "none":
            if f["status"] in ("active", "approved") and REJECTION_AND_SUSPENSION_OPEN:
                actions.append({"kind": "suspend", "presentation": {"label": t("pro.operator.action.suspend")},
                                "reason_options": self.reason_options(), "reason_selector_label": t("pro.operator.reason.label")})
            if f["suspension_persists"]:
                actions.append({"kind": "reinstate", "presentation": {"label": t("pro.operator.action.reinstate")}})
                actions.append({"kind": "keep_suspended", "presentation": {"label": t("pro.operator.action.keep_suspended")}})
        k1 = await self.k1(reviewer_id, subject, detail=True)
        return {"subject_ref": subject, "status": f["status"], "revision": str(f["revision"]), "k1_profile": k1,
                "valid_diplomas": basis["valid_diplomas"], "suspension_persists": f["suspension_persists"],
                "suspension_label": t("pro.operator.status.suspension_persists") if f["suspension_persists"] else None,
                "presentation": {"title": t("pro.operator.account.title"), "body": t("pro.operator.status." + f["status"])},
                "subject_display": k1["display_name"], "applications": basis["applications"], "decisions": basis["decisions"],
                "family_rights": basis["family_rights"], "decision_block": block,
                "decision_block_presentation": self.block_presentation(block), "actions": actions}

    async def account_command(self, reviewer_id, subject_ref, write, operation):
        """Shared prelude for suspension and reinstatement; returns (grant, subject, facts, binding) or a replayed receipt."""
        reviewer_id = str(reviewer_id)
        grant = await self.reviewer(reviewer_id)
        content = {"operation": operation, "ref": str(subject_ref), "body": write.model_dump(mode="json")}
        binding = self.mac("command", content)
        prior = await self.replay(reviewer_id, str(write.command_id), operation, content)
        if prior:
            return None, None, None, None, await self.receipt(await repo.decision(self.conn, prior["result_ref"]))
        subject = uid(subject_ref)
        if await repo.subject(self.conn, subject) is None:
            raise ProError("not_found")
        await repo.lock(self.conn, [subject, reviewer_id])
        f = await self.facts(subject)
        if not f["active"]:
            raise ProError("account_inactive")
        if reviewer_id == str(subject):
            raise ProError("review_conflict_of_interest")
        return grant, subject, f, binding, None

    async def suspend(self, reviewer_id, subject_ref, write):
        grant, subject, f, binding, replayed = await self.account_command(reviewer_id, subject_ref, write, "suspend")
        if replayed:
            return replayed, False
        if not REJECTION_AND_SUSPENSION_OPEN:
            raise ProError("decision_unavailable")
        if write.reason_code is None:
            raise ProError("reason_required")
        if int(write.expected_revision) != f["revision"]:
            raise ProError("revision_conflict")
        if f["status"] not in ("active", "approved") or f["suspension_persists"]:
            raise ProError("state_conflict")
        decision_id = uuid4()
        await self.journal(str(reviewer_id), str(write.command_id), "suspend", binding, decision_id)
        decision = await repo.insert_decision(
            self.conn, decision_id=decision_id, user_id=subject, application_id=None, reviewer_id=str(reviewer_id),
            authority_event_id=grant["id"], outcome="suspend", reason_code=write.reason_code, expected_revision=f["revision"],
            command_id=str(write.command_id), conflict_checked_at=await repo.now(self.conn))
        await repo.insert_conflict_sources(self.conn, decision["id"], subject)
        await repo.insert_status_event(self.conn, subject, "suspended", "review", review_decision_id=decision["id"],
                                       reason_code=write.reason_code)
        await self.notify_decision(decision, "suspended", write.reason_code)
        return await self.receipt(decision), True

    async def reinstate(self, reviewer_id, subject_ref, write):
        grant, subject, f, binding, replayed = await self.account_command(reviewer_id, subject_ref, write, "restore")
        if replayed:
            return replayed, False
        if int(write.expected_revision) != f["revision"]:
            raise ProError("revision_conflict")
        if not f["suspension_persists"]:
            raise ProError("state_conflict")
        keep = write.outcome == "keep_suspended"
        decision_id = uuid4()
        await self.journal(str(reviewer_id), str(write.command_id), "restore", binding, decision_id)
        decision = await repo.insert_decision(
            self.conn, decision_id=decision_id, user_id=subject, application_id=None, reviewer_id=str(reviewer_id),
            authority_event_id=grant["id"], outcome="suspend" if keep else "restore",
            reason_code=f["suspension"]["reason_code"] if keep else None, expected_revision=f["revision"],
            command_id=str(write.command_id), conflict_checked_at=await repo.now(self.conn))
        await repo.insert_conflict_sources(self.conn, decision["id"], subject)
        if not keep and f["stored"] == "suspended":
            to = "reviewed"
            if f["credentials"]:
                if not f["teacher"]:
                    to = "active"
                else:
                    suspended_event = next((e for e in reversed(await repo.status_events(self.conn, subject))
                                            if e["to_status"] == "suspended"), None)
                    continuous = suspended_event is not None and suspended_event["from_status"] == "active" and any(
                        c["issued_at"] <= suspended_event["occurred_at"] for c in f["credentials"])
                    to = "active" if continuous else "reviewed"
            event = await repo.insert_status_event(self.conn, subject, to, "review", review_decision_id=decision["id"])
            if to == "active":
                await activation.save_rights(self.conn, subject, event["id"])
        if not keep:
            await self.notify_decision(decision, "restored")
        return await self.receipt(decision), True

    async def accounts(self, reviewer_id, *, status=None, query=None, cursor=None):
        reviewer_id = str(reviewer_id)
        grant = await self.reviewer(reviewer_id)
        if status is not None and status not in ("active", "approved", "suspended"):
            raise ProError("request_invalid")
        normalized = unicodedata.normalize("NFC", (query or "").strip()).casefold()
        stored = {"active": ["active"], "approved": ["reviewed"], "suspended": ["suspended", "not_chosen"]}
        wanted = stored[status] if status else ["active", "reviewed", "suspended", "not_chosen"]
        after = self.decode_cursor(cursor, reviewer_id, "accounts:" + (status or "") + ":" + normalized, 2)
        rows = []
        for row in await repo.accounts_with_status(self.conn, wanted):
            subject = str(row["user_id"])
            f = await self.facts(subject)
            if row["status"] == "not_chosen" and not f["suspension_persists"]:
                continue
            if status == "suspended" and not (f["status"] == "suspended" or f["suspension_persists"]):
                continue
            name = None
            if subject != reviewer_id:
                await self.admit(reviewer_id, self.special_basis(grant), subject, "status_summary")
                name = (await self.k1(reviewer_id, subject, detail=False))["display_name"]
            key = unicodedata.normalize("NFC", name).casefold() if name else None
            if normalized and (key is None or normalized not in key):
                continue
            rows.append((key, subject, name, f))
        rows.sort(key=lambda r: (r[0] is None, r[0] or "", r[1]))
        if after:
            rows = [r for r in rows if ((r[0] is None, r[0] or "", r[1]) > (after[0] == "", after[0], after[1]))]
        page = rows[:PAGE]
        more = len(rows) > PAGE
        items = [{"subject_ref": subject, "status": f["status"], "status_label": t("pro.operator.status." + f["status"]),
                  "suspension_persists": f["suspension_persists"],
                  "suspension_label": t("pro.operator.status.suspension_persists") if f["suspension_persists"] else None,
                  "subject_display": name} for _, subject, name, f in page]
        last = page[-1] if more else None
        return {"presentation": {"title": t("pro.operator.accounts.title"), "body": t("pro.operator.accounts.pending" if items else "pro.operator.accounts.empty")},
                "items": items,
                "next_cursor": self.cursor(reviewer_id, "accounts:" + (status or "") + ":" + normalized, (last[0] or "", last[1])) if more else None,
                "list_presentation": {"more_label": t("pro.action.more")} if more else None}
