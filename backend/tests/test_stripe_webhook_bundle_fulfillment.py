import pytest

from app.repositories import course_enrollments
from app.routes import stripe_webhooks
from app.services import stripe_webhook_bundle_service, welcome_email_service


@pytest.fixture
def queued_welcome(monkeypatch):
    queued = []

    async def capture(**kwargs):
        assert kwargs["conn"].commits == 0
        queued.append(kwargs)

    monkeypatch.setattr(welcome_email_service, "queue_welcome_email", capture)
    return queued


class _FakeCursor:
    def __init__(
        self,
        *,
        order,
        snapshot_rows,
        enrollment_rows,
        fail_on_enrollment_call: int | None = None,
    ) -> None:
        self.order = order
        self.snapshot_rows = snapshot_rows
        self.enrollment_rows = enrollment_rows
        self.fail_on_enrollment_call = fail_on_enrollment_call
        self.enrollment_calls = 0
        self.queries: list[tuple[str, tuple[object, ...]]] = []
        self._last_kind: str | None = None
        self._last_enrollment_index = -1

    async def execute(self, query, params=()):
        self.queries.append((query, tuple(params)))
        normalized = " ".join(str(query).lower().split())
        if "from app.orders" in normalized:
            self._last_kind = "order"
            return
        if "from app.bundle_order_courses" in normalized:
            self._last_kind = "snapshot"
            return
        if "canonical_create_course_enrollment" in normalized:
            self.enrollment_calls += 1
            if self.fail_on_enrollment_call == self.enrollment_calls:
                raise RuntimeError("simulated enrollment failure")
            self._last_kind = "enrollment"
            self._last_enrollment_index = self.enrollment_calls - 1
            return
        if "prepare_course_achievement_mutation" in normalized:
            self._last_kind = "passive_preparation"
            return
        self._last_kind = "other"

    async def fetchone(self):
        if self._last_kind == "order":
            return self.order
        if self._last_kind == "enrollment":
            return self.enrollment_rows[self._last_enrollment_index]
        if self._last_kind == "passive_preparation":
            return (None,)
        return None

    async def fetchall(self):
        if self._last_kind == "snapshot":
            return self.snapshot_rows
        return []


class _FakeCursorContext:
    def __init__(self, cursor: _FakeCursor) -> None:
        self.cursor = cursor

    async def __aenter__(self):
        return self.cursor

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeConnection:
    def __init__(self, cursor: _FakeCursor) -> None:
        self.cursor_instance = cursor
        self.commits = 0
        self.rollbacks = 0

    def cursor(self, **kwargs):  # noqa: ARG002
        return _FakeCursorContext(self.cursor_instance)

    async def execute(self, query, params=()):
        await self.cursor_instance.execute(query, params)
        return self.cursor_instance

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


class _FakeConnectionContext:
    def __init__(self, conn: _FakeConnection) -> None:
        self.conn = conn

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakePool:
    def __init__(self, conn: _FakeConnection) -> None:
        self.conn = conn

    def connection(self):
        return _FakeConnectionContext(self.conn)


def _bundle_order():
    return {
        "id": "00000000-0000-0000-0000-000000000010",
        "user_id": "00000000-0000-0000-0000-000000000020",
        "bundle_id": "00000000-0000-0000-0000-000000000030",
        "order_type": "bundle",
        "status": "paid",
    }


def _checkout_bundle_order(
    *,
    status: str = "pending",
    checkout_id: str | None = "cs_bundle_valid",
) -> dict[str, object]:
    return {
        "id": "00000000-0000-0000-0000-000000000410",
        "user_id": "00000000-0000-0000-0000-000000000420",
        "course_id": None,
        "bundle_id": "00000000-0000-0000-0000-000000000430",
        "order_type": "bundle",
        "amount_cents": 2490,
        "currency": "sek",
        "status": status,
        "stripe_checkout_id": checkout_id,
        "stripe_payment_intent": None,
        "stripe_subscription_id": None,
        "stripe_customer_id": "cus_bundle",
        "metadata": {"checkout_type": "bundle"},
    }


