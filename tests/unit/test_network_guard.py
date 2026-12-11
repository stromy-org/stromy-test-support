"""AC9, network guard: refuse a non-loopback connection before DNS or transport, record it.

Hermetic: nothing here reaches a network. The guard's "before DNS or transport" claim is
proved by substituting recorders for the real primitives and showing they were never called.
Reserved addresses (192.0.2.0/24, RFC 5737) and ``.invalid`` names are used, never a live host.
"""

from __future__ import annotations

import asyncio
import socket
from typing import Any

import pytest

from stromy_test_support import NetworkGuard, NetworkRefusedError, is_loopback_host, plugin

RESERVED = "192.0.2.1"
REMOTE_V6 = "2001:db8::7"  # RFC 3849 documentation prefix

#: Installed in a child run's conftest.py: every real primitive becomes a recorder.
CHILD_CONFTEST = """
import stromy_test_support.network as net

CALLS = []


def _recorder(name):
    def recorded(*args, **kwargs):
        CALLS.append(name)
        return None
    return recorded


async def _loop_recorded(*args, **kwargs):
    CALLS.append("loop_getaddrinfo")
    return []


for _name in ("getaddrinfo", "connect", "connect_ex", "sendto"):
    net.PRIMITIVES[_name] = _recorder(_name)
net.PRIMITIVES["loop_getaddrinfo"] = _loop_recorded
"""


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("127.0.0.1", True),
        ("127.255.0.9", True),
        ("::1", True),
        ("[::1]", True),
        ("0.0.0.0", True),  # noqa: S104 - an unspecified address is local, not remote
        ("::ffff:127.0.0.1", True),
        ("localhost", True),
        ("LOCALHOST.", True),
        (b"127.0.0.1", True),
        (RESERVED, False),
        ("10.0.0.5", False),
        ("::ffff:192.0.2.1", False),
        ("example.invalid", False),
        ("127.example.invalid", False),  # a prefix is not a parse
        (REMOTE_V6, False),
        (f"[{REMOTE_V6}]", False),
        # No host is this machine: getaddrinfo(None) never queries DNS (see is_loopback_host).
        ("", True),
        (b"", True),
        (None, True),
    ],
)
def test_is_loopback_host(host: object, expected: bool) -> None:
    assert is_loopback_host(host) is expected


class _Recorders:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def mapping(self) -> dict[str, Any]:
        def make(name: str) -> Any:
            def recorded(*args: Any, **kwargs: Any) -> int:
                self.calls.append(name)
                return 0

            return recorded

        async def loop_recorded(*args: Any, **kwargs: Any) -> list[Any]:
            self.calls.append("loop_getaddrinfo")
            return []

        out = {name: make(name) for name in ("getaddrinfo", "connect", "connect_ex", "sendto")}
        out["loop_getaddrinfo"] = loop_recorded
        return out


@pytest.fixture
def guarded(monkeypatch: pytest.MonkeyPatch) -> tuple[NetworkGuard, _Recorders]:
    recorders = _Recorders()
    guard = NetworkGuard("tests/unit/test_network_guard.py::probe", recorders.mapping())
    guard.install(monkeypatch)
    return guard, recorders


def test_connect_to_a_non_loopback_address_is_refused_before_transport(
    guarded: tuple[NetworkGuard, _Recorders],
) -> None:
    guard, recorders = guarded
    sock = socket.socket()
    try:
        with pytest.raises(NetworkRefusedError, match=RESERVED):
            sock.connect((RESERVED, 80))
        with pytest.raises(NetworkRefusedError, match=RESERVED):
            sock.connect_ex((RESERVED, 80))
        with pytest.raises(NetworkRefusedError, match=RESERVED):
            sock.sendto(b"x", (RESERVED, 80))
    finally:
        sock.close()
    assert recorders.calls == []  # neither transport primitive was reached
    assert guard.refused == [RESERVED, RESERVED, RESERVED]  # every refusal recorded


def test_a_name_is_refused_before_dns(guarded: tuple[NetworkGuard, _Recorders]) -> None:
    guard, recorders = guarded
    with pytest.raises(NetworkRefusedError, match="example.invalid"):
        socket.getaddrinfo("example.invalid", 443)
    assert recorders.calls == []  # the resolver substitute was never called
    assert guard.refused == ["example.invalid"]


