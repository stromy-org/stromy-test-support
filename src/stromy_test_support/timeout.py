"""Per-test timeout: interrupt a test that outlives its limit and name its node id.

POSIX only (``SIGALRM`` on the main thread). Where that is unavailable the plugin says so
in the report header instead of silently doing nothing.
"""

from __future__ import annotations

import signal
import threading
from collections.abc import Generator
from contextlib import contextmanager
from types import FrameType

import pytest

#: Seconds a single phase (setup, call or teardown) may take unless configured.
DEFAULT_LIMIT = 120.0


class PerTestTimeout(BaseException):  # noqa: N818
    """Raised inside a test that outlived its limit.

    A ``BaseException`` so a test's own ``except Exception`` cannot swallow it.
    """


def supported() -> bool:
    return hasattr(signal, "SIGALRM") and threading.current_thread() is threading.main_thread()


@contextmanager
def limit_phase(item: pytest.Item, seconds: float, record: list[str]) -> Generator[None]:
    """Interrupt the enclosed phase of `item` after `seconds`; append the message to `record`."""
    if seconds <= 0 or not supported():
        yield
        return

    def _handler(signum: int, frame: FrameType | None) -> None:
        message = f"{item.nodeid} exceeded the {seconds:g}s per-test limit"
        record.append(message)
        raise PerTestTimeout(message)

    previous = signal.signal(signal.SIGALRM, _handler)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
