"""Who is asking? Flask decides, exactly as for the AI service.

This service holds no JWT secret: GET /me checks the signature, expiry and logout. Results
are cached for a few seconds, keyed by a hash, because the page polls. A token revoked in
Flask can therefore keep working here for at most that long.
"""

import hashlib
import time
from collections import OrderedDict

import httpx

MAX_CACHED = 500


class NotLoggedIn(Exception):
    pass


class AuthUnavailable(Exception):
    """Identity cannot be checked right now, so nobody gets in."""


class FlaskAuth:
    def __init__(self, base_url: str, client: httpx.AsyncClient, *, cache_seconds: float, timeout: float = 75.0,
                 clock=time.monotonic):
        self._url = base_url.rstrip("/") + "/me"
        self._client = client
        self._ttl = cache_seconds
        self._timeout = timeout
        self._clock = clock
        self._cache: OrderedDict[str, tuple[float, int]] = OrderedDict()

    async def user_id(self, token: str) -> int:
        key = hashlib.sha256(token.encode()).hexdigest()
        now = self._clock()
        cached = self._cache.get(key)
        if cached and cached[0] > now:
            return cached[1]
        try:
            response = await self._client.get(self._url, timeout=self._timeout, headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError:
            raise AuthUnavailable from None
        if response.status_code in (401, 403, 404, 422):
            self._cache.pop(key, None)
            raise NotLoggedIn
        try:
            if response.status_code != 200:
                raise ValueError
            user_id = int(response.json()["id"])
        except (ValueError, KeyError, TypeError):
            raise AuthUnavailable from None
        self._cache[key] = (now + self._ttl, user_id)
        self._cache.move_to_end(key)
        while len(self._cache) > MAX_CACHED:
            self._cache.popitem(last=False)
        return user_id