def _snapshot_rows():
    return [
        {
            "id": "00000000-0000-0000-0000-000000000101",
            "order_id": "00000000-0000-0000-0000-000000000010",
            "bundle_id": "00000000-0000-0000-0000-000000000030",
            "course_id": "00000000-0000-0000-0000-000000000201",
            "position": 1,
        },
        {
            "id": "00000000-0000-0000-0000-000000000102",
            "order_id": "00000000-0000-0000-0000-000000000010",
            "bundle_id": "00000000-0000-0000-0000-000000000030",
            "course_id": "00000000-0000-0000-0000-000000000202",
            "position": 2,
        },
    ]


def _enrollment_rows():
    return [
        {
            "id": "00000000-0000-0000-0000-000000000301",
            "user_id": "00000000-0000-0000-0000-000000000020",
            "course_id": "00000000-0000-0000-0000-000000000201",
            "source": "purchase",
            "current_unlock_position": 1,
        },
        {
            "id": "00000000-0000-0000-0000-000000000302",
            "user_id": "00000000-0000-0000-0000-000000000020",
            "course_id": "00000000-0000-0000-0000-000000000202",
            "source": "purchase",
            "current_unlock_position": 1,
        },
    ]


@pytest.mark.anyio("asyncio")
async def test_bundle_fulfillment_uses_snapshot_and_commits_atomically(monkeypatch, queued_welcome):
    cursor = _FakeCursor(
        order=_bundle_order(),
        snapshot_rows=_snapshot_rows(),
        enrollment_rows=_enrollment_rows(),
    )
    conn = _FakeConnection(cursor)
    monkeypatch.setattr(course_enrollments, "pool", _FakePool(conn))

    rows = await course_enrollments.fulfill_bundle_order_snapshot(
        order_id="00000000-0000-0000-0000-000000000010",
        user_id="00000000-0000-0000-0000-000000000020",
        bundle_id="00000000-0000-0000-0000-000000000030",
    )

    assert [row["course_id"] for row in rows] == [
        "00000000-0000-0000-0000-000000000201",
        "00000000-0000-0000-0000-000000000202",
    ]
    assert cursor.enrollment_calls == 2
    assert conn.commits == 1
    assert conn.rollbacks == 0
    assert all("course_bundle_courses" not in query for query, _ in cursor.queries)
    assert queued_welcome == [{
        "user_id": "00000000-0000-0000-0000-000000000020",
        "variant": "course",
        "order_id": "00000000-0000-0000-0000-000000000010",
        "course_ids": tuple(row["course_id"] for row in rows),
        "conn": conn,
    }]


@pytest.mark.anyio("asyncio")
async def test_bundle_fulfillment_failure_rolls_back_new_enrollments(monkeypatch, queued_welcome):
    cursor = _FakeCursor(
        order=_bundle_order(),
        snapshot_rows=_snapshot_rows(),
        enrollment_rows=_enrollment_rows(),
        fail_on_enrollment_call=2,
    )
    conn = _FakeConnection(cursor)
    monkeypatch.setattr(course_enrollments, "pool", _FakePool(conn))

    with pytest.raises(RuntimeError, match="simulated enrollment failure"):
        await course_enrollments.fulfill_bundle_order_snapshot(
            order_id="00000000-0000-0000-0000-000000000010",
            user_id="00000000-0000-0000-0000-000000000020",
            bundle_id="00000000-0000-0000-0000-000000000030",
        )

    assert cursor.enrollment_calls == 2
    assert conn.commits == 0
    assert conn.rollbacks == 1
    assert queued_welcome == []


