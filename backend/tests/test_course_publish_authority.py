import inspect
import json
from types import SimpleNamespace

import pytest

from app.media_control_plane.services.media_resolver_service import (
    LessonMediaPlaybackMode,
    RuntimeMediaResolution,
    RuntimeMediaResolutionReason,
)
from app.routes import studio
from app.repositories import courses as courses_repo
from app.services import courses_service, product_mapping


pytestmark = pytest.mark.anyio("asyncio")


COURSE_ID = "course_publish_1"
TEACHER_ID = "teacher_publish_1"
MEDIA_ID = "11111111-1111-1111-1111-111111111111"
ASSET_ID = "22222222-2222-2222-2222-222222222222"
UNUSED_MEDIA_ID = "33333333-3333-3333-3333-333333333333"
PENDING_UNUSED_MEDIA_ID = "44444444-4444-4444-4444-444444444444"


def _publish_request(request_id: str = "publish-request-1"):
    return SimpleNamespace(
        headers={"x-request-id": request_id},
        state=SimpleNamespace(request_id=request_id),
    )


def _document_with_text(text: str) -> dict:
    return {
        "schema_version": "lesson_document_v1",
        "blocks": [
            {
                "type": "paragraph",
                "children": [{"text": text}],
            }
        ],
    }


def _document_with_media(
    lesson_media_id: str = MEDIA_ID,
    *,
    media_type: str = "image",
) -> dict:
    return {
        "schema_version": "lesson_document_v1",
        "blocks": [
            {
                "type": "media",
                "media_type": media_type,
                "lesson_media_id": lesson_media_id,
            }
        ],
    }


def _course(**overrides):
    row = {
        "id": COURSE_ID,
        "teacher_id": TEACHER_ID,
        "slug": "publish-course",
        "title": "Publish Course",
        "course_group_id": "group_publish_1",
        "group_position": 1,
        "visibility": "draft",
        "content_ready": False,
        "price_amount_cents": 1900,
        "price_currency": "sek",
        "stripe_product_id": None,
        "active_stripe_price_id": None,
        "sellable": False,
        "required_enrollment_source": None,
        "drip_enabled": False,
        "drip_interval_days": None,
        "cover_media_id": None,
    }
    row.update(overrides)
    return row


def _lesson(**overrides):
    row = {
        "id": "lesson_publish_1",
        "course_id": COURSE_ID,
        "lesson_title": "Lesson 1",
        "position": 1,
        "has_content": True,
        "content_document": _document_with_text("Publiceringsklar lektion"),
    }
    row.update(overrides)
    return row


async def _install_publish_fakes(
    monkeypatch,
    *,
    course: dict | None = None,
    lessons: list[dict] | None = None,
    media_by_lesson: dict[str, list[dict]] | None = None,
    owner: bool = True,
):
    state = {
        "course": dict(course or _course()),
        "lessons": list(lessons if lessons is not None else [_lesson()]),
        "media_by_lesson": dict(media_by_lesson or {}),
        "published": None,
    }

    async def fake_get_course_publish_subject(course_id: str):
        assert course_id == COURSE_ID
        return dict(state["course"]) if state["course"] is not None else None

    async def fake_is_course_owner(course_id: str, teacher_id: str):
        assert course_id == COURSE_ID
        assert teacher_id == TEACHER_ID
        return owner

    async def fake_get_course(*, course_id: str | None = None, slug: str | None = None):
        assert course_id is None
        assert slug == state["course"]["slug"]
        return dict(state["course"])

    async def fake_list_course_publish_lessons(course_id: str):
        assert course_id == COURSE_ID
        return list(state["lessons"])

    async def fake_list_lesson_media(lesson_id: str, **kwargs):
        return list(state["media_by_lesson"].get(lesson_id, []))

    async def fake_publish_course_state(
        course_id: str,
        *,
        stripe_product_id: str | None,
        active_stripe_price_id: str | None,
        requires_monetization: bool,
    ):
        assert course_id == COURSE_ID
        if requires_monetization:
            assert stripe_product_id
            assert active_stripe_price_id
            required_enrollment_source = "purchase"
        else:
            assert stripe_product_id is None
            assert active_stripe_price_id is None
            required_enrollment_source = "intro"
        published = {
            **state["course"],
            "content_ready": True,
            "visibility": "public",
            "stripe_product_id": stripe_product_id,
            "active_stripe_price_id": active_stripe_price_id,
            "sellable": requires_monetization,
            "required_enrollment_source": required_enrollment_source,
        }
        state["course"] = published
        state["published"] = published
        return dict(published)

    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_course_publish_subject",
        fake_get_course_publish_subject,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "is_course_owner",
        fake_is_course_owner,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "get_course",
        fake_get_course,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "list_course_publish_lessons",
        fake_list_course_publish_lessons,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "list_lesson_media",
        fake_list_lesson_media,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "publish_course_state",
        fake_publish_course_state,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service, "_require_stripe_for_course_mapping",
        lambda: courses_service.stripe_mode.StripeContext(
            secret_key="sk_test_value", secret_source="unit_test",
            mode=courses_service.stripe_mode.StripeMode.test,
        )
    )
    return state


