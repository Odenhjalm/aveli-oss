import asyncio
from uuid import uuid4

import pytest
from psycopg.types.json import Jsonb

from app import db, repositories
from app.repositories import course_checkout_rights, courses, orders
from app.services import checkout_service
from .test_course_checkout import (
    _cleanup_course_case,
    _create_course,
    _install_course_stripe_fakes,
    _register_teacher,
    _set_stripe_test_env,
)
from .utils import register_user

pytestmark = pytest.mark.anyio("asyncio")


@pytest.fixture
async def buyer_course(async_client, monkeypatch):
    _set_stripe_test_env(monkeypatch)
    teacher, teacher_id = await _register_teacher(async_client)
    headers, buyer, _ = await register_user(async_client)
    slug = f"ownership-{uuid4().hex}"
    course_id = await _create_course(
        async_client, teacher, slug, 1500, checkout_ready=True
    )
    captured = _install_course_stripe_fakes(
        monkeypatch,
        checkout_id=f"cs_owned_{uuid4().hex}",
        payment_intent=f"pi_{course_id}",
    )
    try:
        yield headers, buyer, course_id, slug, captured
    finally:
        await _cleanup_course_case(course_id, teacher_id, buyer)


async def buy(client, setup):
    return await client.post(
        "/api/checkout/create", headers=setup[0], json={"slug": setup[3]}
    )


async def test_repeat_after_delivery_refuses_two_tabs_before_second_session(
    async_client, buyer_course, monkeypatch
):
    _, buyer, course, _, captured = buyer_course
    first = await buy(async_client, buyer_course)
    assert first.status_code == 201, first.text
    order_id = first.json()["order_id"]
    from app.routes.stripe_webhooks import _handle_checkout_session_completion

    await _handle_checkout_session_completion(
        {
            "id": first.json()["session_id"],
            "status": "complete",
            "payment_status": "paid",
            "mode": "payment",
            "amount_total": 1500,
            "currency": "sek",
            "customer": captured["customer"],
            "payment_intent": f"pi_{course}",
            "metadata": captured["metadata"],
        },
        "checkout.session.completed",
    )
    assert (await repositories.get_order(order_id))["status"] == "paid"
    assert (await courses.get_course_entry_enrollment(buyer, course))[
        "source"
    ] == "purchase"

    def unexpected_session(**_):
        pytest.fail("already delivered course reached Stripe Checkout")

    monkeypatch.setattr(
        "app.stripe_client_facade.checkout.Session.create", unexpected_session
    )
    responses = await asyncio.gather(
        buy(async_client, buyer_course), buy(async_client, buyer_course)
    )
    assert [(r.status_code, r.json()["error_code"]) for r in responses] == [
        (409, "course_checkout_already_owned"),
        (409, "course_checkout_already_owned"),
    ]
    async with db.pool.connection() as conn:
        count = await (
            await conn.execute(
                "SELECT count(*) FROM app.orders WHERE user_id=%s AND course_id=%s",
                (buyer, course),
            )
        ).fetchone()
        assert count[0] == 1


@pytest.mark.parametrize("state", ["paid", "processing", "requires_action", "refunded"])
async def test_undelivered_or_uncertain_old_order_cannot_open_checkout(
    async_client, buyer_course, state
):
    first = await buy(async_client, buyer_course)
    assert first.status_code == 201
    async with db.pool.connection() as conn:
        await conn.execute(
            "UPDATE app.orders SET status=%s, metadata='{}' WHERE id=%s",
            (state, first.json()["order_id"]),
        )
        await conn.commit()
    second = await buy(async_client, buyer_course)
    assert second.status_code == 409, second.text
    assert "order_id" not in second.json()
    assert second.json()["error_code"] == (
        "course_checkout_access_review"
        if state == "refunded"
        else "course_checkout_payment_processing"
    )


async def test_confirmed_full_refund_permits_new_order(
    async_client, buyer_course, monkeypatch
):
    first = await buy(async_client, buyer_course)
    assert first.status_code == 201
    async with db.pool.connection() as conn:
        await conn.execute(
            """UPDATE app.orders SET status='refunded',
            metadata=metadata||%s WHERE id=%s""",
            (
                Jsonb(
                    {
                        "one_off_refund": {
                            "schema_version": "one_off_refund_v1",
                            "refunded_amount_cents": 1500,
                            "original_payment_reference": f"pi_{buyer_course[2]}",
                        }
                    }
                ),
                first.json()["order_id"],
            ),
        )
        await conn.commit()
    _install_course_stripe_fakes(
        monkeypatch,
        checkout_id="cs_new_after_full_refund",
        payment_intent="pi_repurchase",
    )
    second = await buy(async_client, buyer_course)
    assert second.status_code == 201, second.text
    assert first.json()["order_id"] != second.json()["order_id"]