def test_loopback_passes_through_to_the_primitive(guarded: tuple[NetworkGuard, _Recorders]) -> None:
    guard, recorders = guarded
    sock = socket.socket()
    try:
        sock.connect(("127.0.0.1", 9))
    finally:
        sock.close()
    socket.getaddrinfo("localhost", 9)
    assert recorders.calls == ["connect", "getaddrinfo"]
    assert guard.refused == []


# --- the cases Stromy's retired guard covered (ORG-PLAN-816 C17) -----------------------------


def test_an_event_loop_lookup_is_refused_before_dns(guarded: tuple[NetworkGuard, _Recorders]) -> None:
    guard, recorders = guarded

    async def lookup(host: str) -> Any:
        return await asyncio.get_running_loop().getaddrinfo(host, 443)

    with pytest.raises(NetworkRefusedError, match="example.invalid"):
        asyncio.run(lookup("example.invalid"))
    assert recorders.calls == []
    asyncio.run(lookup("localhost"))  # a loopback lookup still reaches the loop's resolver
    assert recorders.calls == ["loop_getaddrinfo"]
    assert guard.refused == ["example.invalid"]


def test_an_ipv6_literal_is_refused_before_transport(guarded: tuple[NetworkGuard, _Recorders]) -> None:
    """A literal address never calls getaddrinfo: connect itself must refuse it."""
    guard, recorders = guarded
    sock = socket.socket(socket.AF_INET6)
    try:
        with pytest.raises(NetworkRefusedError, match=REMOTE_V6):
            sock.connect((REMOTE_V6, 443, 0, 0))
        with pytest.raises(NetworkRefusedError, match=REMOTE_V6):
            sock.connect_ex((REMOTE_V6, 443, 0, 0))
        sock.connect(("::1", 9, 0, 0))
    finally:
        sock.close()
    assert recorders.calls == ["connect"]  # only the loopback connect got through
    assert guard.refused == [REMOTE_V6, REMOTE_V6]


@pytest.mark.parametrize("family", [socket.AF_INET, socket.AF_INET6], ids=["ipv4", "ipv6"])
def test_a_udp_sendto_with_an_address_is_refused_in_both_call_forms(
    guarded: tuple[NetworkGuard, _Recorders], family: socket.AddressFamily
) -> None:
    guard, recorders = guarded
    remote, local = (RESERVED, "127.0.0.1") if family == socket.AF_INET else (REMOTE_V6, "::1")
    sock = socket.socket(family, socket.SOCK_DGRAM)
    try:
        with pytest.raises(NetworkRefusedError, match=remote):
            sock.sendto(b"\x00", (remote, 53))  # sendto(data, address)
        with pytest.raises(NetworkRefusedError, match=remote):
            sock.sendto(b"\x00", 0, (remote, 53))  # sendto(data, flags, address)
        sock.sendto(b"\x00", (local, 9))
    finally:
        sock.close()
    assert recorders.calls == ["sendto"]
    assert guard.refused == [remote, remote]


@pytest.mark.parametrize("host", [None, ""])
def test_a_lookup_with_no_host_is_local_and_passes_through(
    guarded: tuple[NetworkGuard, _Recorders], host: object
) -> None:
    """What an asyncio server bound with host=None resolves: this machine, no DNS query."""
    guard, recorders = guarded
    socket.getaddrinfo(host, 0, flags=socket.AI_PASSIVE)
    assert recorders.calls == ["getaddrinfo"]
    assert guard.refused == []


def test_unix_domain_address_is_not_network(guarded: tuple[NetworkGuard, _Recorders], tmp_path: Any) -> None:
    guard, recorders = guarded
    sock = socket.socket(socket.AF_UNIX)
    try:
        sock.connect(str(tmp_path / "s.sock"))
    finally:
        sock.close()
    assert recorders.calls == ["connect"]
    assert guard.refused == []


# --- the plugin end to end, in a child run (the entry point loads it; no conftest line) -------


def _child(pytester: pytest.Pytester, test_source: str) -> pytest.RunResult:
    pytester.makeconftest(CHILD_CONFTEST)
    pytester.makepyfile(test_child=test_source)
    return pytester.runpytest_subprocess(timeout=60)