def _install_stripe_create_fakes(monkeypatch):
    calls = {"product_create": 0, "price_create": 0}

    def fake_product_create(**kwargs):
        calls["product_create"] += 1
        assert kwargs["metadata"] == {
            "course_id": COURSE_ID,
            "teacher_id": TEACHER_ID,
            "type": "course",
        }
        assert kwargs["idempotency_key"] == f"course:{COURSE_ID}:product"
        return {"id": "prod_publish_1", "metadata": kwargs["metadata"], "active": True}

    def fake_price_create(**kwargs):
        calls["price_create"] += 1
        assert kwargs["product"] == "prod_publish_1"
        assert kwargs["unit_amount"] == 1900
        assert kwargs["currency"] == "sek"
        assert kwargs["idempotency_key"] == (
            f"course:{COURSE_ID}:price:prod_publish_1:1900:sek"
        )
        return {"id": "price_publish_1"}

    monkeypatch.setattr('app.stripe_client_facade.Product.create', fake_product_create)
    monkeypatch.setattr('app.stripe_client_facade.Price.create', fake_price_create)
    return calls


def _install_stripe_fail_fakes(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("validation must stop before Stripe")

    monkeypatch.setattr('app.stripe_client_facade.Product.create', fail)
    monkeypatch.setattr('app.stripe_client_facade.Price.create', fail)
    monkeypatch.setattr('app.stripe_client_facade.Product.retrieve', fail)
    monkeypatch.setattr('app.stripe_client_facade.Price.retrieve', fail)


def _install_ready_lesson_media_resolver(monkeypatch):
    async def fake_resolve_lesson_media(
        lesson_media_id: str,
        *,
        emit_logs: bool = True,
    ):
        assert lesson_media_id == MEDIA_ID
        assert emit_logs is False
        return RuntimeMediaResolution(
            lesson_media_id=MEDIA_ID,
            lesson_id="lesson_publish_1",
            media_asset_id=ASSET_ID,
            media_type="image",
            content_type="image/jpeg",
            media_state="ready",
            storage_bucket="course-media",
            storage_path="media/derived/image.jpg",
            is_playable=True,
            playback_mode=LessonMediaPlaybackMode.PIPELINE_ASSET,
            failure_reason=RuntimeMediaResolutionReason.OK_READY_ASSET,
            failure_detail=None,
            runtime_media_id=MEDIA_ID,
            course_id=COURSE_ID,
        )

    monkeypatch.setattr(
        courses_service.canonical_media_resolver,
        "resolve_lesson_media",
        fake_resolve_lesson_media,
        raising=True,
    )


def test_publish_endpoint_is_registered():
    assert any(
        route.path == "/studio/courses/{course_id}/publish"
        and "POST" in getattr(route, "methods", set())
        for route in studio.course_lesson_router.routes
    )
    assert any(
        route.path == "/studio/courses/{course_id}/publish-status"
        and "GET" in getattr(route, "methods", set())
        for route in studio.course_lesson_router.routes
    )


async def test_publish_route_returns_canonical_result_without_detail_fetch(monkeypatch):
    published = _course(
        visibility="public",
        content_ready=True,
        stripe_product_id="prod_publish_1",
        active_stripe_price_id="price_publish_1",
        sellable=True,
        required_enrollment_source="purchase",
    )

    async def fake_publish_course_authority(course_id, *, teacher_id, request_id):
        assert course_id == COURSE_ID
        assert teacher_id == TEACHER_ID
        assert request_id == "publish-request-1"
        return courses_service.CoursePublishOutcome(
            course=published,
            already_published=False,
            stripe_required=True,
            stripe_mapping_verified=True,
        )

    async def fail_fetch_studio_course(*args, **kwargs):
        raise AssertionError("publish completion must not fetch studio detail")

    monkeypatch.setattr(
        studio.courses_service,
        "publish_course_authority",
        fake_publish_course_authority,
        raising=True,
    )
    monkeypatch.setattr(
        studio.courses_service,
        "fetch_studio_course",
        fail_fetch_studio_course,
        raising=True,
    )

    result = await studio.publish_course(
        COURSE_ID,
        _publish_request(),
        {"id": TEACHER_ID},
    )

    assert result["operation"] == "course_publish"
    assert result["request_id"] == "publish-request-1"
    assert result["operation_id"] == f"course_publish:{COURSE_ID}:publish-request-1"
    assert result["course_id"] == COURSE_ID
    assert result["status"] == "completed"
    assert result["phase"] == "published"
    assert result["already_published"] is False
    assert result["db_committed"] is True
    assert result["visibility"] == "public"
    assert result["content_ready"] is True
    assert result["sellable"] is True
    assert result["stripe"] == {
        "required": True,
        "product_id": "prod_publish_1",
        "price_id": "price_publish_1",
        "mapping_verified": True,
    }
    assert result["discovery"] == {
        "catalog_eligible": True,
        "home_entry_eligible": True,
    }


async def test_publish_route_validation_failure_returns_publish_error_phase(
    monkeypatch,
):
    async def fail_validation(*args, **kwargs):
        raise ValueError("Kursen saknar lektioner")

    monkeypatch.setattr(
        studio.courses_service,
        "publish_course_authority",
        fail_validation,
        raising=True,
    )

    response = await studio.publish_course(
        COURSE_ID,
        _publish_request(),
        {"id": TEACHER_ID},
    )
    payload = json.loads(response.body)

    assert response.status_code == 422
    assert payload["status"] == "error"
    assert payload["operation"] == "course_publish"
    assert payload["request_id"] == "publish-request-1"
    assert payload["phase"] == "validation_failed"
    assert payload["error_code"] == "course_publish_validation_failed"
    assert payload["message"] == "Kursen saknar lektioner"


async def test_publish_route_echoes_x_request_id(monkeypatch):
    published = _course(
        visibility="public",
        content_ready=True,
        stripe_product_id=None,
        active_stripe_price_id=None,
        sellable=False,
        required_enrollment_source="intro",
        group_position=0,
        price_amount_cents=None,
    )

    async def fake_publish_course_authority(course_id, *, teacher_id, request_id):
        return courses_service.CoursePublishOutcome(
            course=published,
            already_published=True,
            stripe_required=False,
            stripe_mapping_verified=True,
        )

    monkeypatch.setattr(
        studio.courses_service,
        "publish_course_authority",
        fake_publish_course_authority,
        raising=True,
    )

    result = await studio.publish_course(
        COURSE_ID,
        _publish_request("frontend-request-42"),
        {"id": TEACHER_ID},
    )

    assert result["request_id"] == "frontend-request-42"
    assert result["operation_id"] == f"course_publish:{COURSE_ID}:frontend-request-42"


async def test_publish_success_creates_mapping_and_public_sellable_state(monkeypatch):
    await _install_publish_fakes(monkeypatch)
    calls = _install_stripe_create_fakes(monkeypatch)

    course = await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)

    assert course is not None
    assert course["content_ready"] is True
    assert course["visibility"] == "public"
    assert course["stripe_product_id"] == "prod_publish_1"
    assert course["active_stripe_price_id"] == "price_publish_1"
    assert course["sellable"] is True
    assert course["required_enrollment_source"] == "purchase"
    assert calls == {"product_create": 1, "price_create": 1}


