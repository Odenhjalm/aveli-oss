
from datetime import datetime, timezone
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

TABLES = ("gift_cards", "gift_card_course_grants", "gift_card_course_terms")
FUNCTIONS = (
    "app.freeze_gift_card_courses()",
    "app.gift_card_exact_payment(uuid)",
    "app.guard_gift_card_history()",
    "app.guard_gift_card_order_history()",
    "app.guard_gift_card_grant_insert()",
    "app.guard_gift_card_order_pair()",
    "app.lock_gift_card_for_redemption(text,uuid)",
)
API_ROLES = ("anon", "authenticated", "service_role")


def _subject(conn, role="learner"):
    user = uuid4()
    conn.execute("insert into auth.users(id,email) values(%s,%s)", (user, f"{user}@example.test"))
    conn.execute(
        "insert into app.auth_subjects(user_id,role,onboarding_state) values(%s,%s,'completed') "
        "on conflict(user_id) do update set role=excluded.role,onboarding_state='completed'",
        (user, role),
    )
    return user


def _course(conn, teacher):
    course = uuid4()
    conn.execute(
        "insert into app.courses(id,teacher_id,title,slug,course_group_id,group_position,visibility,"
        "content_ready,required_enrollment_source,sellable,price_amount_cents,price_currency,"
        "stripe_product_id,active_stripe_price_id) values(%s,%s,'En gåva',%s,%s,0,'public',true,"
        "'purchase',true,15000,'sek',%s,%s)",
        (course, teacher, "gift-" + course.hex, uuid4(), "prod_" + course.hex, "price_" + course.hex),
    )
    return course


def existing_rows(conn):
    """A paid ordinary one-off order exists before the candidate replaces the target rule."""
    buyer, teacher = _subject(conn), _subject(conn, "teacher")
    course = _course(conn, teacher)
    order = uuid4()
    conn.execute(
        "insert into app.orders(id,user_id,order_type,course_id,amount_cents,currency,status,provider,"
        "provider_environment) values(%s,%s,'one_off',%s,15000,'sek','paid','stripe','test')",
        (order, buyer, course),
    )
    conn.execute(
        "insert into app.payments(id,order_id,provider,provider_reference,status,amount_cents,currency,"
        "provider_environment) values(%s,%s,'stripe',%s,'paid',15000,'sek','test')",
        (uuid4(), order, "pi_" + order.hex),
    )
    return order


def snapshot(conn, order):
    return conn.execute(
        "select (select to_jsonb(o) from app.orders o where o.id=%(o)s),"
        " (select jsonb_agg(to_jsonb(p) order by p.id) from app.payments p where p.order_id=%(o)s)",
        {"o": order},
    ).fetchone()


def _refused(conn, action, reason):
    try:
        with conn.transaction():
            action()
            conn.execute("set constraints all immediate")
    except psycopg.Error as exc:
        assert reason in str(exc), str(exc)
    else:
        raise AssertionError("expected refusal: " + reason)
    finally:
        conn.execute("set constraints all deferred")


def _accepted(conn, action):
    with conn.transaction():
        result = action()
        conn.execute("set constraints all immediate")
    conn.execute("set constraints all deferred")
    return result


def _terms(conn, *, kind, product_id, course_ids, course_slug, months, amount):
    terms = dict(
        version="gift_card_v1", kind=kind, product_id=product_id, title="En gåva – lärande",
        course_ids=[str(c) for c in course_ids], course_slug=course_slug,
        included_membership_months=months, amount_cents=amount, currency="sek",
    )
    digest = conn.execute(
        "select encode(sha256(convert_to(app.education_canonical_json(%s::jsonb),'UTF8')),'hex')",
        (Jsonb(terms),),
    ).fetchone()[0]
    return terms, digest


