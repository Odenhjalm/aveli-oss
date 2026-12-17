"""M06 C4/C5A client fixtures from real services and disposable PostgreSQL.

The subject lives the order of DPP-PRO-ORDER-AMENDMENT-v1: exam, diploma, question, application, approval,
and an account at Stripe on its own request only. Only public route envelopes leave this module. Provider
calls use FakeProvider; no hosted links, raw provider objects or review proofs are exported.
"""
import json
import os
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from app.repositories import connect as cr
from app.repositories import pro as pr
from app.routes import connect_account as connect_routes
from app.routes import pro as pro_routes
from app.schemas.connect import (
    ConnectAccountRequestWrite, ConnectClosureRequestWithdrawalWrite, ConnectClosureRequestWrite, ConnectStatusRefreshWrite,
)
from app.schemas.pro import DiplomaAnchor, ProPresentationWrite, ProReviewDecisionWrite
from app.services import connect_account_service as cs
from app.services import connect_provider_adapter as adapter
from app.services import connect_text_catalog, pro_activation_consumer, pro_service, pro_text_catalog
from app.services import text_catalog_service as texts
from tests.dpp_p03 import fixtures as p03
from tests.dpp_p04 import fixtures as p04


def envelope(route, data):
    return json.loads(route.envelope(data).body)


@contextmanager
def lit_wording():
    delivered = texts._REQUIRED_TEXT_IDS_BY_BUNDLE
    prior = [(c, c.P10A_PENDING, delivered[c.MEMBER_BUNDLE_ID]) for c in (pro_text_catalog, connect_text_catalog)]
    for catalog, _, _ in prior:
        catalog.P10A_PENDING, delivered[catalog.MEMBER_BUNDLE_ID] = frozenset(), tuple(catalog.MEMBER_TEXTS)
    try:
        yield
    finally:
        for catalog, pending, ids in prior:
            catalog.P10A_PENDING, delivered[catalog.MEMBER_BUNDLE_ID] = pending, ids


async def refresh(conn, actor, family):
    """C5A-S03c's two phases: admission under the lock, the provider outside it, the record after."""
    s = p04.svc(conn)
    write = ConnectStatusRefreshWrite(command_id=uuid4(), context="diploma_view", context_ref=family)
    _, binding, _ = await p04.tx(conn, lambda: s.refresh_admission(actor, write))
    read = await adapter.PROVIDER.retrieve_account(binding["provider_account_id"])
    return await p04.tx(conn, lambda: s.refresh_record(actor, write, binding, read))