async def test_publish_success_returns_backend_owned_completion_envelope(monkeypatch):
    await _install_publish_fakes(monkeypatch)
    _install_stripe_create_fakes(monkeypatch)

    outcome = await courses_service.publish_course_authority(
        COURSE_ID,
        teacher_id=TEACHER_ID,
        request_id="publish-request-1",
    )
    result = courses_service.build_course_publish_result(
        outcome,
        course_id=COURSE_ID,
        request_id="publish-request-1",
    )

    assert result["operation"] == "course_publish"
    assert result["request_id"] == "publish-request-1"
    assert result["status"] == "completed"
    assert result["phase"] == "published"
    assert result["db_committed"] is True
    assert result["stripe"]["required"] is True
    assert result["stripe"]["mapping_verified"] is True
    assert result["stripe"]["product_id"] == "prod_publish_1"
    assert result["stripe"]["price_id"] == "price_publish_1"
    assert result["discovery"]["catalog_eligible"] is True
    assert result["discovery"]["home_entry_eligible"] is True


async def test_publish_intro_course_without_price_skips_stripe_and_is_not_sellable(
    monkeypatch,
):
    await _install_publish_fakes(
        monkeypatch,
        course=_course(group_position=0, price_amount_cents=None),
    )
    _install_stripe_fail_fakes(monkeypatch)

    course = await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)

    assert course is not None
    assert course["content_ready"] is True
    assert course["visibility"] == "public"
    assert course["stripe_product_id"] is None
    assert course["active_stripe_price_id"] is None
    assert course["sellable"] is False
    assert course["required_enrollment_source"] == "intro"


