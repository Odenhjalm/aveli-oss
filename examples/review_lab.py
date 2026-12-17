"""Exercise selected public service functions with in-memory dependencies.

Run with Python 3.11 or later. This does not start the application. The loader
reads specific definitions from checked-out source files so there is no need
for application settings, credentials or provider SDKs. It executes code from
this checkout. Only use a trusted checkout.
"""

import ast, hashlib, asyncio, sys, json, types, contextlib, copy
from datetime import datetime, timezone, timedelta
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ns = types.SimpleNamespace


def sha(data):
    return hashlib.sha256(data).hexdigest()


files = {}


def extract(f, names, extra=None):
    """Load just the named, undecorated functions and their constant dependencies."""
    p = "backend/app/services/" + f + ".py"
    d = (ROOT / p).read_bytes()
    nodes = []
    found = []
    for obj in ast.parse(d).body:
        name = getattr(obj, "name", "")
        if isinstance(obj, ast.Assign) and isinstance(obj.targets[0], ast.Name):
            name = obj.targets[0].id
        if name in names.split():
            if getattr(obj, "decorator_list", []):
                raise RuntimeError("Unexpected decorator")
            nodes.append(obj)
            found.append(name)
    if set(found) != set(names.split()):
        raise RuntimeError(f"{p} no longer matches the review exercise")
    files[p] = dict(
        digest=sha(d),
        segments={n: [x.lineno, x.end_lineno] for x, n in zip(nodes, found)},
    )

    def fake_import(name, *args, **kwargs):
        if name == "repositories":
            return ns(marketing_attribution=ns(record_receipt=record))
        raise RuntimeError("blocked")

    gl = {
        "__builtins__": dict(vars(__import__("builtins")), __import__=fake_import),
        "__name__": "isolated",
        "datetime": datetime,
        "timezone": timezone,
        "timedelta": timedelta,
        "Mapping": Mapping,
        "hashlib": hashlib,
    }
    gl.update(extra or {})
    import __future__

    exec(
        compile(
            ast.Module(body=nodes, type_ignores=[]),
            p,
            "exec",
            flags=__future__.annotations.compiler_flag,
        ),
        gl,
    )
    return gl


def forbid(ev, args):
    if ev.startswith(
        ("socket.connect", "socket.getaddrinfo", "subprocess.Popen", "socket.bind")
    ):
        raise RuntimeError("external I/O blocked")


async def record(**kwargs):
    env["receipts"] += 1


class TransportError(Exception):
    pass


