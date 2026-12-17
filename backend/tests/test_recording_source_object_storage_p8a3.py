
from __future__ import annotations

from dataclasses import replace
import hashlib
import inspect
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.config import settings
from app.repositories import gathering_recordings as recording_repository
from app.services import gathering_recording_artifact_worker as worker
from app.services import gathering_recording_media_source_resolver as media_resolver
from app.services import gathering_recording_provider_service as provider_service
from app.services import livekit
from app.services import recording_source_object_storage as object_storage
from app.services.gathering_recording_artifact_source_resolver import (
    OpaqueRecordingOutputDescriptor,
    ProtectedSourceFetchFailure,
    RecordingArtifactSourceResolver,
    SourceResolutionFailure,
)


pytestmark = pytest.mark.anyio("asyncio")

# Placeholder values only.  None of these is a credential; the endpoint host is
# a reserved `.test` name that resolves nowhere.
BUCKET = "recording-source"
ENDPOINT = "https://project.storage.example.test/storage/v1/s3"
REGION = "eu-west-1"
ACCESS_KEY_ID = "PLACEHOLDER-ACCESS-KEY-ID"
SECRET_ACCESS_KEY = "PLACEHOLDER-SECRET-ACCESS-KEY"

SOURCE_BYTES = b"canonical-recording-source-bytes"
SOURCE_SHA256 = hashlib.sha256(SOURCE_BYTES).hexdigest()
PROVIDER_REPORTED_CHECKSUM = "f" * 64


def _use_object_storage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "recording_source_storage_backend", "s3")
    monkeypatch.setattr(settings, "recording_source_s3_endpoint_url", ENDPOINT)
    monkeypatch.setattr(settings, "recording_source_s3_region", REGION)
    monkeypatch.setattr(settings, "recording_source_s3_bucket", BUCKET)
    monkeypatch.setattr(settings, "recording_source_s3_access_key_id", ACCESS_KEY_ID)
    monkeypatch.setattr(
        settings, "recording_source_s3_secret_access_key", SECRET_ACCESS_KEY
    )


def _use_local_storage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "recording_source_storage_backend", "local")


def _descriptor(**changes: Any) -> OpaqueRecordingOutputDescriptor:
    value = OpaqueRecordingOutputDescriptor(
        descriptor_id="descriptor-1",
        gathering_id="gathering-1",
        recording_id="recording-1",
        completed_recording_version=2,
        attempt_id="attempt-1",
        segment_id="segment-1",
        start_evidence_decision_id="start-decision-1",
        terminal_evidence_decision_id="terminal-decision-1",
        resolution_version=1,
        source_evidence_status="present",
    )
    return replace(value, **changes)


def _coordinates(**changes: Any) -> worker.ProtectedDescriptorCoordinates:
    values: dict[str, Any] = {
        "descriptor_id": "descriptor-1",
        "provider_name": "livekit",
        "provider_object_identity": "provider-object-1",
        "storage_namespace": BUCKET,
        "storage_object_key": "live-recordings/room/output.mp4",
        "storage_object_version": "source-v1",
        "size_hint_bytes": None,
    }
    values.update(changes)
    return worker.ProtectedDescriptorCoordinates(**values)


def _s3_settings() -> object_storage.RecordingSourceS3Settings:
    return object_storage.RecordingSourceS3Settings(
        endpoint_url=ENDPOINT,
        region=REGION,
        bucket=BUCKET,
        access_key_id=ACCESS_KEY_ID,
        secret_access_key=SECRET_ACCESS_KEY,
    )


def _mock_client(handler: Any) -> object_storage.RecordingSourceObjectStorageClient:
    """A client whose only transport is an in-process mock — never a socket."""

    return object_storage.RecordingSourceObjectStorageClient(
        _s3_settings(),
        client_factory=lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(handler)
        ),
    )


