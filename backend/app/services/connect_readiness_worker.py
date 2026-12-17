
import asyncio
import logging
from collections import Counter

from ..db import pool
from ..repositories import connect as repo
from . import connect_account_service as service
from . import connect_provider_adapter as adapter

logger = logging.getLogger(__name__)


async def process_event(event, counts):
    binding = None
    async with pool.connection() as conn:
        binding = await repo.binding_by_account(conn, event["provider_account_id"], event["mode"])
    if binding is None:
        async with pool.connection() as conn:
            async with conn.transaction():
                await repo.insert_position(conn, "account_event", event["event_id"])
        counts["unbound"] += 1
        return
    read = await adapter.PROVIDER.retrieve_account(binding["provider_account_id"])
    if read.kind == "unknown":
        counts["read_retry_pending"] += 1
        return
    async with pool.connection() as conn:
        async with conn.transaction():
            await repo.lock(conn, [str(binding["user_id"])])
            if await repo.position(conn, "account_event", event["event_id"]):
                counts["already_processed"] += 1
                return
            await service.record_observation(conn, binding, read, source="event", source_event_id=event["event_id"])
            await repo.insert_position(conn, "account_event", event["event_id"])
    counts["observed"] += 1


async def run_once(*, batch_size=100):
    counts = Counter()
    async with pool.connection() as conn:
        events = await repo.unprocessed_recorded_events(conn, limit=batch_size)
    for event in events:
        try:
            await process_event(event, counts)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            counts["retry_pending"] += 1
            counts["retry_class:" + type(exc).__name__] += 1
    return dict(counts)
