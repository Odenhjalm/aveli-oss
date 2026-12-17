"""Format minor currency units for display to learners."""

from __future__ import annotations


def format_amount(amount_minor: int, currency: str) -> str:
    """``149900, "sek"`` -> ``1 499 kr``; ``12345, "sek"`` -> ``123,45 kr``."""
    amount = int(amount_minor)
    sign = "-" if amount < 0 else ""
    whole, fraction = divmod(abs(amount), 100)
    number = f"{whole:,}".replace(",", " ")
    if fraction:
        number += f",{fraction:02d}"
    normalized_currency = str(currency or "").strip().lower()
    unit = "kr" if normalized_currency == "sek" else normalized_currency.upper()
    return f"{sign}{number} {unit}"