async def test_initial_reservations_with_different_prices_share_one_economic_order(
    buyer_course,
):
    _, buyer, course, _, _ = buyer_course

    async def reserve(price, amount):
        return await orders.get_or_create_pending_course_checkout_order(
            user_id=buyer,
            course_id=course,
            amount_cents=amount,
            currency="sek",
            price_id=price,
            metadata={"price_id": price, "checkout_type": "course"},
        )

    first, second = await asyncio.gather(
        reserve("price_earlier", 1500), reserve("price_revised", 1800)
    )
    assert first["id"] == second["id"]
    assert [r.get("previous_course_terms", False) for r in (first, second)].count(
        True
    ) == 1


@pytest.mark.parametrize(
    "source,expected",
    [
        ("purchase", "already_owned"),
        ("invitation", "already_owned"),
        ("teacher_manual_grant", "already_owned"),
        ("intro", "access_review"),
    ],
)
async def test_detects_effective_and_conflicting_grants_before_stripe(
    async_client, buyer_course, monkeypatch, source, expected
):
    _, buyer, course, _, _ = buyer_course
    async with db.pool.connection() as conn:
        await conn.execute(
            "SELECT set_config('app.canonical_enrollment_function_context','on',true)"
        )
        await conn.execute(
            """INSERT INTO app.course_enrollments
             (user_id,course_id,source,granted_at,drip_started_at,current_unlock_position,enrollment_origin)
             VALUES(%s,%s,%s,now(),now(),0,'explicit')""",
            (buyer, course, source),
        )
        await conn.commit()
    monkeypatch.setattr(
        checkout_service,
        "_require_stripe",
        lambda: pytest.fail("owned course contacted Stripe"),
    )
    response = await buy(async_client, buyer_course)
    assert response.status_code == 409, response.text
    assert response.json()["error_code"] == "course_checkout_" + expected


@pytest.mark.parametrize("status,code", [("open", 409), ("expired", 201)])
async def test_older_price_requires_verified_expiry_before_fresh_quote(
    async_client, buyer_course, monkeypatch, status, code
):
    first = await buy(async_client, buyer_course)
    assert first.status_code == 201, first.text
    oid = first.json()["order_id"]
    async with db.pool.connection() as conn:
        await conn.execute(
            "UPDATE app.courses SET price_amount_cents=1800,active_stripe_price_id='price_new_'||id::text WHERE id=%s",
            (buyer_course[2],),
        )
        await conn.commit()
    _install_course_stripe_fakes(
        monkeypatch, checkout_id="cs_new_price", payment_intent="pi_new_price"
    )
    monkeypatch.setattr(
        "app.stripe_client_facade.checkout.Session.retrieve",
        lambda sid, **kw: {
            "id": sid,
            "object": "checkout.session",
            "mode": "payment",
            "livemode": False,
            "client_reference_id": oid,
            "amount_total": 1500,
            "currency": "sek",
            "status": status,
            "payment_status": "unpaid",
            "url": None,
            "customer": buyer_course[4]["customer"],
        },
    )
    second = await buy(async_client, buyer_course)
    assert second.status_code == code, second.text
    if status == "open":
        assert second.json()["error_code"] == "course_checkout_payment_processing"
        assert (await orders.get_order(oid))["status"] == "pending"
    else:
        assert (await orders.get_order(oid))["status"] == "canceled"
        assert second.json()["order_id"] != oid
        assert (await orders.get_order(second.json()["order_id"]))[
            "amount_cents"
        ] == 1800


@pytest.mark.parametrize("first", ["concurrent", "single", "package"])
async def test_bundle_and_single_course_compete_for_same_course(buyer_course, first):
    _, buyer, course, _, _ = buyer_course
    async with db.pool.connection() as conn:
        bundle = (
            await (
                await conn.execute(
                    """INSERT INTO app.course_bundles(teacher_id,title)
            SELECT teacher_id,'Ownership test' FROM app.courses WHERE id=%s RETURNING id""",
                    (course,),
                )
            ).fetchone()
        )[0]
        await conn.commit()

    async def single():
        return await orders.get_or_create_pending_course_checkout_order(
            user_id=buyer,
            course_id=course,
            amount_cents=1500,
            currency="sek",
            price_id="price_direct",
            metadata={"price_id": "price_direct", "checkout_type": "course"},
        )

    async def package():
        return await orders.get_or_create_pending_bundle_checkout_order(
            user_id=buyer,
            bundle_id=bundle,
            amount_cents=1500,
            currency="sek",
            price_id="price_bundle",
            snapshot_signature="a" * 64,
            snapshot_courses=[{"course_id": course, "position": 1}],
        )

    try:
        if first == "concurrent":
            results = await asyncio.gather(single(), package(), return_exceptions=True)
        else:
            leader, follower = (
                (single, package) if first == "single" else (package, single)
            )
            results = [await leader()]
            results.extend(await asyncio.gather(follower(), return_exceptions=True))
        assert sum(isinstance(r, dict) for r in results) == 1, results
        denial = next(r for r in results if not isinstance(r, dict))
        assert (
            isinstance(denial, course_checkout_rights.PendingSingleCourse)
            or isinstance(denial, course_checkout_rights.CoursePurchaseConflict)
            and denial.code == "payment_processing"
        )
    finally:
        async with db.pool.connection() as conn:
            # When the bundle won, its immutable snapshot owns this fixture.
            await conn.execute(
                """DELETE FROM app.course_bundles WHERE id=%s
                AND NOT EXISTS(SELECT 1 FROM app.bundle_order_courses WHERE bundle_id=%s)""",
                (bundle, bundle),
            )
            await conn.commit()


