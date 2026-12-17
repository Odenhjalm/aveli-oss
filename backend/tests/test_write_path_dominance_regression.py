from __future__ import annotations

import inspect
import re
from pathlib import Path

from app.main import app
from app.repositories import courses as courses_repo
from app.routes import studio
from app.services import courses_service


REPO_ROOT = Path(__file__).resolve().parents[2]


def _route_method_pairs() -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for route in app.routes:
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", None)
        if not path or not methods:
            continue
        for method in methods:
            if method not in {"HEAD", "OPTIONS"}:
                pairs.add((str(method).upper(), str(path)))
    return pairs


def _allowed_preview_projection_routes() -> set[tuple[str, str]]:
    return {
        ("GET", "/api/lesson-media/{lesson_id}/{lesson_media_id}/preview"),
        ("POST", "/api/lesson-media/previews"),
        ("POST", "/api/media/previews"),
        ("GET", "/api/special-offers/{special_offer_id}/package-preview"),
        ("GET", "/api/social-previews/offers/{special_offer_id}"),
        # A POST that writes nothing. It takes an audience selection and
        # returns the audience it would produce, so the teacher confirms the
        # consequence before the gathering that carries it exists. POST because
        # the selection is a body, not because anything is created —
        # `test_gathering_audience_confirmation_a2.py` holds it to that.
        ("POST", "/studio/classrooms/{classroom_id}/gathering-audience-preview"),
        ("POST", "/api/teachers/special-offers/education-preview"),
    }


def _source_block(source: str, needle: str) -> str:
    try:
        start = source.index(needle)
    except ValueError as exc:
        raise AssertionError(f"Missing source block: {needle}") from exc

    body_match = re.search(r"\)\s*(?:async\s*)?\{", source[start:])
    if body_match is None:
        raise AssertionError(f"Missing opening brace for source block: {needle}")
    opening = start + body_match.end() - 1

    depth = 0
    for index in range(opening, len(source)):
        char = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[opening : index + 1]

    raise AssertionError(f"Unterminated source block: {needle}")


def test_noncanonical_write_routes_cannot_regain_dominance() -> None:
    route_pairs = _route_method_pairs()

    forbidden = {
        ("POST", "/studio/courses/{course_id}/move-family"),
        ("POST", "/studio/lessons"),
        ("PATCH", "/studio/lessons/{lesson_id}"),
        ("POST", "/api/lesson-media/{lesson_id}/upload-url"),
        ("POST", "/api/lesson-media/{lesson_id}/{lesson_media_id}/complete"),
        ("PATCH", "/api/lesson-media/{lesson_id}/reorder"),
        ("DELETE", "/api/lesson-media/{lesson_id}/{lesson_media_id}"),
        ("POST", "/studio/lessons/{lesson_id}/media/presign"),
        ("POST", "/studio/lessons/{lesson_id}/media/complete"),
        ("POST", "/studio/lessons/{lesson_id}/media"),
        ("DELETE", "/studio/media/{media_id}"),
        ("PATCH", "/studio/lessons/{lesson_id}/media/reorder"),
        ("PATCH", "/admin/teachers/{teacher_id}/priority"),
        ("DELETE", "/admin/teachers/{teacher_id}/priority"),
    }

    assert forbidden.isdisjoint(route_pairs)
    allowed_api_media_routes = {
        ("GET", "/api/media/hls/{media_asset_id}/playlist"),
        ("GET", "/api/media/hls/{media_asset_id}/segment/{token}/{segment_name}"),
        ("POST", "/api/media/profile-avatar/init"),
    }
    assert not any(
        (method, path) not in allowed_api_media_routes
        and (path == "/api/media" or path.startswith("/api/media/"))
        for method, path in route_pairs
    )


def test_studio_courses_read_route_is_mounted_exactly_once() -> None:
    matches = [
        route
        for route in app.routes
        if getattr(route, "path", None) == "/studio/courses"
        and "GET" in getattr(route, "methods", set())
    ]

    assert len(matches) == 1


def test_retired_course_family_move_has_no_route_service_or_frontend_transport() -> None:
    assert not hasattr(studio, "move_course_to_family")
    assert not hasattr(courses_service, "move_course_to_family")
    assert not hasattr(courses_repo, "_move_course_to_family_end")
    frontend_source = (REPO_ROOT / "frontend/lib/features/studio/data/studio_repository.dart").read_text()
    assert "moveCourseToFamily" not in frontend_source
    assert "/move-family" not in frontend_source


