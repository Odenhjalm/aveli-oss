
from datetime import datetime, timezone
from uuid import uuid4

from app.repositories import pro as pro_repo
from app.schemas.connect import ConnectClosureRequestWithdrawalWrite, ConnectClosureRequestWrite
from app.services import connect_account_service as cs
from app.services import pro_activation_consumer
from app.services import seller_money_gate as gate
from tests.dpp_m05 import fixtures as m05
from tests.dpp_m09 import fixtures as fx
from tests.dpp_m09 import guards
from tests.dpp_p03 import fixtures as p03
from tests.dpp_p04 import fixtures as p04

MONEY_KINDS = {"charge", "transfer", "payout", "paid_booking", "payment_intent", "refund"}


def kinds(view):
    return [action["kind"] for action in view["actions"]]


async def run(conn, connect=None):
    results = []
    saved_provider = p04.adapter.PROVIDER
    provider = p04.install(p04.FakeProvider())
    # Earlier groups may have left unconsumed facts and requests; consume them through the synthetic
    # provider first so that every count below measures this module's own learners only.
    await p04.run_consumer()
    provider.calls.clear()
    stripe_before = guards.snapshot()["external_stripe_calls"]
    money_calls = []

    async def create_call():
        money_calls.append("provider_create")
        return {"id": "synthetic-must-never-happen"}

    async def learner():
        """A learner with a diploma from an earlier education, whose 45-minute round in the next one is open."""
        d = await fx.round45(conn)
        await p03.profile(conn, d["learner"])
        earlier = await p03.second_family(conn, d, teacher=d["teacher"], with_attempt_by=d["learner"], passed=True)
        credential, _ = await p03.issue(conn, d, family=earlier["family"])
        d.update(diploma_family=earlier["family"], diploma=credential)
        return d

    async def request(d, *, command_id=None):
        return await p04.request_account(conn, {**d, "family": d["diploma_family"]}, command_id=command_id)

    async def account_step(d):
        return await p04.step(conn, d["learner"], context_ref=d["diploma_family"])

    async def creations(d):
        return await pro_repo.many(conn, "select * from app.connect_creations where user_id=%s", (d["learner"],))

    async def member(*, stage=None):
        """That learner as an active Pro member, with the account they asked for themselves."""
        d = await learner()
        await p03.active_pro(conn, d)
        await request(d)
        await p04.run_consumer()
        binding = await p04.binding_of(conn, d["learner"])
        fx.require(binding is not None and binding["origin"] == "ja_fact", "one binding after the member's own request")
        if stage:
            provider.set_stage(binding["provider_account_id"], stage)
        return d, binding

    async def practice_and_diploma(d):
        bt = await fx.booking45(conn, d, d["teacher"])
        await m05.confirm(conn, m05.svc(conn), d["teacher"], bt)
        issued = await m05.issuance(conn, d["round"])
        fx.require(issued is not None and issued["status"] == "active")
        fx.require(len(await m05.credentials_of(conn, str(d["learner"]), d["family"])) == 1)
        return issued

    async def deny_all(d, *, owner, reason=None, family=None):
        now = datetime.now(timezone.utc)
        seen = []
        for op in gate.OPERATIONS:
            decision, result = await gate.run_money_operation(conn, str(d["learner"]), family or d["family"], op, create_call, at=now)
            fx.require(decision["result"] == "denied" and decision["owner"] == owner and result is None, (op, decision))
            if reason:
                fx.require(decision["reason"] == reason, (op, decision))
            seen.append(decision["reason"])
        fx.require(money_calls == [], "a provider create call was reached")
        return seen

    try:
        async def no_to_pro():
            creates = provider.count("create")
            d = await learner()
            await p03.answer(conn, d, "no")
            await p04.run_consumer()
            fx.require(await p04.binding_of(conn, d["learner"]) is None and await creations(d) == [] and provider.count("create") == creates)
            await practice_and_diploma(d)
            fx.require(await account_step(d) is None, "no account step after Nej")
            fx.require(await pro_repo.stored_status(conn, str(d["learner"])) == "not_chosen")
            reasons = await deny_all(d, owner="pro", reason="pro_not_active")
            return "no account, diploma issued, money denied (%s)" % sorted(set(reasons))
        await fx.case(results, "pro.AC02_no_to_pro_keeps_free_practice_and_diploma_without_account", no_to_pro,
                      action="Nej to Pro at the own diploma, then free teacher booking and confirmation in the next education",
                      entity="a diploma holder with a fresh 45-minute round",
                      expected="no provider create, no binding, exactly one new diploma, all money operations denied")

        async def own_request_creates_one_account():
            s = p03.svc(conn)
            d = await fx.round45(conn)
            learner_id = str(d["learner"])
            await p03.profile(conn, d["learner"])
            passed = await s.projection(learner_id)
            fx.require(passed["question"] is None and passed["actions"] == [], "a passed exam alone offers nothing")
            for choice in ("yes", "no"):
                await p03.refused(lambda: p03.answer(conn, d, choice, with_diploma=False), "not_eligible_yet")
            issued = await practice_and_diploma(d)
            d["diploma_family"] = d["family"]
            asked = await s.projection(learner_id)
            fx.require(asked["question"] is not None and asked["question"]["anchor"] == {"kind": "diploma", "attempt_id": str(issued["assessment_attempt_id"])}, "the question hangs on the own diploma")
            fx.require(kinds(asked) == ["answer_yes", "answer_no"], kinds(asked))
            creates, calls = provider.count("create"), len(provider.calls)

            async def nothing_started(cause):
                await p04.run_consumer()
                fx.require(await creations(d) == [] and len(provider.calls) == calls, cause + " started an account")

            await p03.terms(conn)
            await p03.answer(conn, d, "yes")
            await nothing_started("the Ja")
            fx.require(await account_step(d) is None, "no account step for a Ja alone")
            await p04.refused(lambda: request(d), "not_offered")
            await p03.submit(conn, d, await s.projection(learner_id))
            await p03.grant(conn, d["admin"], d["admin2"])
            await p03.approve(conn, d)
            await nothing_started("the approval")
            await p04.suspend(conn, d)
            await p04.refused(lambda: request(d), "stopped")
            await p04.reinstate(conn, d)
            await nothing_started("the lifted stop")
            step = await account_step(d)
            fx.require(step is not None and step["status"] == "not_started" and kinds(step) == ["prepare_teacher_account"], step)
            command = uuid4()
            first, created = await request(d, command_id=command)
            again, recreated = await request(d, command_id=command)
            other, _ = await request(d)
            fx.require(created and not recreated and [v["status"] for v in (first, again, other)] == ["creating"] * 3, "one request, replayed and repeated")
            rows = await creations(d)
            fx.require(len(rows) == 1 and rows[0]["origin"] == "ja_fact" and len(provider.calls) == calls, "one reservation, and the request itself never calls the provider")
            await p04.run_consumer()
            binding = await p04.binding_of(conn, d["learner"])
            fx.require(binding is not None and binding["origin"] == "ja_fact" and provider.count("create") == creates + 1, "exactly one create after the own request")
            step = await account_step(d)
            fx.require(step is not None and step["status"] == "onboarding_required" and kinds(step) == ["open_onboarding", "request_closure"], step and step.get("status"))
            await p04.run_consumer()
            fx.require(provider.count("create") == creates + 1 and len(await p04.repo.bindings(conn, learner_id, p04.adapter.server_mode())) == 1)
            d["binding"] = binding
            fx.STATE["pro_member"] = d
            return "question at the own diploma; Ja, approval and lifted stop: zero creates; own request: one create, one ja_fact binding, onboarding_required step"
        await fx.case(results, "pro.AC02_only_the_members_own_request_creates_one_account_via_fake_provider", own_request_creates_one_account,
                      action="final exam, free practice, diploma, Ja, application, approval, stop and reinstatement with a Connect consumer sweep after each; then the member's request three times and two sweeps",
                      entity="a fresh 45-minute round",
                      expected="no question before the diploma; no account before the member's own request; then exactly one account and one binding through the synthetic provider")

        async def pending_verification():
            d, binding = await member(stage="verification_pending")
            fx.require(await cs.gate_readiness_term(conn, binding) == "pending")
            await deny_all(d, owner="connect", reason="account_not_ready", family=d["diploma_family"])
            await practice_and_diploma(d)
            fx.require((await account_step(d)) is not None)
            await pro_activation_consumer.run_once()
            await deny_all(d, owner="connect", reason="account_not_ready")
            return "readiness pending; diploma issued regardless; money denied in both educations"
        await fx.case(results, "pro.AC02_verification_pending_does_not_gate_practice_or_diploma", pending_verification,
                      action="a Pro member's synthetic account in verification_pending, then free practice and confirmation in the next education",
                      entity="a fresh 45-minute round", expected="diploma issues; readiness never gates education; money denied")

        async def restricted():
            for stage, term in (("restricted", "restricted"), ("onboarding_required", "pending")):
                d, binding = await member(stage=stage)
                fx.require(await cs.gate_readiness_term(conn, binding) == term, stage)
                await practice_and_diploma(d)
                await pro_activation_consumer.run_once()
                await deny_all(d, owner="connect", reason="account_not_ready")
            return "restricted and onboarding_required accounts: readiness restricted/pending, diploma issued for both, all four money operations denied for both"
        await fx.case(results, "pro.AC02_restricted_does_not_gate_practice_or_diploma", restricted,
                      action="a Pro member's synthetic account restricted, and another's with onboarding not started; practice and confirmation in the next education",
                      entity="two fresh 45-minute rounds", expected="diplomas issue; money denied")

        async def account_without_diploma():
            d, binding = await member(stage="ready")
            fx.require(await cs.gate_readiness_term(conn, binding) == "ready", "the fake account reports ready")
            fx.require(await m05.issuance(conn, d["round"]) is None)
            await deny_all(d, owner="pro", reason="no_family_right")
            await p03.revoke(conn, d["diploma"], d["admin"])
            await deny_all(d, owner="pro", reason="family_credential_revoked", family=d["diploma_family"])
            await pro_activation_consumer.run_once()
            fx.require(await pro_repo.stored_status(conn, str(d["learner"])) == "reviewed", "no valid diploma left")
            await deny_all(d, owner="pro", reason="pro_not_active")
            fx.require(await cs.gate_readiness_term(conn, binding) == "ready", "the account is still ready")
            fx.require(guards.snapshot()["external_stripe_calls"] == stripe_before)
            return "ready account: an education without a diploma, a revoked diploma and no diploma left each deny all four operations at the Pro term, zero creates"
        await fx.case(results, "pro.AC02_account_without_diploma_cannot_create_money", account_without_diploma,
                      action="SellerMoneyGate.run_money_operation for paid_booking, charge, transfer, payout in an education without a diploma, after the diploma is revoked, and after the Pro consumer sweep",
                      entity="a Pro member's account in ready state",
                      expected="denied with owner pro; the create callable is never invoked; zero Stripe entry calls")

        async def free_practice_no_charge():
            seen = {call[0] for call in provider.calls}
            fx.require(seen <= {"create", "read", "link", "search"}, seen)
            fx.require(not (seen & MONEY_KINDS) and money_calls == [])
            snap = guards.snapshot()
            fx.require(snap["external_stripe_calls"] == stripe_before and snap["counts"]["external_socket_connect_attempts"] == 0, snap["counts"])
            return "provider saw only account calls (%s); zero money calls; zero Stripe entry calls" % sorted(seen)
        await fx.case(results, "pro.AC02_free_practice_created_no_charge_and_zero_money_calls", free_practice_no_charge,
                      action="inspect every provider call and every guarded Stripe entry point after the Pro chains", entity="the synthetic provider and the process guards",
                      expected="no charge, transfer, payout or paid booking anywhere; zero external calls")

        async def reviewed_activates_after_commit():
            d = await learner()
            await p03.applied_learner(conn, d)
            # The diploma falls while the application waits, so the approval finds none to open on.
            await p03.revoke(conn, d["diploma"], d["admin"])
            await p03.approve(conn, d)
            fx.require(await pro_repo.stored_status(conn, str(d["learner"])) == "reviewed")
            await p04.refused(lambda: request(d), "not_offered")
            issued = await practice_and_diploma(d)
            fx.require(await pro_repo.stored_status(conn, str(d["learner"])) == "reviewed" and await pro_repo.rights(conn, str(d["learner"])) == [], "no activation inside the credential transaction")
            await p04.refused(lambda: p04.request_account(conn, d), "not_offered")
            await pro_activation_consumer.run_once()
            fx.require(await pro_repo.stored_status(conn, str(d["learner"])) == "active")
            rights = await pro_repo.rights(conn, str(d["learner"]))
            fx.require(len(rights) == 1 and str(rights[0]["credential_id"]) == str(issued["id"]))
            await p04.request_account(conn, d)
            await p04.run_consumer()
            binding = await p04.binding_of(conn, d["learner"])
            fx.require(binding is not None)
            provider.set_stage(binding["provider_account_id"], "ready")
            now = datetime.now(timezone.utc)
            fx.require(await gate.pro_seller_right_gate(conn, str(d["learner"]), d["family"], now, "paid_booking") == {"result": "allowed"})
            decision, result = await gate.run_money_operation(conn, str(d["learner"]), d["family"], "paid_booking", create_call, at=now)
            fx.require(decision == {"result": "denied", "owner": "connect", "reason": "seller_terms_unavailable"} and result is None, decision)
            fx.require(money_calls == [] and guards.snapshot()["external_stripe_calls"] == stripe_before)
            return "active after the committed issued event, and only then the account; delivery 1 denies at seller terms; zero creates"
        await fx.case(results, "pro.AC02_reviewed_pro_activates_after_commit_and_money_still_denied", reviewed_activates_after_commit,
                      action="application sent, diploma revoked, application approved, a new diploma through a teacher, Pro consumer sweep, own account request, composed gate",
                      entity="a diploma holder with a fresh 45-minute round",
                      expected="Pro active only after commit; no account before it; paid_booking denied by seller_terms_unavailable; no provider money call")

        async def closure_without_provider_call():
            d = fx.STATE["pro_member"]
            calls = len(provider.calls)
            svc = p04.svc(conn)
            write = ConnectClosureRequestWrite(command_id=uuid4(), context="diploma_view", context_ref=d["family"])
            requested = await p04.tx(conn, lambda: svc.closure_request(str(d["learner"]), write))
            fx.require(requested["status"] == "onboarding_required", requested.get("status"))
            body_id = (requested["presentation"].get("pending_text_ids") or {}).get("body")
            fx.require(body_id == "connect.status.closure_requested.body", requested["presentation"])
            fx.require(len(requested["notices"]) == 1 and "open_onboarding" not in kinds(requested), requested["actions"])
            case = await p04.repo.open_case(conn, d["binding"]["id"])
            fx.require(case is not None and [c["cause"] for c in await p04.repo.causes(conn, case["id"])] == ["member_request"])
            withdraw = ConnectClosureRequestWithdrawalWrite(command_id=uuid4(), context="diploma_view", context_ref=d["family"])
            after = await p04.tx(conn, lambda: svc.closure_withdrawal(str(d["learner"]), withdraw))
            fx.require(after["status"] == "onboarding_required" and after["notices"] == [] and "open_onboarding" in kinds(after), after.get("notices"))
            fx.require(await p04.repo.open_case(conn, d["binding"]["id"]) is None, "the only cause lapsed: the case is closed")
            closed = await p04.repo.case(conn, case["id"])
            fx.require(closed["closed_at"] is not None and closed["outcome"] == "causes_lapsed", closed.get("outcome"))
            fx.require(len(provider.calls) == calls and (await p04.repo.binding(conn, d["binding"]["id"]))["closed_at"] is None, "closure bookkeeping never calls the provider")
            return "request: status unchanged, closure_requested body, one notice, onboarding action withheld, one member_request cause; withdrawal: case closed as causes_lapsed, notice gone, onboarding action back; zero provider calls; binding intact"
        await fx.case(results, "pro.AC08_closure_request_and_withdrawal_without_provider_call", closure_without_provider_call,
                      action="closure_request then closure_withdrawal through ConnectService", entity="the account from the own-request case",
                      expected="case opened and withdrawn; provider call count unchanged; binding stays")

        async def family_change():
            d = fx.STATE["pro_member"]
            s = p03.svc(conn)
            b = await p03.second_family(conn, d, teacher=d["teacher"], with_attempt_by=d["learner"], passed=True)
            later = await s.projection(str(d["learner"]), context_ref=b["family"])
            fx.require(later["question"] is None and kinds(later) == ["answer_no"], "no second question after a later family pass")
            for family in (d["family"], b["family"]):
                step = await p04.svc(conn).step(str(d["learner"]), "diploma_view", str(family), writable=True, lit=True)
                targets = [a["target"] for a in step["actions"] if a["target"]]
                fx.require(targets and all(t == {"context": "diploma_view", "context_ref": str(family)} for t in targets), targets)
            fx.require(await m05.credentials_of(conn, str(d["learner"]), b["family"]) == [])
            await p03.issue(conn, d, family=b["family"])
            later = await s.projection(str(d["learner"]), context_ref=b["family"])
            fx.require(later["question"] is None and kinds(later) == ["answer_no"], "no second question after a later diploma")
            fx.require(len(await p04.repo.bindings(conn, str(d["learner"]), p04.adapter.server_mode())) == 1, "still one binding")
            return "later family, passed and then with its diploma: no new question, targets bind the selected family, one binding"
        await fx.case(results, "pro.AC08_family_change_no_second_question_and_targets_bind_selected_family", family_change,
                      action="pass a second family and then hold its diploma; read the Pro projection for it and the account step for each family", entity="the Pro member from the own-request case",
                      expected="question asked once per account; account step targets the selected family; a passed exam alone gives no credential in the second family")
    finally:
        p04.adapter.PROVIDER = saved_provider
    return results
