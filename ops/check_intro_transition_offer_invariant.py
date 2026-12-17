#!/usr/bin/env python3
"""Check the intro transition offer invariant. Use an isolated test database."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV = REPO_ROOT / ".env"

CHECK_NAME = "intro-transition-offer-invariant"

# Count one static offer per qualifying course family.
ITO_INTRO_SOURCES = ("intro", "intro_enrollment")
ITO_PREMIUM_SOURCE = "purchase"
ITO_MINIMUM_INTRO_COURSES = 1
ITO_MINIMUM_PREMIUM_COURSES = 2


def resolve_dsn(explicit: str | None) -> str:
    if explicit:
        return explicit
    if os.environ.get("SUPABASE_DB_URL"):
        return os.environ["SUPABASE_DB_URL"]
    try:
        for line in DEFAULT_ENV.read_text(encoding="utf-8").splitlines():
            if line.startswith("SUPABASE_DB_URL="):
                value = line.split("=", 1)[1].strip()
                if value:
                    return value
    except OSError:
        pass
    print(
        f"{CHECK_NAME}: FAIL - missing DSN. Set SUPABASE_DB_URL or use --dsn",
        file=sys.stderr,
    )
    raise SystemExit(2)


def query_one(dsn: str, sql: str) -> list[str]:
    """Return one row as a list of fields. Abort on query failure."""
    proc = subprocess.run(
        [
            "psql",
            dsn,
            "-v",
            "ON_ERROR_STOP=1",
            "--no-align",
            "--tuples-only",
            "--field-separator=|",
            "-c",
            f"begin read only;\n{sql.strip().rstrip(';')};\ncommit;",
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        print(f"{CHECK_NAME}: FAIL - database query failed (psql status {proc.returncode})", file=sys.stderr)
        raise SystemExit(2)
    rows = [
        line.split("|")
        for line in proc.stdout.strip().splitlines()
        if line.strip() and line.strip() not in ("BEGIN", "COMMIT", "ROLLBACK")
    ]
    if not rows:
        print(f"{CHECK_NAME}: FAIL - query returned no rows", file=sys.stderr)
        raise SystemExit(2)
    return rows[0]


# Derive each offer’s family from its courses. The offer itself has no family field.
_ITO_INTRO_SOURCES_SQL = ", ".join(f"'{source}'" for source in ITO_INTRO_SOURCES)
_OFFERS_SQL = f"""
with kvalificerade as (
  select c.course_group_id as familj
    from app.courses as c
   where c.course_group_id is not null
     and c.visibility::text = 'public'
     and c.content_ready
   group by c.course_group_id
  having count(*) filter (
           where c.required_enrollment_source::text in ({_ITO_INTRO_SOURCES_SQL})
         ) >= {ITO_MINIMUM_INTRO_COURSES}
     and count(*) filter (
           where c.required_enrollment_source::text = '{ITO_PREMIUM_SOURCE}'
         ) >= {ITO_MINIMUM_PREMIUM_COURSES}
),
statiska as (
  select o.id,
         r.checkout_ready,
         (select array_agg(distinct c.course_group_id)
            from app.special_offer_courses as soc
            join app.courses as c on c.id = soc.course_id
           where soc.special_offer_id = o.id) as familjer
    from app.special_offers as o
    join app.special_offer_prepare_readiness_surface as r
      on r.special_offer_id = o.id
   where o.offer_class = 'intro_transition'
     and o.lifecycle_status = 'active'
)
select count(*)::text,
       count(*) filter (where not coalesce(checkout_ready, false))::text,
       count(*) filter (
         where familjer is null or array_length(familjer, 1) <> 1
       )::text,
       count(distinct familjer[1])::text,
       (select count(*) from kvalificerade)::text,
       (select count(*)
          from kvalificerade as k
         where not exists (
                 select 1
                   from statiska as s
                  where array_length(s.familjer, 1) = 1
                    and s.familjer[1] = k.familj
               ))::text,
       count(*) filter (
         where array_length(familjer, 1) = 1
           and not exists (
                 select 1 from kvalificerade as k where k.familj = familjer[1]
               )
       )::text
  from statiska
"""

# Check that a family has an active seller binding and that the binding points to the right offer.
_BINDINGS_SQL = """
select count(*)::text,
       count(*) filter (where o.offer_class <> 'intro_transition')::text,
       count(*) filter (where o.lifecycle_status <> 'active')::text,
       count(*) filter (where not coalesce(r.checkout_ready, false))::text
  from app.premium_offer_family_bindings as pofb
  join app.special_offers as o
    on o.id = pofb.special_offer_id
  left join app.special_offer_prepare_readiness_surface as r
    on r.special_offer_id = o.id
 where pofb.binding_state = 'active'::app.premium_offer_family_binding_state
