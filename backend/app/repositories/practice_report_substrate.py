"""Transaction boundary for the private report substrate; no HTTP/auth shortcut.

The caller must already have established canonical AppEntry/teacher posture.
A route must not expose the internal receipt reference or use this module as
permission to activate a template. SQL rechecks current subject/scope facts.
"""
from __future__ import annotations

from psycopg.pq import TransactionStatus


def read_report_after_commit(connection, *, actor_id, report_id, revision_id, case_id=None):
    """Return private data only after the outer transaction actually commits.

    An existing transaction is rejected: a successful savepoint is not evidence
    that its outer transaction (including deferred read-evidence checks) commits.
    """
    if connection.info.transaction_status != TransactionStatus.IDLE:
        raise RuntimeError("report_read_requires_outermost_transaction")
    projection = None
    with connection.transaction():
        projection = connection.execute(
            "select app.dpp_read_report_projection(%s,%s,%s,%s)",
            (actor_id, report_id, revision_id, case_id),
        ).fetchone()[0]
    # Do not put this return in the transaction block or stream rows out of it.
    return projection