def test_child_unmarked_test_is_refused_and_substitutes_are_never_called(pytester: pytest.Pytester) -> None:
    result = _child(
        pytester,
        f"""
import socket
import pytest
from conftest import CALLS
from stromy_test_support import NetworkRefusedError

@pytest.mark.expects_network_refusal
def test_refused():
    with pytest.raises(NetworkRefusedError, match="{RESERVED}"):
        socket.create_connection(("{RESERVED}", 80))
    with pytest.raises(NetworkRefusedError, match="example.invalid"):
        socket.getaddrinfo("example.invalid", 80)
    assert CALLS == []
""",
    )
    result.assert_outcomes(passed=1)


def test_child_unmarked_test_that_reaches_out_fails_naming_the_address(pytester: pytest.Pytester) -> None:
    result = _child(
        pytester,
        f"""
import socket

def test_reaches_out():
    socket.create_connection(("{RESERVED}", 80))
""",
    )
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines([f"*{RESERVED}*"])


def test_child_a_test_that_catches_the_refusal_still_ends_red(pytester: pytest.Pytester) -> None:
    result = _child(
        pytester,
        f"""
import socket

def test_swallows():
    try:
        socket.create_connection(("{RESERVED}", 80))
    except Exception:
        pass  # product code often wraps a provider call like this
""",
    )
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines([f"*test_child.py::test_swallows tried to reach the network ({RESERVED})*"])


def test_child_network_marker_lifts_the_guard_and_stays_green(pytester: pytest.Pytester) -> None:
    pytester.makeconftest(
        "import socket\nREAL_GETADDRINFO = socket.getaddrinfo\nREAL_CONNECT = socket.socket.connect\n"
    )
    result = _child_file(
        pytester,
        f"""
import socket
import pytest
from conftest import REAL_CONNECT, REAL_GETADDRINFO

CALLS = []

@pytest.mark.network
def test_may_reach_out(monkeypatch):
    # The guard is not installed: the real entry points are still in place.
    assert socket.getaddrinfo is REAL_GETADDRINFO
    assert socket.socket.connect is REAL_CONNECT
    # So a non-loopback call reaches whatever the test substituted for the transport.
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: CALLS.append("getaddrinfo"))
    monkeypatch.setattr(socket.socket, "connect", lambda *a, **k: CALLS.append("connect"))
    socket.getaddrinfo("example.invalid", 80)
    socket.socket().connect(("{RESERVED}", 80))
    assert CALLS == ["getaddrinfo", "connect"]

def test_unmarked_in_the_same_file_has_the_guard_on():
    assert socket.getaddrinfo is not REAL_GETADDRINFO
""",
    )
    result.assert_outcomes(passed=2)


def test_child_a_declared_live_tier_marker_lifts_the_guard_and_an_undeclared_one_does_not(
    pytester: pytest.Pytester,
) -> None:
    # A repository's live tiers (`deployed`, `upstream_live`, ...) already need the network;
    # `stromy_network_markers` names them so they need no second `network` marker.
    pytester.makeini(
        "[pytest]\nmarkers =\n    deployed: live\n    other: not live\nstromy_network_markers =\n    deployed\n"
    )
    pytester.makeconftest(
        "import socket\nREAL_GETADDRINFO = socket.getaddrinfo\nREAL_CONNECT = socket.socket.connect\n"
    )
    result = _child_file(
        pytester,
        f"""
import socket
import pytest
from conftest import REAL_CONNECT, REAL_GETADDRINFO

CALLS = []

@pytest.mark.deployed
def test_declared_tier_may_reach_out(monkeypatch):
    assert socket.getaddrinfo is REAL_GETADDRINFO
    assert socket.socket.connect is REAL_CONNECT
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: CALLS.append("getaddrinfo"))
    socket.getaddrinfo("example.invalid", 80)
    assert CALLS == ["getaddrinfo"]

@pytest.mark.other
def test_undeclared_marker_still_reaches_out():
    socket.create_connection(("{RESERVED}", 80))
""",
    )
    result.assert_outcomes(passed=1, failed=1)
    result.stdout.fnmatch_lines(["*test_undeclared_marker_still_reaches_out*", f"*{RESERVED}*"])


def test_network_markers_reads_the_ini(pytester: pytest.Pytester) -> None:
    pytester.makeini("[pytest]\nstromy_network_markers =\n    deployed\n    upstream_live\n")
    config = pytester.parseconfig()
    assert plugin.network_markers(config) == ("network", "deployed", "upstream_live")


def _child_file(pytester: pytest.Pytester, test_source: str) -> pytest.RunResult:
    pytester.makepyfile(test_child=test_source)
    return pytester.runpytest_subprocess(timeout=60)
