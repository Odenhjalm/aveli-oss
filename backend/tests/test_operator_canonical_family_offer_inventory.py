from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

import pytest

from app import permissions
from app.main import app
from app.routes import operator as operator_route
from app.services import operator_canonical_family_offer_inventory_service as service

pytestmark = pytest.mark.anyio("asyncio")


def _uuid(index: int) -> str:
    return str(UUID(int=index))


def _family_course_rows(
    family_id: str,
    *,
    family_name: str = "Family",
    teacher_id: str | None = None,
    intro: bool = True,
    premium: bool = True,
) -> list[dict[str, object]]:
    teacher_id = teacher_id or _uuid(900)
    rows: list[dict[str, object]] = []
    if intro:
        rows.append(
            {
                "course_group_id": family_id,
                "family_name": family_name,
                "family_teacher_id": teacher_id,
                "course_id": _uuid(abs(hash((family_id, "intro"))) % 10_000 + 1),
                "course_title": f"{family_name} Intro",
                "course_slug": f"{family_name.lower()}-intro",
                "group_position": 1,
                "required_enrollment_source": "intro",
                "visibility": "public",
                "content_ready": True,
                "course_sellable": False,
                "course_price_amount_cents": 0,
                "course_price_currency": "sek",
            }
        )
    if premium:
        rows.append(
            {
                "course_group_id": family_id,
                "family_name": family_name,
                "family_teacher_id": teacher_id,
                "course_id": _uuid(abs(hash((family_id, "premium"))) % 10_000 + 20_000),
                "course_title": f"{family_name} Premium",
                "course_slug": f"{family_name.lower()}-premium",
                "group_position": 2,
                "required_enrollment_source": "purchase",
                "visibility": "public",
                "content_ready": True,
                "course_sellable": True,
                "course_price_amount_cents": 10000,
                "course_price_currency": "sek",
            }
        )
    return rows


def _offer_row(
    offer_id: str,
    *,
    family_id: str,
    package_course_id: str | None,
    lifecycle_status: str = "active",
    stripe_ready: bool = True,
    checkout_ready: bool = True,
) -> dict[str, object]:
    return {
        "special_offer_id": offer_id,
        "product_title": f"Offer {offer_id[-4:]}",
        "special_offer_teacher_id": _uuid(900),
        "lifecycle_status": lifecycle_status,
        "sellable": lifecycle_status == "active",
        "price_amount_cents": 7500,
        "price_currency": "sek",
        "checkout_ready": checkout_ready,
        "product_title_ready": True,
        "product_description_ready": True,
        "image_current": True,
        "prepared_current": lifecycle_status == "active",
        "stripe_product_id": "prod_ready" if stripe_ready else None,
        "active_stripe_price_id": "price_ready" if stripe_ready else None,
        "provider_price_mapping_exists": stripe_ready,
        "package_course_id": package_course_id,
        "package_position": 1 if package_course_id else None,
        "package_course_title": "Premium Course" if package_course_id else None,
        "package_course_group_id": family_id if package_course_id else None,
        "package_required_enrollment_source": "purchase"
        if package_course_id
        else None,
    }


def _binding_row(
    binding_id: str,
    *,
    family_id: str,
    offer_id: str,
    rollout_state: str = "dry_run",
) -> dict[str, object]:
    return {
        "binding_id": binding_id,
        "course_group_id": family_id,
        "special_offer_id": offer_id,
        "package_id": offer_id,
        "campaign_id": None,
        "binding_state": "active",
        "rollout_state": rollout_state,
    }


def _clone_lineage_row(
    *,
    family_id: str,
    source_offer_id: str,
    cloned_offer_id: str,
    plan_digest: str | None = None,
    action_id: str | None = None,
    idempotency_key_hash: str | None = None,
    result: str = "created",
) -> dict[str, object]:
    return {
        "course_group_id": family_id,
        "source_archived_special_offer_id": source_offer_id,
        "cloned_special_offer_id": cloned_offer_id,
        "plan_digest": plan_digest or ("a" * 64),
        "action_id": action_id or f"{family_id}:01:clone_special_offer",
        "idempotency_key_hash": idempotency_key_hash or ("b" * 64),
        "result": result,
    }


def _build_inventory(
    *,
    family_rows: list[dict[str, object]],
    offer_rows: list[dict[str, object]] | None = None,
    binding_rows: list[dict[str, object]] | None = None,
    clone_lineage_rows: list[dict[str, object]] | None = None,
):
    return service.build_canonical_family_offer_commerce_inventory_from_rows(
        family_course_rows=family_rows,
        special_offer_package_rows=offer_rows or [],
        family_binding_rows=binding_rows or [],
        clone_lineage_rows=clone_lineage_rows or [],
        generated_at=datetime(2026, 6, 25, 12, 0, tzinfo=timezone.utc),
        environment="test",
    )


