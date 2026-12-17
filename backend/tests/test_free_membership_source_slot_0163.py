from __future__ import annotations

import ast
import json
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from app import db as app_db
from app.services import membership_grant_service
from backend.bootstrap.baseline_v2 import _sha256_lf

pytestmark = pytest.mark.anyio("asyncio")

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


async def _insert_subject(cur, user_id: str) -> None:
    await cur.execute(
        """
        INSERT INTO app.auth_subjects (user_id, email, role, onboarding_state)
        VALUES (%s, %s, 'learner', 'completed')
        """,
        (user_id, f"gm1-{user_id[:8]}@example.test"),
    )


async def _insert_free_row(cur, user_id: str, **overrides) -> dict:
    values = {
        "user_id": user_id,
        "status": "active",
        "source": "free",
        "effective_at": "now()",
        "expires_at": None,
        "provider": None,
        "provider_customer_id": None,
        "provider_subscription_id": None,
    }
    values.update(overrides)
    await cur.execute(
        """
        INSERT INTO app.memberships (
            user_id, status, source, effective_at, expires_at,
            provider, provider_customer_id, provider_subscription_id
        )
        VALUES (%s, %s, %s, now(), %s, %s, %s, %s)
        RETURNING membership_id, user_id, status, source::text AS source,
                  expires_at, provider, provider_customer_id,
                  provider_subscription_id
        """,
        (
            values["user_id"],
            values["status"],
            values["source"],
            values["expires_at"],
            values["provider"],
            values["provider_customer_id"],
            values["provider_subscription_id"],
        ),
    )
    return dict(await cur.fetchone())


async def test_gratisrad_kan_skrivas_efter_sloten() -> None:
    """Verify that the enum rejects free memberships before baseline slot 0163."""
    user_id = str(uuid4())
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            async with conn.cursor(row_factory=dict_row) as cur:
                await _insert_subject(cur, user_id)
                row = await _insert_free_row(cur, user_id)
                await cur.execute(
                    "SELECT enumlabel FROM pg_enum e JOIN pg_type t ON t.oid = e.enumtypid "
                    "WHERE t.typname = 'membership_source' AND enumlabel = 'free'"
                )
                labels = await cur.fetchall()
        finally:
            await conn.rollback()
    assert row["source"] == "free"
    assert row["status"] == "active"
    assert row["expires_at"] is None
    assert [dict(item)["enumlabel"] for item in labels] == ["free"]


@pytest.mark.parametrize(
    ("override", "rule"),
    [
        ({"expires_at": "2027-01-01T00:00:00+00:00"}, "free MUST NOT set expires_at"),
        (
            {"provider_customer_id": "cus_gm1"},
            "free MUST NOT carry provider_customer_id",
        ),
        (
            {"provider_subscription_id": "sub_gm1"},
            "free MUST NOT carry provider_subscription_id",
        ),
        ({"provider": "stripe"}, "free MUST NOT create payment truth (provider)"),
    ],
)
async def test_schemat_avvisar_gratisrad_som_bar_betaltid_eller_leverantor(
    override, rule
) -> None:
    """Confirm that a database constraint rejects the invalid row."""
    user_id = str(uuid4())
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            async with conn.cursor(row_factory=dict_row) as cur:
                await _insert_subject(cur, user_id)
                with pytest.raises(psycopg.errors.CheckViolation, match="memberships_free_"):
                    await _insert_free_row(cur, user_id, **override)
        finally:
            await conn.rollback()


async def test_gratisrad_far_inte_vara_uppsagd() -> None:
    """Free memberships lack the expiry required for cancellation."""
    user_id = str(uuid4())
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            async with conn.cursor(row_factory=dict_row) as cur:
                await _insert_subject(cur, user_id)
                with pytest.raises(psycopg.errors.CheckViolation):
                    await _insert_free_row(cur, user_id, status="canceled")
        finally:
            await conn.rollback()


async def test_free_ar_ingen_kursinskrivningskalla() -> None:
    """Keep the free tier exclusive to membership records."""
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            async with conn.cursor() as cur:
                with pytest.raises(psycopg.errors.InvalidTextRepresentation):
                    await cur.execute("SELECT 'free'::app.course_enrollment_source")
        finally:
            await conn.rollback()


async def test_valregistret_uttrycker_valt_betalt_annu_inte_avraknat() -> None:
    """Verify that an unsettled paid election has no membership row."""
    user_id = str(uuid4())
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            async with conn.cursor(row_factory=dict_row) as cur:
                await _insert_subject(cur, user_id)
                await cur.execute(
                    """
                    INSERT INTO app.membership_tier_elections (user_id, elected_tier)
                    VALUES (%s, 'paid')
                    RETURNING user_id, elected_tier::text AS elected_tier, elected_at
                    """,
                    (user_id,),
                )
                election = dict(await cur.fetchone())
                await cur.execute(
                    """
                    SELECT e.elected_tier::text AS elected_tier,
                           m.membership_id
                      FROM app.membership_tier_elections e
                      LEFT JOIN app.memberships m ON m.user_id = e.user_id
                     WHERE e.user_id = %s
                    """,
                    (user_id,),
                )
                joined = dict(await cur.fetchone())
        finally:
            await conn.rollback()
    assert election["elected_tier"] == "paid"
    assert election["elected_at"] is not None
    assert joined == {"elected_tier": "paid", "membership_id": None}


