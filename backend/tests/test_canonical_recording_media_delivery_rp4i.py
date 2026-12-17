from __future__ import annotations

import hashlib
from dataclasses import replace

import pytest

from app.services.gathering_recording_media_delivery import (
    DOWNLOAD_READINESS_APPLICABILITY,
    RANGE_READINESS_APPLICABILITY,
    GovernedMediaOutputMember,
    GovernedRecordingMediaOutputFamily,
    ProtectedMediaMemberRead,
    RecordingMediaDeliveryAdapterFailure,
    RecordingMediaDeliveryFailure,
    RecordingMediaDeliveryRequest,
    RecordingMediaDeliveryService,
    RequestedMediaByteRange,
)


pytestmark = pytest.mark.anyio("asyncio")

_PLAYLIST_CONTENT_TYPE = "application/vnd.apple.mpegurl"
_SEGMENT_CONTENT_TYPE = "video/mp2t"
_ENTRY_BODY = b"\n".join(
    (
        b"#EXTM3U",
        b"#EXT-X-STREAM-INF:BANDWIDTH=1200000",
        b"video/main.m3u8",
    )
)
_PLAYLIST_BODY = b"\n".join(
    (
        b"#EXTM3U",
        b"#EXT-X-TARGETDURATION:6",
        b"#EXTINF:6.0,",
        b"segments/segment-000.ts",
        b"#EXT-X-ENDLIST",
    )
)
_SEGMENT_BODY = b"complete-segment-payload"


def _digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _member(
    *,
    reference: str,
    kind: str,
    logical_uri: str | None,
    body: bytes,
) -> GovernedMediaOutputMember:
    return GovernedMediaOutputMember(
        member_reference=reference,
        kind=kind,  # type: ignore[arg-type]
        logical_uri=logical_uri,
        content_type=(
            _SEGMENT_CONTENT_TYPE if kind == "segment" else _PLAYLIST_CONTENT_TYPE
        ),
        byte_count=len(body),
        sha256_digest=_digest(body),
    )


def _family(
    *,
    lifecycle_state: str = "ready",
    is_current: bool = True,
    processing_attempt_id: str = "attempt-1",
    entry_body: bytes = _ENTRY_BODY,
) -> GovernedRecordingMediaOutputFamily:
    return GovernedRecordingMediaOutputFamily(
        media_id="media-1",
        processing_attempt_id=processing_attempt_id,
        output_family_id="family-1",
        lifecycle_state=lifecycle_state,
        is_current=is_current,
        entry_member_reference="entry-ref",
        members=(
            _member(
                reference="entry-ref",
                kind="entry_manifest",
                logical_uri=None,
                body=entry_body,
            ),
            _member(
                reference="playlist-ref",
                kind="media_playlist",
                logical_uri="video/main.m3u8",
                body=_PLAYLIST_BODY,
            ),
            _member(
                reference="segment-ref",
                kind="segment",
                logical_uri="video/segments/segment-000.ts",
                body=_SEGMENT_BODY,
            ),
        ),
    )


def _request(
    *,
    purpose: str = "governed_delivery",
    processing_attempt_id: str = "attempt-1",
) -> RecordingMediaDeliveryRequest:
    return RecordingMediaDeliveryRequest(
        media_id="media-1",
        processing_attempt_id=processing_attempt_id,
        output_family_id="family-1",
        purpose=purpose,  # type: ignore[arg-type]
        authorization_context={"private_token": "must-never-escape"},
    )


class _Authorizer:
    def __init__(
        self,
        events: list[str],
        failure: RecordingMediaDeliveryAdapterFailure | None = None,
    ) -> None:
        self.events = events
        self.failure = failure

    async def authorize(self, request: RecordingMediaDeliveryRequest) -> None:
        assert request.media_id == "media-1"
        self.events.append("authorize")
        if self.failure is not None:
            raise self.failure


class _Resolver:
    def __init__(
        self,
        events: list[str],
        family: GovernedRecordingMediaOutputFamily,
    ) -> None:
        self.events = events
        self.family = family

    async def resolve_current_family(
        self,
        request: RecordingMediaDeliveryRequest,
    ) -> GovernedRecordingMediaOutputFamily:
        assert request.output_family_id == "family-1"
        self.events.append("resolve")
        return self.family