def test_inventory_includes_all_family_rows_and_classifies_readiness() -> None:
    ready_family = _uuid(1)
    missing_offer_family = _uuid(2)
    not_eligible_family = _uuid(3)
    missing_binding_family = _uuid(4)
    ready_offer = _uuid(101)
    missing_binding_offer = _uuid(102)

    inventory = _build_inventory(
        family_rows=[
            *_family_course_rows(ready_family, family_name="Ready"),
            *_family_course_rows(missing_offer_family, family_name="Missing Offer"),
            *_family_course_rows(
                not_eligible_family,
                family_name="Intro Only",
                premium=False,
            ),
            *_family_course_rows(
                missing_binding_family,
                family_name="Missing Binding",
            ),
        ],
        offer_rows=[
            _offer_row(
                ready_offer,
                family_id=ready_family,
                package_course_id=_uuid(20_001),
            ),
            _offer_row(
                missing_binding_offer,
                family_id=missing_binding_family,
                package_course_id=_uuid(20_002),
            ),
        ],
        binding_rows=[
            _binding_row(_uuid(201), family_id=ready_family, offer_id=ready_offer)
        ],
    )

    rows_by_family = {str(row.course_group_id): row for row in inventory.family_rows}
    assert inventory.total_family_count == 4
    assert inventory.eligible_family_count == 3
    assert inventory.ready_family_count == 1
    assert rows_by_family[ready_family].inventory_status == "ready"
    ready_offer_projection = rows_by_family[ready_family].existing_special_offers[0]
    assert ready_offer_projection.stripe_product_id == "prod_ready"
    assert ready_offer_projection.active_stripe_price_id == "price_ready"
    assert rows_by_family[missing_offer_family].inventory_status == "missing_offer"
    assert rows_by_family[not_eligible_family].inventory_status == "not_eligible"
    assert (
        rows_by_family[missing_binding_family].inventory_status
        == "missing_binding"
    )


def test_inventory_detects_multiple_candidates_archived_and_missing_binding() -> None:
    multiple_family = _uuid(5)
    archived_family = _uuid(6)
    offer_one = _uuid(111)
    offer_two = _uuid(112)
    archived_offer = _uuid(113)

    inventory = _build_inventory(
        family_rows=[
            *_family_course_rows(multiple_family, family_name="Multiple"),
            *_family_course_rows(archived_family, family_name="Archived"),
        ],
        offer_rows=[
            _offer_row(
                offer_one,
                family_id=multiple_family,
                package_course_id=_uuid(20_011),
            ),
            _offer_row(
                offer_two,
                family_id=multiple_family,
                package_course_id=_uuid(20_012),
            ),
            _offer_row(
                archived_offer,
                family_id=archived_family,
                package_course_id=_uuid(20_013),
                lifecycle_status="archived",
                stripe_ready=False,
                checkout_ready=False,
            ),
        ],
    )

    rows_by_family = {str(row.course_group_id): row for row in inventory.family_rows}
    assert rows_by_family[multiple_family].inventory_status == (
        "multiple_offer_candidates"
    )
    assert rows_by_family[archived_family].inventory_status == "archived_offer_only"


def test_inventory_detects_missing_package_and_missing_stripe() -> None:
    missing_package_family = _uuid(7)
    stripe_family = _uuid(8)
    empty_offer = _uuid(121)
    stripe_offer = _uuid(122)

    inventory = _build_inventory(
        family_rows=[
            *_family_course_rows(missing_package_family, family_name="Package"),
            *_family_course_rows(stripe_family, family_name="Stripe"),
        ],
        offer_rows=[
            _offer_row(
                empty_offer,
                family_id=missing_package_family,
                package_course_id=None,
            ),
            _offer_row(
                stripe_offer,
                family_id=stripe_family,
                package_course_id=_uuid(20_021),
                stripe_ready=False,
            ),
        ],
        binding_rows=[
            _binding_row(
                _uuid(221),
                family_id=missing_package_family,
                offer_id=empty_offer,
            ),
            _binding_row(_uuid(222), family_id=stripe_family, offer_id=stripe_offer),
        ],
    )

    rows_by_family = {str(row.course_group_id): row for row in inventory.family_rows}
    assert rows_by_family[missing_package_family].inventory_status == (
        "missing_package"
    )
    assert rows_by_family[stripe_family].inventory_status == "stripe_missing"


