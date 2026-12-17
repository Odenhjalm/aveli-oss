from __future__ import annotations

import logging
import time

import psycopg
from psycopg import sql

logger = logging.getLogger(__name__)


# Measured in test_live_lesson_email before this module existed: 12 attempts at
# 0.25 s cleared an autovacuum worker in 12 runs out of 12.
_DROP_ATTEMPTS = 12
_DROP_RETRY_SECONDS = 0.25


_TERMINATE_OWN_CLIENT_BACKENDS = """
    SELECT count(*)::int
      FROM (
        SELECT pg_terminate_backend(pid)
          FROM pg_stat_activity
         WHERE datname = %s
           AND pid <> pg_backend_pid()
           AND backend_type = 'client backend'
           AND usename = current_user
      ) AS terminated
"""

_DESCRIBE_SKIPPED_BACKENDS = """
    SELECT backend_type,
           coalesce(usename, '(no role)') AS owner,
           count(*)::int AS attached
      FROM pg_stat_activity
     WHERE datname = %s
       AND pid <> pg_backend_pid()
       AND NOT (backend_type = 'client backend' AND usename = current_user)
     GROUP BY 1, 2
     ORDER BY 1, 2
"""


def _describe_skipped(admin_conn, db_name: str) -> str:
    rows = admin_conn.execute(_DESCRIBE_SKIPPED_BACKENDS, (db_name,)).fetchall()
    if not rows:
        return ""
    return ", ".join(
        f"{backend_type}/{owner}={attached}" for backend_type, owner, attached in rows
    )


def drop_scratch_database(admin_conninfo: str, db_name: str) -> None:
    """Terminate our own sessions on `db_name`, report the rest, then drop it.

    `admin_conninfo` must point at a database other than `db_name`; every call
    site uses `postgres`.
    """
    last_error: BaseException | None = None
    skipped = ""

    for attempt in range(_DROP_ATTEMPTS):
        try:
            with psycopg.connect(admin_conninfo, autocommit=True) as admin_conn:
                admin_conn.execute(
                    _TERMINATE_OWN_CLIENT_BACKENDS, (db_name,)
                ).fetchone()

                skipped = _describe_skipped(admin_conn, db_name)
                if skipped:
                    logger.warning(
                        "scratch database %s has backends this role may not "
                        "terminate; leaving them to the server: %s",
                        db_name,
                        skipped,
                    )

                admin_conn.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {}").format(
                        sql.Identifier(db_name)
                    )
                )
            return
        except (
            psycopg.errors.InsufficientPrivilege,
            psycopg.errors.ObjectInUse,
        ) as exc:
            # Someone we do not own is still attached. It is almost always an
            # autovacuum worker, and it leaves on its own.
            last_error = exc
            if attempt < _DROP_ATTEMPTS - 1:
                time.sleep(_DROP_RETRY_SECONDS)

    raise AssertionError(
        f"could not drop scratch database {db_name} after {_DROP_ATTEMPTS} "
        f"attempts over {_DROP_ATTEMPTS * _DROP_RETRY_SECONDS:.0f}s; "
        f"still attached: {skipped or '(nothing this role can see)'}; "
        f"last error: {last_error}"
    )
