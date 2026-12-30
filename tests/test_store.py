from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import create_engine, text

from collectivemind.llm.base import Turn
from collectivemind.storage.store import Store


@pytest.fixture
def make(db_url):
    stores = []

    def _make(calls=50, minutes=60, seconds=180):
        stores.append(Store(db_url, calls, minutes, seconds))
        return stores[-1]

    yield _make
    for s in stores:
        s.engine.dispose()


def test_daily_call_limit_and_repeat_admission(make, query):
    s = make(calls=2)
    assert [s.admit(c) for c in ("CA1", "CA1", "CA2", "CA3")] == [True, True, True, False]
    assert query("SELECT count(*) FROM calls") == [(2,)]
    assert query("SELECT call_sid FROM events WHERE type='refused_daily_limit'") == [("CA3",)]


def test_minutes_are_reserved_at_the_maximum_then_released(make):
    s = make(minutes=6, seconds=180)
    assert s.admit("CA1") and s.admit("CA2")
    assert not s.admit("CA3")
    s.update_status("CA1", "completed", 30)
    assert s.admit("CA3") is False  # 30 + 180 + 180 > 360
    s.update_status("CA2", "completed", 30)
    assert s.admit("CA3") is True


def test_yesterday_does_not_count(make, db_url):
    s = make(calls=1)
    s.admit("CA1")
    engine = create_engine(db_url)
    with engine.begin() as c:
        c.execute(text("UPDATE calls SET started_at = '2020-01-01 00:00:00'"))
    engine.dispose()
    assert s.admit("CA2")


def test_concurrent_calls_cannot_overshoot_the_limit(make, db_url):
    if not db_url.startswith("postgresql"):
        pytest.skip("needs PostgreSQL locking")
    s = make(calls=3)
    with ThreadPoolExecutor(12) as pool:
        assert sum(pool.map(s.admit, [f"CA{i}" for i in range(12)])) == 3


def test_status_is_applied_once_and_never_reopens_a_call(make, query):
    s = make()
    s.admit("CA1")
    s.save_turn("CA1", 0, Turn("user", "private"))
    assert s.update_status("CA1", "completed", 42)
    assert not s.update_status("CA1", "completed", 42)
    assert s.update_status("CA1", "in-progress", None)  # late delivery: journaled, not applied
    assert query("SELECT status, duration_seconds FROM calls") == [("completed", 42)]
    assert query("SELECT count(*) FROM events WHERE type='status'") == [(2,)]
    s.save_turn("CA1", 1, Turn("assistant", "too late"))
    assert s.load_turns("CA1") == []
    assert s.remaining_seconds("CA1") is None


def test_status_for_a_refused_call_is_harmless(make, query):
    s = make(calls=0)
    s.admit("CA1")
    assert s.update_status("CA1", "completed", 3)
    assert query("SELECT count(*) FROM calls") == [(0,)]


def test_turns_can_be_corrected_and_purged(make):
    s = make()
    s.admit("CA1")
    s.save_turn("CA1", 0, Turn("user", "hi"))
    s.save_turn("CA1", 1, Turn("assistant", "full answer"))
    s.save_turn("CA1", 1, Turn("assistant", "full"))
    assert s.load_turns("CA1") == [Turn("user", "hi"), Turn("assistant", "full")]
    s.purge_stale_turns()
    assert len(s.load_turns("CA1")) == 2
    s.purge_stale_turns(timedelta(seconds=-5))
    assert s.load_turns("CA1") == []


def test_no_phone_number_column(query, db_url):
    from collectivemind.storage.models import Base

    columns = {c.name for t in Base.metadata.tables.values() for c in t.columns}
    assert not columns & {"from", "to", "phone", "caller", "from_number", "to_number"}
