from datetime import UTC, datetime, timedelta

import pytest

from db import FirecrawlKey
from providers.firecrawl.key_pool import (
    KEY_POOL_SPENT_SLEEP_SECONDS,
    KeyPoolExhaustedError,
    KeyRateLimitError,
    KeySpentError,
    call_with_key,
)
from repos import create_firecrawl_key


def add_keys(session, *names):
    for name in names:
        create_firecrawl_key(session, name, f"fc-{name}")


def row(session, name) -> FirecrawlKey:
    session.expire_all()
    return session.query(FirecrawlKey).filter_by(name=name).one()


def seconds_until(moment: datetime) -> float:
    return (moment - datetime.now(UTC)).total_seconds()


def test_keys_rotate_round_robin(db_session):
    add_keys(db_session, "a", "b", "c")
    used = [call_with_key(lambda key: key) for _ in range(6)]
    assert used == ["fc-a", "fc-b", "fc-c", "fc-a", "fc-b", "fc-c"]


def test_rate_limited_key_sleeps_and_next_key_runs(db_session):
    add_keys(db_session, "a", "b")

    def request(key):
        if key == "fc-a":
            raise KeyRateLimitError("429", retry_after_seconds=30)
        return key

    assert call_with_key(request) == "fc-b"
    assert 25 < seconds_until(row(db_session, "a").sleep_until) <= 30
    assert call_with_key(lambda key: key) == "fc-b"


def test_spent_key_rests_then_gets_another_try(db_session):
    add_keys(db_session, "a", "b")

    def request(key):
        if key == "fc-a":
            raise KeySpentError("402")
        return key

    assert call_with_key(request) == "fc-b"
    a = row(db_session, "a")
    assert seconds_until(a.spent_until) > KEY_POOL_SPENT_SLEEP_SECONDS - 5

    a.spent_until = datetime.now(UTC) - timedelta(seconds=1)
    db_session.commit()
    assert call_with_key(lambda key: key) == "fc-a"


def test_attempts_record_each_key_and_outcome(db_session):
    add_keys(db_session, "a", "b", "c")
    errors = {"fc-a": KeySpentError("402"), "fc-b": KeyRateLimitError("429", 30)}

    def request(key):
        if key in errors:
            raise errors[key]
        return key

    attempts = []
    call_with_key(request, attempts=attempts)
    assert [(a.key_name, a.outcome) for a in attempts] == [
        ("a", "out_of_credits"),
        ("b", "rate_limited"),
        ("c", "replied"),
    ]


def test_all_keys_asleep_past_max_wait(db_session):
    add_keys(db_session, "a")

    def request(key):
        raise KeyRateLimitError("429", retry_after_seconds=60)

    with pytest.raises(KeyPoolExhaustedError) as error:
        call_with_key(request, max_wait_seconds=0.5)
    assert error.value.spent is False
    assert error.value.retry_after_seconds > 50


def test_all_keys_spent(db_session):
    add_keys(db_session, "a", "b")

    def request(key):
        raise KeySpentError("402")

    with pytest.raises(KeyPoolExhaustedError) as error:
        call_with_key(request)
    assert error.value.spent is True