def _object_handler(
    *,
    status_code: int = 200,
    body: bytes = SOURCE_BYTES,
    headers: dict[str, str] | None = None,
    seen: list[httpx.Request] | None = None,
) -> Any:
    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if status_code >= 400:
            return httpx.Response(
                status_code,
                text=(
                    f"<Error><BucketName>{BUCKET}</BucketName>"
                    f"<Key>live-recordings/room/output.mp4</Key></Error>"
                ),
            )
        response_headers = {"content-length": str(len(body))}
        response_headers.update(headers or {})
        if request.method == "HEAD":
            return httpx.Response(status_code, headers=response_headers)
        return httpx.Response(status_code, content=body, headers=response_headers)

    return handle


# --------------------------------------------------------------------------
# (a) The default backend is "local" and behaves exactly as it did before.
# --------------------------------------------------------------------------


def test_default_backend_is_local_and_needs_no_configuration() -> None:
    assert settings.recording_source_storage_backend == "local"
    assert settings.recording_source_uses_object_storage is False


async def test_local_backend_factory_matches_direct_local_construction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_local_storage(monkeypatch)
    source = tmp_path / "recordings" / "source.mp4"
    source.parent.mkdir()
    source.write_bytes(SOURCE_BYTES)
    coordinates = _coordinates(
        storage_namespace="recordings",
        storage_object_key="source.mp4",
        size_hint_bytes=len(SOURCE_BYTES),
    )

    built = worker.build_protected_source_fetcher(
        coordinates=coordinates, local_root=tmp_path
    )
    direct = worker.ProtectedLocalArtifactSourceFetcher(
        root=tmp_path, coordinates=coordinates
    )

    assert isinstance(built, worker.ProtectedLocalArtifactSourceFetcher)
    built_material = await built.materialize(_descriptor())
    direct_material = await direct.materialize(_descriptor())
    assert built_material == direct_material
    assert built_material.local_path == source
    # Unchanged: the local fetcher never claims an independently trusted digest.
    assert built_material.independently_trusted_sha256 is None


@pytest.mark.parametrize(
    "function",
    [
        worker._validation_runtime,
        worker._confirm_retention_source,
        worker._process_source_cleanup,
        media_resolver.RecordingMediaSourceResolver.open,
    ],
)
def test_every_call_site_selects_its_fetcher_through_the_shared_factory(
    function: Any,
) -> None:
    source = inspect.getsource(function)
    assert "build_protected_source_fetcher" in source
    assert "ProtectedLocalArtifactSourceFetcher(" not in source
    assert "ProtectedObjectStorageArtifactSourceFetcher(" not in source
    assert "recording_source_storage_backend" not in source


def test_object_storage_backend_is_selected_only_when_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_object_storage(monkeypatch)
    fetcher = worker.build_protected_source_fetcher(
        coordinates=_coordinates(), local_root=tmp_path
    )
    assert isinstance(fetcher, worker.ProtectedObjectStorageArtifactSourceFetcher)




async def test_materialize_downloads_to_absolute_path_and_self_computes_sha256(
) -> None:
    seen: list[httpx.Request] = []
    fetcher = worker.ProtectedObjectStorageArtifactSourceFetcher(
        client_factory=lambda: _mock_client(
            _object_handler(
                seen=seen,
                # Provider-reported integrity metadata, deliberately wrong.
                headers={"etag": f'"{PROVIDER_REPORTED_CHECKSUM}"'},
            )
        ),
        coordinates=_coordinates(size_hint_bytes=len(SOURCE_BYTES)),
    )

    material = await fetcher.materialize(_descriptor())
    try:
        assert material.local_path.is_absolute()
        assert material.local_path.read_bytes() == SOURCE_BYTES
        assert material.authoritative_size_bytes == len(SOURCE_BYTES)
        # The digest is computed over the received bytes, never taken from the
        # provider's ETag.
        assert material.independently_trusted_sha256 == SOURCE_SHA256
        assert material.independently_trusted_sha256 != PROVIDER_REPORTED_CHECKSUM
        version = json.loads(material.source_version)
        assert version["digest"] == SOURCE_SHA256
        assert version["size"] == len(SOURCE_BYTES)
        assert PROVIDER_REPORTED_CHECKSUM not in material.source_version
        # Path-style addressing beneath the endpoint's own base path.
        assert seen[0].url.path == (
            "/storage/v1/s3/recording-source/live-recordings/room/output.mp4"
        )
        assert seen[0].headers["authorization"].startswith("AWS4-HMAC-SHA256 ")
        assert SECRET_ACCESS_KEY not in seen[0].headers["authorization"]
    finally:
        await fetcher.release(material)
    assert not material.local_path.exists()
    assert not material.local_path.parent.exists()


