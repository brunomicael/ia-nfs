"""Fast-path duplicate filter. The database unique constraint stays the source of truth."""

from typing import Protocol

from modules.whatsapp.queue import _redis

TTL_SECONDS = 24 * 60 * 60
PREFIX = "wa:msg:"


class DedupCache(Protocol):
    def seen(self, wa_message_id: str) -> bool: ...

    def mark(self, wa_message_id: str) -> None: ...


class RedisDedupCache:
    def __init__(self, redis_url: str) -> None:
        self._redis = _redis(redis_url)

    def seen(self, wa_message_id: str) -> bool:
        try:
            return bool(self._redis.exists(PREFIX + wa_message_id))
        except Exception:  # cache is best effort; the database decides
            return False

    def mark(self, wa_message_id: str) -> None:
        try:
            self._redis.set(PREFIX + wa_message_id, "1", ex=TTL_SECONDS, nx=True)
        except Exception:
            return


class InMemoryDedupCache:
    def __init__(self) -> None:
        self.keys: set[str] = set()

    def seen(self, wa_message_id: str) -> bool:
        return wa_message_id in self.keys

    def mark(self, wa_message_id: str) -> None:
        self.keys.add(wa_message_id)
