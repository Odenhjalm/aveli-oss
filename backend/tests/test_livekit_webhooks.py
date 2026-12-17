import httpx
import pytest
from jose import jwt

from app.repositories import livekit_jobs as livekit_jobs_repo
from app.services import livekit as livekit_service
from app.services import livekit_events
from app.services.livekit_webhook_handler import handle_livekit_webhook

pytestmark = pytest.mark.anyio("asyncio")


class _FakeAsyncClient:
    response: httpx.Response
    calls: list[dict] = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):  # noqa: ANN001
        return None

    async def post(self, url, *, headers, json):  # noqa: A002, ANN001
        self.calls.append({"url": url, "headers": headers, "json": json})
        return self.response


async def test_livekit_worker_start_is_inert():
    await livekit_events.start_worker()
    await livekit_events.start_worker(verification_mode=True)

    metrics = livekit_events.get_metrics()
    assert metrics["worker_running"] is False
    assert metrics["queue_size"] == 0
    assert metrics["pending_jobs"] == 0
    assert metrics["failed_jobs"] == 0
    assert metrics["verification_mode"] is False
    assert metrics["write_suppressed"] is True


async def test_livekit_enqueue_is_forbidden():
    with pytest.raises(livekit_events.LiveKitPausedError, match="paused"):
        await livekit_events.enqueue_webhook({"event": "room_started"})


async def test_livekit_event_processing_is_forbidden():
    with pytest.raises(livekit_events.LiveKitPausedError, match="paused"):
        await livekit_events.process_livekit_event({"event": "participant_joined"})


async def test_livekit_room_create_fails_closed_without_provider_config(monkeypatch):
    monkeypatch.setattr(livekit_service.settings, "livekit_api_key", None)
    monkeypatch.setattr(livekit_service.settings, "livekit_api_secret", None)
    monkeypatch.setattr(livekit_service.settings, "livekit_api_url", None)

    with pytest.raises(livekit_service.LiveKitRESTError, match="livekit_config_missing"):
        await livekit_service.create_room("room")


async def test_livekit_room_create_uses_room_service_transport_adapter(monkeypatch):
    _FakeAsyncClient.calls = []
    _FakeAsyncClient.response = httpx.Response(
        200,
        json={"sid": "RM_123", "name": "provider-room"},
        request=httpx.Request(
            "POST",
            "https://livekit.example.test/twirp/livekit.RoomService/CreateRoom",
        ),
    )
    monkeypatch.setattr(livekit_service.settings, "livekit_api_key", "api-key")
    monkeypatch.setattr(livekit_service.settings, "livekit_api_secret", "api-secret")
    monkeypatch.setattr(
        livekit_service.settings,
        "livekit_api_url",
        "https://livekit.example.test",
    )
    monkeypatch.setattr(livekit_service.httpx, "AsyncClient", _FakeAsyncClient)

    result = await livekit_service.create_room(
        "provider-room",
        metadata={"provider_authority": False},
        max_participants=12,
        empty_timeout=30,
    )

    assert result.provider_room_id == "RM_123"
    assert result.provider_room_name == "provider-room"
    call = _FakeAsyncClient.calls[0]
    assert call["url"].endswith("/twirp/livekit.RoomService/CreateRoom")
    assert call["json"]["name"] == "provider-room"
    assert call["json"]["maxParticipants"] == 12
    assert call["json"]["emptyTimeout"] == 30
    assert call["json"]["metadata"] == '{"provider_authority":false}'
    token = call["headers"]["Authorization"].removeprefix("Bearer ")
    claims = jwt.decode(token, "api-secret", algorithms=["HS256"])
    assert claims["iss"] == "api-key"
    assert claims["video"]["room"] == "provider-room"
    assert claims["video"]["roomAdmin"] is True
    assert claims["video"]["roomCreate"] is True


async def test_livekit_room_end_fails_closed_without_provider_config(monkeypatch):
    monkeypatch.setattr(livekit_service.settings, "livekit_api_key", None)
    monkeypatch.setattr(livekit_service.settings, "livekit_api_secret", None)
    monkeypatch.setattr(livekit_service.settings, "livekit_api_url", None)

    with pytest.raises(livekit_service.LiveKitRESTError, match="livekit_config_missing"):
        await livekit_service.end_room("room")


