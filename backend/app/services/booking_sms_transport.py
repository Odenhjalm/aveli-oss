"""SMS transport only. Booking data, telephone numbers and provider bodies must not be logged."""

import asyncio
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

import httpx

from ..config import settings


def swedish_mobile(number: str | None) -> bool:
    return bool(
        number and re.fullmatch(r"\+467(?:[02369][0-9]|8[0-24-9])[0-9]{6}", number)
    )


@dataclass(frozen=True)
class Result:
    status: Literal["accepted", "retry", "failed", "uncertain"]
    reference: str | None = None


def enabled() -> bool:
    return bool(
        settings.company_session_sms_enabled and settings.booking_sms_gateway_token
    )


async def send(
    number: str, message: str, reference: UUID, starts_at: datetime
) -> Result:
    if not enabled() or not swedish_mobile(number):
        return Result("failed")
    # Keep a switched-off handset from receiving an obsolete reminder hours after the call.
    expires = min(starts_at, datetime.now(timezone.utc) + timedelta(hours=1))
    try:
        async with asyncio.timeout(7), httpx.AsyncClient(
            timeout=5.0, follow_redirects=False
        ) as client:
            response = await client.post(
                "https://messaging.gatewayapi.eu/mobile/single",
                headers={
                    "Authorization": f"Token {settings.booking_sms_gateway_token}"
                },
                json={
                    "sender": "Aveli",
                    "recipient": int(number),
                    "message": message,
                    "reference": str(reference),
                    "expiration": expires.isoformat(),
                },
            )
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
        return Result("retry")
    except (httpx.RequestError, TimeoutError):
        # A reply lost after handoff cannot safely be retried on this API.
        return Result("uncertain")
    if response.status_code == 429:
        return Result("retry")
    if response.status_code == 202:
        try:
            receipt = response.json()
        except ValueError:
            return Result("uncertain")
        if (
            isinstance(receipt, dict)
            and receipt.get("reference") == str(reference)
            and receipt.get("recipient") == int(number)
        ):
            msg_id = receipt.get("msg_id")
            if isinstance(msg_id, str) and 0 < len(msg_id) <= 64 and msg_id.isalnum():
                return Result("accepted", msg_id)
        return Result("uncertain")
    if 400 <= response.status_code < 500 and response.status_code != 408:
        return Result("failed")
    return Result("uncertain")
