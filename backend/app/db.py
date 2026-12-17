import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass
import sys
from typing import Any, AsyncIterator
from uuid import UUID

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .config import settings

TEST_SESSION_HEADER = "X-Test-Session-ID"
RUNTIME_DB_STATEMENT_TIMEOUT_MS = 15_000
RUNTIME_DB_LOCK_TIMEOUT_MS = 15_000
RUNTIME_DB_IDLE_IN_TRANSACTION_SESSION_TIMEOUT_MS = 15_000
_RUNTIME_DB_SESSION_OPTIONS = " ".join(
    (
        f"-c statement_timeout={RUNTIME_DB_STATEMENT_TIMEOUT_MS}",
        f"-c lock_timeout={RUNTIME_DB_LOCK_TIMEOUT_MS}",
        "-c "
        "idle_in_transaction_session_timeout="
        f"{RUNTIME_DB_IDLE_IN_TRANSACTION_SESSION_TIMEOUT_MS}",
    )
)

_test_session_id: ContextVar[str | None] = ContextVar(
    "aveli_test_session_id",
    default=None,
)


def configure_windows_asyncio_policy() -> None:
    """Use a psycopg-compatible loop policy for local Windows runtimes."""

    if sys.platform != "win32":
        return

    selector_policy_type = getattr(asyncio, "WindowsSelectorEventLoopPolicy", None)
    if selector_policy_type is None:
        return

    current_policy = asyncio.get_event_loop_policy()
    if isinstance(current_policy, selector_policy_type):
        return

    asyncio.set_event_loop_policy(selector_policy_type())


configure_windows_asyncio_policy()


def _normalize_test_session_id(value: str | UUID | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, UUID):
        return str(value)
    normalized = str(value).strip()
    if not normalized:
        return None
    try:
        return str(UUID(normalized))
    except ValueError:
        return None


def get_test_session_id() -> str | None:
    return _test_session_id.get()


def set_test_session_id(value: str | UUID | None) -> Token[str | None]:
    return _test_session_id.set(_normalize_test_session_id(value))


def reset_test_session_id(token: Token[str | None]) -> None:
    _test_session_id.reset(token)


@contextmanager
def use_test_session(value: str | UUID | None):
    token = set_test_session_id(value)
    try:
        yield get_test_session_id()
    finally:
        reset_test_session_id(token)


async def _apply_test_session_setting(conn) -> None:
    if not settings.enable_test_session_headers:
        return

    session_id = get_test_session_id() or ""
    await conn.execute(
        "SELECT set_config('app.test_session_id', %s, false)",
        (session_id,),
    )
    await conn.commit()


@dataclass
class _HomeReadScope:
    pool: object
    owner: asyncio.Task
    active: bool = True

    def applies_to(self, pool: object) -> bool:
        return self.active and self.pool is pool and self.owner is asyncio.current_task()


_home_read_scope: ContextVar[_HomeReadScope | None] = ContextVar(
    "aveli_home_read_scope", default=None
)


@dataclass
class _HomeReadPhase:
    scope: _HomeReadScope
    stack: AsyncExitStack
    test_session_id: str | None
    connection: Any = None
    active: bool = True

    def applies_to(self, pool: object) -> bool:
        return (
            self.active
            and self.scope is _home_read_scope.get()
            and self.scope.applies_to(pool)
        )


_home_read_phase: ContextVar[_HomeReadPhase | None] = ContextVar(
    "aveli_home_read_phase", default=None
)


class ContextAwareAsyncConnectionPool(AsyncConnectionPool):
    @contextmanager
    def home_read_scope(self):
        """Autocommit only for the audited Home service's own task and lifetime.

        Auth runs before this scope. Children must explicitly enter their own
        scope; copied contexts cannot keep an expired request's policy alive.
        This does not hold a connection or promise a request-wide snapshot.
        """
        owner = asyncio.current_task()
        if owner is None:
            raise RuntimeError("Home reads require an owning asyncio task")
        scope = _HomeReadScope(pool=self, owner=owner)
        token = _home_read_scope.set(scope)
        try:
            yield
        finally:
            scope.active = False
            _home_read_scope.reset(token)

    @asynccontextmanager
    async def home_read_phase(self):
        """Lazily share one checkout across the sequential Continue read tree.

        Repositories keep their usual connection contexts. Only the owning
        task inside this live Home phase borrows the held connection, still in
        autocommit: this is not a multi-statement transaction or snapshot.
        Empty/mocked phases do not acquire a connection.
        """
        scope = _home_read_scope.get()
        if scope is None or not scope.applies_to(self):
            raise RuntimeError("A Home read phase requires its owning Home scope")
        existing = _home_read_phase.get()
        if existing is not None and existing.applies_to(self):
            if existing.test_session_id != get_test_session_id():
                raise RuntimeError("A Home read phase cannot change test session")
            yield
            return

        async with AsyncExitStack() as stack:
            phase = _HomeReadPhase(
                scope=scope, stack=stack, test_session_id=get_test_session_id()
            )
            token = _home_read_phase.set(phase)
            try:
                yield
            finally:
                phase.active = False
                phase.connection = None
                _home_read_phase.reset(token)

    @asynccontextmanager
    async def connection(self, *args, **kwargs):  # type: ignore[override]
        phase = _home_read_phase.get()
        if phase is not None and phase.applies_to(self):
            if phase.test_session_id != get_test_session_id():
                raise RuntimeError("A Home read phase cannot change test session")
            if phase.connection is None:
                phase.connection = await phase.stack.enter_async_context(
                    self._fresh_connection(*args, **kwargs)
                )
            yield phase.connection
            return
        async with self._fresh_connection(*args, **kwargs) as conn:
            yield conn

    @asynccontextmanager
    async def _fresh_connection(self, *args, **kwargs):
        async with super().connection(*args, **kwargs) as conn:
            await _apply_test_session_setting(conn)
            scope = _home_read_scope.get()
            if scope is None or not scope.applies_to(self):
                yield conn
                return

            original_autocommit = conn.autocommit
            body_failed = False
            try:
                await conn.set_autocommit(True)
                yield conn
            except BaseException:
                body_failed = True
                raise
            finally:
                try:
                    # The pool resets open transactions, but does not reset
                    # autocommit. Finish this before its outer context returns
                    # the connection to any waiting request. Unexpected open
                    # transactions also fail this setter and are discarded.
                    await conn.set_autocommit(original_autocommit)
                except BaseException:
                    # close() finishes the psycopg connection here, never in a
                    # background task racing with pool reuse. This also covers
                    # a second cancellation interrupting restoration.
                    await conn.close()
                    if not body_failed:
                        raise


_database_url = settings.database_url
if _database_url is None:  # pragma: no cover - rejected by runtime configuration
    raise RuntimeError("DATABASE_URL is required")


pool = ContextAwareAsyncConnectionPool(
    conninfo=_database_url.unicode_string(),
    kwargs={
        "prepare_threshold": None,
        # Request-time guardrails prevent abandoned read transactions from
        # surviving beyond the frontend receive timeout. Narrow service-level
        # timeouts can still be lower for specific high-risk paths.
        "options": _RUNTIME_DB_SESSION_OPTIONS,
    },
    min_size=1,
    max_size=settings.database_pool_max_size,
    check=ContextAwareAsyncConnectionPool.check_connection,
    open=False,
)


@asynccontextmanager
async def get_conn() -> AsyncIterator:
    async with pool.connection() as conn:  # type: ignore
        async with conn.cursor(row_factory=dict_row) as cur:  # type: ignore[attr-defined]
            yield cur
