"""C5A §4.4 priority for overlapping Accounts v1 facts, including the P08A sandbox regression."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services import connect_account_service as service
from app.services import connect_provider_adapter as adapter


def account(*, submitted=True, due=0, disabled=False, waiting=0, card="active", transfers="active"):
    return {"details_submitted": submitted, "charges_enabled": True, "payouts_enabled": True,
            "capabilities": {"card_payments": card, "transfers": transfers},
            "requirements": {"currently_due": ["field"] * due, "past_due": [], "eventually_due": [],
                             "disabled_reason": "platform_paused" if disabled else None,
                             "pending_verification": [f"document_{i}" for i in range(waiting)]}}


@pytest.mark.parametrize("fields, step, term", [
    ({"submitted": False, "card": "unknown", "due": 1}, "unknown", "unknown"),
    ({"submitted": False, "due": 1, "disabled": True, "waiting": 9}, "onboarding_required", "pending"),
    ({"submitted": False, "disabled": True}, "onboarding_required", "pending"),
    ({"due": 1, "disabled": True, "waiting": 9}, "action_required", "pending"),
    ({"disabled": True, "waiting": 9}, "restricted", "restricted"),
    ({"waiting": 9}, "verification_pending", "pending"),
    ({"transfers": "pending"}, "verification_pending", "pending"),
    ({"card": "inactive"}, "unknown", "unknown"),
    ({}, "ready", "ready"),
])
def test_overlapping_stripe_facts_take_first_matching_contract_row(fields, step, term):
    facts = adapter.minimized_facts(account(**fields))
    assert (adapter.step_class(facts), adapter.gate_term(facts)) == (step, term)


@pytest.mark.parametrize("review", [None, "malformed"])
def test_money_capabilities_cannot_prove_ready_without_verification_requirements(review):
    obj = account()
    if review is None:
        del obj["requirements"]["pending_verification"]
    else:
        obj["requirements"]["pending_verification"] = review
    assert adapter.gate_term(adapter.minimized_facts(obj)) == "unknown"


def test_explicit_null_requirement_lists_from_accounts_v1_are_empty():
    obj = account()
    obj["requirements"].update(dict.fromkeys(("currently_due", "past_due", "eventually_due", "pending_verification")))
    assert adapter.gate_term(adapter.minimized_facts(obj)) == "ready"


def test_new_gate_reads_store_review_as_pending_until_it_really_finishes(monkeypatch):
    api = SimpleNamespace(retrieve_account=AsyncMock(side_effect=[
        adapter.ReadOutcome("found", account=account(waiting=n)) for n in (9, 9, 0)]))
    monkeypatch.setattr(adapter, "PROVIDER", api)
    stored = []

    async def insert(conn, binding_id, facts, **timing):
        row = dict(facts)
        del row["details_submitted"], row["pending_verification_count"]
        row["id"] = len(stored) + 1
        stored.append(row)
        return row

    monkeypatch.setattr(service.repo, "insert_observation", insert)
    current = AsyncMock()
    monkeypatch.setattr(service.repo, "set_current_observation", current)
    binding = {"id": "test-binding", "provider_account_id": "test-account"}

    async def read_terms():
        return [await service.gate_readiness_term(None, binding) for _ in range(3)]

    assert asyncio.run(read_terms()) == ["pending", "pending", "ready"]
    assert [row["readiness_class"] for row in stored] == ["pending", "pending", "ready"]
    assert [adapter.step_class(row) for row in stored] == ["verification_pending", "verification_pending", "ready"]
    assert current.await_count == api.retrieve_account.await_count == 3