def test_publish_state_sets_purchase_access_classification():
    source = inspect.getsource(courses_repo.publish_course_state)

    assert "required_enrollment_source" in source
    assert "'purchase'::app.course_enrollment_source" in source
    assert "'intro'::app.course_enrollment_source" in source


async def test_publish_intro_course_with_price_fails_before_stripe(monkeypatch):
    await _install_publish_fakes(
        monkeypatch,
        course=_course(group_position=0, price_amount_cents=1900),
    )
    _install_stripe_fail_fakes(monkeypatch)

    with pytest.raises(ValueError, match="pris"):
        await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)


def test_publish_stripe_requirement_uses_publish_position_candidate():
    assert (
        courses_service._course_requires_stripe_mapping(
            _course(group_position=0, price_amount_cents=1900)
        )
        is False
    )
    assert (
        courses_service._course_requires_stripe_mapping(
            _course(group_position=1, price_amount_cents=None)
        )
        is True
    )


async def test_publish_fails_without_lessons_before_stripe(monkeypatch):
    await _install_publish_fakes(monkeypatch, lessons=[])
    _install_stripe_fail_fakes(monkeypatch)

    with pytest.raises(ValueError, match="Kursen saknar lektioner"):
        await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)


async def test_publish_fails_with_invalid_lesson_order_before_stripe(monkeypatch):
    await _install_publish_fakes(
        monkeypatch,
        lessons=[
            _lesson(id="lesson_publish_1", position=1),
            _lesson(id="lesson_publish_2", position=3),
        ],
    )
    _install_stripe_fail_fakes(monkeypatch)

    with pytest.raises(ValueError, match="Lektionernas ordning"):
        await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)