class _StorageGateway:
    def __init__(
        self,
        events: list[str],
        *,
        entry_body: bytes = _ENTRY_BODY,
    ) -> None:
        self.events = events
        self.objects = {
            "entry-ref": entry_body,
            "playlist-ref": _PLAYLIST_BODY,
            "segment-ref": _SEGMENT_BODY,
        }
        self.requested_ranges: list[tuple[str, int | None, int | None]] = []
        self.stored_byte_count_delta = 0
        self.override_range_end: int | None = None

    async def read_member(
        self,
        *,
        media_id: str,
        processing_attempt_id: str,
        output_family_id: str,
        member_reference: str,
        byte_range,
    ) -> ProtectedMediaMemberRead:
        assert media_id == "media-1"
        assert processing_attempt_id == "attempt-1"
        assert output_family_id == "family-1"
        self.events.append(f"storage:{member_reference}")
        source = self.objects[member_reference]
        start = byte_range.start if byte_range is not None else None
        end = byte_range.end_inclusive if byte_range is not None else None
        self.requested_ranges.append((member_reference, start, end))
        body = source if byte_range is None else source[start : end + 1]
        return ProtectedMediaMemberRead(
            body=body,
            stored_byte_count=len(source) + self.stored_byte_count_delta,
            stored_sha256=_digest(source),
            delivered_sha256=_digest(body),
            range_start=start,
            range_end_inclusive=(
                self.override_range_end if self.override_range_end is not None else end
            ),
        )


def _service(
    *,
    family: GovernedRecordingMediaOutputFamily | None = None,
    entry_body: bytes = _ENTRY_BODY,
    authorization_failure: RecordingMediaDeliveryAdapterFailure | None = None,
    member_uri_template: str | None = None,
) -> tuple[RecordingMediaDeliveryService, list[str], _StorageGateway]:
    events: list[str] = []
    resolved_family = family or _family(entry_body=entry_body)
    storage = _StorageGateway(events, entry_body=entry_body)
    service = RecordingMediaDeliveryService(
        authorizer=_Authorizer(events, authorization_failure),
        resolver=_Resolver(events, resolved_family),
        storage_gateway=storage,
        member_uri_template=member_uri_template,
    )
    return service, events, storage


async def test_controlled_probe_authorizes_then_traverses_manifest_playlist_and_segment():
    service, events, _storage = _service(
        family=_family(lifecycle_state="validating"),
    )

    evidence = await service.controlled_readiness_probe(
        _request(purpose="readiness_probe")
    )

    assert events == [
        "authorize",
        "resolve",
        "storage:entry-ref",
        "storage:playlist-ref",
        "storage:segment-ref",
    ]
    assert evidence.outcome == "accepted"
    assert evidence.authorization_result == "accepted"
    assert evidence.manifest_delivery_result == "accepted"
    assert evidence.segment_delivery_traversal_result == "accepted"
    assert evidence.byte_integrity_result == "accepted"
    assert evidence.storage_coordinates_hidden_result == "accepted"
    assert evidence.range_readiness_applicability == "not_required"
    assert evidence.download_readiness_applicability == "not_required"
    assert RANGE_READINESS_APPLICABILITY == "not_required"
    assert DOWNLOAD_READINESS_APPLICABILITY == "not_required"


async def test_manifest_delivery_rewrites_to_the_relative_route_form_when_templated():
    # CG11-6D §6.6: the rewrite's target moved from the opaque scheme to a
    # relative URL on the registered route, and the four scheme assertions
    # moved with it. The negative assertions below stand unchanged.
    service, events, _storage = _service(
        member_uri_template="media?member={member_reference}"
    )

    delivered = await service.deliver_entry_manifest(_request())

    assert events == ["authorize", "resolve", "storage:entry-ref"]
    assert delivered.member_references == ("playlist-ref",)
    assert b"media?member=playlist-ref" in delivered.body
    assert b"aveli-media-member:" not in delivered.body
    assert b"video/main.m3u8" not in delivered.body
    assert b"media-1" not in delivered.body
    assert b"family-1" not in delivered.body
    assert b"token" not in delivered.body.lower()
    assert b"storage" not in delivered.body.lower()
    assert b"http" not in delivered.body.lower()


