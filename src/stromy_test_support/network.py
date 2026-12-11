"""Network guard: refuse a non-loopback connection before DNS or transport is reached.

Lifted from ``Stromy/tests/conftest.py`` (ORG-PLAN-816 C8). Differences: it guards every
test unless the test carries the ``network`` marker, and it records each refusal so a
test that catches the exception still ends red (see ``plugin.py``).
"""

from __future__ import annotations

import asyncio
import ipaddress
import os
import socket
from collections.abc import Callable, Mapping
from typing import Any, cast

import pytest

#: The real primitives, captured at import. The guard calls through this mapping at call
#: time, so a test of the guard (or a child run's conftest) can substitute recorders and
#: prove a refused call never reached them.
PRIMITIVES: dict[str, Callable[..., Any]] = {
    "getaddrinfo": socket.getaddrinfo,
    "loop_getaddrinfo": asyncio.BaseEventLoop.getaddrinfo,
    "connect": socket.socket.connect,
    "connect_ex": socket.socket.connect_ex,
    "sendto": socket.socket.sendto,
}

_LOCAL_HOST_NAMES = frozenset({"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"})


class NetworkRefusedError(RuntimeError):
    """A guarded test tried to reach a non-loopback address."""


def _host_text(host: object) -> str:
    return host.decode() if isinstance(host, bytes) else str(host or "")


def is_loopback_host(host: object) -> bool:
    """True only for a loopback or unspecified address, the name ``localhost``, or no host.

    Parsed with :mod:`ipaddress`, never by prefix: ``127.example.invalid`` is a remote
    name, not loopback.

    No host (``None`` or ``""``) is local, deliberately. ``getaddrinfo(None, port)`` asks
    for this machine's own address (loopback, or the wildcard with ``AI_PASSIVE``) and
    never sends a DNS query; ``connect(("", port))`` targets the unspecified address,
    which is this machine. An asyncio server bound with ``host=None`` resolves exactly
    that, so refusing it would fail a hermetic test that never left the box. This is the
    rule Stromy's retired guard had.
    """
    if host is None:
        return True
    name = _host_text(host).strip().rstrip(".").lower()
    if not name or name in _LOCAL_HOST_NAMES:
        return True
    name = name.removeprefix("[").removesuffix("]").split("%", 1)[0]
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    return address.is_loopback or address.is_unspecified


def _socket_address_host(sock: Any, address: object) -> Any:
    """The host a connect or sendto targets; None for a local (Unix-domain) address."""
    family = getattr(sock, "family", None)
    if family is not None and family == getattr(socket, "AF_UNIX", object()):
        return None
    if isinstance(address, (str, bytes, os.PathLike)):
        return None  # a filesystem path: Unix-domain
    if isinstance(address, tuple) and address:
        return cast("tuple[object, ...]", address)[0]
    return cast(object, address)  # pyright: ignore[reportUnnecessaryCast]


class NetworkGuard:
    """Substitutes the socket entry points for one test and records each refusal."""

    def __init__(self, test_id: str, primitives: Mapping[str, Callable[..., Any]] | None = None) -> None:
        self.test_id = test_id
        self.refused: list[str] = []
        self._primitives = primitives

    def _real(self) -> Mapping[str, Callable[..., Any]]:
        return self._primitives if self._primitives is not None else PRIMITIVES

    def refuse_unless_loopback(self, host: object, via: str) -> None:
        if is_loopback_host(host):
            return
        name = _host_text(host)
        self.refused.append(name)
        raise NetworkRefusedError(
            f"{self.test_id} {via} {name!r}: tests must not reach the network. "
            "Fake the client, or mark the test @pytest.mark.network."
        )

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        guard = self

        def _getaddrinfo(host: object, *args: Any, **kwargs: Any) -> Any:
            guard.refuse_unless_loopback(host, "resolved")
            return guard._real()["getaddrinfo"](host, *args, **kwargs)

        async def _loop_getaddrinfo(loop: asyncio.AbstractEventLoop, host: object, *args: Any, **kwargs: Any) -> Any:
            guard.refuse_unless_loopback(host, "resolved")
            return await guard._real()["loop_getaddrinfo"](loop, host, *args, **kwargs)

        def _guard_address(sock: Any, address: object) -> None:
            host = _socket_address_host(sock, address)
            if host is not None:
                guard.refuse_unless_loopback(host, "connected to")

        def _connect(sock: Any, address: object) -> Any:
            _guard_address(sock, address)
            return guard._real()["connect"](sock, address)

        def _connect_ex(sock: Any, address: object) -> Any:
            _guard_address(sock, address)
            return guard._real()["connect_ex"](sock, address)

        def _sendto(sock: Any, data: Any, *rest: Any) -> Any:
            if rest:  # sendto(data, address) or sendto(data, flags, address)
                _guard_address(sock, rest[-1])
            return guard._real()["sendto"](sock, data, *rest)

        monkeypatch.setattr(socket, "getaddrinfo", _getaddrinfo)
        monkeypatch.setattr(asyncio.base_events.BaseEventLoop, "getaddrinfo", _loop_getaddrinfo)
        monkeypatch.setattr(socket.socket, "connect", _connect)
        monkeypatch.setattr(socket.socket, "connect_ex", _connect_ex)
        monkeypatch.setattr(socket.socket, "sendto", _sendto)
