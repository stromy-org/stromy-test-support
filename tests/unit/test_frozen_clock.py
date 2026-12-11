"""AC9, frozen clock: one fixed instant across datetime.now, date.today and time.time."""

from __future__ import annotations

import datetime
import time
from datetime import date as bound_date  # bound before the clock freezes
from datetime import datetime as bound_datetime

import pydantic
import pytest

from stromy_test_support import FROZEN_INSTANT, FrozenClock
from stromy_test_support.clock import freeze

# A tuple, not module-level names: the clock rewrites a module attribute that IS the real class.
REAL = (datetime.datetime, datetime.date, time.time)


class _LoadedBeforeTheFreeze(pydantic.BaseModel):
    """Builds pydantic's schema machinery at import, as a consumer's models do."""

    at: datetime.datetime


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


def test_a_pydantic_model_built_after_the_freeze_validates_like_the_real_class(frozen_clock: FrozenClock) -> None:
    """Regression (ORG-PLAN-816 C14): a model defined while frozen annotates the fake
    class, and pydantic raised PydanticSchemaGenerationError building its schema."""
    assert datetime.datetime is not REAL[0]  # the annotation below resolves to the fake

    class Stamp(pydantic.BaseModel):
        at: datetime.datetime
        day: datetime.date

    stamp = Stamp(at=datetime.datetime.now(datetime.timezone.utc), day=datetime.date.today())
    assert stamp.at == FROZEN_INSTANT and stamp.day == REAL[1](2026, 1, 15)
    parsed = Stamp.model_validate_json('{"at": "2026-01-15T12:00:00Z", "day": "2026-01-15"}')
    assert parsed == stamp
    assert type(parsed.at) is REAL[0] and type(parsed.day) is REAL[1]  # real values, not fakes
    with pytest.raises(pydantic.ValidationError):
        Stamp.model_validate({"at": "not a time", "day": "2026-01-15"})


def test_a_pydantic_first_imported_inside_a_frozen_test_still_builds_the_schema(pytester: pytest.Pytester) -> None:
    """pydantic keys its type table on the class it sees at import. Imported first under the
    freeze, that is the fake, so delegating to the real class would fail: the hook must not."""
    pytester.makepyfile(
        test_child="""
import datetime
import sys

def test_lazy(frozen_clock):
    assert "pydantic" not in sys.modules
    import pydantic

    class Stamp(pydantic.BaseModel):
        at: datetime.datetime
        day: datetime.date

    stamp = Stamp(at="2026-01-15T12:00:00Z", day="2026-01-15")
    assert stamp.at == frozen_clock.now(datetime.timezone.utc)
"""
    )
    result = pytester.runpytest_subprocess("-p", "no:asyncio", timeout=60)
    result.assert_outcomes(passed=1)


def test_a_naive_instant_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        FrozenClock(datetime.datetime(2026, 1, 1))
