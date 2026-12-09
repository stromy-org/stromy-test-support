"""AC9, per-test timeout: a test that outlives its limit is interrupted and its node id named.

Proved on child pytest runs with a one-second limit. The child's slow test sleeps far past
the limit, so a timeout that records but does not interrupt leaves the child running until
the parent's own subprocess bound expires and the test fails there.
"""

from __future__ import annotations

import pytest

PARENT_BOUND = 20  # seconds; the child must be stopped well inside it


def _run(pytester: pytest.Pytester, source: str, *args: str) -> pytest.RunResult:
    pytester.makepyfile(test_slow=source)
    return pytester.runpytest_subprocess("--stromy-timeout=1", *args, timeout=PARENT_BOUND)


def test_a_test_that_outlives_the_limit_is_interrupted_and_named(pytester: pytest.Pytester) -> None:
    result = _run(
        pytester,
        """
import time

def test_sleeps():
    time.sleep(60)
""",
    )
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*test_slow.py::test_sleeps exceeded the 1s per-test limit*"])


def test_a_test_inside_the_limit_passes(pytester: pytest.Pytester) -> None:
    result = _run(
        pytester,
        """
def test_quick():
    assert True
""",
    )
    result.assert_outcomes(passed=1)


def test_the_run_goes_on_to_the_next_test(pytester: pytest.Pytester) -> None:
    result = _run(
        pytester,
        """
import time

def test_a_sleeps():
    time.sleep(60)

def test_b_quick():
    assert True
""",
    )
    result.assert_outcomes(failed=1, passed=1)


def test_a_test_that_swallows_the_interruption_still_ends_red(pytester: pytest.Pytester) -> None:
    result = _run(
        pytester,
        """
import time

def test_swallows():
    try:
        time.sleep(60)
    except BaseException:
        pass
""",
    )
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*test_slow.py::test_swallows exceeded the 1s per-test limit*"])


def test_the_marker_overrides_the_configured_limit(pytester: pytest.Pytester) -> None:
    pytester.makepyfile(
        test_slow="""
import time
import pytest

@pytest.mark.stromy_timeout(1)
def test_marked():
    time.sleep(60)
"""
    )
    result = pytester.runpytest_subprocess("--stromy-timeout=0", timeout=PARENT_BOUND)  # 0 disables the default
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*test_slow.py::test_marked exceeded the 1s per-test limit*"])
