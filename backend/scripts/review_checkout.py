"""Classify a synthetic checkout snapshot supplied as JSON on standard input.

Run from backend with python3 -B -m scripts.review_checkout. Input fields are
snapshot (object), expected_uid (string) and expected_email (example.invalid).
Only the category and eligibility decision are printed.
"""

import json
import sys

from app.services.onboarding_checkout_residue_classifier import (
    classify_onboarding_checkout_residue,
)


def main():
    try:
        data = json.load(sys.stdin)
        snapshot = data["snapshot"]
        uid = data["expected_uid"]
        email = data["expected_email"]
        if not (
            isinstance(snapshot, dict)
            and isinstance(uid, str)
            and uid.strip()
            and isinstance(email, str)
            and email.endswith("@example.invalid")
        ):
            raise ValueError
        result = classify_onboarding_checkout_residue(
            snapshot, expected_uid=uid, expected_email=email
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        sys.exit(
            "Supply a synthetic checkout snapshot with an example.invalid address."
        )
    print(
        json.dumps(
            {
                "category": result.category,
                "can_backfill_checkout_attempt": result.can_backfill_checkout_attempt,
            }
        )
    )


if __name__ == "__main__":
    main()
