from __future__ import annotations

import asyncio
from contextlib import suppress
import logging
import os
import signal

import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration

from . import (
    education_membership_billing_worker,
    second_subscription_cancellation,
    teacher_student_import_audience_worker,
    classroom_overtime_closure_worker,
    course_drip_worker,
    gathering_recording_artifact_worker,
    gathering_recording_media_worker,
    gathering_recording_worker,
    gathering_replay_auto_publication_sweep,
    gathering_replay_creation_trigger_worker,
    gathering_replay_reconciliation_sweep,
    live_lesson_closure_sweep_worker,
    intro_lesson_email_worker,
    intro_offer_email_worker,
    intro_start_email_worker,
    credential_email_worker,
    course_achievement_worker,
    special_offer_package_description_repair_worker,
    live_lesson_email_worker,
    media_transcode_worker,
    meta_capi_worker,
    notifications_dispatcher_worker,
    teacher_offer_campaign_expiry_worker,
    teacher_offer_campaign_generation_worker,
    teacher_offer_campaign_recurrence_worker,
)
from ..config import backend_test_process_active, settings

logger = logging.getLogger(__name__)
MVP_WORKER_POOL_OPEN_TIMEOUT_SECONDS = 10
# What the two recording steps may use of the sixty seconds Fly allows
# (`kill_timeout` in `fly.toml`).  The rest belongs to all other workers.
RECORDING_STOP_SECONDS = 40.0


def setup_sentry() -> None:
    if backend_test_process_active():
        return
    if not settings.sentry_dsn:
        return
    environment = (
        os.environ.get("APP_ENV")
        or os.environ.get("ENVIRONMENT")
        or os.environ.get("ENV")
    )
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=environment,
        traces_sample_rate=settings.sentry_traces_sample_rate,
        include_local_variables=False,
        integrations=[LoggingIntegration(level=None, event_level=logging.ERROR)],
    )


def _stop_in_order_on_sigterm() -> None:
    """Let a release end the worker the way Ctrl-C does.

    Fly stops a machine with SIGTERM (`kill_signal` in `fly.toml`), and Python
    answers that by ending at once: no `finally` runs.  Every `stop_worker` below
    was then skipped, and a lesson that was being processed kept a claim nobody
    held and waited for a person.  Here the signal cancels the main task instead,
    so the stop sequence runs.  A second signal ends the process at once.
    """

    loop = asyncio.get_running_loop()
    main = asyncio.current_task()
    assert main is not None

    def stop() -> None:
        logger.info("MVP_WORKER_STOP_REQUESTED")
        loop.remove_signal_handler(signal.SIGTERM)
        main.cancel()

    # Windows has no signal handlers on its event loop, and no Fly either.
    with suppress(NotImplementedError):
        loop.add_signal_handler(signal.SIGTERM, stop)


async def _stop_recording_workers() -> None:
    """Both at once and before all others: only they have an hour's work to save.

    Handing a lesson back takes a moment, but it needs the database.  If that is
    away just now the others must still get their turn.  The lesson then keeps its
    claim, and recovery finds it when the claim is stale.
    """

    stops = (
        asyncio.create_task(gathering_recording_media_worker.stop_worker()),
        asyncio.create_task(gathering_recording_artifact_worker.stop_worker()),
    )
    ended, unfinished = await asyncio.wait(stops, timeout=RECORDING_STOP_SECONDS)
    for stop in ended:
        if not stop.cancelled() and (failure := stop.exception()) is not None:
            logger.error("MVP_WORKER_RECORDING_STOP_FAILED", exc_info=failure)
    if unfinished:
        logger.error(
            "MVP_WORKER_RECORDING_STOP_UNFINISHED",
            extra={"recording_steps_still_stopping": len(unfinished)},
        )