async def test_livekit_room_end_uses_room_create_grant_for_delete_room(monkeypatch):
    _FakeAsyncClient.calls = []
    _FakeAsyncClient.response = httpx.Response(
        200,
        json={},
        request=httpx.Request(
            "POST",
            "https://livekit.example.test/twirp/livekit.RoomService/DeleteRoom",
        ),
    )
    monkeypatch.setattr(livekit_service.settings, "livekit_api_key", "api-key")
    monkeypatch.setattr(livekit_service.settings, "livekit_api_secret", "api-secret")
    monkeypatch.setattr(
        livekit_service.settings,
        "livekit_api_url",
        "https://livekit.example.test",
    )
    monkeypatch.setattr(livekit_service.httpx, "AsyncClient", _FakeAsyncClient)

    result = await livekit_service.end_room("provider-room")

    assert result.provider_status == "ended"
    call = _FakeAsyncClient.calls[0]
    assert call["url"].endswith("/twirp/livekit.RoomService/DeleteRoom")
    assert call["json"] == {"room": "provider-room"}
    token = call["headers"]["Authorization"].removeprefix("Bearer ")
    claims = jwt.decode(token, "api-secret", algorithms=["HS256"])
    assert claims["iss"] == "api-key"
    assert claims["video"]["room"] == "provider-room"
    assert claims["video"]["roomAdmin"] is True
    assert claims["video"]["roomCreate"] is True


async def test_livekit_room_end_treats_missing_provider_room_as_idempotent(
    monkeypatch,
):
    _FakeAsyncClient.calls = []
    _FakeAsyncClient.response = httpx.Response(
        404,
        json={"code": "not_found"},
        request=httpx.Request(
            "POST",
            "https://livekit.example.test/twirp/livekit.RoomService/DeleteRoom",
        ),
    )
    monkeypatch.setattr(livekit_service.settings, "livekit_api_key", "api-key")
    monkeypatch.setattr(livekit_service.settings, "livekit_api_secret", "api-secret")
    monkeypatch.setattr(
        livekit_service.settings,
        "livekit_api_url",
        "https://livekit.example.test",
    )
    monkeypatch.setattr(livekit_service.httpx, "AsyncClient", _FakeAsyncClient)

    result = await livekit_service.end_room("provider-room")

    assert result.already_closed is True
    assert result.provider_status == "not_found"
    call = _FakeAsyncClient.calls[0]
    assert call["url"].endswith("/twirp/livekit.RoomService/DeleteRoom")
    assert call["json"] == {"room": "provider-room"}
    token = call["headers"]["Authorization"].removeprefix("Bearer ")
    claims = jwt.decode(token, "api-secret", algorithms=["HS256"])
    assert claims["video"]["roomAdmin"] is True
    assert claims["video"]["roomCreate"] is True


async def test_livekit_recording_start_uses_egress_transport_adapter(monkeypatch):
    _FakeAsyncClient.calls = []
    _FakeAsyncClient.response = httpx.Response(
        200,
        json={"egressId": "EG_123", "status": "EGRESS_STARTING"},
        request=httpx.Request(
            "POST",
            "https://livekit.example.test/twirp/livekit.Egress/StartRoomCompositeEgress",
        ),
    )
    monkeypatch.setattr(livekit_service.settings, "livekit_api_key", "api-key")
    monkeypatch.setattr(livekit_service.settings, "livekit_api_secret", "api-secret")
    monkeypatch.setattr(
        livekit_service.settings,
        "livekit_api_url",
        "https://livekit.example.test",
    )
    monkeypatch.setattr(livekit_service.httpx, "AsyncClient", _FakeAsyncClient)

    result = await livekit_service.start_recording(
        "provider-room",
        metadata={"provider_authority": False},
        filepath="live-recordings/provider-room/test.mp4",
    )

    assert result.provider_reference_id == "EG_123"
    assert result.provider_status == "EGRESS_STARTING"
    call = _FakeAsyncClient.calls[0]
    assert call["url"].endswith("/twirp/livekit.Egress/StartRoomCompositeEgress")
    assert call["json"] == {
        "roomName": "provider-room",
        "layout": "speaker",
        "fileOutputs": [
            {
                "fileType": "MP4",
                "filepath": "live-recordings/provider-room/test.mp4",
            }
        ],
    }
    token = call["headers"]["Authorization"].removeprefix("Bearer ")
    claims = jwt.decode(token, "api-secret", algorithms=["HS256"])
    assert claims["video"]["room"] == "provider-room"
    assert claims["video"]["roomRecord"] is True
    assert claims["video"]["roomCreate"] is False