@pytest.mark.anyio("asyncio")
async def test_bundle_notification_failure_rolls_back_fulfillment(monkeypatch):
    cursor = _FakeCursor(
        order=_bundle_order(), snapshot_rows=_snapshot_rows(),
        enrollment_rows=_enrollment_rows(),
    )
    conn = _FakeConnection(cursor)
    monkeypatch.setattr(course_enrollments, "pool", _FakePool(conn))

    async def queue_failure(**kwargs):
        assert kwargs["conn"] is conn
        raise RuntimeError("notification queue unavailable")

    monkeypatch.setattr(welcome_email_service, "queue_welcome_email", queue_failure)
    with pytest.raises(RuntimeError, match="notification queue unavailable"):
        await course_enrollments.fulfill_bundle_order_snapshot(
            order_id="00000000-0000-0000-0000-000000000010",
            user_id="00000000-0000-0000-0000-000000000020",
            bundle_id="00000000-0000-0000-0000-000000000030",
        )
    assert conn.commits == 0
    assert conn.rollbacks == 1


@pytest.mark.anyio("asyncio")
async def test_existing_purchase_enrollments_are_preserved(monkeypatch, queued_welcome):
    existing = _enrollment_rows()
    existing[0] = {
        **existing[0],
        "id": "00000000-0000-0000-0000-000000000999",
        "source": "purchase",
    }
    cursor = _FakeCursor(
        order=_bundle_order(),
        snapshot_rows=_snapshot_rows(),
        enrollment_rows=existing,
    )
    conn = _FakeConnection(cursor)
    monkeypatch.setattr(course_enrollments, "pool", _FakePool(conn))

    rows = await course_enrollments.fulfill_bundle_order_snapshot(
        order_id="00000000-0000-0000-0000-000000000010",
        user_id="00000000-0000-0000-0000-000000000020",
        bundle_id="00000000-0000-0000-0000-000000000030",
    )

    assert rows[0]["id"] == "00000000-0000-0000-0000-000000000999"
    assert all(
        "update app.course_enrollments" not in query.lower()
        for query, _ in cursor.queries
    )
    assert conn.commits == 1
    assert len(queued_welcome) == 1


@pytest.mark.anyio("asyncio")
async def test_bundle_webhook_service_ignores_metadata_as_authority(monkeypatch):
    captured: dict[str, str] = {}

    async def fake_fulfill_bundle_order_snapshot(*, order_id, user_id, bundle_id):
        captured.update(
            {
                "order_id": order_id,
                "user_id": user_id,
                "bundle_id": bundle_id,
            }
        )
        return []

    monkeypatch.setattr(
        stripe_webhook_bundle_service.course_enrollments,
        "fulfill_bundle_order_snapshot",
        fake_fulfill_bundle_order_snapshot,
    )

    await stripe_webhook_bundle_service.handle_paid_checkout_order(
        order={
            "id": "order_canonical",
            "user_id": "user_canonical",
            "bundle_id": "bundle_canonical",
            "order_type": "bundle",
            "metadata": {
                "user_id": "user_metadata",
                "bundle_id": "bundle_metadata",
                "course_ids": ["course_from_metadata"],
            },
        },
        event_type="checkout.session.completed",
    )

    assert captured == {
        "order_id": "order_canonical",
        "user_id": "user_canonical",
        "bundle_id": "bundle_canonical",
    }


@pytest.mark.anyio("asyncio")
async def test_bundle_webhook_service_fails_closed_on_order_type_mismatch(
    monkeypatch,
):
    async def fail_fulfill_bundle_order_snapshot(*args, **kwargs):
        raise AssertionError("non-bundle orders must not be fulfilled")

    monkeypatch.setattr(
        stripe_webhook_bundle_service.course_enrollments,
        "fulfill_bundle_order_snapshot",
        fail_fulfill_bundle_order_snapshot,
    )

    with pytest.raises(stripe_webhook_bundle_service.BundleFulfillmentError) as exc:
        await stripe_webhook_bundle_service.handle_paid_checkout_order(
            order={
                "id": "order_course",
                "user_id": "user_canonical",
                "bundle_id": "bundle_canonical",
                "order_type": "one_off",
                "metadata": {"bundle_id": "bundle_metadata"},
            },
            event_type="checkout.session.completed",
        )

    assert str(exc.value) == (
        "Betalningen är registrerad, men kurserna kunde inte aktiveras ännu."
    )


