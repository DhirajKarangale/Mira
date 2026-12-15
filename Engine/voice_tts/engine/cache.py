from __future__ import annotations

from collections import OrderedDict
import threading


class ByteBoundedLRUCache:
    """Thread-safe LRU cache capped by total payload bytes (not just entry count)."""

    def __init__(self, max_bytes: int = 32 * 1024 * 1024, max_item_bytes: int = 2 * 1024 * 1024):
        self.max_bytes = max_bytes
        self.max_item_bytes = max_item_bytes
        self._data: OrderedDict[tuple[str, float], bytes] = OrderedDict()
        self._cur_bytes = 0
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: tuple[str, float]) -> bytes | None:
        with self._lock:
            val = self._data.get(key)
            if val is not None:
                self._data.move_to_end(key)
                self.hits += 1
                return val
            self.misses += 1
            return None

    def put(self, key: tuple[str, float], value: bytes) -> None:
        if self.max_bytes <= 0 or len(value) > self.max_item_bytes:
            return
        with self._lock:
            old = self._data.pop(key, None)
            if old is not None:
                self._cur_bytes -= len(old)
            self._data[key] = value
            self._cur_bytes += len(value)
            while self._cur_bytes > self.max_bytes and self._data:
                _, evicted = self._data.popitem(last=False)
                self._cur_bytes -= len(evicted)

    def stats(self) -> dict[str, int | float]:
        with self._lock:
            total = self.hits + self.misses
            return {
                "entries": len(self._data),
                "bytes": self._cur_bytes,
                "max_bytes": self.max_bytes,
                "hits": self.hits,
                "misses": self.misses,
                "hit_rate": round(self.hits / total, 4) if total else 0.0,
            }

