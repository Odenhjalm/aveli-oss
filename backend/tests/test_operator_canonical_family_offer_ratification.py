from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

import pytest

from app import permissions
from app.main import app
from app.routes import operator as operator_route
from app.services import (
    operator_canonical_family_offer_inventory_service as inventory_service,
)
from app.services import (
    operator_canonical_family_offer_ratification_service as service,
)

pytestmark = pytest.mark.anyio("asyncio")


def _uuid(index: int) -> str:
    return str(UUID(int=index))


def _family_course_rows(
    family_id: str,
    *,
    family_name: str = "Family",
    intro: bool = True,
    premium: bool = True,
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    if intro:
        rows.append(
            {
                "course_group_id": family_id,
                "family_name": family_name,
                "family_teacher_id": _uuid(900),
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
                "family_teacher_id": _uuid(900),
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
    title: str = "Family Offer",
    lifecycle_status: str = "active",
    stripe_ready: bool = True,
    checkout_ready: bool = True,
    image_current: bool = True,
    description_ready: bool = True,
    offer_class: str = "intro_transition",
    prepared_current: bool | None = None,
) -> dict[str, object]:
    return {
        "special_offer_id": offer_id,
        "product_title": title,
        "special_offer_teacher_id": _uuid(900),
        "offer_class": offer_class,
        "lifecycle_status": lifecycle_status,
        "sellable": lifecycle_status == "active",
        "price_amount_cents": 7500,
        "price_currency": "sek",
        "checkout_ready": checkout_ready,
        "product_title_ready": bool(title),
        "product_description_ready": description_ready,
        "image_current": image_current,
        "prepared_current": (
            lifecycle_status == "active"
            if prepared_current is None
            else prepared_current
        ),
        "stripe_product_id": "prod_ready" if stripe_ready else None,
        "active_stripe_price_id": "price_ready" if stripe_ready else None,
        "provider_price_mapping_exists": stripe_ready,
        "package_course_id": package_course_id,
        "package_position": 1 if package_course_id else None,
        "package_course_title": "Premium Course" if package_course_id else None,
        "package_course_group_id": family_id if package_course_id else None,
        "package_required_enrollment_source": (
            "purchase" if package_course_id else None
        ),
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


def _build_ratification(
    *,
    family_rows: list[dict[str, object]],
    offer_rows: list[dict[str, object]] | None = None,
    clone_lineage_rows: list[dict[str, object]] | None = None,
):
    inventory = inventory_service.build_canonical_family_offer_commerce_inventory_from_rows(
        family_course_rows=family_rows,
        special_offer_package_rows=offer_rows or [],
        family_binding_rows=[],
        clone_lineage_rows=clone_lineage_rows or [],
        generated_at=datetime(2026, 6, 25, 12, 0, tzinfo=timezone.utc),
        environment="test",
    )
    return service.build_canonical_family_offer_ratification_from_inventory(inventory)


def test_ratification_only_includes_eligible_family_rows() -> None:
    eligible = _uuid(1)
    intro_only = _uuid(2)

    projection = _build_ratification(
        family_rows=[
            *_family_course_rows(eligible, family_name="Eligible"),
            *_family_course_rows(intro_only, family_name="Intro Only", premium=False),
        ],
    )

    assert projection.schema_version == "canonical_family_offer_ratification_projection_v1"
    assert projection.policy.discount_percent == 25
    assert projection.eligible_family_count == 1
    assert [str(row.course_group_id) for row in projection.family_rows] == [eligible]
    assert projection.family_rows[0].recommended_classification == "create_new"


def test_single_ready_candidate_classifies_as_ready() -> None:
    family = _uuid(3)
    offer = _uuid(101)

    projection = _build_ratification(
        family_rows=[*_family_course_rows(family, family_name="Ready")],
        offer_rows=[
            _offer_row(
                offer,
                family_id=family,
                package_course_id=_uuid(20_001),
                title="Ready Family Offer",
            )
        ],
    )

    row = projection.family_rows[0]
    assert row.recommended_classification == "ready"
    assert row.operator_decision_required is False
    assert row.canonical_recommendation.action == "use_existing"
    assert str(row.canonical_recommendation.special_offer_id) == offer
    assert row.existing_candidates[0].title == "Ready Family Offer"
    assert row.existing_candidates[0].package_course_titles == ["Premium Course"]


def test_multiple_candidates_require_operator_decision() -> None:
    family = _uuid(4)

    projection = _build_ratification(
        family_rows=[*_family_course_rows(family, family_name="Multiple")],
        offer_rows=[
            _offer_row(_uuid(111), family_id=family, package_course_id=_uuid(20_011)),
            _offer_row(_uuid(112), family_id=family, package_course_id=_uuid(20_012)),
        ],
    )

    row = projection.family_rows[0]
    assert row.recommended_classification == "operator_decision_required"
    assert row.operator_decision_required is True
    assert row.canonical_recommendation.action == "operator_decision_required"
    assert row.canonical_recommendation.special_offer_id is None
    assert row.decision_reason == (
        "multiple plausible family offer candidates require operator choice"
    )


def test_no_candidate_classifies_as_create_new_with_missing_assets() -> None:
    family = _uuid(5)

    projection = _build_ratification(
        family_rows=[*_family_course_rows(family, family_name="Create")],
    )

    row = projection.family_rows[0]
    assert row.recommended_classification == "create_new"
    assert row.canonical_recommendation.action == "create_new"
    assert row.missing_assets == [
        "canonical_special_offer",
        "canonical_package",
        "openai_hero_image",
        "openai_product_description",
        "stripe_product_price",
        "future_premium_offer_family_binding",
    ]




def test_archived_only_candidates_no_longer_reach_the_clone_branch() -> None:
    one_family = _uuid(6)
    many_family = _uuid(7)

    projection = _build_ratification(
        family_rows=[
            *_family_course_rows(one_family, family_name="One Archived"),
            *_family_course_rows(many_family, family_name="Many Archived"),
        ],
        offer_rows=[
            _offer_row(
                _uuid(121),
                family_id=one_family,
                package_course_id=_uuid(20_021),
                lifecycle_status="archived",
            ),
            _offer_row(
                _uuid(122),
                family_id=many_family,
                package_course_id=_uuid(20_022),
                lifecycle_status="archived",
            ),
            _offer_row(
                _uuid(123),
                family_id=many_family,
                package_course_id=_uuid(20_023),
                lifecycle_status="archived",
            ),
        ],
    )

    rows = {row.family_name: row for row in projection.family_rows}
    for name in ("One Archived", "Many Archived"):
        assert rows[name].existing_candidates == [], name
        assert rows[name].recommended_classification == "create_new", name
        assert rows[name].canonical_recommendation.action == "create_new", name
        assert rows[name].operator_decision_required is False, name


def test_clone_descendant_lineage_no_longer_selects_the_draft_clone() -> None:
    """Start with an archived source and a draft clone bound to its digest."""
    family = _uuid(71)
    source_offer = _uuid(171)
    cloned_offer = _uuid(172)
    premium = _uuid(20_071)

    projection = _build_ratification(
        family_rows=[*_family_course_rows(family, family_name="Clone")],
        offer_rows=[
            _offer_row(
                source_offer,
                family_id=family,
                package_course_id=premium,
                lifecycle_status="archived",
                stripe_ready=False,
                checkout_ready=False,
                image_current=False,
                description_ready=False,
            ),
            _offer_row(
                cloned_offer,
                family_id=family,
                package_course_id=premium,
                lifecycle_status="draft",
                stripe_ready=False,
                checkout_ready=False,
                image_current=False,
                description_ready=False,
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

    row = projection.family_rows[0]
    assert row.existing_candidates == []
    assert row.recommended_classification == "create_new"
    assert row.canonical_recommendation.action == "create_new"
    assert row.operator_decision_required is False


def test_conflicting_clone_descendants_no_longer_require_a_decision() -> None:
    """Treat competing draft clones as unavailable."""
    family = _uuid(72)
    source_offer = _uuid(181)
    first_clone = _uuid(182)
    second_clone = _uuid(183)
    premium = _uuid(20_072)

    projection = _build_ratification(
        family_rows=[*_family_course_rows(family, family_name="Conflict")],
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
                first_clone,
                family_id=family,
                package_course_id=premium,
                lifecycle_status="draft",
                stripe_ready=False,
                checkout_ready=False,
            ),
            _offer_row(
                second_clone,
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
                cloned_offer_id=first_clone,
                idempotency_key_hash="d" * 64,
            ),
            _clone_lineage_row(
                family_id=family,
                source_offer_id=source_offer,
                cloned_offer_id=second_clone,
                idempotency_key_hash="e" * 64,
            ),
        ],
    )

    row = projection.family_rows[0]
    assert row.existing_candidates == []
    assert row.recommended_classification == "create_new"
    assert row.operator_decision_required is False


def test_missing_assets_are_surfaced_for_single_blocked_candidate() -> None:
    family = _uuid(8)

    projection = _build_ratification(
        family_rows=[*_family_course_rows(family, family_name="Blocked")],
        offer_rows=[
            _offer_row(
                _uuid(131),
                family_id=family,
                package_course_id=_uuid(20_031),
                stripe_ready=False,
                image_current=False,
                description_ready=False,
            )
        ],
    )

    row = projection.family_rows[0]
    assert row.recommended_classification == "operator_decision_required"
    assert "stripe_missing" in row.missing_assets
    assert "openai_hero_image" in row.missing_assets
    assert "openai_product_description" in row.missing_assets


def test_single_stale_platform_candidate_is_a_repair_not_a_decision() -> None:
    family = _uuid(9)

    projection = _build_ratification(
        family_rows=[*_family_course_rows(family, family_name="Vit magi")],
        offer_rows=[
            _offer_row(
                _uuid(141),
                family_id=family,
                package_course_id=_uuid(20_041),
                offer_class="intro_transition",
                checkout_ready=False,
                image_current=False,
                prepared_current=False,
            )
        ],
    )

    row = projection.family_rows[0]
    assert row.recommended_classification == "platform_offer_repair"
    assert row.operator_decision_required is False
    assert row.canonical_recommendation.action == "use_existing"
    assert row.canonical_recommendation.special_offer_id == UUID(_uuid(141))
    assert row.canonical_recommendation.recommendation_basis == [
        "single_platform_candidate",
        "readiness_repair_planned_without_decision",
    ]
    assert row.missing_assets == [
        "checkout_not_ready",
        "openai_hero_image",
        "prepared_state_not_current",
    ]
    assert "operator_canonical_decision" not in row.missing_assets
    assert projection.decision_required_count == 0


def test_a_stale_teacher_offer_neither_blocks_nor_asks() -> None:
    family = _uuid(10)

    projection = _build_ratification(
        family_rows=[*_family_course_rows(family, family_name="Teacher")],
        offer_rows=[
            _offer_row(
                _uuid(151),
                family_id=family,
                package_course_id=_uuid(20_051),
                offer_class="teacher_authored",
                checkout_ready=False,
                image_current=False,
                prepared_current=False,
            )
        ],
    )

    row = projection.family_rows[0]
    assert row.existing_candidates == []
    assert row.recommended_classification == "create_new"
    assert row.operator_decision_required is False


def test_a_platform_candidate_whose_price_moved_still_asks_the_operator() -> None:
    """`stripe_missing` is outside the repairable set on purpose: a price or
    mapping that has actually moved is an operator's act, not a repair."""
    family = _uuid(11)

    projection = _build_ratification(
        family_rows=[*_family_course_rows(family, family_name="Moved")],
        offer_rows=[
            _offer_row(
                _uuid(161),
                family_id=family,
                package_course_id=_uuid(20_061),
                offer_class="intro_transition",
                stripe_ready=False,
                checkout_ready=False,
                prepared_current=False,
            )
        ],
    )

    row = projection.family_rows[0]
    assert row.recommended_classification == "operator_decision_required"
    assert "stripe_missing" in row.missing_assets


async def test_operator_ratification_route_is_get_only_and_read_only(
    async_client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin_id = _uuid(901)

    async def fake_ratification():
        return _build_ratification(
            family_rows=[
                *_family_course_rows(_uuid(31), family_name="Route Family")
            ],
        )

    monkeypatch.setattr(
        operator_route.operator_canonical_family_offer_ratification_service,
        "build_canonical_family_offer_ratification",
        fake_ratification,
        raising=True,
    )
    app.dependency_overrides[permissions.require_admin] = lambda: {
        "id": admin_id,
    }
    try:
        response = await async_client.get(
            "/operator/commerce/family-offers/ratification"
        )
        post_response = await async_client.post(
            "/operator/commerce/family-offers/ratification"
        )
    finally:
        app.dependency_overrides.pop(permissions.require_admin, None)

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["schema_version"] == (
        "canonical_family_offer_ratification_projection_v1"
    )
    assert payload["authority_note"] == "read_only_operator_observability_no_execution"
    assert payload["create_new_count"] == 1
    assert post_response.status_code == 405




def _one_family_projection(
    lifecycle_statuses: list[str],
    *,
    offer_class: str = "intro_transition",
):
    """Create an eligible family with offers in the requested states."""
    family = _uuid(4100)
    premium_course = _uuid(abs(hash((family, "premium"))) % 10_000 + 20_000)
    offers = [
        _offer_row(
            _uuid(4200 + index),
            family_id=family,
            package_course_id=premium_course,
            title=f"Offer {index}",
            lifecycle_status=status,
            offer_class=offer_class,
        )
        for index, status in enumerate(lifecycle_statuses)
    ]
    projection = _build_ratification(
        family_rows=_family_course_rows(family, family_name="Regel"),
        offer_rows=offers,
    )
    assert len(projection.family_rows) == 1
    return projection.family_rows[0]


def test_active_platform_offer_is_the_canonical_candidate() -> None:
    """Use the family's own active, ready offer."""
    row = _one_family_projection(["active"])

    assert len(row.existing_candidates) == 1
    assert row.recommended_classification == "ready"
    assert row.canonical_recommendation.action == "use_existing"


def test_an_active_teacher_offer_is_never_the_bound_offer() -> None:
    row = _one_family_projection(["active"], offer_class="teacher_authored")

    assert row.existing_candidates == []
    assert row.recommended_classification == "create_new"
    assert row.operator_decision_required is False
    assert row.canonical_recommendation.action == "create_new"


def test_a_teacher_campaign_does_not_hide_a_stale_platform_offer() -> None:
    family = _uuid(12)
    premium = _uuid(20_012)

    projection = _build_ratification(
        family_rows=[*_family_course_rows(family, family_name="Intuition")],
        offer_rows=[
            _offer_row(
                _uuid(171),
                family_id=family,
                package_course_id=premium,
                title="Diplomerande Spirituell Coach",
                offer_class="teacher_authored",
            ),
            _offer_row(
                _uuid(172),
                family_id=family,
                package_course_id=premium,
                title="Intuition: Spirituell coach steg 1-3",
                offer_class="intro_transition",
                checkout_ready=False,
                image_current=False,
                prepared_current=False,
            ),
        ],
    )

    row = projection.family_rows[0]
    assert [c.special_offer_id for c in row.existing_candidates] == [UUID(_uuid(172))]
    assert row.recommended_classification == "platform_offer_repair"
    assert row.canonical_recommendation.special_offer_id == UUID(_uuid(172))


@pytest.mark.parametrize(
    ("label", "statuses"),
    [
        ("bara förberett (Intuition)", ["prepared"]),
        ("bara utkast", ["draft"]),
        ("utkast och arkiverat (Healing, Tarologi)", ["draft", "archived"]),
        ("bara arkiverade (Änglar)", ["archived", "archived"]),
        ("bara arkiverade (Vit magi)", ["archived", "archived", "archived"]),
        ("inga alls (Manifestera)", []),
    ],
)
def test_families_without_an_active_offer_are_create_new(
    label: str,
    statuses: list[str],
) -> None:
    """Exclude states that a learner cannot purchase."""
    row = _one_family_projection(statuses)

    assert row.existing_candidates == [], label
    assert row.recommended_classification == "create_new", label
    assert row.operator_decision_required is False, label
    assert row.canonical_recommendation.action == "create_new", label


def test_dead_offers_never_reach_the_decision_but_stay_visible_in_inventory() -> None:
    """Keep inventory counts complete while narrowing the eligibility decision."""
    family = _uuid(4300)
    premium_course = _uuid(abs(hash((family, "premium"))) % 10_000 + 20_000)
    offers = [
        _offer_row(
            _uuid(4400 + index),
            family_id=family,
            package_course_id=premium_course,
            lifecycle_status="archived",
        )
        for index in range(3)
    ]
    inventory = inventory_service.build_canonical_family_offer_commerce_inventory_from_rows(
        family_course_rows=_family_course_rows(family, family_name="Sikt"),
        special_offer_package_rows=offers,
        family_binding_rows=[],
        clone_lineage_rows=[],
        generated_at=datetime(2026, 6, 25, 12, 0, tzinfo=timezone.utc),
        environment="test",
    )
    inventory_row = next(
        row for row in inventory.family_rows if str(row.course_group_id) == family
    )
    assert len(inventory_row.existing_special_offers) == 3

    ratification = service.build_canonical_family_offer_ratification_from_inventory(
        inventory
    )
    ratification_row = ratification.family_rows[0]
    assert ratification_row.existing_candidates == []
    assert ratification_row.recommended_classification == "create_new"