@pytest.mark.anyio("asyncio")
async def test_bundle_settlement_rejects_missing_canonical_checkout_correlation(
    monkeypatch,
):
    order = _checkout_bundle_order(checkout_id=None)

    async def fake_get_order_by_checkout_id(checkout_id):
        assert checkout_id == "cs_provider_only"
        return None

    async def fake_get_order(order_id):
        assert order_id == order["id"]
        return order

    async def fail_settle(*args, **kwargs):
        raise AssertionError("bundle settlement must not run without checkout correlation")

    async def fail_fulfillment(*args, **kwargs):
        raise AssertionError("bundle fulfillment must not run without checkout correlation")

    monkeypatch.setattr(
        stripe_webhooks.orders_repo,
        "get_order_by_checkout_id",
        fake_get_order_by_checkout_id,
    )
    monkeypatch.setattr(stripe_webhooks.orders_repo, "get_order", fake_get_order)
    monkeypatch.setattr(stripe_webhooks.payments_repo, "mark_order_paid", fail_settle)
    monkeypatch.setattr(stripe_webhooks.payments_repo, "record_payment", fail_settle)
    monkeypatch.setattr(
        stripe_webhooks.stripe_webhook_bundle_service,
        "handle_paid_checkout_order",
        fail_fulfillment,
    )

    with pytest.raises(
        stripe_webhooks.CheckoutOrderValidationError,
        match="Ordern saknar checkout-koppling",
    ):
        await stripe_webhooks._handle_checkout_session_completion(
            {
                "id": "cs_provider_only",
                "metadata": {"order_id": order["id"]},
                "payment_intent": "pi_bundle",
                "amount_total": 2490,
                "currency": "sek",
            },
            "checkout.session.completed",
        )


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    ("amount_total", "currency", "message"),
    [
        (2400, "sek", "Checkout-sessionens belopp matchar inte ordern"),
        (2490, "eur", "Checkout-sessionens valuta matchar inte ordern"),
    ],
)
async def test_bundle_settlement_rejects_amount_and_currency_mismatch(
    monkeypatch,
    amount_total,
    currency,
    message,
):
    order = _checkout_bundle_order()

    async def fake_get_order_by_checkout_id(checkout_id):
        assert checkout_id == "cs_bundle_valid"
        return order

    async def fail_settle(*args, **kwargs):
        raise AssertionError("bundle settlement must not run on invalid amounts")

    async def fail_fulfillment(*args, **kwargs):
        raise AssertionError("bundle fulfillment must not run on invalid amounts")

    monkeypatch.setattr(
        stripe_webhooks.orders_repo,
        "get_order_by_checkout_id",
        fake_get_order_by_checkout_id,
    )
    monkeypatch.setattr(stripe_webhooks.payments_repo, "mark_order_paid", fail_settle)
    monkeypatch.setattr(stripe_webhooks.payments_repo, "record_payment", fail_settle)
    monkeypatch.setattr(
        stripe_webhooks.stripe_webhook_bundle_service,
        "handle_paid_checkout_order",
        fail_fulfillment,
    )

    with pytest.raises(stripe_webhooks.CheckoutOrderValidationError, match=message):
        await stripe_webhooks._handle_checkout_session_completion(
            {
                "id": "cs_bundle_valid",
                # DRIFT_T5: Stripe's own session fields; a completion settles only as complete+paid.
                "status": "complete",
                "payment_status": "paid",
                "metadata": {"order_id": order["id"], "checkout_type": "bundle"},
                "payment_intent": "pi_bundle",
                "amount_total": amount_total,
                "currency": currency,
            },
            "checkout.session.completed",
        )


