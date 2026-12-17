"""Daily KU90 retention. No decryption key or seller identity is needed."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

STOCKHOLM = ZoneInfo("Europe/Stockholm")


def erase(db, ref, now):
    db.execute(
        "insert into ku90.erasure select id,%s,kind,'deleted' from ku90.record where id=%s on conflict do nothing",
        (now, ref),
    )
    db.execute("delete from ku90.record where id=%s", (ref,))


def sweep_records(db, now):
    if now.utcoffset() is None:
        raise ValueError("timezone required")
    today = now.astimezone(STOCKHOLM).date()
    with db.transaction():
        rows = db.execute(
            """select id from ku90.record r where delete_on<=%s and not exists
            (select from ku90.hold h where h.id=r.id and h.review_on >= %s) for update""",
            (today, today),
        ).fetchall()
        for (ref,) in rows:
            erase(db, ref, now)
        db.execute("delete from ku90.audit where at<=%s", (now - timedelta(days=90),))
        db.execute("delete from ku90.backup where at<=%s", (now - timedelta(days=30),))
        db.execute("delete from ku90.erasure where at<=%s", (now - timedelta(days=30),))
        return len(rows)


def run_daily(db, *, clock=lambda: datetime.now(timezone.utc), recovery=False):
    with db.transaction():
        db.execute("select pg_advisory_xact_lock(2371,-1)")
        now = clock()
        if now.utcoffset() is None:
            raise ValueError("timezone required")
        day = now.astimezone(STOCKHOLM).date()
        row = db.execute(
            "select local_day from ku90.last_sweep where singleton"
        ).fetchone()
        if row and row[0] > day:
            raise ValueError("refusing to move retention clock backwards")
        if row and row[0] == day and not recovery:
            return {"day": day.isoformat(), "outcome": "already_done"}
        n = sweep_records(db, now)
        db.execute(
            """insert into ku90.last_sweep values (true,%s,%s,%s)
            on conflict(singleton) do update set local_day=excluded.local_day,
            completed_at=excluded.completed_at, erased=excluded.erased""",
            (day, now, n),
        )
        return {"day": day.isoformat(), "outcome": "completed", "records_erased": n}


if __name__ == "__main__":
    import argparse
    import json
    import psycopg

    # Dedicated libpq service, not Aveli's ordinary application database.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--after-restore",
        action="store_true",
        help="Force retention before the restored service is opened.",
    )
    args = parser.parse_args()
    with psycopg.connect("service=ku90_retention", autocommit=True) as db:
        print(json.dumps(run_daily(db, recovery=args.after_restore)))