async def _run_worker_forever() -> None:
    from ..db import pool

    _stop_in_order_on_sigterm()
    logger.info("MVP_WORKER_START")
    try:
        await asyncio.wait_for(
            pool.open(wait=True),
            timeout=MVP_WORKER_POOL_OPEN_TIMEOUT_SECONDS,
        )
    except TimeoutError as exc:
        raise RuntimeError(
            "MVP worker database pool open timed out after "
            f"{MVP_WORKER_POOL_OPEN_TIMEOUT_SECONDS:g}s"
        ) from exc
    try:
        # The supported production worker has its own process and pool. Apply
        # the same read-only admission before starting any downstream job.
        from .practice_report_retention import require_practice_terms_erasure_ready

        async with pool.connection() as conn:
            await require_practice_terms_erasure_ready(conn)

        await media_transcode_worker.start_worker()
        await course_drip_worker.start_worker()
        await education_membership_billing_worker.start_worker()
        await second_subscription_cancellation.start_worker()
        await course_achievement_worker.start_worker()
        await notifications_dispatcher_worker.start_worker()
        # MPI-F: the Conversions API sender lives with the other pollers.
        await meta_capi_worker.start_worker()
        await gathering_recording_worker.start_worker(
            enabled=settings.recording_provider_runtime_enabled,
            poll_interval_seconds=settings.recording_provider_worker_interval_seconds,
            batch_size=settings.recording_provider_worker_batch_size,
        )
        await gathering_recording_artifact_worker.start_worker(
            enabled=settings.recording_artifact_worker_enabled,
            poll_interval_seconds=settings.recording_artifact_worker_interval_seconds,
            batch_size=settings.recording_artifact_worker_batch_size,
        )
        await gathering_recording_media_worker.start_worker(
            enabled=settings.recording_media_worker_enabled,
            poll_interval_seconds=settings.recording_media_worker_interval_seconds,
            batch_size=settings.recording_media_worker_batch_size,
        )
        await classroom_overtime_closure_worker.start_worker(
            enabled=settings.classroom_overtime_closure_worker_enabled,
            poll_interval_seconds=(
                settings.classroom_overtime_closure_worker_interval_seconds
            ),
            batch_size=settings.classroom_overtime_closure_batch_size,
        )
        await live_lesson_closure_sweep_worker.start_worker(
            enabled=settings.live_lesson_closure_sweep_enabled,
            poll_interval_seconds=settings.live_lesson_closure_sweep_interval_seconds,
            batch_size=settings.live_lesson_closure_sweep_batch_size,
        )
        await live_lesson_email_worker.start_worker(
            enabled=settings.live_lesson_email_worker_enabled,
            poll_interval_seconds=settings.live_lesson_email_worker_interval_seconds,
            batch_size=settings.live_lesson_email_worker_batch_size,
        )
        await intro_offer_email_worker.start_worker(
            enabled=settings.intro_offer_email_worker_enabled,
            poll_interval_seconds=settings.intro_offer_email_worker_interval_seconds,
            batch_size=settings.intro_offer_email_worker_batch_size,
        )
        await credential_email_worker.start_worker(
            enabled=settings.credential_email_worker_enabled,
            poll_interval_seconds=settings.credential_email_worker_interval_seconds,
            batch_size=settings.credential_email_worker_batch_size,
        )
        await intro_lesson_email_worker.start_worker(
            enabled=settings.intro_lesson_email_worker_enabled,
            catch_up_enabled=settings.intro_lesson_email_catch_up_enabled,
            poll_interval_seconds=settings.intro_lesson_email_worker_interval_seconds,
            batch_size=settings.intro_lesson_email_worker_batch_size,
            catch_up_batch_size=settings.intro_lesson_email_catch_up_batch_size,
        )
        await intro_start_email_worker.start_worker(
            enabled=settings.intro_start_email_worker_enabled,
            catch_up_enabled=settings.intro_start_email_catch_up_enabled,
            poll_interval_seconds=settings.intro_start_email_worker_interval_seconds,
            batch_size=settings.intro_start_email_worker_batch_size,
            catch_up_batch_size=settings.intro_start_email_catch_up_batch_size,
        )
        await special_offer_package_description_repair_worker.start_worker(
            enabled=(
                settings.special_offer_package_description_repair_worker_enabled
            ),
            poll_interval_seconds=(
                settings.special_offer_package_description_repair_worker_interval_seconds
            ),
            batch_size=(
                settings.special_offer_package_description_repair_worker_batch_size
            ),
        )
        await teacher_offer_campaign_expiry_worker.start_worker(
            enabled=settings.teacher_offer_campaign_expiry_worker_enabled,
            poll_interval_seconds=(
                settings.teacher_offer_campaign_expiry_worker_interval_seconds
            ),
            batch_size=settings.teacher_offer_campaign_expiry_worker_batch_size,
        )
        await teacher_offer_campaign_generation_worker.start_worker(
            poll_interval_seconds=(
                settings.teacher_offer_campaign_generation_worker_interval_seconds
            )
        )
        # JIT materializes due occurrence notifications in bounded,
        # per-occurrence transactions. The notification dispatcher remains
        # the sole email executor.
        await teacher_offer_campaign_recurrence_worker.start_worker(
            poll_interval_seconds=(
                settings.teacher_offer_campaign_recurrence_worker_interval_seconds
            ),
            batch_size=settings.teacher_offer_campaign_recurrence_worker_batch_size,
        )
        await gathering_replay_creation_trigger_worker.start_worker(
            enabled=settings.gathering_replay_creation_trigger_enabled,
            poll_interval_seconds=(
                settings.gathering_replay_creation_trigger_interval_seconds
            ),
            batch_size=settings.gathering_replay_creation_trigger_batch_size,
        )
        await gathering_replay_auto_publication_sweep.start_worker(
            poll_interval_seconds=(
                settings.gathering_replay_creation_trigger_interval_seconds
            ),
            batch_size=settings.gathering_replay_creation_trigger_batch_size,
        )
        await gathering_replay_reconciliation_sweep.start_worker(
            enabled=settings.replay_media_reconciliation_sweep_enabled,
            poll_interval_seconds=(
                settings.gathering_replay_creation_trigger_interval_seconds
            ),
        )
        await teacher_student_import_audience_worker.start_worker(
            verification_mode=bool(settings.runtime_verify_no_write),
        )
        logger.info("MVP worker runtime started")
        while True:
            await asyncio.sleep(3600)
    finally:
        await _stop_recording_workers()
        await teacher_student_import_audience_worker.stop_worker()
        await gathering_replay_reconciliation_sweep.stop_worker()
        await gathering_replay_creation_trigger_worker.stop_worker()
        await gathering_replay_auto_publication_sweep.stop_worker()
        await teacher_offer_campaign_recurrence_worker.stop_worker()
        await teacher_offer_campaign_generation_worker.stop_worker()
        await teacher_offer_campaign_expiry_worker.stop_worker()
        await special_offer_package_description_repair_worker.stop_worker()
        await intro_start_email_worker.stop_worker()
        await intro_lesson_email_worker.stop_worker()
        await credential_email_worker.stop_worker()
        await intro_offer_email_worker.stop_worker()
        await live_lesson_email_worker.stop_worker()
        await live_lesson_closure_sweep_worker.stop_worker()
        await classroom_overtime_closure_worker.stop_worker()
        await gathering_recording_worker.stop_worker()
        await notifications_dispatcher_worker.stop_worker()
        await meta_capi_worker.stop_worker()
        await course_drip_worker.stop_worker()
        await second_subscription_cancellation.stop_worker()
        await education_membership_billing_worker.stop_worker()
        await course_achievement_worker.stop_worker()
        await media_transcode_worker.stop_worker()
        await pool.close()


if __name__ == "__main__":
    from ..logging_utils import setup_logging

    setup_logging()
    setup_sentry()
    try:
        asyncio.run(_run_worker_forever())
    except KeyboardInterrupt:
        logger.info("MVP worker runtime stopped")
    except asyncio.CancelledError:
        logger.info("MVP worker runtime stopped")
        # What a process that SIGTERM ended has always answered.  Success would
        # tell a restart policy that the worker had finished its work.
        raise SystemExit(128 + signal.SIGTERM) from None