@pytest.mark.anyio("asyncio")
async def test_bundle_settlement_uses_checkout_id_not_metadata_authority(monkeypatch):
    order = _checkout_bundle_order()
    _t5_install_order_lock_fakes(monkeypatch, order)
    captured: dict[str, object] = {}

    async def fake_get_order_by_checkout_id(checkout_id):
        assert checkout_id == "cs_bundle_valid"
        return order

    async def fail_get_order(order_id):
        raise AssertionError("metadata order_id must not be used when checkout id matches")

    async def fake_mark_order_paid(order_id, **kwargs):
        captured["marked_order_id"] = order_id
        captured["mark_kwargs"] = kwargs
        return {
            **order,
            "status": "paid",
            "stripe_payment_intent": kwargs["payment_intent"],
        }

    async def fake_record_payment(**kwargs):
        captured["payment"] = kwargs
        return {"id": "payment_1", **kwargs}

    async def fake_bundle_fulfillment(*, order, event_type):
        captured["fulfilled_order_id"] = order["id"]
        captured["fulfilled_event_type"] = event_type

    monkeypatch.setattr(
        stripe_webhooks.orders_repo,
        "get_order_by_checkout_id",
        fake_get_order_by_checkout_id,
    )
    monkeypatch.setattr(stripe_webhooks.orders_repo, "get_order", fail_get_order)
    monkeypatch.setattr(
        stripe_webhooks.payments_repo,
        "mark_order_paid",
        fake_mark_order_paid,
    )
    monkeypatch.setattr(
        stripe_webhooks.payments_repo,
        "record_payment",
        fake_record_payment,
    )
    monkeypatch.setattr(
        stripe_webhooks.stripe_webhook_bundle_service,
        "handle_paid_checkout_order",
        fake_bundle_fulfillment,
    )

    await stripe_webhooks._handle_checkout_session_completion(
        {
            "id": "cs_bundle_valid",
            # DRIFT_T5: Stripe's own session fields; a completion settles only as complete+paid.
            "status": "complete",
            "payment_status": "paid",
            "client_reference_id": "00000000-0000-0000-0000-000000009999",
            "metadata": {
                "order_id": "00000000-0000-0000-0000-000000008888",
                "bundle_id": "00000000-0000-0000-0000-000000007777",
                "course_ids": ["00000000-0000-0000-0000-000000006666"],
            },
            "payment_intent": "pi_bundle_valid",
            "amount_total": 2490,
            "currency": "sek",
        },
        "checkout.session.completed",
    )

    assert captured["marked_order_id"] == order["id"]
    assert captured["fulfilled_order_id"] == order["id"]
    payment = captured["payment"]
    assert isinstance(payment, dict)
    assert payment["order_id"] == order["id"]
    assert payment["provider_reference"] == "pi_bundle_valid"
    assert payment["amount_cents"] == 2490
    assert payment["currency"] == "sek"


@pytest.mark.anyio("asyncio")
async def test_duplicate_paid_bundle_event_reruns_idempotent_snapshot_fulfillment(
    monkeypatch,
):
    calls: list[str] = []
    order = {
        "id": "00000000-0000-0000-0000-000000000510",
        "user_id": "00000000-0000-0000-0000-000000000520",
        "bundle_id": "00000000-0000-0000-0000-000000000530",
        "course_id": None,
        "order_type": "bundle",
        "amount_cents": 2490,
        "currency": "sek",
        "status": "paid",
        "stripe_checkout_id": "cs_paid",
        "stripe_payment_intent": "pi_paid",
        "stripe_subscription_id": None,
        "stripe_customer_id": "cus_paid",
        "metadata": {},
    }
    _t5_install_order_lock_fakes(monkeypatch, order)

    async def fake_get_order_by_checkout_id(checkout_id):
        assert checkout_id == "cs_paid"
        return order

    async def fail_settle(*args, **kwargs):
        raise AssertionError("paid duplicate events must not create duplicate payments")

    async def fake_bundle_fulfillment(*, order, event_type):
        calls.append(f"{order['id']}:{event_type}")

    monkeypatch.setattr(
        stripe_webhooks.orders_repo,
        "get_order_by_checkout_id",
        fake_get_order_by_checkout_id,
    )
    monkeypatch.setattr(stripe_webhooks.payments_repo, "mark_order_paid", fail_settle)
    monkeypatch.setattr(stripe_webhooks.payments_repo, "record_payment", fail_settle)
    monkeypatch.setattr(
        stripe_webhooks.stripe_webhook_bundle_service,
        "handle_paid_checkout_order",
        fake_bundle_fulfillment,
    )

    await stripe_webhooks._handle_checkout_session_completion(
        {
            "id": "cs_paid",
            # DRIFT_T5: Stripe's own session fields; a completion settles only as complete+paid.
            "status": "complete",
            "payment_status": "paid",
            "metadata": {
                "order_id": "malicious_order",
                "bundle_id": "malicious_bundle",
                "course_ids": ["malicious_course"],
            },
            "payment_intent": "pi_paid",
            "amount_total": 2490,
            "currency": "sek",
        },
        "checkout.session.completed",
    )

    assert calls == [
        "00000000-0000-0000-0000-000000000510:checkout.session.completed"
    ]