async def test_media_playlist_delivery_rewrites_segments_to_the_relative_form():
    service, _events, _storage = _service(
        member_uri_template="media?member={member_reference}"
    )

    delivered = await service.deliver_member(
        _request(),
        member_reference="playlist-ref",
    )

    assert b"media?member=segment-ref" in delivered.body
    assert b"aveli-media-member:" not in delivered.body
    assert b"segments/segment-000.ts" not in delivered.body


async def test_an_untemplated_service_still_emits_the_opaque_scheme():
    service, _events, _storage = _service()

    delivered = await service.deliver_entry_manifest(_request())
    assert delivered.member_references == ("playlist-ref",)
    assert b"aveli-media-member:playlist-ref" in delivered.body

    member = await service.deliver_member(
        _request(),
        member_reference="playlist-ref",
    )
    assert b"aveli-media-member:segment-ref" in member.body


async def test_a_non_relative_member_uri_template_is_refused_at_construction():
    for hazardous in (
        "https://example.com/{member_reference}",
        "//host/{member_reference}",
        "/absolute/{member_reference}",
        "aveli-media-member:{member_reference}",
        "missing-the-token",
        "twice {member_reference}{member_reference}",
        "spa ced?member={member_reference}",
    ):
        with pytest.raises(RecordingMediaDeliveryFailure) as refused:
            _service(member_uri_template=hazardous)
        assert refused.value.reason_code == (
            "recording_media_delivery_member_uri_template_invalid"
        )


async def test_uri_attributes_carry_the_relative_form_in_quotes():
    entry_body = b"\n".join(
        (
            b"#EXTM3U",
            b'#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio",URI="audio/main.m3u8"',
            b'#EXT-X-STREAM-INF:BANDWIDTH=1200000,AUDIO="audio"',
            b"video/main.m3u8",
        )
    )
    family = _family(entry_body=entry_body)
    audio_member = _member(
        reference="audio-playlist-ref",
        kind="media_playlist",
        logical_uri="audio/main.m3u8",
        body=_PLAYLIST_BODY,
    )
    family = replace(family, members=(*family.members, audio_member))
    service, _events, _storage = _service(
        family=family,
        entry_body=entry_body,
        member_uri_template="media?member={member_reference}",
    )

    delivered = await service.deliver_entry_manifest(_request())

    assert delivered.member_references == (
        "audio-playlist-ref",
        "playlist-ref",
    )
    assert b'URI="media?member=audio-playlist-ref"' in delivered.body
    assert b"media?member=playlist-ref" in delivered.body
    assert b"aveli-media-member:" not in delivered.body
    assert b"audio/main.m3u8" not in delivered.body
    assert b"video/main.m3u8" not in delivered.body


async def test_key_or_map_uri_attributes_are_not_part_of_v1_delivery_profile():
    entry_body = b"\n".join(
        (
            b"#EXTM3U",
            b'#EXT-X-KEY:METHOD=AES-128,URI="video/main.m3u8"',
            b"#EXT-X-STREAM-INF:BANDWIDTH=1200000",
            b"video/main.m3u8",
        )
    )
    service, _events, _storage = _service(
        family=_family(entry_body=entry_body),
        entry_body=entry_body,
    )

    with pytest.raises(RecordingMediaDeliveryFailure) as exc_info:
        await service.deliver_entry_manifest(_request())

    assert exc_info.value.outcome == "rejected"
    assert (
        exc_info.value.reason_code
        == "recording_media_delivery_manifest_uri_attribute_unsupported"
    )


async def test_authorization_failure_prevents_resolver_and_storage_access():
    service, events, _storage = _service(
        authorization_failure=RecordingMediaDeliveryAdapterFailure(
            "rejected",
            "recording_media_delivery_access_denied",
        )
    )

    with pytest.raises(RecordingMediaDeliveryFailure) as exc_info:
        await service.deliver_entry_manifest(_request())

    assert exc_info.value.outcome == "rejected"
    assert exc_info.value.reason_code == "recording_media_delivery_access_denied"
    assert events == ["authorize"]