def test_canonical_write_routes_remain_mounted() -> None:
    route_pairs = _route_method_pairs()

    assert ("POST", "/courses/lessons/{lesson_id}/complete") in route_pairs
    assert ("POST", "/studio/courses") in route_pairs
    assert ("PATCH", "/studio/courses/{course_id}") in route_pairs
    assert ("PUT", "/studio/courses/{course_id}/drip-authoring") in route_pairs
    assert ("POST", "/studio/courses/{course_id}/reorder") in route_pairs
    assert ("DELETE", "/studio/courses/{course_id}") in route_pairs
    assert ("PATCH", "/studio/course-families/{course_family_id}") in route_pairs
    assert ("DELETE", "/studio/course-families/{course_family_id}") in route_pairs
    assert ("POST", "/studio/courses/{course_id}/lessons") in route_pairs
    assert ("PATCH", "/studio/lessons/{lesson_id}/structure") in route_pairs
    assert ("PATCH", "/studio/lessons/{lesson_id}/content") in route_pairs
    assert ("DELETE", "/studio/lessons/{lesson_id}") in route_pairs
    assert (
        "POST",
        "/api/lessons/{lesson_id}/media-assets/upload-url",
    ) in route_pairs
    assert (
        "POST",
        "/api/media-assets/{media_asset_id}/upload-completion",
    ) in route_pairs
    assert ("POST", "/api/lessons/{lesson_id}/media-placements") in route_pairs
    assert ("GET", "/api/media-placements/{lesson_media_id}") in route_pairs
    assert ("PATCH", "/api/media-placements/{lesson_media_id}") in route_pairs
    assert ("PATCH", "/api/lessons/{lesson_id}/media-placements/reorder") in route_pairs
    assert ("DELETE", "/api/media-placements/{lesson_media_id}") in route_pairs
    assert (
        "DELETE",
        "/api/media-placements/{lesson_media_id}/delete-all",
    ) in route_pairs


def test_media_placement_integrity_aggregate_gate() -> None:
    route_pairs = _route_method_pairs()
    delete_route_source = inspect.getsource(
        studio.canonical_delete_lesson_media_placement
    )

    guard_index = delete_route_source.index(
        "courses_service.lesson_content_references_lesson_media"
    )
    conflict_index = delete_route_source.index("status.HTTP_409_CONFLICT")
    delete_index = delete_route_source.index("courses_repo.delete_lesson_media")

    assert ("DELETE", "/api/media-placements/{lesson_media_id}") in route_pairs
    assert guard_index < conflict_index < delete_index
    assert "Lesson media is still referenced by lesson content" in delete_route_source

    delete_all_source = inspect.getsource(
        studio.canonical_delete_lesson_media_placement_and_asset
    )
    delete_all_guard_index = delete_all_source.index(
        "courses_service.lesson_content_references_lesson_media"
    )
    delete_all_action_index = delete_all_source.index(
        "media_cleanup.delete_lesson_media_placement_and_asset"
    )
    assert (
        "DELETE",
        "/api/media-placements/{lesson_media_id}/delete-all",
    ) in route_pairs
    assert delete_all_guard_index < delete_all_action_index


def test_media_placement_orientation_patch_ownership_guardrails() -> None:
    route_pairs = _route_method_pairs()
    route_source = inspect.getsource(
        studio.canonical_update_lesson_media_placement
    )
    repo_source = inspect.getsource(
        courses_repo.update_lesson_media_display_orientation_with_reprocess
    )
    reorder_source = inspect.getsource(studio.canonical_reorder_lesson_media_placements)
    delete_source = inspect.getsource(studio.canonical_delete_lesson_media_placement)

    lookup_index = route_source.index("get_lesson_media_by_id_for_studio")
    guard_index = route_source.index(
        "_require_canonical_lesson_media_authoring_context"
    )
    media_type_index = route_source.index(
        "display_orientation is valid only for lesson video placements"
    )
    update_index = route_source.index("update_lesson_media_display_orientation")

    assert ("PATCH", "/api/media-placements/{lesson_media_id}") in route_pairs
    assert lookup_index < guard_index < media_type_index < update_index
    assert "resolve_lesson_media_playback" not in route_source
    assert "_compose_studio_media" not in route_source

    lowered_repo_source = repo_source.lower()
    assert "set display_orientation" in lowered_repo_source
    assert "update app.lesson_media" in lowered_repo_source
    assert "update app.media_assets" in lowered_repo_source
    assert "state = 'processing'::app.media_state" in lowered_repo_source
    assert "playback_object_path = null" in lowered_repo_source
    assert "playback_format = null" in lowered_repo_source
    assert "processing_attempts = 0" in lowered_repo_source
    assert "original_object_path =" not in lowered_repo_source
    assert "set position" not in lowered_repo_source
    assert "set media_asset_id" not in lowered_repo_source
    assert "runtime_media" not in lowered_repo_source
    assert "lesson_contents" not in lowered_repo_source

    assert "display_orientation" not in reorder_source
    assert "display_orientation" not in delete_source

    preview_routes = {
        (method, path) for method, path in route_pairs if "preview" in path
    }
    assert preview_routes - _allowed_preview_projection_routes() == set()