# --- DRIFT_T5_20261012: paid-state gate for legacy bundle settlement -------

_T5_ABSENT = object()
_T5_PENDING_STEP = "checkout_session_payment_pending"


def _t5_bundle_session(**overrides):
    """The bundle session as Stripe reports a settled card payment; a keyword
    overrides a field and `_T5_ABSENT` removes it."""
    session = {
        "id": "cs_bundle_valid",
        "mode": "payment",
        "status": "complete",
        "payment_status": "paid",
        "metadata": {
            "order_id": "00000000-0000-0000-0000-000000000410",
            "checkout_type": "bundle",
        },
        "payment_intent": "pi_bundle_valid",
        "amount_total": 2490,
        "currency": "sek",
    }
    for key, value in overrides.items():
        if value is _T5_ABSENT:
            session.pop(key, None)
        else:
            session[key] = value
    return session


class _T5LockConnection:
    """Stands in for the pool connection the bundle settlement locks the order
    on; the lock itself is proven against the real database elsewhere."""

    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class _T5LockConnectionContext:
    def __init__(self, conn: _T5LockConnection) -> None:
        self.conn = conn

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _T5LockPool:
    def __init__(self, conn: _T5LockConnection) -> None:
        self.conn = conn

    def connection(self):
        return _T5LockConnectionContext(self.conn)


def _t5_install_order_lock_fakes(monkeypatch, order) -> _T5LockConnection:
    """DRIFT_T5: the bundle settlement locks and re-reads the order row before
    any paid write (`_get_course_checkout_order_for_update`). Unit tests answer
    that lock with the same order dict and a fake pool connection; the real
    row lock is exercised in backend/tests/test_course_bundles.py."""
    conn = _T5LockConnection()

    async def fake_lock_order(active_conn, order_id):
        assert active_conn is conn
        assert order_id == order["id"]
        return dict(order)

    monkeypatch.setattr(stripe_webhooks, "_get_course_checkout_order_for_update", fake_lock_order)
    monkeypatch.setattr(stripe_webhooks, "pool", _T5LockPool(conn))
    return conn


def _t5_install_bundle_fakes(monkeypatch, order, *, allow_settlement: bool = False):
    """The order lookup answers `order`; settlement, fulfillment and the
    billing log are captured. Unless `allow_settlement`, any paid write or
    access grant fails the test outright."""
    captured: dict = {"billing_logs": [], "settled": [], "payments": [], "fulfilled": []}
    captured["lock_conn"] = _t5_install_order_lock_fakes(monkeypatch, order)

    async def fake_get_order_by_checkout_id(checkout_id):
        assert checkout_id == order["stripe_checkout_id"]
        return order

    async def fake_mark_order_paid(order_id, **kwargs):
        if not allow_settlement:
            raise AssertionError("bundle settlement must not run without paid proof")
        captured["settled"].append((order_id, kwargs))
        return {**order, "status": "paid", "stripe_payment_intent": kwargs.get("payment_intent")}

    async def fake_record_payment(**kwargs):
        if not allow_settlement:
            raise AssertionError("bundle payment must not be recorded without paid proof")
        captured["payments"].append(kwargs)
        return {"id": "payment_t5", **kwargs}

    async def fake_fulfillment(*, order, event_type):
        if not allow_settlement:
            raise AssertionError("bundle fulfillment must not run without paid proof")
        captured["fulfilled"].append((order["id"], event_type))

    async def fake_insert_billing_log(**kwargs):
        captured["billing_logs"].append(kwargs)

    monkeypatch.setattr(
        stripe_webhooks.orders_repo, "get_order_by_checkout_id", fake_get_order_by_checkout_id
    )
    monkeypatch.setattr(stripe_webhooks.payments_repo, "mark_order_paid", fake_mark_order_paid)
    monkeypatch.setattr(stripe_webhooks.payments_repo, "record_payment", fake_record_payment)
    monkeypatch.setattr(
        stripe_webhooks.stripe_webhook_bundle_service,
        "handle_paid_checkout_order",
        fake_fulfillment,
    )
    monkeypatch.setattr(
        stripe_webhooks.membership_support_repo, "insert_billing_log", fake_insert_billing_log
    )
    return captured