"""


def run_checks(dsn: str) -> list[dict]:
    (
        static_count,
        not_sellable,
        wrong_family_count,
        distinct_families,
        qualifying_count,
        qualifying_without_static,
        static_outside_qualifying,
    ) = (int(value) for value in query_one(dsn, _OFFERS_SQL))
    (
        binding_count,
        points_at_non_static,
        points_at_inactive,
        points_at_unsellable,
    ) = (int(value) for value in query_one(dsn, _BINDINGS_SQL))

    checks: list[dict] = []

    # Check cardinality, uniqueness and membership separately. A duplicate offer can mask a missing one.
    ok_one = (
        static_count == qualifying_count
        and wrong_family_count == 0
        and distinct_families == static_count
        and qualifying_without_static == 0
        and static_outside_qualifying == 0
    )
    detail_one = (
        f"{static_count} active offers, {distinct_families} distinct families, "
        f"{qualifying_count} qualifying families"
    )
    if wrong_family_count:
        detail_one += f", {wrong_family_count} do not map to exactly one family"
    if qualifying_without_static:
        detail_one += f", {qualifying_without_static} qualifying families lack a static offer"
    if static_outside_qualifying:
        detail_one += (
            f", {static_outside_qualifying} offers belong to ineligible families"
        )
    checks.append(
        {
            "id": "ett_per_kvalificerad_familj",
            "question": f"Does each of the {qualifying_count} qualifying "
            "families have exactly one active intro_transition offer?",
            "ok": ok_one,
            "detail": detail_one,
            "expected": (
                f"{qualifying_count} offers, "
                f"{qualifying_count} distinct families, all eligible"
            ),
        }
    )

    # The display and purchase paths both require checkout readiness.
    checks.append(
        {
            "id": "alla_saljbara",
            "question": "Are all active intro_transition offers checkout_ready?",
            "ok": not_sellable == 0,
            "detail": (
                "all offers can be purchased"
                if not_sellable == 0
                else f"{not_sellable} of {static_count} cannot be purchased"
            ),
            "expected": "0 offers unavailable for purchase",
        }
    )

    # Compare active bindings with the number of families to detect missing bindings.
    checks.append(
        {
            "id": "en_bindning_per_familj",
            "question": "Does every family have exactly one active binding?",
            "ok": binding_count == distinct_families and binding_count > 0,
            "detail": f"{binding_count} active bindings for {distinct_families} families",
            "expected": "one binding per family",
        }
    )

    # A fallback must reference the family’s static offer, even when a teacher has their own offer.
    misdirected = points_at_non_static + points_at_inactive + points_at_unsellable
    detail_four = "all bindings reference active static offers available for purchase"
    if misdirected:
        parts = []
        if points_at_non_static:
            parts.append(f"{points_at_non_static} reference a non-static offer")
        if points_at_inactive:
            parts.append(f"{points_at_inactive} reference an inactive offer")
        if points_at_unsellable:
            parts.append(f"{points_at_unsellable} reference an offer unavailable for purchase")
        detail_four = ", ".join(parts)
    checks.append(
        {
            "id": "bindningen_pekar_pa_statiskt",
            "question": "Does each active binding reference an active "
            "intro_transition offer available for purchase?",
            "ok": misdirected == 0,
            "detail": detail_four,
            "expected": "0 incorrect bindings",
        }
    )

    return checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Check for one static offer per qualifying "
            "family. Read only."
        ),
    )
    parser.add_argument("--dsn", help="Database URL. Defaults to SUPABASE_DB_URL or its value in .env.")
    parser.add_argument("--json", action="store_true", help="Print a JSON report.")
    args = parser.parse_args(argv)

    dsn = resolve_dsn(args.dsn)
    checks = run_checks(dsn)
    failed = [check for check in checks if not check["ok"]]

    if args.json:
        print(
            json.dumps(
                {
                    "check": CHECK_NAME,
                    "ok": not failed,
                    "checks": checks,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        for check in checks:
            mark = "ok  " if check["ok"] else "FAIL"
            print(f"{mark}  {check['question']}")
            print(f"      {check['detail']}")
        print()
        if failed:
            print(
                f"{CHECK_NAME}: FAIL - {len(failed)} of {len(checks)} checks "
                "failed",
                file=sys.stderr,
            )
            for check in failed:
                print(
                    f"  {check['id']}: {check['detail']} "
                    f"(expected: {check['expected']})",
                    file=sys.stderr,
                )
        else:
            print(f"{CHECK_NAME}: OK - {len(checks)} checks passed")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