async def test_resolver_accepts_object_storage_material_end_to_end() -> None:
    fetcher = worker.ProtectedObjectStorageArtifactSourceFetcher(
        client_factory=lambda: _mock_client(_object_handler()),
        coordinates=_coordinates(),
    )
    resolver = RecordingArtifactSourceResolver(fetcher)

    async with resolver.open(_descriptor()) as lease:
        assert lease.material.independently_trusted_sha256 == SOURCE_SHA256
        assert lease.material.local_path.is_absolute()
        await resolver.confirm_unchanged(lease)
    assert not lease.material.local_path.exists()


async def test_size_hint_conflict_is_reconciliation_required() -> None:
    fetcher = worker.ProtectedObjectStorageArtifactSourceFetcher(
        client_factory=lambda: _mock_client(_object_handler()),
        coordinates=_coordinates(size_hint_bytes=len(SOURCE_BYTES) + 1),
    )
    with pytest.raises(ProtectedSourceFetchFailure) as raised:
        await fetcher.materialize(_descriptor())
    assert raised.value.outcome == "reconciliation_required"
    assert raised.value.reason_code == (
        "artifact_source_provider_size_evidence_conflict"
    )


async def test_observe_detects_a_changed_byte_count() -> None:
    body = {"value": SOURCE_BYTES}

    def handle(request: httpx.Request) -> httpx.Response:
        current = body["value"]
        headers = {"content-length": str(len(current))}
        if request.method == "HEAD":
            return httpx.Response(200, headers=headers)
        return httpx.Response(200, content=current, headers=headers)

    fetcher = worker.ProtectedObjectStorageArtifactSourceFetcher(
        client_factory=lambda: _mock_client(handle),
        coordinates=_coordinates(),
    )
    material = await fetcher.materialize(_descriptor())
    try:
        # The object is replaced between materialization and observation.
        body["value"] = SOURCE_BYTES + b"appended"
        observation = await fetcher.observe(_descriptor(), material)
        assert observation.authoritative_size_bytes != (
            material.authoritative_size_bytes
        )
        assert observation.source_version != material.source_version
        # And the resolver turns that difference into a classified refusal.
        with pytest.raises(SourceResolutionFailure) as raised:
            RecordingArtifactSourceResolver._validate_observation(
                material, observation
            )
        assert raised.value.reason_code == (
            "artifact_source_immutable_binding_conflict"
        )
    finally:
        await fetcher.release(material)


async def test_namespace_binding_conflict_is_refused() -> None:
    fetcher = worker.ProtectedObjectStorageArtifactSourceFetcher(
        client_factory=lambda: _mock_client(_object_handler()),
        coordinates=_coordinates(storage_namespace="a-different-bucket"),
    )
    with pytest.raises(ProtectedSourceFetchFailure) as raised:
        await fetcher.materialize(_descriptor())
    assert raised.value.outcome == "reconciliation_required"
    assert raised.value.reason_code == "artifact_source_namespace_binding_conflict"


@pytest.mark.parametrize(
    "storage_object_key",
    ["/absolute/output.mp4", "../escape/output.mp4", "back\\slash.mp4"],
)
async def test_unsafe_object_keys_are_refused(storage_object_key: str) -> None:
    fetcher = worker.ProtectedObjectStorageArtifactSourceFetcher(
        client_factory=lambda: _mock_client(_object_handler()),
        coordinates=_coordinates(storage_object_key=storage_object_key),
    )
    with pytest.raises(ProtectedSourceFetchFailure) as raised:
        await fetcher.materialize(_descriptor())
    assert raised.value.outcome == "reconciliation_required"
    assert raised.value.reason_code == "artifact_source_coordinate_invalid"