async def test_publish_fails_with_missing_content_before_stripe(monkeypatch):
    await _install_publish_fakes(
        monkeypatch,
        lessons=[_lesson(has_content=False, content_document=None)],
    )
    _install_stripe_fail_fakes(monkeypatch)

    with pytest.raises(ValueError, match="Lektion saknar inneh"):
        await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)


async def test_publish_fails_with_invalid_document_media_reference_before_stripe(
    monkeypatch,
):
    await _install_publish_fakes(
        monkeypatch,
        lessons=[_lesson(content_document=_document_with_media())],
    )
    _install_stripe_fail_fakes(monkeypatch)

    with pytest.raises(ValueError, match="mediareferenser"):
        await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)


async def test_publish_fails_with_non_ready_referenced_media_before_stripe(monkeypatch):
    await _install_publish_fakes(
        monkeypatch,
        lessons=[_lesson(content_document=_document_with_media())],
        media_by_lesson={
            "lesson_publish_1": [
                {
                    "id": MEDIA_ID,
                    "lesson_id": "lesson_publish_1",
                    "media_type": "image",
                    "kind": "image",
                    "state": "uploaded",
                }
            ]
        },
    )
    _install_stripe_fail_fakes(monkeypatch)

    with pytest.raises(ValueError, match="media"):
        await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)


async def test_publish_ignores_failed_or_pending_media_not_referenced_by_content(
    monkeypatch,
):
    await _install_publish_fakes(
        monkeypatch,
        lessons=[_lesson(content_document=_document_with_text("Text only"))],
        media_by_lesson={
            "lesson_publish_1": [
                {
                    "id": UNUSED_MEDIA_ID,
                    "lesson_id": "lesson_publish_1",
                    "media_asset_id": "failed_asset_1",
                    "media_type": "image",
                    "kind": "image",
                    "state": "failed",
                },
                {
                    "id": PENDING_UNUSED_MEDIA_ID,
                    "lesson_id": "lesson_publish_1",
                    "media_asset_id": "pending_asset_1",
                    "media_type": "video",
                    "kind": "video",
                    "state": "pending_upload",
                },
            ]
        },
    )
    calls = _install_stripe_create_fakes(monkeypatch)

    async def fail_resolve_lesson_media(*args, **kwargs):
        raise AssertionError("unreferenced media must not be resolved during publish")

    monkeypatch.setattr(
        courses_service.canonical_media_resolver,
        "resolve_lesson_media",
        fail_resolve_lesson_media,
        raising=True,
    )

    course = await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)

    assert course is not None
    assert course["visibility"] == "public"
    assert course["content_ready"] is True
    assert calls == {"product_create": 1, "price_create": 1}


async def test_publish_fails_with_failed_media_referenced_by_content_before_stripe(
    monkeypatch,
):
    await _install_publish_fakes(
        monkeypatch,
        lessons=[_lesson(content_document=_document_with_media())],
        media_by_lesson={
            "lesson_publish_1": [
                {
                    "id": MEDIA_ID,
                    "lesson_id": "lesson_publish_1",
                    "media_asset_id": ASSET_ID,
                    "media_type": "image",
                    "kind": "image",
                    "state": "failed",
                }
            ]
        },
    )
    _install_stripe_fail_fakes(monkeypatch)

    with pytest.raises(ValueError, match="mediareferenser"):
        await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)


async def test_publish_accepts_ready_media_referenced_by_content(monkeypatch):
    await _install_publish_fakes(
        monkeypatch,
        lessons=[_lesson(content_document=_document_with_media())],
        media_by_lesson={
            "lesson_publish_1": [
                {
                    "id": MEDIA_ID,
                    "lesson_id": "lesson_publish_1",
                    "media_asset_id": ASSET_ID,
                    "media_type": "image",
                    "kind": "image",
                    "state": "ready",
                }
            ]
        },
    )
    calls = _install_stripe_create_fakes(monkeypatch)
    _install_ready_lesson_media_resolver(monkeypatch)

    course = await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)

    assert course is not None
    assert course["visibility"] == "public"
    assert course["content_ready"] is True
    assert calls == {"product_create": 1, "price_create": 1}


