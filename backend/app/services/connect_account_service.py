
import base64
import hmac
import json
import unicodedata
from datetime import datetime, timezone
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from psycopg import errors

from ..repositories import connect as repo
from ..repositories import pro as pro_repo
from . import connect_command_binding as binding_keys
from . import connect_authority_service as authority
from . import connect_dormancy_service as dormancy
from . import connect_provider_adapter as adapter
from . import pro_service
from . import swedish_time
from . import text_catalog_service as texts

TEACHER_GROUPS_LIT = False    # TS02 preparation remains dark until its release
MEMBER_GROUPS_LIT = False     # S03a–e, S03m, S03n; P13A
ACCOUNT_WEBHOOK_LIT = False   # S03w; P13A
OPERATOR_GROUPS_LIT = False   # S03f, S03g, S03h, S03l; P13A
DECISION_GROUPS_LIT = False   # S03i, S03j; a later act with their own gates
# DPP-PRO-ORDER-AMENDMENT-v1 rule 5. Nothing closes an account at Stripe by a verified means, so
# live mode creates none until a release names the record of Stripe's written clearance here, and
# never before the registration with Skatteverket applies.
LIVE_ACCOUNT_CLEARANCE_REF = None
LIVE_ACCOUNTS_NOT_BEFORE = datetime(2027, 1, 1, tzinfo=ZoneInfo("Europe/Stockholm"))
MIN_REFRESH_INTERVAL_SECONDS = 30
PAGE = 50
_STATUS = {
    "request_invalid": 422, "not_found": 404, "command_conflict": 409, "command_not_found": 404,
    "revision_conflict": 409, "processing_unavailable": 503, "not_offered": 409,
    "teacher_excluded": 409, "stopped": 409, "account_missing": 409, "provider_unavailable": 503,
    "link_already_issued": 409, "state_conflict": 409, "account_inactive": 409,
    "decision_not_authorized": 403, "decision_unavailable": 409,
}
CONTEXTS = ("final_exam_result", "requirements_view", "diploma_view", "teacher_settings")
CONTEXT_TO_LINK = {"final_exam_result": "result", "requirements_view": "requirements", "diploma_view": "diploma_view", "teacher_settings": "teacher_settings"}
STEP_STATUSES = ("creating", "creation_escalated", "onboarding_required", "action_required", "restricted",
                 "verification_pending", "ready", "unknown", "application_rejected", "not_in_use", "stopped",
                 "teacher", "closed", "not_started")
CAUSE_LABEL = {"review": "review_close", "account_closure": "account_deleted", "member_request": "learner_request", "probe": "probe"}


class ConnectError(Exception):
    def __init__(self, suffix):
        self.code = "connect_" + suffix
        self.status_code = _STATUS[suffix]
        super().__init__(self.code)


def uid(value):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ConnectError("not_found") from None


def display(instant):
    return f"{swedish_time.format_swedish_date_with_year(instant)} {swedish_time.format_swedish_clock(instant)}"


def day_display(instant):
    return swedish_time.format_swedish_date_with_year(instant)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()


def finished(body_id, *, title_id=None, fields=None):
    out = {}
    pending = {}
    for field_name, text_id in (("title", title_id), ("body", body_id), *(fields or ())):
        if text_id is None:
            if field_name == "title":
                continue
            out[field_name] = None
            continue
        value = texts.connect_text(text_id)
        out[field_name] = value
        if value is None:
            pending[field_name] = text_id
    if pending:
        out["pending_text_ids"] = pending
    return out


def member_lit():
    return MEMBER_GROUPS_LIT


def accounts_cleared(mode, at):
    """Test mode is always cleared; live mode waits for Stripe's written clearance and its date."""
    return mode != "live" or (LIVE_ACCOUNT_CLEARANCE_REF is not None and at >= LIVE_ACCOUNTS_NOT_BEFORE)