@pytest.mark.anyio("asyncio")
async def test_t5_completed_bundle_session_with_unpaid_payment_is_not_settled(monkeypatch):
    order = _checkout_bundle_order()
    captured = _t5_install_bundle_fakes(monkeypatch, order)

    await stripe_webhooks._handle_checkout_session_completion(
        _t5_bundle_session(payment_status="unpaid"),
        "checkout.session.completed",
        stripe_event_id="evt_t5_bundle_unpaid",
    )

    assert captured["settled"] == []
    assert captured["payments"] == []
    assert captured["fulfilled"] == []
    assert len(captured["billing_logs"]) == 1
    log = captured["billing_logs"][0]
    assert log["user_id"] == order["user_id"]
    assert log["step"] == _T5_PENDING_STEP
    assert log["info"]["order_id"] == order["id"]
    assert log["info"]["order_type"] == "bundle"
    assert log["info"]["checkout_id"] == "cs_bundle_valid"
    assert log["info"]["event_type"] == "checkout.session.completed"
    assert log["info"]["event_id"] == "evt_t5_bundle_unpaid"
    assert log["info"]["payment_status"] == "unpaid"
    # An unpaid completion never reaches the row lock or a transaction.
    assert captured["lock_conn"].commits == 0
    assert captured["lock_conn"].rollbacks == 0


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(
    ("event_type", "overrides", "message"),
    [
        ("checkout.session.completed", {"status": _T5_ABSENT}, "Checkout-session saknar status"),
        ("checkout.session.completed", {"status": ""}, "Checkout-session saknar status"),
        ("checkout.session.completed", {"status": "open"}, "Checkout-sessionen är inte slutförd"),
        ("checkout.session.completed", {"status": "expired"}, "Checkout-sessionen är inte slutförd"),
        ("checkout.session.completed", {"payment_status": _T5_ABSENT}, "Checkout-session saknar betalstatus"),
        ("checkout.session.completed", {"payment_status": " "}, "Checkout-session saknar betalstatus"),
        ("checkout.session.completed", {"payment_status": "no_payment_required"}, "Checkout-sessionens betalstatus är ogiltig"),
        ("checkout.session.async_payment_succeeded", {"status": "expired"}, "Checkout-sessionen är inte slutförd"),
    ],
    ids=[
        "status-missing",
        "status-blank",
        "status-open",
        "status-expired",
        "payment_status-missing",
        "payment_status-blank",
        "no_payment_required-on-positive-amount",
        "expired-async-succeeded",
    ],
)
async def test_t5_bundle_completion_without_paid_proof_is_refused(
    monkeypatch, event_type, overrides, message
):
    """REGRESSION GUARD (DRIFT_T5): a positive-value bundle order is settled
    only on Stripe's own `status=complete` and `payment_status=paid`. Any
    other state is a validation error before any paid write, access grant or
    log row; the event name alone proves nothing."""
    order = _checkout_bundle_order()
    captured = _t5_install_bundle_fakes(monkeypatch, order)

    with pytest.raises(stripe_webhooks.CheckoutOrderValidationError, match=message):
        await stripe_webhooks._handle_checkout_session_completion(
            _t5_bundle_session(**overrides), event_type, stripe_event_id="evt_t5_refused"
        )

    assert captured["settled"] == []
    assert captured["payments"] == []
    assert captured["fulfilled"] == []
    assert captured["billing_logs"] == []


