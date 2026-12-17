from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app import db
from app.repositories import invitations as invitation_repository
from app.repositories.invitations import InvitationRepository, InvitationRepositoryError

pytestmark = pytest.mark.anyio("asyncio")


async def test_pending_discovery_filters_lifecycle_and_canonical_identity_in_database(monkeypatch):
    """Exercise the actual SQL against scoped rows, then roll the fixture back."""
    user_id, other_id, teacher_id = (uuid4() for _ in range(3))
    email = f"pending-{user_id}@example.test"
    other_email = f"pending-{other_id}@example.test"
    async with db.pool.connection() as conn:
        @asynccontextmanager
        async def shared_connection():
            yield conn

        monkeypatch.setattr(
            invitation_repository, "pool", SimpleNamespace(connection=shared_connection)
        )
        repo = InvitationRepository()
        try:
            async with conn.cursor() as cur:
                for subject_id, subject_email, role in (
                    (user_id, email, "learner"),
                    (other_id, other_email, "learner"),
                    (teacher_id, f"teacher-{teacher_id}@example.test", "teacher"),
                ):
                    await cur.execute(
                        """INSERT INTO app.auth_subjects (user_id, email, role, onboarding_state)
                           VALUES (%s, %s, %s::app.auth_subject_role, 'incomplete')""",
                        (subject_id, subject_email, role),
                    )
                ids = {}
                for label, recipient, state, deliverable, expired, entitlement, owner in (
                    ("eligible", email, "active", True, False, True, None),
                    ("other_recipient", other_email, "active", True, False, True, None),
                    ("undeliverable", email, "active", False, False, True, None),
                    ("expired", email, "active", True, True, True, None),
                    ("revoked", email, "revoked", True, False, True, None),
                    ("redeemed", email, "redeemed", True, False, True, user_id),
                    ("empty", email, "active", True, False, False, None),
                ):
                    invitation_id = uuid4()
                    ids[label] = invitation_id
                    await cur.execute(
                        """INSERT INTO app.invitations (
                             id, token_hash, issuing_teacher_id, recipient_email_normalized,
                             status, membership_grant_enabled, membership_duration_unit,
                             membership_duration_value, created_at, token_expires_at,
                             delivery_state, delivery_state_reason, redeemed_by_user_id, redeemed_at
                           ) VALUES (
                             %s, %s, %s, %s, %s::app.invitation_status, %s,
                             CASE WHEN %s THEN 'months'::app.invitation_membership_duration_unit END,
                             CASE WHEN %s THEN 12 END,
                             clock_timestamp() - interval '2 days',
                             clock_timestamp() + CASE WHEN %s THEN interval '-1 day' ELSE interval '1 day' END,
                             %s::app.invitation_delivery_state, 'test_fixture', %s,
                             CASE WHEN %s THEN clock_timestamp() END
                           )""",
                        (
                            invitation_id, f"test-hash-{invitation_id}", teacher_id, recipient,
                            state, entitlement, entitlement, entitlement, expired,
                            "deliverable" if deliverable else "undeliverable", owner, owner is not None,
                        ),
                    )
            rows = await repo.list_pending_for_user(user_id=str(user_id), email=email.upper())
            assert [row["invitation_id"] for row in rows] == [str(ids["eligible"])]
            assert rows[0]["membership_duration"] == {"unit": "months", "value": 12}
            assert rows[0]["courses"] == []
            assert not ({"token", "token_hash", "recipient_email_normalized"} & rows[0].keys())
            assert await repo.count_pending_for_user(user_id=str(user_id), email=email) == 1
            assert await repo.list_pending_for_user(user_id=str(other_id), email=email) == []
            assert await repo.count_pending_for_user(user_id=str(other_id), email=email) == 0

            canonical_redeem = AsyncMock(return_value={"status": "redeemed"})
            monkeypatch.setattr(repo, "redeem_invitation_atomic", canonical_redeem)
            with pytest.raises(InvitationRepositoryError) as caught:
                await repo.redeem_invitation_id_atomic(
                    invitation_id=str(ids["eligible"]), user_id=str(other_id), user_email=email
                )
            assert caught.value.code == "INVITATION_NOT_FOUND"
            canonical_redeem.assert_not_awaited()
            await repo.redeem_invitation_id_atomic(
                invitation_id=str(ids["eligible"]), user_id=str(user_id), user_email=email
            )
            canonical_redeem.assert_awaited_once_with(
                user_id=str(user_id), user_email=email,
                code_hash=f"test-hash-{ids['eligible']}",
            )
        finally:
            await conn.rollback()
