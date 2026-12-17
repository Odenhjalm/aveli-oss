
from __future__ import annotations

from uuid import UUID, uuid4

import pytest

from app import db
from app.repositories import memberships, orders
from app.services import special_offer_acquisition_checkout_service as checkout
from app.services import special_offer_purchase_quote_service as quotes

pytestmark = pytest.mark.anyio("asyncio")

PACKAGE_PRICE_CENTS = 399000
# Use a positive list price to detect deductions from the wrong value.
COURSE_LIST_PRICE_CENTS = 299000
UNPAID_SOURCES = ("invitation", "teacher_manual_grant")


async def _subject(conn, user_id: str, role: str) -> None:
    await conn.execute(
        "INSERT INTO app.auth_subjects (user_id,email,role,onboarding_state) "
        "VALUES (%s,%s,%s,'completed')",
        (user_id, f"agarregeln-{user_id}@example.test", role),
    )


async def _purchase_course(conn, teacher_id: str) -> str:
    course_id = str(uuid4())
    await conn.execute(
        "INSERT INTO app.courses (id,teacher_id,title,slug,course_group_id,"
        "group_position,visibility,content_ready,required_enrollment_source,"
        "price_amount_cents) "
        "VALUES (%s,%s,'Paketkurs',%s,%s,0,'public',true,'purchase',%s)",
        (
            course_id,
            teacher_id,
            f"agarregeln-{course_id}",
            str(uuid4()),
            COURSE_LIST_PRICE_CENTS,
        ),
    )
    return course_id


async def _hold_without_payment(
    conn, *, source: str, teacher_id: str, user_id: str, course_id: str
) -> None:
    """Grant course access through its normal source without an order."""
    if source == "invitation":
        invitation_id = str(uuid4())
        await conn.execute(
            "INSERT INTO app.invitations (id,token_hash,issuing_teacher_id,"
            "recipient_email_normalized,status,token_expires_at) "
            "VALUES (%s,%s,%s,%s,'active',now() + interval '30 days')",
            (
                invitation_id,
                f"token-{invitation_id}",
                teacher_id,
                f"inbjuden-{invitation_id}@example.test",
            ),
        )
        await conn.execute(
            "INSERT INTO app.invitation_course_grants (invitation_id,course_id) "
            "VALUES (%s,%s)",
            (invitation_id, course_id),
        )
        cursor = await conn.execute(
            "SELECT source::text FROM app.canonical_create_invitation_course_enrollment("
            "%s,%s,%s,%s,now())",
            (str(uuid4()), invitation_id, user_id, course_id),
        )
    elif source == "teacher_manual_grant":
        cursor = await conn.execute(
            "SELECT source::text FROM app.canonical_create_teacher_grant_course_enrollment("
            "%s,%s,%s,%s,now())",
            (str(uuid4()), teacher_id, user_id, course_id),
        )
    else:
        raise AssertionError(f"unknown source {source}")
    assert (await cursor.fetchone())[0] == source
    cursor = await conn.execute(
        "SELECT count(*) FROM app.orders WHERE user_id=%s", (user_id,)
    )
    assert (await cursor.fetchone())[0] == 0, 'this fixture must contain no Aveli order'


async def _quote_for_unpaid_holdings() -> tuple[dict, tuple[str, str, str]]:
    """Give a learner two of three courses through separate grant paths."""
    teacher_id, user_id = str(uuid4()), str(uuid4())
    async with db.pool.connection() as conn:
        async with conn.transaction(force_rollback=True):
            await _subject(conn, teacher_id, "teacher")
            await _subject(conn, user_id, "learner")
            invited = await _purchase_course(conn, teacher_id)
            granted = await _purchase_course(conn, teacher_id)
            missing = await _purchase_course(conn, teacher_id)
            for source, course_id in zip(UNPAID_SOURCES, (invited, granted)):
                await _hold_without_payment(
                    conn,
                    source=source,
                    teacher_id=teacher_id,
                    user_id=user_id,
                    course_id=course_id,
                )
            quote = await quotes.read_special_offer_purchase_quote(
                user_id=user_id,
                special_offer_id=str(uuid4()),
                package_amount_cents=PACKAGE_PRICE_CENTS,
                currency="sek",
                courses=[
                    {"course_id": invited, "course_title": "Steg 1"},
                    {"course_id": granted, "course_title": "Steg 2"},
                    {"course_id": missing, "course_title": "Steg 3"},
                ],
                included_membership_days=0,
                provider_environment="test",
                conn=conn,
            )
    return quote, (invited, granted, missing)