def test_preview_mode_routes_do_not_add_mutation_surface() -> None:
    preview_routes = {
        (method, path) for method, path in _route_method_pairs() if "preview" in path
    }

    assert preview_routes.issubset(_allowed_preview_projection_routes())


def test_application_code_does_not_write_runtime_media_directly() -> None:
    write_patterns = (
        re.compile(r"\binsert\s+into\s+app\.runtime_media\b", re.IGNORECASE),
        re.compile(r"\bupdate\s+app\.runtime_media\b", re.IGNORECASE),
        re.compile(r"\bdelete\s+from\s+app\.runtime_media\b", re.IGNORECASE),
        re.compile(r"\bruntime_media\s+set\b", re.IGNORECASE),
    )

    offenders: list[tuple[str, str]] = []
    for path in (REPO_ROOT / "backend" / "app").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for pattern in write_patterns:
            if pattern.search(text):
                offenders.append((str(path.relative_to(REPO_ROOT)), pattern.pattern))

    assert offenders == []


def test_course_editor_preview_mode_uses_persisted_read_projection_only() -> None:
    editor_source = (
        REPO_ROOT
        / "frontend"
        / "lib"
        / "features"
        / "studio"
        / "presentation"
        / "course_editor_page.dart"
    ).read_text(encoding="utf-8")
    repository_source = (
        REPO_ROOT
        / "frontend"
        / "lib"
        / "features"
        / "studio"
        / "data"
        / "studio_repository.dart"
    ).read_text(encoding="utf-8")
    preview_toggle = _source_block(
        editor_source,
        "Future<void> _setLessonPreviewMode(bool enabled)",
    )
    preview_loader = _source_block(
        editor_source,
        "Future<void> _loadLessonViewPreview({",
    )
    preview_repository_read = _source_block(
        repository_source,
        "Future<LessonViewSurface> readLessonViewSurfacePreview(String id)",
    )
    preview_builder_start = editor_source.index(
        "Widget _buildLessonPreviewMode(BuildContext context)"
    )
    preview_builder = editor_source[
        preview_builder_start : preview_builder_start + 5000
    ]

    assert "_loadLessonViewPreview" in preview_toggle
    for required in (
        "readLessonViewSurfacePreview(lessonId)",
        "surface.lesson.contentDocument",
        "_lessonPreviewSurface = surface",
        "preview.source.authority=lesson_view_surface",
    ):
        assert required in preview_loader
    for required in (
        "'/courses/lessons/$id'",
        "queryParameters: const <String, Object?>{'preview': true}",
        "LessonViewSurface.fromResponse",
    ):
        assert required in preview_repository_read
    for required in (
        "LessonDocumentPreview",
        "document: previewDocument",
        "media: previewMedia",
    ):
        assert required in preview_builder

    forbidden_authority_tokens = (
        "_syncLessonPreviewMarkdownFromController",
        "_serializeLessonPreviewMarkdownFromController",
        "_currentLessonPreviewMarkdown",
        "editorDeltaToPassivePreviewMarkdown",
        "_loadPersistedLessonPreview",
        "_readPersistedPreviewMedia",
        "readLessonContent",
        "fetchLessonMediaPlacements",
        "fetchLessonMediaPreviews",
        "/api/lesson-media/previews",
        "/api/lesson-media/$lessonId/$lessonMediaId/preview",
        "fetchCourseMeta(",
        "updateLessonContent(",
        "updateLessonStructure(",
        "uploadLessonMedia(",
        "deleteLessonMedia(",
        "reorderLessonMedia(",
        "updateCourse(",
        "uploadCourseCover(",
        "clearCourseCover(",
        "_lessonDocument",
        "_lessonMedia",
    )
    scoped_sources = {
        "_setLessonPreviewMode": preview_toggle,
        "_loadLessonViewPreview": preview_loader,
        "readLessonViewSurfacePreview": preview_repository_read,
        "_buildLessonPreviewMode": preview_builder,
    }

    offenders: list[tuple[str, str]] = []
    for name, source in scoped_sources.items():
        for token in forbidden_authority_tokens:
            if token in source:
                offenders.append((name, token))

    assert offenders == []