async def test_publish_fails_when_ready_media_is_not_runtime_resolvable(monkeypatch):
    await _install_publish_fakes(
        monkeypatch,
        lessons=[_lesson(content_document=_document_with_media())],
        media_by_lesson={
            "lesson_publish_1": [
                {
                    "id": MEDIA_ID,
                    "lesson_id": "lesson_publish_1",
                    "media_asset_id": "asset_1",
                    "media_type": "image",
                    "kind": "image",
                    "state": "ready",
                }
            ]
        },
    )
    _install_stripe_fail_fakes(monkeypatch)

    async def fake_resolve_lesson_media(
        lesson_media_id: str,
        *,
        emit_logs: bool = True,
    ):
        assert lesson_media_id == MEDIA_ID
        assert emit_logs is False
        return RuntimeMediaResolution(
            lesson_media_id=MEDIA_ID,
            lesson_id="lesson_publish_1",
            media_asset_id="asset_1",
            media_type="image",
            content_type="image/jpeg",
            media_state="ready",
            storage_bucket="course-media",
            storage_path=None,
            is_playable=False,
            playback_mode=LessonMediaPlaybackMode.NONE,
            failure_reason=RuntimeMediaResolutionReason.MISSING_STORAGE_OBJECT,
            failure_detail="runtime_media playback_object_path is missing",
            runtime_media_id=MEDIA_ID,
            course_id=COURSE_ID,
        )

    monkeypatch.setattr(
        courses_service.canonical_media_resolver,
        "resolve_lesson_media",
        fake_resolve_lesson_media,
        raising=True,
    )

    with pytest.raises(ValueError, match="media"):
        await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)


async def test_publish_fails_when_ready_video_is_not_hls_playable(monkeypatch):
    await _install_publish_fakes(
        monkeypatch,
        lessons=[_lesson(content_document=_document_with_media(media_type="video"))],
        media_by_lesson={
            "lesson_publish_1": [
                {
                    "id": MEDIA_ID,
                    "lesson_id": "lesson_publish_1",
                    "media_asset_id": ASSET_ID,
                    "media_type": "video",
                    "kind": "video",
                    "state": "ready",
                }
            ]
        },
    )
    _install_stripe_fail_fakes(monkeypatch)

    async def fake_resolve_lesson_media(
        lesson_media_id: str,
        *,
        emit_logs: bool = True,
    ):
        assert lesson_media_id == MEDIA_ID
        assert emit_logs is False
        return RuntimeMediaResolution(
            lesson_media_id=MEDIA_ID,
            lesson_id="lesson_publish_1",
            media_asset_id=ASSET_ID,
            media_type="video",
            content_type="video/mp4",
            media_state="ready",
            storage_bucket="course-media",
            storage_path=f"media/{ASSET_ID}/playback.mp4",
            is_playable=False,
            playback_mode=LessonMediaPlaybackMode.NONE,
            failure_reason=RuntimeMediaResolutionReason.UNSUPPORTED_MEDIA_CONTRACT,
            failure_detail="lesson video ready assets require playback_format = hls",
            runtime_media_id=MEDIA_ID,
            course_id=COURSE_ID,
        )

    monkeypatch.setattr(
        courses_service.canonical_media_resolver,
        "resolve_lesson_media",
        fake_resolve_lesson_media,
        raising=True,
    )

    with pytest.raises(ValueError, match="media"):
        await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)


async def test_publish_premium_course_fails_without_price_before_stripe(monkeypatch):
    await _install_publish_fakes(monkeypatch, course=_course(price_amount_cents=None))
    _install_stripe_fail_fakes(monkeypatch)

    with pytest.raises(ValueError, match="pris"):
        await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)


