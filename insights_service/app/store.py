"""Recent traces, in memory only.

They contain questions, answers and rows of personal data, so they are never written to
disk: a restart clears them, old ones expire, and each user has a small fixed number.
Every read needs the owner's user id, so one user can never reach another's trace.
"""

import time
from collections import OrderedDict, deque


class TraceStore:
    def __init__(self, *, per_user: int, max_users: int, ttl_seconds: float, clock=time.time):
        self._per_user = per_user
        self._max_users = max_users
        self._ttl = ttl_seconds
        self._clock = clock
        self._users: OrderedDict[int, deque[tuple[float, dict]]] = OrderedDict()

    def add(self, user_id: int, entry: dict) -> None:
        self._expire()
        self._users.setdefault(user_id, deque(maxlen=self._per_user)).appendleft((self._clock(), entry))
        self._users.move_to_end(user_id)
        while len(self._users) > self._max_users:
            self._users.popitem(last=False)

    def list(self, user_id: int) -> list[dict]:
        """Newest first."""
        self._expire()
        return [entry for _, entry in self._users.get(user_id, ())]

    def get(self, user_id: int, request_id: str) -> dict | None:
        return next((e for e in self.list(user_id) if e["request_id"] == request_id), None)

    def clear(self, user_id: int) -> None:
        self._users.pop(user_id, None)

    def _expire(self) -> None:
        oldest = self._clock() - self._ttl
        for user_id in list(self._users):
            entries = self._users[user_id]
            while entries and entries[-1][0] < oldest:
                entries.pop()
            if not entries:
                del self._users[user_id]