def test_course_editor_media_and_cta_authoring_uses_document_nodes_only() -> None:
    editor_source = (
        REPO_ROOT
        / "frontend"
        / "lib"
        / "features"
        / "studio"
        / "presentation"
        / "course_editor_page.dart"
    ).read_text(encoding="utf-8")
    media_insert = _source_block(
        editor_source,
        "void _insertMediaBlockIntoDocument({",
    )
    media_dispatch = _source_block(
        editor_source,
        "bool _insertMediaIntoLesson(",
    )
    cta_insert = _source_block(editor_source, "Future<void> _insertMagicLink() async")
    controller_source = (
        REPO_ROOT
        / "frontend"
        / "lib"
        / "editor"
        / "document"
        / "lesson_document_editor.dart"
    ).read_text(encoding="utf-8")
    controller_media_insert = _source_block(
        controller_source,
        "bool _insertMediaBlockFromController({",
    )
    controller_cta_insert = _source_block(
        controller_source,
        "bool _insertCtaFromController({",
    )

    assert "final LessonDocumentEditorController _lessonEditorController" in editor_source
    assert "LessonEditorSessionHost(" in editor_source
    assert "_lessonEditorController.insertMediaBlock(" in media_insert
    assert "_lessonEditorController.insertCta(" in cta_insert
    assert all(
        token in controller_media_insert
        for token in (
            "LessonMediaBlock(",
            "mediaType: mediaType",
            "lessonMediaId: lessonMediaId",
            "exerciseMediaId: exerciseMediaId",
            "_document.insertBlock(",
            "_applyDocument(",
        )
    )
    assert all(
        token in controller_cta_insert
        for token in (
            "LessonCtaBlock(",
            "label: label",
            "targetUrl: targetUrl",
            "_document.insertBlock(",
            "_applyDocument(",
        )
    )
    assert all(
        token in media_dispatch
        for token in (
            "_insertImageIntoLesson",
            "_insertDocumentIntoLesson",
            "_insertVideoIntoLesson",
            "_insertAudioIntoLesson",
        )
    )

    forbidden_tokens = (
        "!image(",
        "!audio(",
        "!video(",
        "!document(",
        "lessonMediaIdFromEmbedValue",
        "AudioBlockEmbed",
        "videoBlockEmbedValueFromLessonMedia",
        "_insertDocumentLinkIntoLesson",
        "replaceTextWithEmbeds",
        "insertText(",
        "_lessonDocument.insertMedia",
        "_lessonDocument.insertCta",
        "flutter_quill",
        "QuillController",
        "markdown_to_editor",
        "editor_to_markdown",
        "content_markdown",
    )
    scoped_sources = {
        "_insertMediaBlockIntoDocument": media_insert,
        "_insertMediaIntoLesson": media_dispatch,
        "_insertMagicLink": cta_insert,
        "_insertMediaBlockFromController": controller_media_insert,
        "_insertCtaFromController": controller_cta_insert,
    }
    offenders: list[tuple[str, str]] = []
    for name, source in scoped_sources.items():
        for token in forbidden_tokens:
            if token in source:
                offenders.append((name, token))

    assert offenders == []


