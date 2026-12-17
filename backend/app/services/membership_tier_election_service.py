"""An explicit entry choice; paid intent never settles paid membership."""

from typing import Any, Mapping

from psycopg.errors import SerializationFailure

from ..repositories import membership_support, memberships, membership_tier_elections
from . import membership_past_due_release, welcome_email_service
from .membership_access import membership_tier_from_row


async def elect_tier(user_id: str, elected_tier: str) -> None:
    if elected_tier not in {"free", "paid"}:
        raise ValueError("Ogiltigt medlemsval.")
    released_subscription_id: str | None = None
    for decision_round in range(2):
        stripe_question: Mapping[str, Any] | None = None
        async with membership_support.membership_subject_session(user_id) as conn:
            for attempt in range(3):
                try:
                    async with conn.transaction():
                        # A concurrent settlement must never be overwritten by a
                        # free election, including when the membership was absent.
                        await conn.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
                        await membership_support.lock_membership_subject(user_id, conn=conn)
                        current = await memberships.get_membership(user_id, conn=conn)
                        current_tier = membership_tier_from_row(current)
                        if current_tier == "paid":
                            return
                        if membership_past_due_release.still_owed(
                            current, released_subscription_id=released_subscription_id
                        ):
                            if decision_round == 0 and membership_past_due_release.awaits_stripe_read(
                                current
                            ):
                                # Leave the transaction and release locks before the lookup. No writes have occurred.
                                stripe_question = current
                                break
                            # Retain the restriction during the grace period or if the subscription changed during the lookup.
                            return
                        await membership_tier_elections.record_election(
                            user_id, elected_tier, conn=conn,
                        )
                        if elected_tier == "free":
                            # The database's clock, as the checkout freeze reads
                            # it. The election row beside it is
                            # stamped by the database; a process clock (a
                            # 15.6 ms tick on Windows, skew across hosts) put the
                            # membership's start on another clock than the facts
                            # it is compared with.
                            effective_at = await membership_support.read_decision_clock(
                                conn=conn
                            )
                            await memberships.upsert_membership_record(
                                user_id, status="active", source="free",
                                effective_at=effective_at,
                                expires_at=None, canceled_at=None, ended_at=None,
                                provider=None, provider_customer_id=None,
                                provider_subscription_id=None, conn=conn,
                            )
                            if current_tier != "free":
                                await welcome_email_service.queue_welcome_email(
                                    user_id=user_id, variant="nyfiken",
                                    activated_at=effective_at, conn=conn,
                                )
                    return
                except SerializationFailure:
                    if attempt == 2:
                        raise
        # Check collection status outside locks and retain the restriction if the lookup fails.
        released_subscription_id = (
            await membership_past_due_release.released_past_due_subscription_id(
                stripe_question
            )
        )
        if released_subscription_id is None:
            return