async def test_livekit_recording_stop_uses_egress_transport_adapter(monkeypatch):
    _FakeAsyncClient.calls = []
    _FakeAsyncClient.response = httpx.Response(
        200,
        json={"egressId": "EG_123", "status": "EGRESS_COMPLETE"},
        request=httpx.Request(
            "POST",
            "https://livekit.example.test/twirp/livekit.Egress/StopEgress",
        ),
    )
    monkeypatch.setattr(livekit_service.settings, "livekit_api_key", "api-key")
    monkeypatch.setattr(livekit_service.settings, "livekit_api_secret", "api-secret")
    monkeypatch.setattr(
        livekit_service.settings,
        "livekit_api_url",
        "https://livekit.example.test",
    )
    monkeypatch.setattr(livekit_service.httpx, "AsyncClient", _FakeAsyncClient)

    result = await livekit_service.stop_recording(
        "provider-room",
        provider_reference_id="EG_123",
        metadata={"provider_authority": False},
    )

    assert result.provider_reference_id == "EG_123"
    assert result.provider_status == "EGRESS_COMPLETE"
    call = _FakeAsyncClient.calls[0]
    assert call["url"].endswith("/twirp/livekit.Egress/StopEgress")
    assert call["json"] == {"egressId": "EG_123"}
    token = call["headers"]["Authorization"].removeprefix("Bearer ")
    claims = jwt.decode(token, "api-secret", algorithms=["HS256"])
    assert claims["video"]["room"] == "provider-room"
    assert claims["video"]["roomRecord"] is True
    assert claims["video"]["roomCreate"] is False


async def test_livekit_webhook_handler_returns_inert_response():
    response = await handle_livekit_webhook(
        {"event": "room_started"},
        signature="anything",
    )

    assert response == {
        "queued": False,
        "status": "paused",
        "reason": "livekit_runtime_paused",
    }


async def test_livekit_queue_read_helpers_return_paused_constants():
    assert await livekit_jobs_repo.get_webhook_job_counts() == {
        "pending": 0,
        "failed": 0,
    }
    assert await livekit_jobs_repo.get_webhook_queue_snapshot() == {
        "pending": 0,
        "processing": 0,
        "failed": 0,
        "next_due_at": None,
        "last_failed_at": None,
    }
    assert await livekit_jobs_repo.list_recent_failed_webhook_jobs() == []


@pytest.mark.parametrize(
    ("function_name", "args", "kwargs"),
    [
        ("release_processing_webhook_jobs", (), {}),
        ("create_webhook_job", ({"event": "room_started"},), {}),
        ("lock_webhook_job", ("job-1",), {}),
        ("fetch_and_lock_due_webhook_jobs", (), {}),
        ("delete_webhook_job", ("job-1",), {}),
        (
            "schedule_webhook_retry",
            ("job-1",),
            {"attempt": 1, "next_run_at": object(), "last_error": "boom"},
        ),
        ("mark_webhook_job_failed", ("job-1",), {"attempt": 1, "last_error": "boom"}),
    ],
)
async def test_livekit_queue_mutators_are_forbidden(function_name, args, kwargs):
    function = getattr(livekit_jobs_repo, function_name)

    with pytest.raises(RuntimeError, match="queue mutation is forbidden"):
        await function(*args, **kwargs)