def test_inventory_projects_clone_lineage_from_operator_audit_rows() -> None:
    family = _uuid(9)
    source_offer = _uuid(131)
    cloned_offer = _uuid(132)
    premium = _uuid(20_031)

    inventory = _build_inventory(
        family_rows=[*_family_course_rows(family, family_name="Clone")],
        offer_rows=[
            _offer_row(
                source_offer,
                family_id=family,
                package_course_id=premium,
                lifecycle_status="archived",
                stripe_ready=False,
                checkout_ready=False,
            ),
            _offer_row(
                cloned_offer,
                family_id=family,
                package_course_id=premium,
                lifecycle_status="draft",
                stripe_ready=False,
                checkout_ready=False,
            ),
        ],
        clone_lineage_rows=[
            _clone_lineage_row(
                family_id=family,
                source_offer_id=source_offer,
                cloned_offer_id=cloned_offer,
                plan_digest="c" * 64,
                idempotency_key_hash="d" * 64,
            )
        ],
    )

    row = inventory.family_rows[0]
    offers = {
        str(offer.special_offer_id): offer for offer in row.existing_special_offers
    }
    assert offers[source_offer].lineage_role == "source_archived"
    assert str(offers[source_offer].source_archived_special_offer_id) == source_offer
    assert offers[cloned_offer].lineage_role == "clone_descendant"
    assert offers[cloned_offer].is_clone_descendant is True
    assert str(offers[cloned_offer].source_archived_special_offer_id) == source_offer
    assert offers[cloned_offer].clone_lineage_plan_digest == "c" * 64
    assert offers[cloned_offer].clone_lineage_idempotency_key_hash == "d" * 64


def test_inventory_projects_governed_description_generation_completion() -> None:
    family = _uuid(10)
    offer = _uuid(141)
    generation_id = _uuid(30_010)
    moderation_id = _uuid(31_010)
    audit_id = _uuid(32_010)
    generated_hash = "e" * 64
    offer_row = _offer_row(
        offer,
        family_id=family,
        package_course_id=_uuid(20_041),
        checkout_ready=False,
        stripe_ready=False,
    )
    offer_row.update(
        {
            "package_description_candidate_generation_id": generation_id,
            "package_description_candidate_moderation_event_id": moderation_id,
            "package_description_candidate_generated_text_hash": generated_hash,
            "package_description_candidate_moderation_status": "approved",
            "package_description_candidate_audit_id": audit_id,
            "package_description_candidate_audit_action_id": (
                f"{family}:01:generate_openai_description"
            ),
            "package_description_candidate_audit_plan_digest": "f" * 64,
            "package_description_candidate_audit_idempotency_key_hash": "1" * 64,
            "package_description_generation_complete": True,
        }
    )

    inventory = _build_inventory(
        family_rows=[*_family_course_rows(family, family_name="Description")],
        offer_rows=[offer_row],
    )

    projected = inventory.family_rows[0].existing_special_offers[0]
    assert str(projected.package_description_candidate_generation_id) == generation_id
    assert str(projected.package_description_candidate_moderation_event_id) == (
        moderation_id
    )
    assert projected.package_description_candidate_generated_text_hash == generated_hash
    assert projected.package_description_candidate_moderation_status == "approved"
    assert str(projected.package_description_candidate_audit_id) == audit_id
    assert projected.package_description_candidate_audit_action_id == (
        f"{family}:01:generate_openai_description"
    )
    assert projected.package_description_candidate_audit_plan_digest == "f" * 64
    assert projected.package_description_candidate_audit_idempotency_key_hash == (
        "1" * 64
    )
    assert projected.package_description_generation_complete is True


class _FakeCursor:
    def __init__(self, recorder: list[str]) -> None:
        self.recorder = recorder

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False

    async def execute(self, query: str) -> None:
        self.recorder.append(query)

    async def fetchall(self) -> list[dict[str, object]]:
        return []


class _FakeConnection:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def cursor(self, **kwargs):
        assert kwargs.get("row_factory") is not None
        return _FakeCursor(self.queries)


async def test_inventory_reader_uses_select_only_queries() -> None:
    conn = _FakeConnection()

    await service.build_canonical_family_offer_commerce_inventory(
        conn=conn,
        generated_at=datetime(2026, 6, 25, tzinfo=timezone.utc),
        environment="test",
    )

    assert len(conn.queries) == 4
    for query in conn.queries:
        normalized = " ".join(query.lower().split())
        assert normalized.startswith(("select ", "with "))
        assert " insert " not in normalized
        assert " update " not in normalized
        assert " delete " not in normalized
        assert " stripe." not in normalized


async def test_operator_inventory_route_is_get_only_and_read_only(
    async_client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin_id = _uuid(901)

    async def fake_inventory():
        return _build_inventory(
            family_rows=[
                *_family_course_rows(_uuid(31), family_name="Route Family")
            ],
        )

    monkeypatch.setattr(
        operator_route.operator_canonical_family_offer_inventory_service,
        "build_canonical_family_offer_commerce_inventory",
        fake_inventory,
        raising=True,
    )
    app.dependency_overrides[permissions.require_admin] = lambda: {
        "id": admin_id,
    }
    try:
        response = await async_client.get(
            "/operator/commerce/family-offers/inventory"
        )
        post_response = await async_client.post(
            "/operator/commerce/family-offers/inventory"
        )
    finally:
        app.dependency_overrides.pop(permissions.require_admin, None)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["schema_version"] == (
        "canonical_family_offer_commerce_inventory_projection_v1"
    )
    assert payload["authority_note"] == "read_only_operator_observability_no_execution"
    assert payload["total_family_count"] == 1
    assert post_response.status_code == 405