async def test_actual_range_is_normalized_forwarded_and_validated_by_media_boundary():
    service, events, storage = _service()

    delivered = await service.deliver_member(
        _request(),
        member_reference="segment-ref",
        byte_range=RequestedMediaByteRange(start=3, end_inclusive=10_000),
    )

    expected_end = len(_SEGMENT_BODY) - 1
    assert events == ["authorize", "resolve", "storage:segment-ref"]
    assert storage.requested_ranges == [("segment-ref", 3, expected_end)]
    assert delivered.body == _SEGMENT_BODY[3:]
    assert delivered.delivered_range is not None
    assert delivered.delivered_range.start == 3
    assert delivered.delivered_range.end_inclusive == expected_end
    assert delivered.total_byte_count == len(_SEGMENT_BODY)


async def test_suffix_range_is_forwarded_without_changing_readiness_applicability():
    service, _events, storage = _service()

    delivered = await service.deliver_member(
        _request(),
        member_reference="segment-ref",
        byte_range=RequestedMediaByteRange(suffix_length=7),
    )

    assert delivered.body == _SEGMENT_BODY[-7:]
    assert storage.requested_ranges == [
        ("segment-ref", len(_SEGMENT_BODY) - 7, len(_SEGMENT_BODY) - 1)
    ]
    assert RANGE_READINESS_APPLICABILITY == "not_required"


async def test_range_response_mismatch_fails_closed_as_reconciliation():
    service, _events, storage = _service()
    storage.override_range_end = 4

    with pytest.raises(RecordingMediaDeliveryFailure) as exc_info:
        await service.deliver_member(
            _request(),
            member_reference="segment-ref",
            byte_range=RequestedMediaByteRange(start=2, end_inclusive=8),
        )

    assert exc_info.value.outcome == "reconciliation_required"
    assert (
        exc_info.value.reason_code == "recording_media_delivery_range_response_conflict"
    )


@pytest.mark.parametrize(
    "manifest_uri",
    [
        "https://storage.invalid/private/main.m3u8",
        "//storage.invalid/private/main.m3u8",
        "../other-media/main.m3u8",
        "video/../../other-media/main.m3u8",
        "/absolute/main.m3u8",
        "video/%2e%2e/main.m3u8",
    ],
)
async def test_manifest_rejects_external_or_traversal_member_uris(manifest_uri: str):
    entry_body = f"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\n{manifest_uri}".encode()
    service, events, _storage = _service(
        family=_family(entry_body=entry_body),
        entry_body=entry_body,
    )

    with pytest.raises(RecordingMediaDeliveryFailure) as exc_info:
        await service.deliver_entry_manifest(_request())

    assert exc_info.value.outcome == "rejected"
    assert (
        exc_info.value.reason_code == "recording_media_delivery_manifest_uri_forbidden"
    )
    assert events == ["authorize", "resolve", "storage:entry-ref"]


async def test_manifest_rejects_safe_but_unknown_or_cross_media_member():
    entry_body = b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nother/main.m3u8"
    service, _events, _storage = _service(
        family=_family(entry_body=entry_body),
        entry_body=entry_body,
    )

    with pytest.raises(RecordingMediaDeliveryFailure) as exc_info:
        await service.deliver_entry_manifest(_request())

    assert exc_info.value.outcome == "rejected"
    assert (
        exc_info.value.reason_code
        == "recording_media_delivery_manifest_member_not_in_current_family"
    )


@pytest.mark.parametrize(
    ("family", "purpose", "expected_outcome"),
    [
        (_family(is_current=False), "governed_delivery", "reconciliation_required"),
        (_family(lifecycle_state="deleted"), "governed_delivery", "rejected"),
        (
            _family(lifecycle_state="unknown"),
            "governed_delivery",
            "reconciliation_required",
        ),
        (_family(lifecycle_state="validating"), "governed_delivery", "rejected"),
    ],
)
async def test_stale_deleted_unknown_or_not_ready_family_never_reaches_storage(
    family: GovernedRecordingMediaOutputFamily,
    purpose: str,
    expected_outcome: str,
):
    service, events, _storage = _service(family=family)

    with pytest.raises(RecordingMediaDeliveryFailure) as exc_info:
        await service.deliver_entry_manifest(_request(purpose=purpose))

    assert exc_info.value.outcome == expected_outcome
    assert events == ["authorize", "resolve"]