async def test_invitation_and_teacher_grant_enrollments_count_as_owned():
    quote, (invited, granted, _missing) = await _quote_for_unpaid_holdings()

    assert [row["course_id"] for row in quote["owned_courses"]] == [invited, granted]
    assert quote["owned_course_count"] == 2
    assert quote["all_courses_owned"] is False
    quotes.validate_purchase_quote(quote)


async def test_ownership_without_aveli_payment_deducts_zero_kr():
    quote, (invited, granted, _missing) = await _quote_for_unpaid_holdings()

    assert [
        (row["course_id"], row["paid_amount_cents"], row["deduction_amount_cents"])
        for row in quote["owned_courses"]
    ] == [(invited, 0, 0), (granted, 0, 0)]
    assert quote["payment_evidence"] == []
    assert quote["deduction_amount_cents"] == 0
    assert quote["small_balance_credit_amount_cents"] == 0
    assert quote["payable_amount_cents"] == PACKAGE_PRICE_CENTS
    public = quotes.public_price_quote(quote)
    assert public["formatted_deduction"] == "0 kr"
    assert public["formatted_payable_price"] == "3 990 kr"
    assert [row["formatted_deduction"] for row in public["owned_courses"]] == [
        "0 kr",
        "0 kr",
    ]


@pytest.mark.parametrize("source", UNPAID_SOURCES)
async def test_holding_every_course_shows_all_owned_and_checkout_answers_409(
    monkeypatch, source
):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from app.auth import get_current_user
    from app.routes.special_offers import router
    from backend.tests import test_special_offer_discovery_projection as discovery
    from backend.tests.test_special_offer_fixed_model_transactions import _acquisition

    # Set up a single-course package, buyer and bound purchase intent.
    h = await _acquisition(monkeypatch)
    course_id = str(h.offer.courses[0].course_id)
    async with db.pool.connection() as conn:
        await _hold_without_payment(
            conn,
            source=source,
            teacher_id=str(h.offer.teacher_id),
            user_id=h.user["id"],
            course_id=course_id,
        )
        await conn.commit()

    # Both the service and route must reject existing ownership before opening a Stripe session.
    with pytest.raises(
        checkout.special_offer_checkout_service.SpecialOfferCheckoutError
    ) as refused:
        await h.launch()
    assert (refused.value.error_code, refused.value.status_code) == (
        "special_offer_already_owned",
        409,
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: h.user
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            f"/api/special-offers/{h.offer.id}/acquisition-checkout-session",
            json={
                "acquisition_intent_id": h.intent_id,
                "acquisition_intent_token": "step1-synthetic-intent-token",
            },
        )
    assert response.status_code == 409
    assert response.json() == {"detail": {"error_code": "special_offer_already_owned"}}
    assert h.sessions == []
    assert await orders.list_user_orders(h.user["id"], status="pending") == []

    # Use a simulated catalog and query the database for ownership.
    offer_row = {
        **discovery._offer_row(checkout_available=True),
        "special_offer_id": h.offer.id,
    }
    course_row = {
        **discovery._offer_course_rows()[0],
        "special_offer_id": h.offer.id,
        "course_id": UUID(course_id),
    }
    await discovery._install_projection_fakes(
        monkeypatch,
        offer_row=offer_row,
        offer_course_rows=[course_row],
        membership_row=await memberships.get_membership(h.user["id"]),
    )
    view = await discovery.service.read_special_offer_package_view(
        h.offer.id, current_user=h.user
    )
    item = view.model_dump(mode="json")["item"]
    assert item["price_quote"]["all_courses_owned"] is True
    assert item["price_quote"]["owned_course_count"] == 1
    assert item["price_quote"]["deduction_amount_cents"] == 0
    assert item["cta"]["type"] == "continue_package"
    assert item["cta"]["text_id"] == "special_offer.already_owned"
    assert item["cta"]["enabled"] is True
    assert item["cta"]["action"]["label"] == "Du äger redan alla kurser"
    assert item["cta"]["action"]["destination_path"] == f"/course/{course_row['slug']}"