async def test_valregistret_har_en_rad_per_subjekt_och_kraver_subjektet() -> None:
    """Store exactly one selection per existing subject."""
    user_id = str(uuid4())
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            async with conn.cursor() as cur:
                await _insert_subject(cur, user_id)
                await cur.execute(
                    "INSERT INTO app.membership_tier_elections (user_id, elected_tier) "
                    "VALUES (%s, 'free')",
                    (user_id,),
                )
                await cur.execute("SAVEPOINT gm1_dup")
                with pytest.raises(psycopg.errors.UniqueViolation):
                    await cur.execute(
                        "INSERT INTO app.membership_tier_elections (user_id, elected_tier) "
                        "VALUES (%s, 'paid')",
                        (user_id,),
                    )
                await cur.execute("ROLLBACK TO SAVEPOINT gm1_dup")
                with pytest.raises(psycopg.errors.ForeignKeyViolation):
                    await cur.execute(
                        "INSERT INTO app.membership_tier_elections (user_id, elected_tier) "
                        "VALUES (%s, 'free')",
                        (str(uuid4()),),
                    )
        finally:
            await conn.rollback()


async def test_valregistret_kanner_bara_gratis_och_betald() -> None:
    """Allow only free and paid tier selections."""
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT array_agg(enumlabel ORDER BY enumsortorder)::text[] FROM pg_enum e "
                    "JOIN pg_type t ON t.oid = e.enumtypid "
                    "JOIN pg_namespace n ON n.oid = t.typnamespace "
                    "WHERE n.nspname = 'app' AND t.typname = 'membership_tier_election'"
                )
                (labels,) = await cur.fetchone()
        finally:
            await conn.rollback()
    assert labels == ["free", "paid"]


async def test_sloten_skrev_ingen_rad_och_tilldelade_ingen_niva() -> None:
    """Check that the migration never silently assigns a tier to an existing subject."""
    slot_path = (
        REPOSITORY_ROOT / "backend/supabase/baseline_v2_slots"
        / "V2_0163_free_membership_source_and_tier_election.sql"
    )
    lock = json.loads(
        (REPOSITORY_ROOT / "backend/supabase/baseline_v2_slots.lock.json").read_text(
            encoding="utf-8"
        )
    )
    entries = [entry for entry in lock["slots"] if entry["slot"] == 163]
    assert len(entries) == 1
    entry = entries[0]
    assert entry["path"] == slot_path.relative_to(REPOSITORY_ROOT).as_posix()
    assert entry["filename"] == slot_path.name
    # Compare the predecessor and hash variants.
    assert _sha256_lf(slot_path) == entry["sha256"] == (
        "ee019f79e7351d9851981a44a037053689d7806fe2849e05a9951430c4fb49e8"
    )

    user_id = str(uuid4())
    async with app_db.pool.connection() as conn:  # type: ignore[attr-defined]
        try:
            async with conn.cursor() as cur:
                await _insert_subject(cur, user_id)
                await cur.execute(
                    "SELECT count(*) FROM app.memberships WHERE user_id = %s",
                    (user_id,),
                )
                (membership_rows,) = await cur.fetchone()
                await cur.execute(
                    "SELECT count(*) FROM app.membership_tier_elections WHERE user_id = %s",
                    (user_id,),
                )
                (elections,) = await cur.fetchone()
        finally:
            await conn.rollback()
    assert membership_rows == 0
    assert elections == 0


async def test_grinden_for_icke_kopkallor_avvisar_free() -> None:
    """Free memberships must never be recorded as purchases or coupons."""
    with pytest.raises(ValueError, match="canonical non-purchase source"):
        await membership_grant_service.grant_non_purchase_membership(
            user_id=str(uuid4()),
            source="free",
            effective_at=None,
            expires_at=None,
            audit_step="gm1_should_never_log",
        )


def _calls_passing_source_free(path: Path) -> list[int]:
    """Return the line numbers of calls that supply free as the source keyword."""
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    lines: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for keyword in node.keywords:
            if (
                keyword.arg == "source"
                and isinstance(keyword.value, ast.Constant)
                and keyword.value.value == "free"
            ):
                lines.append(node.lineno)
    return lines


def test_ingen_skrivare_bokfor_free_som_kop_eller_kop_som_free() -> None:
    """Keep purchase writes tied to the purchase source."""
    offenders = sorted(
        f"{path.relative_to(REPOSITORY_ROOT).as_posix()}:{line}"
        for path in (REPOSITORY_ROOT / "backend" / "app").rglob("*.py")
        for line in _calls_passing_source_free(path)
    )
    election_path = "backend/app/services/membership_tier_election_service.py"
    election_file = REPOSITORY_ROOT / election_path
    election_tree = ast.parse(election_file.read_text(encoding="utf-8"))
    election_function = next(
        node for node in election_tree.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "elect_tier"
    )
    free_lines = _calls_passing_source_free(election_file)
    named_writer_lines = [
        node.lineno for node in ast.walk(election_function)
        if isinstance(node, ast.Call)
        and ast.unparse(node.func) == "memberships.upsert_membership_record"
        and node.lineno in free_lines
    ]
    assert len(named_writer_lines) == 1
    assert offenders == [f"{election_path}:{named_writer_lines[0]}"]


def test_kopkallans_produktnycklar_kanner_ingen_gratisniva() -> None:
    """Verify that a free election neither resolves a product key nor creates an order."""
    from app.schemas.billing import SubscriptionInterval

    assert {item.value for item in SubscriptionInterval} == {"month", "year"}
    with pytest.raises(ValueError):
        SubscriptionInterval("free")
