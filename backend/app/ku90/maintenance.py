"""Offline issue/revoke by the private register custodian; never an HTTP endpoint."""

from uuid import UUID


def mandate(
    conn,
    actor: UUID,
    period: int,
    duty: str,
    evidence: UUID,
    *,
    subject=None,
    revoke=False,
):
    if duty not in {"seller", "reporter", "finance"} or (duty == "seller") != (
        subject is not None
    ):
        raise ValueError("invalid mandate scope")
    owner = subject or actor
    with conn.transaction():
        if revoke:
            conn.execute(
                "delete from ku90.mandate where actor=%s and period=%s and duty=%s and subject=%s",
                (actor, period, duty, owner),
            )
        else:
            conn.execute(
                "insert into ku90.mandate values (%s,%s,%s,%s,%s)",
                (actor, period, duty, owner, evidence),
            )
        conn.execute(
            "insert into ku90.audit values (%s,%s,%s,%s,now())",
            (
                actor,
                period,
                evidence,
                "mandate_revoked" if revoke else "mandate_issued",
            ),
        )