async def test_attempt_mismatch_is_stale_and_never_reaches_storage():
    service, events, _storage = _service(
        family=_family(processing_attempt_id="attempt-stale")
    )

    with pytest.raises(RecordingMediaDeliveryFailure) as exc_info:
        await service.deliver_entry_manifest(_request())

    assert exc_info.value.outcome == "reconciliation_required"
    assert (
        exc_info.value.reason_code
        == "recording_media_delivery_stale_or_conflicting_family"
    )
    assert events == ["authorize", "resolve"]


async def test_unknown_opaque_member_reference_never_reaches_storage():
    service, events, _storage = _service()

    with pytest.raises(RecordingMediaDeliveryFailure) as exc_info:
        await service.deliver_member(
            _request(),
            member_reference="other-media-segment",
        )

    assert exc_info.value.outcome == "rejected"
    assert (
        exc_info.value.reason_code
        == "recording_media_delivery_member_not_in_current_family"
    )
    assert events == ["authorize", "resolve"]


async def test_stored_size_or_digest_conflict_blocks_readiness_probe():
    service, events, storage = _service(family=_family(lifecycle_state="validating"))
    storage.stored_byte_count_delta = 1

    with pytest.raises(RecordingMediaDeliveryFailure) as exc_info:
        await service.controlled_readiness_probe(_request(purpose="readiness_probe"))

    assert exc_info.value.outcome == "reconciliation_required"
    assert (
        exc_info.value.reason_code
        == "recording_media_delivery_stored_integrity_conflict"
    )
    assert events == ["authorize", "resolve", "storage:entry-ref"]


async def test_manifest_without_terminal_end_is_rejected_before_segment_read():
    incomplete_playlist = b"#EXTM3U\n#EXTINF:6.0,\nsegments/segment-000.ts"
    family = _family(lifecycle_state="validating")
    members = tuple(
        replace(
            member,
            byte_count=len(incomplete_playlist),
            sha256_digest=_digest(incomplete_playlist),
        )
        if member.member_reference == "playlist-ref"
        else member
        for member in family.members
    )
    service, events, storage = _service(family=replace(family, members=members))
    storage.objects["playlist-ref"] = incomplete_playlist

    with pytest.raises(RecordingMediaDeliveryFailure) as exc_info:
        await service.controlled_readiness_probe(_request(purpose="readiness_probe"))

    assert exc_info.value.outcome == "rejected"
    assert (
        exc_info.value.reason_code
        == "recording_media_delivery_manifest_terminal_end_missing"
    )
    assert events == [
        "authorize",
        "resolve",
        "storage:entry-ref",
        "storage:playlist-ref",
    ]


async def test_byte_range_playlist_dependency_is_rejected_for_v1():
    playlist = b"\n".join(
        (
            b"#EXTM3U",
            b"#EXT-X-BYTERANGE:100@0",
            b"segments/segment-000.ts",
            b"#EXT-X-ENDLIST",
        )
    )
    family = _family(lifecycle_state="validating")
    members = tuple(
        replace(
            member,
            byte_count=len(playlist),
            sha256_digest=_digest(playlist),
        )
        if member.member_reference == "playlist-ref"
        else member
        for member in family.members
    )
    service, _events, storage = _service(family=replace(family, members=members))
    storage.objects["playlist-ref"] = playlist

    with pytest.raises(RecordingMediaDeliveryFailure) as exc_info:
        await service.controlled_readiness_probe(_request(purpose="readiness_probe"))

    assert exc_info.value.outcome == "rejected"
    assert (
        exc_info.value.reason_code
        == "recording_media_delivery_byte_range_playlist_forbidden"
    )


async def test_adapter_reason_is_sanitized_and_authorization_context_is_not_repr_exposed():
    request = _request()
    service, events, _storage = _service(
        authorization_failure=RecordingMediaDeliveryAdapterFailure(
            "reconciliation_required",
            "https://storage.invalid/private?token=secret",
        )
    )

    assert "must-never-escape" not in repr(request)
    with pytest.raises(RecordingMediaDeliveryFailure) as exc_info:
        await service.deliver_entry_manifest(request)

    assert (
        exc_info.value.reason_code
        == "recording_media_delivery_adapter_failure_unclassified"
    )
    assert "storage" not in str(exc_info.value)
    assert "secret" not in str(exc_info.value)
    assert events == ["authorize"]
