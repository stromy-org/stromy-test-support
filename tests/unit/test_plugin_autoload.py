"""AC9, autoload: the plugin loads from the installed package, with no line in a consumer's conftest.py."""

from __future__ import annotations

from importlib.metadata import entry_points

import pytest

EXPECTED_MARKERS = ["network:", "expects_network_refusal:", "stromy_timeout("]


def test_the_pytest11_entry_point_names_the_plugin() -> None:
    found = {ep.name: ep.value for ep in entry_points(group="pytest11")}
    assert found.get("stromy_test_support") == "stromy_test_support.plugin"


def _child_sees_plugin(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, *, autoload: bool) -> bool:
    """Run an empty consumer (no conftest, no `-p`) and report whether the plugin loaded."""
    pytester.makepyfile(
        test_consumer="""
def test_uses_the_fixture(frozen_clock):
    assert frozen_clock.epoch > 0
"""
    )
    if not autoload:
        monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    markers = pytester.runpytest_subprocess("--markers", timeout=60)
    run = pytester.runpytest_subprocess(timeout=60)
    has_markers = all(any(line.startswith(f"@pytest.mark.{m}") for line in markers.outlines) for m in EXPECTED_MARKERS)
    return has_markers and run.ret == 0


def test_an_empty_consumer_gets_markers_and_fixture_with_no_conftest_line(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not list(pytester.path.glob("conftest.py"))
    assert _child_sees_plugin(pytester, monkeypatch, autoload=True)


def test_the_autoload_check_can_fail(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> None:
    """Negative control: with plugin autoload disabled the same check reports the plugin absent."""
    assert not _child_sees_plugin(pytester, monkeypatch, autoload=False)