@pytest.mark.anyio("asyncio")
async def test_t5_unpaid_async_succeeded_event_is_acknowledged_without_settlement(monkeypatch):
    """REGRESSION GUARD (DRIFT_T5): even `checkout.session.async_payment_succeeded`
    settles nothing while the session still says unpaid; the classification
    is by Stripe's session fields, never by the event name."""
    order = _checkout_bundle_order()
    captured = _t5_install_bundle_fakes(monkeypatch, order)

    await stripe_webhooks._handle_checkout_session_completion(
        _t5_bundle_session(payment_status="unpaid"),
        "checkout.session.async_payment_succeeded",
        stripe_event_id="evt_t5_async_unpaid",
    )

    assert captured["settled"] == []
    assert captured["fulfilled"] == []
    assert [log["step"] for log in captured["billing_logs"]] == [_T5_PENDING_STEP]
    assert captured["billing_logs"][0]["info"]["event_type"] == (
        "checkout.session.async_payment_succeeded"
    )


@pytest.mark.anyio("asyncio")
async def test_t5_paid_bundle_order_is_not_refulfilled_from_an_unpaid_event(monkeypatch):
    """REGRESSION GUARD (DRIFT_T5): the already-paid branch re-runs the
    idempotent bundle fulfillment, which is an access grant. A stale or
    out-of-order unpaid completion for a paid order grants nothing and
    changes nothing; it is acknowledged and logged."""
    order = _checkout_bundle_order(status="paid")
    captured = _t5_install_bundle_fakes(monkeypatch, order)

    await stripe_webhooks._handle_checkout_session_completion(
        _t5_bundle_session(payment_status="unpaid"),
        "checkout.session.completed",
        stripe_event_id="evt_t5_stale_unpaid",
    )

    assert captured["settled"] == []
    assert captured["payments"] == []
    assert captured["fulfilled"] == []
    assert [log["step"] for log in captured["billing_logs"]] == [_T5_PENDING_STEP]


@pytest.mark.anyio("asyncio")
async def test_t5_paid_bundle_session_still_settles_and_fulfills(monkeypatch):
    order = _checkout_bundle_order()
    captured = _t5_install_bundle_fakes(monkeypatch, order, allow_settlement=True)

    await stripe_webhooks._handle_checkout_session_completion(
        _t5_bundle_session(), "checkout.session.completed", stripe_event_id="evt_t5_paid"
    )

    assert [order_id for order_id, _ in captured["settled"]] == [order["id"]]
    assert captured["settled"][0][1]["payment_intent"] == "pi_bundle_valid"
    assert len(captured["payments"]) == 1
    payment = captured["payments"][0]
    assert payment["status"] == "paid"
    assert payment["provider_reference"] == "pi_bundle_valid"
    assert payment["amount_cents"] == 2490
    assert payment["currency"] == "sek"
    assert captured["fulfilled"] == [(order["id"], "checkout.session.completed")]
    assert captured["billing_logs"] == []
    # The settlement committed the locked order once and rolled back nothing.
    assert captured["lock_conn"].commits == 1
    assert captured["lock_conn"].rollbacks == 0


@pytest.mark.anyio("asyncio")
async def test_t5_settle_checkout_order_refuses_an_unpaid_session(monkeypatch):
    """REGRESSION GUARD (DRIFT_T5): the settlement helper itself carries the
    gate, so no caller can mark a bundle order paid from an unpaid session."""
    order = _checkout_bundle_order()
    captured = _t5_install_bundle_fakes(monkeypatch, order)

    with pytest.raises(RuntimeError, match="Checkout session is not paid"):
        await stripe_webhooks._settle_checkout_order(
            order=order,
            session=_t5_bundle_session(payment_status="unpaid"),
            event_type="checkout.session.completed",
        )

    assert captured["settled"] == []
    assert captured["payments"] == []
