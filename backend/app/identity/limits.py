import logging
from math import ceil
from threading import Lock
from time import monotonic

from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError, TimeoutError


def shared_window(engine: Engine, bucket: str) -> int:
    try:
        with engine.begin() as db:
            return int(db.scalar(text("SELECT sentinel.admit(:bucket)"), {"bucket": bucket}))
    except SQLAlchemyError as exc:
        logging.getLogger("sentinel.requests").warning(
            '{"event":"admission.unavailable","cause":"%s"}',
            "pool_wait" if isinstance(exc, TimeoutError) else "database",
        )
        return -1


class Limits:
    """Fixed-memory admission for the single native worker. Never trust forwarded IPs."""

    def __init__(self) -> None:
        self.started = monotonic()
        self.counts: dict[tuple[str, str], int] = {}
        self.lock = Lock()

    def admit(self, peer: str, bucket: str, maximum: int) -> int:
        """Count an accepted operation or return the remaining delay in seconds."""
        with self.lock:
            now = monotonic()
            if now - self.started >= 60:
                self.started = now
                self.counts.clear()
            key = (peer, bucket)
            if key not in self.counts and len(self.counts) >= 2048:
                return ceil(self.started + 60 - now)
            count = self.counts.get(key, 0)
            if count >= maximum:
                return ceil(self.started + 60 - now)
            self.counts[key] = count + 1
            return 0