async def test_publish_premium_course_fails_without_currency_before_stripe(monkeypatch):
    await _install_publish_fakes(monkeypatch, course=_course(price_currency=None))
    _install_stripe_fail_fakes(monkeypatch)

    with pytest.raises(ValueError, match="valuta"):
        await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)


async def test_publish_premium_course_fails_without_product_key_before_stripe(
    monkeypatch,
):
    await _install_publish_fakes(monkeypatch)
    _install_stripe_fail_fakes(monkeypatch)

    def fail_product_key(course_id: str) -> str:
        del course_id
        raise product_mapping.ProductMappingError("course product_key is invalid")

    monkeypatch.setattr(
        courses_service.product_mapping,
        "course_purchase_product_key",
        fail_product_key,
        raising=True,
    )

    with pytest.raises(ValueError, match="product_key"):
        await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)


async def test_publish_validates_resolved_stripe_mapping_before_public_sellable_state(
    monkeypatch,
):
    await _install_publish_fakes(monkeypatch)
    _install_stripe_create_fakes(monkeypatch)

    async def fail_publish_course_state(
        course_id: str,
        *,
        stripe_product_id: str | None,
        active_stripe_price_id: str | None,
        requires_monetization: bool,
    ):
        del course_id, stripe_product_id, active_stripe_price_id, requires_monetization
        raise AssertionError("publish must stop before public sellable persistence")

    def fail_mapping_validation(**kwargs):
        del kwargs
        raise product_mapping.ProductMappingError("course Stripe mapping is missing")

    monkeypatch.setattr(
        courses_service.courses_repo,
        "publish_course_state",
        fail_publish_course_state,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.product_mapping,
        "resolve_course_purchase_mapping_from_values",
        fail_mapping_validation,
        raising=True,
    )

    with pytest.raises(courses_service.CoursePublishFailure) as exc_info:
        await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)

    assert exc_info.value.phase == "stripe_failed"
    assert exc_info.value.error_code == "course_publish_stripe_mapping_failed"


async def test_publish_stripe_failure_returns_phase_before_db_commit(monkeypatch):
    await _install_publish_fakes(monkeypatch)

    async def fail_resolve_publish_stripe_mapping(*args, **kwargs):
        raise RuntimeError("stripe unavailable")

    async def fail_publish_course_state(*args, **kwargs):
        raise AssertionError("Stripe failure must stop before DB commit")

    monkeypatch.setattr(
        courses_service,
        "_resolve_publish_stripe_mapping",
        fail_resolve_publish_stripe_mapping,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service.courses_repo,
        "publish_course_state",
        fail_publish_course_state,
        raising=True,
    )

    with pytest.raises(courses_service.CoursePublishFailure) as exc_info:
        await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)

    assert exc_info.value.phase == "stripe_failed"
    assert exc_info.value.error_code == "course_publish_stripe_failed"


async def test_publish_fails_closed_if_access_classification_cannot_persist(
    monkeypatch,
):
    await _install_publish_fakes(monkeypatch)
    _install_stripe_create_fakes(monkeypatch)

    async def fail_publish_course_state(
        course_id: str,
        *,
        stripe_product_id: str | None,
        active_stripe_price_id: str | None,
        requires_monetization: bool,
    ):
        del course_id, stripe_product_id, active_stripe_price_id, requires_monetization
        raise Exception("required_enrollment_source write failed")

    monkeypatch.setattr(
        courses_service.courses_repo,
        "publish_course_state",
        fail_publish_course_state,
        raising=True,
    )

    with pytest.raises(courses_service.CoursePublishFailure) as exc_info:
        await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)

    assert exc_info.value.phase == "db_failed"
    assert exc_info.value.error_code == "course_publish_db_failed"


