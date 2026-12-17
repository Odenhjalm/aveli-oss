from __future__ import annotations

import os
import queue
import runpy
import sys
import threading
from pathlib import Path
from typing import Callable, TypeVar, cast

from backend.bootstrap.baseline_v2 import BaselineV2Error, verify_v2_runtime
from backend.bootstrap.load_env import load_env
from backend.scripts.bootstrap_gate import ensure_runtime_execution_ready


ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT_DIR / "backend"
WORKER_RUNTIME_VERIFY_CONNECT_TIMEOUT_SECONDS = 10
WORKER_RUNTIME_VERIFY_STATEMENT_TIMEOUT_MS = 15_000
WORKER_RUNTIME_VERIFY_LOCK_TIMEOUT_MS = 15_000
WORKER_RUNTIME_VERIFY_IDLE_TRANSACTION_TIMEOUT_MS = 120_000
WORKER_RUNTIME_VERIFY_WALL_TIMEOUT_SECONDS = 90

_T = TypeVar("_T")


class WorkerBootstrapTimeout(RuntimeError):
    def __init__(self, operation: str, timeout_seconds: float) -> None:
        self.operation = operation
        self.timeout_seconds = timeout_seconds
        super().__init__(f"{operation} timed out after {timeout_seconds:g}s")


def _prepare_app_imports() -> None:
    for candidate in (str(ROOT_DIR), str(BACKEND_DIR)):
        if candidate not in sys.path:
            sys.path.insert(0, candidate)


def _log_bootstrap_event(event: str, **fields: object) -> None:
    suffix = "".join(f" {key}={value}" for key, value in fields.items())
    print(f"{event}{suffix}", flush=True)


def _postgres_timeout_options() -> str:
    return " ".join(
        [
            f"-c statement_timeout={WORKER_RUNTIME_VERIFY_STATEMENT_TIMEOUT_MS}",
            f"-c lock_timeout={WORKER_RUNTIME_VERIFY_LOCK_TIMEOUT_MS}",
            "-c idle_in_transaction_session_timeout="
            f"{WORKER_RUNTIME_VERIFY_IDLE_TRANSACTION_TIMEOUT_MS}",
        ]
    )


def _run_with_timeout(
    operation: str,
    timeout_seconds: float,
    callback: Callable[[], _T],
) -> _T:
    if timeout_seconds <= 0:
        raise WorkerBootstrapTimeout(operation, timeout_seconds)

    results: queue.Queue[tuple[str, object]] = queue.Queue(maxsize=1)

    def _target() -> None:
        try:
            results.put(("result", callback()))
        except BaseException as exc:
            results.put(("error", exc))

    thread = threading.Thread(
        target=_target,
        name=f"aveli-worker-bootstrap-{operation}",
        daemon=True,
    )
    thread.start()
    thread.join(timeout_seconds)
    if thread.is_alive():
        raise WorkerBootstrapTimeout(operation, timeout_seconds)

    try:
        result_type, payload = results.get_nowait()
    except queue.Empty as exc:
        raise RuntimeError(f"{operation} ended without returning a result") from exc

    if result_type == "error":
        if isinstance(payload, BaseException):
            raise payload
        raise RuntimeError(f"{operation} failed without an exception payload")

    return cast(_T, payload)


def _verify_runtime_with_worker_timeouts() -> dict[str, object]:
    return verify_v2_runtime(
        connect_timeout=WORKER_RUNTIME_VERIFY_CONNECT_TIMEOUT_SECONDS,
        connect_options=_postgres_timeout_options(),
    )


def main() -> None:
    _log_bootstrap_event("WORKER_BOOTSTRAP_START")
    load_env()
    _prepare_app_imports()

    print("[AVELI] Bootstrapping worker...", flush=True)

    ensure_runtime_execution_ready()
    _log_bootstrap_event("WORKER_BOOTSTRAP_GATE_OK")
    try:
        _log_bootstrap_event(
            "WORKER_RUNTIME_VERIFY_START",
            timeout_seconds=WORKER_RUNTIME_VERIFY_WALL_TIMEOUT_SECONDS,
        )
        baseline_status = _run_with_timeout(
            "worker_runtime_verify",
            WORKER_RUNTIME_VERIFY_WALL_TIMEOUT_SECONDS,
            _verify_runtime_with_worker_timeouts,
        )
    except BaselineV2Error as exc:
        raise SystemExit(f"[AVELI BASELINE] {exc}") from exc
    except WorkerBootstrapTimeout as exc:
        _log_bootstrap_event(
            "WORKER_RUNTIME_VERIFY_TIMEOUT",
            operation=exc.operation,
            timeout_seconds=exc.timeout_seconds,
        )
        raise SystemExit(f"[AVELI WORKER] {exc}") from exc

    _log_bootstrap_event(
        "WORKER_RUNTIME_VERIFY_OK",
        schema_hash=baseline_status["schema_hash"],
    )

    print(
        "[AVELI BASELINE] "
        f"BASELINE_MODE={baseline_status['mode']} "
        f"BASELINE_PROFILE={baseline_status['profile']} "
        f"BASELINE_STATE={baseline_status['state']} "
        f"SCHEMA_HASH={baseline_status['schema_hash']}",
        flush=True,
    )

    os.environ.setdefault("RUN_MEDIA_WORKER", "true")
    os.environ.setdefault("RUN_COURSE_DRIP_WORKER", "true")
    os.environ.setdefault("RUN_PROVIDER_EVIDENCE_INTERPRETER_WORKER", "false")
    os.environ.setdefault("RUN_CLASSROOM_OVERTIME_CLOSURE_WORKER", "true")
    _log_bootstrap_event("MVP_WORKER_START")
    runpy.run_module("app.services.mvp_worker", run_name="__main__")


if __name__ == "__main__":
    main()
