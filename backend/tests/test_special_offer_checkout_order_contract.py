from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.repositories import orders as orders_repository
from backend.bootstrap import baseline_v2

from ._scratch_database import drop_scratch_database


ROOT = Path(__file__).resolve().parents[2]


def _uuid(label: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"aveli:special-offer-checkout-contract:{label}")


def _admin_conninfo() -> str:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL is required for isolated Special Offer checkout schema tests")
    conninfo = conninfo_to_dict(database_url)
    conninfo["dbname"] = "postgres"
    return make_conninfo(**conninfo)


def _db_conninfo(db_name: str) -> str:
    conninfo = conninfo_to_dict(os.environ["DATABASE_URL"])
    conninfo["dbname"] = db_name
    return make_conninfo(**conninfo)


@contextmanager
def _isolated_database():
    db_name = f"aveli_so_checkout_{uuid5(NAMESPACE_URL, os.urandom(16).hex()).hex[:12]}"
    admin_conninfo = _admin_conninfo()
    database_conninfo = _db_conninfo(db_name)

    with psycopg.connect(admin_conninfo, autocommit=True) as admin_conn:
        admin_conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name)))

    try:
        with psycopg.connect(database_conninfo, autocommit=False) as conn:
            with conn.transaction():
                baseline_v2._ensure_local_substrate(conn)
                for path in baseline_v2._slot_paths():
                    conn.execute(path.read_text(encoding="utf-8"))
            yield conn
    finally:
        drop_scratch_database(admin_conninfo, db_name)


def _seed_offer(conn: psycopg.Connection) -> dict[str, UUID | str]:
    teacher_id = _uuid("teacher")
    learner_id = _uuid("learner")
    offer_id = _uuid("offer")
    course_one_id = _uuid("course-one")
    course_two_id = _uuid("course-two")

    with conn.transaction():
        conn.execute(
            """
            INSERT INTO app.auth_subjects (user_id, email, role, onboarding_state)
            VALUES
              (%s, 'teacher@example.test', 'teacher', 'completed'),
              (%s, 'learner@example.test', 'learner', 'completed')
            """,
            (teacher_id, learner_id),
        )
        conn.execute(
            """
            INSERT INTO app.courses (
                id,
                teacher_id,
                title,
                slug,
                course_group_id,
                group_position,
                visibility,
                content_ready,
                price_amount_cents,
                stripe_product_id,
                active_stripe_price_id,
                sellable,
                required_enrollment_source
            )
            VALUES
              (%s, %s, 'Kurs ett', 'kurs-ett', %s, 0, 'public', true,
               10000, 'prod_course_1', 'price_course_1', true, 'purchase'),
              (%s, %s, 'Kurs tva', 'kurs-tva', %s, 1, 'public', true,
               12000, 'prod_course_2', 'price_course_2', true, 'purchase')
            """,
            (
                course_one_id,
                teacher_id,
                _uuid("course-group"),
                course_two_id,
                teacher_id,
                _uuid("course-group"),
            ),
        )
        conn.execute(
            """
            INSERT INTO app.special_offers (
                id,
                teacher_id,
                price_amount_cents,
                price_currency,
                product_title,
                product_description,
                product_tagline
            )
            VALUES (%s, %s, 19900, 'sek', 'Specialpaket', 'Tva kurser tillsammans.', 'Starta lugnt')
            """,
            (offer_id, teacher_id),
        )
        conn.execute(
            """
            INSERT INTO app.special_offer_courses (special_offer_id, course_id, position)
            VALUES
              (%s, %s, 1),
              (%s, %s, 2)
            """,
            (offer_id, course_one_id, offer_id, course_two_id),
        )

    state_hash = conn.execute(
        "SELECT state_hash FROM app.special_offers WHERE id = %s",
        (offer_id,),
    ).fetchone()[0]
    return {
        "teacher_id": teacher_id,
        "learner_id": learner_id,
        "offer_id": offer_id,
        "course_one_id": course_one_id,
        "course_two_id": course_two_id,
        "state_hash": str(state_hash),
    }


def test_special_offer_order_type_and_checkout_availability_contract() -> None:
    with _isolated_database() as conn:
        labels = [
            row[0]
            for row in conn.execute(
                """
                SELECT enumlabel
                  FROM pg_enum
                 WHERE enumtypid = 'app.order_type'::regtype
                 ORDER BY enumsortorder
                """
            ).fetchall()
        ]
        assert labels == ["one_off", "subscription", "bundle", "special_offer"]

        columns = {
            row[0]
            for row in conn.execute(
                """
                SELECT column_name
                  FROM information_schema.columns
                 WHERE table_schema = 'app'
                   AND table_name = 'orders'
                """
            ).fetchall()
        }
        assert "special_offer_id" in columns

        seeded = _seed_offer(conn)
        checkout_available = conn.execute(
            """
            SELECT checkout_available
              FROM app.special_offer_prepare_readiness_surface
             WHERE special_offer_id = %s
            """,
            (seeded["offer_id"],),
        ).fetchone()[0]
        assert checkout_available is False