def _purchase(conn, world, *, paid=True, issued=None, expires=None, courses=1):
    """Order, payment evidence and gift in one transaction, exactly as settlement leaves them."""
    order, buyer = uuid4(), _subject(conn)
    course_ids = [_course(conn, world["teacher"]) for _ in range(courses)]
    customer, payment, checkout = "cus_" + buyer.hex, "pi_" + order.hex, "cs_test_" + order.hex
    terms, digest = _terms(
        conn, kind="course", product_id="gift-" + course_ids[0].hex, course_ids=course_ids,
        course_slug="gift-" + course_ids[0].hex, months=0, amount=15000,
    )
    if courses > 1:
        terms, digest = _terms(conn, kind="special_offer", product_id=str(uuid4()), course_ids=course_ids,
                               course_slug=None, months=12, amount=390000)
    issued = issued or datetime.now(timezone.utc)
    code = uuid4().hex + uuid4().hex

    def write():
        conn.execute("insert into app.stripe_customers(user_id,customer_id) values(%s,%s)", (buyer, customer))
        conn.execute(
            "insert into app.orders(id,user_id,order_type,amount_cents,currency,status,stripe_checkout_id,"
            "stripe_payment_intent,stripe_customer_id,provider,provider_environment,provider_checkout_id,"
            "provider_payment_reference,provider_customer_id) values(%s,%s,'gift_card',%s,'sek',%s,%s,%s,%s,"
            "'stripe','test',%s,%s,%s)",
            (order, buyer, terms["amount_cents"], "paid" if paid else "pending", checkout, payment,
             customer, checkout, payment, customer),
        )
        if paid:
            conn.execute(
                "insert into app.payments(id,order_id,provider,provider_reference,status,amount_cents,currency,"
                "provider_environment) values(%s,%s,'stripe',%s,'paid',%s,'sek','test')",
                (uuid4(), order, payment, terms["amount_cents"]),
            )
        conn.execute(
            "insert into app.gift_cards(order_id,buyer_user_id,request_id,kind,product_id,title,course_ids,"
            "course_slug,included_membership_months,terms_hash,frozen_terms,status,code_hash,code_ciphertext,"
            "issued_at,expires_at) values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,"
            "((%s::timestamptz at time zone 'UTC') + interval '12 months') at time zone 'UTC')",
            (order, buyer, uuid4(), terms["kind"], terms["product_id"], terms["title"], course_ids,
             terms["course_slug"], terms["included_membership_months"], digest, Jsonb(terms),
             "issued" if paid else "pending", code if paid else None,
             ("ciphertext-fixture-" * 4) if paid else None, issued if paid else None,
             issued if paid else None),
        )

    _accepted(conn, write)
    return dict(order=order, code=code, courses=course_ids, buyer=buyer, payment=payment)


def _redeem(conn, gift, recipient):
    """The service's single transaction: reserve, lock, enroll, record, consume."""
    course_ids = gift["courses"]
    marker = conn.execute(
        "select app.prepare_course_achievement_mutation(%s::uuid[],%s::uuid[],%s::uuid[])",
        ([recipient], sorted(course_ids, key=str), []),
    ).fetchone()[0]
    if marker is not None:
        conn.execute("select set_config('app.assessment_protocol','1',true)")
    row = conn.execute(
        "select status from app.lock_gift_card_for_redemption(%s,%s)", (gift["code"], recipient)
    ).fetchone()
    if row[0] == "redeemed":
        return "replayed"
    now = conn.execute("select clock_timestamp()").fetchone()[0]
    for course in course_ids:
        enrollment = conn.execute(
            "select id from app.canonical_create_course_enrollment(%s::uuid,%s::uuid,%s::uuid,"
            "'purchase'::app.course_enrollment_source,%s::timestamptz,'explicit'::app.course_enrollment_origin)",
            (uuid4(), recipient, course, now),
        ).fetchone()[0]
        conn.execute(
            "insert into app.gift_card_course_grants(order_id,recipient_user_id,course_id,enrollment_id,created) "
            "values(%s,%s,%s,%s,true)",
            (gift["order"], recipient, course, enrollment),
        )
    conn.execute(
        "update app.gift_cards set status='redeemed',recipient_user_id=%s,redeemed_at=%s,"
        "redemption_receipt=%s where order_id=%s",
        (recipient, now, Jsonb({"recipient_user_id": str(recipient)}), gift["order"]),
    )
    return "redeemed"