# --------------------------------------------------------------------------
# (c) Failure classification, without leaking coordinates or credentials.
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status_code", "outcome", "reason_code"),
    [
        (403, "rejected", "artifact_source_object_storage_not_authorized"),
        (401, "rejected", "artifact_source_object_storage_not_authorized"),
        (404, "rejected", "artifact_source_conclusively_absent"),
        (429, "retryable", "artifact_source_object_storage_temporarily_unavailable"),
        (503, "retryable", "artifact_source_object_storage_temporarily_unavailable"),
        (
            400,
            "reconciliation_required",
            "artifact_source_object_storage_response_rejected",
        ),
    ],
)
async def test_status_codes_are_classified_without_leaking_coordinates(
    status_code: int,
    outcome: str,
    reason_code: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fetcher = worker.ProtectedObjectStorageArtifactSourceFetcher(
        client_factory=lambda: _mock_client(
            _object_handler(status_code=status_code)
        ),
        coordinates=_coordinates(),
    )
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(ProtectedSourceFetchFailure) as raised:
            await fetcher.materialize(_descriptor())

    assert raised.value.outcome == outcome
    assert raised.value.reason_code == reason_code
    leaked = (BUCKET, ENDPOINT, ACCESS_KEY_ID, SECRET_ACCESS_KEY, "output.mp4")
    rendered = f"{raised.value.reason_code} {raised.value}"
    assert not any(value in rendered for value in leaked)
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert not any(value in logged for value in leaked)


async def test_transport_failure_is_retryable() -> None:
    def explode(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    fetcher = worker.ProtectedObjectStorageArtifactSourceFetcher(
        client_factory=lambda: _mock_client(explode),
        coordinates=_coordinates(),
    )
    with pytest.raises(ProtectedSourceFetchFailure) as raised:
        await fetcher.materialize(_descriptor())
    assert raised.value.outcome == "retryable"
    assert raised.value.reason_code == (
        "artifact_source_object_storage_temporarily_unavailable"
    )


async def test_head_object_asks_the_gateway_for_the_identity_encoding() -> None:

    seen: list[httpx.Request] = []
    client = _mock_client(_object_handler(seen=seen))

    head = await client.head_object("live-recordings/room/output.mp4")

    assert head.size_bytes == len(SOURCE_BYTES)
    assert [request.headers.get("accept-encoding") for request in seen] == [
        "identity"
    ]


async def test_a_head_without_a_declared_length_is_still_unresolved() -> None:
    """The clause the fix feeds must still fail when there is nothing to read.

    Asking for `identity` gives the head a length; it does not entitle the head
    to invent one.  A response that declares no length is still a size this
    house could not read, and it must still refuse.
    """

    def sizeless(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-encoding": "gzip"})

    client = _mock_client(sizeless)

    with pytest.raises(object_storage.RecordingSourceObjectStorageError) as raised:
        await client.head_object("live-recordings/room/output.mp4")

    assert raised.value.outcome == "reconciliation_required"
    assert raised.value.reason_code == (
        "artifact_source_object_storage_size_unresolved"
    )


async def test_delete_source_removes_the_object_and_tolerates_absence() -> None:
    seen: list[httpx.Request] = []
    fetcher = worker.ProtectedObjectStorageArtifactSourceFetcher(
        client_factory=lambda: _mock_client(_object_handler(seen=seen)),
        coordinates=_coordinates(),
    )
    await fetcher.delete_source()
    assert seen[0].method == "DELETE"

    absent = worker.ProtectedObjectStorageArtifactSourceFetcher(
        client_factory=lambda: _mock_client(_object_handler(status_code=404)),
        coordinates=_coordinates(),
    )
    await absent.delete_source()


async def test_delete_source_refusal_is_classified_as_cleanup_failure() -> None:
    fetcher = worker.ProtectedObjectStorageArtifactSourceFetcher(
        client_factory=lambda: _mock_client(_object_handler(status_code=403)),
        coordinates=_coordinates(),
    )
    with pytest.raises(ProtectedSourceFetchFailure) as raised:
        await fetcher.delete_source()
    assert raised.value.outcome == "rejected"
    assert raised.value.reason_code == "artifact_source_cleanup_not_authorized"


async def test_unconfigured_object_storage_fails_inside_the_resolver_boundary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _use_object_storage(monkeypatch)
    monkeypatch.setattr(settings, "recording_source_s3_bucket", "")
    fetcher = worker.build_protected_source_fetcher(
        coordinates=_coordinates(), local_root=tmp_path
    )
    with pytest.raises(ProtectedSourceFetchFailure) as raised:
        await fetcher.materialize(_descriptor())
    assert raised.value.outcome == "reconciliation_required"
    assert raised.value.reason_code == (
        "artifact_source_object_storage_not_configured"
    )


def test_sigv4_signature_binds_method_path_region_and_key() -> None:
    from datetime import UTC, datetime

    now = datetime(2026, 8, 18, 12, 0, 0, tzinfo=UTC)
    base = dict(
        settings=_s3_settings(),
        canonical_path="/storage/v1/s3/recording-source/output.mp4",
        host="project.storage.example.test",
        now=now,
    )
    signed = object_storage.sigv4_headers(method="GET", **base)
    assert signed["x-amz-date"] == "20260818T120000Z"
    assert "Credential=PLACEHOLDER-ACCESS-KEY-ID/20260818/eu-west-1/s3/" in (
        signed["Authorization"]
    )
    assert "SignedHeaders=host;x-amz-content-sha256;x-amz-date" in (
        signed["Authorization"]
    )
    assert SECRET_ACCESS_KEY not in signed["Authorization"]
    # Deterministic for identical input, and bound to every signed component.
    assert signed == object_storage.sigv4_headers(method="GET", **base)
    for changed in (
        dict(base, method="DELETE"),
        dict(base, canonical_path="/storage/v1/s3/recording-source/other.mp4"),
        dict(base, host="other.example.test"),
        dict(base, now=datetime(2026, 8, 19, 12, 0, 0, tzinfo=UTC)),
        dict(
            base,
            settings=replace(_s3_settings(), region="eu-central-1"),
        ),
        dict(
            base,
            settings=replace(_s3_settings(), secret_access_key="OTHER-PLACEHOLDER"),
        ),
    ):
        variant = dict(changed)
        method = variant.pop("method", "GET")
        assert object_storage.sigv4_headers(method=method, **variant) != signed




def test_egress_payload_has_no_upload_target_on_the_local_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_local_storage(monkeypatch)
    assert livekit._recording_upload_target() is None


def test_egress_upload_target_matches_the_livekit_s3upload_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_object_storage(monkeypatch)
    upload = livekit._recording_upload_target()
    assert upload == {
        "accessKey": ACCESS_KEY_ID,
        "secret": SECRET_ACCESS_KEY,
        "region": REGION,
        "endpoint": ENDPOINT,
        "bucket": BUCKET,
        "forcePathStyle": True,
    }


async def test_start_recording_payload_carries_the_s3_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_object_storage(monkeypatch)
    monkeypatch.setattr(settings, "livekit_api_key", "placeholder-api-key")
    monkeypatch.setattr(settings, "livekit_api_secret", "placeholder-api-secret")
    monkeypatch.setattr(settings, "livekit_api_url", "https://livekit.example.test")
    captured: dict[str, Any] = {}

    class _FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "_FakeClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, **kwargs: Any) -> Any:
            captured["url"] = url
            captured["json"] = kwargs.get("json")
            return SimpleNamespace(
                status_code=200,
                json=lambda: {"egressId": "EG_test", "status": "EGRESS_STARTING"},
            )

    monkeypatch.setattr(
        livekit,
        "httpx",
        SimpleNamespace(
            AsyncClient=_FakeClient,
            HTTPError=httpx.HTTPError,
            Timeout=httpx.Timeout,
        ),
    )

    await livekit.start_recording("room-1", filepath="live-recordings/room/out.mp4")

    file_output = captured["json"]["fileOutputs"][0]
    assert file_output["filepath"] == "live-recordings/room/out.mp4"
    assert file_output["s3"]["bucket"] == BUCKET
    assert file_output["s3"]["endpoint"] == ENDPOINT
    assert file_output["s3"]["forcePathStyle"] is True


# --------------------------------------------------------------------------
# (e) The configured bucket reaches storage_namespace.
# --------------------------------------------------------------------------


def _egress_complete_payload() -> dict[str, Any]:
    return {
        "event": "egress_ended",
        "createdAt": 1_779_000_000,
        "egressInfo": {
            "egressId": "EG_protected_1",
            "roomName": "room-protected-1",
            "status": "EGRESS_COMPLETE",
            "fileResults": [
                {
                    "filename": "live-recordings/room/output.mp4",
                    "size": len(SOURCE_BYTES),
                    "checksum": PROVIDER_REPORTED_CHECKSUM,
                }
            ],
        },
    }


def _correlation() -> provider_service.RecordingEvidenceCorrelation:
    return provider_service.RecordingEvidenceCorrelation(
        provider_room_mapping_id="mapping-1",
        gathering_id="gathering-1",
        recording_id="recording-1",
        attempt_id="attempt-1",
        command_id="command-1",
        command_output_slot_id="slot-1",
        correlation_status="correlated",
    )


def test_normalized_output_omits_the_namespace_on_the_local_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_local_storage(monkeypatch)
    evidence = provider_service.normalize_verified_livekit_egress_event(
        event_class="egress_ended",
        payload=_egress_complete_payload(),
        correlation=_correlation(),
    )
    # Unchanged from before this build: the local fetcher joins the namespace
    # as a path segment, so naming a bucket here would move every local source.
    assert evidence.output_evidence[0].storage_namespace is None


def test_normalized_output_carries_the_configured_bucket_on_the_s3_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_object_storage(monkeypatch)
    evidence = provider_service.normalize_verified_livekit_egress_event(
        event_class="egress_ended",
        payload=_egress_complete_payload(),
        correlation=_correlation(),
    )
    output = evidence.output_evidence[0]
    assert output.storage_namespace == BUCKET
    assert output.provider_object_reference == "live-recordings/room/output.mp4"


class _CapturingConn:
    """Captures every statement the repository issues; no database involved."""

    def __init__(self) -> None:
        self.statements: list[tuple[str, Any]] = []

    async def commit(self) -> None:
        return None


async def test_output_evidence_insert_persists_the_configured_bucket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = _CapturingConn()
    identity_ids = iter(["identity-1", "receipt-1", "queue-1"])

    async def fake_fetchone(_conn: Any, query: str, params: Any = None) -> Any:
        conn.statements.append((query, params))
        normalized = " ".join(query.split())
        if "recording_provider_event_identities" in normalized:
            return {"id": next(identity_ids)}
        if "select exists" in normalized:
            return {"present": False}
        if "recording_provider_evidence_receipts receipt" in normalized:
            return None
        if "insert into app.recording_provider_evidence_receipts" in normalized:
            return {"id": "receipt-1"}
        if "insert into app.recording_provider_evidence_queue " in normalized:
            return {
                "id": "queue-1",
                "queue_status": "queued",
                "attempts": 0,
                "max_attempts": 5,
            }
        return {"id": "row-1"}

    monkeypatch.setattr(recording_repository, "_fetchone", fake_fetchone)

    await recording_repository.persist_and_enqueue_normalized_evidence(
        provider_name="livekit",
        provider_scope_hash="1" * 64,
        provider_event_id="EV_1",
        payload_hash="2" * 64,
        event_class="egress_ended",
        signature_status="verified",
        receipt_disposition="accepted",
        classifier_profile="recording_livekit_egress_evidence_profile_v1",
        normalized_status="egress_complete",
        terminal_outcome_class="terminal_success",
        provider_reported_at=None,
        provider_room_mapping_id=None,
        provider_egress_reference="EG_protected_1",
        provider_egress_reference_hash="3" * 64,
        command_output_slot_id="slot-1",
        gathering_id=None,
        recording_id=None,
        attempt_id=None,
        command_id=None,
        segment_id=None,
        correlation_status="correlated",
        output_evidence=[
            {
                "command_output_slot_id": "slot-1",
                "provider_object_reference": "live-recordings/room/output.mp4",
                "provider_reported_size_bytes": len(SOURCE_BYTES),
                "provider_reported_checksum": PROVIDER_REPORTED_CHECKSUM,
                "container_hint": "mp4",
                "storage_namespace": BUCKET,
            }
        ],
        conn=conn,
    )

    inserts = [
        (query, params)
        for query, params in conn.statements
        if "insert into app.recording_provider_output_evidence" in query
    ]
    assert len(inserts) == 1
    query, params = inserts[0]
    assert "storage_namespace" in query
    assert BUCKET in params


async def test_descriptor_candidate_surfaces_the_stored_namespace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = {
        "id": "queue-1",
        "queue_status": "processing",
        "normalized_status": "egress_complete",
        "correlation_status": "correlated",
        "attempts": 1,
        "gathering_id": None,
        "recording_id": None,
        "attempt_id": None,
    }

    async def fake_fetchone(*args: Any, **kwargs: Any) -> Any:
        return row

    async def fake_fetchall(*args: Any, **kwargs: Any) -> Any:
        return [
            {
                "id": "output-1",
                "output_slot_id": "slot-1",
                "provider_object_identity": "live-recordings/room/output.mp4",
                "storage_namespace": BUCKET,
                "storage_object_key": "live-recordings/room/output.mp4",
                "storage_object_version": None,
                "container_hint": "mp4",
                "size_hint_bytes": len(SOURCE_BYTES),
                "checksum_algorithm_hint": "sha256",
                "checksum_value_hint": PROVIDER_REPORTED_CHECKSUM,
                "duration_hint_ms": None,
            }
        ]

    monkeypatch.setattr(recording_repository, "_fetchone", fake_fetchone)
    monkeypatch.setattr(recording_repository, "_fetchall", fake_fetchall)

    claimed = await recording_repository.claim_next_recording_evidence(
        conn=object(), evidence_id="queue-1"
    )

    assert claimed is not None
    candidate = claimed["descriptor_candidate"]
    assert candidate["storage_namespace"] == BUCKET
    # And the coordinates the protected fetcher will be built from carry it.
    coordinates = worker.ProtectedDescriptorCoordinates.from_mapping(
        {"descriptor_id": "descriptor-1", "provider_name": "livekit", **candidate}
    )
    assert coordinates.storage_namespace == BUCKET


async def test_put_object_streams_its_body_through_a_real_async_client(
    tmp_path: Path,
) -> None:

    body = bytes(range(256)) * 8
    source = tmp_path / "member.ts"
    source.write_bytes(body)
    seen: dict[str, Any] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = await request.aread()
        seen["content_type"] = request.headers.get("content-type")
        seen["payload_sha256"] = request.headers.get("x-amz-content-sha256")
        seen["content_length"] = request.headers.get("content-length")
        return httpx.Response(200)

    stored = await _mock_client(handler).put_object(
        "recording-media/attempt/segment_000.ts",
        source_path=source,
        content_type="video/mp2t",
    )

    assert seen["body"] == body
    assert seen["content_type"] == "video/mp2t"
    assert seen["content_length"] == str(len(body))
    assert seen["payload_sha256"] == hashlib.sha256(body).hexdigest()
    assert stored.sha256 == hashlib.sha256(body).hexdigest()
    assert stored.byte_count == len(body)