def test_special_offer_order_constraints_and_snapshot_contract() -> None:
    with _isolated_database() as conn:
        seeded = _seed_offer(conn)
        order_id = _uuid("valid-special-offer-order")
        snapshot_signature = "a" * 64

        with conn.transaction():
            conn.execute(
                """
                INSERT INTO app.orders (
                    id,
                    user_id,
                    special_offer_id,
                    order_type,
                    amount_cents,
                    currency,
                    metadata
                )
                VALUES (%s, %s, %s, 'special_offer', 19900, 'sek', '{"checkout_type":"special_offer"}'::jsonb)
                """,
                (order_id, seeded["learner_id"], seeded["offer_id"]),
            )
            conn.execute(
                """
                INSERT INTO app.special_offer_order_courses (
                    order_id,
                    special_offer_id,
                    course_id,
                    teacher_id,
                    course_title,
                    position,
                    special_offer_state_hash,
                    snapshot_signature
                )
                VALUES
                  (%s, %s, %s, %s, 'Kurs ett', 1, %s, %s),
                  (%s, %s, %s, %s, 'Kurs tva', 2, %s, %s)
                """,
                (
                    order_id,
                    seeded["offer_id"],
                    seeded["course_one_id"],
                    seeded["teacher_id"],
                    seeded["state_hash"],
                    snapshot_signature,
                    order_id,
                    seeded["offer_id"],
                    seeded["course_two_id"],
                    seeded["teacher_id"],
                    seeded["state_hash"],
                    snapshot_signature,
                ),
            )

        rows = conn.execute(
            """
            SELECT course_id, teacher_id, course_title, position, special_offer_state_hash, snapshot_signature
              FROM app.special_offer_order_courses
             WHERE order_id = %s
             ORDER BY position
            """,
            (order_id,),
        ).fetchall()
        assert [(row[2], row[3]) for row in rows] == [("Kurs ett", 1), ("Kurs tva", 2)]
        assert all(str(row[1]) == str(seeded["teacher_id"]) for row in rows)
        assert all(row[4] == seeded["state_hash"] for row in rows)
        assert all(row[5] == snapshot_signature for row in rows)

        with pytest.raises(psycopg.errors.RaiseException):
            with conn.transaction():
                conn.execute(
                    """
                    UPDATE app.special_offer_order_courses
                       SET course_title = 'Changed'
                     WHERE order_id = %s
                    """,
                    (order_id,),
                )

        with pytest.raises(psycopg.errors.RaiseException):
            with conn.transaction():
                conn.execute(
                    "DELETE FROM app.special_offer_order_courses WHERE order_id = %s",
                    (order_id,),
                )


def test_invalid_special_offer_order_target_combinations_are_rejected() -> None:
    with _isolated_database() as conn:
        seeded = _seed_offer(conn)

        with pytest.raises(psycopg.errors.CheckViolation):
            with conn.transaction():
                conn.execute(
                    """
                    INSERT INTO app.orders (
                        user_id,
                        course_id,
                        special_offer_id,
                        order_type,
                        amount_cents,
                        currency
                    )
                    VALUES (%s, %s, %s, 'special_offer', 19900, 'sek')
                    """,
                    (
                        seeded["learner_id"],
                        seeded["course_one_id"],
                        seeded["offer_id"],
                    ),
                )

        with pytest.raises(psycopg.errors.CheckViolation):
            with conn.transaction():
                conn.execute(
                    """
                    INSERT INTO app.orders (
                        user_id,
                        course_id,
                        special_offer_id,
                        order_type,
                        amount_cents,
                        currency
                    )
                    VALUES (%s, %s, %s, 'one_off', 19900, 'sek')
                    """,
                    (
                        seeded["learner_id"],
                        seeded["course_one_id"],
                        seeded["offer_id"],
                    ),
                )


@pytest.mark.anyio("asyncio")
async def test_repository_special_offer_order_guardrails_reject_invalid_contracts() -> None:
    user_id = _uuid("repo-user")
    course_id = _uuid("repo-course")
    offer_id = _uuid("repo-offer")
    teacher_id = _uuid("repo-teacher")

    with pytest.raises(ValueError, match="special_offer orders require exactly one"):
        await orders_repository.create_order(
            user_id=user_id,
            course_id=course_id,
            bundle_id=None,
            special_offer_id=offer_id,
            order_type="special_offer",
            amount_cents=19900,
            currency="sek",
        )

    with pytest.raises(ValueError, match="non-empty course snapshot"):
        await orders_repository.create_special_offer_order_with_snapshot(
            user_id=user_id,
            special_offer_id=offer_id,
            teacher_id=teacher_id,
            amount_cents=19900,
            currency="sek",
            special_offer_state_hash="b" * 64,
            snapshot_signature="c" * 64,
            snapshot_courses=[],
        )

    with pytest.raises(ValueError, match="course_title snapshots"):
        await orders_repository.create_special_offer_order_with_snapshot(
            user_id=user_id,
            special_offer_id=offer_id,
            teacher_id=teacher_id,
            amount_cents=19900,
            currency="sek",
            special_offer_state_hash="b" * 64,
            snapshot_signature="c" * 64,
            snapshot_courses=[{"course_id": course_id, "position": 1, "course_title": " "}],
        )