async def test_publish_fails_for_non_owner_before_stripe(monkeypatch):
    await _install_publish_fakes(
        monkeypatch,
        course=_course(teacher_id="other_teacher"),
        owner=False,
    )
    _install_stripe_fail_fakes(monkeypatch)

    with pytest.raises(PermissionError, match="beh"):
        await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)


async def test_publish_retry_reuses_existing_stripe_mapping(monkeypatch):
    await _install_publish_fakes(monkeypatch)
    calls = _install_stripe_create_fakes(monkeypatch)

    def fake_product_retrieve(product_id: str, *, api_key):
        assert api_key == "sk_test_value"
        assert product_id == "prod_publish_1"
        return {
            "id": "prod_publish_1",
            "active": True,
            "metadata": {
                "course_id": COURSE_ID,
                "teacher_id": TEACHER_ID,
                "type": "course",
            },
        }

    def fake_price_retrieve(price_id: str, *, api_key):
        assert api_key == "sk_test_value"
        assert price_id == "price_publish_1"
        return {
            "id": "price_publish_1",
            "product": "prod_publish_1",
            "unit_amount": 1900,
            "currency": "sek",
            "active": True,
        }

    monkeypatch.setattr('app.stripe_client_facade.Product.retrieve', fake_product_retrieve)
    monkeypatch.setattr('app.stripe_client_facade.Price.retrieve', fake_price_retrieve)

    first = await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)
    second = await courses_service.publish_course(COURSE_ID, teacher_id=TEACHER_ID)
    retry_outcome = await courses_service.publish_course_authority(
        COURSE_ID,
        teacher_id=TEACHER_ID,
        request_id="retry-request",
    )

    assert first is not None
    assert second is not None
    assert second["stripe_product_id"] == "prod_publish_1"
    assert second["active_stripe_price_id"] == "price_publish_1"
    assert retry_outcome.already_published is True
    retry_result = courses_service.build_course_publish_result(
        retry_outcome,
        course_id=COURSE_ID,
        request_id="retry-request",
    )
    assert retry_result["status"] == "completed"
    assert retry_result["already_published"] is True
    assert calls == {"product_create": 1, "price_create": 1}


async def test_publish_status_is_read_only_and_returns_committed_completion(
    monkeypatch,
):
    await _install_publish_fakes(
        monkeypatch,
        course=_course(
            visibility="public",
            content_ready=True,
            stripe_product_id="prod_publish_1",
            active_stripe_price_id="price_publish_1",
            sellable=True,
            required_enrollment_source="purchase",
        ),
    )

    async def fail_publish_course_state(*args, **kwargs):
        raise AssertionError("publish-status must not mutate DB")

    async def fail_resolve_publish_stripe_mapping(*args, **kwargs):
        raise AssertionError("publish-status must not create or retry Stripe mapping")

    monkeypatch.setattr(
        courses_service.courses_repo,
        "publish_course_state",
        fail_publish_course_state,
        raising=True,
    )
    monkeypatch.setattr(
        courses_service,
        "_resolve_publish_stripe_mapping",
        fail_resolve_publish_stripe_mapping,
        raising=True,
    )

    outcome = await courses_service.read_course_publish_status(
        COURSE_ID,
        teacher_id=TEACHER_ID,
        request_id="status-request",
    )
    result = courses_service.build_course_publish_result(
        outcome,
        course_id=COURSE_ID,
        request_id="status-request",
    )

    assert result["status"] == "completed"
    assert result["phase"] == "published"
    assert result["db_committed"] is True
    assert result["already_published"] is True
    assert result["stripe"]["mapping_verified"] is True


def test_publish_flow_does_not_create_commerce_or_entitlement_rows():
    publish_source = "\n".join(
        inspect.getsource(fn)
        for fn in (
            courses_service.publish_course_authority,
            courses_service.publish_course,
            courses_service._validate_course_publish_readiness,
            courses_service._resolve_publish_stripe_mapping,
        )
    )

    assert "create_order" not in publish_source
    assert "payment" not in publish_source
    assert "create_course_enrollment" not in publish_source
