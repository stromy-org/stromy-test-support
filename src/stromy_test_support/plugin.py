"""The pytest plugin: loaded from the installed package through the ``pytest11`` entry point.

A consumer adds no line to its ``conftest.py``. It provides:

* a network guard on every test, lifted by ``@pytest.mark.network``;
* the ``frozen_clock`` fixture;
* a per-test timeout (``--stromy-timeout``, ini ``stromy_timeout``, marker
  ``@pytest.mark.stromy_timeout(seconds)``).
"""

from __future__ import annotations

from collections.abc import Generator, Iterator
from typing import Any

import pytest

from stromy_test_support.clock import FrozenClock, freeze
from stromy_test_support.network import NetworkGuard
from stromy_test_support.timeout import DEFAULT_LIMIT, limit_phase, supported

_REFUSALS = pytest.StashKey[list[str]]()
_TIMEOUTS = pytest.StashKey[list[str]]()


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("stromy-test-support")
    group.addoption(
        "--stromy-timeout",
        dest="stromy_timeout",
        type=float,
        default=None,
        help=f"Per-test limit in seconds for setup, call and teardown each (0 disables; default {DEFAULT_LIMIT:g}).",
    )
    parser.addini("stromy_timeout", "Per-test limit in seconds (0 disables).", default=str(DEFAULT_LIMIT))
    parser.addini(
        "stromy_network_markers",
        "Further markers that lift the network guard like `network` (a repository's live tiers, "
        "such as `deployed` or `upstream_live`, which its default run already deselects).",
        type="linelist",
        default=[],
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "network: the test may reach non-loopback addresses (lifts the network guard).")
    config.addinivalue_line(
        "markers",
        "expects_network_refusal: the test provokes and inspects the network guard's refusal "
        "(only a test of the guard itself needs this).",
    )
    config.addinivalue_line("markers", "stromy_timeout(seconds): per-test limit for this test (0 disables).")


def pytest_report_header(config: pytest.Config) -> str:
    limit = _configured_limit(config)
    timeout = f"timeout {limit:g}s" if supported() else "timeout UNAVAILABLE (no SIGALRM on the main thread)"
    return f"stromy-test-support: network guard on, frozen_clock fixture, {timeout}"


def _configured_limit(config: pytest.Config) -> float:
    option: float | None = config.getoption("stromy_timeout")
    if option is not None:
        return option
    return float(str(config.getini("stromy_timeout")))


def _limit_for(item: pytest.Item) -> float:
    marker = item.get_closest_marker("stromy_timeout")
    if marker is not None and marker.args:
        return float(marker.args[0])
    return _configured_limit(item.config)


def network_markers(config: pytest.Config) -> tuple[str, ...]:
    """``network`` and every marker the ini ``stromy_network_markers`` names."""
    extra: list[str] = config.getini("stromy_network_markers")
    return ("network", *(name.strip() for name in extra if name.strip()))


@pytest.fixture(autouse=True)
def _stromy_network_guard(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    node = request.node
    if any(node.get_closest_marker(name) is not None for name in network_markers(node.config)):
        yield
        return
    guard = NetworkGuard(node.nodeid)
    guard.install(monkeypatch)
    node.stash[_REFUSALS] = guard.refused
    yield


@pytest.fixture
def frozen_clock() -> Iterator[FrozenClock]:
    """A fixed instant across ``datetime.now``, ``date.today`` and ``time.time``."""
    with freeze(FrozenClock()) as clock:
        yield clock


def _wrap_phase(item: pytest.Item) -> Iterator[None]:
    record = item.stash.setdefault(_TIMEOUTS, [])
    with limit_phase(item, _limit_for(item), record):
        yield


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_setup(item: pytest.Item) -> Generator[None, Any, None]:
    yield from _wrap_phase(item)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Generator[None, Any, None]:
    yield from _wrap_phase(item)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_teardown(item: pytest.Item, nextitem: pytest.Item | None) -> Generator[None, Any, None]:
    yield from _wrap_phase(item)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> Generator[None, Any, None]:
    """A recorded refusal or timeout fails the test even when the test swallowed the exception."""
    outcome = yield
    report: pytest.TestReport = outcome.get_result()
    refused: list[str] = item.stash.get(_REFUSALS, list[str]())
    timeouts: list[str] = item.stash.get(_TIMEOUTS, list[str]())
    problems: list[str] = []
    if refused and item.get_closest_marker("expects_network_refusal") is None:
        problems.append(
            f"{item.nodeid} tried to reach the network ({', '.join(sorted(set(refused)))}); "
            "fake the client or mark the test @pytest.mark.network."
        )
    problems.extend(timeouts)
    refused.clear()
    timeouts.clear()  # each recorded problem is reported once, by the phase that saw it
    if problems and report.passed:
        report.outcome = "failed"
        report.longrepr = "\n".join(problems)