def run(conn):
    cases = []

    def proof(name, value):
        assert value, name
        cases.append({"case": name, "status": "PASS"})

    with conn.transaction(force_rollback=True):
        conn.execute("set constraints all deferred")
        proof("acl.api_roles_cannot_read_codes_or_redeem", all(
            not conn.execute("select has_table_privilege(%s,%s,'SELECT,INSERT,UPDATE,DELETE')",
                             (role, "app." + table)).fetchone()[0]
            for role in API_ROLES for table in TABLES
        ) and all(
            not conn.execute("select has_function_privilege(%s,%s,'EXECUTE')", (role, fn)).fetchone()[0]
            for role in API_ROLES for fn in FUNCTIONS
        ))
        proof("rls.enabled_on_every_gift_table", all(
            conn.execute("select relrowsecurity from pg_class where oid=%s::regclass", ("app." + t,)).fetchone()[0]
            for t in TABLES
        ))
        proof("enum.order_type_has_gift_card", "gift_card" in conn.execute(
            "select enum_range(null::app.order_type)::text[]").fetchone()[0])

        world = {"teacher": _subject(conn, "teacher")}
        stray_course = _course(conn, world["teacher"])
        _refused(conn, lambda: conn.execute(
            "insert into app.orders(id,user_id,order_type,course_id,amount_cents,currency,status) "
            "values(%s,%s,'gift_card',%s,15000,'sek','pending')", (uuid4(), world["teacher"], stray_course)),
            "orders_target_by_type_check")
        _refused(conn, lambda: conn.execute(
            "insert into app.orders(id,user_id,order_type,amount_cents,currency,status) "
            "values(%s,%s,'one_off',15000,'sek','pending')", (uuid4(), world["teacher"])),
            "orders_target_by_type_check")
        proof("orders.gift_is_targetless_and_existing_arms_unchanged", True)
        _refused(conn, lambda: conn.execute(
            "insert into app.orders(id,user_id,order_type,amount_cents,currency,status) "
            "values(%s,%s,'gift_card',15000,'sek','pending')", (uuid4(), world["teacher"])),
            "gift_card_order_terms_mismatch")
        proof("pair.gift_order_requires_frozen_terms", True)

        gift = _purchase(conn, world)
        proof("issue.paid_order_issues_code", conn.execute(
            "select status from app.gift_cards where order_id=%s", (gift["order"],)).fetchone()[0] == "issued")
        proof("terms.course_identities_frozen_in_order", conn.execute(
            "select array_agg(course_id order by position) from app.gift_card_course_terms where order_id=%s",
            (gift["order"],)).fetchone()[0] == gift["courses"])
        _refused(conn, lambda: conn.execute("delete from app.courses where id=%s", (gift["courses"][0],)),
                 "gift_card_course_terms_course_id_fkey")
        proof("terms.unredeemed_gift_retains_its_course", True)
        _refused(conn, lambda: conn.execute(
            "update app.gift_cards set title='Ändrad' where order_id=%s", (gift["order"],)), "gift_card_terms_immutable")
        _refused(conn, lambda: conn.execute(
            "update app.orders set amount_cents=1 where id=%s", (gift["order"],)), "gift_card_order_immutable")
        _refused(conn, lambda: conn.execute(
            "update app.orders set stripe_customer_id='cus_other' where id=%s", (gift["order"],)),
            "gift_card_payment_identity_immutable")
        _refused(conn, lambda: conn.execute(
            "update app.gift_cards set expires_at=expires_at+interval '1 day' where order_id=%s", (gift["order"],)),
            "gift_card_issuance_immutable")
        _refused(conn, lambda: conn.execute("delete from app.gift_cards where order_id=%s", (gift["order"],)),
                 "gift_card_history_immutable")
        proof("immutable.terms_price_owner_payment_and_issuance", True)

        unpaid = _purchase(conn, world, paid=False)
        _refused(conn, lambda: conn.execute(
            "update app.gift_cards set status='issued',issued_at=clock_timestamp(),"
            "expires_at=((clock_timestamp() at time zone 'UTC') + interval '12 months') at time zone 'UTC',"
            "code_hash=%s,code_ciphertext=%s where order_id=%s",
            ("f" * 64, "ciphertext-fixture-" * 4, unpaid["order"])), "gift_card_verified_payment_required")
        proof("issue.unpaid_order_cannot_issue_code", True)

        recipient, other = _subject(conn), _subject(conn)
        _refused(conn, lambda: conn.execute(
            "update app.gift_cards set status='redeemed',recipient_user_id=%s,redeemed_at=clock_timestamp(),"
            "redemption_receipt='{}' where order_id=%s", (recipient, gift["order"])),
            "gift_card_atomic_redemption_required")
        proof("redeem.consumption_requires_access_grants", True)
        proof("redeem.first_recipient", _accepted(conn, lambda: _redeem(conn, gift, recipient)) == "redeemed")
        proof("redeem.same_recipient_retry_is_idempotent",
              _accepted(conn, lambda: _redeem(conn, gift, recipient)) == "replayed")
        _refused(conn, lambda: _redeem(conn, gift, other), "gift_card_already_redeemed")
        proof("redeem.second_account_refused", conn.execute(
            "select count(*) from app.gift_card_course_grants where order_id=%s", (gift["order"],)).fetchone()[0] == 1)
        _refused(conn, lambda: conn.execute(
            "update app.gift_cards set status='issued' where order_id=%s", (gift["order"],)),
            "gift_card_invalid_transition")
        _refused(conn, lambda: conn.execute(
            "update app.gift_card_course_grants set created=false where order_id=%s", (gift["order"],)),
            "gift_card_history_immutable")
        proof("redeem.receipt_and_grants_are_append_only", True)

        package = _purchase(conn, world, courses=2)
        proof("package.terms_bind_all_courses_and_months", conn.execute(
            "select included_membership_months, cardinality(course_ids) from app.gift_cards where order_id=%s",
            (package["order"],)).fetchone() == (12, 2))

        wrong = _purchase(conn, world)
        conn.execute("update app.payments set amount_cents=1 where order_id=%s", (wrong["order"],))
        _refused(conn, lambda: _redeem(conn, wrong, recipient), "gift_card_unavailable")
        proof("redeem.mismatched_payment_refused", True)

        refunded = _purchase(conn, world)

        def refund():
            conn.execute("update app.orders set status='refunded' where id=%s", (refunded["order"],))
            conn.execute("update app.gift_cards set status='refunded' where order_id=%s", (refunded["order"],))
        _accepted(conn, refund)
        _refused(conn, lambda: _redeem(conn, refunded, recipient), "gift_card_unavailable")
        proof("refund.disables_unredeemed_code", True)

        expired = _purchase(conn, world, issued=datetime(2024, 11, 1, 12, tzinfo=timezone.utc))
        _refused(conn, lambda: _redeem(conn, expired, recipient), "gift_card_expired")
        proof("expiry.twelve_months_blocks_redemption", True)
        leap = _purchase(conn, world, issued=datetime(2024, 2, 29, 12, tzinfo=timezone.utc))
        proof("expiry.leap_day_clamps_to_february_28", conn.execute(
            "select expires_at from app.gift_cards where order_id=%s", (leap["order"],)).fetchone()[0]
            == datetime(2025, 2, 28, 12, tzinfo=timezone.utc))

        valid = _purchase(conn, world)
        conn.execute("update app.auth_subjects set deletion_requested_at=clock_timestamp() where user_id=%s", (other,))
        _refused(conn, lambda: _redeem(conn, valid, other), "gift_card_recipient_unavailable")
        proof("redeem.unavailable_recipient_refused", True)
        _refused(conn, lambda: _redeem(conn, {**valid, "code": "0" * 64}, recipient), "gift_card_invalid_code")
        proof("redeem.unknown_code_refused", True)
    return cases
