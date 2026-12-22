"""Call stats over a time window."""

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from repos import call_counts, call_stats


def bucket_minutes(minutes: int) -> int:
    """Bucket length: 1 min up to 10 min, 5 up to 1h, 15 up to 6h, 60 up to 24h, 360."""
    for limit, bucket in ((10, 1), (60, 5), (360, 15), (1440, 60)):
        if minutes <= limit:
            return bucket
    return 360


def window_stats(db: Session, minutes: int) -> dict:
    """Stats of the calls that started in the last minutes, plus counts by status."""
    bucket = bucket_minutes(minutes)
    since = datetime.now(UTC) - timedelta(minutes=minutes)
    stats = call_stats(db, since, timedelta(minutes=bucket))
    return {
        "minutes": minutes,
        "since": since,
        "bucket_minutes": bucket,
        "counts": call_counts(db, since),
        **stats,
    }
