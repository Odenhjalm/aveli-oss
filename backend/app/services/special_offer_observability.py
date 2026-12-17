from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from .special_offers_service import SpecialOfferDomainError


def log_stage(
    logger: logging.Logger,
    event: str,
    stage: str,
    *,
    special_offer_id: UUID | str | None,
    **context: Any,
) -> None:
    extra: dict[str, Any] = {
        "special_offer_id": str(special_offer_id or ""),
        "stage": stage,
    }
    extra.update(
        {
            key: str(value) if isinstance(value, UUID) else value
            for key, value in context.items()
        }
    )
    logger.info(
        "%s stage=%s special_offer_id=%s",
        event,
        stage,
        special_offer_id or "",
        extra=extra,
    )


def log_exception(
    logger: logging.Logger,
    event: str,
    *,
    special_offer_id: UUID | str | None,
    stage: str,
    error_code: str,
    status_code: int,
    exc: BaseException,
) -> None:
    original = root_exception(exc)
    logger.exception(
        (
            "%s stage=%s special_offer_id=%s error_code=%s status_code=%s "
            "exception_type=%s exception_message=%s"
        ),
        event,
        stage,
        special_offer_id or "",
        error_code,
        status_code,
        type(original).__name__,
        str(original),
        extra={
            "special_offer_id": str(special_offer_id or ""),
            "stage": stage,
            "error_code": error_code,
            "status_code": status_code,
            "exception_type": type(original).__name__,
            "exception_message": str(original),
        },
    )


def failure_stage(exc: BaseException, *, default: str) -> str:
    if isinstance(exc, SpecialOfferDomainError):
        stage = str(exc.context.get("stage") or "").strip()
        if stage:
            return stage
    return default


def annotate_exception_stage(exc: BaseException, stage: str) -> None:
    if isinstance(exc, SpecialOfferDomainError):
        exc.context.setdefault("stage", stage)


def error_code(exc: BaseException) -> str:
    if isinstance(exc, SpecialOfferDomainError):
        return exc.code
    return "special_offer_domain_unavailable"


def status_code(exc: BaseException) -> int:
    if isinstance(exc, SpecialOfferDomainError):
        return exc.status_code
    return 503


def root_exception(exc: BaseException) -> BaseException:
    current = exc
    seen: set[int] = set()
    while current.__cause__ is not None and id(current.__cause__) not in seen:
        seen.add(id(current))
        current = current.__cause__
    return current
