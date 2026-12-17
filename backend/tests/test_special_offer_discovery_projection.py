from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

import pytest

from app.services import discovery_projection_service as service

pytestmark = pytest.mark.anyio("asyncio")


# TEACHER_SPECIAL_OFFER_FIXED_MODEL_IMPLEMENTATION_STEP_1_PRESERVATION_AND_RED
async def test_fixed_model_r10_same_price_distinct_membership_consequence(monkeypatch):
    from backend.tests.test_special_offer_fixed_model_transactions import _buyer, _paid
    from app.repositories import memberships

    free_user = await _buyer()
    paid_user = await _buyer()
    free = await memberships.get_membership(free_user["id"])
    paid = await _paid(paid_user)
    projections = []
    for user, row in ((free_user, free), (paid_user, paid)):
        await _install_projection_fakes(
            monkeypatch, offer_row=_offer_row(checkout_available=True), membership_row=row,
        )
        monkeypatch.setattr(
            service.special_offer_checkout_availability,
            "is_special_offer_checkout_available", lambda row: True,
        )
        view = await service.read_special_offer_package_view(_uuid(1), current_user=user)
        projections.append(view.model_dump(mode="json")["item"])
    assert projections[0]["formatted_price"] == projections[1]["formatted_price"] == "449 kr"
    assert projections[0]["cta"] != projections[1]["cta"], (
        "R10: canonical FREE and verified PAID receive identical purchase meaning at the same total"
    )


class _FakeConnectionContext:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, exc_type, exc, tb):
        return None


class _FakePool:
    def connection(self):
        return _FakeConnectionContext()


class _FakeStorage:
    def public_url(self, path: str) -> str:
        return f"https://media.test/{path}"