class Transport:
    def __init__(self, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def post(self, *a, **kw):
        env["posts"] += 1
        if env["type"] == "timeout":
            raise TransportError()

        def parse():
            if env["type"] == "invalid":
                raise ValueError()
            return env["body"]

        return ns(status_code=env["code"], json=parse)


class Orders:
    async def get_order(self, *a, **kw):
        return copy.deepcopy(env["order"])

    async def merge_order_metadata(self, key, patch, **kw):
        env["order"]["metadata"].update(patch)

    async def merge_order_metadata_if_status(self, key, patch, allowed_statuses, **kw):
        if meta["_entry_of"](env["order"])["status"] not in allowed_statuses:
            return None
        await self.merge_order_metadata(key, patch)
        return env["order"]


async def ledger(*args):
    return env["consent"]


log = ns(warning=lambda *a, **kw: None, info=lambda *a, **kw: None)
env = {}
# Event construction, consent, persistence and HTTP are simulated.
meta = extract(
    "meta_capi_service",
    "METADATA_KEY STATUS_SENT STATUS_PENDING STATUS_SENDING STATUS_EXPIRED STATUS_GIVEN_UP STATUS_FAILED STATUS_REVOKED LEDGER_OPEN LEDGER_DECLINED LEDGER_UNREADABLE MAX_SEND_ATTEMPTS MIN_CONSENT_VERSION_FOR_IDENTITY MAX_EVENT_AGE_SECONDS STALE_CLAIM_SECONDS RETRYABLE_STATUSES EVENT_PURCHASE EVENT_COMPLETE_REGISTRATION SOURCE_PATH_PURCHASE SOURCE_PATH_REGISTRATION MetaCapiError _parse_datetime event_is_too_old _minimised _entry_of _write_status purchase_custom_data send_events report_purchase_for_order report_complete_registration",
    dict(
        enabled=lambda: True,
        settings=ns(
            meta_pixel_id="synthetic",
            meta_capi_access_token=None,
            meta_capi_test_event_code=None,
            meta_capi_timeout_seconds=1,
            meta_capi_graph_version=None,
        ),
        httpx=ns(AsyncClient=Transport, Timeout=lambda t: 0, HTTPError=TransportError),
        GRAPH_HOST="",
        _transport_override=None,
        build_event=lambda **kw: dict(event_id=kw["event_id"], user_data={}),
        signal_from_metadata=lambda e: ns(consent_version=0),
        ledger_state=ledger,
        orders_repo=Orders(),
        _FBC_RE=None,
        _clean_cookie=lambda *a: None,
        logger=log,
    ),
)
live = extract(
    "classroom_recording_control_service",
    "_ACTIVE_LIVE_STATUSES RecordingControlError RecordingControlForbiddenError RecordingControlConflictError RecordingControlNotFoundError _text _single_runtime_session _validate_context",
)
campaign = extract(
    "teacher_offer_campaign_generation_worker", "_content_matches_snapshot"
)


class SqlFail(Exception):
    pass


class Query:
    def __init__(self, x):
        self.x = x

    def fetchone(self):
        return self.x


class Store:
    """Scripted persistence double. This does not test SQL transactions or locks."""

    def __init__(self, allow, state="active", inject=False):
        self.allow = allow
        self.state = state
        self.inject = inject
        self.booked = False
        self.owed = False
        self.reason = ""
        self.booking_writes = 0
        self.refund_writes = 0

    def transaction(self):
        return contextlib.nullcontext()

    def execute(self, sql, params=()):
        t = " ".join(sql.strip().split()).lower()
        if t.startswith("select app.dpp_lock_paid"):
            return Query(None)
        if t.startswith("select s.*"):
            return Query(
                dict(
                    reservation_state=self.state,
                    charge_ref="synthetic",
                    evidence_ref="synthetic",
                    gross_ore=25000,
                    slot_id=2,
                    start_at=20,
                    expires_at=10,
                )
            )
        if t.startswith("select clock_timestamp"):
            return Query(dict(instant=5))
        if t.startswith("select id from app.dpp_paid_booking"):
            return Query(dict(id=9) if self.booked else None)
        if t.startswith("select 1 from app.dpp_unbooked_refund_requests"):
            return Query(1 if self.owed else None)
        if t.startswith("select app.dpp_paid_reservation_convertible"):
            return Query(dict(allowed=self.allow))
        if t.startswith("insert into app.dpp_paid_booking"):
            if self.inject:
                raise SqlFail()
            self.booked = True
            self.booking_writes += 1
        elif t.startswith("insert into app.dpp_unbooked_refund_requests"):
            self.owed = True
            self.refund_writes += 1
            self.reason = params[4]
        elif t.startswith("update app.dpp_reservations"):
            pass
        else:
            raise ValueError("unknown query")
        return Query(None)


book = extract(
    "session_stripe_receipts",
    "Retry _unbooked_basis _owe_unbooked_refund fulfill",
    dict(
        require=lambda a: a or (_ for _ in ()).throw(ValueError("bad basis")),
        reference=lambda *a: 9,
        psycopg=ns(Error=SqlFail),
    ),
)

out = []


def save(group, case, obs, exp):
    if obs != exp:
        raise AssertionError(f"{group}/{case} expected {exp!r}, observed {obs!r}")
    out.append(dict(group=group, case=case, observed=obs))


async def run():
    """Check the recorded outcomes, including the anomalous zero-receipt case."""
    for name, code, body, consent, expected in [
        (
            "one",
            200,
            {"events_received": 1},
            "OPEN",
            ["sent", "already_sent", 1, "sent", 1],
        ),
        (
            "zero",
            200,
            {"events_received": 0},
            "OPEN",
            ["sent", "already_sent", 1, "sent", 0],
        ),
        ("missing", 200, {}, "OPEN", ["sent", "already_sent", 1, "sent", 0]),
        ("invalid", 200, {}, "OPEN", ["sent", "already_sent", 1, "sent", 0]),
        (
            "string",
            200,
            {"events_received": "1"},
            "OPEN",
            ["sent", "already_sent", 1, "sent", 0],
        ),
        ("timeout", 200, {}, "OPEN", ["failed", "failed", 2, "failed", 0]),
        ("server_error", 503, {}, "OPEN", ["failed", "failed", 2, "failed", 0]),
        ("declined", 200, {}, "DECLINED", ["revoked", "revoked", 0, None, 0]),
        (
            "ledger_gap",
            200,
            {},
            "UNREADABLE",
            ["ledger_unreadable", "ledger_unreadable", 0, None, 0],
        ),
    ]:
        env.update(
            type=name,
            code=code,
            body=body,
            consent=meta["LEDGER_" + consent],
            posts=0,
            receipts=0,
            order={
                "user_id": "synthetic",
                "metadata": {meta["METADATA_KEY"]: {"status": meta["STATUS_PENDING"]}},
            },
        )
        p = [
            await meta["report_purchase_for_order"](
                "order", amount_cents=25000, currency="SEK", event_time=None
            )
            for _ in range(2)
        ]
        calls = env["posts"]
        reg = (
            await meta["report_complete_registration"](
                event_id="synthetic", signal=None
            )
            if consent == "OPEN"
            else None
        )
        save("meta", name, p + [calls, reg, env["receipts"]], expected)
    for name, who, state, count, expected in [
        ("owner", "teacher-A", "open", 1, "live"),
        ("other", "teacher-B", "open", 1, "forbidden"),
        ("cancelled", "teacher-A", "cancelled", 1, "conflict"),
        ("ambiguous", "teacher-A", "open", 2, "conflict"),
    ]:

        async def sched(**kw):
            return dict(course_group_id="group", schedule_status=state)

        async def family(*a):
            return dict(teacher_id="teacher-A")

        async def evidence(**kw):
            return [dict(lifecycle_status="live")] * count

        live.update(
            classrooms_repo=ns(
                get_schedule_by_id_for_update=sched,
                list_session_evidence_for_schedule_for_update=evidence,
            ),
            courses_repo=ns(get_course_family=family),
        )
        try:
            v = (
                "live"
                if await live["_validate_context"](
                    classroom_id="r",
                    gathering_id="class",
                    teacher_id=who,
                    conn=None,
                    for_update=True,
                )
                else "offline"
            )
        except live["RecordingControlForbiddenError"]:
            v = "forbidden"
        except live["RecordingControlConflictError"]:
            v = "conflict"
        save("recording", name, v, expected)
    for name, allow, state, inj, exp in [
        (
            "available",
            True,
            "active",
            False,
            ["payment_booked", "payment_already_booked", True, False, ""],
        ),
        (
            "released",
            False,
            "released",
            False,
            [
                "unbooked_refund_requested",
                "unbooked_refund_requested",
                False,
                True,
                "released",
            ],
        ),
        (
            "transient",
            True,
            "active",
            True,
            ["retry", "payment_booked", True, False, ""],
        ),
    ]:
        db = Store(allow, state, inj)
        p = []
        for j in range(2):
            try:
                p.append(book["fulfill"](db, dict(reservation_id=1)))
            except book["Retry"]:
                p.append("retry")
            db.inject = False
        if (db.booking_writes, db.refund_writes) != (int(exp[2]), int(exp[3])):
            raise AssertionError("Repeated write for " + name)
        save("booking", name, p + [db.booked, db.owed, db.reason], exp)
    snap = dict(
        content_revision=1,
        content_hash="old",
        provenance="generated",
        current_generation_item_id="item",
        protection_class="confirmed_generated",
        replace_generation_item_id="item",
    )
    for name, change, delta, want in [
        ("confirmed", {}, {}, True),
        ("revision", dict(content_revision=2), {}, False),
        ("author", dict(provenance="manual"), {}, False),
        ("content", dict(content_hash="new"), {}, False),
        ("replacement", {}, dict(replace_generation_item_id="other"), False),
    ]:
        save(
            "campaign",
            name,
            campaign["_content_matches_snapshot"](
                dict(snap, **change), dict(snap, **delta)
            ),
            want,
        )


def main():
    sys.addaudithook(forbid)
    asyncio.run(run())
    if len(out) != 21:
        raise AssertionError("The case set is incomplete")
    if sys.argv[1:] == ["--json"]:
        print(json.dumps(dict(files=files, cases=out), indent=2, sort_keys=True))
    elif sys.argv[1:] == ["--check"]:
        expected = json.loads(
            (ROOT / "examples" / "observations.json").read_text(encoding="utf-8")
        )
        if expected != dict(files=files, cases=out):
            raise SystemExit(
                "Source or recorded results differ. Review changes before recording new observations."
            )
        print("All 21 observations and four source digests match.")
    elif sys.argv[1:]:
        raise SystemExit("Usage: python3 -IB examples/review_lab.py [--json | --check]")
    else:
        for group in ("booking", "meta", "recording", "campaign"):
            print(group.upper())
            for case in out:
                if case["group"] == group:
                    print("  ", case["case"].ljust(13), json.dumps(case["observed"]))
        print("21 observations matched using simulated dependencies.")


if __name__ == "__main__":
    main()
