"""Check that ledger amounts and payment identities accurately reflect provider events."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.repositories import payments as payments_repo
from app.services import receipt_email_service, subscription_service

pytestmark = pytest.mark.anyio("asyncio")


class _Cursor:
    def __init__(self, row: dict[str, Any] | None) -> None:
        self.row = row
        self.queries: list[str] = []

    async def __aenter__(self) -> "_Cursor":
        return self

    async def __aexit__(self, *_exc: Any) -> bool:
        return False

    async def execute(self, sql: str, params: Any = None) -> None:
        self.queries.append(str(sql))

    async def fetchone(self) -> dict[str, Any] | None:
        return self.row


class _Conn:
    def __init__(self, row: dict[str, Any] | None) -> None:
        self._row = row
        self.cursors: list[_Cursor] = []

    def cursor(self, row_factory: Any = None) -> _Cursor:
        cursor = _Cursor(self._row)
        self.cursors.append(cursor)
        return cursor

    def queries(self) -> list[str]:
        return [q for c in self.cursors for q in c.queries]


# Preserve zero-value invoices.

def test_noll_ar_ett_varde_och_inte_ett_saknat_varde() -> None:
    """Never replace a zero invoice with the order amount."""
    assert subscription_service._resolved_amount_cents(0, None, 13000) == 0
    assert subscription_service._resolved_amount_cents(None, 0, 13000) == 0
    assert subscription_service._resolved_amount_cents(None, None, 13000) == 13000
    assert subscription_service._resolved_amount_cents(13000, None, 99) == 13000
    assert subscription_service._resolved_amount_cents(None, None, None) == 0


async def test_provperiodsfakturan_bokfors_som_noll(monkeypatch) -> None:
    """Record zero when invoice.payment_succeeded carries no payment."""
    order = {
        "id": "00000000-0000-0000-0000-0000000000c1",
        "user_id": "00000000-0000-0000-0000-0000000000c2",
        "status": "paid",
        "order_type": "subscription",
        "currency": "sek",
        "amount_cents": 13000,
        "metadata": {"checkout_type": "membership"},
    }
    payload = {
        "id": "in_trial",
        "object": "invoice",
        "customer": "cus_trial",
        "amount_paid": 0,
        "amount_due": 0,
        "currency": "sek",
        "lines": {"object": "list", "data": []},
    }
    skrivet: list[dict[str, Any]] = []

    async def fake_resolve(_payload: Any) -> dict[str, Any]:
        return order

    async def fake_ignore(*_a: Any, **_k: Any) -> bool:
        return False

    async def fake_reference(**_k: Any) -> dict[str, Any]:
        return order

    async def fake_mark_paid(_order_id: Any, **_k: Any) -> dict[str, Any]:
        return order

    async def fake_record(**kwargs: Any) -> dict[str, Any]:
        skrivet.append(dict(kwargs))
        return dict(kwargs)

    async def fake_state(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(
        subscription_service, "_resolve_membership_order_from_invoice", fake_resolve
    )
    monkeypatch.setattr(
        subscription_service, "_ignore_stale_membership_subscription_event", fake_ignore
    )
    monkeypatch.setattr(
        subscription_service.orders_repo, "set_order_checkout_reference", fake_reference
    )
    monkeypatch.setattr(
        subscription_service.payments_repo, "mark_order_paid", fake_mark_paid
    )
    monkeypatch.setattr(
        subscription_service.payments_repo, "record_payment", fake_record
    )
    monkeypatch.setattr(
        subscription_service, "_apply_membership_state", fake_state
    )

    await subscription_service._handle_invoice_payment_succeeded(payload)

    assert len(skrivet) == 1
    assert skrivet[0]["amount_cents"] == 0, 'no money moved, so the recorded amount must be zero'


# ------------------------------------------------------- §1 identiteten

def test_handelse_id_binds_och_lases() -> None:
    payments_repo.bind_provider_event_id("evt_abc123")
    assert payments_repo.current_provider_event_id() == "evt_abc123"
    payments_repo.bind_provider_event_id(None)
    assert payments_repo.current_provider_event_id() is None


async def test_identiteten_hamtas_ur_kontexten_nar_anroparen_saknar_den() -> None:
    """Bind the event ID at the write boundary for all callers."""
    payments_repo.bind_provider_event_id("evt_ur_kontexten")

    class _ForstSelektNollSedanRad(_Conn):
        """Simulate an empty SELECT followed by an INSERT that returns its row."""

        def cursor(self, row_factory: Any = None) -> _Cursor:
            cursor = _Cursor(None if not self.cursors else {"id": "ny"})
            self.cursors.append(cursor)
            return cursor

    conn = _ForstSelektNollSedanRad(None)
    try:
        await payments_repo.record_payment(
            order_id="00000000-0000-0000-0000-0000000000d1",
            provider="stripe",
            provider_reference="in_ny",
            status="paid",
            amount_cents=13000,
            currency="sek",
            conn=conn,
        )
    finally:
        payments_repo.bind_provider_event_id(None)
    # Include the alias columns when provider_event_id is present.
    assert any("provider_event_id" in q for q in conn.queries())


# ------------------------------------------------------- §4 idempotensen

async def test_samma_handelse_levererad_tva_ganger_ger_en_rad() -> None:
    """Replaying a Stripe event must produce only one ledger entry."""
    befintlig = {
        "id": "00000000-0000-0000-0000-0000000000e1",
        "order_id": "00000000-0000-0000-0000-0000000000d1",
        "provider": "stripe",
        "provider_reference": "in_redan",
        "status": "paid",
        "amount_cents": 13000,
        "currency": "sek",
        "provider_event_id": "evt_redan",
        "created_at": None,
    }
    conn = _Conn(befintlig)

    resultat = await payments_repo.record_payment(
        order_id="00000000-0000-0000-0000-0000000000d1",
        provider="stripe",
        provider_reference="in_redan",
        status="paid",
        amount_cents=13000,
        currency="sek",
        provider_event_id="evt_redan",
        conn=conn,
    )

    assert resultat["id"] == befintlig["id"]
    assert not any("INSERT INTO app.payments" in q for q in conn.queries()), (
        'a repeated event must not produce another row'
    )


# Group distinct events for the same invoice.

class _LiggarCursor:
    """Simulate inserts and lookups against the in-memory ledger."""

    def __init__(self, liggare: "_Liggare") -> None:
        self._liggare = liggare
        self._row: dict[str, Any] | None = None
        self.queries: list[str] = []

    async def __aenter__(self) -> "_LiggarCursor":
        return self

    async def __aexit__(self, *_exc: Any) -> bool:
        return False

    async def execute(self, sql: str, params: Any = None) -> None:
        self.queries.append(str(sql))
        self._row = self._liggare.svara(str(sql), params)

    async def fetchone(self) -> dict[str, Any] | None:
        return self._row


class _Liggare:
    """Keep rows in memory so duplicate writes are observable."""

    def __init__(self) -> None:
        self.rader: list[dict[str, Any]] = []
        self.cursors: list[_LiggarCursor] = []

    @asynccontextmanager
    async def transaction(self):
        yield

    def cursor(self, row_factory: Any = None) -> _LiggarCursor:
        cursor = _LiggarCursor(self)
        self.cursors.append(cursor)
        return cursor

    def queries(self) -> list[str]:
        return [q for c in self.cursors for q in c.queries]

    def antal_inserts(self) -> int:
        return sum(1 for q in self.queries() if "INSERT INTO app.payments" in q)

    @staticmethod
    def _packa_upp(varde: Any) -> Any:
        # psycopg:s Jsonb bar sitt objekt pa `.obj`.
        return getattr(varde, "obj", varde)

    def _rad_ur_insert(self, params: Any) -> dict[str, Any]:
        varden = list(params or ())
        rad: dict[str, Any] = {
            "id": f"pay_{len(self.rader) + 1}",
            "order_id": varden[0],
            "provider": varden[1],
            "provider_reference": varden[2],
            "status": varden[3],
            "amount_cents": varden[4],
            "currency": varden[5],
        }
        if len(varden) >= 13:
            rad["provider_environment"] = varden[6]
            rad["provider_event_id"] = varden[7]
            rad["metadata"] = self._packa_upp(varden[11])
        else:
            rad["provider_environment"] = None
            rad["provider_event_id"] = None
            rad["metadata"] = self._packa_upp(varden[6])
        return rad

    def svara(self, sql: str, params: Any) -> dict[str, Any] | None:
        if "INSERT INTO app.payments" in sql:
            rad = self._rad_ur_insert(params)
            self.rader.append(rad)
            return rad
        if "provider_event_id = %s" in sql:
            provider, event_id = params
            return next(
                (
                    r
                    for r in self.rader
                    if r["provider"] == provider and r["provider_event_id"] == event_id
                ),
                None,
            )
        if "metadata->>" in sql:
            provider, miljo, status, fakturaid = params
            return next(
                (
                    r
                    for r in self.rader
                    if r["provider"] == provider
                    and r["provider_environment"] == miljo
                    and r["status"] == status
                    and (r["metadata"] or {}).get("provider_invoice_id") == fakturaid
                ),
                None,
            )
        return None


async def test_tva_olika_handelser_samma_faktura_ger_en_rad(monkeypatch) -> None:
    """Deduplicate invoice.paid and invoice.payment_succeeded for a single invoice."""
    faktura = {
        "id": "in_samma_faktura",
        "object": "invoice",
        "customer": "cus_hk6",
        "amount_paid": 13000,
        "amount_due": 13000,
        "currency": "sek",
    }
    queued = AsyncMock(return_value=None)
    monkeypatch.setattr(receipt_email_service, "queue_receipt_for_payment", queued)
    liggare = _Liggare()
    order_id = "00000000-0000-0000-0000-0000000000f1"

    forst = await payments_repo.record_payment(
        order_id=order_id,
        provider="stripe",
        # invoice.paid bar betalningsavsikten...
        provider_reference="pi_hk6",
        status="paid",
        amount_cents=13000,
        currency="sek",
        provider_event_id="evt_invoice_paid",
        metadata={"event": "invoice.payment_succeeded", "invoice_id": faktura["id"]},
        payload=faktura,
        conn=liggare,
    )
    sedan = await payments_repo.record_payment(
        order_id=order_id,
        provider="stripe",
        # Use the invoice ID as the fallback for invoice.payment_succeeded.
        provider_reference=faktura["id"],
        status="paid",
        amount_cents=13000,
        currency="sek",
        provider_event_id="evt_invoice_payment_succeeded",
        metadata={"event": "invoice.payment_succeeded", "invoice_id": faktura["id"]},
        payload=faktura,
        conn=liggare,
    )

    assert liggare.antal_inserts() == 1, (
        'two rows for one invoice indicate event-based deduplication'
    )
    assert sedan["id"] == forst["id"]
    queued.assert_awaited_once_with(forst, conn=liggare)

    # A failed charge for the same invoice has a separate accounting type.
    misslyckad = await payments_repo.record_payment(
        order_id=order_id,
        provider="stripe",
        provider_reference=faktura["id"],
        status="failed",
        amount_cents=13000,
        currency="sek",
        provider_event_id="evt_invoice_payment_failed",
        metadata={"event": "invoice.payment_failed", "invoice_id": faktura["id"]},
        payload=faktura,
        conn=liggare,
    )
    assert liggare.antal_inserts() == 2
    assert misslyckad["id"] != forst["id"]
