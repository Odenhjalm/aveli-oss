"""Queue one buyer copy and one buyer-addressed delivery per paid card."""

from datetime import timedelta
import re

from psycopg.rows import dict_row

from .gift_card_print import printable_gift_mail
from . import email_service, gift_card_service as gifts, notification_service


async def request_delivery(order_id, number, user_id, address):
    address = address.strip().lower()
    if not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", address):
        raise gifts.GiftCardError("email_invalid", 422)
    async with gifts.transaction() as conn:
        order = await gifts._buyer_order(conn, order_id, user_id, lock=True)
        if not order:
            raise gifts.GiftCardError("not_found", 404)
        card = await gifts._one(
            conn,
            """
            SELECT 1 AS ready FROM app.gift_cards WHERE order_id=%s AND card_number=%s
            AND status='issued' AND expires_at>clock_timestamp() AND app.gift_card_exact_payment(order_id)
        """,
            (order_id, number),
        )
        if not card:
            raise gifts.GiftCardError("invalid")
        await conn.execute(
            """
            INSERT INTO app.gift_card_mail(order_id,card_number,destination)
            VALUES (%s,%s,%s) ON CONFLICT DO NOTHING
        """,
            (order_id, number, address),
        )
        row = await gifts._one(
            conn,
            """
            SELECT destination,state FROM app.gift_card_mail WHERE order_id=%s AND card_number=%s
        """,
            (order_id, number),
        )
        if row["destination"] != address:
            raise gifts.GiftCardError("email_selected")
        return {"state": row["state"]}


async def dispatch_one():
    # Commit a short lease before contacting the provider. Repeated handoffs
    # reuse the same provider key and stay within its deduplication window.
    async with gifts.transaction() as conn:
        mail = await gifts._one(
            conn,
            """
            SELECT * FROM app.gift_card_mail WHERE state='queued' AND next_attempt_at<=clock_timestamp()
            ORDER BY next_attempt_at LIMIT 1 FOR UPDATE SKIP LOCKED
        """,
        )
        if not mail:
            return False
        order, number = mail["order_id"], mail["card_number"]
        now = gifts.now_utc()
        async with conn.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(
                """
            SELECT g.title,g.card_number,g.code_ciphertext,g.expires_at,g.buyer_user_id,u.email
            FROM app.gift_cards g JOIN auth.users u ON u.id=g.buyer_user_id
            JOIN app.auth_subjects s ON s.user_id=u.id AND s.deletion_state='active'
            WHERE g.order_id=%s AND (g.card_number=%s OR %s=0)
              AND (g.status='issued' OR (%s=0 AND g.status='redeemed'))
              AND g.expires_at>clock_timestamp() AND app.gift_card_exact_payment(g.order_id)
            ORDER BY g.card_number
        """,
                (order, number, number, number),
            )
            cards = await cursor.fetchall()
        available = (
            bool(cards)
            and mail["attempts"] < 5
            and (
                not mail["first_attempt_at"]
                or now - mail["first_attempt_at"] < timedelta(hours=23)
            )
        )
        if available and number == 0:
            available = (
                (cards[0]["email"] or "").strip().lower() == mail["destination"].lower()
                and "email"
                in await notification_service.resolve_notification_channels(
                    "purchase", str(cards[0]["buyer_user_id"]), conn=conn
                )
            )
        if not available:
            await conn.execute(
                "UPDATE app.gift_card_mail SET state='unavailable' WHERE order_id=%s AND card_number=%s",
                (order, number),
            )
            return True
        await conn.execute(
            """
            UPDATE app.gift_card_mail SET attempts=attempts+1,first_attempt_at=coalesce(first_attempt_at,clock_timestamp()),
            next_attempt_at=clock_timestamp()+interval '3 minutes'
            WHERE order_id=%s AND card_number=%s
        """,
            (order, number),
        )
        codes = [
            gifts._cipher().decrypt(card["code_ciphertext"].encode()).decode()
            for card in cards
        ]
        title, expiry = (
            cards[0]["title"],
            cards[0]["expires_at"].astimezone(gifts.STOCKHOLM),
        )
    receipt_url, _ = gifts._return_urls(str(order))
    if number:
        link = receipt_url.split("/#/", 1)[0] + "/#/presentkort/los-in"
        subject = "Du har fått ett presentkort hos Aveli"
        intro = f"Du har fått {title} i present! Här är din personliga kod."
    else:
        link = receipt_url
        subject = "Dina presentkort hos Aveli"
        intro = f"Tack för ditt köp av {title}! Här är dina presentkort. Du hittar dem också under Mina presentkort i Aveli."
    code_lines = "\n".join(
        f"Presentkort {card['card_number']}: {code}" for card, code in zip(cards, codes)
    )
    text = (
        f"{intro}\n\n{code_lines}\n\nGiltigt till {expiry:%Y-%m-%d kl. %H.%M} (svensk tid). "
        "Varje kod gäller en person. Lös in den när du skapar ditt konto eller under Profil → Lös in presentkort i Aveli."
        f"\n\n{'Lös in ditt presentkort' if number else 'Öppna ditt köp'}: {link}"
    )
    try:
        await email_service.send_email(
            mail["destination"],
            subject,
            text_body=text,
            html_body=printable_gift_mail(
                subject=subject, introduction=intro,
                cards=[(title, code, f"Lös in på ditt eget Aveli-konto under Profil → Lös in presentkort. Giltigt till {expiry:%Y-%m-%d kl. %H.%M} (svensk tid).") for code in codes],
                action_label="Lös in ditt presentkort" if number else "Öppna ditt köp",
                action_url=link,
            ),
            required=True,
            idempotency_key=f"gift-delivery/{order}/{number}",
        )
        state = "sent"
    except email_service.EmailRecipientOptedOut:
        state = "unavailable"
    except email_service.EmailServiceError:
        return True
    async with gifts.transaction() as conn:
        await conn.execute(
            "UPDATE app.gift_card_mail SET state=%s WHERE order_id=%s AND card_number=%s AND state='queued'",
            (state, order, number),
        )
    return True
