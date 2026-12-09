"""AC9, frozen clock: one fixed instant across datetime.now, date.today and time.time."""

from __future__ import annotations

import datetime
import time
from datetime import date as bound_date  # bound before the clock freezes
from datetime import datetime as bound_datetime

import pytest

from stromy_test_support import FROZEN_INSTANT, FrozenClock
from stromy_test_support.clock import freeze

# A tuple, not module-level names: the clock rewrites a module attribute that IS the real class.
REAL = (datetime.datetime, datetime.date, time.time)


def test_the_fixed_instant_is_seen_through_all_three_readers(frozen_clock: FrozenClock) -> None:
    assert datetime.datetime.now() == datetime.datetime(2026, 1, 15, 12, 0, 0)
    assert datetime.datetime.now(datetime.timezone.utc) == FROZEN_INSTANT
    assert datetime.date.today() == datetime.date(2026, 1, 15)
    assert time.time() == FROZEN_INSTANT.timestamp() == frozen_clock.epoch
    assert time.time_ns() == int(frozen_clock.epoch) * 1_000_000_000


def test_a_class_bound_before_the_freeze_is_frozen_too(frozen_clock: FrozenClock) -> None:
    assert bound_datetime.now() == frozen_clock.now()
    assert bound_datetime.utcnow() == frozen_clock.now()
    assert bound_date.today() == frozen_clock.today()


def test_real_values_still_pass_isinstance_checks(frozen_clock: FrozenClock) -> None:
    value = REAL[0](2020, 5, 17, 8, 30)
    assert isinstance(value, datetime.datetime)
    assert isinstance(value, datetime.date)
    assert isinstance(datetime.datetime.now(), REAL[0])
    assert datetime.datetime.now() - value > datetime.timedelta(days=1)  # ordinary arithmetic


def test_advance_moves_all_three_readers_together(frozen_clock: FrozenClock) -> None:
    frozen_clock.advance(seconds=90_000)
    assert datetime.datetime.now() == datetime.datetime(2026, 1, 16, 13, 0, 0)
    assert datetime.date.today() == datetime.date(2026, 1, 16)
    assert time.time() == FROZEN_INSTANT.timestamp() + 90_000


def test_the_real_clock_returns_after_the_freeze() -> None:
    with freeze(FrozenClock()):
        assert datetime.datetime is not REAL[0]
        assert time.time is not REAL[2]
    assert datetime.datetime is REAL[0]
    assert datetime.date is REAL[1]
    assert time.time is REAL[2]
    assert bound_datetime is REAL[0]  # the rewritten module binding came back too


def test_a_naive_instant_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        FrozenClock(datetime.datetime(2026, 1, 1))