def test_learner_lesson_rendering_uses_document_surface_only() -> None:
    lesson_source = (
        REPO_ROOT
        / "frontend"
        / "lib"
        / "features"
        / "courses"
        / "presentation"
        / "lesson_page.dart"
    ).read_text(encoding="utf-8")
    lesson_view_surface_source = (
        REPO_ROOT
        / "frontend"
        / "lib"
        / "features"
        / "courses"
        / "data"
        / "lesson_view_surface.dart"
    ).read_text(encoding="utf-8")
    document_renderer_source = (
        REPO_ROOT
        / "frontend"
        / "lib"
        / "editor"
        / "document"
        / "lesson_document_renderer.dart"
    ).read_text(encoding="utf-8")
    service_source = (
        REPO_ROOT / "backend" / "app" / "services" / "courses_service.py"
    ).read_text(encoding="utf-8")
    schema_source = (
        REPO_ROOT / "backend" / "app" / "schemas" / "__init__.py"
    ).read_text(encoding="utf-8")

    for required in (
        "LearnerLessonContentRenderer(",
        "required this.document",
        "LessonPageRenderer(",
        "LessonViewSurface",
        "LessonDocumentPreview(",
        "LessonDocumentPreviewMedia",
        "_previewMediaFromLessonViewMediaItem",
        "previewMedia:",
        "media: resolvedPreviewMedia",
        "contentDocument",
    ):
        assert required in lesson_source
    for required in (
        "class LessonViewSurface",
        "factory LessonViewSurface.fromResponse",
        "class LessonViewLesson",
        "factory LessonViewLesson.fromResponse",
        "class LessonViewMediaItem",
        "factory LessonViewMediaItem.fromResponse",
        "LessonDocument.fromJson",
        "ResolvedMediaData.fromJson",
        "_requiredLessonViewMedia",
        "'content_document'",
    ):
        assert required in lesson_view_surface_source
    for required in (
        "read_lesson_view_surface",
        "_canonical_lesson_surface_lesson",
        "_lesson_view_media_item",
        "resolve_lesson_media",
        "resolve_lesson_media_playback",
        '"content_document": content_document',
        'row.get("content_document")',
        "resolved_url",
    ):
        assert required in service_source
    for required in (
        "class LessonViewLesson",
        "content_document: Optional[Dict[str, Any]] = None",
        "class LessonViewMedia",
        "class LessonViewMediaItem",
        "class LessonViewResponse",
        "unlocked lesson_view_surface requires lesson.content_document",
        "locked lesson_view_surface must not include lesson.content_document",
    ):
        assert required in schema_source

    forbidden_lesson_tokens = (
        "markdown_to_editor",
        "flutter_quill",
        "FlutterQuillEmbeds",
        "PreparedLessonRenderContent",
        "prepareLessonRenderContent",
        "contentMarkdown",
        "content_markdown",
        "LessonQuill",
        "markdown:",
    )
    learner_runtime_sources = {
        "lesson_page.dart": lesson_source,
        "lesson_view_surface.dart": lesson_view_surface_source,
        "lesson_document_renderer.dart": document_renderer_source,
    }
    offenders: list[tuple[str, str]] = []
    for name, source in learner_runtime_sources.items():
        for token in forbidden_lesson_tokens:
            if token in source:
                offenders.append((name, token))

    assert offenders == []


def test_legacy_markdown_quill_authority_removed_from_rebuilt_editor_paths() -> None:
    removed_paths = [
        REPO_ROOT
        / "frontend"
        / "lib"
        / "editor"
        / "adapter"
        / "editor_to_markdown.dart",
        REPO_ROOT
        / "frontend"
        / "lib"
        / "editor"
        / "adapter"
        / "markdown_to_editor.dart",
        REPO_ROOT
        / "frontend"
        / "lib"
        / "editor"
        / "adapter"
        / "lesson_markdown_validation.dart",
        REPO_ROOT
        / "frontend"
        / "lib"
        / "editor"
        / "guardrails"
        / "lesson_markdown_integrity_guard.dart",
        REPO_ROOT
        / "frontend"
        / "lib"
        / "editor"
        / "normalization"
        / "quill_delta_normalizer.dart",
        REPO_ROOT
        / "frontend"
        / "lib"
        / "editor"
        / "session"
        / "editor_operation_controller.dart",
        REPO_ROOT / "frontend" / "lib" / "editor" / "session" / "editor_session.dart",
        REPO_ROOT
        / "frontend"
        / "lib"
        / "shared"
        / "utils"
        / "lesson_content_pipeline.dart",
        REPO_ROOT / "frontend" / "tool" / "lesson_markdown_roundtrip.dart",
        REPO_ROOT / "frontend" / "tool" / "lesson_markdown_roundtrip_harness_test.dart",
        REPO_ROOT / "backend" / "app" / "utils" / "lesson_markdown_validator.py",
    ]

    assert [
        str(path.relative_to(REPO_ROOT)) for path in removed_paths if path.exists()
    ] == []

    pubspec = (REPO_ROOT / "frontend" / "pubspec.yaml").read_text(encoding="utf-8")
    course_editor = (
        REPO_ROOT
        / "frontend"
        / "lib"
        / "features"
        / "studio"
        / "presentation"
        / "course_editor_page.dart"
    ).read_text(encoding="utf-8")
    main_source = (REPO_ROOT / "frontend" / "lib" / "main.dart").read_text(
        encoding="utf-8"
    )
    publish_query_source = inspect.getsource(courses_repo.list_course_publish_lessons)
    service_source = inspect.getsource(courses_service._derive_course_content_ready)

    for token in (
        "flutter_quill",
        "flutter_quill_extensions",
        "markdown_quill",
        "markdown_widget",
    ):
        assert token not in pubspec
    for token in (
        "flutter_quill",
        "QuillController",
        "quill.Document",
        "EditorOperationQuillController",
        "editor_test_bridge",
        "content_markdown",
        "markdown_to_editor",
        "editor_to_markdown",
    ):
        assert token not in course_editor
    assert "LessonEditorSessionHost" in course_editor
    assert "FlutterQuillLocalizations" not in main_source
    assert "content_document" in publish_query_source
    assert "content_markdown" not in publish_query_source
    for token in (
        "lesson_content_utils",
        "normalize_lesson_markdown_for_storage",
        "_LESSON_MEDIA_TOKEN_PATTERN",
        "validate_lesson_markdown",
        "markdown=",
    ):
        assert token not in service_source


