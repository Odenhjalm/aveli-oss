from __future__ import annotations

import os

from app import main as app_main


_CANARY = "AVELI_IKS016_ENV_HYGIENE_CANARY"


def test_a_test_may_dirty_the_process_environment() -> None:
    """First half of the pair: contaminate, and prove the contamination took."""
    assert _CANARY not in os.environ, (
        "the canary was already set before this test ran — either a previous "
        "run leaked it out of the process, or the hygiene fixture is not "
        "restoring between tests"
    )
    os.environ[_CANARY] = "dirty"
    assert os.environ[_CANARY] == "dirty"


def test_the_next_test_finds_the_environment_clean() -> None:
    """Second half: the next test must not inherit it.

    Test order within a module is definition order, so this runs immediately
    after the test above. If the fixture is removed or broken, this is the test
    that goes red — not five unrelated ones, three hundred files later, in an
    ordering nobody can reproduce.
    """
    assert _CANARY not in os.environ, (
        "os.environ was not restored after the previous test; a leak in one "
        "test is now every later test's problem, which is exactly the failure "
        "mode IKS-016 measured"
    )


_MONKEYPATCHED_CANARY = "AVELI_ENV_HYGIENE_MONKEYPATCH_CANARY"


def test_code_under_test_writes_a_key_and_the_test_then_monkeypatches_it(
    monkeypatch,
) -> None:
    assert _MONKEYPATCHED_CANARY not in os.environ
    os.environ[_MONKEYPATCHED_CANARY] = "written by the code under test"
    monkeypatch.setenv(_MONKEYPATCHED_CANARY, "patched by the test")
    assert os.environ[_MONKEYPATCHED_CANARY] == "patched by the test"


def test_the_next_test_finds_no_trace_of_either_write() -> None:
    assert _MONKEYPATCHED_CANARY not in os.environ, (
        "monkeypatch wrote the code-under-test's value back after the "
        "environment was restored; the restore must run after every "
        "finalizer, monkeypatch's included"
    )


def test_the_bootstrap_gate_path_cannot_reach_the_real_root_env() -> None:
    """The root env path and loader no longer exist in backend startup."""
    assert not hasattr(app_main, "ROOT_ENV_PATH")
    assert not hasattr(app_main, "_load_root_env_for_mcp_gate")


def test_capability_declaration_does_not_mutate_process_environment() -> None:
    before = dict(os.environ)

    assert app_main._declared_execution_capabilities() == ()

    added = {key: os.environ[key] for key in os.environ if key not in before}
    changed = {
        key: (before[key], os.environ[key])
        for key in before
        if os.environ.get(key) != before[key]
    }
    assert not added and not changed, (
        f"the bootstrap gate mutated the process environment: "
        f"added={sorted(added)} changed={sorted(changed)}"
    )
