"""Check the Flutter compile-time interface supplied by this distribution."""

from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
RESOLVER = ROOT / "frontend/lib/core/env/env_resolver.dart"


@pytest.mark.parametrize("key", ("SUBSCRIPTIONS_ENABLED", "API_BASE_URL", "ACCOUNT_DELETION_FRONTEND_ENABLED"))
def test_explicit_client_configuration(key):
    source = "".join(RESOLVER.read_text().split())
    assert f"'{key}':String.fromEnvironment('{key}'" in source


def test_account_deletion_requires_explicit_opt_in():
    source = RESOLVER.read_text()
    assert "_readBool('ACCOUNT_DELETION_FRONTEND_ENABLED', defaultValue: false)" in source