async def test_paid_stale_session_keeps_gift_and_records_one_review(
    async_client, buyer_course
):
    _, buyer, course, _, captured = buyer_course
    launch = (await buy(async_client, buyer_course)).json()
    async with db.pool.connection() as conn:
        await conn.execute(
            "SELECT set_config('app.canonical_enrollment_function_context','on',true)"
        )
        await conn.execute(
            """INSERT INTO app.course_enrollments
            (user_id,course_id,source,granted_at,drip_started_at,current_unlock_position,enrollment_origin)
            VALUES(%s,%s,'teacher_manual_grant',now(),now(),0,'explicit')""",
            (buyer, course),
        )
        await conn.commit()
    from app.routes.stripe_webhooks import _handle_checkout_session_completion

    event = {
        "id": launch["session_id"],
        "status": "complete",
        "payment_status": "paid",
        "mode": "payment",
        "currency": "sek",
        "amount_total": 1500,
        "payment_intent": f"pi_{course}",
        "customer": captured["customer"],
        "metadata": captured["metadata"],
    }
    for _ in range(2):
        await _handle_checkout_session_completion(event, "checkout.session.completed")
    order = await orders.get_order(launch["order_id"])
    assert (
        order["status"] == "paid"
        and order["metadata"]["course_delivery_review"]["existing_source"]
        == "teacher_manual_grant"
    )
    assert (await courses.get_course_entry_enrollment(buyer, course))[
        "source"
    ] == "teacher_manual_grant"
    async with db.pool.connection() as conn:
        counts = await (
            await conn.execute(
                """SELECT
            (SELECT count(*) FROM app.billing_logs WHERE related_order_id=%s AND step='course_delivery_review'),
            (SELECT count(*) FROM app.payments WHERE order_id=%s AND status='paid')""",
                (order["id"], order["id"]),
            )
        ).fetchone()
        assert counts == (1, 1)


async def test_package_retry_releases_only_a_verified_dead_course_session(
    async_client, buyer_course, monkeypatch
):
    from app.services import course_checkout_recovery as recovery

    _, buyer, course, _, captured = buyer_course
    launch = (await buy(async_client, buyer_course)).json()
    conflict = course_checkout_rights.PendingSingleCourse(buyer, [course])
    doc = {
        "object": "checkout.session",
        "id": launch["session_id"],
        "mode": "payment",
        "customer": captured["customer"],
        "livemode": False,
        "client_reference_id": launch["order_id"],
        "amount_total": 1500,
        "currency": "sek",
        "status": "open",
        "payment_status": "unpaid",
        "payment_intent": None,
    }
    monkeypatch.setattr(
        "app.stripe_client_facade.checkout.Session.retrieve", lambda *a, **kw: dict(doc)
    )
    assert await recovery.release_proven_expired(conflict) is False
    doc["status"] = "expired"
    doc["payment_intent"] = {"status": "processing"}
    assert await recovery.release_proven_expired(conflict) is False
    doc["payment_intent"] = None
    assert await recovery.release_proven_expired(conflict) is True
    assert (await orders.get_order(launch["order_id"]))["status"] == "canceled"


async def test_single_proven_paid_course_without_delivery_links_its_own_order(
    async_client, buyer_course
):
    _, buyer, course, _, captured = buyer_course
    launch = (await buy(async_client, buyer_course)).json()
    from app.routes.stripe_webhooks import _handle_checkout_session_completion

    await _handle_checkout_session_completion(
        {
            "id": launch["session_id"],
            "status": "complete",
            "payment_status": "paid",
            "mode": "payment",
            "amount_total": 1500,
            "currency": "sek",
            "customer": captured["customer"],
            "payment_intent": f"pi_{course}",
            "metadata": captured["metadata"],
        },
        "checkout.session.completed",
    )
    async with db.pool.connection() as conn:
        await conn.execute(
            "DELETE FROM app.course_enrollments WHERE user_id=%s AND course_id=%s",
            (buyer, course),
        )
        await conn.commit()
    response = await buy(async_client, buyer_course)
    assert response.status_code == 409, response.text
    assert response.json()["error_code"] == "course_checkout_payment_processing"
    assert response.json()["order_id"] == launch["order_id"]
    async with db.pool.connection() as conn:
        await conn.execute(
            """INSERT INTO app.orders(user_id,course_id,amount_cents,currency,order_type,status)
            VALUES(%s,%s,1500,'sek','one_off','pending')""",
            (buyer, course),
        )
        await conn.commit()
    ambiguous = await buy(async_client, buyer_course)
    assert ambiguous.status_code == 409 and "order_id" not in ambiguous.json()
