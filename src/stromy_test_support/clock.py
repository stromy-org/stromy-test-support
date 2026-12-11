"""Frozen clock: one fixed instant across ``datetime.now``, ``date.today`` and ``time.time``."""

from __future__ import annotations

import datetime as _dt
import sys
import time as _time
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

#: The instant the clock serves unless a test sets another. Far from any fixture date a
#: test hard-codes.
FROZEN_INSTANT = _dt.datetime(2026, 1, 15, 12, 0, 0, tzinfo=_dt.timezone.utc)

_REAL_DATETIME = _dt.datetime
_REAL_DATE = _dt.date
_REAL_TIME = _time.time
_REAL_TIME_NS = _time.time_ns

#: Modules whose bindings are never rewritten: ours (it holds the real classes) and the
#: test runner's own.
_SKIP_PREFIXES = ("stromy_test_support", "_pytest", "pluggy", "pytest")


class FrozenClock:
    """The fixed instant, readable and movable: ``clock.advance(seconds=30)``."""

    def __init__(self, instant: _dt.datetime = FROZEN_INSTANT) -> None:
        if instant.tzinfo is None:
            raise ValueError("FrozenClock needs a timezone-aware instant")
        self.instant = instant

    def advance(self, seconds: float = 0.0, **kwargs: float) -> None:
        self.instant = self.instant + _dt.timedelta(seconds=seconds, **kwargs)

    def now(self, tz: _dt.tzinfo | None = None) -> _dt.datetime:
        """Like ``datetime.now``: naive UTC without ``tz`` (machine-timezone independent)."""
        if tz is None:
            return self.instant.astimezone(_dt.timezone.utc).replace(tzinfo=None)
        return self.instant.astimezone(tz)

    def today(self) -> _dt.date:
        return self.now().date()

    @property
    def epoch(self) -> float:
        return self.instant.timestamp()

    @property
    def iso(self) -> str:
        return self.instant.isoformat().replace("+00:00", "Z")


class _DatetimeMeta(type):
    def __instancecheck__(cls, obj: object) -> bool:
        return isinstance(obj, _REAL_DATETIME)

    def __subclasscheck__(cls, sub: type) -> bool:
        return issubclass(sub, _REAL_DATETIME)


class _DateMeta(type):
    def __instancecheck__(cls, obj: object) -> bool:
        return isinstance(obj, _REAL_DATE)

    def __subclasscheck__(cls, sub: type) -> bool:
        return issubclass(sub, _REAL_DATE)


def _make_fakes(clock: FrozenClock) -> tuple[type, type]:
    # `__get_pydantic_core_schema__`: a pydantic model defined while the clock is frozen
    # annotates the fake class (its module binding was rewritten), and pydantic cannot
    # build a schema for an unknown subclass. The hook returns the schema pydantic itself
    # maps the real class to (`core_schema.datetime_schema()` / `date_schema()`), so the
    # model validates and serialises exactly as it would unfrozen. It is built directly,
    # not through `handler.generate_schema(real)`: pydantic keys that lookup on the class
    # it saw at import, and a pydantic first imported inside a frozen test saw the fake.
    # Imported lazily, so pydantic stays an optional neighbour, never a dependency.
    class FakeDatetime(_REAL_DATETIME, metaclass=_DatetimeMeta):
        @classmethod
        def now(cls, tz: _dt.tzinfo | None = None) -> Any:  # pyright: ignore[reportIncompatibleMethodOverride]
            return clock.now(tz)

        @classmethod
        def utcnow(cls) -> Any:
            return clock.now()

        @classmethod
        def today(cls) -> Any:
            return clock.now()

        @classmethod
        def __get_pydantic_core_schema__(cls, source: Any, handler: Any) -> Any:
            from pydantic_core import core_schema  # pyright: ignore[reportMissingImports]

            return core_schema.datetime_schema()  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]

    class FakeDate(_REAL_DATE, metaclass=_DateMeta):
        @classmethod
        def today(cls) -> Any:
            return clock.today()

        @classmethod
        def __get_pydantic_core_schema__(cls, source: Any, handler: Any) -> Any:
            from pydantic_core import core_schema  # pyright: ignore[reportMissingImports]

            return core_schema.date_schema()  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]

    return FakeDatetime, FakeDate


@contextmanager
def freeze(clock: FrozenClock) -> Generator[FrozenClock]:
    """Fix ``datetime.datetime``, ``datetime.date``, ``time.time`` and ``time.time_ns``.

    A module that bound the class with ``from datetime import datetime`` before the clock
    froze is rewritten too, and restored on exit.
    """
    fake_datetime, fake_date = _make_fakes(clock)
    swaps: list[tuple[dict[str, Any], str, Any]] = []
    for name, module in list(sys.modules.items()):
        if name.startswith(_SKIP_PREFIXES) or module is _dt:
            continue
        namespace = getattr(module, "__dict__", None)
        if not isinstance(namespace, dict):
            continue
        for key, value in list(namespace.items()):  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
            if value is _REAL_DATETIME:
                swaps.append((namespace, key, _REAL_DATETIME))  # pyright: ignore[reportUnknownArgumentType]
                namespace[key] = fake_datetime
            elif value is _REAL_DATE:
                swaps.append((namespace, key, _REAL_DATE))  # pyright: ignore[reportUnknownArgumentType]
                namespace[key] = fake_date
    _dt.datetime = fake_datetime  # type: ignore[misc]
    _dt.date = fake_date  # type: ignore[misc]
    _time.time = lambda: clock.epoch
    _time.time_ns = lambda: int(clock.epoch * 1_000_000_000)
    try:
        yield clock
    finally:
        _dt.datetime = _REAL_DATETIME  # type: ignore[misc]
        _dt.date = _REAL_DATE  # type: ignore[misc]
        _time.time = _REAL_TIME
        _time.time_ns = _REAL_TIME_NS
        for namespace, key, original in swaps:
            namespace[key] = original
