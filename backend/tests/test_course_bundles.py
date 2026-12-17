import json
import uuid

import pytest

from psycopg import errors

from app import db, repositories
from app.config import settings
from app.services import checkout_service, course_bundles_service

pytestmark = pytest.mark.anyio("asyncio")


def _set_stripe_test_env(monkeypatch, *, secret: str = "sk_test_value") -> None:
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.delenv("STRIPE_TEST_SECRET_KEY", raising=False)
    monkeypatch.delenv("STRIPE_LIVE_SECRET_KEY", raising=False)
    monkeypatch.setenv("STRIPE_SECRET_KEY", secret)
    monkeypatch.setenv("STRIPE_TEST_SECRET_KEY", secret)
    settings.stripe_secret_key = secret
    settings.stripe_test_secret_key = secret


async def _create_course(client, token: str, slug: str, price_amount_cents: int) -> str:
    response = await client.post(
        "/studio/courses",
        headers=_auth(token),
        json={
            "title": f"Course {slug}",
            "slug": slug,
            "course_group_id": str(uuid.uuid4()),
            "price_amount_cents": price_amount_cents,
            "drip_enabled": False,
            "drip_interval_days": None,
        },
    )
    assert response.status_code == 200, response.text
    return str(response.json()["id"])


async def _set_course_bundle_eligibility(
    course_id: str,
    *,
    visibility: str = "public",
    content_ready: bool = True,
    sellable: bool = True,
) -> None:
    product_id = f"prod_bundle_course_{uuid.uuid4().hex}" if sellable else None
    price_id = f"price_bundle_course_{uuid.uuid4().hex}" if sellable else None
    required_source = "purchase" if visibility == "public" else None
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                UPDATE app.courses
                   SET visibility = %s::app.course_visibility,
                       content_ready = %s,
                       stripe_product_id = %s,
                       active_stripe_price_id = %s,
                       sellable = %s,
                       required_enrollment_source = %s::app.course_enrollment_source,
                       updated_at = now()
                 WHERE id = %s
                """,
                (
                    visibility,
                    content_ready,
                    product_id,
                    price_id,
                    sellable,
                    required_source,
                    course_id,
                ),
            )
            await conn.commit()


async def _bundle_sellable(bundle_id: str) -> bool:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "SELECT sellable FROM app.course_bundles WHERE id = %s",
                (bundle_id,),
            )
            row = await cur.fetchone()
    assert row is not None
    return bool(row[0])


async def _bundle_snapshot_table_ready() -> bool:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute("select to_regclass('app.bundle_order_courses') as tbl limit 1")
            row = await cur.fetchone()
    return bool(row and row[0])


async def _list_bundle_order_courses(order_id: str) -> list[dict]:
    rows = await repositories.list_bundle_order_courses(order_id)
    return [
        {
            "order_id": str(row["order_id"]),
            "bundle_id": str(row["bundle_id"]),
            "course_id": str(row["course_id"]),
            "position": int(row["position"]),
        }
        for row in rows
    ]


async def _count_bundle_orders_for_user(user_id: str, bundle_id: str) -> int:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                SELECT count(*)::integer
                  FROM app.orders
                 WHERE user_id = %s
                   AND bundle_id = %s
                   AND order_type = 'bundle'
                """,
                (user_id, bundle_id),
            )
            row = await cur.fetchone()
    return int(row[0] if row else 0)


