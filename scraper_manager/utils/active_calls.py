import threading


class ActiveCalls:
    """Ids of the calls this server works on now; the update loop stamps them."""

    def __init__(self):
        self._lock = threading.Lock()
        self._ids: set[int] = set()

    def add(self, call_id: int):
        with self._lock:
            self._ids.add(call_id)

    def remove(self, call_id: int):
        with self._lock:
            self._ids.discard(call_id)

    def ids(self) -> list[int]:
        with self._lock:
            return list(self._ids)


# The server's single set
active_calls = ActiveCalls()