class ConnectService:
    def __init__(self, conn, *, signing_key=None):
        self.conn = conn
        if signing_key is None:
            from ..config import settings

            signing_key = settings.jwt_secret
        try:
            self._key = binding_keys.derive_key(signing_key)
        except binding_keys.BindingUnavailable:
            raise ConnectError("processing_unavailable") from None
        self._key_id = binding_keys.key_id(self._key)

    # --- shared ------------------------------------------------------------------

    def mac(self, domain, value):
        return binding_keys.bind(self._key, domain, value)

    async def replay(self, actor, command_id, operation, content):
        prior = await repo.command(self.conn, actor, command_id)
        if not prior:
            return None
        if prior["operation"] != operation or not binding_keys.matches(
                prior["hmac_key_id"], prior["request_hmac"], self._key, "command", content):
            raise ConnectError("command_conflict")
        return prior

    async def journal(self, actor, command_id, operation, binding, result_ref):
        try:
            async with self.conn.transaction():
                await repo.record_command(self.conn, command_id, actor, operation, binding, self._key_id, result_ref)
        except errors.UniqueViolation:
            raise ConnectError("command_conflict") from None

    def cursor(self, actor, selection, after):
        body = base64.urlsafe_b64encode(_json({"a": str(actor), "s": selection, "o": list(map(str, after))})).decode().rstrip("=")
        return body + "." + base64.urlsafe_b64encode(self.mac("cursor", body)).decode().rstrip("=")

    def decode_cursor(self, value, actor, selection, width):
        if value is None:
            return None
        try:
            if len(value) > 4096:
                raise ValueError()
            body, sig = value.split(".")
            if not hmac.compare_digest(sig, base64.urlsafe_b64encode(self.mac("cursor", body)).decode().rstrip("=")):
                raise ValueError()
            obj = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
            if obj["a"] != str(actor) or obj["s"] != selection or len(obj["o"]) != width:
                raise ValueError()
            return obj["o"]
        except (ValueError, TypeError, KeyError, UnicodeError):
            raise ConnectError("request_invalid") from None

    # --- facts -------------------------------------------------------------------

    async def facts(self, user_id):
        user_id = str(user_id)
        f = {"user_id": user_id}
        f["subject"] = await repo.subject(self.conn, user_id)
        if not f["subject"]:
            raise ConnectError("not_found")
        f["active"] = f["subject"]["deletion_state"] == "active"
        f["teacher"] = f["subject"]["role"] == "teacher"
        f["teacher_seller"] = TEACHER_GROUPS_LIT and f["teacher"]
        f["mode"] = adapter.server_mode()
        f["cleared"] = accounts_cleared(f["mode"], datetime.now(timezone.utc))
        choice = await pro_repo.latest_choice(self.conn, user_id)
        f["latest_choice"] = choice
        f["latest_answer"] = None if choice is None else ("yes" if choice["choice"] else "no")
        stored = await pro_repo.stored_status(self.conn, user_id)
        decisions = await pro_repo.decisions(self.conn, user_id)
        f["suspension_persists"] = stored == "suspended" or pro_service.persisting_suspension(decisions) is not None
        latest_application = await pro_repo.latest_application(self.conn, user_id)
        f["application_rejected"] = (f["latest_answer"] == "yes" and latest_application is not None
                                     and latest_application["state"] == "rejected")
        f["pro_seller"] = (stored == "active" and f["latest_answer"] == "yes" and f["active"] and not f["teacher"]
                           and not f["suspension_persists"] and bool(await pro_repo.active_credentials(self.conn, user_id)))
        rows = await repo.bindings(self.conn, user_id, f["mode"])
        f["bindings"] = rows
        f["open_binding"] = next((b for b in rows if b["closed_at"] is None), None)
        ja = [b for b in rows if b["origin"] in ("ja_fact", "teacher_request")]
        f["latest_ja_binding"] = ja[-1] if ja else None
        f["open_ja_binding"] = f["open_binding"] if f["open_binding"] and f["open_binding"]["origin"] in ("ja_fact", "teacher_request") else None
        f["probe_binding_open"] = f["open_binding"] is not None and f["open_binding"]["origin"] == "probe"
        f["creation"] = await repo.unresolved_creation(self.conn, user_id, f["mode"])
        f["observation"] = await repo.current_observation(self.conn, f["open_ja_binding"]["id"]) if f["open_ja_binding"] else None
        f["case"], f["causes"], f["member_request"], f["request_decision"] = None, [], None, None
        if f["open_ja_binding"]:
            f["case"] = await repo.open_case(self.conn, f["open_ja_binding"]["id"])
            if f["case"]:
                f["causes"] = await repo.causes(self.conn, f["case"]["id"])
                f["member_request"] = next((c for c in f["causes"] if c["cause"] == "member_request" and c["withdrawn_at"] is None), None)
                if f["member_request"]:
                    for d in await repo.decisions(self.conn, f["open_ja_binding"]["id"]):
                        if d["kind"] == "close" and d["execution_outcome"] == "not_executed" and str(d["case_id"]) == str(f["case"]["id"]):
                            cause_ids = {str(c["id"]) for c in await repo.decision_causes(self.conn, d["id"])}
                            if str(f["member_request"]["id"]) in cause_ids:
                                f["request_decision"] = d
        return f


    @staticmethod
    def deliverable(f):
        asked = f["creation"] is not None and f["creation"]["origin"] == "ja_fact" and f["latest_answer"] == "yes"
        return f.get("teacher_seller", False) or f["pro_seller"] or asked or f["latest_ja_binding"] is not None

    @staticmethod
    def may_request(f, context):
        """Who may start an account, and where: a teacher in the settings, a Pro member at the diploma."""
        if not f["cleared"] or not f["active"] or f["suspension_persists"]:
            return False
        if context == "teacher_settings":
            return f.get("teacher_seller", False)
        return context == "diploma_view" and f["pro_seller"]

    def shown(self, f, context):
        """Nobody is told of a step Aveli has not opened for them: an unstarted account only where it can be started."""
        return self.deliverable(f) and (self.status(f) != "not_started" or self.may_request(f, context))

    @staticmethod
    def status(f):
        """§5.1 order: closed, not_in_use, stopped, teacher, application_rejected, creation, readiness."""
        latest = f["latest_ja_binding"]
        if latest is not None and latest["closed_at"] is not None and f["open_ja_binding"] is None:
            if (not f.get("teacher_seller") and f["latest_answer"] == "no") or f["creation"] is None:
                return "closed"
        if not f.get("teacher_seller") and f["latest_answer"] == "no" and f["open_ja_binding"] is not None:
            return "not_in_use"
        if f["suspension_persists"]:
            return "stopped"
        if f["teacher"] and not f.get("teacher_seller"):
            return "teacher"
        if f["application_rejected"] and not f.get("teacher_seller"):
            return "application_rejected"
        if f["open_ja_binding"] is None:
            creation = f["creation"]
            if creation is not None and creation["state"] in ("escalated", "awaiting_probe_closure"):
                return "creation_escalated"
            if creation is None:
                return "not_started"
            return "creating"
        observation = f["observation"]
        if observation is None:
            return "unknown"
        return adapter.step_class(dict(observation))

    def action(self, kind, context, context_ref, *, label_id, confirmation_id=None):
        presentation = finished(None, fields=[("label", label_id)] + ([("confirmation", confirmation_id)] if confirmation_id else []))
        target = {} if kind == "refresh_status" else {"context": context, "context_ref": str(context_ref)}
        return {"kind": kind, "target": target, "presentation": presentation}

    def projection(self, f, context, context_ref, *, writable=True):
        status = self.status(f)
        body_id = "connect.status." + status + ".body"
        request_persists = f["member_request"] is not None
        if status in ("onboarding_required", "action_required"):
            if not writable:
                body_id = "connect.status.read_only.body"
            elif request_persists:
                body_id = "connect.status.closure_requested.body"
        out = {"status": status, "presentation": finished(body_id, title_id="connect.step.title"),
               "observed": None, "notices": [], "actions": []}
        observation = f["observation"] if f["open_ja_binding"] else None
        if observation is not None:
            out["observed"] = {"label": texts.connect_text("connect.step.observed_label"),
                               "value_display": display(observation["observed_at"])}
        if request_persists:
            notice_id = "connect.notice.closure_decided" if f["request_decision"] else "connect.notice.closure_requested"
            out["notices"].append(finished(notice_id))
        if not writable or not f["active"]:
            return out
        if status in ("not_started", "closed") and self.may_request(f, context):
            out["actions"].append(self.action("prepare_teacher_account", context, context_ref, label_id="connect.action.prepare_teacher_account", confirmation_id="connect.confirm.prepare_teacher_account"))
        if status in ("creating", "verification_pending", "unknown"):
            out["actions"].append(self.action("refresh_status", context, context_ref, label_id="connect.action.refresh"))
        if status in ("onboarding_required", "action_required") and not request_persists:
            out["actions"].append(self.action("open_onboarding", context, context_ref, label_id="connect.action.open_onboarding"))
        if f["open_ja_binding"] is not None and f["active"]:
            if request_persists:
                out["actions"].append(self.action("withdraw_closure_request", context, context_ref,
                                                  label_id="connect.action.withdraw_closure_request"))
            else:
                out["actions"].append(self.action("request_closure", context, context_ref,
                                                  label_id="connect.action.request_closure",
                                                  confirmation_id="connect.confirm.request_closure"))
        return out

    def error_projection(self, f):
        status = "unknown"
        if f is not None:
            try:
                candidate = self.status(f)
            except Exception:
                candidate = "unknown"
            if candidate in ("closed", "not_in_use", "stopped", "teacher"):
                status = candidate
        return {"status": status, "presentation": finished("connect.status." + status + ".body", title_id="connect.step.title"),
                "observed": None, "notices": [], "actions": []}

    async def step(self, user_id, context, context_ref, *, writable=True, lit=None):
        """C5A-S03a: the account step or None; never calls Stripe."""
        if not (member_lit() if lit is None else lit):
            return None
        f = await self.facts(user_id)
        if not self.shown(f, context):
            return None
        return self.projection(f, context, context_ref, writable=writable)

    async def step_for_pro(self, user_id, context, context_ref, *, writable=True):
        if not member_lit():
            return None
        f = None
        try:
            f = await self.facts(user_id)
            if not self.shown(f, context):
                return None
            return self.projection(f, context, context_ref, writable=writable)
        except ConnectError:
            raise
        except Exception:
            return self.error_projection(f)

    async def context_ref_known(self, user_id, context, context_ref):
        if context == "teacher_settings":
            subject = await repo.subject(self.conn, user_id)
            return bool(TEACHER_GROUPS_LIT and str(user_id) == uid(context_ref) and subject and subject["role"] == "teacher" and subject["deletion_state"] == "active")
        if context == "final_exam_result":
            return await pro_repo.own_attempt(self.conn, user_id, uid(context_ref)) is not None
        return await pro_repo.family_exists(self.conn, uid(context_ref))

    async def prepare_account(self, actor, write, *, writable=True):
        """The seller's own request, the only act that starts an account; it reuses the creation
        and recovery journal. A Pro member's account keeps the origin ``ja_fact``."""
        teacher = write.context == "teacher_settings"
        if not writable or not (TEACHER_GROUPS_LIT if teacher else member_lit()):
            raise ConnectError("not_offered")
        await repo.lock(self.conn, [actor])
        if not await self.context_ref_known(actor, write.context, str(write.context_ref)):
            raise ConnectError("not_found")
        content = {"operation": "create", "body": write.model_dump(mode="json")}
        prior = await self.replay(actor, str(write.command_id), "create", content)
        f = await self.facts(actor)
        if f["suspension_persists"]:
            raise ConnectError("stopped")
        if prior:
            return self.projection(f, write.context, str(write.context_ref), writable=writable), False
        if not self.may_request(f, write.context):
            raise ConnectError("not_offered")
        target = f["open_ja_binding"] or f["creation"]
        created = target is None
        if created:
            target = await repo.insert_creation(
                self.conn, actor, origin="teacher_request" if teacher else "ja_fact", mode=f["mode"],
                configuration_version=adapter.CONFIGURATION_VERSION,
                state="awaiting_probe_closure" if f["probe_binding_open"] else "pending",
                yes_event_id=None if teacher else f["latest_choice"]["id"])
        await self.journal(actor, str(write.command_id), "create", self.mac("command", content), target["id"])
        f = await self.facts(actor)
        return self.projection(f, write.context, str(write.context_ref), writable=writable), created

    # --- S03b onboarding link -------------------------------------------------------------

    def link_refusal(self, f, *, writable):
        if not self.deliverable(f) or not writable:
            return "not_offered"
        status = self.status(f)
        if status in ("closed", "not_in_use", "application_rejected"):
            return "not_offered"
        if status == "stopped":
            return "stopped"
        if status == "teacher":
            return "teacher_excluded"
        if status in ("creating", "creation_escalated", "not_started"):
            return "account_missing"
        if status not in ("onboarding_required", "action_required") or f["member_request"] is not None:
            return "not_offered"
        if not f["active"]:
            return "not_offered"
        return None

    async def link_admission(self, actor, write, *, writable=True):
        """Phase A under the subject lock: replay and admission; returns the binding."""
        content = {"operation": "link", "body": write.model_dump(mode="json")}
        await repo.lock(self.conn, [actor])
        prior = await self.replay(actor, str(write.command_id), "link", content)
        if prior:
            raise ConnectError("link_already_issued")
        if not await self.context_ref_known(actor, write.context, str(write.context_ref)):
            raise ConnectError("not_found")
        f = await self.facts(actor)
        refusal = self.link_refusal(f, writable=writable)
        if refusal:
            raise ConnectError(refusal)
        return f["open_ja_binding"]

    async def link_issue(self, actor, write, binding, url):
        """Phase B after Stripe handed over the link: journal without the address (C5A-A03)."""
        content = {"operation": "link", "body": write.model_dump(mode="json")}
        mac = self.mac("command", content)
        await repo.lock(self.conn, [actor])
        prior = await self.replay(actor, str(write.command_id), "link", content)
        if prior:
            raise ConnectError("link_already_issued")
        await self.journal(actor, str(write.command_id), "link", mac, binding["id"])
        await repo.insert_link_command(self.conn, str(write.command_id), actor, binding["id"], CONTEXT_TO_LINK[write.context])
        return {"url": url, "presentation": finished("connect.link.issued")}

    # --- S03c status refresh -----------------------------------------------------------------

    def refresh_due(self, f, now):
        observation = f["observation"]
        if observation is None:
            return True
        return (now - observation["observed_at"]).total_seconds() >= MIN_REFRESH_INTERVAL_SECONDS

    async def refresh_admission(self, actor, write, *, writable=True):
        content = {"operation": "refresh", "body": write.model_dump(mode="json")}
        await repo.lock(self.conn, [actor])
        prior = await self.replay(actor, str(write.command_id), "refresh", content)
        if not await self.context_ref_known(actor, write.context, str(write.context_ref)):
            raise ConnectError("not_found")
        f = await self.facts(actor)
        if prior:
            return self.projection(f, write.context, str(write.context_ref), writable=writable), None, True
        if not self.deliverable(f):
            raise ConnectError("not_offered")
        binding = f["open_ja_binding"]
        if binding is None:
            return None, None, False
        now = await repo.now(self.conn)
        latest_link = await repo.latest_link_command(self.conn, actor)
        first_after_link = (latest_link is not None and (f["observation"] is None
                            or latest_link["issued_at"] > f["observation"]["read_started_at"]))
        if first_after_link or self.refresh_due(f, now):
            return None, binding, False
        return None, None, False

    async def refresh_record(self, actor, write, binding, read, *, writable=True):
        content = {"operation": "refresh", "body": write.model_dump(mode="json")}
        mac = self.mac("command", content)
        await repo.lock(self.conn, [actor])
        prior = await self.replay(actor, str(write.command_id), "refresh", content)
        if prior:
            f = await self.facts(actor)
            return self.projection(f, write.context, str(write.context_ref), writable=writable)
        result_ref = uuid4()
        if binding is not None and read is not None:
            observation = await record_observation(self.conn, binding, read, source="member_refresh")
            if observation is not None:
                result_ref = observation["id"]
        await self.journal(actor, str(write.command_id), "refresh", mac, result_ref)
        f = await self.facts(actor)
        return self.projection(f, write.context, str(write.context_ref), writable=writable)


    async def closure_request(self, actor, write, *, writable=True):
        content = {"operation": "closure_request", "body": write.model_dump(mode="json")}
        mac = self.mac("command", content)
        await repo.lock(self.conn, [actor])
        prior = await self.replay(actor, str(write.command_id), "closure_request", content)
        if not await self.context_ref_known(actor, write.context, str(write.context_ref)):
            raise ConnectError("not_found")
        f = await self.facts(actor)
        if prior:
            return self.projection(f, write.context, str(write.context_ref), writable=writable)
        if not writable or f["open_ja_binding"] is None or not f["active"] or f["member_request"] is not None:
            raise ConnectError("not_offered")
        await self.journal(actor, str(write.command_id), "closure_request", mac, uuid4())
        await open_or_complement_case(self.conn, f["open_ja_binding"]["id"], cause="member_request",
                                      source_ref=str(write.command_id), command_id=str(write.command_id))
        f = await self.facts(actor)
        return self.projection(f, write.context, str(write.context_ref), writable=writable)

    async def closure_withdrawal(self, actor, write, *, writable=True):
        content = {"operation": "closure_withdraw", "body": write.model_dump(mode="json")}
        mac = self.mac("command", content)
        await repo.lock(self.conn, [actor])
        prior = await self.replay(actor, str(write.command_id), "closure_withdraw", content)
        if not await self.context_ref_known(actor, write.context, str(write.context_ref)):
            raise ConnectError("not_found")
        f = await self.facts(actor)
        if prior:
            return self.projection(f, write.context, str(write.context_ref), writable=writable)
        if not writable or f["member_request"] is None or not f["active"]:
            raise ConnectError("not_offered")
        await self.journal(actor, str(write.command_id), "closure_withdraw", mac, f["member_request"]["id"])
        await lapse_member_request(self.conn, f["case"], f["member_request"], withdrawal_command_id=str(write.command_id))
        f = await self.facts(actor)
        return self.projection(f, write.context, str(write.context_ref), writable=writable)

    # --- S03d command read --------------------------------------------------------------------

    async def command_read(self, actor, command_id, *, writable=True):
        actor = str(actor)
        command_id = uid(command_id)
        prior = await repo.command(self.conn, actor, command_id)
        if prior is None or prior["operation"] not in ("create", "link", "refresh", "closure_request", "closure_withdraw"):
            raise ConnectError("command_not_found")
        out = {"command_id": command_id, "state": "recorded", "presentation": finished("connect.command.recorded")}
        if prior["operation"] == "link":
            out["result"] = {"kind": "link_issued"}
            return out
        f = await self.facts(actor)
        context, context_ref = await self.known_context(actor)
        step = self.projection(f, context, context_ref, writable=writable) if self.deliverable(f) else self.error_projection(f)
        out["result"] = {"kind": "account_step", "step": step}
        return out

    async def known_context(self, actor):
        """The subject's own place, for the action targets of a command read: a teacher's settings, else the own diploma."""
        subject = await repo.subject(self.conn, actor)
        if TEACHER_GROUPS_LIT and subject and subject["role"] == "teacher":
            return "teacher_settings", str(actor)
        earned = await pro_repo.active_credentials(self.conn, actor) or await pro_repo.passed_attempts(self.conn, actor)
        return "diploma_view", str(earned[0]["course_family_id"] if earned else UUID(int=0))

    # --- operator surfaces (C5A-S03f–l) -----------------------------------------------------------

    async def operator(self, operator_id, *, read_only=False):
        operator_id = str(operator_id)
        row = await repo.subject(self.conn, operator_id)
        if not row or row["deletion_state"] != "active":
            raise ConnectError("decision_not_authorized")
        grant = await authority.current_grant(self.conn, operator_id)
        if grant is None and not (read_only and row["role"] == "admin"):
            raise ConnectError("decision_not_authorized")
        return grant

    async def admit(self, operator_id, grant, binding_id, kind):
        try:
            async with self.conn.transaction():
                await repo.insert_admission(self.conn, operator_id=operator_id, binding_id=binding_id,
                                            authority_event_id=grant["id"] if grant else None, projection_kind=kind)
        except Exception as exc:
            primary = getattr(getattr(exc, "diag", None), "message_primary", "") or ""
            if primary == "pc_read_authority_required":
                raise ConnectError("decision_not_authorized") from None
            raise

    async def operator_facts(self, user_id):
        f = await self.facts(user_id)
        f["latest_binding"] = f["bindings"][-1] if f["bindings"] else None
        f["live_creation"] = await repo.latest_live_creation(self.conn, f["user_id"], f["mode"])
        f["latest_observation"] = (await repo.current_observation(self.conn, f["latest_binding"]["id"])
                                   if f["latest_binding"] else None)
        f["operator_case"], f["operator_causes"] = None, []
        if f["open_binding"] is not None:
            f["operator_case"] = await repo.open_case(self.conn, f["open_binding"]["id"])
            if f["operator_case"]:
                f["operator_causes"] = [c for c in await repo.causes(self.conn, f["operator_case"]["id"]) if c["withdrawn_at"] is None]
        f["q19"] = None
        if f["open_ja_binding"] is not None:
            try:
                f["q19"] = await dormancy.state(self.conn, f["open_ja_binding"], latest_answer=f["latest_answer"],
                                                suspension_persists=f["suspension_persists"])
            except dormancy.ActivitySourceUnreadable:
                f["q19"] = None
        f["in_force_decisions"] = []
        if f["operator_case"]:
            for d in await repo.decisions(self.conn, f["open_binding"]["id"]):
                if str(d["case_id"]) == str(f["operator_case"]["id"]) and d["execution_outcome"] == "not_executed":
                    cause_ids = {str(c["id"]) for c in await repo.decision_causes(self.conn, d["id"])}
                    if any(str(c["id"]) in cause_ids for c in f["operator_causes"]):
                        f["in_force_decisions"].append(d)
        return f

    @staticmethod
    def operator_status(f):
        latest = f["latest_binding"]
        creation = f["live_creation"]
        if latest is not None and latest["closed_at"] is not None and (creation is None or creation["state"] in ("completed", "cancelled")
                                                                          or creation["reserved_at"] <= latest["closed_at"]):
            return "closed"
        if f["open_binding"] is None:
            if creation is not None and creation["state"] == "escalated":
                return "creation_escalated"
            if creation is not None and creation["state"] in ("pending", "awaiting_probe_closure"):
                return "creating"
            return "creation_escalated" if creation is not None and creation["state"] == "escalated" else "unknown"
        observation = f["latest_observation"]
        return adapter.step_class(dict(observation)) if observation is not None else "unknown"

    async def revision(self, user_id):
        row = await repo.one(
            self.conn,
            """select (select count(*) from app.connect_creations where user_id=%(u)s)
                    + (select count(*) from app.connect_creation_attempts a join app.connect_creations c on c.id=a.creation_id where c.user_id=%(u)s)
                    + (select count(*) from app.connect_account_bindings where user_id=%(u)s)
                    + (select count(*) from app.connect_reviews r join app.connect_account_bindings b on b.id=r.binding_id where b.user_id=%(u)s)
                    + (select count(*) from app.connect_account_decisions d join app.connect_account_bindings b on b.id=d.binding_id where b.user_id=%(u)s)
                    + (select count(*) from app.connect_closure_causes c join app.connect_closure_cases k on k.id=c.case_id join app.connect_account_bindings b on b.id=k.binding_id where b.user_id=%(u)s)
                    + (select count(*) from app.connect_closure_cases k join app.connect_account_bindings b on b.id=k.binding_id where b.user_id=%(u)s and k.closed_at is not null)
                    + (select count(*) from app.connect_closure_causes c join app.connect_closure_cases k on k.id=c.case_id join app.connect_account_bindings b on b.id=k.binding_id where b.user_id=%(u)s and c.withdrawn_at is not null)
                    + 1 as revision""",
            {"u": user_id},
        )
        return str(int(row["revision"]))

    async def subject_display(self, user_id, active):
        if not active:
            return texts.connect_text("connect.operator.subject.deleted")
        return await repo.display_name(self.conn, user_id)

    def t(self, text_id):
        value = texts.connect_text(text_id)
        if value is None:
            raise ConnectError("processing_unavailable")
        return value

    async def list(self, operator_id, *, queue=None, name=None, cursor=None):
        operator_id = str(operator_id)
        grant = await self.operator(operator_id, read_only=True)
        if (queue is None) == (name is None):
            raise ConnectError("request_invalid")
        if queue is not None and queue not in ("escalated", "review_due", "closure_pending"):
            raise ConnectError("request_invalid")
        normalized = unicodedata.normalize("NFC", (name or "").strip()).casefold()
        selection = "queue:" + queue if queue else "name:" + normalized
        after = self.decode_cursor(cursor, operator_id, selection, 2)
        rows = []
        bindings = {}
        for subject in await repo.subjects_in_operator_scope(self.conn):
            user_id = str(subject["user_id"])
            f = await self.operator_facts(user_id)
            dormant = None
            if queue == "escalated":
                if not (f["live_creation"] is not None and f["live_creation"]["state"] == "escalated"):
                    continue
            elif queue == "review_due":
                if not (f["q19"] is not None and f["q19"]["review_due"]):
                    continue
                dormant = bool(f["q19"]["dormant"])
            elif queue == "closure_pending":
                if f["operator_case"] is None or (f["operator_case"]["closed_at"] is not None):
                    continue
            display_name = await self.subject_display(user_id, f["active"])
            key = unicodedata.normalize("NFC", display_name).casefold() if display_name else ""
            if name is not None and (normalized not in key or not f["active"]):
                continue
            if f["latest_binding"] is not None:
                bindings[user_id] = f["latest_binding"]["id"]
            status = self.operator_status(f)
            rows.append((key, user_id, display_name, status, dormant))
        rows.sort(key=lambda r: (r[0], r[1]))
        if after:
            rows = [r for r in rows if (r[0], r[1]) > (after[0], after[1])]
        page = rows[:PAGE]
        more = len(rows) > PAGE
        items = [{"subject_ref": user_id, "subject_display": display_name or "",
                  "status": status, "status_label": self.t("connect.operator.status." + status),
                  "dormant": dormant,
                  "dormancy_label": None if dormant is None else self.t("connect.operator.dormancy." + ("dormant" if dormant else "active"))}
                 for _, user_id, display_name, status, dormant in page]
        # Recheck after taking all page locks in stable order, including the empty queue.
        await repo.lock(self.conn, [operator_id, *(item["subject_ref"] for item in items)])
        grant = await self.operator(operator_id, read_only=True)
        for item in items:
            binding_id = bindings.get(item["subject_ref"])
            if binding_id is not None:
                await self.admit(operator_id, grant, binding_id, "binding_summary")
        last = page[-1] if more else None
        return {"presentation": {"title": self.t("connect.operator.list.title"),
                                 "body": self.t("connect.operator.list.pending" if items else "connect.operator.list.empty")},
                "selection_label": self.t("connect.operator.queue." + queue) if queue else self.t("connect.operator.lookup.label"),
                "items": items,
                "next_cursor": self.cursor(operator_id, selection, (last[0], last[1])) if more else None,
                "list_presentation": {"more_label": self.t("connect.action.more")} if more else None}

    async def in_scope(self, user_id):
        return any(str(s["user_id"]) == user_id for s in await repo.subjects_in_operator_scope(self.conn))

    def resume_block(self, f):
        creation = f["live_creation"]
        if creation is None or creation["state"] != "escalated":
            return "none"
        if f["active"]:
            return "none"
        return "none" if creation["sent_at"] is not None else "account_inactive"

    async def account_read(self, operator_id, subject_ref):
        operator_id = str(operator_id)
        await self.operator(operator_id, read_only=True)
        user_id = uid(subject_ref)
        if await repo.subject(self.conn, user_id) is None:
            raise ConnectError("not_found")
        await repo.lock(self.conn, [operator_id, user_id])
        grant = await self.operator(operator_id, read_only=True)
        if not await self.in_scope(user_id):
            raise ConnectError("not_found")
        f = await self.operator_facts(user_id)
        if f["latest_binding"] is not None:
            await self.admit(operator_id, grant, f["latest_binding"]["id"], "binding_summary")
        status = self.operator_status(f)
        latest = f["latest_binding"]
        observation = f["latest_observation"]
        out = {"subject_ref": user_id, "revision": await self.revision(user_id),
               "subject_display": await self.subject_display(user_id, f["active"]) or "",
               "presentation": {"title": self.t("connect.operator.account.title"), "body": self.t("connect.operator.status." + status)},
               "status": status, "status_label": self.t("connect.operator.status." + status),
               "provider_account": None if latest is None else {"label": self.t("connect.operator.provider_account.label"),
                                                                "value": latest["provider_account_id"]},
               "readiness": None, "creation": None, "dormancy": None, "closure": None, "decisions": [],
               "decision_block": self.resume_block(f), "decision_block_presentation": None, "actions": []}
        if observation is not None:
            klass = adapter.step_class(dict(observation))
            out["readiness"] = {"class": klass, "label": self.t("connect.operator.readiness.label"),
                                "value": self.t("connect.operator.status." + klass),
                                "observed_label": self.t("connect.operator.observed_label"),
                                "observed_display": display(observation["observed_at"])}
        creation = f["live_creation"]
        state = "none" if creation is None or creation["state"] == "cancelled" else creation["state"]
        out["creation"] = {"state": state, "label": self.t("connect.operator.creation.label"),
                           "value": self.t("connect.operator.creation." + state)}
        q19 = f["q19"]
        if q19 is not None and q19["review_due"]:
            out["dormancy"] = {"dormant": bool(q19["dormant"]),
                               "label": self.t("connect.operator.dormancy." + ("dormant" if q19["dormant"] else "active")),
                               "review_due_label": self.t("connect.operator.review_due.label"),
                               "review_due_display": day_display(q19["review_due_at"])}
        causes = f["operator_causes"]
        if f["operator_case"] is not None and causes:
            reasons = [CAUSE_LABEL[c["cause"]] for c in causes]
            out["closure"] = {"reasons": reasons, "label": self.t("connect.operator.closure.label"),
                              "reason_labels": [self.t("connect.operator.closure.reason." + r) for r in reasons]}
        out["decisions"] = await self.decision_journal(f)
        if out["decision_block"] != "none":
            out["decision_block_presentation"] = {"body": self.t("connect.operator.block." + out["decision_block"])}
        out["actions"] = self.operator_actions(f) if grant else []
        return out

    async def decision_journal(self, f):
        rows = []
        for creation in [c for c in [f["live_creation"]] if c is not None]:
            for attempt in await repo.attempts(self.conn, creation["id"]):
                if attempt["operation"] == "restart":
                    rows.append((attempt["occurred_at"], {"decision_ref": str(attempt["id"]), "kind": "creation_resumed",
                                                           "decided_display": day_display(attempt["occurred_at"]),
                                                           "presentation": {"body": self.t("connect.operator.receipt.creation_resumed")}}))
        for binding in f["bindings"]:
            for review in await repo.reviews(self.conn, binding["id"]):
                kind = "review_" + review["outcome"]
                rows.append((review["decided_at"], {"decision_ref": str(review["id"]), "kind": kind,
                                                     "decided_display": day_display(review["decided_at"]),
                                                     "presentation": {"body": self.t("connect.operator.receipt." + kind)}}))
            for decision in await repo.decisions(self.conn, binding["id"]):
                kind = "closure" if decision["kind"] == "close" else "closure_retain"
                rows.append((decision["decided_at"], {"decision_ref": str(decision["id"]), "kind": kind,
                                                       "decided_display": day_display(decision["decided_at"]),
                                                       "presentation": {"body": self.t("connect.operator.receipt." + kind)}}))
        rows.sort(key=lambda r: r[0])
        return [row for _, row in rows]

    def operator_actions(self, f):
        actions = []
        creation = f["live_creation"]
        if creation is not None and creation["state"] == "escalated" and self.resume_block(f) == "none":
            actions.append({"kind": "resume_creation", "presentation": {"label": self.t("connect.operator.action.resume_creation")}})
        q19 = f["q19"]
        if q19 is not None and q19["review_due"] and DECISION_GROUPS_LIT:
            outcomes = ["retain"] + (["close"] if adapter.CLOSURE_PRIMITIVE_LEG.enabled else [])
            actions.append({"kind": "review", "outcomes": outcomes, "presentation": {"label": self.t("connect.operator.action.review")}})
        if f["operator_case"] is not None and not f["in_force_decisions"] and DECISION_GROUPS_LIT:
            outcomes = []
            if adapter.CLOSURE_PRIMITIVE_LEG.enabled:
                outcomes.append("close")
            if {c["cause"] for c in f["operator_causes"]} == {"account_closure"}:
                outcomes.append("retain")
            if outcomes:
                actions.append({"kind": "close", "outcomes": outcomes, "presentation": {"label": self.t("connect.operator.action.closure_case")}})
        return actions

    async def receipt(self, kind, ref, user_id, decided_at):
        return {"decision_ref": str(ref), "subject_ref": user_id, "kind": kind,
                "decided_at": decided_at.isoformat(), "decided_display": display(decided_at),
                "presentation": {"body": self.t("connect.operator.receipt." + kind)}}

    async def operator_command(self, operator_id, subject_ref, write, operation):
        """Shared prelude: authority, replay, scope, lock, facts and revision."""
        operator_id = str(operator_id)
        grant = await self.operator(operator_id)
        content = {"operation": operation, "ref": str(subject_ref), "body": write.model_dump(mode="json")}
        mac = self.mac("command", content)
        prior = await self.replay(operator_id, str(write.command_id), operation, content)
        if prior:
            await repo.lock(self.conn, [operator_id])
            await self.operator(operator_id)
            return None, None, None, None, await self.replayed_receipt(prior, operation)
        user_id = uid(subject_ref)
        if await repo.subject(self.conn, user_id) is None or not await self.in_scope(user_id):
            raise ConnectError("not_found")
        await repo.lock(self.conn, [user_id, operator_id])
        grant = await self.operator(operator_id)
        prior = await self.replay(operator_id, str(write.command_id), operation, content)
        if prior:
            return None, None, None, None, await self.replayed_receipt(prior, operation)
        if await repo.subject(self.conn, user_id) is None or not await self.in_scope(user_id):
            raise ConnectError("not_found")
        f = await self.operator_facts(user_id)
        return grant, user_id, f, mac, None

    async def replayed_receipt(self, prior, operation):
        if operation == "restart":
            attempt = await repo.one(self.conn, "select * from app.connect_creation_attempts where id=%s", (prior["result_ref"],))
            creation = await repo.creation(self.conn, attempt["creation_id"])
            return await self.receipt("creation_resumed", attempt["id"], str(creation["user_id"]), attempt["occurred_at"])
        if operation == "review":
            review = await repo.review(self.conn, prior["result_ref"])
            binding = await repo.binding(self.conn, review["binding_id"])
            return await self.receipt("review_" + review["outcome"], review["id"], str(binding["user_id"]), review["decided_at"])
        decision = await repo.decision(self.conn, prior["result_ref"])
        binding = await repo.binding(self.conn, decision["binding_id"])
        kind = "closure" if decision["kind"] == "close" else "closure_retain"
        return await self.receipt(kind, decision["id"], str(binding["user_id"]), decision["decided_at"])

    async def resume(self, operator_id, subject_ref, write):
        """C5A-S03g: reconcile an escalated creation on the same reservation; never a second create."""
        grant, user_id, f, mac, replayed = await self.operator_command(operator_id, subject_ref, write, "restart")
        if replayed:
            return replayed, False
        if write.expected_revision != await self.revision(user_id):
            raise ConnectError("revision_conflict")
        creation = f["live_creation"]
        if creation is None or creation["state"] != "escalated":
            raise ConnectError("decision_unavailable")
        if self.resume_block(f) == "account_inactive":
            raise ConnectError("account_inactive")
        from . import connect_consumer as consumer

        attempt = await consumer.restart(self.conn, creation, f)
        await self.journal(str(operator_id), str(write.command_id), "restart", mac, attempt["id"])
        return await self.receipt("creation_resumed", attempt["id"], user_id, attempt["occurred_at"]), True

    async def review(self, operator_id, subject_ref, write):
        grant, user_id, f, mac, replayed = await self.operator_command(operator_id, subject_ref, write, "review")
        if replayed:
            return replayed, False
        if not DECISION_GROUPS_LIT:
            raise ConnectError("decision_unavailable")
        if write.expected_revision != await self.revision(user_id):
            raise ConnectError("revision_conflict")
        q19 = f["q19"]
        if q19 is None or not q19["review_due"] or f["open_ja_binding"] is None:
            raise ConnectError("decision_unavailable")
        if write.outcome == "close" and not adapter.CLOSURE_PRIMITIVE_LEG.enabled:
            raise ConnectError("decision_unavailable")
        event = q19["dormancy_event"]
        if event is None or event["action"] != "start":
            raise ConnectError("decision_unavailable")
        review_id = uuid4()
        await self.journal(str(operator_id), str(write.command_id), "review", mac, review_id)
        review = await repo.insert_review(self.conn, review_id=review_id, binding_id=f["open_ja_binding"]["id"], dormancy_event_id=event["id"],
                                          operator_id=str(operator_id), authority_event_id=grant["id"], outcome=write.outcome,
                                          command_id=str(write.command_id), activity_anchor_at=q19["anchor_at"])
        return await self.receipt("review_" + write.outcome, review["id"], user_id, review["decided_at"]), True

    async def closure_decision(self, operator_id, subject_ref, write):
        grant, user_id, f, mac, replayed = await self.operator_command(operator_id, subject_ref, write, "decision")
        if replayed:
            return replayed, False
        if not DECISION_GROUPS_LIT:
            raise ConnectError("decision_unavailable")
        if write.expected_revision != await self.revision(user_id):
            raise ConnectError("revision_conflict")
        case = f["operator_case"]
        if case is None or f["in_force_decisions"] or not f["operator_causes"]:
            raise ConnectError("decision_unavailable")
        if write.outcome == "close" or {c["cause"] for c in f["operator_causes"]} != {"account_closure"}:
            raise ConnectError("decision_unavailable")
        decision_id = uuid4()
        await self.journal(str(operator_id), str(write.command_id), "decision", mac, decision_id)
        decision = await repo.insert_decision(self.conn, decision_id=decision_id, binding_id=f["open_binding"]["id"], case_id=case["id"],
                                              operator_id=str(operator_id), authority_event_id=grant["id"],
                                              kind="retain_after_local_closure", command_id=str(write.command_id),
                                              execution_outcome="retained", cause_ids=[c["id"] for c in f["operator_causes"]])
        await repo.close_case(self.conn, case["id"], "retained_after_local_closure")
        return await self.receipt("closure_retain", decision["id"], user_id, decision["decided_at"]), True

    async def operator_command_read(self, operator_id, command_id):
        operator_id = str(operator_id)
        await repo.lock(self.conn, [operator_id])
        await self.operator(operator_id)
        command_id = uid(command_id)
        prior = await repo.command(self.conn, operator_id, command_id)
        if prior is None or prior["operation"] not in ("restart", "review", "decision"):
            raise ConnectError("command_not_found")
        return {"command_id": command_id, "state": "recorded", "presentation": finished("connect.command.recorded"),
                "result": {"kind": "operator_receipt", "receipt": await self.replayed_receipt(prior, prior["operation"])}}


