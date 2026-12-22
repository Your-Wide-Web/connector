"""A small time-limited cache for what was parsed from YouTube."""

import threading
import time
from collections import OrderedDict
from collections.abc import Callable


class TtlCache[K, V]:
    """Values computed by `compute(key)`, reused for `seconds`, at most `capacity` of them."""

    def __init__(self, seconds: float, capacity: int) -> None:
        self._seconds = seconds
        self._capacity = capacity
        self._items: OrderedDict[K, tuple[float, V]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: K, compute: Callable[[K], V]) -> V:
        """The cached value of `key`, computed now if missing or too old."""
        now = time.monotonic()
        with self._lock:
            cached = self._items.get(key)
            if cached is not None and now - cached[0] < self._seconds:
                self._items.move_to_end(key)
                return cached[1]
        value = compute(key)
        self.put(key, value)
        return value

    def put(self, key: K, value: V) -> None:
        """Store `value` for `key`."""
        with self._lock:
            self._items[key] = (time.monotonic(), value)
            self._items.move_to_end(key)
            while len(self._items) > self._capacity:
                self._items.popitem(last=False)

    def pop(self, key: K) -> None:
        """Forget `key`."""
        with self._lock:
            self._items.pop(key, None)
