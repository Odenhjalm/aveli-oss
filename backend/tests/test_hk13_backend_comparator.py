"""Exercise an in-memory reference policy for comparing pytest summaries.

This checks the supplied synthetic run evidence directly. No external
comparator, local failure allowlist or test log is assumed.
"""

from __future__ import annotations

import re

_RESULT = re.compile(
    r"^(FAILED|ERROR|SUBFAILED(?:\[[^\]\n]*\])?(?: *\([^\n]*?\))?) +(\S+)",
    re.MULTILINE,
)
_SUMMARY = re.compile(
    r"(?:\d+ (?:failed|passed|errors?|skipped|xfailed|xpassed|warnings?|subtests? passed)"
    r"(?:, |(?= in )))+ in \d+(?:\.\d+)?s(?: \(\d+:\d+:\d+\))?"
)


def failures_from_run(run_text: str) -> set[str]:
    return {node for _, node in _RESULT.findall(run_text)}


def _compare_in_memory(run_text: str, *, accepted_nodes: tuple[str, ...] = ()) -> int:
    """Return 0 for accepted outcomes, 1 for regressions and 2 for invalid evidence."""
    lines = run_text.strip().splitlines()
    if len(lines) < 2 or run_text.count("PYTEST_EXIT_STATUS=") != 1:
        return 2
    status = re.fullmatch(r"PYTEST_EXIT_STATUS=([01])", lines[-1])
    summary = lines[-2].strip(" =")
    if status is None or not _SUMMARY.fullmatch(summary):
        return 2
    results = _RESULT.findall(run_text)
    failures = sum(int(n) for n in re.findall(r"(\d+) failed\b", summary))
    errors = sum(int(n) for n in re.findall(r"(\d+) errors?\b", summary))
    if (
        failures != sum(kind != "ERROR" for kind, _ in results)
        or errors != sum(kind == "ERROR" for kind, _ in results)
        or int(status[1]) != int(bool(results))
    ):
        return 2
    regressions = {
        node for kind, node in results if kind == "ERROR" or node not in accepted_nodes
    }
    for node in sorted(regressions):
        print(node)
    return int(bool(regressions))


def test_fixture_error_is_reported(capsys) -> None:
    """Detect a new fixture error even when the summary reports passing tests."""
    node = "backend/tests/test_example.py::test_fixture_error"
    run_text = (
        "=========================== short test summary info ============================\n"
        f"ERROR {node} - RuntimeError: synthetic fixture error\n"
        "========================= 1 passed, 1 error in 0.01s =========================\n"
        "PYTEST_EXIT_STATUS=1\n"
    )

    result = _compare_in_memory(run_text)

    assert result == 1, "the comparator accepted a new ERROR"
    assert failures_from_run(run_text) == {node}
    assert node in capsys.readouterr().out


def test_status_is_required() -> None:
    """Require exit status in addition to the test summary."""
    run_text = "============================== 1 passed in 0.01s ==============================\n"

    result = _compare_in_memory(run_text)

    assert result == 2, "accepted a run with no recorded exit status"


def test_accepted_failure_cannot_mask_an_error() -> None:
    """An accepted FAILED result never covers an ERROR."""
    node = "backend/tests/test_example.py::test_known_failure"
    run_text = (
        f"ERROR {node} - RuntimeError: synthetic fixture error\n"
        "1 passed, 1 error in 0.01s\n"
        "PYTEST_EXIT_STATUS=1\n"
    )

    result = _compare_in_memory(run_text, accepted_nodes=(node,))

    assert (
        result == 1
    ), "the comparator accepted a known node whose status changed to ERROR"