def test_governed_frontend_media_paths_use_backend_authored_media_objects() -> None:
    lesson_view_surface = (
        REPO_ROOT
        / "frontend"
        / "lib"
        / "features"
        / "courses"
        / "data"
        / "lesson_view_surface.dart"
    ).read_text(encoding="utf-8")
    lesson_page = (
        REPO_ROOT
        / "frontend"
        / "lib"
        / "features"
        / "courses"
        / "presentation"
        / "lesson_page.dart"
    ).read_text(encoding="utf-8")
    document_renderer = (
        REPO_ROOT
        / "frontend"
        / "lib"
        / "editor"
        / "document"
        / "lesson_document_renderer.dart"
    ).read_text(encoding="utf-8")
    studio_media_repository = (
        REPO_ROOT
        / "frontend"
        / "lib"
        / "features"
        / "studio"
        / "data"
        / "studio_repository_lesson_media.dart"
    ).read_text(encoding="utf-8")
    studio_models = (
        REPO_ROOT
        / "frontend"
        / "lib"
        / "features"
        / "studio"
        / "data"
        / "studio_models.dart"
    ).read_text(encoding="utf-8")
    preview_cache = (
        REPO_ROOT
        / "frontend"
        / "lib"
        / "features"
        / "studio"
        / "presentation"
        / "lesson_media_preview_cache.dart"
    ).read_text(encoding="utf-8")
    lesson_media_from_response = _source_block(
        studio_models, "factory StudioLessonMediaItem.fromResponse"
    )
    lesson_media_from_placement = _source_block(
        studio_models, "factory StudioLessonMediaItem.fromPlacementResponse"
    )

    # Studio exercise-media DTO cleanup is a separate edge-contract task; this
    # gate is scoped to learner runtime and governed lesson-media paths.
    scoped_sources = {
        "lesson_view_surface.dart": lesson_view_surface,
        "lesson_page.dart": lesson_page,
        "lesson_document_renderer.dart": document_renderer,
        "studio_repository_lesson_media.dart": studio_media_repository,
        "StudioLessonMediaItem.fromResponse": lesson_media_from_response,
        "StudioLessonMediaItem.fromPlacementResponse": lesson_media_from_placement,
        "lesson_media_preview_cache.dart": preview_cache,
    }

    forbidden_tokens = (
        "ApiPaths.mediaAttach",
        "ApiPaths.mediaUploadUrl",
        "ApiPaths.mediaComplete",
        "/api/media/attach",
        "/api/media/upload-url",
        "/api/media/complete",
        "/api/lesson-media/$lessonId/upload-url",
        "/api/lesson-media/$lessonId/$lessonMediaId/complete",
        "/api/lesson-media/$lessonId/$lessonMediaId",
        "/api/lesson-media/$lessonId/reorder",
        "resolved_preview_url",
        "storage_path",
        "object_path",
        "signed_url",
        "public_url",
        "download_url",
        "playback_url",
        "playback_format",
    )

    offenders: list[tuple[str, str]] = []
    for name, text in scoped_sources.items():
        for token in forbidden_tokens:
            if token in text:
                offenders.append((name, token))

    assert offenders == []
    for source in (
        lesson_view_surface,
        lesson_page,
        document_renderer,
        lesson_media_from_response,
        lesson_media_from_placement,
    ):
        assert "preview_ready" not in source
        assert "original_name" not in source
    assert "previewReady: hasReadyResolvedMedia" in lesson_media_from_response
    assert "previewReady: hasReadyResolvedMedia" in lesson_media_from_placement