async def _cleanup_user(user_id: str):
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                DELETE FROM app.orders o
                 WHERE o.user_id = %s
                   AND NOT EXISTS (
                       SELECT 1
                         FROM app.bundle_order_courses boc
                        WHERE boc.order_id = o.id
                   )
                """,
                (user_id,),
            )
            await cur.execute("DELETE FROM app.memberships WHERE user_id = %s", (user_id,))
            await cur.execute("DELETE FROM app.course_enrollments WHERE user_id = %s", (user_id,))
            await cur.execute("DELETE FROM app.stripe_customers WHERE user_id = %s", (user_id,))
            await cur.execute("DELETE FROM auth.users WHERE id = %s", (user_id,))
            await conn.commit()


async def _cleanup_course(course_id: str):
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "DELETE FROM app.course_enrollments WHERE course_id = %s",
                (course_id,),
            )
            try:
                await cur.execute("DELETE FROM app.course_bundle_courses WHERE course_id = %s", (course_id,))
            except errors.UndefinedTable:
                await conn.rollback()
            await cur.execute(
                """
                DELETE FROM app.courses c
                 WHERE c.id = %s
                   AND NOT EXISTS (
                       SELECT 1
                         FROM app.bundle_order_courses boc
                        WHERE boc.course_id = c.id
                   )
                """,
                (course_id,),
            )
            await conn.commit()


async def _cleanup_bundle(bundle_id: str):
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            try:
                await cur.execute(
                    """
                    DELETE FROM app.orders o
                     WHERE o.bundle_id = %s
                       AND NOT EXISTS (
                           SELECT 1
                             FROM app.bundle_order_courses boc
                            WHERE boc.order_id = o.id
                       )
                    """,
                    (bundle_id,),
                )
                await cur.execute(
                    "DELETE FROM app.course_bundle_courses WHERE bundle_id = %s",
                    (bundle_id,),
                )
                await cur.execute(
                    """
                    DELETE FROM app.course_bundles cb
                     WHERE cb.id = %s
                       AND NOT EXISTS (
                           SELECT 1
                             FROM app.bundle_order_courses boc
                            WHERE boc.bundle_id = cb.id
                       )
                       AND NOT EXISTS (
                           SELECT 1
                             FROM app.orders o
                            WHERE o.bundle_id = cb.id
                       )
                    """,
                    (bundle_id,),
                )
                await conn.commit()
            except errors.UndefinedTable:
                await conn.rollback()


async def _promote_to_teacher(user_id: str):
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                """
                UPDATE app.auth_subjects
                   SET onboarding_state = 'completed',

                       role = 'teacher'
                 WHERE user_id = %s
                """,
                (user_id,),
            )
            await cur.execute(
                """
                INSERT INTO app.memberships (
                    membership_id,
                    user_id,
                    status,
                    effective_at,
                    expires_at,
                    source,
                    created_at,
                    updated_at
                )
                VALUES (%s, %s, 'active', now(), now() + interval '30 days', 'purchase', now(), now())
                ON CONFLICT (user_id) DO UPDATE
                SET status = 'active',
                    effective_at = COALESCE(app.memberships.effective_at, now()),
                    expires_at = now() + interval '30 days',
                    source = 'purchase',
                    updated_at = now()
                """,
                (str(uuid.uuid4()), user_id),
            )
            await conn.commit()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _bundles_table_ready() -> bool:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute("select to_regclass('app.course_bundles') as tbl limit 1")
            row = await cur.fetchone()
    return bool(row and row[0])


async def _register_user(client, email: str, password: str, _display_name: str):
    register_resp = await client.post(
        "/auth/register",
        json={
            "email": email,
            "password": password,
        },
    )
    assert register_resp.status_code == 201, register_resp.text
    tokens = register_resp.json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    me_resp = await client.get("/profiles/me", headers=headers)
    assert me_resp.status_code == 200, me_resp.text
    user_id = me_resp.json()["user_id"]
    return tokens["access_token"], tokens["refresh_token"], user_id


async def _login_user(client, email: str, password: str) -> str:
    login_resp = await client.post(
        "/auth/login",
        json={"email": email, "password": password},
    )
    assert login_resp.status_code == 200, login_resp.text
    return login_resp.json()["access_token"]


def test_bundle_database_errors_are_mapped_to_safe_swedish_messages():
    legacy_field = "de" + "scription"
    missing_column = course_bundles_service.map_bundle_database_error(
        errors.UndefinedColumn(f"column course_bundles.{legacy_field} does not exist")
    )
    assert missing_column.status_code == 503
    assert missing_column.detail == "Paketfunktionen är inte tillgänglig just nu"
    assert legacy_field not in missing_column.detail

    duplicate = course_bundles_service.map_bundle_database_error(
        errors.UniqueViolation("duplicate key value violates unique constraint")
    )
    assert duplicate.status_code == 400
    assert duplicate.detail == "Paketet kunde inte sparas med angivna uppgifter"
    assert "unique constraint" not in duplicate.detail


async def test_bundle_create_blocks_invalid_authority_compositions(async_client):
    if not await _bundles_table_ready():
        pytest.skip("course_bundles table missing; run migrations")

    teacher_email = f"teacher_{uuid.uuid4().hex[:6]}@example.com"
    teacher_token, _, teacher_id = await _register_user(
        async_client, teacher_email, "Passw0rd!", "Teacher"
    )
    await _promote_to_teacher(teacher_id)
    teacher_token = await _login_user(async_client, teacher_email, "Passw0rd!")

    other_email = f"teacher_{uuid.uuid4().hex[:6]}@example.com"
    other_token, _, other_teacher_id = await _register_user(
        async_client, other_email, "Passw0rd!", "Other Teacher"
    )
    await _promote_to_teacher(other_teacher_id)
    other_token = await _login_user(async_client, other_email, "Passw0rd!")

    course_valid = None
    course_non_public = None
    course_not_ready = None
    course_not_sellable = None
    course_other_teacher = None

    async def post_create(course_ids: list[str]):
        return await async_client.post(
            "/api/teachers/course-bundles",
            headers=_auth(teacher_token),
            json={
                "title": "Paket A",
                "price_amount_cents": 2490,
                "course_ids": course_ids,
            },
        )

    try:
        course_valid = await _create_course(
            async_client,
            teacher_token,
            f"bundle-valid-{uuid.uuid4().hex[:6]}",
            1500,
        )
        course_non_public = await _create_course(
            async_client,
            teacher_token,
            f"bundle-draft-{uuid.uuid4().hex[:6]}",
            1200,
        )
        course_not_ready = await _create_course(
            async_client,
            teacher_token,
            f"bundle-not-ready-{uuid.uuid4().hex[:6]}",
            1200,
        )
        course_not_sellable = await _create_course(
            async_client,
            teacher_token,
            f"bundle-not-sellable-{uuid.uuid4().hex[:6]}",
            1200,
        )
        course_other_teacher = await _create_course(
            async_client,
            other_token,
            f"bundle-other-{uuid.uuid4().hex[:6]}",
            1200,
        )

        await _set_course_bundle_eligibility(course_valid)
        await _set_course_bundle_eligibility(
            course_non_public,
            visibility="draft",
            content_ready=True,
            sellable=False,
        )
        await _set_course_bundle_eligibility(
            course_not_ready,
            visibility="draft",
            content_ready=False,
            sellable=False,
        )
        await _set_course_bundle_eligibility(
            course_not_sellable,
            visibility="public",
            content_ready=True,
            sellable=False,
        )
        await _set_course_bundle_eligibility(course_other_teacher)

        undersized_resp = await post_create([course_valid])
        assert undersized_resp.status_code == 400
        assert undersized_resp.json()["detail"] == "Paketet måste innehålla minst två kurser"

        duplicate_resp = await post_create([course_valid, course_valid])
        assert duplicate_resp.status_code == 400
        assert duplicate_resp.json()["detail"] == "Paketet kan inte innehålla samma kurs flera gånger"

        non_public_resp = await post_create([course_valid, course_non_public])
        assert non_public_resp.status_code == 400
        assert non_public_resp.json()["detail"] == "Paketet innehåller en kurs som inte är publicerad"

        not_ready_resp = await post_create([course_valid, course_not_ready])
        assert not_ready_resp.status_code == 400
        assert not_ready_resp.json()["detail"] == "Paketet innehåller en kurs som inte är redo"

        not_sellable_resp = await post_create([course_valid, course_not_sellable])
        assert not_sellable_resp.status_code == 400
        assert not_sellable_resp.json()["detail"] == "Paketet innehåller en kurs som inte kan säljas"

        other_teacher_resp = await post_create([course_valid, course_other_teacher])
        assert other_teacher_resp.status_code == 403
        assert other_teacher_resp.json()["detail"] == "Kursen tillhör inte dig"
    finally:
        if course_other_teacher:
            await _cleanup_course(course_other_teacher)
        if course_valid:
            await _cleanup_course(course_valid)
        if course_non_public:
            await _cleanup_course(course_non_public)
        if course_not_ready:
            await _cleanup_course(course_not_ready)
        if course_not_sellable:
            await _cleanup_course(course_not_sellable)
        await _cleanup_user(str(other_teacher_id))
        await _cleanup_user(str(teacher_id))


async def test_bundle_order_snapshot_failure_rolls_back_order(async_client, monkeypatch):
    if not await _bundles_table_ready():
        pytest.skip("course_bundles table missing; run migrations")
    if not await _bundle_snapshot_table_ready():
        pytest.skip("bundle_order_courses table missing; replay Baseline V2")
    _set_stripe_test_env(monkeypatch)

    teacher_email = f"teacher_{uuid.uuid4().hex[:6]}@example.com"
    teacher_token, _, teacher_id = await _register_user(
        async_client, teacher_email, "Passw0rd!", "Teacher"
    )
    await _promote_to_teacher(teacher_id)
    teacher_token = await _login_user(async_client, teacher_email, "Passw0rd!")
    _, _, student_id = await _register_user(
        async_client, f"student_{uuid.uuid4().hex[:6]}@example.com", "Passw0rd!", "Student"
    )

    course_one = None
    course_two = None
    bundle_id = None
    stripe_prices: dict[str, dict[str, object]] = {}

    def fake_product_create(**kwargs):
        return {"id": f"prod_bundle_test_{uuid.uuid4().hex}"}

    def fake_price_create(**kwargs):
        price_id = f"price_bundle_test_{uuid.uuid4().hex}"
        stripe_prices[price_id] = {
            "id": price_id,
            "product": kwargs["product"],
            "unit_amount": kwargs["unit_amount"],
            "currency": kwargs["currency"],
            "active": True,
        }
        return stripe_prices[price_id]

    def fake_price_retrieve(price_id, *, api_key):
        assert api_key == "sk_test_value"
        return stripe_prices[price_id]

    monkeypatch.setattr('app.stripe_client_facade.Product.create', fake_product_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.create', fake_price_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.retrieve', fake_price_retrieve)

    try:
        course_one = await _create_course(
            async_client,
            teacher_token,
            f"bundle-rollback-one-{uuid.uuid4().hex[:6]}",
            1500,
        )
        course_two = await _create_course(
            async_client,
            teacher_token,
            f"bundle-rollback-two-{uuid.uuid4().hex[:6]}",
            1200,
        )
        await _set_course_bundle_eligibility(course_one)
        await _set_course_bundle_eligibility(course_two)

        create_resp = await async_client.post(
            "/api/teachers/course-bundles",
            headers=_auth(teacher_token),
            json={
                "title": "Paket A",
                "price_amount_cents": 2490,
                "course_ids": [course_one, course_two],
            },
        )
        assert create_resp.status_code == 201, create_resp.text
        bundle_id = create_resp.json()["id"]

        before_count = await _count_bundle_orders_for_user(str(student_id), bundle_id)
        with pytest.raises(errors.UniqueViolation):
            await repositories.create_bundle_order_with_snapshot(
                user_id=str(student_id),
                bundle_id=bundle_id,
                amount_cents=2490,
                currency="sek",
                snapshot_courses=[
                    {"course_id": course_one, "position": 1},
                    {"course_id": course_one, "position": 2},
                ],
                metadata={"checkout_type": "bundle"},
                stripe_customer_id="cus_rollback_test",
            )
        after_count = await _count_bundle_orders_for_user(str(student_id), bundle_id)
        assert after_count == before_count
    finally:
        if bundle_id:
            await _cleanup_bundle(bundle_id)
        if course_one:
            await _cleanup_course(course_one)
        if course_two:
            await _cleanup_course(course_two)
        await _cleanup_user(str(teacher_id))
        await _cleanup_user(str(student_id))


async def test_bundle_checkout_stripe_failure_keeps_pending_order_snapshot(
    async_client,
    monkeypatch,
):
    if not await _bundles_table_ready():
        pytest.skip("course_bundles table missing; run migrations")
    if not await _bundle_snapshot_table_ready():
        pytest.skip("bundle_order_courses table missing; replay Baseline V2")
    _set_stripe_test_env(monkeypatch)

    teacher_email = f"teacher_{uuid.uuid4().hex[:6]}@example.com"
    teacher_token, _, teacher_id = await _register_user(
        async_client, teacher_email, "Passw0rd!", "Teacher"
    )
    await _promote_to_teacher(teacher_id)
    teacher_token = await _login_user(async_client, teacher_email, "Passw0rd!")
    student_token, _, student_id = await _register_user(
        async_client, f"student_{uuid.uuid4().hex[:6]}@example.com", "Passw0rd!", "Student"
    )

    course_one = None
    course_two = None
    bundle_id = None
    stripe_prices: dict[str, dict[str, object]] = {}

    def fake_product_create(**kwargs):
        return {"id": f"prod_bundle_test_{uuid.uuid4().hex}"}

    def fake_price_create(**kwargs):
        price_id = f"price_bundle_test_{uuid.uuid4().hex}"
        stripe_prices[price_id] = {
            "id": price_id,
            "product": kwargs["product"],
            "unit_amount": kwargs["unit_amount"],
            "currency": kwargs["currency"],
            "active": True,
        }
        return stripe_prices[price_id]

    def fake_price_retrieve(price_id, *, api_key):
        assert api_key == "sk_test_value"
        return stripe_prices[price_id]

    stripe_customer_id = f"cus_bundle_failure_test_{uuid.uuid4().hex}"

    def fake_customer_create(**kwargs):
        return {"id": stripe_customer_id}

    def fake_session_create(**kwargs):
        raise stripe.error.StripeError("checkout failed")

    import stripe

    monkeypatch.setattr('app.stripe_client_facade.Product.create', fake_product_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.create', fake_price_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.retrieve', fake_price_retrieve)
    monkeypatch.setattr('app.stripe_client_facade.Customer.create', fake_customer_create)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake_session_create)

    try:
        course_one = await _create_course(
            async_client,
            teacher_token,
            f"bundle-stripe-fail-one-{uuid.uuid4().hex[:6]}",
            1500,
        )
        course_two = await _create_course(
            async_client,
            teacher_token,
            f"bundle-stripe-fail-two-{uuid.uuid4().hex[:6]}",
            1200,
        )
        await _set_course_bundle_eligibility(course_one)
        await _set_course_bundle_eligibility(course_two)

        create_resp = await async_client.post(
            "/api/teachers/course-bundles",
            headers=_auth(teacher_token),
            json={
                "title": "Paket A",
                "price_amount_cents": 2490,
                "course_ids": [course_one, course_two],
            },
        )
        assert create_resp.status_code == 201, create_resp.text
        bundle_id = create_resp.json()["id"]

        checkout_resp = await async_client.post(
            f"/api/course-bundles/{bundle_id}/checkout-session",
            headers=_auth(student_token),
        )
        assert checkout_resp.status_code == 502
        assert checkout_resp.json()["detail"] == "Kunde inte skapa Stripe-session"

        orders = [
            order
            for order in await repositories.list_user_orders(str(student_id))
            if str(order["bundle_id"]) == bundle_id
        ]
        assert len(orders) == 1
        order = orders[0]
        assert order["status"] == "pending"
        assert order["stripe_checkout_id"] is None
        assert order["stripe_payment_intent"] is None
        assert order["metadata"]["checkout_type"] == "bundle"
        assert order["metadata"]["bundle_id"] == bundle_id
        assert order["metadata"]["price_id"]
        assert order["metadata"]["bundle_snapshot_signature"]
        assert order["metadata"]["idempotency_key_authority"] == "checkout_order"
        assert "idempotency_key_hash" not in order["metadata"]

        snapshot_rows = await _list_bundle_order_courses(str(order["id"]))
        assert [row["course_id"] for row in snapshot_rows] == [course_one, course_two]
        assert [row["position"] for row in snapshot_rows] == [1, 2]
    finally:
        if bundle_id:
            await _cleanup_bundle(bundle_id)
        if course_one:
            await _cleanup_course(course_one)
        if course_two:
            await _cleanup_course(course_two)
        await _cleanup_user(str(teacher_id))
        await _cleanup_user(str(student_id))


async def test_create_bundle_and_checkout_flow(async_client, monkeypatch):
    if not await _bundles_table_ready():
        pytest.skip("course_bundles table missing; run migrations")
    if not await _bundle_snapshot_table_ready():
        pytest.skip("bundle_order_courses table missing; replay Baseline V2")
    _set_stripe_test_env(monkeypatch)
    teacher_email = f"teacher_{uuid.uuid4().hex[:6]}@example.com"
    teacher_token, _, teacher_id = await _register_user(
        async_client, teacher_email, "Passw0rd!", "Teacher"
    )
    await _promote_to_teacher(teacher_id)
    teacher_token = await _login_user(async_client, teacher_email, "Passw0rd!")
    student_token, _, student_id = await _register_user(
        async_client, f"student_{uuid.uuid4().hex[:6]}@example.com", "Passw0rd!", "Student"
    )

    slug_one = f"bundle-course-{uuid.uuid4().hex[:6]}"
    slug_two = f"bundle-course-{uuid.uuid4().hex[6:12]}"
    slug_three = f"bundle-course-{uuid.uuid4().hex[12:18]}"
    course_one = None
    course_two = None
    course_three = None
    course_bad = None
    bundle_id = None

    captured_session: dict[str, object] = {}
    stripe_prices: dict[str, dict[str, object]] = {}
    session_calls = 0

    def fake_product_create(**kwargs):
        return {"id": f"prod_bundle_test_{uuid.uuid4().hex}"}

    def fake_price_create(**kwargs):
        price_id = f"price_bundle_test_{uuid.uuid4().hex}"
        stripe_prices[price_id] = {
            "id": price_id,
            "product": kwargs["product"],
            "unit_amount": kwargs["unit_amount"],
            "currency": kwargs["currency"],
            "active": True,
        }
        return stripe_prices[price_id]

    def fake_price_retrieve(price_id, *, api_key):
        assert api_key == "sk_test_value"
        return stripe_prices[price_id]

    stripe_customer_id = f"cus_bundle_test_{uuid.uuid4().hex}"

    def fake_customer_create(**kwargs):
        return {"id": stripe_customer_id}

    stripe_session_id = f"cs_bundle_test_{uuid.uuid4().hex}"
    stripe_session_url = f"https://stripe.test/{stripe_session_id}"
    stripe_payment_intent = f"pi_bundle_test_{uuid.uuid4().hex}"

    def fake_session_create(**kwargs):
        nonlocal session_calls
        session_calls += 1
        if session_calls > 1:
            raise AssertionError("retry must not create another Stripe session")
        captured_session.update(kwargs)
        return {
            "id": stripe_session_id,
            "url": stripe_session_url,
            "payment_intent": stripe_payment_intent,
        }

    retrieved: list[str] = []

    def fake_session_retrieve(session_id, *, api_key):
        # DRIFT_T5: a retry asks Stripe about the saved session before it is
        # handed out; an open session is reused without a new create.
        assert api_key == "sk_test_value"
        retrieved.append(session_id)
        return {
            "id": stripe_session_id,
            "status": "open",
            "payment_status": "unpaid",
            "url": stripe_session_url,
            "payment_intent": stripe_payment_intent,
            "client_reference_id": captured_session.get("client_reference_id"),
        }

    monkeypatch.setattr('app.stripe_client_facade.Product.create', fake_product_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.create', fake_price_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.retrieve', fake_price_retrieve)
    monkeypatch.setattr('app.stripe_client_facade.Customer.create', fake_customer_create)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake_session_create)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.retrieve', fake_session_retrieve)
    monkeypatch.setattr(settings, "checkout_success_url", "https://checkout.test/success")
    monkeypatch.setattr(settings, "checkout_cancel_url", "https://checkout.test/cancel")

    try:
        course_one = await _create_course(async_client, teacher_token, slug_one, 1500)
        course_two = await _create_course(async_client, teacher_token, slug_two, 1200)
        course_three = await _create_course(async_client, teacher_token, slug_three, 900)
        course_bad = await _create_course(
            async_client,
            teacher_token,
            f"bundle-course-bad-{uuid.uuid4().hex[:6]}",
            700,
        )
        await _set_course_bundle_eligibility(course_one)
        await _set_course_bundle_eligibility(course_two)
        await _set_course_bundle_eligibility(course_three)
        await _set_course_bundle_eligibility(
            course_bad,
            visibility="draft",
            content_ready=True,
            sellable=False,
        )

        forbidden_create_resp = await async_client.post(
            "/api/teachers/course-bundles",
            headers=_auth(teacher_token),
            json={
                "title": "Paket A",
                "price_amount_cents": 2490,
                "course_ids": [course_one, course_two],
                "sellable": True,
            },
        )
        assert forbidden_create_resp.status_code == 400
        assert forbidden_create_resp.json()["detail"] == "Paketförfrågan innehåller otillåtna fält"

        create_resp = await async_client.post(
            "/api/teachers/course-bundles",
            headers=_auth(teacher_token),
            json={
                "title": "Paket A",
                "price_amount_cents": 2490,
                "course_ids": [course_one, course_two],
            },
        )
        assert create_resp.status_code == 201, create_resp.text
        bundle = create_resp.json()
        bundle_id = bundle["id"]
        assert bundle["title"] == "Paket A"
        assert bundle["price_amount_cents"] == 2490
        assert set(bundle) == {"id", "teacher_id", "title", "price_amount_cents", "courses"}
        assert [item["position"] for item in bundle["courses"]] == [1, 2]
        assert await _bundle_sellable(bundle_id) is True

        forbidden_update_resp = await async_client.patch(
            f"/api/teachers/course-bundles/{bundle_id}",
            headers=_auth(teacher_token),
            json={"sellable": False},
        )
        assert forbidden_update_resp.status_code == 400
        assert forbidden_update_resp.json()["detail"] == "Paketförfrågan innehåller otillåtna fält"

        duplicate_update_resp = await async_client.patch(
            f"/api/teachers/course-bundles/{bundle_id}",
            headers=_auth(teacher_token),
            json={"course_ids": [course_one, course_one]},
        )
        assert duplicate_update_resp.status_code == 400
        assert duplicate_update_resp.json()["detail"] == "Paketet kan inte innehålla samma kurs flera gånger"

        update_resp = await async_client.patch(
            f"/api/teachers/course-bundles/{bundle_id}",
            headers=_auth(teacher_token),
            json={
                "title": "Paket B",
                "price_amount_cents": 2790,
                "course_ids": [course_two, course_one],
            },
        )
        assert update_resp.status_code == 200, update_resp.text
        updated_bundle = update_resp.json()
        assert updated_bundle["title"] == "Paket B"
        assert updated_bundle["price_amount_cents"] == 2790
        assert [item["course_id"] for item in updated_bundle["courses"]] == [
            course_two,
            course_one,
        ]
        assert [item["position"] for item in updated_bundle["courses"]] == [1, 2]
        assert await _bundle_sellable(bundle_id) is True

        list_resp = await async_client.get(
            "/api/teachers/course-bundles",
            headers=_auth(teacher_token),
        )
        assert list_resp.status_code == 200, list_resp.text
        listed_bundle = next(
            item for item in list_resp.json()["items"] if item["id"] == bundle_id
        )
        assert set(listed_bundle) == {"id", "teacher_id", "title", "price_amount_cents", "courses"}
        assert [item["position"] for item in listed_bundle["courses"]] == [1, 2]

        forbidden_attach_resp = await async_client.post(
            f"/api/teachers/course-bundles/{bundle_id}/courses",
            headers=_auth(teacher_token),
            json={"course_id": course_three, "sellable": True},
        )
        assert forbidden_attach_resp.status_code == 400
        assert forbidden_attach_resp.json()["detail"] == "Paketförfrågan innehåller otillåtna fält"

        invalid_attach_resp = await async_client.post(
            f"/api/teachers/course-bundles/{bundle_id}/courses",
            headers=_auth(teacher_token),
            json={"course_id": course_bad},
        )
        assert invalid_attach_resp.status_code == 400
        assert invalid_attach_resp.json()["detail"] == "Paketet innehåller en kurs som inte är publicerad"

        attach_resp = await async_client.post(
            f"/api/teachers/course-bundles/{bundle_id}/courses",
            headers=_auth(teacher_token),
            json={"course_id": course_three, "position": 2},
        )
        assert attach_resp.status_code == 200, attach_resp.text
        attached_courses = attach_resp.json()["courses"]
        assert [item["course_id"] for item in attached_courses] == [
            course_two,
            course_three,
            course_one,
        ]
        assert [item["position"] for item in attached_courses] == [1, 2, 3]

        checkout_resp = await async_client.post(
            f"/api/course-bundles/{bundle_id}/checkout-session",
            headers=_auth(student_token),
        )
        assert checkout_resp.status_code == 201, checkout_resp.text
        payload = checkout_resp.json()
        assert payload["url"] == stripe_session_url
        assert payload["session_id"] == stripe_session_id
        assert payload["order_id"]
        assert captured_session["success_url"] == f"https://checkout.test/success?purchase_order_id={captured_session['client_reference_id']}"
        assert captured_session["cancel_url"] == f"https://checkout.test/cancel?purchase_order_id={captured_session['client_reference_id']}"
        assert "ui_mode" not in captured_session
        assert captured_session.get("locale") == "sv"
        metadata = captured_session.get("metadata") or {}
        assert metadata.get("bundle_id") == bundle_id
        assert metadata.get("checkout_type") == "bundle"
        assert metadata.get("order_id") == payload["order_id"]
        assert "course_ids" not in metadata
        assert "course_slugs" not in metadata
        assert "price_id" not in metadata
        assert "user_id" not in metadata
        assert captured_session["client_reference_id"] == payload["order_id"]
        assert str(captured_session["idempotency_key"]).startswith(
            f"aveli:checkout_order:v1:test:bundle:{payload['order_id']}:"
        )

        retry_resp = await async_client.post(
            f"/api/course-bundles/{bundle_id}/checkout-session",
            headers=_auth(student_token),
        )
        assert retry_resp.status_code == 201, retry_resp.text
        assert retry_resp.json() == payload
        assert session_calls == 1
        assert retrieved == [stripe_session_id]
        assert await _count_bundle_orders_for_user(str(student_id), bundle_id) == 1

        order = await repositories.get_order(payload["order_id"])
        assert order is not None
        assert order["status"] == "pending"
        assert order["order_type"] == "bundle"
        assert str(order["bundle_id"]) == bundle_id
        assert order["course_id"] is None
        assert order["amount_cents"] == 2790
        assert order["currency"] == "sek"
        assert order["metadata"]["checkout_type"] == "bundle"
        assert order["metadata"]["bundle_id"] == bundle_id
        assert order["metadata"]["price_id"] == captured_session["line_items"][0]["price"]
        assert order["metadata"]["bundle_snapshot_signature"]
        assert order["metadata"]["stripe_checkout_url"] == stripe_session_url
        assert order["metadata"]["idempotency_key_hash"]
        assert "aveli:checkout_order" not in str(order["metadata"])

        snapshot_rows = await _list_bundle_order_courses(payload["order_id"])
        assert [row["course_id"] for row in snapshot_rows] == [
            course_two,
            course_three,
            course_one,
        ]
        assert [row["position"] for row in snapshot_rows] == [1, 2, 3]

        live_change_resp = await async_client.patch(
            f"/api/teachers/course-bundles/{bundle_id}",
            headers=_auth(teacher_token),
            json={"course_ids": [course_one, course_two]},
        )
        assert live_change_resp.status_code == 200, live_change_resp.text
        unchanged_snapshot_rows = await _list_bundle_order_courses(payload["order_id"])
        assert [row["course_id"] for row in unchanged_snapshot_rows] == [
            course_two,
            course_three,
            course_one,
        ]
        assert [row["position"] for row in unchanged_snapshot_rows] == [1, 2, 3]
        assert await repositories.get_membership(str(student_id)) is None
    finally:
        if bundle_id:
            await _cleanup_bundle(bundle_id)
        if course_one:
            await _cleanup_course(course_one)
        if course_two:
            await _cleanup_course(course_two)
        if course_three:
            await _cleanup_course(course_three)
        if course_bad:
            await _cleanup_course(course_bad)
        await _cleanup_user(str(teacher_id))
        await _cleanup_user(str(student_id))


# --- DRIFT_T5_20261012: the bundle webhook path against the real database --
#
# The unit tests in test_stripe_webhook_bundle_fulfillment.py prove the paid
# gate with fakes. These tests prove the whole sequence on real rows: a bundle
# order created through the API, Stripe faked, every webhook delivery through
# the real route, every outcome read back from app.orders, app.payments,
# app.course_enrollments, app.notifications and app.billing_logs.

_T5_PENDING_STEP = "checkout_session_payment_pending"


def _t5_install_webhook_construct(monkeypatch) -> None:
    monkeypatch.setattr(settings, "stripe_test_webhook_secret", "whsec_test")

    def fake_construct_event(payload, sig_header, secret):
        assert sig_header == "sig_test"
        assert secret == "whsec_test"
        body = json.loads(payload)
        return {
            "id": body.get("event_id"),
            "type": body["event_type"],
            "data": {"object": body["object"]},
        }

    monkeypatch.setattr('app.stripe_client_facade.Webhook.construct_event', fake_construct_event)


async def _t5_bundle_world(async_client, monkeypatch, *, prefix: str) -> dict:
    """Teacher, two sellable courses, one bundle and one created bundle
    checkout: real app.orders and app.bundle_order_courses rows, Stripe
    faked, the webhook construct faked. Cleaned up with `_t5_bundle_cleanup`."""
    _set_stripe_test_env(monkeypatch)
    _t5_install_webhook_construct(monkeypatch)
    world: dict = {
        "teacher_id": None,
        "student_id": None,
        "course_ids": [],
        "bundle_id": None,
    }
    session_id = f"cs_t5_bundle_{uuid.uuid4().hex}"
    payment_intent = f"pi_t5_bundle_{uuid.uuid4().hex}"
    stripe_prices: dict[str, dict[str, object]] = {}
    world["stripe_says"] = {}
    world["stripe_unreachable"] = False
    world["session_create_requests"] = []

    def fake_product_create(**kwargs):
        return {"id": f"prod_t5_{uuid.uuid4().hex}"}

    def fake_price_create(**kwargs):
        price_id = f"price_t5_{uuid.uuid4().hex}"
        stripe_prices[price_id] = {
            "id": price_id,
            "product": kwargs["product"],
            "unit_amount": kwargs["unit_amount"],
            "currency": kwargs["currency"],
            "active": True,
        }
        return stripe_prices[price_id]

    def fake_price_retrieve(price_id, *, api_key):
        assert api_key == "sk_test_value"
        return stripe_prices[price_id]

    def fake_customer_create(**kwargs):
        return {"id": f"cus_t5_bundle_{uuid.uuid4().hex}"}

    def fake_session_create(**kwargs):
        world["session_requests"] = world.get("session_requests", 0) + 1
        world["session_create_requests"].append(kwargs)
        # The first session carries the world's ids; a replacement gets its own.
        if world["session_requests"] == 1:
            new_id, new_pi = session_id, payment_intent
        else:
            new_id = f"cs_t5_bundle_{uuid.uuid4().hex}"
            # Checkout creates the intent lazily on newer API versions; a
            # replacement without one must not inherit the dead session's.
            new_pi = (
                None
                if world.get("replacement_without_payment_intent")
                else f"pi_t5_bundle_{uuid.uuid4().hex}"
            )
        world["stripe_says"][new_id] = {
            "id": new_id,
            "status": "open",
            "payment_status": "unpaid",
            "url": f"https://stripe.test/{new_id}",
            "payment_intent": new_pi,
            "client_reference_id": kwargs.get("client_reference_id"),
        }
        return {
            "id": new_id,
            "url": f"https://stripe.test/{new_id}",
            "payment_intent": new_pi,
        }

    def fake_session_retrieve(requested_id, *, api_key):
        import stripe as stripe_sdk

        assert api_key == "sk_test_value"
        world.setdefault("retrieved", []).append(requested_id)
        if world["stripe_unreachable"]:
            raise stripe_sdk.error.APIConnectionError("synthetic outage")
        return dict(world["stripe_says"][requested_id])

    monkeypatch.setattr('app.stripe_client_facade.Product.create', fake_product_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.create', fake_price_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.retrieve', fake_price_retrieve)
    monkeypatch.setattr('app.stripe_client_facade.Customer.create', fake_customer_create)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.create', fake_session_create)
    monkeypatch.setattr('app.stripe_client_facade.checkout.Session.retrieve', fake_session_retrieve)
    monkeypatch.setattr(settings, "checkout_success_url", "https://checkout.test/success")
    monkeypatch.setattr(settings, "checkout_cancel_url", "https://checkout.test/cancel")

    try:
        teacher_email = f"t5-{prefix}-teacher-{uuid.uuid4().hex[:8]}@example.com"
        _, _, teacher_id = await _register_user(async_client, teacher_email, "Passw0rd!", "Teacher")
        world["teacher_id"] = str(teacher_id)
        await _promote_to_teacher(str(teacher_id))
        teacher_token = await _login_user(async_client, teacher_email, "Passw0rd!")
        world["teacher_token"] = teacher_token
        student_token, _, student_id = await _register_user(
            async_client, f"t5-{prefix}-student-{uuid.uuid4().hex[:8]}@example.com", "Passw0rd!", "Student"
        )
        world["student_id"] = str(student_id)
        world["student_token"] = student_token

        for price in (1500, 1200):
            course_id = await _create_course(
                async_client, teacher_token, f"t5-{prefix}-{uuid.uuid4().hex[:8]}", price
            )
            world["course_ids"].append(course_id)
            await _set_course_bundle_eligibility(course_id)

        create_resp = await async_client.post(
            "/api/teachers/course-bundles",
            headers=_auth(teacher_token),
            json={
                "title": "T5 paket",
                "price_amount_cents": 2490,
                "course_ids": list(world["course_ids"]),
            },
        )
        assert create_resp.status_code == 201, create_resp.text
        world["bundle_id"] = create_resp.json()["id"]

        checkout_resp = await async_client.post(
            f"/api/course-bundles/{world['bundle_id']}/checkout-session",
            headers=_auth(student_token),
        )
        assert checkout_resp.status_code == 201, checkout_resp.text
        payload = checkout_resp.json()
        assert payload["session_id"] == session_id
        world["session_id"] = session_id
        world["order_id"] = payload["order_id"]
        world["payment_intent"] = payment_intent
        world["amount_cents"] = 2490
    except BaseException:
        await _t5_bundle_cleanup(world)
        raise
    return world


async def _t5_bundle_cleanup(world: dict) -> None:
    if world.get("bundle_id"):
        await _cleanup_bundle(world["bundle_id"])
    for course_id in world.get("course_ids") or []:
        await _cleanup_course(course_id)
    if world.get("teacher_id"):
        await _cleanup_user(world["teacher_id"])
    if world.get("student_id"):
        await _cleanup_user(world["student_id"])


_T5_ABSENT = object()


async def _t5_bundle_event(
    async_client, world: dict, *, event_type: str, event_id: str, **session_fields
):
    """One event through the real webhook route for the world's session, as
    Stripe reports a settled card payment unless a keyword says otherwise."""
    session: dict = {
        "id": world["session_id"],
        "mode": "payment",
        "status": "complete",
        "payment_status": "paid",
        "metadata": {
            "order_id": world["order_id"],
            "bundle_id": world["bundle_id"],
            "checkout_type": "bundle",
        },
        "client_reference_id": world["order_id"],
        "customer": "cus_t5_bundle_webhook",
        "payment_intent": world["payment_intent"],
        "amount_total": world["amount_cents"],
        "currency": "sek",
    }
    for key, value in session_fields.items():
        if value is _T5_ABSENT:
            session.pop(key, None)
        else:
            session[key] = value
    return await async_client.post(
        "/api/stripe/webhook",
        content=json.dumps({"event_id": event_id, "event_type": event_type, "object": session}),
        headers={"stripe-signature": "sig_test"},
    )


async def _t5_bundle_state(world: dict) -> tuple[str, int, int, int]:
    """(order status, paid payment rows, enrollment rows over the bundle's
    courses, welcome notification rows for the order)."""
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute("SELECT status FROM app.orders WHERE id = %s", (world["order_id"],))
            status_row = await cur.fetchone()
            await cur.execute(
                "SELECT count(*) FROM app.payments WHERE order_id = %s AND status = 'paid'",
                (world["order_id"],),
            )
            payments = (await cur.fetchone())[0]
            await cur.execute(
                """
                SELECT count(*)
                  FROM app.course_enrollments
                 WHERE user_id = %s
                   AND course_id = ANY(%s::uuid[])
                   AND source = 'purchase'
                """,
                (world["student_id"], list(world["course_ids"])),
            )
            enrollments = (await cur.fetchone())[0]
            await cur.execute(
                "SELECT count(*) FROM app.notifications WHERE dedup_key = %s",
                (f"welcome_email:course:{world['order_id']}",),
            )
            notifications = (await cur.fetchone())[0]
    assert status_row is not None
    return (str(status_row[0]), int(payments), int(enrollments), int(notifications))


async def _t5_pending_log_count(order_id: str) -> int:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "SELECT count(*) FROM app.billing_logs WHERE step = %s AND info ->> 'order_id' = %s",
                (_T5_PENDING_STEP, order_id),
            )
            row = await cur.fetchone()
    return int(row[0])


async def _t5_payment_event_completed(event_id: str) -> bool:
    async with db.pool.connection() as conn:  # type: ignore[attr-defined]
        async with conn.cursor() as cur:  # type: ignore[attr-defined]
            await cur.execute(
                "SELECT metadata ->> 'status' FROM app.payment_events WHERE event_id = %s",
                (event_id,),
            )
            row = await cur.fetchone()
    return bool(row and row[0] == "completed")


async def test_t5_bundle_completed_session_with_unpaid_payment_is_not_settled(
    async_client, monkeypatch
):
    """FALSIFICATION TEST (DRIFT_T5, real database): a `checkout.session.completed`
    event whose session says `status=complete, payment_status=unpaid` must not
    mark the bundle order paid, record a payment, enroll the buyer or queue the
    welcome e-mail. The pre-change code does all four from that event alone."""
    world = await _t5_bundle_world(async_client, monkeypatch, prefix="unpaid")
    try:
        event_id = f"evt_t5_bundle_unpaid_{uuid.uuid4().hex}"
        response = await _t5_bundle_event(
            async_client,
            world,
            event_type="checkout.session.completed",
            event_id=event_id,
            payment_status="unpaid",
        )
        assert response.status_code == 200, response.text
        assert await _t5_bundle_state(world) == ("pending", 0, 0, 0)
        assert await _t5_payment_event_completed(event_id)
        assert await _t5_pending_log_count(world["order_id"]) == 1
    finally:
        await _t5_bundle_cleanup(world)


async def test_t5_bundle_unpaid_completion_then_only_a_paid_event_settles_once(
    async_client, monkeypatch
):
    """REGRESSION GUARD (DRIFT_T5, real database): the delayed-payment sequence
    for a bundle. The unpaid completion is acknowledged and logged; the buyer's
    retry creates no second order; the acknowledged event can be re-delivered
    without effect; the later paid event (its own id) settles exactly once,
    enrolls both courses and queues one welcome e-mail; replays in either order
    change nothing."""
    world = await _t5_bundle_world(async_client, monkeypatch, prefix="delayed")
    try:
        unpaid_event = f"evt_t5_bundle_unpaid_{uuid.uuid4().hex}"
        paid_event = f"evt_t5_bundle_paid_{uuid.uuid4().hex}"

        first = await _t5_bundle_event(
            async_client,
            world,
            event_type="checkout.session.completed",
            event_id=unpaid_event,
            payment_status="unpaid",
        )
        assert first.status_code == 200, first.text
        assert await _t5_bundle_state(world) == ("pending", 0, 0, 0)
        assert await _t5_payment_event_completed(unpaid_event)
        assert await _t5_pending_log_count(world["order_id"]) == 1

        # The buyer comes back while Stripe still says the session is complete
        # but unpaid: told the payment is being processed, no new payment, no
        # second order, nothing settled.
        world["stripe_says"][world["session_id"]].update(status="complete", payment_status="unpaid")
        again = await async_client.post(
            f"/api/course-bundles/{world['bundle_id']}/checkout-session",
            headers=_auth(world["student_token"]),
        )
        assert again.status_code == 409, again.text
        assert again.json() == {
            "status": "error",
            "error_code": course_bundles_service.BUNDLE_CHECKOUT_PAYMENT_PROCESSING,
            "message": course_bundles_service.BUNDLE_PAYMENT_PROCESSING_DETAIL,
        }
        assert world["session_requests"] == 1
        assert await _count_bundle_orders_for_user(world["student_id"], world["bundle_id"]) == 1
        assert await _t5_bundle_state(world) == ("pending", 0, 0, 0)

        replay = await _t5_bundle_event(
            async_client,
            world,
            event_type="checkout.session.completed",
            event_id=unpaid_event,
            payment_status="unpaid",
        )
        assert replay.status_code == 200, replay.text
        assert await _t5_bundle_state(world) == ("pending", 0, 0, 0)

        paid = await _t5_bundle_event(
            async_client,
            world,
            event_type="checkout.session.async_payment_succeeded",
            event_id=paid_event,
        )
        assert paid.status_code == 200, paid.text
        assert await _t5_bundle_state(world) == ("paid", 1, 2, 1)
        assert await _t5_payment_event_completed(paid_event)
        order = await repositories.get_order(world["order_id"])
        assert order["stripe_payment_intent"] == world["payment_intent"]

        for event_type, event_id, fields in (
            ("checkout.session.async_payment_succeeded", paid_event, {}),
            ("checkout.session.completed", unpaid_event, {"payment_status": "unpaid"}),
            ("checkout.session.completed", f"evt_t5_bundle_late_{uuid.uuid4().hex}", {}),
        ):
            replayed = await _t5_bundle_event(
                async_client, world, event_type=event_type, event_id=event_id, **fields
            )
            assert replayed.status_code == 200, replayed.text
            assert await _t5_bundle_state(world) == ("paid", 1, 2, 1)
    finally:
        await _t5_bundle_cleanup(world)


async def test_t5_bundle_concurrent_paid_events_settle_once_under_the_row_lock(
    async_client, monkeypatch
):
    """REGRESSION GUARD (DRIFT_T5, real database): `checkout.session.completed`
    and `checkout.session.async_payment_succeeded`, both paid, arrive at once
    under distinct event ids. The order row lock serializes the settlement:
    one paid payment row, two enrollments, one welcome e-mail, both deliveries
    acknowledged. Before the lock each delivery could record its own payment."""
    import asyncio

    from app.routes import stripe_webhooks

    world = await _t5_bundle_world(async_client, monkeypatch, prefix="race")
    try:
        completed_event = f"evt_t5_bundle_race_a_{uuid.uuid4().hex}"
        succeeded_event = f"evt_t5_bundle_race_b_{uuid.uuid4().hex}"
        meeting_point = asyncio.Barrier(2)
        real_resolve = stripe_webhooks._resolve_checkout_order

        async def resolve_then_meet(session, event_type, *, conn=None):
            order = await real_resolve(session, event_type, conn=conn)
            await asyncio.wait_for(meeting_point.wait(), timeout=10)
            return order

        monkeypatch.setattr(stripe_webhooks, "_resolve_checkout_order", resolve_then_meet)
        responses = await asyncio.gather(
            _t5_bundle_event(
                async_client,
                world,
                event_type="checkout.session.completed",
                event_id=completed_event,
            ),
            _t5_bundle_event(
                async_client,
                world,
                event_type="checkout.session.async_payment_succeeded",
                event_id=succeeded_event,
            ),
        )
        assert [r.status_code for r in responses] == [200, 200], [r.text for r in responses]
        assert await _t5_bundle_state(world) == ("paid", 1, 2, 1)
        assert await _t5_payment_event_completed(completed_event)
        assert await _t5_payment_event_completed(succeeded_event)
    finally:
        await _t5_bundle_cleanup(world)


@pytest.mark.parametrize("failure_point", ["before_payment_row", "after_payment_row"])
async def test_t5_bundle_settlement_rolls_back_when_the_payment_row_fails(
    async_client, monkeypatch, failure_point
):
    from app.repositories import payments as payments_repo
    from app.routes import stripe_webhooks

    world = await _t5_bundle_world(async_client, monkeypatch, prefix="rollback")
    try:
        event_id = f"evt_t5_bundle_rollback_{uuid.uuid4().hex}"
        real_record_payment = stripe_webhooks.payments_repo.record_payment
        attempts = {"count": 0}

        async def record_payment_fails_once(**kwargs):
            attempts["count"] += 1
            if attempts["count"] == 1:
                if failure_point == "after_payment_row":
                    # The payment row is on the shared connection; the rollback
                    # must undo it together with the order update.
                    await real_record_payment(**kwargs)
                raise RuntimeError("simulated payment row failure")
            return await real_record_payment(**kwargs)

        monkeypatch.setattr(payments_repo, "record_payment", record_payment_fails_once)

        failed = await _t5_bundle_event(
            async_client, world, event_type="checkout.session.completed", event_id=event_id
        )
        assert failed.status_code == 500, failed.text
        assert await _t5_bundle_state(world) == ("pending", 0, 0, 0)
        assert not await _t5_payment_event_completed(event_id)

        retried = await _t5_bundle_event(
            async_client, world, event_type="checkout.session.completed", event_id=event_id
        )
        assert retried.status_code == 200, retried.text
        assert await _t5_bundle_state(world) == ("paid", 1, 2, 1)
        assert await _t5_payment_event_completed(event_id)
        assert attempts["count"] == 2
    finally:
        await _t5_bundle_cleanup(world)


async def test_t5_bundle_fulfillment_failure_keeps_paid_truth_and_the_retry_completes(
    async_client, monkeypatch
):
    """REGRESSION GUARD (DRIFT_T5, real database): the established bundle
    contract after a settled payment. When the courses cannot be activated the
    webhook answers 500 with the bundle message, the order stays paid with its
    one payment row, the fulfillment transaction leaves no enrollment and no
    welcome e-mail behind, the event stays unacknowledged, and Stripe's retry
    of the same event id activates both courses once."""
    from app.services import welcome_email_service

    world = await _t5_bundle_world(async_client, monkeypatch, prefix="fulfil")
    try:
        event_id = f"evt_t5_bundle_fulfil_{uuid.uuid4().hex}"
        real_queue = welcome_email_service.queue_welcome_email
        calls = {"count": 0}

        async def queue_fails_once(**kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                raise RuntimeError("simulated notification queue failure")
            return await real_queue(**kwargs)

        monkeypatch.setattr(welcome_email_service, "queue_welcome_email", queue_fails_once)

        failed = await _t5_bundle_event(
            async_client, world, event_type="checkout.session.completed", event_id=event_id
        )
        assert failed.status_code == 500, failed.text
        assert failed.json()["detail"] == (
            "Betalningen är registrerad, men kurserna kunde inte aktiveras ännu."
        )
        assert await _t5_bundle_state(world) == ("paid", 1, 0, 0)
        from app.services.purchase_receipt import read_receipt
        receipt = await read_receipt(user_id=world["student_id"], order_id=world["order_id"], session_id=None)
        assert receipt.status == "pending"
        assert not await _t5_payment_event_completed(event_id)

        retried = await _t5_bundle_event(
            async_client, world, event_type="checkout.session.completed", event_id=event_id
        )
        assert retried.status_code == 200, retried.text
        assert await _t5_bundle_state(world) == ("paid", 1, 2, 1)
        assert await _t5_payment_event_completed(event_id)
        receipt = await read_receipt(user_id=world["student_id"], order_id=world["order_id"], session_id=None)
        assert receipt.status == "fulfilled" and receipt.course_slug is None
        assert calls["count"] == 2
    finally:
        await _t5_bundle_cleanup(world)


async def test_t5_bundle_async_payment_failed_marks_the_pending_order(
    async_client, monkeypatch
):
    world = await _t5_bundle_world(async_client, monkeypatch, prefix="failed")
    try:
        failed_event = f"evt_t5_bundle_failed_{uuid.uuid4().hex}"
        failed = await _t5_bundle_event(
            async_client,
            world,
            event_type="checkout.session.async_payment_failed",
            event_id=failed_event,
            payment_status="unpaid",
        )
        assert failed.status_code == 200, failed.text
        order = await repositories.get_order(world["order_id"])
        assert order["status"] == "pending"
        assert "checkout_session_failed" in order["metadata"], order["metadata"]
        record = order["metadata"]["checkout_session_failed"]
        assert record["session_id"] == world["session_id"]
        assert record["event_type"] == "checkout.session.async_payment_failed"
        assert record["event_id"] == failed_event
        assert await _t5_bundle_state(world) == ("pending", 0, 0, 0)

        replayed = await _t5_bundle_event(
            async_client,
            world,
            event_type="checkout.session.async_payment_failed",
            event_id=failed_event,
            payment_status="unpaid",
        )
        assert replayed.status_code == 200, replayed.text
        order = await repositories.get_order(world["order_id"])
        assert order["metadata"]["checkout_session_failed"]["session_id"] == world["session_id"]

        unpaid_event = f"evt_t5_bundle_unpaid_{uuid.uuid4().hex}"
        unpaid = await _t5_bundle_event(
            async_client,
            world,
            event_type="checkout.session.completed",
            event_id=unpaid_event,
            payment_status="unpaid",
        )
        assert unpaid.status_code == 200, unpaid.text
        order = await repositories.get_order(world["order_id"])
        assert order["status"] == "pending"
        assert order["metadata"]["checkout_session_failed"]["event_id"] == failed_event

        paid_event = f"evt_t5_bundle_paid_{uuid.uuid4().hex}"
        paid = await _t5_bundle_event(
            async_client,
            world,
            event_type="checkout.session.async_payment_succeeded",
            event_id=paid_event,
        )
        assert paid.status_code == 200, paid.text
        assert await _t5_bundle_state(world) == ("paid", 1, 2, 1)
        late_failure = await _t5_bundle_event(
            async_client,
            world,
            event_type="checkout.session.async_payment_failed",
            event_id=f"evt_t5_bundle_failed_late_{uuid.uuid4().hex}",
            payment_status="unpaid",
        )
        assert late_failure.status_code == 200, late_failure.text
        assert await _t5_bundle_state(world) == ("paid", 1, 2, 1)
    finally:
        await _t5_bundle_cleanup(world)


# --- DRIFT_T5_20261012 (revision 3): the saved bundle session on Stripe's word
#
# The legacy bundle checkout now follows the course checkout's principles:
# a payment in progress gets a clear waiting answer and no new payment; a
# verified failed or expired unpaid session is replaced when the buyer comes
# back, after the ordinary purchasability checks; an already paid order, or
# an unclear state at Stripe, never opens a checkout that could charge twice.


async def _post_bundle_checkout(async_client, world: dict):
    return await async_client.post(
        f"/api/course-bundles/{world['bundle_id']}/checkout-session",
        headers=_auth(world["student_token"]),
    )


async def test_bundle_checkout_does_not_ask_stripe_without_a_saved_session(async_client, monkeypatch):
    """REGRESSION GUARD (DRIFT_T5): the first checkout creates one session and
    retrieves nothing; there is nothing to resume yet."""
    world = await _t5_bundle_world(async_client, monkeypatch, prefix="first")
    try:
        assert world["session_requests"] == 1
        assert world.get("retrieved", []) == []
    finally:
        await _t5_bundle_cleanup(world)


@pytest.mark.parametrize(
    "word",
    [
        "open",
        "expired",
        "complete_paid",
        "complete_unpaid",
        "complete_no_payment_required",
        "unreachable",
        "another_order",
    ],
)
async def test_bundle_checkout_hands_out_a_saved_link_only_on_stripes_word(
    async_client, monkeypatch, word
):
    world = await _t5_bundle_world(async_client, monkeypatch, prefix=f"word-{word}")
    try:
        first_session = world["session_id"]
        first_key = world["session_create_requests"][0]["idempotency_key"]
        says = world["stripe_says"][first_session]
        if word == "expired":
            says.update(status="expired", url=None)
            world["replacement_without_payment_intent"] = True
        elif word == "complete_paid":
            says.update(status="complete", payment_status="paid")
        elif word == "complete_unpaid":
            says.update(status="complete", payment_status="unpaid")
        elif word == "complete_no_payment_required":
            says.update(status="complete", payment_status="no_payment_required")
        elif word == "unreachable":
            world["stripe_unreachable"] = True
        elif word == "another_order":
            says["client_reference_id"] = str(uuid.uuid4())

        second = await _post_bundle_checkout(async_client, world)

        assert world["retrieved"] == [first_session]
        order = await repositories.get_order(world["order_id"])
        assert order["status"] == "pending"
        assert await _count_bundle_orders_for_user(world["student_id"], world["bundle_id"]) == 1
        if word == "open":
            assert second.status_code == 201, second.text
            assert second.json()["session_id"] == first_session
            assert second.json()["order_id"] == world["order_id"]
            assert world["session_requests"] == 1
            return
        if word == "expired":
            assert second.status_code == 201, second.text
            payload = second.json()
            assert payload["order_id"] == world["order_id"]
            assert payload["session_id"] != first_session
            assert payload["url"] == f"https://stripe.test/{payload['session_id']}"
            assert world["session_requests"] == 2
            second_request = world["session_create_requests"][1]
            assert second_request["idempotency_key"] != first_key
            assert second_request["idempotency_key"].startswith(
                f"aveli:checkout_order:v1:test:bundle:{world['order_id']}:"
            )
            assert second_request["metadata"] == {
                "order_id": world["order_id"],
                "bundle_id": world["bundle_id"],
                "checkout_type": "bundle",
            }
            assert second_request["client_reference_id"] == world["order_id"]
            assert order["stripe_checkout_id"] == payload["session_id"]
            assert order["metadata"]["stripe_checkout_url"] == payload["url"]
            assert order["metadata"]["replaced_stripe_checkout_id"] == first_session
            # The replacement came without an intent; the dead session's one
            # is off the order (a late payment_intent.canceled for it must not
            # resolve this order) and kept in the metadata for the record.
            assert order["stripe_payment_intent"] is None
            assert order["metadata"]["replaced_stripe_payment_intent"] == says["payment_intent"]
            snapshot = await _list_bundle_order_courses(world["order_id"])
            assert [row["course_id"] for row in snapshot] == list(world["course_ids"])
            return
        assert world["session_requests"] == 1
        assert order["stripe_checkout_id"] == first_session
        if word in ("complete_paid", "complete_unpaid", "complete_no_payment_required"):
            assert second.status_code == 409, second.text
            assert second.json() == {
                "status": "error",
                "error_code": course_bundles_service.BUNDLE_CHECKOUT_PAYMENT_PROCESSING,
                "message": course_bundles_service.BUNDLE_PAYMENT_PROCESSING_DETAIL,
            }
        elif word == "unreachable":
            assert second.status_code == 502, second.text
            assert second.json() == {
                "status": "error",
                "error_code": course_bundles_service.BUNDLE_CHECKOUT_SESSION_UNVERIFIED,
                "message": checkout_service.SESSION_UNVERIFIED_DETAIL,
            }
        else:
            assert second.status_code == 409, second.text
            assert second.json()["detail"] == "Stripe-sessionen kan inte återupptas"
    finally:
        await _t5_bundle_cleanup(world)


async def test_bundle_checkout_async_payment_failed_lets_the_buyer_start_again(
    async_client, monkeypatch
):
    world = await _t5_bundle_world(async_client, monkeypatch, prefix="again")
    try:
        first_session = world["session_id"]
        world["stripe_says"][first_session].update(status="complete", payment_status="unpaid")

        processing = await _post_bundle_checkout(async_client, world)
        assert processing.status_code == 409, processing.text
        assert processing.json()["error_code"] == course_bundles_service.BUNDLE_CHECKOUT_PAYMENT_PROCESSING
        assert world["session_requests"] == 1

        failed = await _t5_bundle_event(
            async_client,
            world,
            event_type="checkout.session.async_payment_failed",
            event_id=f"evt_t5_bundle_failed_{uuid.uuid4().hex}",
            payment_status="unpaid",
        )
        assert failed.status_code == 200, failed.text
        order = await repositories.get_order(world["order_id"])
        assert order["status"] == "pending"
        assert order["metadata"]["checkout_session_failed"]["session_id"] == first_session

        again = await _post_bundle_checkout(async_client, world)
        assert again.status_code == 201, again.text
        payload = again.json()
        assert payload["order_id"] == world["order_id"]
        assert payload["session_id"] != first_session
        assert world["session_requests"] == 2
        order = await repositories.get_order(world["order_id"])
        assert order["status"] == "pending"
        assert order["stripe_checkout_id"] == payload["session_id"]
        assert order["metadata"]["replaced_stripe_checkout_id"] == first_session
        assert await _count_bundle_orders_for_user(world["student_id"], world["bundle_id"]) == 1
        assert await _t5_bundle_state(world) == ("pending", 0, 0, 0)

        new_session = payload["session_id"]
        new_payment_intent = world["stripe_says"][new_session]["payment_intent"]
        paid = await _t5_bundle_event(
            async_client,
            world,
            event_type="checkout.session.async_payment_succeeded",
            event_id=f"evt_t5_bundle_paid_{uuid.uuid4().hex}",
            id=new_session,
            payment_intent=new_payment_intent,
        )
        assert paid.status_code == 200, paid.text
        assert await _t5_bundle_state(world) == ("paid", 1, 2, 1)
        order = await repositories.get_order(world["order_id"])
        assert order["stripe_payment_intent"] == new_payment_intent

        stale = await _t5_bundle_event(
            async_client,
            world,
            event_type="checkout.session.async_payment_succeeded",
            event_id=f"evt_t5_bundle_stale_{uuid.uuid4().hex}",
        )
        assert stale.status_code == 400, stale.text
        # The resolver refuses a session that no longer names the order before
        # the validator runs; the claim is released and nothing is written.
        assert stale.json()["detail"] == "Checkout-sessionens orderkoppling är ogiltig"
        assert await _t5_bundle_state(world) == ("paid", 1, 2, 1)
    finally:
        await _t5_bundle_cleanup(world)


async def test_bundle_checkout_refuses_an_already_purchased_bundle(async_client, monkeypatch):
    """REGRESSION GUARD (DRIFT_T5): a buyer who already paid for the bundle
    gets no new checkout, no new order and no Stripe round trip."""
    world = await _t5_bundle_world(async_client, monkeypatch, prefix="owned")
    try:
        paid = await _t5_bundle_event(
            async_client,
            world,
            event_type="checkout.session.completed",
            event_id=f"evt_t5_bundle_owned_{uuid.uuid4().hex}",
        )
        assert paid.status_code == 200, paid.text
        assert await _t5_bundle_state(world) == ("paid", 1, 2, 1)
        retrieved_before = list(world.get("retrieved", []))

        again = await _post_bundle_checkout(async_client, world)

        assert again.status_code == 409, again.text
        assert again.json() == {
            "status": "error",
            "error_code": course_bundles_service.BUNDLE_CHECKOUT_ALREADY_OWNED,
            "message": course_bundles_service.BUNDLE_ALREADY_OWNED_DETAIL,
        }
        assert world.get("retrieved", []) == retrieved_before
        assert world["session_requests"] == 1
        assert await _count_bundle_orders_for_user(world["student_id"], world["bundle_id"]) == 1
    finally:
        await _t5_bundle_cleanup(world)


async def test_bundle_checkout_paid_order_with_failed_fulfillment_is_refused_not_resold(
    async_client, monkeypatch
):
    from app.services import welcome_email_service

    world = await _t5_bundle_world(async_client, monkeypatch, prefix="owned-retry")
    try:
        event_id = f"evt_t5_bundle_owned_retry_{uuid.uuid4().hex}"
        real_queue = welcome_email_service.queue_welcome_email
        calls = {"count": 0}

        async def queue_fails_once(**kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                raise RuntimeError("simulated notification queue failure")
            return await real_queue(**kwargs)

        monkeypatch.setattr(welcome_email_service, "queue_welcome_email", queue_fails_once)
        failed = await _t5_bundle_event(
            async_client, world, event_type="checkout.session.completed", event_id=event_id
        )
        assert failed.status_code == 500, failed.text
        assert await _t5_bundle_state(world) == ("paid", 1, 0, 0)

        again = await _post_bundle_checkout(async_client, world)
        assert again.status_code == 409, again.text
        assert again.json()["error_code"] == course_bundles_service.BUNDLE_CHECKOUT_DELIVERY_PENDING
        assert world["session_requests"] == 1

        retried = await _t5_bundle_event(
            async_client, world, event_type="checkout.session.completed", event_id=event_id
        )
        assert retried.status_code == 200, retried.text
        assert await _t5_bundle_state(world) == ("paid", 1, 2, 1)
    finally:
        await _t5_bundle_cleanup(world)


async def test_bundle_owned_gate_reads_enrollments_for_every_course(monkeypatch):
    """REGRESSION GUARD: canonical entry access, not raw existence, blocks repurchase."""
    from unittest.mock import AsyncMock

    service = course_bundles_service
    snapshot = [{"course_id": "c-1", "position": 1}, {"course_id": "c-2", "position": 2}]
    monkeypatch.setattr(service.repositories, "list_paid_bundle_orders", AsyncMock(return_value=[]))
    async def entry_access(*args):
        return await service.courses_repo.list_course_enrollments_for_courses(*args)
    monkeypatch.setattr(service.courses_repo, "list_course_entry_enrollments", entry_access)

    monkeypatch.setattr(
        service.courses_repo,
        "list_course_enrollments_for_courses",
        AsyncMock(return_value={"c-1": {"source": "purchase"}, "c-2": {"source": "purchase"}}),
    )
    with pytest.raises(checkout_service.CourseCheckoutRefusal) as refusal:
        await service._refuse_if_bundle_already_owned("u-1", "b-1", snapshot)
    assert refusal.value.status_code == 409
    assert refusal.value.error_code == service.BUNDLE_CHECKOUT_ALREADY_OWNED

    monkeypatch.setattr(
        service.courses_repo,
        "list_course_enrollments_for_courses",
        AsyncMock(return_value={"c-1": {"source": "purchase"}}),
    )
    await service._refuse_if_bundle_already_owned("u-1", "b-1", snapshot)

    monkeypatch.setattr(
        service.courses_repo,
        "list_course_enrollments_for_courses",
        AsyncMock(return_value={"c-1": {"source": "purchase"}, "c-2": {"source": "invitation"}}),
    )
    with pytest.raises(checkout_service.CourseCheckoutRefusal):
        await service._refuse_if_bundle_already_owned("u-1", "b-1", snapshot)

    monkeypatch.setattr(
        service.courses_repo, "list_course_enrollments_for_courses", AsyncMock(return_value={})
    )
    monkeypatch.setattr(service.repositories, "list_paid_bundle_orders", AsyncMock(return_value=[{"id": "o-1"}]))
    monkeypatch.setattr(service.repositories, "list_bundle_order_courses", AsyncMock(return_value=snapshot))
    with pytest.raises(checkout_service.CourseCheckoutRefusal):
        await service._refuse_if_bundle_already_owned("u-1", "b-1", snapshot)


async def test_bundle_checkout_marker_of_the_replaced_session_never_replaces_the_new_one(
    async_client, monkeypatch
):
    """REGRESSION GUARD (DRIFT_T5): the failure marker names the session it
    was written for. After that session was replaced, the new session's own
    delayed payment (complete, still unpaid, no event yet) is a payment being
    processed: the stale marker must not replace it a second time."""
    world = await _t5_bundle_world(async_client, monkeypatch, prefix="stale-marker")
    try:
        first_session = world["session_id"]
        world["stripe_says"][first_session].update(status="complete", payment_status="unpaid")
        failed = await _t5_bundle_event(
            async_client,
            world,
            event_type="checkout.session.async_payment_failed",
            event_id=f"evt_t5_bundle_failed_{uuid.uuid4().hex}",
            payment_status="unpaid",
        )
        assert failed.status_code == 200, failed.text

        again = await _post_bundle_checkout(async_client, world)
        assert again.status_code == 201, again.text
        new_session = again.json()["session_id"]
        assert new_session != first_session
        order = await repositories.get_order(world["order_id"])
        assert order["metadata"]["checkout_session_failed"]["session_id"] == first_session
        assert order["stripe_payment_intent"] == world["stripe_says"][new_session]["payment_intent"]

        world["stripe_says"][new_session].update(status="complete", payment_status="unpaid")
        third = await _post_bundle_checkout(async_client, world)
        assert third.status_code == 409, third.text
        assert third.json()["error_code"] == course_bundles_service.BUNDLE_CHECKOUT_PAYMENT_PROCESSING
        assert world["session_requests"] == 2
        assert world["retrieved"][-1] == new_session
        order = await repositories.get_order(world["order_id"])
        assert order["status"] == "pending"
        assert order["stripe_checkout_id"] == new_session
        assert await _t5_bundle_state(world) == ("pending", 0, 0, 0)
    finally:
        await _t5_bundle_cleanup(world)


async def test_bundle_checkout_rechecks_the_paid_truth_after_the_order_lookup(monkeypatch):
    from unittest.mock import AsyncMock, Mock

    service = course_bundles_service
    bundle_id, teacher_id = str(uuid.uuid4()), str(uuid.uuid4())
    bundle = {
        "title": "Paket vid samtidig betalning",
        "teacher_id": teacher_id,
        "price_amount_cents": 19900,
        "stripe_product_id": "prod_t5_race",
        "active_stripe_price_id": "price_t5_race",
        "sellable": True,
    }
    courses = [
        {
            "course_id": str(uuid.uuid4()),
            "position": position,
            "teacher_id": teacher_id,
            "content_ready": True,
            "visibility": "public",
            "sellable": True,
        }
        for position in (1, 2)
    ]
    monkeypatch.setattr(
        service,
        "_require_stripe",
        lambda: service.stripe_mode.StripeContext(
            secret_key="sk_test_t5_race",
            secret_source="unit_test",
            mode=service.stripe_mode.StripeMode.test,
        ),
    )
    monkeypatch.setattr(service, "_ensure_customer_id", AsyncMock(return_value="cus_t5_race"))
    monkeypatch.setattr(service.bundle_repo, "get_bundle_mapping_subject", AsyncMock(return_value=bundle))
    monkeypatch.setattr(service.bundle_repo, "list_bundle_checkout_courses", AsyncMock(return_value=courses))
    monkeypatch.setattr(
        service.courses_repo, "list_course_enrollments_for_courses", AsyncMock(return_value={})
    )
    # The gate sees no paid order; by the time the lookup returned, the
    # webhook had settled the buyer's earlier order.
    paid_truth = AsyncMock(side_effect=[[], [{"id": str(uuid.uuid4()), "status": "paid"}]])
    monkeypatch.setattr(service.repositories, "list_paid_bundle_orders", paid_truth)
    monkeypatch.setattr(service.repositories, "list_bundle_order_courses", AsyncMock(return_value=courses))
    monkeypatch.setattr(service.courses_repo, "list_course_entry_enrollments", AsyncMock(return_value={}))
    fresh_order = {"id": str(uuid.uuid4()), "metadata": {}, "stripe_checkout_id": None}
    monkeypatch.setattr(
        service.repositories,
        "get_or_create_pending_bundle_checkout_order",
        AsyncMock(return_value=fresh_order),
    )
    reference = AsyncMock()
    monkeypatch.setattr(service.repositories, "set_order_checkout_reference", reference)
    create = Mock(side_effect=AssertionError("no session may be created for a paid bundle"))
    monkeypatch.setattr(service.stripe.checkout.Session, "create", create)
    retrieve = Mock(side_effect=AssertionError("there is no saved session to ask Stripe about"))
    monkeypatch.setattr(service.stripe.checkout.Session, "retrieve", retrieve)

    with pytest.raises(checkout_service.CourseCheckoutRefusal) as refusal:
        await service.create_checkout_session(
            {"id": str(uuid.uuid4()), "email": "race@example.test"}, bundle_id
        )

    assert refusal.value.status_code == 409
    assert refusal.value.error_code == service.BUNDLE_CHECKOUT_DELIVERY_PENDING
    assert paid_truth.await_count == 2
    create.assert_not_called()
    retrieve.assert_not_called()
    reference.assert_not_awaited()


@pytest.mark.parametrize(
    "case,expected_code",
    [
        ("wrong_source", "bundle_checkout_access_review"),
        ("missing_snapshot", "bundle_checkout_purchase_review"),
        ("awaiting_delivery", "bundle_checkout_delivery_pending"),
        ("changed_composition", "bundle_checkout_previous_version"),
    ],
)
async def test_r4_bundle_checkout_distinguishes_access_and_purchased_content(
    async_client, monkeypatch, case, expected_code
):
    """FALSIFICATION TEST: real stored evidence must not falsely claim current ownership."""
    world = await _t5_bundle_world(async_client, monkeypatch, prefix=f"r4-{case}")
    try:
        if case == "wrong_source":
            await repositories.upsert_membership_record(
                world["student_id"], status="active", source="coupon"
            )
            async with db.pool.connection() as conn:
                await conn.execute(
                    "INSERT INTO app.lessons (course_id, lesson_title, position) VALUES (%s, 'Intro', 1)",
                    (world["course_ids"][0],),
                )
                await conn.commit()
            await _r4_seed_enrollment(world, world["course_ids"][0], "intro")
        else:
            paid_id = world["order_id"]
            if case == "missing_snapshot":
                legacy_order = await repositories.create_order(
                    user_id=world["student_id"], course_id=None,
                    bundle_id=world["bundle_id"], amount_cents=2490,
                    currency="sek", order_type="bundle",
                )
                paid_id = str(legacy_order["id"])
                assert await repositories.list_bundle_order_courses(paid_id) == []
            async with db.pool.connection() as conn:
                await conn.execute("UPDATE app.orders SET status='paid' WHERE id=%s", (paid_id,))
                await conn.commit()
            if case == "changed_composition":
                third = await _create_course(
                    async_client, world["teacher_token"], f"r4-third-{uuid.uuid4().hex[:8]}", 1500
                )
                world["course_ids"].append(third)
                await _set_course_bundle_eligibility(third)
                await course_bundles_service.bundle_repo.replace_bundle_courses(
                    world["bundle_id"], world["course_ids"]
                )
        orders_before = await _count_bundle_orders_for_user(world["student_id"], world["bundle_id"])
        response = await _post_bundle_checkout(async_client, world)
        assert response.status_code == 409, response.text
        assert response.json()["error_code"] == expected_code
        assert "äger redan" not in response.json()["message"]
        if case == "changed_composition":
            assert "T5 paket" in response.json()["message"]
        assert world["session_requests"] == 1
        assert await _count_bundle_orders_for_user(world["student_id"], world["bundle_id"]) == orders_before
    finally:
        await _t5_bundle_cleanup(world)


@pytest.mark.parametrize("count", [1, 2])
async def test_r4_bundle_canonical_invitation_access_controls_checkout(
    async_client, monkeypatch, count
):
    """REGRESSION GUARD: real invitation access blocks all-owned, preserves partial pricing."""
    world = await _t5_bundle_world(async_client, monkeypatch, prefix=f"r4-invite-{count}")
    try:
        for course_id in world["course_ids"][:count]:
            await _r4_seed_enrollment(world, course_id, "invitation")
        response = await _post_bundle_checkout(async_client, world)
        assert response.status_code == (409 if count == 2 else 201), response.text
        if count == 2:
            assert response.json()["error_code"] == "bundle_checkout_already_owned"
        else:
            assert response.json()["order_id"] == world["order_id"]
            assert (await repositories.get_order(world["order_id"]))["amount_cents"] == 2490
        assert world["session_requests"] == 1
    finally:
        await _t5_bundle_cleanup(world)


async def _r4_seed_enrollment(world, course_id, source):
    """Create through the canonical writer, then model a later source change."""
    async with db.pool.connection() as conn:
        if source == "invitation":
            invitation_id = str(uuid.uuid4())
            await conn.execute(
                "INSERT INTO app.invitations "
                "(id, token_hash, issuing_teacher_id, recipient_email_normalized, status, token_expires_at) "
                "VALUES (%s, %s, %s, 'r4@example.test', 'active', now() + interval '1 day')",
                (invitation_id, f"r4-{invitation_id}", world["teacher_id"]),
            )
            await conn.execute(
                "INSERT INTO app.invitation_course_grants (invitation_id, course_id) VALUES (%s,%s)",
                (invitation_id, course_id),
            )
            await conn.execute(
                "SELECT app.canonical_create_invitation_course_enrollment(%s,%s,%s,%s,now())",
                (str(uuid.uuid4()), invitation_id, world["student_id"], course_id),
            )
            await conn.commit()
            return
        await conn.execute(
            "UPDATE app.courses SET required_enrollment_source=%s WHERE id=%s", (source, course_id)
        )
        await course_bundles_service.courses_repo.create_course_enrollment(
            user_id=world["student_id"], course_id=course_id, source=source,
            enrollment_origin="explicit", conn=conn,
        )
        await conn.execute(
            "UPDATE app.courses SET required_enrollment_source='purchase' WHERE id=%s", (course_id,)
        )
        await conn.commit()


async def test_r4_bundle_reads_all_paid_versions_not_only_the_newest(async_client, monkeypatch):
    """REGRESSION GUARD: purchased snapshots from multiple orders jointly cover current content."""
    world = await _t5_bundle_world(async_client, monkeypatch, prefix="r4-versions")
    try:
        third = await _create_course(
            async_client, world["teacher_token"], f"r4-union-{uuid.uuid4().hex[:8]}", 1500
        )
        world["course_ids"].append(third)
        await _set_course_bundle_eligibility(third)
        extra = await repositories.create_bundle_order_with_snapshot(
            user_id=world["student_id"], bundle_id=world["bundle_id"],
            amount_cents=2490, currency="sek",
            snapshot_courses=[{"course_id": third, "position": 1}],
        )
        async with db.pool.connection() as conn:
            await conn.execute(
                "UPDATE app.orders SET status='paid', updated_at=now() WHERE id=ANY(%s::uuid[])",
                ([world["order_id"], str(extra["id"])],),
            )
            await conn.commit()
        await course_bundles_service.bundle_repo.replace_bundle_courses(
            world["bundle_id"], world["course_ids"]
        )
        response = await _post_bundle_checkout(async_client, world)
        assert response.status_code == 409, response.text
        assert response.json()["error_code"] == "bundle_checkout_delivery_pending"
        assert world["session_requests"] == 1
        assert await _count_bundle_orders_for_user(world["student_id"], world["bundle_id"]) == 2
    finally:
        await _t5_bundle_cleanup(world)