async def run(conn, connect=None):
    out = Path(os.environ["DPP_M06_FIXTURE_DIR"])
    out.mkdir(parents=True, exist_ok=True)
    old_provider, old_lit, old_interval = adapter.PROVIDER, cs.MEMBER_GROUPS_LIT, cs.MIN_REFRESH_INTERVAL_SECONDS
    provider = p04.install(p04.FakeProvider())
    cs.MEMBER_GROUPS_LIT, cs.MIN_REFRESH_INTERVAL_SECONDS = True, 0
    pro = {"bootstrap": texts.pro_bootstrap_bundle(), "cases": {}}
    account = {"bootstrap": texts.connect_bootstrap_bundle(), "cases": {}}
    try:
        d = await p03.seed(conn)
        user, family, attempt = str(d["learner"]), str(d["family"]), str(d["attempt"])
        pro["context"] = account["context"] = {"attempt_id": attempt, "course_family_id": family}
        s, c = p03.svc(conn), p04.svc(conn)

        async def capture_pro(name, *, subject=user, ref=family):
            value = await s.projection(subject, context_ref=ref)
            pro["cases"][name] = envelope(pro_routes, value)
            return value

        async def capture_connect(name, *, writable=True):
            value = await c.step(user, "diploma_view", family, writable=writable, lit=True)
            account["cases"][name] = envelope(connect_routes, value)
            return value

        async def no_account():
            await p04.run_consumer()
            return await p04.creation_of(conn, user) is None and await p04.binding_of(conn, user) is None

        # Rule 1: a passed exam alone asks nothing. The diploma brings the question.
        before = await capture_pro("not_eligible")
        p04.require(before["status"] == "not_chosen" and before["question"] is None and before["actions"] == [], before)
        await p03.issue(conn, d)
        question = (await capture_pro("question_pending"))["question"]
        p04.require(question["anchor"] == {"kind": "diploma", "attempt_id": attempt}
                    and question["acknowledgement_required"] and question["presentation_ref"] is None, question)
        delivered = {value for bundle in pro["cases"]["question_pending"]["text_bundles"] for value in bundle["texts"].values()}
        p04.require(any(row["body"] not in delivered for row in pro["cases"]["question_pending"]["data"]["question"]["info"]),
                    "P10A inline rows are not certified by the delivered bundle; the client must block before acknowledgement")
        with lit_wording():
            await capture_pro("question_lit")
        write = ProPresentationWrite(command_id=uuid4(), anchor=DiplomaAnchor(kind="diploma", attempt_id=d["attempt"]),
                                     source="diploma_view")
        acknowledged, _ = await p03.tx(conn, lambda: s.acknowledge(user, write))
        shown = acknowledged["question"]["presentation_ref"]
        pro["cases"]["acknowledged_pending"] = envelope(pro_routes, acknowledged)
        pro["cases"]["acknowledged_command"] = envelope(pro_routes, await s.command_read(user, str(write.command_id)))
        # Rule 4: the next read of an unanswered question asks it again, with the same record of its showing.
        for name, again in (("acknowledged", acknowledged), ("question_shown_pending", await capture_pro("question_shown_pending"))):
            p04.require(again["question"] == {**question, "acknowledgement_required": False, "presentation_ref": shown}, name)
        with lit_wording():
            await capture_pro("question_shown_lit")

        await p03.answer(conn, d, "no", presentation_ref=shown)
        declined = await capture_pro("declined")
        b = await p03.second_family(conn, d, teacher=d["teacher"], with_attempt_by=d["learner"], passed=True)
        await p03.issue(conn, d, family=b["family"])
        later = await capture_pro("declined_later_diploma", ref=str(b["family"]))
        for value in (declined, later):
            p04.require(value["question"] is None and [a["kind"] for a in value["actions"]] == ["answer_yes"], value)

        # Rule 3: a Yes opens the application, and neither it nor the approval starts an account.
        await p03.profile(conn, d["learner"])
        await p03.terms(conn)
        app_ref = (await p03.answer(conn, d, "yes"))["application_ref"]
        await capture_pro("chosen")
        with lit_wording():
            await capture_pro("chosen_lit")
        pro["cases"]["terms"] = envelope(pro_routes, await s.terms_current())
        p04.require(await no_account() and await capture_connect("absent") is None)
        await p03.answer(conn, d, "no")
        await p03.answer(conn, d, "yes")
        again = await capture_pro("chosen_again")
        p04.require(again["application_ref"] == app_ref, "an own No and a new Yes keep the same application")
        pro["cases"]["applied"] = envelope(pro_routes, await p03.submit(conn, d, again))
        await p03.grant(conn, d["admin"], d["admin2"])
        await p03.approve(conn, d)
        active = await capture_pro("active")
        p04.require(active["status"] == "active" and len(active["family_rights"]) == 2)
        p04.require(await no_account() and active["account"]["status"] == "not_started")
        p04.require([(a["kind"], a["target"]) for a in active["account"]["actions"]]
                    == [("prepare_teacher_account", {"context": "diploma_view", "context_ref": family})])
        with lit_wording():
            await capture_pro("active_lit")
        await capture_connect("not_started")

        # The member's own request is the one act that starts the account.
        command = uuid4()
        requested, created = await p04.request_account(conn, d, command_id=command)
        p04.require(created and requested["status"] == "creating")
        account["cases"]["creating"] = envelope(connect_routes, requested)
        account["cases"]["create_command"] = envelope(connect_routes, await c.command_read(user, str(command)))
        await capture_pro("active_creating")
        await p04.run_consumer()
        binding = await p04.binding_of(conn, user)
        await p04.request_account(conn, d)
        await p04.run_consumer()
        p04.require(binding is not None and provider.count("create") == 1, "a repeated request reuses the account")
        for stage in ("onboarding_required", "action_required", "verification_pending", "ready", "restricted", "unknown"):
            provider.set_stage(binding["provider_account_id"], stage)
            projected = await refresh(conn, user, d["family"])
            p04.require(projected["status"] == stage)
            account["cases"][stage] = envelope(connect_routes, projected)
        provider.set_stage(binding["provider_account_id"], "onboarding_required")
        await refresh(conn, user, d["family"])
        await capture_connect("read_only", writable=False)
        close_write = ConnectClosureRequestWrite(command_id=uuid4(), context="diploma_view", context_ref=d["family"])
        requested = await p04.tx(conn, lambda: c.closure_request(user, close_write))
        account["cases"]["closure_requested"] = envelope(connect_routes, requested)
        account["cases"]["closure_command"] = envelope(connect_routes, await c.command_read(user, str(close_write.command_id)))
        withdraw = ConnectClosureRequestWithdrawalWrite(command_id=uuid4(), context="diploma_view", context_ref=d["family"])
        account["cases"]["closure_withdrawn"] = envelope(connect_routes, await p04.tx(conn, lambda: c.closure_withdrawal(user, withdraw)))
        await p03.answer(conn, d, "no")
        await capture_connect("not_in_use")
        account["cases"]["read_error_not_in_use"] = envelope(connect_routes, c.error_projection(await c.facts(user)))
        account["cases"]["read_error_unknown"] = envelope(connect_routes, c.error_projection(None))
        reopened = await p03.answer(conn, d, "yes")
        p04.require(reopened["status"] == "active" and (await p04.binding_of(conn, user))["id"] == binding["id"])
        await p04.suspend(conn, d)
        await capture_pro("suspended")
        await capture_connect("stopped")
        account["cases"]["read_error_stopped"] = envelope(connect_routes, c.error_projection(await c.facts(user)))
        await p04.reinstate(conn, d)
        await p04.set_role(conn, d["learner"], "teacher")
        await capture_pro("teacher")
        await capture_connect("teacher")
        account["cases"]["read_error_teacher"] = envelope(connect_routes, c.error_projection(await c.facts(user)))
        await p04.set_role(conn, d["learner"], "learner")
        async with conn.transaction():
            await cr.close_binding(conn, binding["id"], "closure_decision")
        await p03.answer(conn, d, "no")
        await capture_connect("closed")
        account["cases"]["read_error_closed"] = envelope(connect_routes, c.error_projection(await c.facts(user)))

        # An active member whose only diploma is revoked stands approved until a new diploma.
        lapsed = await p03.seed(conn)
        await p03.active_pro(conn, lapsed)
        held = (await pr.active_credentials(conn, lapsed["learner"]))[0]["id"]
        await pro_activation_consumer.consume_event(await p03.revoke(conn, held, lapsed["admin"]))
        approved = await capture_pro("approved", subject=str(lapsed["learner"]), ref=str(lapsed["family"]))
        p04.require(approved["status"] == "approved" and approved["account"] is None)

        # A real rejected application. Only an account from an earlier teacher role can stand beside one.
        reject = await p03.seed(conn)
        seller = str(reject["learner"])
        own = ConnectAccountRequestWrite(command_id=uuid4(), context="teacher_settings", context_ref=reject["learner"])
        old_teacher, cs.TEACHER_GROUPS_LIT = cs.TEACHER_GROUPS_LIT, True
        try:
            await p04.set_role(conn, seller, "teacher")
            await p04.tx(conn, lambda: c.prepare_account(seller, own))
            await p04.run_consumer()
        finally:
            cs.TEACHER_GROUPS_LIT = old_teacher
        await p04.set_role(conn, seller, "learner")
        await p03.applied_learner(conn, reject)
        rs = p03.svc(conn)
        application = await pr.application_in_state(conn, reject["learner"], "submitted")
        review = await rs.review_read(str(reject["admin"]), str(application["id"]))
        old_reject = pro_service.REJECTION_AND_SUSPENSION_OPEN
        pro_service.REJECTION_AND_SUSPENSION_OPEN = True
        try:
            decision = ProReviewDecisionWrite(command_id=uuid4(), expected_revision=review["revision"], outcome="reject",
                                              reason_code="conduct_health_care")
            await p03.tx(conn, lambda: rs.decide(str(reject["admin"]), str(application["id"]), decision))
        finally:
            pro_service.REJECTION_AND_SUSPENSION_OPEN = old_reject
        await capture_pro("rejected", subject=seller, ref=str(reject["family"]))
        account["cases"]["application_rejected"] = envelope(connect_routes, await p04.step(conn, seller, d=reject))

        escalated = await p03.seed(conn)
        await p03.active_pro(conn, escalated)
        await p04.request_account(conn, escalated)
        async with conn.transaction():
            creation = await p04.creation_of(conn, escalated["learner"])
            await cr.set_creation_state(conn, creation["id"], "escalated", escalation_ref=uuid4())
        account["cases"]["creation_escalated"] = envelope(connect_routes, await p04.step(conn, escalated["learner"], d=escalated))
        statuses = {v["data"]["status"] for v in account["cases"].values() if isinstance(v["data"], dict) and "status" in v["data"]}
        p04.require(statuses == set(cs.STEP_STATUSES), statuses)
        for name, payload in (("pro", pro), ("connect", account)):
            encoded = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
            p04.require(not any(secret in encoded for secret in ("acct_", "https://connect.", "signed_proof", "registration_proof_ref")))
            (out / (name + ".json")).write_text(encoded)
        return [{"id": "m06.pro_connect_real_service_fixtures", "status": "PASS",
                 "detail": f"Real route envelopes: {len(pro['cases'])} Pro and {len(account['cases'])} Connect cases; all 14 account states, "
                           "the question from the diploma until its answer, reused application/binding, one account on the member's "
                           "own request; no hosted URLs"}]
    finally:
        adapter.PROVIDER, cs.MEMBER_GROUPS_LIT, cs.MIN_REFRESH_INTERVAL_SECONDS = old_provider, old_lit, old_interval
