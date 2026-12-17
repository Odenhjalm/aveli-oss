from __future__ import annotations

from typing import Any, Mapping

from ..config import settings

MEMBERSHIP_REQUIRED = 'package_membership_terms_required'
MEMBERSHIP_REQUIRED_MESSAGE = (
    'Medlemskap ska ingå i paketet. Välj 9 eller 12 månader och förbered erbjudandet igen.'
)
LEGACY_BUNDLE_MESSAGE = (
    'Skapa paketet under Specialerbjudanden och välj utbildningslängd. '
    'Medlemskap ingår då under hela utbildningen.'
)


def membership_required() -> bool:
    # The policy stays enabled if sales are temporarily stopped after cutover.
    return settings.education_package_membership_required or settings.education_package_web_sales_enabled


def package_sale_blocker(value: Mapping[str, Any] | None) -> str | None:
    if not membership_required():
        return None
    row = value or {}
    months = row.get('education_duration_months')
    if (row.get('terms_version') != 'education_package_v3'
            or type(months) is not int or months not in (9, 12)
            or type(row.get('included_membership_months')) is not int
            or row.get('included_membership_months') != months):
        return MEMBERSHIP_REQUIRED
    return None


def restrict_package_projection(projection: Mapping[str, Any],
                                value: Mapping[str, Any] | None) -> dict[str, Any]:
    result = dict(projection)
    reason = package_sale_blocker(value)
    if reason is None:
        return result
    for field in ('checkout_ready', 'checkout_available', 'campaign_ready',
                  'discovery_ready', 'activation_ready', 'sellable'):
        result[field] = False
    result.update(blocked_reason=reason, primary_blocker=reason,
                  commerce_status=reason, recovery_message=MEMBERSHIP_REQUIRED_MESSAGE)
    for field in ('blocker_codes', 'campaign_blocker_codes'):
        result[field] = list(dict.fromkeys([reason, *(result.get(field) or [])]))
    return result