# Share these writes across the consumer, workers and deletion flow.

async def record_observation(conn, binding, read, *, source, source_event_id=None):
    facts = adapter.minimized_facts(read.account) if read.kind == "found" else adapter._unknown_facts()
    observation = await repo.insert_observation(conn, binding["id"], facts, read_started_at=read.read_started_at,
                                                source=source, source_event_id=source_event_id)
    await repo.set_current_observation(conn, binding["id"], observation["id"])
    return observation


async def open_or_complement_case(conn, binding_id, *, cause, source_ref, review_id=None, command_id=None):
    case = await repo.open_case(conn, binding_id)
    if case is None:
        case = await repo.insert_case(conn, binding_id)
    existing = await repo.cause_by_source(conn, case["id"], cause, source_ref)
    if existing is None:
        await repo.insert_cause(conn, case["id"], cause=cause, source_ref=source_ref, review_id=review_id, command_id=command_id)
    return case


async def lapse_member_request(conn, case, cause, *, withdrawal_command_id=None):
    await repo.withdraw_cause(conn, cause["id"], withdrawal_command_id=withdrawal_command_id)
    remaining = [c for c in await repo.causes(conn, case["id"]) if c["withdrawn_at"] is None]
    if not remaining:
        await repo.close_case(conn, case["id"], "causes_lapsed")


async def lapse_member_requests_on_yes(conn, user_id, mode):
    binding = await repo.open_binding(conn, user_id, mode)
    if binding is None or binding["origin"] not in ("ja_fact", "teacher_request"):
        return
    case = await repo.open_case(conn, binding["id"])
    if case is None:
        return
    for cause in await repo.causes(conn, case["id"]):
        if cause["cause"] == "member_request" and cause["withdrawn_at"] is None:
            await lapse_member_request(conn, case, cause)



async def gate_readiness_term(conn, binding):
    read = await adapter.PROVIDER.retrieve_account(binding["provider_account_id"])
    if read.kind != "found":
        return "unknown"
    facts = adapter.minimized_facts(read.account)
    try:
        await record_observation(conn, binding, read, source="gate")
    except Exception:
        pass  # the term is the fresh read itself; booking it is observability only
    return adapter.gate_term(facts)


async def gate_tax_status_term(conn, binding):
    status = adapter.tax_id_status(str(binding["id"]))
    try:
        await repo.insert_tax_observation(conn, binding["id"], status["value"], status["source_ref"])
    except Exception:
        pass
    return status