def test_contradictory_or_incomplete_run_is_rejected() -> None:
    """Reject unknown statuses and incomplete logs."""
    node = "backend/tests/test_example.py::test_known_failure"
    summary = "1 passed in 0.01s\n"
    marker = "PYTEST_EXIT_STATUS=0\n"
    cases = {
        **{
            f"exit_{status}": summary + f"PYTEST_EXIT_STATUS={status}\n"
            for status in (2, 3, 4, 5, 7, "ok")
        },
        "duplicate_marker": summary + marker + marker,
        "trailing_text": summary + marker + "additional output\n",
        "status_one_without_failures": summary + "PYTEST_EXIT_STATUS=1\n",
        "missing_summary": (
            "backend/tests/test_passed.py::test_one PASSED [50%]\n" + marker
        ),
        "truncated_failure_list": "1 passed, 1 failed in 0.01s\nPYTEST_EXIT_STATUS=1\n",
        "success_with_failures": f"FAILED {node}\n1 failed in 0.01s\n" + marker,
    }
    observed = {
        name: _compare_in_memory(run_text, accepted_nodes=(node,))
        for name, run_text in cases.items()
    }

    assert observed == {name: 2 for name in cases}, observed


def test_clean_run_passes() -> None:
    """Preserve success for a clean, completed run."""
    run_text = "1 passed in 0.01s\nPYTEST_EXIT_STATUS=0\n"

    assert _compare_in_memory(run_text) == 0


def test_accepted_failure_passes() -> None:
    """Keep accepted failures visible as known baseline issues."""
    node = "backend/tests/test_example.py::test_known_failure"
    run_text = f"FAILED {node}\n1 failed in 0.01s\nPYTEST_EXIT_STATUS=1\n"

    assert _compare_in_memory(run_text, accepted_nodes=(node,)) == 0


def test_unexpected_failure_fails() -> None:
    """Preserve the exit code for a new failure."""
    node = "backend/tests/test_example.py::test_new_failure"
    run_text = f"FAILED {node}\n1 failed in 0.01s\nPYTEST_EXIT_STATUS=1\n"

    assert _compare_in_memory(run_text) == 1


def test_pytest9_subtest_summary_is_recognized() -> None:
    """Recognize passing subtests in pytest 9 summaries."""
    run_text = (
        "9706 passed, 9 skipped, 2 xfailed, 20 warnings, 409 subtests passed"
        " in 1285.81s (0:21:25)\n"
        "PYTEST_EXIT_STATUS=0\n"
    )

    assert _compare_in_memory(run_text) == 0


def test_failed_subtest_with_passing_parent_is_detected(capsys) -> None:
    """Detect a failing unittest subtest even when its parent passes."""
    node = "backend/tests/test_example.py::Cases::test_each_case"
    run_text = (
        f"SUBFAILED(case=1) {node} - AssertionError: 1 == 1\n"
        "1 failed, 1 passed, 2 subtests passed in 0.01s\n"
        "PYTEST_EXIT_STATUS=1\n"
    )

    assert _compare_in_memory(run_text) == 1
    assert failures_from_run(run_text) == {node}
    assert node in capsys.readouterr().out


def test_parent_and_subtest_share_a_node() -> None:
    """Count both SUBFAILED and the parent FAILED while reporting the node once."""
    node = "backend/tests/test_example.py::test_cases"
    run_text = (
        f"SUBFAILED[case] (i=2) {node} - assert 2 != 2\n"
        f"FAILED {node} - contains 1 failed subtest\n"
        "2 failed, 2 subtests passed in 0.01s\n"
        "PYTEST_EXIT_STATUS=1\n"
    )

    assert failures_from_run(run_text) == {node}
    assert _compare_in_memory(run_text, accepted_nodes=(node,)) == 0
    assert _compare_in_memory(run_text) == 1


def test_missing_subtest_details_are_rejected() -> None:
    """Reject a subtest failure count without a corresponding SUBFAILED line."""
    node = "backend/tests/test_example.py::test_cases"
    run_text = (
        f"FAILED {node} - contains 1 failed subtest\n"
        "2 failed, 2 subtests passed in 0.01s\n"
        "PYTEST_EXIT_STATUS=1\n"
    )

    assert _compare_in_memory(run_text) == 2
