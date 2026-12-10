"""Pytest plugin: network guard, frozen clock and per-test timeout for every Stromy Python repository.

The plugin itself loads through the ``pytest11`` entry point (``stromy_test_support.plugin``);
these names are for tests of the guards and for consumers that build on them.
"""

from stromy_test_support.clock import FROZEN_INSTANT, FrozenClock
from stromy_test_support.network import NetworkGuard, NetworkRefusedError, is_loopback_host
from stromy_test_support.timeout import PerTestTimeout

__version__ = "0.1.0"

__all__: list[str] = [
    "FROZEN_INSTANT",
    "FrozenClock",
    "NetworkGuard",
    "NetworkRefusedError",
    "PerTestTimeout",
    "is_loopback_host",
]