class _CapturingCursor:
    def __init__(
        self,
        *,
        fetchone_row: dict | None = None,
        fetchall_rows: list[list[dict]] | None = None,
    ) -> None:
        self.fetchone_row = fetchone_row
        self._fetchall_rows = list(fetchall_rows or [])
        self.executions: list[tuple[str, list]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return None

    async def execute(self, query, params=None):
        self.executions.append((query, list(params or [])))

    async def fetchone(self):
        return self.fetchone_row

    async def fetchall(self):
        if self._fetchall_rows:
            return self._fetchall_rows.pop(0)
        return []


class _CapturingConnection:
    def __init__(self, cursor: _CapturingCursor) -> None:
        self._cursor = cursor

    def cursor(self, *args, **kwargs):
        del args, kwargs
        return self._cursor


def _uuid(value: int) -> UUID:
    return UUID(int=value)


def _course_row(index: int) -> dict:
    course_id = _uuid(100 + index)
    family_id = _uuid(500 + index)
    cover_media_id = _uuid(700 + index)
    return {
        "id": course_id,
        "slug": f"course-{index}",
        "title": f"Course {index}",
        "teacher": {"user_id": _uuid(900), "display_name": "Aveli Teacher"},
        "family": {"id": family_id, "name": f"Family {index}"},
        "course_group_id": family_id,
        "group_position": index,
        "cover_media_id": cover_media_id,
        "cover": {
            "media_id": cover_media_id,
            "state": "ready",
            "resolved_url": f"https://media.test/course-{index}.jpg",
        },
        "price_amount_cents": 19900,
        "drip_enabled": False,
        "drip_interval_days": None,
        "required_enrollment_source": "purchase",
        "enrollable": True,
        "purchasable": True,
        "description": f"Course description {index}",
    }


def _offer_row(
    *,
    special_offer_id: int = 1,
    teacher_id: int = 900,
    product_title: str = "Package Title",
    image_current: bool = True,
    checkout_ready: bool = True,
    checkout_available: bool = False,
    product_description: str | None = "A coherent package description.",
) -> dict:
    source_art_generation_id = _uuid(43 + special_offer_id)
    return {
        "special_offer_id": _uuid(special_offer_id),
        "offer_class": "teacher_authored",
        "teacher_id": _uuid(teacher_id),
        # The candidate SQL always selects the terms columns; legacy is NULL.
        "terms_version": None,
        "education_duration_months": None,
        "included_membership_months": None,
        "price_amount_cents": 44900,
        "price_currency": "sek",
        "product_title": product_title,
        "product_description": product_description,
        "product_tagline": "Curated package",
        "state_hash": "state-hash",
        "prepared_state_hash": "state-hash",
        "prepared_at": datetime.now(timezone.utc),
        "stripe_product_id": "prod_test",
        "active_stripe_price_id": "price_test",
        "sellable": True,
        "lifecycle_status": "active",
        "active_output_id": _uuid(2000 + special_offer_id),
        "active_media_asset_id": _uuid(3000 + special_offer_id),
        "active_compositor_version": "landscape_luxury_hybrid_v1",
        "active_output_width": 1600,
        "active_output_height": 1000,
        "active_output_aspect_ratio": 1.6,
        "active_output_source_art_generation_id": source_art_generation_id,
        "active_source_art_generation_id": source_art_generation_id,
        "active_source_art_profile": "special_offer_key_art_source_v1",
        "active_source_art_input_hash": "source-input-hash",
        "package_description_generation_id": _uuid(7700 + special_offer_id),
        "image_current": image_current,
        "checkout_ready": checkout_ready,
        "checkout_available": checkout_available,
        "product_title_ready": True,
        "product_description_ready": product_description is not None,
        "product_surface_ready_for_prepare": product_description is not None,
        "product_surface_ready_for_discovery": product_description is not None,
        "discovery_ready": image_current and product_description is not None,
        "teacher_display_name": "Aveli Teacher",
        "active_media_type": "image",
        "active_media_purpose": "special_offer_composite_image",
        "active_media_state": "ready",
        "active_media_playback_format": "jpg",
        "active_media_playback_object_path": (
            f"dev/owner/local-runtime/special-offer-{special_offer_id}.jpg"
        ),
        "active_media_content_hash": "image-content-hash",
    }


def _offer_course_rows(special_offer_id: int = 1) -> list[dict]:
    return [
        {
            "special_offer_id": _uuid(special_offer_id),
            "course_id": _uuid((special_offer_id * 1000) + 201 + index),
            "position": index + 1,
            "slug": f"included-course-{special_offer_id}-{index + 1}",
            "title": f"Included Course {special_offer_id}.{index + 1}",
            "description": f"Public description {special_offer_id}.{index + 1}",
            "group_position": index + 1,
            "lesson_count": (index + 1) * 4,
            "exercise_count": index + 1,
            "cover_media_id": _uuid((special_offer_id * 1000) + 301 + index),
            "cover_content_hash": (
                f"cover-hash-{index + 1}"
                if special_offer_id == 1
                else f"cover-hash-{special_offer_id}-{index + 1}"
            ),
        }
        for index in range(3)
    ]


async def _install_projection_fakes(
    monkeypatch: pytest.MonkeyPatch,
    *,
    offer_row: dict | None = None,
    offer_rows: list[dict] | None = None,
    course_rows: list[dict] | None = None,
    offer_course_rows: list[dict] | None = None,
    structure_summary: dict | None = None,
    structure_rows: list[dict] | None = None,
    membership_row: dict | None = None,
    package_description: str | None = "En godkänd svensk paketberättelse.",
    package_description_current: bool = True,
) -> None:
    monkeypatch.setattr(service, "pool", _FakePool())
    monkeypatch.setattr(
        service.special_offer_public_openability_service.storage_service,
        "get_storage_service",
        lambda bucket: _FakeStorage(),
    )

    async def fake_list_public_courses(**kwargs):
        del kwargs
        return (
            course_rows
            if course_rows is not None
            else [_course_row(i) for i in range(1, 4)]
        )

    async def fake_list_offer_candidates(conn, *, limit, teacher_id=None):
        del conn, limit, teacher_id
        if offer_rows is not None:
            return offer_rows
        return [] if offer_row is None else [offer_row]

    async def fake_get_offer_candidate(conn, special_offer_id, *, teacher_id=None):
        del conn, special_offer_id, teacher_id
        return offer_row

    async def fake_list_offer_course_previews(
        conn,
        special_offer_ids,
        *,
        teacher_id=None,
    ):
        del conn, special_offer_ids, teacher_id
        return (
            offer_course_rows if offer_course_rows is not None else _offer_course_rows()
        )

    async def fake_current_package_description(conn, *, special_offer_id):
        del conn, special_offer_id
        if package_description is None or not package_description_current:
            return None
        runtime_cls = getattr(
            service.special_offer_package_description_service,
            "SpecialOfferPackageDescriptionRuntimeProjection",
        )
        return runtime_cls(
            package_description=package_description,
            lineage={
                "generation_id": str(_uuid(88)),
                "description_profile": "special_offer_package_description_v1",
                "runtime_language": "sv-SE",
                "input_hash": "a" * 64,
                "prompt_template_version": (
                    "special_offer_package_description_prompt_v1"
                ),
                "prompt_template_hash": "b" * 64,
                "generated_text_hash": "c" * 64,
                "moderation_status": "approved",
                "current": package_description_current,
            },
        )

    async def fake_structure_summary(conn, special_offer_id, *, teacher_id=None):
        del conn, special_offer_id, teacher_id
        return structure_summary or {
            "included_lesson_count": 12,
            "included_exercise_count": 5,
            "total_duration_seconds": None,
        }

    async def fake_package_structure(
        conn,
        special_offer_id,
        *,
        teacher_id=None,
        include_titles=False,
    ):
        del conn, special_offer_id, teacher_id
        if structure_rows is not None:
            return structure_rows
        return [
            {
                "course_position": 1,
                "course_title": "Included Course 1.1",
                "lesson_position": 1,
                "lesson_label_source": "Introduktion" if include_titles else None,
                "exercise_position": 1,
                "exercise_label_source": ("Beskyddscirkel" if include_titles else None),
            },
            {
                "course_position": 1,
                "course_title": "Included Course 1.1",
                "lesson_position": 1,
                "lesson_label_source": "Introduktion" if include_titles else None,
                "exercise_position": 2,
                "exercise_label_source": (
                    "Reflektionsövning" if include_titles else None
                ),
            },
            {
                "course_position": 1,
                "course_title": "Included Course 1.1",
                "lesson_position": 2,
                "lesson_label_source": "Skyddscirkeln" if include_titles else None,
                "exercise_position": None,
                "exercise_label_source": None,
            },
            {
                "course_position": 2,
                "course_title": "Included Course 1.2",
                "lesson_position": 1,
                "lesson_label_source": "Ritual 1" if include_titles else None,
                "exercise_position": None,
                "exercise_label_source": None,
            },
        ]

    async def fake_get_membership(user_id, *, conn=None):
        del user_id, conn
        return membership_row

    async def fake_compact_teacher_identity(teacher_id):
        del teacher_id
        return None

    async def fake_resolve_course_cover(*, course_id, cover_media_id):
        del course_id
        return {
            "media_id": cover_media_id,
            "state": "ready",
            "resolved_url": f"https://media.test/{cover_media_id}.jpg",
        }

    monkeypatch.setattr(
        service.courses_service,
        "list_public_courses",
        fake_list_public_courses,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "list_special_offer_discovery_candidates",
        fake_list_offer_candidates,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "get_special_offer_discovery_candidate",
        fake_get_offer_candidate,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "list_special_offer_discovery_course_previews",
        fake_list_offer_course_previews,
    )
    monkeypatch.setattr(
        service.courses_service,
        "resolve_course_cover",
        fake_resolve_course_cover,
    )
    monkeypatch.setattr(
        service.special_offer_package_description_service,
        "read_current_package_description_projection",
        fake_current_package_description,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "get_special_offer_package_structure_summary",
        fake_structure_summary,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "list_special_offer_package_structure",
        fake_package_structure,
    )
    monkeypatch.setattr(
        service.memberships_repo,
        "get_membership",
        fake_get_membership,
    )
    monkeypatch.setattr(
        service.teacher_identity_service,
        "get_compact_public_projection",
        fake_compact_teacher_identity,
    )


async def test_package_structure_summary_query_returns_only_safe_aggregates():
    offer_id = str(_uuid(1))
    teacher_id = str(_uuid(900))
    cursor = _CapturingCursor(
        fetchone_row={
            "included_lesson_count": 7,
            "included_exercise_count": 3,
            "total_duration_seconds": None,
        }
    )

    result = (
        await service.special_offers_repo.get_special_offer_package_structure_summary(
            _CapturingConnection(cursor),
            offer_id,
            teacher_id=teacher_id,
        )
    )

    query, params = cursor.executions[-1]
    assert result == {
        "included_lesson_count": 7,
        "included_exercise_count": 3,
        "total_duration_seconds": None,
    }
    assert "JOIN app.special_offers AS so" in query
    assert "c.teacher_id = so.teacher_id" in query
    assert "soc.special_offer_id = %s::uuid" in query
    assert "so.teacher_id = %s::uuid" in query
    assert "l.retired = false" in query
    assert "e.retired = false" in query
    assert " as lesson_id" not in query.lower()
    assert " as exercise_id" not in query.lower()
    assert "lesson_title" not in query
    assert "exercise_title" not in query
    assert "content_document" not in query
    assert "content_markdown" not in query
    assert "playback_object_path" not in query
    assert "content_hash" not in query
    assert "preview_lesson_id" not in query
    assert "preview_source_hash" not in query
    assert "lesson_contents" not in query
    assert params == [offer_id, teacher_id]


async def test_package_structure_query_public_mode_omits_named_identity_columns():
    offer_id = str(_uuid(1))
    teacher_id = str(_uuid(900))
    cursor = _CapturingCursor(
        fetchall_rows=[
            [
                {
                    "course_position": 1,
                    "course_title": "Course",
                    "lesson_position": 1,
                    "lesson_label_source": None,
                    "exercise_position": 1,
                    "exercise_label_source": None,
                }
            ]
        ],
    )

    result = await service.special_offers_repo.list_special_offer_package_structure(
        _CapturingConnection(cursor),
        offer_id,
        teacher_id=teacher_id,
        include_titles=False,
    )

    query, params = cursor.executions[-1]
    assert result[0]["lesson_position"] == 1
    assert result[0]["exercise_position"] == 1
    assert "JOIN app.special_offers AS so" in query
    assert "c.teacher_id = so.teacher_id" in query
    assert "soc.special_offer_id = %s::uuid" in query
    assert "so.teacher_id = %s::uuid" in query
    assert "l.retired = false" in query
    assert "e.retired = false" in query
    assert " AS lesson_id" not in query
    assert " AS exercise_id" not in query
    assert "l.lesson_title" not in query
    assert "e.exercise_title" not in query
    assert "content_document" not in query
    assert "content_markdown" not in query
    assert "playback_object_path" not in query
    assert "content_hash" not in query
    assert "preview_lesson_id" not in query
    assert "preview_source_hash" not in query
    assert "lesson_contents" not in query
    assert params == [offer_id, teacher_id]


async def test_package_structure_query_named_mode_returns_titles_and_preview_fingerprint():
    offer_id = str(_uuid(1))
    teacher_id = str(_uuid(900))
    cursor = _CapturingCursor(fetchall_rows=[[]])

    await service.special_offers_repo.list_special_offer_package_structure(
        _CapturingConnection(cursor),
        offer_id,
        teacher_id=teacher_id,
        include_titles=True,
    )

    query, params = cursor.executions[-1]
    assert "l.lesson_title AS lesson_label_source" in query
    assert "e.exercise_title AS exercise_label_source" in query
    assert " AS lesson_id" not in query
    assert " AS exercise_id" not in query
    assert "l.id AS preview_lesson_id" in query
    assert "LEFT JOIN app.lesson_contents AS lc ON lc.lesson_id = l.id" in query
    assert (
        "md5(jsonb_build_array( l.lesson_title, lc.content_document, "
        "lc.content_markdown )::text) AS preview_source_hash"
    ) in " ".join(query.split())
    assert query.count("lc.content_document") == 1
    assert query.count("lc.content_markdown") == 1
    assert "playback_object_path" not in query
    assert "content_hash" not in query
    assert params == [offer_id, teacher_id]


async def test_mixed_discovery_serializes_typed_course_and_special_offer_items(
    monkeypatch,
):
    await _install_projection_fakes(monkeypatch, offer_row=_offer_row())

    feed = await service.read_typed_discovery_feed(
        surface="course_catalog",
        limit=12,
    )
    payload = feed.model_dump(mode="json")

    assert payload["items"][0]["type"] == "course"
    assert "course" in payload["items"][0]
    assert "product_title" not in payload["items"][0]

    special_offer_items = [
        item for item in payload["items"] if item["type"] == "special_offer"
    ]
    assert len(special_offer_items) == 1
    assert "course" not in special_offer_items[0]
    assert special_offer_items[0]["product_title"] == "Package Title"
    assert special_offer_items[0]["package_description"] == (
        "En godkänd svensk paketberättelse."
    )
    assert special_offer_items[0]["included_course_count"] == 3


async def test_aveli_journey_returns_all_courses_without_special_offer_mix(
    monkeypatch,
):
    course_rows = [_course_row(index) for index in range(1, 31)]
    observed_limits: list[int | None] = []

    async def fake_list_public_courses(**kwargs):
        observed_limits.append(kwargs.get("limit"))
        assert kwargs.get("order_mode") == "catalog"
        assert kwargs.get("teacher_id") is None
        limit = kwargs.get("limit")
        if limit is None:
            return course_rows
        return course_rows[: int(limit)]

    async def fail_list_offer_candidates(*args, **kwargs):
        del args, kwargs
        raise AssertionError("aveli_journey must not read special offer candidates")

    monkeypatch.setattr(
        service.courses_service,
        "list_public_courses",
        fake_list_public_courses,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "list_special_offer_discovery_candidates",
        fail_list_offer_candidates,
    )

    feed = await service.read_typed_discovery_feed(surface="aveli_journey")

    assert observed_limits == [None]
    assert len(feed.items) == 30
    assert {item.type for item in feed.items} == {"course"}
    assert feed.metadata.course_count == 30
    assert feed.metadata.special_offer_count == 0

    limited = await service.read_typed_discovery_feed(
        surface="aveli_journey",
        limit=12,
    )

    assert observed_limits == [None, 12]
    assert len(limited.items) == 12
    assert {item.type for item in limited.items} == {"course"}
    assert limited.metadata.course_count == 12
    assert limited.metadata.special_offer_count == 0


async def test_course_catalog_featured_packages_preserve_backend_offer_order(
    monkeypatch,
):
    await _install_projection_fakes(
        monkeypatch,
        offer_rows=[
            _offer_row(special_offer_id=2, product_title="Alpha Package"),
            _offer_row(special_offer_id=3, product_title="Beta Package"),
        ],
        offer_course_rows=[
            *_offer_course_rows(2),
            *_offer_course_rows(3),
        ],
    )

    feed = await service.read_course_catalog_featured_packages(limit=2)

    assert feed.surface == "course_catalog"
    assert feed.metadata.algorithm_version == (
        service.COURSE_CATALOG_FEATURED_PACKAGES_ALGORITHM_VERSION
    )
    assert feed.metadata.course_count == 0
    assert feed.metadata.special_offer_count == 2
    assert [item.type for item in feed.items] == ["special_offer", "special_offer"]
    assert [str(item.id) for item in feed.items] == [
        str(_uuid(2)),
        str(_uuid(3)),
    ]
    assert [item.product_title for item in feed.items] == [
        "Alpha Package",
        "Beta Package",
    ]
    assert [item.placement.position for item in feed.items] == [0, 1]
    assert {item.placement.algorithm_version for item in feed.items} == {
        service.COURSE_CATALOG_FEATURED_PACKAGES_ALGORITHM_VERSION
    }


async def test_teacher_scoped_discovery_passes_teacher_to_courses_and_offers(
    monkeypatch,
):
    await _install_projection_fakes(monkeypatch, offer_row=_offer_row())
    teacher_id = str(_uuid(900))
    observed: dict[str, object] = {}

    async def fake_list_public_courses(**kwargs):
        observed["courses_teacher_id"] = kwargs.get("teacher_id")
        return [_course_row(index) for index in range(1, 4)]

    async def fake_list_offer_candidates(conn, *, limit, teacher_id=None):
        del conn, limit
        observed["offer_candidates_teacher_id"] = teacher_id
        return [_offer_row()]

    async def fake_list_offer_course_previews(
        conn,
        special_offer_ids,
        *,
        teacher_id=None,
    ):
        del conn, special_offer_ids
        observed["offer_courses_teacher_id"] = teacher_id
        return _offer_course_rows()

    monkeypatch.setattr(
        service.courses_service,
        "list_public_courses",
        fake_list_public_courses,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "list_special_offer_discovery_candidates",
        fake_list_offer_candidates,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "list_special_offer_discovery_course_previews",
        fake_list_offer_course_previews,
    )

    feed = await service.read_typed_discovery_feed(
        surface="course_catalog",
        limit=12,
        teacher_id=teacher_id,
    )

    assert observed == {
        "courses_teacher_id": teacher_id,
        "offer_candidates_teacher_id": teacher_id,
        "offer_courses_teacher_id": teacher_id,
    }
    assert {item.type for item in feed.items} == {"course", "special_offer"}
    assert feed.metadata.candidate_set_hash


async def test_teacher_scoped_featured_packages_pass_teacher_to_offer_projection(
    monkeypatch,
):
    await _install_projection_fakes(monkeypatch, offer_row=_offer_row())
    teacher_id = str(_uuid(900))
    observed: dict[str, object] = {}

    async def fake_list_offer_candidates(conn, *, limit, teacher_id=None):
        del conn, limit
        observed["offer_candidates_teacher_id"] = teacher_id
        return [_offer_row()]

    async def fake_list_offer_course_previews(
        conn,
        special_offer_ids,
        *,
        teacher_id=None,
    ):
        del conn, special_offer_ids
        observed["offer_courses_teacher_id"] = teacher_id
        return _offer_course_rows()

    monkeypatch.setattr(
        service.special_offers_repo,
        "list_special_offer_discovery_candidates",
        fake_list_offer_candidates,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "list_special_offer_discovery_course_previews",
        fake_list_offer_course_previews,
    )

    feed = await service.read_course_catalog_featured_packages(
        limit=2,
        teacher_id=teacher_id,
    )

    assert observed == {
        "offer_candidates_teacher_id": teacher_id,
        "offer_courses_teacher_id": teacher_id,
    }
    assert [item.type for item in feed.items] == ["special_offer"]
    assert feed.metadata.special_offer_count == 1


async def test_package_view_public_reads_do_not_scope_by_teacher_identity(
    monkeypatch,
):
    await _install_projection_fakes(monkeypatch, offer_row=_offer_row())
    owner_teacher_id = str(_uuid(900))
    non_owner_teacher_id = str(_uuid(901))
    observed: list[tuple[str, object]] = []

    async def fake_get_offer_candidate(conn, special_offer_id, *, teacher_id=None):
        del conn, special_offer_id
        observed.append(("offer_candidate", teacher_id))
        if teacher_id == non_owner_teacher_id:
            return None
        return _offer_row()

    async def fake_list_offer_course_previews(
        conn,
        special_offer_ids,
        *,
        teacher_id=None,
    ):
        del conn, special_offer_ids
        observed.append(("offer_courses", teacher_id))
        if teacher_id == non_owner_teacher_id:
            return []
        return _offer_course_rows()

    async def fake_structure_summary(conn, special_offer_id, *, teacher_id=None):
        del conn, special_offer_id
        observed.append(("structure_summary", teacher_id))
        if teacher_id == non_owner_teacher_id:
            return {
                "included_lesson_count": 0,
                "included_exercise_count": 0,
                "total_duration_seconds": None,
            }
        return {
            "included_lesson_count": 12,
            "included_exercise_count": 5,
            "total_duration_seconds": None,
        }

    async def fake_package_structure(
        conn,
        special_offer_id,
        *,
        teacher_id=None,
        include_titles=False,
    ):
        del conn, special_offer_id, include_titles
        observed.append(("package_structure", teacher_id))
        if teacher_id == non_owner_teacher_id:
            return []
        return []

    async def fake_get_membership(user_id, *, conn=None):
        del user_id, conn
        return None

    monkeypatch.setattr(
        service.special_offers_repo,
        "get_special_offer_discovery_candidate",
        fake_get_offer_candidate,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "list_special_offer_discovery_course_previews",
        fake_list_offer_course_previews,
    )
    monkeypatch.setattr(
        service.memberships_repo,
        "get_membership",
        fake_get_membership,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "get_special_offer_package_structure_summary",
        fake_structure_summary,
    )
    monkeypatch.setattr(
        service.special_offers_repo,
        "list_special_offer_package_structure",
        fake_package_structure,
    )

    anonymous_view = await service.read_special_offer_package_view(_uuid(1))
    owner_view = await service.read_special_offer_package_view(
        _uuid(1),
        current_user={"id": owner_teacher_id, "role": "teacher"},
    )
    non_owner_view = await service.read_special_offer_package_view(
        _uuid(1),
        current_user={"id": non_owner_teacher_id, "role": "teacher"},
    )

    assert anonymous_view.item.id == owner_view.item.id == non_owner_view.item.id
    assert anonymous_view.structure_visibility == "public_named"
    assert owner_view.structure_visibility == "public_named"
    assert non_owner_view.structure_visibility == "public_named"
    assert observed == [
        ("offer_candidate", None),
        ("offer_courses", None),
        ("structure_summary", None),
        ("package_structure", None),
        ("offer_candidate", None),
        ("offer_courses", None),
        ("structure_summary", None),
        ("package_structure", None),
        ("offer_candidate", None),
        ("offer_courses", None),
        ("structure_summary", None),
        ("package_structure", None),
    ]


async def test_checkout_ready_and_checkout_available_remain_distinct(monkeypatch):
    monkeypatch.setattr(
        service.special_offer_checkout_availability.settings,
        "special_offer_checkout_enabled",
        False,
    )
    await _install_projection_fakes(
        monkeypatch,
        offer_row=_offer_row(checkout_ready=True, checkout_available=False),
    )

    preview = await service.read_special_offer_package_preview(_uuid(1))
    item = preview.item

    assert item.checkout_ready is True
    assert item.checkout_available is False
    assert item.readiness.checkout_ready is True
    assert item.readiness.checkout_available is False
    assert item.cta.type == "view_package"
    assert item.cta.action == {
        "type": "special_offer_package",
        "special_offer_id": str(_uuid(1)),
    }


async def test_checkout_available_uses_shared_kill_switch_predicate(monkeypatch):
    monkeypatch.setattr(
        service.special_offer_checkout_availability.settings,
        "special_offer_checkout_enabled",
        True,
    )
    await _install_projection_fakes(
        monkeypatch,
        offer_row=_offer_row(checkout_ready=True, checkout_available=False),
    )

    preview = await service.read_special_offer_package_preview(_uuid(1))
    item = preview.item

    assert item.checkout_ready is True
    assert item.checkout_available is True
    assert item.readiness.checkout_available is True


async def test_stale_special_offer_image_is_omitted_from_mixed_feed(monkeypatch):
    await _install_projection_fakes(
        monkeypatch,
        offer_row=_offer_row(image_current=False),
    )

    feed = await service.read_typed_discovery_feed(
        surface="course_catalog",
        limit=12,
    )

    assert [item.type for item in feed.items] == ["course", "course", "course"]
    assert feed.metadata.special_offer_count == 0


async def test_package_preview_omits_internal_lineage_and_hash_refs(monkeypatch):
    await _install_projection_fakes(monkeypatch, offer_row=_offer_row())

    preview = await service.read_special_offer_package_preview(_uuid(1))
    item = preview.item
    payload = preview.model_dump(mode="json")

    assert item.image is not None
    assert item.image.resolved_url == (
        "https://media.test/dev/owner/local-runtime/special-offer-1.jpg"
    )
    assert "image_lineage" not in payload["item"]
    assert "package_description_lineage" not in payload["item"]
    assert "source_art_generation_id" not in payload["item"]["image"]
    assert "content_hash" not in payload["item"]["image"]
    assert all(
        "cover_content_hash" not in course
        for course in payload["item"]["included_courses"]
    )


async def test_package_view_serializes_public_package_shell(monkeypatch):
    await _install_projection_fakes(monkeypatch, offer_row=_offer_row())

    package_view = await service.read_special_offer_package_view(_uuid(1))
    payload = package_view.model_dump(mode="json")

    assert payload["item"]["type"] == "special_offer"
    assert payload["item"]["formatted_price"] == "449 kr"
    assert payload["item"]["placement"]["surface"] == "package_view"
    assert payload["included_lesson_count"] == 12
    assert payload["included_exercise_count"] == 5
    assert payload["total_duration_seconds"] is None
    assert payload["structure_visibility"] == "public_named"
    assert payload["courses"][0]["course_position"] == 1
    assert payload["courses"][0]["course_title"] == "Included Course 1.1"
    assert payload["courses"][0]["lessons"][0]["label"] == "Introduktion"
    assert payload["courses"][0]["lessons"][1]["label"] == "Skyddscirkeln"
    assert payload["courses"][0]["lessons"][0]["exercises"][0]["label"] == (
        "Beskyddscirkel"
    )
    assert payload["courses"][0]["lessons"][0]["exercises"][1]["label"] == (
        "Reflektionsövning"
    )
    assert payload["metadata"]["projection_version"] == (
        service.PACKAGE_VIEW_PROJECTION_VERSION
    )
    assert payload["metadata"]["projection_hash"]
    assert "lesson_overview" not in payload
    assert "lesson_title" not in str(payload).lower()
    assert "lesson_id" not in str(payload).lower()
    assert "lesson_position" not in str(payload).lower()
    assert "exercise_title" not in str(payload).lower()
    assert "exercise_id" not in str(payload).lower()
    assert "content_document" not in str(payload).lower()
    assert "content_markdown" not in str(payload).lower()
    assert "playback_object_path" not in str(payload).lower()
    assert payload["item"]["included_courses"][0]["description"] == (
        "Public description 1.1"
    )
    assert payload["item"]["included_courses"][0]["lesson_count"] == 4
    assert payload["item"]["included_courses"][0]["exercise_count"] == 1
    assert [course["title"] for course in payload["item"]["included_courses"]] == [
        "Included Course 1.1",
        "Included Course 1.2",
        "Included Course 1.3",
    ]


async def test_package_view_authenticated_non_member_sees_public_named_structure(
    monkeypatch,
):
    await _install_projection_fakes(
        monkeypatch,
        offer_row=_offer_row(),
        membership_row={"status": "inactive", "expires_at": None},
    )

    package_view = await service.read_special_offer_package_view(
        _uuid(1),
        current_user={"id": str(_uuid(901)), "role": "member"},
    )
    payload = package_view.model_dump(mode="json")

    assert payload["structure_visibility"] == "public_named"
    assert payload["courses"][0]["lessons"][0]["label"] == "Introduktion"
    assert payload["courses"][0]["lessons"][0]["exercises"][0]["label"] == (
        "Beskyddscirkel"
    )
    assert "content_document" not in str(payload).lower()


async def test_package_view_active_member_receives_named_structure_titles_only(
    monkeypatch,
):
    await _install_projection_fakes(
        monkeypatch,
        offer_row=_offer_row(),
        membership_row={"status": "active", "expires_at": None},
    )

    package_view = await service.read_special_offer_package_view(
        _uuid(1),
        current_user={"id": str(_uuid(901)), "role": "member"},
    )
    payload = package_view.model_dump(mode="json")

    assert payload["structure_visibility"] == "member_named"
    assert payload["courses"][0]["lessons"][0]["label"] == "Introduktion"
    assert payload["courses"][0]["lessons"][1]["label"] == "Skyddscirkeln"
    assert payload["courses"][1]["lessons"][0]["label"] == "Ritual 1"
    assert payload["courses"][0]["lessons"][0]["exercises"][0]["label"] == (
        "Beskyddscirkel"
    )
    assert payload["courses"][0]["lessons"][0]["exercises"][1]["label"] == (
        "Reflektionsövning"
    )
    assert "lesson_overview" not in payload
    assert "lesson_id" not in str(payload).lower()
    assert "exercise_id" not in str(payload).lower()
    assert "content_document" not in str(payload).lower()
    assert "content_markdown" not in str(payload).lower()
    assert "playback_object_path" not in str(payload).lower()


async def test_package_view_missing_offer_still_returns_not_found(monkeypatch):
    await _install_projection_fakes(monkeypatch, offer_row=None)

    with pytest.raises(service.DiscoveryProjectionError) as exc_info:
        await service.read_special_offer_package_view(
            _uuid(999),
            current_user={"id": str(_uuid(901)), "role": "teacher"},
        )

    assert exc_info.value.error_code == "special_offer_not_found"
    assert exc_info.value.status_code == 404


async def test_package_view_fails_closed_when_offer_is_not_discoverable(monkeypatch):
    await _install_projection_fakes(
        monkeypatch,
        offer_row=_offer_row(image_current=False),
    )

    with pytest.raises(service.DiscoveryProjectionError) as exc_info:
        await service.read_special_offer_package_view(_uuid(1))

    assert exc_info.value.error_code == "special_offer_package_view_unavailable"
    assert exc_info.value.status_code == 409


async def test_package_view_fails_closed_when_public_image_url_cannot_resolve(
    monkeypatch,
):
    await _install_projection_fakes(monkeypatch, offer_row=_offer_row())
    monkeypatch.setattr(
        service.special_offer_public_openability_service.storage_service,
        "get_storage_service",
        lambda _bucket: type(
            "BlankPublicStorage",
            (),
            {"public_url": lambda _self, _path: ""},
        )(),
    )

    with pytest.raises(service.DiscoveryProjectionError) as exc_info:
        await service.read_special_offer_package_view(_uuid(1))

    assert exc_info.value.error_code == "special_offer_package_view_unavailable"
    assert exc_info.value.status_code == 409


async def test_placement_metadata_is_stable_and_offer_is_not_first(monkeypatch):
    await _install_projection_fakes(monkeypatch, offer_row=_offer_row())

    first = await service.read_typed_discovery_feed(
        surface="course_catalog",
        limit=12,
    )
    second = await service.read_typed_discovery_feed(
        surface="course_catalog",
        limit=12,
    )

    assert first.metadata.candidate_set_hash == second.metadata.candidate_set_hash
    assert first.metadata.algorithm_version == service.DISCOVERY_ALGORITHM_VERSION
    assert first.metadata.density_policy_version == (
        service.DISCOVERY_DENSITY_POLICY_VERSION
    )
    offer_positions = [
        item.placement.position for item in first.items if item.type == "special_offer"
    ]
    assert offer_positions == [2]


async def test_package_preview_fails_closed_without_canonical_description(monkeypatch):
    await _install_projection_fakes(
        monkeypatch,
        offer_row=_offer_row(),
        package_description=None,
    )

    with pytest.raises(service.DiscoveryProjectionError) as exc_info:
        await service.read_special_offer_package_preview(_uuid(1))

    assert exc_info.value.error_code == "special_offer_package_preview_unavailable"
    assert exc_info.value.status_code == 409


async def test_package_preview_fails_closed_for_stale_ai_description(monkeypatch):
    await _install_projection_fakes(
        monkeypatch,
        offer_row=_offer_row(),
        package_description_current=False,
    )

    with pytest.raises(service.DiscoveryProjectionError) as exc_info:
        await service.read_special_offer_package_preview(_uuid(1))

    assert exc_info.value.error_code == "special_offer_package_preview_unavailable"
    assert exc_info.value.status_code == 409


async def test_package_course_preview_query_orders_by_family_step():
    offer_id = str(_uuid(1))
    cursor = _CapturingCursor(fetchall_rows=[[]])

    await service.special_offers_repo.list_special_offer_discovery_course_previews(
        _CapturingConnection(cursor),
        [offer_id],
    )

    query, _ = cursor.executions[-1]
    assert "c.group_position ASC NULLS LAST" in query
    assert query.index("c.group_position ASC NULLS LAST") < query.index(
        "soc.position ASC"
    )


async def test_package_structure_query_orders_by_family_step():
    offer_id = str(_uuid(1))
    cursor = _CapturingCursor(fetchall_rows=[[]])

    await service.special_offers_repo.list_special_offer_package_structure(
        _CapturingConnection(cursor),
        offer_id,
        include_titles=False,
    )

    query, _ = cursor.executions[-1]
    assert "c.group_position ASC NULLS LAST" in query
    assert query.index("c.group_position ASC NULLS LAST") < query.index(
        "soc.position ASC,"
    )


async def test_package_view_active_member_is_never_offered_membership(monkeypatch):
    from backend.tests.test_special_offer_fixed_model_transactions import _buyer, _paid
    user = await _buyer()
    paid = await _paid(user)
    await _install_projection_fakes(
        monkeypatch,
        offer_row=_offer_row(checkout_available=True),
        membership_row=paid,
    )
    monkeypatch.setattr(
        service.special_offer_checkout_availability,
        "is_special_offer_checkout_available",
        lambda row: True,
    )

    package_view = await service.read_special_offer_package_view(
        _uuid(1),
        current_user=user,
    )
    payload = package_view.model_dump(mode="json")

    cta = payload["item"]["cta"]
    assert cta["type"] == "buy_package"
    assert cta["enabled"] is True
    assert cta["action"]["type"] == "special_offer_checkout"
    assert cta["action"]["label"] == "Köp erbjudandet nu"
    assert cta["action"]["buyer_class"] == "CURRENT_PAID"
    assert "Ingen extra medlemsperiod" in cta["action"]["description"]


async def test_package_view_anonymous_entry_keeps_membership_cta(monkeypatch):
    await _install_projection_fakes(
        monkeypatch,
        offer_row=_offer_row(checkout_available=True),
    )

    package_view = await service.read_special_offer_package_view(_uuid(1))
    payload = package_view.model_dump(mode="json")

    cta = payload["item"]["cta"]
    assert cta["type"] == "start_journey"
    assert cta["action"]["label"] == "Köp paketet – medlemskap ingår"
    assert "30 dagars" in cta["action"]["description"]
    assert payload["item"]["price_quote"]["included_membership_days"] == 30


async def test_package_view_free_learner_sees_named_structure_without_membership_row(
    monkeypatch,
):
    """Apply the free_learner membership policy consistently across surfaces."""

    await _install_projection_fakes(
        monkeypatch,
        offer_row=_offer_row(),
        membership_row=None,
    )
    monkeypatch.setattr(
        service.membership_access.settings,
        "aveli_release_posture",
        "free_learner",
    )

    package_view = await service.read_special_offer_package_view(
        _uuid(1),
        current_user={"id": str(_uuid(901)), "role": "member"},
    )
    payload = package_view.model_dump(mode="json")

    assert payload["structure_visibility"] == "member_named"
    assert payload["courses"][0]["lessons"][0]["label"] == "Introduktion"
    assert payload["courses"][0]["lessons"][1]["label"] == "Skyddscirkeln"
    assert payload["item"]["cta"]["type"] != "become_member"


async def test_package_view_free_learner_posture_keeps_anonymous_names_public(
    monkeypatch,
):
    """Free-learner mode does not change the public title-only projection."""

    await _install_projection_fakes(
        monkeypatch,
        offer_row=_offer_row(),
        membership_row=None,
    )
    monkeypatch.setattr(
        service.membership_access.settings,
        "aveli_release_posture",
        "free_learner",
    )

    package_view = await service.read_special_offer_package_view(_uuid(1))
    payload = package_view.model_dump(mode="json")

    assert payload["structure_visibility"] == "public_named"
    assert payload["courses"][0]["lessons"][0]["label"] == "Introduktion"
    assert payload["item"]["cta"]["type"] == "start_journey"
    assert "content_document" not in str(payload).lower()


async def test_package_view_without_free_learner_posture_requires_membership_row(
    monkeypatch,
):
    """Rely on the stored membership alone when the policy is disabled."""

    await _install_projection_fakes(
        monkeypatch,
        offer_row=_offer_row(),
        membership_row=None,
    )
    monkeypatch.setattr(service.membership_access.settings, "aveli_release_posture", "")

    package_view = await service.read_special_offer_package_view(
        _uuid(1),
        current_user={"id": str(_uuid(901)), "role": "member"},
    )
    payload = package_view.model_dump(mode="json")

    assert payload["structure_visibility"] == "public_named"
    assert payload["item"]["cta"]["type"] == "unavailable"
    assert payload["item"]["cta"]["enabled"] is False



_CLOSED_TITLE = "Erbjudandet är avslutat"
_CLOSED_BODY = "Det här erbjudandet går inte längre att köpa."


def _archived_offer_row(*, archived_from_active: bool = True) -> dict:
    row = _offer_row(checkout_available=True)
    row.update(
        lifecycle_status="archived",
        sellable=False,
        archived_from_active=archived_from_active,
        campaign_window_elapsed=False,
    )
    return row


def _ended_campaign_offer_row() -> dict:
    row = _offer_row(checkout_available=True)
    row.update(archived_from_active=False, campaign_window_elapsed=True)
    return row


def _assert_closed_view(payload: dict, *, reason_code: str) -> None:
    item = payload["item"]
    # Show the closure message beneath the title in place of the package description.
    assert item["product_title"] == "Package Title"
    assert item["package_description"] == (
        "Erbjudandet är avslutat och går inte längre att köpa. "
        "Kurserna som ingick i paketet visas nedan."
    )
    # Disable the action panel and show both server-provided messages.
    assert item["cta"] == {
        "type": "unavailable",
        "text_id": "discovery.special_offer.cta.unavailable",
        "enabled": False,
        "action": {
            "type": "special_offer_closed",
            "special_offer_id": str(_uuid(1)),
            "label": _CLOSED_TITLE,
            "description": _CLOSED_BODY,
        },
        "reason_code": reason_code,
    }
    assert item["access"] == {"state": "unavailable", "reason_code": reason_code}
    # Omit the price, quote and composite image containing the price.
    assert item["formatted_price"] is None
    assert item["price_quote"] is None
    assert item["image"] is None
    assert "449 kr" not in str(payload)
    assert item["checkout_available"] is False
    assert item["readiness"]["ready_for_discovery"] is False
    assert item["readiness"]["blocked_reason"] == reason_code
    # Show the included courses without lesson details.
    assert [course["title"] for course in item["included_courses"]] == [
        "Included Course 1.1",
        "Included Course 1.2",
        "Included Course 1.3",
    ]
    assert payload["structure_visibility"] == "public_generic"
    assert payload["courses"] == []


async def test_package_page_shows_closed_answer_for_offer_archived_while_active(
    monkeypatch,
):
    await _install_projection_fakes(monkeypatch, offer_row=_archived_offer_row())

    package_view = await service.read_special_offer_package_view(
        _uuid(1),
        current_user={"id": str(_uuid(901)), "role": "member"},
        closed_view=True,
    )

    _assert_closed_view(
        package_view.model_dump(mode="json"), reason_code="special_offer_archived"
    )


async def test_package_page_shows_closed_answer_when_campaign_window_has_elapsed(
    monkeypatch,
):
    """Treat an elapsed campaign window as closed before the expiry worker runs."""
    await _install_projection_fakes(monkeypatch, offer_row=_ended_campaign_offer_row())

    package_view = await service.read_special_offer_package_view(
        _uuid(1), closed_view=True
    )

    _assert_closed_view(
        package_view.model_dump(mode="json"),
        reason_code="special_offer_campaign_ended",
    )


@pytest.mark.parametrize(
    ("offer_row_factory", "reason_code"),
    [
        (_archived_offer_row, "special_offer_archived"),
        (_ended_campaign_offer_row, "special_offer_campaign_ended"),
    ],
)
async def test_internal_readers_of_a_closed_offer_fail_closed_with_its_code(
    monkeypatch, offer_row_factory, reason_code
):
    """Return the closure code to purchase intent and internal callers."""
    await _install_projection_fakes(monkeypatch, offer_row=offer_row_factory())

    with pytest.raises(service.DiscoveryProjectionError) as exc_info:
        await service.read_special_offer_package_view(_uuid(1))

    assert exc_info.value.error_code == reason_code
    assert exc_info.value.status_code == 409


async def test_offer_archived_without_public_history_gets_no_closed_view(
    monkeypatch,
):
    """Hide the contents of an archived offer that was never published."""
    await _install_projection_fakes(
        monkeypatch, offer_row=_archived_offer_row(archived_from_active=False)
    )

    with pytest.raises(service.DiscoveryProjectionError) as exc_info:
        await service.read_special_offer_package_view(_uuid(1), closed_view=True)

    assert exc_info.value.error_code == "special_offer_package_view_unavailable"
    assert exc_info.value.status_code == 409


async def test_package_view_route_asks_for_the_closed_view(monkeypatch):
    from app.routes import discovery as discovery_routes

    captured: dict = {}

    async def fake_read(special_offer_id, **kwargs):
        captured.update(kwargs, special_offer_id=special_offer_id)
        return "view"

    monkeypatch.setattr(service, "read_special_offer_package_view", fake_read)

    assert await discovery_routes.special_offer_package_view(_uuid(1), None) == "view"
    assert captured == {
        "special_offer_id": _uuid(1),
        "current_user": None,
        "closed_view": True,
    }


@pytest.mark.parametrize(
    ("offer_row_factory", "reason_code"),
    [
        (_archived_offer_row, "special_offer_archived"),
        (_ended_campaign_offer_row, "special_offer_campaign_ended"),
    ],
)
async def test_closed_view_does_not_need_a_usable_package_description(
    monkeypatch, offer_row_factory, reason_code
):
    await _install_projection_fakes(
        monkeypatch, offer_row=offer_row_factory(), package_description=None
    )

    package_view = await service.read_special_offer_package_view(
        _uuid(1), closed_view=True
    )

    _assert_closed_view(package_view.model_dump(mode="json"), reason_code=reason_code)
